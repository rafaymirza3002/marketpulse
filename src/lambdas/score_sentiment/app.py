"""mp-score-sentiment: score every headline in one day of silver news.

Input:  {"process_date": "YYYY-MM-DD", ...}  (Step Functions passes its whole state)
Output: the input plus {"scored": n, "sentiment_method": "bedrock"|"lexicon"|"mixed"|"none"}

Primary scorer: Amazon Bedrock (Nova Micro), 50 headlines per Converse call.
Fallback scorer: a small finance word list, used when Bedrock is unavailable
(SENTIMENT_MODE=auto and Bedrock throttles / denies, e.g. a Free-plan quota of 0),
or always when SENTIMENT_MODE=lexicon. Every row records which method scored it.
"""
import json
import logging
import os
import re

log = logging.getLogger()
log.setLevel(logging.INFO)

BATCH = 50
LABELS = {"positive", "neutral", "negative"}
UNAVAILABLE = {
    "ThrottlingException",
    "AccessDeniedException",
    "ServiceQuotaExceededException",
    "ResourceNotFoundException",
    "ValidationException",
}

PROMPT = (
    "Rate the sentiment of each headline for the company's share price.\n"
    'Reply with JSON only: a list of {"id": <id>, "sentiment": "positive"|"neutral"|"negative", '
    '"score": <number from -1 to 1>}. Use neutral when unclear. Headlines:\n'
)

# --- lexicon fallback -------------------------------------------------------
POSITIVE = set("""
beat beats beating surge surges surged soar soars soared jump jumps jumped rally rallies rallied
gain gains gained rise rises rising rose climb climbs climbed record high highs upgrade upgrades
upgraded outperform outperforms bullish strong stronger growth grow grows growing profit profits
profitable boost boosts boosted win wins won approval approved launch launches breakthrough
expands expansion raise raises raised exceed exceeds exceeded top tops topped buy optimistic
optimism rebound rebounds rebounded recovery recover recovers dividend partnership deal success
successful robust upbeat positive best momentum
""".split())
NEGATIVE = set("""
miss misses missed fall falls fell drop drops dropped plunge plunges plunged slump slumps slumped
sink sinks sank tumble tumbles tumbled decline declines declined loss losses lose loses losing
cut cuts downgrade downgrades downgraded underperform bearish weak weaker weakness lawsuit sue sues
sued probe investigation fine fined recall recalls layoff layoffs fraud warn warns warning risk
risks concern concerns fear fears crash crashes sell selloff sell-off slowdown halt halts delay
delays delayed ban banned antitrust penalty negative worst volatile slash slashes slashed
""".split())
WORD = re.compile(r"[a-z][a-z\-]*")


def lexicon_score(headline):
    words = WORD.findall((headline or "").lower())
    p = sum(w in POSITIVE for w in words)
    n = sum(w in NEGATIVE for w in words)
    if p + n == 0:
        return "neutral", 0.0
    score = round((p - n) / (p + n), 3)
    if score >= 0.25:
        return "positive", score
    if score <= -0.25:
        return "negative", score
    return "neutral", score


# --- Bedrock ------------------------------------------------------------------
def parse_reply(text, sent_ids):
    """Parse the model's JSON list. Keep only ids we sent and allowed labels; clamp scores.
    Raises ValueError if the reply contains no JSON list."""
    start, end = text.find("["), text.rfind("]")
    if start < 0 or end <= start:
        raise ValueError("no JSON list in reply")
    items = json.loads(text[start:end + 1])
    out = {}
    for it in items:
        if not isinstance(it, dict):
            continue
        try:
            i = int(it.get("id"))
        except (TypeError, ValueError):
            continue
        label = str(it.get("sentiment", "")).lower()
        if i not in sent_ids or label not in LABELS:
            continue
        try:
            score = max(-1.0, min(1.0, float(it.get("score"))))
        except (TypeError, ValueError):
            score = None
        out[i] = (label, score)
    return out


class BedrockUnavailable(Exception):
    pass


def bedrock_batch(client, model_id, batch):
    """Score one batch. Returns {news_id: (label, score)}; retries a bad parse once."""
    payload = [{"id": int(r["news_id"]), "ticker": r["ticker"], "headline": r["headline"]} for r in batch]
    sent_ids = {p["id"] for p in payload}
    for attempt in (1, 2):
        try:
            resp = client.converse(
                modelId=model_id,
                messages=[{"role": "user", "content": [{"text": PROMPT + json.dumps(payload)}]}],
                inferenceConfig={"temperature": 0, "maxTokens": 4000},
            )
        except Exception as e:
            code = getattr(e, "response", {}).get("Error", {}).get("Code", "")
            if code in UNAVAILABLE:
                raise BedrockUnavailable(f"{code}: {e}") from None
            raise
        usage = resp.get("usage", {})
        log.info("bedrock tokens in=%s out=%s", usage.get("inputTokens"), usage.get("outputTokens"))
        text = "".join(c.get("text", "") for c in resp["output"]["message"]["content"])
        try:
            return parse_reply(text, sent_ids)
        except (ValueError, json.JSONDecodeError):
            log.warning("batch parse failed (attempt %d)", attempt)
    return {i: ("neutral", None) for i in sent_ids}


def score_rows(rows, mode, model_id, client_factory):
    """rows: list of dicts with news_id, ticker, headline, published_date.
    Returns (results, methods_used) where results is a list of dicts."""
    results, methods = [], set()
    use_bedrock = mode in ("auto", "bedrock")
    client = client_factory() if use_bedrock else None
    for k in range(0, len(rows), BATCH):
        batch = rows[k:k + BATCH]
        scored, method = {}, "lexicon"
        if use_bedrock:
            try:
                scored, method = bedrock_batch(client, model_id, batch), "bedrock"
            except BedrockUnavailable as e:
                if mode == "bedrock":
                    raise
                log.warning("bedrock unavailable, switching to lexicon: %s", e)
                use_bedrock = False
        for r in batch:
            if method == "bedrock":
                # ids the model skipped stay neutral with no score
                label, score = scored.get(int(r["news_id"]), ("neutral", None))
            else:
                label, score = lexicon_score(r["headline"])
            results.append({
                "news_id": int(r["news_id"]),
                "ticker": r["ticker"],
                "published_date": r["published_date"],
                "sentiment": label,
                "score": score,
                "method": method,
            })
        methods.add(method)
    return results, methods


def handler(event, context):
    import awswrangler as wr  # from the AWSSDKPandas layer
    import boto3
    import pandas as pd

    d = event["process_date"]
    bucket = os.environ["BUCKET"]
    mode = os.environ.get("SENTIMENT_MODE", "auto")
    try:
        df = wr.s3.read_parquet(path=f"s3://{bucket}/silver/news/ingest_date={d}/")
    except wr.exceptions.NoFilesFound:
        df = pd.DataFrame()
    if df.empty:
        return {**event, "scored": 0, "sentiment_method": "none"}

    df = df[["news_id", "ticker", "headline", "published_date"]].drop_duplicates(["news_id", "ticker"])
    rows = df.to_dict("records")
    results, methods = score_rows(
        rows, mode, os.environ.get("MODEL_ID", ""), lambda: boto3.client("bedrock-runtime")
    )
    out = pd.DataFrame(results)
    out["ingest_date"] = d
    out["score"] = out["score"].astype("float64")
    wr.s3.to_parquet(
        out,
        path=f"s3://{bucket}/silver/news_sentiment/",
        dataset=True,
        partition_cols=["ingest_date"],
        mode="overwrite_partitions",
    )
    method = methods.pop() if len(methods) == 1 else "mixed"
    log.info("scored %d headlines for %s via %s", len(out), d, method)
    return {**event, "scored": int(len(out)), "sentiment_method": method}

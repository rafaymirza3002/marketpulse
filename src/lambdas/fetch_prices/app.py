"""mp-fetch-prices: one Finnhub quote per ticker -> one JSON Lines file in bronze/prices/.

Input: {} (from EventBridge Scheduler). Output: {"written": n, "key": "bronze/..."}
The API key is read from SSM once per container and never logged (it is part of the URL).
"""
import json
import logging
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

import boto3

log = logging.getLogger()
log.setLevel(logging.INFO)

ssm = boto3.client("ssm")
s3 = boto3.client("s3")
_api_key = None

API = "https://finnhub.io/api/v1"


def get_api_key():
    global _api_key
    if _api_key is None:
        _api_key = ssm.get_parameter(Name=os.environ["PARAM_NAME"], WithDecryption=True)["Parameter"]["Value"]
    return _api_key


def call_finnhub(path, params, opener=urllib.request.urlopen, sleep=time.sleep):
    """GET a Finnhub endpoint. Retries once on HTTP 429. Never logs the URL."""
    url = f"{API}/{path}?" + urllib.parse.urlencode({**params, "token": get_api_key()})
    for attempt in (1, 2):
        try:
            with opener(url, timeout=10) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt == 1:
                sleep(2)
                continue
            raise RuntimeError(f"Finnhub {path} returned HTTP {e.code}") from None


def to_record(ticker, quote, ingested_at):
    """Map a /quote reply to the data contract. Returns None for unknown symbols (c == 0)."""
    if not quote or not quote.get("c"):
        return None
    return {
        "ticker": ticker,
        "price": float(quote["c"]),
        "day_open": float(quote.get("o") or 0),
        "day_high": float(quote.get("h") or 0),
        "day_low": float(quote.get("l") or 0),
        "prev_close": float(quote.get("pc") or 0),
        "quote_time": int(quote.get("t") or 0),
        "ingested_at": ingested_at,
    }


def bronze_key(dataset, now):
    return f"bronze/{dataset}/ingest_date={now:%Y-%m-%d}/run-{now:%H%M%S}.jsonl"


def handler(event, context):
    now = datetime.now(timezone.utc)
    ingested_at = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    tickers = [t.strip().upper() for t in os.environ["TICKERS"].split(",") if t.strip()]

    records = []
    for t in tickers:
        try:
            rec = to_record(t, call_finnhub("quote", {"symbol": t}), ingested_at)
        except Exception as e:  # one bad ticker must not lose the others
            log.warning("ticker %s failed: %s", t, e)
            continue
        if rec is None:
            log.warning("ticker %s skipped: unknown symbol (c=0)", t)
            continue
        records.append(rec)

    if not records:
        raise RuntimeError("no quotes fetched for any ticker")

    key = bronze_key("prices", now)
    s3.put_object(
        Bucket=os.environ["BUCKET"],
        Key=key,
        Body="\n".join(json.dumps(r) for r in records).encode(),
        ContentType="application/x-ndjson",
    )
    log.info("wrote %d quotes to %s", len(records), key)
    return {"written": len(records), "key": key}

"""mp-fetch-news: up to 20 recent company-news articles per ticker -> bronze/news/.

Input: {}. Output: {"written": n, "key": "bronze/..."}
The date window (yesterday..today) overlaps between runs on purpose: bronze keeps
everything and silver removes duplicates.
"""
import json
import logging
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

import boto3

log = logging.getLogger()
log.setLevel(logging.INFO)

ssm = boto3.client("ssm")
s3 = boto3.client("s3")
_api_key = None

API = "https://finnhub.io/api/v1"
MAX_PER_TICKER = 20


def get_api_key():
    global _api_key
    if _api_key is None:
        _api_key = ssm.get_parameter(Name=os.environ["PARAM_NAME"], WithDecryption=True)["Parameter"]["Value"]
    return _api_key


def call_finnhub(path, params, opener=urllib.request.urlopen, sleep=time.sleep):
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


def to_records(ticker, articles, ingested_at, limit=MAX_PER_TICKER):
    """Map /company-news items to the data contract, newest first, at most `limit`."""
    out = []
    for a in sorted(articles or [], key=lambda a: a.get("datetime") or 0, reverse=True):
        if not a.get("id") or not (a.get("headline") or "").strip():
            continue
        out.append({
            "ticker": ticker,
            "news_id": int(a["id"]),
            "headline": a.get("headline", ""),
            "summary": a.get("summary", ""),
            "source": a.get("source", ""),
            "url": a.get("url", ""),
            "published_at": int(a.get("datetime") or 0),
            "ingested_at": ingested_at,
        })
        if len(out) >= limit:
            break
    return out


def handler(event, context):
    now = datetime.now(timezone.utc)
    ingested_at = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    today = now.strftime("%Y-%m-%d")
    yesterday = (now - timedelta(days=1)).strftime("%Y-%m-%d")
    tickers = [t.strip().upper() for t in os.environ["TICKERS"].split(",") if t.strip()]

    records, failures = [], 0
    for t in tickers:
        try:
            items = call_finnhub("company-news", {"symbol": t, "from": yesterday, "to": today})
        except Exception as e:
            failures += 1
            log.warning("ticker %s failed: %s", t, e)
            continue
        records.extend(to_records(t, items, ingested_at))

    if failures == len(tickers):
        raise RuntimeError("company-news failed for every ticker")

    key = f"bronze/news/ingest_date={today}/run-{now:%H%M%S}.jsonl"
    if records:
        s3.put_object(
            Bucket=os.environ["BUCKET"],
            Key=key,
            Body="\n".join(json.dumps(r) for r in records).encode(),
            ContentType="application/x-ndjson",
        )
    log.info("wrote %d articles to %s", len(records), key)
    return {"written": len(records), "key": key if records else None}

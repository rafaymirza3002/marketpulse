import io
import json
import logging
import urllib.error
from datetime import datetime, timezone

import pytest

from conftest import load

prices = load("src/lambdas/fetch_prices/app.py", "fetch_prices_app")
news = load("src/lambdas/fetch_news/app.py", "fetch_news_app")

SECRET = "sk-test-SECRET"


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture(autouse=True)
def fake_key(monkeypatch):
    monkeypatch.setattr(prices, "_api_key", SECRET)
    monkeypatch.setattr(news, "_api_key", SECRET)


def test_quote_maps_to_data_contract(fixtures):
    q = json.loads((fixtures / "quote_aapl.json").read_text())
    rec = prices.to_record("AAPL", q, "2026-12-08T18:00:03Z")
    assert rec == {
        "ticker": "AAPL", "price": 231.4, "day_open": 229.8, "day_high": 232.1, "day_low": 229.5,
        "prev_close": 230.2, "quote_time": 1765213200, "ingested_at": "2026-12-08T18:00:03Z",
    }


def test_unknown_symbol_is_skipped():
    assert prices.to_record("ZZZZ", {"c": 0, "h": 0, "l": 0, "o": 0, "pc": 0, "t": 0}, "x") is None


def test_bronze_key_layout():
    now = datetime(2026, 12, 8, 18, 0, 3, tzinfo=timezone.utc)
    assert prices.bronze_key("prices", now) == "bronze/prices/ingest_date=2026-12-08/run-180003.jsonl"


def test_retry_once_on_429_then_succeeds():
    calls, sleeps = [], []

    def opener(url, timeout):
        calls.append(url)
        if len(calls) == 1:
            raise urllib.error.HTTPError(url, 429, "rate", {}, None)
        return FakeResp(b'{"c": 1}')

    assert prices.call_finnhub("quote", {"symbol": "AAPL"}, opener=opener, sleep=sleeps.append) == {"c": 1}
    assert len(calls) == 2 and sleeps == [2]


def test_http_error_never_exposes_url_or_key(caplog):
    def opener(url, timeout):
        raise urllib.error.HTTPError(url, 401, "unauthorized", {}, None)

    with pytest.raises(RuntimeError) as exc:
        prices.call_finnhub("quote", {"symbol": "AAPL"}, opener=opener)
    assert SECRET not in str(exc.value) and "finnhub.io" not in str(exc.value)
    assert exc.value.__cause__ is None  # 'from None' drops the HTTPError that holds the URL


def test_handler_logs_never_contain_key(monkeypatch, caplog):
    monkeypatch.setenv("TICKERS", "AAPL,ZZZZ")
    monkeypatch.setenv("BUCKET", "b")
    put = {}
    monkeypatch.setattr(prices.s3, "put_object", lambda **kw: put.update(kw))
    replies = {"AAPL": {"c": 10, "o": 9, "h": 11, "l": 8, "pc": 9.5, "t": 1}, "ZZZZ": {"c": 0}}
    monkeypatch.setattr(prices, "call_finnhub", lambda path, params: replies[params["symbol"]])
    with caplog.at_level(logging.DEBUG):
        out = prices.handler({}, None)
    assert out["written"] == 1 and put["Key"].startswith("bronze/prices/ingest_date=")
    assert SECRET not in caplog.text


def test_news_mapping_sorts_skips_empty_and_limits(fixtures):
    items = json.loads((fixtures / "company_news_aapl.json").read_text())
    recs = news.to_records("AAPL", items, "t")
    assert [r["news_id"] for r in recs] == [102, 101]  # newest first, empty headline dropped
    assert set(recs[0]) == {"ticker", "news_id", "headline", "summary", "source", "url", "published_at", "ingested_at"}
    many = [{"id": i, "headline": f"h{i}", "datetime": i} for i in range(1, 50)]
    assert len(news.to_records("AAPL", many, "t")) == 20

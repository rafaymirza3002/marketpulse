"""Spark tests for the Glue transforms. Need pyspark + Java: they run in CI (ubuntu has Java)
and are skipped on a laptop without Java."""
import shutil

import pytest

pyspark = pytest.importorskip("pyspark")
if not shutil.which("java"):
    pytest.skip("Java not installed", allow_module_level=True)

from conftest import load  # noqa: E402

b2s = load("src/glue/bronze_to_silver.py", "bronze_to_silver")
s2g = load("src/glue/silver_to_gold.py", "silver_to_gold")


@pytest.fixture(scope="module")
def spark():
    from pyspark.sql import SparkSession
    s = (SparkSession.builder.master("local[1]").appName("mp-tests")
         .config("spark.sql.session.timeZone", "UTC").getOrCreate())
    yield s
    s.stop()


def test_silver_prices_dedupes_and_drops_bad(spark):
    rows = [
        {"ticker": " aapl ", "price": 10, "day_open": 9, "day_high": 11, "day_low": 8, "prev_close": 9.5, "quote_time": 1765213200},
        {"ticker": "AAPL", "price": 10, "day_open": 9, "day_high": 11, "day_low": 8, "prev_close": 9.5, "quote_time": 1765213200},
        {"ticker": "MSFT", "price": 0, "day_open": 1, "day_high": 1, "day_low": 1, "prev_close": 1, "quote_time": 1765213200},
        {"ticker": "NVDA", "price": None, "day_open": 1, "day_high": 1, "day_low": 1, "prev_close": 1, "quote_time": 1765213200},
    ]
    out = b2s.clean_prices(spark.createDataFrame(rows), "2026-12-08").collect()
    assert len(out) == 1
    r = out[0]
    assert r.ticker == "AAPL" and r.trade_date == "2026-12-08" and r.ingest_date == "2026-12-08"


def test_gold_latest_quote_wins_and_pct_change(spark):
    prices = spark.createDataFrame([
        ("AAPL", 100.0, 1.0, 1.0, 1.0, 100.0, 1, "2026-12-04", "2026-12-04"),
        ("AAPL", 110.0, 1.0, 1.0, 1.0, 100.0, 2, "2026-12-04", "2026-12-05"),  # Friday close, ingested Saturday
        ("AAPL", 90.0, 1.0, 1.0, 1.0, 100.0, 0, "2026-12-01", "2026-12-01"),   # before window
    ], "ticker string, price double, day_open double, day_high double, day_low double, prev_close double, "
       "quote_time bigint, trade_date string, ingest_date string")
    sent = spark.createDataFrame([
        (1, "AAPL", "2026-12-04", "positive", 0.8, "lexicon", "2026-12-04"),
        (1, "AAPL", "2026-12-04", "positive", 0.8, "lexicon", "2026-12-05"),  # same article twice
        (2, "AAPL", "2026-12-04", "negative", -0.4, "lexicon", "2026-12-05"),
    ], s2g.SENTIMENT_SCHEMA)
    w = s2g.window_start("2026-12-07")
    assert w == "2026-12-04"
    g = s2g.build_gold(prices, sent, w).collect()
    assert len(g) == 1
    r = g[0]
    assert r.close == 110.0 and r.pct_change == 10.0
    assert r.headline_count == 2 and r.pos_count == 1 and r.neg_count == 1
    assert abs(r.avg_score - 0.2) < 1e-9

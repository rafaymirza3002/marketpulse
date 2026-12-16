"""Run the guide's 'Check it works' queries against Athena and print PASS/FAIL.
    python scripts/verify.py 2026-12-15
"""
import sys

import awswrangler as wr
import boto3

d = sys.argv[1]
sess = boto3.Session(profile_name="marketpulse", region_name="ap-southeast-2")


def q(sql):
    return wr.athena.read_sql_query(sql, database="marketpulse", workgroup="marketpulse",
                                    boto3_session=sess, ctas_approach=False)


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")
    return ok


results = []
bronze = q(f"SELECT count(*) n FROM bronze_prices WHERE ingest_date='{d}'").n[0]
silver = q(f"SELECT count(*) n FROM silver_prices WHERE ingest_date='{d}'").n[0]
results.append(check("silver_prices <= bronze_prices", 0 < silver <= bronze, f"bronze={bronze} silver={silver}"))

dupes = q(f"SELECT ticker, quote_time FROM silver_prices WHERE ingest_date='{d}' "
          "GROUP BY ticker, quote_time HAVING count(*) > 1")
results.append(check("no duplicate (ticker, quote_time)", dupes.empty))

bn = q(f"SELECT count(*) n FROM bronze_news WHERE ingest_date='{d}'").n[0]
sn = q(f"SELECT count(*) n FROM silver_news WHERE ingest_date='{d}'").n[0]
nd = q(f"SELECT count(*) n FROM (SELECT news_id, ticker FROM silver_news WHERE ingest_date='{d}' "
       "GROUP BY 1,2 HAVING count(*)>1)").n[0]
results.append(check("silver_news deduped", 0 < sn <= bn and nd == 0, f"bronze={bn} silver={sn}"))

sent = q(f"SELECT sentiment, method, count(*) n FROM silver_news_sentiment WHERE ingest_date='{d}' GROUP BY 1,2")
results.append(check("every silver headline scored", sent.n.sum() == sn, sent.to_dict("records")))

gold = q("SELECT * FROM gold_daily_ticker_summary WHERE trade_date >= date_format(date_add('day', -7, current_date), '%Y-%m-%d')")
results.append(check("gold has rows", not gold.empty, f"{len(gold)} rows, trade_dates={sorted(gold.trade_date.unique())}"))

# hand-check pct_change for one ticker from silver
g = gold.sort_values(["trade_date", "ticker"]).iloc[-1]
s = q(f"SELECT price, prev_close FROM silver_prices WHERE ticker='{g.ticker}' AND trade_date='{g.trade_date}' "
      "ORDER BY quote_time DESC LIMIT 1").iloc[0]
expected = round((s.price - s.prev_close) / s.prev_close * 100, 2)
gp = g["pct_change"]  # g.pct_change would be the pandas method
results.append(check("pct_change matches hand calc", abs(expected - gp) < 1e-9,
                     f"{g.ticker} {g.trade_date}: gold={gp} hand={expected}"))

for view in ("v_price_vs_sentiment", "v_most_negative", "v_sentiment_next_day"):
    n = len(q(f"SELECT * FROM {view} LIMIT 50"))
    results.append(check(f"view {view} queries", True, f"{n} rows"))

print(gold[["trade_date", "ticker", "close", "pct_change", "headline_count", "avg_score", "pos_count", "neg_count"]]
      .to_string(index=False))
sys.exit(0 if all(results) else 1)

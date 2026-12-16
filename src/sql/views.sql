-- Run by scripts/create_views.py after terraform apply (one statement per block, separated by ';').

CREATE OR REPLACE VIEW marketpulse.v_price_vs_sentiment AS
SELECT trade_date, ticker, close, pct_change, headline_count, avg_score
FROM marketpulse.gold_daily_ticker_summary;

CREATE OR REPLACE VIEW marketpulse.v_most_negative AS
SELECT DISTINCT s.published_date, s.ticker, s.score, s.method, n.headline, n.url
FROM marketpulse.silver_news_sentiment s
JOIN marketpulse.silver_news n ON s.news_id = n.news_id AND s.ticker = n.ticker
WHERE s.score <= -0.5;

CREATE OR REPLACE VIEW marketpulse.v_sentiment_next_day AS
WITH g AS (
  SELECT ticker, trade_date, avg_score,
         LEAD(pct_change) OVER (PARTITION BY ticker ORDER BY trade_date) AS next_day_pct
  FROM marketpulse.gold_daily_ticker_summary
)
SELECT ticker, corr(avg_score, next_day_pct) AS correlation, count(*) AS days
FROM g
WHERE avg_score IS NOT NULL AND next_day_pct IS NOT NULL
GROUP BY ticker;

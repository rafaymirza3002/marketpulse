-- Reference DDL. Terraform (infra/modules/lake/tables.tf) creates these exact tables in the
-- Glue Data Catalog with partition projection; this file is the readable equivalent.
-- Bucket: marketpulse-rafay-3002 (ap-southeast-2).

CREATE EXTERNAL TABLE marketpulse.bronze_prices (
  ticker string, price double, day_open double, day_high double, day_low double,
  prev_close double, quote_time bigint, ingested_at string
)
PARTITIONED BY (ingest_date string)
ROW FORMAT SERDE 'org.openx.data.jsonserde.JsonSerDe'
LOCATION 's3://marketpulse-rafay-3002/bronze/prices/'
TBLPROPERTIES (
  'projection.enabled'='true', 'projection.ingest_date.type'='date',
  'projection.ingest_date.format'='yyyy-MM-dd', 'projection.ingest_date.range'='2026-12-01,NOW',
  'projection.ingest_date.interval'='1', 'projection.ingest_date.interval.unit'='DAYS',
  'storage.location.template'='s3://marketpulse-rafay-3002/bronze/prices/ingest_date=${ingest_date}/'
);

CREATE EXTERNAL TABLE marketpulse.bronze_news (
  ticker string, news_id bigint, headline string, summary string, source string,
  url string, published_at bigint, ingested_at string
)
PARTITIONED BY (ingest_date string)
ROW FORMAT SERDE 'org.openx.data.jsonserde.JsonSerDe'
LOCATION 's3://marketpulse-rafay-3002/bronze/news/'
TBLPROPERTIES ( /* same projection, path bronze/news/ */ );

CREATE EXTERNAL TABLE marketpulse.silver_prices (
  ticker string, price double, day_open double, day_high double, day_low double,
  prev_close double, quote_time bigint, quote_ts timestamp, trade_date string
)
PARTITIONED BY (ingest_date string) STORED AS PARQUET
LOCATION 's3://marketpulse-rafay-3002/silver/prices/';

CREATE EXTERNAL TABLE marketpulse.silver_news (
  ticker string, news_id bigint, headline string, summary string, source string,
  url string, published_at bigint, published_date string
)
PARTITIONED BY (ingest_date string) STORED AS PARQUET
LOCATION 's3://marketpulse-rafay-3002/silver/news/';

CREATE EXTERNAL TABLE marketpulse.silver_news_sentiment (
  news_id bigint, ticker string, published_date string, sentiment string, score double,
  method string  -- 'bedrock' or 'lexicon' (fallback when the Bedrock quota is 0)
)
PARTITIONED BY (ingest_date string) STORED AS PARQUET
LOCATION 's3://marketpulse-rafay-3002/silver/news_sentiment/';

CREATE EXTERNAL TABLE marketpulse.gold_daily_ticker_summary (
  ticker string, close double, day_open double, day_high double, day_low double,
  prev_close double, pct_change double, headline_count bigint, avg_score double,
  pos_count bigint, neg_count bigint
)
PARTITIONED BY (trade_date string) STORED AS PARQUET
LOCATION 's3://marketpulse-rafay-3002/gold/daily_ticker_summary/';

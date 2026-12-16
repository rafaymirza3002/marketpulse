"""mp-silver-to-gold: one row per ticker per trade date, prices joined with sentiment.

Args: --bucket, --process_date (d). Rebuilds trade dates w..d where w = d - 3 days.
Late-arriving data: quotes for Friday keep arriving until Monday, so each run re-reads the
last four ingest_date partitions of silver. Every row for trade date X arrives on day X or
later, so for X >= w all of its rows are inside the window read.
"""
from datetime import datetime, timedelta

from pyspark.sql import Window
from pyspark.sql import functions as F

LOOKBACK_DAYS = 3


def window_start(d):
    return (datetime.strptime(d, "%Y-%m-%d") - timedelta(days=LOOKBACK_DAYS)).strftime("%Y-%m-%d")


def daily_close(prices):
    """Latest quote per (ticker, trade_date) is the close."""
    w = Window.partitionBy("ticker", "trade_date").orderBy(F.desc("quote_time"))
    return (
        prices.withColumn("rn", F.row_number().over(w))
        .filter("rn = 1")
        .select(
            "ticker", "trade_date",
            F.col("price").alias("close"), "day_open", "day_high", "day_low", "prev_close",
        )
        .withColumn(
            "pct_change",
            F.when(F.col("prev_close") > 0,
                   F.round((F.col("close") - F.col("prev_close")) / F.col("prev_close") * 100, 2)),
        )
    )


def daily_sentiment(sentiment):
    """Same article scored on several days -> keep one; then aggregate per ticker/day."""
    return (
        sentiment.dropDuplicates(["news_id", "ticker"])
        .groupBy("ticker", "published_date")
        .agg(
            F.count("*").alias("headline_count"),
            F.avg("score").alias("avg_score"),
            F.sum(F.when(F.col("sentiment") == "positive", 1).otherwise(0)).cast("bigint").alias("pos_count"),
            F.sum(F.when(F.col("sentiment") == "negative", 1).otherwise(0)).cast("bigint").alias("neg_count"),
        )
    )


def build_gold(prices, sentiment, w):
    p = daily_close(prices)
    s = daily_sentiment(sentiment)
    g = (
        p.join(s, (p.ticker == s.ticker) & (p.trade_date == s.published_date), "left")
        .select(p["*"], "headline_count", "avg_score", "pos_count", "neg_count")
        .fillna(0, subset=["headline_count", "pos_count", "neg_count"])
        .withColumn("headline_count", F.col("headline_count").cast("bigint"))
        .filter(F.col("trade_date") >= w)
    )
    return g.select(
        "ticker", "close", "day_open", "day_high", "day_low", "prev_close", "pct_change",
        "headline_count", "avg_score", "pos_count", "neg_count", "trade_date",
    )


def read_window(spark, path, w, d, empty_schema):
    try:
        df = spark.read.parquet(path)
    except Exception as e:  # folder does not exist yet
        if "PATH_NOT_FOUND" in str(e) or "Path does not exist" in str(e) or "Unable to infer schema" in str(e):
            return spark.createDataFrame([], empty_schema)
        raise
    return df.filter((F.col("ingest_date") >= w) & (F.col("ingest_date") <= d))


SENTIMENT_SCHEMA = ("news_id bigint, ticker string, published_date string, sentiment string, "
                    "score double, method string, ingest_date string")
PRICES_SCHEMA = ("ticker string, price double, day_open double, day_high double, day_low double, "
                 "prev_close double, quote_time bigint, quote_ts timestamp, trade_date string, ingest_date string")


def main():
    import sys

    from awsglue.context import GlueContext
    from awsglue.job import Job
    from awsglue.utils import getResolvedOptions
    from pyspark.context import SparkContext

    args = getResolvedOptions(sys.argv, ["JOB_NAME", "bucket", "process_date"])
    sc = SparkContext()
    glue = GlueContext(sc)
    spark = glue.spark_session
    spark.conf.set("spark.sql.sources.partitionOverwriteMode", "dynamic")
    spark.conf.set("spark.sql.sources.partitionColumnTypeInference.enabled", "false")
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    job = Job(glue)
    job.init(args["JOB_NAME"], args)

    bucket, d = args["bucket"], args["process_date"]
    w = window_start(d)
    prices = read_window(spark, f"s3://{bucket}/silver/prices/", w, d, PRICES_SCHEMA)
    sentiment = read_window(spark, f"s3://{bucket}/silver/news_sentiment/", w, d, SENTIMENT_SCHEMA)

    gold = build_gold(prices, sentiment, w)
    gold.write.mode("overwrite").partitionBy("trade_date").parquet(f"s3://{bucket}/gold/daily_ticker_summary/")
    print(f"gold rebuilt for trade dates {w}..{d}: {gold.count()} rows")
    job.commit()


if __name__ == "__main__":
    main()

"""mp-bronze-to-silver: one day of raw JSON Lines -> clean, typed, de-duplicated Parquet.

Args: --bucket, --process_date (YYYY-MM-DD). Writes silver/prices and silver/news,
partitioned by ingest_date, using dynamic partition overwrite (idempotent: rerunning a
day replaces exactly that day's partition).
"""
from pyspark.sql import functions as F

PRICE_COLS = ["price", "day_open", "day_high", "day_low", "prev_close"]


def clean_prices(df, d):
    df = df.withColumn("ticker", F.upper(F.trim(F.col("ticker"))))
    for c in PRICE_COLS:
        df = df.withColumn(c, F.col(c).cast("double"))
    df = (
        df.withColumn("quote_time", F.col("quote_time").cast("bigint"))
        .filter(F.col("price").isNotNull() & (F.col("price") > 0) & F.col("ticker").isNotNull())
        .withColumn("quote_ts", F.from_unixtime("quote_time").cast("timestamp"))
        .withColumn("trade_date", F.date_format("quote_ts", "yyyy-MM-dd"))
        .dropDuplicates(["ticker", "quote_time"])
        .withColumn("ingest_date", F.lit(d))
    )
    return df.select("ticker", *PRICE_COLS, "quote_time", "quote_ts", "trade_date", "ingest_date")


def clean_news(df, d):
    df = (
        df.withColumn("ticker", F.upper(F.trim(F.col("ticker"))))
        .withColumn("news_id", F.col("news_id").cast("bigint"))
        .withColumn("published_at", F.col("published_at").cast("bigint"))
        .filter(F.col("headline").isNotNull() & (F.trim(F.col("headline")) != "") & F.col("news_id").isNotNull())
        .dropDuplicates(["news_id", "ticker"])
        .withColumn("published_date", F.date_format(F.from_unixtime("published_at").cast("timestamp"), "yyyy-MM-dd"))
        .withColumn("ingest_date", F.lit(d))
    )
    return df.select("ticker", "news_id", "headline", "summary", "source", "url",
                     "published_at", "published_date", "ingest_date")


def prefix_has_files(s3, bucket, prefix):
    return s3.list_objects_v2(Bucket=bucket, Prefix=prefix, MaxKeys=1).get("KeyCount", 0) > 0


def main():
    import sys

    import boto3
    from awsglue.context import GlueContext
    from awsglue.job import Job
    from awsglue.utils import getResolvedOptions
    from pyspark.context import SparkContext

    args = getResolvedOptions(sys.argv, ["JOB_NAME", "bucket", "process_date"])
    sc = SparkContext()
    glue = GlueContext(sc)
    spark = glue.spark_session
    spark.conf.set("spark.sql.sources.partitionOverwriteMode", "dynamic")
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    job = Job(glue)
    job.init(args["JOB_NAME"], args)

    bucket, d = args["bucket"], args["process_date"]
    s3 = boto3.client("s3")

    for dataset, clean in (("prices", clean_prices), ("news", clean_news)):
        prefix = f"bronze/{dataset}/ingest_date={d}/"
        if not prefix_has_files(s3, bucket, prefix):
            print(f"no bronze {dataset} for {d}; skipping")
            continue
        out = clean(spark.read.json(f"s3://{bucket}/{prefix}"), d)
        out.write.mode("overwrite").partitionBy("ingest_date").parquet(f"s3://{bucket}/silver/{dataset}/")
        print(f"silver {dataset} {d}: {out.count()} rows")

    job.commit()


if __name__ == "__main__":
    main()

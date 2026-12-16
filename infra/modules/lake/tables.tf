# All catalog tables use partition projection: Athena computes partitions from the date
# pattern, so no crawler or MSCK REPAIR is ever needed (src/sql/tables.sql is the readable DDL).

locals {
  json_fmt = {
    input  = "org.apache.hadoop.mapred.TextInputFormat"
    output = "org.apache.hadoop.hive.ql.io.HiveIgnoreKeyTextOutputFormat"
    serde  = "org.openx.data.jsonserde.JsonSerDe"
  }
  parquet_fmt = {
    input  = "org.apache.hadoop.hive.ql.io.parquet.MapredParquetInputFormat"
    output = "org.apache.hadoop.hive.ql.io.parquet.MapredParquetOutputFormat"
    serde  = "org.apache.hadoop.hive.ql.io.parquet.serde.ParquetHiveSerDe"
  }

  tables = {
    bronze_prices = {
      path = "bronze/prices", part = "ingest_date", fmt = local.json_fmt
      cols = [["ticker", "string"], ["price", "double"], ["day_open", "double"], ["day_high", "double"],
      ["day_low", "double"], ["prev_close", "double"], ["quote_time", "bigint"], ["ingested_at", "string"]]
    }
    bronze_news = {
      path = "bronze/news", part = "ingest_date", fmt = local.json_fmt
      cols = [["ticker", "string"], ["news_id", "bigint"], ["headline", "string"], ["summary", "string"],
      ["source", "string"], ["url", "string"], ["published_at", "bigint"], ["ingested_at", "string"]]
    }
    silver_prices = {
      path = "silver/prices", part = "ingest_date", fmt = local.parquet_fmt
      cols = [["ticker", "string"], ["price", "double"], ["day_open", "double"], ["day_high", "double"],
        ["day_low", "double"], ["prev_close", "double"], ["quote_time", "bigint"], ["quote_ts", "timestamp"],
      ["trade_date", "string"]]
    }
    silver_news = {
      path = "silver/news", part = "ingest_date", fmt = local.parquet_fmt
      cols = [["ticker", "string"], ["news_id", "bigint"], ["headline", "string"], ["summary", "string"],
      ["source", "string"], ["url", "string"], ["published_at", "bigint"], ["published_date", "string"]]
    }
    silver_news_sentiment = {
      path = "silver/news_sentiment", part = "ingest_date", fmt = local.parquet_fmt
      cols = [["news_id", "bigint"], ["ticker", "string"], ["published_date", "string"],
      ["sentiment", "string"], ["score", "double"], ["method", "string"]]
    }
    gold_daily_ticker_summary = {
      path = "gold/daily_ticker_summary", part = "trade_date", fmt = local.parquet_fmt
      cols = [["ticker", "string"], ["close", "double"], ["day_open", "double"], ["day_high", "double"],
        ["day_low", "double"], ["prev_close", "double"], ["pct_change", "double"],
        ["headline_count", "bigint"], ["avg_score", "double"], ["pos_count", "bigint"],
      ["neg_count", "bigint"]]
    }
  }
}

resource "aws_glue_catalog_table" "t" {
  for_each      = local.tables
  name          = each.key
  database_name = aws_glue_catalog_database.mp.name
  table_type    = "EXTERNAL_TABLE"

  parameters = {
    "EXTERNAL"                                    = "TRUE"
    "classification"                              = each.value.fmt == local.json_fmt ? "json" : "parquet"
    "projection.enabled"                          = "true"
    "projection.${each.value.part}.type"          = "date"
    "projection.${each.value.part}.format"        = "yyyy-MM-dd"
    "projection.${each.value.part}.range"         = "2026-12-01,NOW"
    "projection.${each.value.part}.interval"      = "1"
    "projection.${each.value.part}.interval.unit" = "DAYS"
    "storage.location.template"                   = "s3://${aws_s3_bucket.lake.bucket}/${each.value.path}/${each.value.part}=$${${each.value.part}}/"
  }

  partition_keys {
    name = each.value.part
    type = "string"
  }

  storage_descriptor {
    location      = "s3://${aws_s3_bucket.lake.bucket}/${each.value.path}/"
    input_format  = each.value.fmt.input
    output_format = each.value.fmt.output
    ser_de_info { serialization_library = each.value.fmt.serde }

    dynamic "columns" {
      for_each = each.value.cols
      content {
        name = columns.value[0]
        type = columns.value[1]
      }
    }
  }
}

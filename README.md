# MarketPulse

**A serverless ETL pipeline and data lake on AWS that asks one question every night: does news sentiment move the stock price?**

It collects quotes and headlines for 7 US stocks every few hours, refines them nightly through a
bronze → silver → gold medallion lake, scores every headline's sentiment, checks data quality, emails the
result, and serves the answer through Athena SQL and a Streamlit dashboard. Everything is Terraform.

```
EventBridge Scheduler ─▶ Lambda (fetch prices 6h / news 3h) ─▶ Finnhub API
          │                         │  key from SSM SecureString
          │                         ▼
          │        S3 lake ── bronze/ raw JSON Lines (never edited)
          │                   silver/ clean Parquet + sentiment
          │                   gold/   one row per ticker per day
          ▼
 01:00 UTC Step Functions: resolve date → Glue (bronze→silver) → Lambda sentiment
                           → Glue (silver→gold) → Athena quality check → SNS email
                                    │
 Glue Data Catalog (partition projection) ─▶ Athena (100 MB cap) ─▶ Streamlit dashboard
 CloudWatch alarms + SNS on any failure
```

## The medallion layers (real rows from 2026-12-15)

| Layer | Path | Example |
|---|---|---|
| Bronze | `bronze/prices/ingest_date=2026-12-15/run-203656.jsonl` | `{"ticker":"AAPL","price":329.44,"prev_close":332.67,"quote_time":1797366987,...}` |
| Silver | `silver/prices/ingest_date=2026-12-15/*.parquet` | typed, de-duplicated on (ticker, quote_time), plus `quote_ts`, `trade_date` |
| Gold | `gold/daily_ticker_summary/trade_date=2026-12-15/` | `AAPL close 329.44 pct_change -0.97 headline_count 20 avg_score 0.00 pos 3 neg 3` |

## Design decisions

- **Region ap-southeast-2 (Sydney).** The Free-plan project is locked to Sydney; every service used is available there.
- **Bedrock with a graceful fallback.** Sentiment uses Amazon Nova Micro (`apac.` inference profile, 50 headlines
  per call, temperature 0). This Free-plan account has a Bedrock quota of **0 tokens/minute**, so in `auto` mode the
  Lambda catches the throttling error and scores with a small finance word list instead. Every row records its
  `method` (`bedrock` / `lexicon`); once a quota increase is granted, Bedrock takes over with no code change.
  The word list is deliberately simple; treat its scores as a placeholder.
- **Partition projection instead of crawlers.** Athena computes date partitions from a pattern, so new days appear
  for free and no crawler (≈ $0.15/run) is ever scheduled.
- **Ingest-date partitions + a 4-day gold look-back.** Friday's quotes keep arriving until Monday (late-arriving
  data). Silver is partitioned by `ingest_date` so each nightly run owns exactly one partition; gold re-reads the last
  4 days and rebuilds those trade dates.
- **Idempotent overwrites.** Dynamic partition overwrite in Spark and `overwrite_partitions` in awswrangler: rerunning a
  day replaces exactly that day, so any bad day can be backfilled safely.
- **Glue Flex, 2 × G.1X, 0 retries, 10-min timeout.** The smallest, cheapest Spark job. Failures are bugs; Step
  Functions sends the failure email rather than paying to retry them.
- **No Firehose / Comprehend.** Not available on the Free plan.
- **API key never in code or state.** Created by hand as an SSM SecureString; Terraform only references its name;
  the Lambdas never log the request URL (tested).
- **Least-privilege roles per component.** Ingest can only write `bronze/`; sentiment only `silver/news_sentiment/`;
  Glue cannot touch bronze for writing.

## Data quality

- Nightly Athena check: `silver_prices` for the day must be non-empty with no null prices, else the run fails and emails.
- `scripts/verify.py <date>` runs the guide's checks: silver ≤ bronze, no duplicate `(ticker, quote_time)`, news
  de-duplicated, every headline scored, gold present, `pct_change` equal to a hand calculation, all views query.

## Cost (estimates; Free plan credits)

| Item | Per run | Per month |
|---|---|---|
| Fetch Lambdas (12 runs/day), S3, Scheduler, SNS, alarms | free tier | ≈ $0 |
| Glue: 2 Flex jobs × 2 DPU × ~2–3 min | ≈ $0.04 / night | ≈ $1.20 |
| Athena | KB scanned | < $0.01 |
| Bedrock Nova Micro (when quota allows) | fraction of a cent | < $0.10 |
| At 50 tickers | same Glue cost (data is still tiny) | ≈ $1.30 |

## Run it

```powershell
# one-time
.\scripts\bootstrap_state.ps1                      # private, versioned Terraform state bucket
cd infra; copy terraform.tfvars.example terraform.tfvars   # set alert_email
$env:AWS_PROFILE = "marketpulse"
terraform init; terraform plan -out tfplan; terraform apply tfplan
cd ..; python scripts\create_views.py

# operate
.\scripts\run_pipeline.ps1 -Date 2026-12-15        # backfill / rerun any day
python scripts\verify.py 2026-12-15                 # data-quality checks
streamlit run dashboard\app.py                      # dashboard on localhost:8501
pytest -q                                           # unit tests (Spark tests need Java; they run in CI)

# teardown
cd infra; terraform destroy                          # bucket has force_destroy: data goes too
```

Switches in `terraform.tfvars`: `nightly_enabled = false` (stop Glue costs), `ingest_enabled = false` (pause
collection), `sentiment_mode = "bedrock" | "lexicon" | "auto"`, `github_repo = "you/marketpulse"` (creates the
OIDC deploy role for `.github/workflows`).

## Layout

```
src/lambdas/   fetch_prices  fetch_news  score_sentiment  resolve_date
src/glue/      bronze_to_silver.py  silver_to_gold.py
src/sql/       tables.sql (reference DDL)  views.sql
src/statemachine/pipeline.asl.json
infra/         Terraform: modules lake, ingest, transform, orchestrate, monitoring (+ optional GitHub OIDC)
dashboard/     Streamlit app
scripts/       bootstrap_state, run_pipeline, create_views, verify
tests/         pytest + fixtures
```

## What I'd add next

Glue Data Quality rules, Apache Iceberg tables (MERGE instead of partition overwrite), more tickers,
a proper finance sentiment model once Bedrock quota is granted, and a longer history before reading anything
into the correlation. **Correlation is not causation, and weeks of daily data is a tiny sample.**

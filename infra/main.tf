data "aws_caller_identity" "me" {}

locals {
  account_id = data.aws_caller_identity.me.account_id
  src        = "${path.root}/../src"
  build      = "${path.root}/build"
}

module "lake" {
  source      = "./modules/lake"
  bucket_name = var.bucket_name
}

module "monitoring" {
  source            = "./modules/monitoring"
  alert_email       = var.alert_email
  state_machine_arn = module.orchestrate.state_machine_arn
  ingest_functions  = module.ingest.function_names
}

module "ingest" {
  source      = "./modules/ingest"
  region      = var.region
  account_id  = local.account_id
  bucket_name = module.lake.bucket_name
  bucket_arn  = module.lake.bucket_arn
  tickers     = var.tickers
  param_name  = var.finnhub_param_name
  src_dir     = "${local.src}/lambdas"
  build_dir   = local.build
  enabled     = var.ingest_enabled
}

module "transform" {
  source           = "./modules/transform"
  region           = var.region
  account_id       = local.account_id
  bucket_name      = module.lake.bucket_name
  bucket_arn       = module.lake.bucket_arn
  src_dir          = local.src
  build_dir        = local.build
  model_id         = var.model_id
  sentiment_mode   = var.sentiment_mode
  pandas_layer_arn = var.pandas_layer_arn
}

module "orchestrate" {
  source               = "./modules/orchestrate"
  region               = var.region
  account_id           = local.account_id
  bucket_name          = module.lake.bucket_name
  bucket_arn           = module.lake.bucket_arn
  database_name        = module.lake.database_name
  src_dir              = local.src
  build_dir            = local.build
  topic_arn            = module.monitoring.topic_arn
  bronze_to_silver_job = module.transform.bronze_to_silver_job
  silver_to_gold_job   = module.transform.silver_to_gold_job
  score_sentiment_fn   = module.transform.score_sentiment_fn
  score_sentiment_arn  = module.transform.score_sentiment_arn
  nightly_enabled      = var.nightly_enabled
}

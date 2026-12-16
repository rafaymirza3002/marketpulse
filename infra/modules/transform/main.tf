variable "region" { type = string }
variable "account_id" { type = string }
variable "bucket_name" { type = string }
variable "bucket_arn" { type = string }
variable "src_dir" { type = string }
variable "build_dir" { type = string }
variable "model_id" { type = string }
variable "sentiment_mode" { type = string }
variable "pandas_layer_arn" { type = string }

locals {
  jobs = {
    "mp-bronze-to-silver" = "bronze_to_silver.py"
    "mp-silver-to-gold"   = "silver_to_gold.py"
  }
}

# ================= Glue =================
resource "aws_iam_role" "glue" {
  name = "mp-glue-role"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "glue.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy_attachment" "glue_service" {
  role       = aws_iam_role.glue.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSGlueServiceRole"
}

resource "aws_iam_role_policy" "glue_data" {
  name = "mp-glue-data"
  role = aws_iam_role.glue.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = "s3:ListBucket", Resource = var.bucket_arn },
      { Effect = "Allow", Action = "s3:GetObject",
      Resource = ["${var.bucket_arn}/bronze/*", "${var.bucket_arn}/silver/*", "${var.bucket_arn}/artifacts/*"] },
      # *_$folder$ are empty marker objects Glue's S3 connector writes beside each output folder
      { Effect = "Allow", Action = ["s3:PutObject", "s3:DeleteObject"],
        Resource = ["${var.bucket_arn}/silver/*", "${var.bucket_arn}/gold/*",
      "${var.bucket_arn}/silver_$folder$", "${var.bucket_arn}/gold_$folder$"] },
    ]
  })
}

# Glue's own log groups (created here so they get 7-day retention instead of forever)
resource "aws_cloudwatch_log_group" "glue" {
  for_each          = toset(["/aws-glue/jobs/output", "/aws-glue/jobs/error", "/aws-glue/jobs/logs-v2"])
  name              = each.key
  retention_in_days = 7
}

resource "aws_s3_object" "script" {
  for_each = local.jobs
  bucket   = var.bucket_name
  key      = "artifacts/glue/${each.value}"
  source   = "${var.src_dir}/glue/${each.value}"
  etag     = filemd5("${var.src_dir}/glue/${each.value}")
}

resource "aws_glue_job" "job" {
  for_each          = local.jobs
  name              = each.key
  role_arn          = aws_iam_role.glue.arn
  glue_version      = "5.0"
  worker_type       = "G.1X"
  number_of_workers = 2      # smallest Spark job: 2 DPU
  execution_class   = "FLEX" # spare capacity, cheaper; may queue briefly
  max_retries       = 0      # a failure is usually a bug; Step Functions handles failure
  timeout           = 10     # minutes
  command {
    name            = "glueetl"
    python_version  = "3"
    script_location = "s3://${var.bucket_name}/${aws_s3_object.script[each.key].key}"
  }
  default_arguments = {
    "--bucket"                           = var.bucket_name
    "--process_date"                     = "2026-12-16" # overridden by the pipeline
    "--job-language"                     = "python"
    "--job-bookmark-option"              = "job-bookmark-disable"
    "--enable-continuous-cloudwatch-log" = "true"
  }
  depends_on = [aws_cloudwatch_log_group.glue]
}

# ================= Sentiment Lambda =================
resource "aws_iam_role" "sentiment" {
  name = "mp-sentiment-role"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "lambda.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy_attachment" "sentiment_logs" {
  role       = aws_iam_role.sentiment.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy" "sentiment" {
  name = "mp-sentiment-access"
  role = aws_iam_role.sentiment.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = "s3:ListBucket", Resource = var.bucket_arn },
      { Effect = "Allow", Action = "s3:GetObject", Resource = "${var.bucket_arn}/silver/news/*" },
      { Effect = "Allow", Action = ["s3:PutObject", "s3:DeleteObject", "s3:GetObject"],
      Resource = "${var.bucket_arn}/silver/news_sentiment/*" },
      { Effect = "Allow", Action = "bedrock:InvokeModel",
        Resource = ["arn:aws:bedrock:*::foundation-model/amazon.nova-*",
      "arn:aws:bedrock:*:${var.account_id}:inference-profile/*"] },
    ]
  })
}

data "archive_file" "sentiment" {
  type             = "zip"
  source_dir       = "${var.src_dir}/lambdas/score_sentiment"
  output_path      = "${var.build_dir}/mp-score-sentiment.zip"
  excludes         = ["__pycache__"]
  output_file_mode = "0666" # same zip bytes on Windows and Linux CI
}

resource "aws_cloudwatch_log_group" "sentiment" {
  name              = "/aws/lambda/mp-score-sentiment"
  retention_in_days = 7
}

resource "aws_lambda_function" "sentiment" {
  function_name    = "mp-score-sentiment"
  role             = aws_iam_role.sentiment.arn
  runtime          = "python3.13"
  architectures    = ["x86_64"]
  handler          = "app.handler"
  filename         = data.archive_file.sentiment.output_path
  source_code_hash = data.archive_file.sentiment.output_base64sha256
  memory_size      = 1024
  timeout          = 300
  layers           = [var.pandas_layer_arn]
  environment {
    variables = { BUCKET = var.bucket_name, MODEL_ID = var.model_id, SENTIMENT_MODE = var.sentiment_mode }
  }
  depends_on = [aws_cloudwatch_log_group.sentiment, aws_iam_role_policy_attachment.sentiment_logs]
}

output "bronze_to_silver_job" { value = aws_glue_job.job["mp-bronze-to-silver"].name }
output "silver_to_gold_job" { value = aws_glue_job.job["mp-silver-to-gold"].name }
output "score_sentiment_fn" { value = aws_lambda_function.sentiment.function_name }
output "score_sentiment_arn" { value = aws_lambda_function.sentiment.arn }

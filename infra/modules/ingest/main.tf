variable "region" { type = string }
variable "account_id" { type = string }
variable "bucket_name" { type = string }
variable "bucket_arn" { type = string }
variable "tickers" { type = string }
variable "param_name" { type = string }
variable "src_dir" { type = string }
variable "build_dir" { type = string }
variable "enabled" { type = bool }

locals {
  fns = {
    "mp-fetch-prices" = { dir = "fetch_prices", memory = 128, timeout = 30, rate = "rate(6 hours)" }
    "mp-fetch-news"   = { dir = "fetch_news", memory = 256, timeout = 60, rate = "rate(3 hours)" }
  }
}

# ---- Lambda role: read the API key, write only into bronze/ ----
resource "aws_iam_role" "lambda" {
  name = "mp-lambda-role"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "lambda.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy_attachment" "logs" {
  role       = aws_iam_role.lambda.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy" "ingest" {
  name = "mp-ingest-access"
  role = aws_iam_role.lambda.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Sid = "ReadApiKey", Effect = "Allow", Action = "ssm:GetParameter",
      Resource = "arn:aws:ssm:${var.region}:${var.account_id}:parameter/marketpulse/*" },
      { Sid = "WriteBronze", Effect = "Allow", Action = "s3:PutObject", Resource = "${var.bucket_arn}/bronze/*" },
    ]
  })
}

# ---- Functions ----
data "archive_file" "fn" {
  for_each         = local.fns
  type             = "zip"
  source_dir       = "${var.src_dir}/${each.value.dir}"
  output_path      = "${var.build_dir}/${each.key}.zip"
  excludes         = ["__pycache__"]
  output_file_mode = "0666" # same zip bytes on Windows and Linux CI
}

resource "aws_cloudwatch_log_group" "fn" {
  for_each          = local.fns
  name              = "/aws/lambda/${each.key}"
  retention_in_days = 7
}

resource "aws_lambda_function" "fn" {
  for_each         = local.fns
  function_name    = each.key
  role             = aws_iam_role.lambda.arn
  runtime          = "python3.13"
  architectures    = ["x86_64"]
  handler          = "app.handler"
  filename         = data.archive_file.fn[each.key].output_path
  source_code_hash = data.archive_file.fn[each.key].output_base64sha256
  memory_size      = each.value.memory
  timeout          = each.value.timeout
  environment {
    variables = { BUCKET = var.bucket_name, TICKERS = var.tickers, PARAM_NAME = var.param_name }
  }
  depends_on = [aws_cloudwatch_log_group.fn, aws_iam_role_policy_attachment.logs]
}

# ---- Schedules ----
resource "aws_iam_role" "scheduler" {
  name = "mp-ingest-scheduler-role"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow", Principal = { Service = "scheduler.amazonaws.com" }, Action = "sts:AssumeRole"
      Condition = { StringEquals = { "aws:SourceAccount" = var.account_id } }
    }]
  })
}

resource "aws_iam_role_policy" "scheduler" {
  name = "invoke-fetch-functions"
  role = aws_iam_role.scheduler.id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = "lambda:InvokeFunction", Resource = [for f in aws_lambda_function.fn : f.arn] }]
  })
}

resource "aws_scheduler_schedule" "fn" {
  for_each            = local.fns
  name                = each.key
  schedule_expression = each.value.rate
  state               = var.enabled ? "ENABLED" : "DISABLED"
  flexible_time_window { mode = "OFF" }
  target {
    arn      = aws_lambda_function.fn[each.key].arn
    role_arn = aws_iam_role.scheduler.arn
    input    = "{}"
    retry_policy {
      maximum_event_age_in_seconds = 3600
      maximum_retry_attempts       = 2
    }
  }
}

output "function_names" { value = [for f in aws_lambda_function.fn : f.function_name] }

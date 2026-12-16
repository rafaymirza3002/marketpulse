variable "region" { type = string }
variable "account_id" { type = string }
variable "bucket_name" { type = string }
variable "bucket_arn" { type = string }
variable "database_name" { type = string }
variable "src_dir" { type = string }
variable "build_dir" { type = string }
variable "topic_arn" { type = string }
variable "bronze_to_silver_job" { type = string }
variable "silver_to_gold_job" { type = string }
variable "score_sentiment_fn" { type = string }
variable "score_sentiment_arn" { type = string }
variable "nightly_enabled" { type = bool }

# ================= Athena workgroup =================
resource "aws_athena_workgroup" "mp" {
  name          = "marketpulse"
  force_destroy = true
  configuration {
    enforce_workgroup_configuration    = true      # "Override client-side settings"
    bytes_scanned_cutoff_per_query     = 104857600 # 100 MB seatbelt
    publish_cloudwatch_metrics_enabled = true
    result_configuration {
      output_location = "s3://${var.bucket_name}/athena-results/"
    }
  }
}

# ================= resolve-date Lambda =================
resource "aws_iam_role" "resolve" {
  name = "mp-resolve-date-role"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "lambda.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy_attachment" "resolve_logs" {
  role       = aws_iam_role.resolve.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

data "archive_file" "resolve" {
  type             = "zip"
  source_dir       = "${var.src_dir}/lambdas/resolve_date"
  output_path      = "${var.build_dir}/mp-resolve-date.zip"
  excludes         = ["__pycache__"]
  output_file_mode = "0666" # same zip bytes on Windows and Linux CI
}

resource "aws_cloudwatch_log_group" "resolve" {
  name              = "/aws/lambda/mp-resolve-date"
  retention_in_days = 7
}

resource "aws_lambda_function" "resolve" {
  function_name    = "mp-resolve-date"
  role             = aws_iam_role.resolve.arn
  runtime          = "python3.13"
  handler          = "app.handler"
  filename         = data.archive_file.resolve.output_path
  source_code_hash = data.archive_file.resolve.output_base64sha256
  memory_size      = 128
  timeout          = 10
  depends_on       = [aws_cloudwatch_log_group.resolve, aws_iam_role_policy_attachment.resolve_logs]
}

# ================= State machine =================
resource "aws_iam_role" "sfn" {
  name = "mp-pipeline-role"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "states.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy" "sfn" {
  name = "mp-sfn-access"
  role = aws_iam_role.sfn.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = "lambda:InvokeFunction",
      Resource = [aws_lambda_function.resolve.arn, "${aws_lambda_function.resolve.arn}:*", var.score_sentiment_arn, "${var.score_sentiment_arn}:*"] },
      { Effect = "Allow", Action = ["glue:StartJobRun", "glue:GetJobRun", "glue:GetJobRuns", "glue:BatchStopJobRun"],
      Resource = "arn:aws:glue:${var.region}:${var.account_id}:job/mp-*" },
      { Effect = "Allow",
        Action = ["athena:StartQueryExecution", "athena:GetQueryExecution", "athena:GetQueryResults",
        "athena:StopQueryExecution", "athena:GetWorkGroup"],
      Resource = aws_athena_workgroup.mp.arn },
      { Effect = "Allow", Action = ["glue:GetDatabase", "glue:GetTable", "glue:GetPartition", "glue:GetPartitions"],
        Resource = ["arn:aws:glue:${var.region}:${var.account_id}:catalog",
          "arn:aws:glue:${var.region}:${var.account_id}:database/${var.database_name}",
      "arn:aws:glue:${var.region}:${var.account_id}:table/${var.database_name}/*"] },
      { Effect = "Allow", Action = ["s3:GetBucketLocation", "s3:ListBucket", "s3:ListBucketMultipartUploads"], Resource = var.bucket_arn },
      { Effect = "Allow", Action = "s3:GetObject",
      Resource = ["${var.bucket_arn}/silver/*", "${var.bucket_arn}/athena-results/*"] },
      { Effect = "Allow", Action = ["s3:PutObject", "s3:AbortMultipartUpload", "s3:ListMultipartUploadParts"],
      Resource = "${var.bucket_arn}/athena-results/*" },
      { Effect = "Allow", Action = "sns:Publish", Resource = var.topic_arn },
    ]
  })
}

resource "aws_sfn_state_machine" "pipeline" {
  name     = "mp-pipeline"
  type     = "STANDARD"
  role_arn = aws_iam_role.sfn.arn
  definition = templatefile("${var.src_dir}/statemachine/pipeline.asl.json", {
    resolve_date_fn      = aws_lambda_function.resolve.function_name
    score_sentiment_fn   = var.score_sentiment_fn
    bronze_to_silver_job = var.bronze_to_silver_job
    silver_to_gold_job   = var.silver_to_gold_job
    workgroup            = aws_athena_workgroup.mp.name
    topic_arn            = var.topic_arn
  })
}

# ================= Nightly schedule =================
resource "aws_iam_role" "nightly" {
  name = "mp-nightly-scheduler-role"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow", Principal = { Service = "scheduler.amazonaws.com" }, Action = "sts:AssumeRole"
      Condition = { StringEquals = { "aws:SourceAccount" = var.account_id } }
    }]
  })
}

resource "aws_iam_role_policy" "nightly" {
  name = "start-pipeline"
  role = aws_iam_role.nightly.id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = "states:StartExecution", Resource = aws_sfn_state_machine.pipeline.arn }]
  })
}

resource "aws_scheduler_schedule" "nightly" {
  name                         = "mp-nightly"
  schedule_expression          = "cron(0 1 * * ? *)" # 01:00 UTC, after US after-hours close
  schedule_expression_timezone = "UTC"
  state                        = var.nightly_enabled ? "ENABLED" : "DISABLED"
  flexible_time_window { mode = "OFF" }
  target {
    arn      = aws_sfn_state_machine.pipeline.arn
    role_arn = aws_iam_role.nightly.arn
    input    = "{}" # empty = process yesterday
    retry_policy { maximum_retry_attempts = 0 }
  }
}

output "state_machine_arn" { value = aws_sfn_state_machine.pipeline.arn }
output "workgroup" { value = aws_athena_workgroup.mp.name }

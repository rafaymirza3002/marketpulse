variable "alert_email" { type = string }
variable "state_machine_arn" { type = string }
variable "ingest_functions" { type = list(string) }

resource "aws_sns_topic" "alerts" {
  name = "mp-alerts"
}

# AWS emails a confirmation link; nothing is delivered until it is clicked.
resource "aws_sns_topic_subscription" "email" {
  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email"
  endpoint  = var.alert_email
}

# Second safety net: fires even if the pipeline's own failure email step fails.
resource "aws_cloudwatch_metric_alarm" "pipeline_failed" {
  alarm_name          = "mp-pipeline-failed"
  namespace           = "AWS/States"
  metric_name         = "ExecutionsFailed"
  dimensions          = { StateMachineArn = var.state_machine_arn }
  statistic           = "Sum"
  period              = 86400
  evaluation_periods  = 1
  comparison_operator = "GreaterThanThreshold"
  threshold           = 0
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alerts.arn]
}

# Collection breaking (expired key, API change) is noticed before days of data go missing.
resource "aws_cloudwatch_metric_alarm" "ingest_errors" {
  for_each            = toset(var.ingest_functions)
  alarm_name          = "mp-ingest-errors-${each.key}"
  namespace           = "AWS/Lambda"
  metric_name         = "Errors"
  dimensions          = { FunctionName = each.key }
  statistic           = "Sum"
  period              = 86400
  evaluation_periods  = 1
  comparison_operator = "GreaterThanThreshold"
  threshold           = 0
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alerts.arn]
}

output "topic_arn" { value = aws_sns_topic.alerts.arn }

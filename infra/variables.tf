variable "region" {
  type        = string
  default     = "ap-southeast-2" # this Free-plan project is locked to Sydney
  description = "AWS region for every resource."
}

variable "profile" {
  type        = string
  default     = null # "marketpulse" on the laptop; CI uses OIDC instead
  description = "AWS CLI profile."
}

variable "owner" {
  type    = string
  default = "rafay"
}

variable "bucket_name" {
  type    = string
  default = "marketpulse-rafay-3002"
}

variable "tickers" {
  type    = string
  default = "AAPL,MSFT,NVDA,AMZN,GOOGL,META,TSLA"
}

variable "alert_email" {
  type        = string
  sensitive   = true # redacted in plan output: Actions logs of a public repo are public
  description = "Receives pipeline OK / FAILED emails and alarms. Set in terraform.tfvars."
}

variable "finnhub_param_name" {
  type        = string
  default     = "/marketpulse/finnhub_api_key"
  description = "SSM SecureString created by hand, so the key never enters Terraform state."
}

variable "model_id" {
  type    = string
  default = "apac.amazon.nova-micro-v1:0" # APAC cross-region inference profile for Nova Micro
}

variable "sentiment_mode" {
  type        = string
  default     = "auto"
  description = "auto = Bedrock with word-list fallback; bedrock = Bedrock only; lexicon = word list only."
  validation {
    condition     = contains(["auto", "bedrock", "lexicon"], var.sentiment_mode)
    error_message = "sentiment_mode must be auto, bedrock or lexicon."
  }
}

variable "pandas_layer_arn" {
  type    = string
  default = "arn:aws:lambda:ap-southeast-2:336392948345:layer:AWSSDKPandas-Python313:17"
}

variable "nightly_enabled" {
  type        = bool
  default     = true
  description = "Run the Step Functions pipeline at 01:00 UTC. Turn off to save Glue costs."
}

variable "ingest_enabled" {
  type    = bool
  default = true
}

variable "github_repo" {
  type        = string
  default     = ""
  description = "owner/name of the GitHub repo allowed to deploy via OIDC. Empty = no deploy role."
}

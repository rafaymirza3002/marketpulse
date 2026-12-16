terraform {
  required_version = ">= 1.10"
  required_providers {
    aws     = { source = "hashicorp/aws", version = "~> 6.0" }
    archive = { source = "hashicorp/archive", version = "~> 2.7" }
  }
  # State bucket is created once by scripts/bootstrap_state.ps1 (versioned, private, SSE-S3).
  backend "s3" {
    bucket       = "marketpulse-tfstate-rafay-3002"
    key          = "marketpulse/terraform.tfstate"
    region       = "ap-southeast-2"
    use_lockfile = true
  }
}

provider "aws" {
  region  = var.region
  profile = var.profile
  default_tags {
    tags = { Project = "MarketPulse", Owner = var.owner, ManagedBy = "terraform" }
  }
}

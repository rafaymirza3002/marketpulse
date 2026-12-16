variable "bucket_name" { type = string }

resource "aws_s3_bucket" "lake" {
  bucket        = var.bucket_name
  force_destroy = true # terraform destroy empties it: the safest teardown on a borrowed account
}

resource "aws_s3_bucket_ownership_controls" "lake" {
  bucket = aws_s3_bucket.lake.id
  rule { object_ownership = "BucketOwnerEnforced" }
}

resource "aws_s3_bucket_public_access_block" "lake" {
  bucket                  = aws_s3_bucket.lake.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "lake" {
  bucket = aws_s3_bucket.lake.id
  rule {
    apply_server_side_encryption_by_default { sse_algorithm = "AES256" }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "lake" {
  bucket = aws_s3_bucket.lake.id
  rule {
    id     = "athena-results-7-days"
    status = "Enabled"
    filter { prefix = "athena-results/" }
    expiration { days = 7 }
  }
  rule {
    id     = "abort-incomplete-uploads"
    status = "Enabled"
    filter {}
    abort_incomplete_multipart_upload { days_after_initiation = 1 }
  }
  # No expiry on bronze/silver/gold: the analysis needs weeks of history.
}

resource "aws_glue_catalog_database" "mp" {
  name = "marketpulse"
}

output "bucket_name" { value = aws_s3_bucket.lake.bucket }
output "bucket_arn" { value = aws_s3_bucket.lake.arn }
output "database_name" { value = aws_glue_catalog_database.mp.name }

# One-time: create the private, versioned bucket that holds Terraform state (guide 8.2).
$ErrorActionPreference = 'Stop'
$B = 'marketpulse-tfstate-rafay-3002'
$P = @('--profile', 'marketpulse', '--region', 'ap-southeast-2')
aws s3api create-bucket --bucket $B --create-bucket-configuration LocationConstraint=ap-southeast-2 @P
aws s3api put-public-access-block --bucket $B --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true @P
aws s3api put-bucket-versioning --bucket $B --versioning-configuration Status=Enabled @P
aws s3api put-bucket-encryption --bucket $B --server-side-encryption-configuration '{\"Rules\":[{\"ApplyServerSideEncryptionByDefault\":{\"SSEAlgorithm\":\"AES256\"}}]}' @P
aws s3api put-bucket-tagging --bucket $B --tagging 'TagSet=[{Key=Project,Value=MarketPulse},{Key=Owner,Value=rafay}]' @P
Write-Host "state bucket $B ready"

# Start the nightly pipeline by hand for one day (backfill) and wait for the result.
#   .\scripts\run_pipeline.ps1 -Date 2026-12-16
param([Parameter(Mandatory)][ValidatePattern('^\d{4}-\d{2}-\d{2}$')][string]$Date)
$ErrorActionPreference = 'Stop'
$P = @('--profile', 'marketpulse', '--region', 'ap-southeast-2')
$sm = aws stepfunctions list-state-machines @P --query "stateMachines[?name=='mp-pipeline'].stateMachineArn" --output text
# Windows PowerShell strips quotes from JSON args, so pass the input via a file.
$in = Join-Path $env:TEMP "mp-input-$Date.json"
[IO.File]::WriteAllText($in, "{`"process_date`": `"$Date`"}")
$arn = aws stepfunctions start-execution --state-machine-arn $sm --input "file://$in" @P --query executionArn --output text
if (-not $arn) { throw "start-execution failed" }
Write-Host "started $arn"
do {
  Start-Sleep -Seconds 20
  $s = aws stepfunctions describe-execution --execution-arn $arn @P --query status --output text
  Write-Host "  $s"
} while ($s -eq 'RUNNING')
aws stepfunctions describe-execution --execution-arn $arn @P --query "{status:status,output:output,error:error,cause:cause}"

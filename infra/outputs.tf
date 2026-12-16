output "bucket" { value = module.lake.bucket_name }
output "state_machine_arn" { value = module.orchestrate.state_machine_arn }
output "athena_workgroup" { value = module.orchestrate.workgroup }
output "sns_topic_arn" { value = module.monitoring.topic_arn }
output "ingest_functions" { value = module.ingest.function_names }
output "github_deploy_role_arn" { value = try(aws_iam_role.github_deploy[0].arn, null) }

# Optional (guide 8.4): lets GitHub Actions in var.github_repo deploy without stored keys.
# Off by default: set github_repo = "owner/marketpulse" in terraform.tfvars to create it.

locals {
  gh_enabled = var.github_repo != ""
  gh_owner   = split("/", var.github_repo)[0]
  gh_name    = try(split("/", var.github_repo)[1], "")
  # GitHub's OIDC "sub" may use the classic form  repo:owner/name:...
  # or the immutable-ID form                      repo:owner@<id>/name@<id>:...
  gh_prefixes = ["repo:${var.github_repo}", "repo:${local.gh_owner}@*/${local.gh_name}@*"]
  gh_subjects = flatten([for p in local.gh_prefixes : [
    "${p}:ref:refs/heads/main",
    "${p}:pull_request",
    "${p}:environment:production",
  ]])
}

resource "aws_iam_openid_connect_provider" "github" {
  count          = local.gh_enabled ? 1 : 0
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

resource "aws_iam_role" "github_deploy" {
  count = local.gh_enabled ? 1 : 0
  name  = "mp-github-deploy"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = aws_iam_openid_connect_provider.github[0].arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = { "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com" }
        StringLike   = { "token.actions.githubusercontent.com:sub" = local.gh_subjects }
      }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "github_deploy_admin" {
  count      = local.gh_enabled ? 1 : 0
  role       = aws_iam_role.github_deploy[0].name
  policy_arn = "arn:aws:iam::aws:policy/AdministratorAccess"
}

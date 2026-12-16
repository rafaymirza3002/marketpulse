# Optional (guide 8.4): lets GitHub Actions in var.github_repo deploy without stored keys.
# Off by default: set github_repo = "owner/marketpulse" in terraform.tfvars to create it.

locals { gh_enabled = var.github_repo != "" }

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
        StringLike = { "token.actions.githubusercontent.com:sub" = [
          "repo:${var.github_repo}:ref:refs/heads/main",
          "repo:${var.github_repo}:pull_request",
          "repo:${var.github_repo}:environment:production",
        ] }
      }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "github_deploy_admin" {
  count      = local.gh_enabled ? 1 : 0
  role       = aws_iam_role.github_deploy[0].name
  policy_arn = "arn:aws:iam::aws:policy/AdministratorAccess"
}

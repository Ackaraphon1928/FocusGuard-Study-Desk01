# CI identity: lets GitHub Actions assume AWS roles through OIDC, with no
# long-lived keys. Applied by hand, once, like the rest of this stack. The main
# stack never manages these resources (the deploy role cannot change them).

variable "github_repo" {
  description = "GitHub repository whose Actions workflows may assume the CI roles, as it appears in the OIDC sub claim. This repo uses GitHub's immutable subject (owner@owner_id/name@repo_id; see GET /repos/{owner}/{repo}/actions/oidc/customization/sub), which also survives renames and transfers. A plain owner/name works for repos without it."
  type        = string
  default     = "Okumans@69581854/FocusGuard-Study-Desk01@1431665392"

  validation {
    condition     = can(regex("^[A-Za-z0-9_.-]+(@[0-9]+)?/[A-Za-z0-9_.-]+(@[0-9]+)?$", var.github_repo))
    error_message = "github_repo must be a literal owner/name or owner@id/name@id, with no wildcards."
  }
}

locals {
  account_id = data.aws_caller_identity.current.account_id

  github_oidc_host = "token.actions.githubusercontent.com"

  plan_role_name       = "ps-ci-plan"
  deploy_role_name     = "ps-ci-deploy"
  deploy_boundary_name = "ps-ci-deploy-boundary"

  # ARNs are built from names (not resource attributes) so the deploy boundary
  # can refer to the deploy role itself without a dependency cycle, and so the
  # values are known at plan time.
  oidc_provider_arn      = "arn:aws:iam::${local.account_id}:oidc-provider/${local.github_oidc_host}"
  plan_role_arn          = "arn:aws:iam::${local.account_id}:role/${local.plan_role_name}"
  deploy_role_arn        = "arn:aws:iam::${local.account_id}:role/${local.deploy_role_name}"
  deploy_boundary_arn    = "arn:aws:iam::${local.account_id}:policy/${local.deploy_boundary_name}"
  state_bucket_arn       = "arn:aws:s3:::ps-tfstate-${local.account_id}"
  media_and_portal_paths = ["arn:aws:s3:::ps-*-media-${local.account_id}/*", "arn:aws:s3:::ps-*-portal-${local.account_id}/*"]

  # Control-plane read for every service the main stack touches: Terraform
  # refresh only needs Describe/Get/List. apigateway and budgets also name
  # their read actions differently (apigateway:GET, budgets:ViewBudget); a
  # pattern that matches no action in a service is harmless.
  plan_read_services = [
    "acm", "apigateway", "budgets", "cloudfront", "cloudwatch", "cognito-idp", "dynamodb",
    "ec2", "events", "iam", "iot", "lambda", "logs", "s3", "sns", "ssm", "sts", "tag",
  ]
  plan_read_actions = concat(
    [
      for pair in setproduct(local.plan_read_services, ["Describe*", "Get*", "List*"]) :
      "${pair[0]}:${pair[1]}"
    ],
    ["apigateway:GET", "budgets:ViewBudget"],
  )
}

resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://${local.github_oidc_host}"
  client_id_list = ["sts.amazonaws.com"]
}

# ---------------------------------------------------------------------------
# ps-ci-plan: read-only, for `terraform plan`. A plan job runs code from the
# checked-out ref (data "external"), so this role must not be able to read
# student photos, table rows, parameters or secrets.
# ---------------------------------------------------------------------------

resource "aws_iam_role" "ci_plan" {
  name = local.plan_role_name

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRoleWithWebIdentity"
      Principal = { Federated = aws_iam_openid_connect_provider.github.arn }
      Condition = {
        StringEquals = {
          "${local.github_oidc_host}:aud" = "sts.amazonaws.com"
          "${local.github_oidc_host}:sub" = ["repo:${var.github_repo}:environment:dev-plan"]
        }
      }
    }]
  })
}

resource "aws_iam_role_policy" "ci_plan" {
  name = "ps-ci-plan"
  role = aws_iam_role.ci_plan.name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "ReadControlPlane"
        Effect   = "Allow"
        Action   = local.plan_read_actions
        Resource = ["*"]
      },
      {
        # data.aws_ssm_parameter.al2023_arm64 reads a public AWS parameter,
        # whose ARN has no account id.
        Sid      = "ReadPublicAmiParameters"
        Effect   = "Allow"
        Action   = ["ssm:GetParameter"]
        Resource = ["arn:aws:ssm:*::parameter/aws/service/*"]
      },
      {
        Sid    = "ReadTerraformState"
        Effect = "Allow"
        Action = ["s3:GetObject", "s3:GetObjectVersion", "s3:ListBucket"]
        Resource = [
          local.state_bucket_arn,
          "${local.state_bucket_arn}/*",
        ]
      },
      {
        # S3 native locking (use_lockfile) writes and removes <key>.tflock.
        Sid      = "TerraformStateLock"
        Effect   = "Allow"
        Action   = ["s3:PutObject", "s3:DeleteObject"]
        Resource = ["${local.state_bucket_arn}/*.tflock"]
      },
      {
        Sid    = "DenyObjectReadsOnDataBuckets"
        Effect = "Deny"
        Action = [
          "s3:GetObject",
          "s3:GetObjectVersion",
          "s3:GetObjectAcl",
          "s3:GetObjectTagging",
          "s3:GetObjectAttributes",
          "s3:GetObjectTorrent",
        ]
        Resource = local.media_and_portal_paths
      },
      {
        Sid    = "DenyDynamoDbDataReads"
        Effect = "Deny"
        Action = [
          "dynamodb:GetItem",
          "dynamodb:BatchGetItem",
          "dynamodb:Query",
          "dynamodb:Scan",
          "dynamodb:GetRecords",
          "dynamodb:GetShardIterator",
          "dynamodb:PartiQLSelect",
        ]
        Resource = ["*"]
      },
      {
        # Only the account's own parameters. The public /aws/service ones have
        # no account id in the ARN and stay readable.
        Sid    = "DenyOwnSsmParameterReads"
        Effect = "Deny"
        Action = [
          "ssm:GetParameter",
          "ssm:GetParameters",
          "ssm:GetParametersByPath",
          "ssm:GetParameterHistory",
        ]
        Resource = ["arn:aws:ssm:*:${local.account_id}:parameter/*"]
      },
      {
        Sid      = "DenySecretValues"
        Effect   = "Deny"
        Action   = ["secretsmanager:GetSecretValue"]
        Resource = ["*"]
      },
      {
        # logs:Get*/Describe* is allowed for refresh; the log content is not.
        Sid    = "DenyLogContentAndUserListing"
        Effect = "Deny"
        Action = [
          "logs:GetLogEvents",
          "logs:GetLogRecord",
          "logs:GetLogObject",
          "logs:GetQueryResults",
          "cognito-idp:ListUsers",
          "cognito-idp:ListUsersInGroup",
        ]
        Resource = ["*"]
      },
    ]
  })
}

# ---------------------------------------------------------------------------
# ps-ci-deploy: applies the main stack. Full admin (the stack manages IAM,
# Cognito, IoT and EC2), capped by a boundary that keeps this bootstrap
# identity, the state bucket and the account itself out of reach.
# ---------------------------------------------------------------------------

resource "aws_iam_policy" "ci_deploy_boundary" {
  name = local.deploy_boundary_name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        # A boundary only caps; it needs an Allow for AdministratorAccess to
        # have any effect inside it.
        Sid      = "AllowWithinBoundary"
        Effect   = "Allow"
        Action   = ["*"]
        Resource = ["*"]
      },
      {
        Sid    = "DenyBootstrapIdentityChanges"
        Effect = "Deny"
        Action = ["iam:*"]
        Resource = [
          local.plan_role_arn,
          local.deploy_role_arn,
          local.oidc_provider_arn,
          local.deploy_boundary_arn,
        ]
      },
      {
        Sid      = "DenyStateBucketTampering"
        Effect   = "Deny"
        Action   = ["s3:PutBucketPolicy", "s3:DeleteBucket*"]
        Resource = [local.state_bucket_arn]
      },
      {
        Sid      = "DenyOrganizationAndAccount"
        Effect   = "Deny"
        Action   = ["organizations:*", "account:*"]
        Resource = ["*"]
      },
    ]
  })
}

resource "aws_iam_role" "ci_deploy" {
  name                 = local.deploy_role_name
  permissions_boundary = aws_iam_policy.ci_deploy_boundary.arn

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRoleWithWebIdentity"
      Principal = { Federated = aws_iam_openid_connect_provider.github.arn }
      Condition = {
        StringEquals = {
          "${local.github_oidc_host}:aud" = "sts.amazonaws.com"
          "${local.github_oidc_host}:sub" = [
            "repo:${var.github_repo}:environment:dev-auto",
            "repo:${var.github_repo}:environment:dev-approve",
          ]
        }
      }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "ci_deploy_admin" {
  role       = aws_iam_role.ci_deploy.name
  policy_arn = "arn:aws:iam::aws:policy/AdministratorAccess"
}

output "ci_plan_role_arn" {
  description = "Role GitHub Actions assumes to run terraform plan (environment dev-plan). Set as AWS_PLAN_ROLE_ARN."
  value       = aws_iam_role.ci_plan.arn
}

output "ci_deploy_role_arn" {
  description = "Role GitHub Actions assumes to run terraform apply (environments dev-auto, dev-approve). Set as AWS_DEPLOY_ROLE_ARN."
  value       = aws_iam_role.ci_deploy.arn
}

mock_provider "aws" {
  override_data {
    target = data.aws_caller_identity.current
    values = {
      account_id = "123456789012"
    }
  }

  mock_resource "aws_iam_role" {
    defaults = {
      arn = "arn:aws:iam::123456789012:role/mock-role"
    }
  }

  mock_resource "aws_iam_policy" {
    defaults = {
      arn = "arn:aws:iam::123456789012:policy/mock-policy"
    }
  }

  mock_resource "aws_iam_openid_connect_provider" {
    defaults = {
      arn = "arn:aws:iam::123456789012:oidc-provider/token.actions.githubusercontent.com"
    }
  }
}

run "oidc_provider_trusts_only_github_actions_with_sts_audience" {
  command = apply

  assert {
    condition     = aws_iam_openid_connect_provider.github.url == "https://token.actions.githubusercontent.com"
    error_message = "The OIDC provider URL must be the GitHub Actions issuer."
  }

  assert {
    condition     = aws_iam_openid_connect_provider.github.client_id_list == toset(["sts.amazonaws.com"])
    error_message = "The OIDC provider audience must be exactly sts.amazonaws.com."
  }
}

run "plan_role_trusts_only_the_dev_plan_environment" {
  command = apply

  assert {
    condition     = aws_iam_role.ci_plan.name == "ps-ci-plan"
    error_message = "The plan role must be named ps-ci-plan."
  }

  assert {
    condition = (
      jsondecode(aws_iam_role.ci_plan.assume_role_policy).Statement[0].Action == "sts:AssumeRoleWithWebIdentity"
      && length(jsondecode(aws_iam_role.ci_plan.assume_role_policy).Statement) == 1
      && jsondecode(aws_iam_role.ci_plan.assume_role_policy).Statement[0].Effect == "Allow"
    )
    error_message = "The plan role trust must be a single Allow of sts:AssumeRoleWithWebIdentity."
  }

  assert {
    condition     = jsondecode(aws_iam_role.ci_plan.assume_role_policy).Statement[0].Principal.Federated == aws_iam_openid_connect_provider.github.arn
    error_message = "The plan role trust principal must be the GitHub OIDC provider."
  }

  assert {
    condition = (
      jsondecode(aws_iam_role.ci_plan.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"]
      == ["repo:Okumans@69581854/FocusGuard-Study-Desk01@1431665392:environment:dev-plan"]
    )
    error_message = "The plan role sub must be exactly the dev-plan environment."
  }

  assert {
    condition     = jsondecode(aws_iam_role.ci_plan.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:aud"] == "sts.amazonaws.com"
    error_message = "The plan role aud must be sts.amazonaws.com."
  }

  assert {
    condition = (
      !strcontains(aws_iam_role.ci_plan.assume_role_policy, "pull_request")
      && !strcontains(aws_iam_role.ci_plan.assume_role_policy, "StringLike")
      && !strcontains(aws_iam_role.ci_plan.assume_role_policy, "*")
    )
    error_message = "The plan role trust must have no pull_request sub, StringLike or wildcard."
  }
}

run "deploy_role_trusts_only_the_two_master_only_environments" {
  command = apply

  assert {
    condition     = aws_iam_role.ci_deploy.name == "ps-ci-deploy"
    error_message = "The deploy role must be named ps-ci-deploy."
  }

  assert {
    condition = (
      length(jsondecode(aws_iam_role.ci_deploy.assume_role_policy).Statement) == 1
      && jsondecode(aws_iam_role.ci_deploy.assume_role_policy).Statement[0].Action == "sts:AssumeRoleWithWebIdentity"
      && jsondecode(aws_iam_role.ci_deploy.assume_role_policy).Statement[0].Principal.Federated == aws_iam_openid_connect_provider.github.arn
    )
    error_message = "The deploy role trust must be a single web-identity Allow from the GitHub OIDC provider."
  }

  assert {
    condition = (
      jsondecode(aws_iam_role.ci_deploy.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"]
      == [
        "repo:Okumans@69581854/FocusGuard-Study-Desk01@1431665392:environment:dev-auto",
        "repo:Okumans@69581854/FocusGuard-Study-Desk01@1431665392:environment:dev-approve",
      ]
    )
    error_message = "The deploy role sub must be exactly dev-auto and dev-approve."
  }

  assert {
    condition     = jsondecode(aws_iam_role.ci_deploy.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:aud"] == "sts.amazonaws.com"
    error_message = "The deploy role aud must be sts.amazonaws.com."
  }

  assert {
    condition = (
      !strcontains(aws_iam_role.ci_deploy.assume_role_policy, "pull_request")
      && !strcontains(aws_iam_role.ci_deploy.assume_role_policy, "StringLike")
      && !strcontains(aws_iam_role.ci_deploy.assume_role_policy, "*")
    )
    error_message = "The deploy role trust must have no pull_request sub, StringLike or wildcard."
  }
}

run "trust_follows_the_github_repo_variable" {
  command = apply

  variables {
    github_repo = "someone/else"
  }

  assert {
    condition = (
      jsondecode(aws_iam_role.ci_plan.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"]
      == ["repo:someone/else:environment:dev-plan"]
    )
    error_message = "The plan role sub must follow var.github_repo."
  }
}

run "github_repo_rejects_wildcards" {
  command = plan

  variables {
    github_repo = "Ackaraphon1928/*"
  }

  expect_failures = [var.github_repo]
}

run "plan_role_is_a_custom_read_only_policy_not_readonlyaccess" {
  command = apply

  assert {
    condition     = aws_iam_role_policy.ci_plan.role == aws_iam_role.ci_plan.name
    error_message = "The plan role needs an inline policy (so the deploy boundary protects it)."
  }

  assert {
    condition     = !strcontains(aws_iam_role_policy.ci_plan.policy, "ReadOnlyAccess")
    error_message = "The plan role must not use AWS ReadOnlyAccess."
  }

  # Every Allow action is Describe*/Get*/List* (plus apigateway:GET,
  # budgets:ViewBudget) except the public AMI parameter read and the lockfile.
  assert {
    condition = alltrue([
      for s in jsondecode(aws_iam_role_policy.ci_plan.policy).Statement :
      s.Effect == "Deny" || alltrue([
        for a in s.Action : (
          can(regex("^[a-z0-9-]+:(Describe\\*|Get\\*|List\\*|GET|ViewBudget)$", a))
          || a == "ssm:GetParameter"
          || contains(["s3:GetObject", "s3:GetObjectVersion", "s3:ListBucket", "s3:PutObject", "s3:DeleteObject"], a)
        )
      ])
    ])
    error_message = "The plan role has a write or non-read Allow action."
  }
}

run "plan_role_reads_the_services_the_stack_uses" {
  command = apply

  assert {
    condition = alltrue([
      for svc in ["acm", "apigateway", "budgets", "cloudfront", "cloudwatch", "cognito-idp", "dynamodb", "ec2", "events", "iam", "iot", "lambda", "logs", "s3", "sns", "ssm", "sts", "tag"] :
      anytrue([
        for s in jsondecode(aws_iam_role_policy.ci_plan.policy).Statement :
        s.Effect == "Allow" && anytrue([for a in s.Action : startswith(a, "${svc}:")])
      ])
    ])
    error_message = "The plan role must read every service in the brief."
  }

  assert {
    condition = anytrue([
      for s in jsondecode(aws_iam_role_policy.ci_plan.policy).Statement :
      s.Effect == "Allow" && contains(s.Action, "iot:Describe*") && contains(s.Resource, "*")
      ]) && anytrue([
      for s in jsondecode(aws_iam_role_policy.ci_plan.policy).Statement :
      s.Effect == "Allow" && contains(s.Action, "ec2:Describe*")
    ])
    error_message = "The plan role must cover iot:DescribeEndpoint and ec2:Describe* for the stack's data sources."
  }
}

run "plan_role_denies_data_plane_reads" {
  command = apply

  assert {
    condition = anytrue([
      for s in jsondecode(aws_iam_role_policy.ci_plan.policy).Statement :
      s.Effect == "Deny"
      && contains(s.Action, "s3:GetObject")
      && toset(s.Resource) == toset(["arn:aws:s3:::ps-*-media-123456789012/*", "arn:aws:s3:::ps-*-portal-123456789012/*"])
    ])
    error_message = "s3:GetObject must be denied on exactly the media and Portal buckets."
  }

  assert {
    condition = anytrue([
      for s in jsondecode(aws_iam_role_policy.ci_plan.policy).Statement :
      s.Effect == "Deny"
      && alltrue([for a in ["dynamodb:GetItem", "dynamodb:BatchGetItem", "dynamodb:Query", "dynamodb:Scan"] : contains(s.Action, a)])
    ])
    error_message = "DynamoDB item reads must be denied."
  }

  assert {
    condition = anytrue([
      for s in jsondecode(aws_iam_role_policy.ci_plan.policy).Statement :
      s.Effect == "Deny"
      && alltrue([for a in ["ssm:GetParameter", "ssm:GetParameters", "ssm:GetParametersByPath"] : contains(s.Action, a)])
      && s.Resource == ["arn:aws:ssm:*:123456789012:parameter/*"]
    ])
    error_message = "SSM parameter reads must be denied on the account's own parameters only (not the public /aws/service ones)."
  }

  assert {
    condition = anytrue([
      for s in jsondecode(aws_iam_role_policy.ci_plan.policy).Statement :
      s.Effect == "Allow"
      && s.Action == ["ssm:GetParameter"]
      && s.Resource == ["arn:aws:ssm:*::parameter/aws/service/*"]
    ])
    error_message = "The public AL2023 AMI parameter must stay readable."
  }

  assert {
    condition = anytrue([
      for s in jsondecode(aws_iam_role_policy.ci_plan.policy).Statement :
      s.Effect == "Deny" && contains(s.Action, "secretsmanager:GetSecretValue")
    ])
    error_message = "secretsmanager:GetSecretValue must be denied."
  }

  assert {
    condition = alltrue([
      for s in jsondecode(aws_iam_role_policy.ci_plan.policy).Statement :
      !(s.Effect == "Deny" && strcontains(jsonencode(s.Resource), "tfstate"))
    ])
    error_message = "No Deny may touch the state bucket."
  }
}

run "plan_role_reads_state_and_writes_only_the_lockfile" {
  command = apply

  assert {
    condition = anytrue([
      for s in jsondecode(aws_iam_role_policy.ci_plan.policy).Statement :
      s.Effect == "Allow"
      && contains(s.Action, "s3:GetObject")
      && contains(s.Action, "s3:ListBucket")
      && contains(s.Resource, "arn:aws:s3:::ps-tfstate-123456789012")
      && contains(s.Resource, "arn:aws:s3:::ps-tfstate-123456789012/*")
    ])
    error_message = "The plan role must read the state bucket."
  }

  assert {
    condition = anytrue([
      for s in jsondecode(aws_iam_role_policy.ci_plan.policy).Statement :
      s.Effect == "Allow"
      && s.Action == ["s3:PutObject", "s3:DeleteObject"]
      && s.Resource == ["arn:aws:s3:::ps-tfstate-123456789012/*.tflock"]
    ])
    error_message = "s3:PutObject/DeleteObject must be allowed on *.tflock only."
  }
}

run "deploy_role_is_admin_capped_by_a_permissions_boundary" {
  command = apply

  assert {
    condition     = aws_iam_role_policy_attachment.ci_deploy_admin.policy_arn == "arn:aws:iam::aws:policy/AdministratorAccess"
    error_message = "The deploy role must have AdministratorAccess attached."
  }

  assert {
    condition     = aws_iam_role_policy_attachment.ci_deploy_admin.role == aws_iam_role.ci_deploy.name
    error_message = "AdministratorAccess must be attached to ps-ci-deploy."
  }

  assert {
    condition     = aws_iam_role.ci_deploy.permissions_boundary == aws_iam_policy.ci_deploy_boundary.arn
    error_message = "The deploy role must set the permissions boundary."
  }
}

run "boundary_protects_the_bootstrap_identity_and_the_account" {
  command = apply

  assert {
    condition = anytrue([
      for s in jsondecode(aws_iam_policy.ci_deploy_boundary.policy).Statement :
      s.Effect == "Allow" && s.Action == ["*"] && s.Resource == ["*"]
    ])
    error_message = "A boundary must allow * for the attached admin policy to have any effect."
  }

  assert {
    condition = anytrue([
      for s in jsondecode(aws_iam_policy.ci_deploy_boundary.policy).Statement :
      s.Effect == "Deny"
      && s.Action == ["iam:*"]
      && toset(s.Resource) == toset([
        "arn:aws:iam::123456789012:role/ps-ci-plan",
        "arn:aws:iam::123456789012:role/ps-ci-deploy",
        "arn:aws:iam::123456789012:oidc-provider/token.actions.githubusercontent.com",
        "arn:aws:iam::123456789012:policy/ps-ci-deploy-boundary",
      ])
    ])
    error_message = "The boundary must deny iam:* on both CI roles, the OIDC provider and the boundary policy."
  }

  assert {
    condition = anytrue([
      for s in jsondecode(aws_iam_policy.ci_deploy_boundary.policy).Statement :
      s.Effect == "Deny"
      && contains(s.Action, "s3:PutBucketPolicy")
      && contains(s.Action, "s3:DeleteBucket*")
      && s.Resource == ["arn:aws:s3:::ps-tfstate-123456789012"]
    ])
    error_message = "The boundary must deny bucket policy changes and deletion on the state bucket."
  }

  assert {
    condition = anytrue([
      for s in jsondecode(aws_iam_policy.ci_deploy_boundary.policy).Statement :
      s.Effect == "Deny" && contains(s.Action, "organizations:*") && contains(s.Action, "account:*")
    ])
    error_message = "The boundary must deny organizations:* and account:*."
  }
}

run "outputs_expose_both_role_arns" {
  command = apply

  assert {
    condition     = output.ci_plan_role_arn == aws_iam_role.ci_plan.arn && output.ci_deploy_role_arn == aws_iam_role.ci_deploy.arn
    error_message = "Both CI role ARNs must be outputs."
  }

  assert {
    condition     = output.state_bucket == "ps-tfstate-123456789012"
    error_message = "The state bucket output must be unchanged."
  }
}

run "github_repo_accepts_the_immutable_subject" {
  command = plan

  variables {
    github_repo = "someone@1/else@2"
  }

  assert {
    condition = (
      jsondecode(aws_iam_role.ci_plan.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"]
      == ["repo:someone@1/else@2:environment:dev-plan"]
    )
    error_message = "The plan role sub must accept owner@id/name@id."
  }
}

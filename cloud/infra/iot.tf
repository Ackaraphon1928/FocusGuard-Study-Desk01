locals {
  iot_thing_var       = "$${iot:Connection.Thing.ThingName}"
  iot_cred_thing_var  = "$${credentials-iot:ThingName}"
  iot_role_alias_name = "${local.name_prefix}-device-alias"
  iot_arn_prefix      = "arn:aws:iot:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}"
  device_api_exec_id  = aws_apigatewayv2_api.device.id
  desk_receive_topics = ["cmd", "handin/result"]
  desk_shadow_names   = ["settings", "assignments"]
}

data "aws_iot_endpoint" "data" {
  endpoint_type = "iot:Data-ATS"
}

data "aws_iot_endpoint" "credentials" {
  endpoint_type = "iot:CredentialProvider"
}

resource "aws_iot_thing" "desk" {
  for_each = toset(var.desks)
  name     = each.value
}

resource "aws_iot_certificate" "desk" {
  for_each = toset(var.desks)
  active   = true
}

resource "aws_iot_thing_principal_attachment" "desk" {
  for_each  = toset(var.desks)
  thing     = aws_iot_thing.desk[each.key].name
  principal = aws_iot_certificate.desk[each.key].arn
}

# Desk keys used to be written to out/ by the local provider. They now leave
# Terraform only through the sensitive desk_credentials output, so CI runners
# never hold key files. These blocks forget the old state entries without
# deleting any files already on disk; keep the hashicorp/local provider
# configured for as long as they exist.
removed {
  from = local_sensitive_file.desk_cert

  lifecycle {
    destroy = false
  }
}

removed {
  from = local_sensitive_file.desk_key

  lifecycle {
    destroy = false
  }
}

resource "aws_iam_role" "device" {
  name = "${local.name_prefix}-device"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "AllowIoTCredentialsProvider"
        Effect = "Allow"
        Principal = {
          Service = "credentials.iot.amazonaws.com"
        }
        Action = "sts:AssumeRole"
        Condition = {
          StringEquals = {
            "aws:SourceAccount" = data.aws_caller_identity.current.account_id
          }
        }
      }
    ]
  })
}

resource "aws_iam_role_policy" "device_api" {
  name = "${local.name_prefix}-device-api"
  role = aws_iam_role.device.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "InvokeOwnDeviceApi"
        Effect   = "Allow"
        Action   = ["execute-api:Invoke"]
        Resource = ["arn:aws:execute-api:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:${local.device_api_exec_id}/*/*/v1/devices/${local.iot_cred_thing_var}/*"]
      }
    ]
  })
}

resource "aws_iot_role_alias" "device" {
  alias               = local.iot_role_alias_name
  role_arn            = aws_iam_role.device.arn
  credential_duration = 3600
}

resource "aws_iot_policy" "desk" {
  name = "${local.name_prefix}-desk-policy"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = "iot:Connect"
        Resource = "${local.iot_arn_prefix}:client/${local.iot_thing_var}"
      },
      {
        Effect = "Allow"
        Action = "iot:Publish"
        Resource = concat(
          ["${local.iot_arn_prefix}:topic/parentsense/v1/${local.iot_thing_var}/*"],
          [for s in local.desk_shadow_names : "${local.iot_arn_prefix}:topic/$aws/things/${local.iot_thing_var}/shadow/name/${s}/*"]
        )
      },
      {
        Effect   = "Deny"
        Action   = "iot:Publish"
        Resource = [for t in local.desk_receive_topics : "${local.iot_arn_prefix}:topic/parentsense/v1/${local.iot_thing_var}/${t}"]
      },
      {
        Effect = "Allow"
        Action = "iot:Subscribe"
        Resource = concat(
          [for t in local.desk_receive_topics : "${local.iot_arn_prefix}:topicfilter/parentsense/v1/${local.iot_thing_var}/${t}"],
          [for s in local.desk_shadow_names : "${local.iot_arn_prefix}:topicfilter/$aws/things/${local.iot_thing_var}/shadow/name/${s}/*"]
        )
      },
      {
        Effect = "Allow"
        Action = "iot:Receive"
        Resource = concat(
          [for t in local.desk_receive_topics : "${local.iot_arn_prefix}:topic/parentsense/v1/${local.iot_thing_var}/${t}"],
          [for s in local.desk_shadow_names : "${local.iot_arn_prefix}:topic/$aws/things/${local.iot_thing_var}/shadow/name/${s}/*"]
        )
      },
      {
        Effect   = "Allow"
        Action   = "iot:AssumeRoleWithCertificate"
        Resource = "${local.iot_arn_prefix}:rolealias/${local.iot_role_alias_name}"
      }
    ]
  })
}

resource "aws_iot_policy_attachment" "desk" {
  for_each = toset(var.desks)
  policy   = aws_iot_policy.desk.name
  target   = aws_iot_certificate.desk[each.key].arn
}

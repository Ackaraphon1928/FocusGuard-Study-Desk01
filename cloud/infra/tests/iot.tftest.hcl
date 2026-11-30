mock_provider "aws" {
  source = "./tests/mocks"
}
mock_provider "local" {}

variables {
  alert_email = "guardian@example.com"
  desks       = ["desk001", "desk002"]
}

run "creates_things_certificates_policy_and_credentials_provider" {
  command = apply

  assert {
    condition     = length(aws_iot_thing.desk) == 2 && toset(keys(aws_iot_thing.desk)) == toset(["desk001", "desk002"])
    error_message = "Expected two IoT Things matching var.desks."
  }

  assert {
    condition     = length(aws_iot_certificate.desk) == 2 && alltrue([for c in values(aws_iot_certificate.desk) : c.active])
    error_message = "Expected two active IoT certificates."
  }

  assert {
    condition     = length(aws_iot_thing_principal_attachment.desk) == 2 && length(aws_iot_policy_attachment.desk) == 2
    error_message = "Expected every desk certificate to attach to its Thing and the desk IoT policy."
  }

  assert {
    condition = length(local_sensitive_file.desk_cert) == 2 && length(local_sensitive_file.desk_key) == 2 && alltrue([
      for k, f in local_sensitive_file.desk_key : endswith(f.filename, "out/${k}/private.pem.key") && f.file_permission == "0600"
    ])
    error_message = "Expected cert and 0600 private key files under out/<thing>/."
  }

  assert {
    condition = anytrue([
      for s in jsondecode(aws_iot_policy.desk.policy).Statement :
      s.Effect == "Allow" &&
      contains(tolist(try(s.Action, [s.Action])), "iot:Subscribe") &&
      anytrue([for r in tolist(try(s.Resource, [s.Resource])) : endswith(r, ":topicfilter/parentsense/v1/$${iot:Connection.Thing.ThingName}/cmd")])
    ])
    error_message = "Expected iot:Subscribe to allow parentsense/v1/$${iot:Connection.Thing.ThingName}/cmd."
  }

  assert {
    condition = anytrue([
      for s in jsondecode(aws_iot_policy.desk.policy).Statement :
      s.Effect == "Allow" &&
      contains(tolist(try(s.Action, [s.Action])), "iot:Receive") &&
      anytrue([for r in tolist(try(s.Resource, [s.Resource])) : endswith(r, ":topic/parentsense/v1/$${iot:Connection.Thing.ThingName}/cmd")])
    ])
    error_message = "Expected iot:Receive to allow parentsense/v1/$${iot:Connection.Thing.ThingName}/cmd."
  }

  assert {
    condition = !anytrue([
      for s in jsondecode(aws_iot_policy.desk.policy).Statement :
      s.Effect == "Allow" &&
      contains(tolist(try(s.Action, [s.Action])), "iot:Publish") &&
      anytrue([
        for r in tolist(try(s.Resource, [s.Resource])) :
        endswith(r, ":topic/parentsense/v1/$${iot:Connection.Thing.ThingName}/cmd") ||
        endswith(r, ":topic/parentsense/v1/$${iot:Connection.Thing.ThingName}/handin/result") ||
        endswith(r, ":topic/parentsense/v1/$${iot:Connection.Thing.ThingName}/*")
      ])
    ])
    error_message = "iot:Publish must not allow cmd, handin/result, or a wildcard covering them."
  }

  assert {
    condition     = aws_iot_role_alias.device.alias == "ps-dev-device-alias"
    error_message = "Expected role alias ps-dev-device-alias."
  }

  assert {
    condition     = aws_iam_role.device.name == "ps-dev-device"
    error_message = "Expected device IAM role ps-dev-device."
  }

  assert {
    condition = anytrue([
      for s in jsondecode(aws_iam_role_policy.device_api.policy).Statement :
      s.Effect == "Allow" &&
      contains(tolist(try(s.Action, [s.Action])), "execute-api:Invoke") &&
      anytrue([for r in tolist(try(s.Resource, [s.Resource])) : endswith(r, "/*/*/v1/devices/$${credentials-iot:ThingName}/*")])
    ])
    error_message = "Expected device IAM role to scope execute-api:Invoke to $${credentials-iot:ThingName}."
  }
}

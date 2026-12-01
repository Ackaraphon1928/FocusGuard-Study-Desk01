mock_provider "aws" {
  source = "./tests/mocks"

  override_resource {
    target = aws_eip.influx
    values = {
      public_ip = "203.0.113.10"
    }
  }
}

mock_provider "local" {}

variables {
  alert_email = "guardian@example.com"
}

run "creates_stoppable_t4g_influx_instance_with_443_only" {
  command = apply

  override_data {
    target = data.aws_ssm_parameter.al2023_arm64
    values = {
      value = "ami-0aaaaaaaaaaaaaaaa"
    }
  }

  assert {
    condition     = nonsensitive(aws_instance.influx.ami) == "ami-0aaaaaaaaaaaaaaaa"
    error_message = "Expected the first apply to launch the instance from the current AL2023 AMI."
  }

  assert {
    condition     = aws_instance.influx.instance_type == "t4g.small"
    error_message = "Expected InfluxDB EC2 instance type to be t4g.small."
  }

  assert {
    condition     = one(aws_instance.influx.root_block_device).volume_type == "gp3" && one(aws_instance.influx.root_block_device).volume_size == 20
    error_message = "Expected a 20 GB gp3 root volume."
  }

  assert {
    condition = (
      length(aws_security_group.influx.ingress) == 1 &&
      one(aws_security_group.influx.ingress).from_port == 443 &&
      one(aws_security_group.influx.ingress).to_port == 443 &&
      one(aws_security_group.influx.ingress).protocol == "tcp"
    )
    error_message = "Expected security group to allow exactly one ingress rule: 443/tcp."
  }

  assert {
    condition     = strcontains(aws_instance.influx.user_data, "influxdb:2") && strcontains(aws_instance.influx.user_data, "caddy:2")
    error_message = "Expected user data to launch both influxdb:2 and caddy:2."
  }

  assert {
    condition     = output.influx_url == "https://203-0-113-10.sslip.io"
    error_message = "Expected influx_url output to use dashed EIP with sslip.io."
  }

  assert {
    condition     = output.influx_token_parameter == "/ps/dev/influx/token"
    error_message = "Expected influx_token_parameter to be /ps/dev/influx/token."
  }
}

# State carries over from the run above. A newer "latest" AL2023 AMI must not
# replace the instance: ignore_changes = [ami] keeps the first AMI.
run "ignores_a_newer_latest_ami" {
  command = apply

  override_data {
    target = data.aws_ssm_parameter.al2023_arm64
    values = {
      value = "ami-0bbbbbbbbbbbbbbbb"
    }
  }

  assert {
    condition     = nonsensitive(aws_instance.influx.ami) == "ami-0aaaaaaaaaaaaaaaa"
    error_message = "Expected ignore_changes = [ami] to keep the instance on its first AMI."
  }
}

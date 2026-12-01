locals {
  influx_token_parameter = "/ps/${var.stage}/influx/token"
  influx_host            = "${replace(aws_eip.influx.public_ip, ".", "-")}.sslip.io"
  influx_url             = "https://${local.influx_host}"
}

data "aws_vpc" "default" {
  default = true
}

data "aws_ssm_parameter" "al2023_arm64" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64"
}

resource "aws_eip" "influx" {
  domain = "vpc"

  tags = {
    Name = "${local.name_prefix}-influx-eip"
  }
}

resource "aws_security_group" "influx" {
  name        = "${local.name_prefix}-influx"
  description = "HTTPS-only ingress for InfluxDB behind Caddy; admin access via SSM Session Manager."
  vpc_id      = data.aws_vpc.default.id

  ingress {
    description = "HTTPS to Caddy reverse proxy"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  egress {
    description = "Outbound for Docker pulls, ACME TLS, and SSM"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_iam_role" "influx" {
  name = "${local.name_prefix}-influx"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "AllowEC2"
        Effect = "Allow"
        Principal = {
          Service = "ec2.amazonaws.com"
        }
        Action = "sts:AssumeRole"
      }
    ]
  })
}

resource "aws_iam_role_policy_attachment" "influx_ssm" {
  role       = aws_iam_role.influx.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_role_policy" "influx_token_param" {
  name = "${local.name_prefix}-influx-token-param"
  role = aws_iam_role.influx.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "WriteInfluxAdminToken"
        Effect   = "Allow"
        Action   = ["ssm:PutParameter", "ssm:GetParameter"]
        Resource = ["arn:aws:ssm:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:parameter${local.influx_token_parameter}"]
      }
    ]
  })
}

resource "aws_iam_instance_profile" "influx" {
  name = "${local.name_prefix}-influx"
  role = aws_iam_role.influx.name
}

resource "aws_instance" "influx" {
  ami                         = data.aws_ssm_parameter.al2023_arm64.value
  instance_type               = "t4g.small"
  iam_instance_profile        = aws_iam_instance_profile.influx.name
  vpc_security_group_ids      = [aws_security_group.influx.id]
  associate_public_ip_address = true

  metadata_options {
    http_endpoint = "enabled"
    http_tokens   = "required"
  }

  root_block_device {
    volume_type = "gp3"
    volume_size = 20
    encrypted   = true
  }

  user_data = templatefile("${path.module}/templates/influx-user-data.sh.tftpl", {
    eip_host        = local.influx_host
    token_parameter = local.influx_token_parameter
    region          = data.aws_region.current.region
  })

  tags = {
    Name = "${local.name_prefix}-influx"
  }

  # The AL2023 "latest" SSM parameter moves; without this every new AMI (or an
  # edited bootstrap script) would replace the instance and lose its data.
  lifecycle {
    ignore_changes = [ami, user_data]
  }
}

resource "aws_eip_association" "influx" {
  instance_id   = aws_instance.influx.id
  allocation_id = aws_eip.influx.id
}

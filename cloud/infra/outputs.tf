output "iot_endpoint" {
  description = "AWS IoT Core data endpoint (ATS) for MQTT/TLS connections."
  value       = data.aws_iot_endpoint.data.endpoint_address
}

output "iot_credentials_endpoint" {
  description = "AWS IoT Core credentials provider endpoint for temporary SigV4 credentials."
  value       = data.aws_iot_endpoint.credentials.endpoint_address
}

output "iot_role_alias" {
  description = "AWS IoT role alias name for the device HTTPS API."
  value       = aws_iot_role_alias.device.alias
}

output "table_names" {
  description = "Map from logical ParentSense table name to DynamoDB table name."
  value       = { for k, t in aws_dynamodb_table.tables : k => t.name }
}

output "media_bucket" {
  description = "Private S3 bucket name for hand-in and opt-in evidence photos."
  value       = aws_s3_bucket.media.bucket
}

output "influx_url" {
  description = "HTTPS endpoint for the InfluxDB v2 instance behind Caddy."
  value       = local.influx_url
}

output "influx_token_parameter" {
  description = "SSM Parameter Store SecureString path holding the InfluxDB admin token."
  value       = local.influx_token_parameter
}

output "cognito_user_pool_id" {
  description = "Cognito User Pool ID for Guardian Portal sign-in."
  value       = aws_cognito_user_pool.portal.id
}

output "cognito_client_id" {
  description = "Cognito public app client ID for Guardian Portal sign-in."
  value       = aws_cognito_user_pool_client.portal.id
}

output "portal_api_url" {
  description = "Base URL of the Guardian Portal HTTP API."
  value       = aws_apigatewayv2_api.portal.api_endpoint
}

output "device_api_url" {
  description = "Base URL of the Device IAM-authenticated HTTP API."
  value       = aws_apigatewayv2_api.device.api_endpoint
}

output "portal_url" {
  description = "HTTPS CloudFront URL hosting the static Guardian Portal."
  value       = "https://${aws_cloudfront_distribution.portal.domain_name}"
}

output "portal_bucket" {
  description = "Name of the private S3 bucket holding the static Guardian Portal."
  value       = aws_s3_bucket.portal.bucket
}

output "portal_distribution_id" {
  description = "ID of the CloudFront distribution serving the Guardian Portal."
  value       = aws_cloudfront_distribution.portal.id
}

output "desk_credentials" {
  description = "Per-desk IoT certificate and private key. Read with scripts/write-desk-credentials.sh."
  sensitive   = true
  value = {
    for desk, cert in aws_iot_certificate.desk : desk => {
      certificate_pem = cert.certificate_pem
      private_key     = cert.private_key
    }
  }
}

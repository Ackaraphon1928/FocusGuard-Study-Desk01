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

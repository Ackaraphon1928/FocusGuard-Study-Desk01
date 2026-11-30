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

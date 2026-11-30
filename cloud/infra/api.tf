locals {
  # Methods the Portal API serves (cloud/openapi/portal.json).
  portal_methods = ["GET", "POST", "PATCH", "DELETE"]
}

resource "aws_apigatewayv2_api" "portal" {
  name          = "${local.name_prefix}-portal"
  protocol_type = "HTTP"

  cors_configuration {
    allow_origins = var.portal_origin != "" ? [var.portal_origin] : ["http://localhost:5173"]
    allow_methods = concat(local.portal_methods, ["OPTIONS"])
    allow_headers = ["authorization", "content-type"]
    max_age       = 3600
  }
}

resource "aws_apigatewayv2_authorizer" "portal_jwt" {
  api_id           = aws_apigatewayv2_api.portal.id
  authorizer_type  = "JWT"
  identity_sources = ["$request.header.Authorization"]
  name             = "${local.name_prefix}-cognito-jwt"

  jwt_configuration {
    audience = [aws_cognito_user_pool_client.portal.id]
    issuer   = "https://${aws_cognito_user_pool.portal.endpoint}"
  }
}

resource "aws_apigatewayv2_integration" "portal_api" {
  api_id                 = aws_apigatewayv2_api.portal.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.fn["portal_api"].invoke_arn
  payload_format_version = "2.0"
}

# One route per method, not ANY: an ANY route also matches the browser's CORS preflight (OPTIONS),
# which then hits the JWT authorizer without a token and gets 401. With no OPTIONS route,
# API Gateway answers preflights itself from cors_configuration.
resource "aws_apigatewayv2_route" "portal_v1" {
  for_each           = toset(local.portal_methods)
  api_id             = aws_apigatewayv2_api.portal.id
  route_key          = "${each.value} /v1/{proxy+}"
  target             = "integrations/${aws_apigatewayv2_integration.portal_api.id}"
  authorization_type = "JWT"
  authorizer_id      = aws_apigatewayv2_authorizer.portal_jwt.id
}

resource "aws_apigatewayv2_stage" "portal" {
  api_id      = aws_apigatewayv2_api.portal.id
  name        = "$default"
  auto_deploy = true
}

resource "aws_lambda_permission" "portal_api" {
  statement_id  = "AllowPortalApiGateway"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.fn["portal_api"].function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.portal.execution_arn}/*/*"
}

resource "aws_apigatewayv2_api" "device" {
  name          = "${local.name_prefix}-device"
  protocol_type = "HTTP"
}

resource "aws_apigatewayv2_integration" "device_api" {
  api_id                 = aws_apigatewayv2_api.device.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.fn["device_api"].invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_integration" "vision_check" {
  api_id                 = aws_apigatewayv2_api.device.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.fn["vision_check"].invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "device_proxy" {
  api_id             = aws_apigatewayv2_api.device.id
  route_key          = "ANY /v1/devices/{proxy+}"
  target             = "integrations/${aws_apigatewayv2_integration.device_api.id}"
  authorization_type = "AWS_IAM"
}

resource "aws_apigatewayv2_route" "device_vision_check" {
  api_id             = aws_apigatewayv2_api.device.id
  route_key          = "POST /v1/devices/{thingId}/vision-check"
  target             = "integrations/${aws_apigatewayv2_integration.vision_check.id}"
  authorization_type = "AWS_IAM"
}

resource "aws_apigatewayv2_stage" "device" {
  api_id      = aws_apigatewayv2_api.device.id
  name        = "$default"
  auto_deploy = true
}

resource "aws_lambda_permission" "device_api" {
  statement_id  = "AllowDeviceApiGateway"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.fn["device_api"].function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.device.execution_arn}/*/*"
}

resource "aws_lambda_permission" "vision_check" {
  statement_id  = "AllowDeviceApiVisionCheck"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.fn["vision_check"].function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.device.execution_arn}/*/*"
}

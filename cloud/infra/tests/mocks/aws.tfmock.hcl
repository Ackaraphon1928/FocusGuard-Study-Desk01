mock_data "aws_caller_identity" {
  defaults = {
    account_id = "123456789012"
  }
}

mock_data "aws_region" {
  defaults = {
    region = "ap-southeast-1"
  }
}

mock_resource "aws_iam_role" {
  defaults = {
    arn = "arn:aws:iam::123456789012:role/mock-role"
  }
}

mock_resource "aws_lambda_function" {
  defaults = {
    arn        = "arn:aws:lambda:ap-southeast-1:123456789012:function:mock-fn"
    invoke_arn = "arn:aws:apigateway:ap-southeast-1:lambda:path/2015-03-31/functions/arn:aws:lambda:ap-southeast-1:123456789012:function:mock-fn/invocations"
  }
}

mock_resource "aws_s3_bucket" {
  defaults = {
    arn                         = "arn:aws:s3:::ps-dev-media-123456789012"
    bucket_regional_domain_name = "ps-dev-portal-123456789012.s3.ap-southeast-1.amazonaws.com"
  }
}

mock_resource "aws_cloudfront_distribution" {
  defaults = {
    arn         = "arn:aws:cloudfront::123456789012:distribution/E1234567890ABC"
    domain_name = "d111111abcdef8.cloudfront.net"
  }
}

mock_resource "aws_iot_topic_rule" {
  defaults = {
    arn = "arn:aws:iot:ap-southeast-1:123456789012:rule/mock_rule"
  }
}

mock_resource "aws_apigatewayv2_api" {
  defaults = {
    execution_arn = "arn:aws:execute-api:ap-southeast-1:123456789012:mockapi"
  }
}

mock_provider "aws" {
  source = "./tests/mocks"
}

mock_provider "local" {}

variables {
  alert_email = "guardian@example.com"
}

run "hosts_portal_privately_on_s3_and_cloudfront_with_spa_fallback" {
  command = apply

  assert {
    condition = (
      aws_s3_bucket_public_access_block.portal.block_public_acls &&
      aws_s3_bucket_public_access_block.portal.block_public_policy &&
      aws_s3_bucket_public_access_block.portal.ignore_public_acls &&
      aws_s3_bucket_public_access_block.portal.restrict_public_buckets
    )
    error_message = "Expected Portal S3 bucket to block all public access."
  }

  assert {
    condition = (
      aws_cloudfront_distribution.portal.default_root_object == "index.html" &&
      aws_cloudfront_distribution.portal.price_class == "PriceClass_100"
    )
    error_message = "Expected CloudFront default_root_object index.html and PriceClass_100."
  }

  assert {
    condition = anytrue([
      for e in aws_cloudfront_distribution.portal.custom_error_response :
      e.error_code == 404 && e.response_code == 200 && e.response_page_path == "/index.html"
      ]) && anytrue([
      for e in aws_cloudfront_distribution.portal.custom_error_response :
      e.error_code == 403 && e.response_code == 200 && e.response_page_path == "/index.html"
    ])
    error_message = "Expected CloudFront custom error responses mapping 403 and 404 to /index.html with HTTP 200."
  }

  assert {
    condition     = startswith(output.portal_url, "https://")
    error_message = "Expected portal_url output to be an HTTPS URL."
  }

  assert {
    condition     = output.portal_bucket == aws_s3_bucket.portal.bucket
    error_message = "Expected portal_bucket output to be the Portal S3 bucket name."
  }

  assert {
    condition     = output.portal_distribution_id == aws_cloudfront_distribution.portal.id
    error_message = "Expected portal_distribution_id output to be the Portal CloudFront distribution id."
  }
}

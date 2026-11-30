resource "aws_iot_topic_rule" "ingest" {
  name        = "ps_${var.stage}_ingest"
  description = "Route desk MQTT telemetry and lifecycle messages to the ingest Lambda."
  enabled     = true
  sql         = "SELECT *, topic(3) AS thing_id, topic(4) AS topic_name FROM 'parentsense/v1/+/+' WHERE topic(4) NOT IN ('cmd')"
  sql_version = "2016-03-23"

  lambda {
    function_arn = aws_lambda_function.fn["ingest"].arn
  }
}

resource "aws_iot_topic_rule" "ingest_cmd_ack" {
  name        = "ps_${var.stage}_ingest_cmd_ack"
  description = "Route desk command acknowledgements to the ingest Lambda."
  enabled     = true
  sql         = "SELECT *, topic(3) AS thing_id, 'cmd/ack' AS topic_name FROM 'parentsense/v1/+/cmd/ack'"
  sql_version = "2016-03-23"

  lambda {
    function_arn = aws_lambda_function.fn["ingest"].arn
  }
}

resource "aws_iot_topic_rule" "pairing" {
  name        = "ps_${var.stage}_pairing"
  description = "Register pairing code hashes reported through the settings Shadow."
  enabled     = true
  sql         = "SELECT state.reported.pairing AS pairing, topic(3) AS thing_id FROM '$aws/things/+/shadow/name/settings/update/accepted' WHERE isUndefined(state.reported.pairing) = false"
  sql_version = "2016-03-23"

  lambda {
    function_arn = aws_lambda_function.fn["pairing"].arn
  }
}

resource "aws_lambda_permission" "iot_ingest" {
  statement_id  = "AllowIoTIngestRule"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.fn["ingest"].function_name
  principal     = "iot.amazonaws.com"
  source_arn    = aws_iot_topic_rule.ingest.arn
}

resource "aws_lambda_permission" "iot_ingest_cmd_ack" {
  statement_id  = "AllowIoTCmdAckRule"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.fn["ingest"].function_name
  principal     = "iot.amazonaws.com"
  source_arn    = aws_iot_topic_rule.ingest_cmd_ack.arn
}

resource "aws_lambda_permission" "iot_pairing" {
  statement_id  = "AllowIoTPairingRule"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.fn["pairing"].function_name
  principal     = "iot.amazonaws.com"
  source_arn    = aws_iot_topic_rule.pairing.arn
}

resource "aws_lambda_permission" "s3_handin_check" {
  statement_id   = "AllowS3MediaHandins"
  action         = "lambda:InvokeFunction"
  function_name  = aws_lambda_function.fn["handin_check"].function_name
  principal      = "s3.amazonaws.com"
  source_arn     = aws_s3_bucket.media.arn
  source_account = data.aws_caller_identity.current.account_id
}

resource "aws_s3_bucket_notification" "media_handins" {
  bucket = aws_s3_bucket.media.id

  lambda_function {
    lambda_function_arn = aws_lambda_function.fn["handin_check"].arn
    events              = ["s3:ObjectCreated:*"]
    filter_prefix       = "handins/"
  }

  depends_on = [aws_lambda_permission.s3_handin_check]
}

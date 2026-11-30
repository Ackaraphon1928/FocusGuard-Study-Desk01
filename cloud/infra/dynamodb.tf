locals {
  dynamodb_tables = {
    households  = { has_sk = false, gsi = null, ttl = null }
    memberships = { has_sk = true, gsi = null, ttl = null }
    students    = { has_sk = true, gsi = null, ttl = null }
    devices = {
      has_sk = false
      gsi    = { name = "by_household", hash_key = "household_id" }
      ttl    = null
    }
    pairing_codes = { has_sk = false, gsi = null, ttl = "expires_at" }
    assignments = {
      has_sk = true
      gsi    = { name = "by_id", hash_key = "assignment_id" }
      ttl    = null
    }
    windows  = { has_sk = true, gsi = null, ttl = null }
    timeline = { has_sk = true, gsi = null, ttl = null }
    handins = {
      has_sk = false
      gsi    = { name = "by_assignment", hash_key = "assignment_id" }
      ttl    = null
    }
    evidence      = { has_sk = true, gsi = null, ttl = null }
    reports       = { has_sk = true, gsi = null, ttl = null }
    commands      = { has_sk = false, gsi = null, ttl = "expires_at" }
    ingest_dedupe = { has_sk = false, gsi = null, ttl = "expires_at" }
    audit         = { has_sk = true, gsi = null, ttl = null }
  }
}

resource "aws_dynamodb_table" "tables" {
  for_each = local.dynamodb_tables

  name         = "${local.name_prefix}-${each.key}"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "pk"
  range_key    = each.value.has_sk ? "sk" : null

  attribute {
    name = "pk"
    type = "S"
  }

  dynamic "attribute" {
    for_each = each.value.has_sk ? ["sk"] : []
    content {
      name = attribute.value
      type = "S"
    }
  }

  dynamic "attribute" {
    for_each = each.value.gsi != null ? [each.value.gsi.hash_key] : []
    content {
      name = attribute.value
      type = "S"
    }
  }

  dynamic "global_secondary_index" {
    for_each = each.value.gsi != null ? [each.value.gsi] : []
    content {
      name            = global_secondary_index.value.name
      projection_type = "ALL"

      key_schema {
        attribute_name = global_secondary_index.value.hash_key
        key_type       = "HASH"
      }
    }
  }

  dynamic "ttl" {
    for_each = each.value.ttl != null ? [each.value.ttl] : []
    content {
      enabled        = true
      attribute_name = ttl.value
    }
  }
}

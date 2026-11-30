mock_provider "aws" {
  override_data {
    target = data.aws_caller_identity.current
    values = {
      account_id = "123456789012"
    }
  }
}
mock_provider "local" {}

variables {
  alert_email = "guardian@example.com"
}

run "creates_monthly_budget_with_50_and_100_percent_alerts" {
  command = plan

  assert {
    condition     = aws_budgets_budget.monthly.budget_type == "COST"
    error_message = "Expected a COST budget."
  }

  assert {
    condition     = aws_budgets_budget.monthly.time_unit == "MONTHLY"
    error_message = "Expected a MONTHLY budget."
  }

  assert {
    condition     = aws_budgets_budget.monthly.limit_amount == "20" && aws_budgets_budget.monthly.limit_unit == "USD"
    error_message = "Expected the default monthly budget limit to be 20 USD."
  }

  assert {
    condition     = length(aws_budgets_budget.monthly.notification) == 2
    error_message = "Expected exactly two budget notifications (50% and 100%)."
  }

  assert {
    condition     = toset([for n in aws_budgets_budget.monthly.notification : n.threshold]) == toset([50, 100])
    error_message = "Expected budget notification thresholds at 50% and 100%."
  }

  assert {
    condition = alltrue([
      for n in aws_budgets_budget.monthly.notification :
      n.threshold_type == "PERCENTAGE" && contains(n.subscriber_email_addresses, var.alert_email)
    ])
    error_message = "Expected every notification to email var.alert_email using percentage thresholds."
  }
}

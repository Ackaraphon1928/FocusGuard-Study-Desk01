variable "region" {
  description = "AWS region for the ParentSense stack (default ap-southeast-1)."
  type        = string
  default     = "ap-southeast-1"
}

variable "stage" {
  description = "Deployment stage (dev accepts simulator assignment telemetry; prod rejects it)."
  type        = string
  default     = "dev"

  validation {
    condition     = contains(["dev", "prod"], var.stage)
    error_message = "stage must be \"dev\" or \"prod\"."
  }
}

variable "alert_email" {
  description = "Email address that receives monthly budget alerts at 50% and 100%."
  type        = string

  validation {
    condition     = can(regex("^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$", var.alert_email))
    error_message = "alert_email must be a valid email address."
  }
}

variable "monthly_budget_usd" {
  description = "Monthly AWS cost budget cap in USD."
  type        = number
  default     = 20

  validation {
    condition     = var.monthly_budget_usd > 0
    error_message = "monthly_budget_usd must be positive."
  }
}

variable "desks" {
  description = "IoT Thing names to provision (one certificate and Thing per desk)."
  type        = list(string)
  default     = ["desk001"]

  validation {
    condition = (
      length(var.desks) > 0 &&
      alltrue([for d in var.desks : can(regex("^[A-Za-z0-9:_-]{1,128}$", d))])
    )
    error_message = "desks must contain at least one valid AWS IoT Thing name."
  }
}

variable "lambda_zip" {
  description = "Path to the arm64 Python 3.12 Lambda deployment archive (relative to cloud/infra/)."
  type        = string
  default     = "placeholder.zip"
}

variable "portal_origin" {
  description = "Allowed CORS origin for the Guardian Portal (set to the portal_url output after first apply)."
  type        = string
  default     = ""
}

variable "handin_gemini" {
  description = "Google Cloud project and gcloud-generated AWS Workload Identity Federation configuration for photo hand-ins."
  type = object({
    project_id             = string
    aws_credentials_config = string
  })
  default = null
}

variable "vision_gemini" {
  description = "Google Cloud project and AWS Workload Identity Federation configuration for the activity checker. Configure only after confirming the project's image retention requirements."
  type = object({
    project_id             = string
    aws_credentials_config = string
  })
  default = null
}

variable "report_gemini" {
  description = "Google Cloud project and AWS federation configuration for text-only report narratives. Defaults to handin_gemini when unset."
  type = object({
    project_id             = string
    aws_credentials_config = string
  })
  default = null
}

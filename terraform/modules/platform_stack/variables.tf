variable "environment" {
  description = "Deployment environment name (dev or prod)."
  type        = string
}

variable "aws_region" {
  description = "Primary AWS region (default ap-southeast-1 Singapore)."
  type        = string
  default     = "ap-southeast-1"
}

variable "availability_zones" {
  description = "Explicit availability zones for subnet placement."
  type        = list(string)
  default     = ["ap-southeast-1a", "ap-southeast-1b"]
}

variable "vpc_cidr" {
  description = "CIDR block for the platform VPC."
  type        = string
  default     = "10.62.0.0/16"
}

variable "platform_api_image" {
  description = "ECR image URI for the FastAPI orchestrator."
  type        = string
}

variable "platform_ui_image" {
  description = "ECR image URI for the Streamlit workbench UI."
  type        = string
}

variable "entra_issuer_url" {
  description = "Microsoft Entra ID OIDC issuer URL for enterprise federation."
  type        = string
  default     = "https://login.microsoftonline.com/00000000-0000-0000-0000-000000000000/v2.0"
}

variable "entra_client_id" {
  description = "Microsoft Entra ID application (client) ID (placeholder; override via Secrets Manager/tfvars)."
  type        = string
  default     = "placeholder-entra-client-id"
}

variable "entra_client_secret" {
  description = "Microsoft Entra ID OIDC client secret injected at deploy time from AWS Secrets Manager."
  type        = string
  sensitive   = true
  default     = "inject-from-secrets-manager"
}

variable "log_retention_days" {
  description = "CloudWatch Logs retention period in days."
  type        = number
  default     = 365
}

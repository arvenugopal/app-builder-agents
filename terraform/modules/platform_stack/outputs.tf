output "cognito_user_pool_id" {
  description = "Amazon Cognito User Pool ID serving as single OIDC issuer."
  value       = aws_cognito_user_pool.platform.id
}

output "cognito_web_client_id" {
  description = "Public PKCE OIDC client ID for the web workbench."
  value       = aws_cognito_user_pool_client.web_ui.id
}

output "rds_endpoint" {
  description = "Private endpoint for RDS PostgreSQL 16 instance."
  value       = aws_db_instance.postgres.endpoint
}

output "sqs_events_queue_url" {
  description = "KMS-encrypted SQS queue URL for generated app events."
  value       = aws_sqs_queue.events.url
}

output "alb_dns_name" {
  description = "Internal Application Load Balancer DNS name."
  value       = aws_lb.platform.dns_name
}

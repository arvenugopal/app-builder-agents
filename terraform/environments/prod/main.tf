terraform {
  required_version = ">= 1.6.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 5.70.0"
    }
  }
}

provider "aws" {
  region = "ap-southeast-1"
}

module "platform" {
  source = "../../modules/platform_stack"

  environment        = "prod"
  aws_region         = "ap-southeast-1"
  vpc_cidr           = "10.63.0.0/16"
  platform_api_image = "111122223333.dkr.ecr.ap-southeast-1.amazonaws.com/aba-platform:prod"
  platform_ui_image  = "111122223333.dkr.ecr.ap-southeast-1.amazonaws.com/aba-ui:prod"
  log_retention_days = 365
}

output "cognito_user_pool_id" {
  description = "Prod Cognito User Pool ID."
  value       = module.platform.cognito_user_pool_id
}

output "alb_dns_name" {
  description = "Prod internal ALB DNS name."
  value       = module.platform.alb_dns_name
}

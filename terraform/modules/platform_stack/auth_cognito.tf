resource "aws_cognito_user_pool" "platform" {
  name                     = "aba-${var.environment}-user-pool"
  auto_verified_attributes = ["email"]
  mfa_configuration        = "ON"

  software_token_mfa_configuration {
    enabled = true
  }

  password_policy {
    minimum_length                   = 14
    require_lowercase                = true
    require_numbers                  = true
    require_symbols                  = true
    require_uppercase                = true
    temporary_password_validity_days = 7
  }

  account_recovery_setting {
    recovery_mechanism {
      name     = "verified_email"
      priority = 1
    }
  }
}

resource "aws_cognito_user_pool_domain" "platform" {
  domain       = "aba-${var.environment}-${data.aws_caller_identity.current.account_id}"
  user_pool_id = aws_cognito_user_pool.platform.id
}

resource "aws_cognito_resource_server" "builder_api" {
  identifier   = "aba"
  name         = "App Builder Agents API"
  user_pool_id = aws_cognito_user_pool.platform.id

  scope {
    scope_name        = "requirements"
    scope_description = "Stage 1 requirements agent scope"
  }
  scope {
    scope_name        = "architect"
    scope_description = "Stage 2 architect agent scope"
  }
  scope {
    scope_name        = "build:frontend"
    scope_description = "Stage 3 frontend developer scope"
  }
  scope {
    scope_name        = "build:backend"
    scope_description = "Stage 3 backend developer scope"
  }
  scope {
    scope_name        = "build:db"
    scope_description = "Stage 3 database engineer scope"
  }
  scope {
    scope_name        = "build:test"
    scope_description = "Stage 3 test engineer scope"
  }
  scope {
    scope_name        = "build:devops"
    scope_description = "Stage 3 devops engineer scope"
  }
  scope {
    scope_name        = "verify"
    scope_description = "Stage 5 deterministic verifier scope"
  }
  scope {
    scope_name        = "release"
    scope_description = "Stage 7 release agent scope"
  }
}

# Enterprise SSO federation with Microsoft Entra ID (Azure AD) via OIDC.
resource "aws_secretsmanager_secret" "entra_client_secret" {
  # checkov:skip=CKV2_AWS_57:Entra ID federated app secret rotation is governed by corporate Entra lifecycle policy
  name                    = "aba/${var.environment}/entra-oidc-client-secret"
  kms_key_id              = aws_kms_key.platform.arn
  recovery_window_in_days = 30
}

resource "aws_cognito_identity_provider" "entra_id" {
  user_pool_id  = aws_cognito_user_pool.platform.id
  provider_name = "MicrosoftEntraID"
  provider_type = "OIDC"

  provider_details = {
    authorize_scopes          = "openid profile email"
    client_id                 = var.entra_client_id
    client_secret             = var.entra_client_secret
    attributes_request_method = "GET"
    oidc_issuer               = var.entra_issuer_url
  }

  attribute_mapping = {
    email    = "email"
    username = "sub"
  }
}

resource "aws_cognito_user_pool_client" "web_ui" {
  name                                 = "aba-${var.environment}-web-ui"
  user_pool_id                         = aws_cognito_user_pool.platform.id
  generate_secret                      = false
  allowed_oauth_flows_user_pool_client = true
  allowed_oauth_flows                  = ["code"]
  allowed_oauth_scopes                 = ["openid", "profile", "email"]
  supported_identity_providers         = ["COGNITO", aws_cognito_identity_provider.entra_id.provider_name]
  callback_urls                        = ["https://aba-${var.environment}.internal.example/callback"]
  logout_urls                          = ["https://aba-${var.environment}.internal.example/logout"]
  prevent_user_existence_errors        = "ENABLED"
  access_token_validity                = 15
  id_token_validity                    = 15
  token_validity_units {
    access_token = "minutes"
    id_token     = "minutes"
  }
}

resource "aws_cognito_user_pool_client" "agent_backend" {
  name                                 = "aba-${var.environment}-agent-backend"
  user_pool_id                         = aws_cognito_user_pool.platform.id
  generate_secret                      = true
  allowed_oauth_flows_user_pool_client = true
  allowed_oauth_flows                  = ["client_credentials"]
  allowed_oauth_scopes                 = ["aba/build:backend"]
  access_token_validity                = 15
  token_validity_units {
    access_token = "minutes"
  }
  depends_on = [aws_cognito_resource_server.builder_api]
}

resource "aws_secretsmanager_secret" "agent_client_credentials" {
  # checkov:skip=CKV2_AWS_57:Secret rotation is triggered with Cognito app client secret rotation workflow
  name                    = "aba/${var.environment}/cognito-agent-backend-secret"
  kms_key_id              = aws_kms_key.platform.arn
  recovery_window_in_days = 30
}

resource "aws_cognito_user_group" "requester" {
  name         = "requester"
  user_pool_id = aws_cognito_user_pool.platform.id
  description  = "Authorized to approve requirements checkpoint"
}

resource "aws_cognito_user_group" "architect" {
  name         = "architect"
  user_pool_id = aws_cognito_user_pool.platform.id
  description  = "Authorized to approve architecture checkpoint"
}

resource "aws_cognito_user_group" "release_manager" {
  name         = "release-manager"
  user_pool_id = aws_cognito_user_pool.platform.id
  description  = "Authorized to approve release checkpoint"
}

resource "aws_cognito_user_group" "admin" {
  name         = "admin"
  user_pool_id = aws_cognito_user_pool.platform.id
  description  = "Platform administrator group"
}

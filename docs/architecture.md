# Architecture Overview — `app-builder-agents`

> **Status:** Production-grade reference build (not a production system). Designed as the greenfield companion to [`ai-software-factory`](https://github.com/arvenugopal/ai-software-factory), which handles governed feature-to-release changes on existing repositories.

## 1. Orchestration Split

- **LangGraph** owns control flow: typed `BuilderState`, durable checkpointing (PostgreSQL in Docker Compose / AWS; SQLite or in-memory offline), retries, bounded repair loops (`max_repair_rounds = 3`), kill-switch & budget enforcement, and three human-approval interrupts (`requirements`, `architecture`, `release`).
- **CrewAI** owns Stage 3 execution: five isolated engineering roles (`frontend_developer`, `backend_developer`, `database_engineer`, `test_engineer`, `devops_engineer`), each constrained by `ScopedWorkspaceGuard` file globs and command allow-lists.
- **LangChain** owns tool wrappers, reference template retrieval, and pluggable `ModelAdapter` bindings (**Amazon Bedrock** default in `ap-southeast-1`, Anthropic/OpenAI optional, deterministic Mock LLM offline).

## 2. Architecture Decisions (ADRs)

- **ADR-001 — Deterministic Verifier Outside Model Control:** Static analysis (`ruff`, `mypy`, `eslint`, `bandit`, `pip-audit`, `gitleaks`, `trivy`), contract tests, and cryptographic RS256 negative auth tests execute as deterministic subprocesses with `shell=False`. The LLM cannot waive, edit, or self-approve a failing check.
- **ADR-002 — Single OIDC Issuer (Cognito + Entra ID Federation; Keycloak Offline):** Human users authenticate with Authorization Code + PKCE (Web UI) or Device Code Flow (CLI). Agents and services use OAuth 2.0 `client_credentials` with short-lived (`<= 900s`) least-privilege scopes. Generated apps consume IdP config exclusively via environment variables (`OIDC_ISSUER`, `OIDC_AUDIENCE`, `OIDC_JWKS_URL`, `OIDC_CLIENT_ID`).
- **ADR-003 — Zero Long-Lived Cloud Credentials:** AWS workloads run strictly under least-privilege ECS task IAM roles with KMS-encrypted Secrets Manager storage for OAuth client secrets and RDS credentials.
- **ADR-004 — Bounded Repair Loops & Escalation:** Verifier failures map deterministically to the responsible CrewAI role (`frontend_developer`, `backend_developer`, `database_engineer`, `test_engineer`, `devops_engineer`). After 3 failed rounds the run halts cleanly with full diagnostic evidence rather than looping indefinitely.
- **ADR-005 — Tamper-Evident Audit Chain:** Every prompt (PII-redacted), tool call, file write (SHA-256 content hash), machine identity claim, verifier result, and human approval appends to a SHA-256 hash-chained log (`prev_hash -> entry_hash`).

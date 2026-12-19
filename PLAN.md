# App Builder Agents (`app-builder-agents`) — Implementation Plan

> **Scope & Status:** Production-grade reference build of a governed, OIDC-secured multi-agent application builder that turns plain-language requirements into multi-service apps (Next.js frontend, 2–3 FastAPI services, PostgreSQL, queue), tests, containers, AWS `ap-southeast-1` Terraform, optional Kubernetes manifests, a security review report, and SemVer release notes. Not a production platform; no cloud infrastructure is applied (`terraform validate`, `tflint`, and `checkov` run statically in CI).
>
> **Related Project:** Complements [`ai-software-factory`](https://github.com/arvenugopal/ai-software-factory) (governed feature-to-release changes on an existing repo) by focusing on greenfield, contract-first, OIDC-secured multi-service generation.

---

## 1. Orchestration Split: LangGraph vs. CrewAI vs. LangChain

| Layer | Technology | Responsibility |
| :--- | :--- | :--- |
| **Top-level Orchestrator** | **LangGraph** | Typed `BuilderState`, durable checkpointing (PostgreSQL in Docker Compose/AWS; SQLite/`MemorySaver` in offline tests), retries, bounded repair loops (`max_repair_rounds = 3`), resumable runs (`run_id` / `thread_id`), **3 human approval interrupts** (`requirements`, `architecture`, `release`), kill-switch checks, token/cost budget enforcement. |
| **Build Stage Execution** | **CrewAI Crew** | 5 specialized roles with isolated tools and hard file-scope globs: `frontend_developer`, `backend_developer`, `database_engineer`, `test_engineer`, `devops_engineer`. Each role executes inside `ScopedWorkspaceGuard` and receives targeted error output during repair loops. Implemented with a typed CrewAI integration adapter plus an offline deterministic execution path for CI without live LLM keys. |
| **Tools, Retrieval & Models** | **LangChain** | Tool wrappers (`read_file`, `write_file`, `list_files`, `run_allowlisted_cmd`, `lookup_template`), template/ADR retriever, and pluggable `ModelAdapter` (**Amazon Bedrock** default on `ap-southeast-1`, **Anthropic** optional, **OpenAI** optional, deterministic **Mock LLM** default for offline CI). |

---

## 2. Seven-Stage Pipeline & Review Stops

1. **Requirements Analyst** → Structured user stories, acceptance criteria, non-functional requirements (security, scale, availability), and clarifying questions when required context is missing.
   - **Human Checkpoint 1 (`requirements`)** — requires verified token group `requester` or `admin`.
2. **Architect** → Service split (Next.js frontend + 2–3 FastAPI services + PostgreSQL + SQS/queue), OpenAPI 3.1 contracts, SQL data model, endpoint auth matrix (roles & OAuth scopes), ADRs, and Mermaid architecture diagram.
   - **Human Checkpoint 2 (`architecture`)** — requires verified token group `architect` or `admin`.
   - ***PAUSE FOR USER REVIEW AFTER STAGE 2.***
3. **Build Crew (CrewAI)** → Contract-first generation in isolated folders:
   - `frontend/` (Next.js App Router + TypeScript + OIDC Authorization Code + PKCE config)
   - `services/<svc>/` (2–3 FastAPI services with JWKS RS256 JWT validation + role/scope guards)
   - `db/` (PostgreSQL DDL schema, indexes, migrations, seed scripts)
   - `tests/` (unit tests per service + auth matrix tests)
   - `infra/` (Dockerfiles, compose fragment, K8s manifest stubs)
4. **Integrator** → Full-stack `docker-compose.yml` (frontend, backend services, Postgres, queue/LocalStack mock, Keycloak realm), contract tests validated against OpenAPI specs, and deterministic seed data.
5. **Verifier (Deterministic — Outside Model Control)** → Executes `ruff`, `mypy`, `eslint` (via config/runner), `pytest`, OpenAPI contract tests, **cryptographic negative auth tests** (missing, expired, tampered signature, wrong issuer, wrong audience, wrong role/scope → MUST return `401`/`403`), `bandit`, `pip-audit`, `gitleaks`, and `trivy`.
   - Failures are mapped deterministically to the responsible CrewAI role (`frontend_developer`, `backend_developer`, `database_engineer`, `test_engineer`, `devops_engineer`) with exact error output. Bounded to **`max_repair_rounds = 3`**.
   - **Release Blocker:** Any endpoint accepting a missing, expired, tampered, or wrong-role token hard-blocks progression.
   - ***PAUSE FOR USER REVIEW AFTER STAGE 5.***
6. **Reviewer** → Automated security & quality review against acceptance criteria, OpenAPI auth matrix, **OWASP LLM Top 10**, and **OWASP ASVS**, producing `review_report.md` and `eval_report.json`.
7. **Release** → Container build specs/tags, generated app AWS `ap-southeast-1` Terraform (ECS Fargate, RDS Postgres, ALB, SQS, Cognito + Entra ID federation, Secrets Manager, KMS, CloudTrail), optional Kubernetes manifests (`k8s/`), SemVer release notes (`RELEASE_NOTES.md`), and local smoke test.
   - **Human Checkpoint 3 (`release`)** — requires verified token group `release-manager` or `admin`.
   - ***PAUSE FOR USER REVIEW AFTER STAGE 7.***

---

## 3. Authentication & Authorization Design (OAuth 2.0 / OIDC)

- **Single Issuer Strategy:**
  - **AWS:** Amazon Cognito User Pool (`ap-southeast-1`), federated with **Microsoft Entra ID (Azure AD)** via OIDC/SAML for enterprise SSO.
  - **Local / Docker Compose:** **Keycloak** container pre-loaded with a declarative realm (`infra/keycloak/realm-export.json`) mirroring Cognito groups, users, scopes, and machine clients.
  - **Tests / Offline CI:** Local ephemeral RS256 JWKS keypair & issuer verifying real cryptographic signatures, `iss`, `aud`, `exp`, `sub`, `groups`/`roles`, and `scope` claims (zero auth bypasses).
- **Human Flows:**
  - **Web UI:** Authorization Code + PKCE (`S256`).
  - **CLI (`aba login`):** OAuth 2.0 Device Authorization Grant (RFC 8628).
  - **RBAC Groups:** `requester`, `architect`, `release-manager`, `admin`. Policy engine verifies JWT claims on every approval API call and rejects wrong-role actors with `403 Forbidden`.
- **Machine Identities:**
  - Each agent and generated service has its own OAuth client (`client_credentials`), short-lived access tokens (`exp <= 900s`), and least-privilege scopes (`aba:requirements`, `aba:architect`, `aba:build:frontend`, `aba:build:backend`, `aba:build:db`, `aba:build:test`, `aba:build:devops`, `aba:verify`, `aba:release`).
  - AWS workloads use IAM task roles; zero static long-lived AWS keys.
- **Generated Apps (IdP-Agnostic Config):**
  - Configured purely via `OIDC_ISSUER`, `OIDC_AUDIENCE`, `OIDC_JWKS_URL`, `OIDC_CLIENT_ID` so the exact same app code runs against **Cognito**, **Entra ID**, or **Keycloak**.
  - Gateway and every FastAPI service validate RS256 JWTs via JWKS and enforce per-endpoint roles/scopes.

---

## 4. Governance & Safety Controls

- **Sandboxed Workspaces (`ScopedWorkspaceGuard`):** Resolves canonical paths inside `workspaces/<run_id>/`, blocks `..` traversal and symlinks, enforces per-agent write allow-lists, restricts shell execution to an explicit command allow-list (no arbitrary `shell=True`), and restricts network policy to package registries only.
- **Token & Cost Caps (`TokenBudget`):** Configurable per-run token and USD caps; aborts cleanly and transitions run to `budget_exceeded` when hit.
- **Kill Switch (`KillSwitch`):** Persistent run-level and global halt switch checked before every LangGraph node and CrewAI task execution.
- **Tamper-Evident Audit Log:** Append-only **SHA-256 hash chain** (`prev_hash -> entry_hash`) capturing prompts (PII-redacted), tool calls, file writes (with SHA-256 content hashes), machine-identity client IDs/scopes, verifier verdicts, and human approvals (verified `sub` + `groups`).

---

## 5. Three Sample Requirements

| ID | App | Roles | Services Generated |
| :--- | :--- | :--- | :--- |
| `todo-roles` | Multi-user Todo App with Roles | `viewer`, `member`, `admin` | Next.js frontend + `tasks-api` + `audit-api` + Postgres + SQS/queue |
| `expense-approval` | Expense Tracker with Manager Approval | `employee`, `manager`, `finance-admin` | Next.js frontend + `expenses-api` + `approvals-api` + `notifications-api` + Postgres + SQS/queue |
| `room-booking` | Room Booking (Mocked Payments & Email) | `guest`, `host`, `facility-admin` | Next.js frontend + `bookings-api` + `payments-mock-api` + `notifications-api` + Postgres + SQS/queue |

**Per-run Eval Report (`eval_report.json`):** `build_success`, `tests_passed`, `tests_total`, `acceptance_criteria_met`, `auth_tests_passed`, `auth_tests_total`, `repair_rounds`, `tokens_used`, `estimated_cost_usd`, `duration_seconds`, `audit_chain_valid`.

---

## 6. Repository Layout

```text
app-builder-agents/
├── PLAN.md
├── README.md                          # Description, Objective, Mermaid arch, LangGraph/CrewAI split, auth seq diagram, walkthrough, cost, OWASP threat model, 3-min demo
├── pyproject.toml                     # Package, CLI (aba), pytest, ruff, mypy, bandit
├── Dockerfile.platform                # Builder FastAPI orchestrator container (non-root)
├── Dockerfile.ui                      # Builder web UI container (non-root)
├── docker-compose.yml                 # Local platform: postgres + keycloak + platform-api + platform-ui
├── .dockerignore
├── .gitignore
├── .github/workflows/ci.yml           # ruff, mypy, bandit, pip-audit, pytest, gitleaks, offline E2E demo, Docker build, TF validate/tflint/checkov
├── config/
│   ├── settings.yaml                  # Budgets, max_repair_rounds=3, kill switch, Bedrock ap-southeast-1, OIDC defaults
│   ├── auth_policy.yaml               # Checkpoint role matrix & per-agent machine client scopes
│   └── verifier_policy.yaml           # Allowed commands, network policy, blocking scanners
├── infra/
│   └── keycloak/realm-export.json     # Offline OIDC realm mirroring Cognito groups, users, and agent client_credentials clients
├── samples/
│   ├── todo_roles.md
│   ├── expense_approval.md
│   └── room_booking.md
├── docs/
│   └── architecture.md                # ADRs, service boundaries, LangGraph/CrewAI split, OIDC federation design
├── src/aba/
│   ├── __init__.py
│   ├── config.py                      # YAML + ABA_* env settings
│   ├── models.py                      # Typed Pydantic contracts for all 7 stages, OIDC, governance, evals
│   ├── cli.py                         # aba CLI (login device-code, submit, approve, resume, status, kill, eval, demo)
│   ├── auth/
│   │   ├── oidc.py                    # RS256 JWKS JWT validator, PKCE helper, Device Code flow, Client Credentials, local test JWKS issuer
│   │   └── policy.py                  # Checkpoint RBAC policy engine & agent scope verifier
│   ├── governance/
│   │   ├── sandbox.py                 # ScopedWorkspaceGuard (file globs, path traversal guard, cmd allow-list)
│   │   ├── budget.py                  # Token & USD cost cap tracker + KillSwitch
│   │   └── audit.py                   # Append-only SHA-256 hash-chained audit logger + verifier
│   ├── llm/
│   │   └── adapters.py                # LangChain-compatible adapters: Bedrock (default), Anthropic, OpenAI, MockLLM
│   ├── stages/
│   │   ├── requirements.py            # Stage 1: user stories, acceptance criteria, NFRs, clarifying questions
│   │   ├── architect.py               # Stage 2: service split, OpenAPI 3.1, SQL model, auth matrix, ADRs, Mermaid
│   │   ├── integrator.py              # Stage 4: docker-compose, contract tests, seed data
│   │   ├── verifier.py                # Stage 5: deterministic ruff/mypy/eslint/pytest/contract/auth/bandit/pip-audit/gitleaks/trivy + repair routing
│   │   ├── reviewer.py                # Stage 6: code review vs acceptance criteria & OWASP LLM Top 10 / ASVS
│   │   └── release.py                 # Stage 7: containers, AWS TF, K8s manifests, SemVer release notes, smoke test, eval report
│   ├── crew/
│   │   └── build_crew.py              # Stage 3: CrewAI 5-agent build crew + LangChain scoped tools + contract-first generators
│   ├── graph/
│   │   └── orchestrator.py            # LangGraph top-level StateGraph with checkpointing, interrupts, retries, max-3 repair loop
│   ├── storage/
│   │   └── db.py                      # SQLAlchemy store (runs, checkpoints, approvals, audit_log, eval_reports)
│   ├── api/
│   │   └── app.py                     # FastAPI orchestrator API with OIDC JWT auth & live run status
│   └── ui/
│       └── app.py                     # Streamlit web UI: submit requirement, live graph tracker, checkpoint approvals, artifacts
├── terraform/
│   ├── .tflint.hcl
│   ├── modules/platform_stack/        # AWS ap-southeast-1: Cognito + Entra ID federation + Secrets Manager, ECS Fargate, RDS PG, ALB, SQS, KMS, CloudTrail
│   │   ├── versions.tf
│   │   ├── variables.tf
│   │   ├── kms.tf
│   │   ├── vpc.tf
│   │   ├── auth_cognito.tf            # Cognito User Pool, Resource Server, App Clients, Groups, Entra ID OIDC IdP, Secrets Manager
│   │   ├── data_and_queue.tf          # KMS-encrypted RDS Postgres, SQS + DLQ, S3 artifacts + access logs + lifecycle
│   │   ├── observability.tf           # KMS CloudWatch Logs, multi-region CloudTrail, encrypted SNS alerts
│   │   ├── iam.tf                     # Least-privilege ECS task/execution roles (no static keys)
│   │   ├── compute_and_alb.tf         # ALB (HTTPS), ECS Fargate API & UI (readonlyRootFilesystem=true)
│   │   └── outputs.tf
│   └── environments/
│       ├── dev/main.tf
│       └── prod/main.tf
└── tests/
    ├── conftest.py                    # Local ephemeral RS256 JWKS issuer & signed role/machine token fixtures
    ├── unit/
    │   ├── test_auth_and_policy.py
    │   ├── test_governance_sandbox_audit.py
    │   ├── test_stages_1_2.py
    │   ├── test_crew_and_integrator.py
    │   ├── test_verifier_and_repair.py
    │   └── test_reviewer_and_release.py
    └── integration/
        ├── test_graph_resume_and_gates.py
        └── test_api_e2e_samples.py
```

---

## 7. Build Schedule & Review Checkpoints

- **Stage 1 & 2 Build** (Bootstrap, Auth/OIDC, Governance, LLM adapters, Requirements Analyst, Architect + tests + `ruff`/`mypy`) → **STOP FOR REVIEW**
- **Stage 3, 4 & 5 Build** (CrewAI 5-agent build crew generating Next.js + FastAPI services + DB + tests + Infra, Integrator with `docker-compose`/contract tests/seed data, Deterministic Verifier with real RS256 negative auth tests + bounded max-3 repair loop + tests) → **STOP FOR REVIEW**
- **Stage 6 & 7 Build** (Reviewer, Release generator with AWS TF/K8s/release notes/eval report, LangGraph orchestrator + checkpointing + interrupts, FastAPI + Streamlit UI + CLI, Platform AWS `ap-southeast-1` Terraform `dev`/`prod` with Cognito + Entra ID federation, Docker Compose + Keycloak realm, CI workflow, `README.md`, publish to `arvenugopal/app-builder-agents` and verify green CI) → **STOP FOR REVIEW**

---

## 8. Constraints

- Synthetic sample requirements and local offline Keycloak/RS256 fixtures only; zero real secrets or static cloud keys.
- All commits authored solely as `Venugopal A.R. <venugopal.ar@gmail.com>`. Zero AI co-author trailers or "generated by/with" text anywhere.
- Never run `terraform apply` or deploy cloud infrastructure.
- Label clearly as a **production-grade reference build**, never "in production".

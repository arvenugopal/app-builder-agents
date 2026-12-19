# App Builder Agents (`app-builder-agents`)

> **Status:** Production-grade reference build (not a production platform). Generates multi-service applications locally using mock LLM mode by default; no cloud infrastructure is deployed (`terraform validate`, `tflint`, and `checkov` run statically in CI).
>
> **Related Project:** Complements [`ai-software-factory`](https://github.com/arvenugopal/ai-software-factory), which handles governed feature-to-release changes on an existing repository. `app-builder-agents` covers **greenfield, contract-first, OIDC-secured multi-service application generation**.

## Description

`app-builder-agents` is a governed multi-agent platform that turns a plain-language requirement submitted by an OIDC-authenticated user into a multi-service application: **Next.js frontend**, **2–3 FastAPI backend services**, **PostgreSQL schema & seed data**, **message queue wiring**, **unit & OpenAPI contract tests**, **containers**, **AWS `ap-southeast-1` Terraform**, **optional Kubernetes manifests**, a **security review report**, and **SemVer release notes**.

Every stage is auditable in a **SHA-256 hash-chained audit log**, bounded by token/cost caps and a kill switch, protected by **OAuth 2.0 / OIDC** (Amazon Cognito + Microsoft Entra ID federation, Keycloak offline), gated at **three human checkpoints** (`requirements`, `architecture`, `release`), and verified by a **deterministic Verifier outside model control** that blocks release if any endpoint accepts missing, expired, tampered, or wrong-role JWTs.

## Objective

Show how enterprise platform engineering teams can combine **LangGraph**, **CrewAI**, and **LangChain** safely without sacrificing security boundaries, identity hygiene, or release control:

1. **Contract-first multi-service generation:** OpenAPI 3.1 contracts and an endpoint RBAC auth matrix precede code generation.
2. **IdP-agnostic zero-trust auth:** Generated apps validate RS256 JWTs via JWKS in every service and switch between **Amazon Cognito**, **Microsoft Entra ID**, and **Keycloak** via configuration only.
3. **Hard deterministic release gates:** Static analysis, contract checks, and cryptographic negative auth tests execute outside LLM control, routing failures back to the owning CrewAI role (max 3 repair rounds).
4. **Full traceability:** Every prompt (PII-redacted), tool call, file write (SHA-256 content hash), machine identity scope, and human approval is hash-chained.

---

## Architecture

```mermaid
flowchart LR
    U["Signed-in User\n(Web UI PKCE / CLI Device Code)"] --> API["Orchestrator API\n(FastAPI + OIDC JWKS)"]
    subgraph LG["LangGraph Top-Level Orchestrator (Checkpointed)"]
        S1["1. Requirements Analyst"] --> G1{"Checkpoint 1\n(requester/admin)"}
        G1 --> S2["2. Architect\n(OpenAPI, SQL, Auth Matrix, ADRs)"] --> G2{"Checkpoint 2\n(architect/admin)"}
        G2 --> S3["3. CrewAI Build Crew\n(5 Scoped Roles)"]
        S3 --> S4["4. Integrator\n(Compose, Contracts, Seed)"]
        S4 --> S5["5. Deterministic Verifier\n(ruff, mypy, bandit, pytest, RS256 Auth)"]
        S5 -->|"fail & rounds < 3"| S3
        S5 -->|"pass"| S6["6. Reviewer\n(OWASP LLM / ASVS)"]
        S6 --> S7["7. Release\n(TF, K8s, Notes, Eval)"] --> G3{"Checkpoint 3\n(release-manager/admin)"}
    end
    API --> LG
    LG --> AUD[("SHA-256 Hash-Chained\nAudit Log")]
    LG --> WS[("Sandboxed Workspace\nworkspaces/<run_id>/")]
```

---

## How LangGraph and CrewAI Split the Work

| Concern | LangGraph | CrewAI Crew | LangChain |
| :--- | :---: | :---: | :---: |
| Typed state, durable checkpoints, resumable runs | **Primary** | — | — |
| Human-in-the-loop interrupts (3 checkpoints) | **Primary** | — | — |
| Retries, kill switch, token/cost caps, max-3 repair loop | **Primary** | — | — |
| Scoped code generation (`frontend`, `services`, `db`, `tests`, `infra`) | Triggers Stage 3 | **Primary (5 roles)** | Tool wrappers |
| Pluggable model adapters (`Bedrock`, `Anthropic`, `OpenAI`, `Mock`) | Invokes | Invokes | **Primary** |
| Deterministic Verifier (outside model control) | Routes failures | Receives feedback | — |

---

## OAuth 2.0 / OIDC Authentication Sequence

```mermaid
sequenceDiagram
    participant User as Enterprise User
    participant Entra as Microsoft Entra ID
    participant Cognito as Cognito (or Keycloak Offline)
    participant Web as Web UI / CLI
    participant API as Orchestrator API
    participant Agent as CrewAI Agent (Machine Client)
    participant GenSvc as Generated FastAPI Service

    User->>Web: Sign in (Web: Auth Code + PKCE / CLI: Device Code)
    Web->>Cognito: Redirect / authorize
    Cognito->>Entra: Federated OIDC/SAML SSO
    Entra-->>Cognito: Verified identity & groups
    Cognito-->>Web: RS256 Access + ID Tokens (15m TTL)
    Web->>API: POST /runs & /approve (Bearer JWT)
    API->>Cognito: Fetch JWKS public keys
    API-->>API: Verify RS256 sig, iss, aud, exp, RBAC group
    Agent->>Cognito: client_credentials (short-lived scoped token)
    Cognito-->>Agent: Machine JWT (e.g. aba:build:backend, <=15m)
    GenSvc->>Cognito: Fetch JWKS (config-only OIDC_JWKS_URL)
    GenSvc-->>GenSvc: Enforce RS256 + role + scope per endpoint
```

---

## Sample Run Walkthrough (`todo-roles`)

1. **Stage 1 (Requirements):** User submits [samples/todo_roles.md](samples/todo_roles.md). Produces 3 user stories (`viewer`, `member`, `admin`), acceptance criteria, and NFRs. Pauses at `awaiting_requirements_approval`.
2. **Checkpoint 1 (`requester` / `admin`):** Approved with verified JWT claims recorded in the audit chain.
3. **Stage 2 (Architect):** Generates service split (`frontend`, `tasks-api`, `audit-api`, `postgres`, `queue`), OpenAPI 3.1 specs, SQL DDL, 5-endpoint auth matrix, 3 ADRs, and Mermaid diagram. Pauses at `awaiting_architecture_approval`.
4. **Checkpoint 2 (`architect` / `admin`):** Wrong-role attempts (e.g., `requester`) return **`403 Forbidden`**; valid `architect` token resumes build.
5. **Stages 3–4 (Build Crew + Integrator):** Generates Next.js UI (`frontend/lib/oidc.ts`), FastAPI services under `services/<svc>/app/`, Postgres DDL + seed, unit & contract tests, Dockerfiles, and full-stack `docker-compose.yml` (with Keycloak realm).
6. **Stage 5 (Deterministic Verifier):** Runs `ruff`, `bandit`, per-service `mypy`, `pytest`, OpenAPI contract tests, and **29/29 cryptographic RS256 negative auth checks** (`missing`/`expired`/`tampered` → `401`, `wrong role`/`missing scope` → `403`, valid → `200`). Optional binaries (`eslint`, `gitleaks`, `trivy`) execute when installed on `PATH`.
7. **Stages 6–7 (Reviewer + Release):** Writes `review_report.md`, `RELEASE_NOTES.md`, `k8s/deployment.yaml`, `infra/terraform/main.tf`, and `eval_report.json`. Pauses at `awaiting_release_approval` for `release-manager` / `admin`.

---

## Cost per App (AWS `ap-southeast-1` Estimate)

*Illustrative estimate assuming Amazon Bedrock (Claude 3.5 Sonnet), ~80k–120k total tokens across 7 stages + 0–2 repair rounds, and shared dev/platform infrastructure. Verify current AWS Singapore pricing prior to budgeting.*

| Component | Basis / Assumption | Est. Cost / Generated App |
| :--- | :--- | :---: |
| Amazon Bedrock LLM | ~90k input tokens (`~$0.27`) + ~15k output tokens (`~$0.23`) | `~$0.50` |
| Repair loop overhead (avg. 1 round) | ~30k extra tokens targeted to failing role | `~$0.15` |
| Amortized platform infra (ECS + RDS + ALB + SQS + Cognito + KMS + CloudTrail) | Shared `~$220/mo` baseline ÷ 40–100 runs | `~$2.20 – $5.50` |
| **Total variable AI cost per app** | LLM + bounded repair loop | **`~$0.65`** |
| **Fully loaded cost (at 50 apps/month)** | Variable + amortized platform | **`~$5.05`** |

---

## Threat Model (OWASP LLM Top 10 & OWASP ASVS)

| Standard | Threat / Control | Mitigation in This Reference Build |
| :--- | :--- | :--- |
| **LLM01** | Prompt Injection | Requirements & generated code cannot weaken Stage 5 deterministic verifier or bypass RBAC checks. |
| **LLM02** | Insecure Output Handling | `bandit`, `ruff`, `mypy`, and OpenAPI contract tests validate generated code before release. |
| **LLM06** | Excessive Agency | Per-role `ScopedWorkspaceGuard` file globs, `shell=False` command allow-list, registry-only network hosts, and `<= 15m` machine scopes. |
| **LLM08 / DoS** | Unbounded Loop / Cost Runaway | `max_repair_rounds = 3`, `TokenBudget` hard token/USD caps, and global/run-level `KillSwitch`. |
| **ASVS V2 / V3** | Broken Authentication / Session | Amazon Cognito (MFA ON) + Entra ID federation / Keycloak offline; PKCE `S256` (Web) and Device Code (CLI); RS256 JWKS verification. |
| **ASVS V4** | Broken Access Control | Every checkpoint checks JWT `groups`; every generated endpoint enforces role + scope and is blocked if any negative test fails. |
| **ASVS V7 / V14** | Audit & Secrets Hygiene | SHA-256 hash-chained PII-redacted audit log; KMS-encrypted Secrets Manager; zero static AWS keys; Terraform scanned via `tflint` & `checkov`. |

---

## 3-Minute Demo Script

### Option A: Offline CLI End-to-End (All 3 Sample Apps)

```bash
python3.12 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/aba demo --sample todo_roles --provider mock
.venv/bin/aba demo --sample expense_approval --provider mock
.venv/bin/aba demo --sample room_booking --provider mock
```

Inspect generated outputs under `workspaces/demo-<sample>/`:
- `services/*/app/auth.py` & `services/*/app/main.py`
- `frontend/lib/oidc.ts` & `docker-compose.yml`
- `k8s/deployment.yaml`, `review_report.md`, `RELEASE_NOTES.md`, `eval_report.json`

### Option B: Docker Compose (Postgres + Keycloak + Platform API + Web UI)

```bash
docker compose up --build
```

1. **Keycloak:** `http://localhost:8080` (realm `aba-platform` auto-imported from [infra/keycloak/realm-export.json](infra/keycloak/realm-export.json)).
2. **Web UI:** `http://localhost:8501` — submit a requirement with a `requester` token, watch the live run table, approve `requirements` (`requester`), `architecture` (`architect`), and `release` (`release-manager`), and verify the SHA-256 audit chain.
3. **Platform Terraform (`dev` & `prod`):** Review AWS `ap-southeast-1` Cognito + Entra ID federation, RDS Postgres, SQS, ALB, ECS Fargate, KMS, and CloudTrail under [terraform/](terraform/) (validated in [.github/workflows/ci.yml](.github/workflows/ci.yml); never applied).
4. **Optional Kubernetes / EKS Manifests:** Review the hardened `restricted` Pod Security Standard manifests (`namespace`, `configmap`, `platform-api`, `platform-ui`, `networkpolicy`, `ingress`, `kustomization`) under [k8s/](k8s/).

### Option C: Local Python API + Streamlit UI (No Docker Required)

```bash
# Terminal 1 — FastAPI Orchestrator API (SQLite + Mock LLM)
.venv/bin/uvicorn aba.api.app:app --port 8000

# Terminal 2 — Streamlit Workbench UI (http://localhost:8501)
.venv/bin/streamlit run src/aba/ui/app.py
```

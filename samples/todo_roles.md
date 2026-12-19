# Multi-User Todo App with Roles (`todo-roles`)

Build a multi-user todo management application with role-based access control:
- Roles: `viewer` (read-only tasks), `member` (create and update own tasks), `admin` (delete any task and inspect audit logs).
- Services: Next.js frontend, `tasks-api` FastAPI service, `audit-api` FastAPI service, PostgreSQL database, and SQS/message queue for task change events.
- Auth: OAuth 2.0 / OIDC sign-in (Cognito, Entra ID, or Keycloak via config) with JWT validation at every service endpoint.
- Non-functional: p95 latency under 300ms, 99.9% availability, TLS 1.3 in transit, KMS encryption at rest, zero cross-role privilege escalation.

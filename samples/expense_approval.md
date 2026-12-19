# Expense Tracker with Manager Approval (`expense-approval`)

Build a corporate expense tracking application with manager approval workflow:
- Roles: `employee` (submit and view own expense claims), `manager` (approve or reject pending claims), `finance-admin` (mark approved claims reimbursed and view reports).
- Services: Next.js frontend, `expenses-api`, `approvals-api`, `notifications-api` (mocked email), PostgreSQL database, and SQS/message queue for approval notifications.
- Auth: OAuth 2.0 / OIDC sign-in with RS256 JWT validation and strict per-endpoint role checks.
- Non-functional: immutable approval audit trail, p95 under 400ms, 99.9% availability, KMS encryption at rest.

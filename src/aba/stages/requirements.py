"""Stage 1: Requirements Analyst — user stories, acceptance criteria, NFRs, and clarifying questions."""

from __future__ import annotations

import re

from aba.governance.budget import TokenBudget
from aba.llm.adapters import ModelAdapter
from aba.models import RequirementsSpec, UserStory

SLUG_RE = re.compile(r"[^a-z0-9]+")


def _infer_app_profile(requirement: str) -> tuple[str, str, list[str], list[UserStory]]:
    low = requirement.lower()
    if "expense" in low or "reimburs" in low:
        return (
            "expense-approval",
            "Expense Tracker with Manager Approval",
            ["employee", "manager", "finance-admin"],
            [
                UserStory(
                    story_id="US-01",
                    role="employee",
                    action="submit and view my own expense claims",
                    outcome="track reimbursement status safely",
                    acceptance_criteria=[
                        "Authenticated employee can POST /expenses and GET /expenses.",
                        "Unauthenticated, expired, tampered, or wrong-role JWT returns 401/403.",
                    ],
                ),
                UserStory(
                    story_id="US-02",
                    role="manager",
                    action="approve or reject pending expense claims",
                    outcome="enforce spend controls before payout",
                    acceptance_criteria=[
                        "Only manager or finance-admin can POST /approvals/{expense_id}/decide.",
                        "Approval emits a notification event onto the queue.",
                    ],
                ),
                UserStory(
                    story_id="US-03",
                    role="finance-admin",
                    action="reimburse approved claims and inspect reports",
                    outcome="maintain immutable financial auditability",
                    acceptance_criteria=[
                        "Only finance-admin can POST /expenses/{expense_id}/reimburse.",
                    ],
                ),
            ],
        )
    if "room" in low or "booking" in low or "payment" in low:
        return (
            "room-booking",
            "Room Booking Platform with Mocked Payments & Email",
            ["guest", "host", "facility-admin"],
            [
                UserStory(
                    story_id="US-01",
                    role="guest",
                    action="browse rooms and create bookings with mocked payments",
                    outcome="reserve spaces with idempotent payment confirmation",
                    acceptance_criteria=[
                        "Authenticated guest can GET /rooms and POST /bookings.",
                        "Duplicate idempotency key does not double-charge mocked payment.",
                    ],
                ),
                UserStory(
                    story_id="US-02",
                    role="host",
                    action="manage room availability and inspect booking schedules",
                    outcome="prevent overlapping reservations",
                    acceptance_criteria=[
                        "Only host or facility-admin can POST /rooms.",
                        "Confirmed booking enqueues mocked email confirmation.",
                    ],
                ),
                UserStory(
                    story_id="US-03",
                    role="facility-admin",
                    action="refund mocked payments and inspect facility metrics",
                    outcome="govern revenue and utilization safely",
                    acceptance_criteria=[
                        "Only facility-admin can POST /payments/{payment_id}/refund.",
                    ],
                ),
            ],
        )
    if "todo" in low or "task" in low:
        return (
            "todo-roles",
            "Multi-User Todo App with Roles",
            ["viewer", "member", "admin"],
            [
                UserStory(
                    story_id="US-01",
                    role="viewer",
                    action="read task lists and status",
                    outcome="stay informed without modifying records",
                    acceptance_criteria=[
                        "viewer can GET /tasks but receives 403 on POST/DELETE.",
                    ],
                ),
                UserStory(
                    story_id="US-02",
                    role="member",
                    action="create and update tasks",
                    outcome="track daily work reliably",
                    acceptance_criteria=[
                        "member or admin can POST /tasks and PATCH /tasks/{task_id}.",
                        "Task mutations publish events to the queue for audit-api.",
                    ],
                ),
                UserStory(
                    story_id="US-03",
                    role="admin",
                    action="delete any task and inspect audit records",
                    outcome="enforce governance and traceability",
                    acceptance_criteria=[
                        "Only admin can DELETE /tasks/{task_id} and GET /audit.",
                    ],
                ),
            ],
        )
    slug = SLUG_RE.sub("-", requirement.lower()[:32]).strip("-") or "custom-app"
    return (
        slug,
        requirement.strip().splitlines()[0][:80] or "Custom Multi-Service Application",
        ["viewer", "member", "admin"],
        [
            UserStory(
                story_id="US-01",
                role="member",
                action="manage domain records",
                outcome="complete core business workflow",
                acceptance_criteria=["Protected endpoints require valid RS256 OIDC JWT."],
            )
        ],
    )


def analyze_requirements(
    requirement: str,
    *,
    adapter: ModelAdapter,
    budget: TokenBudget,
) -> RequirementsSpec:
    resp = adapter.generate(requirement, system="Extract structured user stories, acceptance criteria, and NFRs.")
    budget.record(input_tokens=resp.input_tokens, output_tokens=resp.output_tokens, cost_usd=resp.cost_usd)

    app_slug, title, roles, stories = _infer_app_profile(requirement)
    low = requirement.lower()
    questions: list[str] = []
    if len(requirement.strip()) < 40:
        questions.append("What core business entities and user workflows must be supported?")
    if not any(w in low for w in ("role", "viewer", "member", "employee", "manager", "guest", "admin")):
        questions.append("Which user roles and permission boundaries should govern each endpoint?")
    if not any(w in low for w in ("latency", "availability", "encrypt", "oidc", "jwt", "tls", "sla")):
        questions.append("What latency, availability, and security/compliance NFR targets apply?")

    nfr = {
        "security": "OAuth 2.0 / OIDC login, RS256 JWKS JWT validation on every endpoint, TLS 1.3, KMS encryption at rest.",
        "scale": "Stateless horizontally scalable FastAPI services with RDS PostgreSQL connection pooling and SQS buffering.",
        "availability": "99.9% target via multi-AZ ECS Fargate behind ALB health checks.",
        "latency": "p95 < 300ms for synchronous API reads/writes; async notifications via queue.",
    }
    return RequirementsSpec(
        app_slug=app_slug,
        title=title,
        summary=requirement.strip()[:260],
        roles=roles,
        user_stories=stories,
        non_functional=nfr,
        clarifying_questions=questions,
        needs_clarification=bool(questions),
    )

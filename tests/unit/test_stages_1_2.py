"""Unit tests for Stage 1 (Requirements Analyst) and Stage 2 (Architect) across all 3 sample apps."""

from __future__ import annotations

from pathlib import Path

from aba.governance.budget import TokenBudget
from aba.llm.adapters import MockLLMAdapter
from aba.stages.architect import design_architecture
from aba.stages.requirements import analyze_requirements


def test_all_three_sample_requirements_produce_complete_architecture(repo_root: Path) -> None:
    samples = [
        ("todo_roles.md", "todo-roles", 2),
        ("expense_approval.md", "expense-approval", 3),
        ("room_booking.md", "room-booking", 3),
    ]
    adapter = MockLLMAdapter()
    for filename, expected_slug, expected_backends in samples:
        text = (repo_root / "samples" / filename).read_text(encoding="utf-8")
        budget = TokenBudget()
        req = analyze_requirements(text, adapter=adapter, budget=budget)
        assert req.app_slug == expected_slug
        assert req.needs_clarification is False
        assert len(req.roles) == 3
        assert len(req.user_stories) == 3

        arch = design_architecture(req, adapter=adapter, budget=budget)
        backends = [s for s in arch.services if s.kind == "backend"]
        assert len(backends) == expected_backends
        assert len(arch.openapi_specs) == expected_backends
        assert "CREATE TABLE" in arch.sql_schema
        assert arch.auth_matrix
        assert len(arch.adrs) == 3
        assert "flowchart LR" in arch.mermaid_diagram
        assert budget.tokens_used > 0


def test_underspecified_requirement_triggers_clarifying_questions() -> None:
    req = analyze_requirements("Build an app", adapter=MockLLMAdapter(), budget=TokenBudget())
    assert req.needs_clarification is True
    assert len(req.clarifying_questions) >= 2

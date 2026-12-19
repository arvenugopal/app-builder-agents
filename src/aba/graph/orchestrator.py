"""LangGraph top-level orchestrator with checkpointing, 3 human approval gates, bounded max-3 repair loop, and resume."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph

from aba.auth.policy import AuthPolicyEngine
from aba.config import AppConfig
from aba.crew.build_crew import BuildCrew
from aba.governance.audit import AuditLogger
from aba.governance.budget import KillSwitch, TokenBudget
from aba.llm.adapters import ModelAdapter
from aba.models import (
    ApprovalRecord,
    ArchitectureSpec,
    CheckpointName,
    CrewRole,
    RequirementsSpec,
    TokenClaims,
)
from aba.stages.architect import design_architecture
from aba.stages.integrator import integrate_app
from aba.stages.release import prepare_release
from aba.stages.requirements import analyze_requirements
from aba.stages.reviewer import ReviewReport, review_generated_app
from aba.stages.verifier import VerificationReport, run_verifier
from aba.storage.db import RunDatabase


class BuilderState(TypedDict, total=False):
    run_id: str
    requirement: str
    started_at: float
    stage: str
    status: str
    pending_checkpoint: str | None
    requirements: RequirementsSpec
    architecture: ArchitectureSpec
    repair_rounds: int
    failed_roles: list[CrewRole]
    repair_feedback: str
    verification: VerificationReport
    review: ReviewReport
    eval_report: dict[str, Any]
    approvals: list[dict[str, Any]]
    workspace_path: str


class AppBuilderOrchestrator:
    """Drives the 7-stage LangGraph pipeline with durable checkpoints and RBAC human gates."""

    def __init__(
        self,
        *,
        config: AppConfig,
        adapter: ModelAdapter,
        policy_engine: AuthPolicyEngine,
        db: RunDatabase,
        audit: AuditLogger,
        kill_switch: KillSwitch,
        workspaces_dir: Path | None = None,
    ) -> None:
        self.config = config
        self.adapter = adapter
        self.policy_engine = policy_engine
        self.db = db
        self.audit = audit
        self.kill_switch = kill_switch
        self.workspaces_dir = Path(workspaces_dir or config.orchestrator.workspaces_dir)
        self.workspaces_dir.mkdir(parents=True, exist_ok=True)
        self.checkpointer = MemorySaver()
        self._budgets: dict[str, TokenBudget] = {}
        self.graph = self._compile_graph()

    def _budget_for(self, run_id: str) -> TokenBudget:
        b = self._budgets.get(run_id)
        if b is None:
            b = TokenBudget(
                max_tokens=self.config.orchestrator.max_tokens_per_run,
                max_cost_usd=self.config.orchestrator.max_cost_usd_per_run,
            )
            self._budgets[run_id] = b
        return b

    def _persist(self, state: dict[str, Any] | BuilderState) -> None:
        req = state.get("requirements")
        self.db.save_run(
            run_id=state["run_id"],
            app_slug=req.app_slug if req else "",
            requirement=state.get("requirement", ""),
            stage=state.get("stage", "init"),
            status=state.get("status", "running"),
            repair_rounds=int(state.get("repair_rounds", 0)),
            approvals=list(state.get("approvals", [])),
            eval_report=state.get("eval_report"),
            workspace_path=state.get("workspace_path", ""),
        )

    def _compile_graph(self):
        g = StateGraph(BuilderState)
        g.add_node("requirements", self._n_requirements)
        g.add_node("gate_requirements", self._n_gate("requirements"))
        g.add_node("architect", self._n_architect)
        g.add_node("gate_architecture", self._n_gate("architecture"))
        g.add_node("build_crew", self._n_build_crew)
        g.add_node("integrate", self._n_integrate)
        g.add_node("verify", self._n_verify)
        g.add_node("review", self._n_review)
        g.add_node("release", self._n_release)
        g.add_node("gate_release", self._n_gate("release"))

        g.set_entry_point("requirements")
        g.add_edge("requirements", "gate_requirements")
        g.add_conditional_edges(
            "gate_requirements",
            lambda s: "architect" if self._is_approved(s, "requirements") else END,
            {"architect": "architect", END: END},
        )
        g.add_edge("architect", "gate_architecture")
        g.add_conditional_edges(
            "gate_architecture",
            lambda s: "build_crew" if self._is_approved(s, "architecture") else END,
            {"build_crew": "build_crew", END: END},
        )
        g.add_edge("build_crew", "integrate")
        g.add_edge("integrate", "verify")
        g.add_conditional_edges(
            "verify",
            self._after_verify,
            {"build_crew": "build_crew", "review": "review", END: END},
        )
        g.add_edge("review", "release")
        g.add_edge("release", "gate_release")
        g.add_edge("gate_release", END)
        return g.compile(checkpointer=self.checkpointer)

    @staticmethod
    def _is_approved(state: BuilderState, checkpoint: str) -> bool:
        return any(
            a.get("checkpoint") == checkpoint and a.get("decision") == "approve"
            for a in state.get("approvals", [])
        )

    def _after_verify(self, state: BuilderState) -> str:
        ver = state["verification"]
        if ver.passed and ver.auth_gate_passed:
            return "review"
        if int(state.get("repair_rounds", 0)) < self.config.orchestrator.max_repair_rounds:
            return "build_crew"
        return END

    def _n_requirements(self, state: BuilderState) -> dict[str, Any]:
        if state.get("requirements") is not None:
            return {}
        run_id = state["run_id"]
        self.kill_switch.check(run_id)
        req = analyze_requirements(
            state["requirement"],
            adapter=self.adapter,
            budget=self._budget_for(run_id),
        )
        self.audit.append(
            run_id=run_id,
            event_type="stage_requirements",
            actor="requirements-agent",
            actor_type="agent",
            client_id="requirements-agent",
            scopes=["aba:requirements"],
            detail=f"app_slug={req.app_slug} stories={len(req.user_stories)}",
        )
        ws = self.workspaces_dir / run_id
        ws.mkdir(parents=True, exist_ok=True)
        out = {"requirements": req, "stage": "requirements", "status": "waiting_approval", "workspace_path": str(ws)}
        self._persist({**state, **out})
        return out

    def _n_gate(self, checkpoint: CheckpointName):
        def _gate(state: BuilderState) -> dict[str, Any]:
            if self._is_approved(state, checkpoint):
                out = {"pending_checkpoint": None, "status": "released" if checkpoint == "release" else "running"}
            else:
                out = {"pending_checkpoint": checkpoint, "status": f"awaiting_{checkpoint}_approval"}
            self._persist({**state, **out})
            return out

        return _gate

    def _n_architect(self, state: BuilderState) -> dict[str, Any]:
        if state.get("architecture") is not None:
            return {}
        run_id = state["run_id"]
        self.kill_switch.check(run_id)
        arch = design_architecture(
            state["requirements"],
            adapter=self.adapter,
            budget=self._budget_for(run_id),
        )
        self.audit.append(
            run_id=run_id,
            event_type="stage_architect",
            actor="architect-agent",
            actor_type="agent",
            client_id="architect-agent",
            scopes=["aba:architect"],
            detail=f"services={len(arch.services)} endpoints={len(arch.auth_matrix)}",
        )
        out = {"architecture": arch, "stage": "architecture", "status": "waiting_approval"}
        self._persist({**state, **out})
        return out

    def _n_build_crew(self, state: BuilderState) -> dict[str, Any]:
        run_id = state["run_id"]
        self.kill_switch.check(run_id)
        ws = Path(state["workspace_path"])
        failed_roles = state.get("failed_roles") or None
        rounds = int(state.get("repair_rounds", 0))
        if failed_roles:
            rounds += 1
        crew = BuildCrew(
            config=self.config,
            workspace_root=ws,
            adapter=self.adapter,
            budget=self._budget_for(run_id),
            kill_switch=self.kill_switch,
            audit=self.audit,
            policy_engine=self.policy_engine,
        )
        crew.run(
            run_id=run_id,
            arch=state["architecture"],
            target_roles=failed_roles,
            repair_feedback=state.get("repair_feedback", ""),
        )
        out = {"stage": "build", "status": "running", "repair_rounds": rounds, "failed_roles": []}
        self._persist({**state, **out})
        return out

    def _n_integrate(self, state: BuilderState) -> dict[str, Any]:
        self.kill_switch.check(state["run_id"])
        integrate_app(
            run_id=state["run_id"],
            arch=state["architecture"],
            workspace_root=Path(state["workspace_path"]),
            audit=self.audit,
        )
        out = {"stage": "integrate", "status": "running"}
        self._persist({**state, **out})
        return out

    def _n_verify(self, state: BuilderState) -> dict[str, Any]:
        self.kill_switch.check(state["run_id"])
        ver = run_verifier(
            run_id=state["run_id"],
            arch=state["architecture"],
            workspace_root=Path(state["workspace_path"]),
            audit=self.audit,
        )
        status = "running" if ver.passed else "verification_failed"
        feedback = "; ".join(f"{c.name}: {c.detail}" for c in ver.checks if c.status == "failed")
        out = {
            "verification": ver,
            "failed_roles": ver.failed_roles,
            "repair_feedback": feedback,
            "stage": "verify",
            "status": status,
        }
        self._persist({**state, **out})
        return out

    def _n_review(self, state: BuilderState) -> dict[str, Any]:
        self.kill_switch.check(state["run_id"])
        rev = review_generated_app(
            run_id=state["run_id"],
            req=state["requirements"],
            arch=state["architecture"],
            verification=state["verification"],
            workspace_root=Path(state["workspace_path"]),
            audit=self.audit,
        )
        out = {"review": rev, "stage": "review", "status": "running"}
        self._persist({**state, **out})
        return out

    def _n_release(self, state: BuilderState) -> dict[str, Any]:
        self.kill_switch.check(state["run_id"])
        bundle = prepare_release(
            run_id=state["run_id"],
            req=state["requirements"],
            arch=state["architecture"],
            verification=state["verification"],
            review=state["review"],
            budget=self._budget_for(state["run_id"]),
            repair_rounds=int(state.get("repair_rounds", 0)),
            started_at=float(state.get("started_at", time.monotonic())),
            workspace_root=Path(state["workspace_path"]),
            audit=self.audit,
        )
        out = {"eval_report": bundle.eval_report, "stage": "release", "status": "awaiting_release_approval"}
        self._persist({**state, **out})
        return out

    def start_run(self, *, run_id: str, requirement: str, actor_claims: TokenClaims) -> BuilderState:
        self.audit.append(
            run_id=run_id,
            event_type="run_started",
            actor=actor_claims.sub,
            actor_type="human",
            scopes=actor_claims.scopes,
            detail=requirement[:240],
        )
        cfg = {"configurable": {"thread_id": run_id}}
        res: BuilderState = self.graph.invoke(
            {
                "run_id": run_id,
                "requirement": requirement,
                "started_at": time.monotonic(),
                "approvals": [],
                "repair_rounds": 0,
            },
            config=cfg,
        )
        return res

    def approve_and_resume(
        self,
        *,
        run_id: str,
        checkpoint: CheckpointName,
        decision: str,
        claims: TokenClaims,
        comment: str = "",
    ) -> BuilderState:
        self.policy_engine.require_checkpoint_role(claims, checkpoint)
        cfg = {"configurable": {"thread_id": run_id}}
        snap = self.graph.get_state(cfg)
        state: BuilderState = dict(snap.values)  # type: ignore[assignment]
        record = ApprovalRecord(
            checkpoint=checkpoint,
            decision="approve" if decision == "approve" else "reject",
            user_id=claims.sub,
            groups=claims.groups,
            comment=comment,
        )
        approvals = list(state.get("approvals", [])) + [record.model_dump(mode="json")]
        self.audit.append(
            run_id=run_id,
            event_type=f"checkpoint_{checkpoint}_{record.decision}",
            actor=claims.sub,
            actor_type="human",
            detail=f"groups={claims.groups} comment={comment}",
        )
        if record.decision != "approve":
            state["approvals"] = approvals
            state["status"] = f"rejected_at_{checkpoint}"
            self._persist(state)
            return state

        state["approvals"] = approvals
        # Resume directly at the next node after the approved checkpoint.
        if checkpoint == "requirements":
            res: BuilderState = self.graph.invoke(state, config=cfg)
            return res
        if checkpoint == "architecture":
            res = self.graph.invoke(state, config=cfg)
            return res
        state["status"] = "released"
        state["pending_checkpoint"] = None
        self._persist(state)
        return state

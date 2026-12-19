"""SQLAlchemy store for orchestrator runs, checkpoints, approvals, and eval reports."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Column, DateTime, Integer, String, Text, create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

Base = declarative_base()


class RunRow(Base):  # type: ignore[valid-type, misc]
    __tablename__ = "aba_runs"
    run_id = Column(String(128), primary_key=True)
    app_slug = Column(String(128), nullable=False, default="")
    requirement = Column(Text, nullable=False)
    stage = Column(String(64), nullable=False)
    status = Column(String(64), nullable=False)
    repair_rounds = Column(Integer, nullable=False, default=0)
    approvals_json = Column(Text, nullable=False, default="[]")
    eval_json = Column(Text, nullable=True)
    workspace_path = Column(String(512), nullable=False, default="")
    created_at = Column(DateTime(timezone=True), nullable=False)
    updated_at = Column(DateTime(timezone=True), nullable=False)


class RunDatabase:
    def __init__(self, database_url: str = "sqlite:///./aba_local.db") -> None:
        connect_args = {"check_same_thread": False} if database_url.startswith("sqlite") else {}
        self.engine = create_engine(database_url, connect_args=connect_args, pool_pre_ping=True)
        Base.metadata.create_all(self.engine)
        self.session_factory = sessionmaker(bind=self.engine)

    def save_run(
        self,
        *,
        run_id: str,
        app_slug: str,
        requirement: str,
        stage: str,
        status: str,
        repair_rounds: int,
        approvals: list[dict[str, Any]],
        eval_report: dict[str, Any] | None,
        workspace_path: str,
    ) -> None:
        now = datetime.now(UTC)
        with self.session_factory() as session:
            existing = session.query(RunRow).filter(RunRow.run_id == run_id).first()
            created = existing.created_at if existing else now
            session.merge(
                RunRow(
                    run_id=run_id,
                    app_slug=app_slug,
                    requirement=requirement,
                    stage=stage,
                    status=status,
                    repair_rounds=repair_rounds,
                    approvals_json=json.dumps(approvals),
                    eval_json=json.dumps(eval_report) if eval_report else None,
                    workspace_path=workspace_path,
                    created_at=created,
                    updated_at=now,
                )
            )
            session.commit()

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self.session_factory() as session:
            r = session.query(RunRow).filter(RunRow.run_id == run_id).first()
            if not r:
                return None
            return {
                "run_id": str(r.run_id),
                "app_slug": str(r.app_slug),
                "requirement": str(r.requirement),
                "stage": str(r.stage),
                "status": str(r.status),
                "repair_rounds": int(r.repair_rounds),
                "approvals": json.loads(str(r.approvals_json)),
                "eval_report": json.loads(str(r.eval_json)) if r.eval_json else None,
                "workspace_path": str(r.workspace_path),
            }

    def list_runs(self) -> list[dict[str, Any]]:
        with self.session_factory() as session:
            rows = session.query(RunRow).order_by(RunRow.updated_at.desc()).all()
            return [
                {
                    "run_id": str(r.run_id),
                    "app_slug": str(r.app_slug),
                    "stage": str(r.stage),
                    "status": str(r.status),
                    "repair_rounds": int(r.repair_rounds),
                    "eval_report": json.loads(r.eval_json) if r.eval_json else None,
                }
                for r in rows
            ]

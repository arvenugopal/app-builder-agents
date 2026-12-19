"""Append-only SHA-256 hash-chained audit trail with PII redaction."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from aba.models import AuditEntry

GENESIS_HASH = "0" * 64
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
NRIC_RE = re.compile(r"\b[STFGM]\d{7}[A-Z]\b")


def _redact(text: str) -> str:
    return NRIC_RE.sub("[REDACTED_NRIC]", EMAIL_RE.sub("[REDACTED_EMAIL]", text))


def _compute_hash(prev_hash: str, payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(f"{prev_hash}|{canonical}".encode()).hexdigest()


class AuditLogger:
    """Append-only JSONL SHA-256 hash-chained audit log per run or shared path."""

    def __init__(self, log_path: Path) -> None:
        self.log_path = log_path
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._entries: list[AuditEntry] = self._load()

    def _load(self) -> list[AuditEntry]:
        if not self.log_path.exists():
            return []
        entries: list[AuditEntry] = []
        for line in self.log_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                entries.append(AuditEntry.model_validate_json(line))
        return entries

    def append(
        self,
        *,
        run_id: str,
        event_type: str,
        actor: str,
        actor_type: Literal["human", "agent", "system"],
        detail: str,
        client_id: str | None = None,
        scopes: list[str] | None = None,
        file_path: str | None = None,
        content_sha256: str | None = None,
    ) -> AuditEntry:
        seq = len(self._entries) + 1
        prev_hash = self._entries[-1].entry_hash if self._entries else GENESIS_HASH
        ts = datetime.now(UTC).isoformat()
        clean_detail = _redact(detail)
        payload = {
            "seq": seq,
            "run_id": run_id,
            "event_type": event_type,
            "actor": actor,
            "actor_type": actor_type,
            "client_id": client_id,
            "scopes": scopes or [],
            "file_path": file_path,
            "content_sha256": content_sha256,
            "detail": clean_detail,
            "timestamp": ts,
        }
        entry_hash = _compute_hash(prev_hash, payload)
        entry = AuditEntry(
            seq=seq,
            run_id=run_id,
            event_type=event_type,
            actor=actor,
            actor_type=actor_type,
            client_id=client_id,
            scopes=scopes or [],
            file_path=file_path,
            content_sha256=content_sha256,
            detail=clean_detail,
            timestamp=ts,
            prev_hash=prev_hash,
            entry_hash=entry_hash,
        )
        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(entry.model_dump_json() + "\n")
        self._entries.append(entry)
        return entry

    def entries(self, run_id: str | None = None) -> list[AuditEntry]:
        if run_id is None:
            return list(self._entries)
        return [e for e in self._entries if e.run_id == run_id]

    def verify_chain(self) -> dict[str, Any]:
        loaded = self._load()
        expected_prev = GENESIS_HASH
        for e in loaded:
            if e.prev_hash != expected_prev:
                return {"valid": False, "checked": len(loaded), "broken_seq": e.seq}
            payload = {
                "seq": e.seq,
                "run_id": e.run_id,
                "event_type": e.event_type,
                "actor": e.actor,
                "actor_type": e.actor_type,
                "client_id": e.client_id,
                "scopes": e.scopes,
                "file_path": e.file_path,
                "content_sha256": e.content_sha256,
                "detail": e.detail,
                "timestamp": e.timestamp,
            }
            if _compute_hash(e.prev_hash, payload) != e.entry_hash:
                return {"valid": False, "checked": len(loaded), "broken_seq": e.seq}
            expected_prev = e.entry_hash
        return {"valid": True, "checked": len(loaded), "broken_seq": None}

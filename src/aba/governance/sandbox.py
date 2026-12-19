"""Sandboxed workspace guard enforcing per-agent file scopes, path-traversal prevention, command allow-list, and registry-only network policy."""

from __future__ import annotations

import hashlib
import subprocess
from fnmatch import fnmatch
from pathlib import Path
from urllib.parse import urlparse


class SandboxViolationError(PermissionError):
    """Raised when an agent attempts a write, command, or network action outside policy."""


class ScopedWorkspaceGuard:
    def __init__(
        self,
        *,
        workspace_root: Path,
        role: str,
        allowed_globs: list[str],
        allowed_commands: list[str],
        allowed_network_hosts: list[str],
    ) -> None:
        self.workspace_root = workspace_root.resolve()
        self.workspace_root.mkdir(parents=True, exist_ok=True)
        self.role = role
        self.allowed_globs = allowed_globs
        self.allowed_commands = set(allowed_commands)
        self.allowed_network_hosts = set(allowed_network_hosts)

    def _resolve_safe(self, rel_path: str) -> tuple[Path, str]:
        if rel_path.startswith("/") or ".." in Path(rel_path).parts:
            raise SandboxViolationError(f"Path traversal blocked for role '{self.role}': {rel_path}")
        target = (self.workspace_root / rel_path).resolve()
        if not target.is_relative_to(self.workspace_root):
            raise SandboxViolationError(f"Escape outside workspace blocked: {rel_path}")
        norm_rel = target.relative_to(self.workspace_root).as_posix()
        return target, norm_rel

    def _check_write_scope(self, norm_rel: str) -> None:
        if not any(fnmatch(norm_rel, pat) for pat in self.allowed_globs):
            raise SandboxViolationError(
                f"Role '{self.role}' cannot write '{norm_rel}' (allowed: {self.allowed_globs})."
            )

    def write_file(self, rel_path: str, content: str) -> str:
        target, norm_rel = self._resolve_safe(rel_path)
        self._check_write_scope(norm_rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        data = content.encode("utf-8")
        target.write_bytes(data)
        return hashlib.sha256(data).hexdigest()

    def read_file(self, rel_path: str) -> str:
        target, _ = self._resolve_safe(rel_path)
        return target.read_text(encoding="utf-8")

    def list_files(self, subdir: str = "") -> list[str]:
        base = self._resolve_safe(subdir)[0] if subdir else self.workspace_root
        if not base.exists():
            return []
        return sorted(p.relative_to(self.workspace_root).as_posix() for p in base.rglob("*") if p.is_file())

    def check_network_url(self, url: str) -> None:
        host = urlparse(url).hostname
        if host not in self.allowed_network_hosts:
            raise SandboxViolationError(
                f"Network host '{host}' blocked (allowed registries: {sorted(self.allowed_network_hosts)})."
            )

    def run_command(self, args: list[str], *, cwd_subdir: str = "", timeout: int = 30) -> subprocess.CompletedProcess[str]:
        if not args:
            raise SandboxViolationError("Empty command rejected.")
        binary = Path(args[0]).name
        if binary not in self.allowed_commands:
            raise SandboxViolationError(
                f"Command '{binary}' not in allow-list {sorted(self.allowed_commands)}."
            )
        cwd = self._resolve_safe(cwd_subdir)[0] if cwd_subdir else self.workspace_root
        # shell=False strictly prevents command injection.
        return subprocess.run(  # noqa: S603
            args,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )

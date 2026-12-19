"""Token/cost budget enforcement and run/global kill switch."""

from __future__ import annotations

from pathlib import Path


class BudgetExceededError(RuntimeError):
    """Raised when a run exceeds its configured token or USD budget."""


class KillSwitchActivatedError(RuntimeError):
    """Raised when the global or per-run kill switch halts execution."""


class TokenBudget:
    def __init__(self, max_tokens: int = 120_000, max_cost_usd: float = 2.50) -> None:
        self.max_tokens = max_tokens
        self.max_cost_usd = max_cost_usd
        self.tokens_used = 0
        self.cost_usd = 0.0

    def record(self, *, input_tokens: int, output_tokens: int, cost_usd: float) -> None:
        self.tokens_used += input_tokens + output_tokens
        self.cost_usd = round(self.cost_usd + cost_usd, 6)
        if self.tokens_used > self.max_tokens:
            raise BudgetExceededError(
                f"Token cap exceeded ({self.tokens_used} > {self.max_tokens})."
            )
        if self.cost_usd > self.max_cost_usd:
            raise BudgetExceededError(
                f"Cost cap exceeded (${self.cost_usd:.4f} > ${self.max_cost_usd:.2f})."
            )


class KillSwitch:
    def __init__(self, flag_file: Path | None = None, env_tripped: bool = False) -> None:
        self.flag_file = flag_file
        self.env_tripped = env_tripped
        self._tripped_runs: set[str] = set()

    def trip_global(self) -> None:
        self.env_tripped = True
        if self.flag_file is not None:
            self.flag_file.parent.mkdir(parents=True, exist_ok=True)
            self.flag_file.write_text("STOP\n", encoding="utf-8")

    def reset_global(self) -> None:
        self.env_tripped = False
        if self.flag_file is not None and self.flag_file.exists():
            self.flag_file.unlink()

    def trip_run(self, run_id: str) -> None:
        self._tripped_runs.add(run_id)

    def check(self, run_id: str) -> None:
        if self.env_tripped or (self.flag_file is not None and self.flag_file.exists()):
            raise KillSwitchActivatedError("Global kill switch is active.")
        if run_id in self._tripped_runs:
            raise KillSwitchActivatedError(f"Kill switch activated for run '{run_id}'.")

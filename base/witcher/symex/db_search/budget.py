"""Cooperative wall-clock budget shared by the DB exploration phases (S61)."""

import time
from typing import Optional

_DEADLINE = {"value": None}


class DBBudgetExceeded(RuntimeError):
    """Raised when a DB exploration phase starts past the configured budget."""

    def __init__(self, stage: str, budget_seconds: float):
        self.stage = str(stage or "")
        self.budget_seconds = float(budget_seconds)
        RuntimeError.__init__(
            self,
            "db_search_budget_exceeded stage=%s budget=%.1fs" % (self.stage, self.budget_seconds),
        )


def set_budget(seconds: float) -> None:
    """Start a budget window; ``seconds <= 0`` disables the budget."""
    try:
        sec = float(seconds)
    except Exception:
        sec = 0.0
    if sec > 0:
        _DEADLINE["value"] = (time.monotonic() + sec, sec)
    else:
        _DEADLINE["value"] = None


def clear_budget() -> None:
    _DEADLINE["value"] = None


def remaining_seconds() -> Optional[float]:
    v = _DEADLINE.get("value")
    if not v:
        return None
    deadline, _ = v
    return deadline - time.monotonic()


def ensure_budget(stage: str) -> None:
    left = remaining_seconds()
    if left is not None and left <= 0:
        raise DBBudgetExceeded(stage, _DEADLINE["value"][1])

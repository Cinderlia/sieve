"""Cooperative wall-clock budget shared by the DB exploration phases (S61)."""

import threading
import time
from typing import Optional

_LOCAL = threading.local()


class DBBudgetExceeded(RuntimeError):
    """Raised when a DB exploration phase starts past the configured budget."""

    def __init__(self, stage: str, budget_seconds: float):
        self.stage = str(stage or "")
        self.budget_seconds = float(budget_seconds)
        RuntimeError.__init__(
            self,
            "db_search_budget_exceeded stage=%s budget=%.1fs" % (self.stage, self.budget_seconds),
        )


def set_budget(seconds: float, slack_seconds: float = 0.0) -> None:
    """Start a budget window for the current thread; ``seconds <= 0`` disables it."""
    try:
        sec = float(seconds)
        slack = float(slack_seconds or 0.0)
    except Exception:
        sec = 0.0
        slack = 0.0
    if sec > 0:
        total = sec + max(0.0, slack)
        _LOCAL.deadline = (time.monotonic() + total, sec)
    else:
        _LOCAL.deadline = None


def clear_budget() -> None:
    _LOCAL.deadline = None


def remaining_seconds() -> Optional[float]:
    v = getattr(_LOCAL, "deadline", None)
    if not v:
        return None
    deadline, _ = v
    return deadline - time.monotonic()


def ensure_budget(stage: str) -> None:
    left = remaining_seconds()
    if left is not None and left <= 0:
        _deadline = getattr(_LOCAL, "deadline", None) or (0.0, 0.0)
        raise DBBudgetExceeded(stage, _deadline[1])

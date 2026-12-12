"""Runtime configuration helpers for the database exploration pipeline."""

import os
try:
    from dataclasses import dataclass
except Exception:
    from compat_dataclasses import dataclass
from typing import Optional

from common.app_config import AppConfig, load_symex_app_config
from db_query.query_executor import DBQueryConfig, load_db_query_config_from_raw


@dataclass(frozen=True)
class DBSearchRuntimeConfig:
    """Resolved runtime configuration for the standalone database search flow."""

    app_config: AppConfig
    db_config: DBQueryConfig
    goal_round_limit: int = 1
    schema_round_limit: int = 3
    candidate_round_limit: int = 4
    finalize_round_limit: int = 3
    candidate_schema_fallback_limit: int = 1
    db_search_timeout_sec: float = 300.0
    # History filter thresholds (DS2).  Payloads with at most
    # ``filter_direct_max_pairs`` pairs are sent to finalize as-is; larger ones
    # are truncated locally until the serialized payload reaches
    # ``filter_llm_min_chars``, and only then is the filter LLM called.
    filter_direct_max_pairs: int = 6
    filter_llm_min_chars: int = 12000
    # Extra budget granted to a degraded finalize phase when an earlier phase
    # hits the DB search budget (DS6).
    budget_finalize_grace_sec: float = 60.0

    @property
    def max_seconds(self) -> float:
        """Backward-compatible alias for the DB search budget."""
        return float(self.db_search_timeout_sec)


def _read_int(sec, key, default):
    try:
        return max(1, int(sec.get(key, default)))
    except Exception:
        return int(default)


def _read_float(sec, key, default):
    try:
        return max(0.0, float(sec.get(key, default)))
    except Exception:
        return float(default)


def load_db_search_runtime_config(config_path: Optional[str] = None) -> DBSearchRuntimeConfig:
    """Load app/db settings from the existing symex configuration files."""
    app_cfg = load_symex_app_config(config_path=config_path)
    db_cfg = load_db_query_config_from_raw(app_cfg.raw if hasattr(app_cfg, "raw") else {})
    raw = app_cfg.raw if hasattr(app_cfg, "raw") else {}
    sec = raw.get("db_search") if isinstance(raw, dict) else None
    if not isinstance(sec, dict):
        sec = {}
    return DBSearchRuntimeConfig(
        app_config=app_cfg,
        db_config=db_cfg,
        goal_round_limit=_read_int(sec, "goal_round_limit", 1),
        schema_round_limit=_read_int(sec, "schema_round_limit", 3),
        candidate_round_limit=_read_int(sec, "candidate_round_limit", 4),
        finalize_round_limit=_read_int(sec, "finalize_round_limit", 3),
        candidate_schema_fallback_limit=_read_int(sec, "candidate_schema_fallback_limit", 1),
        db_search_timeout_sec=_read_float(sec, "timeout_sec", _read_float(sec, "max_seconds", 300.0)),
        filter_direct_max_pairs=_read_int(sec, "filter_direct_max_pairs", 6),
        filter_llm_min_chars=_read_int(sec, "filter_llm_min_chars", 12000),
        budget_finalize_grace_sec=_read_float(sec, "budget_finalize_grace_sec", 60.0),
    )


def build_db_search_run_dir(runtime_cfg: DBSearchRuntimeConfig, run_dir: str = "") -> str:
    """Return the artifact directory for the standalone database search run."""
    if run_dir:
        return os.path.abspath(run_dir)
    return os.path.join(runtime_cfg.app_config.test_dir, "db_search")

"""Database execution and audit helpers for the standalone search pipeline."""

from typing import Tuple

from .config import DBSearchRuntimeConfig
from .debug_log import append_jsonl_event, append_runtime_debug_log
from .models import DBQueryExecution, DBQueryPlan, PhaseName
from .sql_guard import is_dangerous_sql, is_readonly_query, is_write_query
from db_query.query_executor import execute_database_query


FATAL_DB_RUNTIME_ERRORS = {
    "invalid_db_result",
}


def _is_blocked_irreversible_sql(sql: str) -> bool:
    return is_dangerous_sql(sql)


def audit_query_plan(plan: DBQueryPlan, *, phase: str) -> Tuple[bool, str]:
    """Validate whether a planned query is allowed in the current phase."""
    sql = (plan.sql or "").strip()
    if not sql:
        return False, "empty_sql"
    if is_dangerous_sql(sql):
        return False, "irreversible_sql_is_blocked"
    if phase != PhaseName.FINALIZE:
        if plan.allow_write:
            return False, "allow_write_flag_is_only_valid_in_finalize"
        if not is_readonly_query(sql):
            return False, "non_readonly_query_is_only_allowed_in_finalize"
    elif is_write_query(sql) and not bool(plan.allow_write):
        # A mutating statement in the finalize phase must be explicitly marked
        # writable; this keeps the audit trail honest about what runs.
        return False, "write_query_requires_allow_write"
    return True, "allowed"


def execute_query_plan(plan: DBQueryPlan, runtime_cfg: DBSearchRuntimeConfig, *, phase: str, artifact_run_dir: str = "") -> DBQueryExecution:
    """Execute a planned SQL statement after audit checks.
    """
    allowed, message = audit_query_plan(plan, phase=phase)
    append_runtime_debug_log(
        run_dir=artifact_run_dir,
        message="%s round %02d sql execute start: %s" % (
            str(phase or "unknown"),
            int((plan.metadata or {}).get("round_index") or 0),
            str(plan.purpose or plan.sql or "")[:120],
        ),
    )
    append_jsonl_event(
        run_dir=artifact_run_dir,
        stream="db_events",
        payload={
            "kind": "db_query_plan",
            "phase": str(phase or ""),
            "round_index": int((plan.metadata or {}).get("round_index") or 0),
            "sql": str(plan.sql or ""),
            "purpose": str(plan.purpose or ""),
            "allow_write": bool(plan.allow_write),
            "allowed": bool(allowed),
            "audit_message": str(message or ""),
        },
    )
    if not allowed:
        append_runtime_debug_log(
            run_dir=artifact_run_dir,
            message="%s round %02d sql execute blocked: %s" % (
                str(phase or "unknown"),
                int((plan.metadata or {}).get("round_index") or 0),
                str(message or ""),
            ),
        )
        return DBQueryExecution(
            plan=plan,
            raw_result={"ok": False, "error": message, "query": plan.sql},
            allowed=False,
            audit_message=message,
        )
    result = execute_database_query(
        plan.sql,
        runtime_cfg.db_config,
        allow_write=bool(plan.allow_write and phase == PhaseName.FINALIZE),
        params=list(plan.params or []) or None,
    )
    append_jsonl_event(
        run_dir=artifact_run_dir,
        stream="db_events",
        payload={
            "kind": "db_direct_result",
            "phase": str(phase or ""),
            "round_index": int((plan.metadata or {}).get("round_index") or 0),
            "sql": str(plan.sql or ""),
            "statement_type": str((result or {}).get("statement_type") or ("write" if bool(plan.allow_write) else "read")),
            "affected_rows": int((result or {}).get("affected_rows") or 0) if isinstance(result, dict) else 0,
            "result": result if isinstance(result, dict) else {},
        },
    )
    append_jsonl_event(
        run_dir=artifact_run_dir,
        stream="db_debug",
        payload={
            "kind": "db_execution_debug",
            "phase": str(phase or ""),
            "round_index": int((plan.metadata or {}).get("round_index") or 0),
            "sql": str(plan.sql or ""),
            "purpose": str(plan.purpose or ""),
            "allow_write": bool(plan.allow_write),
            "audit_message": str(message or ""),
            "statement_type": str((result or {}).get("statement_type") or ("write" if bool(plan.allow_write) else "read")),
            "affected_rows": int((result or {}).get("affected_rows") or 0) if isinstance(result, dict) else 0,
            "raw_result": result if isinstance(result, dict) else {},
        },
    )
    append_runtime_debug_log(
        run_dir=artifact_run_dir,
        message="%s round %02d sql execute done: ok=%s affected_rows=%s" % (
            str(phase or "unknown"),
            int((plan.metadata or {}).get("round_index") or 0),
            str(bool((result or {}).get("ok")) if isinstance(result, dict) else False),
            str((result or {}).get("affected_rows") if isinstance(result, dict) else ""),
        ),
    )
    return DBQueryExecution(
        plan=plan,
        raw_result=result if isinstance(result, dict) else {"ok": False, "error": "invalid_db_result"},
        allowed=True,
        audit_message=message,
    )


def find_fatal_db_execution(executions) -> dict:
    for execution in executions or []:
        if not isinstance(execution, DBQueryExecution):
            continue
        raw_result = execution.raw_result if isinstance(execution.raw_result, dict) else {}
        error_code = str(raw_result.get("error") or "").strip()
        if error_code in FATAL_DB_RUNTIME_ERRORS:
            return {
                "error": error_code,
                "sql": str(getattr(execution.plan, "sql", "") or ""),
                "phase": str(getattr(execution.plan, "phase", "") or ""),
                "raw_result": raw_result,
                "audit_message": str(execution.audit_message or ""),
            }
    return {}

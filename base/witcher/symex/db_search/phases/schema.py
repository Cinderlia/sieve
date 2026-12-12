"""Schema discovery phase for the standalone database exploration flow."""

from ..config import DBSearchRuntimeConfig
from ..executor import execute_query_plan, find_fatal_db_execution
from ..debug_log import append_jsonl_event, append_runtime_debug_log
from ..filtering import append_filtered_payload, truncate_execution_pairs
from ..llm_gateway import build_phase_prompt, parse_phase_outcome, run_text_llm_call
from ..models import DBSearchState, FilteredQueryPayload, PhaseName, PhaseOutcome, RoundTrace
from ..sql_guard import normalize_sql_key


def run_schema_discovery_phase(runtime_cfg: DBSearchRuntimeConfig, state: DBSearchState) -> DBSearchState:
    """Run up to schema_round_limit schema-discovery rounds without fallback."""
    idle_rounds = 0
    while state.schema_rounds < int(runtime_cfg.schema_round_limit) and not state.schema_identified:
        round_index = int(state.schema_rounds) + 1
        append_runtime_debug_log(
            run_dir=state.run_dir,
            message="schema round %02d start" % int(round_index),
        )
        # DS4: the goal round may already have produced first-round plans.
        if state.pending_schema_plans and int(round_index) == 1:
            prompt_text = ""
            response_text = ""
            outcome = PhaseOutcome(
                phase=PhaseName.SCHEMA_DISCOVERY,
                query_plans=list(state.pending_schema_plans),
                findings=list(state.pending_schema_findings or []),
                rationale="reused_goal_round_queries",
            )
            state.pending_schema_plans = []
            append_jsonl_event(
                run_dir=state.run_dir,
                stream="events",
                payload={
                    "kind": "schema_round1_reused_goal_plans",
                    "phase": PhaseName.SCHEMA_DISCOVERY,
                    "round_index": int(round_index),
                    "plan_count": len(outcome.query_plans),
                },
            )
        else:
            prompt_text = build_phase_prompt(PhaseName.SCHEMA_DISCOVERY, state)
            append_runtime_debug_log(
                run_dir=state.run_dir,
                message="schema round %02d prompt built" % int(round_index),
            )
            response_text = run_text_llm_call(
                prompt_text,
                run_dir=state.run_dir,
                phase=PhaseName.SCHEMA_DISCOVERY,
                round_index=round_index,
                role="phase_planner",
            )
            outcome = parse_phase_outcome(response_text, phase=PhaseName.SCHEMA_DISCOVERY)
        append_runtime_debug_log(
            run_dir=state.run_dir,
            message="schema round %02d outcome parsed: queries=%d completed=%s" % (
                int(round_index),
                len(outcome.query_plans or []),
                str(bool(outcome.completed)),
            ),
        )

        # DS1/DS5: never execute the same normalized SQL twice in one run.
        executed_keys = set(str(key) for key in (state.executed_sql_keys or []) if str(key))
        plans_to_run = []
        duplicate_keys = []
        for plan in outcome.query_plans or []:
            key = normalize_sql_key(getattr(plan, "sql", ""))
            if key and key in executed_keys:
                duplicate_keys.append(key)
                continue
            plans_to_run.append(plan)
        if duplicate_keys:
            append_jsonl_event(
                run_dir=state.run_dir,
                stream="events",
                payload={
                    "kind": "schema_cached_plan_skipped",
                    "phase": PhaseName.SCHEMA_DISCOVERY,
                    "round_index": int(round_index),
                    "skipped_count": len(duplicate_keys),
                    "sql_keys": duplicate_keys[:10],
                },
            )

        executions = []
        filtered_payloads = []
        for plan in plans_to_run:
            if isinstance(getattr(plan, "metadata", None), dict):
                plan.metadata["round_index"] = int(round_index)
            execution = execute_query_plan(plan, runtime_cfg, phase=PhaseName.SCHEMA_DISCOVERY, artifact_run_dir=state.run_dir)
            executions.append(execution)
            key = normalize_sql_key(getattr(plan, "sql", ""))
            if key and bool(getattr(execution, "allowed", False)) and key not in state.executed_sql_keys:
                state.executed_sql_keys.append(key)
        fatal = find_fatal_db_execution(executions)
        if fatal:
            state.schema_rounds = round_index
            state.fatal_error = str(fatal.get("error") or "")
            state.fatal_error_detail = dict(fatal)
            state.final_output = {"error": state.fatal_error, "fatal_error_detail": dict(fatal)}
            append_jsonl_event(
                run_dir=state.run_dir,
                stream="errors",
                payload={
                    "kind": "fatal_db_runtime_error",
                    "phase": PhaseName.SCHEMA_DISCOVERY,
                    "round_index": int(round_index),
                    "detail": dict(fatal),
                },
            )
            state.round_traces.append(
                RoundTrace(
                    phase=PhaseName.SCHEMA_DISCOVERY,
                    round_index=round_index,
                    prompt_text=prompt_text,
                    llm_response_text=response_text,
                    executions=executions,
                    filtered_payloads=[],
                )
            )
            break
        if executions:
            state.schema_raw_pairs.extend(truncate_execution_pairs(executions, limit=50, row_limit=10))
            append_jsonl_event(
                run_dir=state.run_dir,
                stream="events",
                payload={
                    "kind": "schema_round_results_accumulated",
                    "phase": PhaseName.SCHEMA_DISCOVERY,
                    "round_index": int(round_index),
                    "accumulated_pair_count": len(state.schema_raw_pairs or []),
                },
            )

        state.schema_rounds = round_index
        state.round_traces.append(
            RoundTrace(
                phase=PhaseName.SCHEMA_DISCOVERY,
                round_index=round_index,
                prompt_text=prompt_text,
                llm_response_text=response_text,
                executions=executions,
                filtered_payloads=filtered_payloads,
            )
        )
        append_runtime_debug_log(
            run_dir=state.run_dir,
            message="schema round %02d execution batch done: executions=%d" % (int(round_index), len(executions or [])),
        )
        for item in outcome.findings or []:
            if item and item not in state.schema_findings:
                state.schema_findings.append(item)
        if outcome.completed:
            state.schema_identified = True
            break
        if not executions:
            # DS1: a round with no newly executed SQL cannot advance the state.
            # Keep one retry for a chatty/unparseable response, then stop.
            idle_rounds += 1
            append_jsonl_event(
                run_dir=state.run_dir,
                stream="events",
                payload={
                    "kind": "schema_no_progress",
                    "phase": PhaseName.SCHEMA_DISCOVERY,
                    "round_index": int(round_index),
                    "empty_plans": bool(not outcome.query_plans),
                    "duplicate_count": len(duplicate_keys),
                    "idle_rounds": int(idle_rounds),
                    "rationale": str(outcome.rationale or "")[:500],
                },
            )
            if duplicate_keys and not plans_to_run:
                # All proposed SQL was already executed: another round cannot
                # add information, stop immediately.
                break
            if idle_rounds >= 2:
                break
            continue
        idle_rounds = 0

    if not state.schema_identified and int(state.schema_rounds) >= int(runtime_cfg.schema_round_limit):
        append_jsonl_event(
            run_dir=state.run_dir,
            stream="events",
            payload={
                "kind": "schema_rounds_exhausted",
                "rounds": int(state.schema_rounds or 0),
                "round_limit": int(runtime_cfg.schema_round_limit),
            },
        )

    if state.schema_raw_pairs:
        payload = FilteredQueryPayload(
            phase=PhaseName.SCHEMA_DISCOVERY,
            overall_goal=state.goal.summary,
            goal=state.goal.schema_goal or state.goal.summary,
            query_result_pairs=list(state.schema_raw_pairs[:10]),
        )
        append_filtered_payload(state, payload)

    append_jsonl_event(
        run_dir=state.run_dir,
        stream="events",
        payload={
            "kind": "phase_transition",
            "from_phase": PhaseName.SCHEMA_DISCOVERY,
            "to_phase": PhaseName.CANDIDATE_LOOKUP,
            "schema_rounds": int(state.schema_rounds or 0),
            "schema_identified": bool(state.schema_identified),
        },
    )
    state.current_phase = PhaseName.CANDIDATE_LOOKUP
    return state

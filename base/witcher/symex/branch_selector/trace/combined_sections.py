import os
import re
import sys
import json
import time
from typing import Callable, Dict, Iterable, List, Optional, Set, Tuple

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from common.logger import Logger
from branch_selector.trace.trace_extract import _path_is_filtered, build_loc_for_seq, build_seq_to_index
from branch_selector.trace.if_scope_expand import _expand_one_seq, _precompute_expand_indices
from branch_selector.sql.sql_query_detector import find_sql_query_calls_in_record
from branch_selector.sql.sql_scope_expand import _expand_one_sql_seq
from branch_selector.xss.xss_output_detector import find_xss_output_calls_in_record
from branch_selector.xss.xss_scope_expand import _expand_one_xss_seq
from branch_selector.cmd.cmd_query_detector import find_cmd_calls_in_record
from branch_selector.cmd.cmd_scope_expand import _expand_one_cmd_seq
from llm_utils.prompts.prompt_utils import map_result_set_to_source_lines
from if_branch_coverage import check_if_branch_coverage, reload_if_branch_coverage
from if_branch_coverage.switch_coverage import check_switch_branch_coverage, reload_switch_branch_coverage
from if_branch_coverage.if_scope import get_if_file_path
from utils.extractors.if_extract import collect_if_ids_for_record, collect_switch_ids_for_record
from utils.cpg_utils.graph_mapping import norm_nodes_path, safe_int, resolve_top_id
from branch_selector.trace.if_pattern_match import SourceLineCache, is_if_line, is_switch_line
from branch_selector.trace import branch_stats
from branch_selector.sql.sql_pattern_match import is_sql_line
from branch_selector.xss.xss_pattern_match import is_xss_line
from branch_selector.cmd.cmd_pattern_match import is_cmd_line


def _collect_if_ids_in_record(record: dict, nodes: Dict, parent_of: Dict[int, int], top_id_to_file: Dict) -> List[int]:
    out: Set[int] = set()
    for nid in (record or {}).get("node_ids") or []:
        ni = safe_int(nid)
        if ni is None:
            continue
        tt = ((nodes.get(int(ni)) or {}).get("type") or "").strip()
        if tt == "AST_IF":
            out.add(int(ni))
            continue
        if tt in ("AST_IF_ELEM", "AST_ELSEIF"):
            cur = parent_of.get(int(ni))
            steps = 0
            while cur is not None and steps < 12:
                ct = ((nodes.get(int(cur)) or {}).get("type") or "").strip()
                if ct == "AST_IF":
                    out.add(int(cur))
                    break
                cur = parent_of.get(int(cur))
                steps += 1
    return sorted(out)


def _collect_switch_ids_in_record(record: dict, nodes: Dict, parent_of: Dict[int, int], top_id_to_file: Dict) -> List[int]:
    out: Set[int] = set()
    for nid in (record or {}).get("node_ids") or []:
        ni = safe_int(nid)
        if ni is None:
            continue
        tt = ((nodes.get(int(ni)) or {}).get("type") or "").strip()
        if tt == "AST_SWITCH":
            out.add(int(ni))
    return sorted(out)


def _load_if_branch_cache_ids(cache_path: Optional[str]) -> Set[str]:
    if not cache_path or not os.path.exists(cache_path):
        return set()
    try:
        with open(cache_path, "r", encoding="utf-8", errors="replace") as f:
            obj = json.load(f)
    except Exception:
        return set()
    if not isinstance(obj, dict):
        return set()
    out: Set[str] = set()
    for k in obj.keys():
        try:
            ks = str(k)
        except Exception:
            continue
        out.add(ks)
    return out


def _build_sig(lines: List[dict]) -> Optional[Tuple[str, ...]]:
    sig_items: List[str] = []
    sig_set = set()
    for it in lines or []:
        if not isinstance(it, dict):
            continue
        p = it.get("path")
        ln = it.get("line")
        if not p or ln is None:
            continue
        key = f"{p}:{int(ln)}"
        if key in sig_set:
            continue
        sig_set.add(key)
        sig_items.append(key)
    sig_items.sort()
    return tuple(sig_items) if sig_items else None


def _strip_inline_comment(line: str) -> str:
    if not isinstance(line, str):
        return ""
    s = line
    for sep in ("//", "#"):
        if sep in s:
            s = s.split(sep, 1)[0]
    return s


_IF_SWITCH_HINT_RE = re.compile(r"\bif\s*\(|\belseif\b|\bswitch\s*\(", re.IGNORECASE)
_SQL_HINT_RE = re.compile(r"\b(select|insert|update|delete|replace)\b", re.IGNORECASE)
_XSS_HINT_RE = re.compile(r"\b(echo|print)\b|\bprintf\s*\(", re.IGNORECASE)
_CMD_HINT_RE = re.compile(r"`|\b(system|exec|shell_exec|passthru|popen|proc_open|eval)\s*\(", re.IGNORECASE)


def _fast_any_kind_match(code: str) -> Dict[str, bool]:
    s = _strip_inline_comment(code or "").strip()
    if not s:
        return {"if": False, "sql": False, "xss": False, "cmd": False}
    return {
        "if": bool(_IF_SWITCH_HINT_RE.search(s)),
        "sql": bool(_SQL_HINT_RE.search(s)),
        "xss": bool(_XSS_HINT_RE.search(s)),
        "cmd": bool(_CMD_HINT_RE.search(s)),
    }


_BRANCH_CALL_RE = re.compile(r"(?<![\w>$:])([A-Za-z_][A-Za-z0-9_]*)\s*\(")
_BRANCH_CALL_SKIP = {
    "if", "elseif", "switch", "while", "for", "foreach", "array", "isset", "empty",
    "unset", "function", "fn", "return", "echo", "print", "include", "require",
    "include_once", "require_once", "new", "list", "match", "and", "or", "xor",
    "print_r", "var_dump",
}
_GUARD_HINT_RE = re.compile(r"\b(exit|die|return|throw|header)\b", re.IGNORECASE)


def _branch_call_names(code: str) -> List[str]:
    out: List[str] = []
    seen: Set[str] = set()
    for m in _BRANCH_CALL_RE.finditer(code or ""):
        name = m.group(1)
        if name in _BRANCH_CALL_SKIP or name in seen:
            continue
        seen.add(name)
        out.append(name)
    return out[:4]


def _callee_body_locs(callee_id: int, nodes: dict, max_lines: int = 8) -> List[int]:
    """Pick a few representative lines of a callee body.

    Preference: lines around each return; otherwise last assignments; otherwise a
    contiguous window from the function start.
    """
    fid = int(callee_id)
    returns: Set[int] = set()
    assigns: Set[int] = set()
    for nid, nx in (nodes or {}).items():
        if not isinstance(nx, dict):
            continue
        try:
            if int(nx.get("funcid") or -1) != fid:
                continue
        except Exception:
            continue
        t = str(nx.get("type") or "")
        ln = safe_int(nx.get("lineno"))
        if ln is None:
            continue
        if t == "AST_RETURN":
            returns.add(ln)
        elif t == "AST_ASSIGN":
            assigns.add(ln)
    picks: List[int] = []
    if returns:
        for ln in sorted(returns):
            for cand in (ln - 2, ln - 1, ln):
                if cand > 0 and cand not in picks:
                    picks.append(cand)
            if len(picks) >= int(max_lines):
                break
    elif assigns:
        for ln in sorted(assigns)[-4:]:
            if ln > 0 and ln not in picks:
                picks.append(ln)
    else:
        decl = (nodes or {}).get(fid) or {}
        start = safe_int(decl.get("lineno"))
        end = safe_int(decl.get("endlineno"))
        if start is not None:
            stop = min(end or (start + int(max_lines)), start + int(max_lines) + 1)
            picks = [ln for ln in range(start + 1, stop) if ln > 0]
    return picks[: int(max_lines)]


def _augment_branch_lines(
    *,
    lines: List[dict],
    rec: dict,
    min_seq: int,
    nodes: dict,
    children_of: dict,
    trace_index_records: List[dict],
    scope_root: str,
    trace_index_path: str,
    windows_root: str,
    parent_of: Optional[dict] = None,
    top_id_to_file: Optional[dict] = None,
    max_callee_lines: int = 8,
    max_guard_lines: int = 3,
    logger=None,
) -> List[dict]:
    """Append bounded callee-body and post-branch lines to a branch section."""
    if not isinstance(lines, list) or not lines:
        return lines
    anchor = None
    for it in lines:
        if not isinstance(it, dict) or it.get("seq") is None:
            continue
        try:
            if int(it.get("seq")) == int(min_seq):
                anchor = it
                break
        except Exception:
            continue
    if anchor is None:
        return lines
    seen_locs = set()
    for it in lines:
        if not isinstance(it, dict):
            continue
        p = str(it.get("path") or "")
        ln = it.get("line")
        if p and ln is not None:
            seen_locs.add((p, int(ln)))
    pos = None
    rec_index = rec.get("index")
    for i, r in enumerate(trace_index_records or []):
        if r is rec or (rec_index is not None and r.get("index") == rec_index):
            pos = i
            break
    if pos is None:
        return lines
    extra_locs: List[Tuple[str, int]] = []

    def _add_extra(p: str, ln: int) -> bool:
        if not p or ln is None:
            return False
        key = (p, int(ln))
        if key in seen_locs:
            return False
        seen_locs.add(key)
        extra_locs.append(key)
        return True

    names = _branch_call_names(anchor.get("code") or "")
    if names:
        remaining = int(max_callee_lines)
        matched = []
        for nid, nx in (nodes or {}).items():
            if not isinstance(nx, dict):
                continue
            if (nx.get("type") or "") not in ("AST_FUNC_DECL", "AST_METHOD"):
                continue
            if (nx.get("name") or "") not in names:
                continue
            if parent_of and top_id_to_file:
                top = resolve_top_id(int(nid), parent_of, nodes, top_id_to_file)
                path = str(top_id_to_file.get(int(top)) or "") if top is not None else ""
            else:
                path = str(nx.get("path") or "")
            if not path:
                continue
            body = _callee_body_locs(int(nid), nodes, max_lines=remaining)
            matched.append({"name": nx.get("name"), "id": int(nid), "path": path, "body": body})
            for ln in body:
                if _add_extra(path, ln):
                    remaining -= 1
                    if remaining <= 0:
                        break
            if remaining <= 0:
                break
        if logger is not None:
            try:
                logger.info("if_callee_body", seq=int(min_seq), names=names, matched=matched)
            except Exception:
                pass

    same_path = str(rec.get("path") or "")
    remaining = int(max_guard_lines)
    for r in (trace_index_records or [])[pos + 1:]:
        if str(r.get("path") or "") != same_path:
            continue
        if _add_extra(same_path, r.get("line")):
            remaining -= 1
            if remaining <= 0:
                break

    if not extra_locs:
        return lines
    extra_lines = map_result_set_to_source_lines(
        scope_root,
        [{"path": p, "line": ln} for (p, ln) in list(extra_locs)],
        trace_index_path=trace_index_path,
        windows_root=windows_root,
    )
    if isinstance(extra_lines, list):
        extra_lines = sorted(
            [it for it in extra_lines if isinstance(it, dict)],
            key=lambda it: int(it.get("line") or 0),
        )
    out = list(lines)
    for it in extra_lines or []:
        if not isinstance(it, dict):
            continue
        try:
            it = dict(it)
        except Exception:
            continue
        code = str(it.get("code") or "")
        if _GUARD_HINT_RE.search(code):
            it["guard"] = True
        out.append(it)
    return out


def _switch_case_entries(
    *,
    switch_ids: List[int],
    nodes: dict,
    children_of: dict,
    top_id_to_file: dict,
    trace_index_records: List[dict],
    reader,
    max_items: int = 12,
    logger=None,
    fallback_path: str = "",
) -> List[dict]:
    """Render switch case labels as pseudo section lines."""
    out: List[dict] = []
    seen = set()
    for sid in switch_ids or []:
        try:
            parent_path = str(top_id_to_file.get(int(sid)) or "")
        except Exception:
            parent_path = ""
        pending = [int(sid)]
        depth = 0
        case_ids = []
        debug_levels = []
        while pending and depth <= 3:
            nxt = []
            level_types = []
            for nid in pending:
                for cid in children_of.get(int(nid)) or []:
                    node = (nodes or {}).get(int(cid)) or {}
                    level_types.append((int(cid), node.get("type")))
                    if (node.get("type") or "") == "AST_SWITCH_CASE":
                        case_ids.append(int(cid))
                    else:
                        nxt.append(int(cid))
            debug_levels.append(level_types[:8])
            pending = nxt
            depth += 1
        for cid in case_ids:
            node = (nodes or {}).get(int(cid)) or {}
            code = " ".join(str(node.get("code") or "").split())[:160]
            if not code:
                path = str(top_id_to_file.get(int(cid)) or parent_path or fallback_path or "")
                line = node.get("lineno")
                if path and line:
                    try:
                        code = " ".join((reader.get_line(path, int(line)) or "").split())[:160]
                    except Exception:
                        code = ""
            if not code:
                parts = []
                for kid in (children_of.get(int(cid)) or [])[:2]:
                    kval = str(((nodes or {}).get(int(kid)) or {}).get("code") or "").strip()
                    if kval:
                        parts.append(kval)
                if parts:
                    code = ("case " + " ".join(parts))[:160]
            if not code:
                continue
            seq = None
            for rec in trace_index_records or []:
                if any(int(n) == int(cid) for n in (rec.get("node_ids") or [])):
                    seq = rec.get("min_seq")
                    break
            key = (code, seq)
            if key in seen:
                continue
            seen.add(key)
            out.append({"seq": seq, "code": code, "kind": "switch_case"})
            if len(out) >= int(max_items):
                return out
    if logger is not None:
        try:
            first = None
            if switch_ids:
                kids = children_of.get(int(switch_ids[0])) or []
                first = [
                    {
                        "id": int(k),
                        "type": ((nodes or {}).get(int(k)) or {}).get("type"),
                        "line": ((nodes or {}).get(int(k)) or {}).get("lineno"),
                    }
                    for k in kids[:6]
                ]
            logger.info(
                "if_switch_cases_built",
                switch_ids=list(switch_ids or []),
                first_children=first,
                levels=debug_levels,
                cases=len(out),
                children_known=bool(children_of),
                nodes_known=bool(nodes),
            )
        except Exception as exc:
            logger.info("if_switch_cases_built_error", error=str(exc))
    return out


def iter_combined_sections(
    *,
    trace_index_records: List[dict],
    nodes: dict,
    parent_of: dict,
    children_of: dict,
    top_id_to_file: dict,
    seq_limit: int,
    scope_root: str,
    trace_index_path: str,
    windows_root: str,
    nearest_seq_count: int,
    farthest_seq_count: int,
    trace_path: str,
    enable_if: bool = True,
    enable_switch: bool = True,
    enable_sql: bool = True,
    enable_xss: bool = True,
    enable_cmd: bool = True,
    if_branch_cache_path: Optional[str] = None,
    if_branch_cache_skip: bool = False,
    progress_cb: Optional[Callable[..., None]] = None,
    logger: Optional[Logger] = None,
) -> Iterable[Tuple[str, dict]]:
    seq_to_index = build_seq_to_index(trace_index_records)
    # Coverage grows while the campaign runs; refresh here so a long-lived
    # branch selector (and the per-seq analyzers) see the newest report.
    try:
        reload_if_branch_coverage()
        reload_switch_branch_coverage()
    except Exception:
        pass
    cached_if_keys = _load_if_branch_cache_ids(if_branch_cache_path) if if_branch_cache_skip else set()
    if_cov_cache: Dict[int, bool] = {}
    if_cached_hit_count = 0
    switch_cov_cache: Dict[int, Dict[int, bool]] = {}
    indices = _precompute_expand_indices(trace_index_records, nodes)
    limit = int(seq_limit) if seq_limit is not None else None
    non_filtered_seen = 0
    yielded_if: Set[int] = set()
    yielded_sql: Set[int] = set()
    yielded_xss: Set[int] = set()
    yielded_cmd: Set[int] = set()
    reader = SourceLineCache(scope_root, windows_root)
    if logger is not None:
        logger.info("section_iter_start")
        logger.info(
            "section_iter_config",
            enable_if=bool(enable_if),
            enable_switch=bool(enable_switch),
            enable_sql=bool(enable_sql),
            enable_xss=bool(enable_xss),
            enable_cmd=bool(enable_cmd),
            if_branch_cache_skip=bool(if_branch_cache_skip),
        )
    started_at = time.monotonic()
    last_progress = started_at
    processed = 0
    for rec in trace_index_records or []:
        if limit is not None and non_filtered_seen >= limit:
            break
        processed += 1
        now = time.monotonic()
        if logger is not None and (now - last_progress) >= 5.0:
            logger.info(
                "section_iter_progress",
                processed=int(processed),
                non_filtered_seen=int(non_filtered_seen),
                if_seqs=len(yielded_if),
                sql_seqs=len(yielded_sql),
                xss_seqs=len(yielded_xss),
                cmd_seqs=len(yielded_cmd),
            )
            last_progress = now
        rec_path = rec.get("path")
        if _path_is_filtered(rec_path):
            continue
        min_seq = None
        for s in rec.get("seqs") or []:
            if limit is not None and non_filtered_seen >= limit:
                break
            try:
                si = int(s)
            except Exception:
                continue
            non_filtered_seen += 1
            if min_seq is None or int(si) < int(min_seq):
                min_seq = int(si)
        if progress_cb is not None:
            try:
                progress_cb(
                    processed=int(processed),
                    non_filtered_seen=int(non_filtered_seen),
                    min_seq=(int(min_seq) if min_seq is not None else None),
                )
            except Exception:
                pass
        if min_seq is None:
            continue
        # if_ids = _collect_if_ids_in_record(rec, nodes, parent_of, top_id_to_file) if enable_if else []
        # switch_ids = _collect_switch_ids_in_record(rec, nodes, parent_of, top_id_to_file) if enable_switch else []
        # sql_hits = find_sql_query_calls_in_record(rec, nodes, children_of) if enable_sql else []
        # xss_hits = find_xss_output_calls_in_record(rec, nodes, children_of) if enable_xss else []
        # cmd_hits = find_cmd_calls_in_record(rec, nodes, children_of) if enable_cmd else []

        code = reader.get_line(rec.get("path"), rec.get("line"))
        fast = _fast_any_kind_match(code)
        want_if = bool(enable_if and fast.get("if") and is_if_line(code))
        want_switch = bool(enable_switch and fast.get("if") and is_switch_line(code))
        want_sql = bool(enable_sql and fast.get("sql") and is_sql_line(code))
        want_xss = bool(enable_xss and fast.get("xss") and is_xss_line(code))
        want_cmd = bool(enable_cmd and fast.get("cmd") and is_cmd_line(code))

        if not (want_if or want_switch or want_sql or want_xss or want_cmd):
            continue

        if (want_if or want_switch) and min_seq not in yielded_if and (enable_if or enable_switch):
            if_ids = collect_if_ids_for_record(rec, nodes=nodes, parent_of=parent_of, top_id_to_file=top_id_to_file) if want_if else []
            switch_ids = collect_switch_ids_for_record(rec, nodes=nodes, parent_of=parent_of, top_id_to_file=top_id_to_file) if want_switch else []
            skip_due_to_if = False
            skip_due_to_switch = False
            def _if_key(iid: int) -> Optional[str]:
                nx = nodes.get(int(iid)) or {}
                ln = nx.get("lineno")
                fp = get_if_file_path(int(iid), parent_of, nodes, top_id_to_file)
                if fp and ln is not None:
                    return f"{norm_nodes_path(fp)}:{int(ln)}"
                return None

            if if_branch_cache_skip and if_ids:
                hit_ids = []
                for x in if_ids:
                    k = _if_key(int(x))
                    if k and k in cached_if_keys:
                        hit_ids.append(int(x))
                if hit_ids:
                    if logger is not None:
                        logger.info("if_cache_skip", seq=int(min_seq), if_ids=hit_ids)
                    skip_due_to_if = True

            if if_ids and not skip_due_to_if:
                covered_map: Dict[int, bool] = {}
                miss_ids = []
                stats_skip = False
                for if_id in if_ids:
                    kp = get_if_file_path(int(if_id), parent_of, nodes, top_id_to_file)
                    kln = (nodes.get(int(if_id)) or {}).get("lineno")
                    if kp and kln is not None and branch_stats.is_uncoverable(kp, kln):
                        if logger is not None:
                            logger.info("if_uncoverable_skip", if_id=int(if_id), path=str(kp or ""), line=int(kln))
                        stats_skip = True
                        break
                    if kp and kln is not None and branch_stats.is_covered(kp, kln):
                        covered_map[int(if_id)] = True
                        continue
                    if int(if_id) in if_cov_cache:
                        covered = bool(if_cov_cache[int(if_id)])
                        if_cached_hit_count += 1
                    else:
                        covered = check_if_branch_coverage(int(if_id))
                        if logger is not None:
                            logger.info("if_coverage_result", if_id=int(if_id), covered=bool(covered))
                        if_cov_cache[int(if_id)] = bool(covered)
                        miss_ids.append(int(if_id))
                    covered_map[int(if_id)] = bool(covered)
                if stats_skip:
                    skip_due_to_if = True
                else:
                    all_covered = True
                    for if_id in if_ids:
                        if not bool(covered_map.get(int(if_id))):
                            all_covered = False
                    if all_covered:
                        skip_due_to_if = True
                        for if_id in if_ids:
                            kp = get_if_file_path(int(if_id), parent_of, nodes, top_id_to_file)
                            kln = (nodes.get(int(if_id)) or {}).get("lineno")
                            if kp and kln is not None:
                                branch_stats.mark_covered(kp, kln)
                        if miss_ids and logger is not None:
                            logger.info("if_coverage_skip", seq=int(min_seq), if_ids=[int(x) for x in if_ids])

            if switch_ids and not skip_due_to_switch:
                cov_map_by_id: Dict[int, Dict[int, bool]] = {}
                stats_skip = False
                stats_all_covered = True
                switch_keys: Dict[int, Tuple[str, int]] = {}
                for switch_id in switch_ids:
                    kp = get_if_file_path(int(switch_id), parent_of, nodes, top_id_to_file)
                    kln = (nodes.get(int(switch_id)) or {}).get("lineno")
                    if kp and kln is not None:
                        switch_keys[int(switch_id)] = (kp, int(kln))
                        if branch_stats.is_uncoverable(kp, kln):
                            if logger is not None:
                                logger.info("switch_uncoverable_skip", switch_id=int(switch_id), path=str(kp), line=int(kln))
                            stats_skip = True
                            break
                        if branch_stats.is_covered(kp, kln):
                            cov_map_by_id[int(switch_id)] = {}
                            continue
                    stats_all_covered = False
                    if int(switch_id) in switch_cov_cache:
                        cov_map_by_id[int(switch_id)] = switch_cov_cache[int(switch_id)]
                    else:
                        cov_map = check_switch_branch_coverage(int(switch_id))
                        switch_cov_cache[int(switch_id)] = cov_map
                        cov_map_by_id[int(switch_id)] = cov_map
                if stats_skip:
                    skip_due_to_switch = True
                else:
                    all_switch_covered = bool(stats_all_covered and cov_map_by_id)
                    for switch_id in switch_ids:
                        if not all_switch_covered:
                            break
                        if int(switch_id) in switch_keys and branch_stats.is_covered(switch_keys[int(switch_id)][0], switch_keys[int(switch_id)][1]):
                            continue
                        cov_map = cov_map_by_id.get(int(switch_id)) or {}
                        if not (bool(cov_map) and all(bool(v) for v in cov_map.values())):
                            all_switch_covered = False
                    if all_switch_covered:
                        skip_due_to_switch = True
                        for switch_id, (kp, kln) in switch_keys.items():
                            branch_stats.mark_covered(kp, kln)
                        if logger is not None:
                            logger.info("switch_coverage_skip", seq=int(min_seq), switch_ids=[int(x) for x in switch_ids])

            if logger is not None:
                logger.info(
                    "if_candidate",
                    seq=int(min_seq),
                    path=str(rec.get("path") or ""),
                    line=rec.get("line"),
                    want_if=bool(want_if),
                    want_switch=bool(want_switch),
                    if_ids=[int(x) for x in (if_ids or [])],
                    switch_ids=[int(x) for x in (switch_ids or [])],
                    skip_if=bool(skip_due_to_if),
                    skip_switch=bool(skip_due_to_switch),
                    enabled_if=bool(enable_if),
                    enabled_switch=bool(enable_switch),
                )
            if not ((if_ids and skip_due_to_if and (not switch_ids or skip_due_to_switch)) or (switch_ids and skip_due_to_switch and not if_ids)):
                seq_i, rel_seqs = _expand_one_seq(
                    seq=int(min_seq),
                    rel_seqs=[int(min_seq)],
                    trace_index_records=trace_index_records,
                    nodes=nodes,
                    parent_of=parent_of,
                    children_of=children_of,
                    top_id_to_file=top_id_to_file,
                    trace_path=trace_path,
                    trace_index_path=trace_index_path,
                    scope_root=scope_root,
                    windows_root=windows_root,
                    nearest_seq_count=nearest_seq_count,
                    farthest_seq_count=farthest_seq_count,
                    indices=indices,
                    logger=logger,
                )
                if logger is not None:
                    logger.info(
                        "if_expand_done",
                        seq=int(min_seq),
                        seq_i=(int(seq_i) if seq_i is not None else None),
                        rel_count=len(rel_seqs or []),
                        rel_seqs=[int(x) for x in (rel_seqs or [])],
                    )
                if seq_i is not None:
                    rel2 = []
                    seen = set()
                    for x in [int(min_seq)] + [int(s) for s in (rel_seqs or [])]:
                        if x in seen:
                            continue
                        seen.add(x)
                        rel2.append(int(x))
                    locs = []
                    for s in rel2:
                        loc = build_loc_for_seq(int(s), trace_index_records, seq_to_index)
                        if loc:
                            locs.append(loc)
                    lines = map_result_set_to_source_lines(scope_root, locs, trace_index_path=trace_index_path, windows_root=windows_root)
                    if logger is not None:
                        logger.info(
                            "if_lines_built",
                            seq=int(min_seq),
                            seq_i=int(seq_i),
                            locs=[str(l) for l in locs if l],
                            line_count=len(lines or []),
                            line_seqs=[int(it.get("seq")) for it in (lines or []) if isinstance(it, dict) and it.get("seq") is not None],
                            has_anchor=bool(any(isinstance(it, dict) and it.get("seq") is not None and int(it.get("seq")) == int(min_seq) for it in (lines or []))),
                        )
                    if not any(isinstance(it, dict) and it.get("seq") is not None and int(it.get("seq")) == int(min_seq) for it in (lines or [])):
                        if logger is not None:
                            logger.error(
                                "section_anchor_missing",
                                seq=int(min_seq),
                                path=str(rec.get("path") or ""),
                                line=rec.get("line"),
                            )
                        continue
                    lines = _augment_branch_lines(
                        lines=lines,
                        rec=rec,
                        min_seq=int(min_seq),
                        nodes=nodes,
                        children_of=children_of,
                        trace_index_records=trace_index_records,
                        scope_root=scope_root,
                        trace_index_path=trace_index_path,
                        windows_root=windows_root,
                        parent_of=parent_of,
                        top_id_to_file=top_id_to_file,
                        logger=logger,
                    )
                    if switch_ids:
                        lines = list(lines or []) + _switch_case_entries(
                            switch_ids=switch_ids,
                            nodes=nodes,
                            children_of=children_of,
                            top_id_to_file=top_id_to_file,
                            trace_index_records=trace_index_records,
                            reader=reader,
                            logger=logger,
                            fallback_path=str(rec.get("path") or ""),
                        )
                    sig = _build_sig(lines)
                    yielded_if.add(int(min_seq))
                    if_path = norm_nodes_path(str(rec.get("path") or "")) if rec.get("path") else ""
                    if_line = safe_int(rec.get("line"))
                    yield "if", {
                        "seq": int(seq_i),
                        "lines": lines,
                        "sig": sig,
                        "scope_seqs": list(rel2 or []),
                        "mark_seqs": [int(min_seq)],
                        "if_path": if_path,
                        "if_line": int(if_line) if if_line is not None else None,
                    }

        if want_sql and min_seq not in yielded_sql and enable_sql:
            call_ids: List[int] = []
            seq_i, rel_seqs = _expand_one_sql_seq(
                seq=int(min_seq),
                rel_seqs=[int(min_seq)],
                trace_index_records=trace_index_records,
                nodes=nodes,
                parent_of=parent_of,
                children_of=children_of,
                trace_path=trace_path,
                scope_root=scope_root,
                windows_root=windows_root,
                nearest_seq_count=nearest_seq_count,
                farthest_seq_count=farthest_seq_count,
                indices=indices,
                call_ids=call_ids,
                record=rec,
            )
            if seq_i is not None:
                rel2 = []
                seen = set()
                for x in [int(min_seq)] + [int(s) for s in (rel_seqs or [])]:
                    if x in seen:
                        continue
                    seen.add(x)
                    rel2.append(int(x))
                locs = []
                for s in rel2:
                    loc = build_loc_for_seq(int(s), trace_index_records, seq_to_index)
                    if loc:
                        locs.append(loc)
                lines = map_result_set_to_source_lines(scope_root, locs, trace_index_path=trace_index_path, windows_root=windows_root)
                sig = _build_sig(lines)
                yielded_sql.add(int(min_seq))
                if logger is not None:
                    logger.info("sql_output_detected", seq=int(min_seq), hits=1)
                yield "sql", {"seq": int(seq_i), "lines": lines, "sig": sig, "scope_seqs": list(rel2 or []), "mark_seqs": [int(min_seq)]}

        if want_xss and min_seq not in yielded_xss and enable_xss:
            call_ids: List[int] = []
            seq_i, rel_seqs = _expand_one_xss_seq(
                seq=int(min_seq),
                rel_seqs=[int(min_seq)],
                trace_index_records=trace_index_records,
                nodes=nodes,
                parent_of=parent_of,
                children_of=children_of,
                trace_path=trace_path,
                scope_root=scope_root,
                windows_root=windows_root,
                nearest_seq_count=nearest_seq_count,
                farthest_seq_count=farthest_seq_count,
                indices=indices,
                call_ids=call_ids,
                record=rec,
            )
            if seq_i is not None:
                rel2 = []
                seen = set()
                for x in [int(min_seq)] + [int(s) for s in (rel_seqs or [])]:
                    if x in seen:
                        continue
                    seen.add(x)
                    rel2.append(int(x))
                locs = []
                for s in rel2:
                    loc = build_loc_for_seq(int(s), trace_index_records, seq_to_index)
                    if loc:
                        locs.append(loc)
                lines = map_result_set_to_source_lines(scope_root, locs, trace_index_path=trace_index_path, windows_root=windows_root)
                sig = _build_sig(lines)
                yielded_xss.add(int(min_seq))
                if logger is not None:
                    logger.info("xss_output_detected", seq=int(min_seq), hits=1)
                yield "xss", {"seq": int(seq_i), "lines": lines, "sig": sig, "scope_seqs": list(rel2 or []), "mark_seqs": [int(min_seq)]}

        if want_cmd and min_seq not in yielded_cmd and enable_cmd:
            call_ids: List[int] = []
            seq_i, rel_seqs = _expand_one_cmd_seq(
                seq=int(min_seq),
                rel_seqs=[int(min_seq)],
                trace_index_records=trace_index_records,
                nodes=nodes,
                parent_of=parent_of,
                children_of=children_of,
                trace_path=trace_path,
                scope_root=scope_root,
                windows_root=windows_root,
                nearest_seq_count=nearest_seq_count,
                farthest_seq_count=farthest_seq_count,
                indices=indices,
                call_ids=call_ids,
                record=rec,
                logger=logger,
            )
            if seq_i is not None:
                rel2 = []
                seen = set()
                for x in [int(min_seq)] + [int(s) for s in (rel_seqs or [])]:
                    if x in seen:
                        continue
                    seen.add(x)
                    rel2.append(int(x))
                locs = []
                for s in rel2:
                    loc = build_loc_for_seq(int(s), trace_index_records, seq_to_index)
                    if loc:
                        locs.append(loc)
                lines = map_result_set_to_source_lines(scope_root, locs, trace_index_path=trace_index_path, windows_root=windows_root)
                sig = _build_sig(lines)
                yielded_cmd.add(int(min_seq))
                if logger is not None:
                    logger.info("cmd_output_detected", seq=int(min_seq), hits=1)
                yield "cmd", {"seq": int(seq_i), "lines": lines, "sig": sig, "scope_seqs": list(rel2 or []), "mark_seqs": [int(min_seq)]}

    if logger is not None:
        logger.info(
            "section_iter_done",
            if_seqs=len(yielded_if),
            sql_seqs=len(yielded_sql),
            xss_seqs=len(yielded_xss),
            cmd_seqs=len(yielded_cmd),
        )

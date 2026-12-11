"""Render SQL queries captured by the sqlquery PHP probe during the trace phase.

The probe extension (see ``base/php-sqlquery``) is enabled by the generated
``run_trace_with_seed.sh``: the script exports a probe id / base and drops a
per-request ``spec.json`` (``{"all": true}``), so every SQL statement executed
while the seed trace is produced is dumped once, under
``<runtime>/sql_probe/<probe_id>/result-*.json`` (or ``/tmp/tia-probes/<id>``
when the SAPI ignores ``TIA_PROBE_BASE``).

For one analysis seq we only render the queries whose call stack intersects the
slice, and inside those queries only the stack lines that really appear in the
slice, so the prompt gets the concrete SQL text / result rows for exactly the
code the model is looking at.
"""

import glob
import json
import os
import re

_MAX_CHARS = 4000
_MAX_QUERIES = 8
_MAX_ROWS = 5
_MAX_ROW_CHARS = 300
_MAX_SQL_CHARS = 800


def _norm_path(path):
    p = str(path or "").strip().replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    p = p.lstrip("/")
    if p.startswith("app/"):
        p = p[4:]
    return p.lower()


def _parse_loc(loc):
    m = re.match(r"^(.*?):(\d+)$", str(loc or "").strip())
    if not m:
        return None
    return _norm_path(m.group(1)), int(m.group(2))


def _slice_loc_keys(result_set):
    keys = set()
    for it in result_set or []:
        if not isinstance(it, dict):
            continue
        path = it.get("path")
        line = it.get("line")
        if (not path or line is None) and it.get("loc"):
            parsed = _parse_loc(it.get("loc"))
            if parsed:
                path, line = parsed
        if not path or line is None:
            continue
        try:
            keys.add((_norm_path(path), int(line)))
        except Exception:
            continue
    return keys


def _runtime_root(run_dir):
    """Nearest ancestor that owns the ``sql_probe`` directory (the symex runtime)."""
    cur = os.path.abspath(str(run_dir))
    while True:
        if os.path.isdir(os.path.join(cur, "sql_probe")):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return os.path.dirname(os.path.dirname(os.path.abspath(str(run_dir))))


def _probe_id(run_dir):
    stop = _runtime_root(run_dir)
    cur = os.path.abspath(str(run_dir))
    while True:
        for cand in (
            os.path.join(cur, "input", "probe_id.txt"),
            os.path.join(cur, "probe_id.txt"),
        ):
            try:
                with open(cand, "r", encoding="utf-8", errors="replace") as f:
                    probe_id = (f.read() or "").strip()
            except Exception:
                probe_id = ""
            if probe_id:
                return probe_id
        if cur == stop:
            break
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return ""


def _result_files(run_dir):
    probe_id = _probe_id(run_dir)
    if not probe_id:
        return []
    runtime_root = _runtime_root(run_dir)
    bases = (
        os.path.join(runtime_root, "sql_probe", probe_id),
        os.path.join("/tmp/tia-probes", probe_id),
    )
    files = []
    for base in bases:
        files.extend(sorted(glob.glob(os.path.join(base, "result-*.json"))))
    return files


def _iter_queries(run_dir):
    for path in _result_files(run_dir):
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                obj = json.load(f)
        except Exception:
            continue
        queries = obj.get("queries") if isinstance(obj, dict) else None
        for q in queries or []:
            if isinstance(q, dict):
                yield q


def _call_frames(query):
    """Structured frames from the extension (``schema_version >= 2``), or None."""
    frames = query.get("call_frames")
    if not isinstance(frames, list):
        return None
    out = []
    for fr in frames:
        if not isinstance(fr, dict):
            continue
        path = fr.get("file")
        line = fr.get("line")
        try:
            line = int(line)
        except (TypeError, ValueError):
            continue
        if not path or line <= 0:
            continue
        try:
            start = int(fr.get("func_start_line") or 0)
            end = int(fr.get("func_end_line") or 0)
        except (TypeError, ValueError):
            start, end = 0, 0
        out.append({
            "loc": (_norm_path(path), line),
            "function": str(fr.get("function") or ""),
            "class": str(fr.get("class") or ""),
            "start": start,
            "end": end,
        })
    return out


def _stack_locs(query):
    frames = _call_frames(query)
    if frames is not None:
        return [fr["loc"] for fr in frames]
    out = []
    for part in str(query.get("call_stack") or "").split("|"):
        parsed = _parse_loc(part.strip())
        if parsed:
            out.append(parsed)
    return out


def _format_rows(query):
    rows = query.get("rows") or []
    out = []
    for row in rows[:_MAX_ROWS]:
        try:
            text = json.dumps(row, ensure_ascii=False)
        except Exception:
            text = str(row)
        if len(text) > _MAX_ROW_CHARS:
            text = text[:_MAX_ROW_CHARS] + "..."
        out.append("      " + text)
    if len(rows) > _MAX_ROWS:
        out.append("      ... (%d more rows)" % (len(rows) - _MAX_ROWS))
    return out


def _strict_miss_debug_path(run_dir):
    return os.path.join(_runtime_root(run_dir), "sql_probe", "strict_miss_debug.jsonl")


def _record_strict_miss(run_dir, entry):
    """Best-effort JSONL log of captured queries whose stack misses the slice.

    Shadow statistics only: nothing here is added to the prompt.  The point is
    to observe whether strict call-stack matching really drops taint-relevant
    queries, instead of widening the match and trading precision for it.
    """
    path = _strict_miss_debug_path(run_dir)
    try:
        if os.path.exists(path) and os.path.getsize(path) > 4 * 1024 * 1024:
            return
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _format_query(query, kept_stack, index):
    sql = str(query.get("sql") or "").strip()
    if len(sql) > _MAX_SQL_CHARS:
        sql = sql[:_MAX_SQL_CHARS] + " ..."
    lines = ["#%d %s" % (index, sql)]
    if kept_stack:
        lines.append("    call: " + " <- ".join("%s:%d" % (p, ln) for p, ln in kept_stack))
    fields = [str(f.get("name") or "") for f in (query.get("fields") or []) if isinstance(f, dict)]
    fields = [x for x in fields if x]
    if fields:
        lines.append("    fields: " + ", ".join(fields))
    row_count = query.get("row_count")
    if row_count:
        lines.append("    row_count: %s" % row_count)
    lines.extend(_format_rows(query))
    return "\n".join(lines)


_SQL_FIRST_KEYWORDS = {
    "select", "insert", "update", "delete", "replace", "use", "call", "show",
    "describe", "explain", "create", "alter", "drop", "with", "set", "truncate",
}


def _sql_tokens(sql):
    """Normalize a SQL text into template tokens (quoted values/numbers -> ?)."""
    s = str(sql or "").lower()
    s = re.sub(r"/\*.*?\*/", " ", s, flags=re.S)
    s = re.sub(r"--[^\n]*", " ", s)
    s = re.sub(r"'(?:[^'\\]|\\.)*'", " ? ", s)
    s = re.sub(r'"(?:[^"\\]|\\.)*"', " ? ", s)
    s = re.sub(r"`[^`]*`", " ? ", s)
    s = re.sub(r"\b\d+(?:\.\d+)?\b", " ? ", s)
    s = re.sub(r"\$\w+|\{\$?\w+\}", " ? ", s)
    return re.findall(r"[a-z_][a-z0-9_]*|\?", s)


def _template_score(a, b):
    """Dice coefficient over the two token multisets (0.0 .. 1.0)."""
    if not a or not b:
        return 0.0
    from collections import Counter
    ca, cb = Counter(a), Counter(b)
    inter = sum((ca & cb).values())
    return 2.0 * inter / (len(a) + len(b))


_STR_LITERAL_RE = re.compile(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"")


def _sql_literals_from_line(text):
    out = []
    for lit in _STR_LITERAL_RE.findall(str(text or "")):
        if len(lit) >= 2 and lit[0] == lit[-1] and lit[0] in ("'", '"'):
            out.append(lit[1:-1])
        else:
            out.append(lit)
    return out


def _same_file(a, b):
    if not a or not b:
        return False
    return a == b or a.endswith("/" + b) or b.endswith("/" + a)


def _funcid_index(nodes, parent_of, top_id_to_file, wanted_lines):
    """Map ``(norm_path, line)`` to the set of CPG funcids at that line.

    Only lines in ``wanted_lines`` are resolved, so the parent walk is done for a
    handful of nodes instead of the whole graph.
    """
    from utils.cpg_utils.graph_mapping import resolve_top_id

    wanted = {int(x) for x in wanted_lines if x}
    if not wanted or not nodes:
        return {}
    lo, hi = min(wanted), max(wanted)
    cand = []
    for nid, nd in nodes.items():
        ln = nd.get("lineno")
        if ln is None or ln < lo or ln > hi:
            continue
        if ln in wanted:
            cand.append(nid)
    out = {}
    for nid in cand:
        nd = nodes.get(nid) or {}
        line = nd.get("lineno")
        top = resolve_top_id(nid, parent_of, nodes, top_id_to_file)
        path = top_id_to_file.get(top) if top is not None else None
        if not path:
            continue
        out.setdefault((_norm_path(path), int(line)), set()).add(nd.get("funcid"))
    return out


def _slice_loc_items(result_set):
    out = []
    for it in result_set or []:
        if not isinstance(it, dict):
            continue
        path = it.get("path")
        line = it.get("line")
        if (not path or line is None) and it.get("loc"):
            parsed = _parse_loc(it.get("loc"))
            if parsed:
                path, line = parsed
        if not path or line is None:
            continue
        try:
            out.append((str(path), int(line)))
        except (TypeError, ValueError):
            continue
    return out


def _exec_line_debug_path(run_dir):
    return os.path.join(_runtime_root(run_dir), "sql_probe", "exec_line_debug.jsonl")


def _record_exec_line_debug(run_dir, entry):
    path = _exec_line_debug_path(run_dir)
    try:
        if os.path.exists(path) and os.path.getsize(path) > 4 * 1024 * 1024:
            return
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _seq_for_loc(records, npath, line):
    """Trace seq of (path, line), used when the slice had no record for it."""
    for rec in records or []:
        if not isinstance(rec, dict):
            continue
        try:
            if int(rec.get("line")) != int(line):
                continue
        except (TypeError, ValueError):
            continue
        if _norm_path(rec.get("path")) != npath:
            continue
        for s in rec.get("seqs") or []:
            try:
                return int(s)
            except (TypeError, ValueError):
                continue
    return None


def augment_slice_with_exec_lines(run_dir, result_set, ctx):
    """Append the executed SQL call line to the slice when they agree.

    The call stack captured by the probe only contains *call sites*, not the
    statement that executes the query.  When the slice was cut from the result
    variable, the query execution line is often the only missing line.  The
    line is appended only when the location is inside the same function (CPG
    funcid) **and** a relaxed SQL template match succeeds, so displaying it
    cannot pull in an unrelated statement of a multi-query request.

    Returns the (possibly extended) result set; taint semantics are unchanged.
    """
    if not run_dir or not result_set or not isinstance(ctx, dict):
        return result_set
    nodes = ctx.get("nodes") or {}
    parent_of = ctx.get("parent_of") or {}
    top_id_to_file = ctx.get("top_id_to_file") or {}
    if not nodes or not parent_of:
        return result_set
    scope_root = ctx.get("scope_root") or "/app"
    slice_items = _slice_loc_items(result_set)
    if not slice_items:
        return result_set
    queries = list(_iter_queries(run_dir))
    if not queries:
        return result_set
    frame_locs = set()
    for q in queries:
        for fr in _call_frames(q) or []:
            frame_locs.add(fr["loc"])
    wanted = {ln for _, ln in slice_items} | {ln for _, ln in frame_locs}
    try:
        funcids = _funcid_index(nodes, parent_of, top_id_to_file, wanted)
    except Exception:
        return result_set

    # (norm_path, line) -> original path (keeps the case/prefix used by prompts)
    orig_by_norm = {}
    for path, line in slice_items:
        orig_by_norm.setdefault(_norm_path(path), path)
    slice_fids = {}
    path_by_fid = {}
    for path, line in slice_items:
        nf = _norm_path(path)
        fids = funcids.get((nf, line)) or set()
        for fid in fids:
            slice_fids.setdefault(fid, set()).add((nf, line))
            path_by_fid.setdefault(fid, set()).add(path)

    templates = {}
    try:
        from llm_utils.prompts.prompt_utils import _source_line_cached
    except Exception:
        _source_line_cached = None
    if _source_line_cached is not None:
        for fid, locs in slice_fids.items():
            toks_list = []
            for nf, line in locs:
                path = orig_by_norm.get(nf)
                if not path:
                    continue
                text = _source_line_cached(os.path.join(scope_root, path), line)
                for lit in _sql_literals_from_line(text):
                    tok = _sql_tokens(lit)
                    if tok and tok[0] in _SQL_FIRST_KEYWORDS:
                        toks_list.append(tok)
            if toks_list:
                templates[fid] = toks_list

    keys = _slice_loc_keys(result_set)
    added = 0
    new_set = list(result_set)
    seen = set()
    for q in queries:
        frames = _call_frames(q)
        if not frames:
            continue
        qtok = _sql_tokens(q.get("sql"))
        if not qtok:
            continue
        for fr in frames:
            nf, line = fr["loc"]
            if (nf, line) in keys or (nf, line) in seen:
                continue
            fids = funcids.get((nf, line)) or set()
            hit_fid = None
            for fid in fids:
                if fid not in slice_fids:
                    continue
                cand_toks = templates.get(fid)
                if cand_toks and any(_template_score(t, qtok) >= 0.65 for t in cand_toks):
                    hit_fid = fid
                    break
            if hit_fid is None:
                continue
            seen.add((nf, line))
            path = orig_by_norm.get(nf) or nf
            # Recover the path prefix used by the slice (e.g. dvwa/sqli/low.php).
            for sl_path in path_by_fid.get(hit_fid) or ():
                if _same_file(_norm_path(sl_path), nf):
                    path = sl_path
                    break
            new_set.append({
                "loc": "%s:%d" % (path, line),
                "path": path,
                "line": line,
                # Prefer the real trace seq of the execution line; the slice may
                # already use input_seq for another line, and prompts dedupe by seq.
                "seq": _seq_for_loc(ctx.get("trace_index_records"), nf, line)
                       or ctx.get("input_seq"),
            })
            added += 1
            if added >= 4:
                break
        if added >= 4:
            break
    if added:
        _record_exec_line_debug(run_dir, {
            "run_dir": run_dir,
            "probe_id": _probe_id(run_dir),
            "added": added,
            "slice_loc_count": len(keys),
        })
    return new_set


def build_sql_probe_block(run_dir, result_set, *, max_chars=_MAX_CHARS, max_queries=_MAX_QUERIES):
    """Build the ``## SQL_PROBE`` prompt section for one seq (empty when nothing matches)."""
    if not run_dir:
        return ""
    keys = _slice_loc_keys(result_set)
    if not keys:
        return ""
    run_dir = os.path.abspath(str(run_dir))
    probe_id = _probe_id(run_dir)
    seen = set()
    rendered = []
    for query in _iter_queries(run_dir):
        frames = _call_frames(query)
        if frames is not None:
            stack = [fr["loc"] for fr in frames]
        else:
            stack = _stack_locs(query)
        kept_stack = [loc for loc in stack if loc in keys]
        if not kept_stack:
            # Shadow statistics: the strict rule drops this query for this seq.
            # Record it (debug only) to measure real misses across applications
            # instead of widening the match and trading precision for it.
            if frames is not None:
                raw_site = query.get("call_site")
                if not isinstance(raw_site, dict):
                    raw_site = {"file": frames[0]["loc"][0], "line": frames[0]["loc"][1]} if frames else None
                _record_strict_miss(run_dir, {
                    "run_dir": run_dir,
                    "probe_id": probe_id,
                    "call_site": raw_site,
                    "frames_count": len(frames),
                    "frames": ["%s:%d %s" % (fr["loc"][0], fr["loc"][1], fr["function"])
                               for fr in frames],
                    "slice_loc_count": len(keys),
                    "sql": str(query.get("sql") or "").strip()[:_MAX_SQL_CHARS],
                    "kind": query.get("kind"),
                })
            continue
        sql = str(query.get("sql") or "").strip()
        if not sql or sql in seen:
            continue
        seen.add(sql)
        rendered.append(_format_query(query, kept_stack, len(rendered) + 1))
        if len(rendered) >= max_queries:
            break
    if not rendered:
        return ""
    body = (
        "## SQL_PROBE (SQL really executed while tracing this request; "
        "only call-stack lines inside this slice are shown)\n"
        + "\n".join(rendered)
    )
    if len(body) > max_chars:
        body = body[: max_chars - 20].rstrip() + "\n... (truncated)"
    return body

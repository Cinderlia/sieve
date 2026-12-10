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


def _probe_id(run_dir):
    for cand in (
        os.path.join(run_dir, "input", "probe_id.txt"),
        os.path.join(run_dir, "probe_id.txt"),
    ):
        try:
            with open(cand, "r", encoding="utf-8", errors="replace") as f:
                probe_id = (f.read() or "").strip()
        except Exception:
            probe_id = ""
        if probe_id:
            return probe_id
    return ""


def _result_files(run_dir):
    probe_id = _probe_id(run_dir)
    if not probe_id:
        return []
    runtime_root = os.path.dirname(os.path.dirname(run_dir))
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


def _stack_locs(query):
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


def build_sql_probe_block(run_dir, result_set, *, max_chars=_MAX_CHARS, max_queries=_MAX_QUERIES):
    """Build the ``## SQL_PROBE`` prompt section for one seq (empty when nothing matches)."""
    if not run_dir:
        return ""
    keys = _slice_loc_keys(result_set)
    if not keys:
        return ""
    seen = set()
    rendered = []
    for query in _iter_queries(os.path.abspath(str(run_dir))):
        stack = _stack_locs(query)
        kept_stack = [loc for loc in stack if loc in keys]
        if not kept_stack:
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

"""
Helpers for building LLM prompts and translating trace locations into code blocks.

This module provides:
- Prompt template rendering for taint expansion
- Trace-index based selection of representative seqs for `(path,line)` locations
- Conversion of scope locations into `seq + source_line` code blocks
"""

from string import Template
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple
import json
import os
import re

from common.app_config import append_app_name_to_prompt, load_symex_app_config, load_symbolic_seed_kind_flags
from utils.extractors.if_extract import norm_trace_path

DEFAULT_SESSION_CAPTURE_PATH = os.path.join("input", "session_capture.json")
DEFAULT_TEST_COMMAND_PATH = os.path.join("input", "test_command.txt")
DEFAULT_URL_PATH = os.path.join("input", "url.txt")
MAX_VISIBLE_INPUT_VALUE_LEN = 32
HIDDEN_VALUE_PLACEHOLDER = "<HIDDEN>"
INPUT_VALUE_MASK_NOTICE = "Note: Some parameter values exceed 32 characters in length. The specific values have been hidden, with only the parameter keys retained."
_SYMEX_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# S50: the slice handed to the LLM is capped at 128k tokens (rough char estimate;
# no other limit is applied to scope size).
SLICE_TOKEN_LIMIT = 131072
_CHARS_PER_TOKEN = 4

# S90: prompt assembly read the same source file once per loc; cache the parsed
# line list keyed by (path, mtime, size) and evict wholesale when it grows.
_SOURCE_LINES_CACHE: Dict[Tuple[str, int, int], List[str]] = {}
_SOURCE_LINES_CACHE_MAX = 64
# S100: trace paths are normalized to lower case, but the Linux source tree
# keeps the original casing (e.g. `dvwaPage.inc.php`), so a direct stat misses
# and the prompt ends up with an empty code block. Resolve each component by
# case-insensitive lookup once and cache the result.
_SOURCE_PATH_CACHE: Dict[str, str] = {}


def _resolve_existing_source_path(path: str) -> str:
    if not path or os.path.exists(path):
        return path
    hit = _SOURCE_PATH_CACHE.get(path)
    if hit:
        return hit
    parts = [p for p in path.replace('\\', '/').split('/') if p]
    cur = '/'
    for part in parts:
        cand = os.path.join(cur, part)
        try:
            if os.path.exists(cand):
                cur = cand
                continue
            low = part.lower()
            nxt = None
            for name in os.listdir(cur):
                if name.lower() == low:
                    nxt = os.path.join(cur, name)
                    break
        except Exception:
            return path
        if nxt is None:
            return path
        cur = nxt
    _SOURCE_PATH_CACHE[path] = cur
    return cur


def _source_lines_cached(path: str) -> Optional[List[str]]:
    path = _resolve_existing_source_path(path)
    try:
        st = os.stat(path)
        key = (path, int(st.st_mtime), int(st.st_size))
    except Exception:
        return None
    got = _SOURCE_LINES_CACHE.get(key)
    if got is not None:
        return got
    try:
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            lines = f.readlines()
    except Exception:
        return None
    if len(_SOURCE_LINES_CACHE) >= _SOURCE_LINES_CACHE_MAX:
        _SOURCE_LINES_CACHE.clear()
    _SOURCE_LINES_CACHE[key] = lines
    return lines


def _source_line_cached(path: str, lineno) -> str:
    lines = _source_lines_cached(path)
    if not lines:
        return ''
    try:
        i = int(lineno)
    except Exception:
        return ''
    if i < 1 or i > len(lines):
        return ''
    return (lines[i - 1] or '').strip()


# Runtime call values captured by the opcode tracer (WC_TRACE_VALUES) are
# appended to trace lines as ` | callval=call:<fn> | arg1="..." ...` or
# ` | callval=ret:<fn> | ret="..."`. A slice prompt shows them as English
# comments attached to the source line they belong to.
_RUNTIME_VALUES_CACHE: Dict[Tuple[str, int, int], Dict[str, List[Tuple[int, str]]]] = {}
_RUNTIME_VALUES_CACHE_MAX = 16
_RUNTIME_CALLVAL_RE = re.compile(
    r'^(?P<path>.+?):(?P<line>\d+) \| callval=(?P<kind>call|ret):(?P<fn>[^|]+?)'
    r'(?: \| (?P<rest>.*))?$'
)


def _runtime_values_by_loc(trace_path: str) -> Dict[str, List[Tuple[int, str]]]:
    """Map `abs_path:line` to `(trace_seq, runtime_comment)` pairs.

    Every execution of the line is kept in trace order, so a caller can attach
    the values of the exact trace step it is rendering.  The trace seq is the
    physical line number in trace.log, matching the seq used by the slicer.
    """
    if not trace_path:
        return {}
    try:
        st = os.stat(trace_path)
        key = (trace_path, int(st.st_mtime), int(st.st_size))
    except Exception:
        return {}
    got = _RUNTIME_VALUES_CACHE.get(key)
    if got is not None:
        return got
    out: Dict[str, List[Tuple[int, str]]] = {}
    try:
        with open(trace_path, 'r', encoding='utf-8', errors='replace') as f:
            for seq, raw in enumerate(f, start=1):
                m = _RUNTIME_CALLVAL_RE.match(raw.rstrip('\n'))
                if not m:
                    continue
                path = os.path.normpath(m.group('path'))
                loc = f"{path}:{int(m.group('line'))}"
                kind = m.group('kind')
                fn = (m.group('fn') or '').strip()
                rest = (m.group('rest') or '').strip()
                if kind == 'ret':
                    comment = f"// runtime: {fn} -> {rest}" if rest else f"// runtime: {fn} -> ret"
                else:
                    args = [p.strip() for p in rest.split(' | ') if p.strip()] if rest else []
                    comment = f"// runtime: {fn}({', '.join(args)})"
                out.setdefault(loc, []).append((int(seq), comment))
    except Exception:
        return {}
    if len(_RUNTIME_VALUES_CACHE) >= _RUNTIME_VALUES_CACHE_MAX:
        _RUNTIME_VALUES_CACHE.clear()
    _RUNTIME_VALUES_CACHE[key] = out
    return out


def _runtime_comments_for(trace_path: str, loc: str, seq: int, *,
                          scope_root: str = '/app',
                          allowed_seqs: Optional[Iterable[int]] = None) -> List[str]:
    """Runtime comments recorded for `loc`.

    When `allowed_seqs` is given (the seq group of the rendered trace record),
    comments whose trace step falls in that group are returned.  Otherwise the
    comment of exactly `seq` is preferred, with a fallback to every recorded
    value of the line because the tracer writes callval on its own trace line.
    """
    if not trace_path or not loc:
        return []
    by_loc = _runtime_values_by_loc(trace_path)
    try:
        seq_i = int(seq)
    except Exception:
        seq_i = None
    allow = None
    if allowed_seqs is not None:
        try:
            allow = {int(x) for x in allowed_seqs}
        except Exception:
            allow = None
    candidates = [loc]
    if not os.path.isabs(loc):
        candidates.append(os.path.join(scope_root, loc))
    all_comments: List[str] = []
    for cand in candidates:
        items = by_loc.get(os.path.normpath(cand)) or []
        if not items:
            continue
        if allow is not None:
            matched = [c for s, c in items if int(s) in allow]
        else:
            matched = [c for s, c in items if seq_i is not None and int(s) == seq_i]
        if matched:
            return matched
        if not all_comments:
            all_comments = [c for _s, c in items]
    if allow is None and all_comments:
        # The callval line is emitted separately from the code line it belongs
        # to, so the prompt seq rarely matches its trace seq exactly.
        return all_comments
    return []


def _cap_slice_lines(lines, *, limit_tokens=SLICE_TOKEN_LIMIT):
    """Truncate a rendered slice so its estimated size stays under the cap."""
    if not lines:
        return lines
    limit_chars = int(limit_tokens) * _CHARS_PER_TOKEN
    out = []
    used = 0
    truncated = False
    for ln in lines:
        n = len(ln) + 1
        if used + n > limit_chars and out:
            truncated = True
            break
        out.append(ln)
        used += n
    if truncated:
        out.append('// <SCOPE_TRUNCATED: slice exceeds %d tokens, tail omitted>'
                   % int(limit_tokens))
    return out


def render_template(template: str, **kwargs: Any) -> str:
    """Render a string.Template using `safe_substitute`."""
    return Template(template).safe_substitute(**kwargs)


def resolve_prompt_input_path(path: str) -> str:
    p = (path or '').strip()
    if p and os.path.exists(p):
        return p
    fallback = os.path.join(_SYMEX_ROOT, p) if p else ""
    if fallback and os.path.exists(fallback):
        return fallback
    return p or fallback


def read_text_file(path: str) -> str:
    if not isinstance(path, str) or not path:
        return ""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    except Exception:
        return ""


def build_session_capture_fallback_path_from_input_dir(input_dir: str) -> str:
    base_dir = str(input_dir or "").strip()
    if not base_dir:
        return ""
    try:
        import hashlib

        key = hashlib.sha1(base_dir.encode("utf-8", errors="replace")).hexdigest()
    except Exception:
        return ""
    return os.path.join("/tmp", "wc_session_trace", key + ".json")


def iter_session_capture_candidate_paths(path: str = DEFAULT_SESSION_CAPTURE_PATH) -> List[str]:
    resolved = resolve_prompt_input_path(path)
    raw = (path or "").strip()
    candidates: List[str] = []
    if resolved:
        candidates.append(resolved)
        try:
            input_dir = os.path.dirname(os.path.abspath(resolved))
            fallback = build_session_capture_fallback_path_from_input_dir(input_dir)
            if fallback:
                candidates.append(fallback)
        except Exception:
            pass
    if raw and raw != resolved:
        raw_abs = os.path.abspath(raw)
        candidates.append(raw_abs)
        try:
            input_dir = os.path.dirname(raw_abs)
            fallback = build_session_capture_fallback_path_from_input_dir(input_dir)
            if fallback:
                candidates.append(fallback)
        except Exception:
            pass
    seen = set()
    out: List[str] = []
    for item in candidates:
        cand = str(item or "").strip()
        if not cand:
            continue
        norm = os.path.abspath(cand) if not cand.startswith("/tmp/") else cand
        if norm in seen:
            continue
        seen.add(norm)
        out.append(cand)
    return out


def read_json_obj(path: str) -> Dict[str, Any]:
    if not isinstance(path, str) or not path:
        return {}
    try:
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            obj = json.load(f)
    except Exception:
        return {}
    return obj if isinstance(obj, dict) else {}


def load_session_capture(path: str = DEFAULT_SESSION_CAPTURE_PATH) -> Dict[str, Any]:
    for cand in iter_session_capture_candidate_paths(path):
        obj = read_json_obj(cand)
        if obj:
            return obj
    return {}


def hide_long_value(value: object) -> str:
    if value is None:
        return ""
    s = value if isinstance(value, str) else str(value)
    return s if len(s) <= MAX_VISIBLE_INPUT_VALUE_LEN else HIDDEN_VALUE_PLACEHOLDER


def mask_env_lines(env_lines: List[str]) -> List[str]:
    out: List[str] = []
    for raw in env_lines or []:
        line = (raw or "").strip()
        if not line:
            continue
        if "=" not in line:
            out.append(line)
            continue
        key, value = line.split("=", 1)
        out.append(f"{key}={hide_long_value(value)}")
    return out


def mask_query_like_text(text: str, *, separators: str) -> str:
    s = (text or "").strip()
    if not s:
        return ""
    parts = re.split(f"([{re.escape(separators)}])", s)
    out: List[str] = []
    for part in parts:
        if part == "":
            continue
        if len(part) == 1 and part in separators:
            out.append(part)
            continue
        raw = part
        core = raw.strip()
        if "=" not in core:
            out.append(raw)
            continue
        key, value = core.split("=", 1)
        prefix_len = len(raw) - len(raw.lstrip())
        suffix_len = len(raw) - len(raw.rstrip())
        prefix = raw[:prefix_len] if prefix_len > 0 else ""
        suffix = raw[len(raw) - suffix_len:] if suffix_len > 0 else ""
        out.append(f"{prefix}{key}={hide_long_value(value)}{suffix}")
    return "".join(out)


def mask_request_fields(req_fields: Dict[str, str]) -> Dict[str, str]:
    out = dict(req_fields or {})
    out["COOKIE"] = mask_query_like_text(str(out.get("COOKIE") or ""), separators=";&")
    out["GET"] = mask_query_like_text(str(out.get("GET") or ""), separators="&;")
    out["POST"] = mask_query_like_text(str(out.get("POST") or ""), separators="&;")
    return out


def extract_test_command_fields(test_command_text: str) -> Tuple[List[str], Dict[str, str]]:
    env_lines: List[str] = []
    cookie_value = ""
    get_value = ""
    post_value = ""
    seed_value = ""
    if not isinstance(test_command_text, str) or not test_command_text.strip():
        return env_lines, {"COOKIE": cookie_value, "GET": get_value, "POST": post_value, "SEED": seed_value}
    for raw in (test_command_text.splitlines() or []):
        line = (raw or "").strip()
        if not line:
            continue
        if line.startswith("export "):
            rest = (line[len("export "):] or "").strip()
            if rest:
                env_lines.append(rest)
            continue
        if line.startswith("COOKIE:"):
            cookie_value = (line.split("COOKIE:", 1)[1] or "").strip()
            continue
        if line.startswith("GET:"):
            get_value = (line.split("GET:", 1)[1] or "").strip()
            continue
        if line.startswith("POST:"):
            post_value = (line.split("POST:", 1)[1] or "").strip()
            continue
        if line.startswith("seed:"):
            seed_value = (line.split("seed:", 1)[1] or "").strip()
            continue
        if "seed:" in line:
            seed_value = (line.split("seed:", 1)[1] or "").strip()
            continue
    return env_lines, {"COOKIE": cookie_value, "GET": get_value, "POST": post_value, "SEED": seed_value}


def extract_url_fields(url_text: str) -> Dict[str, str]:
    url_value = ""
    cookie_value = ""
    get_value = ""
    post_value = ""
    if not isinstance(url_text, str) or not url_text.strip():
        return {"URL": url_value, "COOKIE": cookie_value, "GET": get_value, "POST": post_value}
    for raw in url_text.splitlines() or []:
        line = (raw or "").strip()
        if not line:
            continue
        m_cookie = re.search(r"\bCookie\s*:\s*(.*)$", line, flags=re.IGNORECASE)
        if m_cookie and not cookie_value:
            cookie_value = (m_cookie.group(1) or "").strip()
            continue
        if line.startswith("COOKIE:") and not cookie_value:
            cookie_value = (line.split("COOKIE:", 1)[1] or "").strip()
            continue
        if line.startswith("GET:") and not get_value:
            get_value = (line.split("GET:", 1)[1] or "").strip()
            continue
        if line.startswith("POST:") and not post_value:
            post_value = (line.split("POST:", 1)[1] or "").strip()
            continue
        if not url_value:
            m_url = re.search(r"(https?://[^\s\"']+)", line)
            if m_url:
                url_value = (m_url.group(1) or "").strip()
                continue
    if not url_value:
        m_url = re.search(r"(https?://[^\s\"']+)", url_text or "")
        if m_url:
            url_value = (m_url.group(1) or "").strip()
    if url_value and not get_value:
        try:
            qs = urlsplit(url_value).query or ""
            if qs:
                pairs = parse_qsl(qs, keep_blank_values=True)
                get_value = "&".join([f"{k}={v}" for k, v in pairs]).strip()
        except Exception:
            pass
    return {"URL": url_value, "COOKIE": cookie_value, "GET": get_value, "POST": post_value}


def split_env_lines(env_lines: List[str]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for raw in env_lines or []:
        line = (raw or "").strip()
        if not line or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key_s = (key or "").strip()
        if not key_s:
            continue
        value_s = (value or "").strip()
        if len(value_s) >= 2 and value_s[:1] == value_s[-1:] and value_s[:1] in ("'", '"'):
            value_s = value_s[1:-1]
        out[key_s] = value_s
    return out


def filter_env_lines(env_lines: List[str], *, hidden_keys: Set[str]) -> List[str]:
    hidden = {str(x).strip().upper() for x in (hidden_keys or set()) if str(x).strip()}
    out: List[str] = []
    for raw in env_lines or []:
        line = (raw or "").strip()
        if not line:
            continue
        if line.lower().startswith("export "):
            line = (line[len("export "):] or "").strip()
        key = (line.split("=", 1)[0] or "").strip().upper()
        if key and key in hidden:
            continue
        out.append(line)
    return out


def flatten_session_vars(value: Any, *, prefix: str = "") -> List[str]:
    if isinstance(value, dict):
        out: List[str] = []
        for key, child in value.items():
            key_s = str(key)
            child_prefix = f"{prefix}.{key_s}" if prefix else key_s
            out.extend(flatten_session_vars(child, prefix=child_prefix))
        return out
    if isinstance(value, list):
        out: List[str] = []
        for idx, child in enumerate(value):
            child_prefix = f"{prefix}[{idx}]" if prefix else f"[{idx}]"
            out.extend(flatten_session_vars(child, prefix=child_prefix))
        return out
    label = prefix or "session"
    return [f"{label}={hide_long_value(value)}"]


def build_session_display(session_capture: Dict[str, Any]) -> str:
    if not isinstance(session_capture, dict) or not session_capture:
        return ""
    session_vars = session_capture.get("session_vars")
    lines = flatten_session_vars(session_vars, prefix="") if isinstance(session_vars, (dict, list)) else []
    if lines:
        return "\n".join(lines).strip()
    session_text = str(session_capture.get("session_text") or "").strip()
    if not session_text:
        return ""
    return "session_raw=" + hide_long_value(session_text)


def build_env_block(env: dict, *, mask_long_values: bool = False) -> str:
    if not isinstance(env, dict):
        return ""
    lines = []
    for k, v in env.items():
        if k is None:
            continue
        key = str(k).strip()
        if not key:
            continue
        val = "" if v is None else str(v)
        if mask_long_values:
            val = hide_long_value(val)
        lines.append(f"{key}={val}")
    return "\n".join(lines).strip()


def build_headers_block(headers: dict, *, mask_long_values: bool = False) -> str:
    if not isinstance(headers, dict):
        return ""
    lines = []
    for k, v in headers.items():
        if k is None:
            continue
        key = str(k).strip()
        if not key:
            continue
        val = "" if v is None else str(v)
        if mask_long_values:
            val = hide_long_value(val)
        lines.append(f"{key}: {val}")
    return "\n".join(lines).strip()


def collect_prompt_input_blocks(
    *,
    test_command_path: str = DEFAULT_TEST_COMMAND_PATH,
    url_path: str = DEFAULT_URL_PATH,
    session_capture_path: str = DEFAULT_SESSION_CAPTURE_PATH,
    hidden_env_keys: Optional[Set[str]] = None,
    base_inputs: Optional[Dict[str, Any]] = None,
) -> Dict[str, str]:
    resolved_test_command_path = resolve_prompt_input_path(test_command_path)
    resolved_url_path = resolve_prompt_input_path(url_path)
    env_lines: List[str] = []
    req_inputs: Dict[str, str] = {}
    if resolved_test_command_path and os.path.exists(resolved_test_command_path):
        env_lines, req_inputs = extract_test_command_fields(read_text_file(resolved_test_command_path))
    elif resolved_url_path and os.path.exists(resolved_url_path):
        req_inputs = extract_url_fields(read_text_file(resolved_url_path))
    filtered_env_lines = filter_env_lines(env_lines, hidden_keys=hidden_env_keys or set())
    env_block = "\n".join(mask_env_lines(filtered_env_lines)).strip()
    header_block = ""
    masked_req_inputs = mask_request_fields(req_inputs)
    cookie_block = masked_req_inputs.get("COOKIE") or ""
    get_block = masked_req_inputs.get("GET") or ""
    post_block = masked_req_inputs.get("POST") or ""
    seed_block = (req_inputs.get("SEED") or "").strip()
    if isinstance(base_inputs, dict):
        env_block = build_env_block(base_inputs.get("ENV") or {}, mask_long_values=True) or env_block
        header_block = build_headers_block(base_inputs.get("HEADERS") or {}, mask_long_values=True)
        merged_inputs = mask_request_fields({
            "COOKIE": base_inputs.get("COOKIE") or req_inputs.get("COOKIE") or "",
            "GET": base_inputs.get("GET") or req_inputs.get("GET") or "",
            "POST": base_inputs.get("POST") or req_inputs.get("POST") or "",
            "SEED": base_inputs.get("SEED") or req_inputs.get("SEED") or "",
        })
        cookie_block = merged_inputs.get("COOKIE") or ""
        get_block = merged_inputs.get("GET") or ""
        post_block = merged_inputs.get("POST") or ""
        seed_block = str(base_inputs.get("SEED") or req_inputs.get("SEED") or "").strip()
        if not env_block and env_lines:
            env_block = build_env_block(split_env_lines(filtered_env_lines), mask_long_values=True)
    session_block = build_session_display(load_session_capture(session_capture_path))
    return {
        "env_block": env_block,
        "header_block": header_block,
        "cookie_block": cookie_block,
        "get_block": get_block,
        "post_block": post_block,
        "seed_block": seed_block,
        "session_block": session_block,
    }


def append_standard_input_sections(
    lines: List[str],
    *,
    env_block: str,
    cookie_block: str,
    get_block: str,
    post_block: str,
    session_block: str,
    seed_block: str,
    input_value_mask_notice: str = INPUT_VALUE_MASK_NOTICE,
) -> None:
    flags = load_symbolic_seed_kind_flags()
    lines.append("Environment variables for this execution:")
    if env_block:
        lines.append(env_block)
    lines.append("")
    lines.append("Input for this execution:")
    lines.append(input_value_mask_notice)
    lines.append("COOKIE:" + str(cookie_block or ""))
    lines.append("GET:" + str(get_block or ""))
    lines.append("POST:" + str(post_block or ""))
    lines.append("")
    lines.append("SESSION:")
    if session_block:
        lines.append(session_block)
    if seed_block and (not cookie_block and not get_block and not post_block):
        lines.append("SEED:")
        lines.append(seed_block)
    disabled = [key for key in ("POST", "GET", "COOKIE", "SESSION", "ENV", "SQL", "FILE") if not bool(flags.get(key, True))]
    if disabled:
        lines.append("")
        lines.append("Additional constraint: The following types have been disabled in symex_config.json. Do not modify them, and do not output these fields in solutions: " + ", ".join(disabled))
    lines.append("")


def append_http_input_sections(
    lines: List[str],
    *,
    env_block: str,
    header_block: str,
    cookie_block: str,
    get_block: str,
    post_block: str,
    session_block: str,
    seed_block: str,
    input_value_mask_notice: str = INPUT_VALUE_MASK_NOTICE,
) -> None:
    lines.append("Environment variables for this execution:")
    lines.append(input_value_mask_notice)
    if env_block:
        lines.append(env_block)
    if header_block:
        lines.append("")
        lines.append("HTTP headers for this execution:")
        lines.append(header_block)
    if cookie_block or get_block or post_block:
        lines.append("")
        lines.append("HTTP inputs for this execution:")
        if cookie_block:
            lines.append("COOKIE:" + str(cookie_block or ""))
        if get_block:
            lines.append("GET:" + str(get_block or ""))
        if post_block:
            lines.append("POST:" + str(post_block or ""))
    if session_block:
        lines.append("")
        lines.append("SESSION for this execution:")
        lines.append(session_block)
    if seed_block:
        lines.append("")
        lines.append("Seed files used for this fuzzing execution:")
        lines.append(seed_block)
    lines.append("")

_DEFAULT_LLM_TAINT_TEMPLATE_TAIL = (
    ", and output the variable names, variable types, and line IDs in JSON format.\n"
    "The ID is the seq number at the beginning of each code line.\n"
    "This is an approximate backward data-flow slice for PHP. Noise is acceptable: when uncertain, include the item rather than omit it.\n"
    "Allowed type values: AST_VAR, AST_PROP, AST_DIM, AST_METHOD_CALL, AST_STATIC_CALL, AST_CALL. If the type is unclear, use \"unknown\".\n"
    "List all variables and function calls that have a data-flow relationship with {name}, i.e. values that flow into {name}:\n"
    "- assignments: A = B feeds {name} when {name} is assigned from A;\n"
    "- arguments and parameters: actual arguments feed formals, return values feed the call site;\n"
    "- aliases and copies, including $this->field and object fields carrying the same value;\n"
    "- superglobal reads: $_GET, $_POST, $_COOKIE, $_REQUEST, $_SERVER, $_FILES are user input.\n"
    "Do not report items whose value cannot flow into {name} (unrelated output, debug text, unassigned constants).\n"
    "The code block may be clipped from a larger program. Identifiers outside the block are unavailable; do not invent them.\n"
    "Lines beginning with # are annotations added by the framework (function ranges and call-site argument mapping); they are not source code.\n"
    "Return at most 40 items, ordered from the most direct influence to the most indirect.\n"
    "Each seq must be copied from the beginning of the line that contains the item; when several items share a line, use name to distinguish them.\n"
    "If no influencing item is found, return an empty array.\n"
    "Output only JSON, no Markdown or explanation.\n\n"
    "Code (each line format: seq + source line):\n"
    "{result_set}\n\n"
    "Output JSON format:\n"
    "{\"taints\":[{\"seq\":51529,\"type\":\"AST_VAR\",\"name\":\"negate\"}]}\n"
    "If nothing is found: {\"taints\":[]}\n"
)

DEFAULT_LLM_TAINT_TEMPLATE_VAR = (
    "You are a code analysis assistant. In the following code, identify "
    "all variables and function calls that could carry data into the {type} variable {name}"
    + _DEFAULT_LLM_TAINT_TEMPLATE_TAIL
)

DEFAULT_LLM_TAINT_TEMPLATE_FUNC = (
    "You are a code analysis assistant. In the following code, identify "
    "all variables and function calls that could carry data into the return value of the {type} function {name}"
    + _DEFAULT_LLM_TAINT_TEMPLATE_TAIL
)

DEFAULT_LLM_TAINT_TEMPLATE = DEFAULT_LLM_TAINT_TEMPLATE_VAR

def _name_with_this_alias(tt: str, name: str) -> str:
    t = (tt or '').strip()
    v = (name or '').strip()
    if not v or 'or' in v:
        return v
    if t not in ('AST_PROP', 'AST_METHOD_CALL'):
        return v
    if v.startswith('this->') or v.startswith('$this->'):
        return v
    if '->' not in v:
        return v
    tail = (v.split('->', 1)[1] or '').strip()
    if not tail:
        return v
    alt = f'this->{tail}'
    if alt == v:
        return v
    return f'{v} or {alt}'

def render_llm_taint_prompt(*, template: str, taint_type: str, taint_name: str, result_set: str) -> str:
    """Render the final prompt text for a given taint and its scoped code block."""
    tt = (taint_type or '').strip()
    use_default = (template is None) or (template in (DEFAULT_LLM_TAINT_TEMPLATE, DEFAULT_LLM_TAINT_TEMPLATE_VAR, DEFAULT_LLM_TAINT_TEMPLATE_FUNC))
    if use_default:
        t = DEFAULT_LLM_TAINT_TEMPLATE_FUNC if tt in ('AST_METHOD_CALL', 'AST_CALL') else DEFAULT_LLM_TAINT_TEMPLATE_VAR
    else:
        t = template
    if tt == 'AST_PROP':
            t += (
                "\nNote: The code block may contain expanded function scopes, marked with FUNCTION_SCOPE_START and FUNCTION_SCOPE_END."
                "\nWithin a function scope of a class method, $this refers to the current object itself: $this->x is equivalent to object->x."
            )
    name_for_prompt = _name_with_this_alias(tt, taint_name)
    prompt = (
        (t.replace('{type}', str(taint_type or ''))
          .replace('{name}', str(name_for_prompt or ''))
          .replace('{result_set}', str(result_set or '')))
    )
    try:
        return append_app_name_to_prompt(prompt, load_symex_app_config())
    except Exception:
        return append_app_name_to_prompt(prompt, {})


def _strip_app_prefix(p: str) -> str:
    """Strip leading `/app/` or `/` to match project-relative paths."""
    p = (p or '').strip()
    if p.startswith('/app/'):
        return p[5:]
    if p.startswith('/'):
        return p[1:]
    return p


def _parse_loc(loc: str):
    """Parse a `path:line` locator into `(normalized_path, line)`."""
    if not loc or ':' not in loc:
        return None
    p, ln_s = loc.rsplit(':', 1)
    try:
        ln = int(ln_s)
    except Exception:
        return None
    p = _strip_app_prefix(p).replace('\\', '/')
    return p, ln


def _load_trace_index_min_seqs(trace_index_path: str):
    """Load `(path,line)->min_seq` mapping from a `trace_index.json` file."""
    if not trace_index_path:
        return {}
    if not os.path.exists(trace_index_path):
        return {}
    with open(trace_index_path, 'r', encoding='utf-8', errors='replace') as f:
        try:
            obj = json.load(f)
        except Exception:
            return {}
    recs = obj.get('records') if isinstance(obj, dict) else obj
    if not isinstance(recs, list):
        return {}
    out = {}
    for r in recs:
        if not isinstance(r, dict):
            continue
        p = r.get('path')
        ln = r.get('line')
        if not p or ln is None:
            continue
        seqs = r.get('seqs') or []
        if not seqs:
            continue
        try:
            seq_min = min(int(x) for x in seqs)
        except Exception:
            continue
        try:
            k = (norm_trace_path(str(p)), int(ln))
        except Exception:
            continue
        cur = out.get(k)
        if cur is None or seq_min < cur:
            out[k] = seq_min
    return out


def _load_trace_index_path_case_map(trace_index_path: str):
    if not trace_index_path:
        return {}
    if not os.path.exists(trace_index_path):
        return {}
    with open(trace_index_path, 'r', encoding='utf-8', errors='replace') as f:
        try:
            obj = json.load(f)
        except Exception:
            return {}
    recs = obj.get('records') if isinstance(obj, dict) else obj
    if not isinstance(recs, list):
        return {}
    out = {}
    for r in recs:
        if not isinstance(r, dict):
            continue
        p = r.get('path')
        ln = r.get('line')
        if not p or ln is None:
            continue
        try:
            out[(norm_trace_path(str(p)), int(ln))] = str(p)
        except Exception:
            continue
    return out


def resolve_source_path(scope_root: str, src_path: str, windows_root: str = r'D:\files\witcher\app') -> str:
    """Resolve a source path from trace/CPG to a local filesystem path."""
    scope_root = (scope_root or '').strip()
    src_path = (src_path or '').strip()
    src_path = src_path.replace('\\', '/')
    if os.name == 'nt' and scope_root.startswith('/app'):
        suffix = scope_root[4:]
        suffix = _strip_app_prefix(suffix).replace('/', os.sep)
        scope_root = os.path.join(windows_root, suffix) if suffix else windows_root
    if os.name == 'nt' and src_path.startswith('/app/'):
        src_path = _strip_app_prefix(src_path)
    if src_path.startswith('/'):
        return src_path
    return os.path.join(scope_root, src_path.replace('/', os.sep))


def build_seqs_by_loc(trace_index_records):
    """Build `(path,line)->sorted unique seqs` mapping from trace index records."""
    out = {}
    for rec in trace_index_records or []:
        if not isinstance(rec, dict):
            continue
        p = rec.get('path')
        ln = rec.get('line')
        if not p or ln is None:
            continue
        try:
            k = (norm_trace_path(str(p)), int(ln))
        except Exception:
            continue
        buf = out.get(k)
        if buf is None:
            buf = []
            out[k] = buf
        for s in rec.get('seqs') or []:
            try:
                buf.append(int(s))
            except Exception:
                continue
    for k, buf in list(out.items()):
        if not buf:
            out.pop(k, None)
            continue
        buf.sort()
        uniq = []
        last = None
        for x in buf:
            if last is None or x != last:
                uniq.append(x)
                last = x
        out[k] = uniq
    return out


def build_seq_groups_by_loc(trace_index_records):
    """Build `(path,line)->seq groups` where each group is a contiguous trace record."""
    out = {}
    for rec in trace_index_records or []:
        if not isinstance(rec, dict):
            continue
        p = rec.get('path')
        ln = rec.get('line')
        if not p or ln is None:
            continue
        try:
            k = (norm_trace_path(str(p)), int(ln))
        except Exception:
            continue
        seqs = []
        for s in rec.get('seqs') or []:
            try:
                seqs.append(int(s))
            except Exception:
                continue
        if not seqs:
            continue
        seqs.sort()
        groups = out.get(k)
        if groups is None:
            groups = []
            out[k] = groups
        groups.append({'min': int(seqs[0]), 'max': int(seqs[-1]), 'seqs': seqs})
    for k, groups in list(out.items()):
        if not groups:
            out.pop(k, None)
            continue
        groups.sort(key=lambda g: (int(g.get('min') or 0), int(g.get('max') or 0)))
        out[k] = groups
    return out


def pick_seq_by_ref(groups, ref_seq: Optional[int], prefer: str = 'forward'):
    """Pick a representative seq from grouped seq ranges given a reference seq."""
    if not groups:
        return None
    if ref_seq is None:
        g0 = groups[0]
        return int(g0.get('min')) if g0 else None
    try:
        r = int(ref_seq)
    except Exception:
        g0 = groups[0]
        return int(g0.get('min')) if g0 else None
    if (prefer or '').strip() == 'backward':
        picked = None
        for g in groups:
            try:
                gmin = int(g.get('min'))
            except Exception:
                continue
            if gmin <= r:
                picked = g
                continue
            break
        return int(picked.get('min')) if picked else None
    for g in groups:
        try:
            gmin = int(g.get('min'))
        except Exception:
            continue
        if gmin >= r:
            return int(gmin)
    return None


def loc_to_path_line(loc):
    """Normalize a locator (dict or string) to `(path,line)` or return None."""
    if isinstance(loc, dict):
        p = loc.get('path')
        ln = loc.get('line')
        if p and ln is not None:
            try:
                return norm_trace_path(str(p)), int(ln)
            except Exception:
                pass
        loc2 = loc.get('loc')
        if isinstance(loc2, str) and loc2:
            pr = _parse_loc(loc2)
            if pr:
                return norm_trace_path(pr[0]), int(pr[1])
        return None
    if isinstance(loc, str):
        pr = _parse_loc(loc)
        if pr:
            return norm_trace_path(pr[0]), int(pr[1])
        return None
    return None


def ensure_seqs_by_loc(ctx):
    """Cache and return `(path,line)->seqs` mapping inside ctx."""
    if not isinstance(ctx, dict):
        return {}
    seqs_by_loc = ctx.get('_seqs_by_loc')
    if seqs_by_loc is None:
        seqs_by_loc = build_seqs_by_loc(ctx.get('trace_index_records') or [])
        ctx['_seqs_by_loc'] = seqs_by_loc
    return seqs_by_loc


def ensure_seq_groups_by_loc(ctx):
    """Cache and return `(path,line)->seq groups` mapping inside ctx."""
    if not isinstance(ctx, dict):
        return {}
    groups_by_loc = ctx.get('_seq_groups_by_loc')
    if groups_by_loc is None:
        groups_by_loc = build_seq_groups_by_loc(ctx.get('trace_index_records') or [])
        ctx['_seq_groups_by_loc'] = groups_by_loc
    return groups_by_loc


def _filter_prompt_locs(locs, ctx):
    if not locs or not isinstance(ctx, dict):
        return list(locs or [])
    try:
        from taint_handlers.handlers.helpers.ast_var_include import (
            _filter_define_locs_from_include,
            _filter_func_def_locs_from_include,
        )
    except Exception:
        return list(locs or [])
    recs = ctx.get('trace_index_records') or []
    nodes = ctx.get('nodes') or {}
    children_of = ctx.get('children_of') or {}
    parent_of = ctx.get('parent_of') or {}
    def _loc_key(x):
        if not x:
            return None
        if isinstance(x, dict):
            lk = (x.get('loc') or '').strip()
            if lk:
                return lk
            p = (x.get('path') or '').strip()
            ln = x.get('line')
            if p and ln is not None:
                try:
                    return f"{p}:{int(ln)}"
                except Exception:
                    return None
            return None
        if isinstance(x, str):
            return x
        return None
    loc_keys = []
    for x in locs or []:
        k = _loc_key(x)
        if k:
            loc_keys.append(k)
    if not loc_keys:
        return list(locs or [])
    loc_keys = _filter_func_def_locs_from_include(list(loc_keys), recs, nodes, ctx)
    loc_keys = _filter_define_locs_from_include(list(loc_keys), recs, nodes, children_of, parent_of, ctx)
    keep = set(loc_keys)
    if not keep:
        return []
    out = []
    for x in locs or []:
        k = _loc_key(x)
        if k and k in keep:
            out.append(x)
    return out


def _slice_region(seq, ref_seq, frames):
    """Classify a slice locator into a prompt region (S97).

    `seq < taint` records executed in an include frame are include-time
    globals; early records in the caller chain are call-site arguments; the
    taint frame body covers the rest of the innermost frame (before and after
    the taint); later records outside it are post-taint.
    """
    if frames is None or ref_seq is None or seq is None:
        return None
    try:
        from branch_selector.trace.trace_frames import innermost_frame

        ref = int(ref_seq)
        s = int(seq)
        inner = innermost_frame(frames, ref)
        own = innermost_frame(frames, s)
    except Exception:
        return None
    if inner is None or own is None:
        return 'globals' if s < ref else 'after'
    if own.get('id') == inner.get('id'):
        return 'body'
    if s < ref:
        if (own.get('kind') or '').strip() == 'include':
            return 'globals'
        return 'caller_args'
    cur = own
    guard = 0
    while cur is not None and guard < 256:
        if cur.get('id') == inner.get('id'):
            return 'body'
        parent = cur.get('parent')
        if parent is None or parent < 0:
            break
        try:
            cur = frames['frames'][int(parent)]
        except Exception:
            break
        guard += 1
    return 'after'


def _slice_section_header(name, frames=None, ref_seq=None, ann=None):
    """Header line for one prompt region (S97/SF1)."""
    if name == 'body':
        if isinstance(ann, dict) and ann.get('header'):
            return ann.get('header')
        label = 'FUNCTION BODY'
        try:
            from branch_selector.trace.trace_frames import innermost_frame

            fr = innermost_frame(frames, int(ref_seq)) if ref_seq is not None else None
            if fr:
                nm = (fr.get('func') or '').strip()
                if not nm and fr.get('site_path'):
                    nm = '%s:%s' % (fr.get('site_path'), fr.get('site_line'))
                if nm:
                    label = '%s - %s' % (label, nm)
        except Exception:
            pass
        return '## ' + label
    return {
        'globals': '## INCLUDE-TIME GLOBALS (before taint)',
        'caller_args': '## CALL SITE (caller arguments)',
        'after': '## AFTER TAINT (post-return)',
        'other': '## OTHER LOCATIONS',
    }.get(name, '## ' + str(name).upper())


def fold_slice_block_sections(block, limit_chars):
    """Fold low-priority sections of a rendered slice block to fit a budget (S98).

    Order: include-time globals, post-taint, caller arguments, then the taint
    frame body. Each folded section keeps its first and last lines so the taint
    line and the section boundaries survive.
    """
    if not block:
        return block
    try:
        limit = int(limit_chars)
    except Exception:
        return block
    if limit <= 0 or len(block) <= limit:
        return block
    groups = []
    for ln in block.splitlines():
        if ln.startswith('## '):
            groups.append([ln, []])
        elif groups:
            groups[-1][1].append(ln)
        else:
            groups.append(['', [ln]])

    def _size():
        n = 0
        for header, body in groups:
            n += len(header) + 1
            for ln in body:
                n += len(ln) + 1
        return n

    def _fold(body, keep):
        body[:] = [ln for ln in body if not (ln.startswith('... (') and 'lines omitted' in ln)]
        if len(body) <= keep * 2 + 1:
            return False
        omitted = len(body) - keep * 2
        body[:] = body[:keep] + ['... (%d lines omitted) ...' % omitted] + body[-keep:]
        return True

    def _join():
        out = []
        for header, body in groups:
            if header:
                out.append(header)
            out.extend(body)
        return '\n'.join(out)

    order = ('INCLUDE-TIME GLOBALS', 'AFTER TAINT', 'CALL SITE', 'CALLER ARGS', 'FUNCTION BODY')
    for keep in (3, 1):
        for key in order:
            for header, body in groups:
                if key in header and _fold(body, keep):
                    if _size() <= limit:
                        return _join()
    return _join()


def locs_to_seq_code_block(locs, ctx, *, prefer: str = 'forward'):
    """Convert a list of locators into a sorted `seq + source_line` code block string."""
    scope_root = (ctx.get('scope_root') if isinstance(ctx, dict) else None) or '/app'
    windows_root = (ctx.get('windows_root') if isinstance(ctx, dict) else None) or r'D:\files\witcher\app'
    ref_seq = (ctx.get('_llm_ref_seq') if isinstance(ctx, dict) else None)
    if ref_seq is None and isinstance(ctx, dict):
        ref_seq = ctx.get('input_seq')
    groups_by_loc = ensure_seq_groups_by_loc(ctx)
    preamble_locs = (ctx.get('_llm_scope_preamble_locs') if isinstance(ctx, dict) else None) or []
    preamble_locs = _filter_prompt_locs(preamble_locs, ctx)
    locs = _filter_prompt_locs(locs, ctx)
    starts = set()
    ends = set()
    if isinstance(ctx, dict):
        for m in ctx.get('_llm_scope_markers') or []:
            if not isinstance(m, dict):
                continue
            if (m.get('kind') or '').strip() != 'function_scope':
                continue
            st = m.get('start')
            ed = m.get('end')
            if isinstance(st, str) and st:
                starts.add(st)
            if isinstance(ed, str) and ed:
                ends.add(ed)

    preamble_set = set()
    preamble_lines = []
    pj = 0
    for loc in preamble_locs or []:
        if not loc:
            continue
        loc_key = loc.get('loc') if isinstance(loc, dict) else loc
        if not isinstance(loc_key, str):
            loc_key = None
        if not loc_key:
            pr = loc_to_path_line(loc)
            if pr:
                p0, ln0 = pr
                loc_key = f"{p0}:{int(ln0)}"
        if not loc_key or loc_key in preamble_set:
            continue
        pr = loc_to_path_line(loc)
        if not pr:
            continue
        p, ln = pr
        seq = None
        if isinstance(loc, dict) and loc.get('seq') is not None:
            try:
                seq = int(loc.get('seq'))
            except Exception:
                seq = None
        if seq is None:
            seq = pick_seq_by_ref(groups_by_loc.get((p, int(ln))) or [], ref_seq, prefer=prefer)
        if seq is None:
            continue
        fs = resolve_source_path(scope_root, p, windows_root=windows_root)
        code = _source_line_cached(fs, ln)
        if not code:
            continue
        if loc_key in starts:
            preamble_lines.append((int(seq), 0, pj, f"{seq} // FUNCTION_SCOPE_START"))
            pj += 1
        preamble_lines.append((int(seq), 1, pj, f"{seq} {code}"))
        pj += 1
        if loc_key in ends:
            preamble_lines.append((int(seq), 2, pj, f"{seq} // FUNCTION_SCOPE_END"))
            pj += 1
        preamble_set.add(loc_key)
    preamble_lines.sort(key=lambda x: (x[0], x[1], x[2]))
    preamble_out = [s for _, _, _, s in preamble_lines]

    frames = None
    if isinstance(ctx, dict):
        try:
            from branch_selector.trace.trace_frames import get_trace_frames

            tp = (ctx.get('trace_path') or '').strip()
            frames = get_trace_frames(tp) if tp else None
        except Exception:
            frames = None
    ann = None
    try:
        if isinstance(ctx, dict) and frames is not None and ref_seq is not None:
            from branch_selector.trace.trace_frames import innermost_frame
            from llm_utils.slice_func_meta import function_annotations

            ref_fr = innermost_frame(frames, int(ref_seq))
            ann = function_annotations(ctx, ref_fr)
    except Exception:
        ann = None
    runtime_by_loc: Dict[str, List[str]] = {}
    if isinstance(ctx, dict):
        tp = (ctx.get('trace_path') or '').strip()
        if tp:
            try:
                runtime_by_loc = _runtime_values_by_loc(tp)
            except Exception:
                runtime_by_loc = {}
    buckets = {'globals': [], 'caller_args': [], 'body': [], 'after': [], 'other': []}
    j = 0
    seen_loc = set()
    for loc in locs or []:
        if not loc:
            continue
        loc_key = loc.get('loc') if isinstance(loc, dict) else loc
        if not isinstance(loc_key, str):
            loc_key = None
        if not loc_key:
            pr = loc_to_path_line(loc)
            if pr:
                p0, ln0 = pr
                loc_key = f"{p0}:{int(ln0)}"
        if not loc_key or loc_key in preamble_set or loc_key in seen_loc:
            continue
        seen_loc.add(loc_key)
        pr = loc_to_path_line(loc)
        if not pr:
            continue
        p, ln = pr
        seq = None
        if isinstance(loc, dict) and loc.get('seq') is not None:
            try:
                seq = int(loc.get('seq'))
            except Exception:
                seq = None
        if seq is None:
            seq = pick_seq_by_ref(groups_by_loc.get((p, int(ln))) or [], ref_seq, prefer=prefer)
        if seq is None:
            continue
        fs = resolve_source_path(scope_root, p, windows_root=windows_root)
        code = _source_line_cached(fs, ln)
        if not code:
            continue
        region = _slice_region(seq, ref_seq, frames) or 'other'
        bucket = buckets.get(region)
        if bucket is None:
            bucket = buckets['other']
        if loc_key in starts:
            bucket.append((int(seq), 0, j, f"{seq} // FUNCTION_SCOPE_START"))
            j += 1
        bucket.append((int(seq), 1, j, f"{seq} {code}"))
        j += 1
        loc_fs = f"{os.path.normpath(fs)}:{int(ln)}"
        group_seqs: Set[int] = set()
        try:
            for g in groups_by_loc.get((norm_trace_path(p), int(ln))) or []:
                if int(g.get('min', -1)) <= int(seq) <= int(g.get('max', -1)):
                    group_seqs = {int(x) for x in (g.get('seqs') or [])}
                    break
        except Exception:
            group_seqs = set()
        for rseq, cmt in runtime_by_loc.get(loc_fs, []) or []:
            try:
                rseq_i = int(rseq)
                if group_seqs and rseq_i not in group_seqs:
                    continue
                if not group_seqs and rseq_i != int(seq):
                    continue
            except Exception:
                continue
            bucket.append((int(seq), 1, j, f"{seq} {cmt}"))
            j += 1
        if loc_key in ends:
            bucket.append((int(seq), 2, j, f"{seq} // FUNCTION_SCOPE_END"))
            j += 1
    rest = []
    for name in ('globals', 'caller_args', 'body', 'after', 'other'):
        rows = buckets.get(name) or []
        has_ann_lines = (
            name == 'caller_args'
            and isinstance(ann, dict)
            and bool(ann.get('arg_lines'))
        )
        if not rows and not has_ann_lines:
            continue
        rows.sort(key=lambda x: (x[0], x[1], x[2]))
        rest.append(_slice_section_header(name, frames, ref_seq, ann))
        if name == 'body' and isinstance(ann, dict):
            rest.extend(ann.get('body_prelude') or [])
        if name == 'caller_args' and isinstance(ann, dict):
            rest.extend(ann.get('arg_lines') or [])
        rest.extend([s for _, _, _, s in rows])
        if name == 'body' and isinstance(ann, dict) and ann.get('end_line'):
            rest.append(ann.get('end_line'))
    if preamble_out and rest:
        lines = ['## INCLUDE-TIME GLOBALS (taint scope preamble)'] + list(preamble_out) + [''] + rest
    elif preamble_out:
        lines = ['## INCLUDE-TIME GLOBALS (taint scope preamble)'] + list(preamble_out)
    else:
        lines = rest
    return '\n'.join(_cap_slice_lines(lines))


def locs_to_scope_seqs(locs, ctx, *, ref_seq: Optional[int], prefer: str = 'forward'):
    """Convert locators into a sorted unique list of representative seqs."""
    groups_by_loc = ensure_seq_groups_by_loc(ctx)
    out = []
    seen = set()
    for loc in locs or []:
        if isinstance(loc, dict) and loc.get('seq') is not None:
            try:
                seq = int(loc.get('seq'))
            except Exception:
                seq = None
            if seq is None:
                continue
            if seq in seen:
                continue
            seen.add(seq)
            out.append(int(seq))
            continue
        pr = loc_to_path_line(loc)
        if not pr:
            continue
        p, ln = pr
        seq = pick_seq_by_ref(groups_by_loc.get((p, int(ln))) or [], ref_seq, prefer=prefer)
        if seq is None:
            continue
        if seq in seen:
            continue
        seen.add(seq)
        out.append(int(seq))
    out.sort()
    return out


# Summary: Dedupe LLM scope requests by skipping scopes already covered by prior calls.
def should_skip_llm_scope(scope_seqs, ctx, *, dedupe_key: Optional[str] = None) -> bool:
    """Return True if a given scope has already been processed for LLM calls."""
    if not isinstance(ctx, dict):
        return False
    lg = ctx.get('logger')
    cur = []
    for x in scope_seqs or []:
        try:
            cur.append(int(x))
        except Exception:
            continue
    if not cur:
        if lg is not None and ctx.get('llm_scope_debug'):
            try:
                lg.debug('llm_scope_dedupe_empty_scope_seqs')
            except Exception:
                pass
        return False
    cur_set = frozenset(cur)
    dk = (dedupe_key or '').strip() or None
    history = ctx.setdefault('_llm_scope_history', [])
    for i, prev in enumerate(history or []):
        try:
            prev_key = None
            prev_set = None
            if isinstance(prev, dict):
                prev_key = (prev.get('key') or '').strip() or None
                prev_set = prev.get('scope')
            else:
                prev_set = prev
            if prev_set is None:
                continue
            if dk is not None and prev_key is not None and dk != prev_key:
                continue
            # if cur_set.issubset(set(prev_set)):
            #     if lg is not None and ctx.get('llm_scope_debug'):
            #         try:
            #             cur_sorted = sorted(cur_set)
            #             prev_sorted = sorted(set(prev_set))
            #             lg.debug(
            #                 'llm_scope_dedupe_skip',
            #                 cur_len=len(cur_set),
            #                 prev_len=len(set(prev_set)),
            #                 prev_index=i,
            #                 cur_preview=cur_sorted[:12],
            #                 prev_preview=prev_sorted[:12],
            #             )
            #         except Exception:
            #             pass
            #     return True
        except Exception:
            continue
    if history:
        pruned = []
        for prev in history:
            try:
                if isinstance(prev, dict):
                    prev_key = (prev.get('key') or '').strip() or None
                    prev_scope = prev.get('scope')
                    if prev_scope is None:
                        pruned.append(prev)
                        continue
                    if dk is not None and prev_key is not None and dk != prev_key:
                        pruned.append(prev)
                        continue
                    if set(prev_scope).issubset(cur_set):
                        continue
                    pruned.append(prev)
                    continue
                if set(prev).issubset(cur_set):
                    continue
            except Exception:
                pruned.append(prev)
                continue
            pruned.append(prev)
        history[:] = pruned
    history.append({'key': dk, 'scope': cur_set} if dk is not None else cur_set)
    if lg is not None and ctx.get('llm_scope_debug'):
        try:
            lg.debug(
                'llm_scope_dedupe_check',
                cur_len=len(cur_set),
                history_len=len(history),
                cur_preview=sorted(cur_set)[:12],
            )
        except Exception:
            pass
    return False


_SOURCE_LINE_CACHE = {}


def _read_source_line_cached(fs_path, ln):
    """Return the 1-based source line at ``fs_path`` or None when it cannot be read."""
    lines = _SOURCE_LINE_CACHE.get(fs_path)
    if lines is None:
        try:
            with open(fs_path, 'r', encoding='utf-8', errors='replace') as f:
                lines = f.read().splitlines()
        except Exception:
            lines = []
        if len(_SOURCE_LINE_CACHE) > 64:
            _SOURCE_LINE_CACHE.clear()
        _SOURCE_LINE_CACHE[fs_path] = lines
    try:
        i = int(ln)
    except Exception:
        return None
    if lines and 1 <= i <= len(lines):
        return lines[i - 1].rstrip('\r')
    return None


def map_result_set_to_source_lines(scope_root: str, result_set, trace_index_path: str = os.path.join("tmp", "trace_index.json"), windows_root: str = r'D:\files\witcher\app'):
    """Map a result-set of locators to `{seq,path,line,code}` entries with source lines."""
    min_seqs = _load_trace_index_min_seqs(trace_index_path)
    path_case_map = _load_trace_index_path_case_map(trace_index_path)
    file_case_map = {}
    for k, v in (path_case_map or {}).items():
        try:
            p0 = (k[0] if isinstance(k, tuple) and len(k) >= 1 else "") or ""
            lk = str(p0).lower()
        except Exception:
            lk = ""
        if lk and lk not in file_case_map and isinstance(v, str) and v:
            file_case_map[lk] = v
    out = []
    seen_seqs = set()
    for it in result_set or []:
        if isinstance(it, dict):
            p = it.get('path')
            ln = it.get('line')
            seq = it.get('seq')
            if (not p or ln is None) and it.get('loc'):
                pr = _parse_loc(it.get('loc'))
                if pr:
                    p, ln = pr
            if not p or ln is None:
                continue
            try:
                ln_i = int(ln)
            except Exception:
                continue
            p_norm = norm_trace_path(str(p))
            k = (p_norm, int(ln_i))
            k2 = (str(p_norm).lower(), int(ln_i))
            seq_min = min_seqs.get(k)
            if seq_min is None:
                seq_min = min_seqs.get(k2)
            if seq is None and seq_min is not None:
                seq = seq_min
            if seq is not None:
                try:
                    seq_i = int(seq)
                except Exception:
                    seq_i = None
                if seq_i is not None:
                    if seq_i in seen_seqs:
                        continue
                    seen_seqs.add(seq_i)
                    seq = int(seq_i)
            p_case = path_case_map.get(k) or path_case_map.get(k2) or file_case_map.get(str(p_norm).lower()) or p
            fs_path = resolve_source_path(scope_root, p_case, windows_root=windows_root)
            code = _read_source_line_cached(fs_path, ln_i)
            if code is None:
                alt = file_case_map.get(str(p_norm).lower())
                if alt and alt != p_case:
                    try:
                        fs_path2 = resolve_source_path(scope_root, alt, windows_root=windows_root)
                        code2 = _read_source_line_cached(fs_path2, ln_i)
                        if code2 is not None:
                            code = code2
                            p_case = alt
                    except Exception:
                        pass
            if code is None or not code.strip():
                # A loc beyond EOF or with no source text carries no context for
                # the model; skip it instead of emitting `<SOURCE_NOT_FOUND>`.
                continue
            out.append({'seq': seq, 'path': p_case, 'line': int(ln_i), 'code': code})
            continue
        if isinstance(it, str):
            pr = _parse_loc(it)
            if not pr:
                continue
            p, ln = pr
            try:
                ln_i = int(ln)
            except Exception:
                continue
            p_norm = norm_trace_path(str(p))
            k = (p_norm, int(ln_i))
            k2 = (str(p_norm).lower(), int(ln_i))
            seq = min_seqs.get(k)
            if seq is None:
                seq = min_seqs.get(k2)
            if seq is not None:
                try:
                    seq_i = int(seq)
                except Exception:
                    seq_i = None
                if seq_i is not None:
                    if seq_i in seen_seqs:
                        continue
                    seen_seqs.add(seq_i)
                    seq = int(seq_i)
            p_case = path_case_map.get(k) or path_case_map.get(k2) or file_case_map.get(str(p_norm).lower()) or p
            fs_path = resolve_source_path(scope_root, p_case, windows_root=windows_root)
            code = _read_source_line_cached(fs_path, ln_i)
            if code is None:
                alt = file_case_map.get(str(p_norm).lower())
                if alt and alt != p_case:
                    try:
                        fs_path2 = resolve_source_path(scope_root, alt, windows_root=windows_root)
                        code2 = _read_source_line_cached(fs_path2, ln_i)
                        if code2 is not None:
                            code = code2
                            p_case = alt
                    except Exception:
                        pass
            if code is None or not code.strip():
                continue
            out.append({'seq': seq, 'path': p_case, 'line': int(ln_i), 'code': code})
    return out


def generate_taint_prompt(result_set_or_path, scope_root: str, base_prompt: str = '', trace_index_path: str = os.path.join("tmp", "trace_index.json"), windows_root: str = r'D:\files\witcher\app', taint_sources=None) -> str:
    """Build a plain-text prompt from taint sources and `seq + code` source lines."""
    rs = None
    ts = taint_sources
    if isinstance(result_set_or_path, str) and os.path.exists(result_set_or_path):
        with open(result_set_or_path, 'r', encoding='utf-8', errors='replace') as f:
            obj = json.load(f)
        if isinstance(obj, dict):
            rs = obj.get('result_set')
            if ts is None:
                ts = obj.get('taint_sources') or obj.get('taints')
    else:
        rs = result_set_or_path
    lines = map_result_set_to_source_lines(scope_root, rs or [], trace_index_path=trace_index_path, windows_root=windows_root)
    chunks = [base_prompt] if base_prompt else []
    for it in ts or []:
        if isinstance(it, str):
            s = it.strip()
            if s:
                chunks.append(s)
            continue
        if isinstance(it, dict):
            tt = (it.get('type') or '').strip()
            src = (it.get('source') or it.get('name') or '').strip()
            if tt and src:
                chunks.append(f"{tt} {src}")
    for it in lines:
        seq = it.get('seq')
        if seq is None:
            continue
        code = (it.get('code') or '').strip()
        chunks.append(f"{seq} {code}".rstrip())
    return '\n'.join(x for x in chunks if x is not None)


def generate_llm_taint_prompt_from_result_set(
    *,
    taint_type: str,
    taint_name: str,
    result_set_or_path,
    scope_root: str,
    template: Optional[str] = None,
    trace_index_path: str = os.path.join("tmp", "trace_index.json"),
    windows_root: str = r'D:\files\witcher\app',
) -> str:
    """Generate an LLM prompt for one taint using a scoped result-set as context."""
    body = generate_taint_prompt(
        result_set_or_path,
        scope_root=scope_root,
        base_prompt='',
        trace_index_path=trace_index_path,
        windows_root=windows_root,
        taint_sources=None,
    )
    return render_llm_taint_prompt(
        template=(template or DEFAULT_LLM_TAINT_TEMPLATE),
        taint_type=taint_type,
        taint_name=taint_name,
        result_set=body,
    )

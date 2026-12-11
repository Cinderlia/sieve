"""
Build the branch-selection prompt text and format per-seq code sections.
"""

import os
import re
import sys
from typing import Dict, Iterable, List, Optional

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from common.app_config import append_app_name_to_prompt, load_symex_app_config
from common.logger import Logger

_NESTED_BRANCH_RE = re.compile(r"^(if|elseif|else|switch|case|default)\b", re.IGNORECASE)

BASE_PROMPT = """You are a penetration testing expert specializing in attack surface analysis, tasked with identifying all possible branch paths that could be controlled by the user.
Your goal is to maximize the coverage of symbolic execution as much as possible, discovering as many potential attack vectors as possible.

Only select the if or switch statements with numbers preceding them, and show the variables' sources below the if statement.
Different if or switch case statements are separated by "==="".

For each if or switch case statement, decide whether to select it based on the statement itself and the variable source provided.

Guiding principle: It is better to make a false positive than to miss a potentially exploitable branch.

Explicit rules:
1. [MUST SELECT] If the variable in the branch statement may originate directly or indirectly from user input (GET, POST, COOKIE, HTTP headers, etc.)
2. [MUST SELECT] If the variable in the branch statement may originate from environment variables (e.g., getenv).
3. [MUST SELECT] If the variable in the branch statement may originate from SESSION file storage.
4. [MUST SELECT] If the variable in the branch statement may originate from database query results.
5. [MUST SELECT] If the variable in the branch statement may originate from user-uploaded files or read file paths controlled by the user.
6. [DO NOT SELECT] If the variable most likely originates from local files or hardcoded configuration.
7. [DO NOT SELECT] If the variable most likely originates from database connection (excluding query results).
8. [DO NOT SELECT] If the variable is a system environment check (PHP version, SQL version, system version, etc.) or a server environment check (e.g., Apache, Nginx, etc.).
9. [DO NOT SELECT] If the variable is a local file existence check.
10. [DO NOT SELECT] If the variable is a database connection test or component functionality verification.
11. [DO NOT SELECT] If the variable is a constant definition.
12. [DO NOT SELECT] If the variable is an environment variable definition.
13. [DO NOT SELECT] If the variable is a class, function, or method definition.
14. [SHOULD SELECT] For variables that are uncertain about their source, prioritize whether they might originate from GET, POST, COOKIE, SESSION, environment variables, database query results, or user-controllable files.
15. [SHOULD SELECT] If the variable name or usage pattern suggests it may be user input (e.g., $input, $param, $data), select the branch.
16. [SHOULD SELECT] For business data variables, it is generally assumed that they may originate from user input.
17. [SHOULD SELECT FIRST] A branch whose condition comes from external input and whose body directly reaches a security-sensitive operation (SQL query execution, echoing user-controlled data, file read/write, command execution, including a user-controlled path) is a high-value entry; prefer it over branches that only manage state such as login/session bookkeeping.
18. [SHOULD SELECT FIRST] A request dispatch branch (e.g., "if (isset(<input>))" or a switch on a request parameter) that decides whether the following processing code runs at all is an entry branch; prefer it over branches that only select a configuration variant.

If the explicit rules do not cover all possible scenarios, please select any branch that is likely to be influenced by external inputs.

Output Format:
Only output a JSON array containing the numbers of the selected if or switch case statements. If no branch is selected, return an empty array.
Example: [123, 456, 789]
Do not output any other content. """


def build_prompt(*, sections: Iterable[dict], separator: str, base_prompt: Optional[str] = None, logger: Optional[Logger] = None) -> str:
    chunks = []
    count = 0
    prompt_text = (base_prompt or "").strip()
    if not prompt_text:
        prompt_text = BASE_PROMPT.strip()
    try:
        prompt_text = append_app_name_to_prompt(prompt_text, load_symex_app_config())
    except Exception:
        prompt_text = append_app_name_to_prompt(prompt_text, {})
    chunks.append(prompt_text)
    for sec in sections or []:
        seq = sec.get("seq")
        code = sec.get("code") or ""
        if seq is None:
            continue
        body = f"{code}".rstrip()
        chunks.append(body)
        count += 1
    out = f"\n{separator}\n".join(chunks)
    if logger is not None:
        logger.debug("prompt_built", sections=count, chars=len(out))
    return out


# Summary: Collapse mapped source lines into a compact, optionally marked prompt section for one seq.
def format_section(seq: int, lines: List[Dict], mark_seqs: Optional[Iterable[int]] = None, logger: Optional[Logger] = None) -> Dict:
    mark_set = set()
    mark_order = []
    for ms in mark_seqs or []:
        try:
            msi = int(ms)
        except Exception:
            continue
        if msi not in mark_set:
            mark_set.add(msi)
            mark_order.append(msi)
    by_seq = {}
    case_entries = []
    normal = []
    seen_case = set()
    for it in lines or []:
        if not isinstance(it, dict):
            continue
        if it.get("kind") == "switch_case":
            code = (it.get("code") or "").strip()
            if not code:
                continue
            key = (code, it.get("seq"))
            if key in seen_case:
                continue
            seen_case.add(key)
            case_entries.append(it)
            continue
        normal.append(it)
        try:
            si = int(it.get("seq")) if it.get("seq") is not None else None
        except Exception:
            si = None
        if si is not None and si in mark_set:
            by_seq.setdefault(si, it)

    def _key(it: dict):
        p = it.get("path")
        ln = it.get("line")
        if p and ln is not None:
            return (str(p), int(ln))
        return ("__code__", (it.get("code") or "").strip())

    ordered = []
    seen_keys = set()
    for msi in mark_order:
        it = by_seq.get(msi)
        if it is None:
            continue
        key = _key(it)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        ordered.append(it)
    for it in normal:
        key = _key(it)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        ordered.append(it)

    code_lines = []
    for msi in mark_order:
        it = by_seq.get(msi)
        if it is not None and it.get("path"):
            code_lines.append("# branch %s:%s (seq %d)" % (it.get("path"), it.get("line"), msi))
        else:
            code_lines.append("# branch (seq %d)" % msi)
    for it in case_entries:
        code = (it.get("code") or "").strip()
        if re.match(r"^(case\b|default\b)", code, re.IGNORECASE):
            code_lines.append("# " + code)
        else:
            code_lines.append("# case: " + code)
    guard_header = False
    for it in ordered:
        code = (it.get("code") or "").strip()
        if not code:
            continue
        if it.get("guard") and not guard_header:
            code_lines.append("# guard (conditional body)")
            guard_header = True
        try:
            si = int(it.get("seq")) if it.get("seq") is not None else None
        except Exception:
            si = None
        if si is not None and si in mark_set:
            code_lines.append(f"{si} {code}".rstrip())
        elif _NESTED_BRANCH_RE.match(code):
            code_lines.append(f"# nested: {code}".rstrip())
        else:
            code_lines.append(f"{code}".rstrip())
    marked = [msi for msi in mark_order]
    out = {"seq": int(seq), "code": "\n".join(code_lines), "mark_seqs": marked}
    if logger is not None:
        logger.debug("section_formatted", seq=int(seq), lines=len(code_lines))
    return out

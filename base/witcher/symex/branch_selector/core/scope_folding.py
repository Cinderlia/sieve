"""
Utilities for folding adjacent prompt sections when one scope is a subset of another.
"""

from typing import Dict, Iterable, List, Optional, Tuple


def is_subset_scope(a_scope_seqs: Iterable[int], b_scope_seqs: Iterable[int]) -> bool:
    a_set = set()
    for x in a_scope_seqs or []:
        try:
            a_set.add(int(x))
        except Exception:
            continue
    if not a_set:
        return True
    b_set = set()
    for x in b_scope_seqs or []:
        try:
            b_set.add(int(x))
        except Exception:
            continue
    if not b_set:
        return False
    return a_set.issubset(b_set)


def _ensure_int_list(xs) -> List[int]:
    out = []
    for x in xs or []:
        try:
            out.append(int(x))
        except Exception:
            continue
    return out


def section_block_signature(item: Optional[Dict]) -> Optional[Tuple[str, ...]]:
    if not isinstance(item, dict):
        return None
    code = item.get("code")
    if isinstance(code, str) and code.strip():
        lines = []
        for raw in code.splitlines():
            s = (raw or "").rstrip()
            if not s:
                continue
            head, sep, tail = s.partition(" ")
            try:
                int(head)
            except Exception:
                lines.append(s)
                continue
            if sep:
                lines.append(tail.rstrip())
            else:
                lines.append("")
        return tuple(lines) if lines else None
    lines = item.get("lines")
    if not isinstance(lines, list):
        return None
    out = []
    for it in lines:
        if not isinstance(it, dict):
            continue
        out.append(((it.get("code") or "").strip()))
    return tuple(out) if out else None


class ScopeSubsetFolder:
    def __init__(self):
        self._pending = None

    def push(self, item: Optional[Dict]) -> List[Dict]:
        if item is None:
            return []
        if self._pending is None:
            self._pending = item
            return []
        cur = self._pending
        nxt = item
        if is_subset_scope(cur.get('scope_seqs') or [], nxt.get('scope_seqs') or []):
            marks = set(_ensure_int_list(nxt.get('mark_seqs') or [nxt.get('seq')]))
            try:
                marks.add(int(cur.get('seq')))
            except Exception:
                pass
            nxt['mark_seqs'] = sorted(marks)
            try:
                union = set(_ensure_int_list(cur.get('scope_seqs') or []))
                union.update(_ensure_int_list(nxt.get('scope_seqs') or []))
                if union:
                    nxt['scope_seqs'] = sorted(union)
            except Exception:
                pass
            merged_lines = []
            seen = set()
            for it in list(cur.get('lines') or []) + list(nxt.get('lines') or []):
                if not isinstance(it, dict):
                    continue
                key = (it.get('path'), it.get('line'), it.get('seq'))
                if key in seen:
                    continue
                seen.add(key)
                merged_lines.append(it)
            merged = False
            if merged_lines:
                try:
                    from branch_selector.prompt.prompt_builder import format_section
                    rendered = format_section(int(nxt.get('seq') or 0), merged_lines, nxt.get('mark_seqs'))
                    nxt['lines'] = merged_lines
                    nxt['code'] = rendered.get('code') or nxt.get('code')
                    merged = True
                except Exception:
                    merged = False
            if not merged:
                cur_code = (cur.get('code') or '').rstrip()
                nxt_code = (nxt.get('code') or '').lstrip()
                if cur_code and nxt_code and cur_code != nxt_code:
                    nxt['code'] = cur_code + "\n" + nxt_code
                elif cur_code and not nxt_code:
                    nxt['code'] = cur_code
            self._pending = nxt
            return []
        self._pending = nxt
        return [cur]

    def flush(self) -> List[Dict]:
        if self._pending is None:
            return []
        out = [self._pending]
        self._pending = None
        return out


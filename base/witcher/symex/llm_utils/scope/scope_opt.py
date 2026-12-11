"""
Scope-selection optimizations for LLM prompting (scope dedupe, parent-child scope relations, merging).
"""
from typing import FrozenSet, Iterable, List, Optional, Tuple


def scope_seqs_from_scope_locs(*, scope_locs: list, ctx: dict, ref_seq: Optional[int], prefer: str) -> FrozenSet[int]:
    if not isinstance(ctx, dict):
        return frozenset()
    try:
        from llm_utils.prompts.prompt_utils import locs_to_scope_seqs
    except Exception:
        locs_to_scope_seqs = None
    if locs_to_scope_seqs is None:
        return frozenset()
    seqs = locs_to_scope_seqs(scope_locs or [], ctx, ref_seq=ref_seq, prefer=prefer)
    out = set()
    for s in seqs or []:
        try:
            out.add(int(s))
        except Exception:
            continue
    return frozenset(out)


def should_skip_llm_for_child_scope(*, ctx: dict, taint_key: Tuple[int, int], scope_seqs: Iterable[int]) -> bool:
    if not isinstance(ctx, dict):
        return False
    if not isinstance(taint_key, tuple) or len(taint_key) != 2:
        return False
    try:
        tid = int(taint_key[0])
        tseq = int(taint_key[1])
    except Exception:
        return False
    parent = (ctx.get('_llm_parent_prompt_scope_by_taint') or {}).get((tid, tseq))
    if not parent:
        return False
    cur = set()
    for x in scope_seqs or []:
        try:
            cur.add(int(x))
        except Exception:
            continue
    if not cur:
        return False
    try:
        return cur.issubset(set(parent))
    except Exception:
        return False


def record_parent_scope_for_enqueued_taint(*, ctx: dict, taint_key: Tuple[int, int], parent_scope: Iterable[int]) -> None:
    if not isinstance(ctx, dict):
        return
    if not isinstance(taint_key, tuple) or len(taint_key) != 2:
        return
    try:
        tid = int(taint_key[0])
        tseq = int(taint_key[1])
    except Exception:
        return
    parent_set = set()
    for x in parent_scope or []:
        try:
            parent_set.add(int(x))
        except Exception:
            continue
    if not parent_set:
        return
    m = ctx.setdefault('_llm_parent_prompt_scope_by_taint', {})
    prev = m.get((tid, tseq))
    if prev:
        try:
            prev_set = set(prev)
        except Exception:
            prev_set = set()
        if prev_set:
            if parent_set.issubset(prev_set):
                return
            if prev_set.issubset(parent_set):
                m[(tid, tseq)] = frozenset(parent_set)
                return
            m[(tid, tseq)] = frozenset(prev_set.union(parent_set))
            return
    m[(tid, tseq)] = frozenset(parent_set)


def merge_round_metas_by_scope(metas: List[dict]) -> List[dict]:
    """Merge LLM round metadata when one scope is a subset of another to reduce calls."""
    groups: List[dict] = []
    for meta in metas or []:
        if not isinstance(meta, dict):
            continue
        cur_scope = meta.get('scope_only_seqs')
        if not cur_scope:
            groups.append({'rep': meta, 'members': [meta]})
            continue
        try:
            cur_set = set(cur_scope)
        except Exception:
            cur_set = set()
        if not cur_set:
            groups.append({'rep': meta, 'members': [meta]})
            continue

        merged_into_existing = False
        for g in groups:
            rep = g.get('rep') or {}
            rep_scope = rep.get('scope_only_seqs')
            try:
                rep_set = set(rep_scope) if rep_scope else set()
            except Exception:
                rep_set = set()
            if rep_set and cur_set.issubset(rep_set):
                (g.get('members') or []).append(meta)
                merged_into_existing = True
                break
        if merged_into_existing:
            continue

        new_group = {'rep': meta, 'members': [meta]}
        kept_groups = []
        for g in groups:
            rep = g.get('rep') or {}
            rep_scope = rep.get('scope_only_seqs')
            try:
                rep_set = set(rep_scope) if rep_scope else set()
            except Exception:
                rep_set = set()
            if rep_set and rep_set.issubset(cur_set):
                new_group['members'].extend(list(g.get('members') or []))
            else:
                kept_groups.append(g)
        groups = kept_groups
        groups.append(new_group)

    out = []
    for g in groups:
        rep = g.get('rep')
        members = [m for m in (g.get('members') or []) if isinstance(m, dict)]
        if not isinstance(rep, dict):
            continue
        if len(members) <= 1:
            out.append(rep)
            continue
        merged = dict(rep)
        merged['merged_members'] = [
            {
                'tid': m.get('tid'),
                'tseq': m.get('tseq'),
                'tt': m.get('tt'),
                'nm': m.get('nm'),
            }
            for m in members
        ]
        if not isinstance(merged.get('call_param_arg_info'), dict):
            for m in members:
                info = m.get('call_param_arg_info')
                if isinstance(info, dict):
                    merged['call_param_arg_info'] = info
                    break
        out.append(merged)
    return out


def _taint_list_lines(members: List[dict]) -> List[str]:
    out = []
    for idx, m in enumerate(members or [], start=1):
        if not isinstance(m, dict):
            continue
        tt = (m.get('tt') or '').strip()
        nm = (m.get('nm') or '').strip()
        if not tt or not nm:
            continue
        out.append(f"TAINT {idx}: {tt} {nm}")
    return out


_MERGED_TAIL = (
    "\nThis is an approximate backward data-flow slice for PHP, merged around several taints. Noise is acceptable: when uncertain, include the item rather than omit it.\n"
    "Allowed type values: AST_VAR, AST_PROP, AST_DIM, AST_METHOD_CALL, AST_STATIC_CALL, AST_CALL. If the type is unclear, use \"unknown\".\n"
    "For every TAINT listed above, list variables and function calls that have a data-flow relationship with it (values that flow into it):\n"
    "- assignments: A = B feeds the taint when the taint is assigned from A;\n"
    "- arguments and parameters: actual arguments feed formals, return values feed the call site;\n"
    "- aliases and copies, including $this->field and object fields carrying the same value;\n"
    "- superglobal reads: $_GET, $_POST, $_COOKIE, $_REQUEST, $_SERVER, $_FILES are user input.\n"
    "Tag each item with \"for_taint\": the 1-based TAINT number it belongs to. If one item affects several taints, emit it once per taint.\n"
    "Do not report items whose value cannot flow into any listed taint.\n"
    "The code block may be clipped from a larger program. Identifiers outside the block are unavailable; do not invent them.\n"
    "Return at most 40 items in total, ordered from the most direct influence to the most indirect.\n"
    "Each seq must be copied from the beginning of the line that contains the item.\n"
    "If nothing is found, return an empty array.\n"
    "Output only JSON, no Markdown or explanation.\n\n"
    "Code (each line format: seq + source line):\n"
    "{result_set}\n\n"
    "Output JSON format:\n"
    "{\"taints\":[{\"for_taint\":1,\"seq\":51529,\"type\":\"AST_VAR\",\"name\":\"negate\"}]}\n"
    "If nothing is found: {\"taints\":[]}\n"
)


def build_union_llm_prompt(*, members: List[dict], result_set: str, max_chars: int = 96000) -> Tuple[str, int]:
    """Build one prompt covering several taints; returns (prompt, number_of_members_used).

    Members that do not fit the character budget are dropped from the tail, so the
    caller can schedule them in a following call.
    """
    cleaned = [m for m in (members or []) if isinstance(m, dict) and (m.get('tt') or '').strip() and (m.get('nm') or '').strip()]
    if not cleaned:
        return "", 0
    used = len(cleaned)
    while True:
        head_lines = _taint_list_lines(cleaned[:used])
        head = (
            "You are a code analysis assistant. The code below is a merged approximate slice around several taints.\n"
            + "\n".join(head_lines)
            + "\n"
        )
        prompt = head + _MERGED_TAIL.replace("{result_set}", str(result_set or ""))
        if len(prompt) <= max(8000, int(max_chars)) or used <= 1:
            return prompt, used
        used -= 1


def build_merged_llm_prompt(*, merged_members: List[dict], result_set: str, max_chars: int = 96000) -> str:
    members = [m for m in (merged_members or []) if isinstance(m, dict)]
    prompt, _ = build_union_llm_prompt(members=members, result_set=result_set, max_chars=max_chars)
    if prompt:
        return prompt
    head = "You are a code analysis assistant. The code below is a merged approximate slice around several taints.\n"
    return head + _MERGED_TAIL.replace("{result_set}", str(result_set or ""))


def merge_round_metas_by_overlap(metas: List[dict]) -> List[List[dict]]:
    """Group taint metas whose prompt scopes overlap (same object), for one LLM call per group."""
    items = [m for m in (metas or []) if isinstance(m, dict)]
    n = len(items)
    if n <= 1:
        return [[m] for m in items]
    parent = list(range(n))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    sets = []
    for m in items:
        try:
            sets.append(set(int(x) for x in (m.get('scope_only_seqs') or ())))
        except Exception:
            sets.append(set())
    same_obj = [(m.get('this_obj') or '').strip() for m in items]
    for i in range(n):
        if not sets[i]:
            continue
        for j in range(i + 1, n):
            if not sets[j] or same_obj[i] != same_obj[j]:
                continue
            if sets[i] & sets[j]:
                union(i, j)

    groups: dict = {}
    order: List[int] = []
    for i in range(n):
        r = find(i)
        if r not in groups:
            groups[r] = []
            order.append(r)
        groups[r].append(items[i])
    return [groups[r] for r in order]


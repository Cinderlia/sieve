"""
Taint handler for `AST_VAR` nodes.

This handler scans trace index records backward within the same function scope and
collects trace locations likely affecting the current variable taint.
"""

import os
from typing import List
from common.app_config import load_app_config
from utils.trace_utils.trace_edges import build_trace_index_records
from utils.cpg_utils.graph_mapping import (
    build_funcid_to_call_ids,
    find_nearest_callsite_locator,
    find_nearest_callsite_record,
    read_calls_edges_union,
)

def _trace_log_path_from_ctx(ctx):
    """Derive `<run>/input/trace.log` from the trace index path in ``ctx``."""
    if not isinstance(ctx, dict):
        return None
    tip = ctx.get('trace_index_path') or ''
    candidates = []
    tp = ctx.get('trace_path')
    if tp:
        candidates.append(str(tp))
    if tip:
        try:
            run_dir = os.path.dirname(os.path.dirname(os.path.abspath(str(tip))))
            candidates.append(os.path.join(run_dir, 'input', 'trace.log'))
        except Exception:
            pass
    for cand in candidates:
        if cand and os.path.exists(cand):
            return cand
    try:
        cfg = load_app_config(argv=(ctx.get('argv') or None))
        cand = cfg.find_input_file('trace.log')
        if cand and os.path.exists(cand):
            return cand
    except Exception:
        pass
    return None


def _ctx_trace_frames(ctx):
    """Per-run parsed frame tree, cached on ``ctx``; None when unavailable."""
    if not isinstance(ctx, dict):
        return None
    if '_trace_frames' in ctx:
        return ctx.get('_trace_frames')
    frames = None
    trace_path = _trace_log_path_from_ctx(ctx)
    if trace_path:
        try:
            from branch_selector.trace.trace_frames import get_trace_frames
            frames = get_trace_frames(trace_path)
        except Exception:
            frames = None
    ctx['_trace_frames'] = frames
    return frames


def _seq_to_record_index(frames, recs, ctx):
    """Map trace seq -> trace_index record index, cached per run."""
    cached = ctx.get('_trace_seq_to_record') if isinstance(ctx, dict) else None
    if (isinstance(cached, dict) and cached.get('frames_id') == id(frames)
            and cached.get('n') == len(recs)):
        return cached.get('map') or {}
    mapping = {}
    for idx, rec in enumerate(recs or []):
        for s in (rec.get('seqs') or []):
            try:
                mapping[int(s)] = int(idx)
            except Exception:
                continue
    if isinstance(ctx, dict):
        ctx['_trace_seq_to_record'] = {'frames_id': id(frames), 'n': len(recs), 'map': mapping}
    return mapping


def _frame_obj(frames, frame_id):
    try:
        return frames['frames'][int(frame_id)]
    except Exception:
        return {}


def _norm_loc_path(p):
    """Normalize a trace/CPG path for loc comparison (lowercase, no leading /app)."""
    s = (p or '').strip().replace('\\', '/').lower()
    if not s:
        return ''
    s = s.lstrip('/')
    if s.startswith('app/'):
        s = s[4:]
    return s


def _record_for_loc(recs, ctx, path, line):
    """Trace-index record located at ``path:line`` (cached per record list)."""
    if not isinstance(ctx, dict) or not path or line is None:
        return None
    try:
        key = (_norm_loc_path(path), int(line))
    except Exception:
        return None
    cache = ctx.get('_trace_loc_record_cache')
    if not (isinstance(cache, dict) and cache.get('recs_id') == id(recs)):
        m = {}
        for rec in recs or []:
            p = _norm_loc_path(rec.get('path'))
            ln = rec.get('line')
            if not p or ln is None:
                continue
            try:
                m.setdefault((p, int(ln)), rec)
            except Exception:
                continue
        cache = {'recs_id': id(recs), 'map': m}
        ctx['_trace_loc_record_cache'] = cache
    return (cache.get('map') or {}).get(key)


_AST_INCLUDE_TYPES = ('AST_INCLUDE_OR_EVAL',)
_AST_CALL_TYPES = ('AST_CALL', 'AST_METHOD_CALL', 'AST_STATIC_CALL', 'AST_NEW')


def _frame_kind_map(frames, ctx):
    """frame id -> effective kind ('call'/'include'/'toplevel'), cached per tree."""
    cache = ctx.get('_frame_kind_cache') if isinstance(ctx, dict) else None
    if isinstance(cache, dict) and cache.get('frames_id') == id(frames):
        return cache.get('kinds') or {}
    kinds = {}
    for fr in frames.get('frames') or []:
        try:
            kinds[int(fr.get('id'))] = _frame_effective_kind(frames, fr, ctx)
        except Exception:
            continue
    if isinstance(ctx, dict):
        ctx['_frame_kind_cache'] = {'frames_id': id(frames), 'kinds': kinds}
    return kinds


def _frame_effective_kind(frames, fr, ctx):
    """Classify a frame as `call` or `include` from the AST at its call site.

    The opcode trace decides *where* a frame begins/ends; the AST at that
    location is the authority on whether the construct is a function call or a
    file inclusion (more reliable than the opcode heuristic alone).
    """
    rec = _record_for_loc(ctx.get('trace_index_records') or [], ctx,
                          fr.get('site_path'), fr.get('site_line'))
    types = set()
    nodes = ctx.get('nodes') or {}
    for nid in (rec or {}).get('node_ids') or []:
        try:
            types.add(((nodes.get(int(nid)) or {}).get('type') or '').strip())
        except Exception:
            continue
    if any(t in types for t in _AST_INCLUDE_TYPES):
        return 'include'
    if any(t in types for t in _AST_CALL_TYPES):
        return 'call'
    return (fr.get('kind') or '').strip() or 'call'


def _include_descendants_of(frames, frame_id):
    """Include frames nested (directly or indirectly) inside ``frame_id``."""
    out = []
    if not frames or frame_id is None:
        return out
    for fr in frames.get('frames') or []:
        if (fr.get('kind') or '') != 'include':
            continue
        cur = fr.get('parent')
        guard = 0
        while cur is not None and guard < 64:
            try:
                if int(cur) == int(frame_id):
                    out.append({
                        'site': '%s:%s' % (fr.get('site_path'), fr.get('site_line')) if fr.get('site_path') else None,
                        'include': fr.get('include_path'),
                        'begin': fr.get('begin_seq'),
                        'end': fr.get('end_seq'),
                    })
                    break
            except Exception:
                break
            nxt = _frame_obj(frames, cur)
            cur = nxt.get('parent')
            guard += 1
    return out


def _scope_debug_summary(*, start_idx, funcid, scope_recs, locs, stop_info, ctx, kind='ast_var_scope'):
    """Compact description of one scope partition for `slice_debug.json`."""
    out = {
        'kind': kind,
        'funcid': funcid,
        'n_recs': len(scope_recs or []),
        'n_locs': len(locs or []),
        'stop_by': (stop_info or {}).get('stop_by'),
        'stop_index': (stop_info or {}).get('stop_index'),
        'stop_loc': (stop_info or {}).get('stop_loc'),
    }
    nodes = ctx.get('nodes') or {}
    recs = ctx.get('trace_index_records') or []
    seq0 = None
    try:
        seqs0 = (recs[int(start_idx)] or {}).get('seqs') or []
        if seqs0:
            seq0 = int(min(int(x) for x in seqs0))
    except Exception:
        seq0 = None
    out['start_seq'] = seq0
    frames = _ctx_trace_frames(ctx)
    if frames and seq0 is not None:
        fid = _innermost_frame_id(frames, seq0)
        if fid is not None:
            try:
                from branch_selector.trace.trace_frames import frame_span
                span = frame_span(frames, fid)
            except Exception:
                span = None
            fr = _frame_obj(frames, fid)
            out['frame'] = {
                'id': fid,
                'kind': fr.get('kind'),
                'kind_ast': _frame_effective_kind(frames, fr, ctx),
                'is_root': bool(fr.get('is_root')),
                'depth': fr.get('depth'),
                'begin': int(span[0]) if span else None,
                'end': int(span[1]) if span else None,
                'site': '%s:%s' % (fr.get('site_path'), fr.get('site_line')) if fr.get('site_path') else None,
                'include': fr.get('include_path'),
            }
            chain = []
            cur = fr.get('parent')
            guard = 0
            while cur is not None and guard < 64:
                a = _frame_obj(frames, cur)
                if a.get('kind') == 'include':
                    a_span = None
                    try:
                        from branch_selector.trace.trace_frames import frame_span as _fs
                        a_span = _fs(frames, cur)
                    except Exception:
                        a_span = None
                    chain.append({
                        'site': '%s:%s' % (a.get('site_path'), a.get('site_line')) if a.get('site_path') else None,
                        'include': a.get('include_path'),
                        'begin': int(a_span[0]) if a_span else None,
                        'end': int(a_span[1]) if a_span else None,
                    })
                cur = a.get('parent')
                guard += 1
            out['include_chain'] = chain
            out['include_descendants'] = _include_descendants_of(frames, fid)
    out.setdefault('include_chain', [])
    out.setdefault('include_descendants', [])
    funcids = set()
    paths = []
    for rec in scope_recs or []:
        for nid in (rec.get('node_ids') or [])[:1]:
            try:
                f = (nodes.get(int(nid)) or {}).get('funcid')
            except Exception:
                f = None
            if f is not None:
                try:
                    funcids.add(int(f))
                except Exception:
                    pass
        p = (rec.get('path') or '').strip()
        if p and p not in paths:
            paths.append(p)
    out['funcids'] = sorted(funcids)
    out['funcid_changed'] = len(funcids) > 1
    out['paths'] = paths[:8]
    return out


def record_scope_debug(ctx, entry):
    """Append one scope-debug entry; also mirrored to the debug logger when enabled."""
    if not isinstance(ctx, dict) or not isinstance(entry, dict):
        return
    ctx.setdefault('_scope_debug', []).append(entry)
    if ctx.get('llm_scope_debug'):
        lg = ctx.get('logger')
        if lg is not None:
            try:
                lg.debug('scope_partition', **entry)
            except Exception:
                pass


def _innermost_frame_id(frames, seq):
    top = frames.get('top_by_seq') or []
    try:
        fid = top[int(seq) - 1]
    except Exception:
        return None
    try:
        fid = int(fid)
    except Exception:
        return None
    return fid if fid >= 0 else None


# ---------------------------------------------------------------------------
# S50: caller-side argument slice for function-call frames.
#
# The trace is the authority on the dynamic call order; the AST supplies the
# node details.  A call frame's slice is therefore
#   (caller-side argument evaluation, seq-decreasing from the call site)
#   U (callee body, seq-increasing inside the frame)
# with a trace-side SEND<->RECV mapping for diagnostics and for by-ref params.
# Caller chains are followed at most `_S50_MAX_CALL_LAYERS` call levels up.
# ---------------------------------------------------------------------------

_S50_MAX_CALL_LAYERS = 5
_CALL_SEND_OPS = frozenset({
    'ZEND_SEND_FUNC_ARG', 'ZEND_SEND_VAR', 'ZEND_SEND_VAL',
    'ZEND_SEND_VAR_EX', 'ZEND_SEND_REF', 'ZEND_SEND_UNPACK',
})
_BYREF_SEND_OPS = frozenset({'ZEND_SEND_VAR_EX', 'ZEND_SEND_REF'})


def _frame_within_chain(frames, fid, target):
    """True when frame ``fid`` is ``target`` or one of its descendants."""
    cur = fid
    guard = 0
    while cur is not None and guard < 256:
        try:
            if int(cur) == int(target):
                return True
        except Exception:
            return False
        cur = _frame_obj(frames, cur).get('parent')
        guard += 1
    return False


def _toplevel_funcids(ctx):
    """Set of file-level AST_TOPLEVEL node ids (each file has its own)."""
    tops = ctx.get('_toplevel_funcids')
    if tops is None:
        nodes = ctx.get('nodes') or {}
        tops = set()
        for nid, n in nodes.items():
            if (n or {}).get('type') == 'AST_TOPLEVEL':
                try:
                    tops.add(int(nid))
                except Exception:
                    pass
        ctx['_toplevel_funcids'] = tops
    return tops


def _frame_body_funcid(frames, frames_of, ctx, recs, frame_id):
    """S58: the funcid of the function body reached by ``frame_id``, if any.

    A frame is file-level while its records carry the enclosing file's
    AST_TOPLEVEL funcid (include frames included).  The first record whose
    node carries a non-TOPLEVEL funcid marks the function body this frame
    executes; include-expanded statements keep their own file TOPLEVEL funcid
    and never look like a body.
    """
    cache = ctx.get('_frame_body_funcid_cache')
    if cache is None:
        cache = ctx['_frame_body_funcid_cache'] = {}
    if frame_id in cache:
        return cache[frame_id]
    nodes = ctx.get('nodes') or {}
    tops = _toplevel_funcids(ctx)
    body_fid = None
    try:
        for i in range(len(recs)):
            if frames_of[i] != frame_id:
                continue
            for nid in (recs[i].get('node_ids') or [])[:8]:
                try:
                    f = (nodes.get(int(nid)) or {}).get('funcid')
                except Exception:
                    continue
                if f is None:
                    continue
                f = int(f)
                if f not in tops:
                    body_fid = f
                    break
            if body_fid is not None:
                break
    except Exception:
        body_fid = None
    cache[frame_id] = body_fid
    return body_fid


def _record_in_function_body(ctx, rec, frames, frames_of, i, recs, stop_frame_id):
    """S58: True when ``rec`` executes inside a function body *below* ``stop``.

    The frame kind is not consulted: the funcid carried by the executed AST
    nodes decides.  Include-expanded statements keep the included file's
    TOPLEVEL funcid, so an include is never deducted as a whole; only records
    whose funcid equals the body funcid of their innermost frame (i.e. code
    inside a function, recursion included) are deducted.  Records that live in
    the stop frame itself are caller-side code (their own function body when
    the taint is inside a function), so they stay.
    """
    frame_id = frames_of[i]
    if frame_id is None:
        return False
    try:
        if stop_frame_id is not None and int(frame_id) == int(stop_frame_id):
            return False
    except Exception:
        pass
    body_fid = _frame_body_funcid(frames, frames_of, ctx, recs, frame_id)
    if body_fid is None:
        return False
    nodes = ctx.get('nodes') or {}
    for nid in (rec.get('node_ids') or []):
        try:
            f = (nodes.get(int(nid)) or {}).get('funcid')
        except Exception:
            continue
        if f is not None and int(f) == body_fid:
            return True
    return False


def _call_frame_meta(frame, recs=None):
    """Trace-side call metadata: callee params (cvmap), SEND ops, by-ref flag.

    Filled by ``trace_frames.parse_trace_frames`` from the raw opcode trace;
    falls back to an empty map when a caller passes a hand-built frame.
    """
    params = []
    cm = (frame.get('cvmap') or '').strip()
    if cm:
        for item in cm.split(','):
            if ':' not in item:
                continue
            k, v = item.split(':', 1)
            try:
                params.append({'index': int(k), 'name': v.strip()})
            except Exception:
                continue
    return {
        'func': (frame.get('func') or '').strip(),
        'params': params,
        'sends': list(frame.get('sends') or []),
        'by_ref': bool(frame.get('by_ref')),
    }


def _is_bootstrap_path(path):
    """True for the coverage auto-prepend helper (`enable_cc.php`)."""
    return (path or '').strip().rsplit('/', 1)[-1].lower() == 'enable_cc.php'


def _collect_call_caller_recs(*, frames, frame, frame_kinds, frames_of, min_seqs,
                              recs, scope_recs, ctx):
    """Seq-decreasing caller slice + by-ref continuation for a call frame.

    ``scope_recs`` already holds the callee body; caller records are appended
    (deduped by record identity) and the caller chain is walked outward.
    Returns ``(meta, layers)`` where ``layers`` is the number of call frames
    that contributed.
    """
    from branch_selector.trace.trace_frames import frame_span
    seen = set(id(r) for r in scope_recs)
    meta = _call_frame_meta(frame, recs)
    layers = 0
    include_sites = set()
    child_begin = int(frame.get('begin_seq') or 0)
    cur = frame.get('parent')
    guard = 0
    while cur is not None and guard < 256:
        guard += 1
        anc = _frame_obj(frames, cur)
        a_span = frame_span(frames, cur)
        if not anc or not a_span:
            break
        a_begin = int(a_span[0])
        a_kind = frame_kinds.get(cur) or ''
        if a_kind == 'include':
            # S86: the includer's scope starts after the include expression.
            try:
                cs = int(anc.get('content_start_seq') or 0)
                if cs > a_begin:
                    a_begin = cs
            except Exception:
                pass
        if anc.get('is_root'):
            # Request-level statements executed before the call expression.
            # When the call is buried inside included files, only the include
            # site itself belongs to the caller side (the request bootstrap,
            # e.g. the coverage auto-prepend file, is instrumentation noise).
            for i in range(len(recs)):
                ms = min_seqs[i]
                if ms is None or ms < a_begin or ms >= child_begin:
                    continue
                if not _frame_within_chain(frames, frames_of[i], cur):
                    continue
                if _record_in_function_body(ctx, recs[i], frames, frames_of, i, recs, cur):
                    continue
                if _is_bootstrap_path(recs[i].get('path')):
                    continue
                if include_sites:
                    loc = (_norm_loc_path(recs[i].get('path')), recs[i].get('line'))
                    if loc not in include_sites:
                        continue
                if id(recs[i]) in seen:
                    continue
                scope_recs.append(recs[i])
                seen.add(id(recs[i]))
            break
        if a_kind == 'include':
            # The includer's own statements up to the call site; includes are
            # textual expansion, so their records stay (S57) while nested
            # function bodies are deducted.
            include_sites.add((_norm_loc_path(anc.get('site_path')), anc.get('site_line')))
            for i in range(len(recs)):
                ms = min_seqs[i]
                if ms is None or ms < a_begin or ms >= child_begin:
                    continue
                if _is_bootstrap_path(recs[i].get('path')):
                    continue
                if not _frame_within_chain(frames, frames_of[i], cur):
                    continue
                if _record_in_function_body(ctx, recs[i], frames, frames_of, i, recs, cur):
                    continue
                if id(recs[i]) in seen:
                    continue
                scope_recs.append(recs[i])
                seen.add(id(recs[i]))
            child_begin = a_begin
            cur = anc.get('parent')
            continue
        if a_kind == 'call':
            layers += 1
            if layers > _S50_MAX_CALL_LAYERS:
                break
            for i in range(len(recs)):
                ms = min_seqs[i]
                if ms is None or ms < a_begin or ms >= child_begin:
                    continue
                if not _frame_within_chain(frames, frames_of[i], cur):
                    continue
                if _record_in_function_body(ctx, recs[i], frames, frames_of, i, recs, cur):
                    continue
                if id(recs[i]) in seen:
                    continue
                scope_recs.append(recs[i])
                seen.add(id(recs[i]))
            child_begin = a_begin
            cur = anc.get('parent')
            continue
        break
    # By-ref parameters: the caller keeps using the variable after the call
    # returns, so the caller statements that follow belong to the slice.  S85:
    # propagate the same rule outward through call layers, because a by-ref
    # argument that is itself threaded through several calls keeps the value
    # live in every enclosing caller frame.
    if meta.get('by_ref'):
        child_end = int(frame.get('end_seq') or 0)
        fid = frame.get('parent')
        layer = 0
        while fid is not None and layer < _S50_MAX_CALL_LAYERS:
            anc = _frame_obj(frames, fid)
            if not anc:
                break
            anc_span = frame_span(frames, fid)
            if not anc_span:
                break
            window_end = int(anc_span[1])
            for i in range(len(recs)):
                ms = min_seqs[i]
                if ms is None or ms <= child_end or ms > window_end:
                    continue
                if not _frame_within_chain(frames, frames_of[i], fid):
                    continue
                if _record_in_function_body(ctx, recs[i], frames, frames_of, i, recs, fid):
                    continue
                if _is_bootstrap_path(recs[i].get('path')):
                    continue
                if id(recs[i]) in seen:
                    continue
                scope_recs.append(recs[i])
                seen.add(id(recs[i]))
            # Only keep climbing while the ancestor frame is itself a call.
            if (frame_kinds.get(fid) or '') != 'call':
                break
            child_end = window_end
            fid = anc.get('parent')
            layer += 1
    return meta, layers


def _collect_call_post_recs(*, frames, frame, frame_kinds, frames_of, min_seqs,
                            recs, scope_recs, ctx):
    """S56: caller statements executed after the callee returns.

    The call's return value is treated as a taint, so the caller keeps using
    it and the statement flow that follows the call belongs to the slice.  Only
    the parent frame's own statements (and its includes) are taken: nested
    function bodies are deducted (S57), and the caller chain stops at the
    parent frame.
    """
    from branch_selector.trace.trace_frames import frame_span
    parent_id = frame.get('parent')
    if parent_id is None:
        return 0
    parent = _frame_obj(frames, parent_id)
    p_span = frame_span(frames, parent_id)
    if not parent or not p_span:
        return 0
    end_seq = int(frame.get('end_seq') or 0)
    p_end = int(p_span[1])
    seen = set(id(r) for r in scope_recs)
    added = 0
    for i in range(len(recs)):
        ms = min_seqs[i]
        if ms is None or ms <= end_seq or ms > p_end:
            continue
        if not _frame_within_chain(frames, frames_of[i], parent_id):
            continue
        if _record_in_function_body(ctx, recs[i], frames, frames_of, i, recs, parent_id):
            continue
        if _is_bootstrap_path(recs[i].get('path')):
            continue
        if id(recs[i]) in seen:
            continue
        scope_recs.append(recs[i])
        seen.add(id(recs[i]))
        added += 1
    return added


def _rec_frame_index(frames, recs, ctx):
    """Per-record minimum trace seq and innermost frame id (cached on ctx)."""
    cache = ctx.get('_trace_rec_frame_cache') if isinstance(ctx, dict) else None
    if isinstance(cache, dict) and cache.get('recs_id') == id(recs) \
            and cache.get('frames_id') == id(frames):
        return cache.get('min_seq') or [], cache.get('frame') or []
    min_seqs = []
    frames_of = []
    for rec in recs:
        ss = (rec or {}).get('seqs') or []
        try:
            ms = int(min(ss))
        except Exception:
            ms = None
        min_seqs.append(ms)
        frames_of.append(_innermost_frame_id(frames, ms) if ms is not None else None)
    cache = {'recs_id': id(recs), 'frames_id': id(frames),
             'min_seq': min_seqs, 'frame': frames_of}
    if isinstance(ctx, dict):
        ctx['_trace_rec_frame_cache'] = cache
    return min_seqs, frames_of


# ---------------------------------------------------------------------------
# S52: same-object method calls inside an object taint's scope.
#
# When the taint is an object, any method call on the same receiver can read or
# write its state, so those callee bodies belong to the scope.  The trace says
# which call instances actually ran (one frame per loop/recursion instance);
# the AST supplies the receiver name and the object aliases.
# ---------------------------------------------------------------------------

_OBJ_ALIAS_MAX_HOPS = 4
_OBJ_CALL_MAX_DEPTH = 5


def _strip_dollar_name(name):
    v = (name or '').strip()
    if v.startswith('$'):
        v = v[1:]
    if '->' in v:
        v = v.split('->', 1)[0].strip()
    if '(' in v:
        v = v.split('(', 1)[0].strip()
    return v


def _sorted_children(nid, nodes, children_of):
    ch = list(children_of.get(int(nid), []) or [])
    ch.sort(key=lambda x: ((nodes.get(int(x)) or {}).get('childnum')
                           if (nodes.get(int(x)) or {}).get('childnum') is not None else 10 ** 9))
    return ch


def _ast_var_name(nid, nodes, children_of):
    nx = nodes.get(int(nid)) or {}
    if (nx.get('type') or '') != 'AST_VAR':
        return ''
    try:
        from utils.extractors.if_extract import get_string_children
        ss = get_string_children(int(nid), children_of, nodes)
        if ss:
            return _strip_dollar_name(ss[0][1])
    except Exception:
        pass
    return _strip_dollar_name(nx.get('code') or nx.get('name') or '')


def _object_names_from_taint(taint):
    """Receiver names that can denote the tainted object."""
    if not isinstance(taint, dict):
        return set()
    if (taint.get('type') or '').strip() != 'AST_VAR':
        return set()
    name = _strip_dollar_name(taint.get('name') or taint.get('code') or '')
    return {name} if name else set()


def _collect_alias_names(*, frames, frame, obj_names, recs, min_seqs, frames_of,
                         ctx, start_seq):
    """Follow `$alias = $obj` assignments executed before the taint (few hops)."""
    nodes = ctx.get('nodes') or {}
    children_of = ctx.get('children_of') or {}
    names = set(obj_names or ())
    if not names or not isinstance(start_seq, int):
        return names
    frame_id = frame.get('id')
    for _hop in range(_OBJ_ALIAS_MAX_HOPS):
        added = set()
        for i in range(len(recs)):
            if frames_of[i] != frame_id:
                continue
            ms = min_seqs[i]
            if ms is None or ms >= start_seq:
                continue
            for nid in (recs[i].get('node_ids') or []):
                nx = nodes.get(int(nid)) or {}
                if (nx.get('type') or '') not in ('AST_ASSIGN', 'AST_ASSIGN_REF'):
                    continue
                ch = _sorted_children(nid, nodes, children_of)
                if len(ch) < 2:
                    continue
                lhs_name = _ast_var_name(ch[0], nodes, children_of)
                if not lhs_name or lhs_name in names or lhs_name in added:
                    continue
                rhs_name = _ast_var_name(ch[1], nodes, children_of)
                if rhs_name and rhs_name in names:
                    added.add(lhs_name)
        if not added:
            break
        names |= added
    return names


def _norm_trace_path(p):
    v = (p or '').strip()
    if v.startswith('/app/'):
        v = v[5:]
    return v.lstrip('/')


def _frame_call_site(frames, frame, recs, ctx):
    """(node_id, receiver, method) of the AST_METHOD_CALL recorded at a frame's site."""
    site_path = (frame.get('site_path') or '').strip()
    site_line = frame.get('site_line')
    if not site_path or site_line is None:
        return None, None, None
    nodes = ctx.get('nodes') or {}
    children_of = ctx.get('children_of') or {}
    want = _norm_trace_path(site_path)
    try:
        from .this_scope import _method_call_recv_name
    except Exception:
        _method_call_recv_name = None
    for rec in recs:
        if _norm_trace_path(rec.get('path')) != want or rec.get('line') != site_line:
            continue
        for nid in (rec.get('node_ids') or []):
            if (nodes.get(int(nid)) or {}).get('type') != 'AST_METHOD_CALL':
                continue
            if _method_call_recv_name is None:
                return None, None, None
            recv, name = _method_call_recv_name(int(nid), nodes, children_of)
            return int(nid), recv, name
    return None, None, None


def _frame_call_receiver(frames, frame, recs, ctx):
    """(receiver, method) of the AST_METHOD_CALL recorded at a frame's site."""
    _nid, recv, name = _frame_call_site(frames, frame, recs, ctx)
    return recv, name


def select_object_call_frames(*, frames, recs, frame_id, obj_names, min_seqs,
                              frames_of, ctx):
    """Same-object call-frame instances inside a frame-instance scope, by depth.

    Each item: ``{frame, fid, node_id, receiver, name, call_seq, begin, end,
    depth}``.  Trace picks the instances (loops/recursion included), AST names
    the receiver; calls nested in an already-matched frame may use ``$this``.
    """
    from branch_selector.trace.trace_frames import frame_span
    if frame_id is None:
        return []
    names = set(obj_names or ())
    span = frame_span(frames, frame_id)
    if not names or not span:
        return []
    enclosing_begin, enclosing_end = int(span[0]), int(span[1])
    cands = []
    for f in (frames.get('frames') or []):
        if (f.get('kind') or '') != 'call':
            continue
        fid = int(f.get('id'))
        if fid == int(frame_id):
            continue
        chain = []
        cur = f.get('parent')
        seen_ids = set()
        while cur is not None and int(cur) != int(frame_id):
            cid = int(cur)
            if cid in seen_ids:
                chain = None
                break
            seen_ids.add(cid)
            chain.append(cid)
            cur = _frame_obj(frames, cur).get('parent')
        if chain is None or cur is None:
            continue
        fspan = frame_span(frames, fid)
        if not fspan:
            continue
        if int(fspan[0]) < enclosing_begin or int(fspan[1]) > enclosing_end:
            continue
        if len(chain) > _OBJ_CALL_MAX_DEPTH:
            continue
        cands.append((len(chain), chain, f, fspan))
    cands.sort(key=lambda x: (x[0], int(x[2].get('begin_seq') or 0)))
    matched = set()
    out = []
    for chain_depth, chain, f, fspan in cands:
        fid = int(f.get('id'))
        eff_names = set(names)
        if any(int(a) in matched for a in chain):
            eff_names.add('this')
        nid, recv, cname = _frame_call_site(frames, f, recs, ctx)
        if nid is None or not recv or recv not in eff_names:
            continue
        matched.add(fid)
        out.append({
            'frame': f, 'fid': fid, 'node_id': int(nid), 'receiver': recv,
            'name': cname, 'call_seq': int(f.get('begin_seq') or 0),
            'begin': int(fspan[0]), 'end': int(fspan[1]), 'depth': chain_depth,
        })
    return out


def resolve_object_scope(*, ctx, start_idx, obj_names):
    """Resolve the frame instance/aliases of the record at ``start_idx``."""
    frames = _ctx_trace_frames(ctx)
    recs = ctx.get('trace_index_records') if isinstance(ctx, dict) else None
    if (frames is None or not isinstance(recs, list) or not isinstance(start_idx, int)
            or not (0 <= int(start_idx) < len(recs))):
        return None
    min_seqs, frames_of = _rec_frame_index(frames, recs, ctx)
    start_seq = min_seqs[int(start_idx)]
    if start_seq is None:
        return None
    frame_id = _innermost_frame_id(frames, start_seq)
    frame = _frame_obj(frames, frame_id) if frame_id is not None else {}
    names = _collect_alias_names(
        frames=frames, frame=frame, obj_names=obj_names, recs=recs,
        min_seqs=min_seqs, frames_of=frames_of, ctx=ctx, start_seq=start_seq)
    return {
        'frames': frames, 'recs': recs, 'min_seqs': min_seqs,
        'frames_of': frames_of, 'frame_id': frame_id, 'frame': frame,
        'names': names, 'start_seq': start_seq,
    }


def _collect_object_call_recs(*, frames, recs, frame_id, obj_names, min_seqs,
                              frames_of, ctx):
    """Whole bodies of same-object call frames inside a frame-instance scope.

    Returns ``(extra_recs, meta)``.
    """
    matches = select_object_call_frames(
        frames=frames, recs=recs, frame_id=frame_id, obj_names=obj_names,
        min_seqs=min_seqs, frames_of=frames_of, ctx=ctx)
    seen_recs = set()
    out = []
    meta = []
    for m in matches:
        fid, b, e = m['fid'], m['begin'], m['end']
        for i in range(len(recs)):
            ms = min_seqs[i]
            if ms is None or ms < b or ms > e:
                continue
            if _frame_within_chain(frames, frames_of[i], fid):
                if id(recs[i]) in seen_recs:
                    continue
                seen_recs.add(id(recs[i]))
                out.append(recs[i])
        meta.append({
            'frame_id': fid, 'receiver': m['receiver'], 'name': m['name'],
            'begin': b, 'end': e, 'depth': m['depth'],
        })
    return out, meta


def _collect_frame_scope_records(*, start_idx, funcid, ctx):
    """Frame-instance scope: call frames expand forward, others backward.

    Returns ``(scope_recs, locs, stop_info)`` or None when no frame tree is
    available (caller falls back to the legacy funcid walk).
    """
    frames = _ctx_trace_frames(ctx)
    if not frames:
        return None
    recs = ctx.get('trace_index_records') or []
    if not isinstance(start_idx, int) or not (0 <= start_idx < len(recs)):
        return None
    seqs = (recs[start_idx] or {}).get('seqs') or []
    if not seqs:
        return None
    try:
        seq0 = int(seqs[0])
    except Exception:
        return None
    from branch_selector.trace.trace_frames import frame_span
    frame_id = _innermost_frame_id(frames, seq0)
    if frame_id is None:
        return None
    frame = _frame_obj(frames, frame_id)
    frame_kind = _frame_effective_kind(frames, frame, ctx)
    span = frame_span(frames, frame_id)
    if not span:
        return None
    begin_seq, end_seq = int(span[0]), int(span[1])
    content_begin = begin_seq
    if frame_kind == 'include':
        # S86: an include frame opens at EXT_FCALL_BEGIN (the include *expression*),
        # but the included file's code only starts at ZEND_INCLUDE_OR_EVAL.  The
        # records in between evaluate the include argument and belong to the
        # includer, not to the included file's scope.
        try:
            cs = int(frame.get('content_start_seq') or 0)
        except Exception:
            cs = 0
        if cs > content_begin:
            content_begin = cs
    seq_idx = _seq_to_record_index(frames, recs, ctx)
    begin_idx = seq_idx.get(begin_seq)
    end_idx = seq_idx.get(end_seq)
    if begin_idx is None or end_idx is None:
        return None

    min_seqs, frames_of = _rec_frame_index(frames, recs, ctx)

    def _frame_within(fid, target):
        cur = fid
        guard = 0
        while cur is not None and guard < 256:
            if int(cur) == int(target):
                return True
            cur = _frame_obj(frames, cur).get('parent')
            guard += 1
        return False

    scope_recs = []
    frame_kinds = _frame_kind_map(frames, ctx)
    is_root_frame = bool(frame.get('is_root'))
    call_meta = None
    call_layers = 0
    if frame_kind == 'call':
        # Callee body: the dynamic frame's whole interior (both sides of the
        # taint), then the caller-side argument slice (S50).
        for i in range(len(recs)):
            ms = min_seqs[i]
            if ms is None or ms < begin_seq or ms > end_seq:
                continue
            if _frame_within(frames_of[i], frame_id):
                scope_recs.append(recs[i])
        call_meta, call_layers = _collect_call_caller_recs(
            frames=frames, frame=frame, frame_kinds=frame_kinds,
            frames_of=frames_of, min_seqs=min_seqs, recs=recs,
            scope_recs=scope_recs, ctx=ctx,
        )
        scope_recs.sort(key=lambda r: int(min((r or {}).get('seqs') or [0])))
    else:
        # Top-level / include bodies are scanned backward like normal statements.
        for i in range(len(recs) - 1, -1, -1):
            ms = min_seqs[i]
            if ms is None or ms > seq0:
                continue
            if ms < content_begin:
                break
            if not _frame_within(frames_of[i], frame_id):
                continue
            # S57: function bodies are their own scope (funcid changes, or a
            # recursive call re-enters the same funcid); only the call-site
            # record (which lives in this frame) stays.  Includes are kept.
            if _record_in_function_body(ctx, recs[i], frames, frames_of, i, recs, frame_id):
                continue
            scope_recs.append(recs[i])
        scope_recs.reverse()
    locs = []
    for rec in scope_recs:
        p = (rec.get('path') or '').strip()
        ln = rec.get('line')
        if p and ln is not None:
            try:
                locs.append(f"{p}:{int(ln)}")
            except Exception:
                pass
    # Includer climb: for a taint inside a file reached by include, add the
    # includer's own records (and its ancestors) that ran before the call site.
    # A function-call frame is its own scope: its caller's statements are not
    # part of the callee, so a call frame never climbs.
    cur = frame.get('parent') if frame_kind != 'call' else None
    child_begin = begin_seq
    while cur is not None:
        ancestor = _frame_obj(frames, cur)
        # Only a genuine file inclusion contributes the caller's prefix; a
        # function-call ancestor is a different request phase and must not leak
        # its statements into this callee's scope.
        if _frame_effective_kind(frames, ancestor, ctx) != 'include':
            break
        a_span = frame_span(frames, cur)
        a_begin = int(a_span[0])
        try:
            cs = int(ancestor.get('content_start_seq') or 0)
            if (ancestor.get('kind') or '') == 'include' and cs > a_begin:
                a_begin = cs
        except Exception:
            pass
        for i in range(len(recs)):
            ms = min_seqs[i]
            if ms is None or ms < a_begin or ms >= child_begin:
                continue
            if _record_in_function_body(ctx, recs[i], frames, frames_of, i, recs, cur):
                # A callee body executed in the middle of the includer is not part
                # of the caller's own statement flow.
                continue
            if _frame_within(frames_of[i], cur):
                p = (recs[i] or {}).get('path') or ''
                ln = (recs[i] or {}).get('line')
                if p and ln is not None:
                    locs.append(f"{p}:{int(ln)}")
        child_begin = a_begin
        cur = ancestor.get('parent')
    stop_by = 'frame_call' if frame_kind == 'call' else 'frame_body'
    stop_info = {'stop_by': stop_by, 'stop_index': begin_idx,
                 'stop_loc': locs[0] if locs else None,
                 'frame_kind': frame_kind}
    if call_meta is not None:
        stop_info['call_layers'] = call_layers
        stop_info['call_sends'] = len(call_meta.get('sends') or [])
        stop_info['call_params'] = [p.get('name') for p in (call_meta.get('params') or [])]
        stop_info['call_by_ref'] = bool(call_meta.get('by_ref'))
        stop_info['call_func'] = call_meta.get('func')
    return scope_recs, locs, stop_info


def _frame_is_within(frames, fid, target):
    """True when frame ``fid`` is ``target`` or one of its descendants."""
    cur = fid
    guard = 0
    while cur is not None and guard < 256:
        try:
            if int(cur) == int(target):
                return True
            cur = _frame_obj(frames, cur).get('parent')
        except Exception:
            return False
        guard += 1
    return False


def collect_forward_frame_scope_rows(start_seq, ctx):
    """S96: forward (seq-increasing) frame scope for call-typed taints.

    A call produces a value that is observable from the call line until the
    enclosing dynamic frame ends: start at the call line (kept), walk to the
    frame end, and deduct nested function bodies by funcid -- the callee body
    sits between the call line and its return, so only the caller's own
    statements after the return, includes and the call line itself remain.
    A same-object ``$this->`` callee is expanded by the caller (this_scope),
    exactly like the seq-decreasing direction.

    Returns ``(rows, stop_info)`` or ``None`` when no frame tree is usable.
    """
    frames = _ctx_trace_frames(ctx)
    if not frames:
        return None
    recs = ctx.get('trace_index_records') or []
    if not recs or not isinstance(ctx.get('trace_seq_to_index'), dict):
        return None
    try:
        start_seq_i = int(start_seq)
    except Exception:
        return None
    seq_idx = _seq_to_record_index(frames, recs, ctx)
    start_idx = seq_idx.get(start_seq_i)
    if start_idx is None:
        return None
    frame_id = _innermost_frame_id(frames, start_seq_i)
    if frame_id is None:
        return None
    min_seqs, frames_of = _rec_frame_index(frames, recs, ctx)
    frame = _frame_obj(frames, frame_id)
    # The call record itself lives in the caller: when the innermost frame is
    # the callee (a call frame opened at the call expression), step out to the
    # caller's frame.  A taint genuinely inside a function body stays there.
    if (_frame_effective_kind(frames, frame, ctx) == 'call'
            and not _record_in_function_body(ctx, recs[start_idx], frames, frames_of,
                                             start_idx, recs, None)):
        frame_id = frame.get('parent')
        if frame_id is None:
            return None
        frame = _frame_obj(frames, frame_id)
    from branch_selector.trace.trace_frames import frame_span
    span = frame_span(frames, frame_id)
    if not span:
        return None
    end_seq = int(span[1])
    rows = []
    for i in range(start_idx, len(recs)):
        ms = min_seqs[i]
        if ms is None:
            continue
        if ms > end_seq:
            break
        if not _frame_is_within(frames, frames_of[i], frame_id):
            continue
        # Mirror of the backward direction: a nested function body is its own
        # scope.  Includes keep the included TOPLEVEL funcid and stay.
        if _record_in_function_body(ctx, recs[i], frames, frames_of, i, recs, frame_id):
            continue
        rec = recs[i] or {}
        p = (rec.get('path') or '').strip()
        ln = rec.get('line')
        if not p or ln is None:
            continue
        try:
            ln_i = int(ln)
        except Exception:
            continue
        rows.append({'seq': int(ms), 'path': p, 'line': ln_i})
    if not rows:
        return None
    stop_info = {
        'stop_by': 'frame_forward',
        'stop_seq': start_seq_i,
        'stop_index': start_idx,
        'frame_kind': _frame_effective_kind(frames, frame, ctx),
        'frame_end_seq': end_seq,
    }
    return rows, stop_info


def record_taint_source(taint, ctx):
    """Record the current taint's normalized source string into `ctx['taint_sources']`."""
    if not isinstance(ctx, dict) or not isinstance(taint, dict):
        return
    tt = (taint.get('type') or '').strip()
    if not tt:
        return
    this_obj = (taint.get('_this_obj') or '').strip()
    if this_obj.startswith('$'):
        this_obj = this_obj[1:]
    def rewrite_this(s: str) -> str:
        if not this_obj:
            return (s or '').strip()
        v = (s or '').strip()
        if not v:
            return v
        if v == 'this':
            return this_obj
        if v.startswith('this->'):
            return this_obj + v[4:]
        if v.startswith('this['):
            return this_obj + v[4:]
        return v
    src = ''
    if tt == 'AST_VAR':
        src = rewrite_this(taint.get('name') or '')
    elif tt == 'AST_PROP':
        base = rewrite_this(taint.get('base') or '')
        prop = (taint.get('prop') or '').strip()
        if base and prop:
            src = f"{base}->{prop}"
        else:
            nm = rewrite_this(taint.get('name') or '')
            src = nm.replace('.', '->') if nm and '->' not in nm else nm
    elif tt == 'AST_DIM':
        base = rewrite_this(taint.get('base') or '')
        key = (taint.get('key') or '').strip()
        if base and key:
            src = f"{base}[{key}]"
        else:
            src = rewrite_this(taint.get('name') or '')
    elif tt == 'AST_METHOD_CALL':
        recv = rewrite_this(taint.get('recv') or '')
        name = (taint.get('name') or '').strip()
        if name.endswith('()'):
            name = name[:-2]
        if recv and name:
            src = f"{recv}->{name}()"
        elif name:
            src = name if name.endswith('()') else f"{name}()"
    elif tt == 'AST_CALL':
        name = (taint.get('name') or '').strip()
        if name:
            src = name if name.endswith('()') else f"{name}()"
    else:
        src = rewrite_this(taint.get('name') or '')
    if not src:
        return
    seen = ctx.setdefault('_taint_sources_seen', set())
    key = (tt, src)
    if key in seen:
        return
    seen.add(key)
    ctx.setdefault('taint_sources', []).append({'type': tt, 'source': src})

def build_seq_to_index(trace_index_records):
    """Build a mapping from trace seq -> trace_index_records index."""
    m = {}
    for rec in trace_index_records:
        idx = rec.get('index')
        for s in rec.get('seqs') or []:
            if s not in m:
                m[s] = idx
    return m

def ensure_trace_index(ctx):
    """Ensure trace index records exist in ctx (builds them from `trace.log` and `nodes.csv`)."""
    recs = ctx.get('trace_index_records')
    if recs is not None:
        return recs
    cfg = load_app_config(argv=(ctx.get('argv') if isinstance(ctx, dict) else None))
    trace_path = (ctx.get('trace_path') if isinstance(ctx, dict) else None) or cfg.find_input_file('trace.log')
    nodes_path = (ctx.get('nodes_path') if isinstance(ctx, dict) else None) or cfg.find_input_file('nodes.csv')
    recs = build_trace_index_records(trace_path, nodes_path, None)
    ctx['trace_index_records'] = recs
    ctx['trace_seq_to_index'] = build_seq_to_index(recs)
    return recs

def compress_consecutive(items, ctx=None):
    """Remove consecutive duplicates from an ordered list.

    ``ctx`` must be the per-run context when the legacy include expansion is
    wanted; the expansion is skipped when the run has a trace frame tree.  It
    used to be read from a process-global (``_LAST_TRACE_CTX``), which leaked
    between concurrent runs sharing one interpreter.
    """
    out = []
    prev = None
    for it in items:
        if it == prev:
            continue
        out.append(it)
        prev = it
    ctx = ctx if isinstance(ctx, dict) else None
    # Frame-based scopes already contain the include closure; re-expanding every
    # loc list would duplicate those lines and could pull in locs outside the
    # dynamic frame.  The include expansion is only a legacy-mode remedy.
    use_expansion = True
    if ctx is not None:
        try:
            use_expansion = _ctx_trace_frames(ctx) is None
        except Exception:
            use_expansion = True
    if ctx is not None and use_expansion and out and all(isinstance(x, str) for x in out):
        try:
            from ..helpers.ast_var_include import expand_includes_in_locs

            extra_locs, _ = expand_includes_in_locs(locs=list(out), ctx=ctx)
            if extra_locs:
                out = list(out) + list(extra_locs)
        except Exception:
            pass
    return out

def find_toplevel_stop_id(funcid, nodes):
    """Find a stable stop node id for a function scope when lineno starts at 1."""
    fn = nodes.get(funcid) or {}
    if fn.get('lineno') != 1:
        return None
    best = None
    best_line = None
    for nid, nx in nodes.items():
        if nx.get('funcid') != funcid:
            continue
        ln = nx.get('lineno')
        if ln is None or ln == 1:
            continue
        if best is None or ln < best_line or (ln == best_line and nid < best):
            best = nid
            best_line = ln
    return best

def _func_decl_loc(funcid: int, ctx: dict):
    nodes = ctx.get('nodes') or {}
    ensure_trace_index(ctx)
    recs = ctx.get('trace_index_records') or []
    try:
        funcid_i = int(funcid)
    except Exception:
        return None
    for rec in recs or []:
        for nid in (rec.get('node_ids') or []):
            try:
                if int(nid) == funcid_i:
                    p = (rec.get('path') or '').strip()
                    ln = rec.get('line')
                    if p and ln is not None:
                        return f"{p}:{int(ln)}"
            except Exception:
                continue
    fn = nodes.get(funcid_i) or {}
    p = (fn.get('file_path') or fn.get('path') or '').strip()
    ln = fn.get('lineno')
    if p and ln is not None:
        try:
            return f"{p}:{int(ln)}"
        except Exception:
            return None
    return None


def _collect_scope_recs_and_locs_raw(*, start_idx: int, funcid: int, ctx: dict):
    nodes = ctx.get('nodes') or {}
    ensure_trace_index(ctx)
    recs = ctx.get('trace_index_records') or []
    if not isinstance(start_idx, int) or start_idx < 0 or start_idx >= len(recs):
        return [], [], {'stop_by': None, 'stop_index': None, 'stop_loc': None}
    if funcid is None:
        return [], [], {'stop_by': None, 'stop_index': None, 'stop_loc': None}
    try:
        funcid_i = int(funcid)
    except Exception:
        return [], [], {'stop_by': None, 'stop_index': None, 'stop_loc': None}

    frame_scope = _collect_frame_scope_records(start_idx=int(start_idx), funcid=funcid_i, ctx=ctx)
    if frame_scope is not None:
        return frame_scope

    # S88: the frame tree is the authoritative scope; falling back to the legacy
    # AST funcid walk silently changes semantics, so make it observable once per
    # run (thread-safe enough for a one-shot flag) before degrading.
    if isinstance(ctx, dict) and not ctx.get('_scope_legacy_warned'):
        ctx['_scope_legacy_warned'] = True
        lg = ctx.get('logger')
        if lg is not None:
            try:
                lg.warning('scope_frame_tree_unavailable_falling_back_to_legacy',
                           start_idx=int(start_idx), funcid=int(funcid_i))
            except Exception:
                pass

    stop_id = find_toplevel_stop_id(funcid_i, nodes)
    scope_recs = []
    locs = []
    stop_by = None
    stop_index = None
    stop_loc = None
    def _record_contains_node(rec: dict, target_id: int) -> bool:
        for nid in (rec.get('node_ids') or []):
            try:
                if int(nid) == int(target_id):
                    return True
            except Exception:
                continue
        return False

    def _record_has_funcid(rec: dict, target_funcid: int) -> bool:
        for nid in (rec.get('node_ids') or []):
            try:
                nid_i = int(nid)
            except Exception:
                continue
            cur_funcid = (nodes.get(nid_i) or {}).get('funcid')
            try:
                if cur_funcid is not None and int(cur_funcid) == int(target_funcid):
                    return True
            except Exception:
                continue
        return False

    def _record_has_return_in_func(rec: dict, target_funcid: int) -> bool:
        for nid in (rec.get('node_ids') or []):
            try:
                nid_i = int(nid)
            except Exception:
                continue
            nx = nodes.get(nid_i) or {}
            cur_funcid = nx.get('funcid')
            ntype = (nx.get('type') or '').strip()
            try:
                if cur_funcid is not None and int(cur_funcid) == int(target_funcid) and ntype == 'AST_RETURN':
                    return True
            except Exception:
                continue
        return False

    # Backward walk across recursive frames:
    # each nested frame contributes RETURN before its function-entry marker.
    recursion_depth = 0

    for i in range(int(start_idx), -1, -1):
        rec = recs[i]
        if _record_has_return_in_func(rec, funcid_i):
            recursion_depth += 1
        if _record_has_funcid(rec, funcid_i):
            scope_recs.append(rec)
            p = (rec.get('path') or '').strip()
            ln = rec.get('line')
            if p and ln is not None:
                try:
                    locs.append(f"{p}:{int(ln)}")
                except Exception:
                    pass
        if _record_contains_node(rec, funcid_i):
            if recursion_depth > 0:
                recursion_depth -= 1
            else:
                stop_by = 'funcid'
                stop_index = int(i)
                p = (rec.get('path') or '').strip()
                ln = rec.get('line')
                if p and ln is not None:
                    try:
                        stop_loc = f"{p}:{int(ln)}"
                    except Exception:
                        stop_loc = None
                break
        if stop_id is not None and _record_contains_node(rec, int(stop_id)):
            if recursion_depth > 0:
                continue
            stop_by = 'toplevel_stop'
            stop_index = int(i)
            break
    return scope_recs, locs, {'stop_by': stop_by, 'stop_index': stop_index, 'stop_loc': stop_loc}

def _filter_scope_locs(locs: List[str], ctx: dict):
    if not locs or not isinstance(ctx, dict):
        return list(locs or [])
    try:
        from ..helpers.ast_var_include import _filter_define_locs_from_include, _filter_func_def_locs_from_include
    except Exception:
        return list(locs)
    nodes = ctx.get('nodes') or {}
    recs = ctx.get('trace_index_records') or []
    locs2 = _filter_func_def_locs_from_include(list(locs), recs, nodes, ctx)
    children_of = ctx.get('children_of') or {}
    parent_of = ctx.get('parent_of') or {}
    return _filter_define_locs_from_include(locs2, recs, nodes, children_of, parent_of, ctx)

def _extend_include_scope_from_file_head(*, stop_index: int, funcid: int, ctx: dict) -> List[str]:
    if not isinstance(ctx, dict):
        return []
    recs = ctx.get('trace_index_records') or []
    nodes = ctx.get('nodes') or {}
    if not isinstance(stop_index, int) or stop_index <= 0 or stop_index >= len(recs):
        return []
    rec = recs[int(stop_index) - 1] or {}
    try:
        from ..helpers.ast_var_include import is_include_record, include_record_funcid
    except Exception:
        return []
    if not is_include_record(rec, nodes):
        return []
    inc_funcid = include_record_funcid(rec, nodes)
    if inc_funcid is None:
        return []
    try:
        if funcid is not None and int(inc_funcid) == int(funcid):
            return []
    except Exception:
        pass
    seen = ctx.setdefault('_ast_include_extend_seen', set())
    key = (int(stop_index) - 1, int(inc_funcid))
    if key in seen:
        return []
    depth = ctx.get('_ast_include_extend_depth', 0)
    try:
        depth_i = int(depth)
    except Exception:
        depth_i = 0
    if depth_i >= 6:
        return []
    seen.add(key)
    ctx['_ast_include_extend_depth'] = depth_i + 1
    try:
        _, locs2, stop_info2 = _collect_scope_recs_and_locs_raw(
            start_idx=int(stop_index) - 1,
            funcid=int(inc_funcid),
            ctx=ctx,
        )
        stop_by2 = stop_info2.get('stop_by')
        stop_index2 = stop_info2.get('stop_index')
        if stop_by2 == 'toplevel_stop' and isinstance(stop_index2, int):
            extra = _extend_include_scope_from_file_head(stop_index=stop_index2, funcid=int(inc_funcid), ctx=ctx)
            if extra:
                locs2.extend(extra)
        return locs2
    finally:
        ctx['_ast_include_extend_depth'] = depth_i

def _extend_include_scope_from_includer(*, start_index: int, included_path: str, ctx: dict) -> List[str]:
    if not isinstance(ctx, dict):
        return []
    recs = ctx.get('trace_index_records') or []
    nodes = ctx.get('nodes') or {}
    if not isinstance(start_index, int) or start_index <= 0 or start_index >= len(recs):
        return []
    included_path = (included_path or '').strip()
    if not included_path:
        return []
    try:
        from ..helpers.ast_var_include import include_record_funcid, is_include_record
    except Exception:
        return []
    depth = ctx.get('_ast_include_includer_depth', 0)
    try:
        depth_i = int(depth)
    except Exception:
        depth_i = 0
    if depth_i >= 6:
        return []
    ctx['_ast_include_includer_depth'] = depth_i + 1
    try:
        seen = ctx.setdefault('_ast_include_includer_seen', set())
        for i in range(int(start_index) - 1, -1, -1):
            rec = recs[i] or {}
            p = (rec.get('path') or '').strip()
            if not p:
                continue
            if p == included_path:
                continue
            nxt = recs[i + 1] or {}
            p_next = (nxt.get('path') or '').strip()
            if p_next != included_path:
                continue
            if not is_include_record(rec, nodes):
                continue
            inc_funcid = include_record_funcid(rec, nodes)
            if inc_funcid is None:
                continue
            try:
                inc_funcid_i = int(inc_funcid)
            except Exception:
                continue
            key = (int(i), int(inc_funcid_i), included_path)
            if key in seen:
                continue
            seen.add(key)
            _, locs2, stop_info2 = _collect_scope_recs_and_locs_raw(
                start_idx=int(i),
                funcid=int(inc_funcid_i),
                ctx=ctx,
            )
            stop_by2 = stop_info2.get('stop_by')
            stop_index2 = stop_info2.get('stop_index')
            if stop_by2 == 'toplevel_stop' and isinstance(stop_index2, int):
                extra = _extend_include_scope_from_file_head(stop_index=int(stop_index2), funcid=int(inc_funcid_i), ctx=ctx)
                if extra:
                    locs2.extend(extra)
            locs3 = _extend_include_scope_from_includer(start_index=int(i), included_path=p, ctx=ctx)
            if locs3:
                locs2.extend(locs3)
            return locs2
        return []
    finally:
        ctx['_ast_include_includer_depth'] = depth_i

def collect_scope_recs_and_locs(*, start_idx: int, funcid: int, ctx: dict, obj_names=None):
    scope_recs, locs, stop_info = _collect_scope_recs_and_locs_raw(start_idx=start_idx, funcid=funcid, ctx=ctx)
    use_frames = _ctx_trace_frames(ctx) is not None
    if use_frames and obj_names:
        seed = resolve_object_scope(ctx=ctx, start_idx=start_idx, obj_names=obj_names)
        if seed is not None:
            try:
                extra, obj_meta = _collect_object_call_recs(
                    frames=seed['frames'], recs=seed['recs'], frame_id=seed['frame_id'],
                    obj_names=seed['names'], min_seqs=seed['min_seqs'],
                    frames_of=seed['frames_of'], ctx=ctx)
                if extra:
                    have = set(id(r) for r in (scope_recs or []))
                    for rec in extra:
                        if id(rec) in have:
                            continue
                        scope_recs.append(rec)
                        have.add(id(rec))
                    scope_recs.sort(key=lambda r: int(min((r or {}).get('seqs') or [0])))
                    for rec in extra:
                        locs.append('%s:%s' % ((rec or {}).get('path'), (rec or {}).get('line')))
                    locs = list(dict.fromkeys(locs))
                stop_info = dict(stop_info or {})
                stop_info['object_calls'] = obj_meta
                stop_info['object_names'] = sorted(seed['names'])
            except Exception as ex:
                stop_info = dict(stop_info or {})
                stop_info['object_scope_error'] = repr(ex)
    nodes = ctx.get('nodes') if isinstance(ctx, dict) else {}
    has_include_in_scope = False
    if isinstance(nodes, dict):
        for rec in scope_recs or []:
            for nid in (rec.get('node_ids') or []):
                try:
                    nid_i = int(nid)
                except Exception:
                    continue
                if ((nodes.get(nid_i) or {}).get('type') or '').strip() == 'AST_INCLUDE_OR_EVAL':
                    has_include_in_scope = True
                    break
            if has_include_in_scope:
                break
    stop_by = stop_info.get('stop_by')
    stop_index = stop_info.get('stop_index')
    use_frames = _ctx_trace_frames(ctx) is not None
    if has_include_in_scope and not use_frames and stop_by == 'toplevel_stop' and isinstance(stop_index, int):
        extra = _extend_include_scope_from_file_head(stop_index=int(stop_index), funcid=int(funcid), ctx=ctx)
        if extra:
            locs.extend(extra)
    recs = ctx.get('trace_index_records') if isinstance(ctx, dict) else None
    if (has_include_in_scope and not use_frames and isinstance(recs, list)
            and isinstance(start_idx, int) and 0 <= int(start_idx) < len(recs)):
        try:
            p0 = ((recs[int(start_idx)] or {}).get('path') or '').strip()
        except Exception:
            p0 = ''
        if p0:
            extra2 = _extend_include_scope_from_includer(start_index=int(start_idx), included_path=p0, ctx=ctx)
            if extra2:
                locs.extend(extra2)
    decl_loc = _func_decl_loc(int(funcid), ctx)
    locs = compress_consecutive(locs, ctx=ctx)
    locs = _filter_scope_locs(locs, ctx)
    if decl_loc and decl_loc not in locs:
        locs = [decl_loc] + list(locs)
    if isinstance(ctx, dict):
        existing_extra = list(ctx.get('_llm_extra_prompt_locs') or [])
        extra_prompt = list(existing_extra)
        if decl_loc and decl_loc not in extra_prompt:
            extra_prompt.append(decl_loc)
        ctx['_llm_extra_prompt_locs'] = extra_prompt
        entry = _scope_debug_summary(
            start_idx=start_idx, funcid=funcid, scope_recs=scope_recs, locs=locs,
            stop_info=stop_info, ctx=ctx, kind='ast_var_scope',
        )
        entry.update({
            'decl_loc': decl_loc,
            'locs': list(locs),
            'extra_prompt_locs_before': existing_extra,
            'extra_prompt_locs_after': extra_prompt,
            'stop_info': dict(stop_info or {}),
            'mode': 'frame' if (stop_info or {}).get('stop_by') in ('frame_call', 'frame_body') else 'legacy',
        })
        record_scope_debug(ctx, entry)
    return scope_recs, locs, stop_info

def process(taint, ctx):
    """Expand an `AST_VAR` taint by collecting prior trace locations in the same function."""
    nid = taint.get('id')
    seq = taint.get('seq')
    if nid is None or seq is None:
        return []
    if isinstance(ctx, dict):
        ctx['_llm_scope_prefer'] = 'backward'
    record_taint_source(taint, ctx)

    nodes = ctx.get('nodes') or {}
    ensure_trace_index(ctx)
    recs = ctx.get('trace_index_records') or []
    seq_to_idx = ctx.get('trace_seq_to_index') or {}
    start_seq = None
    try:
        start_seq = int(seq)
    except Exception:
        start_seq = None
    if isinstance(taint, dict) and (taint.get('_this_obj') or '').strip():
        s2 = taint.get('_this_call_seq')
        try:
            if s2 is not None and int(s2) > 0:
                start_seq = int(s2)
        except Exception:
            pass
    if start_seq is None:
        return []
    start_idx = seq_to_idx.get(start_seq)
    if start_idx is None:
        return []

    node_ids0 = (recs[start_idx] or {}).get('node_ids') or []
    cur0 = node_ids0[0] if node_ids0 else None
    funcid = (nodes.get(cur0) or {}).get('funcid') if cur0 is not None else None
    if funcid is None:
        funcid = (nodes.get(nid) or {}).get('funcid')
    if funcid is None:
        return []

    dbg = ctx.get('debug')
    step = {'id': nid, 'seq': seq, 'funcid': funcid, 'start_seq': start_seq, 'start_index': start_idx}
    stop_id = find_toplevel_stop_id(funcid, nodes)
    if stop_id is not None:
        step['stop_id_c'] = stop_id
        step['stop_id_c_line'] = (nodes.get(stop_id) or {}).get('lineno')

    obj_names = _object_names_from_taint(taint)
    scope_recs, results, stop_info = collect_scope_recs_and_locs(
        start_idx=int(start_idx), funcid=int(funcid), ctx=ctx, obj_names=obj_names)
    stop_by = stop_info.get('stop_by')
    stop_index = stop_info.get('stop_index')
    stop_loc = stop_info.get('stop_loc')
    if ctx.get('llm_scope_debug'):
        try:
            step['walk_records'] = [
                {
                    'index': (r or {}).get('index'),
                    'path': (r or {}).get('path'),
                    'line': (r or {}).get('line'),
                    'seqs': (r or {}).get('seqs'),
                }
                for r in scope_recs
            ]
        except Exception:
            pass

    if stop_by == 'funcid' and isinstance(stop_index, int) and stop_index > 0:
        calls_edges_union = ctx.get('calls_edges_union')
        if calls_edges_union is None:
            calls_edges_union = read_calls_edges_union(os.getcwd())
            ctx['calls_edges_union'] = calls_edges_union
        funcid_to_call_ids = ctx.get('_llm_funcid_to_call_ids')
        if funcid_to_call_ids is None:
            funcid_to_call_ids = build_funcid_to_call_ids(calls_edges_union)
            ctx['_llm_funcid_to_call_ids'] = funcid_to_call_ids
        call_ids = funcid_to_call_ids.get(int(funcid)) or set()
        call_loc = None
        call_id = None
        call_seq = None
        hit = find_nearest_callsite_record(set(call_ids), recs, stop_index - 1)
        if hit:
            call_index, call_id, call_loc = hit
            try:
                rec_call = recs[int(call_index)] or {}
                seqs = rec_call.get('seqs') or []
                if seqs:
                    call_seq = int(min(int(x) for x in seqs))
            except Exception:
                call_seq = None
        if call_loc is None:
            call_loc = find_nearest_callsite_locator(set(call_ids), recs, stop_index - 1)
        preamble = []
        if call_loc:
            preamble.append(call_loc)
        if stop_loc:
            preamble.append(stop_loc)
        if preamble:
            ctx.setdefault('_llm_scope_preamble_by_key', {})[(int(nid), int(seq))] = preamble
        if call_loc:
            step['callsite_loc'] = call_loc
        if call_id is not None:
            step['callsite_id'] = int(call_id)
        if call_seq is not None:
            step['callsite_seq'] = int(call_seq)
        if stop_loc:
            step['func_def_loc'] = stop_loc
        if call_id is not None and call_seq is not None and ctx.get('llm_enabled'):
            try:
                from taint_handlers.handlers.call import ast_method_call
            except Exception:
                ast_method_call = None
            if ast_method_call is not None:
                info = ast_method_call.build_call_param_arg_info(call_id, call_seq, funcid, ctx)
                if info is not None:
                    ctx['_llm_call_param_arg_info'] = info

    results = compress_consecutive(results, ctx=ctx)
    step['results_count'] = len(results)
    step['results_preview'] = results
    if isinstance(dbg, dict):
        dbg.setdefault('ast_var', []).append(step)
    ctx.setdefault('result_set', [])
    ctx['result_set'].extend(results)
    try:
        from taint_handlers.pattern.callsite_bridge import infer_call_param_arg_info_for_current
        inferred = infer_call_param_arg_info_for_current(taint, ctx)
        if isinstance(inferred, dict) and inferred:
            ctx['_llm_call_param_arg_info'] = inferred
            try:
                ctx.setdefault('pattern_func_param_arg_info', {})[int(inferred.get('callee_id'))] = inferred
            except Exception:
                pass
            try:
                bridged, dbg2 = ast_method_call.convert_param_based_taint_to_call_arg_taint(taint, inferred)
            except Exception:
                bridged, dbg2 = None, None
            ctx.setdefault('_param_bridge_debug', []).append({
                'kind': 'ast_var_scope_param_bridge',
                'source': {'id': taint.get('id'), 'seq': taint.get('seq'), 'type': taint.get('type'), 'name': taint.get('name')},
                'call_param_arg_info': dict(inferred),
                'bridged': dict(bridged) if isinstance(bridged, dict) else None,
                'bridge_dbg': dict(dbg2) if isinstance(dbg2, dict) else None,
            })
    except Exception:
        pass
    return []

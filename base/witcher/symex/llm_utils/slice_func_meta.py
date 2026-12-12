"""Function-range and parameter/argument annotations for slice prompts.

The slice prompt shows a handful of trace lines, so a reader cannot tell where
a function starts or ends, which formal parameter a caller argument binds to,
or whether a parameter is passed by reference.  This module derives that
information from the CPG (``AST_FUNC_DECL`` / ``AST_METHOD`` / ``AST_PARAM``)
and from the dynamic frame of the taint, and renders it as ``#`` comment lines
that the prompt builder can insert around the function body and at the call
site.
"""

import re

_FUNC_TYPES = ('AST_FUNC_DECL', 'AST_METHOD')
_INDEX_KEY = '_llm_slice_func_index'
_PARAM_LIST_KEY = '_llm_slice_func_param_text'
_PARAM_RE = re.compile(r'function\s+&?\s*([A-Za-z_][A-Za-z0-9_]*)?\s*\(([^)]*)\)')
_MAX_PARAM_TEXT = 240
_MAX_ARG_LINES = 8


def _norm_path(p):
    p = (p or '').strip()
    if p.startswith('/app/'):
        p = p[5:]
    if p.startswith('/'):
        p = p[1:]
    return p.replace('\\', '/').lower()


def func_index(ctx):
    """Index function declarations by node id, cached on the context."""
    if not isinstance(ctx, dict):
        return {}
    cached = ctx.get(_INDEX_KEY)
    if isinstance(cached, dict):
        return cached
    nodes = ctx.get('nodes') or {}
    idx = {}
    for nid, nx in nodes.items():
        if not isinstance(nx, dict):
            continue
        if (nx.get('type') or '').strip() not in _FUNC_TYPES:
            continue
        try:
            fid = int(nid)
        except Exception:
            continue
        name = (nx.get('name') or nx.get('code') or '').strip()
        start = nx.get('lineno')
        end = nx.get('endlineno')
        try:
            start_i = int(start) if start is not None else None
        except Exception:
            start_i = None
        try:
            end_i = int(end) if end is not None else None
        except Exception:
            end_i = None
        if start_i is None:
            continue
        idx[fid] = {
            'id': fid,
            'name': name,
            'start': start_i,
            'end': end_i,
            'classname': (nx.get('classname') or '').strip(),
        }
    if len(ctx) > 0:
        ctx[_INDEX_KEY] = idx
    return idx


def _func_file(ctx, meta):
    """Resolve the source file that owns a function node."""
    try:
        from utils.cpg_utils.graph_mapping import resolve_top_id, norm_nodes_path

        nodes = ctx.get('nodes') or {}
        parent_of = ctx.get('parent_of') or {}
        top_id_to_file = ctx.get('top_id_to_file') or {}
        top = resolve_top_id(int(meta['id']), parent_of, nodes, top_id_to_file)
        if top is not None and top in top_id_to_file:
            return norm_nodes_path(top_id_to_file[top])
    except Exception:
        pass
    return None


def match_func(ctx, name, entry_path=None):
    """Find the declaration for ``name`` (preferring the callee's file)."""
    idx = func_index(ctx) or {}
    name = (name or '').strip()
    if not name:
        return None
    want = _norm_path(entry_path) if entry_path else None
    by_name = [m for m in idx.values() if m.get('name') == name]
    if not by_name:
        return None
    if want:
        for m in by_name:
            fp = _func_file(ctx, m)
            if fp and (fp == want or fp.endswith(want) or want.endswith(fp)):
                return m
    return by_name[0]


def _read_decl_text(ctx, meta):
    """Return the function declaration text (single line), or None."""
    path = _func_file(ctx, meta)
    if not path:
        return None
    try:
        from llm_utils.prompts.prompt_utils import resolve_source_path, _source_line_cached
    except Exception:
        return None
    try:
        scope_root = ctx.get('scope_root') or '/app'
        windows_root = ctx.get('windows_root') or r'D:\files\witcher\app'
        fs = resolve_source_path(scope_root, path, windows_root=windows_root)
        for ln in range(int(meta.get('start') or 0), int(meta.get('start') or 0) + 3):
            text = (_source_line_cached(fs, ln) or '').strip()
            if not text:
                continue
            if 'function' in text and '(' in text:
                return text
            if '(' in text and len(text) > 1:
                return text
    except Exception:
        return None
    return None


def params_text(ctx, meta):
    """Return the raw parameter list text for a function."""
    if not isinstance(meta, dict):
        return ''
    cache = ctx.get(_PARAM_LIST_KEY) if isinstance(ctx, dict) else None
    if not isinstance(cache, dict):
        cache = {}
        if isinstance(ctx, dict):
            ctx[_PARAM_LIST_KEY] = cache
    fid = int(meta.get('id') or 0)
    if fid in cache:
        return cache[fid]
    text = _read_decl_text(ctx, meta) or ''
    out = ''
    m = _PARAM_RE.search(text)
    if m:
        out = (m.group(2) or '').strip()
    if len(out) > _MAX_PARAM_TEXT:
        out = out[:_MAX_PARAM_TEXT] + '...'
    cache[fid] = out
    return out


def _decl_loc(meta):
    if not isinstance(meta, dict):
        return ''
    start = meta.get('start')
    end = meta.get('end')
    if start is None:
        return ''
    if end is not None and end != start:
        return '%s-%s' % (start, end)
    return str(start)


def function_annotations(ctx, frame):
    """Build the body/call-site annotations for the taint's innermost frame.

    Returns a dict with:
      header        body section header text
      body_prelude  comment lines to insert after the body header
      end_line      comment line closing the body section
      call_site     ``path:line`` text of the call site (or '')
      arg_lines     comment lines mapping caller arguments to formals
    or None when no function information is available.
    """
    if not isinstance(frame, dict):
        return None
    name = (frame.get('func') or '').strip()
    entry_path = (frame.get('entry_path') or frame.get('include_path') or frame.get('site_path') or '').strip()
    meta = match_func(ctx, name, entry_path=entry_path) if name else None
    params = params_text(ctx, meta) if meta else ''
    path = _func_file(ctx, meta) if meta else None
    if not path:
        path = _norm_path(entry_path)
    decl = _decl_loc(meta) if meta else ''
    display_name = name or (meta.get('name') if meta else '') or ''
    if not display_name and not path:
        return None
    header = '## FUNCTION BODY'
    if path:
        if decl:
            header += ' - %s:%s' % (path, decl)
        else:
            header += ' - %s' % path
    if display_name:
        header += ' %s(%s)' % (display_name, params or '...')
    prelude = []
    if display_name:
        prelude.append('# function %s(%s)%s' % (
            display_name,
            params or '...',
            (' lines %s' % decl) if decl else '',
        ))
    site_path = (frame.get('site_path') or '').strip()
    site_path = _norm_path(site_path)
    site_line = frame.get('site_line')
    call_site = ''
    if site_path and site_line is not None:
        call_site = '%s:%s' % (site_path, site_line)
        prelude.append('# entered from %s' % call_site)
    elif site_path:
        call_site = site_path
        prelude.append('# entered from %s' % call_site)
    if frame.get('by_ref'):
        prelude.append('# returns by reference: callee writes back to the caller variable')

    arg_lines = []
    info = ctx.get('_llm_call_param_arg_info') if isinstance(ctx, dict) else None
    if isinstance(info, dict) and info.get('callee_id') is not None and meta is not None:
        try:
            same_callee = int(info.get('callee_id')) == int(meta.get('id'))
        except Exception:
            same_callee = True
        if same_callee:
            names = list(info.get('param_names') or [])
            codes = list(info.get('arg_codes') or [])
            limit = min(_MAX_ARG_LINES, max(len(names), len(codes)))
            for i in range(limit):
                pname = (names[i] if i < len(names) else '').strip()
                code = (codes[i] if i < len(codes) else '').strip()
                ref = bool(pname) and ('&$%s' % pname) in (params or '')
                label = '# arg %d -> param $%s' % (i + 1, pname or ('#%d' % (i + 1)))
                if ref:
                    label += ' (by-reference: callee may write back to this caller expression)'
                elif pname:
                    label += ' (by value)'
                if code:
                    label += ': %s' % code
                arg_lines.append(label)
            if arg_lines:
                where = (' at %s' % call_site) if call_site else ''
                arg_lines.insert(0, '# call %s(%s)%s' % (
                    display_name or 'callee', params or '...', where))
                arg_lines.append('# return value of %s() flows back to the call site' % (display_name or 'callee'))
    return {
        'header': header,
        'body_prelude': prelude,
        'end_line': ('# end of %s' % display_name) if display_name else '',
        'call_site': call_site,
        'arg_lines': arg_lines,
    }

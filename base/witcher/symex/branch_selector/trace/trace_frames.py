"""Dynamic frame tree recovered from the opcode trace.

The trace (`input/trace.log`) is a linear Zend opcode stream.  Calls and
includes are bracketed by `ZEND_EXT_FCALL_BEGIN` / `ZEND_EXT_FCALL_END`, and an
include names itself with `ZEND_INCLUDE_OR_EVAL` inside that bracket.  From
that structure we recover, per trace seq, the stack of active frames and the
included file's complete execution range.

This module only looks at the trace; CPG/AST data is not required here.
"""

import os
import threading

_FCALL_BEGIN = 'op=ZEND_EXT_FCALL_BEGIN'
_FCALL_END = 'op=ZEND_EXT_FCALL_END'
_INCLUDE = 'op=ZEND_INCLUDE_OR_EVAL'

_CACHE = {}
_CACHE_LOCK = threading.Lock()


def _parse_loc(prefix):
    """`path:line` -> (path, line) or (None, None)."""
    if ':' not in prefix:
        return None, None
    path, _, line = prefix.rpartition(':')
    try:
        return path.strip(), int(line)
    except Exception:
        return path.strip(), None


def _read_trace_lines(trace_path, max_seq=None):
    with open(trace_path, 'r', encoding='utf-8', errors='replace') as f:
        for raw in f:
            yield raw


def parse_trace_frames(trace_path, max_seq=None):
    """Parse the trace into frames + a per-seq innermost-frame array.

    Returns a dict:
      frames:    list of frame dicts (indexed by frame id)
      top_by_seq: list where index seq-1 holds the innermost frame id (-1 none)
      site_to_frames: {(path, line): [frame ids]} for include/call sites
      include_frames: [frame ids] with kind == 'include'
    """
    frames = []
    stack = []
    top_by_seq = []
    site_to_frames = {}
    include_frames = []

    def _new_frame(kind, seq, path, line):
        fid = len(frames)
        fr = {
            'id': fid,
            'kind': kind,
            'site_path': path,
            'site_line': line,
            'begin_seq': seq,
            'end_seq': None,
            'parent': stack[-1]['id'] if stack else -1,
            'depth': len(stack),
            'include_path': None,
            'include_line': None,
            'include_seq': None,
            # S86: first seq that actually executes inside the included file
            # (the ZEND_INCLUDE_OR_EVAL line); frame begin is the include
            # expression's EXT_FCALL_BEGIN and belongs to the includer.
            'content_start_seq': seq,
            'frames_below': None,
            # S50: caller-side argument info (opcode trace is authoritative).
            'sends': [],
            'cvmap': None,
            'by_ref': False,
        }
        frames.append(fr)
        site_to_frames.setdefault((path, line), []).append(fid)
        return fr

    seq = 0
    for raw in _read_trace_lines(trace_path):
        seq += 1
        if max_seq is not None and seq > max_seq:
            break
        line = raw.strip()
        if not line:
            top_by_seq.append(stack[-1]['id'] if stack else -1)
            continue
        prefix = line.split(' | ', 1)[0]
        path, ln = _parse_loc(prefix)
        top = stack[-1] if stack else None

        if _FCALL_BEGIN in line:
            fr = _new_frame('call', seq, path, ln)
            stack.append(fr)
        elif _INCLUDE in line and top is not None and top.get('kind') != 'include':
            top['kind'] = 'include'
            top['include_seq'] = seq
            top['content_start_seq'] = seq
            m = line.find('op=')
            if m >= 0:
                top['include_op'] = line[m + 3:].split(' ', 1)[0].strip() or None
            include_frames.append(top['id'])
        elif _FCALL_END in line:
            if stack:
                fr = stack.pop()
                fr['end_seq'] = seq
        elif top is not None and top.get('kind') == 'include' and top.get('include_path') is None:
            if path and path != top.get('site_path'):
                top['include_path'] = path
                top['include_line'] = ln

        # S50: caller-side sends and callee cvmap, parsed from the raw trace.
        if top is not None and top.get('kind') == 'call':
            if 'cvmap=' in line and top.get('cvmap') is None:
                m = line.find('cvmap=')
                top['cvmap'] = line[m + 6:].split(' ', 1)[0].strip() or None
            if 'op=ZEND_SEND_' in line:
                m = line.find('op=ZEND_SEND_')
                send_op = line[m + 3:].split(' ', 1)[0]
                if send_op not in top['sends']:
                    top['sends'].append(send_op)
                if send_op in ('ZEND_SEND_VAR_EX', 'ZEND_SEND_REF'):
                    top['by_ref'] = True

        # First record of a call frame that runs in another file: remember the
        # callee entry so the frame can be matched to an AST funcid later.
        if top is not None and top.get('kind') == 'call' and path and top.get('entry_path') is None:
            if path != top.get('site_path'):
                top['entry_path'] = path
                top['entry_line'] = ln
                m = line.find('func=')
                if m >= 0:
                    top['func'] = line[m + 5:].split(' ', 1)[0]

        top_by_seq.append(stack[-1]['id'] if stack else -1)

    # Close frames left open by a truncated trace.
    for fr in stack:
        fr['end_seq'] = seq
    for fr in frames:
        if fr.get('end_seq') is None:
            fr['end_seq'] = seq

    # Virtual root frame: the main script never gets a BEGIN/END bracket, so
    # statements executed directly at request level would otherwise have no
    # frame at all.  It spans the whole trace and adopts every frame that began
    # outside any bracket.
    root_id = len(frames)
    for fr in frames:
        if fr.get('parent') in (-1, None):
            fr['parent'] = root_id
            fr['depth'] = int(fr.get('depth') or 0) + 1
    frames.append({
        'id': root_id,
        'kind': 'toplevel',
        'site_path': None,
        'site_line': None,
        'begin_seq': 1,
        'end_seq': seq,
        'parent': -1,
        'depth': 0,
        'include_path': None,
        'include_line': None,
        'frames_below': None,
        'is_root': True,
    })
    for i in range(len(top_by_seq)):
        if top_by_seq[i] < 0:
            top_by_seq[i] = root_id
    return {
        'frames': frames,
        'top_by_seq': top_by_seq,
        'site_to_frames': site_to_frames,
        'include_frames': include_frames,
        'max_seq': seq,
        'trace_path': trace_path,
    }


def get_trace_frames(trace_path):
    """Cached `parse_trace_frames` result (keyed by path + mtime + size)."""
    if not trace_path or not os.path.exists(trace_path):
        return None
    try:
        st = os.stat(trace_path)
        key = (os.path.abspath(trace_path), int(st.st_mtime), int(st.st_size))
    except Exception:
        return None
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
    if hit is not None:
        return hit
    try:
        parsed = parse_trace_frames(trace_path)
    except Exception:
        return None
    with _CACHE_LOCK:
        if len(_CACHE) > 16:
            _CACHE.clear()
        _CACHE[key] = parsed
    return parsed


def frame_chain(frames, seq):
    """Chain of active frames for a seq, innermost first (ids)."""
    if not frames or seq is None:
        return []
    top = frames.get('top_by_seq') or []
    try:
        fid = top[int(seq) - 1]
    except Exception:
        return []
    out = []
    while fid is not None and fid >= 0:
        fr = frames['frames'][fid]
        out.append(fr)
        fid = fr.get('parent', -1)
    return out


def innermost_frame(frames, seq):
    chain = frame_chain(frames, seq)
    return chain[0] if chain else None


def frame_span(frames, frame_id):
    """(begin_seq, end_seq) of a frame (inclusive)."""
    fr = frames['frames'][int(frame_id)]
    return int(fr['begin_seq']), int(fr.get('end_seq') or frames.get('max_seq') or 0)

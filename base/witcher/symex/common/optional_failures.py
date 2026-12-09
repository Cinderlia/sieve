"""
Record swallowed optional failures (H2).

Many call sites deliberately keep going when an *optional* step fails (a debug
artifact cannot be written, a best-effort diagnostic fails, ...).  Swallowing
the exception with a bare `pass` makes such degradations invisible.  These call
sites should call `note_optional_failure(...)` instead: it appends one
rate-limited JSON line to `<log_dir>/optional_failures.jsonl`, so a run that
lost data can be diagnosed afterwards without flooding the logs.
"""

import json
import os
import sys
import threading
import time

_LOCK = threading.Lock()
_LAST_EMIT = {}
_DEFAULT_INTERVAL_SEC = 60.0


def _log_dir():
    base = os.environ.get("WC_LOG_DIR") or os.environ.get("SYMEX_LOG_DIR") or ""
    if not base:
        base = os.path.join(os.getcwd(), "logs")
    return base


def note_optional_failure(component, exc, *, interval_sec=_DEFAULT_INTERVAL_SEC, extra=None):
    """Append one rate-limited record for a swallowed failure.

    Returns True when a record was written, False when it was rate limited.
    """
    key = (str(component or "unknown"), type(exc).__name__)
    now = time.time()
    with _LOCK:
        prev = _LAST_EMIT.get(key, 0.0)
        if now - float(prev) < float(interval_sec or 0.0):
            return False
        _LAST_EMIT[key] = now
    record = {
        "ts": int(now),
        "component": key[0],
        "error_type": key[1],
        "error": str(exc)[:500],
    }
    if isinstance(extra, dict) and extra:
        record["extra"] = extra
    path = os.path.join(_log_dir(), "optional_failures.jsonl")
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "a", encoding="utf-8", errors="replace") as wf:
            wf.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:
        print(
            "[optional-failure] component=%s error=%s: %s"
            % (key[0], key[1], str(exc)[:200]),
            file=sys.stderr,
        )
    return True

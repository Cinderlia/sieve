"""Global branch record shared by every entry of one testloc.

The record lives in the campaign report directory (the directory witcher copies
``work/`` into, e.g. ``dvwa-SIEVE``), not under ``symex_runtime``: one runtime
belongs to a single entry, and inside one entry the same ``file:line`` is already
de-duplicated by the if registry.  The record is what lets a branch selected over
and over again across entries be retired.

Entry schema (one per "path:line"):
    selected      number of branch-selector entries (one per accepted section)
    covered       0/1, both branches confirmed executed at least once
    uncoverable   0/1, selected more than MAX_SELECTIONS times without cover
"""

import json
import os
import time
from typing import Any, Dict, Optional, Tuple

try:
    import fcntl  # type: ignore
except Exception:  # pragma: no cover - Windows
    fcntl = None

try:
    from utils.cpg_utils.graph_mapping import norm_nodes_path
except Exception:  # pragma: no cover
    norm_nodes_path = None

MAX_SELECTIONS = 10

_CACHE: Dict[str, Any] = {"path": None, "sig": None, "obj": None}


def _normalize_path(p: Any) -> str:
    s = ""
    try:
        s = str(p or "")
    except Exception:
        s = ""
    if not s:
        return ""
    if norm_nodes_path is not None:
        try:
            return str(norm_nodes_path(s))
        except Exception:
            pass
    return s.replace("\\", "/")


def find_project_root() -> Optional[str]:
    """Return the testloc directory (the one holding request_data.json)."""
    cur = os.path.abspath(os.getcwd())
    for _ in range(10):
        try:
            if os.path.isfile(os.path.join(cur, "request_data.json")):
                return cur
        except Exception:
            pass
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return None


def _campaign_report_dir(root: str) -> Optional[str]:
    """Return the campaign report directory (``<testname>-<testver>``).

    It is the directory witcher copies ``work/`` into, e.g. ``dvwa-SIEVE``.
    """
    try:
        names = sorted(os.listdir(root))
    except Exception:
        return None
    for name in names:
        ver_dir = os.path.join(root, name)
        if not os.path.isdir(os.path.join(ver_dir, "work", "symex_runtime")):
            continue
        testname = ""
        try:
            with open(os.path.join(root, "witcher_config.json"), "r", encoding="utf-8", errors="replace") as f:
                testname = str((json.load(f) or {}).get("testname") or "").strip()
        except Exception:
            testname = ""
        if testname:
            return os.path.join(ver_dir, f"{testname}-{name}")
    return None


def default_stats_path() -> str:
    env_p = os.environ.get("WC_BRANCH_STATS_PATH")
    if isinstance(env_p, str) and env_p.strip():
        return os.path.abspath(env_p.strip())
    root = find_project_root()
    if root:
        report_dir = _campaign_report_dir(root)
        if report_dir:
            return os.path.join(report_dir, "branch_stats.json")
        return os.path.join(root, "branch_stats.json")
    return os.path.join(os.getcwd(), "branch_stats.json")


def _empty_obj() -> Dict[str, Any]:
    return {"version": 1, "branches": {}}


def _sig(path: str) -> Tuple[int, int]:
    try:
        st = os.stat(path)
        return (int(st.st_mtime_ns), int(st.st_size))
    except Exception:
        return (0, 0)


def _read_obj(path: str) -> Dict[str, Any]:
    global _CACHE
    sig = _sig(path)
    if _CACHE.get("path") == path and _CACHE.get("sig") == sig and isinstance(_CACHE.get("obj"), dict):
        return _CACHE["obj"]
    obj = None
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            obj = json.load(f)
    except Exception:
        obj = None
    if not isinstance(obj, dict):
        obj = _empty_obj()
    if not isinstance(obj.get("branches"), dict):
        obj["branches"] = {}
    obj.setdefault("version", 1)
    _CACHE = {"path": path, "sig": sig, "obj": obj}
    return obj


def _save_obj(path: str, obj: Dict[str, Any]) -> None:
    global _CACHE
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
    os.replace(tmp, path)
    _CACHE = {"path": path, "sig": _sig(path), "obj": obj}


def _with_lock(path: str):
    lock_path = path + ".lock"
    try:
        os.makedirs(os.path.dirname(os.path.abspath(lock_path)) or ".", exist_ok=True)
        fp = open(lock_path, "a", encoding="utf-8", errors="replace")
    except Exception:
        fp = None
    if fp is None or fcntl is None:
        class _NoLock:
            def __enter__(self):
                return None

            def __exit__(self, exc_type, exc, tb):
                return False

        return _NoLock()

    class _Flock:
        def __enter__(self):
            try:
                fcntl.flock(fp.fileno(), fcntl.LOCK_EX)
            except Exception:
                pass
            return fp

        def __exit__(self, exc_type, exc, tb):
            try:
                fcntl.flock(fp.fileno(), fcntl.LOCK_UN)
            except Exception:
                pass
            try:
                fp.close()
            except Exception:
                pass
            return False

    return _Flock()


def _key(path: Any, line: Any) -> Optional[str]:
    fp = _normalize_path(path)
    try:
        ln = int(line)
    except Exception:
        return None
    if not fp:
        return None
    return "%s:%d" % (fp, ln)


def get_state(path: Any, line: Any, *, stats_path: Optional[str] = None) -> Dict[str, Any]:
    key = _key(path, line)
    if not key:
        return {"selected": 0, "covered": 0, "uncoverable": 0}
    p = stats_path or default_stats_path()
    obj = _read_obj(p)
    ent = (obj.get("branches") or {}).get(key)
    if not isinstance(ent, dict):
        return {"selected": 0, "covered": 0, "uncoverable": 0}
    try:
        return {
            "selected": int(ent.get("selected") or 0),
            "covered": int(ent.get("covered") or 0),
            "uncoverable": int(ent.get("uncoverable") or 0),
        }
    except Exception:
        return {"selected": 0, "covered": 0, "uncoverable": 0}


def is_covered(path: Any, line: Any, *, stats_path: Optional[str] = None) -> bool:
    return bool(get_state(path, line, stats_path=stats_path).get("covered"))


def is_uncoverable(path: Any, line: Any, *, stats_path: Optional[str] = None) -> bool:
    return bool(get_state(path, line, stats_path=stats_path).get("uncoverable"))


def record_selection(path: Any, line: Any, *, inc: int = 1, stats_path: Optional[str] = None) -> Dict[str, Any]:
    key = _key(path, line)
    if not key:
        return {"selected": 0, "covered": 0, "uncoverable": 0}
    p = stats_path or default_stats_path()
    with _with_lock(p):
        obj = _read_obj(p)
        branches = obj.setdefault("branches", {})
        ent = branches.get(key)
        if not isinstance(ent, dict):
            ent = {"selected": 0, "covered": 0, "uncoverable": 0}
        try:
            ent["selected"] = int(ent.get("selected") or 0) + max(0, int(inc))
        except Exception:
            ent["selected"] = max(0, int(inc))
        try:
            cover = int(ent.get("covered") or 0)
        except Exception:
            cover = 0
        if int(ent["selected"]) > MAX_SELECTIONS and not cover:
            ent["uncoverable"] = 1
        elif cover:
            ent["uncoverable"] = 0
        ent["updated"] = int(time.time())
        branches[key] = ent
        _save_obj(p, obj)
    return get_state(path, line, stats_path=stats_path)


def mark_covered(path: Any, line: Any, *, stats_path: Optional[str] = None) -> None:
    key = _key(path, line)
    if not key:
        return
    p = stats_path or default_stats_path()
    with _with_lock(p):
        obj = _read_obj(p)
        branches = obj.setdefault("branches", {})
        ent = branches.get(key)
        if not isinstance(ent, dict):
            ent = {"selected": 0, "covered": 0, "uncoverable": 0}
        ent["covered"] = 1
        ent["uncoverable"] = 0
        ent["updated"] = int(time.time())
        branches[key] = ent
        _save_obj(p, obj)

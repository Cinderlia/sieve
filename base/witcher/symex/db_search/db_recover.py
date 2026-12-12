"""Background undo-recovery daemon for symbolic DB mutations.

The daemon polls fuzzer sync progress and replays the recorded undo SQL for
every new mutation. Undo SQL is applied as one all-or-nothing transaction and
the per-fuzzer progress watermark only advances after a successful commit, so
a failed or interrupted recovery is retried instead of being silently lost.
"""

import glob
import json
import logging
import os
import re
import socket
import struct
import threading
import time
from typing import Any, Dict, List, Optional

from .config import DBSearchRuntimeConfig
from .debug_log import append_jsonl_event
from .runtime_bridge import resolve_db_runtime_paths
from db_query.query_executor import execute_write_transaction

try:
    from .sql_guard import is_dangerous_sql, is_undo_query
except Exception:  # pragma: no cover - fallback for partial deployments
    def is_undo_query(sql: str) -> bool:  # type: ignore
        q = str(sql or "").strip().lower()
        return q.startswith(("insert ", "update ", "delete ", "replace "))

    def is_dangerous_sql(sql: str) -> bool:  # type: ignore
        q = str(sql or "").strip().lower()
        return q.startswith(("drop ", "alter ", "truncate ", "rename "))

_LOG_PREFIX = "[db_recover]"
_SYNC_FILE_REL = os.path.join(".synced", "extsync")
_SQL_LOG_RE = re.compile(r"^(?P<fuzzer>.+?)_srcid-(?P<srcid>[^_]+)_newid-(?P<newid>[^_]+)_seq-(?P<seq>[^.]+)\.sql$")
_LOCK_NAME = "db_recover.lock"


def _safe_int(value: Any, default: int = -1) -> int:
    try:
        return int(value)
    except Exception:
        return int(default)


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False
    except Exception:
        return False


class DBRecoverDaemon(object):
    def __init__(self, runtime_cfg: DBSearchRuntimeConfig, work_dir: str, poll_interval: float = 5.0,
                 retry_interval: float = 30.0):
        self.runtime_cfg = runtime_cfg
        self.work_dir = os.path.abspath(work_dir or "")
        self.poll_interval = max(float(poll_interval), 0.5)
        self.retry_interval = max(float(retry_interval), 1.0)
        self.paths = resolve_db_runtime_paths(work_dir=self.work_dir)
        self.runtime_dir = self.paths.runtime_dir if self.paths is not None else ""
        self.recover_dir = os.path.join(self.work_dir, "symex_runtime", "meta", "db_recover")
        self.progress_path = os.path.join(self.recover_dir, "progress.json")
        self.lock_path = os.path.join(self.recover_dir, _LOCK_NAME)
        self.info_log_path = os.path.join(self.recover_dir, "info.log")
        self.error_log_path = os.path.join(self.recover_dir, "error.log")
        self._stop_event = threading.Event()
        self._thread = None
        self._logger = None
        self._error_logger = None
        self._progress = {}
        self._heartbeat_counter = 0
        self._retry_after = {}  # sql log path -> monotonic time before which we skip retrying
        self._lock_owned = False

    # ------------------------------------------------------------------ lifecycle
    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._ensure_layout()
        self._setup_logging()
        if not self._acquire_lock():
            self._info("daemon_already_running", {"lock_path": self.lock_path})
            return
        self._lock_owned = True
        self._progress = self._load_progress()
        self._thread = threading.Thread(target=self._run, name="db_recover_daemon", daemon=True)
        self._thread.start()
        self._info("daemon_started", {"work_dir": self.work_dir, "runtime_dir": self.runtime_dir,
                                      "poll_interval": self.poll_interval})

    def stop(self, timeout: float = 5.0):
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=max(float(timeout), 0.1))
        if self._lock_owned:
            self._release_lock()
        self._info("daemon_stopped", {})

    def _acquire_lock(self) -> bool:
        payload = {
            "pid": os.getpid(),
            "host": socket.gethostname(),
            "started_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        for _ in range(2):
            try:
                fd = os.open(self.lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(payload, f)
                return True
            except FileExistsError:
                holder = self._read_lock()
                if not self._lock_is_stale(holder):
                    return False
                try:
                    os.unlink(self.lock_path)
                    self._info("stale_lock_removed", {"holder": holder})
                except Exception:
                    return False
            except Exception as ex:
                self._error("lock_acquire_failed", {"error": str(ex)})
                return False
        return False

    def _read_lock(self) -> Dict[str, Any]:
        try:
            with open(self.lock_path, "r", encoding="utf-8", errors="replace") as f:
                obj = json.load(f)
            return obj if isinstance(obj, dict) else {}
        except Exception:
            return {}

    def _lock_is_stale(self, holder: Dict[str, Any]) -> bool:
        pid = _safe_int(holder.get("pid"), -1)
        if pid <= 0:
            return True
        return not _pid_alive(pid)

    def _release_lock(self):
        holder = self._read_lock()
        if _safe_int(holder.get("pid"), -1) == os.getpid():
            try:
                os.unlink(self.lock_path)
            except Exception:
                pass

    def _ensure_layout(self):
        os.makedirs(self.recover_dir, exist_ok=True)
        if self.runtime_dir:
            os.makedirs(self.runtime_dir, exist_ok=True)

    def _setup_logging(self):
        logger = logging.getLogger("witcher.db_recover.info.%s" % self.work_dir)
        logger.setLevel(logging.INFO)
        logger.propagate = False
        if not logger.handlers:
            handler = logging.FileHandler(self.info_log_path, encoding="utf-8")
            handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
            logger.addHandler(handler)
        self._logger = logger
        error_logger = logging.getLogger("witcher.db_recover.error.%s" % self.work_dir)
        error_logger.setLevel(logging.INFO)
        error_logger.propagate = False
        if not error_logger.handlers:
            handler = logging.FileHandler(self.error_log_path, encoding="utf-8")
            handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
            error_logger.addHandler(handler)
        self._error_logger = error_logger

    def _info(self, message: str, payload: Optional[Dict[str, Any]] = None):
        data = dict(payload or {})
        line = "%s %s %s" % (_LOG_PREFIX, str(message or "").strip(), json.dumps(data, ensure_ascii=False, sort_keys=True))
        if self._logger is not None:
            self._logger.info(line)

    def _error(self, message: str, payload: Optional[Dict[str, Any]] = None):
        data = dict(payload or {})
        line = "%s %s %s" % (_LOG_PREFIX, str(message or "").strip(), json.dumps(data, ensure_ascii=False, sort_keys=True))
        if self._error_logger is not None:
            self._error_logger.error(line)

    # ------------------------------------------------------------------ progress
    def _load_progress(self) -> Dict[str, Any]:
        empty = {"applied_newid_by_fuzzer": {}}
        if not os.path.isfile(self.progress_path):
            return empty
        try:
            with open(self.progress_path, "r", encoding="utf-8", errors="replace") as f:
                obj = json.load(f)
        except Exception:
            return empty
        if not isinstance(obj, dict):
            return empty
        by_fuzzer = obj.get("applied_newid_by_fuzzer")
        if not isinstance(by_fuzzer, dict):
            by_fuzzer = {}
        return {"applied_newid_by_fuzzer": {str(k): _safe_int(v, -1) for k, v in by_fuzzer.items()}}

    def _save_progress(self):
        tmp_path = self.progress_path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8", errors="replace") as f:
            json.dump(self._progress, f, ensure_ascii=False, indent=2, sort_keys=True)
        os.replace(tmp_path, self.progress_path)

    # ------------------------------------------------------------------ main loop
    def _run(self):
        while not self._stop_event.is_set():
            try:
                self._scan_once()
            except Exception as ex:
                self._error("scan_failed", {"error": str(ex)})
            self._heartbeat_counter += 1
            if self._heartbeat_counter % 12 == 1:
                self._info("heartbeat", {"known_fuzzers": sorted(list((self._progress.get("applied_newid_by_fuzzer") or {}).keys()))})
            self._stop_event.wait(self.poll_interval)

    def _scan_once(self):
        synced = self._read_synced_progresses()
        if not synced:
            self._info("no_synced_progress", {})
            return
        records = self._load_sql_records()
        if not records:
            self._info("no_sql_records", {"runtime_dir": self.runtime_dir})
            return
        for record in records:
            if self._stop_event.is_set():
                return
            fuzzer = record.get("fuzzer")
            newid = _safe_int(record.get("newid"), -1)
            if not fuzzer or newid < 0:
                continue
            synced_newid = _safe_int(synced.get(fuzzer), -1)
            if synced_newid < newid:
                continue
            applied = _safe_int((self._progress.get("applied_newid_by_fuzzer") or {}).get(fuzzer), -1)
            if newid <= applied:
                continue
            self._apply_record(record)

    def _read_synced_progresses(self) -> Dict[str, int]:
        out = {}
        pattern = os.path.join(self.work_dir, "fuzzer-*", _SYNC_FILE_REL)
        for path in glob.glob(pattern):
            fuzzer = os.path.basename(os.path.dirname(os.path.dirname(path)))
            value = self._read_extsync_value(path)
            if value is None:
                continue
            out[str(fuzzer)] = int(value)
        return out

    def _read_extsync_value(self, path: str) -> Optional[int]:
        try:
            with open(path, "rb") as f:
                data = f.read(4)
        except Exception as ex:
            self._error("read_extsync_failed", {"path": path, "error": str(ex)})
            return None
        if len(data) < 4:
            self._error("read_extsync_short", {"path": path, "size": len(data)})
            return None
        try:
            return int(struct.unpack("<I", data[:4])[0])
        except Exception as ex:
            self._error("read_extsync_unpack_failed", {"path": path, "error": str(ex)})
            return None

    # ------------------------------------------------------------------ parsing
    def _load_sql_records(self) -> List[Dict[str, Any]]:
        out = []
        if not self.runtime_dir or not os.path.isdir(self.runtime_dir):
            return out
        for name in sorted(os.listdir(self.runtime_dir)):
            if not str(name).endswith(".sql"):
                continue
            match = _SQL_LOG_RE.match(str(name))
            if not match:
                continue
            path = os.path.join(self.runtime_dir, name)
            record = self._parse_sql_record(path, match.groupdict())
            if record is not None:
                out.append(record)
        out.sort(key=lambda item: (_safe_int(item.get("newid"), -1), str(item.get("fuzzer") or ""), str(item.get("path") or "")))
        return out

    def _parse_sql_record(self, path: str, meta: Dict[str, str]) -> Optional[Dict[str, Any]]:
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                lines = [str(line or "").rstrip("\r\n") for line in f]
        except Exception as ex:
            self._error("read_sql_record_failed", {"path": path, "error": str(ex)})
            return None
        sqls = []
        undo_sqls = []
        section = "forward"
        for raw in lines:
            line = str(raw or "").strip()
            if not line:
                continue
            if line.startswith("-- undo_sql:"):
                value = line.split(":", 1)[1].strip()
                if value:
                    undo_sqls.append(value)
                continue
            if line == "-- undo_begin":
                section = "undo"
                continue
            if line == "-- undo_end":
                section = "forward"
                continue
            if line.startswith("--"):
                continue
            if section == "undo":
                undo_sqls.append(str(raw or "").strip())
            else:
                sqls.append(str(raw or "").strip())
        return {
            "path": path,
            "fuzzer": str(meta.get("fuzzer") or "").strip(),
            "srcid": str(meta.get("srcid") or "").strip(),
            "newid": _safe_int(meta.get("newid"), -1),
            "seq": str(meta.get("seq") or "").strip(),
            "sqls": [x for x in sqls if x],
            "undo_sqls": [x for x in undo_sqls if x],
        }

    # ------------------------------------------------------------------ apply
    def _apply_record(self, record: Dict[str, Any]) -> bool:
        path = str(record.get("path") or "")
        if not path:
            return False
        now = time.monotonic()
        if now < float(self._retry_after.get(path, 0.0) or 0.0):
            return False
        raw_undo = [str(x or "").strip() for x in (record.get("undo_sqls") or []) if str(x or "").strip()]
        dropped = []
        undo_sqls = []
        for sql in raw_undo:
            if is_dangerous_sql(sql) or not is_undo_query(sql):
                dropped.append(sql)
                continue
            undo_sqls.append(sql)
        ctx = {
            "fuzzer": record.get("fuzzer"),
            "newid": record.get("newid"),
            "path": path,
        }
        if dropped:
            append_jsonl_event(
                runtime_dir=self.recover_dir,
                stream="events",
                payload=dict(kind="recover_undo_sql_dropped", dropped=dropped, **ctx),
            )
        if not undo_sqls:
            self._info("skip_no_applicable_undo_sql", ctx)
            self._advance(record)
            return True
        result = execute_write_transaction(undo_sqls, self.runtime_cfg.db_config)
        append_jsonl_event(
            runtime_dir=self.recover_dir,
            stream="events",
            payload=dict(kind="recover_apply", undo_sqls=undo_sqls,
                         ok=bool(result.get("ok")), error=str(result.get("error") or ""),
                         rolled_back=bool(result.get("rolled_back")), **ctx),
        )
        if not bool(result.get("ok")):
            self._error("apply_undo_sql_failed", dict(detail=result, **ctx))
            self._retry_after[path] = time.monotonic() + self.retry_interval
            return False
        self._info("apply_undo_sql_done", dict(payload_count=len(undo_sqls), **ctx))
        self._advance(record)
        return True

    def _advance(self, record: Dict[str, Any]):
        fuzzer = str(record.get("fuzzer") or "")
        newid = _safe_int(record.get("newid"), -1)
        if fuzzer and newid >= 0:
            self._progress.setdefault("applied_newid_by_fuzzer", {})[fuzzer] = newid
            self._save_progress()


def start_db_recover_daemon(runtime_cfg: DBSearchRuntimeConfig, work_dir: str, poll_interval: float = 5.0):
    work_dir_s = os.path.abspath(work_dir or "")
    if not work_dir_s:
        return None
    if not os.path.isdir(work_dir_s):
        return None
    daemon = DBRecoverDaemon(runtime_cfg=runtime_cfg, work_dir=work_dir_s, poll_interval=poll_interval)
    daemon.start()
    if not daemon._lock_owned:
        return None
    return daemon

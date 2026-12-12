import json
import os
import signal
import subprocess
import sys
from typing import Optional
import pathlib


def _read_json_dict(path: str) -> dict:
    if not path or not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            obj = json.load(f)
    except Exception:
        return {}
    return obj if isinstance(obj, dict) else {}


def _symex_enabled_from_configs(*, witcher_config_path: str) -> bool:
    defaults = True
    wcfg = _read_json_dict(witcher_config_path)
    config_dir = os.path.dirname(os.path.abspath(witcher_config_path)) if witcher_config_path else ""
    candidates = []
    if config_dir:
        candidates.append(os.path.join(config_dir, "sieve_config.json"))
        candidates.append(os.path.join(config_dir, "symex_config.json"))
    scfg = {}
    for candidate in candidates:
        scfg = _read_json_dict(candidate)
        if scfg:
            break

    def parse_flag(raw: dict, key: str, fallback: bool) -> bool:
        if not isinstance(raw, dict) or key not in raw:
            return bool(fallback)
        value = raw.get(key)
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            norm = value.strip().lower()
            if norm in {"1", "true", "yes", "on"}:
                return True
            if norm in {"0", "false", "no", "off"}:
                return False
        return bool(fallback)

    symex_value = parse_flag(scfg, "symex_enabled", defaults)
    return parse_flag(wcfg, "symex_enabled", symex_value)

class SymexHandle:
    def __init__(self, proc, log_fp, log_path, stop_flag_path, daemon_proc=None):
        self.proc = proc
        self.log_fp = log_fp
        self.log_path = log_path
        self.stop_flag_path = stop_flag_path
        self.daemon_proc = daemon_proc


def _campaign_report_dir(work_dir: str, config_path: str) -> Optional[str]:
    """Return the directory witcher copies ``work/`` into for this campaign."""
    wd = os.path.realpath(work_dir)
    ver_dir = os.path.dirname(wd)
    testver = os.path.basename(ver_dir)
    testname = ""
    try:
        with open(config_path, "r", encoding="utf-8", errors="replace") as f:
            testname = str((json.load(f) or {}).get("testname") or "").strip()
    except Exception:
        testname = ""
    if not testname or not testver:
        return None
    base = "/results" if os.path.isdir("/results") else ver_dir
    return os.path.join(base, f"{testname}-{testver}")


def start_symex_hybrid(*, work_dir: str, config_path: str, request_data_path: str, trace_timeout: int = 30, enabled: bool = True) -> Optional[SymexHandle]:
    if not enabled:
        return None
    if not _symex_enabled_from_configs(witcher_config_path=config_path):
        return None

    symex_root = pathlib.Path(__file__).resolve().parents[1] / "symex"
    symex_main = symex_root / "main.py"
    if not symex_main.exists():
        print(f"[WC] symex main not found at {symex_main}, skip starting symex")
        return None

    wd = os.path.realpath(work_dir)
    cfg = os.path.realpath(config_path)
    req = os.path.realpath(request_data_path)

    runtime_meta_dir = os.path.join(wd, "symex_runtime", "meta")
    os.makedirs(runtime_meta_dir, exist_ok=True)
    log_path = os.path.join(runtime_meta_dir, "symex_entry.log")
    log_fp = open(log_path, "a+", encoding="utf-8")
    stop_flag_path = os.path.join(runtime_meta_dir, "stop.flag")
    runtime_cache_dir = os.path.join(wd, "symex_runtime", "skip_cache")
    os.makedirs(runtime_cache_dir, exist_ok=True)
    if_cache_path = os.path.join(runtime_cache_dir, "if_stmt_counts.json")
    try:
        if os.path.exists(if_cache_path):
            os.remove(if_cache_path)
        if os.path.exists(if_cache_path + ".lock"):
            os.remove(if_cache_path + ".lock")
    except Exception:
        pass

    cmd = [
        sys.executable,
        str(symex_main),
        "--daemon",
        "--hybrid-work-dir",
        wd,
        "--witcher-config",
        cfg,
        "--request-data",
        req,
        "--trace-timeout",
        str(int(trace_timeout)),
        "--parent-pid",
        str(os.getpid()),
    ]

    print(f"[WC] Starting symex: {' '.join(cmd)}")
    env = os.environ.copy()
    env["WC_IF_STMT_CACHE_PATH"] = if_cache_path
    report_dir = _campaign_report_dir(wd, cfg)
    if report_dir:
        env["WC_BRANCH_STATS_PATH"] = os.path.join(report_dir, "branch_stats.json")
    proc = subprocess.Popen(
        cmd,
        cwd=str(symex_root),
        stdout=log_fp,
        stderr=log_fp,
        env=env,
        close_fds=True,
        start_new_session=(os.name != "nt"),
    )
    return SymexHandle(proc, log_fp, log_path, stop_flag_path, None)


def _kill_proc_group(proc, sig) -> bool:
    """Send sig to the process group when proc is its own group leader (start_new_session)."""
    try:
        if os.name == "nt":
            return False
        return os.getpgid(proc.pid) == proc.pid and (os.killpg(proc.pid, sig) or True)
    except Exception:
        return False


def stop_symex(handle: Optional[SymexHandle]) -> None:
    if not handle:
        return
                
    proc = handle.proc
    try:
        try:
            if handle.stop_flag_path:
                with open(handle.stop_flag_path, "w") as f:
                    f.write("stop\n")
                if handle.log_fp:
                    handle.log_fp.write("[WC] stop_flag_written path=%s\n" % str(handle.stop_flag_path))
                    handle.log_fp.flush()
        except Exception:
            pass
        if proc and proc.poll() is None:
            try:
                if handle.log_fp:
                    handle.log_fp.write("[WC] wait_daemon_exit_begin pid=%s\n" % str(proc.pid))
                    handle.log_fp.flush()
                proc.wait(timeout=8)
            except Exception:
                try:
                    if handle.log_fp:
                        handle.log_fp.write("[WC] daemon_terminate pid=%s\n" % str(proc.pid))
                        handle.log_fp.flush()
                    if not _kill_proc_group(proc, signal.SIGTERM):
                        proc.terminate()
                except Exception:
                    pass
                try:
                    proc.wait(timeout=8)
                except Exception:
                    try:
                        if handle.log_fp:
                            handle.log_fp.write("[WC] daemon_kill pid=%s\n" % str(proc.pid))
                            handle.log_fp.flush()
                        if not _kill_proc_group(proc, signal.SIGKILL):
                            proc.kill()
                    except Exception:
                        pass
                    try:
                        proc.wait(timeout=5)
                    except Exception:
                        pass
    finally:
        try:
            if handle.log_fp:
                handle.log_fp.write("[WC] stop_symex_done\n")
                handle.log_fp.flush()
        except Exception:
            pass
        try:
            handle.log_fp.close()
        except Exception:
            pass

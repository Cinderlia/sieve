"""Run a generated trace script with a hard timeout and no leaked children.

The trace script is a bash wrapper around php-cgi (see prepare_symex_inputs.py).
subprocess.run(timeout=...) only kills bash, leaving the php-cgi child behind,
so each timed-out seed leaked a process. Running the script in its own session
lets us kill the whole process group instead.
"""

import os
import signal
import subprocess
import time


class TraceCommandResult(object):
    def __init__(self, returncode, stdout, stderr, timed_out):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr
        self.timed_out = timed_out


def _kill_process_group(proc):
    try:
        pgid = os.getpgid(proc.pid)
    except Exception:
        pgid = None
    if pgid is not None and pgid == proc.pid:
        try:
            os.killpg(pgid, signal.SIGTERM)
        except Exception:
            pass
        deadline = time.time() + 2.0
        while time.time() < deadline:
            if proc.poll() is not None:
                return
            time.sleep(0.05)
        try:
            os.killpg(pgid, signal.SIGKILL)
        except Exception:
            pass
    else:
        try:
            proc.terminate()
        except Exception:
            pass


def run_trace_command(cmd, cwd, timeout):
    """Run cmd like subprocess.run(..., timeout=) but reap the whole session on timeout."""
    proc = subprocess.Popen(
        cmd,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        universal_newlines=True,
        encoding="utf-8",
        errors="replace",
        start_new_session=True,
    )
    timed_out = False
    try:
        out, err = proc.communicate(timeout=max(1, int(timeout)))
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_process_group(proc)
        try:
            out, err = proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
            except Exception:
                pass
            out, err = proc.communicate()
    return TraceCommandResult(proc.returncode, out or "", err or "", timed_out)

"""Shared text-file helpers for the initial_url scanners (S83)."""

from pathlib import Path
from typing import Optional


def try_read_text(path: Path, max_file_bytes: int) -> Optional[str]:
    """Read a source file as UTF-8 text, or return None when it is unusable.

    Skips empty files, oversized files, unreadable files and binary content.
    """
    try:
        st = path.stat()
        if st.st_size <= 0:
            return None
        if st.st_size > max_file_bytes:
            return None
        data = path.read_bytes()
    except OSError:
        return None

    if b"\x00" in data:
        return None

    try:
        return data.decode("utf-8", errors="ignore")
    except Exception:
        try:
            return data.decode(errors="ignore")
        except Exception:
            return None

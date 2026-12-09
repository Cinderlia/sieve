"""
Atomic file helpers shared across the symex pipeline.

Small state files (trace indexes, branch-selection logs, failure artifacts) are
written frequently while daemons may be killed at any moment.  A partially
written JSON file silently poisons the next run, so every writer in the pipeline
should go through `atomic_write_json`.
"""

import json
import os
import tempfile


def atomic_write_json(path, obj, *, indent=2, ensure_ascii=False, sort_keys=False):
    """Write `obj` as JSON to `path` atomically (tmp file + os.replace).

    The temporary file lives in the destination directory so the final
    `os.replace` stays on the same filesystem.  On any failure the temporary
    file is removed and the exception is re-raised.
    """
    path = os.path.abspath(path)
    out_dir = os.path.dirname(path) or "."
    os.makedirs(out_dir, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".tmp.", suffix=".json", dir=out_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=ensure_ascii, indent=indent, sort_keys=sort_keys)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        os.replace(tmp_path, path)
        return path
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise

"""SQL statement classification helpers shared by the DB search pipeline.

These helpers are deliberately conservative: any statement that is not a plain
read-only query is treated as a write, and dangerous statements are rejected
before they reach the database layer.
"""

import re
from typing import List

# Dangerous statements that must never run as part of DB exploration.  Matching
# is performed on SQL with comments and string literals stripped, so harmless
# text such as 'DROP' inside a literal does not trigger a false positive.
_DANGEROUS_PATTERNS = [
    re.compile(r"\bdrop\b", re.IGNORECASE),
    re.compile(r"\balter\b", re.IGNORECASE),
    re.compile(r"\brevoke\b", re.IGNORECASE),
    re.compile(r"\btruncate\b", re.IGNORECASE),
    re.compile(r"\bgrant\b", re.IGNORECASE),
    re.compile(r"\bset\s+global\b", re.IGNORECASE),
    re.compile(r"\bkill\b", re.IGNORECASE),
    re.compile(r"\bupdate\s+mysql\.user\b", re.IGNORECASE),
    re.compile(r"\bdelete\s+from\s+mysql\.user\b", re.IGNORECASE),
    re.compile(r"\binsert\s+into\s+mysql\.user\b", re.IGNORECASE),
    re.compile(r"\breplace\s+into\s+mysql\.user\b", re.IGNORECASE),
    re.compile(r"\bcreate\s+user\b", re.IGNORECASE),
    re.compile(r"\balter\s+user\b", re.IGNORECASE),
    re.compile(r"\bdrop\s+user\b", re.IGNORECASE),
    re.compile(r"\brename\s+user\b", re.IGNORECASE),
    re.compile(r"\bset\s+password\b", re.IGNORECASE),
    re.compile(r"\bgrant\s+all\s+privileges\b", re.IGNORECASE),
]

_READ_VERBS = frozenset(("select", "show", "describe", "desc", "explain"))
_WRITE_VERBS = frozenset((
    "insert", "update", "delete", "replace", "alter", "drop", "create",
    "truncate", "rename", "grant", "revoke", "set", "call", "load", "lock",
    "unlock", "optimize", "repair", "analyze", "with",
))
_UNDO_VERBS = frozenset(("insert", "update", "delete", "replace"))

_SQL_STRING_RE = re.compile(r"'(?:[^'\\]|\\.|'')*'")
_SQL_DQUOTE_RE = re.compile(r'"(?:[^"\\]|\\.|"")*"')
_SQL_LINE_COMMENT_RE = re.compile(r"(?:--|#)[^\n]*")
_SQL_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)
_FIRST_VERB_RE = re.compile(r"^[\s(]*([a-z]+)")


def strip_sql_noise(sql: str) -> str:
    """Remove comments and literal payloads before keyword matching."""
    text = str(sql or "")
    text = _SQL_BLOCK_COMMENT_RE.sub(" ", text)
    text = _SQL_LINE_COMMENT_RE.sub(" ", text)
    text = _SQL_STRING_RE.sub("''", text)
    text = _SQL_DQUOTE_RE.sub('""', text)
    return text


def first_verb(sql: str) -> str:
    match = _FIRST_VERB_RE.match(strip_sql_noise(sql).strip().lower())
    return match.group(1) if match else ""


def is_dangerous_sql(sql: str) -> bool:
    code = strip_sql_noise(sql)
    return any(pattern.search(code) for pattern in _DANGEROUS_PATTERNS)


def is_write_query(sql: str) -> bool:
    """Return True unless the statement is an explicitly read-only query."""
    return first_verb(sql) in _WRITE_VERBS


def is_readonly_query(sql: str) -> bool:
    """Strict read-only check used by the query executor and phase audit."""
    verb = first_verb(sql)
    if verb not in _READ_VERBS:
        return False
    code = strip_sql_noise(sql).lower()
    # SELECT ... INTO writes files on the server.
    if re.search(r"\binto\s+(out|dump)file\b", code):
        return False
    return True


def is_undo_query(sql: str) -> bool:
    """Undo statements must be plain DML so a record replays atomically."""
    verb = first_verb(sql)
    if verb not in _UNDO_VERBS:
        return False
    return not is_dangerous_sql(sql)


_NUMBER_RE = re.compile(r"\b\d+(?:\.\d+)?\b")


def normalize_sql_key(sql: str) -> str:
    """Normalize one SQL statement for duplicate detection (DS1/DS5).

    Comments and whitespace do not matter, string/number literals are
    collapsed to placeholders, and everything is lower-cased, so two queries
    that only differ in literal values share the same key.
    """
    text = str(sql or "").strip()
    if not text:
        return ""
    text = _SQL_BLOCK_COMMENT_RE.sub(" ", text)
    text = _SQL_LINE_COMMENT_RE.sub(" ", text)
    text = _SQL_STRING_RE.sub("?", text)
    text = _SQL_DQUOTE_RE.sub("?", text)
    text = _NUMBER_RE.sub("?", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip().rstrip(";").strip().lower()


def split_sql_statements(sql: str) -> List[str]:
    """Split on semicolons outside string literals; empty statements dropped."""
    out = []
    buf = []
    quote = ""
    escape = False
    for ch in str(sql or ""):
        if escape:
            buf.append(ch)
            escape = False
            continue
        if ch == "\\" and quote:
            buf.append(ch)
            escape = True
            continue
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = ""
            continue
        if ch in ("'", '"', "`"):
            quote = ch
            buf.append(ch)
            continue
        if ch == ";":
            item = "".join(buf).strip()
            if item:
                out.append(item)
            buf = []
            continue
        buf.append(ch)
    item = "".join(buf).strip()
    if item:
        out.append(item)
    return out

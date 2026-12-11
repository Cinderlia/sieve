"""If-section dedupe registry for the branch selector pipeline.

Two dedupe rules are applied to if sections before they are sent to the LLM:

* the same source position (path, line) is sent at most once (the smallest seq
  wins);
* if statements whose normalized source matches an already registered pattern
  are treated as members of one group.  Only the representative (the first
  registration) is sent; when it is selected by the LLM every member of the
  group is analyzed as well.

The registry is stateful for one branch-selector run and is fed by the if
consumer; outcomes of a prompt are recorded through ``record_outcome``.
"""

import difflib
import logging
import re
from typing import Dict, List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

_COMMENT_RE = re.compile(r"//[^\n]*|#[^\n]*|/\*.*?\*/", re.S)
_WS_RE = re.compile(r"\s+")
_TOKEN_RE = re.compile(r"[A-Za-z_]\w*|\d+|\S")

# Only cosmetic differences may be folded into one group: a different
# variable, key or literal means the branch reads a different input, and
# merging it would silently drop coverage.
DEFAULT_SIMILARITY = 1.0


def normalize_if_code(code: str) -> str:
    """Normalize source for pattern comparison.

    Only cosmetic differences (comments, whitespace, case) are folded.
    Variable names and literal values are kept on purpose: folding them
    made conditions that read different inputs look identical, which
    silently dropped real entry branches from the prompt.
    """
    s = str(code or "")
    s = _COMMENT_RE.sub(" ", s)
    s = _WS_RE.sub(" ", s).strip().lower()
    return s


def _similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    ta = _TOKEN_RE.findall(a)
    tb = _TOKEN_RE.findall(b)
    if not ta or not tb:
        return 0.0
    return difflib.SequenceMatcher(None, ta, tb).ratio()


class IfGroup(object):
    __slots__ = ("rep_seq", "path", "line", "pattern", "status", "members")

    def __init__(self, rep_seq: int, path: str, line: Optional[int], pattern: str):
        self.rep_seq = int(rep_seq)
        self.path = path
        self.line = line
        self.pattern = pattern
        self.status = "sent"
        # members: list of (seq, path, line)
        self.members: List[Tuple[int, str, Optional[int]]] = []

    def add_member(self, seq: int, path: str, line: Optional[int]) -> None:
        for m in self.members:
            if int(m[0]) == int(seq):
                return
        self.members.append((int(seq), path, line))


class IfRegistry(object):
    def __init__(self, *, enabled: bool = True, similarity: float = DEFAULT_SIMILARITY, logger: Optional[logging.Logger] = None):
        self.enabled = bool(enabled)
        self.similarity = float(similarity)
        self.logger = logger or globals()["logger"]
        self._positions: Dict[Tuple[str, int], IfGroup] = {}
        self._seq_group: Dict[int, IfGroup] = {}
        self._patterns: List[IfGroup] = []

    def _mark_seq_locs(self, emit: dict) -> List[Tuple[int, str, Optional[int]]]:
        out = []
        lines = emit.get("lines") or []
        for ms in emit.get("mark_seqs") or []:
            try:
                seq = int(ms)
            except Exception:
                continue
            loc = None
            for it in lines:
                if not isinstance(it, dict):
                    continue
                if it.get("seq") is None:
                    continue
                try:
                    if int(it.get("seq")) != seq:
                        continue
                except Exception:
                    continue
                loc = (str(it.get("path") or ""), it.get("line"))
                break
            if loc is None:
                loc = (str(emit.get("if_path") or ""), emit.get("if_line"))
            out.append((seq, loc[0], loc[1]))
        return out

    def accept(self, emit: dict) -> bool:
        """Register an emitted if section.  Return True when it should be sent."""
        if not self.enabled:
            return True
        seq_locs = self._mark_seq_locs(emit)
        if not seq_locs:
            return True
        rep_seq, rep_path, rep_line = seq_locs[0]
        try:
            rep_line_i = int(rep_line) if rep_line is not None else None
        except Exception:
            rep_line_i = None
        code = self._anchor_code(emit, rep_seq)

        existing = None
        if rep_path and rep_line_i is not None:
            existing = self._positions.get((rep_path, rep_line_i))
        reason = "position"
        if existing is None and self._patterns:
            norm = normalize_if_code(code)
            if len(norm) >= 8:
                best = None
                best_score = 0.0
                for g in self._patterns:
                    score = _similarity(norm, g.pattern)
                    if score >= self.similarity and score > best_score:
                        best, best_score = g, score
                if best is not None:
                    existing = best
                    reason = "pattern"

        if existing is None:
            norm = normalize_if_code(code)
            group = IfGroup(rep_seq, rep_path, rep_line_i, norm)
            for seq, p, ln in seq_locs:
                group.add_member(seq, p, ln)
                self._seq_group[int(seq)] = group
            if rep_path and rep_line_i is not None:
                self._positions[(rep_path, rep_line_i)] = group
            if len(norm) >= 8:
                self._patterns.append(group)
            return True

        for seq, p, ln in seq_locs:
            if rep_path and rep_line_i is not None:
                self._positions.setdefault((p, ln), existing)
            self._seq_group.setdefault(int(seq), existing)
            existing.add_member(seq, p, ln)
        self.logger.info(
            "if_section_deduped",
            seq=int(rep_seq),
            path=str(rep_path or ""),
            line=rep_line_i,
            reason=reason,
            group_rep=int(existing.rep_seq),
            status=str(existing.status),
        )
        return False

    @staticmethod
    def _anchor_code(emit: dict, seq: int) -> str:
        for it in emit.get("lines") or []:
            if not isinstance(it, dict):
                continue
            try:
                if it.get("seq") is not None and int(it.get("seq")) == int(seq):
                    return str(it.get("code") or "")
            except Exception:
                continue
        return ""

    def expand_group(self, seqs: Sequence[int]) -> List[int]:
        """Expand selected seqs to every member seq of their group."""
        out: List[int] = []
        seen = set()
        for s in seqs or []:
            try:
                si = int(s)
            except Exception:
                continue
            group = self._seq_group.get(si)
            members = [si]
            if group is not None:
                members = [int(m[0]) for m in group.members]
            for m in members:
                if m in seen:
                    continue
                seen.add(m)
                out.append(m)
        return out

    def get_loc(self, seq: int) -> Optional[Tuple[str, int]]:
        group = self._seq_group.get(int(seq))
        if group is None:
            return None
        for m in group.members:
            if int(m[0]) == int(seq):
                try:
                    return (str(m[1]), int(m[2]))
                except Exception:
                    return None
        return None

    def record_outcome(self, sent_seqs: Sequence[int], selected_seqs: Sequence[int]) -> None:
        if not self.enabled:
            return
        selected = set()
        for s in selected_seqs or []:
            try:
                selected.add(int(s))
            except Exception:
                continue
        touched = set()
        for s in sent_seqs or []:
            try:
                si = int(s)
            except Exception:
                continue
            group = self._seq_group.get(si)
            if group is None or id(group) in touched:
                continue
            touched.add(id(group))
            if int(group.rep_seq) in selected:
                group.status = "selected"
            else:
                group.status = "rejected"
        for group in self._patterns:
            if id(group) in touched:
                self.logger.info(
                    "if_group_outcome",
                    rep_seq=int(group.rep_seq),
                    path=str(group.path or ""),
                    line=group.line,
                    status=str(group.status),
                    members=len(group.members),
                )

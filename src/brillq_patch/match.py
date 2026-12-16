"""Locating a hunk in a file.

The cascade tries progressively looser comparisons (exact, trailing
whitespace, typographic punctuation, indentation, then fuzzy similarity) and
stops at the first tier that finds the lines. A tier that finds them in more
than one place does not guess: it narrows the candidates with anchors, an end
of file marker or the line number from the hunk header (only within a small
tolerance) and rejects the hunk as ambiguous when one place cannot be proven.
"""

from __future__ import annotations

import difflib
from collections.abc import Callable
from dataclasses import dataclass, field

from .model import Closest, Hunk, Options
from .normalize import TIERS, indent, leading_ws


@dataclass
class Match:
    start: int
    length: int
    strategy: str
    reindent: bool = False


@dataclass
class Miss:
    reason: str
    candidates: tuple[int, ...] = ()
    message: str = ""


@dataclass
class FileIndex:
    """File lines plus cached normalized views."""

    lines: list[str]
    _keyed: dict[str, list[str]] = field(default_factory=dict)
    _positions: dict[str, dict[str, list[int]]] = field(default_factory=dict)

    def keyed(self, name: str, key: Callable[[str], str]) -> list[str]:
        if name not in self._keyed:
            self._keyed[name] = [key(line) for line in self.lines]
        return self._keyed[name]

    def positions(self, name: str, key: Callable[[str], str]) -> dict[str, list[int]]:
        if name not in self._positions:
            table: dict[str, list[int]] = {}
            for pos, value in enumerate(self.keyed(name, key)):
                table.setdefault(value, []).append(pos)
            self._positions[name] = table
        return self._positions[name]


def find_all(index: FileIndex, needle: list[str], name: str, key: Callable[[str], str]) -> list[int]:
    if not needle:
        return []
    keyed = index.keyed(name, key)
    wanted = [key(line) for line in needle]
    size = len(wanted)
    first = wanted[0]
    starts = index.positions(name, key).get(first, [])
    found = []
    for start in starts:
        if start + size <= len(keyed) and keyed[start : start + size] == wanted:
            found.append(start)
    return found


def line_ratio(a: str, b: str) -> float:
    if a == b:
        return 1.0
    if not a or not b:
        return 0.0
    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    if matcher.real_quick_ratio() < 0.5 or matcher.quick_ratio() < 0.5:
        return 0.0
    return matcher.ratio()


def window_score(
    keyed: list[str],
    start: int,
    wanted: list[str],
    kinds: list[str],
    options: Options,
    misread: list[str] | None = None,
) -> float | None:
    """Average similarity of a window, or None when a line is too different.

    ``misread`` holds, for removed lines, the text the line would have if the
    model had dropped the diff prefix of a context line that starts with "-".
    Such a window is refused, because the "removed" line is really context.
    """
    total = 0.0
    for offset, (expected, kind) in enumerate(zip(wanted, kinds)):
        actual = keyed[start + offset]
        if kind == "-" and misread is not None and actual == misread[offset] and actual != expected:
            return None
        ratio = line_ratio(actual, expected)
        floor = options.min_removed_similarity if kind == "-" else options.min_line_similarity
        if ratio < floor:
            return None
        total += ratio
    return total / len(wanted)


def anchor_positions(index: FileIndex, anchors: tuple[str, ...], cursor: int) -> list[int]:
    """Positions of the last anchor line, each anchor found after the previous one."""
    keyed = index.keyed("indentation", indent)
    starts: list[int] | None = None
    for anchor in anchors:
        key = indent(anchor)
        if not key:
            continue
        begins = [cursor] if starts is None else [pos + 1 for pos in starts]
        found: set[int] = set()
        for begin in begins:
            for pos in range(begin, len(keyed)):
                line = keyed[pos]
                if line == key or (len(key) >= 4 and line.startswith(key)):
                    found.add(pos)
        starts = sorted(found)
        if not starts:
            return []
    return starts or []


def _narrow(
    candidates: list[int], hunk: Hunk, index: FileIndex, size: int, options: Options, cursor: int
) -> tuple[int | None, str]:
    if hunk.anchors:
        anchors = anchor_positions(index, hunk.anchors, cursor)
        if anchors:
            chosen = set()
            for anchor in anchors:
                after = [c for c in candidates if c > anchor]
                if after:
                    chosen.add(after[0])
            if len(chosen) == 1:
                return chosen.pop(), "anchor"
    if hunk.at_eof:
        tail = [c for c in candidates if c + size == len(index.lines)]
        if len(tail) == 1:
            return tail[0], "end_of_file"
    if hunk.old_start is not None and hunk.old_start > 0:
        expected = hunk.old_start - 1
        near = [c for c in candidates if abs(c - expected) <= options.hint_tolerance]
        if len(near) == 1:
            return near[0], "line_hint"
        ranked = sorted(candidates, key=lambda c: abs(c - expected))
        if len(ranked) >= 2:
            first, second = abs(ranked[0] - expected), abs(ranked[1] - expected)
            if (
                first <= options.hint_radius
                and second >= first + options.hint_separation
                and second >= 4 * first
            ):
                return ranked[0], "nearest_line_hint"
    return None, ""


def locate(
    index: FileIndex, hunk: Hunk, options: Options, cursor: int = 0, ordered: bool = True
) -> Match | Miss:
    before = list(hunk.before)
    size = len(before)
    if size == 0:
        return _locate_insertion(index, hunk, options, cursor)

    for name, key in TIERS:
        found = find_all(index, before, name, key)
        if not found:
            continue
        pool = [pos for pos in found if pos >= cursor] if ordered else found
        if not pool:
            pool = found
        if len(pool) == 1:
            return Match(pool[0], size, name, reindent=name == "indentation")
        chosen, how = _narrow(pool, hunk, index, size, options, cursor)
        if chosen is not None:
            return Match(chosen, size, f"{name}+{how}", reindent=name == "indentation")
        return Miss(
            "ambiguous",
            tuple(pos + 1 for pos in pool),
            f"the lines to replace occur {len(pool)} times",
        )

    if options.fuzzy and sum(1 for line in before if line.strip()) >= 2:
        return _fuzzy(index, hunk, before, options, cursor if ordered else 0)
    return Miss("not_found", (), "the lines to replace were not found")


def _locate_insertion(index: FileIndex, hunk: Hunk, options: Options, cursor: int) -> Match | Miss:
    lines = index.lines
    if hunk.anchors:
        anchors = anchor_positions(index, hunk.anchors, cursor)
        if len(anchors) == 1:
            return Match(anchors[0] + 1, 0, "anchor")
        if len(anchors) > 1:
            return Miss("ambiguous", tuple(a + 1 for a in anchors),
                        "the anchor line occurs more than once")
    if hunk.at_eof:
        return Match(len(lines), 0, "end_of_file")
    if not lines or (len(lines) == 1 and lines[0] == ""):
        return Match(0, len(lines), "empty_file")
    if options.trust_line_numbers and hunk.old_start is not None:
        return Match(min(max(hunk.old_start, 0), len(lines)), 0, "line_number")
    return Miss("no_context", (), "the hunk only adds lines and has no unchanged lines around it")


def _fuzzy(index: FileIndex, hunk: Hunk, before: list[str], options: Options, cursor: int) -> Match | Miss:
    keyed = index.keyed("indentation", indent)
    wanted = [indent(line) for line in before]
    kinds = [op.kind for op in hunk.ops if op.kind != "+"]
    misread = [indent("-" + line) for line in before]
    size = len(wanted)
    scored: list[tuple[float, int]] = []
    for start in range(0, len(keyed) - size + 1):
        score = window_score(keyed, start, wanted, kinds, options, misread)
        if score is not None and score >= options.min_similarity:
            scored.append((score, start))
    if not scored:
        return Miss("not_found", (), "the lines to replace were not found")
    picked: list[tuple[float, int]] = []
    for score, pos in sorted(scored, key=lambda item: (-item[0], item[1])):
        if all(abs(pos - other) >= size for _, other in picked):
            picked.append((score, pos))
    preferred = [item for item in picked if item[1] >= cursor] or picked
    best_score, best = preferred[0]
    close = [pos for score, pos in preferred if best_score - score < options.fuzzy_margin]
    if len(close) == 1:
        return Match(best, size, f"fuzzy({best_score:.2f})", reindent=True)
    chosen, how = _narrow(sorted(close), hunk, index, size, options, cursor)
    if chosen is None:
        return Miss("ambiguous", tuple(sorted(pos + 1 for pos in close)),
                    "the lines to replace are similar to more than one place")
    return Match(chosen, size, f"fuzzy+{how}", reindent=True)


def closest(index: FileIndex, hunk: Hunk, limit: int = 3) -> Closest | None:
    """Best near miss for explaining a rejection."""
    before = list(hunk.before)
    if not before or not index.lines:
        return None
    keyed = index.keyed("indentation", indent)
    wanted = [indent(line) for line in before]
    size = len(wanted)
    best: tuple[float, int] | None = None
    if len(keyed) < size:
        return None
    for start in range(0, len(keyed) - size + 1):
        ratios = [line_ratio(keyed[start + k], wanted[k]) for k in range(size)]
        score = sum(ratios) / size
        if best is None or score > best[0]:
            best = (score, start)
    if best is None or best[0] < 0.3:
        return None
    score, start = best
    differences = []
    for k in range(size):
        actual = index.lines[start + k]
        if indent(actual) != wanted[k]:
            differences.append((before[k], actual))
        if len(differences) >= limit:
            break
    return Closest(start + 1, score, differences)


# --------------------------------------------------------------------------- re-indentation

TAB = 4


def _cols(ws: str, tab: int = TAB) -> int:
    return sum(tab if ch == "\t" else 1 for ch in ws)


def _render(columns: int, tabs: bool, tab: int = TAB) -> str:
    if tabs:
        return "\t" * (columns // tab) + " " * (columns % tab)
    return " " * columns


def _majority(
    pairs: list[tuple[str, str] | None], kinds: list[str], kind: str
) -> tuple[str, str] | None:
    """A reference pair whose indentation shift is shared by most lines of ``kind``.

    One damaged line (for example a context line that lost a space) must not
    decide the indentation of every added line.
    """
    refs = [pair for pair, k in zip(pairs, kinds) if k == kind and pair is not None]
    if not refs:
        return None
    shifts: dict[int, list[tuple[str, str]]] = {}
    for file_ws, patch_ws in refs:
        shifts.setdefault(_cols(file_ws) - _cols(patch_ws), []).append((file_ws, patch_ws))
    best = max(shifts.values(), key=len)
    if len(best) * 2 > len(refs):
        return best[0]
    return None


def _nearest(
    pairs: list[tuple[str, str] | None], kinds: list[str], i: int, kind: str
) -> tuple[str, str] | None:
    """Closest reference pair of the given op kind, looking back first, then forward."""
    for j in range(i - 1, -1, -1):
        if kinds[j] == kind and pairs[j] is not None:
            return pairs[j]
    for j in range(i + 1, len(pairs)):
        if kinds[j] == kind and pairs[j] is not None:
            return pairs[j]
    return None


def reindent_ops(hunk: Hunk, window: list[str]) -> list[str | None]:
    """Return, per op, the text to emit for added lines (None for other ops).

    Each added line is shifted by the indentation difference measured on the
    nearest removed line (the model's copy of the lines it replaces), or on the
    nearest unchanged line when nothing is removed.
    """
    pairs: list[tuple[str, str] | None] = []
    pos = 0
    for op in hunk.ops:
        if op.kind == "+":
            pairs.append(None)
            continue
        file_line = window[pos]
        pos += 1
        if op.text.strip() and file_line.strip():
            pairs.append((leading_ws(file_line), leading_ws(op.text)))
        else:
            pairs.append(None)
    kinds = [op.kind for op in hunk.ops]
    common = _majority(pairs, kinds, "-") or _majority(pairs, kinds, " ")
    result: list[str | None] = []
    for i, op in enumerate(hunk.ops):
        if op.kind != "+":
            result.append(None)
            continue
        ref = common or _nearest(pairs, kinds, i, "-") or _nearest(pairs, kinds, i, " ")
        if ref is None or not op.text.strip():
            result.append(op.text)
            continue
        file_ws, patch_ws = ref
        if file_ws == patch_ws:
            result.append(op.text)
            continue
        delta = _cols(file_ws) - _cols(patch_ws)
        own = leading_ws(op.text)
        columns = max(0, _cols(own) + delta)
        result.append(_render(columns, "\t" in file_ws) + op.text[len(own):])
    return result

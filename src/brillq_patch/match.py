"""Locating a hunk in a file.

The cascade tries progressively looser comparisons (exact, trailing
whitespace, typographic punctuation, indentation, then fuzzy similarity) and
stops at the first tier that finds the lines. A tier that finds them in more
than one place does not guess: it narrows the candidates with anchors, an end
of file marker or the line number from the hunk header (an exact one, or one
that is close to a single place while all others are far away) and rejects the
hunk as ambiguous when one place cannot be proven.
White space alone does not decide between two places: a patch that lost a level of
indentation reads exactly like a place that is less deep. So the same words with other
white space count as a second place, and a line number or an anchor has to agree.
The order of the hunks proves nothing, because models do not keep to it.
"""

from __future__ import annotations

import difflib
import itertools
import re
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from .model import Closest, Hunk, Options
from .normalize import TIERS, exact, indent, leading_ws

WORD = re.compile(r"\w+")
TOKEN = re.compile(r"\w+|[^\w\s]")
DEFINITION = re.compile(
    r"^(?:\w+ ){0,3}(def|class|function|func|fn|struct|interface|enum|trait|impl|type|module) \w"
)
# Lines that do not end the block an anchor opens, although they are not indented deeper:
# closing brackets, an opening brace on its own line, comments, preprocessor lines and
# access labels.
CONTINUES = re.compile(r"^\s*([)\]}{]|#|//|/\*|\*|(public|private|protected)\b[\w ]*:\s*$)")
LONG_LINE = 1000
WORK = 3_000_000  # steps of one comparison, about half a second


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
    _words: set[str] | None = None
    _characters: set[str] | None = None

    def ending(self, start: int, removed: int, number: int) -> str:
        """What added line ``number`` at ``start`` needs at its end to be like the line that it replaces,
        or else like the line above it. Only a file with both kinds of line ends makes a difference."""
        near = start + min(number, removed - 1) if removed else max(start - 1, 0)
        return "\r" if self.lines and self.lines[near].endswith("\r") else ""

    @property
    def words(self) -> set[str]:
        if self._words is None:
            self._words = {word for line in self.lines for word in WORD.findall(line)}
        return self._words

    @property
    def characters(self) -> set[str]:
        """Every character that occurs in the file."""
        if self._characters is None:
            self._characters = set().union(*self.lines)
        return self._characters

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


def _ends(a: Sequence[str], b: Sequence[str]) -> tuple[int, int]:
    """How much two texts or lists of lines have in common at the start, and at the end of what is left."""
    shorter = min(len(a), len(b))
    head = next((i for i in range(shorter) if a[i] != b[i]), shorter)
    return head, next((i for i in range(shorter - head) if a[-1 - i] != b[-1 - i]), shorter - head)


def shared(old: Sequence[str], new: Sequence[str]) -> list[tuple[int, int, int]]:
    """What two lists of lines, or two texts, have in common: where each piece begins in both, and its length.

    These are the pieces that difflib finds. Where the same few lines stand again and again it
    would search for minutes, so after a fixed amount of work only the start and the end of
    the places that are left are compared.
    """
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    often = Counter(new)
    steps = [0, *itertools.accumulate(1 + often[item] for item in old)]
    left = WORK
    places = [(0, len(old), 0, len(new))]
    found: list[tuple[int, int, int]] = []
    while places:
        i, i_end, j, j_end = places.pop()
        left -= steps[i_end] - steps[i]
        if i == i_end or j == j_end:
            continue
        if left < 0:
            head, tail = _ends(old[i:i_end], new[j:j_end])
            found += (i, j, head), (i_end - tail, j_end - tail, tail)
            continue
        a, b, size = matcher.find_longest_match(i, i_end, j, j_end)
        if size:
            found.append((a, b, size))
            places += (i, a, j, b), (a + size, i_end, b + size, j_end)
    return sorted(piece for piece in found if piece[2])


def line_ratio(a: str, b: str) -> float:
    if a == b:
        return 1.0
    if not a or not b:
        return 0.0
    if max(len(a), len(b)) > LONG_LINE:
        # Comparing long (minified) lines in full takes minutes; a common start and end
        # give a lower bound of the same measure.
        return 2 * sum(_ends(a, b)) / (len(a) + len(b))
    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    if matcher.real_quick_ratio() < 0.5 or matcher.quick_ratio() < 0.5:
        return 0.0
    return matcher.ratio()


def _slip(typed: str, meant: str) -> bool:
    """Whether ``typed`` is ``meant`` with one character lost, doubled or swapped."""
    if len(typed) == len(meant):
        diff = [i for i, (x, y) in enumerate(zip(typed, meant)) if x != y]
        return len(diff) == 2 and diff[1] == diff[0] + 1 and typed[diff[0]] == meant[diff[1]] \
            and typed[diff[1]] == meant[diff[0]]
    longer, shorter = sorted((typed, meant), key=len, reverse=True)
    return len(longer) == len(shorter) + 1 and any(
        longer[:i] + longer[i + 1 :] == shorter for i in range(len(longer)))


def _about_something_else(expected: str, actual: str, index: FileIndex) -> bool:
    """Whether an unchanged line differs from the file because it means another place.

    A misspelt line is close to what the file says. A line that stands elsewhere in
    the file, that defines something else or that differs in a number or in a name
    the file knows belongs to another place, however similar the rest is.
    """
    if TOKEN.findall(expected) == TOKEN.findall(actual):
        return False
    if expected in index.positions("indentation", indent):
        return True
    known = set(WORD.findall(actual))
    said = set(WORD.findall(expected))
    joined = re.sub(r"\W", "", actual)
    rest = known - said
    for word in said - known:
        if word in joined or any(_slip(word, other) for other in known):
            continue
        bare = re.sub(r"\d", "", word)
        if any(bare == re.sub(r"\d", "", other) for other in rest):
            return True
        if DEFINITION.match(expected) or (len(word) >= 3 and word in index.words):
            return True
    return False


def _same_code(expected: str, actual: str, index: FileIndex, added: set[str]) -> bool:
    """Whether a line to remove is the line in the file but for spacing and misspelt words.

    Other values, operators or names mean that the file holds code the patch does not
    know about, and removing it would lose it.
    """
    ours, theirs = TOKEN.findall(expected), TOKEN.findall(actual)
    if len(ours) != len(theirs):
        return False
    for word, other in zip(ours, theirs):
        if word == other:
            continue
        if not (_slip(word, other) and len(word) >= 4 and word.isidentifier()):
            return False
        if re.sub(r"\D", "", word) != re.sub(r"\D", "", other):
            return False
        if word in index.words or word in added:
            return False
    return True


def window_score(
    index: FileIndex,
    start: int,
    wanted: list[str],
    kinds: list[str],
    options: Options,
    misread: list[str],
    added: set[str],
) -> float | None:
    """Average similarity of a window, or None when a line is too different.

    ``misread`` holds, for removed lines, the text the line would have if the
    model had dropped the diff prefix of a context line that starts with "-".
    Such a window is refused, because the "removed" line is really context.
    """
    keyed = index.keyed("indentation", indent)
    total = 0.0
    for offset, (expected, kind) in enumerate(zip(wanted, kinds)):
        actual = keyed[start + offset]
        if actual == expected:
            total += 1.0
            continue
        if kind == "-" and actual == misread[offset]:
            return None
        ratio = line_ratio(actual, expected)
        floor = options.min_removed_similarity if kind == "-" else options.min_line_similarity
        if ratio < floor:
            return None
        if kind == "-" and not _same_code(expected, actual, index, added):
            return None
        if kind != "-" and _about_something_else(expected, actual, index):
            return None
        total += ratio
    return total / len(wanted)


def _columns(line: str) -> int:
    return _cols(leading_ws(line))


def _block_end(index: FileIndex, start: int) -> int:
    """End (exclusive) of the block opened by the line at ``start``; ``start + 1`` if it opens none."""
    depth = _columns(index.lines[start])
    end = start + 1
    for pos in range(start + 1, len(index.lines)):
        line = index.lines[pos]
        if not line.strip():
            continue
        if _columns(line) > depth:
            end = pos + 1
        elif not CONTINUES.match(line):
            break
        elif line.lstrip()[0] in ")]}{":
            end = pos + 1
    return end


def _anchor_lines(index: FileIndex, key: str, begin: int, end: int) -> list[int]:
    keyed = index.keyed("indentation", indent)
    whole = [pos for pos in range(begin, end) if keyed[pos] == key]
    if whole or len(key) < 4:
        return whole
    # An anchor may leave out the end of the line, but not of a word, unless the tool that
    # wrote it cuts long headings.
    boundary = r"(?!\w)" if key[-1].isalnum() or key[-1] == "_" else ""
    pattern = re.compile(re.escape(key) + ("" if len(key) >= 40 else boundary))
    return [pos for pos in range(begin, end) if pattern.match(keyed[pos])]


def anchor_blocks(index: FileIndex, anchors: tuple[str, ...]) -> list[tuple[int, int]]:
    """Line and block end of the last anchor, each anchor found inside the one before it."""
    blocks = [(-1, len(index.lines))]
    named = False
    for anchor in anchors:
        key = indent(anchor)
        if not WORD.search(key):
            continue
        named = True
        inner: dict[int, int] = {}
        reached = 0
        for start, end in blocks:
            stop = end if end > start + 1 else len(index.lines)
            for pos in _anchor_lines(index, key, max(start + 1, reached), stop):
                inner[pos] = _block_end(index, pos)
            reached = max(reached, stop)
        blocks = sorted(inner.items())
    return blocks if named else []


def _anchored(index: FileIndex, hunk: Hunk, size: int, found: list[int]) -> tuple[bool, list[int]]:
    """Whether the file has the anchor of the hunk, and the places in ``found`` that it speaks for.

    Such a place repeats the anchor line, lies in its block or in the blank lines after it, or follows
    a plain line that opens no block. Below a heading of git the hunk may also begin with the line that
    ends the block, because git names the nearest heading above its first line.
    """
    blocks = []
    for line, end in anchor_blocks(index, hunk.anchors):
        last = end
        while last < len(index.lines) and not index.lines[last].strip():
            last += 1
        blocks.append((line, len(index.lines) if end == line + 1 else last + hunk.section))
    inside = [pos for pos in found
              if any(pos <= line < pos + size or line < pos < end for line, end in blocks)]
    return bool(blocks), inside


def _by_line_number(candidates: list[int], hunk: Hunk, options: Options) -> tuple[int | None, str]:
    if hunk.old_start is None or hunk.old_start <= 0:
        return None, ""
    expected = hunk.old_start - 1
    ranked = sorted(candidates, key=lambda c: abs(c - expected))
    if len(ranked) >= 2:
        first, second = abs(ranked[0] - expected), abs(ranked[1] - expected)
        # A number that is not exact is wrong by an unknown amount, so then the next
        # place has to be far away.
        if first == 0 and second > options.hint_tolerance:
            return ranked[0], "line_hint"
        if (
            first <= options.hint_radius
            and second >= first + options.hint_separation
            and second >= 4 * first
        ):
            return ranked[0], "nearest_line_hint"
    return None, ""


def choose(
    found: list[int], hunk: Hunk, index: FileIndex, size: int, options: Options, similar: bool = False
) -> tuple[int, str] | Miss:
    """The one place meant among ``found``, with what decided it, or the reason why none is."""
    anchored, inside = _anchored(index, hunk, size, found)
    places = tuple(pos + 1 for pos in found)
    if anchored and not inside and hunk.old_start is None:
        # Without line numbers the anchor is the patch's own word for where the change goes.
        return Miss("not_found", places, f"the lines to replace occur only outside {hunk.anchors[-1]!r}")
    if not any(line.strip() for line in hunk.before) and size < len(index.lines):
        return _choose_blank(found, inside, hunk, index, size, options)
    if len(found) == 1:
        return found[0], ""
    numbered, how = _by_line_number(found, hunk, options)
    if len(inside) == 1:
        if how != "line_hint" or numbered == inside[0]:
            return inside[0], "anchor"
    else:
        pool = inside or found
        tail = [pos for pos in pool if pos + size == len(index.lines)]
        if hunk.at_eof and tail:
            return tail[0], "end_of_file"
        if inside:
            numbered, how = _by_line_number(inside, hunk, options)
        if numbered is not None:
            return numbered, how
    if similar:
        return Miss("ambiguous", places, "the lines to replace are similar to more than one place")
    return Miss("ambiguous", places, f"the lines to replace occur {len(found)} times")


def _choose_between_depths(
    shown: list[int], others: list[int], hunk: Hunk, index: FileIndex, size: int, options: Options
) -> tuple[int, str] | Miss:
    """Like ``choose`` when the lines stand in ``shown`` as the patch has them and in ``others``
    with other white space.

    The white space speaks for ``shown``, but not alone: the line number has to be near that
    place and not near another one, or the section heading has to name it. Another place is
    meant only when the number is exactly its own and every place in ``shown`` is far away.
    Without a line number an anchor or the end of the file decides.
    """
    places = sorted([*shown, *others])
    if hunk.old_start is None:
        choice = choose(places, hunk, index, size, options)
        if not isinstance(choice, Miss) or choice.reason != "ambiguous":
            return choice
    else:
        expected = hunk.old_start - 1
        away = min(abs(pos - expected) for pos in others)
        named = _anchored(index, hunk, size, places)[1]
        heading_agrees = len(named) == 1 and named[0] in shown
        here = choose(shown, hunk, index, size, options)
        nearness = (0, options.hint_tolerance, options.hint_radius)
        if not isinstance(here, Miss) and (
            (away and heading_agrees) or any(abs(here[0] - expected) <= near < away for near in nearness)
        ):
            return here
        if away == 0 and not heading_agrees and _far(shown, expected, options):
            return expected, "line_hint"
    times = "once" if len(others) == 1 else f"{len(others)} times"
    return Miss("ambiguous", tuple(pos + 1 for pos in places),
                f"the lines to replace occur {len(places)} times, {times} with other white space")


def _far(places: list[int], expected: int, options: Options) -> bool:
    return all(abs(pos - expected) > options.hint_radius for pos in places)


def _choose_blank(
    found: list[int], inside: list[int], hunk: Hunk, index: FileIndex, size: int, options: Options
) -> tuple[int, str] | Miss:
    """Like ``choose`` for a hunk that shows only blank lines, which prove nothing by themselves."""
    if hunk.old_start is not None:
        if options.trust_line_numbers and hunk.old_start - 1 in found:
            return hunk.old_start - 1, "line_number"
    elif len(inside) == 1 and not hunk.section:
        return inside[0], "anchor"
    elif hunk.at_eof and found[-1] + size == len(index.lines):
        return found[-1], "end_of_file"
    return Miss("no_context", tuple(pos + 1 for pos in found),
                "the hunk shows only blank lines around the change")


def _named(strategy: str, how: str) -> str:
    return f"{strategy}+{how}" if how else strategy


def locate(index: FileIndex, hunk: Hunk, options: Options) -> Match | Miss:
    before = list(hunk.before)
    size = len(before)
    if size == 0:
        return _locate_insertion(index, hunk, options)
    for name, key in TIERS:
        found = find_all(index, before, name, key)
        if found:
            others: list[int] = []
            if not options.trust_indentation and any(line.strip() for line in before):
                others = sorted({*find_all(index, before, "indentation", indent)} - {*found})
            choice = (_choose_between_depths(found, others, hunk, index, size, options) if others
                      else choose(found, hunk, index, size, options))
            if isinstance(choice, Miss):
                return choice
            tier = name if choice[0] in found else "indentation"
            return Match(choice[0], size, _named(tier, choice[1]), reindent=tier == "indentation")
    if options.fuzzy and sum(1 for line in before if line.strip()) >= 2:
        return _fuzzy(index, hunk, before, options)
    return Miss("not_found", (), "the lines to replace were not found")


def _locate_insertion(index: FileIndex, hunk: Hunk, options: Options) -> Match | Miss:
    lines = index.lines
    if hunk.anchors and not hunk.section and hunk.old_start is None:
        blocks = anchor_blocks(index, hunk.anchors)
        if len(blocks) == 1:
            return Match(blocks[0][0] + 1, 0, "anchor")
        if len(blocks) > 1:
            return Miss("ambiguous", tuple(line + 1 for line, _ in blocks),
                        "the anchor line occurs more than once")
    if hunk.at_eof:
        return Match(len(lines), 0, "end_of_file")
    if not lines or (len(lines) == 1 and exact(lines[0]) == ""):
        return Match(0, len(lines), "empty_file")
    if options.trust_line_numbers and hunk.old_start is not None:
        return Match(min(max(hunk.old_start, 0), len(lines)), 0, "line_number")
    return Miss("no_context", (), "the hunk only adds lines and has no unchanged lines around it")


def _fuzzy(index: FileIndex, hunk: Hunk, before: list[str], options: Options) -> Match | Miss:
    keyed = index.keyed("indentation", indent)
    wanted = [indent(line) for line in before]
    kinds = [op.kind for op in hunk.ops if op.kind != "+"]
    misread = [indent("-" + line) for line in before]
    added = {word for op in hunk.ops if op.kind == "+" for word in WORD.findall(op.text)}
    size = len(wanted)
    scored: list[tuple[float, int]] = []
    for start in range(0, len(keyed) - size + 1):
        score = window_score(index, start, wanted, kinds, options, misread, added)
        if score is not None and score >= options.min_similarity:
            scored.append((score, start))
    if not scored:
        return Miss("not_found", (), "the lines to replace were not found")
    picked: list[tuple[float, int]] = []
    for score, pos in sorted(scored, key=lambda item: (-item[0], item[1])):
        if all(abs(pos - other) >= size for _, other in picked):
            picked.append((score, pos))
    best_score = picked[0][0]
    close = sorted(pos for score, pos in picked if best_score - score < options.fuzzy_margin)
    choice = choose(close, hunk, index, size, options, similar=True)
    if not isinstance(choice, Miss) and hunk.old_start is not None:
        shown = [pos for pos in close if _as_deep_as_shown(index, pos, before)]
        exactly = choice[0] == hunk.old_start - 1 and _far(shown, choice[0], options)
        if shown and choice[0] not in shown and not exactly:
            choice = Miss("ambiguous", tuple(pos + 1 for pos in close),
                          "the lines to replace are similar to more than one place")
    if isinstance(choice, Miss):
        return choice
    return Match(choice[0], size, _named(f"fuzzy({best_score:.2f})", choice[1]), reindent=True)


def _as_deep_as_shown(index: FileIndex, start: int, before: list[str]) -> bool:
    return all(leading_ws(index.lines[start + offset]) == leading_ws(line)
               for offset, line in enumerate(before) if line.strip())


def _likely_starts(keyed: list[str], wanted: list[str], keep: int = 25) -> list[int]:
    """The windows that share most words with ``wanted``, so that only these are compared in full."""
    size = len(wanted)
    count = len(keyed) - size + 1
    if count <= keep:
        return list(range(count))
    telling = sorted(range(size), key=lambda k: -len(wanted[k]))[:12]
    words = [set(WORD.findall(line)) for line in keyed]
    scores = [0.0] * count
    for k in telling:
        mine = set(WORD.findall(wanted[k]))
        if mine:
            for start in range(count):
                shared = len(mine & words[start + k])
                if shared:
                    scores[start] += 2 * shared / (len(mine) + len(words[start + k]))
    return sorted(sorted(range(count), key=lambda start: -scores[start])[:keep])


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
    for start in _likely_starts(keyed, wanted):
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
            differences.append((exact(before[k]), exact(actual)))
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
    """A reference pair whose indentation shift is shared by the lines of ``kind``, all but one at most.

    One damaged line (for example a context line that lost a space) must not
    decide the indentation of every added line. When more lines disagree there is
    no common shift: a model that wraps lines in a new block shows them indented
    deeper, and the line that opens the block stays where the lines before it are.
    """
    refs = [pair for pair, k in zip(pairs, kinds) if k == kind and pair is not None]
    if not refs:
        return None
    shifts: dict[int, list[tuple[str, str]]] = {}
    for file_ws, patch_ws in refs:
        shifts.setdefault(_cols(file_ws) - _cols(patch_ws), []).append((file_ws, patch_ws))
    best = max(shifts.values(), key=len)
    if len(best) * 2 > len(refs) and len(best) >= len(refs) - 1:
        return best[0]
    return None


def _scale(pairs: list[tuple[str, str] | None]) -> tuple[int, int, int] | None:
    """(file columns, patch columns, factor) when the patch uses a smaller indentation unit."""
    points = sorted({(_cols(pair[1]), _cols(pair[0])) for pair in pairs if pair is not None})
    if len(points) < 2:
        return None
    (patch_0, file_0), (patch_1, file_1) = points[0], points[-1]
    if patch_1 == patch_0 or (file_1 - file_0) % (patch_1 - patch_0):
        return None
    factor = (file_1 - file_0) // (patch_1 - patch_0)
    if factor < 2 or any(file_0 + factor * (p - patch_0) != f for p, f in points):
        return None
    return file_0, patch_0, factor


def _beside(
    pairs: list[tuple[str, str] | None], kinds: list[str], i: int, kind: str
) -> list[tuple[str, str]]:
    """Reference pairs of the given op kind next to op ``i``: the one before it, then the one after it."""
    found = []
    for side in (range(i - 1, -1, -1), range(i + 1, len(pairs))):
        pair = next((pairs[j] for j in side if kinds[j] == kind and pairs[j] is not None), None)
        if pair is not None:
            found.append(pair)
    return found


def _reference(
    pairs: list[tuple[str, str] | None], kinds: list[str], i: int
) -> tuple[str, str] | None:
    """The pair whose indentation shift the added line ``i`` follows.

    Removed lines are the model's copy of what the added lines replace, so they come first.
    Without them the unchanged lines on both sides decide. When these disagree and one stands
    in the file as deep as the patch shows it, the patch shows the depth of the file here and
    the other line is damaged.
    """
    removed = _majority(pairs, kinds, "-") or next(iter(_beside(pairs, kinds, i, "-")), None)
    if removed is not None:
        return removed
    beside = _beside(pairs, kinds, i, " ")
    shifts = [_cols(file_ws) - _cols(patch_ws) for file_ws, patch_ws in beside]
    if len(set(shifts)) < 2:
        return beside[0] if beside else None
    return beside[shifts.index(0)] if 0 in shifts else _majority(pairs, kinds, " ") or beside[0]


def reindent_ops(hunk: Hunk, window: list[str]) -> list[str | None]:
    """Return, per op, the text to emit for added lines (None for other ops).

    Each added line is shifted by the indentation difference measured on the
    removed lines, or on the unchanged lines next to it when nothing is removed.
    When the patch indents by a smaller unit than the file, the unit of the file
    is used.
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
    scale = _scale(pairs)
    result: list[str | None] = []
    for i, op in enumerate(hunk.ops):
        if op.kind != "+":
            result.append(None)
            continue
        ref = _reference(pairs, kinds, i)
        if ref is None or not op.text.strip():
            result.append(op.text)
            continue
        file_ws, patch_ws = ref
        if file_ws == patch_ws and scale is None:
            result.append(op.text)
            continue
        own = leading_ws(op.text)
        if scale is not None:
            columns = max(0, scale[0] + scale[2] * (_cols(own) - scale[1]))
        else:
            columns = max(0, _cols(own) + _cols(file_ws) - _cols(patch_ws))
        result.append(_render(columns, "\t" in file_ws) + op.text[len(own):])
    return result

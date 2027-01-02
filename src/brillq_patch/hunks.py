"""Where each change of a patch goes in a text, and what it does there."""

from __future__ import annotations

import itertools
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace

from .characters import Evidence, Settled, settle
from .match import FileIndex, Match, Miss, choose, closest, find_all, locate, reindent_ops
from .model import NO_DIFFERENCE, FileEdit, Hunk, HunkResult, Op, Options, Reason, Status, counted
from .normalize import TIERS, exact, indent

DEFAULT = Options()
# Lines that stand in so many places that finding one proves nothing.
COMMONPLACE = re.compile(
    r"^\W*(?:(?:return|break|continue|pass|else|end|try|finally|do|then|fi|done|begin)\b\W*)?"
    r"(?:(?:None|True|False|null|true|false|self|this|\d)\W*)?$"
)


@dataclass
class Body:
    """The lines of a text and what is needed to write them back.

    A line that ends with CRLF keeps its CR, so lines the patch does not touch come out byte for byte.
    """

    lines: list[str]
    final: bool
    open_end: bool = False

    @classmethod
    def of(cls, text: str) -> Body:
        lines = text.split("\n")
        final = lines[-1] == ""
        if final:
            lines.pop()
        # The last line has no ending; it gets the common one in case lines follow it.
        marked = sum(line.endswith("\r") for line in lines)
        open_end = not final and marked > 0 and marked * 2 >= len(lines) - 1
        if open_end:
            lines[-1] += "\r"
        return cls(lines, final and bool(lines), open_end)

    def render(self, lines: list[str], final: bool) -> str:
        if not lines:
            return ""
        text = "\n".join(lines)
        if final:
            return text + "\n"
        return text.removesuffix("\r") if self.open_end or self.final else text


def same_lines(one: list[str], other: list[str]) -> bool:
    return list(map(exact, one)) == list(map(exact, other))


@dataclass
class Job:
    """What the placing of the hunks of one file has to know.

    ``proven`` says that the file is the very version the diff was made from, ``changed`` that it
    is another one, so that line numbers cannot choose between equal places. ``open_end`` says
    that the last line of the file has no ending and got one here. ``drift`` is how far the
    place of the last hunk was from its line number.
    """

    options: Options
    edit: FileEdit
    evidence: Evidence = field(default_factory=Evidence)
    proven: bool = False
    changed: bool = False
    open_end: bool = False
    final: bool = True
    drift: int = 0

    def __post_init__(self) -> None:
        if self.changed:
            self.options = replace(self.options, hint_tolerance=max(self.options.hint_tolerance, self.options.hint_separation))

    @property
    def exactly(self) -> bool:
        return self.proven or self.options.mode == "exact"

    def stands(self, hunk: Hunk, index: FileIndex, start: int) -> bool:
        """Whether the file has the lines that the hunk shows at ``start`` exactly as shown, line ends included."""
        before = hunk.before
        if start < 0 or start + len(before) > len(index.lines):
            return False
        for pos, text in enumerate(before, start):
            line = index.lines[pos]
            if self.open_end and pos == len(index.lines) - 1:
                line = exact(line)
            if text != line and (self.edit.well_formed or exact(line) != text):
                return False
        return True


@dataclass
class _Piece:
    """Lines that go out of the file at one place, and the lines that take their place."""

    start: int
    removed: int
    added: list[str]


@dataclass
class _Change:
    """What a hunk does to the file: the lines it shows, from ``start`` on, and its pieces."""

    start: int
    length: int
    pieces: list[_Piece]

    def spots(self, piece: _Piece) -> list[int]:
        """The spots a piece alters.

        Line n is spot 4n. Lines added between two lines the hunk shows are at the spot
        before the next line; next to only one shown line they stay on its side, so that
        hunks that meet there keep their order.
        """
        if piece.removed:
            return [4 * line for line in range(piece.start, piece.start + piece.removed)]
        after_shown = piece.start > self.start
        before_shown = piece.start < self.start + self.length
        return [4 * piece.start - 2 + (before_shown - after_shown)]

    @property
    def altered(self) -> list[int]:
        return [spot for piece in self.pieces for spot in self.spots(piece)]

    @property
    def shown(self) -> range:
        """Every spot the hunk speaks about."""
        spots = [*self.altered, *([4 * self.start, 4 * (self.start + self.length - 1)] if self.length else [])]
        return range(min(spots), max(spots) + 1)

    def put_into(self, lines: list[str], offset: int = 0) -> list[str]:
        out = list(lines)
        for piece in reversed(self.pieces):
            out[piece.start - offset : piece.start - offset + piece.removed] = piece.added
        return out


def _ends_agree(hunk: Hunk, window: list[str], match: Match, index: FileIndex, job: Job) -> bool:
    """Whether the line ends of a well-formed diff are those of the file, so that its own line ends are meant."""
    if not job.edit.well_formed:
        return False
    last = len(index.lines) - 1 if job.open_end else -1
    return all(text.endswith("\r") == line.endswith("\r")
               for pos, (text, line) in enumerate(zip(hunk.before, window), match.start) if pos != last)


def _change(hunk: Hunk, window: list[str], match: Match, index: FileIndex, job: Job) -> tuple[_Change, Settled, bool]:
    added = [op.text if op.kind == "+" else None for op in hunk.ops]
    own_ends = _ends_agree(hunk, window, match, index, job)
    settled = Settled(added)
    if not job.exactly:
        if match.reindent:
            added = reindent_ops(hunk, window)
        settled = settle(hunk, window, added, index, job.evidence)
    change = _Change(match.start, match.length, [])
    pos = match.start
    piece: _Piece | None = None
    for op, text in zip(hunk.ops, settled.lines):
        if op.kind == " ":
            piece = None
            pos += 1
            continue
        if piece is None:
            piece = _Piece(pos, 0, [])
            change.pieces.append(piece)
        if op.kind == "-":
            piece.removed += 1
            pos += 1
        else:
            piece.added.append(text if text is not None else op.text)
    if match.strategy == "empty_file" and piece is not None:
        piece.removed = match.length  # a file of blank lines counts as empty, so they make room
    for piece in () if own_ends else change.pieces:
        piece.added = [exact(line) + index.ending(piece.start, piece.removed, number) for number, line in enumerate(piece.added)]
    return change, settled, own_ends


def _tiers(options: Options) -> Sequence[tuple[str, Callable[[str], str]]]:
    """The ways to compare lines: in the exact mode only the first."""
    return TIERS[:1] if options.mode == "exact" else TIERS


def _telling(ops: Iterable[Op]) -> bool:
    return any(not COMMONPLACE.match(op.text) for op in ops)


def _shows_its_result(hunk: Hunk) -> bool:
    """Whether finding the lines the hunk leaves behind proves that it was applied.

    Every change has to be visible in them: by a line it adds that does not stand
    everywhere, or by the unchanged lines on both sides, which touch only after it.
    """
    runs = [(kind, list(ops)) for kind, ops in itertools.groupby(hunk.ops, key=lambda op: op.kind == " ")]
    for i, (unchanged, ops) in enumerate(runs):
        if unchanged or _telling(op for op in ops if op.kind == "+"):
            continue
        if not (0 < i < len(runs) - 1 and _telling(runs[i - 1][1]) and _telling(runs[i + 1][1])):
            return False
    return True


def _already_applied(index: FileIndex, hunk: Hunk, options: Options) -> Match | None:
    """The one place where the file holds the result of the hunk."""
    after = list(hunk.after)
    if not after or not _shows_its_result(hunk):
        return None
    for name, key in _tiers(options):
        found = find_all(index, after, name, key)
        if found:
            choice = choose(found, hunk, index, len(after), options)
            return None if isinstance(choice, Miss) else Match(choice[0], len(after), name)
    return None


def _already_there(index: FileIndex, hunk: Hunk, match: Match, options: Options) -> Match | None:
    """The result of the hunk around the place found for it.

    A hunk that only adds lines at its end or start still finds its place after it
    has been applied, and would add them again.
    """
    after = list(hunk.after)
    if match.strategy == "line_number":
        return None  # the caller vouches for the line numbers
    if len(after) <= match.length or " " == hunk.ops[0].kind == hunk.ops[-1].kind:
        return None
    telling = _telling(op for op in hunk.ops if op.kind == "+")
    end = match.start + match.length
    if end == len(index.lines) and hunk.ops[0].kind != "+":
        return None  # the added lines go to the end of the file, and nothing follows there yet
    for name, key in _tiers(options):
        for pos in find_all(index, after, name, key):
            last = pos + len(after)
            # A line that stands everywhere counts only where nothing can follow it.
            if pos <= match.start and last >= end and (
                    telling or (last == len(index.lines) and _telling(hunk.ops))):
                return Match(pos, len(after), name)
    return None


_TIER_RANK = {"exact": 0, "trailing_whitespace": 1, "unicode": 2, "indentation": 3}


def _rank(result: Match | Miss) -> int:
    if isinstance(result, Miss):
        return 9
    tier = result.strategy.split("+", 1)[0]
    return _TIER_RANK.get(tier, 4)


def _with_prefix_restored(hunk: Hunk) -> Hunk | None:
    """Read context lines as if the model had dropped the one-space diff prefix.

    A context line written as ``    x`` is parsed as prefix ``" "`` plus
    ``"   x"``. When the model omitted prefixes, the real line is ``"    x"``.
    """
    if not any(op.kind == " " and not op.assumed for op in hunk.ops):
        return None
    ops = tuple(
        Op(" ", " " + op.text) if op.kind == " " and not op.assumed else op for op in hunk.ops
    )
    return replace(hunk, ops=ops)


def _trimmed(hunk: Hunk) -> Hunk | None:
    if not hunk.trailing_assumed:
        return None
    ops = hunk.ops[: len(hunk.ops) - hunk.trailing_assumed]
    if not any(op.kind != "+" for op in ops) and not any(op.kind != " " for op in ops):
        return None
    return replace(hunk, ops=ops)


def _without_blank_edges(hunk: Hunk) -> Iterable[tuple[Hunk, str]]:
    """The hunk without the blank unchanged lines at its edges, each time with a note that says so.

    Models round a change off with a blank line that the file does not have there. First the
    end is left out, then the start as well; then the same without trailing text that has no
    diff prefix.
    """
    trimmed = _trimmed(hunk)
    for whole in (hunk, trimmed) if trimmed else (hunk,):
        blank = [op.kind == " " and not op.text.strip() for op in whole.ops]
        if all(blank):
            continue
        start, end = blank.index(False), len(blank) - blank[::-1].index(False)
        for ops in dict.fromkeys((whole.ops[:end], whole.ops[start:end])):
            if len(ops) < len(whole.ops) and any(op.kind != "+" and op.text.strip() for op in ops):
                note = (f"ignored {counted(len(whole.ops) - len(ops), 'blank unchanged line')} at the edge of the "
                        "change, which the file does not have")
                if whole is trimmed:
                    note += f", and {counted(hunk.trailing_assumed, 'trailing line')} without a diff prefix"
                yield replace(whole, ops=ops), note


def _left_as_is(hunk: Hunk, window: list[str], start: int) -> str:
    """A note about unchanged lines that read differently in the file, or an empty string.

    A model may change a line and still show it as unchanged. The file keeps its own line,
    and whoever sent the patch has to know that.
    """
    shown = [op for op in hunk.ops if op.kind != "+"]
    kept = [str(number) for number, (op, line) in enumerate(zip(shown, window), start + 1)
            if op.kind == " " and indent(op.text) != indent(line)]
    if not kept:
        return ""
    if len(kept) == 1:
        return f"left line {kept[0]} as it is, although the patch shows it differently"
    return f"left lines {', '.join(kept)} as they are, although the patch shows them differently"


def _applied_nearer(index: FileIndex, hunk: Hunk, match: Match, options: Options) -> Match | None:
    """The result of the hunk at the place its line number names, when the lines it
    replaces were found only somewhere else: a twin of the place that was changed before."""
    if hunk.old_start is None or match.strategy == "line_number" or not _shows_its_result(hunk):
        return None
    expected = hunk.old_start - 1
    # The place may be deeper than the patch shows, so the white space does not count here.
    found = find_all(index, list(hunk.after), "indentation", indent)
    pos = min(found, key=lambda p: abs(p - expected), default=None)
    if pos is None or abs(pos - expected) + options.hint_tolerance >= abs(match.start - expected):
        return None
    return Match(pos, len(hunk.after), "indentation")


def _exact_place(index: FileIndex, hunk: Hunk, job: Job) -> Match | Miss:
    """The place where the file has the lines of the hunk exactly as shown: the one that the line
    number names, or else the only one."""
    size = len(hunk.before)
    numbered = hunk.old_start is not None and job.edit.well_formed
    expected = (hunk.old_start or 0) + job.drift - (size > 0)
    if not size:
        if not numbered:
            return locate(index, hunk, job.options)
        if not hunk.old_start:
            return Miss("not_found", (), "the diff was made for an empty file") if index.lines else Match(0, 0, "exact")
        # Nothing but the line number says where the lines go.
        trusted = job.options.trust_line_numbers and not job.changed and job.drift == 0 and _numbers_agree(job.edit)
        if (job.proven or trusted) and expected <= len(index.lines):
            return Match(expected, 0, "exact")
        return Miss("no_context", (), "the hunk shows no line of the file, so nothing but its line number says where it belongs")
    found = [start for start in range(len(index.lines) - size + 1) if job.stands(hunk, index, start)]
    if numbered and expected in found and not job.changed:
        found = [expected]
    if len(found) > 1:
        where = "" if not numbered else ", and the file is not the version that the diff was made from" if job.changed \
            else f", but not at line {expected + 1}"
        return Miss("ambiguous", tuple(pos + 1 for pos in found),
                    f"the lines to replace occur {len(found)} times{where}")
    if not found:
        return Miss("not_found", (), "the file does not contain these lines exactly as the patch shows them")
    if numbered and hunk is job.edit.hunks[-1]:
        at_end = found[0] + size == len(index.lines)
        if at_end and not job.final and not job.edit.old_no_newline:
            return Miss("not_found", (), "the file ends without a newline, and the patch shows one")
        if job.edit.old_no_newline and (job.final or not at_end):
            return Miss("not_found", (), "the patch shows a last line without a newline, and the file has none")
    return Match(found[0], size, "exact")


def _numbers_agree(edit: FileEdit) -> bool:
    """Whether the line numbers in the headers fit together, as in every diff that a program has written."""
    growth = 0
    for hunk in edit.hunks:
        old, new = hunk.old_start or 0, hunk.new_start or 0
        if new + bool(not hunk.after) != old + bool(not hunk.before) + growth:
            return False
        growth += len(hunk.after) - len(hunk.before)
    return True


@dataclass
class _Placed:
    """Outcome of one hunk, the lines it replaces if any, and whether it reaches the end of the file."""

    outcome: HunkResult
    change: _Change | None = None
    at_end: bool = False


def _repaired_place(index: FileIndex, hunk: Hunk, options: Options) -> tuple[Match | Miss, Hunk, str, str]:
    """The place of a hunk, the hunk as it had to be read for that, a note about it and the name of this repair."""
    result = locate(index, hunk, options)
    if _rank(result) >= 2:
        alternative = _with_prefix_restored(hunk)
        if alternative is not None:
            retry = locate(index, alternative, options)
            # One more space makes no difference once the indentation is left aside.
            if _rank(retry) < min(_rank(result), _TIER_RANK["indentation"]):
                return retry, alternative, "context lines had lost their leading space; restored it", "prefix"
    if isinstance(result, Miss):
        shorter = _trimmed(hunk)
        if shorter is not None:
            retry = locate(index, shorter, options)
            if isinstance(retry, Match):
                return retry, shorter, f"ignored {counted(hunk.trailing_assumed, 'trailing line')} without a diff prefix", "extra_lines"
    if isinstance(result, Miss) and result.reason == "not_found":
        for shorter, left_out in _without_blank_edges(hunk):
            retry = locate(index, shorter, options)
            if isinstance(retry, Match):
                return retry, shorter, left_out, "extra_lines"
    return result, hunk, "", ""


TIER_REPAIR = {"trailing_whitespace": "trailing_whitespace", "unicode": "characters", "indentation": "indentation"}
CHOICE = {"line_hint": 0.98, "anchor": 0.95, "end_of_file": 0.95, "nearest_line_hint": 0.9, "line_number": 0.9}
REPAIR = {"line_ends": 0.99, "trailing_whitespace": 0.99, "characters": 0.98, "prefix": 0.98, "extra_lines": 0.98, "indentation": 0.95}


def _confidence(hunk: Hunk, match: Match, job: Job, index: FileIndex, settled: Settled, reading: str) -> tuple[float, tuple[str, ...]]:
    """How well the file confirms the place, and what had to be repaired.

    The weakest proof counts: the form of the lines, or the likeness of those that differ. A hint
    that had to choose between several places takes a little more away.
    """
    tier, _, how = match.strategy.partition("+")
    if not reading and any(op.assumed and op.text.strip() for op in hunk.ops):
        reading = "prefix"
    repairs = [reading] if reading else []
    likeness = 1.0
    if hunk.old_start is not None and hunk.before and reading != "extra_lines" and match.start + 1 != hunk.old_start:
        repairs.append("line_number")
    if not job.stands(hunk, index, match.start):
        raw = index.lines[match.start : match.start + match.length]
        if same_lines(list(hunk.before), raw):
            repairs.append("line_ends")
    if tier in TIER_REPAIR:
        repairs.append(TIER_REPAIR[tier])
    elif tier.startswith("fuzzy"):
        repairs.append("words")
        likeness = min(REPAIR["indentation"], float(tier[6:-1]))
    elif tier in CHOICE:
        how = tier
    repairs += sorted(settled.repairs - {*repairs})
    sure = min([likeness, *(REPAIR[name] for name in repairs if name in REPAIR)])
    return round(sure * CHOICE.get(how, 1.0), 3), tuple(repairs)


def _place(index: FileIndex, hunk: Hunk, number: int, job: Job, among: bool = False) -> _Placed:
    """Find the place of a hunk. ``among`` says that other hunks of the file change something."""
    header, options = hunk.header, job.options
    note = reading = ""
    result: Match | Miss
    if job.exactly:
        result = _exact_place(index, hunk, job)
    else:
        result, hunk, note, reading = _repaired_place(index, hunk, options)
    present: Match | None = None
    if options.detect_already_applied and hunk.changes and not job.proven:
        if isinstance(result, Match):
            present = _already_there(index, hunk, result, options)
            nearer = None if present or job.exactly else _applied_nearer(index, hunk, result, options)
            if nearer and abs(nearer.start - (hunk.old_start or 0) + 1) <= options.hint_tolerance:
                present = nearer
            elif nearer:
                result = Miss("ambiguous", (nearer.start + 1, result.start + 1),
                              f"the change is already present at line {nearer.start + 1}, but the "
                              f"lines to replace also occur at line {result.start + 1}")
        elif result.reason != "ambiguous":
            readings = [hunk] if job.exactly else [
                hunk, _trimmed(hunk), *(shorter for shorter, _ in _without_blank_edges(hunk))]
            applied = (_already_applied(index, reading, options) for reading in readings if reading)
            present = next(filter(None, applied), None)
    if present is not None:
        return _Placed(HunkResult(number, Status.ALREADY_APPLIED, header, line=present.start + 1,
                                  message="the change is already present in the file"),
                       at_end=present.start + present.length == len(index.lines))
    if isinstance(result, Miss) and among and not hunk.changes and hunk.growth == 0:
        # Nothing is asked for here, neither by the lines nor by the header.
        return _Placed(HunkResult(number, Status.ALREADY_APPLIED, header,
                                  message="the hunk contains no changes"))
    if isinstance(result, Miss):
        reason = {
            "ambiguous": Reason.AMBIGUOUS,
            "no_context": Reason.NO_CONTEXT,
        }.get(result.reason, Reason.NOT_FOUND)
        near = closest(index, hunk) if reason is Reason.NOT_FOUND else None
        return _Placed(HunkResult(number, Status.REJECTED, header, reason=reason,
                                  message=result.message, candidates=result.candidates,
                                  closest=near))
    if not hunk.changes:
        return _Placed(HunkResult(number, Status.ALREADY_APPLIED, header, strategy=result.strategy,
                                  line=result.start + 1, message="the hunk contains no changes"))
    at_end = result.start + result.length == len(index.lines)
    window = index.lines[result.start : result.start + result.length]
    change, settled, own_ends = _change(hunk, window, result, index, job)
    notes = [note, _left_as_is(hunk, window, result.start) if result.strategy.startswith("fuzzy") else "", *settled.notes]
    after = change.put_into(window, result.start)
    if after == window or (not own_ends and same_lines(after, window)):
        return _Placed(HunkResult(number, Status.ALREADY_APPLIED, header, strategy=result.strategy,
                                  line=result.start + 1,
                                  message=NO_DIFFERENCE if hunk.before == hunk.after else "the change is already present in the file"),
                       at_end=at_end)
    confidence, repairs = (1.0, ()) if job.exactly else _confidence(hunk, result, job, index, settled, reading)
    message = "; ".join(filter(None, notes))
    if confidence < options.min_confidence:
        return _Placed(HunkResult(number, Status.REJECTED, header, strategy=result.strategy, reason=Reason.UNCERTAIN,
                                  message=f"it would fit at line {result.start + 1}, but only with a confidence of {confidence:g}",
                                  candidates=(result.start + 1,), confidence=confidence, repairs=repairs))
    return _Placed(
        HunkResult(number, Status.APPLIED, header, strategy=result.strategy,
                   line=result.start + 1, message=message, confidence=confidence, repairs=repairs),
        change,
        at_end,
    )


def _overlaps(changes: list[tuple[int, _Change]]) -> dict[int, tuple[int, _Change]]:
    """The hunks that contradict an earlier one, each with that one.

    Hunks may share unchanged lines. They contradict each other when one changes what the
    other changes as well or shows as unchanged.
    """
    shown: dict[int, tuple[int, _Change]] = {}
    altered: dict[int, tuple[int, _Change]] = {}
    found: dict[int, tuple[int, _Change]] = {}
    for number, change in changes:
        rivals = [altered[spot] for spot in change.shown if spot in altered]
        rivals += [shown[spot] for spot in change.altered if spot in shown]
        if rivals:
            found[number] = rivals[0]
            continue
        shown.update(dict.fromkeys(change.shown, (number, change)))
        altered.update(dict.fromkeys(change.altered, (number, change)))
    return found


def apply_hunks(lines: list[str], edit: FileEdit, options: Options = DEFAULT) -> tuple[list[str], list[HunkResult]]:
    """Apply all hunks of ``edit`` to ``lines``; on any rejection return the input unchanged."""
    new_lines, results, _ = place_hunks(lines, Job(options, edit))
    return new_lines, results


def place_hunks(lines: list[str], job: Job) -> tuple[list[str], list[HunkResult], bool]:
    """Like ``apply_hunks``, and whether the last hunk reaches the end of the file."""
    edit, at_end = job.edit, False
    results: list[HunkResult] = []
    among = any(hunk.changes for hunk in edit.hunks)
    if edit.sequential:
        current = list(lines)
        for number, hunk in enumerate(edit.hunks, 1):
            placed = _place(FileIndex(current), hunk, number, job, among)
            placed.outcome.claimed_line = hunk.old_start
            results.append(placed.outcome)
            if placed.change is not None:
                current = placed.change.put_into(current)
        if any(item.status is Status.REJECTED for item in results):
            return list(lines), results, False
        return current, results, False

    index = FileIndex(list(lines))
    changes: list[tuple[int, _Change]] = []
    first: dict[Hunk, int] = {}
    for number, hunk in enumerate(edit.hunks, 1):
        if first.setdefault(hunk, number) != number:
            # Models get stuck and write a hunk again and again; it asks for one change.
            same = results[first[hunk] - 1]
            results.append(replace(same, index=number) if same.status is Status.REJECTED else HunkResult(
                number, Status.ALREADY_APPLIED, hunk.header, line=same.line, claimed_line=hunk.old_start,
                message=f"the hunk repeats hunk {first[hunk]}"))
            continue
        placed = _place(index, hunk, number, job, among)
        placed.outcome.claimed_line = hunk.old_start
        if job.exactly and placed.change is not None and hunk.old_start is not None:
            job.drift = placed.change.start + bool(hunk.before) - hunk.old_start
        results.append(placed.outcome)
        at_end = placed.at_end
        if placed.change is not None:
            changes.append((number, placed.change))
    changes.sort(key=lambda item: (item[1].start, item[1].length, item[0]))
    for number, (other, change) in _overlaps(changes).items():
        item = results[number - 1]
        results[number - 1] = HunkResult(
            number, Status.REJECTED, item.header, claimed_line=item.claimed_line, reason=Reason.AMBIGUOUS,
            message=f"overlaps hunk {other} (lines {change.start + 1} to "
                    f"{change.start + max(change.length, 1)})",
        )
    if any(item.status is Status.REJECTED for item in results):
        return list(lines), results, False
    pieces = [(change.spots(piece)[0], piece) for _, change in changes for piece in change.pieces]
    pieces.sort(key=lambda item: item[0])
    return _Change(0, len(lines), [piece for _, piece in pieces]).put_into(lines), results, at_end

"""Applying parsed edits to text or to a directory."""

from __future__ import annotations

import contextlib
import errno
import itertools
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from .fsutil import NotTextError, TextFile, UnsafePathError, read_text, resolve_inside, write_all
from .match import FileIndex, Match, Miss, choose, closest, find_all, locate, reindent_ops
from .model import (
    FileEdit,
    FileResult,
    Hunk,
    HunkResult,
    Op,
    Options,
    Patch,
    PatchResult,
    Reason,
    Status,
)
from .normalize import TIERS, character_class, exact, indent, restore_plain, rstrip
from .parse import parse_patch

DEFAULT = Options()
# Lines that stand in so many places that finding one proves nothing.
COMMONPLACE = re.compile(
    r"^\W*(?:(?:return|break|continue|pass|else|end|try|finally|do|then|fi|done|begin)\b)?"
    r"\W*(?:None|True|False|null|true|false|self|this|\d)?\W*$"
)


@dataclass
class Body:
    """The lines of a text and what is needed to write them back with the same line endings.

    In a text with mixed line endings the lines that end with CRLF keep their CR,
    so that lines the patch does not touch come out byte for byte.
    """

    lines: list[str]
    final: bool
    newline: str = "\n"
    open_end: bool = False

    @classmethod
    def of(cls, text: str) -> Body:
        breaks, crlf = text.count("\n"), text.count("\r\n")
        mixed = 0 < crlf < breaks
        lines = (text if mixed else text.replace("\r\n", "\n")).split("\n")
        final = lines[-1] == ""
        if final:
            lines.pop()
        # The last line has no ending; it gets the common one in case lines follow it.
        open_end = mixed and not final and crlf * 2 >= breaks
        if open_end:
            lines[-1] += "\r"
        return cls(lines, final and bool(lines), "\r\n" if crlf and not mixed else "\n", open_end)

    def render(self, lines: list[str], final: bool) -> str:
        if not lines:
            return ""
        text = self.newline.join(lines)
        if final:
            return text + self.newline
        return text.removesuffix("\r") if self.open_end or self.final else text


def _same_lines(one: list[str], other: list[str]) -> bool:
    return list(map(exact, one)) == list(map(exact, other))


def _restore_characters(hunk: Hunk, window: list[str], added: list[str | None],
                        file_lines: list[str]) -> tuple[list[str | None], int]:
    """Undo, in added lines, a change of characters that the patch suffered on its way.

    Chat windows and editors curl quotes, lengthen dashes and insert non-breaking or
    invisible spaces in everything pasted through them, added lines included. A
    typographic character in an added line is restored to the plain one when

    - the patch shows the same kind of character where the file has the plain one, or
    - the file does not use the character anywhere and it is a non-breaking or invisible
      space, or a quote while the lines the patch repeats from the file say nothing either
      way (plain quotes that arrived intact there mean the curled ones are wanted).

    A restoration that would turn an added line back into the line it replaces is not
    made: there the typographic character is the change.
    """
    damaged: set[str] = set()
    plain_quotes_arrived = False
    replaced: set[str] = set()
    pos = 0
    for op in hunk.ops:
        if op.kind == "+":
            continue
        line = window[pos] if pos < len(window) else ""
        if op.kind == "-":
            replaced.update((op.text, line))
        for char in set(op.text):
            plain = restore_plain(char)
            if plain is not None and char not in line and (plain == "" or plain in line):
                damaged.add(character_class(char))
        plain_quotes_arrived = plain_quotes_arrived or "'" in op.text or '"' in op.text
        pos += 1
    found = {char for text in added if text for char in set(text) if restore_plain(char) is not None}
    if not found:
        return added, 0
    file_text = "\n".join(file_lines)
    mapping: dict[str, str] = {}
    for char in found:
        kind, plain = character_class(char), restore_plain(char) or ""
        by_convention = char not in file_text and (kind in ("space", "invisible") or (
            kind == "quote" and not plain_quotes_arrived and plain in file_text))
        if kind in damaged or by_convention:
            mapping[char] = plain
    if not mapping:
        return added, 0
    table = str.maketrans(mapping)
    changed = 0
    restored: list[str | None] = []
    for text in added:
        if text is not None:
            plain_text = text.translate(table)
            if plain_text != text and plain_text not in replaced:
                text = plain_text
                changed += 1
        restored.append(text)
    return restored, changed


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


def _change(hunk: Hunk, window: list[str], match: Match, index: FileIndex) -> tuple[_Change, int]:
    if match.reindent:
        added = reindent_ops(hunk, window)
    else:
        added = [op.text if op.kind == "+" else None for op in hunk.ops]
    added, restored = _restore_characters(hunk, window, added, index.lines)
    change = _Change(match.start, match.length, [])
    pos = match.start
    piece: _Piece | None = None
    for op, text in zip(hunk.ops, added):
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
            piece.added.append((text if text is not None else op.text) + index.ending)
    if match.strategy == "empty_file" and piece is not None:
        piece.removed = match.length  # a file of blank lines counts as empty, so they make room
    return change, restored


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
    for name, key in TIERS:
        found = find_all(index, after, name, key)
        if found:
            choice = choose(found, hunk, index, len(after), options)
            return None if isinstance(choice, Miss) else Match(choice[0], len(after), name)
    return None


def _already_there(index: FileIndex, hunk: Hunk, match: Match) -> Match | None:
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
    for name, key in TIERS:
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
                note = (f"ignored {len(whole.ops) - len(ops)} blank unchanged line(s) at the edge of the "
                        "change, which the file does not have")
                if whole is trimmed:
                    note += f", and {hunk.trailing_assumed} trailing line(s) without a diff prefix"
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


@dataclass
class _Placed:
    """Outcome of one hunk, the lines it replaces if any, and whether it reaches the end of the file."""

    outcome: HunkResult
    change: _Change | None = None
    at_end: bool = False


def _place(index: FileIndex, hunk: Hunk, number: int, options: Options, among: bool = False) -> _Placed:
    """Find the place of a hunk. ``among`` says that other hunks of the file change something."""
    header = hunk.header
    result = locate(index, hunk, options)
    note = ""
    if _rank(result) >= 2:
        alternative = _with_prefix_restored(hunk)
        if alternative is not None:
            retry = locate(index, alternative, options)
            # One more space makes no difference once the indentation is left aside.
            if _rank(retry) < min(_rank(result), _TIER_RANK["indentation"]):
                result, hunk = retry, alternative
                note = "context lines had lost their leading space; restored it"
    if isinstance(result, Miss):
        shorter = _trimmed(hunk)
        if shorter is not None:
            retry = locate(index, shorter, options)
            if isinstance(retry, Match):
                result = retry
                note = f"ignored {hunk.trailing_assumed} trailing line(s) without a diff prefix"
                hunk = shorter
    if isinstance(result, Miss) and result.reason == "not_found":
        for shorter, left_out in _without_blank_edges(hunk):
            retry = locate(index, shorter, options)
            if isinstance(retry, Match):
                result, hunk, note = retry, shorter, left_out
                break
    present: Match | None = None
    if options.detect_already_applied and hunk.changes:
        if isinstance(result, Match):
            present = _already_there(index, hunk, result)
            nearer = None if present else _applied_nearer(index, hunk, result, options)
            if nearer and abs(nearer.start - (hunk.old_start or 0) + 1) <= options.hint_tolerance:
                present = nearer
            elif nearer:
                result = Miss("ambiguous", (nearer.start + 1, result.start + 1),
                              f"the change is already present at line {nearer.start + 1}, but the "
                              f"lines to replace also occur at line {result.start + 1}")
        elif result.reason != "ambiguous":
            readings = [hunk, _trimmed(hunk), *(shorter for shorter, _ in _without_blank_edges(hunk))]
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
    change, restored = _change(hunk, window, result, index)
    notes = [note, _left_as_is(hunk, window, result.start) if result.strategy.startswith("fuzzy") else ""]
    if restored:
        notes.append(f"plain characters restored in {restored} added line(s) (the patch arrived with typographic ones)")
    if _same_lines(change.put_into(window, result.start), window):
        return _Placed(HunkResult(number, Status.ALREADY_APPLIED, header, strategy=result.strategy,
                                  line=result.start + 1,
                                  message="the change is already present in the file"),
                       at_end=at_end)
    return _Placed(
        HunkResult(number, Status.APPLIED, header, strategy=result.strategy,
                   line=result.start + 1, message="; ".join(filter(None, notes))),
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
    new_lines, results, _ = _apply_hunks(lines, edit, options)
    return new_lines, results


def _apply_hunks(
    lines: list[str], edit: FileEdit, options: Options
) -> tuple[list[str], list[HunkResult], bool]:
    """Like ``apply_hunks``, and whether the last hunk reaches the end of the file."""
    at_end = False
    results: list[HunkResult] = []
    among = any(hunk.changes for hunk in edit.hunks)
    if edit.sequential:
        current = list(lines)
        for number, hunk in enumerate(edit.hunks, 1):
            placed = _place(FileIndex(current), hunk, number, options, among)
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
        placed = _place(index, hunk, number, options, among)
        placed.outcome.claimed_line = hunk.old_start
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


def _status(results: list[HunkResult]) -> Status:
    if any(item.status is Status.REJECTED for item in results):
        return Status.REJECTED
    if results and all(item.status is Status.ALREADY_APPLIED for item in results):
        return Status.ALREADY_APPLIED
    return Status.APPLIED


def _final_newline(edit: FileEdit, body: Body, at_end: bool) -> bool:
    if not body.lines:
        return not edit.new_no_newline
    # The marker for a missing newline speaks about the end of the file, and changes it
    # only when the old and the new side differ.
    if at_end and edit.new_no_newline != edit.old_no_newline:
        return edit.old_no_newline
    return body.final


def _added_content(edit: FileEdit) -> list[str]:
    lines: list[str] = []
    for hunk in edit.hunks:
        lines.extend(op.text for op in hunk.ops if op.kind != "-")
    return lines


def _new_text(edit: FileEdit) -> str:
    return Body([], False).render(_added_content(edit), not edit.new_no_newline)


def _refused(edit: FileEdit, path: str | None) -> FileResult:
    reason, message = edit.problem or (Reason.NO_CHANGES, "")
    return FileResult(path, edit.kind, Status.REJECTED, reason=reason, message=message)


def _content_mismatch(path: str | None) -> FileResult:
    return FileResult(path, "delete", Status.REJECTED, reason=Reason.CONTENT_MISMATCH,
                      message="the file content differs from the lines the patch deletes")


def _deletes_exactly(edit: FileEdit, text: str) -> bool:
    """Whether the lines a deletion shows, if it shows any, are the whole file."""
    if not edit.hunks:
        return True
    ops = [op for hunk in edit.hunks for op in hunk.ops]
    if any(op.kind == "+" for op in ops):
        return False
    return [rstrip(op.text) for op in ops] == [rstrip(line) for line in Body.of(text).lines]


def update_text(text: str, edit: FileEdit, options: Options = DEFAULT) -> FileResult:
    body = Body.of(text)
    new_lines, results, at_end = _apply_hunks(body.lines, edit, options)
    status = _status(results)
    result = FileResult(edit.path, edit.kind, status, results, new_path=edit.new_path)
    if status is Status.REJECTED:
        result.reason = Reason.HUNK_REJECTED
        result.text = text
        return result
    result.text = body.render(new_lines, _final_newline(edit, body, at_end))
    if result.text != text:
        result.status = Status.APPLIED
    return result


def _pick_edits(patch: Patch, path: str | None) -> list[FileEdit]:
    """All sections of the patch for one file."""
    if len({edit.path for edit in patch.files}) == 1 and (path is None or patch.files[0].path is None):
        return list(patch.files)
    if path is not None:
        edits = [e for e in patch.files if path in (e.path, e.new_path, *e.path_candidates, *e.readings)]
        others = {e.path for e in patch.files if e not in edits}
        unclear = next((e for e in edits if others.intersection(e.readings)), None)
        if unclear:
            raise ValueError(f"a name in the patch can mean several of its files: {' or '.join(unclear.readings)}")
        if edits:
            return edits
    names = ", ".join(str(edit.path) for edit in patch.files)
    raise ValueError(f"the patch edits several files ({names}); pass path= to choose one")


def apply_to_text(
    text: str, patch: str | Patch, path: str | None = None, options: Options | None = None
) -> FileResult:
    """Apply a patch for one file to ``text`` and return the result with ``.text`` set.

    Line endings (LF or CRLF) and the presence of a final newline are kept.
    """
    options = options or DEFAULT
    parsed = parse_patch(patch) if isinstance(patch, str) else patch
    bom = "\ufeff" if text.startswith("\ufeff") else ""
    done: list[FileResult] = []
    current = text[len(bom) :]
    for edit in _pick_edits(parsed, path):
        result = _apply_edit_to_text(current, edit, options)
        done.append(result)
        if not result.ok:
            break
        current = result.text or ""
    result = done[-1]
    if len(done) > 1:
        result.hunks = [replace(hunk, index=number) for number, hunk in enumerate(
            (hunk for part in done for hunk in part.hunks), 1)]
        if result.ok and any(part.changed for part in done):
            result.status = Status.APPLIED
    result.text = text if not result.ok else bom + current if current else ""
    return result


def _apply_edit_to_text(text: str, edit: FileEdit, options: Options) -> FileResult:
    if edit.problem:
        return _refused(edit, edit.path)
    if edit.kind == "add":
        content = _added_content(edit)
        if not text:
            return FileResult(edit.path, "add", Status.APPLIED, text=_new_text(edit))
        if not _same_lines(Body.of(text).lines, content):
            return FileResult(edit.path, "add", Status.REJECTED, reason=Reason.FILE_EXISTS,
                              message="the file already has different content")
        return FileResult(edit.path, "add", Status.ALREADY_APPLIED, text=text)
    if edit.kind == "delete":
        if not _deletes_exactly(edit, text):
            return _content_mismatch(edit.path)
        return FileResult(edit.path, "delete", Status.APPLIED, text="")
    return update_text(text, edit, options)


class _Workspace:
    """In-memory view of files touched by a patch, written only at the end.

    Files are keyed by their real location, so that a file reached under two names
    (through a symbolic link) is one file.
    """

    def __init__(self, root: Path, options: Options) -> None:
        self.root = root
        self.options = options
        self.files: dict[Path, TextFile | None] = {}
        self.changed: set[Path] = set()
        self.touched: set[Path] = set()

    def resolve(self, rel: str) -> Path:
        full = resolve_inside(self.root, rel, self.options.allow_git_dir)
        return full.parent.resolve() / full.name

    def _key(self, entry: Path) -> Path:
        return entry if entry in self.files else entry.resolve()

    def same(self, places: Iterable[Path]) -> bool:
        """Whether all of these places are one file."""
        return len({self._key(place) for place in places}) < 2

    def has_folder(self, folder: Path) -> bool:
        return folder.is_dir() or any(folder in path.parents for path, content in self.files.items() if content is not None)

    def touch(self, entry: Path) -> None:
        self.touched.update((entry, self._key(entry)))

    def exists(self, entry: Path) -> bool:
        key = self._key(entry)
        if key in self.files:
            return self.files[key] is not None
        return key.is_file()

    def obstacle(self, entry: Path) -> str:
        """Why no file can be created at a place where none exists, or an empty string."""
        planned = {path for path, content in self.files.items() if content is not None}
        if self._key(entry).is_dir() or any(entry in path.parents for path in planned):
            return "a directory has this name"
        for parent in entry.parents:
            if parent in planned or parent.is_file():
                return f"{parent.name} is a file, not a directory"
        return ""

    def load(self, entry: Path) -> TextFile:
        key = self._key(entry)
        content = self.files.get(key)
        if content is None:
            content = self.files[key] = read_text(key)
        return content

    def store(self, entry: Path, text: str, like: TextFile | None = None) -> None:
        key = self._key(entry)
        self.files[key] = replace(like, text=text) if like else TextFile(text)
        self.changed.add(key)

    def remove(self, entry: Path) -> None:
        """Remove a file; of a symbolic link only the link itself."""
        key = entry if entry.is_symlink() else self._key(entry)
        self.files[key] = None
        self.changed.add(key)

    def commit(self) -> None:
        write_all({path: self.files[path] for path in sorted(self.changed)})


def _reject(rel: str | None, edit: FileEdit, reason: Reason, message: str) -> FileResult:
    return FileResult(rel, edit.kind, Status.REJECTED, reason=reason, message=message)


def _create(ws: _Workspace, rel: str, full: Path, edit: FileEdit, message: str = "") -> FileResult:
    obstacle = ws.obstacle(full)
    if obstacle:
        return _reject(rel, edit, Reason.FILE_EXISTS, obstacle)
    text = _new_text(edit)
    ws.store(full, text)
    return FileResult(rel, "add", Status.APPLIED, text=text, message=message)


def _apply_file(ws: _Workspace, edit: FileEdit, default_path: str | None) -> FileResult:
    rel = edit.path or default_path
    if edit.problem:
        return _refused(edit, rel)
    if rel is None:
        return _reject(None, edit, Reason.NO_PATH, "the patch does not say which file to change")
    try:
        places = {name: ws.resolve(name) for name in edit.readings or edit.path_candidates or (rel,)}
        target = ws.resolve(edit.new_path) if edit.new_path else None
    except UnsafePathError as error:
        return _reject(rel, edit, Reason.UNSAFE_PATH, str(error))
    names, problem = _meant(ws, edit, places)
    if problem:
        for name in names:
            ws.touch(places.get(name) or ws.resolve(name))
        result = _reject(rel, edit, Reason.AMBIGUOUS_PATH, problem)
        result.candidates = tuple(names)
        return result
    rel, full = names[0], places[names[0]]
    ws.touch(full)
    if target is not None:
        ws.touch(target)
    try:
        if edit.kind == "add":
            return _add_file(ws, rel, full, edit)
        if edit.kind == "delete":
            return _delete_file(ws, rel, full, edit)
        return _update_file(ws, rel, full, target, edit)
    except NotTextError as error:
        return _reject(rel, edit, Reason.DECODE_ERROR, str(error))


def _add_file(ws: _Workspace, rel: str, full: Path, edit: FileEdit) -> FileResult:
    if not ws.exists(full):
        return _create(ws, rel, full, edit)
    if _same_lines(Body.of(ws.load(full).text).lines, _added_content(edit)):
        return FileResult(rel, "add", Status.ALREADY_APPLIED,
                          message="the file already exists with this content")
    return _reject(rel, edit, Reason.FILE_EXISTS, "the file already exists with different content")


def _delete_file(ws: _Workspace, rel: str, full: Path, edit: FileEdit) -> FileResult:
    if full.is_dir():
        return _reject(rel, edit, Reason.FILE_MISSING, "this is a directory, not a file")
    if not ws.exists(full) and not full.is_symlink():
        return FileResult(rel, "delete", Status.ALREADY_APPLIED, message="the file does not exist")
    if edit.hunks and not _deletes_exactly(edit, ws.load(full).text):
        return _content_mismatch(rel)
    ws.remove(full)
    return FileResult(rel, "delete", Status.APPLIED)


def _meant(ws: _Workspace, edit: FileEdit, places: dict[str, Path]) -> tuple[Sequence[str], str]:
    """The name that the edit means, or all that it can mean and why that is not clear.

    The project decides between several readings of a name: exactly one of the files has to exist.
    """
    there = [name for name, place in places.items() if ws.exists(place)]
    if not ws.same(places[name] for name in there):
        return there, f"the name can mean {' or '.join(there)}, and {'both' if len(there) == 2 else 'all of them'} exist"
    if not there and edit.readings and (edit.kind == "add" or _creates_file(edit)):
        there = [name for name, place in places.items() if ws.has_folder(place.parent)] or list(places)
        if len(there) > 1:
            return there, f"the name of the file to create can mean {' or '.join(there)}"
    name = (there or list(places))[0]
    folder = name.replace("\\", "/").rpartition("/")[0]
    for other in edit.mentioned:
        for spelled in (other, f"{folder}/{other}"):
            with contextlib.suppress(UnsafePathError):
                place = ws.resolve(spelled.lstrip("/"))
                if ws.exists(place) and not ws.same((place, places[name])):
                    return (name, spelled.lstrip("/")), f"one of the changes does not say which file it is for, and the text above it names {other}"
    return [name], ""


def _creates_file(edit: FileEdit) -> bool:
    """Whether an update of a missing file is a new file: only added lines and no place given."""
    return bool(edit.hunks) and all(
        not hunk.before and not hunk.anchors and (hunk.old_start or 0) <= 1 for hunk in edit.hunks)


def _update_file(
    ws: _Workspace, rel: str, full: Path, target: Path | None, edit: FileEdit
) -> FileResult:
    if not ws.exists(full):
        if target is not None and ws.exists(target):
            moved = update_text(ws.load(target).text, edit, ws.options)
            if not edit.hunks or moved.status is Status.ALREADY_APPLIED:
                return FileResult(rel, "update", Status.ALREADY_APPLIED, moved.hunks,
                                  new_path=edit.new_path, message="the file is already moved")
        if target is None and _creates_file(edit):
            return _create(ws, rel, full, edit, "created the file because every hunk only adds lines")
        others = [name for name in edit.readings if name != rel]
        return _reject(rel, edit, Reason.FILE_MISSING,
                       "the file does not exist" + (f", and neither does {' or '.join(others)}" if others else ""))
    current = ws.load(full)
    result = update_text(current.text, edit, ws.options)
    result.path = rel
    if result.status is Status.REJECTED:
        return result
    if target is not None and target != full:
        obstacle = "the target of the move already exists" if ws.exists(target) else ws.obstacle(target)
        if obstacle:
            return FileResult(rel, "update", Status.REJECTED, result.hunks, new_path=edit.new_path,
                              reason=Reason.FILE_EXISTS, message=obstacle)
        ws.store(target, result.text or "", current)
        ws.remove(full)
        result.status = Status.APPLIED
    elif result.status is Status.APPLIED:
        ws.store(full, result.text or "", current)
    return result


def _leave_out_rejected(ws: _Workspace, results: list[FileResult], touched: list[set[Path]]) -> None:
    """Drop the changes to files that a rejected edit also concerns, directly or through a move."""
    out: set[Path] = set()
    for result, paths in zip(results, touched):
        if result.status is Status.REJECTED:
            out |= paths
    waiting = [i for i, result in enumerate(results) if result.status is Status.APPLIED]
    while hit := [i for i in waiting if touched[i] & out]:
        for i in hit:
            out |= touched[i]
            waiting.remove(i)
            results[i].status = Status.REJECTED
            results[i].reason = Reason.HUNK_REJECTED
            results[i].message = "not written, because another change to the same file was rejected"
    ws.changed -= out


def apply_to_dir(
    root: str | Path,
    patch: str | Patch,
    options: Options | None = None,
    *,
    dry_run: bool = False,
    partial: bool = False,
    default_path: str | None = None,
) -> PatchResult:
    """Apply a patch to files under ``root``.

    Nothing is written unless every file edit succeeds (set ``partial=True`` to
    write the files for which every edit succeeded). Writes are atomic per file,
    are undone when one of them fails, and keep line endings, a UTF-8 byte order
    mark and file permissions.
    """
    options = options or DEFAULT
    parsed = parse_patch(patch) if isinstance(patch, str) else patch
    folder = Path(root)
    if not folder.is_dir():
        code = errno.ENOTDIR if folder.exists() else errno.ENOENT
        raise OSError(code, "no such project directory", str(root))
    ws = _Workspace(folder.resolve(), options)
    report = PatchResult(parsed.format, warnings=list(parsed.warnings), dry_run=dry_run)
    touched: list[set[Path]] = []
    for edit in parsed.files:
        ws.touched = set()
        report.files.append(_apply_file(ws, edit, default_path))
        touched.append(ws.touched)
    if partial and not report.ok:
        _leave_out_rejected(ws, report.files, touched)
    if not dry_run and (report.ok or partial) and ws.changed:
        ws.commit()
        report.written = True
    return report

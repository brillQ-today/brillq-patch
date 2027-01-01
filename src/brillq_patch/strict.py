"""The strict reading of a unified diff: its lines are taken by the counts in the headers, as they are.

A program that writes a diff says in every header how many lines belong to the hunk. Taken by
these counts a line may contain anything: a carriage return, a non-breaking space, a row that
looks like a header, the marks of another patch. So the change that was written is the change
that is read. Nothing is repaired here: a text that is not well formed raises
``PatchParseError`` and names the line.
"""

from __future__ import annotations

import re
from dataclasses import replace

from .model import Hunk, Op, Patch, PatchParseError, Reason
from .parse import BINARY, COMBINED, NOTHING, FileBuilder, git_paths

HEADER = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$")
# What may follow a hunk: a line of a log, a mail or a listing. Text stands after it until the next file begins.
BETWEEN = re.compile(r"^(?:```|~~~|-- $|Index: |diff |Only in |commit [0-9a-f]{7,64}|From [0-9a-f]{7,64} )")
GIT_LINE = re.compile(
    r"^(?:old mode|new mode|new file mode|deleted file mode|copy from|copy to|rename from|rename to"
    r"|similarity index|dissimilarity index|index) ")


def _refuse(number: int, why: str) -> PatchParseError:
    return PatchParseError(f"The diff is not well formed: line {number} {why}.")


def _hunk(lines: list[str], at: int, file: FileBuilder) -> tuple[Hunk, int]:
    """The hunk whose header stands at ``at``, and the line after it."""
    header = HEADER.match(lines[at])
    if header is None:
        raise _refuse(at + 1, "is no hunk header with both line numbers and counts")
    old_start, new_start = int(header[1]), int(header[3])
    old, new = int(header[2] or 1), int(header[4] or 1)
    growth = new - old
    ops: list[Op] = []
    index = at + 1
    while old or new or (index < len(lines) and lines[index].startswith("\\")):
        if index == len(lines):
            raise _refuse(at + 1, "counts more lines than the hunk has")
        line = lines[index]
        kind, text = (" ", line) if line in ("", "\r") else (line[0], line[1:])
        if kind == "\\" and ops:
            file.no_newline_after(ops[-1].kind)
        elif kind in " -+" and (old or kind == "+") and (new or kind == "-"):
            old -= kind != "+"
            new -= kind != "-"
            ops.append(Op(kind, text))
        else:
            raise _refuse(index + 1, "does not belong to the hunk above it, whose header counts other lines")
        index += 1
    if not ops:
        raise _refuse(at + 1, "begins a hunk without lines")
    section = header[5].strip()
    return Hunk(tuple(ops), old_start=old_start, header=section, anchors=(section,) if section else (),
                growth=growth, new_start=new_start, section=True), index


def parse_strict(text: str) -> Patch:
    """Read a diff that a program has written. Text around it is allowed, damage is not."""
    lines = text.removeprefix("\ufeff").split("\n")
    if lines[-1] == "":
        lines.pop()
    warnings: list[str] = []
    files: list[FileBuilder] = []
    current: FileBuilder | None = None
    between = True  # whether text may stand here that is no part of the diff
    index = 0
    while index < len(lines):
        line = lines[index]
        after = lines[index + 1] if index + 1 < len(lines) else ""
        if line.startswith("diff --git "):
            current = FileBuilder(*git_paths(line[len("diff --git "):]))
            current.from_git = True
            files.append(current)
            index += 1
            while index < len(lines) and GIT_LINE.match(lines[index]):
                if lines[index].endswith("\r"):
                    raise _refuse(index + 1, "ends with a carriage return, so the line ends of the diff were converted")
                current.git_line(lines[index])
                index += 1
            between = index < len(lines) and BINARY.match(lines[index]) is not None
            if between:
                current.problem = (Reason.UNSUPPORTED, "binary changes cannot be applied")
        elif line.startswith("--- ") and after.startswith("+++ "):
            if line.endswith("\r") or after.endswith("\r"):
                raise _refuse(index + 1, "ends with a carriage return, so the line ends of the diff were converted")
            if current is None or not current.from_git or current.hunks:
                current = FileBuilder()
                files.append(current)
            current.header_lines(line[4:], after[4:])
            index += 2
            if index == len(lines) or not lines[index].startswith("@@"):
                raise _refuse(index, "ends a file header that no hunk follows")
            between = False
        elif COMBINED.match(line):
            raise PatchParseError("Combined diffs of a merge (@@@ lines) cannot be applied. Send a plain unified diff.")
        elif line.startswith("@@"):
            if current is None or between:
                raise _refuse(index + 1, "begins a hunk without the --- and +++ lines of its file")
            hunk, index = _hunk(lines, index, current)
            current.hunks.append(hunk)
        elif between or BETWEEN.match(line):
            between = True
            if BINARY.match(line) and not (current is not None and current.problem):
                warnings.append(f"not applied: {line}")
            index += 1
        elif line.strip():
            raise _refuse(index + 1, "follows a hunk but is not counted by its header")
        else:
            index += 1
    edits = [replace(file.build(), well_formed=True, ids=file.ids) for file in files]
    if not edits or all(edit.problem == NOTHING for edit in edits):
        raise PatchParseError("No change found. A unified diff has --- and +++ lines and @@ lines with counts.")
    return Patch("unified", tuple(edits), tuple(warnings))

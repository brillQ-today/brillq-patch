"""Tolerant parsers for the three edit formats models produce.

* unified diff (``--- a/x``, ``+++ b/x``, ``@@ -1,3 +1,4 @@``), including the
  usual damage: wrong or missing line counts, bare ``@@`` lines, Markdown
  fences, prose around the diff, missing file headers, CRLF line endings and
  context lines that lost their leading space;
* SEARCH/REPLACE blocks (``<<<<<<< SEARCH`` ... ``=======`` ... ``>>>>>>> REPLACE``);
* the ``*** Begin Patch`` format with ``*** Update File:``, ``*** Add File:``,
  ``*** Delete File:``, ``*** Move to:`` and ``@@ anchor`` lines.
"""

from __future__ import annotations

import difflib
import re

from .model import FileEdit, Hunk, Op, Patch, PatchParseError

HUNK_HEADER = re.compile(
    r"^@@+\s*(?:-(\d+)(?:,(\d+))?)?\s*(?:\+(\d+)(?:,(\d+))?)?\s*@@+[ \t]?(.*)$"
)
LOOSE_HUNK = re.compile(r"^@@+(?!\s*-?\d)[ \t]*(.*?)[ \t]*(?:@@+)?[ \t]*$")
FENCE = re.compile(r"^(```|~~~)")
GIT_HEADER = re.compile(r"^diff --git (\S+) (\S+)\s*$")
SR_START = re.compile(r"^\s*<{5,9}\s*SEARCH\b.*$", re.I)
SR_DIVIDER = re.compile(r"^\s*={5,9}\s*$")
SR_END = re.compile(r"^\s*>{5,9}\s*REPLACE\b.*$", re.I)
AP_BEGIN = re.compile(r"^\*\*\*\s*Begin Patch\s*$")
AP_END = re.compile(r"^\*\*\*\s*End Patch\s*$")
AP_FILE = re.compile(r"^\*\*\*\s*(Update|Add|Delete) File:\s*(.+?)\s*$")
AP_MOVE = re.compile(r"^\*\*\*\s*Move to:\s*(.+?)\s*$")
AP_EOF = re.compile(r"^\*\*\*\s*End of File\s*$")
DEV_NULL = "/dev/null"


def split_lines(text: str) -> list[str]:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def detect_format(text: str) -> str:
    lines = split_lines(text)
    if any(AP_BEGIN.match(line) or AP_FILE.match(line) for line in lines):
        return "apply_patch"
    if any(SR_START.match(line) for line in lines):
        return "search_replace"
    for index, line in enumerate(lines):
        if HUNK_HEADER.match(line) or GIT_HEADER.match(line):
            return "unified"
        if line.startswith("@@") and LOOSE_HUNK.match(line):
            return "unified"
        if (
            line.startswith("--- ")
            and index + 1 < len(lines)
            and lines[index + 1].startswith("+++ ")
        ):
            return "unified"
    raise PatchParseError(
        "No patch found. Send a unified diff, SEARCH/REPLACE blocks or a *** Begin Patch block."
    )


def parse_patch(text: str) -> Patch:
    """Parse ``text`` in whichever supported format it uses."""
    fmt = detect_format(text)
    if fmt == "apply_patch":
        return parse_apply_patch(text)
    if fmt == "search_replace":
        return parse_search_replace(text)
    return parse_unified(text)


# --------------------------------------------------------------------------- paths


def clean_path(raw: str, git: bool = True) -> str | None:
    path = raw.strip()
    if "\t" in path:
        path = path.split("\t", 1)[0]
    path = path.strip().strip("`*").strip()
    if len(path) >= 2 and path[0] == path[-1] and path[0] in "\"'":
        path = path[1:-1]
    if path == DEV_NULL:
        return DEV_NULL
    # Drop a trailing timestamp written with spaces instead of a tab.
    path = re.sub(r"\s+\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(\.\d+)?(\s*[+-]\d{4})?$", "", path)
    if git and path.startswith(("a/", "b/")):
        path = path[2:]
    while path.startswith("./"):
        path = path[2:]
    return path or None


# --------------------------------------------------------------------------- unified diff


def _fenced_blocks(lines: list[str]) -> list[str]:
    marks = [i for i, line in enumerate(lines) if FENCE.match(line)]
    if len(marks) < 2:
        return [line for line in lines if not FENCE.match(line)]
    kept: list[str] = []
    for start, end in zip(marks[0::2], marks[1::2]):
        block = lines[start + 1 : end]
        if any(
            HUNK_HEADER.match(line) or line.startswith(("--- ", "+++ ", "diff --git "))
            for line in block
        ):
            kept.extend(block)
    if kept:
        return kept
    return [line for line in lines if not FENCE.match(line)]


class _FileBuilder:
    def __init__(self, old: str | None = None, new: str | None = None) -> None:
        self.old = old
        self.new = new
        self.hunks: list[Hunk] = []
        self.rename = False
        self.created = False
        self.deleted = False
        self.old_no_newline = False
        self.new_no_newline = False
        self.from_git = False

    def build(self) -> FileEdit:
        old, new = self.old, self.new
        if self.created or old == DEV_NULL:
            return FileEdit("add", new if new != DEV_NULL else old, tuple(self.hunks),
                            new_no_newline=self.new_no_newline)
        if self.deleted or new == DEV_NULL:
            return FileEdit("delete", old, tuple(self.hunks), old_no_newline=self.old_no_newline)
        if old and new and old != new:
            if self.rename:
                return FileEdit("update", old, tuple(self.hunks), new_path=new,
                                old_no_newline=self.old_no_newline,
                                new_no_newline=self.new_no_newline)
            return FileEdit("update", new, tuple(self.hunks),
                            old_no_newline=self.old_no_newline,
                            new_no_newline=self.new_no_newline,
                            path_candidates=(new, old))
        return FileEdit("update", old or new, tuple(self.hunks),
                        old_no_newline=self.old_no_newline,
                        new_no_newline=self.new_no_newline)


def _trim_to_counts(ops: list[Op], old_len: int | None, new_len: int | None) -> int:
    """Return how many ops the header counts describe, or len(ops) if unclear."""
    if old_len is None or new_len is None:
        return len(ops)
    old = new = 0
    for index, op in enumerate(ops):
        if op.kind != "+":
            old += 1
        if op.kind != "-":
            new += 1
        if old == old_len and new == new_len:
            return index + 1
        if old > old_len or new > new_len:
            break
    return len(ops)


def parse_unified(text: str) -> Patch:
    lines = _fenced_blocks(split_lines(text))
    warnings: list[str] = []
    files: list[_FileBuilder] = []
    current: _FileBuilder | None = None
    ops: list[Op] | None = None
    header: tuple[int | None, int | None, int | None, str] | None = None

    def close_hunk() -> None:
        nonlocal ops, header
        if ops is None or current is None or header is None:
            ops = None
            return
        old_start, old_len, new_len, section = header
        keep = _trim_to_counts(ops, old_len, new_len)
        if keep < len(ops):
            dropped = ops[keep:]
            if all(op.assumed for op in dropped):
                warnings.append(
                    f"ignored {len(dropped)} line(s) after a hunk that its header did not count"
                )
                ops = ops[:keep]
            else:
                # Models miscount; a changed line is never dropped on the word of the header.
                warnings.append(
                    "the hunk has more lines than its header counts; all of them were used"
                )
        while ops and ops[-1].kind == " " and ops[-1].assumed and not ops[-1].text.strip():
            ops.pop()
        if ops:
            current.hunks.append(
                Hunk(tuple(ops), old_start=old_start, header=section,
                     anchors=(section,) if section else ())
            )
        ops = None
        header = None

    def new_file(old: str | None, new: str | None) -> _FileBuilder:
        builder = _FileBuilder(old, new)
        files.append(builder)
        return builder

    index = 0
    count = len(lines)
    while index < count:
        line = lines[index]
        git = GIT_HEADER.match(line)
        if git:
            close_hunk()
            current = new_file(clean_path(git.group(1)), clean_path(git.group(2)))
            current.from_git = True
            index += 1
            continue
        if (
            line.startswith("--- ")
            and index + 1 < count
            and lines[index + 1].startswith("+++ ")
            and (
                index + 2 >= count
                or lines[index + 2].startswith("@@")
                or ops is None
            )
        ):
            close_hunk()
            old = clean_path(line[4:])
            new = clean_path(lines[index + 1][4:])
            if current is not None and current.from_git and not current.hunks:
                current.old, current.new = old or current.old, new or current.new
                current.from_git = False
            else:
                current = new_file(old, new)
            index += 2
            continue
        if ops is None and current is not None and current.from_git:
            if line.startswith("new file mode"):
                current.created = True
            elif line.startswith("deleted file mode"):
                current.deleted = True
            elif line.startswith("rename from "):
                current.rename = True
                current.old = clean_path(line[len("rename from "):])
            elif line.startswith("rename to "):
                current.rename = True
                current.new = clean_path(line[len("rename to "):])
        match = HUNK_HEADER.match(line)
        loose = None if match else LOOSE_HUNK.match(line)
        if match or (loose and line.startswith("@@")):
            close_hunk()
            if current is None:
                current = new_file(None, None)
            if match:
                old_start = int(match.group(1)) if match.group(1) else None
                if match.group(1):
                    old_len = int(match.group(2)) if match.group(2) is not None else 1
                else:
                    old_len = None
                if match.group(3):
                    new_len = int(match.group(4)) if match.group(4) is not None else 1
                else:
                    new_len = None
                section = match.group(5).strip()
            else:
                old_start, old_len, new_len = None, None, None
                section = loose.group(1).strip() if loose else ""
            header = (old_start, old_len, new_len, section)
            ops = []
            index += 1
            continue
        if ops is not None:
            if line.startswith("\\"):
                if ops:
                    last = ops[-1].kind
                    if current is not None:
                        if last in "- ":
                            current.old_no_newline = True
                        if last in "+ ":
                            current.new_no_newline = True
            elif line.startswith(" "):
                ops.append(Op(" ", line[1:]))
            elif line.startswith("-"):
                ops.append(Op("-", line[1:]))
            elif line.startswith("+"):
                ops.append(Op("+", line[1:]))
            elif line == "":
                ops.append(Op(" ", "", assumed=True))
            else:
                ops.append(Op(" ", line, assumed=True))
        index += 1
    close_hunk()

    edits = [builder.build() for builder in files if builder.hunks or builder.from_git
             or builder.created or builder.deleted or builder.new == DEV_NULL]
    edits = [edit for edit in edits if edit.hunks or edit.kind != "update" or edit.new_path]
    if not edits:
        raise PatchParseError("The diff has file headers but no hunks (@@ lines with changes).")
    return Patch("unified", tuple(edits), tuple(warnings))


# --------------------------------------------------------------------------- SEARCH/REPLACE


def _looks_like_path(line: str) -> str | None:
    text = line.strip()
    text = re.sub(r"^(#+\s*|File:\s*|Path:\s*|Filename:\s*)", "", text, flags=re.I)
    text = text.strip().strip("`*_").strip().rstrip(":").strip().strip("`*_")
    if not text or len(text) > 250 or text.count(" ") > 2:
        return None
    if FENCE.match(text) or SR_START.match(text) or SR_END.match(text):
        return None
    if "/" in text or "\\" in text or re.search(r"\.[A-Za-z0-9]{1,8}$", text):
        return clean_path(text, git=False)
    return None


def _hunk_from_blocks(search: list[str], replace: list[str]) -> Hunk:
    matcher = difflib.SequenceMatcher(None, search, replace, autojunk=False)
    ops: list[Op] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            ops.extend(Op(" ", line) for line in search[i1:i2])
        else:
            ops.extend(Op("-", line) for line in search[i1:i2])
            ops.extend(Op("+", line) for line in replace[j1:j2])
    return Hunk(tuple(ops))


def parse_search_replace(text: str) -> Patch:
    lines = split_lines(text)
    order: list[str | None] = []
    blocks: dict[str | None, list[Hunk]] = {}
    last_path: str | None = None
    index = 0
    count = len(lines)
    while index < count:
        if not SR_START.match(lines[index]):
            index += 1
            continue
        path = None
        back = index - 1
        while back >= 0 and (not lines[back].strip() or FENCE.match(lines[back].strip())):
            back -= 1
        if back >= 0:
            path = _looks_like_path(lines[back])
        if path is None:
            path = last_path
        start = index
        index += 1
        search: list[str] = []
        while index < count and not SR_DIVIDER.match(lines[index]):
            if SR_START.match(lines[index]) or SR_END.match(lines[index]):
                raise PatchParseError(
                    f"SEARCH block starting at line {start + 1} has no ======= divider."
                )
            search.append(lines[index])
            index += 1
        if index >= count:
            raise PatchParseError(f"SEARCH block starting at line {start + 1} is not closed.")
        index += 1
        replace: list[str] = []
        while index < count and not SR_END.match(lines[index]):
            if SR_START.match(lines[index]):
                raise PatchParseError(
                    f"REPLACE part of the block at line {start + 1} has no >>>>>>> REPLACE end."
                )
            replace.append(lines[index])
            index += 1
        if index >= count:
            raise PatchParseError(f"REPLACE part of the block at line {start + 1} is not closed.")
        index += 1
        if path not in blocks:
            blocks[path] = []
            order.append(path)
        blocks[path].append(_hunk_from_blocks(search, replace))
        last_path = path
    edits = tuple(FileEdit("update", path, tuple(blocks[path]), sequential=True) for path in order)
    if not edits:
        raise PatchParseError("No complete SEARCH/REPLACE block found.")
    return Patch("search_replace", edits)


# --------------------------------------------------------------------------- *** Begin Patch


def parse_apply_patch(text: str) -> Patch:
    lines = split_lines(text)
    warnings: list[str] = []
    start = next((i for i, line in enumerate(lines) if AP_BEGIN.match(line)), None)
    if start is None:
        warnings.append("missing *** Begin Patch line")
        start = next(i for i, line in enumerate(lines) if AP_FILE.match(line)) - 1
    end = next((i for i in range(start + 1, len(lines)) if AP_END.match(lines[i])), None)
    if end is None:
        warnings.append("missing *** End Patch line")
        end = len(lines)
    body = lines[start + 1 : end]

    edits: list[FileEdit] = []
    kind: str | None = None
    path: str | None = None
    new_path: str | None = None
    hunks: list[Hunk] = []
    ops: list[Op] = []
    anchors: list[str] = []
    at_eof = False
    added: list[str] = []

    def flush_hunk() -> None:
        nonlocal ops, anchors, at_eof
        if ops or anchors:
            hunks.append(Hunk(tuple(ops), anchors=tuple(a for a in anchors if a),
                              at_eof=at_eof, header=" / ".join(a for a in anchors if a)))
        ops, anchors, at_eof = [], [], False

    def flush_file() -> None:
        nonlocal kind, path, new_path, hunks, added
        if kind is None:
            return
        if kind == "update":
            flush_hunk()
            edits.append(FileEdit("update", path, tuple(hunks), new_path=new_path))
        elif kind == "add":
            edits.append(FileEdit("add", path, (Hunk(tuple(Op("+", line) for line in added)),)))
        elif kind == "delete":
            edits.append(FileEdit("delete", path))
        kind, path, new_path, hunks, added = None, None, None, [], []

    for line in body:
        file_match = AP_FILE.match(line)
        if file_match:
            flush_file()
            kind = file_match.group(1).lower()
            path = clean_path(file_match.group(2), git=False)
            continue
        if kind is None:
            continue
        move = AP_MOVE.match(line)
        if move and kind == "update":
            new_path = clean_path(move.group(1), git=False)
            continue
        if kind == "add":
            added.append(line[1:] if line.startswith("+") else line)
            continue
        if kind == "delete":
            continue
        if AP_EOF.match(line):
            at_eof = True
            continue
        if line.startswith("@@"):
            if ops:
                flush_hunk()
            anchors.append(line[2:].strip().strip("@").strip())
            continue
        if line.startswith((" ", "-", "+")):
            ops.append(Op(line[0], line[1:]))
        elif line == "":
            ops.append(Op(" ", "", assumed=True))
        else:
            ops.append(Op(" ", line, assumed=True))
    flush_file()
    if not edits:
        raise PatchParseError("The *** Begin Patch block contains no file operations.")
    return Patch("apply_patch", tuple(edits), tuple(warnings))

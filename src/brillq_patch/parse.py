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

from .model import FileEdit, Hunk, Op, Patch, PatchParseError, Reason

HUNK_HEADER = re.compile(
    r"^@@+[ \t]*(?:-(\d+)(?:,(\d+))?[ \t]*)?(?:\+(\d+)(?:,(\d+))?[ \t]*)?@@+(.*)$"
)
LOOSE_HUNK = re.compile(r"^@@+(?![ \t]*-?\d)(.*)$")
FENCE = re.compile(r"^(```|~~~)")
GIT_HEADER = re.compile(r"^diff --git (.+)$")
GIT_PATHS = re.compile(r'^("(?:\\.|[^"\\])*"|\S+) ("(?:\\.|[^"\\])*"|\S+)$')
COMBINED_HUNK = re.compile(r"^@@@+ -\d")
BINARY = re.compile(r"^(Binary files .+ differ|GIT binary patch)$")
GIT_VERSION = re.compile(r"^\d+\.\d+[\w.]*( \(.*\))?\s*$")
ESCAPE = re.compile(rb"\\([0-7]{3}|.)")
ESCAPED = {b"a": b"\a", b"b": b"\b", b"f": b"\f", b"n": b"\n", b"r": b"\r", b"t": b"\t", b"v": b"\v"}
FILE_NAME = re.compile(r"\w\.[A-Za-z0-9]{1,8}$")
FILLER = re.compile(
    r"(?i)(?:a|add|also|and|apply|at|change|create|edit|file|fix|for|in|modify|new|next|now|of"
    r"|patch|replace|same|the|then|to|update|with)"
)
OTHER_FILE = "\x00other file"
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
    text = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def detect_format(text: str) -> str:
    """The format of the first edit in ``text``; what an edit contains does not count."""
    lines = split_lines(text)
    for index, line in enumerate(lines):
        if AP_BEGIN.match(line) or AP_FILE.match(line):
            return "apply_patch"
        if SR_START.match(line):
            return "search_replace"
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


def _unescape(path: str) -> str:
    """Decode the escapes git writes in a quoted path, such as ``\\305\\202`` for a letter."""

    def decode(match: re.Match[bytes]) -> bytes:
        code = match.group(1)
        if len(code) == 3:
            return bytes([int(code, 8) & 0xFF])
        return ESCAPED.get(code, code)

    return ESCAPE.sub(decode, path.encode("utf-8")).decode("utf-8", "replace")


def _git_paths(rest: str) -> tuple[str | None, str | None]:
    """The two paths of a ``diff --git`` line, which may be quoted or contain spaces."""
    match = GIT_PATHS.match(rest.strip())
    if match:
        return clean_path(match.group(1)), clean_path(match.group(2))
    old, new = rest[: len(rest) // 2], rest[len(rest) // 2 + 1 :]
    if clean_path(old) == clean_path(new):
        return clean_path(old), clean_path(new)
    return None, None


def clean_path(raw: str, git: bool = True) -> str | None:
    path = raw.strip()
    if "\t" in path:
        path = path.split("\t", 1)[0]
    path = path.strip().strip("`*").strip()
    if len(path) >= 2 and path[0] == path[-1] and path[0] in "\"'":
        quoted = git and path[0] == '"' and path[1:3] in ("a/", "b/")
        path = _unescape(path[1:-1]) if quoted else path[1:-1]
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
    if len(marks) % 2:
        marks.append(len(lines))  # the last block is not closed
    kept: list[str] = []
    previous_end = 0
    for start, end in zip(marks[0::2], marks[1::2]):
        block = lines[start + 1 : end]
        first = next((line for line in block if line.startswith(("--- ", "diff --git ", "@@"))), None)
        if first is None:
            continue
        if kept and first.startswith("@@"):
            kept.extend(_header_from_prose(lines[previous_end:start], kept))
        kept.extend(block)
        previous_end = end
    if kept:
        return kept
    return [line for line in lines if not FENCE.match(line)]


def _header_from_prose(prose: list[str], before: list[str]) -> list[str]:
    """File header lines for a block that has none, when the text above it names another file."""
    last = next((clean_path(line[4:]) for line in reversed(before) if line.startswith("+++ ")), None)
    above = next((line for line in reversed(prose) if line.strip() and not FENCE.match(line)), "")
    path = _looks_like_path(above)
    if path is not None:
        return [f"--- {path}", f"+++ {path}"]
    return [OTHER_FILE] if _names_other_file(prose, last) else []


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
        self.mode_change = False
        self.problem: tuple[Reason, str] | None = None

    @property
    def only_mode_change(self) -> bool:
        return self.mode_change and not (self.hunks or self.rename or self.problem)

    def build(self) -> FileEdit:
        old, new = self.old, self.new
        if self.problem:
            return FileEdit("update", new or old, problem=self.problem)
        if not (self.hunks or self.rename or self.created or self.deleted or DEV_NULL in (old, new)):
            return FileEdit("update", new or old, problem=NOTHING)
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


NOTHING = (Reason.NO_CHANGES, "the patch names this file but contains no change for it")


def _counts_met(ops: list[Op], old_len: int | None, new_len: int | None) -> bool:
    old = sum(op.kind != "+" for op in ops)
    new = sum(op.kind != "-" for op in ops)
    return old == old_len and new == new_len


def _ends_mail(lines: list[str], at: int) -> bool:
    """Whether only the version of git follows the ``-- `` at ``at``, as in a mail of git format-patch."""
    after = [line for line in lines[at + 1 : at + 5] if line.strip()]
    return bool(after) and GIT_VERSION.match(after[0]) is not None and (
        len(after) == 1 or after[1].startswith("From "))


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
            growth = None if old_len is None or new_len is None else new_len - old_len
            current.hunks.append(
                Hunk(tuple(ops), old_start=old_start, header=section,
                     anchors=(section,) if section else (), growth=growth)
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
            current = new_file(*_git_paths(git.group(1)))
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
        if line == OTHER_FILE:
            close_hunk()
            current = None
            index += 1
            continue
        if COMBINED_HUNK.match(line):
            raise PatchParseError(
                "Combined diffs of a merge (@@@ lines) cannot be applied. Send a plain unified diff."
            )
        if ops is None and BINARY.match(line):
            if current is not None and current.from_git:
                current.problem = (Reason.UNSUPPORTED, "binary changes cannot be applied")
            else:
                warnings.append(f"not applied: {line}")
        if ops is None and current is not None and current.from_git:
            if line.startswith(("old mode ", "new mode ")) or line == "new file mode 100755":
                if not current.mode_change:
                    warnings.append(f"the file mode of {current.new or current.old} is not set")
                current.mode_change = True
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
            elif line.startswith("copy to "):
                current.new = clean_path(line[len("copy to "):])
                current.problem = (
                    Reason.UNSUPPORTED,
                    "file copies cannot be applied; send the copy as a new file with its full content",
                )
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
                section = re.sub(r"@@+$", "", loose.group(1).strip()).strip() if loose else ""
            header = (old_start, old_len, new_len, section)
            ops = []
            index += 1
            continue
        if ops is not None and header is not None:
            if line == "-- " and (_counts_met(ops, header[1], header[2]) or _ends_mail(lines, index)):
                close_hunk()  # the signature that ends a mail written by git format-patch
            elif line.startswith("\\"):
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

    edits = [builder.build() for builder in files if not builder.only_mode_change]
    if all(edit.problem == NOTHING for edit in edits):
        raise PatchParseError("The diff has file headers but no hunks (@@ lines with changes).")
    return Patch("unified", tuple(edits), tuple(warnings))


# --------------------------------------------------------------------------- SEARCH/REPLACE


def _names_other_file(prose: list[str], path: str | None) -> bool:
    """Whether the text between two edits mentions a file other than ``path``."""
    if path is None:
        return False
    name = re.split(r"[/\\]", path)[-1]
    suffix = name.rsplit(".", 1)[-1]
    for word in re.findall(r"[\w./\\-]+", " ".join(prose)):
        word = word.rstrip(".")
        other = re.split(r"[/\\]", word)[-1]
        if FILE_NAME.search(word) and other != name and (other != word or other.endswith(f".{suffix}")):
            return True
    return False


def _path_from_fence(line: str) -> str | None:
    """The file named after an opening fence, as in ```` ```python src/app.py ````."""
    words = [word for word in re.split(r"[\s:=\"'{}()]+", line.strip().strip("`~")) if FILE_NAME.search(word)]
    return clean_path(words[-1], git=False) if words else None


def _looks_like_path(line: str) -> str | None:
    text = line.strip()
    quoted = re.findall(r"`([^`\s]+)`", text)
    if len(quoted) == 1 and ("/" in quoted[0] or FILE_NAME.search(quoted[0])):
        return clean_path(quoted[0], git=False)
    text = re.sub(r"^(#+\s*|File:\s*|Path:\s*|Filename:\s*)", "", text, flags=re.I)
    text = text.strip().strip("`*_").strip().rstrip(":").strip().strip("`*_")
    if not text or len(text) > 250 or text.count(" ") > 2:
        return None
    if FENCE.match(text) or SR_START.match(text) or SR_END.match(text):
        return None
    words = text.split()
    if len(words) > 1 and all(FILLER.fullmatch(word) for word in words[:-1]):
        text = words[-1]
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


def _divider(lines: list[str], start: int, end: int) -> int | None:
    """The line between SEARCH and REPLACE, or None when there is none.

    A row of ``=`` can also underline a heading inside the block. The divider is
    as long as the opening marker and indented like it; when several lines look
    like that, the block has no single reading.
    """
    rows = [i for i in range(start + 1, end) if SR_DIVIDER.match(lines[i])]
    opening = lines[start]
    width = opening.count("<", 0, len(opening) - len(opening.lstrip()) + 9)
    margin = opening[: len(opening) - len(opening.lstrip())]
    alike = [i for i in rows if lines[i].rstrip() == margin + "=" * width]
    rows = alike or rows
    if len(rows) > 1:
        raise PatchParseError(
            f"The block starting at line {start + 1} has several lines that could be its ======= "
            "divider. Use longer markers (<<<<<<<<< SEARCH, =========, >>>>>>>>> REPLACE) or a unified diff."
        )
    return rows[0] if rows else None


def parse_search_replace(text: str) -> Patch:
    lines = split_lines(text)
    order: list[str | None] = []
    blocks: dict[str | None, list[Hunk]] = {}
    last_path: str | None = None
    previous_end = 0
    index = 0
    count = len(lines)
    while index < count:
        if not SR_START.match(lines[index]):
            index += 1
            continue
        path = None
        back = index - 1
        while path is None and back >= previous_end:
            line = lines[back].strip()
            if FENCE.match(line):
                path = _path_from_fence(line)
            elif line:
                path = _looks_like_path(line)
                break
            back -= 1
        if path is None and not _names_other_file(lines[previous_end:index], last_path):
            path = last_path
        start = index
        end = next(
            (i for i in range(start + 1, count) if SR_START.match(lines[i]) or SR_END.match(lines[i])),
            count,
        )
        divider = _divider(lines, start, end)
        if divider is None:
            raise PatchParseError(f"SEARCH block starting at line {start + 1} has no ======= divider.")
        if end == count:
            raise PatchParseError(f"REPLACE part of the block at line {start + 1} is not closed.")
        if SR_START.match(lines[end]):
            raise PatchParseError(
                f"REPLACE part of the block at line {start + 1} has no >>>>>>> REPLACE end."
            )
        search = lines[start + 1 : divider]
        replace = lines[divider + 1 : end]
        index = previous_end = end + 1
        if path not in blocks:
            blocks[path] = []
            order.append(path)
        blocks[path].append(_hunk_from_blocks(search, replace))
        last_path = path
    edits = tuple(FileEdit("update", path, tuple(blocks[path]), sequential=True) for path in order)
    if not edits:
        raise PatchParseError("No SEARCH/REPLACE block found.")
    return Patch("search_replace", edits)


# --------------------------------------------------------------------------- *** Begin Patch


def parse_apply_patch(text: str) -> Patch:
    lines = split_lines(text)
    warnings: list[str] = []

    edits: list[FileEdit] = []
    kind: str | None = None
    path: str | None = None
    new_path: str | None = None
    hunks: list[Hunk] = []
    ops: list[Op] = []
    anchors: list[str] = []
    at_eof = False
    added: list[Op] = []
    inside = False

    def flush_hunk() -> None:
        nonlocal ops, anchors, at_eof
        if ops or anchors:
            hunks.append(Hunk(tuple(ops), anchors=tuple(a for a in anchors if a),
                              at_eof=at_eof, header=" / ".join(a for a in anchors if a)))
        ops, anchors, at_eof = [], [], False

    def flush_file(closed: bool = True) -> None:
        nonlocal kind, path, new_path, hunks, added
        if kind is None:
            return
        if kind == "update":
            flush_hunk()
            edits.append(FileEdit("update", path, tuple(hunks), new_path=new_path,
                                  problem=None if hunks or new_path else NOTHING))
        elif kind == "add":
            # Lines without "+" after the last "+" line are the text around the patch,
            # unless a marker shows that the file goes on to that point.
            while (any(not op.assumed for op in added) and added[-1].assumed
                   and not (closed and added[-1].text.strip())):
                added.pop()
            edits.append(FileEdit("add", path, (Hunk(tuple(added)),)))
        elif kind == "delete":
            edits.append(FileEdit("delete", path))
        kind, path, new_path, hunks, added = None, None, None, [], []

    for line in lines:
        if AP_BEGIN.match(line):
            if inside:
                warnings.append("missing *** End Patch line")
                flush_file(closed=False)
            inside = True
            continue
        if AP_END.match(line):
            flush_file()
            inside = False
            continue
        file_match = AP_FILE.match(line)
        if file_match:
            if not inside:
                warnings.append("missing *** Begin Patch line")
                inside = True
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
            prefixed = line.startswith("+")
            added.append(Op("+", line[1:] if prefixed else line, assumed=not prefixed))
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
    if inside:
        warnings.append("missing *** End Patch line")
        flush_file(closed=False)
    if not edits:
        raise PatchParseError("The *** Begin Patch block contains no file operations.")
    return Patch("apply_patch", tuple(edits), tuple(warnings))

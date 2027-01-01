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
from collections.abc import Iterable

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
CONTROL = {b"a": b"\a", b"b": b"\b", b"f": b"\f", b"n": b"\n", b"r": b"\r", b"t": b"\t", b"v": b"\v"}
FILE_NAME = re.compile(r"\w\.[A-Za-z0-9]{1,8}$")
BARE_NAME = re.compile(  # names of files that have no usual ending
    r"(?:\.(?:bashrc|dockerignore|editorconfig|env|eslintrc|flake8|git(?:attributes|ignore|modules)"
    r"|npmrc|prettierrc|pylintrc|zshrc)|(?:Docker|Gem|Jenkins|Just|Make|Pip|Proc|Rake|Vagrant)file)$"
)
FILLER = re.compile(
    r"(?i)(?:a|add|also|and|apply|at|change|changed|create|created|edit|edited|file|fix|fixed|for|in|modified"
    r"|modify|new|next|now|of|patch|replace|same|the|then|to|update|updated|with)"
)
# What Markdown or a comment puts around a name on a line of its own.
BLOCK_MARK = re.compile(r"^(?:#+\s*|>\s*|[-+]\s+|\d+[.)]\s+|(?://+|--|;+|/\*+)\s+|<!--\s*)+|\s*(?:\*+/|-->)$")
STARS = re.compile(r"(?<!\S)_*(?:\*+(?![./*])|~~)\s*|(?:\*+|~~)_*(?=[:.,;)]*(?:\s|$))")
BOLD_STEM = re.compile(r"(\*{1,2})(\w+)\1(?=\.\w)")
CODE = re.compile(r"`([^`\s]+)`")
LINK = re.compile(r"\[([^\[\]\s]+)\]\(<?([^()<>\s]+)>?(?:\s[^()]*)?\)")
NOTE = re.compile(r"(?<=\S)(?:\s+\([^()]*\)|:\d+(?:-\d+)?|#L\d+(?:-L?\d+)?)$")  # src/app.py (new), src/app.py:10-20
ESCAPED = re.compile(r"\\([_*.~#()\[\]{}+!-])")
_LABEL = (r"(?:file(?:[ _-]?(?:name|path))?|path|plik|datei(?:name|pfad)?|pfad|fichier|chemin|archivo|ruta|arquivo"
          r"|файл|путь|ファイル|文件)")
CLOSED_LABEL = re.compile(rf"(?i)^(_+){_LABEL}(?:\1\s*:|\s*:\1)\s*(?=\S)")
LABEL = re.compile(rf"(?i)^(_*){_LABEL}\s*[:=]\s*(?=\S)")
OTHER_FILE = "\x00other file"
NAMED = "\x00named\x00"
MENTIONED = "\x00mentioned\x00"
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
        return CONTROL.get(code, code)

    return ESCAPE.sub(decode, path.encode("utf-8")).decode("utf-8", "replace")


def _header_names(old: str, new: str) -> tuple[str | None, str | None, tuple[str, ...]]:
    """The two names in the header of a diff, and every reading when ``a/`` or ``b/`` can be a folder.

    Git puts ``a/`` before the old name and ``b/`` before the new one. The same letter on both
    sides, or a letter on one side alone, can be a folder of the project as well.
    """
    full = [clean_path(old, prefix=True), clean_path(new, prefix=True)]
    marks = [(name or "")[:2] if (name or "").startswith(("a/", "b/")) else "" for name in full]
    if full[0] == DEV_NULL and marks[1] == "b/":
        marks[0] = "a/"
    if full[1] == DEV_NULL and marks[0] == "a/":
        marks[1] = "b/"
    names = clean_path(old), clean_path(new)
    if marks in (["a/", "b/"], ["b/", "a/"], ["", ""]):
        return *names, ()
    return *names, tuple(dict.fromkeys(name for name in (*reversed(names), *full) if name and name != DEV_NULL))


def _git_paths(rest: str) -> tuple[str | None, str | None, tuple[str, ...]]:
    """The two paths of a ``diff --git`` line, which may be quoted or contain spaces."""
    match = GIT_PATHS.match(rest.strip())
    if match:
        return _header_names(match.group(1), match.group(2))
    old, new = rest[: len(rest) // 2], rest[len(rest) // 2 + 1 :]
    if clean_path(old) == clean_path(new):
        return _header_names(old, new)
    return None, None, ()


def _renamed(raw: str, known: str | None) -> str | None:
    """The name in a ``rename from`` or ``rename to`` line, which git writes without ``a/`` and ``b/``."""
    text = raw.strip()
    if known is not None and clean_path(text) == known:
        return known
    if len(text) > 2 and text[0] == text[-1] == '"':
        return _unescape(text[1:-1])
    return clean_path(text, git=False)


def clean_path(raw: str, git: bool = True, prefix: bool = False) -> str | None:
    """The file name in ``raw`` without quotes, code marks and a time stamp.

    ``git`` reads it as in the header of a diff, where ``a/`` and ``b/`` are no part of the
    name; ``prefix`` keeps these letters. Underscores always belong to the name.
    """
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
    if git and not prefix and path.startswith(("a/", "b/")):
        path = path[2:]
    while path.startswith("./"):
        path = path[2:]
    return path or None


# --------------------------------------------------------------------------- names in the text around an edit


def _unmarked(name: str) -> tuple[str, ...]:
    """Every way to read a name that can stand in ``_italics_`` or in ``__bold__``, the most likely first.

    Underscores at the beginning alone belong to the name, as in ``_config.yml`` and
    ``__init__.py``. Only underscores on both sides can be marks as well.
    """
    head, tail = len(name) - len(name.lstrip("_")), len(name) - len(name.rstrip("_"))
    if not head or not tail or head == len(name):
        return (name,)
    pair = min(head, tail, 3)
    ways = [name[pair:-pair], name[:-tail], name]
    if re.match(r"__(?!_)\w*[^\W_]__\.", name):  # __init__.py__ is rather __init__.py than init__.py in bold
        ways[:2] = ways[1::-1]
    return tuple(dict.fromkeys(ways))


def _readings(text: str) -> tuple[str, ...]:
    """Every file name that Markdown text can mean. ``\\_`` is an underscore, or a folder of Windows before one."""
    plain = ESCAPED.sub(r"\1", text)
    ways = [plain]
    if plain != text and not text.startswith("\\"):
        ways = [text, plain] if "\\" in plain else [plain, text]
    return _cleaned(name for way in ways for name in _unmarked(way))


def _cleaned(names: Iterable[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(path for name in names if (path := clean_path(name, git=False))))


def _is_name(text: str) -> bool:
    plain = text.rstrip("_")
    return "/" in text or "\\" in text or bool(re.search(r"\.[A-Za-z0-9]{1,8}$", plain) or BARE_NAME.match(plain))


def _named_on(line: str) -> tuple[str, ...]:
    """The file that a line above an edit names: nothing when it names none, one name when that is clear, or
    every name that it can mean."""
    text = line.strip()
    if FENCE.match(text) or SR_START.match(text) or SR_END.match(text):
        return ()
    spans = {span for span in CODE.findall(text) if "/" in span or FILE_NAME.search(span) or BARE_NAME.match(span)}
    if len(spans) == 1:
        return _cleaned(spans)
    link = LINK.search(text)
    if link and not spans:
        shown = _readings(STARS.sub("", link.group(1)))
        target = link.group(2).split("#")[0]
        return tuple(name for name in dict.fromkeys((*(() if ":" in target else _cleaned([target])), *shown)) if _is_name(name))
    text = BLOCK_MARK.sub("", text)
    if BOLD_STEM.search(text):  # a chat window shows __init__.py as init in bold, and copying gives **init**.py
        marked = BOLD_STEM.sub(lambda match: "_" * len(match[1]) + match[2] + "_" * len(match[1]), text)
        return tuple(dict.fromkeys((*_named_on(marked), *_named_on(BOLD_STEM.sub(r"\2", text)))))
    text = NOTE.sub("", STARS.sub("", text).strip("` ").rstrip(" :.,;").strip("` "))
    opened = 0  # underscores before a label or a word such as "Update" that are not closed there
    if label := CLOSED_LABEL.match(text) or LABEL.match(text):
        opened = 0 if label.re is CLOSED_LABEL else len(label.group(1))
        text = text[label.end():]
    words = text.split()
    if len(words) > 1 and all(FILLER.fullmatch(word.strip("_")) or not re.search(r"\w", word) for word in words[:-1]):
        first = words[0]
        opened = max(opened, len(first) - len(first.lstrip("_")) - (len(first) - len(first.rstrip("_"))))
        text = words[-1]
    text = re.sub(r"[:.,;]+(_+)$", r"\1", text.strip("` "))
    if opened and text.endswith("_" * opened):
        text = text[:-opened]
    if not text or len(text) > 250 or text.count(" ") > 2 or "`" in text or not _is_name(text):
        return ()
    return _readings(text)


def _mentioned(prose: list[str], names: tuple[str, ...]) -> tuple[list[str], bool]:
    """Names of other files in the text between two edits, and whether one of them is surely a file.

    A word such as ``os.path`` only looks like a name, so a word without a folder is sure
    only when it ends like the file named before.
    """
    known = {re.split(r"[/\\]", name)[-1] for name in names}
    endings = {name.rsplit(".", 1)[-1] for name in known}
    found: list[str] = []
    sure = False
    for word in re.findall(r"[\w./\\-]+", " ".join(prose)) if names else ():
        word = word.rstrip(".")
        last = re.split(r"[/\\]", word)[-1]
        plain = last.rstrip("_")
        if not (FILE_NAME.search(plain) or BARE_NAME.match(plain)) or not known.isdisjoint(_unmarked(last)):
            continue
        found += _unmarked(word)
        sure = sure or last != word or plain.rsplit(".", 1)[-1] in endings
    return found, sure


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
    """A line that stands for the missing file header of a block, when the text above it names another file."""
    last = next((_cleaned(line[len(NAMED):].split("\0")) if line.startswith(NAMED) else (clean_path(line[4:]) or "",)
                 for line in reversed(before) if line.startswith(("+++ ", NAMED))), ())
    above = next((line for line in reversed(prose) if line.strip() and not FENCE.match(line)), "")
    names = _named_on(above)
    if names:
        return [NAMED + "\0".join(names)]
    others, sure = _mentioned(prose, last)
    return [OTHER_FILE] if sure else [MENTIONED + "\0".join(others)] if others else []


class _FileBuilder:
    def __init__(self, old: str | None = None, new: str | None = None, readings: tuple[str, ...] = ()) -> None:
        self.old = old
        self.new = new
        self.readings = readings
        self.mentioned: list[str] = []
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
                            new_no_newline=self.new_no_newline, readings=self.readings)
        if self.deleted or new == DEV_NULL:
            return FileEdit("delete", old, tuple(self.hunks), old_no_newline=self.old_no_newline,
                            readings=self.readings)
        if old and new and old != new:
            if self.rename:
                return FileEdit("update", old, tuple(self.hunks), new_path=new,
                                old_no_newline=self.old_no_newline,
                                new_no_newline=self.new_no_newline)
            return FileEdit("update", new, tuple(self.hunks),
                            old_no_newline=self.old_no_newline,
                            new_no_newline=self.new_no_newline,
                            path_candidates=(new, old), readings=self.readings)
        return FileEdit("update", old or new, tuple(self.hunks),
                        old_no_newline=self.old_no_newline,
                        new_no_newline=self.new_no_newline,
                        readings=self.readings, mentioned=tuple(dict.fromkeys(self.mentioned)))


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

    def new_file(old: str | None, new: str | None, readings: tuple[str, ...] = ()) -> _FileBuilder:
        builder = _FileBuilder(old, new, readings)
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
            old, new, readings = _header_names(line[4:], lines[index + 1][4:])
            if current is not None and current.from_git and not current.hunks:
                current.old, current.new = old or current.old, new or current.new
                current.readings = readings
                current.from_git = False
            else:
                current = new_file(old, new, readings)
            index += 2
            continue
        if line == OTHER_FILE or line.startswith((NAMED, MENTIONED)):
            close_hunk()
            names = tuple(line.split("\0")[2:])
            if line.startswith(MENTIONED) and current is not None:
                current.mentioned += names
            elif names:
                current = new_file(names[0], names[0], names if len(names) > 1 else ())
            else:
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
                current.old = _renamed(line[len("rename from "):], current.old)
            elif line.startswith("rename to "):
                current.rename = True
                current.new = _renamed(line[len("rename to "):], current.new)
            elif line.startswith("copy to "):
                current.new = _renamed(line[len("copy to "):], current.new)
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


def _path_from_fence(line: str) -> tuple[str, ...]:
    """The file named after an opening fence, as in ```` ```python src/app.py ````."""
    words = [word for word in re.split(r"[\s:=\"'{}()]+", line.strip().strip("`~"))
             if FILE_NAME.search(word) or BARE_NAME.match(word)]
    return _cleaned(words[-1:])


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
    blocks: dict[tuple[str, ...], list[Hunk]] = {}
    mentioned: dict[tuple[str, ...], list[str]] = {}
    last: tuple[str, ...] = ()
    previous_end = 0
    index = 0
    count = len(lines)
    while index < count:
        if not SR_START.match(lines[index]):
            index += 1
            continue
        names: tuple[str, ...] = ()
        others: list[str] = []
        back = index - 1
        while not names and back >= previous_end:
            line = lines[back].strip()
            if FENCE.match(line):
                names = _path_from_fence(line)
            elif line:
                names = _named_on(line)
                break
            back -= 1
        if not names:
            others, sure = _mentioned(lines[previous_end:index], last)
            names, others = ((), []) if sure else (last, others)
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
        blocks.setdefault(names, []).append(_hunk_from_blocks(search, replace))
        mentioned.setdefault(names, []).extend(others)
        last = names
    edits = tuple(FileEdit("update", names[0] if names else None, tuple(hunks), sequential=True,
                           readings=names if len(names) > 1 else (),
                           mentioned=tuple(dict.fromkeys(mentioned[names]))) for names, hunks in blocks.items())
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

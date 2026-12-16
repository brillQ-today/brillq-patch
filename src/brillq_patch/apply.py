"""Applying parsed edits to text or to a directory."""

from __future__ import annotations

import contextlib
import itertools
from dataclasses import replace
from pathlib import Path

from .fsutil import (
    TextFile,
    UnsafePathError,
    commit_write,
    encode_text,
    read_text,
    resolve_inside,
    stage_write,
)
from .match import FileIndex, Match, Miss, closest, find_all, locate, reindent_ops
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
from .normalize import TIERS, character_class, restore_plain, rstrip
from .parse import parse_patch

DEFAULT = Options()


def split_text(text: str) -> tuple[list[str], bool]:
    body = text.replace("\r\n", "\n")
    if body == "":
        return [], False
    final = body.endswith("\n")
    lines = body.split("\n")
    if final:
        lines.pop()
    return lines, final


def join_text(lines: list[str], final: bool) -> str:
    if not lines:
        return ""
    return "\n".join(lines) + ("\n" if final else "")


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


def _render(hunk: Hunk, window: list[str], match: Match, file_lines: list[str]) -> tuple[list[str], int]:
    if match.reindent:
        added = reindent_ops(hunk, window)
    else:
        added = [op.text if op.kind == "+" else None for op in hunk.ops]
    added, restored = _restore_characters(hunk, window, added, file_lines)
    out: list[str] = []
    pos = 0
    for op, text in zip(hunk.ops, added):
        if op.kind == " ":
            out.append(window[pos])
            pos += 1
        elif op.kind == "-":
            pos += 1
        else:
            out.append(text if text is not None else op.text)
    return out, restored


def _already_applied(index: FileIndex, hunk: Hunk) -> bool:
    after = list(hunk.after)
    if not after:
        return False
    if len(after) < 2 and not any(op.kind == "+" for op in hunk.ops):
        return False
    for name, key in TIERS:
        found = find_all(index, after, name, key)
        if len(found) == 1:
            return True
        if len(found) > 1:
            return False
    return False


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


def _place(
    index: FileIndex, hunk: Hunk, number: int, options: Options, cursor: int, ordered: bool
) -> tuple[HunkResult, tuple[int, int, list[str]] | None]:
    header = hunk.header
    result = locate(index, hunk, options, cursor, ordered)
    note = ""
    if _rank(result) >= 2:
        alternative = _with_prefix_restored(hunk)
        if alternative is not None:
            retry = locate(index, alternative, options, cursor, ordered)
            if _rank(retry) < _rank(result):
                result, hunk = retry, alternative
                note = "context lines had lost their leading space; restored it"
    if isinstance(result, Miss):
        shorter = _trimmed(hunk)
        if shorter is not None:
            retry = locate(index, shorter, options, cursor, ordered)
            if isinstance(retry, Match):
                result = retry
                note = f"ignored {hunk.trailing_assumed} trailing line(s) without a diff prefix"
                hunk = shorter
    if isinstance(result, Miss):
        if (
            result.reason != "ambiguous"
            and options.detect_already_applied
            and _already_applied(index, hunk)
        ):
            return HunkResult(number, Status.ALREADY_APPLIED, header,
                              message="the change is already present in the file"), None
        reason = {
            "ambiguous": Reason.AMBIGUOUS,
            "no_context": Reason.NO_CONTEXT,
        }.get(result.reason, Reason.NOT_FOUND)
        near = closest(index, hunk) if reason is Reason.NOT_FOUND else None
        return HunkResult(number, Status.REJECTED, header, reason=reason,
                          message=result.message, candidates=result.candidates,
                          closest=near), None
    if not hunk.changes:
        return HunkResult(number, Status.ALREADY_APPLIED, header, strategy=result.strategy,
                          line=result.start + 1, message="the hunk contains no changes"), None
    window = index.lines[result.start : result.start + result.length]
    rendered, restored = _render(hunk, window, result, index.lines)
    if restored:
        extra = f"plain characters restored in {restored} added line(s) (the patch arrived with typographic ones)"
        note = f"{note}; {extra}" if note else extra
    if rendered == window:
        return HunkResult(number, Status.ALREADY_APPLIED, header, strategy=result.strategy,
                          line=result.start + 1,
                          message="the change is already present in the file"), None
    return (
        HunkResult(number, Status.APPLIED, header, strategy=result.strategy,
                   line=result.start + 1, message=note),
        (result.start, result.length, rendered),
    )


def apply_hunks(lines: list[str], edit: FileEdit, options: Options = DEFAULT) -> tuple[list[str], list[HunkResult]]:
    """Apply all hunks of ``edit`` to ``lines``; on any rejection return the input unchanged."""
    results: list[HunkResult] = []
    if edit.sequential:
        current = list(lines)
        for number, hunk in enumerate(edit.hunks, 1):
            index = FileIndex(current)
            outcome, placement = _place(index, hunk, number, options, 0, ordered=False)
            results.append(outcome)
            if placement is not None:
                start, length, rendered = placement
                current = current[:start] + rendered + current[start + length :]
        if any(item.status is Status.REJECTED for item in results):
            return list(lines), results
        return current, results

    index = FileIndex(list(lines))
    placements: list[tuple[int, int, list[str], int]] = []
    cursor = 0
    for number, hunk in enumerate(edit.hunks, 1):
        outcome, placement = _place(index, hunk, number, options, cursor, ordered=True)
        results.append(outcome)
        if placement is not None:
            start, length, rendered = placement
            placements.append((start, length, rendered, number))
            cursor = start + length
    placements.sort(key=lambda item: (item[0], item[3]))
    for earlier, later in itertools.pairwise(placements):
        if earlier[0] + earlier[1] > later[0] or (earlier[0] == later[0] and earlier[1] == 0 == later[1]):
            item = results[later[3] - 1]
            results[later[3] - 1] = HunkResult(
                item.index, Status.REJECTED, item.header, reason=Reason.AMBIGUOUS,
                message=f"overlaps hunk {earlier[3]} (lines {earlier[0] + 1} to "
                        f"{earlier[0] + max(earlier[1], 1)})",
            )
    if any(item.status is Status.REJECTED for item in results):
        return list(lines), results
    out = list(lines)
    for start, length, rendered, _ in sorted(placements, key=lambda item: -item[0]):
        out[start : start + length] = rendered
    return out, results


def _status(results: list[HunkResult]) -> Status:
    if any(item.status is Status.REJECTED for item in results):
        return Status.REJECTED
    if results and all(item.status is Status.ALREADY_APPLIED for item in results):
        return Status.ALREADY_APPLIED
    return Status.APPLIED


def _final_newline(edit: FileEdit, before_lines: list[str], had_final: bool, after: list[str]) -> bool:
    if edit.new_no_newline:
        return False
    if edit.old_no_newline:
        return True
    if not before_lines and after:
        return True
    return had_final


def _added_content(edit: FileEdit) -> list[str]:
    lines: list[str] = []
    for hunk in edit.hunks:
        lines.extend(op.text for op in hunk.ops if op.kind != "-")
    return lines


def update_text(text: str, edit: FileEdit, options: Options = DEFAULT) -> FileResult:
    lines, final = split_text(text)
    new_lines, results = apply_hunks(lines, edit, options)
    status = _status(results)
    result = FileResult(edit.path, edit.kind, status, results, new_path=edit.new_path)
    if status is Status.REJECTED:
        result.reason = Reason.HUNK_REJECTED
        result.text = text
        return result
    result.text = join_text(new_lines, _final_newline(edit, lines, final, new_lines))
    return result


def _pick_edit(patch: Patch, path: str | None) -> FileEdit:
    if len(patch.files) == 1 and path is None:
        return patch.files[0]
    if path is not None:
        for edit in patch.files:
            if path in (edit.path, edit.new_path, *edit.path_candidates):
                return edit
        if len(patch.files) == 1 and patch.files[0].path is None:
            return patch.files[0]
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
    edit = _pick_edit(parsed, path)
    newline = "\r\n" if text.count("\r\n") and text.count("\r\n") * 2 >= text.count("\n") else "\n"
    if edit.kind == "add":
        content = _added_content(edit)
        new_text = join_text(content, not edit.new_no_newline)
        if text and split_text(text)[0] != content:
            return FileResult(edit.path, "add", Status.REJECTED, reason=Reason.FILE_EXISTS,
                              message="the file already has different content", text=text)
        status = Status.ALREADY_APPLIED if text else Status.APPLIED
        return FileResult(edit.path, "add", status, text=new_text.replace("\n", newline))
    if edit.kind == "delete":
        return FileResult(edit.path, "delete", Status.APPLIED, text="")
    result = update_text(text, edit, options)
    if result.text is not None and newline != "\n":
        result.text = result.text.replace("\r\n", "\n").replace("\n", newline)
    return result


class _Workspace:
    """In-memory view of files touched by a patch, written only at the end."""

    def __init__(self, root: Path, options: Options) -> None:
        self.root = root
        self.options = options
        self.files: dict[Path, TextFile | None] = {}
        self.original_exists: dict[Path, bool] = {}
        self.changed: set[Path] = set()

    def resolve(self, rel: str) -> Path:
        return resolve_inside(self.root, rel, self.options.allow_git_dir)

    def exists(self, path: Path) -> bool:
        if path in self.files:
            return self.files[path] is not None
        return path.is_file()

    def load(self, path: Path) -> TextFile:
        if path in self.files:
            current = self.files[path]
            if current is None:
                raise FileNotFoundError(path)
            return current
        data = read_text(path)
        self.files[path] = data
        self.original_exists[path] = True
        return data

    def store(self, path: Path, text: str, like: TextFile | None = None) -> None:
        if path not in self.original_exists:
            self.original_exists[path] = path.is_file()
        newline = like.newline if like else "\n"
        self.files[path] = TextFile(text, newline, like.bom if like else False,
                                    like.mode if like else None)
        self.changed.add(path)

    def remove(self, path: Path) -> None:
        if path not in self.original_exists:
            self.original_exists[path] = path.is_file()
        self.files[path] = None
        self.changed.add(path)

    def commit(self) -> None:
        staged: list[tuple[str, Path]] = []
        try:
            for path in sorted(self.changed):
                content = self.files[path]
                if content is not None:
                    data = encode_text(content.text, content.newline, content.bom)
                    staged.append((stage_write(path, data, content.mode), path))
        except BaseException:
            for tmp, _ in staged:
                Path(tmp).unlink(missing_ok=True)
            raise
        for tmp, path in staged:
            commit_write(tmp, path)
        for path in sorted(self.changed):
            if self.files[path] is None and path.exists():
                path.unlink()


def _apply_file(ws: _Workspace, edit: FileEdit, default_path: str | None) -> FileResult:
    rel = edit.path or default_path
    if rel is None:
        return FileResult(None, edit.kind, Status.REJECTED, reason=Reason.NO_PATH,
                          message="the patch does not say which file to change")
    candidates = [c for c in (edit.path_candidates or (rel,)) if c]
    try:
        paths = [(c, ws.resolve(c)) for c in candidates]
    except UnsafePathError as error:
        return FileResult(rel, edit.kind, Status.REJECTED, reason=Reason.UNSAFE_PATH,
                          message=str(error))
    rel, full = next(((c, p) for c, p in paths if ws.exists(p)), paths[0])

    if edit.kind == "add":
        content = _added_content(edit)
        text = join_text(content, not edit.new_no_newline)
        if ws.exists(full):
            current = ws.load(full)
            if split_text(current.text)[0] == content:
                return FileResult(rel, "add", Status.ALREADY_APPLIED,
                                  message="the file already exists with this content")
            return FileResult(rel, "add", Status.REJECTED, reason=Reason.FILE_EXISTS,
                              message="the file already exists with different content")
        ws.store(full, text)
        return FileResult(rel, "add", Status.APPLIED, text=text)

    if edit.kind == "delete":
        if not ws.exists(full):
            return FileResult(rel, "delete", Status.ALREADY_APPLIED,
                              message="the file does not exist")
        if edit.hunks:
            try:
                current = ws.load(full)
            except UnicodeDecodeError:
                current = None
            if current is not None:
                expected = [rstrip(op.text) for h in edit.hunks for op in h.ops if op.kind != "+"]
                actual = [rstrip(line) for line in split_text(current.text)[0]]
                if expected and expected != actual:
                    return FileResult(rel, "delete", Status.REJECTED,
                                      reason=Reason.CONTENT_MISMATCH,
                                      message="the file content differs from the lines the patch deletes")
        ws.remove(full)
        return FileResult(rel, "delete", Status.APPLIED)

    if not ws.exists(full):
        if edit.hunks and all(not hunk.before for hunk in edit.hunks):
            content = _added_content(edit)
            text = join_text(content, not edit.new_no_newline)
            ws.store(full, text)
            return FileResult(rel, "add", Status.APPLIED, text=text,
                              message="created the file because every hunk only adds lines")
        return FileResult(rel, "update", Status.REJECTED, reason=Reason.FILE_MISSING,
                          message="the file does not exist")
    try:
        current = ws.load(full)
    except UnicodeDecodeError:
        return FileResult(rel, "update", Status.REJECTED, reason=Reason.DECODE_ERROR,
                          message="the file is not UTF-8 text")
    result = update_text(current.text, edit, ws.options)
    result.path = rel
    if result.status is Status.REJECTED:
        return result
    target = full
    if edit.new_path:
        try:
            target = ws.resolve(edit.new_path)
        except UnsafePathError as error:
            return FileResult(rel, "update", Status.REJECTED, result.hunks,
                              reason=Reason.UNSAFE_PATH, message=str(error))
        if target != full and ws.exists(target):
            return FileResult(rel, "update", Status.REJECTED, result.hunks,
                              new_path=edit.new_path, reason=Reason.FILE_EXISTS,
                              message="the target of the move already exists")
    if result.status is Status.APPLIED or target != full:
        ws.store(target, result.text or "", current)
        if target != full:
            ws.remove(full)
            result.status = Status.APPLIED
    return result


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
    write the files that did succeed). Writes are atomic per file and keep line
    endings, a UTF-8 byte order mark and file permissions.
    """
    options = options or DEFAULT
    parsed = parse_patch(patch) if isinstance(patch, str) else patch
    ws = _Workspace(Path(root), options)
    report = PatchResult(parsed.format, warnings=list(parsed.warnings), dry_run=dry_run)
    for edit in parsed.files:
        report.files.append(_apply_file(ws, edit, default_path))
    if dry_run:
        return report
    if report.ok or partial:
        if not report.ok:
            rejected = set()
            for item in report.files:
                if item.status is Status.REJECTED and item.path:
                    with contextlib.suppress(UnsafePathError):
                        rejected.add(ws.resolve(item.path))
            ws.changed -= rejected
        if ws.changed:
            ws.commit()
            report.written = True
    return report

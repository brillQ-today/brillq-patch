"""Applying parsed edits to text or to a directory."""

from __future__ import annotations

import contextlib
import errno
import hashlib
import itertools
from collections.abc import Iterable, Sequence
from dataclasses import replace
from pathlib import Path

from .characters import Evidence, reads, settle_new
from .fsutil import (
    NotTextError,
    TextFile,
    UnsafePathError,
    read_text,
    resolve_inside,
    stored,
    with_execution,
    write_all,
)
from .hunks import DEFAULT, REPAIR, Body, Job, place_hunks, same_lines
from .model import FileEdit, FileResult, HunkResult, Options, Patch, PatchResult, Reason, Status
from .normalize import rstrip
from .parse import parse_patch
from .undo import Backup

MARK = "\ufeff"  # the byte order mark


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


def _made(edit: FileEdit, options: Options, evidence: Evidence, name: str | None) -> FileResult:
    """The file that the patch makes: its text, and what had to be repaired for it."""
    lines = _added_content(edit)
    text = Body([], False).render(lines, not edit.new_no_newline)
    result = FileResult(name, "add", Status.APPLIED, text=text)
    if options.mode == "exact" or _is_result(edit, text):
        return result
    settled = settle_new(lines, name, evidence)
    if not settled.notes:
        return result
    result.text = Body([], False).render([line or "" for line in settled.lines], not edit.new_no_newline)
    sure = 1.0 if _is_result(edit, result.text) else min((REPAIR[name] for name in settled.repairs), default=1.0)
    if sure < options.min_confidence:
        return FileResult(name, "add", Status.REJECTED, reason=Reason.UNCERTAIN,
                          message=f"the file needs a repair, and its confidence is only {sure:g}")
    result.hunks = [HunkResult(1, Status.APPLIED, line=1, message="; ".join(settled.notes), confidence=sure,
                               repairs=tuple(sorted(settled.repairs)))]
    return result


def _same_text(text: str, made: FileResult) -> bool:
    """Whether a file that exists already has the content that the patch wants to give it."""
    return made.ok and same_lines(Body.of(text.removeprefix(MARK)).lines, Body.of((made.text or "").removeprefix(MARK)).lines)


def _refused(edit: FileEdit, path: str | None) -> FileResult:
    reason, message = edit.problem or (Reason.NO_CHANGES, "")
    return FileResult(path, edit.kind, Status.REJECTED, reason=reason, message=message)


def _content_mismatch(path: str | None) -> FileResult:
    return FileResult(path, "delete", Status.REJECTED, reason=Reason.CONTENT_MISMATCH,
                      message="the file content differs from the lines the patch deletes")


def _deletes_exactly(edit: FileEdit, text: str, options: Options) -> bool:
    """Whether the lines a deletion shows, if it shows any, are the whole file."""
    text = text if _shows_mark(edit) else text.removeprefix(MARK)
    if not edit.hunks:
        return not (options.mode == "exact" and edit.well_formed and text)
    ops = [op for hunk in edit.hunks for op in hunk.ops]
    if any(op.kind == "+" for op in ops):
        return False
    if options.mode == "exact":
        return text == "\n".join(op.text for op in ops) + ("" if edit.old_no_newline else "\n")
    return [rstrip(op.text) for op in ops] == [rstrip(line) for line in Body.of(text).lines]


def _is_version(text: str, name: str) -> bool:
    """Whether git calls this content by the name that stands in the ``index`` line of a diff."""
    content = text.encode("utf-8", "surrogateescape")
    return any(hashlib.new(kind, b"blob %d\x00" % len(content) + content, usedforsecurity=False).hexdigest().startswith(name)
               for kind in ("sha1", "sha256"))


def _is_result(edit: FileEdit, text: str | None) -> bool:
    """Whether a text is the content that git's ``index`` line names as the result of the diff."""
    return edit.ids is not None and text is not None and _is_version(text, edit.ids[1])


def _shows_mark(edit: FileEdit) -> bool:
    """Whether the lines that a diff repeats begin with the byte order mark of the file."""
    return edit.well_formed and any(op.kind != "+" and op.text.startswith(MARK) for hunk in edit.hunks[:1] for op in hunk.ops)


def _from_proven_version(text: str, edit: FileEdit, options: Options) -> FileResult | None:
    """The result when git's names prove that the diff was made from, or leads to, exactly this text."""
    if edit.ids is None or not edit.well_formed or not edit.hunks:
        return None
    old, new = edit.ids
    if options.detect_already_applied and _is_version(text, new):
        return FileResult(edit.path, edit.kind, Status.ALREADY_APPLIED, [
            HunkResult(number, Status.ALREADY_APPLIED, hunk.header, line=max(hunk.new_start or 1, 1), claimed_line=hunk.old_start,
                       message="the change is already present in the file")
            for number, hunk in enumerate(edit.hunks, 1)], new_path=edit.new_path, text=text)
    if not _is_version(text, old):
        return None
    result = _updated(text, edit, options, Evidence(), proven=True)
    sure = result.ok and (_is_version(result.text or "", new) or all(hunk.before for hunk in edit.hunks))
    return result if sure else None


def _updated(text: str, edit: FileEdit, options: Options, evidence: Evidence, proven: bool = False) -> FileResult:
    body = Body.of(text)
    another = not proven and edit.well_formed and edit.ids is not None
    job = Job(options, edit, evidence, proven, another, body.open_end, body.final or not body.lines)
    new_lines, results, at_end = place_hunks(body.lines, job)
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


def update_text(text: str, edit: FileEdit, options: Options = DEFAULT, evidence: Evidence | None = None,
                name: str | None = None) -> FileResult:
    """Apply the hunks of one file to its text.

    ``evidence`` is what the rest of the patch says about its characters, and ``name`` the name of the file when the
    patch does not give it.
    """
    proven = _from_proven_version(text, edit, options)
    if proven is not None:
        return proven
    mark = MARK if text.startswith(MARK) and not _shows_mark(edit) else ""
    result = _weighed(text[len(mark) :], edit, options, Evidence() if evidence is None else evidence, edit.new_path or name or edit.path)
    result.text = mark + result.text if result.text else ""
    if result.changed and _is_result(edit, result.text):  # then every repair was right
        for hunk in result.hunks:
            hunk.confidence = 1.0 if hunk.status is Status.APPLIED else None
    return result


def _weighed(text: str, edit: FileEdit, options: Options, known: Evidence, name: str | None) -> FileResult:
    """Apply the hunks with the characters of the patch that are meant, as far as anything proves it."""
    own = Evidence(set(known.altered))
    result = _updated(text, edit, options, own)
    # The language of the file can be the proof: it was valid before, and is not with the characters as sent.
    if own.sent and result.changed and [*reads(name, text, result.text or "")] == [True, False]:
        for kinds in (kinds for size in range(1, len(own.sent) + 1) for kinds in itertools.combinations(sorted(own.sent), size)):
            restored = _updated(text, edit, options, Evidence(set(own.altered), certain=frozenset(kinds)))
            if all(reads(name, restored.text or "")):
                result, own = restored, Evidence(own.altered | set(kinds), own.open - set(kinds))
                break
    known.altered |= own.altered
    known.open |= own.open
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
    parsed = parse_patch(patch, options.mode == "exact") if isinstance(patch, str) else patch
    edits = _pick_edits(parsed, path)
    evidence = Evidence()
    done, current = _edit_in_turn(text, edits, options, evidence, path)
    if evidence.open & evidence.altered:  # a later change has shown what happened to the characters of this patch
        done, current = _edit_in_turn(text, edits, options, Evidence(evidence.altered), path)
    result = done[-1]
    if len(done) > 1:
        result.hunks = [replace(hunk, index=number) for number, hunk in enumerate(
            (hunk for part in done for hunk in part.hunks), 1)]
        if result.ok and any(part.changed for part in done):
            result.status = Status.APPLIED
    result.text = current if result.ok else text
    return result


def _edit_in_turn(text: str, edits: list[FileEdit], options: Options, evidence: Evidence,
                  name: str | None) -> tuple[list[FileResult], str]:
    done: list[FileResult] = []
    for edit in edits:
        done.append(_apply_edit_to_text(text, edit, options, evidence, name))
        if not done[-1].ok:
            break
        text = done[-1].text or ""
    return done, text


def _apply_edit_to_text(text: str, edit: FileEdit, options: Options, evidence: Evidence, name: str | None) -> FileResult:
    if edit.problem:
        return _refused(edit, edit.path)
    if edit.kind == "add":
        made = _made(edit, options, evidence, edit.path or name)
        if not text:
            return replace(made, path=edit.path)
        if not _same_text(text, made):
            return FileResult(edit.path, "add", Status.REJECTED, reason=Reason.FILE_EXISTS,
                              message="the file already has different content")
        return FileResult(edit.path, "add", Status.ALREADY_APPLIED, text=text)
    if edit.kind == "delete":
        if not _deletes_exactly(edit, text, options):
            return _content_mismatch(edit.path)
        return FileResult(edit.path, "delete", Status.APPLIED, text="")
    return update_text(text, edit, options, evidence, name)


class _Workspace:
    """In-memory view of files touched by a patch, written only at the end.

    Files are keyed by their real location, so that a file reached under two names
    (through a symbolic link) is one file.
    """

    def __init__(self, root: Path, options: Options, evidence: Evidence) -> None:
        self.root = root
        self.options = options
        self.evidence = evidence
        self.files: dict[Path, TextFile | None] = {}
        self.leaving: set[Path] = set()  # files that a later part of the same diff moves or deletes
        self.aside: dict[Path, TextFile] = {}  # and their content, once another file has taken the name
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
            if parent in planned or (parent.is_file() and parent not in self.files):
                return f"{parent.name} is a file, not a directory"
        return ""

    def set_aside(self, entry: Path) -> None:
        """Keep the content of a file whose name is needed before its own turn comes to leave."""
        key = self._key(entry)
        if key in self.leaving and self.exists(entry) and key not in self.aside:
            self.aside[key] = self.load(entry, foreign=True, binary=True)
            self.files[key] = None

    def load(self, entry: Path, foreign: bool = False, binary: bool = False) -> TextFile:
        """The text of a file. ``foreign`` accepts one that is not UTF-8, ``binary`` one that is no text."""
        key = self._key(entry)
        content = self.aside.get(key) or self.files.get(key)
        if content is None:
            content = self.files[key] = read_text(key)
        if content.binary and not binary:
            raise NotTextError("the file is binary")
        if content.foreign and not foreign:
            raise NotTextError("the file is not UTF-8 text")
        return content

    def store(self, entry: Path, text: str, like: TextFile) -> None:
        key = self._key(entry)
        self.files[key] = replace(like, text=text)
        self.changed.add(key)

    def remove(self, entry: Path) -> None:
        """Remove a file; of a symbolic link only the link itself."""
        key = entry if entry.is_symlink() else self._key(entry)
        if self.aside.pop(key, None) is None:  # otherwise another file has this name by now
            self.files[key] = None
            self.changed.add(key)

    def commit(self, backup_file: Path | None) -> Backup:
        """Write all changes and return the way back. A backup file is on disk before the first file is replaced."""
        contents = {path: None if (content := self.files[path]) is None else stored(content) for path in sorted(self.changed)}
        backup = Backup.of(self.root, contents)
        if backup_file is not None:
            backup.save(backup_file)
        try:
            write_all(contents, token=backup.token)
        except BaseException:
            if backup_file is not None:
                backup_file.unlink(missing_ok=True)
            raise
        return backup


def _reject(rel: str | None, edit: FileEdit, reason: Reason, message: str) -> FileResult:
    return FileResult(rel, edit.kind, Status.REJECTED, reason=reason, message=message)


def _create(ws: _Workspace, rel: str, full: Path, edit: FileEdit, message: str = "") -> FileResult:
    obstacle = ws.obstacle(full)
    if obstacle:
        return _reject(rel, edit, Reason.FILE_EXISTS, obstacle)
    result = _made(edit, ws.options, ws.evidence, rel)
    if result.ok:
        ws.store(full, result.text or "", TextFile("", with_execution(None, edit.executable)))
        result.message = message
    return result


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
    if _same_text(ws.load(full).text, _made(edit, ws.options, ws.evidence, rel)):
        return FileResult(rel, "add", Status.ALREADY_APPLIED,
                          message="the file already exists with this content")
    return _reject(rel, edit, Reason.FILE_EXISTS, "the file already exists with different content")


def _delete_file(ws: _Workspace, rel: str, full: Path, edit: FileEdit) -> FileResult:
    if full.is_dir():
        return _reject(rel, edit, Reason.FILE_MISSING, "this is a directory, not a file")
    if not ws.exists(full) and not full.is_symlink():
        return FileResult(rel, "delete", Status.ALREADY_APPLIED, message="the file does not exist")
    if edit.hunks or (ws.options.mode == "exact" and edit.well_formed):
        content = ws.load(full, foreign=edit.well_formed)
        options = replace(ws.options, mode="exact") if content.foreign else ws.options
        if not _deletes_exactly(edit, content.text, options):
            if content.foreign:
                raise NotTextError("the file is not UTF-8 text, and the patch does not fit it exactly")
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
            moved = update_text(ws.load(target).text, edit, ws.options, ws.evidence, edit.new_path)
            if not edit.hunks or moved.status is Status.ALREADY_APPLIED:
                return FileResult(rel, "update", Status.ALREADY_APPLIED, moved.hunks,
                                  new_path=edit.new_path, message="the file is already moved")
        if target is None and _creates_file(edit):
            return _create(ws, rel, full, edit, "created the file because every hunk only adds lines")
        others = [name for name in edit.readings if name != rel]
        return _reject(rel, edit, Reason.FILE_MISSING,
                       "the file does not exist" + (f", and neither does {' or '.join(others)}" if others else ""))
    current = ws.load(full, edit.well_formed or not edit.hunks, not edit.hunks)
    # In a file that is not UTF-8 only the same bytes prove anything, so nothing can be repaired.
    options = replace(ws.options, mode="exact") if current.foreign else ws.options
    result = update_text(current.text, edit, options, ws.evidence, rel)
    if current.foreign and not result.ok:
        raise NotTextError("the file is not UTF-8 text, and the patch does not fit it exactly")
    result.path = rel
    if result.status is Status.REJECTED:
        return result
    mode = with_execution(current.mode, edit.executable)
    if mode != current.mode:
        current = replace(current, mode=mode)
        result.status = Status.APPLIED
        result.message = "made executable" if edit.executable else "made not executable"
    elif not edit.hunks and edit.new_path is None:
        result.status = Status.ALREADY_APPLIED
    if target is not None and target != full:
        ws.set_aside(target)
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
    backup: str | Path | None = None,
) -> PatchResult:
    """Apply a patch to files under ``root``.

    Nothing is written unless every file edit succeeds (set ``partial=True`` to
    write the files for which every edit succeeded). Writes are atomic per file,
    are undone when one of them fails, and keep line endings, a UTF-8 byte order
    mark and file permissions.

    ``result.undo()`` takes the whole patch back. ``backup`` names a file that keeps
    the way back for later, or for the case that the program is interrupted while it
    writes: ``Backup.load(file).restore()`` or ``brillq-patch undo file``.
    """
    options = options or DEFAULT
    parsed = parse_patch(patch, options.mode == "exact") if isinstance(patch, str) else patch
    folder = Path(root)
    if not folder.is_dir():
        code = errno.ENOTDIR if folder.exists() else errno.ENOENT
        raise OSError(code, "no such project directory", str(root))
    ws, files = _carry_out(folder.resolve(), parsed, options, default_path, partial, Evidence())
    if ws.evidence.open & ws.evidence.altered:  # a later change has shown what happened to the characters of this patch
        ws, files = _carry_out(folder.resolve(), parsed, options, default_path, partial, Evidence(ws.evidence.altered))
    report = PatchResult(parsed.format, files, warnings=list(parsed.warnings), dry_run=dry_run)
    if not dry_run and (report.ok or partial) and ws.changed:
        backup_file = None if backup is None else Path(backup).resolve()
        if backup_file in ws.changed:
            raise ValueError(f"the patch changes {backup}, so it cannot keep the backup")
        report.backup = ws.commit(backup_file)
        report.written = True
    return report


def _carry_out(root: Path, patch: Patch, options: Options, default_path: str | None, partial: bool,
               evidence: Evidence) -> tuple[_Workspace, list[FileResult]]:
    """Apply every edit in memory."""
    ws = _Workspace(root, options, evidence)
    results: list[FileResult] = []
    touched: list[set[Path]] = []
    for number, edit in enumerate(patch.files):
        ws.touched = set()
        if edit.well_formed and edit.new_path:
            ws.leaving = {(root / later.path).resolve() for later in patch.files[number + 1 :]
                          if later.path and (later.new_path or later.kind == "delete")}
        results.append(_apply_file(ws, edit, default_path))
        touched.append(ws.touched)
    if partial and not all(item.ok for item in results):
        _leave_out_rejected(ws, results, touched)
    return ws, results

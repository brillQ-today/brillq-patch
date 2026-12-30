"""File system helpers: path safety, text decoding and atomic writes."""

from __future__ import annotations

import contextlib
import os
import stat
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path, PurePosixPath


class UnsafePathError(ValueError):
    """The path would leave the root directory or touch a protected place."""


class NotTextError(ValueError):
    """The file is binary or not encoded in UTF-8."""


def _is_git_dir(part: str) -> bool:
    """Whether a path component is ``.git`` under the rules of any common file system."""
    name = part.split(":", 1)[0].rstrip(". ").lower()
    return name in (".git", "git~1")


def resolve_inside(root: Path, rel: str, allow_git_dir: bool = False) -> Path:
    """Map a path from a patch to a real path that is guaranteed to stay inside ``root``."""
    if not rel or "\x00" in rel:
        raise UnsafePathError("empty or invalid path")
    root = root.resolve()
    text = rel.replace("\\", "/")
    if text.startswith("/") or (len(text) > 1 and text[1] == ":"):
        candidate = Path(rel)
        try:
            text = candidate.resolve().relative_to(root).as_posix()
        except (ValueError, OSError):
            raise UnsafePathError(f"absolute path outside the project: {rel}") from None
    parts = PurePosixPath(text).parts
    if any(part == ".." for part in parts):
        raise UnsafePathError(f"path climbs out of the project: {rel}")
    in_git_dir = f"path points into the .git directory: {rel}"
    if not allow_git_dir and any(map(_is_git_dir, parts)):
        raise UnsafePathError(in_git_dir)
    full = root.joinpath(*parts)
    resolved = full.resolve()
    if resolved != root and root not in resolved.parents:
        raise UnsafePathError(f"path leaves the project through a symbolic link: {rel}")
    if not allow_git_dir and any(map(_is_git_dir, resolved.relative_to(root).parts)):
        raise UnsafePathError(in_git_dir)
    return full


@dataclass
class TextFile:
    """Decoded content of a file; ``text`` keeps the line endings as they are."""

    text: str
    bom: bool = False
    mode: int | None = None


def read_text(path: Path) -> TextFile:
    data = path.read_bytes()
    bom = data.startswith(b"\xef\xbb\xbf")
    if b"\x00" in data:
        raise NotTextError("the file is binary")
    try:
        text = data[3 if bom else 0 :].decode("utf-8")
    except UnicodeDecodeError:
        raise NotTextError("the file is not UTF-8 text") from None
    return TextFile(text, bom, stat.S_IMODE(path.stat().st_mode))


def encode_text(content: TextFile) -> bytes:
    return (b"\xef\xbb\xbf" if content.bom else b"") + content.text.encode("utf-8")


def _stage(path: Path, data: bytes, mode: int | None) -> Path:
    """Write ``data`` to a temporary file next to ``path`` and return its path."""
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".brillq-", suffix=".tmp")
    tmp = Path(name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, mode if mode is not None else _default_mode())
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return tmp


def _default_mode() -> int:
    current = os.umask(0)
    os.umask(current)
    return 0o666 & ~current


def _make_parents(path: Path) -> list[Path]:
    """Create the missing directories above ``path`` and return them, outermost first."""
    missing: list[Path] = []
    parent = path.parent
    while not parent.exists():
        missing.append(parent)
        parent = parent.parent
    made: list[Path] = []
    for folder in reversed(missing):
        folder.mkdir()
        made.append(folder)
    return made


def _put_aside(path: Path) -> Path:
    """Rename a file that is to be deleted, so that the deletion can be undone."""
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".brillq-", suffix=".tmp")
    os.close(fd)
    try:
        os.replace(path, name)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise
    return Path(name)


def write_all(contents: dict[Path, TextFile | None]) -> None:
    """Write every file, and delete those mapped to None, or leave all of them as they were.

    Every new content is on disk before the first file is replaced, each file is
    replaced by an atomic rename, and an error on the way puts the originals back.
    """
    staged: list[tuple[Path, Path]] = []
    folders: list[Path] = []
    undo: list[Callable[[], object]] = []
    aside: list[Path] = []
    try:
        for path, content in contents.items():
            if content is not None:
                folders.extend(_make_parents(path))
                staged.append((_stage(path, encode_text(content), content.mode), path))
        for path, content in contents.items():
            if content is None and (path.exists() or path.is_symlink()):
                aside.append(_put_aside(path))
                undo.append(partial(os.replace, aside[-1], path))
        for tmp, path in staged:
            if path.exists():
                original, mode = path.read_bytes(), stat.S_IMODE(path.stat().st_mode)
                os.replace(tmp, path)
                undo.append(partial(_put_back, path, original, mode))
            else:
                os.replace(tmp, path)
                undo.append(path.unlink)
    except BaseException:
        for step in reversed(undo):
            with contextlib.suppress(OSError):
                step()
        for tmp, _ in staged:
            tmp.unlink(missing_ok=True)
        for folder in reversed(folders):
            with contextlib.suppress(OSError):
                folder.rmdir()
        raise
    for path in aside:
        with contextlib.suppress(OSError):
            if not path.is_symlink():
                os.chmod(path, stat.S_IWUSR | stat.S_IRUSR)  # Windows keeps read-only files
            path.unlink()


def _put_back(path: Path, data: bytes, mode: int) -> None:
    os.replace(_stage(path, data, mode), path)

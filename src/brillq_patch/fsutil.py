"""File system helpers: path safety, text decoding and atomic writes."""

from __future__ import annotations

import contextlib
import os
import stat
import tempfile
from collections.abc import Callable, Collection, Iterator, Mapping
from dataclasses import dataclass
from functools import partial
from pathlib import Path, PurePosixPath

LONGEST = 4096  # characters of a path; Linux knows no longer ones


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
    if len(rel) > LONGEST:
        raise UnsafePathError(f"path of {len(rel):,} characters, which no file can have: {rel[:60]}...")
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
    """Decoded content of a file with its line ends and its byte order mark as they are.

    ``foreign`` says that the file is not UTF-8. Its other bytes are kept as lone surrogates, which
    only a diff with the same bytes can match. ``binary`` says that it is no text at all.
    """

    text: str
    mode: int | None = None
    foreign: bool = False
    binary: bool = False


@dataclass(frozen=True)
class Stored:
    """What stands at a path: the bytes and the rights of a file, or where a symbolic link leads."""

    data: bytes = b""
    mode: int | None = None
    link: str | None = None


def read_text(path: Path) -> TextFile:
    data = path.read_bytes()
    mode = stat.S_IMODE(path.stat().st_mode)
    try:
        return TextFile(data.decode("utf-8"), mode, binary=b"\x00" in data)
    except UnicodeDecodeError:
        return TextFile(data.decode("utf-8", "surrogateescape"), mode, foreign=True, binary=b"\x00" in data)


def stored(content: TextFile) -> Stored:
    return Stored(content.text.encode("utf-8", "surrogateescape"), content.mode)


def look(path: Path) -> Stored | None:
    """What stands at ``path`` right now, None when there is nothing."""
    if path.is_symlink():
        return Stored(link=os.readlink(path))
    if not path.is_file():
        return None
    return Stored(path.read_bytes(), stat.S_IMODE(path.stat().st_mode))


def _near(path: Path) -> Path:
    """The folder of ``path``, or the nearest one above it that exists."""
    return next(folder for folder in path.parents if folder.is_dir())


def _temporary(folder: Path, token: str) -> tuple[int, Path]:
    fd, name = tempfile.mkstemp(dir=folder, prefix=f".brillq-{token}-", suffix=".tmp")
    return fd, Path(name)


def leftovers(path: Path, token: str) -> Iterator[Path]:
    """The temporary files of an interrupted ``write_all`` with this token that can stand near ``path``."""
    for folder in path.parents:
        if folder.is_dir():
            yield from folder.glob(f".brillq-{token}-*.tmp")


def _stage(path: Path, content: Stored, token: str = "") -> Path:
    """Write a content to a temporary file next to ``path`` and return its path."""
    fd, tmp = _temporary(_near(path), token)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content.data)
            handle.flush()
            os.fsync(handle.fileno())
        if content.link is None:
            os.chmod(tmp, content.mode if content.mode is not None else _default_mode())
        else:
            tmp.unlink()
            tmp.symlink_to(content.link)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return tmp


def with_execution(mode: int | None, executable: bool | None) -> int | None:
    """The rights of a file after a patch has made it executable, or has taken that back: for everybody who can read it."""
    if executable is None:
        return mode
    mode = _default_mode() if mode is None else mode
    return mode | (mode & 0o444) >> 2 if executable else mode & ~0o111


def _default_mode() -> int:
    current = os.umask(0)
    os.umask(current)
    return 0o666 & ~current


def _put_aside(path: Path, leaving: Collection[Path], token: str) -> Path:
    """Rename a file that is to be deleted, so that the deletion can be undone."""
    fd, tmp = _temporary(next(folder for folder in path.parents if folder not in leaving), token)
    os.close(fd)
    try:
        os.replace(path, tmp)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return tmp


def write_all(contents: Mapping[Path, Stored | None], leaving: Collection[Path] = (), token: str = "") -> None:
    """Write every file, and delete those mapped to None, or leave all of them as they were.

    Every new content is on disk before the first file is replaced, each file is replaced by an
    atomic rename, and an error on the way puts the originals back. ``leaving`` are folders that
    go as well if nothing is left in them, and ``token`` marks the temporary files.
    """
    staged: list[tuple[Path, Path]] = []
    aside: list[Path] = []
    undo: list[Callable[[], object]] = []
    try:
        for path, content in contents.items():
            if content is not None:
                staged.append((_stage(path, content, token), path))
        for path, content in contents.items():
            if content is None and (path.exists() or path.is_symlink()):
                aside.append(_put_aside(path, leaving, token))
                undo.append(partial(os.replace, aside[-1], path))
        for folder in sorted(leaving, reverse=True):
            with contextlib.suppress(OSError):  # it holds something else
                folder.rmdir()
                undo.append(folder.mkdir)
        for tmp, path in staged:
            for folder in reversed([folder for folder in path.parents if not folder.exists()]):
                folder.mkdir()
                undo.append(folder.rmdir)
            original = look(path)
            os.replace(tmp, path)
            undo.append(path.unlink if original is None else partial(_put_back, path, original))
    except BaseException:
        for step in reversed(undo):
            with contextlib.suppress(OSError):
                step()
        for tmp, _ in staged:
            tmp.unlink(missing_ok=True)
        raise
    for path in aside:
        with contextlib.suppress(OSError):
            if not path.is_symlink():
                os.chmod(path, stat.S_IWUSR | stat.S_IRUSR)  # Windows keeps read-only files
            path.unlink()


def write_private(path: Path, data: bytes) -> None:
    """Write a file that only its owner can read, whole or not at all."""
    os.replace(_stage(path, Stored(data, 0o600)), path)


def _put_back(path: Path, content: Stored) -> None:
    os.replace(_stage(path, content), path)

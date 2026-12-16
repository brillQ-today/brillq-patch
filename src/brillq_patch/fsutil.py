"""File system helpers: path safety, text decoding and atomic writes."""

from __future__ import annotations

import os
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath


class UnsafePathError(ValueError):
    """The path would leave the root directory or touch a protected place."""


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
    if not allow_git_dir and ".git" in parts:
        raise UnsafePathError(f"path points into the .git directory: {rel}")
    full = root.joinpath(*parts)
    resolved = full.resolve()
    if resolved != root and root not in resolved.parents:
        raise UnsafePathError(f"path leaves the project through a symbolic link: {rel}")
    return full


@dataclass
class TextFile:
    text: str
    newline: str
    bom: bool
    mode: int | None


def read_text(path: Path) -> TextFile:
    data = path.read_bytes()
    bom = data.startswith(b"\xef\xbb\xbf")
    if bom:
        data = data[3:]
    text = data.decode("utf-8")
    crlf = text.count("\r\n")
    lf = text.count("\n")
    newline = "\r\n" if crlf and crlf * 2 >= lf else "\n"
    mode = stat.S_IMODE(path.stat().st_mode)
    return TextFile(text, newline, bom, mode)


def encode_text(text: str, newline: str, bom: bool) -> bytes:
    body = text.replace("\r\n", "\n")
    if newline != "\n":
        body = body.replace("\n", newline)
    return (b"\xef\xbb\xbf" if bom else b"") + body.encode("utf-8")


def stage_write(path: Path, data: bytes, mode: int | None) -> str:
    """Write ``data`` to a temporary file next to ``path`` and return its name."""
    target = path.resolve() if path.is_symlink() else path
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, mode if mode is not None else _default_mode())
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return tmp


def _default_mode() -> int:
    current = os.umask(0)
    os.umask(current)
    return 0o666 & ~current


def commit_write(tmp: str, path: Path) -> None:
    target = path.resolve() if path.is_symlink() else path
    os.replace(tmp, target)

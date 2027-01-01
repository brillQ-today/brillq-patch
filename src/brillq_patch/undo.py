"""Taking a patch back: every file as it was before, or none of them."""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from .fsutil import (
    Stored,
    UnsafePathError,
    leftovers,
    look,
    resolve_inside,
    write_all,
    write_private,
)

KIND = "brillq-patch backup"


class UndoError(RuntimeError):
    """The patch cannot be taken back. No file was touched."""


def _mark(content: Stored | None) -> str | None:
    """The fingerprint of a content, None when there is no file."""
    return None if content is None else hashlib.sha256(content.data if content.link is None else content.link.encode()).hexdigest()


@dataclass(frozen=True)
class Saved:
    """One file as it was before the patch (None when it did not exist), and the fingerprint of what the patch makes of it.

    ``rights`` says that the patch gives the file other rights as well.
    """

    path: str
    before: Stored | None
    after: str | None
    rights: bool = False

    @classmethod
    def of(cls, root: Path, path: Path, content: Stored | None) -> Saved:
        before = look(path)
        other = before is not None and content is not None and before.link is None and before.mode != content.mode
        return cls(path.relative_to(root).as_posix(), before, _mark(content), other)


@dataclass(frozen=True)
class Backup:
    """The state of every file that a patch touches, taken before the first one is written.

    ``folders`` are those that the patch makes, and ``token`` marks its temporary files.
    """

    root: Path
    files: tuple[Saved, ...]
    folders: tuple[str, ...] = ()
    token: str = field(default_factory=lambda: secrets.token_hex(6))

    @classmethod
    def of(cls, root: Path, contents: Mapping[Path, Stored | None]) -> Backup:
        """Look at the files that are about to be replaced by ``contents``."""
        folders = {parent for path, content in contents.items() if content is not None
                   for parent in path.parents if not parent.is_dir()}
        return cls(root, tuple(Saved.of(root, path, content) for path, content in contents.items()),
                   tuple(sorted(folder.relative_to(root).as_posix() for folder in folders)))

    def restore(self) -> tuple[str, ...]:
        """Put every file back as it was and return the names of those that were different.

        A file that somebody has changed since the patch is never overwritten: then nothing is put
        back, and ``UndoError`` names it. After a crash in the middle of the writing, files that the
        patch had not reached are simply left alone, and its temporary files are removed.
        """
        back: dict[Path, Stored | None] = {}
        altered = []
        left: set[Path] = set()
        for item in self.files:
            try:
                path = resolve_inside(self.root, item.path, allow_git_dir=True)
            except UnsafePathError as error:
                raise UndoError(str(error)) from None
            left.update(leftovers(path, self.token))
            there = look(path)
            now = _mark(there)
            if now == _mark(item.before) and not (item.rights and there and item.before and there.mode != item.before.mode):
                continue
            if now not in (item.after, _mark(item.before)):
                altered.append(item.path)
            back[path] = item.before
        for path in back:  # a folder can stand here only as long as it holds nothing but files of the patch
            if path.is_dir() and any(inner not in back | dict.fromkeys(left) for inner in path.rglob("*") if not inner.is_dir()):
                altered.append(path.relative_to(self.root).as_posix())
        if altered:
            raise UndoError(f"changed since the patch was applied: {', '.join(altered)}. Nothing was put back")
        write_all(back, [self.root / name for name in self.folders], self.token)
        for path in left:
            path.unlink(missing_ok=True)
        return tuple(path.relative_to(self.root).as_posix() for path in back)

    def save(self, path: str | Path) -> None:
        """Keep the backup in a file that only its owner can read."""
        files = [{"path": item.path, "after": item.after, "rights": item.rights, "before": None if item.before is None else {
            "data": base64.b64encode(item.before.data).decode("ascii"), "mode": item.before.mode, "link": item.before.link}}
            for item in self.files]
        data = {"kind": KIND, "version": 1, "root": str(self.root), "files": files, "folders": list(self.folders),
                "token": self.token}
        write_private(Path(path), json.dumps(data, indent=1).encode("ascii"))

    @classmethod
    def load(cls, path: str | Path, root: str | Path | None = None) -> Backup:
        """Read a backup. ``root`` is the project when it stands somewhere else by now."""
        try:
            data = json.loads(Path(path).read_bytes())
            if data["kind"] != KIND or data["version"] != 1:
                raise ValueError("another kind of file")
            files = tuple(Saved(str(item["path"]), None if item["before"] is None else Stored(
                base64.b64decode(item["before"]["data"], validate=True), item["before"]["mode"], item["before"]["link"]), item["after"], bool(item["rights"]))
                for item in data["files"])
            return cls(Path(root or data["root"]).resolve(), files, tuple(map(str, data["folders"])), str(data["token"]))
        except (ValueError, KeyError, TypeError) as error:
            raise UndoError(f"{path} is no backup of brillq-patch ({error})") from None

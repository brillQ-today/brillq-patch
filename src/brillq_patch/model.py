"""Data model shared by the parser, the matcher and the applier."""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import Any


class Status(str, enum.Enum):
    """Outcome of a hunk or of a whole file edit."""

    APPLIED = "applied"
    ALREADY_APPLIED = "already_applied"
    REJECTED = "rejected"


class Reason(str, enum.Enum):
    """Machine-readable reason for a rejection."""

    NOT_FOUND = "not_found"
    AMBIGUOUS = "ambiguous"
    NO_CONTEXT = "no_context"
    FILE_MISSING = "file_missing"
    FILE_EXISTS = "file_exists"
    CONTENT_MISMATCH = "content_mismatch"
    UNSAFE_PATH = "unsafe_path"
    NO_PATH = "no_path"
    AMBIGUOUS_PATH = "ambiguous_path"
    DECODE_ERROR = "decode_error"
    HUNK_REJECTED = "hunk_rejected"
    NO_CHANGES = "no_changes"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True)
class Op:
    """One line of a hunk.

    ``kind`` is ``" "`` (context), ``"-"`` (remove) or ``"+"`` (add).
    ``assumed`` marks a context line that had no leading space in the patch
    text, so the parser had to guess that it is context and not stray prose.
    """

    kind: str
    text: str
    assumed: bool = False


@dataclass(frozen=True)
class Hunk:
    """A contiguous change: lines to find and the lines that replace them.

    ``growth`` is the number of lines the file grows by according to the counts in the
    header, None when the header has none.
    """

    ops: tuple[Op, ...]
    old_start: int | None = None
    header: str = ""
    anchors: tuple[str, ...] = ()
    at_eof: bool = False
    growth: int | None = None

    @property
    def before(self) -> tuple[str, ...]:
        return tuple(op.text for op in self.ops if op.kind != "+")

    @property
    def after(self) -> tuple[str, ...]:
        return tuple(op.text for op in self.ops if op.kind != "-")

    @property
    def changes(self) -> bool:
        return any(op.kind != " " for op in self.ops)

    @property
    def trailing_assumed(self) -> int:
        count = 0
        for op in reversed(self.ops):
            if op.kind == " " and op.assumed:
                count += 1
            else:
                break
        return count


@dataclass(frozen=True)
class FileEdit:
    """All changes to one file.

    ``kind`` is ``"update"``, ``"add"`` or ``"delete"``. ``new_path`` is set
    when an update also renames the file. ``problem`` is set when the patch asks
    for something that cannot be carried out, so that the edit is rejected
    instead of being left out silently.

    ``path_candidates`` are the names in the two header lines of a diff when they
    differ. ``readings`` is every name that the text can mean when it allows more
    than one, the most likely first. In both cases exactly one of the files has to
    exist. ``mentioned`` are names in the text above a block that has no name of
    its own: when such a file exists, it may be the one that is meant.
    """

    kind: str
    path: str | None
    hunks: tuple[Hunk, ...] = ()
    new_path: str | None = None
    sequential: bool = False
    old_no_newline: bool = False
    new_no_newline: bool = False
    path_candidates: tuple[str, ...] = ()
    readings: tuple[str, ...] = ()
    mentioned: tuple[str, ...] = ()
    problem: tuple[Reason, str] | None = None


@dataclass(frozen=True)
class Patch:
    """A parsed patch: one or more file edits plus parser notes."""

    format: str
    files: tuple[FileEdit, ...]
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class Options:
    """Tuning knobs. The defaults favour rejecting over guessing.

    ``trust_indentation`` takes the place where the lines stand exactly as the patch shows them,
    even when the same lines stand elsewhere with other white space.
    """

    fuzzy: bool = True
    min_similarity: float = 0.9
    min_line_similarity: float = 0.5
    min_removed_similarity: float = 0.92
    fuzzy_margin: float = 0.05
    hint_tolerance: int = 2
    hint_radius: int = 60
    hint_separation: int = 100
    trust_line_numbers: bool = False
    trust_indentation: bool = False
    detect_already_applied: bool = True
    allow_git_dir: bool = False


@dataclass
class Closest:
    """Best near miss for a rejected hunk, used to explain the rejection."""

    line: int
    similarity: float
    differences: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class HunkResult:
    index: int
    status: Status
    header: str = ""
    strategy: str | None = None
    line: int | None = None
    claimed_line: int | None = None  # the line number written in the patch, right or wrong
    reason: Reason | None = None
    message: str = ""
    candidates: tuple[int, ...] = ()
    closest: Closest | None = None

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "index": self.index,
            "status": self.status.value,
            "header": self.header,
        }
        if self.strategy:
            data["strategy"] = self.strategy
        if self.line is not None:
            data["line"] = self.line
        if self.claimed_line is not None:
            data["claimed_line"] = self.claimed_line
        if self.reason:
            data["reason"] = self.reason.value
        if self.message:
            data["message"] = self.message
        if self.candidates:
            data["candidates"] = list(self.candidates)
        if self.closest:
            data["closest"] = {
                "line": self.closest.line,
                "similarity": round(self.closest.similarity, 3),
                "differences": [
                    {"expected": expected, "actual": actual}
                    for expected, actual in self.closest.differences
                ],
            }
        return data


@dataclass
class FileResult:
    path: str | None
    kind: str
    status: Status
    hunks: list[HunkResult] = field(default_factory=list)
    new_path: str | None = None
    text: str | None = None
    reason: Reason | None = None
    message: str = ""
    candidates: tuple[str, ...] = ()  # the files that an ambiguous name can mean

    @property
    def ok(self) -> bool:
        return self.status is not Status.REJECTED

    @property
    def changed(self) -> bool:
        return self.status is Status.APPLIED

    def feedback(self) -> str:
        """Plain-text explanation of this file alone, meant to be sent back to the model."""
        from .feedback import render_file

        return render_file(self)

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "path": self.path,
            "kind": self.kind,
            "status": self.status.value,
            "hunks": [hunk.to_dict() for hunk in self.hunks],
        }
        if self.new_path:
            data["new_path"] = self.new_path
        if self.reason:
            data["reason"] = self.reason.value
        if self.message:
            data["message"] = self.message
        if self.candidates:
            data["candidates"] = list(self.candidates)
        return data


@dataclass
class PatchResult:
    format: str
    files: list[FileResult] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    written: bool = False
    dry_run: bool = False

    @property
    def ok(self) -> bool:
        return bool(self.files) and all(item.ok for item in self.files)

    @property
    def changed(self) -> bool:
        return any(item.changed for item in self.files)

    def feedback(self) -> str:
        """Plain-text explanation meant to be sent back to the model."""
        from .feedback import render_feedback

        return render_feedback(self)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "format": self.format,
            "written": self.written,
            "dry_run": self.dry_run,
            "files": [item.to_dict() for item in self.files],
            "warnings": list(self.warnings),
        }


class PatchParseError(ValueError):
    """The text does not contain a patch in any supported format."""

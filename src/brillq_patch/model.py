"""Data model shared by the parser, the matcher and the applier."""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .undo import Backup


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
    UNCERTAIN = "uncertain"


def counted(number: int, word: str) -> str:
    """``1 line`` or ``2 lines``."""
    return f"{number} {word}{'s' * (number != 1)}"


# Said of a change that asks for nothing that can be seen: its lines differ at most in what a damaged diff loses.
NO_DIFFERENCE = ("the lines it removes and the lines it adds read the same; a change of line ends or of a "
                 "byte order mark needs an undamaged diff")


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
    header, None when the header has none. ``new_start`` is the line number of the result.
    ``section`` says that the anchor is a heading after a closed ``@@ @@``, as git writes it: the
    nearest title or function line above the hunk, and not the line that the change follows.
    """

    ops: tuple[Op, ...]
    old_start: int | None = None
    header: str = ""
    anchors: tuple[str, ...] = ()
    at_eof: bool = False
    growth: int | None = None
    new_start: int | None = None
    section: bool = False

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

    ``well_formed`` says that every header and count of the diff agrees with its lines, as in a
    diff that a program has written. Then the lines are kept as they are, line ends included.
    ``ids`` are the names that git gave to the old and the new content of the file.
    ``executable`` says that the file is to be, or not to be, a program that can be started.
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
    well_formed: bool = False
    ids: tuple[str, str] | None = None
    executable: bool | None = None


@dataclass(frozen=True)
class Patch:
    """A parsed patch: one or more file edits plus parser notes."""

    format: str
    files: tuple[FileEdit, ...]
    warnings: tuple[str, ...] = ()

    @property
    def well_formed(self) -> bool:
        """Whether this is a diff without any damage, whose lines are kept as they are."""
        return all(edit.well_formed for edit in self.files)


@dataclass(frozen=True)
class Options:
    """Tuning knobs. The defaults favour rejecting over guessing.

    ``mode`` is ``"repair"`` or ``"exact"``. In repair mode damage that a patch suffered on its way
    is undone as long as one place is proven. In exact mode nothing is repaired: the patch has to be
    well formed, and the file has to contain its lines byte for byte.

    ``min_confidence`` rejects every change that was placed with less confidence, see
    ``HunkResult.confidence``. With 1.0 only changes that needed no repair are made.

    ``trust_indentation`` takes the place where the lines stand exactly as the patch shows them,
    even when the same lines stand elsewhere with other white space.
    """

    mode: str = "repair"
    min_confidence: float = 0.0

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

    def __post_init__(self) -> None:
        if self.mode not in ("repair", "exact"):
            raise ValueError(f'the mode is "repair" or "exact", not {self.mode!r}')
        if not 0 <= self.min_confidence <= 1:
            raise ValueError(f"min_confidence is a number from 0 to 1, not {self.min_confidence!r}")


@dataclass
class Closest:
    """Best near miss for a rejected hunk, used to explain the rejection."""

    line: int
    similarity: float
    differences: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class HunkResult:
    """What became of one change.

    ``confidence`` says how well the file confirms the place of an applied change: 1.0 when its
    lines stand there exactly as shown, less when something had to be repaired. ``repairs`` names
    what that was.
    """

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
    confidence: float | None = None
    repairs: tuple[str, ...] = ()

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
        if self.confidence is not None:
            data["confidence"] = self.confidence
        if self.repairs:
            data["repairs"] = list(self.repairs)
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

    @property
    def confidence(self) -> float | None:
        """The confidence of the least certain change, None when the file is not changed."""
        if not self.changed:
            return None
        return min((hunk.confidence for hunk in self.hunks if hunk.confidence is not None), default=1.0)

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
        if self.confidence is not None:
            data["confidence"] = self.confidence
        if self.reason:
            data["reason"] = self.reason.value
        if self.message:
            data["message"] = self.message
        if self.candidates:
            data["candidates"] = list(self.candidates)
        return data


@dataclass
class PatchResult:
    """What became of a patch. ``backup`` is the way back once its files are written."""

    format: str
    files: list[FileResult] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    written: bool = False
    dry_run: bool = False
    backup: Backup | None = None

    @property
    def ok(self) -> bool:
        return bool(self.files) and all(item.ok for item in self.files)

    @property
    def changed(self) -> bool:
        return any(item.changed for item in self.files)

    @property
    def confidence(self) -> float | None:
        """The confidence of the least certain change, None when no file is changed."""
        return min((item.confidence for item in self.files if item.confidence is not None), default=None)

    def undo(self) -> tuple[str, ...]:
        """Put every file back as it was before the patch, or none of them, and return their names.

        Raises ``UndoError`` when nothing was written or when a file has been changed since.
        """
        from .undo import UndoError

        if self.backup is None:
            raise UndoError("the patch wrote nothing, so there is nothing to take back")
        return self.backup.restore()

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
            "confidence": self.confidence,
            "files": [item.to_dict() for item in self.files],
            "warnings": list(self.warnings),
        }


class PatchParseError(ValueError):
    """The text does not contain a patch in any supported format."""

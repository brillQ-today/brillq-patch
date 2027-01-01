"""brillQ Patch: apply code edits written by language models, safely."""

from __future__ import annotations

__version__ = "0.1.0"

from .apply import apply_to_dir, apply_to_text
from .feedback import render_feedback
from .hunks import apply_hunks
from .model import (
    Closest,
    FileEdit,
    FileResult,
    Hunk,
    HunkResult,
    Op,
    Options,
    Patch,
    PatchParseError,
    PatchResult,
    Reason,
    Status,
)
from .parse import detect_format, parse_patch
from .undo import Backup, UndoError

__all__ = [
    "Backup",
    "Closest",
    "FileEdit",
    "FileResult",
    "Hunk",
    "HunkResult",
    "Op",
    "Options",
    "Patch",
    "PatchParseError",
    "PatchResult",
    "Reason",
    "Status",
    "UndoError",
    "__version__",
    "apply_hunks",
    "apply_to_dir",
    "apply_to_text",
    "detect_format",
    "parse_patch",
    "render_feedback",
]

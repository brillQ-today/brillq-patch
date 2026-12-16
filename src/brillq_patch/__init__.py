"""brillQ Patch: apply code edits written by language models, safely."""

from __future__ import annotations

__version__ = "0.1.0"

from .apply import apply_hunks, apply_to_dir, apply_to_text
from .feedback import render_feedback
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

__all__ = [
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
    "__version__",
    "apply_hunks",
    "apply_to_dir",
    "apply_to_text",
    "detect_format",
    "parse_patch",
    "render_feedback",
]

"""Plain-language explanation of a patch result, written to be sent back to a model."""

from __future__ import annotations

from .model import NO_DIFFERENCE, FileResult, HunkResult, PatchResult, Reason, Status, counted

FIX = {
    Reason.NOT_FOUND: (
        "Copy the lines to replace exactly from the current file, include two or three "
        "unchanged lines around the change, and send this change again."
    ),
    Reason.AMBIGUOUS: (
        "Add two or three unchanged lines before or after the change so that it matches "
        "only one place, then send it again."
    ),
    Reason.NO_CONTEXT: (
        "Include two or three unchanged lines just before the place where the new lines "
        "go, so the position is unambiguous."
    ),
    Reason.FILE_MISSING: "Check the path, or create the file with an add-file change.",
    Reason.FILE_EXISTS: "The file already exists. Send an update to it instead.",
    Reason.UNSAFE_PATH: "Use a path relative to the project root.",
    Reason.NO_PATH: "Name the file, for example with --- a/path and +++ b/path lines.",
    Reason.AMBIGUOUS_PATH: (
        "Send this change again with the exact name of the file, in backticks on the line above it "
        "or in --- a/path and +++ b/path lines."
    ),
    Reason.DECODE_ERROR: "Only UTF-8 text files can be patched.",
    Reason.CONTENT_MISMATCH: "Read the file again before deleting it.",
    Reason.NO_CHANGES: "Send the change again; it may have been cut off.",
    Reason.UNCERTAIN: (
        "Copy the lines to replace exactly from the current file, white space included, and send this change again."
    ),
}
REPAIRS = {
    "line_number": "line number",
    "line_ends": "line ends",
    "trailing_whitespace": "white space at the end of lines",
    "characters": "typographic characters",
    "indentation": "indentation",
    "words": "words in unchanged lines",
    "prefix": "missing spaces before unchanged lines",
    "extra_lines": "lines that are no part of the change",
}


def _hunk_lines(item: HunkResult, total: int) -> list[str]:
    label = f"change {item.index} of {total}"
    if item.header:
        label += f" ({item.header})"
    lines = [f"  {label} was not applied: {item.message or item.reason.value if item.reason else ''}."]
    if item.reason is Reason.AMBIGUOUS and item.candidates:
        places = ", ".join(str(c) for c in item.candidates[:6])
        lines.append(f"    It fits at lines {places}.")
    if item.closest is not None:
        lines.append(
            f"    Closest match starts at line {item.closest.line} "
            f"(similarity {item.closest.similarity:.2f})."
        )
        for expected, actual in item.closest.differences:
            lines.append(f"    expected: {expected.strip()}")
            lines.append(f"    in file:  {actual.strip()}")
    if item.reason in FIX:
        lines.append(f"    {FIX[item.reason]}")
    return lines


def _remark(item: HunkResult) -> str:
    """What was repaired to place a change and how certain that is, and what else there is to know."""
    repaired = ", ".join(REPAIRS[name] for name in item.repairs)
    sure = f"fits at line {item.line} with confidence {item.confidence:.2f} (repaired: {repaired})" if repaired else ""
    return "; ".join(filter(None, [sure, item.message]))


def _file_lines(item: FileResult, written: bool = True, nameless: str = "(no file name)") -> list[str]:
    name = item.path or nameless
    if item.new_path:
        name += f" -> {item.new_path}"
    notes = [f"  change {h.index} of {len(item.hunks)}: {note}." for h in item.hunks
             if (h.status is Status.APPLIED or h.message == NO_DIFFERENCE) and (note := _remark(h))]
    if item.status is Status.APPLIED:
        applied = sum(1 for h in item.hunks if h.status is Status.APPLIED)
        extra = f", {counted(applied, 'change')}" if item.hunks else ""
        verb = "applied" if written else "fits, not written"
        about = [f"  {item.message[0].upper()}{item.message[1:]}."] if item.message else []
        return [f"{name}: {verb} ({item.kind}{extra}).", *about, *notes]
    if item.status is Status.ALREADY_APPLIED:
        return [f"{name}: already up to date, nothing to do.", *notes]
    lines = [f"{name}: rejected."]
    failed = [h for h in item.hunks if h.status is Status.REJECTED]
    if failed:
        for hunk in failed:
            lines.extend(_hunk_lines(hunk, len(item.hunks)))
    else:
        lines.append(f"  {item.message}.")
        if item.reason in FIX:
            lines.append(f"  {FIX[item.reason]}")
    return lines


def render_file(item: FileResult) -> str:
    return "\n".join(_file_lines(item, nameless="The text"))


def render_feedback(result: PatchResult) -> str:
    lines: list[str] = []
    written = result.written and not result.dry_run
    rejected = [f for f in result.files if f.status is Status.REJECTED]
    if not rejected and result.dry_run and result.changed:
        lines.append("Every change fits. Nothing was written, because this was only a check.")
    elif not rejected:
        lines.append("All changes applied." if result.changed else "Nothing to change.")
    elif result.dry_run:
        lines.append(f"{len(rejected)} of {counted(len(result.files), 'file')} would be rejected.")
    elif result.written:
        lines.append(
            f"{len(rejected)} of {counted(len(result.files), 'file')} rejected; the others were written."
        )
    else:
        lines.append(
            f"{len(rejected)} of {counted(len(result.files), 'file')} rejected. No file was changed, "
            "because the patch is applied all or nothing."
        )
    for item in result.files:
        lines.extend(_file_lines(item, written))
    for warning in result.warnings:
        lines.append(f"Note: {warning}.")
    return "\n".join(lines)

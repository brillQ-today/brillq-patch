"""The picture and the report of a patch: where the model said each change goes, and where it really belongs."""

from __future__ import annotations

from collections.abc import Mapping

from ._stage import Stage, cell, fit, grid, listing, page, section, text_width
from .feedback import REPAIRS
from .match import shared
from .model import FileResult, HunkResult, PatchResult, Status


def _story(hunk: HunkResult) -> str:
    if hunk.status is Status.REJECTED:
        if len(hunk.candidates) > 1:
            return f"could be {len(hunk.candidates)} places"
        return (hunk.reason.value if hunk.reason else "does not fit").replace("_", " ").replace("-", " ")
    if hunk.status is not Status.APPLIED:
        return "was already there"
    if hunk.claimed_line and hunk.line and hunk.claimed_line != hunk.line:
        return f"model said {hunk.claimed_line}, it is {hunk.line}"
    return f"line {hunk.line}" if hunk.line else "fits"


def _sure(hunk: HunkResult) -> str:
    """How certain the place is, for a change that had to be repaired."""
    return "" if hunk.confidence in (None, 1.0) else f"confidence {hunk.confidence:.2f}"


def draw(result: PatchResult, texts: Mapping[str, str]) -> Stage:
    """Draw each file as a page of its real lines, with a thread from every change to the lines it touches.
    ``texts`` holds the current text of the files by path."""
    pairs = [(file, hunk) for file in result.files for hunk in file.hunks]
    refused = sum(h.status is Status.REJECTED for _, h in pairs) or sum(not f.ok for f in result.files)
    count = len(pairs) or len(result.files)
    changes = f"{count} change{'' if count == 1 else 's'}"
    if result.ok:
        marked = "all in the right place"
        verdict = f"{changes[0].upper()}{changes[1:]}, {marked}." if count != 1 else "One change, in the right place."
        marked = marked if count != 1 else "in the right place"
    else:
        marked = "nothing is written"
        kept = result.written and any(f.changed for f in result.files)
        verdict = (f"{refused} of {changes} refused, the rest is written." if kept
                   else f"{'The change is' if count == 1 else f'{refused} of {changes}'} in doubt, so {marked}.")
        marked = f"{refused} of {changes} refused" if kept else marked
    files = sorted(result.files, key=lambda f: f.ok)[:3]
    files = [f for f in result.files if f in files]
    cards = [(f, h) for f, h in pairs if f in files]
    cards = sorted(sorted(cards, key=lambda p: p[1].status is not Status.REJECTED)[:7], key=lambda p: pairs.index(p))
    tall = max(300.0, 82.0 * len(cards), 0)
    stage = Stage(1200, int(222 + tall), f"brillQ Patch: {verdict}", "The changes on the left, the files with their real lines on the right.")
    top = stage.heading("Patch", verdict, marked, "", "good" if result.ok else "bad") + 26
    gap = 26.0
    wide = min(470.0, (650 - gap * (len(files) - 1)) / max(1, len(files)))
    start = 1140 - wide * len(files) - gap * (len(files) - 1)
    spots: dict[tuple[int, int], float] = {}
    for number, file in enumerate(files):
        x = start + number * (wide + gap)
        _sheet(stage, file, texts, x, top, wide, tall, 0.3 + 0.2 * number, spots, number)
    room = tall / max(1, len(cards))
    for number, (file, hunk) in enumerate(cards):
        y = top + room * (number + 0.5)
        at = 0.8 + 0.35 * number
        bad = hunk.status is Status.REJECTED
        stage.box(60, y - 31, 350, 62, "red" if bad else "ink", "redwash" if bad else "card", at=at)
        story, sure = _story(hunk), _sure(hunk)
        space = 320 - (text_width(sure, 13) + 12 if sure else 0)
        stage.text(76, y - 6, f"change {hunk.index} in {file.path or 'the file'}", 16, at=at + 0.1, limit=320)
        stage.text(76, y + 20, story, 23 if text_width(story, 23, "hand") <= space else 19, "hand", "red" if bad else "goldtext", at=at + 0.3, limit=space)
        if sure:
            stage.text(396, y + 19, sure, 13, colour="soft", anchor="end", at=at + 0.5)
        sheet = files.index(file)
        lines = list(hunk.candidates[:4]) if bad else _landing(file, hunk, texts)
        for line in lines:
            if (sheet, line) in spots:
                stage.thread((414, y), (start + sheet * (wide + gap) - 8, spots[sheet, line]), "red" if bad else "gold", at=at + 0.4, broken=0.8 if bad else 0)
        if bad and not lines:
            stage.thread((414, y), (start + sheet * (wide + gap) - 8, y), "red", at=at + 0.4, broken=0.6)
    if not cards:
        room = (start - 80) if files else 1080
        stage.note(60, top + 60, [fit(f"{f.kind} {f.path or ''}", room, 27, "hand") for f in files] or ["no change in it"], 27, at=0.8)
    return stage


def _changed(file: FileResult, texts: Mapping[str, str]) -> list[tuple[int, range]]:
    """The changed places of a file: the line in the old text and the lines in the resulting one."""
    before = texts.get(file.path or "", "")
    if file.text is None or not before or before == file.text:
        return []
    old, new = before.splitlines(), file.text.splitlines()
    places, i, j = [], 0, 0
    for a, b, size in (*shared(old, new), (len(old), len(new), 0)):
        if i < a or j < b:
            places.append((i + 1, range(j + 1, max(b, j + 1) + 1)))
        i, j = a + size, b + size
    return places


def _landing(file: FileResult, hunk: HunkResult, texts: Mapping[str, str]) -> list[int]:
    """The first line that a change touched, in the resulting text."""
    if hunk.line is None:
        return []
    return next(([new[0]] for old, new in _changed(file, texts) if old >= hunk.line), [hunk.line])


def _sheet(stage: Stage, file: FileResult, texts: Mapping[str, str], x: float, top: float, wide: float, tall: float, at: float,
           spots: dict[tuple[int, int], float], number: int) -> None:
    """One file as a page: every line as a stroke of its length, touched lines highlighted."""
    stage.box(x, top, wide, tall, "ink", "card", at=at)
    stage.text(x + 14, top + 25, file.path or "the file", 15, "mono", at=at + 0.2, limit=wide - 28)
    lines = (file.text if file.text is not None else texts.get(file.path or "", "")).expandtabs(4).splitlines()
    touched = [n for _, new in _changed(file, texts) for n in new if n <= len(lines)]
    touched = touched or [h.line for h in file.hunks if h.line and h.status is not Status.REJECTED]
    doubtful = [c for h in file.hunks if h.status is Status.REJECTED for c in h.candidates]
    wanted = sorted({*touched, *doubtful})
    fits = int((tall - 52) / 11)
    window = range(1, len(lines) + 1)
    if len(lines) > fits:  # a long file: the neighbourhood of every touched line
        around = max(1, fits // max(1, len(wanted)) // 2 - 1)
        near = sorted({n for w in wanted for n in range(w - around, w + around + 1) if 1 <= n <= len(lines)})
        chosen = near[:fits] or list(range(1, fits + 1))
    else:
        chosen = list(window)
    if not chosen:
        return
    pitch = min(21.0, (tall - 46) / len(chosen))
    legible = pitch >= 13 and wide > 330
    unit = (wide - 70) / max(48, min(100, max(len(line) for line in lines)))
    for place, line_number in enumerate(chosen):
        if place and line_number != chosen[place - 1] + 1:
            stage.line((x + 8, top + 46 + pitch * (place - 0.5)), (x + wide - 8, top + 46 + pitch * (place - 0.5)), "faint", 1.4, at + 0.2, dashed="2 6")
        y = top + 46 + pitch * place
        text = lines[line_number - 1]
        indent = len(text) - len(text.lstrip())
        if line_number in wanted:
            spots[number, line_number] = y
            stage.highlight(x + 8, y - pitch * 0.45, wide - 16, min(17.0, pitch * 0.95), "redwash" if line_number in doubtful else "greenwash", at + 0.9)
        if not text.strip():
            continue
        if legible:
            stage.text(x + 40, y + 4, " " * indent + text.strip()[: int((wide - 56) / 7.2) - indent], 12, "mono", at=at + 0.2 + place * 0.015)
            stage.text(x + 30, y + 4, str(line_number), 10.5, "mono", "soft", "end", at + 0.2)
        else:
            left = x + 34 + indent * unit
            right = min(x + wide - 14, left + len(text.strip()) * unit)
            stage.line((left, y), (right, y), "ink" if line_number in wanted else "faint", min(5.0, pitch * 0.45), at + 0.2 + place * 0.01, 0.2)


def report(result: PatchResult, texts: Mapping[str, str]) -> str:
    """The HTML report: the picture, every change with its reason, and the answer to send back to the model."""
    hunks = [h for f in result.files for h in f.hunks]
    state = "written" if result.written else "checked, nothing written" if result.dry_run or not result.changed else "nothing written"
    facts = [("Files", len(result.files)), ("Changes", len(hunks)), ("Fit", sum(h.status is not Status.REJECTED for h in hunks)),
             ("Refused", sum(h.status is Status.REJECTED for h in hunks)), ("Files on disk", state)]
    tones = {Status.APPLIED: "good", Status.REJECTED: "bad"}
    rows = []
    for file in result.files:
        for hunk in file.hunks:
            where = ", ".join(map(str, hunk.candidates)) if hunk.candidates else hunk.line or ""
            claimed = hunk.claimed_line
            rows.append([cell(file.path or "", "code"), cell(hunk.header.strip() or f"change {hunk.index}", "code"), cell(hunk.status.value, tones.get(hunk.status, "soft")),
                         cell("" if claimed is None else claimed), cell(where), cell((hunk.strategy or "").replace("_", " ")),
                         cell("" if hunk.confidence is None else f"{hunk.confidence:.2f}"),
                         cell(", ".join(REPAIRS[name] for name in hunk.repairs)), cell(hunk.message)])
        if not file.hunks:
            rows.append([cell(file.path or "", "code"), cell(file.kind), cell(file.status.value, tones.get(file.status, "soft")), *[""] * 5, cell(file.message)])
    head = ["File", "Change", "Result", "Line the model gave", "Line found", "Found by", "Confidence", "Repaired", "Remark"]
    return page(draw(result, texts), facts, [section("Every change", grid(head, rows)),
                                             section("What to send back to the model", listing(result.feedback()))], "brillq-patch")

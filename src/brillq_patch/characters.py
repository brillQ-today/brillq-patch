"""Which characters of a patch are meant, and which ones were altered on its way.

Chat windows and editors curl quotes, lengthen dashes and put non-breaking spaces into everything
pasted through them. A text may just as well want these characters. The lines that a patch repeats
from the file tell the two apart: they stand in the file, so an altered character shows. Without
such a proof an added line stays as it was sent, and the result says so.
"""

from __future__ import annotations

import ast
import heapq
import itertools
import json
import warnings
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from .match import WORD, FileIndex, shared
from .model import Hunk, Op, counted
from .normalize import character_class, restore_plain

NAMES = {"quote": "typographic quotes", "dash": "typographic dashes", "space": "non-breaking spaces",
         "ellipsis": "ellipsis characters", "invisible": "invisible characters"}
JOINERS = "\u200c\u200d"  # belong to scripts such as Persian and Hindi, and to composed emoji
MARGIN = "margin"  # one more space at the start of every line, as in "+ text" instead of "+text"


@dataclass
class Evidence:
    """What the lines that a patch repeats say about its characters.

    ``altered`` are the kinds seen in the patch where the file has the plain character. ``open``
    are the kinds in added lines about which nothing is known, ``sent`` all kinds that added lines
    keep as they were sent. ``certain`` are the kinds that have to be plain, whatever the lines say.
    """

    altered: set[str] = field(default_factory=set)
    open: set[str] = field(default_factory=set)
    sent: set[str] = field(default_factory=set)
    certain: frozenset[str] = frozenset()


@dataclass
class Settled:
    """The added lines of a hunk as they are to be written, and what was done to them."""

    lines: list[str | None]
    notes: list[str] = field(default_factory=list)
    repairs: set[str] = field(default_factory=set)


def aligned(shown: str, line: str) -> list[tuple[str, str]] | None:
    """What the patch shows and what the file has, piece by piece, or None when more than the form of characters differs."""
    pairs: list[tuple[str, str]] = []
    i = j = 0
    while i < len(shown) or j < len(line):
        a, b = shown[i : i + 1], line[j : j + 1]
        plain_a, plain_b = restore_plain(a) if a else None, restore_plain(b) if b else None
        if a == b:
            pairs.append((a, b))
        elif plain_a == "":
            b = ""
            pairs.append((a, b))
        elif plain_b == "":
            a = ""
            pairs.append((a, b))
        elif a and b and (plain_a or a) == (plain_b or b):
            pairs.append((a, b))
        elif plain_a == "..." and line.startswith("...", j):
            b = "..."
            pairs.append((a, b))
        elif plain_b == "..." and shown.startswith("...", i):
            a = "..."
            pairs.append((a, b))
        else:
            return None
        i += len(a)
        j += len(b)
    return pairs


def _plain(piece: str) -> str | None:
    """The plain form of a piece that is one typographic character, or None."""
    return restore_plain(piece) if len(piece) == 1 else None


def _kinds(text: str) -> set[str]:
    """The kinds of plain characters in a text that a chat window could have altered."""
    return {kind for plain, kind in (("'", "quote"), ('"', "quote"), ("-", "dash"), (" ", "space"), ("...", "ellipsis"))
            if plain in text}


def _read(shown: str, line: str) -> tuple[set[str], set[str], set[str]]:
    """What one repeated line proves: altered kinds, kinds that arrived as they are, and characters the file has too."""
    if shown == line:
        return set(), _kinds(line), {char for char in shown if restore_plain(char) is not None}
    pairs = aligned(shown, line) or aligned(shown.strip(), line.strip())
    if pairs is None:  # a line with a typing error, for example
        altered = {character_class(char) for char in set(shown) - set(line)
                   if (plain := restore_plain(char)) is not None and (plain == "" or plain in line)}
        return altered, _kinds(shown) & _kinds(line) - altered, set()
    altered = {character_class(a) for a, b in pairs if a != b and _plain(a) is not None and _plain(b) is None}
    kept = {a for a, b in pairs if a == b and _plain(a) is not None}
    return altered, _kinds("".join(a if a == b else "\n" for a, b in pairs)), kept


def _carried_over(text: str, replaced: list[tuple[str, str, set[str]]], keep: int = 25) -> str:
    """An added line with the characters of the line that it replaces.

    ``replaced`` holds the lines that the patch repeats in other characters than the file has,
    both forms and their words. The parts that the added line takes over from the one most
    like it get the characters of the file. Of many lines only those with most words in common are compared.
    """
    if len(replaced) > keep:
        words = set(WORD.findall(text))
        replaced = heapq.nlargest(keep, replaced, key=lambda item: len(words & item[2]))
    near = [(shared(shown, text), shown, line) for shown, line, _ in replaced]
    if not near:
        return text
    likeness = [2 * sum(size for _, _, size in common) / (len(shown) + len(text)) for common, shown, _ in near]
    common, shown, line = near[likeness.index(max(likeness))]
    pairs = aligned(shown, line)
    if pairs is None or max(likeness) < 0.5:
        return text
    origin: dict[int, tuple[str, str]] = {}
    at = 0
    for a, b in pairs:
        if a:
            origin[at] = (a, b)
        at += len(a)
    out = list(text)
    for i, j, size in common:
        for k in range(size):
            a, b = origin.get(i + k, ("", ""))
            if a != b and k + len(a) <= size:
                out[j + k : j + k + len(a)] = [b] + [""] * (len(a) - 1)
    return "".join(out)


def _joins(text: str) -> bool:
    """Whether every joiner in a text stands between letters of a script or parts of an emoji that need it."""
    return all(0 < at < len(text) - 1 and not text[at - 1].isascii() and not text[at + 1].isascii()
               for at, char in enumerate(text) if char in JOINERS)


def _has_margin(lines: Iterable[str]) -> bool:
    """Whether every line that is not blank begins with a space."""
    told = [line for line in lines if line.strip()]
    return bool(told) and all(line.startswith(" ") for line in told)


def _without(line: str, kinds: Iterable[str]) -> str:
    """A line with the characters of these kinds in their plain form, and without the margin if it is one of them."""
    if MARGIN in kinds:
        line = line.removeprefix(" ")
    kept = JOINERS if _joins(line) else ""
    return "".join(plain if (plain := restore_plain(char)) is not None and char not in kept and character_class(char) in kinds
                   else char for char in line)


def _spaces_at_the_ends(shown: list[tuple[Op, str]]) -> str:
    """The white space that every repeated line has at its end and the file has not, or an empty string."""
    extra = {text[len(line) :] for op, line in shown if line.strip() and (text := op.text.removesuffix("\r")).startswith(line)}
    every = all(op.text.removesuffix("\r") != line for op, line in shown if line.strip())
    return extra.pop() if every and len(extra) == 1 and all(not text.strip() for text in extra) else ""


def settle(hunk: Hunk, window: list[str], added: list[str | None], index: FileIndex, known: Evidence) -> Settled:
    """Decide for every typographic character, and for spaces at the ends of the added lines, whether they stay."""
    shown = [(op, window[pos].removesuffix("\r") if pos < len(window) else "")
             for pos, op in enumerate(op for op in hunk.ops if op.kind != "+")]
    notes = []
    repairs = set()
    if (extra := _spaces_at_the_ends(shown)) and any(text and text.endswith(extra) for text in added):
        added = [text and text.removesuffix(extra) for text in added]
        notes.append("left out the spaces at the ends of the added lines (the patch arrived with them on every line)")
    told = [(op.text.removesuffix("\r"), line) for op, line in shown if line.strip()]
    if told and all(text == " " + line for text, line in told):
        known.altered.add(MARGIN)
    elif not told and _has_margin(filter(None, added)):  # nothing here shows whether these spaces are meant
        known.sent.add(MARGIN)
        known.open.add(MARGIN)
        if MARGIN in known.certain | known.altered:
            added = [text and text.removeprefix(" ") for text in added]
            notes.append(NO_MARGIN)
            repairs.add("indentation")
    if all(op.text.isascii() for op in hunk.ops) and all(line.isascii() for line in window):
        return Settled(added, notes, repairs)
    altered: set[str] = set()
    intact: set[str] = set()
    genuine: set[str] = set()
    for op, line in shown:
        seen = _read(op.text.removesuffix("\r"), line)
        altered |= seen[0]
        intact |= seen[1]
        genuine |= seen[2]
    known.altered |= altered
    replaced = [(op.text.removesuffix("\r"), line) for op, line in shown if op.kind == "-"]
    gone = {text for pair in replaced for text in pair}
    altered_lines = [(text, line, set(WORD.findall(text))) for text, line in replaced if text != line and text.strip()]
    result = Settled([], notes, repairs)
    kept: dict[str, int] = {}
    plain_again = as_in_file = 0
    for text in added:
        if text is None:
            result.lines.append(None)
            continue
        line = _carried_over(text, altered_lines)
        mapping: dict[str, str] = {}
        for char in {char for char in line if restore_plain(char) is not None}:
            kind, plain = character_class(char), restore_plain(char) or ""
            if kind in known.certain or (kind in altered and char not in genuine) or (
                    kind in known.altered and kind not in intact | {character_class(c) for c in genuine}):
                mapping[char] = plain
                continue
            known.sent.add(kind)
            if char in index.characters or (char in JOINERS and _joins(line)):
                continue  # the file uses it as well
            elif kind in ("space", "invisible") or kind not in intact:
                kept[kind] = kept.get(kind, 0) + 1
                if kind not in intact:
                    known.open.add(kind)
        plain_line = line.translate(str.maketrans(mapping)) if mapping else line
        if plain_line not in gone or plain_line == text:
            line = plain_line
        plain_again += sum(restore_plain(char) is not None for char in line) < sum(restore_plain(char) is not None for char in text)
        as_in_file += sum(restore_plain(char) is not None for char in line) > sum(restore_plain(char) is not None for char in text)
        if line != text:
            repairs.add("characters")
        result.lines.append(line)
    if plain_again:
        result.notes.append(f"plain characters restored in {counted(plain_again, 'added line')} (the patch arrived with typographic ones)")
    if as_in_file:
        result.notes.append("1 added line keeps the typographic characters of the line it replaces" if as_in_file == 1
                            else f"{as_in_file} added lines keep the typographic characters of the lines they replace")
    for kind, count in kept.items():
        result.notes.append(f"{counted(count, 'added line')} with {NAMES[kind]}, which the file uses nowhere else, written as sent")
    return result


NO_MARGIN = "left out one space at the start of each added line (the patch arrived with it)"


def settle_new(lines: list[str], name: str | None, known: Evidence) -> Settled:
    """Decide the same for the lines of a file that the patch makes.

    No line of the project stands against them, so only the other changes of the patch and the
    language of the file can prove that something was altered on the way.
    """
    sent = {character_class(char) for line in lines for char in line if restore_plain(char) is not None}
    intact = _kinds("\n".join(lines))
    if _has_margin(lines):
        sent.add(MARGIN)
    plain = {kind for kind in sent & known.altered if kind == MARGIN or kind not in intact}
    unsure = sorted(sent - plain)
    if [*reads(name, "\n".join(_without(line, plain) for line in lines))] == [False]:
        for more in (more for size in range(1, len(unsure) + 1) for more in itertools.combinations(unsure, size)):
            if all(reads(name, "\n".join(_without(line, {*plain, *more}) for line in lines))):
                plain.update(more)
                break
    known.altered |= plain
    known.open |= sent - plain - intact
    result = Settled([_without(line, plain) for line in lines])
    if MARGIN in plain:
        result.notes.append(NO_MARGIN)
        result.repairs.add("indentation")
    restored = sum(_without(line, plain - {MARGIN}) != line for line in lines)
    if restored:
        result.notes.append(f"plain characters restored in {counted(restored, 'line')} (the patch arrived with typographic ones)")
        result.repairs.add("characters")
    for kind in sorted(sent - plain - {MARGIN}):
        kept = sum(any(character_class(char) == kind for char in line if restore_plain(char) is not None) for line in lines)
        if kind == "space" or (kind not in intact and not (kind == "invisible" and all(map(_joins, lines)))):
            result.notes.append(f"{counted(kept, 'line')} with {NAMES[kind]}, written as sent")
    return result


def _python(text: str) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        ast.parse(text)


READERS: dict[str, Callable[[str], object]] = {".py": _python, ".pyi": _python, ".json": json.loads}


def reads(path: str | None, *texts: str) -> Iterable[bool]:
    """Whether each text is valid in the language of the file, as far as Python can tell; empty for other languages."""
    reader = READERS.get(PurePosixPath((path or "").replace("\\", "/")).suffix.lower())
    if reader is None:
        return
    for text in texts:
        try:
            reader(text.removeprefix("\ufeff"))
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            yield False
        else:
            yield True

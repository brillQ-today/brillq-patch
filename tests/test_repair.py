"""Forty-eight patches: thirty that were damaged on their way, and eighteen in which nothing may be repaired.

Every patch has one right result. The damaged ones have to come out with exactly this result as well, and
the report says what was repaired and how certain it is.
"""

from __future__ import annotations

import difflib
import re

import pytest

from brillq_patch import Options, apply_to_dir

NB = "\u00a0"
CODE = '''"""Totals of an order."""

import math


def total(items, discount=0):
    """Add up the prices."""
    result = 0
    for item in items:
        if item["price"] is None:
            continue
        result += item["price"] * item["count"]
    return result - discount


def label(items):
    name = "no items"
    if items:
        name = "items: " + str(len(items))
    return name.strip()


class Order:
    def __init__(self, items):
        self.items = items

    def total(self):
        return total(self.items)
'''
FIXED = (CODE
         .replace('        result += item["price"] * item["count"]\n',
                  '        price = item["price"]\n        result += price * item["count"]  # net\n')
         .replace("        name = \"items: \" + str(len(items))\n", "        name = f\"items: {len(items)} - open\"\n"))
TEXT = f"# Prices\n\nA ticket costs 10{NB}EUR.\n\nChildren pay \u201chalf\u201d \u2014 always.\n\n- one week\n- two weeks\n\nThe end.\n"


def diff(old: str = CODE, new: str = FIXED, name: str = "order.py", lines: int = 3) -> str:
    return "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), f"a/{name}", f"b/{name}", n=lines))


def body(change, text: str | None = None) -> str:
    """The patch with every line of its hunks changed; file and hunk headers stay."""
    return "".join(line if line.startswith(("---", "+++", "@@")) else change(line) for line in (text or diff()).splitlines(True))


def blocks(old: str = CODE, new: str = FIXED, change=lambda line: line, lines: int = 2) -> str:
    """The same changes as SEARCH/REPLACE blocks."""
    out = ["order.py"]
    for hunk in re.split(r"^@@.*\n", diff(old, new, lines=lines), flags=re.M)[1:]:
        rows = hunk.splitlines(True)
        out += ["<<<<<<< SEARCH", "".join(change(row[1:]) for row in rows if row[0] != "+").rstrip("\n"), "=======",
                "".join(change(row[1:]) for row in rows if row[0] != "-").rstrip("\n"), ">>>>>>> REPLACE"]
    return "\n".join(out) + "\n"


def begin_patch(change=lambda line: line) -> str:
    hunks = re.sub(r"^@@.*$", "@@", diff().split("\n", 2)[2], flags=re.M)
    return "*** Begin Patch\n*** Update File: order.py\n" + body(change, hunks) + "*** End Patch\n"


def curled(line: str) -> str:
    return re.sub(r'"([^"]*)"', "\u201c\\1\u201d", line)


def out_by(number: int) -> str:
    return re.sub(r"@@ -(\d+),(\d+) \+(\d+),(\d+) @@",
                  lambda m: f"@@ -{int(m[1]) + number},{m[2]} +{int(m[3]) + number},{m[4]} @@", diff())


TWO_SPACES = CODE.replace("    ", "  ")
DAMAGED = {
    "line numbers 40 too high": out_by(40),
    "no numbers in the headers": re.sub(r"@@ -.*? @@", "@@ @@", diff()),
    "bare headers": re.sub(r"@@ -.*? @@", "@@", diff()),
    "functions in the headers": diff().replace("@@ -7,7 +7,8 @@", "@@ def total(items, discount=0):").replace("@@ -17,7 +18,7 @@", "@@ def label(items):"),
    "counts too high": re.sub(r",(\d+) ", lambda m: f",{int(m[1]) + 2} ", diff()),
    "counts too low": re.sub(r",(\d+) ", lambda m: f",{int(m[1]) - 1} ", diff()),
    "unchanged lines without their space": body(lambda line: line[1:] if line[0] == " " else line),
    "spaces added at the ends of lines": body(lambda line: line.rstrip("\n") + "  \n" if line[0] == " " else line),
    "quotes curled in unchanged lines": body(lambda line: curled(line) if line[0] == " " else line),
    "quotes curled everywhere": body(curled),
    "non-breaking spaces everywhere": body(lambda line: line[0] + line[1:].replace(" ", NB)),
    "dashes lengthened everywhere": body(lambda line: line[0] + line[1:].replace("-", "\u2013")),
    "spaces without width everywhere": body(lambda line: line[0] + line[1:].replace("item", "it\u200bem")),
    "one level of indentation lost": body(lambda line: line[0] + line[5:] if line[1:5] == "    " else line),
    "half of the indentation lost": body(lambda line: line[0] + line[1:].replace("    ", "  ")),
    "tabs for spaces": body(lambda line: line[0] + line[1:].replace("    ", "\t")),
    "typing error in an unchanged line": diff().replace(" for item in items:", " for itm in items:"),
    "code block with text around it": f"Here is the fix:\n\n```diff\n{diff()}```\n\n- it is faster now\n",
    "no file headers": "".join(diff().splitlines(True)[2:]),
    "Windows line ends": diff().replace("\n", "\r\n"),
    "every hunk twice": diff() + "".join(diff().splitlines(True)[2:]),
    "blank line too many at the end": re.sub(r"(?=^@@ -1\d)", " \n", diff(), flags=re.M) + " \n",
    "blocks with curled quotes": blocks(change=curled),
    "blocks without indentation": blocks(change=lambda line: line[4:] if line.startswith("    ") else line),
    "blocks with spaces at the ends": blocks(change=lambda line: line.rstrip("\n") + " \n"),
    "blocks in a chat": "Sure! I edit `order.py`:\n\n```python\n" + blocks().split("\n", 1)[1] + "```\nDone.",
    "begin patch with curled quotes": begin_patch(curled),
    "begin patch with lost spaces": begin_patch(lambda line: line[1:] if line[0] == " " else line),
    "begin patch in a chat": f"```\n{begin_patch()}```\n",
    "everything at once": f"The fix:\n```diff\n{body(curled, re.sub(r'@@ -.*? @@', '@@ -90,9 +90,9 @@', diff()))}```\n",
}


@pytest.mark.parametrize("damage", DAMAGED)
def test_a_damaged_patch_comes_out_right(tmp_path, damage):
    (tmp_path / "order.py").write_bytes(CODE.encode())
    (tmp_path / "orders.py").write_bytes(CODE.encode())
    result = apply_to_dir(tmp_path, DAMAGED[damage], default_path="order.py")
    assert (tmp_path / "order.py").read_bytes().decode() == FIXED, result.feedback()
    assert (tmp_path / "orders.py").read_bytes().decode() == CODE
    assert 0.8 < result.confidence <= 1
    result.undo()
    assert (tmp_path / "order.py").read_bytes().decode() == CODE


UNDAMAGED = {
    "code": (CODE, FIXED), "two spaces": (TWO_SPACES, TWO_SPACES.replace("discount=0", "discount=1")),
    "non-breaking space added": (TEXT, TEXT.replace("The end.", f"The{NB}end.")),
    "non-breaking space kept": (TEXT, TEXT.replace("costs", "may cost")),
    "non-breaking space taken out": (TEXT, TEXT.replace(f"10{NB}EUR", "10 EUR")),
    "quotation marks kept": (TEXT, TEXT.replace("always", "every day")),
    "quotation marks added": (TEXT, TEXT.replace("- one week", "- \u201cone\u201d week")),
    "quotation marks straightened": (TEXT, TEXT.replace("\u201chalf\u201d", '"half"')),
    "dash added": (TEXT, TEXT.replace("The end.", "The end \u2013 really.")),
    "dash taken out": (TEXT, TEXT.replace(" \u2014 always", ", always")),
    "ellipsis": (TEXT, TEXT.replace("The end.", "The end\u2026")),
    "spaces at the end of a line": (TEXT, TEXT.replace("always.", "always.  ")),
    "blank line with spaces": (CODE, CODE.replace("import math\n", "import math\n    \n")),
    "tab": (CODE, CODE.replace("        self.items = items", "\tself.items = items")),
    "indentation alone": (CODE, CODE.replace("            continue", "                continue")),
    "list item like a removed line": (TEXT, TEXT.replace("- two weeks\n", "")),
    "Windows line ends": (CODE.replace("\n", "\r\n"), FIXED.replace("\n", "\r\n")),
    "line ends alone": (TEXT, TEXT.replace("\n", "\r\n")),
}


@pytest.mark.parametrize("mode", ["repair", "exact"])
@pytest.mark.parametrize("what", UNDAMAGED)
def test_an_undamaged_patch_stays_as_it_is(tmp_path, what, mode):
    old, new = UNDAMAGED[what]
    rows = ([f"{line}\n" for line in text.removesuffix("\n").split("\n")] for text in (old, new))
    patch = "".join(difflib.unified_diff(*rows, "a/file.txt", "b/file.txt"))
    (tmp_path / "file.txt").write_bytes(old.encode())
    result = apply_to_dir(tmp_path, patch, Options(mode=mode))
    assert (tmp_path / "file.txt").read_bytes() == new.encode(), result.feedback()
    assert result.confidence == 1.0 and not result.files[0].hunks[0].repairs


def test_there_are_forty_eight():
    assert (len(DAMAGED), len(UNDAMAGED)) == (30, 18)

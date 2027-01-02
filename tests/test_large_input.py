"""Long lines, long names and thousands of equal lines: the answer is the one for short texts, and it comes soon."""

from __future__ import annotations

import difflib
import itertools
import random
import re
import time
from collections import Counter

import pytest

from brillq_patch import Op, apply_to_dir, apply_to_text, characters, match, parse_patch, visual
from brillq_patch.fsutil import LONGEST, UnsafePathError, resolve_inside
from brillq_patch.hunks import COMMONPLACE
from brillq_patch.match import line_ratio, shared
from brillq_patch.model import PatchResult
from brillq_patch.parse import clean_path


def joined(pieces):
    """Pieces that touch each other, taken together."""
    found = []
    for i, j, size in pieces:
        if found and (found[-1][0] + found[-1][2], found[-1][1] + found[-1][2]) == (i, j):
            found[-1] = (found[-1][0], found[-1][1], found[-1][2] + size)
        else:
            found.append((i, j, size))
    return found


def soon(work):
    """What ``work`` returns. Where the time grew with the square of the length or faster, this would take minutes or never end."""
    began = time.perf_counter()
    result = work()
    assert time.perf_counter() - began < 30
    return result


def block(old, new, name="f.py"):
    return f"{name}\n<<<<<<< SEARCH\n{old}\n=======\n{new}\n>>>>>>> REPLACE\n"


def test_what_two_texts_have_in_common_is_what_difflib_finds():
    rng = random.Random(7)
    for _ in range(4000):
        kinds = rng.choice((2, 3, 8, 40))
        old, new = ([chr(97 + rng.randrange(kinds)) for _ in range(rng.randrange(25))] for _ in range(2))
        if rng.random() < 0.5:
            new = [*old[: rng.randrange(25)], "z", *old[rng.randrange(25):]]
        wanted = difflib.SequenceMatcher(None, old, new, autojunk=False).get_matching_blocks()[:-1]
        assert joined(shared(old, new)) == [tuple(one) for one in wanted], (old, new)
        assert shared("".join(old), "".join(new)) == shared(old, new)


def test_the_same_lines_again_and_again_take_a_fixed_amount_of_work(monkeypatch):
    searched, search = [], difflib.SequenceMatcher.find_longest_match

    def counted(self, i, i_end, j, j_end):
        searched.append(i_end - i)
        return search(self, i, i_end, j, j_end)

    monkeypatch.setattr(difflib.SequenceMatcher, "find_longest_match", counted)
    monkeypatch.setattr(match, "WORK", 20_000)
    old, new = ["first", *["{", "}"] * 400, "last"], ["first", *["}", "{", "{"] * 300, "last"]
    found = shared(old, new)
    assert len(searched) < 20  # out of hundreds
    assert found[0][:2] == (0, 0) and found[-1][0] + found[-1][2] == len(old)
    assert all(old[i : i + size] == new[j : j + size] for i, j, size in found)
    assert all(i + size <= k and j + size <= m for (i, j, size), (k, m, _) in itertools.pairwise(found))


def test_a_block_of_thousands_of_equal_lines_changes_the_one_line_that_differs():
    lines = ["[", "]"] * 2500
    lines[2501] = "x = 1"
    source, wanted = ("\n".join((*lines[:2501], value, *lines[2502:])) for value in ("x = 1", "x = 2"))
    result = soon(lambda: apply_to_text(source + "\n", block(source, wanted), path="f.py"))
    assert result.ok and result.text == wanted + "\n"
    changed = [op for op in parse_patch(block(source, wanted)).files[0].hunks[0].ops if op.kind != " "]
    assert changed == [Op("-", "x = 1"), Op("+", "x = 2")]
    result.path = "f.py"
    assert visual._changed(result, {"f.py": source + "\n"}) == [(2502, range(2502, 2503))]
    assert "One change, in the right place" in soon(lambda: visual.report(PatchResult("search-replace", [result]), {"f.py": source + "\n"}))


def test_a_long_block_in_curled_quotes_gets_the_characters_of_the_file(monkeypatch):
    lines = [f"value_{i} = \"text number {i}\"  # it's here" for i in range(120)]
    curled = "\n".join(lines).replace('"', "\u201d").replace("'", "\u2019")
    compared = []
    monkeypatch.setattr(characters, "shared", lambda old, new: compared.append(new) or shared(old, new))
    result = apply_to_text("\n".join(lines) + "\n", block(curled, curled.replace("text", "other")), path="f.py")
    assert result.text == "\n".join(lines).replace("text", "other") + "\n"
    assert max(Counter(compared).values()) <= 25  # of the 120 lines that it can come from


def test_a_name_longer_than_any_file_can_have_is_refused(tmp_path):
    name = "a/" * (LONGEST // 2) + "x.py"
    with pytest.raises(UnsafePathError, match=r"path of 4,100 characters, which no file can have: a/a/"):
        resolve_inside(tmp_path, name)
    result = apply_to_dir(tmp_path, f"--- /dev/null\n+++ b/{name}\n@@ -0,0 +1 @@\n+x\n")
    assert not result.ok and "which no file can have" in result.files[0].message and len(result.files[0].message) < 200
    assert not list(tmp_path.iterdir())


def test_a_very_long_line_above_an_edit_names_no_file():
    edit = "```\n<<<<<<< SEARCH\na\n=======\nb\n>>>>>>> REPLACE\n```\n"
    assert parse_patch(f"In `src/a.py` change this:\n{edit}").files[0].path == "src/a.py"
    assert parse_patch(f"In `src/a.py` {'change this and that, ' * 50}\n{edit}").files[0].path is None


@pytest.mark.parametrize(("raw", "name"), [
    ("a/f.py", "f.py"), ("a/f.py 2026-01-02 10:11:12", "f.py"), ("b/my file.py    2026-01-02T10:11:12.123456 +0100", "my file.py"),
    ("f.py \t 2026-01-02 10:11:12.000 +0100", "f.py"), ("log 2026-01-02 10:11:12 copy.txt", "log 2026-01-02 10:11:12 copy.txt"),
    ("log 2026-01-02", "log 2026-01-02"), ("'two spaces  '", "two spaces  "), ("`f.py`", "f.py"), ("2026-01-02 10:11:12", "2026-01-02 10:11:12")])
def test_a_time_behind_a_name_is_no_part_of_it(raw, name):
    assert clean_path(raw) == name


def test_the_name_in_an_envelope_stands_without_the_blanks_around_it():
    envelope = "*** Begin Patch\n*** Update File:{0}src/a.py{0}\n*** Move to:{0}src/b.py{0}\n@@\n-a\n+b\n*** End Patch\n"
    for blanks in (" ", "   ", "\t"):
        edit = parse_patch(envelope.format(blanks)).files[0]
        assert (edit.path, edit.new_path) == ("src/a.py", "src/b.py")
    far = "a" + " " * 30_000 + "b"
    assert soon(lambda: parse_patch(f"*** Begin Patch\n*** Update File: {far}\n@@\n-a\n+b\n*** End Patch\n")).files[0].path == far


def test_lines_that_say_little_are_told_from_lines_that_say_something():
    for line in ("", "  ", "}", "});", "else:", "  return", "return None", "return 0;", "} else {", "pass", "end", "fi", "self", "  None,", "---", "{ 1 }", "try {", "return self)", "# ---"):
        assert COMMONPLACE.match(line), line
    for line in ("return total", "elsewhere", "None of it", "done(x)", "x", "return 10", "12", "returned", "self.x", "pass the salt", "else if x", "True or False", "return return"):
        assert not COMMONPLACE.match(line), line


@pytest.mark.parametrize("line", ["-" * 30_000 + "x", "return" + "(" * 30_000 + "x", " " * 30_000 + "x",
                                  "`" * 30_000 + "a", "a" + " " * 30_000 + "2026-01-02 10:11:12 b", "a." * 15_000, "`a" * 15_000], ids=lambda line: re.sub(r"(.{2})\1{3,}", r"\1..", line))
def test_a_long_line_of_one_kind_is_read_as_fast_as_any_other(line):
    source = f"a = 1\n{line}\nb = 2\n"
    patch = f"--- a/f.py\n+++ b/f.py\n@@ -1,3 +1,3 @@\n-a = 1\n+a = 3\n {line}\n b = 2\n"
    for asked in (patch, f"{line}\n{patch}", block(f"a = 1\n{line}", f"a = 3\n{line}")):
        result = soon(lambda asked=asked: apply_to_text(source, asked, path="f.py"))
        assert result.text == source.replace("a = 1", "a = 3")
    assert soon(lambda: line_ratio(line, line + "!")) > 0.9

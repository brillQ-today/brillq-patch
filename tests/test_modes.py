"""The exact mode, the repair mode, how certain a repair is, and what proves that characters were altered."""

from __future__ import annotations

import io
import json
import os
import sys

import pytest

from brillq_patch import (
    Backup,
    Options,
    PatchParseError,
    PatchResult,
    Reason,
    Status,
    UndoError,
    apply_to_dir,
    apply_to_text,
    parse_patch,
)
from brillq_patch.cli import main

EXACT = Options(mode="exact")
TEXT = "def area(width, height):\n    return width * height\n\n\ndef name():\n    return 'box'\n"
HEAD = "--- a/box.py\n+++ b/box.py\n"
CHANGE = HEAD + "@@ -5,2 +5,2 @@\n def name():\n-    return 'box'\n+    return 'chest'\n"


def one(text, patch, **options):
    """The result of the only change."""
    return apply_to_text(text, patch, path="box.py", options=Options(**options)).hunks[-1]


# --------------------------------------------------------------------------- exact mode


@pytest.mark.parametrize(("patch", "message"), [
    (CHANGE.replace("@@ -5,2 +5,2 @@", "@@ @@"), "line 3 is no hunk header with both line numbers and counts"),
    (CHANGE.replace("-5,2 +5,2", "-5,3 +5,3"), "line 3 counts more lines than the hunk has"),
    (CHANGE.replace("-5,2 +5,2", "-5 +5,2"), "line 5 does not belong to the hunk above it"),
    (CHANGE.replace("-5,2 +5,2", "-5 +5"), "line 5 follows a hunk but is not counted by its header"),
    (CHANGE + " and so on\n", "line 7 follows a hunk but is not counted by its header"),
    (CHANGE.split("\n", 2)[2], "begins a hunk without the --- and +++ lines"),
    (CHANGE.replace("\n", "\r\n"), "the line ends of the diff were converted"),
    (HEAD + "@@ -1,0 +1,0 @@\n", "line 3 begins a hunk without lines"),
    (HEAD + "text\n", "line 2 ends a file header that no hunk follows"),
    (f"```diff\n{CHANGE}``\n", "line 8 follows a hunk but is not counted"),
])
def test_exact_mode_refuses_a_diff_that_is_not_well_formed(patch, message):
    with pytest.raises(PatchParseError, match="The diff is not well formed") as error:
        parse_patch(patch, exact=True)
    assert message in str(error.value)
    with pytest.raises(PatchParseError):
        apply_to_text(TEXT, patch, options=EXACT)


def test_exact_mode_takes_text_around_a_diff():
    for patch in (f"The fix:\n\n```diff\n{CHANGE}```\nDone.\n", "\ufeff" + CHANGE, CHANGE + "\n\n"):
        assert apply_to_text(TEXT, patch, options=EXACT).text == TEXT.replace("box", "chest")


@pytest.mark.parametrize("line", ["    return 'box' ", "    return \u2018box\u2019", "   return 'box'", "    return 'bok'"])
def test_exact_mode_repairs_nothing(line):
    """What the repair mode puts right is sent back here."""
    patch = CHANGE.replace("-    return 'box'", f"-{line}")
    assert apply_to_text(TEXT, patch).ok or line.endswith("bok'")
    result = apply_to_text(TEXT, patch, options=EXACT)
    assert not result.ok and result.text == TEXT
    assert "does not contain these lines exactly as the patch shows them" in result.feedback()


def test_exact_mode_with_blocks():
    block = "box.py\n<<<<<<< SEARCH\n    return 'box'\n=======\n    return 'chest'\n>>>>>>> REPLACE\n"
    assert apply_to_text(TEXT, block, options=EXACT).text == TEXT.replace("box", "chest")
    assert not apply_to_text(TEXT + "    return 'box'\n", block, options=EXACT).ok
    assert not apply_to_text(TEXT, block.replace("    return", "return"), options=EXACT).ok
    only_new = "box.py\n<<<<<<< SEARCH\n=======\nx = 1\n>>>>>>> REPLACE\n"
    assert apply_to_text("", only_new, options=EXACT).text == "x = 1\n"
    unmarked = "*** Begin Patch\n*** Update File: box.py\n@@\ndef name():\n-    return 'box'\n+    return 'chest'\n*** End Patch\n"
    assert apply_to_text(TEXT, unmarked).ok
    with pytest.raises(PatchParseError, match=r"a line has no prefix: def name\(\):"):
        apply_to_text(TEXT, unmarked, options=EXACT)
    with pytest.raises(PatchParseError, match="REPLACE part of the block at line 2 is not closed"):
        apply_to_text(TEXT, block.removesuffix(">>>>>>> REPLACE\n"), options=EXACT)


def test_line_numbers_without_context():
    """A diff without context counts only where nothing but its own numbers can be meant."""
    patch = HEAD + "@@ -2,0 +3 @@\n+    # the end\n@@ -6,0 +8 @@\n+\n"
    assert not apply_to_text(TEXT, patch).ok
    told = apply_to_text(TEXT, patch, options=EXACT)
    assert told.hunks[0].reason is Reason.NO_CONTEXT and "nothing but its line number says where it belongs" in told.feedback()
    wanted = TEXT.replace("height\n\n", "height\n    # the end\n\n") + "\n"
    assert apply_to_text(TEXT, patch, options=Options(mode="exact", trust_line_numbers=True)).text == wanted
    for numbers in ("@@ -2,0 +4 @@", "@@ -20,0 +21 @@"):
        other = HEAD + numbers + "\n+x\n"
        assert not apply_to_text(TEXT, other, options=Options(mode="exact", trust_line_numbers=True)).ok
    empty = HEAD + "@@ -0,0 +1 @@\n+x\n"
    assert apply_to_text("", empty, options=EXACT).text == "x\n"
    assert "made for an empty file" in apply_to_text(TEXT, empty, options=EXACT).feedback()


def test_the_end_of_the_file_counts_in_exact_mode():
    with_mark = CHANGE.replace("+    return", "\\ No newline at end of file\n+    return")
    assert "shows a last line without a newline" in apply_to_text(TEXT, with_mark, options=EXACT).feedback()
    assert "ends without a newline, and the patch shows one" in apply_to_text(TEXT[:-1], CHANGE, options=EXACT).feedback()
    assert apply_to_text(TEXT[:-1], with_mark, options=EXACT).text == TEXT.replace("box", "chest")


def test_deletion_in_exact_mode(tmp_path):
    patch = "--- a/old.txt\n+++ /dev/null\n@@ -1,2 +0,0 @@\n-one\n-two \n"
    (tmp_path / "old.txt").write_bytes(b"one\ntwo\n")
    assert apply_to_dir(tmp_path, patch, dry_run=True).ok
    assert apply_to_dir(tmp_path, patch, EXACT).files[0].reason is Reason.CONTENT_MISMATCH
    empty = "diff --git a/old.txt b/old.txt\ndeleted file mode 100644\nindex e69de29..0000000\n"
    assert apply_to_dir(tmp_path, empty, EXACT).files[0].reason is Reason.CONTENT_MISMATCH
    (tmp_path / "old.txt").write_bytes(b"one\ntwo \n")
    assert apply_to_dir(tmp_path, patch, EXACT).ok and not (tmp_path / "old.txt").exists()


def test_what_is_there_already_has_to_stand_there_exactly():
    done = TEXT.replace("box", "chest")
    assert apply_to_text(done, CHANGE, options=EXACT).status is Status.ALREADY_APPLIED
    other = done.replace("    return 'chest'", "  return 'chest'")
    assert apply_to_text(other, CHANGE).status is Status.ALREADY_APPLIED
    assert not apply_to_text(other, CHANGE, options=EXACT).ok


# --------------------------------------------------------------------------- how certain a repair is


@pytest.mark.parametrize(("patch", "confidence", "repairs"), [
    (CHANGE, 1.0, ()),
    (CHANGE.replace("-5,2 +5,2", "-3,2 +3,2"), 1.0, ("line_number",)),
    (CHANGE.replace("@@ -5,2 +5,2 @@", "@@"), 1.0, ()),
    (CHANGE.replace(" def name():", " def name(): "), 0.99, ("trailing_whitespace",)),
    (CHANGE.replace("'box'", "\u2018box\u2019"), 0.98, ("characters",)),
    (CHANGE.replace("    return", "  return"), 0.95, ("indentation",)),
    (CHANGE.replace(" def name():", " def nam():"), 0.95, ("words",)),
    (CHANGE.replace(" def name():", "def name():"), 0.98, ("prefix",)),
    (CHANGE.replace("-5,2 +5,2", "-5,4 +5,4") + "\nThat is all.\n", 0.98, ("extra_lines",)),
])
def test_confidence_and_repairs(patch, confidence, repairs):
    change = one(TEXT, patch)
    assert change.status is Status.APPLIED, change
    assert change.confidence == pytest.approx(confidence, abs=0.03) and change.repairs == repairs
    assert (change.confidence == 1.0) == (confidence == 1.0)


def test_a_hint_that_had_to_choose_takes_a_little_away():
    text = TEXT + "\n\n" + "# more\n" * 120 + TEXT
    exactly = one(text, CHANGE)
    near = one(text, CHANGE.replace("-5,2 +5,2", "-7,2 +7,2"))
    assert exactly.confidence == 0.98 and near.confidence == 0.9 and {exactly.line, near.line} == {5}
    method = "    def name(self):\n        return 'box'\n"
    named = one(f"class A:\n{method}\n\nclass B:\n{method}", HEAD + "@@ class B:\n" + "".join(
        f"{sign}{line}\n" for sign, line in zip(" -+", [*method.splitlines(), "        return 'chest'"])))
    assert (named.confidence, named.line) == (0.95, 7)


def test_a_change_below_the_limit_is_sent_back(tmp_path):
    (tmp_path / "box.py").write_text(TEXT)
    patch = CHANGE.replace("    return", "  return")
    result = apply_to_dir(tmp_path, patch, Options(min_confidence=0.97))
    change = result.files[0].hunks[0]
    assert change.reason is Reason.UNCERTAIN and change.confidence == 0.95 and change.repairs == ("indentation",)
    assert "it would fit at line 5, but only with a confidence of 0.95" in result.feedback()
    assert (tmp_path / "box.py").read_text() == TEXT and result.confidence is None
    assert apply_to_dir(tmp_path, patch, Options(min_confidence=0.95)).confidence == 0.95
    assert result.to_dict()["files"][0]["hunks"][0]["repairs"] == ["indentation"]


def test_the_least_certain_change_counts():
    patch = CHANGE.replace("-5,2 +5,2", "-5,2 +5,3").replace("+    return", "+    # kept\n+    return")
    patch += "--- a/b.py\n+++ b/b.py\n@@ -1 +1 @@\n-a  \n+b\n"
    files = [apply_to_text(TEXT, patch, path="box.py"), apply_to_text("a\n", patch, path="b.py")]
    assert [file.confidence for file in files] == [1.0, 0.99]
    assert PatchResult("unified", files).confidence == 0.99 and PatchResult("unified").confidence is None


@pytest.mark.parametrize("options", [{"mode": "strict"}, {"min_confidence": 1.5}, {"min_confidence": -0.1}])
def test_impossible_options(options):
    with pytest.raises(ValueError):
        Options(**options)


# --------------------------------------------------------------------------- what proves that characters were altered


def test_another_change_of_the_patch_can_be_the_proof(tmp_path):
    """The first change shows nothing about its quotes, the second one has curled quotes where the file has plain ones."""
    text = "import os\n\n\n" + TEXT
    first = "@@ -1,3 +1,4 @@\n import os\n+print(\u201chi\u201d)\n \n \n"
    second = CHANGE.removeprefix(HEAD).replace("-5,2 +5,2", "-8,2 +9,2").replace("'box'", "\u2018box\u2019").replace("'chest'", "\u2018chest\u2019")
    wanted = text.replace("import os\n", 'import os\nprint("hi")\n').replace("box", "chest")
    assert apply_to_text(text, HEAD + first + second).text == wanted
    (tmp_path / "notes.txt").write_text(text)
    (tmp_path / "other.txt").write_text(TEXT)
    both = HEAD.replace("box.py", "notes.txt") + first + HEAD.replace("box.py", "other.txt") + second.replace("-8,2 +9,2", "-5,2 +5,2")
    assert apply_to_dir(tmp_path, both).ok
    assert (tmp_path / "notes.txt").read_text() == text.replace("import os\n", 'import os\nprint("hi")\n')


def test_a_later_block_for_the_same_file_can_be_the_proof():
    patch = "".join(f"a.js\n<<<<<<< SEARCH\n{old}\n=======\n{new}\n>>>>>>> REPLACE\n\n" for old, new in (
        ("let a = 1", "let a = \u201cx\u201d"), ("let b = \u201cy\u201d", "let b = \u201cz\u201d")))
    result = apply_to_text('let a = 1\nlet b = "y"\n', patch)
    assert result.text == 'let a = "x"\nlet b = "z"\n' and [hunk.confidence for hunk in result.hunks] == [0.98, 0.98]


def test_without_a_proof_the_characters_stay_and_the_report_says_so():
    change = "--- a/a.txt\n+++ b/a.txt\n@@ -1,2 +1,3 @@\n one\n+a \u201cword\u201d and 10\u00a0km\n two\n"
    result = apply_to_text("one\ntwo\n", change)
    assert result.text == "one\na \u201cword\u201d and 10\u00a0km\ntwo\n"
    assert "typographic quotes, which the file uses nowhere else, written as sent" in result.feedback()
    assert "non-breaking spaces" in result.feedback() and result.hunks[0].confidence == 1.0
    used = apply_to_text("one\ntwo\n\u201cx\u201d 1\u00a0m\n", change)
    assert used.hunks[0].message == ""


@pytest.mark.parametrize(("name", "text", "line", "wanted"), [
    ("box.py", TEXT, "label = \u201cbox\u201d", 'label = "box"'),
    ("box.py", TEXT, "label = 'a \u201cbox\u201d'", "label = 'a \u201cbox\u201d'"),
    ("box.py", "def (:\n\n", "label = \u201cbox\u201d", "label = \u201cbox\u201d"),
    ("box.py", TEXT, "label = \u201cbox", "label = \u201cbox"),
    ("box.json", '{\n"a": 1\n}\n', ', \u201cb\u201d: 2', ', "b": 2'),
    ("box.txt", TEXT, "label = \u201cbox\u201d", "label = \u201cbox\u201d"),
])
def test_the_language_of_the_file_can_be_the_proof(name, text, line, wanted):
    """Code that can be read before the change and not after it was altered on its way."""
    lines = text.splitlines()
    patch = f"--- a/{name}\n+++ b/{name}\n@@ -1,{len(lines)} +1,{len(lines) + 1} @@\n {lines[0]}\n {lines[1]}\n+{line}\n" + "".join(f" {x}\n" for x in lines[2:])
    assert apply_to_text(text, patch).text.splitlines()[2] == wanted


@pytest.mark.parametrize(("shown", "line", "added", "wanted"), [
    ("a - b", "a - b", "c \u2013 d", "c \u2013 d"),                       # dashes arrive as they are
    ("a \u2013 b", "a - b", "c \u2013 d", "c - d"),                       # and here they do not
    ("a \u2013 b", "a \u2013 b", "c \u2013 d", "c \u2013 d"),             # the file has them as well
    ("wait\u2026", "wait...", "stop\u2026", "stop..."),
    ("wait...", "wait\u2026", "stop\u2026", "stop\u2026"),
    ("a\u200bb", "ab", "c\u200bd", "cd"),
    ("ab", "a\u200bb", "c\u200bd", "c\u200bd"),
    ("10\u00a0km", "10 km", "5\u00a0km", "5 km"),
    ("10 km", "10\u00a0km", "5\u00a0km", "5\u00a0km"),
    ("say \u201cabc\u201d nw", 'say "abc" now', "\u201cx\u201d", '"x"'),  # a typing error next to curled quotes
])
def test_repeated_lines_show_what_was_altered(shown, line, added, wanted):
    patch = f"--- a/a.txt\n+++ b/a.txt\n@@ -1,3 +1,4 @@\n first line of all\n {shown}\n+{added}\n last line of all\n"
    result = apply_to_text(f"first line of all\n{line}\nlast line of all\n", patch)
    assert result.text == f"first line of all\n{line}\n{wanted}\nlast line of all\n"


def test_a_changed_line_keeps_the_characters_of_the_file():
    """The patch shows plain characters for a line in which the file has others; only the word is to be changed."""
    text = "Say \u201cyes\u201d at 10\u00a0h \u2013 or wait\u2026 then.\nEnd.\n"
    plain = "Say \"yes\" at 10 h - or wait... then."
    patch = f"--- a/a.txt\n+++ b/a.txt\n@@ -1,2 +1,2 @@\n-{plain}\n+{plain.replace('then', 'go')}\n End.\n"
    result = apply_to_text(text, patch)
    assert result.text == text.replace("then", "go")
    assert "1 added line keeps the typographic characters of the line it replaces" in result.feedback()
    assert result.hunks[0].repairs == ("characters",)
    twice = apply_to_text(text.replace("End.\n", "") * 2, patch.replace(" End.\n", f"-{plain}\n+{plain.replace('then', 'stop')}\n"))
    assert twice.text == text.replace("End.\n", "").replace("then", "go") + text.replace("End.\n", "").replace("then", "stop")
    assert "2 added lines keep the typographic characters of the lines they replace" in twice.feedback()
    other = patch.replace(f"+{plain.replace('then', 'go')}", '+Something "else" altogether.')
    assert apply_to_text(text, other).text == 'Something "else" altogether.\nEnd.\n'


def test_joiners_that_a_script_needs_stay():
    family = "\U0001F468\u200d\U0001F469"
    patch = f"--- a/a.txt\n+++ b/a.txt\n@@ -1,2 +1,4 @@\n one\n+{family} and \u0645\u06cc\u200c\u062e\n+a\u200db\n two\n"
    result = apply_to_text("one\ntwo\n", patch)
    assert family in result.text and "a\u200db" in result.text
    assert result.feedback().count("invisible characters") == 1 and "1 added line with invisible" in result.feedback()


# --------------------------------------------------------------------------- links, submodules, moves


@pytest.mark.parametrize("text", [
    "diff --git a/l b/l\nnew file mode 120000\nindex 0000000..1de5659\n--- /dev/null\n+++ b/l\n@@ -0,0 +1 @@\n+/etc/passwd\n\\ No newline at end of file\n",
    "diff --git a/l b/l\nindex 1de5659..2de5659 120000\n--- a/l\n+++ b/l\n@@ -1 +1 @@\n-x\n\\ No newline at end of file\n+y\n\\ No newline at end of file\n",
    "diff --git a/sub b/sub\nindex 1de5659..2de5659 160000\n--- a/sub\n+++ b/sub\n@@ -1 +1 @@\n-Subproject commit 1\n+Subproject commit 2\n",
])
def test_links_and_submodules_are_no_text(tmp_path, text):
    (tmp_path / "sub").write_text("Subproject commit 1\n")
    result = apply_to_dir(tmp_path, CHANGE.replace("box.py", "sub") + text)
    assert not result.ok and result.files[1].reason is Reason.UNSUPPORTED
    assert "cannot be changed by a patch" in result.feedback() and os.listdir(tmp_path) == ["sub"]


def test_a_file_that_moves_makes_room_only_when_it_really_leaves(tmp_path):
    (tmp_path / "a").write_text("1\n")
    (tmp_path / "b").write_text("2\n")
    move = "diff --git a/{0} b/{1}\nsimilarity index 100%\nrename from {0}\nrename to {1}\n"
    assert not apply_to_dir(tmp_path, move.format("a", "b")).ok
    both = move.format("a", "b") + move.format("b", "c")
    assert apply_to_dir(tmp_path, both, dry_run=True).ok
    (tmp_path / "c").write_text("3\n")
    result = apply_to_dir(tmp_path, both, partial=True)
    assert not result.written and (tmp_path / "b").read_text() == "2\n"


# --------------------------------------------------------------------------- undo and the command line


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_a_deleted_link_comes_back_as_a_link(tmp_path):
    (tmp_path / "a.txt").write_bytes(b"x\n")
    (tmp_path / "link").symlink_to("a.txt")
    result = apply_to_dir(tmp_path, "*** Begin Patch\n*** Delete File: link\n*** End Patch\n")
    assert result.ok and not (tmp_path / "link").is_symlink()
    result.undo()
    assert os.readlink(tmp_path / "link") == "a.txt"


def test_nothing_to_take_back(tmp_path):
    (tmp_path / "box.py").write_text(TEXT)
    with pytest.raises(UndoError, match="nothing to take back"):
        apply_to_dir(tmp_path, CHANGE, dry_run=True).undo()
    with pytest.raises(ValueError, match="cannot keep the backup"):
        apply_to_dir(tmp_path, CHANGE, backup=tmp_path / "box.py")
    assert (tmp_path / "box.py").read_text() == TEXT


@pytest.mark.parametrize("text", ["", "[]", "{}", '{"kind": "brillq-patch backup", "version": 9}', "no JSON"])
def test_a_file_that_is_no_backup(tmp_path, text):
    (tmp_path / "x").write_text(text)
    with pytest.raises(UndoError, match="is no backup of brillq-patch"):
        Backup.load(tmp_path / "x")


def test_a_backup_cannot_lead_out_of_the_project(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "box.py").write_text(TEXT)
    apply_to_dir(root, CHANGE, backup=tmp_path / "way-back")
    data = json.loads((tmp_path / "way-back").read_text())
    data["files"][0]["path"] = "../other.py"
    (tmp_path / "way-back").write_text(json.dumps(data))
    with pytest.raises(UndoError, match="climbs out of the project"):
        Backup.load(tmp_path / "way-back").restore()


def test_a_failed_write_leaves_no_backup(tmp_path, monkeypatch):
    (tmp_path / "box.py").write_text(TEXT)
    real = os.replace

    def replace(old, new):
        if str(new).endswith("box.py"):
            raise PermissionError("no")
        real(old, new)

    monkeypatch.setattr(os, "replace", replace)
    with pytest.raises(PermissionError):
        apply_to_dir(tmp_path, CHANGE, backup=tmp_path / "way-back")
    assert os.listdir(tmp_path) == ["box.py"] and (tmp_path / "box.py").read_text() == TEXT


def test_the_command_line(tmp_path, capsys, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    (project / "box.py").write_bytes(TEXT.replace("\n", "\r\n").encode())
    patch = tmp_path / "change.diff"
    patch.write_bytes(CHANGE.replace("'\n", "'\r\n").replace("():\n", "():\r\n").encode())  # as git writes it for such a file
    root, backup = ["--root", str(project)], str(tmp_path / "way-back")
    assert main(["check", str(patch), "--exact", *root]) == 0
    assert main(["apply", str(patch), "--exact", "--backup", backup, *root]) == 0
    assert (project / "box.py").read_bytes() == TEXT.replace("box", "chest").replace("\n", "\r\n").encode()
    (project / "box.py").rename(project / "other.py")
    assert main(["undo", backup]) == 1 and "changed since the patch was applied: box.py" in capsys.readouterr().err
    (project / "other.py").rename(project / "box.py")
    project.rename(tmp_path / "moved")
    assert main(["undo", backup, "--root", str(tmp_path / "moved")]) == 0
    assert "box.py: as it was before the patch." in capsys.readouterr().out
    assert main(["undo", backup, "--root", str(tmp_path / "moved")]) == 0 and "Nothing to take back" in capsys.readouterr().out
    assert main(["undo", str(tmp_path / "none")]) == 2
    patch.write_text(CHANGE.replace("    return", "  return"))
    moved = ["--root", str(tmp_path / "moved")]
    assert main(["check", str(patch), "--min-confidence", "0.99", *moved]) == 1
    assert main(["check", str(patch), *moved]) == 0
    assert "fits at line 5 with confidence 0.95 (repaired: indentation)" in capsys.readouterr().out
    monkeypatch.setattr(sys, "stdin", io.StringIO(CHANGE))  # a stream without bytes
    assert main(["check", *moved]) == 0


def test_a_diff_of_a_file_in_another_encoding(tmp_path):
    (tmp_path / "a.txt").write_bytes(b"caf\xe9\none\n")
    patch = tmp_path / "change.diff"
    patch.write_bytes(b"--- a/a.txt\n+++ b/a.txt\n@@ -1,2 +1,2 @@\n-caf\xe9\n+caf\xe9s\n one\n")
    assert main(["apply", str(patch), "--root", str(tmp_path)]) == 0
    assert (tmp_path / "a.txt").read_bytes() == b"caf\xe9s\none\n"
    assert main(["apply", str(patch), "--root", str(tmp_path)]) == 0  # the change is there already
    assert (tmp_path / "a.txt").read_bytes() == b"caf\xe9s\none\n"
    (tmp_path / "b.txt").write_bytes(b"\xe9\n")
    gone = tmp_path / "gone.diff"
    gone.write_bytes(b"--- a/b.txt\n+++ /dev/null\n@@ -1 +0,0 @@\n-\xe8\n")
    assert main(["apply", str(gone), "--root", str(tmp_path)]) == 1 and (tmp_path / "b.txt").exists()

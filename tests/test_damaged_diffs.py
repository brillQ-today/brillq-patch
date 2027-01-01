"""The diffs of ``bench/intact.json`` with damage that chat windows, editors and models do to a diff.

Whatever is lost, no change may go to a wrong place: a patch comes out right, or nothing is written.
"""

from __future__ import annotations

import re

import pytest
from test_intact import CASES, WINDOWS, files, put, state, wanted

from brillq_patch import Options, PatchParseError, Reason, Status, apply_to_dir, apply_to_text

HEADER = re.compile(r"^@@ -(\d+)((?:,\d+)?) \+(\d+)((?:,\d+)?) @@(.*)$", re.M)
DAMAGE = {
    "no numbers": lambda diff: HEADER.sub(r"@@ @@\5", diff),
    "dots for numbers": lambda diff: HEADER.sub(r"@@ ... @@\5", diff),
    "bare headers": lambda diff: HEADER.sub("@@", diff),
    "numbers off by 40": lambda diff: HEADER.sub(
        lambda found: f"@@ -{int(found[1]) + 40}{found[2]} +{int(found[3]) + 40}{found[4]} @@{found[5]}", diff),
    "headers cut off": lambda diff: HEADER.sub(r"@@ -\1\2 +\3\4", diff),
    "counts of one line": lambda diff: HEADER.sub(r"@@ -\1,1 +\3,1 @@\5", diff),
    "Windows line ends": lambda diff: diff.replace("\r\n", "\n").replace("\n", "\r\n"),
    "Unix line ends": lambda diff: diff.replace("\r\n", "\n"),
    "in a code block": lambda diff: f"Here is the change:\n\n```diff\n{diff}```\n\nIt does what you asked for.\n",
    "sent twice": lambda diff: diff + diff,
}


@pytest.mark.parametrize("damage", DAMAGE.values(), ids=DAMAGE)
def test_a_damaged_diff_comes_out_right_or_not_at_all(tmp_path, damage):
    refused = 0
    for number, case in enumerate(CASES):
        root = put(tmp_path / str(number), case)
        before = state(root)
        try:
            said = apply_to_dir(root, damage(case["patch"])).feedback()
        except PatchParseError as error:
            said = str(error)
        if files(root) != wanted(case):
            assert state(root) == before, (case["what"], case.get("context"), said)
            refused += 1
    assert refused <= 30


SOURCE = "import os\n\n\ndef load(path):\n    return open(path).read()\n\n\ndef save(path, text):\n    open(path, \"w\").write(text)\n"
NAMES = "--- a/a.py\n+++ b/a.py\n"


def test_a_heading_of_git_names_a_line_above_the_hunk():
    # The hunk begins in the blank lines after load() and changes save(), as git writes it.
    hunk = "\n \n def save(path, text):\n-    open(path, \"w\").write(text)\n+    open(path, \"a\").write(text)\n"
    for header in ("@@ @@ def load(path):", "@@ ... @@ def load(path):", "@@ -7 @@ def load(path):"):
        result = apply_to_text(SOURCE, NAMES + header + hunk)
        assert result.ok and 'open(path, "a")' in result.text, header
    wrong = apply_to_text(SOURCE, NAMES + "@@ @@ def save(path, text):\n-    return open(path).read()\n+    return None\n")
    assert wrong.hunks[0].reason is Reason.NOT_FOUND


def test_a_heading_of_git_is_no_place_for_new_lines():
    for header in ("@@ @@ def load(path):", "@@ ... @@ def load(path):", "@@ -5,0 +6 @@ def load(path):"):
        for added in ("+    path = str(path)\n", "\n+    path = str(path)\n"):
            result = apply_to_text(SOURCE, NAMES + header + "\n" + added)
            assert result.hunks[0].reason is Reason.NO_CONTEXT, (header, added)
    anchor = apply_to_text(SOURCE, NAMES + "@@ def load(path):\n+    path = str(path)\n")
    assert "def load(path):\n    path = str(path)\n    return" in anchor.text


def test_numbers_in_the_third_format_choose_between_equal_places():
    text = "a\nx = 1\n" + "b\n" * 30 + "x = 1\nc\n"
    body = "-x = 1\n+x = 2\n"
    found = apply_to_text(text, f"*** Begin Patch\n*** Update File: a.txt\n@@ -33,1 +33,1 @@\n{body}*** End Patch\n")
    assert found.hunks[0].line == 33 and found.hunks[0].claimed_line == 33
    assert apply_to_text(text, f"*** Begin Patch\n*** Update File: a.txt\n@@\n{body}*** End Patch\n").hunks[0].reason is Reason.AMBIGUOUS


def test_lines_that_diff_writes_between_two_files_belong_to_neither(tmp_path):
    for name in ("a.txt", "b.txt"):
        (tmp_path / name).write_bytes(b"one\n")
    change = "--- old/{0}\n+++ new/{0}\n@@ @@\n-one\n+two\n"
    between = ("diff -ruN old/b.txt new/b.txt\n", f"Index: b.txt\n{'=' * 67}\n", "Only in new: c.txt\ndiff -r old/b.txt new/b.txt\n")
    for lines in between:
        result = apply_to_dir(tmp_path, change.format("a.txt") + lines + change.format("b.txt"))
        assert result.ok and result.confidence == 1.0, result.feedback()
        assert (tmp_path / "a.txt").read_bytes() == (tmp_path / "b.txt").read_bytes() == b"two\n"
        result.undo()


def test_the_signature_of_a_mail_is_no_line_of_the_last_file(tmp_path):
    mail = "--- /dev/null\n+++ b/new.py\n@@ -0,0 +1 @@\n+x = 1\n--\n2.43.0\n"
    assert apply_to_dir(tmp_path, mail).ok
    assert (tmp_path / "new.py").read_bytes() == b"x = 1\n"


def test_an_added_line_ends_like_the_line_it_replaces():
    text = "one\r\ntwo\nthree\r\nfour\n"
    replaced = apply_to_text(text, "@@ @@\n one\n-two\n+2\n three\n")
    assert replaced.text == "one\r\n2\nthree\r\nfour\n"
    added = apply_to_text(text, "@@ @@\n three\n+3 and a half\n four\n")
    assert added.text == "one\r\ntwo\nthree\r\n3 and a half\r\nfour\n"


def test_a_change_of_nothing_says_what_it_would_need():
    result = apply_to_text("one\r\ntwo\r\n", "@@ @@\n one\n-two\n+two\n")
    assert result.status is Status.ALREADY_APPLIED
    assert "needs an undamaged diff" in result.feedback()


# ----------------------------------------------------------------- files that the patch makes

MADE = "--- /dev/null\n+++ b/{}\n@@ -0,0 +1,2 @@\n+def hello(name):\n+    return “hi ” + name\n"
CURLED = "--- a/a.md\n+++ b/a.md\n@@ -1 +1 @@\n-He said “yes”.\n+He said “no”.\n"


@pytest.fixture
def project(tmp_path):
    (tmp_path / "a.md").write_bytes(b'He said "yes".\n')
    return tmp_path


def test_the_language_of_a_made_file_proves_what_was_altered(project):
    result = apply_to_dir(project, MADE.format("hello.py"))
    assert (project / "hello.py").read_bytes() == b'def hello(name):\n    return "hi " + name\n'
    assert result.confidence == 0.98 and result.files[0].hunks[0].repairs == ("characters",)
    assert "plain characters restored in 1 line(s)" in result.feedback()
    again = apply_to_dir(project, MADE.format("hello.py"))
    assert again.files[0].status is Status.ALREADY_APPLIED


def test_without_a_proof_a_made_file_is_written_as_sent(project):
    result = apply_to_dir(project, MADE.format("hello.txt"))
    assert "“hi ”" in (project / "hello.txt").read_text(encoding="utf-8")
    assert result.confidence == 1.0 and "1 line(s) contain typographic quotes; they are written as sent" in result.feedback()
    valid = 'text = "He said “yes”"\n'
    apply_to_dir(project, f"--- /dev/null\n+++ b/b.py\n@@ -0,0 +1 @@\n+{valid}")
    assert (project / "b.py").read_text(encoding="utf-8") == valid


@pytest.mark.parametrize("order", [(MADE.format("hello.js"), CURLED), (CURLED, MADE.format("hello.js"))], ids=["first", "last"])
def test_another_change_of_the_patch_proves_it_for_a_made_file(project, order):
    result = apply_to_dir(project, "".join(order))
    assert result.ok and (project / "hello.js").read_bytes() == b'def hello(name):\n    return "hi " + name\n'
    assert (project / "a.md").read_bytes() == b'He said "no".\n'


def test_exact_mode_and_the_least_confidence_hold_for_made_files(project):
    assert apply_to_dir(project, MADE.format("one.py"), Options(mode="exact")).ok
    assert "“hi ”" in (project / "one.py").read_text(encoding="utf-8")
    result = apply_to_dir(project, MADE.format("two.py"), Options(min_confidence=0.99))
    assert result.files[0].reason is Reason.UNCERTAIN and not (project / "two.py").exists()
    assert "confidence is only 0.98" in result.feedback()


def test_one_more_space_on_every_line_is_left_out_when_something_proves_it(project):
    spaced = "--- /dev/null\n+++ b/{}\n@@ -0,0 +1,3 @@\n+ import os\n+\n+ print(os.sep)\n"
    result = apply_to_dir(project, spaced.format("a.py"))
    assert (project / "a.py").read_bytes() == b"import os\n\nprint(os.sep)\n"
    assert result.confidence == 0.95 and "left out one space at the start of each added line" in result.feedback()
    apply_to_dir(project, spaced.format("a.txt"))
    assert (project / "a.txt").read_bytes() == b" import os\n\n print(os.sep)\n"
    other = '--- a/a.md\n+++ b/a.md\n@@ -1 +1 @@\n- He said "yes".\n+ He said "no".\n'
    apply_to_dir(project, spaced.format("b.txt") + other)
    assert (project / "b.txt").read_bytes() == b"import os\n\nprint(os.sep)\n"
    assert (project / "a.md").read_bytes() == b'He said "no".\n'
    (project / "empty.py").write_bytes(b"")
    filled = apply_to_dir(project, "--- a/empty.py\n+++ b/empty.py\n@@ -0,0 +1,2 @@\n+ x = 1\n+ y = 2\n")
    assert (project / "empty.py").read_bytes() == b"x = 1\ny = 2\n" and filled.confidence == 0.95


@pytest.mark.skipif(WINDOWS, reason="git's names are those of the bytes, and the test writes them")
def test_the_name_that_git_gives_to_the_result_proves_a_repair(project):
    case = next(case for case in CASES if case["what"] == "git diff --no-prefix")
    root = put(project / "case", case)
    lines = [" " + line[1:] if line.startswith(" ") else line for line in case["patch"].split("\n")]
    damaged = HEADER.sub(r"@@ @@\5", "\n".join(lines)).replace("+x = 1", "+x\u00a0=\u00a01")
    result = apply_to_dir(root, damaged)
    assert files(root) == wanted(case) and result.confidence == 1.0
    made = next(file for file in result.files if file.kind == "add")
    assert made.hunks[0].repairs == ("characters",)

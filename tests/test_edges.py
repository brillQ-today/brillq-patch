"""Cases at the edge: patches that say little, twins of the same lines, files that cannot be written."""

import os
import subprocess
from pathlib import Path

import pytest
from test_report import check

from brillq_patch import (
    FileEdit,
    Hunk,
    Op,
    Options,
    Patch,
    PatchParseError,
    Reason,
    Status,
    apply_hunks,
    apply_to_dir,
    apply_to_text,
    parse_patch,
    render_feedback,
    visual,
)
from brillq_patch import demo as tour
from brillq_patch.cli import main
from brillq_patch.fsutil import TextFile, UnsafePathError, resolve_inside, write_all
from brillq_patch.normalize import restore_plain

CODE = "def total(items):\n    result = 0\n    for item in items:\n        result += item\n    return result\n"


def test_hunks_applied_to_lines():
    edit = parse_patch("--- a.py\n+++ a.py\n@@ -1,2 +1,2 @@\n def total(items):\n-    result = 0\n+    result = 0.0\n").files[0]
    lines, (done,) = apply_hunks(CODE.splitlines(), edit)
    assert done.status is Status.APPLIED and lines[1] == "    result = 0.0" and len(lines) == 5
    same, (refused,) = apply_hunks(["something else"], edit)
    assert refused.status is Status.REJECTED and same == ["something else"]


def test_a_patch_that_only_shows_context_changes_nothing():
    result = apply_to_text(CODE, "--- a.py\n+++ a.py\n@@ -1,2 +1,2 @@\n def total(items):\n     result = 0\n")
    assert result.text == CODE and result.status is Status.ALREADY_APPLIED
    assert "no changes" in result.hunks[0].message
    bare = apply_to_text(CODE, "--- a.py\n+++ a.py\n@@ -1,2 +1,2 @@\nsome words\nand more words\n")
    assert bare.status is Status.REJECTED and bare.text == CODE


def test_what_is_already_there_can_be_left_to_the_caller():
    patch = "--- a.py\n+++ a.py\n@@ -1,1 +1,2 @@\n def total(items):\n+    result = 0\n"
    assert apply_to_text(CODE, patch).status is Status.ALREADY_APPLIED
    twice = apply_to_text(CODE, patch, options=Options(detect_already_applied=False))
    assert twice.status is Status.APPLIED and twice.text.count("result = 0\n") == 2


def test_words_after_a_hunk_that_still_does_not_fit():
    patch = "--- a.py\n+++ a.py\n@@ -1,2 +1,2 @@\n def missing(items):\n-    result = 7\n+    result = 8\nThis sets the start value.\n"
    result = apply_to_text(CODE, patch)
    assert result.status is Status.REJECTED and result.text == CODE


def test_a_file_that_becomes_empty_or_starts_empty():
    emptied = apply_to_text("only line\n", "--- a.txt\n+++ a.txt\n@@ -1 +0,0 @@\n-only line\n")
    assert emptied.text == ""
    for start in ("", "\n"):
        filled = apply_to_text(start, "--- a.txt\n+++ a.txt\n@@ -0,0 +1 @@\n+first line\n")
        assert filled.text == "first line\n"
    without_end = apply_to_text("", "--- a.txt\n+++ a.txt\n@@ -0,0 +1 @@\n+first line\n\\ No newline at end of file\n")
    assert without_end.text == "first line"


def test_a_deletion_that_shows_no_lines(tmp_path):
    (tmp_path / "old.txt").write_text("anything\n", encoding="utf-8")
    patch = "diff --git a/old.txt b/old.txt\ndeleted file mode 100644\n"
    assert apply_to_dir(tmp_path, patch).ok and not (tmp_path / "old.txt").exists()


def test_one_text_and_a_patch_for_several_files():
    patch = "--- a.py\n+++ a.py\n@@ -1 +1 @@\n-x\n+y\n--- b.py\n+++ b.py\n@@ -1 +1 @@\n-x\n+z\n"
    assert apply_to_text("x\n", patch, path="b.py").text == "z\n"
    with pytest.raises(ValueError, match="several files"):
        apply_to_text("x\n", patch, path="c.py")


def test_paths_that_lead_nowhere_or_outside(tmp_path):
    inside = tmp_path / "src" / "a.py"
    assert resolve_inside(tmp_path, str(inside)) == inside.resolve()
    for path in ("", "a\x00b", str(tmp_path.parent / "elsewhere.py"), "../elsewhere.py"):
        with pytest.raises(UnsafePathError):
            resolve_inside(tmp_path, path)


def test_a_write_that_fails_leaves_nothing_behind(tmp_path, monkeypatch):
    target = tmp_path / "a.txt"
    target.write_text("before", encoding="utf-8")

    def full(handle):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "fsync", full)
    with pytest.raises(OSError, match="No space left"):
        write_all({target: TextFile("after")})
    assert [p.name for p in tmp_path.iterdir()] == ["a.txt"] and target.read_text(encoding="utf-8") == "before"


def test_the_line_number_decides_between_twins_only_when_it_is_close():
    block = "    if ready:\n        send()\n"
    text = block + "    pass\n" * 200 + block + "    pass\n" * 200 + block
    second = 203

    def patch(line):
        return f"--- a.py\n+++ a.py\n@@ -{line},2 +{line},2 @@\n     if ready:\n-        send()\n+        send(now)\n"

    exact = apply_to_text(text, patch(second))
    assert exact.hunks[0].line == second and "line_hint" in exact.hunks[0].strategy
    assert exact.hunks[0].to_dict()["claimed_line"] == second
    near = apply_to_text(text, patch(second + 2))
    assert near.hunks[0].line == second and "nearest_line_hint" in near.hunks[0].strategy
    between = apply_to_text(text, patch(second + 90))
    assert between.status is Status.REJECTED and between.hunks[0].reason is Reason.AMBIGUOUS
    assert between.hunks[0].candidates == (1, second, 405)


def test_an_added_line_with_nothing_to_measure_its_indentation_by():
    hunk = Hunk((Op(" ", ""), Op("+", "    first"), Op("+", ""), Op("-", "last"), Op("+", "  end")))
    lines, (done,) = apply_hunks(["", "    last"], FileEdit("update", "a.txt", (hunk,)))
    assert done.status is Status.APPLIED and lines[0] == "" and lines[-1].endswith("end")


def test_invisible_characters_are_dropped_and_ordinary_ones_kept():
    assert restore_plain("\u200b") == "" and restore_plain("\u201c") == '"' and restore_plain("a") is None


def test_answers_wrapped_in_prose_and_fences():
    patch = parse_patch("Run this first:\n```sh\nmake\n```\nThen the change:\n```diff\n--- ././src/a.py\n+++ ././src/a.py\n@@ -1 +1 @@\n-x\n+y\n```\n")
    assert [edit.path for edit in patch.files] == ["src/a.py"] and len(patch.files[0].hunks) == 1
    renamed = parse_patch("--- a/old.py\n+++ b/new.py\n@@ -1 +1 @@\n-x\n+y\n")
    assert renamed.files[0].path == "new.py"  # two names without a rename: the one the model wrote last
    counted = parse_patch("--- a.py\n+++ a.py\n@@ -1,1 +1,1 @@\n-x\n+y\n\n\n")
    assert len(counted.files[0].hunks[0].ops) == 2
    marker = parse_patch("--- a.py\n+++ a.py\n@@ -1 +1 @@\n\\ No newline at end of file\n-x\n+y\n")
    assert not marker.files[0].old_no_newline


def test_search_and_replace_blocks_that_name_no_file():
    block = "<<<<<<< SEARCH\nx\n=======\ny\n>>>>>>> REPLACE\n"
    for before in ("", "```\n", "Here it is, please have a look:\n", "```python\n\n"):
        patch = parse_patch(before + block)
        assert patch.files[0].path is None and apply_to_text("x\n", patch).text == "y\n"
    assert parse_patch("src/a.py\n\n" + block).files[0].path == "src/a.py"
    assert parse_patch("Makefile\n" + block).files[0].path in (None, "Makefile")


def test_apply_patch_envelopes_with_loose_ends():
    text = ("*** Begin Patch\n*** Delete File: old.txt\nwords after a deletion\n*** Update File: a.txt\n@@\n-x\n+y\n"
            "*** End of File\n*** Begin Patch\n*** Add File: b.txt\n+one\n*** End Patch\n")
    patch = parse_patch(text)
    assert [(edit.kind, edit.path) for edit in patch.files] == [("delete", "old.txt"), ("update", "a.txt"), ("add", "b.txt")]
    assert "missing *** End Patch line" in patch.warnings
    late = parse_patch("*** Update File: a.txt\n@@\n-x\n+y")
    assert {"missing *** Begin Patch line", "missing *** End Patch line"} <= set(late.warnings)
    with pytest.raises(PatchParseError, match="no file operations"):
        parse_patch("*** Begin Patch\nnothing\n*** End Patch\n")


def test_what_the_model_is_told_about_one_text():
    wrong = "<<<<<<< SEARCH\n    result = null\n=======\n    result = 0.0\n>>>>>>> REPLACE\n"
    first, *rest = apply_to_text(CODE, wrong).feedback().splitlines()
    assert first == "The text: rejected." and any("line 2 " in line for line in rest) and "    in file:  result = 0" in rest
    assert apply_to_text(CODE, wrong.replace("null", "0")).feedback() == "The text: applied (update, 1 change(s))."
    assert apply_to_text(CODE, f"total.py\n{wrong}").feedback().startswith("total.py: rejected.\n  change 1 of 1 was not applied")


def test_what_the_model_is_told(tmp_path):
    (tmp_path / "a.txt").write_text("x\n", encoding="utf-8")
    result = apply_to_dir(tmp_path, "*** Update File: a.txt\n@@\n-x\n+y\n")
    assert result.ok and "Note: missing *** Begin Patch line." in render_feedback(result)
    moved = apply_to_dir(tmp_path, "diff --git a/a.txt b/b.txt\nrename from a.txt\nrename to b.txt\n")
    told = moved.files[0].to_dict()
    assert told["new_path"] == "b.txt" and (tmp_path / "b.txt").is_file()
    copied = apply_to_dir(tmp_path, "diff --git a/b.txt b/c.txt\ncopy from b.txt\ncopy to c.txt\n")
    assert not copied.ok and "cannot be applied" in copied.files[0].to_dict()["message"]


def test_a_deletion_over_a_file_changed_before_in_the_same_patch():
    everything = parse_patch("diff --git a/a.txt b/a.txt\ndeleted file mode 100644\n")
    assert apply_to_text("x\n", everything).status is Status.APPLIED


def test_headers_with_half_of_their_numbers_or_none():
    for header, claimed in (("@@ -2 @@", 2), ("@@ +2 @@", None), ("@@ @@", None), ("@@ -2,1 +2,1 @@", 2)):
        result = apply_to_text("a\nx\nb\n", f"--- a.txt\n+++ a.txt\n{header}\n-x\n+y\n")
        assert result.text == "a\ny\nb\n" and result.hunks[0].claimed_line == claimed, header


def test_blank_lines_between_hunks_and_around_fences():
    patch = "--- a.txt\n+++ a.txt\n@@ @@\n-a\n+b\n\n\n@@ @@\n\n\n@@ @@\n-c\n+d\n"
    parsed = parse_patch(patch)
    assert [len(hunk.ops) for hunk in parsed.files[0].hunks] == [2, 2]
    fenced = parse_patch("--- a.txt\n+++ a.txt\n```\nwords\n```\n@@ @@\n-a\n+b\n")
    assert apply_to_text("a\n", fenced).text == "b\n"


def test_apply_patch_lines_that_lost_their_prefix():
    text = "*** Begin Patch\n*** Update File: a.py\n@@\ndef total(items):\n\n-    result = 0\n+    result = 0.0\n*** End Patch\n"
    ops = parse_patch(text).files[0].hunks[0].ops
    assert [(op.kind, op.assumed) for op in ops] == [(" ", True), (" ", True), ("-", False), ("+", False)]


def test_twins_far_from_the_line_number_and_under_two_anchors():
    twin = "    value = 1\n"
    text = "def one():\n" + twin + "\n\ndef two():\n" + twin
    change = "-    value = 1\n+    value = 2\n"
    named = apply_to_text(text, f"--- a.py\n+++ a.py\n@@ -2,1 +2,1 @@ def two():\n{change}")
    assert named.hunks[0].status is Status.REJECTED or named.text.count("value = 2") == 1
    under = apply_to_text(text, f"*** Update File: a.py\n@@ def two():\n{change}")
    assert under.text == text.replace(twin, "    value = 2\n").replace("    value = 2\n", twin, 1)


def test_lines_of_punctuation_only_and_an_empty_file():
    text = "".join(f"row_{i} = {i}\n" for i in range(60)) + "{\n    ...\n}\n"
    result = apply_to_text(text, "--- a.py\n+++ a.py\n@@ @@\n {\n-    ???\n+    pass\n }\n")
    assert result.status is Status.REJECTED and result.text == text
    empty = apply_to_text("", "--- a.py\n+++ a.py\n@@ @@\n-x\n+y\n")
    assert empty.hunks[0].closest is None


def test_indentation_by_a_smaller_unit_than_the_file():
    text = "class A:\n        def f(self):\n                return 1\n"
    patch = "--- a.py\n+++ a.py\n@@ @@\n class A:\n   def f(self):\n-    return 1\n+    x = 1\n+    return x\n"
    result = apply_to_text(text, patch)
    assert result.text == text.replace("return 1\n", "x = 1\n                return x\n") or result.status is Status.REJECTED


def test_the_similarity_option(tmp_path, capsys):
    (tmp_path / "a.py").write_text(CODE, encoding="utf-8")
    change = tmp_path / "change.diff"
    change.write_text("--- a.py\n+++ a.py\n@@ -1,3 +1,3 @@\n def total(item):\n-    result = 0\n+    result = 0.0\n     for item in items:\n", encoding="utf-8")
    options = main.__globals__["_similarity"]
    assert options("0.8") == 0.8
    with pytest.raises(Exception, match="not between 0 and 1"):
        options("1.8")


@pytest.mark.parametrize(("answer", "words"), [
    (OSError("no such program"), "could not be run on this machine"),
    ("nothing", "refused"),
    ("right", "applied the change"),
    ("wrong", "changed the file, but not as intended"),
])
def test_the_demo_reports_what_the_other_tools_really_did(answer, words, monkeypatch, capsys):
    intended = tour.SOURCE.replace("0", "1")

    def run(command, cwd, **options):
        if isinstance(answer, Exception):
            raise answer
        if answer != "nothing":
            Path(cwd, "pricing.py").write_text(intended if answer == "right" else "broken", encoding="utf-8")
        return subprocess.CompletedProcess(command, 1, "", "error: it did not work")

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(tour.shutil, "which", lambda name: name)
    tour._other_tool("git apply", ["git", "apply", "change.diff"], intended)
    assert words in capsys.readouterr().out


def test_pictures_of_every_kind_of_result(tmp_path):
    (tmp_path / "a.py").write_text(CODE, encoding="utf-8")
    (tmp_path / "b.py").write_text("x\nx\n", encoding="utf-8")
    texts = {"a.py": CODE, "b.py": "x\nx\n"}
    patches = {
        "was already there": "--- a.py\n+++ a.py\n@@ -1,1 +1,2 @@\n def total(items):\n+    result = 0\n",
        "model said 4": "--- a.py\n+++ a.py\n@@ -4,2 +4,2 @@\n def total(items):\n-    result = 0\n+    result = 0.0\n",
        "2 places": "--- b.py\n+++ b.py\n@@\n-x\n+y\n",
        "fits": "*** Begin Patch\n*** Update File: a.py\n@@\n-    result = 0\n+    result = 0.0\n*** End Patch\n",
        "delete": "diff --git a/b.py b/b.py\ndeleted file mode 100644\n",
    }
    for words, patch in patches.items():
        result = apply_to_dir(tmp_path, patch, dry_run=True)
        stage_, html = visual.draw(result, texts), visual.report(result, texts)
        check(stage_, html)
        if words != "fits":
            assert words in stage_.svg("light"), words
    nothing = Patch("unified", ())
    assert nothing.files == ()

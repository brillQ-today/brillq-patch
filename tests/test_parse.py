import pytest

from brillq_patch import PatchParseError, detect_format, parse_patch


def test_detects_formats():
    assert detect_format("--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\n+b\n") == "unified"
    assert detect_format("@@\n-a\n+b\n") == "unified"
    assert detect_format("x.py\n<<<<<<< SEARCH\na\n=======\nb\n>>>>>>> REPLACE\n") == "search_replace"
    assert detect_format("*** Begin Patch\n*** Delete File: x\n*** End Patch\n") == "apply_patch"
    with pytest.raises(PatchParseError):
        detect_format("just some prose")


def test_unified_paths_counts_and_section():
    patch = parse_patch(
        "--- a/src/app.py\t2024-01-01 10:00:00\n+++ b/src/app.py\n"
        "@@ -10,3 +10,4 @@ def main():\n ctx\n-old\n+new\n+more\n"
    )
    edit = patch.files[0]
    assert edit.path == "src/app.py"
    hunk = edit.hunks[0]
    assert hunk.old_start == 10
    assert hunk.header == "def main():"
    assert hunk.before == ("ctx", "old")
    assert hunk.after == ("ctx", "new", "more")


def test_unified_fences_and_prose_are_ignored():
    text = (
        "Sure, here is the change.\n\n```diff\n--- a/x.py\n+++ b/x.py\n@@ -1,2 +1,2 @@\n"
        " keep\n-old\n+new\n```\n\n- this bullet explains the change\n- so does this one\n"
    )
    edit = parse_patch(text).files[0]
    assert [op.kind for op in edit.hunks[0].ops] == [" ", "-", "+"]


def test_trailing_lines_beyond_header_counts_are_dropped():
    text = "--- a/x\n+++ b/x\n@@ -1,2 +1,2 @@\n keep\n-old\n+new\nThanks, let me know!\n"
    patch = parse_patch(text)
    assert len(patch.files[0].hunks[0].ops) == 3
    assert patch.warnings


def test_removed_sql_comment_is_not_a_file_header():
    text = "--- a/q.sql\n+++ b/q.sql\n@@ -1,3 +1,2 @@\n select 1;\n--- old comment\n select 2;\n"
    hunk = parse_patch(text).files[0].hunks[0]
    assert hunk.before == ("select 1;", "-- old comment", "select 2;")
    assert hunk.after == ("select 1;", "select 2;")


def test_context_lines_without_space_are_assumed():
    hunk = parse_patch("@@ -1,4 +1,4 @@\nfirst\n-old\n+new\n\nlast\n").files[0].hunks[0]
    assert hunk.ops[0].assumed and hunk.ops[0].text == "first"
    assert hunk.before == ("first", "old", "", "last")


def test_git_metadata_new_deleted_and_renamed_files():
    text = (
        "diff --git a/new.txt b/new.txt\nnew file mode 100644\nindex 0000000..e69de29\n"
        "--- /dev/null\n+++ b/new.txt\n@@ -0,0 +1 @@\n+hi\n"
        "diff --git a/gone.txt b/gone.txt\ndeleted file mode 100644\n--- a/gone.txt\n+++ /dev/null\n"
        "@@ -1 +0,0 @@\n-bye\n"
        "diff --git a/old.txt b/moved.txt\nsimilarity index 100%\nrename from old.txt\nrename to moved.txt\n"
    )
    files = parse_patch(text).files
    assert [(f.kind, f.path, f.new_path) for f in files] == [
        ("add", "new.txt", None),
        ("delete", "gone.txt", None),
        ("update", "old.txt", "moved.txt"),
    ]


def test_no_newline_markers():
    text = "--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\n\\ No newline at end of file\n+a\n"
    edit = parse_patch(text).files[0]
    assert edit.old_no_newline and not edit.new_no_newline


def test_crlf_patch_text():
    hunk = parse_patch("@@ -1,2 +1,2 @@\r\n keep\r\n-old\r\n+new\r\n").files[0].hunks[0]
    assert hunk.before == ("keep", "old")


def test_search_replace_paths_and_grouping():
    text = (
        "Edit `src/a.py`:\n\nsrc/a.py\n```python\n<<<<<<< SEARCH\nx = 1\n=======\nx = 2\n>>>>>>> REPLACE\n```\n\n"
        "**src/b.py**\n```\n<<<<<<< SEARCH\ny\n=======\nz\n>>>>>>> REPLACE\n```\n"
        "```\n<<<<<<< SEARCH\nz\n=======\nw\n>>>>>>> REPLACE\n```\n"
    )
    files = parse_patch(text).files
    assert [(f.path, len(f.hunks), f.sequential) for f in files] == [
        ("src/a.py", 1, True),
        ("src/b.py", 2, True),
    ]


def test_search_replace_unclosed_block_is_an_error():
    with pytest.raises(PatchParseError):
        parse_patch("a.py\n<<<<<<< SEARCH\nx\n=======\ny\n")


def test_apply_patch_format():
    text = (
        "*** Begin Patch\n*** Add File: docs/new.md\n+# Title\n+text\n"
        "*** Update File: src/app.py\n*** Move to: src/main.py\n@@ class App\n@@     def run(self):\n"
        "-        return 1\n+        return 2\n*** End of File\n*** Delete File: old.py\n*** End Patch\n"
    )
    files = parse_patch(text).files
    assert [(f.kind, f.path, f.new_path) for f in files] == [
        ("add", "docs/new.md", None),
        ("update", "src/app.py", "src/main.py"),
        ("delete", "old.py", None),
    ]
    hunk = files[1].hunks[0]
    assert hunk.anchors == ("class App", "def run(self):")
    assert hunk.at_eof


def test_first_edit_decides_the_format_not_what_it_contains():
    block = " src/app.py\n <<<<<<< SEARCH\n a\n =======\n b\n >>>>>>> REPLACE\n"
    assert detect_format("--- a/README.md\n+++ b/README.md\n@@ -1,7 +1,7 @@\n" + block + "-End\n+Finish\n") == "unified"
    inner = "*** Begin Patch\n*** Delete File: x\n*** End Patch\n"
    text = f"doc.md\n<<<<<<< SEARCH\n{inner}=======\ny\n>>>>>>> REPLACE\n"
    assert detect_format(text) == "search_replace"


def test_byte_order_mark_before_the_patch():
    assert parse_patch("\ufeff--- a/x\n+++ b/x\n@@\n-a\n+b\n").files[0].path == "x"


def test_every_begin_patch_block_is_read():
    one = "*** Begin Patch\n*** Update File: {0}\n@@\n-1\n+2\n"
    end = "*** End Patch\n"
    patch = parse_patch(one.format("a") + end + "text\n" + one.format("b") + one.format("c") + end)
    assert [edit.path for edit in patch.files] == ["a", "b", "c"]
    assert patch.warnings == ("missing *** End Patch line",)
    bare = parse_patch("*** Update File: a\n@@\n-1\n+2\n")
    assert bare.warnings == ("missing *** Begin Patch line", "missing *** End Patch line")


def test_text_after_an_unclosed_added_file_is_not_content():
    patch = parse_patch("```\n*** Begin Patch\n*** Add File: x\n+hi\n\n+there\n```\nThat is all.\n")
    assert patch.files[0].hunks[0].after == ("hi", "", "there")
    closed = parse_patch("*** Begin Patch\n*** Add File: x\n+hi\nplain\n\n*** End Patch\n")
    assert closed.files[0].hunks[0].after == ("hi", "plain")
    without = parse_patch("*** Begin Patch\n*** Add File: x\nhi\nplain\n*** End Patch\n")
    assert without.files[0].hunks[0].after == ("hi", "plain")


def test_last_fenced_block_may_be_unclosed():
    block = "```diff\n--- a/{0}\n+++ b/{0}\n@@ -1 +1 @@\n-1\n+2\n"
    patch = parse_patch(block.format("a") + "```\ntext\n" + block.format("b"))
    assert [edit.path for edit in patch.files] == ["a", "b"]


def test_fenced_block_without_header_takes_the_file_named_above_it():
    first = "```diff\n--- a/src/a.py\n+++ b/src/a.py\n@@\n-1\n+2\n```\n"
    second = "```diff\n@@\n-3\n+4\n```\n"
    assert [e.path for e in parse_patch(first + "**src/b.py**\n" + second).files] == ["src/a.py", "src/b.py"]
    named = "The same is needed in src/b.py and it goes there:\n"
    assert [e.path for e in parse_patch(first + named + second).files] == ["src/a.py", None]
    more = parse_patch(first + "And a second place:\n" + second)
    assert [len(e.hunks) for e in more.files] == [2]


def test_signature_of_a_mailed_patch_is_not_a_removal():
    text = "--- a/x\n+++ b/x\n@@ -1,2 +1,2 @@\n a\n-b\n+B\n-- \n2.43.0\n\n"
    assert parse_patch(text).files[0].hunks[0].before == ("a", "b")
    miscounted = text.replace("-1,2 +1,2", "-1,3 +1,3")
    assert parse_patch(miscounted).files[0].hunks[0].before == ("a", "b")
    assert parse_patch(miscounted.replace("2.43.0\n\n", " c\n")).files[0].hunks[0].before == ("a", "b", "- ", "c")


def test_combined_diff_is_refused():
    with pytest.raises(PatchParseError, match="Combined"):
        parse_patch("diff --cc x\n--- a/x\n+++ b/x\n@@@ -1,2 -1,2 +1,2 @@@\n  a\n- old\n++new\n")


def test_edits_without_changes_are_kept_as_problems():
    cut = parse_patch("--- a/x\n+++ b/x\n@@\n-a\n+b\n--- a/y\n+++ b/y\n")
    assert cut.files[1].problem is not None
    empty = parse_patch("*** Begin Patch\n*** Update File: x\n*** End Patch\n")
    assert empty.files[0].problem is not None
    with pytest.raises(PatchParseError, match="no hunks"):
        parse_patch("--- a/x\n+++ b/x\n")
    with pytest.raises(PatchParseError, match="no file operations"):
        parse_patch("*** Begin Patch\n*** End Patch\n")


def test_file_modes_and_foreign_binary_lines_are_reported():
    text = (
        "Binary files a/i.png and b/i.png differ\n"
        "diff --git a/run me b/run me\nold mode 100644\nnew mode 100755\n"
        "diff --git a/x b/x\n--- a/x\n+++ b/x\n@@ -1 +1 @@\n-1\n+2\n"
    )
    patch = parse_patch(text)
    assert [(edit.path, edit.executable) for edit in patch.files] == [("run me", True), ("x", None)]
    assert patch.warnings == ("not applied: Binary files a/i.png and b/i.png differ",)


def test_rename_with_spaces_in_the_names():
    text = "diff --git a/old name b/a new name\nsimilarity index 100%\nrename from old name\nrename to a new name\n"
    edit = parse_patch(text).files[0]
    assert (edit.path, edit.new_path) == ("old name", "a new name")


def search_replace(search: str, replace: str, above: str = "r.md\n", width: int = 7) -> str:
    return f"{above}{'<' * width} SEARCH\n{search}{'=' * width}\n{replace}{'>' * width} REPLACE\n"


def test_underlined_heading_is_not_the_divider():
    hunk = parse_patch(search_replace("Title\n=====\nold\n", "Title\n=====\nnew\n")).files[0].hunks[0]
    assert hunk.before == ("Title", "=====", "old") and hunk.after == ("Title", "=====", "new")
    longer = parse_patch(search_replace("Changes\n=======\n", "News\n=======\n", width=9)).files[0].hunks[0]
    assert longer.before == ("Changes", "=======")
    with pytest.raises(PatchParseError, match="longer markers"):
        parse_patch(search_replace("Changes\nold\n", "Changes\n=======\nnew\n"))
    uneven = parse_patch("r.md\n<<<<<<< SEARCH\na\n=====\nb\n>>>>>>> REPLACE\n").files[0].hunks[0]
    assert uneven.before == ("a",)


@pytest.mark.parametrize("text", [
    "a.py\n<<<<<<< SEARCH\nx\n>>>>>>> REPLACE\n",
    "a.py\n<<<<<<< SEARCH\nx\n=======\ny\n<<<<<<< SEARCH\nz\n=======\nw\n>>>>>>> REPLACE\n",
])
def test_broken_search_replace_blocks_are_errors(text):
    with pytest.raises(PatchParseError):
        parse_patch(text)


@pytest.mark.parametrize(("above", "path"), [
    ("Create docs/new.md:\n", "docs/new.md"),
    ("Then edit the file `src/my_app.py` like this, as we discussed:\n", "src/my_app.py"),
    ("```python src/app.py\n", "src/app.py"),
    ("```python:src/app.py\n", "src/app.py"),
    ("My Notes.txt\n", "My Notes.txt"),
    ("```{.python}\n", None),
    ("Here is the change you asked me for:\n", None),
])
def test_file_name_above_a_search_block(above, path):
    assert parse_patch(search_replace("a\n", "b\n", above)).files[0].path == path


def test_file_name_is_inherited_only_when_the_text_names_no_other():
    first = search_replace("a\n", "b\n", "src/a.py\n")
    plain = parse_patch(first + search_replace("c\n", "d\n", "Use os.path in the second place too:\n"))
    assert [(e.path, len(e.hunks)) for e in plain.files] == [("src/a.py", 2)]
    other = parse_patch(first + search_replace("c\n", "d\n", "And the same in src/b.py, which needs it too:\n"))
    assert [e.path for e in other.files] == ["src/a.py", None]


def test_only_the_time_of_a_file_that_does_not_exist_makes_or_deletes_one():
    diff = "--- old/a.py\t{}\n+++ new/a.py\t{}\n@@ @@\n"
    never, once, wrong = "1970-01-01 00:00:00.000000000 +0000", "2026-01-01 10:00:00.000000000 +0100", "2026-31-31 10:00:00 +0000"
    kinds = {(once, once): "update", (wrong, once): "update", (never, once): "add", (once, never): "delete"}
    for (old, new), kind in kinds.items():
        lines = {"update": "-x\n+y\n", "add": "+y\n", "delete": "-x\n"}[kind]
        assert [edit.kind for edit in parse_patch(diff.format(old, new) + lines).files] == [kind], (old, new)


def test_blocks_of_code_around_a_damaged_diff():
    diff = "--- a/a.py\n+++ b/a.py\n@@ @@\n-x\n+y\n"
    for text in (f"It was:\n```\nold\n```\nIt is:\n```diff\n{diff}", f"```diff\n{diff}", f"{diff}```\n"):
        edit = parse_patch(text).files[0]
        assert (edit.hunks[0].before, edit.hunks[0].after) == (("x",), ("y",)), text


def test_binary_files_next_to_a_damaged_diff():
    diff = "--- a/a.py\n+++ b/a.py\n@@ @@\n-x\n+y\n"
    line = "Binary files a/x.png and b/x.png differ\n"
    plain = parse_patch(line + diff)
    assert [edit.path for edit in plain.files] == ["a.py"] and plain.warnings == (f"not applied: {line.strip()}",)
    by_git = parse_patch(f"diff --git a/x.png b/x.png\nindex 1..2 100644\n{line}diff --git a/a.py b/a.py\n{diff}")
    assert [(edit.path, edit.problem and edit.problem[0].value) for edit in by_git.files] == [("x.png", "unsupported"), ("a.py", None)]


def test_an_unfinished_search_block_is_an_error():
    with pytest.raises(PatchParseError, match="has no ======= divider"):
        parse_patch("a.py\n<<<<<<< SEARCH\n")

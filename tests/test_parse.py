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

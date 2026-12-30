"""Writing to a project: all or nothing, inside the root, byte for byte outside the change."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from brillq_patch import Reason, Status, apply_to_dir, apply_to_text, fsutil

needs_symlinks = pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")

CHANGE_A = "--- a/a.txt\n+++ b/a.txt\n@@ -1 +1 @@\n-one\n+ONE\n"


def add(path: str) -> str:
    return f"--- /dev/null\n+++ b/{path}\n@@ -0,0 +1 @@\n+x\n"


def content(root: Path) -> dict[str, bytes]:
    """Every file below ``root``, so that leftovers of a failed write show up as well."""
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


@pytest.fixture
def root(tmp_path):
    (tmp_path / "a.txt").write_bytes(b"one\n")
    (tmp_path / "b.txt").write_bytes(b"two\n")
    (tmp_path / "folder").mkdir()
    (tmp_path / "folder" / "c.txt").write_bytes(b"three\n")
    return tmp_path


@pytest.mark.parametrize("path", ["folder", "b.txt/new.txt", "n\n+++ b/n/m"])
def test_impossible_place_for_a_file_leaves_everything_unwritten(root, path):
    before = content(root)
    patch = CHANGE_A + (add("n") + add("n/m") if path.startswith("n") else add(path))
    result = apply_to_dir(root, patch)
    assert result.files[-1].reason is Reason.FILE_EXISTS and not result.written
    assert content(root) == before
    assert "a.txt: fits, not written" in result.feedback()


def test_folder_for_a_planned_file_is_an_obstacle_too(root):
    assert apply_to_dir(root, add("n/m") + add("n")).files[1].reason is Reason.FILE_EXISTS


@pytest.mark.parametrize("failing", [1, 2, 3])
def test_error_while_writing_puts_the_originals_back(root, monkeypatch, failing):
    before = content(root)
    if sys.platform != "win32":
        (root / "a.txt").chmod(0o640)
    calls = []
    real = os.replace

    def replace(src, dst):
        calls.append(dst)
        if len(calls) == failing:
            raise OSError(28, "No space left on device", str(dst))
        return real(src, dst)

    monkeypatch.setattr(fsutil.os, "replace", replace)
    patch = CHANGE_A + "--- a/b.txt\n+++ /dev/null\n@@ -1 +0,0 @@\n-two\n" + add("deep/er/new.txt")
    with pytest.raises(OSError, match="No space"):
        apply_to_dir(root, patch)
    assert content(root) == before
    assert not (root / "deep").exists()
    if sys.platform != "win32":
        assert (root / "a.txt").stat().st_mode & 0o777 == 0o640


def test_error_while_preparing_leaves_no_trace(root):
    before = content(root)
    with pytest.raises(UnicodeEncodeError):
        apply_to_dir(root, CHANGE_A.replace("+ONE", "+\ud800"))
    assert content(root) == before


def test_deletion_together_with_a_change(root):
    result = apply_to_dir(root, CHANGE_A + "--- a/b.txt\n+++ /dev/null\n@@ -1 +0,0 @@\n-two\n")
    assert result.ok
    assert content(root) == {"a.txt": b"ONE\n", "folder/c.txt": b"three\n"}


def test_partial_keeps_a_file_whose_move_target_was_rejected(root):
    patch = (
        "*** Begin Patch\n*** Update File: a.txt\n*** Move to: new.txt\n@@\n-one\n+ONE\n"
        "*** Update File: new.txt\n@@\n-missing_line\n+y\n"
        "*** Update File: b.txt\n@@\n-two\n+TWO\n*** End Patch\n"
    )
    result = apply_to_dir(root, patch, partial=True)
    assert [item.status for item in result.files] == [Status.REJECTED, Status.REJECTED, Status.APPLIED]
    assert content(root) == {"a.txt": b"one\n", "b.txt": b"TWO\n", "folder/c.txt": b"three\n"}
    assert "not written, because another change" in result.feedback()
    assert "the others were written" in result.feedback()


def test_missing_project_directory_is_not_created(tmp_path):
    with pytest.raises(FileNotFoundError):
        apply_to_dir(tmp_path / "typo", add("x"))
    assert not list(tmp_path.iterdir())
    (tmp_path / "file").write_text("x", encoding="utf-8")
    with pytest.raises(NotADirectoryError):
        apply_to_dir(tmp_path / "file", add("x"))


# ----------------------------------------------------------------- paths


@pytest.mark.parametrize("path", [".GIT/hooks/x", ".git./config", ".git /config", "sub/.Git/x",
                                  ".git::$INDEX_ALLOCATION/x", "GIT~1/config", ".git"])
def test_other_spellings_of_the_git_directory_are_refused(root, path):
    result = apply_to_dir(root, f"*** Begin Patch\n*** Add File: {path}\n+x\n*** End Patch\n")
    assert result.files[0].reason is Reason.UNSAFE_PATH


def test_names_that_only_start_like_the_git_directory_are_fine(root):
    assert apply_to_dir(root, add(".gitignore") + add(".github/x.yml")).ok


@needs_symlinks
def test_link_into_the_git_directory_is_refused(root):
    (root / ".git").mkdir()
    (root / ".git" / "config").write_bytes(b"one\n")
    (root / "link").symlink_to(".git")
    result = apply_to_dir(root, CHANGE_A.replace("a.txt", "link/config"))
    assert result.files[0].reason is Reason.UNSAFE_PATH


@needs_symlinks
def test_file_reached_under_two_names_gets_both_changes(root):
    (root / "a.txt").write_bytes(b"one\nmid\nend\n")
    (root / "alias.txt").symlink_to("a.txt")
    (root / "dir").symlink_to("folder", target_is_directory=True)
    patch = (
        "--- a/a.txt\n+++ b/a.txt\n@@\n-one\n+ONE\n mid\n"
        "--- a/alias.txt\n+++ b/alias.txt\n@@\n mid\n-end\n+END\n"
        "--- a/dir/c.txt\n+++ b/dir/c.txt\n@@\n-three\n+THREE\n"
    )
    assert apply_to_dir(root, patch).ok
    assert (root / "a.txt").read_bytes() == b"ONE\nmid\nEND\n"
    assert (root / "alias.txt").is_symlink() and (root / "dir").is_symlink()
    assert (root / "folder" / "c.txt").read_bytes() == b"THREE\n"


@needs_symlinks
def test_deleting_a_link_keeps_the_file_behind_it(root):
    (root / "alias.txt").symlink_to("a.txt")
    (root / "broken").symlink_to("nowhere")
    patch = "*** Begin Patch\n*** Delete File: alias.txt\n*** Delete File: broken\n*** End Patch\n"
    assert apply_to_dir(root, patch).ok
    assert not (root / "alias.txt").is_symlink() and not (root / "broken").is_symlink()
    assert (root / "a.txt").read_bytes() == b"one\n"


def test_path_with_escapes_as_git_quotes_it(root):
    patch = (
        'diff --git "a/za\\305\\274 \\"x\\".txt" "b/za\\305\\274 \\"x\\".txt"\nnew file mode 100644\n'
        '--- /dev/null\n+++ "b/za\\305\\274 \\"x\\".txt"\n@@ -0,0 +1 @@\n+hi\n'
    )
    assert apply_to_dir(root, patch, dry_run=True).files[0].path == 'zaż "x".txt'


def test_update_with_a_place_in_it_does_not_create_a_missing_file(root):
    for hunk in ("@@ -10,0 +11 @@ def f():\n+    y\n", "@@ def f():\n+    y\n"):
        result = apply_to_dir(root, "--- a/typo.py\n+++ b/typo.py\n" + hunk)
        assert result.files[0].reason is Reason.FILE_MISSING


# ----------------------------------------------------------------- contents


def test_binary_files_are_refused(root):
    (root / "nul.bin").write_bytes(b"\x00\x01\none\n")
    (root / "bad.bin").write_bytes(b"\xff\xfe")
    for name in ("nul.bin", "bad.bin"):
        for patch in (CHANGE_A.replace("a.txt", name), add(name),
                      f"--- a/{name}\n+++ /dev/null\n@@ -1 +0,0 @@\n-text\n"):
            assert apply_to_dir(root, patch).files[0].reason is Reason.DECODE_ERROR


def test_deletion_needs_the_whole_content(root):
    for hunk in ("@@ -1 +0,0 @@\n-other\n", "@@\n-two\n+rest\n"):
        patch = "--- a/b.txt\n+++ /dev/null\n" + hunk
        assert apply_to_dir(root, patch).files[0].reason is Reason.CONTENT_MISMATCH
        assert apply_to_text("two\n", patch).reason is Reason.CONTENT_MISMATCH
    patch = "*** Begin Patch\n*** Delete File: folder\n*** End Patch\n"
    assert apply_to_dir(root, patch).files[0].reason is Reason.FILE_MISSING


@pytest.mark.parametrize(
    ("text", "patch", "expected"),
    [
        ("a\r\nb\r\nc\nd\n\r\n", "@@\n a\n-b\n+B\n", "a\r\nB\r\nc\nd\n\r\n"),
        ("a\r\nb\r\nc\nd\r\n", "@@\n a\n-b\n+B\n", "a\r\nB\r\nc\nd\r\n"),
        ("a\r\nb\nc\r\nd", "@@\n c\n d\n+e\n", "a\r\nb\nc\r\nd\r\ne"),
        ("a\nb\r\nc\nd", "@@\n c\n d\n+e\n", "a\nb\r\nc\nd\ne"),
        ("a\r\nb\r\nc", "@@\n b\n c\n+d\n", "a\r\nb\r\nc\r\nd"),
        ("\ufeffimport os\nx\n", "@@\n-import os\n+import sys\n x\n", "\ufeffimport sys\nx\n"),
        ("a\x0cb\u2028c\n\x85d\n", "@@\n-\x85d\n+e\n", "a\x0cb\u2028c\ne\n"),
    ],
)
def test_untouched_bytes_stay_as_they_are(tmp_path, text, patch, expected):
    assert apply_to_text(text, patch).text == expected
    path = tmp_path / "f"
    path.write_bytes(text.encode())
    assert apply_to_dir(tmp_path, patch, default_path="f").written
    assert path.read_bytes() == expected.encode()


MARK = "\\ No newline at end of file\n"


@pytest.mark.parametrize(
    ("text", "hunk", "expected"),
    [
        ("a", f"-a\n{MARK}+a\n", "a\n"),
        ("a\n", f"-a\n+a\n{MARK}", "a"),
        ("a", f"-a\n{MARK}+b\n{MARK}", "b"),
        ("a\n", f"-a\n{MARK}+b\n{MARK}", "b\n"),
        ("a\nb\nc\n", f" a\n-b\n+B\n{MARK}", "a\nB\nc\n"),
        ("a\n", "-a\n", ""),
    ],
)
def test_marker_for_a_missing_final_newline(tmp_path, text, hunk, expected):
    patch = "--- a/f\n+++ b/f\n@@\n" + hunk
    (tmp_path / "f").write_bytes(text.encode())
    assert apply_to_dir(tmp_path, patch).written
    assert (tmp_path / "f").read_bytes() == expected.encode()
    if expected:
        assert apply_to_text(expected, patch).text == expected


# ----------------------------------------------------------------- moves and other git headers


def test_repeated_move_is_already_applied(root):
    patch = (
        "diff --git a/a.txt b/z.txt\nsimilarity index 50%\nrename from a.txt\nrename to z.txt\n"
        "--- a/a.txt\n+++ b/z.txt\n@@ -1 +1 @@\n-one\n+ONE\n"
    )
    assert apply_to_dir(root, patch).written
    again = apply_to_dir(root, patch)
    assert again.files[0].status is Status.ALREADY_APPLIED and not again.written
    (root / "z.txt").write_bytes(b"other\n")
    assert apply_to_dir(root, patch).files[0].reason is Reason.FILE_MISSING


@pytest.mark.parametrize(("target", "reason"), [("b.txt", Reason.FILE_EXISTS), ("folder", Reason.FILE_EXISTS),
                                                ("../x", Reason.UNSAFE_PATH)])
def test_move_to_an_impossible_place(root, target, reason):
    patch = f"*** Begin Patch\n*** Update File: a.txt\n*** Move to: {target}\n@@\n-one\n+ONE\n*** End Patch\n"
    assert apply_to_dir(root, patch).files[0].reason is reason


def test_copies_and_binary_changes_are_rejected_not_skipped(root):
    copy = (
        "diff --git a/a.txt b/n.txt\nsimilarity index 90%\ncopy from a.txt\ncopy to n.txt\n"
        "--- a/a.txt\n+++ b/n.txt\n@@ -1 +1 @@\n-one\n+ONE\n"
    )
    binary = "diff --git a/i.png b/i.png\nindex 1..2 100644\nBinary files a/i.png and b/i.png differ\n"
    before = content(root)
    for patch in (copy, binary + "diff --git a/a.txt b/a.txt\n" + CHANGE_A):
        assert apply_to_dir(root, patch).files[0].reason is Reason.UNSUPPORTED
    assert apply_to_text("one\n", copy).reason is Reason.UNSUPPORTED
    assert content(root) == before


def test_check_does_not_claim_to_have_applied_anything(root):
    text = apply_to_dir(root, CHANGE_A, dry_run=True).feedback()
    assert text.startswith("Every change fits. Nothing was written")
    assert "a.txt: fits, not written (update, 1 change(s))." in text


def test_one_text_in_memory():
    new = "--- /dev/null\n+++ b/n\n@@ -0,0 +1,2 @@\n+a\n+b\n"
    assert apply_to_text("", new).text == "a\nb\n"
    present = apply_to_text("a\r\nb", new)
    assert (present.status, present.text) == (Status.ALREADY_APPLIED, "a\r\nb")
    assert apply_to_text("other\n", new).reason is Reason.FILE_EXISTS
    gone = apply_to_text("two\n", "--- a/b\n+++ /dev/null\n@@ -1 +0,0 @@\n-two\n")
    assert (gone.status, gone.text) == (Status.APPLIED, "")


def test_all_sections_for_one_file_are_applied_in_memory():
    section = "--- a/x\n+++ b/x\n@@\n-{}\n+{}\n"
    both = section.format("a", "A") + section.format("c", "C")
    for path in ("x", None):
        result = apply_to_text("a\nb\nc\n", both, path=path)
        assert result.text == "A\nb\nC\n"
        assert [hunk.index for hunk in result.hunks] == [1, 2]
    failed = apply_to_text("a\nb\n", both, path="x")
    assert (failed.status, failed.text) == (Status.REJECTED, "a\nb\n")
    with pytest.raises(ValueError, match="several files"):
        apply_to_text("a\n", both + section.replace("/x", "/y").format("a", "A"))

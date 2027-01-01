import json
import os
import stat
import sys

import pytest

from brillq_patch import Reason, Status, apply_to_dir
from brillq_patch.cli import main


@pytest.fixture
def project(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("def main():\n    return 1\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("# Demo\n", encoding="utf-8")
    return tmp_path


def test_multi_file_patch_is_written(project):
    patch = (
        "--- a/src/app.py\n+++ b/src/app.py\n@@ -1,2 +1,2 @@\n def main():\n-    return 1\n+    return 2\n"
        "--- /dev/null\n+++ b/docs/guide.md\n@@ -0,0 +1,2 @@\n+# Guide\n+Read me.\n"
    )
    result = apply_to_dir(project, patch)
    assert result.ok and result.written
    assert (project / "src" / "app.py").read_text(encoding="utf-8") == "def main():\n    return 2\n"
    assert (project / "docs" / "guide.md").read_text(encoding="utf-8") == "# Guide\nRead me.\n"


def test_nothing_is_written_when_one_file_fails(project):
    patch = (
        "--- a/src/app.py\n+++ b/src/app.py\n@@\n def main():\n-    return 1\n+    return 2\n"
        "--- a/README.md\n+++ b/README.md\n@@\n-# Missing heading\n+# New\n"
    )
    result = apply_to_dir(project, patch)
    assert not result.ok and not result.written
    assert (project / "src" / "app.py").read_text(encoding="utf-8") == "def main():\n    return 1\n"
    assert "No file was changed" in result.feedback()


def test_partial_writes_successful_files(project):
    patch = (
        "--- a/src/app.py\n+++ b/src/app.py\n@@\n def main():\n-    return 1\n+    return 2\n"
        "--- a/README.md\n+++ b/README.md\n@@\n-# Missing heading\n+# New\n"
    )
    result = apply_to_dir(project, patch, partial=True)
    assert result.written and not result.ok
    assert (project / "src" / "app.py").read_text(encoding="utf-8").endswith("return 2\n")
    assert (project / "README.md").read_text(encoding="utf-8") == "# Demo\n"


def test_feedback_says_what_was_left_as_it_is(project):
    (project / "date.py").write_text("def year(date):\n    if date is None:\n        return 0\n    return date.year\n")
    patch = (
        "--- a/date.py\n+++ b/date.py\n@@ -1,4 +1,4 @@\n def year(date):\n-    if date is None:\n+    if not date:\n"
        "         return 0\n     return '%04d' % date.year\n"
    )
    text = apply_to_dir(project, patch).feedback()
    assert "date.py: applied (update, 1 change(s))." in text
    assert ("change 1 of 1: fits at line 1 with confidence 0.95 (repaired: words in unchanged lines); "
            "left line 4 as it is, although the patch shows it differently.") in text


def test_dry_run_writes_nothing(project):
    patch = "--- a/README.md\n+++ b/README.md\n@@\n-# Demo\n+# Demo 2\n"
    result = apply_to_dir(project, patch, dry_run=True)
    assert result.ok and not result.written
    assert (project / "README.md").read_text(encoding="utf-8") == "# Demo\n"


@pytest.mark.parametrize(
    "path", ["../outside.txt", "src/../../outside.txt", ".git/config"]
)
def test_unsafe_paths_are_refused(project, path):
    patch = f"--- /dev/null\n+++ b/{path}\n@@ -0,0 +1 @@\n+x\n"
    result = apply_to_dir(project, patch)
    assert result.files[0].reason is Reason.UNSAFE_PATH
    assert not (project.parent / "outside.txt").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_symlink_escape_is_refused(project, tmp_path_factory):
    outside = tmp_path_factory.mktemp("outside")
    (project / "link").symlink_to(outside, target_is_directory=True)
    result = apply_to_dir(project, "--- /dev/null\n+++ b/link/evil.txt\n@@ -0,0 +1 @@\n+x\n")
    assert result.files[0].reason is Reason.UNSAFE_PATH
    assert not (outside / "evil.txt").exists()


def test_absolute_path_inside_root_is_accepted(project):
    target = project / "README.md"
    patch = f"--- {target}\n+++ {target}\n@@\n-# Demo\n+# Absolute\n"
    assert apply_to_dir(project, patch).ok
    assert target.read_text(encoding="utf-8") == "# Absolute\n"


def test_bom_crlf_and_permissions_are_preserved(project):
    script = project / "run.sh"
    script.write_bytes(b"\xef\xbb\xbfecho one\r\necho two\r\n")
    script.chmod(0o755)
    result = apply_to_dir(project, "--- a/run.sh\n+++ b/run.sh\n@@\n echo one\n-echo two\n+echo 2\n")
    assert result.ok
    assert script.read_bytes() == b"\xef\xbb\xbfecho one\r\necho 2\r\n"
    if sys.platform != "win32":
        assert stat.S_IMODE(os.stat(script).st_mode) == 0o755


def test_add_existing_identical_file_is_already_applied(project):
    patch = "--- /dev/null\n+++ b/README.md\n@@ -0,0 +1 @@\n+# Demo\n"
    result = apply_to_dir(project, patch)
    assert result.files[0].status is Status.ALREADY_APPLIED
    clash = apply_to_dir(project, "--- /dev/null\n+++ b/README.md\n@@ -0,0 +1 @@\n+# Other\n")
    assert clash.files[0].reason is Reason.FILE_EXISTS


def test_delete_and_move(project):
    patch = (
        "*** Begin Patch\n*** Delete File: README.md\n*** Update File: src/app.py\n"
        "*** Move to: src/main.py\n@@\n-    return 1\n+    return 3\n*** End Patch\n"
    )
    result = apply_to_dir(project, patch)
    assert result.ok
    assert not (project / "README.md").exists()
    assert not (project / "src" / "app.py").exists()
    assert (project / "src" / "main.py").read_text(encoding="utf-8") == "def main():\n    return 3\n"
    again = apply_to_dir(project, "*** Begin Patch\n*** Delete File: README.md\n*** End Patch\n")
    assert again.files[0].status is Status.ALREADY_APPLIED


def test_update_of_missing_file_with_only_additions_creates_it(project):
    result = apply_to_dir(project, "--- a/new.txt\n+++ b/new.txt\n@@ -0,0 +1,2 @@\n+a\n+b\n")
    assert result.ok
    assert (project / "new.txt").read_text(encoding="utf-8") == "a\nb\n"


def test_two_sections_for_the_same_file_apply_in_order(project):
    patch = (
        "--- a/src/app.py\n+++ b/src/app.py\n@@\n-    return 1\n+    return 2\n"
        "--- a/src/app.py\n+++ b/src/app.py\n@@\n-    return 2\n+    return 3\n"
    )
    assert apply_to_dir(project, patch).ok
    assert (project / "src" / "app.py").read_text(encoding="utf-8").endswith("return 3\n")


def test_missing_file_name_uses_default_path(project):
    result = apply_to_dir(project, "@@\n-# Demo\n+# Named\n")
    assert result.files[0].reason is Reason.NO_PATH
    assert apply_to_dir(project, "@@\n-# Demo\n+# Named\n", default_path="README.md").ok


def test_binary_file_is_rejected(project):
    (project / "blob.bin").write_bytes(b"\xff\xfe\x00\x01")
    result = apply_to_dir(project, "--- a/blob.bin\n+++ b/blob.bin\n@@\n-a\n+b\n")
    assert result.files[0].reason is Reason.DECODE_ERROR


def test_cli_apply_check_and_json(project, monkeypatch, capsys):
    patch_file = project / "change.diff"
    patch_file.write_text("--- a/README.md\n+++ b/README.md\n@@\n-# Demo\n+# CLI\n", encoding="utf-8")
    assert main(["check", str(patch_file), "--root", str(project)]) == 0
    assert (project / "README.md").read_text(encoding="utf-8") == "# Demo\n"
    assert main(["apply", str(patch_file), "--root", str(project), "--json"]) == 0
    assert (project / "README.md").read_text(encoding="utf-8") == "# CLI\n"
    capsys.readouterr()
    assert main(["apply", str(patch_file), "--root", str(project), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["files"][0]["status"] == "already_applied"
    bad = project / "bad.diff"
    bad.write_text("no patch here", encoding="utf-8")
    assert main(["apply", str(bad), "--root", str(project)]) == 2
    missing = project / "missing.diff"
    missing.write_text("--- a/README.md\n+++ b/README.md\n@@\n-# Nope\n+# X\n", encoding="utf-8")
    assert main(["apply", str(missing), "--root", str(project)]) == 1
    out = capsys.readouterr().out
    assert "rejected" in out

"""The Python examples of the README and of the skill run as they are printed."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
OLD, NEW = "def f():\n    return 1\n", "def f():\n    return 2\n"
PATCH = "--- a/app.py\n+++ b/app.py\n@@ -1,2 +1,2 @@\n def f():\n-    return 1\n+    return 2\n"


def blocks(name):
    """The Python code of a document, without the indentation of a list."""
    found = re.findall(r"(?ms)^( *)```python\n(.*?)^ *```", (ROOT / name).read_text(encoding="utf-8"))
    return [re.sub(rf"(?m)^{indent}", "", code) for indent, code in found]


@pytest.mark.parametrize("before, tests_fail, after", [(OLD, False, NEW), (OLD, True, OLD), ("x = 1\n", False, "x = 1\n")])
def test_the_example_of_the_readme(tmp_path, monkeypatch, before, tests_fail, after):
    monkeypatch.chdir(tmp_path)
    project = tmp_path / "path" / "to" / "project"
    project.mkdir(parents=True)
    (project / "app.py").write_bytes(before.encode())
    sent = []
    names = {"model_output": PATCH, "old_text": before, "tests_fail": lambda: tests_fail, "send_back_to_model": sent.append}
    code, = blocks("README.md")
    exec(code, names)
    assert (project / "app.py").read_bytes().decode() == after
    if before == OLD:
        assert names["new_text"] == NEW and sent == []
    else:  # the patch does not fit: nothing is written, and the model hears why, for the folder and for the text
        assert "new_text" not in names and len(sent) == 2 and all("the lines to replace were not found" in text for text in sent)


@pytest.mark.parametrize("good, after", [(True, NEW), (False, OLD)])
def test_the_example_of_the_skill(tmp_path, monkeypatch, capsys, good, after):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "app.py").write_bytes(OLD.encode())
    code, = blocks("skills/brillq-patch/SKILL.md")
    exec(code, {"edit_text": PATCH, "checks_pass": lambda: good})
    assert (tmp_path / "app.py").read_bytes().decode() == after and "All changes applied." in capsys.readouterr().out

"""Welcome screen, demo, colour and error messages of the command line entry point."""

from __future__ import annotations

import argparse
import json
import os
import re
import runpy
import shlex
import sys
from pathlib import Path

import pytest

from brillq_patch._console import explain, run_cli
from brillq_patch.cli import main

PROG = "brillq-patch"
DEBUG = "BRILLQ_DEBUG"
PHRASES = ['changes applied where they belong', '1 file changed in the wrong way']
ESCAPE = "\x1b["


def _plain(text: str) -> str:
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


@pytest.fixture(autouse=True)
def plain_environment(monkeypatch):
    for name in ("FORCE_COLOR", "CLICOLOR_FORCE", "NO_COLOR", DEBUG):
        monkeypatch.delenv(name, raising=False)


def test_welcome_screen_points_to_the_demo(capsys):
    assert main([]) == 0
    out = capsys.readouterr().out
    assert f"{PROG} demo" in out and f"{PROG} --help" in out and ESCAPE not in out


def test_help_explains_every_command_and_option(capsys, monkeypatch):
    monkeypatch.setenv("COLUMNS", "200")

    def told(*command):
        with pytest.raises(SystemExit) as stop:
            main([*command, "--help"])
        assert stop.value.code == 0
        return capsys.readouterr().out

    commands = re.search(r"\{([a-z,-]+)\}", told())[1].split(",")
    assert "demo" in commands
    for command in ([], *([name] for name in commands)):
        # a line of its own that no explanation follows, neither behind it nor below it
        assert re.findall(rf"(?m)^ {{2,4}}(?!\{{|{PROG} )(\S+(?: \S+)*)$(?!\n {{10,}}\S)", told(*command)) == [], command


class Understood(BaseException):
    """The program has read its arguments and found nothing wrong with them."""


def test_every_command_in_the_documents_is_understood(capsys, monkeypatch):
    understand = argparse.ArgumentParser.parse_args

    def only_read(self, arguments=None, namespace=None):
        understand(self, arguments, namespace)
        raise Understood

    monkeypatch.setattr(argparse.ArgumentParser, "parse_args", only_read)
    root, seen = Path(__file__).resolve().parent.parent, 0
    for document in (root / "README.md", *root.glob("skills/*/SKILL.md")):
        text = re.sub(r"\\\n\s*", " ", document.read_text(encoding="utf-8"))
        lines = "\n".join(re.findall(r"(?ms)^ *```\w*\n(.*?)^ *```", text) + re.findall(rf"`({PROG} [^`\n]+)`", text))
        for line in re.findall(rf"(?m)^(?! *pip )(?:|.*?[\s(]){PROG} (.+)$", re.sub(r"<[^<>\n]+>", "1", lines)):
            words = shlex.split(re.split(r"\s#\s|[|>)]", line)[0])
            try:
                main(words)
            except Understood:
                seen += 1
            except SystemExit as stop:  # the name of a command alone, as in a sentence about it, misses its arguments
                assert not stop.code or (len(words) == 1 and "the following arguments are required" in capsys.readouterr().err), (document.name, line)
    assert seen >= 5


def test_demo_runs_on_built_in_data(capsys):
    assert main(["demo"]) == 0
    captured = capsys.readouterr()
    for phrase in PHRASES:
        assert phrase in captured.out
    assert ESCAPE not in captured.out
    assert "Traceback (most recent call last)" not in captured.out + captured.err


def test_colour_only_when_asked_for(capsys, monkeypatch):
    monkeypatch.setenv("FORCE_COLOR", "1")
    assert main([]) == 0
    assert ESCAPE in capsys.readouterr().out
    assert main(["demo"]) == 0
    coloured = capsys.readouterr().out
    assert ESCAPE in coloured
    for phrase in PHRASES:
        assert phrase in _plain(coloured)
    monkeypatch.setenv("NO_COLOR", "1")
    assert main([]) == 0
    assert ESCAPE not in capsys.readouterr().out


def test_python_dash_m_runs_the_same_tool(capsys, monkeypatch):
    monkeypatch.setattr(sys, "argv", [PROG, "--version"])
    with pytest.raises(SystemExit) as stop:
        runpy.run_module("brillq_patch", run_name="__main__")
    assert stop.value.code == 0
    assert capsys.readouterr().out.startswith(PROG)


def test_output_that_cannot_show_a_character_does_not_fail(monkeypatch):
    import io

    stream = io.TextIOWrapper(io.BytesIO(), encoding="ascii")
    monkeypatch.setattr(sys, "stdout", stream)
    assert run_cli(lambda args: print("café “quoted”") or 0, PROG, ["x"]) == 0
    stream.flush()
    assert stream.buffer.getvalue().decode("ascii").strip() == "caf? ?quoted?"


def test_wrong_input_gives_a_message_not_a_traceback(capsys, monkeypatch):
    def missing(args):
        raise FileNotFoundError(2, "No such file or directory", "missing.json")

    def odd(args):
        raise KeyError("results")

    assert run_cli(missing, PROG, ["x"]) == 2
    error = capsys.readouterr().err
    assert error.startswith(f"{PROG}: no such file or folder: missing.json") and "Traceback" not in error
    assert run_cli(odd, PROG, ["x"]) == 2
    assert f"set {DEBUG}=1" in capsys.readouterr().err
    assert "not valid JSON" in explain(json.JSONDecodeError("Expecting value", "", 0))
    assert "UTF-8" in explain(UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte"))
    monkeypatch.setenv(DEBUG, "1")
    with pytest.raises(KeyError):
        run_cli(odd, PROG, ["x"])


def test_patch_from_standard_input_is_read_as_utf_8(tmp_path, monkeypatch):
    import io

    (tmp_path / "f.txt").write_bytes("zażółć\n".encode())
    patch = "--- a/f.txt\n+++ b/f.txt\n@@\n-zażółć\n+gęślą\n"
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(patch.encode()), encoding="cp1252"))
    assert main(["apply", "--root", str(tmp_path)]) == 0
    assert (tmp_path / "f.txt").read_bytes() == "gęślą\n".encode()
    monkeypatch.setattr(sys, "stdin", io.StringIO(patch))
    assert main(["check", "--root", str(tmp_path)]) == 0


def test_command_line_mistakes(tmp_path, capsys):
    assert main(["check", str(tmp_path / "none.diff")]) == 2
    assert "no such file or folder" in capsys.readouterr().err
    empty = tmp_path / "empty.diff"
    empty.write_text("prose", encoding="utf-8")
    assert main(["check", str(empty), "--json"]) == 2
    assert json.loads(capsys.readouterr().out)["ok"] is False
    empty.write_text("--- a/x\n+++ b/x\n@@\n-a\n+b\n", encoding="utf-8")
    assert main(["apply", str(empty), "--root", str(tmp_path / "typo")]) == 2
    assert "typo" in capsys.readouterr().err
    with pytest.raises(SystemExit) as stop:
        main(["check", "--min-similarity", "90"])
    assert stop.value.code == 2
    assert "not between 0 and 1" in capsys.readouterr().err


def test_the_answer_comes_even_when_the_report_cannot_be_saved(tmp_path, capsys):
    (tmp_path / "f.txt").write_bytes(b"a\n")
    (tmp_path / "p.diff").write_bytes(b"--- a/f.txt\n+++ b/f.txt\n@@ -1 +1 @@\n-a\n+b\n")
    (tmp_path / "taken").write_bytes(b"")  # a file where the folder of the report would have to be
    assert main(["apply", str(tmp_path / "p.diff"), "--root", str(tmp_path), "--report", str(tmp_path / "taken" / "report.html")]) == 2
    said = capsys.readouterr()
    assert "f.txt: applied" in said.out and said.err.startswith("brillq-patch: ")
    assert (tmp_path / "f.txt").read_bytes() == b"b\n"


def test_a_report_that_would_cost_a_file_is_refused_before_anything_is_applied(tmp_path, capsys):
    (tmp_path / "f.txt").write_bytes(b"a\n")
    (tmp_path / "p.diff").write_bytes(b"--- a/f.txt\n+++ b/f.txt\n@@ -1 +1 @@\n-a\n+b\n")
    (tmp_path / "folder.html").mkdir()
    for report, words in ((tmp_path / "folder.html", "is a folder"), (tmp_path / "p.diff", "is not a report of this tool")):
        with pytest.raises(SystemExit) as stop:
            main(["apply", str(tmp_path / "p.diff"), "--root", str(tmp_path), "--report", str(report)])
        said = capsys.readouterr()
        assert stop.value.code == 2 and words in said.err and not said.out
    assert (tmp_path / "f.txt").read_bytes() == b"a\n" and (tmp_path / "p.diff").read_bytes().startswith(b"--- a/f.txt")


@pytest.mark.skipif(sys.platform != "linux", reason="other systems have no such names")
def test_a_name_that_is_not_utf_8_is_written_out_in_the_answer(tmp_path, capsys):
    (tmp_path / "root").mkdir()
    (tmp_path / "p.diff").write_bytes(b"--- /dev/null\n+++ b/caf\xe9.txt\n@@ -0,0 +1 @@\n+x\n")
    assert main(["apply", str(tmp_path / "p.diff"), "--root", str(tmp_path / "root")]) == 0
    assert "caf\\udce9.txt: " in capsys.readouterr().out
    assert os.listdir(os.fsencode(tmp_path / "root")) == [b"caf\xe9.txt"]


def test_json_report_of_rejections(tmp_path, capsys):
    (tmp_path / "f.py").write_text("value = compute(1)\nx\nx\n", encoding="utf-8")
    patch = tmp_path / "p.diff"
    patch.write_text(
        "--- a/f.py\n+++ b/f.py\n@@\n-value = compute(2)\n+y\n@@ end\n-x\n+z\n", encoding="utf-8")
    assert main(["check", str(patch), "--root", str(tmp_path), "--json"]) == 1
    first, second = json.loads(capsys.readouterr().out)["files"][0]["hunks"]
    assert first["reason"] == "not_found"
    assert first["closest"]["differences"] == [{"expected": "value = compute(2)", "actual": "value = compute(1)"}]
    assert second["candidates"] == [2, 3]
    main(["check", str(patch), "--root", str(tmp_path)])
    out = capsys.readouterr().out
    assert "expected: value = compute(2)" in out and "in file:  value = compute(1)" in out
    assert "change 2 of 2 (end)" in out and "It fits at lines 2, 3." in out


def test_a_missing_file_and_a_folder_in_its_place_are_named_in_one_line(tmp_path, capsys):
    for path, words in ((str(tmp_path / "none"), "no such file or folder: "), (str(tmp_path), "is a folder, a file is expected")):
        assert main(["check", path]) == 2
        out, error = capsys.readouterr()
        assert out == "" and error.startswith(f"{PROG}: ") and words in error and error.count("\n") == 1

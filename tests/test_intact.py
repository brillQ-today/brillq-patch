"""Undamaged patches: git and diff wrote them, and every character, line end and name in them is meant.

The patches stand in ``bench/intact.json``, which ``python bench/intact.py --make`` writes.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from brillq_patch import Backup, Options, UndoError, apply_to_dir, apply_to_text, parse_patch

WINDOWS = sys.platform == "win32"
DATA = Path(__file__).resolve().parents[1] / "bench" / "intact.json"
CASES = [case for case in json.loads(DATA.read_text(encoding="utf-8"))
         if not (WINDOWS and '"' in "".join(case["before"]))]
EXACT = Options(mode="exact")


def put(folder, case):
    folder.mkdir()
    for name, text in case["before"].items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8", "surrogateescape"))
        if name in case.get("programs", {}).get("before", ()):
            path.chmod(0o755)
    return folder


def state(folder):
    """Every file and folder, with the content and, where the system knows them, the rights."""
    return {path.relative_to(folder).as_posix(): None if path.is_dir() else (
        path.read_bytes(), not WINDOWS and bool(path.stat().st_mode & 0o100)) for path in folder.rglob("*")}


def files(folder):
    return {name: content for name, content in state(folder).items() if content}


def wanted(case):
    programs = case.get("programs", {}).get("after", ())
    return {name: (text.encode("utf-8", "surrogateescape"), not WINDOWS and name in programs)
            for name, text in case["after"].items()}


def grown(case):
    """The same patch for files that got four lines at their top after it was written."""
    before, after = dict(case["before"]), dict(case["after"])
    for name in before:
        if before[name] and after.get(name) and "\ufeff" not in before[name] + after[name]:
            ending = "\r\n" if before[name].count("\r\n") == before[name].count("\n") else "\n"
            top = "".join(f"a line above, number {number}{ending}" for number in range(4))
            before[name], after[name] = top + before[name], top + after[name]
    return {**case, "before": before, "after": after}


@pytest.mark.parametrize("options", [Options(), EXACT], ids=["repair", "exact"])
def test_every_undamaged_patch_comes_out_right(tmp_path, options):
    assert len(CASES) > 270
    for number, case in enumerate(CASES):
        root = put(tmp_path / str(number), case)
        result = apply_to_dir(root, case["patch"], options)
        assert result.ok, (case["what"], case.get("context"), result.feedback())
        assert files(root) == wanted(case), (case["what"], case.get("context"))
        assert result.confidence == 1.0, (case["what"], result.confidence)
        assert not any(hunk.repairs for file in result.files for hunk in file.hunks), case["what"]


@pytest.mark.parametrize("options", [Options(), EXACT], ids=["repair", "exact"])
def test_no_undamaged_patch_goes_to_a_wrong_place_when_the_files_have_grown(tmp_path, options):
    refused = []
    for number, case in enumerate(grown(case) for case in CASES if "context" in case):
        root = put(tmp_path / str(number), case)
        before = state(root)
        if apply_to_dir(root, case["patch"], options).ok:
            assert files(root) == wanted(case), (case["what"], case["context"])
        else:
            assert state(root) == before
            refused.append(case)
    # Without a line of context only the line number could say where a new line goes, and it is wrong by now.
    told = {case["what"] for case in refused if case["context"] > 0}
    assert told <= {"the last of three equal blocks", "line between two blank lines"}
    assert len(refused) < 20


def test_every_patch_can_be_taken_back(tmp_path):
    for number, case in enumerate(CASES[::3] + CASES[-45:]):
        root = put(tmp_path / str(number), case)
        before = state(root)
        result = apply_to_dir(root, case["patch"], backup=tmp_path / "backup.json")
        after = state(root)
        result.undo()
        assert state(root) == before, case["what"]
        assert result.undo() == ()
        apply_to_dir(root, case["patch"])
        assert state(root) == after
        Backup.load(tmp_path / "backup.json").restore()
        assert state(root) == before, case["what"]


STOPPED = """
import os, sys
from brillq_patch import apply_to_dir
left, real = int(sys.argv[3]), os.replace
def replace(old, new):
    global left
    left -= 1
    if left < 0:
        os._exit(9)
    real(old, new)
os.replace = replace
with open(sys.argv[2], encoding="utf-8", errors="surrogateescape", newline="") as patch:
    apply_to_dir(sys.argv[1], patch.read(), backup=sys.argv[1] + ".backup")
"""


@pytest.mark.parametrize("what", ["git log -p", "three files moved up", "file becomes a folder", "diff -ruN, file deleted"])
def test_an_interrupted_patch_can_be_taken_back(tmp_path, what):
    """The program is killed before each renaming in turn; the first one puts the backup in its place."""
    case = next(case for case in CASES if case["what"] == what)
    root = put(tmp_path / "project", case)
    (tmp_path / "patch").write_bytes(case["patch"].encode("utf-8", "surrogateescape"))
    before = state(root)
    for steps in range(1, 20):
        done = subprocess.run([sys.executable, "-c", STOPPED, str(root), str(tmp_path / "patch"), str(steps)])
        if done.returncode == 0:
            break
        assert done.returncode == 9
        Backup.load(f"{root}.backup").restore()
        assert state(root) == before, steps
    assert steps > 2 and files(root) == wanted(case)


def test_the_ids_of_git_prove_which_version_a_file_is(tmp_path):
    case = next(case for case in CASES if case["what"] == "the last of three equal blocks" and case["context"] == 0)
    text, goal = case["before"]["a.txt"], case["after"]["a.txt"]
    assert apply_to_text(text, case["patch"]).text == goal
    again = apply_to_text(goal, case["patch"])
    assert again.status.value == "already_applied" and "already present" in again.hunks[0].message
    # Another line has come in, so that the line number is no proof any more, and the block stands there three times.
    assert "the lines to replace occur 3 times" in apply_to_text("x\n" + text, case["patch"]).feedback()
    exactly = apply_to_text("x\n" + text, case["patch"], options=EXACT).feedback()
    assert "occur 3 times, and the file is not the version that the diff was made from" in exactly


def test_a_diff_without_damage_is_read_by_its_counts():
    for case in CASES:
        patch = parse_patch(case["patch"], exact=True)
        assert patch.well_formed and not patch.warnings, case["what"]


def test_undo_never_overwrites_later_work(tmp_path):
    case = next(case for case in CASES if case["what"] == "several files")
    root = put(tmp_path / "project", case)
    result = apply_to_dir(root, case["patch"])
    (root / "b").write_bytes(b"two and more\n")
    after = state(root)
    with pytest.raises(UndoError, match=r"changed since the patch was applied: b\. Nothing was put back"):
        result.undo()
    assert state(root) == after
    (root / "b").write_bytes(b"two\n")
    assert sorted(result.undo()) == ["a", "b", "c", "d"] and files(root) == files(put(tmp_path / "other", case))


@pytest.mark.skipif(WINDOWS, reason="Windows has no such rights")
def test_undo_gives_the_rights_back(tmp_path):
    case = next(case for case in CASES if case["what"] == "file becomes a program")
    root = put(tmp_path / "project", case)
    (root / "run").chmod(0o640)
    result = apply_to_dir(root, case["patch"])
    assert (root / "run").stat().st_mode & 0o777 == 0o750 and "Made executable" in result.feedback()
    assert apply_to_dir(root, case["patch"]).files[0].status.value == "already_applied"
    assert result.undo() == ("run",) and (root / "run").stat().st_mode & 0o777 == 0o640
    os.chmod(root / "run", 0o600)
    assert result.undo() == ("run",)

"""Apply patches that language models wrote as text, with six tools, and check what came out.

The patches are the predictions of the six retrieval baselines on SWE-bench Lite, published by the authors of
SWE-bench. In these runs the model writes the diff itself; no tool made it with ``git diff``. The files they
change come from the public repositories of the projects, at the commit the benchmark names.

    python validation/run.py                measure, print the tables, write results.json
    python validation/run.py --check        measure again and compare with results.json
    python validation/run.py --show NAME    print one patch, for example "GPT-3.5/django__django-11583"

README.md says what is measured and what is not.
"""

from __future__ import annotations

import argparse
import ast
import collections
import contextlib
import difflib
import hashlib
import json
import math
import multiprocessing
import os
import re
import subprocess
import sys
import tempfile
import warnings
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent

OWNER = "https://github.com/SWE-bench-submissions/"
SUBMISSIONS = {
    "Claude 2": ("lite_20231010_rag_claude2", "4c32b0875b6dfff4d0aad670d1566607fabc6235"),
    "GPT-3.5": ("lite_20231010_rag_gpt35", "1fb48639c51ef8320e46a8ed67889ebdb96cc85e"),
    "SWE-Llama 7B": ("lite_20231010_rag_swellama7b", "69723a09979c8049a46aa878a025228e53672188"),
    "SWE-Llama 13B": ("lite_20231010_rag_swellama13b", "73872a1b75b8a090294e4dc5e02511774d109774"),
    "Claude 3 Opus": ("lite_20240402_rag_claude3opus", "6dfdd0dea8231ccfc5cb84e31db888565e764b16"),
    "GPT-4 (1106)": ("lite_20240402_rag_gpt4", "061e343668bc17e7f0e2803019fdb654321dd2e9"),
}
LICENCES = {
    "astropy/astropy": "BSD-3-Clause", "django/django": "BSD-3-Clause", "matplotlib/matplotlib": "matplotlib (PSF style)",
    "mwaskom/seaborn": "BSD-3-Clause", "pallets/flask": "BSD-3-Clause", "psf/requests": "Apache-2.0",
    "pydata/xarray": "Apache-2.0", "pylint-dev/pylint": "GPL-2.0-or-later", "pytest-dev/pytest": "MIT",
    "scikit-learn/scikit-learn": "BSD-3-Clause", "sphinx-doc/sphinx": "BSD-2-Clause", "sympy/sympy": "BSD-3-Clause",
}
GIT, TOLERANT, GNU, OURS = "git apply", "git apply, tolerant", "GNU patch", "brillQ Patch"
LIBRARIES = MPATCH, PURE = "mpatch", "purepatch"
COMMANDS = {
    GIT: ["git", "apply"],
    TOLERANT: ["git", "apply", "--recount", "--ignore-whitespace"],
    # As in swebench/harness/run_evaluation.py of SWE-bench at 02e7a74.
    GNU: ["patch", "--batch", "--forward", "--fuzz=5", "-p1", "-i"],
}
TOOLS = (*COMMANDS, *LIBRARIES, OURS)
HALVES = ("held out", "development")
SAMPLE = 40


# ------------------------------------------------------------------------------------------------ data


def git(folder: Path, *args: str, data: bytes | None = None) -> bytes:
    return subprocess.run(["git", "-C", str(folder), "-c", "gc.auto=0", *args], input=data, check=True,
                          stdout=subprocess.PIPE).stdout


def repository(folder: Path, url: str, commits: list[str], blobs: bool) -> Path:
    """A clone that holds the given commits only, without the contents of the files unless ``blobs``."""
    if not (folder / "complete").exists():
        folder.mkdir(parents=True, exist_ok=True)
        git(folder, "init", "-q", "--bare")
        if not blobs:
            git(folder, "config", "remote.origin.promisor", "true")
            git(folder, "config", "remote.origin.partialclonefilter", "blob:none")
        git(folder, "config", "remote.origin.url", url)
        git(folder, "fetch", "-q", "--depth", "1", "--no-tags",
            *([] if blobs else ["--filter=blob:none"]), "origin", *commits)
        (folder / "complete").touch()
    return folder


def read_objects(folder: Path, wanted: list[str]) -> dict[str, bytes]:
    """The contents of git objects by id."""
    out = git(folder, "cat-file", "--batch", data="".join(f"{oid}\n" for oid in wanted).encode())
    found, at = {}, 0
    for oid in wanted:
        end = out.index(b"\n", at)
        size = int(out[at:end].split()[-1])
        found[oid] = out[end + 1:end + 1 + size]
        at = end + 1 + size + 1
    return found


def tree(folder: Path, commit: str) -> dict[str, str]:
    """Path and object id of every ordinary file at a commit."""
    rows = git(folder, "ls-tree", "-r", "-z", commit).decode("utf-8", "replace").split("\0")
    files = {}
    for row in filter(None, rows):
        meta, path = row.split("\t", 1)
        mode, _, oid = meta.split()
        if mode in ("100644", "100755"):
            files[path] = oid
    return files


def named_paths(patch: str) -> set[str]:
    """Every path a patch names, as written and without its first part (what -p1 takes off)."""
    names = {name.split("\t")[0].strip() for name in re.findall(r"^(?:---|\+\+\+) (.+)$", patch, re.M)}
    for one, other in re.findall(r"^diff --git (\S+) (\S+)$", patch, re.M):
        names |= {one, other}
    names |= {name.split("/", 1)[1] for name in names if "/" in name}
    return names - {"/dev/null", "dev/null"}


def official(log: str) -> str:
    """What the authors' own evaluation did with the patch, from their log."""
    if re.search(r">>>>> Applied Patch \((pred_try|PatchType.PATCH_PRED_TRY)\)", log):
        return "applied as written"
    if ">>>>> Applied Patch (pred_minimal_try)" in log:
        return "applied after shortening"
    return "failed" if ">>>>> Patch Apply Failed; (pred_minimal_try)" in log else "not tried"


def load(cache: Path) -> tuple[list[dict], dict]:
    """Every published patch with the files it names, as they are at the base commit of the instance."""
    cases, commits, counts = [], {}, collections.Counter()
    for model, (name, commit) in SUBMISSIONS.items():
        folder = repository(cache / name, OWNER + name, [commit], blobs=True)
        files = tree(folder, commit)
        logs = {path.split("/")[0]: oid for path, oid in files.items() if path.endswith(".eval.log")}
        texts = read_objects(folder, [files["all_preds.jsonl"], files["_stats/resolved.json"], *logs.values()])
        resolved = json.loads(texts[files["_stats/resolved.json"]])
        for row in texts[files["all_preds.jsonl"]].decode("utf-8").splitlines():
            prediction = json.loads(row)
            instance, patch = prediction["instance_id"], prediction["model_patch"] or ""
            log = texts[logs[instance]].decode("utf-8", "replace") if instance in logs else ""
            base = re.search(r"Reset task environment to ([0-9a-f]{40})", log)
            if base and commits.setdefault(instance, base[1]) != base[1]:
                raise SystemExit(f"{instance}: the logs name two base commits")
            counts["predictions"] += 1
            if patch.strip():
                cases.append({"model": model, "instance": instance, "patch": patch,
                              "official": official(log), "resolved": bool(resolved.get(instance))})
            else:
                counts["empty predictions, left out"] += 1
    projects = collections.defaultdict(list)
    for case in cases:
        projects[case["instance"].rsplit("-", 1)[0].replace("__", "/")].append(case)
    for project, group in sorted(projects.items()):
        needed = sorted({commits[case["instance"]] for case in group})
        folder = repository(cache / project.replace("/", "__"), f"https://github.com/{project}", needed, blobs=False)
        trees = {commit: tree(folder, commit) for commit in needed}
        for case in group:
            files = trees[commits[case["instance"]]]
            case["oids"] = {path: files[path] for path in named_paths(case["patch"]) if path in files}
        oids = sorted({oid for case in group for oid in case["oids"].values()})
        if not (folder / "files").exists():
            git(folder, "-c", "fetch.negotiationAlgorithm=noop", "fetch", "-q", "--no-tags", "--no-write-fetch-head",
                "--filter=blob:none", "--stdin", "origin", data="".join(f"{oid}\n" for oid in oids).encode())
            (folder / "files").touch()
        blobs = read_objects(folder, oids)
        for case in group:
            case["files"] = {path: blobs[oid] for path, oid in case.pop("oids").items()}
    counts["patches"] = len(cases)
    counts["instances"] = len(commits)
    return cases, dict(counts)


def half(instance: str) -> str:
    """The library was adjusted after reading cases of the development half only."""
    return "development" if hashlib.sha256(instance.encode()).digest()[0] % 2 == 0 else "held out"


# ------------------------------------------------------------------------------------------------ the tools


def run_library(tool: str, root: Path, patch: str) -> bool:
    """Apply a patch with a Python library, called as its documentation shows for a whole folder, all or nothing."""
    with contextlib.suppress(Exception):  # they refuse by an exception, or by False
        if tool == OURS:
            from brillq_patch import apply_to_dir

            return apply_to_dir(root, patch).ok
        if tool == MPATCH:
            import mpatch

            return mpatch.apply_directory(patch, root, atomic=True)
        import purepatch

        done = purepatch.apply_files(patch, root=str(root))
        return bool(done) and done.ok
    return False


def snapshot(root: Path) -> dict[str, bytes]:
    """The files under a folder, without the copies that GNU patch leaves behind."""
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in sorted(root.rglob("*"))
            if path.is_file() and path.suffix not in (".orig", ".rej")}


def run_tool(tool: str, case: dict) -> dict[str, bytes] | None:
    """The files after a tool applied the whole patch, or None when it did not."""
    with tempfile.TemporaryDirectory(prefix="brillq-") as name:
        root = Path(name, "project")
        root.mkdir()
        for path, data in case["files"].items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_bytes(data)
        if tool not in COMMANDS:
            done = run_library(tool, root, case["patch"])
        else:
            patch = Path(name, "model.patch")
            patch.write_bytes(case["patch"].encode("utf-8", "surrogatepass"))
            environment = {**os.environ, "GIT_CEILING_DIRECTORIES": name, "LC_ALL": "C"}
            done = subprocess.run([*COMMANDS[tool], str(patch)], cwd=root, env=environment, timeout=120,
                                  stdin=subprocess.DEVNULL, capture_output=True).returncode == 0
        return snapshot(root) if done else None


# ------------------------------------------------------------------------------------------------ a plain reading
#
# This part knows nothing of the library. It reads a patch the way a person would and says which result the
# patch asks for, when the patch leaves no doubt about it.


class Change(NamedTuple):
    """One @@ block: the line number and the counts it announces, and its lines as (sign, text).

    The sign is "+", "-" or " ", and "" for a line that has none. Lines without a sign at the end of a block
    are left out, because nothing tells whether they belong to the diff; ``spare`` counts the empty ones.
    """

    number: int | None
    counts: tuple[int, int] | None
    lines: list[tuple[str, str]]
    spare: int


def read_diff(patch: str) -> list[tuple[str, list[Change]]]:
    """The changes of a unified diff, file by file. Everything below an @@ line belongs to it, whatever it counts."""
    rows = patch.replace("\r\n", "\n").split("\n")
    files: list[tuple[str, list[Change]]] = []
    body: list[tuple[str, str]] | None = None
    for at, row in enumerate(rows):
        after = rows[at + 1] if at + 1 < len(rows) else ""
        if row.startswith("diff --git ") or row == "-- ":
            body = None
        elif row.startswith("--- ") and after.startswith("+++ "):
            old, new = (re.sub(r"^[ab]/", "", text[4:].split("\t")[0].strip()) for text in (row, after))
            files.append((old if new == "/dev/null" else new, []))
            body = None
        elif row.startswith("+++ ") and at and rows[at - 1].startswith("--- "):
            continue
        elif row.startswith("@@") and files:
            head = re.match(r"@@ -(\d+)(?:,(\d+))? \+\d+(?:,(\d+))? @@", row)
            body = []
            counts = (int(head[2] or 1), int(head[3] or 1)) if head else None
            files[-1][1].append(Change(int(head[1]) if head else None, counts, body, 0))
        elif body is not None and not row.startswith("\\"):
            body.append((row[0], row[1:]) if row[:1] in ("+", "-", " ") else ("", row))
    for _, changes in files:
        for number, change in enumerate(changes):
            spare = 0
            while change.lines and change.lines[-1][0] == "":
                spare += not change.lines.pop()[1]
            changes[number] = change._replace(spare=spare)
    return files


def squeeze(line: str) -> str:
    return " ".join(line.split())


def find(wanted: list[str], lines: list[str], squeezed: list[str]) -> tuple[list[int], bool]:
    """Where a run of lines stands in a file, and whether exactly so or only with other white space."""
    for have, run in ((lines, wanted), (squeezed, [squeeze(line) for line in wanted])):
        size = len(run)
        found = [at for at in range(len(have) - size + 1) if have[at] == run[0] and have[at:at + size] == run]
        if found:
            return found, have is lines
    return [], False


def without_blank_edges(lines: list[tuple[str, str]]) -> list[tuple[str, str]]:
    telling = [at for at, (sign, text) in enumerate(lines) if sign in ("+", "-") or text.strip()]
    return lines[telling[0]:telling[-1] + 1]


CLEAR, DOUBT, NOTHING, MISQUOTED, MISSING = GROUPS = (
    "quotes the file, in one place",
    "quotes the file, but leaves room for doubt",
    "asks for no change",
    "misquotes the file",
    "names a file that is not there",
)


class Reading:
    """What a patch asks for: the group it belongs to, what is wrong with it, and the files it asks for."""

    def __init__(self, case: dict) -> None:
        self.group = CLEAR
        self.damage: set[str] = set()
        self.after: dict[str, str | None] = {}
        text = case["patch"].replace("\r\n", "\n")
        created = {re.sub(r"^b/", "", name.split("\t")[0]) for name in re.findall(r"^--- /dev/null\n\+\+\+ (.+)$", text, re.M)}
        deleted = {re.sub(r"^a/", "", name.split("\t")[0]) for name in re.findall(r"^--- (.+)\n\+\+\+ /dev/null", text, re.M)}
        files: dict[str, list[Change]] = {}
        for path, changes in read_diff(text):
            for change in changes:
                self.look_at(change)
                if any(sign in ("+", "-") for sign, _ in change.lines):
                    files.setdefault(path, []).append(change)
        if not files:
            self.is_at_least(NOTHING)
        for path, changes in files.items():
            old = case["files"].get(path)
            self.after[path] = None
            if (old is None) != (path in created):
                self.is_at_least(MISSING)
                self.damage.add("names a file that is not there, or creates one that is")
            elif path in created:
                self.after[path] = "".join(line + "\n" for change in changes for sign, line in change.lines if sign != "-")
            elif path not in deleted:
                self.after[path] = self.carry_out(old.decode("utf-8", "replace"), changes)
        if self.group != CLEAR:
            self.after = {}

    def is_at_least(self, group: str) -> None:
        self.group = GROUPS[max(GROUPS.index(self.group), GROUPS.index(group))]

    def doubt(self, damage: str) -> None:
        self.is_at_least(DOUBT)
        self.damage.add(damage)

    def look_at(self, change: Change) -> None:
        """What can be wrong with an @@ block on its own."""
        old = sum(sign != "+" for sign, _ in change.lines)
        new = sum(sign != "-" for sign, _ in change.lines)
        if not change.counts or not any(change.counts == (old + more, new + more) for more in range(change.spare + 1)):
            self.damage.add("wrong line counts in an @@ line")
        if any(sign == "" for sign, _ in change.lines):
            self.damage.add("unchanged line without its leading space")
        removed = [line for sign, line in change.lines if sign == "-"]
        if removed == [line for sign, line in change.lines if sign == "+"]:
            self.damage.add("an @@ block that changes nothing")

    def carry_out(self, before: str, changes: list[Change]) -> str | None:
        """The text after all changes to one file, or None when the patch leaves it open."""
        lines = before.split("\n")
        final = lines[-1] == ""
        if final:
            lines.pop()
        squeezed = [squeeze(line) for line in lines]
        placed: list[tuple[int, list[tuple[str, str]]]] = []
        for change in changes:
            if not any(line.strip() for sign, line in change.lines if sign != "+"):
                self.doubt("added lines with nothing around them")
                continue
            for body in (change.lines, without_blank_edges(change.lines)):
                old = [line for sign, line in body if sign != "+"]
                new = [line for sign, line in body if sign != "-"]
                found, exact = find(old, lines, squeezed)
                if found:
                    break
            there = find(new, lines, squeezed)[0] if any(sign == "+" and line.strip() for sign, line in body) else []
            if there and (not found or any(at <= found[0] and found[0] + len(old) <= at + len(new) > at + len(old)
                                           for at in there)):
                self.doubt("adds lines that are already there")
            elif not found:
                self.is_at_least(MISQUOTED)
                known = all(squeeze(line) in squeezed for sign, line in change.lines if sign == "-")
                self.damage.add("misquotes unchanged lines" if known else "misquotes lines to remove")
            elif len(found) > 1:
                self.doubt("fits several places")
            else:
                if not exact:
                    self.damage.add("other white space than the file")
                if body is not change.lines:
                    self.damage.add("blank line at the edge that the file does not have")
                skipped = next(at for at, line in enumerate(change.lines) if line == body[0])
                if change.number is None or change.number - 1 + skipped != found[0]:
                    self.damage.add("wrong line number in an @@ line")
                placed.append((found[0], body))
        gone, put = self.combine(placed)
        out: list[str] = []
        for at in range(len(lines) + 1):
            out += put.get(at, [])
            if at < len(lines) and at not in gone:
                out.append(lines[at])
        return "\n".join(out) + ("\n" if final and out else "")

    def combine(self, placed: list[tuple[int, list[tuple[str, str]]]]) -> tuple[set[int], dict[int, list[str]]]:
        """The lines that go and the lines that come before each line, unless two changes contradict each other."""
        gone: list[set[int]] = []
        put: list[dict[int, list[str]]] = []
        spans = []
        for at, body in placed:
            first, lost, added, gap = at, set(), {}, None
            for sign, line in body:
                if sign == "+":
                    gap = at if gap is None else gap
                    added.setdefault(gap, []).append(line)
                    continue
                if sign == "-":
                    lost.add(at)
                else:
                    gap = None
                at += 1
            spans.append((first, at))
            gone.append(lost)
            put.append(added)
        for one in range(len(placed)):
            for other, (first, end) in enumerate(spans):
                if one != other and (any(first <= at < end for at in gone[one]) or any(
                        first < at < end or at in put[other] for at in put[one])):
                    self.doubt("changes that repeat or contradict each other")
        return set().union(*gone), {at: lines for added in put for at, lines in added.items()}


# ------------------------------------------------------------------------------------------------ is it right?


def compare(asked: dict[str, str | None], result: dict[str, bytes]) -> str:
    """Whether a tool produced the files that the patch asks for."""
    verdict = "right"
    for path, text in asked.items():
        got = result[path].decode("utf-8", "replace") if path in result else None
        if got == text:
            continue
        if got is None or text is None:
            return "wrong"
        if [squeeze(line) for line in got.rstrip().split("\n")] != [squeeze(line) for line in text.rstrip().split("\n")]:
            return "wrong"
        verdict = "right, other white space"
    return verdict


def parses(data: bytes) -> bool:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            ast.parse(data)
        except (SyntaxError, ValueError, RecursionError):
            return False
    return True


def breaks_python(before: dict[str, bytes], after: dict[str, bytes]) -> bool:
    """Whether a Python file that could be parsed before, or a file that was created, cannot be parsed afterwards."""
    return any(path.endswith(".py") and before.get(path) != data and not parses(data)
               and (path not in before or parses(before[path])) for path, data in after.items())


def measure(case: dict) -> dict:
    """What every tool made of one patch."""
    reading = Reading(case)
    files = case["files"]
    row = {key: case[key] for key in ("model", "instance", "official", "resolved")}
    row |= {"half": half(case["instance"]), "group": reading.group, "damage": sorted(reading.damage), "tools": {}}
    results = {tool: run_tool(tool, case) for tool in TOOLS}
    asked = {path: text.encode("utf-8", "surrogateescape") for path, text in reading.after.items() if text is not None}
    row["asks for broken Python"] = reading.group == CLEAR and breaks_python(files, asked)
    for tool, result in results.items():
        if result is None:
            row["tools"][tool] = {"outcome": "refused"}
            continue
        row["tools"][tool] = {
            "outcome": compare(reading.after, result) if reading.group == CLEAR else "applied",
            "changes nothing": result == files,
            "breaks Python": breaks_python(files, result),
            "same files as git apply": results[GIT] is not None and result == results[GIT],
        }
    row["same files"] = results[GNU] is not None and results[GNU] == results[OURS]
    return row


# ------------------------------------------------------------------------------------------------ figures


def wilson(hits: int, total: int) -> str:
    """A share with its 95% confidence interval."""
    if not total:
        return "none"
    z = 1.959964
    share = hits / total
    middle = (share + z * z / (2 * total)) / (1 + z * z / total)
    margin = z * math.sqrt(share * (1 - share) / total + z * z / (4 * total * total)) / (1 + z * z / total)
    return f"{100 * share:.1f}% ({100 * max(0.0, middle - margin):.1f} to {100 * min(1.0, middle + margin):.1f})"


def count(rows: list[dict], tool: str, test) -> int:
    return sum(row["tools"][tool]["outcome"] != "refused" and test(row, row["tools"][tool]) for row in rows)


def figures(rows: list[dict]) -> dict:
    """All counts for a set of patches."""
    data: dict = {"patches": len(rows), "groups": {}, "applied": {}, "applied, but nothing changed": {}}
    for group in GROUPS:
        members = [row for row in rows if row["group"] == group]
        data["groups"][group] = {"patches": len(members)} | {
            tool: dict(sorted(collections.Counter(row["tools"][tool]["outcome"] for row in members).items()))
            for tool in TOOLS}
    clear = [row for row in rows if row["group"] == CLEAR]
    data["right, share of the patches that quote the file in one place"] = {
        tool: wilson(count(clear, tool, lambda _, made: made["outcome"].startswith("right")), len(clear)) for tool in TOOLS}
    for tool in TOOLS:
        data["applied"][tool] = count(rows, tool, lambda _, made: True)
        data["applied, but nothing changed"][tool] = count(rows, tool, lambda _, made: made["changes nothing"])
    data["applied, share of all patches"] = {tool: wilson(data["applied"][tool], len(rows)) for tool in TOOLS}
    data["leaves a Python file that does not parse"] = {tool: {
        "all patches applied": count(rows, tool, lambda _, made: made["breaks Python"]),
        "patches that quote the file in one place": count(clear, tool, lambda _, made: made["breaks Python"]),
        "of these, as the patch asks": count(clear, tool, lambda row, made: made["breaks Python"] and row["asks for broken Python"]),
    } for tool in TOOLS}
    plain = [row for row in rows if row["tools"][GIT]["outcome"] != "refused"]
    data["patches that git apply accepts as they are"] = {"patches": len(plain)} | {
        f"{tool}, the same files": count(plain, tool, lambda _, made: made["same files as git apply"]) for tool in (GNU, OURS)}
    both = [row for row in rows if all(row["tools"][tool]["outcome"] != "refused" for tool in (GNU, OURS))]
    data["patches that GNU patch and brillQ Patch apply"] = {
        "patches": len(both), "the same files": sum(row["same files"] for row in both)}
    solved = [row for row in rows if row["resolved"]]
    data["patches that solved the task in the published evaluation"] = {"patches": len(solved)} | {
        tool: count(solved, tool, lambda _, made: made["same files as git apply"]) for tool in TOOLS}
    return data


def by_hand(rows: list[dict]) -> dict:
    """The verdicts in read_by_hand.json, after checking that they are about the cases the rule draws.

    The plain reading says nothing about these two groups. Per tool, up to ``SAMPLE`` of the patches of the
    held-out half that it applied are drawn by the hash of their name.
    """
    notes = json.loads((HERE / "read_by_hand.json").read_text(encoding="utf-8"))
    summary: dict[str, dict] = {}
    for group in (MISQUOTED, DOUBT):
        for tool in (GNU, *LIBRARIES, OURS):
            applied = {f"{row['model']}/{row['instance']}": row["tools"][tool]["breaks Python"] for row in rows
                       if row["half"] == "held out" and row["group"] == group and row["tools"][tool]["outcome"] != "refused"}
            drawn = sorted(applied, key=lambda name: hashlib.sha256(name.encode()).hexdigest())[:SAMPLE]
            verdicts = notes[group][tool]
            if sorted(drawn) != sorted(verdicts):
                print(f"read_by_hand.json is not about the patches that {tool} applies ({group}):",
                      sorted(set(drawn) ^ set(verdicts)), file=sys.stderr)
            tally = collections.Counter(verdict.split(":")[0] for name, verdict in verdicts.items() if name in drawn)
            bad = sum(tally[verdict] for verdict in ("wrong place", "wrong depth", "part left out", "more than asked"))
            summary.setdefault(group, {})[tool] = {
                "applied": len(applied), "read": len(drawn), **dict(sorted(tally.items())),
                "not as the patch asks, share of those read": wilson(bad, len(drawn)),
                "leaves a Python file that does not parse, of those read": sum(applied[name] for name in drawn)}
    return summary


def collect(rows: list[dict], counts: dict) -> dict:
    damage = collections.Counter(kind for row in rows for kind in row["damage"])
    checks = collections.Counter(f"{row['official']}; git apply here {'works' if row['tools'][GIT]['outcome'] != 'refused' else 'fails'}"
                                 for row in rows)
    return {
        "question": "Do patches that language models wrote as text get applied, and is the result what the patch asks for?",
        "sources": [
            *({"name": f"SWE-bench Lite, retrieval baseline of {model}: all_preds.jsonl and evaluation logs",
               "url": OWNER + name, "commit": commit, "licence": "none stated"} for model, (name, commit) in SUBMISSIONS.items()),
            *({"name": f"{project}, the files named by the patches", "url": f"https://github.com/{project}",
               "commit": "the base commit of each instance, as the evaluation logs name it", "licence": licence}
              for project, licence in LICENCES.items()),
        ],
        "data": counts,
        "figures": {part: figures([row for row in rows if part in (row["half"], "all")]) for part in (*HALVES, "all")},
        "applied, by model": {model: {"patches": len(own), **{tool: count(own, tool, lambda _, made: True) for tool in TOOLS}}
                              for model in SUBMISSIONS if (own := [row for row in rows if row["model"] == model])},
        "what is wrong with the patches": {kind: number for kind, number in sorted(damage.items(), key=lambda item: (-item[1], item[0]))},
        "nothing wrong with the patch": sum(not row["damage"] and row["group"] == CLEAR for row in rows),
        "published evaluation and git apply here": dict(sorted(checks.items())),
        "held-out patches read by hand": by_hand(rows),
    }


def differences(old: object, new: object, where: str = "") -> list[str]:
    if isinstance(old, dict) and isinstance(new, dict):
        return [line for key in dict.fromkeys([*old, *new])
                for line in differences(old.get(key), new.get(key), f"{where} > {key}" if where else str(key))]
    return [] if old == new else [f"{where}: stored {old!r}, measured {new!r}"]


def table(rows: list[list[object]]) -> str:
    width = [max(len(str(row[at])) for row in rows) for at in range(len(rows[0]))]
    return "\n".join("  ".join(str(cell).ljust(width[at]) if not at else str(cell).rjust(width[at])
                               for at, cell in enumerate(row)) for row in rows)


def report(results: dict) -> str:
    parts = []
    for part in (*HALVES, "all"):
        data = results["figures"][part]
        rows: list[list[object]] = [[f"{part}: {data['patches']} patches", *TOOLS]]
        clear = data["groups"][CLEAR]
        rows.append(["applied as a whole", *(data["applied"][tool] for tool in TOOLS)])
        rows.append([f"{CLEAR}: {clear['patches']}", *[""] * len(TOOLS)])
        for outcome in ("right", "right, other white space", "wrong", "refused"):
            rows.append([f"    {outcome}", *(clear[tool].get(outcome, 0) for tool in TOOLS)])
        for group in GROUPS[1:]:
            own = data["groups"][group]
            rows.append([f"{group}: {own['patches']}, applied", *(own[tool].get("applied", 0) for tool in TOOLS)])
        rows.append(["applied, but nothing changed", *(data["applied, but nothing changed"][tool] for tool in TOOLS)])
        parts.append(table(rows))
    total = results["data"]["patches"]
    parts.append(table([["what is wrong with the patches (all)", "patches", "share"], *(
        [kind, number, f"{100 * number / total:.1f}%"] for kind, number in results["what is wrong with the patches"].items())]))
    for group, tools in results["held-out patches read by hand"].items():
        parts.append("\n".join([f"held out, {group}; read by hand", *(
            f"    {tool}: " + "; ".join(f"{key}: {value}" for key, value in tally.items()) for tool, tally in tools.items())]))
    return "\n\n".join(parts)


def show(cases: list[dict], name: str) -> int:
    """Print a patch, what it asks for and what each tool made of it."""
    for case in cases:
        if f"{case['model']}/{case['instance']}" == name:
            reading = Reading(case)
            print(case["patch"], f"\n# {reading.group}; {', '.join(sorted(reading.damage)) or 'nothing wrong'}")
            for tool in TOOLS:
                result = run_tool(tool, case)
                print(f"\n# {tool}: {'refused' if result is None else 'applied'}")
                for path, data in (result or {}).items():
                    old, new = (text.decode("utf-8", "replace").split("\n") for text in (case["files"].get(path, b""), data))
                    print("\n".join(difflib.unified_diff(old, new, f"a/{path}", f"b/{path}", lineterm="")))
            return 0
    print(f"there is no patch {name!r}; a name is a model and an instance, such as 'GPT-3.5/django__django-11583'")
    return 2


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--check", action="store_true", help="measure again and compare with results.json")
    parser.add_argument("--cache", type=Path, default=HERE / ".cache", help="folder for the downloads")
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 1, help="processes to use")
    parser.add_argument("--show", metavar="NAME", help="print one patch and what each tool makes of it")
    args = parser.parse_args()
    cases, counts = load(args.cache)
    if args.show:
        return show(cases, args.show)
    with multiprocessing.Pool(args.jobs) as pool:
        rows = pool.map(measure, cases, chunksize=8)
    results = collect(rows, counts)
    print(report(results))
    stored = HERE / "results.json"
    if args.check:
        changes = differences(json.loads(stored.read_text(encoding="utf-8")), results)
        print("\nThe figures are those in results.json." if not changes else
              "\nThe figures differ from results.json:\n" + "\n".join(changes))
        return 1 if changes else 0
    stored.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\nwritten to {stored}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

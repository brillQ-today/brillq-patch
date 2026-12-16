"""Compare brillQ Patch with git apply and GNU patch on damaged patches.

Each case takes a real Python source file, makes a small random edit, writes
the correct unified diff and then damages it the way models typically do.
Every tool applies the damaged patch to a fresh copy of the file. Outcomes:

* correct: the file equals the expected result;
* rejected: the file is unchanged (the tool refused);
* wrong: the file changed but differs from the expected result (silent damage).

Usage: python bench/run_bench.py [--cases 150] [--seed 7] [--out bench]
"""

from __future__ import annotations

import argparse
import difflib
import json
import random
import re
import shutil
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from brillq_patch import apply_to_dir

QUOTES = str.maketrans({"'": "\u2019", '"': "\u201d"})


def source_files() -> list[str]:
    stdlib = Path(sysconfig.get_paths()["stdlib"])
    texts = []
    for path in sorted(stdlib.glob("*.py")):
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        lines = text.count("\n")
        if 300 <= lines <= 4000 and "\r" not in text and "\t" not in text:
            texts.append(text)
    return texts


def make_edit(rng: random.Random, lines: list[str], at: int) -> list[str]:
    kind = rng.choice(["modify", "insert", "delete"])
    span = rng.randint(1, 3)
    new = list(lines)
    indent = re.match(r"\s*", lines[at]).group(0)
    if kind == "modify":
        for k in range(at, min(at + span, len(lines))):
            if lines[k].strip():
                new[k] = lines[k].rstrip("\n") + f"  # edited {rng.randint(100, 999)}\n"
            else:
                new[k] = f"{indent}pass  # filled {rng.randint(100, 999)}\n"
    elif kind == "insert":
        added = [f"{indent}_tmp_{rng.randint(1000, 9999)} = {k}\n" for k in range(span)]
        new[at:at] = added
    else:
        del new[at : at + span]
    return new


def unified(old: list[str], new: list[str]) -> str:
    return "".join(difflib.unified_diff(old, new, "a/f.py", "b/f.py", n=3))


def region_ok(lines: list[str], at: int, need: str) -> bool:
    window = lines[max(0, at - 3) : at + 6]
    if not lines[at].strip():
        return False
    if need == "quotes":
        return any(("'" in line or '"' in line) for line in window)
    if need == "indent":
        return all(line.startswith("        ") or not line.strip() for line in window)
    return True


NEEDS = {"smart_quotes": "quotes", "smart_quotes_all": "quotes", "indent_shift": "indent"}


def corrupt(rng: random.Random, kind: str, diff: str, old: list[str], new: list[str], at: int):
    """Return (patch text, file lines to patch, expected lines)."""
    lines = diff.splitlines(keepends=True)
    if kind == "none":
        return diff, old, new
    if kind == "wrong_line_numbers":
        shift = rng.choice([-1, 1]) * rng.randint(5, 50)

        def fix(match: re.Match) -> str:
            a, b = max(1, int(match.group(1)) + shift), max(1, int(match.group(3)) + shift)
            return f"@@ -{a},{match.group(2)} +{b},{match.group(4)} @@"

        return re.sub(r"@@ -(\d+),(\d+) \+(\d+),(\d+) @@", fix, diff), old, new
    if kind == "no_counts":
        return re.sub(r"^@@ .* @@", "@@ @@", diff, flags=re.M), old, new
    if kind == "wrong_counts":
        def recount(match: re.Match) -> str:
            return (f"@@ -{match.group(1)},{int(match.group(2)) + rng.randint(1, 2)} "
                    f"+{match.group(3)},{int(match.group(4)) + rng.randint(1, 2)} @@")
        return re.sub(r"@@ -(\d+),(\d+) \+(\d+),(\d+) @@", recount, diff), old, new
    if kind == "short_counts":
        # Models often leave out the trailing context and count one line too few.
        out, hunk = [], []

        def flush() -> None:
            if not hunk:
                return
            header, body = hunk[0], hunk[1:]
            while body and body[-1].startswith(" "):
                body.pop()
            old_n = sum(1 for x in body if x[:1] in " -")
            new_n = sum(1 for x in body if x[:1] in " +")
            if body and body[-1].startswith("+"):
                new_n -= 1
            elif body and body[-1].startswith("-"):
                old_n -= 1
            m = re.match(r"@@ -(\d+),\d+ \+(\d+),\d+ @@", header)
            out.append(f"@@ -{m.group(1)},{old_n} +{m.group(2)},{new_n} @@\n" if m else header)
            out.extend(body)
            hunk.clear()

        for line in lines:
            if line.startswith("@@"):
                flush()
                hunk.append(line)
            elif hunk:
                hunk.append(line)
            else:
                out.append(line)
        flush()
        return "".join(out), old, new
    if kind == "fenced_prose":
        text = ("Here is the change you asked for:\n\n```diff\n" + diff +
                "```\n\n- updated the function\n- kept behaviour otherwise\n")
        return text, old, new
    if kind == "missing_headers":
        return "".join(line for line in lines if not line.startswith(("--- ", "+++ "))), old, new
    if kind == "missing_context_space":
        out = [line[1:] if line.startswith(" ") else line for line in lines]
        return "".join(out), old, new
    if kind == "trailing_whitespace":
        out = []
        for line in lines:
            if line.startswith(" ") and line.strip() and rng.random() < 0.5:
                line = line.rstrip("\n") + "   \n"
            out.append(line)
        return "".join(out), old, new
    if kind == "smart_quotes":
        out = [line.translate(QUOTES) if line.startswith(" ") else line for line in lines]
        return "".join(out), old, new
    if kind == "smart_quotes_all":
        # A chat window curls every quote of the patch, in added lines too.
        out = [line if line.startswith(("--- ", "+++ ", "@@")) else line.translate(QUOTES) for line in lines]
        return "".join(out), old, new
    if kind == "indent_shift":
        out = []
        for line in lines:
            if line[:1] in " -+" and not line.startswith(("--- ", "+++ ")) and line[1:5] == "    ":
                line = line[0] + line[5:]
            out.append(line)
        return "".join(out), old, new
    if kind == "context_typo":
        out = list(lines)
        context = [i for i, line in enumerate(out) if line.startswith(" ") and len(line.strip()) > 12]
        if context:
            i = rng.choice(context)
            pos = rng.randint(3, len(out[i]) - 3)
            out[i] = out[i][:pos] + out[i][pos + 1 :]
        return "".join(out), old, new
    if kind == "stale_file":
        offset = max(0, at - rng.randint(20, 60))
        extra = [f"# unrelated line {k}\n" for k in range(rng.randint(2, 5))]
        stale_old = old[:offset] + extra + old[offset:]
        stale_new = new[:offset] + extra + new[offset:]
        return diff, stale_old, stale_new
    if kind in ("duplicate_block", "duplicate_wrong_lines"):
        block = old[max(0, at - 3) : at + 6]
        dup_old = [*old, "\n", *block]
        dup_new = [*new, "\n", *block]
        text = diff
        if kind == "duplicate_wrong_lines":
            text, _, _ = corrupt(rng, "wrong_line_numbers", diff, old, new, at)
        return text, dup_old, dup_new
    if kind == "similar_block_typo":
        block = old[max(0, at - 3) : at + 6]
        twin = [line.replace("(", "( ", 1) if "(" in line else line for line in block]
        dup_old = [*old, "\n", *twin]
        dup_new = [*new, "\n", *twin]
        text, _, _ = corrupt(rng, "context_typo", diff, old, new, at)
        return text, dup_old, dup_new
    if kind == "crlf_patch":
        return diff.replace("\n", "\r\n"), old, new
    raise ValueError(kind)


KINDS = [
    "none", "wrong_line_numbers", "no_counts", "wrong_counts", "fenced_prose",
    "missing_headers", "missing_context_space", "trailing_whitespace", "smart_quotes",
    "indent_shift", "context_typo", "stale_file", "duplicate_block",
    "duplicate_wrong_lines", "similar_block_typo", "crlf_patch", "short_counts", "smart_quotes_all",
]


def run_tool(tool: str, workdir: Path, patch: str, start: str) -> str:
    target = workdir / "f.py"
    target.write_text(start, encoding="utf-8")
    patch_file = workdir.parent / f"{workdir.name}.diff"
    patch_file.write_text(patch, encoding="utf-8", newline="")
    if tool == "brillq-patch":
        apply_to_dir(workdir, patch, default_path="f.py")
    elif tool == "git apply":
        subprocess.run(["git", "apply", "--recount", "--ignore-whitespace", str(patch_file)],
                       cwd=workdir, capture_output=True, timeout=30)
    elif tool == "GNU patch":
        has_header = "+++ " in patch
        cmd = ["patch", "--batch", "--forward", "--no-backup-if-mismatch", "-r", "-", "-s"]
        cmd += ["-p1", "-i", str(patch_file)] if has_header else ["f.py", "-i", str(patch_file)]
        subprocess.run(cmd, cwd=workdir, capture_output=True, timeout=30)
    for leftover in workdir.iterdir():
        if leftover.name != "f.py":
            if leftover.is_dir():
                shutil.rmtree(leftover)
            else:
                leftover.unlink()
    return target.read_text(encoding="utf-8") if target.exists() else ""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=int, default=150)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--out", default=str(Path(__file__).resolve().parent))
    args = parser.parse_args()
    rng = random.Random(args.seed)
    sources = source_files()
    tools = ["brillq-patch", "git apply", "GNU patch"]
    tally = {kind: {tool: {"correct": 0, "rejected": 0, "wrong": 0} for tool in tools} for kind in KINDS}
    with tempfile.TemporaryDirectory() as tmp:
        dirs = {tool: Path(tmp) / f"w{i}" for i, tool in enumerate(tools)}
        for path in dirs.values():
            path.mkdir()
        for kind in KINDS:
            made = 0
            while made < args.cases:
                text = rng.choice(sources)
                old = text.splitlines(keepends=True)
                at = rng.randint(10, len(old) - 20)
                if not region_ok(old, at, NEEDS.get(kind, "")):
                    continue
                new = make_edit(rng, old, at)
                if new == old:
                    continue
                diff = unified(old, new)
                if kind == "smart_quotes_all" and not any(
                        line.startswith("+") and not line.startswith("+++") and ("'" in line or '"' in line)
                        for line in diff.splitlines()):
                    continue
                patch, start, expected = corrupt(rng, kind, diff, old, new, at)
                start_text, expected_text = "".join(start), "".join(expected)
                for tool in tools:
                    result = run_tool(tool, dirs[tool], patch, start_text)
                    if result == expected_text:
                        outcome = "correct"
                    elif result == start_text:
                        outcome = "rejected"
                    else:
                        outcome = "wrong"
                    tally[kind][tool][outcome] += 1
                made += 1
    out = Path(args.out)
    (out / "results.json").write_text(json.dumps(
        {"cases_per_kind": args.cases, "seed": args.seed, "python": sys.version.split()[0],
         "results": tally}, indent=2), encoding="utf-8")
    rows = ["| Damage | " + " | ".join(tools) + " |", "|---|" + "---|" * len(tools)]
    totals = {tool: {"correct": 0, "rejected": 0, "wrong": 0} for tool in tools}
    for kind in KINDS:
        cells = []
        for tool in tools:
            data = tally[kind][tool]
            for key in data:
                totals[tool][key] += data[key]
            cells.append(f"{data['correct']} / {data['rejected']} / {data['wrong']}")
        rows.append(f"| {kind.replace('_', ' ')} | " + " | ".join(cells) + " |")
    cells = [f"**{totals[t]['correct']} / {totals[t]['rejected']} / {totals[t]['wrong']}**" for t in tools]
    rows.append("| **all** | " + " | ".join(cells) + " |")
    table = "\n".join(rows)
    (out / "results.md").write_text(table + "\n", encoding="utf-8")
    print(table)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

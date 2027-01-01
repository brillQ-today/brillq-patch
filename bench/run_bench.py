"""Compare brillQ Patch with other tools on damaged patches.

Each case takes a real Python source file, makes a small random edit, writes
the correct unified diff and then damages it the way models typically do.
Every tool applies the damaged patch to a fresh copy of the file. Outcomes:

* correct: the file equals the expected result;
* rejected: the file is unchanged (the tool refused);
* wrong: the file changed but differs from the expected result (silent damage).

Every seed draws its own files, places, edits and damage, and every kind of damage starts anew from the
seed, so one row of the table can be repeated by itself:

    python bench/run_bench.py                                                all kinds of damage, five seeds
    python bench/run_bench.py --kinds indent_shift --seeds 7 --out /tmp      one kind and one seed, results elsewhere

git apply and GNU patch take part as programs of the system, mpatch and purepatch when they are installed:

    pip install mpatch purepatch

The files are those of the installed Python, so another build gives slightly different counts. At the end the
script names every case in which brillQ Patch changed a file in a wrong way, and counts how often its changes
were right at each level of confidence.
"""

from __future__ import annotations

import argparse
import contextlib
import difflib
import importlib.metadata
import importlib.util
import json
import multiprocessing
import os
import random
import re
import shutil
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from brillq_patch import __version__, apply_to_dir

QUOTES = str.maketrans({"'": "\u2019", '"': "\u201d"})
SEEDS = [4242, 1, 2, 3, 4]
OURS = "brillQ Patch"
TOOLS = [OURS, *(name for name in ("mpatch", "purepatch") if importlib.util.find_spec(name)), "git apply", "GNU patch"]
OUTCOMES = ("correct", "rejected", "wrong")
LEVELS = {"1.00": 1.0, "0.98 and 0.99": 0.98, "0.95 to 0.97": 0.95, "0.90 to 0.94": 0.9, "below 0.90": 0.0}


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


NEEDS = {
    "smart_quotes": "quotes", "smart_quotes_all": "quotes", "indent_shift": "indent",
    "indent_shift_wrong_lines": "indent", "indent_shift_no_counts": "indent", "indent_shift_twin": "indent",
}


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
    if kind in ("indent_shift_wrong_lines", "indent_shift_no_counts"):
        text, _, _ = corrupt(rng, "indent_shift", diff, old, new, at)
        return corrupt(rng, kind.removeprefix("indent_shift_").replace("wrong_lines", "wrong_line_numbers"),
                       text, old, new, at)
    if kind == "indent_shift_twin":
        # The shifted lines read exactly like a place of the file that is one level less deep.
        twin = [line.removeprefix("    ") for line in old[max(0, at - 3) : at + 6]]
        text, _, _ = corrupt(rng, "indent_shift", diff, old, new, at)
        return text, [*old, "\n", *twin], [*new, "\n", *twin]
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


KINDS = {
    "none": "none",
    "wrong_line_numbers": "wrong line numbers",
    "no_counts": "no numbers in @@ lines",
    "wrong_counts": "wrong counts",
    "fenced_prose": "Markdown fence and prose",
    "missing_headers": "missing file headers",
    "missing_context_space": "context lines without leading space",
    "trailing_whitespace": "trailing whitespace",
    "smart_quotes": "typographic quotes in context lines",
    "smart_quotes_all": "typographic quotes in every line, added lines too",
    "indent_shift": "indentation shifted",
    "indent_shift_wrong_lines": "indentation shifted and wrong line numbers",
    "indent_shift_no_counts": "indentation shifted, no numbers in @@ lines",
    "indent_shift_twin": "indentation shifted, and the shifted lines stand elsewhere",
    "context_typo": "typo in a context line",
    "stale_file": "file changed since the diff",
    "duplicate_block": "duplicated block",
    "duplicate_wrong_lines": "duplicated block and wrong line numbers",
    "similar_block_typo": "similar block and a typo",
    "crlf_patch": "CRLF patch for an LF file",
    "short_counts": "no trailing context and counts one line short",
}


def in_memory(tool: str, patch: str, start: str) -> str:
    """The two other libraries, called the way their documentation shows for one text; a refusal is an exception."""
    with contextlib.suppress(Exception):
        if tool == "mpatch":
            import mpatch

            return mpatch.patch_content(patch, original=start)
        import purepatch

        return purepatch.apply(patch, start)
    return start


def run_tool(tool: str, workdir: Path, patch: str, start: str) -> tuple[str, float | None]:
    """The file as the tool leaves it, and how certain brillQ Patch was of its change."""
    if tool in ("mpatch", "purepatch"):
        return in_memory(tool, patch, start), None
    sure = None
    target = workdir / "f.py"
    target.write_text(start, encoding="utf-8")
    patch_file = workdir.parent / f"{workdir.name}.diff"
    patch_file.write_text(patch, encoding="utf-8", newline="")
    if tool == OURS:
        sure = apply_to_dir(workdir, patch, default_path="f.py").confidence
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
    return target.read_text(encoding="utf-8") if target.exists() else "", sure


def measure(job: tuple[int, str, int]) -> tuple[dict[str, dict[str, int]], list[str], dict[str, dict[str, int]]]:
    """One kind of damage with one seed: the outcomes of every tool, where brillQ Patch did damage, and how
    often its changes were right at each level of confidence."""
    seed, kind, cases = job
    rng = random.Random(f"{seed} {kind}")
    sources = source_files()
    tally = {tool: dict.fromkeys(OUTCOMES, 0) for tool in TOOLS}
    levels = {level: dict.fromkeys(OUTCOMES, 0) for level in LEVELS}
    damaged = []
    with tempfile.TemporaryDirectory() as tmp:
        dirs = {tool: Path(tmp) / f"w{i}" for i, tool in enumerate(TOOLS)}
        for path in dirs.values():
            path.mkdir()
        made = 0
        while made < cases:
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
            made += 1
            for tool in TOOLS:
                result, sure = run_tool(tool, dirs[tool], patch, start_text)
                outcome = ("correct" if result == expected_text else
                           "rejected" if result == start_text else "wrong")
                tally[tool][outcome] += 1
                if sure is not None and outcome != "rejected":
                    levels[next(level for level, least in LEVELS.items() if sure >= least)][outcome] += 1
                if tool == OURS and outcome == "wrong":
                    damaged.append(f"seed {seed}, {kind}, case {made}: line {at + 1} of {file_name(text)}")
    return tally, damaged, levels


def file_name(text: str) -> str:
    stdlib = Path(sysconfig.get_paths()["stdlib"])
    return next(path.name for path in sorted(stdlib.glob("*.py")) if path.read_bytes() == text.encode("utf-8"))


def add_up(tallies: list[dict[str, int]]) -> dict[str, int]:
    return {outcome: sum(tally[outcome] for tally in tallies) for outcome in OUTCOMES}


def versions() -> dict[str, str]:
    """The version of every tool that takes part."""
    found = {OURS: __version__}
    for tool in TOOLS[1:]:
        if tool in ("mpatch", "purepatch"):
            found[tool] = importlib.metadata.version(tool)
        elif shutil.which("patch" if tool == "GNU patch" else "git"):
            command = ["patch", "--version"] if tool == "GNU patch" else ["git", "--version"]
            found[tool] = subprocess.run(command, capture_output=True, text=True).stdout.splitlines()[0].split()[-1]
    return found


def table(first: str, rows: dict[str, dict[str, dict[str, int]]]) -> str:
    """A row for each kind of damage or each seed: right / refused / wrong, the wrong ones in bold."""
    tools = list(next(iter(rows.values())))

    def cells(row: dict[str, dict[str, int]]) -> str:
        return " | ".join(" / ".join(f"**{row[tool][outcome]:,}**" if outcome == "wrong" and row[tool][outcome] else
                                     f"{row[tool][outcome]:,}" for outcome in OUTCOMES) for tool in tools)

    total = {tool: add_up([row[tool] for row in rows.values()]) for tool in tools}
    return "\n".join([
        f"| {first} | " + " | ".join(tools) + " |", "|---|" + "---|" * len(tools),
        *(f"| {KINDS.get(name, name)} | {cells(row)} |" for name, row in rows.items()),
        f"| **all** | {cells(total)} |",
    ])


def describe(results: dict) -> str:
    """The results as tables. The README shows them as they are."""
    sure = "\n".join(["| Confidence | right | wrong |", "|---|---|---|", *(
        f"| {level} | {row['correct']:,} | {row['wrong']:,} |" for level, row in results["by_confidence"].items())])
    return f"{table('Damage', results['results'])}\n\n{table('Random seed', results['by_seed'])}\n\n{sure}\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=int, default=150, help="cases for every kind of damage and seed")
    parser.add_argument("--seeds", type=int, nargs="+", default=SEEDS)
    parser.add_argument("--kinds", nargs="+", choices=KINDS, default=list(KINDS), metavar="KIND",
                        help=f"any of: {', '.join(KINDS)}")
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 1, help="processes to use")
    parser.add_argument("--out", default=str(Path(__file__).resolve().parent), help="folder for the results")
    args = parser.parse_args()
    jobs = [(seed, kind, args.cases) for seed in args.seeds for kind in args.kinds]
    with multiprocessing.Pool(args.jobs) as pool:
        done = dict(zip(jobs, pool.map(measure, jobs, chunksize=1)))
    by_kind = {kind: {tool: add_up([done[seed, kind, args.cases][0][tool] for seed in args.seeds])
                      for tool in TOOLS} for kind in args.kinds}
    by_seed = {str(seed): {tool: add_up([done[seed, kind, args.cases][0][tool] for kind in args.kinds])
                           for tool in TOOLS} for seed in args.seeds}
    damaged = [case for _, cases, _ in done.values() for case in cases]
    levels = {level: add_up([found[level] for _, _, found in done.values()]) for level in LEVELS}
    out = Path(args.out)
    results = {"cases_per_kind_and_seed": args.cases, "seeds": args.seeds, "python": sys.version.split()[0],
               "versions": versions(), "results": by_kind, "by_seed": by_seed, "by_confidence": levels,
               "wrong_with_brillq_patch": damaged}
    (out / "results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    text = describe(results)
    (out / "results.md").write_text(text, encoding="utf-8")
    print(text)
    print("\n".join(["Changed in a wrong way by brillQ Patch:", *damaged] if damaged else
                    ["brillQ Patch changed no file in a wrong way."]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

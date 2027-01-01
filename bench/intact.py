"""Do the tools leave an undamaged patch as it is?

A tool that repairs patches can also repair what is not broken: a non-breaking space that was meant, a
quotation mark that belongs to a text, a line end. So git and diff write patches here about changes in
which every character counts, with three, one and no lines of context, and about files that are made,
moved and deleted. Every tool applies every patch twice, each time to a fresh folder:

* to the files that the patch was made from;
* to the same files after four lines were added at their top.

Right means that every file has exactly the content it should have, refused that no file was touched, and
wrong is everything else. mpatch and purepatch take part when they are installed.

    python bench/intact.py            run every tool, print the table and write bench/intact_results.json
    python bench/intact.py --list     name every patch that a tool does not apply right as well
    python bench/intact.py --make     write bench/intact.json anew, with the git and the diff of this machine
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from brillq_patch import Options, apply_to_dir

HERE = Path(__file__).resolve().parent
PATCHES = HERE / "intact.json"
OUTCOMES = ("right", "refused", "wrong")
Files = dict[str, str]

NB, NARROW, JOIN, APART, NO_WIDTH, WIDE = "\u00a0", "\u202f", "\u200d", "\u200c", "\u200b", "\u3000"
PY = '''import os


def load(path):
    """Read a file."""
    with open(path) as handle:
        return handle.read()


def title(name):
    # the name as it is shown
    return name.strip()


def price(value):
    return f"{value:.2f} EUR"


class Report:
    def __init__(self, rows):
        self.rows = rows

    def total(self):
        return sum(self.rows)
'''
MD = '''# About

The first paragraph.

The second paragraph, a little longer than the first.

- one point
- another point

The last sentence.
'''
FR = f"Bonjour.\n\nLe prix est de 10{NB}000{NARROW}€.\n\n«{NB}Merci{NB}»\n\nAu revoir.\n"
JA = f"はじめに{WIDE}本文\n二行目\n三行目\n"
MAKE = "all: build\n\nbuild:\n\tcc -o app app.c\n\nclean:\n\trm -f app\n"
SQL = "-- first\nSELECT 1;\n-- second\nSELECT 2;\n-- third\nSELECT 3;\n"
SAME = "item\nvalue = 1\nend\n\n" * 3
SPACED = MD.replace("first paragraph.", "first paragraph.  ")
TEN = "".join(f"line {number} of the text\n" for number in range(30))
LONGER = TEN.replace("line 7 of the text", "line seven\nand one more").replace("line 22 of the text\n", "")
OLD = {"src/app.py": "def one():\n    return 1\n\n\ndef two():\n    return 2\n", "README.md": "# Title\n\nText.\n"}
NEW = {"src/app.py": OLD["src/app.py"].replace("return 2", "return 22"), "README.md": "# Title\n\nOther text.\n",
       "src/new.py": "x = 1\n"}
LESS = {"src/app.py": NEW["src/app.py"]}
BINARY = "\x00\x01\udcff" * 40


def changes() -> Iterator[tuple[str, Files, Files]]:
    """What is changed, the files before and the files after it."""

    def one(what: str, text: str, old: str, new: str, file: str = "a.txt") -> tuple[str, Files, Files]:
        assert old in text, what
        return what, {file: text}, {file: text.replace(old, new, 1)}

    yield one("non-breaking space in a comment", PY, "as it is shown", f"as it is shown, 10{NB}000 times", "a.py")
    yield one("non-breaking space in a text", MD, "first paragraph.", f"first paragraph, 10{NB}000 words.", "a.md")
    yield one("narrow non-breaking space", MD, "The last sentence.", f"The{NARROW}last sentence.", "a.md")
    yield one("space becomes non-breaking", MD, "The second", f"The{NB}second", "a.md")
    yield one("non-breaking space becomes plain", FR, f"10{NB}000", "10 000", "a.md")
    yield one("line next to a non-breaking space", FR, "Au revoir.", "Au revoir et merci.", "a.md")
    yield one("line like others with such spaces", FR, "Au revoir.", f"Il reste 3{NB}jours.\n\nAu revoir.", "a.md")
    yield one("ideographic space added", "一行目\n二行目\n三行目\n", "二行目", f"二行目{WIDE}追記")
    yield one("ideographic space kept", JA, "三行目", "三行目です")
    yield one("ideographic space becomes plain", JA, f"はじめに{WIDE}", "はじめに ")
    yield one("quotation marks in a text", MD, "first paragraph", "\u201efirst\u201d paragraph", "a.md")
    yield one("quotation marks inside plain ones", PY, '"""Read a file."""', '"""Read a \u201cfile\u201d."""', "a.py")
    yield one("apostrophe in a comment", PY, "as it is shown", "as it\u2019s shown", "a.py")
    yield one("plain quotes become curled", 'Say "yes" or "no".\nThen wait.\n', '"yes"', "\u201cyes\u201d")
    yield one("curled quotes become plain", "Say \u201cyes\u201d or \u201cno\u201d.\nThen wait.\n", "\u201cyes\u201d", '"yes"')
    yield one("guillemets", MD, "The last sentence.", f"«{NB}The end{NB}»", "a.md")
    yield one("em dash", MD, "The first paragraph.", "The first \u2014 and short \u2014 paragraph.", "a.md")
    yield one("hyphen becomes an en dash", "pages 10-20\npages 30-40\n", "10-20", "10\u201320")
    yield one("minus sign", "delta 5\ndelta 6\n", "delta 5", "delta \u22125")
    yield one("ellipsis", MD, "The last sentence.", "The last sentence\u2026", "a.md")
    yield one("dots become an ellipsis", "Wait...\nGo on...\n", "Wait...", "Wait\u2026")
    yield one("emoji made of several", MD, "The last", f"\U0001F468{JOIN}\U0001F469{JOIN}\U0001F467 The last", "a.md")
    yield one("Persian word with a non-joiner", MD, "- another point", f"- می{APART}خواهم", "a.md")
    yield one("space without width added", MD, "last sentence", f"last{NO_WIDTH}sentence", "a.md")
    yield one("space without width removed", f"a{NO_WIDTH}b\nc\nd\n", f"a{NO_WIDTH}b", "ab")
    yield one("accent written in another way", "Ęśąż cafe\u0301\nnext\n", "cafe\u0301", "caf\u00e9")
    yield one("spaces at the end of a line added", MD, "first paragraph.", "first paragraph.  ", "a.md")
    yield one("spaces at the end of a line removed", SPACED, "paragraph.  ", "paragraph.", "a.md")
    yield one("line next to spaces at the end of a line", SPACED, "The second", "The third", "a.md")
    yield one("blank line made of spaces", PY, "= rows\n", "= rows\n        \n        self.done = False\n", "a.py")
    yield one("tab before a command", MAKE, "\trm -f app\n", "\trm -f app\n\trm -f *.o\n", "Makefile")
    yield one("tab becomes spaces", MAKE, "\trm -f app\n", "    rm -f app\n", "Makefile")
    yield one("line moved to the right", PY, "        return handle.read()", "            return handle.read()", "a.py")
    yield one("line moved to the left", PY, "    return name.strip()", "  return name.strip()", "a.py")
    yield one("blank lines added", PY, "class Report:", "\n\n\nclass Report:", "a.py")
    yield one("blank lines removed", PY, "\n\n\nclass Report:", "\nclass Report:", "a.py")
    yield one("file with Windows line ends", "one\r\ntwo\r\nthree\r\n", "two", "2")
    yield "Windows line ends removed", {"a.txt": "one\r\ntwo\r\n"}, {"a.txt": "one\ntwo\n"}
    yield "Windows line ends added", {"a.txt": "one\ntwo\n"}, {"a.txt": "one\r\ntwo\r\n"}
    yield one("one line gets another end", "one\ntwo\nthree\n", "two\n", "two\r\n")
    yield one("file with both line ends", "one\r\ntwo\nthree\r\nfour\n", "two", "2")
    yield "last newline removed", {"a.txt": "one\ntwo\n"}, {"a.txt": "one\ntwo"}
    yield "last newline added", {"a.txt": "one\ntwo"}, {"a.txt": "one\ntwo\n"}
    yield one("file without a last newline", "one\ntwo\nthree", "two", "2")
    yield one("last line of a file without a last newline", "one\ntwo\nthree", "three", "3")
    yield one("form feed added", PY, "class Report:", "\x0cclass Report:", "a.py")
    yield one("line next to a form feed", PY.replace("class", "\x0c\nclass"), "class Report:", "class Sheet:", "a.py")
    yield one("line separator inside a line", "one\ntwo\nthree\n", "two", "tw\u2028o")
    yield one("line next to a next-line character", "one\x85 1\ntwo\nthree\n", "two", "2")
    yield one("carriage return inside a line", "one\ntwo\nthree\n", "two", "tw\ro")
    yield one("vertical tab and file separator", "a\x0bb\nc\x1cd\ne\n", "c\x1cd", "c\x1cD")
    yield one("removed line that begins with two dashes", SQL, "-- second\n", "", "a.sql")
    yield one("added line that begins with two plus signs", "one\ntwo\nthree\n", "two", "++ b/two\ntwo")
    yield one("line like the header of a hunk", "one\ntwo\nthree\n", "two", "@@ -1,2 +1,2 @@\ntwo")
    yield one("line like the header of a file", "one\n-- a/x.txt\ntwo\nthree\n", "-- a/x.txt", "-- a/y.txt")
    yield one("a diff inside a text", MD, "The last", "```diff\n--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\n+b\n```\n\nThe last", "a.md")
    yield one("a search block inside a text", MD, "The last", "<<<<<<< SEARCH\na\n=======\nb\n>>>>>>> REPLACE\n\nThe last", "a.md")
    yield one("another patch inside a text", MD, "The last", "*** Begin Patch\n*** Update File: x\n*** End Patch\n\nThe last", "a.md")
    yield one("code block added to a text", MD, "The first paragraph.", "```python\nprint(1)\n```", "a.md")
    yield one("line that begins with a backslash", "one\ntwo\nthree\n", "two", "\\ No newline at end of file\ntwo")
    yield "the last of three equal blocks", {"a.txt": SAME}, {"a.txt": SAME[: SAME.rindex("= 1")] + "= 2\nend\n\n"}
    yield "empty file made", {"b.txt": "x\n"}, {"b.txt": "x\n", "a.txt": ""}
    yield "empty file deleted", {"b.txt": "x\n", "a.txt": ""}, {"b.txt": "x\n"}
    yield "file made in another folder", {"b.txt": "x\n"}, {"b.txt": "x\n", "src/new/a.txt": f"one{NB}\ntwo"}
    yield "file deleted", {"b.txt": "x\n", "a.txt": "one\ntwo\n"}, {"b.txt": "x\n"}
    yield "file moved", {"a.txt": TEN}, {"c.txt": TEN}
    yield "file moved and changed", {"a.txt": TEN}, {"d/c.txt": LONGER}
    yield "everything removed", {"a.txt": "one\ntwo\n"}, {"a.txt": ""}
    yield "empty file filled", {"a.txt": ""}, {"a.txt": "one\ntwo\n"}
    yield "line between two blank lines", {"a.txt": "\n\n"}, {"a.txt": "\none\n\n"}
    twins = {"_config.yml": "a: 1\nb: 2\n", "config.yml": "a: 1\nb: 2\n"}
    yield "name with an underscore in front", twins, {**twins, "_config.yml": "a: 1\nb: 3\n"}
    twins = dict.fromkeys(("pkg/__init__.py", "pkg/init__.py", "pkg/init.py"), "x = 1\n")
    yield "name with two underscores", twins, {**twins, "pkg/__init__.py": "x = 2\n"}
    yield one("name with a space", "one\ntwo\n", "two", "2", "my file.txt")
    yield one("name in other letters", "one\ntwo\n", "two", "2", "żółć.txt")
    yield one("name with a quotation mark", "one\ntwo\n", "two", "2", 'a"b.txt')
    yield "folder that is called a", {"a/x.txt": "one\n", "x.txt": "one\n"}, {"a/x.txt": "two\n", "x.txt": "one\n"}
    yield "several files", {"a": "1\n", "b": "2\n", "c": "3\n"}, {"a": "one\n", "b": "two\n", "d": "4\n"}
    yield one("file with a byte order mark", "\ufeffone\ntwo\n", "two", "2")
    yield "byte order mark added", {"a.txt": "one\ntwo\n"}, {"a.txt": "\ufeffone\ntwo\n"}
    yield "byte order mark removed", {"a.txt": "\ufeffone\ntwo\n"}, {"a.txt": "one\ntwo\n"}
    yield "first and last line", {"a.txt": TEN}, {"a.txt": "first\n" + TEN[TEN.index("\n") + 1 : TEN.rindex("line")] + "last\n"}


def forms() -> Iterator[tuple[str, Files, Files, list[str], dict[str, list[str]]]]:
    """Other forms of a patch: what it is, the files, the command that writes it, and which files are programs."""
    one = {"a.txt": TEN}, {"a.txt": LONGER}
    marks = ["-c", "diff.mnemonicPrefix=true", "diff"]
    yield "git diff --no-prefix", OLD, NEW, ["diff", "--no-prefix"], {}
    yield "git with i/ and w/", OLD, NEW, marks, {}
    yield "git with c/ and i/", OLD, NEW, [*marks, "--cached"], {}
    yield "git with c/ and w/", OLD, NEW, [*marks, "HEAD"], {}
    yield "git with c/ and w/, file deleted", OLD, LESS, [*marks, "HEAD"], {}
    yield "git with c/ and i/, file moved", {"a.txt": TEN}, {"d/b.txt": LONGER}, [*marks, "--cached", "-M"], {}
    yield "git with other prefixes", OLD, NEW, ["diff", "--src-prefix=before/", "--dst-prefix=after/"], {}
    yield "git diff --full-index", OLD, NEW, ["diff", "--full-index"], {}
    yield "git diff -W", OLD, NEW, ["diff", "-W"], {}
    yield "git diff -U10", *one, ["diff", "-U10"], {}
    yield "git diff --patience", *one, ["diff", "--patience"], {}
    yield "git diff --inter-hunk-context", *one, ["diff", "--inter-hunk-context=20"], {}
    yield "git diff with a summary", OLD, NEW, ["diff", "--patch-with-stat", "--summary"], {}
    yield "git diff with raw lines", OLD, NEW, ["diff", "--patch-with-raw"], {}
    yield "git show", OLD, NEW, ["show"], {}
    yield "git log -p", OLD, NEW, ["log", "-p", "-1"], {}
    yield "git format-patch", OLD, NEW, ["format-patch", "-1", "--stdout"], {}
    yield "git format-patch, one file", *one, ["format-patch", "-1", "--stdout"], {}
    yield "file becomes a program", {"run": TEN}, {"run": TEN}, ["diff"], {"after": ["run"]}
    yield "file changed, becomes a program", *one, ["diff"], {"after": ["a.txt"]}
    yield "program changed, is none any more", *one, ["diff"], {"before": ["a.txt"]}
    yield "program changed", *one, ["diff"], {"before": ["a.txt"], "after": ["a.txt"]}
    yield "program made", {"b": "x\n"}, {"b": "x\n", "run": "#!/bin/sh\n"}, ["diff", "--cached"], {"after": ["run"]}
    yield "empty program made", {"b": "x\n"}, {"b": "x\n", "run": ""}, ["diff", "--cached"], {"after": ["run"]}
    yield "program deleted", {"run": TEN, "b": "x\n"}, {"b": "x\n"}, ["diff", "--cached"], {"before": ["run"]}
    yield "file moved, becomes a program", {"a": TEN}, {"b": TEN}, ["diff", "--cached", "-M"], {"after": ["b"]}
    yield "picture moved", {"a.bin": BINARY}, {"img/a.bin": BINARY}, ["diff", "--cached", "-M"], {}
    yield ("program moved, text changed", {"a.bin": BINARY, "t": "x\n"}, {"b.bin": BINARY, "t": "y\n"},
           ["diff", "--cached", "-M"], {"before": ["a.bin"], "after": ["b.bin"]})
    yield ("Latin-1 file changed", {"a.txt": "caf\udce9\nth\udce9\nlait\n"}, {"a.txt": "caf\udce9\nth\udce9 vert\nlait\n"},
           ["diff", "--text"], {})
    yield "Latin-1 file made", {"b": "x\n"}, {"b": "x\n", "a.txt": "caf\udce9\n"}, ["diff", "--cached", "--text"], {}
    yield "Latin-1 file deleted", {"b": "x\n", "a.txt": "caf\udce9\n"}, {"b": "x\n"}, ["diff", "--cached", "--text"], {}
    yield "Latin-1 becomes UTF-8", {"a.txt": "caf\udce9\nth\udce9\n"}, {"a.txt": "café\nthé\n"}, ["diff", "--text"], {}
    yield ("three files moved up", {f"{k}.txt": f"{k}\n" * 30 for k in "123"}, {f"{int(k) + 1}.txt": f"{k}\n" * 30 for k in "123"},
           ["diff", "--cached", "-M", "-B"], {})
    yield "file becomes a folder", {"a": "x\n"}, {"a/b": "y\n"}, ["diff", "--cached"], {}
    rows = TEN.replace("line", "row")
    yield ("two files change their names", {"a": TEN, "b": rows}, {"a": rows, "b": TEN}, ["diff", "--cached", "-B", "-M"], {})


def put(folder: Path, files: Files, programs: list[str]) -> None:
    for name, text in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8", "surrogateescape"))
        if name in programs:
            path.chmod(0o755)


def git(folder: Path, *command: str) -> str:
    settings = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
    fixed = ["-c", "core.autocrlf=false", "-c", "core.safecrlf=false", "-c", "user.name=A", "-c", "user.email=a@example.org"]
    dates = dict.fromkeys(("GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE"), "2026-01-01T12:00:00+00:00")
    done = subprocess.run(["git", *fixed, *command], cwd=folder, capture_output=True, check=True,
                          env={**os.environ, **settings, **dates})
    return done.stdout.decode("utf-8", "surrogateescape")


def written_by_git(before: Files, after: Files, commands: list[list[str]], programs: dict[str, list[str]]) -> list[str]:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        git(folder, "init", "-q")
        put(folder, before, programs.get("before", []))
        git(folder, "add", "-A")
        git(folder, "commit", "-qm", "before")
        for name in before:
            (folder / name).unlink()
        put(folder, after, programs.get("after", []))
        if commands[0][0] in ("show", "log", "format-patch"):
            git(folder, "add", "-A")
            git(folder, "commit", "-qm", "After it\n\nA message of several lines:\n- with a list\n+ and with a plus")
        elif "--cached" in commands[0]:
            git(folder, "add", "-A")
        else:
            git(folder, "add", "-AN")
        return [git(folder, *command) for command in commands]


def written_by_diff(before: Files, after: Files, old: str, new: str, *flags: str) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        put(Path(tmp, old), before, [])
        put(Path(tmp, new), after, [])
        for path in Path(tmp).rglob("*"):
            os.utime(path, (1_767_268_800, 1_767_268_800))
        done = subprocess.run(["diff", *flags, old, new], cwd=tmp, capture_output=True, env={**os.environ, "TZ": "UTC"})
        return done.stdout.decode("utf-8", "surrogateescape")


def make() -> list[dict[str, Any]]:
    """Let git and diff write every patch."""
    patches: list[dict[str, Any]] = []

    def add(what: str, before: Files, after: Files, patch: str, **more: object) -> None:
        patches.append({"what": what, "before": before, "after": after, "patch": patch, **more})

    for what, before, after in changes():
        contexts = (3, 1, 0)
        texts = written_by_git(before, after, [["diff", "--cached", f"-U{lines}"] for lines in contexts], {})
        for lines, patch in zip(contexts, texts):
            add(what, before, after, patch, context=lines)
    for what, before, after, command, programs in forms():
        add(what, before, after, *written_by_git(before, after, [command], programs), programs=programs)
    for what, after, old, new, *flags in (
        ("diff -ruN", NEW, "old", "new", "-ruN"), ("diff -ruN, file deleted", LESS, "old", "new", "-ruN"),
        ("diff -ruN of two versions", NEW, "app-1.0", "app-1.1", "-ruN"), ("diff -ruN of a and b", NEW, "a", "b", "-ruN"),
        ("diff -ruN with one line of context", NEW, "app.orig", "app", "-rN", "-U1"),
    ):
        add(what, OLD, after, written_by_diff(OLD, after, old, new, *flags))
    return patches


def grown(case: dict[str, Any]) -> dict[str, Any] | None:
    """The same patch for files that have got four lines at their top, None when there is no such file."""
    before, after = dict(case["before"]), dict(case["after"])
    names = [name for name in before if before[name] and after.get(name) and not (before[name] + after[name]).startswith("\ufeff")]
    for name in names:
        ending = "\r\n" if "\r\n" in before[name] and before[name].count("\r\n") == before[name].count("\n") else "\n"
        top = "".join(f"a line above, number {number}{ending}" for number in range(4))
        before[name], after[name] = top + before[name], top + after[name]
    return {**case, "before": before, "after": after} if names and "context" in case else None


def our(mode: str) -> Callable[[dict[str, Any], Path], object]:
    return lambda case, folder: apply_to_dir(folder, case["patch"], Options(mode=mode))


def program(*command: str) -> Callable[[dict[str, Any], Path], object]:
    def run(case: dict[str, Any], folder: Path) -> None:
        file = folder.parent / f"{folder.name}.diff"
        file.write_bytes(case["patch"].encode("utf-8", "surrogateescape"))
        level = "-p0" if "--no-prefix" in case["what"] else "-p1"
        zero = ["--unidiff-zero"] if command[0] == "git" and case.get("context") == 0 else []
        subprocess.run([*command, *zero, level, *(["-i"] if command[0] == "patch" else []), str(file)], cwd=folder, capture_output=True)

    return run


def tools() -> dict[str, Callable[[dict[str, Any], Path], object]]:
    """Every tool, called the way its documentation recommends for a patch of a whole folder."""
    found = {"brillQ Patch": our("repair"), "brillQ Patch, exact": our("exact")}
    with contextlib.suppress(ImportError):
        import mpatch

        found["mpatch"] = lambda case, folder: mpatch.apply_directory(case["patch"], folder, atomic=True)
    with contextlib.suppress(ImportError):
        import purepatch

        found["purepatch"] = lambda case, folder: purepatch.apply_files(case["patch"], root=str(folder))
    if shutil.which("git"):
        found["git apply"] = program("git", "apply")
    if shutil.which("patch"):
        found["GNU patch"] = program("patch", "--batch", "--forward", "--no-backup-if-mismatch", "-r", "-", "-s")
    return found


def content(folder: Path) -> dict[str, bytes]:
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in folder.rglob("*")
            if path.is_file() and path.suffix not in (".orig", ".rej")}


def outcome(case: dict[str, Any], tool: Callable[[dict[str, Any], Path], object]) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp, "project")
        folder.mkdir()
        put(folder, case["before"], case.get("programs", {}).get("before", []))
        start = content(folder)
        with contextlib.suppress(Exception):  # a tool refuses by an exception
            tool(case, folder)
        result = content(folder)
    wanted = {name: text.encode("utf-8", "surrogateescape") for name, text in case["after"].items()}
    return "right" if result == wanted else "refused" if result == start else "wrong"


def describe(table: dict[str, dict[str, Any]]) -> str:
    """The results as a table, the wrong ones in bold. The README shows it as it is."""
    tools = list(next(iter(table.values()))["results"])
    rows = [f"| {row['patches']} patches, {name} | " + " | ".join(
        " / ".join(f"**{counts[key]}**" if key == "wrong" and counts[key] else str(counts[key]) for key in OUTCOMES)
        for counts in row["results"].values()) + " |" for name, row in table.items()]
    return "\n".join(["| right / refused / wrong | " + " | ".join(tools) + " |", "|---|" + "---|" * len(tools), *rows])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--make", action="store_true", help="write the patches anew")
    parser.add_argument("--list", action="store_true", help="name every patch that a tool does not apply right")
    parser.add_argument("--out", type=Path, default=HERE, help="folder for the results")
    args = parser.parse_args()
    if args.make:
        PATCHES.write_text("[\n" + ",\n".join(json.dumps(case) for case in make()) + "\n]\n", encoding="utf-8")
    cases = [case for case in json.loads(PATCHES.read_text(encoding="utf-8")) if case["before"] != case["after"]]
    groups = {"the file is the one the patch was made from": cases,
              "the file has four more lines at its top": [later for case in cases if (later := grown(case))]}
    found = tools()
    table: dict[str, dict[str, Any]] = {}
    missed: list[str] = []
    for name, group in groups.items():
        table[name] = {"patches": len(group), "results": {}}
        for tool, run in found.items():
            results = [outcome(case, run) for case in group]
            count = Counter(results)
            table[name]["results"][tool] = {key: count[key] for key in OUTCOMES}
            missed += [f"{tool}, {name}: {case['what']} ({case.get('context', 3)} lines of context) {result}"
                       for case, result in zip(group, results) if result != "right"]
    (args.out / "intact_results.json").write_text(json.dumps(table, indent=2) + "\n", encoding="utf-8")
    print(describe(table))
    if args.list:
        print("\n" + "\n".join(missed))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""The built-in tour: a damaged patch from a model, what other tools do with it, and what this one does."""

from __future__ import annotations

import difflib
import re
import shutil
import subprocess
import tempfile
import textwrap
from pathlib import Path

from . import __version__
from ._console import (
    bad,
    clip,
    heading,
    ok,
    paint,
    quote,
    save_report,
    say,
    sym,
    title,
    try_it,
    verdict,
    welcome,
)
from .apply import apply_to_text
from .feedback import REPAIRS, _file_lines
from .model import PatchResult

NAME = "brillQ Patch"
TAGLINE = "Applies the patches models actually write. When in doubt, it changes nothing."
COMMANDS = [
    ("brillq-patch demo", "a short tour on built-in sample data, no setup needed"),
    ("brillq-patch check change.diff --root .", "report only, writes nothing"),
    ("brillq-patch apply change.diff --root .", "all changes or none"),
    ("brillq-patch undo back.json", "takes back what apply --backup back.json did"),
    ("brillq-patch --help", "every command and option"),
]
SOURCE = '''"""Price calculation for orders."""

VAT_RATE = 0.23


def net_total(items):
    total = 0.0
    for item in items:
        total += item["unit_price"] * item["quantity"]
    return round(total, 2)


def shipping_total(parcels):
    total = 0.0
    for parcel in parcels:
        total += parcel["weight_kg"] * 1.9
    return round(total, 2)


def discount(total, percent):
    if percent < 0 or percent > 100:
        raise ValueError("percent must be between 0 and 100")
    return round(total * (1 - percent / 100), 2)
'''
# What a model sent through a chat window: line numbers 35 off, a hunk header without
# counts, context lines without their leading space, every quote curled, prose around it.
MODEL_OUTPUT = '''Here is the change you asked for:

```diff
--- a/pricing.py
+++ b/pricing.py
@@ -41,6 +41,7 @@
 def net_total(items):
     total = 0.0
     for item in items:
-        total += item["unit_price"] * item["quantity"]
+        quantity = max(0, item["quantity"])
+        total += item["unit_price"] * quantity
     return round(total, 2)
@@
def discount(total, percent):
    if percent < 0 or percent > 100:
-        raise ValueError("percent must be between 0 and 100")
+        raise ValueError(f"percent must be between 0 and 100, got {percent}")
```

Negative quantities no longer reduce the total.
'''.replace(' item["', " item[" + chr(0x201C)).replace('"]', chr(0x201D) + "]").replace(
    '("percent', "(" + chr(0x201C) + "percent").replace('(f"percent', "(f" + chr(0x201C) + "percent").replace(
    '100")', "100" + chr(0x201D) + ")").replace('{percent}")', "{percent}" + chr(0x201D) + ")")
AMBIGUOUS = "@@\n-    return round(total, 2)\n+    return round(total, 4)\n"


def intro() -> int:
    return welcome(NAME, __version__, TAGLINE, COMMANDS)


def _other_tool(label: str, command: list[str], intended: str) -> None:
    """Run git apply or GNU patch on the same input, if the machine has it, and say what it did."""
    if shutil.which(command[0]) is None:
        say(paint(f"  {sym('dot')} {label:<13} not installed on this machine", "dim"))
        return
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        Path(folder, "pricing.py").write_text(SOURCE, encoding="utf-8")
        Path(folder, "change.diff").write_text(MODEL_OUTPUT, encoding="utf-8")
        try:
            done = subprocess.run(command, cwd=folder, capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.SubprocessError):
            say(paint(f"  {sym('dot')} {label:<13} could not be run on this machine", "dim"))
            return
        after = Path(folder, "pricing.py").read_text(encoding="utf-8")
    lines = [line.strip() for line in (done.stderr + done.stdout).splitlines() if line.strip()]
    telling = [line for line in lines if re.search(r"(?i)error|malformed|corrupt|fail|reject", line)]
    message = clip((telling or lines or [f"exit code {done.returncode}"])[0], 70)
    if after == intended:
        ok(f"{label:<13} applied the change")
    elif after == SOURCE:
        bad(f"{label:<13} refused: {message}")
    else:
        bad(f"{label:<13} changed the file, but not as intended (exit code {done.returncode})")


def run(report: str | None = None) -> int:
    title(NAME, TAGLINE, "demo")
    say("A model was asked to stop negative quantities in pricing.py. Its patch arrived like this:")
    say()
    quote("\n".join(MODEL_OUTPUT.splitlines()[2:19]))
    say()
    say("Line numbers 35 off, a hunk header without counts, context lines without their")
    say("leading space, every quote curled by the chat window, prose before and after.")

    heading("The same patch, three tools")
    result = apply_to_text(SOURCE, MODEL_OUTPUT, path="pricing.py")
    intended = result.text or ""
    _other_tool("git apply", ["git", "apply", "--recount", "--ignore-whitespace", "change.diff"], intended)
    _other_tool("GNU patch", ["patch", "-p1", "--batch", "-i", "change.diff"], intended)
    applied = sum(h.status.value == "applied" for h in result.hunks)
    restored = sum("plain characters restored" in h.message for h in result.hunks)
    ok(f"{'brillq-patch':<13} {applied} changes applied where they belong" +
       (", curled quotes restored in the new lines" if restored else ""))
    repaired = dict.fromkeys(REPAIRS[name] for h in result.hunks for name in h.repairs)
    for line in textwrap.wrap(f"confidence {result.confidence or 0:.2f}, repaired: {', '.join(repaired)}", 62):
        say(paint(f"{'':<18}{line}", "dim"))
    say()
    for line in difflib.unified_diff(SOURCE.splitlines(), intended.splitlines(), lineterm="", n=0):
        if line.startswith(("---", "+++", "@@")):
            continue
        say("    " + paint(line, "green" if line.startswith("+") else "red"))

    heading("When a patch could mean two places")
    say("The next patch changes `return round(total, 2)`, which two functions contain, and gives")
    say("no line number. A guess would hit the wrong function half the time. Nothing is written,")
    say("and the model is told what to send instead:")
    say()
    refused = apply_to_text(SOURCE, AMBIGUOUS, path="pricing.py")
    quote("\n".join(_file_lines(refused)).replace("(no file name)", "pricing.py"), "yellow")

    verdict("15,750 damaged patches: 98.6% right, 1 file changed in the wrong way.")
    say("git apply on the same patches: 49.3% right, 1,542 files changed in the wrong way.")
    say(paint("Measured with bench/run_bench.py in the repository; the table is in the README.", "dim"))
    if report:
        from . import visual

        texts = {"pricing.py": SOURCE}
        refused.path = "pricing.py"
        doubtful = PatchResult("unified", [refused])
        save_report(report, visual.draw(doubtful, texts), visual.report(doubtful, texts))
    try_it("brillq-patch check change.diff --root .", "brillq-patch apply change.diff --root .")
    return 0 if result.ok and not refused.ok else 1

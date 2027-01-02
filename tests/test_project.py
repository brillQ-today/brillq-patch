"""The documents of the repository: one version everywhere, and links that lead somewhere."""

import json
import re
import runpy
from html import unescape
from pathlib import Path
from urllib.parse import unquote

import pytest

import brillq_patch

ROOT = Path(__file__).resolve().parent.parent


def read(name):
    return (ROOT / name).read_text(encoding="utf-8")


def test_the_version_is_the_same_everywhere():
    stated = re.search(r'^version = "([^"]+)"', read("pyproject.toml"), re.M)[1]
    assert brillq_patch.__version__ == stated
    assert f"\nversion: {stated}\n" in read("CITATION.cff")
    assert f"\n## {stated}" in read("CHANGELOG.md")


@pytest.mark.skipif(not (ROOT / ".github").is_dir(), reason="the source archive has no pictures")
@pytest.mark.parametrize("name", ["README.md", "SECURITY.md", "CONTRIBUTING.md", "CHANGELOG.md"])
def test_links_lead_somewhere(name):
    text = re.sub(r"(?ms)^```.*?^```", "", read(name))
    targets = [*re.findall(r"\]\(([^)\s]+)\)", text), *re.findall(r'(?:href|src|srcset)="([^"]+)"', text)]
    files = {unquote(target.split("#")[0]) for target in targets if not re.match(r"(https?|mailto):|#", target)}
    assert sorted(file for file in files if not (ROOT / file).exists()) == []
    headings = {re.sub(r"[^\w\- ]", "", line.lower()).replace(" ", "-") for line in re.findall(r"^#+ (.+)$", text, re.M)}
    assert {target[1:] for target in targets if target.startswith("#")} <= headings


def test_the_readme_shows_what_the_model_gets_back(tmp_path):
    (tmp_path / "src").mkdir()
    lines = ["import csv", *(f"LIMIT_{number} = {number}" for number in range(2, 41)), "def report(values):", "    total = sum(v for v in values if v is not None)", "    return total"]
    (tmp_path / "src" / "report.py").write_bytes("\n".join([*lines, "", "def show(text):", "    print(text)", ""]).encode())
    patch = """--- a/src/report.py
+++ b/src/report.py
@@ -1,2 +1,3 @@
 import csv
+import sys
 LIMIT_2 = 2
@@ -41,3 +42,3 @@
 def report(values):
-    total = sum(values)
+    total = round(sum(values), 2)
     return total
@@ -45,2 +46,2 @@
 def show(text):
-    print(text)
+    print(text, file=sys.stderr)
"""
    assert f"```text\n{brillq_patch.apply_to_dir(tmp_path, patch).feedback()}\n```\n" in read("README.md")


@pytest.mark.skipif(not (ROOT / "validation").is_dir(), reason="the source archive has no measurement")
def test_the_measured_figures_are_shown_as_they_are():
    picture = runpy.run_path(str(ROOT / "validation" / "picture.py"))
    for theme in ("light", "dark"):
        for name, phone in (("measured", False), ("measured-phone", True)):
            assert read(f"docs/{name}-{theme}.svg") == picture["draw"](phone).svg(theme), "python validation/picture.py draws it again"
    section = unescape(re.search(r"(?s)## 📏 Measured on data made by others\n.*?(?=\n## )", read("README.md"))[0]).replace('width="100%"', "")
    assert f"{picture['VERDICT']} {picture['describe']()}" in section
    percentages = re.compile(r"\d+(?:\.\d+)?%")
    assert set(percentages.findall(section)) <= set(percentages.findall(picture["describe"]() + read("validation/README.md")))


@pytest.mark.skipif(not (ROOT / "bench" / "results.json").is_file(), reason="the source archive has no results")
def test_the_figures_of_the_benchmarks_are_shown_as_they_are():
    bench, intact = (runpy.run_path(str(ROOT / "bench" / name)) for name in ("run_bench.py", "intact.py"))
    results, undamaged = json.loads(read("bench/results.json")), json.loads(read("bench/intact_results.json"))
    readme, tables = read("README.md"), bench["describe"](results)
    assert tables == read("bench/results.md")
    for table in (*tables.strip().split("\n\n"), intact["describe"](undamaged)):
        assert table in readme
    total = {tool: bench["add_up"]([row[tool] for row in results["results"].values()]) for tool in results["versions"]}
    cases = {sum(counts.values()) for counts in total.values()}
    right = {tool: f"{counts['correct'] / max(cases):.1%}" for tool, counts in total.items()}
    wrong = {tool: f"{counts['wrong']:,}" for tool, counts in total.items()}
    assert cases == {15750} and wrong["brillQ Patch"] == "1"
    assert f"15,750 damaged patches: {right['brillQ Patch']} right, 1 file changed in the wrong way." in read("src/brillq_patch/demo.py")
    assert f"same patches: {right['git apply']} right, {wrong['git apply']} files changed" in read("src/brillq_patch/demo.py")
    assert f"damaged patches: {right['brillQ Patch']} right · 1 of 15,750 wrong" in readme
    line = re.search(r"^\| 15,750 patches damaged on purpose come out right \|(.+)\|$", readme, re.M)[1].replace("**", "")
    assert [cell.strip() for cell in line.split("|")] == [right[tool] for tool in ("git apply", "GNU patch", "mpatch", "purepatch", "brillQ Patch")]

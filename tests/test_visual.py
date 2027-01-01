"""The picture and the report of this library, drawn from ordinary, empty, large and hostile data."""

import json

from test_report import EVIL, check

from brillq_patch import apply_to_text, visual
from brillq_patch.cli import main
from brillq_patch.demo import AMBIGUOUS, MODEL_OUTPUT, SOURCE
from brillq_patch.model import FileResult, PatchResult, Status


def both(result, texts):
    stage, html = visual.draw(result, texts), visual.report(result, texts)
    check(stage, html)
    return stage.svg("light"), html


def one(source, patch):
    file = apply_to_text(source, patch, path="pricing.py")
    file.path = "pricing.py"
    return both(PatchResult("unified", [file]), {"pricing.py": source})


def test_changes_lead_to_the_lines_they_touch():
    picture, _ = one(SOURCE, MODEL_OUTPUT)
    assert "2 changes, " in picture and "all in the right place" in picture and "quantity = max(0" in picture


def test_a_change_that_fits_two_places_shows_both():
    picture, html = one(SOURCE, AMBIGUOUS)
    assert "nothing is written" in picture and "could be 2 places" in picture
    assert "pricing.py" in html


def test_a_long_file_shows_the_neighbourhood_of_every_change():
    source = "\n".join(f"line {i}" for i in range(1, 3000)) + "\n"
    patch = "--- a/x\n+++ b/x\n" + "".join(f"@@ -{i},1 +{i},1 @@\n-line {i}\n+LINE {i}\n" for i in range(5, 2900, 300))
    picture, _ = both(PatchResult("unified", [apply_to_text(source, patch)]), {"x": source})
    assert "LINE 305" in picture and "line 200<" not in picture


def test_files_without_hunks_nothing_at_all_and_hostile_names():
    files = [FileResult(f"dir/{i}{EVIL}", "add" if i % 2 else "delete", Status.REJECTED if i == 4 else Status.APPLIED, text="a\nb") for i in range(9)]
    both(PatchResult("begin_patch", files), {})
    both(PatchResult("unified", []), {})


def test_apply_draws_the_file_as_it_was_and_then_writes(tmp_path, capsys):
    (tmp_path / "pricing.py").write_text(SOURCE, encoding="utf-8")
    (tmp_path / "c.diff").write_text(MODEL_OUTPUT, encoding="utf-8")
    report = tmp_path / "r.html"
    assert main(["apply", str(tmp_path / "c.diff"), "--root", str(tmp_path), "--json", "--report", str(report)]) == 0
    json.loads(capsys.readouterr().out)
    assert "quantity = max(0" in (tmp_path / "pricing.py").read_text(encoding="utf-8")
    assert "all in the right place" in report.read_text(encoding="utf-8")


def test_a_patch_outside_the_folder_never_puts_that_file_into_the_report(tmp_path, capsys):
    (tmp_path / "secret.txt").write_text("the-secret\n", encoding="utf-8")
    (tmp_path / "in").mkdir()
    (tmp_path / "c.diff").write_text("--- a/../secret.txt\n+++ b/../secret.txt\n@@ -1 +1 @@\n-a\n+b\n", encoding="utf-8")
    assert main(["check", str(tmp_path / "c.diff"), "--root", str(tmp_path / "in"), "--report", str(tmp_path / "r.html")]) == 1
    assert "the-secret" not in (tmp_path / "r.html").read_text(encoding="utf-8")


def test_repairs_show_their_confidence_and_nothing_is_cut():
    picture, html = one(SOURCE, MODEL_OUTPUT)
    assert "model said 41, it is 6<" in picture and picture.count("confidence 0.98<") == 2
    assert "Confidence</th>" in html and "<td>line number, typographic characters</td>" in html
    exact = SOURCE.replace("0.23", "0.19")
    picture, _ = one(SOURCE, "--- a/pricing.py\n+++ b/pricing.py\n@@ -3 +3 @@\n-VAT_RATE = 0.23\n+VAT_RATE = 0.19\n")
    assert "confidence" not in picture
    picture, _ = one(exact, "--- a/pricing.py\n+++ b/pricing.py\n@@ -3 +3 @@\n-VAT_RATE = 0.23\n+VAT_RATE = 0.19\n")
    assert "was already there" in picture


def test_a_change_that_was_not_found_leads_to_no_line():
    picture, _ = one(SOURCE, "@@\n-nothing like it\n+anything\n")
    assert "not found" in picture and "nothing is written" in picture

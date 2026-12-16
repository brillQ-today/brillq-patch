"""The built-in demo on machines with and without git and GNU patch."""

from __future__ import annotations

import shutil

from brillq_patch import demo
from brillq_patch.apply import apply_to_text


def test_demo_patch_is_applied_and_quotes_restored():
    result = apply_to_text(demo.SOURCE, demo.MODEL_OUTPUT, path="pricing.py")
    assert result.ok
    assert 'quantity = max(0, item["quantity"])' in result.text
    assert 'raise ValueError(f"percent must be between 0 and 100, got {percent}")' in result.text
    assert "“" not in result.text and "”" not in result.text
    compile(result.text, "pricing.py", "exec")


def test_ambiguous_patch_changes_nothing():
    result = apply_to_text(demo.SOURCE, demo.AMBIGUOUS, path="pricing.py")
    assert not result.ok and result.text == demo.SOURCE


def test_demo_without_the_other_tools(capsys, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert demo.run() == 0
    out = capsys.readouterr().out
    assert out.count("not installed on this machine") == 2
    assert "2 changes applied where they belong" in out

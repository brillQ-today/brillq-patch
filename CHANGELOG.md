# Changelog

## 0.1.0

First public release.

- Parsers for unified diff, SEARCH/REPLACE blocks and `*** Begin Patch` blocks, tolerant of the usual damage in model output.
- Five-tier matching (exact, trailing whitespace, typographic characters, indentation, similarity) with ambiguity rejection, anchors and line number hints.
- White space alone does not decide between two places: a patch that lost a level of indentation goes where its line number points, or is refused.
- Names of files are taken as they stand, `_config.yml` and `__init__.py` with their underscores. Markdown around a name is read as Markdown, and a name that can mean several files of the project is refused with the possible names.
- Detection of changes that are already present.
- Undamaged diffs are read by their own counts and applied as they are: every character, line end and file right is kept, and the version that git names in the `index` line is taken as proof.
- Two modes: `repair` for patches that a model wrote, and `exact` (`--exact`) for diffs that a program wrote, where nothing is repaired.
- A confidence and the named repairs for every change; `--min-confidence` sends everything below a limit back.
- Typographic quotes, spaces and other characters that a chat window put into added lines are replaced by the plain ones of the file when the repeated lines, another change of the patch or the language of the file prove the damage. Without a proof they stay, and the result says so. The same holds for files that a patch makes.
- Headers without numbers, with other text in place of the numbers or without their end are read. The text that git writes behind a header helps to choose between equal places and is never taken for a place to insert.
- All or nothing application per patch, atomic writes, path safety, preserved line endings, byte order mark and permissions.
- `result.undo()` and `brillq-patch undo` take back a whole patch over any number of files, also one that was cut off half-way; nothing is overwritten that was changed since.
- The executable bit, moved binary files, the prefixes of every git setting and `diff -ruN old new` are understood; symbolic links and submodules are refused.
- Feedback text for the model and a JSON report.
- `brillq-patch apply`, `brillq-patch check` and `brillq-patch undo` commands.
- Benchmark against `git apply`, GNU `patch`, mpatch and purepatch in `bench/`: 21 kinds of damage with five independent random seeds, and 282 undamaged patches in which every character counts.
- Measured on 1,778 patches that six language models wrote for SWE-bench Lite (`validation/`).
- Agent Skill in `skills/brillq-patch`.
- `brillq-patch demo`: a tour on built-in sample data that needs no setup, and an overview when the command is run without arguments.
- Coloured output on terminals (switched off by `NO_COLOR`), one-line messages instead of tracebacks for wrong input, and `python -m brillq_patch` as a second way to start the tool.
- Visual reports: `brillq-patch check change.diff --root . --report change.html` saves the result as an animated picture (`.svg`) or a self-contained page (`.html`), in light and dark.

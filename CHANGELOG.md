# Changelog

## 0.1.0

First public release.

- Parsers for unified diff, SEARCH/REPLACE blocks and `*** Begin Patch` blocks, tolerant of the usual damage in model output.
- Five-tier matching (exact, trailing whitespace, typographic characters, indentation, similarity) with ambiguity rejection, anchors and line number hints.
- White space alone does not decide between two places: a patch that lost a level of indentation goes where its line number points, or is refused.
- Names of files are taken as they stand, `_config.yml` and `__init__.py` with their underscores. Markdown around a name is read as Markdown, and a name that can mean several files of the project is refused with the possible names.
- Detection of changes that are already present.
- Typographic quotes, spaces and other characters that a chat window put into added lines are restored to the plain ones the file uses, when the patch itself shows the damage.
- All or nothing application per patch, atomic writes, path safety, preserved line endings, byte order mark and permissions.
- Feedback text for the model and a JSON report.
- `brillq-patch apply` and `brillq-patch check` commands.
- Benchmark against `git apply` and GNU `patch` in `bench/`: 21 kinds of damage, five independent random seeds.
- Measured on 1,778 patches that six language models wrote for SWE-bench Lite (`validation/`).
- Agent Skill in `skills/brillq-patch`.
- `brillq-patch demo`: a tour on built-in sample data that needs no setup, and an overview when the command is run without arguments.
- Coloured output on terminals (switched off by `NO_COLOR`), one-line messages instead of tracebacks for wrong input, and `python -m brillq_patch` as a second way to start the tool.
- Visual reports: `brillq-patch check change.diff --root . --report change.html` saves the result as an animated picture (`.svg`) or a self-contained page (`.html`), in light and dark.

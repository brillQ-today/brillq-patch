<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/result-dark.svg">
    <img src="docs/result-light.svg" alt="A change that fits two places in the file: both are marked, and nothing is written" width="100%">
  </picture>
</p>

<h1 align="center">brillQ Patch</h1>

<p align="center"><b>Applies the patches models actually write. When in doubt, it changes nothing.</b></p>

<p align="center">
  <a href="https://github.com/brillQ-today/brillq-patch/actions/workflows/ci.yml"><img alt="Status of the tests on Linux, macOS and Windows" src="https://img.shields.io/github/actions/workflow/status/brillQ-today/brillq-patch/ci.yml?branch=main&style=flat-square&labelColor=2A2F35&logo=github&logoColor=white&label=tests%20on%20Linux%20%C2%B7%20macOS%20%C2%B7%20Windows"></a>
  <a href="https://github.com/brillQ-today/brillq-patch/tree/coverage"><img alt="Share of the code that the tests run" src="https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2FbrillQ-today%2Fbrillq-patch%2Fcoverage%2Fbadge.json&style=flat-square&labelColor=2A2F35"></a>
  <a href="validation/README.md"><img alt="Status of the measurement on data made by others" src="https://img.shields.io/github/actions/workflow/status/brillQ-today/brillq-patch/validation.yml?branch=main&style=flat-square&labelColor=2A2F35&logo=github&logoColor=white&label=measured%20on%20data%20of%20others"></a>
  <br>
  <img alt="Python 3.10 or newer" src="https://img.shields.io/badge/python-3.10%2B-C9971C?style=flat-square&labelColor=2A2F35&logo=python&logoColor=white">
  <img alt="No dependencies" src="https://img.shields.io/badge/dependencies-none-C9971C?style=flat-square&labelColor=2A2F35">
  <img alt="damaged patches: 99.2% applied · 1 of 2,700 wrong" src="https://img.shields.io/badge/damaged%20patches-99.2%25%20applied%20%C2%B7%201%20of%202%2C700%20wrong-C9971C?style=flat-square&labelColor=2A2F35">
  <a href="LICENSE"><img alt="Licence: Apache 2.0" src="https://img.shields.io/badge/licence-Apache%202.0-C9971C?style=flat-square&labelColor=2A2F35"></a>
</p>

<p align="center">
  <a href="#-quick-start">Quick start</a> ·
  <a href="#-every-result-is-a-picture">Pictures and reports</a> ·
  <a href="#-side-by-side">Side by side</a> ·
  <a href="#-measured-on-data-made-by-others">Measured</a> ·
  <a href="#-usage">Usage</a> ·
  <a href="#-the-brillq-family">The brillQ family</a>
</p>

<table>
  <tr>
    <td width="50%" valign="top"><b>🎯 One place or nothing</b><br>Changes are found by their content and applied only where exactly one place fits.</td>
    <td width="50%" valign="top"><b>🩹 Repairs what models get wrong</b><br>Wrong line numbers, missing counts, curled quotes, shifted indentation, prose around the patch.</td>
  </tr>
  <tr>
    <td width="50%" valign="top"><b>💬 Tells the model what to resend</b><br>A refused change comes back with the reason and the lines in question.</td>
    <td width="50%" valign="top"><b>🧾 Three formats</b><br>Unified diffs, SEARCH/REPLACE blocks and <code>*** Begin Patch</code>.</td>
  </tr>
</table>

## 🚀 Quick start

```bash
pip install git+https://github.com/brillQ-today/brillq-patch
brillq-patch demo
```

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/demo-dark.svg">
    <img src="docs/demo-light.svg" alt="brillq-patch demo: the command is typed, then its real output appears" width="100%">
  </picture>
</p>

The demo runs in about a second on built-in sample data, with no API key, no network and no configuration, and the animation shows its real output. It also runs `git apply` and GNU patch on the same input when they are installed. If the command is not found, `python -m brillq_patch demo` does the same.

## 🎨 Every result is a picture

`--report FILE` saves the result as a page you can send to anyone: the animated picture first, then the details in tables. It is one file that works offline, runs no scripts, loads nothing and follows the light or dark setting of the reader. A name ending in `.svg` saves the picture alone, ready for a README or a pull request.

```bash
brillq-patch check change.diff --root . --report change.html
brillq-patch demo --report demo.html
```

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/more-dark.svg">
    <img src="docs/more-light.svg" alt="A damaged patch from a chat window: line numbers 35 off, no counts, curled quotes. Both changes land where they belong." width="100%">
  </picture>
</p>

<p align="center"><sub>A damaged patch from a chat window: line numbers 35 off, no counts, curled quotes. Both changes land where they belong. Both pictures on this page are drawn by the tool from a real result.</sub></p>

## 🆚 Side by side

| | git apply | GNU patch | brillQ Patch |
|---|:---:|:---:|:---:|
| 439 patches of real models: the file is exactly the one the patch asks for | 333 (75.9%) | 364 (82.9%) | **430 (97.9%)** |
| the change is right, with other indentation than the patch shows | 0 | 0 | 9 (2.1%) |
| 15,750 patches damaged on purpose come out right | 49.3% | 50.7% | **98.6%** |
| Of these 15,750, files changed in the wrong way | 1,542 | 787 | **1** |
| Reads SEARCH/REPLACE and `*** Begin Patch` | — | — | ✅ |
| Restores curled quotes in added lines | — | — | ✅ |
| Refuses when two places fit | — | — | ✅ |
| Says what to send instead | — | — | ✅ |
| All files or none | ✅ | — | ✅ |

The first two lines are [measured on data made by others](#-measured-on-data-made-by-others), the next two come from our own benchmark in [Results](#-results).

## 📏 Measured on data made by others

<p align="center">
  <picture>
    <source media="(max-width: 700px) and (prefers-color-scheme: dark)" srcset="docs/measured-phone-dark.svg">
    <source media="(max-width: 700px)" srcset="docs/measured-phone-light.svg">
    <source media="(prefers-color-scheme: dark)" srcset="docs/measured-dark.svg">
    <img src="docs/measured-light.svg" alt="430 of 439 patches come out exactly as they ask, the other 9 with the indentation of the lines around them. Files as the patch asks (439 patches that quote the file in one place): brillQ Patch, exactly (430) 97.9%, with other indentation (9) 2.1%, GNU patch 82.9%, git apply 75.9%. Applied, but not as asked (patches that misquote the file, read by hand): brillQ Patch, 15 read 0.0%, GNU patch, 40 read 72.5%. Refused: 377 of 392 patches that misquote the file. Nothing is changed, and the model learns which lines to send again." width="100%">
  </picture>
</p>

The authors of [SWE-bench](https://github.com/SWE-bench/SWE-bench) published the patches that six language models wrote for real bugs. The models wrote each diff as text, and only 384 of the 1,778 have nothing wrong with them. The rest misquote the file, miscount the lines or name the wrong ones. One half of the tasks served to find mistakes in the library; the figures are from the other half, 885 patches.

- **A patch that quotes the file comes out right.** 439 patches quote the lines to change in exactly one place. brillQ Patch leaves exactly the file that 430 of them ask for. In the other 9 the added lines get the depth of the lines around them, where the patch shows another depth. GNU patch, as the benchmark runs it, writes wrong files for 11 without an error and refuses 64. `git apply` refuses 106.
- **A patch that misquotes the file is sent back.** GNU patch applies 153 of 392 such patches. We read 40 of these, and 29 did not come out as the patch asks. brillQ Patch applies 15, all of them as asked, and tells the model which lines to send again for the others.
- **What it misses:** a person could place some of the patches that it refuses. A line that the model altered but shows as unchanged stays as it is in the file, and the result says so. More in [validation/README.md](validation/README.md).

brillQ ran the measurement; the data and the labels are the work of others. [GitHub repeats it](https://github.com/brillQ-today/brillq-patch/actions/workflows/validation.yml) after every change of the code, and so can you: `python validation/run.py --check`. If you try the library on data of your own, [tell us what came out](https://github.com/brillQ-today/brillq-patch/issues/new?template=2-measurement.yml), good or bad.

## 💡 In plain words

Coding agents change files by sending patches: a description of which lines to remove and which to add. Models write those patches slightly wrong all the time. Line numbers are off, counts do not add up, a chat window turns straight quotes into curly ones, indentation shifts, and the patch arrives wrapped in Markdown with an explanation around it. Standard tools then either refuse the patch or, worse, apply it in the wrong place without saying so.

brillQ Patch applies the patches models actually write. It finds each change by its content rather than by line numbers, and applies it only when it fits exactly one place in the file. When it cannot be sure, it changes nothing and tells the model, in plain words, what to send instead.

Use it in any agent that edits files from model output.

## ✨ What it does

- 🧾 **Three formats, as models write them.** Unified diffs, SEARCH/REPLACE blocks and `*** Begin Patch` blocks, with or without file headers, line counts, Markdown fences or prose around them.
- 🎯 **One place or nothing.** Each change is located by its content, from exact comparison down to careful similarity, and applied only when exactly one place in the file fits. The same lines at another depth count as a second place: then the line number or an anchor decides, never the indentation alone.
- 🩹 **Damage repaired, meaning kept.** Wrong line numbers and counts, missing leading spaces, trailing whitespace, curly quotes, shifted indentation, typos in context lines and changes written several times are tolerated, and curly quotes that a chat window put into new code are turned back into the plain ones the file uses.
- 📛 **The file that was named, and no other.** `_config.yml` is never taken for `config.yml`. A name that can mean two files of the project is refused, with both names.
- 💬 **Feedback the model can act on.** A rejected change comes back with the reason and what to resend, for example the lines where the text to replace occurs twice.
- 🛡️ **Safe writes.** All or nothing for each patch, atomic writes, paths kept inside the project, and line endings, byte order mark and file permissions preserved.
- 📊 **Measured.** 1,778 patches that six models wrote and a benchmark of 15,750 damaged ones compare it with `git apply` and GNU patch. The scripts are in the repository.

## 📊 Results

15,750 damaged patches made from the standard library files of Python 3.13.18: 21 kinds of damage, 150 cases each, with five independent random seeds. Each cell: correct / rejected / **wrong** (file changed, but not as intended).

| Damage | brillQ Patch | git apply | GNU patch |
|---|---|---|---|
| none | 750 / 0 / 0 | 750 / 0 / 0 | 750 / 0 / 0 |
| wrong line numbers | 745 / 5 / 0 | 743 / 7 / 0 | 750 / 0 / 0 |
| no numbers in @@ lines | 745 / 5 / 0 | 0 / 750 / 0 | 0 / 750 / 0 |
| wrong counts | 750 / 0 / 0 | 750 / 0 / 0 | 382 / 368 / 0 |
| Markdown fence and prose | 750 / 0 / 0 | 750 / 0 / 0 | 750 / 0 / 0 |
| missing file headers | 750 / 0 / 0 | 0 / 750 / 0 | 750 / 0 / 0 |
| context lines without leading space | 749 / 1 / 0 | 614 / 136 / 0 | 12 / 738 / 0 |
| trailing whitespace | 750 / 0 / 0 | 28 / 722 / 0 | 228 / 522 / 0 |
| typographic quotes in context lines | 750 / 0 / 0 | 131 / 619 / 0 | 426 / 324 / 0 |
| typographic quotes in every line, added lines too | 750 / 0 / 0 | 0 / 750 / 0 | 0 / 750 / 0 |
| indentation shifted | 750 / 0 / 0 | 241 / 0 / **509** | 0 / 741 / **9** |
| indentation shifted and wrong line numbers | 744 / 6 / 0 | 240 / 2 / **508** | 0 / 741 / **9** |
| indentation shifted, no numbers in @@ lines | 741 / 9 / 0 | 0 / 750 / 0 | 0 / 750 / 0 |
| indentation shifted, and the shifted lines stand elsewhere | 713 / 37 / 0 | 245 / 0 / **505** | 0 / 0 / **750** |
| typo in a context line | 750 / 0 / 0 | 154 / 596 / 0 | 492 / 258 / 0 |
| file changed since the diff | 745 / 5 / 0 | 750 / 0 / 0 | 750 / 0 / 0 |
| duplicated block | 750 / 0 / 0 | 750 / 0 / 0 | 750 / 0 / 0 |
| duplicated block and wrong line numbers | 602 / 147 / **1** | 718 / 12 / **20** | 731 / 0 / **19** |
| similar block and a typo | 750 / 0 / 0 | 147 / 603 / 0 | 461 / 289 / 0 |
| CRLF patch for an LF file | 750 / 0 / 0 | 750 / 0 / 0 | 750 / 0 / 0 |
| no trailing context and counts one line short | 750 / 0 / 0 | 0 / 750 / 0 | 0 / 750 / 0 |
| **all** | **15,534 / 215 / 1** | **7,761 / 6,447 / 1,542** | **7,982 / 6,981 / 787** |

| Random seed | brillQ Patch | git apply | GNU patch |
|---|---|---|---|
| 4242 | 3,095 / 55 / 0 | 1,533 / 1,300 / **317** | 1,617 / 1,376 / **157** |
| 1 | 3,114 / 35 / **1** | 1,543 / 1,296 / **311** | 1,594 / 1,398 / **158** |
| 2 | 3,105 / 45 / 0 | 1,568 / 1,281 / **301** | 1,594 / 1,399 / **157** |
| 3 | 3,114 / 36 / 0 | 1,566 / 1,282 / **302** | 1,605 / 1,389 / **156** |
| 4 | 3,106 / 44 / 0 | 1,551 / 1,288 / **311** | 1,572 / 1,419 / **159** |

brillQ Patch applied 98.6% of the patches correctly, between 98.3% and 98.9% with every seed, and changed one file in a way other than intended: there the wrong line number was, by coincidence, the exact line of an identical copy of the block, which nothing in the patch gives away. `git apply` (run with `--recount --ignore-whitespace`) applied 49.3% and silently damaged 1,542 files; GNU `patch` (default fuzz) applied 50.7% and damaged 787.

Of the 215 patches that brillQ Patch refused, 214 fit more than one place in the file, and the line number was wrong, missing or close to two of these places. The patch alone does not prove which one was meant; the other tools guess there and are often wrong. In the last one, items of a list had lost the space in front of their dash and read like lines to remove.

Repeat it with `python bench/run_bench.py`, or a single row with `python bench/run_bench.py --kinds indent_shift_twin --seeds 1 --out /tmp`. The sample is drawn from the files of the installed Python, so another build gives slightly different counts.

## 📦 Install

```bash
pip install git+https://github.com/brillQ-today/brillq-patch
```

Python 3.10 or newer, no dependencies.

Run `brillq-patch` without arguments for an overview and `brillq-patch --help` for every option. Output is coloured on a terminal (set `NO_COLOR=1` to switch that off). Wrong input gets a one-line message and exit code 2, not a traceback.

## 📖 Usage

Command line:

```bash
brillq-patch check change.diff --root .     # report only, writes nothing
brillq-patch apply change.diff --root .     # apply all changes or none
cat change.diff | brillq-patch apply --json # read stdin, print a JSON report
```

Exit code 0 means every change was applied or was already present, 1 means at least one change was rejected (and nothing was written), 2 means the input holds no usable patch or an option is wrong.

Python:

```python
from brillq_patch import apply_to_dir, apply_to_text

result = apply_to_dir("path/to/project", model_output)
if not result.ok:
    send_back_to_model(result.feedback())

edited = apply_to_text(old_text, model_output)   # one file in memory
if edited.ok:
    new_text = edited.text
else:
    send_back_to_model(edited.feedback())
```

## 💬 What the model gets back

```text
1 of 1 file(s) rejected. No file was changed, because the patch is applied all or nothing.
src/report.py: rejected.
  change 2 of 3 was not applied: the lines to replace were not found.
    Closest match starts at line 41 (similarity 0.83).
    expected: total = sum(values)
    in file:  total = sum(v for v in values if v is not None)
    Copy the lines to replace exactly from the current file, include two or three unchanged lines around the change, and send this change again.
```

Ambiguous changes list every place they fit and ask for more context. Changes already present in the file are reported as such instead of failing, so an agent can safely retry.

## 🧾 Formats

**Unified diff**, from `git diff` or from a model. Tolerated: wrong or missing counts, bare `@@` lines, file headers with timestamps, missing file headers (use `--path`), Markdown fences, prose before and after, context lines without the leading space, blank lines at the edge of a change that the file does not have, a change that is written several times, CRLF, `\ No newline at end of file`, git headers for new, deleted and renamed files.

**SEARCH/REPLACE blocks**:

```text
src/app.py
<<<<<<< SEARCH
    return 1
=======
    return 2
>>>>>>> REPLACE
```

Blocks for one file are applied in order, each to the result of the previous one. An empty SEARCH block creates a new file.

**`*** Begin Patch`** blocks with `*** Update File:`, `*** Add File:`, `*** Delete File:`, `*** Move to:`, `@@ anchor` lines (for example `@@ class Report`) and `*** End of File`.

## 🎯 How a change is placed

Each change is located by its content. The search goes through five tiers and stops at the first one that finds it:

1. exact text;
2. trailing whitespace ignored;
3. typographic quotes, dashes and spaces read as their ASCII forms;
4. indentation ignored, then the file's indentation is applied to the new lines;
5. similarity of at least 0.9 on average, with stricter rules for lines being removed.

If a tier finds the change in several places, an anchor line, the end of file marker or the line number from the `@@` header may decide, the number only when it is exact or one place is by far the closest. Otherwise the change is rejected as ambiguous.

A patch that lost a level of indentation can read exactly like a place that is less deep. So white space alone never decides between two places. When the lines stand somewhere as shown and somewhere else with other white space, the line number has to point to one of them: near the place as shown and near no other, or exactly at the other place with the place as shown more than 60 lines away. Blocks without line numbers need an anchor or more unchanged lines. `--trust-indentation` switches this off, for models that copy the indentation faithfully.

Changes in one file may share unchanged lines, but not contradict each other, and are applied together or not at all. An unchanged line that the patch shows with another indentation stays as it is in the file, and the result names it.

Patches that passed through a chat window often arrive with curled quotes, long dashes and non-breaking spaces in every line, the new lines included. When the patch shows such a character where the file has the plain one, the same kind of character is restored in the lines being added, so `print(“hello”)` does not end up in your code. Curled quotes and non-breaking spaces that the file uses nowhere are restored as well, unless the change is exactly about them (the plain line is replaced by its typographic version) or the patch's own plain quotes show that it arrived intact. Every restoration is reported with the change.

## 📛 Which file is meant

A file name is taken as it stands, leading underscores included. What is around it is read as Markdown: backticks, bold type, a heading, a list, a link, a label such as `File:`, a note such as `(new)` or `:10-20`.

Some names can be read in more than one way. `_config.yml_` is `config.yml` in italics or `_config.yml` with a stray mark, and `**init**.py` is what a chat window leaves of `__init__.py`. Then the project decides: exactly one of the possible files has to exist. When several exist, or the file is to be created, nothing is written, and the result has the reason `ambiguous_path` and the possible names in `candidates`. The same happens when the two header lines of a diff name two different files that both exist, and when a block without a name follows a text about another file of the project.

File safety: paths are resolved inside the project root (no `..`, no absolute paths outside it, no escape through symbolic links, nothing inside `.git` unless allowed). Writes go through a temporary file and an atomic rename. Line endings, a UTF-8 byte order mark, the final newline and file permissions are kept. Binary and non UTF-8 files are refused.

## 🤖 Agent Skill

`skills/brillq-patch/SKILL.md` teaches an agent to check a patch first, apply it, and act on the feedback. Copy the folder into your agent's skills directory.

## ⚠️ Limitations

- Text files in UTF-8 only.
- A change that only adds lines and has no unchanged lines around it is placed only with an anchor, at the end of file marker, in an empty file, or with `--trust-line-numbers`.
- Two identical places are told apart by an exact line number. If the number is wrong and happens to name the other copy, the change goes there.
- Writes across several files are prepared first and then renamed one by one. An error on the way puts the originals back; only a killed process or a power failure between two renames can leave the first files changed.
- File copies, binary changes and merge diffs (`@@@`) are refused, and changes of the file mode are reported but not made.

## 🧰 The brillQ family

Ten small tools for people who build with AI agents. Each works on its own, has no dependencies and shows its result as a picture.

| | |
|---|---|
| [brillQ Playbook](https://github.com/brillQ-today/brillq-playbook) | ten skills that teach coding agents to build agent systems |
| [brillQ Probe](https://github.com/brillQ-today/brillq-probe) | an MCP server seen the way an agent sees it |
| [brillQ Schema](https://github.com/brillQ-today/brillq-schema) | one JSON Schema for every model provider |
| [brillQ Digest](https://github.com/brillQ-today/brillq-digest) | tables and time series in a few hundred tokens |
| **brillQ Patch** | applies the patches models actually write |
| [brillQ Flow](https://github.com/brillQ-today/brillq-flow) | holds back tool calls that prompt injection may have caused |
| [brillQ Ledger](https://github.com/brillQ-today/brillq-ledger) | approvals, exactly-once actions and budgets |
| [brillQ Fuse](https://github.com/brillQ-today/brillq-fuse) | a circuit breaker for runs that loop or overspend |
| [brillQ Signal](https://github.com/brillQ-today/brillq-signal) | checks agent traces against the OpenTelemetry conventions |
| [brillQ Culprit](https://github.com/brillQ-today/brillq-culprit) | finds the step that broke a failed run |

## 🤝 Quality, security and contributions

| | |
|---|---|
| **Tests** | [run on GitHub](https://github.com/brillQ-today/brillq-patch/actions/workflows/ci.yml) after every change and every week: Linux with Python 3.10 to 3.15, Windows and macOS with Python 3.13, together with checks of types and style |
| **The family** | [one agent that uses all ten](https://github.com/brillQ-today/brillQ-today/tree/main/integration): after every push this library [runs together with the nine others](https://github.com/brillQ-today/brillq-patch/actions/workflows/family.yml) |
| **Coverage** | [a public page](https://github.com/brillQ-today/brillq-patch/tree/coverage) shows for every file which lines and branches the tests run |
| **Validation** | [validation/](validation/README.md): the library measured on data and labels made by others, with what it misses; [repeated on GitHub](https://github.com/brillQ-today/brillq-patch/actions/workflows/validation.yml) after every change of the code |
| **Security** | [SECURITY.md](SECURITY.md): what the library touches, its known limits, and how to report a vulnerability |
| **Contributions** | [CONTRIBUTING.md](CONTRIBUTING.md): where to start, how to set up, and what we look for |
| **Citation** | [CITATION.cff](CITATION.cff), also behind "Cite this repository" on GitHub |

## 📄 Licence

Apache License 2.0. Copyright 2026 brillQ sp. z o.o. The fonts in the reports (Poppins, Caveat, JetBrains Mono) are under the SIL Open Font License 1.1.

Contact: hello@brillq.today

## 🔗 Links

- [brillq.today](https://brillq.today)

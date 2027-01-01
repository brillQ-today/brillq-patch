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
  <img alt="damaged patches: 98.6% right · 1 of 15,750 wrong" src="https://img.shields.io/badge/damaged%20patches-98.6%25%20right%20%C2%B7%201%20of%2015%2C750%20wrong-C9971C?style=flat-square&labelColor=2A2F35">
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
    <td width="50%" valign="top"><b>🩹 Repairs what models get wrong</b><br>Wrong line numbers, missing counts, curled quotes, shifted indentation, prose around the patch. Every repair is named, with its confidence.</td>
  </tr>
  <tr>
    <td width="50%" valign="top"><b>✍️ Leaves an intact patch intact</b><br>Non-breaking spaces, quotes, line ends and file rights arrive as written. <code>--exact</code> switches every repair off.</td>
    <td width="50%" valign="top"><b>↩️ One step back</b><br><code>undo</code> takes back a whole patch over any number of files, even one that was cut off half-way.</td>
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

| | git apply | GNU patch | mpatch | purepatch | brillQ Patch |
|---|:---:|:---:|:---:|:---:|:---:|
| 439 patches of real models: the file is exactly the one the patch asks for | 333 (75.9%) | 364 (82.9%) | 398 (90.7%) | 348 (79.3%) | **430 (97.9%)** |
| the change is right, with other white space than the patch shows | 0 | 0 | 28 | 0 | 9 |
| 15,750 patches damaged on purpose come out right | 49.3% | 50.7% | 72.0% | 39.9% | **98.6%** |
| Of these 15,750, files changed in the wrong way | 1,542 | 787 | 1,793 | 1,348 | **1** |
| 282 undamaged patches in which every character counts come out right | **282** | 281 | 239 | 265 | **282** |
| Reads SEARCH/REPLACE blocks | — | — | ✅ | — | ✅ |
| Reads `*** Begin Patch` | — | — | — | — | ✅ |
| Restores curled quotes in added lines | — | — | — | — | ✅ |
| Refuses when two places fit | — | — | SEARCH blocks | — | ✅ |
| Names the closest lines when nothing fits | — | — | ✅ | — | ✅ |
| Says what to send instead | — | — | — | — | ✅ |
| All files or none | ✅ | — | with `atomic=True` | — | ✅ |

The first two lines are [measured on data made by others](#-measured-on-data-made-by-others), the next three come from our own benchmarks in [Results](#-results). [mpatch](https://github.com/romelium/mpatch) and [purepatch](https://github.com/adam2go/purepatch) are two other Python packages for the patches of models. purepatch also has a function that replaces one block of text by another, which the table leaves out.

## 📏 Measured on data made by others

<p align="center">
  <picture>
    <source media="(max-width: 700px) and (prefers-color-scheme: dark)" srcset="docs/measured-phone-dark.svg">
    <source media="(max-width: 700px)" srcset="docs/measured-phone-light.svg">
    <source media="(prefers-color-scheme: dark)" srcset="docs/measured-dark.svg">
    <img src="docs/measured-light.svg" alt="430 of 439 patches come out exactly as they ask, the other 9 with the indentation of the lines around them. Files as the patch asks (439 patches that quote the file in one place): brillQ Patch, exactly (430) 97.9%, with other indentation (9) 2.1%, mpatch, exactly (398) 90.7%, with other white space (28) 6.4%, GNU patch 82.9%, purepatch 79.3%, git apply 75.9%. Applied, but not as asked (patches that misquote the file, read by hand): brillQ Patch, 15 read 0.0%, purepatch, 32 read 15.6%, mpatch, 40 read 22.5%, GNU patch, 40 read 72.5%. Refused: 377 of 392 patches that misquote the file. Nothing is changed, and the model learns which lines to send again." width="100%">
  </picture>
</p>

The authors of [SWE-bench](https://github.com/SWE-bench/SWE-bench) published the patches that six language models wrote for real bugs. The models wrote each diff as text, and only 384 of the 1,778 have nothing wrong with them. The rest misquote the file, miscount the lines or name the wrong ones. One half of the tasks served to find mistakes in the library; the figures are from the other half, 885 patches.

- **A patch that quotes the file comes out right.** 439 patches quote the lines to change in exactly one place. brillQ Patch leaves exactly the file that 430 of them ask for. In the other 9 the added lines get the depth of the lines around them, where the patch shows another depth. mpatch gets 398 exactly right and 28 with other white space, and refuses 13. GNU patch, as the benchmark runs it, writes wrong files for 11 without an error and refuses 64. purepatch refuses 90, `git apply` 106.
- **A patch that misquotes the file is sent back.** GNU patch applies 153 of 392 such patches and mpatch 150. We read 40 of each: 29 and 9 did not come out as the patch asks, and nothing says so. brillQ Patch applies 15, all of them as asked, and tells the model which lines to send again for the others.
- **What it misses:** a person, and often mpatch, could place patches that it refuses. A line that the model altered but shows as unchanged stays as it is in the file, and the result says so. More in [validation/README.md](validation/README.md).

brillQ ran the measurement; the data and the labels are the work of others. [GitHub repeats it](https://github.com/brillQ-today/brillq-patch/actions/workflows/validation.yml) after every change of the code, and so can you: `python validation/run.py --check`. If you try the library on data of your own, [tell us what came out](https://github.com/brillQ-today/brillq-patch/issues/new?template=2-measurement.yml), good or bad.

## 💡 In plain words

Coding agents change files by sending patches: a description of which lines to remove and which to add. Models write those patches slightly wrong all the time. Line numbers are off, counts do not add up, a chat window turns straight quotes into curly ones, indentation shifts, and the patch arrives wrapped in Markdown with an explanation around it. Standard tools then either refuse the patch or, worse, apply it in the wrong place without saying so.

brillQ Patch applies the patches models actually write. It finds each change by its content rather than by line numbers, and applies it only when it fits exactly one place in the file. When it cannot be sure, it changes nothing and tells the model, in plain words, what to send instead.

Use it in any agent that edits files from model output.

## ✨ What it does

- 🧾 **Three formats, as models write them.** Unified diffs, SEARCH/REPLACE blocks and `*** Begin Patch` blocks, with or without file headers, line counts, Markdown fences or prose around them.
- 🎯 **One place or nothing.** Each change is located by its content, from exact comparison down to careful similarity, and applied only when exactly one place in the file fits. The same lines at another depth count as a second place: then the line number or an anchor decides, never the indentation alone.
- 🩹 **Damage repaired, meaning kept.** Wrong line numbers and counts, missing leading spaces, trailing whitespace, curly quotes, shifted indentation, typos in context lines and changes written several times are tolerated, and curly quotes that a chat window put into added code are turned back into the plain ones of the file, as soon as the patch or the language of the file proves the damage.
- ✍️ **An intact patch stays intact.** A diff made by a program is read by its own counts, so a line of it may hold anything: a non-breaking space, a carriage return, another diff. `--exact` goes further and refuses everything that would need a repair.
- 🎚️ **A confidence for every repair.** Each change says what had to be repaired and how certain its place is, from 1.00 down. `--min-confidence 0.95` sends everything below back to the model.
- ↩️ **The whole patch can be taken back.** `result.undo()` or `brillq-patch undo` puts every file back as it was, with its rights, and refuses when somebody has worked on one of them since. The backup also repairs a run that was killed between two files.
- 📛 **The file that was named, and no other.** `_config.yml` is never taken for `config.yml`. A name that can mean two files of the project is refused, with both names.
- 💬 **Feedback the model can act on.** A rejected change comes back with the reason and what to resend, for example the lines where the text to replace occurs twice.
- 🛡️ **Safe writes.** All or nothing for each patch, atomic writes, paths kept inside the project, no links and no submodules touched, and line endings, byte order mark and file permissions preserved.
- 📊 **Measured.** 1,778 patches that six models wrote, a benchmark of 15,750 damaged ones and 282 undamaged ones compare it with `git apply`, GNU patch, mpatch and purepatch. The scripts are in the repository.

## 📊 Results

### Damaged patches

15,750 damaged patches made from the standard library files of Python 3.13.18: 21 kinds of damage, 150 cases each, with five independent random seeds. Each cell: right / refused / **wrong** (file changed, but not as intended).

| Damage | brillQ Patch | mpatch | purepatch | git apply | GNU patch |
|---|---|---|---|---|---|
| none | 750 / 0 / 0 | 750 / 0 / 0 | 750 / 0 / 0 | 750 / 0 / 0 | 750 / 0 / 0 |
| wrong line numbers | 745 / 5 / 0 | 750 / 0 / 0 | 750 / 0 / 0 | 743 / 7 / 0 | 750 / 0 / 0 |
| no numbers in @@ lines | 745 / 5 / 0 | 0 / 750 / 0 | 0 / 750 / 0 | 0 / 750 / 0 | 0 / 750 / 0 |
| wrong counts | 750 / 0 / 0 | 750 / 0 / 0 | 180 / 570 / 0 | 750 / 0 / 0 | 382 / 368 / 0 |
| Markdown fence and prose | 750 / 0 / 0 | 750 / 0 / 0 | 750 / 0 / 0 | 750 / 0 / 0 | 750 / 0 / 0 |
| missing file headers | 750 / 0 / 0 | 0 / 750 / 0 | 0 / 750 / 0 | 0 / 750 / 0 | 750 / 0 / 0 |
| context lines without leading space | 749 / 1 / 0 | 501 / 2 / **247** | 12 / 738 / 0 | 614 / 136 / 0 | 12 / 738 / 0 |
| trailing whitespace | 750 / 0 / 0 | 750 / 0 / 0 | 228 / 522 / 0 | 28 / 722 / 0 | 228 / 522 / 0 |
| typographic quotes in context lines | 750 / 0 / 0 | 621 / 92 / **37** | 426 / 324 / 0 | 131 / 619 / 0 | 426 / 324 / 0 |
| typographic quotes in every line, added lines too | 750 / 0 / 0 | 0 / 144 / **606** | 0 / 750 / 0 | 0 / 750 / 0 | 0 / 750 / 0 |
| indentation shifted | 750 / 0 / 0 | 734 / 2 / **14** | 0 / 741 / **9** | 241 / 0 / **509** | 0 / 741 / **9** |
| indentation shifted and wrong line numbers | 744 / 6 / 0 | 739 / 1 / **10** | 0 / 741 / **9** | 240 / 2 / **508** | 0 / 741 / **9** |
| indentation shifted, no numbers in @@ lines | 741 / 9 / 0 | 0 / 750 / 0 | 0 / 750 / 0 | 0 / 750 / 0 | 0 / 750 / 0 |
| indentation shifted, and the shifted lines stand elsewhere | 713 / 37 / 0 | 1 / 0 / **749** | 0 / 0 / **750** | 245 / 0 / **505** | 0 / 0 / **750** |
| typo in a context line | 750 / 0 / 0 | 660 / 62 / **28** | 492 / 258 / 0 | 154 / 596 / 0 | 492 / 258 / 0 |
| file changed since the diff | 745 / 5 / 0 | 750 / 0 / 0 | 750 / 0 / 0 | 750 / 0 / 0 | 750 / 0 / 0 |
| duplicated block | 750 / 0 / 0 | 750 / 0 / 0 | 750 / 0 / 0 | 750 / 0 / 0 | 750 / 0 / 0 |
| duplicated block and wrong line numbers | 602 / 147 / **1** | 731 / 0 / **19** | 731 / 0 / **19** | 718 / 12 / **20** | 731 / 0 / **19** |
| similar block and a typo | 750 / 0 / 0 | 600 / 67 / **83** | 461 / 289 / 0 | 147 / 603 / 0 | 461 / 289 / 0 |
| CRLF patch for an LF file | 750 / 0 / 0 | 750 / 0 / 0 | 0 / 750 / 0 | 750 / 0 / 0 | 750 / 0 / 0 |
| no trailing context and counts one line short | 750 / 0 / 0 | 750 / 0 / 0 | 0 / 189 / **561** | 0 / 750 / 0 | 0 / 750 / 0 |
| **all** | 15,534 / 215 / **1** | 11,337 / 2,620 / **1,793** | 6,280 / 8,122 / **1,348** | 7,761 / 6,447 / **1,542** | 7,982 / 6,981 / **787** |

<details>
<summary>The same by random seed</summary>

| Random seed | brillQ Patch | mpatch | purepatch | git apply | GNU patch |
|---|---|---|---|---|---|
| 4242 | 3,095 / 55 / 0 | 2,268 / 529 / **353** | 1,273 / 1,615 / **262** | 1,533 / 1,300 / **317** | 1,617 / 1,376 / **157** |
| 1 | 3,114 / 35 / **1** | 2,256 / 534 / **360** | 1,245 / 1,640 / **265** | 1,543 / 1,296 / **311** | 1,594 / 1,398 / **158** |
| 2 | 3,105 / 45 / 0 | 2,269 / 530 / **351** | 1,256 / 1,622 / **272** | 1,568 / 1,281 / **301** | 1,594 / 1,399 / **157** |
| 3 | 3,114 / 36 / 0 | 2,267 / 509 / **374** | 1,273 / 1,599 / **278** | 1,566 / 1,282 / **302** | 1,605 / 1,389 / **156** |
| 4 | 3,106 / 44 / 0 | 2,277 / 518 / **355** | 1,233 / 1,646 / **271** | 1,551 / 1,288 / **311** | 1,572 / 1,419 / **159** |
| **all** | 15,534 / 215 / **1** | 11,337 / 2,620 / **1,793** | 6,280 / 8,122 / **1,348** | 7,761 / 6,447 / **1,542** | 7,982 / 6,981 / **787** |

</details>

brillQ Patch applied 98.6% of the patches correctly, between 98.3% and 98.9% with every seed, and changed one file in a way other than intended: there the wrong line number was, by coincidence, the exact line of an identical copy of the block, which nothing in the patch gives away. mpatch 1.8.1 applied 72.0% and changed 1,793 files in another way than intended without an error. For purepatch 0.1.1 it was 39.9% and 1,348, for `git apply` (2.43.0, run with `--recount --ignore-whitespace`) 49.3% and 1,542, for GNU `patch` (2.7.6, default fuzz) 50.7% and 787.

Of the 215 patches that brillQ Patch refused, 214 fit more than one place in the file, and the line number was wrong, missing or close to two of these places. The patch alone does not prove which one was meant; the other tools guess there and are often wrong. In the last one, items of a list had lost the space in front of their dash and read like lines to remove.

### How certain the repairs were

Every change of brillQ Patch has a [confidence](#-two-modes-and-a-confidence). In the same benchmark:

| Confidence | right | wrong |
|---|---|---|
| 1.00 | 6,830 | 0 |
| 0.98 and 0.99 | 3,629 | 1 |
| 0.95 to 0.97 | 3,113 | 0 |
| 0.90 to 0.94 | 1,957 | 0 |
| below 0.90 | 5 | 0 |

The one wrong change had 0.98, because an exact line number had decided between two equal places.

### Undamaged patches

A tool that repairs can also harm what is not broken. Here git and diff wrote the patches, about changes in which every character counts: non-breaking spaces, quotation marks, tabs, line ends, form feeds, files that are made, moved and deleted, with three, one and no lines of context.

| right / refused / wrong | brillQ Patch | brillQ Patch, exact | mpatch | purepatch | git apply | GNU patch |
|---|---|---|---|---|---|---|
| 282 patches, the file is the one the patch was made from | 282 / 0 / 0 | 282 / 0 / 0 | 239 / 29 / **14** | 265 / 7 / **10** | 282 / 0 / 0 | 281 / 0 / **1** |
| 225 patches, the file has four more lines at its top | 208 / 17 / 0 | 210 / 15 / 0 | 191 / 18 / **16** | 207 / 0 / **18** | 130 / 80 / **15** | 210 / 0 / **15** |

With four more lines at the top, the line numbers are off. Most of the patches that brillQ Patch refuses there have no unchanged line around the change. The other tools follow the number and change a wrong line.

### Repeat it

```bash
pip install mpatch purepatch    # both are optional
python bench/run_bench.py       # damaged patches, about ten minutes on four cores
python bench/intact.py          # undamaged patches, about half a minute
```

A single row takes seconds: `python bench/run_bench.py --kinds indent_shift_twin --seeds 1 --out /tmp`. The files are those of the installed Python, so another build gives slightly different counts.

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

brillq-patch apply change.diff --exact                # a diff made by a program: repair nothing
brillq-patch apply change.diff --min-confidence 0.95  # send uncertain repairs back
brillq-patch apply change.diff --backup back.json     # keep the way back
brillq-patch undo back.json                           # every file as it was
```

Exit code 0 means every change was applied or was already present, 1 means at least one change was rejected (and nothing was written), 2 means the input holds no usable patch or an option is wrong.

Python:

```python
from brillq_patch import apply_to_dir, apply_to_text

result = apply_to_dir("path/to/project", model_output)
if not result.ok:
    send_back_to_model(result.feedback())
elif tests_fail():
    result.undo()                                # every file of the patch as it was

edited = apply_to_text(old_text, model_output)   # one file in memory
if edited.ok:
    new_text = edited.text
else:
    send_back_to_model(edited.feedback())
```

`Options` holds the settings: `apply_to_dir(project, patch, Options(mode="exact"))` or `Options(min_confidence=0.95)`. Each change in `result.files[...].hunks` has its `line`, its `confidence` and its `repairs`.

## 🎚️ Two modes and a confidence

**Repair**, the default, is for patches that a model wrote. **Exact**, with `--exact` or `Options(mode="exact")`, is for diffs that a program wrote. There the diff has to be well formed, and the file has to contain its lines exactly as shown, white space and line ends included. Only the line numbers may be off, as long as the lines stand in one place.

In both modes an undamaged diff is applied as it is. In the repair mode each change also says what it took to place it, and how certain the place is:

| What had to be repaired | Confidence |
|---|---|
| nothing, or a line number when the lines stand in one place only | 1.00 |
| line ends, white space at the end of lines | 0.99 |
| typographic characters, missing spaces before unchanged lines, lines that are no part of the change | 0.98 |
| indentation | 0.95 |
| words in unchanged lines | the likeness of the lines, at most 0.95 |
| several places fit: an exact line number decided | times 0.98 |
| several places fit: a heading or the end of the file decided | times 0.95 |
| several places fit: by far the nearest line number decided | times 0.90 |

These are fixed steps and no probabilities. [How often](#how-certain-the-repairs-were) changes at each step were right is measured.

A diff of git also names the version that comes out, in its `index` line. When the file that comes out is exactly this version, the repairs are proven and the confidence is 1.00.

## ↩️ Taking a patch back

`result.undo()` puts every file of a patch back: changed files, moved files, deleted files with their rights, and it removes files and folders that the patch has made. When a file was changed since, nothing is put back and the error names the file.

`--backup back.json` (`apply_to_dir(..., backup="back.json")`) writes the way back to a file before the first file of the project is touched. So `brillq-patch undo back.json` also works later, in another process, and after a run that was killed half-way: it restores what was done and removes the temporary files that were left.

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

**Unified diff**, from `git diff` or from a model. Tolerated: wrong or missing counts, bare `@@` lines, `@@ ... @@`, headers that are cut off, file headers with timestamps, missing file headers (use `--path`), Markdown fences, prose before and after, context lines without the leading space, blank lines at the edge of a change that the file does not have, a change that is written several times, CRLF, `\ No newline at end of file`, git headers for new, deleted and renamed files. File names may carry the prefixes of git (`a/`, `b/`, and `i/`, `w/`, `c/`, `o/`), none at all, or the two folders of `diff -ruN old new`. The lines that `diff`, Subversion and mail programs write between and after the files are told apart from their text. The executable bit is set and taken away as a git diff says, and a binary file can be moved.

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

The text that git writes after the second `@@` names a line above the change, often a function that ends before it. It helps to choose between equal places. But no lines are inserted below it, because it does not say where. An anchor as in `@@ class Report`, without a second `@@`, does.

A patch that lost a level of indentation can read exactly like a place that is less deep. So white space alone never decides between two places. When the lines stand somewhere as shown and somewhere else with other white space, the line number has to point to one of them: near the place as shown and near no other, or exactly at the other place with the place as shown more than 60 lines away. Blocks without line numbers need an anchor or more unchanged lines. `--trust-indentation` switches this off, for models that copy the indentation faithfully.

Changes in one file may share unchanged lines, but not contradict each other, and are applied together or not at all. An unchanged line that the patch shows with another indentation stays as it is in the file, and the result names it.

A diff of `git diff` names the version of the file that it was made from, in its `index` line. When the file is exactly that version, the diff is carried out line by line and nothing is searched. When it is another version, a line number decides between two equal places only if they are far apart.

## ✍️ Which characters stay

Patches that passed through a chat window often arrive with curled quotes, long dashes and non-breaking spaces in every line, the added lines included. But a text may just as well want these characters. So they are replaced only with a proof:

- **The repeated lines.** They stand in the file. When the patch shows a curled quote where the file has the plain one, quotes were curled on the way, and the added lines get plain ones. When the repeated lines arrived as they are, so did the added ones.
- **The other changes of the same patch**, when the lines around a change say nothing. They also count for a file that the patch makes.
- **The language of the file.** A Python or JSON file that could be read before the change, can be read with the plain characters and cannot be read with the ones that were sent: `print(“hello”)` does not end up in your code.

Without a proof an added line is written as it was sent, and the result says that it holds characters which the file uses nowhere else. A line that replaces another one keeps the typographic characters of the file where the patch shows plain ones. One more space after each sign, as in `+ text`, is taken away under the same conditions. Every repair is reported with the change.

## 📛 Which file is meant

A file name is taken as it stands, leading underscores included. What is around it is read as Markdown: backticks, bold type, a heading, a list, a link, a label such as `File:`, a note such as `(new)` or `:10-20`.

Some names can be read in more than one way. `_config.yml_` is `config.yml` in italics or `_config.yml` with a stray mark, and `**init**.py` is what a chat window leaves of `__init__.py`. Then the project decides: exactly one of the possible files has to exist. When several exist, or the file is to be created, nothing is written, and the result has the reason `ambiguous_path` and the possible names in `candidates`. The same happens when the two header lines of a diff name two different files that both exist, and when a block without a name follows a text about another file of the project.

File safety: paths are resolved inside the project root (no `..`, no absolute paths outside it, no escape through symbolic links, nothing inside `.git` unless allowed). Writes go through a temporary file and an atomic rename. Line endings, a UTF-8 byte order mark, the final newline and file permissions are kept. In a file with both kinds of line ends, an added line ends like the line that it replaces or follows. A file in another encoding than UTF-8 is changed only by a diff that fits it byte for byte. Symbolic links and submodules are refused.

## 🤖 Agent Skill

`skills/brillq-patch/SKILL.md` teaches an agent to check a patch first, apply it, and act on the feedback. Copy the folder into your agent's skills directory.

## ⚠️ Limitations

- Repairs are made in UTF-8 files only. In other encodings a diff has to fit byte for byte.
- A change that only adds lines and has no unchanged lines around it is placed only with an anchor, at the end of file marker, in an empty file, or with `--trust-line-numbers`.
- Two identical places are told apart by an exact line number. If the number is wrong and happens to name the other copy, the change goes there.
- Writes across several files are prepared first and then renamed one by one. An error on the way puts the originals back. A killed process or a power failure between two renames can leave the first files changed; then `brillq-patch undo` needs the file that `--backup` wrote.
- A mistake that is well formed cannot be seen: a patch with a wrong number in a line of code is applied as it is.
- File copies, binary changes, symbolic links and merge diffs (`@@@`) are refused. Of the file rights only the executable bit is changed.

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

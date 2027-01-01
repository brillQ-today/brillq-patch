# Measured on other people's data

The patches and the files come from the projects named below. brillQ ran the measurement. `run.py` repeats it.

## What was asked

Language models write patches as text. Line numbers, counts and white space are often wrong, and so are the quoted lines. Does a tool apply such a patch? And are the files it leaves the ones the patch asks for?

## Whose data and tools

| Source | What it is | Version | Licence |
|---|---|---|---|
| [SWE-bench-submissions](https://github.com/SWE-bench-submissions) ([Jimenez et al., 2024](https://arxiv.org/abs/2310.06770)) | the patches that six models wrote for the 300 tasks of SWE-bench Lite, and the logs of their evaluation | six commits, in `run.py` | none stated, so nothing is copied here except short quotes |
| the 12 Python projects of these tasks | the files that the patches change, at the commit of each task | in `results.json` | in `results.json` |
| [git](https://git-scm.com) | `git apply`, and the tolerant `git apply --recount --ignore-whitespace` | 2.43.0 | GPL 2.0 |
| [GNU patch](https://savannah.gnu.org/projects/patch/) | with the options of the SWE-bench evaluation, `--batch --forward --fuzz=5 -p1` | 2.7.6 | GPL 3.0 |
| [mpatch](https://github.com/romelium/mpatch) | a Python package for the patches of models: `apply_directory(patch, folder, atomic=True)` | 1.8.1 | MIT |
| [purepatch](https://github.com/adam2go/purepatch) | another one: `apply_files(patch, root=folder)` | 0.1.1 | MIT |

The models are Claude 2, Claude 3 Opus, GPT-3.5, GPT-4 (1106) and SWE-Llama with 7B and 13B. Each wrote the diff itself; no tool made it with `git diff`. Of 1,787 predictions 9 are empty, so 1,778 patches remain.

## How it was measured

- **Whole patches.** Each tool gets a fresh copy of the files that a patch names. It applies the whole patch, or the patch counts as refused. brillQ Patch runs with its defaults.
- **Two halves.** A hash of the task name splits the tasks. One half served to find mistakes in the library, together with other patches of the same models. Every figure below is from the other half, 885 patches. One exception: two cases of this half led to a rule about the depth of added lines, which moves no figure below.
- **What is right.** Nobody has published the right files. `run.py` reads each patch by itself, without the library. If the old lines of every change stand in the file in exactly one place, the patch leaves no doubt, and the script writes down the files it asks for. A tool is right when it leaves these files. White space is compared too, and reported apart.
- **Read by hand.** For the other patches a script cannot say what is right. Of those that GNU patch, mpatch, purepatch or brillQ Patch applied, up to 40 for each tool were read by hand, drawn by a hash of their names. The verdicts are in `read_by_hand.json`. A change counts as not as asked when it stands in another place or at another depth than the lines the patch shows, when a part of it is missing, or when lines change that the patch leaves alone. Lines that the file has already and that stand there twice afterwards are noted, and not counted.
- Ranges in brackets are 95% Wilson intervals.

## Results

| 885 patches | git apply | git apply, tolerant | GNU patch | mpatch | purepatch | brillQ Patch |
|---|---:|---:|---:|---:|---:|---:|
| **439 quote the file in one place:** exactly the file asked for | 333 | 255 | 364 | 398 | 348 | **430** |
| share | 75.9% (71.6-79.6) | 58.1% (53.4-62.6) | 82.9% (79.1-86.1) | 90.7% (87.6-93.0) | 79.3% (75.2-82.8) | **97.9%** (96.2-98.9) |
| right, but with other white space | 0 | 0 | 0 | 28 | 0 | 9 |
| wrong files, no error | 0 | 0 | 11 | 0 | 1 | 0 |
| refused | 106 | 184 | 64 | 13 | 90 | 0 |
| **392 misquote the file:** applied | 0 | 0 | 153 | 150 | 32 | 15 |
| read by hand, not as the patch asks | | | 29 of 40 | 9 of 40 | 5 of 32 | 0 of 15 |
| **25 leave room for doubt:** applied | 1 | 1 | 7 | 22 | 2 | 20 |
| read by hand, not as the patch asks | | | 4 of 7 | 3 of 22 | 1 of 2 | 1 of 20 |
| **All:** applied as a whole | 334 | 257 | 536 | 601 | 383 | 476 |
| share | 37.7% (34.6-41.0) | 29.0% (26.1-32.1) | 60.6% (57.3-63.7) | 67.9% (64.8-70.9) | 43.3% (40.0-46.6) | 53.8% (50.5-57.0) |

- **9 come out with other white space.** There brillQ Patch set the added lines to the depth of the lines around them, where the patch shows another depth. With these the change is right in all 439 (99.1-100.0% by the same interval), in those of mpatch in 426 (95.0-98.3%).
- **Before anything was learned from the first half,** the library got 431 of the 439 right and refused 8.
- **GNU patch and mpatch apply more patches.** Part of them do not come out as asked, and the tool reports success. In `GPT-3.5/django__django-12589` GNU patch puts a line meant for `__subclasscheck__` into `__instancecheck__`. In `GPT-3.5/django__django-15996` it makes 3 of 15 changes. In `GPT-4 (1106)/pytest-dev__pytest-5103`, a patch that only adds lines, mpatch removes more than 400 lines of the file.
- **mpatch places many patches right that brillQ Patch refuses:** 30 of the 40 that were read, 5 of them with lines that are there twice afterwards. If you would rather check every file than ask the model again, it is the better choice.
- The other 29 patches name a file that is not there or ask for nothing. Four of the tools still apply one of these: its header has the folders `i/` and `w/`, which the plain reading does not know.

**What is wrong with the patches,** all 1,778 of them. One patch can have several of these. Nothing is wrong with 384.

| | Patches | Share |
|---|---:|---:|
| misquotes unchanged lines | 675 | 38.0% |
| wrong line counts | 527 | 29.6% |
| wrong line number | 486 | 27.3% |
| a change that changes nothing | 323 | 18.2% |
| misquotes lines to remove | 229 | 12.9% |
| other white space than the file | 142 | 8.0% |
| adds lines that are already there | 113 | 6.4% |
| names a file that is not there | 54 | 3.0% |

## What it misses

- **Nearly every patch that misquotes the file is refused**, 377 of 392 here, also when a person or another tool could place it. In `GPT-4 (1106)/pytest-dev__pytest-11143` the lines around the change are invented, but the line to replace, `return "PYTEST_DONT_REWRITE" in docstring`, stands in the file once. GNU patch gets it right. brillQ Patch refuses and asks for the lines of the file.
- **A misquoted line stays as it is in the file.** `GPT-4 (1106)/django__django-16255` puts an `if` and a `try` around two `return` lines and shows them deeper, but does not mark them as changed. The added lines go to the right place, the `return` lines keep their depth, and the file does not parse. The result names the misquoted line.
- **It can add a text a second time.** `GPT-4 (1106)/sympy__sympy-20442` adds 197 lines that the file already has. The lines around them are shown four spaces too deep. The library does not notice the copy and writes it at the wrong depth.

## Limits of the measurement

- **Old models, one language.** The models are from 2023 and early 2024, and all projects are written in Python. Later models may make other mistakes.
- **Right means what the patch asks for**, not that the patch solves the task. Only 38 of the 1,778 patches did, in the published evaluation. `git apply`, GNU patch, purepatch and brillQ Patch leave the same files for all 38, mpatch for 37.
- **The script judges about half of the patches**, those that quote the file in one place. These are the easier ones.
- **brillQ wrote the plain reading and read the other patches by hand.** `python validation/run.py --show "GPT-3.5/django__django-12589"` prints any patch with the result of each tool, so every verdict can be checked.

## Repeat it

```bash
pip install -e . -r validation/requirements.txt
python validation/run.py            # measures and writes results.json
python validation/run.py --check    # exit code 1 when a figure differs from results.json
```

It needs git and GNU patch. The first run downloads 16 MB. A run takes about a quarter of an hour, most of it for mpatch.

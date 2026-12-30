# Validation on patches written by language models

## The question

Language models write patches as text. Line numbers, counts and white space are often wrong, and so are the quoted lines. Does a tool apply such a patch? And are the files it leaves the ones the patch asks for?

The patches and the evaluation logs come from others. brillQ ran the measurement. The script repeats it.

## Whose data it is

- **Patches.** The predictions of six retrieval baselines on SWE-bench Lite: 300 tasks from 12 Python projects. The models are Claude 2, GPT-3.5, SWE-Llama 7B and 13B, Claude 3 Opus and GPT-4 (1106). The model writes the diff itself; no tool made it with `git diff`. The authors of SWE-bench published the predictions in the repositories of [SWE-bench-submissions](https://github.com/SWE-bench-submissions). Of 1,787 predictions 9 are empty, so 1,778 patches remain. No licence is stated. The script downloads them; nothing is copied here except short quotes.
- **Paper.** C. E. Jimenez, J. Yang, A. Wettig, S. Yao, K. Pei, O. Press, K. Narasimhan: *SWE-bench: Can Language Models Resolve Real-World GitHub Issues?* ICLR 2024, [arXiv:2310.06770](https://arxiv.org/abs/2310.06770).
- **Files.** The public repositories of the 12 projects, at the commit each task names. `results.json` lists every address, commit and licence.

## How it was measured

- Each tool gets a fresh copy of the files a patch names. It applies the whole patch, or the patch counts as refused.
- The tools: `git apply`; `git apply --recount --ignore-whitespace`; GNU patch with the options of the SWE-bench evaluation (`--batch --forward --fuzz=5 -p1`); brillQ Patch with its defaults.
- Nobody has published the right files. So `run.py` reads each patch by itself, without the library. If the old lines of every change stand in the file in exactly one place, the patch leaves no doubt, and the script writes down the files it asks for. A tool is right if it leaves these files. White space is compared too, and reported apart.
- For all other patches a script cannot say what is right. Of those that GNU patch or brillQ Patch applied, up to 40 per tool were read by hand, drawn by a hash of their names. The verdicts are in `read_by_hand.json`.
- The tasks are split in two halves by a hash of their names. The library was adjusted after reading cases of one half, and other patches of the same models. The table below shows the other half. One exception: two cases of that half led to a rule about the depth of added lines. It changes no number in that table.
- Before any adjustment, the library applied 465 of these 885 patches. It was right on 431 of the 439 that quote the file in one place, and refused 8.

## Results on the held-out half: 885 patches

| | git apply | git apply, tolerant | GNU patch | brillQ Patch |
|---|---|---|---|---|
| Applied as a whole | 334 | 257 | 536 | 475 |
| share of all, 95% interval | 37.7% (34.6 to 41.0) | 29.0% (26.1 to 32.1) | 60.6% (57.3 to 63.7) | 53.7% (50.4 to 56.9) |
| **439 patches that quote the file, in one place:** right | 333 | 255 | 364 | 439 |
| share, 95% interval | 75.9% (71.6 to 79.6) | 58.1% (53.4 to 62.6) | 82.9% (79.1 to 86.1) | 100% (99.1 to 100) |
| wrong files, no error | 0 | 0 | 11 | 0 |
| refused | 106 | 184 | 64 | 0 |
| **392 patches that misquote the file:** applied | 0 | 0 | 153 | 15 |
| read by hand: not as the patch asks | | | 29 of 40 | 0 of 15 |
| **25 patches that leave room for doubt:** applied | 1 | 1 | 7 | 20 |
| read by hand: not as the patch asks | | | 4 of 7 | 1 of 20 |

In 9 of its 439 right results brillQ Patch set the added lines to the depth of the lines around them, where the patch shows another depth. The other 29 patches name a file that is not there or ask for nothing.

GNU patch applies more patches. Part of them land in the wrong place, and it reports success. In `GPT-3.5/django__django-12589` a line meant for `__subclasscheck__` goes into `__instancecheck__`. In `GPT-3.5/django__django-15996` it makes 3 of 15 changes.

## What is wrong with the patches

All 1,778 patches; one patch can have several of these. Nothing is wrong with 384.

| | patches | share |
|---|---|---|
| misquotes unchanged lines | 675 | 38.0% |
| wrong line counts | 527 | 29.6% |
| wrong line number | 486 | 27.3% |
| a change that changes nothing | 323 | 18.2% |
| misquotes lines to remove | 229 | 12.9% |
| other white space than the file | 142 | 8.0% |
| adds lines that are already there | 113 | 6.4% |
| names a file that is not there | 54 | 3.0% |

## What brillQ Patch misses

- **It refuses nearly every patch that misquotes the file**, 377 of 392 here, also when a person could place it. In `GPT-4 (1106)/pytest-dev__pytest-11143` the lines around the change are invented, but the line to replace, `return "PYTEST_DONT_REWRITE" in docstring`, stands in the file once. GNU patch gets it right. brillQ Patch refuses and asks for the lines of the file.
- **A misquoted line stays as it is in the file.** `GPT-4 (1106)/django__django-16255` puts an `if` and a `try` around two `return` lines and shows them deeper, but does not mark them as changed. The added lines go to the right place, the `return` lines keep their depth, and the file does not parse. The result names the misquoted line.
- **It can add a text a second time.** `GPT-4 (1106)/sympy__sympy-20442` adds 197 lines that the file already has. The lines around them are shown four spaces too deep. The library does not notice the copy and writes it at the wrong depth.

## Limits

- The models are from 2023 and early 2024, and all projects are written in Python. Later models may make other mistakes.
- Right means: the files the patch asks for. It does not mean that the patch solves the task. Only 38 of the 1,778 patches did, in the published evaluation; `git apply`, GNU patch and brillQ Patch leave the same files for all 38.
- The script can only judge the patches that quote the file in one place, about half of them. These are the easier ones.
- brillQ wrote the plain reading and read the other patches by hand. `python validation/run.py --show "GPT-3.5/django__django-12589"` prints any patch with the result of each tool, so every verdict can be checked.

## How to repeat it

```
pip install -e . -r validation/requirements.txt
python validation/run.py            # measure and write results.json
python validation/run.py --check    # measure again and compare with results.json
```

It needs Python 3.10 or later, git and GNU patch. It downloads 16 MB from GitHub into `validation/.cache/` and takes about three minutes. The figures were made with git 2.43.0, GNU patch 2.7.6 and Python 3.13; git 2.56.1 and Python 3.10 give the same.

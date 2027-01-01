# Contributing to brillQ Patch

Problems, ideas, measurements and pull requests are welcome, in English or Polish.

## Tell us something

- **Something is wrong?** [Open an issue](https://github.com/brillQ-today/brillq-patch/issues/new/choose) with the smallest example that shows it. The patch as the model wrote it, and the file it is meant for (shortened is fine), make a complete report.
- **A security problem?** Not in an issue, please: [SECURITY.md](SECURITY.md) says how.
- **You measured it on your own data?** There is a form for that. Results that make us look bad are as useful as good ones.
- **A larger change?** Open an issue first, so that we agree on the direction before you spend time on it.

## Good places to start

- **Patches from real models** that are refused although a person sees at once where they belong, or that land in the wrong place.
- **Another format that models use for edits** (`parse.py`).
- **Clearer feedback**: a message from `feedback.py` that a model answers with the same mistake again.

## Set up

You need Python 3.10 or newer and git.

```bash
git clone https://github.com/brillQ-today/brillq-patch
cd brillq-patch
python -m venv .venv
source .venv/bin/activate                    # on Windows: .venv\Scripts\activate
python -m pip install --upgrade pip          # dependency groups need pip 25.1 or newer
python -m pip install -e . --group dev
```

## Check your change

```bash
python -m pytest                             # about 15 seconds
ruff check .                                 # style
mypy --strict src                            # types
```

```bash
python -m coverage run -m pytest             # lines and branches that no test reaches
python -m coverage combine
python -m coverage report
```

GitHub runs the same checks for every pull request, on Linux with Python 3.10 to 3.15 and on Windows and macOS with Python 3.13, and runs the library [together with the nine others](https://github.com/brillQ-today/brillQ-today/tree/main/integration). The share of lines and branches that the tests run has to stay at 99% or more; the [coverage page](https://github.com/brillQ-today/brillq-patch/tree/coverage) shows every file.

## What we look for

- **A test that fails without your change**, with data that you made up or that may be published.
- **No dependencies.** The library uses the standard library only. Tools for tests and style belong in the `dev` group of `pyproject.toml`.
- **Messages that a person can act on.** Wrong input gets one line that says what to do and exit code 2, not a traceback.
- **Honest figures.** A number in the README comes from a run that others can repeat, and it says on which data.
- **Plain words** in names, messages and documents.

## Where things are

| | |
|---|---|
| [`apply.py`](src/brillq_patch/apply.py) | Applying parsed edits to text or to a directory |
| [`characters.py`](src/brillq_patch/characters.py) | Which characters of a patch are meant, and which ones were altered on its way |
| [`cli.py`](src/brillq_patch/cli.py) | Command line interface |
| [`feedback.py`](src/brillq_patch/feedback.py) | Plain-language explanation of a patch result, written to be sent back to a model |
| [`fsutil.py`](src/brillq_patch/fsutil.py) | File system helpers: path safety, text decoding and atomic writes |
| [`hunks.py`](src/brillq_patch/hunks.py) | Where each change of a patch goes in a text, and what it does there |
| [`match.py`](src/brillq_patch/match.py) | Locating a hunk in a file |
| [`model.py`](src/brillq_patch/model.py) | Data model shared by the parser, the matcher and the applier |
| [`normalize.py`](src/brillq_patch/normalize.py) | Line normalizers used by the matching cascade |
| [`parse.py`](src/brillq_patch/parse.py) | Tolerant parsers for the three edit formats models produce |
| [`strict.py`](src/brillq_patch/strict.py) | The strict reading of a diff that a program has written |
| [`undo.py`](src/brillq_patch/undo.py) | Taking a patch back, also one that was cut off half-way |
| [`visual.py`](src/brillq_patch/visual.py) | The picture and the report of a patch: where the model said each change goes, and where it really belongs |
| [`bench/`](bench) | the measurements behind the figures in the README |
| [`validation/`](validation) | measurements on data made by others |
| [`skills/`](skills) | the skill that teaches coding agents to use the library |
| [`tests/`](tests) | the tests; `test_console.py` and `test_report.py` are the same in every brillQ library |
| `_console.py`, `_stage.py` | terminal output and drawing, the same files in all ten brillQ libraries: please open an issue before you change them |

## Licence of contributions

What you contribute is published under the [Apache License 2.0](LICENSE), like the rest of the project (section 5 of the licence). Please send only work that you may give under it.

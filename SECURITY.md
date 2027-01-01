# Security of brillQ Patch

brillQ Patch writes what a model proposes into your files. A security problem here is a file that it touches although it should not.

## Report a vulnerability

Please do not open a public issue for it. Write to [hello@brillq.today](mailto:hello@brillq.today?subject=Security%20of%20brillq-patch), or use **Report a vulnerability** on the [security page](https://github.com/brillQ-today/brillq-patch/security) where GitHub shows that button.

A good report names the commit or version you used, the smallest input that shows the problem (made-up data, please), what happens, and what an attacker gains by it.

We aim to answer within five working days, to say whether we can repeat the problem and what happens next. The correction comes with a test that fails without it, and with your name in the changelog if you want it there. The date of publication is agreed with you.

## Versions we look after

The `main` branch and the latest release.

## What counts as a vulnerability

- reading, writing, renaming or deleting anything outside the root folder: through `..`, absolute paths, symbolic links, drive letters or any other spelling;
- writing into `.git` without `--allow-git-dir`;
- a patch that is reported as refused and changes a file anyway, or the other way round;
- a change that is put into a place whose text it does not fit, without saying so;
- an `undo` that overwrites work done after the patch, or that touches a file which the patch did not name.

In every brillQ library also: a report page that runs a script or loads something, input that reaches the terminal as a control sequence, and a small input that keeps the tool busy without end or fills the memory.

## What it touches

| | |
|---|---|
| Network | none |
| Files | reads and writes files inside the root folder; every file is written to a temporary file next to it first and then renamed. `--backup FILE` writes one more file, where you say; it holds the old content of the files and can be read by its owner only |
| Programs | none; only `brillq-patch demo` runs `git apply` and `patch`, when they are installed, in a temporary folder, to compare the results |
| Environment | `NO_COLOR`, `FORCE_COLOR`, `CLICOLOR_FORCE` and `TERM` for the colours, `BRILLQ_DEBUG` to show full errors |
| Data run as code | never: no `eval`, `exec` or `pickle` |
| Other packages | none at run time |

## Known limits

These follow from how the library works. They are not vulnerabilities, and the [README](README.md) has more of them; ideas for narrowing them are welcome as ordinary [issues](https://github.com/brillQ-today/brillq-patch/issues).

- **It applies the change that the patch describes; whether the change is good is for your review.** A patch can change any text file in the root folder, build scripts and CI settings included.
- **Two identical places are told apart by an exact line number.** When the number is wrong and happens to name the other copy, the change goes there.
- **Several files are renamed one after another.** A killed process or a power failure between two renames can leave the first files changed. `brillq-patch undo` puts them back when `--backup` was used.

## Where the code comes from

Install brillQ Patch from [this repository](https://github.com/brillQ-today/brillq-patch). Releases on PyPI are built here, by the [release workflow](.github/workflows/release.yml), and PyPI names this repository as the publisher of each file. A package called `brillq-patch` that does not show this, or that lies in another place, is not ours.

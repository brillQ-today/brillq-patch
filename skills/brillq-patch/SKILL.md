---
name: brillq-patch
description: Apply code edits to files safely with the brillq-patch command. Use when a unified diff, SEARCH/REPLACE blocks or a *** Begin Patch block must be written to a project, when git apply or patch rejects a diff, or when an edit should be checked before any file changes.
license: Apache-2.0
compatibility: Requires Python 3.10+ and the brillq-patch package (pip install git+https://github.com/brillQ-today/brillq-patch).
---

# Applying edits with brillq-patch

brillq-patch applies an edit only when every change fits exactly one place in the current files. Otherwise it writes nothing and explains what to fix.

## Steps

1. Write the edit to a file, for example `change.diff`. Any of these formats works: unified diff, SEARCH/REPLACE blocks with the file path on the line above `<<<<<<< SEARCH`, or a `*** Begin Patch` block.
2. Check it without writing:
   ```bash
   brillq-patch check change.diff --root .
   ```
3. If the check passes, apply it and keep the way back:
   ```bash
   brillq-patch apply change.diff --root . --backup back.json
   ```
   For a diff that a program made, such as the output of `git diff`, add `--exact`: nothing is repaired then.
   If the tests fail afterwards, `brillq-patch undo back.json` puts every file of the patch back.
4. If a change is rejected, read the message for that change and resend only that change:
   - "not found": copy the lines to replace exactly from the file as it is now. Read the file again if it may have changed.
   - "occur N times" or "similar to more than one place": add two or three unchanged lines before or after the change so it fits one place. "With other white space" means that the same lines also stand at another depth.
   - "only adds lines": include the unchanged lines just above the insertion point.
   - "already present": nothing to do, the file already contains the change.
   - "the name can mean": write the exact name of the file in backticks on the line above the block, or in `--- a/path` and `+++ b/path` lines.
   - "only with a confidence of": the lines fit after a repair. Copy them exactly from the file, white space included.
   Read the remarks on applied changes too. "Written as sent" means that an added line holds curled quotes, long dashes or non-breaking spaces that the file uses nowhere else; correct it if they are not meant.
5. Use `--json` when a program reads the result. Exit code 0: applied or already present. 1: rejected, nothing written. 2: no patch found.

## Writing edits that apply on the first try

- Copy unchanged and removed lines from the current file, not from memory, with their indentation.
- Give two or three unchanged lines around every change.
- Prefer one change per place. Changes may share unchanged lines, but two of them must not alter the same line.
- For a new file use `--- /dev/null` and `+++ b/path`, or `*** Add File: path`.
- Line numbers in `@@` headers are optional. They only help to choose between identical places.

## Python

```python
from brillq_patch import apply_to_dir

result = apply_to_dir(".", edit_text)
print(result.feedback())
if result.ok and not checks_pass():      # your own tests
    result.undo()                        # every file as it was before the patch
```

## Show the result to a person

Save it as a page with a picture on top, one file that works offline, and give the person its path:

```bash
brillq-patch check change.diff --root . --report change.html
```

A name ending in `.svg` saves the picture alone.

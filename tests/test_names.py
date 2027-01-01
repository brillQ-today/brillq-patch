"""File names with underscores and in Markdown: the named file is changed, a file with a similar name never is."""

import json
import sys

import pytest

from brillq_patch import apply_to_dir, apply_to_text, parse_patch
from brillq_patch.cli import main

TWINS = [
    ("_config.yml", "config.yml"),
    ("__init__.py", "init__.py"),
    ("_base.py", "base.py"),
    ("_style.scss", "style.scss"),
    ("__init__.py", "init.py"),
    ("src/_config.yml", "src/config.yml"),
    ("_posts/a.md", "posts/a.md"),
    ("__tests__/app.test.js", "tests__/app.test.js"),
]
BEFORE, AFTER = "title: old\nlimit: 1\n", "title: new\nlimit: 1\n"
BLOCK = "<<<<<<< SEARCH\ntitle: old\n=======\ntitle: new\n>>>>>>> REPLACE\n"
FENCED = f"```yaml\n{BLOCK}```\n"
HUNK = "@@ -1,2 +1,2 @@\n-title: old\n+title: new\n limit: 1\n"
# Every way in which models put the name of a file above a block.
ABOVE = [
    "{}", "{}:", "`{}`", "`{}`:", "**{}**", "**{}:**", "***{}***", "*{}*", "**`{}`**", "### {}", "### `{}`", "## 2. {}",
    "File: {}", "**File:** {}", "**File: {}**", "__File:__ {}", "__File: {}__", "_File: {}_", "### File: `{}`",
    "1. {}", "- {}", "* {}", "> {}", "# {}", "// {}", "/* {} */", "<!-- {} -->", "Update {}:", "_Update {}_",
    "In `{}` we change the title of the page:", "[{0}]({0})", "{} (updated)", "📄 {}", "Plik: {}",
]


@pytest.fixture
def twins(tmp_path):
    """Writes both files with the same text, so that only the name can tell them apart."""

    def write(*names: str):
        for name in names:
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(BEFORE, encoding="utf-8")
        return tmp_path

    return write


def texts(root, *names):
    return [(root / name).read_bytes().decode() for name in names]


@pytest.mark.parametrize(("named", "twin"), [pair for one in TWINS for pair in (one, one[::-1])])
def test_only_the_named_file_changes(twins, named, twin):
    for patch in (
        *(f"{above.format(named)}\n{block}" for above in ABOVE for block in (BLOCK, FENCED)),
        f"```yaml {named}\n{BLOCK}```\n",
        f"```yaml title=\"{named}\"\n{BLOCK}```\n",
        f"--- a/{named}\n+++ b/{named}\n{HUNK}",
        f"--- {named}\n+++ {named}\n{HUNK}",
        f"```diff\n--- a/{named}\n+++ b/{named}\n{HUNK}```\n",
        f"diff --git a/{named} b/{named}\n--- a/{named}\n+++ b/{named}\n{HUNK}",
        f"*** Begin Patch\n*** Update File: {named}\n@@\n-title: old\n+title: new\n*** End Patch\n",
        f"*** Begin Patch\n*** Update File: `{named}`\n@@\n-title: old\n+title: new\n*** End Patch\n",
    ):
        root = twins(named, twin)
        report = apply_to_dir(root, patch)
        assert report.ok, (patch, report.feedback())
        assert [file.path for file in report.files] == [named], patch
        assert texts(root, named, twin) == [AFTER, BEFORE], patch


@pytest.mark.parametrize(("named", "twin"), TWINS)
def test_a_missing_file_is_not_replaced_by_its_twin(twins, named, twin):
    for name, other in ((named, twin), (twin, named)):
        for above in ABOVE:
            root = twins(other)
            (root / name).unlink(missing_ok=True)
            report = apply_to_dir(root, f"{above.format(name)}\n{FENCED}")
            assert (report.ok, report.written, report.files[0].reason.value) == (False, False, "file_missing"), above
            assert texts(root, other) == [BEFORE]


def test_names_of_the_standard_library_in_every_form():
    names = [f"{name}.py" for name in sys.stdlib_module_names] + ["__init__.py", "__main__.py", "_a_.py", "a_.py", "__a.b__.py"]
    for name in (*names, *(f"_pkg/{name}" for name in names)):
        for above in ABOVE:
            edit = parse_patch(f"{above.format(name)}\n{BLOCK}").files[0]
            assert (edit.path, edit.readings) == (name, ()), above


@pytest.mark.parametrize(("line", "readings"), [
    ("_config.yml_", ("config.yml", "_config.yml", "_config.yml_")),
    ("**_config.yml_**:", ("config.yml", "_config.yml", "_config.yml_")),
    ("_config.yml:_", ("config.yml", "_config.yml", "_config.yml_")),
    ("__src/app.py__", ("src/app.py", "__src/app.py", "__src/app.py__")),
    ("__init__.py__", ("__init__.py", "init__.py", "__init__.py__")),
    ("____init__.py__", ("__init__.py", "____init__.py", "____init__.py__")),
    ("**init**.py", ("__init__.py", "init.py")),
    ("src/**init**.py", ("src/__init__.py", "src/init.py")),
    ("[app.py](src/app.py)", ("src/app.py", "app.py")),
    (r"src\_config.yml", ("src_config.yml", r"src\_config.yml")),
    (r"web\src\_config.yml", (r"web\src\_config.yml", r"web\src_config.yml")),
])
def test_names_with_several_readings(line, readings):
    edit = parse_patch(f"{line}\n{BLOCK}").files[0]
    assert (edit.path, edit.readings) == (readings[0], readings)


@pytest.mark.parametrize(("line", "name"), [
    (r"\_config.yml", "_config.yml"), (r"\_\_init\_\_.py", "__init__.py"), (r"**\_\_init\_\_.py**", "__init__.py"),
    ("[_config.yml](http://_config.yml)", "_config.yml"), ("src/app.py:10-20", "src/app.py"), ("src/app.py#L3-L9", "src/app.py"),
    ("Makefile", "Makefile"), ("`.gitignore`:", ".gitignore"), ("```makefile Makefile", "Makefile"),
    ("_**_config.yml**_", "_config.yml"), ("filename=_config.yml", "_config.yml"), ("`my file.txt`", "my file.txt"), ("Changed: `a.py`", "a.py"),
])
def test_other_forms_of_a_name(line, name):
    edit = parse_patch(f"{line}\n{BLOCK}").files[0]
    assert (edit.path, edit.readings) == (name, ())


@pytest.mark.parametrize("line", ["`a.py` and `b.py`", "__main__", "___", "The title was wrong:", "**Step two**"])
def test_lines_that_name_no_single_file(line):
    assert parse_patch(f"{line}\n{BLOCK}").files[0].path is None


@pytest.mark.parametrize("line", ["_config.yml_", "**_config.yml_**", "_config.yml_:"])
def test_an_unclear_name_is_written_only_when_one_file_fits(twins, line):
    patch = f"{line}\n{FENCED}"
    root = twins("config.yml", "_config.yml")
    report = apply_to_dir(root, patch)
    file = report.files[0]
    assert (report.ok, report.written, file.reason.value) == (False, False, "ambiguous_path")
    assert file.candidates == ("config.yml", "_config.yml")
    assert file.to_dict()["candidates"] == ["config.yml", "_config.yml"]
    assert texts(root, "config.yml", "_config.yml") == [BEFORE, BEFORE]
    assert report.feedback().splitlines()[1:] == [
        "config.yml: rejected.",
        "  the name can mean config.yml or _config.yml, and both exist.",
        "  Send this change again with the exact name of the file, in backticks on the line above it or in "
        "--- a/path and +++ b/path lines.",
    ]
    for gone, left in (("_config.yml", "config.yml"), ("config.yml", "_config.yml")):
        twins("config.yml", "_config.yml")
        (root / gone).unlink()
        report = apply_to_dir(root, patch)
        assert (report.ok, report.files[0].path, texts(root, left), (root / gone).exists()) == (True, left, [AFTER], False)
    (root / "config.yml").unlink(missing_ok=True)
    (root / "_config.yml").unlink(missing_ok=True)
    file = apply_to_dir(root, patch).files[0]
    assert (file.reason.value, file.message) == (
        "file_missing", "the file does not exist, and neither does _config.yml or _config.yml_")


@pytest.mark.parametrize("line", ["*.yml", "**/config.yml", "src/*/config.yml", "`src/*/config.yml`"])
def test_a_pattern_for_several_files_names_none(twins, line):
    root = twins("config.yml", "src/config.yml", "src/a/config.yml")
    assert not apply_to_dir(root, f"{line}\n{BLOCK}").ok
    assert texts(root, "config.yml", "src/config.yml", "src/a/config.yml") == [BEFORE] * 3


def test_three_files_that_fit(twins):
    root = twins("config.yml", "_config.yml", "_config.yml_")
    file = apply_to_dir(root, f"_config.yml_\n{BLOCK}").files[0]
    assert file.message == "the name can mean config.yml or _config.yml or _config.yml_, and all of them exist"
    assert texts(root, *file.candidates) == [BEFORE] * 3


def test_windows_folder_or_escaped_underscore(twins):
    root = twins("src/_config.yml", "src_config.yml")
    patch = f"src\\_config.yml\n{BLOCK}"
    assert apply_to_dir(root, patch).files[0].candidates == ("src_config.yml", r"src\_config.yml")
    assert texts(root, "src/_config.yml", "src_config.yml") == [BEFORE, BEFORE]
    (root / "src_config.yml").unlink()
    assert apply_to_dir(root, patch).ok and texts(root, "src/_config.yml") == [AFTER]


def test_no_file_is_created_under_an_unclear_name(tmp_path):
    empty = "<<<<<<< SEARCH\n=======\ntitle: new\n>>>>>>> REPLACE\n"
    report = apply_to_dir(tmp_path, f"_config.yml_\n{empty}")
    assert report.files[0].message == "the name of the file to create can mean config.yml or _config.yml or _config.yml_"
    assert list(tmp_path.iterdir()) == []
    assert apply_to_dir(tmp_path, f"**_config.yml**\n{empty}").ok
    assert [path.name for path in tmp_path.iterdir()] == ["_config.yml"]


def test_partial_leaves_every_file_that_can_be_meant(twins):
    root = twins("config.yml", "_config.yml", "other.yml")
    report = apply_to_dir(root, f"config.yml\n{BLOCK}\nother.yml\n{BLOCK}\n_config.yml_\n{BLOCK}", partial=True)
    assert [file.status.value for file in report.files] == ["rejected", "applied", "rejected"]
    assert texts(root, "config.yml", "_config.yml", "other.yml") == [BEFORE, BEFORE, AFTER]


def test_folders_named_like_the_prefixes_of_git(twins):
    root = twins("a/util.py", "util.py")
    unclear = f"--- a/util.py\n+++ a/util.py\n{HUNK}"
    assert apply_to_dir(root, unclear).files[0].candidates == ("util.py", "a/util.py")
    assert texts(root, "a/util.py", "util.py") == [BEFORE, BEFORE]
    (root / "util.py").unlink()
    assert apply_to_dir(root, unclear).ok and texts(root, "a/util.py") == [AFTER]
    root = twins("a/util.py", "util.py")
    assert apply_to_dir(root, f"--- a/util.py\n+++ b/util.py\n{HUNK}").ok  # the usual header leaves no doubt
    assert texts(root, "a/util.py", "util.py") == [BEFORE, AFTER]
    fenced = f"```diff\n--- a/util.py\n+++ b/util.py\n{HUNK}```\nAnd `a/util.py`:\n```diff\n{HUNK}```\n"
    root = twins("a/util.py", "util.py")
    assert apply_to_dir(root, fenced).ok and texts(root, "a/util.py", "util.py") == [AFTER, AFTER]


def test_a_file_is_created_in_the_folder_that_exists(tmp_path):
    create = "--- /dev/null\n+++ a/new.py\n@@ -0,0 +1 @@\n+x = 1\n"
    assert apply_to_dir(tmp_path, create).ok and (tmp_path / "new.py").is_file()
    (tmp_path / "new.py").unlink()
    (tmp_path / "a").mkdir()
    file = apply_to_dir(tmp_path, create).files[0]
    assert (file.reason.value, file.candidates) == ("ambiguous_path", ("new.py", "a/new.py"))
    assert apply_to_dir(tmp_path, create.replace("+++ a/", "+++ b/a/")).ok and (tmp_path / "a/new.py").is_file()


def test_rename_lines_carry_no_prefix(twins):
    root = twins("a/util.py", "util.py")
    patch = "diff --git a/a/util.py b/a/tool.py\nsimilarity index 100%\nrename from a/util.py\nrename to a/tool.py\n"
    assert apply_to_dir(root, patch).ok
    assert sorted(path.relative_to(root).as_posix() for path in root.rglob("*.py")) == ["a/tool.py", "util.py"]
    quoted = 'diff --git "a/za\\305\\274.txt" "b/w.txt"\nrename from "za\\305\\274.txt"\nrename to w.txt\n'
    edit = parse_patch(quoted).files[0]
    assert (edit.path, edit.new_path) == ("zaż.txt", "w.txt")
    added = parse_patch("diff --git a/x.py b/y.py\nrename from a/x.py\nrename to b/y.py\n").files[0]
    assert (added.path, added.new_path) == ("x.py", "y.py")  # a model that writes the letters there too


def test_header_with_two_names_that_both_exist(twins):
    root = twins("config.yml", "_config.yml")
    patch = f"--- a/config.yml\n+++ b/_config.yml\n{HUNK}"
    assert apply_to_dir(root, patch).files[0].candidates == ("_config.yml", "config.yml")
    assert texts(root, "config.yml", "_config.yml") == [BEFORE, BEFORE]
    (root / "_config.yml").unlink()
    assert apply_to_dir(root, patch).ok and texts(root, "config.yml") == [AFTER]


def test_block_without_a_name_below_a_text_about_another_file(twins):
    root = twins("src/app.yml", "src/theme.css", "Makefile")
    first = f"src/app.yml\n{BLOCK}"
    again = BLOCK.replace("old", "new").replace("title: new\n>", "title: newer\n>")
    for text, near in (("The rule for theme.css comes next, as discussed before:", "src/theme.css"),
                       ("Then the Makefile, which needs the same title:", "Makefile")):
        file = apply_to_dir(root, f"{first}\n{text}\n{again}").files[0]
        assert (file.reason.value, file.candidates) == ("ambiguous_path", ("src/app.yml", near))
        assert texts(root, "src/app.yml", "src/theme.css", "Makefile") == [BEFORE] * 3
    report = apply_to_dir(root, f"{first}\nNode.js reads console.log in a second place of this file too:\n{again}")
    assert report.ok and texts(root, "src/app.yml") == ["title: newer\nlimit: 1\n"]


def test_a_link_out_of_the_project_is_no_file_that_can_be_meant(twins, tmp_path_factory):
    root = twins("app.yml")
    try:
        (root / "notes.txt").symlink_to(tmp_path_factory.mktemp("other") / "notes.txt")
    except OSError:
        pytest.skip("symbolic links are not available")
    again = BLOCK.replace("old", "new").replace("title: new\n>", "title: newer\n>")
    assert apply_to_dir(root, f"app.yml\n{BLOCK}\nThis is what notes.txt says about the title:\n{again}").ok


def test_fenced_hunk_below_a_text_about_another_file(twins):
    root = twins("src/app.yml", "theme.css", "_config.yml", "config.yml")
    first = f"```diff\n--- a/src/app.yml\n+++ b/src/app.yml\n{HUNK}```\n"
    file = apply_to_dir(root, f"{first}The same for theme.css, which we talked about before:\n```diff\n{HUNK}```\n").files[0]
    assert (file.reason.value, file.candidates) == ("ambiguous_path", ("src/app.yml", "theme.css"))
    unclear = apply_to_dir(root, f"{first}_config.yml_\n```diff\n{HUNK}```\nAnd the next one:\n```diff\n{HUNK}```\n")
    assert [file.path for file in unclear.files] == ["src/app.yml", "config.yml"]
    assert unclear.files[1].reason.value == "ambiguous_path"
    exact = apply_to_dir(root, f"{first}**_config.yml**\n```diff\n{HUNK}```\n")
    assert exact.ok and texts(root, "_config.yml", "config.yml") == [AFTER, BEFORE]


def test_a_name_in_italics_of_the_same_file_is_no_other_file():
    again = f"app.py\n{BLOCK}\nIn _app.py_ the second place needs the same change as the first:\n{BLOCK}"
    assert [(edit.path, len(edit.hunks), edit.mentioned) for edit in parse_patch(again).files] == [("app.py", 2, ())]


def test_choosing_a_file_in_memory():
    patch = f"_config.yml_\n{BLOCK}\nother.yml\n{BLOCK}"
    assert apply_to_text(BEFORE, patch, path="_config.yml").text == AFTER
    assert apply_to_text(BEFORE, patch, path="config.yml").text == AFTER
    with pytest.raises(ValueError, match=r"can mean several of its files: config\.yml or _config\.yml"):
        apply_to_text(BEFORE, f"_config.yml_\n{BLOCK}\n_config.yml\n{BLOCK}", path="config.yml")


def test_command_line_reports_the_names(twins, monkeypatch, capsys):
    root = twins("config.yml", "_config.yml")
    (root / "change.txt").write_text(f"_config.yml_\n{BLOCK}", encoding="utf-8")
    assert main(["apply", str(root / "change.txt"), "--root", str(root), "--json"]) == 1
    file = json.loads(capsys.readouterr().out)["files"][0]
    assert (file["reason"], file["candidates"]) == ("ambiguous_path", ["config.yml", "_config.yml"])
    assert texts(root, "config.yml", "_config.yml") == [BEFORE, BEFORE]

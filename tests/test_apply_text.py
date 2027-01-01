from brillq_patch import Options, Reason, Status, apply_to_text

CODE = (
    "import os\n\n\n"
    "def load(path):\n"
    "    with open(path) as handle:\n"
    "        return handle.read()\n\n\n"
    "def save(path, text):\n"
    "    with open(path, 'w') as handle:\n"
    "        handle.write(text)\n"
)


def test_clean_unified_diff():
    patch = (
        "--- a/io.py\n+++ b/io.py\n@@ -9,3 +9,4 @@\n def save(path, text):\n"
        "     with open(path, 'w') as handle:\n         handle.write(text)\n+        handle.flush()\n"
    )
    result = apply_to_text(CODE, patch)
    assert result.status is Status.APPLIED
    assert result.text.endswith("handle.write(text)\n        handle.flush()\n")
    assert result.hunks[0].strategy == "exact"


def test_wrong_line_numbers_and_counts_do_not_matter_when_unique():
    patch = "@@ -90,7 +91,1 @@\n def load(path):\n-    with open(path) as handle:\n+    with open(path, encoding='utf-8') as handle:\n"
    result = apply_to_text(CODE, patch)
    assert result.status is Status.APPLIED
    assert "encoding='utf-8'" in result.text


def test_trailing_whitespace_and_typographic_quotes():
    patch = "@@\n def save(path, text):   \n-    with open(path, \u2018w\u2019) as handle:\n+    with open(path, 'a') as handle:\n"
    result = apply_to_text(CODE, patch)
    assert result.status is Status.APPLIED
    assert result.hunks[0].strategy in {"unicode", "trailing_whitespace"}
    assert "open(path, 'a')" in result.text


def test_indentation_shift_is_reapplied_to_added_lines():
    patch = "@@\n with open(path) as handle:\n-    return handle.read()\n+    data = handle.read()\n+    return data.strip()\n"
    result = apply_to_text(CODE, patch)
    assert result.status is Status.APPLIED
    assert "        data = handle.read()\n        return data.strip()\n" in result.text


def test_tabs_in_file_and_spaces_in_patch():
    text = "def f():\n\tif x:\n\t\treturn 1\n\treturn 0\n"
    patch = "@@\n     if x:\n-        return 1\n+        return 2\n"
    result = apply_to_text(text, patch)
    assert result.status is Status.APPLIED
    assert result.text == "def f():\n\tif x:\n\t\treturn 2\n\treturn 0\n"


def test_fuzzy_match_with_a_typo_in_context():
    text = "".join(f"value_{i} = compute_something({i}, factor={i * 3})\n" for i in range(30))
    patch = (
        "@@ -11,3 +11,3 @@\n value_10 = compute_somthing(10, factor=30)\n"
        "-value_11 = compute_something(11, factor=33)\n+value_11 = 0\n"
        " value_12 = compute_something(12, factor=36)\n"
    )
    result = apply_to_text(text, patch)
    assert result.status is Status.APPLIED
    assert result.hunks[0].strategy.startswith("fuzzy")
    assert "value_11 = 0\n" in result.text


def test_removed_lines_must_really_match():
    text = "a = 1\nb = 2\nc = 3\n"
    patch = "@@\n a = 1\n-b = 5\n+b = 6\n c = 3\n"
    result = apply_to_text(text, patch)
    assert result.status is Status.REJECTED
    assert result.text == text


def test_ambiguous_hunk_is_rejected_not_guessed():
    text = "x = 1\nprint(x)\n\nx = 1\nprint(x)\n"
    result = apply_to_text(text, "@@\n x = 1\n-print(x)\n+print(x + 1)\n")
    assert result.status is Status.REJECTED
    assert result.hunks[0].reason is Reason.AMBIGUOUS
    assert result.hunks[0].candidates == (1, 4)


def test_line_number_breaks_a_tie_only_when_close():
    text = "x = 1\nprint(x)\n" + "pass\n" * 20 + "x = 1\nprint(x)\n"
    near = apply_to_text(text, "@@ -23,2 +23,2 @@\n x = 1\n-print(x)\n+print(x + 1)\n")
    assert near.status is Status.APPLIED
    assert near.text.endswith("x = 1\nprint(x + 1)\n")
    far = apply_to_text(text, "@@ -12,2 +12,2 @@\n x = 1\n-print(x)\n+print(x + 1)\n")
    assert far.status is Status.REJECTED


def test_anchor_selects_the_right_method():
    text = (
        "class A:\n    def run(self):\n        return 1\n\n"
        "class B:\n    def run(self):\n        return 1\n"
    )
    patch = "*** Begin Patch\n*** Update File: m.py\n@@ class B:\n-        return 1\n+        return 2\n*** End Patch\n"
    result = apply_to_text(text, patch)
    assert result.status is Status.APPLIED
    assert result.text.endswith("class B:\n    def run(self):\n        return 2\n")


def test_insertion_without_context_needs_an_anchor():
    text = "a\nb\nc\n"
    rejected = apply_to_text(text, "@@\n+new line\n")
    assert rejected.status is Status.REJECTED
    assert rejected.hunks[0].reason is Reason.NO_CONTEXT
    anchored = apply_to_text(
        text, "*** Begin Patch\n*** Update File: t\n@@ b\n+new line\n*** End Patch\n"
    )
    assert anchored.text == "a\nb\nnew line\nc\n"


def test_already_applied_is_detected():
    patch = "@@\n def load(path):\n-    with open(path) as handle:\n+    with open(path, 'rb') as handle:\n"
    first = apply_to_text(CODE, patch)
    second = apply_to_text(first.text, patch)
    assert second.status is Status.ALREADY_APPLIED
    assert second.text == first.text


def test_multiple_hunks_out_of_order_and_overlapping():
    text = "".join(f"line {i}\n" for i in range(1, 21))
    patch = "@@\n line 15\n-line 16\n+LINE 16\n@@\n line 3\n-line 4\n+LINE 4\n"
    result = apply_to_text(text, patch)
    assert result.status is Status.APPLIED
    assert "LINE 4" in result.text and "LINE 16" in result.text
    overlapping = "@@\n line 3\n-line 4\n+A\n@@\n-line 4\n line 5\n+B\n"
    assert apply_to_text(text, overlapping).status is Status.REJECTED


def test_all_hunks_or_none_within_a_file():
    text = "a\nb\nc\n"
    result = apply_to_text(text, "@@\n a\n-b\n+B\n@@\n-zzz\n+y\n")
    assert result.status is Status.REJECTED
    assert result.text == text


def test_search_replace_blocks_apply_in_sequence():
    text = "x = 1\ny = 2\n"
    patch = (
        "f.py\n<<<<<<< SEARCH\nx = 1\n=======\nx = 10\n>>>>>>> REPLACE\n"
        "f.py\n<<<<<<< SEARCH\nx = 10\ny = 2\n=======\nx = 10\ny = 20\n>>>>>>> REPLACE\n"
    )
    assert apply_to_text(text, patch).text == "x = 10\ny = 20\n"


def test_crlf_and_missing_final_newline_are_kept():
    text = "one\r\ntwo\r\nthree"
    result = apply_to_text(text, "@@\n one\n-two\n+2\n three\n")
    assert result.text == "one\r\n2\r\nthree"


def test_prose_after_hunk_without_prefix_is_ignored_when_needed():
    text = "a\nb\nc\n"
    patch = "@@\n a\n-b\n+B\nThat is all.\n"
    result = apply_to_text(text, patch)
    assert result.status is Status.APPLIED
    assert result.text == "a\nB\nc\n"


def test_fuzzy_can_be_disabled():
    text = "".join(f"item_{i} = make({i})\n" for i in range(10))
    patch = "@@\n item_3 = mak(3)\n-item_4 = make(4)\n+item_4 = None\n item_5 = make(5)\n"
    assert apply_to_text(text, patch).status is Status.APPLIED
    strict = apply_to_text(text, patch, options=Options(fuzzy=False))
    assert strict.status is Status.REJECTED


def test_changed_lines_beyond_a_short_header_count_are_kept():
    old = "def total(items):\n    net = sum(items)\n    return net\n\n\ndef other():\n    pass\n"
    patch = (
        "@@ -1,3 +1,3 @@\n"
        " def total(items):\n"
        "-    net = sum(items)\n"
        "-    return net\n"
        "+    net = sum(items)\n"
        "+    tax = net * 0.23\n"
        "+    return net + tax\n"
    )
    result = apply_to_text(old, patch)
    assert result.text.startswith("def total(items):\n    net = sum(items)\n    tax = net * 0.23\n    return net + tax\n")
    assert "\ndef other():" in result.text


def test_prose_after_a_hunk_does_not_change_the_file():
    old = "a = 1\nb = 2\nc = 3\n"
    patch = "@@ -1,3 +1,3 @@\n a = 1\n-b = 2\n+b = 20\n c = 3\n- updated the value of b\n"
    result = apply_to_text(old, patch)
    assert result.text in (old, "a = 1\nb = 20\nc = 3\n")


NBSP = "\u00a0"
QUOTED = 'def greet(name):\n    print("Hello, " + name)\n    return name\n'


def test_typographic_characters_are_restored_in_added_lines():
    patch = ("@@\n def greet(name):\n-    print(\u201cHello, \u201d + name)\n"
             "+    print(\u201cHello, \u201d + name.title())\n+    log(\u2018greeted\u2019)\n     return name\n")
    result = apply_to_text(QUOTED, patch)
    assert result.text == ('def greet(name):\n    print("Hello, " + name.title())\n'
                           "    log('greeted')\n    return name\n")
    assert "plain characters restored in 2 added line(s)" in result.hunks[0].message


def test_typographic_characters_the_file_uses_are_kept():
    text = 'TITLE = "\u201cQuoted\u201d"\nNOTE = "plain"\n'
    patch = '@@\n TITLE = "\u201cQuoted\u201d"\n-NOTE = "plain"\n+NOTE = "\u201cnew\u201d"\n'
    result = apply_to_text(text, patch)
    assert result.text == 'TITLE = "\u201cQuoted\u201d"\nNOTE = "\u201cnew\u201d"\n'
    untouched = apply_to_text(QUOTED, '@@\n     return name\n+    # done \u2014 really\n')
    assert "\u2014" in untouched.text          # no damage seen in the context, so nothing is changed


def test_the_language_of_the_file_proves_that_quotes_were_curled():
    text = 'import os\n\n\ndef home():\n    return os.getcwd()\n\n\nNAME = "x"\n'
    patch = "@@\n def home():\n+    log(\u201chome\u201d)\n     return os.getcwd()\n"
    assert '    log("home")\n' in apply_to_text(text, patch, path="app.py").text
    kept = apply_to_text(text, patch)  # no name, so the language is not known and nothing proves the damage
    assert "    log(\u201chome\u201d)\n" in kept.text and "they are written as sent" in kept.hunks[0].message


def test_typographic_change_that_is_the_point_is_kept():
    text = 'Say "hello" to the team.\nPrice: 10 EUR\n'
    curl = '@@\n-Say "hello" to the team.\n+Say \u201chello\u201d to the team.\n'
    assert apply_to_text(text, curl).text.startswith("Say \u201chello\u201d to the team.")
    space = '@@\n-Price: 10 EUR\n+Price: 10' + NBSP + 'EUR\n'
    assert '10' + NBSP + 'EUR' in apply_to_text(text, space).text
    damaged_space = '@@\n Say "hello" to' + NBSP + 'the team.\n-Price: 10 EUR\n+Price:' + NBSP + '12 EUR\n'
    assert "Price: 12 EUR" in apply_to_text(text, damaged_space).text

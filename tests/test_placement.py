"""A change goes to the one place it was meant for, or nowhere."""

from __future__ import annotations

import pytest

from brillq_patch import Options, Reason, Status, apply_to_text

TWO_METHODS = (
    "class Foo:\n    def a(self):\n        x = 1\n        return x\n\n"
    "    def b(self):\n        y = 2\n\n"
    "    def c(self):\n        x = 1\n        return x\n"
)
TWO_CLASSES = (
    "class A:\n    def run(self):\n        return 0\n\n"
    "class B:\n    def run(self):\n        return 1\n"
)


def begin_patch(body: str) -> str:
    return f"*** Begin Patch\n*** Update File: m.py\n{body}*** End Patch\n"


def refused(text: str, patch: str, reason: Reason, **options: object) -> str:
    result = apply_to_text(text, patch, options=Options(**options))
    assert result.status is Status.REJECTED
    assert result.text == text
    failed = [hunk for hunk in result.hunks if hunk.status is Status.REJECTED]
    assert failed[0].reason is reason
    return failed[0].message


def test_exact_line_number_decides_between_twins_in_the_class_git_names():
    patch = "@@ -10,2 +10,2 @@ class Foo:\n         x = 1\n-        return x\n+        return x + 1\n"
    result = apply_to_text(TWO_METHODS, patch)
    assert result.hunks[0].line == 10
    assert result.text.endswith("    def c(self):\n        x = 1\n        return x + 1\n")


def test_section_heading_is_not_an_insertion_point():
    text = "def f():\n    a = 1\n    b = 2\n    return a\n"
    patch = "@@ -3,0 +4 @@ def f():\n+    c = 3\n"
    refused(text, patch, Reason.NO_CONTEXT)
    trusted = apply_to_text(text, patch, options=Options(trust_line_numbers=True))
    assert trusted.text == "def f():\n    a = 1\n    b = 2\n    c = 3\n    return a\n"


def test_order_of_hunks_does_not_decide_between_twins():
    text = "x = 1\nprint(x)\n" + "p\n" * 20 + "mid = 1\n" + "q\n" * 20 + "x = 1\nprint(x)\n"
    first = "@@ -23 +23 @@\n-mid = 1\n+mid = 2\n"
    numbered = apply_to_text(text, first + "@@ -1,2 +1,2 @@\n x = 1\n-print(x)\n+print(y)\n")
    assert numbered.text.startswith("x = 1\nprint(y)\n") and numbered.text.endswith("x = 1\nprint(x)\n")
    refused(text, first + "@@\n x = 1\n-print(x)\n+print(y)\n", Reason.AMBIGUOUS)


def test_line_number_that_is_slightly_off_does_not_pick_a_close_twin():
    text = "a\nfoo(1)\nb\nc\nd\nfoo(1)\ne\n"
    refused(text, "@@ -5 +5 @@\n-foo(1)\n+foo(2)\n", Reason.AMBIGUOUS)
    refused("p\n" * 40 + text, "@@ -47 +47 @@\n-foo(1)\n+foo(2)\n", Reason.AMBIGUOUS)
    assert apply_to_text(text, "@@ -6 +6 @@\n-foo(1)\n+foo(2)\n").hunks[0].line == 6


def test_unique_lines_outside_the_named_block_are_not_touched():
    body = "-        return 1\n+        return 2\n"
    message = refused(TWO_CLASSES, begin_patch("@@ class A:\n" + body), Reason.NOT_FOUND)
    assert "only outside 'class A:'" in message
    assert apply_to_text(TWO_CLASSES, begin_patch("@@ class B:\n" + body)).ok


def test_nested_anchors_select_the_method_of_the_named_class():
    text = TWO_CLASSES.replace("return 0", "return 1")
    body = "@@ class {}\n@@ def run(self):\n-        return 1\n+        return 2\n"
    assert apply_to_text(text, begin_patch(body.format("A:"))).hunks[0].line == 3
    assert apply_to_text(text, begin_patch(body.format("B:"))).hunks[0].line == 7


def test_block_of_an_anchor_in_a_language_with_braces():
    text = (
        "class A\n{\npublic:\n#if X\n    int f() {\n        return 1;\n    }\n};\n\n"
        "class B\n{\n    int f() {\n        return 1;\n    }\n};\n"
    )
    result = apply_to_text(text, begin_patch("@@ class A\n-        return 1;\n+        return 2;\n"))
    assert result.hunks[0].line == 6


def test_anchor_must_be_a_whole_name():
    text = "def load_all():\n    pass\n"
    refused(text, begin_patch("@@ def load\n+    x = 1\n"), Reason.NO_CONTEXT)
    text += "\n\ndef load(path):\n    pass\n"
    result = apply_to_text(text, begin_patch("@@ def load\n+    x = 1\n"))
    assert result.text.endswith("def load(path):\n    x = 1\n    pass\n")


def test_anchor_without_a_name_is_no_anchor():
    refused("def f():\n    ...\n    x\n", "@@ ... @@\n+y\n", Reason.NO_CONTEXT)


def test_repeated_anchor_is_ambiguous_for_an_insertion():
    message = refused("a\nb\na\n", begin_patch("@@ a\n+x\n"), Reason.AMBIGUOUS)
    assert "anchor line" in message


def test_insertion_directly_before_a_replaced_line():
    patch = begin_patch("@@ b\n+NEW\n@@\n-c\n+C\n d\n")
    assert apply_to_text("a\nb\nc\nd\n", patch).text == "a\nb\nNEW\nC\nd\n"


def test_end_of_file_marker_selects_the_last_twin():
    patch = begin_patch("@@\n-x()\n+y()\n*** End of File\n")
    assert apply_to_text("x()\na\nx()\n", patch).text == "x()\na\ny()\n"
    appended = begin_patch("@@\n+tail()\n*** End of File\n")
    assert apply_to_text("x()\n", appended).text == "x()\ntail()\n"


def test_blank_lines_alone_do_not_show_a_place():
    text = "import os\n\nx = 1\n"
    refused(text, "m.py\n<<<<<<< SEARCH\n\n=======\nwhole\nfile\n>>>>>>> REPLACE\n", Reason.NO_CONTEXT)
    patch = "@@ -2 +1,0 @@\n-\n"
    refused(text, patch, Reason.NO_CONTEXT)
    assert apply_to_text(text, patch, options=Options(trust_line_numbers=True)).text == "import os\nx = 1\n"
    under = begin_patch("@@ import os\n-\n")
    assert apply_to_text(text, under).text == "import os\nx = 1\n"
    at_end = begin_patch("@@\n-\n*** End of File\n")
    assert apply_to_text("a\n\nb\n\n", at_end).text == "a\n\nb\n"


# ----------------------------------------------------------------- similarity


def test_similar_function_is_not_mistaken_for_the_named_one():
    text = (
        "def save_user(data):\n    check(data)\n    db.write(data)\n    return True\n\n\n"
        "def save_order(data):\n    db.write(data)\n    return True\n"
    )
    patch = (
        "@@\n def save_user(data):\n-    db.write(data)\n+    db.write(clean(data))\n     return True\n"
    )
    refused(text, patch, Reason.NOT_FOUND)
    # the named function is not in the file at all
    refused(text[text.index("def save_order") :], patch, Reason.NOT_FOUND)


def test_similar_block_with_another_number_is_not_a_match():
    text = "switch (code) {\ncase 12:\n    return first_value(code);\n    break;\n}\n"
    patch = "@@\n case 13:\n-    return first_value(code);\n+    return other_value(code);\n     break;\n"
    refused(text, patch, Reason.NOT_FOUND)


def test_context_line_that_stands_elsewhere_belongs_there():
    text = "total = first(items, a)\nrun(items)\nx\ntotal = first(items, b)\nstop(items)\n"
    patch = "@@\n total = first(items, a)\n-stop(items)\n+halt(items)\n"
    refused(text, patch, Reason.NOT_FOUND)


@pytest.mark.parametrize(
    ("in_file", "in_patch"),
    [
        ("result = compute_total(items, limit=100)", "result = compute_total(items, limit=10)"),
        ("if not is_valid(user, token, session):", "if is_valid(user, token, session):"),
        ("while counter <= maximum_number_of_items:", "while counter < maximum_number_of_items:"),
        ("send(message_text, to=user_ids, retry=no)", "send(message_text, to=user_id, retry=no)"),
        ("send(message_text, to=address, retry=no)", "send(message_text, to=adresse, retry=no)"),
    ],
)
def test_code_the_patch_does_not_know_is_not_removed(in_file, in_patch):
    text = f"user_id = first_value\n{in_file}\nb = 2\n"
    patch = f"@@\n user_id = first_value\n-{in_patch}\n+done()\n b = 2\n"
    refused(text, patch, Reason.NOT_FOUND)


@pytest.mark.parametrize("typed", ["compute_ttal", "compute_totall", "compute_toatl"])
def test_misspelt_word_in_a_removed_line_is_tolerated(typed):
    text = "a = first_value\nresult = compute_total(items, limit=10)\nb = 2\n"
    patch = f"@@\n a = first_value\n-result = {typed}(items, limit=10)\n+result = None\n b = 2\n"
    result = apply_to_text(text, patch)
    assert result.text == "a = first_value\nresult = None\nb = 2\n"
    assert result.hunks[0].strategy.startswith("fuzzy")
    # the name is deliberate when the new line uses it as well
    again = patch.replace("+result = None", f"+result = {typed}(items)")
    refused(text, again, Reason.NOT_FOUND)


def test_similar_twins_are_ambiguous_unless_a_number_decides():
    block = "alpha_value = first(items)\nbeta_value = second(items)\n"
    text = block + "x\n" * 40 + block
    patch = " alpha_value = frst(items)\n-beta_value = second(items)\n+beta_value = 0\n"
    assert "similar to more than one place" in refused(text, "@@\n" + patch, Reason.AMBIGUOUS)
    assert apply_to_text(text, "@@ -43,2 +43,2 @@\n" + patch).hunks[0].line == 43


def test_typos_in_unchanged_lines_are_tolerated():
    text = "def show(co, lasti=1, cache=False, deep=False):\n    write(co, ', ')\n    write(co, ',')\n    end()\n"
    patch = "@@\n def show(co, lasti=1, cache=Fale, deep=False):\n     write(co, ',')\n-    write(co, ',')\n+    stop()\n     end()\n"
    assert apply_to_text(text, patch).text == text.replace("    write(co, ',')\n", "    stop()\n")


def test_unchanged_lines_that_read_differently_in_the_file_are_named():
    text = "def year(date):\n    if date is None:\n        return 0\n    return date.year\n"
    patch = (
        "@@ -1,4 +1,4 @@\n def year(date):\n-    if date is None:\n+    if not date:\n"
        "         return 0\n     return '%04d' % date.year\n"
    )
    result = apply_to_text(text, patch)
    assert result.text == text.replace("date is None", "not date")
    assert result.hunks[0].message == "left line 4 as it is, although the patch shows it differently"
    more = apply_to_text(text, patch.replace("return 0", "return  0;"))
    assert more.hunks[0].message == "left lines 3, 4 as they are, although the patch shows them differently"


def test_dropped_prefix_of_a_bullet_is_not_a_removal():
    text = "- first item of the list\nplain second line here\n"
    patch = "@@\n- first item of the list\n-plain second lin here\n+x\n"
    refused(text, patch, Reason.NOT_FOUND)


# ----------------------------------------------------------------- already applied


def test_insertion_without_following_context_is_not_repeated():
    for text, patch in [
        ("def f(x):\n    return x\n", "@@\n def f(x):\n+    check(x)\n"),
        ("a\nb\nc\n", begin_patch("@@ b\n+new_line\n")),
        ("a\nb()\n", begin_patch("@@\n+tail()\n*** End of File\n")),
        ("f {\n  x()\n", "@@\n   x()\n+}\n"),
    ]:
        once = apply_to_text(text, patch)
        assert once.status is Status.APPLIED
        twice = apply_to_text(once.text, patch)
        assert (twice.status, twice.text) == (Status.ALREADY_APPLIED, once.text)


def test_line_equal_to_its_neighbour_can_be_added():
    text = "start()\nstep(1)\nstep(1)\nstop()\n"
    patch = "@@\n start()\n+step(1)\n step(1)\n"
    assert apply_to_text(text, patch).text == text.replace("start()\n", "start()\nstep(1)\n")
    trailing = "@@ -3 +3,2 @@\n \n+\n"
    assert not apply_to_text("a\n    \n\n", trailing).ok


def test_retry_does_not_change_a_twin_of_the_changed_place():
    block = "def {}():\n    load()\n    run(1)\n    save()\n"
    text = block.format("f") + "p = 0\n" * 30 + block.format("g")
    change = "     load()\n-    run(1)\n+    run(2)\n     save()\n"
    once = apply_to_text(text, "@@ -2,3 +2,3 @@\n" + change)
    assert once.hunks[0].line == 2
    twice = apply_to_text(once.text, "@@ -2,3 +2,3 @@\n" + change)
    assert (twice.status, twice.text) == (Status.ALREADY_APPLIED, once.text)
    message = refused(once.text, "@@ -8,3 +8,3 @@\n" + change, Reason.AMBIGUOUS)
    assert "already present at line 2" in message


def test_lines_that_stand_everywhere_do_not_prove_a_change():
    text = "def f(x):\n    return compute(x)\n\ndef g():\n    return 0\n"
    refused(text, "@@\n-    return calc(x)\n+    return 0\n", Reason.NOT_FOUND)


def test_deletion_is_proven_only_by_both_neighbours():
    text = "import os\ndef f(x):\n    old_call(x, y)\n    return x\n"
    refused(text, "@@\n import os\n def f(x):\n-    old_call(x)\n", Reason.NOT_FOUND)
    done = apply_to_text(text, "@@\n def f(x):\n-    old_call(x, y)\n     return x\n")
    again = apply_to_text(done.text, "@@\n def f(x):\n-    old_call(x, y)\n     return x\n")
    assert again.status is Status.ALREADY_APPLIED
    refused("a()\nz()\n", "@@\n-old()\n", Reason.NOT_FOUND)


# ----------------------------------------------------------------- indentation


def test_smaller_indentation_unit_is_widened():
    text = "def f():\n    if a:\n        x()\n    z()\n"
    patch = "@@\n def f():\n   if a:\n     x()\n+    if b:\n+      y()\n+  w()\n   z()\n"
    result = apply_to_text(text, patch)
    assert result.text == (
        "def f():\n    if a:\n        x()\n        if b:\n            y()\n    w()\n    z()\n"
    )


# ----------------------------------------------------------------- speed


def test_large_rejections_are_quick():
    import time

    text = "".join(f"    value_{i} = compute(item_{i % 97}, key={i})\n" for i in range(4000))
    removed = "".join(f"-    other_{i} = something(item_{i}, k={i * 7})\n" for i in range(40))
    long_line = "ab,cd;" * 20000
    begun = time.perf_counter()
    refused(text, f"@@\n{removed}+x\n", Reason.NOT_FOUND)
    refused(f"a\n{long_line}\nb\n", f"@@\n a\n-{long_line[:-2]}x;\n+x\n b\n", Reason.NOT_FOUND)
    refused("a\nb\n", "@@" + " " * 3000 + "x" + " " * 3000 + "y\n-zzz\n+c\n", Reason.NOT_FOUND)
    assert time.perf_counter() - begun < 15  # minutes, when every line is compared in full


def test_closest_match_names_the_right_line_in_a_large_file():
    text = "".join(f"value_{i} = compute(item_{i})\n" for i in range(300))
    result = apply_to_text(text, "@@\n-value_211 = combine(item_211)\n+x\n")
    closest = result.hunks[0].closest
    assert closest.line == 212
    assert closest.differences == [("value_211 = combine(item_211)", "value_211 = compute(item_211)")]


def test_hunks_may_share_unchanged_lines():
    text = "".join(f"line {i}\n" for i in range(1, 13))
    patch = (
        "@@ -1,7 +1,7 @@\n line 1\n line 2\n line 3\n-line 4\n+LINE 4\n line 5\n line 6\n line 7\n"
        "@@ -5,7 +5,8 @@\n line 5\n line 6\n line 7\n-line 8\n+LINE 8\n+line 8b\n line 9\n line 10\n"
        "@@ -9,3 +10,4 @@\n line 9\n line 10\n+line 10b\n line 11\n"
    )
    result = apply_to_text(text, patch)
    assert result.ok
    expected = text.replace("line 4\n", "LINE 4\n").replace("line 8\n", "LINE 8\nline 8b\n")
    assert result.text == expected.replace("line 10\n", "line 10\nline 10b\n")


@pytest.mark.parametrize("second", [
    " line 4\n-line 5\n+E\n",       # line 4 is unchanged here and replaced there
    "-line 4\n+four\n line 5\n",    # both replace line 4
    "-line 3\n line 4\n line 5\n",  # line 3 is unchanged there and removed here
])
def test_hunks_that_contradict_each_other_are_refused(second):
    text = "".join(f"line {i}\n" for i in range(1, 8))
    message = refused(text, "@@\n line 3\n-line 4\n+D\n line 5\n@@\n" + second, Reason.AMBIGUOUS)
    assert message.startswith("overlaps hunk ")


def test_lines_added_twice_between_the_same_lines_are_refused():
    text = "a\nb\nc\nd\n"
    refused(text, "@@\n a\n b\n+x\n c\n@@\n b\n+y\n c\n d\n", Reason.AMBIGUOUS)
    refused(text, "@@\n a\n b\n+x\n@@\n b\n+y\n c\n d\n", Reason.AMBIGUOUS)
    meeting = apply_to_text(text, "@@\n a\n b\n+x\n@@\n+y\n c\n d\n")
    assert meeting.text == "a\nb\nx\ny\nc\nd\n"


def test_blank_unchanged_lines_at_the_edges_need_not_stand_in_the_file():
    text = "def f():\n    a = 1\n    return a\ndef g():\n    pass\n"
    patch = "@@ -1,5 +1,5 @@\n \n def f():\n-    a = 1\n+    a = 2\n     return a\n \n"
    result = apply_to_text(text, patch)
    assert result.text == text.replace("a = 1", "a = 2")
    assert "2 blank unchanged line(s)" in result.hunks[0].message
    at_end = apply_to_text(text, "@@ -4,3 +4,4 @@\n def g():\n     pass\n+    return\n \n")
    assert at_end.text == text + "    return\n"
    assert apply_to_text(at_end.text, "@@ -4,3 +4,4 @@\n def g():\n     pass\n+    return\n \n").text == at_end.text


def test_blank_line_and_text_after_the_last_change_are_ignored_together():
    text = "def f():\n    a = 1\n    return a\ndef g():\n    pass\n"
    patch = "@@ -4,9 +4,9 @@\n def g():\n-    pass\n+    return f() + 1\n \n[end of a.py]\n"
    result = apply_to_text(text, patch)
    assert result.text == text.replace("pass", "return f() + 1")
    assert "1 blank unchanged line(s)" in result.hunks[0].message
    assert "1 trailing line(s)" in result.hunks[0].message
    assert apply_to_text(result.text, patch).status is Status.ALREADY_APPLIED


def test_blank_edges_do_not_hide_that_nothing_else_shows_the_place():
    refused("a\nb\n", "@@ -1,2 +1,3 @@\n \n+x\n \n", Reason.NOT_FOUND)
    refused("a\nb\na\nb\n", "@@ -9,3 +9,3 @@\n \n-a\n+x\n b\n \n", Reason.NOT_FOUND)


def test_hunk_that_changes_nothing_does_not_hold_up_the_others():
    text = "a\nb\nc\n"
    change = "@@ -1,2 +1,2 @@\n a\n-b\n+B\n"
    result = apply_to_text(text, change + "@@ -7,2 +7,2 @@\n not\n there\n")
    assert result.text == "a\nB\nc\n"
    assert result.hunks[1].message == "the hunk contains no changes"
    # Where the header promises a change that the lines do not show, something got lost.
    refused(text, change + "@@ -7,2 +7,3 @@\n not\n there\n", Reason.NOT_FOUND)
    refused(text, change + "@@\n not\n there\n", Reason.NOT_FOUND)
    refused(text, "@@ -7,2 +7,2 @@\n not\n there\n", Reason.NOT_FOUND)


def test_line_that_opens_a_block_around_shown_lines_keeps_its_indentation():
    text = (
        'def fit(model, x, weight=None):\n    """Fit the model."""\n    if weight is not None:\n'
        "        model.fit(x, weight)\n    else:\n        model.fit(x)\n    return model\n"
    )
    patch = (
        '@@ -1,5 +1,6 @@\n def fit(model, x, weight=None):\n     """Fit the model."""\n+    if model.ready:\n'
        "         if weight is not None:\n             model.fit(x, weight)\n         else:\n"
    )
    assert apply_to_text(text, patch).text == text.replace(
        '"""Fit the model."""\n', '"""Fit the model."""\n    if model.ready:\n')


def test_added_line_keeps_the_depth_that_the_line_beside_it_confirms():
    text = "total = add(\n    first,\n    second)\n\n\ndef load(path):\n    with open(path) as f:\n        return f.read()\n"
    space_lost = "@@ -1,6 +1,7 @@\n total = add(\n    first,\n    second)\n+total += 1\n \n \n def load(path):\n"
    assert apply_to_text(text, space_lost).text == text.replace("second)\n", "second)\ntotal += 1\n")
    shown_deeper = (
        "@@ -6,3 +6,5 @@\n def load(path):\n+    if path is None:\n+        return None\n"
        "         with open(path) as f:\n             return f.read()\n"
    )
    assert apply_to_text(text, shown_deeper).text == text.replace(
        "def load(path):\n", "def load(path):\n    if path is None:\n        return None\n")


def test_hunk_written_twice_is_carried_out_once():
    text = "a\nb\nc\n"
    hunk = "@@ -1,3 +1,4 @@\n a\n b\n+x\n c\n"
    result = apply_to_text(text, hunk * 3)
    assert result.text == "a\nb\nx\nc\n"
    assert [item.message for item in result.hunks] == ["", "the hunk repeats hunk 1", "the hunk repeats hunk 1"]
    assert apply_to_text(result.text, hunk * 3).status is Status.ALREADY_APPLIED
    # The same lines with another number mean another place, and the file has only one.
    refused(text, hunk + hunk.replace("-1,3 +1,4", "-40,3 +41,4"), Reason.AMBIGUOUS)
    refused(text, hunk.replace(" c", " d") * 2, Reason.NOT_FOUND)

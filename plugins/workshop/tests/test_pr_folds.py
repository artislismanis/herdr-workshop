"""The summary on top of a PR description and the folds below it: docs/reference/pipelines.md, "The PR description"."""

import isolation  # noqa: F401
import json
import os
import random
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fakes import SUMMARY, Case, old_order, to_draft  # noqa: E402
from workshop.engine_base import AFTER_MERGE, pr_text  # noqa: E402
from workshop.engine_after_merge import AfterMerge, _steps_by_heading  # noqa: E402
from workshop.features import protected_edit, second_check  # noqa: E402
from workshop.gate_background import first_paragraph  # noqa: E402
from workshop.pipeline import contract_text  # noqa: E402
from workshop.pr_folds import SENT, fold, fold_new, lines_on_top, squash_message, with_edits  # noqa: E402
from workshop.review import fenced, folds, section,sections, with_gaps, with_own_lines  # noqa: E402
from workshop.tools import Tools  # noqa: E402

URL = "https://github.com/o/r/pull/9"
REVERT = "## How to revert\n\nRevert the squash commit.\n"
HEAD = "| Criterion | Status | Evidence |\n|---|---|---|\n"


def table(*rows):
    return HEAD + "".join(f"| {name} | {status} | `t.py` |\n" for name, status in rows)


def described(*parts, summary=SUMMARY):
    return "\n".join([summary, *parts, REVERT])


def on_top(text):
    return text[: text.index("<details>")]


def titles(text):
    return [line.removeprefix("<details><summary>").removesuffix("</summary>") for line in text.splitlines() if line.startswith("<details>")]


class Folding(unittest.TestCase):
    def test_each_section_is_in_a_fold_with_its_count_or_result(self):
        text = fold(described(f"## Testing\n\n{table(('a', 'pass'), ('b', 'unverified'), ('c', 'pass'), ('d', 'fail'))}", "## Departures\n\n- one\n  - a part of it\n- two\n", "## Odd\n\n```\nx\n```\n"))
        self.assertEqual(titles(text), ["Tests and acceptance criteria: 2 pass, 1 failed, 1 not checked", "Departures: 2", "Odd: 3 lines", "How to revert: Revert the squash commit."])
        self.assertTrue(text.startswith("**What:**"))

    def test_a_criterion_that_is_no_pass_has_a_line_on_top(self):
        text = on_top(fold(described(f"## Testing\n\n{table(('It adds up', 'pass'), ('It is fast', 'unverified'), ('It is safe', 'fail'))}")))
        self.assertIn("\n- Not checked: It is fast\n- Failed: It is safe\n", text)
        self.assertNotIn("adds up", text)

    def test_past_three_the_top_gives_the_number_of_the_rest(self):
        text = fold(described(f"## Testing\n\n{table(*((f'Line {n}', 'fail') for n in range(5)))}"))
        self.assertEqual([line for line in on_top(text).splitlines() if line.startswith("- ")], ["- Failed: Line 0", "- Failed: Line 1", "- Failed: Line 2", "- 2 more that did not pass are in the table below"])
        self.assertIn("| Line 4 | fail |", text)

    def test_another_table_beside_the_criteria_is_not_read_as_criteria(self):
        rows = table(("It adds up", "pass"))
        for name, other in (
            ("timings", "| Case | Before | After |\n|---|---|---|\n| small | 2 s | 1 s |\n| large | 9 s | 3 s |\n"),
            ("a word of a status", "| Test | Base | Change |\n|:--|---|--:|\n| `test_lock` | fail | pass |\n"),
            ("a status column", "| Run | Status |\n|---|---|\n| first | unverified |\n"),
            ("statuses for columns", "| Suite | Pass | Fail |\n|---|---|---|\n| unit | 40 | 0 |\n"),
            ("a rule under a failed row", "| Test | Base | Change |\n|---|---|---|\n| `a` | fail | 1 |\n|---|---|---|\n| `b` | fail | 2 |\n"),
        ):
            for place, tables in (("below", f"{rows}\n{other}"), ("above", f"{other}\n{rows}"), ("under a small heading", f"{rows}\n### More\n\n{other}")):
                with self.subTest(name, place=place):
                    body = described(f"## Testing\n\n{tables}")
                    text = fold(body)
                    self.assertEqual(on_top(text).strip(), SUMMARY.strip())
                    self.assertEqual(titles(text)[0], "Tests and acceptance criteria: 1 pass")
                    self.assertIn(other, text)
                    self.assertEqual(Checked().problem(body), "")

    def test_a_criterion_in_a_second_table_or_below_a_gap_still_counts(self):
        for more in ("| # | Criterion | Status |\n|---|---|---|\n| 2 | It is safe | fail |\n", "| It is safe | fail | `t.py` |\n", "| Case | Before |\n|---|---|\n| small | 2 s |\n\n| It is safe | fail | `t.py` |\n"):
            with self.subTest(more):
                text = fold(described(f"## Testing\n\n{table(('It adds up', 'pass'))}\n{more}"))
                self.assertIn("\n- Failed: It is safe\n", on_top(text))
                self.assertEqual(titles(text)[0], "Tests and acceptance criteria: 1 pass, 1 failed")

    def test_a_rule_line_anywhere_hides_no_criterion(self):
        rows = table(("a", "pass"), ("b", "fail"), ("c", "**unverified**")).splitlines(keepends=True)
        for at in range(2, len(rows) + 1):
            for more in (rows[1], rows[1] * 2, "|-|\n", "|:-:|\n"):
                with self.subTest(at=at, more=more):
                    text = fold(described("## Testing\n\n" + "".join([*rows[:at], more, *rows[at:]])))
                    self.assertIn("\n- Failed: b\n- Not checked: c\n", on_top(text))
                    self.assertEqual(titles(text)[0], "Tests and acceptance criteria: 1 pass, 1 failed, 1 not checked")

    def test_a_header_with_no_gap_above_it_is_one_more_row(self):
        text = fold(described(f"## Testing\n\n{table(('It adds up', 'pass'))}| Case | Before | After |\n|---|---|---|\n| small | fail | 1 s |\n"))
        self.assertIn("\n- No valid status: Case\n- Failed: small\n", on_top(text))
        self.assertEqual(titles(text)[0], "Tests and acceptance criteria: 1 pass, 1 failed, 1 with another status")

    def test_the_steps_to_do_by_hand_stay_in_the_open(self):
        text = fold(described("## Release steps\n\n- run it\n", "## After merge\n\n`look`\n", "## Known gaps\n\n- one\n"))
        self.assertIn("## Release steps\n\n- run it\n\n## After merge\n\n`look`\n", on_top(text))
        self.assertEqual(titles(text), ["Known gaps: 1", "How to revert: Revert the squash commit."])

    def test_a_section_that_would_break_its_fold_stays_open(self):
        for name, odd in (("tags of its own", "## Odd\n\n<details>\n\nx\n\n</details>\n"), ("a stray end", "## Odd\n\nx</details>\n")):
            with self.subTest(name):
                text = fold(described("## Before\n\n- b\n", odd, "## Release steps\n\n- run it\n"))
                self.assertEqual(titles(text.replace(odd, "")), ["Before: 1", "How to revert: Revert the squash commit."])
                self.assertIn(f"</details>\n\n{odd}\n## Release steps", text)
                self.assertEqual([section(text, name) for name in ("before", "release steps", "how to revert")], [["- b"], ["- run it"], ["Revert the squash commit."]])
        text = fold(f"{SUMMARY}\n## Before\n\n- b\n\n## Odd\n\n```\nopen\n")
        self.assertEqual((titles(text), section(text, "before")), (["Before: 1"], ["- b"]))
        self.assertTrue(text.endswith("</details>\n\n## Odd\n\n```\nopen\n"))

    def test_a_tag_named_in_code_folds_and_one_in_a_title_is_plain(self):
        text = fold(described("## Notes\n\nIt adds a `<details>` line & more.\n", "## Shown\n\n```html\n<details>\n```\n"))
        self.assertEqual(titles(text)[:2], ["Notes: It adds a &lt;details&gt; line &amp; more.", "Shown: 3 lines"])

    def test_the_headings_of_a_template_keep_their_order(self):
        text = fold(described("## Description\n\nx\n", f"## Testing\n\n{table(('a', 'pass'))}", "## Checklist\n\n- [ ] y\n"))
        self.assertEqual([line for line in text.splitlines() if line.startswith("## ")], ["## Description", "## Testing", "## Checklist", "## How to revert"])


class Properties(unittest.TestCase):
    """On many generated descriptions, from a fixed seed."""

    NAMES = ("Testing", "Departures", "Release steps", "After merge", "Known gaps", "Old faults", "Protected files", "Notes", "How to revert")
    LINES = ("- one", "- two `<details>`", "  - under", "", "", "Plain words.", "### Below", "| a | pass | x |", "```\n## Not one\n</details>\n```", "<details>", "</details>", "1. first", "<!-- note -->", "a </details> b", "> said", "- [ ] After merge, look")

    def texts(self):
        pick = random.Random(1453)
        for _ in range(500):
            parts = []
            for name in pick.choices(self.NAMES, k=pick.randint(1, 6)):
                parts.append("\n".join([f"{pick.choice(('#', '##', '##'))} {name}", *([table(("a", pick.choice(("pass", "fail", "unverified"))))] if name == "Testing" else []), *pick.choices(self.LINES, k=pick.randint(0, 6))]))
            yield "\n".join([SUMMARY, *parts, *(["```", "left open"] if pick.random() < 0.1 else [])])

    def test_a_section_reads_the_same_from_the_folded_text(self):
        for text in self.texts():
            for name in self.NAMES:
                for blanks in (False, True):
                    with self.subTest(text=text, name=name):
                        self.assertEqual(sections(fold(text), name.lower(), blanks=blanks), sections(text, name.lower(), blanks=blanks))

    def test_folding_twice_changes_nothing_and_no_line_is_lost(self):
        for text in self.texts():
            once = fold(text)
            with self.subTest(text=text):
                self.assertEqual(fold(once), once)
                left = iter(once.splitlines())
                self.assertTrue(all(line in left for line in text.splitlines()))  # each one, in its order

    def test_a_line_added_twice_is_there_once(self):
        for text in self.texts():
            for form in (text, fold(text), text.replace("\n", "\r\n")):
                with self.subTest(form=form):
                    gaps = with_gaps(form, ["- new"])
                    self.assertEqual(section(gaps, "known gaps").count("- new"), 1)
                    self.assertEqual(with_gaps(gaps, ["- new"]), gaps)
                    own = with_own_lines(form, "Old faults", lambda line: line == "- new", ["- new"])
                    self.assertIn("- new", section(own, "old faults"))
                    self.assertEqual(with_own_lines(own, "Old faults", lambda line: line == "- new", ["- new"]), own)

    def test_a_new_section_in_a_folded_text_gets_a_fold_with_its_count(self):
        for text in self.texts():
            for form in (fold(text), fold(text).replace("\n", "\r\n")):
                for name, add in (("Known gaps", lambda form: with_gaps(form, ["- new"])), ("Protected files", lambda form: with_own_lines(form, "Protected files", lambda line: line == "- new", ["- new"]))):
                    if section(form, name.lower()) or f"# {name}" in form:
                        continue
                    with self.subTest(form=form, name=name):
                        self.assertIn(f"<details><summary>{name}: 1</summary>\n\n## {name}\n\n- new\n\n</details>", add(form).replace("\r\n", "\n"))

    def test_what_a_person_added_or_changed_stays(self):
        pick = random.Random(1453)
        texts = [fold(text) for text in self.texts()]
        for sent, ours in zip(texts, texts[1:]):
            lines = sent.splitlines()
            at = pick.randrange(len(lines))
            theirs = "\n".join([*lines[:at], "Added by hand.", f"{lines[at]} changed by hand", *lines[at + 1 :]])
            with self.subTest(sent=sent, ours=ours):
                kept = with_edits(sent, theirs, ours).splitlines()
                self.assertIn("Added by hand.", kept)
                self.assertIn(f"{lines[at]} changed by hand", kept)
                self.assertEqual(with_edits(sent, sent, ours), ours)

    def test_no_line_of_ours_is_lost_beside_one_they_added(self):
        for sent, ours in zip(texts := [fold(text) for text in self.texts()][:300], texts[1:]):
            kept = with_edits(sent, f"{sent}\nAdded by hand.", ours).splitlines()
            with self.subTest(sent=sent, ours=ours):
                self.assertTrue(set(line for line in ours.splitlines() if not line.startswith("<details>")) <= set(kept))


class SmallHeadings(unittest.TestCase):
    """A template whose sections start with `###`, ahead of the first `##`."""

    TEXT = described("### Changes\n\n" + "word " * 120 + "\n\n#### Detail\n\nx\n", "### Release steps\n\n- run it\n")

    def test_they_fold_and_do_not_count_as_the_summary(self):
        self.assertEqual(pr_text(mock.Mock(**{"exists.return_value": True, "read_text.return_value": f"1 Title\n\n{self.TEXT.replace('Nothing', 'Run it')}"}), "1", [])[2], "")
        text = fold(self.TEXT)
        self.assertEqual([said.partition(":")[0] for said in titles(text)], ["Changes", "How to revert"])
        self.assertEqual(fold(text), text)
        for name in ("changes", "detail", "release steps", "how to revert"):
            self.assertEqual(section(text, name), section(self.TEXT, name))

    def test_one_under_a_bigger_heading_stays_in_its_section(self):
        text = fold(described("## Notes\n\nx\n\n### Below\n\ny\n"))
        self.assertEqual(titles(text), ["Notes: x", "How to revert: Revert the squash commit."])

    def problem(self, body, built="", template=""):
        path = mock.Mock(**{"exists.return_value": True, "read_text.return_value": f"1 Title\n\n{body}"})
        return pr_text(path, "1", [], built, template=template)[2]

    def test_a_section_of_the_template_inside_another_goes_back(self):
        template = "### Changes\n\n<!-- what -->\n\n### Checklist\n"
        steps = SUMMARY.replace("Nothing", "Run it")
        for above in ("## Release steps\n\n- run it\n", "## After merge\n\nlook\n", "## Testing\n\nx\n", "## Departures\n\n- one\n"):
            with self.subTest(above):
                heading = above.splitlines()[0]
                self.assertIn(f"`### Checklist` is below `{heading}`", self.problem(described("### Changes\n\nx\n", above, "### Checklist\n\ny\n", summary=steps), template=template))
                self.assertEqual(self.problem(described("### Changes\n\nx\n", "### Checklist\n\ny\n", above, summary=steps), template=template), "")

    def test_the_steps_keep_their_small_headings(self):
        for name in ("Release steps", "After merge"):
            body = f"## {name}\n\n### Prod\n\n- run it\n\n#### Then\n\n- look\n"
            text = described(body, summary=SUMMARY.replace("Nothing", "Run it"))
            for source, given in (("none", {}), ("the builder", {"built": body}), ("the template", {"template": body}), ("a template without it", {"template": "### Changes\n"}), ("a bigger one of the template", {"template": "## Prod\n"})):
                with self.subTest(name, source=source):
                    self.assertEqual(self.problem(text, **given), "")
            self.assertIn(body, on_top(fold(text)))

    def test_with_no_word_on_the_template_one_in_the_steps_goes_back_unless_the_builder_has_it(self):
        body = "## Release steps\n\n### Prod\n\n- run it\n"
        text = described(body, summary=SUMMARY.replace("Nothing", "Run it"))
        self.assertIn("`### Prod` is below `## Release steps`", self.problem(text, template=None))
        self.assertEqual(self.problem(text, built=body, template=None), "")

    def test_a_small_heading_in_any_other_section_passes(self):
        self.assertEqual(self.problem(described("## Notes\n\n### Below\n\ny\n")), "")
        nested = "## Notes\n\n### Below\n\ny\n"
        self.assertEqual(self.problem(described(nested), template=nested), "")

    def test_a_fold_a_person_made_round_one_is_theirs(self):
        text = "## Release steps\n\n- run\n\n<details><summary>SQL</summary>\n\n### Query\n\nselect 1\n\n</details>\n"
        self.assertEqual(folds(text.splitlines()), [])

    def test_a_line_added_above_a_block_left_open_stays_below_the_summary(self):
        text = with_gaps(f"{SUMMARY}\n### Odd\n\n```\nopen\n", ["- new"])
        self.assertTrue(text.startswith("**What:**"))
        self.assertLess(text.index("- new"), text.index("### Odd"))


class Merged(unittest.TestCase):
    """What a person changed on GitHub, merged with the text of the next round."""

    def merged(self, sent, change, ours):
        sent, ours = fold(described(*sent)), fold(described(*ours))
        theirs = change(sent)
        self.assertNotEqual(theirs, sent)
        text = with_edits(sent, theirs, ours)
        self.assertEqual(text.count("<details>"), text.count("</details>"), text)
        return text

    def test_a_new_departure_keeps_its_fold_where_a_failed_line_went(self):
        failed, passed = (f"## Testing\n\n{table(('It is fast', status))}" for status in ("fail", "pass"))
        for name, to in (("taken out", ""), ("noted", "- Failed: It is fast, and I know\n")):
            with self.subTest(name):
                text = self.merged([failed], lambda sent: sent.replace("- Failed: It is fast\n", to), [failed.replace("fail", "pass"), "## Departures\n\n- two\n"])
                self.assertEqual(titles(text), ["Tests and acceptance criteria: 1 pass", "Departures: 1", "How to revert: Revert the squash commit."])
                self.assertEqual("and I know" in text, bool(to))

    def test_a_new_line_stays_where_the_person_took_out_the_old_one(self):
        for heading, old, new in (
            ("Departures", "- S3: the test file is long", "- S3: the test file is short"),
            ("Departures", "- one", "- another thing"),
            ("Known gaps", "- 2 notes on security were left out", "- 3 notes on security were left out"),
            ("Release steps", "- Run `migrate 12` on prod", "- Run `migrate 13` on prod"),
            ("Release steps", "Run `migrate 12` on prod", "Run `migrate 13` on prod"),
            ("After merge", "Read log 1", "Read log 2"),
            ("Notes", "- [ ] After merge: read log 1", "- [ ] After merge: read log 2"),
            ("Notes", "```\nrun 1\n```", "```\nrun 2\n```"),
        ):
            for name, cut in (("the line", old), ("the section", f"## {heading}\n\n{old}")):
                with self.subTest(old, cut=name):
                    text = self.merged([f"## {heading}\n\n{old}\n"], lambda sent: sent.replace(cut, ""), [f"## {heading}\n\n{new}\n"])
                    self.assertEqual([line for line in section(text, heading.lower())], new.splitlines())
                    self.assertNotIn(old, text)

    def test_both_lines_stay_where_both_changed_a_step_a_check_or_an_item(self):
        for heading, old, theirs, new in (
            ("Release steps", "- Run `migrate 12` on prod", "- Run `migrate 12` on prod (done)", "- Run `migrate 13` on prod"),
            ("After merge", "Read log 1", "Read log 1 at noon", "Read log 2"),
            ("Known gaps", "- 2 notes on security were left out", "- 2 notes on security were left out!", "- 3 notes on security were left out"),
        ):
            with self.subTest(old):
                text = self.merged([f"## {heading}\n\n{old}\n"], lambda sent: sent.replace(old, theirs), [f"## {heading}\n\n{new}\n"])
                self.assertEqual(sorted(section(text, heading.lower())), sorted([theirs, new]))

    def test_a_new_failed_line_on_top_stays(self):
        one, two = (f"## Testing\n\n{table((name, 'fail'))}" for name in ("Loads in 1 second", "Loads in 2 seconds"))
        text = self.merged([one], lambda sent: sent.replace("- Failed: Loads in 1 second\n", ""), [two])
        self.assertIn("- Failed: Loads in 2 seconds\n", on_top(text))

    def test_theirs_stays_alone_where_both_changed_plain_words(self):
        text = self.merged(["## Notes\n\nIt reads the old log.\n"], lambda sent: sent.replace("the old log.", "the old log, by hand."), ["## Notes\n\nIt reads the new log.\n"])
        self.assertEqual(section(text, "notes"), ["It reads the old log, by hand."])

    def test_a_section_or_line_taken_out_stays_out_where_ours_is_the_same(self):
        parts = ["## Departures\n\n- one\n- two\n", "## Notes\n\nx\n"]
        self.assertEqual(section(self.merged(parts, lambda sent: sent.replace("- one\n", ""), parts), "departures"), ["- two"])
        gone = "<details><summary>Notes: x</summary>\n\n## Notes\n\nx\n\n</details>\n\n"
        self.assertEqual(titles(self.merged(parts, lambda sent: sent.replace(gone, ""), parts)), ["Departures: 2", "How to revert: Revert the squash commit."])

    def test_a_section_they_moved_renamed_or_unfolded_stays_so(self):
        parts = ["## Departures\n\n- one\n", "## Notes\n\nx\n"]
        ours = [*parts, "## Known gaps\n\n- new\n"]
        gone = "<details><summary>Notes: x</summary>\n\n## Notes\n\nx\n\n</details>\n\n"
        moved = self.merged(parts, lambda sent: sent.replace(gone, "").replace("<details>", f"{gone}<details>", 1), ours)
        self.assertEqual([said.partition(":")[0] for said in titles(moved)], ["Notes", "Known gaps", "Departures", "How to revert"])
        renamed = self.merged(parts, lambda sent: sent.replace("## Notes", "## Remarks"), ours)
        self.assertEqual((section(renamed, "remarks"), "## Notes" in renamed), (["x"], False))
        opened = self.merged(parts, lambda sent: sent.replace(gone, "## Notes\n\nx\n\n"), ours)
        self.assertEqual([said.partition(":")[0] for said in titles(opened)], ["Departures", "Known gaps", "How to revert"])

    def test_no_new_line_of_ours_and_no_line_of_theirs_is_ever_lost(self):
        pick = random.Random(1453)
        texts = [fold(text.replace("\n# ", "\n## ")) for text in Properties().texts()]  # a `#` section would hold the `##` ones below it
        for sent, ours in zip(texts, texts[1:]):
            lines = sent.splitlines()
            code = fenced(lines)
            cut, end = sorted(pick.choices([n for n in range(len(lines)) if n not in code], k=2))  # half a code block would take in the sections below it
            theirs = "\n".join([*lines[:cut], *(["- by hand"] if pick.random() < 0.5 else []), *lines[end:]])
            kept = with_edits(sent, theirs, ours)
            with self.subTest(sent=sent, theirs=theirs, ours=ours):
                self.assertEqual("- by hand" in theirs, "- by hand" in kept)
                for name in Properties.NAMES:
                    new = set(section(ours, name.lower())) - set(lines)
                    self.assertEqual(new - set(section(kept, name.lower())), set(), kept)


class OnTop(unittest.TestCase):
    """What goes above the text of a person, once they have edited a description."""

    def test_the_steps_are_whole_with_no_heading_and_no_open_code_block(self):
        text = fold(described("## Release steps\n\n### Prod\n\n- run it\n\n```\n### Not one\n```\n", "## After merge\n\nlook\n"))
        self.assertEqual(lines_on_top(text), "**Release steps:**\n\n**Prod**\n\n- run it\n\n```\n### Not one\n```\n\n")
        self.assertEqual(lines_on_top(f"{SUMMARY}\n## Release steps\n\n```\nrun it"), "**Release steps:**\n\n```\nrun it\n```\n\n")

    def test_a_text_with_neither_has_nothing_on_top(self):
        for part in ("## Notes\n\nx\n", "## Release steps\n\nNone.\n", "## Release steps\n\n- n/a\n", "## Protected files\n"):
            with self.subTest(part):
                self.assertEqual(lines_on_top(fold(described(part))), "")

    def test_the_gate_and_the_squash_message_read_the_text_as_without_it(self):
        text = fold(described("## Release steps\n\n### Prod\n\n- run it\n", "## Protected files\n\n- `.mcp.json`: it moved\n"))
        both = f"{lines_on_top(text)}By hand.\n\n{text}"
        self.assertEqual(lines_on_top(text).count("\n- "), 2)
        for name in ("release steps", "protected files", "how to revert"):
            self.assertEqual(section(both, name), section(text, name))
        self.assertEqual(folds(both.splitlines())[0][0] - folds(text.splitlines())[0][0], len(both.splitlines()) - len(text.splitlines()))
        self.assertEqual(squash_message(both, []), SUMMARY.strip())

    def test_the_old_lines_on_top_leave_nothing_behind(self):
        texts = [fold(text) for text in Properties().texts()]
        for sent, ours in zip(texts, texts[1:]):
            top = lines_on_top(sent)
            with self.subTest(sent=sent, ours=ours):
                self.assertEqual(with_edits(top + sent, f"{top}By hand.\n\n{sent}", ours), with_edits(sent, f"By hand.\n\n{sent}", ours))


class Checked(unittest.TestCase):
    def problem(self, body):
        path = mock.Mock(**{"exists.return_value": True, "read_text.return_value": f"1 Title\n\n{body}"})
        return pr_text(path, "1", [])[2]

    def test_a_whole_summary_passes_and_each_missing_or_empty_line_is_named(self):
        self.assertEqual(self.problem(described()), "")
        for line in SUMMARY.splitlines():
            label = line.partition(":**")[0] + ":**"
            with self.subTest(label):
                self.assertIn(f"no `{label}` line", self.problem(described(summary=SUMMARY.replace(f"{line}\n", ""))))
                self.assertIn(f"`{label}` line on top is empty", self.problem(described(summary=SUMMARY.replace(line, label))))
        first, second, *rest = SUMMARY.splitlines()
        self.assertIn("in this order", self.problem(described(summary="\n".join([second, first, *rest, ""]))))
        self.assertIn("no `**What:**` line", self.problem(described(summary=f"Hello.\n\n{SUMMARY}")))

    def test_100_words_pass_and_101_go_back(self):
        room = 100 - len(SUMMARY.split())
        steps = f"## Release steps\n\n{'word ' * 200}\n\n## After merge\n\n{'word ' * 200}\n"
        for more, said in ((0, ""), (1, "has 101 words, and the limit is 100")):
            with self.subTest(more):
                problem = self.problem(described(steps, summary=f"{SUMMARY.replace('Nothing', 'Read')}{'word ' * (room + more)}\n"))
                self.assertIn(said, problem) if said else self.assertEqual(problem, "")

    def test_the_lines_of_workshop_count_too(self):
        rows = f"## Testing\n\n{table(('It is fast', 'fail'))}"
        summary = SUMMARY.replace("Nothing.", "word " * (100 - len(SUMMARY.split())))
        self.assertIn("has 104 words", self.problem(described(rows, summary=summary)))

    def test_nothing_to_check_goes_back_where_there_is_something(self):
        for name, part, said in (
            ("a fail", f"## Testing\n\n{table(('a', 'fail'))}", "a criterion that is not a pass"),
            ("not checked", f"## Testing\n\n{table(('a', 'unverified'))}", "a criterion that is not a pass"),
            ("a step", "## Release steps\n\n- run it\n", "a release step"),
        ):
            with self.subTest(name):
                self.assertIn(said, self.problem(described(part)))
                self.assertEqual(self.problem(described(part, summary=SUMMARY.replace("Nothing.", "Run it first."))), "")
        self.assertEqual(self.problem(described(f"## Testing\n\n{table(('a', 'pass'))}", "## Release steps\n\nNone.\n")), "")

    def test_the_text_has_a_release_step_only_where_the_gate_finds_one(self):
        lines = ["", "None.", "n/a", "---", "___", "-", "1.", "2024.", "- run it", "    ---", "<!-- x -->", "<!-- x", "-->", "### Prod", "#### On call", "```", "~~~"]
        rng = random.Random(1453)
        found = set()
        for _ in range(600):
            steps = "\n".join(rng.choices(lines, k=rng.randint(1, 4)))
            body = described("## Release steps\n\n" + steps + "\n")
            gate = bool(_steps_by_heading(sections(body, "release steps", blanks=True)))
            found.add(gate)
            with self.subTest(steps):
                self.assertEqual("a release step" in self.problem(body), gate)
                self.assertEqual(bool(lines_on_top(body)), gate)
        self.assertEqual(found, {True, False})

    def test_the_prompt_asks_for_the_summary_and_each_departure_to_weigh(self):
        said = contract_text("pr-text.md")
        for part in ("`**What:**`", "`**Why:**`", "`**Context:**`", "`**Check before you merge:**`", "Add one line above the folds for each departure the person must weigh."):
            self.assertIn(part, said)


class Read(unittest.TestCase):
    TEXT = described(f"## Testing\n\n{table(('a', 'pass'))}", "## Departures\n\n- S3: why\n", "## Release steps\n\n- run it\n", "## After merge\n\n`look`\n")

    def test_the_release_gate_reads_both_forms_alike(self):
        for text in (self.TEXT, fold(self.TEXT), fold(self.TEXT).replace("\n", "\r\n")):
            source = SimpleNamespace(get=lambda key: SimpleNamespace(body="", description=None))
            steps, _ = AfterMerge._release_steps(SimpleNamespace(source_for=lambda run: source), SimpleNamespace(key="1"), {"body": text})
            self.assertEqual(steps, ["- run it"])
            self.assertTrue(AFTER_MERGE.search(text.replace("\r\n", "\n")))
            self.assertEqual((section(text, "departures"), section(text, "how to revert"), len(section(text, "testing"))), (["- S3: why"], ["Revert the squash commit."], 3))

    def test_a_person_s_own_details_read_as_before(self):
        text = "## Release steps\n\n- run\n\n<details><summary>SQL</summary>\n\nselect 1\n\n</details>\n"
        self.assertEqual(section(text, "release steps"), ["- run", "<details><summary>SQL</summary>", "select 1", "</details>"])

    def test_what_a_change_does_is_its_what_line_alone(self):
        self.assertEqual(first_paragraph(f"1 Title\n\n{described()}"), "Moves the facts.")
        self.assertEqual(first_paragraph("1 Title\n\nIt reads.\nAll of it.\n\nMore.\n"), "It reads.\nAll of it.")


class Added(unittest.TestCase):
    """What workshop adds to a PR that is open, as `list_notes` and `list_files` do."""

    FAULTS = {"- `7`:": "- `7`: an old one"}

    def notes(self, body, listed, notes):
        said = SimpleNamespace(body=body)
        engine = mock.Mock()
        engine.store.all.return_value = []
        engine.tools.pr_state = lambda *_, **__: {"body": said.body}
        engine.tools.edit_pr_body = lambda work, pr, text: setattr(said, "body", text)
        with mock.patch.object(second_check, "second_verdicts", return_value={"k": {"notes": notes, "listed": listed}}), mock.patch.object(second_check, "verdict_key", return_value="k"):
            second_check.list_notes(engine, SimpleNamespace(pr=URL, worktree="/w", repo_path="/r"))
        return said.body

    def files(self, body, found):
        said = SimpleNamespace(body=body)
        engine = mock.Mock()
        engine.store.all.return_value = []
        engine.tools.pr_state = lambda *_, **__: {"body": said.body}
        engine.tools.edit_pr_body = lambda work, pr, text: setattr(said, "body", text)
        engine.store.peek.return_value = SimpleNamespace(worktree="/w", repo_path="/r")
        with mock.patch.object(protected_edit, "_lines", return_value=found), mock.patch.object(protected_edit, "read_state", return_value={URL: {"repo": "r", "key": "1", "found": found}}):
            protected_edit.list_files(engine, SimpleNamespace(pr=URL, repo="r", key="1"))
        return said.body

    def test_a_note_goes_in_the_fold_and_the_count_goes_up_and_down(self):
        text = fold(described("## Known gaps\n\n- one\n"))
        more = self.notes(text, "", "two")
        self.assertIn("<details><summary>Known gaps: 2</summary>\n\n## Known gaps\n\n- one\n\n- two\n\n</details>", more)
        self.assertEqual(section(more, "how to revert"), ["Revert the squash commit."])
        self.assertIn("Known gaps: 1", with_gaps(more, [], {"- two"}))

    def test_a_file_and_an_old_fault_get_folds_of_their_own_which_go_when_empty(self):
        text = fold(described())
        line = "- `.mcp.json`: it moved"
        both = self.files(text, {"work_items": self.FAULTS, "lines": {".mcp.json": line}, "branch": [".mcp.json"]})
        self.assertEqual(titles(both), ["Old faults: 1", "Protected files: 1", "How to revert: Revert the squash commit."])
        self.assertEqual((section(both, "old faults"), section(both, "protected files")), (["- `7`: an old one"], [line]))
        self.assertEqual(self.files(both, {"work_items": self.FAULTS, "lines": {".mcp.json": line}, "branch": [".mcp.json"]}), both)
        self.assertEqual(titles(self.files(both, {"lines": {}, "branch": []})), ["Old faults: 1", "How to revert: Revert the squash commit."])

    def test_a_second_file_or_old_fault_goes_in_the_fold_that_is_there(self):
        body, faults, files, listed = fold(described("## Notes\n\nx\n")), {}, {}, []
        for number, name in enumerate((".mcp.json", "a/.mcp.json", "b/.mcp.json"), 1):
            faults[f"- `{number}`:"] = f"- `{number}`: an old one"
            files[name] = f"- `{name}`: it moved"
            body = self.files(body, {"work_items": dict(faults), "lines": dict(files), "branch": list(files)})
            listed.append(titles(body))
            self.assertEqual((section(body, "old faults"), section(body, "protected files")), (list(faults.values()), list(files.values())))
        self.assertEqual(listed, [["Notes: x", f"Old faults: {n}", f"Protected files: {n}", "How to revert: Revert the squash commit."] for n in (1, 2, 3)])
        files.popitem()
        self.assertIn("Protected files: 2", titles(self.files(body, {"lines": files, "branch": list(files)})))

    def test_a_line_with_a_tag_of_its_own_stays_in_its_fold(self):
        line, shown = "- it closes </details> twice", "- it closes &lt;/details> twice"
        for had in ("", "## Known gaps\n\n- one\n"):
            with self.subTest(had):
                text = with_gaps(fold(described(had)), [line])
                self.assertEqual(titles(text), [f"Known gaps: {2 if had else 1}", "How to revert: Revert the squash commit."])
                self.assertEqual(section(text, "known gaps")[-1], shown)
                self.assertEqual(with_gaps(text, [line]), text)
                self.assertNotIn(shown, with_gaps(text, [], {line}))
        own = [with_own_lines(fold(described()), "Old faults", lambda said: said.startswith("- it"), [line])]
        own.append(with_own_lines(own[0], "Old faults", lambda said: said.startswith("- it"), [line]))
        self.assertEqual((own[1], section(own[0], "old faults")), (own[0], [shown]))

    def test_an_old_pr_keeps_its_text_and_line_ends_and_a_new_section_is_folded(self):
        old = "It does.\n\n## Known gaps\n\n- one\n\n## How to revert\n\nRevert.\n".replace("\n", "\r\n")
        self.assertEqual(self.notes(old, "", "two"), old.replace("- one\r\n", "- one\r\n\r\n- two\r\n"))
        found = self.files(old, {"work_items": self.FAULTS})
        fresh = "<details><summary>Old faults: 1</summary>\n\n## Old faults\n\n- `7`: an old one\n\n</details>\n\n".replace("\n", "\r\n")
        self.assertEqual(found, old.replace("## How to revert", f"{fresh}## How to revert"))
        self.assertEqual(fold_new(old, old), old)


class Rounds(Case):
    """Two rounds of `open-pr` on one PR, with GitHub's copy of its text."""

    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": str(self.root / "none")})
        env.start()
        self.addCleanup(env.stop)
        self.body = ""
        self.tools.create_pr = lambda work, branch, base, title, body: self.sent(body)
        self.tools.edit_pr = lambda work, pr, title, body: self.sent(body)
        self.tools.edit_pr_body = lambda work, pr, body: self.sent(body)
        self.tools.pr_state = lambda url, fresh=False: {"state": "OPEN", "isDraft": True, "baseRefName": "main", "reviewDecision": "", "body": self.body}
        self.run_ = self.engine.start("repo", "DE-1", self.root, "main", old_order(to_draft("pr-text")), self.source)

    def sent(self, body):
        self.body, self.tools.pr = body, URL
        return URL

    def draft(self, body):
        (self.kept() / "pr.md").write_text(f"DE-1 Title\n\n{body}", encoding="utf-8")
        self.run_.step = self.run_.index_of("open-pr")
        self.engine._draft_pr(self.run_)
        self.engine.save(self.run_)
        self.assertNotEqual(self.run_.current and self.run_.current["id"], "pr-text", (self.kept() / "open-pr.md").exists())

    def failed(self):
        return [e["reason"] for e in self.engine.store.events(self.run_) if e["type"] == "check_failed" and "last text" in e["reason"]]

    def test_the_text_that_opens_a_pr_has_the_summary_and_folds(self):
        self.draft(described(f"## Testing\n\n{table(('a', 'pass'))}"))
        self.assertEqual([line.partition(":**")[0] for line in self.body.splitlines()[:4]], ["**What", "**Why", "**Context", "**Check before you merge"])
        self.assertEqual(titles(self.body)[0], "Tests and acceptance criteria: 1 pass")

    def test_generated_texts_go_out_whole_with_small_headings_in_the_steps(self):
        pick = random.Random(1453)
        for _ in range(60):
            self.body = self.tools.pr = self.run_.pr = ""
            some = lambda: "\n".join(pick.choices(("- one", "Plain words.", "### Below", "### Prod", "#### Then", "- [ ] look", "", "```\n## Not one\n```"), k=pick.randint(1, 6)))  # noqa: E731
            parts = [f"## {name}\n\n{some()}\n" for name in pick.sample(("Release steps", "After merge", "Notes", "Known gaps"), k=4)]
            text = described(*parts, summary=SUMMARY.replace("Nothing", "Run it"))
            with self.subTest(text=text):
                self.draft(text)
                left = iter(self.body.splitlines())
                self.assertTrue(all(line in left for line in text.strip().splitlines()))
                self.assertEqual(fold(self.body), self.body)
                held = [number for first, last in folds(self.body.splitlines()) for number in range(first, last)]
                for name in ("Release steps", "After merge"):
                    self.assertEqual(sections(self.body, name.lower(), blanks=True), sections(text, name.lower(), blanks=True))
                    self.assertNotIn(self.body.splitlines().index(f"## {name}"), held)

    def test_a_section_of_the_template_below_the_steps_never_goes_out(self):
        (Path(self.run_.worktree) / "pull_request_template.md").write_text("### Changes\n\n### Checklist\n", encoding="utf-8")
        steps, changes = "## Release steps\n\n### Prod\n\n- run it\n", "### Changes\n\nIt moves.\n\n### Checklist\n\n- [ ] y\n"
        with self.assertRaisesRegex(AssertionError, "'pr-text' == 'pr-text'"):  # `draft` checks that no text goes back
            self.draft(described(steps, changes, summary=SUMMARY.replace("Nothing", "Run it")))
        said = (self.kept() / "open-pr.md").read_text(encoding="utf-8")
        self.assertEqual((self.body, "`### Changes` is below `## Release steps`" in said, "### Prod" in said), ("", True, False))
        self.draft(described(changes, steps, summary=SUMMARY.replace("Nothing", "Run it")))
        self.assertEqual(titles(self.body)[:2], ["Changes: It moves.", "Checklist: 1"])
        self.assertIn(steps, self.body)

    def test_an_edit_between_two_rounds_stays_and_theirs_wins(self):
        self.draft(described("## Notes\n\nFirst words.\n", "## Known gaps\n\n- one\n"))
        self.body = self.body.replace("Nobody could find them.", "Mine, by hand.").replace("- one\n", "- one\n- added by hand\n").replace("\n", "\r\n")
        self.draft(described("## Notes\n\nOther words.\n", "## Known gaps\n\n- one\n- two\n", summary=SUMMARY.replace("Nobody could find them.", "They were lost.")))
        self.assertIn("**Why:** Mine, by hand.", self.body)
        self.assertNotIn("They were lost.", self.body)
        self.assertEqual(sorted(section(self.body, "known gaps")), ["- added by hand", "- one", "- two"])
        self.assertIn("Known gaps: 3", titles(self.body))
        self.assertIn("Other words.", self.body)
        self.assertNotIn("First words.", self.body)
        self.draft(described("## Notes\n\nThird words.\n"))
        self.assertIn("**Why:** Mine, by hand.", self.body)
        self.assertIn("- added by hand", self.body)
        self.assertEqual(self.failed(), [])

    def test_the_line_of_a_protected_file_or_an_old_fault_comes_back(self):
        moved, other, fault = "- `.mcp.json`: it moved", "- `.claude/settings.json`: a new right", "- `7`: an old one"
        found = lambda *lines: {"work_items": {"- `7`:": fault}, "lines": dict(zip((".mcp.json", ".claude/settings.json"), lines)), "branch": [".mcp.json", ".claude/settings.json"][: len(lines)]}  # noqa: E731
        for name, change in (
            ("taken out", lambda text: text.replace(f"{moved}\n", "").replace(f"{fault}\n", "")),
            ("reworded", lambda text: text.replace("it moved", "a typo fix").replace("an old one", "nothing")),
        ):
            for lines in ([moved], [moved, other]):
                with self.subTest(name, lines=lines):
                    self.body, self.tools.pr = "", ""
                    self.run_.pr = ""
                    with mock.patch.object(protected_edit, "_lines", return_value=found(moved)):
                        self.draft(described())
                    self.body = change(self.body)
                    self.assertNotIn(moved, self.body)
                    with mock.patch.object(protected_edit, "_lines", return_value=found(*lines)):
                        self.draft(described())
                    self.assertEqual((section(self.body, "protected files"), section(self.body, "old faults")), (lines, [fault]))
                    self.assertIn(f"Protected files: {len(lines)}", titles(self.body))

    def test_no_edit_hides_a_protected_file_or_a_release_step(self):
        moved, other, third = "- `.mcp.json`: it moved", "- `.claude/settings.json`: a new right", "- `a/.mcp.json`: a new one"
        found = lambda *lines: {"lines": dict(zip((".mcp.json", ".claude/settings.json", "a/.mcp.json"), lines)), "branch": [".mcp.json", ".claude/settings.json", "a/.mcp.json"][: len(lines)]}  # noqa: E731
        steps = lambda *said: described("## Release steps\n\n" + "\n".join(said) + "\n", summary=SUMMARY.replace("Nothing", "Run it"))  # noqa: E731
        block = lambda files, said: "\n".join([f"<details><summary>Protected files: {len(files)}</summary>", "", *files, "", "</details>", "", "**Release steps:**", "", *said, "", ""])  # noqa: E731
        whole = lambda text: text[text.index("<details><summary>Protected") : text.index("<details><summary>How")]  # noqa: E731
        around = lambda opened, closed: lambda text: text.replace(moved, f"{opened}\n{moved}\n{closed}")  # noqa: E731
        drawn = "```mermaid\nflowchart LR\n  a-->b\n  accDescr {"
        for name, theirs, change in (
            ("<rp> above it all", "<rp>", lambda text: f"<rp>\n\n{text}"),
            ("<rp> round the line", "<rp>", around("<rp>", "</rp>")),
            ("a drawn block round the line", drawn, around(drawn, "}\n```")),
            ("a drawn block above it all", drawn, lambda text: f"{drawn}\n    ```\n{text}"),
            ("a drawn block in a list", "- ```mermaid\n  accDescr {", lambda text: text.replace(moved, f"- ```mermaid\n  accDescr {{\n  {moved}\n  }}\n  ```")),
            ("a comment round the fold", "<!--", lambda text: text.replace(whole(text), f"<!--\n{whole(text)}-->\n\n")),
            ("a comment round the steps", "<!-- ## Release steps", lambda text: text.replace("## Release steps\n\n- run 1\n", "<!-- ## Release steps\n\n- run 1\n-->\n")),
            ("a comment above it all", "<!--", lambda text: f"<!--\n{text}"),
            ("a split title", '<div title="', around('<div title="', '">')),
            ("the lines taken out", "By hand.", lambda text: text.replace(moved, "By hand.").replace("- run 1\n", "")),
        ):
            with self.subTest(name):
                self.body = self.tools.pr = self.run_.pr = ""
                with mock.patch.object(protected_edit, "_lines", return_value=found(moved)):
                    self.draft(steps("- run 1"))
                self.body = change(self.body).replace("\n", "\r\n")
                with mock.patch.object(protected_edit, "_lines", return_value=found(moved, other)):
                    self.draft(steps("- run 1", "- run 2"))
                    top = block([moved, other], ["- run 1", "- run 2"])
                    self.assertEqual(self.body[: len(top)], top)
                    self.assertIn(theirs, self.body[len(top) :])
                    once = self.body
                    self.draft(steps("- run 1", "- run 2"))
                    self.assertEqual(self.body.rstrip(), once.rstrip())
                self.body = f"<rp>\n{self.body}"
                with mock.patch.object(protected_edit, "_lines", return_value=found(moved, other, third)):
                    self.draft(steps("- run 3"))
                top = block([moved, other, third], ["- run 3"])
                self.assertEqual(self.body[: len(top)], top)
                self.assertTrue(self.body[len(top) :].startswith("<rp>\n"))
                self.assertIn(theirs, self.body[len(top) :])
                self.assertEqual(self.body.count("**Release steps:**"), 1)

    def test_the_lines_on_top_go_once_the_edit_does(self):
        text = described("## Release steps\n\n- run it\n", summary=SUMMARY.replace("Nothing", "Run it"))
        for _ in range(2):
            self.draft(text)
            self.assertEqual(self.body, fold(text.strip()))
        self.body = f"By hand.\n\n{self.body}"
        self.draft(text)
        self.assertEqual(self.body, f"**Release steps:**\n\n- run it\n\nBy hand.\n\n{fold(text.strip())}")
        self.body = self.body.replace("By hand.\n\n", "")
        self.draft(text)
        self.assertEqual(self.body, fold(text.strip()))

    def test_an_edit_of_a_line_on_top_moves_below_ours(self):
        text = described("## Release steps\n\n- run it\n", summary=SUMMARY.replace("Nothing", "Run it"))
        self.draft(text)
        self.body = f"By hand.\n\n{self.body}"
        self.draft(text)
        self.body = self.body.replace("- run it", "- run it, done", 1)
        self.draft(text)
        top = "**Release steps:**\n\n- run it\n\n"
        self.assertTrue(self.body.startswith(top))
        self.assertIn("- run it, done\n", self.body[len(top) : self.body.index("**What:**")])

    def test_a_file_a_push_added_goes_on_top_in_the_next_round(self):
        lines = {".mcp.json": "- `.mcp.json`: it moved", "a/.mcp.json": "- `a/.mcp.json`: a new one"}
        found = lambda *paths: mock.patch.object(protected_edit, "_lines", return_value={"lines": {path: lines[path] for path in paths}, "branch": list(paths)})  # noqa: E731
        with found(".mcp.json"):
            self.draft(described())
            self.body = f"<rp>\n\n{self.body}"
            self.draft(described())
        with found(*lines):
            protected_edit.list_files(self.engine, self.run_)
            self.assertEqual(section(self.body, "protected files"), list(lines.values()))
            self.draft(described())
        top = "\n".join(["<details><summary>Protected files: 2</summary>", "", *lines.values(), "", "</details>", "", ""])
        self.assertTrue(self.body.startswith(f"{top}<rp>\n"), self.body)
        self.assertEqual(titles(self.body), ["Protected files: 2", "Protected files: 2", "How to revert: Revert the squash commit."])

    def test_a_line_workshop_added_since_is_not_taken_for_theirs(self):
        self.draft(described())
        self.engine.store.write(second_check.SECOND_VERDICTS, {second_check.verdict_key(self.run_): {"notes": "a slow start", "url": URL}})
        second_check.list_notes(self.engine, self.run_)
        self.assertIn("- a slow start", self.body)
        self.engine.store.write(second_check.SECOND_VERDICTS, {})
        self.draft(described())
        self.assertNotIn("slow start", self.body)

    def test_a_copy_that_is_missing_or_broken_sends_the_whole_text_and_says_why(self):
        for number, broken in enumerate((None, "{", json.dumps({"pr": "https://github.com/o/r/pull/1", "body": "x"}), "[]"), 1):
            with self.subTest(broken):
                self.draft(described())
                before = len(self.failed())
                self.body += "\nBy hand."
                path = self.kept() / SENT
                path.unlink() if broken is None else path.write_text(broken, encoding="utf-8")
                self.draft(described())
                self.assertEqual(self.body, fold(described().strip()))
                self.assertEqual(len(self.failed()), before + 1)


class Squash(unittest.TestCase):
    def merge(self, body, *commits, allowed="squashMergeAllowed"):
        methods = {key: key == allowed for key in ("squashMergeAllowed", "mergeCommitAllowed", "rebaseMergeAllowed")}
        pr = {"body": body, "commits": [{"messageHeadline": "x", "messageBody": said} for said in commits]}
        with mock.patch("workshop.tools.run_json", side_effect=lambda *argv, **_: methods if argv[1] == "repo" else pr), mock.patch("workshop.tools.run") as ran:
            Tools.__new__(Tools).merge(URL, False, "abc1234")
        return ran.call_args.args

    def test_the_message_is_the_summary_on_github_with_no_html(self):
        body = fold(described(f"## Testing\n\n{table(('It is fast', 'fail'))}", "## Release steps\n\n- run it\n", summary=SUMMARY.replace("Nothing.", "Look <b>twice</b> &amp; ask <!-- x -->.")))
        argv = self.merge(body.replace("Moves the facts.", "Edited by hand.").replace("\n", "\r\n"))
        self.assertEqual(argv[:-1], ("gh", "pr", "merge", URL, "--squash", "--match-head-commit", "abc1234", "--body"))
        self.assertEqual(argv[-1], SUMMARY.replace("Moves the facts.", "Edited by hand.").replace("Nothing.", "Look twice & ask .") + "\n- Failed: It is fast")

    def test_a_pr_with_no_summary_or_another_method_merges_with_no_message(self):
        for body, allowed, flag in (("Old.\n\n## Testing\n\nx\n", "squashMergeAllowed", "--squash"), ("", "squashMergeAllowed", "--squash"), (fold(described()), "mergeCommitAllowed", "--merge")):
            with self.subTest(body=body, allowed=allowed):
                self.assertEqual(self.merge(body, allowed=allowed), ("gh", "pr", "merge", URL, flag, "--match-head-commit", "abc1234"))

    def test_the_message_is_the_summary_where_a_person_put_something_above_it(self):
        text = fold(described("## Testing\n\nx\n"))
        for above in ("Read this first.", "<!-- mine -->", "### Summary", "## Summary\n\nMine."):
            with self.subTest(above):
                self.assertEqual(squash_message(f"{above}\n\n{text}", []), SUMMARY.strip())
        self.assertEqual(squash_message("## Description\n\n**What:** x\n\n## Testing\n\ny\n", []), "")

    def test_the_credit_of_each_author_and_a_revert_line_stay(self):
        a, b = "Co-authored-by: A <a@x.test>", "Co-Authored-By: B <b@x.test>"
        body = fold(described("## Description\n\nReverts o/r#1\n\nThis reverts commit 0123456789abcdef.\n"))
        self.assertEqual(self.merge(body, f"Words.\n\n{a}", f"{a.lower()}\n{b}")[-1], f"{SUMMARY}\nReverts o/r#1\nThis reverts commit 0123456789abcdef.\n\n{a}\n{b}")

    def test_code_and_links_in_the_summary_stay(self):
        said = SUMMARY.replace("Moves the facts.", "Reads `<details>` lines, see <https://x.test>.")
        self.assertEqual(squash_message(described(summary=said), []), said.strip())


class Marks(unittest.TestCase):
    def test_a_fold_with_no_end_still_reads_and_takes_a_line(self):
        text = "## Release steps\n\n- run\n\n<details><summary>Known gaps: 1</summary>\n\n## Known gaps\n\n- one\n"
        self.assertEqual(folds(text.splitlines()), [(4, 9)])
        self.assertEqual(section(text, "release steps"), ["- run"])
        self.assertEqual(section(with_gaps(text, ["- two"]), "known gaps"), ["- one", "- two"])


if __name__ == "__main__":
    unittest.main()

"""The words a release step can start with: features/release_steps.md."""

import isolation  # noqa: F401
import contextlib
import io
import random
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_engine_after_merge as landing_tests  # noqa: E402
import test_merge_by_tick  # noqa: E402
from workshop import gate_background  # noqa: E402
from workshop.engine_after_merge import _steps_by_heading  # noqa: E402
from workshop.features import release_steps, status  # noqa: E402
from workshop.prompts import __file__ as PROMPTS  # noqa: E402
from workshop.sources import WorkItem  # noqa: E402

HEAD = "## Release steps\n\n"


class Starts(unittest.TestCase):
    def test_a_start_counts_in_any_case_and_after_a_bullet_number_checkbox_or_bold_mark(self):
        for word, kind in (("Before the merge:", "before"), ("BY YOU:", "you"), ("measure:", "measure"), ("Before the merge", "before")):
            for mark in ("", "- ", "* ", "1. ", "2) ", "- [ ] ", "- [x] ", "**", "- **", "> "):
                with self.subTest(word=word, mark=mark):
                    self.assertEqual(release_steps.start(f"{mark}{word} do it"), kind)
        self.assertEqual(release_steps.start("- **Before the merge**: do it"), "before")

    def test_a_word_inside_a_step_is_no_start(self):
        for line in ("Refresh it before the merge", "Measurement: none", "By your leave: no", "Before the merger of the two"):
            self.assertEqual(release_steps.start(line), "", line)

    def test_each_prompt_that_asks_for_release_steps_explains_all_three_starts(self):
        asks = [path for path in Path(PROMPTS).parent.glob("*.md") if re.search(r"list it under (a )?`#+ Release steps`", path.read_text(encoding="utf-8"))]
        self.assertEqual({path.name for path in asks}, {"build.md", "tasks.md", "write-work-item.md", "interview-work-item.md", "staged-join.md"})
        for path in asks:
            for word in ("`Before the merge:", "`By you:", "`Measure:"):
                with self.subTest(prompt=path.name, word=word):
                    self.assertIn(word, path.read_text(encoding="utf-8"))


def made(rng):
    """A list of release steps, and the group each step belongs to by the marker in it."""
    lines, wanted = [], {}
    for number in range(rng.randint(1, 6)):
        word, kind = rng.choice((("", "hand"), ("Before the merge: ", "before"), ("By you: ", "you"), ("Measure: ", "measure")))
        mark = rng.choice(("- ", "* ", "1. ", "- [ ] ", "- **"))
        tail = " Aim: under 5. Ready: in a week." if kind == "measure" else ""
        lines.append(f"{mark}{word}step-{number} now.{tail}")
        wanted[f"step-{number}"] = kind
        if rng.random() < 0.4:
            lines.append(f"  - detail of step-{number}")
        if rng.random() < 0.2:
            lines.append("")
    return lines, wanted


class Sorting(unittest.TestCase):
    def test_each_step_lands_in_one_group_and_no_line_is_lost(self):
        rng = random.Random(1414)
        for _ in range(500):
            lines, wanted = made(rng)
            found = release_steps.sort(lines)
            self.assertEqual([line for _, chunk in found for line in chunk], lines)
            for marker, kind in wanted.items():
                self.assertEqual([one for one, chunk in found if re.search(rf"\b{marker}\b", "\n".join(chunk))], [kind], (marker, lines))

    def test_the_gate_lists_no_step_of_before_the_merge_and_no_measure_step(self):
        rng = random.Random(7)
        for _ in range(500):
            lines, wanted = made(rng)
            left = "\n".join(release_steps.gate(lines))
            for marker, kind in wanted.items():
                self.assertEqual(bool(re.search(rf"\b{marker}\b", left)), kind in ("hand", "you"), (marker, lines))

    def test_a_list_with_no_start_gives_the_same_release_file_and_box_as_before(self):
        rng = random.Random(11)
        pieces = ["- Refresh it.", "Restart the service.", "  - then check", "### On the server", "```", "rm x", "", "| Step | Who |", "|---|---|", "| Do a | me |", "Run it before the merge of the next one.", "1. Measure twice and cut once."]
        for _ in range(500):
            lines = [rng.choice(pieces) for _ in range(rng.randint(0, 8))]
            steps = _steps_by_heading([lines])
            self.assertEqual(release_steps.gate(steps), steps)
            self.assertEqual(release_steps.measures(steps), [])

    def test_a_measure_step_with_no_aim_or_no_time_is_a_step_by_hand(self):
        for line, kind in (("Measure: errors. Aim: none. Ready: Friday.", "measure"), ("Measure: errors. Ready: Friday.", "hand"), ("Measure: errors. Aim: none.", "hand"), ("Measure: errors. Aim: . Ready: Friday.", "hand")):
            self.assertEqual([one for one, _ in release_steps.sort([line])], [kind], line)

    def test_a_step_under_a_heading_that_starts_before_the_merge_holds_and_leaves_the_gate(self):
        lines = ["### Before the merge", "- Freeze the table.", "### After", "- Thaw it."]
        self.assertEqual(release_steps.before_merge(lines), "Freeze the table.")
        self.assertEqual(release_steps.gate(lines), ["### After", "- Thaw it."])


class Holds(unittest.TestCase):
    def setUp(self):
        self.lands = test_merge_by_tick.Lands("test_it_merges_at_the_head_it_read_and_logs_it")  # its set-up, and none of its tests
        self.addCleanup(self.lands.doCleanups)
        self.lands.setUp()

    def tick(self, steps):
        self.lands.tools.pr["body"] = HEAD + steps
        return self.lands.tick()

    def status(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            status.show_status(self.lands.engine, self.lands.cfg())
        return out.getvalue()

    def test_the_tick_merges_a_pr_whose_release_steps_are_done_by_hand_after(self):
        self.assertTrue(self.tick("- Refresh the data.\n- By you: tell the team.\n"))

    def test_a_step_before_the_merge_holds_and_status_quotes_it_on_one_line_with_no_token(self):
        secret = "ghp_" + "a1B2" * 9
        self.assertEqual(self.tick(f"- Before the merge rotate the key\n  with {secret}\n"), [])
        [line] = [line for line in self.status().splitlines() if line.startswith("unmerged")]
        self.assertIn("Before the merge rotate the key with", line)
        self.assertNotIn(secret, line)

    def test_a_step_before_the_merge_in_the_work_item_holds_too(self):
        self.lands.source.get = lambda key: WorkItem(key, "Title", HEAD + "- Before the merge: add the secret.\n")
        self.assertEqual(self.tick(""), [])


class Waits(unittest.TestCase):
    URL = landing_tests.Deploy.URL
    delivered, merged = landing_tests.Deploy.delivered, landing_tests.Deploy.merged
    setUp = landing_tests.Deploy.setUp

    def test_after_the_merge_the_gate_lists_the_steps_by_hand_and_no_step_of_before(self):
        self.merged("main", HEAD + "- Before the merge: add the secret.\n- Refresh the data.\n")
        run = self.engine.land(self.delivered())
        self.assertEqual((run.stands, run.current["id"]), ("wait", "release"))
        self.assertEqual((self.engine.store.files(run) / "release.md").read_text(), "# Release steps\n\n- Refresh the data.\n")

    def test_a_list_of_steps_before_the_merge_alone_opens_no_gate(self):
        self.merged("main", HEAD + "- Before the merge: add the secret.\n")
        run = self.engine.land(self.delivered())
        self.assertEqual((run.how, run.label), ("merged", "in prod"))

    def test_the_question_box_leaves_out_a_step_of_before_and_a_measure_step(self):
        steps = HEAD + "- Before the merge: add the secret.\n- Refresh the data.\n- Measure: errors. Aim: 0. Ready: Friday.\n"
        run = self.delivered()
        folder = self.engine.store.files(run)
        (folder / "build.md").write_text(steps, encoding="utf-8")
        (folder / "release.md").write_text("# Release steps\n\n- Refresh the data.\n", encoding="utf-8")
        self.assertEqual(gate_background.release_steps(run, folder), ["Release step 1: Refresh the data."])
        with mock.patch.object(release_steps, "gate", lambda lines: lines):
            self.assertEqual(len(gate_background.release_steps(run, folder)), 3)


if __name__ == "__main__":
    unittest.main()

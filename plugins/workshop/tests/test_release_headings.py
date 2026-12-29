"""Each release step stays under the headings it was written under: docs/how-to/deploy.md."""

import isolation  # noqa: F401
import json
import random
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_live_check as base  # noqa: E402
from workshop import livecheck  # noqa: E402
from workshop.engine_after_merge import AfterMerge  # noqa: E402
from workshop.sources import WorkItem  # noqa: E402
from workshop.tick import advance_all  # noqa: E402


def listed(pr, work_item="", ran=None):
    source = SimpleNamespace(get=lambda key: SimpleNamespace(body=work_item, description=None))
    return AfterMerge._release_steps(SimpleNamespace(source_for=lambda run: source), SimpleNamespace(key="1"), {"body": pr}, ran)[0]


def bare(lines):
    """The headings with no step under them. The one workshop adds covers all up to the next of its kind."""
    found = []
    for number, line in enumerate(lines):
        if not line.startswith("#"):
            continue
        for below in lines[number + 1:]:
            if below == "## More release steps" or line != "## More release steps" and below.startswith("#") and len(below) - len(below.lstrip("#")) <= len(line) - len(line.lstrip("#")):
                found.append(line)
                break
            if not below.startswith("#"):
                break
        else:
            found.append(line)
    return found


def placed(lines):
    """Each step with the words of the headings above it, for text with no code block. The heading workshop adds is none of them."""
    path, found = [], []
    for line in lines:
        marks = len(line) - len(line.lstrip("#"))
        if line == "## More release steps":
            path = []
        elif marks:
            path = [one for one in path if one[0] < marks] + [(marks, line[marks:].strip())]
        elif line:
            found.append((tuple(words for _, words in path), line))
    return found


class Headings(unittest.TestCase):
    def test_a_step_in_the_pr_and_the_work_item_under_one_heading_is_listed_once(self):
        text = "## Release steps\n\n- Tell the team\n\n### On prod\n- Restart it.\n"
        self.assertEqual(listed(text, text), ["- Tell the team", "### On prod", "- Restart it."])

    def test_the_same_heading_at_another_level_is_the_same_heading(self):
        self.assertEqual(listed("## Release steps\n### On prod\n- Restart it.\n", "## Design\n### Release steps\n#### On prod\n- Restart it.\n"), ["### On prod", "- Restart it."])

    def test_a_step_the_work_item_adds_stays_under_its_own_heading(self):
        pr = "## Release steps\n### On prod\n- Restart it.\n### On preprod\n- Restart it.\n"
        found = listed(pr, "## Release steps\n### On prod\n- Clear the cache\n")
        self.assertEqual(found, ["### On prod", "- Restart it.", "### On preprod", "- Restart it.", "## More release steps", "### On prod", "- Clear the cache"])

    def test_a_step_with_no_subheading_falls_under_no_heading_of_the_pr(self):
        found = listed("## Release steps\n### On prod\n- Restart it.\n", "## Release steps\n- Tell the team\n")
        self.assertEqual(found, ["### On prod", "- Restart it.", "## More release steps", "- Tell the team"])

    def test_a_second_list_in_one_text_starts_under_no_heading(self):
        found = listed("", "## Release steps\n### On prod\n- Restart it.\n\n## Comments\n\n## Release steps\n- Tell the team\n")
        self.assertEqual(found, ["### On prod", "- Restart it.", "## More release steps", "- Tell the team"])

    def test_a_step_under_one_subheading_of_two_parents_is_kept_twice(self):
        pr = "## Release steps\n### On preprod\n#### Database\n- Run it\n### On prod\n#### Database\n- Run it\n"
        self.assertEqual(listed(pr), ["### On preprod", "#### Database", "- Run it", "### On prod", "#### Database", "- Run it"])

    def test_a_hash_line_in_a_code_block_is_no_heading(self):
        found = listed("## Release steps\n### On prod\n```sh\n# On preprod\nrestart\n```\n- Check it\n")
        self.assertEqual(found, ["### On prod", "```sh", "# On preprod", "restart", "```", "- Check it"])

    def test_any_two_texts_keep_each_step_once_under_its_own_headings(self):
        dice = random.Random(1379)
        for _ in range(2000):
            texts, wanted = [], []
            for _ in range(2):
                level = dice.randint(1, 3)
                lines = [dice.choice([f"{'#' * dice.randint(level + 1, 6)} {dice.choice('AB')}", *(f"- step {n}" for n in range(3)), "None.", "- n/a", ""]) for _ in range(dice.randint(0, 12))]
                texts.append("\n".join([f"{'#' * level} Release steps", *lines]))
                wanted += [one for one in placed(lines) if one[1] not in ("None.", "- n/a")]
            found = placed(listed(*texts))
            self.assertEqual(sorted(found), sorted(set(wanted)), texts)

    def test_any_two_texts_with_code_blocks_keep_each_block_whole_under_its_own_headings(self):
        blocks = {"- block 1": "```sh\n# A\nx\n```", "- block 2": "```\nx\nx\n```", "- block 3": "~~~\nNone.\n```\n~~~", "- block 4": "```\ny\n```"}
        dice = random.Random(1379)
        for _ in range(2000):
            texts, wanted = [], []
            for _ in range(2):
                lines = [dice.choice([f"{'#' * dice.randint(3, 6)} {dice.choice('AB')}", "- step", *blocks]) for _ in range(dice.randint(0, 12))]
                texts.append("\n".join(["## Release steps", *(blocks.get(line, line) for line in lines)]))
                wanted += placed(lines)
            found = "\n".join(listed(*texts))
            for name, block in blocks.items():
                found = found.replace(block, name)
            self.assertEqual(set(placed(found.split("\n"))), set(wanted), texts)

    def test_a_heading_over_no_step_is_left_out(self):
        for empty in ("", "None.", "#### Database\nNone.", "#### Database\n\n#### Cache\n- n/a"):
            with self.subTest(empty):
                text = f"## Release steps\n### On preprod\n{empty}\n### On prod\n- Restart it.\n"
                self.assertEqual(listed(text), ["### On prod", "- Restart it."])

    def test_any_two_texts_list_no_heading_without_a_step_under_it(self):
        dice = random.Random(1389)
        for _ in range(2000):
            texts, wanted = [], []
            for _ in range(2):
                level = dice.randint(1, 3)
                lines = [dice.choice([f"{'#' * dice.randint(level + 1, 6)} {dice.choice('AB')}", "- step 1", "- step 2", "- ran", "None.", ""]) for _ in range(dice.randint(0, 12))]
                texts.append("\n".join([f"{'#' * level} Release steps", *lines]))
                wanted += [one for one in placed(lines) if one[1] != "None."]
            for ran in (None, "- ran"):
                found = listed(*texts, ran=ran)
                self.assertEqual(bare(found), [], (texts, ran))
                self.assertEqual(sorted(placed(found)), sorted({one for one in wanted if one[1] != ran}), (texts, ran))

    def test_a_section_with_a_code_block_is_kept_as_written(self):
        for block in ("```sh\nx\nx\n\nNone.\n```\n- Run it\n- Run it", "- ```sh\n  x\n- ```sh\n  y", "- Run:\n\n  ~~~\n  x", "<!--\n```\n-->", "2. ```sh\n   x\n   ```"):
            with self.subTest(block):
                text = f"### On preprod\n{block}\n### On prod\n{block}"
                self.assertEqual("\n".join(listed(f"## Release steps\n{text}")), text)

    def test_a_section_with_a_code_block_is_dropped_only_where_all_of_it_is_listed(self):
        pr = "## Release steps\n### On prod\n```\nx\n```\n- Check it\n\n### Later\n- Tell the team\n"
        self.assertEqual(listed(pr, "## Release steps\n### On prod\n\n```\nx\n```\n- Check it\n"), listed(pr))
        self.assertEqual(listed(pr, "## Release steps\n### On prod\n```\nx\n```\n")[-5:], ["## More release steps", "### On prod", "```", "x", "```"])

    def test_no_step_is_dropped_after_a_heading_taken_for_code(self):
        pr = "## Release steps\n### On preprod\n- ```sh\n  x\n  ```\n### On prod\n- ```sh\n  y\n  ```\n#### Database\n- Run it\n"
        found = listed(pr, "## Release steps\n### On preprod\n#### Database\n- Run it\n")
        self.assertEqual(found, [*pr.splitlines()[1:], "## More release steps", "### On preprod", "#### Database", "- Run it"])


class LiveCheck(unittest.TestCase):
    URL = base.Release.URL
    setUp = base.Release.setUp
    land = base.Release.land
    events = base.Release.events
    inside = base.Release.inside
    one = base.Release.one
    TWICE = f"### On preprod\n{base.LINE}\n- Restart it.\n\n### On prod\n{base.LINE}\n- Restart it."

    def release(self, run):
        return (self.engine.store.files(run) / "release.md").read_text(encoding="utf-8")

    def test_one_line_under_two_headings_runs_one_check_and_leaves_no_copy_by_hand(self):
        run = self.land(self.TWICE)
        self.assertEqual(len(self.events("live_check")), 1)
        check = json.loads((livecheck.folder(self.engine.store, "r", "7") / "check.json").read_text(encoding="utf-8"))
        self.assertEqual(check["by_hand"], ["### On preprod", "- Restart it.", "### On prod", "- Restart it."])
        self.inside(run)
        advance_all(self.engine)
        self.assertEqual(len(self.events("live_check")), 1)
        self.assertNotIn("Live check:", self.release(run))

    def test_a_second_check_left_by_hand_stays_under_its_heading(self):
        other = base.LINE.replace("$2.50", "$1")
        self.land(f"### On preprod\n{base.LINE}\n{other}\n\n### On prod\n- Restart it.")
        check = json.loads((livecheck.folder(self.engine.store, "r", "7") / "check.json").read_text(encoding="utf-8"))
        self.assertEqual(check["by_hand"], ["### On preprod", other, "### On prod", "- Restart it."])

    def test_a_passed_check_alone_under_its_heading_ends_the_run_with_no_gate(self):
        run = self.land(f"### On prod\n{base.LINE}")
        self.inside(run)
        advance_all(self.engine)
        run = self.engine.store.load("r", "7")
        self.assertEqual((run.how, [step["id"] for step in run.pipeline["steps"] if step["id"] == "release"]), ("merged", []))

    def test_a_check_leaves_no_heading_it_was_alone_under(self):
        run = self.land(f"### On preprod\n{base.LINE}\n\n### On prod\n- Restart it.")
        self.inside(run)
        advance_all(self.engine)
        self.assertEqual(self.release(run), "# Release steps\n\n### On prod\n- Restart it.\n")

    def test_a_check_that_failed_falls_under_no_heading_of_another_step(self):
        run = self.land(self.TWICE)
        self.inside(run).save(self.one("2", stands="stop", reason="CI red"))
        advance_all(self.engine)
        found = self.release(run)
        self.assertEqual(found.count(base.LINE), 1)
        self.assertLess(found.index(base.LINE), found.index("### On preprod"))

    def test_a_line_only_a_comment_has_starts_no_check_under_any_heading(self):
        self.source.get = lambda key: WorkItem(key, "Title", f"Body\n\n## Release steps\n\n{self.TWICE}", description="Body")
        run = self.land(self.TWICE)
        self.assertEqual((run.current["id"], self.events("live_check")), ("release", []))
        self.assertEqual(self.release(run).count(base.LINE), 2)


if __name__ == "__main__":
    unittest.main()

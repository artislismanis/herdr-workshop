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
from workshop.engine_landing import Landing  # noqa: E402
from workshop.sources import WorkItem  # noqa: E402
from workshop.tick import advance_all  # noqa: E402


def listed(pr, work_item=""):
    source = SimpleNamespace(get=lambda key: SimpleNamespace(body=work_item, description=None))
    return Landing._release_steps(SimpleNamespace(source_for=lambda run: source), SimpleNamespace(key="1"), {"body": pr})[0]


def placed(lines):
    """Each step with the words of the headings above it, for text with no code block."""
    path, found = [], []
    for line in lines:
        marks = len(line) - len(line.lstrip("#"))
        if marks:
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
        self.assertEqual(found, ["### On prod", "- Restart it.", "### On preprod", "- Restart it.", "### On prod", "- Clear the cache"])

    def test_a_step_with_no_subheading_falls_under_no_heading_of_the_pr(self):
        found = listed("## Release steps\n### On prod\n- Restart it.\n", "## Release steps\n- Tell the team\n")
        self.assertEqual(found, ["- Tell the team", "### On prod", "- Restart it."])

    def test_a_second_list_in_one_text_starts_under_no_heading(self):
        found = listed("", "## Release steps\n### On prod\n- Restart it.\n\n## Comments\n\n## Release steps\n- Tell the team\n")
        self.assertEqual(found, ["- Tell the team", "### On prod", "- Restart it."])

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
            self.assertEqual(sorted(placed(found.split("\n"))), sorted(set(wanted)), texts)

    def test_a_block_a_text_never_closes_takes_in_no_step_of_the_other_text(self):
        for fence in ("```", "~~~~"):
            found = listed("## Release steps\n### On prod\n- Restart it.\n", f"## Release steps\n{fence}sh\nx\n")
            self.assertEqual(found, [f"{fence}sh", "x", fence, "### On prod", "- Restart it."])

    def test_a_block_ends_with_its_list_item_and_closes_at_the_indent_of_the_item(self):
        cases = {
            "- ```sh\n  x\n  ```\n- Check it.": ["", "- ```sh", "  x", "  ```", "- Check it."],
            "- ```sh\n  x\n- Check it.": ["", "- ```sh", "  x", "  ```", "- Check it."],
            "- Run:\n  ```sh\n  x\nCheck it.": ["- Run:", "  ```sh", "  x", "  ```", "Check it."],
            "- Run:\n  1. ```sh\n     x\n  - Check it.": ["- Run:", "", "  1. ```sh", "     x", "     ```", "  - Check it."],
            "Run:\n2. ```sh\n   x\n   ```": ["Run:", "", "2. ```sh", "   x", "   ```"],
        }
        for text, wanted in cases.items():
            with self.subTest(text):
                self.assertEqual(listed(f"## Release steps\n{text}\n### On prod\n- Restart it.\n"), [*wanted, "### On prod", "- Restart it."])

    def test_a_block_outside_a_list_stays_whole_after_a_list_item(self):
        found = listed("## Release steps\n- Tell the team\n", "## Release steps\n  ```sh\nx\n  ```\n- Check it.\n")
        self.assertEqual(found, ["- Tell the team", "```sh", "x", "```", "- Check it."])

    def test_a_fence_four_spaces_in_neither_opens_nor_closes_a_block(self):
        found = listed("## Release steps\n    ```\n- Check it.\n```\nx\n    ```\ny\n```\n### On prod\n- Restart it.\n")
        self.assertEqual(found, ["    ```", "- Check it.", "```", "x", "    ```", "y", "```", "### On prod", "- Restart it."])

    def test_one_block_on_a_list_line_in_both_texts_is_listed_once(self):
        found = listed("## Release steps\n### On prod\n- ```sh\n  x\n  ```\n", "## Release steps\n### On prod\n- ```sh\n  x\n")
        self.assertEqual(found, ["### On prod", "", "- ```sh", "  x", "  ```"])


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

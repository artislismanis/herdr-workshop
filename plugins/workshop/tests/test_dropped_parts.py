import isolation  # noqa: F401
import random
import re
import shutil
import unittest

import test_engine_planning
from workshop.engine_base import PREFIX

HOW = "### How\n\nLike so.\n\n{lines}QUEUE: hold\nVERDICT: READY\n"
DROPPED = "Dropped from this design, with no PR now: {keys}. Choose what to do with each."


def design(prs):
    return HOW.format(lines="".join(f"PR: Part {n}\n" for n in range(1, prs + 1)))


class DroppedParts(unittest.TestCase):
    def split(self, first, then):
        """The comments of a design of `first` PRs and, after a restart, of one with `then` PRs."""
        case = test_engine_planning.Prepare("test_a_split_work_item_takes_the_name_of_the_pr_it_builds")
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.addCleanup(shutil.rmtree, case.root, ignore_errors=True)
        case.splitting()
        case.design(design(first))
        before = len(case.work_item.reports)
        again = case.engine.start("r", "prep-7", case.root, "main", test_engine_planning.load("large"), case.source, preparing=True, until=2, restart=True)
        case.agree(case.agree(again), "design", design(then))
        self.assertEqual(case.engine.store.parts("r", "7"), [str(8 + n) for n in range(max(first, then) - 1)])
        return case.work_item.reports[before:]

    def test_a_dropped_part_with_a_blocker_is_named_for_you_to_choose(self):
        self.assertIn(f'{PREFIX} Split into one work item per PR. This work item builds PR 1 only, "Part 1". PR 2 is 8 and waits for PR 1. {DROPPED.format(keys="9")}', self.split(3, 2))

    def test_a_design_of_one_pr_names_every_filed_part(self):
        for prs in (0, 1):
            with self.subTest(prs=prs):
                self.assertIn(f"{PREFIX} Signed off the design. {DROPPED.format(keys='8, 9')}", self.split(3, prs))

    def test_every_filed_part_is_named_as_a_pr_or_as_dropped(self):
        """A rule that always holds, on designs of lengths made from a fixed seed."""
        dice = random.Random(1424)
        for _ in range(25):
            first, then = dice.randint(2, 6), dice.randint(0, 7)
            with self.subTest(first=first, then=then):
                said = " ".join(self.split(first, then))
                filed = [str(8 + n) for n in range(max(first, then) - 1)]
                as_prs = re.findall(r"PR \d+ is (\d+) ", said)
                dropped = [key for found in re.findall(r"no PR now: ([\d, ]+)\.", said) for key in found.split(", ")]
                self.assertEqual(as_prs + dropped, filed)
                self.assertEqual(len(as_prs), max(then - 1, 0))


if __name__ == "__main__":
    unittest.main()

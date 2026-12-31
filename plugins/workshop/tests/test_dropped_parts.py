import isolation  # noqa: F401
import random
import re
import shutil
import unittest
from unittest import mock

import test_engine_planning
from workshop.engine_base import PREFIX
from workshop.features.without_me import COMMANDS, queue
from workshop.shell import ToolError

HOW = "### How\n\nLike so.\n\n{lines}QUEUE: {answer}\nVERDICT: READY\n"
DROPPED = "Dropped from this design, with no PR now: {keys}. A dropped part doesn't go into the queue with this work item. Queue it or close it."


def design(prs, answer="hold"):
    return HOW.format(lines="".join(f"PR: Part {n}\n" for n in range(1, prs + 1)), answer=answer)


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


class DroppedFromTheQueue(unittest.TestCase):
    """Work item 7 on a tracker where each work item holds its own labels, and the `ai` label is what queues one."""

    def setUp(self):
        case = self.case = test_engine_planning.Prepare("test_a_split_work_item_takes_the_name_of_the_pr_it_builds")
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.addCleanup(shutil.rmtree, case.root, ignore_errors=True)
        _, held = case.labelling()
        self.held = held
        held["7"] = ["size-s", "risk-low"]
        case.lists("S-low")
        case.work_item.labels = lambda key: held.setdefault(key, [])
        case.work_item.ready = lambda: ["3", *sorted(self.queued())]
        filing = case.work_item.add_part

        def add_part(*args):
            key = filing(*args)
            held[key] = [label for label in held[key] if label != "ai"]  # a tracker files a part unqueued
            return key

        case.work_item.add_part = add_part

    def queued(self):
        return {key for key, labels in self.held.items() if "ai" in labels}

    def order(self):
        return self.case.engine.store.read("queue.json").get("r", [])

    def dropped(self):
        return self.case.engine.store.dropped("r", "7")

    def start(self, **how):
        how = {"restart": self.case.engine.store.exists("r", "prep-7")} | how
        return self.case.engine.start("r", "prep-7", self.case.root, "main", test_engine_planning.load("large"), self.case.source, preparing=True, **how)

    def sign(self, prs, answer="hold"):
        """The run after a yes to a design of `prs` PRs."""
        return self.case.agree(self.case.agree(self.start(until=2)), "design", design(prs, answer))

    def queue_talk(self, answer="1"):
        return self.case.agree(self.start(at=2, until=3), "queue", f"QUEUE: {answer}\nVERDICT: READY\n")

    def command(self, key="7"):
        self.case.engine.person = True
        with mock.patch("workshop.features.without_me.prepare_source", lambda *_: self.case.source):
            return queue(self.case.engine, {"repos": {"r": {}}}, f"r/{key}")

    def shorter(self):
        self.sign(3)
        self.sign(2)

    def test_a_later_queue_talk_leaves_a_dropped_part_out(self):
        self.shorter()
        self.queue_talk()
        self.assertEqual((self.queued(), self.order()[:2]), ({"7", "8"}, ["7", "8"]))

    def test_the_queue_command_takes_the_parts_still_in_the_design(self):
        self.shorter()
        self.assertIn("no PR now: 9.", self.case.work_item.reports[-1])
        self.case.agree(self.start(until=2))  # a new run, with the requirements signed and no design yet
        self.assertEqual(self.command(), "Queued r/7, r/8.")
        self.assertEqual(self.queued(), {"7", "8"})
        self.assertEqual(self.command(), "7 is already queued.")

    def test_the_queue_command_takes_a_dropped_part_by_its_own_name(self):
        self.shorter()
        self.assertEqual((self.command("9"), self.queued()), ("Queued r/9.", {"9"}))

    def test_the_command_says_which_parts_it_takes(self):
        self.assertIn("with the parts still in its design", COMMANDS["queue"].does)

    def test_a_yes_to_a_design_of_one_pr_queues_the_first_work_item_alone(self):
        for prs in (0, 1):
            with self.subTest(prs=prs):
                self.setUp()
                self.sign(3)
                self.sign(prs, "1")
                self.assertEqual((self.queued(), self.dropped()), ({"7"}, ["8", "9"]))

    def test_a_longer_design_takes_a_dropped_part_back(self):
        self.shorter()
        self.sign(3, "1")
        self.assertEqual((self.queued(), self.dropped()), ({"7", "8", "9"}, []))

    def test_a_dropped_part_the_repo_leaves_out_doesnt_hold_back_the_rest(self):
        self.sign(3)
        self.held["9"] = ["size-m", "risk-low"]
        self.assertEqual(self.sign(2, "1").label, "queued")
        self.assertEqual(self.queued(), {"7", "8"})

    def test_a_part_an_earlier_yes_queued_comes_out_when_first_dropped(self):
        for answer, left in (("hold", {"7", "8"}), ("1", {"7", "8"}), ("out", set())):
            with self.subTest(answer=answer):
                self.setUp()
                self.sign(3, "1")
                self.assertEqual(self.queued(), {"7", "8", "9"})
                self.sign(2, answer)
                self.assertEqual((self.queued(), "9" in self.order()), (left, False))

    def test_a_dropped_part_you_queued_by_name_stays_queued_and_keeps_its_place(self):
        self.shorter()
        self.command("9")
        self.case.engine.store.write("queue.json", {"r": ["9", "3"]})
        self.sign(2)
        self.assertEqual((self.queued(), self.order()), ({"9"}, ["9", "3"]))
        self.sign(2, "1")
        self.assertEqual((self.queued(), self.order()), ({"7", "8", "9"}, ["7", "8", "9", "3"]))
        self.queue_talk("out")
        self.assertEqual((self.queued(), self.order()), ({"9"}, ["9", "3"]))

    def test_a_sign_off_that_queues_nothing_still_drops_what_its_split_comment_names(self):
        self.sign(3, "1")
        run = self.case.agree(self.start(until=2))
        del run.pipeline["steps"][1]["queues"]  # as a repo's own gate that writes the design has none
        self.case.agree(run, "design", design(2))
        self.assertIn(DROPPED.format(keys="9"), self.case.work_item.reports[-1])
        self.assertEqual((self.dropped(), self.queued()), (["9"], {"7", "8"}))

    def test_a_closed_dropped_part_or_one_in_delivery_is_named_and_left_alone(self):
        for case in ("closed", "in delivery"):
            with self.subTest(case=case):
                self.setUp()
                self.sign(3, "1")
                store = self.case.engine.store
                if case == "closed":
                    self.case.work_item.closed = lambda key: key == "9"
                    self.sign(2)
                else:
                    exists = store.exists
                    with mock.patch.object(store, "exists", lambda repo, key: key == "9" or exists(repo, key)):
                        self.sign(2)
                self.assertIn(DROPPED.format(keys="9"), self.case.work_item.reports[-1])
                self.assertEqual((self.queued(), self.order().count("9")), ({"7", "8", "9"}, 1))

    def test_a_tracker_that_wont_take_a_part_out_stops_the_sign_off_until_a_retry_does(self):
        self.sign(3, "1")
        untag, before = self.case.work_item.untag, len(self.case.work_item.reports)

        def refused(key, label):
            raise ToolError("Jira down")

        self.case.work_item.untag = refused
        run = self.sign(2)
        self.assertEqual((run.stands, self.dropped(), "9" in self.queued()), ("stop", [], True))
        self.case.work_item.untag = untag
        self.case.engine.resume(run)
        self.assertEqual((self.dropped(), self.queued()), (["9"], {"7", "8"}))
        self.assertEqual(sum("Signed off the design" in said for said in self.case.work_item.reports[before:]), 1)

    def test_the_queue_holds_the_last_design_and_no_others(self):
        """A rule that always holds, on designs of lengths made from a fixed seed."""
        dice = random.Random(1444)
        for _ in range(30):
            lengths = [dice.randint(0, 5) for _ in range(dice.randint(1, 4))]
            answers = [dice.choice(("1", "hold")) for _ in lengths]
            by = dice.choice(("yes", "talk", "command"))
            with self.subTest(lengths=lengths, answers=answers, by=by):
                self.setUp()
                answers[-1] = "1" if by == "yes" else answers[-1]
                for prs, answer in zip(lengths, answers, strict=True):
                    self.sign(prs, answer)
                if by == "talk":
                    self.queue_talk()
                elif by == "command":
                    self.command()
                filed = self.case.engine.store.parts("r", "7")
                kept = max(lengths[-1] - 1, 0)
                self.assertEqual(self.queued(), {"7", *filed[:kept]})
                self.assertEqual(self.dropped(), filed[kept:])

    def fails_once(self, name):
        """The first call to the tracker's `name` raises, and each later one goes through."""
        real = getattr(self.case.work_item, name, lambda *_: None)
        calls = []

        def once(*args):
            calls.append(args)
            if len(calls) == 1:
                raise ToolError("Jira down")
            return real(*args)

        setattr(self.case.work_item, name, once)

    def outcome(self, first, then, answer, fails):
        self.setUp()
        self.sign(first, "1")
        before = len(self.case.work_item.reports)
        run = self.case.agree(self.start(until=2))  # the requirements are signed, so the design's sign-off is what fails
        if fails:
            self.fails_once(fails)
        run = self.case.agree(run, "design", design(then, answer))
        stopped = run.stands == "stop"
        if stopped:
            run = self.case.engine.resume(run)
            if run.stands == "working":  # a stop at the queueing runs the step again
                self.case.agree(run, "design", design(then, answer))
        said = self.case.work_item.reports[before:]
        self.assertEqual(sum("Signed off the design" in line for line in said), 1)
        return stopped, (self.queued(), self.order(), self.dropped(), set(said))

    def test_a_sign_off_that_stops_part_way_and_resumes_ends_as_a_clean_one(self):
        """The same result when run twice, on designs made from a fixed seed."""
        dice, stops = random.Random(1445), set()
        for _ in range(30):
            made = dice.randint(1, 5), dice.randint(0, 5), dice.choice(("1", "hold", "out"))
            fails = dice.choice(("untag", "retitle", "tag"))
            with self.subTest(made=made, fails=fails):
                _, clean = self.outcome(*made, "")
                stopped, resumed = self.outcome(*made, fails)
                stops |= {fails} if stopped else set()
                self.assertEqual(resumed, clean)
        self.assertEqual(stops, {"untag", "retitle", "tag"})


if __name__ == "__main__":
    unittest.main()

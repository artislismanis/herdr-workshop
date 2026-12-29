"""A fault of GitHub that passes, met while a draft is marked ready: features/merge_by_tick.md, "What waits and what is left to the Principal"."""

import isolation  # noqa: F401
import random
import unittest
from unittest import mock

import test_merge_by_tick
import test_tick_merge_stack
from test_merge_by_tick import GREEN, TOP, URL
from workshop.engine_base import CI_MINUTES, TICK_MERGES, MERGING
from workshop.merging import finish_merges, merge
from workshop.shell import GH_TRIES, Offline, ToolError

BAD = ToolError("gh pr failed: HTTP 502: Bad Gateway")
REFUSED = ToolError("gh pr failed: HTTP 403: Forbidden")
SLOW_DOWN = ToolError("gh pr failed: HTTP 403: You have exceeded a secondary rate limit")


class Passing(test_merge_by_tick.Lands):
    def setUp(self):
        super().setUp()
        self.calls, self.waits = [], []
        self.engine.wait = self.waits.append
        self.tools.mark_ready = self.mark_ready
        self.answers = []  # what each call to mark ready meets: a fault, with True where the PR left draft all the same
        self.unread = 0  # how many reads after a fault fail too

    def mark_ready(self, work, url):
        self.calls.append(url)
        fault, left = self.answers.pop(0) if self.answers else (None, True)
        if left:
            self.tools.pr["isDraft"] = False
        if fault:
            if self.unread:
                self.fail_reads()
            raise fault

    def fail_reads(self):
        """The next read of the PR fails, and those after it answer."""
        self.unread -= 1
        read = self.tools.pr_state

        def failing(url, fresh=False):
            self.tools.pr_state = read
            raise BAD

        self.tools.pr_state = failing

    def told(self):
        return [note for note in self.tools.notes if "wasn't merged" in note]

    def mark(self):
        return self.engine.store.read(TICK_MERGES).get(URL, {}).get("ready")

    def test_one_502_then_success_marks_it_ready_in_the_same_tick(self):
        self.answers, marks = [(BAD, False)], []
        self.tools.merge = lambda url, admin, sha: (marks.append(self.mark()), self.merged.append((url, sha)))
        self.assertEqual((self.tick(), marks, self.told()), ([(URL, "a1")], ["a1"], []))
        self.assertEqual(len(self.calls), 2)

    def test_the_tries_in_one_tick_wait_a_few_seconds_in_all(self):
        self.answers = [(BAD, False)] * GH_TRIES
        self.tick()
        self.assertEqual(len(self.calls), GH_TRIES)
        self.assertLessEqual(sum(self.waits), 5)

    def test_a_502_on_every_try_leaves_a_draft_and_a_later_tick_merges_it(self):
        self.answers = [(BAD, False)] * GH_TRIES
        self.assertEqual((self.tick(), self.told(), self.tools.pr["isDraft"], self.mark()), ([], [], True, None))
        self.assertIn("HTTP 502", self.status()[0])
        self.now += 60
        self.assertEqual((self.tick(), self.told()), ([(URL, "a1")], []))

    def test_a_502_on_each_tick_gives_one_notice_once_the_time_is_up(self):
        self.tools.mark_ready = mock.Mock(side_effect=BAD)
        for _ in range(CI_MINUTES):
            self.tick()
            self.assertEqual(self.told(), [])
            self.now += 60
        for _ in range(3):
            self.tick()
            self.now += 60
        self.assertEqual((len(self.told()), self.merged), (1, []))

    def test_a_tick_that_meets_no_fault_starts_the_time_afresh(self):
        self.tools.mark_ready = mock.Mock(side_effect=BAD)
        self.tick()
        self.now += CI_MINUTES * 60
        self.tools.ci = test_merge_by_tick.RUNNING
        self.tick()
        self.tools.ci = GREEN
        self.tick()
        self.assertEqual(self.told(), [])

    def test_a_4xx_answer_gives_the_notice_after_one_call(self):
        for refusal in (REFUSED, SLOW_DOWN):
            with self.subTest(refusal=str(refusal)):
                self.setUp()
                self.answers = [(refusal, False)]
                self.assertEqual((self.tick(), len(self.told()), len(self.calls)), ([], 1, 1))

    def test_an_offline_fault_is_not_tried_again_in_the_same_tick(self):
        self.answers = [(Offline("offline"), False)]
        self.assertEqual((self.tick(), self.told(), len(self.calls)), ([], [], 1))
        self.assertNotIn(URL, self.engine.store.read(TICK_MERGES))
        self.assertEqual(self.tick(), [(URL, "a1")])

    def test_a_pr_that_left_draft_despite_the_502_merges_with_no_second_call(self):
        self.answers = [(BAD, True)]
        self.assertEqual((self.tick(), self.told(), len(self.calls)), ([(URL, "a1")], [], 1))

    def test_a_pr_that_left_draft_unseen_merges_at_the_next_tick(self):
        def dark(work, url):
            """GitHub marks it, then answers nothing for the rest of the tick."""
            if self.tools.pr["isDraft"]:
                self.tools.pr["isDraft"] = False
                reads.start()
            raise BAD

        reads = mock.patch.object(self.tools, "pr_state", side_effect=BAD)
        self.tools.mark_ready = dark
        self.assertEqual(self.tick(), [])
        reads.stop()
        self.now += 60
        self.assertEqual((self.tick(), self.told()), ([(URL, "a1")], []))

    def test_a_draft_that_met_the_fault_waits_for_its_checks_with_no_notice(self):
        self.answers = [(BAD, False)] * GH_TRIES
        self.tick()
        self.tools.ci = test_merge_by_tick.RUNNING
        for _ in range(3):
            self.now += CI_MINUTES * 60
            self.tick()
        self.assertEqual((self.told(), self.merged), ([], []))

    def leaves_unseen(self):
        """Every try meets the fault, no read after one answers, and the last try marks the PR."""
        self.answers, self.unread = [(BAD, False)] * (GH_TRIES - 1) + [(BAD, True)], GH_TRIES

    def test_a_pr_that_left_draft_unseen_as_the_time_ran_out_merges_at_the_next_tick(self):
        self.answers = [(BAD, False)] * GH_TRIES
        self.tick()
        self.now += CI_MINUTES * 60
        self.leaves_unseen()
        self.assertEqual((self.tick(), self.told()), ([], []))
        self.now += 60
        self.assertEqual((self.tick(), self.told()), ([(URL, "a1")], []))

    def saved(self):
        """A merge of the tick that waits as a draft, with its branch up to date and its checks passed."""
        self.engine.store.write(MERGING, {URL: {"approved": "a1", "from": "a1", "base": "b1", "branch": "main", "checks": ["ci"], "since": self.now - 600, "rounds": 1, "run": "", "tick": True, "draft": True, "level": True}})

    def finish(self):
        finish_merges(self.engine, self.cfg())
        return self.merged

    def test_a_saved_merge_waits_out_the_fault_and_lands(self):
        self.saved()
        self.answers = [(BAD, False)] * GH_TRIES
        self.assertEqual((self.finish(), self.told()), ([], []))
        self.assertIn(URL, self.engine.store.read(MERGING))
        self.now += 60
        self.assertEqual((self.finish(), self.told()), ([(URL, "a1")], []))

    def test_a_saved_merge_ends_with_one_notice_once_the_time_is_up(self):
        self.saved()
        self.tools.mark_ready = mock.Mock(side_effect=BAD)
        self.finish()
        self.now += CI_MINUTES * 60 - 1
        self.finish()
        self.assertEqual(self.told(), [])
        self.now += 1
        self.finish()
        self.tick()
        self.assertEqual((len(self.told()), self.merged), (1, []))

    def test_a_saved_merge_that_meets_no_fault_starts_the_time_afresh(self):
        self.saved()
        self.answers = [(BAD, False)] * GH_TRIES
        self.finish()
        self.now += CI_MINUTES * 60
        self.tip = test_merge_by_tick.RUNNING
        self.finish()
        self.assertEqual(len(self.calls), GH_TRIES)  # it waited on the base, so it tried nothing
        self.tip, self.answers = GREEN, [(BAD, False)] * GH_TRIES
        self.finish()
        self.assertEqual((len(self.calls), self.told()), (2 * GH_TRIES, []))
        self.assertIn(URL, self.engine.store.read(MERGING))

    def test_a_saved_merge_of_a_pr_that_left_draft_unseen_lands_at_the_next_look(self):
        self.saved()
        self.leaves_unseen()
        self.assertEqual(self.finish(), [])
        self.now += 60
        self.assertEqual((self.finish(), self.told()), ([(URL, "a1")], []))

    def go(self):
        self.engine.person = True
        return merge(self.engine, self.cfg(), URL)

    def test_your_go_tries_again_too(self):
        self.answers = [(BAD, False)]
        self.go()
        self.waited()
        self.assertEqual((self.merged, len(self.calls)), ([(URL, "a1")], 2))

    def test_your_go_is_refused_where_every_try_fails_and_nothing_waits(self):
        self.answers = [(BAD, False)] * GH_TRIES
        with self.assertRaisesRegex(ToolError, "couldn't be marked ready.*HTTP 502"):
            self.go()
        self.assertEqual((self.engine.store.read(MERGING), self.tools.pr["isDraft"]), ({}, True))

    def test_your_go_puts_back_a_pr_that_left_draft_unseen(self):
        self.leaves_unseen()
        self.tools.mark_draft = mock.Mock()
        with self.assertRaisesRegex(ToolError, "HTTP 502"):
            self.go()
        self.tools.mark_draft.assert_called_once_with(None, URL)

    def test_whatever_github_answers_the_tick_merges_what_it_marked_and_nothing_else(self):
        rand = random.Random(1386)
        seen = {"merged": 0, "yours": 0, "unseen": 0}
        for number in range(100):
            self.setUp()
            faults = [(BAD, rand.random() < 0.3) for _ in range(rand.randrange(3 * GH_TRIES))]
            self.answers, self.unread, by_you = list(faults), rand.randrange(4), False
            with self.subTest(number, faults=faults, unread=self.unread):
                for _ in range(8):
                    self.tick()
                    self.now += 60
                    asked = self.engine.store.read(TICK_MERGES).get(URL, {}).get("asked")
                    seen["unseen"] += bool(asked)
                    if self.tools.pr["isDraft"] and not asked and rand.random() < 0.2:
                        self.tools.pr["isDraft"], by_you = False, True
                self.assertEqual(self.merged, [] if by_you else [(URL, "a1")])
                self.assertEqual(self.told(), [])
                seen["yours" if by_you else "merged"] += 1
        self.assertTrue(all(seen.values()), seen)


class PassingStack(test_tick_merge_stack.Stack):
    def test_a_502_on_a_later_layer_keeps_the_mark_of_the_lower_one(self):
        def mark_ready(work, url):
            if url == TOP and len(faults) < GH_TRIES:
                faults.append(url)
                raise BAD
            self.mark_ready(work, url)

        faults: list[str] = []
        self.tools.mark_ready = mark_ready
        self.tick()
        self.assertEqual((self.readied, self.told(), self.engine.store.read(TICK_MERGES)[URL]["ready"]), ([URL], [], "a1"))
        self.later()
        self.assertEqual(self.readied, [URL, TOP])
        self.assertEqual((self.later(), self.told()), ([(TOP, "b1")], []))

    def test_a_stack_whose_last_draft_left_unseen_as_the_time_ran_out_still_merges(self):
        def mark_ready(work, url):
            if url != TOP:
                return self.mark_ready(work, url)
            self.prs[TOP]["isDraft"] = self.now < end
            unread.append(BAD)
            raise BAD

        def pr_state(url, fresh=False):
            if unread:
                raise unread.pop()
            return read(url, fresh)

        unread, read, end = [], self.tools.pr_state, self.now + CI_MINUTES * 60
        self.tools.mark_ready, self.tools.pr_state = mark_ready, pr_state
        self.tick()
        self.assertEqual((self.later(CI_MINUTES * 60), self.told()), ([], []))
        self.assertEqual((self.later(), self.told()), ([(TOP, "b1")], []))


for case, base in ((Passing, test_merge_by_tick.Lands), (PassingStack, test_tick_merge_stack.Stack)):  # their own tests run in their own files
    for name in [name for name in dir(base) if name.startswith("test_")]:
        setattr(case, name, None)
del case, base  # or pytest collects them again


if __name__ == "__main__":
    unittest.main()

"""A merge of the PR above must not land a layer that has a merge order."""

import isolation  # noqa: F401
import contextlib
import io
import random
import unittest
from unittest import mock

from test_merge_wait import LOWER, URL, Waits, ours  # noqa: E402
from workshop import __main__ as cli  # noqa: E402
from workshop.engine_base import Stop  # noqa: E402
from workshop.merging import left_to_person, merge, refused_to  # noqa: E402
from workshop.shell import Offline, ToolError  # noqa: E402
from workshop.tools import Tools  # noqa: E402

BOTTOM = "https://github.com/o/r/pull/7"
ORDERED = "DE-8 merges only after: the build is out Once that's true, clear it with workshop merge-after repo/DE-8."


class OrderBelow(Waits):
    def test_a_merge_above_does_not_land_an_ordered_layer(self):
        lower = ours("DE-8")
        lower.pr, lower.merge_after = LOWER, "the build is out"
        self.engine.store.save(lower)
        self.tools.stacked, self.tools.below = True, (LOWER,)
        self.tools.pr = {"isDraft": False, "baseRefName": "layer1", "reviewDecision": "APPROVED"}
        self.tools.against_base = lambda url, head: {"behind": 0, "base": "base1", "branch": "layer1", "mergeable": "MERGEABLE"}
        try:
            merge(self.engine, self.cfg, URL)
        except (Stop, ToolError):
            pass
        self.assertEqual(self.merged, [])

    def test_a_merge_above_does_not_land_a_layer_behind_its_base(self):
        self.tools.pr["isDraft"], self.tools.stale_below = False, lambda url: {"url": LOWER, "branch": "main", "behind": 1}
        with self.assertRaisesRegex(ToolError, f"{LOWER}, below it in the stack, is 1 commit behind main"):
            merge(self.engine, self.cfg, URL)


class EveryLayer(Waits):
    def setUp(self):
        super().setUp()
        self.upper(BOTTOM, LOWER)
        self.tools.against_base = lambda url, head: {"behind": self.tools.stale, "base": "base1", "branch": "layer1", "mergeable": "MERGEABLE"}

    def upper(self, *below):
        self.fresh()
        self.merged.clear()
        self.tools.stacked, self.tools.below = True, below
        self.tools.pr = {"isDraft": False, "baseRefName": "layer1", "reviewDecision": "APPROVED"}

    def order(self, url, key="DE-8", text="the build is out"):
        self.engine.store.save(ours(key, pr=url, merge_after=text))

    def said(self, url=URL):
        try:
            return merge(self.engine, self.cfg, url)
        except ToolError as refused:
            self.assertEqual(self.merged, [])
            return str(refused)

    def test_an_order_on_each_lower_layer_stops_the_merge_before_any_update_until_cleared(self):
        self.tools.stale, self.tools.update_branch = 1, mock.Mock()
        for saved, layer in ((BOTTOM, BOTTOM), (LOWER, LOWER), ("https://github.com/o/r/pull/08", LOWER), ("https://github.com/O/R/pull/8", LOWER)):
            with self.subTest(saved):
                self.order(saved)
                self.assertEqual(self.said(), f"{URL} isn't merged: {layer}, below it in the stack, would merge with it. {ORDERED}")
                self.order(saved, text="")
        self.tools.update_branch.assert_not_called()
        self.tools.stale = 0
        self.assertIn("Merged", self.said())

    def test_an_order_on_the_named_pr_keeps_its_words_and_stops_nothing_below(self):
        self.order(URL)
        self.assertEqual(self.said(), ORDERED)
        self.upper(BOTTOM)
        self.assertIn("Merged", self.said(LOWER))

    def test_the_person_and_the_principal_get_the_same_refusal(self):
        self.order(LOWER)
        self.cfg["operator"], self.cfg["repos"]["repo"]["without_me"] = {"act": ["merge"]}, {"merge": ["S-low"]}
        with mock.patch("workshop.without_me.pr_cell", return_value=("DE-9", "S-low")):
            person, principal = (refused_to(self.engine, self.cfg, URL, who) for who in (True, False))
            self.assertEqual((ORDERED in person, principal, left_to_person(self.engine, self.cfg, URL)), (True, person, False))

    def test_a_merge_with_no_order_reads_the_stack_for_its_target_alone(self):
        with mock.patch.object(self.tools, "open_stack", wraps=self.tools.open_stack) as reads:
            self.said()
        self.assertEqual(reads.call_count, 3)

    def test_an_order_set_while_a_merge_waits_ends_it_with_the_order_in_the_notice(self):
        self.tools.pr["isDraft"] = True
        self.said()
        self.order(LOWER)
        self.background()
        self.assertEqual((self.merged, self.saved()), ([], None))
        self.assertIn(ORDERED, self.notice())

    def test_a_stack_read_that_fails_for_an_order_merges_nothing(self):
        self.order(LOWER)
        self.tools.open_stack = mock.Mock(side_effect=Offline("no network"))
        with self.assertRaisesRegex(Offline, "no network"):
            refused_to(self.engine, self.cfg, URL, True)
        self.assertEqual(self.said(), "no network")

    def test_a_layer_closed_unmerged_counts_and_a_merged_one_does_not(self):
        self.order(BOTTOM)
        for merged_at, said in ((None, f"{BOTTOM}, below it in the stack"), ("2026-01-01T00:00:00Z", "Merged")):
            self.upper()
            self.tools.open_stack = Tools().open_stack  # the real one, over what GitHub lists
            layers = [{"number": 7, "state": "closed", "merged_at": merged_at}, {"number": 9, "state": "open"}]
            with mock.patch("workshop.tools.run_json", side_effect=lambda *command: [[{"number": 1, "open": True, "pull_requests": layers}]] if command[2].endswith("/stacks") else {"pull_requests": layers}):
                self.assertIn(said, self.said())

    def test_the_help_says_a_merge_above_is_refused(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            cli.dispatch(["merge-after", "--help"])
        self.assertIn("While it stands, workshop merge refuses this PR. It also refuses any PR above it in its stack. A merge on GitHub itself", out.getvalue())

    def test_on_generated_stacks_no_ordered_pr_lands_and_refused_to_agrees(self):
        rand, links = random.Random(1479), [f"https://github.com/o/r/pull/{number}" for number in range(2, 7)]
        for case in range(150):
            stack, ordered = links[:rand.randint(1, 5)], [link for link in links if rand.random() < 0.25]
            named = rand.choice(stack)
            with self.subTest(case=case, stack=stack, named=named, ordered=ordered):
                for index, link in enumerate(links):
                    self.order(rand.choice((link, link.replace("/o/r/", "/O/R/"), link.replace("/pull/", "/pull/0"))), f"DE-{index}", "the build is out" if link in ordered else "")
                self.upper(*stack[:stack.index(named)])
                held, asked, said = bool(set(ordered) & set(stack[:stack.index(named) + 1])), refused_to(self.engine, self.cfg, named, True), self.said(named)
                self.assertEqual(self.merged, [] if held else ["a1"], said)
                self.assertTrue(not held or asked == said and "merges only after: the build is out" in said, (asked, said))


if __name__ == "__main__":
    unittest.main()

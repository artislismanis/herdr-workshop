"""You and the agent hear what GitHub did with a PR, also after an error from it: features/merge_by_tick.md."""

import isolation  # noqa: F401
import contextlib
import io
import itertools
import json
import os
import random
import unittest
from unittest import mock

import test_merge_wait
from test_merge_wait import LOWER, URL, check, ours
from workshop.engine_base import BASES, CI_SETTLE, DROPPED, TICK_MERGES, MERGE_ANSWER, MERGE_HEADS, MERGED_PRS, MERGES, drop_merge
from workshop.merging import cancel, merge, merge_listed
from workshop.shell import Offline, ToolError
from workshop.stopcards import cards

ERROR, TOLD = "gh pr merge failed: HTTP 502", f"Approved and merged: {URL}."
THIRD = "https://github.com/o/r/pull/7"
ASK = "Ask: Use tabs?\nWhy now: It has both.\nOption 1: Tabs. Short.\nOption 2: Spaces. Long.\nRecommendation: 1, as most lines do.\n"


class Answered(test_merge_wait.Waits):
    def setUp(self):
        super().setUp()
        self.tools.pr["isDraft"] = False
        self.approved, self.answers, self.broken = [], [], 0
        self.tools.approve = lambda url, body: self.approved.append(url)

    def merged_then_502(self, url, admin, sha):
        self.land(url, admin, sha)
        raise ToolError(ERROR)

    def answer(self, run, text, **kwargs):
        if self.broken:
            self.broken -= 1
            raise OSError("no answer")
        self.answers.append(text)

    def write_list(self, run, *urls):
        folder = self.engine.store.files(run)
        (folder / MERGES).write_text("".join(f"{url}\n" for url in urls), encoding="utf-8")
        (folder / MERGE_HEADS).write_text(json.dumps(dict.fromkeys(urls, "a1")), encoding="utf-8")

    def listing(self, *urls):
        """A run that waits on your go for these PRs."""
        run = self.asks(self.engine.start("repo", "DE-0", self.root, "main", test_merge_wait.to_draft(), self.source))
        self.write_list(run, *(urls or [URL]))
        self.engine.answer = self.answer
        return run

    def asks(self, run):
        (self.engine.store.files(run) / "ask.md").write_text(ASK, encoding="utf-8")
        self.tools.statuses[run.step_agent or run.agent] = "idle"
        self.engine.advance(run)
        return self.engine.store.find(run.key)

    def press(self, run):
        self.engine.person = True
        return merge_listed(self.engine, self.cfg, self.engine.store.find(run.key))

    def left(self, run):
        return [name for name in (MERGES, MERGE_HEADS, MERGE_ANSWER) if (self.engine.store.files(run) / name).exists()]

    def offers(self, run):
        return "merge-listed" in [command for card in cards(self.engine, run) for _, command, *_ in card.options]

    def held(self):
        return [(e["pr"], e["why"]) for e in self.engine.store.history() if e["type"] == "merge_held"]

    def quietly(self, act, *args):
        with contextlib.redirect_stdout(io.StringIO()):
            return act(*args)


class Error(Answered):
    def test_a_merge_that_went_through_is_recorded_whoever_gave_the_go(self):
        def waited():
            self.tools.pr["isDraft"] = True
            self.go()
            self.tick(CI_SETTLE)

        ways = {"yours": self.go, "waiting": waited, "tick": lambda: merge(self.engine, self.cfg, URL, tick={URL: "a1"}), "listed": lambda: self.press(self.listing())}
        for name in ways:
            with self.subTest(name):
                self.setUp()
                self.tools.merge, self.engine.land = self.merged_then_502, mock.Mock()
                self.engine.store.save(ours("9", "finished", pr=URL))
                with mock.patch("workshop.merging.hold_stack", return_value=("", "")):
                    ways[name]()
                self.assertEqual((self.engine.store.read(MERGED_PRS), URL in self.engine.store.read(BASES), self.engine.land.call_args.args[0].key), ({URL: "a1"}, True, "9"))
                self.assertEqual((self.answers, self.notice(), self.held()), ([TOLD] if name == "listed" else [], "", []))

    def test_the_first_error_is_raised_after_one_read_that_fails_or_says_open(self):
        read, dice = self.tools.pr_state, random.Random(1527)
        for tick, after in itertools.product((None, {URL: "a1"}), (Offline("offline"), OSError("gone"), {}, {"state": ""}, {"state": "OPEN"})):
            for error in (f"{ERROR} {dice.random()}" for _ in range(5)):
                once = mock.Mock(side_effect=[after])

                def refused(url, admin, sha):
                    self.tools.pr_state = once
                    raise ToolError(error)

                self.tools.merge, self.tools.pr_state = refused, read
                with self.subTest(tick=bool(tick), after=after), mock.patch("workshop.merging.hold_stack", return_value=("", "")):
                    with self.assertRaisesRegex(ToolError, error):
                        merge(self.engine, self.cfg, URL, tick=tick)
                    once.assert_called_once_with(URL, fresh=True)
                    if tick:  # kept for settle_sent() only where nobody knows whether it merged
                        self.assertEqual(bool(self.engine.store.read(TICK_MERGES)[URL].get("sent")), after != {"state": "OPEN"})


class Owed(Answered):
    def test_a_failed_answer_is_sent_again_word_for_word_and_nothing_else_happens(self):
        for merges in (self.merged_then_502, mock.Mock(side_effect=ToolError(ERROR))):
            with self.subTest(merges=merges):
                self.setUp()
                run, self.tools.merge, self.broken = self.listing(), merges, 2
                with self.assertRaises(OSError):
                    self.press(run)
                saved = (self.engine.store.files(run) / MERGE_ANSWER).read_text(encoding="utf-8")
                self.assertEqual(self.held(), [] if saved == TOLD else [(URL, ERROR)])
                self.assertEqual((self.left(run), self.offers(run)), ([MERGE_ANSWER], False))
                self.tools.merge, events = mock.Mock(), len(list(self.engine.store.history()))
                with self.assertRaises(OSError):
                    self.press(run)
                self.assertEqual(self.left(run), [MERGE_ANSWER])
                self.assertEqual(self.press(run), saved)
                self.assertEqual((self.answers, self.left(run), self.approved, len(list(self.engine.store.history()))), ([saved], [], [URL], events))
                self.tools.merge.assert_not_called()

    def test_a_kill_before_the_list_goes_merges_nothing_on_the_next_go(self):
        run = self.listing()
        with mock.patch("workshop.merging.answer_listed", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.press(run)
        self.assertEqual(self.left(run), [MERGES, MERGE_HEADS, MERGE_ANSWER])
        self.press(run)
        self.assertEqual((self.merged, self.approved, self.answers, self.left(run)), (["a1"], [URL], [TOLD], []))

    def test_an_answer_the_tick_cannot_give_is_saved_with_one_message(self):
        self.tools.pr["isDraft"] = True
        run = self.listing()
        self.press(run)
        self.tools.notes, self.broken = [], 1
        self.tick(CI_SETTLE)
        self.tick()
        self.assertEqual((len(self.tools.notes), self.left(run)), (1, [MERGE_ANSWER]))
        self.press(run)
        self.assertEqual((self.answers, self.merged), ([TOLD], ["a1"]))

    def test_the_next_question_or_stop_deletes_it_and_a_new_list_is_a_new_offer(self):
        for stops in (False, True):
            with self.subTest(stops=stops):
                self.setUp()
                run, self.broken = self.listing(), 1
                with self.assertRaises(OSError):
                    self.press(run)
                del self.engine.answer
                run = self.engine.answer(self.engine.store.find(run.key), "Carry on.")
                self.assertEqual((run.stands, self.left(run)), ("working", [MERGE_ANSWER]))
                with self.assertRaisesRegex(ToolError, "lists no PRs"):  # at work, so it is owed nothing
                    self.press(run)
                self.fresh()
                self.tools.pr["isDraft"] = False
                self.write_list(run, URL)
                run = self.stop_gone(run) if stops else self.asks(run)
                self.assertEqual((run.stands, MERGE_ANSWER in self.left(run), self.offers(run)), ("stop" if stops else "wait", False, True))
                self.engine.answer = self.answer
                self.press(run)
                self.assertEqual((self.merged, self.answers), (["a1", "a1"], [TOLD]))

    def test_an_empty_file_counts_as_none(self):
        run = self.listing()
        for name, text in ((MERGES, ""), (MERGE_ANSWER, "")):
            (self.engine.store.files(run) / name).write_text(text, encoding="utf-8")
        with self.assertRaisesRegex(ToolError, "lists no PRs"):
            self.press(run)

    def test_a_saved_answer_that_cannot_be_kept_read_or_deleted_holds_up_nothing(self):
        in_the_way = {"a folder": lambda file: file.mkdir(), "not text": lambda file: file.write_bytes(b"\xff"), "a pipe": os.mkfifo}
        for (name, block), then in itertools.product(in_the_way.items(), ("go", "question", "stop")):
            with self.subTest(name, then=then):
                self.setUp()
                run = self.listing()
                block(self.engine.store.files(run) / MERGE_ANSWER)
                if then == "go":
                    self.press(run)
                    self.assertEqual((self.merged, self.answers, MERGES in self.left(run)), (["a1"], [TOLD], False))
                else:
                    run.stands = "working"
                    run = self.stop_gone(run) if then == "stop" else self.asks(run)
                    self.assertEqual(self.engine.store.find(run.key).stands, "stop" if then == "stop" else "wait")
                logged = [e["reason"] for e in self.engine.store.history() if e["type"] == "check_failed"]
                self.assertEqual(any(MERGE_ANSWER in why for why in logged), name == "a folder" or (name, then) == ("not text", "go"))


class Ends(Answered):
    def world(self, *urls, draft=()):
        """PRs that each have a state of their own. A merge of one in `fails` fails, and one in `late` lands with an error."""
        self.prs = {url: {"state": "OPEN", "isDraft": url in draft, "baseRefName": "main", "reviewDecision": ""} for url in urls}
        self.at, self.ci_of, self.fails, self.late, self.sent = dict.fromkeys(urls, "a1"), dict.fromkeys(urls, "SUCCESS"), set(), set(), []
        self.tools.pr_state = lambda url, fresh=False: dict(self.prs[url])
        self.tools.checks = lambda url: (self.at[url], [check("ci", self.ci_of[url])])
        self.tools.mark_ready = lambda work, url: self.prs[url].update(isDraft=False)

        def land(url, admin, sha):
            self.sent.append((url, sha))
            if url not in self.fails:
                self.prs[url]["state"] = "MERGED"
            if url in self.fails | self.late:
                raise ToolError(ERROR)

        self.tools.merge = land
        ahead = mock.patch("workshop.basewatch.catch_up", return_value=None)
        ahead.start()
        self.addCleanup(ahead.stop)

    def test_each_listed_go_ends_in_a_merge_or_one_event_and_nothing_merges_twice(self):
        dice, ends = random.Random(1527), ("merges", "late", "fails", "moved", "waits", "red", "cancelled", "closed", "dropped")
        for case in range(80):
            urls = [URL, LOWER, THIRD][:dice.randint(1, 3)]
            how = {url: dice.choice(ends) for url in urls}
            with self.subTest(case=case, how=how):
                self.setUp()
                self.world(*urls, draft=[url for url in urls if ends.index(how[url]) > 3])
                self.fails, self.late = ({url for url in urls if how[url] == name} for name in ("fails", "late"))
                run, self.broken = self.listing(*urls), dice.randint(0, 2)
                self.at |= {url: "b2" for url in urls if how[url] == "moved"}
                with contextlib.suppress(OSError):
                    self.press(run)
                self.ci_of |= {url: "FAILURE" for url in urls if how[url] == "red"}
                for url in urls:
                    if how[url] == "cancelled":
                        self.quietly(cancel, self.engine, self.cfg, url)
                    elif how[url] == "closed":
                        self.prs[url]["state"] = "CLOSED"
                    elif how[url] == "dropped":
                        drop_merge(self.engine.store, url, "its run went back to work", "repo", "9")
                self.tick(CI_SETTLE)
                self.tick()
                moved, lands = [url for url in urls if how[url] == "moved"], [url for url in urls if how[url] in ("merges", "late", "waits")]
                self.assertEqual(sorted(url for url, _ in self.held()), sorted(set(urls) - {*moved, *lands}))
                if moved:  # workshop asks again, once. A head that moves again ends it
                    self.assertEqual(self.left(run), [MERGES, MERGE_HEADS])
                    self.at |= dict.fromkeys(moved, "c3")
                calls = len(self.sent), len(self.approved)
                while not self.answers:
                    with contextlib.suppress(OSError):
                        self.press(run)
                self.assertEqual((len(self.sent), len(self.approved), self.left(run)), (*calls, []))
                self.assertEqual(sorted(url for url, _ in self.held()), sorted(set(urls) - set(lands)))
                self.assertEqual(sorted(self.sent), sorted((url, "a1") for url in {*lands, *self.fails}))
                self.assertLessEqual(set(self.approved), set(urls) - set(moved))
                self.assertEqual([all(self.answers[0].count(url) == 1 for url in urls), len(self.answers)], [True, 1])

    def test_a_go_told_as_failed_keeps_its_reason_until_the_pr_has_merged(self):
        for merged in (False, True):
            with self.subTest(merged=merged):
                self.setUp()
                self.world(URL, LOWER, draft=[LOWER])
                self.fails = {URL}
                run, read = self.listing(URL, LOWER), self.tools.pr_state
                self.press(run)
                if merged:
                    self.prs[URL]["state"] = "MERGED"
                else:
                    self.tools.pr_state = lambda url, fresh=False: read(url) if url != URL else (_ for _ in ()).throw(Offline("offline"))
                self.tick(CI_SETTLE)
                self.assertEqual((self.held(), self.answers), ([(URL, ERROR)], [f"Approved and merged: {URL}, {LOWER}." if merged else f"Approved and merged: {LOWER}.\nNot merged: {URL}: {ERROR}"]))

    def test_a_go_that_a_conflict_fix_ended_gets_no_second_event(self):
        run = self.listing()

        def ended(engine, cfg, url, sha, ref, **kwargs):
            self.engine.store.write("merging.json", {url: {"run": ref}})
            drop_merge(self.engine.store, url, "a fix started", "repo", "9")
            raise ToolError("the fix failed")

        with mock.patch("workshop.merging.merge", ended):
            self.press(run)
        self.assertEqual((self.held(), self.answers), ([(URL, "a fix started")], [f"Approved and merged: none.\nNot merged: {URL}: the fix failed"]))

    def test_a_waiting_merge_the_run_no_longer_lists_has_one_event(self):
        self.tools.pr["isDraft"] = True
        run = self.listing()
        self.press(run)
        (self.engine.store.files(run) / MERGES).unlink()
        self.tick(CI_SETTLE)
        self.tick()
        self.assertEqual((self.saved(), [url for url, _ in self.held()]), (None, [URL]))

    def test_a_waiting_merge_whose_listing_run_is_over_ends_once(self):
        cases = (("over", {}, "a1", 1, URL), ("file gone", {}, "a1", 1, URL), ("pushed to", {}, "b2", 1, ""), ("merged", {"state": "MERGED"}, "a1", 0, ""), ("closed", {"state": "CLOSED"}, "a1", 1, ""), ("dropped", {}, "a1", 1, ""), ("cancelled", {}, "a1", 1, ""))
        for name, pr, head, told, drafted in cases:
            with self.subTest(name):
                self.setUp()
                self.tools.pr["isDraft"] = True
                run = self.listing()
                self.press(run)
                if name == "file gone":
                    self.engine.store.path("repo", run.key).unlink()
                else:
                    run = self.engine.store.find(run.key)
                    run.left_as = "dropped"
                    self.engine.save(run)
                self.tools.pr, self.tools.ci_head = self.tools.pr | pr, head
                self.tools.notes, self.tools.drafted, self.engine.answer = [], "", mock.Mock()
                if name == "dropped":
                    drop_merge(self.engine.store, URL, "its run went back to work", "repo", "9")
                elif name == "cancelled":
                    cancel(self.engine, self.cfg, URL)
                self.tick(CI_SETTLE)
                self.tick()
                heard = told * (name != "cancelled")  # you asked for that one
                self.assertEqual((self.saved(), len(self.held()), len(self.engine.store.read(DROPPED)), len(self.tools.notes), self.tools.drafted), (None, told, heard, heard, drafted))
                self.engine.answer.assert_not_called()


if __name__ == "__main__":
    unittest.main()

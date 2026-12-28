"""You and the agent hear what GitHub did with a PR, also after an error from it: features/land.md."""

import isolation  # noqa: F401
import contextlib
import io
import itertools
import json
import random
import unittest
from unittest import mock

import test_merge_wait
from test_merge_wait import URL, check, ours
from workshop.engine_base import BASES, CI_SETTLE, DROPPED, LANDING, MERGE_HEADS, MERGED_PRS, MERGES, MERGING, drop_merge, end_go, merge_heads
from workshop.features import note
from workshop.merging import cancel, merge, merge_listed
from workshop.shell import Offline, ToolError
from workshop.stopcards import cards, listed_heads

ERROR, TOLD, LISTS = "gh pr merge failed: HTTP 502", f"Approved and merged: {URL}.", [MERGES, MERGE_HEADS]
WAITS = "https://github.com/o/r/pull/10"
GATED = {"name": "x", "steps": [*test_merge_wait.to_draft()["steps"][:1], {"id": "approve", "kind": "gate", "report": "tasks"}]}
UNRELATED = (
    "Ask: Use tabs in the file?\nWhy now: It has both.\nOption 1: Tabs. Short.\nOption 2: Spaces. Long.\nRecommendation: 1, as most lines do.\n\n"
    "Ask: Keep the old name?\nWhy now: Two pages use it.\nOption 1: Keep it. Safe.\nOption 2: Change it. Clear.\nRecommendation: 1, as links hold.\n"
)


class Answered(test_merge_wait.Waits):
    def setUp(self):
        super().setUp()
        self.tools.pr["isDraft"] = False
        self.tools.approve, self.answers, self.broken = lambda url, body: None, [], 0

    def merged_then_502(self, url, admin, sha):
        self.land(url, admin, sha)
        raise ToolError(ERROR)

    def answer(self, run, text, **kwargs):
        if self.broken:
            self.broken -= 1
            raise OSError("no answer")
        self.answers.append(text)

    def listing(self, *urls, pipeline=None):
        run = self.engine.start("repo", "DE-0", self.root, "main", pipeline or test_merge_wait.to_draft(), self.source)
        folder = self.engine.store.files(run)
        (folder / MERGES).write_text("".join(f"{url}\n" for url in urls or [URL]), encoding="utf-8")
        (folder / MERGE_HEADS).write_text(str({url: "a1" for url in urls or [URL]}).replace("'", '"'), encoding="utf-8")
        self.engine.answer = self.answer
        return run

    def press(self, run, person=True, named=None):
        """The command by hand, or a yes on a card that named these PRs."""
        self.engine.person = person
        return merge_listed(self.engine, self.cfg, run, named=named)

    def left(self, run):
        return [name for name in LISTS if (self.engine.store.files(run) / name).exists()]

    def held(self):
        return [(e["pr"], e["why"]) for e in self.engine.store.history() if e["type"] == "merge_held"]

    def test_your_go_records_a_merge_that_went_through(self):
        self.tools.merge, self.engine.land = self.merged_then_502, mock.Mock()
        self.engine.store.save(ours("9", "finished", pr=URL))
        self.assertIn(f"Merged {URL}", self.go())
        self.assertEqual((self.engine.store.read(MERGED_PRS), URL in self.engine.store.read(BASES), self.engine.land.call_args.args[0].key), ({URL: "a1"}, True, "9"))

    def test_a_waiting_merge_of_your_go_that_went_through_is_recorded(self):
        self.tools.merge, self.tools.pr["isDraft"] = self.merged_then_502, True
        self.go()
        self.tick(CI_SETTLE)
        self.assertEqual((self.engine.store.read(MERGED_PRS), self.notice(), self.saved()), ({URL: "a1"}, "", None))

    def test_the_first_error_is_raised_where_the_read_fails_or_the_pr_is_open(self):
        read = self.tools.pr_state
        for tick, after in itertools.product((None, {URL: "a1"}), (Offline("offline"), {}, {"state": "OPEN"})):

            def refused(url, admin, sha):
                self.tools.pr_state = mock.Mock(side_effect=[after])  # one read, and no more
                raise ToolError(ERROR)

            self.tools.merge, self.tools.pr_state = refused, read
            with self.subTest(tick=bool(tick), after=after), mock.patch("workshop.merging.hold_stack", return_value=("", "")):
                with self.assertRaisesRegex(ToolError, ERROR):
                    merge(self.engine, self.cfg, URL, tick=tick)
                if tick:  # kept for settle_sent() only where nobody knows whether it merged
                    self.assertEqual(bool(self.engine.store.read(LANDING)[URL].get("sent")), after != {"state": "OPEN"})

    def test_a_failed_answer_or_a_kill_keeps_the_list_and_nothing_merges_twice(self):
        run, self.tools.merge = self.listing(), self.merged_then_502
        for fault in (OSError, KeyboardInterrupt):
            self.engine.answer = mock.Mock(side_effect=fault)
            with self.assertRaises(fault):
                self.press(run)
            self.assertEqual(self.left(run), LISTS)
        self.engine.answer = self.answer
        self.press(run)
        self.assertEqual((self.merged, self.answers, self.left(run), self.held()), (["a1"], [TOLD], [], []))

    def test_an_answer_the_tick_cannot_give_keeps_the_list_with_one_message(self):
        self.tools.pr["isDraft"] = True
        run = self.listing()
        self.press(run)
        self.tools.notes, self.broken = [], 1
        self.tick(CI_SETTLE)
        self.tick()
        self.assertEqual((len(self.tools.notes), self.left(run)), (1, LISTS))
        self.press(run)
        self.assertEqual(self.answers, [TOLD])

    def test_a_list_the_run_writes_once_answered_stays_with_the_same_text(self):
        run = self.listing()

        def answer(run, text, **kwargs):
            for path in (self.engine.store.files(run) / name for name in LISTS):
                path.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")

        self.engine.answer = answer
        self.press(run)
        self.assertEqual(self.left(run), LISTS)

    def test_a_failed_listed_merge_has_one_event_and_is_told_as_merged_once_it_has(self):
        run, self.broken, self.tools.merge = self.listing(), 2, mock.Mock(side_effect=ToolError(ERROR))
        with self.assertRaises(OSError):
            self.press(run)
        with mock.patch.object(self.tools, "pr_state", side_effect=Offline("offline")), self.assertRaises(OSError):
            self.press(run, person=False)
        self.assertEqual(self.held(), [(URL, ERROR)])
        self.tools.pr["state"] = "MERGED"
        self.press(run, person=False)
        self.assertEqual(self.answers, [TOLD])

    def test_a_moved_head_is_logged_once_and_only_when_it_ends(self):
        run, self.tools.ci_head = self.listing(), "b2"
        self.press(run)
        self.assertEqual((self.held(), self.left(run)), ([], LISTS))
        self.tools.ci_head, self.broken = "c3", 1
        with self.assertRaises(OSError):
            self.press(run)
        self.press(run, person=False)
        self.assertEqual(([url for url, _ in self.held()], self.answers[0].count(URL)), ([URL], 1))

    def test_a_waiting_merge_whose_listing_run_is_over_ends_once(self):
        cases = (("over", {}, "a1", 1, URL), ("file gone", {}, "a1", 1, URL), ("pushed to", {}, "b2", 1, ""), ("merged", {"state": "MERGED"}, "a1", 0, ""), ("closed", {"state": "CLOSED"}, "a1", 1, ""))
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
                self.tools.notes, self.tools.drafted = [], ""
                self.tick(CI_SETTLE)
                self.tick()
                self.assertEqual((self.saved(), self.answers, len(self.held()), len(self.engine.store.read(DROPPED)), len(self.tools.notes), self.tools.drafted), (None, [], told, told, told, drafted))

    def asks(self, run, text):
        (self.engine.store.files(run) / "ask.md").write_text(text, encoding="utf-8")
        self.tools.statuses[run.step_agent or run.agent] = "idle"
        self.engine.advance(run)
        return self.engine.store.find(run.key)

    def stops_next(self, run, how):
        """Brings a run at work to its next question, to a blocked report or a gate on other decisions, or to a step that failed."""
        if how == "question":
            run = self.asks(run, UNRELATED)
        elif how in ("blocked", "gate"):
            (self.engine.store.files(run) / "tasks.md").write_text(f"## Needs you\n\n{UNRELATED}\nVERDICT: {'BLOCKED' if how == 'blocked' else 'READY'}\n", encoding="utf-8")
            self.tools.statuses[run.step_agent or run.agent] = "idle"
            run = self.engine.advance(run)
        else:
            run = self.stop_gone(run)
        self.assertEqual(run.stands, "wait" if how in ("question", "gate") else "stop", run.reason)
        return run

    def offers(self, run):
        return "merge-listed" in [command for card in cards(self.engine, run) for _, command, *_ in card.options]

    def answered_then(self, fault):
        """A run whose listed merge you cancelled as it waited. The answer reached the run, then the fault came. A KeyError is the one the run gives as it is at work."""
        self.tools.pr["isDraft"] = True
        run = self.listing()
        del self.engine.answer
        run = self.asks(run, UNRELATED.partition("\n\n")[0])
        self.press(run)
        real = self.engine.answer
        if fault is KeyError:
            real(self.engine.store.find(run.key), "Carry on.")

        def answer(*args, **kwargs):
            real(*args, **kwargs)
            if fault:
                raise fault

        with mock.patch.object(self.engine, "answer", answer), contextlib.suppress(KeyboardInterrupt), contextlib.redirect_stdout(io.StringIO()):
            cancel(self.engine, self.cfg, URL)
        run = self.engine.store.find(run.key)
        self.assertEqual((run.stands, self.left(run)), ("working", LISTS if fault else []))
        return run

    def test_no_stop_or_question_offers_a_list_whose_go_has_ended(self):
        for fault, how in itertools.product((None, KeyError, OSError, KeyboardInterrupt), ("question", "blocked", "failed")):
            with self.subTest(fault=fault, how=how):
                self.setUp()
                run = self.stops_next(self.answered_then(fault), how)
                self.assertEqual((self.left(run), self.offers(run), self.merged), ([], False, []))

    def test_a_note_cut_short_leaves_no_list_whose_go_has_ended(self):
        run = self.answered_then(OSError)
        with mock.patch.object(self.engine, "_note", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            note.note(self.engine, ["note", run.key, "Use tabs.", "--stop"])
        run = self.engine.store.find(run.key)
        self.assertEqual((run.stands, self.left(run), self.offers(run)), ("stop", [], False))

    def test_a_list_the_run_writes_after_a_failed_delete_is_kept_and_offered_with_a_commit_alone(self):
        for how in ("question", "blocked"):  # a blocked report saves no commit
            with self.subTest(how):
                self.setUp()
                run = self.answered_then(OSError)
                (self.engine.store.files(run) / MERGES).write_text(f"{URL}\n", encoding="utf-8")
                run = self.stops_next(run, how)
                self.assertEqual((MERGES in self.left(run), self.offers(run)), (True, how == "question"))

    def test_a_cancelled_pr_beside_one_that_waits_is_asked_about_by_name(self):
        waits, cancelled = URL, "https://github.com/o/r/pull/10"
        for stops in (("question",), ("blocked",), ("question", "question"), ("question", "blocked")):
            with self.subTest(stops):
                self.setUp()
                draft = {waits: True, cancelled: True}
                self.tools.pr_state = lambda url, fresh=False: {"state": "OPEN", "isDraft": draft[url], "baseRefName": "main", "reviewDecision": ""}
                self.tools.checks = lambda url: ("a1", [check("ci", "SUCCESS")])
                self.tools.mark_ready = lambda work, url: draft.update({url: False})
                self.tools.merge = mock.Mock()
                run = self.listing(waits, cancelled)
                del self.engine.answer
                self.press(run)
                with contextlib.redirect_stdout(io.StringIO()):
                    cancel(self.engine, self.cfg, cancelled)
                draft[cancelled] = False
                for how in stops:
                    run = self.stops_next(run, how)
                    self.assertFalse(self.offers(run))
                    self.press(run)  # the command, as no card offers it
                    self.engine.answer(self.engine.store.find(run.key), "Carry on.")
                    run = self.engine.store.find(run.key)
                self.tools.merge.assert_not_called()

    def two(self, *urls, refused=False, fails=False):
        """A run whose go on these PRs waits on checks, and which you have since answered in words, so it's back at work. With refused, GitHub turned the merge of URL down as you gave the go. With fails, the answer to that failed."""
        world = {"draft": dict.fromkeys(urls, True), "state": dict.fromkeys(urls, "OPEN"), "head": dict.fromkeys(urls, "a1"), "ci": dict.fromkeys(urls, "SUCCESS")}
        self.approved, self.went_in = [], []
        self.tools.pr_state = lambda url, fresh=False: {"state": world["state"][url], "isDraft": world["draft"][url], "baseRefName": "main", "reviewDecision": ""}
        self.tools.checks = lambda url: (world["head"][url], [check("ci", world["ci"][url])])
        self.tools.mark_ready = lambda work, url: world["draft"].update({url: False})
        self.tools.mark_draft = lambda work, url: world["draft"].update({url: True})
        self.tools.approve = lambda url, body: self.approved.append(url)

        def land(url, admin, sha):
            self.went_in.append((url, sha))
            world["state"][url] = "MERGED"

        self.tools.merge = mock.Mock(side_effect=ToolError(ERROR)) if refused else land
        world["draft"][URL] = not refused
        run = self.listing(*urls, pipeline=GATED)
        del self.engine.answer
        run = self.asks(run, UNRELATED.partition("\n\n")[0])
        with mock.patch.object(self.engine, "answer", side_effect=OSError("no answer") if fails else self.engine.answer), contextlib.suppress(OSError):
            self.press(run)
        self.tools.merge = land
        run = self.engine.store.find(run.key)
        if run.stands == "wait":
            self.engine.answer(run, "Carry on.")
        if WAITS in urls:
            world["ci"][WAITS] = "PENDING"
        return self.engine.store.find(run.key), world

    def ends(self, how, world):
        """Ends the go for URL, then puts the PR back as it was, so that only its commit is missing."""
        with contextlib.redirect_stdout(io.StringIO()):
            if how == "cancelled":
                cancel(self.engine, self.cfg, URL)
            elif how == "lost":  # the command was killed before it reached URL
                self.engine.store.write(MERGING, {url: entry for url, entry in self.engine.store.read(MERGING).items() if url != URL})
                cancel(self.engine, self.cfg, WAITS)
            elif how == "dropped":
                drop_merge(self.engine.store, URL, "its run went back to work", "repo", "9")
            elif how == "refused by command":  # two() saw to it
                pass
            elif how == "refused":
                land = self.tools.merge
                self.tools.merge = mock.Mock(side_effect=ToolError(ERROR))
                self.tick(CI_SETTLE)
                self.tools.merge = land
            else:
                part, value = {"draft again": ("draft", True), "closed": ("state", "CLOSED"), "red": ("ci", "FAILURE"), "pushed to": ("head", "b2")}[how]
                was, world[part][URL] = world[part][URL], value
        self.tick(CI_SETTLE)
        self.assertIsNone(self.saved(), how)
        if how not in ("cancelled", "lost", "dropped", "refused", "refused by command"):
            world[part][URL] = was
        world["draft"][URL] = False

    def test_a_yes_to_something_else_never_merges_a_pr_whose_go_has_ended(self):
        ways, states = ("cancelled", "dropped", "draft again", "closed", "red", "pushed to", "lost", "refused", "refused by command"), ("gate", "question", "blocked", "at work")
        for how, state, beside, fails in itertools.product(ways, states, (False, True), (False, True)):
            if how == "lost" and not beside:
                continue
            with self.subTest(how=how, state=state, beside=beside, fails=fails):
                self.setUp()
                run, world = self.two(URL, *[WAITS] * beside, refused=how == "refused by command", fails=fails and how == "refused by command")
                if state != "at work":
                    run = self.stops_next(run, state)
                real = self.engine.answer
                with mock.patch.object(self.engine, "answer", side_effect=OSError("no answer") if fails else real):
                    self.ends(how, world)
                run = self.engine.store.find(run.key)
                if run.stands == "working":
                    run = self.stops_next(run, "question")
                asked = how == "pushed to" and state == "at work" and not beside  # workshop's own question, about the new head
                self.assertEqual(self.offers(run), asked)
                with contextlib.suppress(ToolError, KeyError):  # with no offer it's the command, which no list or a gate refuses
                    self.press(run)
                self.assertEqual(([url for url, _ in self.went_in], self.approved.count(URL)), ([], 1 + (how == "refused")))  # the merge that was refused approved it too

    def test_a_yes_to_something_else_gives_no_go_to_a_pr_that_waits(self):
        for change, state, first in itertools.product(("pushed to", "new target", "cancelled"), ("gate", "question", "blocked"), (False, True)):
            with self.subTest(change=change, state=state, first=first):
                self.setUp()
                run, world = self.two(URL)
                read, base = self.tools.pr_state, {URL: "main"}
                self.tools.pr_state = lambda url, fresh=False: read(url) | {"baseRefName": base[url]}
                was = self.engine.store.read(MERGING)
                if not first:
                    run = self.stops_next(run, state)
                if change == "pushed to":
                    world["head"][URL] = "b2"
                elif change == "new target":
                    base[URL] = "release"
                else:
                    with contextlib.redirect_stdout(io.StringIO()), mock.patch.object(self.engine, "answer", side_effect=OSError("no answer")):
                        cancel(self.engine, self.cfg, URL)
                if first:
                    run = self.stops_next(run, state)
                self.assertFalse(self.offers(run))
                if change != "cancelled":
                    self.assertEqual((merge_heads(self.engine.store.files(run))[URL], self.engine.store.read(MERGING)), ("a1", was))
                with contextlib.redirect_stdout(io.StringIO()):
                    self.tick(CI_SETTLE)
                self.assertEqual((self.went_in, self.approved, self.saved()), ([], [URL], None))

    def test_a_yes_on_a_card_that_names_one_pr_leaves_the_go_of_another_that_waits(self):
        for change, state in itertools.product(("nothing", "pushed to", "new target", "cancelled", "no go"), ("gate", "question")):
            with self.subTest(change=change, state=state), mock.patch("workshop.basewatch.catch_up", return_value=None):  # or the second merge waits on the first
                self.setUp()
                run, world = self.two(URL)
                read, base = self.tools.pr_state, {URL: "main", WAITS: "main"}
                self.tools.pr_state = lambda url, fresh=False: read(url) | {"baseRefName": base[url]}
                for part, value in (("draft", False), ("state", "OPEN"), ("head", "a1"), ("ci", "SUCCESS")):
                    world[part][WAITS] = value
                if change == "no go":
                    self.engine.store.write(MERGING, {URL: self.saved() | {"no_go": True}})
                (self.engine.store.files(run) / MERGES).write_text(f"{URL}\n{WAITS}\n", encoding="utf-8")
                run = self.stops_next(run, "question")
                if state == "gate":  # it saves no commit itself
                    self.engine.answer(run, "Carry on.")
                    run = self.stops_next(self.engine.store.find(run.key), state)
                if change == "pushed to":
                    world["head"][URL] = "b2"
                elif change == "new target":
                    base[URL] = "release"
                was, approved = self.engine.store.read(MERGING), merge_heads(self.engine.store.files(run)).get(URL)
                self.assertEqual((listed_heads(self.engine, run), self.offers(run)), (("#10 at a1",), True))
                self.press(run, named=["#10 at a1"])
                self.assertEqual((self.went_in, self.engine.store.read(MERGING)), ([(WAITS, "a1")], was))
                self.assertEqual((approved, merge_heads(self.engine.store.files(run))[URL]), ("a1", "a1"))
                with contextlib.redirect_stdout(io.StringIO()):
                    if change == "cancelled":  # before the yes it answers the run, so no card is left
                        cancel(self.engine, self.cfg, URL)
                    self.tick(CI_SETTLE)
                self.assertEqual(self.went_in, [(WAITS, "a1")] + [(URL, "a1")] * (change == "nothing"))
                self.assertEqual(self.approved.count(URL), 1 + (change == "nothing"))

    def test_a_yes_that_leaves_a_pr_out_ends_no_merge_of_the_tick_for_its_stack(self):
        top = "https://github.com/o/r/pull/11"
        for named, ends in ((["#10 at a1"], False), (None, True)):  # with no names it's a go by hand
            with self.subTest(named):
                self.setUp()
                run, world = self.two(URL)
                for part, value in (("draft", False), ("state", "OPEN"), ("head", "a1"), ("ci", "SUCCESS")):
                    world[part][WAITS] = value
                (self.engine.store.files(run) / MERGES).write_text(f"{URL}\n{WAITS}\n", encoding="utf-8")
                run = self.stops_next(run, "question")
                self.engine.store.write(MERGING, self.engine.store.read(MERGING) | {top: {"tick": True, "run": "", "approved": "a1", "stack": {URL: "a1", top: "a1"}}})
                self.press(run, named=named)
                self.assertEqual(top not in self.engine.store.read(MERGING), ends)

    def test_a_go_by_hand_with_nothing_else_on_offer_renews_one_that_waits(self):
        run, _ = self.two(URL)
        self.engine.store.write(MERGING, {URL: self.saved() | {"no_go": True, "target": {"base": "old", "onto": "old", "below": []}}})
        self.press(self.stops_next(run, "question"))
        self.assertEqual((self.saved()["no_go"], self.saved()["target"]["onto"]), (False, "main"))

    def test_a_yes_on_a_card_never_renews_a_go_it_left_out_and_one_by_hand_does(self):
        """The card names PR 10 alone. Before the command runs, workshop or someone on GitHub merges that PR, or your first yes leaves it waiting."""
        for gone, card in itertools.product(("workshop", "GitHub", "waits"), (True, False)):
            with self.subTest(gone=gone, card=card), mock.patch("workshop.basewatch.catch_up", return_value=None):
                self.setUp()
                run, world = self.two(URL)
                read, base = self.tools.pr_state, {URL: "main", WAITS: "main"}
                self.tools.pr_state = lambda url, fresh=False: read(url) | {"baseRefName": base[url]}
                for part, value in (("draft", gone == "waits"), ("state", "OPEN"), ("head", "a1"), ("ci", "SUCCESS")):
                    world[part][WAITS] = value
                (self.engine.store.files(run) / MERGES).write_text(f"{URL}\n{WAITS}\n", encoding="utf-8")
                run = self.stops_next(run, "question")
                self.assertEqual(listed_heads(self.engine, run), ("#10 at a1",))
                base[URL], named = "release", ["#10 at a1"]
                if gone == "workshop":
                    self.engine.store.write(MERGED_PRS, {WAITS: "a1"})  # GitHub can say open for a while
                elif gone == "GitHub":
                    world["state"][WAITS] = "MERGED"
                else:
                    self.press(run, named=named)
                    base[WAITS] = "release"
                was = self.engine.store.read(MERGING)
                said = self.press(run, named=named if card else None)
                self.assertEqual(self.engine.store.read(MERGING) == was, card)
                self.assertEqual((self.saved()["target"]["onto"], f"{URL} keeps the go it had." in said), ("main", True) if card else ("release", False))
                self.assertEqual((self.went_in, self.approved.count(WAITS), listed_heads(self.engine, run)), ([], int(gone == "waits"), ()))

    def test_a_yes_that_names_no_pr_of_the_list_is_refused_and_changes_nothing(self):
        run, _ = self.two(URL)
        run = self.stops_next(run, "question")
        folder = self.engine.store.files(run)
        was = self.engine.store.read(MERGING), merge_heads(folder), self.engine.store.history()
        for named in ([], ["#10 at a1"], ["#9 at b2"], ["#9 at a1", "#10 at a1"]):
            with self.subTest(named), self.assertRaisesRegex(ToolError, "Open it again"):
                self.press(run, named=named)
            self.assertEqual((self.engine.store.read(MERGING), merge_heads(folder), self.engine.store.history()), was)

    def test_a_yes_never_merges_a_listed_pr_the_card_left_out(self):
        self.tools.merge = lambda url, admin, sha: self.went_in.append(url)
        self.went_in = []
        run = self.listing(URL, WAITS)
        path = self.engine.store.files(run) / MERGE_HEADS
        path.write_text(json.dumps({URL: "a1", WAITS: "a1", "held": {URL: "it failed"}}), encoding="utf-8")  # as the agent can write it
        self.assertEqual(listed_heads(self.engine, run), ("#10 at a1",))
        self.press(run, named=["#10 at a1"])
        self.assertEqual(self.went_in, [WAITS])

    def test_asking_by_name_never_hides_what_the_run_waits_on(self):
        for state in ("gate", "question", "blocked"):
            with self.subTest(state):
                self.setUp()
                run, world = self.two(URL)
                run = self.stops_next(run, state)
                reason = run.reason
                world["head"][URL] = "b2"
                with contextlib.redirect_stdout(io.StringIO()):
                    self.tick(CI_SETTLE)
                run = self.engine.store.find(run.key)
                self.assertEqual((run.stands, run.reason), ("wait", reason) if state == "gate" else ("working", ""))
                self.assertIn("changed since you approved it", self.engine.store.read(DROPPED)[URL]["why"])
                self.assertEqual([url for url, _ in self.held()], [URL])
                if state == "gate":
                    with self.assertRaisesRegex(KeyError, f"isn't waiting for an answer.*Not merged: {URL}: .*changed since you approved it"):
                        self.press(run)
                    self.assertEqual(self.engine.store.find(run.key).reason, reason)
                else:
                    self.assertIn("changed since you approved it", (self.engine.store.files(run) / "answers.md").read_text(encoding="utf-8"))

    def test_a_go_that_fails_is_spent_and_asked_about_by_name(self):
        run = self.listing()
        with mock.patch.object(self.tools, "merge", side_effect=ToolError(ERROR)), mock.patch.object(self.engine, "answer", side_effect=OSError), self.assertRaises(OSError):
            self.press(run)
        self.press(run)
        self.assertEqual((self.merged, self.answers), ([], []))
        self.assertIn(f"#9 wasn't merged ({ERROR}), now at a1.", self.engine.store.find(run.key).reason)
        self.press(run)
        self.assertEqual((self.merged, self.answers), (["a1"], [TOLD]))

    def test_a_run_owed_its_answer_gets_that_alone_with_the_saved_reasons(self):
        random_ = random.Random(1527)
        for case in range(30):
            with self.subTest(case=case):
                self.setUp()
                urls, fate, _, calls = self.several(random_, ("lands", "502", "refused"))
                run = self.listing(*urls)
                del self.engine.answer
                run = self.asks(run, UNRELATED.partition("\n\n")[0])
                with mock.patch.object(self.engine, "answer", side_effect=OSError("no answer")), self.assertRaises(OSError):
                    self.press(run)
                was = list(calls), self.held()
                said = self.press(self.engine.store.find(run.key), person=random_.choice((True, False)))
                run = self.engine.store.find(run.key)
                self.assertEqual(((calls, self.held()), run.stands, self.left(run)), (was, "working", []))
                self.assertEqual(said.partition("\n")[0], f"Approved and merged: {', '.join(url for url in urls if fate[url] != 'refused') or 'none'}.")
                self.assertEqual([url for url in urls if f"{url}: {ERROR}" in said], [url for url in urls if fate[url] == "refused"])
                self.assertIn(said, (self.engine.store.files(run) / "answers.md").read_text(encoding="utf-8"))

    def test_a_run_owed_its_answer_hears_of_a_merge_since_and_takes_no_yes_with_wrong_names(self):
        run = self.listing()
        del self.engine.answer
        run = self.asks(run, UNRELATED.partition("\n\n")[0])
        with mock.patch.object(self.tools, "merge", side_effect=ToolError(ERROR)), mock.patch.object(self.engine, "answer", side_effect=OSError), self.assertRaises(OSError):
            self.press(run)
        self.tools.pr["state"] = "MERGED"
        run = self.engine.store.find(run.key)
        for named in ([], ["#9 at a1"]):
            with self.subTest(named), self.assertRaisesRegex(ToolError, "Open it again"):
                self.press(run, named=named)
        self.assertEqual((self.engine.store.find(run.key).stands, self.press(run), self.merged), ("wait", TOLD, []))

    def test_a_yes_to_the_newest_question_wins_over_an_earlier_go(self):
        """PR 9 waits on a go from an earlier question. You give PR 10 its go on the newest card, or both by hand, and one of them gets a push."""
        for pushed, named, later in itertools.product((URL, WAITS), (["#10 at a1"], None), (False, True)):
            with self.subTest(pushed=pushed, named=named, later=later), mock.patch("workshop.basewatch.catch_up", return_value=None), contextlib.redirect_stdout(io.StringIO()):
                self.setUp()
                run, world = self.two(URL)
                for part, value in (("draft", True), ("state", "OPEN"), ("head", "a1"), ("ci", "SUCCESS")):
                    world[part][WAITS] = value
                (self.engine.store.files(run) / MERGES).write_text(f"{URL}\n{WAITS}\n", encoding="utf-8")
                run = self.stops_next(run, "question")
                self.assertEqual(merge_heads(self.engine.store.files(run))["go"], "earlier")
                self.press(run, named=named)
                if later:  # it asks once more, and a second yes to the old card gives nothing
                    self.engine.answer(self.engine.store.find(run.key), "Carry on.")
                    run = self.stops_next(self.engine.store.find(run.key), "question")
                    self.press(run, named=["#10 at a1"])
                world["head"][pushed] = "b2"
                self.tick(CI_SETTLE)
                run, asks = self.engine.store.find(run.key), f"Approve and merge #{pushed.rsplit('/', 1)[-1]} at b2?"
                self.assertEqual((run.stands, asks in run.reason), ("working", False) if later else ("wait", True))
                self.assertNotIn((pushed, "b2"), self.went_in)

    def test_the_question_about_a_pr_whose_go_has_ended_says_why(self):
        for how, says, head in (("cancelled", "#9 wasn't merged (you cancelled the merge), now at a1.", "a1"), ("pushed to", "#9 changed since you approved it, now at b2.", "b2")):
            with self.subTest(how), mock.patch("workshop.basewatch.catch_up", return_value=None):  # or the second merge waits on the first
                self.setUp()
                run, world = self.two(URL, WAITS)
                self.ends(how, world)
                world["head"][URL], world["ci"][WAITS] = head, "SUCCESS"
                self.press(run)
                self.tick(CI_SETTLE)
                run = self.engine.store.find(run.key)
                self.assertEqual((self.went_in, run.stands), ([(WAITS, "a1")], "wait"))
                self.assertIn(says, run.reason)
                self.press(run)
                self.tick(CI_SETTLE)
                self.assertEqual(self.went_in[1:], [(URL, head)])

    def test_a_go_that_ends_as_workshop_is_cut_short_takes_its_commit_with_it(self):
        for ci, target, fault in (("FAILURE", "workshop.merging.leave_notice", KeyboardInterrupt), ("SUCCESS", "workshop.merging.merge_listed", OSError)):
            with self.subTest(target):
                self.setUp()
                run, world = self.two(URL)
                world["ci"][URL] = ci
                with mock.patch(target, side_effect=fault), contextlib.suppress(KeyboardInterrupt):
                    self.tick(CI_SETTLE)
                self.assertEqual((self.saved(), URL in merge_heads(self.engine.store.files(run))), (None, False))

    def test_a_go_that_ends_on_a_list_of_the_wrong_shape_still_ends(self):
        run, world = self.two(URL)
        folder = self.engine.store.files(run)
        (folder / MERGE_HEADS).write_text('{"held": 5}', encoding="utf-8")
        self.assertIsNotNone(end_go(self.engine.store, URL, "you cancelled the merge"))
        self.assertIsNone(self.saved())
        self.assertEqual(merge_heads(folder), {"held": {URL: "you cancelled the merge"}})

    def test_a_list_of_the_wrong_shape_still_lets_the_run_stop(self):
        for heads in ('{"held": 5, "moved": [1]}', "[]", "{", '{"held": {"a": 1}, "a": {}}'):
            with self.subTest(heads):
                self.setUp()
                run = self.listing()
                (self.engine.store.files(run) / MERGE_HEADS).write_text(heads, encoding="utf-8")
                self.stops_next(run, "blocked")

    def test_a_later_question_offers_no_settled_list_and_keeps_one_that_waits(self):
        run, self.broken = self.listing(), 1
        with mock.patch.object(self.tools, "merge", side_effect=ToolError(ERROR)), self.assertRaises(OSError):
            self.press(run)
        self.tools.pr["isDraft"] = True
        self.press(run)  # which asks about it by name
        self.press(run)  # a new go, which waits on the checks
        self.engine._record_heads(run)
        self.assertEqual((self.left(run), bool(self.saved())), (LISTS, True))
        self.broken = 1
        self.tick(CI_SETTLE)
        self.assertEqual(self.left(run), LISTS)
        self.engine._record_heads(run)
        self.assertEqual((self.merged, self.left(run)), (["a1"], []))

    def test_a_moved_pr_is_told_once_when_the_run_is_over_unless_it_has_merged(self):
        moved, waits = "https://github.com/o/r/pull/10", URL
        for other, ends in itertools.product(("OPEN", "MERGED"), ("OPEN", "MERGED", "CLOSED")):
            with self.subTest(moved=other, waits=ends):
                self.setUp()
                state, draft = {moved: "OPEN", waits: "OPEN"}, {moved: False, waits: True}
                self.tools.pr_state = lambda url, fresh=False: {"state": state[url], "isDraft": draft[url], "baseRefName": "main", "reviewDecision": ""}
                self.tools.checks = lambda url: ("b2" if url == moved else "a1", [check("ci", "SUCCESS")])
                self.tools.mark_ready = lambda work, url: draft.update({url: False})
                self.tools.mark_draft = lambda work, url: draft.update({url: True})
                run = self.listing(moved, waits)
                self.press(run)
                run = self.engine.store.find(run.key)
                run.left_as = "dropped"
                self.engine.save(run)
                state.update({moved: other, waits: ends})
                self.tools.notes = []
                self.tick(CI_SETTLE)
                self.tick()
                unmerged = sorted(url for url in state if state[url] != "MERGED")
                self.assertEqual((sorted(url for url, _ in self.held()), sorted(self.engine.store.read(DROPPED)), len(self.tools.notes)), (unmerged, unmerged, len(unmerged)))

    def several(self, random_, fates):
        urls = [f"https://github.com/o/r/pull/{n}" for n in range(9, 9 + random_.randint(1, 3))]
        fate = {url: random_.choice(fates) for url in urls}
        draft = {url: fate[url] in ("waits", "cancel", "give_up", "drop") for url in urls}
        state, ci, calls = dict.fromkeys(urls, "OPEN"), {url: [check("ci", "SUCCESS")] for url in urls}, []
        mock.patch("workshop.basewatch.catch_up", return_value=None).start()  # or one merge has the next wait
        self.addCleanup(mock.patch.stopall)
        self.tools.pr_state = lambda url, fresh=False: {"state": state[url], "isDraft": draft[url], "baseRefName": "main", "reviewDecision": ""}
        self.tools.checks = lambda url: ("b2" if fate[url] == "moved" else "a1", ci[url])
        self.tools.mark_ready = lambda work, url: draft.update({url: False})
        self.tools.mark_draft = lambda work, url: draft.update({url: True})

        def land(url, admin, sha):
            calls.append(url)
            if fate[url] != "refused":
                state[url] = "MERGED"
            if fate[url] in ("refused", "502"):
                raise ToolError(ERROR)

        self.tools.merge = land
        return urls, fate, ci, calls

    def test_a_second_run_after_a_failed_answer_merges_nothing_twice(self):
        random_ = random.Random(1527)
        for case in range(30):
            with self.subTest(case=case):
                self.setUp()
                urls, fate, _, calls = self.several(random_, ("lands", "502", "refused"))
                run = self.listing(*urls)
                self.broken, presses = random_.randint(1, 3), 0
                while not self.answers:
                    presses += 1
                    self.assertLess(presses, 12)
                    with contextlib.suppress(OSError):
                        self.press(run)
                gone_in = [url for url in urls if fate[url] != "refused"]
                self.assertEqual([calls.count(url) for url in gone_in], [1] * len(gone_in))
                self.assertTrue(self.answers[0].startswith(f"Approved and merged: {', '.join(gone_in) or 'none'}."), self.answers)

    def test_each_pr_told_as_not_merged_has_one_event(self):
        random_ = random.Random(1527)
        for case in range(60):
            with self.subTest(case=case):
                self.setUp()
                urls, fate, ci, _ = self.several(random_, ("lands", "refused", "moved", "waits", "cancel", "give_up", "drop"))
                run = self.listing(*urls)
                self.broken = random_.randint(0, 1)
                with contextlib.suppress(OSError):
                    self.press(run)
                    if not self.answers and (self.engine.store.files(run) / "ask.md").exists():
                        self.press(run, person=False)  # asked again about a moved head, which ends it now
                for url in random_.sample(urls, len(urls)):
                    if url not in self.engine.store.read(MERGING):
                        continue
                    if fate[url] == "cancel":
                        cancel(self.engine, self.cfg, url)
                    elif fate[url] == "drop":
                        drop_merge(self.engine.store, url, "its run went back to work", "repo", "9")
                    elif fate[url] == "give_up":
                        ci[url] = [check("ci", "FAILURE")]
                self.tick(CI_SETTLE)
                self.tick()
                if not self.answers:  # its answer failed, or it waits on a moved head
                    self.broken = 0
                    self.press(run, person=False)
                unmerged = sorted(url for url in urls if fate[url] not in ("lands", "waits"))
                self.assertEqual(sorted(url for url, _ in self.held()), unmerged, fate)
                told = self.answers[-1].partition("Not merged: ")[2]
                self.assertEqual(sorted(url for url in urls if f"{url}: " in told), unmerged, fate)


if __name__ == "__main__":
    unittest.main()

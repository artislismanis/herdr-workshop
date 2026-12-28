"""The holds that the tick and the Principal share, each on both routes: features/land.md."""

import isolation  # noqa: F401
import contextlib
import copy
import io
import json
import random
import subprocess
import time
import unittest
from unittest import mock

import test_land
from cli_patch import cli_patch
from fakes import old_order, to_draft
from test_land import GREEN, RUNNING, URL
from workshop import profiles
from workshop.boardview import Standing
from workshop.engine_base import CANCELLED, CI_SETTLE, DROPPED, MERGES, MERGING, listed_prs, one_spelling
from workshop.features import asks
from workshop.launch import repo_of
from workshop.merging import CANCEL_SAID, Updating, cancel, finish_merges, hold, merge, refused_to, saved_landing
from workshop.shell import ToolError

LOWER = "https://github.com/o/r/pull/8"
HOLDS = ("gate", "question", "cancel", "security")
SECURITY = "its security step was passed by hand"
GATE = {"name": "delivery", "steps": [{"id": "approve", "kind": "gate"}]}


class Fixture(test_land.Lands):
    """test_land's finished run and its green draft, with none of its tests."""


for _name in dir(test_land.Lands):
    if _name.startswith("test_"):
        setattr(Fixture, _name, None)


class Holds(Fixture):
    def gate(self, text, key="DE-7", **fields):
        return self.other(key, pr="", stands="wait", reason=text, pipeline=GATE, step=0, **fields)

    def question(self, holds_up="repo/DE-1"):
        card = {"ask": "Is it safe?", "why_now": ["It is new."], "options": [[1, "Yes"], [2, "No"]], "picked": 1, "why": "", "holds_up": holds_up}
        self.engine.store.write(asks.STATE, {"rows": {"lead|1|now": {"number": 1, "since": "2026-11-01T10:00:00Z", "card": card}}, "next": 2})

    def passed_security(self):
        self.engine.store.event(self.run_, "overridden", step="security", note="")  # as saved before the log said who passed it

    def put(self, kind):
        {"gate": lambda: self.gate("Is DE-1 safe to merge?"), "question": self.question, "cancel": lambda: self.engine.store.write(CANCELLED, {URL: CANCEL_SAID}), "security": self.passed_security}[kind]()

    def principal(self, url=URL):
        self.engine.person = False
        return merge(self.engine, self.cfg(), url)

    def person(self):
        self.engine.person = True
        said = merge(self.engine, self.cfg(), URL)
        self.engine.person = False
        if URL in self.engine.store.read(MERGING):
            self.waited()
        return said

    def ticked(self):
        self.engine.person = False
        return self.tick()

    def tick_says(self):
        self.assertEqual(self.ticked(), [])
        [line] = self.status()
        return line.removeprefix("unmerged repo/DE-1 ")

    def ready(self):
        self.tools.pr.update(isDraft=False)

    def saved(self):
        return sorted((path, path.read_bytes()) for path in self.engine.store.root.rglob("*") if path.is_file())


class Both(Holds):
    def test_each_hold_stops_the_tick_and_the_principal_with_the_same_reason(self):
        for kind in HOLDS:
            with self.subTest(kind):
                self.doCleanups()
                self.setUp()
                self.put(kind)
                why = self.tick_says()
                with self.assertRaises(ToolError) as refused:
                    self.principal()
                self.assertEqual(str(refused.exception), f"{URL} isn't merged: {why}.")
                self.assertEqual((self.merged, self.tools.pr["isDraft"], self.engine.store.read(MERGING)), ([], True, {}))

    def test_no_hold_stops_your_own_merge(self):
        for kind in HOLDS:
            with self.subTest(kind):
                self.doCleanups()
                self.setUp()
                self.put(kind)
                self.person()
                self.assertEqual(self.merged, [(URL, "a1")])

    def test_no_hold_stops_your_own_merge_listed(self):
        for kind in HOLDS:
            with self.subTest(kind):
                self.doCleanups()
                self.setUp()
                self.ready()
                self.put(kind)
                self.engine.person, self.tools.approve = True, mock.Mock()
                self.give_listed(self.listed("a1"))
                self.assertEqual(self.merged, [(URL, "a1")])

    def test_refused_to_gives_the_principal_the_reason_and_you_none_and_writes_nothing(self):
        for kind in HOLDS:
            with self.subTest(kind):
                self.doCleanups()
                self.setUp()
                self.put(kind)
                saved = self.saved()
                said = refused_to(self.engine, self.cfg(), URL, person=False)
                self.assertEqual((refused_to(self.engine, self.cfg(), URL, person=True), self.saved()), ("", saved))
                with self.assertRaises(ToolError) as refused:
                    self.principal()
                self.assertEqual(said, str(refused.exception))

    def test_a_stop_holds_the_tick_and_not_the_principal(self):
        self.ready()
        self.engine.store.write("landing.json", {URL: {"head": "", "ready": "a1"}})
        self.other("DE-7", pr="", stands="stop", reason="DE-1 broke it")
        self.assertIn("an open decision names it", self.tick_says())
        self.principal()
        self.assertEqual(self.merged, [(URL, "a1")])

    def test_a_security_step_that_send_to_went_past_counts_as_passed_by_hand(self):
        shipped = profiles.build("M-medium", profiles.shipped()["M-medium"])
        for pipeline, at, to, held in ((shipped, "ai-review", "pr-text", True), (shipped, "qa", "open-pr", False), (old_order(shipped), "ai-review", "open-pr", True)):
            with self.subTest(at=at, to=to):
                self.doCleanups()
                self.setUp()
                self.ready()
                self.change(pr="", pipeline=copy.deepcopy(pipeline), stands="stop", phase="")
                self.change(step=self.run_.index_of(at))
                with mock.patch.object(self.engine, "advance", lambda run: run):
                    self.run_ = self.engine.send_to(self.run_, to, "Go on")
                self.change(pr=URL, stands="finished", pushed="a1", opened=False, step=len(self.run_.pipeline["steps"]))
                with self.assertRaisesRegex(ToolError, SECURITY) if held else contextlib.nullcontext():
                    self.principal()
                self.assertEqual(self.merged, [] if held else [(URL, "a1")])

    def restart(self, repo="repo"):
        self.tools.closes = lambda url: {"DE-1": self.labels}
        self.run_ = self.engine.start(repo, "DE-1", self.root, "main", old_order(to_draft()), self.source, restart=True)
        self.assertEqual(self.run_.pr, "")

    def saved_under_an_earlier_name(self):
        self.engine.store.path("repo", "DE-1").unlink()
        self.change(repo="older")
        self.passed_security()

    def opens_another_pr(self):
        self.tools.closes = lambda url: {"DE-1": self.labels}
        self.passed_security()
        self.change(pr=LOWER)

    def test_security_passed_by_hand_holds_after_a_restart_a_rename_of_the_repo_or_a_new_pr(self):
        for name, put in (
            ("restart", lambda: (self.passed_security(), self.restart())),
            ("rename", self.saved_under_an_earlier_name),
            ("restart, then rename", lambda: (self.saved_under_an_earlier_name(), self.restart("older"))),
            ("a new PR on the branch", self.opens_another_pr),
        ):
            with self.subTest(name):
                self.doCleanups()
                self.setUp()
                self.ready()
                self.tools.branches = {URL: self.run_.branch}
                put()
                self.assertIn(SECURITY, refused_to(self.engine, self.cfg(), URL, person=False))
                self.assertIn(SECURITY, hold(self.engine, self.cfg(), URL, "a1")[1])
                with self.assertRaisesRegex(ToolError, SECURITY):
                    self.principal()
                self.assertEqual(self.merged, [])
                self.person()
                self.assertEqual(self.merged, [(URL, "a1")])

    def test_a_restarted_run_holds_no_pr_from_another_branch_or_a_fork(self):
        for branch in ("mine", ""):  # nothing for a fork
            with self.subTest(branch):
                self.doCleanups()
                self.setUp()
                self.ready()
                self.passed_security()
                self.tools.branches = {URL: branch}
                self.restart()
                self.principal()
                self.assertEqual(self.merged, [(URL, "a1")])

    def test_a_run_under_another_name_counts_by_the_origin_of_its_checkout(self):
        for origin, held in (("https://github.com/O/r.git", True), ("https://github.com/o/other.git", False), ("", True)):  # one that can't be read holds
            with self.subTest(origin):
                self.doCleanups()
                self.setUp()
                self.ready()
                checkout = self.root / "older"
                subprocess.run(["git", "init", "-q", checkout], check=True)
                if origin:
                    subprocess.run(["git", "-C", checkout, "remote", "add", "origin", origin], check=True)
                self.other("DE-1", repo="older", repo_path=str(checkout), pr="")
                self.engine.store.note("older", "DE-1", "overridden", step="security", note="")
                self.tools.head_branch = mock.Mock(return_value=self.run_.branch)
                with self.assertRaisesRegex(ToolError, SECURITY) if held else contextlib.nullcontext():
                    self.principal()
                self.assertEqual((self.merged, self.tools.head_branch.called), ([], True) if held else ([(URL, "a1")], False))

    def test_the_branch_is_read_only_where_a_run_of_this_repo_was_passed_by_hand_and_no_link_holds(self):
        self.ready()
        self.tools.head_branch = mock.Mock(side_effect=AssertionError("asked GitHub"))
        self.assertEqual(refused_to(self.engine, self.cfg(), URL, person=False), "")
        self.passed_security()
        self.assertIn(SECURITY, refused_to(self.engine, self.cfg(), URL, person=False))
        self.tools.head_branch.assert_not_called()

    def test_a_branch_that_cannot_be_read_merges_nothing_on_either_route(self):
        self.ready()
        self.other("DE-7", pr=LOWER)
        self.engine.store.note("repo", "DE-7", "overridden", step="security", note="")
        self.tools.head_branch = mock.Mock(side_effect=ToolError("HTTP 502"))
        self.assertEqual(self.ticked(), [])
        with self.assertRaisesRegex(ToolError, "HTTP 502"):
            self.principal()
        self.assertEqual(self.merged, [])

    def test_the_board_lists_a_pr_held_over_security_under_needs_you(self):
        self.passed_security()
        self.tick_says()
        landing = saved_landing(self.engine.store, self.cfg())
        standing = Standing.of(self.engine.store, self.engine.reviewable, time.time(), 24, landing)
        self.assertEqual([row.group for row in standing.rows if row.url == URL], ["Needs you"])

    def test_a_go_of_the_principal_lifts_no_cancel(self):
        self.put("cancel")
        self.ready()
        with self.assertRaises(ToolError):
            self.principal()
        self.tools.approve = mock.Mock()
        self.give_listed(self.listed("a1"))
        self.assertEqual((self.engine.store.read(CANCELLED), self.merged), ({URL: CANCEL_SAID}, []))

    def test_the_gate_of_the_run_that_lists_the_pr_does_not_hold_its_merge_listed(self):
        self.ready()
        listing = self.gate(f"Merge {URL}?", key="DE-5")
        folder = self.engine.store.files(listing)
        (folder / MERGES).write_text(f"{URL}\n", encoding="utf-8")
        (folder / "merge-heads.json").write_text(json.dumps({URL: "a1"}), encoding="utf-8")
        with self.assertRaisesRegex(ToolError, "an open decision names it"):
            self.principal()
        self.give_listed(listing)
        self.assertEqual(self.merged, [(URL, "a1")])

    def test_a_pr_no_run_opened_is_held_by_its_url_its_number_or_a_work_item_it_closes(self):
        self.ready()
        self.change(pr="")
        self.tools.closes = lambda url: {"5": ["size-s", "risk-low"]}
        for named in (URL, "#9", "#5", "repo/5"):
            with self.subTest(named):
                self.question(named)
                self.assertEqual(hold(self.engine, self.cfg(), URL, "a1"), ("held", "an open decision names it: Is it safe?"))
                with self.assertRaisesRegex(ToolError, "an open decision names it"):
                    self.principal()
        self.question("5 things")
        self.principal()
        self.assertEqual(self.merged, [(URL, "a1")])

    def test_decide_by_the_principal_merges_nothing_and_says_to_press_m(self):
        for kind in HOLDS:
            with self.subTest(kind):
                self.doCleanups()
                self.setUp()
                self.put(kind)
                self.engine.person = False
                one = asks.Found("pr|x", "merge", "Merge #9?", url=URL, head="a1", number=1)
                with contextlib.redirect_stdout(io.StringIO()) as said:
                    self.assertEqual(asks.send_merge(self.engine, self.cfg(), one, "Merge it"), 0)
                self.assertRegex(said.getvalue(), r"Only you can merge this: .+ Press M on it on the board\.")
                self.assertEqual(self.merged, [])


class TwoActors(Holds):
    def waiting_go(self):
        """A merge of the Principal that left draft and waits for the checks that started."""
        self.tools.mark_ready = lambda work, url: (self.tools.pr.update(isDraft=False), setattr(self.tools, "ci", RUNNING))
        self.assertIsInstance(self.principal(), Updating)

    def look(self):
        self.now += CI_SETTLE
        finish_merges(self.engine, self.cfg())

    def test_a_question_that_opens_as_the_merge_goes_in_stops_it(self):
        self.ready()
        self.tools.cool = self.question  # read as close to the merge call as a go gets
        with self.assertRaisesRegex(ToolError, "an open decision names it"):
            self.principal()
        self.assertEqual(self.merged, [])

    def test_a_saved_merge_of_the_principal_waits_out_a_hold_and_then_goes_in(self):
        for kind in ("gate", "question"):
            with self.subTest(kind):
                self.doCleanups()
                self.setUp()
                self.waiting_go()
                self.put(kind)
                self.look()
                self.assertTrue(self.engine.store.read(MERGING)[URL]["aside"], "it gives up its turn")
                self.tools.ci = GREEN
                self.look()
                self.assertEqual((self.merged, list(self.engine.store.read(MERGING)), self.engine.store.read(DROPPED)), ([], [URL], {}))
                if kind == "gate":
                    self.engine.store.path("repo", "DE-7").unlink()
                else:
                    self.engine.store.write(asks.STATE, {})
                self.look()
                self.assertEqual((self.merged, self.engine.store.read(MERGING)), ([(URL, "a1")], {}))

    def test_your_go_that_met_a_conflict_fix_ends_where_security_was_passed_by_hand(self):
        self.ready()
        self.passed_security()
        entry = {"approved": "a0", "from": "a1", "base": "b1", "branch": "main", "checks": ["ci"], "since": self.now, "rounds": 0, "run": "", "ready": True, "fixing": "conflict-9", "fixed": "a1"}
        self.engine.store.write(MERGING, {URL: entry})
        self.engine.person = False
        self.look()
        why = self.engine.store.read(DROPPED)[URL]["why"]
        self.assertEqual((self.engine.store.read(MERGING), self.merged), ({}, []))
        self.assertIn(SECURITY, why)
        self.assertIn("Press M", why)


class AfterAConflictFix(Holds):
    """Your saved go doesn't cover a conflict fix. A new go for the head that has the fix does, so no shared hold stops it."""

    def test_a_new_go_covers_the_fix_only_where_it_is_for_that_head(self):
        for route in ("merge", "merge-listed"):
            for named, merges in (("a1", True), ("a0", False)):
                with self.subTest(route=route, named=named):
                    self.doCleanups()
                    self.setUp()
                    self.ready()
                    self.question()
                    self.tools.ci, self.tools.approve = RUNNING, mock.Mock()
                    self.engine.store.write(MERGING, {URL: {"approved": "a0", "from": "a1", "base": "b1", "branch": "main", "checks": ["ci"], "since": self.now, "rounds": 0, "run": "", "ready": True, "fixing": "conflict-9", "fixed": "a1"}})
                    self.engine.person = True
                    if route == "merge":
                        self.assertIsInstance(merge(self.engine, self.cfg(), URL, named), Updating)
                    else:
                        self.give_listed(self.listed(named))
                    self.engine.person, self.tools.ci = False, GREEN
                    self.waited()
                    self.assertEqual(self.merged, [(URL, "a1")] if merges else [])


class SaysWhy(Holds):
    """A saved merge that waits on a hold says so in `workshop status` and on the board."""

    def saved_go(self, **fields):
        self.ready()
        entry = {"approved": "a1", "from": "a1", "base": "b1", "branch": "main", "checks": ["ci"], "since": self.now, "rounds": 0, "run": "", "ready": True}
        self.engine.store.write(MERGING, {URL: entry | fields})

    def look(self):
        self.engine.person = False
        self.now += CI_SETTLE
        finish_merges(self.engine, self.cfg())
        self.tick()
        standing = Standing.of(self.engine.store, self.engine.reviewable, self.now, 24, saved_landing(self.engine.store, self.cfg()))
        [row] = [row for row in standing.rows if row.url == URL]
        return self.status(), row.group, row.why

    def test_a_held_merge_gives_its_reason_until_the_hold_clears(self):
        why = "an open decision names it: Is it safe?"
        for whose, fields in (("the Principal's", {"no_go": True}), ("yours after a conflict fix", {"fixing": "conflict-9", "fixed": "a1"})):
            with self.subTest(whose):
                self.doCleanups()
                self.setUp()
                self.saved_go(**fields)
                self.question()
                self.tools.ci = RUNNING
                self.assertEqual(self.look(), ([f"unmerged repo/DE-1 {why}"], "Merging by itself", why))
                self.engine.store.write(asks.STATE, {})
                self.assertEqual(self.look(), ([], "Merging by itself", "its checks haven't finished"))
                self.assertEqual(self.merged, [])

    def test_a_merge_of_the_principal_held_over_security_is_under_needs_you(self):
        self.saved_go(no_go=True)
        self.passed_security()
        [line], group, _ = self.look()
        self.assertIn(SECURITY, line)
        self.assertEqual((group, self.merged), ("Needs you", []))

    def test_a_comment_the_watch_has_not_heard_is_given_as_the_reason_too(self):
        self.saved_go(no_go=True)
        cfg = self.cfg()
        cfg["repos"]["repo"]["watch"] = True
        with mock.patch.object(self, "cfg", lambda **how: cfg), mock.patch("workshop.merging.unheard_on", return_value="the watch has yet to look at a comment on it"):
            self.assertEqual(self.look()[2], "the watch has yet to look at a comment on it")
        self.assertEqual(self.merged, [])


class Spellings(Holds):
    """GitHub takes a PR link in several spellings, and each one meets the same holds."""

    LINKS = (URL, "https://www.github.com/o/r/pull/9", "https://GitHub.com/O/R/pull/9", "https://github.com/o/r/pull/09", f"{URL}/")

    def held_by(self, kind, link):
        {
            "cancel": lambda: self.engine.store.write(CANCELLED, {link: CANCEL_SAID}),
            "security": self.passed_security,
            "gate on the work item": lambda: self.gate("Is DE-1 safe?"),
            "gate on the link": lambda: self.gate(f"Is {link} safe?"),
            "question on the link": lambda: self.question(link),
            "question on the number": lambda: self.question("#9"),
        }[kind]()

    def test_each_spelling_meets_each_hold(self):
        for kind, said in (("cancel", CANCEL_SAID), ("security", SECURITY), *((named, "an open decision names it") for named in ("gate on the work item", "gate on the link", "question on the link", "question on the number"))):
            for held in self.LINKS:
                for link in self.LINKS:
                    with self.subTest(kind=kind, held=held, merged=link):
                        self.doCleanups()
                        self.setUp()
                        self.ready()
                        self.tools.closes = lambda url: {"5": ["size-s", "risk-low"]}  # another work item, so only the run gives DE-1
                        self.held_by(kind, held)
                        with self.assertRaisesRegex(ToolError, said):
                            self.principal(link)
                        self.assertEqual(self.merged, [])

    def test_another_pr_of_the_repo_is_not_held(self):
        self.ready()
        for named in (f"{URL}0", "https://github.com/o/r/pull/19", "https://github.com/foo/r/pull/9", "#90"):
            self.question(named)
            self.engine.store.write(CANCELLED, {f"{URL}0": CANCEL_SAID})
            self.assertEqual(refused_to(self.engine, self.cfg(), URL, person=False), "", named)

    def test_a_listed_link_in_another_spelling_meets_a_cancel(self):
        self.ready()
        self.put("cancel")
        self.engine.person, link = False, "https://github.com/o/r/pull/09"
        self.tools.closes = lambda url: {"5": ["size-s", "risk-low"]}
        listing = self.listed("a1")
        folder = self.engine.store.files(listing)
        (folder / MERGES).write_text(f"{link}\n", encoding="utf-8")
        self.engine._record_heads(listing)
        self.give_listed(listing)
        self.assertEqual((self.merged, self.engine.store.read(CANCELLED)), ([], {URL: CANCEL_SAID}))

    def test_your_new_go_lifts_a_cancel_saved_under_another_spelling(self):
        for link in self.LINKS:
            with self.subTest(link):
                self.doCleanups()
                self.setUp()
                other = "https://github.com/o/r/pull/8"
                self.engine.store.write(CANCELLED, {link: CANCEL_SAID, other: CANCEL_SAID})
                self.engine.person = True
                merge(self.engine, self.cfg(), URL)  # a draft, so the go is saved
                self.assertEqual(self.engine.store.read(CANCELLED), {other: CANCEL_SAID})


class OneSpelling(Holds):
    """Each place where a PR link comes in puts it in one spelling, so what is saved and compared by link holds it."""

    LINKS = (*Spellings.LINKS, "https://me@github.com/o/r/pull/9", "https://github.com:443/o/r/pull/009", "https://api.github.com/o/r/pull/9")

    def each(self):
        for link in self.LINKS:
            with self.subTest(link):
                self.doCleanups()
                self.setUp()
                self.tools.closes = lambda url: {"5": ["size-s", "risk-low"]}
                yield link

    def test_merge_saves_your_go_under_one_link(self):
        for link in self.each():
            self.engine.person = True
            self.assertIsInstance(merge(self.engine, self.cfg(), link), Updating)
            self.assertEqual(list(self.engine.store.read(MERGING)), [URL])

    def test_merge_stops_at_an_order_to_merge_in(self):
        for link in self.each():
            self.ready()
            self.change(merge_after="the release is out.")
            with self.assertRaisesRegex(ToolError, "merges only after"):
                self.principal(link)
            self.assertEqual(self.merged, [])

    def test_cancel_ends_the_saved_merge(self):
        for link in self.each():
            self.engine.store.write(MERGING, {URL: {"approved": "a1", "from": "a1", "run": ""}})
            self.assertEqual(cancel(self.engine, self.cfg(), link), f"Cancelled the merge of {URL}.")
            self.assertEqual((self.engine.store.read(MERGING), self.engine.store.read(CANCELLED)), ({}, {URL: CANCEL_SAID}))

    def test_the_check_of_a_refusal_reads_an_order_to_merge_in(self):
        for link in self.each():
            self.ready()
            self.change(merge_after="the release is out.")
            self.assertIn("merges only after", refused_to(self.engine, self.cfg(), link, person=False))

    def test_the_holds_of_the_tick_find_the_delivery_and_a_run_at_work(self):
        for link in self.each():
            self.assertEqual(hold(self.engine, self.cfg(), link, "a1"), ("", ""))
            self.other("DE-7", stands="working")
            self.assertEqual(hold(self.engine, self.cfg(), link, "a1"), ("held", "DE-7 isn't finished with it"))

    def test_a_listed_pr_merges_at_the_head_it_was_listed_at(self):
        for link in self.each():
            self.ready()
            self.engine.person, self.tools.approve = True, mock.Mock()
            listing = self.listed("")
            folder = self.engine.store.files(listing)
            (folder / MERGES).write_text(f"- {link}\n- {URL}\n", encoding="utf-8")
            self.assertEqual(listed_prs(folder, self.engine.store.all()), [URL])
            self.engine._record_heads(listing)
            self.give_listed(listing)
            self.assertEqual(self.merged, [(URL, "a1")])

    def test_owner_and_repo_take_their_case_from_the_run_on_the_pr(self):
        self.change(pr="https://github.com/O/r/pull/9")
        runs = self.engine.store.all()
        self.assertEqual({one_spelling(link, runs) for link in self.LINKS}, {self.run_.pr})
        self.assertEqual(one_spelling("https://github.com/o/R/pull/08", runs), "https://github.com/o/R/pull/8")

    def test_a_link_in_the_case_of_the_repo_works_where_the_run_has_another(self):
        for order, merged in (("", [(URL, "a1")]), ("the release is out.", [])):
            with self.subTest(order=order):
                self.doCleanups()
                self.setUp()
                self.ready()
                self.change(pr="https://github.com/O/r/pull/9", merge_after=order)
                with mock.patch("workshop.launch.github_repo", return_value="o/r"), cli_patch("repo_of", repo_of), self.assertRaisesRegex(ToolError, "merges only after") if order else contextlib.nullcontext():
                    self.principal(URL)
                self.assertEqual(self.merged, merged)

    def test_a_link_to_another_host_or_with_other_digits_stays_as_it_is(self):
        runs = self.engine.store.all()
        for link in ("https://github.com@evil.example/o/r/pull/09", "https://notgithub.com/o/r/pull/09", "https://github.com.example/o/r/pull/09", "https://github.com/o/r/pull/9\u0669", "https://github.com/o/r/issues/09"):
            self.assertEqual(one_spelling(link, runs), link)


class PutAside(Holds):
    def test_a_saved_go_put_aside_over_a_cancel_leaves_the_cancel(self):
        self.ready()
        entry = {"approved": "a0", "from": "a1", "base": "b1", "branch": "main", "checks": ["ci"], "since": self.now, "rounds": 0, "run": "", "ready": True, "fixing": "conflict-9", "fixed": "a1"}
        self.engine.store.write(MERGING, {URL: entry})
        self.put("cancel")
        self.engine.person = False
        for _ in range(2):
            self.now += CI_SETTLE
            finish_merges(self.engine, self.cfg())
            self.assertEqual((self.merged, self.engine.store.read(CANCELLED), self.engine.store.read(MERGING)), ([], {URL: CANCEL_SAID}, {URL: entry | {"aside": True}}))


class BrokenFiles(Holds):
    def write(self, name, text):
        self.engine.store.state_path(name).write_text(text, encoding="utf-8")

    def test_a_cancel_file_that_cannot_be_read_stops_the_principal_and_names_itself(self):
        self.ready()
        for text in ("{", "[]"):
            with self.subTest(text):
                self.write(CANCELLED, text)
                with self.assertRaisesRegex(ToolError, "cancelled.json can't be read"):
                    self.principal()
        self.assertEqual(self.merged, [])

    def test_no_list_of_questions_and_an_empty_one_hold_neither_route(self):
        for text in (None, "", "{}"):
            for route in (self.ticked, self.principal):
                with self.subTest(text=text, route=route.__name__):
                    self.doCleanups()
                    self.setUp()
                    if text is not None:
                        self.write(asks.STATE, text)
                    {"ticked": self.ticked, "principal": lambda: (self.ready(), self.principal())}[route.__name__]()
                    self.assertEqual(self.merged, [(URL, "a1")])

    def test_a_list_of_questions_that_cannot_be_read_stops_the_principal(self):
        self.ready()
        for text in ("{", "[]", '{"rows": []}', '{"rows": {"lead|1|x": {}}}'):
            with self.subTest(text):
                self.write(asks.STATE, text)
                with self.assertRaisesRegex(ToolError, "asks.json can't be read"):
                    self.principal()
        self.assertEqual(self.merged, [])


class Rules(Holds):
    """The two rules of the shared holds, on states made from a fixed seed."""

    def states(self, count=40):
        made = random.Random(1489)
        for at in range(count):
            self.doCleanups()
            self.setUp()
            kinds = made.sample(HOLDS, made.randint(1, len(HOLDS)))
            for kind in kinds:
                if kind == "gate":
                    self.gate(f"Is {made.choice(['DE-1', URL, '#9'])} safe?")
                elif kind == "question":
                    self.question(made.choice(["repo/DE-1", "DE-1", "#9"]))
                else:
                    self.put(kind)
            self.tools.pr.update(isDraft=made.random() < 0.5)
            yield f"{at} {kinds}", made

    def test_hold_attempt_and_refused_to_give_the_same_words(self):
        for state, made in self.states():
            with self.subTest(state):
                kind, why = hold(self.engine, self.cfg(), URL, "a1")
                self.assertEqual(kind, "held")
                if saved := made.random() < 0.5:
                    self.engine.store.write(MERGING, {URL: {"approved": "a1", "from": "a1", "base": "b1", "branch": "main", "checks": ["ci"], "since": -CI_SETTLE, "rounds": 0, "run": "", "ready": True, "no_go": True}})
                self.assertEqual(refused_to(self.engine, self.cfg(), URL, person=False), f"{URL} isn't merged: {why}.")
                if saved and "cancel" not in state:  # a cancel ends a saved merge, so the two never meet
                    self.assertEqual(self.principal(), f"{URL} waits: {why}.")
                elif not saved:
                    with self.assertRaises(ToolError) as refused:
                        self.principal()
                    self.assertEqual(str(refused.exception), f"{URL} isn't merged: {why}.")
                self.assertEqual(self.merged, [])

    def your_go(self, at, before):
        """What your go does on one made state, by one route. With before, on the code as it was, which read none of the shared holds."""
        made = random.Random(1489 + at)
        self.doCleanups()
        self.setUp()
        kinds = made.sample(HOLDS, made.randint(1, len(HOLDS)))
        for kind in kinds:
            self.put(kind)
        route = made.choice(("merge", "merge-listed", "a look at your saved go"))
        saved = {"your saved go": {}, "one of the Principal": {"no_go": True}, "yours after a conflict fix": {"fixing": "conflict-9", "fixed": "a1"}}
        whose = "your saved go" if route.startswith("a look") else made.choice(("none", *saved))
        self.tools.pr.update(isDraft=whose == "none" and route == "merge" and made.random() < 0.5)
        if whose != "none":
            self.engine.store.write(MERGING, {URL: {"approved": "a1", "from": "a1", "base": "b1", "branch": "main", "checks": ["ci"], "since": self.now - CI_SETTLE, "rounds": 0, "run": "", "ready": True} | saved[whose]})
        old = [mock.patch(f"workshop.merging.{hold}", return_value="") for hold in ("shared_hold", "security_hold")] if before else []
        with contextlib.ExitStack() as patched:
            for patch in old:
                patched.enter_context(patch)
            refused = refused_to(self.engine, self.cfg(), URL, person=True)
            if route == "merge":
                self.person()
            elif route == "merge-listed":
                self.engine.person, self.tools.approve = True, mock.Mock()
                self.give_listed(self.listed("a1"))
                self.waited()  # a go that a saved merge already had is finished by the next look
            else:
                self.engine.person = False
                self.waited()
        read = self.engine.store.read
        return f"{at} {kinds} {route} {whose}", (refused, self.merged, self.tools.pr["isDraft"], read(MERGING), read(DROPPED), read(CANCELLED))

    def test_your_go_does_what_it_did_before_the_shared_holds(self):
        for at in range(60):
            state, now = self.your_go(at, before=False)
            with self.subTest(state):
                self.assertEqual(now, self.your_go(at, before=True)[1])
                self.assertEqual(now[:3], ("", [(URL, "a1")], False))

    def test_refused_to_writes_nothing_and_starts_nothing_however_often_it_runs(self):
        for state, made in self.states():
            with self.subTest(state):
                started = mock.Mock()
                self.tools.merge = self.tools.mark_ready = self.tools.mark_draft = self.tools.update_branch = started
                saved = self.saved()
                said = {refused_to(self.engine, self.cfg(), URL, person=False) for _ in range(made.randint(2, 4))}
                self.assertEqual((len(said), self.saved(), started.call_count), (1, saved, 0))


class LeftToThePrincipal(Holds):
    """Each case that features/land.md leaves to the Principal, which a merge of the Principal takes as before."""

    def lower(self):
        self.tools.below, self.tools.stacked, self.tools.pr["baseRefName"] = (LOWER,), True, "layer1"
        self.tools.against_base = lambda url, head: {"behind": 0, "base": "b1", "branch": "layer1", "mergeable": "MERGEABLE", "files": ["a.py"]}
        self.tools.required_checks = lambda url, branch: ["ci"] if branch == "main" else []
        self.tools.closes = lambda url: {"8": ["size-s", "risk-low"]}
        self.tools.author = lambda url: "app/dependabot"

    def cases(self):
        return {
            "a stack with a layer on the list": self.lower,
            "Dependabot": lambda: setattr(self.tools, "author", lambda url: "app/dependabot"),
            "a change to CI": lambda: setattr(self, "files", [".github/workflows/x.yml"]),
            "release steps": lambda: self.tools.pr.update(body="## Release steps\n\n- Before the merge: refresh it.\n"),
            "files that cannot be read": lambda: setattr(self, "files", None),
            "an ai-review passed by hand": lambda: self.engine.store.event(self.run_, "overridden", step="ai-review", note=""),
            "a push by someone else": lambda: self.change(pushed="a0"),
            "work on a conflict": lambda: setattr(self.engine, "unread_fix", lambda runs, history: True),
            "no verdict on a reply push": lambda: (self.engine.store.note("repo", "reply-9", "pushed", commit="a1"), self.change(review_head="a1")),
            "marked ready by you": lambda: None,
            "put back to draft": lambda: setattr(self.tools, "timeline", lambda url: test_land.TO_DRAFT),
            "no finished run": lambda: (self.change(pr=""), setattr(self.tools, "closes", lambda url: {"5": ["size-s", "risk-low"]})),
        }

    def test_each_case_left_to_the_principal_still_merges(self):
        for name in self.cases():
            with self.subTest(name):
                self.doCleanups()
                self.setUp()
                self.ready()
                self.cases()[name]()
                self.principal()
                self.assertEqual(self.merged, [(URL, "a1")])

    def test_a_conflict_left_to_the_principal_gets_no_plain_merge(self):
        self.ready()
        self.tools.against_base = lambda url, head: {"behind": 1, "base": "b2", "branch": "main", "mergeable": "CONFLICTING", "files": ["a.py"], "theirs": ["a.py"]}
        self.tools.strict = lambda url, branch: True
        with self.assertRaisesRegex(ToolError, "conflicts with main"):
            self.principal()
        self.assertEqual(self.merged, [])


if __name__ == "__main__":
    unittest.main()

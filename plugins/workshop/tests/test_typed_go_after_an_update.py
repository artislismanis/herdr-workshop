"""A typed go still merges a PR whose branch the tick has brought up to date, once its new checks pass. features/typed_go.md, "An update from the base after you type a merge"."""

import isolation  # noqa: F401
import random
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_typed_go as typed  # noqa: E402
from test_typed_go import URL  # noqa: E402
from workshop.engine_base import BASES, CI_MINUTES, CI_SETTLE, DROPPED, MERGING, SECOND_VERDICTS, UPDATES  # noqa: E402
from workshop.features import second_check, typed_go  # noqa: E402
from workshop.merging import finish_merges, merge, save_ahead  # noqa: E402
from workshop.shell import Offline, ToolError  # noqa: E402
from workshop.tools import HeadMoved, Uncompared  # noqa: E402

KEY = "o/r#9"
BEHIND = {"behind": 1, "base": "b1", "branch": "main", "mergeable": "MERGEABLE", "files": ["a.py"], "theirs": None}


class AfterAnUpdate(typed.Merged):
    """The order of events of PR 1749. The second check passed at a1 and the person typed the go. The tick then merged main into the branch, which made a2."""

    checked = ("medium", "high")

    def setUp(self):
        super().setUp()
        self.labels("size-s", "risk-medium")
        self.run_.cell, self.now = "S-medium", 1e6
        self.engine.save(self.run_)
        self.engine.clock = lambda: self.now
        self.green = [dict(check) for check in self.tools.ci]
        self.tools.commit_checks = lambda repo, sha: self.green
        self.tools.mark_ready = lambda work, url: self.tools.pr.update(isDraft=False)
        self.tools.against_base = lambda url, head: BEHIND | {"behind": 0}
        patch = mock.patch("workshop.merging.look_soon")
        patch.start()
        self.addCleanup(patch.stop)

    def cfg(self, table=None, act=("merge",)):
        found = super().cfg(table, act)
        found["repos"]["repo"]["second_check"] = list(self.checked)
        return found

    def judged(self, head="a1", barred="", **record):
        self.engine.store.write(SECOND_VERDICTS, {KEY: {"url": URL, "head": head, "verdict": "safe"} | record} | ({f"commit:{barred}": {"verdict": "not safe"}} if barred else {}))

    def update(self, was="a1", head="a2", base="b1"):
        """The update by the tick, as it does it before the merge itself."""
        save_ahead(self.engine, self.cfg(), URL, was, self.green, BEHIND | {"base": base}, self.saved() or None)
        self.pushed(was, head, base)

    def pushed(self, was, head, base):
        self.tools.parented = self.tools.parented | {head: [was, base]}
        self.tools.ci_head, self.tools.heads = head, [head]

    def begin(self, draft=False, updates=1, typed=True):
        for name in (MERGING, UPDATES, BASES, DROPPED):
            self.engine.store.write(name, {})
        self.merged.clear()
        self.tools.pr["isDraft"], self.tools.ci, self.tools.ci_head, self.tools.parented, self.tools.forged = draft, list(self.green), "a1", {}, ()
        self.tools.timeline_events = [{"event": "convert_to_draft"}]  # from before the go, so it ends nothing
        self.judged()
        if typed:
            self.type()
        self.used = len(self.ended())
        for at in range(updates):
            self.update(f"a{at + 1}", f"a{at + 2}", f"b{at + 1}")

    def saved(self):
        return self.engine.store.read(MERGING).get(URL, {})

    def ended(self):
        return [event["how"] for event in self.engine.store.history() if event["type"] == "go_ended"]

    def later(self, seconds=CI_SETTLE + 1, table=None):
        self.now += seconds
        finish_merges(self.engine, self.cfg(table, act=("merge",) if table else ()))

    def lands(self):
        for _ in range(3):  # a draft leaves draft first, and waits for the checks that starts
            self.later()
        self.assertEqual((self.merged, self.saved()), ([False], {}))

    def stops(self, why):
        """The command refuses, saves no merge and leaves the go free."""
        with self.assertRaisesRegex(ToolError, why):
            self.go()
        self.assertEqual((self.merged, self.saved(), self.ended()[self.used :]), ([], {}, []))

    def test_the_go_waits_for_the_checks_and_merges_with_no_new_word(self):
        for draft in (False, True):
            for updates in (1, 2):
                with self.subTest(draft=draft, updates=updates):
                    self.begin(draft, updates)
                    self.assertIn("It merges once its checks pass", self.go())
                    self.assertEqual((self.merged, self.ended()[self.used :], self.saved()["approved"]), ([], ["used"], "a1"))
                    self.assertFalse({"tick", "drafted"} & set(self.saved()))  # `drafted` turns the PR back into a draft where the merge ends
                    self.lands()

    def test_the_wait_starts_at_the_first_command_whatever_is_on_record(self):
        def ready():
            self.engine.store.write(MERGING, {URL: self.saved() | {"from": "a2", "ready": True}})

        def level():
            self.engine.store.write(MERGING, {URL: self.saved() | {"level": True}})

        def killed():  # an earlier update from a1 is on record, and this one is not
            self.engine.store.write(MERGING, {})

        self.tools.required, slow = (), {"name": "slow", "state": "SUCCESS", "link": ""}
        for record in (lambda: None, ready, level, killed):
            for since in (1, 7200):
                for listed in ([*self.green, slow], self.green):
                    with self.subTest(record=record.__name__, since=since, listed=len(listed)), mock.patch.object(self.tools, "commit_checks", lambda repo, sha: [*self.green, slow]):
                        self.begin()
                        record()
                        self.tools.ci = listed
                        self.now += since
                        self.go()
                        self.assertEqual((self.merged, self.saved()["since"], self.saved()["checks"]), ([], self.now, ["ci", "slow"]))
                        self.later(CI_SETTLE - 1)
                        self.assertEqual(self.merged, [])
                        self.lands()

    def test_a_command_that_names_the_older_commit_is_refused_as_moved(self):
        for saved in (True, False):
            with self.subTest(saved=saved):
                self.begin()
                if not saved:
                    self.engine.store.write(MERGING, {})
                before = self.saved()
                with self.assertRaises(HeadMoved):
                    typed_go.merges(self.engine, self.cfg(), URL, lambda **bound: merge(self.engine, self.cfg(), URL, "a1", **bound))
                self.assertEqual((self.merged, self.saved(), self.ended()[self.used :]), ([], before, []))

    def test_a_merge_with_no_old_check_back_in_an_hour_ends_and_a_new_go_merges(self):
        self.tools.required = ("new-ci",)
        for checked, says in ((("medium", "high"), "Once its second check of the new commit says safe, give the go again."), ((), "Give the go again.")):
            with self.subTest(checked=checked), mock.patch.object(self, "checked", checked):
                self.begin()
                self.go()
                self.tools.ci = [{"name": "new-ci", "state": "SUCCESS", "link": ""}]
                self.later(CI_MINUTES * 60 - 1)
                self.assertTrue(self.saved())
                self.later(1)
                self.assertEqual((self.merged, self.saved(), self.engine.store.read(DROPPED)[URL]["why"]), ([], {}, f"No check from before its update came back within {CI_MINUTES} minutes. {says}"))
                if checked:
                    with self.starts_checks() as began:
                        second_check.tick_reviews(self.engine, self.cfg())
                    began["begin_check"].assert_called_once()
                    self.judged("a2")
                self.type()
                self.go()
                self.assertEqual(self.merged, [False])

    def test_a_merge_whose_old_check_still_runs_after_an_hour_ends_with_the_usual_line(self):
        self.begin()
        self.go()
        self.tools.ci = [self.green[0] | {"state": "PENDING"}]
        self.later(CI_MINUTES * 60)
        self.assertIn("hadn't finished", self.engine.store.read(DROPPED)[URL]["why"])

    def test_whatever_stops_a_merge_refuses_the_first_command_and_leaves_the_go_free(self):
        for why, change in (
            ("open thread", mock.patch.object(self.tools, "open_threads", lambda url: 1)),
            ("checks failed", mock.patch.object(self.tools, "checks", lambda url: ("a2", [self.green[0] | {"state": "FAILURE"}]))),
            ("changes requested", mock.patch.dict(self.tools.pr, reviewDecision="CHANGES_REQUESTED")),
            ("isn't approved", mock.patch.dict(self.tools.pr, reviewDecision="REVIEW_REQUIRED")),
            ("a decision is open", mock.patch("workshop.merging.principal_hold", return_value="a decision is open")),
            ("the PR now goes into other", mock.patch.dict(self.tools.pr, baseRefName="other")),
        ):
            with self.subTest(why):
                self.begin()
                with change:
                    self.stops(why)
                self.go()
                self.lands()

    def test_an_empty_or_partial_list_of_checks_never_merges(self):
        for before in (self.green, []):
            for listed in ([], [{"name": "lint", "state": "SUCCESS", "link": ""}]):
                for required in ({"return_value": ["ci"]}, {"side_effect": ToolError("HTTP 403")}, {"return_value": []}):
                    if listed and not before and not required.get("return_value"):
                        continue  # nothing says what else to wait for
                    with self.subTest(before=before, listed=listed, required=required), mock.patch.object(self.tools, "commit_checks", lambda repo, sha: before):
                        self.begin()
                        self.tools.ci = listed
                        with mock.patch.object(self.tools, "required_checks", **required):
                            self.go()
                            self.later()
                            self.later()
                        self.assertEqual(self.merged, [])
                        self.tools.ci = self.green
                        self.lands()

    def test_an_empty_list_never_merges_after_one_more_update_too(self):
        self.tools.required = ()
        with mock.patch.object(self.tools, "commit_checks", lambda repo, sha: []):
            self.begin()
            self.go()
        with mock.patch.object(self.tools, "against_base", lambda url, head: BEHIND | {"base": "b2"}):
            self.later()
        self.assertEqual((self.saved()["from"], self.saved()["rounds"]), ("a2", 2))
        self.pushed("a2", "a3", "b2")
        self.tools.ci = []
        self.later()
        self.assertEqual(self.merged, [])
        self.tools.ci = self.green
        self.lands()

    def test_a_failed_check_ends_the_waiting_merge(self):
        self.begin()
        self.go()
        self.tools.ci = [self.green[0] | {"state": "FAILURE"}]
        self.later()
        self.assertEqual((self.merged, self.saved()), ([], {}))

    def test_a_commit_by_anyone_else_ends_the_go(self):
        def forged():
            self.tools.forged = ("a2",)

        for what, change in (("a push", lambda: self.pushed("a0", "a3", "x")), ("a merge of main by another", lambda: self.pushed("a2", "a3", "b2")), ("an update with other files", forged)):
            with self.subTest(what):
                self.begin()
                self.engine.store.write(MERGING, {})
                change()
                self.stops("has a new commit")
            with self.subTest(what, waits=True):
                self.begin()
                self.go()
                change()
                self.later()
                self.assertEqual((self.merged, self.saved()), ([], {}))

    def test_a_merge_of_main_by_another_ends_the_go_where_the_table_allows_the_merge_too(self):
        table = {"merge": ["S-medium"]}
        self.begin(draft=True)
        self.go(table)
        self.later()
        self.assertTrue(self.saved()["ready"])
        self.pushed("a2", "a3", "b2")
        self.later(table=table)
        self.assertEqual((self.merged, self.saved()), ([], {}))

    def test_a_tick_killed_before_it_records_its_update_ends_the_go_and_one_killed_after_it_leaves_a_wait(self):
        write = self.engine.store.write
        for failing in (UPDATES, MERGING):
            with self.subTest(failing=failing):
                self.begin(updates=0)

                def killed(name, *rest):
                    if name == failing:
                        raise KeyboardInterrupt
                    write(name, *rest)

                with mock.patch.object(self.engine.store, "write", killed), self.assertRaises(KeyboardInterrupt):
                    self.update()
                self.pushed("a1", "a2", "b1")
                if failing == UPDATES:
                    self.stops("has a new commit")
                else:
                    self.go()
                    self.assertEqual((self.merged, self.saved()["since"]), ([], self.now))
                    self.lands()

    def failing(self, name, number, error):
        """Fails each call of a read of GitHub or git from the numbered one on. The list it gives has each call made."""
        read, calls = getattr(self.tools, name), []

        def fails(*given, **how):
            calls.append(given)
            if len(calls) >= number:
                raise error
            return read(*given, **how)

        return calls, mock.patch.object(self.tools, name, fails)

    def test_a_read_that_fails_refuses_and_leaves_the_go_free(self):
        for name, error in (("took_base", Uncompared("the files of a2 can't be compared")), *((name, ToolError("HTTP 502")) for name in ("checks", "parents", "pr_state", "commit_checks", "open_threads", "numbered", "blockers", "open_below", "stale_below", "look_alikes"))):
            number, reached = 1, True
            while reached:  # each call the command makes in turn, until one more than it makes
                with self.subTest(name, number=number):
                    self.begin()
                    self.engine.store.write(MERGING, {})
                    calls, fault = self.failing(name, number, error)
                    with fault:
                        try:
                            self.go()
                        except ToolError as failed:
                            self.assertIs(failed, error)
                            self.assertEqual((self.merged, self.saved(), self.ended()[self.used :]), ([], {}, []))
                        else:
                            self.assertLess(len(calls), number)  # so no failed call is passed over
                    reached = len(calls) >= number
                    if reached:
                        self.go()
                    self.lands()
                number += 1
            self.assertGreater(number, 2)

    def test_a_record_that_cannot_be_read_refuses_and_leaves_the_go_free(self):
        for name, error, why in ((SECOND_VERDICTS, ToolError, f"{SECOND_VERDICTS} can't be read"), (UPDATES, ValueError, "")):
            with self.subTest(name):
                self.begin()
                self.engine.store.write(MERGING, {})
                path = self.engine.store.state_path(name)
                whole = path.read_text(encoding="utf-8")
                path.write_text(whole[:-5], encoding="utf-8")
                with self.assertRaisesRegex(error, why):
                    self.go()
                self.assertEqual((self.merged, self.saved(), self.ended()[self.used :]), ([], {}, []))
                path.write_text(whole, encoding="utf-8")
                self.go()
                self.lands()

    def test_second_checks_that_cannot_be_read_while_the_merge_waits_end_it(self):
        self.begin()
        self.go()
        self.engine.store.state_path(SECOND_VERDICTS).write_text("{", encoding="utf-8")
        self.later()
        self.assertEqual((self.merged, self.saved()), ([], {}))
        self.assertIn(f"{SECOND_VERDICTS} can't be read", self.engine.store.read(DROPPED)[URL]["why"])

    def test_a_failed_read_of_the_pr_keeps_the_waiting_merge(self):
        self.tools.required = ("ci", "build")
        number, reached = 1, True
        while reached:  # as above, for one look of the tick
            with self.subTest(number=number):
                self.begin(draft=True)
                self.go()
                self.tools.pr["isDraft"] = False  # the person marked it ready, so it waits for `build` too
                calls, fault = self.failing("pr_state", number, ToolError("HTTP 502"))
                with fault:
                    self.later()
                self.assertEqual((self.merged, bool(self.saved())), ([], True))
                self.tools.ci = [*self.green, {"name": "build", "state": "SUCCESS", "link": ""}]
                self.lands()
            reached = len(calls) >= number
            number += 1
        self.assertGreater(number, 3)

    def test_a_draft_that_cannot_be_marked_ready_ends_the_waiting_merge_and_stays_a_draft(self):
        self.begin(draft=True)
        self.go()
        with mock.patch.object(self.tools, "mark_ready", side_effect=ToolError("HTTP 403")):
            self.later()
        self.assertEqual((self.merged, self.saved(), self.tools.pr["isDraft"]), ([], {}, True))
        self.assertIn("couldn't be marked ready", self.engine.store.read(DROPPED)[URL]["why"])

    def redraft(self):
        self.tools.pr["isDraft"] = True
        self.tools.timeline_events = [*self.tools.timeline_events, {"event": "ready_for_review"}, {"event": "convert_to_draft"}]

    def ends_as_a_draft(self):
        self.later()
        self.assertEqual((self.merged, self.saved(), self.tools.pr["isDraft"]), ([], {}, True))
        self.assertEqual(self.engine.store.read(DROPPED)[URL]["why"], "Your go ended, as the PR is a draft again.")

    def test_a_pr_marked_ready_and_put_back_to_draft_ends_the_waiting_merge(self):
        running = [self.green[0] | {"state": "PENDING"}]
        for looked in (True, False):  # whether a tick saw it ready
            for checks in (self.green, running):
                with self.subTest(looked=looked, checks=checks[0]["state"]):
                    self.begin(draft=True)
                    self.go()
                    if looked:
                        self.tools.pr["isDraft"], self.tools.ci = False, running
                        self.later()
                        self.assertTrue(self.saved())
                    self.tools.ci = checks
                    self.redraft()
                    self.ends_as_a_draft()

    def test_one_more_command_on_the_old_go_merges_no_pr_put_back_to_draft(self):
        for what, draft, looks in (("a draft", True, 0), ("a ready PR", False, 0), ("a draft that workshop marked ready", True, 1)):
            with self.subTest(what):
                self.begin(draft=draft)
                self.go()
                for _ in range(looks):
                    self.later()
                    self.assertFalse(self.tools.pr["isDraft"])
                self.redraft()
                self.now += CI_SETTLE + 1
                with self.assertRaisesRegex(ToolError, "a draft again"):
                    merge(self.engine, self.cfg(), URL)
                self.ends_as_a_draft()

    def test_a_new_go_after_the_return_to_draft_merges(self):
        for person in (True, False):
            with self.subTest(person=person):
                self.begin(draft=True)
                self.go()
                self.redraft()
                if person:
                    self.engine.person = True
                    merge(self.engine, self.cfg(), URL)
                    self.engine.person = False
                else:
                    self.type()
                    self.judged("a2")
                    self.go()
                for _ in range(3):
                    self.later()
                self.assertEqual((self.merged, self.saved()), ([person], {}))  # one by M takes the admin override of the table

    def test_a_failed_read_of_the_events_of_a_draft_never_merges(self):
        self.begin(draft=True)
        events, self.tools.timeline_events = self.tools.timeline_events, ToolError("HTTP 502")
        self.engine.store.write(MERGING, {})
        self.stops("HTTP 502")
        self.tools.timeline_events = events
        self.go()
        self.tools.timeline_events = ToolError("HTTP 502")
        self.later()
        self.assertEqual((self.merged, bool(self.saved()), self.tools.pr["isDraft"]), ([], True, True))
        self.tools.timeline_events = events
        self.lands()

    def undone(self, **fault):
        """One look that leaves draft, meets the fault and puts the PR back. Like `gh`, a PR that is a draft already gets no new event."""
        with mock.patch.object(self.tools, "mark_draft", lambda work, url: self.tools.pr["isDraft"] or self.redraft(), create=True), mock.patch.multiple(self.tools, **fault):
            self.later()
        self.assertEqual((self.merged, bool(self.saved()), self.tools.pr["isDraft"]), ([], True, True))

    def test_a_return_to_draft_after_a_fault_ends_the_waiting_merge_whoever_made_it(self):
        def person_first(url):
            self.redraft()
            raise Offline("no network")

        for what, threads in (("workshop put it back", mock.Mock(side_effect=Offline("no network"))), ("the person was first", person_first)):
            with self.subTest(what):
                self.begin(draft=True)
                self.go()
                self.undone(open_threads=threads)
                self.ends_as_a_draft()

    def test_a_mark_that_never_took_keeps_the_waiting_merge_until_the_person_puts_the_pr_back_to_draft(self):
        for person in (False, True):
            with self.subTest(person=person):
                self.begin(draft=True)
                self.go()
                read, mark = self.tools.pr_state, mock.Mock(side_effect=[ToolError("HTTP 502"), Offline("no network")])

                def pr_state(url, fresh=False):
                    if fresh and mark.called:  # so it is unknown whether the PR left draft
                        raise ToolError("HTTP 502")
                    return read(url)

                self.undone(mark_ready=mark, pr_state=pr_state)
                self.assertEqual(mark.call_count, 2)
                if person:
                    self.redraft()
                    self.ends_as_a_draft()
                else:
                    self.lands()

    def test_a_new_go_for_the_same_commit_counts_whatever_the_first_go_saw(self):
        for draft, looks in ((True, 0), (False, 0), (True, 1)):  # one look marks the draft ready
            for waited in (1, CI_SETTLE + 1):
                with self.subTest(draft=draft, looks=looks, waited=waited):
                    self.begin(draft)
                    self.type()  # at a2, as the go after it
                    self.go()
                    for _ in range(looks):
                        self.later()
                    self.redraft()
                    self.now += waited
                    self.type()
                    self.go()
                    self.lands()

    def test_a_new_go_for_the_same_commit_is_for_the_base_the_pr_has_then(self):
        self.begin()
        self.type()
        self.go()
        with mock.patch.dict(self.tools.pr, baseRefName="other"), mock.patch.object(self.tools, "against_base", lambda url, head: BEHIND | {"behind": 0, "branch": "other"}):
            self.type()
            self.go()
            self.lands()

    def test_a_second_check_that_did_not_pass_still_holds_it(self):
        for record, why in (({"verdict": "not safe"}, "says not safe"), ({"checking": "a1"}, "gave no verdict"), ({"head": "a0"}, "is of another commit")):
            with self.subTest(why):
                self.begin()
                self.judged(**record)
                self.stops(why)

    def test_a_not_safe_on_a_commit_under_the_updates_holds_it(self):
        for updates, barred in ((1, "a1"), (2, "a1"), (2, "a2")):
            with self.subTest(updates=updates, barred=barred):
                self.begin(updates=updates)
                self.judged(barred=barred)
                self.stops("says not safe")
                self.judged()  # a later `safe` of that commit takes it off
                self.go()
                self.judged(barred=barred)
                self.later()
                self.assertEqual((self.merged, self.saved()), ([], {}))

    def test_a_not_safe_on_the_commit_of_the_go_holds_it_and_one_from_before_the_last_check_does_not(self):
        self.begin()
        self.judged("a2", barred="a1")
        self.stops("says not safe")
        self.type()
        self.go()
        self.assertEqual(self.merged, [False])
        self.begin(updates=2)
        self.judged("a2", barred="a1")
        self.go()
        self.lands()

    def test_a_go_at_the_commit_the_last_check_counts_for_merges_with_no_wait(self):
        for judged, early in (("a2", []), ("a1", [["a1", "b1", "a2"]])):  # `early` is a merge of the base before a push
            with self.subTest(judged=judged):
                self.run_.base_merges = early
                self.engine.save(self.run_)
                self.begin()
                self.judged(judged)
                self.type()
                self.go()
                self.assertEqual(self.merged, [False])

    def starts_checks(self):
        """Lets the tick start each second check that is due, as a call it only counts."""
        return mock.patch.multiple(second_check, no_room=mock.Mock(return_value=False), _past_reviews=mock.Mock(return_value=True), _due=mock.Mock(return_value="a2"), begin_check=mock.DEFAULT)

    def test_no_second_check_starts_while_the_merge_waits(self):
        for draft in (False, True):
            with self.subTest(draft=draft), self.starts_checks() as began:
                self.begin(draft)
                self.go()
                waits = 0
                while self.saved():
                    second_check.tick_reviews(self.engine, self.cfg())
                    self.later()
                    waits += 1
                self.assertEqual((waits, self.merged), (1 + draft, [False]))
                began["begin_check"].assert_not_called()

    def test_with_no_typed_go_a_check_from_before_the_update_still_stops_the_merge(self):
        self.begin(typed=False)
        with self.assertRaisesRegex(ToolError, "second check is of another commit"):
            merge(self.engine, self.cfg({"merge": ["S-medium"]}), URL)
        self.assertEqual((self.merged, self.saved()), ([], {}))

    def test_a_draft_marked_ready_before_the_command_waits_for_the_checks_that_starts(self):
        self.tools.required = ("ci", "build")
        self.begin(draft=True)
        self.tools.pr["isDraft"] = False
        self.go()
        self.later()
        self.assertEqual(self.merged, [])
        self.tools.ci = [*self.green, {"name": "build", "state": "SUCCESS", "link": ""}]
        self.lands()

    def test_only_the_commit_of_the_go_and_clean_updates_on_it_ever_land(self):
        """Two rules on many random orders of what workshop, the person and others do. The second: a `safe` of an older commit never leads to a merge in the step that first carries it."""
        pick, went_in, at_once = random.Random(1779), 0, 0
        table = {"merge": ["S-medium"]}
        for case in range(400):
            self.begin(pick.random() < 0.5, updates=0)
            head, given, checked, ours, number, done = "a1", "a1", "a1", {}, 1, []

            def merged(url, admin, sha):
                done.append((sha, bool(self.engine.typed)))

            with self.subTest(case=case), mock.patch.object(self.tools, "merge", merged):
                for _ in range(pick.randint(4, 12)):
                    what = pick.choice(("update", "update", "forged", "push", "their merge", "type", "go", "go", "go", "later", "later", "later", "checks", "lost", "judged"))
                    saved = self.saved()
                    new, base = f"a{number + 1}", f"b{number}"
                    try:
                        if what in ("update", "forged") and (not saved or saved.get("tick")):
                            save_ahead(self.engine, self.cfg(), URL, head, self.green, BEHIND | {"base": base}, saved if saved and head in (saved["from"], new) else None)
                            self.pushed(head, new, base)
                            if what == "forged":
                                self.tools.forged = (*self.tools.forged, new)
                            else:
                                ours[new] = head
                            head, number = new, number + 1
                        elif what in ("push", "their merge"):
                            self.tools.parented = self.tools.parented | {new: [head, base] if what == "their merge" else [head]}
                            self.tools.ci_head, self.tools.heads = new, [new]
                            head, number = new, number + 1
                        elif what == "type":
                            self.type()
                            given = head
                        elif what == "go":
                            self.go(table)
                        elif what == "later":
                            self.later(pick.choice((5, CI_SETTLE + 1, CI_SETTLE + 1)), table)
                        elif what == "checks":
                            self.tools.ci = pick.choice(([], self.green, self.green, [self.green[0] | {"state": "PENDING"}]))
                        elif what == "lost":
                            self.engine.store.write(MERGING, {})
                        elif what == "judged":
                            self.judged(head)
                            checked = head
                    except ToolError:
                        pass  # a refusal lands nothing, and `done` has all that did
                    if done:
                        break
                for sha, on_a_go in done:
                    if on_a_go and what == "go" and (not saved or saved.get("tick")):
                        self.assertEqual((sha, sha), (given, checked))
                        at_once += 1
                    while sha != given and sha in ours:
                        sha = ours[sha]
                    if on_a_go:
                        self.assertEqual(sha, given)
                        went_in += 1
        self.assertGreater(min(went_in - at_once, at_once), 20)  # so both rules were put to the test

    def test_more_runs_of_the_command_while_the_merge_waits_change_nothing(self):
        """The same result when run twice, on many random states before the first run."""
        pick = random.Random(1779)
        for case in range(120):
            with self.subTest(case=case):
                self.begin(pick.random() < 0.5, pick.randint(1, 3))
                if pick.random() < 0.5:
                    self.engine.store.write(MERGING, {})
                self.tools.ci = pick.choice(([], self.green, [self.green[0] | {"state": "PENDING"}]))
                self.go()
                first = self.engine.store.read(MERGING)
                for _ in range(pick.randint(1, 4)):
                    self.now += pick.randint(0, 20)
                    self.go()
                self.assertEqual((list(first), self.engine.store.read(MERGING), self.merged, self.ended()[self.used :]), ([URL], first, [], ["used"]))


for name in dir(typed.Merged):  # its own tests run in test_typed_go.py
    if name.startswith("test_"):
        setattr(AfterAnUpdate, name, None)


if __name__ == "__main__":
    unittest.main()

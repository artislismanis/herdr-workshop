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
from workshop.engine_base import BASES, CI_SETTLE, MERGING, SECOND_VERDICTS, UPDATES  # noqa: E402
from workshop.features import second_check, typed_go  # noqa: E402
from workshop.merging import finish_merges, merge, refused_to, save_ahead  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.tools import Uncompared  # noqa: E402

KEY = "o/r#9"
BEHIND = {"behind": 1, "base": "b1", "branch": "main", "mergeable": "MERGEABLE", "files": ["a.py"], "theirs": None}


class AfterAnUpdate(typed.Merged):
    """The order of events of PR 1749. The second check passed at a1 and the person typed the go. The tick then merged main into the branch, which made a2."""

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
        found["repos"]["repo"]["second_check"] = ["medium", "high"]
        return found

    def judged(self, head="a1", **record):
        self.engine.store.write(SECOND_VERDICTS, {KEY: {"url": URL, "head": head, "verdict": "safe"} | record})

    def update(self, was="a1", head="a2", base="b1"):
        """The update by the tick, as it does it before the merge itself."""
        save_ahead(self.engine, self.cfg(), URL, was, self.green, BEHIND | {"base": base}, self.saved() or None)
        self.pushed(was, head, base)

    def pushed(self, was, head, base):
        self.tools.parented = self.tools.parented | {head: [was, base]}
        self.tools.ci_head, self.tools.heads = head, [head]

    def begin(self, draft=False, updates=1, typed=True):
        for name in (MERGING, UPDATES, BASES):
            self.engine.store.write(name, {})
        self.merged.clear()
        self.tools.pr["isDraft"], self.tools.ci, self.tools.ci_head, self.tools.parented, self.tools.forged = draft, list(self.green), "a1", {}, ()
        self.judged()
        if typed:
            self.type()
        for at in range(updates):
            self.update(f"a{at + 1}", f"a{at + 2}", f"b{at + 1}")

    def saved(self):
        return self.engine.store.read(MERGING).get(URL, {})

    def ended(self):
        return [event["how"] for event in self.engine.store.history() if event["type"] == "go_ended"]

    def later(self, seconds=CI_SETTLE + 1):
        self.now += seconds
        finish_merges(self.engine, self.cfg(act=()), lambda: None)

    def lands(self):
        for _ in range(3):  # a draft leaves draft first, and waits for the checks that starts
            self.later()
        self.assertEqual((self.merged, self.saved()), ([False], {}))

    def test_the_go_waits_for_the_checks_and_merges_with_no_new_word(self):
        for draft in (False, True):
            for updates in (1, 2):
                for tries in (1, 2):
                    with self.subTest(draft=draft, updates=updates, tries=tries):
                        self.begin(draft, updates)
                        before = len(self.ended())
                        self.assertIn("It merges once its checks pass", self.go())
                        if tries == 2:
                            self.assertIn("It merges once its checks pass", self.go())
                        self.assertEqual((self.merged, self.ended()[before:], self.saved()["approved"]), ([], ["used"], "a1"))
                        self.assertFalse({"tick", "drafted"} & set(self.saved()))  # `drafted` turns the PR back into a draft where the merge ends
                        self.lands()

    def test_a_merge_the_tick_marked_ready_after_its_update_is_taken_on_too(self):
        self.begin(draft=True)
        self.tools.pr["isDraft"] = False
        self.engine.store.write(MERGING, {URL: self.saved() | {"from": "a2", "ready": True, "draft": False}})
        self.go()
        self.lands()

    def test_the_go_works_with_no_merge_saved_from_before(self):
        for draft in (False, True):
            for given_after in (False, True):
                with self.subTest(draft=draft, given_after=given_after):
                    self.begin(draft)
                    self.engine.store.write(MERGING, {})
                    if given_after:
                        self.type()
                    self.go()
                    self.lands()

    def test_a_first_try_that_was_refused_leaves_the_second_one_free(self):
        self.begin()
        with mock.patch.object(self.tools, "open_threads", lambda url: 1):
            self.now += CI_SETTLE + 1
            with self.assertRaisesRegex(ToolError, "open thread"):
                self.go()
        self.assertEqual((self.saved(), self.ended()), ({}, []))
        self.go()
        self.assertEqual(self.ended(), ["used"])
        self.lands()

    def test_an_empty_or_partial_list_of_checks_never_merges(self):
        for saved in (True, False):
            for listed in ([], [{"name": "lint", "state": "SUCCESS", "link": ""}]):
                for readable in (True, False):
                    with self.subTest(saved=saved, listed=listed, readable=readable):
                        self.begin()
                        if not saved:
                            self.engine.store.write(MERGING, {})
                        self.tools.ci = listed
                        required = self.tools.required_checks if readable else mock.Mock(side_effect=ToolError("HTTP 403"))
                        with mock.patch.object(self.tools, "required_checks", required):
                            self.go()
                            self.later()
                            self.assertEqual(self.merged, [])
                        self.assertTrue(self.saved())
                        self.tools.ci = self.green
                        self.lands()

    def test_a_failed_check_on_the_updated_commit_stops_it(self):
        self.begin()
        self.go()
        self.tools.ci = [self.green[0] | {"state": "FAILURE"}]
        self.later()
        self.assertEqual((self.merged, self.saved()), ([], {}))
        self.begin()
        self.tools.ci = [self.green[0] | {"state": "FAILURE"}]
        with self.assertRaisesRegex(ToolError, "checks failed"):
            self.go()
        self.assertEqual((self.merged, self.saved()), ([], {}))

    def test_a_commit_by_anyone_else_ends_the_go(self):
        def another():
            self.pushed("a0", "a3", "x")

        def their_merge():
            self.pushed("a2", "a3", "b2")

        def forged():
            self.tools.forged = ("a2",)

        for what, change in (("a push", another), ("a merge of main by another", their_merge), ("an update with other files", forged)):
            for saved in (True, False):
                with self.subTest(what, saved=saved):
                    self.begin()
                    if not saved:
                        self.engine.store.write(MERGING, {})
                    change()
                    with self.assertRaisesRegex(ToolError, "has a new commit"):
                        self.go()
                    self.assertEqual(self.merged, [])
            with self.subTest(what, waits=True):
                self.begin()
                self.go()
                change()
                self.later()
                self.assertEqual((self.merged, self.saved()), ([], {}))

    def test_a_second_check_that_did_not_pass_still_holds_it(self):
        for record, why in (({"verdict": "not safe"}, "says not safe"), ({"checking": "a1"}, "gave no verdict"), ({"head": "a0"}, "is of another commit")):
            with self.subTest(why):
                self.begin()
                self.judged(**record)
                with self.assertRaisesRegex(ToolError, why):
                    self.go()
                self.assertEqual((self.merged, self.saved(), self.ended()), ([], {}, []))

    def test_no_second_check_starts_while_the_merge_waits(self):
        with mock.patch.object(second_check, "begin_check") as began, mock.patch.object(second_check, "no_room", return_value=False), mock.patch.object(second_check, "_past_reviews", return_value=True), mock.patch.object(second_check, "_due", return_value="a2"):
            for draft in (False, True):
                for saved in (True, False):
                    with self.subTest(draft=draft, saved=saved):
                        self.begin(draft)
                        if not saved:
                            self.engine.store.write(MERGING, {})
                        self.go()
                        waits = 0
                        while self.saved():
                            second_check.tick_reviews(self.engine, self.cfg())
                            self.later()
                            waits += 1
                        self.assertEqual((waits, self.merged), (1 + draft, [False]))
                        began.assert_not_called()
            self.begin()
            self.engine.store.write(MERGING, {})
            second_check.tick_reviews(self.engine, self.cfg())
            began.assert_called_once()  # so the calls above had one to start

    def test_a_compare_that_fails_refuses_and_leaves_the_go_free(self):
        compare = self.tools.took_base
        for saved in (True, False):
            failing, refused = 1, True
            while refused:  # each compare of the command in turn, until one more than it makes
                with self.subTest(saved=saved, failing=failing):
                    self.begin()
                    if not saved:
                        self.engine.store.write(MERGING, {})
                    before, calls, refused = len(self.ended()), [], False

                    def took_base(*given):
                        calls.append(given)
                        if len(calls) == failing:
                            raise Uncompared("the files of a2 can't be compared")
                        return compare(*given)

                    with mock.patch.object(self.tools, "took_base", took_base):
                        try:
                            self.go()
                        except Uncompared:
                            refused = True
                    if refused:
                        self.assertEqual((self.merged, self.ended()[before:]), ([], []))
                        self.assertTrue(not self.saved() or self.saved().get("tick"))
                        self.go()
                    self.lands()
                failing += 1
            self.assertGreater(failing, 3)

    def test_a_clock_that_stepped_back_since_the_update_only_starts_the_wait_again(self):
        for draft in (False, True):
            for saved in (True, False):
                with self.subTest(draft=draft, saved=saved):
                    self.begin(draft)
                    if not saved:
                        self.engine.store.write(MERGING, {})
                    self.now -= 7200
                    self.type()  # one given at a later time than it is does not count
                    self.tools.ci = []
                    self.go()
                    self.later()
                    self.assertEqual(self.merged, [])
                    self.tools.ci = self.green
                    self.lands()

    def test_with_no_typed_go_a_check_from_before_the_update_still_stops_the_merge(self):
        self.tools.required = ()
        for saved in (True, False):
            with self.subTest(saved=saved):
                self.begin(typed=False)
                if not saved:
                    self.engine.store.write(MERGING, {})
                self.tools.ci = []
                with self.assertRaisesRegex(ToolError, "second check is of another commit"):
                    merge(self.engine, self.cfg({"merge": ["S-medium"]}), URL)
                self.assertEqual((self.merged, self.saved()), ([], {}))

    def test_a_saved_merge_from_before_the_last_update_still_waits_for_its_checks(self):
        self.tools.required = ()
        self.begin()
        older = self.saved()
        self.update("a2", "a3", "b2")
        self.engine.store.write(MERGING, {URL: older})  # as a tick killed right after its push leaves it
        self.tools.ci = []
        self.go()
        self.later()
        self.assertEqual(self.merged, [])
        self.tools.ci = self.green
        self.lands()

    def test_a_go_given_after_the_update_waits_only_for_what_is_still_to_come(self):
        self.tools.required = ()
        long_ago = [{"at": "1970-01-01T00:00:00+00:00", "type": "merge_updated", "pr": URL, "base": "b2"}]
        with mock.patch.object(self, "cfg", lambda table=None, act=("merge",): typed.Merged.cfg(self, table, act)), mock.patch.object(self.engine.store, "history", lambda: long_ago):  # no second check
            for listed, waits in ((self.green, False), ([], True), ([self.green[0] | {"state": "PENDING"}], True)):
                with self.subTest(listed=listed):
                    self.begin(updates=2)
                    for name in (MERGING, SECOND_VERDICTS):
                        self.engine.store.write(name, {})
                    self.type()
                    self.tools.ci = listed
                    self.go()
                    self.assertEqual(self.merged, [] if waits else [False])
                    if waits:
                        self.tools.ci = self.green
                        self.lands()

    def test_a_not_safe_on_a_commit_under_the_updates_holds_it(self):
        for updates, barred in ((1, "a1"), (2, "a1"), (2, "a2")):
            for saved in (True, False):
                with self.subTest(updates=updates, barred=barred, saved=saved):
                    self.begin(updates=updates)
                    if not saved:
                        self.engine.store.write(MERGING, {})
                    before = len(self.ended())
                    self.engine.store.write(SECOND_VERDICTS, self.engine.store.read(SECOND_VERDICTS) | {f"commit:{barred}": {"verdict": "not safe"}})
                    with self.assertRaisesRegex(ToolError, "says not safe"):
                        self.go()
                    self.assertEqual((self.merged, self.saved(), self.ended()[before:]), ([], {}, []))
                    self.judged()  # a later `safe` of that commit takes it off
                    self.go()
                    self.engine.store.write(SECOND_VERDICTS, self.engine.store.read(SECOND_VERDICTS) | {f"commit:{barred}": {"verdict": "not safe"}})
                    self.later()
                    self.assertEqual((self.merged, self.saved()), ([], {}))

    def test_a_not_safe_from_before_the_commit_that_was_checked_last_holds_nothing(self):
        for updates in (1, 2):
            with self.subTest(updates=updates):
                self.begin(updates=updates)
                self.judged("a2")
                self.engine.store.write(SECOND_VERDICTS, self.engine.store.read(SECOND_VERDICTS) | {"commit:a1": {"verdict": "not safe"}})
                self.go()
                self.lands()

    def test_a_tick_killed_during_its_update_never_leaves_a_merge_on_a_short_list(self):
        self.tools.required, slow = (), {"name": "slow", "state": "SUCCESS", "link": ""}
        write, note = self.engine.store.write, self.engine.store.note
        outcomes = []
        for failing in range(5):
            with self.subTest(failing=failing):
                self.begin(updates=0)
                self.green, done = [self.green[0], slow], []

                def killed(do):
                    def step(*given, **fields):
                        if len(done) == failing:
                            raise KeyboardInterrupt
                        done.append(given)
                        return do(*given, **fields)

                    return step

                with mock.patch.object(self.engine.store, "write", killed(write)), mock.patch.object(self.engine.store, "note", killed(note)):
                    try:
                        self.update()
                    except KeyboardInterrupt:
                        self.pushed("a1", "a2", "b1")
                self.tools.ci = [self.green[0]]
                self.now += 1
                try:
                    self.go()
                    outcomes.append("waits")
                except ToolError as refused:
                    self.assertIn("has a new commit", str(refused))
                    outcomes.append("refused")
                self.assertEqual(self.merged, [])
        self.assertEqual({*outcomes}, {"waits", "refused"})

    def test_an_update_the_log_has_no_line_of_waits_from_the_go(self):
        self.tools.required = ()
        for logged in ([], [{"at": "1970-01-01T00:00:00+00:00", "type": "merge_updated", "pr": URL, "base": "b0"}]):
            with self.subTest(logged=logged):
                self.begin()
                self.engine.store.write(MERGING, {})
                with mock.patch.object(self.engine.store, "history", lambda: logged):
                    self.go()
                self.assertEqual(self.merged, [])
                self.later(CI_SETTLE - 1)
                self.assertEqual(self.merged, [])
                self.lands()

    def test_a_draft_that_cannot_be_marked_ready_leaves_no_merge_and_the_go_free(self):
        for saved in (True, False):
            with self.subTest(saved=saved):
                self.begin(draft=True)
                if not saved:
                    self.engine.store.write(MERGING, {})
                before, late = len(self.ended()), [{"at": "1970-01-01T00:00:00+00:00", "type": "merge_updated", "pr": URL, "base": "b1"}]
                self.now += CI_SETTLE + 1
                with mock.patch.object(self.tools, "mark_ready", side_effect=ToolError("HTTP 403")), mock.patch.object(self.engine.store, "history", lambda: late):
                    with self.assertRaisesRegex(ToolError, "couldn't be marked ready"):
                        self.go()
                self.assertEqual((self.merged, self.saved(), self.ended()[before:]), ([], {}, []))
                self.go()
                self.lands()

    def test_a_draft_marked_ready_before_the_command_waits_for_the_checks_that_starts(self):
        build = {"name": "build", "state": "SUCCESS", "link": ""}
        self.tools.required = ("ci", "build")
        self.begin(draft=True)
        self.tools.pr["isDraft"] = False
        self.now += CI_SETTLE + 1
        self.assertIn("It merges once its checks pass", self.go())
        self.later()
        self.assertEqual(self.merged, [])
        self.tools.ci = [*self.green, build]
        self.lands()

    def test_a_merge_of_main_by_another_ends_the_go_where_the_table_allows_the_merge_too(self):
        table = {"merge": ["S-medium"]}
        self.begin(draft=True)
        self.go(table)
        self.later()
        self.assertTrue(self.saved()["ready"])
        self.pushed("a2", "a3", "b2")
        self.now += CI_SETTLE + 1
        finish_merges(self.engine, self.cfg(table))
        self.assertEqual((self.merged, self.saved()), ([], {}))

    def test_only_the_commit_of_the_go_and_clean_updates_on_it_ever_land(self):
        """The rule on many random orders of what workshop, the person and others do."""
        pick, went_in = random.Random(1779), 0
        table = {"merge": ["S-medium"]}
        for case in range(400):
            self.begin(pick.random() < 0.5, updates=0)
            head, given, ours, number, done = "a1", "a1", {}, 1, []

            def merged(url, admin, sha):
                done.append((sha, bool(self.engine.typed)))

            with self.subTest(case=case), mock.patch.object(self.tools, "merge", merged):
                for _ in range(pick.randint(4, 12)):
                    what = pick.choice(("update", "update", "forged", "push", "their merge", "type", "go", "go", "go", "later", "later", "later", "checks", "lost"))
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
                            self.now += pick.choice((5, CI_SETTLE + 1, CI_SETTLE + 1))
                            finish_merges(self.engine, self.cfg(table))
                        elif what == "checks":
                            self.tools.ci = pick.choice(([], self.green, self.green, [self.green[0] | {"state": "PENDING"}]))
                        elif what == "lost":
                            self.engine.store.write(MERGING, {})
                    except ToolError:
                        pass  # a refusal lands nothing, and `done` has all that did
                    if done:
                        break
                for sha, on_a_go in done:
                    while sha != given and sha in ours:
                        sha = ours[sha]
                    if on_a_go:
                        self.assertEqual(sha, given)
                        went_in += 1
        self.assertGreater(went_in, 40)  # so the rule was put to the test

    def test_more_runs_of_the_command_while_the_merge_waits_change_nothing(self):
        """The same result when run twice, on many random states before the first run."""
        pick = random.Random(1779)
        for case in range(120):
            with self.subTest(case=case):
                self.begin(pick.random() < 0.5, pick.randint(1, 3))
                if pick.random() < 0.5:
                    self.engine.store.write(MERGING, {})
                self.tools.ci = pick.choice(([], self.green, [self.green[0] | {"state": "PENDING"}]))
                before = len(self.ended())
                self.go()
                first = self.engine.store.read(MERGING)
                for _ in range(pick.randint(1, 4)):
                    self.now += pick.randint(0, 20)
                    self.go()
                self.assertEqual((list(first), self.engine.store.read(MERGING), self.merged, self.ended()[before:]), ([URL], first, [], ["used"]))

    def test_refused_to_gives_the_answer_of_attempt(self):
        """It answers for a merge with no go. With no merge saved, it holds a `safe` from before the update against that."""
        for draft in (False, True):
            for saved in (True, False):
                for record in ({}, {"verdict": "not safe"}, {"head": "a0"}):
                    with self.subTest(draft=draft, saved=saved, record=record):
                        self.begin(draft)
                        if not saved:
                            self.engine.store.write(MERGING, {})
                        self.judged(**record)
                        table = {"merge": ["S-medium"]}
                        said = refused_to(self.engine, self.cfg(table), URL, person=False)
                        try:
                            typed_go.merges(self.engine, self.cfg(table), URL, lambda **bound: merge(self.engine, self.cfg(table), URL, **bound))
                            did = ""
                        except ToolError as refused:
                            did = str(refused)
                        self.assertEqual(bool(did), bool(record))
                        if saved or record:
                            self.assertEqual(said, did)
                        else:
                            self.assertIn("its second check is of another commit", said)


for name in dir(typed.Merged):  # its own tests run in test_typed_go.py
    if name.startswith("test_"):
        setattr(AfterAnUpdate, name, None)


if __name__ == "__main__":
    unittest.main()

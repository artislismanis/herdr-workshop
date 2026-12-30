"""A typed go still merges a PR whose branch the tick has brought up to date, once its new checks pass. features/typed_go.md, "A merge you type"."""

import isolation  # noqa: F401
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

    def begin(self, draft=False, updates=1):
        for name in (MERGING, UPDATES, BASES):
            self.engine.store.write(name, {})
        self.merged.clear()
        self.tools.pr["isDraft"], self.tools.ci, self.tools.ci_head, self.tools.parented, self.tools.forged = draft, list(self.green), "a1", {}, ()
        self.judged()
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
                        self.assertNotIn("tick", self.saved())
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

    def test_refused_to_gives_the_answer_of_attempt(self):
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
                        self.assertEqual((said, bool(said)), (did, bool(record)))


for name in dir(typed.Merged):  # its own tests run in test_typed_go.py
    if name.startswith("test_"):
        setattr(AfterAnUpdate, name, None)


if __name__ == "__main__":
    unittest.main()

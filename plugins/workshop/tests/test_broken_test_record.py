"""A broken record of a review's checks stops its own run, and an error in one run leaves the others going."""

import isolation  # noqa: F401
import contextlib
import io
import json
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_pre_existing_tests as base
from test_pre_existing import finding, pipeline
from workshop import tick
from workshop.store import Run

REVIEW, SECURITY = {"id": "ai-review"}, {"id": "security", "prompt": "security.md"}
NAMES = {"id": "F1", "summary": "a row is lost"}
RUN = {"result": "1", "cannot": "", "report": "## The branch\n\nit failed"}
TESTED = NAMES | {"test": "t.py::test", "files": {"t.py": "def test(): ...\n"}, "problem": ""}
LOOKED = NAMES | {"lines": "old", "said": "", "note": "", "failed": ""}
DROPPED = NAMES | {"reason": "the code handles it", "files": ["a.py"], "cause": "logic", "text": "### F1 blocking: a row is lost"}
WRITTEN = {
    "a test with no run": TESTED,
    "a test with one run": TESTED | {"base": RUN},
    "a test with two runs": TESTED | {"base": RUN, "head": RUN | {"result": "timeout"}},
    "a judged test": TESTED | {"base": RUN, "head": RUN, "judged": ["SAME", "both lose a row"]},
    "a test with no copy": TESTED | {"files": {"t.py": None}, "problem": "there's no readable copy for t.py"},
    "a dropped finding": DROPPED,
    "a repeat": NAMES | {"reason": "settled in round 1 as fixed", "repeat": True},
    "turned by its line": LOOKED | {"lines": "by_line", "said": "Workshop turned this"},
    "turned by git blame": LOOKED | {"lines": "touched", "said": "Workshop turned this", "failed": "git blame failed"},
    "kept with a note": LOOKED | {"lines": "by_test", "note": "Workshop has a work item for this"},
    "made a note": NAMES | {"lacks": "it has no `Breaks:` line"},
}
OLDER = {
    "a look with no note or failed": NAMES | {"lines": "old", "said": ""},
    "a drop with no cause or text": NAMES | {"reason": "the code handles it", "files": []},
    "a drop with its reason alone": NAMES | {"reason": "the code handles it"},
}
SHAPES = ["[1]", "[null]", '"text"', "null", "5", "{}", '{"a": 1}', "[[]]", "[{}]"]
BAD = [
    {"id": "F1"},
    {"summary": "x"},
    NAMES | {"id": 1},
    NAMES | {"summary": None},
    NAMES | {"lines": "old"},
    NAMES | {"lines": [], "said": ""},
    NAMES | {"reason": 1},
    DROPPED | {"files": "a.py"},
    TESTED | {"test": 1},
    TESTED | {"files": ["t.py"]},
    TESTED | {"files": {"t.py": None}},
    TESTED | {"problem": None},
    TESTED | {"base": {}},
    TESTED | {"head": RUN},
    TESTED | {"base": RUN, "head": RUN, "judged": "SAME"},
    {name: value for name, value in TESTED.items() if name != "files"},
    {name: value for name, value in TESTED.items() if name != "problem"},
]
BROKEN = ["", "not json", "\udcff", *SHAPES, *(json.dumps([entry]) for entry in BAD)]
ERRORS = [TypeError, AttributeError, StopIteration, AssertionError, RuntimeError, ValueError, OSError, KeyError]


class Record(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def read(self, text, step=REVIEW):
        from workshop.engine_base import _review_record  # here, so the rest of this file runs on code without it

        (self.folder / ("security-checked.json" if step is SECURITY else "checked.json")).write_text(text, encoding="utf-8", errors="surrogateescape")
        return _review_record(self.folder, step)[1]

    def test_each_kind_of_entry_reads_back_the_same(self):
        for name, entry in (WRITTEN | OLDER).items():
            with self.subTest(name):
                self.assertEqual(self.read(json.dumps([entry])), [entry])

    def test_any_record_of_such_entries_reads_back_the_same(self):
        rng = random.Random(1344)
        letters = "aé\"\\\n`#:|\u2028\U0001f600 "

        def reworded(value, name=""):
            if isinstance(value, dict):
                return {key: reworded(one, key) for key, one in value.items()}
            if isinstance(value, list):
                return [reworded(one) for one in value]
            return "".join(rng.choices(letters, k=rng.randrange(1, 12))) if isinstance(value, str) and value and name not in ("lines", "result") else value

        for _ in range(500):
            saved = [reworded(rng.choice([*WRITTEN.values(), *OLDER.values()])) for _ in range(rng.randrange(6))]
            self.assertEqual(self.read(json.dumps(saved), rng.choice([REVIEW, SECURITY])), saved)

    def test_any_other_shape_raises_with_the_path(self):
        for step, name in ((REVIEW, "checked.json"), (SECURITY, "security-checked.json")):
            for text in BROKEN:
                with self.subTest(ascii(text), step=step), self.assertRaises(ValueError) as raised:
                    self.read(text, step)
                self.assertIn(str(self.folder / name), str(raised.exception))


class Stops(base.Old):
    def broken(self, text, step="ai-review"):
        self.record = self.folder / ("security-checked.json" if step == "security" else "checked.json")
        self.record.write_text(text, encoding="utf-8", errors="surrogateescape")

    def stopped(self, step="ai-review"):
        self.assertEqual((self.run_.current["id"], self.run_.stands), (step, "stop"), self.run_.reason)
        self.assertIn(str(self.record), self.run_.reason)
        self.assertNotIn("is read-only but changed files", self.run_.reason)
        self.assertEqual(self.engine.store.load(self.run_.repo, self.run_.key).stands, "stop")

    def test_as_a_review_with_a_test_ends(self):
        for text in BROKEN:
            with self.subTest(ascii(text)):
                self.setUp()
                self.start().broken(text)
                self.raised()
                self.stopped()
                self.assertEqual(self.tools.commands, [])

    def test_as_the_test_of_a_finding_ends(self):
        for step in ("ai-review", "security"):
            for text in ("", "not json", *SHAPES, "[]", json.dumps([DROPPED])):
                with self.subTest(ascii(text), step=step):
                    self.setUp()
                    self.start(step).raised()
                    self.broken(text, step)
                    self.ran(1)
                    self.stopped(step)
                    self.assertEqual(self.files(), self.change)

    def test_a_record_that_is_gone_as_the_test_ends(self):
        self.start().raised()
        self.record = self.folder / "checked.json"
        self.record.unlink()
        self.ran(1)
        self.stopped()

    def test_as_a_review_with_no_test_ends(self):
        for text in BROKEN:
            with self.subTest(ascii(text)):
                self.setUp()
                self.start().broken(text)
                self.review()
                self.stopped()

    def test_a_commit_by_the_reviewer_is_named_ahead_of_the_record(self):
        def ends(text, step, *found):
            self.start(step).broken(text, step)
            self.git("commit", "-q", "--allow-empty", "-m", "its own")
            self.raised(*found) if found else self.review()

        def test_ends(text, step):
            self.start(step).raised()
            self.git("commit", "-q", "--allow-empty", "-m", "its own")
            self.broken(text, step)
            if text is GONE:
                self.record.unlink()
            self.ran(1)

        GONE = "gone"
        places = {
            "a turn with a test": (lambda text, step: ends(text, step, base.proven()), ("[1]", "not json")),
            "a turn with no test": (ends, ("[1]", "not json")),
            "a test": (test_ends, ("[1]", "not json", "[]", GONE)),
        }
        for step in ("ai-review", "security"):
            for name, (act, texts) in places.items():
                for text in texts:
                    with self.subTest(name, text=text, step=step):
                        self.setUp()
                        act(text, step)
                        run = self.run_
                        self.assertEqual((run.current["id"], run.stands, run.reason_code), (step, "stop", "rule"), run.reason)
                        self.assertTrue(run.reason.startswith(f"{step} is read-only but changed files. "), run.reason)
                        self.assertIn(str(self.record), run.reason)

    def test_a_record_workshop_wrote_lets_the_review_go_on(self):
        for name, entry in (WRITTEN | OLDER).items():
            with self.subTest(name):
                self.setUp()
                self.start().broken(json.dumps([entry | {"id": "F9"}]))
                self.review()
                self.assertEqual((self.run_.current["id"], self.run_.stands), ("security", "working"), self.run_.reason)

    def test_a_person_can_pass_drop_and_retry_it(self):
        def at_stop():
            self.setUp()
            self.start().broken("[1]")
            self.review(finding(kind="blocking"), verdict="CHANGES_NEEDED")
            self.stopped()

        at_stop()
        run = self.engine.accept(self.run_)
        self.assertEqual((run.current["id"], run.stands), ("security", "working"), run.reason)
        self.assertTrue([why for why in self.reasons() if str(self.record) in why])
        at_stop()
        run = self.engine.drop(self.run_, "not now")
        self.assertEqual((run.stands, run.reason), ("finished", "not now"))
        self.assertTrue([why for why in self.reasons() if str(self.record) in why])
        at_stop()
        self.run_ = self.engine.retry(self.run_)
        self.assertEqual((self.record.exists(), (self.folder / "checked-1.json").read_text(encoding="utf-8")), (False, "[1]"))
        self.review()
        self.assertEqual((self.run_.current["id"], self.run_.stands), ("security", "working"), self.run_.reason)


class Ticks(base.Old):
    def two(self):
        """A review that is due its record, and a run after it whose build has ended."""
        (self.inbox / "other-bug.md").write_text("# Other bug\n\nIt is slow.\n", encoding="utf-8")
        self.start()
        blank = Run(repo=self.NAME, key="other-bug", repo_path=str(self.repo), base="main", pipeline={"steps": []})
        other = self.engine.start(self.NAME, "other-bug", self.repo, "main", pipeline("build", "ai-review", "pr-text"), self.engine.source_for(blank))
        (self.engine.store.files(other) / "build.md").write_text("done", encoding="utf-8")
        (self.folder / "ai-review.md").write_text("## Findings\n\nVERDICT: PASS\n", encoding="utf-8")
        self.tools.statuses[other.step_agent or other.agent] = self.tools.statuses[self.run_.step_agent] = "idle"
        self.assertEqual([run.key for run in self.engine.store.all()], ["old-bug", "other-bug"])

    def ticked(self, *raises, act=None):
        """What one tick prints, or `act` in its place, where moving `old-bug` raises this."""
        advance, errors = self.engine.advance, list(raises)

        def one(run):
            if run.key == "old-bug" and errors:
                run.reason, run.step = "half moved", 0
                raise errors.pop()
            return advance(run)

        with mock.patch.object(self.engine, "advance", one), contextlib.redirect_stdout(io.StringIO()) as out:
            (act or (lambda: tick.tick(self.engine, self.cfg)))()
        return out.getvalue()

    def at(self, key):
        run = self.engine.store.load(self.NAME, key)
        return run.current["id"], run.stands

    def logged(self):
        return [(e["repo"], e["key"], e["reason"]) for e in self.engine.store.history() if e["type"] == "check_failed" and e["key"] == "old-bug" and e["reason"].startswith("TypeError")]

    def test_a_broken_record_stops_its_run_and_the_next_one_moves(self):
        self.two()
        (self.folder / "checked.json").write_text("[1]", encoding="utf-8")
        self.ticked()
        self.assertEqual((self.at("old-bug"), self.at("other-bug")), (("ai-review", "stop"), ("ai-review", "working")))
        self.assertIn(str(self.folder / "checked.json"), self.engine.store.load(self.NAME, "old-bug").reason)

    def test_any_other_error_is_logged_and_the_rest_of_the_tick_runs(self):
        self.two()
        path = self.engine.store.path(self.NAME, "old-bug")
        before = path.read_bytes()
        with mock.patch.object(tick, "start_ready") as ready:
            said = self.ticked(TypeError("an odd shape"))
        ready.assert_called_once()
        self.assertEqual((self.at("other-bug"), path.read_bytes()), (("ai-review", "working"), before))
        self.assertEqual(self.logged(), [(self.NAME, "old-bug", "TypeError: an odd shape")])
        self.assertIn("repo/old-bug: TypeError: an odd shape", said)
        self.ticked()
        self.assertEqual(self.at("old-bug"), ("security", "working"))

    def test_an_error_is_logged_once_while_it_lasts(self):
        self.two()
        for raised, count in ((TypeError("x"), 1), (TypeError("x"), 1), (TypeError("y"), 2), (None, 2), (TypeError("y"), 3)):
            self.ticked(*filter(None, [raised]))
            self.assertEqual(len(self.logged()), count)

    def test_a_token_in_the_error_is_hidden(self):
        self.two()
        token = "gh" + "p_" + "q" * 36
        self.assertNotIn(token, self.ticked(TypeError(token)))
        self.assertEqual(len(self.logged()), 1)
        self.assertNotIn(token, (self.engine.store.root / tick.HOOKS).read_text(encoding="utf-8") + self.logged()[0][2])

    def test_a_log_that_cannot_be_written_stops_no_run(self):
        self.two()
        with mock.patch.object(self.engine.store, "note", side_effect=OSError("disk full")):
            said = self.ticked(TypeError("an odd shape"), act=lambda: tick.advance_all(self.engine))
        self.assertEqual(self.at("other-bug"), ("ai-review", "working"))
        for words in ("TypeError: an odd shape", "OSError: disk full"):
            self.assertIn(words, said)

    def test_an_error_of_the_log_that_cannot_be_printed_stops_no_run(self):
        self.two()
        advance = self.engine.advance
        strict = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        with mock.patch.object(self.engine, "advance", lambda run: self.fail("odd") if run.key == "old-bug" else advance(run)), mock.patch.object(self.engine.store, "note", side_effect=OSError("odd \udcff")), contextlib.redirect_stdout(strict):
            tick.advance_all(self.engine)
        strict.flush()
        self.assertEqual(self.at("other-bug"), ("ai-review", "working"))
        self.assertIn("OSError: odd \\udcff", strict.buffer.getvalue().decode())

    def test_a_stop_of_the_tick_itself_still_ends_it(self):
        self.two()
        for stop in (KeyboardInterrupt, SystemExit):
            with self.subTest(stop), self.assertRaises(stop):
                self.ticked(stop())
        self.assertEqual(self.at("other-bug"), ("build", "working"))

    def test_whichever_runs_raise_each_other_run_gets_its_turn(self):
        rng, store = random.Random(1344), self.engine.store
        keys = [f"k{n}" for n in range(6)]
        for key in keys:
            store.save(Run(repo=self.NAME, key=key, repo_path=str(self.repo), base="main", pipeline=pipeline("build"), stands="working"))
        for _ in range(60):
            broken = {key: (rng.choice(ERRORS), rng.choice(["end_if_merged", "rework", "live_tick", "advance"])) for key in keys if rng.random() < 0.5}
            before, moved = {key: store.path(self.NAME, key).read_bytes() for key in keys}, []

            def turn(place):
                def act(run):
                    error, where = broken.get(run.key, (None, ""))
                    if where == place:
                        run.reason = "half moved"
                        raise error("odd")
                    if place == "advance":
                        moved.append(run.key)
                    return run
                return act

            with contextlib.ExitStack() as patches, contextlib.redirect_stdout(io.StringIO()):
                for place in ("end_if_merged", "rework", "live_tick", "advance"):
                    patches.enter_context(mock.patch.object(self.engine, place, turn(place)))
                tick.advance_all(self.engine)
            self.assertEqual(moved, [key for key in keys if key not in broken])
            self.assertEqual({key: store.path(self.NAME, key).read_bytes() for key in keys}, before)


if __name__ == "__main__":
    unittest.main()

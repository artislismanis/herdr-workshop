"""A run file that can't be read costs that run alone: docs/reference/run-files.md, "A run file that can't be read"."""

import isolation  # noqa: F401
import json
import random
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from fakes import Case, to_draft  # noqa: E402
from test_focus import PR, World  # noqa: E402
from test_run_format import Case as Commands  # noqa: E402
from workshop import acting, doctor, launch, merging, remind, tick  # noqa: E402
from workshop.features import question_guard  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.store import FORMAT, Run, Store, UnknownFormat  # noqa: E402

URL = "https://github.com/o/r/pull/9"
BREAKS = {
    "bad JSON": lambda text: text[: len(text) // 2],
    "a field gone": lambda text: json.dumps({k: v for k, v in json.loads(text).items() if k != "pipeline"}),
    "a wrong type": lambda text: json.dumps(json.loads(text) | {"loops": "x"}),
}


def break_file(store, key, how="bad JSON", repo="repo"):
    path = store.path(repo, key)
    path.write_text(BREAKS[how](path.read_text(encoding="utf-8")), encoding="utf-8")
    return path


class Stored(Case):
    def setUp(self):
        super().setUp()
        self.store = self.engine.store
        for key in "123":
            self.save(key)

    def save(self, key, **fields):
        self.store.save(Run("repo", key, "/repo", "main", {"name": "x", "steps": [{"id": "build", "kind": "agent"}]}, **fields))

    def keys(self):
        return [run.key for run in self.store.all()]

    def test_each_way_leaves_that_run_out_and_is_named_until_mended(self):
        others = {
            "not an object": "[]",
            "null where Run takes none": json.dumps(json.loads(self.store.path("repo", "2").read_text(encoding="utf-8")) | {"reason": None}),
            "nested too deep": '{"repo": ' + "[" * 100_000 + "]" * 100_000 + "}",
            "not UTF-8": b"\xff",
        }
        path = self.store.path("repo", "2")
        whole = path.read_bytes()
        cases = {name: change(whole.decode()) for name, change in BREAKS.items()} | others
        for how, broken in cases.items():
            with self.subTest(how):
                path.write_bytes(broken if isinstance(broken, bytes) else broken.encode())
                before = path.read_bytes()
                self.assertEqual((self.keys(), self.store.left_out), (["1", "3"], [path]))
                for use in (lambda: self.store.load("repo", "2"), lambda: self.save("2")):
                    self.assertRaisesRegex(ValueError, str(path), use)
                self.assertEqual(path.read_bytes(), before)
                path.write_bytes(whole)
                self.assertEqual((self.keys(), self.store.left_out), (["1", "2", "3"], []))

    def test_a_whole_number_loads_a_shut_file_is_left_out_and_a_gone_one_takes_no_slot(self):
        path = self.store.path("repo", "2")
        path.write_text(json.dumps(json.loads(path.read_text(encoding="utf-8")) | {"queued_at": 5, "from_later": 1}), encoding="utf-8")
        self.assertEqual(self.keys(), ["1", "2", "3"])
        real = Path.read_text

        for failure, left in ((FileNotFoundError, []), (PermissionError, [path])):

            def fails(file, *args, **kwargs):
                if file.name == path.name:
                    raise failure(file)
                return real(file, *args, **kwargs)

            with self.subTest(failure.__name__), mock.patch.object(Path, "read_text", fails):
                fresh = Store(self.store.root)
                self.assertEqual(([run.key for run in fresh.all()], fresh.left_out), (["1", "3"], left))

    def test_an_unknown_format_still_stops_past_a_bad_file(self):
        break_file(self.store, "1")
        path = self.store.path("repo", "2")
        path.write_text(json.dumps(json.loads(path.read_text(encoding="utf-8")) | {"format": FORMAT + 1}), encoding="utf-8")
        self.assertRaises(UnknownFormat, self.store.all)

    def test_property_the_doctor_and_the_store_agree_and_the_bytes_stay(self):
        dice, path = random.Random(1627), self.store.path("repo", "2")
        whole = json.loads(path.read_text(encoding="utf-8"))
        for case in range(150):
            saved = whole | {dice.choice(list(whole)): dice.choice((None, True, 3, 1.5, "a", [], ["a"], {}, {"a": "b"})) for _ in range(dice.randrange(1, 3))}
            saved["format"] = FORMAT
            text = json.dumps(saved)
            path.write_text(text if dice.random() < 0.9 else text[: dice.randrange(len(text))], encoding="utf-8")
            before = path.read_bytes()
            self.keys()
            self.assertEqual(bool(self.store.left_out), str(path) in doctor.saved_files(self.store.root)[0].detail, (case, text))
            if self.store.left_out:
                self.assertRaises(ValueError, self.save, "2")
                self.assertEqual(path.read_bytes(), before, case)

    def test_a_left_out_run_takes_a_slot(self):
        self.save("1", stands="working")
        break_file(self.store, "2")
        launch.set_room(self.engine, {"max_active": 2})
        self.assertTrue(self.engine.full())
        self.assertTrue(launch.no_room(self.engine, {"max_active": 2}))
        self.assertIn(str(self.store.path("repo", "2")), launch.slots_taken(self.engine, {"max_active": 2}, ""))
        self.save("prep-7")
        break_file(self.store, "prep-7")
        self.assertTrue(launch.being_prepared(self.engine, "repo", "7"))  # so its queued work item waits

    def test_property_a_left_out_run_drops_and_merges_nothing(self):
        cfg = {"operator": {"act": ["merge-finished", "merge"]}, "repos": {"repo": {"merge": "admin", "path": str(self.root)}}}
        self.save("rev-9", independent=True, stands="stop", pr=URL)
        self.save("check-1", check_of="1", pr=URL)
        self.store.note("repo", "1", "step", step="pr", state="done", pr=URL)
        entry = {URL: {"repo": "repo", "key": "1", "ended": "", "had": [], "at": 0.0}}
        for name in (tick.APPROVALS, tick.WATCH):
            self.store.write(name, entry)
        self.store.write(remind.NOTICED, {"repo/1": ["stop", 1, 2.0]})
        path, dice = self.store.path("repo", "1"), random.Random(1628)
        whole = path.read_text(encoding="utf-8")
        with mock.patch.object(launch, "github_repo", lambda path: "o/r"):
            for case in range(20):  # each tick after the first finds the same saved state
                wrong = json.dumps(json.loads(whole) | {dice.choice(("step", "loops", "pr", "state")): [case]})
                path.write_text(wrong if case % 2 else whole[: dice.randrange(len(whole))], encoding="utf-8")
                tick.tick(self.engine, {"repos": {}, "max_active": 0})
                remind.notice(self.store, SimpleNamespace(asks=lambda: []), 1000.0, lambda *said: None)
                self.assertEqual([self.store.read(name).keys() for name in (tick.APPROVALS, tick.WATCH)], [entry.keys()] * 2, case)
                self.assertIn("repo/1", self.store.read(remind.NOTICED), case)
                self.assertEqual([self.store.load("repo", key).over for key in ("rev-9", "check-1")], [False, False], case)
                self.assertEqual(merging.local_hold(self.engine, cfg, URL)[0], "held", case)
            self.assertRaisesRegex(ToolError, str(path), merging.merge, self.engine, cfg, URL)
            self.assertNotIn(str(path), merging.local_hold(self.engine, cfg, URL.replace("/9", "/8"))[1])

    def test_a_guard_on_an_agent_answers_as_before(self):
        self.save("1", worktree=str(self.root))
        break_file(self.store, "1")
        self.assertRaises(ValueError, acting.in_run, [self.store.root], str(self.root))
        event = {"tool_input": {"questions": [{"question": "Which?"}]}}
        self.assertEqual(question_guard.before(self.engine, {"repos": {}}, event)[0], 1)


class Ticked(Case):
    def test_the_tick_moves_the_other_runs_and_names_the_file(self):
        for how in BREAKS:
            with self.subTest(how):
                self.setUp()
                runs = [self.engine.start("repo", f"DE-{n}", self.root, "main", to_draft(), self.source) for n in (1, 2, 3)]
                for run in runs:
                    run.below = "" if run.key == "DE-1" else "DE-1"
                    run.reviewed_by = "" if run.key == "DE-1" else "DE-1"
                    self.engine.store.save(run)
                    (self.engine.store.folder(run) / "tasks.md").write_text("## Decision\n\nAsk: B?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n\nVERDICT: READY\n", encoding="utf-8")
                    self.tools.statuses[run.agent] = "idle"
                path = break_file(self.engine.store, "DE-1", how)
                before = path.read_bytes()
                with mock.patch("builtins.print") as said:
                    tick.tick(self.engine, {"repos": {}, "max_active": 0})  # nothing new starts
                self.assertIn(str(path), str(said.call_args_list))
                self.assertEqual({event["key"] for event in self.engine.store.history() if event["type"] == "spent"}, {"DE-2", "DE-3"})  # their turns were read
                self.assertEqual(path.read_bytes(), before)

    def test_no_checkout_or_pane_of_a_left_out_run_goes(self):
        run = self.start()
        self.engine.start("repo", "DE-2", self.root, "main", to_draft(), self.source)
        path = break_file(self.engine.store, "DE-2")
        run.stands, pane = "stop", run.pane
        self.engine.save(run)
        self.engine.drop(run)
        self.assertIn(str(path), str([event.get("reason") for event in self.engine.store.history() if event["type"] == "kept_worktree"]))
        self.assertEqual(self.tools.removed, [])
        self.assertNotIn(pane, self.tools.closed)


class Focus(World):
    def test_each_left_out_file_has_a_line_above_the_others(self):
        self.run_("1")
        self.run_("2")
        self.run_("3")
        path = break_file(self.store, "2", repo="r")
        self.cfg["max_active"] = 1
        lines = self.lines()
        said = [line["text"] for line in lines]
        self.assertIn(f"{path} can't be read", said[0])
        self.assertIn("workshop doctor", said[0])
        self.assertEqual((lines[0]["check"], lines[0]["unread"]), ("left_out", True))
        self.assertIn("3 runs are going, over max_active of 1", said)


class Command(Commands):
    def test_start_and_explain_name_the_file_and_leave_it(self):
        path = self.rewrite("T", repo="r")
        path.write_text("{", encoding="utf-8")
        for argv in (("start", "r", "T"), ("start", "r", "T", "--restart"), ("explain", "r/T")):
            with self.subTest(argv):
                code, _, err = self.main(*argv)
                self.assertEqual((code, len(err.strip().splitlines())), (1, 1), err)
                self.assertIn(str(path), err)
                self.assertIn("workshop doctor", err)
        self.assertEqual(path.read_text(encoding="utf-8"), "{")
        self.assertEqual([event["type"] for event in self.store.history() if event["type"] == "claimed"], [])


if __name__ == "__main__":
    unittest.main()

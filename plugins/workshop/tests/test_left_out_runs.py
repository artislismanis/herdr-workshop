"""A run file that can't be read costs that run alone: docs/reference/run-files.md, "A run file that can't be read"."""

import isolation  # noqa: F401
import json
import random
import unittest
from types import SimpleNamespace
from unittest import mock

from fakes import Case, to_draft  # noqa: E402
from test_blocking import World as Queued  # noqa: E402
from test_focus import World  # noqa: E402
from test_run_format import Case as Commands  # noqa: E402
from workshop import acting, doctor, launch, remind, tick  # noqa: E402
from workshop.board import BACKLOG, Board  # noqa: E402
from workshop.features import page, question_guard, queue_order  # noqa: E402
from workshop.store import FORMAT, Run  # noqa: E402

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
        path.unlink()
        path.symlink_to("gone")  # listed, but not there to read
        self.assertEqual((self.keys(), self.store.left_out), (["1", "3"], []))
        path.unlink()
        path.mkdir()  # there, but it can't be opened
        self.assertEqual((self.keys(), self.store.left_out), (["1", "3"], [path]))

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
        self.assertTrue(self.engine.full() and launch.no_room(self.engine, {"max_active": 2}))
        self.assertIn(str(self.store.path("repo", "2")), launch.slots_taken(self.engine, {"max_active": 2}, ""))
        self.save("prep-7")
        break_file(self.store, "prep-7")
        self.assertTrue(launch.being_prepared(self.engine, "repo", "7"))  # so its queued work item waits

    def test_what_you_were_told_of_a_left_out_run_is_not_told_again(self):
        self.store.write(remind.NOTICED, {"repo/1": ["stop", 1, 2.0]})
        break_file(self.store, "1")
        remind.notice(self.store, SimpleNamespace(asks=lambda: []), 1000.0, lambda *said: None)
        self.assertIn("repo/1", self.store.read(remind.NOTICED))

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


class Focus(World):
    def test_each_left_out_file_has_a_line_above_the_others(self):
        for key in "123":
            self.run_(key)
        path = break_file(self.store, "2", repo="r")
        self.cfg["max_active"] = 1
        lines = self.lines()
        said = [line["text"] for line in lines]
        self.assertRegex(said[0], f"{path} can't be read.*workshop doctor")
        self.assertEqual((lines[0]["check"], lines[0]["unread"]), ("left_out", True))
        self.assertIn("3 runs are going, over max_active of 1", said)
        self.cfg["max_active"] = 4
        self.poll(("9", "new"))
        self.assertIn("Agents at work: 3, free slots: 1,", self.said("free_slot"))
        self.cfg["max_active"] = 3
        self.poll(("8", "queued"))
        self.assertIn("with 3 runs going, over max_active of 3", self.said("queue"))


class Stacks(Queued):
    def test_a_work_item_blocked_by_a_left_out_run_waits_and_each_view_still_opens(self):
        self.table["stack"] = True
        self.github.add(1, labels=("ai-claimed",))
        self.github.add(2, 1)
        self.look()
        self.run_of(1, pr="u", text_up="u", stands="finished")
        whole = self.store.path("r", "1").read_bytes()

        def waits():
            board = Board(self.engine, self.cfg, lambda: 500.0)
            board.tab = BACKLOG
            views = "\n".join(line.text for line in board.listing(200)), page.write(self.engine, self.cfg).read_text(encoding="utf-8")
            return ["r/2" in self.status(), *(bool(one["waits"]) for one in queue_order.up_next(self.engine, self.cfg)), *("waits for #1" in view for view in views)]

        for how in BREAKS:
            with self.subTest(how):
                path = break_file(self.store, "1", how, repo="r")
                self.assertEqual((waits(), self.tick()), ([True] * 4, []))
                path.write_bytes(whole)
                self.assertEqual((self.tick(), waits()), (["2 on 1"], [False] * 4))


class Command(Commands):
    def test_status_has_a_line_for_each_left_out_file_until_it_is_mended(self):
        paths = [self.rewrite(key) for key in "123"][:2]
        whole = [path.read_bytes() for path in paths]
        said = lambda: [line for line in self.main("status")[1].splitlines() if line.startswith("left out")]
        self.assertEqual(said(), [])
        for path in paths:
            path.write_text("{", encoding="utf-8")
        self.assertEqual(said(), [f"left out  {path} can't be read, see workshop doctor" for path in paths])
        for path, good in zip(paths, whole):
            path.write_bytes(good)
        self.assertEqual(said(), [])

    def test_explain_names_the_file_and_leaves_it(self):
        path = self.rewrite("T")
        path.write_text("{", encoding="utf-8")
        code, _, err = self.main("explain", "r/T")
        self.assertEqual((code, path.read_text(encoding="utf-8")), (1, "{"))
        self.assertRegex(err, f"{path} can't be read.*workshop doctor")


if __name__ == "__main__":
    unittest.main()

"""`workshop start` once `max_active` runs are going: the Principal's joins the queue, and a person's starts as ever. Each test goes through the command, with the real lock."""

import isolation  # noqa: F401
import contextlib
import fcntl
import io
import json
import os
import random
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cli_patch import cli_patch  # noqa: E402
from fakes import FakeSource, FakeThrottle, FakeTools  # noqa: E402
from workshop import tick  # noqa: E402
from workshop.__main__ import main  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.launch import running  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.sources import make_source  # noqa: E402
from workshop.store import Store  # noqa: E402

RATED = ("size-s", "risk-low")
HOLDS = "max_active is 2, and these runs hold the slots: "


class Tracker(FakeSource):
    """A GitHub-like source with several work items, each S-low, and `ai` as the way into the queue."""

    label = "ai"

    def __init__(self):
        super().__init__()
        self.held_by = {key: list(RATED) for key in "123456789"}
        self.writes, self.shut, self.refuses = [], set(), set()

    def labels(self, key):
        return list(self.held_by[key])

    def ready(self):
        return [key for key, labels in self.held_by.items() if "ai" in labels and key not in self.shut]

    def body(self, key):
        return "Body"

    def tag(self, key, label):
        self.writes.append((key, label))
        self.held_by[key].append(label)

    def untag(self, key, label):
        self.held_by[key].remove(label)

    def move(self, key, stage):
        if key in self.refuses:
            raise ToolError("no such move")
        self.writes.append((key, stage))

    def claim(self, key):
        self.claimed.append(key)
        self.held_by[key] = [label for label in self.held_by[key] if label != "ai"]

    def closed(self, key):
        return key in self.shut


class Start(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.state = self.root / "xdg" / "workshop"
        self.tracker, self.tools, self.cap = Tracker(), FakeTools(self.root), 2
        self.table, self.top = 'source = "github"\nwithout_me = { queue = ["S-low"] }\n', ""
        self.source = lambda *_: self.tracker

    @contextlib.contextmanager
    def world(self, person=""):
        """What a command runs in: the Principal's shell, the person's terminal or a key on the board."""
        config = self.root / "config.toml"
        config.write_text(f'max_active = {self.cap}\n{self.top}[repos.r]\npath = "{self.root}"\n{self.table}', encoding="utf-8")
        env = {"WORKSHOP_CONFIG": str(config), "XDG_STATE_HOME": str(self.root / "xdg"), "CLAUDECODE": "" if person == "terminal" else "1", "WORKSHOP_VIA": "board" if person == "board" else ""}

        def build(_tools, store, source_for, _throttle, *rest, **how):
            return Engine(self.tools, store, source_for, FakeThrottle(), *rest, **how)

        with mock.patch.dict(os.environ, env), cli_patch("Engine", side_effect=build), cli_patch("make_source", side_effect=lambda *args: self.source(*args)), \
                cli_patch("timed_tick", side_effect=lambda engine, cfg, root: tick.start_ready(engine, cfg)), mock.patch("sys.stdin", mock.Mock(**{"isatty.return_value": person == "terminal"})):
            yield

    def run_main(self, *argv, person=""):
        out, err = io.StringIO(), io.StringIO()
        with self.world(person), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def start(self, *words, person=""):
        return self.run_main("start", "r", *words, person=person)

    def fill(self, *keys):
        for key in keys or ("1", "2"):
            self.assertEqual(self.start(key, person="board")[0], 0)
        self.tracker.writes.clear()

    def going(self):
        return sorted(run.key for run in running(mock.Mock(store=Store(self.state))))

    def end(self, key):
        store = Store(self.state)
        run = store.load("r", key)
        run.stands = "finished"
        store.save(run)

    def queued(self):
        return self.tracker.ready()


class AtTheCap(Start):
    def test_a_start_by_the_principal_is_queued_and_makes_no_run(self):
        self.fill()
        code, out, err = self.start("3")
        self.assertEqual((code, err), (0, ""))
        self.assertIn(f"r/3 is queued and wasn't started. {HOLDS}r/1, r/2. It starts by itself when a slot is free", out)
        self.assertEqual((self.going(), self.queued()), (["1", "2"], ["3"]))
        self.assertEqual(self.tracker.claimed, ["1", "2"])
        self.assertEqual(self.tracker.writes, [("3", "ai"), ("3", "queued")])

    def test_with_a_slot_free_it_starts_at_once(self):
        self.fill("1")
        self.assertEqual(self.start("3")[0], 0)
        self.assertEqual((self.going(), self.queued()), (["1", "3"], []))

    def test_of_two_in_a_call_the_first_takes_the_last_slot_and_the_second_is_queued(self):
        self.fill("1")
        code, out, _ = self.start("3", "4")
        self.assertEqual((code, self.going(), self.queued()), (0, ["1", "3"], ["4"]))
        self.assertIn(f"r/4 is queued and wasn't started. {HOLDS}r/1, r/3.", out)

    def test_a_tick_starts_it_once_a_slot_is_free(self):
        self.fill()
        self.start("3")
        self.assertEqual(self.run_main("tick")[0], 0)
        self.assertEqual((self.going(), self.queued()), (["1", "2"], ["3"]))
        self.end("1")
        self.assertEqual(self.run_main("tick")[0], 0)
        self.assertEqual((self.going(), self.queued()), (["2", "3"], []))

    def test_a_person_starts_it_from_the_board_and_from_a_terminal(self):
        self.fill()
        self.assertEqual(self.start("3", person="board")[0], 0)
        self.assertEqual(self.start("4", person="terminal")[0], 0)
        self.assertEqual((self.going(), self.queued()), (["1", "2", "3", "4"], []))

    def test_what_without_me_refuses_stays_refused_with_no_label(self):
        self.tracker.held_by |= {"3": ["size-m", "risk-low"], "4": ["size-s"], "5": []}
        before = {key: list(labels) for key, labels in self.tracker.held_by.items()}
        for free in (True, False):
            if not free:
                self.fill()
            for key, why in (("3", "M-low, which repos.r.without_me.queue leaves out"), ("4", "has no size or no risk"), ("5", "has no size or no risk")):
                with self.subTest(free=free, key=key):
                    code, out, err = self.start(key)
                    self.assertEqual((code, out), (1, ""))
                    self.assertIn(why, err)
                    self.assertNotIn("max_active", err)
                    self.assertEqual(self.tracker.held_by[key], before[key])
        self.assertEqual(self.tracker.writes, [])

    def test_a_work_item_that_cant_start_is_refused_and_not_queued(self):
        self.fill()
        self.tracker.guard_reason = "blocked by #9."
        code, _, err = self.start("3")
        self.assertEqual((code, self.queued(), self.tracker.writes), (1, [], []))
        self.assertIn("3: blocked by #9.", err)

    def test_one_with_a_run_is_refused_as_ever_at_the_cap_or_not(self):
        self.fill()
        for ended in ("", "1"):
            with self.subTest(ended=ended):
                if ended:
                    self.end(ended)
                code, _, err = self.start("2")
                self.assertEqual((code, self.tracker.writes), (1, []))
                self.assertIn("2 already has a run. Use workshop resume r/2, or start it with --restart", err)

    def test_a_restart_waits_for_a_slot_and_is_never_queued(self):
        self.fill("1", "2", "3")
        self.end("3")
        code, out, err = self.start("3", "--restart")
        self.assertEqual((code, out, self.queued(), self.going()), (1, "", [], ["1", "2"]))
        self.assertIn(f"the queue can't take a restart. {HOLDS}r/1, r/2. Try again when a slot is free.", err)
        self.assertEqual(self.tracker.claimed, ["1", "2", "3"])

    def test_a_restart_of_a_run_that_holds_a_slot_takes_its_own(self):
        self.fill()
        self.assertEqual(self.start("2", "--restart")[0], 0)
        self.assertEqual((self.going(), self.tracker.claimed), (["1", "2"], ["1", "2", "2"]))

    def test_over_cap_skips_the_last_editor_and_not_max_active(self):
        self.fill()
        self.tracker.guard_reason = "someone else edited it last."
        code, out, _ = self.start("3", "--over-cap")
        self.assertEqual((code, self.going(), self.queued()), (0, ["1", "2"], ["3"]))
        self.assertIn("The queue doesn't keep --over-cap, so the check on who edited the work item last applies.", out)

    def test_a_tracker_that_refuses_leaves_no_label_and_the_next_still_gets_its_turn(self):
        self.fill()
        self.tracker.refuses = {"3"}
        code, out, err = self.start("3", "4")
        self.assertEqual((code, self.going(), self.queued()), (1, ["1", "2"], ["4"]))
        self.assertIn("workshop: 3: no such move", err)
        self.assertIn("r/4 is queued", out)

    def test_a_closed_work_item_is_refused(self):
        self.fill()
        self.tracker.shut = {"3"}
        code, _, err = self.start("3")
        self.assertEqual((code, self.tracker.writes), (1, []))
        self.assertIn("3 is closed, so it was neither started nor queued.", err)

    def test_a_split_part_no_one_named_is_left_alone(self):
        self.fill()
        with mock.patch.object(Store, "parts", return_value=["4"]):
            self.assertEqual(self.start("3")[0], 0)
        self.assertEqual(self.queued(), ["3"])

    def test_one_its_tracker_doesnt_list_yet_says_so(self):
        self.fill()
        self.tracker.ready = lambda: []
        code, out, _ = self.start("3")
        self.assertEqual((code, "ai" in self.tracker.labels("3")), (0, True))
        self.assertIn("Its tracker doesn't list it as ready yet.", out)

    def test_a_live_check_starts_past_its_cap(self):
        self.cap, self.top = 1, "[live_check]\ninside = true\n"
        self.assertEqual(self.start("3", "4")[0], 0)
        self.assertEqual(self.going(), ["3", "4"])

    def test_two_starts_at_the_same_moment_share_no_slot(self):
        self.fill("1")
        codes, out = [], io.StringIO()
        with self.world(), contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            with (self.state / "lock").open("w") as held:
                fcntl.flock(held, fcntl.LOCK_EX)
                both = [threading.Thread(target=lambda key=key: codes.append(main(["start", "r", key]))) for key in "34"]
                for one in both:
                    one.start()
                until = time.monotonic() + 30
                while len(list((self.state / "queue").glob("[0-9]*"))) < 2 and time.monotonic() < until:
                    time.sleep(0.01)
                self.assertEqual(len(list((self.state / "queue").glob("[0-9]*"))), 2)
            for one in both:
                one.join(30)
        self.assertEqual(codes, [0, 0])
        (started,), (waits,) = set(self.going()) - {"1"}, self.queued()
        self.assertEqual({started, waits}, {"3", "4"})
        self.assertIn(f"r/{waits} is queued and wasn't started. {HOLDS}r/1, r/{started}.", out.getvalue())


class Rules(Start):
    """The two rules that hold for any order of commands, on made-up ones from a fixed seed."""

    def test_no_start_by_the_principal_adds_a_run_at_the_cap(self):
        dice, at_cap = random.Random(1352), 0
        for step in range(150):
            self.cap = dice.choice((0, 1, 2, 2, 3))
            if self.going() and dice.random() < 0.35:
                self.end(dice.choice(self.going()))
            if dice.random() < 0.1:
                self.start(dice.choice("123456789"), "--restart", person="board")
            before = len(self.going())
            words = [*dice.sample("123456789", dice.choice((1, 1, 2))), *(flag for flag in ("--restart", "--over-cap") if dice.random() < 0.4)]
            _, out, err = self.start(*words)
            with self.subTest(step=step, words=words, cap=self.cap, said=out + err):
                self.assertLessEqual(len(self.going()), max(before, self.cap))
            at_cap += before >= self.cap
        self.assertGreater(at_cap, 30)

    def test_a_second_start_changes_nothing_and_says_it_is_queued(self):
        dice = random.Random(1352)
        self.fill()
        for turn in range(40):
            key, flags = dice.choice("3456789"), ["--over-cap"] if dice.random() < 0.3 else []
            self.tracker.held_by[key] = dice.sample([*RATED, "bug", "ai"][: dice.choice((3, 4))], 3) if dice.random() < 0.5 else list(RATED)
            first = self.start(key, *flags)
            if first[0]:
                continue  # refused, as it has no size or no risk
            before = json.dumps([self.tracker.held_by, self.tracker.writes, self.tracker.claimed, self.going()])
            code, out, _ = self.start(key, *flags)
            with self.subTest(turn=turn, key=key, flags=flags):
                self.assertEqual(json.dumps([self.tracker.held_by, self.tracker.writes, self.tracker.claimed, self.going()]), before)
                self.assertEqual(code, 0)
                self.assertIn(f"r/{key} is already queued and wasn't started. {HOLDS}r/1, r/2.", out)


class NoLabels(Start):
    """Sources with no label to add: a folder of files, and a script."""

    def setUp(self):
        super().setUp()
        self.source, self.cap = make_source, 0
        self.intents = self.root / "intents"
        (self.intents / "held").mkdir(parents=True)
        self.state.mkdir(parents=True)

    def rate(self, key):
        store = Store(self.state)
        store.note("r", f"prep-{key}", "sized", size="S", by="you", suggested="")
        store.note("r", f"prep-{key}", "rated", risk="low", by="you", suggested="")

    def test_a_file_is_in_the_queue_already_and_a_held_one_moves_up(self):
        self.table = f'source = "markdown"\nintents = "{self.intents}"\nwithout_me = {{ queue = ["S-low"] }}\n'
        (self.intents / "one.md").write_text("# One\n", encoding="utf-8")
        (self.intents / "held" / "two.md").write_text("# Two\n", encoding="utf-8")
        self.rate("two")
        code, out, err = self.start("one", "two")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("r/one is already queued and wasn't started.", out)
        self.assertIn("r/two is queued and wasn't started.", out)
        self.assertEqual((self.going(), sorted(p.name for p in self.intents.glob("*.md"))), ([], ["one.md", "two.md"]))

    def test_an_id_its_script_no_longer_lists_is_refused(self):
        script = self.root / "feed.sh"
        script.write_text("#!/bin/sh\necho '[]'\n", encoding="utf-8")
        script.chmod(0o755)
        self.table = f'without_me = {{ queue = ["S-low"] }}\nsources = [{{ provider = "command", command = ["{script}"], trusted = true }}]\n'
        saved = self.state / "commands" / "r" / "cmd"
        saved.mkdir(parents=True)
        (saved / "err-1.json").write_text(json.dumps({"title": "Crash", "body": "Trace.", "labels": list(RATED)}), encoding="utf-8")
        code, out, err = self.start("cmd:err-1")
        self.assertEqual((code, out, self.going()), (1, "", []))
        self.assertIn("cmd:err-1 was neither started nor queued, as its source doesn't list it as ready.", err)


class Brief(unittest.TestCase):
    def test_the_brief_of_the_principal_says_so_in_one_line(self):
        text = (Path(__file__).resolve().parents[1] / "principal-chat.md").read_text(encoding="utf-8")
        self.assertEqual(len([line for line in text.splitlines() if "`workshop start`" in line and "queue" in line and "`max_active`" in line]), 1)


if __name__ == "__main__":
    unittest.main()

"""The board reads its files beside the keys, and parses only what changed."""

import isolation  # noqa: F401
import collections
import curses
import json
import os
import random
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from workshop import board as boards, merging, store as stores  # noqa: E402
from workshop.board import Ask, Board  # noqa: E402
from workshop.features import asks, second_check  # noqa: E402
from workshop.store import FOCUS, Log, Run, Store, UnknownFormat, run_from  # noqa: E402
from board_fakes import PIPELINE, run  # noqa: E402
from test_board_keys import Screen  # noqa: E402
from test_board_scale import fake_engine  # noqa: E402

URL = "https://github.com/o/r/pull/7"
LANDING = {"operator": {"act": ["merge-finished", "merge"]}, "repos": {"r": {"without_me": {"merge": ["S-low"]}}}}


class Left(Exception):
    """The script of a terminal has run out."""


class Scripted(Screen):
    """Each wait for a key runs the next step, which gives the key or nothing."""

    def __init__(self, steps):
        super().__init__(160)
        self.steps, self.delay, self.event = list(steps), 1000, None

    def timeout(self, delay):
        self.delay = delay

    def getch(self):
        if not self.delay:
            return curses.ERR
        if not self.steps:
            raise Left
        found = self.steps.pop(0)()
        return curses.ERR if found is None else found


class Held:
    """Holds each read made beside the keys as it leaves `owner.name`, until `release`. With `inline`, a read made where the keys are taken is held too, so a test of the keys fails there."""

    def __init__(self, case, owner, name, inline=False):
        self.reached, self.release = threading.Event(), threading.Event()
        real = getattr(owner, name)

        def held(*args, **kwargs):
            found = real(*args, **kwargs)
            if inline or threading.current_thread() is not threading.main_thread():
                self.reached.set()
                assert self.release.wait(10), "no key was taken while the read was held"
            return found

        patched = mock.patch.object(owner, name, held)
        patched.start()
        self.stop = patched.stop
        case.addCleanup(patched.stop)
        case.addCleanup(self.release.set)


class World(unittest.TestCase):
    cfg = {"repos": {}}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name))
        self.writes = 0
        for key in "123":
            self.save(key)
        self.board = self.opened()

    def opened(self):
        board = Board(fake_engine(self.store), self.cfg, lambda: 500.0)
        board.meter.read = lambda: {}
        return board

    def touched(self, path):
        """Two writes in a row can share a time, which the board reads as no change."""
        self.writes += 1
        os.utime(path, ns=(self.writes, self.writes))

    def save(self, key, stands="stop", **fields):
        self.store.save(run(key, stands, **{"reason": f"Stuck {key}"} | fields))
        self.touched(self.store.root / "runs")

    def log(self, kind="step", key="1", **fields):
        with (self.store.root / "events.jsonl").open("a", encoding="utf-8") as out:
            out.write(json.dumps({"at": "2026-10-31T12:30:00Z", "type": kind, "repo": "r", "key": key, **fields}) + "\n")
        self.touched(self.store.root / "events.jsonl")

    def shown(self, board=None):
        """The runs, the decisions and the list, as one screen has them."""
        board = board or self.board
        board.tab, board.picked, board.open = 0, None, None
        return [(r.key, r.stands, r.reason) for r in board.runs], [(d.number, d.ask) for d in board.decisions], [line.text for line in board.lines(160)]

    def looked(self):
        """Reloads as the loop does, to the end of the read."""
        self.board.look()
        while self.board.aside:
            assert self.board.aside.done.wait(20)
            self.board.look()

    def beside(self, held):
        """Starts a read that stays at work."""
        self.board.look()
        self.assertTrue(held.reached.wait(20))
        self.assertIsNotNone(self.board.aside)

    def let_go(self, held):
        held.release.set()
        self.assertTrue(self.board.aside.done.wait(20))
        held.stop()

    def loop(self, *steps):
        terminal = Scripted(steps)
        with mock.patch.object(boards.curses, "curs_set"), mock.patch.object(boards.curses, "mousemask"), mock.patch.object(boards.curses, "mouseinterval"), mock.patch.object(boards.curses, "getmouse", lambda: terminal.event), mock.patch.object(boards, "sys"), mock.patch.object(self.board, "colours", return_value=collections.defaultdict(int)):
            self.board.loop(terminal)


class Loop(World):
    def test_a_key_and_a_click_act_while_a_read_is_held(self):
        held = Held(self, asks, "listing", inline=True)
        seen = []

        def change():
            self.save("4")

        def key():
            self.assertTrue(held.reached.wait(20))
            seen.append(self.board.picked)
            return curses.KEY_DOWN

        def click():
            seen.append(self.board.picked)
            top, left = next((top, left) for top, left, _, action in self.board.regions if action == "tab:1")
            terminal = (0, left, top, 0, curses.BUTTON1_PRESSED)
            boards.curses.getmouse = lambda: terminal
            return curses.KEY_MOUSE

        def release():
            seen.append((self.board.tab, self.board.aside.done.is_set(), len(self.board.runs)))
            held.release.set()
            self.assertTrue(self.board.aside.done.wait(20))

        def shows():
            seen.append(len(self.board.runs))
            return ord("q")

        self.loop(change, key, click, release, lambda: None, shows)
        self.assertNotEqual(seen[0], seen[1])
        self.assertEqual(seen[2:], [(1, False, 3), 4])

    def test_quitting_does_not_wait_for_a_read(self):
        held = Held(self, asks, "listing")
        self.loop(lambda: self.save("4"), lambda: ord("q"))
        self.assertFalse(held.release.is_set())

    def test_quitting_halfway_through_a_write_leaves_each_file_whole(self):
        reached, release, real = threading.Event(), threading.Event(), os.replace
        self.addCleanup(release.set)

        def replace(made, path):
            if threading.current_thread() is not threading.main_thread():
                reached.set()
                release.wait(20)
            real(made, path)

        def leave():
            self.assertTrue(reached.wait(20))
            return ord("q")

        before = self.store.read(asks.STATE)
        with mock.patch("workshop.store.os.replace", replace):
            self.loop(lambda: self.save("4"), leave)
            for path in self.store.root.rglob("*.json"):
                json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(self.store.read(asks.STATE), before)
            aside = self.board.aside
            release.set()
            self.assertTrue(aside.done.wait(20))
        self.assertNotEqual(self.store.read(asks.STATE), before)

    def test_a_run_file_that_cannot_be_read_ends_the_board_as_it_would_in_line(self):
        for text, error in (("{", json.JSONDecodeError), ('{"format": 99, "key": "9"}', UnknownFormat)):
            with self.subTest(text=text):
                self.store.path("r", "9").write_text(text, encoding="utf-8")
                self.touched(self.store.root / "runs")
                with self.assertRaises(error) as inline:
                    self.board.reload()
                with self.assertRaises(error) as aside:
                    self.loop(lambda: None, lambda: None)
                self.assertEqual(str(aside.exception), str(inline.exception))


class OneWholeRead(World):
    def test_nothing_shows_until_the_whole_read_does(self):
        """A rule that always holds: a draw uses the runs, events and decisions of one whole read."""
        chance = random.Random(1349)
        parts = ((None, "read"), (self.store, "all"), (self.store, "read"), (boards.settle, "load"), (boards, "saved_landing"), (asks, "listing"))
        for turn in range(40):
            owner, name = chance.choice(parts)
            old = self.shown(), list(self.board.events), dict(self.board.by_run)
            key = str(chance.randrange(1, 6))
            self.save(key, chance.choice(("stop", "working", "finished")), reason=f"Turn {turn}")
            self.log(key=key, step="plan", state="running")
            held = Held(self, owner or self.board.log, name)
            self.beside(held)
            self.assertEqual((self.shown(), self.board.events, self.board.by_run), old, (turn, name))
            self.let_go(held)
            self.board.look()
            self.assertEqual(self.shown(), self.shown(self.opened()), (turn, name))
            self.looked()

    def test_an_earlier_read_never_replaces_a_later_one(self):
        """A rule that always holds, over reads that start, end and run in line in any order."""
        chance = random.Random(1350)
        held = Held(self, asks, "listing")
        version, showed = 0, 0
        for turn in range(200):
            step = chance.choice(("change", "look", "release", "reload"))
            if step == "change":
                version += 1
                held.release.set()  # a save waits on no read, and this lets the next one be held
                if self.board.aside:
                    self.board.aside.done.wait(20)
                self.save("1", reason=str(version))
                self.log(n=version)
                held.release.clear()
            elif step == "look":
                self.board.look()
            elif step == "release":
                held.release.set()
                if self.board.aside:
                    self.board.aside.done.wait(20)
            else:
                held.release.set()
                self.board.reload()
                held.release.clear()
            now = max((e.get("n", 0) for e in self.board.events), default=0)
            self.assertGreaterEqual(now, showed, (turn, step))
            reason = next(r.reason for r in self.board.runs if r.key == "1")
            self.assertEqual(int(reason) if reason.isdecimal() else 0, now, (turn, step))
            showed = now

    def test_a_change_during_a_read_is_picked_up_by_the_next(self):
        held = Held(self, self.store, "all")
        self.save("4")
        self.beside(held)
        self.save("5")
        self.let_go(held)
        self.looked()
        self.looked()
        self.assertEqual([r.key for r in self.board.runs], list("12345"))

    def test_a_snooze_made_during_a_read_stays(self):
        held = Held(self, asks, "listing")
        self.save("4")
        self.beside(held)
        threading.Timer(0.2, held.release.set).start()
        self.board.snooze(("r", "1"), "hour")
        self.assertEqual(self.board.standing().row_of(("r", "1")).group, "Snoozed")
        self.board.look()
        self.assertEqual(self.board.standing().row_of(("r", "1")).group, "Snoozed")

    def test_a_read_that_lands_under_a_card_leaves_it_and_the_notification_waits(self):
        card = Ask("r/1", "Which?", (), (), "Your answer", "answer", counted=True)
        self.board.begin_note(card)
        self.board.insert("half")
        self.board.picked = ("r", "1")
        self.store.write(FOCUS, {"ref": ["r", "2"], "at": 1.0})
        self.save("4")
        self.looked()
        self.assertEqual((self.board.asking, self.board.typed, self.board.picked, len(self.board.runs)), (card, "half", ("r", "1"), 4))
        self.board.press(boards.ESCAPE)
        self.log()
        self.looked()
        self.assertEqual(self.board.picked, ("r", "2"))

    def test_a_read_that_lands_under_a_card_leaves_the_picked_option(self):
        card = Ask("r/1", "Which?", (), (("One", "answer", "1"), ("Two", "answer", "2"), ("Three", "answer", "3")), "Your answer", "answer", counted=True)
        self.board.begin_note(card)
        self.board.press(curses.KEY_DOWN)
        self.save("4")
        self.looked()
        self.assertEqual((self.board.asking, self.board.choice, len(self.board.runs)), (card, 1, 4))

    def test_the_next_question_waits_for_a_read_begun_after_the_command(self):
        held = Held(self, asks, "listing")
        self.save("4")
        self.beside(held)
        self.save("1", "working")
        self.board.follow = {"r/1": None}
        self.board.follow_up()
        self.assertEqual((self.board.asking, self.board.follow, self.board.message), (None, {"r/1": None}, ""))
        self.let_go(held)
        self.board.look()
        self.board.follow_up()
        self.assertEqual((self.board.asking, self.board.follow, self.board.message), (None, {}, "1: working"))


class Cheap(World):
    cfg = LANDING

    def test_only_the_run_file_that_changed_is_parsed(self):
        for n in range(4, 30):
            self.save(str(n))
        self.board.reload()
        self.save("7", "working")
        with mock.patch("workshop.store.run_from", wraps=run_from) as parsed:
            self.assertTrue(self.board.reload())
        self.assertEqual(parsed.call_count, 1)

    def test_the_table_is_built_once_where_the_picked_row_still_waits(self):
        self.board.picked = ("r", "1")
        for change, picked, builds in ((lambda: self.save("2", "working"), ("r", "1"), 1), (lambda: self.save("1", "working"), None, 2)):
            with self.subTest(picked=picked):
                change()
                with mock.patch.object(self.board, "standing_of", wraps=self.board.standing_of) as built:
                    self.board.reload()
                self.assertEqual((self.board.picked, built.call_count), (picked, builds))

    def test_a_deleted_run_leaves_the_board_and_the_kept_runs(self):
        self.store.path("r", "2").unlink()
        self.touched(self.store.root / "runs")
        self.board.reload()
        self.assertEqual(([r.key for r in self.board.runs], len(self.board.parsed)), (["1", "3"], 2))

    def test_a_save_of_the_same_size_and_time_is_parsed_again(self):
        path = self.store.path("r", "2")
        before = path.stat()
        self.store.save(run("2", "stop", reason="Stuck 9"))
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.assertEqual((path.stat().st_size, path.stat().st_mtime_ns), (before.st_size, before.st_mtime_ns))
        self.touched(self.store.root / "runs")
        self.board.reload()
        self.assertEqual([r.reason for r in self.board.runs], ["Stuck 1", "Stuck 9", "Stuck 3"])

    def test_only_new_lines_of_the_log_are_parsed_where_a_draft_needs_a_merge_check(self):
        for n in range(50):
            self.log("sized", f"prep-{n}", size="S")
        self.save("5", "finished", pr=URL)
        self.board.reload()
        self.log("rated", "prep-5", risk="low")
        with mock.patch("workshop.store.json.loads", wraps=json.loads) as parsed, mock.patch.object(merging, "saved_cell", wraps=merging.saved_cell) as rated:
            self.board.reload()
        lines = set((self.store.root / "events.jsonl").read_bytes().splitlines())
        self.assertTrue(rated.called)
        self.assertEqual(len([call for call in parsed.call_args_list if isinstance(call.args[0], bytes) and call.args[0] in lines]), 1)
        self.assertEqual(len([call for call in parsed.call_args_list if isinstance(call.args[0], str) and '"prep-' in call.args[0]]), 0)

    def test_a_save_while_the_list_is_made_is_read_next(self):
        real = asks.listing

        def listing(engine, cfg, seen):
            found = real(engine, cfg, seen)
            self.save("8")
            return found

        self.save("4")
        with mock.patch.object(asks, "listing", listing):
            self.board.reload()
        self.assertTrue(self.board.reload())
        self.assertIn("8", [r.key for r in self.board.runs])

    def test_the_second_check_asks_for_no_run_file_where_it_is_handed_the_runs(self):
        cfg = {"repos": {"r": {"second_check": ["high"]}}}
        with mock.patch.object(self.store, "all", side_effect=AssertionError("read the run files")):
            self.assertEqual(second_check.bars(mock.Mock(store=self.store), cfg, "r", URL, "abc1234", []), "")


class Kept(unittest.TestCase):
    def test_a_list_once_given_out_never_changes(self):
        """A rule that always holds, for the list and the index of the log. It agrees with a whole read, too."""
        chance = random.Random(1351)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "events.jsonl"
            store, log, given = Store(Path(tmp)), Log(path), []
            for turn in range(300):
                line = json.dumps({"type": "step", "repo": "r", "key": str(chance.randrange(4)), "n": turn}) + "\n"
                how = chance.choice(("append", "append", "append", "half", "rewrite"))
                with path.open("w" if how == "rewrite" else "a", encoding="utf-8") as out:
                    out.write(line[:9] if how == "half" else line)
                events = log.read()
                self.assertEqual(events, store.history())
                for key, found in log.by_run.items():
                    self.assertEqual(found, [e for e in events if (e["repo"], e["key"]) == key])
                given.append((events, list(events), log.by_run, {key: list(found) for key, found in log.by_run.items()}))
                for events, was, index, then in given[-5:]:
                    self.assertEqual((events, index), (was, then), turn)

    def test_the_log_by_run_allows_the_merges_the_whole_log_does(self):
        """Old and new code agree: the tick reads the whole log, and the board hands over its own by run."""
        chance = random.Random(1353)
        kinds = {"sized": {"size": ("S", "M", "")}, "rated": {"risk": ("low", "high", "")}, "profiled": {"size": ("S", "M"), "risk": ("low", "high"), "sized_by": ("label", "default"), "rated_by": ("prepare", "default")}, "step": {}}
        cfg = LANDING | {"repos": {"r": {"without_me": {"merge": ["S-low", "M-low"]}}}}
        runs = [Run("r", key, "/x", "main", PIPELINE, stands="finished", pr=f"{URL}{key}", cell=cell) for key in "123" for cell in ("", "S-low", "M-high")]
        said = set()
        for case in range(300):
            events = []
            for _ in range(chance.randrange(12)):
                kind = chance.choice(list(kinds))
                events.append({"type": kind, "repo": chance.choice("rq"), "key": chance.choice(("", "prep-")) + chance.choice("123")} | {name: chance.choice(values) for name, values in kinds[kind].items()})
            whole, held = (merging.saved_landing(mock.Mock(history=lambda: events), cfg, lambda file: {}, logged) for logged in (None, stores.by_run(events)))
            for one in runs:
                said.add(whole.allows(one))
                self.assertEqual(held.allows(one), whole.allows(one), (case, one.key, one.cell))
        self.assertEqual(said, {True, False})

    def test_what_waits_on_a_run_is_what_a_scan_of_every_run_found(self):
        """Old and new code agree. The copy of the old code is here on purpose."""

        def scanned(runs, repo, first):
            seen, queue = {first}, [first]
            while queue:
                key = queue.pop(0)
                for one in runs:
                    if one.repo == repo and one.key not in seen and not one.over and key in (one.below, one.waits_on if one.on_hold else ""):
                        seen.add(one.key)
                        queue.append(one.key)
            return sorted(f"{repo}/{key}" for key in seen - {first})

        chance = random.Random(1352)
        for case in range(300):
            keys = [str(n) for n in range(chance.randint(1, 8))]
            runs = [Run(chance.choice("rq"), key, "/x", "main", PIPELINE, stands=chance.choice(("working", "stop", "finished")), below=chance.choice(["", *keys]), waits_on=chance.choice(["", *keys]), wake_at=chance.choice((0.0, 1e12)), left_as=chance.choice(("", "merged"))) for key in keys]
            waits = asks.waiting_on(runs)
            for repo in "rq":
                for key in keys:
                    with self.subTest(case=case, repo=repo, key=key):
                        self.assertEqual(asks.behind(runs, repo, key, waits), scanned(runs, repo, key))


if __name__ == "__main__":
    unittest.main()

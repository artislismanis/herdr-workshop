"""`Store` reads a file again only once it has changed."""

import isolation  # noqa: F401
import contextlib
import io
import json
import os
import random
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from fakes import FakeThrottle, FakeTools  # noqa: E402
from test_board_reads_aside import World  # noqa: E402
from workshop import __main__ as cli, store as stores  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.store import FORMAT, Run, Store, UnknownFormat, run_from, write_json, write_whole  # noqa: E402

PLUGIN = Path(__file__).resolve().parents[1]


def a_run(key="1", **fields):
    return Run("r", key, "/repo", "main", {"name": "delivery", "steps": [{"id": "build", "kind": "agent"}]}, **fields)


def line(key="1", repo="r", **fields):
    return json.dumps({"type": "t", "repo": repo, "key": key} | fields) + "\n"


def parses():
    """Counts the run files parsed inside the block."""
    return mock.patch("workshop.store.run_from", wraps=run_from)


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store, self.log = Store(self.root), self.root / "events.jsonl"

    def save(self, key="1", by=None, **fields):
        (by or self.store).save(a_run(key, **fields))

    def append(self, text):
        with self.log.open("a", encoding="utf-8") as out:
            out.write(text)


class RunFiles(Case):
    def test_a_run_file_is_parsed_again_only_once_it_changed(self):
        for key in "123":
            self.save(key)
        with parses() as parsed:
            self.store.all()
            self.store.load("r", "1")
            self.save("2", by=Store(self.root), reason="moved")
            self.assertEqual([run.reason for run in self.store.all()], ["", "moved", ""])
            self.store.all()
        self.assertEqual(parsed.call_count, 5)  # the other store has read nothing, so its save checks the file first

    def test_a_run_saved_added_or_removed_by_another_process_shows(self):
        def other(code):
            start = "import sys; from pathlib import Path; from workshop.store import Store; store = Store(Path(sys.argv[1])); run = store.load('r', '1'); "
            subprocess.run([sys.executable, "-c", start + code, str(self.root)], cwd=PLUGIN, check=True)

        self.save()
        self.store.all()
        other("run.reason = 'theirs'; store.save(run)")
        self.assertEqual((self.store.load("r", "1").reason, self.store.all()[0].reason), ("theirs", "theirs"))
        other("run.key = '2'; store.save(run)")
        self.assertEqual([run.key for run in self.store.all()], ["1", "2"])
        other("store.path('r', '1').unlink()")
        self.assertEqual([run.key for run in self.store.all()], ["2"])
        with self.assertRaises(FileNotFoundError):
            self.store.load("r", "1")

    def test_a_kept_run_equals_one_parsed_from_its_file(self):
        rng = random.Random(1518)

        def value(depth=0):
            leaves = [None, True, 0, -3, 2.5, "", "é ✓\n", [], {}]
            if depth > 2 or rng.random() < 0.5:
                return rng.choice(leaves)
            found = [value(depth + 1) for _ in range(rng.randrange(1, 4))]
            return found if rng.random() < 0.5 else {f"k{n}": one for n, one in enumerate(found)}

        for n in range(60):
            ending = rng.choice([{}, {"state": "finished", "outcome": "dropped"}, {"stands": "stop"}, {"state": "finished", "left_as": "green"}])
            self.save(str(n), reason=rng.choice(["", "why é"]), edit_shown={"v": value()}, left_out=[{"a": "b"}] * rng.randrange(3), started_at=rng.random(), **ending)
        old = self.store.path("r", "0")
        write_json(old, json.loads(old.read_text()) | {"a_field_long_gone": [1]})
        self.store.all()
        for run in [*self.store.all(), self.store.load("r", "0")]:
            path = self.store.path("r", run.key)
            parsed = run_from(path.read_text(encoding="utf-8"), path)
            self.assertEqual((run, run.folder, vars(run).keys()), (parsed, str(path.with_suffix("")), vars(parsed).keys()))

    def test_a_change_to_what_a_call_gave_never_shows(self):
        rng = random.Random(1518)
        self.save(loops={"ci": 1}, guidance=[{"read": False, "tags": ["a"]}])
        self.append(line() + line("2") + line())
        calls = [self.store.all, lambda: [self.store.load("r", "1")], self.store.history, lambda: self.store.events(a_run())]
        want = [call() for call in calls]
        for _ in range(100):
            turn = rng.randrange(4)
            given = calls[turn]()
            changes = [given.clear, lambda: given.append(None)]
            if turn < 2:
                run = given[0]
                changes += [lambda: setattr(run, "reason", "mine"), lambda: run.loops.update(x=2), lambda: run.guidance[0]["tags"].append("b"), lambda: run.pipeline["steps"].clear()]
            rng.choice(changes)()
            self.assertEqual([call() for call in calls], want)

    def test_an_unknown_format_stops_all_until_the_file_is_good(self):
        self.save("1")
        self.save("2")
        path = self.store.path("r", "2")
        good = path.read_text(encoding="utf-8")
        for _ in ("on the first call", "on a later one"):
            write_json(path, json.loads(good) | {"format": FORMAT + 100})
            for _ in range(2):
                with self.assertRaises(UnknownFormat):
                    self.store.all()
            write_whole(path, good)
            self.assertEqual(len(self.store.all()), 2)

    def test_half_a_write_is_left_out_until_the_file_is_whole(self):
        self.save("1")
        self.save("2")
        self.store.all()
        path = self.store.path("r", "2")
        good = path.read_text(encoding="utf-8")
        path.write_text(good[: len(good) // 2], encoding="utf-8")
        with parses() as parsed:
            self.assertEqual([len(self.store.all()), len(self.store.all())], [1, 1])
            with self.assertRaises(ValueError):
                self.store.load("r", "2")
        self.assertEqual(parsed.call_count, 3)
        write_whole(path, good)
        self.assertEqual(len(self.store.all()), 2)

    def test_a_file_replaced_between_the_check_and_the_read_is_parsed_again(self):
        self.save()
        real = Store._run

        def replaced(store, path):
            self.save(by=Store(self.root), reason="new")
            return real(store, path)

        with mock.patch.object(Store, "_run", replaced):
            self.store.all()
        with parses() as parsed:
            self.assertEqual(self.store.all()[0].reason, "new")
            self.store.all()
        self.assertEqual(parsed.call_count, 1)

    def test_a_save_shows_where_the_new_file_has_the_mark_of_the_old_one(self):
        def in_place(path, data):
            before = path.stat()
            path.write_text(json.dumps(data, indent=2), encoding="utf-8")
            os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))

        self.save(reason="aaaa")
        self.store.all()
        path = self.store.path("r", "1")
        before = path.stat()
        with mock.patch("workshop.store.write_json", in_place):
            self.save(reason="bbbb")
        after = path.stat()
        self.assertEqual((after.st_mtime_ns, after.st_size, after.st_ino), (before.st_mtime_ns, before.st_size, before.st_ino))
        self.assertEqual(self.store.load("r", "1").reason, "bbbb")

    def test_with_no_runs_folder_there_are_no_runs(self):
        self.assertEqual(Store(self.root / "none", make=False).all(), [])

    def test_a_tick_over_idle_runs_parses_each_run_file_once(self):
        state = mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(self.root)})
        state.start()
        self.addCleanup(state.stop)
        self.store = Store(self.root / "workshop")
        for n in range(50):
            self.save(str(n), **({"state": "finished", "outcome": "dropped"} if n % 2 else {"stands": "stop", "reason": "x"}))
        engine = Engine(FakeTools(self.root), self.store, lambda run: mock.Mock(), FakeThrottle(), lambda: 1000.0)
        with parses() as parsed, mock.patch.object(self.store, "save", wraps=self.store.save) as saved, contextlib.redirect_stdout(io.StringIO()):
            cli.tick(engine, {"repos": {}}, [], [])
        self.assertEqual((parsed.call_count, saved.call_count), (50, 0))


class EventLog(Case):
    def read(self):
        """The keys of `history`, and how many lines it parsed."""
        with mock.patch("workshop.store.json.loads", wraps=json.loads) as parsed:
            found = self.store.history()
        return "".join(event["key"] for event in found), parsed.call_count

    def test_history_parses_only_the_lines_added(self):
        self.append(line("1") + line("2"))
        self.assertEqual((self.read(), self.read()), (("12", 2), ("12", 0)))
        self.append(line("3") + line("4")[:-9])
        self.assertEqual(self.read(), ("123", 2))
        self.append(line("4")[-9:])
        self.assertEqual(self.read(), ("1234", 1))
        write_whole(self.log, line("9"))
        self.assertEqual(self.read(), ("9", 1))

    def test_events_equals_a_filter_over_the_whole_log(self):
        rng = random.Random(1518)
        runs = [a_run(key) for key in "12345"]
        for turn in range(60):
            self.append("".join(line(rng.choice("1234"), rng.choice("rs"), n=f"{turn}.{n}") for n in range(rng.randrange(4))))
            if rng.random() < 0.1:
                write_whole(self.log, line(n=turn))
            whole = stores.read_jsonl(self.log)
            self.assertEqual(self.store.history(), whole)
            for run in runs:
                self.assertEqual(self.store.events(run), [one for one in whole if (one["repo"], one["key"]) == (run.repo, run.key)])

    def test_an_odd_line_is_skipped_or_left_out_of_events(self):
        self.append(line() + 'not json\n{"type": "t"}\n{"type": "t", "repo": "r"}\n' + line())
        self.assertEqual((len(self.store.history()), len(self.store.events(a_run()))), (4, 2))

    def test_two_threads_read_one_store_while_it_is_written(self):
        done, failed = threading.Event(), []

        def read():
            try:
                while not done.is_set():
                    self.store.all()
                    self.store.history()
            except Exception as error:
                failed.append(error)

        threads = [threading.Thread(target=read) for _ in range(2)]
        for thread in threads:
            thread.start()
        try:
            other = Store(self.root)
            for n in range(100):
                self.save(str(n % 10), by=self.store if n % 3 else other, reason="x" * n)
                self.append(line(str(n % 10), n=n))
        finally:
            done.set()
            for thread in threads:
                thread.join(10)
        fresh = Store(self.root)
        self.assertEqual((failed, self.store.all(), self.store.history()), ([], fresh.all(), fresh.history()))


class Shared(World):
    def test_the_board_keeps_the_log_of_its_store(self):
        self.assertIs(self.board.log, self.store.log)


if __name__ == "__main__":
    unittest.main()

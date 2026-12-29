"""The board stays open when a read fails, and saves each error."""

import isolation  # noqa: F401
import collections
import contextlib
import io
import json
import random
import string
import unittest
from unittest import mock

from workshop import __main__ as cli, board as boards  # noqa: E402
from workshop import features  # noqa: E402
from workshop.features import asks, board_errors, board_timing, principal_wait  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.store import utc  # noqa: E402
from test_board_reads_aside import Held, World  # noqa: E402
from test_board_keys import Screen  # noqa: E402

TOKEN = "ghp_" + "a1B2" * 9
OWN = "plain-word-of-the-config-9"


def raised(kind=ValueError, words="boom"):
    try:
        raise kind(words)
    except kind as failed:
        return failed


class Errors(World):
    def setUp(self):
        super().setUp()
        self.now = 500.0
        self.board.clock = self.board.timing.clock = lambda: self.now

    def saved(self):
        return self.store.read(board_errors.FILE).get("errors", [])

    def logged(self):
        return [e for e in self.store.log.read() if e["type"] == "board_error"]

    def bad(self, text='{"format": 99}'):  # a file that's only broken is left out, so a read works
        self.store.path("r", "9").write_text(text, encoding="utf-8")
        self.touched(self.store.root / "runs")

    def mended(self):
        self.store.path("r", "9").unlink()
        self.touched(self.store.root / "runs")
        self.now += boards.RETRY_SECONDS

    def screen(self, board=None):
        board = board or self.board
        board.draw(Screen(160), collections.defaultdict(int))
        return "\n".join("".join(text for _, text in row) for row in board.painted.values())


class Reads(Errors):
    def test_a_failed_read_beside_the_keys_keeps_the_board_open_until_one_works(self):
        before = self.shown()
        self.bad()
        self.loop(lambda: None, lambda: None, lambda: ord("q"))
        self.assertEqual(self.shown(), before)
        self.assertIn("trying again. UnknownFormat", self.screen())
        self.assertEqual((len(self.saved()), len(self.logged())), (1, 1))
        self.assertIn("Traceback", self.saved()[0]["trace"])
        self.assertEqual(self.logged()[0]["file"], str(self.store.root / board_errors.FILE))
        self.mended()
        self.looked()
        self.assertNotIn("trying again", self.screen())

    def test_it_waits_before_it_tries_again_and_counts_the_same_error(self):
        self.bad()
        self.looked()
        self.looked()
        self.assertEqual(self.saved()[0]["count"], 1)
        self.now += boards.RETRY_SECONDS
        self.looked()
        self.assertEqual((self.saved()[0]["count"], len(self.logged())), (2, 1))

    def test_a_failed_read_on_the_thread_that_takes_the_keys(self):
        before = self.shown()
        self.bad()
        self.assertFalse(self.board.reload())
        self.assertEqual(self.shown(), before)
        self.assertEqual(len(self.saved()), 1)

    def test_a_failed_read_as_the_board_opens(self):
        self.bad()
        board = self.opened()
        self.assertIn("trying again", self.screen(board))
        self.store.path("r", "9").unlink()
        board.reload()
        self.assertEqual((len(board.runs), board.unreadable), (3, ""))

    def test_the_next_question_waits_for_a_read_that_works(self):
        self.board.follow = {"r/1": None}
        self.bad()
        self.board.follow_up()
        self.assertEqual(self.board.follow, {"r/1": None})

    def test_an_error_while_reading_that_is_no_error_of_the_files_still_ends_the_board(self):
        with mock.patch.object(asks, "listing", side_effect=SystemExit):
            held = Held(self, self.store, "all")
            self.save("4")
            self.beside(held)
            self.let_go(held)
            with self.assertRaises(SystemExit):
                self.board.look()

    def test_q_saves_nothing(self):
        self.loop(lambda: ord("q"))
        self.assertFalse((self.store.root / board_errors.FILE).exists())


class Commands(Errors):
    def test_an_error_on_the_thread_that_runs_commands_leaves_no_command_queued(self):
        self.board.pending, self.board.refreshing = [("tidy", "r/1")], True
        with mock.patch.object(self.board.engine.tools, "workshop", side_effect=RuntimeError("no such thing")):
            self.board.work_through()
        self.assertEqual((self.board.pending, self.board.refreshing), ([], False))
        self.assertIn("The command broke. RuntimeError: no such thing", self.board.message)
        self.assertEqual(len(self.saved()), 1)


class Install(Errors):
    """A feature file of a new install won't import into the board that was open."""

    def setUp(self):
        super().setUp()
        real = features.importlib.import_module

        def imported(name, *args):
            if name.endswith(".red_base"):
                raise ImportError("cannot import name 'Stop' from 'workshop.engine'")
            return real(name, *args)

        self.install = mock.patch.object(features.importlib, "import_module", imported)

    def timed(self):
        return [e for e in self.store.log.read() if e["type"] == "board_timing"]

    def test_the_board_stays_open_saves_the_error_and_keeps_logging_its_times(self):
        def later():
            self.now += board_timing.HOUR

        with self.install:
            self.loop(later, lambda: None, later, lambda: None, lambda: ord("q"))
        self.assertIn("red_base.py won't import", self.saved()[0]["error"])
        self.assertEqual(len(self.logged()), 1)
        self.assertGreaterEqual(len(self.timed()), 2)

    def test_times_that_cannot_be_written_are_kept_for_the_next_hour(self):
        self.board.timing.took("Now", "keys", 1.0)
        self.now += board_timing.HOUR
        with mock.patch.object(self.store, "note", side_effect=ToolError("no")):
            self.assertIn("weren't logged", self.board.timing.hourly(3, 0))
        self.now += board_timing.HOUR
        self.assertEqual(self.board.timing.hourly(3, 0), "")
        self.assertEqual((len(self.timed()), self.saved()[0]["error"]), (1, "ToolError: no"))


class Ends(Errors):
    def test_an_error_that_ends_the_board_is_saved_and_said_once_at_the_next_open(self):
        with mock.patch.object(cli, "dispatch", side_effect=ZeroDivisionError("gone")), self.assertRaises(ZeroDivisionError), mock.patch.object(board_errors, "state_root", lambda: self.store.root):
            cli.main(["board"])
        self.assertEqual(self.saved()[0]["error"], "ZeroDivisionError: gone")
        said = self.opened().message
        self.assertIn(f"The board stopped at {self.saved()[0]['last']}", said)
        self.assertIn(str(self.store.root / board_errors.FILE), said)
        self.assertEqual(self.opened().message, "")

    def test_a_refused_start_keeps_its_exit_code_and_its_words(self):
        def refused():
            print("workshop: bad config", file=cli.sys.stderr)
            return 1

        with mock.patch.object(board_errors, "state_root", lambda: self.store.root), contextlib.redirect_stderr(io.StringIO()) as out:
            self.assertEqual(board_errors.watched(refused), 1)
        self.assertIn("bad config", out.getvalue())
        self.assertIn("bad config", self.saved()[0]["error"])

    def test_an_error_that_dispatch_catches_keeps_its_trace(self):
        def caught():
            board_errors.CAUGHT.append(raised(ToolError, "no herdr"))
            return 1

        with mock.patch.object(board_errors, "state_root", lambda: self.store.root):
            board_errors.watched(caught)
        self.assertIn("Traceback", self.saved()[0]["trace"])

    def test_ctrl_c_is_no_error(self):
        def stopped():
            raise KeyboardInterrupt

        with mock.patch.object(board_errors, "state_root", lambda: self.store.root), self.assertRaises(KeyboardInterrupt):
            board_errors.watched(stopped)
        self.assertEqual(self.saved(), [])


class Told(Errors):
    def test_the_principal_hears_of_it_and_no_lead_does(self):
        board_errors.save(self.store.root, raised(words='say "go"'))
        engine = mock.Mock(store=self.store)
        ((_, said),) = principal_wait.logged(engine, self.logged(), "")
        self.assertIn(str(self.store.root / board_errors.FILE), said)
        self.assertIn('say \\"go\\"', said)
        with mock.patch.object(principal_wait, "names", return_value={"r/1"}):
            self.assertEqual(list(principal_wait.logged(engine, self.logged(), "stream")), [])


class Rules(Errors):
    def test_round_trip_an_error_saved_by_one_board_is_read_back_by_the_next(self):
        chance = random.Random(1555)
        for case in range(40):
            words = "".join(chance.choice(string.printable + "é€") for _ in range(chance.randrange(800)))
            at = float(chance.randrange(2_000_000_000))
            board_errors.save(self.store.root, raised(words=words), at, fatal=True)
            said = board_errors.unsaid(self.store.root)
            self.assertIn(utc(at), said, case)
            self.assertIn(str(self.store.root / board_errors.FILE), said, case)
            self.assertEqual(board_errors.unsaid(self.store.root), "", case)

    def test_the_same_error_twice_is_one_line_and_a_count_of_two(self):
        chance = random.Random(1556)
        kinds = [type(f"Kind{n}", (Exception,), {}) for n in range(40)]
        for case, kind in enumerate(kinds):
            for _ in range(2):
                board_errors.save(self.store.root, raised(kind, str(chance.random())))
            self.assertEqual((self.saved()[-1]["count"], len(self.logged())), (2, case + 1), case)

    def test_no_token_is_in_the_file_or_the_log(self):
        chance = random.Random(1557)
        cfg = {"jira": {"token": OWN}, "github": {"agent_token_file": str(self.store.root / "key")}}
        (self.store.root / "key").write_text("key-from-a-file-123\n", encoding="utf-8")
        with mock.patch.object(board_errors, "config", return_value=cfg):
            for case in range(40):
                secret = chance.choice((TOKEN, OWN, "key-from-a-file-123"))
                around = "".join(chance.choice("ab \n:=") for _ in range(chance.choice((3, 480, 5000))))
                board_errors.save(self.store.root, raised(type(f"K{case}", (Exception,), {}), f"{around} {secret} {around}"), fatal=True)
                text = (self.store.root / board_errors.FILE).read_text(encoding="utf-8") + (self.store.root / "events.jsonl").read_text(encoding="utf-8")
                for found in (TOKEN, OWN, "key-from-a-file"):
                    self.assertNotIn(found, text, case)

    def test_the_file_stays_under_its_size(self):
        chance = random.Random(1558)
        for case in range(60):
            kind = type(f"Big{case}", (Exception,), {})
            board_errors.save(self.store.root, raised(kind, chance.choice("x€\x01") * chance.randrange(10_000)), float(case))
            self.assertLessEqual((self.store.root / board_errors.FILE).stat().st_size, board_errors.LIMIT, case)
            self.assertEqual(self.saved()[-1]["id"].split()[0], f"Big{case}")

    def test_a_failure_while_saving_never_raises(self):
        chance = random.Random(1559)
        parts = ("hidden", "words", "_place", "_saved", "_write", "write_json", "Store", "utc", "traceback")
        for case in range(60):
            name = chance.choice(parts)
            with mock.patch.object(board_errors, name, side_effect=chance.choice((OSError, TypeError, RecursionError))):
                board_errors.save(self.store.root, raised(), fatal=chance.choice((True, False)))
                board_errors.unsaid(self.store.root)
        self.bad()
        with mock.patch.object(board_errors, "write_json", side_effect=OSError("full")):
            self.assertFalse(self.board.reload())
        self.assertIn("UnknownFormat", self.board.unreadable)

    def test_nothing_is_written_while_a_saved_file_has_an_old_format(self):
        chance = random.Random(1560)
        for case in range(20):
            self.store.path("r", "8").write_text(json.dumps({"format": 1, "key": str(chance.randrange(99))}), encoding="utf-8")
            before = {path: path.read_bytes() for path in self.store.root.rglob("*") if path.is_file()}
            board_errors.save(self.store.root, raised(), fatal=chance.choice((True, False)))
            self.assertEqual({path: path.read_bytes() for path in self.store.root.rglob("*") if path.is_file()}, before, case)


if __name__ == "__main__":
    unittest.main()

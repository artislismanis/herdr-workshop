import isolation  # noqa: F401
import contextlib
import io
import random
import sys
import unittest
from functools import partial
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_asks as asked  # noqa: E402
from test_tick_install import Ticking  # noqa: E402
from workshop import __main__ as cli  # noqa: E402
from workshop import events, features, updates  # noqa: E402
from workshop.features import principal_wait  # noqa: E402
from workshop.shell import ToolError  # noqa: E402


class Installing(Ticking):
    def by_hand(self):
        """`workshop update`, on the throwaway clone."""
        real = partial(updates.update, checkout=self.clone, link=self.link)
        out = io.StringIO()
        with mock.patch.object(updates, "update", real), contextlib.redirect_stdout(out):
            cli.run_update(self.engine, self.store.root)
        return out.getvalue()

    def installs(self):
        return [(e["repo"], e["key"], e["was"], e["now"], e["by"]) for e in self.store.history() if e["type"] == "installed"]

    def fault(self, kind, sha):
        (self.root / f"log.fail-{kind}-{sha[:7]}").write_text("")


class InstallEvent(Installing):
    def test_workshop_update_logs_the_old_commit_the_new_one_and_the_person(self):
        new = self.merge()
        self.by_hand()
        self.assertEqual(self.installs(), [("workshop", "install", self.first, new, "person")])

    def test_the_tick_logs_the_old_commit_the_new_one_and_itself(self):
        new = self.merge()
        self.tick()
        self.assertEqual(self.installs(), [("workshop", "install", self.first, new, "tick")])

    def test_a_failed_install_or_doctor_logs_none(self):
        for kind in ("install", "doctor"):
            for caller in (self.by_hand, self.tick):
                with self.subTest(kind, caller=caller.__name__):
                    self.fault(kind, self.merge(f"{kind} {caller.__name__}"))
                    with contextlib.suppress(ToolError):
                        caller()
                    self.assertEqual(self.installs(), [])

    def test_a_commit_that_has_to_wait_logs_none(self):
        self.merge()
        self.fake.commit_checks.return_value = [{"name": "ci", "state": "IN_PROGRESS", "link": ""}]
        with self.assertRaises(updates.Waiting):
            self.by_hand()
        self.tick()
        self.assertEqual(self.installs(), [])

    def test_nothing_to_update_logs_none(self):
        self.merge()
        self.by_hand()
        self.assertIn("Nothing to update", self.by_hand())
        self.tick()
        self.assertEqual(len(self.installs()), 1)

    def test_a_log_that_cannot_take_the_event_leaves_the_install_done(self):
        real = self.store.note

        def note(repo, key, kind, /, **fields):
            if kind == "installed":
                raise RuntimeError("no room")
            real(repo, key, kind, **fields)

        for caller in (self.by_hand, self.tick):
            with self.subTest(caller.__name__), mock.patch.object(self.store, "note", note):
                new = self.merge(caller.__name__)
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    said = caller()
                self.assertIn(f"{updates.INSTALLED} {new[:7]}: {caller.__name__}. {updates.HOW['waited']}", said)
                self.assertIn("no room", err.getvalue())
                self.assertEqual((self.head(self.clone), self.failures(), self.told()), (new, [], []))

    def test_a_feature_file_that_will_not_load_costs_no_event(self):
        """`workshop update` has no feature file loaded when the clone moves."""
        self.merge()
        with mock.patch.object(features, "gather", side_effect=ToolError("broken")):
            self.by_hand()
        self.assertEqual(len(self.installs()), 1)

    def test_running_twice_on_a_commit_logs_one_event(self):
        pick = random.Random(1657)
        expected, installed, tip = [], self.first, self.first
        for turn in range(60):
            step = pick.choice(("merge", "person", "tick"))
            if step == "merge":
                tip = self.merge(f"Change {turn}")
                continue
            self.by_hand() if step == "person" else self.tick()
            if installed != tip:
                expected.append(("workshop", "install", installed, tip, step))
                installed = tip
            self.assertEqual(self.installs(), expected, f"turn {turn}")
        self.assertGreater(len(expected), 5)


class Passed(BaseException):
    """`wait` got to the end of a pass."""


class Reading(unittest.TestCase):
    save, stop, run_main = asked.Listed.save, asked.Listed.stop, asked.Listed.run_main

    def setUp(self):
        asked.Listed.setUp(self)
        self.stop()
        self.store.note("workshop", "install", "installed", was="a" * 40, now="b" * 40, by="tick")

    def test_no_command_that_reads_the_log_lists_it_as_a_run(self):
        for argv in (("status",), ("status", "--json"), ("catch-up",), ("catch-up", "--json"), ("stats",), ("stats", "--json")):
            with self.subTest(argv):
                code, out, err = self.run_main(*argv)
                self.assertEqual(code, 0, err)
                self.assertNotIn("workshop/install", out + err)

    def test_wait_reads_past_it(self):
        self.store.write("wait-principal.json", {"read": 0})
        out = io.StringIO()
        clock = mock.Mock(sleep=mock.Mock(side_effect=Passed))
        with mock.patch.object(principal_wait, "time", clock), contextlib.redirect_stdout(out), contextlib.suppress(Passed):
            self.assertEqual(cli.main(["wait"]), 0)
        self.assertEqual(self.store.read("wait-principal.json")["read"], len(self.store.log.read()))
        self.assertNotIn("workshop/install", out.getvalue())
        self.assertNotIn("Can't tell what was logged", out.getvalue())


class Table(unittest.TestCase):
    def test_workshop_events_says_what_the_event_and_its_fields_mean(self):
        printed = events.render()
        section = printed.split("## `installed`")[1].split("\n## ")[0]
        for said in ("Workshop installed a new version", "`was`", "`now`", "`by`", "`tick` or `person`"):
            self.assertIn(said, section)
        self.assertIn("`install` for an install of workshop", printed)


if __name__ == "__main__":
    unittest.main()

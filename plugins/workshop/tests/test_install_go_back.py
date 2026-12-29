import isolation  # noqa: F401
import contextlib
import fcntl
import io
import json
import random
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from board_fakes import run as saved_run  # noqa: E402
from test_tick_install import Ticking  # noqa: E402
from workshop import tick, updates  # noqa: E402
from workshop.engine import Stop  # noqa: E402
from workshop.features import install  # noqa: E402
from workshop.pipeline import PipelineError  # noqa: E402
from workshop.shell import Limited, Offline, ToolError  # noqa: E402
from workshop.store import FORMAT  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]


def chained(cause):
    try:
        try:
            raise cause
        except Exception as inner:
            raise RuntimeError("wrapped") from inner
    except RuntimeError as outer:
        return outer


class GoingBack(Ticking):
    def crash(self, error=None, act=("install",)):
        """A tick that raises `error` in its main part, and what it printed."""
        error = error or KeyError("boom")
        out = io.StringIO()
        with mock.patch.object(tick, "read_limits", side_effect=error), contextlib.redirect_stdout(out), self.assertRaises(type(error)) as raised:
            tick.timed_tick(self.engine, {"repos": {}, "operator": {"act": list(act)}}, self.store.root)
        self.assertIs(raised.exception, error)
        return out.getvalue()

    def by_tick(self, title="Bad"):
        """A new commit on `main` that the tick has installed."""
        new = self.merge(title)
        self.tick()
        self.assertEqual(self.head(self.clone), new)
        return new

    def crashed_twice(self, **kwargs):
        self.crash(**kwargs)
        return self.crash(**kwargs)

    def record(self):
        return self.store.read(updates.INSTALLED_STATE)

    def assert_stays(self, commit):
        lines, told = self.lines(), self.told()
        self.crashed_twice()
        self.assertEqual((self.head(self.clone), self.lines(), self.told()), (commit, lines, told))


class GoBack(GoingBack):
    def test_two_crashes_go_back_and_install_the_version_before(self):
        bad = self.by_tick()
        self.crash()
        self.assertEqual((self.head(self.clone), self.told()), (bad, []))
        self.crash()
        self.assertEqual(self.state(), (self.first, "main", ""))
        self.assertEqual(self.lines()[-1], f"install {self.first[:7]} main")
        self.assertEqual(updates.since(self.store, self.clone), self.first)
        ((title, body),) = self.told()
        for part in (bad[:7], self.first[:7], "KeyError: 'boom'"):
            self.assertIn(part, f"{title} {body}")
        (reason,) = self.failures()
        self.assertIn(body, reason)

    def test_the_bad_commit_is_left_alone_and_a_newer_one_is_tried(self):
        bad = self.by_tick()
        self.crashed_twice()
        self.assertEqual(self.store.read(install.STATE)["failed"], bad)
        lines = self.lines()
        self.tick()
        self.assertEqual((self.head(self.clone), self.lines()), (self.first, lines))
        newer = self.merge("Fixed")
        self.tick()
        self.assertEqual(self.head(self.clone), newer)

    def test_a_good_tick_between_two_crashes_starts_the_count_again(self):
        bad = self.by_tick()
        self.crash()
        self.tick()
        self.crash()
        self.assertEqual((self.head(self.clone), self.told()), (bad, []))

    def test_a_crash_in_the_check_of_host_names_counts(self):
        self.by_tick()
        self.fake.unresolved = mock.Mock(side_effect=KeyError("names"))
        for _ in range(2):
            with contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(KeyError, "names"):
                tick.timed_tick(self.engine, {"repos": {}, "operator": {"act": ["install"]}}, self.store.root)
        self.assertEqual(self.head(self.clone), self.first)

    def test_a_fault_from_outside_the_code_never_counts(self):
        bad = self.by_tick()
        outside = (ToolError("gh failed"), Offline("no such host"), Limited("API rate limit exceeded"), OSError(28, "No space left on device"), subprocess.TimeoutExpired("git", 1), Stop("a person"), PipelineError("bad file"), json.JSONDecodeError("no", "", 0))
        for error in outside:
            for one in (error, chained(error)):
                with self.subTest(repr(one)):
                    self.crash(one)
                    self.crash(one)
                    self.assertEqual((self.head(self.clone), self.told()), (bad, []))

    def test_an_outside_fault_no_lock_and_no_dns_leave_the_count(self):
        bad = self.by_tick()
        self.crash()
        self.crash(ToolError("gh failed"))
        with mock.patch.object(tick, "name_check", return_value=True):
            self.tick()
        with (self.store.root / "lock").open("w") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            with mock.patch.object(tick, "TICK_WAIT", 0), mock.patch.object(install, "TICK_WAIT", 0):
                self.tick()
        self.assertEqual(self.head(self.clone), bad)
        self.crash()
        self.assertEqual(self.head(self.clone), self.first)

    def test_it_goes_back_once_where_the_older_version_crashes_too(self):
        self.by_tick()
        self.crashed_twice()
        self.assert_stays(self.first)

    def test_a_later_install_by_the_tick_can_be_undone_once(self):
        self.by_tick()
        self.crashed_twice()
        self.by_tick("Still bad")
        self.crash()
        self.assertEqual(len(self.told()), 1)
        self.crash()
        self.assertEqual((self.head(self.clone), len(self.told())), (self.first, 2))

    def test_a_version_from_workshop_update_stays(self):
        new = self.merge()
        with contextlib.redirect_stdout(io.StringIO()):
            updates.update(self.store, self.fake, self.clone, self.link)
        self.assert_stays(new)

    def test_a_version_pulled_by_hand_stays(self):
        self.by_tick("By the tick")
        new = self.merge("By hand")
        self.git(self.clone, "pull", "-q", "--ff-only")
        self.assert_stays(new)

    def test_a_record_that_does_not_say_who_installed_stays(self):
        bad = self.by_tick()
        self.store.write(updates.INSTALLED_STATE, {"commit": bad})
        self.assert_stays(bad)

    def test_without_the_word_two_crashes_change_nothing(self):
        bad = self.by_tick()
        self.crashed_twice(act=("merge",))
        self.assertEqual((self.head(self.clone), self.told(), self.failures()), (bad, [], []))
        self.assertEqual(self.store.read(install.TICKS), {"good": [self.first]})

    def test_it_stays_where_the_older_version_cannot_read_the_saved_files(self):
        old = self.older_format(FORMAT - 1)
        bad = self.by_tick()
        self.store.save(saved_run("7", "stop"))
        self.crashed_twice()
        self.assertEqual(self.head(self.clone), bad)
        ((_, body),) = self.told()
        self.assertIn(f"{old[:7]} can't read the saved files, so {bad[:7]} stays", body)
        self.assert_stays(bad)

    def older_format(self, number):
        """A version the tick installed whose `store.py` reads run files of format `number`."""
        path = self.origin / "plugins/workshop/workshop/store.py"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"FORMAT = {number}  # a stand-in\n")
        self.git(self.origin, "add", ".")
        self.git(self.origin, "commit", "-q", "-m", f"Format {number}")
        self.tick()
        return self.head(self.clone)

    def test_a_file_that_both_versions_read_lets_it_go_back(self):
        old = self.older_format(FORMAT)
        self.by_tick()
        self.store.save(saved_run("7", "stop"))
        self.crashed_twice()
        self.assertEqual(self.head(self.clone), old)

    def test_a_file_that_neither_version_reads_lets_it_go_back(self):
        old = self.older_format(FORMAT - 1)
        self.by_tick()
        (self.store.root / "runs").mkdir(exist_ok=True)
        (self.store.root / "runs/repo--7.json").write_text(f'{{"format": {FORMAT + 1}, "key": "7"}}')
        self.crashed_twice()
        self.assertEqual(self.head(self.clone), old)

    def test_the_format_of_this_checkout_is_read(self):
        self.assertTrue(updates.reads_format(ROOT, "HEAD", FORMAT))
        self.assertFalse(updates.reads_format(ROOT, "HEAD", FORMAT + 1))

    def test_a_clone_that_will_not_move_is_told_once(self):
        bad = self.by_tick()
        (self.clone / "stray").write_text("x")
        self.crashed_twice()
        ((_, body),) = self.told()
        self.assertIn("local changes", body)
        self.assertIn(f"The clone is at {bad[:7]}", body)
        (self.clone / "stray").unlink()
        self.assert_stays(bad)

    def test_an_old_install_that_fails_is_told_once_and_the_crash_still_raises(self):
        self.by_tick()
        (self.root / f"log.fail-install-{self.first[:7]}").write_text("")
        self.crashed_twice()
        ((_, body),) = self.told()
        self.assertIn(f"installed nothing either: boom. The clone is at {self.first[:7]}", body)
        self.assert_stays(self.first)

    def test_it_goes_back_to_the_newest_version_with_a_good_tick(self):
        good = self.by_tick("Good")
        self.tick()
        self.merge("Never good")
        self.crash()  # installs it, as a crashed tick still does
        self.merge("Bad")
        self.crash()
        self.crashed_twice()
        self.assertEqual(self.head(self.clone), good)

    def test_with_no_good_tick_on_record_it_goes_back_to_the_version_before(self):
        self.by_tick()
        self.store.write(install.TICKS, {})
        self.crashed_twice()
        self.assertEqual(self.head(self.clone), self.first)

    def test_a_clone_that_the_crashed_tick_moved_is_left(self):
        self.by_tick()
        self.crash()
        newer = self.merge("Newer")
        self.crash()
        self.assertEqual((self.head(self.clone), self.told()), (newer, []))

    def test_a_clone_that_a_person_moves_during_the_tick_is_left(self):
        self.by_tick()
        self.crash()
        newer = self.merge("Newer")

        def moved(*asked):
            self.git(self.clone, "pull", "-q", "--ff-only")
            raise KeyError("boom")

        self.crash_with(moved)
        self.assertEqual((self.head(self.clone), self.told()), (newer, []))

    def crash_with(self, effect):
        with mock.patch.object(tick, "read_limits", side_effect=effect), contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(KeyError, "boom"):
            tick.timed_tick(self.engine, {"repos": {}, "operator": {"act": ["install"]}}, self.store.root)

    def test_a_lock_that_stays_taken_leaves_it_to_the_next_crash(self):
        bad = self.by_tick()
        self.crash()
        with mock.patch.object(install, "locked", return_value=False):
            self.assertIn("so the next crash goes back", self.crash())
        self.assertEqual((self.head(self.clone), self.told()), (bad, []))
        self.crash()
        self.assertEqual(self.head(self.clone), self.first)

    def test_a_tick_killed_during_a_go_back_leaves_the_commit_marked(self):
        bad = self.by_tick()
        self.crash()
        real = updates.attempt

        def killed(argv, *rest):
            if self.head(self.clone) == self.first:
                raise KeyboardInterrupt
            return real(argv, *rest)

        with mock.patch.object(updates, "attempt", killed), self.assertRaises(KeyboardInterrupt):
            self.crash()
        self.assertEqual((self.head(self.clone), self.store.read(install.STATE)["failed"]), (self.first, bad))
        self.assert_stays(self.first)
        self.tick()
        self.assertEqual(self.head(self.clone), self.first)

    def test_a_newer_commit_that_fails_or_waits_keeps_the_record(self):
        for name, spoil in (("fails", lambda new: (self.root / f"log.fail-install-{new[:7]}").write_text("")), ("waits", lambda new: setattr(self.fake.commit_checks, "return_value", []))):
            with self.subTest(name):
                old = self.head(self.clone)
                bad = self.by_tick(f"Bad before one that {name}")
                newer = self.merge(name)
                spoil(newer)
                self.tick()
                self.assertEqual((self.head(self.clone), self.record()["was"]), (bad, old))
                self.crashed_twice()
                self.assertEqual(self.head(self.clone), old)
                if name == "fails":
                    self.assertEqual(self.store.read(install.STATE)["failed"], newer)
                    lines = self.lines()
                    self.tick()
                    self.assertEqual(self.lines(), lines)
                    self.merge("Past both")
                    self.tick()

    def test_a_failed_commit_that_main_dropped_gives_up_its_mark(self):
        bad = self.by_tick()
        newer = self.merge("Dropped")
        (self.root / f"log.fail-install-{newer[:7]}").write_text("")
        self.tick()
        self.git(self.origin, "reset", "-q", "--keep", bad)
        self.crashed_twice()
        self.assertEqual(self.store.read(install.STATE)["failed"], bad)
        self.tick()
        self.assertEqual(self.head(self.clone), self.first)

    def test_a_damaged_count_counts_as_none(self):
        bad = self.by_tick()
        for text in ("{", '{"crashes": "two"}', '{"good": 5}'):
            with self.subTest(text):
                self.crash()
                self.store.state_path(install.TICKS).write_text(text)
                with contextlib.redirect_stderr(io.StringIO()) as said:
                    printed = self.crash()
                self.assertIn(install.TICKS, printed + said.getvalue())
                self.assertEqual((self.head(self.clone), self.told()), (bad, []))
                self.store.state_path(install.TICKS).unlink()

    def test_a_count_that_cannot_be_written_counts_as_none(self):
        bad = self.by_tick()
        self.store.state_path(install.TICKS).unlink()
        self.store.state_path(install.TICKS).mkdir()
        with contextlib.redirect_stderr(io.StringIO()):
            self.crash()
            self.assertIn("features/install.py ended failed", self.crash())
        self.assertEqual((self.head(self.clone), self.told()), (bad, []))

    def test_tick_health_gets_the_crash_and_a_token_in_it_is_hidden(self):
        self.by_tick()
        token = "ghp_" + "a1B2" * 9
        self.crashed_twice(error=KeyError(token))
        self.assertIn("KeyError", self.store.read(tick.TICK_HEALTH)["error"])
        ((_, body),) = self.told()
        self.assertNotIn(token, body + self.failures()[-1] + self.store.read(install.STATE)["reason"])


class Rules(GoingBack):
    def test_no_install_is_undone_twice_or_after_fewer_than_two_crashes(self):
        pick = random.Random(1692)
        installed, crashes, undone = self.by_tick("0"), 0, []
        for number in range(1, 60):
            before = self.head(self.clone)
            kind = pick.choice(("good", "crash", "crash", "outside", "merge"))
            if kind == "merge":
                self.merge(str(number))
                continue
            with self.subTest(number=number, kind=kind):
                if kind == "good":
                    self.tick()
                else:
                    self.crash(KeyError("boom") if kind == "crash" else ToolError("gh failed"))
                now = self.head(self.clone)
                if before != installed:  # the last tick left the clone at a version from a go-back
                    installed, crashes = before, 0
                crashes = {"good": 0, "crash": crashes + 1, "outside": crashes}[kind]
                if len(self.told()) > len(undone):
                    self.assertGreaterEqual(crashes, 2)
                    self.assertNotIn(before, undone)
                    undone.append(before)
                if now != installed:
                    installed, crashes = now, 0
        self.assertGreater(len(undone), 2)

    def test_more_crashes_after_a_go_back_or_a_refused_one_change_nothing(self):
        pick = random.Random(1692)
        for number in range(6):
            with self.subTest(number):
                bad = self.by_tick(f"Bad {number}")
                if refused := pick.random() < 0.5:
                    (self.clone / "stray").write_text("x")
                self.crashed_twice()
                before, lines, told = self.state(), self.lines(), self.told()
                self.assertEqual(before[0] == bad, refused)
                for _ in range(pick.randint(1, 6)):
                    self.crash(KeyError("boom") if pick.random() < 0.7 else OSError("disk"))
                    self.assertEqual((self.state(), self.lines(), self.told()), (before, lines, told))
                if refused:
                    (self.clone / "stray").unlink()


if __name__ == "__main__":
    unittest.main()

import isolation  # noqa: F401
import contextlib
import random
import sys
import unittest
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_tick_install import Ticking  # noqa: E402
from test_updates import GREEN  # noqa: E402
from workshop import updates  # noqa: E402
from workshop.features import focus, install  # noqa: E402

RED = [{"name": "ci", "state": "FAILURE", "link": ""}]
POINTS = ("before the move", "after the move", "in the doctor")


class CutOff(Ticking):
    def cut(self, point):
        """A tick the machine stops at `point`. Says whether the tick got that far."""
        real, hit = updates.attempt, []

        def stop(*args, **kwargs):
            hit.append(point)
            raise KeyboardInterrupt

        def attempt(argv, *rest):
            return stop() if argv[0].endswith("install.sh") and len(argv) == 1 else real(argv, *rest)  # not `install.sh --check`, which runs before the move

        name, stand_in = {"before the move": ("fast_forward", stop), "after the move": ("attempt", attempt), "in the doctor": ("doctor_faults", stop)}[point]
        with mock.patch.object(updates, name, stand_in), contextlib.suppress(KeyboardInterrupt):
            self.tick()
        return bool(hit)

    def fault(self, step, commit, on=True):
        path = self.root / f"log.fail-{step}-{commit[:7]}"
        path.write_text("") if on else path.unlink(missing_ok=True)

    def installed(self):
        return self.store.read(updates.INSTALLED_STATE).get("commit")

    def line(self):
        return list(focus.not_installed(SimpleNamespace(engine=self.engine, cfg={"operator": {"act": ["install"]}})))

    def test_the_next_tick_finishes_an_install_cut_off_at_any_point(self):
        for point in POINTS:
            with self.subTest(point):
                new = self.merge(point)
                self.assertTrue(self.cut(point))
                state = self.store.read(install.STATE)
                self.tick()
                self.assertEqual((self.head(self.clone), self.installed(), self.store.read(install.STATE), self.told()), (new, new, {}, []))
                self.assertIn("didn't finish", state["reason"])
                self.assertIn("workshop update", state["reason"])

    def test_a_second_cut_is_told_once_and_starts_no_more_installs(self):
        for point in POINTS:
            with self.subTest(point):
                new = self.merge(point)
                told = len(self.told())
                self.cut(point)
                self.assertTrue(self.cut(point))
                lines = self.lines()
                self.tick()
                self.tick()
                self.assertEqual((self.lines(), len(self.told()), len(self.failures())), (lines, told + 1, told + 1))
                self.assertIn(new[:7], self.told()[-1][0])
                (line,) = self.line()
                self.assertIn("won't try it again", line)
                self.assertIn("workshop update", line)

    def test_the_new_try_installs_the_marked_commit_where_main_has_moved_on(self):
        cut = self.merge("Cut")
        self.cut("after the move")
        newer = self.merge("Newer")
        self.tick()
        self.assertEqual(self.installed(), cut)
        self.tick()
        self.assertEqual(self.installed(), newer)

    def test_a_new_try_that_waits_is_kept_for_a_later_tick(self):
        new = self.merge()
        self.cut("after the move")
        state = self.store.read(install.STATE)
        self.fake.commit_checks.return_value = RED
        self.tick()
        self.tick()
        self.assertEqual((self.store.read(install.STATE), self.told()), (state, []))
        self.fake.commit_checks.return_value = GREEN
        self.tick()
        self.assertEqual(self.installed(), new)

    def test_a_new_try_is_kept_where_the_newer_commit_waits_too(self):
        cut = self.merge("Cut")
        self.cut("after the move")
        newer = self.merge("Newer")
        state = self.store.read(install.STATE)
        self.fake.commit_checks.return_value = RED
        self.tick()
        self.assertEqual((self.store.read(install.STATE), self.told()), (state, []))
        self.assertEqual([call.args[1] for call in self.fake.commit_checks.call_args_list][-2:], [cut, newer])
        self.fake.commit_checks.return_value = GREEN
        self.tick()
        self.assertEqual(self.installed(), cut)

    def test_a_newer_commit_cut_off_in_that_turn_gets_its_own_new_try(self):
        cut = self.merge("Cut")
        self.cut("before the move")
        newer = self.merge("Newer")
        self.fake.commit_checks.side_effect = lambda repo, sha: RED if sha == cut else GREEN
        self.assertTrue(self.cut("before the move"))
        self.tick()
        self.assertEqual(self.installed(), newer)

    def test_a_marked_commit_dropped_from_main_holds_no_newer_one_up(self):
        self.merge("Cut")
        self.cut("before the move")
        self.git(self.origin, "commit", "-q", "--amend", "--allow-empty", "-m", "Replaced")
        self.tick()
        self.assertEqual(self.installed(), self.head(self.origin))

    def test_a_cut_after_a_machine_fault_on_the_new_try_gets_no_other(self):
        new = self.merge()
        self.cut("before the move")
        for commit in (new, self.first):
            self.fault("doctor", commit)
        self.tick()
        self.assertEqual(self.store.read(install.STATE)["waits"], new)
        for commit in (new, self.first):
            self.fault("doctor", commit, on=False)
        self.assertTrue(self.cut("before the move"))
        lines = self.lines()
        self.tick()
        self.assertEqual((self.head(self.clone), self.lines(), len(self.told())), (self.first, lines, 2))

    def test_a_new_try_that_fails_puts_the_clone_back_with_its_real_reason(self):
        new = self.merge()
        self.cut("after the move")
        self.fault("install", new)
        self.tick()
        state, lines = self.store.read(install.STATE), self.lines()
        self.tick()
        self.assertEqual((self.head(self.clone), self.lines(), len(self.told())), (self.first, lines, 1))
        self.assertEqual(sorted(state), ["failed", "reason"])
        self.assertIn("boom", state["reason"])

    def test_a_mark_with_no_sign_of_a_cut_gets_no_new_try(self):
        new = self.merge()
        self.store.write(install.STATE, {"failed": new})
        self.tick()
        self.assertEqual((self.head(self.clone), self.lines(), self.told()), (self.first, [], []))

    def test_a_pull_by_hand_past_the_marked_commit_holds_no_newer_one_up(self):
        self.merge("Cut")
        self.cut("before the move")
        self.merge("Pulled")
        self.git(self.clone, "pull", "-q", "--ff-only")
        self.tick()
        self.assertEqual(self.lines(), [])
        newer = self.merge("Newer")
        self.tick()
        self.assertEqual(self.installed(), newer)

    def test_no_tick_installs_a_commit_that_was_cut_off_twice(self):
        """Over random runs of cuts, waits, machine faults and new commits."""
        rng = random.Random(1628)
        cuts, commits = Counter(), [self.first]

        def cut():
            if self.cut(rng.choice(POINTS)) and (state := self.store.read(install.STATE)).get("cut"):  # a waiting commit's doctor runs before any mark
                cuts[state["failed"]] += 1

        def machine(on):
            for commit in commits:
                self.fault("doctor", commit, on)

        steps = {
            "cut": cut,
            "tick": self.tick,
            "merge": lambda: commits.append(self.merge(f"Commit {len(commits)}")),
            "red": lambda: setattr(self.fake.commit_checks, "return_value", RED),
            "green": lambda: setattr(self.fake.commit_checks, "return_value", GREEN),
            "broken": lambda: machine(True),
            "well": lambda: machine(False),
        }
        for number in range(250):
            step = rng.choices(list(steps), weights=(6, 4, 2, 1, 2, 1, 2))[0]
            spent = {commit for commit, times in cuts.items() if times >= 2}
            before = len(self.lines())
            steps[step]()
            # the first install of a tick is its try, and a second one puts the clone back
            ran = [line.split()[1] for line in self.lines()[before:] if line.startswith("install ")][:1]
            tried = {commit for commit in spent if commit[:7] in ran}
            self.assertEqual((tried, max(cuts.values(), default=0) <= 2), (set(), True), f"step {number}: {step}")
        self.assertIn(2, cuts.values())


if __name__ == "__main__":
    unittest.main()

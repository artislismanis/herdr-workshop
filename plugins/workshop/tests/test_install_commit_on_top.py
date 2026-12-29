import isolation  # noqa: F401
import random
import re
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_tick_install import Ticking  # noqa: E402
from workshop import updates  # noqa: E402
from workshop.features import install  # noqa: E402
from workshop.shell import ToolError  # noqa: E402

MOVES = ("commit", "amend", "pull", "back", "older")


class OnTop(Ticking):
    """The copy sits in a folder with a space in its name."""

    def setUp(self):
        super().setUp()
        self.clone = self.clone.rename(self.root / "the copy")
        self.link.unlink()
        self.link.symlink_to(self.clone / "plugins/workshop/bin/workshop")
        patcher = mock.patch.object(updates, "CHECKOUT", self.clone)
        patcher.start()
        self.addCleanup(patcher.stop)

    def failing(self, step, title="Second"):
        new = self.merge(title)
        (self.root / f"log.fail-{step}-{new[:7]}").write_text("")
        return new

    def during(self, step, moves, printed=""):
        """Runs `moves` once, right after `step` ran in the copy and before workshop reads how it went."""
        real, left = updates.attempt, [moves]

        def attempt(argv, *rest):
            said = real(argv, *rest)
            if left and "--check" not in argv and ("doctor" if "doctor" in argv else "install") == step:
                left.pop()()
                return printed + said if said else said
            return said

        return mock.patch.object(updates, "attempt", attempt)

    def move(self, how):
        if how == "commit":
            self.git(self.clone, "commit", "-q", "--allow-empty", "-m", "Mine")
        elif how == "amend":
            self.git(self.clone, "commit", "-q", "--amend", "--allow-empty", "-m", "Amended")
        elif how == "pull":
            self.merge("Newer")
            self.git(self.clone, "pull", "-q", "--no-rebase", "--no-edit")
        elif how == "back":
            self.git(self.clone, "reset", "-q", "--keep", self.first)
        else:
            self.git(self.clone, "reset", "-q", "--keep", self.first)
            self.move("commit")

    def commits(self, ref="main"):
        return set(self.git(self.clone, "rev-list", ref).split())

    def installs(self, commit):
        return self.lines().count(f"install {commit[:7]} main")

    def command(self, said):
        (found,) = re.findall(r"`(cd .+?)`", said)
        return found

    def by_hand(self, said):
        subprocess.run(self.command(said), shell=True, cwd=self.root, check=True, capture_output=True)


class CommitOnTop(OnTop):
    def test_a_commit_made_while_the_install_or_the_doctor_fails_stays(self):
        for step, how in (("install", "commit"), ("doctor", "commit"), ("install", "amend"), ("install", "pull")):
            with self.subTest(step=step, how=how):
                self.git(self.clone, "reset", "-q", "--keep", "origin/main")
                old = self.head(self.clone)
                self.store.write(updates.INSTALLED_STATE, {"commit": old})
                new = self.failing(step, f"{how} {step}")
                told, failed, before = len(self.told()), len(self.failures()), self.lines()
                with self.during(step, lambda: self.move(how)):
                    self.tick()
                top = self.head(self.clone)
                self.assertNotIn(top, (old, new))
                self.assertEqual(self.lines()[len(before):], [f"install {new[:7]} main"] + [f"doctor {new[:7]} doctor --no-launch"] * (step == "doctor"))
                state = self.store.read(install.STATE)
                self.assertEqual((state["failed"], "waits" in state), (new, False))
                body = self.told()[-1][1]
                for said in (body, self.failures()[-1], state["reason"]):
                    self.assertIn(f"The install of {new[:7]} failed" if step == "install" else f"The doctor failed on {new[:7]}", said)
                    self.assertIn("boom" if step == "install" else "FAIL thing: bad", said)
                    self.assertIn(top[:7], said)
                    self.assertIn("./install.sh", self.command(said))
                lines = self.lines()
                for _ in range(3):
                    self.tick()
                self.assertEqual((self.head(self.clone), self.lines(), len(self.told()), len(self.failures())), (top, lines, told + 1, failed + 1))
                self.git(self.origin, "commit", "-q", "--allow-empty", "-m", "Clear the slate")
                self.git(self.clone, "fetch", "-q")

    def test_the_command_goes_back_from_another_folder_and_keeps_the_commit(self):
        new = self.failing("install")
        with self.during("install", lambda: self.move("commit")):
            self.tick()
        top = self.head(self.clone)
        self.by_hand(self.told()[-1][1])
        self.assertEqual((self.head(self.clone), self.lines()[-1]), (self.first, f"install {self.first[:7]} main"))
        self.assertEqual(self.git(self.clone, "rev-parse", f"kept-{top[:7]}"), top)
        self.tick()
        self.assertEqual((self.head(self.clone), self.installs(new), len(self.told())), (self.first, 1, 1))

    def test_a_copy_already_put_back_gets_the_old_commit_installed(self):
        new = self.failing("install")
        with self.during("install", lambda: self.move("back")):
            self.tick()
        self.assertEqual(self.lines(), [f"install {new[:7]} main", f"install {self.first[:7]} main"])
        self.assertIn(f"Went back to {self.first[:7]}", self.told()[-1][1])

    def test_an_update_by_hand_raises_with_the_same_message(self):
        self.failing("install")
        with self.during("install", lambda: self.move("commit")), self.assertRaises(ToolError) as raised:
            self.update()
        said, top = str(raised.exception), self.head(self.clone)
        self.assertNotEqual(top, self.first)
        self.assertIn(f"{top[:7]} is on top", said)
        self.assertIn("boom", said)
        self.by_hand(said)
        self.assertEqual(self.head(self.clone), self.first)

    def test_the_line_of_focus_keeps_the_id_and_the_command_after_a_long_log(self):
        self.failing("install")
        with self.during("install", lambda: self.move("commit"), "noise " * 200):
            self.tick()
        line = install.reason(self.store, {"operator": {"act": ["install"]}})
        self.assertIn(self.head(self.clone)[:7], line)
        self.assertIn(self.command(self.told()[-1][1]), line)

    def test_the_way_out_of_a_cut_off_install_leaves_a_commit_on_top(self):
        new = self.merge()
        self.git(self.clone, "pull", "-q", "--ff-only")
        self.store.write(updates.INSTALLED_STATE, {"commit": self.first, "trying": new})
        real = updates.guard_clone

        def guard(*argv):
            real(*argv)
            self.move("commit")

        with mock.patch.object(updates, "guard_clone", guard), self.assertRaisesRegex(ToolError, "is on top"):
            updates.out_of_cut_off(self.store.root, self.clone, self.link)
        self.assertEqual((self.git(self.clone, "rev-parse", "HEAD~"), self.lines()), (new, []))


class Rules(OnTop):
    def test_main_keeps_every_commit_outside_the_tried_one_and_more_ticks_do_nothing(self):
        """Seeded runs of what a person does to the copy while an install or a doctor fails."""
        rng = random.Random(1683)
        for case in range(24):
            step = rng.choice(("install", "doctor"))
            moves = [rng.choice(MOVES) for _ in range(rng.randrange(4))]
            with self.subTest(case=case, step=step, moves=moves):
                self.git(self.clone, "fetch", "-q")
                self.git(self.clone, "reset", "-q", "--keep", "origin/main")
                self.first = self.head(self.clone)
                self.store.write(updates.INSTALLED_STATE, {"commit": self.first})
                self.store.write(install.STATE, {})
                new = self.failing(step, f"case {case}")
                held = []

                def make():
                    for how in moves:
                        self.move(how)
                    held.append(self.commits())

                with self.during(step, make):
                    self.tick()
                (before,) = held
                self.assertLessEqual(before - self.commits(new), self.commits())
                if updates.ancestor(self.clone, "HEAD", new):
                    continue  # nothing on top
                still, told = (self.head(self.clone), self.commits(), self.lines()), len(self.told())
                self.tick()
                self.assertLessEqual(len(self.told()) - told, "pull" in moves)  # one more for a newer main
                told = self.told(), self.failures()
                self.tick()
                self.tick()
                self.assertEqual(((self.head(self.clone), self.commits(), self.lines()), (self.told(), self.failures())), (still, told))


if __name__ == "__main__":
    unittest.main()

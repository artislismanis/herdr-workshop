"""The hourly look at a merged run whose checkout workshop couldn't remove: features/leftovers.md."""

import isolation  # noqa: F401
import itertools
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_leftovers as base  # noqa: E402
from test_leftovers import PR, git  # noqa: E402
from workshop.features import leftovers  # noqa: E402
from workshop.shell import ToolError  # noqa: E402

BODIES = {
    "next look": "## After merge\n\n- x",
    "count": "## Release steps\n\n- Measure: errors. Aim: under 5. Ready: a week after the merge.",
    "release steps": "## Release steps\n\n- By you: turn it on",
}


class ByBranch(base.RealGit):
    """A folder for each branch, as wt gives."""

    def worktree(self, repo, branch, base):
        path = self.work.with_name(branch.replace("/", "-"))
        git(repo, "worktree", "add", "-q", *([str(path), branch] if self.has_branch(repo, branch) else ["-b", branch, str(path), f"origin/{base}"]))
        return path


class MergedRuns(base.World):
    TOOLS = ByBranch

    def setUp(self):
        super().setUp()
        self.source.is_closed = False

    def merged_run(self, state="release steps"):
        """A run that merged, then went on to wait in one of the three ways."""
        head = git(self.work, "rev-parse", "HEAD")
        self.tools.pr = {"state": "MERGED", "isDraft": False, "reviewDecision": "APPROVED", "headRefOid": head, "baseRefName": "main", "mergeCommit": {"oid": head}, "body": BODIES[state]}
        run = self.engine.land(self.stopped(repo_path=str(self.repo), pr=PR, stands="finished"))
        if state == "next look":
            self.later(run)
        if state == "count":
            run.measure_ready = True
            self.engine.save(run)
        return run

    def later(self, run):
        self.engine._follow(run, run.current, run.current["then"]["LATER"], "LATER", "")
        self.engine.save(run)

    def owed(self, **fields):
        self.tools.pr = {"state": "MERGED", "headRefOid": git(self.work, "rev-parse", "HEAD")}
        return self.stopped(**{"repo_path": str(self.repo), "pr": PR, "merged_by": "ann", "unremoved": True, "stands": "wait"} | fields)

    def run_now(self):
        return self.engine.store.load("r", "7")

    def end(self, process):
        process.kill()
        process.wait()

    def lines(self):
        return [e["reason"] for e in self.engine.store.history() if e["type"] == "kept_worktree"]

    def logged(self):
        return [e for e in self.engine.store.history() if e["type"] != "machine"]  # each tick logs that one

    def spoil(self, how):
        if how == "edit":
            (self.work / "note.txt").write_text("mine")
        elif how == "unseen":
            self.ignore(".env", "a", None)
        elif how == "branch":
            git(self.work, "switch", "-q", "-c", "other")
        elif how == "lone":
            git(self.work, "checkout", "-q", "--detach")
            self.commit("lone")
            git(self.work, "checkout", "-q", "workshop/7")
        elif how == "unpushed":
            self.commit("unpushed")
        elif how == "reverted":
            self.commit("reverted")
            git(self.work, "revert", "--no-edit", "HEAD")
        elif how == "reset":
            self.commit("reset")
            git(self.work, "reset", "-q", "--hard", "HEAD~1")
        elif how == "shared":
            self.stopped(key="8", repo_path=str(self.repo), stands="working")
        elif how == "agent":
            self.tools.at_work = {"w5:1"}
        elif how == "talk":
            self.tools.pane_exists = lambda pane: pane == "w5:3"
            run = self.run_now()
            run.talk_pane = "w5:3"
            self.engine.save(run)

    def test_it_goes_once_the_process_ends_and_the_run_carries_on(self):
        for state in BODIES:
            with self.subTest(state):
                self.setUp()
                held = self.process_in(self.work)
                self.merged_run(state)
                self.look()
                self.assertEqual((self.work.exists(), bool(git(self.repo, "branch", "--list", "workshop/7")), self.tools.closed_workspaces), (True, True, []))
                self.assertIn(f"kept     r/7 {self.work}: a process still runs in it", self.status())
                before, reports = self.run_now(), self.source.reports[:]
                self.end(held)
                self.look()
                run = self.run_now()
                self.assertEqual((self.work.exists(), git(self.repo, "branch", "--list", "workshop/7"), self.tools.closed_workspaces), (False, "", ["w5:1"]))
                self.assertEqual((run.step, run.stands, run.wake_at, run.pipeline, run.how), (before.step, before.stands, before.wake_at, before.pipeline, before.how))
                self.assertEqual((self.went("dropped"), self.source.reports), ([], reports))
                if state == "release steps":
                    self.assertEqual(self.engine.approve(run).how, "merged")
                else:
                    self.engine._prepare(run)
                    self.assertEqual((run.branch, Path(run.worktree).is_dir(), run.unremoved), ("workshop/7-after-merge", True, False))

    def test_a_workspace_with_another_pane_in_it_stays(self):
        self.tools.beside = True
        self.owed()
        self.look()
        self.assertEqual((self.work.exists(), self.tools.closed, self.tools.closed_workspaces), (False, ["w5:1"], []))

    def test_what_keeps_it_is_said_once(self):
        for how, why in (("edit", "uncommitted or untracked"), ("unseen", "git ignores .env"), ("branch", "it's on other"), ("lone", "found nowhere else"), ("unpushed", "it has commits that aren't on the PR"), ("reverted", "it has commits that aren't on the PR"), ("shared", "another run, 8, uses it too"), ("agent", "its agent is at work"), ("talk", "a talk is open in it"), ("no answer", "no answer")):
            with self.subTest(how):
                self.setUp()
                self.owed()
                self.spoil(how)
                with mock.patch.object(self.tools, "pr_state", **({"side_effect": ToolError("no answer")} if how == "no answer" else {"return_value": self.tools.pr})):
                    self.look()
                    self.look()
                self.assertTrue(self.work.exists())
                self.assertIn(why, self.engine.kept_why(self.run_now()))
                self.assertEqual(len(self.lines()), 1)
                if how == "no answer":
                    self.look()
                    self.assertFalse(self.work.exists())

    def test_a_commit_reset_away_keeps_the_branch_and_its_log(self):
        self.owed()
        self.spoil("reset")
        lone = git(self.work, "rev-parse", "ORIG_HEAD")
        self.look()
        self.assertEqual((self.work.exists(), git(self.repo, "log", "-1", "--walk-reflogs", "--format=%H", "workshop/7@{1}")), (False, lone))

    def test_a_commit_in_the_log_of_the_branch_alone_keeps_the_branch(self):
        """As where the worktree was made again, with a new log of its own."""
        self.spoil("reset")
        git(self.repo, "worktree", "remove", str(self.work))
        git(self.repo, "worktree", "add", "-q", str(self.work), "workshop/7")
        self.owed()
        self.look()
        self.assertEqual((self.work.exists(), bool(git(self.repo, "branch", "--list", "workshop/7"))), (False, True))

    def test_a_commit_reset_away_in_a_checkout_made_after_the_merge_keeps_that_checkout(self):
        run = self.merged_run("next look")
        self.engine._prepare(run)
        self.work = Path(run.worktree)
        held = self.process_in(self.work)
        self.later(run)
        self.spoil("reset")
        self.end(held)
        self.look()
        self.assertTrue(self.work.exists())
        self.assertIn("found nowhere else", self.engine.kept_why(self.run_now()))

    def test_what_a_drop_kept_and_a_run_with_no_mark_are_left_alone(self):
        for fields in ({"stands": "finished", "left_as": "dropped"}, {"unremoved": False}):
            with self.subTest(fields):
                self.owed(**fields)
                self.look()
                self.assertEqual((self.work.exists(), self.lines()), (True, []))

    def test_a_look_saved_by_the_old_code_still_settles(self):
        self.source.is_closed = True
        self.stopped(repo_path=str(self.repo))
        leftovers.settle(self.engine, {"closed": [["r", "7"]]})
        self.assertFalse(self.work.exists())

    def test_a_step_that_starts_between_the_look_and_the_removal_keeps_its_new_checkout(self):
        held = self.process_in(self.work)
        self.merged_run("next look")
        found = leftovers.consult(self.engine, self.cfg)
        self.end(held)
        run = self.run_now()
        self.engine._prepare(run)
        self.engine.save(run)
        leftovers.settle(self.engine, found)
        self.assertEqual((self.run_now().worktree, Path(run.worktree).is_dir(), self.work.exists()), (run.worktree, True, True))

    def test_each_look_takes_one_of_several_checkouts(self):
        old = self.process_in(self.work)
        run = self.merged_run("next look")
        self.engine._prepare(run)
        newest = Path(run.worktree)
        new = self.process_in(newest)
        self.later(run)
        self.end(old)
        self.end(new)
        self.look()
        self.assertEqual((newest.exists(), self.run_now().worktree), (False, str(self.work)))
        self.look()
        self.assertEqual((self.work.exists(), self.run_now().worktree), (False, ""))

    def test_the_next_checkout_starts_from_the_newest_base(self):
        run = self.merged_run("next look")
        self.engine._prepare(run)
        held = self.process_in(Path(run.worktree))
        self.later(run)
        self.end(held)
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "on")
        git(self.repo, "push", "-q", "origin", "main")
        self.look()
        run = self.run_now()
        self.assertEqual(run.worktree, "")
        self.engine._prepare(run)
        self.assertEqual(git(run.worktree, "rev-parse", "HEAD"), git(self.repo, "rev-parse", "main"))

    def test_no_state_loses_work_and_a_second_look_changes_nothing(self):
        spoils = ("", "edit", "unseen", "branch", "lone", "unpushed", "reverted", "reset", "shared", "agent", "talk")
        for spoiled, stands, owed, closed in itertools.product(spoils, ("stop", "wait", "working", "finished"), (True, False), (True, False)):
            with self.subTest(spoiled=spoiled, stands=stands, owed=owed, closed=closed):
                self.setUp()
                self.source.is_closed = closed
                self.owed(stands=stands, unremoved=owed)
                self.spoil(spoiled)
                been = git(self.work, "log", "--walk-reflogs", "--format=%H", "HEAD").split()
                self.look()
                first = (self.work.exists(), self.run_now(), self.logged(), self.tools.notes[:])
                self.look()
                self.assertEqual((self.work.exists(), self.run_now(), self.logged(), self.tools.notes), first)
                self.assertEqual(git(self.repo, "rev-list", *been, "--not", "--all", "--reflog"), "")
                shut = stands == "finished" and closed  # there an idle talk doesn't count, and the branch stays
                goes = {"": owed or shut, "reset": owed or shut, "unpushed": shut, "reverted": shut, "talk": shut and not owed}.get(spoiled, False)
                self.assertEqual(self.work.exists(), not goes)


if __name__ == "__main__":
    unittest.main()

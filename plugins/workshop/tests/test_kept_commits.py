"""A commit that only a log holds is saved before the worktree or the branch of its run goes: features/leftovers.md, "Commits that workshop saves"."""

import isolation  # noqa: F401
import os
import random
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_leftovers as base  # noqa: E402
import test_leftovers_merged as merged  # noqa: E402
from test_leftovers import PR, git  # noqa: E402
from workshop.engine_base import Stop  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.shell import ToolError  # noqa: E402

KEPT = "refs/workshop/kept"
ENDS = ("merge", "closed", "drop", "tidy", "after", "restart")


class KeptCommits(base.World):
    TOOLS = merged.ByBranch

    def setUp(self):
        super().setUp()
        self.source.is_closed = False
        self.pr("MERGED")

    def afresh(self, kind):
        """A new world, with the logs of its repos kept in `files` or in `reftable`."""
        made = mock.patch.dict(os.environ, {"GIT_DEFAULT_REF_FORMAT": kind})
        made.start()
        self.addCleanup(made.stop)
        self.setUp()
        self.assertEqual(git(self.work, "rev-parse", "--show-ref-format"), kind)

    def pr(self, state):
        head = git(self.work, "rev-parse", "HEAD")
        self.tools.pr = {"state": state, "isDraft": False, "reviewDecision": "APPROVED", "headRefOid": head, "baseRefName": "main", "mergeCommit": {"oid": head}, "body": "## After merge\n\n- x"}

    def refs(self, branch="workshop/7"):
        return dict(line.split() for line in git(self.repo, "for-each-ref", "--format=%(refname) %(objectname)", f"{KEPT}/{branch}").splitlines())

    def logged(self):
        return {e["ref"]: e["commit"] for e in self.saves()}

    def saves(self):
        return [e for e in self.engine.store.history() if e["type"] == "kept_commit"]

    def reset_away(self, name="lone"):
        lone = self.commit(name)
        git(self.work, "reset", "-q", "--hard", "HEAD~1")
        return lone

    def on_a_detached_head(self, name="lone"):
        on = git(self.work, "branch", "--show-current")
        git(self.work, "checkout", "-q", "--detach")
        lone = self.commit(name)
        git(self.work, "checkout", "-q", on)
        return lone

    def finished(self, **fields):
        return self.stopped(**{"repo_path": str(self.repo), "pr": PR, "stands": "finished", "left_as": "merged", "merged_by": "ann"} | fields)

    def start(self):
        return self.engine.start("r", "7", self.repo, "main", load("delivery"), self.source, restart=True)

    def after_the_merge(self):
        """The run of a merge, in the checkout its next step made."""
        run = self.engine.land(self.stopped(repo_path=str(self.repo), pr=PR, stands="finished"))
        self.engine._prepare(run)
        self.work = Path(run.worktree)
        return run

    def end(self, how, arrange):
        """Ends a run in one way, once `arrange` has been at work in its checkout. Gives what `arrange` did."""
        run = self.after_the_merge() if how == "after" else None
        made = arrange()
        if how in ("merge", "closed"):
            self.pr("MERGED" if how == "merge" else "CLOSED")
            self.engine.land(self.stopped(repo_path=str(self.repo), pr=PR, stands="finished"))
        elif how == "drop":
            self.drop()
        elif how == "tidy":
            self.engine.tidy(self.finished())
        elif how == "after":
            self.engine._follow(run, run.current, run.current["then"]["LATER"], "LATER", "")
            self.engine.save(run)
        else:
            self.stopped(repo_path=str(self.repo))
            self.source.is_closed = True
            self.look()
            self.source.is_closed = False
            self.start()
        return made

    def test_each_way_a_run_ends_saves_it_and_the_worktree_goes(self):
        for how in ENDS:
            for arrange in (self.reset_away, self.on_a_detached_head):
                if (how, arrange) == ("restart", self.on_a_detached_head):
                    continue  # the hourly look keeps that worktree, so the start makes no branch afresh
                with self.subTest(how=how, arrange=arrange.__name__):
                    self.setUp()
                    lone = self.end(how, arrange)
                    branch = "workshop/7-after-merge" if how == "after" else "workshop/7"
                    ref = f"{KEPT}/{branch}/{lone[:12]}"
                    self.assertEqual((self.refs(branch), self.logged(), len(self.saves())), ({ref: lone}, {ref: lone}, 1))
                    if how != "restart":  # its new run has both again
                        self.assertEqual((self.work.exists(), git(self.repo, "branch", "--list", branch)), (False, ""))

    def at_random(self, dice):
        """Commits made and left behind in the checkout, which ends where it began. Gives the commits its logs hold."""
        begun = git(self.work, "rev-parse", "HEAD")
        for turn in range(dice.randint(1, 5)):
            does = dice.choice(("commit", "amend", "reset", "detached", "tag", "branch", "push"))
            if does == "detached":
                self.on_a_detached_head(f"d{turn}")
                continue
            self.commit(f"f{turn}")
            if does == "amend":
                git(self.work, "commit", "-q", "--amend", "-m", f"again {turn}")
            elif does == "reset":
                git(self.work, "reset", "-q", "--hard", begun)
            elif does in ("tag", "branch"):
                git(self.work, does, f"held-{turn}")
            elif does == "push":
                git(self.work, "push", "-q", "origin", f"HEAD:refs/heads/pushed-{turn}")
        git(self.work, "reset", "-q", "--hard", begun)
        logs = ("HEAD", f"refs/heads/{git(self.work, 'branch', '--show-current')}")
        return {commit for log in logs for commit in git(self.work, "log", "--walk-reflogs", "--format=%H", log, "--").split()}

    def test_no_end_of_a_run_loses_a_commit_from_its_logs(self):
        for how in ENDS:
            for seed in range(6):
                with self.subTest(how=how, seed=seed):
                    self.setUp()
                    been = self.end(how, lambda: self.at_random(random.Random(f"{how}{seed}")))
                    self.assertEqual(git(self.repo, "rev-list", *been, "--not", "--all", "--reflog"), "")
                    self.assertEqual(len(self.saves()), len(self.logged()))

    def logs(self):
        """The files of both logs of the checkout, that of `HEAD` first."""
        own, shared = (Path(git(self.work, "rev-parse", "--path-format=absolute", which)) for which in ("--git-dir", "--git-common-dir"))
        return own / "logs" / "HEAD", shared / "logs" / "refs" / "heads" / git(self.work, "branch", "--show-current")

    def held(self):
        return set(git(self.repo, "rev-list", "--all", "--reflog").split())

    def lose_lines(self, goes):
        """Takes old lines out of both logs of the checkout, as git does once they are too old. `goes` gets the commit a line moved to."""
        for log in ("HEAD", f"refs/heads/{git(self.work, 'branch', '--show-current')}"):
            lines = list(enumerate(git(self.work, "log", "--walk-reflogs", "--format=%H", log, "--").split()))
            if old := [f"{log}@{{{n}}}" for n, commit in reversed(lines[1:]) if goes(commit)]:  # the last first, as each one moves those after it up
                git(self.work, "reflog", "delete", *old)

    def test_no_end_of_a_run_loses_a_commit_once_old_lines_of_its_logs_have_gone(self):
        for kind in ("files", "reftable"):
            for how in ENDS:
                for seed in range(6):
                    with self.subTest(kind=kind, how=how, seed=seed):
                        self.afresh(kind)

                        def arrange(dice=random.Random(f"gone {how}{seed}")):
                            self.at_random(dice)
                            self.lose_lines(lambda commit: dice.random() < 0.5)
                            return self.held()
                        self.assertLessEqual(self.end(how, arrange), self.held())

    def lose_the_line_of(self, commit):
        self.lose_lines(lambda moved_to: moved_to == commit)

    def test_in_reftable_the_hourly_look_keeps_the_worktree_for_a_commit_a_line_moved_from(self):
        """Git doesn't say there that the log of the branch holds it."""
        self.afresh("reftable")
        lone = self.reset_away()
        self.lose_the_line_of(lone)
        self.finished(unremoved=True, stands="wait")
        self.look()
        self.assertTrue(self.work.exists())
        self.assertIn(f"it has {lone[:12]}, a commit found nowhere else", self.status())

    def test_in_reftable_a_merge_saves_from_another_branch_only_what_no_line_moved_to(self):
        self.afresh("reftable")
        work, self.work = self.work, self.work.with_name("other")
        git(self.repo, "worktree", "add", "-q", "-b", "other", str(self.work))
        gone, _ = self.reset_away("line gone"), self.reset_away("line there")
        self.lose_the_line_of(gone)
        self.work = work
        self.end("merge", lambda: None)
        self.assertEqual((self.work.exists(), list(self.refs().values())), (False, [gone]))

    def test_the_hourly_look_keeps_the_branch_for_a_commit_a_line_moved_from(self):
        lone = self.reset_away()
        self.lose_the_line_of(lone)
        self.finished(unremoved=True, stands="wait")
        self.look()
        self.assertEqual((self.work.exists(), bool(git(self.repo, "branch", "--list", "workshop/7"))), (False, True))
        self.assertIn(lone, self.held())

    def test_a_commit_that_git_has_cleared_out_keeps_nothing(self):
        lone = self.reset_away()
        self.lose_the_line_of(lone)
        for log in self.logs():
            log.write_text(log.read_text().replace(lone, "12" * 20))
        self.end("merge", lambda: None)
        self.assertEqual((self.work.exists(), git(self.repo, "branch", "--list", "workshop/7"), self.refs(), self.saves()), (False, "", {}, []))

    def test_a_log_with_odd_text_is_read_by_its_lines(self):
        """Python ends a line at each of these, and git doesn't."""
        with mock.patch.dict("os.environ", {"GIT_COMMITTER_NAME": "A\x0b\x0c\x85\u2028feed B"}):
            lone = self.reset_away()
        for log in self.logs():
            log.write_bytes(log.read_bytes().replace(b"feed", b"\xff\xfe"))
        self.end("merge", lambda: None)
        self.assertEqual((self.work.exists(), list(self.refs().values())), (False, [lone]))

    def test_a_second_tidy_adds_no_ref_and_no_event(self):
        for seed in range(6):
            with self.subTest(seed=seed):
                self.setUp()
                self.at_random(random.Random(seed))
                run = self.finished()
                with mock.patch.object(self.tools, "remove_worktree", side_effect=ToolError("wt says no")):
                    self.assertEqual(self.engine._tidy(run), "wt says no")
                self.assertTrue(self.work.exists())
                first = self.refs(), self.saves()
                self.assertEqual(self.engine._tidy(run), "")
                self.assertEqual((self.refs(), self.saves(), self.work.exists()), (*first, False))

    def test_commits_amended_and_reset_away_are_all_saved(self):
        made = [self.commit("a")]
        git(self.work, "commit", "-q", "--amend", "-m", "again")
        made += [git(self.work, "rev-parse", "HEAD"), self.commit("b")]
        git(self.work, "reset", "-q", "--hard", "HEAD~2")
        made.append(self.reset_away("c"))
        self.end("merge", lambda: None)
        self.assertEqual(git(self.repo, "rev-list", *made, "--not", f"--glob={KEPT}/workshop/7"), "")
        self.assertEqual(self.logged(), self.refs())

    def test_a_commit_held_elsewhere_gets_no_ref(self):
        for hold in (("tag", "held"), ("branch", "held"), ("push", "-q", "origin", "HEAD:refs/heads/held")):
            for how in ENDS:
                with self.subTest(hold=hold, how=how):
                    self.setUp()

                    def arrange():
                        self.commit("a")
                        git(self.work, *hold)
                        git(self.work, "reset", "-q", "--hard", "HEAD~1")
                    self.end(how, arrange)
                    self.assertEqual((self.refs(""), self.saves()), ({}, []))

    def test_a_squash_merge_gets_no_ref_even_at_a_later_wait(self):
        """The waits after a merge pass no head of the PR, and its branch has gone from origin."""
        for later in (False, True):
            with self.subTest(later=later):
                self.setUp()
                wt = self.root / "bin" / "wt"
                wt.write_text(wt.read_text().replace("branch -q -d", "branch -q -D"))  # the real wt counts a squashed branch as merged
                self.commit("a")
                self.pr("MERGED")
                git(self.repo, "merge", "-q", "--squash", "workshop/7")
                git(self.repo, "commit", "-q", "-m", "squashed")
                git(self.repo, "push", "-q", "origin", "main")
                if later:
                    self.assertEqual(self.engine._tidy(self.finished()), "")
                else:
                    self.end("merge", lambda: None)
                self.assertEqual((self.work.exists(), git(self.repo, "branch", "--list", "workshop/7"), self.refs(""), self.saves()), (False, "", {}, []))

    def test_tidy_prints_each_ref_above_its_own_line(self):
        lone = self.reset_away()
        self.assertEqual(self.engine.tidy(self.finished()), f"Saved commit {lone[:12]} as {KEPT}/workshop/7/{lone[:12]}\nTidied 7: worktree removed and workspace closed.")

    def test_a_tidy_that_wt_refuses_prints_the_ref_with_the_reason(self):
        lone = self.reset_away()
        with mock.patch.object(self.tools, "remove_worktree", side_effect=ToolError("wt says no")), self.assertRaisesRegex(ToolError, f"^Saved commit {lone[:12]} as .*\nKept .*: wt says no$"):
            self.engine.tidy(self.finished())

    def set_aside(self):
        """A finished run with a second checkout, and the commit left behind in each, the first one first."""
        first, work = self.reset_away(), self.work
        self.work = work.with_name("old")
        git(self.repo, "worktree", "add", "-q", "-b", "workshop/7-old", str(self.work))
        second = self.reset_away("lone too")
        self.work = work
        return self.finished(set_aside=[{"worktree": str(work.with_name("old")), "branch": "workshop/7-old", "pane": "", "step_pane": ""}]), first, second

    def test_tidy_prints_the_refs_of_both_checkouts_once_each(self):
        run, first, second = self.set_aside()
        self.assertEqual(self.engine.tidy(run), f"Saved commit {first[:12]} as {KEPT}/workshop/7/{first[:12]}\nSaved commit {second[:12]} as {KEPT}/workshop/7-old/{second[:12]}\nTidied 7: worktree removed and workspace closed.")

    def test_tidy_prints_the_ref_where_github_then_gives_no_answer(self):
        run, first, _ = self.set_aside()
        with mock.patch.object(self.tools, "pr_state", side_effect=[self.tools.pr, ToolError("no answer")]), self.assertRaisesRegex(ToolError, f"^Saved commit {first[:12]} as .*\nno answer$"):
            self.engine.tidy(run)

    def test_workshop_killed_before_the_removal_leaves_the_ref_and_the_worktree(self):
        lone = self.reset_away()
        run = self.finished()
        with mock.patch.object(self.tools, "remove_worktree", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.engine._tidy(run)
        self.assertEqual((list(self.refs().values()), self.work.exists()), ([lone], True))
        self.assertEqual((self.engine._tidy(run), self.work.exists(), len(self.saves())), ("", False, 1))

    def test_with_no_log_of_head_both_stay_and_status_says_why(self):
        (Path(git(self.work, "rev-parse", "--absolute-git-dir")) / "logs" / "HEAD").unlink()
        self.end("merge", lambda: None)
        self.assertTrue(self.work.exists() and git(self.repo, "branch", "--list", "workshop/7"))
        self.assertIn(f"kept     r/7 {self.work}: git kept no log of its HEAD", self.status())

    def block(self):
        """Git can't make a ref below one that is there."""
        git(self.repo, "update-ref", f"{KEPT}/workshop", "main")

    def test_a_failed_check_or_save_keeps_both_with_the_reason(self):
        for fails in ("save", "check"):
            with self.subTest(fails):
                self.setUp()
                lone, run = self.reset_away(), self.finished()
                if fails == "save":
                    self.block()
                    why = self.engine._tidy(run)
                else:
                    with mock.patch.object(self.tools, "lone_commit", side_effect=ToolError("no answer")):
                        why = self.engine._tidy(run)
                self.assertRegex(why, "cannot lock ref" if fails == "save" else "no answer")
                self.assertEqual((self.engine.kept_why(run), self.work.exists(), self.saves()), (why, True, []))
                self.assertIn(lone, git(self.repo, "log", "--walk-reflogs", "--format=%H", "workshop/7"))

    def test_a_restart_that_cant_save_stops_before_the_claim(self):
        self.reset_away()
        self.stopped(repo_path=str(self.repo))
        self.source.is_closed = True
        self.look()
        self.source.is_closed = False
        self.block()
        with self.assertRaisesRegex(Stop, "can't make it afresh: .*cannot lock ref"):
            self.start()
        self.assertEqual((self.source.claimed, bool(git(self.repo, "branch", "--list", "workshop/7"))), ([], True))

    def test_a_start_or_a_next_step_begins_on_the_newest_base(self):
        for how in ("restart", "after"):
            with self.subTest(how):
                self.setUp()

                def arrange():
                    self.reset_away()
                    git(self.repo, "commit", "-q", "--allow-empty", "-m", "newer")
                    git(self.repo, "push", "-q", "origin", "main")
                self.end(how, arrange)
                run = self.engine.store.load("r", "7")
                self.engine._prepare(run)
                self.assertEqual(git(run.worktree, "rev-parse", "HEAD"), git(self.repo, "rev-parse", "main"))

    def test_the_log_read_is_that_of_the_branch_checked_out(self):
        git(self.work, "switch", "-q", "-c", "other")
        lone = self.reset_away()
        gone = Path(git(self.work, "rev-parse", "--absolute-git-dir")) / "logs" / "HEAD"
        gone.write_text(gone.read_text().splitlines(keepends=True)[0])  # so the log of `other` alone has the commit
        self.assertEqual(self.engine._tidy(self.finished()), "")
        self.assertEqual((git(self.repo, "branch", "--list", "other"), list(self.refs().values())), ("", [lone]))


if __name__ == "__main__":
    unittest.main()

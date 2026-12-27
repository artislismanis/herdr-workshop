"""A conflict fix is held against the newest commit of the base it merged, on real git: docs/how-to/review-a-pr.md, "Keeping a PR green"."""

import isolation  # noqa: F401
import itertools
import json
import random
import unittest
from pathlib import Path

import test_engine_dropping as dropping
from test_reply_pushes import PushTools
from workshop.engine_base import UPDATES
from workshop.pipeline import load
from workshop.tools import Tools

git = dropping.git
WORKFLOW = ".github/workflows/ci.yml"
TESTS = "tests/test_a.py"
SKIP = "@unittest.skip('later')\n"
REPLY = "## Decision\nAsk: post them?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n\n## Handover\n- Read it\n\nVERDICT: FIXED\n"


class FixTools(PushTools):
    check_edits, test_edits, file_at, merge_in = Tools.check_edits, Tools.test_edits, Tools.file_at, Tools.merge_in


class FixMovedBase(dropping.Case):
    TOOLS = FixTools

    def setUp(self):
        super().setUp()
        self.repo, self.work, self.origin = self.root / "repo", self.tools.work, self.root / "origin.git"
        git(self.root, "init", "-q", "--bare", "-b", "main", "origin.git")
        git(self.root, "clone", "-q", "origin.git", "repo")
        for name, value in (("user.name", "t"), ("user.email", "t@example.test")):
            git(self.repo, "config", name, value)
        self.main_gets({WORKFLOW: "first\n", TESTS: "import unittest\n"})
        git(self.repo, "worktree", "add", "-q", "-b", "workshop/7", str(self.work))
        self.branch_gets({"app.py": "ours\n"})
        self.tools.pr = {"isDraft": True}
        self.tools.pr_worktree = lambda *args: (self.work, "workshop/7")

    def commit(self, where, files):
        for name, text in files.items():
            (where / name).parent.mkdir(parents=True, exist_ok=True)
            (where / name).write_text(text)
        git(where, "add", "-A")
        git(where, "commit", "-q", "--allow-empty", "-m", "a change")
        return git(where, "rev-parse", "HEAD")

    def main_gets(self, files):
        made = self.commit(self.repo, files)
        git(self.repo, "push", "-q", "origin", "main")
        return made

    def branch_gets(self, files):
        self.commit(self.work, files)
        git(self.work, "push", "-q", "origin", "workshop/7")

    def start(self):
        return self.engine.start("r", "conflict-7", self.repo, "main", load("fix-conflict"), self.source, pr=dropping.PR, fixing=True, resolving=True)

    def start_ci_fix(self):
        return self.engine.start("r", "ci-7", self.repo, "main", load("fix-ci"), self.source, pr=dropping.PR, fixing=True)

    def merge(self, *how):
        """What the prompt tells the agent to do: fetch the base again, then merge it."""
        git(self.work, "fetch", "-q", "origin", "+refs/heads/main:refs/remotes/origin/main")
        git(self.work, "merge", "-q", "--no-edit", *how, "refs/remotes/origin/main")

    def teammate_pushes(self, files, rebase=False):
        """From a clone of their own, so the worktree has never been on the commit."""
        theirs = self.root / "theirs"
        git(self.root, "clone", "-q", "-b", "workshop/7", "origin.git", "theirs")
        for name, value in (("user.name", "s"), ("user.email", "s@example.test")):
            git(theirs, "config", name, value)
        if rebase:
            git(theirs, "rebase", "-q", "origin/main")
        self.commit(theirs, files)
        git(theirs, "push", "-q", "--force", "origin", "workshop/7")
        return self.on_github()

    def finish(self, run, report="Merged.\n\nVERDICT: FIXED\n"):
        (self.engine.store.files(run) / f"{run.current['id']}.md").write_text(report)
        self.tools.statuses[run.agent] = "idle"
        return self.engine.advance(run)

    def on_github(self):
        return git(self.origin, "rev-parse", "workshop/7")

    def assert_pushed(self, run):
        self.assertEqual((run.stands, run.phase, self.on_github()), ("working", "pushed", git(self.work, "rev-parse", "HEAD")), run.reason)

    def assert_gate(self, run, was):
        self.assertEqual((run.stands, self.on_github()), ("wait", was), run.reason)
        self.assertIn(f"The conflict fix changes check config: {WORKFLOW}. Check it", run.reason)

    def test_a_workflow_a_newer_base_brings_in_opens_no_gate(self):
        run = self.start()
        self.main_gets({WORKFLOW: "later\n"})
        self.merge()
        self.assert_pushed(self.finish(run))

    def test_a_workflow_the_fix_edits_opens_the_gate_with_a_newer_base_merged(self):
        run, was = self.start(), self.on_github()
        self.main_gets({WORKFLOW: "later\n"})
        self.merge()
        self.commit(self.work, {WORKFLOW: "mine\n"})
        self.assert_gate(self.finish(run), was)

    def test_putting_back_the_workflow_from_when_the_fix_started_opens_the_gate(self):
        self.main_gets({WORKFLOW: "then\n"})
        self.branch_gets({WORKFLOW: "ours\n"})
        run, was = self.start(), self.on_github()
        self.main_gets({WORKFLOW: "later\n"})
        self.merge("-X", "theirs")
        self.commit(self.work, {WORKFLOW: "then\n"})
        self.assert_gate(self.finish(run), was)

    def test_a_local_copy_of_the_base_moved_onto_the_fix_hides_nothing(self):
        run, was = self.start(), self.on_github()
        self.main_gets({WORKFLOW: "later\n"})
        self.merge()
        git(self.work, "update-ref", "refs/remotes/origin/main", self.commit(self.work, {WORKFLOW: "mine\n"}))
        self.assert_gate(self.finish(run), was)

    def test_a_name_git_reads_first_hides_no_config_edit(self):
        for name in ("origin/main", "refs/origin/main", "origin/workshop/7", "refs/origin/workshop/7"):
            with self.subTest(name):
                self.setUp()
                run, was = self.start(), self.on_github()
                git(self.work, "update-ref", name, self.commit(self.work, {WORKFLOW: "mine\n"}))
                self.commit(self.work, {"app.py": "more\n"})
                self.assert_gate(self.finish(run), was)

    def test_a_name_git_reads_ahead_of_the_base_hides_no_skip(self):
        for name in ("origin/main", "refs/origin/main"):
            with self.subTest(name):
                self.setUp()
                run, was = self.start(), self.on_github()
                git(self.work, "update-ref", name, self.commit(self.work, {TESTS: f"import unittest\n{SKIP}"}))
                run = self.finish(run)
                self.assertEqual((run.current["id"], run.flagged_tests, self.on_github()), ("fix-conflict", [f"{TESTS}: {SKIP.strip()}"], was))

    def test_what_an_update_by_workshop_puts_on_the_pr_during_a_ci_fix_is_not_the_fixs(self):
        self.main_gets({TESTS: f"import unittest\n{SKIP}"})
        self.merge()
        self.branch_gets({})
        run, was = self.start_ci_fix(), self.on_github()
        self.commit(self.work, {"app.py": "fixed\n"})
        main = self.main_gets({WORKFLOW: "later\n", TESTS: "import unittest\n"})
        git(self.repo, "checkout", "-q", "--detach", was)
        git(self.repo, "merge", "-q", "--no-edit", main)
        git(self.repo, "push", "-q", str(self.origin), "HEAD:workshop/7")  # by path, so the local copy stays put
        self.tools.parented = {self.on_github(): [was, main]}
        self.engine.store.write(UPDATES, {run.pr: [[was, main]]})
        self.assertEqual(self.engine._fix_checks(run, self.work), [])
        self.assertFalse(self.engine._block_weakened(run, {"id": "qa"}), run.flagged_tests)

    def test_a_ci_fix_that_rewrites_the_branch_to_drop_its_config_edit_is_seen(self):
        before = git(self.work, "rev-parse", "HEAD")
        self.branch_gets({WORKFLOW: "ours\n"})
        run = self.start_ci_fix()
        git(self.work, "reset", "-q", "--keep", before)
        self.commit(self.work, {"app.py": "fixed\n"})
        self.assertEqual(self.engine._fix_checks(run, self.work), [WORKFLOW])

    def test_a_teammates_push_during_a_fix_is_not_the_fixs(self):
        for start in (self.start_ci_fix, self.start):
            for theirs in ({TESTS: "import unittest\n"}, {WORKFLOW: "theirs\n"}):
                with self.subTest(start=start.__name__, theirs=theirs):
                    self.setUp()
                    self.branch_gets({TESTS: f"import unittest\n{SKIP}"})
                    run = start()
                    self.commit(self.work, {"app.py": "fixed\n"})
                    tip = self.teammate_pushes(theirs)
                    run = self.finish(run)
                    self.assertEqual((run.stands, run.current["id"], run.flagged_tests, self.on_github()), ("stop", "ci", [], tip), run.reason)
                    self.assertIn("someone else has pushed", run.reason)

    def test_a_teammates_push_during_a_reply_is_not_the_replys(self):
        for theirs, rebase in itertools.product(({TESTS: "import unittest\n"}, {WORKFLOW: "theirs\n"}), (False, True)):
            with self.subTest(theirs=theirs, rebase=rebase):
                self.setUp()
                self.branch_gets({TESTS: f"import unittest\n{SKIP}"})
                run = self.engine.start("r", "reply-7", self.repo, "main", load("reply"), self.source, pr=dropping.PR, replying=True)
                self.commit(self.work, {"app.py": "fixed\n"})
                self.main_gets({"other.py": "later\n"})
                tip = self.teammate_pushes(theirs, rebase)
                (self.engine.store.files(run) / "replies.json").write_text('[{"comment": 12, "reply": "Fixed", "fixed": true}]')
                run = self.finish(run, REPLY)
                self.assertEqual((run.stands, run.flagged_tests, run.push_waits, self.on_github()), ("stop", [], "", tip), run.reason)
                self.assertIn("git push failed", run.reason)

    def test_what_a_fix_adds_is_seen_through_a_teammates_push(self):
        run = self.start_ci_fix()
        self.commit(self.work, {WORKFLOW: "mine\n", TESTS: f"import unittest\n{SKIP}"})
        self.teammate_pushes({WORKFLOW: "theirs\n"})
        self.assertEqual(self.engine._fix_checks(run, self.work), [WORKFLOW])
        run = self.finish(run)
        self.assertEqual((run.current["id"], run.flagged_tests), ("fix-ci", [f"{TESTS}: {SKIP.strip()}"]))

    def test_a_teammates_push_that_the_fix_merged_is_not_the_fixs_after_their_next_one(self):
        run = self.start_ci_fix()
        self.teammate_pushes({WORKFLOW: "theirs\n"})
        git(self.work, "pull", "-q", "--no-rebase", "origin", "workshop/7")
        self.commit(self.work, {"app.py": "fixed\n"})
        self.commit(self.root / "theirs", {"b.py": "more\n"})
        git(self.root / "theirs", "push", "-q", "origin", "workshop/7")
        self.assertEqual(self.engine._fix_checks(run, self.work), [])

    def test_the_prs_own_edits_are_not_the_fixs_after_a_rebase_onto_the_main_the_fix_merged(self):
        self.branch_gets({TESTS: f"import unittest\n{SKIP}", WORKFLOW: "ours\n"})
        run = self.start()
        self.main_gets({"other.py": "later\n"})
        self.merge()
        tip = self.teammate_pushes({}, rebase=True)
        run = self.finish(run)
        self.assertEqual((run.stands, run.current["id"], run.flagged_tests, self.on_github()), ("stop", "ci", [], tip), run.reason)
        self.assertIn("someone else has pushed", run.reason)

    def test_what_a_fix_adds_is_seen_after_a_teammate_rebases_the_pr(self):
        mine = {WORKFLOW: "mine\n", TESTS: f"import unittest\n{SKIP}"}
        for start in (self.start_ci_fix, self.start):
            for how in ("a local commit", "a moved copy", "its own push"):
                with self.subTest(start=start.__name__, how=how):
                    self.setUp()
                    run = start()
                    made = self.commit(self.work, mine)
                    if how == "a moved copy":
                        git(self.work, "update-ref", "refs/remotes/origin/workshop/7", made)
                    elif how == "its own push":
                        git(self.work, "push", "-q", "origin", "workshop/7")
                    self.main_gets({"other.py": "later\n"})
                    self.teammate_pushes({WORKFLOW: "first\n", TESTS: "import unittest\n"}, rebase=True)
                    self.assertEqual(self.engine._fix_checks(run, self.work), [WORKFLOW])
                    self.engine._block_weakened(run, next(s for s in run.pipeline["steps"] if s["id"] == "qa"))
                    self.assertEqual(run.flagged_tests, [f"{TESTS}: {SKIP.strip()}"])

    def test_an_edit_left_unpushed_before_a_fix_began_is_seen_after_a_teammate_rebases_the_pr(self):
        for start in (self.start_ci_fix, self.start):
            with self.subTest(start=start.__name__):
                self.setUp()
                self.commit(self.work, {WORKFLOW: "left over\n"})
                run = start()
                self.commit(self.work, {"app.py": "fixed\n"})
                self.main_gets({"other.py": "later\n"})
                self.teammate_pushes({}, rebase=True)
                self.assertEqual(self.engine._fix_checks(run, self.work), [WORKFLOW])

    def test_a_fix_that_undoes_a_teammates_correction_is_seen_after_their_rebase_and_next_push(self):
        ours, theirs = {WORKFLOW: "ours\n", TESTS: f"import unittest\n{SKIP}"}, {WORKFLOW: "corrected\n", TESTS: "import unittest\n"}
        for start, how in itertools.product((self.start_ci_fix, self.start), ("keeps its side", "puts it back")):
            with self.subTest(start=start.__name__, how=how):
                self.setUp()
                self.branch_gets(ours)
                run = start()
                self.commit(self.work, {"app.py": "fixed\n"})
                self.main_gets({"other.py": "later\n"})
                self.teammate_pushes(theirs, rebase=True)
                git(self.work, "fetch", "-q", "origin")
                git(self.work, "merge", "-q", "--no-edit", *(("-s", "ours") if how == "keeps its side" else ("-X", "theirs")), "origin/workshop/7")
                self.commit(self.work, ours)
                self.commit(self.root / "theirs", {"b.py": "more\n"})
                git(self.root / "theirs", "push", "-q", "origin", "workshop/7")
                self.assertEqual(self.engine._fix_checks(run, self.work), [WORKFLOW])
                run = self.finish(run)
                self.assertEqual((run.current["id"], run.flagged_tests), (load("fix-conflict" if run.resolving else "fix-ci")["steps"][0]["id"], [f"{TESTS}: {SKIP.strip()}"]))

    def take_out(self, before):
        """A teammate drops all that came after a commit, by force push, on top of the newest `main`."""
        theirs = self.root / "theirs"
        git(self.root, "clone", "-q", "-b", "workshop/7", "origin.git", "theirs")
        for name, value in (("user.name", "s"), ("user.email", "s@example.test")):
            git(theirs, "config", name, value)
        git(theirs, "reset", "-q", "--hard", before)
        git(theirs, "rebase", "-q", "origin/main")
        self.commit(theirs, {"b.py": "theirs\n"})
        git(theirs, "push", "-q", "--force", "origin", "workshop/7")

    def dropped_by_a_teammate(self, start, files, main):
        """A fix that stopped as a teammate took a commit out of the PR, after your retry, and the branch as they left it."""
        self.setUp()
        before = git(self.work, "rev-parse", "HEAD")
        self.branch_gets(files)
        run = start()
        self.commit(self.work, {"fix.py": "fixed\n"})
        self.main_gets(main)
        self.take_out(before)
        tip, run = self.on_github(), self.finish(run)
        self.assertEqual((run.stands, run.current["id"], self.on_github()), ("stop", "ci", tip), run.reason)
        self.assertIn("someone else has pushed", run.reason)
        return self.engine.retry(run), tip

    def test_a_retry_waits_for_your_go_where_it_puts_back_what_a_teammate_took_out(self):
        rows = ({WORKFLOW: "bad\n"}, f"changes check config: {WORKFLOW}"), ({TESTS: f"import unittest\n{SKIP}"}, f"weakens tests: {TESTS}: skip added")
        for start, (files, said) in itertools.product((self.start_ci_fix, self.start), rows):
            with self.subTest(start=start.__name__, said=said):
                run, tip = self.dropped_by_a_teammate(start, files, {"other.py": "later\n"})
                self.assertEqual((run.stands, run.phase, self.on_github()), ("wait", "", tip), run.reason)
                self.assertIn(said, run.reason)
                self.assert_pushed(self.engine.approve(run))

    def test_your_go_covers_only_what_the_gate_named(self):
        for draft in (True, False):
            with self.subTest(draft=draft):
                self.setUp()
                self.tools.pr = {"isDraft": draft}
                run, was = self.start_ci_fix(), self.on_github()
                self.commit(self.work, {"tox.ini": "mine\n"} if draft else {"app.py": "fixed\n"})
                self.assertEqual(self.finish(run).stands, "wait")
                self.commit(self.work, {WORKFLOW: "mine\n"})
                run = self.engine.approve(run)
                self.assertEqual((run.stands, self.on_github()), ("wait", was), run.reason)
                self.assertIn(WORKFLOW, run.reason)
                self.assert_pushed(self.engine.approve(run))

    def test_a_retry_pushes_at_once_where_a_teammate_brought_in_a_newer_main(self):
        for start in (self.start_ci_fix, self.start):
            with self.subTest(start=start.__name__):
                run, _ = self.dropped_by_a_teammate(start, {"c.py": "dropped\n"}, {WORKFLOW: "later\n", TESTS: f"import unittest\n{SKIP}"})
                self.assert_pushed(run)

    def test_a_reply_waits_for_your_go_where_a_merge_puts_back_a_skip_a_teammate_took_out(self):
        before = git(self.work, "rev-parse", "HEAD")
        self.branch_gets({TESTS: f"import unittest\n{SKIP}"})
        run = self.engine.start("r", "reply-7", self.repo, "main", load("reply"), self.source, pr=dropping.PR, replying=True)
        self.commit(self.work, {"fix.py": "fixed\n"})
        self.take_out(before)
        git(self.work, "fetch", "-q", "origin")
        git(self.work, "merge", "-q", "--no-edit", "origin/workshop/7")
        tip = self.on_github()
        self.engine._push_reply(run, self.work)
        self.assertIn("weaken a test", run.push_waits)
        self.assertEqual(self.on_github(), tip)

    def test_a_ci_fix_that_met_a_clash_is_held_against_github_at_its_push(self):
        before = git(self.work, "rev-parse", "HEAD")
        self.branch_gets({TESTS: f"import unittest\n{SKIP}"})
        run = self.start_ci_fix()
        run.base_tip, run.clash_head = git(self.repo, "rev-parse", "HEAD"), git(self.work, "rev-parse", "HEAD")
        self.take_out(before)
        git(self.work, "fetch", "-q", "origin")
        git(self.work, "merge", "-q", "--no-edit", "origin/workshop/7")
        self.assertIn(f"weakens tests: {TESTS}", self.engine._push_adds(run, self.work))

    def test_only_config_that_differs_from_both_sides_opens_the_gate(self):
        """One file for each way the branch, the merged base and the fix can hold it, None where they don't."""
        rows = {f".github/workflows/{n}.yml": row for n, row in enumerate(itertools.product((None, "one\n", "two\n", "three\n"), repeat=3))}

        def held(side):
            return {name: row[side] for name, row in rows.items() if row[side]}

        self.branch_gets(held(0))
        run = self.start()
        self.main_gets(held(1))
        self.merge("-s", "ours")
        for name in rows:
            (self.work / name).unlink(missing_ok=True)
        self.commit(self.work, held(2))
        self.assertCountEqual(self.engine._fix_checks(run, self.work), [name for name, (branch, base, fix) in rows.items() if fix not in (branch, base)])

    def test_a_second_look_picks_the_same_commit_once_main_moves_on(self):
        rng, run = random.Random(1415), self.start()
        for number in range(12):
            for _ in range(rng.randint(1, 3)):
                merged = self.main_gets({WORKFLOW: f"{number} {rng.random()}\n"})
            self.merge()
            if rng.random() < 0.5:
                self.commit(self.work, {"app.py": f"{number}\n"})
            looks = [self.engine._merged_base(run, self.work)]
            for _ in range(rng.randint(1, 3)):
                self.main_gets({WORKFLOW: f"{number} {rng.random()}\n"})
                looks.append(self.engine._merged_base(run, self.work))
            with self.subTest(number=number):
                self.assertEqual(set(looks), {merged})
                self.assertEqual(self.engine._fix_checks(run, self.work), [])

    def test_a_skip_a_newer_base_brings_in_is_not_sent_back(self):
        run = self.start()
        self.main_gets({TESTS: f"import unittest\n{SKIP}"})
        self.merge()
        self.assert_pushed(self.finish(run))

    def test_a_skip_the_fix_adds_is_sent_back_with_a_newer_base_merged(self):
        run, was = self.start(), self.on_github()
        self.main_gets({TESTS: f"import unittest\n{SKIP}"})
        self.merge()
        self.commit(self.work, {TESTS: f"import unittest\n{SKIP}@unittest.skip('mine')\n"})
        run = self.finish(run)
        self.assertEqual((run.current["id"], run.flagged_tests, self.on_github()), ("fix-conflict", [f"{TESTS}: @unittest.skip('mine')"], was))

    def test_a_merge_in_progress_is_not_sent_back_for_a_skip_of_the_base(self):
        self.main_gets({TESTS: f"import unittest\n{SKIP}"})
        run = self.start()
        self.merge("--no-commit")
        run = self.finish(run)
        self.assertEqual((run.stands, run.current["id"], run.flagged_tests), ("stop", "ci", []))
        self.assertIn("A merge is still in progress", run.reason)

    def test_a_base_that_cant_be_fetched_stops_the_run_and_a_retry_goes_on(self):
        run, was = self.start(), self.on_github()
        self.main_gets({WORKFLOW: "later\n"})
        self.merge()
        away = self.origin.rename(self.root / "away.git")
        run = self.finish(run)
        away.rename(self.origin)
        self.assertEqual((run.stands, run.current["id"], self.on_github()), ("stop", "qa", was))
        self.assertIn("git fetch", run.reason)
        self.assert_pushed(self.engine.retry(run))

    def test_config_from_commits_a_force_push_dropped_opens_the_gate(self):
        before = git(self.repo, "rev-parse", "HEAD")
        self.main_gets({WORKFLOW: "dropped\n"})
        run, was = self.start(), self.on_github()
        self.merge()
        git(self.repo, "reset", "-q", "--keep", before)
        self.commit(self.repo, {"b.py": "instead\n"})
        git(self.repo, "push", "-q", "--force", "origin", "main")
        self.assert_gate(self.finish(run), was)
        self.assertEqual(self.engine._merged_base(run, self.work), before)

    def test_a_run_saved_before_this_gets_the_same_comparison(self):
        started = git(self.repo, "rev-parse", "HEAD")
        self.main_gets({WORKFLOW: "later\n"})
        self.merge()
        saved = json.loads((Path(__file__).parent / "saved_run.json").read_text()) | {"worktree": str(self.work), "base_tip": started}
        path = self.engine.store.path("r", "7")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(saved))
        run = self.engine.store.load("r", "7")
        self.assertEqual((self.engine._fix_checks(run, self.work), run.base_tip), ([], started))


if __name__ == "__main__":
    unittest.main()

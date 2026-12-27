import isolation  # noqa: F401
import unittest

import test_engine_dropping as dropping
from test_reply_pushes import PushTools
from workshop.pipeline import load
from workshop.tools import Tools

git = dropping.git
WORKFLOW = ".github/workflows/ci.yml"
TESTS = "tests/test_a.py"
SKIP = "@unittest.skip('later')\n"


class FixTools(PushTools):
    check_edits, test_edits, file_at = Tools.check_edits, Tools.test_edits, Tools.file_at


class TeammateRebases(dropping.Case):
    TOOLS = FixTools

    def commit(self, where, files):
        for name, text in files.items():
            (where / name).parent.mkdir(parents=True, exist_ok=True)
            (where / name).write_text(text)
        git(where, "add", "-A")
        git(where, "commit", "-q", "-m", "a change")

    def clone(self, name, *how):
        git(self.root, "clone", "-q", *how, "origin.git", name)
        for key, value in (("user.name", "t"), ("user.email", "t@example.test")):
            git(self.root / name, "config", key, value)
        return self.root / name

    def test_the_prs_own_edits_are_not_the_fixs_after_a_teammate_rebases_it(self):
        for pipeline, resolving in (("fix-ci", False), ("fix-conflict", True)):
            for own in ({TESTS: f"import unittest\n{SKIP}"}, {WORKFLOW: "the PR's own\n"}):
                with self.subTest(pipeline=pipeline, own=list(own)):
                    self.setUp()
                    self.work, origin = self.tools.work, self.root / "origin.git"
                    git(self.root, "init", "-q", "--bare", "-b", "main", "origin.git")
                    repo = self.clone("repo")
                    self.commit(repo, {WORKFLOW: "first\n", TESTS: "import unittest\n"})
                    git(repo, "push", "-q", "origin", "main")
                    git(repo, "worktree", "add", "-q", "-b", "workshop/7", str(self.work))
                    self.commit(self.work, own)
                    git(self.work, "push", "-q", "origin", "workshop/7")
                    self.tools.pr = {"isDraft": True}
                    self.tools.pr_worktree = lambda *args: (self.work, "workshop/7")
                    run = self.engine.start("r", "fix-7", repo, "main", load(pipeline), self.source, pr=dropping.PR, fixing=True, resolving=resolving)
                    self.commit(self.work, {"app.py": "fixed\n"})

                    self.commit(repo, {"other.py": "unrelated\n"})
                    git(repo, "push", "-q", "origin", "main")
                    theirs = self.clone("theirs", "-b", "workshop/7")
                    git(theirs, "rebase", "-q", "origin/main")
                    git(theirs, "push", "-q", "--force", "origin", "workshop/7")
                    tip = git(origin, "rev-parse", "workshop/7")

                    (self.engine.store.files(run) / f"{run.current['id']}.md").write_text("Merged.\n\nVERDICT: FIXED\n")
                    self.tools.statuses[run.agent] = "idle"
                    run = self.engine.advance(run)

                    self.assertEqual((run.stands, run.current["id"], run.flagged_tests, git(origin, "rev-parse", "workshop/7")), ("stop", "ci", [], tip), run.reason)
                    self.assertIn("someone else has pushed", run.reason)


if __name__ == "__main__":
    unittest.main()

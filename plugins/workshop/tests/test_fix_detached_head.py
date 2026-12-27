import isolation  # noqa: F401
import unittest

import test_engine_dropping as dropping
from test_reply_pushes import PushTools
from workshop.pipeline import load
from workshop.tools import Tools

git = dropping.git
WORKFLOW = ".github/workflows/ci.yml"


class FixTools(PushTools):
    check_edits, file_at = Tools.check_edits, Tools.file_at


class DetachedHead(dropping.Case):
    TOOLS = FixTools

    def commit(self, name, text):
        (self.work / name).parent.mkdir(parents=True, exist_ok=True)
        (self.work / name).write_text(text)
        git(self.work, "add", "-A")
        git(self.work, "commit", "-q", "-m", "a change")
        return git(self.work, "rev-parse", "HEAD")

    def test_config_on_the_branch_isnt_pushed_unseen_where_the_fix_is_on_a_detached_head(self):
        repo, self.work, origin = self.root / "repo", self.tools.work, self.root / "origin.git"
        git(self.root, "init", "-q", "--bare", "-b", "main", "origin.git")
        git(self.root, "clone", "-q", "origin.git", "repo")
        for name, value in (("user.name", "t"), ("user.email", "t@example.test")):
            git(repo, "config", name, value)
        git(repo, "commit", "-q", "--allow-empty", "-m", "first")
        git(repo, "push", "-q", "origin", "main")
        git(repo, "worktree", "add", "-q", "-b", "workshop/7", str(self.work))
        was = self.commit("app.py", "ours\n")
        git(self.work, "push", "-q", "origin", "workshop/7")
        self.tools.pr = {"isDraft": True}
        self.tools.pr_worktree = lambda *args: (self.work, "workshop/7")
        run = self.engine.start("r", "conflict-7", repo, "main", load("fix-conflict"), self.source, pr=dropping.PR, fixing=True, resolving=True)

        self.commit(WORKFLOW, "mine\n")
        git(self.work, "checkout", "-q", "--detach", was)
        self.commit("app.py", "fixed\n")
        (self.engine.store.files(run) / "fix-conflict.md").write_text("Merged.\n\nVERDICT: FIXED\n")
        self.tools.statuses[run.agent] = "idle"
        run = self.engine.advance(run)

        self.assertEqual(git(origin, "rev-parse", "workshop/7"), was, run.reason)


if __name__ == "__main__":
    unittest.main()

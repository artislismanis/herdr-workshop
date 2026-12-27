import isolation  # noqa: F401
import unittest

import test_engine_dropping as dropping
from test_reply_pushes import PushTools
from workshop.pipeline import load
from workshop.tools import Tools

git = dropping.git
WORKFLOW = ".github/workflows/ci.yml"


class RetryTools(PushTools):
    check_edits, test_edits, file_at, merge_in, checked_out = Tools.check_edits, Tools.test_edits, Tools.file_at, Tools.merge_in, Tools.checked_out


class RetryKeepsDroppedConfigOut(dropping.Case):
    TOOLS = RetryTools

    def commit(self, where, files):
        for name, text in files.items():
            (where / name).parent.mkdir(parents=True, exist_ok=True)
            (where / name).write_text(text)
        git(where, "add", "-A")
        git(where, "commit", "-q", "-m", "a change")
        return git(where, "rev-parse", "HEAD")

    def clone(self, name, *how):
        git(self.root, "clone", "-q", *how, "origin.git", name)
        for key, value in (("user.name", "t"), ("user.email", "t@example.test")):
            git(self.root / name, "config", key, value)
        return self.root / name

    def test_a_retry_puts_back_no_check_config_a_teammate_took_out_of_the_branch(self):
        for pipeline, resolving in (("fix-ci", False), ("fix-conflict", True)):
            with self.subTest(pipeline=pipeline):
                self.setUp()
                work, origin = self.tools.work, self.root / "origin.git"
                git(self.root, "init", "-q", "--bare", "-b", "main", "origin.git")
                repo = self.clone("repo")
                self.commit(repo, {WORKFLOW: "first\n"})
                git(repo, "push", "-q", "origin", "main")
                git(repo, "worktree", "add", "-q", "-b", "workshop/7", str(work))
                before = self.commit(work, {"app.py": "ours\n"})
                self.commit(work, {WORKFLOW: "taken out later\n"})
                git(work, "push", "-q", "origin", "workshop/7")
                self.tools.pr = {"isDraft": True}
                self.tools.pr_worktree = lambda *args: (work, "workshop/7")
                run = self.engine.start("r", "fix-7", repo, "main", load(pipeline), self.source, pr=dropping.PR, fixing=True, resolving=resolving)
                self.commit(work, {"fix.py": "fixed\n"})

                theirs = self.clone("theirs", "-b", "workshop/7")
                git(theirs, "reset", "-q", "--hard", before)
                self.commit(theirs, {"b.py": "theirs\n"})
                git(theirs, "push", "-q", "--force", "origin", "workshop/7")

                (self.engine.store.files(run) / f"{run.current['id']}.md").write_text("Merged.\n\nVERDICT: FIXED\n")
                self.tools.statuses[run.agent] = "idle"
                run = self.engine.advance(run)
                if run.stands == "stop":
                    run = self.engine.retry(run)

                self.assertEqual(git(origin, "show", f"workshop/7:{WORKFLOW}"), "first", run.reason)


if __name__ == "__main__":
    unittest.main()

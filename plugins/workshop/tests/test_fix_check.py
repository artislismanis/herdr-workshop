"""A fix checks what it broke before its report: docs/reference/pipelines.md, "The fix check"."""

import isolation  # noqa: F401
import random
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_properties  # noqa: E402
from fakes import Case  # noqa: E402
from test_second_check import NOT_SAFE, Checks  # noqa: E402
from workshop.engine_base import SECOND_VERDICTS, verdict_key  # noqa: E402
from workshop.pipeline import prompt_text  # noqa: E402
from workshop.tools import Tools  # noqa: E402

PROMPTS = ("fix.md", "fix-check.md")
DIFF = re.compile(r"`git diff (\S*) HEAD`")
COPY = re.compile(r"`git archive (\S*) \| tar -x -C <folder>`")
STEP = (
    "`git diff {since} HEAD`", "`git archive {since} | tar -x -C <folder>`", "before you write the report",
    "each condition, pattern, return and saved value your fix changed", "one input the old code handled right and one more input next to the fault", "on the old version and on yours",
    "never in the worktree", "Lines that `{base}` brought in since that version need no row", "Mend each change you didn't mean before this step ends",
    "write `## Fix check` afresh, with no row from an earlier round", "`input | before | after`", "Keep each row on one line, whatever the input holds",
    "A fix of docs alone, or a round that changes nothing, writes `None` and why in one line", "A row never describes a security fault you leave open",
)


def git(folder, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.test", *args], cwd=folder, check=True, capture_output=True, text=True).stdout.strip()


def fixes(tools):
    return [text for _, text in tools.prompts if "## Fix check" in text]


class Words(unittest.TestCase):
    texts, says = test_properties.Prompts.texts, test_properties.Prompts.says

    def test_both_fix_prompts_hold_the_step_and_the_version(self):
        for name in PROMPTS:
            self.says(name, *STEP)


class OldVersion(unittest.TestCase):
    def test_the_command_copies_the_old_version_from_a_tree_and_from_a_commit(self):
        with tempfile.TemporaryDirectory() as root:
            work, app = Path(root), Path(root) / "app.py"
            git(work, "init", "-q", "-b", "main")
            app.write_text("old\n")
            git(work, "add", "-A")
            git(work, "commit", "-q", "-m", "first")
            commit = git(work, "rev-parse", "HEAD")
            (work / "new.py").write_text("not committed at the review\n")
            tree = Tools().snapshot(work)
            app.write_text("fixed\n")
            git(work, "add", "-A")
            git(work, "commit", "-q", "-m", "the fix")

            command = COPY.search(prompt_text("fix.md"))[0].strip("`")
            for version, files in ((tree, {"app.py", "new.py"}), (commit, {"app.py"})):
                with self.subTest(version=version), tempfile.TemporaryDirectory() as folder:
                    subprocess.run(command.replace("{since}", version).replace("<folder>", folder), shell=True, cwd=work, check=True)
                    self.assertEqual({path.name for path in Path(folder).iterdir()}, files)
                    self.assertEqual((Path(folder) / "app.py").read_text(), "old\n")
                    self.assertIn("+fixed", git(work, "diff", version, "HEAD"))
            self.assertEqual(app.read_text(), "fixed\n")


class Delivery(Case):
    def started(self, review):
        again = "ai-re-review.md" if review == "ai-review" else "security-re-review.md"
        step = {"id": review, "kind": "agent", "prompt": f"{review}.md", "again": again, "fresh": True, "read_only": True, "verdict": ["PASS", "CHANGES_NEEDED"], "then": {"CHANGES_NEEDED": {"goto": "build", "max": 2, "prompt": "fix.md"}}}
        self.run = self.engine.start("r", "1", self.root, "main", {"name": "x", "steps": [{"id": "build", "kind": "agent", "prompt": "build.md"}, step]}, self.source)

    def ended(self, step, agent, text):
        (self.engine.store.files(self.run) / f"{step}.md").write_text(text)
        self.tools.statuses[agent] = "idle"
        self.run = self.engine.advance(self.run)

    def prompted(self, name):
        self.run.next_prompt, self.run.sender = name, "ai-review" if name == "fix.md" else "second-check"
        self.engine._prompt_agent(self.run, self.run.pipeline["steps"][0])
        return fixes(self.tools)[-1]

    def test_a_send_back_from_either_review_names_the_snapshot_it_read(self):
        for review in ("ai-review", "security"):
            with self.subTest(review=review):
                self.setUp()
                self.started(review)
                self.ended("build", self.run.agent, "Done\n")
                self.ended(review, self.run.step_agent, "VERDICT: CHANGES_NEEDED\n")
                read, (sent,) = self.run.reviewed, fixes(self.tools)
                self.assertTrue(read.startswith("tree"))
                self.assertEqual((DIFF.findall(sent), COPY.findall(sent)), ([read], [read]))

    def test_with_no_review_snapshot_it_names_the_code_the_fix_started_on_after_a_restart_too(self):
        self.started("ai-review")
        self.run.unchecked = ""  # as a step that ended leaves it
        for head in ("began", "half-done"):
            self.tools.heads = [head]
            self.assertEqual(DIFF.findall(self.prompted("fix.md")), ["began"])

    def test_every_fix_prompt_names_a_version_whatever_the_run_went_through(self):
        for seed in range(60):
            with self.subTest(seed=seed):
                self.setUp()
                self.started("ai-review")
                self.history(random.Random(seed))

    def history(self, pick):
        """Sends fix prompts after a made-up mix of what a run can have on record."""
        versions = set()
        for turn in range(12):
            event = pick.choice(("read", "forgot", "opened", "checked", "began", "ended"))
            if event == "read":
                self.run.reviewed = f"read{turn}"
            elif event == "forgot":  # a send-to, or a run an older version saved
                self.run.reviewed, self.run.seen_by = "", {}
            elif event == "opened":
                self.run.pr = pick.choice(("", "https://github.com/o/r/pull/9"))
            elif event == "checked":
                record = pick.choice(({}, {"head": ""}, {"head": f"head{turn}"}))
                self.engine.store.write(SECOND_VERDICTS, pick.choice(({}, {verdict_key(self.run): record})))
                versions.add(record.get("head"))
            else:
                self.run.unchecked = f"began{turn}" if event == "began" else ""
            self.tools.heads = [f"at{turn}"]
            versions |= {self.run.reviewed, self.run.unchecked, f"at{turn}"}
            name = pick.choice(PROMPTS)
            sent = self.prompted(name)
            found = DIFF.findall(sent) + COPY.findall(sent)
            self.assertEqual((len(found), len(set(found))), (2, 1), (event, name, found))
            self.assertIn(found[0], versions - {"", None}, (event, name))
            self.assertNotIn("{since}", sent)


class SecondCheck(Checks):
    def test_its_send_back_names_the_commit_it_read(self):
        self.checked(NOT_SAFE)
        self.tick()
        (sent,) = fixes(self.tools)
        self.assertIn("The second check of this change says it is not safe", sent)
        self.assertEqual((DIFF.findall(sent), COPY.findall(sent)), (["one"], ["one"]))


if __name__ == "__main__":
    unittest.main()

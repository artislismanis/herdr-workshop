"""A delivery opens its draft PR before its reviews: docs/reference/pipelines.md, The draft PR opens before the reviews."""

import isolation  # noqa: F401
import inspect
import json
import os
import random
import re
import unittest
from pathlib import Path
from unittest import mock

from fakes import SUMMARY, Case, old_order
from workshop import launch, profiles
from workshop.board import Board
from workshop.features import note, plan_clash
from workshop.engine_base import CI_MINUTES, CI_SETTLE, Stop, holding
from workshop.engine_safety import Safety
from workshop.pipeline import load
from workshop.scanners import Missing
from workshop.shell import ToolError
from workshop.store import Run

URL = "https://example.test/pr/1"
RED = [{"name": "test", "state": "FAILURE", "link": "https://ci.test/1"}, {"name": "lint", "state": "SUCCESS", "link": "https://ci.test/2"}]
GREEN = [{"name": "test", "state": "SUCCESS", "link": "https://ci.test/1"}]
RUNNING = [{"name": "test", "state": "PENDING", "link": "https://ci.test/1"}]
HALF = [RED[0], RUNNING[0] | {"name": "lint"}]
READY, PASS = "VERDICT: READY\n", "## Findings\n\nVERDICT: PASS\n"
BLOCKS = "## Findings\n\n### F1 blocking: Lines are lost\n\nIn a.py:3.\n\nVERDICT: CHANGES_NEEDED\n"
ROWS = "| Criterion | Status | Evidence |\n|---|---|---|\n| It works | pass | `a.py:1` |\n"
BUILT = f"## Acceptance criteria\n\n{ROWS}\n## How to revert\n\nRevert the squash commit.\n"
TEXT = f"DE-1 Move the facts\n\n{SUMMARY.replace('Nobody could find them.', 'Why it moved.')}\n## Testing\n\n{ROWS}\n## How to revert\n\nRevert the squash commit.\n"


class Early(Case):
    writes_notes = True
    no_fresh_read = True

    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": str(self.root / "none")})  # the shipped pipeline, not yours
        env.start()
        self.addCleanup(env.stop)
        self.tools.touched = lambda work, before, after: [] if before == after else ["a.py"]
        self.engine._same_premise = lambda *_: False  # each fix here is on a premise of its own
        self.builds = 0

    def pipeline(self, security=False, name="delivery"):
        pipeline = load(name)
        steps = [s for s in pipeline["steps"] if s["id"] != "copilot"]
        if security:
            steps.insert([s["id"] for s in steps].index("ai-review") + 1, next(s for s in profiles.build("M-medium", profiles.shipped()["M-medium"])["steps"] if s["id"] == "security"))
        return pipeline | {"steps": steps}

    def begin(self, security=False, commands=None, pipeline=None):
        self.run_ = self.engine.start("repo", "DE-1", self.root, "main", pipeline or self.pipeline(security), self.source, commands=commands)
        self.says("tasks", READY)

    def at(self):
        return self.run_.current["id"] if self.run_.current else ""

    def says(self, step, text=BUILT):
        self.assertEqual(self.at(), step, self.run_.reason)
        if step == "build":
            self.builds += 1
            self.tools.heads, self.tools.tree = [f"head{self.builds}"], f"tree{self.builds}"
        if step == "pr-text":
            (self.kept() / "pr.md").write_text(TEXT, encoding="utf-8")
        self.run_ = self.finish_agent(self.run_, self.run_.step_agent or self.run_.agent, step, text)

    def later(self, seconds=CI_SETTLE + 1):
        self.now += seconds
        self.run_ = self.engine.advance(self.run_)

    def to_review(self, security=False, commands=None, checks=()):
        self.begin(security, commands)
        self.tools.ci = list(checks)
        self.says("build")
        self.now += CI_SETTLE + 1
        self.assertEqual(self.at(), "ai-review", self.run_.reason)

    def steps(self, state="done"):
        return [e["step"] for e in self.engine.store.events(self.run_) if e["type"] == "step" and e["state"] == state]

    def prompts(self, step):
        return sorted(self.kept().glob(f"prompt-{step}-*.md"))

    def told(self):
        return self.prompts("build")[-1].read_text(encoding="utf-8")

    def logged(self, kind):
        return [e for e in self.engine.store.events(self.run_) if e["type"] == kind]


class Order(Early):
    def test_the_draft_opens_before_proof_and_the_reviews(self):
        for name in ("delivery", "delivery-solo"):
            for security in (False, True):
                with self.subTest(name=name, security=security):
                    self.setUp()
                    self.begin(pipeline=self.pipeline(security, name))
                    self.assertEqual((self.tools.pushes, self.tools.created), (0, 0))
                    self.says("build")
                    self.assertEqual((self.at(), self.tools.pushes, self.tools.created, self.run_.pr), ("ai-review", 1, 1, URL))
                    self.says("ai-review", PASS)
                    if security:
                        self.says("security", PASS)
                    self.says("pr-text", READY)
                    self.tools.ci = GREEN
                    self.later()
                    self.assertEqual(self.run_.stands, "finished", self.run_.reason)
                    self.assertEqual(self.steps(), ["tasks", "build", "qa", "open-pr", "proof", "ai-review", *["security"] * security, "pr-text", "ci"])

    def test_the_first_text_is_short_and_says_the_reviews_run(self):
        self.to_review()
        title, body = self.tools.created_with
        self.assertEqual(title, "DE-1: Title")
        self.assertIn("DE-1", body)
        self.assertIn("reviews of this change are still running", body)
        self.assertLess(len(body.split()), 40)

    def test_a_secret_in_a_commit_stops_the_run_before_any_push(self):
        self.begin()
        self.tools.secrets = [".env"]
        self.says("build")
        self.assertEqual((self.run_.stands, self.at(), self.tools.pushes, self.tools.created), ("stop", "build", 0, 0))
        self.assertIn("looks like a secret", self.run_.reason)

    def test_a_hit_of_gitleaks_stops_the_run_before_any_push_and_is_told_once(self):
        self.begin()
        self.tools.leaked = (["`stripe-access-token`: `a.py:3`"], "")
        self.says("build")
        self.assertEqual((self.run_.stands, self.at(), self.tools.pushes, self.tools.created), ("stop", "open-pr", 0, 0))
        self.assertIn("committed what looks like a secret: `stripe-access-token`: `a.py:3`", self.run_.reason)
        self.assertEqual(self.run_.reason_code, "rule")
        self.run_ = self.engine.retry(self.run_)
        self.assertEqual((self.at(), self.tools.pushes, self.tools.created), ("ai-review", 1, 1), self.run_.reason)

    def test_a_later_round_stops_only_for_a_new_hit(self):
        old, new = "`stripe-access-token`: `a.py:3`", "`npm-access-token`: `b.py:1`"
        self.begin()
        self.tools.leaked = ([old], "")
        self.says("build")
        self.run_ = self.engine.retry(self.run_)
        self.now += CI_SETTLE + 1
        self.says("ai-review", BLOCKS)
        self.tools.leaked = ([old, new], "")
        self.says("build")
        self.assertEqual((self.run_.stands, self.at(), self.tools.pushes), ("stop", "open-pr", 1))
        self.assertIn(new, self.run_.reason)
        self.assertNotIn(old, self.run_.reason)

    def test_the_stop_for_a_secret_says_if_the_branch_is_on_github(self):
        old, new = "`stripe-access-token`: `a.py:3`", "`npm-access-token`: `b.py:1`"
        self.begin()
        self.tools.leaked = ([old], "")
        self.says("build")
        self.assertIn("The branch isn't on GitHub.", self.run_.reason)
        self.assertIn("Then retry. Workshop holds every push of it until you do", self.run_.reason)
        self.run_ = self.engine.retry(self.run_)
        self.now += CI_SETTLE + 1
        self.says("ai-review", BLOCKS)
        self.tools.leaked, self.tools.tips = ([old, new], ""), {self.run_.branch: "head1"}
        self.says("build")
        self.assertIn("The branch is on GitHub from an earlier push.", self.run_.reason)

    def test_a_stacked_run_no_retry_can_reach_holds_its_push_until_the_secret_is_settled(self):
        for stands in ("wait", "finished", "stop"):
            for settled in ("rewritten", "pushed by hand"):
                with self.subTest(stands=stands, settled=settled):
                    self.setUp()
                    self.to_review()
                    self.engine.store.save(Run(repo="repo", key="DE-0", repo_path=str(self.root), base="main", pipeline={"steps": []}, branch="workshop/DE-0"))
                    self.run_.below, self.run_.below_head, self.run_.stands, self.run_.phase, self.run_.unvetted = "DE-0", "below1", stands, "", ""
                    self.engine.save(self.run_)
                    self.tools.tips, self.tools.leaked = {"workshop/DE-0": "below2"}, (["`npm-access-token`: `b.py:1`"], "")
                    for _ in range(3):
                        moved = self.engine.restack(self.engine.store.load("repo", "DE-1"))
                    self.assertEqual((getattr(self.tools, "forced", []), moved.leaks_told), ([], []))
                    self.assertEqual(len([e for e in self.logged("check_failed") if "npm-access-token" in e["reason"]]), 1)
                    if settled == "rewritten":
                        self.tools.leaked = ([], "")
                    else:
                        self.tools.tips = {**self.tools.tips, self.run_.branch: self.tools.head(self.root)}
                    self.engine.restack(self.engine.store.load("repo", "DE-1"))
                    self.assertEqual(self.tools.forced, [self.run_.branch])

    def test_a_push_you_ask_for_is_stopped_once_for_a_secret(self):
        self.to_review()
        self.run_.stands = "finished"
        self.engine.save(self.run_)
        self.tools.leaked, pushes = (["`npm-access-token`: `b.py:1`"], ""), self.tools.pushes
        with self.assertRaisesRegex(Stop, "npm-access-token.*Then ask for the push again"):
            self.engine.push_fixes(self.run_)
        self.assertEqual(self.tools.pushes, pushes)
        self.engine.push_fixes(self.engine.store.load("repo", "DE-1"))
        self.assertEqual(self.tools.pushes, pushes + 1)

    def test_no_code_pushes_a_branch_but_the_method_that_scans_it(self):
        package = Path(launch.__file__).parent
        found = [(path.name, line.strip()) for path in sorted(package.rglob("*.py")) for line in path.read_text(encoding="utf-8").splitlines() if re.search(r"\btools\.(?:force_)?push\b", line)]
        self.assertEqual(found, [("engine_safety.py", "self.tools.push(work, run.branch)"), ("engine_safety.py", "self.tools.force_push(work, run.branch, lease)")])
        self.assertIn("self._hold_leaks(", inspect.getsource(Safety._send_branch))

    def test_a_missing_gitleaks_is_logged_and_stops_nothing(self):
        self.begin()
        self.tools.leaked = ([], Missing("`gitleaks` skipped: `gitleaks` is not on PATH"))
        self.says("build")
        self.assertEqual((self.at(), self.tools.pushes), ("ai-review", 1))
        self.assertIn("secrets before the push: `gitleaks` skipped: `gitleaks` is not on PATH", [e["reason"] for e in self.logged("check_failed")])

    def test_proof_sends_work_back_with_no_wait_for_the_checks(self):
        self.tools.ci = RUNNING
        self.begin()
        with mock.patch.object(type(self.engine), "_proof", lambda engine, run, step: engine._step_done(run, step, engine._fail_step(run, step, "The test failed."), "FAILED")):
            self.says("build")
        self.assertEqual((self.at(), self.run_.loops.get("proof"), self.now), ("build", 1, 1000.0))


class Together(Early):
    def test_a_red_check_goes_back_with_the_findings_of_ai_review_alone(self):
        self.to_review(checks=RED)
        self.says("ai-review", BLOCKS)
        self.assertEqual((self.at(), self.run_.loops["ai-review"], self.run_.loops["ci"]), ("build", 1, 1))
        self.assertIn(str(self.kept() / "ai-review.md"), self.told())
        self.assertIn(str(self.kept() / "ci.md"), self.told())
        self.assertIn("https://ci.test/1", self.told())
        self.assertNotIn("https://ci.test/2", self.told())
        self.assertIn("VERDICT: FAILED", (self.kept() / "ci.md").read_text(encoding="utf-8"))

    def test_a_red_check_goes_back_with_the_findings_of_both_reviews(self):
        for first, second in ((BLOCKS, BLOCKS), (BLOCKS, PASS), (PASS, BLOCKS)):
            with self.subTest(first=first[-10:], second=second[-10:]):
                self.setUp()
                self.to_review(security=True, checks=RED)
                self.says("ai-review", first)
                self.assertEqual(self.at(), "security")
                self.says("security", second)
                self.assertEqual(self.at(), "build")
                self.assertEqual({name: self.run_.loops.get(name, 0) for name in ("ai-review", "security", "ci")}, {"ai-review": int(first == BLOCKS), "security": int(second == BLOCKS), "ci": 1})
                for step, said in (("ai-review", first), ("security", second), ("ci", BLOCKS)):
                    self.assertEqual(str(self.kept() / f"{step}.md") in self.told(), said == BLOCKS, step)
                self.assertIn("https://ci.test/1", self.told())

    def test_a_check_that_fails_mid_review_leaves_the_reviewer_reading(self):
        self.to_review(checks=RUNNING)
        self.tools.ci = RED
        self.later()
        self.assertEqual((self.at(), self.run_.phase, self.steps().count("ci")), ("ai-review", "prompted", 0))

    def test_reviews_that_pass_beside_a_red_check_go_back_before_pr_text(self):
        for security in (False, True):
            with self.subTest(security=security):
                self.setUp()
                self.to_review(security, checks=RED)
                self.says("ai-review", PASS)
                if security:
                    self.says("security", PASS)
                self.assertEqual((self.at(), self.run_.loops["ci"], self.prompts("pr-text")), ("build", 1, []))
                self.assertIn("CI is failing on", self.told())

    def test_reviews_that_pass_wait_for_no_check(self):
        self.to_review(checks=RUNNING)
        self.says("ai-review", PASS)
        self.assertEqual(self.at(), "pr-text")

    def test_findings_wait_for_the_checks_then_all_go_back(self):
        for security in (False, True):
            for unfinished in (RUNNING, HALF):
                with self.subTest(security=security, unfinished=len(unfinished)):
                    self.setUp()
                    self.to_review(security, checks=unfinished)
                    self.says("ai-review", BLOCKS)
                    if security:
                        self.says("security", BLOCKS)
                    self.later()
                    self.assertEqual((self.at(), len(self.prompts("ai-review")), self.run_.stands), ("ai-review", 1, "working"))
                    self.assertIn("wait for the checks", self.engine.explain(self.run_))
                    self.assertIn("wait for the checks", (self.kept() / "where.md").read_text(encoding="utf-8"))
                    self.tools.ci = RED
                    self.later()
                    self.assertEqual((self.at(), self.run_.loops["ci"]), ("build", 1))

    def test_the_board_gives_the_checks_that_findings_wait_for(self):
        self.to_review(checks=RUNNING)
        self.says("ai-review", BLOCKS)
        self.assertEqual((self.at(), self.run_.phase), ("ai-review", "checks"))
        shown = Board(self.engine, {"repos": {}}, lambda: 0.0).alive(self.run_, 80)
        self.assertIn("https://ci.test/1", " ".join(line.text for line in shown))

    def test_findings_go_alone_once_the_checks_pass_or_the_time_limit_ends(self):
        for checks, wait in ((GREEN, 60), (RUNNING, CI_MINUTES * 60 + 1)):
            with self.subTest(wait=wait):
                self.setUp()
                self.to_review(checks=RUNNING)
                self.says("ai-review", BLOCKS)
                self.assertEqual(self.at(), "ai-review")
                self.tools.ci = checks
                self.later(wait)
                self.assertEqual((self.at(), self.run_.loops.get("ci", 0)), ("build", 0))
                self.assertNotIn("ci.md", self.told())

    def test_the_time_limit_counts_from_the_push(self):
        self.to_review(checks=RUNNING)
        self.now += CI_MINUTES * 60
        self.says("ai-review", BLOCKS)
        self.assertEqual(self.at(), "build")

    def test_at_the_cap_of_ci_the_run_stops_and_a_retry_sends_the_findings(self):
        self.to_review(checks=RED)
        self.run_.loops["ci"] = 2
        self.engine.save(self.run_)
        self.says("ai-review", BLOCKS)
        self.assertEqual((self.run_.stands, self.at()), ("stop", "ai-review"))
        self.assertIn("ci still says FAILED after 2 rounds", self.run_.reason)
        self.run_ = self.engine.retry(self.run_)
        self.assertEqual((self.run_.stands, self.at(), len(self.prompts("ai-review"))), ("working", "build", 1), self.run_.reason)
        self.assertIn("ai-review.md", self.told())

    def test_at_the_cap_of_a_review_the_run_stops_with_no_wait(self):
        self.to_review(checks=RUNNING)
        self.run_.loops["ai-review"] = 2
        self.engine.save(self.run_)
        self.says("ai-review", BLOCKS)
        self.assertEqual((self.run_.stands, self.at()), ("stop", "ai-review"))
        self.assertIn("ai-review still says CHANGES_NEEDED after 2 rounds", self.run_.reason)

    def test_no_answer_from_github_lets_the_findings_go(self):
        self.to_review(checks=RED)
        self.tools.health = mock.Mock(side_effect=ToolError("gh pr view failed: HTTP 502"))
        self.says("ai-review", BLOCKS)
        self.assertEqual((self.at(), self.run_.loops.get("ci", 0)), ("build", 0))
        self.assertIn("checks beside the reviews: gh pr view failed: HTTP 502", [e["reason"] for e in self.logged("check_failed")])

    def test_checks_of_another_commit_say_nothing(self):
        self.to_review(checks=RED)
        self.tools.ci_head = "older"
        self.says("ai-review", BLOCKS)
        self.assertEqual((self.at(), self.run_.loops.get("ci", 0)), ("build", 0))
        self.assertIn("GitHub has older on the PR", self.logged("check_failed")[-1]["reason"])

    def test_no_checks_and_a_clash_with_the_base_hold_nothing(self):
        for clash in ("MERGEABLE", "CONFLICTING"):
            with self.subTest(clash=clash):
                self.setUp()
                self.to_review()
                self.tools.mergeable = clash
                self.says("ai-review", BLOCKS)
                self.assertEqual(self.at(), "build")

    def test_a_clash_is_still_settled_at_ci(self):
        self.to_review()
        self.tools.mergeable, self.tools.tips, self.tools.absent = "CONFLICTING", {"main": "newbase"}, frozenset({"newbase"})
        self.says("ai-review", PASS)
        self.says("pr-text", READY)
        self.later()
        self.assertEqual(self.at(), "fix-conflict", self.run_.reason)

    def test_a_pr_that_ended_stops_the_run_and_says_which(self):
        for state in ("CLOSED", "MERGED"):
            for text in (PASS, BLOCKS):
                with self.subTest(state=state, text=text[-10:]):
                    self.setUp()
                    self.to_review(checks=GREEN)
                    self.tools.pr = {"state": state}
                    self.says("ai-review", text)
                    self.assertEqual((self.run_.stands, self.run_.reason_code, hasattr(self.tools, "edited")), ("stop", "changed", False))
                    self.assertIn(f"The PR is {state.lower()}", self.run_.reason)

    def test_the_log_marks_a_red_check_found_beside_the_reviews(self):
        self.to_review(checks=RED)
        self.says("ai-review", PASS)
        self.tools.ci = GREEN
        self.says("build")
        self.now += CI_SETTLE + 1
        self.says("ai-review", PASS)
        self.says("pr-text", READY)
        self.tools.ci = RED
        self.later()
        self.assertEqual([e.get("beside", False) for e in self.logged("step") if e["step"] == "ci" and e.get("verdict") == "FAILED"], [True, False])


class LastCommit(Early):
    def to_ci(self, commands=None, checks=RUNNING):
        self.to_review(commands=commands, checks=checks)
        self.says("ai-review", PASS)
        self.says("pr-text", READY)
        self.assertEqual((self.run_.stands, self.at()), ("working", "ci"), self.run_.reason)

    def test_a_commit_after_the_reviews_waits_for_its_own_checks(self):
        self.to_ci()
        self.tools.heads, self.tools.ci_head, self.tools.ci = ["head2"], "head1", GREEN
        self.tools.tips = {self.run_.branch: "head2"}  # pushed, and GitHub doesn't have it yet
        self.later()
        self.assertNotEqual(self.run_.stands, "finished")
        self.tools.ci_head, self.tools.ci = "head2", RUNNING
        self.later()
        self.assertEqual((self.run_.stands, self.at()), ("working", "ci"))
        self.tools.ci = GREEN
        self.later()
        self.assertEqual(self.run_.stands, "finished", self.run_.reason)

    def test_a_second_pass_opens_no_pr_and_starts_no_checks(self):
        self.to_ci(commands={"ci": "start it"})
        self.assertEqual((self.tools.created, len(self.tools.ci_started)), (1, 1))
        for step in ("open-pr", "ci"):
            with self.subTest(step=step):
                self.run_.step, self.run_.phase = self.run_.index_of(step), ""
                self.engine._draft_pr(self.run_) if step == "open-pr" else self.engine._ci(self.run_, self.run_.current)
                self.assertEqual((self.tools.created, len(self.tools.ci_started)), (1, 1))

    def test_a_retry_at_ci_starts_the_checks_again(self):
        self.to_ci(commands={"ci": "start it"})
        self.later(CI_MINUTES * 60 + 1)
        self.later(CI_MINUTES * 60 + 1)  # past the one longer wait a rule gives it
        self.assertEqual((self.run_.stands, self.at()), ("stop", "ci"))
        self.run_ = self.engine.retry(self.run_)
        self.assertEqual((self.run_.stands, len(self.tools.ci_started)), ("working", 2))

    def test_no_run_ends_on_a_commit_whose_checks_did_not_pass(self):
        pick, ended = random.Random(1468), 0
        for number in range(60):
            self.setUp()
            security, final, passed = pick.random() < 0.5, {}, set()
            health = self.tools.health

            def read(url, fresh=False, health=health, passed=passed):
                found = health(url)
                if self.at() == "ci" and found["checks"] == GREEN:
                    passed.add(found["head"])
                return found

            self.tools.health = read
            self.begin(security, commands={"ci": "start it"})
            for _ in range(40):
                if self.run_.stands != "working":
                    break
                head = self.tools.heads[0]
                self.tools.ci = pick.choice([RUNNING, final.setdefault(head, pick.choice([GREEN, GREEN, RED]))])
                step = self.at()
                if step == "ci" or self.run_.phase == "checks":
                    self.later()
                else:
                    self.says(step, {"build": BUILT, "pr-text": READY}.get(step) or pick.choice([PASS, PASS, BLOCKS]))
                    self.now += CI_SETTLE + 1
            with self.subTest(number=number):
                self.assertNotEqual(self.run_.stands, "working")
                self.assertEqual(self.tools.created, 1)
                self.assertEqual(len(self.tools.ci_started), self.builds)
                if self.run_.stands == "finished":
                    ended += 1
                    self.assertIn(self.tools.heads[0], passed)
                    self.assertEqual(self.tools.edited_with[0], "DE-1 Move the facts")
        self.assertGreater(ended, 10)


class HeldSecret(Early):
    """Each place that pushes a branch: `test_no_code_pushes_a_branch_but_the_method_that_scans_it` finds any new one."""

    HIT = "`npm-access-token`: `b.py:1`"
    PLACES = ("open-pr", "ci", "moved layer", "asked for")

    def sent(self):
        return self.tools.pushes + len(getattr(self.tools, "forced", []))

    def reload(self):
        self.run_ = self.engine.store.load("repo", "DE-1")
        return self.run_

    def tick(self, below):
        """The layer below has moved, so the tick moves this one."""
        self.tools.tips = {**self.tools.tips, "workshop/DE-0": below}
        self.engine.restack(self.reload())
        self.reload()

    def stacked(self):
        """The run at its first review, with its PR open on top of another."""
        self.setUp()
        self.to_review()
        self.engine.store.save(Run(repo="repo", key="DE-0", repo_path=str(self.root), base="main", pipeline={"steps": []}, branch="workshop/DE-0"))
        self.run_.below, self.run_.below_head = "DE-0", "below1"
        self.engine.save(self.run_)
        self.tools.tips = {**self.tools.tips, "workshop/DE-0": "below1"}

    def stopped_at(self, place):
        """The run as a new secret stops the push at this place, with an earlier PR open. Gives how often it had pushed."""
        self.stacked()
        if place in ("open-pr", "moved layer"):
            self.says("ai-review", BLOCKS)
            before, self.tools.leaked = self.sent(), ([self.HIT], "")
            if place == "moved layer":
                self.tools.tips = {**self.tools.tips, "workshop/DE-0": "below2"}
            self.says("build")
        else:
            self.says("ai-review", PASS)
            self.says("pr-text", READY)
            if place == "asked for":
                self.tools.ci = GREEN
                self.later()
                self.assertEqual(self.run_.stands, "finished", self.run_.reason)
            before, self.tools.leaked, self.tools.behind = self.sent(), ([self.HIT], ""), 1
            self.tools.heads = ["head9"]  # a commit GitHub doesn't have
            if place == "ci":
                self.run_.phase = ""  # `ci` starts on that commit
                self.run_ = self.engine.advance(self.run_)
        if place == "asked for":
            with self.assertRaisesRegex(Stop, self.HIT):
                self.engine.push_fixes(self.run_)
        else:
            self.assertEqual((self.run_.stands, self.at()), ("stop", {"moved layer": "qa"}.get(place, place)), self.run_.reason)
            self.assertIn(self.HIT, self.run_.reason)
        self.assertEqual((self.sent(), self.reload().leaks_told, self.run_.leaks_accepted), (before, [self.HIT], []))
        return before

    def test_each_push_holds_a_told_secret_until_a_retry(self):
        for place in self.PLACES:
            with self.subTest(place=place):
                before = self.stopped_at(place)
                self.tick("below3")
                self.tick("below3")
                self.tools.leaked = ([], "`gitleaks` skipped: it took too long")
                self.tick("below4")
                self.assertEqual((self.sent(), self.run_.leaks_accepted), (before, []))
                self.tools.leaked = ([self.HIT], "")
                self.engine.push_fixes(self.run_) if place == "asked for" else self.engine.retry(self.run_)
                self.assertGreater(self.sent(), before, self.reload().reason)
                self.assertEqual((self.run_.leaks_told, self.run_.leaks_accepted), ([], [self.HIT]))
                self.run_.phase = self.run_.unvetted = ""  # no agent works in the checkout
                self.engine.save(self.run_)
                before = self.sent()
                self.tick("below5")
                self.assertEqual(self.sent(), before + 1)

    FAILED = ([], "`gitleaks` skipped: it took too long")
    MISSING = ([], Missing("`gitleaks` skipped: `gitleaks` is not on PATH"))

    def test_only_a_scan_that_failed_stops_a_push_with_no_secret_to_hold(self):
        for place in ("tick", "step", "second ask"):
            for scan, sends in ((([], ""), 1), (self.FAILED, 0), (self.MISSING, 1)):
                with self.subTest(place=place, scan=scan):
                    if place == "second ask":
                        self.stopped_at("asked for")
                    else:
                        self.stacked()
                    if place == "tick":
                        self.run_.stands, self.run_.phase, self.run_.unvetted = "finished", "", ""
                        self.engine.save(self.run_)
                    elif place == "step":
                        self.says("ai-review", BLOCKS)
                    before, told, self.tools.leaked = self.sent(), self.run_.leaks_told, scan
                    if place == "tick":
                        self.tick("below2")
                    elif place == "step":
                        self.says("build")
                    elif sends:
                        self.engine.push_fixes(self.run_)
                    else:
                        with self.assertRaisesRegex(Stop, "secret scan failed.*too long.*sent nothing.*ask for the push again"):
                            self.engine.push_fixes(self.run_)
                    self.assertEqual(self.sent(), before + sends, self.run_.reason)
                    if sends:
                        continue
                    self.assertEqual((self.reload().leaks_told, self.run_.leaks_accepted), (told, []))
                    if place == "step":
                        self.assertEqual((self.run_.stands, self.at(), self.run_.reason_code), ("stop", "open-pr", "broken"))
                        self.assertRegex(self.run_.reason, "secret scan failed.*too long.*sent nothing.*then retry")
                    self.tools.leaked = ([self.HIT] if told else [], "")
                    {"tick": lambda: self.tick("below2"), "step": lambda: self.engine.retry(self.run_), "second ask": lambda: self.engine.push_fixes(self.run_)}[place]()
                    self.assertEqual(self.sent(), before + 1)

    def test_a_secret_that_only_a_tick_found_is_held_until_a_scan_works(self):
        for stands in ("finished", "wait", "stop"):
            for scan in (self.FAILED, self.MISSING):
                with self.subTest(stands=stands, scan=scan):
                    self.stacked()
                    self.run_.stands, self.run_.phase, self.run_.unvetted, self.run_.reason = stands, "", "", "ai-review still says CHANGES_NEEDED after 2 rounds."
                    self.engine.save(self.run_)
                    before, notices, self.tools.leaked = self.sent(), len(self.tools.notes), ([self.HIT], "")
                    self.tools.heads = ["head9"]  # a commit GitHub doesn't have
                    self.tick("below2")
                    self.tick("below2")
                    self.assertEqual([self.HIT in e["reason"] for e in self.logged("check_failed")], [True])
                    self.assertEqual(len(self.tools.notes) - notices, stands != "stop")
                    self.tools.leaked = scan
                    self.tick("below3")
                    self.tick("below3")
                    self.assertEqual((self.sent(), len([e for e in self.logged("check_failed") if "secret scan failed" in e["reason"]])), (before, 1))
                    if stands == "finished":
                        with self.assertRaisesRegex(Stop, "secret scan failed"):
                            self.engine.push_fixes(self.reload())
                    self.tools.leaked = ([], "")
                    self.tick("below3")
                    self.assertEqual((self.sent(), self.run_.leaks_noticed), (before + 1, False))

    def test_what_holds_a_move_gives_one_notice_even_where_a_stopped_run_logged_it_first(self):
        holds = {self.HIT: {"leaked": ([self.HIT], "")}, "secret scan failed": {"leaked": self.FAILED}, "The worktree is on mine": {"on_branch": "mine"}, "Someone else pushed": {"ancestor": False}}
        for reason, held in holds.items():
            for then in ("finished", "wait"):
                with self.subTest(reason=reason, then=then):
                    self.stacked()
                    self.run_.phase = self.run_.unvetted = ""
                    self.tools.heads, self.tools.tips = ["head9"], {**self.tools.tips, self.run_.branch: "theirs"}
                    for name, value in held.items():
                        setattr(self.tools, name, value)
                    for stands, below, notices in (("stop", "below2", 0), (then, "below2", 1), ("stop", "below2", 0), (then, "below3", 0)):
                        self.run_.stands, before = stands, len(self.tools.notes)
                        self.engine.save(self.run_)
                        self.tick(below)
                        self.tick(below)
                        self.assertEqual(len(self.tools.notes) - before, notices, self.logged("check_failed"))
                    self.assertEqual([e["notice"] for e in self.logged("check_failed") if reason in e["reason"]], [False, True])

    def test_a_missing_gitleaks_lets_an_accepted_secret_through(self):
        before = self.stopped_at("open-pr")
        self.tick("below3")
        self.tools.leaked = self.MISSING
        self.run_ = self.engine.retry(self.run_)
        self.assertGreater(self.sent(), before, self.run_.reason)
        self.assertEqual(self.run_.leaks_accepted, [self.HIT])

    def test_a_resume_you_ask_for_accepts_it_as_a_retry_does(self):
        before = self.stopped_at("open-pr")
        self.run_ = self.engine.resume(self.run_, person=True)
        self.assertEqual((self.sent(), self.run_.leaks_accepted), (before + 1, [self.HIT]), self.run_.reason)

    def test_an_accepted_secret_that_was_taken_out_stops_the_push_if_it_comes_back(self):
        self.stopped_at("open-pr")
        self.run_ = self.engine.retry(self.run_)
        for leaked, stands in (([], "working"), ([self.HIT], "stop")):
            self.now += CI_SETTLE + 1
            self.says("ai-review", BLOCKS)
            self.tools.leaked = (leaked, "")
            self.says("build")
            self.assertEqual(self.run_.stands, stands, self.run_.reason)

    def test_a_send_back_or_a_pass_accepts_no_secret(self):
        before = self.stopped_at("open-pr")
        self.run_ = self.engine.retry(self.run_, "Take the key out.", to="build")
        self.says("build")
        self.assertEqual((self.run_.stands, self.at(), self.sent()), ("stop", "open-pr", before))
        self.assertIn(self.HIT, self.run_.reason)
        before = self.stopped_at("moved layer")
        self.run_ = self.engine.accept(self.run_)
        self.assertEqual((self.run_.stands, self.sent()), ("stop", before))
        self.assertIn(self.HIT, self.run_.reason)

    def test_a_retry_of_another_stop_accepts_no_secret(self):
        before = self.stopped_at("open-pr")
        self.run_.reason = "open-pr failed: GitHub is down"
        self.run_ = self.engine.retry(self.run_)
        self.assertEqual((self.run_.stands, self.sent()), ("stop", before))
        self.assertIn(self.HIT, self.run_.reason)


class FinalText(Early):
    def reviewed(self):
        self.to_review(checks=GREEN)
        self.says("ai-review", PASS)
        self.assertEqual(self.at(), "pr-text")

    def test_the_final_text_replaces_the_first_before_the_end(self):
        self.reviewed()
        self.assertFalse(hasattr(self.tools, "edited"))
        self.says("pr-text", READY)
        self.later()
        self.assertEqual((self.run_.stands, self.tools.edited), ("finished", [(URL, "DE-1 Move the facts")]))
        self.assertIn("Why it moved.", self.tools.body)
        self.assertNotIn("still running", self.tools.body)

    def test_a_refused_text_goes_back_to_pr_text_once(self):
        for right, wrong, said in (
            ("DE-1 Move", "Move", "The title must start with DE-1"),
            ("**Context:** One page holds them all.\n", "", "no `**Context:**` line in a summary on top"),
            ("**What:** Moves the facts.", "**What:**", "The `**What:**` line on top is empty"),
            ("## Testing", "## Checks", "no `## Testing` heading from the template"),
            ("## How to revert", "## Undo", "no `## How to revert` section"),
            ("| It works | pass | `a.py:1` |", "| It works | pass | read it |", "missing this row of the acceptance criteria table: | It works | pass | `a.py:1` |"),
        ):
            with self.subTest(said):
                self.setUp()
                self.reviewed()
                template = Path(self.run_.worktree) / ".github/pull_request_template.md"
                template.parent.mkdir(parents=True, exist_ok=True)
                template.write_text("## Testing\n", encoding="utf-8")
                self.assertEqual(TEXT.count(right), 1)
                for stands, at in (("working", "pr-text"), ("stop", "ci")):
                    (self.kept() / "pr.md").write_text(TEXT.replace(right, wrong), encoding="utf-8")
                    self.run_ = self.finish_agent(self.run_, self.run_.step_agent, "pr-text", READY)
                    self.assertEqual((self.run_.stands, self.at(), hasattr(self.tools, "edited")), (stands, at, False), self.run_.reason)
                    self.assertIn(said, (self.kept() / "open-pr.md").read_text(encoding="utf-8"))

    def test_what_a_person_wrote_stays_through_each_new_text(self):
        self.reviewed()
        self.tools.body = self.tools.body.replace("\n", "\r\n") + "\r\n\r\nAsk Kim before the merge.\r\n- [ ] Kim said yes"
        self.says("pr-text", READY)
        self.tools.ci = RED
        self.later()
        self.assertIn("Why it moved.", self.tools.body)
        self.tools.ci = GREEN
        self.says("build")
        self.now += CI_SETTLE + 1
        self.says("ai-review", PASS)
        with mock.patch(f"{__name__}.TEXT", TEXT.replace("Why it moved.", "Why it moved twice.")):
            self.says("pr-text", READY)
        for line in ("Why it moved twice.", "Ask Kim before the merge.", "- [ ] Kim said yes"):
            self.assertEqual(self.tools.body.count(line), 1, self.tools.body)
        self.assertNotIn("still running", self.tools.body)

    def test_the_first_text_is_not_kept_as_a_persons(self):
        for lost in (False, True):
            with self.subTest(lost=lost):
                self.setUp()
                self.reviewed()
                if lost:  # a kill as the PR opened, so `open-pr` runs again with no copy of what it sent
                    (self.kept() / "pr-sent.json").unlink()
                    self.run_.step, self.run_.phase = self.run_.index_of("open-pr"), ""
                    self.engine._draft_pr(self.run_)
                    self.run_.step = self.run_.index_of("pr-text")
                    self.run_.phase = "prompted"
                self.tools.body += "\n\nAsk Kim before the merge."
                self.says("pr-text", READY)
                self.assertIn("Why it moved.", self.tools.body)
                self.assertIn("Ask Kim before the merge.", self.tools.body)
                self.assertNotIn("still running", self.tools.body)

    def test_a_restart_keeps_what_a_person_wrote_on_the_open_pr(self):
        self.to_review(checks=GREEN)
        self.tools.body += "\n\nAsk Kim before the merge."
        self.run_ = self.engine.start("repo", "DE-1", self.root, "main", self.pipeline(), self.source, restart=True)
        self.says("tasks", READY)
        self.says("build")
        self.now += CI_SETTLE + 1
        self.says("ai-review", PASS)
        self.says("pr-text", READY)
        self.assertEqual(self.tools.created, 1)
        self.assertIn("Why it moved.", self.tools.body)
        self.assertIn("Ask Kim before the merge.", self.tools.body)

    def test_a_copy_that_names_another_pr_counts_as_none(self):
        for first in (True, False):
            with self.subTest(first=first):
                self.setUp()
                self.reviewed()
                (self.kept() / "pr-sent.json").write_text(json.dumps({"pr": "https://example.test/pr/9", "body": "Another."}), encoding="utf-8")
                if not first:
                    self.tools.body = "The description of the last attempt."
                self.run_.step, self.run_.phase = self.run_.index_of("open-pr"), ""
                self.engine._draft_pr(self.run_)
                self.run_.step, self.run_.phase = self.run_.index_of("pr-text"), "prompted"
                self.tools.body += "\n\nAsk Kim before the merge."
                self.says("pr-text", READY)
                self.assertIn("Why it moved.", self.tools.body)
                self.assertEqual("Ask Kim before the merge." in self.tools.body, first)
                for old in ("still running", "The description of the last attempt.", "Another."):
                    self.assertNotIn(old, self.tools.body)

    def test_a_new_known_gap_is_looked_for_in_an_unchanged_text(self):
        self.reviewed()
        self.says("pr-text", READY)
        self.assertEqual(self.at(), "ci")
        self.engine._gaps = lambda run: ["- Slow on a big repo"]
        self.later()
        self.assertEqual(self.at(), "pr-text")
        self.assertIn("missing this line of `## Known gaps`: - Slow on a big repo", (self.kept() / "open-pr.md").read_text(encoding="utf-8"))

    def test_a_pr_closed_after_the_reviews_gets_no_final_text(self):
        self.reviewed()
        self.tools.pr = {"state": "CLOSED"}
        self.says("pr-text", READY)
        self.assertEqual((self.run_.stands, hasattr(self.tools, "edited")), ("stop", False))
        self.assertIn("The PR is closed", self.run_.reason)


class OthersWait(Early):
    """What waits for the PR of a delivery lets go once its reviews are over and its final text is up."""

    def holds(self):
        store = self.engine.store
        with mock.patch.object(launch, "STACK_DEPTH", 3):
            stacked = launch.stack_on(self.engine, {"stack": True}, "repo", "blocked by #DE-1.")
        return (
            [r.key for r in holding(store, "repo", "pr", self.tools)] == ["DE-1"],
            stacked is None,
            launch.open_prs_held(self.engine, {"repos": {"repo": {"max_open_prs": 1}}}, "repo") == "",
        )

    def test_all_three_let_go_at_the_final_text(self):
        self.to_review(checks=GREEN)
        self.assertEqual((bool(self.run_.pr), self.holds()), (True, (True, True, True)))
        self.says("ai-review", PASS)
        self.assertEqual(self.holds(), (True, True, True))
        self.says("pr-text", READY)
        self.assertEqual((self.at(), self.holds()), ("ci", (False, False, False)))

    def test_with_no_pr_text_all_three_let_go_as_the_reviews_end(self):
        pipeline = self.pipeline()
        self.begin(pipeline=pipeline | {"steps": [s for s in pipeline["steps"] if s["id"] != "pr-text"]})
        self.tools.ci = GREEN
        self.says("build")
        self.assertEqual((self.at(), self.holds()), ("ai-review", (True, True, True)))
        self.now += CI_SETTLE + 1
        self.says("ai-review", PASS)
        self.assertEqual((self.at(), self.holds()), ("ci", (False, False, False)))

    def test_a_note_on_a_plan_clash_still_reaches_a_run_in_review(self):
        self.to_review(checks=GREEN)
        clash = {"id": "c1", "ours": "Ours.", "theirs": "Theirs.", "ruling": {"why": "It is older", "line": "0", "new_line": ""}}
        with mock.patch.object(note, "note") as left:
            plan_clash.pass_on(self.engine, Run(repo="repo", key="DE-2", repo_path="/", base="main", pipeline={"steps": []}), self.run_, clash)
        self.assertEqual(left.call_args.args[1][1], "repo/DE-1")
        self.says("ai-review", PASS)
        self.says("pr-text", READY)
        with self.assertRaisesRegex(ToolError, "its PR is open"):
            plan_clash.pass_on(self.engine, Run(repo="repo", key="DE-2", repo_path="/", base="main", pipeline={"steps": []}), self.run_, clash)

    def test_a_pr_opened_after_the_reviews_lets_go_as_it_opens(self):
        run = Run(repo="repo", key="DE-1", repo_path="/", base="main", pipeline=old_order(self.pipeline()), pr=URL)
        self.engine.store.save(run)
        self.assertEqual(self.holds(), (False, False, False))


def old_walk(reviews, checks):
    """The steps of the order before this one, as its code took them: findings go back alone, and a red check goes back from `ci`."""
    done, rounds = ["tasks"], {"ai-review": 0, "ci": 0}
    while True:
        done += ["build", "qa", "proof", "ai-review"]
        if reviews.pop(0) == BLOCKS:
            sender = "ai-review"
        else:
            done += ["pr-text", "open-pr", "ci"]
            if checks.pop(0) == GREEN:
                return done, "finished"
            sender = "ci"
        if rounds[sender] == 2:
            return done, "stop"
        rounds[sender] += 1


class OldOrder(Early):
    def walk(self, reviews, checks):
        """Drives the run by the script, and gives its steps and end."""
        self.tools.ci = []
        for _ in range(60):
            step = self.at()
            if self.run_.stands != "working" or not step:
                break
            if step == "ci":
                self.tools.ci = checks.pop(0)
                self.later()
            else:
                self.says(step, {"build": BUILT, "pr-text": READY}.get(step) or reviews.pop(0))
        return self.steps(), self.run_.stands

    def test_a_pipeline_or_saved_run_in_the_old_order_walks_as_before(self):
        pick = random.Random(468)
        for number in range(40):
            reviews, checks = pick.choices([PASS, PASS, BLOCKS], k=12), pick.choices([GREEN, RED], k=12)
            for saved in (False, True):
                with self.subTest(number=number, saved=saved):
                    self.setUp()
                    self.begin(pipeline=old_order(self.pipeline()))
                    if saved:  # a file from before the new fields
                        path = self.engine.store.path("repo", "DE-1")
                        kept = json.loads(path.read_text(encoding="utf-8"))
                        for name in ("checks_at", "checks_started", "text_up","leaks_told", "leaks_accepted", "leaks_noticed"):
                            del kept[name]
                        path.write_text(json.dumps(kept), encoding="utf-8")
                        self.run_ = self.engine.store.load("repo", "DE-1")
                    self.assertEqual(self.walk(list(reviews), list(checks)), old_walk(list(reviews), list(checks)))
                    self.assertNotIn("still running", getattr(self.tools, "created_with", ("", ""))[1])

    def test_a_repo_with_a_command_for_ci_starts_it_at_each_pass_as_before(self):
        self.begin(pipeline=old_order(self.pipeline()), commands={"ci": "start it"})
        self.says("build")
        self.says("ai-review", PASS)
        self.says("pr-text", READY)
        self.assertEqual((self.at(), len(self.tools.ci_started)), ("ci", 1))
        self.run_.phase = ""
        self.engine._ci(self.run_, self.run_.current)
        self.assertEqual(len(self.tools.ci_started), 2)

    def test_gated_keeps_its_order(self):
        steps = [s["id"] for s in load("gated")["steps"]]
        self.assertGreater(steps.index("open-pr"), steps.index("ai-review"))
        self.assertFalse(Run(repo="r", key="1", repo_path="/", base="main", pipeline=load("gated")).opens_early)


if __name__ == "__main__":
    unittest.main()

"""What answers a question that can name an old security fault reaches that reviewer alone: features/private_faults.md."""

import isolation  # noqa: F401
import json
import unittest

import test_pre_existing_tests as base
from test_first_question_is_withheld import CARD, MARK
from test_pre_existing import finding
from workshop import answers, learn, operator
from workshop.store import Run

WORDS = f"Yes, the {MARK} is known."


class Answered(base.Old):
    VISIBILITY = "PUBLIC"

    def setUp(self):
        super().setUp()
        self.engine.person = True

    def asked(self, step="ai-review", found=finding(summary=f"Security: {MARK}")):
        self.start(step)
        (self.folder / "ask.md").write_text(CARD, encoding="utf-8")
        self.turn(f"## Findings\n\n{found}VERDICT: PASS\n")
        self.assertEqual((self.run_.stands, MARK in self.run_.reason), ("wait", True))

    def kept(self):
        """The answers each later agent reads."""
        path = self.folder / "answers.md"
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def out(self):
        """What a later agent reads, and what is posted."""
        return self.kept() + "".join(path.read_text(encoding="utf-8") for path in self.inbox.rglob("*") if path.is_file())

    def swept(self):
        sweep = Run(repo="repo", key="sweep-learn-1", repo_path=str(self.repo), base="main", pipeline={"steps": []}, sweeping="learn")
        self.engine.store.save(sweep)
        learn.gather(self.engine.store, sweep, self.now, self.engine._cleaner, self.engine.tools.escape)
        return "".join(path.read_text(encoding="utf-8") for path in self.engine.store.files(sweep).rglob("*") if path.is_file())

    def test_an_answer_or_a_retry_reaches_the_reviewer_and_no_file_or_comment(self):
        for step in ("ai-review", "security"):
            for act in (self.engine.answer, self.engine.retry):
                with self.subTest(step=step, act=act.__name__):
                    self.setUp()
                    self.asked(step)
                    self.run_ = getattr(self.engine, act.__name__)(self.run_, WORDS)
                    self.assertEqual((self.run_.current["id"], self.run_.stands), (step, "working"))
                    self.assertIn(WORDS, self.tools.prompts[-1][1])
                    self.assertNotIn(MARK, self.out())

    def test_an_answer_with_no_readable_report_stays_too(self):
        self.start("ai-review")
        (self.folder / "ask.md").write_text(CARD, encoding="utf-8")
        self.turn("")
        self.run_ = self.engine.answer(self.run_, WORDS)
        self.assertNotIn(MARK, self.out())

    def test_a_pass_leaves_its_note_in_no_file_comment_or_sweep(self):
        self.asked()
        self.run_ = self.engine.accept(self.run_, WORDS)
        self.assertEqual(self.run_.current["id"], "security")
        self.assertNotIn(MARK, self.out() + self.swept())
        self.assertNotIn(MARK, json.dumps([e for e in self.engine.store.history() if e["type"] == "overridden"]))

    def test_a_pass_of_the_principal_is_still_kept_as_its_own(self):
        self.asked()
        self.engine.principal = True
        self.run_ = self.engine.accept(self.run_, WORDS)
        self.assertIn("This is from the Principal, an agent.", self.kept())
        self.assertNotIn(MARK, self.out())

    def test_work_sent_back_gives_the_builder_your_note_and_not_the_question(self):
        self.asked()
        self.run_ = self.engine.retry(self.run_, "Close the file.", to="build")
        self.assertEqual(self.run_.current["id"], "build")
        self.assertIn("Close the file.", (self.folder / "feedback.md").read_text(encoding="utf-8"))
        self.assertNotIn(MARK, self.out())
        self.assertNotIn("Close the file.", self.out())

    def test_the_sweep_gets_no_note_sent_back_from_such_a_stop(self):
        for report, swept in ((f"## Findings\n\n{finding(summary=f'Security: {MARK}')}VERDICT: PASS\n", False), ("", False), ("## Findings\n\nVERDICT: PASS\n", True)):
            with self.subTest(report=report):
                self.setUp()
                self.start("ai-review")
                (self.folder / "ask.md").write_text(CARD, encoding="utf-8")
                self.turn(report)
                self.run_ = self.engine.retry(self.run_, WORDS, to="build")
                self.assertEqual(self.run_.current["id"], "build")
                self.assertEqual(WORDS in self.swept(), swept)

    def test_a_drop_posts_no_reason(self):
        self.asked()
        self.engine.drop(self.run_, WORDS)
        self.assertNotIn(MARK, self.out())

    def test_the_operator_posts_no_word_of_its_answer(self):
        self.asked()
        self.run_ = operator.settle(self.engine, self.run_, {"answer": WORDS, "rule": f"The {MARK} stays.", "suggest": ""})
        self.assertIn("The Operator answered", self.out())
        self.assertIn(WORDS, self.tools.prompts[-1][1])
        self.assertNotIn(MARK, self.out())

    def test_the_log_keeps_it_for_you_and_gives_it_to_no_model(self):
        self.asked()
        self.run_ = self.engine.answer(self.run_, WORDS)
        self.assertIn(WORDS, answers.listing(self.engine.store))
        self.assertEqual(answers.settled(self.engine.store, self.run_), [])
        before = len(self.tools.asked)
        self.assertIsNone(operator.consult_proposals(self.engine, {}))
        self.assertEqual(len(self.tools.asked), before)

    def test_only_that_reviewer_has_it_in_a_later_prompt(self):
        self.asked("security")
        self.run_ = self.engine.answer(self.run_, WORDS)
        self.review(finding(summary=f"Security: {MARK}"), finding("(a.py:2) ", "blocking", "F2", summary="New"), verdict="CHANGES_NEEDED")
        self.assertEqual(self.run_.current["id"], "build")
        self.assertNotIn(MARK, self.tools.prompts[-1][1])
        self.turn("done")
        if self.run_.current["id"] == "ai-review":
            self.assertNotIn(MARK, self.tools.prompts[-1][1])
            self.turn("## Findings\n\nVERDICT: PASS\n")
        self.assertEqual(self.run_.current["id"], "security")
        self.assertIn(WORDS, self.tools.prompts[-1][1])

    def test_a_restart_keeps_it_for_that_reviewer(self):
        self.asked()
        self.run_ = self.engine.answer(self.run_, WORDS)
        self.run_ = self.engine.start("repo", "old-bug", self.repo, "main", self.run_.pipeline, self.engine.source_for(self.run_), commands=self.COMMANDS, restart=True)
        self.assertNotIn(MARK, self.tools.prompts[-1][1])
        self.turn("done")
        self.assertEqual(self.run_.current["id"], "ai-review")
        self.assertIn(WORDS, self.tools.prompts[-1][1])

    def test_an_answer_where_no_such_fault_is_raised_is_kept_for_all(self):
        self.asked(found="")
        self.run_ = self.engine.answer(self.run_, WORDS)
        self.assertIn(WORDS, self.kept())
        self.assertEqual(len(answers.settled(self.engine.store, self.run_)), 1)

    def test_a_later_step_keeps_its_own_answers_as_usual(self):
        self.asked()
        self.run_ = self.engine.accept(self.run_)
        self.turn("## Findings\n\nVERDICT: PASS\n")
        self.assertEqual(self.run_.current["id"], "pr-text")
        self.engine._stop_run(self.run_, "you stopped it", "rule")
        self.run_ = self.engine.retry(self.run_, "Name the export.")
        self.assertIn("Name the export.", self.kept())


if __name__ == "__main__":
    unittest.main()

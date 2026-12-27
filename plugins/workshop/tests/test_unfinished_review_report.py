"""A review report the review didn't finish never gets a round number: docs/reference/run-files.md."""

import isolation  # noqa: F401
import random
import unittest

import test_second_ai_review
from fakes import Case
from workshop.pipeline import expand, validate

HALF = "## Findings\n"
WHOLE = "## Findings\n\nVERDICT: PASS\n"


class Unfinished(Case):
    def reviewing(self):
        self.pipeline = validate(expand({"steps": ["build", "ai-review"]}, "x"))
        run = self.engine.start("repo", "DE-1", self.root, "main", self.pipeline, self.source)
        (self.kept() / "build.md").write_text("Done.\n", encoding="utf-8")
        self.tools.statuses[run.step_agent or run.agent] = "idle"
        run = self.engine.advance(run)
        self.assertEqual(run.current["id"], "ai-review", run.reason)
        return run

    def leaves(self, report):
        (self.kept() / "ai-review.md").write_text(report, encoding="utf-8")
        (self.kept() / "notes.json").write_text("[]", encoding="utf-8")

    def files(self, pattern):
        return {path.name: path.read_text(encoding="utf-8") for path in self.kept().glob(pattern)}

    def restart(self):
        return self.engine.start("repo", "DE-1", self.root, "main", self.pipeline, self.source, restart=True)

    def test_a_restart_sets_a_half_report_and_its_notes_aside(self):
        self.reviewing()
        self.leaves(HALF)
        self.restart()
        self.assertEqual(self.files("ai-review-*.md"), {})
        self.assertEqual(self.files("stale-*.ai-review.md"), {"stale-1.ai-review.md": HALF})
        self.assertEqual(self.files("stale-*.notes.json"), {"stale-1.notes.json": "[]"})

    def test_a_report_cut_inside_a_character_is_set_aside(self):
        self.reviewing()
        (self.kept() / "ai-review.md").write_bytes(b"## Findings\n\xe2")
        self.restart()
        self.assertEqual([path.name for path in self.kept().glob("stale-*.ai-review.md")], ["stale-1.ai-review.md"])

    def test_a_restart_numbers_a_finished_report(self):
        self.reviewing()
        self.leaves(WHOLE)
        self.restart()
        self.assertEqual((self.files("ai-review-*.md"), self.files("stale-*")), ({"ai-review-1.md": WHOLE}, {}))

    def test_a_message_ends_the_cut_off_mark(self):
        run = self.reviewing()
        self.leaves(HALF)
        run.cut_report, run.independent = "ai-review", True
        self.engine._new_turn(run, run.step_agent, "Go on.")
        self.leaves(WHOLE)
        self.engine._prompt_agent(run, run.current)
        self.assertEqual(self.files("ai-review-*.md"), {"ai-review-1.md": WHOLE})

    def test_only_a_finished_report_gets_a_round_number(self):
        """A rule that always holds, on reports made from a fixed seed."""
        dice, seen = random.Random(1395), set()
        lines = ("## Findings", "", "### F1 note: a name", "On `a.py:3`.", "VERDICT:", "VERDICT: LGTM", "Half a li")
        for case in range(120):
            way, cut, whole = dice.choice(("start", "restart", "message")), dice.random() < 0.3, dice.random() < 0.5
            body = [dice.choice(lines) for _ in range(dice.randint(0, 6))]
            if whole:
                body.append(f"VERDICT: {dice.choice(('PASS', 'CHANGES_NEEDED', 'NEEDS_YOU'))}")
            text = "\n".join(body) + "\n"
            with self.subTest(case=case, way=way, cut=cut, text=text):
                self.setUp()
                run = self.reviewing()
                self.leaves(text)
                run.cut_report = "ai-review" if cut else ""
                if way == "start":
                    self.engine._prompt_agent(run, run.current)
                elif way == "restart":
                    self.engine.save(run)
                    self.restart()
                else:
                    run.independent = True
                    self.engine._new_turn(run, run.step_agent, "Go on.")
                finished = whole and not cut
                self.assertEqual(list(self.files("ai-review-*.md").values()), [text] if finished else [])
                self.assertEqual(list(self.files("stale-*.ai-review.md").values()), [] if finished else [text])
                seen.add((way, finished))
        self.assertEqual(len(seen), 6)


class Messaged(test_second_ai_review.Review):
    def test_a_message_names_where_a_half_report_went(self):
        self.draft()
        self.tick()
        (run,) = self.reviews()
        run = self.report(run, HALF)
        folder = self.engine.store.files(run)
        self.assertEqual(list(folder.glob("second-ai-review-*.md")), [])
        self.assertEqual((folder / "stale-1.second-ai-review.md").read_text(encoding="utf-8"), HALF)
        self.assertIn(f"set your report aside as `{folder / 'stale-1.second-ai-review.md'}`", self.tools.prompts[-1][1])


if __name__ == "__main__":
    unittest.main()

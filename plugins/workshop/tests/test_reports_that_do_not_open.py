"""Each reader of the saved reports in a run folder passes over one that can't be opened, such as a link that leads nowhere."""

import isolation  # noqa: F401
import unittest

import test_design_note
import test_focus
import test_review_merged_pr
from fakes import Case, to_draft
from workshop import boardview, learn, scoring
from workshop.features import design_note

REPORT = f"## Findings\n\n{test_design_note.ONE}\nTried: a lock\n\nVERDICT: CHANGES_NEEDED\n"
KINDS = ("a dead link", "a link to itself", "a link into a locked folder", "a link to a folder", "a link to a file with no read rights", "a file with no read rights")


def plant(case, kind, path):
    """Puts one of these at the path, and gives what takes it away."""
    target = case.root / "elsewhere"
    if kind == "a dead link":
        path.symlink_to(target)
    elif kind == "a link to itself":
        path.symlink_to(path)
    elif kind == "a file with no read rights":
        path.write_text(REPORT)
        path.chmod(0)
    elif kind == "a link to a file with no read rights":
        target.write_text(REPORT)
        target.chmod(0)
        path.symlink_to(target)
    else:
        target.mkdir()
        path.symlink_to(target / "x" if "locked" in kind else target)
        target.chmod(0 if "locked" in kind else 0o700)

    def clear():
        path.unlink()
        if target.is_dir():
            target.chmod(0o700)
            target.rmdir()
        target.unlink(missing_ok=True)

    return clear


class Readers(Case):
    start, build, qa, review = (getattr(test_design_note.Rounds, name) for name in ("start", "build", "qa", "review"))

    def readers(self, run):
        """What each one makes of the run folder."""
        engine, folder, events = self.engine, self.kept(), self.engine.store.events(run)
        step = run.pipeline["steps"][run.index_of("ai-review")]
        report = folder / "ai-review.md"
        failed = [*events, {"at": "2099-01-01T00:00:00Z", "type": "step", "step": "qa", "verdict": "FAILED"}]
        began = [{"at": f"{year}-01-01T00:00:00Z", "type": "step", "step": step_id, "state": "running"} for year, step_id in ((2000, "tasks"), (2099, "build"))]
        delivery = scoring.Delivery("repo", "DE-1", "2000-01-01T00:00:00Z", {"at": "2099-01-01T00:00:00Z"}, [])
        rounds = learn._of_run(engine.store, run, failed, 0.0)
        return {
            "the rounds of the learn sweep": rounds,
            "the keys of the learn sweep": learn._keys(folder, run, failed, rounds, 0.0),
            "the design note": design_note._reports(engine, run, "ai-review"),
            "the scorer": scoring._reports(engine, run, "run", delivery),
            "the check of new findings": engine._drop_handled(run, step, report, REPORT, learn.findings(REPORT)),
            "what each round tried": engine._tried(run, step),
            "the step a file sits under": [str(boardview.running_at(folder, name, run, began, False)) for name in ("ai-review.md", "build.md")],
        }

    def test_each_reader_gives_what_it_gives_without_the_file(self):
        run = self.review(self.build(self.review(self.start())))
        for name in ("ai-review.md", "ai-review-1.md"):
            (self.kept() / name).write_text(REPORT)
        (self.kept() / "qa-1.md").write_text("tests/test_a.py:3: AssertionError\n")
        clean = self.readers(run)
        self.assertEqual([name for name, found in clean.items() if not found and name != "the check of new findings"], [])
        for kind in KINDS:
            for name in ("ai-review-9.md", "stale-9.ai-review.md", "qa-9.md", "build-9.md", "stale-9.build.md", "notes-9.json"):
                with self.subTest(kind, name=name):
                    clear = plant(self, kind, self.kept() / name)
                    try:
                        self.assertEqual(self.readers(run), clean)
                    finally:
                        clear()

    def test_a_restart_goes_on(self):
        self.review(self.start())
        for kind in KINDS:
            with self.subTest(kind):
                clear = plant(self, kind, self.kept() / "stale-9.ai-review.md")
                try:
                    run = self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, restart=True)
                    self.assertEqual(run.stands, "working", run.reason)
                finally:
                    clear()


class MergedPr(test_review_merged_pr.MergedPr):
    def test_a_review_with_no_verdict_reaches_the_person_once_its_pr_merges(self):
        for kind in KINDS:
            for name in ("second-ai-review-1.md", "stale-1.second-ai-review.md"):
                with self.subTest(kind, name=name):
                    self.doCleanups()
                    self.setUp()
                    run = self.begin()
                    self.addCleanup(plant(self, kind, self.engine.store.files(run) / name))
                    self.tools.statuses[run.step_agent] = "idle"
                    self.merged()
                    self.tick()
                    self.assert_no_verdict("No verdict, as")


class Focus(test_focus.World):
    def test_a_report_that_a_new_round_writes_over_is_said_to_have_nothing_to_read(self):
        for kind in KINDS:
            with self.subTest(kind):
                self.doCleanups()
                self.setUp()
                test_focus.reviewed(self, test_focus.report(6), "half written", step=test_focus.SECURITY)
                self.addCleanup(plant(self, kind, self.store.files(self.store.load("r", "1")) / "security-9.md"))
                self.assertIn("security-9.md has no findings to read", " ".join(str(line) for line in self.lines()))


if __name__ == "__main__":
    unittest.main()

"""A saved report that can't be opened, such as a link that leads nowhere, still counts as there for each reader of the run folder."""

import isolation  # noqa: F401
import os
import unittest

import test_design_note
import test_engine_reviews
import test_focus
import test_review_merged_pr
from fakes import Case, to_draft
from workshop import boardview, learn, scoring
from workshop.features import design_note

REPORT = f"## Findings\n\n{test_design_note.ONE}\nTried: a lock\n\nVERDICT: CHANGES_NEEDED\n"
KINDS = ("a dead link", "a link to itself", "a link into a locked folder", "a link to a folder", "a link to a file with no read rights", "a file with no read rights", "a folder")
SHUT = "[Workshop can't open this report.]"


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
    elif kind == "a folder":
        path.mkdir()
    else:
        target.mkdir()
        path.symlink_to(target / "x" if "locked" in kind else target)
        target.chmod(0 if "locked" in kind else 0o700)

    def clear():
        if kind == "a folder":
            path.rmdir()
        else:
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
        failed = [*events, {"at": "2099-01-01T00:00:00Z", "type": "step", "step": "qa", "verdict": "FAILED"}]
        began = [{"at": f"{year}-01-01T00:00:00Z", "type": "step", "step": step_id, "state": "running"} for year, step_id in ((2000, "tasks"), (2010, "build"))]
        delivery = scoring.Delivery("repo", "DE-1", "2000-01-01T00:00:00Z", {"at": "2099-01-01T00:00:00Z"}, [])
        rounds = learn._of_run(engine.store, run, failed, 0.0)
        return {
            "the rounds of the learn sweep": rounds,
            "the keys of the learn sweep": learn._keys(folder, run, failed, rounds, 0.0),
            "the design note": design_note._reports(engine, run, "ai-review"),
            "the scorer": scoring._reports(engine, run, "run", delivery),
            "what each round tried": engine._tried(run, run.pipeline["steps"][run.index_of("ai-review")]),
            "the step a file sits under": {name: run.pipeline["steps"][boardview.running_at(folder, name, run, began, False)]["id"] for name in ("ai-review.md", "build.md")},
        }

    def test_each_reader_knows_that_the_file_is_there(self):
        run = self.review(self.build(self.review(self.start())))
        for name in ("ai-review.md", "ai-review-1.md"):
            (self.kept() / name).write_text(REPORT)
        (self.kept() / "qa-1.md").write_text("tests/test_a.py:3: AssertionError\n")
        for path in self.kept().iterdir():
            os.utime(path, (1_000_000_000, 1_000_000_000))  # in 2001, so what is planted is the newest
        clean = self.readers(run)
        self.assertEqual([name for name, found in clean.items() if not found], [])
        for kind in KINDS:
            for name in ("ai-review-9.md", "stale-9.ai-review.md", "qa-9.md", "build-9.md", "stale-9.build.md", "notes-9.json"):
                with self.subTest(kind, name=name):
                    path, of = self.kept() / name, boardview.latest_name(name)
                    want = dict(clean)
                    if of == "ai-review.md":
                        want["the design note"] = [*clean["the design note"], path]
                    if of in ("ai-review.md", "build.md"):
                        want["the step a file sits under"] = clean["the step a file sits under"] | {of: "build"}
                    if of == "qa.md":  # an older output isn't the one that failed last
                        want["the rounds of the learn sweep"] = [one for one in clean["the rounds of the learn sweep"] if not one.name.endswith("qa failed")]
                        want["the keys of the learn sweep"] = {key: at for key, at in clean["the keys of the learn sweep"].items() if not key.startswith("qa:")}
                        self.assertNotEqual(want["the keys of the learn sweep"], clean["the keys of the learn sweep"])
                    clear = plant(self, kind, path)
                    try:
                        found = self.readers(run)
                    finally:
                        clear()
                    scored = found.pop("the scorer")
                    if of.endswith(".md"):
                        self.assertIn(f"### {of}\n\n{SHUT}", scored)
                        self.assertEqual(scored.count(SHUT), 1)
                    else:
                        self.assertEqual(scored, want["the scorer"])
                    del want["the scorer"]
                    self.assertEqual(found, want)

    def test_a_restart_goes_on(self):
        self.review(self.start())
        for kind in KINDS:
            with self.subTest(kind):
                clear = plant(self, kind, self.kept() / "stale-9.ai-review.md")
                try:
                    run = self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, restart=True)
                    self.assertEqual(run.stands, "working", run.reason)
                    self.assertEqual(design_note._reports(self.engine, run, "ai-review"), [])
                finally:
                    clear()


class NewFindings(unittest.TestCase):
    """The check that can drop a new finding, where an earlier report can't be opened."""

    BLOCKING, DROP = test_engine_reviews.ReviewKinds.BLOCKING, test_engine_reviews.ReviewKinds.DROP
    setUp, files, built, reviewed, checked, needs_you, events = (getattr(test_engine_reviews.ReviewKinds, name) for name in ("setUp", "files", "built", "reviewed", "checked", "needs_you", "events"))

    def swap(self, kind):
        earlier = self.files() / "ai-review-1.md"
        earlier.unlink()
        self.addCleanup(plant(self, kind, earlier))
        self.tools.replies = [self.DROP]

    def assert_kept(self, asked):
        self.assertEqual((self.run.current["id"], len(self.tools.asked)), ("build", asked), self.run.reason)
        self.assertNotIn("Checked and dropped", (self.files() / "ai-review.md").read_text())
        self.assertEqual([e["reason"] for e in self.events("check_failed")], ["finding check: ai-review-1.md can't be opened, so every finding stays"])

    def test_one_that_the_checker_kept_before_is_not_dropped(self):
        for kind in KINDS:
            with self.subTest(kind):
                self.setUp()
                self.checked("F1 | KEEP | real")
                self.built()
                self.swap(kind)
                self.reviewed("CHANGES_NEEDED", self.BLOCKING)
                self.assert_kept(asked=1)

    def test_one_that_a_person_agreed_to_is_not_dropped(self):
        for kind in KINDS:
            with self.subTest(kind):
                self.setUp()
                self.needs_you()
                self.run = self.engine.retry(self.run, "Agreed")
                self.swap(kind)
                self.reviewed("CHANGES_NEEDED", "## Findings\n\n### F1 blocking: This wants a redesign\n")
                self.assert_kept(asked=0)


class MergedPr(test_review_merged_pr.MergedPr):
    def test_a_review_with_no_verdict_reaches_the_person_once_its_pr_merges(self):
        for kind in KINDS:
            for name in ("second-ai-review.md", "second-ai-review-1.md", "stale-1.second-ai-review.md"):
                with self.subTest(kind, name=name):
                    self.doCleanups()
                    self.setUp()
                    run = self.begin()
                    path = self.engine.store.files(run) / name
                    self.addCleanup(plant(self, kind, path))
                    self.tools.statuses[run.step_agent] = "idle"
                    self.merged()
                    self.tick()
                    self.tick()  # the first can stop the run on the read, before it hears of the merge
                    self.assertIn("No verdict, as", self.review().reason)
                    if name == "second-ai-review.md":  # the card reads this one again, and says why it can't
                        self.assert_no_verdict("")
                    else:
                        self.assert_no_verdict("workshop set it aside")

    def test_a_review_begun_again_over_an_old_one_ends_once_its_pr_merges(self):
        for kind in (*KINDS, "a link that opens", "a link whose target goes after the restart"):
            for name in ("second-ai-review.md", "stale-1.second-ai-review.md"):
                with self.subTest(kind, name=name):
                    self.doCleanups()
                    self.setUp()
                    run = self.begin()
                    path, target = self.engine.store.files(run) / name, self.root / "soon gone"
                    if kind in KINDS:
                        self.addCleanup(plant(self, kind, path))
                    else:
                        target.write_text(REPORT)
                        os.utime(target, (1_000_000_000, 1_000_000_000))
                        path.symlink_to(target)
                    self.engine._stop_run(run, "stopped", "broken")
                    self.engine.throttle.held = "the usage limit is close"
                    delivery = self.delivery()
                    delivery.reviewed_by = ""
                    self.engine.save(delivery)
                    run = self.begin()
                    self.assertEqual((run.stands, run.phase, os.path.lexists(path)), ("working", "", True), run.reason)
                    if "goes" in kind:
                        target.unlink()
                    self.merged()
                    self.tick()
                    failed = [event["reason"] for event in self.engine.store.events(run) if event["type"] == "check_failed"]
                    self.assertNotEqual(self.review().stands, "working", failed)
                    self.assertEqual(self.cards(), [])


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

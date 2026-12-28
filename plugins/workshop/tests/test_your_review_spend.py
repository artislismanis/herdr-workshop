"""Each message is in the figures once, whoever bills it first: your-review and the steps of every run in one worktree."""

import isolation  # noqa: F401
import json
import random
import sys
import unittest
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case, to_draft  # noqa: E402

from workshop import cost, transcripts  # noqa: E402
from workshop.store import Run  # noqa: E402

URL = "https://github.com/o/r/pull/7"
STEP = {"id": "ci", "kind": "agent"}


class Shared(Case):
    def setUp(self):
        super().setUp()
        self.folder = self.root / "transcripts"
        self.folder.mkdir()
        patched = mock.patch.object(transcripts, "transcripts", lambda work: self.folder)
        patched.start()
        self.addCleanup(patched.stop)
        self.tools.spent = lambda work, since, until, *billed: cost.spent(work, since, until, **({"billed": billed[0]} if billed else {}))
        self.delivery = self.run_of("7", stands="finished", handed_at=1000.0)

    def run_of(self, key, **fields):
        (self.root / "delivered").mkdir(exist_ok=True)
        run = Run(repo="r", key=key, repo_path=str(self.root), base="main", pipeline=to_draft(), worktree=str(self.root / "delivered"), branch="workshop/7", pane="p1", pr=URL, **fields)
        self.engine.store.save(run)
        return run

    def says(self, session, ident, at):
        stamp = datetime.fromtimestamp(at, UTC).isoformat()
        line = {"type": "assistant", "timestamp": stamp, "message": {"id": ident, "model": "claude-sonnet-5-5", "usage": {"input_tokens": 10, "output_tokens": 1}}}
        with (self.folder / f"{session}.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps(line) + "\n")

    def step(self, run, since, until):
        run.started_at, self.now = since, until
        self.engine._log_spent(run, STEP)

    def your_review(self, until, since=1000.0):
        self.delivery.handed_at, self.now = since, until
        self.engine._cost_your_review(self.delivery)

    def rounds(self, step=""):
        return [e for e in self.engine.store.history() if e["type"] == "spent" and step in ("", e["step"])]

    def counted(self):
        return Counter(i for e in self.rounds() for i in e["ids"])


class YourReview(Shared):
    def test_a_review_and_a_finished_ci_fix_count_each_message_once(self):
        self.says("talk", "talk1", 1100)
        self.says("fix", "fix1", 1200)
        self.step(self.run_of("ci-7", fixing=True), 1150, 1300)
        self.your_review(1400)
        self.assertEqual(sum(e["turns"] for e in self.rounds()), 2)
        self.assertEqual(self.counted(), Counter(["talk1", "fix1"]))
        self.assertEqual([e["ids"] for e in self.rounds("your-review")], [["talk1"]])

    def test_a_fix_billed_after_your_review_gets_the_same_total(self):
        self.says("talk", "talk1", 1100)
        self.says("fix", "fix1", 1200)
        fix = self.run_of("ci-7", fixing=True)
        self.your_review(1250)
        self.says("fix", "fix2", 1260)
        self.step(fix, 1150, 1300)
        self.assertEqual(self.counted(), Counter(["talk1", "fix1", "fix2"]))
        self.assertEqual(sum(e["tokens_in"] for e in self.rounds()), 30)

    def test_a_merge_that_ends_a_fix_keeps_its_messages_once(self):
        self.says("talk", "talk1", 1100)
        self.says("fix", "fix1", 1200)
        self.run_of("ci-7", fixing=True, started_at=1150.0)
        self.tools.pr = {"state": "MERGED", "isDraft": False, "headRefOid": "one", "reviewDecision": "", "baseRefName": "main", "body": "", "mergeCommit": {"oid": "m"}, "mergedBy": {"login": "me"}}
        self.now = 1400.0
        self.engine.land(self.engine.store.load("r", "7"))
        self.assertTrue(self.engine.store.load("r", "ci-7").over)
        self.assertEqual(self.counted(), Counter(["talk1", "fix1"]))

    def test_a_step_from_before_the_hand_over_stays_out(self):
        self.says("build", "build1", 900)
        self.step(self.delivery, 800, 950)
        self.says("talk", "talk1", 1100)
        self.your_review(1400)
        self.assertEqual([e["ids"] for e in self.rounds("your-review")], [["talk1"]])

    def test_it_keeps_its_window_and_minutes(self):
        self.says("talk", "early", 999)
        self.says("talk", "talk1", 1100)
        self.says("talk", "late", 1700)
        self.your_review(1600)
        (found,) = self.rounds("your-review")
        self.assertEqual((found["ids"], found["minutes"]), (["talk1"], 10.0))

    def test_its_session_and_peak_come_from_what_it_keeps(self):
        for n in range(3):
            self.says("fix", f"fix{n}", 1200 + n)
        self.says("talk", "talk1", 1100)
        self.step(self.run_of("ci-7", fixing=True), 1150, 1300)
        self.your_review(1400)
        (found,) = self.rounds("your-review")
        self.assertEqual((found["session_id"], found["turns"], found["peak_context"], found["setup_tokens"]), ("talk", 1, 10, 10))


class Properties(Shared):
    """Random messages and billing windows from fixed seeds."""

    def begin(self, seed):
        (self.engine.store.root / "events.jsonl").unlink(missing_ok=True)
        for path in self.folder.glob("*.jsonl"):
            path.unlink()
        return random.Random(seed)

    def test_no_message_is_in_two_spent_events(self):
        fix, other = self.run_of("ci-7", fixing=True), self.run_of("conflict-7", fixing=True)
        for seed in range(50):
            pick = self.begin(seed)
            sent = {f"m{seed}-{n}": pick.uniform(1000, 2000) for n in range(pick.randint(1, 20))}
            for ident, at in sent.items():
                self.says(pick.choice("abc"), ident, at)
            windows = [sorted(pick.uniform(1000, 2000) for _ in range(2)) for _ in range(pick.randint(0, 5))]
            bills = [lambda since=since, until=until, run=pick.choice([fix, other, self.delivery]): self.step(run, since, until) for since, until in windows]
            bills.append(lambda: self.your_review(2000))
            pick.shuffle(bills)
            for bill in bills:
                bill()
            with self.subTest(seed=seed):
                self.assertEqual(self.counted(), Counter(sent.keys()))

    def test_adding_up_your_review_again_logs_nothing_new(self):
        for seed in range(50):
            pick = self.begin(seed)
            for n in range(pick.randint(1, 20)):
                self.says(pick.choice("abc"), f"m{seed}-{n}", pick.uniform(1000, 2000))
            self.your_review(2000)
            first = self.rounds()
            self.your_review(2000)
            with self.subTest(seed=seed):
                self.assertEqual((len(first), self.rounds()), (1, first))


if __name__ == "__main__":
    unittest.main()

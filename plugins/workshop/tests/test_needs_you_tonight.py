"""What waits on the person now and before the morning, through the command line: features/tonight.md."""

import isolation  # noqa: F401
import contextlib
import io
import json
import os
import random
import re
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import __main__ as cli  # noqa: E402
from workshop import followups, settle  # noqa: E402
from workshop.backlog import poll  # noqa: E402
from workshop.engine_base import MERGED_PRS  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.sources import Item  # noqa: E402
from workshop.store import SNAPSHOT, Run, Store  # noqa: E402

PR = "https://github.com/o/r/pull/9"
CONFIG = """[operator]
act = ["merge-finished", "merge"]
[repos.r]
path = "/"
source = "github"
[repos.r.without_me]
merge = ["S-low"]
"""
FOLLOW_UP = {"number": 1, "state": "waiting", "repo": "r", "key": "1", "title": "Tidy up", "problem": "It is untidy.", "fix": "Tidy it."}
HOLDS_NOTHING = re.compile(r"(?m)^workshop: (No run `[^`\n]+`, so nothing holds it|Its `Holds up:` line holds no run)\. Name each run as `<repo>/<key>`\.\n")


class Tonight(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = Path(tmp.name) / "config.toml"
        self.config.write_text(CONFIG, encoding="utf-8")
        env = mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(self.config), "XDG_STATE_HOME": tmp.name, "CLAUDECODE": "1"})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("WORKSHOP_VIA", None)
        self.store = Store(cli.state_root())

    def save(self, key="1", pipeline="delivery", at="", cell="S-low", **fields):
        """A run at the step `at`, started from a work item with the size and risk of `cell`."""
        steps = load(pipeline, Path("/"), "r")
        run = Run("r", key, "/x", "main", steps, cell=cell, **{"stands": "working"} | fields)
        run.step = run.index_of(at) if at else 0
        self.store.save(run)
        size, risk = cell.split("-")
        self.store.event(run, "profiled", cell=cell, size=size, sized_by="label", risk=risk, rated_by="label", decided="workshop", floor="")
        if run.stands in ("stop", "wait"):
            self.store.event(run, run.stands, reason=run.reason)
        return run

    def board(self, *queue, prs=()):
        self.store.write(SNAPSHOT, {"repos": {"r": {"items": [{"title": "T", "url": "", "column": "queued"} | item for item in queue]}}, "prs": {"items": list(prs)}})

    def merge(self, **fields):
        return {"repo": "r", "number": 9, "title": "A change", "url": PR, "head": "abc1234", "mine": True, "move": "you", "state": "approved", "checks": "SUCCESS", "updated": "2026-11-01T10:00:00Z", **fields}

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        self.assertEqual((code, HOLDS_NOTHING.sub("", err.getvalue()) if argv[0] == "ask" else err.getvalue()), (0, ""))
        return out.getvalue()

    def tonight(self):
        return json.loads(self.run_main("needs-you", "--tonight", "--json"))

    def ageless(self):
        """The text without the age of each decision, which goes up by itself."""
        return "\n".join(line for line in self.run_main("needs-you", "--tonight").splitlines() if not line.startswith("     Age: "))

    def ahead(self):
        return {one["ref"]: one["steps"] for one in self.tonight()["ahead"]}

    def test_a_waiting_gate_is_a_decision_with_its_number(self):
        self.save("1", "gated", "approve", stands="wait", reason="Accept the plan?")
        found = self.tonight()["decisions"]
        self.assertEqual([(one["kind"], one["ref"]) for one in found], [("gate", "r/1")])
        self.assertEqual(found, [one | {"prs": []} for one in json.loads(self.run_main("needs-you", "--json"))["decisions"]])
        text = self.run_main("needs-you", "--tonight")
        self.assertIn(f"  {found[0]['number']}. ", text)
        self.assertIn("r/1", text.split())

    def test_a_question_a_talk_a_stop_and_a_draft_are_listed(self):
        self.save("1", at="build", stands="stop", reason="The build failed.")
        self.save("prep-2", "medium", your_turn=True, preparing=True)
        self.save("3", stands="finished", pr=PR)
        card = Path(self.config.parent) / "card.md"
        card.write_text("Ask: Which table?\nWhy now: Two could hold it.\nOption 1: The old one.\nOption 2: A new one.\nRecommendation: 2, it is apart.\nHolds up: r/1 waits.\n", encoding="utf-8")
        self.run_main("ask", str(card))
        self.assertEqual(sorted(one["kind"] for one in self.tonight()["decisions"]), ["draft", "lead", "stop", "talk"])

    def test_a_waiting_merge_has_its_full_link_in_the_text(self):
        self.board(prs=[self.merge()])
        self.assertEqual([(one["kind"], one["ref"]) for one in self.tonight()["decisions"]], [("merge", PR)])
        self.assertIn(PR, self.run_main("needs-you", "--tonight").split())

    def test_a_follow_up_draft_is_left_out(self):
        self.store.write(followups.STATE, {"drafts": [FOLLOW_UP]})
        self.assertNotIn("Tidy up", self.run_main("needs-you"))
        self.assertEqual(self.tonight(), {"decisions": [], "ahead": []})
        self.assertEqual(self.run_main("needs-you", "--tonight"), "Nothing waits on you tonight that workshop can see.\n")

    def test_a_live_run_names_the_steps_ahead_and_not_those_behind(self):
        self.save("1", "gated")
        self.save("2", "gated", "build")
        self.save("3", "gated", "approve", stands="wait", reason="Accept the plan?", cell="S-high")
        self.save("4", "analysis")
        self.assertEqual(self.ahead(), {"r/1": ["approve"], "r/3": ["merge"], "r/4": ["approve"]})
        self.assertIn("  r/1: approve\n", self.run_main("needs-you", "--tonight"))

    def test_a_merge_counts_only_where_the_tick_may_not_make_it(self):
        self.save("1")
        self.save("2", cell="S-medium")
        self.save("3", merge_after="the export has run")
        self.save("4", cell="S-medium", merged_by="someone")
        self.assertEqual(self.ahead(), {"r/2": ["merge"], "r/3": ["merge"]})
        self.config.write_text(CONFIG.replace('"merge-finished", ', ""), encoding="utf-8")
        self.assertEqual(self.ahead(), {"r/1": ["merge"], "r/2": ["merge"], "r/3": ["merge"]})

    def test_a_merge_ahead_has_the_link_of_a_pr_that_is_open(self):
        self.save("1", at="ci", cell="S-high", pr=PR)
        self.assertEqual(self.tonight()["ahead"], [{"ref": "r/1", "title": "", "link": "", "steps": ["merge"], "may": [], "pr": PR}])
        self.assertIn(PR, self.run_main("needs-you", "--tonight").split())

    def test_a_pr_that_has_ended_has_no_step_to_come_on_it(self):
        """The rule: however the run stands and whichever file says so. A stop midway goes only with a merge, and a delivery keeps its own."""
        self.save("1", "gated", cell="S-high", pr=PR)
        self.save("2", at="ci", cell="S-high", pr=PR)
        self.save("pr-9", "review", reviewing=True, pr=PR)
        self.save("reply-9", "reply", replying=True, pr=PR)
        self.save("ci-9", "fix-ci", fixing=True, pr=PR)
        self.assertEqual(self.ahead(), {"r/1": ["approve", "merge"], "r/2": ["merge"], "r/pr-9": ["post-review"], "r/reply-9": ["approve", "post-replies"], "r/ci-9": ["push"]})
        self.board(prs=[self.merge(move="done", state="merged")])
        self.assertEqual(self.ahead(), {"r/1": ["approve"]})
        self.board(prs=[self.merge(move="done", state="closed")])
        self.assertEqual(self.ahead(), {"r/1": ["approve", "merge"], "r/reply-9": ["approve"], "r/ci-9": ["push"]})
        self.store.write(MERGED_PRS, {PR: "abc1234"})  # the saved look at GitHub lags behind
        self.assertEqual(self.ahead(), {"r/1": ["approve"]})
        self.board()
        self.store.write(MERGED_PRS, {PR: "abc1234"})
        self.assertEqual(self.ahead(), {"r/1": ["approve"]})
        self.store.write(MERGED_PRS, {})
        self.save("3", stands="finished", pr=PR, merged_by="someone")
        self.assertEqual(self.ahead(), {"r/1": ["approve"]})

    def test_a_merged_pr_ends_its_steps_and_a_closed_one_only_with_no_new_pr_to_come(self):
        """The rule, for each kind of run, with the step that opens a PR ahead at `build` and done at `ci`. A push waits midway, so a closed PR never ends it."""
        kinds = {"merge": {}, "post-replies": {"replying": True}, "push": {"fixing": True}, "post-review": {"reviewing": True}}
        table = {
            ("open", "build"): ["merge", "post-replies", "push", "post-review"],
            ("open", "ci"): ["merge", "post-replies", "push", "post-review"],
            ("closed", "build"): ["merge", "post-replies", "push", "post-review"],
            ("closed", "ci"): ["push"],
            ("merged", "build"): [],
            ("merged", "ci"): [],
        }
        for (state, at), listed in table.items():
            self.board(prs=[self.merge(move="done", state=state)])
            for step, kind in kinds.items():
                with self.subTest(state=state, at=at, step=step):
                    self.save("1", at=at, cell="S-high", pr=PR, **kind)
                    link = "" if (state, step) == ("closed", "merge") else PR
                    self.assertEqual([(one["steps"], one["pr"]) for one in self.tonight()["ahead"]], [([step], link)] if step in listed else [])

    def test_a_run_the_person_settled_has_no_step_ahead(self):
        self.save("1", at="ci", cell="S-high", stands="stop", reason="CI is red.")
        self.assertEqual(self.ahead(), {"r/1": ["merge"]})
        settle.keep_settled(self.store, {"r/1": time.time() + 60})
        self.assertEqual(self.ahead(), {})

    def test_a_talk_a_review_and_replies_count_and_a_second_review_does_not(self):
        self.save("prep-1", "large", preparing=True, until=1)
        self.save("pr-9", "review", reviewing=True, pr=PR)
        self.save("reply-9", "reply", replying=True, pr=PR)
        self.save("rev-9", "second-ai-review", reviewing=True, independent=True, pr=PR)
        self.assertEqual(self.ahead(), {"r/prep-1": ["interview-work-item-requirements"], "r/pr-9": ["post-review"], "r/reply-9": ["approve", "post-replies"]})

    def test_a_step_that_only_happens_in_some_cases_is_marked(self):
        self.save("reply-9", "reply", replying=True, pr=PR)
        self.save("sweep-docs-1", "sweep-docs", sweeping="docs")
        self.save("ci-9", "fix-ci", fixing=True, pr=PR)
        self.assertEqual({one["ref"]: one["may"] for one in self.tonight()["ahead"]}, {"r/reply-9": ["approve"], "r/sweep-docs-1": ["decide"], "r/ci-9": ["push"]})
        self.assertIn("  r/reply-9: approve (may), post-replies\n", self.run_main("needs-you", "--tonight"))

    def test_a_queued_work_item_is_read_from_the_pipeline_it_would_start_with(self):
        self.board(
            {"key": "1", "size": "S", "risk": "low"},
            {"key": "2", "size": "L", "risk": "high"},
            {"key": "3", "size": "S", "risk": "medium"},
            {"key": "4", "size": "S", "risk": "low", "analysis": True},
            {"key": "5", "size": "L", "risk": "high", "column": "designed"},
            {"key": "6", "size": "L"},
            {"key": "7", "size": "L", "risk": "high"},
        )
        self.save("7", stands="finished", left_as="dropped")
        self.assertEqual(self.ahead(), {"r/2": ["approve", "merge"], "r/3": ["merge"], "r/4": ["approve"]})

    def test_a_queued_work_item_takes_the_size_and_risk_chosen_at_prepare(self):
        self.board({"key": "1", "size": "S", "risk": "low"})
        self.store.note("r", "prep-1", "sized", size="L", by="you", suggested="")
        self.store.note("r", "prep-1", "rated", risk="high", by="you", suggested="")
        self.assertEqual(self.ahead(), {"r/1": ["approve", "merge"]})

    def test_one_that_cannot_start_is_named_and_the_rest_are_listed(self):
        self.config.write_text(CONFIG + '[repos.r.profiles.S-low]\npipeline = "gone"\n', encoding="utf-8")
        self.board({"key": "1", "size": "S", "risk": "low"}, {"key": "2", "size": "S", "risk": "medium"})
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(cli.main(["needs-you", "--tonight", "--json"]), 0)
        self.assertEqual([one["ref"] for one in json.loads(out.getvalue())["ahead"]], ["r/2"])
        self.assertIn("r/1: can't tell what will wait", err.getvalue())

    def test_the_backlog_saves_the_analysis_label(self):
        items = [Item("1", "T", ["analysis"], True), Item("2", "T", ["report"], True)]
        for labels, marked in ({}, ["1"]), ({"analysis": "report"}, ["2"]):
            with mock.patch("workshop.backlog.make_source", return_value=mock.Mock(backlog=lambda: items)), mock.patch("workshop.backlog.fetch", return_value=[]):
                found = poll({"repos": {"r": {}}, "backlog": labels}, self.store)["repos"]["r"]["items"]
            self.assertEqual([item["key"] for item in found if item.get("analysis")], marked)

    def test_the_principal_is_told_to_bring_it_each_evening(self):
        told = (Path(__file__).resolve().parents[1] / "principal-chat.md").read_text(encoding="utf-8")
        self.assertIn("`workshop needs-you --tonight`", told.partition("## Each evening")[2].partition("\n## ")[0])

    def test_any_list_is_the_same_the_second_time_and_changes_no_run(self):
        """The rule: with nothing changed, the same entries with the same numbers, as text, as JSON and in the plain list."""
        draw = random.Random(1347)
        for case in range(40):
            with self.subTest(case=case):
                shutil.rmtree(self.store.root, ignore_errors=True)
                self.store = Store(cli.state_root())
                self.scatter(draw)
                files = {path: path.read_bytes() for path in self.store.root.glob("runs/*.json")}
                log = self.store.history()
                plain = json.loads(self.run_main("needs-you", "--json"))["decisions"] if draw.random() < 0.5 else None
                first, text = self.tonight(), self.ageless()
                self.assertEqual(self.tonight(), first)
                self.assertEqual(self.ageless(), text)
                plain = plain or json.loads(self.run_main("needs-you", "--json"))["decisions"]
                self.assertEqual(plain, [{field: value for field, value in one.items() if field != "prs"} for one in first["decisions"]])
                for one in first["decisions"]:
                    self.assertIn(f"  {one['number']}. {one['ask']}", text)
                for one in first["ahead"]:
                    self.assertIn(f"  {one['ref']}: ", text)
                self.assertEqual({path: path.read_bytes() for path in self.store.root.glob("runs/*.json")}, files)
                self.assertEqual(self.store.history(), log)

    def scatter(self, draw):
        cells = [f"{size}-{risk}" for size in "SML" for risk in ("low", "medium", "high")]
        for key in range(draw.randint(0, 5)):
            pipeline = draw.choice(["delivery", "gated", "analysis"])
            stands = draw.choice(["working", "stop", "wait", "finished"])
            at = "approve" if stands == "wait" and pipeline != "delivery" else "tasks"
            self.save(str(key), pipeline, at, draw.choice(cells), stands=stands, reason="It stopped." if stands in ("stop", "wait") else "", pr=draw.choice(["", f"https://github.com/o/r/pull/{key}"]))
        queue = [{"key": str(key)} | {name: value for name, value in zip(("size", "risk"), draw.choice(cells).split("-")) if draw.random() < 0.8} for key in range(3, 3 + draw.randint(0, 5))]
        self.board(*queue, prs=[self.merge()] if draw.random() < 0.5 else [])
        if draw.random() < 0.5:
            self.store.write(followups.STATE, {"drafts": [FOLLOW_UP]})


if __name__ == "__main__":
    unittest.main()

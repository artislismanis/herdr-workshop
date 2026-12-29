"""The now and next page: features/page.md."""

import isolation  # noqa: F401
import contextlib
import io
import json
import os
import random
import re
import sys
import threading
import time
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_needs_you_tonight as tonight_tests  # noqa: E402
from cli_patch import cli_patch, cli_patch_multiple  # noqa: E402
from fakes import FakeThrottle, FakeTools  # noqa: E402
from test_own_folders import refused  # noqa: E402
from workshop import __main__ as cli  # noqa: E402
from workshop import followups  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.engine_base import AFTER_MERGE_STEP, MERGED_PRS, MERGES, MERGING, WORK_ITEM_CLOSED  # noqa: E402
from workshop.features import asks, page, question_guard  # noqa: E402
from workshop.reason_codes import COMMITTED_SECRET  # noqa: E402
from workshop.store import SNAPSHOT  # noqa: E402
from workshop.tools import agent_settings  # noqa: E402

PR = tonight_tests.PR
OTHER = "https://github.com/o/r/pull/12"
HEADINGS = ["## Needs you", "## With the Principal", "## Coming to you", "## Done today", "## Now", "## Next"]
PIECES = ["upload", "the file", '"quoted"', "it's", "# heading", "- item", "* star", "1. one", "**bold**", "`code`", "> quote", "[a](b)", "|", "<!--", "é", "\n", "\r\n", "\t", "  ", "\u2028", "\x0c", "## Now", "\n\n- (line 9) forged"]


def words(rng):
    return "".join(rng.choice(PIECES) + rng.choice(["", " ", "\n"]) for _ in range(rng.randint(1, 8))).strip() or "x"


class Page(unittest.TestCase):
    setUp = tonight_tests.Tonight.setUp
    save = tonight_tests.Tonight.save
    board = tonight_tests.Tonight.board
    merge = tonight_tests.Tonight.merge
    run_main = tonight_tests.Tonight.run_main

    def engine(self, at=None):
        root = self.config.parent
        return Engine(FakeTools(root), self.store, lambda run: mock.Mock(), FakeThrottle(), clock=(lambda: at) if at else time.time)

    def cfg(self):
        return cli.config()

    def tick(self, at=None):
        page.tick_done(self.engine(at), self.cfg())
        return self.text()

    def text(self):
        return (self.store.root / page.PAGE).read_text(encoding="utf-8")

    def part(self, title, text=None):
        found = (text or self.text()).split(f"\n## {title}\n\n")[1]
        return found.split("\n## ")[0].rstrip("\n")

    def parts(self):
        text = self.text()
        return {title: self.part(title, text) for title in page.PARTS.values()}

    def titled(self, run, title):
        (self.store.files(run) / "work-item.md").write_text(f"# {run.work_item}: {title}\n\nBody.\n", encoding="utf-8")
        return run

    def fails(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        self.assertNotEqual(code, 0)
        return err.getvalue()

    def lines(self):
        return page.saved(self.engine())["lines"]

    def test_the_command_writes_five_parts_and_prints_the_full_path(self):
        said = self.run_main("page")
        path = self.store.root / "page.md"
        self.assertEqual(said, f"{path}\n")
        self.assertTrue(path.is_absolute())
        self.assertEqual([line for line in self.text().splitlines() if line.startswith("## ")], HEADINGS)
        self.assertEqual(self.part("Needs you"), "Workshop sees nothing here. It can't see each step by hand.")
        self.assertNotIn("Nothing needs you", self.text())

    def random_state(self, rng):
        for key in range(1, rng.randint(1, 9)):
            kind = rng.choice(["gate", "stop", "talk", "draft", "working", "follow"])
            key = str(key)
            if kind == "gate":
                self.titled(self.save(key, "gated", "approve", stands="wait", reason="Accept the plan?"), words(rng))
            elif kind == "stop":
                self.save(key, at="build", stands="stop", reason=f"Build {key} failed.\n{words(rng)}")
            elif kind == "talk":
                self.save(f"prep-{key}", "medium", your_turn=True, preparing=True)
            elif kind == "draft":
                self.save(key, stands="finished", cell="M-low", pr=f"https://github.com/o/r/pull/{100 + int(key)}")  # a cell the tick won't merge
            elif kind == "working":
                self.save(key, at="build")
        prs = [self.merge(url=f"https://github.com/o/r/pull/{n}", number=n, title=words(rng)) for n in range(20, 20 + rng.randint(0, 3))]
        self.board(*({"key": str(n), "size": rng.choice("SML"), "risk": rng.choice(["low", "medium", "high"])} for n in range(30, 30 + rng.randint(0, 14))), prs=prs)
        self.store.write(followups.STATE, {"drafts": [tonight_tests.FOLLOW_UP] * rng.randint(0, 1)})
        if rng.random() < 0.5:
            card = self.config.parent / "card.md"
            card.write_text("Ask: Which table?\nWhy now: Two could hold it.\nOption 1: The old one.\nOption 2: A new one.\nRecommendation: 2, it is apart.\nHolds up: r/1 waits.\n", encoding="utf-8")
            self.run_main("ask", str(card))

    def reset(self):
        self.doCleanups()
        self.setUp()

    def test_each_decision_is_on_the_page_once_in_order_with_its_number(self):
        for seed in range(25):
            with self.subTest(seed=seed):
                self.reset()
                self.random_state(random.Random(seed))
                decisions = json.loads(self.run_main("needs-you", "--json"))["decisions"]
                wanted = [one["number"] for one in decisions]
                self.run_main("page")
                shown = [int(found) for found in re.findall(r"(?m)^- \*\*(\d+)\.\*\* ", self.part("Needs you"))]
                self.assertEqual(shown, wanted)
                self.assertNotIn(asks.FOLLOW_ASK, self.text())

    def test_a_second_write_with_nothing_changed_gives_the_same_page_but_for_the_time_and_ages(self):
        def ageless(text):
            return [line for line in text.splitlines() if not line.startswith(("Written ", "  - Age: "))]

        for seed in range(15):
            with self.subTest(seed=seed):
                self.reset()
                self.random_state(random.Random(seed))
                self.run_main("page", "add", "now", words(random.Random(seed)))
                first = self.tick(time.time())
                second = self.tick(time.time() + 7200)
                self.assertNotEqual(first, second)
                self.assertEqual(ageless(first), ageless(second))

    def test_an_added_line_reads_the_same_until_it_is_dropped(self):
        rng = random.Random(7)
        added = {}
        for number in range(1, 41):
            text, part = f"{number} {words(rng)}", rng.choice(list(page.PARTS))
            self.run_main("page", "add", part, text)
            added[number] = (part, " ".join(text.split()))
            if rng.random() < 0.3:
                gone = rng.choice(list(added))
                self.run_main("page", "drop", str(gone))
                del added[gone]
            if number % 10 == 0:
                self.tick()
                text = self.text()
                self.assertEqual([line for line in text.splitlines() if line.startswith("## ")], HEADINGS)
                for found, (part, wanted) in added.items():
                    self.assertIn(f"- (line {found}) {wanted}", self.part(page.PARTS[part], text).split("\n"))
                self.assertEqual(sorted(int(n) for n in re.findall(r"(?m)^- \(line (\d+)\)", text)), sorted(added))

    def test_a_merge_has_its_full_link(self):
        self.board(prs=[self.merge()])
        run = self.save("2", at="build", stands="stop", reason="Two PRs wait.")
        (self.store.files(run) / MERGES).write_text(f"{OTHER}\n", encoding="utf-8")
        self.run_main("page")
        found = self.part("Needs you")
        self.assertIn(f"  - PR: {PR}\n", found)
        self.assertIn(f"  - PR: {OTHER}\n", found)

    def entries(self):
        self.run_main("page")
        return [one.rstrip("\n") for one in re.split(r"(?m)^(?=- )", self.part("Needs you")) if one]

    def ageless_entries(self):
        return [re.sub(r"\n  - Age: .*", "", one) for one in self.entries()]

    def card(self, holds, pick="Recommendation: 2, it is apart.\n"):
        card = self.config.parent / "card.md"
        card.write_text(f"Ask: Which table?\nWhy now: Two could hold it.\nOption 1: The old one.\nOption 2: A new one.\n{pick}Holds up: {holds}\n", encoding="utf-8")
        self.run_main("ask", str(card))

    def test_each_entry_leads_with_its_work_item_then_asks_then_gives_a_step(self):
        cases = {
            "stop": (lambda: self.titled(self.save("2", at="build", stands="stop", reason="The build failed."), "Stop two"),
                     '- **1.** r/2: Stop two\n  - Ask: The build failed.\n  - Do: Send "1 yes" in the chat.'),
            "gate": (lambda: self.titled(self.save("1", "gated", "approve", stands="wait", reason="Accept the plan?"), "Gate one"),
                     '- **1.** r/1: Gate one\n  - Ask: Accept the plan?\n  - Do: Send "Open the box for 1" in the chat, then click your answer.'),
            "question": (lambda: (self.board({"key": "1", "title": "First"}), self.card("r/1 waits.")),
                         '- **1.** r/1: First\n  - Ask: Which table?\n  - Do: Send "1 yes" in the chat.\n  - Recommendation: 2. A new one. it is apart.'),
            "protected edit": (lambda: self.titled(self.save("4", at="build", stands="stop", reason="A file needs your yes.", edit_digest="abc"), "Edit four"),
                               "- **1.** r/4: Edit four\n  - Ask: A file needs your yes.\n  - Do: Needs a desk. Run `workshop apply-edit r/4`."),
        }
        for case, (make, wanted) in cases.items():
            with self.subTest(case):
                self.reset()
                make()
                self.assertEqual(self.ageless_entries(), [wanted])

    def test_holds_up_is_there_only_where_something_else_waits(self):
        self.save("2", at="build", stands="stop", reason="The build failed.")
        self.assertNotIn("Holds up", self.entries()[0])
        self.save("3", at="build", below="2")
        self.assertIn("  - Holds up: r/3\n", self.entries()[0])

    def test_a_question_that_names_no_work_item_leads_with_its_ask(self):
        self.card("Every new start waits.")
        self.assertEqual(self.ageless_entries(), ['- **1.** Which table?\n  - Do: Send "1 yes" in the chat.\n  - Holds up: Every new start waits.\n  - Recommendation: 2. A new one. it is apart.'])

    def test_a_stop_with_nothing_recommended_asks_for_its_options(self):
        self.save("2", at="build", stands="stop", reason=f"build {COMMITTED_SECRET}: a.txt")
        self.assertIn('  - Do: Send "What are the options for 1?" in the chat.', self.entries()[0])

    def test_changed_hooks_need_a_desk(self):
        self.save("2", at="build", stands="stop", reason="Hooks changed.", hooks_pending=["abc"])
        self.assertIn("  - Do: Needs a desk. Press a on r/2 on the board, or run `workshop decide 1 <choice>`.\n", self.entries()[0])

    def test_a_stop_for_spend_needs_a_desk(self):
        self.save("2", at="build", stands="wait", reason="It has spent $41.00.", reason_code="budget", over_budget=True, spend_stopped=True)
        self.assertIn("  - Do: Needs a desk. Press a on r/2 on the board, or run `workshop decide 1 <choice>`.\n", self.entries()[0])
        self.assertEqual([one["owner"] for one in json.loads(self.run_main("needs-you", "--json"))["decisions"]], ["person"])

    def test_a_push_that_waits_takes_the_box_or_a_desk(self):
        self.save("2", at="ci", stands="wait", reason="A fix of CI waits to push.")
        self.assertIn('  - Do: Send "Open the box for 1" in the chat, then click your answer.\n', self.entries()[0])
        with mock.patch.object(question_guard, "gate_cards", return_value=[]):
            self.assertIn("  - Do: Needs a desk. Press a on r/2 on the board", self.entries()[0])

    def test_a_question_holds_up_what_its_line_adds_to_its_work_item(self):
        cases = {
            "r/1": "",
            "Only r/1 waits on this.": "",
            "r/1 and r/2 wait.": "r/2",
            "r/1 and every merge wait.": "r/1 and every merge wait. Also r/3.",
        }
        for holds, wanted in cases.items():
            with self.subTest(holds):
                self.reset()
                self.board({"key": "1", "title": "First"})
                if "Also" in wanted:
                    self.save("1", at="build")
                    self.save("3", at="build", below="1")
                self.card(holds)
                [found] = self.entries()
                self.assertEqual([line for line in found.splitlines() if "Holds up" in line], [f"  - Holds up: {wanted}"] if wanted else [])

    def test_a_queue_question_with_no_title_of_its_own_takes_the_one_on_the_page(self):
        one = asks.Found("queue|r/7", "queue", "Queue r/7?", ref="r/7", holds_up="Only this work item waits.", since="2026-11-01T10:00:00Z")
        lines = page.needs_you(self.engine(), self.cfg(), [one], [], {}, lambda ref: f"{ref}: Seventh", time.time())
        self.assertEqual(lines[:2], ["- **0.** r/7: Seventh", "  - Ask: Queue it?"])

    def test_a_choice_that_waits_for_your_key_needs_a_desk(self):
        self.save("2", at="build", stands="stop", reason="The build failed.")
        self.run_main("page")
        one = asks.listing(self.engine(), self.cfg())[0]
        asks.hold(self.engine(), one, "Merge it", asks.ANSWER_KEY)
        self.assertIn("  - Do: Needs a desk. You chose Merge it. Press a on r/2 on the board.\n", self.entries()[0])

    def test_a_stop_whose_card_cannot_be_read_needs_a_desk(self):
        self.save("2", at="build", stands="stop", reason="The build failed.")
        with mock.patch.object(asks, "cards", side_effect=ValueError("torn")):
            self.assertIn("  - Do: Needs a desk. Press a on r/2 on the board.\n", self.entries()[0])

    def test_a_gate_a_box_cannot_hold_needs_a_desk(self):
        self.save("1", "gated", "approve", stands="wait", reason="Accept the plan?")
        with mock.patch.object(question_guard, "gate_cards", return_value=[]):
            self.assertIn("  - Do: Needs a desk. Press a on r/1 on the board", self.entries()[0])

    def test_a_merge_takes_words_unless_no_commit_or_the_config_rules_it_out(self):
        words = '  - Do: Send "Merge 1" in the chat. If the Principal refuses, it needs a desk.\n'
        cases = {
            "allowed": ({}, tonight_tests.CONFIG, words),
            "no head commit": ({"head": ""}, tonight_tests.CONFIG, f"  - Do: Needs a desk. Run `workshop merge {PR} <commit>` with the commit you checked.\n"),
            "no list in config": ({}, tonight_tests.CONFIG.replace('merge = ["S-low"]', "merge = []"), "  - Do: Needs a desk. Press M on it on the board"),
            "no act in config": ({}, tonight_tests.CONFIG.replace('"merge"]', "]"), "  - Do: Needs a desk. Press M on it on the board"),
        }
        for case, (fields, config, wanted) in cases.items():
            with self.subTest(case):
                self.reset()
                self.config.write_text(config, encoding="utf-8")
                self.board(prs=[self.merge(**fields)])
                [found] = self.entries()
                self.assertTrue(found.startswith("- **1.** PR r#9: A change\n  - Ask: Merge #9, A change?\n"), found)
                self.assertIn(wanted, found)
                self.assertIn(f"  - PR: {PR}\n", found)

    def test_a_merge_of_a_work_item_leads_with_it(self):
        self.titled(self.save("1", stands="finished", pr=PR, opened=True), "First")
        self.board(prs=[self.merge()])
        [found] = self.entries()
        self.assertTrue(found.startswith("- **1.** r/1: First\n  - Ask: "), found)
        self.assertNotIn("Holds up", found)

    def test_a_talk_and_a_draft_need_a_desk(self):
        self.titled(self.save("prep-3", "medium", your_turn=True, preparing=True), "Talk three")
        [found] = self.entries()
        self.assertTrue(found.startswith("- **1.** r/3: Talk three\n"), found)
        self.assertIn("  - Do: Needs a desk. Run `workshop decide 1 talk`, or talk in the herdr workspace prep-3.\n", found)
        self.reset()
        self.save("3", stands="finished", cell="M-low", pr=PR)  # a cell the tick won't merge
        self.assertIn("  - Do: Needs a desk. Press prefix+shift+u in the workspace of r/3.\n", self.entries()[0])

    def test_your_own_pr_takes_words_and_a_review_needs_a_desk(self):
        cases = {
            "fix": ({"state": "checks failing", "checks": "FAILURE"}, f'Send "Fix the checks for 1" in the chat. If the Principal refuses, it needs a desk. Press a on it on the board, or run `workshop fix-ci {PR}`.'),
            "respond": ({"state": "changes requested"}, f'Send "Reply to the review for 1" in the chat. If the Principal refuses, it needs a desk. Press a on it on the board, or run `workshop reply {PR}`.'),
            "ready": ({"state": "draft"}, f'Send "Take 1 out of draft" in the chat. If the Principal refuses, it needs a desk. Run `gh pr ready {PR}`.'),
            "review": ({"state": "needs review", "mine": False}, f"Needs a desk. Press a on it on the board, or run `workshop pr {PR}`."),
        }
        for case, (fields, wanted) in cases.items():
            with self.subTest(case):
                self.reset()
                self.board(prs=[self.merge(**fields)])
                [found] = self.entries()
                self.assertIn(f"  - Do: {wanted}\n", found)

    def test_a_red_base_needs_a_desk_and_holds_up_every_merge(self):
        self.store.write("base-merges.json", {PR: {"repo": "r", "slug": "o/r", "branch": "main", "commit": "c1", "at": 1.0, "red": ["ci"], "red_at": 1.0, "done": True}})
        [found] = self.entries()
        self.assertIn("  - Do: Needs a desk. Press enter on it on the board", found)
        self.assertIn("  - Holds up: Every merge into main waits on this.\n", found)

    def test_no_entry_names_a_board_key_without_saying_it_needs_a_desk(self):
        for seed in range(25):
            with self.subTest(seed=seed):
                self.reset()
                self.random_state(random.Random(seed))
                self.run_main("page")
                for line in self.part("Needs you").splitlines():
                    if line.startswith("  - Do: ") and "Press " in line:
                        self.assertRegex(line.split("Press ")[0], "(?i)needs a desk")

    def test_no_title_or_ask_starts_a_line_of_its_own(self):
        rng = random.Random(3)
        for seed in range(10):
            with self.subTest(seed=seed):
                self.reset()
                self.titled(self.save("1", "gated", "approve", stands="wait", reason=f"{words(rng)}\n- **9.** forged"), words(rng))
                self.titled(self.save("2", at="build", stands="stop", reason=f"Failed.\n## Now\n{words(rng)}"), words(rng))
                self.run_main("page")
                for line in self.part("Needs you").splitlines():
                    self.assertRegex(line, r"^(- \*\*[12]\.\*\* |  - (Ask|Do|PR|Background|Holds up|Recommendation|Age): )")

    def test_a_queue_question_has_its_facts_as_background(self):
        one = asks.Found("queue|r/7", "queue", "Queue r/7: Title?", ref="r/7", why_now=["Size: M. Risk: low.", "Waits on: not known, as it can't be read: no network."], holds_up="Only this work item waits.", since="2026-11-01T10:00:00Z")
        lines = page.needs_you(self.engine(), self.cfg(), [one], [], {}, str, time.time())
        self.assertEqual([line for line in lines if "Background" in line], ["  - Background: Size: M. Risk: low.", "  - Background: Workshop can't tell what it waits on."])

    def test_coming_to_you_has_the_high_risk_work_items_alone_in_the_order_they_start(self):
        self.board(
            {"key": "1", "size": "L", "risk": "low", "title": "Low"},
            {"key": "2", "size": "L", "risk": "medium", "title": "Medium"},
            {"key": "3", "size": "L", "risk": "high", "title": "High later"},
            {"key": "4", "size": "L", "risk": "high", "title": "High first", "priority": True},
        )
        self.titled(self.save("9", at="ci", cell="S-high", pr=PR), "Live high")
        self.save("8", at="ci", cell="S-low")
        self.run_main("page")
        found = self.part("Coming to you")
        self.assertEqual(re.findall(r"(?m)^- (.*)$", found), ["r/9: Live high", "r/4: High first", "r/3: High later"])
        self.assertIn(f"Still to come: merge\n  - PR: {PR}", found)
        self.assertIn("Still to come: approve, merge", found)

    def test_a_high_risk_run_of_a_repo_with_its_own_pipeline_is_coming(self):
        run = self.save("1", at="ci", cell="S-high", pr=PR)
        run.cell = ""
        self.store.save(run)
        self.run_main("page")
        self.assertIn("r/1: ", self.part("Coming to you"))

    def test_a_run_rated_high_at_prepare_is_coming_whatever_its_cell_says(self):
        run = self.save("6", at="ci", pr=PR)
        run.cell = ""
        self.store.save(run)
        self.store.note("r", "prep-6", "rated", risk="high", by="you", suggested="low")
        self.run_main("page")
        self.assertIn("r/6: ", self.part("Coming to you"))

    def test_a_merge_that_is_asked_for_given_or_left_to_the_tick_is_not_coming(self):
        out = self.merge(move="others", state="needs review")
        cases = {
            "out for review": ("S-high", out, {}, True),
            "a draft you have yet to review": ("S-high", None, {}, True),
            "asked for now": ("S-high", self.merge(), {}, False),
            "your go is given": ("S-high", out, {PR: {"run": "", "since": 0}}, False),
            "merged": ("S-high", self.merge(move="done", state="merged"), {}, False),
            "closed": ("S-high", self.merge(move="done", state="closed"), {}, False),
            "medium risk": ("S-medium", out, {}, False),
        }
        for case, (cell, pr, merging, there) in cases.items():
            with self.subTest(case):
                self.reset()
                run = self.save("1", stands="finished", cell=cell, pr=PR, opened=pr is not None)
                run.step = len(run.pipeline["steps"])
                self.store.save(run)
                self.board(prs=[pr] if pr else [])
                self.store.write(MERGING, merging)
                self.run_main("page")
                found = self.part("Coming to you")
                self.assertEqual("r/1: " in found, there, found)
                self.assertEqual(json.loads(self.run_main("needs-you", "--tonight", "--json"))["ahead"], [])

    def test_a_high_risk_merge_the_tick_makes_is_not_coming(self):
        self.config.write_text(tonight_tests.CONFIG.replace("S-low", "S-high"), encoding="utf-8")
        self.save("1", stands="finished", cell="S-high", pr=PR, opened=True)
        self.save("2", stands="finished", cell="S-high", pr=OTHER, opened=True, merge_after="the export has run")
        self.board(prs=[self.merge(move="others", state="needs review"), self.merge(url=OTHER, number=12, move="others", state="needs review")])
        self.run_main("page")
        self.assertEqual(re.findall(r"(?m)^- (r/\d+)", self.part("Coming to you")), ["r/2"])

    def test_a_check_by_hand_after_the_merge_names_its_report(self):
        run = self.save("1", at="ci", pr=PR, merged_by="someone")
        run.pipeline["steps"] += [AFTER_MERGE_STEP, {"id": "after-merge-by-hand", "stage": "Deploy", "kind": "gate", "report": "after-merge", "go": "They hold", "change": "Say what failed"}]
        run.step, run.stands, run.reason = len(run.pipeline["steps"]) - 1, "wait", "Only you can do the checks left after the merge."
        self.store.save(run)
        report = self.store.files(run) / "after-merge.md"
        report.write_text("Open the shop.\n", encoding="utf-8")
        self.run_main("page")
        self.assertIn(f"  - Do: Needs a desk. Follow the steps in {report} first. Press a on r/1 on the board", self.part("Needs you"))

    def test_now_says_what_a_run_that_waits_is_waiting_for(self):
        self.save("1", at="ci", wake_at=time.time() + 600)
        self.save("2", at="build", queued_at=time.time())
        self.save("prep-3", "medium", preparing=True)
        self.save("prep-4", "medium", preparing=True, your_turn=True)
        self.run_main("page")
        found = self.part("Now")
        self.assertIn("  - At ci, waiting to run again later", found)
        self.assertIn("  - At build, waiting for a free slot", found)
        self.assertRegex(found, r"- r/3: .*\n  - At \S+, in the run r/prep-3")
        self.assertNotIn("r/4", found)  # it waits on the person, so it's under Needs you

    def test_next_has_ten_of_the_queue_in_order_and_a_count_of_the_rest(self):
        self.board(*({"key": str(n), "title": f"T{n}", "size": "S", "risk": "low", **({"priority": True} if n == 12 else {})} for n in range(1, 14)))
        self.store.write("queue.json", {"r": ["3", "1"]})
        self.store.write("skipped.json", {"r/1": "it waits on r/2"})
        self.run_main("page")
        found = self.part("Next")
        self.assertEqual(re.findall(r"(?m)^- (r/\d+)", found), [f"r/{n}" for n in (12, 3, 1, 2, 4, 5, 6, 7, 8, 9)])
        self.assertIn("- r/1: T1\n  - Not started: it waits on r/2", found)
        self.assertTrue(found.endswith("- And 3 more."))

    def test_one_that_cannot_start_is_said_on_the_page_and_nowhere_else(self):
        self.config.write_text(tonight_tests.CONFIG + '[repos.r.profiles.S-low]\npipeline = "gone"\n', encoding="utf-8")
        self.board({"key": "1", "size": "S", "risk": "low"})
        self.run_main("page")  # which also asserts nothing went to stderr
        self.assertIn("Not started: ", self.part("Next"))

    def test_each_work_item_has_its_number_and_title_in_each_part(self):
        self.board({"key": "1", "title": "Queued one", "size": "L", "risk": "high"})
        self.titled(self.save("2", at="build"), "Live two")
        merged = self.titled(self.save("3", stands="finished", pr=OTHER, merged_by="someone"), "Merged three")
        self.store.event(merged, "merged", pr=OTHER, by="someone", approved=True)
        self.save("4", at="build", stands="stop", reason="Stopped.")
        self.run_main("page", "add", "needs-you", "r/2: upload the file")
        self.run_main("page")
        parts = self.parts()
        self.assertIn("r/1: Queued one", parts["Coming to you"])
        self.assertIn("r/1: Queued one", parts["Next"])
        self.assertIn("r/2: Live two\n  - At build", parts["Now"])
        self.assertIn(f"r/3: Merged three\n  - Merged: {OTHER}", parts["Done today"])
        self.assertIn("r/4: title not known\n  - Ask: Stopped.", parts["Needs you"])
        self.assertIn("- (line 1) r/2: upload the file\n  - Work item r/2: Live two", parts["Needs you"])

    def test_a_line_break_quote_or_markdown_stays_one_plain_line_under_its_part(self):
        nasty = 'A "title"\n## Now\n- forged\t**bold**'
        flat = 'A "title" ## Now - forged **bold**'
        self.board({"key": "1", "title": nasty, "size": "S", "risk": "low"})
        self.run_main("page", "add", "done", nasty)
        self.assertEqual([line for line in self.text().splitlines() if line.startswith("## ")], HEADINGS)
        self.assertEqual(self.part("Next"), f"- r/1: {flat}")
        self.assertEqual(self.part("Done today"), f"- (line 1) {flat}")

    def test_a_token_in_a_title_or_a_line_is_hidden(self):
        secret = "ghp_" + "a1B2" * 9
        self.board({"key": "1", "title": f"Use {secret}", "size": "S", "risk": "low"})
        self.run_main("page", "add", "now", f"rotate {secret}")
        self.assertNotIn(secret, self.text())
        self.assertNotIn(secret, (self.store.root / page.LINES).read_text(encoding="utf-8"))

    def test_an_unknown_part_or_number_names_the_valid_ones_and_changes_nothing(self):
        self.run_main("page", "add", "now", "one")
        before = self.lines(), self.text()
        self.assertIn("needs-you, principal, coming, done, now, next", self.fails("page", "add", "later", "two"))
        self.assertIn("The lines are: 1.", self.fails("page", "drop", "7"))
        self.assertIn("the line is empty", self.fails("page", "add", "now", " \n "))
        self.assertIn("Say `workshop page`", self.fails("page", "remove", "1"))
        self.assertEqual((self.lines(), self.text()), before)
        self.run_main("page", "drop", "1")
        self.assertNotIn("(line", self.text())
        self.assertIn("No line is added.", self.fails("page", "drop", "1"))

    def test_the_same_text_added_twice_to_a_part_keeps_one_line(self):
        self.run_main("page", "add", "now", "upload the file")
        self.assertIn("Line 1 is there already.", self.run_main("page", "add", "now", " upload  the\nfile "))
        self.run_main("page", "add", "next", "upload the file")
        self.assertEqual([line["part"] for line in self.lines()], ["now", "next"])

    def test_a_line_goes_once_its_work_item_merges_or_closes(self):
        ways = {
            "merged run": lambda run: self.save("1", stands="finished", pr=OTHER, left_as="merged"),
            "merged by hand": lambda run: self.save("1", stands="finished", pr=OTHER, merged_by="someone"),
            "PR closed": lambda run: self.save("1", stands="finished", pr=OTHER, left_as="closed"),
            "work item closed under a run": lambda run: self.save("1", at="build", stands="stop", reason=WORK_ITEM_CLOSED),
            "closed with no run": None,
        }
        for way, end in ways.items():
            with self.subTest(way):
                self.reset()
                run = None if end is None else self.save("1", at="ci", pr=OTHER)
                self.board({"key": "1", "column": "new"} if end is None else {"key": "2", "column": "new"})
                self.run_main("page", "add", "now", "r/1 upload the file")
                self.run_main("page", "add", "now", "upload for r/1 stays")
                self.assertIn("r/1 upload", self.text())
                if end is None:
                    self.backlog(polled=time.time() + 60)
                else:
                    end(run)
                self.tick()
                self.assertNotIn("r/1 upload the file", self.text())
                self.assertEqual([line["text"] for line in self.lines()], ["upload for r/1 stays"])

    def test_a_line_stays_where_a_pr_closed_and_its_run_goes_on_or_was_dropped(self):
        for case, fields in {"live": {"at": "build"}, "past its draft": {"at": "ci"}, "dropped": {"stands": "finished", "left_as": "dropped"}}.items():
            with self.subTest(case):
                self.reset()
                self.save("1", pr=OTHER, **fields)
                self.board(prs=[self.merge(url=OTHER, state="closed", move="done")])
                self.run_main("page", "add", "now", "r/1 upload the file")
                self.assertIn("r/1 upload the file", self.tick())

    def test_a_live_run_whose_merge_has_your_go_keeps_its_other_steps_alone(self):
        for go in ({PR: {"run": "", "since": 0}}, {OTHER: {"run": "", "since": 0, "stack": {PR: "a", OTHER: "b"}}}):
            self.reset()
            self.save("1", "gated", cell="S-high", pr=PR)
            self.save("2", at="ci", cell="S-high", pr=PR)
            before = self.run_main("needs-you", "--tonight")
            self.assertIn("merge", self.part("Coming to you", self.tick()))
            self.store.write(MERGING, go)
            found = self.part("Coming to you", self.tick())
            self.assertIn("Still to come: approve\n", found + "\n")
            self.assertNotIn("merge", found)
            self.assertNotIn("r/2", found)
            self.assertEqual(self.run_main("needs-you", "--tonight"), before)

    def test_done_today_has_a_merge_of_a_pr_with_no_run_once(self):
        now = datetime.now(UTC).isoformat()
        merged = {"move": "done", "state": "merged", "merged_at": now}
        cases = {
            "your PR, nothing logged": (self.merge(**merged), False, False, True),
            "your PR, logged by the tick": (self.merge(**merged), True, True, True),
            "a PR of another, merged by workshop": (self.merge(**merged, mine=False), False, True, True),
            "a PR of another": (self.merge(**merged, mine=False), False, False, False),
            "touched today, merged before": (self.merge(**merged | {"merged_at": "2026-01-01T10:00:00Z"}, updated=now), True, True, False),
            "a saved PR with no time": (self.merge(move="done", state="merged", updated=now), False, True, False),
        }
        for case, (pr, logged, noted, there) in cases.items():
            with self.subTest(case):
                self.reset()
                self.board(prs=[pr])
                self.store.write(MERGED_PRS, {PR: "abc1234"} if noted else {})
                if logged:
                    self.store.note("r", "merge", "merged_by_tick", pr=PR)
                self.assertEqual(self.part("Done today", self.tick()), f"- PR r#9: A change\n  - Merged: {PR}" if there else "Nothing.")

    def test_done_today_has_one_line_for_a_merge_an_older_workshop_logged(self):
        line = {"at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "type": "merged_by_tick", "repo": "r", "key": "merge", "pr": PR}
        with (self.store.root / "events.jsonl").open("a", encoding="utf-8") as out:
            out.write(f"{json.dumps(line)}\n" * 2)
        self.assertEqual(self.part("Done today", self.tick()), f"- PR r#9: title not known\n  - Merged: {PR}")

    def test_done_today_names_a_pr_with_no_saved_title_by_its_number(self):
        self.store.note("r", "merge", "merged_by_tick", pr=PR)
        self.assertEqual(self.part("Done today", self.tick()), f"- PR r#9: title not known\n  - Merged: {PR}")

    def test_done_today_names_a_pr_merged_under_a_review_run_by_its_number(self):
        self.save("pr-9", stands="finished", pr=PR, reviewing=True)
        self.store.note("r", "pr-9", "merged_by_tick", pr=PR)
        self.assertEqual(self.part("Done today", self.tick()), f"- PR r#9: title not known\n  - Merged: {PR}")

    def test_done_today_takes_the_title_and_repo_of_a_saved_pr_with_no_merge_time(self):
        self.board(prs=[self.merge(repo="shop", state="open")])
        self.store.note("r", "merge", "merged_by_tick", pr=PR)
        self.assertEqual(self.part("Done today", self.tick()), f"- PR shop#9: A change\n  - Merged: {PR}")

    def test_done_today_has_the_work_item_of_a_merge_no_tick_has_logged_yet(self):
        self.titled(self.save("1", stands="finished", pr=PR), "First")
        self.board(prs=[self.merge(move="done", state="merged", merged_at=datetime.now(UTC).isoformat())])
        self.assertEqual(self.part("Done today", self.tick()), f"- r/1: First\n  - Merged: {PR}")

    def test_a_line_on_a_work_item_that_has_ended_is_refused(self):
        self.save("1", stands="finished", pr=OTHER, left_as="merged")
        self.assertIn("r/1 has merged or closed", self.fails("page", "add", "now", "r/1 upload"))

    def backlog(self, *items, polled=0.0, error=""):
        self.store.write(SNAPSHOT, {"repos": {"r": {"polled_at": polled, "error": error, "items": [{"title": "T", "url": "", "column": "new"} | item for item in items]}}, "prs": {"items": []}})

    def test_a_line_on_an_open_work_item_stays_where_the_backlog_does_not_list_it(self):
        later = time.time() + 60
        full = [{"key": str(n)} for n in range(100, 200)]
        cases = {
            "claimed by a run": lambda: (self.save("1", at="build"), self.backlog(polled=later)),
            "claimed, its PR open": lambda: (self.save("1", stands="finished", pr=OTHER), self.backlog(polled=later)),
            "a failed read": lambda: self.backlog(polled=later, error="gh failed"),
            "no read since": lambda: self.backlog(polled=1.0),
            "a full list": lambda: self.backlog(*full, polled=later),
        }
        for case, change in cases.items():
            with self.subTest(case):
                self.reset()
                self.backlog({"key": "1"})
                self.run_main("page", "add", "now", "r/1 upload")
                change()
                self.tick()
                self.assertIn("r/1 upload", self.text())

    def test_a_line_never_listed_by_the_backlog_stays(self):
        self.run_main("page", "add", "now", "r/77 upload")
        self.backlog(polled=time.time() + 60)
        self.assertIn("r/77 upload", self.tick())

    def test_the_hook_shows_a_merge_an_answer_a_start_and_a_stop(self):
        self.board({"key": "3", "title": "Third", "size": "S", "risk": "low"}, prs=[self.merge()])
        self.titled(self.save("1", "gated", "approve", stands="wait", reason="Accept the plan?"), "First")
        first = self.tick()
        self.assertIn(PR, self.part("Needs you"))
        self.board({"key": "3", "title": "Third", "size": "S", "risk": "low"})
        self.store.note("r", "2", "merged", pr=PR, by="someone", approved=True)
        self.assertIn(f"Merged: {PR}", self.part("Done today", self.tick()))
        self.assertNotIn(PR, self.part("Needs you"))
        self.titled(self.save("1", "gated", "build"), "First")  # the gate is answered
        self.assertNotIn("Accept the plan?", self.tick())
        self.assertIn("r/1: First", self.part("Now"))
        self.titled(self.save("3", at="build"), "Third")
        self.assertIn("r/3: Third", self.part("Now", self.tick()))
        self.assertNotIn("r/3", self.part("Next"))
        self.titled(self.save("3", at="build", stands="stop", reason="The build failed."), "Third")
        self.assertIn("The build failed.", self.part("Needs you", self.tick()))
        self.assertNotEqual(first, self.text())

    def test_the_page_says_when_it_was_written_in_local_time_with_the_zone(self):
        with mock.patch.dict(os.environ, {"TZ": "Europe/London"}):
            time.tzset()
            self.addCleanup(time.tzset)
            for at, said in (datetime(2026, 12, 26, 14, 3, tzinfo=UTC), "2026-12-26 14:03 GMT"), (datetime(2026, 7, 1, 23, 30, tzinfo=UTC), "2026-07-02 00:30 BST"):
                self.assertIn(f"\nWritten {said}.\n", self.tick(at.timestamp()))

    def test_done_today_starts_at_local_midnight_whatever_day_the_log_has(self):
        with mock.patch.dict(os.environ, {"TZ": "Europe/Riga"}):
            time.tzset()
            self.addCleanup(time.tzset)
            for key, at in ("1", "2026-12-25T21:59:00+00:00"), ("2", "2026-12-25T22:00:00+00:00"):
                with mock.patch("workshop.store.now", return_value=at):
                    self.store.note("r", key, "merged", pr=f"https://github.com/o/r/pull/{key}", by="someone", approved=True)
                    self.store.note("r", f"{key}0", "finished", pr="", pipeline="analysis", outcome="analysed")
            found = self.part("Done today", self.tick(datetime(2026, 12, 26, 10, 0, tzinfo=UTC).timestamp()))
        self.assertEqual(re.findall(r"(?m)^- (r/\d+)", found), ["r/2", "r/20"])
        self.assertIn("  - Analysis done", found)

    def test_lines_that_cannot_be_read_are_left_off_and_left_as_they_are(self):
        for broken in ("{", "[1]", '{"next": "1", "lines": []}', '{"next": 2, "lines": [{"number": 1}]}'):
            with self.subTest(broken):
                path = self.store.root / page.LINES
                path.write_text(broken, encoding="utf-8")
                self.assertIn("The added lines are left off.", self.tick())
                self.assertIn("can't be read", self.fails("page", "add", "now", "one"))
                self.assertIn("can't be read", self.fails("page", "drop", "1"))
                self.assertEqual(path.read_text(encoding="utf-8"), broken)

    def test_a_line_added_while_the_tick_writes_is_not_lost(self):
        rendering, render = threading.Event(), page.render
        engine, cfg = self.engine(), self.cfg()

        def slow(*args):
            text = render(*args)
            if not rendering.is_set():
                adding.start()
                rendering.set()
                adding.join(0.2)  # it has to wait for this write
            return text

        def add():
            page.add(engine, cfg, "now", "added meanwhile")
            page.write(engine, cfg)

        adding = threading.Thread(target=add)
        with mock.patch.object(page, "render", slow):
            ticking = threading.Thread(target=page.tick_done, args=(engine, cfg))
            ticking.start()
            self.assertTrue(rendering.wait(10))
            ticking.join(10)
            adding.join(10)
        self.assertIn("added meanwhile", self.text())
        self.assertEqual([line["text"] for line in self.lines()], ["added meanwhile"])

    def test_a_write_reads_the_log_once_however_long_the_queue(self):
        self.board(*({"key": str(n), "size": "L", "risk": "high"} for n in range(1, 6)))
        self.save("9", at="build", cell="S-high")
        again = mock.Mock(side_effect=AssertionError("the whole log, again"))
        with mock.patch.multiple("workshop.store", read_jsonl=again, Log=again):
            found = self.tick()
        self.assertIn("r/5: T", found)
        self.assertTrue(self.store.history())  # and the store reads as before after it

    def test_a_write_cut_off_leaves_the_last_whole_page(self):
        before = self.tick()
        with mock.patch("workshop.store.os.replace", side_effect=OSError("disk full")), self.assertRaises(OSError):
            self.tick(time.time() + 3600)
        self.assertEqual(self.text(), before)

    def timed_tick(self, at, poll):
        engine = self.engine(at)
        quiet = ("read_limits", "warm_work_items", "warm_watched", "consult_operator", "check_chat", "advance_all", "ask_operator", "check_work_items", "restack_all", "watch_prs", "start_ready", "start_sweeps", "sync_checkouts", "score")
        with cli_patch_multiple(**{name: mock.DEFAULT for name in quiet}), cli_patch("poll", side_effect=poll), cli_patch("name_check", return_value=False), contextlib.redirect_stdout(io.StringIO()):
            cli.timed_tick(engine, self.cfg(), self.store.root)

    def test_a_tick_writes_after_its_look_at_the_backlog_and_one_that_fails_writes_nothing(self):
        at = time.time()
        self.timed_tick(at, lambda *args: self.board({"key": "1", "title": "Polled", "size": "S", "risk": "low"}))
        first = self.text()
        self.assertIn("Polled", first)
        with self.assertRaises(RuntimeError):
            self.timed_tick(at + 3600, mock.Mock(side_effect=RuntimeError("died")))
        self.assertEqual(self.text(), first)
        self.timed_tick(at + 7200, lambda *args: None)
        self.assertNotEqual(self.text(), first)

    def test_a_run_agent_is_refused_the_page_commands_and_the_principal_is_not(self):
        run = agent_settings(Path("/w"), base="main")["permissions"]["deny"]
        principal = agent_settings(prepare=False, acting=False)["permissions"]["deny"]
        for command in ("workshop page", "workshop page add now x", "workshop page drop 1"):
            self.assertTrue(refused(run, "Bash", command), command)
            self.assertEqual(refused(principal, "Bash", command), [], command)

    def test_the_principal_is_told_to_read_the_page_before_it_says_nothing_waits(self):
        text = (Path(__file__).resolve().parents[1] / "principal-chat.md").read_text(encoding="utf-8")
        told = next(line for line in text.splitlines() if "`workshop page`" in line)
        for part in ("Before you say nothing waits on the person", "run `workshop page` and read the file", "workshop page add", "no page of your own", "needs no go"):
            self.assertIn(part, told)


if __name__ == "__main__":
    unittest.main()

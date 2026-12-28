"""Each decision is one short text, the same in the question box, on the board and in `needs-you`: features/question_first.md."""

import isolation  # noqa: F401
import json
import os
import random
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_asks  # noqa: E402
import test_gate_background  # noqa: E402
import test_principal_box  # noqa: E402
from board_acceptance_world import Throttle  # noqa: E402
from fakes import FakeTools  # noqa: E402
from workshop import followups, short  # noqa: E402
from workshop.board import Board  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.features import asks, page, question_guard  # noqa: E402
from workshop.merging import open_decision  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.boardview import EDIT_HALF, row_item  # noqa: E402
from workshop.stopcards import ANSWERS, Ask, advised  # noqa: E402

CFG = {"repos": {"r": {"path": "/"}}}
SWEEP = [{"id": "sweep", "kind": "agent"}, {"id": "decide", "kind": "gate", "report": "sweep", "proposals": True}]
PLAN = test_gate_background.EachGate.PLAN
TOKEN = test_gate_background.TOKEN
LONG = "The reviewer of the change found that the loader reads each row two times and keeps both of them in memory until the run ends"
PROPOSAL = {"action": "close", "key": "9", "why": "It keeps each row twice.", "background": f"{LONG}.", "bottom_line": "Close it, as each run gets slower."}
OVERVIEW = "The sweep read all the reports of last week"


class Kinds(test_gate_background.Background):
    """One decision of each kind, each made by the real engine from files."""

    def engine(self):
        tools = FakeTools(self.tmp)
        return Engine(tools, self.store, lambda run: self.source, Throttle(), clock=lambda: self.now)

    def release(self):
        self.gate(build_md=f"## Release steps\n\n- Upload it. {LONG}.\n", release_md="# Release steps\n\n- Tell the team.\n", work_item_md=f"# 1: T\n\n{LONG}. {LONG}. {LONG}.\n")

    def proposal(self, reason="1 of 1: Close 9, Fix the loader?", **more):
        self.gate(SWEEP, reason=reason, sweeping="docs")
        self.file("proposals.json", json.dumps([PROPOSAL | more]))
        self.file("sweep.md", f"Overview: {OVERVIEW}\n")

    def plan(self):
        card = test_principal_box.TWO.replace("Two could hold it.", "Two could hold it.\nWhy now: Both are read by the loader each night.\nWhy now: The first is full.")
        self.gate(PLAN, reason=f"plan asks: {card}", work_item_md=f"# 1: T\n\n{LONG}.\n")

    def questions(self):
        two = test_principal_box.TWO
        self.gate(PLAN, reason=f"plan asks: {two}{two.replace('table?', 'name?')}", work_item_md=f"# 1: T\n\n{LONG}.\n")

    def failed(self):
        self.stop("1", step=2, reason=f"The verify step failed.\n{LONG}. {LONG}. {LONG}.")

    def follow_up(self):
        draft = {"number": 1, "state": "waiting", "repo": "r", "key": "1", "title": "Tidy the loader", "problem": f"{LONG}. {LONG}. {LONG}.", "fix": "Read it once."}
        self.store.write(followups.STATE, {"drafts": [draft]})

    def merge(self):
        self.pr()

    def principal(self):
        (self.tmp / "card.md").write_text(test_asks.PRINCIPAL, encoding="utf-8")
        self.assertEqual(self.run_main("ask", str(self.tmp / "card.md"))[0], 0)

    KINDS = ("release", "proposal", "plan", "questions", "failed", "follow_up", "merge", "principal")

    def each(self, *names):
        for name in names or self.KINDS:
            with self.subTest(name):
                self.setUp()
                getattr(self, name)()
                [one] = asks.listing(self.engine(), CFG)
                yield name, one

    pr = test_asks.Listed.pr

    def on_the_board(self):
        """The rows of the right side down to the pick, on a side so wide that none wraps."""
        board = Board(self.engine(), CFG, lambda: self.now)
        board.reload()
        [row] = [row for row in board.standing().rows if row.group == "Needs you"]
        rows = [re.sub(r"^[› ] (?=\d+\. )", "", line.text) for line in board.detail(row.ref, 9000) if line.text.strip()]
        end = next(n for n, line in enumerate(rows) if re.match(r"The card on `a`|r/1(  |$)| a answer", line))
        return [re.sub(r"^\d+  ", "", rows[0]), *(row.strip() for row in rows[1:end])]

    def in_the_list(self):
        out = self.run_main("needs-you")[1]
        rows = [line.strip() for line in out.partition("Decisions:\n")[2].splitlines()]
        return [re.sub(r"^\d+\. ", "", rows[0]), *rows[1 : next(n for n, line in enumerate(rows) if line.startswith("Age: "))]]


class SameText(Kinds):
    def asked_several(self):
        """Two questions, each at the limits of a card, with a PR to merge."""
        why = "".join(f"Why now: {' '.join([word] * 14)}.\n" for word in ("one", "two", "three"))
        card = test_principal_box.TWO.replace("Why now: Two could hold it.\n", why).replace("Which table?", f"Which table {'of ' * 12}it?")
        self.gate(PLAN, reason=f"plan asks: {card}{card.replace('table', 'name')}", work_item_md=f"# 1: T\n\n{LONG}.\n", merges_md=f"{test_asks.PR}\n")

    def no_pick(self):
        """A bottom line that names no option, so a box has it before the options."""
        self.proposal(background=f"{LONG}. {LONG}. {LONG}.", bottom_line=f"{LONG}.")

    def test_all_that_stands_from_the_question_to_the_options_holds_the_limit(self):
        """In the box, in the list and on the board, with the number, the reference, the place and every other line."""
        for name, one in self.each(*self.KINDS, "no_pick", "asked_several"):
            shown = [self.run_main("needs-you")[1].partition("Decisions:\n")[2].splitlines()]
            if one.run:
                board = Board(self.engine(), CFG, lambda: self.now)
                board.reload()
                [row] = [row for row in board.standing().rows if row.group == "Needs you"]
                shown.append([line.text for line in board.detail(row.ref, 9000)])
            if one.kind == "gate":
                shown.append(question_guard.check_gate(self.engine(), CFG, "r/1", [])[0].splitlines())
            for rows in shown:
                for part in one.shorts:
                    start = next(n for n, row in enumerate(rows) if row.endswith(part.ask))
                    end = next(n for n, row in enumerate(rows) if n > start and re.match(r"[› ]*\d+\. |Its options:", row))
                    before = [row for row in rows[start:end] if not row.strip().startswith("Release step ")]
                    self.assertLessEqual(len(" ".join(before).split()), 60, before)
            if name == "no_pick":
                self.assertRegex("\n".join(shown[-1]), r"\nRecommendation: The reviewer of the change .*\nIts options:")
            if name == "asked_several":
                self.assertEqual([part.ask.endswith("it?") for part in one.shorts], [True, True])
                self.assertIn(short.NO_MERGE, shown[-1])
                [part, _] = short.of_cards([card._replace(context=(*card.context, f"{ANSWERS}{'of ' * 14}it?")) for card in one.cards], False)
                self.assertLessEqual(len(" ".join([one.label(part.place), part.ask, *part.below(), *part.after, short.NO_MERGE]).split()), 60)

    def test_the_box_the_board_and_the_list_say_the_same_word_for_word(self):
        for name, _ in self.each("release", "proposal", "plan", "questions", "failed"):
            self.store.note("r", "1", "profiled", cell="", size="L", sized_by="label", risk="high", rated_by="label", decided="pipeline", floor="")
            self.source.held = [] if name == "failed" else ["risk-high"]  # only a gate has a line on its risk
            [one] = asks.listing(self.engine(), CFG)
            self.assertEqual("Risk: high." in one.shorts[0].below(), name != "failed")
            wanted = []
            for part in one.shorts:
                wanted += [part.ask, one.label(part.place), *part.below(), *(f"{number}. {text}" for number, text in part.rows()), *part.advice()]
            self.assertEqual(self.on_the_board(), wanted)
            self.assertEqual(self.in_the_list(), wanted)
            said = question_guard.check_gate(self.engine(), CFG, "r/1", [])[0]  # the hook leaves the box of a failed step alone, and its text is the same
            boxes = [part.split("\nIts options:\n") for part in re.split(r"\n(?=r/1 \[)", f"\n{said.lstrip()}")[1:]]
            self.assertEqual(len(boxes), len(one.shorts))
            for (lines, options), part in zip(boxes, one.shorts):
                self.assertEqual(lines.splitlines(), [one.label(part.place), part.ask, *part.below()])
                for (label, beside), (number, text) in zip(re.findall("^- `(.+?)`(?:, described as: (.*))?$", options, re.M), part.options):
                    gain, _, reason = beside.partition(". Recommendation: ") if number == part.picked else (beside, "", "")
                    self.assertEqual(re.findall(r"\w+", f"{label} {gain}"), re.findall(r"\w+", text))
                    self.assertEqual(reason, part.reason if number == part.picked else "")

    def test_a_gate_says_the_risk_given_at_prepare(self):
        self.release()
        self.store.note("r", "prep-1", "rated", risk="high", by="label", suggested="")
        [one] = asks.listing(self.engine(), CFG)
        self.assertIn("Risk: high.", one.shorts[0].below())

    def test_each_kind_holds_the_limit_and_the_json_keeps_its_keys(self):
        types = {"ask": str, "why_now": list, "background": list, "options": list, "recommendation": dict, "holds_up": str}
        for _, one in self.each():
            entry = self.only()
            self.assertEqual({key: type(entry[key]) for key in types}, types)
            for part in [entry, *entry["questions"]]:
                before = [part["ask"], *part["why_now"], part["holds_up"], *(line for line in part["background"] if not line.startswith("Release step "))]
                self.assertLessEqual(len(" ".join(before).split()), 60)
            for part in one.shorts:
                shown = [part.ask, *(line for line in part.below() if not line.startswith("Release step "))]
                self.assertLessEqual(len(" ".join(shown).split()), 60)
                told = [short._same(line) for line in (part.ask, *part.why, *part.background, part.reason, *part.after) if line]
                self.assertEqual(len(told), len(set(told)), told)
            self.assertNotRegex(json.dumps(entry), r"not known|Nothing was checked|Picking option|as the usual one")

    def test_a_proposal_shows_its_place_and_bottom_line_once_and_no_overview(self):
        for _, one in self.each("proposal"):
            text = "\n".join(self.in_the_list())
            self.assertEqual([text.count(said) for said in ("1 of 1", "as each run gets slower", OVERVIEW)], [1, 1, 0])
            self.assertEqual((one.shorts[0].picked, one.shorts[0].reason), (1, "as each run gets slower."))
            board = Board(self.engine(), CFG, lambda: self.now)
            board.reload()
            board.unfolded = ("r", "1")
            self.assertIn(OVERVIEW, "\n".join(line.text for line in board.detail(("r", "1"), 200)))

    def test_a_proposal_with_blank_lines_has_no_label_and_no_pick(self):
        self.proposal(background="", bottom_line="")
        text = "\n".join(self.in_the_list())
        self.assertNotRegex(text, r"(?m)Background|Bottom line|Recommendation|\(recommended\)|: *$")
        [one] = asks.listing(self.engine(), CFG)
        with self.assertRaisesRegex(ToolError, "has no recommendation"):
            asks.option(one, "yes")

    def test_a_reason_saved_before_shows_the_question_without_its_place(self):
        self.proposal(reason="3 of 3: Close 9, Fix the loader?")
        [one] = asks.listing(self.engine(), CFG)
        self.assertEqual((one.shorts[0].ask, one.shorts[0].place), ("Close 9, Fix the loader?", "3 of 3"))
        self.assertEqual(self.store.find("r/1").reason, "3 of 3: Close 9, Fix the loader?")

    def test_a_pr_named_only_in_a_line_left_out_still_holds_its_merge(self):
        other = self.save("77", stands="finished", pr=test_asks.PR, reason="")
        self.stop("1", step=2, reason=f"The verify step failed.\n{LONG}. {LONG}. {LONG}.\nIt waits for {test_asks.PR}.")
        [one] = [one for one in asks.listing(self.engine(), CFG) if one.ref == "r/1"]
        self.assertNotIn(test_asks.PR, str([one.shorts[0].ask, *one.shorts[0].below()]))
        self.assertIn(test_asks.PR, one.shorts[0].whole[-1])
        self.assertIn("The verify step failed.", open_decision(self.engine(), CFG, other, test_asks.PR, ""))


class Rules(Kinds):
    """A yes to a standing decision writes a line to a file. Both are there whole, and never past the limit before the options."""

    SHORT = "Ask before a new table."
    RULE = f"When a run stops on a flaky browser test, retry it once and then ask. {LONG}. {LONG}. Never merge without my own yes"

    def setUp(self):
        super().setUp()
        self.source.backlog = lambda: []

    def rule(self, line, words=25, remove=False, **more):
        env = mock.patch.dict(os.environ, {"WORKSHOP_PROMPTS": str(self.tmp / "prompts")})
        env.start()
        self.addCleanup(env.stop)
        self.workflow = self.tmp / "workflow.md"
        self.workflow.write_text(f"# Workflow\n\n## Standing decisions\n\n- Keep it small.\n{f'- {line}' * remove}\n", encoding="utf-8")
        found = {"action": "decision", "line": line, "why": f"{'why ' * words}it.", "background": f"{'back ' * words}it.", "bottom_line": f"{'bottom ' * words}it."} | more
        self.proposal(reason=f"1 of 1: {'Remove' if remove else 'Add'} the standing decision: {line}?", **found, remove=remove)
        self.into = f"Into: {self.workflow}, which every repo reads"

    def test_the_line_and_its_file_are_whole_in_the_box_on_the_board_and_in_the_list(self):
        for line in (self.SHORT, self.RULE):
            for words in (1, 25, 90):
                for remove in (False, True):
                    with self.subTest(line=line, words=words, remove=remove):
                        self.setUp()
                        self.rule(line, words, remove)
                        does, yes = ("Remove", "Remove it") if remove else ("Add", "Write it")
                        long = line == self.RULE
                        wanted = {f"{does} the standing decision that `{yes}` gives in full?" if long else f"{does} the standing decision: {line}?", self.into}
                        board = Board(self.engine(), CFG, lambda: self.now)
                        board.reload()
                        [card] = board.answers(self.store.find("r/1"))
                        entry = self.only()
                        lines, options = self.told("r/1", "Go")
                        places = {
                            "box": ([*lines.splitlines()], ": ".join(options[0])),
                            "board": self.halves(self.on_the_board()),
                            "list": self.halves(self.in_the_list()),
                            "card": ([card.short.ask, *card.short.below()], card.short.options[0][1]),
                            "json": ([entry["ask"], *entry["why_now"], *entry["background"]], entry["options"][0]["text"]),
                        }
                        for place, (before, first) in places.items():
                            self.assertLessEqual(wanted, {*before}, place)
                            self.assertLessEqual(len(" ".join(before).split()) + (place in ("board", "list")), 60, place)  # those two have its number too
                            self.assertTrue(first.startswith(f"{yes}: "), place)
                            self.assertEqual(f'. The line: "{line}"' in first, long, place)

    @staticmethod
    def halves(rows):
        """The rows before the options, and the text of the first option."""
        at = next(n for n, row in enumerate(rows) if row.startswith("1. "))
        return rows[:at], rows[at].removeprefix("1. ")

    def test_a_line_of_any_length_is_whole_in_one_place_and_holds_the_limit(self):
        for words in range(1, 80, 3):
            for reasons in (1, 12, 40):
                with self.subTest(words=words, reasons=reasons):
                    self.setUp()
                    line = f"{'on ' * words}it"
                    self.rule(line, reasons)
                    [lines, options] = self.told("r/1", "Go")
                    self.assertLessEqual(len(lines.split()), 60)
                    self.assertEqual([lines.count(f": {line}?"), options[0][1].count(f'"{line}"')].count(1), 1)
                    self.assertIn(self.into, lines.splitlines())

    def test_the_card_the_row_and_the_page_have_a_long_line_whole(self):
        self.rule(self.RULE)
        board = Board(self.engine(), CFG, lambda: self.now)
        board.reload()
        board.asking = board.answers(self.store.find("r/1"))[0]
        rows = [row.text.strip() for row in board.note(60)]
        self.assertIn(f'"{self.RULE}"', " ".join(rows))
        least = next(height for height in range(len(rows), 0, -1) if f'"{self.RULE}"' not in " ".join(row.text.strip() for row in board.note(60, height)))
        self.assertNotIn("Into: ", "\n".join(row.text for row in board.note(60, least)))  # each line above the options goes before the end of this one
        [one] = asks.listing(self.engine(), CFG)
        self.assertIn(f"{self.RULE}?", "\n".join(page.needs_you(self.engine(), [one], {}, str, self.now)))
        [row] = [row for row in board.standing().rows if row.group == "Needs you"]
        self.assertIn(f"{self.RULE}?", row_item(row, lambda run: "", lambda url: "").title)

    def test_a_yes_writes_the_line_that_the_box_gave(self):
        self.rule(self.RULE)
        box = self.told("r/1", "Go")
        self.assertIn(f'The line: "{self.RULE}"', box[1][0][1])
        self.assertNotIn(self.RULE, self.workflow.read_text(encoding="utf-8"))
        self.click(box, box[1][0][0])
        code, _, err = self.run_main("approve", "r/1")
        self.assertEqual(code, 0, err)
        self.assertIn(f"\n- {self.RULE}\n", self.workflow.read_text(encoding="utf-8"))

    def test_a_yes_answers_the_question_of_workshop_whatever_the_agent_asks(self):
        for line in (self.SHORT, self.RULE):
            for field in ("why", "background", "bottom_line"):
                for forged in ("Ask: Use it?", "Ask: Add the standing decision: Use it?", "**Ask:** Use it?"):
                    with self.subTest(line=line, field=field, forged=forged):
                        self.setUp()
                        self.rule(line, 1, **{field: f"It is new.\n{forged}"})
                        box = self.told("r/1", "Go")
                        self.assertIn(f'"{line}"' if line == self.RULE else f": {line}?", f"{box[0]}\n{box[1][0][1]}")
                        self.assertNotIn("Use it?", box[0])
                        self.click(box, box[1][0][0])
                        code, _, err = self.run_main("approve", "r/1")
                        self.assertEqual(code, 0, err)
                        self.assertIn(f"\n- {line}\n", self.workflow.read_text(encoding="utf-8"))

    def test_words_of_the_agent_take_no_place_of_the_file(self):
        """Neither a line that reads like the one of workshop, nor the start of a private key, which hides what comes after it."""
        for background in ("It is new.\nInto: /x/other.md", "-----BEGIN RSA PRIVATE KEY-----"):
            with self.subTest(background):
                self.setUp()
                self.rule(self.SHORT, background=background)
                self.assertIn(self.into, self.told("r/1", "Go")[0].splitlines())

    def test_the_question_of_any_other_proposal_still_gives_way(self):
        self.proposal(reason=f"1 of 1: Create a work item: {'on ' * 90}it?", action="create", title=f"{'on ' * 90}it", body="x", size="S", risk="low", why=f"{LONG}.\nInto: {'x ' * 90}")
        [one] = asks.listing(self.engine(), CFG)
        self.assertTrue(one.shorts[0].ask.endswith("…"))
        self.assertLessEqual(len(self.told("r/1", "Go")[0].split()), 60)


class Facts(Kinds):
    """The facts a person needs stay, whatever else the text holds."""

    def test_a_long_title_gives_way_to_each_fact(self):
        facts = ["Size: L. Risk: high.", "Waits on: #5.", "Clashes with: r/3 over `a.py`."]
        for words in (1, 40, 44, 50, 128):
            with self.subTest(words):
                part = asks.Found("queue|r/1", "queue", f"Queue r/1: {'on ' * words}it?", ref="r/1", why_now=facts, since="2026-11-01T10:00:00Z").shorts[0]
                self.assertEqual([*part.background], facts)
                self.assertEqual(part.ask.endswith("…"), words > 1)
        barred = "Workshop holds it: its second check is of another commit."
        clash = "https://x/o/r/pull/1 and https://x/o/r/pull/2 clash in a.py. Merge https://x/o/r/pull/2 first."
        part = asks.Found("pr|u", "merge", f"Merge #1, {'on ' * 100}it?", why_now=[barred], clash=[clash], holds_up="r/1 waits on this.", since="2026-11-01T10:00:00Z").shorts[0]
        self.assertEqual(([*part.why], part.holds, part.ask[-1]), ([barred, clash], "r/1 waits on this.", "…"))

    def test_a_question_is_whole_where_the_facts_leave_room(self):
        ask = f"Queue r/1: {'on ' * 30}it?"
        self.assertEqual(short.fitted(ask, why=["It waits."]).ask, ask)

    def test_a_long_fact_of_a_queue_question_never_hides_the_next(self):
        waits = f"Waits on: {', '.join(f'#{n}' for n in range(40))}."
        part = asks.Found("queue|r/1", "queue", f"Queue r/1: {'on ' * 50}it?", why_now=["Size: not rated. Risk: not rated.", waits, "Clashes with: r/3 over `a.py`."], since="2026-11-01T10:00:00Z").shorts[0]
        self.assertEqual(part.background[0::2], ("Size: not rated. Risk: not rated.", "Clashes with: r/3 over `a.py`."))
        self.assertTrue(part.background[1].endswith("…"))
        self.assertIn(waits, part.whole)

    def test_no_more_than_three_that_wait_are_named(self):
        for refs, said in ((["r/1"], "r/1 waits on this."), (["r/1", "r/2", "r/3"], "r/1, r/2, r/3 wait on this."), (["r/1", "r/2", "r/3", "r/4"], "r/1, r/2 and 2 more wait on this."), ([], "")):
            self.assertEqual(short.waits(asks.said_holding(refs, "run")), said)

    def test_saved_wording_is_put_in_plain_words_for_a_queue_question_alone(self):
        line = "Clashes with: the loader, which is not known to be safe."
        for kind, whole in (("lead", True), ("draft", True), ("merge", True), ("queue", False)):
            part = asks.Found("i", kind, "Go?", why_now=[line], since="2026-11-01T10:00:00Z").shorts[0]
            self.assertEqual(line in (*part.why, *part.background), whole, kind)

    def test_a_gate_gives_its_risk_however_long_the_rest(self):
        self.gate(PLAN, reason=f"{LONG}. {LONG}. {LONG}.", cell="L-high", work_item_md=f"# 1: T\n\n{LONG}.\n")
        [one] = asks.listing(self.engine(), CFG)
        self.assertIn("Risk: high.", one.shorts[0].below())
        self.assertIn("Risk: high.", self.on_the_board())
        self.assertIn("Risk: high.", self.in_the_list())
        board = Board(self.engine(), CFG, lambda: self.now)
        board.reload()
        board.decisions = asks.listing(self.engine(), CFG)
        self.assertEqual(board.answers(self.store.find("r/1"))[0].short.below(), one.shorts[0].below())
        self.failed()
        self.assertNotIn("Risk: ", self.run_main("needs-you")[1])

    def test_an_edit_cut_off_halfway_says_so_before_its_reasons(self):
        self.stop("1", step=1, stands="wait", reason=f"Change the settings?\n{LONG}.\n{LONG}.", edit_digest="x", edit_write=True)
        [one] = asks.listing(self.engine(), CFG)
        self.assertIn(EDIT_HALF, one.shorts[0].below()[0])


class Picks(unittest.TestCase):
    OPTIONS = [("Close it: tidies the list, drops that work item", "approve", ""), ("Skip it: moves on, without this one", "send-to", "")]

    def test_only_the_name_of_an_option_and_then_a_reason_is_a_pick(self):
        for bottom, found in {
            "Close it, as each run gets slower.": (1, "as each run gets slower."),
            "Skip it. It is a copy of 8.": (2, "It is a copy of 8."),
            "close it because nobody uses it.": (1, "because nobody uses it."),
            "Close it, as it is not used.": (1, "as it is not used."),
        }.items():
            self.assertEqual(advised(self.OPTIONS, bottom), found)
        for bottom in ("Close it", "Close it.", "Skip it!"):
            self.assertEqual(advised(self.OPTIONS, bottom), (0, ""), bottom)
        for bottom in ("Close it? No, keep it open.", "Close it only if Ana agrees.", "Close it would be wrong, as it is live.", "Close it. No, keep it.", "Close it, but ask Ana first.", "Close it, unless Ana needs it.", "Close it, once Ana agrees.", "Closed already, as it says.", "Ana should close it."):
            self.assertEqual(advised(self.OPTIONS, bottom), (0, bottom), bottom)

    def test_a_line_that_is_no_pick_gives_no_mark_and_shows_its_words(self):
        card = Ask("r/1", "Close 9?", ("Bottom line: Close it only if Ana agrees.",), tuple(self.OPTIONS), "Say what to do", "send-to")
        [part] = short.of_cards([card], True)
        self.assertEqual((part.picked, part.advice()), (None, ["Recommendation: Close it only if Ana agrees."]))


def spelled_before(one, choice):
    """`asks.spelled` as it was before the short text, down to where typed words go on as typed."""
    if choice in ("yes", "talk") or choice.isdecimal():
        return choice
    rows = [(*row, n) for card in one.cards for n, row in zip(asks.numbered(card), card.options)] or [(*row, n) for n, *row in one.options]
    hit = asks.matched(rows, choice)
    if hit and len(one.cards) < 2:
        _, command, _, number = hit
        return "talk" if command == asks.TALK else "refused" if command in (asks.APPLY_EDIT, asks.DROP_IT, asks.SEND_BACK) else str(number)
    return choice


class SameAnswer(Kinds):
    def sends(self, one, choice):
        try:
            return asks.option(one, choice) and asks.option(one, choice)[2:]
        except ToolError:
            return "refused"

    def spelled(self, one, choice):
        try:
            return asks.spelled(one, choice)
        except ToolError:
            return "refused"

    def test_each_number_label_and_yes_sends_what_it_did(self):
        dice = random.Random(1452)
        for name, one in self.each():
            rows = [row for card in one.cards for row in card.options] or [row for _, *row in one.options]
            labels = {text for label, _, words in rows for text in (label, label.removesuffix(" (recommended)"), label.split(": ")[0], label.split(". ")[0], words)}
            typed = sorted({cased for label in labels if label for cased in (label, label.upper(), f"{label}.")})
            typed += [" ".join(dice.sample(" ".join(typed).split(), 3)) for _ in range(60)]
            for said in typed:
                before, after = spelled_before(one, said), self.spelled(one, said)
                if before != said:
                    self.assertEqual(after, before, said)
                elif after not in (said, "refused"):  # words that fitted no label go to the option whose short line they are
                    self.assertIn(asks.plain(said), [asks.plain(text) for number, text in one.shorts[0].options if str(number) == after])
            for number, _, command, words in one.options:
                self.assertEqual(self.sends(one, str(number)), (command, words))
            if one.options:  # with several questions, `decide` sends a yes to each card
                self.assertEqual(self.sends(one, "yes"), "refused" if name == "follow_up" else one.options[0][2:] if name != "principal" else ("", ""))

    def test_the_line_of_an_option_can_be_typed_in_the_box_and_in_the_list(self):
        for _, one in self.each("release", "plan", "failed"):
            for number, text in one.shorts[0].options:
                self.assertEqual(self.spelled(one, text), str(number), text)
            if one.kind != "gate":
                continue
            [card] = question_guard.gate_cards(one)
            for (label, beside), (_, _, command, words) in zip(question_guard.offered(card, one.shorts[0]), card.options):
                for said in (label, f"{label} (Recommended)", f"{label}: {beside}"):
                    if (command, said) != ("approve", f"{label} (Recommended)"):
                        self.assertEqual(question_guard.picked(card, said)[1:], (command, words), said)


class AnyText(unittest.TestCase):
    """Each rule on text drawn from a fixed seed."""

    WORDS = ("a", "loader", "x" * 400, "你好世界", "žurka", "\u200b", "\x07", "Why:", "Background:", "2 of 3:", "`code`", "—", "؟", "not", "known", TOKEN, "👩‍👩‍👧", "\u00a0", "…")

    def texts(self, dice, most):
        return " ".join(dice.choices(self.WORDS, k=dice.choice((0, 1, 3, 12, most))))

    def test_no_text_takes_a_decision_past_the_limit_and_two_reads_agree(self):
        dice = random.Random(1452)
        for n in range(1500):
            line = lambda most=90: short.tidy(self.texts(dice, most))  # noqa: E731
            steps = [f"Release step {at}: {line()}" for at in range(1, dice.randint(1, 5))]
            notes = [f"Release steps: {line()}"] * dice.randint(0, 2)
            given = {"why": [line() for _ in range(dice.randint(0, 4))], "holds": line(), "background": [line() for _ in range(dice.randint(0, 4))], "steps": [*notes, *steps], "options": [(1, "Go")], "picked": 1, "reason": line()}
            ask = line()
            one = short.fitted(ask, "1 of 2", **given)
            with self.subTest(n):
                said = [one.ask, *one.below()]
                self.assertTrue(one.ask)
                self.assertLessEqual(sum(len(row.split()) for row in said if not row.startswith("Release step ")), 54)  # 60 with the number, the name, the reference and `1 of 2`
                self.assertEqual([row for row in said if row.startswith("Release step ")], steps)
                self.assertEqual(one, short.fitted(ask, "1 of 2", **given))
                self.assertEqual(one.picked is None, not one.advice() and not given["reason"])
                for row in (*one.why, *one.background, one.holds):
                    if row.endswith("…") and row not in (*given["why"], *given["background"], given["holds"]):
                        self.assertTrue(any(full.startswith(f"{row[:-1]}") for full in one.whole), row)

    def test_a_token_where_a_line_is_cut_never_shows_not_even_in_part(self):
        for before in range(40, 64):
            for token in (TOKEN, f"{TOKEN[:9]}\u200b{TOKEN[9:]}", f"key={TOKEN}"):
                one = asks.Found("i", "queue", f"Go {'on ' * before}{token} now?", why_now=[f"{'w ' * before}{token} end"], options=[(1, f"Set {token}", "x", "")], picked=1, why=f"it has {token}", since="2026-11-01T10:00:00Z")
                with self.subTest(before=before):
                    entry = json.dumps(one.entry()) + asks.text_of(one) + str(one.shorts)
                    self.assertNotIn(TOKEN[4:12], entry.replace("\u200b", ""))


class AnyFiles(Kinds):
    def test_any_card_and_any_files_hold_the_limit_and_lose_no_step(self):
        dice = random.Random(1452)
        words = lambda most: " ".join(dice.choices(("loader", "你好", "it", "žurka", "a", "`x`", TOKEN), k=dice.randint(1, most)))  # noqa: E731
        for n in range(60):
            steps = [f"Do {at} {words(80)}." for at in range(dice.randint(1, 5))]
            built, listed = [step for step in steps if dice.random() < 0.7], steps
            self.gate(reason=f"{words(90)}\n{words(90)}", build_md="## Release steps\n\n" + "\n".join(f"- {step}" for step in built) + "\n", release_md="# Release steps\n\n" + "\n".join(f"- {step}" for step in listed) + "\n", work_item_md=f"# 1: T\n\n{words(90)}\n")
            with self.subTest(n):
                one, again = self.only(), self.only()
                self.assertEqual(one | {"since": ""}, again | {"since": ""})
                self.assertNotIn(TOKEN[:12], json.dumps(one))
                found = [line.partition(": ")[2] for line in one["background"] if line.startswith("Release step ")]
                self.assertEqual(sorted(found), sorted(short.tidy(step) for step in steps))
                before = [one["ask"], *one["why_now"], one["holds_up"], *(line for line in one["background"] if not line.startswith("Release step "))]
                self.assertLessEqual(len(" ".join(before).split()), 60)


del Kinds  # or its own tests would run here too


if __name__ == "__main__":
    unittest.main()

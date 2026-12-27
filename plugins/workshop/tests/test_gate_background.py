"""A gate says what the change does, what is left to do by hand and what each pick causes: features/question_guard.md."""

import isolation  # noqa: F401
import random
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_asks  # noqa: E402
import test_principal_box  # noqa: E402
from workshop import stopcards  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.features import asks  # noqa: E402
from workshop.gate_background import LONGEST, grouped, step_text  # noqa: E402
from workshop.merging import open_decision  # noqa: E402

RELEASE = [{"id": "build", "kind": "agent"}, {"id": "release", "kind": "gate", "report": "release", "go": "They're done"}]
REASON = "It's in prod, and it has release steps to do by hand."
LIVE = "- Live check: `docs/check.md` on `scratch`, $5"
TOKEN = "ghp_" + "a1B2" * 9


class Background(test_principal_box.Box):
    settle, only = test_principal_box.Gates.settle, test_asks.Listed.only

    def gate(self, steps=RELEASE, step=1, reason=REASON, **fields):
        """A run at a gate, with each file by its name, such as `build_md`."""
        texts = {name: fields.pop(name) for name in [*fields] if name.endswith("_md")}
        with mock.patch.dict(test_asks.PIPELINE, {"steps": steps}):
            self.stop("1", stands="wait", step=step, reason=reason, **fields)
        self.run_ = self.store.find("r/1")
        self.folder = self.store.files(self.run_)
        self.folder.mkdir(parents=True, exist_ok=True)
        for name, text in texts.items():
            self.file(name.replace("_md", ".md").replace("_", "-"), text)

    def file(self, name, text):
        (self.folder / name).write_text(text, encoding="utf-8")

    def lines(self, start=""):
        return [line for line in self.only()["background"] if line.startswith(start)]

    def steps(self, build, release="", **files):
        self.gate(build_md=build, release_md=f"# Release steps\n\n{release or '- Tell the team.'}\n", **files)
        return self.lines("Release step")

    def boxes(self):
        """A box for each question, made from the text of the refusal alone."""
        why = self.ask(("r/1", [("Go", "")]))
        self.assertTrue(why.startswith("Refused: the box must say"), why)
        parts = re.split(r"\n(?=r/1: Fix it\n)", why)[1:]
        return [(f"Question {n}\n{part}", [(label, "") for label in re.findall("^- `(.+?)`", part, re.M)]) for n, part in enumerate(parts)]


class Release(Background):
    def test_each_step_has_a_line_from_the_build_then_from_the_list(self):
        self.assertEqual(
            self.steps("## Release steps\n\n- Upload it.\n- Reopen the chat.\n\n## How to revert\n\n- Revert.\n", "- Reopen the chat.\n- Tell the team.\n🤖 Generated with [Claude Code](https://claude.com/claude-code)"),
            ["Release step 1: Upload it.", "Release step 2: Reopen the chat.", "Release step 3: Tell the team."],
        )

    def test_a_step_over_several_lines_is_one_line(self):
        text = "## Release steps\n\nIn this order:\n\n1. Run it\n   twice:\n\n   ```bash\n   make it\n\n   # now\n   ```\n2. Then\nstop.\n   - and wait\n\nTell them.\n\n### On prod\n#7 needs a look.\n"
        wanted = ["In this order:", "Run it twice: make it # now", "Then stop. - and wait", "Tell them.", "On prod", "#7 needs a look."]
        listed = "\n".join(line for line in text.splitlines()[1:] if line.strip())  # as the engine writes it
        self.assertEqual(self.steps(text, listed), [f"Release step {n}: {one}" for n, one in enumerate(wanted, 1)])

    def test_a_report_with_no_step_says_so_and_the_list_still_follows(self):
        for build, said in (
            ("All done.\n", "the report of the build has no such section"),
            ("## Release steps\n\n## Next\n", "the report of the build has nothing under that heading"),
            ("## Release steps\n\n- None.\n", "the report of the build says only `None.`"),
        ):
            with self.subTest(build):
                self.assertEqual(self.steps(build), [f"Release steps: {said}.", "Release step 1: Tell the team."])

    def test_a_live_check_that_passed_is_no_step(self):
        build = f"## Release steps\n\n{LIVE}\n"
        self.assertEqual(self.steps(build, live_check_md="VERDICT: PASS\n"), ["Release steps: the report of the build lists a live check alone, and it passed.", "Release step 1: Tell the team."])
        self.assertEqual(len(self.steps(build, LIVE, live_check_md="VERDICT: PASS\n")), 1)
        self.assertIn(f"Release step 1: {LIVE[2:]}", self.steps(build, live_check_md="VERDICT: FAILED\n"))

    def test_a_table_gives_a_line_for_each_row_and_none_for_its_rule(self):
        rows = ["Step | Where", "flush | prod", "restart | prod"]
        for table in ([rows[0], "---|---", *rows[1:]], ["| Step | Where |", "|:--|--:|", *(f"| {row} |" for row in rows[1:])], ["  | Step | Where |", "  |---|---|", *(f"  | {row} |" for row in rows[1:])]):
            with self.subTest(table):
                text = "\n".join(["- Upload it.", *table, "Tell them."])
                found = self.steps(f"## Release steps\n\n{text}\n", text)
                self.assertEqual([line.partition(": ")[2].strip("| ") for line in found], ["Upload it.", *rows, "Tell them."])

    def test_a_table_or_a_fence_in_a_code_block_is_part_of_its_step(self):
        self.assertEqual(self.steps("## Release steps\n\n- Paste it:\n  ```\n  | a | b |\n  |---|---|\n  ~~~\n  ```\n")[0], "Release step 1: Paste it: | a | b | |---|---| ~~~")

    def test_a_private_key_with_a_blank_line_is_hidden_whole(self):
        body = "\n".join(["Ab1/" * 16] * 5)
        for header in ("-----BEGIN PGP PRIVATE KEY BLOCK-----", "-----BEGIN PGP PRI\u200bVATE KEY BLOCK-----"):
            key = f"{header}\n\n{body}\n-----END PGP PRIVATE KEY BLOCK-----"
            for files in ({"build": f"## Release steps\n\n- Load it:\n\n{key}\n\n- Then stop.\n"}, {"build": "", "release": key}, {"build": "", "pr_md": f"{key}\n"}, {"build": "", "work_item_md": f"# 1: T\n\n## {key}\n"}):
                with self.subTest(header, files=files):
                    found = self.steps(**files)
                    self.assertNotIn("Ab1/", str(self.only()))
                    if files["build"]:
                        self.assertIn("Release step 3: Then stop.", found)

    def test_a_header_with_a_long_token_after_it_is_no_key(self):
        header, token = f"{'-' * 5}BEGIN PRIVATE KEY{'-' * 5}", "github_pat_" + "a1B2" * 15
        found = self.steps(f"## Release steps\n\n- Look for `{header}`.\n- Set {token}.\n- Restart.\n")
        self.assertEqual([line.partition(":")[0] for line in found], [f"Release step {n}" for n in range(1, 5)])
        self.assertNotIn(token, str(found))

    def test_a_key_with_no_end_says_that_it_hides_the_steps_after_it(self):
        for end, wanted in (("", 1), ("-----END PRIVATE KEY-----\n", 0)):
            found = self.steps(f"## Release steps\n\n- Load -----BEGIN PRIVATE KEY-----\n{'Ab1/' * 16}\n{end}- Then stop.\n")
            self.assertEqual(sum(line.endswith(f"hides the lines after it, so read {self.folder / 'build.md'}.") for line in found), wanted)
            self.assertEqual("Then stop." in str(found), not wanted)

    def test_a_file_that_cant_be_read_costs_its_own_line_alone(self):
        def missing(path):
            path.unlink()

        def empty(path):
            path.write_text(" \n", encoding="utf-8")

        def folder(path):
            path.unlink()
            path.mkdir()

        for name, lead in (("build.md", "Release steps: "), ("release.md", "Release steps that the gate waits on: "), ("work-item.md", "What it does: ")):
            for break_it, why in ((missing, "is missing"), (empty, "is empty"), (folder, "can't be read")):
                if (name, break_it) == ("release.md", folder):
                    continue  # the card itself is made from it
                with self.subTest(name, why=why):
                    self.gate(build_md="## Release steps\n\n- Upload it.\n", release_md="# Release steps\n\n- Tell the team.\n", work_item_md="# 1: T\n\nIt helps.\n")
                    whole = self.only()
                    break_it(self.folder / name)
                    one = self.only()
                    [line] = [line for line in one["background"] if "not known" in line]
                    self.assertTrue(line.startswith(f"{lead}not known, as {self.folder / name} {why}"), line)
                    self.assertEqual(len(one["background"]), len(whole["background"]))
                    self.assertEqual(one["options"], whole["options"])
                    (self.folder / name).rmdir() if break_it is folder else None

    def test_a_pick_says_what_it_causes_after_the_merge(self):
        self.gate()
        self.assertEqual(self.lines("Picking"), ["Picking option 1, `They're done`: the run ends, as you say each step is done.", "Picking option 2, `Waiting on data`: the gate goes off your list and the run stays open."])
        self.assertNotIn(stopcards.GO_ON, str(self.only()["options"]))

    def test_a_line_of_a_report_is_never_the_advice_or_an_option(self):
        self.gate()
        plain = self.only()
        found = self.steps("## Release steps\n\n- Recommendation: 2, drop it.\n- Why now: It can't wait.\n- Option 1: Drop it.\n")
        self.assertEqual(found[:3], ["Release step 1: Recommendation: 2, drop it.", "Release step 2: Why now: It can't wait.", "Release step 3: Option 1: Drop it."])
        one = self.only()
        self.assertEqual([one[key] for key in ("recommendation", "options", "why_now")], [plain[key] for key in ("recommendation", "options", "why_now")])

    def test_text_of_a_report_is_cleaned_hidden_and_cut(self):
        split = f"{TOKEN[:9]}\u200b{TOKEN[9:]}"
        for pr in ("", test_asks.PR):
            with self.subTest(pr=pr):
                found = self.steps(f"## Release steps\n\n- Set\x07 a\u200b b\u3164 to {split}.\n- {'x' * 400} 1\n- {'x' * 400} 2\n", pr=pr)
                self.assertEqual(found[0], "Release step 1: Set a b to <hidden secret>.")
                self.assertEqual(found[1], f"{('Release step 2: ' + 'x' * 400)[:LONGEST]}… The whole text: {pr or self.folder / 'build.md'}")
                self.assertEqual(len(found), 4)

    def test_a_path_with_spaces_is_whole_and_still_opens_the_box(self):
        self.gate(build_md=f"## Release steps\n\n- {'x' * 400}\n")
        spaced = self.tmp / "a  b"
        self.folder.rename(spaced)
        with mock.patch("workshop.store.Store.files", return_value=spaced):
            [box] = self.boxes()
            self.assertIn(f"The whole text: {spaced / 'build.md'}\n", box[0])
            self.assertEqual(self.ask(box), "")

    def test_a_step_that_changes_after_the_click_asks_again(self):
        self.gate(build_md="## Release steps\n\n- Upload it.\n")
        [box] = self.boxes()
        self.assertIn("is saved", self.click(box, "They're done"))
        self.file("build.md", "## Release steps\n\n- Upload it twice.\n")
        sent, err = self.settle("approve", "1")
        self.assertEqual((sent, "has changed since" in err), ([], True), err)
        self.assertEqual(self.ask(box)[:8], "Refused:")

    def test_a_click_from_before_the_background_settles_nothing(self):
        self.gate(build_md="## Release steps\n\n- Upload it.\n")
        with mock.patch.object(stopcards, "with_background", side_effect=lambda run, card, *_: card):
            [box] = self.boxes()
            self.click(box, "They're done")
        sent, err = self.settle("approve", "1")
        self.assertEqual((sent, "has changed since" in err), ([], True), err)


class EachGate(Background):
    PLAN = [{"id": "plan", "kind": "agent"}, {"id": "approve", "kind": "gate", "report": "plan", "then": {"REJECTED": {"goto": "plan"}}}, {"id": "build", "kind": "agent"}]

    def test_what_the_change_does_comes_from_the_first_file_there_is(self):
        self.gate(self.PLAN, reason="Go?", work_item_md="# 1: T\n\n<!-- a\n\nb -->\n## Why\n\nIt helps\nyou.\n\nMore.\n")
        self.assertEqual(self.lines("What"), ["What it does: It helps you."])
        self.file("pr.md", "1 Title\n\nIt reads the outcome.\n\nCloses #1.\n")
        self.assertEqual(self.lines("What"), ["What it does: It reads the outcome."])
        self.file("pr.md", "1 Title\n")
        self.assertIn("has no text below its title", self.lines("What")[0])

    def test_a_cut_line_links_the_pr_only_for_the_text_of_the_pr(self):
        long = f"# T\n\n{'x' * 400}\n"
        self.gate(self.PLAN, reason="Go?", pr=test_asks.PR, work_item_md=long)
        self.assertTrue(self.lines("What")[0].endswith(f"… The whole text: {self.folder / 'work-item.md'}"))
        self.file("pr.md", long)
        self.assertTrue(self.lines("What")[0].endswith(f"… The whole text: {test_asks.PR}"))
        steps = [{"id": "sweep", "kind": "agent"}, {"id": "decide", "kind": "gate", "report": "sweep", "proposals": True}]
        with mock.patch.object(Engine, "_proposals", return_value=[{"action": "create"}]), mock.patch.object(Engine, "proposal", return_value=f"What: {'x' * 400}"):
            self.gate(steps, reason="1 of 1: Create it?", pr=test_asks.PR)
            self.assertTrue(self.lines("What")[0].endswith(f"… The whole text: {self.folder / 'proposals.json'}"))

    def test_a_proposal_says_its_own_what(self):
        steps = [{"id": "sweep", "kind": "agent"}, {"id": "decide", "kind": "gate", "report": "sweep", "proposals": True}]
        with mock.patch.object(Engine, "_proposals", return_value=[{"action": "create"}]), mock.patch.object(Engine, "proposal", side_effect=lambda _: self.said):
            for self.said, wanted in (("What: It files one.\nWhy: It recurs.", "It files one."), ("Why: It recurs.", "1 of 1: Create it?")):
                self.gate(steps, reason="1 of 1: Create it?", work_item_md="# s\n\nOpen work items:\n")
                self.assertEqual(self.lines("What"), [f"What it does: {wanted}"])
            self.assertEqual([line.partition(": ")[2] for line in self.lines("Picking")], ["workshop does it once each proposal has an answer.", "it is left undone and noted as declined."])

    def test_each_pick_says_what_it_causes(self):
        gate = {"id": "approve", "kind": "gate", "report": "plan"}
        for steps, step, wanted in (
            (self.PLAN, 1, ["the run goes on to `build`."]),
            ([self.PLAN[0], gate], 1, ["the run comes to its end."]),
            ([self.PLAN[0], gate | {"rules": True}], 1, ["the change gets past the rule it hit and the run goes on."]),
            ([{"id": "ci", "kind": "ci"}], 0, ["workshop pushes the fix to the PR."]),
        ):
            with self.subTest(wanted):
                self.gate(steps, step, "Go?")
                self.assertEqual([line.partition("`: ")[2] for line in self.lines("Picking")], wanted)
                self.assertEqual(len(self.lines("What it does: ")), 1)
        for route, back in (({"REJECTED": {"goto": "plan"}}, "the run goes back to `plan` with your answer."), ({}, "the run stops, with your answer as the reason.")):
            self.gate([self.PLAN[0], gate | {"then": route}, self.PLAN[2]], reason=f"plan asks: {test_principal_box.TWO}")
            self.assertEqual([line.partition("`: ")[2] for line in self.lines("Picking")], [back, back, "the run goes on to `build`."])

    def test_a_stop_that_is_no_gate_has_no_background(self):
        self.stop("1")
        self.assertEqual(self.only()["background"], [])

    def test_the_card_on_the_board_has_the_lines_of_the_list(self):
        self.gate(build_md="## Release steps\n\n- Upload it.\n")
        [card] = stopcards.cards(Engine(mock.Mock(), self.store, {}, mock.Mock(), budget_for=lambda run: 0.0), self.run_)
        self.assertEqual([*card.background], self.lines())
        self.assertLessEqual(set(card.background), set(card.context))

    def test_the_text_of_the_refusal_opens_the_box_and_no_line_can_go(self):
        work_item = "# 1: T\n\nIt helps.\n"
        for name, steps, reason, answer in (
            ("a plan", self.PLAN, "Accept the plan?", "Accept it"),
            ("a release", RELEASE, REASON, "They're done"),
            ("two questions", self.PLAN, f"plan asks: {test_principal_box.TWO}{test_principal_box.TWO.replace('table?', 'name?')}", "Add a table"),
        ):
            with self.subTest(name):
                self.gate(steps, reason=reason, work_item_md=work_item, build_md="## Release steps\n\n- Upload it.\n")
                boxes = self.boxes()
                self.assertEqual(len(boxes), 2 if name == "two questions" else 1)
                for line in self.lines():
                    text, options = boxes[0]
                    if f"\n{line}\n" in text:
                        self.assertIn("Refused:", self.ask((text.replace(f"\n{line}\n", "\n"), options), *boxes[1:]), line)
                self.assertEqual(self.ask(*boxes), "")
                self.assertIn("is saved", self.answer({text: answer for text, _ in boxes}))

    def test_a_name_in_the_background_holds_no_merge(self):
        other = self.save("77", stands="finished", pr=test_asks.PR, reason="")
        for steps, reason in ((RELEASE, REASON), (self.PLAN, f"plan asks: {test_principal_box.TWO}{test_principal_box.TWO.replace('table?', 'name?')}")):
            self.gate(steps, reason=reason, build_md=f"## Release steps\n\n- Merge {test_asks.PR} for r/77.\n", work_item_md=f"# 1: T\n\nPart of #77, r/77 and {test_asks.PR}.\n")
            engine = Engine(mock.Mock(), self.store, {}, mock.Mock(), budget_for=lambda run: 0.0)
            [one] = [one for one in asks.listing(engine, {"repos": {"r": {}}}) if one.kind == "gate"]
            self.assertIn("r/77", " ".join(one.background))
            self.assertEqual(open_decision(engine, {"repos": {"r": {}}}, other, test_asks.PR, ""), "")


class AnyReport(Background):
    """Each rule on reports drawn from a fixed seed."""

    PARTS = ("- Do it", "1. Run", "  - deeper", "   more", "```", "~~~", "plain", "", "", "### On prod", "None", "- None.", LIVE, "Recommendation: 1, go", "- Option 1: Drop it", "Its options:", "- `Not now`", "\u200b\x0b a\u2028b", TOKEN, "y" * 350, "r/9 #7", "<!-- a", "-->", "VERDICT: PASS", "a  b\u00a0c", "- ", "| a | b |", "|---|---|", "```make``` on prod")

    def reports(self, count):
        rolls = random.Random(1354)
        for _ in range(count):
            text = lambda: "\n".join(rolls.choices(self.PARTS, k=rolls.randrange(9)))  # noqa: E731
            yield {"build_md": f"Built.\n\n## Release steps\n{text()}\n", "release_md": f"# Release steps\n\n{text()}\n", "pr_md": f"Title\n\n{text()}\n", "live_check_md": text()}

    def test_the_refusal_always_opens_the_box_and_two_reads_agree(self):
        for files in self.reports(60):
            with self.subTest(files):
                self.gate(**files)
                [box] = self.boxes()
                self.assertEqual(self.boxes(), [box])
                self.assertIn("is saved", self.click(box, "They're done"))
                self.assertEqual(self.settle("approve", "1")[0], [("approve", "")])

    def test_no_line_of_a_step_is_lost_or_told_twice(self):
        for files in self.reports(300):
            lines = files["build_md"].splitlines()
            with self.subTest(lines):
                self.assertEqual([line for group in grouped(lines) for line in group], [line for line in lines if line.strip()])
                self.assertTrue(all(len(step_text(group).splitlines()) <= 1 for group in grouped(lines)))

    def test_each_line_of_the_build_is_in_one_step(self):
        rolls = random.Random(1354)
        words = ("- Do it", "1. Run", "  - deeper", "   more", "plain", "### On prod", "| a | b |", "a | b", "```make``` on")
        for _ in range(150):
            lines = [f"{line} w{n}." if (line := rolls.choice((*words, *words, "", "", "|---|---|", "```", "~~~", LIVE))) in words else line for n in range(rolls.randrange(1, 9))]
            text = "\n".join(lines)
            with self.subTest(lines):
                found = " ".join(self.steps(f"## Release steps\n\n{text}\n", "\n".join(dict.fromkeys(line for line in lines if line.strip() and line != LIVE)), live_check_md="VERDICT: PASS\n"))
                said, written = re.findall(r"w\d\.", found), re.findall(r"w\d\.", text)
                self.assertEqual(said, [mark for mark in written if mark in said])
                self.assertFalse([line for line in lines if not line.startswith("###") and set(re.findall(r"w\d\.", line)) - set(said)])

    def test_a_name_in_any_report_never_holds_its_merge(self):
        other = self.save("9", stands="finished", pr=test_asks.PR, reason="")
        engine = Engine(mock.Mock(), self.store, {}, mock.Mock(), budget_for=lambda run: 0.0)
        for files in self.reports(40):
            with self.subTest(files):
                self.gate(**files | {"pr_md": f"Title\n\nIt needs r/9 and {test_asks.PR}.\n"})
                self.assertEqual(open_decision(engine, {"repos": {"r": {}}}, other, test_asks.PR, ""), "")


if __name__ == "__main__":
    unittest.main()

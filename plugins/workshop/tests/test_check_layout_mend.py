"""A second check hears which line of its report is wrong, and mends the layout once: features/second_check.md."""

import isolation  # noqa: F401
import json
import random
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop.review import BLOCKING_SHAPED, BULLET, FINDING, LAYOUT, SHAPED, VERDICT, VERDICT_SHAPED, Fault, check_verdict, fenced, findings, headings, layout_fault, never_mended  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.store import run_from  # noqa: E402
from test_second_check import NOT_SAFE, SAFE, Checks  # noqa: E402

WORD = "zqxword"
MENDED_NOT_SAFE = "the mend changed more than the layout"
# For each rule of layout: a report that breaks it, and the line. None of them reads as both `SAFE` and blocking.
BROKEN = {
    "open_code": (f"## Findings\n\n``` {WORD}\n## Not tested\n\nVERDICT: SAFE\n", 3),
    "no_verdict": (f"## Findings\n\n{WORD}\n", 3),
    "two_verdicts": (f"## Findings\n\nVERDICT: NOT_SAFE\nVERDICT: {WORD}\n", 4),
    "verdict_word": (f"## Findings\n\nVERDICT: {WORD.upper()}\n", 3),
    "quoted_verdict": (f"## Findings\n\n## Not tested\n\nNothing.\n\nVERDICT: SAFE\n\n```\nVERDICT: {WORD.upper()}\n```\n", 10),
    "no_findings": (f"{WORD}\n\nVERDICT: NOT_SAFE\n", 3),
    "two_findings": (f"## Findings\n\n## Findings\n\n{WORD}\n\nVERDICT: NOT_SAFE\n", 3),
    "finding_form": (f"## Findings\n\n**F77 note:** {WORD}\n\nVERDICT: NOT_SAFE\n", 3),
    "other_heading": (f"## Findings\n\n### {WORD}\n\nVERDICT: NOT_SAFE\n", 3),
    "used_id": (f"## Findings\n\n### F77 note: a\n\n### F77 note: {WORD}\n\nVERDICT: NOT_SAFE\n", 5),
    "loose_text": (f"## Findings\n\n{WORD}\n\nVERDICT: NOT_SAFE\n", 3),
    "unfiled_blocking": (f"## Findings\n\n### F77 note: a\n\n- blocking: {WORD}\n\nVERDICT: NOT_SAFE\n", 5),
}
NOTE_ONLY = "## Findings\n\n### F1 note: a name\n\n## Not tested\n\nNothing.\n\nVERDICT: NOT_SAFE\n"
NO_LINE = "## Findings\n\n## Not tested\n\nNothing.\n"


class Mends(Checks):
    def checking(self):
        self.delivery()
        self.tick()

    def check(self):
        (found,) = self.checks()
        return found

    def sent(self):
        return [text for _, text in self.tools.prompts if "layout is wrong" in text]

    def no_verdict(self, check):
        self.assertEqual(check.stands, "stop")
        self.assertNotIn("verdict", self.verdicts()["o/r#9"])
        self.assertFalse((self.engine.store.files(self.run_()) / "second-check.md").exists())

    def write(self, text):
        check = self.check()
        path = self.engine.store.files(check) / "check.md"
        path.write_text(text, encoding="utf-8")
        self.tools.statuses[check.step_agent] = "idle"
        return path


class Named(unittest.TestCase):
    def test_each_rule_is_named_with_its_line(self):
        self.assertEqual(set(BROKEN), set(LAYOUT))
        for rule, (text, line) in BROKEN.items():
            with self.subTest(rule):
                self.assertEqual(layout_fault(text), Fault(rule, line))
                self.assertEqual(layout_fault(text).said, f"line {line}: {LAYOUT[rule]}.")

    def test_something_missing_is_at_the_last_line_and_a_blank_report_at_the_first(self):
        for text, fault in (("", Fault("no_verdict", 1)), ("\n\n\n", Fault("no_verdict", 1)), ("a\nb\n\nc\n", Fault("no_verdict", 4)), ("a\n\nVERDICT: SAFE\n\nb\n", Fault("no_findings", 5))):
            with self.subTest(text):
                self.assertEqual(layout_fault(text), fault)

    def test_a_sound_report_has_no_fault(self):
        for text in (SAFE, NOT_SAFE, NOTE_ONLY):
            self.assertIsNone(layout_fault(text))


class GoesBack(Mends):
    def test_a_layout_fault_goes_back_once_and_the_stop_names_the_mended_line(self):
        for rule, (text, line) in BROKEN.items():
            with self.subTest(rule):
                self.setUp()
                self.checking()
                before, started = len(self.tools.prompts), list(self.tools.started)
                check = self.report(text)
                said = f"line {line}: {LAYOUT[rule]}."
                self.assertEqual((check.stands, check.mend["rule"], check.mend["line"]), ("working", rule, line))
                self.assertEqual((len(self.tools.prompts), self.tools.started, len(self.tools.checkouts)), (before + 1, started, 1))
                (message,) = self.sent()
                (copy,) = [path for path in self.engine.store.files(check).glob("*check*.md") if path.read_text(encoding="utf-8") == text]
                for wanted in (said, str(copy), "Send the same report with the layout put right", "Don't run or read anything of the check again"):
                    self.assertIn(wanted, message)
                check = self.report(text)
                self.no_verdict(check)
                self.assertIn(f"gave no valid verdict: {said}", check.reason)
                self.assertEqual(len(self.sent()), 1)
                (event,) = self.kinds("layout_mend")
                self.assertEqual((event["rule"], event["line"], event["delivery"]), (rule, line, "DE-1"))
                everything = json.dumps([message.replace(str(copy), ""), check.reason, self.engine.store.history(), self.tools.notes, getattr(self.tools, "bodies", []), vars(self.source)], default=str)
                self.assertNotIn(WORD, everything.lower())
                self.assertNotIn("F77", everything)

    def test_a_mended_report_gives_its_verdict(self):
        for text, verdict in ((SAFE, "safe"), (NOT_SAFE, "not safe")):
            with self.subTest(verdict):
                self.setUp()
                self.checking()
                self.report(text.replace("## Findings", "# Findings"))
                self.assertEqual((self.report(text).stands, self.verdicts()["o/r#9"]["verdict"]), ("finished", verdict))

    def test_a_missing_verdict_line_counts_as_the_one_mend(self):
        self.checking()
        self.report(NO_LINE)
        check = self.report(BROKEN["loose_text"][0])
        self.no_verdict(check)
        self.assertIn(Fault("loose_text", 3).said, check.reason)
        self.assertEqual(len([text for _, text in self.tools.prompts if "set your report aside" in text]), 1)

    def test_a_second_blank_report_stops_the_run(self):
        self.checking()
        self.assertEqual(self.report("").stands, "working")
        check = self.report("")
        self.no_verdict(check)
        self.assertIn("line 1:", check.reason)

    def test_a_check_saved_by_an_older_workshop_gets_one_mend_at_most(self):
        for name, loops, sent in (("never asked", {}, 1), ("asked for its verdict line", {"second-check^": 1}, 0)):
            with self.subTest(name):
                self.setUp()
                self.checking()
                path = self.engine.store.path("repo", "check-DE-1")
                saved = json.loads(path.read_text(encoding="utf-8"))
                del saved["mend"]
                saved["loops"] |= loops
                self.assertEqual(run_from(json.dumps(saved), path).mend, {})
                path.write_text(json.dumps(saved), encoding="utf-8")
                check = self.report(NO_LINE)
                self.assertEqual((len(self.sent()), check.stands), (sent, "working" if sent else "stop"))

    def test_bytes_that_are_not_utf_8_stop_or_go_back(self):
        for name, data, stands in (("wrong layout", b"## Findings\n\n\xff\n", "working"), ("sound layout", SAFE.replace("The browser.", "\xff").encode("latin-1"), "stop")):
            with self.subTest(name):
                self.setUp()
                self.checking()
                self.write("").write_bytes(data)
                check = self.engine.advance(self.check())
                self.assertEqual(check.stands, stands)
                self.assertNotIn("verdict", self.verdicts()["o/r#9"])

    def test_a_checkout_that_moved_gets_no_mend(self):
        self.checking()
        check = self.check()
        check.start = "other"
        self.engine.save(check)
        check = self.report(NO_LINE)
        self.assertEqual((check.stands, self.sent()), ("stop", []))
        self.assertIn("moved to another commit", check.reason)


class NeverBack(Mends):
    def test_a_report_the_late_change_check_refuses_never_goes_back(self):
        def changed(folder, decoy):
            self.tools.turn_over = (folder / "check.md").stat().st_ctime
            self.change_later(folder / "check.md", NO_LINE + "\nmore\n")

        def report_link(folder, decoy):
            (folder / "check.md").unlink()
            (folder / "check.md").symlink_to(decoy / "check.md")

        def folder_link(folder, decoy):
            folder.rename(folder.with_name("moved"))
            folder.symlink_to(decoy)

        def folder_swap(folder, decoy):
            folder.rename(folder.with_name("moved"))
            decoy.rename(folder)

        def unread(folder, decoy):
            self.tools.turn_over = 0.0

        for swap, said in ((changed, "changed after its agent ended the turn"), (report_link, "is a link"), (folder_link, "is a link"), (folder_swap, "isn't the one the run started with"), (unread, "can't be read")):
            with self.subTest(swap.__name__):
                self.setUp()
                self.checking()
                folder = self.write(NO_LINE).parent
                decoy = folder.with_name("decoy")
                (decoy / "checkout").mkdir(parents=True)
                (decoy / "check.md").write_text(NO_LINE, encoding="utf-8")
                swap(folder, decoy)
                check = self.engine.advance(self.check())
                self.no_verdict(check)
                self.assertIn(said, check.reason)
                self.assertEqual((self.sent(), self.kinds("layout_mend")), ([], []))

    def test_a_mended_report_changed_after_its_turn_gives_no_verdict(self):
        self.checking()
        self.report(NO_LINE)
        path = self.write(SAFE)
        self.tools.turn_over = path.stat().st_ctime
        self.change_later(path, SAFE.replace("browser", "network"))
        check = self.engine.advance(self.check())
        self.no_verdict(check)
        self.assertIn("changed after its agent ended the turn", check.reason)

    def test_a_safe_with_a_blocking_line_stops_and_gives_a_line(self):
        body = "## Findings\n\n{}\n\n## Not tested\n\nNothing.\n\n{}\n"
        for name, finding, said, why in (
            ("a heading", "### F1 blocking: x", "VERDICT: SAFE", "Line 3 has such a finding."),
            ("a needs you heading", "### F1 needs you: x", "VERDICT: SAFE", "Line 3 has such a finding."),
            ("a bullet", "- blocking: x", "VERDICT: SAFE", "line 3: "),
            ("a bullet with an id", "- F1 needs you: x", "VERDICT: SAFE", "line 3: "),
            ("bold", "**F1 blocking:** x", "VERDICT: SAFE", "line 3: "),
            ("a bold verdict", "- **Blocking:** x", "**VERDICT: SAFE**", "line 9: "),
            ("a quoted verdict", "### F1 blocking: x", "> VERDICT: **SAFE**", "line 9: "),
            ("an HTML verdict", "### F1 blocking: x", "<b>Verdict:</b> safe", "line 9: "),
            ("a second verdict line", "### F1 blocking: x", "VERDICT: NOT_SAFE\nVERDICT: SAFE", "line 10: "),
            ("a path with no line", "### F1 (a.py) blocking: x", "VERDICT: SAFE", "line 3: "),
            ("a bullet and a path with no line", "- F1 (a.py) blocking: x", "VERDICT: SAFE", "line 3: "),
            ("a word after the id", "### F1 security blocking: x", "VERDICT: SAFE", "line 3: "),
            ("a bare path", "### F1 a.py:2 blocking: x", "VERDICT: SAFE", "line 3: "),
            ("a path in code braces", "### F1 `a.py:2` blocking: x", "VERDICT: SAFE", "line 3: "),
            ("a line in words", "### F1 (a.py, line 2) blocking: x", "VERDICT: SAFE", "line 3: "),
            ("the kind at the end", "1. **F1** the total is wrong, needs-you", "VERDICT: SAFE", "line 3: "),
            ("a quoted heading", "> #### [a.py] x: __BLOCKING__", "VERDICT: SAFE", "line 3: "),
            ("two paths", "### F1 (a.py:2) (b.py:3) blocking: x", "VERDICT: SAFE", "line 3: "),
            ("an id in words", "### Finding 1 (blocking): x", "VERDICT: SAFE", "line 3: "),
            ("another id", "### S1 blocking: x", "VERDICT: SAFE", "line 3: "),
            ("no id", "### x (blocking)", "VERDICT: SAFE", "line 3: "),
            ("no id and needs you", "### x (needs you)", "VERDICT: SAFE", "line 3: "),
            ("a severity in the body", "### SQL injection in a.py\n\nSeverity: blocking", "VERDICT: SAFE", "line 3: "),
            ("a row of a table", "| F1 | a.py:2 | blocking | x |", "VERDICT: SAFE", "line 3: "),
            ("angle brackets", "### F1 <blocking>: x", "VERDICT: SAFE", "line 3: "),
        ):
            with self.subTest(name):
                self.setUp()
                check = self.checked(body.format(finding, said))
                self.no_verdict(check)
                self.assertIn(why, check.reason)
                self.assertEqual(self.sent(), [])

    def test_a_safe_after_a_report_with_no_verdict_that_says_blocking_anywhere_is_refused(self):
        for finding in ("### S1 blocking: x", "### x (blocking)", "Severity: blocking", "| F1 | a.py:2 | needs you | x |"):
            with self.subTest(finding):
                self.setUp()
                self.checking()
                self.assertEqual(self.report(f"## Findings\n\n{finding}\n\n## Not tested\n\nNothing.\n").stands, "working")
                check = self.report(SAFE)
                self.no_verdict(check)
                self.assertIn(MENDED_NOT_SAFE, check.reason)

    def test_a_safe_that_says_nowhere_what_was_not_tested_never_goes_back(self):
        for name, text, sent in (("no heading", "# Findings\n\nVERDICT: SAFE\n", 0), ("a heading of another level", "## Findings\n\n# Not tested\n\nNothing.\n\n**VERDICT: SAFE**\n", 1)):
            with self.subTest(name):
                self.setUp()
                self.checked(text)
                self.assertEqual(len(self.sent()), sent)

    def test_a_mend_never_turns_a_doubt_into_a_safe(self):
        blocked = NOT_SAFE.replace("## Findings", "# Findings")
        for name, first, mended in (
            ("another verdict word", NOTE_ONLY.replace("VERDICT: NOT_SAFE", "**VERDICT: NOT_SAFE**"), SAFE),
            ("a blocking turned into a note", blocked.replace("NOT_SAFE", "UNKNOWN"), NOT_SAFE.replace("blocking", "note").replace("NOT_SAFE", "SAFE")),
            ("a NOT_SAFE whose finding lacks why it blocks", "## Findings\n\nx\n\n### F1 blocking: y\n\n## Not tested\n\nNothing.\n\nVERDICT: NOT_SAFE\n", "## Findings\n\n### F1 blocking: y\n\n## Not tested\n\nNothing.\n\nVERDICT: NOT_SAFE\n"),
        ):
            with self.subTest(name):
                self.setUp()
                self.checking()
                self.assertEqual(self.report(first).stands, "working")
                (copy,) = [path for path in self.engine.store.files(self.check()).glob("*check*.md") if not path.name.startswith("prompt-") and path.name != "check.md"]
                copy.write_text(SAFE, encoding="utf-8")  # the saved run holds what it said, so this changes nothing
                check = self.report(mended)
                self.no_verdict(check)
                self.assertIn(MENDED_NOT_SAFE, check.reason)


class Fails(Mends):
    def test_a_message_that_cant_be_sent_stops_with_the_line_and_is_not_tried_again(self):
        self.checking()
        self.tools.prompt_fails = "herdr is down"
        check = self.report(NO_LINE)
        self.no_verdict(check)
        self.assertIn(Fault("no_verdict", 5).said, check.reason)
        self.assertEqual(self.kinds("layout_mend"), [])
        self.tools.prompt_fails = ""
        self.tick()
        self.assertEqual(self.sent(), [])

    def test_a_gone_checker_stops_with_the_line(self):
        for name, mended in (("before the mend", False), ("during the mend", True)):
            with self.subTest(name):
                self.setUp()
                self.checking()
                if mended:
                    self.report(NO_LINE)
                else:
                    self.write(NO_LINE)
                check = self.check()
                self.tools.statuses[check.step_agent] = "gone"
                check = self.engine.advance(check)
                self.no_verdict(check)
                self.assertIn(Fault("no_verdict", 5).said, check.reason)

    def test_a_tick_killed_by_the_send_leads_to_no_second_mend_and_no_verdict(self):
        def before_the_copy(*args):
            raise KeyboardInterrupt

        def before_the_send(*args):
            raise KeyboardInterrupt

        def after_the_send(real):
            def send(*args):
                real(*args)
                raise KeyboardInterrupt

            return send

        quoted = BROKEN["quoted_verdict"][0]  # `check_verdict` alone would take this one
        for name, patched in (("before the copy", lambda: mock.patch.object(self.engine, "_new_turn", before_the_copy)), ("before the send", lambda: mock.patch.object(self.tools, "prompt", before_the_send)), ("after the send", lambda: mock.patch.object(self.tools, "prompt", after_the_send(self.tools.prompt)))):
            with self.subTest(name):
                self.setUp()
                self.checking()
                self.write(quoted)
                with patched(), self.assertRaises(KeyboardInterrupt):
                    self.engine.advance(self.check())
                self.engine = self.fresh_engine()
                self.tools.statuses[self.check().step_agent] = "idle"
                check = self.engine.advance(self.check())
                self.no_verdict(check)
                self.assertLessEqual(len(self.sent()), 1)
                self.assertIn(Fault("quoted_verdict", 10).said, check.reason)


def old_parsed(text):
    """`_parsed` and `findings` as they were, for the findings' ids, kinds and summaries."""
    lines = text.splitlines()
    marks = headings(lines)
    starts = [number for number, level, words in marks or [] if level == 2 and words.lower() == "findings"]
    if marks is None or len(starts) != 1:
        return None
    end = next((number for number, level, _ in marks if number > starts[0] and level == 2), len(lines))
    own = {number: FINDING.match(words) for number, level, words in marks if starts[0] < number < end and level == 3}
    code = fenced(lines)
    own |= {number: match for number in range(starts[0] + 1, end) if number not in code and (match := BULLET.match(lines[number]))}
    stray = {number for number in range(starts[0] + 1, end) if number not in code} | {number for number, _, _ in marks if not starts[0] < number < end}
    if any(SHAPED.match(lines[number]) for number in stray - set(own)):
        return None
    found = []
    for number in range(starts[0] + 1, end):
        if number in own:
            if not (match := own[number]) or any(f["id"] == match[1].upper() for _, f in found):
                return None
            found.append((number, {"id": match[1].upper(), "kind": match[3].lower(), "summary": match[4]}))
    return found, end, starts[0]


def old_check_verdict(text):
    lines = text.splitlines()
    code = fenced(lines)
    said = [line for number, line in enumerate(lines) if number not in code and VERDICT_SHAPED.match(line)]
    if len(said) != 1 or (parsed := old_parsed(text)) is None or not (given := VERDICT.fullmatch(said[0])) or given[1] not in ("SAFE", "NOT_SAFE"):
        return ""
    found, end, start = parsed
    own = {number for number, _ in found}
    loose = any(line.strip() and not line.startswith("VERDICT:") for line in lines[start + 1 : min(own, default=end)])
    unfiled = any(BLOCKING_SHAPED.match(lines[number]) for number in range(start + 1, end) if number not in code and number not in own)
    return "" if loose or unfiled else given[1]


PIECES = ("## Findings", "## Findings", "## findings", "# Findings", "## Not tested", "## Other", "### F1 blocking: a", "### F2 note: b", "### F1 note: c", "### F3 (a.py:2) needs you: d", "### Words", "- F4 (a.py:3) note: e", "- F5 blocking: f",
          "**F6 blocking:** g", "- blocking: h", "1. **Blocking** i", "- needs you: j", "Tried: k", "Some words.", "", "", "```", "```", "~~~", "VERDICT: SAFE", "VERDICT: NOT_SAFE", "VERDICT: PASS", "**VERDICT: SAFE**", "> VERDICT: NOT_SAFE", "VERDICT: SAFE  ")
SOUND = ("## Findings\n\n{}## Not tested\n\nNothing.\n\nVERDICT: {}\n", "## Findings\n{}VERDICT: {}\n")


def reports(count=4000):
    """Reports made from a fixed seed: loose lines, and near-sound ones so that many pass."""
    rng = random.Random(1586)
    for number in range(count):
        lines = [rng.choice(PIECES) for _ in range(rng.randint(0, 10))]
        if number % 2:
            yield "\n".join(lines) + "\n" * rng.randint(0, 1)
        else:
            yield rng.choice(SOUND).format("".join(f"{line}\n" for line in lines[:4]), rng.choice(("SAFE", "NOT_SAFE")))


class Rules(Mends):
    """Each rule on inputs made from a fixed seed."""

    def test_old_and_new_read_the_same_words_and_findings(self):
        words = set()
        for text in reports():
            old = old_parsed(text)
            new = findings(text)
            self.assertEqual(None if old is None else [f for _, f in old[0]], None if new is None else [{key: f[key] for key in ("id", "kind", "summary")} for f in new], text)
            self.assertEqual(check_verdict(text), old_check_verdict(text), text)
            words.add(check_verdict(text))
        self.assertEqual(words, {"", "SAFE", "NOT_SAFE"})

    def test_no_fault_has_text_of_the_report(self):
        rng, rules = random.Random(1587), set()
        for text in reports():
            marked = "\n".join(f"{line} {WORD}{rng.randint(0, 9)}" if rng.random() < 0.3 else line for line in text.replace("F1", "F98765").splitlines())
            if fault := layout_fault(marked):
                rules.add(fault.rule)
                self.assertEqual(fault.said, f"line {fault.line}: {LAYOUT[fault.rule]}.")
                self.assertTrue(1 <= fault.line <= max(1, len(marked.splitlines())), marked)
        self.assertGreater(len(rules), 9)

    def test_a_safe_with_a_blocking_finding_is_never_safe_and_never_goes_back(self):
        rng = random.Random(1588)
        for number in range(80):
            kind = rng.choice(("blocking", "needs you", "Blocking"))
            finding = rng.choice(("### F9 {}: x", "- F9 {}: x", "**F9 {}:** x", "**F9** (a.py:1) **{}**: x", "1. F9 {}: x", "> F9 {}: x", "| F9 | {} | x |")).format(kind)
            said = rng.choice(("VERDICT: {}", "**VERDICT: {}**", "> VERDICT: {}", "VERDICT: **{}**", "## Verdict: {}", "`VERDICT: {}`", "<b>VERDICT: {}</b>"))
            extra = rng.choice(("", "VERDICT: NOT_SAFE\n", "VERDICT: PASS\n"))
            findings_ = [finding, *rng.sample(("### F1 note: a", "Words.", "```\nrun\n```"), rng.randint(0, 2))]
            rng.shuffle(findings_)
            text = "## Findings\n\n" + "\n\n".join(findings_) + f"\n\n## Not tested\n\nNothing.\n\n{extra}{said.format(rng.choice(('SAFE', 'safe')))}\n"
            with self.subTest(number, text=text):
                self.assertTrue(never_mended(text))
                self.setUp()
                self.no_verdict(self.checked(text))
                self.assertEqual(self.sent(), [])

    def test_one_check_gets_one_mend_at_most(self):
        rng = random.Random(1589)
        pool = [text for text, _ in BROKEN.values()] + [NO_LINE, "", SAFE, NOT_SAFE, "## Findings\n\nVERDICT: SAFE\n"]
        for number in range(40):
            texts = [rng.choice(pool) for _ in range(4)]
            with self.subTest(number, texts=texts):
                self.setUp()
                self.checking()
                for text in texts:
                    if self.report(text).stands != "working":
                        break
                self.assertNotEqual(self.check().stands, "working")
                self.assertLessEqual(len([t for _, t in self.tools.prompts if "set your report aside" in t]), 1)
                self.assertLessEqual(len(self.kinds("layout_mend")), 1)


if __name__ == "__main__":
    unittest.main()

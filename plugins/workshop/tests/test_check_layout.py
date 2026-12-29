"""A checker tests the layout of its own report, and a stop names the same rule and line: features/second_check.md."""

import isolation  # noqa: F401
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop.review import BLOCKING_SHAPED, BULLET, FINDING, LAYOUT, SHAPED, VERDICT, VERDICT_SHAPED, check_verdict, fenced, findings, headings  # noqa: E402
from test_feature_commands import Configured  # noqa: E402
from test_features import run  # noqa: E402
from test_second_check import NOT_SAFE, SAFE, Checks  # noqa: E402

WORD = "zqxword"
BROKEN = [
    ("open_code", f"## Findings\n\n``` {WORD}\n## Not tested\n\nVERDICT: SAFE\n", 3),
    ("no_verdict", f"## Findings\n\n{WORD}\n\n```\nVERDICT: SAFE\n```\n", 7),
    ("no_verdict", "", 1),
    ("no_verdict", "\n\n\n", 1),
    ("two_verdicts", f"## Findings\n\nVERDICT: NOT_SAFE\nVERDICT: {WORD}\n", 4),
    ("verdict_word", f"## Findings\n\nVERDICT: {WORD.upper()}\n", 3),
    ("verdict_word", f"## Findings\n\n**VERDICT: SAFE** {WORD}\n", 3),
    *(("verdict_word", f"## Findings\n\n## Not tested\n\n{WORD}{gap}VERDICT: SAFE\n", 6) for gap in ("\f", "\v", "\x85", "\u2028")),
    ("quoted_verdict", f"{SAFE}\n```\nVERDICT: {WORD.upper()}\n```\n", 10),
    ("no_findings", f"{WORD}\n\nVERDICT: NOT_SAFE\n\n{WORD}\n", 5),
    ("two_findings", f"## Findings\n\n## Findings\n\n{WORD}\n\nVERDICT: NOT_SAFE\n", 3),
    ("finding_form", f"## Findings\n\n**F77 note:** {WORD}\n\nVERDICT: NOT_SAFE\n", 3),
    ("finding_form", f"## Findings\n\n## Not tested\n\n### F77 note: {WORD}\n\nVERDICT: NOT_SAFE\n", 5),
    ("other_heading", f"## Findings\n\n### {WORD}\n\nVERDICT: NOT_SAFE\n", 3),
    ("used_id", f"## Findings\n\n### F77 note: a\n\n### F77 note: {WORD}\n\nVERDICT: NOT_SAFE\n", 5),
    ("loose_text", f"## Findings\n\n{WORD}\udcff\n\nVERDICT: NOT_SAFE\n", 3),  # with a byte that isn't UTF-8
    ("unfiled_blocking", f"## Findings\n\n### F77 note: a\n\n- blocking: {WORD}\n\nVERDICT: NOT_SAFE\n", 5),
]
PIECES = ("## Findings", "## Findings", "# Findings", "## Not tested", "### F77 blocking: a", "### F2 note: b", "### F2 note: c", "### F3 (a.py:2) needs you: d", "### Words", "- F4 (a.py:3) note: e", "**F6 blocking:** f",
          "- blocking: g", "Tried: h", "Some words.", "", "```", "```", "VERDICT: SAFE", "VERDICT: NOT_SAFE", "VERDICT: PASS", "**VERDICT: SAFE**", "\fVERDICT: SAFE")


def reports(count):
    """Reports made from a fixed seed. Half are close to sound, so that many pass."""
    rng = random.Random(1586)
    for number in range(count):
        lines = [rng.choice(PIECES) + rng.choice(("", "", f" {WORD}")) for _ in range(rng.randint(0, 8))]
        yield "\n".join(lines) if number % 2 else "\n".join(["## Findings", *lines[:2], "## Not tested", "x", f"VERDICT: {rng.choice(('SAFE', 'NOT_SAFE'))}", ""])


def old_parsed(text):
    """`_parsed` before it named a fault. A copy, to hold the new one to the same answers."""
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
    ids = [match and match[1].upper() for _, match in sorted(own.items())]
    if any(SHAPED.match(lines[number]) for number in stray - set(own)) or None in ids or len(set(ids)) < len(ids):
        return None
    return ids, set(own), starts[0], end


def old_check_verdict(text):
    lines = text.splitlines()
    code = fenced(lines)
    said = [line for number, line in enumerate(lines) if number not in code and VERDICT_SHAPED.match(line)]
    if len(said) != 1 or (parsed := old_parsed(text)) is None or not (given := VERDICT.fullmatch(said[0])) or given[1] not in ("SAFE", "NOT_SAFE"):
        return ""
    _, own, start, end = parsed
    loose = any(line.strip() and not line.startswith("VERDICT:") for line in lines[start + 1 : min(own, default=end)])
    unfiled = any(BLOCKING_SHAPED.match(lines[number]) for number in range(start + 1, end) if number not in code and number not in own)
    return "" if loose or unfiled else given[1]


class Agrees(Configured, Checks):
    def setUp(self):
        Checks.setUp(self)
        Configured.setUp(self)

    def both(self, text):
        """What the command says of a report, asked twice, and the check once its turn has ended."""
        self.setUp()
        self.delivery()
        self.tick()
        (check,) = self.checks()
        path, sent = self.engine.store.files(check) / "check.md", len(self.tools.prompts)
        path.write_bytes(text.encode("utf-8", "surrogateescape"))
        before = path.read_bytes(), path.stat().st_mtime_ns, path.stat().st_ctime_ns
        said = run("check-layout", str(path))
        self.assertEqual(run("check-layout", str(path)), said)
        self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns, path.stat().st_ctime_ns), before)
        self.assertEqual([file for file in self.home.rglob("*.jsonl") if "check-layout" in file.read_text(encoding="utf-8")], [])
        self.tools.statuses[check.step_agent] = "idle"
        check = self.engine.advance(check)
        self.assertEqual(len(self.tools.prompts), sent)
        self.assertNotIn(WORD, check.reason.lower())
        self.assertNotIn("F77", check.reason)
        return said, check

    def test_each_rule_is_named_with_its_line_by_the_command_and_the_stop(self):
        self.assertEqual({rule for rule, _, _ in BROKEN}, set(LAYOUT))
        for rule, text, line in BROKEN:
            with self.subTest(rule, text=ascii(text)):
                said, check = self.both(text)
                self.assertEqual(said, (1, f"The layout is wrong at line {line}: {LAYOUT[rule]}.", ""))
                self.assertEqual(check.stands, "stop")
                self.assertIn(f"gave no valid verdict: line {line}: {LAYOUT[rule]}.", check.reason)
                self.assertNotIn("verdict", self.verdicts()["o/r#9"])

    def test_a_sound_report_passes_and_gives_its_verdict(self):
        for text, verdict in ((SAFE, "safe"), (NOT_SAFE, "not safe"), (SAFE.replace("browser", "\udcff"), "safe"), (SAFE.replace("\n\nVERDICT", "\rVERDICT"), "safe")):
            with self.subTest(ascii(text)):
                said, check = self.both(text)
                self.assertEqual((said, check.stands, self.verdicts()["o/r#9"]["verdict"]), ((0, "The layout is right.", ""), "finished", verdict))

    def test_a_safe_with_a_fault_of_content_passes_and_still_stops(self):
        for text in (SAFE.replace("\n\n##", "\n\n### F77 blocking: x\n\n##"), SAFE.replace("\n\n##", "\n\n### F77 needs you: x\n\n##"), "## Findings\n\nVERDICT: SAFE\n"):
            with self.subTest(ascii(text)):
                said, check = self.both(text)
                self.assertEqual((said[0], check.stands), (0, "stop"))
                self.assertIn("a SAFE needs nothing blocking", check.reason)
                self.assertNotIn("verdict", self.verdicts()["o/r#9"])

    def test_the_command_and_the_stop_agree_on_any_report(self):
        codes = []
        for text in reports(120):
            with self.subTest(ascii(text)):
                (code, said, _), check = self.both(text)
                codes.append(code)
                self.assertEqual(said.removeprefix("The layout is wrong at ") in check.reason, bool(code))
                self.assertEqual(any(rule in check.reason for rule in LAYOUT.values()), bool(code))
        self.assertEqual(set(codes), {0, 1})

    def test_a_report_that_cant_be_read_is_never_called_right(self):
        (loop := self.home / "loop.md").symlink_to(loop)
        for path in (self.home / "none.md", self.home, loop):
            code, said, failed = run("check-layout", str(path))
            self.assertEqual((code, said), (2, ""))
            self.assertRegex(failed, rf"^workshop: can't read {path}: .+$")

    def test_the_prompt_ends_on_the_command_with_the_full_path(self):
        self.delivery()
        self.tick()
        (check,) = self.checks()
        last = self.tools.prompts[-1][1].partition("As the last thing before you end your turn, ")[2]
        self.assertTrue(last.startswith(f"run `workshop check-layout {self.engine.store.files(check) / 'check.md'}`."), last)
        self.assertIn("Never change a finding, its kind or the verdict to get there.", last)


class OldAndNew(unittest.TestCase):
    def test_they_give_the_same_word_and_findings_on_any_report(self):
        words = set()
        for text in reports(4000):
            old, new = old_parsed(text), findings(text)
            self.assertEqual(None if new is None else [f["id"] for f in new], old and old[0], text)
            self.assertEqual(check_verdict(text), old_check_verdict(text), text)
            words.add(check_verdict(text))
        self.assertEqual(words, {"", "SAFE", "NOT_SAFE"})


if __name__ == "__main__":
    unittest.main()

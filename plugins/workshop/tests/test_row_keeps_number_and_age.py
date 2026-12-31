"""Each row of the board with a PR number or an age keeps both, at every width from the phone view up."""

import isolation  # noqa: F401
import random
import re
import sys
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from board_acceptance_world import DELIVERY, HOUR, NOW, OPERATE, REVIEW, World, url  # noqa: E402
from workshop import settle  # noqa: E402
from workshop.board import PANEL_WIDTH, PHONE_WIDTH, SHIPPED, Board  # noqa: E402
from workshop.boardview import FOR_DATA, HELD, MERGES_ITSELF, WITH_PRINCIPAL, WORK, Item, Span, change_of, columns, rows_under, since  # noqa: E402
from workshop.engine_base import BASES, SWEEPS, VERDICTS  # noqa: E402
from workshop.features import shipped  # noqa: E402
from workshop.store import Run  # noqa: E402

AT = 1794214800.0
WIDEST = 400  # nothing is cut here, so a row says all it has to say
WIDTHS = range(PHONE_WIDTH, 221)
LONG_REPO = "a-repository-with-a-very-long-name"
LONG_KEY = "a-markdown-work-item-key-as-long-as-a-title"
WIDE_KEY = "漢字" * 12
TITLE = "A title that goes on long past the room of any row " * 3 + "漢字" * 20
AGE = re.compile(r" (\d+[smhd])(?: ●| *)$")
RAN = re.compile(r"\bran (\d+[smhd])")
GROUPS = ("Needs you", WITH_PRINCIPAL, MERGES_ITSELF, HELD, "With agents", FOR_DATA, "Snoozed", "With people", "Done lately")


def clipped(text, width):
    """What the screen shows of a row."""
    used = 0
    for n, char in enumerate(text):
        used += columns(char)
        if used > width:
            return text[:n]
    return text


class EveryRow(World):
    extra = f'[operator]\nact = ["merge-finished", "merge"]\n[repos.r.without_me]\nmerge = ["S-low"]\n[repos.{LONG_REPO}]\npath = "/"'
    repo_extra = 'sweeps = { docs = "monthly", deps = "weekly" }'

    def setUp(self):
        super().setUp()
        live = mock.patch("workshop.owners.principal_live", return_value=True)
        live.start()
        self.addCleanup(live.stop)
        self.expected = set()  # the PR numbers that some row must show

        # PR rows
        self.listed(5001)
        self.listed(5002, repo=LONG_REPO, quiet=300)
        self.listed(5003, move="others", mine=True, state="awaiting review")
        self.listed(5004, move="done", state="merged", quiet=1)

        # run rows, with and without a PR
        self.row("101", stands="stop", reason="The tests fail.", quiet=30)
        self.row(LONG_KEY, stands="wait", reason="Pick one.")
        self.row(LONG_KEY + "-b", 5005, stands="stop", reason="The tests fail.")
        self.row(WIDE_KEY, 5006, stands="wait", reason="Pick one.")
        self.row("k" * 30, 5007, repo=LONG_REPO, stands="stop", reason="The tests fail.")
        self.row("102", 5008, stands="stop", reason_code="changed", reason="The proof's test run can't be trusted, as the files under it changed.")
        self.row("103", 5009, stands="stop", reason="The tests fail.", hold_reason="later, once the release is out")
        self.row("104", 5010, stands="working")
        self.row("105", 5011, stands="working", wake_at=self.now + HOUR, step_id="measure")
        snoozed = self.row("106", 5012, stands="stop", reason="The tests fail.")
        settle.put_aside(self.store, "r/106", self.now + 1000 * HOUR, change_of(snoozed))
        self.row("107", 5013, stands="finished", left_as="merged", quiet=2)
        self.row(LONG_KEY + "-c", 5014, stands="finished", left_as="merged", quiet=2)
        self.row("sweep-docs", stands="stop", sweeping="docs", reason="The sweep failed.")

        # merging by itself
        self.add("926", quiet=0.1, stands="finished", pr=url(926))
        (self.store.files(self.store.load("r", "926")) / "work-item.md").write_text(f"# 926: {TITLE}\n", encoding="utf-8")
        self.expected.add("926")
        self.log("926", "profiled", 0.1, cell="S-low", size="S", sized_by="label", risk="low", rated_by="label", decided="workshop", floor="")
        self.pr(926, mine=True, state="draft", title=TITLE)

        # a red base, a question from the Principal and a sweep that has run
        self.expected.add("5015")
        self.store.write(BASES, {url(5015): {"repo": LONG_REPO, "slug": "o/r", "branch": "main", "commit": "c1", "at": self.now, "red": ["a-check-with-a-long-name"], "red_at": self.now - 50 * HOUR, "done": True}})
        card = self.tmp / "card.md"
        card.write_text("Ask:Which of these two tables should hold every one of the widgets we make?\nWhy now: Two could hold them.\nOption 1: The old one.\nRecommendation: 1, it is there.\nHolds up: r/1 waits.\n", encoding="utf-8")
        self.assertEqual((found := self.cli("ask", str(card)))[0], 0, found[1])
        self.store.write(SWEEPS, {"r/docs": {"last": self.now - 100 * 24 * HOUR}})

        # Shipped lines, with a title from a run file and without one
        self.expected |= {"6001", "6002", "6003", "6004", "6005"}
        for number, key, repo in ((5013, "107", "r"), (5014, LONG_KEY + "-c", "r"), (6001, "201", "r"), (6002, LONG_KEY + "-d", "r"), (6003, WIDE_KEY + "-d", "r"), (6004, "k" * 30 + "-d", LONG_REPO), (6005, "202", LONG_REPO)):
            for kind, fields in (("claimed", {}), ("spent", {"step": "build", "usd": 12345.0, "tokens_in": 1, "tokens_out": 1, "minutes": 1.0}), ("finished", {"pr": url(number), "pipeline": "delivery"}), ("merged", {"by": "you", "approved": True})):
                self.log(key, kind, 1, repo=repo, **fields)

        self.now += 2 * HOUR  # past the real clock, which stamps the question
        self.store.write(VERDICTS, {"at": self.now - 60, "prs": {url(926): {"kind": "wait", "why": "another merge in this repo goes first"}}})

    def listed(self, number, repo="r", quiet=5.0, **fields):
        self.expected.add(str(number))
        self.pr(number, quiet=quiet, repo=repo, title=TITLE, **fields)

    def row(self, key, number=None, repo="r", quiet=5.0, step_id="build", **fields):
        pr = url(number) if number else ""
        if number:
            self.expected.add(str(number))
        run = Run(repo=repo, key=key, repo_path=str(self.tmp), base="main", pipeline={"name": "x", "steps": [{"id": step_id, "kind": "agent", "prompt": "build.md"}]}, pane=f"w{key}:p1", pr=pr, **fields)
        self.store.save(run)
        (self.store.files(run) / "work-item.md").write_text(f"# {key}: {TITLE}\n", encoding="utf-8")
        self.log(key, "claimed", quiet, repo=repo)
        return run

    def log(self, key, kind, hours_ago, repo="r", **fields):
        super().log(key, kind, hours_ago, **{"repo": repo, **fields})

    def drawn(self, board, tab, width):
        """Each row of a tab as a window that wide shows it, with what a click on it selects."""
        board.tab, board.framed, board.shown = tab, None, True
        room = board.list_width(width) if board.panelled(width) else width
        for line in board.build(width):
            ref = line.ref or next((span.action for span in line.spans if isinstance(span.action, tuple)), None)
            if ref:
                yield ref, clipped(line.text, room)

    def number(self, ref, text):
        if ref[0] == "#pr":
            return ref[1].rsplit("/", 1)[-1]
        if ref[0] == "#shipped":
            return found[1] if (found := re.search(r"#(\d+)", text)) else ""
        if ref[0].startswith("#") or not self.store.exists(*ref):
            return ""
        return self.store.load(*ref).pr.rsplit("/", 1)[-1]

    def test_every_row_keeps_its_pr_number_and_age_at_each_width(self):
        board = Board(self.engine, self.cfg, lambda: self.now)
        self.assertGreater(max(WIDTHS), PANEL_WIDTH)
        seen, headings = Counter(), set()
        for tab in (NOW, DELIVERY, REVIEW, OPERATE, SHIPPED):
            board.tab, board.framed, board.shown = tab, None, True
            headings |= {group for line in board.build(PHONE_WIDTH) for group in GROUPS if line.text.startswith(f"─ {group} ")}
            full = []
            for ref, text in self.drawn(board, tab, WIDEST):
                number = self.number(ref, text)
                age = (RAN if ref[0] == "#sweep" else AGE).search(text)
                if number:
                    self.assertRegex(text, rf"#{number}(?!\d)", f"tab {tab}, {ref}")
                    seen[number] += 1
                full.append((ref, number, age and age[1]))
                seen["ages"] += bool(age)
                seen["sweeps"] += ref[0] == "#sweep" and bool(age)
                seen["questions"] += ref[0] == "#ask" and bool(age)
            for width in WIDTHS:
                rows = list(self.drawn(board, tab, width))
                self.assertEqual([ref for ref, _ in rows], [ref for ref, _, _ in full], f"tab {tab}, width {width}")
                lost = []
                for (ref, text), (_, number, age) in zip(rows, full):
                    if number and not re.search(rf"#{number}(?!\d)", text):
                        lost.append(f"#{number}: {text!r}")
                    found = (RAN if ref[0] == "#sweep" else AGE).search(text)
                    if age and (not found or found[1] != age):
                        lost.append(f"age {age}: {text!r}")
                self.assertEqual(lost, [], f"tab {tab}, width {width}")
        self.assertEqual(headings, set(GROUPS))
        self.assertEqual({number for number in seen if number.isdigit()}, self.expected)
        self.assertGreater(seen["ages"], len(self.expected))
        self.assertTrue(seen["sweeps"])
        self.assertTrue(seen["questions"])


class AnyRow(unittest.TestCase):
    """The same rule on many generated rows."""

    def word(self, pick, low, high):
        return "".join(pick.choice("abk-漢") for _ in range(pick.randint(low, high)))

    def test_any_list_row_keeps_its_pr_number_and_age(self):
        pick = random.Random(1727)
        for case in range(3000):
            found = []
            for _ in range(pick.randint(1, 4)):
                number = pick.randint(1, 99999)
                name = pick.choice([f"{self.word(pick, 1, 40)}/{self.word(pick, 1, 60)} #{number}", f"{self.word(pick, 1, 60)}#{number}"])
                stamp = pick.choice(["2026-11-01T10:00:00Z", "2020-01-01T10:00:00Z"])
                found.append((Item((0, ""), "", ("stopped", "yellow"), name, self.word(pick, 0, 150), pick.choice(["", "you", self.word(pick, 1, 60)]), stamp, Span("●"), "Delivery", pr={"url": name}, number=pick.randint(0, 999), why=pick.choice(["", "waits for prod"]), marks=pick.choice(["", "(checks red) [reply, ci] "])), number))
            width = pick.randint(PHONE_WIDTH, 250)
            lines = [line for line in rows_under({"Needs you": [one for one, _ in found]}, width, AT, WORK) if line.pr]
            for line, (one, number) in zip(lines, found, strict=True):
                with self.subTest(case=case, width=width, name=one.name):
                    shown = clipped(line.text, width)
                    self.assertRegex(shown, rf"#{number}(?!\d)")
                    self.assertIn(f" {since(one.stamp, AT)} ●", shown)

    def test_any_shipped_line_keeps_its_pr_number(self):
        pick = random.Random(1728)
        for case in range(3000):
            number, width = pick.randint(1, 99999), pick.randint(PHONE_WIDTH, 250)
            row = shipped.Row(self.word(pick, 1, 60), self.word(pick, 1, 60), url(number), 0.0, self.word(pick, 0, 150), pick.choice([0.5, 1234567.0]), pick.random() < 0.5, pick.randint(0, 9999), "work item", pick.choice(["merged", "preprod"]), "")
            with self.subTest(case=case, width=width, name=row.name):
                self.assertRegex(clipped(shipped.line(row, set(), width).text, width), rf"#{number}(?!\d)")


if __name__ == "__main__":
    unittest.main()

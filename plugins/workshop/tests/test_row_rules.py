"""The rules of a board row and of a notice, each tried on many generated inputs."""

import isolation  # noqa: F401
import random
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_remind  # noqa: E402
from board_fakes import joined, pr  # noqa: E402
from test_board_regression import Standing, make  # noqa: E402
from workshop.board import NOW, REVIEW  # noqa: E402
from workshop.boardview import SIGNS, WHO_WIDTH, WHO_MOST, WORK, Item, Line, Span, cell, columns, item_row, only, rows_under, since, stale  # noqa: E402
from workshop.settle import SNOOZED  # noqa: E402

AT = 1794214800.0
ASK = "Ask: Which tax rate?\nWhy now: It matters.\nOption 1: Ten. Fine.\nRecommendation: 1, as it is fine.\n"
MARKS = ("", "(checks red) ", "[reply, ci] ", "(after 4, merge order) [conflict] ")
URL = "https://github.com/o/r/pull/"


def old_row(item, sizes, width):
    """A copy of `item_row` with no reason and no cut name or marks, to compare against."""
    who = sizes[1] if width >= WHO_WIDTH else 0
    number = f" {item.number or '':>{sizes[2]}}" if sizes[2] else ""
    room = width - sizes[0] - who - (25 if who else 24) - len(number)
    title = item.marks + item.title
    told = [Span(cell(item.who, who) + " ", item.owner)] if who else []
    age = Span(f"{since(item.stamp, AT):>4} ", stale(item.stamp, AT, WORK) if item.waiting else "dim")
    return Line([Span(f"{number} "), Span(SIGNS[item.kind] + " ", item.owner), Span(cell(item.status[0], 10) + " ", item.status[1]), Span(cell(item.name, sizes[0]) + " "), Span(cell(title, max(room, 1)) + " ", item.tone), *told, age, item.dot])


def word(pick, low, high, letters="abc -"):
    return "".join(pick.choice(letters) for _ in range(pick.randint(low, high)))


def item(pick, letters):
    """A row of any kind, and the end of its name that says which work it is."""
    repo, number = word(pick, 1, 60, "abc-"), pick.randint(1, 9999)
    name, kept = pick.choice([(f"{repo}/{number} #{number}", f"/{number} #{number}"), (f"{repo}#{number}", f"#{number}")])
    title = word(pick, 0, 150, letters)
    return Item((0, ""), "", (pick.choice(["held", "stopped", ""]), "yellow"), name, title, pick.choice(["", "you", word(pick, 1, 60)]), pick.choice(["", "2026-11-01T10:00:00Z", "2020-01-01T10:00:00Z"]), Span("●"), pick.choice(["Delivery", "Review", "Operate"]), pr={"url": "u"}, waiting=pick.random() < 0.5, number=pick.randint(0, 120), why=pick.choice(["", "waits for prod"]), marks=pick.choice(MARKS), titled=bool(title) and pick.random() < 0.7), kept


def sizes_of(items):
    return max(columns(i.name) for i in items), min(max(columns(i.who) for i in items), WHO_MOST), max((len(str(i.number)) for i in items if i.number), default=0)


class Rows(unittest.TestCase):
    def test_no_row_is_wider_than_the_list_and_each_keeps_its_number(self):
        pick = random.Random(1493)
        for case in range(2000):
            found, width = [item(pick, "ab 漢\x1b\u200b") for _ in range(pick.randint(1, 4))], pick.choice([pick.randint(1, 40), pick.randint(41, 220)])
            with self.subTest(case=case, width=width):
                lines = [line for line in rows_under({"Needs you": [one for one, _ in found]}, width, AT, WORK) if line.pr]
                self.assertLessEqual(max(columns(line.text) for line in lines), width)
                self.assertEqual(sum(line.text.endswith("●") for line in lines), len(found))
                if width >= 57:
                    for _, kept in found:
                        self.assertIn(kept, joined(lines))

    def test_a_narrow_list_drops_the_title_then_the_age_and_the_dot_last(self):
        one = Item((0, ""), "", ("stopped", "yellow"), "r", "Fix tax", "", "2026-11-01T10:00:00Z", Span("●"), "Delivery", pr={"url": "u"}, number=7)
        age, seen = since(one.stamp, AT), []
        for width in range(57, 0, -1):
            text = item_row(one, sizes_of([one]), width, AT).text
            self.assertTrue(text.endswith("●"), (width, text))
            seen.append(("F" in text or "…" in text, age in text, "stopped" in text))
        kept = [(True, True, True), (False, True, True), (False, False, True), (False, False, False)]
        self.assertEqual([one for n, one in enumerate(seen) if not n or one != seen[n - 1]], kept)

    def test_a_key_as_long_as_a_title_leaves_each_title_its_room(self):
        long, short = (Item((0, ""), "", ("stopped", "yellow"), name, "Fix the tax on a refund", "", "2026-11-01T10:00:00Z", Span("●"), "Delivery", pr={"url": name}, titled=True) for name in ("app/" + "a-key-" * 10, "app/12"))
        self.assertEqual(sum("Fix the tax" in line.text for line in rows_under({"Needs you": [long, short]}, 57, AT, WORK)), 2)

    def test_old_and_new_rows_agree(self):
        pick = random.Random(1494)
        for case in range(3000):
            found, width = [item(pick, "ab ")[0] for _ in range(pick.randint(1, 3))], pick.randint(1, 220)
            sizes = sizes_of(found)
            for one in found:
                one.why = ""
                old = old_row(one, sizes, width)
                who = sizes[1] if width >= WHO_WIDTH else 0
                number = sizes[2] + 1 if sizes[2] else 0
                if columns(old.text) > width or width - sizes[0] - who - (25 if who else 24) - number < 13:
                    continue  # the old row was too wide, or the name gives way
                if one.titled and columns(one.marks + one.title[:13]) > width - sizes[0] - who - (25 if who else 24) - number:
                    continue  # the marks give way
                with self.subTest(case=case, width=width, item=one):
                    self.assertEqual(item_row(one, sizes, width, AT).spans, old.spans)

    def test_a_saved_title_shows_beside_its_marks(self):
        pick = random.Random(1495)
        for case in range(3000):
            one, width = item(pick, "xyz")[0], pick.randint(57, 220)
            if not one.titled:
                continue
            text = item_row(one, sizes_of([one]), width, AT).text
            with self.subTest(case=case, width=width, item=one):
                self.assertIn(one.title[:1], text)
                self.assertIn(one.marks[:4], text)

    def test_a_reason_never_shortens_a_title_and_the_filter_reads_all_of_it(self):
        pick = random.Random(1556)
        for case in range(3000):
            one, width = item(pick, "ab ")[0], pick.randint(1, 220)
            one.who, one.why = "", ""
            sizes = sizes_of([one])
            without = item_row(one, sizes, width, AT)
            one.why = word(pick, 1, 80, "de ") + " end"
            row = item_row(one, sizes, width, AT)
            with self.subTest(case=case, width=width, item=one):
                self.assertLessEqual(columns(row.text), max(width, columns(without.text)))
                self.assertEqual(row.spans[:4], without.spans[:4])
                if len(without.spans) > 5:
                    title = without.spans[4].text.rstrip()
                    self.assertEqual(row.spans[4].text.rstrip(), title)
                for text in (one.why, one.title, one.name):
                    self.assertTrue(only([row], text.strip())[0].pr)


class Boards(Standing):
    def drawn(self, width):
        """The first line of each row on Now, in order."""
        self.board.tab, self.board.shown = NOW, True
        found = {}
        for line in self.board.lines(width):
            if line.ref:
                found.setdefault(line.ref, line)
        return found

    def generated(self, pick):
        runs, prs = [], []
        for n in range(1, pick.randint(2, 6)):
            url = f"{URL}{n}" if pick.random() < 0.6 else ""
            runs.append(make(str(n), pick.choice(["wait", "stop", "finished", "working"]), pr=url, opened=bool(url) and pick.random() < 0.5, reason=ASK))
            if url and pick.random() < 0.5:
                runs.append(make(f"reply-{n}", pick.choice(["wait", "stop"]), pr=url, replying=True, reason=ASK))
            if url and pick.random() < 0.5:
                prs.append(pr(url, number=n, mine=pick.random() < 0.7, state=pick.choice(["needs review", "draft", "changes requested"]), checks=pick.choice(["SUCCESS", "FAILURE"]), threads=pick.randint(0, 2)))
        return runs, prs

    def test_a_saved_title_changes_nothing_else_about_a_row(self):
        for seed in range(60):
            self.setUp()
            pick = random.Random(seed)
            runs, prs = self.generated(pick)
            self.put(*runs, prs=prs)
            width = pick.choice([57, 80, 120, 220])
            before, wide = self.drawn(width), self.drawn(220)
            for run in runs:
                (self.store.files(run) / "work-item.md").write_text(f"# {run.key}: Title of {run.key}\n", encoding="utf-8")
            after, titled = self.drawn(width), self.drawn(220)
            with self.subTest(seed=seed, width=width):
                self.assertEqual(list(after), list(before))
                for ref, line in before.items():
                    self.assertEqual(after[ref].spans[:4] + after[ref].spans[5:], line.spans[:4] + line.spans[5:])
                    marks = re.match(r"(\([^)]*\) )?(\[[^\]]*\] )?", wide[ref].spans[4].text)[0]
                    self.assertTrue(titled[ref].spans[4].text.startswith(marks), (marks, titled[ref].text))

    def test_the_filter_finds_a_row_by_a_repo_name_that_is_cut(self):
        run = make("1", "wait", reason=ASK)
        run.repo = "a-very-long-repository-name-here"
        self.put(run)
        self.board.tab, self.board.shown = NOW, True
        lines = self.board.lines(57)
        self.assertNotIn(run.repo, joined(lines))
        self.assertTrue([line for line in only(lines, run.repo) if line.ref])

    def test_a_snoozed_row_keeps_the_title_of_its_work_item(self):
        run = make("1", "wait", pr=f"{URL}1", reason=ASK)
        self.store.save(run)
        (self.store.files(run) / "work-item.md").write_text("# 1: Fix tax\n", encoding="utf-8")
        self.store.write(SNOOZED, {f"{URL}1": {"until": self.now + 10**7, "change": ""}})
        self.put(run, prs=[pr(f"{URL}1", mine=True, title="1 The PR heading")])
        self.board.tab, self.board.shown = REVIEW, True
        screen = joined(self.board.lines(160))
        self.assertIn("Snoozed", screen)
        self.assertIn("Fix tax", screen)


class Notices(unittest.TestCase):
    def test_each_wait_sends_one_notice_half_an_hour_after_it_began(self):
        for seed in range(30):
            pick = random.Random(seed)
            case = test_remind.Notices()
            case.setUp()
            at, expected, sent = test_remind.MONDAY_NINE + pick.randint(-86400, 86400), [], []
            title = pick.choice(["", "Fix tax", "word " * 40])
            for _ in range(pick.randint(1, 3)):
                stands = pick.choice(["stop", "wait"])
                run, began = case.stop(stands, case.ASK if stands == "wait" else "It broke.", at)
                if title:
                    case.titled(run, title)
                looks = [*sorted(began + pick.randint(0, 5400) for _ in range(6)), began + 5400]
                expected.append(next(now for now in looks if now - began >= 1800))
                for now in looks:
                    count = len(case.sent)
                    case.look(now)
                    sent += [now for heading, _ in case.sent[count:] if heading.startswith("r/7 ")]
                at = looks[-1] + 300
            with self.subTest(seed=seed):
                self.assertEqual(sent, expected)


if __name__ == "__main__":
    unittest.main()

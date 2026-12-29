import isolation  # noqa: F401
import random
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_engine_proof  # noqa: E402
from fakes import Case  # noqa: E402
from workshop import app_evidence, proof  # noqa: E402

HEAD = "| Criterion | Status | Evidence |\n|---|---|---|"
APP_HEAD = "| # | Criterion | Status | Capture | What was seen |"
FINDING = "| Finding | Tests |\n|---|---|\n| F1 | `test_one` |"
APP_FINDING = APP_HEAD + " Finding |\n|---|---|---|---|---|---|"
UNSEEN = ("not shown", "Not Shown", "**not shown**", "couldn't run", "`Couldn’t run`", "couldnt run", "_could not run_")
BARE = "B | fail | `y`"


def report(*lines):
    return "\n".join(["## Acceptance criteria", "", HEAD, *lines, ""])


def said(*lines):
    return "\n".join(["## Criteria", "", APP_HEAD, "|---|---|---|---|---|", "| 1 | Saves | shown | `save.png` | seen |", *lines, ""])


class FailedRows(Case):
    writes_notes = True
    to_proof, file, goes_back = test_engine_proof.Table.to_proof, test_engine_proof.Table.file, test_engine_proof.Table.goes_back

    def test_each_form_of_a_failed_row_goes_back_as_a_fault_in_the_work(self):
        forms = {"A": "failed", "B": "**Failed**", "C": "❌ fail", "D": "_fail_"}
        rows = "\n".join(f"| {name} | {status} | `x` |" for name, status in forms.items())
        self.assertEqual(proof.form_problems(report(rows)), [])
        told = self.goes_back(rows, form=False)
        for name in forms:
            self.assertIn(f"{name}: the row says fail.", told)

    def test_the_short_turn_tells_the_builder_how_to_end_the_table(self):
        self.to_proof(test_engine_proof.built(test_engine_proof.PASSING + "\nRun `a | b`."))
        self.assertIn("Leave a blank line after the table.", self.tools.prompts[-1][1])


class Forms(unittest.TestCase):
    def test_a_marked_or_unknown_status_stays_a_fault_of_form(self):
        for status in ("❓ unverified", "done", "failing", "fail (flaky)"):
            with self.subTest(status):
                self.assertEqual(len(proof.form_problems(report(f"| B | {status} | `y` |"))), 1)
        self.assertEqual(proof.form_problems(report("| B | unverified | `y` |")), [])

    def test_a_row_straight_after_a_table_row_counts_without_its_first_pipe(self):
        for name, lines in (("after a row", ["| A | pass | `x` |", BARE]), ("after the dashes", [BARE]), ("several", ["C | pass | `x`", BARE]), ("after a finding table", ["", FINDING, BARE])):
            with self.subTest(name):
                self.assertEqual(proof.table_problems(proof.criteria(report(*lines))), ["B: the row says fail."])

    def test_a_blank_line_or_prose_ends_the_table(self):
        for between in ("", "Prose."):
            with self.subTest(between):
                self.assertEqual([row["criterion"] for row in proof.criteria(report("| A | pass | `x` |", between, BARE))], ["A"])

    def test_prose_with_a_pipe_below_the_table_is_a_fault(self):
        for line in ("Run `a | b` to check.", r"Escaped \| pipe."):
            with self.subTest(line):
                self.assertEqual(len(proof.form_problems(report("| A | pass | `x` |", line))), 1)

    def test_a_not_shown_cell_in_a_finding_table_of_the_builder_stays_left_out(self):
        text = report("| A | pass | `x` |", "", "| Finding | Tests |", "|---|---|", "| F1 | not shown |")
        self.assertEqual([row["criterion"] for row in proof.criteria(text)], ["A"])


class AppRows(unittest.TestCase):
    def test_a_row_with_no_capture_counts_near_a_finding_column(self):
        for status in UNSEEN:
            row = f"| 1 | Saves | {status} | | |"
            verdict = "NOT_SHOWN" if "shown" in status.lower() else "COULD_NOT_RUN"
            for name, lines in (("one column more", ["", APP_FINDING, row + " F1 |"]), ("after a finding table", ["", FINDING, row])):
                with self.subTest(status=status, table=name):
                    self.assertEqual(app_evidence.route(said(*lines)), verdict)

    def test_such_a_row_with_no_criterions_number_is_a_problem(self):
        for number in ("", "9"):
            row = f"| {number} | Saves | not shown | | | F1 |"
            with self.subTest(number), tempfile.TemporaryDirectory() as captures:
                found = app_evidence.problems(said("", APP_FINDING, row), 1, Path(captures))
                self.assertIn(f"This row's # isn't a criterion's number: {row}", found)

    def test_another_row_of_a_finding_table_stays_left_out(self):
        text = said("", FINDING.replace("`test_one`", "fixed"))
        with tempfile.TemporaryDirectory() as captures:
            (Path(captures) / "save.png").write_bytes(b"png")
            self.assertEqual(app_evidence.problems(text, 1, Path(captures)), [])
        self.assertEqual(app_evidence.route(text), "PASS")


def old_table(text, heading, columns, others=True, **_):
    """The old copy of `proof.table`, for the test that old and new code agree."""
    lines = [line.strip() for line in proof.section(text, heading, blanks=True)]
    cells = [[cell.strip() for cell in proof.CELL.split(line.removeprefix("|").removesuffix("|"))] if line.startswith("|") else [] for line in lines]
    rows, header, found, left_out, other = [], columns, False, False, False
    for line, above, row, below in zip(lines, [[], *cells], cells, [*cells[1:], []]):
        names = [cell.strip("*`: ").lower() for cell in row]
        known = proof.HEADER <= set(names)
        starts = not above and proof._rule(below)
        if not row or known or starts:
            left_out = "finding" in names and proof._rule(below)
            other = starts and not known
        if known:
            header, found = names, found or names == columns
        if not row or proof._rule(row) or (other and not others) or ((known or left_out) and not any(map(proof.NOT_PASSED.fullmatch, row))):
            continue
        named = dict(zip(reversed(header), reversed([*row, *[""] * len(header)][: len(header)])))
        rows.append((line, [*(named.get(name, "") for name in columns), *row[len(header):]]))
    return rows if found else None


class Properties(unittest.TestCase):
    def test_a_failed_status_never_passes_and_is_never_a_fault_of_form_alone(self):
        rng = random.Random(1682)
        marks = ["", " ", *"*_`~()[]:.!-", "❌", "✖️", "🔴", "**", "__"]
        for _ in range(500):
            word = "".join(rng.choice((c, c.upper())) for c in rng.choice(("fail", "failed")))
            status = "".join([*rng.choices(marks, k=rng.randrange(3)), word, *rng.choices(marks, k=rng.randrange(3))])
            others = rng.sample(["| A | pass | `x` |", "| C | pass | |", "| D | done | |"], rng.randrange(3))
            text = report(*others, f"| B | {status} | `y` |")
            self.assertEqual(proof.form_problems(text), [], status)
            self.assertIn("B: the row says fail.", proof.proof_problems(text), status)

    def test_a_row_reads_the_same_without_its_first_pipe(self):
        rng = random.Random(1682)
        statuses = ["pass", "fail", "**Failed**", "done", "", "shown", *UNSEEN]

        def read(text, captures):
            rows = [{**row, "line": ""} for row in proof.criteria(text, "criteria") or []]
            found = [re.sub(r"number: .*", "number", line) for line in app_evidence.problems(text, 3, captures)]
            return rows, found, app_evidence.route(text)

        with tempfile.TemporaryDirectory() as folder:
            for _ in range(300):
                lines = [APP_HEAD, "|---|---|---|---|---|"]
                if rng.random() < 0.3:
                    lines += ["| Finding | Tests |", "|---|---|"]
                lines += [f"| {rng.choice('1239')} | Saves | {rng.choice(statuses)} | `a.png` | seen |" for _ in range(rng.randrange(1, 5))]
                bare = [lines[0], *(line[1:].strip().removesuffix(rng.choice(("|", ""))) if rng.random() < 0.6 else line for line in lines[1:])]
                whole, cut = ("\n".join(["## Criteria", *version]) for version in (lines, bare))
                self.assertEqual(read(cut, Path(folder)), read(whole, Path(folder)), cut)

    def test_a_report_with_none_of_the_new_forms_reads_as_before(self):
        rng = random.Random(1682)

        def readings(text, captures):
            return proof.criteria(text, "criteria"), app_evidence.problems(text, 2, captures), app_evidence.route(text)

        def as_before(call):
            with mock.patch.object(proof, "table", old_table), mock.patch.object(app_evidence, "table", old_table):
                return call()

        with tempfile.TemporaryDirectory() as folder:
            for _ in range(500):
                statuses = ["pass", "fail", "**FAIL**", "unverified", "❓ unverified", "done", "", "shown"]
                others = [HEAD, APP_HEAD, "|---|---|---|---|---|", "", "Prose.", "Prose | with a pipe.", "B | fail | `y`"]
                if rng.random() < 0.5:  # never both, as the two readers differ on a `not shown` near a `Finding` column
                    statuses += UNSEEN
                else:
                    others += [FINDING, APP_FINDING]
                lines = []
                for _ in range(rng.randrange(12)):
                    status = rng.choice(statuses)
                    line = rng.choice([*others, f"| A | {status} | `x` |", f"| {rng.choice('129')} | Saves | {status} | `a.png` | seen |"])
                    if line.startswith(("|", "## ")) or not (lines and lines[-1].startswith("|")):  # the two readers differ on a bare row below a row
                        lines += line.split("\n")
                text = "\n".join(["## Criteria", *lines])
                call = lambda: readings(text, Path(folder))  # noqa: B023, E731
                self.assertEqual(call(), as_before(call), text)
                built = text.replace("## Criteria", "## Acceptance criteria")
                rows = proof.criteria(built)
                self.assertEqual(rows, as_before(lambda: proof.criteria(built)), text)
                failed = any(row["status"] == "fail" for row in rows or [])
                self.assertEqual(proof.form_problems(built), [] if failed else proof.table_problems(rows), text)


if __name__ == "__main__":
    unittest.main()

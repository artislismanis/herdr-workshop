"""The list leaves out follow-up work items, and always finds a free number: features/asks.md."""

import isolation  # noqa: F401
import json
import random
import shutil
import signal
import unittest
from pathlib import Path
from unittest import mock

import test_asks as base
from workshop import __main__ as cli
from workshop import followups
from workshop.features import asks
from workshop.store import Store

PLUGIN = Path(__file__).resolve().parents[1]
HELD = {"ask": "Which?", "why_now": [], "options": [], "picked": None, "why": "", "holds_up": "r/1"}


def follow_up(number, title):
    return {"number": number, "repo": "r", "key": "1", "state": "waiting", "finding": "f", "title": title, "problem": "It grows.", "where": "", "fix": "Trim it.", "test": "One.", "size": "S"}


def row(number):
    return {"number": number, "since": "2026-11-01T00:00:00Z"}


def card(number):
    return row(number) | {"card": HELD}


def within(seconds):
    def expired(*_):
        raise TimeoutError("no free number was found")

    signal.signal(signal.SIGALRM, expired)
    signal.alarm(seconds)


class Numbers(unittest.TestCase):
    setUp, save, stop, pr = base.Listed.setUp, base.Listed.save, base.Listed.stop, base.Listed.pr
    run_main, listed, only, decided = base.Listed.run_main, base.Listed.listed, base.Listed.only, base.Listed.decided

    def ask(self):
        (self.tmp / "card.md").write_text(base.PRINCIPAL, encoding="utf-8")
        code, out, err = self.run_main("ask", str(self.tmp / "card.md"))
        self.assertEqual(code, 0, err)
        return int(out.split()[-1].rstrip("."))

    def saved(self):
        return (cli.state_root() / "asks.json").read_bytes()

    def write_rows(self, rows, **state):
        (cli.state_root() / "asks.json").write_text(json.dumps({"rows": rows, "next": 1} | state), encoding="utf-8")

    def test_a_waiting_draft_is_left_off_beside_an_open_question(self):
        self.store.write(followups.STATE, {"drafts": [follow_up(4, "Trim the log")]})
        self.ask()
        self.assertEqual(self.only()["kind"], "lead")
        _, out, _ = self.run_main("needs-you")
        self.assertIn("Which table holds widgets?", out)
        self.assertNotIn("Trim the log", out)

    def test_follow_ups_lists_files_and_skips_by_its_own_number_and_catch_up_counts_them(self):
        self.store.write(followups.STATE, {"drafts": [follow_up(4, "Trim the log"), follow_up(5, "Cap the cache")]})
        _, out, _ = self.run_main("follow-ups")
        self.assertIn("Trim the log", out)
        self.assertIn("Cap the cache", out)

        def filed(engine, cfg, state, one):
            one.update(state="filed", work_item="7")
            engine.store.write(followups.STATE, state)
            return "filed"

        with mock.patch("workshop.followups.file_one", side_effect=filed):
            self.assertEqual(self.run_main("follow-ups", "file", "4")[0], 0)
        self.assertEqual(self.run_main("follow-ups", "skip", "5")[0], 0)
        self.assertEqual([d["state"] for d in self.store.read(followups.STATE)["drafts"]], ["filed", "skipped"])
        self.assertEqual([(e["decision"], e["choice"], e["ask"], "place" in e) for e in self.decided()], [(4, "file", "File a follow-up work item: Trim the log?", False), (5, "skip", "File a follow-up work item: Cap the cache?", False)])
        self.assertIn("Follow-up work items: 1 filed, 1 skipped.", self.run_main("catch-up")[1])

    def test_a_skip_of_a_refused_draft_is_counted(self):
        self.store.write(followups.STATE, {"drafts": [follow_up(4, "Trim the log") | {"state": "refused"}]})
        self.assertEqual(self.run_main("follow-ups", "skip", "4")[0], 0)
        self.assertIn("Follow-up work items: 1 skipped.", self.run_main("catch-up")[1])

    def test_a_full_list_gives_1000(self):
        state = {"rows": {f"lead|{n}|x": card(n) for n in range(1, 1000)}, "next": 500}
        within(5)
        self.addCleanup(signal.alarm, 0)
        self.assertEqual(asks.give_number(state), 1000)

    def test_a_free_number_up_to_999_is_used_even_after_1000(self):
        rows = {f"lead|{n}|x": card(n) for n in range(1, 1000) if n != 41}
        state = {"rows": rows, "next": 500}
        self.assertEqual(asks.give_number(state), 41)
        rows["lead|41|x"] = card(41)
        rows["lead|1000|x"] = card(asks.give_number(state))
        del rows["lead|7|x"]
        self.assertEqual(asks.give_number(state), 7)

    def test_no_two_open_decisions_share_a_number(self):
        """A rule that always holds, over `ask`, drops and reads of a list that starts almost full."""
        within(120)
        self.addCleanup(signal.alarm, 0)
        for seed in range(5):
            with self.subTest(seed=seed):
                draw = random.Random(seed)
                shutil.rmtree(self.store.root, ignore_errors=True)
                self.store = Store(cli.state_root())
                self.write_rows({f"lead|{n}|x": card(n) for n in range(1, 996)}, next=draw.randint(1, 999))
                asked = []
                for step in range(40):
                    move = draw.choice(["ask", "ask", "drop", "stop", "read"])
                    if move == "ask":
                        asked.append(self.ask())
                    elif move == "drop" and asked:
                        self.assertEqual(self.run_main("ask", "drop", str(asked.pop(draw.randrange(len(asked)))))[0], 0)
                    elif move == "stop":
                        self.stop(str(step))
                    else:
                        self.listed()
                    numbers = [one["number"] for one in json.loads(self.saved())["rows"].values()]
                    self.assertEqual(len(numbers), len(set(numbers)))
                numbers = [one["number"] for one in self.listed()]
                self.assertEqual(len(numbers), len(set(numbers)))

    def test_a_read_drops_the_old_rows_of_drafts_alone_and_a_second_read_changes_nothing(self):
        """The same result when run twice, on many saved files."""
        for seed in range(15):
            with self.subTest(seed=seed):
                draw = random.Random(seed)
                shutil.rmtree(self.store.root, ignore_errors=True)
                self.store = Store(cli.state_root())
                numbers = iter(draw.sample(range(1, 1000), 20))
                self.stop("1")
                [run] = self.listed()
                kept = json.loads(self.saved())["rows"]
                [ident] = kept
                kept = {ident: kept[ident] | {"number": next(numbers)}} | {f"lead|{n}|x": card(n) for n in (next(numbers) for _ in range(draw.randint(0, 4)))}
                old = {f"follow|{n}": row(next(numbers)) for n in range(draw.randint(1, 8))}
                self.write_rows(old | kept)
                self.store.write(followups.STATE, {"drafts": [follow_up(n, "Trim") for n in range(draw.randint(0, 8))]})
                first = self.listed()
                self.assertEqual(sorted(one["number"] for one in first), sorted(one["number"] for one in kept.values()), run)
                self.assertEqual({key: one["number"] for key, one in json.loads(self.saved())["rows"].items()}, {key: one["number"] for key, one in kept.items()})
                before = self.saved()
                self.assertEqual([one["number"] for one in self.listed()], [one["number"] for one in first])
                self.assertEqual(self.saved(), before)

    def test_the_prompt_and_the_page_send_the_reader_to_follow_ups(self):
        prompt = (PLUGIN / "principal-chat.md").read_text(encoding="utf-8").partition("## Follow-up work items")[2].partition("\n## ")[0]
        page = (PLUGIN / "workshop/features/asks.md").read_text(encoding="utf-8")
        self.assertIn("`workshop needs-you` leaves them out.", prompt)
        self.assertNotIn("on the list", prompt)
        self.assertIn("`workshop follow-ups` lists those that wait", page)
        self.assertNotIn("and a follow-up work item", page)


if __name__ == "__main__":
    unittest.main()

"""The list leaves out follow-up work items, and always finds a free number: features/asks.md."""

import isolation  # noqa: F401
import json
import random
import re
import shutil
import signal
import time
import unittest
from pathlib import Path
from unittest import mock

import test_asks as base
from fakes import FakeTools
from workshop import __main__ as cli
from workshop import boardview, followups
from workshop.engine import Engine
from workshop.features import asks
from workshop.store import Store, by_run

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

    def fake_clock(self):
        """The time each command then reads, as a list of one to change."""
        clock, real = [5_000_000.0], cli.Engine

        def engine(*args, **kwargs):
            made = real(*args, **kwargs)
            made.clock = lambda: clock[0]
            return made

        fake = mock.patch.object(cli, "Engine", side_effect=engine)
        fake.start()
        self.addCleanup(fake.stop)
        return clock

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
                    move = draw.choice(["ask", "ask", "drop", "stop", "read", "change"])
                    if move == "ask":
                        asked.append(self.ask())
                    elif move == "drop" and asked:
                        self.assertEqual(self.run_main("ask", "drop", str(asked.pop(draw.randrange(len(asked)))))[0], 0)
                    elif move == "stop":
                        self.stop(str(step))
                    elif move == "change" and (runs := self.store.all()):
                        self.titled(draw.choice(runs).key, f"Plan {step}")
                        self.listed()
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

    def titled(self, key, title):
        (self.store.files(self.store.find(f"r/{key}")) / "work-item.md").write_text(f"# {key}: {title}\n", encoding="utf-8")

    def renumbered(self):
        return [(e["was"], e["decision"], e["item"], e["changed"]) for e in self.store.history() if e["type"] == "renumbered"]

    def test_a_change_gives_a_new_number_and_leaves_the_rest_of_the_decision(self):
        self.stop("1")
        self.stop("2")
        self.titled("1", "Fix it")
        [run] = [run for run in self.store.all() if run.key == "1"]
        self.store.write("snoozed.json", {"r/1": {"until": 2**40, "change": boardview.change_of(run)}})
        before = self.listed()
        self.titled("1", "Drop it")
        after = self.listed()
        self.assertEqual([[one["ref"] for one in found] for found in (before, after)], [["r/2", "r/1"]] * 2)  # a snoozed one comes last
        [(was, now)] = [(old, new) for old, new in zip(before, after) if old["number"] != new["number"]]
        self.assertEqual({key for key in was if was[key] != now[key]}, {"number", "title"})
        self.assertEqual(self.renumbered(), [(was["number"], now["number"], "r/1", ["title"])])
        self.assertEqual([one["number"] for one in json.loads(self.saved())["rows"].values() if one["number"] == was["number"]], [])
        saved = self.saved()
        self.assertEqual((self.listed(), self.saved(), len(self.renumbered())), (after, saved, 1))

    def test_what_waits_on_a_decision_gives_it_no_new_number(self):
        self.stop("1")
        number = self.only()["number"]
        self.save("2", stands="working", waits_on="1", wake_at=1e12, reason="")
        one = self.only()
        self.assertEqual((one["number"], self.renumbered()), (number, []))
        self.assertIn("r/2", one["holds_up"])

    def test_a_question_that_was_dropped_or_answered_rests_its_number_for_a_day(self):
        clock = self.fake_clock()
        for end in (("ask", "drop"), ("decide",)):
            number = self.ask()
            self.assertEqual(self.run_main(*end, str(number), *["yes"] * (end[0] == "decide"))[0], 0)
            for later, free in ((0, False), (-9 * asks.RESTS, False), (asks.RESTS - 1, False), (asks.RESTS, True)):
                state = json.loads(self.saved()) | {"next": number}
                self.assertEqual(asks.give_number(state, clock[0] + later) == number, free, (end, later))

    def after_a_rest(self, clock, times):
        """The number a new stop gets on an almost full list, at the last of `times` after number 999 left it. The list is read at each one."""
        shutil.rmtree(self.store.root, ignore_errors=True)
        self.store = Store(cli.state_root())
        self.write_rows({f"lead|{n}|x": card(n) for n in range(1, 1000)})
        self.assertEqual(self.run_main("ask", "drop", "999")[0], 0)
        start = clock[0]
        for later in times:
            clock[0] = start + later
            self.listed()
        self.write_rows(**json.loads(self.saved()) | {"next": 999})
        self.stop("1")
        [number] = [one["number"] for one in self.listed() if one["ref"] == "r/1"]
        return number

    def test_a_new_stop_takes_a_number_once_its_day_of_rest_is_over(self):
        clock, day = self.fake_clock(), asks.RESTS
        for times, number in (((0,), 1000), ((day - 1,), 1000), ((day,), 999)):
            with self.subTest(times=times):
                self.assertEqual(self.after_a_rest(clock, times), number)

    def test_a_clock_that_moves_back_makes_a_rest_no_shorter_and_ends_it_a_day_later(self):
        clock, day = self.fake_clock(), asks.RESTS
        cases = {
            "back": ((-9 * day,), 1000),
            "back, less than a day ago": ((-9 * day, -8 * day - 1), 1000),
            "back, a day ago": ((-9 * day, -8 * day), 999),
            "back, then right again": ((-9 * day, 1), 1000),
            "back, right again, then back once more": ((-9 * day, 1, -1), 1000),
            "back, right again, and a day over": ((-9 * day, 1, day), 999),
        }
        for name, (times, number) in cases.items():
            with self.subTest(name):
                self.assertEqual(self.after_a_rest(clock, times), number)

    def test_an_almost_full_list_with_resting_numbers_goes_past_999(self):
        state = {"rows": {f"lead|{n}|x": card(n) for n in range(1, 999)}, "next": 999, "closed": {"999": {"at": 100.0, "ident": "run|r/1|1", "read": {}, "called": ""}}}
        self.assertEqual(asks.give_number(state, 200.0), 1000)
        self.assertEqual(asks.give_number(state | {"next": 999}, 100.0 + asks.RESTS), 999)

    def test_a_board_with_older_files_moves_no_number_back(self):
        self.stop("1")
        self.titled("1", "Fix it")
        engine = Engine(FakeTools(self.tmp), self.store, None, None)
        cfg = {"repos": {"r": {}}}

        def seen():
            events = self.store.history()
            standing = boardview.Standing.of(self.store, engine.reviewable, time.time())
            return asks.Seen(standing, self.store.all(), events, by_run(events), [])

        old = self.only()["number"]
        real = asks.run_title
        self.titled("1", "Drop it")
        new = self.only()["number"]
        saved = self.saved()
        with mock.patch.object(asks, "run_title", side_effect=lambda *_: "Fix it" if stale[0] else real(*_)):
            listing = asks.listing
            stale = [True]

            def fresh(*args, **kwargs):
                stale[0] = len(args) > 2
                return listing(*args, **kwargs)

            with mock.patch.object(asks, "listing", side_effect=fresh):
                [one] = asks.listing(engine, cfg, seen())
        self.assertEqual((one.number, self.saved()), (old, saved))
        [one] = asks.listing(engine, cfg, seen())
        self.assertEqual(one.number, new)

    def test_the_board_gives_a_change_it_reads_first_the_number_the_list_then_has(self):
        self.stop("1")
        self.titled("1", "Fix it")
        old = self.only()["number"]
        self.titled("1", "Drop it")
        events = self.store.history()
        engine = Engine(FakeTools(self.tmp), self.store, None, None)
        [one] = asks.listing(engine, {"repos": {"r": {}}}, asks.Seen(boardview.Standing.of(self.store, engine.reviewable, time.time()), self.store.all(), events, by_run(events), []))
        self.assertNotEqual(one.number, old)
        self.assertEqual(self.only()["number"], one.number)

    def test_a_title_beside_the_number_is_short_and_hides_its_tokens(self):
        self.stop("1")
        self.titled("1", " ".join(["ghp_" + "a1B2" * 9, *(f"word{n}" for n in range(20))]))
        title = self.only()["title"]
        self.assertEqual(len(title.split()), 12)
        self.assertNotIn("ghp_", title)
        self.assertRegex(self.run_main("needs-you")[1], rf"(?m)^     r/1 \[\w{{8}}\]: {re.escape(title)}$")

    def test_the_prompt_and_the_page_send_the_reader_to_follow_ups(self):
        prompt = (PLUGIN / "principal-chat.md").read_text(encoding="utf-8").partition("## Follow-up work items")[2].partition("\n## ")[0]
        page = (PLUGIN / "workshop/features/asks.md").read_text(encoding="utf-8")
        self.assertIn("`workshop needs-you` leaves them out.", prompt)
        self.assertNotIn("on the list", prompt)
        self.assertIn("`workshop follow-ups` lists those that wait", page)
        self.assertNotIn("and a follow-up work item", page)


if __name__ == "__main__":
    unittest.main()

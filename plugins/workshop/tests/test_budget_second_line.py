"""A run stops once for its spend, at twice its first budget, and only the person clears that stop: docs/reference/cost-and-trust.md, "Cost"."""

import isolation  # noqa: F401
import json
import random
import unittest
from unittest import mock

import test_principal_words
from cli_patch import cli_patch
from test_engine_safety import Priced
from test_note import NEW, PLAIN
from workshop.features import ladder
from workshop.sources import Comment
from workshop.tick import advance_all

NOTICES = ("Workshop: DE-1 past 80% of its budget", "Workshop: DE-1 past its budget")
AGENT = {"kind": "agent", "prompt": "build.md"}


def steps(count):
    return {"name": "x", "steps": [{**AGENT, "id": f"s{number}"} for number in range(count)]}


class SecondLine(Priced):
    def begin(self, count=9):
        return self.engine.start("repo", "DE-1", self.root, "main", steps(count), self.source)

    def ends(self, run, price):
        self.price = price
        return self.finish_agent(run, run.step_agent or run.agent, run.current["id"])

    def notices(self):
        return [self.tools.notes.count(note) for note in NOTICES]

    def spend_waits(self, run):
        return [e for e in self.events(run, "wait") if e["reason_code"] == "budget"]

    def test_it_passes_the_first_budget_and_stops_at_twice_that(self):
        run = self.ends(self.begin(), 11.0)
        run = self.ends(run, 11.0)
        self.assertEqual((run.stands, run.current["id"], self.notices()), ("working", "s2", [0, 1]))
        self.assertEqual([e["limit"] for e in self.events(run, "budget")], [20])
        run = self.ends(run, 11.0)
        self.assertEqual((run.stands, self.notices(), len(self.events(run, "budget"))), ("working", [0, 1], 1))
        run = self.ends(run, 11.0)
        self.assertEqual((run.stands, run.current["id"], run.reason[:21]), ("wait", "s3", "It has spent $44.00, "))
        self.assertEqual(self.notices(), [0, 1])

    def test_the_80_percent_notice_comes_once_ahead_of_the_other(self):
        run = self.ends(self.begin(), 17.0)
        run = self.ends(run, 1.0)
        self.assertEqual(self.notices(), [1, 0])
        run = self.ends(run, 2.0)
        self.ends(run, 1.0)
        self.assertEqual(self.notices(), [1, 1])

    def test_it_stops_at_exactly_twice_and_not_a_cent_short(self):
        for last, stands in ((20.0, "wait"), (19.99, "working")):
            with self.subTest(last=last):
                self.setUp()
                run = self.ends(self.ends(self.begin(), 20.0), last)
                self.assertEqual(run.stands, stands)

    def test_the_stop_names_the_steps_from_where_the_verdict_sends_the_work_back(self):
        pipeline = steps(4)
        pipeline["steps"][2].update(verdict=["CHANGES_NEEDED"], then={"CHANGES_NEEDED": {"goto": "s1", "max": 3}})
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)
        run = self.ends(self.ends(run, 1.0), 1.0)
        self.price = 45.0
        run = self.finish_agent(run, run.step_agent or run.agent, "s2", "VERDICT: CHANGES_NEEDED\n")
        self.assertEqual(run.reason, "It has spent $47.00, at least twice its first budget of $20.00. Spend by step: s2 $45.00, s0 $1.00, s1 $1.00. Steps left: s1, s2, s3.")

    def test_no_go_of_the_person_leads_to_a_second_stop(self):
        said = lambda run, words: self.source.__setattr__("said", [Comment(run.blocked_at + 1, True, "me", words)]) or self.engine.advance(self.engine.unblock(run))
        ways = {
            "override": lambda run: self.engine.accept(run),
            "retry": lambda run: self.engine.retry(run),
            "send-to": lambda run: self.engine.send_to(run, "s0"),
            "rethink": lambda run: self.engine.rethink(run),
            "a comment": lambda run: said(run, "Keep it small"),
            "a comment that passes": lambda run: said(run, "/ai override"),
        }
        for name, go in ways.items():
            with self.subTest(name):
                self.setUp()
                pipeline = steps(9)
                pipeline["steps"][0]["id"] = "tasks"
                run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)
                if name in ("send-to", "rethink"):
                    run = self.ends(run, 1.0)
                run = self.ends(run, 45.0)
                self.assertEqual(run.stands, "wait")
                if name == "send-to":
                    ways[name] = lambda run: self.engine.send_to(run, "tasks")
                    go = ways[name]
                run = go(run)
                self.assertEqual((run.stands, run.over_budget), ("working", False), run.reason)
                for _ in range(3):
                    run = self.ends(run, 100.0)
                    self.assertEqual((run.stands, len(self.spend_waits(run))), ("working", 1), run.reason)

    def test_no_budget_and_one_that_only_warns_never_stop(self):
        for limit, stops, notices in ((0, True, [0, 0]), (20, False, [0, 1])):
            with self.subTest(limit=limit):
                self.setUp()
                self.limit, self.stops = limit, stops
                run = self.ends(self.ends(self.begin(), 45.0), 45.0)
                self.assertEqual((run.stands, run.over_budget, run.spend_stopped, self.notices()), ("working", False, False, notices))

    def test_a_tick_leaves_it_stopped_and_asks_the_operator_nothing(self):
        run = self.ends(self.begin(), 45.0)
        prompted, asked = len(self.tools.prompts), list(self.tools.replies)
        self.tools.claude = mock.Mock(side_effect=AssertionError("the Operator was asked"))
        advance_all(self.fresh_engine())
        advance_all(self.fresh_engine())
        run = self.engine.store.load("repo", "DE-1")
        self.assertEqual((run.stands, run.over_budget, len(self.tools.prompts), self.tools.replies), ("wait", True, prompted, asked))
        self.tools.claude.assert_not_called()

    def test_a_note_leaves_the_stop_the_persons(self):
        pipeline = steps(3)
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)
        run = self.ends(self.ends(run, 1.0), 45.0)
        self.engine._send_back(run, "", "s0", stopped=True, go=False)
        self.assertEqual((run.over_budget, run.spend_stopped), (True, True))

    def test_a_step_end_looked_at_twice_sends_one_notice(self):
        run = self.begin()
        with mock.patch.object(self.tools, "notify", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.ends(run, 25.0)
        run = self.engine.advance(self.engine.store.load("repo", "DE-1"))
        self.assertEqual((run.current["id"], self.notices(), len(self.events(run, "budget"))), ("s1", [0, 0], 1))

    def test_a_stopped_run_looked_at_again_has_one_stop(self):
        run = self.ends(self.begin(), 45.0)
        run = self.fresh_engine().advance(self.engine.store.load("repo", "DE-1"))
        self.assertEqual((run.stands, len(self.spend_waits(run))), ("wait", 1))

    def test_a_kill_between_the_go_and_the_next_step_keeps_the_go(self):
        run = self.ends(self.begin(), 45.0)
        with mock.patch.object(self.engine, "advance", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.engine.accept(run)
        run = self.fresh_engine().advance(self.engine.store.load("repo", "DE-1"))
        self.assertEqual((run.stands, run.current["id"], run.spend_stopped, len(self.spend_waits(run))), ("working", "s1", True, 1))

    def older(self, **fields):
        """Saves the run as the older version did, with no mark of a second stop."""
        path = self.engine.store.path("repo", "DE-1")
        kept = json.loads(path.read_text(encoding="utf-8"))
        del kept["spend_stopped"]
        path.write_text(json.dumps(kept | {"budget_told": False, "budget_spent_told": False} | fields), encoding="utf-8")
        return self.engine.store.load("repo", "DE-1")

    def test_a_go_given_to_the_older_version_does_not_count(self):
        self.ends(self.begin(), 25.0)
        run = self.older(budget_from=25.0)
        run = self.ends(run, 15.0)
        self.assertEqual((run.stands, run.current["id"]), ("wait", "s1"))

    def test_a_stop_of_the_older_version_still_waits_and_its_go_leaves_the_second_line(self):
        run = self.ends(self.begin(), 45.0)
        run = self.older(budget_from=0.0)
        self.assertEqual((run.stands, run.over_budget, self.engine.choices(run)[0][0][0]), ("wait", True, "Carry on"))
        run = self.engine.accept(run)
        self.assertEqual((run.stands, run.current["id"]), ("working", "s1"))
        run = self.ends(run, 1.0)
        self.assertEqual((run.stands, run.current["id"], run.spend_stopped), ("wait", "s1", True))

    def test_a_changed_budget_moves_both_lines_and_neither_clears_nor_undoes(self):
        run = self.ends(self.begin(), 30.0)
        self.limit = 15
        run = self.ends(run, 1.0)
        self.assertEqual(run.stands, "wait")
        self.limit = 100
        run = self.fresh_engine().advance(self.engine.store.load("repo", "DE-1"))
        self.assertEqual((run.stands, run.over_budget), ("wait", True))
        run = self.engine.accept(run)
        self.limit = 1
        self.assertEqual(self.ends(run, 45.0).stands, "working")

    def test_no_go_moves_the_line_however_the_spends_and_goes_come(self):
        """Property, over a fixed seed: the first stop is at the first step end with twice the budget spent, and it is the only one. The rung check before a build keeps to the same line."""
        pick = random.Random(1537)
        run = self.begin()
        step = run.current
        for number in range(150):
            with self.subTest(number):
                run = self.engine.store.load("repo", "DE-1")
                run.over_budget = run.spend_stopped = run.budget_told = run.budget_spent_told = False
                run.ladder = ["high"]
                self.engine.store.event(run, "claimed", override=False, restart=False)  # the count of spend starts again
                self.limit, spent, stopped = pick.choice((1, 7.5, 20)), 0.0, False
                for _ in range(pick.randint(1, 20)):
                    what = pick.choice(("step", "step", "go", "rung"))
                    if what == "go":
                        self.engine._rearm(run)
                    elif what == "rung":
                        guess = pick.choice((0.0, round(pick.uniform(0, self.limit), 2)))
                        built = sum(e["usd"] for e in self.engine.store.events(run)[::-1] if e.get("step") == "build" and e["type"] == "spent")
                        run.rungs = {"build": {"due": "retry", "model": "sonnet", "effort": "medium", "dearest": guess, "counted": built + 1000}}
                        fits = spent + guess <= 2 * self.limit if guess else spent < 2 * self.limit
                        found = ladder.stops(self.engine, run, {"id": "build"})
                        if found:
                            self.assertEqual((stopped, fits), (False, False))
                            stopped = True
                        else:
                            self.assertTrue(stopped or fits)
                    else:
                        price = round(pick.uniform(0, self.limit), 2)
                        spent = round(spent + price, 4)
                        self.engine.store.event(run, "spent", step="s0", usd=price, turns=1, model="m", tokens_in=1, tokens_out=1, minutes=1.0)
                        found = self.engine._over_budget(run, step, "")
                        self.assertEqual(found, not stopped and spent >= 2 * self.limit)
                        stopped = stopped or found
                    run.stands = "working"


class Principal(test_principal_words.Sent):
    """The Principal can't clear the stop, by any command."""

    COMMANDS = {
        "retry": ("retry", "repo/DE-1"),
        "override": ("override", "repo/DE-1", "Go on."),
        "answer": ("answer", "repo/DE-1", "Go on."),
        "send-to": ("send-to", "repo/DE-1", "tasks", "Go on."),
        "rethink": ("rethink", "repo/DE-1", "Go on."),
        "resume": ("resume", "repo/DE-1"),
        "start --restart": ("start", "repo", "DE-1", "--restart"),
        "note": ("note", "repo/DE-1", "Go on."),
        "note --done-line": ("note", "repo/DE-1", "Go on.", "--done-line", "1", NEW),
        "drop": ("drop", "repo/DE-1"),
        "merge-listed": ("merge-listed", "repo/DE-1"),
    }

    def setUp(self):
        super().setUp()
        spent = self.tools.spent
        self.tools.spent = lambda *window: {**spent(*window), "usd": 45.0}
        self.engine.budget_for = lambda run: 20

    def stopped(self):
        run = self.to_build(PLAIN)
        run = self.load()
        self.assertEqual((run.stands, run.over_budget), ("wait", True), run.reason)
        return run

    def refused(self, *argv, by="principal"):
        before = (self.load(), len(self.tools.prompts))
        code, out, err = self.tried(*argv, by=by, after=[])
        self.assertEqual((code, out), (1, ""), err)
        self.assertIn("That stop is for the person", err)
        self.assertIn("answer on the board or in their own terminal", err)
        self.assertEqual((self.load(), len(self.tools.prompts)), before)

    def test_each_command_is_refused(self):
        self.stopped()
        for name, argv in self.COMMANDS.items():
            for by in ("principal", "unread"):
                with self.subTest(name, by=by):
                    self.refused(*argv, by=by)

    def test_a_lead_is_refused_each_command_that_clears_it(self):
        self.stopped()
        for name, argv in self.COMMANDS.items():
            if argv[0] != "note":  # a note leaves the stop in place, and the settings of a Lead refuse the command
                with self.subTest(name):
                    self.refused(*argv, by="a Lead")

    def test_a_lead_still_restarts_a_run_at_another_stop(self):
        self.tools.spent = lambda *window: {"usd": 0.0, "turns": 1, "model": "m", "tokens_in": 1, "tokens_out": 1}
        self.build(self.to_build(PLAIN))
        self.stop_it()
        with cli_patch("begin", side_effect=lambda *_, **__: self.load()) as begin:
            self.send(*self.COMMANDS["start --restart"], by="a Lead")
        begin.assert_called_once()

    def test_decide_is_refused_whatever_it_would_send(self):
        self.stopped()
        with mock.patch("workshop.acting.sessions", return_value=[("lead", str(self.engine.store.root / "principal"))]):
            from workshop.features import asks

            [one] = asks.listing(self.engine, {"repos": {}})
        self.assertEqual(one.owner, "person")
        for words in ("yes", "1", "2", "retry", "Go on."):
            with self.subTest(words):
                self.refused("decide", str(one.number), words)

    def test_a_tick_leaves_it_stopped_before_and_after_a_command(self):
        self.stopped()
        self.engine.advance(self.load())
        self.refused("retry", "repo/DE-1")
        self.engine.advance(self.load())
        self.assertEqual((self.load().stands, self.load().over_budget), ("wait", True))

    def test_the_person_clears_it(self):
        for by, argv in (("board", ("override", "repo/DE-1")), ("terminal", ("retry", "repo/DE-1")), ("comment", ("override", "repo/DE-1"))):
            with self.subTest(by):
                self.setUp()
                self.stopped()
                self.send(*argv, by=by)
                self.assertEqual((self.load().over_budget, self.load().spend_stopped), (False, True))


if __name__ == "__main__":
    unittest.main()

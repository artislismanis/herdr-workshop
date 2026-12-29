"""A run stops once for its spend, at twice its first budget, and only the person clears that stop: docs/reference/cost-and-trust.md, "Cost"."""

import isolation  # noqa: F401
import json
import random
import unittest
from unittest import mock

import test_principal_words
from cli_patch import cli_patch
from test_engine_evidence import NO_ROWS, UNSEEN, said
from test_engine_proof_hidden import STEPS
from test_engine_safety import Priced
from test_note import NEW, PLAIN
from workshop import operator, rules, stops
from workshop.engine_base import PROMPT_MINUTES, Stop
from workshop.features import ladder
from workshop.sources import Comment
from workshop.tick import advance_all
from workshop.tools import ToolError

NOTICES = ("Workshop: DE-1 past 80% of its budget", "Workshop: DE-1 past its budget")
AGENT = {"kind": "agent", "prompt": "build.md"}
EVIDENCE = {"id": "evidence", "output": "app-evidence.md", "verdict": ["PASS"]}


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

    def turn(self, run, status="idle", text=None, minutes=1):
        """The agent of the step leaves this behind, and workshop looks."""
        if text is not None:
            (self.kept() / f"{run.current['id']}.md").write_text(text, encoding="utf-8")
        self.tools.statuses[run.step_agent or run.agent] = status
        self.now += minutes * 60
        return self.engine.advance(run)

    def faked(self, name, value, run, **turn):
        """The turn ends while `tools` gives this answer, which it stops giving after."""
        with mock.patch.object(self.tools, name, value):
            return self.turn(run, **turn)

    def frozen(self, run):
        with mock.patch.object(self.tools, "pane_text", lambda pane: "Thinking"):
            for minutes in (1, 21, 21):
                run = self.turn(run, "working", minutes=minutes)
        return run

    def at_a_prompt(self, run):
        return self.turn(self.turn(run, "blocked"), "blocked", minutes=PROMPT_MINUTES + 1)

    def shown(self, run, unseen):
        """An evidence report with no capture, that lists these criteria as not visible."""
        (self.kept() / "app-evidence.md").write_text(said("", unseen=unseen), encoding="utf-8")
        return self.turn(run)

    def refused_by_a_rule(self, run):
        with mock.patch.object(self.engine, "_check_rules", side_effect=Stop("s0 went against the diff rules: x", "rule")):
            return self.turn(run, text="done")

    # Each way a step can end badly: the code of its stop, how that stop starts, and what brings it about.
    BADLY = {
        "no report": ("report", "s0 finished without writing s0.md.", lambda self, run: self.turn(run)),
        "no verdict": ("report", "s0 gave no valid verdict.", lambda self, run: self.turn(self.turn(run, text="done"), text="done")),
        "evidence that can't be used": ("report", "evidence left a report that can't be used", lambda self, run: self.shown(self.shown(run, UNSEEN), UNSEEN)),
        "evidence of nothing": ("report", "evidence showed nothing: every criterion", lambda self, run: self.shown(run, NO_ROWS)),
        "a secret": ("rule", "s0 committed what looks like a secret", lambda self, run: self.faked("secrets_committed", lambda *_: ["a.py"], run, text="done")),
        "a rule on the diff": ("rule", "s0 went against the diff rules", refused_by_a_rule),
        "files changed by a read-only step": ("rule", "s0 is read-only but changed files.", lambda self, run: self.faked("head", lambda *_: "moved", run, text="done")),
        "an API error": ("report", "s0 was cut off by a passing API error", lambda self, run: self.faked("api_error", lambda *_: ("529", True), run, text="half")),
        "the usage limit": ("report", "s0 was cut off by the usage limit", lambda self, run: self.faked("limited", lambda *_: True, run, text="half")),
        "the time limit": ("broken", "s0 ran past its time limit.", lambda self, run: self.turn(run, "working", minutes=50)),
        "the deadline": ("broken", "s0 passed its deadline", lambda self, run: self.turn(self.turn(run, "unknown"), "unknown", minutes=600)),
        "an agent that has gone": ("broken", "Agent ws-fd420d-de-1 has gone", lambda self, run: self.turn(run, "gone")),
        "an agent that froze": ("broken", "Agent ws-fd420d-de-1 showed nothing new", frozen),
        "a prompt in the pane": ("question", "Agent ws-fd420d-de-1 is waiting for an answer in its pane", at_a_prompt),
        "a tool that failed": ("broken", "s0 failed: git broke", lambda self, run: self.faked("denied_calls", mock.Mock(side_effect=ToolError("git broke")), run, text="done")),
    }

    def ends_badly(self, name, price, ruled=True):
        """A run whose first step ends this way. With `ruled`, no rule is left to start it again by itself."""
        self.setUp()
        self.price = price
        pipeline = steps(3)
        pipeline["steps"][0].update({"no verdict": {"verdict": ["PASS"]}, "files changed by a read-only step": {"read_only": True}, "evidence that can't be used": EVIDENCE, "evidence of nothing": EVIDENCE}.get(name, {}))
        self.engine._criteria = lambda run: ["The button saves", "The API logs it"]
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)
        run.ruled = {f"{run.current['id']}:{rule.name}": rule.times for rule in rules.RULES if ruled and rule != rules.QUIET}
        return self.BADLY[name][2](self, run)

    def test_a_step_that_ends_badly_past_the_line_stops_for_spend_with_its_own_reason(self):
        for name, (code, starts, _) in self.BADLY.items():
            with self.subTest(name):
                run = self.ends_badly(name, 0.5)
                self.assertEqual((run.stands, run.reason_code, run.over_budget, run.spend_stopped), ("stop", code, False, False), run.reason)
                self.assertTrue(run.reason.startswith(starts), run.reason)
                self.assertNotIn("It has spent", run.reason)
                run = self.ends_badly(name, 45.0, ruled=False)
                self.assertEqual((run.stands, run.reason_code, run.over_budget, run.spend_stopped, self.notices()), ("stop", code, True, True, [0, 0]), run.reason)
                self.assertTrue(run.reason.startswith(starts), run.reason)
                self.assertRegex(run.reason, r"\n\nIt has spent \$\d+\.00, at least twice its first budget of \$20\.00\. Spend by step: \w+ \$\d+\.00\. Steps left: \w+, s1, s2\.\Z")
                self.assertEqual({e["rule"] for e in self.events(run, "rule_retried")} - {rules.QUIET.name}, set())
                prompted = len(self.tools.prompts)
                for sender in ("the Principal", "a workstream Lead"):
                    with self.assertRaisesRegex(stops.Refused, "That stop is for the person"):
                        stops.only_the_persons(run, sender=sender)
                advance_all(self.fresh_engine())
                run = self.engine.store.load("repo", "DE-1")
                self.assertEqual((run.stands, run.over_budget, len(self.tools.prompts)), ("stop", True, prompted))

    def test_the_go_at_a_step_that_ended_badly_holds_for_the_rest_of_the_run(self):
        for name, go, at in (("retry", lambda run: self.engine.retry(run), "s0"), ("resume", lambda run: self.engine.resume(run, person=True), "s0"), ("override", lambda run: self.engine.accept(run), "s1")):
            with self.subTest(name):
                run = go(self.ends_badly("no report", 45.0, ruled=False))
                self.assertEqual((run.stands, run.current["id"], run.over_budget), ("working", at, False), run.reason)
                run.ruled = {f"{at}:{rules.MISSING.name}": 1}
                run = self.turn(run)
                self.assertEqual((run.stands, run.reason, run.over_budget), ("stop", f"{at} finished without writing {at}.md.", False))

    def test_a_retry_of_a_step_cut_short_counts_each_attempt(self):
        run = self.ends_badly("the time limit", 15.0)
        self.assertEqual((run.over_budget, self.notices()), (False, [0, 0]))
        run = self.turn(self.engine.retry(run), "working", minutes=50)
        self.assertEqual((run.over_budget, self.notices()), (False, [0, 1]))
        run = self.turn(self.engine.retry(run), "working", minutes=50)
        self.assertEqual((run.stands, run.over_budget), ("stop", True))
        self.assertIn("It has spent $45.00", run.reason)

    def test_a_turn_that_goes_on_after_its_stop_counts_no_minute_twice(self):
        run = self.ends_badly("a prompt in the pane", 0.5)
        self.now += 60 * 60
        run = self.engine.answered_prompt(self.turn_done(run))
        self.assertEqual(run.current["id"], "s1")
        first, second = (e["minutes"] for e in self.events(run, "spent"))
        self.assertEqual((first, second), (1.5, 60.0))

    def turn_done(self, run):
        (self.kept() / "s0.md").write_text("done", encoding="utf-8")
        self.tools.statuses[run.agent] = "idle"
        return run

    def test_an_answered_prompt_past_the_line_waits_for_the_go(self):
        run = self.turn_done(self.ends_badly("a prompt in the pane", 45.0))
        run = self.engine.answered_prompt(run)
        self.assertEqual((run.stands, run.over_budget), ("stop", True))
        run = self.engine.resume(run, person=True)
        self.assertEqual((run.stands, run.current["id"], run.over_budget), ("working", "s1", False), run.reason)

    def test_the_operator_never_resumes_a_step_cut_off_past_the_line(self):
        for price, due in ((0.5, True), (45.0, False)):
            with self.subTest(price=price):
                run = self.ends_badly("the usage limit", price)
                self.engine.acts = {"resume"}
                self.tools.resets = self.now + 600
                self.assertEqual(operator.resume_at(self.engine, run) > 0, due)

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
        """Property, over a fixed seed: the first stop is at the first step end with twice the budget spent, and it is the only one. The ladder takes a rung where it fits under that line or the stop has come, and it never stops the run."""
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
                        guess, over = pick.choice((0.0, round(pick.uniform(0, self.limit), 2))), run.over_budget
                        built = sum(e["usd"] for e in self.engine.store.events(run)[::-1] if e.get("step") == "build" and e["type"] == "spent")
                        run.rungs = {"build": {"due": "retry", "model": "sonnet", "effort": "medium", "dearest": guess, "counted": built + 1000}}
                        fits = spent + guess <= 2 * self.limit if guess else spent < 2 * self.limit
                        ladder.climb(self.engine, run, {"id": "build"})
                        self.assertEqual((run.rungs["build"]["effort"], run.over_budget, run.spend_stopped), ("high" if stopped or fits else "medium", over, stopped))
                    else:
                        price = round(pick.uniform(0, self.limit), 2)
                        spent = round(spent + price, 4)
                        self.engine.store.event(run, "spent", step="s0", usd=price, turns=1, model="m", tokens_in=1, tokens_out=1, minutes=1.0)
                        found = self.engine._over_budget(run, step, pick.choice(("", None)))  # it ended well, or badly
                        self.assertEqual(bool(found), not stopped and spent >= 2 * self.limit)
                        stopped = stopped or bool(found)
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

    def test_each_command_is_refused_after_a_build_with_no_report(self):
        self.engine.budget_for = lambda run: 0
        run = self.to_build(PLAIN)
        self.engine.budget_for = lambda run: 20
        self.tools.statuses[run.step_agent] = "idle"
        self.engine.advance(self.load())
        self.assertRegex(self.load().reason, r"\Abuild finished without writing build\.md\.\n\nIt has spent \$90\.00")
        for name, argv in self.COMMANDS.items():
            for by in ("principal", "a Lead")[: 1 + (argv[0] != "note")]:
                with self.subTest(name, by=by):
                    self.refused(*argv, by=by)

    def at_work(self, pipeline=PLAIN, price=45.0, **fields):
        """A run at work on its build, or on its review with `fields` set. The budget counts from there."""
        self.setUp()
        spent = self.tools.spent
        self.tools.spent = lambda *window: {**spent(*window), "usd": price}
        self.engine.budget_for = lambda run: 0
        run = self.to_build(pipeline)
        if fields:
            run = self.build(run)
            for name, value in fields.items():
                setattr(run, name, value)
            self.engine.save(run)
        self.engine.budget_for = lambda run: 20
        self.assertEqual((self.load().stands, self.load().over_budget), ("working", False))

    def test_a_note_that_cuts_a_step_past_the_line_stops_for_spend(self):
        stop, line = ("--stop", "--no-done-line"), ("--done-line", "1", NEW)
        forms = {  # the note, the pipeline, what the run is at, and the step it stops at
            "a build": (stop, PLAIN, {}, "build"),
            "a build sent back for new tests": (line, STEPS, {}, "acceptance-tests"),
            "a build stopped and sent back": (("--stop", *line), STEPS, {}, "acceptance-tests"),
            "a review whose finding is being tested": (stop, PLAIN, {"phase": "proof-base"}, "ai-review"),
            "a plain note to that review": (("--no-done-line",), PLAIN, {"phase": "proof-base"}, "ai-review"),
            "a review the usage limit holds": (stop, PLAIN, {"resumes_at": 9e9}, "ai-review"),
            "a second AI review": (("--stop",), PLAIN, {"independent": True}, "ai-review"),
        }
        for name, (flags, pipeline, fields, at) in forms.items():
            with self.subTest(name):
                self.at_work(pipeline, **fields)
                self.send("note", "repo/DE-1", "Go on.", *flags)
                run = self.load()
                self.assertEqual((run.stands, run.current["id"], run.over_budget, run.spend_stopped), ("stop", at, True, True), run.reason)
                self.assertRegex(run.reason, r"\AIt has spent \$\d+\.00, at least twice its first budget of \$20\.00\. .*\n\nThe Principal stopped it at [\w-]+ with a note\.")
                self.refused("retry", "repo/DE-1")
                prompted = len(self.tools.prompts)
                advance_all(self.engine)
                self.assertEqual((self.load().stands, self.load().over_budget, len(self.tools.prompts)), ("stop", True, prompted))
                self.send("retry", "repo/DE-1", by="board")
                self.assertEqual((self.load().over_budget, self.load().spend_stopped), (False, True))

    def test_each_command_is_refused_after_a_note_cut_a_build(self):
        self.at_work()
        self.send("note", "repo/DE-1", "Go on.", "--stop", "--no-done-line")
        for name, argv in self.COMMANDS.items():
            for by in ("principal", "a Lead")[: 1 + (argv[0] != "note")]:
                with self.subTest(name, by=by):
                    self.refused(*argv, by=by)

    def test_a_build_cut_and_retried_over_and_over_gets_the_notice_and_then_the_stop(self):
        self.at_work(price=11.0)  # the plan took the first $11
        for spent, notices in ((22, 1), (33, 1)):
            self.send("note", "repo/DE-1", "Go on.", "--stop", "--no-done-line")
            self.assertEqual((self.load().over_budget, self.tools.notes.count(NOTICES[1])), (False, notices), spent)
            self.assertNotIn("It has spent", self.load().reason)
            self.send("retry", "repo/DE-1")
        self.send("note", "repo/DE-1", "Go on.", "--stop", "--no-done-line")
        self.assertIn("It has spent $44.00", self.load().reason)
        self.refused("retry", "repo/DE-1")

    def test_a_note_still_stops_a_build_whose_spend_cannot_be_read(self):
        self.at_work()
        with mock.patch.object(self.engine, "_log_spent", side_effect=ToolError("git broke")):
            self.send("note", "repo/DE-1", "Go on.", "--stop", "--no-done-line")
        self.assertEqual((self.load().stands, self.load().over_budget), ("stop", True), self.load().reason)
        self.assertIn("the spend of build: git broke", [e.get("reason") for e in self.engine.store.events(self.load()) if e["type"] == "check_failed"])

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

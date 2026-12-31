"""A new agent reads a delivery at its third send-back, and the Principal picks: features/fresh_read.md."""

import isolation  # noqa: F401
import contextlib
import io
import itertools
import json
import os
import random
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop import __main__ as cli  # noqa: E402
from workshop import boardview, hidden, operator, profiles, quarantine, rules, stopcards, stops  # noqa: E402
from workshop.boardview import latest_name  # noqa: E402
from workshop.features import asks, fresh_read, plan_clash, principal_wait  # noqa: E402
from workshop.launch import locked  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.store import Run, Store  # noqa: E402
import test_asks  # noqa: E402
import test_second_check  # noqa: E402
from fakes import HOOKS, Case, to_draft  # noqa: E402

FINDING = "## Findings\n\n### F1 blocking: it breaks\n\nIn `a.py:1`.\n\nVERDICT: CHANGES_NEEDED\n"
ANSWER = "## Cause\n\nThe list is built in two places.\n\nADVICE: go on\n"
NAMES = ("fresh_read_started", "fresh_read_ended", "fresh_read_chosen")


class Reading(Case):
    writes_notes = True

    def setUp(self):
        super().setUp()
        self.guesses = itertools.count(1)
        self.chat = True  # whether a Principal chat runs
        live = mock.patch("workshop.owners.principal_live", side_effect=lambda store: self.chat)
        live.start()
        self.addCleanup(live.stop)

    def begin(self, security=False, restart=False, commands=None, built=True):
        pipeline = to_draft()
        if security:
            cell = profiles.build("M-medium", profiles.shipped()["M-medium"])
            pipeline["steps"].insert([s["id"] for s in pipeline["steps"]].index("ai-review") + 1, next(s for s in cell["steps"] if s["id"] == "security"))
        for step in pipeline["steps"]:
            for rule in step.get("then", {}).values():
                rule["max"] = 99
        self.tools.replies = ["DIFFERENT | another theory"] * 200
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source, commands=commands, restart=restart)
        run = self.plan(run)
        return self.build(run) if built else run

    def plan(self, run):
        (self.kept() / "tasks.md").unlink(missing_ok=True)
        return self.finish_agent(run, run.step_agent or "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")

    def build(self, run):
        (self.kept() / "premise.md").write_text(f"PREMISE: guess {next(self.guesses)}\n", encoding="utf-8")
        return self.finish_agent(run, run.step_agent, "build")

    def review(self, run, text=FINDING):
        return self.finish_agent(run, run.step_agent, "ai-review", text)

    def sent(self, times, run=None):
        """`ai-review` sends the work back this many times. It ends at `build`, which has yet to finish."""
        run = run or self.begin()
        for number in range(times):
            run = self.review(run)
            if number < times - 1:
                run = self.build(run)
        return run

    def answer(self, text=ANSWER, number=0, code=0, **found):
        folder = self.tools.reviewers[number]["folder"]
        reply = {"result": text, "usage": {"input_tokens": 100, "output_tokens": 10}, "total_cost_usd": 0.5, **found}
        (folder / "answer.json").write_text(json.dumps(reply), encoding="utf-8")
        (folder / "exit").write_text(f"{code}\n", encoding="utf-8")

    def tick(self):
        fresh_read.tick_ended(self.engine, {})
        return self.load()

    def load(self):
        return self.engine.store.load("repo", "DE-1")

    def stopped(self, text=ANSWER):
        self.sent(3)
        self.answer(text)
        return self.tick()

    def events(self, kind):
        return [e for e in self.engine.store.history() if e.get("held_as", e["type"]) == kind]

    def readers(self):
        return getattr(self.tools, "reviewers", [])

    def prompts(self):
        return len(self.tools.prompts)

    def reader_prompt(self):
        return (self.readers()[0]["folder"] / "prompt.md").read_text(encoding="utf-8")

    def said(self):
        return self.tools.prompts[-1][1]


class Counting(Reading):
    def test_each_send_back_adds_one_and_the_third_holds_the_build(self):
        run = self.sent(2)
        self.assertEqual((run.fresh_read["count"], self.readers()), (2, []))
        run = self.build(run)
        before = self.prompts()
        run = self.review(run)
        self.assertEqual((run.fresh_read["count"], run.fresh_read["state"], run.current["id"], run.stands), (3, "reading", "build", "working"))
        self.assertEqual((len(self.readers()), self.prompts()), (1, before))
        self.engine.advance(run)
        self.assertEqual((len(self.readers()), self.prompts()), (1, before))

    def test_retries_by_each_leave_the_count(self):
        run = self.sent(1)
        run.stands = "stop"
        run = self.engine.retry(run, person=False)  # a rule of the tick
        run.stands = "stop"
        run = self.engine.retry(run, "Try once more.", person=False, who="The Operator")
        self.engine.principal = True
        run.stands = "stop"
        run = self.engine.retry(run)
        self.engine.principal = False
        self.assertEqual(run.fresh_read["count"], 1)
        run = self.review(self.build(run))
        run = self.review(self.build(run))
        self.assertEqual(len(self.readers()), 1)

    def test_a_no_of_yours_counts_as_none(self):
        run = self.sent(1)
        run.stands = "stop"
        run = self.engine.send_to(run, "tasks", "Plan it again.")
        self.assertEqual(run.fresh_read["count"], 1)

    def test_a_no_at_a_gate_counts_as_none(self):
        run = self.begin()
        self.engine._follow(run, {"id": "approve", "kind": "gate"}, {"goto": "build", "max": 9}, "REJECTED", "Not like this.")
        self.assertEqual((run.current["id"], run.fresh_read), ("build", {}))

    def test_findings_sent_to_build_from_the_round_limit_count_as_one(self):
        for act in (lambda run: self.engine.send_to(run, "build", "Fix them."), self.engine.rethink):
            with self.subTest(act):
                self.setUp()
                run = self.begin()
                next(s for s in run.pipeline["steps"] if s["id"] == "ai-review")["then"]["CHANGES_NEEDED"]["max"] = 0
                self.engine.save(run)
                run = self.review(run)
                self.assertEqual((run.stands, run.reason_code, run.fresh_read.get("count", 0)), ("stop", "rounds", 0))
                self.assertEqual(act(run).fresh_read["count"], 1)

    def test_two_reviewers_in_one_send_back_count_as_one(self):
        run = self.review(self.begin(security=True))
        self.assertEqual((run.current["id"], run.fresh_read), ("security", {}))
        run = self.finish_agent(run, run.step_agent, "security", FINDING)
        self.assertEqual((run.current["id"], run.fresh_read["count"]), ("build", 1))

    def test_the_count_stands_through_retry_send_to_rethink_override_and_rework(self):
        run = self.begin()
        rule = next(s for s in run.pipeline["steps"] if s["id"] == "ai-review")["then"]["CHANGES_NEEDED"]
        rule["max"] = 0
        self.engine.save(run)
        run = self.review(run)
        seen = [run.fresh_read.get("count", 0)]
        acts = (
            self.engine.retry,
            self.review,  # at the limit again
            self.engine.rethink,
            self.build,
            self.review,
            self.engine.accept,  # passed by hand, on to your-review
            lambda run: self.engine.send_to(run, "build", "Rework it."),
        )
        for act in acts:
            run = act(run)
            seen.append(run.fresh_read.get("count", 0))
        self.assertEqual(seen, sorted(seen))
        self.assertEqual(seen[-1], 1)

    def test_no_second_read_after_a_rework_from_your_review(self):
        run = self.engine.retry(self.stopped())
        run = self.review(self.build(run), "VERDICT: PASS\n")
        self.assertIsNone(run.current)
        run = self.engine.send_to(run, "build", "Rework it.")
        self.sent(4, self.build(run))
        self.assertEqual(len(self.readers()), 1)

    def test_a_run_saved_with_no_count_counts_from_the_next_send_back(self):
        run = self.begin()
        run.rounds, run.fresh_read = 4, {}
        self.engine.save(run)
        self.assertEqual(self.sent(1, self.load()).fresh_read["count"], 1)

    def test_a_restart_counts_from_zero_and_gets_its_own_read(self):
        run = self.stopped()
        self.engine.drop(run, "Start over.")
        run = self.begin(restart=True)
        self.assertEqual(run.fresh_read, {})
        self.sent(3, run)
        self.assertEqual(len(self.readers()), 2)


class SecondCheck(test_second_check.Checks):
    def test_its_send_back_counts(self):
        self.checked(test_second_check.NOT_SAFE, stands="finished")
        self.tools.statuses[self.run_().agent] = "idle"
        self.tick()
        self.assertEqual(self.run_().fresh_read["count"], 1)


class TheReader(Reading):
    def test_it_reads_the_work_item_the_plan_the_diff_and_each_report(self):
        run = self.build(self.sent(2))
        (self.kept() / "stale-1.ai-review.md").write_text(FINDING, encoding="utf-8")
        self.review(run)
        (reader,) = self.readers()
        prompt = self.reader_prompt()
        given = {path.name for path in (reader["folder"] / "in").iterdir()}
        self.assertLessEqual({"work-item.md", "tasks.md", "diff.patch", "ai-review.md", "ai-review-1.md", "ai-review-2.md", "stale-1.ai-review.md"}, given)
        for name in given - {"answers.md", "feedback.md"}:
            self.assertIn(str(reader["folder"] / "in" / name), prompt)
        self.assertIn(self.engine.store.files(self.load()), reader["closed"])
        self.assertIn(self.engine.store.records(self.load()).parent, reader["closed"])
        self.assertEqual(reader["work"], reader["folder"] / "checkout")

    def test_it_can_change_nothing(self):
        with mock.patch("workshop.features.fresh_read.launch_profile", wraps=fresh_read.launch_profile) as profile:
            self.sent(3)
        step = profile.call_args.args[0]
        self.assertEqual((step["read_only"], step["tools"]), (True, ["Read", "Grep", "Glob"]))

    def test_a_report_that_is_gone_or_wont_open_is_left_out_and_named(self):
        run = self.sent(2)
        for path in self.kept().glob("ai-review*.md"):
            path.unlink()
        run = self.build(run)
        (self.kept() / "ai-review-9.md").mkdir()
        self.review(run)
        prompt = self.reader_prompt()
        self.assertIn("- report 1 of `ai-review`, last seen as `ai-review-1.md`\n", prompt)
        self.assertIn("- report 2 of `ai-review`, last seen as `ai-review.md`\n", prompt)
        self.assertIn("`ai-review-9.md`, which can't be opened", prompt)

    def test_a_report_that_is_gone_is_named_as_the_folder_had_it_last(self):
        run = self.build(self.sent(2))
        (self.kept() / "ai-review-2.md").unlink()
        self.review(run)
        prompt = self.reader_prompt()
        self.assertIn("- report 2 of `ai-review`, last seen as `ai-review-2.md`\n", prompt)
        self.assertNotIn("report 1 of", prompt)
        self.assertNotIn("report 3 of", prompt)

    def test_a_gone_report_of_a_round_that_stopped_at_the_limit_is_named(self):
        run = self.begin()
        rule = next(s for s in run.pipeline["steps"] if s["id"] == "ai-review")["then"]["CHANGES_NEEDED"]
        rule["max"] = 0
        self.engine.save(run)
        run = self.engine.retry(self.review(run))  # this round never sends its faults back
        rule = next(s for s in run.pipeline["steps"] if s["id"] == "ai-review")["then"]["CHANGES_NEEDED"]
        rule["max"] = 99
        self.engine.save(run)
        (self.kept() / "ai-review-1.md").unlink()
        self.sent(3, run)
        self.assertEqual(self.load().fresh_read["count"], 3)
        self.assertIn("- report 1 of `ai-review`, last seen as `ai-review-1.md`\n", self.reader_prompt())

    def rounds_of(self, senders, cut=None):
        """One round for each sender. `cut` is a moment and a file: that report goes once the run has moved on so many times. Gives the files there at each moment."""
        seen = []

        def moved_on(run):
            seen.append({path.name: path.read_text(encoding="utf-8") for path in self.kept().glob("*.md") if latest_name(path.name) in ("qa.md", "ai-review.md")})
            if cut and cut[0] == len(seen):
                (self.kept() / cut[1]).unlink()
            return run

        run = self.begin(commands={"qa": "make test"}, built=False)
        for number, by in enumerate(senders):
            run = moved_on(self.build(run))
            (self.kept() / "qa.md").write_text(f"FAULT {number}\n" if by == "qa" else "All passed.\n", encoding="utf-8")
            (self.records() / "qa.exit").write_text("1\n" if by == "qa" else "0\n", encoding="utf-8")
            run = moved_on(self.engine.advance(run))
            if by == "ai-review":
                run = moved_on(self.review(run, FINDING.replace("it breaks", f"FAULT {number}")))
        return seen[:-1]  # by the last one the reader has its files

    def test_a_report_is_told_by_its_last_name_whenever_it_goes(self):
        """Each report with a fault, gone at each moment before the read. `qa` renames its last one with no agent to prompt."""
        for senders in (["qa", "qa", "ai-review"], ["qa", "ai-review", "ai-review"], ["ai-review", "qa", "ai-review"]):
            self.setUp()
            for moment, files in enumerate(self.rounds_of(senders), 1):
                for name in (name for name, text in files.items() if "FAULT" in text):
                    with self.subTest(senders=senders, moment=moment, name=name):
                        self.setUp()
                        self.rounds_of(senders, (moment, name))
                        (reader,) = self.readers()
                        told = self.reader_prompt().partition("These reports are missing")[2]
                        self.assertRegex(told, rf"- report \d of `{latest_name(name)[:-3]}`, last seen as `{name}`\n")
                        self.assertEqual(told.count("\n- report "), 1)
                        given = "".join(path.read_text(encoding="utf-8") for path in (reader["folder"] / "in").glob("*.md"))
                        self.assertNotIn(re.search(r"FAULT \d", files[name])[0], given)

    def test_a_report_set_aside_by_a_move_is_told_by_its_stale_name(self):
        run = self.sent(2)
        run.stands = "stop"
        run = self.engine.send_to(run, "tasks", "Plan it again.")
        (self.kept() / "stale-1.ai-review-1.md").unlink()
        self.sent(1, self.build(self.plan(run)))
        self.assertIn("- report 1 of `ai-review`, last seen as `stale-1.ai-review-1.md`\n", self.reader_prompt())

    def test_a_report_that_goes_during_a_save_stops_no_save(self):
        run = self.sent(1)
        with mock.patch("workshop.features.fresh_read._reports", side_effect=FileNotFoundError):
            self.engine.save(run)
        self.assertEqual(self.load().fresh_read, run.fresh_read)

    def test_a_qa_that_failed_only_on_finding_tests_has_left_a_report(self):
        run = self.begin()
        (self.kept() / "finding-tests.md").write_text("- F1: fails\n\nVERDICT: FAILED\n", encoding="utf-8")
        fresh_read.found(self.engine, run, ["qa"])
        self.assertEqual(list(run.fresh_read["reports"]["qa"].values()), ["finding-tests.md"])

    def test_a_round_that_left_no_report_is_named(self):
        run = self.build(self.sent(2))
        fresh_read.note_send_back(self.engine, run, ["ai-review"])
        self.assertTrue(fresh_read.holds(self.engine, run))
        self.assertIn("- report 3 of `ai-review`, which left none\n", self.reader_prompt())

    def test_no_report_is_called_gone_where_each_is_there(self):
        self.sent(3)
        self.assertNotIn("These reports are missing", self.reader_prompt())

    def test_another_command_can_take_the_lock_while_it_works(self):
        self.sent(3)
        done = []
        self.assertTrue(locked(self.engine.store.root, lambda: done.append((self.tick(), self.engine.advance(self.load())))))
        self.assertEqual((len(done), self.load().fresh_read["state"]), (1, "reading"))


class TheStop(Reading):
    def test_it_stops_with_its_own_code_the_advice_and_the_report(self):
        self.sent(3)
        notes, moves, said = list(getattr(self.tools, "notes", [])), list(self.source.moves), list(self.source.sent)
        self.answer()
        with mock.patch.object(principal_wait, "at_work", return_value=True):
            run = self.tick()
        report = self.engine.store.files(run) / "fresh-read.md"
        self.assertEqual((run.stands, run.reason_code, run.current["id"]), ("stop", "fresh-read", "build"))
        self.assertEqual(run.reason, f"The fresh read of this run advises to go on. Its report is {report}.")
        self.assertEqual(report.read_text(encoding="utf-8"), ANSWER)
        self.assertIn(str(report), self.engine.explain(run))
        self.assertEqual((getattr(self.tools, "notes", []), self.source.moves, self.source.sent), (notes, moves, said))
        standing = boardview.Standing.of(self.engine.store, self.engine.reviewable, self.now).take(asks.listing(self.engine, {}))
        self.assertEqual(([row.group for row in standing.rows], standing.waiting()), (["With the Principal"], []))  # the board and the reminders
        self.assertEqual(operator.stopped(run), "")
        self.assertIsNone(rules.match(run.reason, run.reason_code))  # no rule of the tick retries it
        self.assertEqual(quarantine._outcome(self.engine.store.events(run))[0], "skip")
        (spent,) = [e for e in self.events("spent") if e["step"] == "fresh-read"]
        self.assertEqual(spent["usd"], 0.5)

    def test_it_counts_for_no_quarantine_after_an_earlier_failure(self):
        run = self.sent(1)
        self.engine._stop_run(run, "The agent died.", "broken")
        self.assertEqual(quarantine.latest(self.engine.store.history(), "repo", "DE-1"), "failed")
        run = self.engine.retry(run)
        self.sent(2, self.build(run))
        self.answer()
        self.assertEqual(self.tick().reason_code, "fresh-read")
        self.assertEqual(quarantine.outcomes(self.engine.store.history(), "repo", "DE-1"), [("skip", "")])

    def test_the_log_has_one_start_and_one_end(self):
        self.sent(3)
        self.now += 120
        self.answer()
        self.tick()
        self.engine.advance(self.tick())
        (started,), (ended,) = self.events(NAMES[0]), self.events(NAMES[1])
        self.assertEqual((ended["minutes"], ended["advice"], ended["read"]), (2.0, "go on", started["read"]))
        self.assertEqual(len([e for e in self.events("stop") if e.get("reason_code") == "fresh-read"]), 1)
        self.assertLessEqual(set(NAMES), plan_clash.SETTLE_NOTHING)

    def test_wait_wakes_the_principal_with_the_advice_quoted_and_the_path(self):
        run = self.stopped()
        (event,) = [e for e in self.events("stop") if e.get("reason_code") == "fresh-read"]
        told = principal_wait.told_of(self.engine, event)
        self.assertIn('for you to pick: "The fresh read of this run advises to go on.', told)
        self.assertIn(str(self.engine.store.files(run) / "fresh-read.md"), told)

    def test_the_stop_offers_both_ways_on(self):
        options, _, _ = self.engine.choices(self.stopped())
        self.assertEqual([command for _, command, _ in options], ["retry", "send-to tasks"])

    def test_the_card_recommends_what_the_reader_advised_or_nothing(self):
        for text, wanted in ((ANSWER, ["retry"]), (ANSWER.replace("go on", "change the design"), ["send-to tasks"]), (ANSWER.replace("go on", "drop"), []), ("No idea.", [])):
            with self.subTest(text):
                self.setUp()
                (card,) = stopcards.cards(self.engine, self.stopped(text))
                self.assertEqual([command for label, command, _ in card.options if "(recommended)" in label], wanted)
                self.assertEqual(([card.options[0][1]] if card.recommended else []), wanted)
                self.assertEqual({command for _, command, _ in card.options}, {"retry", "send-to tasks", stopcards.DROP_IT})

    def test_wait_says_nothing_of_a_read_the_run_has_moved_on_from(self):
        run = self.stopped()
        (event,) = [e for e in self.events("stop") if e.get("reason_code") == "fresh-read"]
        self.engine._stop_run(self.engine.retry(run), "The agent died.", "broken")
        self.engine.save(run)
        self.assertEqual(principal_wait.told_of(self.engine, event), "")

    def test_changed_hooks_stop_the_run_before_the_reader_starts(self):
        run = self.build(self.sent(2))
        self.tools.files_on_disk[self.tools.work / ".claude" / "settings.json"] = HOOKS
        run = self.review(run)
        self.assertEqual((run.stands, run.reason_code, self.readers(), run.fresh_read["state"]), ("stop", "rule", [], "due"))
        self.assertIn("adds or changes hooks", run.reason)
        run = self.engine.retry(run)  # one that isn't the person's own accepts no hooks
        self.assertEqual((run.stands, self.readers()), ("stop", []))
        run = self.engine.retry(run, accept_hooks=True)
        self.assertEqual((run.stands, len(self.readers()), run.fresh_read["state"]), ("working", 1, "reading"))

    def test_changed_local_settings_are_put_back_before_the_reader_starts(self):
        run = self.build(self.sent(2))
        wrote, self.tools.local = self.tools.local, HOOKS
        self.review(run)
        self.assertEqual((len(self.readers()), self.tools.local), (1, wrote))
        self.assertLess(*(next(at for at, e in enumerate(self.engine.store.history()) if e["type"] == kind) for kind in ("settings_restored", "fresh_read_started")))

    def test_each_failed_read_stops_with_no_advice_and_no_second_read(self):
        def limit():
            self.now += self.readers()[-1]["limit"] + 1

        cases = {
            "error": lambda: self.answer("boom", code=1, is_error=True),
            "usage limit": lambda: self.answer("Claude AI usage limit reached|999", code=1, is_error=True),
            "time limit": limit,
            "no advice line": lambda: self.answer("I think it is fine."),
            "two answers": lambda: self.answer("ADVICE: go on\nADVICE: drop\n"),
            "empty": lambda: self.answer(""),
        }
        for name, fail in cases.items():
            with self.subTest(name):
                self.setUp()
                self.sent(3)
                fail()
                run = self.tick()
                self.assertEqual((run.stands, run.reason_code, run.fresh_read["advice"]), ("stop", "fresh-read", ""))
                self.assertIn("there is no advice", run.reason)
                run = self.sent(1, self.engine.retry(run))
                self.assertEqual((len(self.readers()), run.stands), (1, "working"))

    def test_an_answer_with_no_advice_is_still_kept(self):
        run = self.stopped("I think it is fine.")
        self.assertEqual((self.engine.store.files(run) / "fresh-read.md").read_text(encoding="utf-8"), "I think it is fine.\n")

    def test_a_reader_that_cannot_start_stops_the_run(self):
        with mock.patch.object(self.tools, "start_reviewer", side_effect=ToolError("no claude")):
            run = self.sent(3)
        self.assertEqual((run.stands, run.reason_code), ("stop", "fresh-read"))
        self.assertIn("no claude", run.reason)
        self.assertFalse(Path(run.fresh_read["folder"], "checkout").exists())

    def test_a_tick_that_dies_at_the_launch_ends_by_the_time_limit(self):
        run = self.sent(2)
        run = self.build(run)
        with mock.patch.object(self.tools, "start_reviewer", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.review(run)
        run = self.tick()
        self.assertEqual((run.stands, run.fresh_read["state"]), ("working", "reading"))
        self.now += run.fresh_read["limit"] + 1
        run = self.tick()
        self.assertEqual((run.stands, run.reason_code), ("stop", "fresh-read"))
        self.assertFalse(Path(run.fresh_read["folder"], "checkout").exists())
        self.assertEqual(self.readers(), [])


class Choosing(Reading):
    def test_to_go_on_builds_with_the_findings_and_the_rounds_used(self):
        run = self.stopped()
        loops, rounds, sender, prompt = dict(run.loops), run.rounds, run.sender, run.next_prompt
        before = self.prompts()
        run = self.engine.retry(run)
        self.assertEqual((run.stands, run.current["id"], run.fresh_read["state"]), ("working", "build", "chosen"))
        self.assertEqual((run.rounds, sender), (rounds, "ai-review"))
        self.assertEqual(run.loops["ai-review"], loops["ai-review"])  # its rounds stay used
        self.assertGreater(self.prompts(), before)
        self.assertEqual(prompt, "fix.md")
        self.assertIn("ai-review.md", self.said())
        (chosen,) = self.events("fresh_read_chosen")
        self.assertEqual((chosen["choice"], chosen["by"]), ("go on", "person"))

    def test_to_change_the_design_plans_again_from_the_report(self):
        run = self.stopped(ANSWER.replace("go on", "change the design"))
        self.engine.principal = True
        self.tools.own_commits = lambda work, base: ["abc123"]  # `rethink` would refuse the run for these
        run = self.engine.send_to(run, "tasks", "One list, one place.")
        self.assertEqual((run.stands, run.current["id"]), ("working", "tasks"))
        self.assertIn(str(self.engine.store.files(run) / "fresh-read.md"), self.said())
        (chosen,) = self.events("fresh_read_chosen")
        self.assertEqual((chosen["choice"], chosen["by"]), ("change the design", "principal"))
        run = self.build(self.plan(run))
        self.sent(3, run)
        self.assertEqual(len(self.readers()), 1)

    def test_the_principal_drops_only_after_the_person_answered_a_question_on_it(self):
        run = self.stopped()
        self.engine.principal, self.engine.environ = True, {}
        with self.assertRaisesRegex(stops.Refused, "needs the word of the person"):
            self.engine.drop(run, "Not worth it.")
        self.assertEqual(self.load().stands, "stop")
        card = {"ask": "Drop it?", "why_now": ["The read says so."], "options": [[1, "Yes"], [2, "No"]], "picked": 1, "why": "Advised.", "holds_up": "repo/DE-1."}
        asks.record(self.engine, asks.principal_row("ask|1", {"card": card, "since": "", "number": 1}), "Yes", "chat")
        self.engine.drop(self.load(), "They said yes.")
        (chosen,) = self.events("fresh_read_chosen")
        self.assertEqual((chosen["choice"], chosen["by"]), ("drop", "principal"))

    def test_only_a_yes_to_a_drop_of_this_run_lets_the_principal_drop(self):
        cases = {
            "another question": [("Which table?", "Yes, the old one", "repo/DE-1.")],
            "another run, which this one waits behind": [("Drop it?", "Yes", "repo/DE-2.")],
            "a yes taken back": [("Drop it?", "Yes", "repo/DE-1."), ("Drop it?", "No, keep it", "repo/DE-1.")],
        }
        for name, said in cases.items():
            with self.subTest(name):
                self.setUp()
                run = self.stopped()
                self.engine.principal, self.engine.environ = True, {}
                for ask, choice, holds_up in said:
                    card = {"ask": ask, "why_now": [], "options": [[1, choice]], "picked": 1, "why": "", "holds_up": holds_up}
                    asked = asks.principal_row("ask|1", {"card": card, "since": "", "number": 1})
                    asked.holds = ["repo/DE-1", "repo/DE-2"]  # what the list counts as held up
                    asks.record(self.engine, asked, choice, "chat")
                with self.assertRaises(stops.Refused):
                    self.engine.drop(run, "Not worth it.")

    def test_you_drop_it_as_ever(self):
        self.engine.drop(self.stopped(), "Not worth it.")
        self.assertEqual([e["by"] for e in self.events("fresh_read_chosen")], ["person"])

    def test_a_move_while_it_reads_stops_it_and_its_answer_changes_nothing(self):
        moves = {
            "drop": lambda run: self.engine.drop(run, "Stop."),
            "send-to": lambda run: self.engine._send_back(run, "Plan again.", "tasks", stopped=True),
            "override": lambda run: self.engine.accept(run),
        }
        for name, move in moves.items():
            with self.subTest(name):
                self.setUp()
                run = self.sent(3)
                move(run)
                self.assertEqual((self.tools.stopped.count(5001), run.fresh_read["state"]), (1, "off"))
                before = self.load()
                self.answer()
                after = self.tick()
                self.assertEqual((after.stands, after.step, after.reason), (before.stands, before.step, before.reason))
                self.assertEqual([e["advice"] for e in self.events("fresh_read_ended")], [""])

    def test_a_restart_while_it_reads_stops_it_and_the_new_run_hears_nothing(self):
        self.sent(3)
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, restart=True)
        self.assertEqual((self.tools.stopped.count(5001), run.fresh_read), (1, {}))
        self.answer()
        self.assertEqual(self.tick().stands, run.stands)
        self.assertEqual([e["advice"] for e in self.events("fresh_read_ended")], [""])


class AtTheCommandLine(unittest.TestCase):
    YES = ("yes", "YES", "Yes.", "Yes!", "yes?", "yes (recommended)")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        (self.tmp / "config.toml").write_text("[repos.r]\npath = '/'\n", encoding="utf-8")
        for patch in (
            mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(self.tmp / "config.toml"), "XDG_STATE_HOME": tmp.name, "CLAUDECODE": "1"}),
            mock.patch("workshop.acting.sent_by_principal", return_value=True),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        os.environ.pop("WORKSHOP_VIA", None)
        self.store = Store(cli.state_root())
        run = Run("r", "1", "/x", "main", test_asks.PIPELINE, stands="stop", step=2, reason="The fresh read of this run advises to drop.", reason_code="fresh-read")
        self.store.save(run)
        self.store.event(run, "fresh_read_ended", read="a1", step="verify", minutes=1.0, advice="drop", failed="")

    def run_main(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = cli.main(list(argv))
        return code, out.getvalue()

    def test_a_drop_from_the_chat_of_the_principal_is_refused(self):
        _, said = self.run_main("drop", "r/1", "Not worth it.")
        self.assertIn("needs the word of the person", said)
        self.assertEqual(self.store.load("r", "1").stands, "stop")

    def ask(self, ask="Drop it?", first="Drop it", holds_up="r/1 waits."):
        card = f"Ask: {ask}\nWhy now: The read says so.\nOption 1: {first}\nOption 2: No, keep it\nRecommendation: 1, the read advised it.\nHolds up: {holds_up}\n"
        (self.tmp / "card.md").write_text(card, encoding="utf-8")
        code, said = self.run_main("ask", str(self.tmp / "card.md"))
        self.assertEqual(code, 0, said)
        return re.search(r"\d+", said)[0]

    def decide(self, number, choice):
        code, said = self.run_main("decide", number, choice)
        self.assertEqual(code, 0, said)

    def dropped(self):
        """Whether the Principal could drop the run."""
        _, said = self.run_main("drop", "r/1", "Not worth it.")
        over = self.store.load("r", "1").over
        self.assertNotEqual(over, "needs the word of the person" in said, said)
        return over

    def test_a_whole_yes_to_the_set_question_lets_the_principal_drop(self):
        cases = {
            **{typed: ({}, typed) for typed in self.YES},
            "the number of the option": ({}, "1"),
            "the words of the option": ({}, "drop it"),
            "drop, typed": ({"first": "Yes"}, "Drop."),
            "the question in capitals": ({"ask": "DROP IT?"}, "1"),
            "an option with its cost, by number": ({"first": "Drop it. The branch is lost."}, "1"),
            "an option with its cost, by yes": ({"first": "DROP IT. It frees the slot, but the work is lost."}, "yes"),
            "an option with its cost, by its words": ({"first": "Drop it. The branch is lost."}, "drop it. the branch is lost"),
            "a drop typed beside an option with its cost": ({"first": "Drop it. The branch is lost."}, "drop it"),
        }
        for name, (card, choice) in cases.items():
            with self.subTest(name):
                self.setUp()
                self.decide(self.ask(**card), choice)
                self.assertTrue(self.dropped())

    def test_any_other_question_or_answer_lets_the_principal_drop_nothing(self):
        cases = {
            "more in the question": ({"ask": "Drop it? The design is wrong."}, "1"),
            "less in the question": ({"ask": "Drop"}, "1"),
            "a second run on the line": ({"holds_up": "r/1 and r/2 wait."}, "1"),
            "another run on the line": ({"holds_up": "r/2 waits."}, "1"),
            "a no": ({}, "2"),
            "a yes with more to it": ({}, "Yes, after one more round"),
            "an option with more to it": ({"first": "Drop it after one more round"}, "yes"),
            "a no that says drop": ({}, "Drop nothing"),
            "a drop taken back in the same words": ({}, "Drop it. No wait, keep it"),
            "an option with a condition": ({"first": "Drop it only if the tests fail"}, "1"),
            "an option that goes on": ({"first": "Yes, go on"}, "1"),
            "an option with its cost, not picked": ({"first": "Drop it. The branch is lost."}, "2"),
            **{f"{typed} to a card that advises to go on": ({"first": "Go on"}, typed) for typed in self.YES},
        }
        for name, (card, choice) in cases.items():
            with self.subTest(name):
                self.setUp()
                self.decide(self.ask(**card), choice)
                self.assertFalse(self.dropped())

    def test_a_yes_in_any_form_is_logged_as_the_option_advised(self):
        for typed in self.YES:
            self.decide(self.ask(first="Go on"), typed)
        self.assertEqual([(e["choice"], e.get("option")) for e in self.store.history() if e["type"] == "decided"], [("Go on", 1)] * len(self.YES))

    def test_a_new_question_on_the_run_ends_an_older_yes(self):
        later = {
            "still open": lambda: self.ask("Go on?", "Go on"),
            "answered": lambda: self.decide(self.ask("Go on?", "Yes"), "1"),
            "taken back": lambda: self.run_main("ask", "drop", self.ask("Go on?", "Go on")),
            "the same one again": self.ask,
            "with another run": lambda: self.ask("Go on?", "Go on", "r/1 and r/2 wait."),
        }
        for name, then in later.items():
            with self.subTest(name):
                self.setUp()
                self.decide(self.ask(), "yes")
                then()
                self.assertFalse(self.dropped())
        with self.subTest("on another run alone"):
            self.setUp()
            self.decide(self.ask(), "yes")
            self.ask("Go on?", "Go on", "r/2 waits.")
            self.assertTrue(self.dropped())

    def test_a_yes_from_before_the_read_ended_lets_the_principal_drop_nothing(self):
        self.decide(self.ask(), "yes")
        self.store.event(self.store.load("r", "1"), "fresh_read_ended", read="a2", step="verify", minutes=1.0, advice="drop", failed="")
        self.assertFalse(self.dropped())

    def test_the_answer_to_a_question_is_logged_with_the_runs_it_names(self):
        (self.tmp / "card.md").write_text(test_asks.CARD + "Holds up: r/1 waits.\n", encoding="utf-8")
        self.assertEqual(self.run_main("ask", str(self.tmp / "card.md"))[0], 0)
        (found,) = [one for one in json.loads(self.run_main("needs-you", "--json")[1])["decisions"] if one["kind"] == "lead"]
        code, said = self.run_main("decide", str(found["number"]), "1")
        self.assertEqual(code, 0, said)
        self.assertEqual([e["runs"] for e in self.store.history() if e["type"] == "decided"], [["r/1"]])

    def test_an_answer_is_logged_with_the_option_picked_and_own_words_with_none(self):
        self.decide(self.ask(), "2")
        self.decide(self.ask(), "Ask me tomorrow")
        self.assertEqual([e.get("option") for e in self.store.history() if e["type"] == "decided"], [2, None])


class HiddenTests(Reading):
    SECRET = "assert totals_of(basket_of_three) == Decimal('17.40')"

    def test_neither_the_planner_nor_the_builder_gets_the_text_of_a_hidden_test(self):
        tree = self.kept() / hidden.FOLDER / hidden.TREE
        tree.mkdir(parents=True)
        (tree / "test_totals.py").write_text(f"def test_totals():\n    {self.SECRET}\n", encoding="utf-8")
        run = self.sent(2)
        (self.kept() / "proof.md").write_text(self.SECRET, encoding="utf-8")
        self.review(self.build(run))
        self.answer(f"## Cause\n\nThe proof says:\n{self.SECRET}\n\nADVICE: change the design\n")
        with mock.patch("workshop.hidden.in_pipeline", return_value=True):  # the step that writes them isn't in this pipeline
            run = self.tick()
        report = (self.engine.store.files(run) / "fresh-read.md").read_text(encoding="utf-8")
        self.assertIn("ADVICE: change the design", report)
        self.assertNotIn(self.SECRET, report + run.reason)
        run = self.engine.send_to(run, "tasks", "Plan again.")
        self.build(self.plan(run))
        self.assertNotIn(self.SECRET, "".join(text for _, text in self.tools.prompts))


class Properties(Reading):
    def test_the_count_never_goes_down(self):
        """A rule that always holds, on random runs of acts from a fixed seed."""
        for seed in range(12):
            with self.subTest(seed=seed):
                self.setUp()
                rng, run = random.Random(seed), self.begin()
                count, walked = 0, []
                for _ in range(14):
                    at = run.current["id"] if run.current else ""
                    if run.stands == "working" and at == "build" and run.fresh_read.get("state") != "reading":
                        acts = {"build": self.build, "retry": self.again, "send-to": self.plan_it}
                    elif run.stands == "working" and at == "ai-review":
                        acts = {"send-back": self.review, "rework": self.plan_it}
                        if rng.random() < 0.6:
                            acts = {"send-back": self.review}
                    elif run.stands == "working" and at == "build":
                        acts = {"answer": self.read, "override": lambda run: self.engine.accept(run)}
                    elif run.stands == "working" and at == "tasks":
                        acts = {"plan": self.plan}
                    elif run.stands == "stop":
                        acts = {"retry": self.engine.retry, "override": self.engine.accept, "send-to": self.plan_it}
                    else:
                        break
                    name = rng.choice(sorted(acts))
                    walked.append(name)
                    run = acts[name](run)
                    now = run.fresh_read.get("count", 0)
                    self.assertGreaterEqual(now, count, walked)
                    self.assertLessEqual(len(self.readers()), 1, walked)
                    count = now

    def again(self, run):
        run.stands = "stop"
        return self.engine.retry(run)

    def plan_it(self, run):
        run.stands = "stop"
        return self.engine.send_to(run, "tasks", "Plan again.")

    def read(self, run):
        self.answer()
        return self.tick()

    def test_a_second_tick_or_one_after_a_kill_starts_no_second_read_or_end(self):
        """The same result when run twice, with a tick killed at random places from a fixed seed."""
        engine_class = type(self.engine)
        kills = {
            "launch": lambda: mock.patch.object(self.tools, "start_reviewer", side_effect=KeyboardInterrupt),
            "stop": lambda: mock.patch.object(engine_class, "_stop_run", side_effect=KeyboardInterrupt),
            "close": lambda: mock.patch("workshop.features.fresh_read.reviewer_settings", side_effect=KeyboardInterrupt),
            "save": lambda: mock.patch.object(engine_class, "save", side_effect=KeyboardInterrupt),
        }
        for seed in range(16):
            with self.subTest(seed=seed):
                self.setUp()
                rng = random.Random(seed)
                run = self.build(self.sent(2))
                first = rng.choice(["launch", None])
                if first:
                    with kills[first](), self.assertRaises(KeyboardInterrupt):
                        self.review(run)
                else:
                    self.review(run)
                    self.answer()
                walked = [first]
                for _ in range(6):
                    act = rng.choice(["tick", "advance", "stop", "close", "save", "later"])
                    walked.append(act)
                    if act == "tick":
                        self.tick()
                    elif act == "advance":
                        self.engine.advance(self.load())
                    elif act == "later":
                        self.now += 100_000
                    else:
                        try:
                            with kills[act]():
                                self.tick()
                        except KeyboardInterrupt:
                            pass
                self.now += 100_000
                self.tick()
                run = self.tick()
                self.assertEqual(len(self.readers()), 0 if first else 1, walked)
                self.assertEqual((len(self.events("fresh_read_started")), len(self.events("fresh_read_ended"))), (1, 1), walked)
                self.assertEqual((run.stands, run.reason_code, run.fresh_read["state"]), ("stop", "fresh-read", "ran"), walked)


if __name__ == "__main__":
    unittest.main()

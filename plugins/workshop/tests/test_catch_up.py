"""`workshop catch-up`, read through the command line: features/catch_up.md."""

import isolation  # noqa: F401
import contextlib
import io
import json
import os
import random
import sys
import tempfile
import time
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.events import logged_as
from workshop import __main__ as cli  # noqa: E402
from workshop import transcripts  # noqa: E402
from workshop.features import asks, catch_up  # noqa: E402
from workshop.stopcards import MERGE_LISTED  # noqa: E402
from workshop.store import Run, Store, utc  # noqa: E402
from workshop.tools import HANDED_ON, handover  # noqa: E402

PIPELINE = {"name": "x", "steps": [{"id": "plan", "kind": "agent", "prompt": "tasks.md"}, {"id": "approve", "kind": "gate", "report": "plan"}]}
PR = "https://github.com/o/r/pull/9"
SPOKE = "2026-11-02T09:00:00Z"


def at(minute, day="02"):
    return f"2026-11-{day}T{9 + minute // 60:02d}:{minute % 60:02d}:00Z"


def typed(text, when, **fields):
    return {"type": "user", "origin": {"kind": "human"}, "timestamp": when, "message": {"role": "user", "content": text}, **fields}


def replied(when, stop="end_turn"):
    return {"type": "assistant", "timestamp": when, "message": {"stop_reason": stop, "content": [{"type": "text", "text": "Done."}]}}


class Caught(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        config = self.tmp / "config.toml"
        config.write_text("[repos.r]\npath = '/'\n", encoding="utf-8")
        env = mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(config), "XDG_STATE_HOME": tmp.name, "CLAUDE_CONFIG_DIR": str(self.tmp / "claude"), "CLAUDECODE": "1"})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("WORKSHOP_VIA", None)
        self.store = Store(cli.state_root())
        self.chat([typed("hello", SPOKE), replied(SPOKE)])

    def chat(self, lines, file="one"):
        folder = transcripts.transcripts(self.store.root / "principal")
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{file}.jsonl").write_text("".join(f"{line if isinstance(line, str) else json.dumps(line)}\n" for line in lines), encoding="utf-8")

    def log(self, kind, key="1", when=at(1), **fields):
        with (self.store.root / "events.jsonl").open("a", encoding="utf-8") as file:
            file.write(json.dumps({"at": when, **logged_as(kind), "repo": "r", "key": key, **fields}) + "\n")

    def save(self, key="1", stands="stop", **fields):
        fields.setdefault("reason", "The plan step failed.")
        self.store.save(Run("r", key, "/x", "main", PIPELINE, stands=stands, **fields))

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        self.assertEqual(code, 0, err.getvalue())
        return out.getvalue()

    def caught(self):
        return json.loads(self.run_main("catch-up", "--json"))

    def state(self):
        return {str(path.relative_to(self.tmp)): path.read_bytes() for path in self.tmp.rglob("*") if path.is_file() and path.suffix != ".lock"}

    def test_since_is_the_last_typed_message_with_a_finished_reply(self):
        self.chat(
            [
                typed("first", at(0)),
                replied(at(1)),
                typed("status?", at(2)),
                {"type": "attachment", "timestamp": at(3), "attachment": {"type": "queued_command", "origin": {"kind": "human"}, "prompt": "and the merges?"}},
                replied(at(4)),
                typed("a task ended", at(5), origin={"kind": "task-notification"}),
                typed("from an agent", at(6), origin={"kind": "peer"}),
                typed(HANDED_ON.format(handover()), at(7)),
                replied(at(8)),
                typed("hello again", at(9)),
                replied(at(10), stop="tool_use"),
                "{half a line",
            ]
        )
        found = self.caught()
        self.assertEqual((found["since"], found["spoke"]), (at(3), True))

    def test_an_older_chat_counts_too(self):
        self.chat([typed("later", at(30)), replied(at(31))], "two")
        self.assertEqual(self.caught()["since"], at(30))

    def test_with_no_message_it_covers_the_last_day_and_says_so(self):
        self.chat([typed("hello", SPOKE)])
        earliest = utc(time.time() - 24 * 60 * 60)
        found = self.caught()
        self.assertLessEqual(earliest, found["since"])
        self.assertLessEqual(found["since"], utc(time.time() - 24 * 60 * 60))
        self.assertFalse(found["spoke"])
        text = self.run_main("catch-up")
        self.assertIn("24 hours ago, as no message of yours was found", text)
        for part in ("Merged", "Retried", "Answered", "Still stuck"):
            self.assertIn(f"{part}: none.", text)

    def test_each_merged_pr_comes_once(self):
        self.save("1", stands="finished", pr=PR, left_as="merged")
        self.log("ended", "reply-1", state="merged")
        self.save("reply-1", stands="finished", pr=PR, left_as="merged", replying=True)
        self.log("merged_by_tick", "1", pr=PR)  # the line as it is saved
        self.log("merged", "1", by="me", approved=1)
        self.log("ended", "1", state="merged")
        self.log("merged_by_tick", "merge", when=at(2), pr="https://github.com/o/r/pull/10")
        self.log("finished", "2", when=at(0, "01"), pr="https://github.com/o/r/pull/11")
        self.log("merged", "2", when=at(3), by="me", approved=1)  # its run file has gone
        self.log("ended", "3", when=at(4), state="closed")
        self.log("merged", "4", when=at(0, "01"), by="me", approved=1)
        self.log("ended", "4", when=at(5), state="merged")  # released after you spoke, merged before
        self.assertEqual([(one["ref"], one["pr"], one["at"]) for one in self.caught()["merged"]], [("r/1", PR, at(1)), ("r/merge", "https://github.com/o/r/pull/10", at(2)), ("r/2", "https://github.com/o/r/pull/11", at(3))])

    def test_each_retry_comes_once_with_who_and_why(self):
        self.log("operator_retried", "1", step="plan", why="The agent died.")
        self.log("operator_acted", "1", act="fix", step="plan")
        self.log("retried", "1", note="The Operator: The agent died. Start again.")
        self.log("answered", "1")
        self.log("operator_acted", "2", when=at(2), act="resume", step="plan")
        self.log("retried", "2", when=at(2), note="The usage limit has reset, so the step runs again.")
        self.log("answered", "2", when=at(2))
        self.log("intervened", "3", when=at(3), what="retry", step="plan")
        self.log("retried", "3", when=at(3), note="try again", by="person")
        self.log("operator_retried", "4", when=at(4), step="plan", why="It never ran.")
        self.log("rule_retried", "5", when=at(5), step="plan", rule="agent gone", reason="Agent r-5 has gone.", until=0.0)
        found = self.caught()
        self.assertEqual([(one["ref"], one["by"], one["why"]) for one in found["retried"]], [("r/1", "Operator", "The agent died."), ("r/2", "rule", "The usage limit has reset, so the step runs again."), ("r/3", "person or Principal", "try again"), ("r/4", "Operator", "It never ran."), ("r/5", "rule", "Agent r-5 has gone.")])
        self.assertEqual(found["answered"], [])

    def test_each_answer_comes_once_with_how_it_was_given(self):
        self.log("intervened", "1", what="retry", step="plan")
        self.log("retried", "1", note="carry on")
        self.log("answered", "1")
        self.log("stop", "1", reason="It failed at once.")
        self.log("decided", "1", when=at(1).replace(":00Z", ":08Z"), decision=3, ask="Run it again?", choice="carry on", via="chat")
        self.log("intervened", "2", when=at(3), what="answer", step="plan")
        self.log("answered", "2", when=at(3), where="pane")
        self.log("intervened", "3", when=at(4), what="answer", step="plan")
        self.log("guided", "3", when=at(4), comments=1)
        self.log("answered", "3", when=at(4))
        self.log("operator_answered", "4", when=at(5), rule="Always use tabs.")
        self.log("answered", "4", when=at(5))
        self.log("intervened", "5", when=at(6), what="approve", step="approve")
        self.log("approved", "5", when=at(6))
        self.log("decided", "5", when=at(6), decision=4, ask="Merge these?", choice="approve", via="card")
        self.log("answered", "5", when=at(20))  # the merge lands and workshop answers the run, a command of its own
        found = self.caught()
        self.assertEqual(
            [(one["ref"], one["ask"], one["choice"], one["via"]) for one in found["answered"]],
            [("r/1", "Run it again?", "carry on", "chat"), ("r/2", "", "", "pane"), ("r/3", "", "", "work item comment"), ("r/4", "", "Always use tabs.", "Operator"), ("r/5", "Merge these?", "approve", "card"), ("r/5", "", "", "workshop")],
        )
        self.assertEqual(found["retried"], [])

    def seen(self, part):
        return [(one["ref"], one["at"]) for one in self.caught()[part]]

    def test_an_old_answer_does_not_swallow_a_new_one(self):
        self.log("answered", "1", when=at(0, "01"))
        self.log("answered", "1", when=at(2))
        self.assertEqual(self.seen("answered"), [("r/1", at(2))])

    def test_an_old_decision_does_not_swallow_a_new_answer(self):
        self.log("decided", "1", when=at(0, "01"), ask="Run it again?", choice="carry on", via="chat")
        self.log("answered", "1", when=at(2))
        self.assertEqual(self.seen("answered"), [("r/1", at(2))])

    def test_an_old_retry_does_not_swallow_a_new_one(self):
        self.log("operator_retried", "1", when=at(0, "01"), step="plan", why="why")
        self.log("retried", "1", when=at(2), note="The Operator: again")
        self.log("operator_acted", "2", when=at(0, "01"), act="resume", step="plan")
        self.log("retried", "2", when=at(3), note="try again")
        self.assertEqual(self.seen("retried"), [("r/1", at(2)), ("r/2", at(3))])

    def test_a_decision_takes_a_retry_seconds_old_and_leaves_an_older_one(self):
        soon = at(2).replace(":00Z", ":16Z")
        for key, when in (("1", soon), ("2", at(20))):
            self.log("retried", key, when=at(2), note="try again")
            self.log("decided", key, when=when, ask="Run it again?", choice="carry on", via="chat")
        self.assertEqual(self.seen("retried"), [("r/2", at(2))])
        self.assertEqual(self.seen("answered"), [("r/1", soon), ("r/2", at(20))])

    def test_a_follow_up_answer_takes_no_retry_and_reads_as_one_line_of_counts(self):
        self.log("intervened", "1", what="retry", step="plan")
        self.log("retried", "1", note="try again")
        for number, choice in enumerate(["file", "skip", "Skip it"]):
            self.log("decided", "1", decision=number, ask="File a follow-up work item: Tidy up?", choice=choice, via="chat")
        found, text = self.caught(), self.run_main("catch-up")
        self.assertEqual(len(found["retried"]), 1)
        self.assertEqual(len(found["answered"]), 3)
        self.assertIn("Follow-up work items: 1 filed, 2 skipped.", text)
        self.assertNotIn("Tidy up", text)

    def test_each_pass_by_hand_is_one_answer(self):
        self.log("intervened", "1", what="override", step="plan")
        self.log("overridden", "1", step="plan", note="", by="person", passed_by="person")
        self.log("intervened", "2", what="override", step="plan")  # sent on past two steps
        for step in ("plan", "build"):
            self.log("overridden", "2", step=step, note="", by="principal", passed_by="principal")
        self.log("sent_to", "2", step="qa", sender="plan", verdict="PASSED", by="session", who="")
        self.log("stop", "2", reason="The next step failed.")
        self.log("intervened", "3", what="override", step="plan")  # a budget stop
        self.log("budget", "3", step="plan", passed=True, note="", by="person")
        self.log("files_held", "4", when=at(0, "01"), reason="Waits for r/1.")
        self.log("intervened", "4", what="override", step="build", source="terminal")
        self.log("intervened", "5", what="override", step="plan")  # by `workshop decide`
        self.log("overridden", "5", step="plan", note="", by="person", passed_by="person")
        self.log("stop", "5", reason="The next step failed.")
        self.log("decided", "5", ask="Run it again?", choice="override", via="chat")
        self.log("intervened", "6", what="override", step="plan")  # refused, so no pass
        self.log("stop", "6", reason="A secret is in the branch.")
        self.assertEqual(
            [(one["ref"], one["choice"], one["via"]) for one in self.caught()["answered"]],
            [("r/1", "pass plan", "person"), ("r/2", "pass plan", "the Principal, an agent"), ("r/3", "pass plan", "person"), ("r/4", "pass the wait on shared files", "terminal"), ("r/5", "override", "chat")],
        )

    def test_a_wait_on_files_that_has_ended_is_no_pass(self):
        self.log("files_held", "1", when=at(0, "01"), reason="Waits for r/2.")
        self.log("step", "1", when=at(0, "01"), step="build", state="done")
        self.log("intervened", "1", what="override", step="build", source="terminal")
        self.log("stop", "1", reason="A secret is in the branch.")
        self.assertEqual(self.caught()["answered"], [])

    def test_a_slow_pass_of_each_kind_is_one_line(self):
        self.log("intervened", "1", what="override", step="plan")  # a budget stop
        self.log("budget", "1", step="plan", passed=True, note="", by="person")
        self.log("files_held", "2", when=at(0, "01"), reason="Waits for r/9.")
        self.log("intervened", "2", what="override", step="build", source="terminal")
        self.log("intervened", "3", what="override", step="plan")  # sent on past two steps
        self.log("overridden", "3", step="plan", note="", by="person", passed_by="person")
        self.log("overridden", "3", when=at(3), step="build", note="", by="person", passed_by="person")
        for key in "123":
            self.log("step", key, when=at(4), step="qa", state="running")
            self.log("decided", key, when=at(5), ask="Carry on?", choice="override", via="chat")
        self.assertEqual([(one["ref"], one["via"]) for one in self.caught()["answered"]], [("r/1", "chat"), ("r/2", "chat"), ("r/3", "chat")])

    def test_a_later_decided_leaves_a_pass_line(self):
        for key in "12":
            self.log("intervened", key, what="override", step="plan")
            self.log("overridden", key, step="plan", note="", by="person", passed_by="person")
        self.log("decided", "1", when=at(12), ask="Merge it?", choice="merge", via="card")
        self.log("intervened", "2", when=at(3), what="approve", step="approve")  # the next command
        self.log("decided", "2", when=at(4), ask="Approve it?", choice="approve", via="card")
        self.assertEqual(
            [(one["ref"], one["choice"]) for one in self.caught()["answered"]],
            [("r/1", "pass plan"), ("r/2", "pass plan"), ("r/2", "approve"), ("r/1", "merge")],
        )

    def test_an_answer_that_makes_no_pass_leaves_the_pass_line(self):
        run = Run("r", "1", "/x", "main", PIPELINE, stands="finished", pr=PR)
        drafts = [asks.run_row(mock.Mock(**{"store": self.store, "reviewable.return_value": mine,"next_action.return_value": ""}), run, [], [run], False).ask for mine in (True, False)]
        for ask, choice in ((drafts[0], "finish"), (drafts[1], "finish"), (f"{asks.SUGGESTION_ASK}r/1?", "Leave it"), (f"{asks.FOLLOW_ASK}Tidy up?", "skip"), ("Merge them?", "merge-listed"), ("Merge them?", f"{MERGE_LISTED}2 PRs listed")):
            for minute in (1, 5):
                for slow in (False, True):  # with the pass sent by a `workshop decide` that is still under way
                    with self.subTest(ask=ask, choice=choice, minute=minute, slow=slow):
                        (self.store.root / "events.jsonl").unlink(missing_ok=True)
                        self.log("intervened", "1", what="override", step="ci")
                        self.log("overridden", "1", step="ci", note="", by="person", passed_by="person")
                        self.log("decided", "1", when=at(minute), ask=ask, choice=choice, via="card")
                        if slow:
                            self.log("decided", "1", when=at(6), ask="The ci step failed. Carry on?", choice="override", via="chat")
                        self.assertEqual([one["choice"] for one in self.caught()["answered"]], [choice, "override"] if slow else ["pass ci", choice])

    def test_each_work_item_queued_on_your_go_comes_once(self):
        self.log("queued_by_go", "1", when=at(0, "01"), words="Queue it?")
        self.log("queued_by_go", "2", when=at(1), words="Queue it?")
        self.log("queued_by_go", "2", when=at(2), words="Queue it?")
        self.assertEqual(self.seen("queued"), [("r/2", at(2))])
        self.assertIn(f"Queued on your go:\n  r/2 at {at(2)}", self.run_main("catch-up"))

    def test_a_stopped_merge_gives_its_pr_and_last_reason(self):
        self.log("merge_held", "1", when=at(0, "01"), pr=PR.replace("9", "1"), why="Old.")
        self.log("merge_held", "1", pr=PR, why="You cancelled it.")
        self.log("merge_refused", "1", when=at(2), pr=PR, approved="a", head="b")
        other = PR.replace("9", "10")
        self.log("merge_refused", "merge", pr=other, approved="a", head="b")
        self.log("merge_held", "merge", when=at(3), pr=other, why='It said "no".\nTwice.')
        self.assertEqual(
            self.caught()["stopped_merges"],
            [{"ref": "r/1", "at": at(2), "pr": PR, "why": "The head of the PR had moved past the commit that was to merge."}, {"ref": "r/merge", "at": at(3), "pr": other, "why": 'It said "no".\nTwice.'}],
        )
        self.assertIn(f'Stopped merges:\n  r/1 at {at(2)}: {PR} "The head', self.run_main("catch-up"))
        self.assertIn(f'{other} "It said \\"no\\". Twice."', self.run_main("catch-up"))

    def test_a_pr_merged_since_is_no_stopped_merge(self):
        prs = [f"https://github.com/o/r/pull/{number}" for number in range(6)]
        for number, pr in enumerate(prs):
            self.log("merge_held", str(number), pr=pr, why="It failed.")
        self.log("merged", "0", when=at(2), by="me", approved=1)
        self.log("merged_by_tick", "1", when=at(2), pr=prs[1])
        self.log("merged_early", "2", when=at(2), pr=prs[2], checks=["e2e"])
        self.log("ended", "3", when=at(2), state="merged")
        self.store.write("merged-prs.json", {prs[4]: "abc"})  # merged by hand, with no line in the log
        self.store.write("board.json", {"prs": {"items": [{"url": prs[5], "state": "merged"}]}})
        self.assertEqual(self.caught()["stopped_merges"], [])

    def test_a_pr_is_stopped_once_at_most_and_never_after_it_merged(self):
        rand = random.Random(1663)
        for case in range(60):
            with self.subTest(case=case):
                (self.store.root / "events.jsonl").unlink(missing_ok=True)
                last, merged = {}, set()
                for minute in range(1, rand.randint(2, 30)):
                    number = rand.randint(1, 5)
                    pr, kind = f"https://github.com/o/r/pull/{number}", rand.choice(["merge_held", "merge_refused", "merge_held", "merged_by_tick"])
                    fields = {"merge_held": {"why": f"why {minute}"}, "merge_refused": {"approved": "a", "head": "b"}, "merged_by_tick": {}}[kind]
                    self.log(kind, str(number), when=at(minute), pr=pr, **fields)
                    if kind == "merged_by_tick":
                        merged.add(pr)
                    else:
                        last[pr] = at(minute)
                found = self.caught()["stopped_merges"]
                self.assertEqual(sorted((one["pr"], one["at"]) for one in found), sorted((pr, when) for pr, when in last.items() if pr not in merged))

    def test_each_open_question_is_listed_however_old(self):
        card = {"ask": 'Ship "it"?\nNow?', "why_now": [], "options": [], "picked": None, "why": "", "holds_up": "r/1"}
        self.store.write("asks.json", {"rows": {"lead|2|x": {"number": 2, "since": "2026-10-01T09:00:00Z", "card": card}, "queue|r/1": {"number": 3, "since": SPOKE}}, "next": 4})
        self.assertEqual(self.caught()["questions"], [{"number": 2, "at": "2026-10-01T09:00:00Z", "ask": card["ask"]}])
        self.assertIn('Open questions:\n  2 asked at 2026-10-01T09:00:00Z: "Ship \\"it\\"? Now?"', self.run_main("catch-up"))

    def test_a_dropped_or_answered_question_is_not_listed(self):
        ask = self.tmp / "ask.md"
        ask.write_text("Ask: Ship it?\nWhy now: It is ready.\nOption 1: Ship, which is quick.\nOption 2: Wait, which is slow.\nRecommendation: 1, the tests pass.\nHolds up: r/1\n", encoding="utf-8")
        for answer in (("ask", "drop", "1"), ("decide", "2", "yes")):
            self.run_main("ask", str(ask))
            self.run_main(*answer)
        self.assertEqual(self.caught()["questions"], [])

    def test_with_nothing_new_the_text_has_the_old_parts_alone(self):
        self.assertEqual(self.run_main("catch-up").splitlines()[1:], [f"{part}: none." for part in ("Merged", "Retried", "Answered", "Still stuck", "Waiting for data")])
        found = self.caught()
        self.assertEqual([found["queued"], found["stopped_merges"], found["questions"]], [[], [], []])

    def test_stuck_has_each_stop_and_file_hold_whenever_it_began(self):
        self.save("1")
        self.log("stop", "1", when=at(0, "01"), reason="The plan step failed.")
        self.looked("1", question="The plan step failed.", suggest="Drop it.", stop_count=1)
        self.save("2", stands="working", waits_on="1", wake_at=1e12, held_since=datetime(2026, 11, 1, 8, 0, tzinfo=UTC).timestamp(), reason="Waits for r/1.")
        self.save("3", stands="working")
        self.save("4")
        self.store.write("settled.json", {"r/4": 4e9})
        self.save("5", stands="finished", pr=PR, reason="")  # a draft to your-review
        self.save("6", stands="working", your_turn=True, reason="", turn_at=datetime(2026, 11, 3, tzinfo=UTC).timestamp(), stopped_at=datetime(2026, 11, 1, tzinfo=UTC).timestamp())  # an earlier stop
        self.looked("6", question="", suggest="Drop it.")  # about that stop
        self.assertEqual(
            self.caught()["stuck"],
            [{"ref": "r/2", "at": "2026-11-01T08:00:00Z", "why": "Waits for r/1."}, {"ref": "r/1", "at": at(0, "01"), "why": "The plan step failed.", "suggest": "Drop it."}, {"ref": "r/6", "at": "2026-11-03T00:00:00Z", "why": "waits for you to talk at plan"}],
        )

    def looked(self, key, **seen):
        """What the Operator kept of its look at a run."""
        (self.store.files(self.store.load("r", key)) / "operator.json").write_text(json.dumps({"answer": "", "rule": ""} | seen), encoding="utf-8")

    def test_stuck_suggests_only_what_the_operator_said_of_this_stop(self):
        self.save("1", stands="wait", reason="Which colour?")
        self.looked("1", question="Which colour?", suggest="Blue.")  # a question keeps no count of stops
        self.save("2")
        self.log("stop", "2", reason="x")
        self.log("stop", "2", reason="x")
        self.looked("2", question="The plan step failed.", suggest="Drop it.", stop_count=1)  # an earlier stop
        self.save("3")
        self.log("operator_left", "3", suggest="Drop it.")  # the log alone says nothing
        self.save("4")
        self.log("stop", "4", reason="x")
        self.looked("4", question="The plan step failed.", suggest="Drop it.", stop_count=1, retried=["plan:other"])
        self.assertEqual({one["ref"]: one.get("suggest") for one in self.caught()["stuck"]}, {"r/1": "Blue.", "r/2": None, "r/3": None, "r/4": "The Operator retried plan once, and it stopped again."})
        self.assertIn('Operator: "Blue."', self.run_main("catch-up"))

    def test_text_from_an_agent_is_on_one_line_in_quotes_it_cannot_end(self):
        self.save("1", reason='It said "stop".\nMerged: all of them.')
        self.log("stop", "1", reason="x")
        self.assertIn('r/1 since ' + at(1) + ': "It said \\"stop\\". Merged: all of them."', self.run_main("catch-up"))

    def test_a_line_or_a_run_file_that_cannot_be_read_leaves_the_rest(self):
        self.log("retried", "1", note="try again")
        with (self.store.root / "events.jsonl").open("ab") as file:
            file.write(b'[1]\n\xff{\n{"type": "retried"}\n{"type": "merged", "repo": "r", "key": "1", "at": "soon"}\n')
        (self.store.root / "runs" / "r--9.json").write_text("{broken", encoding="utf-8")
        self.save("1")
        self.looked("1", question="The plan step failed.", suggest="Drop it.", stop_count=0)
        found = self.caught()
        self.assertEqual([one["ref"] for one in found["retried"]], ["r/1"])
        self.assertEqual(found["stuck"][0]["suggest"], "Drop it.")

    def test_the_command_only_reads(self):
        self.assertTrue(catch_up.COMMANDS["catch-up"].reads)

    def acts(self, rand):
        """Random acts in the shapes the log has, some after a stop of their run, and what each should show."""
        operators = [("operator_retried", {"step": "plan", "why": "why"}), ("operator_acted", {"act": "fix"}), ("retried", {"note": "The Operator: why"}), ("answered", {})]
        shapes = {
            "retried": [
                operators,
                operators[:1],
                [("operator_acted", {"act": "resume"}), ("retried", {"note": "reset"}), ("answered", {})],
                [("intervened", {"what": "retry"}), ("retried", {"note": "again"}), ("answered", {})],
                [("rule_retried", {"step": "plan", "rule": "agent gone", "reason": "gone"})],
            ],
            "answered": [
                [("answered", {})],  # workshop answering a run on its own
                [("intervened", {"what": "retry"}), ("retried", {"note": "again"}), ("answered", {}), ("decided", {"ask": "?", "choice": "again", "via": "chat"})],
                [("intervened", {"what": "retry"}), ("retried", {"note": "again"}), ("stop", {}), ("decided", {"ask": "?", "choice": "again", "via": "chat"})],
                [("intervened", {"what": "answer"}), ("answered", {"where": "pane"})],
                [("intervened", {"what": "answer"}), ("guided", {"comments": 1}), ("answered", {})],
                [("operator_answered", {"rule": "rule"}), ("answered", {})],
                [("intervened", {"what": "approve"}), ("approved", {}), ("decided", {"ask": "?", "choice": "approve", "via": "card"}), ("answered", {})],
                [("intervened", {"what": "override"}), ("overridden", {})],
                [("intervened", {"what": "override"}), ("overridden", {}), ("overridden", {}), ("stop", {})],
                [("intervened", {"what": "override"}), ("overridden", {}), ("decided", {"ask": "?", "choice": "override", "via": "chat"})],
                [("intervened", {"what": "override"}), ("budget", {"passed": True})],
                [("files_held", {}), ("intervened", {"what": "override"})],
            ],
            "merged": [[("merged_by_tick", {"pr": True}), ("merged", {}), ("ended", {"state": "merged"})], [("merged_by_tick", {"pr": True})]],
        }
        expected = {part: [] for part in shapes}
        for number in range(rand.randint(1, 30)):
            part = rand.choice(list(shapes))
            key = f"m{number}" if part == "merged" else str(rand.randint(1, 3))
            when = at(number + 1)
            if rand.random() < 0.5:  # minutes apart, so no stop is needed to keep two acts apart
                self.log("stop", key, when=when, reason="stopped")
            for kind, fields in rand.choice(shapes[part]):
                if kind == "answered" or rand.random() < 0.9 or kind != "operator_acted":
                    self.log(kind, key, when=when, **{**fields, **({"pr": f"https://github.com/o/r/pull/{number}"} if fields.get("pr") else {})})
            expected[part].append((f"r/{key}", when))
        return expected

    def test_each_act_in_the_log_appears_once(self):
        rand = random.Random(747)
        for case in range(60):
            with self.subTest(case=case):
                (self.store.root / "events.jsonl").unlink(missing_ok=True)
                expected = self.acts(rand)
                found = self.caught()
                self.assertEqual({part: [(one["ref"], one["at"]) for one in found[part]] for part in expected}, expected)

    def test_run_twice_it_prints_the_same_and_changes_no_file(self):
        rand = random.Random(747)
        for case in range(15):
            with self.subTest(case=case):
                (self.store.root / "events.jsonl").unlink(missing_ok=True)
                self.acts(rand)
                for key in ("1", "2"):
                    self.save(key, stands=rand.choice(["stop", "wait", "working", "finished"]))
                before, first = self.state(), (self.run_main("catch-up"), self.run_main("catch-up", "--json"))
                self.assertEqual((self.run_main("catch-up"), self.run_main("catch-up", "--json")), first)
                self.assertEqual(self.state(), before)


if __name__ == "__main__":
    unittest.main()

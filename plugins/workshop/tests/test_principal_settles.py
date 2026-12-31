"""The Principal settles a gate after the merge with a proof for each step: features/release_steps.md."""

import isolation  # noqa: F401
import contextlib
import io
import json
import random
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import board_acceptance_world as world  # noqa: E402
import test_engine_after_merge as landing_tests  # noqa: E402
from fakes import FakeSource  # noqa: E402
from workshop import acting, owners, tools  # noqa: E402
from workshop.boardview import full_pile, heading  # noqa: E402
from workshop.features import principal_wait, release_steps, status  # noqa: E402
from workshop.launch import risk_for  # noqa: E402
from workshop.shell import ToolError  # noqa: E402

STEPS = "- Rotate the key.\n- Refresh the data."


class Gates(unittest.TestCase):
    URL = landing_tests.Deploy.URL
    delivered, merged = landing_tests.Deploy.delivered, landing_tests.Deploy.merged

    def setUp(self):
        landing_tests.Deploy.setUp(self)
        self.risk = "low"
        self.engine.risk_for = lambda run: self.risk
        self.home = str(self.engine.store.root / "principal")
        self.session = [("s1", self.home)]
        patch = mock.patch.object(acting, "sessions", lambda: list(self.session))
        patch.start()
        self.addCleanup(patch.stop)

    def write(self, run, name, text):
        (self.engine.store.files(run) / name).write_text(text, encoding="utf-8")

    def at_release(self, steps=STEPS, build=None):
        run = self.delivered()
        self.write(run, "build.md", f"# Build\n\n## Release steps\n\n{steps if build is None else build}\n")
        self.merged("main", f"## Release steps\n\n{steps}")
        return self.engine.land(run)

    def at_checks(self, needs="- Look at the dashboard.", body="## After merge\n\n- x"):
        self.merged("main", body)
        run = self.engine.advance(self.engine.land(self.delivered()))
        self.write(run, "after-merge.md", f"## Needs you\n\n{needs}\n\nVERDICT: PERSON\n")
        self.tools.statuses[run.step_agent] = "idle"
        return self.engine.advance(run)

    def prove(self, *proofs):
        return release_steps.prove(self.engine, ["prove", "r/7", *proofs])

    def saved(self):
        return self.engine.store.load("r", "7")

    def decisions(self):
        path = self.engine.store.root / "audit.jsonl"
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def marks(self):
        return len(self.engine.store.history()), len(self.source.reports), self.decisions()

    def events(self, kind):
        return [e for e in self.engine.store.history() if e.get("held_as", e["type"]) == kind]

    def test_one_command_settles_the_release_gate_with_a_proof_of_each_step(self):
        run = self.at_release()
        self.assertTrue(run.for_principal)
        secret = "ghp_" + "a1B2" * 9
        with contextlib.redirect_stdout(io.StringIO()):
            self.prove("vault shows version 3", f"the table has 10 rows, read with {secret}")
        run = self.saved()
        self.assertEqual((run.how, run.label), ("merged", "in prod"))
        [event] = self.events("gate_proved")
        self.assertEqual([one["proof"] for one in event["proofs"]][0], "vault shows version 3")
        [comment] = [said for said in self.source.reports if "The Principal settled" in said]
        self.assertIn("Refresh the data.", comment)
        for text in (comment, self.decisions()):
            self.assertIn("vault shows version 3", text)
            self.assertNotIn(secret, text)
        self.assertEqual((self.events("intervened"), self.events("approved")), ([], []))

    def test_it_settles_the_checks_left_after_the_merge_too(self):
        run = self.at_checks()
        self.assertEqual((run.current["id"], run.for_principal), ("after-merge-by-hand", True))
        self.prove("the dashboard reads 0 errors")
        self.assertNotEqual((self.saved().stands, (self.saved().current or {}).get("id")), ("wait", "after-merge-by-hand"))
        self.assertEqual(len(self.events("gate_proved")), 1)

    def test_a_missing_or_blank_proof_is_refused_and_changes_nothing(self):
        self.at_release()
        before = self.marks()
        for proofs in ((), ("one",), ("one", "  "), ("one", "two", "three")):
            with self.subTest(proofs=proofs), self.assertRaisesRegex(ToolError, "needs 2 proofs"):
                self.prove(*proofs)
        with self.assertRaisesRegex(ToolError, "2. Refresh the data"):
            self.prove("one")
        self.assertEqual((self.marks(), self.saved().for_principal), (before, True))

    def test_high_risk_no_risk_and_by_you_leave_the_gate_with_the_person_and_say_why(self):
        for risk, steps, why in (("high", STEPS, "its risk is high"), ("", STEPS, "no risk label"), ("low", "- By you: sign the form.", "By you:")):
            with self.subTest(why):
                self.setUp()
                self.risk = risk
                run = self.at_release(steps)
                self.assertEqual((run.for_principal, heading(run)), (False, "Needs you"))
                with self.assertRaisesRegex(ToolError, why) as refused:
                    self.prove("a", "b")
                self.assertIn("question box", str(refused.exception))
                self.assertEqual(self.saved().current["id"], "release")

    def test_a_run_that_began_or_was_prepared_as_high_risk_stays_with_the_person_whatever_its_label(self):
        delivered = self.delivered
        for why, cell in (("prepared", ""), ("began", "S-high")):
            with self.subTest(why):
                self.setUp()
                if not cell:
                    self.engine.store.note("r", "prep-7", "rated", risk="high", by="you", suggested="")
                with mock.patch.object(self, "delivered", lambda: delivered(cell=cell)):
                    run = self.at_release()
                self.assertEqual((run.for_principal, heading(run)), (False, "Needs you"))
                with self.assertRaisesRegex(ToolError, "its risk is high"):
                    self.prove("a", "b")

    def test_by_you_in_the_list_of_the_pr_counts_where_the_report_words_it_another_way(self):
        run = self.at_checks(body="## After merge\n\n- By you: read the bill.")
        self.assertFalse(run.for_principal)
        with self.assertRaisesRegex(ToolError, "By you:"):
            self.prove("a")

    def test_a_gate_the_principal_can_settle_counts_against_no_person_while_a_chat_runs(self):
        with mock.patch.object(owners, "principal_live", return_value=True), mock.patch.object(principal_wait, "at_work", return_value=True):
            run = self.at_release()
            saved = owners.Saved(self.engine, {"repos": {}}, True, [run])
            self.assertEqual(full_pile([run], [], 1, theirs=owners.their_gates(saved, [run])), "")
            self.assertNotIn("Workshop: 7 needs you", self.tools.notes)
            with contextlib.redirect_stdout(io.StringIO()) as out:
                status.show_status(self.engine, {"repos": {}})
        self.assertIn("waits for the Principal", out.getvalue())

    @mock.patch.object(owners, "principal_live", lambda store: True)
    def test_wait_tells_the_principal_once_and_no_lead(self):
        self.at_release()
        events = self.engine.store.history()
        [(_, said)] = list(principal_wait.logged(self.engine, events, ""))
        self.assertIn("r/7", said)
        self.assertIn("workshop prove r/7", said)
        self.assertNotIn("waits for the person", said)
        [event] = [e for e in events if e.get("held_as", e["type"]) == "wait"]
        self.assertEqual(principal_wait.told_of(self.engine, event, True), "")

    def test_a_risk_that_rose_puts_the_gate_back_on_the_list_of_the_person(self):
        for risk in ("medium", "high", ""):
            with self.subTest(risk=risk):
                self.setUp()
                self.at_release()
                self.risk = risk
                with self.assertRaises(ToolError):
                    self.prove("a", "b")
                run = self.saved()
                self.assertEqual((run.for_principal, heading(run), run.current["id"]), (False, "Needs you", "release"))
                self.assertIn("Workshop: 7 needs you", self.tools.notes)

    def test_a_gate_that_opened_before_stays_with_the_person(self):
        run = self.at_release()
        run.gate_read = {}
        self.engine.save(run)
        with self.assertRaisesRegex(ToolError, "opened as a gate for the person"):
            self.prove("a", "b")

    def test_steps_that_someone_who_doesnt_steer_edited_stay_with_the_person(self):
        self.source.guard_reason = "eve changed it."
        run = self.at_release()
        self.assertEqual((run.for_principal, heading(run)), (False, "Needs you"))
        self.assertIn("eve changed it.", (self.engine.store.files(run) / "release.md").read_text(encoding="utf-8"))
        with self.assertRaisesRegex(ToolError, "someone who doesn't steer changed its work item") as refused:
            self.prove("a", "b", "c")
        self.assertNotIn("Rotate the key", str(refused.exception))
        self.assertEqual(self.engine.approve(self.saved()).how, "merged")

    def test_a_risk_or_a_list_that_cant_be_read_leaves_the_gate_with_the_person(self):
        def unread(run):
            raise ToolError("no answer")

        for why, set_up in (
            ("risk", lambda: setattr(self.engine, "risk_for", unread)),
            ("report", lambda: None),
            ("key", lambda: None),
        ):
            with self.subTest(why):
                self.setUp()
                set_up()
                build = {"report": "", "key": "\n".join([f"- Load it.\n{'-' * 5}BEGIN PRIVATE KEY{'-' * 5}", *["Ab1/" * 16] * 3])}.get(why)
                if why == "report":
                    run = self.delivered()
                    self.merged("main", f"## Release steps\n\n{STEPS}")
                    run = self.engine.land(run)
                else:
                    run = self.at_release(build=build)
                self.assertEqual((run.current["id"], run.for_principal, heading(run)), ("release", False, "Needs you"))

    def test_waiting_on_data_leaves_the_gate_with_the_person(self):
        run = self.at_release()
        self.engine.wait_on_data(run)
        with self.assertRaisesRegex(ToolError, "waits on data"):
            self.prove("a", "b")

    def test_the_first_answer_holds(self):
        run = self.at_release()
        self.engine.approve(run)
        before = self.marks()
        with self.assertRaisesRegex(ToolError, "isn't at release steps"):
            self.prove("a", "b")
        self.assertEqual(self.marks(), before)
        self.setUp()
        self.at_release()
        self.prove("a", "b")
        before = self.marks()
        with self.assertRaisesRegex(ToolError, "isn't at release steps"):
            self.prove("a", "b")
        with self.assertRaises(KeyError):
            self.engine.approve(self.saved())
        self.assertEqual(self.marks(), before)

    def test_the_log_goes_in_before_the_run_moves(self):
        self.at_release()
        with mock.patch.object(self.engine.store, "decided", side_effect=OSError("full")), self.assertRaises(OSError):
            self.prove("a", "b")
        self.assertEqual((self.saved().current["id"], self.saved().stands, self.events("gate_proved")), ("release", "wait", []))
        with mock.patch.object(self.engine.store, "event", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.prove("a", "b")
        self.assertEqual(self.saved().current["id"], "release")
        self.prove("a", "b")
        self.assertEqual(self.saved().how, "merged")

    def test_only_the_principal_or_the_person_settles_it(self):
        rng = random.Random(1414)
        for _ in range(60):
            self.setUp()
            self.risk = rng.choice(["low", "medium", "high", ""])
            steps = rng.choice([STEPS, "- By you: sign it.\n- Refresh the data.", "- Refresh the data.\n  - by you: check it."])
            kind = rng.choice(["principal", "lead", "agent", "other", "person"])
            self.session = {"principal": [("s1", self.home)], "lead": [("s2", f"{self.home}/stream")], "agent": [("s3", str(self.tools.work)), ("s1", self.home)], "other": [("s4", str(self.root))], "person": []}[kind]
            run = self.at_release(steps)
            proofs = ["p"] * steps.count("\n- ") + ["p"]
            with contextlib.suppress(ToolError):
                self.prove(*proofs)
            settled = self.saved().how == "merged"
            self.assertEqual(settled, kind == "principal" and self.risk in ("low", "medium") and steps == STEPS, (kind, self.risk, steps))
            if not settled:
                self.engine.approve(self.saved())
                self.assertEqual(self.saved().how, "merged")

    def test_a_run_agent_is_refused_the_command(self):
        for name in ("prove", "figure"):
            self.assertTrue(tools.refuses_words([name, "r/7", "x"]), name)


class Labels(world.World):
    """From the label on the work item, through the reader the command line gives the engine, to each list."""

    def owners_listed(self):
        return [one["owner"] for one in json.loads(self.cli("needs-you", "--json")[1])["decisions"]]

    def opened(self, labels, steps=STEPS, by_config=True):
        source = FakeSource()
        source.labels = labels if callable(labels) else lambda key: labels
        self.engine.source_for = lambda run: source
        if by_config:
            self.engine.risk_for = risk_for(self.cfg)
        run = self.add("7", stands="finished", pr=world.url(7), opened=True)
        self.pr(7, move="done", mine=True, state="merged")
        body = f"## Release steps\n\n{steps}"
        (self.store.files(run) / "build.md").write_text(body, encoding="utf-8")
        self.tools.pr = {"state": "MERGED", "isDraft": False, "reviewDecision": "APPROVED", "headRefOid": "one", "baseRefName": "main", "body": body, "mergeCommit": {"oid": "abc"}}
        with mock.patch("workshop.launch.make_source", return_value=source):
            self.assertEqual(self.engine.land(run).current["id"], "release")

    def test_the_label_decides_whose_list_the_gate_is_on(self):
        marks = ("- By you: sign it.", "1. by you: sign it.", "- [ ] **By you:** sign it.", "* __BY YOU:__ sign it.")
        cases = [(["risk-low"], STEPS, False), (["size-s", "Risk-Medium"], STEPS, False), (["risk-high"], STEPS, True), (["risk-low", "risk-high"], STEPS, True), ([], STEPS, True), *((["risk-low"], step, True) for step in marks)]
        for labels, steps, yours in cases:
            with self.subTest(labels=labels, steps=steps), mock.patch.object(owners, "principal_live", return_value=True):
                self.setUp()
                self.opened(labels, steps)
                board, row = self.look(), [("r", "7")]
                self.assertEqual(self.owners_listed(), ["person" if yours else "principal"])
                self.assertEqual(self.waiting_on(board, world.OPERATE), row if yours else [])
                self.assertEqual(self.under(self.listing(board, world.OPERATE), "With the Principal"), [] if yours else row)
                self.assertEqual("waits for the Principal" in self.cli("status")[1], not yours)
                [(_, said)] = principal_wait.logged(self.engine, self.store.history(), "")
                self.assertEqual("waits for the person" in said, yours)
                self.now += 30 * world.HOUR
                self.cli("sample")
                self.assertEqual("1 waiting on you" in self.tools.notes, yours)

    def test_an_engine_given_no_reader_of_risk_reads_the_label_of_the_work_item(self):
        def unread(key):
            raise ToolError("no answer")

        for labels, steps, yours in ((["risk-low"], STEPS, False), (["Risk-Medium"], STEPS, False), (["risk-low", "risk-high"], STEPS, True), (["size-s"], STEPS, True), (unread, STEPS, True), (["risk-low"], "- By you: sign it.", True)):
            with self.subTest(labels=labels, steps=steps), mock.patch.object(owners, "principal_live", return_value=True):
                self.setUp()
                self.opened(labels, steps, by_config=False)
                self.assertEqual(self.owners_listed(), ["person" if yours else "principal"])
                self.assertEqual("waits for the Principal" in self.cli("status")[1], not yours)


if __name__ == "__main__":
    unittest.main()

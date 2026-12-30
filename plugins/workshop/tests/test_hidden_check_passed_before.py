import isolation  # noqa: F401
import json
import random
import unittest
from unittest.mock import patch

from test_hidden_check import ENTRIES, LOG, Checked
from workshop import hidden
from workshop.features.note import note
from workshop.shell import ToolError

LOCKED, STAYS = "A locked account is refused.", "It stays locked."


class Reviewed(Checked):
    def unbounded(self, run):
        """No round cap or fresh read cuts a long run short."""
        run.loops, run.fresh_read = {}, {"state": "spent"}
        self.engine.save(run)

    def back(self, run):
        """A review sends the work back, and the next tick prompts the builder."""
        self.findings = getattr(self, "findings", 0) + 1
        self.unbounded(run)
        return self.engine.advance(self.finish_agent(run, run.step_agent or run.agent, "ai-review", f"## Findings\n\n### F{self.findings} blocking: Lines are lost\n\nVERDICT: CHANGES_NEEDED\n"))


class PassedThenFailed(Reviewed):
    def passed(self, run):
        return [one["line"] for one in run.hidden_passed_before]

    def green_then_back(self):
        return self.build(self.back(self.red(self.to_proof(), 0, 0)))

    def test_it_is_checked_before_any_build(self):
        run = self.green_then_back()
        builds = len(list(self.kept().glob("prompt-build-*.md")))
        self.tools.replies = ["1 | test | the plan moved on"]
        run = self.red(run, 1, 0)
        self.assertEqual((run.current["id"], self.answers()), ("acceptance-tests", [(1, "test")]))
        self.assertEqual(len(list(self.kept().glob("prompt-build-*.md"))), builds)
        self.assertEqual(self.passed(run), [LOCKED, STAYS])

    def test_a_pass_beside_another_failed_line_counts_after_later_proofs(self):
        run = self.build(self.red(self.to_proof(), 1, 0))  # line 2 passes beside the failure of line 1
        self.tools.replies = ["1 | code | no lock"]
        run = self.build(self.red(run, 1, 0))
        run = self.build(self.back(self.red(run, 0, 0)))
        self.tools.replies = ["2 | code | no lock"]
        run = self.red(run, 0, 1)
        self.assertEqual((run.current["id"], self.answers()), ("build", [(1, "code"), (2, "code")]))

    def test_the_check_gets_it_alone_and_the_builder_gets_a_first_failure_after_the_rewrite(self):
        run = self.green_then_back()
        run.hidden_passed_before = run.hidden_passed_before[:1]  # as though line 2 never ran
        self.engine.save(run)
        self.tools.replies = ["1 | test | the plan moved on"]
        run = self.red(run, 1, 1)
        [call] = self.calls()
        self.assertNotIn("## Done line 2", call["prompt"])
        self.assertEqual((run.current["id"], run.hidden_owed, self.answers()), ("acceptance-tests", True, [(1, "test")]))
        run = self.write_again(run)
        self.assertEqual(run.current["id"], "build")
        self.assertIn(f"Done line 2, '{STAYS}'", self.file("proof.md"))

    def test_a_failed_or_unclear_check_goes_to_the_builder(self):
        for reply in (ToolError("claude failed"), "", "1 | maybe | no"):
            self.setUp()
            run = self.green_then_back()
            self.tools.replies = [reply]
            run = self.red(run, 1, 0)
            self.assertEqual((run.current["id"], self.answers()), ("build", [(1, "none")]), reply)

    def test_a_line_passed_by_hand_gets_no_check_and_its_failure_is_no_pass(self):
        for first in (0, 1):
            self.setUp()
            run = self.red(self.to_proof(), first, 0)
            if run.current["id"] != "build":
                run = self.back(run)
            run.passed_lines = [{"key": self.engine._line_key(run, ENTRIES[0]), "line": LOCKED, "note": ""}]
            self.engine.save(run)
            before = list(run.hidden_passed_before)
            run = self.red(self.build(run), 1, 0)
            self.assertEqual((run.current["id"], self.calls(), run.hidden_passed_before), ("ai-review", [], before), first)

    def test_a_test_written_again_leaves_the_record_even_where_its_bytes_are_the_same(self):
        run = self.green_then_back()
        self.tools.replies = ["1 | test | the plan moved on"]
        run = self.write_again(self.red(run, 1, 0), changed="")
        self.assertEqual(self.passed(run), [STAYS])
        run = self.red(run, 1, 0)
        self.assertEqual((run.current["id"], len(self.calls())), ("build", 1))

    def test_a_line_the_rewrite_leaves_alone_stays_in_the_record(self):
        run = self.green_then_back()
        self.tools.replies = ["1 | test | the plan moved on"]
        run = self.write_again(self.red(run, 1, 0))
        self.tools.replies = ["2 | code | no lock"]
        run = self.red(run, 0, 1)
        self.assertEqual(self.answers(), [(1, "test"), (2, "code")])

    def test_a_note_starts_the_reworded_line_afresh_and_keeps_the_other(self):
        for codes, asked in (((1, 0), []), ((0, 1), [(2, "code")])):
            self.setUp()
            self.green_then_back()
            note(self.engine, ["note", "DE-1", "Refuse it for a day.", "--done-line", "1", f"{LOCKED[:-1]} for a day."])
            run = self.engine.store.load("repo", "DE-1")
            self.assertEqual(run.current["id"], "acceptance-tests")
            run = self.write_again(run, changed="test_lock.py")
            if run.current["id"] == "build":
                run = self.build(run)
            self.tools.replies = ["2 | code | no lock"]
            self.red(run, *codes)
            self.assertEqual(self.answers(), asked, codes)

    def test_a_kept_test_that_only_failed_counts_as_first_once_you_have_the_tests_written_again(self):
        run = self.build(self.red(self.to_proof(), 1, 0))
        run.loops["proof"] = 99  # stops at the round cap, where a person can send it on
        self.engine.save(run)
        run = self.engine.send_to(self.red(run, 1, 0), "acceptance-tests", "")
        self.tools.asked.clear()
        run = self.write_again(run, changed="")
        run = self.red(self.build(run), 1, 0)
        self.assertEqual((run.current["id"], self.calls()), ("build", []))

    def test_a_passed_rewrite_stop_runs_the_old_test_and_checks_it_at_once(self):
        run = self.green_then_back()
        self.tools.replies = ["1 | test | the plan moved on"]
        run = self.red(run, 1, 0)
        run = self.engine.accept(self.finish_agent(run, run.step_agent, "acceptance-tests", "VERDICT: BLOCKED\n"))
        self.assertEqual((self.passed(run), run.phase), ([LOCKED, STAYS], "proof-hidden-0"))
        self.tools.replies = ["1 | code | no lock"]
        self.red(run, 1, 0)
        self.assertEqual(self.answers(), [(1, "test"), (1, "code")])

    def test_a_proof_that_stops_partway_leaves_the_record(self):
        run = self.build(self.red(self.to_proof(), 1, 0))
        before = run.hidden_passed_before, run.hidden_failed_before
        run = self.ran(run, "hidden-0", 0)
        run.ruled["proof:process died"] = 1  # the rule has had its go
        self.tools.dead.add(run.command_pid)
        run = self.ran(run, "hidden-1", "lost")  # no readable exit code
        self.assertEqual((run.stands, run.current["id"]), ("stop", "proof"))
        self.assertEqual((run.hidden_passed_before, run.hidden_failed_before), before)

    def test_a_run_saved_without_the_passes_loads_and_checks_only_what_failed_last(self):
        for codes, asked in (((1, 0), []), ((0, 1), [(2, "code")])):
            self.setUp()
            run = self.build(self.red(self.to_proof(), 0, 1))
            path = self.engine.store.path("repo", "DE-1")
            saved = json.loads(path.read_text(encoding="utf-8"))
            del saved["hidden_passed_before"]
            path.write_text(json.dumps(saved), encoding="utf-8")
            self.tools.replies = ["2 | code | no lock"]
            self.red(self.engine.store.load("repo", "DE-1"), *codes)
            self.assertEqual(self.answers(), asked, codes)


class Properties(Reviewed):
    def test_the_record_is_the_same_after_a_save_and_a_load(self):
        """Round trip, over records built from a fixed seed."""
        pick, run = random.Random(1621), self.to_proof()
        words = ("A locked account", "é", "\n", "\t", '"', "'", "{", "}", " ", "- [x]", "`id`")
        for _ in range(200):
            run.hidden_passed_before = [{"key": f"{pick.getrandbits(256):064x}", "line": "".join(pick.choices(words, k=pick.randrange(8)))} for _ in range(pick.randrange(5))]
            self.engine.save(run)
            self.assertEqual(self.engine.store.load("repo", "DE-1").hidden_passed_before, run.hidden_passed_before)

    def test_a_test_is_checked_only_where_an_earlier_proof_ran_it(self):
        """A rule that always holds, over runs built from a fixed seed."""
        pick, checks, firsts = random.Random(1621), 0, 0
        for turn in range(40):
            self.setUp()
            run, ran, seen = self.to_proof(), set(), 0
            written, rewriting = [], []
            for _ in range(14):
                if run.stands != "working":
                    break
                self.unbounded(run)
                if run.current["id"] == "acceptance-tests":
                    rewriting = [(LOCKED, STAYS).index(line) + 1 for line in run.hidden_rewriting]
                    written += rewriting
                    ran -= set(rewriting)
                    run = self.write_again(run, changed=pick.choice(["", "test_lock.py"]) if 1 in rewriting else "")
                elif run.current["id"] == "build":
                    run = self.build(run)
                elif run.current["id"] == "ai-review":
                    run = self.back(run)
                else:
                    codes = pick.choice([0, 0, 1]), pick.choice([0, 0, 1])
                    failed = {line for line, code in zip((1, 2), codes) if code}
                    self.tools.replies = ["\n".join(f"{n} | {pick.choice(['test', 'code', 'code', 'test setup'])} | why" for n in (1, 2)), ""]
                    run = self.red(run, *codes)
                    asked = {line for line, _ in self.answers()[seen:]}
                    self.assertEqual(asked, failed & ran, turn)
                    seen = len(self.answers())
                    checks, firsts = checks + len(asked), firsts + len(failed - ran)
                    ran |= {1, 2}
            self.assertEqual(len(written), len(set(written)), turn)
        self.assertGreater(min(checks, firsts), 20)

    def test_a_proof_cut_off_at_its_end_and_run_again_reaches_the_same_answer(self):
        """Same result when run twice, over proofs built from a fixed seed."""
        pick, self.killed = random.Random(1621), set()
        for turn in range(40):
            earlier = [pick.choice([0, 1]), pick.choice([0, 1])]
            codes = pick.choice([0, 1]), pick.choice([0, 1])
            known, reply = pick.random() > 0.5, "\n".join(f"{n} | {pick.choice(['test', 'code', 'none'])} | why" for n in (1, 2))
            cut = pick.choice(["claude", "proof"])
            whole, again = (self.ends(earlier, codes, known, reply, at) for at in (None, cut))
            self.assertEqual(whole, again, (turn, earlier, codes, known, cut))
        self.assertEqual(self.killed, {"claude", "proof"})

    def ends(self, earlier, codes, known, reply, cut):
        """Where a proof lands after an earlier one, with its tick killed at `cut`."""
        self.setUp()
        run = self.red(self.to_proof(), *earlier)
        if run.current["id"] != "build":
            run = self.back(run)
        run = self.build(run)
        if not known:  # as though no proof had run these tests
            run.hidden_passed_before, run.hidden_failed_before = [], []
            self.engine.save(run)
        run = self.ran(run, "hidden-0", codes[0], LOG)
        event, killed = self.engine.store.event, False

        def claude(*args, **kwargs):
            raise KeyboardInterrupt

        def logged(found, kind, **fields):
            if kind == "proof":
                raise KeyboardInterrupt
            event(found, kind, **fields)

        self.tools.replies = [reply, ""]
        target, name, stand_in = (self.tools, "claude", claude) if cut == "claude" else (self.engine.store, "event", logged)
        log, finished = hidden.command_file(self.kept(), "proof-hidden-1", "log"), self.records() / "proof-hidden-1.exit"
        log.write_text(f"{LOG}\n", encoding="utf-8")
        finished.write_text(f"{codes[1]}\n", encoding="utf-8")
        if cut:
            with patch.object(target, name, stand_in):
                try:
                    run = self.engine.advance(run)
                except KeyboardInterrupt:
                    killed = True
                    self.killed.add(cut)
        if not cut or killed:
            self.tools.replies = [reply, ""]
            run = self.engine.advance(self.engine.store.load("repo", "DE-1"))
        while run.phase.startswith("proof-"):  # a tick killed after a save starts the tests again
            side = int(run.phase.removeprefix("proof-hidden-"))
            run = self.ran(run, f"hidden-{side}", codes[side], LOG)
        return run.current["id"], run.stands, run.hidden_failed_before, [one["line"] for one in run.hidden_passed_before], run.hidden_rewrites, set(self.answers())


if __name__ == "__main__":
    unittest.main()

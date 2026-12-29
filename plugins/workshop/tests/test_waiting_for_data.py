"""A merged run that waits for data: docs/reference/board.md, What waits but not for you."""

import isolation  # noqa: F401
import contextlib
import io
import json
import random
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_board_regression as board_tests  # noqa: E402
import test_engine_after_merge as landing_tests  # noqa: E402
from board_fakes import WIDE, joined  # noqa: E402
from workshop import stops, where  # noqa: E402
from workshop.board import DROP, LOOK, NOW, OPERATE  # noqa: E402
from workshop.boardview import FOR_DATA, Standing, data_line, full_pile, heading, now_view, operations  # noqa: E402
from workshop.engine import REPORT_LINE  # noqa: E402
from workshop.engine_base import AFTER_MERGE_STEP, DAILY  # noqa: E402
from workshop.features import catch_up, page, status  # noqa: E402
from workshop.launch import running  # noqa: E402
from workshop.prompts import __file__ as PROMPTS  # noqa: E402
from workshop.tick import _advance_one  # noqa: E402

SHORT = AFTER_MERGE_STEP["then"]["LATER"]["wait"]
PROMPT = (Path(PROMPTS).parent / "after-merge.md").read_text(encoding="utf-8")


def texts(rng):
    pieces = ["10 runs", '"quoted"', "it's", "\x1b[31mred\x1b[0m", "\t", "é", "x" * 300, "|", "$(rm)", "# heading", " "]
    return "".join(rng.choice(pieces) for _ in range(rng.randint(0, 6)))


class Waiting(unittest.TestCase):
    URL = landing_tests.Deploy.URL
    delivered = landing_tests.Deploy.delivered
    merged = landing_tests.Deploy.merged

    def setUp(self):
        landing_tests.Deploy.setUp(self)
        self.now = [1000.0]
        self.engine.clock = lambda: self.now[0]

    def after_merge(self, base="main"):
        self.merged(base, "## After merge\n\n- x")
        return self.engine.land(self.delivered())

    def report(self, run, text):
        (self.engine.store.files(run) / "after-merge.md").write_text(text, encoding="utf-8")
        self.tools.statuses[run.step_agent] = "idle"
        return self.engine.advance(run)

    def look(self, run, verdict="LATER", said="WAITS: runs that say LATER | 3 of 10 runs"):
        if run.phase != "prompted":
            self.now[0] = max(self.now[0], run.wake_at)
            run = self.engine.advance(run)
        return self.report(run, f"Checked.\n\n{said}\n\nVERDICT: {verdict}\n")

    def view(self, run, expanded):
        standing = Standing([run], [], lambda r: False, [], self.now[0])
        now = now_view([run], [], lambda pr: None, lambda r: "Title", [], [], self.now[0], WIDE, standing=standing, expanded=expanded)
        home = operations([run], [], lambda r: "Title", [], self.now[0], WIDE, standing=standing, expanded=expanded)
        return joined(now), joined(home)

    def test_a_first_later_folds_the_run_under_its_own_group(self):
        run = self.look(self.after_merge())
        for folded, opened in zip(self.view(run, False), self.view(run, True)):
            self.assertIn(f"  {FOR_DATA} 1", folded)
            self.assertNotIn("Title", folded)
            self.assertIn("(look in 6h0m, 3 of 10 runs, for runs that say LATER) Title", opened)
            for other in ("With agents", "─ Needs you"):
                self.assertNotIn(other, folded + opened)

    def test_the_wait_is_a_day_from_the_third_later_on_and_the_tries_never_run_out(self):
        run, waits = self.after_merge(), []
        for _ in range(5):
            run = self.look(run)
            waits.append(run.wake_at - self.now[0])
            self.assertEqual((run.stands, heading(run), run.worktree, running(self.engine)), ("working", FOR_DATA, "", []))
        self.assertEqual(waits, [SHORT, SHORT, DAILY, DAILY, DAILY])
        text = where.text(run, self.engine.store.files(run))
        self.assertIn("waiting for data", text)
        self.assertIn("3 of 10 runs", text)
        self.assertNotIn("tries", text)

    def test_the_engine_reads_the_form_the_prompt_gives(self):
        example = re.search(r"Such as `(WAITS: [^`]+)`", PROMPT)[1]
        run = self.look(self.after_merge(), said=example)
        self.assertEqual((run.data_facts()["waiting_for"], run.data_facts()["progress"]), ("10 runs that say LATER", "3 of 10 runs"))
        self.assertIn("`FOUND: ", PROMPT)

    def test_a_report_with_no_line_or_a_bad_one_still_waits(self):
        for said in ("", "WAITS:", "WAITS: |", "waits for it"):
            with self.subTest(said=said):
                self.setUp()
                run = self.look(self.after_merge(), said=said)
                self.assertEqual(data_line(run, self.now[0]), "waits for its check after the merge, next look in 6h0m")

    def test_a_pass_ends_the_run_as_merged_with_no_question(self):
        run = self.look(self.look(self.after_merge()), "PASS", "")
        run = self.engine.land(run)
        self.assertEqual((run.stands, run.how, run.waits_for_data), ("finished", "merged", False))

    def test_a_fault_needs_you_as_a_follow_up_with_what_was_found(self):
        for said, found in (("FOUND: the pin is missing", "the pin is missing"), ("## Handover\n\n- The list is empty.", "The list is empty")):
            with self.subTest(said=said):
                self.setUp()
                run = self.look(self.look(self.after_merge()), "FAILED", said)
                self.assertEqual((run.stands, heading(run)), ("stop", "Needs you"))
                self.assertTrue(run.reason.startswith(f"Follow-up after release: {found}. A check after the merge failed."), run.reason)
                self.assertEqual(stops.kind(run), stops.FAILURE)

    def test_a_secret_across_the_cut_of_the_line_is_hidden(self):
        token = "ghp_" + "a1B2c3D4e5F6" * 3  # joined here, so no line of this file looks like one
        for name, secret, part in (("token", token, token[:12]), ("password", "postgres://app:" + "hunter2horse" + "@host/db", "hunter2")):
            for before in range(REPORT_LINE - len(secret), REPORT_LINE, 3):
                text = ("x " * REPORT_LINE)[:before - 1] + " " + secret
                with self.subTest(name=name, before=before):
                    self.setUp()
                    run = self.look(self.after_merge(), said=f"WAITS: {text}")
                    self.assertNotIn(part, run.data_wait)
                    self.assertLessEqual(len(run.data_wait), REPORT_LINE)
                    run = self.look(run, "FAILED", f"FOUND: {text}")
                    self.assertIn("Follow-up after release: x x", run.reason)
                    self.assertNotIn(part, run.reason + "".join(self.source.sent))

    def test_a_look_under_way_is_with_agents_and_a_second_one_is_refused(self):
        run = self.look(self.after_merge())
        run = self.engine.retry(run)
        self.assertEqual((run.phase, heading(run)), ("prompted", "With agents"))
        with self.assertRaises(stops.Refused):
            self.engine.retry(run)

    def test_a_look_at_once_keeps_a_run_on_daily_looks(self):
        run = self.after_merge()
        for _ in range(4):
            run = self.look(run)
        stops.check(self.engine, run, "retry")
        run = self.look(self.engine.retry(run))
        self.assertEqual((run.wake_at - self.now[0], run.loops["after-merge"]), (DAILY, 5))

    def test_a_drop_stops_the_looks_and_leaves_it_merged(self):
        run = self.look(self.after_merge())
        self.now[0] = run.wake_at + 1  # due, with no look begun
        self.assertIn("the look is due", data_line(run, self.now[0]))
        run = self.engine.drop(run)
        _advance_one(self.engine, run)
        run = self.engine.store.load(run.repo, run.key)
        self.assertEqual((run.stands, run.wake_at, run.waits_for_data), ("finished", 0.0, False))

    def test_preprod_waits_for_prod_with_no_agent(self):
        run = self.after_merge("dev")
        for _ in range(3):
            run = self.look(run)
        self.assertEqual(run.wake_at - self.now[0], SHORT)
        self.assertEqual((data_line(run, self.now[0]), run.data_facts()["waiting_for"]), ("waits for prod", "prod"))
        self.now[0] = run.wake_at
        run = self.engine.retry(run)
        self.assertEqual((run.phase, heading(run)), ("", FOR_DATA))
        self.tools.reaches = True
        self.now[0] = run.wake_at
        self.assertEqual(self.engine.advance(run).phase, "prompted")

    def stopped_for_tries(self, **fields):
        """A run as an older workshop left it after its last try."""
        run = self.after_merge()
        run.ended("after-merge", "LATER")
        run.loops["after-merge"] = 4
        self.engine._stop_run(run, "after-merge still says LATER after 3 tries.", "rounds")
        for name, value in fields.items():
            setattr(run, name, value)
        self.engine.save(run)
        return run

    def ticked(self, run):
        _advance_one(self.engine, run)
        return self.engine.store.load(run.repo, run.key)

    def test_a_run_stopped_for_want_of_tries_waits_again_once_the_hold_is_off(self):
        run = self.ticked(self.stopped_for_tries(hold_reason="mine"))
        self.assertEqual(run.stands, "stop")
        run.hold_reason = ""
        self.engine.save(run)
        run = self.ticked(run)
        self.assertEqual((run.stands, run.wake_at, run.worktree, heading(run)), ("working", 1000.0 + DAILY, "", FOR_DATA))

    def test_property_a_tick_before_the_next_look_changes_nothing(self):
        rng = random.Random(1372)
        for case in range(12):
            with self.subTest(case=case):
                self.setUp()
                if case % 2:
                    run = self.ticked(self.stopped_for_tries())
                else:
                    run = self.after_merge(rng.choice(["main", "dev"]))
                    for _ in range(rng.randint(1, 5)):
                        run = self.look(run)
                before = run.saved(), self.engine.store.events(run)
                for at in sorted(rng.uniform(self.now[0], run.wake_at - 1) for _ in range(2)):
                    self.now[0] = at
                    run = self.ticked(run)
                self.assertEqual((run.saved(), self.engine.store.events(run)), before)

    def test_one_look_starts_after_a_long_sleep(self):
        run = self.look(self.after_merge())
        self.now[0] = run.wake_at + 10 * DAILY
        run = self.ticked(run)
        prompted = (run.phase, len(self.engine.store.events(run)))
        run = self.ticked(run)
        self.assertEqual((run.phase, len(self.engine.store.events(run))), prompted)

    def random_waiting(self, rng, key):
        run = self.after_merge()
        run.key, run.deployed = key, rng.choice(["prod", "preprod"])
        run.data_wait, run.wake_at, run.phase, run.stands, run.worktree = texts(rng), rng.uniform(0, 10**6), "", "working", ""
        run.loops["after-merge"] = rng.randint(1, 9)
        run.ended("after-merge", "LATER")
        self.engine.save(run)
        return run

    def test_property_the_wait_reads_back_the_same_and_never_needs_you(self):
        rng = random.Random(1372)
        for case in range(40):
            with self.subTest(case=case):
                run = self.random_waiting(rng, str(case))
                loaded = self.engine.store.load(run.repo, run.key)
                self.assertEqual((loaded.data_facts(), loaded.wake_at), (run.data_facts(), run.wake_at))
                standing = Standing([loaded], [], lambda r: False, [], self.now[0])
                self.assertEqual((heading(loaded), standing.asks(), standing.waiting(), full_pile([loaded], [], 1), standing.sidebar(loaded)), (FOR_DATA, [], [], "", "waiting"))
                self.assertEqual(data_line(loaded, 0.0).splitlines(), [data_line(loaded, 0.0)])
                self.assertTrue(data_line(loaded, 0.0).isprintable())

    def test_status_catch_up_and_the_page_give_the_same_wait(self):
        run = self.look(self.after_merge())

        def printed(call):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                call()
            return out.getvalue()

        facts = {"waiting_for": "runs that say LATER", "progress": "3 of 10 runs", "next_look": run.wake_at}
        line = "waits for runs that say LATER, 3 of 10 runs, next look in 6h0m"
        self.assertIn(line, printed(lambda: status.show_status(self.engine, {"repos": {}})))
        [listed] = json.loads(printed(lambda: status.show_status(self.engine, {"repos": {}}, True)))["runs"]
        self.assertEqual({name: listed[name] for name in facts}, facts)
        found = catch_up.report(self.engine, {"repos": {}})
        self.assertEqual(([one["ref"] for one in found["waiting"]], found["waiting"][0]["progress"], found["stuck"]), (["r/7"], "3 of 10 runs", []))
        self.assertIn('r/7 waits for "runs that say LATER", "3 of 10 runs", next look from 1970-', catch_up.text_of(found))
        self.assertIn(f"waiting for data: {line}", "\n".join(page.at_work([run], {}, lambda ref: ref, self.now[0])))


class Keys(board_tests.Standing):
    def test_the_board_opens_looks_and_drops(self):
        found = board_tests.make("7", pipeline={"name": "x", "steps": [dict(AFTER_MERGE_STEP)]}, last=["after-merge", "LATER"], merged_by="me", deployed="prod", wake_at=self.now + DAILY)
        self.put(found)
        self.board.send = mock.Mock()
        for tab in (NOW, OPERATE):
            self.assertIn(f"{FOR_DATA} 1", self.screen(tab))
            self.assertEqual(self.under(tab, FOR_DATA), [])
            self.board.filter = "r/7"
            self.assertIn(f"─ {FOR_DATA} 1", joined(self.board.lines(WIDE)))
            self.board.filter = ""
            self.board.shown = True
            self.assertIn(f"─ {FOR_DATA} 1", joined(self.board.lines(WIDE)))
        self.board.picked = self.board.open = ("r", "7")
        self.assertEqual(set(self.board.run_actions(found)), {LOOK, DROP})
        self.board.press(LOOK)
        self.assertEqual(self.board.send.call_args.args, ("retry", "r/7"))
        self.board.press(DROP)
        self.assertIn("Drop 7?", joined(self.board.note(WIDE)))


if __name__ == "__main__":
    unittest.main()

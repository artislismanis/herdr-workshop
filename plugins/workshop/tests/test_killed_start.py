"""A tick that dies while it starts an agent: docs/reference/operator.md, "What it keeps, and what it proposes"."""

import isolation  # noqa: F401
import json
import os
import random
import signal
import unittest
from unittest import mock

from fakes import Case, FakeTools, to_draft
from test_trial import drawing, reviewed
from workshop.pipeline import load
from workshop.shell import ToolError, Unanswered
from workshop.sources import PullRequestSource
from workshop.store import Store

BEFORE, AFTER, PROMPTED = "before the start", "after the start", "after the prompt"
URL = "https://example.test/o/r/pull/7"
PR = {"title": "A change", "body": "Do it", "url": URL, "state": "OPEN", "isCrossRepository": False, "baseRefName": "main"}
TRUST_SCREEN = "Do you trust this folder? | 1. Yes, I trust this folder"


class PaneTools(FakeTools):
    """A herdr with real panes and agent names, kept on disk so that a killed tick leaves them behind."""

    dies, at_trust, no_answer, fail_starts = "", False, False, 0

    def __init__(self, root):
        super().__init__(root)
        self.file = root / "herdr.json"
        self.write({"panes": {"p1": ""}, "agents": {}, "made": 1, "faults": []})

    def read(self):
        return json.loads(self.file.read_text(encoding="utf-8"))

    def write(self, herdr):
        self.file.write_text(json.dumps(herdr), encoding="utf-8")

    def reached(self, place):
        if place == self.dies:
            os.kill(os.getpid(), signal.SIGKILL)

    def set(self, name, status, screen=""):
        herdr = self.read()
        herdr["agents"][name] |= {"status": status, "screen": screen}
        self.write(herdr)

    def linked(self, repo, path, label):
        return next(iter(self.read()["panes"]), None) or self.split("", path)

    def split(self, pane, path):
        herdr = self.read()
        herdr["made"] += 1
        made = f"p{herdr['made']}"
        herdr["panes"][made] = ""
        self.write(herdr)
        return made

    def pane_alive(self, pane):
        return pane in self.read()["panes"]

    def close_pane(self, pane):
        super().close_pane(pane)
        herdr = self.read()
        if name := herdr["panes"].pop(pane, ""):
            gone = herdr["agents"].pop(name)
            if gone["prompted"] and gone["status"] in ("working", "blocked"):
                herdr["faults"].append(f"closed {name} at work")
        self.write(herdr)

    def agent_status(self, name):
        return self.read()["agents"].get(name, {}).get("status", "gone")

    def pane_agent_active(self, pane):
        return self.agent_status(self.read()["panes"].get(pane, "")) in ("working", "blocked")

    def screen_text(self, pane):
        herdr = self.read()
        return herdr["agents"].get(herdr["panes"].get(pane, ""), {}).get("screen", "")

    def screen(self, pane):
        return self.screen_text(pane)[-300:]

    def start_agent(self, name, pane, files, *args, **kwargs):
        if self.fail_starts:
            self.fail_starts -= 1
            raise ToolError("herdr agent failed: agent_not_ready")
        self.reached(BEFORE)
        herdr = self.read()
        if name in herdr["agents"]:
            raise ToolError('herdr agent failed: {"error":{"code":"agent_name_taken"}}')
        if herdr["panes"].get(pane) != "":
            raise ToolError(f"herdr agent failed: pane {pane} is not free")
        super().start_agent(name, pane, files, *args, **kwargs)
        herdr["panes"][pane] = name
        herdr["agents"][name] = {"status": "blocked" if self.at_trust else "idle", "screen": TRUST_SCREEN if self.at_trust else "", "prompted": False}
        self.write(herdr)
        self.reached(AFTER)
        if self.no_answer:
            raise Unanswered("herdr gave no answer to the start")

    def prompt(self, name, text):
        super().prompt(name, text)
        herdr = self.read()
        herdr["agents"][name] |= {"status": "working", "prompted": True}
        self.write(herdr)
        self.reached(PROMPTED)


class KilledStart(Case):
    def setUp(self):
        super().setUp()
        self.tools = PaneTools(self.root)
        self.engine = self.fresh_engine()
        self.key, self.step = "DE-1", "tasks"
        none = str(self.root / "none")
        for patch in (mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": none, "WORKSHOP_REPOS": none, "WORKSHOP_PROMPTS": none}), drawing("trial")):
            patch.start()
            self.addCleanup(patch.stop)

    def saved(self):
        return self.engine.store.load("repo", self.key)

    def tick(self):
        return self.fresh_engine().advance(self.saved())

    def cut_short(self, place="", at_trust=False, no_answer=False):
        """A tick in a child process, which `SIGKILL` ends at `place`. The exit code, which is 0 where the tick got to its end."""
        self.tools.dies, self.tools.at_trust, self.tools.no_answer = place, at_trust, no_answer
        if not (pid := os.fork()):
            try:
                self.tick()
                os._exit(0)
            finally:
                os._exit(1)
        self.tools.dies, self.tools.at_trust, self.tools.no_answer, self.tools.fail_starts = "", False, False, 0
        return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])

    def killed(self, place, at_trust=False):
        self.assertEqual(self.cut_short(place, at_trust), -signal.SIGKILL, place)

    def report(self, agent, step):
        verdict = self.saved().current.get("verdict", ["READY"])[0]  # the first is the one that passes
        (self.engine.store.files(self.saved()) / f"{step}.md").write_text("## Decision\n\nAsk: B?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n\nVERDICT: " + verdict + "\n", encoding="utf-8")
        self.tools.set(agent, "idle")

    def holders(self):
        """The agent in each pane that holds one for the step under test."""
        return [name for name in self.tools.read()["panes"].values() if name and (self.step == "tasks" or f"-{self.step}-" in name)]

    def assert_one_agent(self, run):
        self.assertEqual((run.stands, run.phase, self.holders()), ("working", "prompted", [run.step_agent or run.agent]), run.reason)
        self.assertEqual(self.tools.read()["faults"], [])

    # Each of these leaves the run one tick short of the start under test.

    def fresh_step(self):
        self.report(self.start().agent, "tasks")
        self.step = "build"

    def solo_step(self):
        self.source, self.key, self.step = PullRequestSource(self.root), "pr-7", "ai-review"
        with mock.patch.object(PullRequestSource, "details", return_value=PR):
            run = self.engine.start("repo", self.key, self.root, "main", load("review"), self.source, commands={"qa": "make test"}, pr=URL)
        (self.engine.store.files(run) / "qa.exit").write_text("0\n")

    def trial_step(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", reviewed(), self.source)
        self.report(run.step_agent, "build")
        self.step, self.tools.fail_starts = "ai-review", 1

    def new_kind_of_token(self):
        run = self.start()
        self.tools.set(run.agent, "idle")
        run.agent_kind, run.phase = "stale", ""
        self.engine.save(run)

    def new_rung(self):
        run = self.start()
        self.tools.set(run.agent, "idle")
        run.ladder, run.rungs, run.phase = ["xhigh"],{"tasks": {"due": "retry"}}, ""
        self.engine.save(run)

    def closed_pane(self):
        run = self.start()
        self.tools.set(run.agent, "idle")  # so the close isn't counted as one at work
        self.tools.close_pane(run.pane)
        run.phase = ""
        self.engine.save(run)

    def missing_report(self):
        self.tools.set(self.start().agent, "idle")

    def test_the_saved_run_has_the_name_and_pane_of_each_start_before_it(self):
        for begin in (self.fresh_step, self.solo_step, self.new_kind_of_token, self.closed_pane):
            with self.subTest(begin.__name__):
                self.setUp()
                getattr(self, begin.__name__)()
                seen, start = [], self.tools.start_agent

                def started(name, pane, *args, **kwargs):
                    run = self.saved()
                    seen.append(((run.step_agent or run.agent, run.step_pane or run.pane), (name, pane)))
                    start(name, pane, *args, **kwargs)

                self.tools.start_agent = started
                self.tick()
                self.assertEqual([saved for saved, _ in seen], [asked for _, asked in seen])
                self.assertEqual(len(seen), 1)

    def test_a_start_cut_short_closes_that_pane_and_starts_one_agent(self):
        for begin in ("fresh_step", "solo_step", "trial_step", "new_kind_of_token"):
            for place, at_trust in ((BEFORE, False), (AFTER, False), (AFTER, True)):
                with self.subTest(begin, place=place, at_trust=at_trust):
                    self.setUp()
                    getattr(self, begin)()
                    self.killed(place, at_trust)
                    old = self.saved().step_pane or self.saved().pane
                    self.assert_one_agent(self.tick())
                    # A replacement killed before its start left that pane empty, so it gets the agent.
                    self.assertEqual(old in self.tools.closed, begin != "new_kind_of_token" or place == AFTER)

    def test_a_tick_killed_after_the_prompt_leaves_the_agent_at_work(self):
        for begin, phase in (("fresh_step", ""), ("solo_step", "prompted"), ("missing_report", "prompted"), ("new_rung", "prompted")):
            with self.subTest(begin):
                self.setUp()
                getattr(self, begin)()
                self.killed(PROMPTED)
                agents, starts = self.tools.read()["agents"], len(self.tools.started)
                self.assertEqual(len(self.holders()), 1)
                run = self.tick()
                self.assertEqual((run.stands, run.phase, self.tools.read()["agents"], len(self.tools.started), self.tools.read()["faults"]), ("working", phase, agents, starts, []), run.reason)
                self.assertEqual(self.engine.store.history()[-1]["type"] == "unanswered", not phase)
                if begin != "missing_report":  # its one restart for no report is spent
                    self.tools.set(self.holders()[0], "idle")
                    self.assert_one_agent(self.tick())

    def test_what_a_read_only_agent_changed_after_its_tick_was_killed_is_seen(self):
        changed = lambda: f"{self.step} is read-only but changed files."
        for begin in ("solo_step", "trial_step", "missing_report", "new_rung"):
            for left in ("commit", "edit", "nothing"):
                with self.subTest(begin, left=left):
                    self.setUp()
                    getattr(self, begin)()
                    self.killed(PROMPTED)
                    if left == "commit":
                        self.tools.heads[0] = "c0mm1t"
                    elif left == "edit":
                        self.tools.changed = ["?? left.py"]
                    self.report(self.holders()[0], self.step)
                    run = self.tick()
                    if left == "commit" or left == "edit" and begin == "solo_step":  # the checkout of a PR isn't workshop's to clean
                        self.assertEqual((run.stands, run.reason_code, run.reason.startswith(changed())), ("stop", "rule", True), run.reason)
                    else:
                        self.assertNotIn(changed(), run.reason)
                        self.assertEqual((self.tools.changed, getattr(self.tools, "discarded", [])), ([], ["left.py"] if left == "edit" else []))

    def test_a_run_whose_tick_was_killed_after_the_prompt_goes_on_once_you_answer_its_agent(self):
        self.new_rung()
        self.killed(PROMPTED)
        agent = self.holders()[0]
        self.tools.set(agent, "blocked", "Allow edit? | 1. Yes 2. No")
        self.tick()
        self.now += 11 * 60
        self.assertEqual(self.tick().stands, "stop")
        self.report(agent, "tasks")
        run = self.fresh_engine().answered_prompt(self.saved())
        self.assertEqual((run.stands, run.current["id"]), ("working", "build"), run.reason)

    def test_a_start_herdr_never_answered_is_closed_and_made_again(self):
        for begin in ("fresh_step", "solo_step", "new_kind_of_token"):
            with self.subTest(begin):
                self.setUp()
                getattr(self, begin)()
                self.tools.no_answer = True
                run = self.tick()
                self.assertEqual((run.stands, len(self.holders())), ("working", 1), run.reason)
                run, self.tools.no_answer = self.saved(), False
                self.assertEqual(self.holders(), [run.step_agent or run.agent])
                self.assert_one_agent(self.tick())

    def test_no_agent_starts_where_the_save_before_it_fails(self):
        self.fresh_step()
        save = Store.save

        def full(store, run):
            if run.step_agent.endswith("-build-1"):
                raise OSError("No space left on device")
            save(store, run)

        with mock.patch.object(Store, "save", full), self.assertRaises(OSError):
            self.tick()
        self.assertEqual(self.holders(), [])

    def test_a_run_file_with_no_name_for_the_step_still_starts_it(self):
        self.fresh_step()
        file = self.engine.store.path("repo", "DE-1")
        kept = {key: value for key, value in json.loads(file.read_text(encoding="utf-8")).items() if key not in ("step_agent", "step_pane")}
        file.write_text(json.dumps(kept), encoding="utf-8")
        self.assert_one_agent(self.tick())

    def test_no_tick_closes_an_agent_at_work_or_starts_a_second(self):
        rng = random.Random(1494)
        for turn in range(60):
            begin, place = rng.choice(("fresh_step", "solo_step", "missing_report", "new_rung")), rng.choice((BEFORE, AFTER, PROMPTED))
            # A permission prompt, or the words of the trust prompt in the output of an agent that works.
            busy = [rng.choice((("working", ""), ("blocked", "Allow edit? | 1. Yes 2. No"), ("working", TRUST_SCREEN))) for _ in range(rng.randint(1, 3))]
            with self.subTest(turn=turn, begin=begin, place=place, busy=busy):
                self.setUp()
                getattr(self, begin)()
                self.killed(place)
                for status, screen in busy:
                    if place == PROMPTED:
                        self.tools.set(self.holders()[0], status, screen)
                    self.tick()
                    self.assertEqual((len(self.holders()), self.tools.read()["faults"]), (1, []))

    def test_a_start_cut_short_any_number_of_times_ends_with_one_agent(self):
        rng, cuts = random.Random(1495), ({"place": BEFORE}, {"place": AFTER}, {"place": AFTER, "at_trust": True}, {"no_answer": True})
        for turn in range(60):
            begin = rng.choice(("fresh_step", "solo_step", "new_kind_of_token", "closed_pane"))
            made = [rng.choice(cuts) for _ in range(rng.randint(1, 3))]
            with self.subTest(turn=turn, begin=begin, cuts=made):
                self.setUp()
                getattr(self, begin)()
                for cut in made:
                    self.assertIn(self.cut_short(**cut), (0, -signal.SIGKILL))
                    self.assertLessEqual(len(self.holders()), 1)
                self.assert_one_agent(self.tick())


if __name__ == "__main__":
    unittest.main()

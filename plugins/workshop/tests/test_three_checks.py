"""Which red checks `ci` reruns, which lines make a finding block, and which retry accepts hooks."""

import isolation  # noqa: F401
import contextlib
import random
import sys
import unittest
from functools import partial
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop import merging  # noqa: E402
from workshop.features import red_base  # noqa: E402
from workshop.features.blocking_lines import lacking  # noqa: E402
from workshop.shell import Offline, ToolError  # noqa: E402
from workshop.tick import resume_answers  # noqa: E402
from workshop.tools import Tools  # noqa: E402
import test_engine_keeping as keeping  # noqa: E402
import test_red_base as red_main  # noqa: E402
import test_retry_hooks_person as hooks  # noqa: E402
from fakes import Case, to_draft  # noqa: E402

AZURE = "https://dev.azure.com/{}/p/_build/results?buildId={}"


class OptionalReruns(Case):
    writes_notes = True
    at_ci, later = keeping.WorkItemCi.at_ci, keeping.WorkItemCi.later

    def setUp(self):
        super().setUp()
        self.tools.required = ["test"]
        self.calls, self.flaky, self.unread = [], [], set()
        self.engine.flaky_for = lambda run: self.flaky

    def start(self, commands=None):
        return self.engine.start("repo", "DE-1", self.root, "main", to_draft("ci"), self.source, commands=commands)

    def real_reruns(self):
        """The real reading and rerunning of a link, with each command caught."""
        def read(*argv, **how):
            if argv[3] in self.unread:
                raise ToolError("404")
            return {"headSha": "old" if argv[3].startswith("9") else self.tools.heads[0]}

        self.tools.rerun_checks = partial(Tools.rerun_checks, self.tools)
        self.tools.run_head = partial(Tools.run_head, self.tools)
        for name, fake in (("run", lambda *argv, **how: self.calls.append(argv) or ""), ("run_json", read)):
            patched = mock.patch(f"workshop.tools.{name}", fake)
            patched.start()
            self.addCleanup(patched.stop)

    def made(self):
        """What each call reran: `gh` and the run, or `az`, the org and the build."""
        return [("gh", c[3]) if c[0] == "gh" else ("az", c[c.index("--org") + 1].rsplit("/", 1)[1], c[c.index("--route-parameters") + 2].split("=")[1]) for c in self.calls]

    def check(self, name, link, state="FAILURE"):
        return {"name": name, "state": state, "link": link}

    def actions(self, number, repo=""):
        return f"{repo or self.repo}/actions/runs/{number}/job/1"

    def seen(self, checks, run):
        self.tools.ci = checks
        return self.later(run)

    def ready(self):
        run = self.at_ci()
        self.real_reruns()
        self.repo = run.pr.rsplit("/pull/", 1)[0]
        return run

    def assert_named(self, run, not_rerun, rerun):
        report = self.engine._report(run, run.pipeline["steps"][run.index_of("ci")]).read_text(encoding="utf-8")
        self.assertEqual((run.stands, report.strip().splitlines()[-1]), ("finished", "VERDICT: PASS"))
        for said in (report, self.engine.handover(run)):
            for name, link in not_rerun:
                self.assertIn(f"- Failed, though main doesn't require it (not rerun): {name} {link}", said)
            for name, link in rerun:
                self.assertIn(f"- Failed, though main doesn't require it: {name} {link}", said)

    def test_only_an_actions_run_of_the_repo_on_this_commit_is_rerun(self):
        run = self.ready()
        self.unread = {"13"}
        ours = ("evals", self.actions(5))
        others = [("scan", AZURE.format("other", 1)), ("evals", AZURE.format("other", 2)), ("fork", self.actions(5, "https://example.test/x/y")),
                  ("stale", self.actions(91)), ("unread", self.actions(13)), ("external", "https://ci.test/1")]
        checks = [self.check("test", self.actions(1), "SUCCESS"), *(self.check(*one) for one in (ours, *others))]
        run = self.seen(checks, run)
        self.assertEqual(self.made(), [("gh", "5")])
        run = self.seen(checks, run)
        self.assertEqual(self.made(), [("gh", "5")])
        self.assert_named(run, others, [ours])

    def test_an_optional_check_in_flaky_checks_follows_the_rule_for_optional_checks(self):
        run = self.ready()
        self.flaky = ["e2e", "evals"]
        ours, other = ("evals", self.actions(5)), ("e2e", AZURE.format("own", 3))
        checks = [self.check("test", self.actions(1), "SUCCESS"), self.check(*ours), self.check(*other)]
        run = self.seen(checks, run)
        self.assertEqual(self.made(), [("gh", "5")])
        self.assert_named(self.seen(checks, run), [other], [ours])

    def test_a_flaky_required_check_is_rerun_without_an_optional_build_beside_it(self):
        run = self.ready()
        self.flaky = ["test", "e2e", "evals"]
        ours, other = ("evals", self.actions(5)), ("e2e", AZURE.format("other", 3))
        optional = [self.check(*ours), self.check(*other)]
        run = self.seen([self.check("test", AZURE.format("own", 1)), *optional], run)
        self.assertEqual(self.made(), [("gh", "5"), ("az", "own", "1")])
        run = self.seen([self.check("test", AZURE.format("own", 1), "SUCCESS"), *optional], run)
        self.assertEqual(len(self.made()), 2)
        self.assert_named(run, [other], [ours])

    def test_a_skipped_required_check_beside_a_flaky_optional_build_reruns_nothing(self):
        run = self.ready()
        self.flaky = ["e2e"]
        run = self.seen([self.check("test", self.actions(1), "SKIPPED"), self.check("e2e", AZURE.format("other", 3))], run)
        self.assertEqual((self.made(), run.current["id"]), ([], "build"))

    def test_a_base_that_turned_green_reruns_only_the_runs_of_this_commit(self):
        run = self.ready()
        red_base._rerun(self.engine, run, Path(run.worktree), [self.check("test", self.actions(5)), self.check("scan", AZURE.format("other", 1)), self.check("stale", self.actions(91))])
        self.assertEqual(self.made(), [("gh", "5")])

    def rerun_once(self, run, checks):
        run.reran, run.refused = {}, {}
        self.calls.clear()
        step = run.pipeline["steps"][run.index_of("ci")]
        self.engine._rerun_optional(run, step, self.tools.heads[0], checks, self.now + 60)
        return self.made()

    def test_on_any_checks_only_an_own_run_is_rerun_whatever_flaky_checks_names(self):
        run = self.ready()
        dice, self.unread = random.Random(1615), {"13"}
        other = "https://example.test/x/y"
        for _ in range(400):
            self.flaky = dice.sample(["a", "b", "c", "d"], dice.randint(0, 2))
            checks = []
            for _ in range(dice.randint(1, 6)):
                number = dice.choice([5, 7, 13, 91])
                link = dice.choice([self.actions(number), self.actions(number, other), AZURE.format("own", number), AZURE.format("other", 3) + f"&x=/actions/runs/{number}/",
                                    f"{self.repo}/runs/{number}", f"https://ci.test/?u={self.actions(number)}", f"{self.actions(number).split('/job')[0]}?x=1", ""])
                checks.append(self.check(dice.choice(["a", "b", "c", "d"]), link, dice.choice(["FAILURE", "SUCCESS", "CANCELLED"])))
            failed = [c for c in checks if c["state"] == "FAILURE"]
            runs = {("gh", str(n)) for n in (5, 7) for c in failed if c["link"] == self.actions(n)}
            with self.subTest(checks=checks, flaky=self.flaky):
                self.assertEqual(sorted(self.rerun_once(run, checks)), sorted(runs))

    def test_on_any_checks_each_other_path_reruns_what_its_own_rule_says(self):
        run = self.ready()
        dice, self.unread, tried = random.Random(1615), {"13"}, dict.fromkeys(("base", "merge", "flaky"), 0)
        work, head, step = Path(run.worktree), self.tools.heads[0], run.pipeline["steps"][run.index_of("ci")]
        ours = {self.actions(5): {("gh", "5")}, self.actions(7): {("gh", "7")}}
        links = ours | {self.actions(91): {("gh", "91")}, self.actions(13): {("gh", "13")}, self.actions(6, "https://example.test/x/y"): {("gh", "6")}, AZURE.format("own", 1): {("az", "own", "1")},
                        AZURE.format("other", 3) + "&x=/actions/runs/8/": {("gh", "8"), ("az", "other", "3")}, "https://ci.test/1": set(), "": set()}  # what a rerun of each link asks for

        def all_or_none(checks):
            return set().union(*(links[c["link"]] for c in checks)) if all(links[c["link"]] for c in checks) else set()

        def rerun(name, path, *args):
            self.calls.clear()
            path(*args)
            tried[name] += bool(self.calls)
            return sorted(self.made())

        def merge():
            with mock.patch.object(merging, "repo_of", lambda cfg, url: ("repo", None)), mock.patch.object(merging, "wait_for", lambda *a: None), contextlib.suppress(ToolError):
                merging.run_again(self.engine, {"repos": {"repo": {"path": str(self.root)}}}, run.pr, {"since": self.now, "branch": "main"}, head, checks)

        for _ in range(600):
            pool = dice.choice([list(ours), list(links)])
            checks = [self.check(dice.choice("abc"), dice.choice(pool), dice.choice(["FAILURE", "FAILURE", "CANCELLED", "SUCCESS", "SUCCESS", dice.choice(["SUCCESS", "IN_PROGRESS"])])) for _ in range(dice.randint(1, 5))]
            needed, self.flaky = set(dice.sample("abc", dice.randint(0, 2))), dice.choice([["a", "b", "c"], ["a", "b"]])
            red = [] if any(c["state"] == "IN_PROGRESS" for c in checks) else [c for c in checks if c["state"] != "SUCCESS"]
            own = [c for c in red if c["link"] in ours]
            listed = {c["name"] for c in red} <= set(self.flaky)
            run.ruled, run.reran = {}, {}
            for name, path, args, wanted in (("base", red_base._rerun, (self.engine, run, work, checks), all_or_none(own)), ("merge", merge, (), all_or_none(red) if own == red else set()),
                                             ("flaky", self.engine._rerun_flaky, (run, step, head, checks, needed, self.now + 60), all_or_none([c for c in red if not needed or c["name"] in needed or c in own]) if listed else set())):
                with self.subTest(path=name, checks=checks, needed=needed, flaky=self.flaky):
                    self.assertEqual(rerun(name, path, *args), sorted(wanted))
        self.assertGreater(min(tried.values()), 50, tried)

    def test_on_any_runs_a_check_gets_one_rerun_at_most_on_each_commit(self):
        run = self.at_ci()
        repo = run.pr.rsplit("/pull/", 1)[0]
        dice = random.Random(1615)
        step = run.pipeline["steps"][run.index_of("ci")]
        jobs, taken = {}, {}

        def rerun(work, links):
            for number in {link.split("/runs/")[1].split("/")[0] for link in links}:
                for key, state in list(jobs.items()):
                    if key[0] == number and state != "SUCCESS":
                        taken[key] = taken.get(key, 0) + (state == "FAILURE")
                        jobs[key] = dice.choice(["SUCCESS", "FAILURE", "CANCELLED"])

        self.tools.rerun_checks = rerun
        for case in range(300):
            head = f"head{case}"
            self.tools.run_head = lambda pr, link: head
            jobs.clear()
            jobs.update({(number, job): dice.choice(["SUCCESS", "FAILURE", "SKIPPED", "CANCELLED"]) for number in "57" for job in range(dice.randint(1, 3))})
            first = {key for key, state in jobs.items() if state == "FAILURE"}
            taken.clear()
            run.reran = {}
            checks = lambda: [self.check(f"job {n}.{j}", f"{repo}/actions/runs/{n}/job/{j}", state) for (n, j), state in jobs.items()]
            for _ in range(20):
                if not self.engine._rerun_optional(run, step, head, checks(), self.now + 60):
                    break
            with self.subTest(case=case):
                self.assertEqual({key: taken.get(key) for key in first}, dict.fromkeys(first, 1))
                self.assertLessEqual(max(taken.values(), default=0), 1)


class FaultAfterARedBase(red_main.Held):
    def test_a_read_of_a_run_that_fails_for_a_moment_is_tried_again_and_loses_no_rerun(self):
        ours = [red_main.link(5, 53), red_main.link(5, 59)]
        for fault, passes in ((ToolError("HTTP 502: Bad Gateway"), True), (Offline("no route"), True), (ToolError("HTTP 404: Not Found"), False)):
            with self.subTest(fault=fault):
                self.setUp()
                run = self.waiting()
                self.base(red_main.check("test", "SUCCESS", red_main.link(1, 19)), sha="m1")
                with mock.patch.object(self.tools, "run_head", side_effect=fault):
                    run = self.later(run)
                self.assertEqual((run.stands, run.current["id"], self.tools.reruns, run.waits_for_base), ("working", "ci", [], passes), run.reason)
                if passes:
                    run = self.later(run)
                    self.assertEqual((run.stands, run.current["id"], self.tools.reruns, run.red_base), ("working", "ci", [ours], {}), run.reason)


class RuleLines(unittest.TestCase):
    def blocks(self, *body):
        text = "\n".join(["## Findings", "", "### F1 blocking: it breaks", "", "file.py:1", *body, "", "VERDICT: CHANGES_NEEDED", ""])
        return "F1" not in lacking(text)

    def test_a_rule_line_counts_behind_a_number_or_a_quote_mark_and_in_no_other_new_form(self):
        line = "Always blocks: security"
        for form in ("1. {}", "2) {}", "> {}", ">{}", "> 1. {}", "> - {}", "- > {}", "> > {}", "1. **Always blocks:** security", "> **{}**"):
            with self.subTest(counts=form):
                self.assertTrue(self.blocks(form.format(line)))
        self.assertTrue(self.blocks("1. Reached by: a run", "2) Costs: the result", "> Caused by: file.py:1"))
        for body in ((f"See 1. {line}",), (f"It says > {line}",), (f"a. {line}",), (f"1.{line}",), (f"# {line}",),
                     ("```", f"1. {line}", "```"), ("```", f"> {line}", "```"), ("> ```", f"> {line}", "> ```"), ("> ~~~", f"> - {line}", "> ~~~"),
                     ("````", "```", "````", "```", f"> {line}", "```")):
            with self.subTest(counts_not=body):
                self.assertFalse(self.blocks(*body))
        self.assertTrue(self.blocks("```", "> ```", "```", f"1. {line}"))


class QueuedAnswer(Case):
    """A run stopped over hooks, with your answer waiting for a free slot."""

    change_hooks, run_main, now_at, accepted = hooks.Stopped.change_hooks, hooks.Stopped.run_main, hooks.Stopped.now_at, hooks.Stopped.accepted
    stopped = hooks.Stopped.stopped

    def setUp(self):
        super().setUp()
        (self.root / "config.toml").write_text(f'[repos.repo]\npath = "{self.root}"\n', encoding="utf-8")
        self.full = False
        self.engine.full = lambda: self.full

    def queued(self, later):
        run = self.stopped(later)
        self.full = True
        self.tools.statuses[run.agent] = "gone"
        run = self.engine.answer(run, "Go on")
        self.assertEqual((bool(run.queued_at), bool(run.hooks_pending), run.reason), (True, True, ""))

    def assert_stopped_over_hooks(self):
        run = self.now_at()
        self.assertEqual((run.stands, run.queued_at, run.hooks_accepted, self.accepted()), ("stop", 0.0, [], []))
        self.assertIn("adds or changes hooks", run.reason)

    def test_a_retry_with_an_answer_in_the_queue_accepts_no_hooks(self):
        self.queued(False)
        self.full = False
        resume_answers(self.engine)  # a tick ahead of your retry ends at the same stop
        self.assert_stopped_over_hooks()
        ways = ((False, ("retry", "repo/DE-1")), (False, ("retry", "repo/DE-1", "They're", "fine")), (True, ("retry", "repo/DE-1")), (True, ("send-to", "repo/DE-1", "build")))
        for who in (hooks.BOARD, hooks.TERMINAL):
            for later, argv in ways:
                for full in (True, False):
                    with self.subTest(who=who, argv=argv, later=later, full=full):
                        self.setUp()
                        self.queued(later)
                        self.full = full and len(argv) != 3  # a note would only queue again, which the property below tries
                        code, _, err = self.run_main(*argv, **who)
                        self.assertEqual(code, 0, err)
                        self.assert_stopped_over_hooks()
                        code, _, err = self.run_main("retry", "repo/DE-1", **who)
                        self.assertEqual((code, self.now_at().stands, len(self.accepted())), (0, "working", 1), err)

    def test_on_any_order_of_commands_a_queued_answer_means_no_hooks_are_accepted(self):
        dice, tried = random.Random(1615), 0
        for case in range(60):
            self.setUp()
            later = dice.random() < 0.5
            self.queued(later)
            for turn in range(4):
                run = self.now_at()
                waited, before = bool(run.queued_at), list(run.hooks_accepted)
                if not (waited or run.stands == "stop"):
                    break
                self.full = dice.random() < 0.5
                argv = dice.choice([("retry", "repo/DE-1"), ("retry", "repo/DE-1", "Fine"), *([("send-to", "repo/DE-1", "build")] if later and run.current["id"] != "build" else [])])
                code, _, err = self.run_main(*argv, **dice.choice([hooks.BOARD, hooks.TERMINAL, {}]))
                self.assertEqual(code, 0, err)
                if waited:
                    tried += 1
                    with self.subTest(case=case, turn=turn, argv=argv):
                        self.assertEqual(self.now_at().hooks_accepted, before)
                        if not self.now_at().queued_at:
                            self.assert_stopped_over_hooks()
        self.assertGreater(tried, 40)


if __name__ == "__main__":
    unittest.main()

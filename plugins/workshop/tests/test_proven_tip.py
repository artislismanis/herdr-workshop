"""An install or a merge waits for no check on the base where its files passed on the PR: features/install.md, "A proven commit"."""

import isolation  # noqa: F401
import contextlib
import copy
import io
import random
import unittest
from functools import partial
from unittest import mock

import test_merge_by_tick
import test_merge_soon
import test_tick_install
import test_updates
from test_merge_by_tick import GREEN, RUNNING, URL
from workshop import basewatch, proven, updates
from workshop.engine_base import BASES, CI_SETTLE, FAILED_CHECKS, TICK_MERGES, MERGING, PASSED_CHECKS, ci_state
from workshop.features import install, merge_soon
from workshop.merging import finish_merges, tip_unproven
from workshop.shell import ToolError
from workshop.store import stamp
from workshop.tools import BASE_RED, Tools, owner_repo

RUN = "https://github.com/o/r/actions/runs/7/job/1"
BASE = {"slug": "o/r", "branch": "main", "commit": "m1", "red": [], "done": False, "repo": "repo", "files": []}
STATES = (*FAILED_CHECKS, *PASSED_CHECKS, "IN_PROGRESS", "QUEUED", "PENDING")


def checks(**states):
    return [{"name": name, "state": state, "link": ""} for name, state in states.items()]


TESTED = checks(test="SUCCESS")


class Hub:
    """What GitHub says of the commit at the tip of the base and of the PR it came from. It is proven until a test changes a part."""

    def __init__(self):
        self.asked, self.required, self.fails = [], ["ci"], None
        self.named, self.merged, self.merge_commit = True, True, None  # no merge_commit is the commit asked about
        self.trees = ["t1", "t1"]  # of the commit, and of the last commit of the PR
        self.checks, self.second = {"ci": "SUCCESS", "lint": "SUCCESS"}, {}  # second is another result of a check
        self.event, self.listed = "pull_request", [3]
        self.prs_cut = self.checks_cut = self.tip_cut = self.runs_cut = False
        self.bend = lambda answer: answer

    def rollup(self, states, cut):
        nodes = [{"__typename": "CheckRun", "name": name, "status": "COMPLETED" if state in (*FAILED_CHECKS, *PASSED_CHECKS) else state, "conclusion": state if state in (*FAILED_CHECKS, *PASSED_CHECKS) else None, "detailsUrl": RUN} for name, state in states]
        return {"contexts": {"pageInfo": {"hasNextPage": cut}, "nodes": nodes}}

    def json(self, *argv, **_):
        if "/rules/branches/" in argv[2]:  # each later setUp of a test opens its PR over this fake: features/early_update.md
            return []
        if self.fails:
            raise self.fails
        if argv[1:3] != ("api", "graphql"):
            runs = [{"id": 7, "event": self.event, "pull_requests": [{"number": number} for number in self.listed]}]
            return self.bend({"total_count": len(runs) + self.runs_cut, "workflow_runs": runs})
        sha = dict(pair.split("=", 1) for pair in argv[4::2])["sha"]
        self.asked.append(sha)
        head = {"oid": "h3", "tree": {"oid": self.trees[1]}, "statusCheckRollup": self.rollup([*self.checks.items(), *self.second.items()], self.checks_cut)}
        pr = {"number": 3, "url": "https://github.com/o/r/pull/3", "merged": self.merged, "mergeCommit": {"oid": self.merge_commit or sha}, "commits": {"nodes": [{"commit": head}]}}
        commit = {"tree": {"oid": self.trees[0]}, "statusCheckRollup": {"contexts": {"pageInfo": {"hasNextPage": self.tip_cut}}}, "associatedPullRequests": {"pageInfo": {"hasNextPage": self.prs_cut}, "nodes": [pr] if self.named else []}}
        return self.bend({"data": {"repository": {"object": commit}}})

    def required_checks(self, url, branch):
        url.rstrip("/")  # as the real read does with the link
        if isinstance(self.required, Exception):
            raise self.required
        return list(self.required)


def wire(test, tools):
    """Gives a stand-in the real reads of the proof, over a Hub."""
    hub = Hub()
    tools.merged_as, tools.runs_on, tools.required_checks = partial(Tools.merged_as, None), partial(Tools.runs_on, None), hub.required_checks
    patcher = mock.patch("workshop.tools.run_json", hub.json)
    patcher.start()
    test.addCleanup(patcher.stop)
    return hub


def states(**named):
    return lambda hub: hub.checks.update(named)


def set_to(**values):
    return lambda hub: vars(hub).update(values)


def beside_a_running_check(change):
    """The change, with a check the rules don't name still running."""
    return lambda hub: (change(hub), hub.checks.update(lint="IN_PROGRESS"))


NOT_PROVEN = {
    "a commit with no PR": set_to(named=False),
    "a PR that isn't merged": set_to(merged=False),
    "a merge commit GitHub doesn't name": set_to(merge_commit="other"),
    "a tree that differs": set_to(trees=["t1", "t2"]),
    "a required check that failed": states(ci="FAILURE"),
    "a required check that still runs": beside_a_running_check(states(ci="IN_PROGRESS")),
    "a required check that was skipped": beside_a_running_check(states(ci="SKIPPED")),
    "a required check that is missing": beside_a_running_check(lambda hub: hub.checks.pop("ci")),
    "a required check from a push run": beside_a_running_check(set_to(event="push")),
    "a required check from a run of another PR": beside_a_running_check(set_to(listed=[4])),
    "a required check that passed once and still runs": set_to(second={"ci": "IN_PROGRESS"}),
    "a ruleset that names no check": set_to(required=[]),
    "a ruleset that names no check, and a check that still runs": beside_a_running_check(set_to(required=[])),
    "a ruleset that can't be read": set_to(required=ToolError("HTTP 403")),
    "a check outside the ruleset that failed": states(lint="FAILURE"),
    "a check outside the ruleset that was cancelled, beside one that still runs": states(lint="CANCELLED", nightly="IN_PROGRESS"),
    **{f"a check outside the ruleset in the state {state!r}": states(lint=state) for state in ("STALE", "COMPLETED", "", 7, "NEW_STATE")},
    "PRs cut short": set_to(prs_cut=True),
    "checks of the PR cut short": set_to(checks_cut=True),
    "checks of the commit cut short": set_to(tip_cut=True),
    "runs cut short": set_to(runs_cut=True),
    "a call that fails": set_to(fails=ToolError("HTTP 502")),
    "a call past its limit": set_to(fails=ToolError("gh api ran past 600 seconds")),
}


def paths(value, at=()):
    """Every place in an answer, as the keys that lead to it."""
    inner = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else []
    for key, found in inner:
        yield (*at, key)
        yield from paths(found, (*at, key))


def bent(path, how):
    def bend(answer):
        answer = copy.deepcopy(answer)
        holder = answer
        try:
            for key in path[:-1]:
                holder = holder[key]
            if how == "gone":
                del holder[path[-1]]
            else:
                holder[path[-1]] = how
        except (KeyError, IndexError, TypeError):  # the other of the two answers
            pass
        return answer

    return bend


def still_proven(path, how):
    """The changes to an answer that are as good as the answer itself."""
    if path[-1] == "status":  # read only where a check has no conclusion
        return True
    if path[-1] == "pull_requests" or path[-2:] == ("pull_requests", 0):  # GitHub lists no PR on some runs
        return how is None and path[-1] == "pull_requests" or how == "gone"
    if path[-1] == "id":  # 7 is the id of the run
        return how == 7
    return path == ("data", "repository", "object", "statusCheckRollup") and how is None  # a commit with no check yet


def own_tests_only(case):
    """Leaves the tests of a base class to its own file."""
    for name in dir(case):
        if name.startswith("test_") and name not in vars(case):
            setattr(case, name, None)
    return case


@own_tests_only
class Merge(test_merge_by_tick.Lands):
    """The tip of main still runs its checks."""

    def setUp(self):
        super().setUp()
        self.hub = wire(self, self.tools)
        self.tip = RUNNING

    def logged(self, kind):
        return [event for event in self.engine.store.history() if event["type"] == kind]

    def test_a_proven_tip_lets_the_next_merge_start_and_the_log_says_proven(self):
        for tip in (RUNNING, [], checks(ci="CANCELLED"), checks(ci="SUCCESS", lint="IN_PROGRESS")):
            with self.subTest(tip=tip):
                self.setUp()
                self.tip = tip
                self.assertEqual(self.tick(), [(URL, "a1")])
                self.assertEqual([event["tip"] for event in self.logged("merged_by_tick")], ["proven"])

    def test_the_next_merge_starts_while_a_check_the_rules_dont_name_runs_on_the_pr(self):
        self.hub.checks["lint"] = "IN_PROGRESS"
        self.assertEqual(self.tick(), [(URL, "a1")])
        self.assertEqual([event["tip"] for event in self.logged("merged_by_tick")], ["proven"])

    def test_a_tip_whose_checks_passed_merges_with_no_read_of_the_proof(self):
        self.tip = GREEN
        self.assertEqual(self.tick(), [(URL, "a1")])
        self.assertEqual((self.hub.asked, [event["tip"] for event in self.logged("merged_by_tick")]), ([], ["waited"]))

    def test_the_next_merge_waits_as_before_where_the_tip_is_not_proven(self):
        for why, change in NOT_PROVEN.items():
            with self.subTest(why):
                self.setUp()
                change(self.hub)
                self.assertEqual((self.tick(), self.tools.notes), ([], []))
                self.hub.fails, self.hub.required, self.tip = None, ["ci"], GREEN
                self.assertEqual(self.tick(), [(URL, "a1")])

    def test_a_read_that_fails_is_made_again_at_the_next_tick(self):
        self.hub.fails = ToolError("HTTP 502")
        self.assertEqual((self.tick(), self.status(), self.tools.notes), ([], ["unmerged repo/DE-1 the checks on main haven't all passed"], []))
        self.hub.fails = None
        self.assertEqual(self.tick(), [(URL, "a1")])

    def test_an_old_tip_waits_though_it_is_proven(self):
        self.engine.store.write(BASES, {"https://github.com/o/r/pull/1": BASE | {"at": self.now}})
        self.tools.behind = lambda url, base, head: 1  # GitHub still gives the tip from before m1
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.status(), ["unmerged repo/DE-1 the checks on main haven't all passed"])

    def test_a_red_check_on_a_proven_tip_stops_the_merge(self):
        for state in BASE_RED:
            with self.subTest(state):
                self.setUp()
                self.tip = checks(ci="IN_PROGRESS", nightly=state)
                self.assertEqual(self.tick(), [])
                self.assertEqual(self.status(), ["unmerged repo/DE-1 main is red: nightly failed"])

    def test_a_red_after_a_proven_install_stops_the_next_merge(self):
        for moved_on in (False, True):
            with self.subTest(moved_on=moved_on):
                self.setUp()
                red = checks(ci="FAILURE")
                if moved_on:  # m1 went red, and the tip is a later commit that is proven and still runs
                    self.engine.store.write(BASES, {"https://github.com/o/r/pull/1": BASE | {"at": self.now}})
                    self.tools.commit_checks = lambda repo, sha: red if sha == "m1" else RUNNING
                    self.tools.behind = lambda url, base, head: int(head != "tip")  # the tip has m1 and the PR hasn't
                else:
                    self.tip = red
                self.assertEqual(self.tick(), [])
                self.assertIn("red", self.status()[0])

    def test_the_log_times_the_checks_of_the_pr_alone_where_the_tip_is_proven(self):
        start = self.now
        self.tools.checks_done, self.tools.commit_done = lambda url: start + 300, lambda repo, sha: start + 600
        self.tick()
        self.assertEqual(stamp(self.logged("merge_ready")[0]["passed"]), int(start + 300))

    def test_a_merge_cut_off_before_it_is_recorded_still_says_how_its_tip_was_found(self):
        for tip, word in ((RUNNING, "proven"), (GREEN, "waited"), (GREEN, "")):
            with self.subTest(word):
                self.setUp()
                self.tip = tip
                self.tools.merge = mock.Mock(side_effect=KeyboardInterrupt)
                with self.assertRaises(KeyboardInterrupt):
                    self.tick()
                if not word:  # a mark saved with no word for it
                    saved = self.engine.store.read(TICK_MERGES)
                    del saved[URL]["tip"]
                    self.engine.store.write(TICK_MERGES, saved)
                self.tools.pr_state = lambda url, fresh=False: {"state": "MERGED", "isDraft": False, "baseRefName": "main", "reviewDecision": ""}
                with contextlib.redirect_stdout(io.StringIO()):
                    finish_merges(self.engine, self.cfg())
                self.assertEqual([event["tip"] for event in self.logged("merged_by_tick")], [word])


@own_tests_only
class Blame(test_merge_soon.Soon):
    def test_an_update_whose_checks_failed_waits_for_main_though_the_tip_is_proven(self):
        hub = wire(self, self.tools)
        hub.named = False  # not proven as the branch is brought up to date
        self.took_in(test_merge_by_tick.RED, tip=RUNNING)
        hub.named = True
        self.finish()
        self.assertEqual((self.tools.updated, self.tools.notes, self.saved()["from"]), ([(URL, "a1")], [], "a1"))
        self.assertEqual(self.engine.holds, {URL: "the checks on main haven't all passed"})
        self.base["m2"] = GREEN
        self.finish()
        self.assertEqual(self.tools.updated[1:], [(URL, "u1")])


@own_tests_only
class LandSoon(test_merge_soon.Process):
    """A merge waits, brought up to date, while the tip of main runs its checks and GitHub doesn't name its merge commit yet."""

    def setUp(self):
        super().setUp()
        self.hub = wire(self, self.tools)
        self.hub.named = False
        self.waiting_for_the_base()
        self.now += CI_SETTLE
        self.hub.asked.clear()

    def looks(self, count=3):
        found = []
        for _ in range(count):
            found += merge_soon.due(self.engine, self.cfg())
            self.now += merge_soon.EVERY
        return found

    def test_a_waiting_merge_starts_at_the_next_look_once_the_tip_is_proven(self):
        marked, named = [], self.now + 100
        self.tools.mark_ready = lambda work, url: (marked.append(self.now), self.tools.pr.update(isDraft=False))
        self.assertEqual(self.process({named: lambda: setattr(self.hub, "named", True)}), [(URL, "u1")])
        self.assertTrue(named <= marked[0] <= named + merge_soon.EVERY, marked[0] - named)

    def line_up(self, behind, tip=RUNNING):
        """The tick keeps the PR waiting, on answers it saves while GitHub names no merge commit. Gives a later time."""
        test_merge_soon.Process.setUp(self)
        self.hub, self.behind, self.tip, self.turns, self.in_turn = wire(self, self.tools), behind, RUNNING if ci_state(tip) == "failed" else tip, [], False
        self.hub.named = False
        self.tools.tick_merge_look = lambda url, item="": {"pr": {"headRefOid": "a1", "baseRefName": "main", "baseRef": {"target": {"oid": "tip", "checks": self.tip}}}}
        self.tools.branch_rules = lambda url, branch: []
        self.tick()
        self.tip = tip  # cancelled while the merge waits, as none is put in line on such a tip
        if behind:
            self.update_lands()
        return self.now + 400

    def turn(self, work):
        self.turns.append(self.now)
        self.in_turn = True
        work()
        self.in_turn = False

    def merges_from(self, named):
        """Runs the process while GitHub names the merge commit at that time. The checks on main pass long after it."""
        self.assertEqual(len(self.process({named: lambda: setattr(self.hub, "named", True), named + 600: lambda: setattr(self, "tip", GREEN)}, locked=self.turn)), 1)
        return self.merged_at[0] - named

    def test_each_kind_of_waiting_merge_starts_once_its_tip_is_proven(self):
        for behind in (1, 0):  # one updated early, and one that waits for the base alone
            for tip in (RUNNING, [], checks(ci="CANCELLED"), checks(ci="IN_PROGRESS", lint="SUCCESS"), checks(lint="SUCCESS")):  # on the last, a check the base requires has yet to start
                with self.subTest(behind=behind, tip=tip):
                    self.assertLessEqual(self.merges_from(self.line_up(behind, tip)), merge_soon.EVERY + CI_SETTLE + merge_soon.EVERY)  # as a draft marked ready waits for its checks

    def test_a_proof_that_fails_once_at_the_merge_delays_it_by_one_look(self):
        for behind in (1, 0):
            with self.subTest(behind=behind):
                named = self.line_up(behind)
                left = self.once("merged_as", ToolError("HTTP 502"))
                self.assertLessEqual(self.merges_from(named), 2 * merge_soon.EVERY + CI_SETTLE + merge_soon.EVERY)
                self.assertEqual(left, [])

    def test_a_merge_that_another_rule_holds_on_a_proven_tip_gets_one_turn(self):
        named = self.line_up(1)
        self.tools.open_threads = lambda url: 1
        self.process({named: lambda: setattr(self.hub, "named", True), named + 600: lambda: self.engine.store.write(MERGING, {})}, locked=self.turn)
        self.assertEqual((len(self.turns), self.merged), (1, []))

    def test_a_tip_short_of_a_required_check_gets_one_turn_until_that_check_passes(self):
        for differs in (True, False):
            with self.subTest(differs=differs):
                passes = self.line_up(1, checks(lint="SUCCESS"))
                self.hub.named, self.hub.trees = differs, ["t1", "t2"]
                before = []
                self.assertEqual(self.process({passes: lambda: (before.extend(self.turns), setattr(self, "tip", GREEN))}, locked=self.turn), [(URL, "u1")])
                self.assertEqual(len(before), 1)
                self.assertEqual(len(self.hub.asked) < 5, differs, self.hub.asked)  # files that differ can't change, so it stops asking

    def test_it_asks_again_while_github_names_no_merge_commit(self):
        self.assertEqual((self.looks(), len(self.hub.asked)), ([], 3))

    def test_it_asks_once_about_a_tip_whose_files_differ(self):
        self.hub.named, self.hub.trees = True, ["t1", "t2"]
        self.assertEqual((self.looks(), len(self.hub.asked)), ([], 1))

    def test_a_red_check_on_the_tip_starts_nothing(self):
        self.hub.named, self.tip = True, checks(ci="FAILURE")
        self.assertEqual((self.looks(), self.hub.asked), ([], []))


@own_tests_only
class Install(test_tick_install.Ticking):
    """The tip of main still runs its checks."""

    def setUp(self):
        super().setUp()
        self.hub = wire(self, self.fake)
        self.fake.commit_checks.return_value = RUNNING

    def waits(self):
        self.tick()
        self.assertEqual((self.head(self.clone), self.lines(), self.told(), self.failures(), self.store.read(install.STATE)), (self.first, [], [], [], {}))

    def test_the_tick_installs_a_proven_tip_while_main_runs_and_says_proven(self):
        for tip in (RUNNING, [], checks(ci="CANCELLED"), checks(Analyze="SUCCESS")):
            with self.subTest(tip=tip):
                self.setUp()
                self.fake.commit_checks.return_value = tip
                new = self.merge()
                self.assertIn(updates.HOW["proven"], self.tick())
                self.assertEqual((self.head(self.clone), self.hub.asked), (new, [new]))

    def test_the_tick_installs_while_a_check_the_rules_dont_name_runs_on_the_pr(self):
        self.hub.checks["lint"] = "IN_PROGRESS"
        new = self.merge()
        self.assertIn(updates.HOW["proven"], self.tick())
        self.assertEqual(self.head(self.clone), new)

    def test_the_tick_leaves_a_commit_with_no_test_check_until_that_check_passes(self):
        self.hub.named = False
        self.fake.commit_checks.return_value = checks(Analyze="SUCCESS")
        new = self.merge()
        self.waits()
        self.fake.commit_checks.return_value = TESTED
        self.tick()
        self.assertEqual(self.head(self.clone), new)

    def test_the_tick_says_it_waited_and_reads_no_proof_where_the_checks_passed(self):
        self.fake.commit_checks.return_value = TESTED
        self.merge()
        self.assertIn(updates.HOW["waited"], self.tick())
        self.assertEqual(self.hub.asked, [])

    def test_the_tick_waits_as_before_where_the_tip_is_not_proven(self):
        for why, change in NOT_PROVEN.items():
            with self.subTest(why):
                self.setUp()
                new = self.merge()
                change(self.hub)
                self.waits()
                self.fake.commit_checks.return_value = TESTED
                self.tick()
                self.assertEqual(self.head(self.clone), new)

    def test_an_answer_of_the_wrong_shape_waits_and_marks_no_commit(self):
        new = self.merge()
        self.hub.checks = {"ci": "SUCCESS"}  # so each part of the answer decides something
        graphql = self.hub.json("gh", "api", "graphql", "-f", f"sha={new}")
        runs = self.hub.json("gh", "api", "runs")
        for path in [*paths(graphql), *paths(runs)]:
            for how in ("gone", None, 7):
                if not still_proven(path, how):
                    with self.subTest(path=path, how=how):
                        self.hub.bend = bent(path, how)
                        self.waits()

    def test_a_red_check_stops_the_install_of_a_proven_tip(self):
        self.merge()
        for state in BASE_RED:
            with self.subTest(state):
                self.fake.commit_checks.return_value = checks(ci=state)
                self.waits()

    def test_the_commit_that_was_proven_is_installed_where_main_moves_meanwhile(self):
        proved = self.merge()
        read = self.hub.required_checks

        def moves(url, branch):
            self.merge("Unproven")
            self.git(self.clone, "fetch", "-q")
            return read(url, branch)

        self.fake.required_checks = moves
        self.tick()
        self.assertEqual((self.head(self.clone), self.hub.asked), (proved, [proved]))


@own_tests_only
class Update(test_updates.Clone):
    def setUp(self):
        super().setUp()
        self.hub = wire(self, self.tools)

    def test_workshop_update_installs_a_proven_tip_while_main_runs_and_says_proven(self):
        self.tools.commit_checks.return_value = RUNNING
        new = self.merge()
        self.assertIn(updates.HOW["proven"], self.update())
        self.assertEqual(self.head(self.clone), new)

    def test_workshop_update_says_it_waited_where_the_checks_passed(self):
        self.merge()
        self.assertIn(updates.HOW["waited"], self.update())


# Old code to compare with: the first is from before the `test` check, the other two from before the proof.
def old_guard_checks(tools, sha):
    try:
        found = tools.commit_checks("o/r", sha)
    except ToolError as unread:
        raise updates.Waiting(str(unread)) from unread
    if (state := ci_state(found)) == "passed":
        return proven.WAITED
    if not any(c["state"] in BASE_RED for c in found) and proven.of_tip(tools, "o/r", "main", sha) == proven.PROVEN:
        return proven.PROVEN
    if state == "none":
        raise updates.Waiting(f"Not updating: main at {sha[:7]} has no checks yet.")
    named = [c["name"] for c in found if c["state"] in FAILED_CHECKS] if state == "failed" else [c["name"] for c in found if c["state"] not in (*FAILED_CHECKS, *PASSED_CHECKS)]
    raise updates.Waiting(f"Not updating: main at {sha[:7]} has {'a red' if state == 'failed' else 'a running'} check: {', '.join(named)}.")


def old_tip_unproven(engine, url, base):
    sha = engine.tools.commit_sha(owner_repo(url), base)
    found, required = engine.tools.commit_checks(owner_repo(url), sha), set(engine.tools.required_checks(url, base))
    if failed := sorted({c["name"] for c in found if c["state"] in BASE_RED}):
        return f"{base} is red: {', '.join(failed)} failed", found, required
    passed = ci_state(found) == "passed" and not required - {c["name"] for c in found}
    why = "" if passed else f"the checks on {base} haven't all passed"
    if not why and basewatch.unseen(engine, url, base, sha):
        why = f"the checks on {base} haven't all passed"
    return why, found, required


def old_passed(engine, url, entry):
    head, found = engine.tools.checks(url)
    if ci_state(found) != "passed":
        return None
    sha = engine.tools.commit_sha(owner_repo(url), "main")
    tip = engine.tools.commit_checks(owner_repo(url), sha)
    return ([(head, found)], sha, tip) if ci_state(tip) == "passed" else None


def outcome(call, *args):
    try:
        return "gave", call(*args)
    except ToolError as refused:
        return type(refused).__name__, str(refused)


def some_checks(rand):
    return checks(**{name: rand.choice((*STATES, "SUCCESS", "SUCCESS")) for name in rand.sample(("ci", "lint", "nightly"), rand.randrange(4))})


@own_tests_only
class Rules(test_merge_by_tick.Lands):
    """The rules that hold for any checks on the tip, over many made from a fixed seed."""

    def setUp(self):
        super().setUp()
        self.hub = wire(self, self.tools)

    def guard(self):
        with mock.patch("workshop.updates.github_repo", return_value="o/r"):
            return updates.guard_checks(self.tools, self.root, "abc1234")

    def test_no_red_check_on_the_tip_is_ever_passed_over(self):
        rand = random.Random(1565)
        for trial in range(200):
            self.tip = some_checks(rand) + checks(red=rand.choice(BASE_RED))
            rand.shuffle(self.tip)
            self.hub.required = rand.sample(("ci", "lint"), rand.randrange(3))
            with self.subTest(trial=trial, tip=self.tip):
                with self.assertRaisesRegex(updates.Waiting, "a red check"):
                    self.guard()
                self.assertTrue(tip_unproven(self.engine, URL, "main")[0].startswith("main is red"))

    def test_a_tip_that_is_not_proven_gets_the_answer_it_got_before(self):
        rand = random.Random(1565)
        self.now += CI_SETTLE
        entry = {"since": 0, "from": "a0", "branch": "main"}
        self.tools.checks = lambda url: ("a1", GREEN)
        kept = list(NOT_PROVEN.values())
        for trial in range(300):
            self.tip = some_checks(rand)
            vars(self.hub).update(vars(Hub()) | {"required": rand.choice((["ci"], ["ci", "lint"], []))})
            rand.choice(kept)(self.hub)
            if isinstance(self.hub.required, Exception):  # the merge reads the rules whatever the proof says
                self.hub.required, self.hub.named = ["ci"], False
            unseen = rand.random() < 0.3
            self.engine.store.write(BASES, {"https://github.com/o/r/pull/1": BASE | {"at": self.now}} if unseen else {})
            self.tools.behind = lambda url, base, head: int(unseen)
            self.engine.soon = {}
            with self.subTest(trial=trial, tip=self.tip):
                self.assertEqual(old_tip_unproven(self.engine, URL, "main"), tip_unproven(self.engine, URL, "main"))
                self.assertEqual(old_passed(self.engine, URL, entry), merge_soon.passed(self.engine, self.cfg(), URL, entry))

    def test_a_tip_whose_test_check_passed_gets_the_install_answer_it_got_before(self):
        rand, changes = random.Random(1716), [set_to(), *NOT_PROVEN.values()]
        for trial in range(500):
            self.tip = some_checks(rand) + TESTED * rand.randrange(1, 3)
            rand.shuffle(self.tip)
            vars(self.hub).update(vars(Hub()))
            rand.choice(changes)(self.hub)
            with self.subTest(trial=trial, tip=self.tip):
                self.assertEqual(outcome(old_guard_checks, self.tools, "abc1234"), outcome(self.guard))

    def test_no_commit_counts_as_waited_for_without_a_passed_test_check(self):
        rand, waited = random.Random(1716), 0
        for trial in range(1000):
            self.tip = [{"name": rand.choice(("test", "test", "lint", "test (1)", "Test")), "state": rand.choice((*STATES, *("SUCCESS",) * 10)), "link": ""} for _ in range(rand.randrange(4))]
            tested = {check["state"] for check in self.tip if check["name"] == "test"}
            with self.subTest(trial=trial, tip=self.tip):
                kind, said = outcome(self.guard)
                if said == proven.WAITED:
                    waited += 1
                    self.assertEqual(tested, {"SUCCESS"})
                    self.assertEqual([check for check in self.tip if check["state"] not in PASSED_CHECKS], [])
                elif kind == "Waiting" and not tested:
                    self.assertIn("no passed test check", said)
        self.assertGreater(waited, 100)


class Unit(unittest.TestCase):
    def test_a_commit_that_several_prs_merged_with_is_that_of_the_trial_pr_which_has_its_files(self):
        hub = wire(self, tools := mock.Mock())

        def beside(answer):
            """GitHub names the commit for two PRs of the trial too, ahead of the trial PR."""
            prs = answer.get("data", {}).get("repository", {}).get("object", {}).get("associatedPullRequests", {}).get("nodes", [])
            for number in (1, 2) if prs else ():
                one = copy.deepcopy(prs[-1]) | {"number": number, "url": f"https://github.com/o/r/pull/{number}"}
                one["commits"]["nodes"][0]["commit"]["tree"]["oid"] = f"other {number}"
                prs.insert(0, one)
            return answer

        self.assertEqual(tools.merged_as("o/r", "abc")["number"], 3)
        hub.bend = beside
        self.assertEqual((tools.merged_as("o/r", "abc")["number"], proven.of_tip(tools, "o/r", "main", "abc")), (3, proven.PROVEN))
        hub.trees = ["t1", "t2"]  # and with none that has its files, no proof
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(proven.of_tip(tools, "o/r", "main", "abc"), proven.DIFFERS)

    def test_only_a_tree_that_differs_is_a_no_for_good(self):
        hub = wire(self, tools := mock.Mock())
        for change, said in ((set_to(), proven.PROVEN), (set_to(trees=["t1", "t2"]), proven.DIFFERS), (set_to(named=False), ""), (set_to(trees=[None, None]), "")):
            vars(hub).update(vars(Hub()))
            change(hub)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(proven.of_tip(tools, "o/r", "main", "abc"), said)

    def test_a_check_the_rules_dont_name_counts_as_running_in_each_state_before_its_end(self):
        hub = wire(self, tools := mock.Mock())
        for state in ("REQUESTED", "QUEUED", "IN_PROGRESS", "WAITING", "PENDING", "EXPECTED"):
            with self.subTest(state):
                hub.checks["lint"] = state
                self.assertEqual(proven.of_tip(tools, "o/r", "main", "abc"), proven.PROVEN)

    def test_no_commit_is_proven_over_a_failed_check_or_short_of_a_named_one(self):
        rand, proofs = random.Random(1588), 0
        ran = {"1": {"event": "pull_request", "pull_requests": [{"number": 3}]}, "2": {"event": "push"}, "3": {"event": "pull_request", "pull_requests": [{"number": 4}]}}
        for trial in range(3000):
            found = [{"name": rand.choice(("ci", "test", "eval")), "state": rand.choice((*STATES, *("SUCCESS",) * 20, "STALE", "")), "link": f"https://github.com/o/r/actions/runs/{rand.choice('1123')}/job/1"} for _ in range(rand.randrange(5))]
            required = rand.sample(("ci", "test"), rand.randrange(3))
            tools = mock.Mock()
            tools.merged_as.return_value = {"number": 3, "url": "u", "tree": "t", "head": "h", "head_tree": "t", "checks": found}
            tools.required_checks.return_value, tools.runs_on.return_value = required, ran
            if proven.of_tip(tools, "o/r", "main", "abc") != proven.PROVEN:
                continue
            proofs += 1
            with self.subTest(trial=trial, found=found, required=required):
                self.assertEqual([check for check in found if check["state"] in FAILED_CHECKS], [])
                self.assertTrue(required)
                for name in required:
                    named = [check for check in found if check["name"] == name]
                    self.assertEqual({check["state"] for check in named}, {"SUCCESS"})
                    self.assertTrue(any("/runs/1/" in check["link"] for check in named))
        self.assertGreater(proofs, 100)


if __name__ == "__main__":
    unittest.main()

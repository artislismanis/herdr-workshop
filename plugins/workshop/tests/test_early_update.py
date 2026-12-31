"""The base comes into a build run before a push that CI tests: features/early_update.md."""

import isolation  # noqa: F401
import contextlib
import io
import json
import random
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from cli_patch import cli_patch
from fakes import Case, FakeTools, old_order
from test_early_pr import BLOCKS, BUILT, GREEN, PASS, READY, TEXT, Early
from workshop.engine_base import CI_SETTLE, MERGING, SECOND_CHECK, SECOND_VERDICTS, UPDATES, Stop, verdict_key
from workshop.features import early_update, merge_by_tick, second_check
from workshop.shell import Limited, ToolError
from workshop.sources import PrepareSource
from workshop.store import Run
from workshop.tools import NO_RULES, Tools, clean_merge, commit_parents, strict_rules
from workshop.without_me import NONE_PASSED, review_hold

BRANCH = "workshop/de-1"
MARKER = "<<<<<<< "
URL = "https://github.com/o/r/pull/1"  # a link whose PR workshop can key
RULE = {"type": "required_status_checks", "parameters": {"strict_required_status_checks_policy": True}}


def git(folder, *args):
    return subprocess.run(["git", "-C", str(folder), *args], check=True, capture_output=True, text=True).stdout.strip()


def commit(folder, path, text, message="change"):
    (Path(folder) / path).write_text(text, encoding="utf-8")
    git(folder, "add", "-A")
    git(folder, "commit", "-qm", message)
    return git(folder, "rev-parse", "HEAD")


class GitTools(FakeTools):
    """The stand-in for GitHub and the agents, over a real origin, checkout and merges."""

    REAL = ("head", "contains", "merge_in", "merging", "fork_point", "unpushed", "push", "snapshot", "commit_tree", "tree_id", "touched", "remote_tip", "ahead", "current_branch", "checked_out", "made_here")

    def __init__(self, root):
        super().__init__(root)
        self.git, self.origin, self.theirs = Tools(), root / "origin.git", root / "theirs"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.origin)], check=True)
        for clone in (self.theirs, self.work):
            subprocess.run(["git", "clone", "-q", str(self.origin), str(clone)], check=True, capture_output=True)
            for key, value in (("user.name", "t"), ("user.email", "t@example.test"), ("commit.gpgsign", "false")):
                git(clone, "config", key, value)
            if clone == self.theirs:
                commit(clone, "base.txt", "one\n")
                git(clone, "push", "-q", "origin", "HEAD:main")
        git(self.work, "fetch", "-q", "origin")
        git(self.work, "reset", "-q", "--hard", "origin/main")
        for name in self.REAL:
            setattr(self, name, getattr(self.git, name))
        self.up_to_date, self.rule_fails, self.fetched, self.merge_state = True, None, 0, "CLEAN"

    def worktree(self, repo, branch, base):
        self.made_branch = branch
        git(self.work, "checkout", "-q", "-B", branch, "origin/main")
        return self.work

    def move_base(self, path="other.py", text="from main\n"):
        git(self.theirs, "pull", "-q", "--no-rebase", "origin", "main")
        sha = commit(self.theirs, path, text, "main moves")
        git(self.theirs, "push", "-q", "origin", "HEAD:main")
        return sha

    def pushed_head(self):
        return git(self.origin, "rev-parse", BRANCH)

    def tip(self, work, branch):
        self.fetched += branch == "main"
        return self.git.tip(work, branch)

    def answers(self, test):
        """GitHub answers what the real reads of the rule ask, until the test ends."""
        patch = mock.patch("workshop.tools.run_json", self.gh)
        patch.start()
        test.addCleanup(patch.stop)

    def gh(self, *argv, **_):
        asked = " ".join(argv)
        if "/rules/branches/main?" in asked:
            if self.rule_fails:
                raise self.rule_fails
            return [RULE] if self.up_to_date else []
        if asked.endswith("--json mergeStateStatus"):
            return {"mergeStateStatus": self.merge_state}
        if asked.endswith("/branches/main"):
            return {"protected": False}
        raise AssertionError(f"no answer for {asked}")

    def commit_all(self, work, message):
        git(work, "add", "-A")
        if git(work, "status", "--porcelain"):
            git(work, "commit", "-qm", message)
        return []

    def parents(self, url, sha):
        return commit_parents(self.work, sha)

    def took_base(self, work, url, was, taken, now, base):
        git(self.work, "fetch", "-q", "origin", base)
        on_base = subprocess.run(["git", "-C", str(self.work), "merge-base", "--is-ancestor", taken, f"origin/{base}"], capture_output=True)
        return on_base.returncode == 0 and clean_merge(self.work, was, taken, now)

    def checks(self, url):
        return self.ci_head or self.git.head(self.work), list(self.ci)

    def create_pr(self, *args, **kwargs):
        super().create_pr(*args, **kwargs)
        self.pr = URL
        return URL


class Update(Early):
    """A delivery on real git repos, whose base asks for an up-to-date branch."""

    def setUp(self):
        Case.setUp(self)
        self.tools = GitTools(self.root)
        self.tools.answers(self)
        self.engine = self.fresh_engine()
        self.engine._same_premise = lambda *_: False
        self.builds = 0
        patch = mock.patch.dict("os.environ", {"WORKSHOP_PIPELINES": str(self.root / "none")})
        patch.start()
        self.addCleanup(patch.stop)

    def says(self, step, text=BUILT):
        self.assertEqual(self.at(), step, self.run_.reason)
        if step == "build":
            self.builds += 1
            commit(self.tools.work, "app.py", f"build {self.builds}\n", "build")
        if step == "pr-text":
            (self.kept() / "pr.md").write_text(TEXT, encoding="utf-8")
        self.run_ = self.finish_agent(self.run_, self.run_.step_agent or self.run_.agent, step, text)

    def opened(self, moved=True):
        """A run whose base has moved while it built, now at its first review."""
        self.begin()
        tip = self.tools.move_base() if moved else ""
        self.says("build")
        self.now += CI_SETTLE + 1
        self.assertEqual(self.at(), "ai-review", self.run_.reason)
        return tip

    def to_ci(self, before=lambda: None):
        self.says("ai-review", PASS)
        before()
        self.says("pr-text", READY)

    def entries(self):
        return self.engine.store.read(UPDATES).get(URL, [])

    def updates(self):
        return [(e["step"], e["base"], e["head"]) for e in self.logged("updated_early")]


class BeforeThePush(Update):
    def test_the_first_push_holds_the_newest_commit_of_the_base_and_is_noted_once(self):
        tip = self.opened()
        head = self.tools.pushed_head()
        before, taken = commit_parents(self.tools.work, head)
        self.assertEqual(taken, tip)
        self.assertEqual(self.entries(), [[before, tip]])
        self.assertEqual(self.updates(), [("open-pr", tip, head)])

    def test_a_later_round_brings_it_in_again_and_its_review_reads_no_line_of_the_base(self):
        self.opened(moved=False)
        self.says("ai-review", BLOCKS)
        tip = self.tools.move_base()
        self.says("build")
        self.assertEqual(self.at(), "ai-review", self.run_.reason)
        self.assertTrue(self.tools.contains(self.tools.work, tip))
        self.assertEqual(self.tools.pushed_head(), self.tools.head(self.tools.work))
        since = self.engine._last_seen(self.run_, self.run_.current)
        self.assertEqual(self.tools.touched(self.tools.work, since, self.run_.checking), ["app.py"])

    def test_with_nothing_to_push_ci_makes_no_commit_and_no_push(self):
        self.opened(moved=False)
        head = self.tools.pushed_head()
        self.tools.move_base()
        fetched = self.tools.fetched
        self.to_ci()
        self.assertEqual((self.at(), self.tools.pushed_head(), self.tools.head(self.tools.work), self.tools.fetched), ("ci", head, head, fetched))

    def test_a_push_at_ci_holds_the_newest_commit_of_the_base(self):
        self.opened(moved=False)
        tips = []

        def leftover():
            (self.tools.work / "late.py").write_text("late\n", encoding="utf-8")
            tips.append(self.tools.move_base())

        self.to_ci(leftover)
        head = self.tools.pushed_head()
        self.assertEqual(commit_parents(self.tools.work, head)[1:], tips)
        self.assertEqual(self.updates(), [("ci", tips[0], head)])

    def test_out_of_draft_the_base_comes_in_before_your_go_and_nothing_is_added_after(self):
        self.opened(moved=False)
        pushed = self.tools.pushed_head()

        def leftover():
            (self.tools.work / "late.py").write_text("late\n", encoding="utf-8")
            self.tools.pr = {"isDraft": False}
            self.tools.move_base()

        with mock.patch.object(self.engine, "_open_review"):
            self.to_ci(leftover)
        gated = self.tools.head(self.tools.work)
        self.assertEqual((self.run_.stands, self.tools.pushed_head()), ("wait", pushed), self.run_.reason)
        self.assertEqual(len(self.updates()), 1)
        self.tools.move_base("more.py")
        self.run_ = self.engine.approve(self.run_)
        self.assertEqual(self.tools.pushed_head(), gated, self.run_.reason)

    def test_a_conflict_pushes_the_runs_own_work_and_leaves_no_merge_open(self):
        self.begin()
        self.tools.move_base("app.py", "theirs\n")
        self.says("build")
        head = self.tools.pushed_head()
        self.assertEqual((self.at(), git(self.origin(), "show", f"{head}:app.py")), ("ai-review", "build 1"), self.run_.reason)
        self.assertFalse(self.tools.merging(self.tools.work))
        self.assertEqual((self.entries(), self.updates(), self.run_.base_merges), ([], [], []))
        self.tools.mergeable = "CONFLICTING"
        self.tools.clashing = lambda work, tip: ["app.py"]
        self.to_ci()
        self.now += CI_SETTLE + 1
        self.later()
        self.assertTrue(any(s.get("clash") for s in self.run_.pipeline["steps"]), self.run_.reason)

    def origin(self):
        return self.tools.origin

    def test_a_merge_left_open_is_never_pushed_at_open_pr(self):
        self.begin()
        self.tools.move_base("app.py", "theirs\n")

        def half(*_):
            git(self.tools.work, "fetch", "-q", "origin")
            subprocess.run(["git", "-C", str(self.tools.work), "merge", "origin/main"], capture_output=True)

        with mock.patch.object(self.engine, "_check_secrets", half):
            self.says("build")
        self.assertEqual((self.run_.stands, self.run_.reason_word), ("stop", "merge-open"), self.run_.reason)
        self.assertEqual(git(self.tools.origin, "branch", "--list", BRANCH), "")

    def test_no_update_and_no_fetch_where_it_is_not_wanted(self):
        def below_it():
            self.engine.store.save(Run(repo="repo", key="DE-2", repo_path=str(self.root), base=BRANCH, pipeline={"steps": []}, below="DE-1"))

        cases = {
            "no rule asks": lambda: setattr(self.tools, "up_to_date", False),
            "the plan has no rules": lambda: setattr(self.tools, "rule_fails", ToolError(f"HTTP 403: Upgrade {NO_RULES}")),
            "a person's draft": lambda: setattr(self.tools, "pr", URL),
            "a run stacked on it": below_it,
        }
        for why, arrange in cases.items():
            with self.subTest(why):
                self.setUp()
                self.begin()
                self.tools.move_base()
                arrange()
                fetched = self.tools.fetched
                self.says("build")
                self.assertEqual((self.updates(), self.entries(), self.tools.fetched), ([], [], fetched), self.run_.reason)
                self.assertEqual(self.logged("check_failed"), [])
                self.assertFalse((self.tools.work / "other.py").exists())

    def test_a_persons_draft_gets_none_in_a_later_round_either(self):
        self.begin()
        self.tools.pr = URL
        self.says("build")
        self.now += CI_SETTLE + 1
        self.says("ai-review", BLOCKS)
        self.tools.move_base()
        self.says("build")
        self.assertEqual((self.at(), self.updates(), (self.tools.work / "other.py").exists()), ("ai-review", [], False), self.run_.reason)

    def test_a_run_saved_by_an_older_workshop_gets_it_at_its_next_push(self):
        self.opened(moved=False)
        self.says("ai-review", BLOCKS)
        path = self.engine.store.path("repo", "DE-1")
        saved = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps({name: held for name, held in saved.items() if name not in ("their_pr", "base_merges")}), encoding="utf-8")
        self.engine = self.fresh_engine()
        self.engine._same_premise = lambda *_: False
        self.run_ = self.engine.store.load("repo", "DE-1")
        tip = self.tools.move_base()
        self.says("build")
        self.assertEqual(self.updates(), [("open-pr", tip, self.tools.pushed_head())], self.run_.reason)

    def test_classic_protection_brings_it_in_once_github_says_the_pr_is_behind(self):
        self.tools.up_to_date = False  # no ruleset asks, so the state alone says it
        self.opened(moved=False)
        self.says("ai-review", BLOCKS)
        tip, self.tools.merge_state = self.tools.move_base(), "BEHIND"
        self.says("build")
        self.assertEqual(self.updates(), [("open-pr", tip, self.tools.pushed_head())], self.run_.reason)

    def test_a_run_on_hold_gets_none(self):
        self.begin()
        commit(self.tools.work, "app.py", "mine\n")
        self.tools.move_base()
        fetched = self.tools.fetched
        self.run_.hold_reason = "wait"  # no working run can be saved as held, so the call is direct
        early_update.before_push(self.engine, self.run_, self.tools.work, "open-pr")
        self.assertEqual((self.updates(), self.tools.fetched), ([], fetched))
        self.run_.hold_reason = ""
        early_update.before_push(self.engine, self.run_, self.tools.work, "open-pr")
        self.assertEqual(len(self.updates()), 1)

    def test_a_pr_that_github_lists_in_a_stack_gets_none(self):
        self.opened(moved=False)
        self.says("ai-review", BLOCKS)
        self.tools.stacked = True
        self.tools.move_base()
        self.says("build")
        self.assertEqual((self.updates(), (self.tools.work / "other.py").exists()), ([], False), self.run_.reason)

    def test_no_answer_on_the_rule_pushes_without_the_base_and_says_why(self):
        self.tools.rule_fails = ToolError("HTTP 502")
        self.opened()
        self.assertEqual(self.updates(), [])
        self.assertIn("HTTP 502", self.logged("check_failed")[0]["reason"])
        self.assertEqual(self.tools.pushed_head(), self.tools.head(self.tools.work))

    def test_the_hourly_limit_still_makes_the_run_wait(self):
        self.tools.rule_fails = Limited("API rate limit exceeded")
        self.begin()
        self.tools.move_base()
        self.says("build")
        self.assertEqual((self.at(), self.run_.reason_code, git(self.tools.origin, "branch", "--list", BRANCH)), ("open-pr", "github", ""), self.run_.reason)

    def test_someone_elses_push_stops_the_run_and_stays(self):
        self.opened(moved=False)
        self.says("ai-review", BLOCKS)
        git(self.tools.theirs, "fetch", "-q", "origin")
        git(self.tools.theirs, "checkout", "-q", BRANCH)
        theirs = commit(self.tools.theirs, "theirs.py", "x\n")
        git(self.tools.theirs, "push", "-q", "origin", BRANCH)
        git(self.tools.theirs, "checkout", "-q", "main")
        self.tools.move_base()
        self.says("build")
        self.assertEqual((self.run_.stands, self.tools.pushed_head()), ("stop", theirs), self.run_.reason)


class Killed(BaseException):
    """A tick that dies where it stands."""


class ATickKilled(Update):
    def test_after_the_merge_and_before_the_first_push_the_next_one_sends_that_merge(self):
        for point in ("merge_in", "push"):
            with self.subTest(point):
                self.setUp()
                self.begin()
                tip = self.tools.move_base()
                real = getattr(self.tools, point)

                def dies(*args, real=real, point=point):
                    if point == "merge_in":
                        real(*args)
                    setattr(self.tools, point, real)
                    raise Killed

                setattr(self.tools, point, dies)
                with self.assertRaises(Killed):
                    self.says("build")
                merged = self.tools.head(self.tools.work)
                self.engine = self.fresh_engine()
                self.engine._same_premise = lambda *_: False
                self.run_ = self.engine.advance(self.engine.store.load("repo", "DE-1"))
                self.assertEqual(self.tools.pushed_head(), merged, self.run_.reason)
                self.assertEqual(self.updates(), [("open-pr", tip, merged)])
                self.assertEqual(len(self.entries()), 1)


class TheReviewsHold(Update):
    """Reviews that run before the PR opens read the commit under the update."""

    def reviewed_then_opened(self):
        self.begin(pipeline=old_order(self.pipeline()))
        self.says("build")
        read = self.tools.head(self.tools.work)
        self.tools.move_base()
        self.says("ai-review", PASS)
        self.says("pr-text", READY)
        head = self.tools.pushed_head()
        self.assertEqual(commit_parents(self.tools.work, head)[0], read, self.run_.reason)
        return read, head

    def hold(self, head):
        return review_hold(self.engine, "repo", URL, "M-medium", head, head, self.run_.pushed)

    def test_a_pass_of_ai_review_holds_at_the_new_head_and_at_no_other(self):
        _, head = self.reviewed_then_opened()
        self.assertEqual(self.hold(head), "")
        theirs = commit(self.tools.work, "theirs.py", "x\n")
        self.assertEqual(self.hold(theirs), NONE_PASSED)

    def test_without_its_line_in_updates_json_no_review_counts_for_the_new_head(self):
        _, head = self.reviewed_then_opened()
        self.engine.store.write(UPDATES, {})
        self.assertEqual(self.hold(head), NONE_PASSED)

    def test_a_safe_second_check_holds_and_no_new_one_starts(self):
        read, head = self.reviewed_then_opened()
        self.run_.risk = "medium"
        self.run_.check_tried = read
        self.engine.save(self.run_)
        self.engine.store.write(SECOND_VERDICTS, {verdict_key(self.run_): {"url": URL, "head": read, "verdict": "safe"}})
        (self.engine.store.files(self.run_) / SECOND_CHECK).write_text(f"Verdict: safe\nCommit: {read}\n", encoding="utf-8")
        cfg = {"max_active": 5, "repos": {"repo": {"path": str(self.root), "second_check": ["medium"]}}}
        self.assertEqual(second_check.holds(self.engine, self.run_, head), "")
        self.assertEqual(second_check.bars(self.engine, cfg, "repo", URL, head), "")
        with mock.patch.object(self.tools, "checks", return_value=(head, [])):
            self.assertEqual(second_check.refusal(self.engine, cfg, "repo", URL, "a later update of the tick", carried=head), "")
        with mock.patch("workshop.features.second_check.begin_check") as begun, mock.patch("workshop.features.second_check.no_room", return_value=False), contextlib.redirect_stdout(io.StringIO()):
            second_check.tick_reviews(self.engine, cfg)
            begun.assert_not_called()
            theirs = commit(self.tools.work, "theirs.py", "x\n")
            self.assertIn("another commit", second_check.holds(self.engine, self.run_, theirs))
            self.assertIn("another commit", second_check.bars(self.engine, cfg, "repo", URL, theirs))


class NoSecondCiRun(Update):
    def test_a_run_goes_from_its_push_to_its_merge_with_no_update(self):
        self.opened()
        self.to_ci()
        self.tools.ci, self.tools.required = GREEN, ("test",)
        self.later()
        self.assertEqual(self.run_.stands, "finished", self.run_.reason)
        head, merged = self.tools.pushed_head(), []
        self.run_.cell = "M-medium"
        self.engine.save(self.run_)
        self.tools.pr = {"isDraft": True, "reviewDecision": "", "baseRefName": "main"}
        self.tools.open_threads = lambda url: 0
        self.tools.commit_checks = lambda repo, sha: GREEN
        self.tools.against_base = lambda url, at: {"behind": int(git(self.tools.work, "rev-list", "--count", f"{at}..origin/main")), "base": git(self.tools.work, "rev-parse", "origin/main"), "branch": "main", "mergeable": "MERGEABLE", "files": ["app.py"], "theirs": None}
        self.tools.mark_ready = lambda work, url: self.tools.pr.update(isDraft=False)
        self.tools.merge = lambda url, admin, sha: merged.append(sha)
        self.engine.wait = lambda seconds: None
        cfg = {"operator": {"act": ["merge-finished", "merge"]}, "repos": {"repo": {"path": str(self.root), "without_me": {"merge": ["M-medium"], "admin": ["M-medium"]}}}}
        work_item = mock.Mock(**{"labels.return_value": ["size-m", "risk-medium"]})
        with mock.patch("workshop.without_me.prepare_source", return_value=PrepareSource(work_item, {})), cli_patch("repo_of", return_value=("repo", "1")), contextlib.redirect_stdout(io.StringIO()):
            merge_by_tick.tick_ended(self.engine, cfg)
        self.assertEqual(merged, [head], self.engine.store.read(MERGING))
        self.assertEqual((getattr(self.tools, "updated", []), self.logged("merge_updated")), ([], []))


class Invariants(Case):
    """The two rules on the push itself, over many generated histories, through the `ci` step."""

    def fresh(self, seed):
        Case.setUp(self)
        self.tools = GitTools(self.root)
        self.tools.answers(self)
        self.engine = self.fresh_engine()
        self.tools.move_base("shared.py", "".join(f"line {n}\n" for n in range(9)))
        git(self.tools.work, "fetch", "-q", "origin")
        self.tools.worktree(None, BRANCH, "main")
        git(self.tools.work, "push", "-q", "-u", "origin", BRANCH)
        run = Run(repo="repo", key="DE-1", repo_path=str(self.root), base="main", pipeline={"steps": []}, branch=BRANCH, worktree=str(self.tools.work), pr=URL)
        self.engine.save(run)
        return random.Random(seed)

    def edit(self, rng, folder, name):
        path = Path(folder) / "shared.py"
        if rng.random() < 0.5 and path.exists():
            lines = path.read_text(encoding="utf-8").splitlines()
            lines[rng.randrange(len(lines))] = f"{name} {rng.randrange(99)}"
            return "shared.py", "".join(f"{line}\n" for line in lines)
        return f"{name}{rng.randrange(99)}.py", f"{name} {rng.random()}\n"

    def ci(self):
        self.engine = self.fresh_engine()
        run = self.engine.store.load("repo", "DE-1")
        run.phase = ""
        self.engine._ci(run, {"id": "ci", "kind": "ci"})
        self.engine.save(run)

    def sent(self, since):
        return git(self.tools.origin, "rev-list", f"{since}..{BRANCH}").split()

    def test_no_push_holds_conflict_markers_or_a_merge_that_is_not_committed(self):
        clashes = 0
        for seed in range(30):
            with self.subTest(seed=seed):
                rng = self.fresh(seed)
                for _ in range(rng.randrange(1, 4)):
                    if rng.random() < 0.8:
                        self.tools.move_base(*self.edit(rng, self.tools.theirs, "main"))
                    commit(self.tools.work, *self.edit(rng, self.tools.work, "ours"))
                    if rng.random() < 0.2:
                        git(self.tools.work, "fetch", "-q", "origin")
                        subprocess.run(["git", "-C", str(self.tools.work), "merge", "--no-commit", "--no-ff", "origin/main"], capture_output=True)
                    before, open_merge = self.tools.pushed_head(), self.tools.merging(self.tools.work)
                    with contextlib.suppress(Stop):
                        self.ci()
                    for sha in self.sent(before):
                        self.assertEqual(subprocess.run(["git", "-C", str(self.tools.origin), "grep", "-l", f"^{MARKER}", sha], capture_output=True, text=True).stdout, "")
                    if open_merge:
                        self.assertEqual(self.sent(before), [])
                        break
                    self.assertFalse(self.tools.merging(self.tools.work))
                clashes += sum(e["type"] == "check_failed" and "merging main before the push" in e["reason"] for e in self.engine.store.history())
        self.assertGreater(clashes, 0, "no seed made a conflict, so nothing above was tried on one")

    def test_a_second_try_of_a_push_adds_no_second_merge_event_or_record(self):
        points = [(where, name, when) for where, name in (("tools", "merge_in"), ("tools", "push"), ("store", "write"), ("store", "event"), ("store", "save")) for when in ("before", "after")]
        for seed in range(30):
            with self.subTest(seed=seed):
                rng = self.fresh(seed)
                commit(self.tools.work, "ours.py", "ours\n")
                tip = self.tools.move_base()
                run = self.engine.store.load("repo", "DE-1")
                run.reviewed = self.tools.snapshot(self.tools.work)
                self.engine.save(run)
                for where, name, when in rng.sample(points, 3):
                    self.killed(where, name, when)
                self.ci()
                self.ci()
                head = self.tools.pushed_head()
                merges = git(self.tools.origin, "rev-list", "--merges", BRANCH).split()
                self.assertEqual(merges, [head])
                self.assertEqual([e["head"] for e in self.engine.store.history() if e["type"] == "updated_early"], [head])
                self.assertEqual(len(self.engine.store.read(UPDATES)[URL]), 1)
                self.assertEqual(self.engine.store.read(UPDATES)[URL][0][1], tip)

    def killed(self, where, name, when):
        """One `ci` step that dies at this call, where it gets that far."""
        engine = self.fresh_engine()
        owner = self.tools if where == "tools" else engine.store
        real = getattr(owner, name)

        def dies(*args, **kwargs):
            if when == "after":
                real(*args, **kwargs)
            raise Killed

        setattr(owner, name, dies)
        run = engine.store.load("repo", "DE-1")
        run.phase = ""
        try:
            engine._ci(run, {"id": "ci", "kind": "ci"})
            engine.store.save(run)
        except Killed:
            pass
        finally:
            setattr(owner, name, real)


class ThePieces(unittest.TestCase):
    def test_the_rules_read_says_whether_an_up_to_date_branch_is_asked_for(self):
        for rules, asked in (([RULE], True), ([{"type": "pull_request", "parameters": {}}], False), ([], False)):
            with mock.patch("workshop.tools.run_json", return_value=rules) as read:
                self.assertEqual(strict_rules(Path("/w"), "main"), asked)
            self.assertEqual((read.call_count, read.call_args.kwargs["cwd"]), (1, Path("/w")))


if __name__ == "__main__":
    unittest.main()

"""The tick tests up to four finished PRs on one CI run: features/merge_together.md."""

import isolation  # noqa: F401
import contextlib
import io
import random
import re
import unittest
from unittest import mock

import test_merge_by_tick
from test_merge_by_tick import GREEN, RED, RUNNING
from test_merge_clash import Clones, git, url
from workshop import features
from workshop.engine_base import MERGED_PRS, MERGING, TICK_MERGE_LEFT
from workshop.features import merge_by_tick, merge_together
from workshop.merging import finish_merges, merge, refused_to
from workshop.shell import Offline, ToolError
from workshop.tools import HeadMoved, Tools

GIT = ("join_heads", "commits_since", "_merge_tree", "clashing_pair", "fetch_refs", "branches_like", "push_commit", "drop_branch")
NEVER = ("approve", "mark_draft", "edit_pr", "edit_pr_body", "answer_thread", "rerequest", "retarget")
STEPS = ("mark_ready", "push_commit", "create_pr", "rerun_checks", "close_pr", "drop_branch", "merge")
ACTIONS = [{"name": "ci", "state": "FAILURE", "link": "https://github.com/o/r/actions/runs/7/job/1"}]


class World(test_merge_by_tick.Lands):
    """A real origin and clone, and a GitHub that knows the PRs of finished runs."""

    def setUp(self):
        super().setUp()
        self.git, self.on, self.done, self.reran = Clones(self.root), True, 1600.0, []
        git(self.git.author, "push", "-q", "origin", "HEAD:refs/heads/release")
        git(self.git.clone, "config", "user.name", "t")
        git(self.git.clone, "config", "user.email", "t@example.com")
        for name in GIT:
            setattr(self.tools, name, getattr(Tools(), name))
        self.never = {name: mock.Mock(side_effect=AssertionError(name)) for name in NEVER}
        self.updated, self.quiet = [], set()  # quiet: each PR that GitHub never shows as merged
        origin = self.git.origin
        reads = {
            "pr_state": lambda pr, fresh=False: {"state": self.prs[pr]["state"], "isDraft": self.prs[pr].get("draft", True), "baseRefName": self.prs[pr]["base"], "reviewDecision": self.prs[pr].get("review", ""), "body": "", "headRefOid": self.prs[pr]["head"], "mergeCommit": self.prs[pr].get("commit")},
            "against_base": lambda pr, head: {"behind": self.behind(head), "base": git(origin, "rev-parse", "main"), "branch": self.prs[pr]["base"], "mergeable": "MERGEABLE", "files": git(origin, "diff", "--name-only", f"main...{head}").split(), "theirs": None},
            "behind": lambda pr, base, head: self.behind(head, base),
            "merge": self.merge_pr,
            "update_branch": self.update,
            "pr_title": lambda pr: f"Change {self.prs[pr]['branch']}",
            "mark_ready": lambda work, pr: self.prs[pr].update(draft=False),
            "checks": lambda pr: (self.prs[pr]["head"], self.prs[pr]["checks"]),
            "health": lambda pr, fresh=False: self.prs[pr],
            "head_branch": lambda pr: self.prs[pr]["branch"],
            "open_threads": lambda pr: self.prs[pr]["threads"],
            "commit_sha": lambda repo, ref: git(self.git.origin, "rev-parse", ref),
            "checks_done": lambda pr: self.done,
            "run_head": lambda pr, link: self.prs[pr]["head"] if "/actions/runs/" in link else "",
            "rerun_checks": lambda work, links: self.reran.append(links),
            "find_pr": lambda work, branch: next((pr for pr, at in self.prs.items() if at["branch"] == branch and at["state"] == "OPEN"), ""),
            "close_pr": lambda pr: self.prs[pr].update(state="CLOSED"),
            "create_pr": self.create,
        }
        for name, fake in (reads | self.never).items():
            setattr(self.tools, name, fake)
        self.prs, self.opened, self.admins = {}, [], []
        self.allows = {  # what gh says of merges into main, by the end of each call
            "mergeCommitAllowed": {"mergeCommitAllowed": True},
            "/rules/branches/main?per_page=100": [],
            "/branches/main": {"protected": False, "protection": {"enabled": False, "required_status_checks": {"enforcement_level": "off", "contexts": [], "checks": []}}},
        }
        asked = mock.patch("workshop.tools.run_json", side_effect=lambda *args, **how: next(answer for end, answer in self.allows.items() if args[-1].endswith(end)))
        asked.start()
        self.addCleanup(asked.stop)
        self.engine.store.path("repo", "DE-1").unlink()

    def tearDown(self):
        self.assertEqual([name for name, fake in self.never.items() if fake.called], [])
        super().tearDown()

    def cfg(self, **how):
        found = super().cfg(**how)
        found["repos"]["repo"] |= {"path": str(self.git.clone), "merge_together": self.on}
        return found

    def add(self, number, files=None, **fields):
        head = self.git.head(number, files or {f"{number}.md": "x\n"})
        self.prs[url(number)] = {"state": "OPEN", "head": head, "checks": GREEN, "base": "main", "branch": f"b{number}", "threads": 0}
        return self.other(f"DE-{number + 100}", pr=url(number), pushed=head, **fields)

    def create(self, work, branch, base, title, body, draft=True):
        link = url(900 + len(self.opened))
        self.prs[link] = {"state": "OPEN", "head": self.branches()[branch], "checks": RUNNING, "base": base, "branch": branch, "threads": 0, "draft": draft}
        self.opened.append((link, title, body))
        return link

    def behind(self, head, base="main"):
        return int(git(self.git.origin, "rev-list", "--count", f"{head}..{base}"))

    def commit(self, tree, *parents, message="m"):
        return git(self.git.author, "commit-tree", tree, *(word for parent in parents for word in ("-p", parent)), "-m", message)

    def joined(self, ours, theirs):
        git(self.git.author, "fetch", "-q", "origin", ours, theirs)
        return git(self.git.author, "merge-tree", "--write-tree", ours, theirs)

    def merge_pr(self, pr, admin, sha, subject=""):
        """As GitHub merges: a squash, or a merge commit where a subject asks for one, which also merges each open PR whose head it brings in."""
        self.assertEqual((self.prs[pr]["state"], self.prs[pr].get("draft", True)), ("OPEN", False))
        if self.prs[pr]["head"] != sha:
            raise HeadMoved(pr, sha, self.prs[pr]["head"])
        main = git(self.git.origin, "rev-parse", "main")
        made = self.commit(self.joined(main, sha), main, *([sha] if subject else []), message=subject or f"squash {pr}")
        git(self.git.author, "push", "-q", "origin", f"{made}:refs/heads/main")
        git(self.git.author, "fetch", "-q", "origin")
        self.merged.append((pr, sha, subject))
        self.admins.append(admin)
        for other, at in self.prs.items():
            if at["state"] == "OPEN" and other not in self.quiet and (other == pr or not self.behind(made, at["head"])):
                at.update(state="MERGED", commit={"oid": made} if other == pr else None)

    def update(self, pr, head):
        """GitHub's own merge of the base into the branch of a PR."""
        self.updated.append(pr)
        main = git(self.git.origin, "rev-parse", "main")
        new = self.commit(self.joined(head, main), head, main)
        git(self.git.author, "push", "-qf", "origin", f"{new}:refs/pull/{pr.rsplit('/', 1)[-1]}/head")
        self.prs[pr].update(head=new, checks=RUNNING)
        self.tools.parented = {**self.tools.parented, new: [head, main]}

    def branches(self):
        return dict(row.split()[::-1] for row in git(self.git.origin, "for-each-ref", "--format=%(objectname) %(refname:short)", "refs/heads/merge-trial").splitlines())

    singles = False  # whether a PR also merges alone here

    def tick(self, cfg=None):
        """The parts of a tick that can merge, in their order."""
        cfg = cfg or self.cfg()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.nullcontext() if self.singles else mock.patch.object(merge_by_tick, "merge_turn", return_value=False):
            finish_merges(self.engine, cfg)
            merge_by_tick.tick_ended(self.engine, cfg)
            merge_together.tick_ended(self.engine, cfg)

    def push(self, number, text="again\n"):
        self.prs[url(number)]["head"] = self.git.head(number, {f"{number}.md": text})

    def begin(self, *numbers):
        for number in numbers or (1, 2):
            self.add(number)
        self.tick()
        return self.opened[-1][0]

    def result(self, count=1):
        found = self.kinds("merge_trial")
        self.assertEqual(len(found), count)
        self.assertEqual((self.branches(), [pr for pr, *_ in self.opened if self.prs[pr]["state"] == "OPEN"]), ({}, []))
        return found[-1]

    def reasons(self):
        return [event["reason"] for event in self.kinds("check_failed")]


class Trials(World):
    def test_four_prs_go_into_one_pr_from_the_tip_in_merge_order(self):
        before = self.git.state()
        self.begin(1, 2, 3, 4, 5)
        self.tick()
        [(link, title, body)] = self.opened
        [(branch, tip)] = self.branches().items()
        log = git(self.git.origin, "log", "--first-parent", "--reverse", "--format=%P", f"main..{branch}").splitlines()
        self.assertEqual([line.split()[1] for line in log], [self.prs[url(n)]["head"] for n in (1, 2, 3, 4)])
        self.assertEqual(log[0].split()[0], git(self.git.origin, "rev-parse", "main"))
        self.assertEqual(git(self.git.origin, "log", "--first-parent", "--reverse", "--format=%s", f"main..{branch}").splitlines(), [f"Change b{n} (#{n})" for n in (1, 2, 3, 4)])
        self.assertFalse(self.prs[link]["draft"])
        for text in (title, body):
            self.assertTrue(text.startswith("[ai] "))
            self.assertRegex(text, r"#1, #2, #3 and #4.*(?i:do not merge)")
            self.assertNotRegex(text, re.compile(r"\b(clos|fix|resolv)", re.IGNORECASE))
        self.done, self.prs[link]["checks"] = 1000.0 + 7.5 * 60, GREEN
        self.tick()
        said = self.result()
        self.assertEqual(
            {name: said[name] for name in ("prs", "result", "minutes", "pr", "base", "reran", "moved", "checks", "why")},
            {"prs": [url(n) for n in (1, 2, 3, 4)], "result": "passed", "minutes": 7.5, "pr": link, "base": log[0].split()[0], "reran": False, "moved": False, "checks": [], "why": ""},
        )
        self.assertEqual(self.git.state(), before)
        self.tick()
        self.result()
        self.add(6)
        self.tick()
        self.assertEqual([title for _, title, _ in self.opened[1:]], ["[ai] Trial of #5 and #6, do not merge"])

    def test_each_reason_of_hold_a_stack_and_another_base_keep_a_pr_out(self):
        for why, fields, now in (("hold", {"hold_reason": "wait"}, {}), ("order", {"merge_after": "DE-9"}, {}), ("layer", {"below": "DE-9"}, {}), ("thread", {}, {"threads": 1}), ("check", {}, {"checks": RUNNING}), ("base", {}, {"base": "release"}), ("ready by a person", {}, {"draft": False}),("key", {}, {}), ("stack", {}, {})):
            with self.subTest(why):
                self.doCleanups()
                self.setUp()
                self.add(1, **fields)
                self.prs[url(1)].update(now)
                if why == "key":
                    self.tools.key_changes = lambda pr, head: {"paths": [".github/ci.yml"] if pr == url(1) else [], "sectioned": [], "bumps": False}
                if why == "stack":
                    self.tools.open_stack = lambda pr: [url(1), url(8)] if pr == url(1) else []
                self.add(2)
                self.tick()
                self.assertEqual((self.opened, self.reasons()), ([], []))
                self.begin(3)
                self.assertIn("#2 and #3,", self.opened[0][1])

    def test_a_conflict_stays_out_and_fewer_than_two_start_nothing(self):
        for number, files in ((1, {"a": "1\n"}), (2, {"a": "2\n"})):
            self.add(number, files)
        git(self.git.author, "checkout", "-q", "--detach", "origin/main")
        self.tick()
        self.assertEqual((self.opened, self.branches()), ([], {}))
        self.begin(3)
        self.assertIn("#1 and #3,", self.opened[0][1])

    def test_a_missing_check_waits_and_with_none_required_it_waits_for_late_ones(self):
        link = self.begin()
        self.tools.required = ("ci", "slow")
        self.prs[link]["checks"] = GREEN
        self.tick()
        self.assertEqual(self.kinds("merge_trial"), [])
        self.tools.required = ()
        self.tick()
        self.assertEqual(self.kinds("merge_trial"), [])
        self.now += 90
        self.tick()
        self.assertEqual(self.result()["result"], "passed")

    def test_a_skipped_check_is_no_pass(self):
        link = self.begin()
        skipped = [{"name": "ci", "state": "SKIPPED", "link": ""}]
        for required, checks in (((), skipped), (("ci",), [*skipped, {"name": "lint", "state": "SUCCESS", "link": ""}])):
            self.tools.required, self.prs[link]["checks"] = required, checks
            self.now += 90
            self.tick()
            self.assertEqual(self.kinds("merge_trial"), [])
        self.now += 3600
        self.tick()
        self.assertEqual(self.result()["result"], "ended")

    def test_a_failed_check_runs_once_more(self):
        for again, result in ((GREEN, "passed"), (ACTIONS, "failed")):
            with self.subTest(result):
                self.doCleanups()
                self.setUp()
                link = self.begin()
                self.prs[link]["checks"] = ACTIONS + RUNNING
                self.tick()
                self.assertEqual(self.reran, [], "the run hasn't ended")
                self.prs[link]["checks"] = ACTIONS
                self.tick()
                self.tick()  # GitHub still gives the old result
                self.assertEqual((len(self.reran), self.kinds("merge_trial")), (1, []))
                self.done, self.prs[link]["checks"] = 2200.0, again
                self.tick()
                said = self.result()
                self.assertEqual((said["result"], said["reran"], said["minutes"], said["checks"]), (result, True, 20.0, ["ci"] if again == ACTIONS else []))

    def test_a_rerun_that_github_never_gives_fails_and_is_asked_for_once(self):
        self.prs[self.begin()]["checks"] = ACTIONS
        self.tick()
        self.now += 90
        self.tick()
        self.assertEqual((self.result()["result"], len(self.reran)), ("failed", 1))

    def test_a_rerun_late_in_the_limit_gets_its_full_time(self):
        self.prs[self.begin()]["checks"] = ACTIONS
        self.now += 3700
        self.tick()
        self.assertEqual((len(self.reran), self.kinds("merge_trial")), (1, []))

    def test_a_tick_after_a_trial_reads_nothing_from_origin(self):
        self.prs[self.begin()]["checks"] = GREEN
        self.tick()
        self.result()
        with mock.patch.object(self.tools, "fetch_refs") as fetched, mock.patch.object(self.tools, "branches_like") as looked:
            self.tick()
        self.assertEqual((fetched.call_count, looked.call_count), (0, 0))

    def test_a_red_check_from_elsewhere_or_a_refused_rerun_fails_at_once(self):
        for red, why in ((RED, ""), (ACTIONS + RED, ""), (ACTIONS, "HTTP 403")):
            with self.subTest(red=red):
                self.doCleanups()
                self.setUp()
                self.tools.rerun_checks = mock.Mock(side_effect=ToolError("HTTP 403"))
                self.prs[self.begin()]["checks"] = red
                self.tick()
                said = self.result()
                self.assertEqual((said["result"], said["reran"], said["checks"]), ("failed", False, ["ci"]))
                self.assertEqual(self.tools.rerun_checks.called, bool(why))
                self.assertIn(why, said["why"])

    def test_a_move_of_main_or_a_pr_merges_nothing_and_a_new_trial_takes_those_left(self):
        for where, second in (("main", "#1, #2 and #3,"), ("pr", "#2 and #3,")):
            with self.subTest(where):
                self.doCleanups()
                self.setUp()
                link = self.begin(1, 2, 3)
                if where == "main":
                    git(self.git.author, "push", "-q", "origin", "HEAD:main")
                else:
                    self.push(1)
                self.tick()
                self.assertEqual(self.prs[link]["state"], "OPEN")
                self.prs[link]["checks"] = GREEN
                self.tick()
                [said] = self.kinds("merge_trial")
                self.assertEqual((said["result"], said["moved"], self.merged, len(self.opened)), ("ended", True, [], 2))
                self.assertIn(second, self.opened[1][1])

    def test_a_trial_ends_without_a_result(self):
        def late(link):
            self.now += 3600

        def back(link):
            self.now -= 500
            self.tick()
            self.now += 3600

        for why, change in (("60 minutes", late), ("60 minutes", back), ("turned off", lambda link: setattr(self, "on", False)), ("merged", lambda link: self.prs[link].update(state="MERGED")), ("closed", lambda link: self.prs[link].update(state="CLOSED"))):
            with self.subTest(why):
                self.doCleanups()
                self.setUp()
                change(self.begin())
                self.tick()
                said = self.result()
                self.assertEqual((said["result"], said["minutes"]), ("ended", None))
                self.assertIn(why, said["why"])
                self.tick()
                self.assertEqual(len(self.opened), 1, "the same heads get no second trial")

    def test_a_rerun_starts_the_limit_again_and_a_clock_that_moved_back_gives_no_minutes(self):
        link = self.begin()
        self.now += 3000
        self.prs[link]["checks"] = ACTIONS
        self.tick()
        self.now += 3000
        self.done, self.prs[link]["checks"] = 900.0, RUNNING
        self.tick()
        self.assertEqual(self.kinds("merge_trial"), [])
        self.prs[link]["checks"] = GREEN
        self.tick()
        self.assertIsNone(self.result()["minutes"])

    def test_a_branch_someone_pushed_to_stays(self):
        link = self.begin()
        [(branch, _)] = self.branches().items()
        git(self.git.author, "push", "-qf", "origin", f"HEAD:refs/heads/{branch}")
        self.prs[link]["head"] = self.branches()[branch]
        self.tick()
        [said] = self.kinds("merge_trial")
        self.assertEqual((said["result"], self.prs[link]["state"], list(self.branches())), ("ended", "CLOSED", [branch]))
        self.assertIn("stays on GitHub", said["why"])

    def test_a_refusal_ends_it_and_no_answer_is_tried_again(self):
        token = "ghp_" + "a1B2" * 9
        self.add(1)
        self.add(2)
        git(self.git.clone, "remote", "set-url", "--push", "origin", str(self.root / "nowhere"))
        self.tick()
        self.assertEqual((self.opened, len(self.reasons())), ([], 1))
        git(self.git.clone, "remote", "set-url", "--push", "origin", str(self.git.origin))
        with mock.patch.object(self.tools, "create_pr", side_effect=Offline("HTTP 502")):
            self.tick()
        self.assertEqual(self.kinds("merge_trial"), [])
        with mock.patch.object(self.tools, "create_pr", side_effect=ToolError(f"HTTP 422 {token}")):
            self.tick()
            said = self.result()
            self.tick()
        self.assertEqual((self.result()["result"], said["pr"]), ("ended", ""))
        self.assertIn("<hidden secret>", said["why"])
        self.assertNotIn(token, str(self.engine.store.history()))

    def test_a_close_or_a_read_that_github_refuses_does_not_hold_back_the_result(self):
        for call, moved, why in (("close_pr", False, "refused to close its PR: HTTP 403"), ("commit_sha", True, "")):
            with self.subTest(call):
                self.doCleanups()
                self.setUp()
                self.prs[self.begin()]["checks"] = RED
                with mock.patch.object(self.tools, call, side_effect=ToolError("HTTP 403")):
                    self.tick()
                [said] = self.kinds("merge_trial")
                self.assertEqual((said["result"], said["moved"], self.branches()), ("failed", moved, {}))
                self.assertIn(why, said["why"])

    def test_a_delete_with_no_answer_is_tried_again(self):
        self.prs[self.begin()]["checks"] = GREEN
        with mock.patch("workshop.tools.Tools._push_from", side_effect=Offline("timed out")):
            self.tick()
        self.assertEqual((self.kinds("merge_trial"), len(self.branches())), ([], 1))
        self.tick()
        self.assertEqual((self.result()["result"], self.result()["why"]), ("passed", ""))

    def test_a_read_with_no_answer_is_tried_again(self):
        self.prs[self.begin()]["checks"] = GREEN
        with mock.patch.object(self.tools, "commit_sha", side_effect=Offline("HTTP 502")):
            self.tick()
        self.assertEqual(self.kinds("merge_trial"), [])
        self.tick()
        self.assertEqual((self.result()["result"], self.result()["moved"]), ("passed", False))

    def test_a_rerun_with_no_answer_is_asked_for_again(self):
        self.prs[self.begin()]["checks"] = ACTIONS
        with mock.patch.object(self.tools, "rerun_checks", side_effect=Offline("HTTP 502")):
            self.tick()
        self.now += 90
        self.tick()
        self.assertEqual((self.kinds("merge_trial"), len(self.reran)), ([], 1))

    def test_a_push_that_fails_on_the_side_of_github_is_no_refusal(self):
        with mock.patch("workshop.tools.run", side_effect=ToolError("error: RPC failed; HTTP 502\nerror: failed to push some refs")), self.assertRaises(Offline):
            self.tools.push_commit(self.git.clone, "a" * 40, "merge-trial/x")

    def test_a_pr_with_no_answer_starts_nothing_and_a_refused_one_stays_out(self):
        for failed, opened in ((Offline("HTTP 502"), 0), (ToolError("HTTP 404"), 1)):
            with self.subTest(str(failed)):
                self.doCleanups()
                self.setUp()
                for number in (1, 2, 3):
                    self.add(number)
                real = self.tools.checks
                with mock.patch.object(self.tools, "checks", side_effect=lambda pr: mock.Mock(side_effect=failed)() if pr == url(1) else real(pr)):
                    self.tick()
                self.assertEqual((len(self.opened), len(self.reasons())), (opened, 1))
                self.assertTrue(all("#2 and #3," in title for _, title, _ in self.opened))

    def test_a_pr_the_tick_is_merging_merged_or_gave_up_stays_out(self):
        for why, file, saved, fields in (("merging", MERGING, {url(1): {}}, {}), ("its stack", MERGING, {url(8): {"stack": [url(1), url(8)]}}, {}), ("gave up", TICK_MERGE_LEFT, {url(1): {}}, {}), ("merged", MERGED_PRS, {url(1): "a1"}, {}), ("merged by", "", {}, {"merged_by": "you"}), ("layer", "", {}, {"below": "DE-9"}), ("not finished", "", {}, {"stands": "wait"})):
            with self.subTest(why):
                self.doCleanups()
                self.setUp()
                self.add(1, **fields), self.add(2), self.add(3)
                if file:
                    self.engine.store.write(file, saved)
                self.assertEqual([run.pr for run in merge_together.in_line(self.engine, self.cfg(), "repo")], [url(2), url(3)])

    def test_a_trial_never_passes_where_the_required_checks_cant_be_read(self):
        self.prs[self.begin()]["checks"] = GREEN
        self.now += 90
        with mock.patch.object(self.tools, "required_checks", side_effect=ToolError("HTTP 403")):
            self.tick()
        self.assertEqual(self.result()["result"], "ended")

    def test_a_lost_trial_keeps_a_commit_someone_pushed_to_its_branch(self):
        old = self.begin()
        [(branch, _)] = self.branches().items()
        git(self.git.author, "push", "-qf", "origin", f"HEAD:refs/heads/{branch}")
        theirs = self.branches()[branch]
        self.engine.store.state_path(merge_together.STATE).unlink()
        self.add(3)
        self.tick()
        self.assertEqual((self.prs[old]["state"], self.branches().get(branch), len(self.opened)), ("CLOSED", theirs, 2))

    def test_a_branch_that_github_keeps_stops_no_later_trial(self):
        self.prs[self.begin()]["checks"] = GREEN
        git(self.git.origin, "config", "receive.denyDeletes", "true")
        self.tick()
        self.assertIn("stays on GitHub", self.kinds("merge_trial")[0]["why"])
        self.add(3), self.add(4)
        self.tick()
        self.assertEqual((len(self.opened), len(self.branches())), (2, 2))

    def test_push_commit_tells_a_refusal_from_no_answer(self):
        self.add(1)
        clone, head = self.git.clone, self.prs[url(1)]["head"]
        self.tools.fetch_refs(clone, "refs/pull/1/head")
        for _ in range(2):  # the second finds it there
            self.tools.push_commit(clone, head, "merge-trial/x")
        with self.assertRaises(ToolError) as refused:
            self.tools.push_commit(clone, git(clone, "rev-parse", "HEAD"), "merge-trial/x")
        self.assertNotIsInstance(refused.exception, Offline)
        git(clone, "remote", "set-url", "origin", str(self.root / "nowhere"))
        with self.assertRaises(Offline):
            self.tools.push_commit(clone, head, "merge-trial/x")

    def test_a_lost_or_damaged_file_leaves_no_trial_pr_behind(self):
        for damage in (None, "{", "[]", '{"repo": {"trial": {"tip": 1}, "tried": 2}}', '{"repo": 5}', '{"repo": []}', '{"repo": null}'):
            with self.subTest(damage):
                self.doCleanups()
                self.setUp()
                old, saved = self.begin(), self.engine.store.root / merge_together.STATE
                git(self.git.origin, "branch", "merge-trial/mine", "main")
                saved.unlink() if damage is None else saved.write_text(damage, encoding="utf-8")
                for person in (True, False):
                    self.assertIn("is a trial", refused_to(self.engine, self.cfg(), old, person))
                with contextlib.redirect_stderr(io.StringIO()):
                    self.tick()
                self.assertEqual((self.prs[old]["state"], len(self.branches())), ("CLOSED", 2))
                self.assertIn("merge-trial/mine", self.branches())

    def test_a_live_trial_of_another_install_or_another_name_stays(self):
        for whose in ("install", "name"):
            with self.subTest(whose):
                self.doCleanups()
                self.setUp()
                old, store, cfg = self.begin(), self.engine.store, self.cfg()
                if whose == "install":  # its files are on another machine
                    store.state_path(merge_together.STATE).unlink()
                    store.state_path(merge_together.MARK).unlink()
                else:
                    cfg["repos"]["two"] = cfg["repos"]["repo"]
                    store.write(merge_together.STATE, {"two": store.read(merge_together.STATE)["repo"]})
                self.add(3)  # so the new trial has a commit of its own
                self.tick(cfg)
                self.assertEqual(([self.prs[pr]["state"] for pr, *_ in self.opened], self.kinds("merge_trial")), (["OPEN", "OPEN"], []))
                self.assertIn(self.prs[old]["branch"], self.branches())
                self.assertIn("is a trial", refused_to(self.engine, self.cfg(), old, True))

    def test_a_damaged_mark_leaves_the_live_trial_of_another_install_alone(self):
        for damage in ("{", "[]", "{}", '{"mark": "*"}', '{"mark": ""}', '{"mark": 5}'):
            with self.subTest(damage):
                self.doCleanups()
                self.setUp()
                old, store = self.begin(), self.engine.store
                store.state_path(merge_together.STATE).unlink()  # it is on the machine of the other install
                store.state_path(merge_together.MARK).write_text(damage, encoding="utf-8")
                self.add(3)
                with contextlib.redirect_stderr(io.StringIO()):
                    self.tick()
                self.assertEqual([self.prs[pr]["state"] for pr, *_ in self.opened], ["OPEN", "OPEN"])
                self.assertIn(self.prs[old]["branch"], self.branches())

    def test_a_run_file_nobody_can_read_stops_the_trial_until_it_is_mended(self):
        link = self.begin()
        self.prs[link]["checks"] = GREEN
        broken = self.engine.store.path("repo", "DE-9")
        broken.write_text("{", encoding="utf-8")
        self.tick()
        self.assertEqual((self.prs[link]["state"], len(self.branches()), self.kinds("merge_trial")), ("OPEN", 1, []))
        broken.unlink()
        self.tick()
        self.assertEqual(self.result()["result"], "passed")

    def test_nobody_merges_a_trial_however_its_link_is_spelled(self):
        self.prs[self.begin()]["checks"] = GREEN
        for on in (True, False):  # the tick has yet to end it
            self.on = on
            for link in (url(900), "https://github.com/O/R/pull/0900/"):
                for person in (True, False):
                    self.engine.person = person
                    self.assertIn("is a trial", refused_to(self.engine, self.cfg(), link, person))
                    with self.assertRaisesRegex(ToolError, "is a trial"):
                        merge(self.engine, self.cfg(), link)

    def test_doctor_refuses_a_value_that_is_no_boolean_and_names_the_repo(self):
        for value in ("true", 1, None, []):
            self.assertIn("repos.mine.merge_together", features.bad_settings({"repos": {"mine": {"merge_together": value}}}))
        for table in ({}, {"merge_together": True}, {"merge_together": False}):
            self.assertEqual(features.bad_settings({"repos": {"mine": table}}), "")

    def test_one_finished_pr_costs_no_call(self):
        self.add(1)
        self.add(2, merge_after="DE-101")
        with mock.patch.object(self.engine, "tools", mock.Mock(spec=["cool"])):
            self.assertEqual(merge_together.start(self.engine, self.cfg(), "repo"), "")
        self.assertEqual(self.reasons(), [])


class Killed(BaseException):
    pass


class Rules(World):
    def test_a_tick_killed_anywhere_still_gives_one_result_and_leaves_nothing(self):
        """Invariant: same result when run twice. A killed tick, run again, merges each PR once and logs it once."""
        chance = random.Random(1726)
        for number in range(60):
            again, kills = chance.choice((GREEN, ACTIONS)), {(chance.choice((*STEPS, "note")), chance.choice(("before", "after"))) for _ in range(chance.randint(1, 7))}
            with self.subTest(number=number, kills=kills, again=again):
                self.doCleanups()
                self.setUp()
                self.add(1), self.add(2)

                def dying(name, real):
                    def act(*args, **how):
                        if (name, "before") in kills:
                            kills.remove((name, "before"))
                            raise Killed
                        found = real(*args, **how)
                        if (name, "after") in kills:
                            kills.remove((name, "after"))
                            raise Killed
                        return found

                    return act

                for name in STEPS:
                    setattr(self.tools, name, dying(name, getattr(self.tools, name)))
                for _ in range(16):
                    self.engine = self.fresh_engine()
                    self.engine.store.note = dying("note", self.engine.store.note)
                    for link, *_ in self.opened:
                        self.prs[link]["checks"] = again if self.reran else ACTIONS
                        self.done = 2200.0 if self.reran else 1600.0
                    with contextlib.suppress(Killed):
                        self.tick()
                    self.now += 100
                said = self.result()
                self.assertEqual((len(self.opened), said["result"], said["reran"]), (1, "passed" if again == GREEN else "failed", True))
                merged = [url(1), url(2)] if again == GREEN else []
                self.assertEqual((len(self.merged), sorted(event["pr"] for event in self.kinds("merged_by_tick"))), (bool(merged), merged))
                self.assertEqual([run.merged_by for run in self.engine.store.all()], ["someone" if merged else ""] * 2)
                self.assertEqual(self.engine.store.read(merge_together.STATE)["repo"]["late"], {})

    def test_with_the_setting_off_each_call_is_the_one_from_before(self):
        """Invariant: old and new code agree. The old code had no `trial_hold`, no `trial_first` and no call of merge_together.py in the pick."""
        before = mock.Mock(**{"turn.return_value": None, "first_in_line.return_value": "", "is_on.return_value": False})
        chance = random.Random(1726)
        for number in range(25):
            prs = [(n, {"threads": chance.choice((0, 0, 1)), "checks": chance.choice((GREEN, GREEN, RED, RUNNING))}) for n in range(1, chance.randint(2, 5))]
            calls = {}
            for old in (True, False):
                self.doCleanups()
                self.setUp()
                self.on, calls[old] = False, []
                self.tools.commit_sha, self.tools.behind = lambda repo, ref: "b1", lambda *_: 0
                self.tools.against_base = lambda pr, head: {"behind": number % 2, "base": "b1", "branch": "main", "mergeable": "MERGEABLE", "files": ["a.py"], "theirs": None}
                for name in dir(self.tools):
                    if callable(real := getattr(self.tools, name)) and not name.startswith("__"):
                        real = (lambda *_, **__: None) if name in (*NEVER, "merge", "update_branch", "mark_ready") else real
                        setattr(self.tools, name, lambda *args, _name=name, _real=real, **how: (calls[old].append((_name, [str(one).replace(str(self.root), "") for one in args])), _real(*args, **how))[1])
                for n, now in prs:
                    self.add(n)
                    self.prs[url(n)].update(now, head=f"h{n}")
                    self.change_pushed(n)
                with contextlib.ExitStack() as patches, contextlib.redirect_stdout(io.StringIO()):
                    if old:
                        for name in ("trial_hold", "trial_first"):
                            patches.enter_context(mock.patch(f"workshop.merging.{name}", return_value=""))
                        patches.enter_context(mock.patch.object(merge_by_tick, "merge_together", before))
                    for _ in range(3):
                        finish_merges(self.engine, self.cfg())
                        merge_by_tick.tick_ended(self.engine, self.cfg())
                        if not old:
                            merge_together.tick_ended(self.engine, self.cfg())
                        refused_to(self.engine, self.cfg(), url(1), True)
                        with contextlib.suppress(ToolError):
                            merge(self.engine, self.cfg(), url(1))
                        self.now += 100
            with self.subTest(number=number, prs=prs):
                self.assertTrue(calls[True])
                self.assertEqual(calls[False], calls[True])

    def change_pushed(self, number):
        run = self.engine.store.load("repo", f"DE-{number + 100}")
        run.pushed = f"h{number}"
        self.engine.save(run)


def load_tests(loader, tests, pattern):
    """Leaves out the tests of the class the world is built on."""
    return unittest.TestSuite(kind(name) for kind in (Trials, Rules) for name in vars(kind) if name.startswith("test_"))

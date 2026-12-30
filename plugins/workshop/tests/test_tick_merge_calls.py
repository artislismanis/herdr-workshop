"""What the tick asks GitHub about a PR it can't merge: features/merge_by_tick.md, "What a held PR costs". Only `gh` is faked, so a test can count each request."""

import isolation  # noqa: F401
import contextlib
import copy
import io
import json
import random
import re
import unittest
from collections import Counter
from unittest import mock

import test_merge_by_tick
from fakes import FakeTools, old_order, to_draft
from test_merge_by_tick import TOP, URL
from workshop.engine_base import CANCELLED, CI_MINUTES, DROPPED, TICK_MERGES, TICK_MERGE_HELD, MERGING, VERDICTS
from workshop.basewatch import LAG
from workshop.features import asks
from workshop.merge_reads import settled
from workshop.merging import finish_merges
from workshop.shell import Limited, Offline, ToolError
from workshop.sources import GitHubSource, PrepareSource, WorkItem
from workshop.tick import start_reviews
from workshop.tools import Tools
from workshop.without_me import not_ready
from workshop.work_item_copy import save

TICK_MERGE_LEFT, TICK_MERGE_READS = "landing-left.json", "landing-reads.json"
FEW = 5
REAL = (
    "_warmed _rules _compare _stack _reviewed merged_as runs_on pr_state timeline author merge against_base behind files_between tested_base strict commit_sha branch_rules required_checks review_asked rulesets_ask_review closes "
    "in_stack stack_base open_below open_stack stale_below open_threads checks checks_done commit_checks commit_done ignored_checks blockers tick_merge_look mark_ready mark_draft head_branch key_changes _sections_changed"
).split()


class GitHub:
    """Two drafts that pass, each with an issue, and the base they share. `calls` has each request."""

    def __init__(self):
        self.calls, self.offline, self.merged, self.refused = [], False, [], ""
        self.prs = {str(n): {"head": f"h{n}", "draft": True, "state": "OPEN", "checks": {"ci": "SUCCESS"}, "threads": 0, "events": [], "author": "me", "files": ["a.py"], "mergeable": "MERGEABLE", "body": "", "changes": False, "decision": None} for n in (9, 10)}
        self.issues = {str(n): {"labels": ["size-s", "risk-low"], "body": "Do it.", "comments": []} for n in (1, 2)}
        self.tip, self.base, self.required, self.stack = "b1", {"ci": "SUCCESS"}, ["ci"], []
        self.rulesets, self.classic = [], False  # more rules on the base, and whether it has classic protection, which only an admin may read
        self.proven = False  # whether the files at the tip passed on the PR it came from

    def merged_from(self, sha):
        tree = lambda oid: {"oid": oid}
        head = {"oid": "h3", "tree": tree("t1" if self.proven else "t2"), "statusCheckRollup": {"contexts": {"pageInfo": {"hasNextPage": False}, "nodes": [{"__typename": "CheckRun", "name": "ci", "status": "COMPLETED", "conclusion": "SUCCESS", "detailsUrl": "https://github.com/o/r/actions/runs/7/job/1"}]}}}
        pr = {"number": 3, "url": "https://github.com/o/r/pull/3", "merged": True, "mergeCommit": {"oid": sha}, "commits": {"nodes": [{"commit": head}]}}
        return {"repository": {"object": {"tree": tree("t1"), "statusCheckRollup": None, "associatedPullRequests": {"pageInfo": {"hasNextPage": False}, "nodes": [pr]}}}}

    def rollup(self, checks):
        return {"contexts": {"pageInfo": {"hasNextPage": False}, "nodes": [{"__typename": "StatusContext", "context": name, "state": state, "targetUrl": ""} for name, state in checks.items()]}}

    def reviews(self, pr):
        return {"nodes": [{"state": "CHANGES_REQUESTED", "createdAt": "1", "author": {"login": "them", "__typename": "User"}, "commit": {"oid": pr["head"]}}] if pr["changes"] else []}

    def look(self, number, item):
        pr = self.prs[number]
        found = {
            "state": pr["state"], "isDraft": pr["draft"], "mergeable": pr["mergeable"], "headRefOid": pr["head"], "commits": {"nodes": [{"commit": {"statusCheckRollup": self.rollup(pr["checks"])}}]},
            "reviewDecision": pr["decision"], "baseRefName": "main", "body": pr["body"], "author": {"login": pr["author"]}, "reviews": self.reviews(pr), "reviewThreads": {"nodes": [{"isResolved": False}] * pr["threads"]},
            "timelineItems": {"filteredCount": len(pr["events"])}, "baseRef": {"target": {"oid": self.tip, "statusCheckRollup": self.rollup(self.base)}},
        }
        issue = self.issues.get(item.rsplit("/", 1)[-1])
        return {"pr": found} | ({"item": {"url": item, "body": issue["body"], "comments": {"totalCount": len(issue["comments"]), "nodes": issue["comments"]}}} if item else {})

    def graphql(self, argv):
        given = dict(pair.split("=", 1) for pair in argv[4::2])
        if "associatedPullRequests" in given["query"]:
            return self.merged_from(given["sha"])
        if "pr: resource" in given["query"]:
            return self.look(given["url"].rsplit("/", 1)[-1], given.get("item", ""))
        if "resource(url: $url)" in given["query"]:
            return {"resource": {"author": {"login": "me"}, "reviews": self.reviews(self.prs[given["url"].rsplit("/", 1)[-1]])}}
        return {"repository": {"pullRequest": {"reviewThreads": {"nodes": [{"isResolved": False}] * self.prs[given["n"]]["threads"]}}}}

    def view(self, number, fields):
        pr = self.prs[number]
        every = {
            "state": pr["state"], "isDraft": pr["draft"], "reviewDecision": pr["decision"] or "", "headRefOid": pr["head"], "baseRefName": "main", "body": pr["body"], "mergeCommit": None, "mergedAt": None, "mergedBy": None, "latestReviews": [],
            "author": {"login": pr["author"]}, "mergeable": pr["mergeable"], "statusCheckRollup": self.rollup(pr["checks"])["contexts"]["nodes"], "potentialMergeCommit": None, "commits": [], "mergeStateStatus": "CLEAN",
            "headRefName": f"branch-{number}", "isCrossRepository": False,
        }
        return {name: every[name] for name in fields.split(",")}

    def api(self, path):
        if "/actions/runs?" in path:
            return {"total_count": 1, "workflow_runs": [{"id": 7, "event": "pull_request", "pull_requests": []}]}
        if path.endswith("/stacks"):
            return [[{"number": 1, "open": True, "pull_requests": [{"number": n} for n in self.stack]}] if self.stack else []]
        if path.endswith("/stacks/1"):
            return {"pull_requests": [{"number": n, "state": "open", "base": {"ref": "main"}, "html_url": f"https://github.com/o/r/pull/{n}"} for n in self.stack]}
        if found := re.search(r"/issues/(\d+)(/timeline)?$", path):
            return [self.prs[found[1]]["events"]] if found[2] else {"state": "open", "labels": [{"name": name} for name in self.issues[found[1]]["labels"]]}
        if found := re.search(r"/compare/(\S+)\.\.\.(\S+)$", path):
            pr = next((pr for pr in self.prs.values() if pr["head"] == found[2]), {"files": []})
            return {"behind_by": 0, "base_commit": {"sha": self.tip}, "files": [{"filename": name} for name in pr["files"]]}
        if "/rules/branches/" in path:
            return [{"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": name} for name in self.required]}}, *self.rulesets]
        if path.endswith("/protection"):
            raise ToolError("HTTP 403")
        if "/branches/" in path:
            return {"protected": self.classic, "protection": {"enabled": True, "required_status_checks": {"contexts": []}}}
        if path.endswith("check-runs?per_page=100"):
            return {"check_runs": []}
        if path.endswith("status?per_page=100"):
            return {"statuses": [{"context": name, "state": state.lower(), "target_url": "", "updated_at": "2026-01-01T00:00:00Z"} for name, state in self.base.items()]}
        return {"sha": self.tip}

    def json(self, *argv, **_):
        self.calls.append(argv)
        if self.offline or self.refused and self.refused in " ".join(argv):
            raise Offline("offline") if self.offline else ToolError("HTTP 403")
        if argv[1:3] == ("api", "graphql"):
            found = {"data": self.graphql(argv)}
        elif argv[1] == "api":
            found = self.api(argv[2])
        elif argv[1:3] == ("pr", "view"):
            found = self.view(argv[3].rsplit("/", 1)[-1], argv[5])
        elif argv[1:3] == ("issue", "view"):
            issue = self.issues[argv[3]]
            found = {"title": "T", "body": issue["body"], "url": f"https://github.com/o/r/issues/{argv[3]}", "comments": issue["comments"], "labels": []}
        else:
            found = {"squashMergeAllowed": True}
        return json.loads(json.dumps(found))

    def run(self, *argv, **_):
        self.calls.append(argv)
        pr = self.prs[argv[3].rsplit("/", 1)[-1]]
        if argv[2] == "merge":
            pr["state"] = "MERGED"
            self.merged.append(argv[3])
        else:
            pr["draft"] = "--undo" in argv
        return ""


class OnGitHub(FakeTools):
    def __init__(self, root):
        super().__init__(root)
        del self.behind


for name in Tools.__dict__.keys() & set(REAL):
    setattr(OnGitHub, name, Tools.__dict__[name])


class Calls(test_merge_by_tick.Lands):
    def setUp(self):
        super().setUp()
        self.hub, self.asked, self.second = GitHub(), [], []
        self.tools = self.engine.tools = OnGitHub(self.root)
        self.source = GitHubSource(self.root, "ai")
        self.engine.store.path("repo", "DE-1").unlink()
        self.run_.key, self.run_.pushed = "1", "h9"
        self.engine.save(self.run_)
        self.copy(self.run_)
        etags = lambda path, shape, cwd=None, *, stored=False: self.hub.json("gh", "api", path)
        for patch in (
            mock.patch("workshop.tools.run_json", self.hub.json), mock.patch("workshop.sources.run_json", self.hub.json), mock.patch("workshop.etags.read", etags), mock.patch("workshop.tools.run", self.hub.run),
            mock.patch("workshop.without_me.prepare_source", side_effect=lambda cfg, name: PrepareSource(self.source, {})), mock.patch("workshop.merging.land_now"), mock.patch("workshop.tick.no_room", return_value=False),
            mock.patch("workshop.features.asks.listing", side_effect=lambda engine, cfg: []), mock.patch("workshop.features.asks.holding", side_effect=lambda engine, strict: self.asked),mock.patch("workshop.features.second_check.holds", side_effect=lambda *_: self.second[0] if self.second else ""),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def copy(self, run):
        self.engine.store.files(run).mkdir(parents=True, exist_ok=True)
        save(self.engine.store, run, (WorkItem(run.key, "T", "Do it.", f"https://github.com/o/r/issues/{run.key}"), []))

    def cfg(self, **how):
        found = super().cfg(**how)
        found["repos"]["repo"]["second_check"] = ["low"] if self.second else []
        return found

    def next_one(self, **fields):
        run = self.other("2", pr=TOP, pushed="h10", **fields)
        self.copy(run)
        return run

    def settle(self):
        """A tick, and one more where that one told of a failed merge, as the next words it as a merge that failed before."""
        told = len(self.tools.notes)
        self.tick()
        if len(self.tools.notes) > told:
            self.tick()

    def tick(self, reviews=False):
        """One tick, with no memory of the last but the state folder. Gives the requests it made."""
        self.hub.calls.clear()
        with contextlib.redirect_stdout(io.StringIO()):
            if reviews:
                start_reviews(self.engine, self.cfg())
            super().tick()
        return list(self.hub.calls)

    def said(self, url=URL):
        found = self.engine.store.read(VERDICTS)
        return found["prs"].get(url), found["cells"].get(url), self.engine.store.read(TICK_MERGE_HELD).get(url)

    def pr(self, **fields):
        self.hub.prs["9"].update(fields)

    def issue(self, **fields):
        self.hub.issues["1"].update(fields)

    def pushed(self, *files):
        """A new head that an AI review passed, with no thread and no changes asked for."""
        self.heads = getattr(self, "heads", 0) + 1
        self.pr(head=f"h9-{self.heads}", threads=0, changes=False, files=list(files) or ["a.py"])
        self.verdict("PASS", f"h9-{self.heads}")

    def held(self):
        """Each reason that can clear, with what makes it hold and what clears it."""
        return {
            "checks running": (lambda: self.pr(checks={"ci": "PENDING"}), lambda: self.pr(checks={"ci": "SUCCESS"})),
            "checks failed": (lambda: self.pr(checks={"ci": "FAILURE"}), lambda: self.pr(checks={"ci": "SUCCESS"})),
            "red base": (lambda: self.hub.base.update(ci="FAILURE"), lambda: self.hub.base.update(ci="SUCCESS")),
            "red base, then a new tip": (lambda: self.hub.base.update(ci="FAILURE"), lambda: (setattr(self.hub, "tip", "b2"), self.hub.base.update(ci="SUCCESS"))),
            "base running": (lambda: self.hub.base.update(ci="PENDING"), lambda: self.hub.base.update(ci="SUCCESS")),
            "base lacks a check, then has it": (lambda: self.hub.required.append("slow"), lambda: (self.hub.base.update(slow="SUCCESS"), self.pr(checks={"ci": "SUCCESS", "slow": "SUCCESS"}))),
            "base lacks a check, then drops the rule": (lambda: self.hub.required.append("slow"), lambda: self.hub.required.remove("slow")),
            "open thread": (lambda: self.pr(threads=1), self.pushed),
            "asked changes": (lambda: self.pr(changes=True), self.pushed),
            "unlisted cell": (lambda: self.issue(labels=["size-l", "risk-low"]), lambda: self.issue(labels=["size-s", "risk-low"])),
            "release steps in the PR": (lambda: self.pr(body="## Release steps\n\n- Before the merge: restart it."), lambda: self.pr(body="")),
            "release steps in the work item": (lambda: self.issue(body="## Release steps\n\n- Before the merge: restart it."), lambda: self.issue(body="Do it.")),
            "CI changes": (lambda: self.pushed(".github/x.yml"), self.pushed),
            "a conflict": (lambda: self.pr(mergeable="CONFLICTING"), lambda: self.pr(mergeable="MERGEABLE")),
            "second check": (lambda: self.second.append("it has no second check yet"), self.second.clear),
            "an open decision": (lambda: self.asked.append(asks.Found("x", "lead", "Is #9 safe?")), self.asked.clear),
            "a push by someone else": (lambda: self.change(pushed="h0"), lambda: self.verdict("PASS", "h9")),
        }

    def test_a_held_pr_costs_few_calls_says_the_same_and_merges_once_its_hold_clears(self):
        for why in self.held():
            with self.subTest(why):
                self.doCleanups()
                self.setUp()
                hold, clear = self.held()[why]
                hold()
                self.settle()
                first, notes = self.said(), list(self.tools.notes)
                self.assertTrue(first[0], "it is held")
                for _ in range(2):
                    calls = self.tick()
                    self.assertLessEqual(len(calls), FEW, calls)
                    self.assertEqual((self.said(), self.tools.notes, self.hub.merged), (first, notes, []))
                clear()
                self.tick()
                self.assertEqual(self.hub.merged, [URL])

    def test_a_held_pr_on_a_proven_base_costs_few_calls_and_merges_once_its_hold_clears(self):
        self.hub.proven = True
        self.hub.base["ci"] = "PENDING"
        self.pr(threads=1)
        self.settle()
        first = self.said()
        calls = self.tick()
        self.assertLessEqual(len(calls), FEW, calls)
        self.assertEqual((self.said(), self.hub.merged), (first, []))
        self.pushed()
        self.tick()
        self.assertEqual(self.hub.merged, [URL])

    def test_a_saved_no_of_the_proof_costs_time_alone_and_the_merge_reads_it_afresh(self):
        proofs = lambda calls: sum("associatedPullRequests" in call[-1] for call in calls)
        self.hub.base["ci"] = "PENDING"
        self.settle()
        self.hub.proven = True  # GitHub is late to say so, and the short look shows no change
        self.assertEqual((proofs(self.tick()), self.hub.merged), (0, []))
        self.hub.base["slow"] = "PENDING"
        self.assertEqual((proofs(self.tick()) > 0, self.hub.merged), (True, [URL]))

    def test_a_security_step_passed_by_hand_on_another_pr_costs_a_held_pr_one_call_in_all(self):
        self.pr(checks={"ci": "PENDING"})
        self.settle()
        usual = self.tick()
        self.other("2", pr=TOP, left_as="merged", merged_by="ann", branch="branch-10", pipeline=old_order(to_draft()))
        self.engine.store.note("repo", "2", "overridden", step="security", note="")
        reads = [sum("headRefName,isCrossRepository" in call for call in self.tick()) for _ in range(3)]
        self.assertEqual((reads, len(self.tick())), ([1, 0, 0], len(usual)))
        self.pr(checks={"ci": "SUCCESS"})
        self.tick()
        self.assertEqual(self.hub.merged, [URL])

    def test_a_ready_pr_that_waits_for_a_check_costs_few_calls(self):
        self.engine.store.write(TICK_MERGES, {URL: {"head": "", "ready": "h9"}})
        self.pr(draft=False)
        self.hub.base["ci"] = "FAILURE"
        self.tick()
        self.assertLessEqual(len(self.tick()), FEW)
        self.hub.base["ci"] = "SUCCESS"
        self.tick()
        self.assertEqual(self.hub.merged, [URL])

    def test_one_merge_at_a_time_in_a_repo(self):
        self.engine.store.write(TICK_MERGES, {URL: {"head": "", "ready": "h9"}})
        self.pr(draft=False, checks={"ci": "PENDING"})
        self.next_one()
        self.tick()
        self.assertEqual((self.hub.merged, self.hub.prs["10"]["draft"], self.said(TOP)[2]), ([], True, "another merge in this repo goes first"))
        self.pr(checks={"ci": "SUCCESS"})
        self.tick()
        self.assertEqual(self.hub.merged, [URL])
        self.now += LAG  # the fake base never moves, so wait until the tick takes it as it is: features/merge_by_tick.md
        finish_merges(self.engine, self.cfg())
        self.tick()
        self.assertEqual(self.hub.merged, [URL, TOP])

    def for_good(self):
        return {
            "it was put back to draft": lambda: self.pr(events=[{"event": "convert_to_draft"}]),
            "it is from Dependabot": lambda: self.pr(author="app/dependabot"),
            "it has left draft with no mark from the tick, so it is left to the Principal": lambda: self.pr(draft=False),
        }

    def test_a_pr_left_for_good_costs_no_call_and_keeps_all_it_said(self):
        for why in self.for_good():
            with self.subTest(why):
                self.doCleanups()
                self.setUp()
                self.for_good()[why]()
                self.engine.store.note("repo", "reply-9", "pushed", commit="h9")  # a head that is due a review
                self.tick()
                first = self.said()
                self.assertEqual(first, ({"kind": "leave", "why": why}, "S-low", why))
                for _ in range(2):
                    self.assertEqual((self.tick(reviews=True), self.said()), ([], first))
                self.pr(head="h9b", events=[], draft=True, author="me")
                self.assertEqual((self.tick(reviews=True), self.said()), ([], first))
                self.assertEqual((self.hub.merged, self.tools.notes), ([], []))

    def test_the_first_review_the_cell_asks_for_still_starts_on_one_left_for_good(self):
        self.engine.store.write(TICK_MERGE_LEFT, {URL: {"why": "it was put back to draft", "held": ""}})
        self.change(wants_review=True)
        with mock.patch("workshop.tick.begin_independent") as begin:
            self.tick(reviews=True)
        self.assertEqual([(call.args[2].pr, call.args[3]) for call in begin.call_args_list], [(URL, "h9")])

    def test_the_next_pr_in_line_merges_past_one_left_for_good(self):
        self.pr(events=[{"event": "convert_to_draft"}])
        self.tick()
        self.next_one()
        self.tick()
        self.assertEqual((self.hub.merged, self.said()[0]["kind"]), ([TOP], "leave"))

    def test_one_left_for_good_ends_the_look_at_its_stack(self):
        self.next_one()
        self.hub.stack = [9, 10]
        self.pr(events=[{"event": "convert_to_draft"}])
        self.tick()
        first = self.said(), self.said(TOP)
        self.assertEqual(first[1][0], {"kind": "leave", "why": "#9 holds its stack: it was put back to draft"})
        self.assertLessEqual(len(self.tick()), 3)
        self.assertEqual((self.said(), self.said(TOP)), first)

    def test_a_cancel_and_a_saved_merge_still_come_first(self):
        self.engine.store.write(TICK_MERGE_LEFT, {URL: {"why": "it was put back to draft", "held": "it was put back to draft"}})
        self.engine.store.write(CANCELLED, {URL: "you cancelled it"})
        self.tick()
        self.assertEqual(self.said()[0], {"kind": "held", "why": "you cancelled it"})
        self.engine.store.write(CANCELLED, {})
        self.engine.store.write(MERGING, {URL: {}})
        self.tick()
        self.assertEqual(self.said()[::2], (None, None))

    def test_a_failed_read_is_remembered_nowhere(self):
        for refused in ("offline", "timeline", "/compare/", "/rules/"):
            with self.subTest(refused):
                self.doCleanups()
                self.setUp()
                self.hub.offline, self.hub.refused = refused == "offline", refused
                self.tick()
                self.assertEqual((self.engine.store.read(TICK_MERGE_LEFT), self.engine.store.read(TICK_MERGE_READS), self.hub.merged), ({}, {}, []))
                self.hub.offline, self.hub.refused = False, ""
                self.tick()
                self.assertEqual(self.hub.merged, [URL])

    def test_a_look_that_fails_or_is_damaged_costs_only_calls(self):
        self.pr(checks={"ci": "PENDING"})
        self.hub.refused = "pr: resource"
        self.tick()
        self.assertEqual((self.said()[0]["why"], self.engine.store.read(TICK_MERGE_READS)), ("its checks haven't passed", {}))
        self.hub.refused = ""
        self.tick()
        first, saved = self.said(), self.engine.store.read(TICK_MERGE_READS)
        self.engine.store.write(TICK_MERGE_READS, {URL: {"look": saved[URL]["look"], "answers": {key: None for key in saved[URL]["answers"]}}})
        self.tick()
        self.assertEqual((self.said(), self.engine.store.read(TICK_MERGE_READS)), (first, saved))

    def waits_for(self):
        """What a merge with no override waits for, on one look of a new tick, and the requests that look made."""
        self.engine.looks.clear()
        self.hub.calls.clear()
        return settled(self.engine, self.run_, lambda: not_ready(self.engine, URL, False)), len(self.hub.calls)

    def test_a_review_asked_for_after_the_answers_were_saved_is_seen_on_the_next_tick(self):
        asks = [{"type": "pull_request", "parameters": {"required_approving_review_count": 0, "require_code_owner_review": True}}]
        for start in (lambda: self.hub.rulesets.extend(asks), lambda: self.pr(decision="REVIEW_REQUIRED")):
            self.doCleanups()
            self.setUp()
            self.hub.classic = True
            self.assertEqual(self.waits_for()[0], "")
            why, calls = self.waits_for()
            self.assertEqual(why, "")
            self.assertLessEqual(calls, FEW)
            start()
            self.assertEqual(self.waits_for()[0], f"{URL} isn't approved")

    def test_answers_saved_under_the_old_read_lead_to_a_fresh_one(self):
        self.hub.classic = True
        self.waits_for()
        path, saved = self.engine.store.root / TICK_MERGE_READS, self.engine.store.read(TICK_MERGE_READS)
        self.assertIn("rulesets_ask_review", path.read_text())
        path.write_text(path.read_text().replace("rulesets_ask_review", "review_asked"))
        self.assertEqual((self.waits_for()[0], self.engine.store.read(TICK_MERGE_READS)), ("", saved))

    def test_a_changed_saved_answer_merges_nothing(self):
        self.pr(checks={"ci": "PENDING"})
        self.tick()
        path = self.engine.store.root / TICK_MERGE_READS
        path.write_text(path.read_text().replace("PENDING", "SUCCESS"))
        self.tick()
        self.assertEqual((self.hub.merged, self.hub.prs["9"]["draft"], self.said()[0]["why"]), ([], True, "its checks haven't passed"))

    def answers_that_merge(self):
        """What the look would save if GitHub had no hold at the same commits, or nothing where the hold isn't one of GitHub's."""
        found, hub = {}, (self.hub.prs, self.hub.base, self.hub.issues)
        self.hub.prs = copy.deepcopy(self.hub.prs)
        self.pr(checks=dict.fromkeys(self.hub.required, "SUCCESS"), threads=0, changes=False, files=["a.py"], mergeable="MERGEABLE", body="")
        self.hub.base, self.hub.issues = dict.fromkeys(self.hub.required, "SUCCESS"), {"1": {**self.hub.issues["1"], "body": "Do it."}}

        def acting(engine):
            found.update(answers=engine.tools.answers, rules=engine.tools.rules, work_item=engine.tools.work_item)
            raise ToolError("stopped before it acts")

        with mock.patch("workshop.merge_reads.acting", acting):
            self.tick()
        self.hub.prs, self.hub.base, self.hub.issues = hub
        return found

    def test_the_tick_never_acts_on_saved_answers_that_say_merge(self):
        """Each held PR gets saved answers that would merge it, under a look that still matches."""
        from workshop import merge_reads  # the base has none, and its proof run loads this file

        pick, seen = random.Random(1044), Counter()
        for number in range(60):
            holds, ready = pick.sample(sorted(self.held()), pick.choice([1, 1, 2, 3])), pick.random() < 0.3
            with self.subTest(number, holds=holds, ready=ready):
                self.doCleanups()
                self.setUp()
                for why in holds:
                    self.held()[why][0]()
                if ready:
                    self.engine.store.write(TICK_MERGES, {URL: {"head": "", "ready": self.hub.prs["9"]["head"]}})
                    self.pr(draft=False)
                self.settle()
                saved, marks = self.engine.store.read(TICK_MERGE_READS), self.engine.store.read(TICK_MERGES)
                first = self.said(), list(self.tools.notes), self.hub.prs["9"]["draft"]
                merges = saved and self.answers_that_merge()
                if not merges:
                    seen["held by more than GitHub"] += 1
                    continue
                self.engine.store.write(TICK_MERGE_READS, {URL: {**saved[URL], **merges}})
                began = []
                with mock.patch("workshop.merge_reads.acting", side_effect=lambda engine, real=merge_reads.acting: (began.append(merge_reads.replaying(engine.tools)), real(engine))):
                    self.tick()
                self.assertEqual((self.hub.merged, self.engine.store.read(TICK_MERGES)), ([], marks))
                self.assertEqual((self.said(), self.tools.notes, self.hub.prs["9"]["draft"]), first)
                self.assertEqual(began, [True], "the saved answers led it to act, and the fresh ones did not")
                seen["ready" if ready else "draft"] += 1
        self.assertTrue(seen["ready"] and seen["draft"] > 9, seen)

    def test_a_look_on_saved_answers_keeps_what_the_tick_noted_of_the_pr(self):
        """Each mark in `landing.json`, met by a saved look and by a full one: the state, the notices and the merges are the same."""
        entries = {"a fault": {"head": "", "fault": -1}, "a call with no clear answer": {"head": "", "asked": "h9"}, "a wait": {"head": "", "ready": "h9", "on": "h9", "since": -1}}
        for why, entry in ((why, entry) for why in ("second check", "an open decision") for entry in entries):
            worlds = []
            for saves in (True, False):
                self.doCleanups()
                self.setUp()
                self.now, start = 1e9, 1e9
                if not saves:
                    self.tools.tick_merge_look = lambda url, item="": None
                hold, clear = self.held()[why]
                self.pr(draft=entry == "a fault")
                self.engine.store.write(TICK_MERGES, {URL: {"head": "", "ready": "h9"}} if entry != "a fault" else {})
                hold()
                self.tick()
                self.assertEqual(bool(self.engine.store.read(TICK_MERGE_READS)), saves)
                self.engine.store.write(TICK_MERGES, {URL: {key: start if value == -1 else value for key, value in entries[entry].items()}})
                self.tools.mark_ready = mock.Mock(side_effect=ToolError("gh pr failed: HTTP 502: Bad Gateway"))
                told = []
                for at in range(3):
                    self.now += CI_MINUTES * 30
                    if at:
                        clear()
                    self.tick()
                    told.append((self.engine.store.read(TICK_MERGES), self.engine.store.read(DROPPED), self.said(), list(self.tools.notes), list(self.hub.merged)))
                worlds.append(told)
            with self.subTest(why, entry=entry):
                self.assertEqual(*worlds)

    def test_no_review_starts_on_saved_answers(self):
        self.change(pushed="h0")
        self.engine.store.note("repo", "reply-9", "pushed", commit="h9")
        self.pr(threads=1)
        with mock.patch("workshop.tick.begin_independent") as begin:
            self.tick(reviews=True)
            saved = self.engine.store.read(TICK_MERGE_READS)
            threads = json.dumps(["open_threads", URL])
            self.assertEqual(saved[URL]["answers"][threads], 1)
            saved[URL]["answers"] |= {threads: 0, json.dumps(["timeline", URL]): []}
            self.engine.store.write(TICK_MERGE_READS, saved)
            self.tick(reviews=True)
        self.assertEqual((begin.call_count, self.said()[0]["why"]), (0, "it has an open thread"))

    def test_a_review_of_a_pushed_head_that_the_limit_refused_starts_on_the_next_tick(self):
        self.change(pushed="h0", reviewed_by="rev-9", review_head="h0")
        self.engine.store.note("repo", "reply-9", "pushed", commit="h9")
        source = mock.Mock()
        source.return_value.details.side_effect = Limited("used up")
        marks = lambda: (lambda run: (run.reviewed_by, run.review_head, run.of_reply))(self.engine.store.load("repo", "1"))
        with mock.patch("workshop.launch.repo_of", return_value=("repo", "9")), mock.patch("workshop.launch.IndependentSource", source), mock.patch("workshop.launch.tag_cell", return_value=""):
            for _ in range(2):  # the merge step runs between, and must not take the head as tried
                self.tick(reviews=True)
                self.assertEqual(marks(), ("rev-9", "h0", False))
        self.assertEqual((source.return_value.details.call_count, self.tools.notes), (2, []))
        with mock.patch("workshop.tick.begin_independent") as begin:
            self.tick(reviews=True)
        self.assertEqual(begin.call_args.args[3], "h9")

    def test_a_head_that_waits_for_a_review_costs_few_calls_with_the_look_for_that_review(self):
        self.change(pushed="h0")
        self.engine.store.note("repo", "reply-9", "pushed", commit="h9")
        self.hub.prs["9"]["threads"] = 1
        with mock.patch("workshop.tick.begin_independent") as begin:
            self.tick(reviews=True)
            for _ in range(2):
                calls = self.tick(reviews=True)
                self.assertLessEqual(len(calls), FEW, calls)
            self.assertEqual((begin.call_count, self.said()[0]), (0, {"kind": "leave", "why": "it has an open thread"}))
            self.pr(threads=0)
            self.tick(reviews=True)
            self.assertEqual(begin.call_count, 1)

    def test_a_look_with_more_checks_than_one_page_is_never_used(self):
        full = {"contexts": {"pageInfo": {"hasNextPage": True}, "nodes": []}}
        for where in ("the PR", "the base"):
            found = self.hub.look("9", "")
            (found["pr"]["commits"]["nodes"][0]["commit"] if where == "the PR" else found["pr"]["baseRef"]["target"])["statusCheckRollup"] = full
            with self.subTest(where), mock.patch.object(self.hub, "graphql", return_value=found):
                self.assertIsNone(self.tools.tick_merge_look(URL))

    def test_the_look_asks_for_each_fact_a_rule_reads(self):
        with mock.patch.object(self.hub, "graphql", return_value=self.hub.look("9", "")) as asked:
            self.tools.tick_merge_look(URL, "https://github.com/o/r/issues/1")
        for field in ("state", "isDraft", "mergeable", "headRefOid", "reviewDecision", "baseRefName", "body", "author", "reviews", "reviewThreads", "CONVERT_TO_DRAFT_EVENT", "baseRef", "statusCheckRollup", "comments"):
            self.assertRegex(asked.call_args[0][0][-1], rf"\b{field}\b")

    def test_any_run_of_changes_reads_the_same_with_saved_answers_as_without(self):
        """The old way reads all afresh each tick. The new way must say and do the same, and a second tick must change nothing."""
        pick, seen = random.Random(1044), Counter()
        for number in range(40):
            plan = []
            for _ in range(5):
                plan.append([pick.choice(sorted(self.held())), pick.random() < 0.5])
            good = pick.choice([*self.for_good(), "", "", ""])
            worlds = []
            for saves in (True, False):
                self.doCleanups()
                self.setUp()
                if not saves:
                    self.tools.tick_merge_look = lambda url, item="": None
                self.next_one()
                self.pr(checks={"ci": "PENDING"})
                told = []
                for at, (why, clears) in enumerate(plan):
                    self.held()[why][clears]()
                    if at == 2 and good:
                        self.for_good()[good]()
                    self.settle()
                    once = [self.said(), self.said(TOP), list(self.hub.merged), list(self.tools.notes)]
                    told.append(once)
                    if self.hub.merged:
                        break  # what follows a merge is another PR's turn
                    calls = self.tick()
                    self.assertEqual([self.said(), self.said(TOP), self.hub.merged, self.tools.notes], once, (number, plan[: at + 1]))
                    seen["quiet" if len(calls) <= 2 * FEW else "full"] += saves
                worlds.append(told)
            with self.subTest(number, plan=plan, good=good):
                self.assertEqual(*worlds)
            seen["merged" if worlds[0][-1][2] else "held"] += 1
        self.assertEqual(seen["full"], 0)
        self.assertTrue(seen["quiet"] and seen["merged"] and seen["held"], seen)


for name in [name for name in dir(test_merge_by_tick.Lands) if name.startswith("test_")]:
    setattr(Calls, name, None)  # its tests run in test_merge_by_tick.py


if __name__ == "__main__":
    unittest.main()

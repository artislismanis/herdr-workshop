"""A merged blocker holds nothing back: through the real sources, the saved backlog and the tick, with a stand-in for GitHub and Jira."""

import isolation  # noqa: F401
import contextlib
import io
import json
import os
import random
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cli_patch import cli_patch_multiple
from fakes import FakeThrottle, FakeTools
from workshop import backlog, blocking, tick
from workshop.engine import Engine
from workshop.etags import cut
from workshop.features import question_guard, queue_order, status
from workshop.launch import stack_on
from workshop.pipeline import state_root
from workshop.shell import ToolError
from workshop.sources import GITHUB_HISTORY, GITHUB_LINKS, GitHubSource, JiraSource, make_source
from workshop.store import ENDINGS, SNAPSHOT, Run, Store

AT = "2026-10-01T10:00:00Z"
ME = {"login": "me", "__typename": "User"}
STEPS = [{"id": "build", "kind": "agent"}, {"id": "release", "kind": "gate"}]


class GitHub:
    """Issues and their "blocked by" links. A blocker is a number here, or `owner/name#5` in another repo."""

    def __init__(self):
        self.issues, self.asked, self.links_fail = {}, [], False

    def add(self, number, *blocked, title="", labels=("ai",), state="OPEN"):
        self.issues[number] = {"title": title or f"Title {number}", "labels": [*labels, "size-s", "risk-low"], "blocked": list(blocked), "state": state}

    def node(self, blocker):
        where, _, number = str(blocker).rpartition("#")
        other = self.issues.get(int(number), {}) if not where else {}
        return {"number": int(number), "title": other.get("title", f"Title {number}"), "state": other.get("state", "OPEN"), "repository": {"nameWithOwner": where or "o/r"}}

    def run_json(self, *args, cwd=None):
        if args[1:3] == ("issue", "view"):
            return {"body": ""}
        query = next(a for a in args if a.startswith("query="))[6:]
        self.asked.append(query)
        if query == GITHUB_LINKS:
            if self.links_fail:
                raise ToolError("gh api failed: offline")
            listed = sorted((n for n, i in self.issues.items() if i["state"] == "OPEN"), reverse=True)
            at = int(next((a[6:] for a in args if a.startswith("after=")), 0))
            nodes = [{"number": n, "blockedBy": {"nodes": [self.node(b) for b in self.issues[n]["blocked"]]}} for n in listed[at:at + 100]]
            return {"data": {"repository": {"nameWithOwner": "o/r", "issues": {"pageInfo": {"hasNextPage": at + 100 < len(listed), "endCursor": str(at + 100)}, "nodes": nodes}}}}
        assert query == GITHUB_HISTORY
        issue = self.issues[int(next(a for a in args if a.startswith("number="))[7:])]
        return {"data": {"repository": {"nameWithOwner": "o/r", "issue": {
            "state": issue["state"], "createdAt": AT, "lastEditedAt": None, "author": ME, "editor": None,
            "labels": {"nodes": [{"name": name} for name in issue["labels"]]}, "blockedBy": {"nodes": [self.node(b) for b in issue["blocked"]]},
            "comments": {"nodes": []}, "timelineItems": {"nodes": []}}}}}

    def read(self, path, shape, cwd=None, *, stored=False):
        if path == "user":
            return {"login": "me"}

        def one(number):
            issue = self.issues[number]
            return {"number": number, "title": issue["title"], "html_url": f"u/{number}", "state": issue["state"].lower(), "labels": [{"name": name} for name in issue["labels"]]}

        if "issues?" not in path:
            return cut(one(int(path.rsplit("/", 1)[1])), shape)
        wanted = path.partition("&labels=")[2]
        listed = [one(n) for n, i in sorted(self.issues.items()) if i["state"] == "OPEN" and (not wanted or wanted in i["labels"])]
        return cut(listed if "page=1" in path else [], shape)


class World(unittest.TestCase):
    """One repo on a stand-in GitHub, with a state folder of its own."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.github = GitHub()
        for patch in (mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(self.root / "xdg")}), mock.patch("workshop.sources.run_json", self.github.run_json),
                      mock.patch("workshop.etags.read", self.github.read), mock.patch("workshop.backlog.fetch", lambda *a: [])):
            patch.start()
            self.addCleanup(patch.stop)
        self.store = Store(state_root())
        self.engine = Engine(FakeTools(self.root), self.store, lambda run: mock.Mock(), FakeThrottle())
        self.table = {"path": str(self.root), "source": "github"}
        self.cfg = {"repos": {"r": self.table}, "max_active": 99}
        self.begun, self.skipped = [], {}

    def run_of(self, key, steps=STEPS, step=0, repo="r", **fields):
        run = Run(repo, str(key), str(self.root), "main", {"name": "delivery", "steps": steps}, step=step, **fields)
        self.store.save(run)
        return run

    def look(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            backlog.poll(self.cfg, self.store)
        return out.getvalue()

    def tick(self):
        """The keys one start_ready would start."""
        self.begun = []

        def begin(_engine, _cfg, name, key, below=None, floor=""):
            self.begun.append(key if below is None else f"{key} on {below.key}")
            return Run(name, key, str(self.root), "main", {"name": "delivery", "steps": []})

        with cli_patch_multiple(begin=mock.Mock(side_effect=begin), running=mock.Mock(return_value=[])), mock.patch("workshop.tick.work_item_pipeline"), \
                mock.patch("workshop.tick.save_skipped", self.save), contextlib.redirect_stdout(io.StringIO()):
            tick.start_ready(self.engine, self.cfg)
        return self.begun

    def save(self, skipped):
        self.skipped = skipped
        (state_root() / "skipped.json").write_text(json.dumps(skipped), encoding="utf-8")

    def status(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            status.show_status(self.engine, self.cfg, as_json=True)
        return json.loads(out.getvalue())["skipped"]


class Merged(World):
    def setUp(self):
        super().setUp()
        self.github.add(1, labels=("ai-claimed",))
        self.github.add(2, 1)

    def test_it_starts_at_the_first_tick_after_the_run_of_its_blocker_merges(self):
        for fields in ({"step": 1, "stands": "wait", "merged_by": "me"}, {"stands": "wait", "merged_by": "me", "data_wait": "rows|1 of 7"}, {"stands": "finished", "left_as": "merged"}):
            with self.subTest(fields=fields):
                self.run_of(1)
                self.assertEqual((self.tick(), self.skipped), ([], {"r/2": "blocked by #1."}))
                self.run_of(1, **fields)
                self.assertEqual(self.tick(), ["2"])

    def test_a_blocker_with_no_run_holds_until_github_closes_it(self):
        self.assertEqual((self.tick(), self.skipped), ([], {"r/2": "blocked by #1."}))
        self.github.issues[1]["state"] = "CLOSED"
        self.assertEqual(self.tick(), ["2"])

    def test_a_dropped_or_restarted_blocker_holds(self):
        for fields in ({"stands": "finished", "left_as": "dropped", "merged_by": "me"}, {}):  # dropped, then a new run after the merge
            with self.subTest(fields=fields):
                self.run_of(1, **fields)
                self.assertEqual(self.tick(), [])
        self.run_of(1, merged_by="me")
        self.assertEqual(self.tick(), ["2"])

    def test_a_blocker_in_another_repo_with_the_same_number_holds(self):
        self.github.add(2, "o/other#1")
        self.run_of(1, merged_by="me")
        self.assertEqual((self.tick(), self.skipped), ([], {"r/2": "blocked by o/other#1."}))
        self.table["stack"] = True
        self.run_of(1, pr="https://x/pull/1", text_up="https://x/pull/1")
        self.assertEqual(self.tick(), [])

    def test_the_reason_names_only_the_blocker_left_and_it_can_stack_on_that_one(self):
        self.github.add(3, labels=("ai-claimed",))
        self.github.add(2, 1, 3)
        self.run_of(1, merged_by="me")
        self.run_of(3)
        self.assertEqual((self.tick(), self.skipped), ([], {"r/2": "blocked by #3."}))
        self.table["stack"] = True
        self.run_of(3, pr="https://x/pull/3", text_up="https://x/pull/3", stands="finished")
        self.assertEqual(self.tick(), ["2 on 3"])

    def test_the_click_box_gives_the_answer_of_the_tick(self):
        self.assertEqual(question_guard.waits_on(self.cfg, "r", "2"), "#1")
        self.run_of(1, merged_by="me")
        self.assertEqual((question_guard.waits_on(self.cfg, "r", "2"), self.tick()), ("nothing", ["2"]))

    def test_a_link_added_after_the_last_look_still_stops_a_start(self):
        self.github.add(2)
        self.look()
        self.github.add(2, 1)
        self.assertEqual((self.tick(), self.skipped), ([], {"r/2": "blocked by #1."}))
        self.assertEqual(self.status(), {"r/2": "waits for #1 (has not started)"})

    def test_with_every_slot_full_a_merged_blocker_is_no_longer_a_reason(self):
        self.look()
        self.save({"r/2": "blocked by #1."})
        self.run_of(1, stands="wait")
        self.assertEqual(self.status(), {"r/2": "waits for #1 Title 1 (at build)"})
        self.run_of(1, stands="wait", merged_by="me")
        self.assertEqual(self.status(), {})


class LiveRead(World):
    def test_nothing_starts_while_a_blocker_is_open_and_unmerged_whatever_the_saved_links_say(self):
        """A rule that always holds, on made-up links and runs: a start rests on GitHub's answer and the run files."""
        made = random.Random(862)
        for case in range(60):
            with self.subTest(case=case):
                for path in (self.store.root / "runs").glob("*.json"):
                    path.unlink()
                self.github.issues.clear()
                blockers, waiting = range(1, 4), range(4, 8)
                free = set()
                for n in blockers:
                    state = made.choice(["OPEN", "CLOSED"])
                    self.github.add(n, labels=("ai-claimed",), state=state)
                    run = made.choice([None, "building", "merged", "dropped"])
                    if run:
                        self.run_of(n, **{"merged": {"merged_by": "me"}, "dropped": {"stands": "finished", "left_as": "dropped"}}.get(run, {}))
                    if state == "CLOSED" or run == "merged":
                        free.add(n)
                links = {n: made.sample(list(blockers), made.randint(0, 3)) for n in waiting}
                for n, on in links.items():
                    self.github.add(n, *on)
                self.store.write(SNAPSHOT, {"repos": {"r": {"items": [], "links": {str(n): [{"key": str(b), "title": ""}] for n in waiting for b in made.sample(list(blockers), 1)}}}})
                self.assertEqual(sorted(self.tick()), [str(n) for n in waiting if set(links[n]) <= free])
                self.assertEqual(sorted(k for k, why in self.skipped.items() if " at " in why or "(" in why), [])  # no step in a saved reason

    def test_the_one_blocker_left_is_the_one_it_stacks_on(self):
        made = random.Random(5)
        self.table["stack"] = True
        for case in range(30):
            with self.subTest(case=case):
                left = made.randint(1, 4)
                self.github.add(9, *range(1, 5))
                for n in range(1, 5):
                    self.github.add(n, labels=("ai-claimed",))
                    self.run_of(n, **({"pr": "u", "text_up": "u", "stands": "finished"} if n == left else {"merged_by": "me"}))
                reason = make_source("r", self.table, {}).guard("9")
                self.assertEqual((reason, stack_on(self.engine, self.table, "r", reason, "9").key), (f"blocked by #{left}.", str(left)))


class OtherSources(World):
    def test_a_repo_with_several_sources(self):
        self.table.pop("source")
        self.table["sources"] = [{"provider": "github"}, {"provider": "markdown", "intents": str(self.root)}]
        self.github.add(1, labels=("ai-claimed",))
        self.github.add(2, 1)
        self.run_of("gh:1", stands="wait")
        self.look()
        self.assertEqual(self.store.read(SNAPSHOT)["repos"]["r"]["links"], {"gh:2": [{"key": "gh:1", "title": "Title 1"}]})
        self.assertEqual((self.tick(), self.skipped), ([], {"r/gh:2": "blocked by #1."}))
        self.assertEqual(self.status(), {"r/gh:2": "waits for #1 Title 1 (at build)"})
        self.run_of("gh:1", merged_by="me")
        self.assertEqual(self.tick(), ["gh:2"])

    def test_a_repo_on_jira(self):
        link = {"type": {"inward": "is blocked by"}, "inwardIssue": {"key": "DE-1", "fields": {"status": {"name": "In Progress", "statusCategory": {"key": "indeterminate"}}}}}

        def call(source, method, path, body=None):
            if path == "myself":
                return {"accountId": "me", "displayName": "Me"}
            if path.startswith("search/jql"):
                return {"issues": [{"key": "DE-2", "fields": {"summary": "Second", "labels": ["ai", "r", "size-s", "risk-low"], "priority": None}}]}
            if "changelog" in path:
                return {"values": [], "isLast": True}
            return {"fields": {"creator": {"accountId": "me"}, "created": AT, "comment": {"comments": []}, "issuelinks": [link], "labels": ["ai", "r", "size-s", "risk-low"], "attachment": []}}

        self.table.update(source="jira")
        self.cfg["jira"] = {"base_url": "https://x.test", "email": "me@x.test", "token": "t"}
        with mock.patch.object(JiraSource, "_call", call):
            self.look()
            self.assertEqual((self.tick(), self.skipped), ([], {"r/DE-2": "blocked by DE-1."}))
            self.assertEqual(self.status(), {"r/DE-2": "waits for DE-1 (has not started)"})
            self.run_of("DE-1", merged_by="me")
            self.assertEqual((self.tick(), self.status()), (["DE-2"], {}))


class OtherRepos(World):
    """The blocker is in `other`, a second repo of the config, with its own checkout of `o/other`."""

    def setUp(self):
        super().setUp()
        self.github.add(2, "o/other#1")
        self.other(source="github")

    def other(self, **table):
        path = self.root / "other"
        if not path.exists():
            subprocess.run(["git", "init", "-q", str(path)], check=True)
            subprocess.run(["git", "-C", str(path), "remote", "add", "origin", "git@github.com:O/Other.git"], check=True)
        self.cfg["repos"]["other"] = {"path": str(path), "label": "theirs"} | table  # a label no issue has, as the stand-in serves every repo the same ones
        self.save_config()

    def save_config(self):
        """The guard reads the config from its file, as `comment_prefix` does."""
        lines = []
        for name, table in self.cfg["repos"].items():
            lines += [f"[repos.{name}]", *(f"{key} = {json.dumps(value)}" for key, value in table.items() if key != "sources")]
            for entry in table.get("sources", []):
                lines += [f"[[repos.{name}.sources]]", *(f"{key} = {json.dumps(value)}" for key, value in entry.items())]
        file = self.root / "config.toml"
        file.write_text("\n".join(lines), encoding="utf-8")
        patch = mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(file)})
        patch.start()
        self.addCleanup(patch.stop)

    def waits(self):
        return self.status().get("r/2")

    def test_it_starts_once_the_run_in_the_other_repo_merges(self):
        self.look()
        self.assertEqual((self.tick(), self.waits()), ([], "waits for o/other#1 Title 1 (has not started)"))
        self.run_of(1, repo="other")
        self.assertEqual((self.tick(), self.skipped, self.waits()), ([], {"r/2": "blocked by o/other#1."}, "waits for o/other#1 Title 1 (at build)"))
        self.run_of(1, repo="other", merged_by="me")
        self.assertEqual((self.waits(), self.tick()), (None, ["2"]))

    def test_the_same_number_in_a_third_repo_or_from_another_kind_of_source_holds(self):
        self.look()
        self.cfg["repos"]["third"] = {"path": str(self.root), "source": "github", "label": "theirs"}
        self.other(sources=[{"provider": "github"}, {"provider": "command", "prefix": "list", "command": ["/x"]}])
        self.run_of(1, repo="third", merged_by="me")
        self.run_of("list:1", repo="other", merged_by="me")
        self.assertEqual((self.tick(), self.waits()), ([], "waits for o/other#1 Title 1 (has not started)"))
        self.run_of("gh:1", repo="other", merged_by="me")
        self.assertEqual((self.waits(), self.tick()), (None, ["2"]))

    def test_the_blocked_one_can_be_in_a_repo_with_several_sources(self):
        self.table.pop("source")
        self.table["sources"] = [{"provider": "github"}, {"provider": "markdown", "intents": str(self.root)}]
        self.save_config()
        self.look()
        self.run_of(1, repo="other")
        self.assertEqual((self.tick(), self.status()), ([], {"r/gh:2": "waits for o/other#1 Title 1 (at build)"}))
        self.run_of(1, repo="other", merged_by="me")
        self.assertEqual((self.status(), self.tick()), ({}, ["gh:2"]))

    def test_a_number_is_never_looked_up_in_a_repo_on_jira(self):
        self.github.add(1, labels=("ai-claimed",))
        self.github.add(2, 1)
        self.cfg["jira"] = {"base_url": "https://x.test", "email": "me@x.test", "token": "t"}
        for key, table in (("1", {"source": "jira"}), ("jira:1", {"sources": [{"provider": "jira"}, {"provider": "github"}]})):
            self.other(**table)
            with self.subTest(key=key), mock.patch.object(JiraSource, "_call", lambda *_: {"accountId": "me", "displayName": "Me", "issues": []}):
                self.run_of(1, stands="finished", left_as="dropped")
                self.run_of(key, repo="other", merged_by="me")
                self.look()
                self.assertEqual((self.tick(), self.waits()), ([], "waits for #1 Title 1 (dropped)"))

    def test_every_mix_of_runs_of_a_jira_blocker_in_two_repos(self):
        ended = ("dropped", *(word for word in ENDINGS if word != "merged"))
        runs = {"no run": None, "at work": {}, "merged": {"merged_by": "me"}} | {word: {"stands": "finished", "left_as": word} for word in ended}
        waits = {  # a row for its run in `r`, a column for its run in `other` in the order of `runs`, "" where it is free
            "no run": ("has not started", "at build", "", *ended),
            "at work": ("at build", "at build", "at build", *("at build" for _ in ended)),
            "merged": ("", "at build", "", *("" for _ in ended)),
        } | {word: (word, "at build", "", *(word for _ in ended)) for word in ended}
        link = {"type": {"inward": "is blocked by"}, "inwardIssue": {"key": "DE-1", "fields": {"status": {"name": "In Progress", "statusCategory": {"key": "indeterminate"}}}}}

        def call(source, method, path, body=None):
            if path == "myself":
                return {"accountId": "me", "displayName": "Me"}
            if path.startswith("search/jql"):
                return {"issues": [{"key": "DE-2", "fields": {"summary": "Second", "labels": ["ai", "r", "size-s", "risk-low"], "priority": None}}] if source.repo_name == "r" else []}
            if "changelog" in path:
                return {"values": [], "isLast": True}
            return {"fields": {"creator": {"accountId": "me"}, "created": AT, "comment": {"comments": []}, "issuelinks": [link], "labels": ["ai", "r", "size-s", "risk-low"], "attachment": []}}

        self.table.update(source="jira")
        self.cfg["jira"] = {"base_url": "https://x.test", "email": "me@x.test", "token": "t"}
        for key, table in (("DE-1", {"source": "jira"}), ("jira:DE-1", {"sources": [{"provider": "jira"}, {"provider": "github"}]})):
            self.other(**table)
            with mock.patch.object(JiraSource, "_call", call):
                self.look()
                for here, row in waits.items():
                    for there, wait in zip(runs, row, strict=True):
                        with self.subTest(key=key, here=here, there=there):
                            for repo, one, state in (("r", "DE-1", here), ("other", key, there)):
                                self.store.path(repo, one).unlink(missing_ok=True)
                                if runs[state] is not None:
                                    self.run_of(one, repo=repo, **runs[state])
                            told = {"r/DE-2": f"waits for DE-1 ({wait})"} if wait else {}
                            self.assertEqual((self.tick(), self.status()), ([] if wait else ["DE-2"], told))


class Links(World):
    def test_one_call_reads_a_hundred_open_work_items(self):
        for n in range(1, 151):
            self.github.add(n, *([1] if n > 1 else []))
        found = GitHubSource(self.root, "ai").links()
        self.assertEqual((len(found), self.github.asked), (149, [GITHUB_LINKS] * 2))

    def test_a_failed_read_keeps_the_last_links_and_work_items_still_start(self):
        self.github.add(1)
        self.github.add(2, 1)
        self.look()
        self.github.links_fail = True
        self.github.add(3)
        self.assertIn("the last ones stand: gh api failed: offline", self.look())
        saved = self.store.read(SNAPSHOT)["repos"]["r"]
        self.assertEqual((saved["error"], [i["key"] for i in saved["items"]], list(saved["links"])), ("", ["1", "2", "3"], ["2"]))
        self.assertEqual(self.tick(), ["1", "3"])

    def test_a_saved_backlog_with_no_links_reads_as_none(self):
        items = [{"key": key, "title": key, "column": "queued"} for key in ("1", "2")]
        queue = blocking.Queue({"repos": {"r": {"items": items}}})
        self.assertEqual((queue.order(["r/2", "r/1"]), queue.reasons({})), (["r/2", "r/1"], {}))


class Chain(unittest.TestCase):
    def queue(self, links, merged=(), priority=(), items=9, stacks=lambda *_: False):
        saved = {"items": [{"key": str(n), "title": f"T{n}", "column": "queued"} | ({"priority": True} if n in priority else {}) for n in range(1, items + 1)],
                 "links": {str(n): [{"key": str(b), "title": f"T{b}"} for b in on] for n, on in links.items()}}
        runs = {str(n): Run("r", str(n), "/x", "main", {"steps": STEPS}, merged_by="me") for n in merged}
        return blocking.Queue({"repos": {"r": saved}}, lambda repo, key: runs.get(key), stacks)

    def order(self, numbers, links, **more):
        return [int(one[2:]) for one in self.queue(links, **more).order([f"r/{n}" for n in numbers])]

    def test_what_unblocks_the_most_through_its_chain_starts_first(self):
        self.assertEqual(self.order([1, 2, 3, 4], {3: [2], 4: [3]}), [2, 1, 3, 4])

    def test_a_diamond_counts_once_and_a_merged_one_not_at_all(self):
        diamond = {3: [2], 4: [2], 5: [3, 4], 7: [6], 8: [7], 9: [8]}  # 2 unblocks three, and 6 unblocks three
        self.assertEqual(self.order([6, 2], diamond), [6, 2])
        self.assertEqual(self.order([2, 6], diamond), [2, 6])
        self.assertEqual(self.order([6, 2], diamond, merged=[9]), [2, 6])

    def test_priority_goes_first_and_the_count_orders_each_side(self):
        self.assertEqual(self.order([1, 2, 3, 4], {5: [2], 6: [4]}, priority=[3, 4]), [4, 3, 2, 1])

    def test_work_items_that_block_each_other_say_so(self):
        for links, ring in (({1: [2], 2: [1]}, "#1 and #2"), ({1: [2], 2: [3], 3: [1]}, "#1, #2 and #3")):
            with self.subTest(ring=ring):
                queue = self.queue(links)
                for n in links:
                    self.assertIn(f"{ring} block each other. Waits for #", queue.wait(f"r/{n}"))

    def test_any_links_end_and_what_is_free_comes_first(self):
        made = random.Random(3)
        for case in range(100):
            with self.subTest(case=case):
                links = {n: made.sample(range(1, 10), made.randint(1, 3)) for n in made.sample(range(1, 10), made.randint(0, 9))}
                merged = made.sample(range(1, 10), made.randint(0, 3))
                queue = self.queue(links, merged=merged)
                order = self.order(range(1, 10), links, merged=merged)
                waits = [bool(queue.wait(f"r/{n}")) for n in order]
                self.assertEqual((sorted(order), waits), (list(range(1, 10)), sorted(waits)))
                self.assertEqual(waits, [any(b not in merged for b in links.get(n, [])) for n in order])


class Command(World):
    def test_it_lists_the_queue_in_order_with_what_each_waits_for(self):
        self.github.add(1, title="One")
        self.github.add(2, 3, title="Two\x1b[31m\nred")
        self.github.add(3, title="Three")
        self.look()
        for as_json in (False, True):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                queue_order.command(self.engine, self.cfg, ["up-next", "--json"] if as_json else ["up-next"], None)
            if as_json:
                self.assertEqual([(one["work_item"], one["waits"]) for one in json.loads(out.getvalue())["queue"]], [("r/3", ""), ("r/1", ""), ("r/2", "waits for #3 Three (has not started)")])
            else:
                self.assertEqual(out.getvalue(), "  1  r/3  Three\n  2  r/1  One\n  3  r/2  Two [31m red\n     waits for #3 Three (has not started)\n")


if __name__ == "__main__":
    unittest.main()

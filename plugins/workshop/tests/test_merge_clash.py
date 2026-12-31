"""The tick tries a merge of each pair of green PRs: features/merge_clash.md."""

import isolation  # noqa: F401
import contextlib
import copy
import io
import json
import random
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_merge_by_tick
from fakes import Case
from workshop import __main__ as cli, open_prs, tick
from workshop.engine_base import TICK_MERGES, MERGES, MERGING
from workshop.features import asks, merge_clash, question_guard
from workshop.prs import MINE
from workshop.shell import Offline, ToolError
from workshop.tools import NoCommit, Tools

ODD = ("plain.md", "with space.md", 'a "quoted" one.md', "it's.md", "two\nlines.md", "tab\there.md", "a é.txt", "日本.md", "Ελληνικά.md", "-dash.md")
PASSED, FAILED, RUNNING = ([{"name": "ci", "state": state, "link": ""}] for state in ("SUCCESS", "FAILURE", "IN_PROGRESS"))
MISSING = "1" * 40


def url(number):
    return f"https://github.com/o/r/pull/{number}"


def git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class Clones:
    """An origin and a clone of it, with a head for each PR in the origin."""

    def __init__(self, root):
        self.origin, self.clone, self.author = root / "origin.git", root / "clone", root / "author"
        git(root, "init", "-q", "--bare", "-b", "main", str(self.origin))
        git(root, "clone", "-q", str(self.origin), str(self.author))
        (self.author / "base.md").write_text("base\n", encoding="utf-8")
        git(self.author, "add", "-A")
        git(self.author, "commit", "-qm", "base")
        git(self.author, "push", "-q", "origin", "HEAD:main")
        git(root, "clone", "-q", str(self.origin), str(self.clone))

    def head(self, number, files):
        """A commit on top of main that writes these files, pushed as the head of the PR alone."""
        git(self.author, "checkout", "-q", "--detach", "origin/main")
        for name, text in files.items():
            (self.author / name).write_text(text, encoding="utf-8")
        git(self.author, "add", "-A")
        git(self.author, "commit", "-qm", f"pr {number}")
        git(self.author, "push", "-qf", "origin", f"HEAD:refs/pull/{number}/head")
        return git(self.author, "rev-parse", "HEAD")

    def state(self):
        """Every ref, the index and the worktree of the clone."""
        return (git(self.clone, "for-each-ref"), git(self.clone, "symbolic-ref", "HEAD"), (self.clone / ".git" / "index").read_bytes(), (self.clone / ".git" / "FETCH_HEAD").exists(),
                sorted((str(p.relative_to(self.clone)), p.read_bytes()) for p in self.clone.rglob("*") if p.is_file() and ".git" not in p.parts))


class Git(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.git = Clones(Path(tmp.name))
        self.tools = Tools()

    def fetch(self, *numbers):
        for number in numbers:
            self.tools.fetch_pr_head(self.git.clone, url(number))

    def test_a_clash_names_its_files_and_a_clean_pair_names_none(self):
        a, b, c = self.git.head(1, {"log.md": "a\n"}), self.git.head(2, {"log.md": "b\n"}), self.git.head(3, {"other.md": "c\n"})
        self.fetch(1, 2, 3)
        self.assertEqual(self.tools.clashing_pair(self.git.clone, a, b), ["log.md"])
        self.assertEqual(self.tools.clashing_pair(self.git.clone, b, a), ["log.md"])
        self.assertEqual(self.tools.clashing_pair(self.git.clone, a, c), [])

    def test_odd_file_names_come_out_as_they_are(self):
        a, b = (self.git.head(n, {name: f"{n}\n" for name in ODD}) for n in (1, 2))
        self.fetch(1, 2)
        self.assertEqual(sorted(self.tools.clashing_pair(self.git.clone, a, b)), sorted(ODD))

    def test_a_head_git_cannot_read_raises_and_never_reads_as_clean(self):
        a = self.git.head(1, {"log.md": "a\n"})
        self.fetch(1)
        git(self.git.author, "checkout", "-q", "--orphan", "alone")
        git(self.git.author, "commit", "-qm", "no shared history")
        git(self.git.author, "push", "-q", "origin", "HEAD:refs/pull/2/head")
        alone = git(self.git.author, "rev-parse", "HEAD")
        self.fetch(2)
        for other in (MISSING, alone, "not a commit"):
            for pair in ((a, other), (other, a)):
                with self.subTest(pair=pair), self.assertRaises(ToolError) as raised:
                    self.tools.clashing_pair(self.git.clone, *pair)
                self.assertEqual(getattr(raised.exception, "commits", []), [] if other == alone else [other])

    def test_a_fetch_and_a_trial_merge_change_no_ref_index_or_worktree(self):
        git(self.git.clone, "config", "--add", "remote.origin.fetch", "+refs/pull/*/head:refs/remotes/origin/pr/*")
        a, b = self.git.head(1, {"base.md": "a\n"}), self.git.head(2, {"base.md": "b\n"})
        (self.git.clone / "base.md").write_text("my own edit\n", encoding="utf-8")
        before = self.git.state()
        self.fetch(1, 2)
        self.assertEqual(self.tools.clashing_pair(self.git.clone, a, b), ["base.md"])
        self.assertEqual(self.git.state(), before)

    def test_a_fetch_has_a_time_limit_and_asks_for_no_login(self):
        with mock.patch("workshop.tools.run") as run:
            self.tools.fetch_pr_head(self.git.clone, url(7))
        argv, how = run.call_args.args, run.call_args.kwargs
        self.assertEqual(argv[-1], "refs/pull/7/head")
        self.assertGreater(how["timeout"], 0)
        self.assertEqual((how["env"]["GIT_TERMINAL_PROMPT"], how["env"]["GCM_INTERACTIVE"]), ("0", "never"))


class World(Case):
    """Finished runs of one repo with an open PR each, and a GitHub that says what each test sets."""

    def setUp(self):
        super().setUp()
        self.made = self.to_verify()
        self.made.pr = ""  # GitHub here knows the PRs a test makes alone
        self.engine.save(self.made)
        self.health, self.bases, self.stacks, self.clashes, self.tried = {}, {}, {}, {}, []
        self.tools.health = lambda pr, fresh=False: self.health[pr]
        self.tools.pr_state = lambda pr, fresh=False: {"state": self.health[pr]["state"], "isDraft": True, "baseRefName": self.bases.get(pr, "main"), "headRefOid": self.health[pr]["head"], "reviewDecision": ""}
        self.tools.open_stack = lambda pr: self.stacks.get(pr, [])
        self.tools.stack_base = lambda pr: "main"
        self.tools.clashing_pair = self.trial
        patch = mock.patch.object(merge_clash, "shared", return_value={})
        self.shared = patch.start()
        self.addCleanup(patch.stop)

    def trial(self, repo, ours, theirs):
        self.tried.append((ours, theirs))
        found = self.clashes.get(frozenset((ours, theirs)), [])
        if isinstance(found, Exception):
            raise found
        return found

    def cfg(self):
        return {"repos": {"repo": {"path": str(self.root)}}}

    def pr(self, number, checks=PASSED, mergeable="MERGEABLE", head="", **fields):
        run = copy.deepcopy(self.made)
        run.key, run.pr, run.stands, run.worktree = f"DE-{number + 100}", url(number), "finished", ""
        for name, value in fields.items():
            setattr(run, name, value)
        self.engine.save(run)
        self.health[url(number)] = {"state": "OPEN", "draft": True, "mergeable": mergeable, "head": head or f"h{number}", "checks": checks}
        return run

    def clash(self, a, b, files=("docs/log.md",)):
        self.clashes[frozenset((self.health[url(a)]["head"], self.health[url(b)]["head"]))] = list(files)

    def tick(self):
        if found := merge_clash.consult(self.engine, self.cfg()):
            merge_clash.settle(self.engine, json.loads(json.dumps(found)))  # keep the trip through JSON: docs/reference/operator.md, "Saved looks"
        merge_clash.tick_ended(self.engine, self.cfg())

    def current(self):
        return merge_clash.current(self.engine)

    def saved(self):
        return (self.engine.store.root / merge_clash.STATE).read_bytes()

    def failures(self):
        return [e["reason"] for e in self.engine.store.history() if e["type"] == "check_failed" and e["reason"].startswith("merge clash")]

    def needs_you(self, as_json=False):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            cli.show_needs_you(self.engine, self.cfg(), as_json)
        return json.loads(out.getvalue()) if as_json else out.getvalue()


class Pairs(World):
    def test_needs_you_names_both_prs_the_files_and_which_to_merge_first(self):
        for number in (1, 2, 3):
            self.pr(number)
        self.clash(1, 2, ["docs/log.md", "two\nlines.md"])
        self.tick()
        self.assertEqual(len(self.tried), 3)
        self.assertEqual(self.needs_you(as_json=True)["clashes"], [{"prs": [url(1), url(2)], "files": ["docs/log.md", "two\nlines.md"], "merge_first": url(1), "titles": ["", ""]}])
        self.assertIn(f"clash     {url(1)} and {url(2)} clash in docs/log.md, 'two\\nlines.md'. Merge {url(1)} first.", self.needs_you())

    def test_a_second_tick_tries_nothing_and_a_moved_head_is_tried_again(self):
        for number in (1, 2, 3):
            self.pr(number)
        self.clash(1, 2)
        self.tick()
        before, self.tried = self.saved(), []
        with mock.patch.object(self.engine.store, "write", wraps=self.engine.store.write) as write:
            self.tick()
        self.assertEqual((self.tried, self.saved()), ([], before))
        self.assertNotIn(merge_clash.STATE, [call.args[0] for call in write.call_args_list])
        self.health[url(3)]["head"] = "moved"
        self.tick()
        self.assertEqual(sorted(self.tried), [("h1", "moved"), ("h2", "moved")])

    def test_a_red_pr_is_in_no_pair_and_its_result_counts_again_once_green(self):
        self.pr(1)
        self.pr(2)
        self.clash(1, 2)
        self.tick()
        for change in ({"checks": FAILED}, {"checks": RUNNING}, {"mergeable": "CONFLICTING"}, {"checks": []}):
            with self.subTest(change=change):
                self.health[url(2)] |= change
                self.tick()
                self.assertEqual(self.current(), ([], []))
                self.health[url(2)] |= {"checks": PASSED, "mergeable": "MERGEABLE"}
                self.tried = []
                self.tick()
                self.assertEqual((len(self.current()[0]), self.tried), (1, []))

    def test_only_prs_a_finished_run_delivered_are_listed(self):
        self.pr(1)
        for number, fields in enumerate(({"stands": "stop"}, {"held": "usage"}, {"replying": True}), 2):
            self.pr(number, **fields)
            self.clash(1, number)
        self.tick()
        self.assertEqual((self.tried, self.current()), ([], ([], [])))

    def test_a_run_at_work_is_tried_before_it_finishes_and_listed_after(self):
        self.pr(1)
        run = self.pr(2, stands="working")
        self.clash(1, 2)
        with mock.patch.object(self.engine, "advance", lambda run: run):
            self.tick()
        self.assertEqual((len(self.tried), self.current()[0]), (1, []))
        run.stands = "finished"
        self.engine.save(run)
        self.assertEqual(len(self.current()[0]), 1)

    def test_two_layers_of_one_stack_are_left_out(self):
        self.pr(1)
        self.pr(2, below="DE-101")
        self.clash(1, 2)
        self.tick()
        self.assertEqual(self.current(), ([], []))
        self.pr(3)
        self.pr(4)
        self.clash(3, 4)
        self.stacks = {url(3): [url(3), url(4)], url(4): [url(3), url(4)]}
        self.tick()
        self.assertEqual(self.current(), ([], []))

    def test_prs_that_land_on_two_branches_are_left_out(self):
        self.pr(1)
        self.pr(2)
        self.bases[url(2)] = "release"
        self.clash(1, 2)
        self.tick()
        self.assertEqual(self.current(), ([], []))

    def test_a_head_git_lacks_is_fetched_once_then_the_pair_is_untested_and_tried_again(self):
        for number in (1, 2, 3):
            self.pr(number)
        self.clashes[frozenset(("h1", "h2"))] = NoCommit("git cat-file failed: h2", ["h2"])
        self.clashes[frozenset(("h2", "h3"))] = NoCommit("git cat-file failed: h2", ["h2"])
        fetched = []
        self.tools.fetch_pr_head = lambda repo, pr: fetched.append(pr)
        self.tick()
        self.assertEqual(fetched, [url(2)])
        clashes, untested = self.current()
        self.assertEqual((clashes, [one["prs"] for one in untested]), ([], [[url(1), url(2)], [url(2), url(3)]]))
        self.assertIn("git cat-file failed: h2", untested[0]["why"])
        self.assertIn(f"untested  {url(1)} and {url(2)} are untested: git cat-file failed", self.needs_you())
        self.assertEqual(self.needs_you(as_json=True)["untested"], [pair | {"titles": ["", ""]} for pair in untested])
        self.tried = []
        self.tick()
        self.assertIn(("h1", "h2"), self.tried)
        self.assertNotIn(("h1", "h3"), self.tried)
        self.assertEqual(len(self.failures()), 2)

    def test_a_list_of_stacks_that_cannot_be_read_leaves_a_clash_untested(self):
        self.pr(1)
        self.pr(2)
        self.clash(1, 2)
        with mock.patch.object(self.tools, "open_stack", side_effect=ToolError("HTTP 502")):
            self.tick()
        self.assertEqual((self.current()[0], self.current()[1][0]["why"]), ([], "HTTP 502"))
        self.tick()
        self.assertEqual((len(self.current()[0]), self.current()[1]), (1, []))

    def test_one_pr_or_repo_that_fails_leaves_the_rest_and_is_logged_once(self):
        for number in (1, 2, 3):
            self.pr(number)
        self.clash(1, 2)
        good = self.tools.health
        self.tools.health = lambda pr, fresh=False: (_ for _ in ()).throw(ToolError("HTTP 500")) if pr == url(3) else good(pr)
        self.tick()
        self.tick()
        self.assertEqual(len(self.current()[0]), 1)
        self.assertEqual(self.failures(), [f"merge clash: reading {url(3)}: HTTP 500"])

    def test_a_shared_read_that_fails_leaves_each_pr_to_a_read_of_its_own(self):
        for number in (1, 2, 3):
            self.pr(number)
        self.clash(1, 2)
        self.shared.side_effect = ToolError("one repo can't be searched")
        self.tick()
        self.assertEqual((len(self.tried), [one["prs"] for one in self.current()[0]]), (3, [[url(1), url(2)]]))
        self.tick()
        self.assertEqual((len(self.tried), self.failures()), (3, ["merge clash: reading the open PRs: one repo can't be searched"]))

    def test_an_offline_read_of_the_open_prs_keeps_what_is_saved(self):
        self.pr(1)
        self.pr(2)
        self.clash(1, 2)
        self.tick()
        self.shared.side_effect = Offline("offline")
        self.tick()
        self.tick()
        self.assertEqual((len(self.current()[0]), len(self.failures())), (1, 1))

    def test_any_failure_costs_only_the_pairs_that_need_the_read(self):
        good = {name: getattr(self.tools, name) for name in ("health", "pr_state", "open_stack", "clashing_pair")}

        def failing(name, failed, lost):
            return lambda *args, **how: (_ for _ in ()).throw(failed) if lost & set(args) else good[name](*args, **how)

        for failed in (ToolError("HTTP 500"), Offline("offline"), FileNotFoundError("gh"), KeyError("state"), TypeError("no checks"), RuntimeError("odd")):
            for name in ("shared", *good):
                with self.subTest(failed=failed, name=name):
                    (self.engine.store.root / merge_clash.STATE).unlink(missing_ok=True)
                    for number in (1, 2, 3):
                        self.pr(number)
                    for a, b in ((1, 2), (1, 3), (2, 3)):
                        self.clash(a, b)
                    self.shared.side_effect = failed if name == "shared" else None
                    for one, answer in good.items():
                        setattr(self.tools, one, failing(one, failed, {url(3), "h3"}) if one == name else answer)
                    self.tick()
                    clashes, untested = self.current()
                    self.assertEqual([one["prs"] for one in clashes], [[url(1), url(2)], [url(1), url(3)], [url(2), url(3)]] if name == "shared" else [[url(1), url(2)]])
                    self.assertEqual(len(untested), 0 if name in ("shared", "health") else 2)

    def test_a_head_that_moves_or_a_pr_that_merges_during_the_trial_drops_the_result(self):
        for change in ({"head": "later"}, {"state": "MERGED"}):
            with self.subTest(change=change):
                self.pr(1)
                self.pr(2)

                def during(repo, ours, theirs, change=change):
                    self.health[url(2)] = self.health[url(2)] | change
                    return ["a.md"]

                self.tools.clashing_pair = during
                self.tick()
                self.assertEqual(self.current(), ([], []))
                self.assertNotIn(b"a.md", self.saved() if (self.engine.store.root / merge_clash.STATE).exists() else b"")

    def test_a_merged_or_closed_pr_leaves_at_once_and_is_forgotten_by_the_next_tick(self):
        for state in ("merged", "closed"):
            with self.subTest(state=state):
                self.pr(1)
                self.pr(2)
                self.clash(1, 2)
                self.engine.store.write("board.json", {})
                self.tick()
                self.assertEqual(len(self.current()[0]), 1)
                self.engine.store.write("board.json", {"prs": {"items": [{"url": url(2), "state": state}]}})
                self.assertEqual(self.current()[0], [])
                self.tick()
                self.assertEqual(json.loads(self.saved())["pairs"], {})

    def test_a_broken_entry_costs_that_pair_alone(self):
        for number in (1, 2, 3):
            self.pr(number)
        self.clash(1, 2)
        self.clash(2, 3)
        self.tick()
        for broken in (None, [], {"heads": {}}, {"files": "a.py"}, {"first": 3}):
            with self.subTest(broken=broken):
                state = json.loads(self.saved())
                key = f"{url(1)} {url(2)}"
                state["pairs"][key] = state["pairs"][key] | broken if isinstance(broken, dict) else broken
                self.engine.store.write(merge_clash.STATE, state)
                self.assertEqual([one["prs"] for one in self.current()[0]], [[url(2), url(3)]])
                self.tried = []
                self.tick()
                self.assertEqual((self.tried, len(self.current()[0])), ([("h1", "h2")], 2))
        (self.engine.store.root / merge_clash.STATE).write_text("{not json", encoding="utf-8")
        with contextlib.redirect_stderr(io.StringIO()):
            self.tick()
        self.assertEqual(len(self.current()[0]), 2)


class Place(World):
    """Where the two PRs of a saved clash land, which can change with no new head."""

    def setUp(self):
        super().setUp()
        self.pr(1)
        self.pr(2)
        self.clash(1, 2)

    def listed(self):
        """What a tick lists. No tick but the first tries a merge."""
        self.tick()
        self.assertEqual(self.tried, [("h1", "h2")])
        return [one["prs"] for one in self.current()[0]]

    def test_a_clash_goes_and_comes_back_as_a_pr_changes_branch_or_stack(self):
        both = [[url(1), url(2)]]
        self.assertEqual(self.listed(), both)
        self.bases[url(2)] = "release"
        self.assertEqual(self.listed(), [])
        self.bases = {}
        self.assertEqual(self.listed(), both)
        self.stacks = {url(n): both[0] for n in (1, 2)}
        self.assertEqual(self.listed(), [])
        self.stacks = {}
        self.assertEqual(self.listed(), both)
        self.pr(2, below="DE-101")
        self.assertEqual(self.listed(), [])
        self.pr(2)
        self.assertEqual(self.listed(), both)

    def test_a_pr_that_joins_a_stack_above_another_is_no_longer_first(self):
        self.listed()
        self.assertEqual(self.current()[0][0]["merge_first"], url(1))
        self.stacks = {url(1): [url(7), url(1)]}
        self.listed()
        self.assertEqual(self.current()[0][0]["merge_first"], url(2))

    def test_a_place_that_cannot_be_read_stays_as_it_was_and_is_logged_once(self):
        self.listed()
        for name in ("pr_state", "open_stack"):
            with mock.patch.object(self.tools, name, side_effect=ToolError("HTTP 502")):
                self.assertEqual(self.listed(), [[url(1), url(2)]])
                self.assertEqual(self.listed(), [[url(1), url(2)]])
        self.assertEqual(self.current()[1], [])
        self.assertEqual(self.failures(), [f"merge clash: {url(1)} and {url(2)} keep the place read last: HTTP 502"])

    def test_an_upper_layer_lands_where_github_has_the_bottom_pr(self):
        self.pr(3, below="DE-102", base="workshop/DE-102")
        self.clash(1, 3)
        self.clashes.pop(frozenset(("h1", "h2")))
        for upper, bottom, there in (("workshop/DE-102", "main", True), ("workshop/DE-102", "release", False), ("release", "main", False), ("main", "release", True)):
            with self.subTest(upper=upper, bottom=bottom):
                self.bases = {url(3): upper, url(2): bottom}
                self.tick()
                self.assertEqual([one["prs"] for one in self.current()[0]], [[url(1), url(3)]] if there else [])


class LeftBy(World):
    """Which PRs a merge leaves in need of a conflict fix."""

    def setUp(self):
        super().setUp()
        self.pr(1)
        self.pr(2)
        self.clash(1, 2)
        self.tick()

    def left(self):
        return merge_clash.left_by(self.engine, url(1))

    def test_a_red_pr_at_the_same_head_is_still_named_where_it_lands_on_the_same_branch(self):
        self.health[url(2)]["checks"] = FAILED
        for base, left in (("main", [url(2)]), ("release", []), ("main", [url(2)])):
            with self.subTest(base=base):
                self.bases[url(2)] = base
                self.tick()
                self.assertEqual(self.left(), left)

    def test_a_head_that_moves_during_the_next_trial_drops_the_old_result_too(self):
        self.health[url(2)]["head"] = "second"

        def during(repo, ours, theirs):
            self.health[url(2)] = self.health[url(2)] | {"head": "third"}
            return ["a.md"]

        self.tools.clashing_pair = during
        self.tick()
        self.assertEqual(self.left(), [])

    def test_a_look_that_began_before_another_one_saved_leaves_the_newer_result(self):
        old = merge_clash.consult(self.engine, self.cfg())
        self.health[url(1)]["head"] = "updated"
        self.clash(1, 2, ["new.md"])
        merge_clash.settle(self.engine, merge_clash.consult(self.engine, self.cfg()))
        merge_clash.settle(self.engine, old)
        self.assertEqual([one["files"] for one in self.current()[0]], [["new.md"]])
        self.assertEqual(self.left(), [url(2)])

    def test_a_head_that_cannot_be_read_keeps_the_result(self):
        with mock.patch.object(self.tools, "health", side_effect=ToolError("HTTP 500")):
            self.tick()
        self.assertEqual(self.left(), [url(2)])


class Listed(World):
    """A clash against the list of PRs the board reads, which never holds a closed one."""

    def setUp(self):
        super().setUp()
        self.pr(1)
        self.pr(2)
        self.clash(1, 2)
        self.tick()

    def read(self, *numbers, polled_at=200.0, error="", others=0, merged=0):
        items = [{"url": url(n), "state": "approved", "mine": True} for n in (*numbers, *range(900, 900 + others))]
        items += [{"url": url(n), "state": "merged", "mine": True} for n in range(800, 800 + merged)]
        self.engine.store.write("board.json", {"prs": {"polled_at": polled_at, "error": error, "items": items}})

    def named(self):
        return [one["prs"] for one in self.current()[0]], merge_clash.left_by(self.engine, url(1))

    def test_a_pr_that_left_the_list_is_left_by_no_merge_and_is_back_with_no_new_trial(self):
        both = ([[url(1), url(2)]], [url(2)])
        self.read(1)
        self.assertEqual(self.named(), ([], []))
        self.tried = []
        self.tick()
        self.read(1, 2)
        self.assertEqual((self.named(), self.tried), (both, []))

    def test_no_read_or_a_failed_read_hides_no_clash(self):
        both = ([[url(1), url(2)]], [url(2)])
        self.assertEqual(self.named(), both)
        for how in ({"polled_at": 0.0}, {"error": "HTTP 502"}):
            with self.subTest(how=how):
                self.read(**how)
                self.assertEqual(self.named(), both)

    def test_a_list_at_its_cap_hides_no_clash_and_merged_prs_do_not_count(self):
        for others, merged, hidden in ((MINE - 1, 0, True), (MINE, 0, False), (MINE - 1, MINE, True)):
            with self.subTest(others=others, merged=merged):
                self.read(others=others, merged=merged)
                self.assertEqual(self.named() == ([], []), hidden)

    def test_an_untested_pair_goes_with_a_pr_that_left_the_list(self):
        self.pr(3)
        self.clashes[frozenset(("h1", "h3"))] = ToolError("unread")
        self.tick()
        self.assertEqual(len(self.current()[1]), 1)
        self.read(1, 2)
        self.assertEqual(self.current()[1], [])

    def test_a_clash_names_no_pr_that_left_a_good_whole_list_and_any_other_read_hides_none(self):
        rng, saved = random.Random(1655), self.saved()
        for case in range(200):
            listed = [n for n in (1, 2) if rng.random() < 0.5]
            how = {"polled_at": rng.choice((0.0, 200.0)), "error": rng.choice(("", "HTTP 502")), "others": rng.choice((0, MINE - 3, MINE)), "merged": rng.randrange(3)}
            with self.subTest(case=case, listed=listed, **how):
                self.read(*listed, **how)
                good = how["polled_at"] and not how["error"] and len(listed) + how["others"] < MINE
                clash = [] if good and len(listed) < 2 else [[url(1), url(2)]]
                self.assertEqual(self.named(), (clash, [url(2)] if not good or 2 in listed else []))
                self.assertEqual(self.saved(), saved)


class First(World):
    """Which PR to merge first, by each part of the rule."""

    def setUp(self):
        super().setUp()
        self.runs = {number: self.pr(number) for number in (1, 2)}
        self.clash(1, 2)

    def first(self):
        self.tick()
        return self.current()[0][0]["merge_first"]

    def change(self, number, **fields):
        for name, value in fields.items():
            setattr(self.runs[number], name, value)
        self.engine.save(self.runs[number])

    def test_the_lower_number_where_nothing_else_tells(self):
        self.assertEqual(self.first(), url(1))

    def test_a_merge_under_way_comes_before_all(self):
        self.change(2, merge_after="the build")
        for saved, entry in ((MERGING, {url(2): {}}), (MERGING, {url(9): {"stack": [url(2), url(9)]}}), (TICK_MERGES, {url(2): {"head": "", "sent": {"head": "h2"}}})):
            with self.subTest(saved=saved, entry=entry):
                self.engine.store.write(saved, entry)
                self.assertEqual(self.first(), url(2))
                self.engine.store.write(saved, {})

    def test_an_order_or_a_lower_layer_puts_a_pr_second(self):
        self.change(1, merge_after="the build")
        self.assertEqual(self.first(), url(2))
        self.change(1, merge_after="")
        self.health[url(1)]["head"] = "again"
        self.clash(1, 2)
        self.stacks = {url(1): [url(7), url(1)]}
        self.assertEqual(self.first(), url(2))

    def test_the_one_that_holds_up_more_work_items_goes_first(self):
        self.pr(3, stands="working", waits_on="DE-102", wake_at=9e9)
        with mock.patch.object(self.engine, "advance", lambda run: run):
            self.health[url(3)]["checks"] = RUNNING
            self.assertEqual(self.first(), url(2))

    def test_the_order_the_pair_is_read_in_changes_nothing(self):
        self.tick()
        runs = self.engine.store.all()
        for heads in ({url(1): "h1", url(2): "h2"}, {url(2): "h2", url(1): "h1"}):
            self.assertEqual(merge_clash.first_of(self.engine, self.cfg(), runs, {"heads": heads, "below": []}), url(1))


class Decisions(World):
    def decisions(self):
        return {one.kind: one for one in asks.listing(self.engine, self.cfg())}

    def listing_run(self, stands="stop"):
        """A stopped run whose card lists PR 1 to merge, and names no PR itself."""
        run = self.pr(9, stands=stands, reason="Merge these?", pr="")
        folder = self.engine.store.files(run)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "ask.md").write_text("Ask: Merge these?\nWhy now: They are ready.\nOption 1: Merge them. Fast.\nOption 2: Wait. Slow.\nRecommendation: 1, as both passed.\n", encoding="utf-8")
        (folder / MERGES).write_text(f"{url(1)}\n", encoding="utf-8")
        return run

    def test_a_merge_decision_and_a_list_to_merge_say_the_clash_and_keep_their_numbers(self):
        self.pr(1)
        self.pr(2, opened=True)  # handed over, so it gets a merge entry and no draft one
        self.listing_run()
        self.engine.store.write("board.json", {"prs": {"items": [{"repo": "repo", "number": 2, "title": "A change", "url": url(2), "head": "h2", "mine": True, "move": "you", "state": "approved", "checks": "SUCCESS", "updated": "2026-11-01T10:00:00Z"}]}})
        self.engine.store.write(merge_clash.STATE, {})
        before = {one.ident: (one.number, one.entry()["why_now"]) for one in asks.listing(self.engine, self.cfg())}
        self.clash(1, 2)
        self.tick()
        after = asks.listing(self.engine, self.cfg())
        line = f"{url(1)} and {url(2)} clash in docs/log.md. Merge {url(1)} first."
        self.assertEqual({one.ident: one.number for one in after}, {ident: number for ident, (number, _) in before.items()})
        said = [one for one in after if line in one.entry()["why_now"]]
        self.assertIn("merge", [one.kind for one in said])
        self.assertTrue(any(one.run and (self.engine.store.files(one.run) / MERGES).exists() for one in said), [one.entry() for one in after])
        self.assertFalse(any(line in one.why_now for one in after))
        self.assertIn(f"     {line}", self.needs_you())

    def test_each_draft_says_its_clash_and_an_untested_pair_adds_no_line(self):
        for number in (1, 2, 3):
            self.pr(number)
        self.clash(1, 2)
        self.clashes[frozenset(("h1", "h3"))] = ToolError("bad object")
        self.tick()
        line = f"{url(1)} and {url(2)} clash in docs/log.md. Merge {url(1)} first."
        found = self.needs_you(as_json=True)
        self.assertEqual({one["ref"]: (one["kind"], [why for why in one["why_now"] if "clash" in why]) for one in found["decisions"]},
                         {"repo/DE-101": ("draft", [line]), "repo/DE-102": ("draft", [line]), "repo/DE-103": ("draft", [])})
        self.assertEqual([pair["prs"] for pair in found["untested"]], [[url(1), url(3)]])

    def test_the_principal_is_told_to_read_the_clashes_before_a_merge(self):
        root = Path(__file__).resolve().parents[3]
        brief = (root / "plugins/workshop/principal-chat.md").read_text(encoding="utf-8")
        decisions = brief.split("\n## Decisions\n")[1].split("\n## ")[0]
        (told,) = [line for line in decisions.splitlines() if "`clashes`" in line]
        for words in ("Before you ask for a merge", "needs-you --json", "`merge_first`", "`untested`"):
            self.assertIn(words, told)
        skill = (root / "claude/skills/use-workshop/SKILL.md").read_text(encoding="utf-8")
        (listed,) = [line for line in skill.splitlines() if line.startswith("- `workshop needs-you --json`")]
        for key in ("`clashes`", "`untested`"):
            self.assertIn(key, listed)

    def test_a_click_in_the_box_of_a_gate_still_counts(self):
        self.pr(1)
        self.pr(2)
        run = self.listing_run(stands="wait")
        cards = question_guard.card_hash(question_guard.gate_row(self.engine, run))
        self.clash(1, 2)
        self.tick()
        self.assertEqual(question_guard.card_hash(question_guard.gate_row(self.engine, run)), cards)


class TickMerges(test_merge_by_tick.Lands):
    """Two PRs turn green in one tick, and the tick merges one of them."""

    def setUp(self):
        super().setUp()
        other = copy.deepcopy(self.run_)
        other.key, other.pr = "DE-2", test_merge_by_tick.TOP
        self.engine.save(other)
        self.tools.pair_clashes = ["docs/log.md"]
        patch = mock.patch.object(merge_clash, "shared", return_value={})
        patch.start()
        self.addCleanup(patch.stop)

    def whole_tick(self):
        with contextlib.redirect_stdout(io.StringIO()):
            tick.tick(self.engine, self.cfg() | {"max_active": 0})

    def notices(self):
        return [(title, body) for title, body in zip(self.tools.notes, getattr(self.tools, "bodies", [])) if "conflict fix" in title]

    def test_the_merge_already_says_which_pr_will_need_a_fix(self):
        self.whole_tick()
        self.assertEqual(len(self.merged), 1)
        merged = self.merged[0][0]
        (left,) = {test_merge_by_tick.URL, test_merge_by_tick.TOP} - {merged}
        self.assertEqual([(e["pr"], e["needs_fix"]) for e in self.kinds("merged_by_tick")], [(merged, [left])])
        ((title, body),) = self.notices()
        self.assertIn(f"#{left.rsplit('/', 1)[1]}", title)
        self.assertIn(left, body)
        self.assertNotIn(merged, body)

    def test_no_clash_sends_no_notice(self):
        self.tools.pair_clashes = []
        self.whole_tick()
        self.assertEqual((len(self.merged), self.notices()), (1, []))
        self.assertEqual(self.kinds("merged_by_tick")[0]["needs_fix"], [])

    def test_a_merge_recorded_later_says_it_too(self):
        merge_clash.settle(self.engine, merge_clash.consult(self.engine, self.cfg()))
        self.engine.store.write(TICK_MERGES, {test_merge_by_tick.URL: {"head": "a1", "sent": {"head": "a1", "target": "main", "files": []}}})
        self.tools.pr["state"] = "MERGED"
        with contextlib.redirect_stdout(io.StringIO()):
            test_merge_by_tick.finish_merges(self.engine, self.cfg())
        self.assertEqual([e["needs_fix"] for e in self.kinds("merged_by_tick")], [[test_merge_by_tick.TOP]])
        self.assertEqual(len(self.notices()), 1)

    def test_a_clash_on_the_row_of_a_stopped_run_holds_no_merge(self):
        stopped = copy.deepcopy(self.run_)
        stopped.key, stopped.pr, stopped.stands, stopped.reason = "DE-3", "", "stop", "Merge these?"
        self.engine.save(stopped)
        folder = self.engine.store.files(stopped)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "ask.md").write_text("Ask: Merge these?\nWhy now: They are ready.\nOption 1: Merge them. Fast.\nOption 2: Wait. Slow.\nRecommendation: 1, as both passed.\n", encoding="utf-8")
        (folder / MERGES).write_text(f"{test_merge_by_tick.TOP}\n", encoding="utf-8")
        merge_clash.settle(self.engine, merge_clash.consult(self.engine, self.cfg()))
        row = next(one for one in asks.listing(self.engine, self.cfg()) if one.run and one.run.key == "DE-3")
        self.assertIn(test_merge_by_tick.URL, " ".join(row.entry()["why_now"]))
        self.whole_tick()
        self.assertEqual([pr for pr, _ in self.merged], [test_merge_by_tick.URL])


for name in [name for name in dir(test_merge_by_tick.Lands) if name.startswith("test_")]:
    setattr(TickMerges, name, None) if name not in vars(TickMerges) else None  # its tests run in test_merge_by_tick.py


class Properties(World):
    def several(self, rng, count):
        for number in range(1, count + 1):
            self.pr(number, head=f"h{number}-{rng.randrange(1000)}")
        return [(a, b) for a in range(1, count + 1) for b in range(a + 1, count + 1)]

    def test_a_head_git_cannot_read_never_counts_as_a_clean_pair(self):
        rng = random.Random(1364)
        for case in range(30):
            with self.subTest(case=case):
                (self.engine.store.root / merge_clash.STATE).unlink(missing_ok=True)
                pairs = self.several(rng, 4)
                unread = {n for n in range(1, 5) if rng.random() < 0.4}
                lost = {self.health[url(n)]["head"] for n in unread}
                self.tools.clashing_pair = lambda repo, ours, theirs: (_ for _ in ()).throw(ToolError("unread")) if {ours, theirs} & lost else []
                self.tick()
                state = json.loads(self.saved())
                bad = {f"{url(a)} {url(b)}" for a, b in pairs if {a, b} & unread}
                self.assertFalse(bad & set(state["pairs"]))
                self.assertEqual(set(state["untested"]), bad)

    def test_a_second_tick_with_the_same_heads_changes_nothing(self):
        rng = random.Random(1365)
        for case in range(30):
            with self.subTest(case=case):
                (self.engine.store.root / merge_clash.STATE).unlink(missing_ok=True)
                self.clashes = {}
                for a, b in self.several(rng, 4):
                    if rng.random() < 0.5:
                        self.clash(a, b, rng.sample(ODD, rng.randrange(1, 4)))
                self.tick()
                before, found, self.tried = self.saved(), self.current(), []
                self.tick()
                self.assertEqual((self.tried, self.saved(), self.current()), ([], before, found))

    def test_a_saved_result_reads_back_the_same(self):
        rng = random.Random(1366)
        letters = [*'ab /."\'\\\n\t', "é", "日", "Ω", "ß", "ж", "ā"]
        self.pr(1)
        self.pr(2)
        for case in range(100):
            with self.subTest(case=case):
                (self.engine.store.root / merge_clash.STATE).unlink(missing_ok=True)
                files = ["".join(rng.choices(letters, k=rng.randrange(1, 12))) for _ in range(rng.randrange(1, 5))]
                self.health[url(1)]["head"] = f"h{case}"
                self.clash(1, 2, files)
                self.tick()
                first = json.loads(self.saved())["pairs"][f"{url(1)} {url(2)}"]
                self.assertEqual((first["heads"], first["files"], first["first"]), ({url(1): f"h{case}", url(2): "h2"}, files, url(1)))
                self.assertEqual(self.current()[0], [{"prs": [url(1), url(2)], "files": files, "merge_first": url(1)}])


class RealGit(World):
    """The tick with the trial merge and the fetch of the real tools."""

    def test_a_tick_finds_the_clash_and_changes_no_ref_index_or_worktree(self):
        clones = Clones(self.root)
        heads = {1: clones.head(1, {"log.md": "a\n"}), 2: clones.head(2, {"log.md": "b\n"}), 3: clones.head(3, {"other.md": "c\n"})}
        for number, head in heads.items():
            self.pr(number, head=head)
        real = Tools()
        self.tools.clashing_pair, self.tools.fetch_pr_head = real.clashing_pair, real.fetch_pr_head
        self.cfg = lambda: {"repos": {"repo": {"path": str(clones.clone)}}}
        before = clones.state()
        self.tick()
        self.assertEqual(self.current(), ([{"prs": [url(1), url(2)], "files": ["log.md"], "merge_first": url(1)}], []))
        self.assertEqual(clones.state(), before)

    def test_a_whole_tick_finds_the_clash_where_the_search_for_open_prs_is_refused(self):
        clones = Clones(self.root)
        for number, name in {1: "log.md", 2: "log.md", 3: "other.md"}.items():
            self.pr(number, head=clones.head(number, {name: f"{number}\n"}))
        real = Tools()
        self.tools.clashing_pair, self.tools.fetch_pr_head = real.clashing_pair, real.fetch_pr_head
        self.shared.side_effect = open_prs.shared  # the real one, which the stand-in `gh` refuses
        before = clones.state()
        with contextlib.redirect_stdout(io.StringIO()):
            tick.tick(self.engine, {"max_active": 0, "repos": {"repo": {"path": str(clones.clone), "source": "github"}}})
        self.assertEqual(self.current(), ([{"prs": [url(1), url(2)], "files": ["log.md"], "merge_first": url(1)}], []))
        self.assertEqual(clones.state(), before)


if __name__ == "__main__":
    unittest.main()

"""A look reads many merged PRs to a call, and keeps what it found across an install: features/outcome_look.md."""

import isolation  # noqa: F401
import json
import random
import re
import subprocess
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

from cli_patch import cli_patch
from fakes import FakeThrottle
from workshop import __main__ as cli, launch, outcomes, shell, tick
from workshop.engine import Engine
from workshop.features import outcome_look
from workshop.shell import ToolError
from workshop.store import Store
from workshop.tools import Tools

AT = datetime(2026, 11, 2, tzinfo=UTC).timestamp()
LATER = "2026-11-02T10:00:00Z"
ALIAS = re.compile(r'n(\d+): (?:resource\(url: "([^"]+)"\)|repository\(owner: \$owner, name: \$name\) \{ issueOrPullRequest\(number: (\d+)\))')


def url(number):
    return f"https://github.com/o/r/pull/{number}"


def mention(number, title="Fix it", body="", merged_at=LATER):
    return {"url": url(number), "title": title, "body": body, "mergedAt": merged_at}


class GitHub:
    """Answers `gh api graphql` as GitHub does, at the call to `gh`. A target is a PR's URL or an issue's number."""

    def __init__(self):
        self.links, self.closed, self.missing, self.calls, self.limit_after = {}, set(), set(), 0, None

    def __call__(self, argv, cwd, stdin, env, timeout, plain_io=True):
        self.calls += 1
        if argv[2] != "graphql":  # a REST read of one item, counted as any other call
            return subprocess.CompletedProcess(argv, 0, "[[]]" if "--slurp" in argv else 'HTTP/2 200\n\n{"state": "open", "labels": []}', "")
        if self.limit_after is not None and self.calls > self.limit_after:
            return subprocess.CompletedProcess(argv, 1, "", "gh: API rate limit exceeded for user ID 1.")
        query = argv[argv.index("-f") + 1]
        assert ("-F" in argv) == ("$owner" in query)
        data, errors = {"rateLimit": {"cost": 1}}, []
        found = list(ALIAS.finditer(query))
        for n, match in enumerate(found):
            name, target = f"n{match[1]}", match[2] or match[3]
            part = query[match.start():found[n + 1].start() if n + 1 < len(found) else len(query)]
            start = int(cursor[1]) if (cursor := re.search(r'after: "(\d+)"', part)) else 0
            if target in self.missing:
                data[name] = None
                errors.append({"path": [name], "message": f"Could not resolve {target}"})
                continue
            every = self.links.get(target, [])
            node = {"timelineItems": {"pageInfo": {"hasNextPage": start + 100 < len(every), "endCursor": str(start + 100)}, "nodes": [{"source": one} for one in every[start:start + 100]]}}
            data[name] = node if match[2] else {"issueOrPullRequest": node | {"closed": target in self.closed}}
        answer = json.dumps({"data": data} | ({"errors": errors} if errors else {}))
        return subprocess.CompletedProcess(argv, 1 if errors else 0, answer, f"gh: {errors[0]['message']}" if errors else "")


class Looks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.now = AT + 86400
        self.github = GitHub()
        self.commits = []
        for patch in (mock.patch.object(shell, "bounded", self.github), mock.patch.object(shell, "METER", None), mock.patch.object(shell.time, "sleep"), mock.patch.object(Tools, "base_log", lambda *args: self.commits)):
            patch.start()
            self.addCleanup(patch.stop)
        self.engine = Engine(Tools(), Store(self.root / "state"), lambda run: None, FakeThrottle(), clock=lambda: self.now)
        self.cfg = {"repos": {"r": {"path": str(self.root), "source": "github"}}}

    def merged(self, number, key=None, repo="r"):
        key = key or str(number + 1000)
        self.engine.store.note(repo, key, "claimed", override=False, restart=False)
        self.engine.store.note(repo, key, "finished", pr=url(number))
        self.engine.store.note(repo, key, "merged", by="me", approved=True, merged_at=AT, commit=f"m{number}")
        return key

    def look(self):
        self.now += outcomes.EVERY
        cli.check_outcomes(self.engine, self.cfg)

    def logged(self, *kinds):
        return [(e["type"], e["key"], e.get("commit") or e.get("fix", "")) for e in self.engine.store.history() if e["type"] in (kinds or ("reverted", "followed_up", "reopened"))]

    def failures(self):
        return [e["reason"] for e in self.engine.store.history() if e["type"] == "check_failed"]

    def test_600_merged_prs_take_at_most_40_calls(self):
        for number in range(600):
            self.merged(number)
        self.github.links[url(599)] = [mention(9000)]
        self.look()
        self.assertLessEqual(self.github.calls, 40)
        self.assertEqual(self.logged(), [("followed_up", "1599", url(9000))])
        self.assertEqual(self.failures(), [])

    def test_it_finds_a_revert_a_fix_from_either_page_and_a_reopened_work_item(self):
        self.merged(1, "11")
        self.commits = [("r1", AT + 60, "Revert\n\nThis reverts commit m1.")]
        self.github.links = {url(1): [mention(2), {}], "11": [mention(3)]}
        self.github.closed = {"11"}
        self.look()
        self.github.closed = set()
        self.look()
        self.assertEqual(self.logged(), [("reverted", "11", "r1"), ("followed_up", "11", url(2)), ("followed_up", "11", url(3)), ("reopened", "11", "")])

    def test_links_past_one_page_are_all_read(self):
        self.merged(1, "11")
        self.github.links = {url(1): [mention(n) for n in range(100, 350)], "11": [mention(n) for n in range(400, 501)]}
        self.look()
        self.assertEqual(len(self.logged("followed_up")), 351)

    def test_one_unreadable_pr_and_work_item_fail_only_their_own_checks(self):
        for number, key in ((1, "11"), (2, "12"), (3, "13")):
            self.merged(number, key)
            self.github.links[url(number)] = [mention(number + 100)]
        self.github.missing = {url(1), "12"}
        self.look()
        self.assertEqual([said.split(": ", 1)[0] for said in self.failures()], [f"fixes after {url(1)}", f"fixes after {url(2)}", f"work item of {url(2)}"])
        self.assertEqual(self.logged(), [("followed_up", "13", url(103))])

    def test_a_work_item_outside_github_is_read_by_its_own_source(self):
        self.cfg["repos"]["r"] = {"path": str(self.root), "sources": [{"provider": "github", "prefix": "gh"}, {"provider": "markdown", "prefix": "md", "intents": str(self.root)}]}
        self.merged(1, "gh:11")
        self.merged(2, "md:thing")
        self.github.closed = {"11"}
        with mock.patch("workshop.sources.MarkdownSource.closed", return_value=False) as asked:
            self.look()
        asked.assert_called_once_with("thing")
        self.assertEqual((self.failures(), self.engine.store.read(outcomes.STATE)["closed"]), ([], {url(1): self.now}))

    def test_the_limit_stops_the_reads_logs_one_failure_and_keeps_what_was_seen_closed(self):
        for number in range(120):
            self.merged(number)
        self.github.closed = {str(number + 1000) for number in range(120)}
        self.look()
        seen = self.engine.store.read(outcomes.STATE)["closed"]
        self.github.calls, self.github.limit_after = 0, 1
        self.github.links[url(0)] = [mention(9000)]
        self.look()
        self.assertEqual(self.github.calls, 3)  # one read, then the refused call and its one retry
        [said] = self.failures()
        self.assertIn("with 95 merged PRs unread", said)
        self.assertEqual(set(self.engine.store.read(outcomes.STATE)["closed"]), set(seen))
        self.assertEqual(self.logged(), [("followed_up", "1000", url(9000))])

    def on_its_own(self, locked=None):
        outcome_look.outcome_look(self.engine, self.cfg, ["outcome-look"], locked or (lambda work: self.assertTrue(cli.locked(self.root, work))))

    def test_an_install_during_a_look_leaves_it_to_be_logged_with_no_second_read(self):
        self.merged(1, "11")
        self.github.links[url(1)] = [mention(2)]

        def installed(work):
            if not cli.locked(self.root, work):
                raise ToolError(launch.MOVED)

        with mock.patch.object(launch, "code_commit", return_value="new"), self.assertRaises(ToolError):
            self.on_its_own(installed)
        self.assertEqual(self.logged(), [])
        calls = self.github.calls
        with mock.patch.object(self.engine, "github_meter") as meter, mock.patch.object(outcome_look, "on_its_own") as started:
            meter.return_value.held.return_value = True
            outcome_look.tick_last(self.engine, self.cfg, self.root)
        started.assert_called_once_with("outcome-look")
        self.on_its_own()
        self.assertEqual((self.logged(), self.github.calls), ([("followed_up", "11", url(2))], calls))
        self.assertFalse(self.engine.store.state_path(outcomes.SAVED).exists())

    def test_a_damaged_or_unknown_kept_look_is_dropped(self):
        for text in ("{", "[]", '{"version": 2, "looks": []}', '{"version": 1, "looks": [{"repo": 3}]}', '{"version": 1, "looks": [null]}'):
            with self.subTest(text=text):
                self.engine.store.state_path(outcomes.SAVED).write_text(text, encoding="utf-8")
                self.on_its_own()
                self.assertFalse(self.engine.store.state_path(outcomes.SAVED).exists())
                self.assertEqual(self.engine.store.history(), [])

    def random_looks(self, rand):
        words = lambda: rand.sample(["a", "b é", 'c "d"', "e\nf"], rand.randint(0, 3))
        return [tick.Look(outcomes.Merged("r", str(n), url(n), rand.choice((AT, int(AT), AT + rand.random())), {}, []), self.now, words(), rand.choice(("", "r1")), words(), rand.choice((True, False, None))) for n in range(rand.randint(0, 6))]

    def test_a_kept_look_reads_back_the_same(self):
        rand = random.Random(1612)
        for trial in range(100):
            with self.subTest(trial=trial):
                looked = self.random_looks(rand)
                tick.save_look(self.engine, looked)
                self.assertEqual(tick.saved_look(self.engine), looked)

    def test_logging_one_kept_look_twice_adds_nothing(self):
        rand = random.Random(1612)
        for trial in range(100):
            with self.subTest(trial=trial):
                self.now += outcomes.EVERY
                tick.save_look(self.engine, self.random_looks(rand))
                looked = tick.saved_look(self.engine)
                tick.check_outcomes(self.engine, self.cfg, looked)
                once = self.engine.store.history()
                tick.check_outcomes(self.engine, self.cfg, looked)
                self.assertEqual(self.engine.store.history(), once)
        self.assertEqual({e["type"] for e in once}, {"reverted", "followed_up", "reopened", "check_failed"})


def old_reads(pr_links, item_links, closed, number, commit, reverted):
    """The single reads as they were: two REST timelines joined, and the state of the issue."""

    def rest(one):
        if not one:
            return {"event": "cross-referenced", "source": {"issue": {"title": "Fix this issue"}}}
        return {"event": "cross-referenced", "source": {"issue": {"title": one["title"], "body": one["body"] or None, "pull_request": {"html_url": one["url"], "merged_at": one["mergedAt"]}}}}

    timeline = [{"event": "labeled"}, *map(rest, pr_links), *map(rest, item_links)]
    return list(dict.fromkeys(outcomes.fixes(timeline, "o/r", number, commit, AT, reverted))), closed


class SameAsSingleReads(Looks):
    def test_the_batched_read_finds_what_the_single_reads_found(self):
        rand = random.Random(1612)

        def links():
            def one():
                number = rand.choice((1, 2, 3, 4, rand.randint(5, 900)))
                return mention(number, rand.choice(("Fix it", "Add it", "Hotfix: x", 'Revert "a (#1)"')), rand.choice(("", "Reverts o/r#1", "This reverts commit m1")), rand.choice((LATER, None, "2026-12-30T00:00:00Z", "2026-11-01T00:00:00Z")))

            return [rand.choice((one(), one(), {})) for _ in range(rand.choice((0, 1, 5, 130)))]

        self.merged(1, "11")
        self.commits = [("r1", AT + 60, "Revert it (#4)\n\nThis reverts commit m1.")]
        reverted = outcomes.reverts(self.commits, "o/r", "1", "m1", AT)
        for trial in range(80):
            with self.subTest(trial=trial):
                pr_links, item_links, closed = links(), links(), rand.random() < 0.5
                self.github.links, self.github.closed = {url(1): pr_links, "11": item_links}, {"11"} if closed else set()
                self.engine.store.write(outcomes.STATE, {})  # due again, with the PR still inside its window
                [found] = tick.look_outcomes(self.engine, self.cfg)
                self.assertEqual((found.fixes, found.closed), old_reads(pr_links, item_links, closed, "1", "m1", reverted))


for name in [name for name in dir(Looks) if name.startswith("test_")]:
    setattr(SameAsSingleReads, name, getattr(SameAsSingleReads, name) if name == "test_the_batched_read_finds_what_the_single_reads_found" else None)


if __name__ == "__main__":
    unittest.main()

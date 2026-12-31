"""Each place outside merging.py that matches a run to its PR: features/merge_by_tick.md, "Shared holds"."""

import isolation  # noqa: F401
import contextlib
import importlib
import random
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_merge_by_tick import URL  # noqa: E402
from test_odd_pr_link import UNREADABLE, Fixture, spelled  # noqa: E402
from workshop import board, owners, tick  # noqa: E402
from workshop.board import Board  # noqa: E402
from workshop.boardview import RESPOND, Row  # noqa: E402
from workshop.engine_base import DROPPED, KEY_HELD  # noqa: E402
from workshop.features import asks, first_use, focus, merge_clash  # noqa: E402
from workshop.merging import key_of  # noqa: E402
from workshop.pr_folds import _sent_path, keep_edit, keep_sent  # noqa: E402
from workshop.store import SNAPSHOT, item_runs  # noqa: E402

MATCHING = ("engine_base", "engine_interventions", "engine_keeping", "engine_after_merge", "engine_reviews", "tick", "owners", "board", "features.asks", "features.focus", "features.merge_clash", "merging")
OTHER = "https://github.com/o/r/pull/90"
PRS = (("o/r", 9), ("o/r", 9), ("o/r", 9), ("o/r", 90), ("o/other", 9))
KINDS = ({}, {}, {"fixing": True}, {"replying": True}, {"independent": True, "reviewing": True})


def plain(pr):
    return f"https://github.com/{pr[0]}/pull/{pr[1]}"


def a_scene(rng):
    """Random fields for three runs, each with its PR, or None where its link is blank or no PR link."""
    scene = []
    for key in ("DE-1", "DE-2", "DE-3"):
        pr = rng.choice((*PRS, None))
        fields = dict(rng.choice(KINDS), branch=key, pr=plain(pr) if pr else rng.choice(UNREADABLE), review_panes=[f"pane-{key}"])
        fields |= {"stands": rng.choice(("finished", "finished", "working", "stop")), "left_as": rng.choice(("", "", "", "", "closed", "merged"))}
        fields |= {"below": rng.choice(("", "", "", "DE-1", "DE-2")), "hold_reason": rng.choice(("", "", "Monday")), "merged_by": rng.choice(("", "", "", "you"))}
        fields |= {name: rng.random() < 0.3 for name in ("replied", "offered", "opened", "resolving", "worktree")}
        fields |= {"risk": rng.choice(("", "low", "high")), "merge_after": rng.choice(("", "", "", "the release"))}
        scene.append((key, fields, pr))
    return scene


class Sites(Fixture):
    def save_scene(self, scene, link):
        runs = []
        for key, fields, pr in scene:
            folder = self.root / f"tree-{key}"
            folder.mkdir(exist_ok=True)
            runs.append(self.other(key, **fields | {"pr": link(pr) if pr else fields["pr"], "worktree": str(folder) if fields["worktree"] else ""}))
        return runs

    def answers(self, url):
        """What each place says of the saved runs. `url` is the link a command or a tick asks about. The board asks with URL, as GitHub spells it."""
        engine, cfg, found = self.engine, self.cfg(), {}
        runs = engine.store.all()

        def said(place, answer):
            found.setdefault(place, []).append(answer)

        with mock.patch.object(engine.store, "decided") as decided:
            engine.log_go(url)
        said("log_go", decided.call_args.args[1:3])
        said("key_of", key_of(engine, url))  # merging.py's own match, which an earlier fix moved to same_pr()
        with mock.patch.object(engine, "_end_with_pr") as end:
            engine._end_fixes(url, "merged")
        said("_end_fixes", [call.args[0].key for call in end.call_args_list])
        with mock.patch.multiple(engine, _let_go=mock.DEFAULT, _end_wait=mock.DEFAULT, _end_github_wait=mock.DEFAULT, save=mock.DEFAULT, _kept_edits=mock.Mock(return_value=False), _release=mock.DEFAULT) as ended, mock.patch.object(engine.store, "event"):
            engine._end_review("repo", url)
        said("_end_review", [call.args[0].key for call in ended["_release"].call_args_list])
        for run in [r for r in runs if r.pr]:
            said("other_run", engine.other_run(run))
            said("writers_on", [r.key for r in engine.writers_on(run)])
            with mock.patch.object(self.tools, "in_stack", return_value=False, create=True):
                said("_stacked", engine._stacked(run))
            with mock.patch.multiple(self.tools, create=True, tip=mock.Mock(return_value="t1"), contains=mock.Mock(return_value=False), clashing=mock.Mock(return_value=[]), review_panes=lambda pane, work, branch, saved: saved, processes_in=mock.Mock(return_value=[]), pr_worktree=mock.Mock(return_value=(self.root / "new", "b"))):
                with mock.patch.object(engine, "_add_clash_fix") as add:
                    engine._clashes(run, self.root, self.now + 1)
                said("_clashes", add.called)
                said("_check_unused", sorted(set(engine._check_unused(run, self.root))))
                if run.fixing:
                    path = engine._pr_checkout(run)[0]
                    said("_pr_checkout", (path.name, [call.args[1] for call in self.tools.pr_worktree.call_args_list]))
            if run.replying:
                with mock.patch.object(engine, "_hold_approvals") as hold:
                    engine._hold_reply_approvals(run)
                said("_hold_reply_approvals", hold.call_args.args[:2])
            facts = tick.watch_facts(engine, cfg, type(run)(**run.__dict__ | {"worktree": ""}), {"head": "a1", "checks": []})
            said("watch_facts", (facts.replying, facts.other_run))
            with mock.patch("workshop.tick.needs_you", return_value=[]) as read, mock.patch("workshop.tick.unheard", return_value={}), mock.patch.object(self.tools, "conversation", return_value={}, create=True):
                tick.hear_comments(engine, cfg, run, {"seen": []})
            said("hear_comments", [call.args[0].parent.name for call in read.call_args_list])
        said("waits", owners.Saved(engine, cfg, False).waits(URL))
        for run in runs:
            own, helpers = item_runs(runs, "repo", run.key)
            said("item_runs", (own.key, [r.key for r in helpers]))
            said("began_at", asks.began_at(run, {}, runs))
        said("Look.on", [r.key for r in focus.Look.on(SimpleNamespace(runs=runs), url)])
        said("finished", merge_clash.finished(runs, url))
        said("first_of", merge_clash.first_of(engine, cfg, runs, {"below": [], "heads": {URL: "a1", OTHER: "a2"}}))
        said("_find", (run := first_use._find(engine.store, url)) and run.key)
        health = SimpleNamespace(result=lambda: {"state": "OPEN", "mergeable": "MERGEABLE", "checks": []})
        look = SimpleNamespace(engine=engine, cfg=cfg, events=[], now=self.now, prs={r.pr for r in runs}, healths={r.pr: health for r in runs}, snapshot={"prs": {"items": [{"url": URL, "state": "approved"}]}})
        with mock.patch("workshop.features.focus.ci_state", return_value="passed"):
            said("person_may_merge", [bool(focus.person_may_merge(look, r)) for r in runs])
        self.board_answers(said, runs)
        self.asks_answers(said, runs)
        self.edit_answers(said, runs, url)
        return found

    def board_answers(self, said, runs):
        shown = Board(self.engine, self.cfg())
        shown.runs, shown.open = runs, ("#pr", URL)
        pr = {"url": URL, "title": "A change", "head": "a1", "mine": True, "move": "you", "checks": "SUCCESS", "reviews": {}, "repo": "repo", "number": 9, "updated": "2026-11-01T10:00:00Z"}
        for place, fields in (("mergeable", {"state": "draft"}), ("fixable", {"state": "checks failing", "checks": "FAILURE"}), ("answerable", {"state": RESPOND[0]}), ("unreviewed", {"state": board.RENEWED[0], "mine": False})):
            shown.snapshot = {"prs": {"items": [pr | fields]}}
            said(place, getattr(shown, place)([]))
        said("ended", shown.ended(URL))
        said("merge_ask", shown.merge_ask(URL, "a1")[2])
        shown.events = [{"type": "pushed", "issue": 1, "repo": "repo", "key": r.key} for r in runs]
        with mock.patch.object(shown, "linked", return_value=self.run_), mock.patch.multiple(board, pull_story=mock.DEFAULT, timeline=mock.DEFAULT, watch_notes=mock.DEFAULT) as drawn:
            shown.pull_context(pr, 80)
        said("pull_context", [e["key"] for e in drawn["watch_notes"].call_args.args[0]])

    def asks_answers(self, said, runs):
        ready = {"url": URL, "title": "A change", "head": "a1", "mine": True, "move": "you", "state": "ready to merge", "repo": "repo", "number": 9, "author": "me", "checks": "SUCCESS", "threads": 0, "reviews": {}, "waiting_on": [], "beaten": [], "updated": "2026-11-01T10:00:00Z"}
        self.engine.store.write(SNAPSHOT, {"prs": {"items": [ready]}})
        row = Row(("#pr", URL), URL, "Delivery", "Needs you", None, red={"commit": "c1", "branch": "main", "repo": "repo", "red": ["ci"]})
        todo = asks.to_do(row, runs, {("repo", "DE-1"): ["DE-7"], ("repo", "DE-2"): ["DE-8"]}, "A change")
        said("to_do", (todo.holds, todo.holds_up))
        rows = [Row(("repo", r.key), r.key, "Delivery", "Needs you", r, people=[r] if r.stands == "finished" and r.with_you else []) for r in runs]
        for verdict, dropped in (("", {}), (KEY_HELD, {}), ("", {URL: {"why": "a push"}}), ("", {URL: {"why": KEY_HELD}})):
            self.engine.store.write(DROPPED, dropped)
            standing = SimpleNamespace(rows=rows, tick_merges=SimpleNamespace(left=lambda url: verdict if url == URL else ""), dozes=lambda *_: False)
            cards = asks.gather(self.engine, self.cfg(), set(), asks.Seen(standing, runs, [], {}, []))
            said("gather", sorted((one.kind, one.run.key if one.run else "", one.ask.startswith("Your go"), tuple(one.holds), one.holds_up, len(one.dropped)) for one in cards))

    def edit_answers(self, said, runs, url):
        delivered = [r for r in runs if not r.on_a_pr]
        for run in delivered:
            self.engine.store.files(run).mkdir(exist_ok=True)
            keep_sent(self.engine, run, "body")
        keep_edit(self.engine, url, lambda text: f"{text}!")
        said("keep_edit", [r.key for r in delivered if '"body!"' in _sent_path(self.engine, r).read_text(encoding="utf-8")])

    def test_every_spelling_of_a_link_gets_one_answer(self):
        rng = random.Random(1738)
        self.tools.required = ("ci",)
        for case in range(120):
            scene, asked = a_scene(rng), rng.choice(PRS)
            self.save_scene(scene, plain)
            expected = self.answers(plain(asked))
            saved = self.save_scene(scene, lambda pr: spelled(rng, pr[1], pr[0]))
            found = self.answers(spelled(rng, asked[1], asked[0]))
            for place in expected:
                with self.subTest(case=case, place=place, links=[r.pr for r in saved]):
                    self.assertEqual(found[place], expected[place])

    def test_plain_links_get_the_answers_the_text_match_gave(self):
        rng = random.Random(1549)
        for case in range(120):
            self.save_scene(a_scene(rng), plain)
            url = plain(rng.choice(PRS))
            found = self.answers(url)
            with contextlib.ExitStack() as patched:
                for name in MATCHING:
                    patched.enter_context(mock.patch.object(importlib.import_module(f"workshop.{name}"), "same_pr", lambda saved, url: saved == url))  # the old match
                expected = self.answers(url)
            for place in expected:
                with self.subTest(case=case, place=place):
                    self.assertEqual(found[place], expected[place])

    def test_a_blank_link_matches_no_run_with_a_blank_link(self):
        for key in ("DE-1", "DE-2"):
            self.other(key, pr="", fixing=True, stands="working")
        run = self.engine.store.load("repo", "DE-1")
        with mock.patch.object(self.engine.store, "decided") as decided:
            self.engine.log_go("")
        self.assertEqual((self.engine.other_run(run), self.engine.writers_on(run), decided.call_args.args[1:3]), (False, [], ("", "merge")))

    def test_a_match_writes_nothing_to_the_run_file(self):
        self.change(pr="https://github.com/O/R/pull/09/")
        file = self.engine.store.path("repo", "DE-1")
        before = file.read_bytes()
        with mock.patch.object(self.engine.store, "decided") as decided:
            self.engine.log_go(URL)
        self.assertEqual([r.key for r in focus.Look.on(SimpleNamespace(runs=self.engine.store.all()), URL)], ["DE-1"])
        self.assertEqual((decided.call_args.args[2], file.read_bytes()), ("DE-1", before))


if __name__ == "__main__":
    unittest.main()

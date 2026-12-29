"""Who settles each waiting item, the person or the Principal: features/asks.md, Who settles each one."""

import isolation  # noqa: F401
import contextlib
import dataclasses
import io
import json
import os
import random
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import FakeTools  # noqa: E402
from workshop import __main__ as cli  # noqa: E402
from workshop import owners, reason_codes, transcripts  # noqa: E402
from workshop.boardview import LISTED, Standing  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.features import asks, fresh_read  # noqa: E402
from workshop.features.release_steps import AIM_MISSED  # noqa: E402
from workshop.merging import saved_tick_merges  # noqa: E402
from workshop.store import Run, Store  # noqa: E402

PIPELINE = {"name": "x", "steps": [{"id": "plan", "kind": "agent", "prompt": "tasks.md"}, {"id": "approve", "kind": "gate", "report": "plan"}, {"id": "ci", "kind": "ci"}]}
PR = "https://github.com/o/r/pull/9"
BELOW = "https://github.com/o/r/pull/8"
CARD = "Ask: Which table holds widgets?\nWhy now: Two tables could hold them.\nOption 1: Use the existing table.\nOption 2: Add a new table.\nRecommendation: 2, it keeps them apart.\nHolds up: r/1 waits.\n"
PROOF = "The proof's base run can't be trusted, as the files under it changed. Retry to run it again."
LOCKS = "build changed lockfiles: a/uv.lock, package-lock.json. Workshop put them back."
CAPPED = "ai-review still says CHANGES_NEEDED after 2 rounds. See x."
TO_PRINCIPAL = {"failed", "broken", "report", "denied", "files", "base", "usage", "github", "question", "rounds", "conflict", "fresh-read"}
YOUR_STARTS = (  # at least one for each entry of owners.YOURS
    "Agent build-1 is waiting for an answer in its pane. Look.",
    "build failed: x. The agent sits at the auto-mode settings dialog. Press esc in its pane, then retry.",
    "build failed: herdr agent failed:\nagent_blocked. Look in the agent's pane for what it shows.",
    "build is blocked at Claude Code's trust prompt, so it can't start. Run `claude`.",
    "login: preflight failed, so build didn't run. See x.",
    "The AI review needs your call. See x.",
    *(f"{call}: x." for call in reason_codes.CONFLICT_CALLS),
    "Merging the PR's head, abc1234, it has commits that aren't merged, so nothing was pushed.",
    "The diff you said yes to may be only partly applied, and workshop can't finish it: x.",
    f"{AIM_MISSED} See x.",
)
THEIR_STARTS = {"rule": LOCKS, "changed": PROOF}  # by code, as in owners.THEIRS


class Owned(unittest.TestCase):
    def setUp(self):
        self.fresh()

    def fresh(self, act=("merge", "merge-finished")):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        (self.tmp / "config.toml").write_text(f"[repos.r]\npath = '/'\nwithout_me = {{ merge = ['M-low'] }}\n[operator]\nact = {json.dumps(list(act))}\n", encoding="utf-8")
        env = mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(self.tmp / "config.toml"), "XDG_STATE_HOME": tmp.name, "CLAUDECODE": "1", "CLAUDE_CONFIG_DIR": str(self.tmp / "claude")})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("WORKSHOP_VIA", None)
        self.cfg = {"repos": {"r": {"path": "/", "without_me": {"merge": ["M-low"]}}}, "operator": {"act": list(act)}}
        self.store = Store(cli.state_root())
        self.engine = Engine(FakeTools(self.tmp), self.store, None, None)
        self.sessions = self.tmp / "claude" / "sessions"
        self.sessions.mkdir(parents=True)

    def session(self, below="", pid=None, begun=None):
        (self.sessions / "1.json").write_text(json.dumps({"pid": pid or os.getpid(), "procStart": begun or transcripts.started(os.getpid()), "sessionId": "s", "cwd": str(self.store.root / "principal" / below)}), encoding="utf-8")

    def save(self, key="1", stands="stop", step=2, **fields):
        fields.setdefault("reason", "The verify step failed.")
        run = Run("r", key, "/x", "main", fields.pop("pipeline", PIPELINE), stands=stands, step=step, **fields)
        self.store.save(run)
        return run

    def delivered(self, key="1", url=PR, size="M", risk="low", **fields):
        run = self.save(key, stands="finished", step=3, pr=url, opened=True, reason="", **fields)
        self.store.event(run, "profiled", cell=f"{size}-{risk}", size=size, sized_by="label", risk=risk, rated_by="label", decided="workshop", floor="")
        return run

    def pr(self, **fields):
        self.store.write("board.json", {"prs": {"items": [{"repo": "r", "number": 9, "title": "A change", "url": PR, "head": "abc1234", "mine": True, "move": "you", "state": "approved", "checks": "SUCCESS", "updated": "2026-11-01T10:00:00Z", **fields}]}})

    def merge_on_the_list(self, **fields):
        self.delivered(**fields)
        self.pr()

    def ask(self):
        (self.tmp / "card.md").write_text(CARD, encoding="utf-8")
        asks.add(self.engine, str(self.tmp / "card.md"))

    def offer_to_merge(self):
        (self.store.files(self.save(reason_code="failed")) / "merges.md").write_text(f"{PR}\n", encoding="utf-8")

    def cards(self):
        return asks.listing(self.engine, self.cfg)

    def saved(self):
        return owners.Saved(self.engine, self.cfg, owners.principal_live(self.store))

    def owner(self):
        """The owner of the one item, which its row on the board gets too, with its card on it and without."""
        [one] = self.cards()
        saved = self.saved()
        standing = Standing.of(self.store, self.engine.reviewable, time.time(), tick_merges=saved_tick_merges(self.store, self.cfg)).take(self.cards())
        rows = [row for row in standing.rows if row.group in LISTED]
        self.assertTrue(rows)
        groups = {row.group for row in rows}
        self.assertEqual(("Needs you" in groups, "With the Principal" in groups), (one.owner == "person", one.owner == "principal"), groups)
        for row in rows:
            for seen in (row, row if row.ref[0] == "#ask" else dataclasses.replace(row, asked=None)):
                self.assertEqual(owners.owner_of(saved, seen), (one.owner, one.owner_why), seen)
        return one.owner, one.owner_why

    def test_each_kind_has_one_owner_and_none_is_the_principals_with_no_chat(self):
        yours, no_rule = ("person", None), ("person", owners.NO_RULE)
        kinds = {
            "a merge on the list": (self.merge_on_the_list, ("principal", None)),
            "a merge off the list": (lambda: self.merge_on_the_list(risk="high"), yours),
            "a gate": (lambda: self.save(stands="wait", step=1, reason="Accept the plan?", reason_code="gate"), yours),
            "a push of a fix": (lambda: self.save(stands="wait", reason="Push the fix?", reason_code="failed"), yours),
            "a question from ask": (lambda: self.ask(), yours),
            "a protected edit": (lambda: self.save(stands="wait", step=0, reason="plan asks to change 1 protected file.", reason_code="question", edit_digest="abc"), yours),
            "an offer to merge": (lambda: self.offer_to_merge(), yours),
            "a stop only you clear": (lambda: self.save(reason="build went against the diff rules: x", reason_code="rule"), yours),
            "a prompt in a pane": (lambda: self.save(reason="Agent build-1 is waiting for an answer in its pane. Look.", reason_code="question"), yours),
            "a talk": (lambda: self.save(stands="working", your_turn=True, reason=""), yours),
            "a draft review": (lambda: self.save(stands="finished", step=3, pr=PR, reason=""), yours),
            "a page to publish": (lambda: self.save(stands="wait", step=3, reason="Publish `artifact` from the Principal?", reason_code="gate", pipeline=PIPELINE | {"name": "analysis"}), yours),
            "a red base": (lambda: self.store.write("base-merges.json", {PR: {"repo": "r", "slug": "o/r", "branch": "main", "commit": "c1", "at": 1.0, "red": ["ci"], "red_at": 1.0, "done": True}}), yours),
            "changes requested": (lambda: self.pr(state="changes requested"), yours),
            "a PR of someone else": (lambda: self.pr(mine=False, state="needs review"), yours),
            "your PR with failing checks": (lambda: self.pr(state="checks failing"), no_rule),
            "your draft": (lambda: self.pr(state="draft"), no_rule),
        }
        for name, (make, (owner, why)) in kinds.items():
            with self.subTest(name):
                self.fresh()
                make()
                self.assertEqual(self.owner(), ("person", owners.NO_CHAT))
                self.session()
                found = self.owner()
                self.assertEqual(found, (owner, why or found[1]))

    def test_the_code_and_the_start_of_a_stop_give_its_owner(self):
        self.assertEqual(set(owners.CODE_OWNERS), set(reason_codes.CODES))
        with mock.patch.dict(reason_codes.CODES, {"made-up": "x"}):
            self.assertNotEqual(set(owners.CODE_OWNERS), set(reason_codes.CODES))
        cases = [({"reason_code": code}, "principal" if code in TO_PRINCIPAL else "person") for code in [*reason_codes.CODES, "", "made-up"]]
        cases += [({"reason": reason, "reason_code": code}, owner) for code, reason, owner in (
            ("rounds", "CI still fails after 2 fixes.", "principal"),
            ("rule", f"build is read-only but changed files. Look in /x. {LOCKS}", "person"),
            ("rule", f"{LOCKS} build left processes running. Stop them, then retry: echo Workshop put them back.", "person"),
            ("rule", f"build went against the diff rules: {LOCKS}", "person"),
            ("changed", "The worktree is on x, not y.", "person"),
            ("changed", f"build failed: {PROOF}", "person"),
            ("broken", "ci failed: gh pr timed out. Look in the agent's pane for what it shows.", "principal"),
        )]
        cases += [({"reason": CAPPED, "reason_code": "rounds", "risk": risk}, owner) for risk, owner in (("", "person"), ("high", "person"), ("medium", "principal"), ("low", "principal"))]
        cases += [({"reason_code": "on-hold", "code_before_hold": "failed", "hold_reason": "later"}, "none")]
        cases += [({"stands": "wait", "step": 3, "reason": "Publish `artifact` from the Principal?", "reason_code": code, "pipeline": PIPELINE | {"name": "analysis"}}, "person") for code in [*reason_codes.CODES, "", "made-up"]]
        for fields, owner in cases:
            with self.subTest(**fields):
                self.fresh()
                self.session()
                self.save(**fields)
                self.assertEqual(self.owner()[0], owner)
                (self.sessions / "1.json").unlink()
                self.assertEqual(self.owner()[0], "none" if owner == "none" else "person")

    def test_each_special_start_gives_its_owner_with_every_code(self):
        for words, why in owners.YOURS:
            self.assertTrue(any(re.match(words, start) for start in YOUR_STARTS), f"no start here for: {why}")
        self.assertEqual(set(THEIR_STARTS), set(owners.THEIRS))
        starts = [(start, None) for start in YOUR_STARTS] + [(start, code) for code, start in THEIR_STARTS.items()]
        for start, theirs in starts:
            for code in [*reason_codes.CODES, "", "made-up"]:
                with self.subTest(start=start, code=code):
                    self.fresh()
                    self.session()
                    self.save(reason=start, reason_code=code)
                    self.assertEqual(self.owner()[0], "principal" if theirs and code in TO_PRINCIPAL | {theirs} else "person")
                    (self.sessions / "1.json").unlink()
                    self.assertEqual(self.owner(), ("person", owners.NO_CHAT))

    def test_a_stop_for_a_fresh_read_is_the_principals_on_the_list_and_on_the_row_of_its_pr(self):
        for name, pr in (("with no PR", ""), ("with a PR out of draft", PR)):
            with self.subTest(name):
                self.fresh()
                self.session()
                self.save(reason="The fresh read of this run advises to drop.", reason_code="fresh-read", pr=pr, opened=bool(pr))
                if pr:
                    self.pr(state="needs review", move="others")
                fresh_read.tick_ended(self.engine, self.cfg)
                self.assertEqual(self.owner()[0], "principal")

    def test_a_stop_for_a_fresh_read_is_yours_and_on_the_list_from_the_tick_after_the_chat_closes(self):
        self.session()
        self.save(reason="The fresh read of this run advises to drop.", reason_code="fresh-read")
        fresh_read.tick_ended(self.engine, self.cfg)
        (self.sessions / "1.json").unlink()
        fresh_read.tick_ended(self.engine, self.cfg)
        self.assertEqual(self.owner(), ("person", owners.NO_CHAT))

    def test_a_follow_up_is_yours_to_pick(self):
        self.store.write("follow-ups.json", {"drafts": [{"number": 1, "state": "waiting", "repo": "r", "key": "1", "title": "Tidy"}]})
        [one] = asks.drafted(self.store)
        self.assertEqual(owners.owner_of(self.saved(), one), ("person", owners.NO_CHAT))
        self.session()
        self.assertEqual(owners.owner_of(self.saved(), one), owners.KINDS["draft"])

    def test_the_json_gives_both_fields_and_leaves_the_reference(self):
        self.save(reason_code="failed")
        before = self.cards()[0].reference
        self.session()
        for argv in (["needs-you", "--json"], ["needs-you", "--tonight", "--json"]):
            with self.subTest(argv):
                out = io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(cli.main(argv), 0)
                [one] = json.loads(out.getvalue())["decisions"]
                self.assertEqual((one["owner"], one["owner_why"], one["reference"]), ("principal", "The Principal can deal with a `failed` stop.", before))

    def merge(self):
        [one] = [one for one in self.cards() if one.kind == "merge"]
        return owners.owner_of(self.saved(), one)

    def test_saved_files_that_cant_rate_a_pr_leave_it_to_you(self):
        for make in (self.pr, lambda: self.merge_on_the_list(size="")):
            self.fresh()
            self.session()
            make()
            owner, why = self.merge()
            self.assertEqual(owner, "person")
            self.assertIn("can't rate", why)

    def test_the_principal_merges_with_no_merge_by_the_tick_and_never_with_no_merge_at_all(self):
        for act, owner in ((("merge",), "principal"), ((), "person")):
            with self.subTest(act=act):
                self.fresh(act)
                self.session()
                self.merge_on_the_list()
                self.store.write("landing-verdicts.json", {"at": 1.0, "prs": {PR: {"kind": "leave", "why": "it has release steps"}}})  # what the tick leaves is the Principal's
                self.assertEqual(self.merge()[0], owner)

    def test_a_bar_on_the_merge_leaves_it_to_you(self):
        bars = {
            "cancelled": lambda: self.store.write("cancelled.json", {PR: "you cancelled its merge"}),
            "dropped": lambda: self.store.write("dropped-merges.json", {PR: {"why": "checks failed", "run": "", "told": True}}),
            "left by the tick": lambda: self.store.write("landing-verdicts.json", {"at": 1.0, "prs": {PR: {"kind": "refuse", "why": "GitHub said no"}}}),
            "security by hand": lambda: self.store.event(self.store.load("r", "1"), "overridden", step="security", note="fine"),
            "named by a gate": lambda: self.save("2", stands="wait", step=1, reason="Merge #9 after this?", reason_code="gate"),
        }
        for name, bar in bars.items():
            with self.subTest(name):
                self.fresh()
                self.session()
                self.merge_on_the_list()
                bar()
                self.assertEqual(self.merge()[0], "person")

    def test_a_layer_below_can_keep_a_stack_from_the_principal(self):
        for below, risk, owner in (("0", "low", "principal"), ("0", "high", "person"), ("gone", "low", "person")):
            with self.subTest(below=below, risk=risk):
                self.fresh()
                self.session()
                self.delivered("0", BELOW, risk=risk)
                self.merge_on_the_list(below=below)
                self.assertEqual(self.merge()[0], owner)

    def test_the_owner_calls_nothing_outside(self):
        self.session()
        self.merge_on_the_list()
        self.save("2", stands="wait", step=1, reason="Accept the plan?", reason_code="gate")
        found = self.cards()
        self.engine.tools = mock.Mock()
        self.assertEqual(sorted(owners.owner_of(self.saved(), one)[0] for one in found), ["person", "principal"])
        self.assertEqual(self.engine.tools.mock_calls, [])

    def test_only_a_running_session_in_the_folder_of_the_principal_counts(self):
        for record, live in (({}, True), ({"below": "leads/x"}, False), ({"pid": 999999999}, False), ({"begun": "1"}, False)):
            with self.subTest(record):
                self.fresh()
                self.session(**record)
                self.assertIs(owners.principal_live(self.store), live)

    def test_a_broken_record_counts_as_no_chat_and_the_list_still_prints(self):
        for text in ("{", "[]", '{"cwd": "/x"}', "[" * 100_000):
            with self.subTest(text[:20]):
                self.fresh()
                self.save()
                self.session()
                (self.sessions / "2.json").write_text(text, encoding="utf-8")
                self.assertEqual(self.owner(), ("person", owners.NO_CHAT))

    def test_one_list_reads_the_sessions_once(self):
        self.session()
        self.save("1")
        self.save("2")
        self.ask()
        with mock.patch.object(transcripts, "running", wraps=transcripts.running) as read:
            self.assertEqual(len(self.cards()), 3)
        self.assertEqual(read.call_count, 1)

    def test_any_run_has_one_owner_and_none_is_the_principals_with_no_chat(self):
        pick = random.Random(1566)
        reasons = ["x.", LOCKS, PROOF, CAPPED, "login: x", ""]
        codes = [*reason_codes.CODES, "", "made-up"]
        saved = {live: owners.Saved(self.engine, self.cfg, live) for live in (True, False)}
        for n in range(400):
            run = Run("r", str(n), "/x", "main", PIPELINE, stands=pick.choice(["stop", "wait", "working", "finished"]), step=pick.randrange(4), reason=pick.choice(reasons), reason_code=pick.choice(codes), code_before_hold=pick.choice(codes), your_turn=pick.random() < 0.1, edit_digest=pick.choice(["", "", "abc"]), risk=pick.choice(["", "low", "high"]), pr=pick.choice(["", PR]))
            one = asks.Found(f"run|r/{n}|", "stop", "?", run=run)
            owner, why = owners.owner_of(saved[True], one)
            self.assertIn(owner, ("person", "principal"), run)
            self.assertTrue(why, run)
            self.assertEqual(owners.owner_of(saved[False], one), ("person", owners.NO_CHAT), run)


if __name__ == "__main__":
    unittest.main()

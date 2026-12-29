import isolation  # noqa: F401
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from random import Random
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cli_patch import cli_patch  # noqa: E402
from fakes import Case, to_draft  # noqa: E402

from workshop import findings, followups, operator, share  # noqa: E402
from workshop.boardview import operator_view  # noqa: E402
from workshop.cost import by_step  # noqa: E402
from workshop.features.status import show_status  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.sources import Item  # noqa: E402
from workshop.store import Run, now, stamp  # noqa: E402
from workshop.tick import ask_operator, consult_operator  # noqa: E402

CFG = {"repos": {"repo": {"source": "github", "path": "."}}}


def draft(finding, **more):
    return {"finding": finding, "title": f"Fix {finding}", "problem": "It breaks.", "where": "a.py:3", "fix": "Change it.", "test": "test_it", "size": "S", "risk": "low", "duplicate": ""} | more


TWO = {"drafts": [draft("1"), draft("2")]}


class Tracker:
    def __init__(self, open_=()):
        self.open = list(open_)

    def __call__(self, name, repo, jira):
        return self

    def backlog(self):
        return [Item(key, f"Work item {key}", [], False, "") for key in self.open]



class Followups(Case):
    def setUp(self):
        super().setUp()
        self.store = self.engine.store
        self.tracker = Tracker()
        for patch in (mock.patch.object(followups, "make_source", self.tracker),):
            patch.start()
            self.addCleanup(patch.stop)
        self.store.write(followups.STATE, {"since": "2000-01-01T00:00:00Z"})

    def merged(self, key="DE-1", ledger=None, step="security"):
        run = Run(repo="repo", key=key, repo_path=str(self.root), base="main", pipeline=to_draft(), merged_by="someone")
        self.store.save(run)
        found = ledger or {"1": ("note", "accepted"), "2": ("pre-existing", "open")}
        findings.save(self.store.record(run, findings.FILE), {k: {"id": k, "kind": kind, "summary": f"Finding {k}", "files": [], "step": step, "round": 1, "model": "", "outcome": out, "reason": "", "settled": 1, "tree": "", "logged": True} for k, (kind, out) in found.items()})
        self.store.event(run, "merged", by="someone", approved=True)
        return run

    def tick(self, *replies, cfg=CFG):
        self.tools.replies.extend(json.dumps(r) for r in replies)
        done = consult_operator(self.engine, cfg)
        ask_operator(self.engine, cfg, done)
        return done

    def listing(self):
        out = io.StringIO()
        with redirect_stdout(out):
            print(followups.show(self.engine, True))
        return json.loads(out.getvalue())

    def test_two_findings_of_a_merged_run_make_one_group_of_two_drafts(self):
        self.merged()
        self.tick(TWO)
        (group,) = self.listing()
        self.assertEqual((group["repo"], group["key"], [d["number"] for d in group["drafts"]]), ("repo", "DE-1", [1, 2]))
        first = group["drafts"][0]
        self.assertEqual({k: first[k] for k in ("finding", "title", "problem", "where", "fix", "test", "size", "state", "source")}, {"finding": "1", "title": "Fix 1", "problem": "It breaks.", "where": "a.py:3", "fix": "Change it.", "test": "test_it", "size": "S", "state": "waiting", "source": "security"})
        self.assertEqual(self.tools.asked[0]["tags"], {"repo": "repo", "work_item": "DE-1", "role": "operator", "step": "follow-ups"})


    def test_a_second_tick_drafts_nothing_new(self):
        self.merged()
        self.tick(TWO)
        self.tick(TWO)
        self.assertEqual(len(self.tools.asked), 1)
        self.assertEqual(len(self.listing()[0]["drafts"]), 2)

    def test_a_draft_that_repeats_an_open_work_item_is_left_out_but_an_unknown_key_is_offered(self):
        self.tracker.open = ["DE-9"]
        self.merged()
        self.tick({"drafts": [draft("1", duplicate="DE-9"), draft("2", duplicate="DE-77")]})
        self.assertEqual([d["finding"] for d in self.listing()[0]["drafts"]], ["2"])
        self.assertIn("DE-9", self.tools.asked[0]["prompt"])

    def test_a_finding_gets_one_draft_whatever_the_reply_says(self):
        self.merged()
        self.tick({"drafts": [draft("1"), draft("1", title="Again"), draft("9"), draft("2", risk="")]})
        self.assertEqual([d["title"] for d in self.listing()[0]["drafts"]], ["Fix 1"])

    def test_only_accepted_notes_and_open_pre_existing_findings_count(self):
        self.merged(ledger={"1": ("note", "fixed"), "2": ("blocking", "accepted"), "3": ("note", "accepted")})
        self.tick({"drafts": [draft("1"), draft("2"), draft("3")]})
        self.assertEqual([d["finding"] for d in self.listing()[0]["drafts"]], ["3"])

    def test_a_source_that_cant_be_read_costs_nothing_and_is_looked_at_again(self):
        self.merged()
        self.tracker.backlog = mock.Mock(side_effect=ToolError("gh is down"))
        self.tick(TWO)
        self.assertEqual((self.tools.asked, self.listing()), ([], []))
        self.tracker.backlog = Tracker().backlog
        self.tick(TWO)
        self.assertEqual(len(self.listing()[0]["drafts"]), 2)

    def test_a_run_that_merged_before_the_first_tick_gives_no_drafts(self):
        self.store.write(followups.STATE, {})
        self.merged()
        self.assertEqual([f for f in self.tick() if f[2] == "follow-ups"], [])
        self.assertIn("since", followups.read_state(self.engine))
        self.tick(TWO)
        self.assertEqual((self.tools.asked, self.listing()), ([], []))

    def test_security_gives_drafts_from_notes_and_old_faults_but_ai_review_from_old_faults_alone(self):
        for key, step, found in (("DE-1", "security", ["1", "2"]), ("DE-2", "ai-review", ["2"])):
            with self.subTest(step=step):
                self.merged(key, step=step)
                self.tick(TWO)
                self.assertEqual([d["finding"] for g in self.listing() if g["key"] == key for d in g["drafts"]], found)

    def question(self):
        """A run that stops with a question, which the Operator looks at."""
        run = Run(repo="repo", key="DE-9", repo_path=str(self.root), base="main", pipeline=to_draft(), stands="wait", reason="Which name?", reason_code="question")
        run.step = next(i for i, s in enumerate(run.pipeline["steps"]) if s["kind"] == "agent" and not s.get("interactive") and s["id"] != "tasks")
        self.store.save(run)

    def spend(self, step, usd):
        self.store.note("repo", "DE-0", "spent", step=step, usd=usd, turns=1, model="m", tokens_in=1, tokens_out=1, minutes=0.1)

    def test_a_spent_draft_budget_leaves_a_question_its_look(self):
        cfg = CFG | {"operator": {"daily_usd": 0.05, "follow_ups_usd": 0.05}}
        self.merged()
        self.tick(TWO, cfg=cfg)
        self.question()
        self.tick({"answer": ""}, cfg=cfg)
        self.assertEqual([a["tags"]["step"] for a in self.tools.asked], ["follow-ups", "operator"])

    def test_a_spent_question_budget_leaves_a_follow_up_its_draft(self):
        self.spend("operator", 5.0)
        self.merged()
        self.tick(TWO)
        self.assertEqual(len(self.listing()[0]["drafts"]), 2)

    def test_with_no_draft_budget_nothing_is_drafted_and_a_question_is_still_looked_at(self):
        cfg = CFG | {"operator": {"follow_ups_usd": 0}}
        self.question()
        self.merged()
        self.tick({"answer": ""}, TWO, cfg=cfg)
        self.assertEqual(([a["tags"]["step"] for a in self.tools.asked], self.listing()), (["operator"], []))
        self.tools.replies.clear()
        self.tick(TWO)  # a later raise drafts what waited
        self.assertEqual(len(self.listing()[0]["drafts"]), 2)

    def test_the_draft_spend_shows_in_the_run_and_in_the_operators_day(self):
        run = self.merged()
        self.tick(TWO)
        events = self.store.events(run)
        (spent,) = [e for e in events if e["type"] == "spent"]
        self.assertGreater(spent["usd"], 0)
        self.assertEqual(by_step(events), {"follow-ups": spent["usd"]})
        self.assertIn(f"${spent['usd']:.2f} today", str(operator_view(events, stamp(spent["at"]), 120)))

    def test_the_shared_export_names_the_step(self):
        self.assertEqual(share.word("follow-ups", share.STEPS), "follow-ups")

    def test_each_budget_counts_only_its_own_spend(self):
        budgets = {("operator", False): ("operator", False), ("operator", True): ("operator", True), ("follow-ups", False): ("follow-ups", False)}
        random = Random(1499)
        today = now()
        for _ in range(200):
            events = [{"type": "spent", "step": random.choice(("operator", "follow-ups", "reconcile", "lead", "build")), "usd": random.randrange(100) / 100, "at": random.choice((today, "2000-01-01T00:00:00Z"))} | random.choice(({}, {"stops": True})) for _ in range(random.randrange(12))]
            engine = mock.Mock()
            engine.store.history.return_value = events
            for (step, stops), own in budgets.items():
                expected = sum(e["usd"] for e in events if (e["step"], e.get("stops", False)) == own and e["at"] == today)
                self.assertAlmostEqual(operator.spent_today(engine, step, stops=stops), expected)

    def test_no_call_is_made_when_the_operator_is_off_or_the_draft_budget_is_spent(self):
        self.merged()
        self.tick(TWO, cfg=CFG | {"operator": {"enabled": False}})
        self.assertEqual(self.tools.asked, [])
        self.tick(TWO, cfg=CFG | {"operator": {"follow_ups_usd": 0}})
        self.assertEqual(self.tools.asked, [])
        self.tick(TWO)
        self.assertEqual(len(self.tools.asked), 1)

    def test_the_spend_is_logged_as_its_own_step(self):
        self.merged()
        self.tick(TWO)
        spent = [e for e in self.store.history() if e["type"] == "spent"]
        self.assertEqual([e["step"] for e in spent], ["follow-ups"])

    def test_a_draft_that_already_waits_is_filed_or_skipped_whatever_its_source(self):
        kept = [draft("1") | {"number": n, "repo": "repo", "key": "DE-1", "source": "ai-review", "state": "waiting"} for n in (1, 2)]
        self.merged(step="ai-review")
        self.store.write(followups.STATE, {"since": "2000-01-01T00:00:00Z", "drafts": kept})
        self.tick(TWO)
        self.assertEqual(followups.read_state(self.engine)["drafts"][:2], kept)
        with mock.patch.object(self.engine, "outlet") as outlet:
            outlet.return_value.rating.return_value = ["size:S", "risk:low"]
            outlet.return_value.hand_on_new.return_value = "DE-2"
            said = followups.decide(self.engine, CFG, "file", ["1"]) + followups.decide(self.engine, CFG, "skip", ["2"])
        self.assertEqual(said, "1: filed as DE-2.2: skipped.")

    def test_status_counts_the_drafts_that_wait(self):
        self.merged()
        self.tick(TWO)
        state = followups.read_state(self.engine)
        state["drafts"][0]["state"] = "skipped"
        self.store.write(followups.STATE, state)
        self.throttle.hold_new = lambda active: ""
        with redirect_stdout(io.StringIO()) as out, cli_patch("your_pile", return_value=""):
            show_status(self.engine, {"repos": {}})
        self.assertIn("follow-up work items: 1", out.getvalue())



if __name__ == "__main__":
    unittest.main()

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
PR = "https://github.com/acme/repo/pull/1"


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
        run = Run(repo="repo", key=key, repo_path=str(self.root), base="main", pipeline=to_draft(), merged_by="someone", pr=PR)
        self.store.save(run)
        found = ledger or {"1": ("note", "accepted"), "2": ("pre-existing", "open")}
        findings.save(self.store.record(run, findings.FILE), {k: {"id": k, "kind": kind, "summary": f"Finding {k}", "files": [], "step": step, "round": 1, "model": "", "outcome": out, "reason": "", "settled": 1, "tree": "", "logged": True} for k, (kind, out) in found.items()})
        self.store.event(run, "merged", by="someone", approved=True)
        return run

    def on_a_pr(self, key="pr-1", held=("2",), ledger=None, origin="DE-1"):
        """A reply run on the PR of `origin`, which held these findings back. The PR has merged."""
        run = Run(repo="repo", key=key, repo_path=str(self.root), base="main", pipeline=to_draft(), replying=True, stands="finished", left_as="merged", pr=PR)
        self.store.save(run)
        found = ledger or {"1": ("pre-existing", "open"), "2": ("pre-existing", "open")}
        findings.save(self.store.record(run, findings.FILE), {k: {"id": k, "kind": kind, "summary": f"Finding {k}", "files": [], "step": "ai-review", "outcome": out} for k, (kind, out) in found.items()})
        findings.save(self.store.files(run) / findings.OLD_FAULTS, [{"finding": k, "step": "ai-review", "id": k, "summary": f"Finding {k}", "origin": origin} for k in held])
        self.store.event(run, "ended", state="merged")
        return run

    def drafted(self):
        return [(g["key"], d["finding"]) for g in self.listing() for d in g["drafts"] if d["state"] == "waiting"]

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

    def test_a_run_on_a_pr_gives_a_draft_for_what_it_held_back_alone_beside_the_first_run(self):
        self.merged()
        self.on_a_pr()
        self.tick(TWO, {"drafts": [draft("pr-1:1"), draft("pr-1:2")]})
        self.assertEqual(self.drafted(), [("DE-1", "1"), ("DE-1", "2"), ("DE-1", "pr-1:2")])
        with mock.patch.object(self.engine, "outlet") as outlet:
            outlet.return_value.rating.return_value = ["size:S", "risk:low"]
            outlet.return_value.hand_on_new.return_value = "DE-2"
            followups.decide(self.engine, CFG, "file", ["3"])
        self.assertEqual(outlet.return_value.hand_on_new.call_args.args[0], "DE-1")  # a tracker knows no `pr-1`

    def test_a_file_of_a_run_on_a_pr_that_cant_be_read_keeps_its_fault_for_a_later_tick(self):
        for name in ("run", "ledger", "held"):
            with self.subTest(name):
                self.setUp()
                run = self.on_a_pr()
                self.merged()
                path = {"run": self.store.path("repo", "pr-1"), "ledger": self.store.record(run, findings.FILE), "held": self.store.files(run) / findings.OLD_FAULTS}[name]
                whole = path.read_text(encoding="utf-8")
                path.write_text("{", encoding="utf-8")
                self.tick(TWO)
                self.assertEqual((self.drafted(), followups.read_state(self.engine)["looked"]), ([("DE-1", "1"), ("DE-1", "2")], ["repo/DE-1"]))
                path.write_text(whole, encoding="utf-8")
                self.tick({"drafts": [draft("pr-1:2")]})
                self.assertEqual(self.drafted()[2:], [("DE-1", "pr-1:2")])

    def test_an_origin_that_is_no_delivery_run_behind_the_pr_drafts_nothing_and_says_why(self):
        for origin, pr in (("DE-1/evil", PR), ("DE-2", PR), ("OPS-7", PR), ("pr-1", PR), ("", PR), (["DE-1"], PR), ("DE-1", "https://example.test/odd")):
            with self.subTest(origin=origin, pr=pr):
                self.setUp()
                self.store.save(Run(repo="repo", key="DE-1", repo_path=str(self.root), base="main", pipeline=to_draft(), merged_by="someone", pr=pr))
                self.store.save(Run(repo="repo", key="DE-2", repo_path=str(self.root), base="main", pipeline=to_draft(), merged_by="someone", pr=PR.replace("/1", "/2")))
                self.store.save(Run(repo="other", key="OPS-7", repo_path=str(self.root), base="main", pipeline=to_draft(), merged_by="someone", pr=PR))
                run = self.on_a_pr(origin=origin)
                run.pr = pr
                self.store.save(run)
                crafted = self.store.files(self.store.load("repo", "DE-1")) / "evil.json"
                crafted.write_text(self.store.path("other", "OPS-7").read_text(encoding="utf-8"), encoding="utf-8")
                self.tick({"drafts": [draft("pr-1:2")]})
                self.assertEqual((self.drafted(), len(self.tools.asked)), ([], 0))
                (failed,) = [e for e in self.store.history() if e["type"] == "check_failed"]
                self.assertTrue(failed["reason"].startswith("follow-ups: "), failed)

    def test_a_restarted_run_drafts_what_its_last_round_lacks_and_each_fault_once(self):
        run = self.merged(ledger={"1": ("pre-existing", "open"), "2": ("pre-existing", "open"), "3": ("pre-existing", "open"), "4": ("pre-existing", "fixed"), "5": ("pre-existing", "open"), "6": ("pre-existing", "open")})
        held = [{"finding": k, "step": "security", "id": k, "summary": f"Finding {k}", "origin": "DE-1"} for k in "12346"]
        findings.save(self.store.files(run) / findings.OLD_FAULTS, held)
        for path in (self.store.record(run, findings.FILE), self.store.files(run) / findings.OLD_FAULTS):
            self.engine._keep_earlier(path)
        entry = {"kind": "pre-existing", "files": [], "step": "security", "outcome": "open"}
        now = {"1": entry | {"id": "1", "summary": "Another"}, "2": entry | {"id": "2", "summary": "Finding 2", "outcome": "fixed"}, "7": entry | {"id": "7", "summary": "Finding 3"}}
        findings.save(self.store.record(run, findings.FILE), now)
        want = {"1": "Another", "7": "Finding 3", "1:findings-1": "Finding 1", "6": "Finding 6"}
        self.assertEqual({k: e["summary"] for k, e in followups.due(self.engine, run, {}).items()}, want)
        self.tick({"drafts": [draft(k) for k in [*want, "2", "3", "4", "5"]]})
        self.assertCountEqual(self.drafted(), [("DE-1", k) for k in want])

    def test_what_an_earlier_round_on_the_pr_held_back_is_drafted_too(self):
        self.merged()
        run = self.on_a_pr(ledger={"2": ("pre-existing", "open"), "3": ("pre-existing", "open")}, held=("2", "3"))
        for path in (self.store.record(run, findings.FILE), self.store.files(run) / findings.OLD_FAULTS):
            self.engine._keep_earlier(path)
        findings.save(self.store.record(run, findings.FILE), {"2": {"id": "2", "kind": "pre-existing", "summary": "Another", "files": [], "step": "ai-review", "outcome": "open"}, "3": {"id": "3", "kind": "pre-existing", "summary": "Finding 3", "files": [], "step": "ai-review", "outcome": "fixed"}})
        findings.save(self.store.files(run) / findings.OLD_FAULTS, [{"finding": "2", "step": "ai-review", "id": "2", "summary": "Another", "origin": "DE-1"}])
        self.assertEqual({k: e["summary"] for k, e in followups.due(self.engine, run, {}).items()}, {"pr-1:2": "Another", "pr-1:2:findings-1": "Finding 2"})

    def test_a_second_look_at_any_merge_changes_nothing(self):
        random = Random(1623)
        for case in range(60):
            with self.subTest(case=case):
                self.setUp()
                ids = ("1", "2", "3")
                found = lambda: {k: (random.choice(("pre-existing", "note", "blocking")), random.choice(("open", "accepted", "fixed"))) for k in ids}  # noqa: E731
                first, second, held = found(), found(), [k for k in ids if random.random() < 0.6]
                for make in random.sample([lambda: self.merged(ledger=first), lambda: self.on_a_pr(held=held, ledger=second)], 2):
                    make()
                want = [("DE-1", k) for k in ids if first[k] in (("pre-existing", "open"), ("note", "accepted"))] + [("DE-1", f"pr-1:{k}") for k in held if second[k] == ("pre-existing", "open")]
                every = {"drafts": [draft(f"{at}{k}") for at in ("", "pr-1:") for k in ids]}
                self.tick(every, every)
                self.assertCountEqual(self.drafted(), want)
                asked, state = len(self.tools.asked), followups.read_state(self.engine)
                self.assertEqual(self.tick(every, every), [])
                self.assertEqual((len(self.tools.asked), followups.read_state(self.engine)), (asked, state))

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

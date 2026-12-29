"""The private list of old security faults: what gets on it, what reads it, and that no word of a fault gets anywhere else. features/private_faults.md."""

import isolation  # noqa: F401
import json
import os
import random
import re
import stat
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import test_follow_ups_acceptance as filing
import test_own_folders as folders
import test_pre_existing_tests as base
from fakes import SUMMARY
from test_pre_existing import finding
from workshop import events, learn, tools
from workshop.features import otel, pre_existing, principal_wait, private_faults
from workshop.review import findings
from workshop.shell import ToolError
from workshop.store import Run, Store

MARK = "zanzibar"
HOLE = {"summary": "Security: a hole", "place": "a.py:3", "text": "It reads any path.", "step": "security", "test": "", "files": {}}


def never(known):
    raise AssertionError("no question was due")


class List(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name) / "workshop")
        self.engine = SimpleNamespace(store=self.store)
        self.file = self.store.state_path(private_faults.FILE)

    def save(self, same=never, run="1", repo="r", **more):
        private_faults.save(self.engine, Run(repo=repo, key=run, repo_path=".", base="main", pipeline={"steps": []}), HOLE | more, same)

    def entries(self):
        return private_faults.load(self.store)

    def wakes(self):
        return [e for e in self.store.history() if e["type"] == "private_fault"]

    def words(self, rng):
        return "".join(rng.choice(["a", "B", " ", "\n", '"', "'", "`", "\\", "é", "ā", "Ж", "日", "🐕", "\t", "{", "]", ":3", "a.py", "\r", "\u2028", "#"]) for _ in range(rng.randint(0, 30)))

    def made(self, rng):
        return {name: self.words(rng) for name in ("summary", "place", "text", "step", "test")} | {"files": {self.words(rng): self.words(rng) for _ in range(rng.randint(0, 3))}}


class Kept(List):
    def test_what_is_read_back_is_what_was_saved(self):
        rng = random.Random(1633)
        for case in range(150):
            fault = self.made(rng) | {"summary": f"{case} {self.words(rng)}"}
            with self.subTest(case=case):
                self.save(lambda known: False, **fault)
                self.assertEqual({name: self.entries()[-1][name] for name in fault}, fault)
        self.assertEqual([entry["number"] for entry in self.entries()], list(range(1, 151)))

    def test_saving_again_in_any_order_leaves_one_entry_and_one_wake_each(self):
        rng = random.Random(1634)
        for case in range(15):
            faults = [self.made(rng) | {"summary": f"{case} {n} {self.words(rng)}"} for n in range(5)]
            before = len(self.entries())
            for fault in faults + rng.choices(faults, k=8):
                self.save(lambda known: False, run=str(rng.randint(1, 3)), **fault)
            with self.subTest(case=case):
                self.assertEqual((len(self.entries()), len(self.wakes())), (before + 5, before + 5))

    def test_only_you_can_read_the_file_whatever_the_umask(self):
        for mask in (0, 0o022, 0o777 & ~0o600):
            before = os.umask(mask)
            try:
                self.save(lambda known: False, summary=f"hole {mask}")
            finally:
                os.umask(before)
            self.assertEqual(stat.S_IMODE(self.file.stat().st_mode), 0o600)
            private_faults.close(self.store, str(len(self.entries())), "fixed")
            self.assertEqual(stat.S_IMODE(self.file.stat().st_mode), 0o600)

    def test_other_words_on_the_same_file_are_the_same_fault_only_where_the_judge_says_so(self):
        self.save()
        self.save(lambda known: "a hole" in known, step="ai-review", summary="Security: any file opens", place="pkg/a.py:9")
        self.assertEqual((len(self.entries()), len(self.wakes())), (1, 1))
        self.save(summary="Security: any file opens", place="pkg/a.py:9")  # and the words it was given then need no judge
        self.save(lambda known: False, summary="Security: a third")  # no clear answer
        self.save(summary="Security: a hole", place="b.py:3")  # another file asks no judge
        self.save(repo="s")
        self.assertEqual((len(self.entries()), len(self.wakes())), (4, 4))

    def test_a_closed_one_found_again_opens_with_its_old_reason_and_wakes(self):
        self.save()
        private_faults.close(self.store, "1", "moved to a vault")
        self.save(run="2")
        (entry,) = self.entries()
        self.assertEqual((entry["state"], entry["reason"], entry["run"], len(self.wakes())), ("open", "moved to a vault", "2", 2))
        self.assertIn("Closed before: moved to a vault", private_faults.show(self.store, False))

    def test_a_close_and_a_save_at_once_both_land(self):
        for number in range(1, 13):
            self.save(lambda known: False, summary=f"hole {number}")
        both = [threading.Thread(target=private_faults.close, args=(self.store, str(number), "done")) for number in range(1, 13)]
        both += [threading.Thread(target=self.save, args=(lambda known: False,), kwargs={"summary": f"new {number}"}) for number in range(12)]
        for thread in both:
            thread.start()
        for thread in both:
            thread.join()
        entries = self.entries()
        self.assertEqual((len(entries), sum(entry["state"] == "closed" for entry in entries), len({entry["number"] for entry in entries})), (24, 12, 24))

    def test_a_save_cut_off_before_its_wake_wakes_on_the_next_try(self):
        with mock.patch.object(self.store, "note", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.save()
        self.assertEqual((len(self.entries()), self.wakes()), (1, []))
        self.save()
        self.assertEqual((len(self.entries()), len(self.wakes())), (1, 1))

    def test_a_file_out_of_shape_is_left_as_it_is_and_says_so(self):
        self.save()
        good = self.file.read_text(encoding="utf-8")
        entry = json.loads(good)["entries"][0]
        for broken in ("", good[:-20], "[]", "{}", '{"entries": [1]}', json.dumps({"entries": [entry, entry]}), json.dumps({"entries": [entry | {"state": "new"}]}), json.dumps({"entries": [entry | {"files": []}]}), "[" * 100_000):
            with self.subTest(broken[:40]):
                self.file.write_text(broken, encoding="utf-8")
                for act in (self.save, lambda: private_faults.show(self.store, True), lambda: private_faults.close(self.store, "1", "done")):
                    with self.assertRaisesRegex(ToolError, re.escape(str(self.file))):
                        act()
                self.assertEqual(self.file.read_text(encoding="utf-8"), broken)

    def test_the_event_holds_no_word_of_the_fault(self):
        self.save(summary=MARK, text=MARK, place=MARK)
        self.assertNotIn(MARK, json.dumps(self.store.history()))
        self.assertEqual([(e["number"], e["open"]) for e in self.wakes()], [(1, 1)])


class Agents(folders.Folders):
    def test_a_run_agent_is_refused_the_list_and_the_principal_is_not(self):
        run, principal = tools.own_folder_rules(), tools.own_folder_rules(principal=True)
        read = f"Read(/{self.state}/private-faults.json)"
        self.assertIn(read, run)
        self.assertNotIn(read, principal)
        for command in (f"cat {self.state}/private-faults.json", "jq . private-faults.json", 'python3 -c "open(\'private-faults.json\')"'):
            with self.subTest(command):
                self.assertTrue(folders.refused(run, "Bash", command))
                self.assertFalse(folders.refused(principal, "Bash", command))

    def test_a_run_agent_is_refused_both_forms_of_the_command(self):
        for words in (["private-faults"], ["private-faults", "--json"], ["private-faults", "close", "1", "done"]):
            with self.subTest(words):
                self.assertTrue(folders.refused(tools.acting_rules(), "Bash", " ".join(["workshop", *words])))
                self.assertTrue(tools.refuses_words(words))


class Wakes(List):
    def told(self, lead=False):
        return [principal_wait.told_of(self.engine, event, lead) for event in self.wakes()]

    def test_the_principal_is_told_with_no_word_of_the_fault_and_a_lead_is_not(self):
        self.save(run="7", summary=MARK)
        self.save(lambda known: False, run="7", summary=f"{MARK} 2")
        first, second = self.told()
        self.assertTrue(first.startswith("r/7: ") and "1 open from this run" in first and "2 open from this run" in second)
        self.assertNotIn(MARK, first + second)
        self.assertEqual(self.told(lead=True), ["", ""])

    def test_two_that_read_alike_are_two_things_to_tell(self):
        self.save()
        private_faults.close(self.store, "1", "done")
        self.save(lambda known: False, summary="another")
        told = list(principal_wait.logged(self.engine, self.wakes(), ""))
        self.assertEqual((len({text for _, text in told}), len({what for what, _ in told})), (1, 2))


class Commands(filing.FollowUps):
    def test_the_command_lists_and_closes_and_refuses_the_rest(self):
        private_faults.save(self.engine, Run(repo="repo", key="1", repo_path=".", base="main", pipeline={"steps": []}), HOLE | {"summary": 'Security: "Ж"\nline', "place": "", "test": "t.py::x", "files": {"t.py": "assert 1\n"}}, never)
        code, out, _ = self.cli("private-faults")
        self.assertEqual(code, 0)
        for part in ('1. Security: "Ж"\nline', "security of repo/1", "It reads any path.", "Test: t.py::x", "t.py:\nassert 1"):
            self.assertIn(part, out)
        before = private_faults.load(self.engine.store)
        for words, why in ((("close", "9", "done"), "has the number 9"), (("close", "1", " "), "Say why"), (("close", "1"), "Say why"), (("open",), "Usage")):
            with self.subTest(words):
                code, _, err = self.cli("private-faults", *words)
                self.assertEqual((code != 0, why in err, private_faults.load(self.engine.store)), (True, True, before), err)
        self.assertEqual(self.cli("private-faults", "close", "1", "a", "vault")[0], 0)
        self.assertEqual(self.cli("private-faults")[1].strip(), "No private fault is open.")
        (entry,) = json.loads(self.cli("private-faults", "--json")[1])
        self.assertEqual((entry["number"], entry["state"], entry["reason"]), (1, "closed", "a vault"))
        self.assertNotIn("vault", json.dumps(self.engine.store.history()))

    def test_a_broken_list_ends_the_command_with_an_error(self):
        path = self.engine.store.state_path(private_faults.FILE)
        path.write_text("{", encoding="utf-8")
        code, _, err = self.cli("private-faults")
        self.assertEqual((code != 0, str(path) in err, path.read_text(encoding="utf-8")), (True, True, "{"))


class Checked(base.Old):
    VISIBILITY = "PUBLIC"

    def entries(self):
        return private_faults.load(self.engine.store)

    def marks(self):
        event = [e for e in self.engine.store.history() if e["type"] == "blamed"][-1]
        return {name for name in pre_existing.APART if event[name]}

    def test_an_old_one_is_listed_with_its_test_and_leaves_the_report(self):
        self.start("security").raised()
        self.both(base.SAME)
        (entry,) = self.entries()
        self.assertEqual((entry["summary"], entry["place"], entry["test"], entry["files"]), ("An old fault", "a.py:3", base.TEST, {base.PATH: base.COPY}))
        self.assertEqual((entry["repo"], entry["run"], entry["step"], entry["state"]), ("repo", "old-bug", "security", "open"))
        self.assertRegex(entry["at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertEqual((findings(self.said("security")), self.held(), self.by(), self.marks()), ([], [], [{"by_test": ["F1"]}], {"faults", "listed"}))
        self.assertEqual(self.run_.current["id"], "pr-text")
        self.assertFalse((self.folder / "finding-tests").exists())
        self.assertEqual(list(self.folder.glob("proof-old-*")), [])

    def test_one_with_a_test_that_never_ran_is_listed_with_it(self):
        self.start("security", lint="make").raised()
        self.assertEqual((self.entries()[0]["test"], self.entries()[0]["files"], self.by()), (base.TEST, {base.PATH: base.COPY}, [{"old": ["F1"]}]))

    def test_one_the_change_made_or_workshop_cannot_check_or_save_blocks_and_says_which(self):
        with self.subTest("its test"):
            self.start("security").raised().ran(0).ran(1)
            self.assertEqual((self.kind("security"), self.entries(), self.marks()), ("blocking", [], {"faults"}))
        for place, breaks, why, marks in (
            ("(a.py:2) ", "none", "the branch changed `a.py:2`", {"faults"}),
            ("(a.py:3) ", "the export", "its `Breaks:` line says the export", {"faults"}),
            ("(gone.py:1) ", "none", "workshop can't check whether its lines are old", {"faults", "unblamed"}),
        ):
            with self.subTest(place, breaks=breaks):
                self.setUp()
                self.start("security").review(finding(place, body=f"x\n\nBreaks: {breaks}"))
                self.assertEqual((self.kind("security"), self.entries(), self.marks()), ("blocking", [], marks))
                self.assertIn(why, self.said("security"))
        with self.subTest("the list is broken"):
            self.setUp()
            self.engine.store.state_path(private_faults.FILE).write_text("{", encoding="utf-8")
            self.start("security").review(finding())
            self.assertEqual((self.kind("security"), self.marks()), ("blocking", {"faults", "unsaved"}))
            self.assertIn("workshop can't save it", self.said("security"))

    def test_a_fault_of_an_earlier_commit_of_an_open_pr_blocks(self):
        run = Run(repo="repo", key="1", repo_path=".", base="main", branch="b", worktree=str(self.work), pipeline={"steps": []}, fixing=True)
        self.git("update-ref", "refs/remotes/origin/b", "HEAD")
        self.assertTrue(run.on_a_pr)
        for summary, want in (("Security: x", "blocking"), ("x", "pre-existing")):
            with self.subTest(summary):
                text, _ = pre_existing.checked(self.engine, run, {"id": "ai-review"}, f"## Findings\n\n{finding('(a.py:2) ', summary=summary)}VERDICT: PASS\n", [])
                self.assertEqual(findings(text)[0]["kind"], want)

    def test_the_same_fault_from_the_other_reviewer_adds_no_entry(self):
        self.start("ai-review").review(finding(summary="Security: a hole"))
        self.tools.replies[:] = ["SAME | both read any path"]
        self.review(finding(summary="Any path opens", body="At a.py:3 it opens any path.\n\nBreaks: none"))
        self.assertEqual((len(self.entries()), self.run_.quiet), (1, ["ai-review", "security"]))

    def test_a_tick_killed_at_any_write_leaves_one_entry_and_a_wake(self):
        real, count, cut = Path.write_text, 0, 0
        while True:
            self.setUp()
            self.start("security")
            (self.folder / "security.md").write_text(f"## Findings\n\n{finding()}VERDICT: PASS\n", encoding="utf-8")
            self.tools.statuses[self.run_.step_agent] = "idle"
            left = [cut]

            def write(path, *args, **more):
                left[0] -= 1
                if left[0] < 0:
                    raise KeyboardInterrupt
                return real(path, *args, **more)

            try:
                with mock.patch.object(Path, "write_text", write):
                    self.engine.advance(self.run_)
            except KeyboardInterrupt:
                count += 1
            else:
                break
            self.run_ = self.engine.store.load("repo", "old-bug")
            self.tools.statuses[self.run_.step_agent or self.run_.agent] = "idle"
            self.engine.advance(self.run_)
            with self.subTest(cut=cut):
                self.assertEqual(len(self.entries()), 1)
                self.assertTrue([e for e in self.engine.store.history() if e["type"] == "private_fault"])
                self.assertNotIn("An old fault", self.said("security"))
            cut += 1
        self.assertGreater(count, 2)

    def test_a_round_the_old_code_checked_keeps_its_answer(self):
        run, step = Run(repo="repo", key="1", repo_path=".", base="main", worktree=str(self.work), pipeline={"steps": []}), {"id": "security", "prompt": "security.md"}
        text = f"## Findings\n\n{finding()}VERDICT: PASS\n"
        old = {"id": "F1", "summary": "An old fault", "lines": "by_public", "said": "Workshop turned this from `pre-existing` into `blocking`, as it is a security fault, and the repo is public.", "note": "", "failed": ""}
        after, new = pre_existing.checked(self.engine, run, step, text, [old])
        self.assertEqual((findings(after)[0]["kind"], new, self.entries()), ("blocking", [], []))
        after, _ = pre_existing.checked(self.engine, run, step, text, [])  # the next round
        self.assertEqual((findings(after)[0]["kind"], len(self.entries())), ("pre-existing", 1))

    def test_a_later_round_checks_it_again(self):
        self.start("security").review(finding(), finding("(a.py:2) ", id="F2", summary="New"), verdict="CHANGES_NEEDED")
        self.assertEqual((self.run_.current["id"], [f["id"] for f in findings(self.said("security"))]), ("build", ["F2"]))
        (self.work / "a.py").write_text("a\nB\nC\n", encoding="utf-8")
        self.turn("done")
        if self.run_.current["id"] == "ai-review":
            self.turn("## Findings\n\nVERDICT: PASS\n")
        self.assertEqual(self.run_.current["id"], "security")
        self.review(finding(), verdict="PASS")
        self.review(finding(), verdict="CHANGES_NEEDED")
        self.assertEqual((self.kind("security"), self.run_.current["id"], len(self.entries())), ("blocking", "build", 1))

    def test_a_report_no_check_read_is_cleared_when_you_pass_or_drop(self):
        for act in (lambda run: self.engine.accept(run, "fine"), lambda run: self.engine.drop(run, "no")):
            with self.subTest(act=act):
                self.setUp()
                self.start("security")
                (self.folder / "security.md").write_text(f"## Findings\n\n{finding(summary=MARK)}VERDICT: PASS\n", encoding="utf-8")
                self.engine._stop_run(self.run_, "you stopped it", "rule")
                self.engine.save(self.run_)
                act(self.run_)
                self.assertEqual([entry["summary"] for entry in self.entries()], [MARK])
                self.assertFalse([path for path in self.folder.glob("*.*") if MARK in path.read_text(encoding="utf-8")])

    def test_the_list_outlives_a_restart_a_drop_and_a_tidy(self):
        self.start("security").review(finding())
        file = self.engine.store.state_path(private_faults.FILE)
        kept = file.read_bytes()
        self.engine._stop_run(self.run_, "you stopped it", "rule")
        self.engine.drop(self.run_, "no")
        with mock.patch.multiple(self.engine, _check_holds_nothing=mock.Mock(return_value=""), _check_unseen=mock.Mock(), _delete_branch=mock.Mock()):
            self.assertIn("Tidied", self.engine.tidy(self.run_))
        with mock.patch.object(self.engine, "_clear_branch"):
            self.engine.start("repo", "old-bug", self.repo, "main", self.run_.pipeline, self.engine.source_for(self.run_), restart=True)
        self.assertEqual((file.parent, file.read_bytes()), (self.engine.store.root, kept))
        self.assertEqual(self.engine.store.load("repo", "old-bug").quiet, [])

    def test_a_question_of_that_reviewer_is_posted_without_its_words(self):
        self.start("security").review(finding(), finding("(a.py:2) ", id="F2", summary="New"), verdict="CHANGES_NEEDED")
        self.turn("done")
        if self.run_.current["id"] == "ai-review":
            self.turn("## Findings\n\nVERDICT: PASS\n")
        (self.folder / "ask.md").write_text(f"Is the {MARK} known?\n", encoding="utf-8")
        self.turn("").turn("")  # asked once to write it as a card
        self.assertEqual((self.run_.stands, MARK in self.run_.reason), ("wait", True))
        self.assertNotIn(MARK, "".join(p.read_text(encoding="utf-8") for p in self.inbox.rglob("*.md")) + json.dumps(self.engine.store.history()))

    def test_each_old_security_finding_blocks_or_has_an_open_entry(self):
        rng, step = random.Random(1255), {"id": "ai-review"}
        run = Run(repo="repo", key="1", repo_path=".", base="main", worktree=str(self.work), pipeline={"steps": []})
        seen = set()
        for case in range(300):
            summary, place = f"{rng.choice(['Security', 'SECURITY', 'security'])}: hole {case}", f"f{case}.py:1"
            public, asks = rng.choice([True, False, ToolError("no"), KeyError("visibility")]), rng.random() < 0.7
            breaks, shown = rng.choice(["Breaks: none", "Breaks: none", "Breaks: none", "Breaks: x", "", "Breaks: none\nBreaks: none"]), rng.choice(["", "old", "new", "neither"])
            blamed, fails = rng.choice([[], [], [1], None, ToolError("no")]), rng.random() < 0.2
            tested = {"id": "F1", "summary": summary, "test": base.TEST, "files": {base.PATH: base.COPY}, "problem": "", "base": {"result": "0" if shown == "new" else "1", "cannot": "", "report": ""}, "head": {"result": "1", "cannot": "", "report": ""}, "judged": ["SAME" if shown == "old" else "", "x"]}
            saving = {"side_effect": OSError("full")} if fails else {"wraps": private_faults.save}
            asked = mock.patch.object(pre_existing, "asked", return_value=asks)
            blame = mock.patch.object(tools.Tools, "blamed", side_effect=[blamed])
            with self.subTest(case=case), asked, blame, mock.patch("workshop.followups.public", side_effect=[public]), mock.patch("workshop.followups.file_old", return_value={"link": "#1"}), mock.patch.object(private_faults, "save", **saving):
                text, _ = pre_existing.checked(self.engine, run, step, f"## Findings\n\n{finding(f'({place}) ', summary=summary, body=breaks)}VERDICT: PASS\n", [tested] if shown else [])
                kind, listed = findings(text)[0]["kind"], [entry for entry in self.entries() if entry["summary"] == summary and entry["state"] == "open"]
                if public is False:
                    self.assertEqual(listed, [])
                    continue
                blocks = asks and (breaks != "Breaks: none" or shown == "new") or fails or not (asks and shown == "old") and blamed != []
                self.assertEqual((kind, len(listed)), ("blocking", 0) if blocks else ("pre-existing", 1))
                seen.add((kind, shown, fails))
        self.assertGreater(len(seen), 8)

    def test_a_second_pass_changes_nothing_of_a_report_that_was_cleared(self):
        rng = random.Random(7)
        self.start("security").review(finding())
        step = next(s for s in self.run_.pipeline["steps"] if s["id"] == "security")
        for case in range(60):
            parts = [f"## {title}\n\n{MARK} {case}\n\n" for title in rng.sample(["Handover", "What I checked", "Needs you", "Summary"], 2)]
            parts.insert(rng.randint(0, 2), f"## Findings\n\n{finding('(b.py:1) ', 'blocking', 'F2', body='It waits.', summary=f'New {case}')}")
            text = "".join(parts) + "VERDICT: CHANGES_NEEDED\n"
            once = private_faults.quiet(self.engine, self.run_, step, text, set())
            with self.subTest(case=case):
                self.assertEqual((MARK in once, [f["summary"] for f in findings(once)]), (False, [f"New {case}"]))
                self.assertEqual(private_faults.quiet(self.engine, self.run_, step, once, set()), once)


class Unread(base.Old):
    """A review that stopped before workshop checked its report, or whose reviewer writes a listed fault back."""

    VISIBILITY = "PUBLIC"
    CARD = f"Ask: Is the {MARK} known?\nWhy now: The export needs it.\nOption 1: Yes, and it stays.\nOption 2: No, and it goes.\nRecommendation: 1, I read the code.\n"

    def stopped(self, step="ai-review", *more, verdict="PASS"):
        self.start(step)
        (self.folder / f"{step}.md").write_text(f"## Findings\n\n{finding(summary=f'Security: {MARK}')}{''.join(more)}VERDICT: {verdict}\n", encoding="utf-8")
        side = "security-notes.json" if step == "security" else "notes.json"
        (self.folder / side).write_text(json.dumps([{"file": "a.py", "line": 3, "note": f"pre-existing: {MARK}"}]), encoding="utf-8")
        self.engine._stop_run(self.run_, "you stopped it", "rule")
        self.engine.save(self.run_)

    def in_hunk(self):
        self.engine.review(self.run_)
        return json.dumps(self.tools.review_notes)

    def posted(self):
        return "".join(path.read_text(encoding="utf-8") for path in self.inbox.rglob("*") if path.is_file())

    def test_a_pass_where_the_save_fails_leaves_no_line_note(self):
        for step in ("ai-review", "security"):
            with self.subTest(step):
                self.setUp()
                self.stopped(step)
                self.engine.store.state_path(private_faults.FILE).write_text("{", encoding="utf-8")
                self.run_ = self.engine.accept(self.run_, "fine")
                self.assertTrue(list(self.folder.glob("*.unsaved")))
                self.run_.stands = "stop"  # so hunk opens
                self.assertNotIn(MARK, self.in_hunk())

    def test_hunk_gets_no_line_note_before_the_check(self):
        self.stopped()
        self.assertNotIn(MARK, self.in_hunk())
        (self.folder / "ai-review.md").write_text(f"## Findings\n\n{finding()}VERDICT: PASS\n", encoding="utf-8")
        self.assertIn(MARK, self.in_hunk())

    def test_work_sent_back_from_a_stopped_review_is_cleared_first(self):
        self.stopped("ai-review", finding("(a.py:2) ", "blocking", "F2", summary="New"), verdict="CHANGES_NEEDED")
        self.run_ = self.engine.retry(self.run_, "Fix F2.", to="build")
        self.assertEqual((self.run_.current["id"], [f["summary"] for f in findings(self.said())]), ("build", ["New"]))
        self.assertEqual(len(private_faults.load(self.engine.store)), 1)

    def test_the_sweep_leaves_a_report_no_check_has_read(self):
        for summary, swept in ((f"Security: {MARK}", False), (MARK, True)):
            with self.subTest(summary):
                self.setUp()
                self.stopped(verdict="CHANGES_NEEDED")
                (self.folder / "ai-review.md").write_text(f"## Findings\n\n{finding(summary=summary)}VERDICT: CHANGES_NEEDED\n", encoding="utf-8")
                sweep = Run(repo="repo", key="sweep-learn-1", repo_path=str(self.repo), base="main", pipeline={"steps": []}, sweeping="learn")
                self.engine.store.save(sweep)
                learn.gather(self.engine.store, sweep, self.now, self.engine._cleaner, self.engine.tools.escape)
                self.assertEqual(MARK in "".join(p.read_text(encoding="utf-8") for p in self.engine.store.files(sweep).rglob("*") if p.is_file()), swept)

    def test_a_question_keeps_its_words_here_until_a_report_shows_no_such_fault(self):
        for report, public, out in (("", True, False), ("## Findings\n\nVERDICT: PASS\n", True, True), ("", False, True)):
            with self.subTest(report=report, public=public), mock.patch("workshop.followups.public", return_value=public):
                self.setUp()
                self.start("ai-review")
                (self.folder / "ask.md").write_text(self.CARD, encoding="utf-8")
                self.turn(report)
                self.assertEqual((self.run_.stands, MARK in self.run_.reason, MARK in self.posted()), ("wait", True, out))

    def test_a_listed_one_written_back_as_a_note_goes_and_as_blocking_stays(self):
        for id, summary in (("F1", f"Security: {MARK}"), ("F1", f"The {MARK}"), ("F7", f"Security: {MARK}")):
            with self.subTest(id=id, summary=summary):
                self.setUp()
                self.start("security").review(finding(summary=f"Security: {MARK}"), verdict="CHANGES_NEEDED")
                self.assertEqual((self.run_.current["id"], self.run_.quiet), ("security", ["security"]))  # asked to put its verdict right
                self.review(finding(kind="note", id=id, summary=summary), finding(kind="note", id="F9", summary="Slow rows"))
                self.assertEqual(self.run_.current["id"], "pr-text")
                self.assertEqual([f["summary"] for f in findings(self.said("security"))], ["Slow rows"])
                self.assertNotIn(MARK, self.engine.handover(self.run_))
        self.setUp()
        self.start("security").review(finding(summary=MARK), verdict="CHANGES_NEEDED")
        self.review(finding(kind="blocking", summary=MARK), verdict="CHANGES_NEEDED")
        self.assertEqual((self.kind("security"), self.run_.current["id"]), ("blocking", "build"))

    def test_a_listed_one_is_no_note_in_a_later_round_and_a_broken_list_stops_that_round(self):
        for broken in (False, True):
            with self.subTest(broken=broken):
                self.setUp()
                self.start("security").review(finding(summary=MARK), finding("(a.py:2) ", id="F2", summary="New"), verdict="CHANGES_NEEDED")
                self.turn("done")
                if self.run_.current["id"] == "ai-review":
                    self.turn("## Findings\n\nVERDICT: PASS\n")
                if broken:
                    self.engine.store.state_path(private_faults.FILE).write_text("{", encoding="utf-8")
                self.review(finding(kind="note", id="F3", summary=MARK))
                self.assertEqual((self.run_.current["id"], self.run_.stands), ("security", "stop") if broken else ("pr-text", "working"), self.run_.reason)
                self.assertNotIn(MARK, self.run_.reason + self.posted() + ("" if broken else self.said("security")))

    def test_a_restart_of_a_run_on_a_pr_that_is_cut_off_keeps_its_worktree(self):
        self.stopped()
        source = self.engine.source_for(self.run_)
        self.run_.fixing, self.run_.cut_report = True, "ai-review"
        self.engine.save(self.run_)
        with mock.patch.object(self.engine, "_keep_earlier", side_effect=OSError("disk full")), self.assertRaises(OSError):
            self.engine.start("repo", "old-bug", self.repo, "main", self.run_.pipeline, source, commands=self.COMMANDS, restart=True, pr="https://github.com/a/b/pull/7", fixing=True)
        after = self.engine.store.load("repo", "old-bug")
        self.assertEqual((after.worktree, after.quiet), (self.run_.worktree, ["ai-review"]))
        self.assertTrue(after.worktree)


class PrivateRepo(base.Old):
    def test_an_old_one_gets_a_work_item_and_no_entry(self):
        self.start("security").raised()
        self.both(base.SAME, self.drafts_of("security:F1"))
        self.assertEqual((len(self.held()), private_faults.load(self.engine.store), self.run_.quiet), (1, [], []))
        (event,) = [e for e in self.engine.store.history() if e["type"] == "blamed"]
        self.assertEqual([event[name] for name in pre_existing.APART], [[], [], [], []])


class Whole(base.Old):
    """A whole run in a public repo. Each agent after a review copies every file its prompt names into what it writes."""

    VISIBILITY = "PUBLIC"
    STEPS = ("build", "qa", "open-pr", "ai-review", "security", "pr-text")

    def setUp(self):
        super().setUp()
        self.git("checkout", "-qb", "workshop/old-bug")
        self.tools.tip = lambda work, branch: self.git("rev-parse", "HEAD").strip()

    def copied(self):
        said = self.tools.prompts[-1][1]
        paths = {path for name in re.findall(rf"{re.escape(str(self.folder))}/[\w./*-]*[\w*]", said) for path in self.folder.glob(name.removeprefix(f"{self.folder}/")) if path.is_file()}
        self.read = {*getattr(self, "read", ()), *(path.name for path in paths)}
        return "\n".join(path.read_text(encoding="utf-8") for path in sorted(paths))

    def built(self):
        copied = self.copied()
        (self.work / "copied.txt").write_text(copied, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-qm", f"Fix it\n\n{copied}")
        self.turn(copied or "done")

    def raise_old(self, *more, verdict, addressed=""):
        """A report with the marker in each place a reviewer writes."""
        side = "security-notes.json" if self.run_.current["id"] == "security" else "notes.json"
        (self.folder / side).write_text(json.dumps([{"file": "a.py", "line": 3, "note": f"pre-existing: {MARK}"}]), encoding="utf-8")
        path = f"tests/test_{MARK}.py"
        self.copy(path=path, text=f"def test_{MARK}(): assert not {MARK}()\n")
        old = finding(summary=f"Security: {MARK}", body=f"{MARK} opens any file.\n\nBreaks: none\nTest: {path}::test_{MARK}\nFiles: {path}")
        free = f"## What I read\n\nThe {MARK}.\n\n{addressed}## Handover\n\n- Look at the {MARK}.\n\nRecommendation: approve after the {MARK}\n\n"
        self.turn(f"## Findings\n\n{old}{''.join(more)}{free}VERDICT: {verdict}\n")
        self.both(base.SAME, base=f"E  {MARK}", head=f"E  {MARK}")

    def ask(self, act):
        """The reviewer asks about the marker, and the words that answer it hold it too."""
        (self.folder / "ask.md").write_text(Unread.CARD, encoding="utf-8")
        self.turn("")
        self.assertEqual((self.run_.stands, MARK in self.run_.reason), ("wait", True))
        self.run_ = act(self.run_, f"The {MARK} is known.")
        self.assertEqual(self.run_.stands, "working")

    def test_no_word_of_an_old_security_fault_gets_out_of_a_run(self):
        self.start()
        self.ask(self.engine.answer)
        self.raise_old(finding("(a.py:2) ", "blocking", "F2", "At a.py:2 it waits.", "The export waits"), verdict="CHANGES_NEEDED")
        self.assertEqual(self.run_.current["id"], "security")
        self.ask(self.engine.retry)
        self.raise_old(verdict="PASS")
        self.assertEqual((self.run_.current["id"], len(private_faults.load(self.engine.store))), ("build", 1))
        self.built()
        self.assertIn("ai-review.md", self.read)
        self.assertIn("The export waits", self.git("log", "-1", "--format=%B"))
        self.assertEqual(self.run_.current["id"], "ai-review")
        self.raise_old(finding(id="F3", summary="Slow rows"), verdict="PASS", addressed="## Addressed\n\n- F2 fixed: it no longer waits\n\n")
        self.assertEqual(self.run_.current["id"], "pr-text")
        copied = self.copied()
        (self.folder / "pr.md").write_text(f"old-bug: {copied.strip().splitlines()[-1]}\n\n{SUMMARY}\n## What\n\n{copied}\n\n## How to revert\n\nRevert it.\n", encoding="utf-8")
        self.turn("VERDICT: READY\n")
        if self.run_.stands == "working":  # told once that the text is long
            self.turn("VERDICT: READY\n")
        self.assertEqual(self.run_.stands, "finished", f"{self.run_.reason}\n{self.said('open-pr') if (self.folder / 'open-pr.md').exists() else ''}")
        posted = self.engine.handover(self.run_)
        self.assertEqual(self.engine.store.load("repo", "old-bug").quiet, ["ai-review", "security"])

        self.engine.store.write("follow-ups.json", {"since": "2026-01-01T00:00:00Z"})
        self.engine._merged(self.run_, {"state": "MERGED", "mergedBy": {"login": "a"}, "headRefOid": "abc", "mergeCommit": {"oid": "def"}, "baseRefName": "main"})
        (call,) = self.tick({"drafts": [filing.draft("F3", "Speed up the rows")]})
        self.assertIn("Slow rows", call["prompt"])
        sweep = Run(repo="repo", key="sweep-learn-1", repo_path=str(self.repo), base="main", pipeline={"steps": []}, sweeping="learn")
        self.engine.store.save(sweep)
        learn.gather(self.engine.store, sweep, self.now, self.engine._cleaner, self.engine.tools.escape)

        swept = self.engine.store.files(sweep)
        self.assertIn("repo/old-bug", self.engine.store.read("follow-ups.json")["looked"])
        self.assertIn("F2 fixed: it no longer waits", self.tools.edited_with[1])
        self.assertIn("The export waits", "".join(p.read_text(encoding="utf-8") for p in swept.rglob("*.md")))
        sent = [otel.record(e, events.table(), 0) for e in self.engine.store.history()]
        outside = {
            "posted": posted,
            "work items": {str(p): p.read_text(encoding="utf-8") for p in self.inbox.rglob("*") if p.is_file()},
            "commits": self.git("log", "--format=%B", "-p"),
            "messages": self.tools.commits,
            "the PR": [getattr(self.tools, name, "") for name in ("created_with", "edited_with", "body", "pr_bodies")],
            "notes in hunk": self.tools.review_notes,
            "notices": [self.tools.notes, getattr(self.tools, "bodies", [])],
            "telemetry": sent,
            "follow-ups": self.engine.store.read("follow-ups.json"),
            "prompts to draft": [call["prompt"] for call in self.tools.asked if "follow-up work item" in call["prompt"]],
            "gh": self.gh_log.read_text(encoding="utf-8"),
            "the sweep": {str(p): p.read_text(encoding="utf-8") for p in swept.rglob("*") if p.is_file()},
        }
        for where, said in outside.items():
            with self.subTest(where):
                self.assertNotIn(MARK, json.dumps(said).lower())
                self.assertNotIn("private", json.dumps(said).lower().replace("private_fault", "") if where in ("posted", "work items", "the PR") else "")
        self.assertIn(MARK, private_faults.show(self.engine.store, False))


if __name__ == "__main__":
    unittest.main()

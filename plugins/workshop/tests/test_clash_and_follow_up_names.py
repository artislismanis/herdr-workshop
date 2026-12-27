"""The clash of two plans and the follow-up work items say "work item", in the code and in their files."""

import isolation  # noqa: F401
import json
import random
import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import test_follow_ups_acceptance as filing
import test_plan_clash as clashing
from board_fakes import run as made
from workshop import findings, followups
from workshop.store import Store

PLUGIN = Path(__file__).resolve().parents[1]
CODE = PLUGIN / "workshop"
OPERATOR = PLUGIN.parents[1] / "docs" / "reference" / "operator.md"
FILED = {"number": 1, "repo": "r", "key": "1", "finding": "F1", "title": "Café", "state": "filed", "duplicate": "", "work_item": "42"}
WAITING = {"number": 2, "repo": "r", "key": "1", "finding": "F2", "title": "Two", "state": "waiting", "duplicate": ""}
OLD_FAULTS = b'[\n  {\n    "finding": "F1",\n    "summary": "Caf\\u00e9",\n    "work_item": "42",\n    "link": "#42"\n  },\n  {\n    "finding": "F2",\n    "mark": "def"\n  }\n]'


def old_dump(found):
    """How each of the three files is written."""
    return json.dumps(found, indent=2)


class Saved(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name) / "workshop")
        self.engine = SimpleNamespace(store=self.store)
        self.run_ = made()
        self.store.save(self.run_)
        self.faults = self.store.files(self.run_) / findings.OLD_FAULTS
        self.follow_ups = self.store.root / followups.STATE
        self.saved_run = self.store.path("r", "1")

    def test_the_findings_keep_each_name(self):
        ledger = {"F1": {"ticket": "a", "work_item": "b"}, "ticket": {"cause": "ticket"}}
        path = self.store.files(self.run_) / findings.FILE
        findings.save(path, ledger)
        self.assertEqual(path.read_text(encoding="utf-8"), old_dump(ledger))

    def test_the_json_of_the_command_has_work_item_and_keeps_the_rest(self):
        self.follow_ups.write_text(old_dump({"drafts": [FILED, WAITING]}), encoding="utf-8")
        first = {"number": 1, "finding": "F1", "title": "Café", "state": "filed", "work_item": "42"}
        second = {"number": 2, "finding": "F2", "title": "Two", "state": "waiting"}
        self.assertEqual(followups.show(self.engine, True), json.dumps([{"repo": "r", "key": "1", "drafts": [first, second]}], indent=2))

    def test_an_old_fault_with_no_work_item_is_not_filed_and_no_file_means_none(self):
        self.assertEqual(followups.old_faults(self.engine, self.run_), [])
        self.faults.write_bytes(OLD_FAULTS)
        self.assertEqual([one["finding"] for one in followups.old_faults(self.engine, self.run_)], ["F1"])


class Clash(clashing.Clashes):
    def test_a_saved_clash_is_weighed_and_settles_once(self):
        self.clashing()
        path = self.engine.store.path("repo", "DE-2")
        saved = json.loads(path.read_text(encoding="utf-8"))
        saved["plan_clash"]["open"] = [{"id": "c1", "work_item": "DE-1", "ours": clashing.OURS, "theirs": clashing.THEIRS, "risk": "medium", "why": "it is new", "advice": "DE-2", "advised": "it is safer"}]
        path.write_text(old_dump(saved), encoding="utf-8")
        self.says()
        self.assertEqual(self.look().stands, "working")
        self.look()
        (event,) = self.logged("plan_clash_settled")
        self.assertEqual((event["clash"], event["other"], event["by"]), ("c1", "DE-1", "pick"))
        shown = self.tools.asked[0]["prompt"]
        self.assertIn('"work_item": "DE-1"', shown)
        self.assertNotIn("ticket", shown)

    def test_a_reply_with_the_old_name_alone_goes_to_the_person(self):
        self.clashing()
        self.tools.replies = [json.dumps({"clashes": [{"ticket": "DE-1", "clash": True, "risk": "low", "pick": "DE-1", "why": "Older"}]})]
        run = self.look()
        self.assertEqual((run.stands, run.current["id"]), ("wait", "tasks"))
        self.assertIn("The answer of the Operator can't be read", run.reason)
        self.assertEqual([e["reason"].partition(":")[0] for e in self.logged("check_failed")], ["plan clash"])


class Filing(filing.FollowUps):
    def test_filing_a_number_twice_files_one_work_item_whoever_saved_the_first(self):
        rng = random.Random(1305)
        self.merged()
        path = self.engine.store.root / followups.STATE
        for case in range(30):
            count = rng.randint(1, 5)
            old = {number for number in range(1, count + 1) if rng.random() < 0.4}
            path.write_text(old_dump({"drafts": [
                {"number": number, "repo": self.NAME, "key": "DE-1", **filing.draft(f"F{number}", f"Case {case} number {number}")} | ({"state": "filed", "work_item": f"old-{number}"} if number in old else {"state": "waiting"})
                for number in range(1, count + 1)
            ]}), encoding="utf-8")
            before = set(self.work_items())
            asked = [[rng.randint(1, count) for _ in range(rng.randint(1, 4))] for _ in range(3)]
            with self.subTest(old=old, asked=asked):
                for numbers in asked:
                    followups.decide(self.engine, self.cfg, "file", list(map(str, numbers)))
                numbers = {number for some in asked for number in some}
                self.assertEqual(len(set(self.work_items()) - before), len(numbers - old))
                filed = {one["number"]: one["work_item"] for one in json.loads(path.read_text(encoding="utf-8"))["drafts"] if one["state"] == "filed"}
                self.assertEqual(set(filed), numbers | old)
                again = followups.decide(self.engine, self.cfg, "file", list(map(str, sorted(filed))))
                self.assertEqual(again.splitlines(), [f"{number}: already filed as {filed[number]}." for number in sorted(filed)])
                self.assertTrue(all(filed[number] == f"old-{number}" for number in old))


class Words(unittest.TestCase):
    def left(self, path, word, *allowed, under=""):
        """Each line of a file, or of its part under a heading, that still has the word once what may stay is taken out."""
        text = path.read_text(encoding="utf-8")
        if under:
            text = re.split(r"\n#+ ", text.partition(f"{under}\n")[2])[0]
        self.assertTrue(text)
        for one in allowed:
            self.assertIn(one, text)  # an entry that is used up goes
            text = text.replace(one, "")
        return [line for line in text.splitlines() if re.search(word, line, re.IGNORECASE)]

    def test_nothing_says_ticket_and_each_model_call_is_labelled_with_its_work_item(self):
        for name, count in (("features/plan_clash.py", 1), ("followups.py", 2)):
            with self.subTest(file=name):
                self.assertEqual(self.left(CODE / name, "ticket"), [])
                self.assertEqual((CODE / name).read_text(encoding="utf-8").count('"work_item": run.key'), count)
        self.assertEqual(self.left(CODE / "prompts" / "weigh-clash.md", "ticket"), [])

    def test_no_follow_up_work_item_is_called_a_draft(self):
        draft = r"(?<![a-z])drafts?(?![a-z])"
        self.assertEqual(self.left(CODE / "followups.py", draft, '"drafts"'), [])
        self.assertEqual(self.left(OPERATOR, draft, "drafts a work item", "workshop drafts them", "`drafts`", under="### Follow-up work items"), [])
        self.assertEqual(self.left(PLUGIN / "principal-chat.md", draft, under="## Follow-up work items"), [])

    def test_reconcile_never_says_brief(self):
        self.assertEqual(self.left(CODE / "reconcile.py", r"brief(?!ing)"), [])


if __name__ == "__main__":
    unittest.main()

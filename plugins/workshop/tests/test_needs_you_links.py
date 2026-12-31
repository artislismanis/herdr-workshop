"""`workshop needs-you` gives the title and the full link of each work item or PR, from saved files."""

import isolation  # noqa: F401
import contextlib
import io
import json
import os
import random
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import __main__ as cli  # noqa: E402
from workshop.engine_base import BASES, DROPPED  # noqa: E402
from workshop.features import asks, merge_clash  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.store import SNAPSHOT, Run, Store  # noqa: E402

WORK_ITEM = "https://acme.atlassian.net/browse/R-1"
PR = "https://github.com/o/r/pull/9"
OTHER_PR = "https://github.com/o/r/pull/8"
CONFIG = '[repos.r]\npath = "/"\nsource = "github"\n'
CARD = "Ask: Which table?\nWhy now: Two could hold it.\nOption 1: The old one.\nOption 2: A new one.\nRecommendation: 2, it is apart.\nHolds up: {}\n"


class Links(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        config = self.tmp / "config.toml"
        config.write_text(CONFIG, encoding="utf-8")
        env = mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(config), "XDG_STATE_HOME": tmp.name, "CLAUDECODE": "1"})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("WORKSHOP_VIA", None)
        self.store = Store(cli.state_root())

    def save(self, key="1", at="build", title="Move the facts", url=WORK_ITEM, **fields):
        """A stopped run, with the two copies of its work item. A `url` of False leaves the JSON one out."""
        run = Run("r", key, "/x", "main", load("delivery", Path("/"), "r"), **{"stands": "stop", "reason": "The build failed."} | fields)
        run.step = run.index_of(at)
        self.store.save(run)
        self.store.event(run, "stop", reason=run.reason)
        folder = self.store.files(run)
        if title is not None:
            (folder / "work-item.md").write_text(f"# {run.work_item}: {title}\n\nBody.\n", encoding="utf-8")
        if url is not False:
            (folder / "work-item.json").write_text(json.dumps({"work_item": {"url": url}}), encoding="utf-8")
        return run

    def backlog(self, *items, prs=()):
        self.store.write(SNAPSHOT, {"repos": {"r": {"items": [{"column": "queued"} | item for item in items]}}, "prs": {"items": list(prs)}})

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        self.assertEqual(code, 0, err.getvalue())
        return out.getvalue()

    def listed(self):
        return json.loads(self.run_main("needs-you", "--json"))

    def beside(self, entries):
        return [(one["title"], one["link"]) for one in entries]

    def test_a_delivery_has_the_link_of_its_work_item(self):
        self.save(pr=PR)
        found = self.listed()
        self.assertEqual((self.beside(found["decisions"]), self.beside(found["runs"])), ([("Move the facts", WORK_ITEM)],) * 2)
        for argv in (["needs-you"], ["needs-you", "--tonight"]):
            text = self.run_main(*argv)
            self.assertEqual((text.count(WORK_ITEM), "Move the facts" in text), (1, True), text)

    def test_a_run_on_a_pr_has_the_link_of_the_pr(self):
        self.save(pr=PR, fixing=True)
        found = self.listed()
        self.assertEqual([one["link"] for one in [*found["decisions"], *found["runs"]]], [PR, PR])
        for argv in (["needs-you"], ["needs-you", "--tonight"]):
            text = self.run_main(*argv)
            self.assertEqual(text.count(PR), 1, text)

    def test_the_link_comes_from_the_backlog_where_the_copy_has_none(self):
        copies = {"missing": None, "cut": '{"work_item": {"url": "htt', "no url": '{"work_item": {}}', "null": '{"work_item": {"url": null}}'}
        for name, copy in copies.items():
            with self.subTest(copy=name):
                run = self.save(url=False)
                file = self.store.files(run) / "work-item.json"
                file.unlink(missing_ok=True)
                if copy is not None:
                    file.write_text(copy, encoding="utf-8")
                self.backlog({"key": "1", "title": "T", "url": WORK_ITEM})
                self.assertEqual(self.listed()["decisions"][0]["link"], WORK_ITEM)
                self.backlog()
                self.assertEqual((self.listed()["decisions"][0]["link"], self.listed()["runs"][0]["link"]), ("", ""))
                self.assertNotIn("http", self.run_main("needs-you"))

    def test_the_title_comes_from_the_backlog_where_the_run_saved_none(self):
        self.save(title=None, url=False)
        self.backlog({"key": "1", "title": "From the backlog", "url": WORK_ITEM})
        found = self.listed()
        self.assertEqual((self.beside(found["decisions"]), self.beside(found["runs"])), ([("From the backlog", WORK_ITEM)],) * 2)
        self.assertIn("From the backlog", self.run_main("needs-you"))

    def test_a_markdown_path_and_a_line_break_print_on_one_line(self):
        self.save(title="one two", url="/notes/a\nfile.md")
        self.assertEqual(self.beside(self.listed()["decisions"]), [("one two", "/notes/a file.md")])
        self.assertIn("/notes/a file.md", self.run_main("needs-you"))

    def test_a_dropped_merge_and_a_red_base_have_a_title(self):
        self.backlog(prs=[{"url": PR, "title": "A change", "mine": True, "move": "done", "state": "approved", "number": 9, "repo": "r", "head": "abc", "updated": "2026-11-01T10:00:00Z"}])
        self.save(stands="finished", pr=OTHER_PR, title="The merged one")
        self.store.write(DROPPED, {PR: {"why": "A check failed.", "run": "", "told": True}})
        self.store.write(BASES, {OTHER_PR: {"repo": "r", "slug": "o/r", "branch": "main", "commit": "c", "files": [], "at": 1.0, "red": ["ci"], "red_at": 1.0, "done": True}})
        found = self.listed()
        self.assertEqual([(one["pr"], one["title"]) for one in [*found["dropped_merges"], *found["red_bases"]]], [(PR, "A change"), (OTHER_PR, "The merged one")])
        text = self.run_main("needs-you")
        self.assertIn("A change", text)
        self.assertIn("The merged one", text)

    def test_a_clash_and_an_untested_pair_have_the_title_of_each_pr(self):
        third = "https://github.com/o/r/pull/7"
        heads = {PR: "a", OTHER_PR: "b", third: "c"}
        for key, pr in enumerate((PR, OTHER_PR, third)):
            self.save(str(key), stands="finished", pr=pr, title=None)
        saved = {"mine": True, "move": "you", "state": "draft", "repo": "r", "updated": "2026-11-01T10:00:00Z"}
        self.backlog(prs=[saved | {"url": PR, "number": 9, "head": "a", "title": "The first\nchange"}, saved | {"url": OTHER_PR, "number": 8, "head": "b", "title": "The second change"}])
        pair, other = sorted((PR, OTHER_PR)), sorted((PR, third))
        self.store.write(merge_clash.STATE, {
            "green": heads,
            "pairs": {" ".join(pair): {"heads": {url: heads[url] for url in pair}, "files": ["a.md"], "first": PR, "apart": "", "below": []}},
            "untested": {" ".join(other): {"heads": {url: heads[url] for url in other}, "why": "git failed"}},
        })
        found = self.listed()
        self.assertEqual([(one["prs"], one["titles"]) for one in found["clashes"]], [(pair, ["The second change", "The first change"])])
        self.assertEqual([(one["prs"], one["titles"]) for one in found["untested"]], [(other, ["", "The first change"])])
        text = self.run_main("needs-you")
        self.assertIn(f"Merge {PR} first.\n          #8: The second change\n          #9: The first change\n", text)
        self.assertIn("git failed\n          #9: The first change\n", text)
        self.assertNotIn("#7:", text)

    def test_what_will_wait_tonight_has_its_title_and_link(self):
        self.save("1", at="ci", stands="working", pr=PR, cell="S-high")
        self.backlog({"key": "2", "title": "Queued work", "url": f"{WORK_ITEM}2", "size": "S", "risk": "high"})
        ahead = json.loads(self.run_main("needs-you", "--tonight", "--json"))["ahead"]
        self.assertEqual([(one["ref"], one["title"], one["link"]) for one in ahead], [("r/1", "Move the facts", WORK_ITEM), ("r/2", "Queued work", f"{WORK_ITEM}2")])
        text = self.run_main("needs-you", "--tonight")
        self.assertIn(f"  r/1: merge\n     Move the facts\n     {WORK_ITEM}\n     {PR}\n", text)
        self.assertIn(f"\n     Queued work\n     {WORK_ITEM}2\n", text)

    def ask(self, holds):
        card = self.tmp / "card.md"
        card.write_text(CARD.format(holds), encoding="utf-8")
        self.run_main("ask", str(card))
        return next(one for one in self.listed()["decisions"] if one["kind"] == "lead")

    def test_a_question_of_the_principal_has_the_link_of_the_one_thing_it_holds_up(self):
        self.save()
        found = self.ask("r/1 waits.")
        self.assertEqual((found["title"], found["link"]), ("Move the facts", WORK_ITEM))
        self.assertEqual(next(one for one in self.listed()["decisions"] if one["kind"] == "lead")["number"], found["number"])
        text = self.run_main("needs-you")
        self.assertEqual(text.count(WORK_ITEM), 1, text)

    def test_a_question_of_the_principal_on_none_or_several_has_no_link(self):
        self.save()
        self.save("2", url=f"{WORK_ITEM}2")
        for holds, link in ((f"the PR {PR}.", PR), ("r/1 and r/2.", ""), ("nothing.", "")):
            with self.subTest(holds=holds):
                self.store.write(asks.STATE, {"rows": {}})
                found = self.ask(holds)
                self.assertEqual(found["link"], link)

    def test_two_runs_give_the_same_numbers_and_the_link_is_no_part_of_them(self):
        chosen = random.Random(1736)
        for key in "1234":
            self.save(key, url=chosen.choice([WORK_ITEM, "", None, "/a.md"]), title=chosen.choice(["T", "a b", None]))
        first = self.listed()["decisions"]
        self.assertEqual([(one["number"], one["reference"]) for one in self.listed()["decisions"]], [(one["number"], one["reference"]) for one in first])
        for key in "1234":
            (self.store.folder(self.store.peek("r", key)) / "work-item.json").write_text(json.dumps({"work_item": {"url": f"{WORK_ITEM}{chosen.randint(2, 99)}"}}), encoding="utf-8")
        self.assertEqual([(one["number"], one["reference"]) for one in self.listed()["decisions"]], [(one["number"], one["reference"]) for one in first])
        for _ in range(100):
            fields = {"ask": chosen.choice(["A?", "B?"]), "ref": chosen.choice(["r/1", PR]), "title": chosen.choice(["T", ""])}
            plain = asks.Found("i", "stop", **fields)
            linked = asks.Found("i", "stop", **fields, link=str(chosen.random()), about=str(chosen.random()))
            self.assertEqual((linked.read, linked.reference), (plain.read, plain.reference))


if __name__ == "__main__":
    unittest.main()

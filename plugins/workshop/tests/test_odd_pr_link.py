"""A PR link has more than one spelling: features/merge_by_tick.md, "Shared holds"."""

import isolation  # noqa: F401
import random
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_merge_by_tick  # noqa: E402
from test_merge_by_tick import URL  # noqa: E402
from workshop import launch  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.engine_base import MERGES, one_spelling  # noqa: E402
from workshop.merging import hold  # noqa: E402
from fakes import Case, FakeSource  # noqa: E402

COMMANDS = ((launch.begin_review, "pr"), (launch.begin_reply, "reply"), (launch.begin_fix_ci, "ci"), (launch.begin_fix_conflict, "conflict"))


def any_case(rng, text):
    return "".join(rng.choice((c.lower(), c.upper())) for c in text)


def spelled(rng, number=9, slug="o/r", cased=True):
    """A random spelling of one PR's link."""
    host = rng.choice(("", "www.")) + "github.com"
    return f"https://{any_case(rng, host)}{rng.choice(('', ':443'))}/{any_case(rng, slug) if cased else slug}/pull/{'0' * rng.randrange(3)}{number}{rng.choice(('', '/'))}"


class Fixture(test_merge_by_tick.Lands):
    """test_merge_by_tick's finished run and its green PR, with none of its tests."""


for _name in dir(test_merge_by_tick.Lands):
    if _name.startswith("test_"):
        setattr(Fixture, _name, None)


class Holds(Fixture):
    def answer(self):
        return hold(self.engine, self.cfg(), URL, "a1")

    def same_for_any_spelling(self, run, expected):
        rng = random.Random(1514)
        for link in [URL, *(spelled(rng) for _ in range(40))]:
            with self.subTest(link=link):
                run.pr = link
                self.engine.save(run)
                self.assertEqual(self.answer(), expected)

    def test_a_run_at_work(self):
        self.same_for_any_spelling(self.other("DE-7", stands="working"), ("held", "DE-7 isn't finished with it"))

    def test_the_run_that_delivered_it(self):
        self.same_for_any_spelling(self.run_, ("", ""))

    def test_a_run_that_only_offers_the_merge(self):
        offer = self.other("rev-9", independent=True, offered=True, stands="wait", read_head="a1")
        (self.engine.store.files(offer) / MERGES).write_text(f"{URL}\n", encoding="utf-8")
        self.same_for_any_spelling(offer, ("", ""))

    def test_an_offer_holds_nothing_where_the_first_run_has_another_case(self):
        offer = self.other("rev-9", independent=True, offered=True, stands="wait", read_head="a1")
        (self.engine.store.files(offer) / MERGES).write_text(f"{URL}\n", encoding="utf-8")
        self.run_.pr = "https://github.com/O/R/pull/9"
        self.engine.save(self.run_)

        def origin_is_lower_case(cfg, url):
            if "/o/r/" not in url:
                raise KeyError(url)
            return "repo", "9"

        with mock.patch("workshop.merging.repo_of", origin_is_lower_case):
            self.assertEqual(self.answer(), ("", ""))

    def test_a_run_whose_ai_review_was_passed_by_hand(self):
        fix = self.other("ci-9", fixing=True, replied=True)
        self.engine.store.event(fix, "overridden", step="ai-review", note="ok")
        self.same_for_any_spelling(fix, ("leave", "its ai-review was passed by hand"))

    def test_a_run_on_another_pr_adds_no_hold(self):
        rng, run = random.Random(9), self.other("DE-7", stands="working")
        for number in (1, 90, 99, 909):
            run.pr = spelled(rng, number)
            self.engine.save(run)
            with self.subTest(link=run.pr):
                self.assertEqual(self.answer(), ("", ""))


class Rewrite(unittest.TestCase):
    def test_rewriting_a_rewritten_link_changes_nothing(self):
        rng = random.Random(1514)
        for _ in range(500):
            link = rng.choice((spelled(rng), "https://x.test/o/r/pull/09", "not a link")) + "/" * rng.randrange(3)
            with self.subTest(link=link):
                once = one_spelling(link, [])
                self.assertEqual(one_spelling(once, []), once)


class PrSource(FakeSource):
    def details(self, key):
        return {"baseRefName": "main"}


class Commands(Case):
    def setUp(self):
        super().setUp()
        self.cfg = {"repos": {"repo": {"path": str(self.root)}}}
        source = mock.Mock(return_value=PrSource())
        self.origin = mock.Mock(return_value="o/r")
        patches = [mock.patch("workshop.launch.github_repo", self.origin), mock.patch("workshop.launch.tag_cell", return_value=""), mock.patch("workshop.launch.fix_ladder", return_value=([], 0.0)), mock.patch.object(Engine, "advance", lambda engine, run: run)]
        patches += [mock.patch(f"workshop.launch.{name}", source) for name in ("PullRequestSource", "ReplySource", "CiSource")]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def saved(self, begin, link):
        run = begin(self.engine, self.cfg, link)
        found = (run.key, self.engine.store.load("repo", run.key).pr)
        self.engine.store.path("repo", run.key).unlink()
        return found

    def test_each_command_saves_the_plain_spelling_and_names_the_run_by_it(self):
        for begin, kind in COMMANDS:
            for link in ("https://github.com/o/r/pull/09", "https://www.github.com/o/r/pull/9", f"{URL}/", URL):
                with self.subTest(begin=begin.__name__, link=link):
                    self.assertEqual(self.saved(begin, link), (f"{kind}-9", URL))

    def test_each_command_takes_any_spelling_of_owner_and_repo_in_any_case(self):
        rng = random.Random(1514)
        for case in range(60):
            slug = any_case(rng, "own/repo")
            self.origin.return_value = slug
            link = spelled(rng, slug=slug, cased=False)
            begin, kind = COMMANDS[case % len(COMMANDS)]
            with self.subTest(begin=begin.__name__, link=link):
                self.assertEqual(self.saved(begin, link), (f"{kind}-9", f"https://github.com/{slug}/pull/9"))


if __name__ == "__main__":
    unittest.main()

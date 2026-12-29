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
from workshop.engine_base import DROPPED, MERGES, MERGING, one_spelling  # noqa: E402
from workshop.merging import back_to_draft, finish_merges, hold, key_of, land_now, merge, merged_by_tick, read_by_name, went_back  # noqa: E402
from fakes import Case, FakeSource  # noqa: E402

COMMANDS = ((launch.begin_review, "pr"), (launch.begin_reply, "reply"), (launch.begin_fix_ci, "ci"), (launch.begin_fix_conflict, "conflict"))
UNREADABLE = ("", "not a link", "o/r#9", "https://github.com/o/r/pulls/9", "https://github.com/o/r/pull/9x")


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


def a_link(rng):
    """A link, and the repo and number it is for, or None where it can't be read."""
    if not rng.randrange(4):
        return rng.choice(UNREADABLE), None
    pr = rng.choice(("o/r", "o/r", "o/other", "x/r")), rng.choice((9, 9, 90, 99))
    return spelled(rng, pr[1], pr[0]), pr


class Places(Fixture):
    """The places that match a run to a PR for a saved merge."""

    def matches(self, url):
        """Whether each place takes self.run_ to be a run on url."""
        mine = self.run_.key
        self.change(opened=True)
        back_to_draft(self.engine, url)
        put_back = not self.engine.store.load("repo", mine).opened
        with mock.patch.object(self.engine, "land") as land:
            land_now(self.engine, url)
        self.change(stands="working")
        ended = went_back(self.engine, {"isDraft": False}, url, "", "")
        self.change(stands="finished")
        named = read_by_name(self.engine, self.cfg(), url, {"baseRefName": "main"})[3:]
        key = key_of(self.engine, url)
        self.other("AA-9", fixing=True, pr=url)  # merged_by_tick() falls back to this one, as it sorts before DE-1
        merged_by_tick(self.engine, "repo", url, "")
        self.engine.store.path("repo", "AA-9").unlink()
        return {"key_of": key == mine, "read_by_name": "feature" in named, "back_to_draft": put_back, "land_now": land.called, "merged_by_tick": self.kinds("merged_by_tick")[-1]["key"] == mine, "went_back": bool(ended)}

    def test_a_run_matches_the_same_pr_or_the_same_text_and_nothing_else(self):
        rng = random.Random(1549)
        self.change(branch="feature")
        for _ in range(200):
            (saved, its), (url, asked) = a_link(rng), a_link(rng)
            if not rng.randrange(3):
                url, asked = (spelled(rng, its[1], its[0]), its) if its and rng.randrange(2) else (saved, its)
            expected = bool(saved) and (saved == url or its is not None and its == asked)
            self.change(pr=saved)
            with self.subTest(saved=saved, url=url):
                found = self.matches(url)
                self.assertEqual(found, dict.fromkeys(found, expected))

    def test_plain_links_get_the_answers_the_text_match_gave(self):
        rng = random.Random(1549)

        def plain():
            return f"https://github.com/{rng.choice(('o/r', 'o/other'))}/pull/{rng.choice((9, 90))}"

        for case in range(100):
            url = plain()
            for key in ("DE-1", "DE-2", "DE-3"):
                over, flags = rng.choice(("", "", "", "closed")), {name: not rng.randrange(4) for name in ("fixing", "independent", "reviewing", "opened")}
                self.other(key, branch=key, pr=rng.choice((url, plain(), "")), stands=rng.choice(("finished", "working", "stop")), left_as=over, **flags)
            runs = self.engine.store.all()
            on_it = [r for r in runs if r.pr == url]  # the old match
            first = next((r.key for r in on_it), "merge")
            delivery = next((r.key for r in on_it if not (r.on_a_pr or r.independent)), first)
            worker = next((r.key for r in on_it if r.stands == "working" and not r.reviewing), "")
            done = next((r.key for r in on_it if r.stands == "finished" and not r.over), "")
            put_back = {r.key for r in on_it if self.engine.delivered(r) and r.opened}
            with self.subTest(case=case, url=url):
                self.assertEqual(key_of(self.engine, url), first)
                self.assertEqual(read_by_name(self.engine, self.cfg(), url, {"baseRefName": "main"})[3:], tuple(r.branch for r in on_it))
                self.assertEqual(went_back(self.engine, {"isDraft": False}, url, "", ""), f"Your go ended, as {worker} is working on the PR." if worker else "")
                with mock.patch.object(self.engine, "land") as land:
                    land_now(self.engine, url)
                self.assertEqual([call.args[0].key for call in land.call_args_list], [done] if done else [])
                merged_by_tick(self.engine, "repo", url, "")
                self.assertEqual(self.kinds("merged_by_tick")[-1]["key"], delivery)
                back_to_draft(self.engine, url)
                self.assertEqual({r.key for r in runs if r.opened and not self.engine.store.load("repo", r.key).opened}, put_back)

    def test_a_review_the_listing_run_and_the_awaited_fix_dont_end_the_go(self):
        odd, pr = "https://www.github.com/O/R/pull/09/", {"isDraft": False}
        self.other("rev-9", stands="working", pr=odd, reviewing=True)
        self.assertEqual(went_back(self.engine, pr, URL, "", ""), "")
        self.other("ci-9", stands="working", pr=odd)
        for listed, fixing in (("ci-9", ""), ("repo/ci-9", ""), ("", "ci-9")):
            with self.subTest(listed=listed, fixing=fixing):
                self.assertEqual(went_back(self.engine, pr, URL, listed, fixing), "")
        self.assertEqual(went_back(self.engine, pr, URL, "", ""), "Your go ended, as ci-9 is working on the PR.")

    def test_a_run_saved_on_another_spelling_ends_your_go_at_the_next_look(self):
        self.engine.person = True
        merge(self.engine, self.cfg(), URL)  # a draft, so your go waits for its checks
        self.other("DE-7", stands="working", pr="https://github.com/o/r/pull/09")
        self.waited()
        self.assertEqual((self.merged, self.engine.store.read(MERGING)), ([], {}))
        self.assertEqual(self.engine.store.read(DROPPED)[URL]["why"], "Your go ended, as DE-7 is working on the PR.")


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

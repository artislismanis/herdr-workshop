"""A stopped run loads the runs for its card only where its `merges.md` has a PR link."""

import isolation  # noqa: F401
import json
import random
import shutil
import unittest
from unittest import mock

import test_asks
from workshop import stopcards
from workshop.engine_base import MERGE_HEADS, MERGES, listed_prs, merge_heads
from workshop.store import Store

STOPS = ({}, {"stands": "wait", "step": 1, "reason": "Accept the plan?"}, {"reason": test_asks.CARD})


def heads_before(engine, run):
    folder = engine.store.files(run)
    heads = merge_heads(folder)
    return tuple(f"#{url.rsplit('/', 1)[-1]} {'at ' + heads[url][:7] if heads.get(url) else 'with no commit recorded, so it asks again'}" for url in listed_prs(folder, engine.store.all()))


class ListedHeads(unittest.TestCase):
    setUp, save, run_main, listed = test_asks.Listed.setUp, test_asks.Listed.save, test_asks.Listed.run_main, test_asks.Listed.listed

    def write(self, run, name, text):
        (self.store.files(run) / name).write_text(text, encoding="utf-8")

    def loads(self, act):
        with mock.patch.object(Store, "all", autospec=True, side_effect=Store.all) as all_runs:
            found = act()
        return all_runs.call_count, found

    def test_a_folder_that_lists_no_prs_loads_no_run(self):
        run, engine = self.save(), mock.Mock(store=self.store)
        for text in (None, "Nothing to merge, see #7.\n"):
            with self.subTest(text):
                if text:
                    self.write(run, MERGES, text)
                self.assertEqual(self.loads(lambda: stopcards.listed_heads(engine, run)), (0, ()))

    def test_one_list_of_decisions_loads_the_runs_as_often_with_12_stopped_as_with_1(self):
        for stop in STOPS:
            with self.subTest(stop):
                for saved in (self.store.root / "runs").glob("*"):
                    shutil.rmtree(saved) if saved.is_dir() else saved.unlink()
                self.save("1", **stop)
                one, found = self.loads(self.listed)
                self.assertEqual(len(found), 1)
                for key in range(2, 13):
                    self.save(str(key), **stop)
                many, found = self.loads(self.listed)
                self.assertEqual((many, len(found)), (one, 12))

    def test_a_card_says_each_listed_pr_and_its_head(self):
        self.save("2", stands="finished", pr="https://github.com/Own/Repo/pull/7")
        run = self.save()
        self.write(run, MERGES, "https://github.com/own/repo/pull/7\nhttps://github.com/own/repo/pull/8\n")
        self.write(run, MERGE_HEADS, json.dumps({"https://github.com/Own/Repo/pull/7": "abc1234def"}))
        engine = mock.Mock(store=self.store, choices=lambda run: ([], "", "retry"))
        lines = ("#7 at abc1234", "#8 with no commit recorded, so it asks again")
        self.assertEqual(stopcards.listed_heads(engine, run), lines)
        self.assertLessEqual(set(lines), {line for card in stopcards.plain_cards(engine, run) for line in card.context})

    def test_old_and_new_code_give_the_same_lines(self):
        pick = random.Random(1598)
        cased = lambda word: "".join(pick.choice((letter.lower(), letter.upper())) for letter in word)
        link = lambda: f"https://github.com/{cased('own')}/{cased(pick.choice(('repo', 'other')))}/pull/{'0' * pick.randint(0, 1)}{pick.randint(1, 3)}{pick.choice(('', '/'))}"
        run, engine = self.save(), mock.Mock(store=self.store)
        for case in range(200):
            self.save("2", stands="finished", pr=pick.choice(("", link().rstrip("/"))))
            listed = pick.choice((None, "\n".join(pick.choice((link(), "see #7", "https://github.com/own/repo", "")) for _ in range(pick.randint(0, 4)))))
            (self.store.files(run) / MERGES).unlink(missing_ok=True)
            if listed is not None:
                self.write(run, MERGES, listed)
            saved = listed_prs(self.store.files(run), self.store.all())
            self.write(run, MERGE_HEADS, json.dumps({url: f"{case:07x}ff" for url in saved if pick.random() < 0.5}))
            with self.subTest(case, listed=listed):
                self.assertEqual(stopcards.listed_heads(engine, run), heads_before(engine, run))


if __name__ == "__main__":
    unittest.main()

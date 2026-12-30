"""The tick, the board, `workshop page` and `workshop up-next` give one order. With no links it is the order of each queue, priority first."""

import isolation  # noqa: F401
import contextlib
import io
import random
import re
import unittest
from unittest import mock

from test_blocking import STEPS, World
from workshop import tick
from workshop.board import BACKLOG, NOW, Board
from workshop.engine_base import QUEUE
from workshop.features import page, queue_order
from workshop.engine import Stop
from workshop.launch import begin
from workshop.store import SNAPSHOT

REPOS = ("r", "s")


class Orders(World):
    def setUp(self):
        super().setUp()
        self.cfg = {"repos": {name: dict(self.table) for name in REPOS}, "max_active": 99}

    def made_up(self, made, linked):
        """Saved facts for two repos: a queue with its places and labels, and with `linked` some links and the runs of a few blockers."""
        for path in (self.store.root / "runs").glob("*.json"):
            path.unlink()
        repos, places = {}, {}
        for name in REPOS:
            keys = [str(n) for n in made.sample(range(1, 30), made.randint(0, 8))]
            items = [{"key": key, "title": f"Title {key}", "column": "queued", "url": ""} | ({"priority": True} if made.random() < 0.3 else {}) for key in keys]
            links = {key: [{"key": other, "title": ""} for other in made.sample(keys, made.randint(1, 2))] for key in made.sample(keys, len(keys) // 2) if len(keys) > 1} if linked else {}
            repos[name] = {"polled_at": 1.0, "error": "", "items": items, "links": links}
            places[name] = made.sample(keys, made.randint(0, len(keys)))
            for key in made.sample(keys, min(len(keys), made.randint(0, 2))) if linked else []:
                self.run_of(key, repo=name, **made.choice([{}, {"merged_by": "me"}]))
        self.store.write(SNAPSHOT, {"repos": repos, "prs": {"polled_at": 1.0, "error": "", "items": []}})
        self.store.write(QUEUE, places)
        return repos

    def of_tick(self):
        saved = self.store.read(SNAPSHOT)["repos"]

        def source(name, repo, jira):
            return mock.Mock(ready=lambda: [item["key"] for item in saved[name]["items"]], failed={})

        with mock.patch.object(tick, "make_source", source):
            turns, _ = tick.in_turn(self.engine, self.cfg, {})
        return [f"{name}/{key}" for name, _, keys in turns for key in keys if not self.store.exists(name, key)]

    def shown(self, tab):
        board = Board(self.engine, self.cfg, lambda: 500.0)
        board.tab = tab
        return [line.text for line in board.listing(200)]

    def of_board(self):
        return [found[1] for text in self.shown(BACKLOG) if (found := re.match(r" +\d+(?:st|nd|rd|th)  ([rs]/\d+) ", text))]

    def test_the_four_give_one_order_from_the_same_saved_facts(self):
        made = random.Random(862)
        for case in range(40):
            with self.subTest(case=case):
                self.made_up(made, linked=True)
                order = self.of_tick()
                self.assertEqual(self.of_board(), order)
                self.assertEqual(page.start_order(self.engine, self.cfg), order)
                self.assertEqual([one["work_item"] for one in queue_order.up_next(self.engine, self.cfg)], order)
                self.assertEqual([found[1] for text in self.shown(NOW) if (found := re.match(r"   ([rs]/\d+) ", text))], order[:3])

    def test_with_no_links_the_order_is_the_one_of_each_queue_with_priority_first(self):
        """Old and new code agree. `old` is the order as each of the three worked it out before links."""
        made = random.Random(1)

        def old(repos, places):
            first, rest = [], []
            for name in REPOS:
                keys = sorted((item["key"] for item in repos[name]["items"]), key=lambda key: places[name].index(key) if key in places[name] else len(places[name]))
                ahead = {item["key"] for item in repos[name]["items"] if item.get("priority")}
                first += [f"{name}/{key}" for key in keys if key in ahead]
                rest += [f"{name}/{key}" for key in keys if key not in ahead]
            return first + rest

        for case in range(60):
            with self.subTest(case=case):
                repos = self.made_up(made, linked=False)
                want = old(repos, self.store.read(QUEUE))
                self.assertEqual((self.of_tick(), self.of_board(), page.start_order(self.engine, self.cfg)), (want, want, want))


class Shown(World):
    def setUp(self):
        super().setUp()
        for number, blockers in ((5, [6]), (6, [5]), (7, [8]), (10, [11]), (11, [12]), (12, [10])):
            self.github.add(number, *blockers)
        self.github.add(8, labels=("ai-claimed",), title="The blocker")
        self.run_of(8, stands="stop")
        self.look()

    def rows(self, tab=BACKLOG):
        board = Board(self.engine, self.cfg, lambda: 500.0)
        board.tab = tab
        return "\n".join(line.text for line in board.listing(200))

    def test_the_board_names_the_blocker_its_step_and_both_of_a_ring(self):
        rows = self.rows()
        self.assertRegex(rows, r"r/7 .*waits for #8 The blocker \(at build\)")
        for number, other in ((5, 6), (6, 5)):
            self.assertRegex(rows, rf"r/{number} .*#5 and #6 block each other\. Waits for #{other} Title {other} \(has not started\)")
        for number in (10, 11, 12):
            self.assertRegex(rows, rf"r/{number} .*#10, #11 and #12 block each other\.")
        self.assertNotIn("skipped:", rows)
        self.assertEqual(self.tick(), [])
        self.assertNotIn("skipped:", self.rows())

    def test_an_opened_row_and_status_and_the_page_say_the_same(self):
        said = "waits for #8 The blocker (at build)"
        board = Board(self.engine, self.cfg, lambda: 500.0)
        board.tab = BACKLOG
        self.assertIn(f"Skipped: {said}", "\n".join(line.text for line in board.story(("#work-item", "r/7"), 200)))
        self.assertEqual(self.status()["r/7"], said)
        self.assertIn(f"Not started: {said}", page.write(self.engine, self.cfg).read_text(encoding="utf-8"))


class ByHand(World):
    def setUp(self):
        super().setUp()
        self.github.add(1, labels=("ai-claimed",))
        self.github.add(2, 1)
        for patch in (mock.patch("workshop.sources.run", lambda *a, **k: ""), mock.patch.object(self.engine.tools, "identity_ok", return_value=True)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_a_start_by_hand_gives_the_answer_of_the_tick_on_a_merged_blocker(self):
        self.run_of(1, steps=STEPS)
        with self.assertRaisesRegex(Stop, r"^2: blocked by #1\.$"), contextlib.redirect_stdout(io.StringIO()):
            begin(self.engine, self.cfg, "r", "2")
        self.run_of(1, merged_by="me")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(begin(self.engine, self.cfg, "r", "2").key, "2")


if __name__ == "__main__":
    unittest.main()

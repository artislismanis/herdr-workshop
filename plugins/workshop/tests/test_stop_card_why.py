import isolation  # noqa: F401
import json
import random
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_asks  # noqa: E402
from workshop import short, stopcards  # noqa: E402
from workshop.board import Board  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.engine_base import COMMITTED_SECRET  # noqa: E402

BARE = "It waits for you at"
AGENT = "build asks: Ask: Which table holds widgets?\nWhy now: Two could.\nOption 1: The old one.\nOption 2: A new one.\nRecommendation: 1, it is read.\n"
WORDS = "widget table migration report build check again token passing fault".split()
SEEDS = range(60)


def said(rng, most):
    return " ".join(rng.choice(WORDS) for _ in range(rng.randint(1, most)))


class Why(test_asks.Listed):
    def setUp(self):
        super().setUp()
        engine = mock.Mock(store=self.store, tools=mock.Mock(), **{"queue_place.return_value": 0, "reviewable.return_value": False, "review_ready.return_value": False, "delivered.return_value": False, "handover.return_value": "", "budget.return_value": None})
        engine.choices = lambda found: Engine.choices(engine, found)
        engine.targets = lambda found: Engine.targets(engine, found)
        self.engine = engine

    def report(self, run, text, name="verify.md"):
        path = self.store.files(run) / name
        path.write_text(text, encoding="utf-8")
        return path

    def named(self, key="1", text="", name="verify.md", stands="stop", **fields):
        """A stop whose reason names a report of its run."""
        path = self.store.files(self.save(key, stands=stands, **fields)) / name
        path.write_text(text, encoding="utf-8")
        return self.stop(key, stands=stands, reason=f"verify failed. See {path}.", **fields)

    def look(self, run, suggest, **more):
        """What the Operator saved on the stop or question the run is at."""
        count = {"wait_count": self.held(run, "wait")} if run.stands == "wait" else {"stop_count": self.held(run, "stop")}
        (self.store.files(run) / "operator.json").write_text(json.dumps({"question": run.reason, "answer": "", "rule": "", "suggest": suggest, **count, **more}), encoding="utf-8")

    def held(self, run, kind):
        return sum(e.get("held_as") == kind for e in self.store.events(run))

    def cards(self, run):
        return stopcards.cards(self.engine, run)

    def shorts(self, run):
        return short.of_cards(self.cards(run), False)

    def why(self, run):
        return [line for one in self.shorts(run) for line in (*one.why, *one.background)]

    def test_a_stop_or_gate_with_a_one_line_reason_names_no_step_as_its_reason(self):
        for key, stands, step in (("1", "stop", 2), ("2", "wait", 1)):
            run = self.stop(key, stands=stands, step=step, reason="Accept the plan?")
            self.assertEqual([line for card in self.cards(run) for line in card.context if BARE in line], [])
            self.assertEqual(self.why(run), [])

    def test_a_named_report_gives_the_first_two_lines_of_what_it_needs(self):
        run = self.named(text="# Report\n\n## Needs you\n\n- Pick a table.\n\n- Grant the role.\n- A third line.\n\nVERDICT: BLOCKED\n")
        self.assertEqual(self.why(run), ["Pick a table.", "Grant the role."])

    def test_a_named_report_with_no_such_part_says_so(self):
        for text in ("Nothing to see.\n", "## Needs you\n\nNone.\n", ""):
            run = self.named(text=text)
            self.assertEqual(self.why(run), ["verify.md does not say what is needed."], text)

    def test_a_report_outside_the_folder_of_the_run_is_not_read(self):
        outside = self.tmp / "other.md"
        outside.write_text("## Needs you\n\nSomeone else's words.\n", encoding="utf-8")
        folder = self.store.files(self.save())
        (folder / "link.md").symlink_to(outside)
        for path in (outside, folder / "link.md"):
            run = self.stop(reason=f"verify failed. See {path}.")
            self.assertEqual(self.why(run), [], path)

    def test_a_token_in_a_report_is_hidden(self):
        token = "ghp_" + "a1B2" * 9
        run = self.named(text=f"## Needs you\n\nRotate {token} now.\n")
        self.assertNotIn(token, " ".join(line for card in self.cards(run) for line in card.context))

    def test_advice_shows_on_a_stop_and_on_an_agent_question(self):
        stop = self.stop("1")
        self.look(stop, "Run it again.")
        asked = self.stop("2", stands="wait", reason=AGENT)
        self.look(asked, "Take the old one.")
        self.assertEqual(self.why(stop), ["The Operator: Run it again."])
        self.assertIn("The Operator: Take the old one.", self.why(asked))

    def test_advice_from_an_older_stop_does_not_show(self):
        run = self.stop()
        self.look(run, "Run it again.")
        self.assertEqual(self.why(self.stop()), [])

    def test_advice_and_the_card_of_an_older_question_do_not_show(self):
        card = "Ask: Which one now?\nWhy now: Sharper.\nOption 1: The old one.\nOption 2: A new one.\nRecommendation: 1, it is read.\n"
        run = self.stop(stands="wait", reason=AGENT)
        self.look(run, "Take the old one.", card=card)
        self.assertEqual(self.shorts(run)[0].ask, "Which one now?")
        again = self.stop(stands="wait", reason=AGENT)
        self.assertEqual(self.shorts(again)[0].ask, "Which table holds widgets?")
        self.assertNotIn("The Operator: Take the old one.", self.why(again))

    def test_a_question_look_saves_which_wait_it_saw(self):
        from workshop import operator

        run = self.stop(stands="wait", step=2, reason="Which table?")
        self.engine.store = self.store
        self.engine.clock.return_value = 1.0
        self.engine.tools.claude.return_value = {"result": '{"suggest": "The old one."}', "usd": 0.1, "model": "m", "turns": 1, "tokens_in": 1, "tokens_out": 1, "minutes": 0.1}
        with mock.patch.object(operator, "set_aside", lambda *_: False):
            seen = operator.consult(self.engine, run, {})
        self.assertEqual((seen["suggest"], seen["wait_count"]), ("The old one.", 1))

    def test_a_guard_stop_has_no_advice_and_no_report_text(self):
        run = self.named(text="## Needs you\n\nTrust me.\n", hooks_pending=["abc"])
        self.look(run, "Go on, it is safe.")
        self.assertEqual([line for card in self.cards(run) for line in card.context], [])

    def test_long_report_lines_and_long_advice_stay_in_the_limit_with_the_advice(self):
        long = " ".join(["word"] * 80)
        run = self.named(text=f"## Needs you\n\nFirst {long}\nSecond {long}\n")
        self.look(run, f"Advice {long}")
        [one] = self.shorts(run)
        self.assertLessEqual(len(" ".join((one.ask, *one.why, *one.background)).split()), short.LIMIT)
        self.assertTrue(one.why[0].startswith("First word"), one.why)
        self.assertTrue(one.why[1].startswith("The Operator: Advice word"), one.why)
        self.assertFalse([line for line in one.background if line.startswith("Second")])
        self.assertIn(f"Second {long}", one.whole)

    def test_needs_you_gives_the_reason_and_advice_of_the_board_card(self):
        run = self.named(text="## Needs you\n\nPick a table.\n")
        self.look(run, "Run it again.")
        board = Board(self.engine, {"repos": {}}, lambda: 500.0)
        board.reload()
        board.press(ord("a"))
        listed = self.only()
        self.assertEqual(listed["why_now"], [*board.asking.short.why])
        self.assertEqual(listed["why_now"], ["Pick a table.", "The Operator: Run it again."])

    def test_a_guard_stop_never_shows_advice_or_report_text(self):
        guards = ({"hooks_pending": ["abc"]}, {"reason_code": "rule", "secret": True})
        for seed in SEEDS:
            with self.subTest(seed=seed):
                rng = random.Random(seed)
                key = f"g{seed}"
                secret = rng.choice(guards).get("secret")
                folder = self.store.files(self.save(key))
                (folder / "verify.md").write_text(f"## Needs you\n\nREPORT {said(rng, 30)}\n", encoding="utf-8")
                reason = f"verify {COMMITTED_SECRET}: .env. See {folder / 'verify.md'}." if secret else f"Hooks changed. See {folder / 'verify.md'}."
                run = self.stop(key, reason=reason, **({} if secret else {"hooks_pending": ["abc"]}))
                self.look(run, f"ADVICE {said(rng, 30)}", card=f"Ask: ADVICE {said(rng, 5)}?")
                for card in self.cards(run):
                    drawn = " ".join((card.question, *card.context, *(label for label, _, _ in card.options)))
                    self.assertNotRegex(drawn, "REPORT|ADVICE")

    def test_advice_shows_only_from_the_look_at_the_current_stop(self):
        for seed in SEEDS:
            with self.subTest(seed=seed):
                rng = random.Random(seed)
                key, looked, now = f"a{seed}", None, None
                for turn in range(rng.randint(1, 5)):
                    stands = rng.choice(("stop", "wait"))
                    now = self.stop(key, stands=stands, reason=AGENT if stands == "wait" else "verify failed.")
                    if rng.random() < 0.5:
                        looked = turn
                        self.look(now, f"ADVICE{turn}")
                shown = [line for line in self.why(now) if "ADVICE" in line]
                self.assertEqual(shown, [f"The Operator: ADVICE{turn}"] if looked == turn else [])

    def test_every_card_stays_in_the_word_limit(self):
        for seed in SEEDS:
            with self.subTest(seed=seed):
                rng = random.Random(seed)
                key = f"w{seed}"
                text = "## Needs you\n\n" + "".join(f"{said(rng, 60)}\n" for _ in range(rng.randint(0, 3)))
                stands = rng.choice(("stop", "wait"))
                run = self.named(key, text=text, stands=stands, step=rng.choice((1, 2)))
                if rng.random() < 0.8:
                    self.look(run, said(rng, 90))
                for one in self.shorts(run):
                    drawn = " ".join((one.ask, one.holds, *one.why, *one.background, *one.after))
                    self.assertLessEqual(len(drawn.split()), short.LIMIT)


if __name__ == "__main__":
    unittest.main()

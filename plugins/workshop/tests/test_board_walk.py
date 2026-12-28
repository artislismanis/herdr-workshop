"""`D` walks through the open questions, one card at a time: features/walk.md."""

import isolation  # noqa: F401
import collections
import curses
import random
import re
import unittest
from unittest import mock

from board_acceptance_world import DELIVERY, NOW, WIDTH, World, joined_note, url
from test_board_keys import Screen
from test_card import GOOD

from workshop.board import Board
from workshop.boardview import files_name
from workshop.features import walk
from workshop.stopcards import Ask

QUESTION, TWO, OTHER = f"Dev asks: {GOOD}", f"Dev asks: {GOOD}{GOOD}", f"Dev asks: {GOOD.replace('widgets', 'gadgets')}"
D, S, Z, A, ENTER, ESC, TAB = ord("D"), ord("s"), ord("z"), ord("a"), 10, 27, 9
KEYS = (ENTER, ENTER, ENTER, S, Z, ESC, D, D, A, TAB, curses.KEY_UP, curses.KEY_DOWN, ord("x"), ord("2"))
MERGES = {"merge", "merge-listed"}
CARD = "Ask: Which table holds widgets?\nWhy now: Two could.\nOption 1: The old one.\nOption 2: A new one.\nRecommendation: 2, it keeps them apart.\nHolds up: r/9 waits.\n"


class Walked(World):
    def setUp(self):
        super().setUp()
        self.ran, self.tools.workshop = [], lambda *args: self.ran.append(args) or ""
        threads = mock.patch("workshop.board.threading.Thread")  # a command waits in the queue until `drain`
        threads.start()
        self.addCleanup(threads.stop)

    def asked(self, *keys, reason=QUESTION, **fields):
        for at, key in enumerate(keys):
            self.add(key, **{"quiet": 9.0 - at, "stands": "wait", "reason": reason, **fields})

    def principal(self):
        (self.tmp / "card.md").write_text(CARD, encoding="utf-8")
        code, out = self.cli("ask", str(self.tmp / "card.md"))
        self.assertEqual(code, 0)
        return re.search(r"\d+", out)[0]

    def merges(self, key, listed=True):
        path = self.store.files(self.store.load("r", key)) / "merges.md"
        path.write_text(url(int(key)) + "\n", encoding="utf-8") if listed else path.unlink(missing_ok=True)

    def walking(self):
        board = self.board()
        board.press(D, WIDTH)
        return board

    def press(self, board, *keys):
        """Each key a while after the last, so no card still ignores `enter`."""
        for key in keys:
            self.now += 2
            board.press(ord(key) if isinstance(key, str) else key, WIDTH)

    def drain(self, board):
        with mock.patch.object(board, "catch_up"):
            board.work_through()
        board.carry_on()

    def on(self, board):
        return board.asking and board.asking.key

    def number(self, board, key):
        return next(str(one.number) for one in board.decisions if one.run and f"r/{one.run.key}" == key)

    def group(self, board, key):
        return board.standing().row_of(("r", key)).group

    def answered(self):
        return [e for e in self.store.history() if e.get("what") == "answered"]

    def sent(self, board):
        return [args[:2] for args in board.pending]


class TheWalk(Walked):
    def test_d_walks_the_tab_in_the_order_of_tab(self):
        self.asked("101", "102")
        self.asked("103", reason="Stuck.", stands="stop", step=1)
        number = self.principal()
        self.pr(7)
        for tab, size in ((NOW, 4), (DELIVERY, 3)):
            board = self.board()
            board.tab = tab
            board.picked = next(line.ref for line in board.listing(WIDTH) if line.ref and line.ref[0] in ("r", "#ask"))
            self.press(board, A)
            tabbed = [self.on(board)]
            for _ in range(size - 1):
                self.press(board, TAB)
                tabbed.append(self.on(board))
            self.press(board, ESC, D)
            self.assertEqual(([place.key for place in board.walking.places], number in tabbed), (tabbed, tab == NOW))

    def test_the_card_counts_has_the_number_and_names_its_keys(self):
        self.asked("101", "102")
        board = self.walking()
        for at, key in ((1, "r/101"), (2, "r/102")):
            for text in (f"─ Decision {at} of 2 ", f"{self.number(board, key)}  Store widgets in the existing table?", "1-3 pick    enter send and go to the next", "s skip    z later    esc stop"):
                self.assertIn(text, joined_note(board))
            self.press(board, ENTER)
        self.press(board, D, Z)
        self.assertIn("up and down pick    enter snooze and go to the next    esc stop", joined_note(board))
        self.press(board, ESC, D, "x")
        self.assertIn("up arrow, then s skip and z later    esc stop", joined_note(board))
        self.assertEqual(walk.key_lines(Ask("r/1", "?", (), (), "Say", "answer"), 0, False), ["enter send and go to the next    esc stop"])

    def test_enter_sends_opens_the_next_at_once_and_ends_on_the_list(self):
        self.asked("101", "102")
        board = self.board()
        board.enter(("r", "101"))
        self.press(board, D, ENTER)
        self.assertEqual((self.on(board), self.sent(board), self.ran), ("r/102", [("answer", "r/101")], []))
        self.press(board, *"in a view", ENTER)
        self.assertEqual((board.pending[1][1:], board.asking, board.walking, board.open), (("r/102", "in a view"), None, None, None))

    def test_each_card_after_the_first_ignores_enter_for_a_second(self):
        self.asked("101", reason=TWO)
        self.asked("102", "103", "104")
        board = self.walking()
        board.press(ENTER, WIDTH)  # the first takes it at once
        for key, then in (("r/101", ENTER), ("r/102", S), ("r/103", ENTER)):
            card = board.asking
            for _ in range(2):
                self.now += 0.6
                board.press(ENTER, WIDTH)
            self.assertEqual((board.asking is card, self.on(board)), (True, key))
            self.press(board, then)
        board.press(ENTER, WIDTH)
        self.assertEqual(self.on(board), "r/104")

    def test_s_leaves_the_question_open_and_keeps_a_draft(self):
        self.asked("101", "102")
        board = self.walking()
        self.press(board, *"later", curses.KEY_UP, S)
        self.assertEqual((self.on(board), board.pending), ("r/102", []))
        self.press(board, ESC, D)
        self.assertEqual((self.on(board), board.typed), ("r/101", "later"))

    def test_z_puts_the_question_off_and_opens_the_next(self):
        self.asked("101", "102")
        board = self.walking()
        self.press(board, Z)
        self.assertEqual((board.asking.command, self.on(board)), ("snooze", "r/101"))
        board.press(ENTER, WIDTH)  # you opened it, so it takes `enter` at once
        self.assertEqual((self.on(board), board.pending, self.group(board, "101")), ("r/102", [], "Snoozed"))

    def test_esc_ends_the_walk_from_the_question_and_from_the_snooze_card(self):
        self.asked("101", "102")
        for keys in ((), (Z,)):
            board = self.walking()
            self.press(board, curses.KEY_DOWN, *keys, ESC)
            self.assertEqual((board.asking, board.walking, board.pending, self.group(board, "101")), (None, None, [], "Needs you"))
        self.press(board, D, *"half", ESC, D)
        self.assertEqual(board.typed, "half")

    def test_in_your_own_words_s_and_z_are_letters_and_tab_does_nothing(self):
        self.asked("101", "102")
        board = self.walking()
        self.press(board, TAB, curses.KEY_BTAB, "a", S, Z)
        self.assertEqual((self.on(board), board.typed), ("r/101", "asz"))
        self.press(board, curses.KEY_UP, S)
        self.assertEqual(self.on(board), "r/102")

    def test_a_stop_with_several_questions_is_one_place(self):
        self.asked("101", reason=TWO)
        self.asked("102")
        for keys, then, sends in (((ENTER,), "r/102", 1), ((S,), "r/102", 0), ((ESC,), None, 0), ((Z, ENTER), "r/102", 0)):
            board = self.walking()
            self.assertIn("─ Decision 1 of 2, question 1 of 2 ", joined_note(board))
            self.press(board, ENTER)
            self.assertIn("─ Decision 1 of 2, question 2 of 2 ", joined_note(board))
            self.press(board, *keys)
            self.assertEqual((self.on(board), len(board.pending)), (then, sends), keys)

    def test_a_second_card_stays_on_the_same_question(self):
        self.asked("101", "102", reason="Stuck.", stands="stop", step=1)
        for label, sends in (("Drop it", "drop"), ("Send it back", "send-to")):
            board = self.walking()
            board.choice = next(n for n, (text, _, _) in enumerate(board.asking.options) if text.startswith(label))
            self.press(board, ENTER)
            second = board.asking
            board.press(ENTER, WIDTH)  # it ignores this one
            self.assertEqual((board.asking is second, self.on(board), board.pending), (True, "r/101", []))
            self.press(board, ENTER)
            self.assertEqual((self.on(board), self.sent(board)), ("r/102", [(sends, "r/101")]))

    def test_the_walk_holds_no_merge(self):
        self.asked("101", "102", "103", risk="high")
        self.merges("103")
        self.add("104", stands="finished", pr=url(104), risk="high")
        self.pr(104, mine=True, state="ready to merge")
        board = self.board()
        board.picked = ("r", "103")
        self.press(board, A)
        self.assertIn("merge-listed", [command for _, command, _ in board.asking.options])
        self.press(board, ESC, D)
        self.assertIn("─ Decision 1 of 2 ", joined_note(board))
        seen = []
        while board.asking:
            seen.append(self.on(board))
            self.press(board, S)
        self.assertEqual(seen, ["r/101", "r/102"])

    def test_a_set_left_halfway_that_offers_a_merge_is_left_to_a(self):
        self.asked("101", reason=TWO)
        self.asked("102")
        self.merges("101")
        board = self.board()
        board.picked = ("r", "101")
        self.press(board, A, ENTER, ESC)
        self.merges("101", listed=False)
        self.press(board, D)
        self.assertEqual(self.on(board), "r/102")
        self.assertIn("r/101 has PRs to merge, so it stays on `a`.", board.message)

    def test_a_question_settled_or_put_off_elsewhere_is_skipped_by_its_number(self):
        self.asked("101", "102", "103", "104")
        number = self.principal()
        board = self.walking()
        numbers = [number, *(self.number(board, f"r/{key}") for key in ("102", "103", "104"))]
        self.change("102", stands="working")
        self.change("103", hold_reason="later")
        self.board().snooze(("r", "104"), "hour")
        self.assertEqual(self.cli("ask", "drop", number)[0], 0)
        self.press(board, ENTER)
        self.assertEqual((board.asking, board.walking), (None, None))
        for one in numbers:
            self.assertIn(f"Decision {one} was settled or put off elsewhere, so it's skipped.", board.message)
        self.assertIn("any key clears this", joined_note(board))

    def test_a_question_settled_while_open_takes_no_answer_and_no_snooze(self):
        self.asked("101", "102", "103")
        board = self.walking()
        number = self.number(board, "r/101")
        self.press(board, *"mind the gap")
        self.change("101", stands="working")
        self.press(board, ENTER)
        self.assertEqual((self.on(board), board.pending, self.answered()), ("r/102", [], []))
        self.assertIn(f"Decision {number} was settled or put off elsewhere, so that answer wasn't sent. You typed: mind the gap", board.message)
        self.press(board, Z)
        self.change("102", reason=OTHER)
        self.press(board, ENTER)
        self.assertEqual((self.on(board), self.group(board, "102")), ("r/103", "Needs you"))
        self.assertIn("so nothing was put off.", board.message)

    def test_a_run_that_stopped_again_since_d_waits_for_the_next_d(self):
        self.asked("101", "102")
        board = self.walking()
        self.change("102", reason=OTHER)
        self.press(board, ENTER)
        self.assertEqual((board.asking, self.sent(board)), (None, [("answer", "r/101")]))
        self.press(board, D, S)
        self.assertEqual(self.on(board), "r/102")

    def test_an_answer_turned_down_later_leaves_the_open_card(self):
        self.asked("101", "102")
        board = self.walking()
        self.press(board, ENTER)
        card = board.asking
        self.change("101", reason=OTHER)
        self.drain(board)
        self.assertEqual((board.asking, self.ran), (card, []))
        self.assertIn("r/101 has moved on", board.message)
        self.press(board, ESC)
        board.carry_on()
        self.assertEqual((self.on(board), board.walking), ("r/101", None))

    def test_the_next_question_and_the_keep_offer_wait_until_the_walk_ends(self):
        for keep, command in ((False, "answer"), (True, "keep")):
            self.asked("101", "102")
            board = self.walking()
            with mock.patch("workshop.board.left", return_value=keep):
                self.press(board, ENTER)
            self.drain(board)
            self.assertEqual(self.on(board), "r/102", keep)
            self.press(board, ESC)
            board.carry_on()
            self.assertEqual((self.on(board), board.asking.command), ("r/101", command))

    def test_a_card_that_cant_be_read_is_skipped_and_named(self):
        self.asked("101", "102", "103")
        run = self.store.load("r", "102")
        (self.store.files(run) / files_name(run.current)).mkdir()
        board = self.walking()
        self.press(board, S)
        self.assertEqual(self.on(board), "r/103")
        self.assertIn("The card of r/102 can't be read", board.message)

    def test_d_works_with_one_the_footer_offers_it_for_two_and_a_click_does_the_same(self):
        board = self.walking()
        self.assertEqual((board.asking, board.message), (None, "There are no questions to walk through."))
        for count, key in ((1, "101"), (2, "102")):
            self.asked(key)
            self.assertEqual(len(self.walking().walking.places), count)
            board = self.board()
            self.assertEqual(" D walk " in board.footer(WIDTH).text, count > 1)
        board.draw(Screen(WIDTH), collections.defaultdict(int))
        y, x = next((top, left) for top, left, _, action in board.regions if action == f"key:{D}")
        board.click(x, y, WIDTH - 1)
        self.assertEqual(len(board.walking.places), 2)

    def test_the_log_says_whether_an_answer_came_from_a_walk(self):
        self.asked("101", "102")
        board = self.walking()
        self.press(board, ENTER, ESC)
        board.picked = ("r", "102")
        self.press(board, A, ENTER)
        self.drain(board)
        self.assertEqual([(e["key"], e["walk"]) for e in self.answered()], [("101", True), ("102", False)])
        self.assertIn("| `walk` |", self.cli("events")[1])


class Rules(Walked):
    """Rules that hold over many orders of keys, while runs change under the board."""

    def orders(self, seed, trials):
        """Boards over four runs, each with the key to press next. Another hand moves runs on between keys."""
        chance = random.Random(seed)
        for _ in range(trials):
            for key in "1234":
                self.asked(key, reason=chance.choice((QUESTION, TWO, "Stuck.")), step=1)
                self.merges(key, listed=chance.random() < 0.3)
            board = self.board()
            for _ in range(60):
                if chance.random() < 0.08:
                    self.change(chance.choice("1234"), reason=chance.choice((QUESTION, TWO, "Another.")) + " " * chance.randrange(3))
                if chance.random() < 0.08:
                    self.merges(chance.choice("1234"), listed=chance.random() < 0.5)
                if chance.random() < 0.08:
                    self.drain(board)
                self.now += chance.choice((0.3, 2.0))
                yield board, chance.choice(KEYS)

    def test_no_key_sends_an_answer_to_a_stop_other_than_the_one_on_its_card(self):
        shown, ran = {}, []

        def command(*args):
            if args in shown:  # the keep offer is on no stop
                ran.append((board.stop_now(args[1]), shown[args]))
            return ""

        def send(*args, **kwargs):
            if kwargs.get("stop"):
                self.assertEqual((args[1], kwargs["stop"]), (card.key, card.stop))
                shown[args] = card.stop
            Board.send(board, *args, **kwargs)

        self.tools.workshop = command
        for board, key in self.orders(1159, 25):
            board.send, card = send, board.asking
            board.press(key, WIDTH)
        self.assertGreater(len(ran), 25)
        self.assertEqual([now for now, _ in ran], [was for _, was in ran])

    def test_the_walk_never_opens_a_card_with_an_option_that_merges(self):
        opened = 0
        for board, key in self.orders(11590, 60):
            before = board.asking
            board.press(key, WIDTH)
            if board.walking and board.asking is not before:
                opened += 1
                cards = [board.asking, *(board.queue if board.series else [])]
                self.assertFalse(MERGES & {command for card in cards for _, command, _ in card.options}, board.asking)
        self.assertGreater(opened, 50)


if __name__ == "__main__":
    unittest.main()

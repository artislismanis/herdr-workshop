"""One list of the keys on the board, read by the footer, the key press and the check after a move: docs/reference/board.md."""

import isolation  # noqa: F401
import collections
import curses
import random
import unittest
from unittest import mock

from board_acceptance_world import BACKLOG, CHANGES, DELIVERY, NOW, OPERATE, REVIEW, STEPS, TABS, WIDTH, World, url
from test_board_keys import Screen
from workshop import board as boards
from workshop.board import ANSWER, DROP, ENTERS, ESCAPE, LINK_KEYS, PANEL_WIDTH, REPORT, SHIPPED, TAB_KEY, TALK_FIRST, USAGE, WALK, Frame
from workshop.boardview import clean
from workshop.settle import SNOOZED
from workshop.updates import STATE as UPDATE

CARD = "Ask: Which table holds widgets?\nWhy now: Two could.\nOption 1: The old one.\nOption 2: A new one.\nRecommendation: 2, it keeps them apart.\nHolds up: r/9 waits.\n"
MEASURING = {"name": "x", "steps": [{"id": "measure", "kind": "agent"}]}

# The footer of each row, in the list and then with the row open
FOOTERS = {
    ("Now", "101"): ("a answer | z snooze | s hide list | D walk | / filter | g workspace | w phone | L chat | r refresh | q quit | d drop", "esc back | a answer | z snooze | D walk | g workspace | w phone | L chat | r refresh | d drop"),
    ("Now", "102"): ("z snooze | s hide list | D walk | / filter | g workspace | w phone | L chat | r refresh | q quit | d drop", "esc back | z snooze | D walk | g workspace | w phone | L chat | r refresh | d drop"),
    ("Now", "ask"): ("a answer | z snooze | s hide list | D walk | / filter | w phone | L chat | r refresh | q quit", "esc back | a answer | z snooze | D walk | w phone | L chat | r refresh"),
    ("Now", "105"): ("tab switch | enter open | M merge | z snooze | s hide list | D walk | / filter | g review | o link | w phone | L chat | r refresh | q quit", "esc back | M merge | z snooze | D walk | g review | o link | w phone | L chat | r refresh"),
    ("Now", "#8"): ("tab switch | enter open | m claim | z snooze | s hide list | D walk | / filter | g review | o link | w phone | L chat | r refresh | q quit", "esc back | m claim | z snooze | D walk | g review | o link | w phone | L chat | r refresh"),
    ("Now", "#5"): ("tab switch | enter open | M merge | z snooze | s hide list | D walk | / filter | o link | w phone | L chat | r refresh | q quit", "esc back | M merge | z snooze | D walk | o link | w phone | L chat | r refresh"),
    ("Now", "#1"): ("tab switch | enter open | a ai reply | M merge | z snooze | s hide list | D walk | / filter | o link | w phone | L chat | r refresh | q quit", "esc back | a ai reply | M merge | z snooze | D walk | o link | w phone | L chat | r refresh"),
    ("Now", "#2"): ("tab switch | enter open | a fix CI | M merge | z snooze | s hide list | D walk | / filter | o link | w phone | L chat | r refresh | q quit", "esc back | a fix CI | M merge | z snooze | D walk | o link | w phone | L chat | r refresh"),
    ("Now", "#3"): ("tab switch | enter open | a re-review | M merge | z snooze | s hide list | D walk | / filter | o link | w phone | L chat | r refresh | q quit", "esc back | a re-review | M merge | z snooze | D walk | o link | w phone | L chat | r refresh"),
    ("Now", "#4"): ("tab switch | enter open | a ai review | A ai review, claimed | z snooze | s hide list | D walk | / filter | o link | w phone | L chat | r refresh | q quit", "esc back | a ai review | A ai review, claimed | z snooze | D walk | o link | w phone | L chat | r refresh"),
    ("Now", "103"): ("n look now | s hide list | D walk | / filter | g workspace | w phone | L chat | r refresh | q quit | d drop", "esc back | n look now | D walk | g workspace | w phone | L chat | r refresh | d drop"),
    ("Now", "104"): ("a answer | z wake | s hide list | D walk | / filter | g workspace | w phone | L chat | r refresh | q quit | d drop", "esc back | a answer | z wake | D walk | g workspace | w phone | L chat | r refresh | d drop"),
    ("Backlog", "201"): ("tab switch | enter open | p prepare | Q queue | / filter | w phone | L chat | r refresh | q quit", "esc back | p prepare | Q queue | w phone | L chat | r refresh"),
    ("Backlog", "202"): ("tab switch | enter open | p prepare | / filter | w phone | L chat | r refresh | q quit", "esc back | p prepare | w phone | L chat | r refresh"),
    ("Delivery", "101"): ("a answer | z snooze | s hide list | / filter | g workspace | w phone | L chat | r refresh | q quit | d drop", "esc back | a answer | z snooze | g workspace | w phone | L chat | r refresh | d drop"),
    ("Delivery", "102"): ("z snooze | s hide list | / filter | g workspace | w phone | L chat | r refresh | q quit | d drop", "esc back | z snooze | g workspace | w phone | L chat | r refresh | d drop"),
    ("Delivery", "105"): ("tab switch | enter open | M merge | z snooze | s hide list | / filter | g review | o link | w phone | L chat | r refresh | q quit", "esc back | M merge | z snooze | g review | o link | w phone | L chat | r refresh"),
    ("Delivery", "103"): ("n look now | s hide list | / filter | g workspace | w phone | L chat | r refresh | q quit | d drop", "esc back | n look now | g workspace | w phone | L chat | r refresh | d drop"),
    ("Delivery", "104"): ("a answer | z wake | s hide list | / filter | g workspace | w phone | L chat | r refresh | q quit | d drop", "esc back | a answer | z wake | g workspace | w phone | L chat | r refresh | d drop"),
    ("Review", "#8"): ("tab switch | enter open | m claim | z snooze | s hide list | / filter | g review | o link | w phone | L chat | r refresh | q quit", "esc back | m claim | z snooze | g review | o link | w phone | L chat | r refresh"),
    ("Review", "#5"): ("tab switch | enter open | M merge | z snooze | s hide list | / filter | o link | w phone | L chat | r refresh | q quit", "esc back | M merge | z snooze | o link | w phone | L chat | r refresh"),
    ("Review", "#1"): ("tab switch | enter open | a ai reply | M merge | z snooze | s hide list | / filter | o link | w phone | L chat | r refresh | q quit", "esc back | a ai reply | M merge | z snooze | o link | w phone | L chat | r refresh"),
    ("Review", "#2"): ("tab switch | enter open | a fix CI | M merge | z snooze | s hide list | / filter | o link | w phone | L chat | r refresh | q quit", "esc back | a fix CI | M merge | z snooze | o link | w phone | L chat | r refresh"),
    ("Review", "#3"): ("tab switch | enter open | a re-review | M merge | z snooze | s hide list | / filter | o link | w phone | L chat | r refresh | q quit", "esc back | a re-review | M merge | z snooze | o link | w phone | L chat | r refresh"),
    ("Review", "#4"): ("tab switch | enter open | a ai review | A ai review, claimed | z snooze | s hide list | / filter | o link | w phone | L chat | r refresh | q quit", "esc back | a ai review | A ai review, claimed | z snooze | o link | w phone | L chat | r refresh"),
    ("Operate", "sweep"): ("tab switch | enter run now | s hide list | / filter | w phone | L chat | r refresh | q quit", ""),
    ("Shipped", "-"): ("tab switch | / filter | w phone | L chat | r refresh | q quit", ""),
    ("Usage", "-"): ("tab switch | w phone | L chat | r refresh | q quit", ""),
}


def name(ref):
    if ref is None:
        return "-"
    kind, key = ref
    return {"#pr": f"#{key.rpartition('/')[2]}", "#ask": "ask", "#sweep": "sweep", "#work-item": key.rpartition("/")[2]}.get(kind, key)


def said(board):
    return " | ".join(span.text.strip() for span in board.buttons(WIDTH) if span.text.strip())


class Rows(World):
    """A row of each kind the board draws, on each tab."""

    repo_extra = "sweeps = { docs = 'daily' }"

    def setUp(self):
        super().setUp()
        self.ran, self.links = [], []
        self.tools.workshop = lambda *args: self.ran.append(args) or ""
        self.tools.open_link = lambda found: self.links.append(found)
        threads = mock.patch("workshop.board.threading.Thread")  # a command stays in the queue
        threads.start()
        self.addCleanup(threads.stop)
        stuck = self.add("101", stands="stop", step=1, reason="Stuck.")
        (self.store.files(stuck) / f"{stuck.current['id']}.md").write_text("A report\n", encoding="utf-8")
        self.add("102", your_turn=True)
        self.add("103", pipeline=MEASURING)
        self.add("104", stands="stop", step=1, reason="Stuck.")
        self.add("105", stands="finished", state="finished", pr=url(7))
        self.add("106", stands="finished", state="finished", pr=url(8), reviewing=True)
        self.pr(1, mine=True, state="comments to address")
        self.pr(2, mine=True, state="with team", checks="FAILURE")
        self.pr(3, mine=True, state="re-review")
        self.pr(4)
        self.pr(5, mine=True, state="approved")
        self.pr(7, mine=True, state="draft")
        self.pr(8)
        self.work_item("201", "designed")
        self.work_item("202")
        (self.tmp / "card.md").write_text(CARD, encoding="utf-8")
        self.assertEqual(self.cli("ask", str(self.tmp / "card.md"))[0], 0)
        self.snooze(self.board(), NOW, ("r", "104"), CHANGES)
        self.ran.clear()

    def on(self, tab=NOW, row="", opened=False):
        """A board with a row selected, or open."""
        board = self.board()
        board.tab, board.shown = tab, True
        if row:
            board.picked = next(ref for ref in board.choices(board.lines(WIDTH)) if name(ref) == row)
            board.open = board.picked if opened else None
        return board

    def did(self, board, key):
        """What a key did, as words to find a row in. Empty where it sent nothing, opened no card and kept the view and row."""
        was, saved = board.view(), self.store.read(SNOOZED)
        picked, self.tools.focused, board.message = board.picked, "", ""
        self.links.clear()
        board.press(key, WIDTH)
        left = self.store.read(SNOOZED)
        did = [board.pending, board.asking, board.asking and board.snoozing, board.view() != was and board.view(), self.tools.focused, self.links, sorted(saved.keys() - left.keys()), board.picked != picked and board.picked]
        self.store.write(SNOOZED, saved)
        return " ".join(str(part) for part in did if part)

    def positions(self):
        """Each tab and each of its rows, listed and open."""
        for tab in range(len(TABS)):
            board = self.on(tab)
            for ref in board.choices(board.lines(WIDTH)) or [None]:
                yield tab, name(ref), False
                if ref and ref[0] != "#sweep":
                    yield tab, name(ref), True


class Words(Rows):
    def test_the_footer_has_these_words_in_this_order_on_each_row(self):
        found = collections.defaultdict(lambda: ["", ""])
        for tab, row, opened in self.positions():
            found[TABS[tab], row][opened] = said(self.on(tab, row if row != "-" else "", opened))
        self.assertEqual({at: tuple(words) for at, words in found.items()}, FOOTERS)

    def test_the_words_that_follow_the_board(self):
        board = self.on(NOW, "101")
        board.shown = False
        self.assertIn("| s as a list |", said(board))
        board.phone = True
        self.assertIn("| w wide |", said(board))
        board.filter = "101"
        self.assertIn("| esc clear /101 |", said(board))
        self.assertNotIn("/ filter", said(board))
        self.store.write(UPDATE, {"missing": ["a commit"]})
        self.assertIn("| u update | esc clear /101 |", said(board))


# What each row is called in what a key does to it
NAMES = {"101": ("101",), "102": ("102",), "103": ("103",), "104": ("104",), "105": ("105", "pull/7"), "#8": ("pull/8", "106"), "ask": ("widgets", "lead"), "201": ("201",), "202": ("202",), "sweep": ("docs",)}
SILENT = (TALK_FIRST, REPORT, LINK_KEYS["diff"][0], curses.KEY_BTAB)  # these have no words in any footer
ON_ANY_ROW = tuple(dict.fromkeys(use.codes[0] for use in boards.KEYS if not use.anywhere))


def buttons(board, width=WIDTH):
    """The footer as the code and words of each key."""
    return [(int(span.action.removeprefix("key:")), span.text.strip()) for span in board.buttons(width) if span.action]


class Walk(Rows):
    def test_each_row_key_acts_on_its_row_or_does_nothing(self):
        self.store.write(UPDATE, {"missing": ["a commit"]})
        second = self.store.load("r", "104")
        (self.store.files(second) / f"{second.current['id']}.md").write_text("A report\n", encoding="utf-8")
        fitted = set()
        for tab, row, opened, typed in [*((*at, "") for at in self.positions()), (NOW, "101", False, "101")]:
            board = self.on(tab, row if row != "-" else "", opened)
            board.filter = typed
            lines = board.lines(WIDTH)
            footer = dict(buttons(board))
            for use in boards.KEYS:
                hit = board.fitting(use.codes[0], lines)
                if hit and hit[0] is use and (use.codes[0] in SILENT or use.words(board, hit[1], lines)):
                    fitted.add(boards.KEYS.index(use))
            for code, words in footer.items():
                use, found = board.fitting(code, lines)
                self.assertEqual(use.words(board, found, lines), words, f"a footer key with no entry on {row}")
            board = None
            for code in ON_ANY_ROW:
                if not board:  # one that did nothing takes the next key too
                    board = self.on(tab, row if row != "-" else "", opened)
                    board.filter = typed
                did = self.did(board, code)
                stopped = footer.get(ANSWER) == "a answer" or DROP in footer
                silent = not opened and code == ENTERS[0] and stopped or code in SILENT and footer.get(ANSWER) == "a answer" and row != "ask"
                with self.subTest(tab=TABS[tab], row=row, opened=opened, key=code, words=footer.get(code)):
                    if code in footer or silent:
                        self.assertTrue(any(name in did or name in board.message for name in NAMES.get(row, (f"pull/{row[1:]}",))), f"{did} {board.message}")
                    elif not (code == ENTERS[0] and opened):  # in a detail `enter` follows the selected link
                        self.assertEqual(did, "")
                        if code == boards.MERGE and row != "-":
                            self.assertTrue(board.message)
                        if code == ord("g"):
                            self.assertEqual(board.message, "That run has no workspace now.")
                if did:
                    board = None
        self.assertEqual([boards.KEYS[at].codes for at in range(len(boards.KEYS)) if at not in fitted], [], "entries that fit no row")

    def test_tab_works_on_a_stop_and_d_with_one_question_with_no_words(self):
        board = self.on(NOW, "101")
        self.assertNotIn(TAB_KEY, dict(buttons(board)))
        board.press(TAB_KEY, WIDTH)
        self.assertEqual(board.tab, BACKLOG)
        board = self.on(DELIVERY, "101")
        board.tab = NOW
        with mock.patch.object(board, "stops", return_value=board.stops(NOW)[:1]):
            self.assertNotIn(WALK, dict(buttons(board)))
            board.press(WALK, WIDTH)
        self.assertIsNotNone(board.asking)

    def test_a_row_key_does_nothing_with_no_rows_and_p_still_prepares(self):
        self.work_items.clear()
        self.write_snapshot()
        for tab in (USAGE, SHIPPED, BACKLOG):
            for code in ON_ANY_ROW:
                with self.subTest(tab=TABS[tab], key=code):
                    board = self.on(tab)
                    self.did(board, code)
                    self.assertEqual(board.pending, [])
                    self.assertEqual(bool(board.asking), (tab, code) == (BACKLOG, boards.PREPARE))


class OneList(Rows):
    def click(self, board, code, change=lambda: None):
        """Presses a key in the footer, and lets go after `change` and a read."""
        board.draw(Screen(WIDTH), collections.defaultdict(int))
        target = next(board.aimed(left, top) for top, left, _, action in board.regions if action == f"key:{code}")
        change()
        board.seen = None
        board.reload()
        board.act(target, WIDTH - 1)

    def test_a_key_whose_rule_is_off_leaves_the_footer_and_does_nothing(self):
        off = tuple(use._replace(rule=lambda board, lines: None) if use.codes == (DROP,) else use for use in boards.KEYS)
        with mock.patch.object(boards, "KEYS", off):
            board = self.on(NOW, "101")
            self.assertNotIn(DROP, dict(buttons(board)))
            board.press(DROP, WIDTH)
        self.assertIsNone(board.asking)

    def test_one_new_entry_is_a_key_in_the_footer_that_takes_a_click(self):
        new = boards.Key((ord("x"),), lambda board, lines: board.target(lines), lambda board, run, lines: board.send("extra", run.key), boards.says("x extra"))
        with mock.patch.object(boards, "KEYS", (*boards.KEYS, new)):
            board = self.on(NOW, "101")
            self.assertEqual(dict(buttons(board))[ord("x")], "x extra")
            board.press(ord("x"), WIDTH)
            self.assertEqual(board.pending, [("extra", "101")])
            board.pending.clear()
            self.click(board, ord("x"), lambda: self.add("100", stands="stop", step=1, reason="Stuck.", quiet=50.0))
        self.assertEqual(board.pending, [("extra", "101")])

    def test_the_check_after_a_move_builds_no_footer(self):
        board = self.on(NOW, "101")

        def broken():
            board.buttons = mock.Mock(side_effect=AssertionError("the footer was built"))

        self.click(board, DROP, broken)
        self.assertEqual(board.asking.key, "r/101")

    def test_a_stop_on_a_pr_with_red_ci_or_comments_has_one_a_and_it_answers(self):
        for key, number, offer, kind in (("107", 2, "a fix CI", "replying"), ("108", 1, "a ai reply", "fixing")):
            with self.subTest(offer):
                self.add(key, stands="stop", step=1, reason="Stuck.", pr=url(number), **{kind: True})
                board = self.on(NOW)
                board.picked = next(ref for ref in board.choices(board.lines(WIDTH)) if ref in (("r", key), ("#pr", url(number))))
                lines = board.lines(WIDTH)
                self.assertTrue(board.fixable(lines) or board.answerable(lines))
                self.assertEqual([words for code, words in buttons(board) if code == ANSWER], ["a answer"])
                board.press(ANSWER, WIDTH)
                self.assertEqual((board.asking.key, board.pending), (f"r/{key}", []))

    def test_a_report_keeps_the_filter_until_a_second_esc(self):
        board = self.on(NOW, "101")
        report = self.store.files(self.store.load("r", "101")) / "work-item.md"
        board.filter, board.viewing = "101", str(report)
        self.assertNotIn(ESCAPE, dict(buttons(board)))
        board.press(ESCAPE, WIDTH)
        self.assertEqual((board.viewing, board.filter), ("", "101"))
        board.press(ESCAPE, WIDTH)
        self.assertEqual(board.filter, "")


RUNS = ({"stands": "stop", "step": 1}, {"stands": "wait", "step": 1}, {"stands": "working"}, {"your_turn": True}, {"stands": "finished", "state": "finished", "step": STEPS})
PR_STATES = ("needs review", "comments to address", "changes requested", "re-review", "approved", "draft")


class Shuffled(Rows):
    def shuffle(self, chance):
        for key in ("101", "102", "104", "105", "106"):
            self.change(key, **{"stands": "working", "state": "working", "your_turn": False, "step": 0, "reason": "Stuck.", **chance.choice(RUNS)})
        for number in (1, 2, 3, 4, 5, 7, 8):
            if chance.random() < 0.15:
                self.drop_pr(number)
            else:
                self.pr(number, mine=chance.random() < 0.5, state=chance.choice(PR_STATES), checks=chance.choice(("SUCCESS", "FAILURE")))

    def test_the_check_after_a_move_says_yes_where_the_footer_has_those_words(self):
        """The rule always holds, whatever moves between the press and the release."""
        chance, seen = random.Random(1702), collections.Counter()
        for turn in range(80):
            self.shuffle(chance)
            board = self.board()
            board.tab = chance.choice((NOW, DELIVERY, REVIEW))
            if not (rows := board.choices(board.lines(WIDTH))):
                continue
            ref = board.picked = chance.choice(rows)
            drawn = [(code, clean(f" {words} ")) for code, words in buttons(board) if code in ON_ANY_ROW]
            self.shuffle(chance)
            board.seen = None
            board.reload()
            listed = board.choices(board.lines(WIDTH))
            for code, label in drawn:
                board.picked = ref
                want = ref in listed and (code, label.strip()) in buttons(board)
                board.picked = other = next((row for row in listed if row != ref), None)
                got = board.stands(Frame(view=board.view(), ref=ref), WIDTH, code, label)
                with self.subTest(turn=turn, ref=ref, key=label):
                    self.assertEqual((got, board.picked), (want, ref if want else other))
                seen[want] += 1
        self.assertGreater(min(seen[True], seen[False]), 50)

    def test_the_footer_says_what_q_does(self):
        """The rule always holds: no `q quit` while `q` would close a report or a row."""
        chance, seen = random.Random(1706), collections.Counter()
        for turn in range(60):
            self.shuffle(chance)
            board = self.board()
            board.tab, width = chance.randrange(len(TABS)), chance.choice((WIDTH, PANEL_WIDTH))
            if rows := board.choices(board.lines(width)):
                board.picked = chance.choice(rows)
                board.open = board.picked if chance.random() < 0.3 and board.tab != OPERATE else None
            board.viewing = str(self.tmp / "card.md") if chance.random() < 0.5 else ""
            want = None if board.open else "q close" if board.viewing else "q quit"
            with self.subTest(turn=turn, width=width):
                self.assertEqual(dict(buttons(board, width)).get(ord("q")), want)
            seen[want, board.panelled(width)] += 1
        self.assertLessEqual({("q close", False), ("q close", True), ("q quit", False), ("q quit", True), (None, False)}, set(seen))

    def test_the_footer_and_each_key_do_what_the_code_before_the_list_did(self):
        """Old and new code agree, but for the second `a` and the `esc clear` under a report."""
        chance, drawn = random.Random(17020), collections.Counter()
        for turn in range(32):
            self.shuffle(chance)
            self.store.write(UPDATE, {"missing": ["a commit"] * (chance.random() < 0.3)})
            tab, opened, typed, viewing, shown = chance.randrange(len(TABS)), chance.random() < 0.3, chance.choice(("", "", "1")), chance.random() < 0.15, chance.random() < 0.5
            at = chance.randrange(20)

            def board():
                found = self.board()
                found.tab, found.filter, found.shown = tab, typed, shown
                rows = found.choices(found.lines(WIDTH))
                if rows:
                    found.picked = rows[at % len(rows)]
                    found.open = found.picked if opened and tab != OPERATE else None
                found.viewing = str(self.tmp / "card.md") if viewing else ""
                return found

            seen = board()
            old = {}
            for code, words in old_buttons(seen):
                if not (words.startswith("esc clear") and seen.viewing):
                    old.setdefault(code, words)
            with self.subTest(turn=turn):
                self.assertEqual(buttons(board()), list(old.items()))
            drawn.update(list(old))
            pair = None
            for code in dict.fromkeys((*(code for use in boards.KEYS for code in use.codes), *old)):
                before, after = pair or (board(), board())  # two that did nothing take the next key too
                with mock.patch.object(before, "press", lambda key, width, on=before: old_press(on, key)):
                    then = (self.did(before, code), before.message)
                now = (self.did(after, code), after.message)
                pair = None if then[0] or now[0] else (before, after)
                with self.subTest(turn=turn, key=code):
                    self.assertEqual(now, then)
        self.assertEqual(set(ON_ANY_ROW) - set(SILENT) - set(drawn), set(), "keys no random board drew")


def old_buttons(board):
    """The footer as it was built before the list of keys."""
    from workshop.features import walk

    lines = board.lines(WIDTH)
    moves = [("esc back", ESCAPE)] if board.open else [("tab switch", TAB_KEY), *[("enter run now" if (board.selected(lines) or ("",))[0] == "#sweep" else "enter open", 10)] * bool(board.choices(lines))]
    run = board.target(lines)
    stopped = moves[:1] * bool(board.open) + [(label, key) for key, label in board.run_actions(run).items()] + [("a answer", ANSWER)] * bool(board.principal_row(board.open or board.selected(lines)))
    offers = [("a ai review", ANSWER), (f"A ai review, {board.other_mode()}", ord("A"))] if board.unreviewed(lines) else []
    offers = [("a ai reply", ANSWER)] if board.answerable(lines) else offers
    offers = [("a re-review", ANSWER)] if board.askable(lines) else offers
    offers = [("a fix CI", ANSWER)] if board.fixable(lines) else offers
    offers += [("m claim", ord("m"))] * bool(board.claimable(lines))
    offers += [("M merge", ord("M"))] * bool(board.mergeable(lines)[0])
    offers += [("p prepare", ord("p"))] * (board.tab == BACKLOG)
    offers += [("Q queue", ord("Q"))] * bool(board.queueable(lines))
    row = board.standing().row_of(board.open or board.selected(lines))
    offers += [("z wake" if row and row.group == "Snoozed" else "z snooze", ord("z"))] * bool(row and row.group in ("Needs you", "Snoozed"))
    offers += [("s hide list" if board.shown else "s as a list", ord("s"))] * (board.tab not in (BACKLOG, SHIPPED, USAGE) and not board.open)
    offers += [("D walk", WALK)] * (len(walk.questions(board, board.tab)) > 1)
    offers += [("u update", ord("u"))] * board.behind()
    offers += [(f"esc clear /{board.filter}", ESCAPE)] if board.filter and not board.open else [("/ filter", ord("/"))] * (board.tab != USAGE and not board.open)
    common = [("g review" if run and board.engine.review_ready(run) else "g workspace", ord("g"))] * bool(run and run.pane) + [("o link", ord("o"))] * bool(board.link(lines)) + [("w wide" if board.phone else "w phone", ord("w")), ("L chat", ord("L")), ("r refresh", ord("r"))] + ([] if board.open else [("q close" if board.viewing else "q quit", ord("q"))])
    return [(key, label) for label, key in sorted((stopped or moves) + offers + common, key=lambda offer: offer[1] == DROP)]


def old_press(board, key):
    """A key of the list as `press` ran it before there was one."""
    lines = board.lines(WIDTH)
    board.message, board.failed = "", False
    ref = board.open or board.selected(lines)
    run = board.target(lines)
    if key == WALK:
        board.walk()
    elif key == ANSWER and (row := board.principal_row(ref)):
        board.begin_note(board.principal_ask(row))
    elif run and key in board.run_actions(run):
        if key == ANSWER:
            board.begin_series(run)
        elif key == boards.LOOK:
            board.send("retry", boards.named(run), stop=board.stop_of(run))
        else:
            board.begin_note(board.drop_ask(run))
    elif run and ANSWER in board.run_actions(run) and key in (TALK_FIRST, REPORT, LINK_KEYS["diff"][0]):
        {TALK_FIRST: board.talk_first, REPORT: board.open_report}.get(key, board.open_diff)(run)
    elif key == ANSWER and (pr := board.fixable(lines)):
        board.send("fix-ci", pr)
    elif key == ANSWER and (pr := board.askable(lines)):
        board.send("rerequest", pr)
    elif key == ANSWER and (pr := board.answerable(lines)):
        board.send("reply", pr)
    elif key == ANSWER and (pr := board.unreviewed(lines)):
        board.send("pr", pr)
    elif key == ord("A") and (pr := board.unreviewed(lines)):
        board.send("pr", pr, f"--{board.other_mode()}")
    elif key == ord("M"):
        address, why = board.mergeable(lines)
        if address:
            board.reasked.discard(address)
            board.moved.pop(address, None)
            board.begin_note(board.merge_ask(address, board.saved_pr(address)["head"]))
        elif why:
            board.say(why)
    elif key == ord("m") and (found := board.claimable(lines)):
        board.send("claim", boards.named(found))
    elif key == ord("Q") and (work_item := board.queueable(lines)):
        board.send("queue", work_item)
        board.send("refresh")
    elif key == ord("p") and board.tab == BACKLOG:
        board.ask_to_prepare(ref)
    elif key == ord("z") and (row := board.standing().row_of(ref)) and row.group in ("Needs you", "Snoozed"):
        board.snooze(row.ref, "wake") if row.group == "Snoozed" else board.begin_snooze(row)
    elif key == ord("s") and board.tab not in (BACKLOG, SHIPPED, USAGE) and not board.open:
        board.shown = not board.shown
    elif key == ord("/") and board.tab != USAGE and not board.open:
        board.finding, board.picked = True, None
    elif key in ENTERS:
        board.enter(board.selected(lines))
    elif key == ESCAPE and (board.open or board.viewing):
        board.back()
    elif key == ESCAPE and board.filter:
        board.filter = ""
    elif key == ord("q"):
        if not board.open and not board.viewing:
            return False
        board.back()
    elif key == ord("w"):
        board.phone, board.offset, board.side = not board.phone, 0, 0
    elif key in (TAB_KEY, curses.KEY_BTAB) and not board.open:
        board.tab, board.viewing, board.offset, board.side, board.filter = (board.tab + (1 if key == TAB_KEY else -1)) % len(TABS), "", 0, 0, ""
    elif key == ord("r"):
        board.refresh()
    elif key == ord("L"):
        board.send("lead")
    elif key == ord("u") and board.behind():
        board.send("update")
    elif key == ord("g"):
        board.jump(ref)
    elif key == ord("o") and (address := board.link(lines)):
        board.open_link(address)
    return True


if __name__ == "__main__":
    unittest.main()

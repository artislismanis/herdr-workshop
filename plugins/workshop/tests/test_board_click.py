"""A click does what was on screen where it was pressed, or nothing."""

import isolation  # noqa: F401
import collections
import curses
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workshop import board as boards  # noqa: E402
from workshop.backlog import SNAPSHOT  # noqa: E402
from workshop.boardview import FOLD  # noqa: E402
from workshop.board import ANSWER, BACKLOG, DELIVERY, DROP, FIND, NOW, RELEASE_WAIT, Ask, Board  # noqa: E402
from workshop.store import Run, Store  # noqa: E402
from board_fakes import PIPELINE, pr, run  # noqa: E402
from test_board_keys import Screen  # noqa: E402
from test_board_scale import fake_engine  # noqa: E402

NARROW, BROAD = 120, 170
PRESS, RELEASE, MOVE, WHEEL_DOWN = curses.BUTTON1_PRESSED, curses.BUTTON1_RELEASED, curses.REPORT_MOUSE_POSITION, curses.BUTTON5_PRESSED


class Left(Exception):
    """The script of a terminal has run out."""


class Terminal(Screen):
    """Input arrives in `waiting`. A wait on an empty one takes the next step of the script, which can add to it."""

    def __init__(self, width, *steps):
        super().__init__(width)
        self.steps, self.waiting, self.delay, self.event, self.draws = list(steps), [], 1000, None, 0

    def timeout(self, delay):
        self.delay = delay

    def refresh(self):
        self.draws += 1

    def getch(self):
        if not self.waiting and self.delay == 1000:
            if not self.steps:
                raise Left
            self.steps.pop(0)()
        if not self.waiting:
            return curses.ERR
        found = self.waiting.pop(0)
        if isinstance(found, tuple):
            self.event = found
            return curses.KEY_MOUSE
        return found

    def getmouse(self):
        x, y, state = self.event
        return 0, x, y, 0, state


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name))
        self.keys = ["1", "2", "3", "4"]
        for key in self.keys:
            self.stop(key)
        self.board = Board(fake_engine(self.store), {"repos": {}}, lambda: 500.0)
        self.board.engine.tools.workshop.return_value = ""

    def stop(self, key, stands="stop", **fields):
        self.store.save(run(key, stands, reason=f"Stuck {key}", pane=f"w{key}:p1", **fields))

    def reread(self):
        self.board.seen = None
        self.board.reload()

    def draw(self, width=BROAD):
        self.board.draw(Screen(width), collections.defaultdict(int))

    def shown(self):
        """The row that shows as selected."""
        return self.board.selected(self.board.lines(BROAD - 1))

    def spot(self, wanted, along=0):
        return next((range(left, right)[along], top) for top, left, right, action in self.board.regions if action == wanted)

    def rows(self):
        return [action for _, _, _, action in sorted((top, left, right, action) for top, left, right, action in self.board.regions if isinstance(action, tuple) and action[0] == "r")]

    def press(self, wanted, width=BROAD, along=0):
        at = self.spot(wanted, along)
        self.board.mouse(*at, PRESS, width - 1)
        return at

    def release(self, at, width=BROAD):
        return self.board.mouse(*at, RELEASE, width - 1)

    def held_over(self, wanted, change, width=BROAD, along=0):
        """Presses, lets `change` happen under a reload and a redraw, then lets go."""
        self.draw(width)
        at = self.press(wanted, width, along)
        change()
        self.reread()
        self.draw(width)
        self.release(at, width)

    def loop(self, terminal):
        """Runs the board's own loop until it leaves. False means the script ran out first."""
        with mock.patch.object(boards.curses, "curs_set"), mock.patch.object(boards.curses, "mousemask"), mock.patch.object(boards.curses, "mouseinterval"), mock.patch.object(boards.curses, "getmouse", terminal.getmouse), mock.patch.object(boards.curses, "ungetch", lambda key: terminal.waiting.insert(0, key)), mock.patch.object(boards, "sys"), mock.patch.object(self.board, "colours", return_value=collections.defaultdict(int)):
            try:
                self.board.loop(terminal)
            except Left:
                return False
            return True

    def click_during_reload(self, wanted, change, width=BROAD, before=(), along=0):
        """The click lands on the old screen after `reload` has read the files and before the redraw."""
        real = self.board.reload
        pending = []

        def step():
            change()
            self.board.seen = None
            pending.append(True)

        def reload():
            found = real()
            if pending:
                pending.clear()
                at = self.spot(wanted, along)
                terminal.waiting += [*before, (*at, PRESS), (*at, RELEASE)]
            return found

        terminal = Terminal(width, step)
        with mock.patch.object(self.board, "reload", reload):
            return self.loop(terminal)


class Rows(Case):
    def test_a_row_pressed_before_the_list_moved_is_the_one_picked(self):
        self.held_over(("r", "3"), lambda: self.stop("1", "working"))
        self.assertEqual(self.board.picked, ("r", "3"))

    def test_a_narrow_board_opens_the_row_that_was_pressed(self):
        self.held_over(("r", "3"), lambda: self.stop("1", "working"), NARROW)
        self.assertEqual(self.board.open, ("r", "3"))

    def test_a_click_queued_during_a_reload_picks_the_row_that_was_on_screen(self):
        self.click_during_reload(("r", "3"), lambda: self.stop("1", "working"))
        self.assertEqual(self.board.picked, ("r", "3"))

    def test_a_click_after_the_redraw_picks_from_the_new_screen(self):
        terminal = Terminal(BROAD, lambda: (self.stop("1", "working"), setattr(self.board, "seen", None)), lambda: terminal.waiting.extend([(*self.spot(("r", "3")), PRESS), (*self.spot(("r", "3")), RELEASE)]))
        self.loop(terminal)
        self.assertEqual(self.board.picked, ("r", "3"))

    def test_a_row_that_has_left_the_list_picks_no_other(self):
        for width in (BROAD, NARROW):
            with self.subTest(width=width):
                self.stop("2")
                self.reread()
                self.board.picked = ("r", "4")
                self.held_over(("r", "2"), lambda: self.store.path("r", "2").unlink(), width)
                self.assertEqual((self.board.picked, self.board.open), (("r", "4"), None))

    def test_a_press_on_nothing_picks_no_row_that_came_under_it(self):
        self.draw()
        at = self.spot(("r", "3"))
        self.board.regions[:] = [region for region in self.board.regions if region[0] != at[1]]
        self.board.mouse(*at, PRESS, BROAD - 1)
        self.draw()
        self.release(at)
        self.assertIsNone(self.board.picked)

    def test_a_reload_with_no_click_keeps_the_pick(self):
        self.board.picked = ("r", "3")
        self.stop("1", "working")
        self.stop("5")
        self.reread()
        self.draw()
        self.assertEqual((self.board.picked, self.shown()), (("r", "3"), ("r", "3")))

    def test_a_row_you_already_saw_as_picked_is_no_peek(self):
        self.draw()
        top = self.shown()
        with mock.patch.object(self.board.record, "peeked") as peeked:
            self.held_over(top, lambda: self.stop("0"))
        peeked.assert_not_called()

    def test_clicks_through_random_moves_act_on_what_was_drawn_there_or_nothing(self):
        """The rule always holds, whatever moves between the press and the release."""
        chance = random.Random(1348)
        landed = collections.Counter()
        for turn in range(200):
            self.board.asking = None
            self.draw()
            top, left, right, drawn = chance.choice([region for region in self.board.regions if region[3] == f"key:{DROP}" or region[3][0] == "r"])
            drawn_for = self.shown()
            x = chance.randrange(left, right)
            self.board.mouse(x, top, PRESS, BROAD - 1)
            for key in chance.sample([str(n) for n in range(8)], 3):
                if chance.random() < 0.4 and self.store.exists("r", key):
                    self.store.path("r", key).unlink()
                else:
                    self.stop(key, chance.choice(("stop", "wait", "working")))
            self.reread()
            self.draw()
            settled = self.board.picked
            self.board.mouse(x, top, RELEASE, BROAD - 1)
            with self.subTest(turn=turn, drawn=drawn, drawn_for=drawn_for):
                if drawn == f"key:{DROP}":
                    stopped = any((r.repo, r.key) == drawn_for and r.stands in ("stop", "wait") for r in self.board.runs)
                    self.assertEqual(self.board.asking and self.board.asking.key, "/".join(drawn_for) if stopped else None)
                    landed["key"] += stopped
                else:
                    listed = drawn in self.rows()
                    self.assertEqual((self.board.picked, self.board.asking), (drawn if listed else settled, None))
                    landed["row"] += listed
        self.assertGreater(min(landed["key"], landed["row"]), 10)


class KeysDrawn(Case):
    def test_a_key_acts_on_the_run_it_was_drawn_for_with_nothing_picked(self):
        self.draw()
        first = self.shown()
        at = self.press(f"key:{DROP}")
        self.stop("0")  # goes above it
        self.reread()
        self.draw()
        self.assertEqual((self.shown(), self.board.picked), (("r", "0"), None))
        self.release(at)
        self.assertEqual(self.board.asking.key, "/".join(first))

    def test_a_key_queued_during_a_reload_acts_on_the_run_it_was_drawn_for(self):
        self.board.picked = ("r", "3")

        def moved():
            self.board.picked = ("r", "2")

        self.click_during_reload(f"key:{DROP}", moved)
        self.assertEqual(self.board.asking.key, "r/3")

    def test_a_key_its_run_no_longer_takes_does_nothing(self):
        for key in (ANSWER, DROP):
            with self.subTest(key=key):
                self.stop("1")
                self.board.asking, self.board.picked = None, ("r", "1")
                self.reread()
                self.held_over(f"key:{key}", lambda: self.stop("1", "working"))
                self.assertIsNone(self.board.asking)
                self.assertEqual(self.board.pending, [])

    def test_a_key_whose_run_is_gone_does_nothing(self):
        self.board.picked = ("r", "1")
        self.held_over(f"key:{DROP}", lambda: self.store.path("r", "1").unlink())
        self.assertIsNone(self.board.asking)

    def test_a_letter_that_means_something_else_by_the_release_does_nothing(self):
        """`a` answers comments on this PR when pressed, and would send an agent to its CI when let go."""
        url = "https://github.com/o/r/pull/7"
        saved = lambda **fields: self.store.write(SNAPSHOT, {"repos": {}, "prs": {"polled_at": 1.0, "error": "", "items": [pr(url, mine=True, **fields)]}})  # noqa: E731
        saved(state="comments to address")
        self.reread()
        self.board.picked = ("#pr", url)
        with mock.patch.object(self.board, "send") as sent:
            with mock.patch.object(self.board, "answerable", return_value=url):
                self.draw()
                at = self.press(f"key:{ANSWER}")
            saved(state="comments to address", checks="FAILURE")
            self.reread()
            self.draw()
            self.assertTrue(self.board.fixable(self.board.lines(BROAD - 1)))
            self.release(at)
        sent.assert_not_called()
        self.assertEqual(self.board.picked, ("#pr", url))

    def test_a_key_for_the_whole_board_works_though_its_row_has_gone(self):
        self.board.picked = ("r", "1")
        with mock.patch.object(self.board, "refresh") as refreshed:
            self.held_over(f"key:{ord('r')}", lambda: self.store.path("r", "1").unlink())
        refreshed.assert_called_once()

    def test_a_key_never_acts_on_a_card_that_opened_after_the_press(self):
        for wanted in (f"key:{DROP}", f"key:{ord('r')}"):
            with self.subTest(wanted):
                self.board.asking, self.board.typed = None, ""
                card = Ask("r/9", "Which?", (), (), "Your answer", "answer")
                self.held_over(wanted, lambda: self.board.begin_note(card))
                self.assertIs(self.board.asking, card)
                self.assertEqual(self.board.typed, "")

    def test_a_key_never_works_the_card_link_that_came_under_it(self):
        """On a phone the keys take many rows, so a card puts its links where a key was."""
        link, narrow = f"key:{boards.LINK_KEYS['run'][0]}", 36
        card = Ask("r/2", "Which?", (), (), "Your answer", "answer", links=(("run", ""),), counted=True)
        self.draw(narrow)
        x, y = self.spot(f"key:{ANSWER}", 2)
        self.held_over(f"key:{ANSWER}", lambda: self.board.begin_note(card), narrow, along=2)
        self.assertTrue(any(y == top and left <= x < right for top, left, right, action in self.board.regions if action == link))
        self.assertEqual((self.board.asking, self.board.open), (card, None))

    def test_a_card_link_never_acts_on_the_next_card(self):
        link = f"key:{boards.LINK_KEYS['run'][0]}"
        first, second = (Ask(f"r/{key}", "Which?", (), (), "Your answer", "answer", links=(("run", ""),), counted=True) for key in ("1", "2"))
        self.board.begin_note(first)
        self.held_over(link, lambda: self.board.begin_note(second))
        self.assertIsNone(self.board.open)
        self.held_over(link, lambda: None)
        self.assertEqual(self.board.open, ("r", "2"))

    def test_a_key_never_types_into_a_filter_begun_after_the_press(self):
        self.held_over(f"key:{DROP}", lambda: self.board.press(FIND, BROAD - 1))
        self.assertEqual((self.board.finding, self.board.filter), (True, ""))

    def test_a_queued_click_on_quit_leaves(self):
        self.assertTrue(self.click_during_reload(f"key:{ord('q')}", lambda: None))


class Links(Case):
    def test_a_report_opens_with_the_run_it_was_drawn_for(self):
        report = self.store.files(run("3")) / "plan.md"
        report.write_text("The plan\n", encoding="utf-8")
        self.board.picked = self.board.unfolded = ("r", "3")
        self.held_over(("#file", str(report)), lambda: setattr(self.board, "picked", ("r", "2")))
        self.assertEqual((self.board.viewing, self.board.picked), (str(report), ("r", "3")))


class Stories(Case):
    """The story of a run folds under its decision when another row is selected."""

    def setUp(self):
        super().setUp()
        for key in self.keys:
            for name in ("plan.md", "plan-1.md"):
                (self.store.files(run(key)) / name).write_text("The plan\n", encoding="utf-8")

    def test_a_click_in_an_open_story_acts_through_random_moves_while_its_row_is_listed(self):
        """The rule always holds, whatever moves between the press and the release."""
        chance = random.Random(1452)
        landed = collections.Counter()
        for turn in range(150):
            for run_file in filter(Path.exists, (self.store.path("r", key) for key in ("0", "5"))):
                run_file.unlink()  # from the turn before
            for key in self.keys:
                self.stop(key, chance.choice(("stop", "working")))
            self.reread()
            self.board.picked, self.board.viewing, self.board.earlier, self.board.asking = None, "", False, None
            self.draw()
            drawn_for = self.shown()
            self.board.picked, self.board.unfolded = chance.choice((None, drawn_for)), drawn_for
            self.draw()
            wanted = chance.choice([f"key:{ord('e')}", ("#file", str(self.store.files(run(drawn_for[1])) / "plan.md")), drawn_for])
            at = self.press(wanted)
            for key in chance.sample([*self.keys, "0", "5"], 3):
                if chance.random() < 0.3 and self.store.exists("r", key):
                    self.store.path("r", key).unlink()
                else:
                    self.stop(key, chance.choice(("stop", "working")))
            self.board.picked = chance.choice((self.board.picked, None))
            self.reread()
            self.draw()
            listed = drawn_for in self.rows()
            before = self.board.picked, self.board.unfolded
            self.release(at)
            after = self.board.picked, self.board.unfolded
            self.draw()
            with self.subTest(turn=turn, wanted=wanted, drawn_for=drawn_for, listed=listed):
                if listed:
                    self.assertEqual((self.shown(), self.board.frame.story), (drawn_for, drawn_for))
                else:
                    self.assertEqual(after, before)
                self.assertEqual(self.board.earlier, listed and wanted == f"key:{ord('e')}")
                self.assertEqual(bool(self.board.viewing), listed and wanted[0] == "#file")
                landed[wanted if isinstance(wanted, str) else wanted[0], listed] += 1
        self.assertGreater(min(landed.values()), 3)
        self.assertEqual(len(landed), 6)

    def test_a_click_in_the_story_of_a_working_run_acts_though_the_run_stops_first(self):
        """With no decision the story shows at once. The stop folds it under the pointer."""
        for key in self.keys:
            self.stop(key, "working")
        self.reread()
        self.board.picked = ("r", "2")
        self.held_over(f"key:{ord('e')}", lambda: self.stop("2"))
        self.assertEqual((self.board.earlier, self.board.unfolded), (True, ("r", "2")))

    def test_any_button_or_link_in_the_full_page_acts_if_a_reload_leaves_it_there(self):
        """The rule always holds, at any width, for a story open or folded at the press."""
        chance = random.Random(18)
        landed = collections.Counter()
        older, report = f"key:{ord('e')}", ("#file", str(self.store.files(run("2")) / "plan.md"))
        for turn in range(150):
            width, wanted, before, after = chance.choice((NARROW, BROAD)), chance.choice((older, report, f"key:{FOLD}")), *(chance.choice(("stop", "working")) for _ in range(2))
            if wanted == f"key:{FOLD}":
                before = "stop"  # a working run has no line to fold under
            opened = wanted != f"key:{FOLD}" or chance.random() < 0.5
            self.stop("2", before)
            self.reread()
            self.board.picked = self.board.open = ("r", "2")
            self.board.viewing, self.board.earlier, self.board.unfolded = "", False, ("r", "2") if opened else None
            self.held_over(wanted, lambda: (self.stop("2", after), self.stop("0", chance.choice(("stop", "working")))), width)
            with self.subTest(turn=turn, width=width, wanted=wanted, before=before, after=after, opened=opened):
                self.assertEqual((self.board.open, self.board.earlier, self.board.viewing), (("r", "2"), wanted == older, report[1] if wanted == report else ""))
                if after == "stop":
                    self.assertEqual(self.board.unfolded == ("r", "2"), not opened if wanted == f"key:{FOLD}" else True)
                landed[wanted, before, after] += 1
        self.assertGreater(min(landed.values()), 3)
        self.assertEqual(len(landed), 10)

    def test_a_button_that_has_gone_from_the_full_page_leaves_the_fold_as_it_was(self):
        self.stop("2", "working")
        self.reread()
        self.board.picked = self.board.open = ("r", "2")
        self.held_over(f"key:{ord('e')}", lambda: (self.stop("2"), (self.store.files(run("2")) / "plan-1.md").unlink()))
        self.assertEqual((self.board.earlier, self.board.open, self.board.unfolded), (False, ("r", "2"), None))

    def test_a_link_whose_row_has_gone_leaves_the_fold_as_it_was(self):
        self.board.picked = self.board.unfolded = ("r", "3")
        self.held_over(("#file", str(self.store.files(run("3")) / "plan.md")), lambda: self.store.path("r", "3").unlink())
        self.assertEqual((self.board.viewing, self.board.unfolded), ("", None))

    def test_the_line_that_opens_a_story_opens_the_one_it_was_drawn_for(self):
        self.draw()
        first = self.shown()
        self.held_over(f"key:{FOLD}", lambda: self.stop("0"))
        self.assertEqual((self.board.picked, self.board.unfolded), (first, first))

    def test_a_story_stays_folded_when_the_list_moves_with_no_click(self):
        self.draw()
        self.board.unfolded = self.shown()
        self.stop("0")
        self.reread()
        self.draw()
        self.assertIsNone(self.board.unfolded)

    def test_a_key_that_has_gone_leaves_the_fold_as_it_was(self):
        self.draw()
        first = self.shown()
        self.board.unfolded = first
        self.held_over(f"key:{ord('e')}", lambda: (self.stop("0"), (self.store.files(run(first[1])) / "plan-1.md").unlink()))
        self.assertEqual((self.board.earlier, self.board.picked, self.board.unfolded), (False, None, None))


class TabsAndChips(Case):
    def test_a_filter_that_has_gone_does_nothing(self):
        """The chips go once the pile is in one repo."""
        self.store.save(Run(repo="q", key="1", repo_path="/", base="main", pipeline=PIPELINE, stands="stop", reason="Stuck"))
        self.reread()
        self.held_over("filter:q", lambda: self.store.path("q", "1").unlink())
        self.assertEqual(self.board.filter, "")

    def test_a_tab_queued_during_a_reload_is_the_one_drawn_there(self):
        """The header gets shorter, so another tab comes under the pointer."""
        def fewer():
            for key in self.keys:
                self.store.path("r", key).unlink()

        self.draw()
        old = self.spot(f"tab:{DELIVERY}")
        self.click_during_reload(f"tab:{DELIVERY}", fewer, along=-1)
        self.assertEqual(self.board.tab, DELIVERY)
        self.board.tab = NOW
        self.draw()
        self.assertNotEqual(self.spot(f"tab:{DELIVERY}"), old)

    def test_a_tab_still_switches_on_the_press(self):
        self.draw()
        self.press(f"tab:{BACKLOG}")
        self.assertEqual((self.board.tab, self.board.grab), (BACKLOG, None))

    def test_a_filter_queued_during_a_reload_is_the_one_drawn_there(self):
        def other(key):
            self.store.save(Run(repo="q", key=key, repo_path="/", base="main", pipeline=PIPELINE, stands="stop", reason="Stuck"))

        other("1")
        self.reread()
        self.click_during_reload("filter:r", lambda: [other(str(n)) for n in range(2, 9)])  # the repo with most goes first
        self.assertEqual(self.board.filter, "r")
        self.board.filter = ""
        self.draw()
        self.assertLess(self.spot("filter:q"), self.spot("filter:r"))


class Streams(Case):
    def test_a_press_two_redraws_behind_does_nothing(self):
        """A key ahead of it in the queue took a redraw, so nobody can say which screen it was on."""
        self.click_during_reload(("r", "3"), lambda: self.stop("1", "working"), before=(ord("e"),))
        self.assertIsNone(self.board.picked)

    def test_a_burst_gets_one_redraw(self):
        terminal = Terminal(BROAD, lambda: terminal.waiting.extend([(5, 5, WHEEL_DOWN)] * 20), lambda: None)
        with mock.patch.object(self.board, "wheel") as wheel:
            self.loop(terminal)
        self.assertEqual((wheel.call_count, terminal.draws), (20, 3))  # at the start, for the burst and after a quiet second

    def test_a_stream_that_never_ends_still_gets_its_redraws(self):
        clock = [0.0]

        class Endless(Terminal):
            def getch(self):
                clock[0] += RELEASE_WAIT / 1000 / 50
                if self.draws > 5 or clock[0] > 60:
                    raise Left
                self.event = (5, 5, WHEEL_DOWN)
                return curses.KEY_MOUSE

        terminal = Endless(BROAD)
        with mock.patch("time.perf_counter", lambda: clock[0]), mock.patch.object(self.board, "wheel") as wheel:
            self.loop(terminal)
        self.assertGreater(terminal.draws, 5)
        self.assertGreater(wheel.call_count, 100)

    def test_a_drag_held_through_a_redraw_copies_what_is_highlighted(self):
        self.draw()
        self.board.mouse(0, 6, PRESS, BROAD - 1)
        self.board.mouse(4, 6, MOVE, BROAD - 1)
        self.draw()
        self.board.painted[6] = [(0, "hello world")]
        self.release((4, 6))
        self.board.engine.tools.copy.assert_called_once_with("hello")
        self.assertIsNone(self.board.picked)

    def drag(self, start, end, width=BROAD):
        for at, state in ((start, PRESS), (end, MOVE), (end, RELEASE)):
            self.board.mouse(*at, state, width - 1)

    def test_a_release_queued_before_a_redraw_copies_what_was_lit_then(self):
        self.draw()
        self.board.mouse(0, 6, PRESS, BROAD - 1)
        self.board.mouse(4, 6, MOVE, BROAD - 1)
        self.draw()
        self.board.painted[6] = [(0, "hello world")]
        self.board.before = self.board.frame
        self.draw()
        self.board.painted[6] = [(0, "other words")]
        self.release((4, 6))
        self.board.engine.tools.copy.assert_called_once_with("hello")

    def test_a_drag_queued_before_the_panel_went_keeps_to_the_panel(self):
        self.draw()
        edge = self.board.edge
        self.board.painted[6] = [(0, "list side"), (edge + 2, "panel side")]
        self.board.before = self.board.frame
        self.draw(NARROW)
        self.drag((edge + 11, 6), (0, 6), NARROW)
        self.board.engine.tools.copy.assert_called_once_with("panel side")

    def test_a_drag_two_redraws_behind_copies_nothing(self):
        """Not even after an earlier drag that a redraw had lit."""
        self.draw()
        self.board.mouse(0, 6, PRESS, BROAD - 1)
        self.board.mouse(4, 6, MOVE, BROAD - 1)
        self.draw()
        self.release((4, 6))
        self.board.engine.tools.copy.reset_mock()
        y =self.spot(("r", "3"))[1]
        self.click_during_reload(("r", "3"), lambda: self.stop("1", "working"), before=(ord("e"), (0, y, PRESS), (30, y, MOVE), (30, y, RELEASE)))
        self.board.engine.tools.copy.assert_not_called()

    def test_a_drag_already_lit_still_copies_two_redraws_behind(self):
        self.draw()
        self.board.mouse(0, 6, PRESS, BROAD - 1)
        self.board.mouse(4, 6, MOVE, BROAD - 1)
        self.board.before = boards.Frame()
        self.draw()
        self.board.painted[6] = [(0, "hello world")]
        self.release((4, 6))
        self.board.engine.tools.copy.assert_called_once_with("hello")


if __name__ == "__main__":
    unittest.main()

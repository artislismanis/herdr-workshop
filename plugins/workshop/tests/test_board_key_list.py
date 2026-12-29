"""One list of the keys on the board, read by the footer, the key press and the check after a move: docs/reference/board.md."""

import isolation  # noqa: F401
import collections
import unittest
from unittest import mock

from board_acceptance_world import CHANGES, NOW, TABS, WIDTH, World, url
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


if __name__ == "__main__":
    unittest.main()

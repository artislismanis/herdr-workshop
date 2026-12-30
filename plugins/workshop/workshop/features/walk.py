"""`D` opens the open questions one after the other: walk.md."""

from typing import TYPE_CHECKING, NamedTuple

from ..engine_base import MERGES
from ..stopcards import Ask, numbered
from .asks import UNREADABLE

if TYPE_CHECKING:
    from ..board import Board
    from ..boardview import Row
    from ..store import Run


class Place(NamedTuple):
    key: str  # what its cards have as their key
    stop: tuple[str, ...]  # as the walk began, so a later stop never takes its answer
    number: str  # as the list numbers it, or its key where it has none


def questions(board: "Board", tab: int) -> dict[str, tuple["Row", "Run | None"]]:
    """The rows of a tab that a walk holds, by the key of their cards. A stop whose card offers to merge listed PRs is left to `a`."""
    return {key: (row, run) for row, run, key in board.stops(tab) if not (run and (board.store.folder(run) / MERGES).exists())}


class Walk:
    def __init__(self, board: "Board", found: dict[str, tuple["Row", "Run | None"]], tab: int) -> None:
        self.board, self.tab, self.at = board, tab, 0
        self.places = [Place(key, board.stop_of(run) if run else (row.key,), str(row.asked.number) if row.asked else key) for key, (row, run) in found.items()]

    @property
    def place(self) -> Place:
        return self.places[self.at]

    def go(self) -> bool:
        """Opens the question it's at, or the first after it that it can. False once none is left."""
        while self.at < len(self.places):
            self.board.open, self.board.viewing, self.board.offset, self.board.side = None, "", 0, 0
            if self.opened():
                return True
            self.at += 1
        return False

    def opened(self) -> bool:
        board = self.board
        try:
            if not (found := self.waiting("it's skipped")):
                return False
            board.open_stop(*found)
        except UNREADABLE as failed:
            board.say(f"The card of {self.place.key} can't be read: {failed}")
        cards = [board.asking, *(board.queue if board.series else [])] if board.asking else []
        if any(command == "merge-listed" for card in cards for _, command, _ in card.options):  # a set left halfway can hold one after its list has gone
            board.asking, board.series = None, False
            board.say(f"{self.place.key} has PRs to merge, so it stays on `a`.")
        if board.asking is None:
            board.failed = True  # why it was skipped stays until a key
            return False
        return True

    def waiting(self, outcome: str) -> tuple["Row", "Run | None"] | None:
        """Its row and run, where it still waits at the stop it was at as the walk began. Otherwise the board says `outcome`."""
        self.board.reload()
        found = questions(self.board, self.tab).get(self.place.key)
        if found and self.board.stop_now(self.place.key) == self.place.stop:
            return found
        self.gone(outcome)
        return None

    def gone(self, outcome: str, wrote: tuple[str, ...] = ()) -> None:
        number = self.place.number
        self.board.say_moved(self.place.key, wrote, f"{f'Decision {number}' if number.isdecimal() else number} was settled or put off elsewhere, so {outcome}.")

    def leave(self, asking: Ask, later: bool) -> None:
        """`s` and `z` leave the question open. `z` then asks how long to put it off."""
        self.board.put_down(asking)
        if later and (found := self.waiting("it's skipped")):
            self.board.begin_snooze(found[0])

    def after(self, escaped: bool) -> None:
        """Once a key on a card is handled. A card that closed leads to the next question, and `esc` ends the walk."""
        if self.board.asking is not None:
            return
        self.at += 1
        if escaped or not self.go():
            self.board.walking = None

    def heading(self, place: str, question: str) -> tuple[str, str]:
        """The title and the question of a card in the walk. `place` is its place in a set, such as `2 of 3`."""
        title = f"Decision {self.at + 1} of {len(self.places)}"
        return f"{title}, question {place}" if place else title, f"{self.board.asking and self.board.asking.decision or self.place.key}  {question}"


def key_lines(asking: Ask, choice: int | None, snoozing: bool) -> list[str]:
    """The keys of the walk, as they act on the row that's picked."""
    send = "enter send and go to the next"
    if snoozing:
        return ["up and down pick    enter snooze and go to the next    esc stop"]
    if not asking.options:
        return [f"{send}    esc stop"]
    if choice == len(asking.options):  # where `s` and `z` are letters
        return [send, "up arrow, then s skip and z later    esc stop"]
    numbers = numbered(asking)
    picks = f"{min(numbers)}-{max(numbers)}" if asking.counted and len(numbers) > 1 else "up and down"
    return [f"{picks} pick    {send}", "s skip    z later    esc stop"]

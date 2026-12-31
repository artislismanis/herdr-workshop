"""The board: what's with agents, what's with you and what's coming. It reads local files only, so opening it costs no tokens or API calls."""

import curses
import json
import locale
import os
import re
import sys
import textwrap
import threading
import time
from collections import Counter
from collections.abc import Callable
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Any, NamedTuple, Protocol

from . import followups, hidden, record_files, stopcards, work_item_copy
from .backlog import SNAPSHOT
from .blocking import Queue, queue_of
from .boardlog import OWN, Record
from .boardview import APPLY, ASK_AGAIN, DONE_HOURS, FOLD, HELD, MERGES_ITSELF, OPERATE_HOURS, PERSON, RESPOND, SIGNS, TICKS_STOPPED, WITH_PRINCIPAL, TickMerges, Line, Row, Span, Standing, Work, ago, backlog, by_ref, log_figures, moved_at, cell, checks_hold, clean, columns, deliveries, document, drill, files_name, full_pile, latest_name, merging_line, number_of, pulse, now_view, only, operations, plain, pr_rows, pull, pull_story, pulls, refs, rule, run_for, title_in, work_item_view, timeline, usage_line, usage_view, watch_notes, wrapped
from .transcripts import transcripts
from .launch import load_held
from .operator import asked_of, left, question, suggestion
from .engine import APPROVALS, CI_LIVE, STOPS, SWEEP_EVERY, SWEEPS, Engine
from .card import RECOMMENDED, joined, spell
from .engine_base import BASES, BESIDE, CANCELLED, DROPPED, TICK_MERGES, MERGED_PRS, MERGING, PR_BODY, VERDICTS, at_gate, same_pr, usual
from .engine_interventions import NOTES_CLOSED
from .merging import saved_tick_merges
from .pipeline import RISKS
from .pr_folds import SENT
from .where import WHERE
from .review import read_agent_file
from .prs import FAILING
from . import settle
from .settle import SETTLED, SNOOZED, Hold
from .stopcards import ACCEPTS_HOOKS, ANSWERS, APPLY_EDIT, BRIEF, CARRY_ON, CLASH, DROP_IT, GO_ON, KEEPS_SECRET, MERGE_ROW, PROPOSAL_LINES, SEND_BACK, TALK, TALK_ROW, WEIGHED, Ask, named, numbered, weighed, with_talk  # noqa: F401  # tests import some from here
from .shell import ToolError
from .stops import SAID_MOVED, mark, meant
from .tools import HANDED_STOP
from .store import FOCUS, HERDR, SIZING, Run, Unreadable
from .system import Meter
from .throttle import hours_of
from .tools import HeadMoved
from .updates import CHECKOUT, INSTALLED, STATE as UPDATE, command as update_command, managed
from .usage import samples

SKIPPED = "skipped.json"
TABS = ("Now", "Backlog", "Delivery", "Review", "Operate", "Shipped", "Usage")  # what to do, the order work moves through, then how it went
NOW, BACKLOG, DELIVERY, REVIEW, OPERATE, SHIPPED, USAGE = range(7)
TOP = 1  # a gap under herdr's tab bar
WHEEL = 3
MESSAGE_SECONDS = 5
RETRY_SECONDS = 5  # between tries of a read that fails
UNWRITTEN_SECONDS = 30  # between looks for what moves rows and writes no file
ENTER_HELD_SECONDS = 1
CLICKS = curses.BUTTON1_PRESSED | curses.BUTTON1_RELEASED | curses.BUTTON4_PRESSED | curses.BUTTON5_PRESSED | curses.REPORT_MOUSE_POSITION
DRAGS_ON, DRAGS_OFF = "\033[?1002h", "\033[?1002l"
PASTES_ON, PASTES_OFF = "\033[?2004h", "\033[?2004l"  # marks a paste, so a line break in one isn't enter
BACK_OFF_SECONDS = 600  # each poll takes from GitHub's hourly limit, so a used up one is left alone
PASTE_START, PASTE_END = b"[200~", b"\033[201~"
PASTE_LIMIT = 100_000
NOTE_ROWS = 6
BRIEF_ROWS = 2  # a line that runs longer is cut, as the report above has it in full
KEPT = "Kept with: "
KEPT_COLUMNS = 60  # the keep offer cuts each answer here, so it can't push the asks off screen
UNPICKED_ENTER = "Pick a row first, or type an answer."
EMPTY_ENTER = "Type an answer first, or pick a row."
CRAMPED = "The whole sum-up doesn't fit, so this card takes no yes. Make the window bigger, or read it with `workshop needs-you`."
OPTION_ROWS = 3  # an option that isn't picked is cut here, so it can't push the picked one off screen
CURSOR = "▌"
CTRL_U, CTRL_W = 21, 23
JITTER = 2  # a press that moves less than this along a row is still a click
RELEASE_WAIT = 200  # milliseconds a press waits for its release before the board redraws
PAGE = 10
PANEL_WIDTH = 130  # below this a window can't hold a list and a detail side by side
LIST_SHARE = 55  # percent of the window for the list
PHONE_WIDTH = 56  # a phone mirrors the pane at its desktop size, so the board draws this narrow by hand
PHONE = ord("w")
ESCAPE = 27
TAB_KEY = ord("\t")
AI_REVIEW = ord("a")  # with nothing stopped under it, where the same key answers
AI_REVIEW_OTHER = ord("A")  # the mode you don't usually use
CLAIM = ord("m")
MERGE = ord("M")
PREPARE = ord("p")
QUEUE_KEY = ord("Q")
FIND = ord("/")
PRINCIPAL = ord("L")
UPDATE_KEY = ord("u")
SNOOZE = ord("z")
WALK = ord("D")
SHOW = ord("s")  # the list under Done lately, or under Snoozed on Now
SIZE = "size"  # the command that reads a work item's size before it's asked
CHOOSE_REPO = "choose-repo"  # stays on the board: its answer leads to the next question
CHOOSE_SIZE = "choose-size"  # so does this one, as the risk is asked next
SNOOZE_NOW = "snooze"  # kept on the board: it only writes a file
CHOOSE_STEP = "choose-step"  # and this one, asked after your change at a gate, which it then sends
DECIDE = "decide"  # answers a question from the Principal, by its number
CHOOSE_BACK = "choose-back"  # which step the card of steps picked, sent as `send-to`
RENEWED = ("re-review", "new commits")
LINK_KEYS = {"report": (18, "^R"), "diff": (4, "^D"), "run": (7, "^G")}  # control codes, as a letter or digit would type into your answer
ENTERS = (10, 13, curses.KEY_ENTER)
BACKSPACES = (8, 127, curses.KEY_BACKSPACE)
TALK_FIRST = ord("t")
REPORT = ord("v")
Action = str | tuple[str, str]
STAMPED = ("runs", "events.jsonl", SNAPSHOT, SKIPPED, FOCUS, APPROVALS, MERGING, SETTLED, SNOOZED, BASES, DROPPED, CANCELLED, TICK_MERGES, MERGED_PRS, VERDICTS, "asks.json", followups.STATE)  # a change to one of these is read
ASKED = STAMPED.index("asks.json")
GRACE = 0.05  # seconds the loop waits for a read before it takes keys beside it


class Frame(NamedTuple):
    """One screen as drawn, so a click is judged by what the person saw."""

    regions: list[tuple[int, int, int, Action]] = []
    painted: dict[int, list[tuple[int, str]]] = {}
    view: tuple[Any, ...] = ()
    ref: tuple[str, str] | None = None  # what the keys on it act on
    card: Ask | None = None
    edge: int = 0
    right: int = 0
    rows: int = 0
    story: tuple[str, str] | None = None  # the row whose story was open on it


class Target(NamedTuple):
    action: Action
    label: str
    frame: Frame


class Shown(NamedTuple):
    """What a read goes by, taken from the board on the thread that takes the keys."""

    seen: tuple[int, ...] | None
    events: list[dict[str, Any]]
    restarts: int
    runs: list[Run]
    last: dict[tuple[str, str], str]
    put_off: bool


class Read(NamedTuple):
    """What one read of the files found. `fields` are the board's, and empty where only the log grew by the board's own events."""

    seen: tuple[int, ...]
    events: list[dict[str, Any]]
    by_run: dict[tuple[str, str], list[dict[str, Any]]]
    restarts: int
    fields: dict[str, Any]
    standing: Standing | None
    took: float


class Aside:
    """A read at work beside the keys."""

    def __init__(self, work: Callable[[], Read]) -> None:
        self.work, self.done = work, threading.Event()
        self.found: Read | None = None
        self.failed: BaseException | None = None

    def run(self) -> None:
        try:
            self.found = self.work()
        except BaseException as failed:  # raised again on the thread that takes the keys, so it ends the board as it would there
            self.failed = failed
        finally:
            self.done.set()


class Keys(Protocol):
    def getch(self) -> int: ...
    def timeout(self, delay: int) -> None: ...


def shortened(words: str) -> str:
    return cell(" ".join(words.split()), KEPT_COLUMNS).rstrip()




def unfinished(text: str, width: int) -> str:
    """`text` ending in `…`, as the line it starts goes on."""
    return cell(f"{text.removesuffix('…')}…", width).rstrip()


def marked(asking: Ask) -> bool:
    return asking.short.picked is not None if asking.short else asking.recommended  # as `note` draws the mark, which a stop of workshop's own lacks


def opens_unpicked(asking: Ask) -> bool:
    """Whether `enter` alone must send nothing: docs/reference/board.md."""
    return asking.command == "drop" or not marked(asking) and sum(command != TALK for _, command, _ in asking.options) > 1


def picks(lines: list[Line]) -> list[tuple[str, str]]:
    """What can be selected, in the order it's read."""
    return list(dict.fromkeys(ref for line in lines for _, ref in refs(line)))


def you_typed(words: tuple[str, ...]) -> str:
    return f"You typed: {' / '.join(words)}" if words else ""




# What each size means, and the flag that prepares a work item that way.
SIZE_CHOICES = {"S": ("S  No talk unless the risk is high", "--small"), "M": ("M  One talk, two at high risk", "--medium"), "L": ("L  Two talks", "--large")}
RISK_CHOICES = {level: (level, f"--{level}-risk") for level in RISKS}
ANSWER = ord("a")
DROP = ord("d")
LOOK = ord("n")  # a look at once, on a run that waits for data


class Key(NamedTuple):
    """A use of a key that is in the footer or acts on a row. `rule` finds what it acts on, and is falsy where this use is off."""

    codes: tuple[int, ...]  # a click in the footer presses the first
    rule: Callable[..., Any]  # takes the board and its lines
    act: Callable[..., Any]  # takes the board, what `rule` found and the lines. False means leave
    words: Callable[..., str] = lambda board, found, lines: ""  # as `act`. Empty where the footer leaves the key out
    anywhere: bool = False  # does the same whichever row is selected


def says(words: str) -> Callable[..., str]:
    return lambda board, found, lines: words


def on_run(action: int, act: Callable[..., Any], code: int = 0) -> Key:
    """A key on a run that takes `action`. With a `code` of its own it has no words in the footer."""

    def rule(board: "Board", lines: list[Line]) -> Run | None:
        run = board.target(lines)
        return run if action in board.run_actions(run) else None

    words = says("") if code else lambda board, run, lines: board.run_actions(run)[action]
    return Key((code or action,), rule, act, words)


# In the order of the footer. Where two entries share a key, the first whose rule holds has it.
KEYS = (
    Key((ESCAPE,), lambda board, lines: board.open or board.viewing, lambda board, *_: board.back(), lambda board, *_: "esc back" if board.open else "", anywhere=True),
    Key((TAB_KEY,), lambda board, lines: not board.open, lambda board, *_: board.turn(1), lambda board, found, lines: "" if board.stopped(lines) else "tab switch", anywhere=True),
    Key((curses.KEY_BTAB,), lambda board, lines: not board.open, lambda board, *_: board.turn(-1), anywhere=True),
    Key(ENTERS, lambda board, lines: True, lambda board, found, lines: board.enter(board.selected(lines)), lambda board, found, lines: board.enter_words(lines)),
    Key((ANSWER,), lambda board, lines: board.principal_row(board.open or board.selected(lines)), lambda board, row, lines: board.begin_note(board.principal_ask(row)), says("a answer")),
    on_run(ANSWER, lambda board, run, lines: board.begin_series(run)),
    on_run(LOOK, lambda board, run, lines: board.send("retry", named(run), stop=board.stop_of(run))),
    on_run(DROP, lambda board, run, lines: board.begin_note(board.drop_ask(run))),
    on_run(ANSWER, lambda board, run, lines: board.talk_first(run), TALK_FIRST),
    on_run(ANSWER, lambda board, run, lines: board.open_report(run), REPORT),
    on_run(ANSWER, lambda board, run, lines: board.open_diff(run), LINK_KEYS["diff"][0]),
    Key((AI_REVIEW,), lambda board, lines: board.fixable(lines), lambda board, url, lines: board.send("fix-ci", url), says("a fix CI")),
    Key((AI_REVIEW,), lambda board, lines: board.askable(lines), lambda board, url, lines: board.send("rerequest", url), says("a re-review")),
    Key((AI_REVIEW,), lambda board, lines: board.answerable(lines), lambda board, url, lines: board.send("reply", url), says("a ai reply")),
    Key((AI_REVIEW,), lambda board, lines: board.unreviewed(lines), lambda board, url, lines: board.send("pr", url), says("a ai review")),
    Key((AI_REVIEW_OTHER,), lambda board, lines: board.unreviewed(lines), lambda board, url, lines: board.send("pr", url, f"--{board.other_mode()}"), lambda board, *_: f"A ai review, {board.other_mode()}"),
    Key((CLAIM,), lambda board, lines: board.claimable(lines), lambda board, run, lines: board.send("claim", named(run)), says("m claim")),
    Key((MERGE,), lambda board, lines: board.mergeable(lines), lambda board, found, lines: board.ask_merge(*found), lambda board, found, lines: "M merge" if found[0] else ""),  # a tuple, so the key also says why it can't
    Key((PREPARE,), lambda board, lines: board.tab == BACKLOG, lambda board, found, lines: board.ask_to_prepare(board.open or board.selected(lines)), says("p prepare")),
    Key((QUEUE_KEY,), lambda board, lines: board.queueable(lines), lambda board, work_item, lines: board.queue_work_item(work_item), says("Q queue")),
    Key((SNOOZE,), lambda board, lines: board.snoozable(lines), lambda board, row, lines: board.snooze(row.ref, "wake") if row.group == "Snoozed" else board.begin_snooze(row), lambda board, row, lines: "z wake" if row.group == "Snoozed" else "z snooze"),
    Key((SHOW,), lambda board, lines: board.tab not in (BACKLOG, SHIPPED, USAGE) and not board.open, lambda board, *_: setattr(board, "shown", not board.shown), lambda board, *_: "s hide list" if board.shown else "s as a list", anywhere=True),
    Key((WALK,), lambda board, lines: True, lambda board, *_: board.walk(), lambda board, *_: "D walk" if board.walkable() else "", anywhere=True),
    Key((UPDATE_KEY,), lambda board, lines: board.behind(), lambda board, *_: board.send("update"), says("u update"), anywhere=True),
    Key((ESCAPE,), lambda board, lines: board.filter, lambda board, *_: setattr(board, "filter", ""), lambda board, *_: f"esc clear /{board.filter}", anywhere=True),
    Key((FIND,), lambda board, lines: board.tab != USAGE and not board.open, lambda board, *_: board.start_filter(), lambda board, *_: "" if board.filter else "/ filter", anywhere=True),
    Key((ord("g"),), lambda board, lines: True, lambda board, found, lines: board.jump(board.open or board.selected(lines)), lambda board, found, lines: board.workspace_words(lines)),
    Key((ord("o"),), lambda board, lines: board.link(lines), lambda board, url, lines: board.open_row_link(url, lines), says("o link")),
    Key((PHONE,), lambda board, lines: True, lambda board, *_: board.turn_phone(), lambda board, *_: "w wide" if board.phone else "w phone", anywhere=True),
    Key((PRINCIPAL,), lambda board, lines: True, lambda board, *_: board.send("lead"), says("L chat"), anywhere=True),
    Key((ord("r"),), lambda board, lines: True, lambda board, *_: board.refresh(), says("r refresh"), anywhere=True),
    Key((ord("q"),), lambda board, lines: True, lambda board, *_: board.quit(), lambda board, *_: "" if board.open else "q close" if board.viewing else "q quit", anywhere=True),
)


class Board:
    def __init__(self, engine: Engine, cfg: dict[str, Any], clock: Callable[[], float] = time.time) -> None:
        self.engine, self.store, self.cfg, self.clock = engine, engine.store, cfg, clock
        self.framed: dict[int, list[Line]] | None = None  # the lines for each width, kept only while a frame draws
        self.stood: Standing | None = None  # the standing for the same frame
        self.decisions: list[Any] = []  # the numbered list of `workshop needs-you`, built where a state file changed
        self.runs: list[Run] = []
        self.events: list[dict[str, Any]] = []
        self.by_run: dict[tuple[str, str], list[dict[str, Any]]] = {}
        self.last: dict[tuple[str, str], str] = {}
        self.log, self.restarts = self.store.log, 0  # the one `Store.history` reads, so the log is kept once
        self.parsed: dict[str, tuple[tuple[int, int, int], Run]] = {}  # what each run file gave, for `Store.all`
        self.reading = threading.Lock()  # one read at a time, as they share the log and the parsed runs
        self.aside: Aside | None = None  # the read at work beside the keys
        self.ready: Read | None = None  # one that has ended, on its way to `reload`
        self.meter = Meter()
        self.caught = 0.0
        self.hold, self.tick_merges = Hold(), TickMerges()
        self.saved: Any = None  # the `owners.Saved` of the last read
        self.apart: dict[tuple[str, str], Run | None] = {}  # as the last standing has it
        self.unwritten_then: tuple[bool, bool] | None = None
        self.checked = float("-inf")  # when those were last looked for
        self.snapshot: dict[str, Any] = {}  # these stand empty where the first read fails
        self.skipped, self.approvals, self.merging, self.bases = {}, {}, {}, {}
        self.unreadable, self.retry_at = "", 0.0  # the line on a read that fails, and when to try again
        self.shown = False  # the list under Done lately, or under Snoozed on Now
        self.snoozing: tuple[str, str] | None = None  # the row a snooze card is for
        self.news = 0  # counts the reads that found more in the log than the board's own events
        self.worked: dict[str, tuple[tuple[Any, ...], Any]] = {}  # what `from_log` keeps, each with what it was worked out from
        self.chosen: tuple[list[Line] | None, list[tuple[str, str]]] = (None, [])  # the last list asked about, and its choices
        self.put_off = False  # a notification waits for the open card to close
        self.titles: dict[tuple[str, str], tuple[tuple[int, int, int], str]] = {}  # by run, with its `work-item.md` as it was read
        self.tab, self.offset = NOW, 0
        self.picked: tuple[str, str] | None = None
        self.open: tuple[str, str] | None = None
        self.viewing = ""
        self.side = 0  # how far the panel has scrolled
        self.earlier = False  # older rounds' reports showing
        self.unfolded: tuple[str, str] | None = None  # the row whose story you opened under its decision. Any other row starts folded
        self.message, self.said, self.refreshing, self.seen, self.reopen = "", 0.0, False, None, False
        self.pending: list[tuple[str, ...]] = []  # commands in the order you gave them, the running one first
        self.sending = threading.Lock()
        self.grab: tuple[int, int] | None = None  # where a press was, until its release
        self.reach: tuple[int, int] | None = None  # how far the drag has got
        self.lit = False  # whether a redraw has shown that drag
        self.pressed: Target | None = None  # what was drawn under that press
        self.frame = Frame()
        self.before: Frame | None = None  # the screen that queued input was aimed at, or None once the queue is empty
        self.painted: dict[int, list[tuple[int, str]]] = {}  # what's on each row, since a drag selects what's drawn
        self.edge, self.right, self.rows = 0, 0, 0
        self.asking: Ask | None = None
        self.typed = ""
        self.cursor = 0
        self.looking = False  # something was opened from the card, so it makes room
        self.takes_enter_at = 0.0
        self.cramped = False  # the card as last drawn has no room for a whole sum-up, so it takes no yes
        self.choice: int | None = 0  # which option the card has selected, or none yet. Past the last is your own words
        self.follow: dict[str, Ask | None] = {}  # the runs whose answer was sent, each with any offer of a standing decision
        self.answered_at: dict[str, tuple[str, ...]] = {}  # the stop each of those was answered at
        self.refused: list[str] = []  # runs whose queued answer was refused, for the screen's thread to draw
        self.checks: dict[tuple[str, ...], tuple[tuple[str, ...], tuple[Callable[[], None], ...], tuple[str, ...], tuple[str, Ask | None] | None]] = {}  # a command's stop, logs, your words, and what follows it
        self.sizing: list[str] = []  # what you've asked to prepare, until each one's size is asked
        self.rating: dict[str, Any] = {}  # what was found for the work item whose size is being asked
        self.moved: dict[str, str] = {}  # each PR whose merge was refused, with its head now, until it's asked about again
        self.reasked: set[str] = set()  # asked about again since you last pressed M on it
        self.series = False  # several decisions, answered one card at a time
        self.walking: Any = None  # the walk that `D` began
        self.opener: tuple[Ask, tuple[str, int]] | None = None  # a second card, and the pick that opened it, logged once it sends
        self.queue: list[Ask] = []
        self.given: list[tuple[str, str, str]] = []  # the ask, command and words of each answer so far
        self.paused: dict[str, tuple[Ask, list[Ask], list[tuple[str, str, str]], tuple[str, ...]]] = {}  # the last is the stop it was asked at
        self.failed = False  # a failure stays until a key, so it can be read
        self.unread: list[str] = []  # the messages joined in one that stays
        self.printed: dict[str, tuple[str, ...]] = {}  # typed words a run's card shows until it closes
        self.drafts: dict[tuple[str, str, tuple[str, ...]], str] = {}  # what esc left, by run, command and stop
        self.regions: list[tuple[int, int, int, Action]] = []
        self.finding, self.filter = False, ""  # typing a filter, and what the list is narrowed to
        self.phone = False
        self.focused: float | None = None  # when the notification the board last opened on was sent
        self.record = Record(self.store, clock)
        self.record.begin()
        from .features import board_timing  # here, as `workshop update` loads no feature file

        self.timing = board_timing.Timing(self.store, clock)
        self.reload()
        self.looked = self.piles()  # what each tab held when you last looked, so what's arrived since gets a dot
        from .features import board_errors  # here, as `workshop update` loads no feature file

        if stopped := board_errors.unsaid(self.store.root):
            self.say(stopped)
            self.failed = True

    def stamp(self, names: tuple[str, ...] = STAMPED) -> tuple[int, ...]:
        paths = map(self.store.state_path, names)
        return tuple(p.stat().st_mtime_ns if p.exists() else 0 for p in paths)

    def reload(self) -> bool:
        """Whether a file had changed. The new state is in place once it returns. `look` hands it a read made beside the keys."""
        found, self.ready = self.ready, None
        if found is None:
            self.aside = None  # it began before this read, so it's never shown
            try:
                self.look_for_unwritten()
                if (stamp := self.stamp()) == self.seen and not self.unreadable:
                    return False
                found = self.read(stamp, self.was())
            except Exception as failed:
                self.cant_read(failed)
                return False
        self.show(found)
        self.unreadable = ""
        return True

    def cant_read(self, failed: BaseException) -> None:
        """What the board last showed stays, and the read is tried again: docs/reference/board.md"""
        from .features import board_errors  # here, as `workshop update` loads no feature file

        self.unreadable = f"Can't read the files, trying again. {board_errors.words(failed)}"
        self.retry_at = self.clock() + RETRY_SECONDS
        board_errors.save(self.store.root, failed, self.clock())

    def look(self) -> None:
        """The loop's reload. The files are read beside the keys, so a slow read holds none of them up: docs/reference/board.md"""
        if self.aside is None:
            if self.unreadable and self.clock() < self.retry_at:
                return
            try:
                self.look_for_unwritten()
                stamp = self.stamp()
            except OSError as failed:
                self.cant_read(failed)
                return
            if stamp == self.seen and not self.unreadable:
                return
            self.aside = Aside(partial(self.read, stamp, self.was()))
            threading.Thread(target=self.aside.run, daemon=True).start()
            self.aside.done.wait(GRACE)
        if not self.aside.done.is_set():
            return
        aside, self.aside = self.aside, None
        if aside.failed:
            if not isinstance(aside.failed, Exception):
                raise aside.failed
            self.cant_read(aside.failed)
            return
        assert aside.found
        self.ready, started = aside.found, time.perf_counter() - aside.found.took
        if self.reload():
            self.took("reads", started)

    def unwritten(self, live: bool, tick_merges: TickMerges) -> tuple[bool, bool]:
        return live, self.clock() - tick_merges.verdicts.get("at", 0) > TICKS_STOPPED

    def look_for_unwritten(self) -> None:
        """Reads afresh where a Principal chat has started or ended, or the ticks have stopped, as neither writes a file. A new title in `work-item.md` counts too. It gives a new number, and no stamp has that file."""
        from .features import asks  # here, as `workshop update` loads no feature file

        if any(one.run and one.title != asks.run_title(self.engine, one.run) for one in self.decisions):
            self.seen = None
        if self.clock() - self.checked < UNWRITTEN_SECONDS:
            return
        from . import owners  # here, as `workshop update` loads no feature file

        self.checked = self.clock()
        if self.unwritten_then != self.unwritten(owners.principal_live(self.store), self.tick_merges):
            self.seen = None

    def rate(self, saved: Any) -> Callable[[Row], tuple[str, str]]:
        """Who settles a row that has no decision."""
        from . import owners  # here, as `workshop update` loads no feature file

        return partial(owners.owner_of, saved) if saved else lambda row: (PERSON, "")

    def was(self) -> Shown:
        return Shown(self.seen, self.events, self.restarts, self.runs, self.last, self.put_off)

    def read(self, stamp: tuple[int, ...], was: Shown) -> Read:
        """Reads what changed and works out the numbered list. It can run beside the keys, so it changes nothing that shows."""
        with self.reading:
            started = time.perf_counter()
            with self.log.reading:  # `Store.history` reads this log in other threads
                events = self.log.read()
                by_run, restarts = self.log.by_run, self.log.restarts
            fields: dict[str, Any] = {}
            standing = None
            if was.put_off or self.moves_the_list(was, stamp, events, restarts):
                from . import owners  # here, as `workshop update` loads no feature file
                from .features import asks

                runs = self.store.all(self.parsed) if not was.seen or stamp[0] != was.seen[0] else was.runs  # saving a run renames a file in its folder, so a log that only grew leaves the runs as they were
                fields = {
                    "runs": runs,
                    "last": was.last | moved_at(events[len(was.events) :]) if restarts == was.restarts else moved_at(events),
                    "snapshot": self.store.read(SNAPSHOT),
                    "skipped": self.store.read(SKIPPED),
                    "approvals": self.store.read(APPROVALS),
                    "merging": self.store.read(MERGING),
                    "bases": self.store.read(BASES),
                    "hold": settle.load(self.store),
                    "tick_merges": saved_tick_merges(self.store, self.cfg, logged=by_run),
                }
                standing = self.standing_of(runs, fields["snapshot"], events, fields["hold"], fields["last"], fields["bases"], fields["tick_merges"])
                folders = self.stamp(("runs",))
                wrote: list[int] = []
                saved = fields["saved"] = owners.Saved(self.engine, self.cfg, owners.principal_live(self.store), runs, events, standing.now)
                saved.tick_merges = fields["tick_merges"]
                fields["unwritten_then"] = self.unwritten(saved.live, saved.tick_merges)
                fields["decisions"] = asks.listing(self.engine, self.cfg, asks.Seen(standing, runs, events, by_run, wrote, saved))
                # What the list writes itself, a new number or a run's folder, is no change to read again
                if wrote:
                    stamp = (*stamp[:ASKED], wrote[0], *stamp[ASKED + 1 :])
                if folders == stamp[:1] != (made := self.stamp(("runs",))) and self.store.all(self.parsed) == runs:
                    stamp = (*made, *stamp[1:])
            return Read(stamp, events, by_run, restarts, fields, standing, time.perf_counter() - started)

    def show(self, found: Read) -> None:
        """Puts a whole read in place, on the thread that takes the keys, so nothing sees half of one."""
        if not found.fields:  # only the board's own events are new
            self.seen, self.events, self.by_run = found.seen, found.events, found.by_run
            return
        self.news += self.logged_more(self.was(), found.events, found.restarts)
        assert found.standing
        standing = found.standing.take(found.fields["decisions"], self.rate(found.fields["saved"]))
        dealt_with = self.picked and self.picked not in {one.ref for one in standing.waiting()} and self.picked in self.your_pile()
        self.seen, self.events, self.by_run, self.restarts = found.seen, found.events, found.by_run, found.restarts
        vars(self).update(found.fields)
        self.framed = {}  # one standing for all that follows
        try:
            self.keep(standing)
            if dealt_with:  # so the next one is ready
                self.picked, self.viewing, self.side, self.earlier = None, "", 0, False
            self.focus()
            pile = self.your_pile()
            for run in self.runs:
                if (run.repo, run.key) in pile and self.run_actions(run).get(ANSWER):
                    self.record.shown(run, self.events_of(run))
        finally:
            self.framed, self.stood = None, None

    def moves_the_list(self, was: Shown, stamp: tuple[int, ...], events: list[dict[str, Any]], restarts: int) -> bool:
        """Not where only the log grew, by what the board logs of itself, as a tab switch does. It's judged by the lines read, as another writer may add at the same time."""
        return not was.seen or self.logged_more(was, events, restarts) or (stamp[0], *stamp[2:]) != (was.seen[0], *was.seen[2:])

    def logged_more(self, was: Shown, events: list[dict[str, Any]], restarts: int) -> bool:
        """Whether the log has more than the board's own events since `was`, or was read again from the start."""
        return restarts != was.restarts or any(e["type"] not in OWN for e in events[len(was.events) :])

    def from_log(self, name: str, make: Callable[[], Any], *also: Any) -> Any:
        """What `make` works out from the log, kept until the log, the clock hour or `also` changes. The local hour too, as some zones are half an hour off."""
        now = self.clock()
        state = (self.news, now // 3600, datetime.fromtimestamp(now).hour, *also)
        if name not in self.worked or self.worked[name][0] != state:
            self.worked[name] = (state, make())
        return self.worked[name][1]

    def focus(self) -> None:
        """Opens on what the last notification was about, once, while it still waits on you. A card half answered stays put."""
        found = self.store.read(FOCUS)
        self.put_off = bool(found and found.get("at") != self.focused and self.asking)
        if not found or found.get("at") == self.focused or self.asking:
            return
        run, pile = run_for(self.runs, tuple(found["ref"])), self.your_pile()
        ref = next((r for r in (tuple(found["ref"]), ("#pr", run.pr) if run else None) if r in pile), None)
        if ref:
            self.focused = found.get("at")
            self.tab, self.picked, self.open, self.viewing, self.offset, self.side, self.filter, self.finding = NOW, ref, None, "", 0, 0, "", False

    def your_pile(self) -> set[tuple[str, str]]:
        return {found.ref for found in self.waiting()}

    def standing(self) -> Standing:
        """What waits on you, settled and put aside, as of now. A settle it finds is kept, so it stays settled when the PR leaves the snapshot."""
        if self.stood and self.framed is not None:
            return self.stood
        found = self.standing_of(self.runs, self.snapshot, self.events, self.hold, self.last, self.bases, self.tick_merges).take(self.decisions, self.rate(self.saved))
        self.keep(found)
        return found

    def standing_of(self, runs: list[Run], snapshot: dict[str, Any], events: list[dict[str, Any]], hold: Hold, last: dict[tuple[str, str], str], bases: dict[str, Any], tick_merges: TickMerges) -> Standing:
        return Standing(runs, snapshot.get("prs", {}).get("items", []), self.engine.reviewable, events, self.clock(), hold, self.cfg.get("done_hours", DONE_HOURS), OPERATE_HOURS, last=last, bases=bases, admin=self.admin, tick_merges=tick_merges)

    def keep(self, found: Standing) -> None:
        """Keeps what it found settled, and keeps it itself for the rest of a frame."""
        self.apart = found.apart
        if found.fresh or found.lapsed or found.woke:
            unchanged = self.stamp() == self.seen
            found.keep(self.store)
            self.hold = settle.load(self.store)
            self.seen = self.stamp() if unchanged else self.seen
        if self.framed is not None:
            self.stood = found

    def waiting(self) -> list[Any]:
        return self.standing().waiting()

    def sidebar(self, run: Run) -> str:
        return self.standing().sidebar(run)

    def piles(self) -> list[set[tuple[str, str]]]:
        """What waits on you, tab by tab, for the dot that says something new arrived."""
        found = self.waiting()
        return [{w.ref for w in found if TABS[tab] in ("Now", w.tab)} for tab in range(len(TABS))]

    def title(self, run: Run) -> str:
        """Read again only where `work-item.md` has changed, as a list asks for each row's on every draw."""
        path = self.store.folder(run) / "work-item.md"
        try:
            info = os.stat(path)
        except FileNotFoundError:
            return ""
        mark = (info.st_mtime_ns, info.st_size, info.st_ino)
        if (kept := self.titles.get((run.repo, run.key))) is None or kept[0] != mark:
            kept = self.titles[run.repo, run.key] = (mark, title_in(path, run.key))
        return kept[1]

    def work_item_text(self, run: Run) -> str:
        path = self.store.files(run) / "work-item.md"
        return path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""

    def reports(self, run: Run) -> tuple[str, ...]:
        kept = [p for p in self.store.files(run).iterdir() if not record_files.is_record(p.name)]  # a record there is an old copy
        found = [p for p in [*kept, *self.store.records(run).glob("*")] if p.suffix in (".md", ".json") and not p.name.startswith("prompt-") and p.name not in (WHERE, work_item_copy.FILE, SENT)]
        return tuple(str(p) for p in sorted(found, key=lambda p: p.lstat().st_mtime, reverse=True))

    def panelled(self, width: int) -> bool:
        return width >= PANEL_WIDTH and self.tab in (NOW, DELIVERY, REVIEW, OPERATE) and not self.open

    def list_width(self, width: int) -> int:
        return width * LIST_SHARE // 100

    def viewed(self, width: int) -> list[Line]:
        path = Path(self.viewing)
        try:
            guarded = latest_name(path.name) in ("replies.json", PR_BODY)
            text = read_agent_file(path) or "" if guarded else path.read_text(encoding="utf-8", errors="replace")
        except (OSError, ValueError) as failed:
            text = str(failed)
        return document(self.viewing, text, width)

    def stop_report(self, run: Run) -> tuple[str, str]:
        return stopcards.stop_report(self.engine, run)


    def step_file(self, run: Run) -> Path | None:
        return stopcards.step_file(self.engine, run)


    def links(self, run: Run) -> tuple[tuple[str, str], ...]:
        """Only what has something to open. Git is asked once, as a card opens, and never as it draws."""
        report = self.step_file(run)
        found = [("report", str(report))] if report else []
        if run.worktree:
            try:
                work = Path(run.worktree)
                if self.engine.tools.changed_lines(work, run.base) or self.engine.tools.changes(work):
                    found.append(("diff", ""))
            except (ToolError, OSError):
                pass  # a checkout that's gone has no diff to open
        return (*found, ("run", ""))

    def work_item(self, ref: tuple[str, str] | None) -> dict[str, Any] | None:
        if not ref or ref[0] != "#work-item":
            return None
        repo, _, key = ref[1].partition("/")
        return next((i for i in self.snapshot.get("repos", {}).get(repo, {}).get("items", []) if i["key"] == key), None)

    def detail(self, ref: tuple[str, str] | None, width: int) -> list[Line]:
        """What it asks of you, then the rest of it."""
        from .features import asks, question_first  # here, as `workshop update` loads no feature file

        one = question_first.asked(self.standing(), ref)
        if one is None:
            self.unfolded = None
            keys = question_first.key_line(self.question_keys(ref, None))
            return [*keys, *[plain()] * bool(keys), *self.story(ref, width)]
        rest: list[Line] = []
        if one.kind not in question_first.WHOLE:
            try:
                rest = self.story(ref, width)
            except asks.UNREADABLE as failed:
                rest = wrapped(f"The rest can't be read: {failed}", width, "yellow")
        about = f"{named(one.run)}  {self.title(one.run)}" if one.run else ""
        self.unfolded = ref if self.unfolded == ref else None
        return question_first.view(one, about, self.question_keys(ref, one), rest, width, self.unfolded is not None, bool(self.asking or self.finding), self.why_placed(ref, width, "Needs you"))

    def told(self, ref: tuple[str, str] | None, width: int) -> tuple[str, str] | None:
        """The row, where its story shows: you opened it, or it has no decision to fold it under."""
        from .features import question_first  # here, as `workshop update` loads no feature file

        shows = (self.open or self.panelled(width)) and (self.unfolded == ref or question_first.asked(self.standing(), ref) is None)
        return ref if shows else None

    def question_keys(self, ref: tuple[str, str] | None, one: Any) -> list[tuple[str, int]]:
        """The keys under a question, for the run they act on. None while you type, as a click would add its letter."""
        if self.asking or self.finding:
            return []
        if one and one.kind in ("lead", "suggestion"):
            return [("a answer", ANSWER)]
        run, row = self.run_of(ref), self.standing().row_of(ref)
        if run is None or ANSWER not in self.run_actions(run) or (one.run is None if one else row is None or row.group not in ("Needs you", WITH_PRINCIPAL, "Snoozed")):
            return []
        code, key = LINK_KEYS["diff"]
        return [*[("a answer", ANSWER), ("t talk", TALK_FIRST)] * bool(one is None or one.cards), *[("v report", REPORT)] * bool(self.step_file(run)), *[(f"{key} diff", code)] * bool(run.worktree and run.pane)]

    def story(self, ref: tuple[str, str] | None, width: int) -> list[Line]:
        if (item := self.work_item(ref)) and ref:
            return work_item_view(ref[1], item, self.blockers().reasons(self.skipped), width)
        if ref and ref[0] == "#shipped":
            from .features import shipped  # here, as `workshop update` loads no feature file

            return shipped.gone(self, ref, width)
        if pr := next((p for p in self.pr_items() if ("#pr", p["url"]) == ref), None):
            return pull(pr, width, [*self.waits_by_itself(ref, width), *merging_line(self.merging.get(pr["url"]), width), *self.pull_context(pr, width)], self.linked(pr))
        run = next((r for r in self.runs if (r.repo, r.key) == ref), None)
        if run is None:
            return []
        events = list(self.by_run.get(ref, ()))
        return drill(run, events, self.title(run), self.engine.next_action(run) if run.waits_for_data else "", str(self.store.files(run)), width, self.reports(run), self.stop_report(run), self.earlier, self.engine.handover(run, events) if run.stands == "finished" else "", self.work_item_text(run), self.alive(run, width), suggestion(self.engine, run), self.budget(run, events), self.merging.get(run.pr), self.waits_by_itself(ref, width))

    def waits_by_itself(self, ref: tuple[str, str] | None, width: int) -> list[Line]:
        row = self.standing().row_of(ref)
        return self.why_placed(ref, width, WITH_PRINCIPAL, MERGES_ITSELF, HELD, "With agents", *["Needs you"] * bool(row and not row.asked))  # with a decision, `detail` has it above the fold

    def why_placed(self, ref: tuple[str, str] | None, width: int, *groups: str) -> list[Line]:
        """The whole reason a row is in one of these groups, as the row can cut it."""
        row = self.standing().row_of(ref)
        return wrapped(f"{row.group}: {row.why}", width, "yellow") if row and row.why and row.group in groups else []

    def budget(self, run: Run, events: list[dict[str, Any]]) -> str:
        found = self.engine.budget(run, events)
        return f"${found[0]:.2f} of ${found[1]:.2f} budget" if found else ""

    def alive(self, run: Run, width: int) -> list[Line]:
        """What the running step last did, read from files only, so a redraw costs nothing."""
        step = run.current
        if run.stands != "working" or step is None or not run.phase:
            return []
        now, files = time.time(), self.store.files(run)
        try:
            if step["kind"] in ("command", "proof") or run.phase.startswith("proof-"):
                report = hidden.command_file(files, run.phase, "log") if run.phase.startswith("proof-") else files / files_name(step)
                if run.phase == hidden.PHASE:  # one command runs them all, so the newest log is that of the test now running
                    report = max(report.parent.glob(f"{run.phase}*.log"), key=lambda path: path.stat().st_mtime)
                lines = [line for line in report.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
                return pulse("command", now, report.stat().st_mtime, tuple(clean(line) for line in lines[-3:]), width=width - 8)
            if step["kind"] == "ci" or run.phase == BESIDE:
                return pulse("ci", now, checks=tuple(json.loads((files / CI_LIVE).read_text(encoding="utf-8"))["checks"]))
            if step["kind"] == "copilot":
                return pulse("copilot", now, run.started_at)
            if step["kind"] == "agent" and run.worktree:
                seen = [path.stat().st_mtime for path in transcripts(Path(run.worktree)).rglob("*.jsonl")]  # rglob: background agents write under subagents/
                return pulse("agent", now, max(seen, default=0.0))
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return []

    def work(self) -> Work:
        return hours_of(self.cfg.get("throttle", {}))

    def ci(self, url: str) -> str:
        """A run's PR checks, drafts included, from the last poll."""
        return next((p["checks"] for p in self.snapshot.get("prs", {}).get("items", []) if p["url"] == url), "") if url else ""

    def schedule(self) -> list[dict[str, Any]]:
        seen = self.store.read(SWEEPS)
        return [{"repo": name, "sweep": sweep, "cadence": cadence, "every": SWEEP_EVERY.get(cadence, 0), "last": seen.get(f"{name}/{sweep}", {}).get("last", 0), "going": any(r.repo == name and r.sweeping == sweep and not r.outcome for r in self.runs)} for name, repo in self.cfg["repos"].items() for sweep, cadence in repo.get("sweeps", {}).items()]

    def pr_items(self) -> list[dict[str, Any]]:
        return pr_rows(self.runs, self.snapshot.get("prs", {}).get("items", []), self.engine.reviewable)

    def run_of(self, ref: tuple[str, str] | None) -> Run | None:
        return self.apart[ref] if ref in self.apart else run_for(self.runs, ref)

    def advice(self, run: Run | None) -> str:
        """The agent's bottom line, for the top of the detail."""
        if run is None or not run.with_you:
            return ""
        said = [line.strip(" -*") for line in self.engine.handover(run, self.events_of(run)).splitlines()]
        word = next((line.removeprefix("Recommendation:").split(". ")[0].strip(" .") for line in said if line.startswith("Recommendation:")), "")
        notes = next((e["notes"] for e in reversed(self.events) if (e["repo"], e["key"], e["type"]) == (run.repo, run.key, "review")), None)
        return ", ".join(part for part in (f"AI: {word}" if word else "", "" if notes is None else f"{notes} note(s)") if part)

    def linked(self, pr: dict[str, Any]) -> Run | None:
        return self.run_of(("#pr", pr["url"]))

    def pull_context(self, pr: dict[str, Any], width: int) -> list[Line]:
        run = self.linked(pr)
        if run is None:
            return pull_story(pr, None, "", "", "", [], width, lost=self.lost(pr))
        events = self.events_of(run)
        stopped = self.stop_report(run)
        on_it = {(r.repo, r.key) for r in self.runs if same_pr(r.pr, pr["url"])}  # a fix has ended by the time you read what it pushed
        pushed = [e for e in self.events if e["type"] == "pushed" and "issue" in e and (e["repo"], e["key"]) in on_it]
        return pull_story(pr, run, self.advice(run), "" if run.replied else self.engine.handover(run, events), stopped[1], timeline(run, events, self.reports(run), width, ("", "") if run.current and run.current["kind"] == "gate" else stopped, self.earlier), width, self.engine.replies(run) if run.replying and run.with_you else [], watch_notes(pushed, width), self.lost(pr))

    def events_of(self, run: Run) -> list[dict[str, Any]]:
        return list(self.by_run.get((run.repo, run.key), ()))

    def panel(self, width: int) -> list[Line]:
        """The selected item beside the list. Its actions are on the bottom row, as everywhere, and those on its question are under that too."""
        size = width - self.list_width(width) - 3
        lines = self.lines(width)
        if self.viewing:
            return [Line([Span(" esc close ", "button", f"key:{ESCAPE}")]), plain(), *self.viewed(size)]
        return self.detail(self.selected(lines), size)

    def lines(self, width: int) -> list[Line]:
        """Built once a frame, as the panel and the keys below ask for it too."""
        if self.framed is None:
            return self.build(width)
        if width not in self.framed:
            self.framed[width] = self.build(width)
        return self.framed[width]

    def build(self, width: int) -> list[Line]:
        if self.panelled(width):
            return self.listing(self.list_width(width))
        if self.viewing:
            return self.viewed(width)
        if self.open:
            return self.detail(self.open, width)
        return self.listing(width)

    def blockers(self) -> Queue:
        return queue_of(self.engine, self.cfg, self.snapshot, self.runs)

    def queued(self) -> list[tuple[str, str]]:
        found = [(repo, i) for repo, r in self.snapshot.get("repos", {}).items() for i in r["items"] if i["column"] == "queued" and not self.store.exists(repo, i["key"])]
        titles = {f"{repo}/{i['key']}": i["title"] for repo, i in sorted(found, key=lambda pair: self.engine.queue_place(pair[0], pair[1]["key"]))}
        return [(work_item, titles[work_item]) for work_item in self.blockers().order(list(titles))]

    def listing(self, width: int) -> list[Line]:
        if self.tab == USAGE:
            now = self.clock()
            kept = self.from_log("usage", lambda: log_figures(self.events, now, width), width)
            return usage_view(samples(self.store.root), self.events, self.meter.read(), now, width, self.engine.throttle.pace(), kept)
        if self.tab == BACKLOG:
            return backlog(self.snapshot, self.skipped, self.store.exists, width, self.engine.queue_place, self.filter, {f"{r.repo}/{r.key.removeprefix('prep-')}": r for r in self.runs if r.preparing and not r.outcome}, self.standing().asking, self.blockers(), {f"{one.run.repo}/{one.run.key.removeprefix('prep-')}" if one.run else one.ref: one.number for one in self.decisions if one.kind == "queue" or one.run and one.run.preparing})
        if self.tab == SHIPPED:
            from .features import shipped  # here, as `workshop update` loads no feature file

            return shipped.view(self, width)
        now, work, standing = self.clock(), self.work(), self.standing()
        expanded = self.shown or bool(self.filter)
        if self.tab == NOW:
            lines = now_view(self.runs, self.pr_items(), self.linked, self.title, self.queued(), self.events, now, width, self.ci, work, standing, expanded)
            return [*self.repo_chips(standing), *(only(lines, self.filter, self.filter in self.cfg["repos"]) if self.filter else lines)]
        elif self.tab == DELIVERY:
            lines = deliveries(self.runs, self.events, self.title, width, now, self.ci, work, self.cfg.get("done_hours", DONE_HOURS), standing, expanded)
        elif self.tab == OPERATE:
            lines = operations(self.runs, self.events, self.title, self.schedule(), now, width, self.ci, work, OPERATE_HOURS, standing, expanded)
        else:
            lines = pulls({"prs": {**self.snapshot["prs"], "items": self.pr_items()}} if "prs" in self.snapshot else {}, width, self.linked, now, work, self.cfg.get("done_hours", DONE_HOURS), standing, expanded, self.title, self.ci)
        return only(lines, self.filter) if self.filter else lines

    def begin_snooze(self, row: Any) -> None:
        self.snoozing = row.ref
        options = (("For an hour", SNOOZE_NOW, "hour"), ("Until your next working day", SNOOZE_NOW, "day"), ("Until it changes", SNOOZE_NOW, "change"))
        self.begin_note(Ask(f"Decision {row.asked.number}" if row.ref[0] == "#ask" else "/".join(row.ref), f"Put {row.word} aside until when?", (), options, "", SNOOZE_NOW))

    def snooze(self, ref: tuple[str, str] | None, how: str) -> None:
        """Puts an ask aside, or wakes it. It's kept in a file of its own, so another pane's board sees it too."""
        row = self.standing().row_of(ref)
        if row is None:
            return
        now = self.clock()
        if how == "wake":
            settle.wake(self.store, {row.aside or row.key, row.key})
        else:
            until = {"hour": now + settle.HOUR, "day": settle.next_start(now, self.work()), "change": 0.0}[how]
            settle.put_aside(self.store, row.aside or row.key, until, row.change)
            if run := self.owner(row.ref):
                self.record.snoozed(run)
        self.seen = None
        self.reload()

    def choices(self, lines: list[Line]) -> list[tuple[str, str]]:
        """Worked out once for each list, as a draw asks again for each key in the footer."""
        if self.chosen[0] is not lines:
            self.chosen = (lines, picks(lines))
        return self.chosen[1]

    def selected(self, lines: list[Line]) -> tuple[str, str] | None:
        choices = self.choices(lines)
        return self.picked if self.picked in choices else choices[0] if choices else None

    def to_section(self, by: int, lines: list[Line]) -> None:
        """To the first row of the section before or after on the Backlog, past any with no rows."""
        sections: list[list[tuple[str, str]]] = [[]]
        for line in lines:
            if line.text.startswith("─ "):
                sections.append([])
            sections[-1] += picks([line])
        sections = [rows for rows in sections if rows]
        chosen = self.selected(lines)
        to = next((n for n, rows in enumerate(sections) if chosen in rows), 0) + by
        if 0 <= to < len(sections):
            self.picked = sections[to][0]
            self.viewing, self.side, self.earlier, self.unfolded = "", 0, False, None

    def move(self, by: int, lines: list[Line]) -> None:
        choices = self.choices(lines)
        if choices:
            index = choices.index(self.selected(lines)) + by
            self.picked = choices[max(0, min(index, len(choices) - 1))]
            self.viewing, self.side, self.earlier, self.unfolded = "", 0, False, None
            # The digest and repeated lines can't be picked, so a key past either end moves the window: shipped.md.
            if self.tab == SHIPPED and index >= len(choices):
                self.offset += 1
            elif self.tab == SHIPPED and index <= 0:
                self.offset = 0
        else:
            self.offset = max(0, self.offset + by)

    def press(self, key: int, width: int = 120) -> bool:
        """Handles one key. False means leave."""
        if key in (curses.ERR, curses.KEY_RESIZE):
            return True  # a redraw or a resize, so a message stays until a real key
        self.record.acted()
        if card := self.asking:
            if key in ENTERS and self.clock() < self.takes_enter_at:
                self.hold_enter()
                return True
            if self.failed:  # the card holds the message, so a key has been read past it
                self.message, self.failed = "", False
            if key in (curses.KEY_NPAGE, curses.KEY_PPAGE):
                self.scroll(PAGE if key == curses.KEY_NPAGE else -PAGE, width)
            else:
                self.type_key(key)
            if self.walking:
                self.walking.after(key == ESCAPE)
                if self.asking and self.asking is not card and self.asking.command != SNOOZE_NOW:
                    self.hold_enter()
            if card.key not in self.refused and (not self.asking or self.asking.key != card.key):
                self.printed.pop(card.key, None)
            return True
        if self.finding:
            self.find_key(key)
            return True
        lines = self.lines(width)
        self.message, self.failed = "", False
        if hit := self.fitting(key, lines):
            use, found = hit
            return use.act(self, found, lines) is not False
        if key in (curses.KEY_LEFT, ord("h"), curses.KEY_RIGHT, ord("l")) and self.tab == BACKLOG and not self.open:
            self.to_section(-1 if key in (curses.KEY_LEFT, ord("h")) else 1, lines)
        elif key in (curses.KEY_UP, ord("k"), curses.KEY_DOWN, ord("j")) and self.full(width):
            self.scroll(-1 if key in (curses.KEY_UP, ord("k")) else 1, width)
        elif key in (curses.KEY_UP, ord("k")):
            self.move(-1, lines)
        elif key in (curses.KEY_DOWN, ord("j")):
            self.move(1, lines)
        elif key == ord("e"):
            self.earlier = not self.earlier
        elif key == FOLD and (self.open or self.panelled(width)):
            ref = self.open or self.selected(lines)
            self.unfolded = None if self.unfolded == ref else ref
        elif key in (curses.KEY_NPAGE, curses.KEY_PPAGE):
            self.scroll(PAGE if key == curses.KEY_NPAGE else -PAGE, width)
        return True

    def fitting(self, key: int, lines: list[Line]) -> tuple[Key, Any] | None:
        """The one use a key has on this screen, with what its rule found."""
        return next(((use, found) for use in KEYS if key in use.codes and (found := use.rule(self, lines))), None)

    def words_of(self, key: int, lines: list[Line]) -> str:
        hit = self.fitting(key, lines)
        return hit[0].words(self, hit[1], lines) if hit else ""

    def stopped(self, lines: list[Line]) -> bool:
        """Whether the row has a stop, a turn or a question, so the footer leaves out `tab` and `enter`."""
        return bool(self.run_actions(self.target(lines)) or self.principal_row(self.open or self.selected(lines)))

    def enter_words(self, lines: list[Line]) -> str:
        if self.open or self.stopped(lines) or not self.choices(lines):
            return ""
        return "enter run now" if (self.selected(lines) or ("",))[0] == "#sweep" else "enter open"

    def workspace_words(self, lines: list[Line]) -> str:
        run = self.target(lines)
        if not run or not run.pane:
            return ""
        return "g review" if self.engine.review_ready(run) else "g workspace"

    def turn(self, by: int) -> None:
        self.tab, self.viewing, self.offset, self.side, self.filter = (self.tab + by) % len(TABS), "", 0, 0, ""
        self.record.tab(TABS[self.tab])

    def turn_phone(self) -> None:
        self.phone, self.offset, self.side = not self.phone, 0, 0

    def start_filter(self) -> None:
        self.finding, self.picked = True, None

    def ask_merge(self, url: str, why: str) -> None:
        if url:
            self.reasked.discard(url)
            self.moved.pop(url, None)  # this card asks it
            self.begin_note(self.merge_ask(url, self.saved_pr(url)["head"]))  # type: ignore[index]
        elif why:
            self.say(why)
            self.failed = "workshop merge" in why  # stays until a key, so the command can be copied

    def queue_work_item(self, work_item: str) -> None:
        self.send("queue", work_item)
        self.send("refresh")  # the row moves once the backlog is read again

    def snoozable(self, lines: list[Line]) -> Row | None:
        row = self.standing().row_of(self.open or self.selected(lines))
        return row if row and row.group in ("Needs you", "Snoozed") else None

    def walkable(self) -> bool:
        from .features import walk  # here, as `workshop update` loads no feature file

        return len(walk.questions(self, self.tab)) > 1

    def open_row_link(self, url: str, lines: list[Line]) -> None:
        self.open_link(url)
        ref = self.open or self.selected(lines)
        self.record.opened(self.owner(ref), "work_items" if self.work_item(ref) else "diffs")

    def quit(self) -> bool:
        """False means leave. With something open, `q` closes it."""
        if self.open or self.viewing:
            self.back()
            return True
        with self.sending:
            if ("update",) in self.pending:
                self.say("An update is running. Quit once it has finished.")
                return True
        return False

    def owner(self, ref: tuple[str, str] | None) -> Run | None:
        """The run a row, PR or work item belongs to."""
        return self.run_of(tuple(ref[1].split("/", 1)) if ref and ref[0] == "#work-item" else ref)  # type: ignore[arg-type]

    def link(self, lines: list[Line]) -> str:
        ref = self.open or self.selected(lines)
        if self.tab == SHIPPED:
            from .features import shipped  # here, as `workshop update` loads no feature file

            return shipped.link(self, ref)
        if item := self.work_item(ref):
            return item["url"]
        return ref[1] if ref and ref[0] == "#pr" else run.pr if (run := self.target(lines)) else ""

    def find_key(self, key: int) -> None:
        """Narrows the list as you type. Enter keeps it, esc drops it."""
        if key == ESCAPE:
            self.finding, self.filter = False, ""
        elif key in ENTERS:
            self.finding = False
        elif key in BACKSPACES:
            self.filter = self.filter[:-1]
        elif 32 <= key < curses.KEY_MIN and key != 127:
            self.filter += chr(key)

    def open_link(self, url: str) -> None:
        try:
            self.say(self.engine.tools.open_link(url) or f"Opened {url}")
        except (ToolError, OSError) as failed:
            self.say(str(failed))

    def enter(self, ref: tuple[str, str] | None) -> None:
        if ref and ref[0] == "#sweep":
            repo, _, sweep = ref[1].partition("/")
            self.begin_note(Ask(repo, f"Run the {sweep} sweep on {repo} now?", (), (("Run it now", "sweep", sweep),), "", "sweep"))
        elif ref and ref[0] == "#file":
            self.viewing, self.offset, self.side = ref[1], 0, 0
            self.record.opened(self.owner(self.open or self.picked), "reports")
        elif ref and not self.open:
            self.picked, self.open, self.offset = ref, ref, 0
            if (run := self.run_of(ref)) and self.run_actions(run).get(ANSWER):
                self.record.peeked(run)

    def back(self) -> None:
        if self.viewing:
            self.viewing = ""
        else:
            self.open = None
        self.offset, self.side = 0, 0

    def scroll(self, by: int, width: int) -> None:
        if self.panelled(width):
            self.side = max(0, self.side + by)
        else:
            self.offset = max(0, self.offset + by)

    def target(self, lines: list[Line]) -> Run | None:
        return self.run_of(self.open or self.selected(lines))

    def unreviewed(self, lines: list[Line]) -> str:
        """The selected PR, if it can go to an AI review: an open PR with no run yet, or something new since the last one."""
        wanted = self.open or self.selected(lines)
        pr = next((p for p in self.snapshot.get("prs", {}).get("items", []) if ("#pr", p["url"]) == wanted), None)
        if pr is None or pr["move"] == "done":
            return ""
        run = next((r for r in self.runs if same_pr(r.pr, pr["url"])), None)
        return "" if pr["mine"] else pr["url"] if run is None or (self.engine.review_ready(run) and pr["state"] in RENEWED) else ""

    def askable(self, lines: list[Line]) -> str:
        """The selected PR, if yours only needs a reviewer back: its fixes are pushed, or a push took an approval away."""
        wanted = self.open or self.selected(lines)
        pr = next((p for p in self.pr_items() if ("#pr", p["url"]) == wanted), None)
        return pr["url"] if pr and pr["mine"] and (pr["state"] == ASK_AGAIN or self.lost(pr)) else ""

    def lost(self, pr: dict[str, Any]) -> list[str]:
        """Who a push cost an approval on this PR, and hasn't approved it since."""
        return [who for who in self.approvals.get(pr["url"], {}).get("lost", []) if pr["reviews"].get(who) != "APPROVED"]

    def fixable(self, lines: list[Line]) -> str:
        """Your PR with failing CI: its row, or the delivery that made the draft. CI comes before comments, as a fix can change what they're about."""
        wanted = self.open or self.selected(lines)
        run = self.run_of(wanted)
        url = wanted[1] if wanted and wanted[0] == "#pr" else run.pr if run and self.engine.delivered(run) else ""
        pr = next((p for p in self.snapshot.get("prs", {}).get("items", []) if p["url"] == url), None)
        if pr is None or not pr["mine"] or pr["checks"] not in FAILING:
            return ""
        return "" if any(r.fixing and same_pr(r.pr, url) and r.stands != "finished" for r in self.runs) else url

    def saved_pr(self, url: str) -> dict[str, Any] | None:
        return next((p for p in self.snapshot.get("prs", {}).get("items", []) if p["url"] == url), None)

    def mergeable(self, lines: list[Line]) -> tuple[str, str]:
        """The selected row's PR where `M` can merge it, otherwise why not. Both are empty with no row."""
        wanted = self.open or self.selected(lines)
        if not wanted:
            return "", ""
        run = self.run_of(wanted)
        url = wanted[1] if wanted[0] == "#pr" else run.pr if run else ""
        if not url:
            return "", "This row has no PR to merge."
        number, pr, row = number_of(url), self.saved_pr(url), self.standing().row_of(wanted)
        ended = run.how if run and run.how in ("merged", "closed", "dropped") and (wanted[0] != "#pr" or not pr) else ""
        state = "merged" if row and row.red else ended or (pr["state"] if pr else "")
        by_hand = f"Merge it with: workshop merge {url}"
        if state == "merged":
            return "", f"#{number} is already merged."
        if state == "closed":
            return "", f"#{number} is closed."
        if state == "dropped":
            return "", f"The run of #{number} was dropped. {by_hand}"
        if not pr or not pr.get("head"):  # no head, nothing to bind a merge to
            return "", f"The board hasn't read #{number} yet. Press r."
        if not pr["mine"]:
            return "", f"#{number} is someone else's PR."
        if state == "draft":
            # Not `run_of`, which gives a finished fix on the PR before the delivery.
            on_it = [r for r in self.runs if same_pr(r.pr, url) and not r.over]
            made = [r for r in on_it if not r.on_a_pr]
            if not made:
                return "", f"No run delivered draft #{number}. {by_hand}"
            if busy := [r for r in on_it if r.on_a_pr and r.stands != "finished"] + [r for r in made if not self.engine.delivered(r)]:
                return "", f"#{number} stays a draft until {named(busy[0])} has finished."
            if held := checks_hold(pr):
                return "", f"#{number} stays a draft: {held}."
        return url, ""

    def merge_ask(self, url: str, head: str, again: bool = False) -> Ask:
        number, admin = number_of(url), " with admin override" if self.admin(url) else ""
        leaves = " It leaves draft first." if (self.saved_pr(url) or {}).get("state") == "draft" else ""
        question = f"#{number} changed since you approved it. Merge it at {head[:7]}{admin}?" if again else f"Merge #{number} at {head[:7]}{admin}?"
        pr, made = self.saved_pr(url) or {}, next((r for r in self.runs if same_pr(r.pr, url) and not r.on_a_pr), None)
        what = f"{named(made)}: {self.title(made) or pr.get('title', '')}" if made else pr.get("title", "")
        from .features import merge_clash, second_check  # here, as `workshop update` loads no feature file

        why = second_check.said_of(self.engine, made.repo if made else "", url)
        clashes = merge_clash.card_lines(self.engine, url, self.runs)
        listed = next((one.number for one in self.decisions if one.kind == "merge" and one.url == url), 0)
        return Ask(url, question + leaves, tuple(filter(None, (what, *clashes, f"Note: {why}." if why else ""))), (("Merge it", "merge", head),), "", "merge", decision=listed)

    def listed_heads(self, run: Run) -> tuple[str, ...]:
        return stopcards.listed_heads(self.engine, run)


    def admin(self, url: str) -> bool:
        repo = url.split("/pull/")[0].rsplit("/", 1)[-1]
        return self.cfg.get("repos", {}).get(repo, {}).get("merge") == "admin"

    def answerable(self, lines: list[Line]) -> str:
        """The selected PR, if it's yours with comments an agent could answer."""
        wanted = self.open or self.selected(lines)
        pr = next((p for p in self.snapshot.get("prs", {}).get("items", []) if ("#pr", p["url"]) == wanted), None)
        if pr is None or not pr["mine"] or pr["state"] not in RESPOND:
            return ""
        run = next((r for r in self.runs if r.replying and same_pr(r.pr, pr["url"])), None)
        return pr["url"] if run is None or self.engine.review_ready(run) else ""

    def other_mode(self) -> str:
        return "silent" if self.cfg.get("review", {}).get("mode") == "claimed" else "claimed"

    def claimable(self, lines: list[Line]) -> Run | None:
        run = self.target(lines)
        return run if run and run.reviewing and not run.claimed and not run.over else None

    def queueable(self, lines: list[Line]) -> str:
        """The selected work item, if it's designed and on the Backlog."""
        ref = self.open or self.selected(lines)
        return ref[1] if ref and self.tab == BACKLOG and (item := self.work_item(ref)) and item["column"] == "designed" else ""

    def run_actions(self, run: Run | None) -> dict[int, str]:
        """The same two keys wherever a run stops. The box says what an answer does there."""
        if run is not None and run.your_turn:
            return {DROP: "d drop"}
        if run is not None and run.waits_for_data:
            return {LOOK: "n look now", DROP: "d drop"}
        if run is None or run.stands not in ("stop", "wait"):
            return {}
        return {ANSWER: "a answer", DROP: "d drop"}

    def principal_row(self, ref: tuple[str, str] | None) -> Row | None:
        return self.standing().row_of(ref) if ref and ref[0] == "#ask" else None

    def principal_ask(self, row: Row) -> Ask:
        """A question from the Principal as a stop's card, the recommended option first. `decide` takes the number of a row, or your words."""
        one = row.asked
        options = sorted(one.options, key=lambda option: option[0] != one.picked)
        rows = tuple((f"{text} (recommended)" if n == one.picked else text, DECIDE, str(n)) for n, text, _, _ in options)
        context = (*(f"Why now: {line}" for line in one.why_now), *([f"Recommendation: {one.why}"] if one.why else []))
        [part], says = one.shorts, dict(one.shorts[0].options)
        return Ask(str(one.number), one.ask, context, rows, "Your answer", DECIDE, counted=True, recommended=one.picked is not None, numbers=tuple(n for n, *_ in options), stop=(one.ident,), says=tuple(says[n] for n, *_ in options), short=part, decision=one.number)

    def drop_ask(self, run: Run) -> Ask:
        return Ask(named(run), f"Drop {run.key}?", (), (("Drop it", "drop", ""),), "Drop it, and say why", "drop", stop=self.stop_of(run))

    def answers(self, run: Run) -> list[Ask]:
        links, stop = self.links(run), self.stop_of(run)
        found, listed = self.cards(run), self.listed_run(run)
        return [with_talk(card)._replace(counted=True, links=links, stop=stop, short=part, decision=listed.number if listed else 0) for card, part in zip(found, self.shorts(run, found))]

    def listed_run(self, run: Run) -> Any:
        """The decision of a run on the list as the board last read it, or None."""
        return next((one for one in self.decisions if one.run and named(one.run) == named(run)), None)

    def shorts(self, run: Run, found: list[Ask]) -> list[Any]:
        """The short text of the cards of a run, as they are now, with what the list adds to them."""
        from .features import asks  # here, as `workshop update` loads no feature file

        listed = self.listed_run(run)
        return asks.Found("", "", "", run=run, cards=found, holds_up=listed.holds_up if listed else "", dropped=listed.dropped if listed else [], clash=listed.clash if listed else [], risk=listed.risk if listed else "").shorts

    def cards(self, run: Run) -> list[Ask]:
        return stopcards.cards(self.engine, run)



    def back_ask(self, run: Run) -> Ask:
        return Ask(named(run), "Send it back to which step?", ("Why now: It runs again from the step you pick.",), tuple((step, CHOOSE_BACK, step) for step in self.engine.targets(run)), "", CHOOSE_BACK)




    def stop_of(self, run: Run, events: list[dict[str, Any]] | None = None) -> tuple[str, ...]:
        """The mark says whether two stops are one, as it does for the command. The step and reason are part of it, and are here to be read."""
        return mark(run, self.events_of(run) if events is None else events), str(run.step), run.reason

    def stop_now(self, key: str) -> tuple[str, ...]:
        """The stop the run is at on disk, or empty where it takes no answer. It leaves the board's own lists alone, as a command's thread asks too."""
        if key.isdecimal():  # a run's key has its repo
            from .features import asks  # here, as `workshop update` loads no feature file

            return tuple(filter(None, (asks.question(self.store, key),)))
        repo, _, bare = key.rpartition("/")
        try:
            run = self.store.load(repo, bare) if self.store.exists(repo, bare) else None
        except Unreadable as shape:
            raise ValueError(f"The run file of {key} is the wrong shape, so that answer wasn't sent: {shape}") from shape
        return self.stop_of(run, self.store.events(run)) if run and self.run_actions(run) else ()

    def walk(self) -> None:
        """Opens the first open question, and each answer opens the next: features/walk.md."""
        from .features import walk  # here, as `workshop update` loads no feature file

        self.reload()
        if not (found := walk.questions(self, self.tab)):
            self.say("There are no questions to walk through.")
            return
        self.walking = walk.Walk(self, found, self.tab)
        if not self.walking.go():
            self.walking = None

    def moved_on(self, asking: Ask) -> None:
        """Swaps a card whose run has left its stop for the card of the stop it's at now."""
        self.drafts.pop((asking.key, asking.command, asking.stop), None)
        self.asking, self.series, self.opener = None, False, None
        wrote = (*asking.wrote, self.typed.strip())
        if self.walking:
            self.walking.gone("that answer wasn't sent", wrote)
            return
        self.say_moved(asking.key, wrote)
        self.draw_current(asking.key)

    def draw_current(self, key: str) -> None:
        """The card of the stop a run is at now, never over an open one."""
        self.seen = None
        self.reload()
        run = next((r for r in self.runs if named(r) == key and self.run_actions(r).get(ANSWER)), None)
        if run is None:  # no card will ever show your words
            self.printed.pop(key, None)
        elif not self.asking:
            if not (self.failed and f"{key} has moved on" in self.message):  # a key on another card cleared it
                self.say_moved(key, ())
            self.begin_series(run)
            self.hold_enter()

    def hold_enter(self) -> None:
        """For a card that opened by itself or from `Drop it`, so an `enter` meant for the last one can't answer it. Each ignored `enter` starts it again, as a held key repeats."""
        self.takes_enter_at = self.clock() + ENTER_HELD_SECONDS

    def say_moved(self, key: str, wrote: tuple[str, ...], said: str = "") -> None:
        """Stays until a key, as a failure does, so your words can be copied."""
        if words := tuple(dict.fromkeys(filter(None, (*self.printed.get(key, ()), *wrote)))):
            self.printed[key] = words
        gone = f"Decision {key} is gone" if key.isdecimal() else f"{key} has moved on"
        self.say(" ".join(filter(None, (said or f"{gone}, so that answer wasn't sent.", you_typed(words)))))
        self.failed = True

    def drop_refused(self, key: str) -> None:
        with self.sending:  # both threads remove
            while key in self.refused:  # in place, as a command's thread appends
                self.refused.remove(key)

    def begin_series(self, run: Run) -> None:
        """Answers are collected, and sent as one, so several decisions are one go. Esc leaves your place."""
        self.drop_refused(named(run))
        if (kept := self.paused.pop(named(run), None)) and kept[3] == self.stop_of(run):
            first, self.queue, self.given = kept[:3]
            self.series = True
            self.begin_note(first)
            return
        from .features import asks  # here, as `workshop update` loads no feature file

        try:
            first, *self.queue = self.answers(run)
        except asks.UNREADABLE as failed:
            self.say(f"The card of {named(run)} can't be read: {failed}")
            return
        self.given = []
        self.series = bool(self.queue)
        self.begin_note(first)

    def talk_first(self, run: Run) -> None:
        """Its card with the talk picked, so a slip sends nothing."""
        self.begin_series(run)
        if self.asking:
            self.choice = [command for _, command, _ in self.asking.options].index(TALK)

    def open_report(self, run: Run) -> None:
        if path := self.step_file(run):
            self.viewing, self.offset, self.side = str(path), 0, 0
            self.record.opened(run, "reports")

    def open_diff(self, run: Run) -> None:
        """Git is asked at the key, as for a card, and never as the board draws."""
        if "diff" in dict(self.links(run)):
            self.jump((run.repo, run.key), diff=True)
        else:
            self.say(f"{named(run)} has no diff to open.")

    def carry_on(self) -> None:
        """An answer doesn't end the conversation: the same run's next question opens by itself. When it's done, you're told, and left on what needs you next, but never answering for another run on a stray enter."""
        self.ask_moved()
        if self.refreshing:
            return
        if self.asking and self.asking.counted and self.asking.key in self.refused and self.asking.stop == self.stop_now(self.asking.key):  # its new card is already up
            self.refused = [key for key in self.refused if key != self.asking.key]
        while self.refused and not self.asking:
            self.draw_current(self.refused.pop(0))
        self.follow_up()
        if self.sizing and not self.asking and not (self.failed and self.message):  # never over a question, and an unread message would drop it
            self.ask_size(self.sizing.pop(0))

    def ask_moved(self) -> None:
        """The second question of one refused merge, never over an open card. The rest wait their turn."""
        while self.moved and not self.asking:
            url = next(iter(self.moved))
            head = self.moved.pop(url)
            if not self.ended(url):
                self.reasked.add(url)
                self.begin_note(self.merge_ask(url, head, again=True))
                self.hold_enter()

    def ended(self, url: str) -> bool:
        """Whether the PR has merged or closed, as far as the files say. A closed PR drops out of the list of PRs."""
        from .features import asks  # here, as `workshop update` loads no feature file

        return url in asks.gone_prs(self.store, {url}) or any(same_pr(run.pr, url) and not run.on_a_pr and (run.how in ("merged", "closed") or run.merged_by) for run in self.runs)

    def follow_up(self) -> None:
        """Carries on with the runs whose answers were sent, one at a time and never over an open card."""
        while self.follow and not self.asking:
            key = next(iter(self.follow))
            if not self.follow[key]:
                if self.aside or self.unreadable and self.clock() < self.retry_at:
                    return  # a read beside the keys may have begun before the command ended, so it's shown first
                self.reload()  # the next question comes only from a read begun after the command ended
                if self.unreadable:
                    return
            offer = self.follow.pop(key)
            run = next((r for r in self.runs if named(r) == key), None)
            if run is None:
                continue
            if offer:  # most answers are for this run alone, so only a yes makes one a rule
                self.begin_note(offer)
                self.hold_enter()
            elif self.run_actions(run).get(ANSWER):
                if self.answered_at.get(key) != self.stop_of(run):
                    self.say(f"{key} has moved on. This is its next question.")
                    self.failed = True
                self.begin_series(run)
                self.hold_enter()
            elif not self.failed:
                self.say(f"{run.key}: {run.label}")
                if waiting := next((r for r in self.runs if self.run_actions(r).get(ANSWER) and not r.hold_reason), None):
                    self.picked = (waiting.repo, waiting.key)

    def step_ask(self, run: Run, note: str) -> Ask | None:
        """Which step a change typed at a gate goes back to, asked where the gate sends it somewhere and there's another step to choose."""
        own = usual(run)
        others = [target for target in self.engine.targets(run) if target != own] if own and not run.current.get("rules") else []
        if not others:
            return None
        options = ((f"{own}, as usual", CHOOSE_STEP, own), *((target, CHOOSE_STEP, target) for target in others))
        return Ask(named(run), "Send it back to which step?", (), options, "", CHOOSE_STEP, flags=(note,))

    def ask_size(self, asked: str) -> None:
        """What the size command found. A work item past new has nothing to ask, so it's prepared at once."""
        entry = self.store.read(SIZING).get(asked)
        if self.failed or not entry:  # the failure says why, and an older entry mustn't answer for it
            return
        if not entry["ask"]:
            self.send("prepare", entry["work_item"])
            return
        first = entry["size"] or "M"
        sizes = [first, *(size for size in SIZE_CHOICES if size != first)]
        context: tuple[str, ...] = ()
        if entry["size"]:
            context = (f"It's labelled {first}." if entry["label"] else f"Suggested {first}: {entry['why']}",)
        options = tuple((SIZE_CHOICES[size][0], CHOOSE_SIZE, SIZE_CHOICES[size][1]) for size in sizes)
        self.rating = entry
        self.begin_note(Ask(entry["work_item"], "What size is it?", context, options, "", CHOOSE_SIZE))
        self.hold_enter()

    def ask_risk(self, size_flag: str) -> None:
        entry = self.rating
        first = entry.get("risk") or "low"
        levels = [first, *(level for level in RISK_CHOICES if level != first)]
        context: tuple[str, ...] = ()
        if entry.get("risk"):
            context = (f"It's labelled {first} risk." if entry["risk_label"] else f"Suggested {first}: {entry['risk_why']}",)
        options = tuple((RISK_CHOICES[level][0], "prepare", RISK_CHOICES[level][1]) for level in levels)
        self.begin_note(Ask(entry["work_item"], "What's the risk?", context, options, "", "prepare", flags=(size_flag,)))

    def ask_to_prepare(self, ref: tuple[str, str] | None) -> None:
        """The selected card is the likely answer, but an idea or another work item can still be typed."""
        repos = list(self.cfg["repos"])
        item = self.work_item(ref)
        if item is None or ref is None:
            if len(repos) > 1:  # a work item number means nothing without one
                self.begin_note(Ask("", "Prepare in which repo?", (), tuple((name, CHOOSE_REPO, name) for name in repos), "Or write it as repo/key or repo/idea", SIZE))
            else:
                self.ask_what_to_prepare()
            return
        within = repos[0] if len(repos) == 1 else ""
        typed = "Or another work item number, or an idea to make into a work item" if within else "Or write it as repo/key or repo/idea"
        self.begin_note(Ask("", "What should be prepared?", (), ((f"{ref[1]}  {item['title']}", SIZE, ref[1].partition("/")[2] if within else ref[1]),), typed, SIZE, within))

    def ask_what_to_prepare(self, repo: str = "") -> None:
        self.begin_note(Ask("", f"What should be prepared in {repo}?" if repo else "What should be prepared?", (), (), "A work item number, or an idea to make into a work item", SIZE, repo))

    def begin_note(self, asking: Ask) -> None:
        self.record.card, self.looking, self.takes_enter_at, self.cramped = self.clock(), False, 0.0, False
        self.asking, self.typed = asking, self.drafts.get((asking.key, asking.command, asking.stop), "")
        self.cursor = len(self.typed)
        own = self.typed or all(command == TALK for _, command, _ in asking.options)  # a talk is offered, never the default
        self.choice = len(asking.options) if own else None if opens_unpicked(asking) else 0

    def insert(self, text: str) -> None:
        if self.asking and not self.asking.typed:
            return
        self.typed = self.typed[: self.cursor] + text + self.typed[self.cursor :]
        self.cursor += len(text)
        if self.asking:
            self.choice = len(self.asking.options)  # writing is choosing to write

    def cut(self, start: int, end: int) -> None:
        self.typed = self.typed[:start] + self.typed[end:]
        self.cursor = start

    def type_key(self, key: int) -> None:
        asking = self.asking
        if asking is None:
            return
        if key == ESCAPE:
            self.put_down(asking)
        elif self.walking and key in (TAB_KEY, curses.KEY_BTAB):
            pass  # the order of a walk holds
        elif self.walking and key in (SHOW, SNOOZE) and asking.command != SNOOZE_NOW and self.choice != len(asking.options):
            self.walking.leave(asking, key == SNOOZE)
        elif asking.counted and key in (TAB_KEY, curses.KEY_BTAB):
            self.next_stop(asking, 1 if key == TAB_KEY else -1)
        elif kind := next((kind for kind, (code, _) in LINK_KEYS.items() if key == code), ""):
            self.follow_link(asking, kind)
        elif asking.counted and self.choice != len(asking.options) and ord("0") <= key <= ord("9"):
            if key - ord("0") in (numbers := numbered(asking)):
                self.choice = numbers.index(key - ord("0"))
        elif key in ENTERS:
            if self.choice is None:
                self.say(UNPICKED_ENTER)
                return
            typing = self.choice == len(asking.options)
            command, words = (asking.command, self.typed.strip()) if typing else asking.options[self.choice][1:]
            if self.cramped and words.lower() not in ("2", "no"):  # a no adds nothing: features/other_comments.md
                return
            if command == SNOOZE_NOW:
                self.asking = None
                if not self.walking or self.walking.waiting("nothing was put off"):
                    self.snooze(self.snoozing, words)
                return
            if asking.stop and self.stop_now(asking.key) != asking.stop:
                self.moved_on(asking)
                return
            if command in (SEND_BACK, DROP_IT) and (run := next((r for r in self.runs if named(r) == asking.key), None)):  # each opens a card of its own
                self.open_from(asking, self.back_ask(run) if command == SEND_BACK else self.drop_ask(run), typing, command)
                return
            if any(found == APPLY_EDIT for _, found, _ in asking.options):
                if typing and words.lower() in (APPLY, "yes"):  # as a note it would turn the diff down
                    self.say("Nothing was applied. Pick the first row and say yes in the terminal.")
                    return
                if command == APPLY_EDIT:
                    self.put_down(asking)
                    self.open_edit(asking.key)
                    return
            if command == TALK:  # the run stays stopped, and its card is here when you come back
                log = self.log_answer(asking, typing, command)
                self.asking, self.series = None, False
                self.send(TALK, asking.key, stop=asking.stop, logs=(*asking.logs, log))
                return
            if words or not typing:
                self.drafts.pop((asking.key, asking.command, asking.stop), None)
                run = next((r for r in self.runs if named(r) == asking.key), None)
                wrote = (*asking.wrote, words) if typing else asking.wrote
                if typing and not self.series and run and at_gate(run) and command.startswith("send-to"):
                    from .features import asks  # here, as `workshop update` loads no feature file

                    try:
                        command, words = meant(self.engine, run, words)
                    except asks.UNREADABLE as failed:
                        self.say(f"The card of {asking.key} can't be read, so nothing was sent: {failed}")
                        return
                if command.startswith("send-to ") and typing and not self.series and run and (card := self.step_ask(run, words)):
                    self.open_from(asking, card._replace(wrote=wrote), typing, command)  # logged once a step is picked, and so sent
                    return
                log = self.log_answer(asking, typing, command)
                logs = (*asking.logs, log)
                if command in (CHOOSE_REPO, CHOOSE_SIZE):
                    log()
                    (self.ask_what_to_prepare if command == CHOOSE_REPO else self.ask_risk)(words)
                    return
                notes: list[tuple[str, str]] = []
                if self.series:
                    if command.startswith("send-to "):  # one fix takes every answer to the build
                        asking, self.queue = asking._replace(command=command), [one._replace(command=command) for one in self.queue]
                    self.given.append((asking.asked, command, words))
                    if self.queue:
                        self.begin_note(self.queue.pop(0)._replace(wrote=wrote, logs=logs))
                        return
                    notes = [(asked, note) for asked, _, note in self.given if note]
                    command, words = joined(asking.command, self.given)
                flags = asking.flags
                if command == CHOOSE_BACK:
                    command, words = f"send-to {words}", ""
                elif command == CHOOSE_STEP:  # the options' words are the step
                    command, words, flags = f"send-to {words}", asking.flags[0], ()
                elif command.startswith("send-to ") and self.series and run and (card := self.step_ask(run, words)):
                    self.series = False
                    self.begin_note(card._replace(stop=asking.stop, wrote=wrote, logs=logs))
                    return
                self.asking, self.series = None, False
                if command == "merge-listed" and run and not set(self.listed_heads(run)) <= set(asking.context):
                    self.say("The PRs listed changed since this card opened. Open it again.")
                    return
                offer = None
                if words and command != "keep" and run and question(run) and left(self.engine, run):
                    asked = asked_of(run.reason)
                    said = tuple(f"{ask} {shortened(note)}" for ask, note in notes) or (f"{KEPT}{asked}", shortened(words))
                    offer = Ask(asking.key, f"Keep that as a standing decision for {run.repo}?", said, (("Keep it", "keep", words),), "", "keep")
                words = f"{asking.within}/{words}" if asking.within else words
                if command == SIZE:
                    self.sizing.append(words)
                self.send(*spell(command, asking.key, *flags, words), stop=asking.stop, logs=logs, wrote=wrote, then=(asking.key, offer))
            else:
                self.say(EMPTY_ENTER)
        elif key in (curses.KEY_UP, curses.KEY_DOWN):
            if self.choice is not None:
                self.choice = max(0, min(self.choice + (1 if key == curses.KEY_DOWN else -1), len(asking.options) - (not asking.typed)))
            elif key == curses.KEY_DOWN:
                self.choice = 0
        elif key in BACKSPACES:
            self.cut(max(self.cursor - 1, 0), self.cursor)
        elif key == curses.KEY_DC:
            self.cut(self.cursor, self.cursor + 1)
        elif key == CTRL_U:
            self.cut(0, self.cursor)
        elif key == CTRL_W:
            self.cut(len(re.sub(r"\S*\s*$", "", self.typed[: self.cursor])), self.cursor)
        elif key == curses.KEY_LEFT:
            self.cursor = max(self.cursor - 1, 0)
        elif key == curses.KEY_RIGHT:
            self.cursor = min(self.cursor + 1, len(self.typed))
        elif key == curses.KEY_HOME:
            self.cursor = 0
        elif key == curses.KEY_END:
            self.cursor = len(self.typed)
        elif 32 <= key < curses.KEY_MIN and key != 127:
            self.insert(chr(key))

    def open_edit(self, key: str) -> None:
        """The diff and its yes are in a terminal of their own: see features/protected_edit.md."""
        try:
            self.engine.tools.open_edit(key)
        except STOPS as failed:
            self.say(f"No terminal opened. Run `workshop {APPLY_EDIT} {key}` in your own. {failed}")

    def put_down(self, asking: Ask) -> None:
        """Leaves a card unanswered, with your draft and your place in a series kept."""
        run = self.counted(asking)
        if run:
            self.record.peeked(run)
        if asking.command == CHOOSE_STEP:  # your words go back into the card they were typed in
            self.drafts[asking.key, f"send-to {asking.options[0][2]}", asking.stop] = asking.flags[0]
        else:
            self.drafts[asking.key, asking.command, asking.stop] = self.typed
        if self.series and run:
            self.paused[asking.key] = (asking, self.queue, self.given, asking.stop)
        self.asking, self.series = None, False

    def stops(self, tab: int) -> list[tuple[Row, Run | None, str]]:
        """The rows of a tab that `a` opens a card for, in the order of Needs you, each with the key of its card."""
        rows = self.standing().on(None if tab == NOW else TABS[tab])["Needs you"]
        behind = by_ref(self.runs)
        return [(row, run, named(run) if run else str(row.asked.number)) for row in rows if ANSWER in self.run_actions(run := self.apart[row.ref] if row.ref in self.apart else run_for(behind.get(row.ref, []), row.ref)) or row.ref[0] == "#ask"]

    def next_stop(self, asking: Ask, by: int) -> None:
        """The card of the next stopped run, in the order of Needs you."""
        stops = self.stops(self.tab)
        here = next((n for n, (_, _, key) in enumerate(stops) if key == asking.key), None)
        if here is None or len(stops) < 2:
            return
        row, run, _ = stops[(here + by) % len(stops)]
        self.put_down(asking)
        self.open_stop(row, run)

    def open_stop(self, row: Row, run: Run | None) -> None:
        """Opens the card of a row. The selected row follows."""
        ref = row.ref
        self.picked, self.open, self.viewing, self.offset, self.side, self.earlier, self.filter = ref, ref if self.open else None, "", 0, 0, False, ""
        if run:
            self.begin_series(run)
        else:
            self.series = False
            self.begin_note(self.principal_ask(row))

    def follow_link(self, asking: Ask, kind: str) -> None:
        """Opens what lies behind a card, which stays. It counts for the card's run, whichever row is selected."""
        run, links = self.counted(asking), dict(asking.links)
        if run is None or kind not in links:
            return
        if kind == "diff":
            self.jump((run.repo, run.key), diff=True)
            return
        self.looking = True
        if kind == "report":
            self.record.opened(run, "reports")
        else:
            self.open = (run.repo, run.key)
        self.viewing, self.offset, self.side = links[kind], 0, 0

    def counted(self, asking: Ask) -> Run | None:
        return next((r for r in self.runs if named(r) == asking.key), None) if asking.counted else None

    def open_from(self, asking: Ask, opened: Ask, typing: bool, command: str) -> None:
        """A second card holds to the stop of the first, and logs the pick that opened it once it sends."""
        opened = opened._replace(stop=asking.stop, logs=asking.logs)
        self.opener = (opened, self.pick(asking, typing, command)) if asking.counted else None
        since = self.record.card
        self.begin_note(opened)
        self.record.card = since  # `took` runs from the first card, as `workshop events` says
        if command == DROP_IT:
            self.hold_enter()

    def log_answer(self, asking: Ask, typing: bool, command: str) -> Callable[[], None]:
        """Takes the figures at the key press. Calling what it returns logs them."""
        found = self.opener[1] if self.opener and self.opener[0] is asking else None
        if run := next((r for r in self.runs if named(r) == asking.key), None) if found else self.counted(asking):
            return self.record.answered(run, self.events_of(run), *(found or self.pick(asking, typing, command)), self.walking is not None)
        return lambda: None

    def pick(self, asking: Ask, typing: bool, command: str) -> tuple[str, int]:
        chose = "talk" if command == TALK else "own" if typing else ("recommended" if marked(asking) else "first") if self.choice == 0 else "other"
        return chose, sum(found != TALK for _, found, _ in asking.options)

    def paste(self, screen: Keys) -> int:
        """Reads what follows an escape. A paste goes in whole, and anything else is an escape, plus keys to handle next."""
        screen.timeout(0)
        seen = bytearray()
        while len(seen) < len(PASTE_START) and (key := screen.getch()) != curses.ERR:
            seen.append(key & 0xFF)
        if bytes(seen) != PASTE_START:
            screen.timeout(1000)
            for key in reversed(seen):
                curses.ungetch(key)
            return ESCAPE
        pasted = bytearray()
        while not pasted.endswith(PASTE_END) and len(pasted) < PASTE_LIMIT:
            if (key := screen.getch()) != curses.ERR and 0 <= key < 256:
                pasted.append(key)
        screen.timeout(1000)
        if self.asking:
            self.insert(pasted.removesuffix(PASTE_END).decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n"))
        return curses.ERR

    def catch_up(self) -> None:
        """Quietly, unlike r: you did something, and the board shouldn't get in the way of your next key."""
        if "rate limit" in self.snapshot.get("prs", {}).get("error", "") and self.clock() - self.caught < BACK_OFF_SECONDS:
            return
        self.caught = self.clock()

        def work() -> None:
            try:
                self.engine.tools.workshop("refresh")
            except STOPS:
                pass  # the header shows how old it is
            except Exception as failed:
                from .features import board_errors  # here, as `workshop update` loads no feature file

                board_errors.save(self.store.root, failed, self.clock())

        threading.Thread(target=work, daemon=True).start()

    def send(self, *args: str, stop: tuple[str, ...] = (), logs: tuple[Callable[[], None], ...] = (), wrote: tuple[str, ...] = (), then: tuple[str, Ask | None] | None = None) -> None:
        """Commands can take a while on GitHub or Jira, so the board keeps drawing, and a key pressed meanwhile waits its turn. The same command twice runs once. One with a `stop` is checked again as its turn comes, and by the command under its lock. `logs` run once it has, unless the stop had moved. `then` is the run to carry on with and its offer, held only once the command has gone."""
        with self.sending:
            if args in self.pending:
                return
            if stop or then or logs:
                self.checks[args] = stop, logs, wrote, then
            self.pending.append(args)
            if self.refreshing:
                return
            self.refreshing, self.failed = True, False
        threading.Thread(target=self.work_through, daemon=True).start()

    def work_through(self) -> None:
        while True:
            with self.sending:
                if not self.pending:
                    self.refreshing = False
                    return
                args = self.pending[0]
                stop, logs, wrote, then = self.checks.get(args, ((), (), (), None))
            unsent = wrote
            try:
                if stop and self.stop_now(args[1]) != stop:
                    self.turn_down(args, wrote)
                    continue
                unsent = ()
                handed = HANDED_STOP.set(stop[0] if stop else "")
                try:
                    said = self.engine.tools.workshop(*args)
                except STOPS as failed:
                    if stop and SAID_MOVED.search(str(failed)):  # it moved while the command waited for the lock
                        self.turn_down(args, wrote)
                        continue
                    for log in logs:
                        log()
                    raise
                finally:
                    HANDED_STOP.reset(handed)
                for log in logs:
                    log()
                if (closed := str(said).partition(NOTES_CLOSED))[1]:  # before `follow`, so no status line takes its place: features/note.md
                    self.say(f"{closed[1]}{closed[2]} Each one but a suggestion you took is also in `answers.md` in the records folder of the run.")
                    self.failed = True
                if then:
                    key, offer = then
                    if stop:  # the keep offer has none. Set before `follow`, which the screen's thread reads
                        self.answered_at[key] = stop
                        self.drop_refused(key)
                    self.follow[key] = offer or self.follow.get(key)
                if args[0] == "update" and str(said).startswith(INSTALLED):
                    self.reopen = True  # the open board still runs the old code
                if args[0] != "refresh":
                    self.catch_up()
            except Exception as failed:  # any other would end this thread, with its command queued for good
                said = str(failed)
                if not isinstance(failed, STOPS):
                    from .features import board_errors  # here, as `workshop update` loads no feature file

                    board_errors.save(self.store.root, failed, self.clock())
                    said = f"The command broke. {board_errors.words(failed)}"
                self.say(" ".join(filter(None, (said, you_typed(unsent)))), first=True)
                self.failed = True
                if args[0] == SIZE:  # a later command clears `failed`, and an older entry mustn't answer for this one
                    self.sizing = [one for one in self.sizing if one != args[-1]]
                if args[0] == "merge" and (found := HeadMoved.SAID.search(str(failed))):
                    if args[1] not in self.reasked:
                        self.moved[args[1]] = found[1]
                    self.catch_up()  # the row still shows the old head
            self.finished(args)

    def turn_down(self, args: tuple[str, ...], wrote: tuple[str, ...]) -> None:
        """An answer whose stop has moved. Nothing is drawn here, as that would race your keys."""
        self.say_moved(args[1], wrote)
        self.refused.append(args[1])
        self.finished(args)

    def finished(self, args: tuple[str, ...]) -> None:
        with self.sending:
            self.checks.pop(args, None)
            self.pending.pop(0)

    def behind(self) -> bool:
        return bool(self.engine.store.read(UPDATE).get("missing"))

    def say(self, text: str, first: bool = False) -> None:
        kept = self.unread if self.failed and self.message else []  # an unread failure is never replaced
        if text not in kept:
            kept = [text, *kept] if first else [*kept, text]
        self.unread, self.message, self.said = kept, " ".join(kept), self.clock()

    def jump(self, target: tuple[str, str] | None, diff: bool = False) -> None:
        run = self.run_of(target)
        try:
            if run is None or not run.pane:
                raise KeyError("no workspace")
            self.engine.tools.focus(run.pane)
            self.record.opened(run, "diffs")
            if diff or self.engine.review_ready(run):
                self.send("review", named(run))  # hunk may have been closed since
        except STOPS:
            self.say("That run has no workspace now.")

    def refresh(self) -> None:
        self.send("refresh")

    def header(self, width: int = 120) -> Line:
        """Each tab's count is what waits on you there, and turns yellow when something new has arrived since you last looked. Too narrow for every name, only the current tab keeps its own."""
        piles = self.piles()
        self.looked[self.tab] = piles[self.tab]
        for named in (set(range(len(TABS))), {self.tab}):
            parts = []
            for i, tab in enumerate(TABS):
                style = "tab-on" if i == self.tab and not self.open else "tab"
                count = f"{len(piles[i])} " if piles[i] else ""
                parts += [Span(f" {SIGNS[tab]} {tab} " if i in named else f" {SIGNS[tab]} ", style, f"tab:{i}"), Span(count, "row-yellow" if piles[i] - self.looked[i] else style, f"tab:{i}"), Span(" ")]
            if columns(Line(parts).text) <= width:
                break
        return Line(parts)

    def their_gates(self) -> set[tuple[str, str]]:
        from . import owners  # here, as `workshop update` loads no feature file

        return owners.their_gates(self.saved, self.runs) if self.saved else set()

    def status(self) -> Line:
        """One quiet line at the bottom, under the keys, the same on every tab: what's left of the limits and machine, when the lists were last fetched, and why new work waits. A phone has room for less: docs/reference/safety.md, Limits."""
        sources = {**{f"{name}'s backlog": found for name, found in self.snapshot.get("repos", {}).items()}, **({"PRs": self.snapshot["prs"]} if "prs" in self.snapshot else {})}
        lists = (("backlogs", self.snapshot.get("repos", {}).values()), ("PRs", [self.snapshot.get("prs", {})]))
        ages = [f"{name} updated {ago(self.clock() - min(times))} ago" for name, found in lists if (times := [one["polled_at"] for one in found if one.get("polled_at")]) and (not self.phone or any(one.get("error") for one in found))]
        age = ", ".join(ages) or ("" if any(one.get("polled_at") for _, found in lists for one in found) else "not updated yet")
        failed = [name for name, found in sources.items() if found.get("error")]
        held = self.engine.throttle.hold_new(len([r for r in self.runs if r.stands == "working" and not r.waits_for_data and not r.waits_for_base])) or (full_pile(self.runs, self.snapshot.get("prs", {}).get("items", []), limit, set(self.standing().settled), self.their_gates()) if (limit := self.cfg.get("max_waiting", 0)) else "") or load_held(self.cfg)
        from .features.github_limit import Meter, clock_time  # here, as `workshop update` loads no feature file

        limited = Meter(self.engine.store.root).read().get("hold", {}).get("latest", 0)
        gap = [Span("")] * self.phone
        return Line([*usage_line(self.engine.throttle.pace(), self.meter.read(), self.phone), Span(f"  {age}", "dim"), *gap, Span(f"   GitHub's hourly limit holds the runs, until {clock_time(limited)} at the latest" if limited else "", "yellow"), *gap, Span(f"   couldn't update {', '.join(failed)}" if failed else "", "yellow"), *gap, Span(f"   held: {held}" if held else "", "yellow"), *gap, Span("   herdr isn't answering, so runs wait as they are" if self.engine.store.read(HERDR).get("reason") else "", "yellow"), *gap, Span(f"   workshop is {behind} behind: {update_command(CHECKOUT)}{'' if managed(CHECKOUT) else ', or u'}" if (behind := len(self.engine.store.read(UPDATE).get("missing", []))) else "", "yellow"), *gap, Span("   workshop updated: quit and reopen the board to run it" if self.reopen else "", "yellow")])

    def repo_chips(self, standing: Standing | None = None) -> list[Line]:
        """Where your pile is, once it spans repos. A click narrows the list to one, and again to undo."""
        repos = Counter(found.repo for found in (standing or self.standing()).waiting() if found.repo)
        if len(repos) < 2:
            return []
        chips = [part for repo, count in repos.most_common() for part in (Span(f" {repo} {count} ", "tab-on" if self.filter == repo else "tab", f"filter:{repo}"), Span(" "))]
        return [Line([Span(" "), *chips]), plain()]

    def footer(self, width: int = 120) -> Line:
        busy = [Span(f"Working{f', {queued} queued' if (queued := len(self.pending) - 1) > 0 else ''}... ", "dim")] if self.refreshing else []
        if self.message and self.clock() - self.said < MESSAGE_SECONDS:
            return Line([Span(self.message, "yellow")])
        if self.finding:
            return Line([Span(f" / {self.filter}{CURSOR}", "bold"), Span("   enter keeps it, esc clears it", "dim")])
        return Line(busy + self.buttons(width))

    def buttons(self, width: int) -> list[Span]:
        """The keys along the bottom for what's selected."""
        lines = self.lines(width)
        uses: dict[int, str] = {}
        for use in KEYS:
            if use.codes[0] not in uses and (found := use.rule(self, lines)):
                uses[use.codes[0]] = use.words(self, found, lines)
        keys = sorted((key for key in uses if uses[key]), key=lambda key: key == DROP)  # last, away from `a answer`
        return [part for key in keys for part in (Span(f" {uses[key]} ", "button", f"key:{key}"), Span(" "))]

    def note(self, width: int, height: int | None = None) -> list[Line]:
        """Grows upward as you type, so what you're answering stays in view. A card taller than `height` gives up rows in the order docs/reference/board.md lists."""
        if self.failed and self.message and not self.asking:
            return [*message_rows(self.message, width), plain(" any key clears this", "dim")]
        if self.asking is None:
            line = self.footer(width)
            return message_rows(line.text, width) if self.message and line.text == self.message else fold(line, width)  # a message is one span, which `fold` can't break
        asking, room = self.asking, max(width - 4, 20)
        typing = self.choice == len(asking.options)
        keep = asking.command == "keep"
        part = asking.short
        numbered_as = f"Decision {asking.decision}" if asking.decision else ""
        title = " ".join(filter(None, (numbered_as, "" if asking.key.isdecimal() and numbered_as else asking.key or "Answer", part.place if part else "")))
        question = part.ask if part else asking.question
        if self.walking:
            title, question = self.walking.heading(part.place if part else "", question)
        head = [rule(cell(title, width - 6).rstrip(), width), *wrapped(question, width - 1, "bold")]
        ranked: list[tuple[float, Line]] = [(1, head[0])]  # the higher a row's rank, the sooner it goes
        follows: set[int] = set()  # the rows that carry on the line of the row before

        def one_line(rows: list[tuple[float, Line]]) -> None:
            follows.update(range(len(ranked) + 1, len(ranked) + len(rows)))
            ranked.extend(rows)

        one_line([(1 if i else 0, line) for i, line in enumerate(head[1:])])
        context = [*part.below(), *part.advice()] if part else asking.context
        uncut = part.uncut if part else ""  # the last line of `context`, where there is one
        for line in context:
            if not line.startswith(ANSWERS):
                clash = asking.command == "merge" and line.startswith(CLASH)  # whole, and kept longer than the rest
                parts = [part.text for part in wrapped(line, room)]
                if not (keep or uncut or clash) and len(parts) > BRIEF_ROWS:
                    parts = [*parts[: BRIEF_ROWS - 1], unfinished(parts[BRIEF_ROWS - 1], room)]
                one_line([(0 if line == uncut else (2 if i else 0) if keep else 2 if clash else 6, plain(f" {part}")) for i, part in enumerate(parts)])
        end = len(ranked) - 1
        ranked.append((6, plain()))
        texts = dict(part.options) if part else {}
        said = [texts.get(number, label) for number, label in zip(numbered(asking), [*asking.says, *(label for label, _, _ in asking.options[len(asking.says) :])])]
        if part and part.picked is not None and said:
            said[0] += RECOMMENDED
        for i, (number, label) in enumerate(zip(numbered(asking), said)):
            parts = [part.text for part in wrapped(f"{number}. {label}" if asking.counted else label, room)]
            if i != self.choice and len(parts) > OPTION_ROWS:
                parts = [*parts[: OPTION_ROWS - 1], unfinished(parts[OPTION_ROWS - 1], room)]
            ranks = (0, 1 if part and part.long_ask else 4) if i == self.choice else (3, 5)  # the end of a long question is in there
            one_line([(ranks[bool(j)], plain(f" {'›' if i == self.choice and not j else ' '} {part}", "bold" if i == self.choice else "")) for j, part in enumerate(parts)])
        if asking.links:
            buttons = [part for kind, _ in asking.links for part in (Span(f" {LINK_KEYS[kind][1]} opens the {kind} ", "button", f"key:{LINK_KEYS[kind][0]}"), Span(" "))]
            ranked += [(5.5, line) for line in fold(Line([Span(" "), *buttons]), width - 1)]
        shown = self.message if self.failed or self.clock() - self.said < MESSAGE_SECONDS else ""
        ranked += [(0, line) for line in message_rows(shown, width - 1)]
        if (typed := you_typed(self.printed.get(asking.key, ()))) not in shown:
            ranked += [(0.1, line) for line in wrapped(typed, width - 1, "yellow")]  # goes before the row you're typing on
        for line in asking.context:
            if line.startswith(ANSWERS):
                one_line([(0.5, plain(f" {part.text}")) for part in wrapped(line, room)])
        ranked += [(0, plain(f" {'›' if typing else ' '} {asking.typed}:", "bold" if typing else ""))] if asking.typed else []  # a plain yes or no has no words of your own
        marked = self.typed[: self.cursor] + (CURSOR if typing else "") + self.typed[self.cursor :]
        rows = [part for line in marked.split("\n") for part in textwrap.wrap(clean(line), room, drop_whitespace=False, replace_whitespace=False, break_on_hyphens=False) or [""]]
        here = next((i for i, row in enumerate(rows) if CURSOR in row), 0)
        first = max(0, min(here - NOTE_ROWS + 1, len(rows) - NOTE_ROWS))
        ranked += [(0 if CURSOR in row else 1, plain(f"   {row}")) for row in rows[first : first + NOTE_ROWS]]
        tab = ", tab next stop" * asking.counted
        keys = [f"up and down choose, enter confirms{tab}, esc keeps a draft" if asking.options else "enter sends, esc keeps a draft"]
        if self.walking:
            from .features import walk  # here, as `workshop update` loads no feature file

            keys = walk.key_lines(asking, self.choice, asking.command == SNOOZE_NOW)
        ranked += [(1, line) for text in keys for line in wrapped(text, width - 1, "dim")]
        spare = len(ranked) - height if height is not None else 0
        cut = set(sorted(range(len(ranked)), key=lambda i: (-ranked[i][0], -i))[: max(spare, 0)])
        kept = [i for i in range(len(ranked)) if i not in cut]
        self.cramped = bool(uncut) and (end in cut or width < room + 4)
        rows = wrapped(CRAMPED, width - 1, "yellow") if self.cramped else []
        fits = len(kept) + len(rows) if height is None else max(height, 0)
        if self.cramped:
            kept = kept[: max(fits - len(rows), 0)]
        drawn = set(kept)
        card = [plain(unfinished(line.text, width - 1), line.spans[0].style) if i + 1 in follows and i + 1 not in drawn else line for i, line in ((i, ranked[i][1]) for i in kept)]
        return [*card, *rows][:fits] if self.cramped else card

    def full(self, width: int) -> bool:
        """A detail or report across the whole window, which scrolls like the panel rather than stepping through its links."""
        return bool(self.open or self.viewing) and not self.panelled(width)

    def wheel(self, by: int, width: int) -> None:
        if self.full(width):
            self.scroll(by, width)
            return
        lines = self.lines(width)
        for _ in range(abs(by)):
            self.move(1 if by > 0 else -1, lines)

    def click(self, x: int, y: int, width: int) -> bool:
        """Does what the thing under the pointer does. False means leave."""
        return self.act(self.aimed(x, y), width)

    def view(self) -> tuple[Any, ...]:
        return self.tab, self.open, self.viewing, self.filter, self.finding

    def aimed(self, x: int, y: int) -> Target | None:
        """What was drawn at a place on the screen the person was looking at."""
        frame = self.before if self.before is not None else self.frame._replace(regions=self.regions)
        for top, left, right, action in frame.regions:
            if y == top and left <= x < right:
                return Target(action, next((text for at, text in frame.painted.get(y, []) if at == left), ""), frame)
        return None

    def act(self, target: Target | None, width: int) -> bool:
        """Does what a thing said when it was pressed, or nothing if that has gone. False means leave."""
        if target is None:
            return True
        action, label, frame = target
        if isinstance(action, tuple):
            if action[0] == "#file":
                if self.stands(frame, width):
                    self.enter(action)
            elif action not in self.choices(self.lines(width)):
                pass  # its row has left the list
            elif self.panelled(width):
                self.peek(action, frame.ref)
                self.unfolded = action if action == frame.story else None
                self.picked, self.viewing, self.side, self.earlier = action, "", 0, False  # the panel shows it, so there's nothing to open
            elif self.asking is frame.card:
                self.enter(action)
            return True
        kind, _, value = action.partition(":")
        if kind == "filter":
            if not any(span.action == action for line in self.lines(width) for span in line.spans):
                return True
            self.filter = frame.view[3]  # so the chip turns on or off as it did on that screen
        if kind == "key" and not self.stands(frame, width, int(value), label):
            return True
        return self.click_action(action, width)

    def stands(self, frame: Frame, width: int, key: int = 0, label: str = "") -> bool:
        """Whether a key or link drawn on `frame` still does what it said. Where it acts on a row, that row is selected again."""
        if self.view() != frame.view or self.asking is not frame.card:
            return False
        if key and self.asking:  # any other key would type into the card or close it: docs/reference/board.md
            return any(LINK_KEYS[kind][0] == key for kind, _ in self.asking.links)
        if any(use.anywhere and key in use.codes for use in KEYS):
            return True
        was, self.unfolded = (self.picked, self.side, self.earlier, self.unfolded), frame.story
        lines = self.lines(width)  # in the full page this is the story, so the fold comes first
        selected = frame.ref == (self.open or self.selected(lines))
        if selected or frame.ref in self.choices(lines):
            if not selected:
                self.picked, self.side, self.earlier = frame.ref, 0, False
            if not key or clean(f" {self.words_of(key, lines)} ") == label:
                return True
            drawn = [*lines, *(self.panel(width) if self.panelled(width) else [])]  # the keys in a detail and a story
            if any(span.action == f"key:{key}" and clean(span.text) == label for line in drawn for span in line.spans):
                return True
        self.picked, self.side, self.earlier, self.unfolded = was
        return False

    def peek(self, ref: tuple[str, str], shown: tuple[str, str] | None) -> None:
        """A click on a new row counts for the run whose question it brings up. `shown` is the row selected at the press."""
        from .features import question_first  # here, as `workshop update` loads no feature file

        one = question_first.asked(self.standing(), ref) if ref != shown else None
        if one and one.run and ANSWER in self.run_actions(one.run):
            self.record.peeked(one.run)

    def click_action(self, action: str, width: int = 120) -> bool:
        kind, _, value = action.partition(":")
        if kind == "tab":
            self.tab, self.open, self.viewing, self.offset, self.side = int(value), None, "", 0, 0
            self.record.tab(TABS[self.tab])
            return True
        if kind == "filter":
            self.filter, self.picked = "" if self.filter == value else value, None
            return True
        return self.press(int(value), width)

    def mouse(self, x: int, y: int, state: int, width: int) -> bool:
        if state & (curses.BUTTON4_PRESSED | curses.BUTTON5_PRESSED):
            by = -WHEEL if state & curses.BUTTON4_PRESSED else WHEEL
            if self.panelled(width) and x > self.list_width(width):
                self.scroll(by, width)
            else:
                self.wheel(by, width)
        elif state & curses.BUTTON1_PRESSED:
            self.record.acted()
            target = self.aimed(x, y)
            if target and isinstance(target.action, str) and target.action.startswith("tab:"):  # a tab switches on the press, so a hand that moves before the release still lands
                return self.act(target, width)
            self.grab, self.reach, self.pressed, self.lit = (x, y), None, target, False
        elif state & curses.REPORT_MOUSE_POSITION and self.grab:
            self.reach = (x, y)
        elif state & curses.BUTTON1_RELEASED and self.grab:
            start, target, self.grab, self.reach, self.pressed = self.grab, self.pressed, None, None, None
            if y == start[1] and abs(x - start[0]) < JITTER:
                return self.act(target, width)
            self.copy_selection(start, (x, y))
        return True

    def took(self, kind: str, started: float) -> None:
        """Counts for the tab you're on now, so a switch counts for the one you land on."""
        self.timing.took(TABS[self.tab], kind, time.perf_counter() - started)

    def timed_mouse(self, x: int, y: int, state: int, width: int) -> bool:
        acts = state & (curses.BUTTON4_PRESSED | curses.BUTTON5_PRESSED | curses.BUTTON1_PRESSED) or (self.grab and state & curses.BUTTON1_RELEASED)
        started = time.perf_counter()
        stays = self.mouse(x, y, state, width)
        if acts and not self.grab:  # a press that waits for its release, or a drag, has done nothing to time yet
            self.took("keys", started)
        return stays

    def next_key(self, screen: Keys, wait: int) -> int:
        """Input already waiting after a redraw was aimed at the screen before it. An empty queue ends that."""
        screen.timeout(0)
        key = screen.getch()
        screen.timeout(wait)
        if key == curses.ERR:
            self.before = None
            key = screen.getch()
        return key

    def drain(self, screen: Keys, width: int) -> bool:
        """A drag sends an event per cell and a wheel one per notch, and a redraw for each falls behind the hand, so all that's waiting is one redraw. A press waits a moment for its release, so a click draws once. A stream that never ends still gets its redraws. False means leave."""
        key, stays, until = curses.KEY_MOUSE, True, time.perf_counter() + RELEASE_WAIT / 1000
        screen.timeout(RELEASE_WAIT if self.grab and not self.reach else 0)
        while stays and time.perf_counter() <= until and (key := screen.getch()) == curses.KEY_MOUSE:
            screen.timeout(0)
            try:
                _, x, y, _, state = curses.getmouse()
            except curses.error:
                continue
            if state & curses.REPORT_MOUSE_POSITION and self.grab:
                self.reach = (x, y)
            else:
                stays = self.timed_mouse(x, y, state, width)
        if key == curses.ERR:
            self.before = None
        elif key != curses.KEY_MOUSE:
            curses.ungetch(key)
        screen.timeout(1000)
        return stays

    def selection(self, start: tuple[int, int], end: tuple[int, int], frame: Frame | None = None) -> list[tuple[int, int, int]]:
        """Rows as (y, from, to), held to the column the drag began in, so the list and panel never mix."""
        shown = frame or self
        left, right = (0, shown.edge or shown.right) if not shown.edge or start[0] < shown.edge else (shown.edge + 2, shown.right)
        first, last = TOP + 2, shown.rows - 4
        (top, x1), (bottom, x2) = sorted(((min(max(y, first), last), max(min(x, right - 1), left)) for x, y in (start, end)))
        return [(y, x1 if y == top else left, x2 + 1 if y == bottom else right) for y in range(top, bottom + 1)]

    def row_text(self, y: int, left: int, right: int, frame: Frame | None = None) -> str:
        shown = frame or self
        if right >= shown.right:  # a command or URL can run past the edge of the board
            right = max([right, *(at + columns(text) for at, text in shown.painted.get(y, []))])
        cells = [" "] * right
        for at, text in shown.painted.get(y, []):
            for letter in text:
                wide = columns(letter)
                if wide and left <= at < right:
                    cells[at] = letter
                    if wide == 2 and at + 1 < right:
                        cells[at + 1] = ""  # the letter fills both cells
                elif not wide and left < at <= right:
                    cells[at - 1] += letter
                at += wide
        return "".join(cells[left:right]).rstrip()

    def copy_selection(self, start: tuple[int, int], end: tuple[int, int]) -> None:
        frame = None if self.before == Frame() and self.lit else self.before  # two redraws behind, only a drag that shows on screen has text to copy
        text = "\n".join(self.row_text(*row, frame) for row in self.selection(start, end, frame)).strip("\n")
        if not text:
            return
        try:
            self.engine.tools.copy(text)
            self.say(f"Copied {len(text)} characters.")
        except STOPS as failed:
            self.say(str(failed))

    def window(self, lines: list[Line], height: int) -> list[Line]:
        chosen = self.selected(lines)
        on = [i for i, line in enumerate(lines) if any(ref == chosen for _, ref in refs(line))]
        if on:
            at, end = on[0], on[0]
            while end + 1 in on:  # a row of two lines scrolls into view whole
                end += 1
            # `move` scrolls on past the last pick, so don't pull the window back: shipped.md.
            past = self.tab == SHIPPED and not (self.open or self.viewing) and chosen == self.choices(lines)[-1]
            self.offset = max(min(self.offset, len(lines) if past else at), end - height + 1)
        self.offset = max(0, min(self.offset, len(lines) - height))
        return lines[self.offset : self.offset + height]

    def put(self, screen: curses.window, y: int, line: Line, styles: dict[str, int], width: int, selected: bool = False, left: int = 0, chosen: tuple[str, str] | None = None, spill: bool = False) -> None:
        x = left
        for span in line.spans:
            text = clean(span.text)
            if x >= width - 1:
                break
            attr = styles.get(f"row-{span.style}", styles[span.style]) if selected or (chosen and span.action == chosen) else styles[span.style]
            screen.addnstr(y, x, text, max(len(text), width - 1 - x) if spill else width - 1 - x, attr)  # curses fails on a size of 0
            self.painted.setdefault(y, []).append((x, text))
            if span.action:
                self.regions.append((y, x, x + columns(text), span.action))
            x += columns(text)
        if selected and x < width - 1:
            screen.addnstr(y, x, cell("", width - 1 - x), width - 1 - x, styles["row-"])
        if line.ref:
            self.regions.append((y, left, width, line.ref))

    def size(self, screen: curses.window) -> tuple[int, int]:
        rows, width = screen.getmaxyx()
        return rows, min(width, PHONE_WIDTH + 1) if self.phone else width

    def draw(self, screen: curses.window, styles: dict[str, int]) -> None:
        self.framed = {}
        try:
            self.paint(screen, styles)
        finally:
            self.framed, self.stood = None, None

    def paint(self, screen: curses.window, styles: dict[str, int]) -> None:
        rows, width = self.size(screen)
        lines = self.lines(width - 1)
        chosen = self.selected(lines)
        self.regions, self.painted = [], {}
        self.right, self.rows = width - 1, rows
        screen.erase()
        self.put(screen, TOP, self.header(width - 1), styles, width)
        status = fold(self.status(), width - 1)
        if self.unreadable:
            status.append(plain(cell(clean(self.unreadable), width - 1).rstrip(), "yellow"))
        room = rows - TOP - 4 - len(status)
        if self.asking and self.looking and (self.viewing or self.open):
            room //= 2  # what you opened from the card has to be readable above it
        cols = screen.getmaxyx()[1]  # a row longer than the screen wraps onto the ones left blank for it
        foot = [row for line in self.note(width - 1, room) for row in (line, *[plain()] * ((columns(line.text) - 1) // cols))][-room:]
        height = rows - TOP - 3 - len(status) - len(foot)  # the status line takes the bottom rows, with a gap above it
        panelled = self.panelled(width - 1)
        edge = self.list_width(width - 1) + 1 if panelled else width
        self.edge = edge if panelled else 0
        for y, line in enumerate(self.window(lines, height), TOP + 2):
            self.put(screen, y, line, styles, edge, bool(line.ref) and line.ref == chosen, chosen=chosen)
        if panelled:
            side = self.panel(width - 1)
            self.side = max(0, min(self.side, len(side) - height))
            for y in range(TOP + 2, TOP + 2 + height):
                screen.addnstr(y, edge, "│", 1, styles["dim"])
            for y, line in enumerate(side[self.side : self.side + height], TOP + 2):
                self.put(screen, y, line, styles, width, left=edge + 2)
        for y, line in enumerate(foot, rows - 1 - len(status) - len(foot)):
            self.put(screen, y, line, styles, width, spill=True)
        for y, line in enumerate(status, rows - len(status)):
            self.put(screen, y, line, styles, width)  # under the keys, out of the way of the page
        if self.grab and self.reach:
            self.lit = True
            for y, left, right in self.selection(self.grab, self.reach):
                screen.chgat(y, left, max(right - left, 0), curses.A_REVERSE)
        self.frame = Frame(self.regions, self.painted, self.view(), self.open or chosen, self.asking, self.edge, self.right, self.rows, self.told(self.open or chosen, width - 1))
        screen.refresh()

    def colours(self) -> dict[str, int]:
        """The terminal's own colours as curses styles, so the board follows its scheme. Default text stays the terminal's, so it's readable whatever the background."""
        curses.use_default_colors()
        grey, red = (8, 9) if curses.COLORS >= 16 else (0, 1)  # bright colours fall back to their base hue
        pairs = iter(range(1, 64))

        def pair(front: int, behind: int) -> int:
            number = next(pairs)
            curses.init_pair(number, front, behind)
            return curses.color_pair(number)

        styles = {"": 0, "bold": curses.A_BOLD, "row-": pair(-1, grey), "row-bold": pair(-1, grey) | curses.A_BOLD, "button": pair(-1, grey)}
        for style, hue in {"red": red, "yellow": 3, "green": 2, "mine": 4, "others": 6, "dim": -1}.items():
            styles[style], styles[f"row-{style}"] = pair(hue, -1), pair(hue, grey)
            if style != "dim":
                styles[f"on-{style}"] = pair(0, hue)
        styles["tab"] = styles["on-dim"] = styles["button"]
        styles["tab-on"] = styles["on-mine"]  # bold black turns grey where bold means bright, as in Windows Terminal
        styles["row-dim"] = styles["row-"]  # faint text on the selection background is unreadable
        styles["dim"] |= curses.A_DIM
        styles["theirs"], styles["row-theirs"] = styles["dim"], pair(0, grey)  # selected, faint grey would vanish into the grey behind it
        return styles

    def loop(self, screen: curses.window) -> None:
        curses.curs_set(0)
        styles = self.colours()
        curses.mousemask(CLICKS)
        curses.mouseinterval(0)
        sys.stdout.write(DRAGS_ON + PASTES_ON)  # curses' own mouse mode reports presses, not movement
        sys.stdout.flush()
        screen.timeout(1000)
        while True:
            self.look()
            self.carry_on()
            wait = 100 if self.aside or (self.follow or self.sizing or self.checks or self.refused or self.moved) and not self.asking else 1000  # neither a read that ends nor the next question should wait for the redraw
            started = time.perf_counter()
            self.before = self.frame if self.before is None else Frame()  # two redraws behind, nobody can say which one a click was on
            self.draw(screen, styles)
            self.took("draws", started)
            if failed := self.timing.hourly(len(self.runs), len(self.events)):
                self.say(failed)
                self.failed = True
            key, width = self.next_key(screen, wait), self.size(screen)[1]
            if key == ESCAPE:
                key = self.paste(screen)
            if key == curses.KEY_MOUSE:
                try:
                    _, x, y, _, state = curses.getmouse()
                except curses.error:
                    continue  # an event curses couldn't read, such as one past the edge
                if not self.timed_mouse(x, y, state, width - 1):
                    return
                if not self.drain(screen, width - 1):
                    return
            elif key not in (curses.ERR, curses.KEY_RESIZE):
                started = time.perf_counter()
                if not self.press(key, width - 1):
                    return
                self.took("keys", started)


# A command to copy: in backticks, or with a `/` in its target: docs/reference/board.md
COMMAND = re.compile(r"(`workshop [^`]+`|workshop [a-z-]+ \S*/\S*[^\s,;.:](?: [0-9a-f]{40})?)")


def message_rows(text: str, width: int) -> list[Line]:
    """A command gets a row of its own, and neither it nor a URL is broken, so a long row runs past the board."""
    rows: list[str] = []
    for i, part in enumerate(COMMAND.split(clean(text))):
        rows += [part] if i % 2 else textwrap.wrap(part, max(width, 20), break_on_hyphens=False, break_long_words=False)
    return [plain(row, "yellow") for row in rows]


def fold(line: Line, width: int) -> list[Line]:
    """A row of keys or the status line onto as many rows as it needs, breaking only between parts."""
    parts: list[list[Span]] = [[]]
    for span in line.spans:
        parts[-1].append(span)
        if not span.text.strip():  # a gap ends a part, so a limit keeps its number
            parts.append([])
    rows, row, used = [], [], 0
    for part in filter(None, parts):
        size = columns("".join(span.text for span in part).rstrip())
        if row and used + size > width:
            rows.append(row)
            row, used = [], 0
        row += part
        used += columns("".join(span.text for span in part))
    return [Line(trim(row)) for row in [*rows, row]]


def trim(spans: list[Span]) -> list[Span]:
    while spans and not spans[-1].text.strip():
        spans = spans[:-1]
    return spans


def show(engine: Engine, cfg: dict[str, Any]) -> None:
    locale.setlocale(locale.LC_ALL, "")
    curses.set_escdelay(25)
    try:
        curses.wrapper(Board(engine, cfg).loop)
    finally:
        sys.stdout.write(DRAGS_OFF + PASTES_OFF)
        sys.stdout.flush()

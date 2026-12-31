"""Every open decision as one numbered list: features/asks.md."""

import fcntl
import json
import re
import sys
import time
from collections.abc import Callable, Iterable, Iterator, Set
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from functools import cached_property, partial
from hashlib import sha256
from itertools import count
from pathlib import Path
from typing import Any, NamedTuple

from .. import followups, short, stops, work_item_copy, workstreams
from ..backlog import SNAPSHOT
from ..boardview import APPLY, ASK_AGAIN, DONE_HOURS, LISTED, YOUR_MOVE, Row, Standing, ago, change_of, doing, heading, moved_at, name, next_move, number_of, rank, red_advice, title_in
from ..card import RECOMMENDED, bare, joined, parse, spell
from ..engine import Engine, Stop
from ..engine_base import DROPPED, KEY_HELD, MERGED_PRS, MERGES, MERGING, WORK_ITEM_CLOSED, at_gate, listed_prs, same_pr
from ..events import NAME, NUMBER, Event, Field
from ..finishing import here
from ..launch import repo_of
from ..merging import principal_hold, saved_tick_merges
from ..pipeline import RISKS, PipelineError
from ..prs import full
from ..shell import ToolError
from ..stopcards import APPLY_EDIT, DROP_IT, GAINS, MERGE_ROW, SEND_BACK, TALK, TALK_ROW, Ask, cards, numbered
from ..store import Run, Store, by_run, now, read_state, stamp
from ..without_me import merge_refusal
from . import Command, second_check

STATE, LOCK = "asks.json", "asks.lock"
QUEUE_ROW = "queue|"  # what starts the ident of a question on the queue
SUGGESTION_ROW = "suggestion|"  # and of a sum-up of a comment: features/other_comments.md
TOP = 999
TITLE = 12  # the most words of a title beside a number
YOUR_REVIEW_KEY, MERGE_KEY, ANSWER_KEY = "prefix+shift+u", "M", "a"
RUN_ANSWERS = ("approve", "send-to", "answer", "retry", "rethink", "override", "drop", "merge-listed", "published", APPLY_EDIT)
ANSWERING = (*RUN_ANSWERS, "merge", "follow-ups", "finish")  # every command besides `decide` whose answers are logged as `decided`
NAMED = re.compile(r"[\w.-]+/[\w.:-]+")
LINK = re.compile(r"https?://\S+")
FOLLOW_ASK = "File a follow-up work item: "
DRAFT_ASK = "A draft PR waits for your review: "
POST_ASK = " has a draft waiting for you to post: "
SUGGESTION_ASK = "Add this suggestion to "
HOLDS = re.compile(r"^[-*\s]*\**Holds up:[ \t*]*([^\s*].*)$", re.MULTILINE)
UNREADABLE = (Stop, PipelineError, ToolError, AttributeError, KeyError, IndexError, OSError, TypeError, ValueError)
CLEAR_YES = frozenset("accept accepted agree agreed approve approved confirm confirmed lgtm ok okay y yeah yep yes yup".split())  # one of these first is a yes, whatever follows
YES_WORDS = frozenset("all accept accepted agree agreed ahead approve approved as confirm confirmed correct do fine for go good great is it lgtm looks ok okay option please proceed recommendation right ship sounds sure that the this with works y yeah yep yes yup".split())
YES_PHRASES = frozenset(("go with your recommendation", "i'm happy with it", "let's do it", "looks good to me", "perfect", "sounds good to me", "start it", "that works for me", "that's fine"))
TO_DO = {  # by the word of a PR's row: the kind, what is asked, and the key or command that does it
    "fix": ("fix", "Fix the failing checks on #{number}, {title}?", "Press a on it on the board, or run `workshop fix-ci {url}`."),
    "respond": ("respond", "Respond to the review of #{number}, {title}?", "Press a on it on the board, or run `workshop reply {url}`."),
    "review": ("review", "Review #{number}, {title}?", "Press a on it on the board, or run `workshop pr {url}`."),
    "draft": ("ready", "Take #{number}, {title}, out of draft?", "Run `gh pr ready {url}`."),
}
SAYS = {  # what a pick does and costs, by the text of an option that has no card
    "Merge it": MERGE_ROW,
    "Queue it": "starts once there is room, spends a run",
    "Leave it designed": "starts nothing, the plan waits",
}
FOLLOW_UP = {"number": int} | dict.fromkeys(("state", "repo", "key", "title"), str)
CLOSED = {"ident": str, "read": dict, "called": str}
CARD = {"ask": str, "why_now": list, "options": list, "picked": (int, type(None)), "why": str, "holds_up": str}


def cut(title: str) -> str:
    """A title as it goes beside a number: one line, with no token."""
    return short.clip(short.cleaned([title])[0], TITLE)


def unsaid(link: str, text: str) -> bool:
    """Whether there is a link that `text` doesn't hold yet."""
    return bool(link) and not re.search(rf"{re.escape(link)}(?![\w/-])", text)


def linker(engine: Engine, runs: list[Run]) -> Callable[[str], tuple[str, str]]:
    """Gives the title and full link of a PR's URL or a `<repo>/<key>`, from saved files alone."""
    saved = read_state(engine.store, SNAPSHOT)
    items = {f"{repo}/{item.get('key')}": item for repo, held in saved.get("repos", {}).items() for item in held.get("items", [])}
    prs = {pr["url"]: pr for pr in saved.get("prs", {}).get("items", [])}
    by_name = {name(run): run for run in runs}

    def look(ref: str) -> tuple[str, str]:
        if LINK.fullmatch(ref):
            title = prs.get(ref, {}).get("title") or next((run_title(engine, run) for run in runs if run.pr == ref), "")
            link = ref
        elif run := by_name.get(ref):
            item = items.get(f"{run.repo}/{run.work_item}", {})
            title = run_title(engine, run) or item.get("title")
            link = run.pr if run.on_a_pr else copied_url(engine, run) or item.get("url")
        else:
            item = items.get(ref, {})
            title, link = item.get("title"), item.get("url")
        return str(title or ""), short.cleaned([link or ""])[0]

    return look


def copied_url(engine: Engine, run: Run) -> object:
    """The URL in the saved copy of the run's work item, or nothing."""
    try:
        return work_item_copy.loaded(engine.store.folder(run))["work_item"]["url"]
    except (OSError, ValueError, KeyError, TypeError):
        return ""


def about_of(one: "Found") -> str:
    """What a decision is about, for its link: a PR's URL or a `<repo>/<key>`. A question of the Principal that holds up none or several is about none."""
    if one.kind != "lead":
        return name(one.run) if one.run else one.ref or one.url
    held = {*refs_of(one.holds_up), *(link.rstrip(".,;:)>]") for link in LINK.findall(one.holds_up))}
    return held.pop() if len(held) == 1 else ""


@dataclass
class Found:
    ident: str  # which decision this is, so it keeps its number while it waits
    kind: str
    ask: str
    ref: str = ""
    why_now: list[str] = field(default_factory=list)
    options: list[tuple[int, str, str, str]] = field(default_factory=list)  # number, text, command and words
    picked: int | None = None
    why: str = ""
    holds_up: str = ""
    since: str = ""
    order: tuple[bool, int] = (False, 0)  # snoozed and its place in Needs you
    holds: list[str] = field(default_factory=list)  # where its count starts, then each work item it holds up
    place: int = 0  # on the list, from 1
    repo: str = "workshop"
    key: str = "asks"
    cards: list[Ask] = field(default_factory=list)
    run: Run | None = None
    url: str = ""
    head: str = ""
    number: int = 0
    choice: str = ""
    your_key: str = ""
    names: list[str] = field(default_factory=list)  # the PRs whose row on the board has its number
    background: list[str] = field(default_factory=list)  # at a gate, what its reports and options come to. Kept out of `why_now`, as a name in it holds no merge
    to_do: str = ""  # the key or command for one that `decide` can't answer
    clash: list[str] = field(default_factory=list)  # apart from why_now, which `open_decision` searches
    dropped: list[str] = field(default_factory=list)  # each go of yours that was dropped, which `why_now` holds too
    risk: str = ""  # at a gate, the one the run began with
    owner: str = ""  # who settles it, and why: owners.py
    owner_why: str = ""
    title: str = ""  # of its work item or PR, as anyone wrote it
    link: str = ""  # the full link of that work item or PR
    about: str = ""  # its title where `title` has none. Kept apart, as `title` is part of what the number stands for

    @cached_property
    def read(self) -> dict[str, str]:
        """What its number stands for, as a mark for each part. A change to one gives it a new number: features/asks.md."""
        cards = self.cards
        parts = {
            "question": [(card.question, card.asked) for card in cards] or (self.kind, self.ask),
            "reasons": ([card.context for card in cards] or (self.why_now, self.why), self.dropped),
            "background": (self.background, self.risk),
            "options": [(card.options, card.says, card.numbers, card.recommended, card.command) for card in cards] or ([row[:3] if self.head else row for row in self.options], self.picked),  # that of a merge ends in the commit, a part of its own
            "title": self.title,
            "commit": self.head,
        }
        return {part: sha256(repr(text).encode("utf-8", "surrogatepass")).hexdigest()[:12] for part, text in parts.items()}

    @property
    def waits_at_gate(self) -> bool:
        """Whether your go settles it as a gate. The list gives a fix that waits to push the kind `stop`, and that is a gate too: features/without_me.md."""
        return self.kind in ("gate", "stop") and bool(self.run) and at_gate(self.run)

    @cached_property
    def short_title(self) -> str:
        return cut(self.title)

    @property
    def called(self) -> str:
        """The decision in the words of a reply."""
        said = self.short_title or ("" if self.ref else short.clip(short.cleaned([self.ask])[0], TITLE))
        return " ".join(filter(None, (self.ref, json.dumps(said, ensure_ascii=False) if said else "")))

    @cached_property
    def shorts(self) -> list[short.Short]:
        """The short text of each question, built once, as the board draws it many times. The merge hold searches the full text: merging.py."""
        holds, noted = short.waits(self.holds_up), [*self.dropped, *self.clash]
        if self.kind == "suggestion":  # no part of it is cut: features/other_comments.md
            *about, said = self.why_now
            return [short.Short(self.ask, background=(*short.cleaned(about), said), options=tuple((n, text) for n, text, _, _ in self.options), uncut=said)]
        if self.cards:
            return short.of_cards(self.cards, bool(self.run and self.run.current and self.run.current.get("proposals")), noted, holds, self.risk)
        why = [line for line in self.why_now if line not in self.dropped]
        why = short.facts(why) if self.kind in ("queue", "gate", "stop") else [*filter(None, short.cleaned(why))]  # a gate or a stop with no card has the one line that says so
        lead = [short.QUEUE_WHY] if self.kind == "queue" else why[:1]
        [ask, holds, reason, todo], options = short.cleaned([self.ask, holds, self.why, self.to_do]), [(n, f"{text}: {SAYS[text]}" if text in SAYS and self.kind != "lead" else text) for n, text, _, _ in self.options]
        rows = [(n, text) for (n, _), text in zip(options, short.cleaned([text for _, text in options]))]
        place = short.PLACE.match(ask) if self.run else None  # a card that can't be read leaves the reason saved on the run
        return [short.fitted(ask[place.end() :] if place else ask, place[1] if place else "", [*lead, *short.cleaned(noted)], holds, why if self.kind == "queue" else why[1:], (), rows, self.picked, reason, [f"Do: {todo}"] * bool(todo), each=short.FACT if self.kind == "queue" else short.LIMIT)]

    @property
    def reference(self) -> str:
        """Ties a question box to this card. What waits on it is left out, as that can change while the box is open."""
        return sha256(repr((self.kind, self.ref, self.ident, self.cards or (self.ask, self.why_now, self.options, self.picked, self.why))).encode()).hexdigest()[:8]

    def label(self, place: str = "") -> str:
        """The line that says which decision this is. It holds no word of the short text."""
        return " ".join(filter(None, (self.ref, f"[{self.reference}]", place)))

    def titled(self, place: str = "", numbered: bool = False) -> str:
        """The same line with the title last, as anyone can write it."""
        number = f", decision {self.number}" if numbered and self.number else ""
        return self.label(place) + number + (f": {self.short_title}" if self.short_title else "")

    def entry(self) -> dict[str, Any]:
        """The short text and what a session needs beside it. A stop with several questions has each one whole under `questions`."""
        first, several = self.shorts[0], len(self.shorts) > 1
        whole = short.fitted("; ".join(one.ask for one in self.shorts), holds=first.holds) if several else first
        questions = [one.entry() for one in self.shorts] if several else []
        return {"number": self.number, "title": self.short_title or cut(self.about), "link": self.link, "kind": self.kind, "ref": self.ref, "reference": self.reference, **whole.entry(), "holds": self.holds, "since": self.since, "choice": self.choice, "your_key": self.your_key, "questions": questions, "owner": self.owner, "owner_why": self.owner_why}


def sound(entry: object, kinds: dict[str, Any]) -> bool:
    """The guard on an entry of a state file: one that fails it is skipped, and the rest still shows."""
    return isinstance(entry, dict) and all(key in entry and isinstance(entry[key], kind) for key, kind in kinds.items())


def sound_row(row: object) -> bool:
    if not sound(row, {"number": int}):
        return False
    if "card" not in row:
        return True
    return sound(row["card"], CARD) and all(isinstance(o, list) and len(o) == 2 for o in row["card"]["options"])


def dated(value: object) -> bool:
    try:
        stamp(value)
    except UNREADABLE:
        return False
    return True


def entries(engine: Engine, file: str) -> dict[str, Any]:
    return {key: entry for key, entry in read_state(engine.store, file).items() if sound(entry, {})}


def listed(folder: Path, runs: list[Run]) -> list[str]:
    """The run's agent writes this file, so it can hold anything."""
    try:
        return listed_prs(folder, runs)
    except (OSError, ValueError):
        return []


def mend(state: dict[str, Any]) -> dict[str, Any]:
    """STATE as read, with what isn't sound taken out."""
    rows = state.get("rows")
    state["rows"] = {ident: row for ident, row in rows.items() if sound_row(row)} if isinstance(rows, dict) else {}
    for row in state["rows"].values():
        row["since"] = row["since"] if dated(row.get("since")) else now()
    if "merged" in state:
        merged = state["merged"]
        state["merged"] = [url for url in merged if isinstance(url, str)] if isinstance(merged, list) else []
    if "closed" in state:
        closed = state["closed"]
        state["closed"] = {number: entry for number, entry in closed.items() if number.isdecimal() and sound(entry, CLOSED)} if isinstance(closed, dict) else {}
    for entry in (*state["rows"].values(), *state.get("closed", {}).values()):
        if "had" in entry:
            entry["had"] = [number for number in entry["had"] if isinstance(number, int)] if isinstance(entry["had"], list) else []
    state["next"] = state["next"] if isinstance(state.get("next"), int) else 1
    return state


@contextmanager
def locked_state(engine: Engine, wrote: list[int] | None = None) -> Iterator[dict[str, Any]]:
    """Its own lock, as `needs-you` never waits for workshop's. Written only where it changed, and `wrote` then gets the time of the file."""
    with (Path(engine.store.root) / LOCK).open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        try:
            check_idents(engine.store)
        except UNREADABLE:
            from . import typed_go  # here, as that file loads this one

            typed_go.end_refused(engine)  # before the write below loses what a number stood for
        state = read_state(engine.store, STATE)
        before = json.dumps(state, sort_keys=True)
        yield mend(state)
        if json.dumps(state, sort_keys=True) != before and (state["rows"] or state.get("queue") or before != "{}"):
            at = engine.store.write(STATE, state)
            if wrote is not None:
                wrote.append(at)


def entry_of(ident: str, row: dict[str, Any]) -> dict[str, Any]:
    """What the number of a row stands for, as its entry says once it is closed."""
    called = row.get("called") or json.dumps(short.clip(short.cleaned([row["card"]["ask"]])[0], TITLE), ensure_ascii=False) if "card" in row else row.get("called", "")
    return {"ident": ident, "read": row.get("read", {}), "called": called, "had": row.get("had", [])}


def stood_for(state: dict[str, Any], number: str) -> dict[str, Any] | None:
    """The entry of a number, open or closed, or None where STATE has none."""
    return next((entry_of(ident, row) for ident, row in state["rows"].items() if str(row["number"]) == number), None) or state.get("closed", {}).get(number)


def close(state: dict[str, Any], ident: str) -> dict[str, Any] | None:
    """Takes a decision off the list, and gives its row. The entry of its number goes last, as `give_number` goes by the order they closed in."""
    if row := state["rows"].pop(ident, None):
        closed = state.setdefault("closed", {})
        closed.pop(str(row["number"]), None)
        closed[str(row["number"])] = entry_of(ident, row)
    return row


def same_decision(ident: str) -> str:
    """The part of an ident that stays where a stop or a PR changes, so its new number can be tied to the old one."""
    kind, *rest = ident.split("|")
    return "|".join([kind, *rest[:1]]) if kind == "pr" else "|".join([kind, *rest[:2]]) if kind == "run" and rest[1:2] and rest[1].isdecimal() else ident


def reads_as(row: dict[str, Any], one: Found) -> bool:
    """Whether the number of a row was given to the decision as it reads now. The card of a question from the Principal never changes."""
    return "card" in row or row.get("read") == one.read


def renumber(engine: Engine, state: dict[str, Any], one: Found, was: str | None, log: bool) -> dict[str, Any]:
    """Gives a decision its number, and closes the one it had under the ident `was`. It gets no number that its run or PR had before. The row keeps those, as the entry of a closed number goes with the number."""
    old = close(state, was) if was else None
    entries = [(int(number), entry) for number, entry in state.get("closed", {}).items() if entry["ident"].split("|")[1:2] == one.ident.split("|")[1:2]]
    had = {number for last, entry in entries for number in (last, *entry.get("had", []))}
    row = state["rows"][one.ident] = {"number": give_number(state, had), "since": one.since, "read": one.read, "called": one.called}
    if had:
        row["had"] = sorted(had)
    if old:
        row |= {key: old[key] for key in ("choice", "your_key") if was == one.ident and key in old}
        if log:
            changed = [part for part, mark in one.read.items() if mark != old["read"].get(part)] if old.get("read") else []
            engine.store.note("workshop", "asks", "renumbered", was=old["number"], decision=row["number"], item=one.ref, changed=changed or ["stop" if old.get("read") else "not known"])
    return row


def number_read(state: dict[str, Any], one: Found) -> int:
    """The number of this very text, which can be closed by now, or 0 where it never had one."""
    if (row := state["rows"].get(one.ident)) and reads_as(row, one):
        return row["number"]
    closed = reversed(state.get("closed", {}).items())
    return next((int(number) for number, entry in closed if (entry["ident"], entry["read"]) == (one.ident, one.read)), 0)


def give_number(state: dict[str, Any], had: Set[int] = frozenset()) -> int:
    """The next free number of the count, and never one of `had`. A closed one goes out after all the others, the one closed longest ago first. Its entry goes then."""
    closed = state.get("closed", {})
    used = {row["number"] for row in state["rows"].values()} | had
    ring = ((state["next"] - 1 + step) % TOP + 1 for step in range(TOP))
    turn = {number: place for place, number in enumerate(closed, 1)}
    number = min((number for number in ring if number not in used), key=lambda number: turn.get(str(number), 0), default=0) or next(number for number in count(TOP + 1) if number not in used)
    closed.pop(str(number), None)
    state["next"] = number % TOP + 1
    return number


class Seen(NamedTuple):
    """What the board has read already. `wrote` gets the time of STATE where the list writes it."""

    standing: Standing
    runs: list[Run]
    log: list[dict[str, Any]]
    logged: dict[tuple[str, str], list[dict[str, Any]]]
    wrote: list[int]
    saved: Any = None  # the `owners.Saved` of that read


def listing(engine: Engine, cfg: dict[str, Any], seen: Seen | None = None, save: bool = True) -> list[Found]:
    """Every open decision, in the order that unblocks most, each with its number. `seen` is what the board has read already. That can be old, so it takes no number away, and a text that lost its number is read again from the files. Without `save`, it writes nothing and takes no lock."""
    from .. import owners  # here, as that file loads this one
    from . import gate_pick, merge_clash, other_comments  # here, as those files load this one

    with locked_state(engine, seen.wrote if seen else None) if save else nullcontext(mend(read_state(engine.store, STATE))) as state:
        runs = seen.runs if seen else engine.store.all()
        asked = [principal_row(ident, row) for ident, row in state["rows"].items() if "card" in row]
        found = [*gather(engine, cfg, set(state.get("merged", [])), seen), *gate_pick.queue_rows(engine, state, runs, bool(seen)), *asked, *other_comments.rows(engine, runs)]
        merge_clash.mark(engine, found, runs)
        rows = state["rows"]
        alike = {same_decision(ident): ident for ident in rows}
        mine = {one.ident: one.ident if one.ident in rows else alike.get(same_decision(one.ident)) for one in found}
        for one in found:
            one.since = one.since or rows.get(mine[one.ident], {}).get("since") or now()
        count_held(engine, cfg, found, runs)
        found.sort(key=lambda one: (one.order[0], -len(one.holds), one.order[1], one.since))
        # A suggestion keeps its number while off the list, as it can come back: features/other_comments.md
        for ident in [] if seen else [ident for ident in rows if ident not in mine.values() and not ident.startswith(SUGGESTION_ROW)]:
            close(state, ident)
        moved = []
        for place, one in enumerate(found, 1):
            one.place = place
            row = rows.get(one.ident)
            if not (row and reads_as(row, one)):
                if seen and (mine[one.ident] or number_read(state, one)):
                    moved.append(one)
                    continue
                row = renumber(engine, state, one, mine[one.ident], save)
            one.number = row["number"]
            one.choice, one.your_key = row.get("choice", ""), row.get("your_key", "")
    if moved:
        listing(engine, cfg)
        state = mend(read_state(engine.store, STATE))
        for one in moved:
            one.number = number_read(state, one)
    saved = seen.saved if seen and seen.saved else owners.Saved(engine, cfg, owners.principal_live(engine.store), runs, seen.log if seen else None)
    look = linker(engine, runs)
    for one in found:
        one.owner, one.owner_why = owners.owner_of(saved, one)
        title, one.link = look(about_of(one))
        one.about = "" if one.title else title
    return found


def checked(engine: Engine, cfg: dict[str, Any]) -> tuple[list[Found], str]:
    """Each open decision for a count, or what to check where they can't be read. It writes nothing and takes no lock."""
    file = engine.store.state_path(STATE)
    try:
        if file.is_symlink():
            file.stat()  # a broken link reads as no list, and so would count nothing: status.md
        open_question(engine.store)
    except UNREADABLE:
        return [], str(file)
    try:
        return listing(engine, cfg, save=False), ""
    except UNREADABLE:
        return [], "workshop needs-you"


def named_in(holds_up: str) -> set[str]:
    return {ref.rstrip(".:") for ref in NAMED.findall(holds_up)}


def refs_of(holds_up: str) -> list[str]:
    """Each run or PR a `Holds up:` line names, and none from inside a link."""
    return sorted(named_in(LINK.sub("", holds_up)))


def question(store: Store, number: str) -> str:
    """Which open question of no run has this number, from the Principal or on the queue, or nothing. Read with no lock, as in `held_up`."""
    rows = read_state(store, STATE).get("rows")
    return next((ident for ident, row in (rows.items() if isinstance(rows, dict) else ()) if sound_row(row) and ("card" in row or ident.startswith((QUEUE_ROW, SUGGESTION_ROW))) and str(row["number"]) == number), "")


def about(store: Store, number: str) -> list[str]:
    """Each run or PR that the decision with this number is about. Read with no lock, as in `held_up`. A follow-up is about none, as its answer changes no run."""
    ident, row = next(((ident, row) for ident, row in mend(read_state(store, STATE))["rows"].items() if str(row["number"]) == number), ("", {}))
    if "card" in row:
        return refs_of(row["card"]["holds_up"])
    return [] if ident.startswith("follow|") else ident.split("|")[1:2]


def idents(store: Store) -> dict[str, str]:
    """The decision that each number stands for, or stood for where no other has it yet. Read with no lock."""
    state = mend(read_state(store, STATE))
    return {number: entry["ident"] for number, entry in state.get("closed", {}).items()} | {str(row["number"]): ident for ident, row in state["rows"].items()}


def ident_of(store: Store, number: str) -> str:
    return idents(store).get(number, "")


def check_idents(store: Store) -> None:
    """Raises where `idents` can lack a number, as the file or an entry of it can't be read."""
    state = store.read(STATE)
    if not (all(map(sound_row, state.get("rows", {}).values())) and all(sound(entry, CLOSED) for entry in state.get("closed", {}).values())):
        raise ValueError(f"{STATE} has an entry of the wrong shape")


def held_up(store: Store) -> set[str]:
    """The runs that an open question from the Principal names. Read with no lock, so a tick never waits or writes."""
    rows = read_state(store, STATE).get("rows")
    return {ref for row in (rows.values() if isinstance(rows, dict) else ()) if sound_row(row) and "card" in row for ref in named_in(row["card"]["holds_up"])}


def open_question(store: Store) -> bool:
    """Whether a question from `workshop ask` is open. Unlike `held_up`, a file that can't be read raises, as it can't tell there is none."""
    rows = store.read(STATE).get("rows", {})
    if not all(map(sound_row, rows.values())):
        raise ValueError(f"{STATE} has a row of the wrong shape")
    return any("card" in row for row in rows.values())


def principal_row(ident: str, row: dict[str, Any]) -> Found:
    card = row["card"]
    named = refs_of(card["holds_up"])
    return Found(ident, "lead", card["ask"], why_now=card["why_now"], options=[(n, text, "", "") for n, text in card["options"]], picked=card["picked"], why=card["why"], holds_up=card["holds_up"], since=row["since"], order=(False, rank("decide")), holds=named)


def run_title(engine: Engine, run: Run) -> str:
    try:
        return title_in(engine.store.folder(run) / "work-item.md", run.work_item)
    except (OSError, UnicodeError):  # a run can wait before its work item is saved
        return ""


def holding(engine: Engine, strict: bool, runs: list[Run] | None = None) -> list[Found]:
    """Each open gate and question from the Principal, for the holds of a merge in merging.py. It takes no lock and writes nothing, unlike `listing`. With `strict`, a STATE that can't be read raises, as it can't tell there is no question. Without, it counts as empty."""
    store = engine.store
    path = store.state_path(STATE)
    try:
        empty = path.exists() and not path.stat().st_size
        state = {} if empty else store.read(STATE) if strict else read_state(store, STATE)
        rows = state.get("rows", {})
        if strict and not all(map(sound_row, rows.values())):
            raise ValueError("a row has the wrong shape")
    except (OSError, ValueError, AttributeError) as failed:
        raise ToolError(f"{STATE} can't be read, so nothing merges: {failed}") from failed
    asked = [principal_row(ident, {"since": "", **row}) for ident, row in (rows.items() if isinstance(rows, dict) else ()) if sound_row(row) and "card" in row]
    runs = store.all() if runs is None else runs
    gates = [run for run in runs if not run.over and run.stands == "wait" and run.current and run.current["kind"] == "gate" and heading(run) == "Needs you" and not run.for_principal]
    if not gates:
        return asked
    log = by_run(store.history())
    return [*(run_row(engine, run, log.get((run.repo, run.key), []), runs, False, logged=log) for run in gates), *asked]


def waiting_on(runs: list[Run]) -> dict[tuple[str, str], list[str]]:
    """By run, those that wait on it directly, through a file hold or from above it in a stack."""
    found: dict[tuple[str, str], list[str]] = {}
    for run in runs:
        if not run.over:
            for key in filter(None, (run.below, run.waits_on if run.on_hold else "")):
                found.setdefault((run.repo, key), []).append(run.key)
    return found


def behind(runs: list[Run], repo: str, first: str, waits: dict[tuple[str, str], list[str]] | None = None) -> list[str]:
    """The runs that wait on this one, through a file hold or from above it in a stack, however many layers up. `waits` is `waiting_on` the runs, for a caller of many."""
    waits = waiting_on(runs) if waits is None else waits
    seen, queue = {first}, [first]
    while queue:
        for key in waits.get((repo, queue.pop(0)), []):
            if key not in seen:
                seen.add(key)
                queue.append(key)
    return sorted(f"{repo}/{key}" for key in seen - {first})


def held_by(runs: list[Run], after: dict[str, list[str]], work_items: dict[str, str], gone: set[str], starts: list[str], known: tuple[set[str], dict[tuple[str, str], list[str]]] | None = None) -> list[str]:
    """Each work item that can't move until those in `starts` do: features/asks.md. A loop of waits ends, as each name is read once. `known` is what a caller of many has worked out from the runs: the work items started, and `waiting_on`."""
    started, waits = known or started_and_waits(runs, work_items)
    seen: set[str] = set()
    held: set[str] = set()
    queue = list(starts)
    while queue:
        ref = queue.pop()
        work_item = work_items.get(ref, ref)
        if ref in seen or work_item in gone:
            continue
        seen.add(ref)
        held.add(work_item)
        repo, _, key = ref.partition("/")
        queue += [work_item, *behind(runs, repo, key, waits), *(part for part in after.get(work_item, []) if part not in started)]
    return sorted(held)


def started_and_waits(runs: list[Run], work_items: dict[str, str]) -> tuple[set[str], dict[tuple[str, str], list[str]]]:
    return {work_items[name(run)] for run in runs if not run.preparing}, waiting_on(runs)


def ended_prs(store: Store) -> dict[str, str]:
    """Each PR that is over, and whether it `merged` or `closed`, by the files alone."""
    seen = {p["url"]: p["state"] for p in read_state(store, SNAPSHOT).get("prs", {}).get("items", []) if p.get("state") in ("merged", "closed")}
    return seen | dict.fromkeys(read_state(store, MERGED_PRS), "merged")


def gone_prs(store: Store, urls: set[str]) -> set[str]:
    """Each of `urls` that is over, for clashes and the board: features/merge_clash.md, "What you see"."""
    prs = read_state(store, SNAPSHOT).get("prs", {})
    items = prs.get("items", [])
    whole = prs.get("polled_at") and not prs.get("error") and not prs.get("full") and not full(items)
    return urls & set(ended_prs(store)) | (urls - {p["url"] for p in items} if whole else set())


def work_items_of(runs: list[Run]) -> dict[str, str]:
    """The work item each run is about, by the run's name. A run from a PR is about the work item of its delivery."""
    delivered = {run.pr: f"{run.repo}/{run.work_item}" for run in runs if run.pr and not run.on_a_pr}
    return {name(run): delivered.get(run.pr if run.on_a_pr else "", f"{run.repo}/{run.work_item}") for run in runs}


def over_by_runs(runs: list[Run], work_items: dict[str, str], ended: dict[str, str]) -> set[str]:
    """The work items that a run shows as merged or closed."""
    return {work_items[name(run)] for run in runs if not run.preparing and (run.pr in ended or not run.on_a_pr and (run.how in ("merged", "closed") or run.merged_by or run.reason == WORK_ITEM_CLOSED))}


def count_held(engine: Engine, cfg: dict[str, Any], found: list[Found], runs: list[Run]) -> None:
    """Turns where each decision's count starts into the work items it holds up."""
    work_items = work_items_of(runs)
    gone = over_by_runs(runs, work_items, ended_prs(engine.store))
    repos = set(cfg.get("repos", {})) | {run.repo for run in runs}
    after = workstreams.after(engine.store)
    known = started_and_waits(runs, work_items)
    for one in found:
        starts = [ref for ref in one.holds if ref.partition("/")[0] in repos] if one.kind == "lead" else one.holds
        one.holds = held_by(runs, after, work_items, gone, starts, known)


def said_holding(waiting: list[str], what: str) -> str:
    return f"{', '.join(waiting)} {'waits' if len(waiting) == 1 else 'wait'} on this." if waiting else f"Only this {what} waits."


def to_do(row: Row, runs: list[Run], waits: dict[tuple[str, str], list[str]], title: str) -> Found | None:
    """A row that a key or a command clears, and no answer does: a red base, or a PR with no run waiting on you."""
    asked = row.pr and row.pr["move"] == "you" and row.word in TO_DO and not any(heading(run) == "Needs you" for run in row.people)
    if not (row.red or asked):
        return None
    url, number = row.url, number_of(row.url)
    waiting = sorted({ref for run in runs if same_pr(run.pr, url) for ref in behind(runs, run.repo, run.key, waits)})
    starts = [*(name(run) for run in runs if same_pr(run.pr, url) and not run.on_a_pr), *waiting]
    order =(row.group != "Needs you", rank(row.word))
    if row.red:
        way = "Press enter on it on the board to read what lifts it."
        return Found(f"red|{url}|{row.red['commit']}", "red", f"{row.red['branch']} is red since #{number}. Fix it?", ref=url, why_now=[red_advice(row.red)], holds_up=f"Every merge into {row.red['branch']} waits on this.", since=row.since, order=order, holds=starts, repo=row.red["repo"], names=[url], to_do=way, title=title)
    kind, ask, way = TO_DO[row.word]
    way = way.replace("workshop reply", "workshop rerequest" if row.pr["state"] == ASK_AGAIN else "workshop reply").format(url=url)
    return Found(f"todo|{url}|{kind}", kind, ask.format(number=number, title=row.pr["title"]), ref=url, why_now=[next_move(row.pr, None, "") or way], holds_up=said_holding(waiting, "PR"), since=row.since, order=order, holds=starts, repo=row.pr["repo"], names=[url], to_do=way, title=title)


def gather(engine: Engine, cfg: dict[str, Any], merged: set[str], seen: Seen | None = None) -> list[Found]:
    """What waits on you by the files alone. The questions from the Principal are kept apart."""
    if not seen:
        events = engine.store.history()
        seen = Seen(Standing.of(engine.store, engine.reviewable, time.time(), cfg.get("done_hours", DONE_HOURS), saved_tick_merges(engine.store, cfg)), engine.store.all(), events, by_run(events), [])
    standing, runs, log, logged, *_ = seen
    waits = waiting_on(runs)
    in_already, dropped = (read_state(engine.store, file) for file in (MERGED_PRS, DROPPED))
    merging = entries(engine, MERGING)
    prs = {p["url"]: p for p in read_state(engine.store, SNAPSHOT).get("prs", {}).get("items", [])}
    on_board = {row.url for row in standing.rows if row.group in ("Needs you", "Snoozed")}
    over = {run.pr for run in runs if run.merged_by}  # a merged PR soon leaves the snapshot
    left = {url: why for url in {*prs, *on_board} if url not in dropped and prs.get(url, {}).get("move") != "done" and (why := standing.tick_merges.left(url)) and not any(same_pr(one, url) for one in over)}
    found: list[Found] = []
    covered: set[str] = set()  # PRs a run's row stands for, unless your go on one was dropped
    shown: set[str] = set()  # PRs a run's row names, so they get no row of their own
    for row in standing.rows:
        if row.group not in LISTED:
            continue
        if one := to_do(row, runs, waits, prs.get(row.url, {}).get("title", "")):
            found.append(one)
            shown.add(row.url)  # one decision for each PR: features/asks.md
            if row.url in dropped:
                one.dropped = [f"Your go on #{number_of(row.url)} was dropped: {dropped[row.url]['why']}"]
                one.why_now += one.dropped
        for run in row.people:
            if heading(run) != "Needs you":
                continue
            if run.stands == "finished" and not run.on_a_pr and KEY_HELD in next((dropped[url]["why"] if url in dropped else left[url] for url in (*dropped, *left) if same_pr(run.pr, url)), ""):
                continue  # the merge of its PR is what waits, so the row for that stands for it
            covered.add(run.pr)
            folder = engine.store.files(run)
            if (folder / MERGES).exists() and (urls := listed(folder, runs)) and any(merging.get(url, {}).get("run") == name(run) for url in urls):
                continue  # your go is given, and one of them still waits for checks
            aside = row.group != "Needs you" if run is row.run else row.group not in ("Needs you", "Snoozed") or standing.dozes(name(run), name(run), change_of(run), run)
            one = run_row(engine, run, logged.get((run.repo, run.key), []), runs, aside, waits, logged)
            names = set(listed(folder, runs)) if any(command == "merge-listed" for card in one.cards for _, command, _ in card.options) else set()
            names |= {run.pr} if one.kind == "draft" else set()
            one.dropped = [f"Your go on #{url.rsplit('/', 1)[-1]} was dropped: {dropped[url]['why']}" for url in sorted(dropped) if any(same_pr(link, url) for link in names)]
            one.why_now += one.dropped
            one.names = sorted(names)
            shown |= names
            found.append(one)
    ready = {url for url, pr in prs.items() if pr["mine"] and pr["move"] != "done" and YOUR_MOVE.get(pr["state"]) == "merge"}
    for url in sorted(ready | set(dropped) | set(left)):
        pr = prs.get(url, {})
        working = any(same_pr(run.pr, url) and run.stands == "working" for run in runs)
        if any(same_pr(link, url) for link in shown) or (url not in dropped and any(same_pr(link, url) for link in covered)) or (url in merging and url not in left) or url in merged or (url not in dropped and (working or url in in_already)):
            continue
        waiting = sorted({ref for run in runs if same_pr(run.pr, url) for ref in behind(runs, run.repo, run.key, waits)})
        starts = [*(name(run) for run in runs if same_pr(run.pr, url) and not run.on_a_pr), *waiting]
        number = url.rsplit("/", 1)[-1]
        repo, head = pr.get("repo") or url.split("/pull/")[0].rsplit("/", 1)[-1], pr.get("head", "")
        made = next((run.repo for run in runs if same_pr(run.pr, url) and not run.on_a_pr), "") or configured(cfg, url, repo)
        barred = "" if url in left or url in dropped else second_check.bars(engine, cfg, made, url, head, runs, log)
        why = dropped[url]["why"] if url in dropped else left.get(url) or (f"Workshop holds it: {barred}." if barred else "It's ready to merge.")
        ask = f"Your go on #{number} was dropped. Merge it?" if url in dropped else f"Workshop won't merge #{number}. Merge it?" if url in left else f"Merge #{number}, {pr['title']}?"
        snoozed = any(row.key == url and row.group not in ("Needs you", "With people") for row in standing.rows)
        ident = f"pr|{url}|dropped|{pr.get('head', '')}|{why}" if url in dropped else f"pr|{url}|left|{pr.get('head', '')}|{why}" if url in left else f"pr|{url}|merge|{pr.get('head', '')}"
        advised = bool(head) and not (barred or url in left or url in dropped)
        options = [(1, "Merge it", "merge", head)] if head else []
        found.append(Found(ident, "merge", ask, ref=url, why_now=[why], options=options, picked=1 if advised else None, why=why if advised else "", holds_up=said_holding(waiting, "PR"), since=pr.get("since") or pr.get("updated", ""), order=(snoozed, rank("merge")), holds=starts, repo=repo, key="merge", url=url, head=head, names=[url], title=pr.get("title", "")))
    return found


def drafted(store: Store) -> list[Found]:
    """Each follow-up work item you can still file or skip. The list of open decisions leaves these out."""
    follow_ups = followups.follow_ups_of(read_state(store, followups.STATE))
    unsettled = [d for d in (follow_ups if isinstance(follow_ups, list) else []) if sound(d, FOLLOW_UP) and d["state"] in ("waiting", "refused")]
    return [Found(f"follow|{d['number']}", "draft", f"{FOLLOW_ASK}{d['title']}?", repo=d["repo"], key=d["key"], number=d["number"]) for d in unsettled]


def configured(cfg: dict[str, Any], url: str, repo: str) -> str:
    """The name the config gives the repo of a PR, which can differ from repo, its name on GitHub."""
    try:
        return repo_of(cfg, url)[0]
    except KeyError:
        return repo


def run_row(engine: Engine, run: Run, events: list[dict[str, Any]], runs: list[Run], snoozed: bool, waits: dict[tuple[str, str], list[str]] | None = None, logged: dict[tuple[str, str], list[dict[str, Any]]] | None = None) -> Found:
    """`events` can be those of this run alone, where `logged` has each run's."""
    mine = [e for e in events if e["repo"] == run.repo and e["key"] == run.key]
    stopped = [e for e in mine if e.get("held_as") in ("stop", "wait")]
    step = run.current["id"] if run.current else ""
    waiting = behind(runs, run.repo, run.key, waits)
    one = Found(stops.ident(run, mine), "", "", ref=name(run), holds_up=said_holding(waiting, "run"), order=(snoozed, rank(doing(run), run)), holds=[name(run)], repo=run.repo, key=run.key, run=run, since=moved_at(mine).get((run.repo, run.key), ""), title=run_title(engine, run))
    if run.your_turn:
        one.kind, one.ask = "talk", f"{run.key} waits for you to talk at {step}."
        one.why_now = [engine.next_action(run)]
    elif run.stands not in ("stop", "wait"):
        one.kind = "draft"
        one.ask = f"{DRAFT_ASK}{run.pr}" if engine.reviewable(run) else f"{run.key}{POST_ASK}{run.pr}"
        one.why_now = [engine.next_action(run)]
    else:
        gate = run.stands == "wait" and bool(run.current) and run.current["kind"] == "gate"
        one.kind = "gate" if gate else "stop"
        one.risk = began_at(run, by_run(events) if logged is None else logged, runs) if at_gate(run) else ""
        one.since = stopped[-1]["at"] if stopped else one.since
        try:
            fill(one, cards(engine, run))
        except UNREADABLE as failed:  # the run is still stopped, so it stays on the list
            one.ask, one.why_now = (run.reason or f"{run.key} stopped at {step}.").splitlines()[0], [f"Its card can't be read: {failed}"]
    return one


def began_at(run: Run, logged: dict[tuple[str, str], list[dict[str, Any]]], runs: list[Run]) -> str:
    """The highest risk its work item was given at prepare or began with, by the files alone. A fix has that of the run that opened the PR."""
    ours = [one for one in runs if same_pr(one.pr, run.pr) and not one.on_a_pr] if run.on_a_pr else [run]
    given = {(e["type"], e["repo"], e["key"]): e.get("risk") for one in ours for key in (one.key, f"prep-{one.work_item}") for e in logged.get((one.repo, key), []) if e["type"] in ("profiled", "rated")}
    return max({risk for one in ours for risk in (one.cell.partition("-")[2], one.risk, given.get(("profiled", one.repo, one.key)), given.get(("rated", one.repo, f"prep-{one.work_item}")))} & {*RISKS}, key=RISKS.index, default="")


def reasons(card: Ask) -> list[str]:
    return [line.removeprefix("Why now: ") for line in card.context if not line.startswith("Recommendation: ") and line not in card.background]


def choices_of(card: Ask) -> list[tuple[int, str, str, str]]:
    """The rows a card has that one command sends, by the card's own numbers."""
    return [(n, unmarked(label, words), command, words) for n, (label, command, words) in zip(numbered(card), card.options) if command not in (TALK, SEND_BACK, DROP_IT, APPLY_EDIT)]


def unmarked(label: str, words: str) -> str:
    """An agent's option without the board's mark, as the list gives the pick on its own. What a pick at a gate does stays."""
    return label.removesuffix(RECOMMENDED) if label == words + RECOMMENDED or bare(label) == words else label


def why_of(card: Ask) -> str:
    return next((line.removeprefix("Recommendation: ") for line in card.context if line.startswith("Recommendation: ")), "")


def fill(one: Found, asked: list[Ask]) -> None:
    one.cards = asked
    one.background = list(dict.fromkeys(line for card in asked for line in card.background))
    if len(asked) == 1:
        card = asked[0]
        one.ask, one.why_now, one.options = card.question, reasons(card), choices_of(card)
        one.picked = numbered(card)[0] if card.recommended and one.options else None
        one.why = why_of(card)
        return
    one.ask = "; ".join(card.question for card in asked)
    one.why = " ".join(f"{card.question} {numbered(card)[0]}. {unmarked(card.options[0][0], card.options[0][2])} {why_of(card)}" for card in asked if card.recommended)
    for card in asked:
        one.why_now += [card.question, *reasons(card), *(f"{n}. {text}" for n, text, _, _ in choices_of(card))]


def advice_of(one: Found, at: float) -> list[str]:
    """What comes after the short text: how old it is at the time `at`, and any choice that waits for your key."""
    chose = [f"You chose {one.choice}. Press {one.your_key}."] if one.your_key else []
    return [f"Age: {ago(at - stamp(one.since))}", *chose]


def text_of(one: Found, said: str = "") -> str:
    """A decision in lines. `said` is the text printed already, so a link goes out once."""
    lines = []
    for n, part in enumerate(one.shorts):
        lines += [f"  {one.number}. {part.ask}" if n == 0 else f"     {part.ask}"]
        lines += [f"     {line}" for line in (one.label(part.place) if n else one.titled(part.place), *part.below(), *(f"{number}. {text}" for number, text in part.rows()), *part.advice())]
    lines += [f"     {line}" for line in advice_of(one, time.time())]
    under = [line for line in (cut(one.about), one.link if unsaid(one.link, "\n".join([said, *lines])) else "") if line]
    lines[2:2] = [f"     {line}" for line in under]  # under the line that names the decision
    return "\n".join(lines)


def record(engine: Engine, one: Found, choice: str, via: str) -> None:
    channel = "card" if via == "board" else "chat" if "CLAUDECODE" in engine.environ else "terminal"
    picked = next((n for n, text, *_ in one.options if text == choice), None) if one.kind == "lead" else None
    engine.store.note(one.repo, one.key, "decided", decision=one.number, ask=one.ask, choice=choice, via=channel, **({"place": one.place} if one.place else {}), **({"runs": refs_of(one.holds_up)} if one.kind == "lead" else {}), **({"option": picked} if picked is not None else {}))


@contextmanager
def unlogged_on_failure() -> Iterator[None]:
    """The record never stops an answer, as `drop` is how you clear a run with a broken file."""
    try:
        yield
    except UNREADABLE as failed:
        print(f"workshop: this answer isn't logged: {failed}", file=sys.stderr)


def went_in(engine: Engine, urls: list[str]) -> None:
    """A merge command that passed takes its PR off the list at once, unless it waits for checks or its go was dropped."""
    waiting = read_state(engine.store, MERGING) | read_state(engine.store, DROPPED)
    with locked_state(engine) as state:
        state["merged"] = sorted({*state.get("merged", []), *(url for url in urls if url not in waiting)})


def watch(engine: Engine, cfg: dict[str, Any], store: Store, argv: list[str], via: str) -> Callable[[int], None] | None:
    """For a command that answers without `decide`: what to call with its exit code, which logs each decision it answered."""
    command, words = argv[0], argv[1:]
    runs = store.all()
    if command in RUN_ANSWERS:
        targets = {f"run|{name(run)}|" for run in runs if words[0] in (run.key, name(run))}
        choice = APPLY if command == APPLY_EDIT else " ".join(words[1:] if command == "answer" else [command, *words[1:]])
    elif command == "merge":
        known = {p["url"] for p in read_state(store, SNAPSHOT).get("prs", {}).get("items", [])} | set(read_state(store, DROPPED)) | {run.pr for run in runs}
        targets = {f"pr|{word.rstrip('/')}|" for word in words if word.rstrip("/") in known}
        choice = command
    elif command == "follow-ups":
        targets = {f"follow|{number}" for number in words[1:]}
        choice = words[0] if words else ""
    else:
        folder = here() if runs else ""
        targets = {f"run|{name(run)}|draft|" for run in runs if run.worktree == folder}
        choice = command
    if not targets:
        return None

    def open_now() -> dict[str, Found]:
        found = drafted(store) if command == "follow-ups" else listing(engine, cfg)
        return {one.ident: one for one in found if any(one.ident == t or t.endswith("|") and one.ident.startswith(t) for t in targets)}

    before: dict[str, Found] = {}
    with unlogged_on_failure():
        before = open_now()
    merged_before = read_state(store, MERGED_PRS)

    def after(code: int) -> None:
        with unlogged_on_failure():
            if command == "merge" and code == 0:
                went_in(engine, [one.url for one in before.values()])
            left = open_now() if before else {}
            for ident, one in before.items():
                # A merge that fails also forgets a dropped go, and a yes to a changed diff makes a new stop, so only a go that took counts.
                took = not one.url and command != APPLY_EDIT or code == 0 or one.url in read_state(store, MERGING) or read_state(store, MERGED_PRS).get(one.url) != merged_before.get(one.url)
                if ident not in left and took:
                    record(engine, one, choice, via)

    return after


def refuse(one: Found, why: str) -> ToolError:
    listed = "".join(f"\n  {n}. {text}" for part in one.shorts[:1] for n, text in part.options)
    return ToolError(f"{why}{listed}")


def option(one: Found, choice: str) -> tuple[int, str, str, str] | None:
    """The option a choice names, or None for your own words."""
    if choice == "yes":
        if one.picked is None:
            raise refuse(one, f"Decision {one.number} has no recommendation, so name an option.")
        choice = str(one.picked)
    if not choice.isdecimal():
        return None
    if found := next((o for o in one.options if o[0] == int(choice)), None):
        return found
    raise refuse(one, f"Decision {one.number} has no option {choice}.")


def plain(words: str) -> str:
    """As a label is matched: any case and spacing, with no end mark and no `(recommended)`."""
    return " ".join(words.casefold().replace("\u2019", "'").split()).replace(RECOMMENDED, "").rstrip(".!? ")


def own(label: str, words: str) -> str:
    """A label less what workshop put after it, as `plain` reads it: the words of an agent's option, or a row of workshop with no gain and cost."""
    read, mine = plain(label), plain(words)
    if mine and (read.startswith(mine) or mine.startswith(read)):
        return mine
    name, _, gain = label.rpartition(": ")
    return plain(name) if gain in GAINS else read


def fitting(rows: Iterable[tuple[Any, ...]], said: str) -> list[tuple[Any, ...]]:
    """The rows of a label, a command and words whose whole label or own words were typed: letter for letter, or where none was, in any case and with any end mark. The text of a row that sends nothing counts as its words. Where every fit is a yes, the one with exactly the typed words as its own goes first."""
    typed, read = said.split(), plain(said)
    rows = [row if any(row[1:3]) else (row[0], "", row[0], *row[3:]) for row in rows]
    exact = [row for row in rows if typed in (row[0].split(), row[0].removesuffix(RECOMMENDED * (row[0] != row[2])).split(), row[2].split())]
    loose = [row for row in rows if read in (plain(row[0]), own(row[0], row[2])) or said.casefold().split() == row[2].casefold().split()]
    found = (exact or loose) if read else []
    if {row[1] for row in found} == {"approve"}:
        found = [row for row in found if row[2].split() == typed] or found
    return found


def matched(rows: Iterable[tuple[Any, ...]], said: str) -> tuple[Any, ...] | None:
    """The row that was typed, or None where the words fit none, or fit two that differ in what they send: docs/reference/commands.md, How typed words pick an option."""
    found = fitting(rows, said)
    return found[0] if len({row[1:3] for row in found}) == 1 else None


def as_shown(one: Found, rows: list[tuple[Any, ...]]) -> list[tuple[Any, ...]]:
    """The same rows by the line each is shown as, for where the words fit no label."""
    texts = {number: text for part in one.shorts[:1] for number, text in part.options}
    return [(texts.get(row[-1], row[0]), *row[1:]) for row in rows]


def no_yes(one: Found) -> ToolError:
    return ToolError(f"`decide` can't apply a diff. Press {ANSWER_KEY} on {one.ref} on the board, or run `workshop {APPLY_EDIT} {one.ref}` in your own terminal.")


def spelled(one: Found, choice: str) -> str:
    """The choice, as a number where it spells out an option. Refuses what would send back a gate or retry a run by mistake."""
    if choice in ("yes", "talk") or choice.isdecimal():
        return choice
    rows = [(*row, n) for card in one.cards for n, row in zip(numbered(card), card.options)] or [(*row, n) for n, *row in one.options]
    hit = matched(rows, choice) if fitting(rows, choice) else matched(as_shown(one, rows), choice)
    if hit and len(one.cards) < 2:
        _, command, _, number = hit
        if command == TALK:
            return "talk"
        if command == APPLY_EDIT:
            raise no_yes(one)
        if command in (DROP_IT, SEND_BACK):
            run_it = f"workshop drop {one.ref}" if command == DROP_IT else f"workshop send-to {one.ref} <step>"
            raise ToolError(f"`decide` can't send that. Run `{run_it}`.")
        return str(number)
    typed = [word for word in re.findall(r"\w+", choice.casefold()) if not word.isdecimal()]
    first = next((word for word in typed if word != "i"), "")
    agrees = fitting(rows, choice) or plain(choice) in YES_PHRASES or first in CLEAR_YES or all(word in YES_WORDS for word in typed)
    if one.run and one.run.edit_digest and (agrees or first == APPLY):
        raise no_yes(one)
    if one.cards and one.run and at_gate(one.run) and agrees:
        how = f"Say `yes`, the number of an option or your change, the change first. To accept it as it is, run `workshop approve {one.ref}`."
        raise refuse(one, f"That would reject decision {one.number}. {how}")
    return choice


def hold(engine: Engine, one: Found, choice: str, key: str) -> None:
    """A choice that waits for your own key stays on the row."""
    with locked_state(engine) as state:
        if row := state["rows"].get(one.ident):
            row |= {"choice": choice, "your_key": key}


def same_text(was: dict[str, Any], one: Found) -> bool:
    """Whether a number that had the entry `was` stood for this decision as it reads now. A question from the Principal has no marks, as it never changes."""
    return (was["ident"], was["read"]) == (one.ident, {} if one.kind == "lead" else one.read)


def gone(number: int | str, was: dict[str, Any] | None = None, found: Iterable[Found] = ()) -> ToolError:
    """Why a number answers nothing. With its entry and the list, it says what the number stood for, its new number and which decision has the old one."""
    holder = next((one for one in found if str(one.number) == str(number)), None)
    given = f" The number {number} went to another decision: {holder.called}." if holder else ""
    if was and (one := next((one for one in found if one is not holder and same_decision(one.ident) == same_decision(was["ident"])), None)):
        why = "it changed" if was["read"] else "an older version of workshop saved it without what it read"
        return ToolError(f"Decision {number} is gone, as {why}. It is decision {one.number} now: {one.called}. Read it again before you answer.{given}")
    stood = f" It stood for {was['called']}." if was and was["called"] else ""
    return ToolError(f"Decision {number} is gone.{stood} `workshop needs-you` lists what waits now.{given}")


def by_number(engine: Engine, cfg: dict[str, Any]) -> Callable[[str], Found]:
    """Finds an open decision by a number the person typed. Raises where it isn't the text they can have read. The numbers are read before the list, as the list can give one out."""
    try:
        before = engine.store.read(STATE)
        if not all(map(sound_row, before.get("rows", {}).values())):
            raise ValueError("a row has the wrong shape")
        opened = {str(row["number"]) for row in mend(before)["rows"].values()}
        found = listing(engine, cfg)
    except UNREADABLE as failed:
        raise ToolError(f"the list of decisions can't be read: {failed}") from failed

    def find(number: str) -> Found:
        one = next((one for one in found if str(one.number) == number), None)
        was = stood_for(before, number)
        if one and was and number in opened and same_text(was, one):
            return one
        if was and not (one and same_text(was, one)):
            raise gone(number, was, found)
        if one:
            raise ToolError(f"{number} names no open decision that the person can have read, as its number was given out just now. It is {one.called}")
        raise ToolError(f"{number} names no open decision. `workshop needs-you` lists what waits now. A work item or a PR takes a `#`, such as `#{number}`")

    return find


def decide(engine: Engine, cfg: dict[str, Any], number: str, choice: str) -> int:
    if engine.expected is None:  # else the caller says which decision it means
        try:
            check_idents(engine.store)
        except UNREADABLE as failed:
            raise ToolError(f"the list of decisions can't be read, so {number} can stand for another one by now: {failed}. `workshop needs-you` gives each its number again") from failed
    was = stood_for(mend(read_state(engine.store, STATE)), number)  # before the list, as the list can give the number to another
    found = listing(engine, cfg)
    one = next((one for one in found if str(one.number) == number), None)
    if one is None:
        from . import other_comments  # here, as that file loads this one

        other_comments.refuse_ended(engine, question(engine.store, number))
    known = bool(one and was and same_text(was, one))
    if one is None or was and not known or engine.expected not in (None, one.ident):  # its number can go to another question
        raise gone(number, None if known else was, found)
    engine.deciding = True  # what this sends is what the person said
    try:
        return decide_one(engine, cfg, number, one, choice.strip())
    except ToolError as failed:
        from . import question_guard  # here, as that file loads this one

        if one.run and question_guard.needs_click(engine, one.run):
            raise ToolError(f"{failed}\n{question_guard.to_the_box(one.ref)}") from failed
        raise


def decide_one(engine: Engine, cfg: dict[str, Any], number: str, one: Found, choice: str) -> int:
    choice = choice.lower() if choice.lower() in ("yes", "talk") else choice
    choice = "talk" if plain(choice) in (plain(TALK_ROW), "talk it through") else choice
    if not choice:
        raise ToolError("Say `yes`, the number of an option, `talk` or your own words.")
    if one.kind == "lead":
        return decide_principal(engine, one, choice)
    if one.kind == "queue":
        return decide_queue(engine, cfg, one, choice)
    if one.kind == "suggestion":
        from . import other_comments  # here, as that file loads this one

        return other_comments.decide(engine, cfg, one, choice)
    if one.to_do:
        raise ToolError(f"No answer clears decision {number}, so nothing was sent. {one.to_do}")
    if one.run and (one.kind == "talk" or one.kind == "draft" and choice == "talk"):
        if choice not in ("talk", "yes"):
            raise ToolError(f"{one.run.key} waits for you to talk, so say `talk` and answer in its pane.")
        engine.tools.focus(one.run.pane)
        return 0
    if one.kind == "draft" and one.run:
        hold(engine, one, choice, YOUR_REVIEW_KEY)
        print(f"{one.ask}\nPress {YOUR_REVIEW_KEY} in its workspace to finish it.")
        return 0
    if choice == "talk":
        if not one.run or one.kind == "draft":
            raise ToolError(f"Decision {number} has no run to open a talk for.")
        return engine.dispatch("talk", one.ref)
    if one.kind == "merge" and not one.head:
        raise ToolError(f"The list has no commit to merge for {one.url}. Check the PR, then run `workshop merge {one.url} <commit>` with the commit you checked.")
    choice = spelled(one, choice)
    if choice == "talk":  # the card's own row, spelled out
        return engine.dispatch("talk", one.ref)
    if one.run and at_gate(one.run) and one.cards and one.cards[0].command.startswith("send-to") and choice != "yes" and not choice.isdecimal():
        command, words = stops.meant(engine, one.run, choice)
        if command == "approve":  # `Waiting on data` or `places:`, which are no option of the card
            return send(engine, cfg, one, command, words, choice)
    if len(one.cards) > 1:
        return send_series(engine, cfg, one, choice)
    found = option(one, choice)
    if found is None:
        if not one.cards or not one.cards[0].command:
            told, but = stops.lead(engine, one.run, "run") if one.run else ("Run", ())
            ways = " or ".join(dict.fromkeys([*([stops.ways(engine, one.run, but=but)] if one.run and one.kind != "gate" else []), f"`workshop drop {one.ref}`"]))  # a gate can't be settled unread
            unread = f"Decision {number} takes no answer. {told} {ways}." if one.cards else f"Decision {number}'s card can't be read. {told} {ways}."
            raise refuse(one, unread if one.run and not one.options else f"Decision {number} takes one of its options.")
        return send(engine, cfg, one, one.cards[0].command, choice, choice)
    _, text, command, words = found
    if one.kind == "merge":
        return send_merge(engine, cfg, one, text)
    return send(engine, cfg, one, command, words, words if bare(text) == words else text)


def send_series(engine: Engine, cfg: dict[str, Any], one: Found, choice: str) -> int:
    """Several questions take one answer, as the engine takes one for each stop."""
    asked = "".join(f"\n  {card.question}" for card in one.cards)
    if choice.isdecimal():
        raise ToolError(f"Decision {one.number} asks several questions, so answer them in words:{asked}")
    command = one.cards[0].command
    if choice != "yes":
        return send(engine, cfg, one, command, choice, choice)
    if not all(card.recommended for card in one.cards):
        raise ToolError(f"Not every question in decision {one.number} has a recommendation, so answer in words:{asked}")
    command = next((card.options[0][1] for card in one.cards if card.options[0][1].startswith("send-to ")), command)  # one fix takes them all to the build
    command, words = joined(command, [(card.asked, *card.options[0][1:]) for card in one.cards])
    return send(engine, cfg, one, command, words, words)


def send(engine: Engine, cfg: dict[str, Any], one: Found, command: str, words: str, choice: str) -> int:
    """As the board sends a row of the card."""
    if command == "merge-listed" and one.run and not engine.person:
        for url in listed_prs(engine.store.files(one.run), engine.store.all()):
            if why := merge_refusal(engine, cfg, repo_of(cfg, url)[0], url):
                hold(engine, one, choice, ANSWER_KEY)
                print(f"Only you can merge these: {why}. Press {ANSWER_KEY} on {one.ref} on the board.")
                return 0
    return send_and_record(engine, cfg, one, choice, *spell(command, one.ref, words))


def send_merge(engine: Engine, cfg: dict[str, Any], one: Found, choice: str) -> int:
    if not engine.person and (why := merge_refusal(engine, cfg, repo_of(cfg, one.url)[0], one.url) or principal_hold(engine, cfg, one.url)):
        hold(engine, one, choice, MERGE_KEY)
        print(f"Only you can merge this: {why}. Press {MERGE_KEY} on it on the board.")
        return 0
    notice = read_state(engine.store, DROPPED).get(one.url)
    code = send_and_record(engine, cfg, one, choice, "merge", one.url, one.head)
    if code and notice:  # a merge forgets the notice before it can fail
        engine.store.write(DROPPED, read_state(engine.store, DROPPED) | {one.url: notice})
    return code


def send_and_record(engine: Engine, cfg: dict[str, Any], one: Found, choice: str, *args: str) -> int:
    def still_asked() -> None:
        if all(left.ident != one.ident for left in listing(engine, cfg)):
            raise gone(one.number)

    if code := engine.dispatch(*filter(None, args), still=still_asked):
        return code
    if one.url:
        went_in(engine, [one.url])
    if all(left.ident != one.ident for left in listing(engine, cfg)):
        record(engine, one, choice, engine.via)
    return 0


def decide_principal(engine: Engine, one: Found, choice: str) -> int:
    if choice == "talk":
        print(f"Decision {one.number} stays open while you talk it through.")
        return 0
    found = option(one, "yes" if plain(choice) == "yes" else spelled(one, choice))
    said = found[1] if found else choice
    with locked_state(engine) as state:
        if not close(state, one.ident):
            raise gone(one.number)
        record(engine, one, said, engine.via)
    print(f"{one.ask}\n{said}")
    return 0


def decide_queue(engine: Engine, cfg: dict[str, Any], one: Found, choice: str) -> int:
    """A yes is `workshop queue`, under its rules. A no leaves the work item where it is."""
    from . import gate_pick  # here, as that file loads this one

    found = option(one, {"yes": "1", "no": "2"}.get(plain(choice)) or spelled(one, choice))
    if found is None:
        raise refuse(one, f"Decision {one.number} takes `yes`, `no` or one of its options.")
    if found[2]:
        return send_and_record(engine, cfg, one, found[1], found[2], one.ref)
    if not gate_pick.close_queue(engine, one.ref):
        raise gone(one.number)
    record(engine, one, found[1], engine.via)
    print(f"{one.ask}\n{found[1]}")
    return 0


def add(engine: Engine, file: str, warned: list[str] | None = None) -> str:
    try:
        text = Path(file).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as failed:
        raise ToolError(f"Can't read {file}: {failed}") from failed
    _, found, problems = parse(text)
    holds = HOLDS.search(text)
    problems += [] if holds else ["`Holds up:` is missing. Say what waits on this."]
    problems += ["Write one card to a file."] if len(found) > 1 else []
    if problems:
        raise ToolError("\n".join(["Nothing added.", *problems]))
    card = found[0]
    held = {"ask": card.ask, "why_now": list(card.why_now), "options": [list(o) for o in card.options], "picked": card.picked(), "why": card.reason(), "holds_up": holds[1].strip()}
    with locked_state(engine) as state:
        number = give_number(state)
        state["rows"][f"lead|{number}|{now()}"] = {"number": number, "since": now(), "card": held}
        named = refs_of(held["holds_up"])
        engine.store.note("workshop", "asks", "asked", decision=number, runs=named)
    if warned is not None:
        known = {name(run) for run in engine.store.all()}
        warned += [f"No run `{ref}`, so nothing holds it." for ref in named if ref not in known] if named else ["Its `Holds up:` line holds no run."]
    return f"Added decision {number}."


def drop(engine: Engine, number: str) -> str:
    with locked_state(engine) as state:
        ident = next((ident for ident, row in state["rows"].items() if "card" in row and str(row["number"]) == number), None)
        if ident is None:
            raise ToolError(f"Decision {number} isn't a question from the Principal.")
        close(state, ident)
    return f"Dropped decision {number}."


def decide_command(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> int:
    answer = partial(decide, engine, cfg, argv[1], " ".join(argv[2:]))
    if not question(engine.store, argv[1]).startswith(SUGGESTION_ROW):
        return answer()
    locked(answer)  # a yes writes the run, which no tick may do at once
    return 0


def ask_command(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> None:
    if argv[1] == "drop" and len(argv) < 3:
        raise ToolError("Say `workshop ask drop <number>`.")
    warned: list[str] = []
    print(drop(engine, argv[2]) if argv[1] == "drop" else add(engine, argv[1], warned))
    for said in warned:
        print(f"workshop: {said} Name each run as `<repo>/<key>`.", file=sys.stderr)


COMMANDS = {
    "decide": Command("decide <number> <choice>", 2, decide_command, does="What it does: Answers a decision on the list as the person. It sends the command of the option, such as `approve`, `send-to`, `retry`, `merge` or `queue`. `yes` takes the recommended one. Words that fit no option can be sent too, as your own answer or change. `File it` on a follow-up makes a new work item. `talk` opens a talk on a stopped run. On a question of the Principal it opens nothing, and the question stays open.\nNext: Where that command sends the run. Read `--help` of that command first.\nUndo: As for that command. A merge can't be undone."),
    "ask": Command("ask <file> | ask drop <number>", 1, ask_command, does="What it does: Puts a question of the Principal on the list of decisions. A stopped run that its `Holds up:` line names is held while the question is open. The tick then doesn't look at, retry or resume it. It also starts no fix of a conflict with the PR below. A finished run isn't held. Such a fix can start there and push. `ask drop` takes a question off.\nNext: The person answers on the board or in the chat. The next tick then looks at a held run again.\nUndo: `workshop ask drop <number>` takes the question off. For a dropped one, ask again."),
}
EVENTS = {
    "renumbered": Event(
        "2026-12-29",
        "A decision on `workshop needs-you` changed, so its old number closed and it got a new one.",
        {"was": Field("the number it had", mark=NUMBER), "decision": Field("its number from here on", mark=NUMBER), "item": Field("its `<repo>/<key>` or the link of its PR"), "changed": Field("what changed: `question`, `reasons`, `background`, `options`, `title` or `commit`. It is `stop` where the same words came with a new step or reason, and `not known` where an older version saved the number")},
    ),
    "asked": Event(
        "2026-12-28",
        "The Principal or a Lead put a question on `workshop needs-you`.",
        {"decision": Field("its number on the list", mark=NUMBER), "runs": Field("each run or PR its `Holds up:` line names")},
    ),
    "decided": Event(
        "2026-12-22",
        "You answered a decision on `workshop needs-you`. Or a follow-up was filed or skipped.",
        {"decision": Field("its number on the list, or that of a follow-up work item", mark=NUMBER), "ask": Field("what was asked"), "choice": Field("the option's words, your own words, or the command you ran"), "via": Field("`card` from the board, `chat` from a Claude session, else `terminal`", mark=NAME)},
        {"place": Field("where it stood on the list as it was answered, from 1. A follow-up work item has none", "2026-12-24", mark=NUMBER), "runs": Field("each run or PR the `Holds up:` line names, on a question from the Principal or a Lead", "2026-12-28"), "option": Field("the number of the option picked on such a question. Your own words have none", "2026-12-28", mark=NUMBER)},
    )
}

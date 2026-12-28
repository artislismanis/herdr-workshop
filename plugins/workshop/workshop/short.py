"""The one short text of a decision. The question box, the board and `workshop needs-you` all draw from it: features/question_first.md."""

import re
from collections.abc import Iterable
from functools import partial
from typing import NamedTuple

from .card import RECOMMENDED
from .engine_planning import WRITES
from .gate_background import shown, tidy
from .stopcards import AGREES, ANSWERS, APPLY_EDIT, DROP_IT, OPERATOR, SEND_BACK, TALK, Ask, advised, heads_in, numbered, unweighed

LIMIT = 60  # words from the question to the options, with no count of the release steps
ABOUT = 3  # the number, the name and the reference, which the board and the list have there too
UNPICKED = 20  # the most words of a recommendation that names no option, which a box has before its options
ASKED = 20  # the words a question always has. Past that it gives way, as its title can be from anyone: features/question_first.md
HOLDS, NOTE = 15, 19  # the most words of what waits on a decision, and of a line that says a step can't be read
FACT = 12  # the most words of a fact of a queue question where all of them don't fit, so no long one takes the place of the next
FEWEST = 4  # a background line with less room than this is left out whole
WAIT = " wait on this."
PLACE = re.compile(r"(\d+ of \d+): ")
STEP = "Release step "
INTO = "Into: "  # the file a yes to a standing decision changes
LABELLED = re.compile(r"[A-Z][a-z]+(?: [a-z]+){0,3}: ")
NO_MERGE = "Merging the listed PRs is left out, as a click here merges nothing."  # a box says it before its options
QUEUE_WHY = "No build starts until you queue it."
BOARD_ONLY = (TALK, SEND_BACK, DROP_IT, APPLY_EDIT)  # what the card on the board opens, and `decide` can't send


class Short(NamedTuple):
    ask: str
    place: str = ""  # such as `2 of 3`, which the question never says
    why: tuple[str, ...] = ()  # the first says why it matters, and the rest what changed since, such as a go that was dropped
    holds: str = ""
    background: tuple[str, ...] = ()
    steps: tuple[str, ...] = ()  # each release step in full, after the risk, the file a yes changes and any line on why a step can't be read. None of these gives way to other text
    options: tuple[tuple[int, str], ...] = ()
    picked: int | None = None  # only with a reason
    reason: str = ""  # blank where `why` has it already
    after: tuple[str, ...] = ()
    whole: tuple[str, ...] = ()  # each line in full, where the short text cut or left out one
    room: int = LIMIT  # the words left for the text itself
    long_ask: str = ""  # the whole question, where an option has the line of it that doesn't fit
    uncut: str = ""  # the line of `background` that your yes adds, so the card on the board gives it in full: features/other_comments.md

    def below(self) -> list[str]:
        """The lines between the question and the options. The labels go where they would take the text past the limit."""
        why = " ".join(filter(None, (*self.why, self.holds)))
        counted = (self.ask, why, *self.background, *_notes(self.steps))
        named = _words(counted) + 4 <= self.room
        lines = [f"Why it matters: {why}" if named else why] if why else []
        lines += [f"Background: {line}" if named and not n and not LABELLED.match(line) else line for n, line in enumerate(self.background)]
        return [*lines, *self.steps]

    def rows(self) -> list[tuple[int, str]]:
        return [(number, text + RECOMMENDED * (number == self.picked)) for number, text in self.options]

    def advice(self) -> list[str]:
        """The pick, then all that has no place before it."""
        picked = f"{self.picked}, " if self.picked is not None else ""
        return [*([f"Recommendation: {picked}{self.reason}"] if self.reason else []), *self.after]

    def entry(self) -> dict[str, object]:
        """The fields of one question in the JSON output."""
        return {
            "ask": self.ask,
            "place": self.place,
            "why_now": [*self.why],
            "background": [*self.background, *self.steps],
            "options": [{"number": number, "text": text} for number, text in self.options],
            "recommendation": {"option": self.picked, "why": self.reason},
            "holds_up": self.holds,
            "also": [*self.after],
        }


def _words(lines: Iterable[str]) -> int:
    return sum(len(line.split()) for line in lines)


def _notes(steps: Iterable[str]) -> list[str]:
    return [line for line in steps if not line.startswith(STEP)]


def clip(text: str, room: int) -> str:
    """As many whole words as there is room for."""
    words = text.split()
    return text if len(words) <= room else f"{' '.join(words[:room]).rstrip(',;:')}…" if room > 0 else ""


def cleaned(lines: Iterable[object]) -> list[str]:
    """Each line with its tokens hidden. A secret over several lines hides all of them, so a line that is gone from the whole text is left blank."""
    texts = [*map(str, lines)]
    kept = set(shown("\n".join(texts)).splitlines())
    return [tidy(text) if {*shown(text).splitlines()} <= kept else "" for text in texts]


def _same(line: str) -> str:
    return LABELLED.sub("", line, count=1).casefold().strip(" .?!…")


def fitted(ask: str, place: str = "", why: Iterable[str] = (), holds: str = "", background: Iterable[str] = (), steps: Iterable[str] = (), options: Iterable[tuple[int, str]] = (), picked: int | None = None, reason: str = "", after: Iterable[str] = (), beside: int = 0, each: int = LIMIT, advice: str = "") -> Short:
    """The short text within `LIMIT` words, less the `beside` words of other lines there. A question past `ASKED` words gives way to the facts. Then the background goes, from its last line, and the reasons are cut. Where the background doesn't fit, no line of it has more than `each` words. `advice` shares the room of the first reason."""
    ask = ask or "This decision has no question."
    total = LIMIT - ABOUT - len(place.split()) - beside
    steps = [*steps]
    notes = _within([clip(line, NOTE) for line in _notes(steps)], total - 2 * FEWEST, 1)
    steps = (*notes, *(line for line in steps if line.startswith(STEP)))
    picked, reason, after = picked if reason else None, clip(reason, LIMIT), tuple(filter(None, after))
    told = {_same(line) for line in (ask, *after)}

    def new(lines: Iterable[str]) -> list[str]:
        found = [line for line in dict.fromkeys(lines) if line and _same(line) not in told]
        told.update(map(_same, found))
        return found

    whys = new(why)
    advised_by = new([advice])
    reason = "" if _same(reason) in told else reason
    told.add(_same(reason))
    rest = new(background)
    room = total - _words(notes)
    asks = clip(ask, min(room, max(ASKED, room - _words([holds, *whys, *advised_by, *rest]))))
    room -= _words([asks])
    waiting = clip(holds, min(HOLDS, room))
    spare = room - _words([waiting])
    told_by = [clip(line, max(spare - _words(whys[:1]), spare // 2)) for line in advised_by]
    reasons = _within(whys, spare - _words(told_by), 1)
    reasons[1:1] = told_by
    whys[1:1] = advised_by
    left = spare - _words(reasons)
    kept = _within(rest if _words(rest) <= left else [clip(line, each) for line in rest], left, FEWEST)
    cut = [asks, waiting, *reasons, *kept] != [ask, holds, *whys, *rest]
    whole = (ask, *whys, *filter(None, [holds]), *rest) if cut else ()
    return Short(asks, place, tuple(reasons), waiting, tuple(kept), steps, tuple(options), picked, reason, after, whole, total)


def _within(lines: list[str], room: int, fewest: int) -> list[str]:
    """The lines that fit, with the first that doesn't cut where `fewest` words of it do."""
    kept = []
    for line in lines:
        kept += [clip(line, room)] * (room >= min(fewest, len(line.split())))
        room -= len(line.split())
    return kept


def waits(holds_up: str) -> str:
    """What waits on a decision, with no more than three of them by name. Nothing where only the decision itself waits."""
    refs = holds_up.removesuffix(WAIT).split(", ") if holds_up.endswith(WAIT) else []
    return "" if holds_up.startswith("Only this ") else f"{', '.join(refs[:2])} and {len(refs) - 2} more{WAIT}" if len(refs) > 3 else holds_up


def of_cards(cards: list[Ask], proposals: bool, noted: Iterable[str] = (), holds: str = "", risk: str = "") -> list[Short]:
    """The short text of each question of a stop. What they share goes with the first."""
    found = []
    merges = any(command == "merge-listed" for card in cards for _, command, _ in card.options)
    for n, card in enumerate(cards):
        first = n == 0
        numbers = numbered(card)
        said = card.says or tuple(label for label, _, _ in card.options)
        ask, *context = cleaned([card.question, *card.context[: len(card.context) - len(card.background)]])
        place = PLACE.match(ask)
        ask = ask[place.end() :] if place else ask
        writes = next((start for start in WRITES if proposals and ask.startswith(start)), "")
        into = [tidy(line) for line in card.context if line.startswith(INTO)][-1:] if writes else []  # the last, as workshop adds its own after the words of the agent
        context = [line for line in context if line not in into]
        parts = _parts(context, heads_in(card) if any(command == "merge-listed" for _, command, _ in card.options) else [])
        pick, reason = numbers[0] if card.recommended and numbers else None, parts["Recommendation"]
        if not reason and parts["Bottom line"]:
            bottom = parts["Bottom line"][0]
            stated = advised([*card.options], bottom)[1]
            reason = [stated if pick else bottom] if stated else []
        said_first = [] if pick else [f"Recommendation: {clip(line, UNPICKED)}" for line in reason[:1]]
        whys = [*parts["Why"], *parts["Why now"]]
        advice = next((line for line in reversed(parts["Why now"]) if line.startswith(OPERATOR)), "")
        whys = [line for line in whys if line != advice]
        overview = [] if proposals or not first else [f"Overview: {line}" for line in parts["Overview"]]
        change = [line for line in card.background if not line.startswith(STEP.strip())] if first else []
        rows = [(number, line) for number, line, (_, command, _) in zip(numbers, cleaned([*said]), card.options) if command not in BOARD_ONLY]
        text = partial(
            fitted,
            place=place[1] if place else "",
            why=[*whys[:1], *(cleaned(noted) if first else [])],
            advice=advice,
            holds=holds if first else "",
            background=[*whys[1:], *parts["Background"], *overview, *parts[""], *change],
            steps=[*[f"Risk: {risk}."] * bool(risk), *into, *(line for line in card.background if line.startswith(STEP.strip()))] if first else [],
            picked=pick,
            reason=clip(reason[0], LIMIT if pick else UNPICKED) if reason else "",
            after=parts["After"],
            beside=_words([*said_first, *parts["After"], *[NO_MERGE] * merges]),
        )
        one = text(ask, options=rows)
        yes = next(((number, unweighed(label)) for number, (label, command, _) in zip(numbers, card.options) if command == "approve"), None)
        if writes and yes and one.ask != ask:
            line = ask.removeprefix(writes).removesuffix("?")
            rows = [(number, f'{row}. The line: "{line}"' if number == yes[0] else row) for number, row in rows]
            one = text(f"{writes.removesuffix(': ')} that `{yes[1]}` gives in full?", options=rows)._replace(long_ask=ask)
        found.append(one)
    return found


def _parts(context: list[str], heads: list[str]) -> dict[str, list[str]]:
    """The lines of a card by what each is for. A PR that an option names, or what `Agree` picks, needs no line of its own."""
    found: dict[str, list[str]] = {name: [] for name in ("Why", "Why now", "Background", "Overview", "Bottom line", "Recommendation", "After", "")}
    for line in filter(None, context):
        name, _, text = line.partition(": ")
        if line.startswith(ANSWERS):
            found["After"].append(line)
        elif name in found and text:
            found[name].append(text)
        elif line not in heads and not line.startswith(AGREES):
            found[""].append(line)
    return found


def known(line: str) -> str:
    """A saved fact in plain words, or nothing where workshop could not read it and the decision stands without it: features/gate_pick.md."""
    name, _, fact = line.partition(": ")
    if name == "Its card can't be read":
        return "Workshop can't read its card. `a` on the board says why."
    if name in ("Title", "In the queue already") and fact.startswith("not known"):
        return ""
    if name == "Size":
        size, _, risk = fact.rstrip(".").partition(". Risk: ")
        rated = ((label, "not rated" if text.startswith("not known, as no label") else text) for label, text in (("Size", size), ("Risk", risk)))
        return " ".join(f"{label}: {text}." for label, text in rated if not text.startswith("not known"))
    if name == "Waits on" and fact.startswith("not known"):
        if fact.startswith("not known: "):
            return f"It can't start yet: {fact.removeprefix('not known: ')}"
        return "" if "its source holds no blockers" in fact else "Workshop can't tell what it waits on."
    if name in ("Shares files with", "Clashes with") and "not known" in fact:
        read, _, unread = fact.partition("not known")
        whose = unread.partition(", as ")[0].removeprefix(" for ") if unread.startswith(" for ") else ""
        return " ".join(filter(None, (f"{name}: {read.rstrip(', ')}." if read else "", f"Workshop can't tell if {whose} clash{'' if ' and ' in whose else 'es'} with it." if whose else "Workshop can't tell what it clashes with.")))
    return line


def facts(lines: Iterable[str]) -> list[str]:
    """Each fact that workshop saved in plain words, less those left out. Never for the words of anyone else, which can start the same."""
    return [*filter(None, map(known, cleaned([*lines])))]

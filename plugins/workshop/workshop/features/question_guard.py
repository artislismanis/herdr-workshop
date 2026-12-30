"""The hooks on a question box: which box may open in the Principal while a run is live, and what the person clicked in one. See question_guard.md, and without_me.md for what a click allows."""

import fcntl
import hashlib
import json
import math
import os
import re
import shlex
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any

from .. import acting, short, stops, workstreams
from .. import without_me as rules
from ..blocking import BLOCKED
from ..engine import STOPS, Engine
from ..card import bare, joined, spell
from ..gate_background import tidy
from ..engine_base import DATA_GATES, DATA_WAIT, PLACES_ANSWER, at_gate, holding, sharing
from ..launch import never_holds
from ..learn import unseen
from ..pipeline import ID, RISKS, role_settings
from ..session_token import held
from ..shell import ToolError
from ..sources import CommandSource, MarkdownSource, owner
from ..store import Run, read_state
from ..tools import claude_settings
from ..transcripts import Prompt, chat, fields
from ..workstreams import talked
from . import Command, asks
from .hide_tokens import MANAGED, hide

GOES = "agent-settings/goes"  # under a folder the Principal is already refused writes to
ASIDE = "agent-settings/goes-aside.json"  # by message: each go that a no set aside until the transcript says who sent it. It has the messages with no such go too, for lines_of(). typed_go.md
NO = {"transcript": str, "start": int, "text": str, "at": (int, float), "goes": list}  # a message on that list
EACH = (math.inf,)  # above the place of any go
LASTS = 24 * 3600  # seconds a click counts
NOT_NOW, LATER = "Not now", "asks again later"
CHANGES = "Changes:"
HEADER = "Go"  # over each question. The tool wants one, and any other could say something of the decision
ASKS, OFFERS = {"question", "header", "options", "multiSelect"}, {"label", "description"}  # all that a question and an option may hold
MARK = re.compile(r"\s*\(recommended\)\s*$", re.I)
QUEUE_IT = re.compile(r"Queue (\S+/\S+)")
BACK =re.compile(r"send back:", re.I)  # what starts a typed change in the box of a gate
TYPE_BACK = "To ask for a change, type Send back: and then the change."
SAYS_YES = "the words after `Send back:` say yes and not what to change, so ask the person to pick an option"
PICK = "Claude's pick, not checked by workshop: "
PICK_FORM, REASON = f"{PICK}<label>, as <reason>", 30  # the most words of the reason for that pick
LINKED = re.compile(r"://|www\.|\]\(", re.I)
NO_ANSWER = "The user did not answer this question. Make a reasonable assumption and carry on, but tell the user what assumption you made."  # Claude Code's own words, so no rule leans on them
SUGGESTION = re.compile(r"(?:Add|Leave) suggestion (\d+)")  # by its number on the list
CLICK = dict.fromkeys(("kind", "ref", "title", "rated", "stop", "card", "command", "words", "said"), str)


def flat(text: object) -> str:
    return " ".join(str(text).split())


def unmarked(label: object) -> str:
    return MARK.sub("", flat(label))


def file_of(kind: str, ref: str) -> str:
    """One file for each work item or gate, so a new click takes the place of the last."""
    return f"{GOES}/{kind}-{hashlib.sha256(ref.encode()).hexdigest()[:24]}.json"


def goes_folder(engine: Engine) -> Path:
    """Where the clicks are, less those too old to count or to tell of."""
    folder = Path(engine.store.root) / GOES
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("*.json"):
        try:
            if time.time() - old.stat().st_mtime > 2 * LASTS:
                old.unlink()
        except FileNotFoundError:  # the other copy of this hook took it
            continue
    return folder


def noted(call: object) -> str:
    return f"{GOES}/asked-{call}.json" if re.fullmatch(ID, str(call)) else ""


# What workshop says of a work item or a gate


def unread(failed: Exception) -> str:
    return f"not known, as it can't be read: {flat(failed).rstrip('.') or type(failed).__name__}"


def titled(cfg: dict[str, Any], name: str, key: str) -> str:
    return f"{name}/{key}: {flat(rules.prepare_source(cfg, name).get(key).title)}"


def rated(engine: Engine, cfg: dict[str, Any], name: str, key: str, none: str = "not rated") -> str:
    size, risk = rules.rating(engine, cfg, name, {key: rules.prepare_source(cfg, name).work_item.labels(key)})
    return f"Size: {size or none}. Risk: {risk or none}."


def work_item_facts(engine: Engine, cfg: dict[str, Any], ref: str) -> dict[str, str]:
    """The title and the rating, which a click is tied to."""
    name, _, key = ref.partition("/")
    if name not in cfg["repos"]:
        raise ToolError(f"No repo is called {name}. Name the work item as <repo>/<key>, with a repo from {', '.join(cfg['repos'])}.")
    return {"title": titled(cfg, name, key), "rated": rated(engine, cfg, name, key)}


def waits_on(cfg: dict[str, Any], name: str, key: str) -> str:
    try:
        source = rules.prepare_source(cfg, name).work_item
        if isinstance(owner(source, key)[0], (CommandSource, MarkdownSource)):
            return "not known, as its source holds no blockers"
        why = source.guard(key)
        found = BLOCKED.fullmatch(why)
    except Exception as failed:  # one fact that can't be read hides no other: gate_pick.md
        return unread(failed)
    return found[1] if found else f"not known: {flat(why).rstrip('.')}" if why else "nothing"


def clashes(engine: Engine, cfg: dict[str, Any], name: str, key: str) -> str:
    if not (ours := talked(engine.store, name, key)):
        return "not known, as it has no list of files"
    try:
        runs = holding(engine.store, name, cfg["repos"][name].get("overlap_waits_for", "pr"), engine.tools)
        hits = [hit for hit in sharing(engine.store, engine.tools, runs, ours, {key}, engine.clock(), never_holds(cfg, name)) if not hit.left_out]
    except STOPS as failed:
        return f"not known, as it can't be read: {flat(failed)}"
    return ", ".join(f"{name}/{hit.run.key} over `{hit.path}`" for hit in hits) or "nothing"


def gate_facts(engine: Engine, cfg: dict[str, Any], run: Run, one: asks.Found) -> dict[str, str]:
    """The title, the rating, the stop and the card, which a click is tied to."""
    try:
        work_items = rules.pr_work_items(engine, cfg, run.repo, run.pr)[1] if run.on_a_pr else {run.work_item: rules.prepare_source(cfg, run.repo).work_item.labels(run.work_item)}
        risk = rules.rating(engine, cfg, run.repo, work_items, run.cell)[1] or "not rated"
    except STOPS as failed:  # a sweep has no work item to rate
        risk = f"not known, as it can't be read: {flat(failed).rstrip('.')}"
    step = run.current["id"] if run.current else ""
    return {"title": f"{asks.name(run)}: {flat(engine.source_for(run).get(run.key).title)}", "rated": f"Risk: {risk}. Step: {step}.", "stop": one.ident, "card": card_hash(one)}


def card_hash(one: asks.Found) -> str:
    """Changes with any question, reason, background line or option of the gate. What waits on the gate is left out, as that can change while the box is open."""
    return hashlib.sha256(repr(one.cards).encode()).hexdigest()


def gate_row(engine: Engine, run: Run) -> asks.Found:
    return asks.run_row(engine, run, engine.store.history(), engine.store.all(), False)


def listed_row(engine: Engine, cfg: dict[str, Any], kind: str, ref: str) -> asks.Found | None:
    """The decision as `needs-you` lists it, so the box says the same."""
    return next((one for one in asks.listing(engine, cfg) if one.ref == ref and (one.waits_at_gate if kind == "gate" else one.kind == kind)), None)


def risk_in(facts: dict[str, Any]) -> str:
    """The risk that `gate_facts` read: one of RISKS, `not rated` or why it isn't known."""
    return facts["rated"].partition(".")[0].removeprefix("Risk: ")


def rated_as(listed: asks.Found, facts: dict[str, str]) -> bool:
    return short.known(facts["rated"]) in short.facts(listed.why_now)


def queue_row(engine: Engine, cfg: dict[str, Any], ref: str, facts: dict[str, str]) -> asks.Found:
    """The question on the list, where its title and rating still hold, as the click is tied to those. Any other work item is read now."""
    listed, ask = listed_row(engine, cfg, "queue", ref), f"Queue {facts['title']}?"
    if listed and listed.ask == ask and rated_as(listed, facts):
        return listed
    name, _, key = ref.partition("/")
    why = [facts["rated"], f"Waits on: {waits_on(cfg, name, key)}.", f"Clashes with: {clashes(engine, cfg, name, key)}."]
    return asks.Found(f"{asks.QUEUE_ROW}{ref}", "queue", ask, ref=ref, why_now=why, title=facts["title"].removeprefix(f"{ref}: "))


def gate_cards(one: asks.Found) -> list[asks.Found]:
    """A row for each question of the gate, with the options a click may send. A merge is never one."""
    return [asks.Found(one.ident, one.kind, flat(card.question), ref=one.ref, why_now=[flat(line) for line in asks.reasons(card)], options=[o for o in asks.choices_of(card) if o[2] != "merge-listed"], background=[*card.background], picked=asks.numbered(card)[0] if card.recommended else None, cards=[card], run=one.run) for card in one.cards]


def labelled(one: asks.Found) -> list[tuple[str, str]]:
    """Each option as its whole text and a short label. An agent writes the gain after the first full stop, and workshop writes its own after a colon. A label gives way to the whole text where another option reads the same or starts with a label that was cut short, and where it ends in `(Recommended)`, which `lacks` leaves out."""
    found = []
    for _, text, _, words in one.options:
        whole = tidy(text.replace(" (recommended)", ""))
        does = tidy(text.removeprefix(words)) if text != words and bare(text) == words else ""
        label, gain = (whole.removesuffix(does).strip().split(". " if does or text == words else ": ", 1) + [""])[:2]
        found.append((whole, label.rstrip("."), words, bool(gain)))
    rows = []
    for whole, label, _, cut in found:
        read = asks.plain(label)
        alike = [other for other, _, words, _ in found if (asks.plain(other).startswith(read) if cut else read in (asks.plain(other), asks.own(other, words)))]
        rows.append((whole, label) if len(alike) == 1 and label == unmarked(label) else (whole, whole))
    return rows


def offered(one: asks.Found, part: short.Short) -> list[tuple[str, str]]:
    """Each option of the box as a label and what stands beside it. Together they are the one line of the option, then the reason for the pick."""
    says, rows = dict(part.options), []
    for (_, label), (number, *_) in zip(labelled(one), one.options):
        line = says[number]
        beside = line.removeprefix(label).lstrip(" .:") if line.startswith(label) else line
        rows.append((label, ". ".join(filter(None, (beside.rstrip("."), f"Recommendation: {part.reason}"))) if number == part.picked and part.reason else beside))
    return rows


# Before the box opens


def boxed(cfg: dict[str, Any], runs: list[Run], question: dict[str, Any]) -> tuple[str, str]:
    """The kind and name of the work item, suggestion or gate a question is about, or two blanks for any other question. A gate is the first run the text names."""
    for option in options_of(question):
        if found := QUEUE_IT.fullmatch(unmarked(option.get("label"))):
            return "work_item", found[1]
        if found := SUGGESTION.fullmatch(unmarked(option.get("label"))):
            return "suggestion", found[1]
    named = (ref.rstrip(".:") for ref in asks.NAMED.findall(str(question.get("question", ""))))
    first = next((ref for ref in named if ref.partition("/")[0] in cfg["repos"]), "")
    at_one = any(asks.name(run) == first and at_gate(run) for run in runs)
    return ("gate", first) if at_one and not question.get("multiSelect") else ("", "")


def options_of(question: dict[str, Any]) -> list[dict[str, Any]]:
    found = question.get("options")
    return [fields(one) for one in found] if isinstance(found, list) else []


def lacks(question: dict[str, Any], lines: list[str], options: list[tuple[str, str]], room: int = 0, pick: str = "") -> bool:
    """Whether a question holds anything but these lines, these options in this order and the header. `Not now` may come last. With `room`, one line may join on what a work item changes, of that many words. Only the label of the pick may have a mark."""
    said = [flat(line) for line in str(question.get("question", "")).splitlines() if line.strip()]
    more = [line for line in said if line.startswith(CHANGES)] if room else []
    if len(more) == 1 and len(more[0].split()) <= room and more[0] not in map(flat, lines):
        said.remove(more[0])
    found = options_of(question)
    given = [(flat(one.get("label")), flat(one.get("description", ""))) for one in found]
    if NOT_NOW not in dict(options) and given[-1:] in ([(NOT_NOW, "")], [(NOT_NOW, LATER)]):
        given.pop()
    same = len(given) == len(options) and all(told == flat(beside) and (label == name or name == pick == unmarked(label)) for (label, told), (name, beside) in zip(given, options))
    plain = not question.get("multiSelect") and question.get("header", HEADER) == HEADER and question.keys() <= ASKS and all(one.keys() <= OFFERS for one in found)
    return not (same and plain) or said != [flat(line) for line in lines]


def should_say(lines: list[str], options: list[tuple[str, str]]) -> str:
    listed = "\n".join(f"- `{label}`" + (f", described as: {beside}" if beside else "") for label, beside in options)
    return "\n".join(["", *lines, "Its options:", listed, *([] if NOT_NOW in dict(options) else [f"- `{NOT_NOW}`, where there is room for it"])])


def without_pick(question: dict[str, Any], labels: list[str]) -> dict[str, Any] | None:
    """The question less its last line, where that line picks one of these labels within the limits. It is read before any space is joined."""
    head, _, last = str(question.get("question", "")).rstrip(" \t\n").rpartition("\n")
    line = flat(last)
    starts = [start for label in labels if line.startswith(start := f"{PICK}{flat(label)}, as ")]
    if not starts or unseen(last):
        return None
    reason = line.removeprefix(max(starts, key=len))
    bad = len(reason.split()) > REASON or not re.search(r"\w", reason) or LINKED.search(reason) or hide(reason) != reason
    return None if bad or any(word in reason.casefold() for word in ("<label>", "<reason>", "(recommended)")) else question | {"question": head}


def check_work_item(engine: Engine, cfg: dict[str, Any], ref: str, questions: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]], int]:
    """What the box should say where it doesn't, or nothing, what to note of each question, and the words left for a line on what the work item changes."""
    facts = work_item_facts(engine, cfg, ref)
    one = queue_row(engine, cfg, ref, facts)
    [part] = one.shorts
    lines = [one.titled(numbered=True), part.ask, *part.below()]
    options = [(f"Queue {ref}", asks.SAYS["Queue it"]), (NOT_NOW, LATER)]
    room = short.LIMIT - sum(len(line.split()) for line in lines[1:])
    if len(questions) > 1 or lacks(questions[0], lines, options, room):
        return should_say(lines, options), [], room
    return "", [facts | {"kind": "work_item", "ref": ref, "question": questions[0]["question"]}], room


def check_gate(engine: Engine, cfg: dict[str, Any], ref: str, questions: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]], int]:
    run = engine.store.find(ref)
    one = listed_row(engine, cfg, "gate", asks.name(run)) or gate_row(engine, run)  # a gate the list leaves out is read by itself
    facts = gate_facts(engine, cfg, run, one)
    risk = risk_in(facts)
    one = replace(one, risk=risk) if risk in RISKS else one  # whatever the run saved, as the click is tied to this one: question_guard.md
    cards = gate_cards(one)
    if not 0 < len(cards) <= 4 or not all(card.options for card in cards):
        return f"\n{one.titled(numbered=True)}\nA box can't hold this gate, as its card gives it {len(cards)} questions or no option. Talk it through with `workshop talk {ref}`.", [], 0
    merges = any(command == "merge-listed" for card in one.cards for _, command, _ in card.options)
    texts, judged = [], []
    for card, part in zip(cards, one.shorts):
        shown = offered(card, part)
        marked = next((label for (label, _), (number, *_) in zip(shown, card.options) if number == part.picked and part.reason), "")  # nothing where no option shows a recommendation
        judged.append((marked, [] if marked else [*(label for label, _ in shown), NOT_NOW]))
        typed = [f"Type it to pick it: {label}{': ' * bool(beside)}{beside}" for label, beside in shown[4:]]  # a question takes four options
        advice = part.advice() if part.picked not in [number for number, *_ in card.options[:4]] else part.after
        texts.append(([one.titled(part.place, numbered=True), part.ask, *part.below(), *advice, *([short.NO_MERGE] if merges else []), *typed, TYPE_BACK], shown[:4]))
    wrong = len(questions) != len(cards)
    for question, (lines, options), (marked, labels) in zip(questions, texts, judged):
        rest = without_pick(question, labels) if labels else question
        wrong = wrong or rest is None or lacks(rest, lines, options, pick=marked)
    if wrong:
        return "\n".join(should_say([*lines, *([PICK_FORM] if labels else [])], options) for (lines, options), (_, labels) in zip(texts, judged)), [], 0
    return "", [facts | {"kind": "gate", "ref": ref, "question": question["question"]} for question in questions], 0


def check_suggestion(engine: Engine, cfg: dict[str, Any], number: str, questions: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]], int]:
    one = next((one for one in asks.listing(engine, cfg) if (one.kind, str(one.number)) == ("suggestion", number)), None)
    if not one:
        return f"\nDecision {number} is no suggestion on the list. `workshop needs-you` lists what waits now.", [], 0
    [part] = one.shorts
    lines = [one.titled(numbered=True), part.ask, *part.below()]
    options = [(f"Add suggestion {number}", part.options[0][1]), (f"Leave suggestion {number}", part.options[1][1]), (NOT_NOW, LATER)]
    if len(questions) > 1 or lacks(questions[0], lines, options):
        return should_say(lines, options), [], 0
    return "", [{"kind": "suggestion", "ref": one.ident, "title": number, "rated": "", "question": questions[0]["question"]}], 0


def of_workshop(root: Path, event: dict[str, Any], found: list[tuple[str, str]]) -> bool:
    """Whether this box is in a run agent, a talk or a Lead, which takes no click."""
    cwd = (found[0][1] if found else "") or os.getcwd()
    if Path(cwd).resolve().is_relative_to((root / workstreams.FOLDER).resolve()):
        return True
    states = acting.state_folders()
    ids = {str(event.get("session_id", "")), *(session for session, _ in found)}
    return any((state / "agent-settings" / "sessions" / f"{session}.guard").exists() for state in states for session in ids if re.fullmatch(ID, session)) or any(held(session, states, [cwd], lambda _: True, partial(acting.in_run, states)) for session, _ in found)


def before(engine: Engine, cfg: dict[str, Any], event: dict[str, Any]) -> tuple[int, str]:
    """The exit code and the refusal, if any. Notes the id of a call that holds a work item or a gate and may open."""
    found = acting.sessions()[:1]  # the session of the box, and not one that started it
    principal = not found or acting.in_principal_tab(engine.store.root, found)
    if not principal and of_workshop(engine.store.root, event, found):
        return 0, ""
    call = fields(event.get("tool_input"))
    given = call.get("questions")
    questions = [fields(one) for one in given] if isinstance(given, list) else []
    blocks = principal and role_settings(cfg, "principal").get("block_questions", True)
    if not blocks and not questions:
        return 0, ""
    try:
        runs = engine.store.every()
        live = [f"{run.repo}/{run.key}" for run in runs if run.stands == "working"]
    except (AttributeError, KeyError, OSError, TypeError, ValueError) as failed:
        print(f"workshop question-guard: the runs can't be read, so the dialog goes through: {failed}", file=sys.stderr)
        return 1, ""  # any exit but 2 lets the dialog through
    about = [one if principal or one[0] == "gate" else ("", "") for one in (boxed(cfg, runs, question) for question in questions)]
    if live and blocks and ("", "") in (about or [("", "")]):
        return 0, f"Refused: a dialog stops this chat until the person answers, and these runs are live: {', '.join(live)}. Put the decision on the list with `workshop ask <file>` and carry on."
    if not any(kind for kind, _ in about):
        return 0, ""
    if "answers" in call:
        return 0, "Refused: only the person answers this box. Open it again with no `answers`."
    wrong, notes, rooms = [], [], []
    for kind, ref in dict.fromkeys(one for one in about if one[0]):
        try:
            asked = [question for question, one in zip(questions, about) if one == (kind, ref)]
            bad, noting, room = check_suggestion(engine, cfg, ref, asked) if kind == "suggestion" else (check_work_item if kind == "work_item" else check_gate)(engine, cfg, ref, asked)
        except STOPS as failed:
            bad, noting = f"\nWorkshop can't read {ref}: {failed.args[0] if isinstance(failed, KeyError) and failed.args else failed}", [], 0
        wrong += [bad] if bad else []
        rooms += [room] if bad and room > 1 else []
        notes += noting
    if wrong:
        more = f" You can add one line that starts `{CHANGES}`, on what a work item changes, of {min(rooms)} words at most." if rooms else ""  # up here, as a box holds all that comes below
        own = f" A last line `{PICK_FORM}` is yours to fill in, on one line. The label is an option of that question or `{NOT_NOW}`. The reason has {REASON} words at most, with no link, token or `(Recommended)`." if any(PICK_FORM in text for text in wrong) else ""
        return 0, f"Refused: the box must say what workshop read, and no more. Copy the lines below into the question, each on a line of its own, and open it again. The `header` is `{HEADER}`. Give the options in this order, each with a label and a description alone. Only one with a `Recommendation:` can end in `(Recommended)`.{own}{more}" + "\n".join(wrong)
    if not (file := noted(event.get("tool_use_id"))):
        print("workshop question-guard: the call has no id to tie a click to, so no click is saved", file=sys.stderr)
        return 1, ""
    goes_folder(engine)
    engine.store.write(file, {"boxes": notes})
    return 0, ""


# After the person answered


def times_out() -> bool:
    """Whether Claude Code may end a box by itself. Its docs name no field that marks such an answer."""
    try:
        managed = fields(json.loads(MANAGED.read_text(encoding="utf-8")))
    except FileNotFoundError:
        managed = {}
    return any(found.get("askUserQuestionTimeout") not in (None, "", "never", False) for found in (managed, fields(claude_settings())))


def answer_to(response: dict[str, Any], question: str) -> str:
    """The option or the words given to one question, or nothing."""
    said = next((said for asked, said in fields(response.get("answers")).items() if flat(asked) == flat(question)), "")
    said = said[0] if isinstance(said, list) and len(said) == 1 else said
    return said.strip() if isinstance(said, str) else ""


def note_of(said: str) -> str:
    """What was typed after `Send back:`, or nothing."""
    return said[found.end() :].strip() if (found := BACK.match(said)) else ""


def gate_words(run: Run, said: str) -> bool:
    """Whether the gate takes these words, though its card may list no option for them."""
    return stops.takes_places(run) and said.lower().startswith(PLACES_ANSWER) or run.current["id"] in DATA_GATES and asks.plain(said) == asks.plain(DATA_WAIT)


def agrees(run: Run, rows: list[tuple[str, ...]], note: str) -> bool:
    if all(word.isdecimal() or word in asks.YES_WORDS for word in re.findall(r"\w+", note.casefold())):
        return True
    return asks.plain(note) in asks.YES_PHRASES or gate_words(run, note) or any(row[1] == "approve" for row in asks.fitting(rows, unmarked(note)))


def no_option(said: str) -> str:
    """Why words that are none of the three forms save nothing."""
    if flat(said) == NO_ANSWER:
        return "no answer came to the box. That is no go"
    return f"the typed words name no option. Take them as a remark of the person, never as a go: {json.dumps(hide(said), ensure_ascii=False)}"


def picked(card: asks.Found, said: str) -> tuple[str, str, str]:
    """The option as shown, its command and its words, or the typed words with the command they go to. Raises where the words are neither an option, words of the gate nor a change. The Principal can put `(Recommended)` after a label, so a yes must be that yes without the mark too: docs/reference/commands.md, How typed words pick an option."""
    rows = [(name, command, words, label) for (whole, label), (_, text, command, words) in zip(labelled(card), card.options) for name in (label, whole, text)]
    lines = [] if asks.fitting(rows, said) else [(f"{label}: {beside}", command, words, label) for (label, beside), (_, _, command, words) in zip(offered(card, card.shorts[0]), card.options)]
    hit = asks.matched(rows, said) or asks.matched(lines, said)
    if hit and not (hit[1] == "approve" and any(row[1:3] != hit[1:3] for row in asks.fitting(rows, unmarked(said)))):
        return hit[3], hit[1], hit[2]
    names = {asks.plain(name) for name in (NOT_NOW, *(row[0] for row in rows))}
    if asks.fitting(rows, said) or all(asks.plain(part) in names for part in said.split(", ")):
        raise ToolError("it names more than one option")
    if found := asks.matched(asks.as_shown(card, [(text, command, words, number) for number, text, command, words in card.options]), said):
        _, text, command, words = asks.option(card, str(found[3]))
        return text, command, words
    change = card.cards[0].command
    if gate_words(card.run, said):
        return said, change, said
    if note := note_of(said):
        if agrees(card.run, rows, note):
            raise ToolError(SAYS_YES)
        return said, change, note
    raise ToolError("`Send back:` has no change after it" if BACK.match(said) else no_option(said))


def gate_click(engine: Engine, ref: str, boxes: list[dict[str, Any]], given: list[str]) -> dict[str, str]:
    """What the answers to a gate send, as one command. Raises where they send none."""
    if not all(given) or NOT_NOW in map(unmarked, given):
        raise ToolError("not every question got an answer that goes on")
    one = gate_row(engine, engine.store.find(ref))
    if (one.ident, card_hash(one)) != (boxes[0].get("stop"), boxes[0].get("card")):
        raise ToolError("it was already settled, or its question or options changed since the box opened")
    return click_of(engine, one.run, gate_cards(one), given)


def click_of(engine: Engine, run: Run, cards: list[asks.Found], given: list[str]) -> dict[str, str]:
    """The command, its words and what was picked, for one answer to each of these questions of a gate."""
    chosen = [picked(card, said) for card, said in zip(cards, given)]
    if len(chosen) == 1:
        [(shown, command, words)] = chosen
        if command == cards[0].cards[0].command:
            meant, its_words = stops.meant(engine, run, words)
            if words != note_of(given[0]):
                command, words = meant, its_words
            elif meant == "approve":  # a note goes as typed, and never as a yes
                raise ToolError(SAYS_YES)
            if command == "send-to":  # the words the saved line sends. Raises where it would be refused
                _, words = stops.change(engine, run, words, "")
    else:
        command, words = joined(cards[0].cards[0].command, [(card.cards[0].asked, command, words) for card, (_, command, words) in zip(cards, chosen)])
        shown = "; ".join(label for label, _, _ in chosen)
    return {"command": command, "words": hide(words.strip()), "said": hide(shown)}


def line_of(click: dict[str, Any]) -> str:
    return shlex.join(["workshop", *spell(click["command"], click.get("url", click["ref"]), click["words"])])


def after(engine: Engine, event: dict[str, Any]) -> list[str]:
    """Saves each click of a box the first hook noted, and says what it saved. The noted id goes first, so a hook that runs twice saves one. Raises at the end where a click can't be written."""
    file = noted(event.get("tool_use_id"))
    note = read_state(engine.store, file) if file else {}
    boxes = [box for box in map(fields, note.get("boxes") or []) if all(isinstance(box.get(key), str) for key in ("kind", "ref", "question", "title", "rated"))]
    if not boxes:
        return []
    try:
        (Path(engine.store.root) / file).unlink()
    except FileNotFoundError:
        return []
    response = fields(event.get("tool_response"))
    if response.get("afkTimeoutMs") or times_out():
        return ["Nothing was saved, as `askUserQuestionTimeout` lets Claude Code end a box by itself. Tell the person that setting must be off for a click to count."]
    said, broken = [], False
    for kind, ref in dict.fromkeys((box["kind"], box["ref"]) for box in boxes):
        ours = [box for box in boxes if (box["kind"], box["ref"]) == (kind, ref)]
        given = [answer_to(response, box["question"]) for box in ours]
        target = file_of(kind, ref)
        number = ours[0]["title"] if kind == "suggestion" else ""  # its command and words name it by number
        name = f"suggestion {number}" if number else ref
        try:
            if kind == "gate":
                click = gate_click(engine, ref, ours, given)
            elif kind == "work_item" and unmarked(given[0]) == f"Queue {ref}":
                click = {"command": "queue", "words": "", "said": f"Queue {ref}"}
            elif picked_it := {f"Add suggestion {number}": "1", f"Leave suggestion {number}": "2"}.get(unmarked(given[0]) if number else ""):
                click = {"command": "decide", "words": picked_it, "said": unmarked(given[0])}
            else:
                raise ToolError("the person didn't pick it")
        except STOPS as why:
            said.append(f"Nothing was saved for {name}: {why.args[0] if isinstance(why, KeyError) and why.args else why}.")
            said += end_go(engine, kind, ref)  # a later no takes back a click not used yet
            continue
        try:
            with goes_lock(engine):
                entry = {"kind": kind, "ref": ref, "title": ours[0]["title"], "rated": ours[0]["rated"], "stop": ours[0].get("stop", ""), "card": ours[0].get("card", ""), "at": engine.clock(), "nth": next_nth(engine, kind, ref), "question": hide("\n".join(box["question"] for box in ours))} | click
                engine.store.write(target, entry)
        except OSError as failed:
            broken = True
            said.append(f"Nothing was saved for {name}, as the click can't be written: {failed}.")
            said += end_go(engine, kind, ref)  # the click took the place of any go before it
            continue
        said.append(f"The person's click on {name} is saved. Run `{line_of(entry | {'ref': number or ref})}` now.")
    if broken:
        raise OSError(" ".join(said))
    return said


# When the Principal runs a command


def kept(engine: Engine, kind: str, ref: str) -> dict[str, Any]:
    """The click or the typed go on this item, or nothing where there is none, it lapsed, it is set aside or it can't be read."""
    for fault in settle_aside(engine):
        print(f"workshop: {fault}", file=sys.stderr)
    return in_place(engine, kind, ref)


def in_place(engine: Engine, kind: str, ref: str) -> dict[str, Any]:
    """What kept() gives, for a caller that has settled the goes set aside."""
    click = counts(engine, read_state(engine.store, file_of(kind, ref)))
    return click if in_time(engine, click) and (click["kind"], click["ref"]) == (kind, ref) else {}


def in_time(engine: Engine, click: dict[str, Any]) -> bool:
    return sound(click) and 0 <= engine.clock() - click["at"] < LASTS


def sound(click: object) -> bool:
    return asks.sound(click, CLICK | {"at": (int, float)}) and type(click.get("nth", 0)) is int


def saved(engine: Engine, kind: str, ref: str) -> dict[str, Any]:
    """What kept() gives, less a typed go that nothing proves."""
    click = kept(engine, kind, ref)
    return {} if click and unproven(engine, click) else click


def unproven(engine: Engine, click: dict[str, Any]) -> str:
    from . import typed_go  # here, as it imports this file

    return typed_go.unproven(engine, click)


def doubt(engine: Engine, kind: str, ref: str) -> str:
    """What to say of a typed go that nothing proves, or of a go that is set aside, or nothing."""
    if go := kept(engine, kind, ref):
        why = unproven(engine, go)
        return f"The typed go there does not count, as {why}. " if why else ""
    return WAITS if any((go["kind"], go["ref"]) == (kind, ref) for go in all_aside(aside(engine))) else ""


def take_back(engine: Engine, kind: str, ref: str) -> bool:
    """Deletes the go that isn't in use. Whether there was one that still counted."""
    click = {}
    with suppress(OSError, ValueError):
        click = engine.store.read(file_of(kind, ref))
    (Path(engine.store.root) / file_of(kind, ref)).unlink(missing_ok=True)
    return in_time(engine, click)


def end_go(engine: Engine, kind: str, ref: str) -> list[str]:
    """Ends the go where the person said so outside a message. One in use or set aside ends too, so nothing brings it back. Returns what to say of each error, as none stops the rest."""
    click, faults = {}, []
    with tried_lock(engine):
        ours = [go for go in all_aside(aside(engine)) if (go["kind"], go["ref"]) == (kind, ref)]
        with suppress(OSError, ValueError):
            click = counts(engine, engine.store.read(file_of(kind, ref)))
        try:
            used_of(engine, kind, ref).unlink(missing_ok=True)
            if not take_back(engine, kind, ref):
                click = next((go for go in ours if in_time(engine, go)), {})
        except OSError as failed:
            click = {}
            faults.append(f"The go on {ref} can still count, as it can't be taken back: {failed!r}. Don't run its command, and tell the person.")
        faults += drop_aside(engine, {(kind, ref): EACH})
    return [*filter(None, [*faults, log_end(engine, click) if click else ""])]


def used_of(engine: Engine, kind: str, ref: str) -> Path:
    return Path(engine.store.root) / used_name(file_of(kind, ref))


def used_name(file: str) -> str:
    return f"{GOES}/used-{Path(file).name}"


# A go that a no set aside


WAITS = "A message came after the go that reads as a no, and the transcript doesn't say yet who sent it. If no person typed that message, run the command again in a minute. "


@contextmanager
def goes_lock(engine: Engine) -> Iterator[None]:
    """One process at a time saves goes, ends them, brings them back or starts to use one."""
    folder = (Path(engine.store.root) / GOES).parent
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "goes.lock").open("a") as opened:
        fcntl.flock(opened, fcntl.LOCK_EX)
        yield


@contextmanager
def tried_lock(engine: Engine) -> Iterator[OSError | None]:
    """goes_lock() for what ends a go, which has to end without the lock too. Gives the error where there is no lock."""
    with ExitStack() as stack:
        fault = None
        try:
            stack.enter_context(goes_lock(engine))
        except OSError as failed:
            fault = failed
        yield fault


def aside(engine: Engine) -> dict[str, dict[str, Any]]:
    """Each message with a go or a no whose line may still come, with the goes it set aside that can still count."""
    if not (Path(engine.store.root) / ASIDE).exists():
        return {}
    left = engine.clock() - LASTS  # one with a time still to come stays, as the clock can step back
    return {name: no | {"goes": [go for go in no["goes"] if sound(go) and go["at"] > left]} for name, no in read_state(engine.store, ASIDE).items() if asks.sound(no, NO) and no["at"] > left}


def all_aside(nos: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Each of those goes once, as two messages can hold the same one."""
    found = [go for no in nos.values() for go in no["goes"]]
    return [go for at, go in enumerate(found) if go not in found[:at]]


def save_aside(engine: Engine, nos: dict[str, dict[str, Any]]) -> None:
    if nos:
        engine.store.write(ASIDE, nos)
    else:
        (Path(engine.store.root) / ASIDE).unlink(missing_ok=True)


def drop_aside(engine: Engine, items: dict[tuple[str, str], tuple[float, ...]]) -> list[str]:
    """Ends each go set aside on these items up to the place beside it. Where the list can't be saved it is deleted, as a go left on it can come back. Returns what to say then."""
    nos = aside(engine)
    left = {name: no | {"goes": [go for go in no["goes"] if place(go) > items.get((go["kind"], go["ref"]), (-1,))]} for name, no in nos.items()}
    if left == nos:
        return []
    try:
        save_aside(engine, left)
        return []
    except OSError as failed:
        try:
            (Path(engine.store.root) / ASIDE).unlink(missing_ok=True)
        except OSError:
            return [f"Each go that an earlier message set aside can still count, as workshop can't change that list: {failed!r}. Don't run the command of any, and tell the person."]
        return [f"Each go that an earlier message set aside has ended, as workshop can't save that list: {failed!r}. Tell the person."]


def lines_of(nos: dict[str, dict[str, Any]], message: dict[str, Any]) -> tuple[list[Prompt], bool, bool]:
    """The lines that can be of this message, whether its own is one of them for sure, and whether the transcript can be read from the hook on. A line is of its turn alone, or of any where it has none: typed_go.md, "Which line goes with which message"."""
    path, start, text, turn = str(message.get("transcript")), message.get("start", 0), str(message.get("text")), str(message.get("turn") or "")
    starts = [(no["start"], no["text"]) for no in nos.values() if no["transcript"] == path]
    found = chat(Path(path), first := min([start, *(at for at, _ in starts)]))

    def fits(one: Prompt) -> bool:
        return one.queued < start and (not turn or one.turn in ("", turn))

    def says(one: Prompt) -> bool:
        return f"\n{text}\n" in f"\n{one.text}\n"  # Claude Code can join messages that waited

    lines = [one for line in found.prompts if line.at >= first and says(one := line._replace(text=hide(line.text)))]
    ours = [one for one in lines if one.at >= start and fits(one)]
    there = any(one.text == text for one in ours) and not any(fits(one) and (not one.text or says(one._replace(text=hide(one.text)))) for one in found.waiting)
    if there and not (turn and all(one.turn for one in ours)):  # then only a line for each saved message with these words will do
        same = [at for at, words in starts if words == text]
        there = sum(one.text == text and one.at >= min([start, *same]) for one in lines) >= len(same)
    return ours, there, found.broken < start <= found.size


def who_sent(nos: dict[str, dict[str, Any]], message: dict[str, Any]) -> tuple[bool | None, bool]:
    """Whether the transcript proves that no person sent this message, or None while its line may still come. Then whether its line is there."""
    try:
        lines, there, whole = lines_of(nos, message)
    except OSError:
        whole = False
    if not whole:
        return False, False
    if any(one.person is not False or one.text != message["text"] for one in lines):
        return False, there
    return True if there else None, there


def settle_aside(engine: Engine) -> list[str]:
    """Ends or brings back each go set aside, once the transcript says who sent the no. Returns what to tell the person: each go that ended for want of proof, and what the log couldn't be told."""
    if not (Path(engine.store.root) / ASIDE).exists():
        return []
    with goes_lock(engine):
        return settle_locked(engine)


def settled(engine: Engine, settles: Callable[[Engine], list[str]] = settle_aside) -> list[str]:
    """settle_aside() where an error must not stop what comes next. A go it can't settle stays aside, so no command can use it."""
    try:
        return settles(engine)
    except asks.UNREADABLE as failed:
        return [f"Workshop can't say yet what became of a go that an earlier message set aside: {failed!r}. Tell the person."]


def settle_locked(engine: Engine) -> list[str]:
    """settle_aside() for a caller that holds the lock. Files change before the list does, so a kill in between only has the next call do it again."""
    if unlisted(engine):
        return end_all(engine)
    nos, ended, told = aside(engine), [], []
    for click in all_aside(nos):
        file = file_of(click["kind"], click["ref"])
        if None in (standing(engine, file), standing(engine, used_name(file))):  # before the hook deletes that file or saves over it
            told.append(lost(click))
            for no in nos.values():
                no["goes"] = [go for go in no["goes"] if go != click]
        elif read_state(engine.store, file) == click:  # a hook killed halfway left it in place, or a command that failed put it back
            (Path(engine.store.root) / file).unlink(missing_ok=True)
    for name, (nobody, there) in {name: who_sent(nos, no) for name, no in nos.items()}.items():
        if nobody is None:
            continue
        goes, nos[name]["goes"] = nos[name]["goes"], []
        if there:  # else it stays, as its line can still come and be taken for that of a later message
            del nos[name]
        for click in goes:
            used = used_name(file_of(click["kind"], click["ref"]))
            if not nobody:
                for other in nos.values():
                    other["goes"] = [go for go in other["goes"] if go != click]
                if read_state(engine.store, used) == click:
                    (Path(engine.store.root) / used).unlink(missing_ok=True)
                else:
                    ended.append(click)
            elif click not in all_aside(nos) and all(place(go) < place(click) for go in standing(engine, used) or []):  # else a command has this go or a newer one
                told.append(bring_back(engine, click))
    if nos != (was := aside(engine)):
        try:
            save_aside(engine, nos)
        except OSError:
            if all_aside(nos) != all_aside(was):  # else the next call drops the messages that hold no go
                raise
    return [*filter(None, [*told, *(log_end(engine, click) for click in ended)])]


def end_all(engine: Engine) -> list[str]:
    """Ends each unused go, as a no or a newer go can be in the part of the list that can't be read."""
    for path in (Path(engine.store.root) / GOES).glob("*.json"):
        if not path.name.startswith("asked-"):
            path.unlink(missing_ok=True)
    save_aside(engine, {name: no | {"goes": []} for name, no in aside(engine).items()})
    return ["Each unused go has ended, as workshop can't read its list of the goes that a no set aside. Tell the person."]


def bring_back(engine: Engine, click: dict[str, Any]) -> str:
    """Puts an older go back with the newest one on top. A click there stands alone. A typed go keeps the older ones under it, as no person may have typed that one. Returns what to say where it ends instead."""
    file = file_of(click["kind"], click["ref"])
    if (there := standing(engine, file)) is None:
        return lost(click)
    top, *older = sorted([*there, *(go for go in versions(click) if go not in there)], key=place, reverse=True)
    engine.store.write(file, top | ({"was": older} if older and top.get("source", "click") != "click" else {}))
    return ""


def put_back(engine: Engine, click: dict[str, Any], unlocked: OSError | None) -> str:
    """bring_back() for the go of a failed command. One that a no set aside stays aside. Returns what to say where it ends, as the error of the command is the one to raise."""
    file = file_of(click["kind"], click["ref"])
    used, said = Path(engine.store.root) / used_name(file), ""
    try:
        if unlocked:
            said = lost(click, f"can't lock its saved goes: {unlocked!r}")
        elif click not in all_aside(aside(engine)):
            if standing(engine, file) == []:
                os.rename(used, used.with_name(Path(file).name))  # a full disk takes this, and no write
                return ""
            said = bring_back(engine, click)
    except OSError as failed:
        said = lost(click, f"can't put it back: {failed!r}")
    used.unlink(missing_ok=True)
    return said


def lost(click: dict[str, Any], why: str = "can't tell whether a newer one came after it") -> str:
    return f"The go for `{hide(line_of(click))}` has ended, as workshop {why}. Tell the person."


def unlisted(engine: Engine) -> bool:
    """Whether a part of the list of goes set aside can't be read."""
    nos = read_there(engine, ASIDE)
    return nos is not None and not (nos and all(asks.sound(no, NO) and all(map(whole, no["goes"])) for no in nos.values()))


def standing(engine: Engine, file: str) -> list[dict[str, Any]] | None:
    """The one test before an older go comes back: each go in this file, the newest first. An empty list proves that none stands over it. None is no proof, and the older go ends: typed_go.md, "When an older go comes back"."""
    there = read_there(engine, file)
    return [] if there is None else whole(there)


def read_there(engine: Engine, file: str) -> dict[str, Any] | None:
    """A state file, empty where it can't be read. None where there is no such file."""
    try:
        (Path(engine.store.root) / file).lstat()
        found = engine.store.read(file)
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def place(click: dict[str, Any]) -> tuple[float, ...]:
    """Where a go comes among those on its item. The clock can step back, so it settles this only between goes of an older version, which have no number."""
    return click.get("nth", 0), click["at"]


def next_nth(engine: Engine, kind: str, ref: str) -> int:
    """The number of a new go: one above each that workshop knows on this item."""
    file = file_of(kind, ref)
    known = [read_there(engine, file) or {}, read_there(engine, used_name(file)) or {}, *(go for go in all_aside(aside(engine)) if (go["kind"], go["ref"]) == (kind, ref))]
    return 1 + max((go.get("nth", 0) for click in known for go in versions(click) if sound(go)), default=0)


def whole(click: object) -> list[dict[str, Any]] | None:
    """A saved go, then each older one it took the place of. None where any part can't be read, as that part can be the newer one."""
    if not sound(click) or not isinstance(older := click.get("was", []), list):
        return None
    return [{key: value for key, value in click.items() if key != "was"}, *older] if all(map(sound, older)) else None


def versions(click: dict[str, Any]) -> list[dict[str, Any]]:
    """What whole() gives, or the top one alone."""
    return whole(click) or [{key: value for key, value in click.items() if key != "was"}]


def counts(engine: Engine, click: dict[str, Any]) -> dict[str, Any]:
    """The newest version of a saved go, less those the transcript proves no person typed. The older ones stay under it."""
    found = versions(click)
    while len(found) > 1 and found[0].get("source", "click") != "click" and who_sent(aside(engine), found[0])[0]:
        found.pop(0)
    return found[0] | ({"was": found[1:]} if found[1:] else {})


def log_end(engine: Engine, click: dict[str, Any]) -> str:
    try:
        log_go(engine, "taken back", counts(engine, click))
    except asks.UNREADABLE as failed:
        return f"The log can't say that the go for `{hide(line_of(click))}` was taken back: {failed!r}. Tell the person."
    return ""


def names_of(click: dict[str, Any]) -> list[str]:
    """Each `<repo>/<key>` a person can call the item of a go."""
    return click.get("names") or [click["ref"], click["ref"].replace("/prep-", "/", 1)]


def log_go(engine: Engine, how: str, click: dict[str, Any]) -> None:
    if click["kind"] != "suggestion":  # its ref names no work item: other_comments.md
        name, _, key = click.get("under", click["ref"]).partition("/")
        engine.store.note(name, key, "go_ended", how=how, act=click["command"], words=click["said"], source=click.get("source", "click"), items=names_of(click), go=click.get("go", ""))


def work_item_click(engine: Engine, cfg: dict[str, Any], name: str, key: str) -> dict[str, Any]:
    """The click that queues this work item, where its title and rating are still what the box said."""
    ref = f"{name}/{key}"
    click = saved(engine, "work_item", ref)
    return click if click and work_item_facts(engine, cfg, ref).items() <= click.items() else {}


@contextmanager
def using(engine: Engine, clicks: list[dict[str, Any]]) -> Iterator[None]:
    """Marks each click as used before the act. They count again only where the act fails. It moves and clears only the go in hand, as a newer one can take its place at any time: typed_go.md, "How long a typed go lasts"."""
    folder, moved = Path(engine.store.root), []

    def ours(used: Path, saved_go: dict[str, Any]) -> bool:
        return read_state(engine.store, f"{GOES}/{used.name}") == saved_go

    try:
        with goes_lock(engine):
            for fault in settle_locked(engine):  # a no can come between the look at the go and here
                print(f"workshop: {fault}", file=sys.stderr)
            for click in clicks:
                path, used = folder / file_of(click["kind"], click["ref"]), used_of(engine, click["kind"], click["ref"])
                gone = f"The click on {click['ref']} was used already or taken back. Open the box again."
                there = read_state(engine.store, file_of(click["kind"], click["ref"]))
                if (newest := versions(counts(engine, there))[0]) != versions(click)[0]:
                    raise ToolError(f"A newer go on {click['ref']} came in after this command started, so nothing was done. Run the command of the newer go." if newest else gone)
                try:
                    os.rename(path, used)
                except FileNotFoundError:
                    raise ToolError(gone) from None
                moved.append((used, there))
        yield
    except Exception:
        with tried_lock(engine) as unlocked:
            for used, there in moved:
                if ours(used, there):
                    fault = put_back(engine, there, unlocked)
                else:  # the person took it back meanwhile, another command has a newer one, or the file broke
                    fault = lost(there) if standing(engine, f"{GOES}/{used.name}") is None else ""
                if fault:
                    print(f"workshop: {fault}", file=sys.stderr)
        for fault in settled(engine):  # a no that came during the act holds it again
            print(f"workshop: {fault}", file=sys.stderr)
        raise
    with tried_lock(engine):
        for fault in drop_aside(engine, {(there["kind"], there["ref"]): place(there) for _, there in moved}):  # an older go never comes back, and a newer one still can
            print(f"workshop: {fault}", file=sys.stderr)
    for click, (used, there) in zip(clicks, moved):
        log_go(engine, "used", click)
        if ours(used, there):
            used.unlink(missing_ok=True)


def to_the_box(ref: str) -> str:
    """The way on from each refusal of a gate in a Claude session."""
    return f"Open a question box that names {ref} first in its text. Workshop then gives the lines and options it needs. If the box opens with no such lines, this session has no hook for it, so start a new session. The board or your own terminal needs no box."


def needs_click(engine: Engine, run: Run) -> bool:
    return engine.claude and at_gate(run)


def settle(engine: Engine, cfg: dict[str, Any], run: Run, command: str, words: str, act: Callable[[Run], Run]) -> Run:
    """Settles a gate. From a Claude session it takes a click on this command and these words."""
    if not needs_click(engine, run):
        return act(run)
    ref = asks.name(run)
    box = to_the_box(ref)
    if not (click := saved(engine, "gate", ref)):
        raise ToolError(f"{ref} waits at a gate, and only a click of the person settles it, or their typed go in the Principal chat. {doubt(engine, 'gate', ref)}{box}")
    if click["command"].partition(" ")[0] not in stops.FITS[stops.GATE]:
        raise ToolError(f"The click on {ref} holds a command that workshop has dropped, so that click doesn't count. {box}")
    if not gate_facts(engine, cfg, run, gate_row(engine, run)).items() <= click.items():
        raise ToolError(f"{ref} has changed since the person clicked, so that click doesn't count. {box}")
    if (command, hide(words.strip())) != (click["command"], click["words"]):
        raise ToolError(f"The person picked `{click['said']}` for {ref}, and this command sends something else. Run `{line_of(click)}`. For any other answer they click again. {box}")
    engine.principal, engine.clicked = False, click.get("source", "click")  # the click holds what the person picked
    with using(engine, [click]):
        return act(run)


def command(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> int | None:
    """Both hooks. With `answered` it is the one that runs after the box."""
    try:
        event = fields(json.loads(sys.stdin.read() or "{}"))
    except (OSError, ValueError) as failed:
        print(f"workshop question-guard: the call can't be read, so no click is saved: {failed}", file=sys.stderr)
        event = {}
    try:
        if argv[1:] == ["answered"]:
            if said := after(engine, event):
                print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": "\n".join(said)}}))
            return None
        code, why = before(engine, cfg, event)
    except (OSError, ValueError, TypeError, AttributeError) as failed:
        print(f"workshop question-guard: no click is saved: {failed}", file=sys.stderr)
        return 1
    if why:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": why}}))
    return code or None


COMMANDS = {"question-guard": Command("question-guard [answered]", 0, command, reads=True)}

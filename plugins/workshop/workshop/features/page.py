"""The now and next page, written from what workshop knows: page.md."""

import fcntl
import json
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from .. import short, where
from ..blocking import queue_of
from ..boardview import data_line, name, number_of, title_in
from ..launch import acts_of
from ..engine import Engine
from ..engine_base import DATA_GATES, MERGED_PRS, at_gate
from ..reason_codes import read_only_changed
from ..shell import ToolError
from ..stopcards import APPLY_EDIT, step_file
from ..store import SNAPSHOT, Run, read_state, stamp, write_whole
from ..without_me import allowed
from . import Command, asks, catch_up, gate_pick, question_guard, tonight
from .hide_tokens import hide

PAGE, LINES, LOCK = "page.md", "page.json", "page.lock"
PARTS = {"needs-you": "Needs you", "principal": "With the Principal", "coming": "Coming to you", "done": "Done today", "now": "Now", "next": "Next"}
NEXT_SHOWN = 10
LINE = {"number": int, "part": str, "text": str, "added": (int, float), "listed": bool}
NO_TITLE = "title not known"
NO_RUN = "merge"  # what `merging.key_of` logs a PR with no run under
BOX = 'Send "Open the box for {}" in the chat, then click your answer.'
DESK = "Needs a desk."
WAITS = {"and", "it", "on", "only", "this", "wait", "waits"}  # what a `Holds up:` line has beside its work items when it says no more
IF_REFUSED = "If the Principal refuses, it needs a desk."
NOTHING = {"needs-you": "Workshop sees nothing here. It can't see each step by hand."}


def plain(text: object) -> str:
    """Words from a person or an agent as one line, with each token hidden. A key can span lines, so it's hidden first."""
    return hide(" ".join(hide(str(text)).split()))


@contextmanager
def locked(engine: Engine) -> Iterator[None]:
    """One writer at a time of the added lines and the page. A tick and a command can both be at it."""
    with (engine.store.root / LOCK).open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        yield


def saved(engine: Engine) -> dict[str, Any]:
    """The added lines. A file that can't be read raises, so nothing is written over it."""
    path = engine.store.root / LINES
    try:
        state = engine.store.read(LINES)
    except (OSError, ValueError) as failed:
        raise ToolError(f"The added lines in {path} can't be read: {failed}") from failed
    if state == {}:
        return {"next": 1, "lines": []}
    sound = isinstance(state, dict) and isinstance(state.get("next"), int) and isinstance(state.get("lines"), list)
    if not (sound and all(asks.sound(line, LINE) and line["part"] in PARTS for line in state["lines"])):
        raise ToolError(f"The added lines in {path} can't be read: it has the wrong shape.")
    return state


def work_item_of(cfg: dict[str, Any], text: str) -> str:
    """The work item an added line is on, as its first word says, or nothing."""
    found = asks.NAMED.match(text)
    ref = found[0].rstrip(".:") if found else ""
    return ref if ref.partition("/")[0] in cfg["repos"] else ""


def standing(engine: Engine, cfg: dict[str, Any], lines: list[dict[str, Any]], runs: list[Run]) -> list[dict[str, Any]]:
    """The lines that stay, as one on a work item goes once that merges or closes. Notes on each whether the backlog has listed it."""
    merged = {url: how for url, how in asks.ended_prs(engine.store).items() if how == "merged"}  # a closed PR ends no live run: page.md
    over = asks.over_by_runs(runs, asks.work_items_of(runs), merged)
    over |= {f"{run.repo}/{run.work_item}" for run in runs if run.outcome == "analysed" and not run.preparing}
    claimed = {f"{run.repo}/{run.work_item}" for run in runs if not (run.preparing and run.stands == "finished")}
    backlog = read_state(engine.store, SNAPSHOT).get("repos", {})
    kept = []
    for line in lines:
        ref = work_item_of(cfg, line["text"])
        repo, _, key = ref.partition("/")
        held = backlog.get(repo, {})
        line["listed"] = line["listed"] or any(item["key"] == key for item in held.get("items", []))
        closed = line["listed"] and ref not in claimed and gate_pick.unlisted(held, key, line["added"])
        if not (ref and (ref in over or closed)):
            kept.append(line)
    return kept


def titles(engine: Engine, runs: list[Run]) -> Callable[[str], str]:
    """A work item with its number and title, from its run's `work-item.md`, else from the saved backlog."""
    listed = {f"{repo}/{item['key']}": item.get("title", "") for repo, held in read_state(engine.store, SNAPSHOT).get("repos", {}).items() for item in held.get("items", [])}

    def label(ref: str) -> str:
        for run in sorted((run for run in runs if f"{run.repo}/{run.work_item}" == ref), key=lambda run: run.preparing):
            try:
                if found := title_in(engine.store.folder(run) / "work-item.md", run.work_item):
                    return f"{ref}: {found}"
            except (OSError, UnicodeError):
                continue  # the backlog may have the title
        return f"{ref}: {listed.get(ref) or NO_TITLE}"

    return label


def way(one: asks.Found) -> str:
    """What to do about a decision at a desk."""
    if one.to_do:
        return one.to_do
    decide = f"workshop decide {one.number}"
    on_it = f"Press {asks.ANSWER_KEY} on {one.ref or 'it'} on the board"
    if one.kind == "merge":
        if not one.head:
            return f"Run `workshop merge {one.url} <commit>` with the commit you checked."
        return f"Press {asks.MERGE_KEY} on it on the board, or run `{decide} 1`."
    if one.kind == "talk" and one.run:
        return f"Run `{decide} talk`, or talk in the herdr workspace {one.run.key}."
    if one.kind == "draft":
        return f"Press {asks.YOUR_REVIEW_KEY} in the workspace of {one.ref}."
    if one.run and one.run.edit_digest:
        return f"{on_it}, or run `workshop {APPLY_EDIT} {one.ref}` in your own terminal."
    takes = one.kind in ("lead", "queue") or one.options or one.cards and one.cards[0].command
    return f"{on_it}, or run `{decide} <choice>`." if takes else f"{on_it}."


def entry(heading: str, *facts: str) -> list[str]:
    """One list item. Each line starts with words of workshop, so none can start a heading or a list item."""
    return [f"- {heading}", *(f"  - {plain(fact)}" for fact in facts if fact)]


def by_hand(engine: Engine, one: asks.Found) -> str:
    """The file with the steps to do before a yes at a gate after the merge, or nothing."""
    after_merge = one.kind == "gate" and one.run and one.run.current and one.run.current["id"] in DATA_GATES
    path = step_file(engine, one.run) if after_merge else None
    return f"Follow the steps in {path} first. " if path else ""


def may_merge(cfg: dict[str, Any], one: asks.Found) -> bool:
    """Whether config leaves the Principal any merge of this PR. The rest of that check asks GitHub."""
    repo = asks.configured(cfg, one.url, one.repo)
    return repo in cfg["repos"] and bool(allowed(cfg, repo, "merge")) and "merge" in acts_of(cfg)


def fits_box(one: asks.Found) -> bool:
    cards = question_guard.gate_cards(one)
    return 0 < len(cards) <= 4 and all(card.options for card in cards)


def only_yours(one: asks.Found) -> bool:
    """A stop that no answer from the Principal clears: docs/reference/operator.md."""
    return bool(one.run) and (one.run.over_budget or one.run.stands == "stop" and (bool(one.run.hooks_pending) or read_only_changed(one.run)))


def send(words: str) -> str:
    return f'Send "{words}" in the chat.'


def step(engine: Engine, cfg: dict[str, Any], one: asks.Found) -> str:
    """Words to send in the chat where the Principal can take them, else what needs a desk: page.md."""
    if one.your_key:
        return f"{DESK} You chose {one.choice}. Press {one.your_key} on {one.ref or 'it'} on the board."
    if one.kind in ("stop", "gate") and one.run and one.run.edit_digest:
        return f"{DESK} Run `workshop {APPLY_EDIT} {one.ref}`."
    if one.kind in ("fix", "respond", "ready"):
        again = "workshop rerequest" in one.to_do
        words = {"fix": "Fix the checks for {}", "respond": "Ask for a new review for {}" if again else "Reply to the review for {}", "ready": "Take {} out of draft"}[one.kind]
        return f"{send(words.format(one.number))} {IF_REFUSED} {one.to_do}"
    steps = by_hand(engine, one)
    gate = one.kind in ("stop", "gate") and bool(one.run) and at_gate(one.run)
    if one.kind in ("queue", "suggestion") or gate and not steps and fits_box(one):
        return BOX.format(one.number)
    if one.kind == "merge" and one.head and may_merge(cfg, one):
        return f"{send(f'Merge {one.number}')} {IF_REFUSED}"
    if one.kind == "lead" or one.kind == "stop" and not gate and not only_yours(one) and (one.options or one.cards and one.cards[0].command):
        picked = all(card.recommended for card in one.cards) if len(one.cards) > 1 else one.picked is not None
        return send(f"{one.number} yes" if picked else f"What are the options for {one.number}?")
    return f"{DESK} {steps}{way(one)}"


def own_work_item(cfg: dict[str, Any], one: asks.Found, runs: list[Run], work_items: dict[str, str]) -> str:
    """The work item the entry is on, or nothing where it is on a PR or a question that has none."""
    delivered = {run.pr: work_items[name(run)] for run in runs if run.pr and not run.on_a_pr}
    if one.kind == "lead":
        named = (ref.rstrip(".:") for ref in asks.NAMED.findall(asks.LINK.sub("", one.holds_up)))
        ref = next((ref for ref in named if ref.partition("/")[0] in cfg["repos"]), "")
        return work_items.get(ref, ref)
    if asks.LINK.fullmatch(one.ref):
        return delivered.get(one.ref, "")
    if one.run and one.run.on_a_pr and one.run.pr not in delivered:
        return ""
    return work_items.get(one.ref, one.ref)


def waits_too(one: asks.Found, own: str, work_items: dict[str, str]) -> str:
    """What waits beyond the work item of the entry. A question keeps its own words where they say more than the work items do."""
    others = [ref for ref in one.holds if ref not in (own, work_items.get(one.ref, one.ref))]
    if one.kind == "red" or one.kind == "lead" and not own:
        return one.holds_up
    if one.kind == "lead":
        named = {ref: work_items.get(ref, ref) for ref in asks.named_in(one.holds_up)}
        known = {ref for ref, work_item in named.items() if work_item in (own, *others)}
        left = asks.NAMED.sub(lambda found: "" if found[0].rstrip(".:") in known else found[0], one.holds_up)
        if set(re.findall(r"\w+", left.lower())) - WAITS:
            more = [ref for ref in others if ref not in named.values()]
            return f"{one.holds_up} Also {', '.join(more)}." if more else one.holds_up
    return ", ".join(others)


def saved_prs(engine: Engine) -> dict[str, dict[str, Any]]:
    return {pr["url"]: pr for pr in read_state(engine.store, SNAPSHOT).get("prs", {}).get("items", [])}


def pr_label(prs: dict[str, dict[str, Any]], repo: str, url: str) -> str:
    pr = prs.get(url, {})
    return f"PR {pr.get('repo') or repo}#{number_of(url)}: {pr.get('title') or NO_TITLE}"


def needs_you(engine: Engine, cfg: dict[str, Any], decisions: list[asks.Found], runs: list[Run], work_items: dict[str, str], label: Callable[[str], str], at: float) -> list[str]:
    found, prs = [], saved_prs(engine)
    for one in decisions:
        ask = "; ".join(part.long_ask or part.ask for part in one.shorts)
        own = own_work_item(cfg, one, runs, work_items)
        url = one.ref if asks.LINK.fullmatch(one.ref) else one.run.pr if one.run and one.run.on_a_pr else ""
        head = label(own) if own else pr_label(prs, one.repo, url) if url else ""
        if one.kind == "queue":
            asked = one.ask.removeprefix("Queue ").removesuffix("?")  # the title its click is tied to: question_guard.md
            head, ask = head if asked == one.ref else asked, "Queue it?"
        holds = waits_too(one, own, work_items)
        links = ", ".join(dict.fromkeys(ref for ref in [one.ref, *one.names] if asks.LINK.fullmatch(ref)))
        found += entry(
            f"**{one.number}.** {plain(head or ask)}",
            f"Ask: {ask}" if head else "",
            f"Do: {step(engine, cfg, one)}",
            f"PR: {links}" if links else "",
            *(f"Background: {fact}" for fact in one.shorts[0].background if one.kind in ("queue", "suggestion")),
            f"Holds up: {holds}" if holds else "",
            *(advice(part) for part in one.shorts if part.reason),
            *asks.advice_of(one, at)[:1],
        )
    return found


def advice(part: short.Short) -> str:
    """The pick by its text, as the page lists no options."""
    text = dict(part.options).get(part.picked, "").rstrip(".")
    return f"Recommendation: {part.picked}. {text}. {part.reason}" if text else f"Recommendation: {part.reason}"


def start_order(engine: Engine, cfg: dict[str, Any]) -> list[str]:
    """Each queued work item with no run, in the order a tick starts them, from the files alone."""
    waiting = [(repo, item["key"]) for repo, item in tonight.in_queue(engine, cfg)]
    placed = sorted(waiting, key=lambda one: engine.queue_place(*one))
    return queue_of(engine, cfg).order([f"{repo}/{key}" for repo, key in placed])


def coming(engine: Engine, cfg: dict[str, Any], decisions: list[asks.Found], work_items: dict[str, str], label: Callable[[str], str], queue: list[str], cant: Callable[[str, object], None]) -> list[str]:
    """The high-risk work items with a go or a merge ahead: those with a run, then the queue in the order it starts. A merge that is asked for now is a decision, so it's left out."""
    place = {ref: at for at, ref in enumerate(queue)}
    asked = {url for one in decisions if one.kind in ("merge", "gate", "stop") for url in one.names}
    high = [one for one in tonight.coming(engine, cfg, cant, built=True) if one.risk == "high" and not (one.pr in asked and [*one.steps] == ["merge"])]
    found = []
    for one in sorted(high, key=lambda one: place.get(one.ref, -1)):
        work_item = work_items.get(one.ref, one.ref)
        found += entry(
            plain(label(work_item)),
            f"Still to come: {one.wants()}" + (f", in the run {one.ref}" if one.ref != work_item else ""),
            f"PR: {one.pr}" if one.pr and "merge" in one.steps else "",
        )
    return found


def merged_since(engine: Engine, events: list[dict[str, Any]], runs: list[Run], work_items: dict[str, str], label: Callable[[str], str]) -> list[tuple[str, str, str]]:
    """Each merge the log or the saved PRs have, once: when, its heading and its link. GitHub's time wins, as a tick can log a merge late."""
    prs = saved_prs(engine)
    merged = read_state(engine.store, MERGED_PRS)
    delivered = {run.pr: name(run) for run in runs if run.pr and not run.on_a_pr}
    no_work_item = {name(run) for run in runs if run.on_a_pr}
    found = {one["pr"] or one["ref"]: one for one in catch_up.merges(events, runs, by_github=True)}
    found |= {url: {"ref": f"{pr['repo']}/{NO_RUN}", "at": pr["merged_at"], "pr": url} for url, pr in prs.items() if url not in found and pr["state"] == "merged" and pr.get("merged_at") and (pr["mine"] or url in merged)}

    def heading(ref: str, url: str) -> str:
        ref = delivered.get(url, ref)
        repo, _, key = ref.partition("/")
        if url and (key == NO_RUN or ref in no_work_item):
            return pr_label(prs, repo, url)
        return label(work_items.get(ref, ref))

    return [(prs.get(one["pr"], {}).get("merged_at") or one["at"], heading(one["ref"], one["pr"]), f"Merged: {one['pr'] or 'its PR is unknown'}") for one in found.values()]


def done(engine: Engine, runs: list[Run], work_items: dict[str, str], label: Callable[[str], str], at: float) -> list[str]:
    """Each merge and each finished analysis since midnight, local time."""
    midnight = datetime.fromtimestamp(at).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    events = catch_up.logged(engine)
    found = merged_since(engine, events, runs, work_items, label)
    found += [(event["at"], label(work_items.get(ref, ref)), "Analysis done") for event in events if event["type"] == "finished" and event.get("pipeline") == "analysis" for ref in [catch_up.ref_of(event)]]
    return [line for when, heading, what in sorted(found, key=lambda one: stamp(one[0])) if stamp(when) >= midnight for line in entry(plain(heading), what)]


def at_work(runs: list[Run], work_items: dict[str, str], label: Callable[[str], str], at: float) -> list[str]:
    """Each run under way, a prepare and one that waits for a time or a free slot too."""
    found = []
    for run in runs:
        if run.stands != "working" or run.your_turn:
            continue
        ref = name(run)
        work_item = work_items.get(ref, ref)
        step = run.current["id"] if run.current else "its end"
        waits = f", waiting for data: {plain(data_line(run, at))}" if run.waits_for_data else f", {where.state(run)}" if run.wake_at or run.queued_at else ""
        found += entry(plain(label(work_item)), f"At {step}{waits}" + (f", in the run {ref}" if ref != work_item else ""), f"Held: {run.held}" if run.held else "")
    return found


def next_up(label: Callable[[str], str], queue: list[str], skipped: dict[str, str], cannot: dict[str, str]) -> list[str]:
    found = []
    for ref in queue[:NEXT_SHOWN]:
        why = skipped.get(ref) or cannot.get(ref, "")
        found += entry(plain(label(ref)), f"Not started: {why}" if why else "")
    left = len(queue) - NEXT_SHOWN
    return found + ([f"- And {left} more."] if left > 0 else [])


def render(engine: Engine, cfg: dict[str, Any], lines: list[dict[str, Any]], runs: list[Run], unread: str) -> str:
    at = engine.clock()
    work_items, label = asks.work_items_of(runs), titles(engine, runs)
    queue, cannot, decisions = start_order(engine, cfg), {}, asks.listing(engine, cfg)

    def cant(ref: str, why: object) -> None:
        cannot[ref] = str(why)

    from ..owners import PERSON, PRINCIPAL  # here, as that file loads this package

    owned = {owner: [one for one in decisions if one.owner == owner] for owner in (PERSON, PRINCIPAL)}
    parts = {
        "needs-you": needs_you(engine, cfg, owned[PERSON], runs, work_items, label, at),
        "principal": needs_you(engine, cfg, owned[PRINCIPAL], runs, work_items, label, at),
        "coming": coming(engine, cfg, decisions, work_items, label, queue, cant),
        "done": done(engine, runs, work_items, label, at),
        "now": at_work(runs, work_items, label, at),
        "next": next_up(label, queue, queue_of(engine, cfg, runs=runs).reasons(read_state(engine.store, "skipped.json")), cannot),
    }
    text = ["# Now and next", "", f"Written {datetime.fromtimestamp(at).astimezone():%Y-%m-%d %H:%M %Z}."]
    if unread:
        text += ["", f"The added lines are left off. {plain(unread)}"]
    for part, title in PARTS.items():
        added = []
        for line in lines:
            if line["part"] == part:
                ref = work_item_of(cfg, line["text"])
                added += entry(f"(line {line['number']}) {plain(line['text'])}", f"Work item {label(ref)}" if ref else "")
        text += ["", f"## {title}", "", *(parts[part] + added or [NOTHING.get(part, "Nothing.")])]
    return "\n".join(text) + "\n"


def write(engine: Engine, cfg: dict[str, Any]) -> Path:
    """Writes the page whole, and takes off each line whose work item has ended."""
    path = engine.store.root / PAGE
    with locked(engine):
        try:
            state, unread = saved(engine), ""
        except ToolError as failed:
            state, unread = {"next": 1, "lines": []}, str(failed)
        runs, before = engine.store.all(), json.dumps(state)
        state["lines"] = standing(engine, cfg, state["lines"], runs)
        if not unread and json.dumps(state) != before:
            engine.store.write(LINES, state)
        write_whole(path, render(engine, cfg, state["lines"], runs, unread))
    return path


def add(engine: Engine, cfg: dict[str, Any], part: str, words: str) -> str:
    if part not in PARTS:
        raise ToolError(f"There's no part `{part}`. Use one of: {', '.join(PARTS)}.")
    text = plain(words)
    if not text:
        raise ToolError("Nothing added, as the line is empty.")
    with locked(engine):
        state = saved(engine)
        if there := next((line for line in state["lines"] if (line["part"], line["text"]) == (part, text)), None):
            return f"Line {there['number']} is there already."
        line = {"number": state["next"], "part": part, "text": text, "added": engine.clock(), "listed": False}
        if not standing(engine, cfg, [line], engine.store.all()):
            raise ToolError(f"{work_item_of(cfg, text)} has merged or closed, so a line on it would go at once. Start the line with other words.")
        engine.store.write(LINES, {"next": state["next"] + 1, "lines": [*state["lines"], line]})
    return f"Added line {line['number']}."


def drop(engine: Engine, number: str) -> str:
    with locked(engine):
        state = saved(engine)
        kept = [line for line in state["lines"] if str(line["number"]) != number]
        if len(kept) == len(state["lines"]):
            there = ", ".join(str(line["number"]) for line in kept)
            raise ToolError(f"There's no line {number}. " + (f"The lines are: {there}." if there else "No line is added."))
        engine.store.write(LINES, state | {"lines": kept})
    return f"Dropped line {number}."


def command(engine: Engine, cfg: dict[str, Any], argv: list[str], locked_by_workshop: Callable) -> None:
    match argv[1:]:
        case []:
            said = ""
        case ["add", part, *words] if words:
            said = add(engine, cfg, part, " ".join(words))
        case ["drop", number]:
            said = drop(engine, number)
        case _:
            raise ToolError('Say `workshop page`, `workshop page add <part> "<text>"` or `workshop page drop <number>`.')
    if said:
        print(said)
    print(write(engine, cfg))


def tick_done(engine: Engine, cfg: dict[str, Any]) -> None:
    write(engine, cfg)


COMMANDS = {"page": Command("page [add <part> <text> | drop <number>]", 0, command, does="What it does: It touches no run. `add` puts a line on the now and next page of the person, and `drop` takes one off. With or without a word, it writes the page again and takes off lines whose work item has ended.\nNext: No run moves.\nUndo: `workshop page drop <number>` for a line you added. Add a dropped line again.")}

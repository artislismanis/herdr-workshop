"""Gives each stretch of the Principal chat its version of each trial, in turn: first_use_trial.md and short_start.md."""

import contextlib
import fcntl
import itertools
import re
import sys
import time
from collections.abc import Iterator, Mapping
from pathlib import Path
from statistics import median
from typing import Any

from .. import cost, transcripts
from ..events import NAME, NUMBER, Event, Field
from ..pipeline import config, config_path, role_settings, state_root
from ..shell import ToolError
from ..store import Store
from . import short_start

STATE = "first-use-trial.json"  # each chat's version and where its stretch began
LOGGED = "principal_stretch"
FACTORS = [("today", "lighter"), ("today", "shorter")]  # the versions of each factor, the first the quickest to turn
TRIALS = {"first_use_trial": "First-use trial", "short_start_trial": "Shorter start trial"}  # the key and title of each factor in `workshop stats`, in the order of FACTORS
WAIT = 3  # seconds, so the load beside the start hook reads what it wrote: short_start.md
NEW_STRETCH = ("startup", "clear", "compact")  # a resume goes on with the same one
FAULTS = (OSError, ValueError, TypeError, KeyError, AttributeError, ToolError)
BLOCKED_BY_HOOK = re.compile(r"^(PreToolUse:\S+ hook error: |Refused: )")  # a hook that denies with no exit code gives its reason alone: first_use_trial.md
FIGURES = {"minutes": "minutes", "calls": "tool calls", "stopped": "first uses stopped", "tokens_start": "tokens at the start", "tokens_end": "tokens at the end", "tokens_reread": "tokens read again", "refused": "calls refused", "taken_back": "commands taken back"}


def _on(cfg: Mapping[str, Any]) -> bool:
    return role_settings(cfg, "principal").get("first_use_trial") is True


def _version(turn: str) -> str:
    """The version of the hook in a turn, which names one version of each factor."""
    return turn.split("+")[0]


def after(last: str, on: tuple[bool, ...] = (True, True)) -> str:
    """The turn that follows `last`. A factor that `last` has no word for was at its first version, and so is one that is off. With the second off, the turn has no word for it."""
    factors = [versions if runs else versions[:1] for versions, runs in zip(FACTORS, on)]
    turns = ["+".join(reversed(one)) for one in itertools.product(*reversed(factors))]
    words = last.split("+")
    words += [versions[0] for versions in FACTORS[len(words):]]
    full = "+".join(word if runs else versions[0] for word, runs, versions in zip(words, on, FACTORS))
    turn = turns[(turns.index(full) + 1) % len(turns)] if last and full in turns else turns[0]
    return turn if all(on[1:]) else _version(turn)


def lighter(cfg: Mapping[str, Any], session: str) -> bool:
    """Whether the hook lets this chat's first use run. With both trials off, the open stretch is dropped, so it logs nothing."""
    store = Store(state_root(), make=False)
    try:
        if not _on(cfg):
            if not short_start.on(cfg):
                store.state_path(STATE).unlink(missing_ok=True)
            return False
        return _version(store.read(STATE).get(session, {}).get("version", "")) == "lighter"
    except FAULTS as failed:
        print(f"workshop: the first-use trial failed, so the hook acts as today: {failed}", file=sys.stderr)
        return False


def session_started(event: Mapping[str, Any]) -> None:
    """At the start of a session of the Principal. A fault is said and no more, as the label check has to stand."""
    try:
        if _turn(config(), event):
            time.sleep(WAIT)
    except FAULTS as failed:
        print(f"workshop label-check: the trial failed: {failed}", file=sys.stderr)


def _turn(cfg: Mapping[str, Any], event: Mapping[str, Any]) -> bool:
    """Ends each open stretch and starts the next. A second chat ends the first one's, which then keeps its version and counts no more. Gives whether it wrote what Claude Code is about to load."""
    session, source = str(event.get("session_id", "")), event.get("source")
    first, short = _on(cfg), short_start.on(cfg)
    if not (first or short):
        store = Store(state_root(), make=False)
        store.state_path(STATE).unlink(missing_ok=True)
        return short_start.end(store, cfg, store.state_path("principal"))
    if source not in NEW_STRETCH and not (source == "resume" and short):
        return False
    store = Store(state_root())
    home = store.state_path("principal")
    with _held(store):
        chats = store.read(STATE)
        mine = chats.get(session, {})
        # A resumed chat keeps the version it had, though its tab may have written the brief anew. So does one whose hook runs twice for one summary.
        if source == "resume" or short and source == "compact" and mine.get("open") and _silent(mine):
            if mine:
                short_start.apply(store, cfg, home, _shorter(mine["version"]), _shorter(after(mine["version"], (first, short))), chats=[Path(mine["transcript"])])
            return bool(mine)
        if mine.get("over"):
            return False
        ended = [chat for chat in chats.values() if chat["open"]]
        new_chat = source == "startup" and session not in chats
        had = mine or next(iter(ended), {})  # a `/clear` stays in its process, so its plugins stay
        chats = {name: chat | {"open": False, "over": name != session} for name, chat in chats.items()}
        store.write(STATE, chats)  # ahead of the events, so a hook killed here loses a stretch and never logs one twice
        for chat in ended:
            _log(store, cfg, chat)
        path = Path(str(event.get("transcript_path", "")))
        start = path.stat().st_size if source == "compact" and path.is_file() else 0
        summary = short and source == "compact"  # its list of skills was built ahead of this hook, for the turn after the one that ended: short_start.md
        version = after(mine["version"] if summary and mine else _last(store), (first, short))
        more: dict[str, Any] = {}
        if short:
            out = short_start.plugins_out(store) if new_chat else had.get("out", False)
            listing = short_start.listing(store)
            following = after(version, (first, short)) if summary else version
            expect = short_start.apply(store, cfg, home, _shorter(version), _shorter(following), chats=[path, *(Path(chat["transcript"]) for chat in ended)])
            if _shorter(version) and not expect["shorter"]:
                version = f"{_version(version)}+today"
            more = {"expect": expect | {"list": listing if summary else short_start.listing(store)}, "out": out, "first_use_off": not first}
            wrote = True
        else:
            wrote = short_start.end(store, cfg, home)
        # Last, so a hook killed above leaves files that the next start puts right.
        store.write(STATE, chats | {session: {"version": version, "transcript": str(path), "start": start, "open": True, "over": False} | more})
    return wrote


def opened(brief: str, goes_on: bool) -> None:
    """A tab of the Principal has written today's brief and settings. With the shorter start on, they become those of its chat ahead of its first load. `goes_on` says it takes up the last chat."""
    try:
        cfg, store = config() if config_path().is_file() else {}, Store(state_root())
        home = store.state_path("principal")
        if not short_start.on(cfg):
            short_start.drop(store, home)
            return
        with _held(store):
            store.write(short_start.STATE, store.read(short_start.STATE) | {"brief": brief})
            chats = store.read(STATE)
            talks = sorted(transcripts.transcripts(home).glob("*.jsonl"), key=lambda path: path.stat().st_mtime)[-1:]
            if goes_on:
                chat = chats.get(talks[0].stem, {}) if talks else {}
                shorter, out = _shorter(chat.get("version", "")), chat.get("out", False)
            else:  # the turn its start hook will take, once it has logged the open stretch
                last = next((chat["version"] for chat in chats.values() if chat["open"] and _event(store, cfg, chat)), _last(store))
                newest = next(reversed(chats.values()), {})
                shorter, out = _shorter(after(last, (_on(cfg), True))), not newest.get("out", True)
            short_start.apply(store, cfg, home, shorter, shorter, out, talks)
    except FAULTS as failed:
        print(f"workshop: the shorter start trial failed, so the Principal may start as today: {failed}", file=sys.stderr)


@contextlib.contextmanager
def _held(store: Store) -> Iterator[None]:
    with store.state_path(STATE).with_suffix(".lock").open("a") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        yield


def _silent(chat: Mapping[str, Any]) -> bool:
    """Whether no model replied in the open stretch of this chat. One that can't be read counts as over."""
    with contextlib.suppress(*FAULTS):
        return not _stretch(Path(chat["transcript"]), chat["start"])
    return False


def _shorter(version: str) -> bool:
    return version.split("+")[1:] == ["shorter"]


def _last(store: Store) -> str:
    return next((one["version"] for one in reversed(store.history()) if one["type"] == LOGGED), "")


def _log(store: Store, cfg: Mapping[str, Any], chat: Mapping[str, Any]) -> None:
    if found := _event(store, cfg, chat):
        store.note(
            "workshop", "lead", "principal_stretch", version=found["version"], minutes=found["minutes"], calls=found["calls"], stopped=found["stopped"],
            tokens_start=found["tokens_start"], tokens_end=found["tokens_end"], tokens_reread=found["tokens_reread"], refused=found["refused"], taken_back=found["taken_back"], plugins_out=found.get("plugins_out", False), first_use_off=found.get("first_use_off", False),
        )


def _event(store: Store, cfg: Mapping[str, Any], chat: Mapping[str, Any]) -> dict[str, Any]:
    """The fields of the event for a chat's stretch, or nothing where it logs none."""
    try:
        found = _stretch(Path(chat["transcript"]), chat["start"])
        if not found:
            return {}
        if _version(chat["version"]) == "lighter" and not _on(cfg):  # the hook has acted as today since that trial went off
            return {}
        more = {}
        if expect := chat.get("expect"):
            out = short_start.loaded(Path(chat["transcript"]), found["first"], store.state_path("principal"), expect, chat["out"])
            if out is None:
                print("workshop label-check: what loaded isn't what the shorter start trial wrote, or can't be told, so the stretch isn't logged", file=sys.stderr)
                return {}
            more = {"plugins_out": out, "first_use_off": chat["first_use_off"]}
    except FAULTS as failed:
        print(f"workshop label-check: a stretch of the trial can't be read, so it isn't logged: {failed}", file=sys.stderr)
        return {}
    return {"version": chat["version"], **{name: found[name] for name in FIGURES}, **more}


def _lines(path: Path, start: int) -> list[dict[str, Any]]:
    """The chat's own lines of the stretch that began at `start`. Claude Code can write the line of a summary before or after the hook runs, so it is the last part between two such lines that has a reply."""
    parts: list[list[dict[str, Any]]] = [[]]
    for entry in transcripts.entries(path, start=start):
        if entry.get("subtype") == "compact_boundary":
            parts.append([])
        elif not entry.get("isSidechain"):
            parts[-1].append(entry)
    return next((part for part in reversed(parts) if any(map(_reply, part))), [])


def _reply(entry: Mapping[str, Any]) -> dict[str, Any]:
    """The model's reply on this line, or nothing."""
    message = transcripts.fields(entry.get("message"))
    real = entry.get("type") == "assistant" and message.get("model") != cost.SYNTHETIC and "id" in message and isinstance(message.get("usage"), dict)
    return message if real else {}


def _stretch(path: Path, start: int) -> dict[str, Any]:
    """The figures of one stretch, or nothing where no model replied. None of them holds text of the chat."""
    from . import first_use  # here, as that file imports this one

    lines = _lines(path, start)
    replies = {reply["id"]: reply for reply in map(_reply, lines) if reply}  # one reply can span lines, and the last has its final count
    if not replies:
        return {}
    calls: dict[str, str] = {}  # each call's command, by its id
    errors: dict[str, str] = {}
    results = set()
    for entry in lines:
        for block in transcripts.blocks(entry):
            if entry.get("type") == "assistant" and block.get("type") == "tool_use":
                calls[str(block.get("id"))] = str(transcripts.fields(block.get("input")).get("command", ""))
            elif entry.get("type") == "user" and block.get("type") == "tool_result":
                results.add(str(block.get("tool_use_id")))
                if block.get("is_error"):
                    errors[str(block.get("tool_use_id"))] = transcripts.plain(block.get("content"))
    hook_said = re.compile(rf"^PreToolUse:\S+ hook error: \[[^\n]*?\]: {re.escape(first_use.OPENING)}")
    stopped = {call for call, said in errors.items() if call in calls and hook_said.match(said)}
    refused = {call for call, said in errors.items() if call in calls and (BLOCKED_BY_HOOK.match(said) or any(wording.match(said) for wording in transcripts.DENIALS.values()))} - stopped
    ran = (command for call, command in calls.items() if call in results - stopped - refused)
    times = [at for entry in lines if (at := transcripts.when(entry)) is not None]
    held = [cost.input_tokens(reply) for reply in replies.values()]
    return {
        "first": next(iter(replies)),
        "minutes": round((max(times) - min(times)) / 60, 1) if times else 0,
        "calls": len(calls),
        "stopped": len(stopped),
        "tokens_start": held[0],
        "tokens_end": held[-1],
        "tokens_reread": sum(reply["usage"].get("cache_read_input_tokens", 0) for reply in replies.values()),
        "refused": len(refused),
        "taken_back": sum("workshop" in command and any(map(_takes_back, first_use._calls(command))) for command in ran),
    }


def _takes_back(words: list[str]) -> bool:
    if words[1:2] in (["--help"], ["-h"]):
        return False
    return words[:1] in (["drop"], ["merge-cancel"]) or words[:2] in (["hold", "off"], ["ask", "drop"], ["page", "drop"], ["workstream", "off"]) or words[:1] == ["note"] and "--stop" in words


def figures(events: list[dict[str, Any]], factor: int = 0) -> dict[str, dict[str, Any]]:
    """The median of each figure for each version of one factor, or nothing with no stretch logged for it. The first factor leaves out each stretch that ran while it was off."""
    logged = [(words[factor], one) for one in events if one["type"] == LOGGED and len(words := one["version"].split("+")) > factor and (factor or not one.get("first_use_off"))]
    if not logged:
        return {}
    found = {}
    for version in FACTORS[factor]:
        mine = [one for word, one in logged if word == version]
        ratios = [one["calls"] * 10_000 / grew for one in mine if (grew := one["tokens_end"] - one["tokens_start"]) > 0]
        found[version] = {"stretches": len(mine), **{name: median(one[name] for one in mine) if mine else None for name in FIGURES}, "calls_per_10k": round(median(ratios), 2) if ratios else None}
    return found


def stats_figures(events: list[dict[str, Any]]) -> dict[str, Any]:
    return {key: found for factor, key in enumerate(TRIALS) if (found := figures(events, factor))}


def stats_lines(events: list[dict[str, Any]]) -> list[str]:
    rows = {"stretches": "stretches", **FIGURES, "calls_per_10k": "calls per 10,000 tokens grown"}
    lines = []
    for factor, title in enumerate(TRIALS.values()):
        if not (found := figures(events, factor)):
            continue
        lines += [f"{title}, the median for a stretch:", f"  {'':30}" + "".join(f"{version:>14}" for version in found)]
        for name, label in rows.items():
            said = ("-" if one[name] is None else f"{one[name]:,.2f}".rstrip("0").rstrip(".") for one in found.values())
            lines.append(f"  {label:30}" + "".join(f"{value:>14}" for value in said))
    return lines


EVENTS = {
    LOGGED: Event(
        "2026-12-29",
        "A stretch of the Principal chat ended while [the first-use trial](../../plugins/workshop/workshop/features/first_use_trial.md) or [the shorter start](../../plugins/workshop/workshop/features/short_start.md) was on. A stretch is the part between two summaries. Logged under `workshop` and `lead`, with no text of the chat.",
        {
            "version": Field("`today` or `lighter`. With the shorter start on, then `+today` or `+shorter`", mark=NAME),
            "minutes": Field("from the first line of the stretch to its last", mark=NUMBER),
            "calls": Field("the tool calls of the chat itself, its helpers' left out", mark=NUMBER),
            "stopped": Field("the calls the first-use hook stopped", mark=NUMBER),
            "tokens_start": Field("the input of the first model reply, cached input included", mark=NUMBER),
            "tokens_end": Field("the input of the last one", mark=NUMBER),
            "tokens_reread": Field("the cached input that all the replies read, added up", mark=NUMBER),
            "refused": Field("the calls a deny rule, auto mode or a hook before the call blocked, less those in `stopped`", mark=NUMBER),
            "taken_back": Field("the calls that ran `drop`, `merge-cancel`, `hold off`, `ask drop`, `page drop`, `workstream off` or `note --stop`", mark=NUMBER),
        },
        {
            "plugins_out": Field("whether the skills of whole plugins were out of that chat, by the shorter start", "2026-12-29", mark=NUMBER),
            "first_use_off": Field("whether the first-use trial was off, so its figures leave the stretch out", "2026-12-29", mark=NUMBER),
        },
    ),
}

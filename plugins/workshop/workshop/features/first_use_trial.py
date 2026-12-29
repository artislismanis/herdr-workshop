"""Gives each stretch of the Principal chat one of two versions of the first-use hook, in turn: first_use_trial.md."""

import fcntl
import itertools
import re
import sys
from collections.abc import Mapping
from pathlib import Path
from statistics import median
from typing import Any

from .. import cost, transcripts
from ..events import NAME, NUMBER, Event, Field
from ..pipeline import config, role_settings, state_root
from ..shell import ToolError
from ..store import Store

STATE = "first-use-trial.json"  # each chat's version and where its stretch began
LOGGED = "principal_stretch"
FACTORS = [("today", "lighter")]  # the versions of each factor, the first the quickest to turn
NEW_STRETCH = ("startup", "clear", "compact")  # a resume goes on with the same one
FAULTS = (OSError, ValueError, TypeError, KeyError, AttributeError, ToolError)
BLOCKED_BY_HOOK = re.compile(r"^(PreToolUse:\S+ hook error: |Refused: )")  # a hook that denies with no exit code gives its reason alone: first_use_trial.md
FIGURES = {"minutes": "minutes", "calls": "tool calls", "stopped": "first uses stopped", "tokens_start": "tokens at the start", "tokens_end": "tokens at the end", "tokens_reread": "tokens read again", "refused": "calls refused", "taken_back": "commands taken back"}


def _on(cfg: Mapping[str, Any]) -> bool:
    return role_settings(cfg, "principal").get("first_use_trial") is True


def _version(turn: str) -> str:
    """The version of the hook in a turn, which names one version of each factor."""
    return turn.split("+")[0]


def after(last: str) -> str:
    """The turn that follows `last`. A factor that `last` has no word for was at its first version."""
    turns = ["+".join(reversed(one)) for one in itertools.product(*reversed(FACTORS))]
    words = last.split("+")
    full = "+".join([*words, *(versions[0] for versions in FACTORS[len(words):])])
    return turns[(turns.index(full) + 1) % len(turns)] if full in turns else turns[0]


def lighter(cfg: Mapping[str, Any], session: str) -> bool:
    """Whether the hook lets this chat's first use run. With the trial off, the open stretch is dropped, so it logs nothing."""
    store = Store(state_root(), make=False)
    try:
        if not _on(cfg):
            store.state_path(STATE).unlink(missing_ok=True)
            return False
        return _version(store.read(STATE).get(session, {}).get("version", "")) == "lighter"
    except FAULTS as failed:
        print(f"workshop: the first-use trial failed, so the hook acts as today: {failed}", file=sys.stderr)
        return False


def session_started(event: Mapping[str, Any]) -> None:
    """At the start of a session of the Principal. A fault is said and no more, as the label check has to stand."""
    try:
        _turn(config(), event)
    except FAULTS as failed:
        print(f"workshop label-check: the first-use trial failed: {failed}", file=sys.stderr)


def _turn(cfg: Mapping[str, Any], event: Mapping[str, Any]) -> None:
    """Ends each open stretch and starts the next. A second chat ends the first one's, which then keeps its version and counts no more."""
    session, source = str(event.get("session_id", "")), event.get("source")
    if not _on(cfg):
        Store(state_root(), make=False).state_path(STATE).unlink(missing_ok=True)
        return
    if source not in NEW_STRETCH:
        return
    store = Store(state_root())
    with store.state_path(STATE).with_suffix(".lock").open("a") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        chats = store.read(STATE)
        if chats.get(session, {}).get("over"):
            return
        ended = [chat for chat in chats.values() if chat["open"]]
        chats = {name: chat | {"open": False, "over": name != session} for name, chat in chats.items()}
        store.write(STATE, chats)  # ahead of the events, so a hook killed here loses a stretch and never logs one twice
        for chat in ended:
            _log(store, chat)
        path = Path(str(event.get("transcript_path", "")))
        start = path.stat().st_size if source == "compact" and path.is_file() else 0
        last = next((one["version"] for one in reversed(store.history()) if one["type"] == LOGGED), "")
        store.write(STATE, chats | {session: {"version": after(last), "transcript": str(path), "start": start, "open": True, "over": False}})


def _log(store: Store, chat: Mapping[str, Any]) -> None:
    try:
        found = _stretch(Path(chat["transcript"]), chat["start"])
    except FAULTS as failed:
        print(f"workshop label-check: a stretch of the first-use trial can't be read, so it isn't logged: {failed}", file=sys.stderr)
        return
    if found:
        store.note(
            "workshop", "lead", "principal_stretch", version=chat["version"], minutes=found["minutes"], calls=found["calls"], stopped=found["stopped"],
            tokens_start=found["tokens_start"], tokens_end=found["tokens_end"], tokens_reread=found["tokens_reread"], refused=found["refused"], taken_back=found["taken_back"],
        )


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


def figures(events: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The median of each figure for each version, or nothing with no stretch logged."""
    logged = [one for one in events if one["type"] == LOGGED]
    if not logged:
        return {}
    found = {}
    for version in FACTORS[0]:
        mine = [one for one in logged if _version(one["version"]) == version]
        ratios = [one["calls"] * 10_000 / grew for one in mine if (grew := one["tokens_end"] - one["tokens_start"]) > 0]
        found[version] = {"stretches": len(mine), **{name: median(one[name] for one in mine) if mine else None for name in FIGURES}, "calls_per_10k": round(median(ratios), 2) if ratios else None}
    return found


def stats_figures(events: list[dict[str, Any]]) -> dict[str, Any]:
    return {"first_use_trial": found} if (found := figures(events)) else {}


def stats_lines(events: list[dict[str, Any]]) -> list[str]:
    if not (found := figures(events)):
        return []
    rows = {"stretches": "stretches", **FIGURES, "calls_per_10k": "calls per 10,000 tokens grown"}
    lines = ["First-use trial, the median for a stretch:", f"  {'':30}" + "".join(f"{version:>14}" for version in found)]
    for name, label in rows.items():
        said = ("-" if one[name] is None else f"{one[name]:,.2f}".rstrip("0").rstrip(".") for one in found.values())
        lines.append(f"  {label:30}" + "".join(f"{value:>14}" for value in said))
    return lines


EVENTS = {
    LOGGED: Event(
        "2026-12-29",
        "A stretch of the Principal chat ended while [the first-use trial](../../plugins/workshop/workshop/features/first_use_trial.md) was on. A stretch is the part between two summaries. Logged under `workshop` and `lead`, with no text of the chat.",
        {
            "version": Field("`today` or `lighter`", mark=NAME),
            "minutes": Field("from the first line of the stretch to its last", mark=NUMBER),
            "calls": Field("the tool calls of the chat itself, its helpers' left out", mark=NUMBER),
            "stopped": Field("the calls the first-use hook stopped", mark=NUMBER),
            "tokens_start": Field("the input of the first model reply, cached input included", mark=NUMBER),
            "tokens_end": Field("the input of the last one", mark=NUMBER),
            "tokens_reread": Field("the cached input that all the replies read, added up", mark=NUMBER),
            "refused": Field("the calls a deny rule, auto mode or a hook before the call blocked, less those in `stopped`", mark=NUMBER),
            "taken_back": Field("the calls that ran `drop`, `merge-cancel`, `hold off`, `ask drop`, `page drop`, `workstream off` or `note --stop`", mark=NUMBER),
        },
    ),
}

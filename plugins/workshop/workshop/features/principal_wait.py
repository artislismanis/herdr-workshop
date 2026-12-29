"""`workshop wait` waits with no model until something needs the Principal or a Lead, prints that and ends: principal_wait.md."""

import json
import os
import re
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from .. import cost, features, transcripts, updates, workstream_lead, workstreams
from ..engine import Engine
from ..launch import config, config_path
from ..merging import left_to_person, principal_hold
from ..reason_codes import FRESH_READ, read_waits
from ..shell import ToolError
from ..store import Run
from ..tools import HANDED_ON, handover
from . import Command, asks, focus

USAGE = "Usage: workshop wait [<repo>/<key>] [--running]"
EVERY, PAUSE, QUIET = 5 * 60, 5, 30 * 60  # seconds between looks, between reads of the log, and before a thing is told again
FULL = 300_000  # tokens of context past which the Principal or a Lead starts a fresh chat. Both briefs name it
TALK = 30 * 60  # seconds after the person last wrote in the chat in which it isn't restarted
COUNT = re.compile(r"(?<![\w/#.-])\d+(?:\.\d+)?(?!\.?\w|[-/])")  # never the number in a work item, a PR or a version
NUMBERED = re.compile(r"(?<!\S)[^\s/]*\d[^\s/]*(?!\S)")  # any word with a digit, such as the id of a failed request, but no path or work item
COUNTED = ("base_red", "write_gave_up")  # the events whose text is a fault. A number in what an agent or a person wrote makes it another thing
# The checks that never name a work item, so a Lead isn't told that one can't be read.
OVERALL = ("stale_tick", "red_base", "rework", "cap", "load_high", "not_installed", "old_plugins", "queue", "free_slot")


def quoted(text: str) -> str:
    """What an agent or a person wrote, on one line. A quote inside it can't end it: "Quotes mark text from an agent" in principal_wait.md."""
    return json.dumps(" ".join(text.split()), ensure_ascii=False)


def told_of(engine: Engine, event: dict[str, Any], lead: bool = False) -> str:
    """What to tell of an event, or nothing. Any event not named here is quiet. A Lead hears nothing of what only the Principal can do."""
    ref, kind = f"{event['repo']}/{event['key']}", event.get("held_as", event["type"])
    if kind in ("wait", "hold_ended") and still(engine, event, "wait"):
        if not for_principal(engine, event):
            said = f"{ref} waits for the person: {quoted(event['reason'])}"
        elif lead:
            return ""
        else:
            said = f"{ref} waits at a gate you can settle: {quoted(event['reason'])}. `workshop prove {ref}` lists its steps, and takes a proof of each."
    elif kind == "data_in" and not lead and still(engine, event, "working"):
        said = f"{ref}: the data is in for its `Measure:` steps: {quoted(' '.join(event['steps']))}. Read each figure, then run `workshop figure {ref} <figure> met|missed`, with a pair for each step."
    elif kind == "stop" and event.get("reason_code") == FRESH_READ and (reason := advice_of(engine, event)):  # the Operator never looks at one
        said = f"{ref} is stopped after a fresh read, for you to pick: {quoted(reason)}"
    elif kind == "operator_left" and still(engine, event, "stop"):  # a question it left has woken the chat already
        said = f"{ref} is stopped, and the Operator left it: {quoted(event['suggest']) if event['suggest'] else 'it suggests nothing'}"
    elif kind == "base_red":
        said = f"{event['repo']}: the base is red after the merge of {event['pr']}: {', '.join(event['checks'])}"
    elif kind == "write_gave_up":
        said = f"{ref}: workshop gave up on a {event['write']} for its work item: {quoted(event['reason'])}"
    elif kind == "board_error":
        said = f"The board saved a new error in {event['file']}: {quoted(event['error'])}"
    elif kind == "decided" and event["via"] != "chat":  # the Principal sent an answer given in the chat
        said = f"{ref}: the person answered {quoted(event['ask'])} with {quoted(event['choice'])}"
    elif kind == "private_fault" and not lead:
        said = f"{ref}: a new entry is on the private list, which has {event['open']} open from this run. Read it with `workshop private-faults`, and write no word of it where others can read."
    else:
        return ""
    return " ".join(said.split())


def still(engine: Engine, event: dict[str, Any], status: str) -> bool:
    """Whether the run is where the event left it, as it can have moved on before the next wait. One that can't be read counts, as nothing says it moved."""
    try:
        return engine.store.load(event["repo"], event["key"]).stands == status
    except focus.BROKEN:
        return True


def advice_of(engine: Engine, event: dict[str, Any]) -> str:
    """What a fresh read came to, or nothing where the run has moved on. It's read from the run, as the event leaves it out after a denied command."""
    try:
        run = engine.store.load(event["repo"], event["key"])
    except focus.BROKEN:
        return event["reason"]
    return run.reason if read_waits(run) else ""


def for_principal(engine: Engine, event: dict[str, Any]) -> bool:
    try:
        return engine.store.load(event["repo"], event["key"]).for_principal
    except focus.BROKEN:
        return False  # it goes to the person where nothing says otherwise


def names(engine: Engine, name: str) -> set[str]:
    """The runs and PRs of a workstream, as a line writes them."""
    work_items = [t["work_item"].partition("/") for t in engine.store.read(f"{workstreams.FOLDER}/{name}/record.json")["work_items"]]
    runs = [(repo, f"{mark}{key}") for repo, _, key in work_items for mark in ("", "prep-", "check-")]
    saved: list[Run] = [engine.store.load(*run) for run in runs if engine.store.exists(*run)]
    return {f"{repo}/{key}" for repo, key in runs} | {run.pr for run in saved if run.pr}


def concerns(text: str, ours: set[str]) -> bool:
    return any(re.search(rf"(?<![\w/.-]){re.escape(name)}(?![\w/-])", text) for name in ours)


def person_only(engine: Engine, cfg: dict[str, Any], line: dict[str, Any]) -> bool | None:
    """Whether the line is on a checked and green PR that only the person can merge, or None where that can't be read."""
    try:
        return line["check"] == "ready" and not line["unread"] and left_to_person(engine, cfg, line["text"].split()[0])
    except focus.BROKEN:
        return None


def shared_held(engine: Engine, cfg: dict[str, Any], line: dict[str, Any]) -> bool:
    """Whether the line is on a green PR with a shared hold, which gets no line until that clears. A hold that can't be read keeps the line."""
    try:
        return line["check"] == "ready" and not line["unread"] and bool(principal_hold(engine, cfg, line["text"].split()[0]))
    except focus.BROKEN:
        return False


def looked(engine: Engine, cfg: dict[str, Any], name: str, state: dict[str, Any]) -> Iterator[tuple[str, str]]:
    """What the focus checks say now, each with what makes two lines the same thing. It adds what is told only once to `once` in the state."""
    engine.tools.cool()
    cfg = config() if config_path().exists() else cfg  # it can have changed since the wait began
    if bad := features.bad_settings(cfg):
        raise ToolError(f"{config_path()}: {bad}")
    unread = [cannot for check, cannot in focus.CHECKS if check.__name__ not in OVERALL]
    ours = names(engine, name) if name else set()
    for line in focus.report(engine, cfg)["lines"]:
        text = line["text"]
        if not name or (any(cannot in text for cannot in unread) if line["unread"] else concerns(text, ours)):
            what = f"{line['check']} {(NUMBERED if line['unread'] else COUNT).sub('N', text)}"
            if line["check"] == "stale_tick" and not line["unread"]:
                what = line["check"]  # one thing, whatever its last error says
            if what not in state["told"] and shared_held(engine, cfg, line):
                continue
            if what not in state["told"] and (only := person_only(engine, cfg, line)) is not False:
                if text in state["once"]:  # the text holds the PR and its head
                    continue
                if only:
                    state["once"].append(text)
            yield what, text


def logged(engine: Engine, events: list[Any], name: str) -> Iterator[tuple[str, str]]:
    ours = names(engine, name) if name and events else set()
    for event in events:
        if isinstance(event, dict) and (not name or f"{event.get('repo')}/{event.get('key')}" in ours) and (text := told_of(engine, event, bool(name))):
            own = f" {event['number']} {event['at']}" if event["type"] == "private_fault" else ""  # two entries can read alike, and each is told
            yield f"{event['type']}{own} {COUNT.sub('N', text) if event['type'] in COUNTED else text}", text


def held(home: Path) -> int:
    """The tokens the chat in `home` holds: the input of its last turn. Without the chat's id, the last chat written to."""
    folder = transcripts.transcripts(home)
    mine = folder / f"{os.environ.get('CLAUDE_CODE_SESSION_ID', '')}.jsonl"
    chat = mine if mine.is_file() else max(folder.glob("*.jsonl"), key=lambda path: path.stat().st_mtime, default=None)
    sizes = [size for _, message in transcripts.turns(chat) if (size := cost.input_tokens(message))] if chat else []
    return sizes[-1] if sizes else 0


def keep_chat(engine: Engine, home: Path) -> str:
    """Why the chat in `home` isn't to be restarted now, or nothing: "A fresh chat past 300,000 tokens" in principal_wait.md."""
    try:
        spoke = transcripts.spoke_at(transcripts.transcripts(home), HANDED_ON.format(handover()), replied=False)
        if engine.clock() - spoke < TALK:
            return f"the person wrote in this chat in the last {TALK // 60} minutes"
        return "a question from `workshop ask` is open" if asks.open_question(engine.store) else ""
    except focus.BROKEN as failed:
        raise ToolError(f"Can't tell whether this chat can restart: {failed}") from failed


def full(engine: Engine, home: Path, name: str) -> list[str]:
    try:
        tokens = held(home)
    except OSError as failed:
        return [f"Can't tell how much this chat holds: {failed}"]
    if tokens <= FULL:
        return []
    try:
        if keep_chat(engine, home):
            return []
    except ToolError as failed:
        return [str(failed)]
    start = "ask the person to close this tab and open the Lead again" if name else "run `workshop lead --fresh`"
    return [f"This chat holds {tokens:,} tokens, over {FULL:,}. Write {handover(name or 'lead')}, then {start}"]


def wait(engine: Engine, cfg: dict[str, Any], name: str, file: str) -> None:
    store, log = engine.store, engine.store.log
    me = {"pid": os.getpid(), "began": transcripts.started(os.getpid())}
    version = store.read(updates.INSTALLED_STATE).get("commit")
    state = {"read": len(log.read()), "looked": -EVERY, "told": {}, "once": []} | store.read(file) | me
    store.write(file, state)

    def newest() -> bool:
        return {key: store.read(file).get(key) for key in me} == me

    while newest():
        if store.read(updates.INSTALLED_STATE).get("commit") != version:
            os.execv(sys.executable, [sys.executable, *sys.orig_argv[1:]])  # the same wait on the new code, which wakes no model
        now, found = engine.clock(), []
        state["told"] = {what: at for what, at in state["told"].items() if 0 <= now - at < QUIET}
        try:
            events = log.read()
            found += logged(engine, events[state["read"]:], name)
            state["read"] = len(events)
        except focus.BROKEN as failed:  # the same events are read again on the next pass
            found.append(("unread log", f"Can't tell what was logged: {failed}"))
        if due := not 0 <= now - state["looked"] < EVERY:
            state["looked"] = now
            try:
                found += looked(engine, cfg, name, state)
            except focus.BROKEN as failed:
                found.append(("unread look", f"Can't tell what needs you: {failed}"))
        new = {what: text for what, text in found if what not in state["told"]}
        state["told"] |= dict.fromkeys(new, now)
        if not newest():  # one began during the look, which can take long, and tells all this itself
            break
        if due or new:
            store.write(file, state)
        if new:
            print("\n".join([*new.values(), *full(engine, store.state_path("principal") / name, name)]))
            return
        time.sleep(PAUSE)
    print("A newer `workshop wait` has taken over from this one.")


def command(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> None:
    words = [word for word in argv[1:] if word != "--running"]
    if len(words) > 1 or words and words[0].startswith("-"):
        raise ToolError(USAGE)
    name = ""
    if words and not (name := workstreams.find(engine.store, ref := workstream_lead._ref(cfg, words[0]))[0]):
        raise ToolError(f"{ref} is in no workstream.")
    file = f"wait-{name or 'principal'}.json"
    if "--running" not in argv:
        return wait(engine, cfg, name, file)
    state = engine.store.read(file)
    print("The wait runs." if state and transcripts.started(state["pid"]) == state["began"] else "No wait runs.")


COMMANDS = {"wait": Command("wait [<repo>/<key>] [--running]", 0, command, does="What it does: It touches no run. It waits until something needs the Principal or a Lead, then prints that. A wait that runs already for the same chat ends.\nNext: No run moves.\nUndo: Stop the command. Start it again to wait on.")}

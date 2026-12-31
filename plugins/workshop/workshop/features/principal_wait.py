"""`workshop wait` waits with no model until something needs the Principal or a Lead, prints that and ends: principal_wait.md."""

import json
import os
import re
import sys
import time
from collections.abc import Callable, Iterator
from copy import copy
from functools import cache
from pathlib import Path
from typing import Any

from .. import cost, features, owners, stops, transcripts, updates, workstream_lead, workstreams
from ..boardview import ago
from ..engine import Engine
from ..launch import config, config_path
from ..merging import left_to_person, principal_hold
from ..reason_codes import FRESH_READ, read_waits
from ..shell import ToolError
from ..store import Run, stamp
from ..tools import HANDED_ON, handover
from . import Command, asks, focus

USAGE = "Usage: workshop wait [<repo>/<key>] [--running]"
EVERY, PAUSE, QUIET = 5 * 60, 5, 30 * 60  # seconds between looks, between reads of the log, and at least between two tellings of one thing
FULL = 300_000  # tokens of context past which the Principal or a Lead starts a fresh chat. Both briefs name it
TALK = 30 * 60  # seconds after the person last wrote in the chat in which it isn't restarted
COUNT = re.compile(r"(?<![\w/#.:-])\d+(?:\.\d+)?(?!\.?\w|[-/])")  # never the number in a work item, a PR or a version
NUMBERED = re.compile(r"(?<!\S)[^\s/]*\d[^\s/]*(?!\S)")  # any word with a digit, such as the id of a failed request, but no path or work item
COUNTED = ("base_red", "write_gave_up")  # the events whose text is a fault. A number in what an agent or a person wrote makes it another thing
# The checks that never name a work item, so a Lead isn't told that one can't be read.
OVERALL = ("stale_tick", "red_base", "rework", "cap", "load_high", "not_installed", "not_uploaded", "old_plugins", "queue", "free_slot")
MORE_IS_WORSE = ("rework", "cap", "growing")  # a standing line of these wakes again as its count goes up
SEND_BACKS = (3, 5)  # the counts of send-backs that wake again
TIMED = ("top", "stopped", "lost", "quiet", "held", "slow_step")  # their minutes say when the thing began
MINUTES = re.compile(r"(\d+) minutes")


def quoted(text: str) -> str:
    """What an agent or a person wrote, on one line. A quote inside it can't end it: "Quotes mark text from an agent" in principal_wait.md."""
    return json.dumps(" ".join(text.split()), ensure_ascii=False)


def told_of(engine: Engine, event: dict[str, Any], lead: bool = False) -> str:
    """What to tell of an event, or nothing. Any event not named here is quiet. A Lead hears nothing of what only the Principal can do."""
    ref, kind = f"{event['repo']}/{event['key']}", event.get("held_as", event["type"])
    if kind in ("wait", "hold_ended") and still(engine, event, "wait"):
        if not (run := principals(engine, event)):
            said = f"{ref} waits for the person: {quoted(event['reason'])}"
        elif lead:
            return ""
        elif run.for_principal:
            said = f"{ref} waits at a gate you can settle: {quoted(event['reason'])}. `workshop prove {ref}` lists its steps, and takes a proof of each."
        else:
            said = f"{ref} waits for you to settle: {quoted(event['reason'])}. Settle it with {stops.ways(engine, run)}."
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


def principals(engine: Engine, event: dict[str, Any]) -> Run | None:
    """The run of a wait, where the Principal settles it."""
    try:
        run = engine.store.load(event["repo"], event["key"])
        return run if owners.principals_now(engine, run) else None
    except focus.BROKEN:
        return None  # it goes to the person where nothing says otherwise


def names(engine: Engine, name: str) -> set[str]:
    """The runs and PRs of a workstream, as a line writes them."""
    work_items = [t["work_item"].partition("/") for t in engine.store.read(f"{workstreams.FOLDER}/{name}/record.json")["work_items"]]
    runs = [(repo, f"{mark}{key}") for repo, _, key in work_items for mark in ("", "prep-", "check-")]
    saved: list[Run] = [one for run in runs if (one := engine.store.peek(*run))]
    return {f"{repo}/{key}" for repo, key in runs} | {run.pr for run in saved if run.pr}


def concerns(text: str, ours: set[str]) -> bool:
    return any(re.search(rf"(?<![\w/.-]){re.escape(name)}(?![\w/-])", text) for name in ours)


def person_only(engine: Engine, cfg: dict[str, Any], line: dict[str, Any]) -> bool | None:
    """Whether the line is on a checked and green PR that only the person can merge, or None where that can't be read."""
    try:
        return line["check"] == "ready" and not line["unread"] and left_to_person(engine, cfg, line["text"].split()[0])
    except focus.BROKEN:
        return None


def shared_held(engine: Engine, cfg: dict[str, Any], line: dict[str, Any], read: dict[str, Callable]) -> bool:
    """Whether the line is on a green PR with a shared hold, which gets no line until that clears. A hold that can't be read keeps the line."""
    try:
        return line["check"] == "ready" and not line["unread"] and bool(principal_hold(reading_once(engine, read), cfg, line["text"].split()[0]))
    except focus.BROKEN:
        return False


def reading_once(engine: Engine, read: dict[str, Callable]) -> Engine:
    """`engine` that asks GitHub once what a PR lands with and closes, as a standing line is looked at every 5 minutes."""
    if not read:
        read |= {name: cache(lambda url, name=name: getattr(engine.tools, name)(url)) for name in ("open_below", "closes", "head_branch")}
    near = copy(engine)
    near.tools = copy(engine.tools)
    vars(near.tools).update(read)
    return near


def severity(line: dict[str, Any]) -> int:
    """How bad a line is. A line wakes the chat again once this passes the figure it was told at. A `ready` line the Principal can act on is 1."""
    check = line["check"]
    if line["unread"]:
        return 0
    if check == "ready":
        return 1
    if check not in (*MORE_IS_WORSE, "send_backs") or not (found := COUNT.search(line["text"])):
        return 0
    count = int(found[0])
    return sum(count >= mark for mark in SEND_BACKS) if check == "send_backs" else count


def began_since(line: dict[str, Any], now: float, at: float) -> bool:
    """Whether the minutes in the line show that its thing began after `at`, so it went and came back with no look between."""
    found = line["check"] in TIMED and not line["unread"] and MINUTES.search(line["text"])
    return bool(found) and now - (int(found[1]) + 1) * 60 >= at


def looked(engine: Engine, cfg: dict[str, Any], name: str, state: dict[str, Any], read: dict[str, dict[str, Callable]]) -> Iterator[tuple[str, str]]:
    """Each line of the focus checks that wakes the chat, with what makes two lines the same thing.

    `standing` in the state has how bad each told line was, or None once a look no longer prints it. `once` has each `ready` line for the person alone.
    """
    engine.tools.cool()
    cfg = latest(cfg)
    if bad := features.bad_settings(cfg):
        raise ToolError(f"{config_path()}: {bad}")
    unread = [cannot for check, cannot in focus.CHECKS if check.__name__ not in OVERALL]
    ours = names(engine, name) if name else set()
    lines = focus.report(engine, cfg)["lines"]
    failed = " ".join(line["text"] for line in lines if line["unread"])
    blind = {check.__name__ for check, cannot in focus.CHECKS if cannot in failed}
    now, told, standing, there = state["looked"], state["told"], state["standing"], set()
    for line in lines:
        text = line["text"]
        if name and not (any(cannot in text for cannot in unread) if line["unread"] else concerns(text, ours)):
            continue
        what = f"{line['check']} {(NUMBERED if line['unread'] else COUNT).sub('N', text)}"
        if line["check"] == "stale_tick" and not line["unread"]:
            what = line["check"]  # one thing, whatever its last error says
        if what not in told:
            read.pop(what, None)
        if shared_held(engine, cfg, line, read.setdefault(what, {})):
            continue
        there.add(what)
        if what not in told:
            if (only := person_only(engine, cfg, line)) is not False:
                if text in state["once"]:  # the text holds the PR and its head
                    continue
                if only:
                    state["once"].append(text)
            level = 0 if only else severity(line)
        elif what not in standing:  # told by a wait that saved no `standing`
            standing[what] = 0 if text in state["once"] else severity(line)
            continue
        elif standing[what] is None or now - told[what] < QUIET:
            continue
        else:
            if line["check"] == "ready" and not line["unread"]:
                level = int(standing[what] == 0 and person_only(engine, cfg, line) is False)  # asks GitHub only for a line told as yours
            else:
                level = severity(line)
            if level <= standing[what] and not began_since(line, now, told[what]):
                continue
            del told[what]
        standing[what] = level
        yield what, text
    for what in standing:
        if what not in there and what.split(" ")[0] not in blind:
            standing[what] = None


def latest(cfg: dict[str, Any]) -> dict[str, Any]:
    """The config as it is now, as it can have changed since the wait began."""
    return config() if config_path().exists() else cfg


def to_the_person(engine: Engine, cfg: dict[str, Any], name: str) -> str:
    """The line that counts the decisions of the person, those that hold up work apart. It writes nothing and takes no lock."""
    try:
        found, check = asks.checked(engine, latest(cfg))
        ours = names(engine, name) if name and not check else set()
        theirs = [one for one in found if one.owner == owners.PERSON and (not name or concerns(f"{one.ref} {one.run.pr if one.run else ''} {one.holds_up if one.kind == 'lead' else ''}", ours))]
        holding = [stamp(one.since) for one in theirs if one.holds and not one.order[0]]  # `order` starts with whether it is snoozed
    except focus.BROKEN as failed:
        check = f"workshop needs-you, after {failed!r}"
    if check:
        return " ".join(f"Can't tell what waits on the person: check {check}".split())
    oldest = f", the oldest for {ago(max(0, engine.clock() - min(holding)))}" if holding else ""
    return f"Waits on the person: {len(holding)} {'holds' if len(holding) == 1 else 'hold'} up work{oldest}. {len(theirs) - len(holding)} can wait."


def logged(engine: Engine, events: list[Any], name: str) -> Iterator[tuple[str, str]]:
    ours = names(engine, name) if name and events else set()
    for event in events:
        if isinstance(event, dict) and (not name or f"{event.get('repo')}/{event.get('key')}" in ours) and (text := told_of(engine, event, bool(name))):
            yield f"{event['type']} {COUNT.sub('N', text) if event['type'] in COUNTED else text}", text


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
    state = {"read": len(log.read()), "looked": -EVERY, "told": {}, "once": [], "standing": {}} | store.read(file) | me
    store.write(file, state)
    read: dict[str, dict[str, Callable]] = {}  # what `looked` asked GitHub about each line

    def newest() -> bool:
        return {key: store.read(file).get(key) for key in me} == me

    while newest():
        if store.read(updates.INSTALLED_STATE).get("commit") != version:
            os.execv(sys.executable, [sys.executable, *sys.orig_argv[1:]])  # the same wait on the new code, which wakes no model
        now, found = engine.clock(), []
        state["told"] = {what: at for what, at in state["told"].items() if 0 <= now - at < QUIET or state["standing"].get(what) is not None}
        state["standing"] = {what: level for what, level in state["standing"].items() if what in state["told"]}
        try:
            events = log.read()
            found += logged(engine, events[state["read"]:], name)
            state["read"] = len(events)
        except focus.BROKEN as failed:  # the same events are read again on the next pass
            found.append(("unread log", f"Can't tell what was logged: {failed}"))
        if due := not 0 <= now - state["looked"] < EVERY:
            state["looked"] = now
            try:
                found += looked(engine, cfg, name, state, read)
            except focus.BROKEN as failed:
                state["standing"].setdefault("unread look", 0)
                found.append(("unread look", f"Can't tell what needs you: {failed}"))
        new = {what: text for what, text in found if what not in state["told"]}
        state["told"] |= dict.fromkeys(new, now)
        said = [*new.values(), *full(engine, store.state_path("principal") / name, name), to_the_person(engine, cfg, name)] if new else []
        if not newest():  # one began during the look or the count, which can take long, and tells all this itself
            break
        if new:  # printed before it is saved, so a wait killed here tells it again
            print("\n".join(said), flush=True)
        if due or new:
            store.write(file, state | ({"ended": engine.clock()} if new else {}))
        if new:
            return
        time.sleep(PAUSE)
    print("A newer `workshop wait` has taken over from this one.")


def runs(state: dict[str, Any]) -> bool:
    return bool(state) and transcripts.started(state["pid"]) == state["began"]


def at_work(engine: Engine) -> bool:
    """Whether the Principal's wait runs, or told it something a moment ago: "Who is told of a wait" in principal_wait.md."""
    try:
        state = engine.store.read("wait-principal.json")
        return runs(state) or 0 <= engine.clock() - state.get("ended", -EVERY) < EVERY
    except focus.BROKEN:
        return False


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
    print("The wait runs." if runs(engine.store.read(file)) else "No wait runs.")


COMMANDS = {"wait": Command("wait [<repo>/<key>] [--running]", 0, command, does="What it does: It touches no run. It waits until something needs the Principal or a Lead, then prints that. A wait that runs already for the same chat ends.\nNext: No run moves.\nUndo: Stop the command. Start it again to wait on.")}

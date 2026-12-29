"""The tick installs a new `main` of workshop, where `[operator] act` has `install`: install.md."""

import json
import subprocess
import textwrap
from collections import Counter
from functools import partial
from http.client import HTTPException
from pathlib import Path
from typing import Any

from .. import updates
from ..engine import Engine, Stop
from ..launch import TICK_WAIT, acts_of, locked
from ..pipeline import PipelineError
from ..shell import ToolError, caused_by
from ..store import FORMAT, Store, read_state
from . import failure
from .hide_tokens import clean, hide

STATE = "workshop-install-failed.json"  # the commit the tick leaves alone, or the one that waits
TICKS = "workshop-tick-crashes.json"  # the crashes in a row on one commit, and the last two commits with a good tick
REASON_ROOM = 500  # characters of the reason on the line of `workshop focus`
ERROR_ROOM = 300  # characters of the error of a crash, as `went back` comes after it
# A crash from one of these, or raised from one, says nothing about the code: install.md
OUTSIDE = (ToolError, OSError, HTTPException, subprocess.SubprocessError, Stop, PipelineError, json.JSONDecodeError, UnicodeDecodeError)


def saved(store: Store) -> dict[str, Any]:
    """The saved state, or nothing where its commit is installed by now."""
    state = store.read(STATE)
    commit = state.get("waits") or state.get("failed")
    if commit and updates.ancestor(updates.CHECKOUT, commit, updates.since(store, updates.CHECKOUT)):
        return {}
    return state


def reason(store: Store, cfg: dict[str, Any]) -> str:
    """Why the tick hasn't installed, on one line, or nothing. The text of the fault is in quotes: "Quotes mark text from an agent" in principal_wait.md."""
    from .principal_wait import quoted  # here, as principal_wait imports focus, which imports this file

    state = saved(store)
    if "waits" in state:
        retried = "install" in acts_of(cfg) and updates.behind(updates.CHECKOUT)
        why, said = "The machine is at fault, and the tick will try again", "; ".join(state["faults"]) if retried else ""
    else:
        why, said = f"The install from the tick {'is unfinished' if state.get('cut') else 'failed'}", state.get("reason", "")
    return f"{why}: {quoted(textwrap.shorten(hide(said), REASON_ROOM))}" if said else ""


def likeness(lines: list[str]) -> Counter[str]:
    """The lines as they compare: in any order, and with no word that holds a digit told from another."""
    from .principal_wait import NUMBERED  # here, as principal_wait imports focus, which imports this file

    return Counter(NUMBERED.sub("N", line) for line in lines)


def kept(before: dict[str, Any], faults: list[str]) -> list[str]:
    """The saved lines where `faults` match them, else `faults`. The line of `workshop focus` then changes only with the fault."""
    old = before.get("faults", [])
    return old if likeness(old) == likeness(faults) else faults


def standing(store: Store) -> tuple[Any, ...]:
    """What another command can move while a doctor runs outside the lock."""
    return updates.git(updates.CHECKOUT, "rev-parse", "HEAD"), store.read(updates.INSTALLED_STATE), store.read(STATE)


def tell(engine: Engine, new: str, why: str, title: str = "wasn't installed") -> None:
    """The one notice and `check_failed` event of a commit that wasn't installed, or that crashed."""
    engine.store.note("workshop", "install", "check_failed", reason=f"installing {new[:7]}: {why}")
    engine.tools.notify(f"Workshop: {new[:7]} {title}", why)


def installs(cfg: dict[str, Any]) -> bool:
    return "install" in acts_of(cfg) and not updates.managed(updates.CHECKOUT) and updates.installed_copy(updates.CHECKOUT, updates.LINK)


def head() -> str:
    return updates.git(updates.CHECKOUT, "rev-parse", "HEAD")


def began(cfg: dict[str, Any]) -> str:
    """The commit a tick begins on, or nothing where the tick installs none."""
    try:
        return head() if installs(cfg) else ""
    except Exception as broke:  # the tick goes on: install.md
        print(failure("install", "began", broke))
        return ""


def ticks(store: Store) -> dict[str, Any]:
    """The saved count and good commits, or nothing where the file is damaged."""
    found = read_state(store, TICKS)
    if isinstance(found.get("good", []), list) and type(found.get("crashes", 0)) is int:
        return found
    print(f"install: {TICKS} is damaged, so it counts as empty")
    return {}


def version_before(store: Store, commit: str) -> str:
    """The commit before `commit`, where the tick installed `commit` and the clone is still at it, else nothing."""
    record = store.read(updates.INSTALLED_STATE)
    return record.get("was", "") if record.get("commit") == commit == head() else ""


def ended(engine: Engine, root: Path, commit: str, crash: Exception | None = None) -> None:
    """Counts how the tick on `commit` ended, and goes back after two crashes in a row."""
    try:
        if not commit or caused_by(crash, OUTSIDE):
            return
        found = ticks(engine.store)
        if crash:
            now = found | {"commit": commit, "crashes": (found.get("crashes", 0) if found.get("commit") == commit else 0) + 1}
        else:
            now = {"good": [*(one for one in found.get("good", []) if one != commit), commit][-2:]}
        if now != found:
            engine.store.write(TICKS, now)
        if crash and now["crashes"] > 1 and version_before(engine.store, commit):
            if not locked(root, partial(undo, engine, commit, crash), TICK_WAIT, "install"):
                print("install: didn't get a turn, so the next crash goes back")
    except Exception as broke:  # the tick raises its own error, or stays good: install.md
        print(failure("install", "ended", broke))


def undo(engine: Engine, bad: str, crash: Exception) -> None:
    """Goes back from `bad`, once for each install of the tick. Needs the lock held."""
    if not (was := version_before(engine.store, bad)):  # another tick can have gone back during the wait
        return
    found = ticks(engine.store)
    good = [one for one in found.get("good", []) if one != bad]
    old = next((one for one in reversed(good) if updates.ancestor(updates.CHECKOUT, one, bad)), was)
    if old == bad:
        return
    error = textwrap.shorten(hide(f"{type(crash).__name__}: {crash}"), ERROR_ROOM)
    why = f"The tick crashed twice in a row on {bad[:7]}: {error}."
    readable = not engine.store.readable() or updates.reads_format(updates.CHECKOUT, old, FORMAT)
    if readable:  # marked before the clone moves, so a tick killed on the way leaves it marked
        kept = saved(engine.store)  # a newer failed commit keeps its mark, while `main` holds it
        if kept.get("failed") and not updates.ancestor(updates.CHECKOUT, kept["failed"], updates.ORIGIN_MAIN):
            kept = {}
        engine.store.write(STATE, {"failed": bad, "reason": why} | kept)
        engine.store.write(TICKS, found | {"good": good})
    engine.store.write(updates.INSTALLED_STATE, {"commit": bad})  # with no `was`, so no second try
    if not readable:
        said = f"{why} {old[:7]} can't read the saved files, so {bad[:7]} stays."
    else:
        try:
            updates.guard_clone(updates.CHECKOUT, updates.LINK)
        except ToolError as refused:
            said = f"{why} Going back to {old[:7]} failed too: {refused} The clone is at {bad[:7]}."
        else:
            try:
                said = updates.go_back(updates.CHECKOUT, old, bad, why)
            except ToolError as stuck:
                said = str(stuck)
            else:
                engine.store.write(updates.INSTALLED_STATE, {"commit": old})
    tell(engine, bad, hide(said), "crashed two ticks in a row")


def tick_last(engine: Engine, cfg: dict[str, Any], root: Path) -> None:
    if not installs(cfg):
        return
    try:
        updates.fetch(updates.CHECKOUT)  # before the lock, as a slow remote holds nothing else up
    except ToolError as unread:
        print(f"install: {unread}")
        return
    seen, faults = None, []
    if "waits" in saved(engine.store) and updates.behind(updates.CHECKOUT):
        seen = standing(engine.store)
        faults = clean(updates.doctor_faults(updates.CHECKOUT))  # before the lock too, as it takes long
    if not locked(root, partial(install, engine, seen, faults), TICK_WAIT, "install"):
        print("install: didn't get a turn, so the next tick installs")


def install(engine: Engine, seen: tuple[Any, ...] | None = None, faults: list[str] | None = None, waited: str = "") -> None:
    """`seen` and `faults` are what stood, and what failed, when the doctor of a waiting commit ran. `waited` is a cut-off commit to leave alone, as it has to wait."""
    before = saved(engine.store)
    if (seen or "waits" in before) and seen != standing(engine.store):
        return
    if before.get("cut") and before.get("tried") == before["failed"]:
        cut = before["failed"]
        before = {"failed": cut, "reason": f"The install of {cut[:7]} didn't finish, and the tick won't try it again. Run `workshop update`."}
        engine.store.write(STATE, before)
        tell(engine, cut, before["reason"])
    retry = before["failed"] if before.get("cut") and before["failed"] != waited else ""
    if retry and (not updates.ancestor(updates.CHECKOUT, retry, updates.ORIGIN_MAIN) or (updates.git(updates.CHECKOUT, "rev-parse", "HEAD") != retry and updates.ancestor(updates.CHECKOUT, retry, "HEAD"))):
        retry = ""  # trying it would hold up newer commits: install.md
    new = retry or updates.behind(updates.CHECKOUT)
    if not new or (not retry and new == before.get("failed")):
        return
    if faults:
        engine.store.write(STATE, before | {"faults": kept(before, faults)})
        print(f"install: {new[:7]} waits, as the installed version fails the doctor")
        return

    tried = {"tried": new} if retry or before.get("tried") == new else {}  # the commit that has had its new try

    def mark() -> None:
        engine.store.write(STATE, {"failed": new, "cut": True, "reason": f"The install of {new[:7]} didn't finish, or is still running. To finish it by hand, run `workshop update`."} | tried)

    try:
        # Never call `mark` sooner, or a commit that only had to wait gets skipped: install.md
        said = updates.update(engine.store, engine.tools, updates.CHECKOUT, updates.LINK, by_tick=mark, tip=new)
    except updates.Waiting as waiting:
        # Always write, as a git lock is met after `mark`, and drop the lines of a fault that is over: install.md
        engine.store.write(STATE, before | {"faults": []} if "waits" in before else before)
        print(f"install: {waiting}")
        if retry:
            install(engine, waited=retry)
    except ToolError as failed:
        # No write until both doctors are compared, so a tick killed here leaves the commit marked: install.md
        there = clean(updates.doctor_faults(updates.CHECKOUT)) if isinstance(failed, updates.DoctorFailed) else []
        if there and likeness(clean(failed.lines)) <= likeness(there):
            engine.store.write(STATE, {"waits": new, "faults": kept(before, there)} | tried)
            if "waits" in before:
                return
            why = f"The machine is at fault, as the installed version fails the doctor too: {'; '.join(there)}. The tick will try again once that version passes it."
        else:
            why = hide(str(failed))
            engine.store.write(STATE, {"failed": new, "reason": why})
        tell(engine, new, why)
    else:
        engine.store.write(STATE, {})
        print(said)

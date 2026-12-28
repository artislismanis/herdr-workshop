"""Work item text steers the agent, so a work item only runs if you were the last person to change it."""

from dataclasses import dataclass
from datetime import datetime


@dataclass
class Change:
    at: str
    who: str
    human: bool = True


def _when(stamp: str) -> datetime:
    return datetime.fromisoformat(stamp)


def opened(opener: str, edits: list[Change], yeses: list[str], label: str) -> str:
    """The reason a work item that someone off the `steers` list opened waits for a yes, or nothing.

    `edits` are the changes to its title or description by people off the list. A yes covers what came before it, to the second.
    """
    if not yeses:
        return f"opened by {opener}, who doesn't steer this repo. Read it, then add the {label}-override label, taking it off first if it's on. Or start it with --over-cap."
    return f"opened by {opener}, and {later}" if (later := edited(edits, yeses, label)) else ""


def edited(edits: list[Change], yeses: list[str], label: str) -> str:
    """The reason a work item waits for a new yes, or nothing. `edits` and `yeses` are as in `opened`."""
    yes = max(_when(stamp).replace(microsecond=0) for stamp in yeses)
    later = [c for c in edits if _when(c.at).replace(microsecond=0) > yes]
    if not later:
        return ""
    last = max(later, key=lambda c: _when(c.at))
    return f"{last.who} changed its title or description at {last.at}, after your yes. Read it, then add the {label}-override label, taking it off first if it's on. Or start it with --over-cap."


def check(changes: list[Change], me: str, overrides: list[str]) -> str:
    """The reason to skip the work item, or nothing. An override covers only what came before it."""
    people = [c for c in changes if c.human]
    if not people:
        return ""
    last = max(people, key=lambda c: _when(c.at))
    if last.who == me or any(_when(stamp) >= _when(last.at) for stamp in overrides):
        return ""
    return f"last changed by {last.who} at {last.at}. Read it, then comment or edit, or override it."

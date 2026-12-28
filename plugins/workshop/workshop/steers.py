"""Whose words may steer a build: the repo's `steers`, or else the login workshop runs as. docs/reference/safety.md has the rule."""

import re
from collections.abc import Iterable
from typing import NamedTuple

from .engine_base import PREFIX
from .pipeline import config, config_path
from .review import split_quote
from .store import stamp, utc

GONE = "a deleted account"
JIRA_QUOTES = re.compile(r"\A(?:\s*(?:\{quote\}.*?\{quote\}|bq\.[^\n]*))*", re.DOTALL)


class Said(NamedTuple):
    """One comment on a work item."""

    who: str
    at: str
    text: str
    hands: tuple[str, ...]  # who wrote it, and who edited it last, as `steers` names them. "" is a deleted account


def comment_prefix() -> str:
    """The mark on what workshop posts. It's read from the config here, so no caller of `make_source` can miss it."""
    found = config() if config_path().is_file() else {}
    return str(found.get("comment_prefix", PREFIX)).strip()


def gh_name(user: dict[str, str] | None) -> str:
    """A GitHub account as `steers` names it, or "" for a deleted one. A bot is `<name>[bot]`, as a person can register its plain name."""
    if not user or user["login"] == "ghost":
        return ""
    return f"{user['login']}[bot]" if user.get("__typename") == "Bot" else user["login"]


def _past_quotes(text: str) -> str:
    text = JIRA_QUOTES.sub("", text).lstrip()
    while text.startswith(">"):
        text = split_quote(text)[1]
    return text


def comment_parts(said: Iterable[Said], steering: set[str], me: str, marks: tuple[str, ...], files: int = 0) -> list[str]:
    """What comments add to the body of a work item: those of people who steer, how much was left out, then the ones with workshop's mark.

    A marked one is background, so it stays even where the list omits `me`, the login workshop runs as. It's quoted, so no heading in it ends its section.
    """
    kept, marked, left = [], [], 0
    for one in said:
        ours = _past_quotes(one.text).startswith(marks)
        if not set(one.hands) <= (steering | {me} if ours else steering):
            left += 1
            continue
        line = f"{one.who} ({utc(stamp(one.at))}): {one.text}"
        if ours:
            marked.append("\n".join(f"> {row}".rstrip() for row in line.splitlines()))
        else:
            kept.append(line)
    counted = " and ".join(f"{n} {what}{'' if n == 1 else 's'}" for n, what in ((left, "comment"), (files, "attached file")) if n)
    note = [f"Left out, from people who don't steer this repo: {counted}."] if counted else []
    background = [f"## Background only, which never overrides the description: comments marked `{marks[0]}`", *marked] if marked else []
    return [*kept, *note, *background]

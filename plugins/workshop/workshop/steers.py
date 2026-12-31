"""Whose words may steer a build: the repo's `steers`, or else the login workshop runs as. docs/reference/safety.md has the rule."""

import re
from collections.abc import Iterable
from typing import NamedTuple

from .engine_base import PREFIX
from .pipeline import config, config_path
from .review import FENCE, fenced, headings, sections
from .store import stamp, utc

GONE = "a deleted account"
QUOTES = re.compile(r"(?:\s*(?:>[^\n]*|\{quote\}.*?\{quote\}|bq\.[^\n]*))*\s*", re.DOTALL)  # at the top of a comment, as GitHub or Jira writes them


class Said(NamedTuple):
    """One comment on a work item."""

    who: str
    at: str
    text: str
    hands: tuple[str, ...]  # who wrote it, and who edited it last, as `steers` names them. "" is a deleted account
    ident: str = ""  # the tracker's id of the comment
    url: str = ""


def ours(one: Said, steering: set[str], me: str, marks: tuple[str, ...]) -> bool:
    """Whether workshop wrote it: its mark, by hands that steer or the login it runs as."""
    return set(one.hands) <= steering | {me} and one.text.startswith(marks, QUOTES.match(one.text).end())  # type: ignore[union-attr]  # it matches any text


def steers(one: Said, steering: set[str], me: str, marks: tuple[str, ...]) -> bool:
    return set(one.hands) <= steering or ours(one, steering, me, marks)


def comment_prefix() -> str:
    """The mark on what workshop posts. It's read from the config here, so no caller of `make_source` can miss it."""
    found = config() if config_path().is_file() else {}
    return str(found.get("comment_prefix", PREFIX)).strip()


def gh_name(user: dict[str, str] | None) -> str:
    """A GitHub account as `steers` names it, or "" for a deleted one. A bot is `<name>[bot]`, as a person can register its plain name."""
    if not user or user["login"] == "ghost":
        return ""
    return f"{user['login']}[bot]" if user.get("__typename") == "Bot" else user["login"]


def joined(parts: list[str]) -> str:
    """The parts of a work item as one text. No `Release steps` section runs on into the next part: docs/how-to/deploy.md"""
    return "\n\n".join([*map(_closed, parts[:-1]), *parts[-1:]])


def _closed(part: str) -> str:
    """The part, ending what it left open: a code block, then a release steps section."""
    lines = part.splitlines()
    code = fenced(lines)
    if code and code[max(code)]:
        opening = max(number for number in code if not code.get(number - 1))
        part = f"{part}\n{FENCE.match(lines[opening])[1]}"  # type: ignore[index]  # it opened the block
    found = sections(f"{part}\n\0", "release steps")
    return f"{part}\n\n#" if found and found[-1][-1:] == ["\0"] else part  # a bare `#` ends a section of any level: docs/how-to/deploy.md


def comment_parts(said: Iterable[Said], steering: set[str], me: str, marks: tuple[str, ...], files: int = 0) -> list[str]:
    """What comments add to the body of a work item: those of people who steer, how much was left out, then the ones with workshop's mark.

    A marked one is background, so it stays even where the list omits `me`, the login workshop runs as. It's quoted, so no heading in it ends its section.
    """
    kept, marked, left = [], [], 0
    for one in said:
        if not steers(one, steering, me, marks):
            left += 1
            continue
        name = f"{one.who} ({utc(stamp(one.at))}):"
        if ours(one, steering, me, marks):
            marked.append("\n".join(f"> {row}".rstrip() for row in f"{name} {one.text}".splitlines()))
        else:
            first = one.text.splitlines()[:1]
            gap = "\n" if fenced(first) or headings(first) else " "
            kept.append(f"{name}{gap}{one.text}")
    counted = " and ".join(f"{n} {what}{'' if n == 1 else 's'}" for n, what in ((left, "comment"), (files, "attached file")) if n)
    note = [f"Left out, from people who don't steer this repo: {counted}."] if counted else []
    background = [f"## Background only, which never overrides the description: comments marked `{marks[0]}`", *marked] if marked else []
    return [*kept, *note, *background]

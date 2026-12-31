"""A go the person types in the Principal chat, such as `approve 42` for a decision or `queue #12` for a work item. A hook matches fixed words before the model reads them, and the transcript proves who typed them: typed_go.md."""

import hashlib
import json
import os
import re
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from functools import cache, cached_property, partial
from pathlib import Path
from typing import Any, NamedTuple

from .. import acting, stops
from .. import without_me as rules
from ..backlog import github_repo
from ..engine import STOPS, Engine
from ..engine_base import CANCELLED, MERGING, at_gate, pr_key, typed_on
from ..events import ID, NAME, Event, Field
from ..launch import repo_of
from ..merging import key_of, own_link, target_of, typed
from ..pipeline import RISKS, config
from ..shell import ToolError
from ..sources import CommandSource, MarkdownSource, owner
from ..store import Run, read_state
from ..transcripts import fields, typed_after
from . import Command, asks, gate_pick, question_guard
from .hide_tokens import hide

TYPED = "typed"
SAID_NO = "the person said no after it"
PASTED = "<pasted_content"  # how Claude Code opens a paste that it marks
EASY = r"(?:yes|ok|okay|please|thanks)"  # what can stand beside a go
ITEM = r"(?:(?P<repo>[\w.-]+)?#(?P<number>[1-9]\d*)|(?P<named>[\w.-]+)/(?P<key>[\w-]+(?:[.:][\w-]+)*)|(?<![\w.#/:-])(?P<decision>[1-9]\d*)(?![\w#/-]|[.:]\d))"
GO = re.compile(rf"(?:{EASY},?\s+)*(?P<act>queue|approve|merge)\s+{ITEM}(?:,?\s+{EASY})*[.!]*", re.I)
BACK = re.compile(rf"(?:{EASY},?\s+)*send\s+back\s+{ITEM}\s*:(?P<words>.*)", re.I)
OPTION = re.compile(rf"(?:{EASY},?\s+)*{ITEM}\s+(?P<words>[^?]+)", re.I)
ONLY_EASY = re.compile(rf"{EASY}(?:\s+{EASY})*[.!]*", re.I)
CLAUSE = re.compile(r"[,;]|\band\b", re.I)
KINDS = {  # what a decision is, and the typed words that fit its number
    "gate": ("a gate", "`approve {0}`, `send back {0}: <change>` and `{0} <option>`"),
    "merge": ("a merge", "`merge {0}`"),
    "queue": ("a question on the queue", "`queue {0}`"),
    "stop": ("a stopped run", ""),
    "lead": ("a question from the Principal", ""),
    "suggestion": ("a suggestion from a comment", ""),
}
BY_NAME = {"queue": "queue {0}", "approve": "approve {0}", "send back": "send back {0}: <change>", "option": "{0} <option>"}  # the same go by `<repo>/<key>`, which goes by no list

# A no, which is looked for in the whole of what was typed
PASTE = re.compile(r"<pasted_content\b.*?(?:</pasted_content[^>]*>|\Z)", re.S)
LINK = re.compile(r"https?://\S+?/(?:pull|issues)/(\d+)")
NAMED = re.compile(ITEM)
REFUSAL = r"\b(?:no|nope|not|never|dont|stop|wait|hold|cancel|pause|delay|later|until|skip|undo)\b|n['\u2019]t\b"
REFUSED = re.compile(REFUSAL, re.I)
SPAN = r"[1-9]\d*(?:-[1-9]\d*)?"  # `42` or `41-43`
SPANS = rf"{SPAN}(?:(?:\s*,\s*|\s+)(?:(?:and|or)\s+)?{SPAN})*"
CLEAR = re.compile(rf"\w*(?:{REFUSAL})(?:\s*[,:]\s*|\s+){SPANS}[.!]*|{SPANS}(?:\s*,\s*|\s+)\w*(?:{REFUSAL})[.!]*", re.I)  # a line such as `no 42`, the one no that ends the goes on its numbers alone
BARE = re.compile(rf"(?<![\w.#/:-]){SPAN}(?![\w#/-]|[.:]\d)|{ITEM}|{REFUSAL}|\b(?:{EASY}|queue|approve|merge|send|back|and|or|do|now|yet)\b|\bdo(?=n)|[\s,.!;]", re.I)  # what a line holds that is a go or a no alone


class Go(NamedTuple):
    act: str  # `queue`, `approve`, `merge`, `send back`, `option` or `no`
    repo: str  # as typed, or empty
    key: str
    said: str
    words: str = ""
    decision: bool = False  # whether `key` is the number of a decision, typed with no `#`. In a no it can be a range, such as `41-43`

    @property
    def item(self) -> str:
        return f"decision {self.key}" if self.decision else f"{self.repo}#{self.key}"

    def fits(self, repo: str, key: str) -> bool:
        return not self.decision and self.key == key and self.repo.casefold() in ("", repo.casefold())

    def spans(self, number: str) -> bool:
        low, _, high = self.key.partition("-")
        return size(low) <= size(number) <= size(high or low)


class Message(NamedTuple):
    goes: list[Go]  # each one it can hold, where the gate decides on an option
    backs: list[Go]  # each item whose unused go it takes back
    lost: str  # why none of them is saved, or empty where each line is one
    order: bool  # whether it is goes or a no and nothing else, which a later line of a change can't be
    loose: str  # what it says beside each clear no, where that refuses too, or empty


# The words


def size(number: str) -> tuple[int, str]:
    """Sorts typed digits as numbers. `int` raises on thousands of them."""
    return len(number), number


def go_from(act: str, found: re.Match[str], said: str, words: str = "") -> Go:
    return Go(act, found["repo"] or found["named"] or "", found["number"] or found["key"] or found["decision"], said.strip(), words.strip(), bool(found["decision"]))


def read(text: str) -> Message:
    """Decides what a message means, so no caller judges its words. Its goes count only where each line that isn't blank is one. A change after `send back` runs to the end."""
    goes, other, lost = [], [], ""
    lines = PASTE.sub("\n\n", text).strip().split("\n")
    for at, line in enumerate(lines):
        if found := BACK.fullmatch(line := line.lstrip()):
            rest = lines[at + 1 :]
            goes.append(go_from("send back", found, "\n".join([line, *rest]), "\n".join([found["words"], *rest])))
            if len(goes) > 1 and any(map(str.strip, rest)):
                lost = "No go was saved, as a change over several lines runs to the end of the message. Ask the person to send that change in another message."
            lines = [*lines[:at], line[: found.start("words")]]
            break
        if found := OPTION.fullmatch(line := line.rstrip()):
            if asks.plain(found["words"]) in ("no", "not now"):
                other.append(line)
            else:
                goes.append(go_from("option", found, line, found["words"]))
            continue
        before = len(goes)
        for clause in [line] if GO.fullmatch(line) else filter(None, map(str.strip, CLAUSE.split(line))):
            if found := GO.fullmatch(clause):
                goes.append(go_from(found["act"].lower(), found, clause))
            elif not ONLY_EASY.fullmatch(clause):
                other.append(clause)
        if line and len(goes) == before:  # a line of easy words alone is no go
            other.append(line)
    goes = list(dict.fromkeys(goes))
    clear = [line for line in lines if CLEAR.fullmatch(line.strip())]
    rest = "\n".join(line for line in lines if line not in clear)
    loose = rest if refuses(rest) else ""
    backs = [*(one for one in named_in(rest) if loose or not one.decision), *map(no_on, re.findall(SPAN, "\n".join(clear)))] if clear or loose else []
    if PASTED in text:
        lost = "Nothing was saved, as the message holds a paste. Ask the person to type the go by itself."
    elif (clear or loose) and (other or len(goes) > 1):  # one option alone can hold a word such as `not`
        lost = "No go was saved, as the message takes one back too. If the person gave a go in it, ask them to type it in a message of its own."
    elif other:
        lost = "No go was saved, as the message holds other words too. If the person gave a go in it, ask them to type it in a message of its own."
    order = any(one.act != "option" for one in goes) and not other or bool(clear or loose) and not BARE.sub("", rest)
    return Message(goes, list(dict.fromkeys(backs)), lost, order, loose)


def refuses(words: str) -> bool:
    """Whether these words hold one of refusal or delay, outside the name of an item."""
    return bool(REFUSED.search(NAMED.sub(" ", LINK.sub(r"#\1", words))))


def named_in(text: str) -> list[Go]:
    return [go_from("no", one, "#" * (one["number"] is not None)) for one in NAMED.finditer(LINK.sub(r"#\1", text))]


def no_on(numbers: str) -> Go:
    """A no on one decision, or on a range of them, whose width must cost nothing."""
    return Go("no", "", "-".join(sorted(numbers.split("-"), key=size)), "", decision=True)


def names_all(text: str, repos: set[str]) -> bool:
    """Whether a refusal is about items such as `#12` alone, so it ends no go but theirs. Any other number can be a decision, so it has to have none. The `-` in `r/1- wait` is no part of a key, so that names no item for sure."""
    text = LINK.sub(r"#\1", text)
    left = NAMED.sub(lambda one: "" if one["number"] or (one["named"] or "").casefold() in repos and not one["key"].endswith("-") else one[0], text)
    return left != text and not re.search(r"\d", left)


# The item


def is_open(engine: Engine, cfg: dict[str, Any], name: str, key: str) -> bool:
    """Whether the repo has a live run, an open work item or an open PR with this number."""
    if any(run.repo == name and key in (run.key, run.work_item) and not run.over and run.stands != "finished" for run in engine.store.all()):
        return True
    source = owner(rules.prepare_source(cfg, name).work_item, key)[0]
    if isinstance(source, (CommandSource, MarkdownSource)) and any(item.key == key for item in source.backlog()):
        return True
    return engine.tools.numbered(slug_of(cfg, name), key).get("open", False)


def slug_of(cfg: dict[str, Any], name: str) -> str:
    if not (slug := github_repo(Path(cfg["repos"][name]["path"]).expanduser())):
        raise ToolError(f"{name} has no GitHub remote that can be read")
    return slug


def place(engine: Engine, cfg: dict[str, Any], one: Go) -> str:
    """The repo of the item. A bare number must fit one repo alone, and every repo must be readable."""
    if one.repo:
        if found := next((name for name in cfg["repos"] if name.casefold() == one.repo.casefold()), ""):
            return found
        raise ToolError(f"no repo is called {one.repo}. The repos are {', '.join(cfg['repos'])}")

    def look(name: str) -> bool | None:
        try:
            return is_open(engine, cfg, name, one.key)
        except STOPS:
            return None

    names = list(cfg["repos"])
    with ThreadPoolExecutor(8) as pool:
        found = dict(zip(names, pool.map(look, names)))
    ways = "Name the repo, such as `{}#" + one.key + "`"
    if unread := [name for name, fits in found.items() if fits is None]:
        raise ToolError(f"{', '.join(unread)} can't be read, and {one.item} can fit there. {ways.format(unread[0])}")
    if len(fits := [name for name, fit in found.items() if fit]) != 1:
        raise ToolError(f"{one.item} fits {' and '.join(fits)}. {ways.format(fits[0])}" if fits else f"{one.item} is no open work item, open PR or live run in any repo")
    return fits[0]


# What a go holds


def to_queue(engine: Engine, cfg: dict[str, Any], one: Go) -> dict[str, Any]:
    ref = f"{place(engine, cfg, one)}/{one.key}"
    return question_guard.work_item_facts(engine, cfg, ref) | {"kind": "work_item", "ref": ref, "stop": "", "card": "", "command": "queue", "words": ""}


class Now:
    """What a message is held against, each part read once and only where asked for."""

    def __init__(self, engine: Engine, cfg: dict[str, Any]) -> None:
        self.engine, self.cfg = engine, cfg

    @cached_property
    def repos(self) -> set[str]:
        return {name.casefold() for name in self.cfg["repos"]}

    @cached_property
    def idents(self) -> dict[str, str]:
        return asks.idents(self.engine.store)

    @cached_property
    def unlisted(self) -> bool:
        """Whether the list of decisions can't be read, so `idents` can lack a number."""
        try:
            asks.check_idents(self.engine.store)
        except asks.UNREADABLE:
            return True
        return False

    @cached_property
    def gates(self) -> list[Run]:
        return [run for run in self.engine.store.all() if at_gate(run)]

    def at_gate(self, one: Go) -> bool:
        """Whether the item, or the decision with this number, waits at a gate. A number changes nothing here, so talk of `3 runs` reads one file."""
        if not one.decision:
            return bool(fitting(self.gates, one))
        kind, *rest = self.idents.get(one.key, "").split("|")
        return kind == "run" and any(asks.name(run) == rest[0] for run in self.gates)


def fitting(runs: list[Run], one: Go) -> list[Run]:
    return [run for run in runs if one.fits(run.repo, run.key) or one.fits(run.repo, run.work_item)]


def to_decision(engine: Engine, cfg: dict[str, Any], one: Go, found: asks.Found) -> dict[str, Any]:
    """What a go by the number of a decision holds. Raises where the go is of another kind, or the item is newer than the list the person read."""
    kind = "gate" if found.waits_at_gate else found.kind
    if kind != {"merge": "merge", "queue": "queue"}.get(one.act, "gate"):
        what, fits = KINDS.get(kind, (f"of the kind `{kind}`", ""))
        way = f"The words that fit are {fits.format(one.key)}" if fits else f"No typed go fits it. `workshop needs-you` has the ways to answer {one.key}"
        raise ToolError(f"decision {one.key} is {what}: {found.called}. {way}")
    changed = f"since the list of decisions was read, so {one.key} is out of date. "
    changed += "It gets a new number once workshop reads it again" if kind == "merge" else f"That number can stay refused. Once the person has read the change, they can type `{BY_NAME[one.act].format(found.ref)}`"
    news: list[tuple[str, str]] = []  # each part that is newer and how it reads, as the form above checks none of them
    if kind == "merge":
        if not found.head:
            raise ToolError(f"the list has no commit for {found.called}. Ask the person to type `merge` with the `<repo>#<number>` of the PR")
        click = to_merge(engine, cfg, one._replace(repo=repo_of(cfg, found.url)[0], key=asks.number_of(found.url), decision=False))
        if click["head"] != found.head:
            raise ToolError(f"the PR has a new commit {changed}")
        title = click["title"]
    elif kind == "queue":
        click = to_queue(engine, cfg, one._replace(repo=found.repo, key=found.key, decision=False))
        title = click["title"].removeprefix(f"{found.ref}: ")
        if not question_guard.rated_as(found, click):
            news.append(("a new size or risk", click["rated"].rstrip(".")))
    else:
        assert found.run
        click = question_guard.gate_facts(engine, cfg, found.run, found) | settles(engine, found.run, one) | {"kind": "gate", "ref": found.ref}
        title = click["title"].removeprefix(f"{found.ref}: ") if found.title else ""
        if found.risk and (risk := question_guard.risk_in(click)) not in (found.risk, "not rated"):  # with no rating, the box has the risk of the list too: question_guard.md
            news.append(("a new risk" if risk in RISKS else "a risk that can't be read", f"The list has the risk {found.risk}, and it is {hide(risk)}"))
    if question_guard.flat(title) != question_guard.flat(found.title):
        news.append(("a new title", f"It is {replace(found, title=title).called}"))
    if news:
        parts, now = zip(*news)
        raise ToolError(f"{found.ref} has {' and '.join(parts)} {changed}. {'. '.join(now)}")
    return click | {"decision": one.key, "called": found.called}


def to_gate(engine: Engine, cfg: dict[str, Any], one: Go) -> dict[str, Any]:
    """The words are matched before any call to GitHub, as talk of an item can look like an option."""
    if not (runs := fitting(Now(engine, cfg).gates, one)):
        raise ToolError(f"no run of {one.item} waits at a gate")
    if one.act == "option":
        for run in runs:
            settles(engine, run, one)
    name = place(engine, cfg, one)
    if len(runs := [run for run in runs if run.repo == name]) != 1:
        raise ToolError(f"{one.item} has more than one gate: {', '.join(map(asks.name, runs))}. Name one of them" if runs else f"no run of {name}/{one.key} waits at a gate")
    [run] = runs
    return question_guard.gate_facts(engine, cfg, run, question_guard.gate_row(engine, run)) | settles(engine, run, one) | {"kind": "gate", "ref": asks.name(run)}


def settles(engine: Engine, run: Run, one: Go) -> dict[str, str]:
    """The command and its words. Raises where the gate takes none for what was typed."""
    cards = question_guard.gate_cards(question_guard.gate_row(engine, run))
    if one.act == "approve":
        stops.check(engine, run, "approve")
        return {"command": "approve", "words": ""}
    if one.act == "send back":
        lines = one.words.split("\n")[1:]
        if any(read(line).order for line in lines):
            raise ToolError("a later line reads as a go of its own, so the person sends that in another message")
        sent = question_guard.click_of(engine, run, cards[:1], [f"Send back: {one.words}"])
    elif one.words.isdecimal():
        raise ToolError("a number names no option here, so type the words of the option")
    elif len(cards) > 1:
        if not gate_pick.settled(engine, run, one.words):
            raise ToolError("it asks several questions, so use the question box")
        sent = {"command": "approve", "words": hide(one.words)}
    else:
        sent = question_guard.click_of(engine, run, cards, [one.words])
    if sent["command"].partition(" ")[0] not in stops.FITS[stops.GATE]:
        raise ToolError("no typed go does that")
    return sent


def its_pr(engine: Engine, cfg: dict[str, Any], name: str, one: Go) -> dict[str, Any]:
    """The PR as GitHub has it: the one with this number, or the one open PR of the work item."""
    slug = slug_of(cfg, name)
    found = engine.tools.numbered(slug, one.key) if one.key.isdigit() else {}
    if found.get("url"):
        if not found["open"]:
            raise ToolError(f"{name}#{one.key} is closed")
        return found
    links = [*(engine.tools.closing(slug, one.key) if found else []), *(run.pr for run in engine.store.all() if run.repo == name and run.work_item == one.key and run.pr)]
    numbers = {pr_key(link).partition("#")[2] for link in links if pr_key(link).startswith(f"{slug.lower()}#")}
    prs = [pr for number in sorted(numbers) if (pr := engine.tools.numbered(slug, number)).get("open") and pr["url"]]
    if len(prs) != 1:
        raise ToolError(f"{name}/{one.key} has {len(prs)} open PRs" + (f": {', '.join(pr['url'] for pr in prs)}. Name one by its own number" if prs else ""))
    [pr] = prs
    if not rules.opened_by(engine.store.all(), pr["url"]):
        try:
            engine.tools.closes(pr["url"])  # raises for an author with no part in the repo, as anyone can write "closes" on theirs
        except ToolError as failed:
            raise ToolError(f"{failed} To merge that PR, the person types its own number") from failed
    return pr


def to_merge(engine: Engine, cfg: dict[str, Any], one: Go) -> dict[str, Any]:
    name = place(engine, cfg, one)
    pr = its_pr(engine, cfg, name, one)
    url = own_link(engine, cfg, pr["url"])
    names = dict.fromkeys(f"{name}/{key}" for key in (pr_key(url).partition("#")[2], one.key, *(run.key for run in rules.opened_by(engine.store.all(), url))))
    target = target_of(engine, url, engine.tools.pr_state(url)["baseRefName"], cfg["repos"][name].get("base", "main"))
    return {"title": pr["title"], "rated": rules.cell_or_unread(engine, cfg, name, url), "target": target, "kind": "merge", "ref": pr_key(url), "url": url, "under": f"{name}/{key_of(engine, url)}", "names": [*names], "head": engine.tools.checks(url)[0], "stop": "", "card": "", "command": "merge", "words": ""}


def to_save(engine: Engine, cfg: dict[str, Any], one: Go, listed: Callable[[], Callable[[str], asks.Found]]) -> dict[str, Any]:
    if one.decision:
        return to_decision(engine, cfg, one, listed()(one.key))
    if one.act == "queue":
        return to_queue(engine, cfg, one)
    return to_merge(engine, cfg, one) if one.act == "merge" else to_gate(engine, cfg, one)


# The hook


def heard(engine: Engine, cfg: dict[str, Any], event: dict[str, Any]) -> list[str]:
    """Saves the goes of a message and says what it did. It saves none before each line has turned out to be a go that counts. It ends none, as it can't tell who sent the message: typed_go.md."""
    text = str(event.get("prompt") or "").strip()
    message = read(text)
    now = Now(engine, cfg)
    if not any(one.act != "option" or now.at_gate(one) for one in message.goes):  # talk of an item, or no item at all
        return []
    if message.lost:
        return [message.lost]
    found: dict[str, dict[str, Any]] = {}
    wrong = []
    listed = cache(partial(asks.by_number, engine, cfg))  # one read for all the numbers of a message
    for one in message.goes:
        try:
            click = to_save(engine, cfg, one, listed) | {"said": hide(one.said)}
        except STOPS as why:
            if message.loose and isinstance(why, question_guard.NoOption):  # such as `#12 is not ready`, which is a no and no go
                return []
            wrong.append(f"Nothing was saved for `{hide(one.said)}`: {str(why.args[0] if isinstance(why, KeyError) and why.args else why).removesuffix('.')}.")
            continue
        file = question_guard.file_of(click["kind"], click["ref"])
        if file in found:
            wrong.append(f"Nothing was saved for {click['ref']}, as the message holds two goes for it.")
        found[file] = click
    if wrong:
        if len(message.goes) > 1:
            wrong.append("No go of the message was saved, as each line has to be a go that counts. Ask the person to type the goes in a message of their own.")
        return wrong
    said = []
    for file, click in found.items():
        try:
            said.append(keep(engine, cfg, event, text, file, click))
        except OSError as failed:
            said.append(f"Nothing was saved for {click['ref']}, as the go can't be written: {failed}. Open the question box instead.")
    return said


def keep(engine: Engine, cfg: dict[str, Any], event: dict[str, Any], text: str, file: str, click: dict[str, Any]) -> str:
    """Saves one go with the place in the transcript where its proof must follow. A hook that runs twice on a message saves one, and none once that one is used. The same go given before stays where it still counts, as a machine can have sent this one."""
    spot = question_guard.place_in(event)
    go = hashlib.sha256("\n".join([str(event.get("session_id")), str(event.get("prompt_id") or spot["start"]), text, file]).encode()).hexdigest()[:24]
    question_guard.goes_folder(engine)
    if read_state(engine.store, f"{question_guard.GOES}/used-{Path(file).name}").get("go") == go or any(e.get("go") == go for e in used_goes(engine)):
        return f"Nothing was saved, as that go for {click['ref']} was used already. To give it again, the person types it in their next turn."
    was = question_guard.kept(engine, click["kind"], click["ref"])
    why = unproven(engine, cfg, was) if was else ""
    if was and same_go(was, click) and not why and not says_no(Now(engine, cfg), text, was):
        restamp(engine, file, was | {"go": go})
    elif why == SAID_NO or was.get("go") != go or not click.items() <= was.items():
        engine.store.write(file, click | {"at": engine.clock(), "question": "", "source": TYPED, "go": go, "text": hide(text)} | spot)
    line = f"Run `{question_guard.line_of(click)}` now."
    if "decision" in click:  # the title goes last, as anyone can write it
        risk = f" Its risk is {hide(question_guard.risk_in(click))}." if click["kind"] == "gate" else ""
        return f"The person's typed go on decision {click['decision']} is saved. {line}{risk} The decision is {click['called']}."
    return f"The person's typed go on {click['ref']} is saved. {line}"


def restamp(engine: Engine, file: str, was: dict[str, Any]) -> None:
    """Gives a saved go the id of a later message, so a hook that runs again on that one saves none once the go is used. It is moved aside first, so one that a command takes meanwhile never comes back."""
    path = Path(engine.store.root) / file
    aside = path.with_name(f"aside-{path.name}")
    try:
        os.rename(path, aside)
    except FileNotFoundError:
        return
    try:
        engine.store.write(f"{question_guard.GOES}/{aside.name}", was)
    finally:
        os.rename(aside, path)


def same_go(was: dict[str, Any], click: dict[str, Any]) -> bool:
    """Whether both send one command on the same facts, however each was given."""
    facts = {key: value for key, value in click.items() if key not in ("said", "decision", "called", "names")}
    return facts.items() <= was.items() and {*click.get("names", [])} <= {*was.get("names", [])}


def used_goes(engine: Engine) -> list[dict[str, Any]]:
    return [e for e in engine.store.history() if e["type"] == "go_ended" and e.get("how") == "used"]


def says_no(now: Now, text: str, click: dict[str, Any]) -> bool:
    """Whether a message takes this go back: typed_go.md, "Taking a go back". The same go in another form doesn't."""
    if hide(text) == click.get("text"):
        return False
    message = read(text)
    if not message.lost and any(one.act == "option" and its_go(now, one, click) and same_option(now, one, click) for one in message.goes):
        return False
    if message.loose and not names_all(message.loose, now.repos):
        return True
    backs = [one for one in message.backs if one.decision or one.said or one.repo.casefold() in now.repos]  # else words such as `and/or`
    if any(one.decision for one in backs):
        if now.unlisted:  # it can name this go
            return True
    return any(its_go(now, one, click) for one in named_by(now, [click], backs))


def same_option(now: Now, one: Go, click: dict[str, Any]) -> bool:
    """Whether these words send what the go sends, such as `send back: do not split it`. Other words that the gate can't read count as no such form."""
    if asks.plain(one.words) == asks.plain(click["words"]):
        return True
    try:
        sent = settles(now.engine, now.engine.store.find(click["ref"]), one)
    except asks.UNREADABLE:
        return False
    return (sent["command"], asks.plain(sent["words"])) == (click["command"], asks.plain(click["words"]))


def named_by(now: Now, clicks: list[dict[str, Any]], backs: list[Go]) -> list[Go]:
    """Each item that a no names. A range is asked of the numbers that the list and the goes hold, and never written out."""
    numbers = sorted({*now.idents, *(str(click["decision"]) for click in clicks if "decision" in click)}, key=size) if any(one.decision for one in backs) else []
    return [*dict.fromkeys(item for one in backs for item in ([one._replace(key=number) for number in numbers if one.spans(number)] if one.decision else [one]))]


def fits_one(one: Go, names: object) -> bool:
    return isinstance(names, list) and any(one.fits(*str(name).split("/", 1)) for name in names if "/" in str(name))


def its_go(now: Now, one: Go, click: dict[str, Any]) -> bool:
    """No call to GitHub, so `#12` has the go in every repo it fits. The number of a decision has the go given by it and each for its item."""
    names = question_guard.names_of(click)
    if not one.decision:
        return fits_one(one, names)
    ident = now.idents.get(one.key, "")
    about = ident.split("|")[1:2]
    return click.get("decision") == one.key or bool(ident) and (click["ref"] == ident or any(name in about for name in (click.get("url"), *(names if isinstance(names, list) else []))))


def command(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> None:
    """The message goes through whatever comes of this."""
    if not acting.in_principal_tab(engine.store.root, acting.sessions()[:1]):
        return
    try:
        said = heard(engine, cfg, fields(json.loads(sys.stdin.read() or "{}")))
    except (*STOPS, TypeError, AttributeError) as failed:
        said = [f"No typed go was saved, as the message can't be read: {failed}."]
    if said:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": "\n".join(said)}}))


# The proof


def in_its_chat(transcript: str) -> bool:
    """Whether this command runs in the chat of this transcript, or under a session that chat started."""
    found = [session for session, _ in acting.sessions() if session]
    named = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if named and found[:1] != [named]:  # the record of a process can still have the id from before a `/clear`: typed_go.md
        found = [named]
    return Path(transcript).stem in found


def end_refused(engine: Engine) -> None:
    """Takes back each go that a no reached while the list of decisions can't be read. Once the list is repaired, nothing tells what `no 42` was about."""
    for path in (Path(engine.store.root) / question_guard.GOES).glob("*.json"):
        file = f"{question_guard.GOES}/{path.name}"
        click = read_state(engine.store, file)
        if question_guard.in_time(engine, click) and file == question_guard.file_of(click["kind"], click["ref"]) and unproven(engine, config(), click, anywhere=True) == SAID_NO:
            question_guard.take_back(engine, click["kind"], click["ref"])
            engine.ended[file] = click


def unproven(engine: Engine, cfg: dict[str, Any], click: dict[str, Any], anywhere: bool = False) -> str:
    """Why a click or a typed go doesn't count, or nothing. The line of a typed go must come after the hook ran, so no earlier message proves it. No message of the person since then can be a no to it, whatever was typed again after that no. With `anywhere`, the chat of this command doesn't matter."""
    if click in engine.ended.values():
        return SAID_NO
    path, start, text, source = click.get("transcript"), click.get("start"), click.get("text"), click.get("source", "click")
    if source not in ("click", TYPED) or source == TYPED and not (isinstance(text, str) and text):
        return "it can't be read"
    if not (isinstance(path, str) and type(start) is int):
        return "it has no place in a transcript, so a later no can't be looked for" if source == "click" else "it can't be read"
    if not anywhere and (not in_its_chat(path) or source == TYPED and not acting.in_principal_tab(engine.store.root)):
        return "it counts in the chat it was given in alone"
    try:
        if Path(path).stat().st_size < start:
            return "its transcript is shorter than it was then"
        later = typed_after(Path(path), start)
    except OSError as failed:
        return f"its transcript can't be read: {failed}"
    now = Now(engine, cfg)
    if any(says_no(now, one, click) for one, _ in later):
        return SAID_NO
    if source == TYPED:
        said = [hide(one) if human else "" for one, human in later]
        if text not in said:
            if any(f"\n{text}\n" in f"\n{one}\n" for one in said):  # Claude Code can join messages that waited, and says who sent none of them
                return "it came with other words, and its transcript doesn't say who sent each part. Ask the person to type it again by itself"
            return "its transcript doesn't show that a person typed it"
    return ""


# A merge on typed goes


def merges(engine: Engine, cfg: dict[str, Any], url: str, act: Callable[..., None]) -> None:
    """Runs a merge, on the typed goes for the PR and each layer below that GitHub merges with it. `act` takes the target of the go."""
    if engine.person or not (engine.ended or any(question_guard.goes_folder(engine).glob("merge-*.json"))):
        return act()
    name, goes, bad = repo_of(cfg, url)[0], {}, ""
    for layer in rules.merged_together(engine, own_link(engine, cfg, url)):
        if go := question_guard.kept(engine, "merge", pr_key(layer)):
            if why := unproven(engine, cfg, go) or changed(engine, cfg, name, layer, go):
                bad = f" The typed go on {layer} does not count, as {why}. The person can type it again. No question box merges a PR."
            else:
                goes[pr_key(layer)] = go
    mine, was = goes.get(pr_key(url), {}), engine.store.read(CANCELLED)
    try:
        if not goes:
            return act()
        with question_guard.using(engine, list(goes.values())), typed(engine, {key: {"head": go["head"], "title": go["title"], "cell": go["rated"], "go": go["go"]} for key, go in goes.items()}):
            engine.clicked = TYPED if mine else ""
            engine.store.write(CANCELLED, {link: why for link, why in was.items() if pr_key(link) not in goes})  # a new go lifts an earlier cancel
            act(bound=mine.get("target"))
            entry = engine.store.read(MERGING).get(own_link(engine, cfg, url))
            if loose := [question_guard.line_of(goes[key]) for key, go in engine.typed.items() if typed_on(entry, key) | {"go": go["go"]} != go]:  # merge() clears them once nothing waits
                raise ToolError(f"that merge waits, and it doesn't hold the typed go for {' and '.join(f'`{line}`' for line in loose)}. That go still counts, so run its own command.")
    except STOPS as failed:
        if goes:
            engine.store.write(CANCELLED, was | engine.store.read(CANCELLED))
        if bad:
            raise ToolError(f"{failed}{bad}") from failed
        raise
    finally:
        engine.clicked = ""


def changed(engine: Engine, cfg: dict[str, Any], name: str, url: str, go: dict[str, Any]) -> str:
    if (rules.title_of(engine, url), rules.cell_or_unread(engine, cfg, name, url)) != (go["title"], go["rated"]):
        return "its title, size or risk has changed since"
    return "" if rules.same_code(engine, cfg, name, url, str(go.get("head")), engine.tools.checks(url)[0]) else "it has a new commit"


COMMANDS = {"typed-go": Command("typed-go", 0, command, reads=True)}
EVENTS = {"go_ended": Event("2026-12-28", "A go of yours for a queue, a gate or a merge was used, or you took it back. It is logged under the work item.", {
    "how": Field("`used` or `taken back`", mark=NAME),
    "act": Field("the command it was for: `queue`, `approve`, `send-to` or `merge`", mark=NAME),
    "words": Field("the option you picked in the box, or the words you typed"),
    "source": Field("`click` or `typed`", mark=NAME),
    "items": Field("each `<repo>/<key>` you can call its item"),
    "go": Field("the id of a typed go, empty for a click that no typed go repeated", mark=ID),
})}

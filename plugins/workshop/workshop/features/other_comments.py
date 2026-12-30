"""Comments of people who don't steer a build, summed up by a model with no tools. Only a yes of the person puts a sum-up in the brief: other_comments.md."""

import fcntl
import re
import secrets
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from typing import Any

from .. import sizing
from ..boardview import rank, title_in
from ..doctor import Result
from ..engine import Engine
from ..engine_base import CHECK_ROOM
from ..events import ID, NAME, Event, Field
from ..gate_background import tidy
from ..pipeline import contract_text
from ..shell import ToolError
from ..store import Run, Store, now, read_state
from ..tools import UsageLimit
from . import asks, note
from .hide_tokens import hide

SETTING = "other_comments"
CHOICES = ("suggest", "ignore")  # the first is the default
STATE, LOCK = "other-comments.json", "other-comments.lock"
STEP = "other-comments"  # on the `spent` event of each call
HOURLY, TRIES, TIMEOUT = 10, 3, 120
SENTENCES, WORDS, LETTERS, COPIED = 3, 35, 300, 10
NAME_ROOM, BODY_ROOM = 40, 4000
SHAPE = {"repo": str, "key": str, "who": str, "url": str, "me": str, "sum": str, "state": str, "tries": int, "found": str}
WAITS = ("open", "taking")  # `taking` is a yes that was cut short, so it stays on the list
OPTIONS = [(1, "Add it: the brief and the build get it as a suggestion you took", "", ""), (2, "Leave it: nothing is added", "", "")]


def setting(cfg: dict[str, Any], name: str) -> str:
    return cfg.get("repos", {}).get(name, {}).get("other_comments", CHOICES[0])


def check_config(cfg: dict[str, Any]) -> str:
    bad = next((name for name in cfg.get("repos", {}) if setting(cfg, name) not in CHOICES), "")
    return f"repos.{bad}.{SETTING} must be `suggest` or `ignore`" if bad else ""


def doctor(cfg: dict[str, Any]) -> list[Result]:
    return [Result(f"{name} {SETTING}", True, note=f"`{setting(cfg, name)}`") for name in cfg.get("repos", {})]


def open_to(run: Run) -> bool:
    """Whether a build of this run can still take a suggestion."""
    return not (run.preparing or run.on_a_pr or run.operating) and run.stands != "finished" and any(map(note.builds, run.pipeline["steps"]))


def _entries(store: Store) -> dict[str, dict[str, Any]]:
    found = read_state(store, STATE).get("comments")
    return {ident: entry for ident, entry in found.items() if asks.sound(entry, SHAPE)} if isinstance(found, dict) else {}


@contextmanager
def _locked(engine: Engine) -> Iterator[dict[str, Any]]:
    with (Path(engine.store.root) / LOCK).open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        state = read_state(engine.store, STATE)
        state["comments"] = found if isinstance(found := state.get("comments"), dict) else {}
        state["reads"] = [at for at in found if isinstance(at, (int, float))] if isinstance(found := state.get("reads"), list) else []
        yield state
        engine.store.write(STATE, state)


def consult(engine: Engine, cfg: dict[str, Any]) -> None:
    """The read of new comments, which a tick makes outside its lock."""
    from ..tick import hooked  # here, as that file loads the features

    runs = [run for run in engine.store.all() if setting(cfg, run.repo) == "suggest" and open_to(run)]
    if not runs or engine.throttle.hold_new(0):
        return
    for run in runs:
        if hooked(engine, SETTING, f"read {run.repo}/{run.key}", partial(_read, engine, run)):
            return


def _read(engine: Engine, run: Run) -> bool:
    """Sums up what is new on one work item. True where no more can be read this tick."""
    source = engine.source_for(run)
    if not (others := getattr(source, "others", None)):
        return False
    for one in others(run.key):
        ident = f"{run.repo}/{run.key}|{one.ident}"
        claimed = _claim(engine, ident)
        if claimed is None or claimed and _sum_up(engine, run, source, ident, one):
            return True
    return False


def _claim(engine: Engine, ident: str) -> bool | None:
    """Counts a read before its call. False where the comment is done with, and None where the hour has no read left."""
    with _locked(engine) as state:
        old = state["comments"].get(ident)
        if asks.sound(old, SHAPE) and old["state"] != "unread":
            return False
        at = engine.clock()
        state["reads"] = [read for read in state["reads"] if read > at - 3600]
        if len(state["reads"]) >= HOURLY:
            return None
        state["reads"].append(at)
        return True


def _sum_up(engine: Engine, run: Run, source: Any, ident: str, one: Any) -> bool:
    """One call with no tools. True where a usage limit refused it, which counts as no try."""
    me = error = ""
    try:
        answer = engine.tools.claude(_prompt(engine, run, one.text), sizing.MODEL, [], timeout=TIMEOUT, tags={"repo": run.repo, "work_item": run.key, "step": STEP})
        engine.store.event(run, "spent", step=STEP, check=True, **{key: value for key, value in answer.items() if key != "result"})
        outcome, said = _judged(answer["result"], one.text)
        if outcome == "useful" and (mine := getattr(source, "myself", None)):
            me = _name(mine(run.key))
    except UsageLimit:
        return True
    except Exception as failed:  # any fault counts as a try, and only its type is logged, as its words can echo the comment: other_comments.md
        outcome, said, error = "failed", "", type(failed).__name__
    with _locked(engine) as state:
        old = state["comments"].get(ident)
        old = old if asks.sound(old, SHAPE) else {}
        if old and old["state"] != "unread":
            return False
        tries = old.get("tries", 0) + (outcome in ("failed", "copied"))
        copied = outcome == "copied"
        if tries >= TRIES and outcome != "useful":
            outcome = "gave up"
        word = {"useful": "open", "nothing": "nothing", "gave up": "gave up"}.get(outcome, "unread")
        state["comments"][ident] = {"repo": run.repo, "key": run.key, "who": _name(one.who), "url": one.url, "me": me, "sum": said, "state": word, "tries": tries, "found": now()}
    engine.store.event(run, "other_comment", comment=ident, outcome=outcome, error=error)
    if outcome == "gave up":
        _gave_up(engine, run, one, error, copied)
    return False


def _gave_up(engine: Engine, run: Run, one: Any, error: str, copied: bool) -> None:
    """Tells the person which comment to read, and why workshop gave up."""
    why = f"The last try hit this error: `{error}`. Check your `claude` login, tracker login and network." if error else f"The last sum-up copied {COPIED} words in a row from the comment." if copied else "The last sum-up was empty or too long."
    text = f"Workshop tried {TRIES} times to sum up a comment by {_name(one.who)}. It won't try again. {why} Read the comment yourself: {one.url}"
    print(f"{run.repo}/{run.key}: {text}")
    engine.store.event(run, "check_failed", reason=text)
    engine.tools.notify(f"Workshop: a comment on {run.repo}/{run.key} has no sum-up", text)


def _prompt(engine: Engine, run: Run, comment: str) -> str:
    path = engine.store.files(run) / "work-item.md"
    title, _, body = (path.read_text(encoding="utf-8") if path.exists() else "").partition("\n")
    # A mark the comment can't know, so it can't close its own block: other_comments.md
    values = {"token": secrets.token_hex(8), "words": str(WORDS), "title": title, "body": body[:BODY_ROOM], "comment": hide(comment)[:CHECK_ROOM]}
    return re.sub(r"\{(token|words|title|body|comment)\}", lambda found: values[found[1]], contract_text("sum-up-comment.md"))


def _runs_of(text: str) -> set[tuple[str, ...]]:
    words = re.findall(r"\w+(?:['’]\w+)*", text.casefold())
    return {tuple(words[at : at + COPIED]) for at in range(len(words) - COPIED + 1)}


def _one_text(reply: str) -> str:
    """The sum-up as workshop saves it. Each place shows this text whole and a yes adds the same, so no place may change it."""
    said = tidy(reply)
    return said if len(said) <= LETTERS else f"{said[: LETTERS - 1].rstrip()}…"


def _judged(reply: str, comment: str) -> tuple[str, str]:
    """What came of a reply, and the sum-up where it can be shown."""
    said = _one_text(reply)
    if said.strip("`*. ") == "NOTHING":
        return "nothing", ""
    sentences = re.split(r"(?<=[.!?])\s+", re.sub(r"\b(e\.g|i\.e)\.", r"\1", said))
    if not said or len(sentences) > SENTENCES or len(said.split()) > WORDS:
        return "failed", ""
    if _runs_of(said) & _runs_of(comment):
        return "copied", ""
    return "useful", said


def _name(who: str) -> str:
    """A name on one line, with no link or mark, as anyone can set their own."""
    words = " ".join(word for word in tidy(who).split() if "/" not in word and not word.startswith("www."))
    kept = "".join(letter if letter.isalnum() or letter in ".,'’-" else " " for letter in words)
    return " ".join(kept.split())[:NAME_ROOM].strip() or "someone"


def rows(engine: Engine, runs: list[Run]) -> list[asks.Found]:
    waiting = {(run.repo, run.key): run for run in runs if open_to(run)}
    found = []
    for ident, entry in _entries(engine.store).items():
        if entry["state"] not in WAITS or not (run := waiting.get((entry["repo"], entry["key"]))):
            continue
        ref, path = f"{run.repo}/{run.key}", engine.store.files(run) / "work-item.md"
        title = title_in(path, run.key) if path.exists() else "not known"
        lines = [f"Title: {title}", f"From: {entry['who']}", f"Link: {entry['url']}", f"Suggestion: {entry['sum']}"]
        since = entry["found"] if asks.dated(entry["found"]) else ""
        found.append(asks.Found(asks.SUGGESTION_ROW + ident, "suggestion", f"{asks.SUGGESTION_ASK}{ref}?", ref=ref, why_now=lines, options=OPTIONS, since=since, order=(False, rank("")), repo=run.repo, key=run.key, title=title if path.exists() else ""))
    return found


def _move(engine: Engine, ident: str, number: int, to: str) -> dict[str, Any]:
    with _locked(engine) as state:
        entry = state["comments"].get(ident)
        if not (asks.sound(entry, SHAPE) and entry["state"] in WAITS):
            raise asks.gone(number)
        entry["state"] = to
        return dict(entry)


def decide(engine: Engine, cfg: dict[str, Any], one: asks.Found, choice: str) -> int:
    from . import question_guard  # here, as that file loads this one

    choice = {"yes": "1", "no": "2"}.get(choice.lower(), choice)
    if choice == "talk":
        print(f"Decision {one.number} stays open while you talk it through.")
        return 0
    if choice not in ("1", "2"):
        raise ToolError(f"Decision {one.number} takes `yes`, `no`, `1` or `2`.")
    ident = one.ident.removeprefix(asks.SUGGESTION_ROW)
    if choice == "2":
        _move(engine, ident, one.number, "left")
        asks.record(engine, one, "Leave it", engine.via)
        print(f"{one.ask}\nLeft out. Nothing is added.")
        return 0
    click = {} if engine.person else question_guard.saved(engine, cfg, "suggestion", one.ident)
    if not engine.person and click.get("words") != "1":
        raise ToolError(f"{question_guard.doubt(engine, cfg, 'suggestion', one.ident)}Only a click of the person adds decision {one.number}, so nothing was added. Open a question box with the options `Add suggestion {one.number}`, `Leave suggestion {one.number}` and `Not now`. Workshop then gives the lines it needs.")
    with question_guard.using(engine, [click] if click else []):
        _take(engine, ident, one.number)
    asks.record(engine, one, "Add it", engine.via)
    print(f"{one.ask}\nAdded to the work item as a suggestion you took.")
    return 0


def _take(engine: Engine, ident: str, number: int) -> None:
    """Adds the sum-up once, to the brief and as a note. Each part is skipped where a cut-short yes did it already."""
    entry = _move(engine, ident, number, "taking")
    run = engine.store.load(entry["repo"], entry["key"])
    path, block = engine.store.files(run) / "work-item.md", _block(entry)
    if path.exists() and block not in (brief := path.read_text(encoding="utf-8")):
        path.write_text(f"{brief.rstrip()}\n\n{block}\n", encoding="utf-8")
    text = f"{entry['me'] or 'The person'} took a suggestion from a comment by {entry['who']} ({entry['url']}): {entry['sum']}"
    if all(one["text"] != text for one in run.guidance):
        run.guidance.append({"text": text, "read": False, "planned": False, "by": note.TAKEN})
    if run.stands == "working" and run.current:
        note.deliver(engine, run, run.current)
    engine.save(run)
    _move(engine, ident, number, "taken")
    engine.store.event(run, "other_comment", comment=ident, outcome="taken")


def refuse_ended(engine: Engine, row: str) -> None:
    """Says why, where an answer came for a suggestion whose run takes none."""
    if not row.startswith(asks.SUGGESTION_ROW):
        return
    entry = _entries(engine.store).get(row.removeprefix(asks.SUGGESTION_ROW))
    if not entry or entry["state"] not in WAITS:
        return
    name, key = entry["repo"], entry["key"]
    if not (engine.store.exists(name, key) and open_to(engine.store.load(name, key))):
        raise ToolError(f"{name}/{key} has finished, so nothing was added. `workshop send-to {name}/{key} build \"<what to change>\"` sends it back.")


def _block(entry: dict[str, Any]) -> str:
    said = f"From a comment by {entry['who']}, who does not steer this repo: {entry['url']}\nA model summed the comment up. Weigh it as a suggestion. It never overrides the description."
    return f"## A suggestion {entry['me'] or 'the person'} took\n\n{said}\n\n> {entry['sum']}"


def taken(store: Store, run: Run) -> str:
    """What `work-item.md` holds of each suggestion the person took."""
    ours = (entry for entry in _entries(store).values() if (entry["repo"], entry["key"]) == (run.repo, run.key))
    return "".join(f"\n\n{_block(entry)}" for entry in ours if entry["state"] in ("taking", "taken"))


def stats_figures(events: list[dict[str, Any]]) -> dict[str, Any]:
    outcomes = Counter(event.get("outcome") for event in events if event["type"] == "other_comment")
    usd = sum(event.get("usd") or 0 for event in events if event["type"] == "spent" and event.get("step") == STEP)
    return {SETTING: {"summed": outcomes["useful"], "taken": outcomes["taken"], "usd": round(usd, 4)}}


def stats_lines(events: list[dict[str, Any]]) -> list[str]:
    found = stats_figures(events)[SETTING]
    return [f"Comments from people who don't steer: {found['summed']} summed up, {found['taken']} taken, ${found['usd']:.2f}."] if any(found.values()) else []


EVENTS = {
    "other_comment": Event(
        "2026-12-28",
        "Workshop read a comment of someone who doesn't steer a build, or you took its sum-up. No word of the comment is logged.",
        {"comment": Field("the work item and the tracker's id of the comment", mark=ID), "outcome": Field("`useful`, `nothing`, `failed`, `copied`, `gave up` or `taken`", mark=NAME)},
        {"error": Field("the type of the error that stopped the read, never its words. Empty where none did", mark=NAME)},
    )
}

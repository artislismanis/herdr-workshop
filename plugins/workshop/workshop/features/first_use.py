"""Stops the first use of each acting command in a Principal chat, to show what it does: first_use.md."""

import re
import shlex
import shutil
from collections.abc import Iterator, Mapping
from itertools import pairwise
from pathlib import Path
from typing import Any

from .. import old_names, short_paths, spacing, tools
from ..acting_guard import Added
from ..pipeline import ID, state_root
from ..shell import ToolError
from ..store import FORMAT, Run, Store
from . import first_use_trial

SHELLS = {shell.partition(" ")[0] for shell in tools.SHELLS}
RUNNERS = re.compile(r"uvx?|pipx|poetry|env|sudo|timeout|python[\d.]*")  # each starts the program that a later word names
OURS = ("workshop", "workshop.__main__")
PIPED = "<stdin>"  # stands for the words `xargs` adds
LOOSE = re.compile(r"""(?<![\w-])workshop(?:\.__main__)?["']?\s+["']?([a-z][a-z-]*)([^\n;|&]*)""")
DOING = {"working": "works", "wait": "waits for the person", "stop": "is stopped", "finished": "has finished its steps"}
OPENING = "Not run yet, and this is no denial. Read the text below, as this is the first use in this chat. If the call still fits, send the same call again."
ADDED = "This is the first use in this chat. Read the text below, as it says what the command does and how to undo it. The state at the end is from before this call."
MOST_ADDED = 10_000  # the characters of added context that Claude Code allows
# The commands that the lighter hook lets run, as a later step can take back, correct or redo them. One that is not here is stopped: first_use_trial.md.
TAKEN_BACK = frozenset(
    "answer apply-edit approve ask claim decisions fix-ci fix-conflict focus follow-up follow-ups hold keep merge-after merge-cancel note override page pr prepare published queue rate reconcile reply resume retry review schedule start sweep talk workstream".split()
)
NO_WAY_BACK = {"start": "--restart", "decisions": "no", "reconcile": "skip", "follow-ups": "skip"}  # the word that makes the form one to stop


class _Unsure(list):
    """The words of a command that can't be read as Bash reads it."""


def _shown(session: str) -> Path:
    return state_root() / "agent-settings" / "first-use" / session


def forget(session: str) -> None:
    """The chat lost what it was shown, so each text comes once more."""
    if (shown := _shown(session)).exists():
        shutil.rmtree(shown)


def _loosely(text: str) -> Iterator[list[str]]:
    """Each command that text names, for text that can't be read as Bash reads it."""
    for found in LOOSE.finditer(spacing.fold(text)):
        yield _Unsure([found[1], *re.sub(r"""["'\\]""", "", found[2]).split()])


def _words(form: str) -> list[str]:
    """The words of one command, with no quotes and no redirects."""
    found, target = [], False
    for kind, said in short_paths._tokens(form):
        if kind == "word" and not target:
            found.append("".join(shlex.split(said)))
        target = kind == "redirect"
    return found


def _code(words: list[str]) -> str:
    """The commands that a shell gets with `-c`."""
    return next((code for option, code in pairwise(words) if re.fullmatch(r"-[a-z]*c", option)), "")


def _calls(command: str) -> Iterator[list[str]]:
    """The words after `workshop`, for each call of it in a Bash command."""
    try:
        forms = [_words(form) for form in sorted(spacing.forms(command))]
    except ValueError:
        yield from _loosely(command)
        return
    for words in filter(None, forms):
        names = [word.rpartition("/")[2] for word in words]
        if names[0] == "eval":
            yield from _calls(" ".join(words[1:]))
        elif names[0] in SHELLS:
            yield from _calls(code) if (code := _code(words)) else _loosely(command)  # with no `-c` it can read its commands from stdin
        elif names[0] in OURS:
            yield words[1:]
        elif names[0] == "xargs" or RUNNERS.fullmatch(names[0]):  # each place counts, as a folder can have the name too
            more = [PIPED] * (names[0] == "xargs")
            yield from ([*words[at + 1:], *more] for at, name in enumerate(names) if name in OURS)


def _acts(words: list[str]) -> bool:
    """Whether workshop refuses these words to a run agent, or they file a follow-up. A wait and a bare `page` change no run."""
    if not words or words[1:2] in (["--help"], ["-h"]) or words[0] == "wait" or words == ["page"]:
        return False
    return words[0] == "follow-up" or any(map(tools.refuses_words, (words, [word for word in words if word != "--json"])))


def _stops(words: list[str]) -> bool:
    """Whether the lighter hook stops this command too. A word the shell or `xargs` fills in could be the one that matters."""
    if isinstance(words, _Unsure) or words[0] not in TAKEN_BACK:
        return True
    word = NO_WAY_BACK.get(words[0])
    return bool(word) and any(said == word or said == PIPED or re.search(r"[$`{]", said) for said in words[1:])


def _folders(command: str, cwd: object) -> Iterator[str]:
    """Each folder the call runs `finish` in. One that an option such as `env -C` picks is left out."""
    for words, folder in short_paths.commands(command, cwd):
        names = [word.rpartition("/")[2] for word in words]
        if names[0] in SHELLS:
            yield from _folders(_code(words), folder)
        elif any(name in OURS and then == "finish" for name, then in pairwise(names)) and not any(re.match(r"-[CD]|--(chdir|directory)", word) for word in words):
            yield folder


def _runs_in(store: Store, folder: str) -> list[str]:
    """The runs in the worktree this folder is in. One that has ended is left out, but not a review, as `finish` still takes that."""
    try:
        here = Path(folder).resolve()
        tree = next((str(path) for path in (here, *here.parents) if (path / ".git").exists()), "")
        return [f"{run.repo}/{run.key}" for run in store.all() if tree and run.worktree == tree and (run.reviewing or not run.over)]
    except (OSError, ValueError, TypeError, KeyError, AttributeError, ToolError):  # a run file that can't be read stops `finish` too
        return []


def _named(store: Store, words: list[str], usage: str, event: Mapping[str, Any]) -> list[str]:
    """Each run or PR the words lead to, going by where the usage of the command has it. A number stands for what its decision or proposed note is about, and `finish` goes by its folder."""
    from .. import reconcile  # here, as only a stopped call needs it
    from . import asks

    plain = [word for word in words[1:] if not word.startswith("--")]
    first = plain[1:2] if words[0] in ("workstream", "reconcile") or plain[:1] in (["off"], ["drop"]) else plain[:1]
    if words[0] == "finish":
        return [ref for folder in _folders(event["tool_input"]["command"], event.get("cwd")) for ref in _runs_in(store, folder)]
    if words[0] in ("decide", "ask", "reconcile"):
        about = reconcile.about if words[0] == "reconcile" else asks.about
        return [ref for number in first for ref in about(store, number)]
    if not re.search("key|url", usage):
        return []
    if re.search(r"<repo> \[?<key>", usage):
        return [f"{plain[0]}/{key}" for key in plain[1:]]
    if words[0] == "merge":
        return [word for word in plain if word.startswith("http")]
    return first


def _find(store: Store, ref: str) -> Run | None:
    if ref.startswith("http"):
        runs = [run for run in store.all() if run.pr == ref.rstrip("/")]
        return next((run for run in runs if not (run.on_a_pr or run.solo or run.independent)), runs[0] if runs else None)
    repo, _, key = ref.rpartition("/")
    return store.load(repo, key) if repo else store.find(key)


def _state(store: Store, ref: str) -> str:
    """Where a run is and why. It reads the run file alone, with no lock."""
    from .principal_wait import quoted  # here, as only a stopped call needs it

    try:
        if (run := _find(store, ref)) is None:
            return f"The state of {ref} is unknown, as no run has that PR."
        doing = "waits" if run.stands == "working" and (run.held or run.on_hold or run.wake_at or run.queued_at) else DOING[run.stands]
        place = f"at `{run.current['id']}`" if run.current else "past its last step"
        said = f"{run.repo}/{run.key} is {place} and {doing}."
    except (OSError, ValueError, TypeError, KeyError, AttributeError, ToolError):
        return f"The state of {ref} is unknown, as workshop can't read a run for it."
    if why := run.reason or run.held or run.outcome_text:
        said += f" Why: {quoted(why)}."
    if run.hold_reason:
        said += f" On hold: {quoted(run.hold_reason)}."
    return said + (" A note on it is unread." if run.unread_note else "")


def message(event: Mapping[str, Any], cfg: Mapping[str, Any] = {}) -> str:
    """What to say instead of running this Bash call, or nothing. An `Added` text goes with the call, which runs. It starts no program. Where it can't keep its record it says nothing, or each such call would be stopped for good."""
    command = (event.get("tool_input") or {}).get("command", "")
    session, helper = str(event.get("session_id") or ""), str(event.get("agent_id") or "")
    if "workshop" not in command or not re.fullmatch(ID, session) or helper and not re.fullmatch(ID, helper):
        return ""
    calls = [words for words in _calls(command) if _acts(words)]
    marks = {words[0]: _shown(session) / f"{words[0]}.{helper}" for words in calls}  # a file for each, so two calls at once lose nothing
    try:
        new = {name: mark for name, mark in marks.items() if not mark.exists()}
        if not new or next(old_names.unmoved(state_root(), FORMAT), ""):
            return ""
        from ..__main__ import help_text  # here, as that file imports the caller of this one

        texts = {name: help_text(name) for name in new}
        _shown(session).mkdir(parents=True, exist_ok=True)
        for mark in new.values():
            mark.touch()
    except (OSError, ToolError):  # with a broken feature file, the command says so itself
        return ""
    store = Store(state_root(), make=False)
    refs = dict.fromkeys(ref for words in calls if words[0] in new for ref in _named(store, words, texts[words[0]].partition("\n")[0], event))
    states = [_state(store, ref) for ref in refs] or ["The state of the run is unknown, as workshop finds none for this call."]
    said = [*texts.values(), "\n".join(states)]
    if first_use_trial.lighter(cfg, session) and not any(_stops(words) for words in calls if words[0] in new):
        if len(added := "\n\n".join([ADDED, *said])) <= MOST_ADDED:
            return Added(added)
    return "\n\n".join([OPENING, *said])

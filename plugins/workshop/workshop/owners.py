"""Who settles each waiting item, the person or the Principal: features/asks.md, Who settles each one."""

import re
from functools import cached_property
from pathlib import Path
from typing import Any

from . import transcripts
from .backlog import SNAPSHOT
from .boardview import Landing, Row, heading
from .engine import Engine
from .engine_base import MERGES, UNMERGED, at_gate, pr_key
from .engine_steps import BLOCKED_AT_TRUST
from .features import asks, second_check
from .launch import acts_of
from .merging import names_it, naming, of_pr, saved_landing
from .reason_codes import CONFLICT_CALLS, ON_HOLD, REVIEW_CALL, UNKNOWN, WAITING, own_code
from .shell import ToolError
from .store import Run, Store, by_run, read_state
from .without_me import allowed, opened_by, passed_by_hand

PERSON, PRINCIPAL = "person", "principal"
NO_CHAT = "No Principal chat runs."
NO_RULE = "No rule gives it an owner, so it is yours."
CODE_OWNERS = {  # one for each of CODES, which a test holds it to
    "gate": (PERSON, "Only your click settles a gate."),
    "rule": (PERSON, "A rule stopped it, so you check it."),
    "changed": (PERSON, "Something changed outside workshop, so you check it."),
    "budget": (PERSON, "Spending more of your money is your call."),
    "clash": (PERSON, "The Principal has already weighed this clash."),
    **dict.fromkeys((UNKNOWN, ON_HOLD), (PERSON, NO_RULE)),
    **{code: (PRINCIPAL, f"The Principal can deal with a `{code}` stop.") for code in ("failed", "broken", "report", "denied", "files", "base", "usage", "github", "question", "rounds", "conflict", "fresh-read")},
}
# Yours whatever the code, by the start of a stop or the words workshop puts after an error, as the rest can quote an agent or a tool.
YOURS = (
    (rf"Agent \S+ {re.escape(WAITING)}|(?s:\S+ failed: .*(\. Press esc in its pane, then retry\.|\bagent_blocked\b.*\. Look in the agent's pane))", "Only you answer a prompt in a pane."),
    (rf"\S+ {re.escape(BLOCKED_AT_TRUST)}", "Only you accept the trust prompt."),
    (r"login:", "Only you can log in again."),
    (re.escape(REVIEW_CALL), "The AI review needs your call."),
    ("|".join(map(re.escape, CONFLICT_CALLS)), "A conflict needs your call."),
    (rf"Merging the PR's head, \S+, {re.escape(UNMERGED)}", "Commits by someone else are yours to check."),
    (r"The diff you said yes to may be only partly applied", "A protected edit may be only partly applied."),
)
THEIRS = {  # by code, the start of a stop that is the Principal's
    "rule": (r"\S+ changed lockfiles: (?:(?! left processes running).)+\. Workshop put them back\.\Z", "Workshop put the lockfiles back, so the Principal can go on."),
    "changed": (r"The proof's \S+ run can't be trusted, as the files under it changed\.", "The Principal can run the proof again."),
}
KINDS = {  # of an item with no run and no merge
    "lead": (PERSON, "The Principal put this question to you."),
    "queue": (PERSON, "Queueing it takes your click."),
    "suggestion": (PERSON, "Taking a suggestion takes your click."),
    "draft": (PERSON, "Filing a follow-up is your pick."),
    "red": (PERSON, "A red base is yours to fix."),
    "review": (PERSON, "Someone else's PR is yours to review."),
    "respond": (PERSON, "Answering your reviewers is yours."),
    **dict.fromkeys(("fix", "ready"), (PERSON, NO_RULE)),
}


def principal_live(store: Store) -> bool:
    """Whether a session runs in the folder of the Principal. One record that can't be read, of any session, means no."""
    home = (store.root / "principal").resolve()
    try:
        return any([Path(one["cwd"]).resolve() == home for one in transcripts.running()])
    except (OSError, ValueError, RuntimeError):  # RuntimeError covers a record nested too deep
        return False


class Saved:
    """What workshop reads once for each list, so its items agree."""

    def __init__(self, engine: Engine, cfg: dict[str, Any], live: bool, runs: list[Run] | None = None, events: list[dict[str, Any]] | None = None) -> None:
        self.engine, self.cfg, self.live, self.given = engine, cfg, live, events
        self.runs = engine.store.all() if runs is None else runs

    @cached_property
    def events(self) -> list[dict[str, Any]]:
        return self.engine.store.history() if self.given is None else self.given

    @cached_property
    def logged(self) -> dict[tuple[str, str], list[dict[str, Any]]]:
        return by_run(self.events)

    @cached_property
    def landing(self) -> Landing:
        return saved_landing(self.engine.store, self.cfg, logged=self.logged)

    @cached_property
    def heads(self) -> dict[str, str]:
        return {pr["url"]: pr.get("head", "") for pr in read_state(self.engine.store, SNAPSHOT).get("prs", {}).get("items", [])}

    @cached_property
    def decisions(self) -> list[asks.Found] | None:
        """Each open gate and each question from the Principal, or None where they can't be read."""
        try:
            return asks.holding(self.engine, strict=True)
        except ToolError:
            return None


def owner_of(saved: Saved, item: asks.Found | Row) -> tuple[str, str]:
    """Who settles a row of the board or a card of `needs-you`, and why in one sentence."""
    if not saved.live:
        return PERSON, NO_CHAT
    if isinstance(item, Row):
        if item.red:
            return KINDS["red"]
        if not item.asked:
            if item.run and heading(item.run) == "Needs you":
                return _of_run(saved, item.run)
            if item.pr and item.pr["move"] == "you" and item.word in asks.TO_DO:
                return KINDS[asks.TO_DO[item.word][0]]
            return _of_merge(saved, item.url)
        item = item.asked
    if item.run:
        return _of_run(saved, item.run)
    return _of_merge(saved, item.url) if item.kind == "merge" else KINDS[item.kind]


def _of_run(saved: Saved, run: Run) -> tuple[str, str]:
    if run.your_turn:
        return PERSON, "It waits for you to talk."
    if run.stands not in ("stop", "wait"):
        return PERSON, "A draft waits for your review."
    if at_gate(run):
        return PERSON, "Only your click settles a gate."
    if run.analysing and run.stands == "wait" and run.current is None:
        return PERSON, "Publishing a page takes your go."
    if run.edit_digest:
        return PERSON, "Only you say yes to a protected edit."
    if (saved.engine.store.files(run) / MERGES).exists():
        return PERSON, "An approve and merge goes out in your name."
    if why := next((why for words, why in YOURS if re.match(words, run.reason)), ""):
        return PERSON, why
    if run.reason.startswith("ai-review still says ") and asks.began_at(run, saved.logged, saved.runs) not in ("low", "medium"):
        return PERSON, "The AI review ran out of rounds on a run not rated `low` or `medium` risk."
    code = own_code(run)
    if code in THEIRS and re.match(THEIRS[code][0], run.reason):
        return PRINCIPAL, THEIRS[code][1]
    return CODE_OWNERS.get(code, (PERSON, NO_RULE))


def _of_merge(saved: Saved, url: str) -> tuple[str, str]:
    """For the Principal only where saved files let it merge this PR and each open one below it."""
    if not url or not (run := next(iter(opened_by(saved.runs, url)), None)):
        return PERSON, "Saved files can't rate this PR, as no run opened it."
    layers = [run, *saved.engine.store.stacked_on(run)]
    if layers[-1].below:
        return PERSON, "Saved files can't rate a PR below it."
    for layer in layers:
        if layer is not run and (layer.merged_by or layer.pr in saved.landing.merged):
            continue
        if why := _bar(saved, layer, url if layer is run else layer.pr):
            return PERSON, why
    return PRINCIPAL, "`without_me` lets the Principal merge it."


def _bar(saved: Saved, run: Run, url: str) -> str:
    """Why the Principal can't merge the PR of this run, as far as saved files say, or nothing."""
    cfg, name, landing = saved.cfg, run.repo, saved.landing
    if "merge" not in acts_of(cfg):
        return "`[operator] act` leaves out `merge`."
    if name not in cfg.get("repos", {}) or not (listed := allowed(cfg, name, "merge")):
        return f"`repos.{name}.without_me` allows no merge."
    if not (cell := landing.cell(run)):
        return "Saved files can't rate this PR, as it lacks a size or a risk."
    if cell not in listed:
        return f"`repos.{name}.without_me.merge` leaves out `{cell}`."
    if run.stands != "finished" or run.over and run.current:
        return "Its run hasn't finished."
    if run.hold_reason or run.merge_after:
        return "It is on hold, or waits for another merge."
    if of_pr(landing.cancelled, url):
        return "You cancelled its merge."
    if url in landing.dropped:
        return "Your go on it was dropped."
    verdict = landing.verdicts.get("prs", {}).get(url, {})  # one the tick only leaves is the Principal's: features/land.md
    if verdict.get("kind") == "refuse" or verdict.get("why", "").endswith(second_check.YOURS):
        return "Its merge failed, or only you can clear its hold."
    if second_check.bars(saved.engine, cfg, name, url, saved.heads.get(url, ""), saved.runs, saved.events):
        return "Its second check holds the merge."
    if any(pr_key(one.pr) == pr_key(url) or one.repo == name and one.branch == run.branch != "" for one in passed_by_hand(saved.events, saved.runs, "security")):
        return "Its security step was passed by hand."
    if saved.decisions is None:
        return "Saved questions can't be read, so it is yours."
    named = naming(name, [run.key], url)
    return "An open decision names it." if any(names_it(one, named) for one in saved.decisions) else ""

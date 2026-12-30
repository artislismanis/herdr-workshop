"""Tests up to four finished PRs on one CI run, and merges them all at once where it passes: merge_together.md."""

import re
import secrets
from collections import defaultdict
from collections.abc import Callable, Mapping
from contextlib import suppress
from functools import partial
from pathlib import Path
from statistics import median
from typing import Any

from .. import basewatch, merge_reads
from ..boardview import number_of
from ..engine import STOPS, Engine
from ..engine_base import BASES, CI_MINUTES, CI_SETTLE, FAILED_CHECKS, MERGED_PRS, MERGING, TICK_MERGE_LEFT, TICK_MERGES, ci_state, pr_key, unfinished
from ..etags import _fits
from ..events import ID, NAME, NUMBER, Event, Field
from ..launch import repo_of
from ..merging import TICK_MERGE_LOCK, UNPASSED, _finish_or_end, carries, checks_stop, delivered, give_up, hold, land_now, leave_draft, leave_for_good, local_hold, mark_tick_merge, merge_stop, merged_by_tick, note_merged, off_target, refused_to, required_by, run_over, settled, sole, target_of, tell_left, tick_merge_on, went_back
from ..shell import ToolError, passes
from ..store import Run, Store, read_state, stamp
from ..tick import log_change
from ..tools import HeadMoved, owner_repo
from ..without_me import allowed, skips_review

STATE = "merge-trials.json"  # by repo: the trial at work, the heads that merge apart, and the merged PRs GitHub has yet to show
MARK = "merge-trial-mark.json"  # in a file of its own, as it finds the trials of this install once STATE is lost
MOST = 4
BRANCH = "merge-trial/"  # then the mark of the install and the start of the commit it pushed, so a branch says by itself whose it is and if someone else pushed to it
ANY_TRIAL = re.compile(rf"{BRANCH}[0-9a-f]{{8}}-[0-9a-f]{{12}}")
OLD = {"path": str, "base": str, "on": str, "branch": str, "tip": str, "heads": dict, "pr": str, "at": int | float, "since": int | float, "rerun": str, "red_at": int | float, "result": dict}
TRIAL = OLD | {"sent": dict, "stop": str, "goes": list}
LATE = {"head": str, "at": int | float, "go": bool}

EVENTS = {
    "merge_trial": Event(
        "2026-12-29",
        "A trial of several finished PRs on one CI run came to its end. Where it passed, they all merged.",
        {
            "prs": Field("the links of the PRs in it, in merge order", mark=ID),
            "result": Field("`passed`, `failed`, or `ended` where nothing merged and no check is to blame", mark=NAME),
            "minutes": Field("from the start of the trial to the end of its last check, a rerun included. Null where it ended with no result, or a clock moved back", mark=NUMBER),
            "pr": Field("the link of the trial PR, or blank where none opened", mark=ID),
            "base": Field("the commit of the base it started from", mark=ID),
            "reran": Field("whether its failed checks ran again", mark=NUMBER),
            "moved": Field("whether the base or a PR in it moved before the result", mark=NUMBER),
            "checks": Field("the names of the failed checks"),
            "why": Field("why it ended with no merge, or got no rerun. It also says where its PR or its branch stays on GitHub"),
        },
    )
}


def check_config(cfg: Mapping[str, Any]) -> str:
    wrong = next((name for name, table in cfg.get("repos", {}).items() if not isinstance(table.get("merge_together", False), bool)), "")
    return f"repos.{wrong}.merge_together must be true or false" if wrong else ""


def is_on(cfg: Mapping[str, Any], name: str) -> bool:
    return cfg["repos"].get(name, {}).get("merge_together") is True


def load(store: Store) -> dict[str, dict[str, Any]]:
    """The saved state, where a part of the wrong shape counts as none. A trial that older code saved never merges, as nothing says its PRs were asked about it."""

    def trial(one: Any) -> dict[str, Any]:
        if _fits(one, TRIAL):
            return one
        return one | {"sent": {}, "stop": "an older workshop started it", "goes": []} if _fits(one, OLD) else {}

    found = {name: one for name, one in read_state(store, STATE).items() if isinstance(one, dict)}
    return {name: {"trial": trial(one.get("trial")), "apart": one["apart"] if isinstance(one.get("apart"), dict) else {}, "late": {url: late for url, late in one["late"].items() if _fits(late, LATE)} if isinstance(one.get("late"), dict) else {}} for name, one in found.items()}


def opened(engine: Engine, name: str) -> tuple[dict[str, Any], Callable[[], None]]:
    """The state of one repo, and what saves it."""
    state = load(engine.store)
    return state.setdefault(name, {"trial": {}, "apart": {}, "late": {}}), partial(engine.store.write, STATE, state)


def named(urls: Any) -> str:
    *others, last = [f"#{number_of(url)}" for url in urls]
    return f"{', '.join(others)} and {last}" if others else last


def first_in_line(engine: Engine, name: str, url: str = "") -> str:
    """Why no merge but the trial's starts in this repo, or a blank. It calls nothing."""
    if not (one := load(engine.store).get(name)):
        return ""
    if pr_key(url) and pr_key(url) in map(pr_key, one["late"]):
        return "it went in with a trial, and GitHub has yet to say it merged"
    if not (heads := one["trial"].get("heads")):
        return ""
    return f"it is in a trial of {named(heads)}, which merges them together" if url in heads else f"it waits for a trial of {named(heads)}, which goes first"


def refusal(engine: Engine, cfg: dict[str, Any], name: str, url: str) -> str:
    """Why nobody merges this PR where it is a trial, or a blank."""
    key = pr_key(url)
    saved = key and any(one["trial"] and pr_key(one["trial"]["pr"]) == key for one in load(engine.store).values())
    if saved or is_on(cfg, name) and ANY_TRIAL.fullmatch(engine.tools.head_branch(url)):  # the branch tells it where the file is lost
        return "it is a trial of other PRs, which workshop alone merges, once CI passes on it"
    return ""


def stop(engine: Engine, url: str) -> bool:
    """Ends the trial this PR is in at your word, before it merges. Whether there was one."""
    state, key = load(engine.store), pr_key(url)
    for one in state.values():
        trial = one["trial"]
        inside = trial and key in map(pr_key, trial["heads"])
        if inside and trial["sent"] or key in map(pr_key, one["late"]):
            raise ToolError(f"{url} is merging with a trial already, so it can't be cancelled.")
        if inside and not trial["result"]:
            trial["stop"] = f"you cancelled the merge of #{number_of(url)}"
            engine.store.write(STATE, state)
            return True
    return False


def watched(store: Store) -> dict[str, dict[str, Any]]:
    """What `merge-soon` looks at: each open trial by its PR, and each PR that GitHub has yet to show as merged."""
    found: dict[str, dict[str, Any]] = {}
    for one in load(store).values():
        found |= {url: {"late": late} for url, late in one["late"].items()}
        found |= {one["trial"]["pr"]: {"trial": one["trial"]}} if one["trial"].get("pr") else {}
    return found


def news(engine: Engine, url: str, entry: dict[str, Any]) -> tuple[Any, ...] | None:
    """What a trial or a late PR reads where a turn can move it on, else None. A turn is made again once it reads otherwise."""
    if "late" in entry:
        state = engine.tools.pr_state(url, fresh=True)["state"]
        return (state,) if state != "OPEN" else None
    trial, now = entry["trial"], engine.tools.health(url, fresh=True)
    if trial["stop"] or trial["result"] or now["state"] != "OPEN" or now["head"] != trial["tip"]:
        return trial["stop"], now["state"], now["head"]
    if not now["checks"] or unfinished(now["checks"]):
        return None
    slug = owner_repo(url)
    base = engine.tools.commit_sha(slug, trial["base"])
    return now["checks"], trial["rerun"], engine.tools.checks_done(url), engine.clock() - trial["since"] >= CI_SETTLE, base, engine.tools.commit_checks(slug, base), [engine.tools.checks(pr) for pr in trial["heads"]]


def tick_ended(engine: Engine, cfg: dict[str, Any]) -> None:
    """Moves on the trial of each repo where the tick starts no merge, such as one whose setting has gone. merge_by_tick.py moves on the others."""
    names = [name for name, one in load(engine.store).items() if (one["trial"] or one["late"]) and name not in engine.trials]
    if not names or engine.store.across_held():
        return
    engine.tools.cool()
    with sole(engine, TICK_MERGE_LOCK) as mine:
        for name in names if mine else ():
            turn(engine, cfg, name)


def turn(engine: Engine, cfg: dict[str, Any], name: str) -> None:
    """Moves on the trial of a repo, and the PRs of the last one. It costs no call where there are none."""
    one, save = opened(engine, name)
    if not (one["trial"] or one["late"]):
        return
    engine.trials.add(name)
    follow(engine, cfg, name, one, save)
    if one["trial"]:
        advance(engine, cfg, name, one, save)
        if not one["trial"]:
            follow(engine, cfg, name, one, save)


def advance(engine: Engine, cfg: dict[str, Any], name: str, one: dict[str, Any], save: Callable[[], None]) -> None:
    why = ""
    try:
        go_on(engine, cfg, name, one, save)
    except STOPS as failed:  # the next look goes on from what is saved
        why = f"merging PRs together: {failed}"
        engine.unanswered.add(one["trial"].get("pr", ""))
    log_change(engine, f"merge_together repo {name}", why, name, "merge_together")


def go_for(engine: Engine, url: str) -> dict[str, Any]:
    """The saved merge of the PR where it is your own go for code you saw, else nothing."""
    entry = engine.store.read(MERGING).get(url, {})
    return {} if any(entry.get(mark) for mark in ("tick", "no_go", "typed", "fixing", "fixed", "aside")) else entry


def in_line(engine: Engine, cfg: dict[str, Any], name: str) -> list[Run]:
    """The finished PRs with nothing against them in the saved files, in the order the tick merges them."""
    saved, tried = engine.store.all(), engine.store.read(TICK_MERGES)
    out = {layer for url, entry in engine.store.read(MERGING).items() for layer in entry.get("stack", [url])}
    out |= engine.store.read(TICK_MERGE_LEFT).keys() | engine.store.read(MERGED_PRS).keys() | load(engine.store).get(name, {}).get("late", {}).keys()
    found = [r for r in saved if r.repo == name and r.pr and r.pr not in out and not (r.below or r.merge_after or r.merged_by) and delivered(saved, name, r.pr) == r]
    return sorted([r for r in found if not local_hold(engine, cfg, r.pr)[0]], key=lambda r: r.pr not in tried)


def apart(engine: Engine, name: str) -> set[str]:
    """The PRs of a failed trial that are open at the head it tested, so each merges alone. GitHub says so, as your go needs no run."""
    one, save = opened(engine, name)
    if not one["apart"]:
        return set()
    kept = {}
    for url, head in one["apart"].items():
        with suppress(*STOPS):  # one that can't be read stays apart
            now = engine.tools.health(url, fresh=True)
            if now["state"] != "OPEN" or now["head"] != head:
                continue
        kept[url] = head
    if kept != one["apart"]:
        one["apart"] = kept
        save()
    return set(kept)


def weigh(engine: Engine, cfg: dict[str, Any], name: str, url: str, base: str, screen: bool = False) -> tuple[str, str, str]:
    """What holds a PR out of a trial, as hold() gives it, and its head. One with your go is held to the rules of a go. With screen, it is a first look that the tick saves the answers of."""
    pr = engine.tools.pr_state(url, fresh=True)
    head, checks = engine.tools.checks(url)
    if pr["state"] != "OPEN":
        return "leave", "it is no longer open", head
    if pr["baseRefName"] != base:
        return "leave", f"it goes into {pr['baseRefName']}", head
    if entry := go_for(engine, url):
        return *go_hold(engine, cfg, url, entry, pr, head, checks), head
    marked = engine.store.read(TICK_MERGES).get(url, {})
    if not pr["isDraft"] and head not in (marked.get("ready"), marked.get("asked")):
        return "leave", "you marked it ready, so it waits for your go", head
    if marked.get("head") == head:
        return "leave", "the tick already tried this commit", head
    kind, why = hold(engine, cfg, url, head, ahead=screen)
    if not (kind or screen) and (why := refused_to(engine, cfg, url, person=False)):
        kind = "leave"
    return kind, why, head


def go_hold(engine: Engine, cfg: dict[str, Any], url: str, entry: dict[str, Any], pr: dict[str, Any], head: str, checks: list[dict[str, str]]) -> tuple[str, str]:
    base = pr["baseRefName"]
    if head != entry["from"] and not carries(engine, cfg, url, entry, head):
        return "leave", "it was pushed to after your go"
    if entry["run"] and run_over(engine, entry["run"]):
        return "leave", f"{entry['run']}, the run that listed it, is over"
    if engine.tools.open_stack(url):
        return "leave", "it is in a stack"
    if why := off_target(entry, target_of(engine, url, base, base)) or went_back(engine, pr, url, entry["run"], ""):
        return "leave", why
    if ci_state(checks) == "failed":
        return "leave", UNPASSED
    if head == entry["from"] and not (entry.get("ready") or entry.get("level")):
        return "held", "its branch is being brought up to date"
    if not settled(engine, cfg, url, entry, checks, base):
        return "wait", UNPASSED
    why = refused_to(engine, cfg, url, person=True, fresh=True)
    return ("leave", why) if why else ("", "")


def overrides(engine: Engine, cfg: dict[str, Any], name: str, heads: Mapping[str, str]) -> bool:
    """Whether each of these PRs could use the admin override alone."""
    return all(skips_review(engine, cfg, name, url, go_for(engine, url) or None, {url: head}) for url, head in heads.items())


def ordered(engine: Engine, beside: str) -> dict[str, set[str]]:
    """Each unmerged PR with an order to merge in, in the repo of the one beside it. With it go its head on GitHub and what workshop last pushed to it."""
    found: dict[str, set[str]] = {}
    for run in engine.store.all():  # a run that is over too, as its order still counts
        if run.merge_after and not run.merged_by and pr_key(run.pr).partition("#")[0] == pr_key(beside).partition("#")[0]:
            found.setdefault(run.pr, set()).add(run.pushed)
    now = {url: engine.tools.pr_state(url, fresh=True) for url in found}
    return {url: pushed | {now[url]["headRefOid"]} for url, pushed in found.items() if now[url]["state"] != "MERGED"}


def drags_in(engine: Engine, path: Path, on: str, url: str, head: str, orders: Mapping[str, set[str]]) -> str:
    """The PR with an order to merge in whose commits this one brings to the base too, or a blank. A merge commit would merge both."""
    brings = engine.tools.commits_since(path, on, head) if orders else set()
    return next((other for other, commits in orders.items() if pr_key(other) != pr_key(url) and commits & brings), "")


def start(engine: Engine, cfg: dict[str, Any], name: str) -> str:
    """Starts a trial where two or more PRs can join it. Gives why no other merge starts then, or a blank."""
    why = found = ""
    try:
        found = begin(engine, cfg, name)
    except STOPS as failed:  # PRs merge one at a time meanwhile
        why = f"starting a trial of PRs: {failed}"
    log_change(engine, f"merge_together start {name}", why, name, "merge_together")
    return first_in_line(engine, name) or found


def begin(engine: Engine, cfg: dict[str, Any], name: str) -> str:
    """Joins the PRs in the clone, saves the trial and opens it. What a pick waits for where the base has yet to pass."""
    one, save = opened(engine, name)
    saved = {url: entry for url, entry in engine.store.read(MERGING).items() if repo_of(cfg, url)[0] == name}
    goes = [url for url in saved if go_for(engine, url)]
    if any(url not in goes and not entry.get("aside") for url, entry in saved.items()) or any(entry.get("sent") and repo_of(cfg, url)[0] == name for url, entry in engine.store.read(TICK_MERGES).items()):
        return ""  # a merge is at work
    runs = in_line(engine, cfg, name)
    if len(goes) + len(runs) < 2:
        return ""
    tools, table = engine.tools, cfg["repos"][name]
    path, base = Path(table["path"]).expanduser(), table.get("base", "main")
    found: dict[str, str] = {}
    ahead: dict[str, str] = {}
    for url in goes:
        kind, _, head = weigh(engine, cfg, name, url, base)
        if kind not in ("", "wait") or one["apart"].get(url) == head:
            return ""  # your go is never kept waiting for a PR of the tick, so it merges alone first
        found[url] = head
    for run in runs:
        kind = head = why = ""
        try:
            kind, _, head = merge_reads.settled(engine, run, partial(weigh, engine, cfg, name, run.pr, base, screen=True))
        except STOPS as failed:
            if passes(failed):
                raise
            why = f"looking at {run.pr} for a trial: {failed}"
        log_change(engine, f"merge_together {run.pr}", why, name, run.key)
        if head and one["apart"].get(run.pr) != head:
            found |= {run.pr: head} if not kind else {}
            ahead |= {run.pr: head} if kind == "ahead" else {}
    if len(found) + (0 if goes else len(ahead)) < 2:
        return ""
    first = next(iter(found | ahead))
    why = tools.no_merge_commit(first, base)
    if not why and tools.review_asked(first, base) and not overrides(engine, cfg, name, found | ahead):
        why = f"{base} asks for an approval, and a PR in line can't use the admin override"
    if not why and table.get("commands", {}).get("touched") and not required_by(engine, name, first, base, note=False):
        why = f"workshop finds no check that {base} requires, and qa left the full suite to CI"
    log_change(engine, f"merge_together rules {name}", why and f"no trial starts, so PRs merge one at a time: {why}", name, "merge_together")
    if why:
        return ""
    if len(found) < 2:
        engine.next_up[first] = {"from": (found | ahead)[first], "branch": base, "since": 0, "level": True}
        return f"it waits for the checks on {base}, and goes into a trial then"
    heads, on, tip = join(engine, cfg, name, path, base, found)
    if len(heads) < 2:
        return ""
    now = engine.clock()
    one["trial"] = {"path": str(path), "base": base, "on": on, "branch": f"{BRANCH}{install_mark(engine)}-{tip[:12]}", "tip": tip, "heads": heads, "pr": "", "at": now, "since": now, "rerun": "", "red_at": 0, "result": {}, "sent": {}, "stop": "", "goes": [url for url in heads if url in goes]}
    save()
    engine.trials.add(name)
    advance(engine, cfg, name, one, save)
    return ""


def join(engine: Engine, cfg: dict[str, Any], name: str, path: Path, base: str, found: Mapping[str, str]) -> tuple[dict[str, str], str, str]:
    """The heads that go in, the tip of the base and the commit that joins them. Each PR is weighed again here, as the first look can rest on saved answers."""
    tools = engine.tools
    sweep(engine, path, f"{BRANCH}{install_mark(engine)}-")
    on = tip = tools.commit_sha(owner_repo(next(iter(found))), base)
    tools.fetch_refs(path, f"refs/heads/{base}", *(f"refs/pull/{number_of(url)}/head" for url in found))
    heads: dict[str, str] = {}
    orders = ordered(engine, next(iter(found)))
    for url, head in found.items():
        if len(heads) == MOST:
            break
        kind, _, now = weigh(engine, cfg, name, url, base)
        if now != head or kind and not (kind == "wait" and go_for(engine, url)) or drags_in(engine, path, on, url, head, orders):
            continue
        if made := tools.join_heads(path, tip, head, f"{tools.pr_title(url)} (#{number_of(url)})"):
            tip, heads[url] = made, head
    return heads, on, tip


def install_mark(engine: Engine) -> str:
    """The same for each trial of this install, and for no other install."""
    mark = read_state(engine.store, MARK).get("mark")
    if not (isinstance(mark, str) and re.fullmatch("[0-9a-f]{8}", mark)):
        mark = secrets.token_hex(4)
        engine.store.write(MARK, {"mark": mark})
    return mark


def sweep(engine: Engine, path: Path, ours: str) -> None:
    """Clears up a trial of this install whose saved state was lost. One that GitHub refuses to clear stays."""
    live = {one["trial"]["branch"] for one in load(engine.store).values() if one["trial"]}  # two names in the config can be one repo on GitHub
    for branch, tip in engine.tools.branches_like(path, f"{ours}*").items():
        if ANY_TRIAL.fullmatch(branch) and branch not in live:
            close(engine, path, branch)
            if branch == ours + tip[:12]:
                engine.tools.drop_branch(path, branch, tip)


def close(engine: Engine, path: Path, branch: str) -> str:
    """Closes the open PR of the branch. Why GitHub refused that, or a blank."""
    try:
        if pr := engine.tools.find_pr(path, branch):
            engine.tools.close_pr(pr)
    except ToolError as refused:
        if passes(refused):
            raise
        return f"GitHub refused to close its PR: {refused}"
    return ""


def go_on(engine: Engine, cfg: dict[str, Any], name: str, one: dict[str, Any], save: Callable[[], None]) -> None:
    """The next step of a trial. Each is saved before it is made, so a tick killed in it is picked up from there."""
    trial, path = one["trial"], Path(one["trial"]["path"])

    def keep(**now: Any) -> None:
        trial.update(now)
        save()

    def logged() -> int:
        return sum(event["type"] == "merge_trial" and event["repo"] == name for event in engine.store.history())

    def within_limit(act: Callable[[], Any], instead: Callable[[Exception], Any]) -> Any:
        """What act gives, or what instead makes of its failure once the time limit has passed. Every other merge waits for the trial until then."""
        try:
            return act()
        except STOPS as failed:
            if not timed_out(engine, trial):
                raise
            return instead(failed)

    if engine.clock() < trial["since"]:  # the clock moved back, which would stretch the limit
        keep(since=engine.clock())
    if not trial["result"]:
        if not (found := next_step(engine, cfg, name, trial, keep)):
            return
        went_in = found["result"] == "passed"
        found |= {"moved": not went_in and within_limit(partial(moved, engine, trial), lambda failed: True), "logged": logged()}
        one["apart"] |= found.pop("apart")
        if went_in:
            one["late"] |= {url: {"head": head, "at": engine.clock(), "go": url in trial["goes"]} for url, head in trial["heads"].items()}
        keep(result=found, since=engine.clock())
        if went_in:  # the base has moved
            engine.looks.clear()
            engine.tools.cool()
    result = trial["result"]
    merged = result["result"] == "passed"
    if merged and trial["pr"] not in engine.store.read(BASES):
        basewatch.record(engine, name, trial["pr"], trial["base"], trial["sent"]["files"])  # once for them all, as GitHub can name no merge commit for a PR in it
    refused = "" if merged else within_limit(partial(close, engine, path, trial["branch"]), lambda failed: f"Its PR can still be open, as closing it failed for {CI_MINUTES} minutes: {failed}")
    left = within_limit(partial(engine.tools.drop_branch, path, trial["branch"], trial["tip"]), str)
    why = ". ".join(filter(None, (result["why"], refused, left and f"The branch {trial['branch']} stays on GitHub: {left}")))
    if logged() <= result["logged"]:  # else a tick died right after it logged this
        engine.store.note(name, "merge", "merge_trial", prs=list(trial["heads"]), result=result["result"], minutes=result["minutes"], pr=trial["pr"], base=trial["on"], reran=result["reran"], moved=result["moved"], checks=result["checks"], why=why)
    one["trial"] = {}
    save()


def verdict(trial: dict[str, Any], result: str, done: float = 0, checks: list[str] | None = None, why: str = "", apart: Mapping[str, str] | None = None) -> dict[str, Any]:
    """apart has each PR that no trial takes again at that head."""
    took = done - trial["at"]
    return {"result": result, "minutes": round(took / 60, 1) if done and took >= 0 else None, "reran": bool(trial["rerun"]), "checks": checks or [], "why": why, "apart": dict(apart or {})}


def ended(trial: dict[str, Any], why: str, apart: Mapping[str, str] | None = None) -> dict[str, Any]:
    return verdict(trial, "ended", why=why, apart=apart)


def moved(engine: Engine, trial: dict[str, Any]) -> bool:
    slug = owner_repo(next(iter(trial["heads"])))
    try:
        return engine.tools.commit_sha(slug, trial["base"]) != trial["on"] or any(engine.tools.checks(url)[0] != head for url, head in trial["heads"].items())
    except ToolError as gone:  # such as a base someone deleted
        if passes(gone):
            raise
        return True


def timed_out(engine: Engine, trial: dict[str, Any]) -> bool:
    return engine.clock() - trial["since"] >= CI_MINUTES * 60


def next_step(engine: Engine, cfg: dict[str, Any], name: str, trial: dict[str, Any], keep: Callable[..., None]) -> dict[str, Any]:
    """The verdict on a trial, or nothing while it goes on. Past its limit no failure keeps it, but one whose merge was asked for is never ended before GitHub says if it merged."""
    if trial["sent"]:
        found = sent(engine, trial, keep)
        if found or trial["sent"]:
            return found
        if timed_out(engine, trial):
            return ended(trial, f"GitHub gave its merge no answer within {CI_MINUTES} minutes", trial["heads"])
    if trial["stop"]:
        return ended(trial, trial["stop"])
    if not is_on(cfg, name) or not tick_merge_on(cfg) or not allowed(cfg, name, "merge"):
        return ended(trial, "`merge_together`, or what lets the tick merge, was turned off")
    try:
        return look(engine, cfg, name, trial, keep) if trial["pr"] else open_pr(engine, trial, keep)
    except STOPS as failed:
        if trial["sent"] or not timed_out(engine, trial):
            raise
        return ended(trial, f"{'a look at it' if trial['pr'] else 'opening its PR'} still failed after {CI_MINUTES} minutes: {failed}", trial["heads"])


def open_pr(engine: Engine, trial: dict[str, Any], keep: Callable[..., None]) -> dict[str, Any]:
    for url, head in trial["heads"].items():  # first, so the checks this starts run beside those of the trial
        if engine.tools.checks(url)[0] != head:
            return ended(trial, f"someone pushed to #{number_of(url)}")
        if engine.tools.pr_state(url, fresh=True)["isDraft"]:
            mark_tick_merge(engine, url, asked=head)  # before the call, so a tick killed in it still knows who marked it ready
            try:
                leave_draft(engine, url, lambda maybe: None)
            except ToolError as refused:
                if passes(refused):
                    raise
                return ended(trial, f"#{number_of(url)} couldn't be marked ready: {refused}", {url: head})
            mark_tick_merge(engine, url, asked=None, ready=head)
    path, branch, prs = Path(trial["path"]), trial["branch"], named(trial["heads"])
    body = f"{engine.mark}Workshop tests {prs} together here, on one CI run. Do not merge this PR. Workshop merges it by itself once CI passes, and all of them land with it. Else it takes this one down."
    try:
        engine.tools.push_commit(path, trial["tip"], branch)
        pr = engine.tools.find_pr(path, branch) or engine.tools.create_pr(path, branch, trial["base"], f"{engine.mark}Trial of {prs}, do not merge", body, draft=False)
        keep(pr=pr, since=engine.clock())
    except ToolError as refused:
        if passes(refused):
            raise
        return ended(trial, f"GitHub refused it: {refused}", trial["heads"])
    return {}


def look(engine: Engine, cfg: dict[str, Any], name: str, trial: dict[str, Any], keep: Callable[..., None]) -> dict[str, Any]:
    """The verdict on an open trial, or nothing while its checks go on or a PR in it waits for one of its own."""
    now = engine.tools.health(trial["pr"], fresh=True)
    if now["state"] != "OPEN":
        return ended(trial, f"someone else made its PR {now['state'].lower()}", trial["heads"])
    if now["head"] != trial["tip"]:
        return ended(trial, "someone pushed to its branch", trial["heads"])
    green = False
    if now["checks"] and not unfinished(now["checks"]):
        found = settle(engine, name, trial, now["checks"], engine.clock() - trial["since"], keep)
        if green := found.get("result") == "passed":
            found = land(engine, cfg, name, trial, found, keep)
        if found or trial["sent"]:
            return found
    if not timed_out(engine, trial):  # read again, as a rerun moves it
        return {}
    if green:
        return ended(trial, f"it passed, but a PR in it still waited after {CI_MINUTES} minutes")
    return ended(trial, f"its checks had no full result after {CI_MINUTES} minutes", trial["heads"])


def settle(engine: Engine, name: str, trial: dict[str, Any], checks: list[dict[str, str]], waited: float, keep: Callable[..., None]) -> dict[str, Any]:
    """The verdict once each check so far has ended. Nothing where more are to come, as after the one rerun."""
    url, done = trial["pr"], engine.tools.checks_done(trial["pr"])
    red = [check for check in checks if check["state"] in FAILED_CHECKS]
    if not red:
        if (required := required_by(engine, name, url, trial["base"], note=False)) is None:
            return ended(trial, f"workshop can't read which checks {trial['base']} requires", trial["heads"])
        ran = {check["name"] for check in checks if check["state"] != "SKIPPED"}
        more = required - ran or not ran or not required and waited < CI_SETTLE
        return {} if more else verdict(trial, "passed", done)
    failed = partial(verdict, trial, "failed", done, sorted({check["name"] for check in red}), apart=trial["heads"])
    again = trial["rerun"] and done != trial["red_at"]
    if trial["rerun"] and not again and waited < CI_SETTLE:  # GitHub can still give the checks from before the rerun
        return {}
    if again or trial["rerun"] == "sent":
        return failed()
    try:
        if any(engine.tools.run_head(url, check["link"]) != trial["tip"] for check in red):  # not a run of GitHub Actions on this commit
            return failed()
        keep(rerun="asked", red_at=done, since=engine.clock())
        engine.tools.rerun_checks(Path(trial["path"]), [check["link"] for check in red])
    except ToolError as refused:
        if passes(refused):
            raise
        keep(rerun="")
        return failed(why=f"its failed checks couldn't run again: {refused}")
    keep(rerun="sent")
    return {}


def land(engine: Engine, cfg: dict[str, Any], name: str, trial: dict[str, Any], passed: dict[str, Any], keep: Callable[..., None]) -> dict[str, Any]:
    """Merges a green trial where each PR in it passes its own rules now, and nothing CI tested has moved."""
    tools, heads, waits = engine.tools, trial["heads"], False
    tools.cool()
    orders = ordered(engine, trial["pr"])
    for url, head in heads.items():
        kind, why, now = weigh(engine, cfg, name, url, trial["base"])
        if now != head:
            return ended(trial, f"someone pushed to #{number_of(url)}")
        if not kind and (other := drags_in(engine, Path(trial["path"]), trial["on"], url, head, orders)):
            kind, why = "held", f"it has the commits of #{number_of(other)}, which has an order to merge in"
        if url in trial["goes"] and not go_for(engine, url):
            kind, why = "leave", "your go for it ended"
        if kind == "wait" and ci_state(tools.checks(url)[1]) != "failed":
            waits = True
        elif kind:
            return ended(trial, f"#{number_of(url)} can't merge: {why}")
    if waits:
        return {}
    try:
        admin = overrides(engine, cfg, name, heads)
    except ToolError as held:
        if passes(held):
            raise
        return ended(trial, str(held))
    if why := own_stop(engine, cfg, name, trial, admin):
        return ended(trial, f"its own PR can't merge: {why}", heads)
    gap = tools.against_base(trial["pr"], trial["tip"])
    late = gap["behind"] or basewatch.catch_up(engine, name, trial["pr"], trial["tip"], [], gap)
    tools.cool()
    if moved(engine, trial):  # this and the base are last, as nothing but the head of the trial PR goes to GitHub with the merge
        return ended(trial, f"{trial['base']} or a PR in it moved")
    if (base := tools.pr_state(trial["pr"], fresh=True)["baseRefName"]) != trial["base"]:
        return ended(trial, f"someone changed its base to {base}", heads)
    if late:  # GitHub has yet to show a merge that CI didn't test
        return {}
    keep(sent={"passed": passed, "files": gap.get("files"), "at": engine.clock()})
    try:
        tools.merge(trial["pr"], admin, trial["tip"], f"Merge {named(heads)}")
    except HeadMoved:
        return ended(trial, "someone pushed to its branch", heads)
    except ToolError as refused:
        state = ""
        with suppress(*STOPS):
            state = tools.pr_state(trial["pr"], fresh=True)["state"]
        if state != "MERGED":  # a 502 can follow the merge itself
            if not state or passes(refused) or "Base branch was modified" in str(refused) and not moved(engine, trial):
                engine.unanswered.add(trial["pr"])
                return {}
            if moved(engine, trial):
                return ended(trial, f"{trial['base']} or a PR in it moved")
            return ended(trial, f"GitHub refused to merge it: {refused}", heads)
    return passed


def own_stop(engine: Engine, cfg: dict[str, Any], name: str, trial: dict[str, Any], admin: bool) -> str:
    """What holds the trial PR itself back by the rules of any merge that no person gave a go for, or a blank."""
    url, base, pr, checks = trial["pr"], trial["base"], engine.tools.pr_state(trial["pr"], fresh=True), engine.tools.checks(trial["pr"])[1]
    required = required_by(engine, name, url, base, note=False)
    return merge_stop(engine, cfg, name, url, pr, trial["tip"], checks, admin, None) or checks_stop(engine, cfg, name, url, checks, required, base, base, None)


def sent(engine: Engine, trial: dict[str, Any], keep: Callable[..., None]) -> dict[str, Any]:
    """The verdict on a trial whose merge was asked for with no answer read. Where GitHub made none, `sent` is cleared, so it is weighed afresh."""
    state = engine.tools.pr_state(trial["pr"], fresh=True)["state"]
    if state == "MERGED":
        return dict(trial["sent"]["passed"])
    if state != "OPEN":
        return ended(trial, f"someone else made its PR {state.lower()}", trial["heads"])
    if 0 <= engine.clock() - trial["sent"]["at"] < basewatch.LAG and moved(engine, trial):  # GitHub can be late to say the PR merged
        engine.unanswered.add(trial["pr"])
        return {}
    keep(sent={})
    return {}


def follow(engine: Engine, cfg: dict[str, Any], name: str, one: dict[str, Any], save: Callable[[], None]) -> None:
    """Records each PR of a merged trial once GitHub says it merged. One that got a new commit in the last second did not, and goes back in line."""
    clashing: list[str] = []
    for url, late in list(one["late"].items()):
        why = ""
        try:
            if followed(engine, cfg, name, url, late, clashing):
                del one["late"][url]
                save()
        except STOPS as failed:
            why = f"recording the merge of {url}: {failed}"
            engine.unanswered.add(url)
        log_change(engine, f"merge_together {url}", why, name, "merge_together")
    tell_left(engine, clashing)


def followed(engine: Engine, cfg: dict[str, Any], name: str, url: str, late: dict[str, Any], clashing: list[str]) -> bool:
    state, head = engine.tools.pr_state(url, fresh=True)["state"], engine.tools.checks(url)[0]
    if head != late["head"] or state == "CLOSED":
        return True
    if state == "OPEN":
        if 0 <= engine.clock() - late["at"] < basewatch.LAG:
            return False
        why = f"It went in with a trial, and GitHub still shows it as open after {basewatch.LAG // 60} minutes. Check it there, and close it."
        give_up(engine, cfg, url, engine.store.read(MERGING).get(url, {"run": ""}) | {"drafted": False}, why)
        leave_for_good(engine, url, "it went in with a trial, and GitHub still shows it as open")
        return True
    entry = engine.store.read(MERGING).get(url)
    if not late["go"] and not any(event["type"] == "merged_by_tick" and event.get("pr") == url for event in engine.store.history()):  # a merge on your go is not the tick's
        clashing += merged_by_tick(engine, name, url, "")
    note_merged(engine, name, url, head)
    if entry:
        _finish_or_end(engine, cfg, url, entry)
    land_now(engine, url)
    return True


def merge_minutes(events: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """By week, the minutes for each merge whose PR was in line at the merge before it in that repo. PRs that merged on one trial share its time: stats.md."""
    from ..stats import _week  # stats.py loads the feature files

    trials = {pr: number for number, e in enumerate(events) if e["type"] == "merge_trial" and e["result"] == "passed" for pr in e["prs"]}
    ends: dict[tuple[str, str], tuple[str, float]] = {}
    merges: dict[str, list[tuple[float, Any, list[float]]]] = defaultdict(list)  # by repo: when, on which trial, and when the run of each PR ended
    for e in events:
        at = e["repo"], e["key"]
        if e["type"] in ("finished", "restack_ended") and e.get("pr"):
            ends[at] = e["pr"], stamp(e["at"])
        elif e["type"] == "merged":
            pr, end = ends.get(at, ("", float("inf")))
            when, trial = e.get("merged_at") or stamp(e["at"]), trials.get(pr)
            same = next((found for found in merges[e["repo"]] if trial is not None and found[1] == trial), None)
            if same and abs(when - same[0]) < basewatch.LAG:
                same[2].append(end)
            else:  # one that merged later than that was left open by its trial
                merges[e["repo"]].append((when, None if same else trial, [end]))
    took: dict[str, list[float]] = defaultdict(list)
    for found in merges.values():
        for (before, _, _), (when, _, ended_at) in zip(found, found[1:]):
            if when >= before:  # else the clock moved back
                took[_week(when)] += [(when - before) / len(ended_at) / 60 for end in ended_at if end <= before]
    return {week: {"median_minutes": round(median(each), 1), "merges": len(each)} for week, each in sorted(took.items()) if each}


def stats_figures(events: list[dict[str, Any]]) -> dict[str, Any]:
    return {"merge_minutes": merge_minutes(events)}


def stats_lines(events: list[dict[str, Any]]) -> list[str]:
    found = merge_minutes(events)
    return ["Minutes for each merge with PRs in line, by week:", *(f"  {week}: median {n['median_minutes']} ({n['merges']} merges)" for week, n in found.items())] if found else []

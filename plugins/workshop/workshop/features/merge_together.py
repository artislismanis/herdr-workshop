"""Tests up to four finished PRs on one CI run, and merges none of them: merge_together.md."""

import re
import secrets
from collections.abc import Callable, Mapping
from functools import partial
from pathlib import Path
from typing import Any

from .. import merge_reads
from ..boardview import number_of
from ..engine import STOPS, Engine
from ..engine_base import CI_MINUTES, CI_SETTLE, FAILED_CHECKS, MERGED_PRS, MERGING, TICK_MERGE_LEFT, TICK_MERGES, pr_key, unfinished
from ..etags import _fits
from ..events import ID, NAME, NUMBER, Event, Field
from ..merging import delivered, hold, local_hold, required_by
from ..shell import ToolError, passes
from ..store import Run, read_state
from ..tick import log_change
from ..tools import owner_repo

STATE = "merge-trials.json"  # by repo: the trial at work, and each set of heads that needs no other
MARK = "merge-trial-mark.json"  # in a file of its own, as it finds the trials of this install once STATE is lost
MOST = 4
BRANCH = "merge-trial/"  # then the mark of the install and the start of the commit it pushed, so a branch says by itself whose it is and if someone else pushed to it
ANY_TRIAL = re.compile(rf"{BRANCH}[0-9a-f]{{8}}-[0-9a-f]{{12}}")
TRIAL = {"path": str, "base": str, "on": str, "branch": str, "tip": str, "heads": dict, "pr": str, "at": int | float, "since": int | float, "rerun": str, "red_at": int | float, "result": dict}

EVENTS = {
    "merge_trial": Event(
        "2026-12-29",
        "A trial of several finished PRs on one CI run came to its end. Nothing merges on it.",
        {
            "prs": Field("the links of the PRs in it, in merge order", mark=ID),
            "result": Field("`passed`, `failed`, or `ended` where it gave no result", mark=NAME),
            "minutes": Field("from the start of the trial to the end of its last check, a rerun included. Null where it ended with no result, or a clock moved back", mark=NUMBER),
            "pr": Field("the link of the trial PR, or blank where none opened", mark=ID),
            "base": Field("the commit of the base it started from", mark=ID),
            "reran": Field("whether its failed checks ran again", mark=NUMBER),
            "moved": Field("whether the base or a PR in it moved before the result", mark=NUMBER),
            "checks": Field("the names of the failed checks"),
            "why": Field("why it ended with no result, or got no rerun. It also says where its PR or its branch stays on GitHub"),
        },
    )
}


def check_config(cfg: Mapping[str, Any]) -> str:
    wrong = next((name for name, table in cfg.get("repos", {}).items() if not isinstance(table.get("merge_together", False), bool)), "")
    return f"repos.{wrong}.merge_together must be true or false" if wrong else ""


def is_on(cfg: Mapping[str, Any], name: str) -> bool:
    return cfg["repos"].get(name, {}).get("merge_together") is True


def load(engine: Engine) -> dict[str, dict[str, Any]]:
    """The saved state, where a part of the wrong shape counts as none."""
    found = {name: one for name, one in read_state(engine.store, STATE).items() if isinstance(one, dict)}
    return {name: {"trial": one["trial"] if _fits(one.get("trial"), TRIAL) else {}, "tried": one["tried"] if _fits(one.get("tried"), [dict]) else []} for name, one in found.items()}


def refusal(engine: Engine, cfg: dict[str, Any], name: str, url: str) -> str:
    """Why nobody merges this PR where it is a trial, or a blank."""
    key = pr_key(url)
    saved = key and any(one["trial"] and pr_key(one["trial"]["pr"]) == key for one in load(engine).values())
    if saved or is_on(cfg, name) and ANY_TRIAL.fullmatch(engine.tools.head_branch(url)):  # the branch tells it where the file is lost
        return "it is a trial of other PRs, and nothing merges on a trial"
    return ""


def tick_ended(engine: Engine, cfg: dict[str, Any]) -> None:
    state = load(engine)
    names = dict.fromkeys([name for name, one in state.items() if one["trial"]] + [name for name in cfg["repos"] if is_on(cfg, name)])
    if not names or engine.store.across_held():
        return
    engine.tools.cool()
    for name in names:
        one, why = state.setdefault(name, {"trial": {}, "tried": []}), ""
        save = partial(engine.store.write, STATE, state)
        try:
            if not one["trial"]:
                start(engine, cfg, name, one, save)
            if one["trial"]:
                go_on(engine, name, one, is_on(cfg, name), save)
        except STOPS as failed:  # the next tick goes on from what is saved
            why = f"testing PRs together: {failed}"
        log_change(engine, f"merge_together repo {name}", why, name, "merge_together")


def in_line(engine: Engine, cfg: dict[str, Any], name: str) -> list[Run]:
    """The finished PRs with nothing against them in the saved files, in the order the tick merges them."""
    saved, tried = engine.store.all(), engine.store.read(TICK_MERGES)
    out = {layer for url, entry in engine.store.read(MERGING).items() for layer in entry.get("stack", [url])}
    out |= engine.store.read(TICK_MERGE_LEFT).keys() | engine.store.read(MERGED_PRS).keys()
    found = [r for r in saved if r.repo == name and r.pr and r.pr not in out and not (r.below or r.merge_after or r.merged_by) and delivered(saved, name, r.pr) == r]
    return sorted([r for r in found if not local_hold(engine, cfg, r.pr)[0]], key=lambda r: r.pr not in tried)


def head_to_merge(engine: Engine, cfg: dict[str, Any], url: str, base: str) -> str:
    """The head of the PR, or a blank where a rule of the tick holds it."""
    pr, marked = engine.tools.pr_state(url, fresh=True), engine.store.read(TICK_MERGES).get(url, {})
    head = engine.tools.checks(url)[0]
    if pr["baseRefName"] != base or not pr["isDraft"] and head not in (marked.get("ready"), marked.get("asked")):  # one a person marked ready waits on their go
        return ""
    return "" if hold(engine, cfg, url, head)[0] else head


def start(engine: Engine, cfg: dict[str, Any], name: str, one: dict[str, Any], save: Callable[[], Any]) -> None:
    """Joins the PRs in the clone and saves the trial. Nothing is on GitHub yet."""
    runs = in_line(engine, cfg, name)
    if len(runs) < 2:
        return
    tools, table = engine.tools, cfg["repos"][name]
    path, base = Path(table["path"]).expanduser(), table.get("base", "main")
    passing: dict[str, str] = {}
    for run in runs:
        head = why = ""
        try:
            head = merge_reads.settled(engine, run, partial(head_to_merge, engine, cfg, run.pr, base))
        except STOPS as failed:
            if passes(failed):
                raise
            why = f"looking at {run.pr} for a trial: {failed}"
        passing |= {run.pr: head} if head else {}
        log_change(engine, f"merge_together {run.pr}", why, name, run.key)
    if len(passing) < 2 or passing in one["tried"]:
        return
    ours = f"{BRANCH}{install_mark(engine)}-"
    sweep(engine, path, ours)
    on = tip = tools.commit_sha(owner_repo(runs[0].pr), base)
    tools.fetch_refs(path, f"refs/heads/{base}", *(f"refs/pull/{number_of(url)}/head" for url in passing))
    heads: dict[str, str] = {}
    for url, head in passing.items():
        if len(heads) < MOST and (made := tools.join_heads(path, tip, head, f"Trial merge of #{number_of(url)}")):
            tip, heads[url] = made, head
    if len(heads) > 1 and heads not in one["tried"]:
        now = engine.clock()
        one["trial"] = {"path": str(path), "base": base, "on": on, "branch": ours + tip[:12], "tip": tip, "heads": heads, "pr": "", "at": now, "since": now, "rerun": "", "red_at": 0, "result": {}}
    still = {run.pr for run in engine.store.all() if not run.over}
    one["tried"] = [tried for tried in one["tried"] if tried.keys() <= still] + [passing, heads]
    save()


def install_mark(engine: Engine) -> str:
    """The same for each trial of this install, and for no other install."""
    mark = read_state(engine.store, MARK).get("mark")
    if not (isinstance(mark, str) and re.fullmatch("[0-9a-f]{8}", mark)):
        mark = secrets.token_hex(4)
        engine.store.write(MARK, {"mark": mark})
    return mark


def sweep(engine: Engine, path: Path, ours: str) -> None:
    """Clears up a trial of this install whose saved state was lost. One that GitHub refuses to clear stays."""
    live = {one["trial"]["branch"] for one in load(engine).values() if one["trial"]}  # two names in the config can be one repo on GitHub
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


def go_on(engine: Engine, name: str, one: dict[str, Any], on: bool, save: Callable[[], Any]) -> None:
    """The next step of a trial. Each is saved before it is made, so a tick killed in it is picked up from there."""
    trial, path = one["trial"], Path(one["trial"]["path"])

    def keep(**now: Any) -> None:
        trial.update(now)
        save()

    def logged() -> int:
        return sum(event["type"] == "merge_trial" and event["repo"] == name for event in engine.store.history())

    if not trial["result"]:
        found = ended(trial, "`merge_together` was turned off") if not on else look(engine, name, trial, keep) if trial["pr"] else open_pr(engine, trial, keep)
        if not found:
            return
        keep(result=found | {"moved": moved(engine, trial), "logged": logged()})
    result, refused = trial["result"], close(engine, path, trial["branch"])
    left = engine.tools.drop_branch(path, trial["branch"], trial["tip"])
    why = ". ".join(filter(None, (result["why"], refused, left and f"The branch {trial['branch']} stays on GitHub: {left}")))
    if logged() <= result["logged"]:  # else a tick died right after it logged this
        engine.store.note(name, "merge", "merge_trial", prs=list(trial["heads"]), result=result["result"], minutes=result["minutes"], pr=trial["pr"], base=trial["on"], reran=result["reran"], moved=result["moved"], checks=result["checks"], why=why)
    one["trial"] = {}
    save()


def verdict(trial: dict[str, Any], result: str, done: float = 0, checks: list[str] | None = None, why: str = "") -> dict[str, Any]:
    took = done - trial["at"]
    return {"result": result, "minutes": round(took / 60, 1) if done and took >= 0 else None, "reran": bool(trial["rerun"]), "checks": checks or [], "why": why}


def ended(trial: dict[str, Any], why: str) -> dict[str, Any]:
    return verdict(trial, "ended", why=why)


def moved(engine: Engine, trial: dict[str, Any]) -> bool:
    slug = owner_repo(next(iter(trial["heads"])))
    try:
        return engine.tools.commit_sha(slug, trial["base"]) != trial["on"] or any(engine.tools.checks(url)[0] != head for url, head in trial["heads"].items())
    except ToolError as gone:  # such as a base someone deleted
        if passes(gone):
            raise
        return True


def open_pr(engine: Engine, trial: dict[str, Any], keep: Callable[..., None]) -> dict[str, Any]:
    path, branch = Path(trial["path"]), trial["branch"]
    *others, last = [f"#{number_of(url)}" for url in trial["heads"]]
    prs = f"{', '.join(others)} and {last}"
    body = f"{engine.mark}Workshop tests {prs} together here, on one CI run. Do not merge this PR. Each of the others merges by itself. Workshop takes this one down once CI has a result."
    try:
        engine.tools.push_commit(path, trial["tip"], branch)
        pr = engine.tools.find_pr(path, branch) or engine.tools.create_pr(path, branch, trial["base"], f"{engine.mark}Trial of {prs}, do not merge", body)
        keep(pr=pr, since=engine.clock())
    except ToolError as refused:
        if passes(refused):
            raise
        return ended(trial, f"GitHub refused it: {refused}")
    return {}


def look(engine: Engine, name: str, trial: dict[str, Any], keep: Callable[..., None]) -> dict[str, Any]:
    """The verdict on an open trial, or nothing while its checks go on."""
    now = engine.tools.health(trial["pr"], fresh=True)
    if now["state"] != "OPEN":
        return ended(trial, f"someone else made its PR {now['state'].lower()}")
    if now["head"] != trial["tip"]:
        return ended(trial, "someone pushed to its branch")
    if engine.clock() < trial["since"]:  # the clock moved back, which would stretch the limit
        keep(since=engine.clock())
    if now["checks"] and not unfinished(now["checks"]) and (found := settle(engine, name, trial, now["checks"], engine.clock() - trial["since"], keep)):
        return found
    return ended(trial, f"its checks had no full result after {CI_MINUTES} minutes") if engine.clock() - trial["since"] >= CI_MINUTES * 60 else {}  # read again, as a rerun moves it


def settle(engine: Engine, name: str, trial: dict[str, Any], checks: list[dict[str, str]], waited: float, keep: Callable[..., None]) -> dict[str, Any]:
    """The verdict once each check so far has ended. Nothing where more are to come, as after the one rerun."""
    url, done = trial["pr"], engine.tools.checks_done(trial["pr"])
    red = [check for check in checks if check["state"] in FAILED_CHECKS]
    if not red:
        if (required := required_by(engine, name, url, trial["base"], note=False)) is None:
            return ended(trial, f"workshop can't read which checks {trial['base']} requires")
        ran = {check["name"] for check in checks if check["state"] != "SKIPPED"}
        more = required - ran or not ran or not required and waited < CI_SETTLE
        return {} if more else verdict(trial, "passed", done)
    failed = partial(verdict, trial, "failed", done, sorted({check["name"] for check in red}))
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

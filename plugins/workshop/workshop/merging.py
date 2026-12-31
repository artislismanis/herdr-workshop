"""Merging a PR on your go: only the commit you were shown, and only where its base can't have changed what its checks saw.

A PR whose files changed on its base since its checks ran has the base merged into it first. A draft marked ready may start checks of its own.
Checks can take an hour, so either way the merge waits in MERGING and the tick finishes it. A wait for the second kind has "ready" set, and features/merge_wait.py looks at it first.
The tick's merge can also wait as a draft, while the checks on the base run: features/merge_by_tick.md.
A PR below it in a GitHub stack that's behind stops the merge, as workshop updates only the one you named.
Your go covers the code you saw. A PR turned back into a draft, or with a run at work on it, loses it, and so does one whose run went back to work.
"""

import fcntl
import json
import re
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager, suppress
from copy import copy
from functools import cache, partial
from itertools import takewhile
from pathlib import Path
from typing import Any, NamedTuple

from . import basewatch, merge_reads, proven, tools
from .backlog import github_repo
from .boardview import TickMerges
from .checkouts import mark_merged
from .engine import STOPS, Engine, ci_state
from .engine_base import CANCELLED, CI_MINUTES, CI_SETTLE, DROPPED, FAILED_CHECKS, KEY_HELD, TICK_MERGES, TICK_MERGE_LEFT, MERGE_ANSWER, MERGE_HEADS, MERGE_ROUNDS, MERGED_PRS, MERGES, MERGING, READY_POLL, UPDATES, UPDATES_CHECKED, UPDATES_POLL, VERDICTS, end_go, hold_listed, listed_prs, merge_heads, one_spelling, pr_key, same_pr, unfinished, unproven_by
from .finishing import on_its_own
from .keep import waiting
from .launch import acts_of, begin_fix_conflict, repo_of, unlocked
from .pipeline import RISKS, SIZES
from .shell import GH_TRIES, Offline, ToolError, passes
from .sources import ReplySource
from .store import Run, Store, Unreadable, Waits, read_state, utc
from .tools import owner_repo
from .without_me import ASKS_CHANGES, DUE, NOT_ENDED, NO_VERDICT, RUNNING, allowed, alone, merge_check, merge_refusal, not_ready, opened_by, passed_by_hand, pr_cell, reply_pushes, review_hold, same_code, skips_review

UNREAD = "it can't be read: "  # starts the verdict on a PR whose look failed: features/merge_by_tick.md
UNPASSED = "its checks haven't passed"
DEPENDABOT, TO_DRAFT = "it is from Dependabot", "it was put back to draft"  # neither ever clears
DRAFT_AGAIN = "Your go ended, as the PR is a draft again."
TICK_MERGE_LOCK = "landing.lock"  # held by the one process at work on the tick's merges: features/merge_soon.md


class Updating(str):
    """What a merge says where it merged nothing yet, as it waits for checks: on a branch brought up to date, or started by leaving draft."""


class StackChanged(ToolError):
    """Ends a stack merge of the tick, whose stack is no longer the one it read. Every layer is marked as tried."""


class ReadyFault(ToolError):
    """A fault that passes kept GitHub from marking a PR ready on each try: features/merge_by_tick.md."""


class BaseMoved(ToolError):
    """Ends one try of a merge whose base changed within the target of the go, as when the PR below merges. All that try weighed was for another base."""

    def __init__(self, url: str, head: str, target: dict[str, Any] | None) -> None:
        super().__init__(f"{url} isn't merged: its base keeps changing. Merge it again once that stops.")
        self.head, self.target = head, target


class Layer(NamedTuple):
    """One PR as the tick read it. ready is the head the tick marked ready, if it did."""

    head: str
    checks: list[dict[str, str]]
    state: str
    draft: bool
    ready: str | None


@contextmanager
def sole(engine: Engine, name: str) -> Iterator[bool]:
    """Whether this process alone holds the lock file `name` while the block runs. It never waits."""
    with (engine.store.root / name).open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True


def head_moved(engine: Engine, repo: str, url: str, approved: str, head: str) -> tools.HeadMoved:
    refusal = tools.HeadMoved(url, approved, head)
    log_refusal(engine, repo, refusal)
    return refusal


def log_refusal(engine: Engine, repo: str, refusal: tools.HeadMoved) -> None:
    engine.store.note(repo, key_of(engine, refusal.url), "merge_refused", pr=refusal.url, approved=refusal.approved, head=refusal.head)


def key_of(engine: Engine, url: str) -> str:
    """What the PR's events are logged under."""
    return next((r.key for r in engine.store.all() if same_pr(r.pr, url)), "merge")


def saved_under(engine: Engine, url: str) -> str:
    """The PR whose saved merge lands this one: the top of the stack that waits, or else this PR."""
    return next((top for top, entry in engine.store.read(MERGING).items() if url in entry.get("stack", {})), url)


def end_ticks(engine: Engine, named: dict[str, str | None]) -> None:
    """A go you give ends the saved merge of the tick where it names the head on GitHub, or with None whatever head is there: features/merge_by_tick.md.

    Every head is read before any merge ends, so a go that can't reach GitHub changes nothing.
    """
    saved, heads = engine.store.read(MERGING), {}
    for url in named:
        if saved.get(saved_under(engine, url), {}).get("tick"):
            try:
                heads[url] = engine.tools.checks(url)[0]
            except Offline as failed:
                raise Offline(f"{url}: your go isn't taken, so give it again once GitHub answers. {failed}") from failed
    for url, head in heads.items():
        if (sha := named[url]) is None or names(sha, head):
            top = saved_under(engine, url)
            drop(engine, top)
            look_again(engine, saved.get(top, {}).get("stack", [top]))


def left_to_person(engine: Engine, cfg: dict[str, Any], url: str) -> bool:
    """Whether the Principal is refused this merge and the person is not: "A PR that only the person can merge" in features/principal_wait.md."""
    return bool(refused_to(engine, cfg, url, person=False)) and not refused_to(engine, cfg, url, person=True)


def own_link(engine: Engine, cfg: dict[str, Any], url: str) -> str:
    """one_spelling(), but in the case it was given where no repo in the config has the case saved on the run."""
    link = one_spelling(url, engine.store.all())
    try:
        repo_of(cfg, link)
    except KeyError:
        return one_spelling(url, [])
    return link


def refused_to(engine: Engine, cfg: dict[str, Any], url: str, person: bool, fresh: bool = False) -> str:
    """Why attempt() refuses this green PR to the person, or else to the Principal, or nothing. It makes the checks of attempt() and changes nothing.

    A comment the watch hasn't heard is left out, as that clears by itself. A draft below stops neither, as the tick marks it ready. A draft, or a PR the merge first brings up to date, gets new checks, so one that hasn't passed yet stops neither. fresh is as in basewatch.refusal(), for a caller that merges on the answer.
    """
    engine = copy(engine)
    engine.person, engine.typed = person, {}
    url = own_link(engine, cfg, url)
    name = repo_of(cfg, url)[0]
    if why := engine.store.across_held() or trial_hold(engine, cfg, name, url):
        return refusal_of(url, why)
    table, pending = cfg["repos"][name], engine.store.read(MERGING).get(saved_under(engine, url))
    admin, engine.typed = table.get("merge") == "admin", (pending or {}).get("typed", {})
    if alone(engine, pending):
        why, cells = merge_check(engine, cfg, name, url)
        if why:
            return why
        admin = set(cells) <= set(allowed(cfg, name, "admin"))
        from .features import second_check

        checked = (pending.get("fixed") or pending["approved"]) if pending else ""
        if why := second_check.refusal(engine, cfg, name, url, engine.tools.health(url)["head"], checked, mark=False):
            return why
    seen, pr = engine.tools.health(url), engine.tools.pr_state(url)
    head, checks, branch = seen["head"], seen["checks"], pr["baseRefName"]
    engine.tools.look_alikes(*read_by_name(engine, cfg, url, pr))
    if alone(engine, pending) and (why := principal_hold(engine, cfg, url, (pending or {}).get("run", ""))):
        return refusal_of(url, why)
    if why := merge_stop(engine, cfg, name, url, pr, head, checks, admin, pending, fresh, drafts=True):
        return why
    base = proving(engine, cfg, name, url, branch, pending)
    required = required_by(engine, name, url, base, note=False)
    why = checks_stop(engine, cfg, name, url, checks, required, base, branch, pending)
    if why and (pr["isDraft"] or basewatch.catch_up(engine, name, url, head, checks, engine.tools.against_base(url, head), note=False)):
        passed = [{"name": check, "state": "SUCCESS"} for check in required or ()]
        return checks_stop(engine, cfg, name, url, passed, required, base, branch, pending) if alone(engine, pending) else ""
    return why


def trial_hold(engine: Engine, cfg: dict[str, Any], name: str, url: str) -> str:
    from .features import merge_together  # here, as features load this module

    return merge_together.refusal(engine, cfg, name, url)


def trial_first(engine: Engine, name: str, url: str) -> str:
    """Why this merge waits for a trial at work in the repo, or a blank: features/merge_together.md."""
    from .features import merge_together  # here, as features load this module

    return merge_together.first_in_line(engine, name, url)


def merge_stop(engine: Engine, cfg: dict[str, Any], repo: str, url: str, pr: dict[str, Any], head: str, checks: list[dict[str, str]], admin: bool, pending: dict[str, Any] | None, fresh: bool = True, drafts: bool = False) -> str:
    """The rules a merge alone, a go in a trial and the trial PR all pass right before they merge, less checks_stop(): features/merge_together.md. A rule for each of them goes in here."""
    usual = cfg["repos"][repo].get("base", "main")
    return basewatch.refusal(engine, url, pr, head, usual, checks, fresh) or review_stop(engine, url, pr, admin, pending, drafts) or pr_stop(engine, url, checks)


def review_stop(engine: Engine, url: str, pr: dict[str, Any], admin: bool, pending: dict[str, Any] | None, drafts: bool = False) -> str:
    """What not_ready() holds against a merge. The go of a person skips it with `admin`, or once the PR is approved."""
    return not_ready(engine, url, admin, drafts) if alone(engine, pending) or not admin and pr["reviewDecision"] != "APPROVED" else ""


def pr_stop(engine: Engine, url: str, checks: list[dict[str, str]]) -> str:
    """What stops a merge whoever asks for it. Admin override skips GitHub's own rules, so these stand in for them."""
    if ci_state(checks) == "failed":
        return f"{url} has checks failed. Merge once they pass."
    if below := next((r.below for r in engine.store.all() if pr_key(r.pr) == pr_key(url) and r.below), ""):
        return f"{url} sits on the PR for {below}. Merge that one first."
    if ordered := {pr_key(r.pr): r for r in engine.store.all() if r.merge_after}:
        lands = [url] if pr_key(url) in ordered else takewhile(lambda one: pr_key(one) != pr_key(url), engine.tools.open_stack(url))  # not open_below, as the commits of a closed layer merge too
        if layer := next((one for one in lands if pr_key(one) in ordered), ""):
            order = ordered[pr_key(layer)]
            why = f"{order.key} merges only after: {order.merge_after} Once that's true, clear it with workshop merge-after {order.repo}/{order.key}."
            return why if layer == url else f"{url} isn't merged: {layer}, below it in the stack, would merge with it. {why}"
    if threads := engine.tools.open_threads(url):
        return f"{url} has {threads} open thread{'s' * (threads > 1)}. Resolve them first."
    if stale := engine.tools.stale_below(url):  # before any update, as GitHub would merge it along with this one
        lower, count = stale["url"], stale["behind"]
        way = f"M on it, or workshop merge {lower}, brings it up to date, then merges it and any below it once its checks pass. Then M here merges the rest."
        return f"{url} isn't merged: {lower}, below it in the stack, is {count} commit{'s' * (count > 1)} behind {stale['branch']}. {way}"
    return ""


def checks_stop(engine: Engine, cfg: dict[str, Any], repo: str, url: str, checks: list[dict[str, str]], required: set[str] | None, base: str, branch: str, pending: dict[str, Any] | None) -> str:
    """What the required checks of base, from proving(), hold against a merge into branch."""
    if required is None and (not checks or alone(engine, pending)):
        return f"{url} isn't merged: workshop can't read which checks {base} requires{'. That merge is yours to make' if checks else ', and none has reported. Merge once they pass'}."
    if missing := sorted((required or set()) - {c["name"] for c in checks}):  # after the draft wait and the update, as either can start one
        return f"{url} has checks pending: {base} requires {', '.join(missing)}, not started yet. Merge once they pass."
    if cfg["repos"][repo].get("commands", {}).get("touched"):  # qa ran only some tests, so CI alone proves the rest
        if not required:
            why = f"workshop can't read which checks {base} requires" if required is None else f"{base} requires no check"
            return f"{url} isn't merged: {why}, and qa left the full suite to CI. Fix that on GitHub, or merge there."
        if unproven := unproven_by(checks, required):
            return f"{url} isn't merged: {', '.join(unproven)} hasn't passed, and qa left the full suite to CI. Merge once it does."
    for layer in engine.tools.open_below(url) if base != branch else []:  # they land with it
        found = engine.tools.checks(layer["html_url"])[1]
        if unproven := unproven_by(found, required) or sorted({c["name"] for c in waited_for(found, required) if unfinished([c])}):
            return f"{url} isn't merged: {', '.join(unproven)} hasn't passed on {layer['html_url']}, which merges with it. Merge once it does."
    return ""


def read_by_name(engine: Engine, cfg: dict[str, Any], url: str, pr: dict[str, Any]) -> tuple[Any, ...]:
    """What look_alikes() takes for a merge: the clone, the base of the PR, the foot of its stack and the branch of each run on it."""
    table = cfg["repos"][repo_of(cfg, url)[0]]
    base = pr["baseRefName"]
    foot = basewatch.base_of(engine, url, base, table.get("base", "main"))
    return (Path(table["path"]).expanduser(), base, foot, *(r.branch for r in engine.store.all() if same_pr(r.pr, url)))


def merge(engine: Engine, cfg: dict[str, Any], url: str, sha: str = "", run: str = "", tries: int = 3, tick: dict[str, str] | None = None, reviewed: str = "", bound: dict[str, Any] | None = None) -> str:
    """With admin override where the repo's table says merge = "admin", so you can merge alone. GitHub records who.

    Only the commit at sha, the one you were shown, or workshop's own update of it. Without sha, the one its checks are read at here.
    A PR that needs its base first isn't merged: its branch is brought up to date, and this says Updating. run is the run whose listed PR this is.
    Your go is also the go to leave draft, so a draft is marked ready before anything else is asked of it.
    A draft that needs no update always waits for the checks that starts, so this says Updating too.
    tick is given for a merge the tick starts: the head of each layer that lands, foot first, which is this PR alone outside a stack. reviewed is as in hold(). bound is as in attempt().
    Where your go leaves draft and then merges nothing, the PR goes back to draft.
    """
    url, left = own_link(engine, cfg, url), {}
    if not (engine.person or engine.typed) and (goes := engine.store.read(MERGING).get(url, {}).get("typed")):
        with typed(engine, goes):
            return merge(engine, cfg, url, sha, run, tries, tick, reviewed, bound)
    try:
        try:
            said = attempt(engine, cfg, url, sha, run, tries, tick, left, reviewed, bound)
        except BaseMoved as moved:
            said = attempt(engine, cfg, url, moved.head, run, tries, tick, left, reviewed, moved.target)
    except STOPS as refused:
        still = back_to_draft(engine, url) if left.get("ready") else ""
        if "was" in left:  # last, so a kill before it leaves the entry for the tick to tell of
            drop(engine, url)
            if left["was"]:
                engine.store.write(MERGING, engine.store.read(MERGING) | {url: left["was"]})
        if still:
            raise ToolError(f"{refused}{still}") from refused
        raise
    if not isinstance(said, Updating):
        engine.typed = {}  # used up, so what is left after a merge belongs to one that waits
    if left and isinstance(said, Updating) and (entry := engine.store.read(MERGING).get(url)):
        wait_for(engine, url, entry | {"drafted": True})  # one that gives up later puts it back too
    return said


@contextmanager
def typed(engine: Engine, goes: dict[str, dict[str, str]]) -> Iterator[None]:
    """Holds a merge to the typed goes given for it, by pr_key(): features/typed_go.md."""
    engine.typed = goes
    try:
        yield
    finally:
        engine.typed = {}


def back_to_draft(engine: Engine, url: str) -> str:
    """Nothing, or why GitHub wouldn't take the PR back to draft."""
    try:
        engine.tools.mark_draft(None, url)
    except STOPS as failed:
        return f" It couldn't be put back to draft: {failed}"
    for run in engine.store.all():
        if same_pr(run.pr, url) and engine.delivered(run) and run.opened:  # a tick saw it out of draft, and its review starts only on a draft
            run.opened = False
            engine.save(run)
    return ""


def leave_draft(engine: Engine, url: str, asked: Callable[[bool], None]) -> None:
    """Marks the PR ready, and again after a fault that passes. asked is told whether such a fault left it unknown if the PR left draft."""
    for tried in range(1, GH_TRIES + 1):
        try:
            engine.tools.mark_ready(None, url)
            return
        except ToolError as failed:
            if isinstance(failed, Offline) or not passes(failed) or re.search(r"HTTP 4\d\d", str(failed)):
                raise
            fault = failed
        asked(True)
        try:
            if not engine.tools.pr_state(url, fresh=True)["isDraft"]:  # a 502 can follow the mark itself
                return
            asked(False)
        except ToolError as unread:
            if not passes(unread):
                raise
        if tried < GH_TRIES:
            engine.wait(tried)
    raise ReadyFault(" ".join(str(fault).split())) from fault


def attempt(engine: Engine, cfg: dict[str, Any], url: str, sha: str, run: str, tries: int, tick: dict[str, str] | None, left: dict[str, Any], reviewed: str = "", bound: dict[str, Any] | None = None) -> str:
    """One merge(). Where your go takes the PR out of draft, left gets `ready`, and `was`, the entry its saved merge replaced.

    bound is the target of the go where it was read before this, as for a listed PR or a second try, which is no new go.
    """
    if why := engine.store.across_held():  # first, so a go it refuses ends no saved merge
        raise Waits(refusal_of(url, why))
    own = not engine.person and pr_key(url) in engine.typed
    if not tick:
        end_ticks(engine, {url: sha or None})
    repo = repo_of(cfg, url)[0]
    if why := trial_hold(engine, cfg, repo, url):
        raise ToolError(refusal_of(url, why))
    if (first := trial_first(engine, repo, url)) and tick:
        return Updating(f"{url} waits: {first}.")
    forget_drop(engine, url)  # this is a new go
    head, checks = engine.tools.checks(url)
    held = engine.store.read(MERGING).get(url)
    if not tick and held and held.get("tick"):  # your go names another commit, also where the tick's update made the head
        raise head_moved(engine, repo, url, sha, head)
    if own and not (held or {}).get("fixed") and not same_code(engine, cfg, repo, url, given := engine.typed[pr_key(url)]["head"], head):
        raise head_moved(engine, repo, url, given, head)
    updated = bool(held) and head != held["from"] and carries(engine, cfg, url, held, head)
    pending = held if held and (updated or head == held["from"]) else None  # else someone pushed, so this is a new go
    if sha and not names(sha, head) and not (pending and names(sha, pending["approved"])):
        raise head_moved(engine, repo, url, sha, head)
    heads = (tick or {}) | {url: head}
    carried = after_update(engine, cfg, repo, url, head, run or (held or {}).get("run", ""), bound) if own and not pending else {}
    pending = carried or pending
    if pending and own:
        pending = pending | {"no_go": True}  # however the merge began: features/typed_go.md, "A merge you type"
    admin = skips_review(engine, cfg, repo, url, pending, heads)
    from .features import second_check

    checked = (pending.get("fixed") or pending["approved"]) if pending else ""  # a clean update keeps the check of this one
    if alone(engine, pending) and (why := second_check.refusal(engine, cfg, repo, url, head, checked)):
        raise ToolError(why)
    pr, usual = engine.tools.pr_state(url), cfg["repos"][repo].get("base", "main")
    if pending and (engine.person and not bound or own and engine.typed != pending.get("typed")):
        pending = take_over(engine, url, pending, head, bound or target_of(engine, url, pr["baseRefName"], usual), seen=not sha or names(sha, head))
    if pending and not carried and draft_again(engine, url, pending, pr):
        raise ToolError(DRAFT_AGAIN)
    go = {} if tick else pending or {"target": bound or target_of(engine, url, pr["baseRefName"], usual)}
    ready = bool(pending and pending.get("ready"))
    level = bool(pending and pending.get("level"))  # its head may never move
    if pending and not carried and (not (ready or level) and head == pending["from"] or ci_state(checks) != "failed" and not settled(engine, cfg, url, pending, checks, pr["baseRefName"])):
        doing = "waiting for the checks that leaving draft started" if ready else f"being brought up to date with {pending['branch']}"
        return Updating(f"{url} is {doing}. It merges once its checks pass.")
    for layer in heads:
        engine.tools.look_alikes(*read_by_name(engine, cfg, layer, pr if layer == url else engine.tools.pr_state(layer)))
    if why := basewatch.refusal(engine, url, pr, head, usual, checks):
        raise ToolError(why)
    if tick and (said := held_back(url, hold_stack(engine, cfg, heads, reviewed))):  # before any layer leaves draft or its branch is updated
        return said

    def waits(watched: bool = False) -> str:
        """held_back() for a merge no person's go covers, which hold() never sees. A saved one is put aside, and a new one is refused."""
        if tick or not alone(engine, pending) or not (why := principal_hold(engine, cfg, url, run or (held or {}).get("run", ""), watched)):
            return ""
        if saved := bool(pending) and not carried:
            put_aside(engine, url, pending, why)
        return held_back(url, ("held" if saved else "refuse", why))  # a tick looks at a saved merge again

    if said := waits(watched=bool(cfg["repos"][repo].get("watch"))):
        return said
    if tick:
        engine.store.note(repo, key_of(engine, url), "merge_ready", pr=url, head=head, draft=pr["isDraft"], passed=passed_at(engine, url, heads, pr["baseRefName"], usual))
    drafts = [layer for layer, at in reread(engine, heads).items() if at.draft] if len(heads) > 1 else [url] if pr["isDraft"] else []

    def on_target(branch: str) -> dict[str, Any]:
        """The target the PR has now. Raises where the go was for another, or where its base isn't the one read above."""
        now = target_of(engine, url, branch, usual)
        if why := off_target(go, now):
            raise ToolError(f"{url} isn't merged. {why}")
        if branch != pr["baseRefName"]:
            raise BaseMoved(url, head, go.get("target"))
        return now

    if carried:  # only a later look merges on a check of an older commit
        on_target(pr["baseRefName"])
        if why := merge_stop(engine, cfg, repo, url, pr, head, checks, admin, pending):
            raise ToolError(why)
        wait_for(engine, url, carried)
        return Updating(f"Workshop brought #{url.rsplit('/', 1)[-1]} up to date with {carried['branch']}. It merges once its checks pass.")

    def weigh() -> tuple[Any, ...]:
        gap = engine.tools.against_base(url, head)
        aim = {} if tick else on_target(gap["branch"])  # before the PR leaves draft or its branch is updated
        base = proving(engine, cfg, repo, url, gap["branch"], pending)
        return gap, base, required_by(engine, repo, url, base), basewatch.catch_up(engine, repo, url, head, checks, gap), aim

    def waiting_go(gap: dict[str, Any], aim: dict[str, Any]) -> dict[str, Any]:
        return {"approved": pending["approved"] if own and pending and not pending.get("fixed") else head, "from": head, "base": gap["base"], "branch": gap["branch"], "checks": [c["name"] for c in checks], "since": engine.clock(), "rounds": 0, "run": run or (held or {}).get("run", ""), "ready": True, "target": aim} | go_of(engine, pending)

    early = (review_stop(engine, url, pr, admin, pending), weigh()) if drafts and not tick else None  # docs/how-to/deploy.md, "Drafts": few reads after it leaves draft
    if early:
        left["was"] = engine.store.read(MERGING).get(url)
        entry = waiting_go(early[1][0], early[1][4]) | {"drafted": True}
        engine.store.write(MERGING, engine.store.read(MERGING) | {url: entry})
    for draft in drafts:  # here, as GitHub refuses a draft only at the merge itself, after any update and its checks
        try:
            leave_draft(engine, draft, lambda maybe: mark_tick_merge(engine, draft, asked=heads[draft] if maybe else None) if tick else left.update(ready=maybe))
        except ToolError as failed:  # the same class, so the tick still tries an Offline one again
            raise type(failed)(f"{draft} is a draft and couldn't be marked ready, so it isn't merged: {failed}") from failed
        if tick:
            mark_tick_merge(engine, draft, ready=heads[draft])
        else:
            left["ready"] = True
    if drafts and len(heads) > 1:  # finish_merge waits for the checks of every layer, started or not
        wait_for(engine, url, {"approved": head, "from": head, "branch": pr["baseRefName"], "checks": [], "since": engine.clock(), "rounds": 0, "run": "", "ready": True, "tick": True, "stack": heads} | go_of(engine, pending))
        return Updating(f"Marked the stack of #{url.rsplit('/', 1)[-1]} ready. It merges once the checks of each layer pass.")
    why = early[0] if early else review_stop(engine, url, pr, admin, pending)
    if alone(engine, pending):
        if why:
            raise ToolError(f"{url} isn't merged: {why}. `admin` in repos.{repo}.without_me skips a missing review alone, for the cells it lists.")
    elif why:
        if pending and not ready and why.endswith("isn't approved"):
            raise ToolError(f"{url} isn't approved: bringing it up to date may have dismissed the approval. Approve it again on GitHub, then merge.")
        raise ToolError(f'{why}. merge = "admin" in its repo\'s table merges it without.')
    if why := pr_stop(engine, url, checks):
        raise ToolError(why)
    gap, base, required, needs, aim = early[1] if early else weigh()
    if unfinished(waited_for(checks, required)):
        raise ToolError(f"{url} has checks pending. Merge once they pass.")
    if first:  # before the update too, as a push to a PR in the trial ends it
        if early or not pending:
            wait_for(engine, url, (entry if early else waiting_go(gap, aim)) | {"since": engine.clock()})
        return Updating(f"{url} isn't merged yet: {first}. Your go is saved, and it merges by itself after that.")
    if early and not needs:
        entry |= {"since": engine.clock()}
        wait_for(engine, url, entry)
        look_soon(engine, repo, url, entry)
        return Updating(f"Marked #{url.rsplit('/', 1)[-1]} ready. The merge waits for its checks, and goes in by itself once they pass.")
    if pr["isDraft"] and not needs:  # the checks above were read before it left draft
        with unlocked():  # the wait is long, so others take their turn
            started = ready_checks(engine, repo, url, head, checks)
        if said := moved_on(engine, repo, url, head, held):
            return said
        if why := basewatch.refusal(engine, url, pr, head, usual, None if started else checks):
            raise ToolError(why)
        gap = engine.tools.against_base(url, head)  # the base can move during that wait
        needs = basewatch.catch_up(engine, repo, url, head, checks, gap)
        if started:
            # A review of the commit before a clean update stays good, so `approved` is kept.
            wait_for(engine, url, {"approved": pending["approved"] if pending else head, "from": head, "base": gap["base"], "branch": gap["branch"], "checks": [c["name"] for c in started], "since": engine.clock(), "rounds": pending["rounds"] if pending else 0, "run": run or (held or {}).get("run", ""), "ready": True, "tick": True} | go_of(engine, pending))
            return Updating(f"Marked #{url.rsplit('/', 1)[-1]} ready, which started checks. It merges once they pass.")
    if needs:
        if tick and engine.tools.in_stack(url):  # hold() leaves it to the Principal at the next look
            return Updating(f"{url} waits: it is behind {gap['branch']}.")
        said = update(engine, repo, url, head, checks, needs, pending, run or (held or {}).get("run", ""), cfg)
        if entry := engine.store.read(MERGING).get(url):
            wait_for(engine, url, entry | ({"tick": True} if tick else {"target": entry.get("target") or aim}))
        return said
    if why := merge_stop(engine, cfg, repo, url, pr, head, checks, admin, pending) or checks_stop(engine, cfg, repo, url, checks, required, base, gap["branch"], pending):
        raise ToolError(why)
    going = sorted({c["name"] for c in checks if unfinished([c])})
    # The target is read before the merge, which can close its stack. A go is held to it again, as close to the merge as it gets.
    if tick:
        target = basewatch.base_of(engine, url, gap["branch"], usual)
    else:
        engine.tools.cool()
        target = on_target(engine.tools.pr_state(url)["baseRefName"])["onto"]
    if said := held_back(url, hold_stack(engine, cfg, heads, reviewed)) if tick else waits():  # again, as close to the merge as it gets
        return said
    if len(heads) > 1:  # GitHub is given the head of the top one alone
        reread(engine, heads)
    files = gap.get("files") if target == gap["branch"] else None  # a stack lands files this never read
    if tick:  # so it's still recorded where GitHub can't be read once the call is made
        for layer, at in heads.items():
            mark_tick_merge(engine, layer, sent={"head": at, "target": target, "files": files}, tip=engine.tip_was.get(url, ""))
    try:
        engine.tools.merge(url, admin, head)
    except tools.HeadMoved as refusal:
        if tick:
            unsend(engine, heads)
        log_refusal(engine, repo, refusal)
        raise
    except ToolError as refused:  # GitHub can still be settling the merge before this one, so everything is looked at again
        state = ""
        with suppress(*STOPS):  # where the tick can't read it, its `sent` mark stays, so settle_sent() asks again
            state = engine.tools.pr_state(url, fresh=True)["state"]
        if not state:
            raise
        if state != "MERGED":  # a 502 can follow the merge itself
            if tick:
                unsend(engine, heads)
            if tries <= 1 or "Base branch was modified" not in str(refused):
                raise
            engine.wait(READY_POLL)
            return attempt(engine, cfg, url, head, run, tries - 1, tick, left, reviewed, go.get("target"))
    left: list[str] = []
    for layer, at in heads.items():
        record_merge(engine, repo, layer, at, target, files)
        if tick:  # only here, as a merge another made during the wait is not the tick's
            left += merged_by_tick(engine, repo, layer, engine.tip_was.get(url, ""))
    tell_left(engine, left)
    if going:
        engine.store.note(repo, key_of(engine, url), "merged_early", pr=url, checks=going)
    if held and not held["run"]:  # a listed PR's stays, so the tick still tells its run
        drop(engine, url)
    for layer in heads:
        land_now(engine, layer)
    return f"Merged {url}" + (" with admin override." if admin else ".") + (f" Still going, and not required: {', '.join(going)}." if going else "")


def after_update(engine: Engine, cfg: dict[str, Any], repo: str, url: str, head: str, run: str, bound: dict[str, Any] | None) -> dict[str, Any]:
    """The merge to save for a typed go where head only adds updates by workshop to the commit last checked, or else to that of the go. Nothing where both count for head: features/typed_go.md, "An update from the base after you type a merge"."""
    from .features import second_check

    was = next((one for one in (second_check.checked_head(engine, cfg, repo, url, head), engine.typed[pr_key(url)]["head"]) if one and one != head and same_code(engine, cfg, repo, url, one, head)), "")
    if not was:
        return {}
    pr, (before, taken) = engine.tools.pr_state(url), engine.tools.parents(url, head)
    target = bound or target_of(engine, url, pr["baseRefName"], cfg["repos"][repo].get("base", "main"))
    return {"approved": was, "from": before, "base": taken, "branch": pr["baseRefName"], "checks": [c["name"] for c in engine.tools.commit_checks(owner_repo(url), was)], "since": engine.clock(), "rounds": 1, "run": run, "target": target, "must_check": True} | draft_facts(engine, url) | go_of(engine, None)


def passed_at(engine: Engine, url: str, heads: Iterable[str], branch: str, usual: str) -> str:
    """When the last check on each layer and on the base passed, as GitHub has it. Blank where GitHub can't say, as the merge goes on without it.

    Where the tip of the base was proven, its checks still run, so the layers alone count.
    """
    slug = owner_repo(url)
    with suppress(*STOPS):
        base = [] if engine.tip_was.get(url) == proven.PROVEN else [engine.tools.commit_done(slug, engine.tools.commit_sha(slug, basewatch.base_of(engine, url, branch, usual)))]
        times = [*base, *map(engine.tools.checks_done, heads)]
        return utc(max(times)) if all(times) else ""
    return ""


def look_soon(engine: Engine, repo: str, url: str, entry: dict[str, Any]) -> None:
    """Has a process of its own look at the saved merge once CI_SETTLE has passed. Where it can't start, the tick finishes the merge."""
    try:
        on_its_own("merge-wait", url, str(entry["since"]))
    except OSError as failed:
        engine.store.note(repo, key_of(engine, url), "check_failed", reason=f"starting the wait for the checks of {url}, which the next tick looks at instead: {failed}")


def needed_from_base(engine: Engine, cfg: dict[str, Any], url: str, head: str) -> tuple[list[dict[str, str]], dict[str, Any]] | None:
    """The checks of the PR and the gap to bring it up to date across, or None where it needs nothing from its base now."""
    seen, checks = engine.tools.checks(url)
    if seen != head:
        return None  # pushed since hold() read it, so the next look takes the new head
    needs = basewatch.catch_up(engine, repo_of(cfg, url)[0], url, head, checks, engine.tools.against_base(url, head))
    return (checks, needs) if needs else None


def save_ahead(engine: Engine, cfg: dict[str, Any], url: str, head: str, checks: list[dict[str, str]], needs: dict[str, Any], pending: dict[str, Any] | None = None) -> None:
    """Brings the branch up to date before the merge itself, and saves the merge of the tick to wait for its checks and those on the base. It marks nothing ready: features/merge_by_tick.md."""
    pr = engine.tools.pr_state(url)
    engine.tools.look_alikes(*read_by_name(engine, cfg, url, pr))
    update(engine, repo_of(cfg, url)[0], url, head, checks, needs, pending, "")  # with no cfg, so a conflict starts no fix on a draft
    wait_for(engine, url, engine.store.read(MERGING)[url] | {"tick": True} | ({"draft": True} if pr["isDraft"] else {}))


def held_back(url: str, found: tuple[str, str]) -> str:
    """What merge() says of hold(). A refusal is raised, so it is told."""
    kind, why = found
    if kind == "refuse":
        raise ToolError(refusal_of(url, why))
    return Updating(f"{url} waits: {why}.") if kind else ""


def refusal_of(url: str, why: str) -> str:
    return f"{url} isn't merged: {why}."


def record_merge(engine: Engine, repo: str, url: str, head: str, target: str, files: list[str] | None) -> None:
    basewatch.record(engine, repo, url, target, files)
    note_merged(engine, repo, url, head)


def note_merged(engine: Engine, repo: str, url: str, head: str) -> None:
    engine.store.write(MERGED_PRS, read_state(engine.store, MERGED_PRS) | {url: head})
    note_tick_merge(engine, url, None)
    mark_merged(engine.store, repo, engine.clock())


def land_now(engine: Engine, url: str) -> None:
    if done := next((r for r in engine.store.all() if r.stands == "finished" and not r.over and same_pr(r.pr, url)), None):
        engine.land(done)  # at once, rather than at the next tick


CANCEL_WHY = "you cancelled the merge"
CANCEL_SAID = "it waits for a new go from you, as you cancelled its merge"


def tick_merge_on(cfg: dict[str, Any]) -> bool:
    return {"merge-finished", "merge"} <= acts_of(cfg)


def saved_tick_merges(store: Store, cfg: dict[str, Any], read: Callable[[str], dict[str, Any]] | None = None, logged: dict[tuple[str, str], list[dict[str, Any]]] | None = None) -> TickMerges:
    """What the board sorts finished drafts by, from the files alone. `read` takes the place of a read that counts a broken file as empty. `logged` is the log by run, for a caller that holds it."""
    repos = {name for name in cfg.get("repos", {}) if tick_merge_on(cfg) and allowed(cfg, name, "merge")}

    def latest(events: Iterable[dict[str, Any]]) -> dict[tuple[str, str, str], dict[str, Any]]:
        return {(e["type"], e["repo"], e["key"]): e for e in events if e["type"] in ("sized", "rated", "profiled")}

    whole = cache(lambda: latest(store.history()))

    def rating(run: Run) -> str:
        return saved_cell(whole() if logged is None else latest(e for key in (run.key, f"prep-{run.key}") for e in logged.get((run.repo, key), [])), run)

    def cell(run: Run) -> str:
        ticked = tick_merges.verdicts.get("cells", {}).get(run.pr)  # rated from the labels as the last tick read them
        return rating(run) if ticked is None else ticked

    def allows(run: Run) -> bool:
        return run.repo in repos and cell(run) in allowed(cfg, run.repo, "merge")

    tick_merges = TickMerges(*((read or partial(read_state, store))(file) for file in (MERGING, DROPPED, CANCELLED, TICK_MERGES, MERGED_PRS, VERDICTS)), repos, allows, cell)
    return tick_merges


def saved_cell(latest: dict[tuple[str, str, str], dict[str, Any]], run: Run) -> str:
    """The cell of a run's work item as without_me.rating would give it, from the log and the run file alone. Empty where it has no size or no risk."""
    started, found = latest.get(("profiled", run.repo, run.key), {}), []
    for kind, choices, event, by in (("size", SIZES, "sized", "sized_by"), ("risk", RISKS, "rated", "rated_by")):
        chosen = latest.get((event, run.repo, f"prep-{run.key}"), {}).get(kind, "")
        labelled = started.get(kind, "") if started.get(by) in ("prepare", "label") else ""
        if not (own := {chosen, labelled} & set(choices)):  # a cell or a floor alone rates nothing, as at the merge
            return ""
        found.append(max(own | ({*run.cell.split("-"), run.risk} & set(choices)), key=choices.index))
    return "-".join(found)


def delivers(run: Run) -> bool:
    """Whether this is a run that delivers its PR, finished or not."""
    return not (run.over or run.held or run.on_a_pr or run.independent or run.preparing)


def delivered(runs: list[Run], name: str, url: str) -> Run | None:
    """The finished run that delivered the PR."""
    return next((r for r in runs if r.repo == name and r.stands == "finished" and delivers(r) and pr_key(r.pr) == pr_key(url)), None)


def offers(engine: Engine, run: Run, url: str, reviewed: str, pushed: str) -> bool:
    """Whether this run only holds the merge offer of a clean second AI review. pushed is the head the delivery pushed: past it, only a review of the commit lets the tick merge, so an older offer holds nothing."""
    return run.independent and run.offered and run.stands == "wait" and (run.read_head == reviewed or reviewed != pushed) and pr_key(url) in map(pr_key, listed_prs(engine.store.files(run), engine.store.all()))


def naming(repo: str, keys: Iterable[str], url: str) -> re.Pattern[str]:
    """Matches text that names the PR or one of these work items. A key that is a bare number is in any count, so it needs # or the repo."""
    slug, _, number = pr_key(url).partition("#")  # so any spelling of the link counts, in the text and in url
    words = [word for key in keys for word in ([f"{repo}/{key}", f"#{key}"] if key.isdigit() else [key])]
    return re.compile(rf"(?<![\w-])(?:{'|'.join(map(re.escape, [*words, f'#{number}']))}|(?i:{re.escape(slug)})/pull/0*{number})(?![\w-])")


def names_it(one: Any, named: re.Pattern[str]) -> str:
    """What holds a merge where this decision of the list names it, or a blank."""
    if named.search(" ".join([one.ref, one.url, one.ask, *one.why_now, one.holds_up, *(text for _, text, _, _ in one.options)])):
        return f"an open decision names it: {one.ask}"
    return ""


def of_pr(saved: dict[str, Any], url: str) -> dict[str, Any]:
    """The entries for this PR in what is saved by PR link, however each link is spelled."""
    return {link: entry for link, entry in saved.items() if pr_key(link) == pr_key(url)}


def cancelled_hold(engine: Engine, url: str) -> str:
    """Why your cancel holds the PR, or a blank. A file that can't be read raises, as it can't tell there is no cancel."""
    try:
        return str(next(iter(of_pr(engine.store.read(CANCELLED), url).values()), ""))
    except (OSError, ValueError, AttributeError) as failed:
        raise ToolError(f"{CANCELLED} can't be read, so nothing merges: {failed}") from failed


def security_hold(engine: Engine, name: str, url: str) -> str:
    """Why a `security` step passed by hand holds the PR until you merge it, or a blank. A run counts by its PR, or by its branch in this repo. A run saved under another name of the repo counts too, or one whose origin can't be read."""
    from .features import second_check

    passed, slug = passed_by_hand(engine.store.history(), engine.store.all(), "security"), pr_key(url).partition("#")[0]
    held = any(pr_key(r.pr) == pr_key(url) for r in passed)
    if not held and (ours := [r for r in passed if r.branch and (r.repo == name or github_repo(Path(r.repo_path)).lower() in ("", slug))]):
        branch = engine.tools.head_branch(url)
        held = any(r.branch == branch for r in ours)
    return f"its security step was passed by hand. {second_check.YOURS}" if held else ""


def shared_hold(engine: Engine, cfg: dict[str, Any], url: str, listed: str = "", tick: bool = False) -> str:
    """Why a merge that no person's go covers waits on this PR, or a blank. The tick and the Principal share these holds: features/merge_by_tick.md. It writes nothing.

    listed is the run that lists the PR, whose own gate doesn't hold it. With tick, a broken list of questions counts as empty.
    Where engine.typed has the PR, the work items that a stranger says it closes are left out: features/typed_go.md, "A merge you type".
    """
    from .features import asks  # here, as features load this module

    name = repo_of(cfg, url)[0]
    if why := cancelled_hold(engine, url) or engine.store.across_held() or security_hold(engine, name, url):
        return why
    if not (found := [one for one in asks.holding(engine, strict=not tick) if not (listed and one.ref == listed)]):
        return ""
    keys = [run.key for run in opened_by(engine.store.all(), url)]
    if not keys:
        try:
            keys = list(engine.tools.closes(url))
        except tools.Stranger:
            if tick or pr_key(url) not in engine.typed:
                raise
    named = naming(name, keys, url)
    return next((why for one in found if (why := names_it(one, named))), "")


def principal_hold(engine: Engine, cfg: dict[str, Any], url: str, listed: str = "", watched: bool = False) -> str:
    """shared_hold() of the PR and each layer below it, foot first, or a blank. With watched, a comment the watch hasn't heard holds it too."""
    from .features import second_check

    layers = second_check.merged_together(engine, url)
    for layer in layers:
        if why := shared_hold(engine, cfg, layer, listed):
            return in_its_stack(layers, layer, why)
        if watched and (why := unheard_on(engine, cfg, layer)):
            return why
    return ""


def open_decision(engine: Engine, cfg: dict[str, Any], run: Run, url: str, reviewed: str, past: str = "") -> str:
    """A stop that names the work item or the PR, which holds the tick alone. A clean review's offer doesn't count, nor does the stop of the review `past`."""
    from .features import asks  # here, as features load this module

    named = naming(run.repo, [run.key], url)
    for one in asks.listing(engine, cfg):
        if one.kind != "stop" or one.run and (offers(engine, one.run, url, reviewed, run.pushed) or (one.run.repo, one.run.key) == (run.repo, past)):
            continue
        if why := names_it(one, named):
            return why
    return ""


def hold_stack(engine: Engine, cfg: dict[str, Any], heads: dict[str, str], reviewed: str = "", ahead: bool = False) -> tuple[str, str]:
    """hold() of each layer, foot first, or of the one PR. A refusal is given only where no layer waits, as a wait is told to nobody. A key file comes after both, as you are then asked to merge: features/key_files.md."""
    layers, refused, keyed = list(heads), [], []
    for layer, head in heads.items():
        kind, why = hold(engine, cfg, layer, head, reviewed, layers, ahead)
        if not kind:
            continue
        found = kind, in_its_stack(layers, layer, why)
        if kind == "leave" and KEY_HELD in why:
            keyed.append(found)
        elif kind == "refuse":
            refused.append(found)
        else:
            return found
    if keyed and refused:
        return "leave", refused[0][1]
    return next(iter(keyed + refused), ("", ""))


def in_its_stack(layers: list[str], layer: str, why: str) -> str:
    """Why a PR is held, with the layer that holds it where there are more."""
    return f"{layer} holds its stack: {why}" if len(layers) > 1 else why


def read_layers(engine: Engine, layers: Iterable[str]) -> dict[str, Layer]:
    found = {}
    for layer in layers:
        pr = engine.tools.pr_state(layer, fresh=True)
        saved = settle_ready(engine, layer, pr["isDraft"])
        found[layer] = Layer(*engine.tools.checks(layer), pr["state"], pr["isDraft"], saved.get(layer, {}).get("ready"))
    return found


def reread(engine: Engine, heads: dict[str, str]) -> dict[str, Layer]:
    """The stack read once more. Raises StackChanged where it isn't the one at heads, or a layer left draft with no mark from the tick."""
    layers: list[str] = []
    for layer in reversed(heads):  # the top one gives them all, unless the stack was taken apart
        if layer not in layers:
            layers += engine.tools.open_stack(layer) or [layer]
    now, why = read_layers(engine, layers), "" if layers == list(heads) else "its stack changed"
    if now[top := next(reversed(heads))].state == "MERGED":  # by someone else, so there's no failed merge to tell of
        raise ToolError(f"{top} has merged meanwhile.")
    for layer, at in now.items():
        if not why and at.head != heads[layer]:
            why = in_its_stack(layers, layer, "it was pushed to since the tick read it")
        if not why and not at.draft and at.ready != at.head:
            why = in_its_stack(layers, layer, "it has left draft with no mark from the tick")
    if why:
        for layer, at in now.items():
            note_tick_merge(engine, layer, at.head)
        raise StackChanged(f"The tick won't merge it: {why}.")
    return now


def hold_green(engine: Engine, seen: dict[str, list[dict[str, str]]], why: str) -> None:
    """Has `workshop status` say why each layer whose checks passed is held. A reason of its own from this tick stays."""
    for layer, checks in seen.items():
        if ci_state(checks) == "passed":
            engine.holds.setdefault(layer, why)


def judge(engine: Engine, layers: Iterable[str], kind: str, why: str) -> None:
    """Saves the verdict on each layer for the board, whatever its checks say. One the PR has from this tick stays."""
    from .features import second_check

    if why.endswith((second_check.YOURS, CANCEL_SAID)):  # a merge rule reads it as held: features/merge_by_tick.md
        kind = "leave"
    for layer in layers:
        said = re.sub(r"\S+/pull/(\d+) holds its stack", r"#\1 holds its stack", why.removeprefix(f"{layer} holds its stack: "))
        engine.verdicts.setdefault(layer, {"kind": kind, "why": said})


def unread(engine: Engine, url: str, failed: BaseException) -> tuple[str, str]:
    """The verdict on a PR where a read of it failed: features/merge_by_tick.md."""
    if passes(failed):
        engine.unanswered.add(url)
    last = engine.store.read(VERDICTS).get("prs", {}).get(url, {})
    if last.get("kind") in ("leave", "refuse"):
        return last["kind"], last["why"]
    if passes(failed):
        return "wait", str(failed)
    return "leave" if last.get("why", "").startswith(UNREAD) else "wait", f"{UNREAD}{failed}"


def worked_since(engine: Engine, run: Run) -> bool:
    """Whether a reply run you haven't sent has a commit or edit in its checkout that never left."""
    if not run.replying or run.replied or not run.worktree or not (work := Path(run.worktree)).is_dir():
        return False
    try:
        return bool(engine.tools.changes(work) or engine.tools.unpushed(work, run.branch))
    except STOPS:  # not known, which must not read as none
        return True


def local_hold(engine: Engine, cfg: dict[str, Any], url: str) -> tuple[str, str]:
    """The first conditions of hold(), which call nothing."""
    if not tick_merge_on(cfg):
        return "leave", "`[operator] act` leaves out " + " and ".join(sorted({"merge-finished", "merge"} - acts_of(cfg)))
    if cancelled := cancelled_hold(engine, url):
        return "held", cancelled
    if not (run := delivered(engine.store.all(), repo_of(cfg, url)[0], url)):
        return "leave", "no finished run delivered it"
    if run.hold_reason:
        return "held", f"{run.key} is on hold: {run.hold_reason}"
    return "", ""


def hold(engine: Engine, cfg: dict[str, Any], url: str, head: str, reviewed: str = "", layers: list[str] | None = None, ahead: bool = False, keys: bool = True, aside: str = "") -> tuple[str, str]:
    """Every condition of a merge the tick starts, draft or not: features/merge_by_tick.md. Gives a kind and why, or two blanks.

    "wait" clears by itself, and so does "held", which gives up the turn of the repo. "leave" is the Principal's, and nothing is said of it. "refuse" is told as a failed merge.
    head is the commit to merge, and reviewed the one an update started from. layers is the whole stack the caller holds to this, without which a PR in one is left.
    With ahead, a PR outside a stack that waits for the running checks on its base alone gets "ahead" rather than "wait".
    Without keys, a key file doesn't count, as the reviews of such a PR still run.
    aside is the key of a finished reply run, to ask what would hold the PR without it. No merge passes one.
    """
    engine.tools.cool()  # a merge turns on what is true now
    url = own_link(engine, cfg, url)
    name, reviewed = repo_of(cfg, url)[0], reviewed or head
    if tick_merge_on(cfg) and (why := shared_hold(engine, cfg, url, tick=True)):  # first, so no hold of the tick alone words it otherwise
        return "held", why
    if (local := local_hold(engine, cfg, url))[0]:
        return local
    run = delivered(engine.store.all(), name, url)
    pr = engine.tools.pr_state(url, fresh=True)
    if pr.get("state", "OPEN") != "OPEN":
        return "leave", "it is no longer open"
    if (stack := engine.tools.open_stack(url)) != layers and (stack or len(layers or []) > 1):
        return "leave", "its stack changed" if layers else "it is in a stack"
    past = ""  # a stopped review that review_hold() speaks for below
    for other in engine.store.all():
        if pr_key(other.pr) != pr_key(url) or other.key == aside:
            continue
        if other.below or other.merge_after:
            return "held", "a layer below it or an order to merge in holds it"
        unsent = other.left_unpushed or other.owes_comment or other.on_a_pr and other.with_you
        if not other.over and (other.stands != "finished" or unsent) and not offers(engine, other, url, reviewed, run.pushed):
            why = review_hold(engine, name, url, pr_cell(engine, cfg, name, url)[1], reviewed, head, run.pushed) if other.key == run.reviewed_by else ""
            if why in (RUNNING, NO_VERDICT):
                return "wait" if why == RUNNING else "leave", why
            if other.stands == "working" or not (why == DUE or why and run.of_reply):
                return "held", f"{other.key} isn't finished with it"
            past = other.key
        if not other.over and worked_since(engine, other):
            return "held", f"{other.key} has a commit or edit in its checkout that isn't on the PR"
    if why := open_decision(engine, cfg, run, url, reviewed, past):
        return "held", why
    why, cells = merge_check(engine, cfg, name, url, keys=False)  # the key files are read once its checks and reviews pass
    if why:
        return "leave", why
    from .features import key_files, release_steps, second_check  # here, as features load this module

    files = cache(lambda: key_files.changed(engine, cfg, name, url, head) if keys else [])
    also = []  # why the Principal would get it, were there no key file
    if "dependabot" in engine.tools.author(url):
        also.append(DEPENDABOT)
        if files() == []:
            return "leave", DEPENDABOT
    gap = engine.tools.against_base(url, head)
    if gap["mergeable"] == "CONFLICTING":
        return "leave", "it conflicts"
    if stack and gap["behind"]:  # an update would make a head no review has read
        return "leave", f"it is behind {gap['branch']}"
    if before := release_steps.before_merge(merge_reads.release_steps(engine, run, pr)):
        also.append(f"a step has to be done first: {before}")
        if files() == []:
            return "leave", also[-1]
    if checked := second_check.covers_cell(cfg, name, cells[-1]):
        if not run.check_due:  # the labels can give a risk the run didn't start with, and then nothing else would check it
            run.check_due = True
            engine.save(run)
        if why := second_check.holds(engine, run, reviewed):
            return "held", why
    if why := review_hold(engine, name, url, cells[-1], reviewed, head, run.pushed, checked):
        if why == DUE:  # a rule below can still leave the PR, and then no review starts: features/merge_by_tick.md
            kind, said = last_rules(engine, cfg, url, cells, stack, layers)
            if kind == "refuse":  # a failed merge marks the head as tried, which gets no review: features/merge_by_tick.md
                return "leave", said
            return (kind, said) if kind and not (kind == "leave" and files() != []) else ("wait", why)
        if why == RUNNING or why in (ASKS_CHANGES, NOT_ENDED) or files() == []:
            return "wait" if why == RUNNING else "leave", why
        also.append(why)
    seen, checks = engine.tools.checks(url)
    if seen != head:
        return "wait", "its head moved"
    if ci_state(checks) != "passed":
        return "wait", UNPASSED
    if files() != []:  # before the base is waited for, as that can update the branch
        kind, said = last_rules(engine, cfg, url, cells, stack, layers)
        if kind not in ("", "leave"):  # a refusal would end a go you never gave
            return "leave" if kind == "refuse" else kind, said
        key_files.log_held(engine, name, url, files())
        whys, reason = ", ".join([*also, *([said] if said else [])]), key_files.reason(files())
        return "leave", f"{whys} and {reason}" if whys else reason
    if stack and basewatch.catch_up(engine, name, url, head, checks, gap):  # GitHub's compare can be late to say it is behind
        return "wait", f"a merge into {gap['branch']} isn't in it yet"
    usual = cfg["repos"][name].get("base", "main")
    base = basewatch.base_of(engine, url, pr["baseRefName"], usual)
    unproven, tip, required = tip_unproven(engine, url, base)
    engine.tip_was[url] = proven.WAITED if tip_passed(tip, required) else "" if unproven else proven.PROVEN
    unstarted = not pr["isDraft"] and required - {c["name"] for c in checks}  # some start only on leaving draft
    if unproven:
        first = ahead and not stack and ci_state(tip) != "failed" and not unstarted
        if first and not basewatch.refusal(engine, url, pr, head, usual, checks) and not last_rules(engine, cfg, url, cells, stack, layers)[0]:
            return "ahead", unproven
        return "wait", unproven
    if unstarted:
        return "wait", f"a check {base} requires hasn't started on it"
    if red := basewatch.refusal(engine, url, pr, head, usual, checks):
        return "wait", red
    return last_rules(engine, cfg, url, cells, stack, layers)


def base_unproven(engine: Engine, url: str, base: str, sha: str) -> tuple[str, list[dict[str, str]], set[str]]:
    """Why the checks on this commit of the base don't prove it, or a blank, with those checks and the ones the base requires."""
    checks, required = engine.tools.commit_checks(owner_repo(url), sha), set(engine.tools.required_checks(url, base))
    if failed := sorted({c["name"] for c in checks if c["state"] in tools.BASE_RED}):
        return f"{base} is red: {', '.join(failed)} failed", checks, required
    return "" if tip_passed(checks, required) else f"the checks on {base} haven't all passed", checks, required


def tip_passed(checks: list[dict[str, str]], required: set[str]) -> bool:
    """Whether the checks on a commit of the base all passed, with each one the base requires among them."""
    return ci_state(checks) == "passed" and not required - {c["name"] for c in checks}


def tip_unproven(engine: Engine, url: str, base: str, proof: bool = True) -> tuple[str, list[dict[str, str]], set[str]]:
    """base_unproven() of the tip, which GitHub can also give from before the last merge.

    With proof, a tip with no red check counts too where its files passed on its PR: features/merge_by_tick.md.
    """
    slug = owner_repo(url)
    sha = engine.tools.commit_sha(slug, base)
    why, checks, required = base_unproven(engine, url, base, sha)
    if why and proof and not any(c["state"] in tools.BASE_RED for c in checks) and proven.of_tip(engine.tools, slug, base, sha) == proven.PROVEN:
        why = ""
    if not why and basewatch.unseen(engine, url, base, sha):
        why = f"the checks on {base} haven't all passed"
    return why, checks, required


def base_to_blame(engine: Engine, cfg: dict[str, Any], url: str, pending: dict[str, Any], head: str, branch: str, held: tuple[str, str]) -> tuple[str, str, str] | None:
    """For an update whose checks failed: what holds the next try, as hold() says it, and the base commit it took in where that was seen red. None where that commit never was, or passed before the checks ran again, so the failure is its own: features/merge_by_tick.md."""
    name, parents = repo_of(cfg, url)[0], engine.tools.parents(url, head)
    if len(parents) != 2 or parents[0] != pending["from"]:
        return None
    took, base = parents[1], basewatch.base_of(engine, url, branch, cfg["repos"][name].get("base", "main"))
    unproven, checks, _ = base_unproven(engine, url, base, took)
    broke = took if pending.get("broke") == took or any(c["state"] in tools.BASE_RED for c in checks) else ""
    if not (unproven or broke) or not broke and pending["rounds"] >= MERGE_ROUNDS:
        return None
    reran = not unproven and pending.get("reran") == head
    if reran and engine.clock() - pending["since"] >= CI_SETTLE:
        return None
    if reran or held != ("wait", UNPASSED):  # right after a rerun the old result can still show
        return *held, broke
    if why := tip_unproven(engine, url, base, proof=False)[0]:  # only its own checks tell whether the base is to blame
        return "wait", why, broke
    if not engine.tools.against_base(url, head)["behind"] and engine.tools.commit_sha(owner_repo(url), base) != took:
        return "wait", f"GitHub doesn't show what {base} has since", broke
    why, cells = merge_check(engine, cfg, name, url, {url: head})  # no update for a PR that now waits for a person
    return *(("leave", why) if why else last_rules(engine, cfg, url, cells, [], [url])), broke


def run_again(engine: Engine, cfg: dict[str, Any], url: str, pending: dict[str, Any], head: str, checks: list[dict[str, str]]) -> None:
    """Runs the failed checks of an update again, once, where its base failed too and has passed since with nothing new to bring in: features/merge_by_tick.md."""
    if unfinished(checks) and engine.clock() - pending["since"] < CI_MINUTES * 60:
        return  # GitHub won't rerun a workflow that hasn't finished
    links = [c["link"] for c in checks if c["state"] in FAILED_CHECKS]
    try:
        if any(engine.tools.run_head(url, link) != head for link in links):
            raise ToolError("a failed check has no link to a GitHub Actions run in the repo of the PR and on its commit")
        engine.tools.rerun_checks(Path(cfg["repos"][repo_of(cfg, url)[0]]["path"]).expanduser(), links)
    except STOPS as failed:
        if passes(failed):
            raise Offline(str(failed)) from failed
        raise ToolError(f"Its checks failed, but {pending['branch']} failed too and has passed since. Workshop couldn't run them again: {failed}") from failed
    wait_for(engine, url, pending | {"reran": head, "since": engine.clock()})


def last_rules(engine: Engine, cfg: dict[str, Any], url: str, cells: list[str], stack: list[str], layers: list[str] | None) -> tuple[str, str]:
    """The end of hold(): the rules that are read after every wait."""
    name = repo_of(cfg, url)[0]
    admin = set(cells) <= set(allowed(cfg, name, "admin"))
    why = not_ready(engine, url, admin, drafts=bool(stack)) or engine.tools.open_threads(url) and "it has an open thread"
    if why:  # after every wait, as a wait is told to nobody
        return "refuse", str(why)
    reading = "events"
    try:  # last, so these are read only for a PR that passes all else
        if any(e.get("event") == "convert_to_draft" for e in engine.tools.timeline(url)):
            return "leave", TO_DRAFT
        reading = "comments"
        why = unheard_on(engine, cfg, url)
    except STOPS as failed:  # the merge only waits: features/merge_by_tick.md
        for layer in layers or [url]:
            judge(engine, [layer], *unread(engine, layer, failed))
        return "wait", f"GitHub's {reading} for it can't be read: {failed}"
    return ("held", why) if why else ("", "")


def unheard(cfg: dict[str, Any], run: Run, found: dict[str, Any], entry: dict[str, Any]) -> dict[str, list[int]]:
    """The comments on the PR of this delivery that the watch has yet to start a reply for, by thread."""
    repo = cfg["repos"][run.repo]
    trusted, _ = ReplySource(Path(run.repo_path), repo.get("bots", []), steers=repo.get("steers", [])).said(run.key, found)
    return waiting(trusted, found["viewer"], entry)


def unheard_on(engine: Engine, cfg: dict[str, Any], url: str) -> str:
    """Why a watched PR waits for the watch to hear a comment, or a blank: features/merge_by_tick.md, "A comment the watch hasn't heard"."""
    name, entry = repo_of(cfg, url)[0], engine.watched(url)
    if not entry or "seen" not in entry or not cfg["repos"][name].get("watch") or not (run := delivered(engine.store.all(), name, url)):
        return ""
    return "the watch has yet to look at a comment on it" if unheard(cfg, run, engine.tools.conversation(url, fresh=True), entry) else ""


def review_due(engine: Engine, cfg: dict[str, Any], delivery: Run, head: str, aside: str = "") -> bool:
    """Whether the tick waits on nothing but a review of this head, which a reply run pushed, and leaves no layer of its stack to the Principal."""
    url = delivery.pr
    tried = delivery.review_head == head or engine.store.read(TICK_MERGES).get(url, {}).get("head") == head
    if tried or head not in reply_pushes(engine.store.history(), delivery.repo, url):  # ahead of hold(), which reads GitHub
        return False
    layers = engine.tools.open_stack(url)
    if hold(engine, cfg, url, head, layers=layers, aside=aside) != ("wait", DUE):
        return False
    merge_reads.acting(engine)
    return all(hold(engine, cfg, layer, engine.tools.checks(layer)[0], layers=layers, keys=False)[0] not in ("leave", "refuse") for layer in layers if layer != url)


def note_tick_merge(engine: Engine, url: str, head: str | None, **waits: Any) -> None:
    """Records the head the tick tried, or with None forgets the PR. The marks `ready`, `asked`, `sent` and `tip` stay until it's forgotten."""
    found = engine.store.read(TICK_MERGES)
    was = found.pop(url, {})
    marks = {key: was[key] for key in ("ready", "asked", "sent", "tip") if key in was}
    engine.store.write(TICK_MERGES, found if head is None else found | {url: {"head": head, **marks, **waits}})


def mark_tick_merge(engine: Engine, url: str, **marks: Any) -> None:
    """Sets a mark on the PR and leaves the head tried as it is."""
    found = engine.store.read(TICK_MERGES)
    engine.store.write(TICK_MERGES, found | {url: {"head": ""} | found.get(url, {}) | marks})


def leave_for_good(engine: Engine, layer: str, why: str) -> None:
    """Has each later tick leave this PR and ask GitHub nothing of it: features/merge_by_tick.md."""
    engine.store.write(TICK_MERGE_LEFT, engine.store.read(TICK_MERGE_LEFT) | {layer: {"why": why, "held": engine.holds.get(layer, "")}})


def settle_ready(engine: Engine, url: str, draft: bool) -> dict[str, Any]:
    """The marks by PR, once a PR that left draft on a call of the tick with no clear answer has its mark `ready`."""
    if asked := engine.store.read(TICK_MERGES).get(url, {}).get("asked"):
        mark_tick_merge(engine, url, asked=None, **({} if draft else {"ready": asked}))
    return engine.store.read(TICK_MERGES)


def look_again(engine: Engine, layers: Iterable[str]) -> None:
    """Has the next tick try these again. Every layer, as one still marked as tried holds its stack."""
    for layer in layers:
        note_tick_merge(engine, layer, "")


def unsend(engine: Engine, layers: Iterable[str]) -> None:
    for layer in layers:
        mark_tick_merge(engine, layer, sent=None)


def settle_sent(engine: Engine, cfg: dict[str, Any]) -> None:
    """Records each merge the tick sent and couldn't read back, once GitHub answers: features/merge_by_tick.md."""
    left: list[str] = []
    for url, entry in engine.store.read(TICK_MERGES).items():
        if not (sent := entry.get("sent")):
            continue
        repo = repo_of(cfg, url)[0]
        try:
            state = engine.tools.pr_state(url, fresh=True)["state"]
        except STOPS as failed:  # the next tick asks again
            engine.store.note(repo, key_of(engine, url), "check_failed", reason=f"reading whether {url} merged: {failed}")
            continue
        if state == "MERGED":
            record_merge(engine, repo, url, **sent)
            left += merged_by_tick(engine, repo, url, entry.get("tip", ""))
            land_now(engine, url)
        else:
            mark_tick_merge(engine, url, sent=None)
    tell_left(engine, left)


def merged_by_tick(engine: Engine, repo: str, url: str, tip: str) -> list[str]:
    """Logs a merge of the tick, with tip as proven.PROVEN or proven.WAITED, or blank where that wasn't saved. Gives the PRs it leaves in need of a conflict fix, for `tell_left`."""
    from .features import merge_clash  # here, as features load this module

    key = next((r.key for r in engine.store.all() if r.repo == repo and same_pr(r.pr, url) and not (r.on_a_pr or r.independent)), key_of(engine, url))
    left = merge_clash.left_by(engine, url)
    engine.store.note(repo, key, "merged_by_tick", pr=url, needs_fix=left, tip=tip)
    note_tick_merge(engine, url, None)
    return left


def tell_left(engine: Engine, left: list[str]) -> None:
    from .features import merge_clash  # here, as features load this module

    merge_clash.tell(engine, left)


def tick_merge(engine: Engine, cfg: dict[str, Any], url: str, heads: dict[str, str], reviewed: str = "") -> str:
    """merge(), for a merge the tick starts. heads has each layer that lands, with this PR on top."""
    said = merge(engine, cfg, url, heads[url], tick=heads, reviewed=reviewed)
    if url not in engine.store.read(MERGING):  # nothing waits, so the head is not held as tried
        if isinstance(said, Updating):
            look_again(engine, heads)
        else:
            note_tick_merge(engine, url, None)
    return said


def moved_on(engine: Engine, repo: str, url: str, head: str, own: dict[str, Any] | None = None) -> str:
    """What another command did while the lock was let go: said, where the merge needs no more, or raised where it can't go on. Nothing where it can."""
    if (now := engine.store.read(MERGING).get(url)) and now != own:
        return Updating(f"{url} is waiting for its checks on another go. It merges once they pass.")
    state = engine.tools.pr_state(url)["state"]
    if state == "MERGED":
        return f"{url} was merged meanwhile."
    if state != "OPEN":
        raise ToolError(f"{url} was closed while it waited, so it isn't merged.")
    if own and url not in engine.store.read(MERGING):  # a cancel or a go of yours ended it
        return Updating(f"{url} isn't merged, as its waiting merge ended meanwhile.")
    if (now := engine.tools.checks(url)[0]) != head:
        raise head_moved(engine, repo, url, head, now)
    return ""


def names(sha: str, head: str) -> bool:
    return sha == head or len(sha) >= 7 and head.startswith(sha)


def ready_checks(engine: Engine, repo: str, url: str, head: str, before: list[dict[str, str]]) -> list[dict[str, str]]:
    """The PR's checks once leaving draft starts one, or none where nothing shows within CI_SETTLE.

    One has started where a name is new, or a check is running or failed again. An unrequired one that was already running counts too, which only makes the merge wait.
    """
    known = {c["name"] for c in before}
    for _ in range(CI_SETTLE // READY_POLL):  # counted, not timed, so it ends whatever the clock says
        engine.wait(READY_POLL)
        now, checks = engine.tools.checks(url)
        if now != head:
            raise head_moved(engine, repo, url, head, now)
        if ci_state(checks) in ("failed", "pending") or {c["name"] for c in checks} - known:
            return checks
    return []


def required_by(engine: Engine, repo: str, url: str, branch: str, note: bool = True) -> set[str] | None:
    """The checks the branch requires, or None where they can't be read, with a note of why in the log. A fault that passes raises Offline, so a saved merge is tried again."""
    try:
        return set(engine.tools.required_checks(url, branch))
    except STOPS as failed:
        if passes(failed):
            raise Offline(str(failed)) from failed
        if note:
            engine.store.note(repo, key_of(engine, url), "check_failed", reason=f"reading the checks {branch} requires for {url}: {failed}")
        return None


def proving(engine: Engine, cfg: dict[str, Any], repo: str, url: str, branch: str, pending: dict[str, Any] | None) -> str:
    """The branch whose required checks a merge needs: the PR's own base, or the foot of its stack where `touched` leaves the full suite to CI or no person gave the go."""
    table = cfg["repos"][repo]
    return basewatch.base_of(engine, url, branch, table.get("base", "main")) if table.get("commands", {}).get("touched") or alone(engine, pending) else branch


def waited_for(checks: list[dict[str, str]], required: set[str] | None) -> list[dict[str, str]]:
    """The checks whose end a merge waits for: the required ones, or all of them where none is required or known. A failed check is the caller's to refuse."""
    return [c for c in checks if c["name"] in required] if required else checks


def carries(engine: Engine, cfg: dict[str, Any], url: str, pending: dict[str, Any], head: str) -> bool:
    """Whether head is the commit you approved with a commit of the base merged in and nothing else. Your go covers that.

    Every merge of the base, GitHub's for workshop too, has its files checked against a clean merge in a local clone, as anyone with push access can give a commit those parents.
    """
    if head == pending.get("fixed"):  # workshop's own conflict fix, which passed its checks
        return True
    parents = engine.tools.parents(url, head)
    if len(parents) != 2 or parents[0] != pending["from"]:
        return False
    work = Path(cfg["repos"][repo_of(cfg, url)[0]]["path"]).expanduser()
    return engine.tools.took_base(work, url, pending["from"], parents[1], head, pending["branch"])


def waits_out(engine: Engine, pending: dict[str, Any], failed: Exception) -> bool:
    """Whether a saved merge is kept over this failure: GitHub out of reach, a run file that can't be read, or files that can't be compared for less than CI_MINUTES."""
    return isinstance(failed, (Offline, Waits)) or isinstance(failed, tools.Uncompared) and engine.clock() - pending["since"] < CI_MINUTES * 60


def settled(engine: Engine, cfg: dict[str, Any], url: str, pending: dict[str, Any], checks: list[dict[str, str]], branch: str) -> bool:
    """Whether the update's checks are all in, for the base the PR has now, which is branch. Right after a push the list is empty or partial, so each check the approved commit had is waited for.

    One that hasn't started once CI_SETTLE has passed isn't, as long as at least one other of them is back, unless the base requires it.
    Some only run when a PR is marked ready or labelled, so never come back. One that has started holds the merge until it finishes, unless the base requires others and not it.
    The base's required checks count whether or not they've started.
    An update also waits on a merge made before it whose commit isn't read, as another update would bring nothing.
    """
    if pending["rounds"] and basewatch.unread_before(engine, url, pending["branch"], pending["since"]):
        return False
    waited = engine.clock() - pending["since"]
    before, present = set(pending["checks"]), {c["name"] for c in checks}
    if waited < CI_SETTLE or before and not before & present or pending.get("must_check") and not checks:
        return False
    repo = repo_of(cfg, url)[0]
    required = required_by(engine, repo, url, proving(engine, cfg, repo, url, branch, pending))
    if unfinished(waited_for(checks, required)):
        return False
    if required is None:  # every earlier check is, so it never merges on less
        if not checks:
            return bool(pending.get("ready") and pending.get("drafted"))  # merge() then refuses your go, as nothing is left to wait for
        required = before
    if pending.get("draft") and engine.tools.pr_state(url)["isDraft"]:
        required = required & before  # some start only on leaving draft, so a draft never gets them
    return required <= present


def update(engine: Engine, repo: str, url: str, head: str, checks: list[dict[str, str]], gap: dict[str, Any], pending: dict[str, Any] | None, run: str, cfg: dict[str, Any] | None = None) -> Updating:
    """Merges the base into the PR's branch on GitHub, never rebasing, and leaves the merge for later. Given cfg with `fix` and `merge` in `[operator] act`, a conflict starts workshop's fix where the repo's `without_me` allows the merge."""
    branch = gap["branch"]

    def fixes() -> bool:
        return cfg is not None and (engine.person or not engine.typed) and {"fix", "merge"} <= acts_of(cfg) and not merge_refusal(engine, cfg, repo, url, keys=False)  # a merge with no go was held for those already

    conflict = f"{url} conflicts with {branch}: run workshop fix-conflict {url}; where watch is on, the next tick starts it itself."
    if gap["mergeable"] == "CONFLICTING":
        if fixes():
            return fix_first(engine, cfg, url, head, checks, gap, pending, run)
        raise ToolError(conflict)
    rounds = pending["rounds"] if pending else 0
    if rounds >= MERGE_ROUNDS:
        raise ToolError(f"{branch} keeps moving: {url} is behind it again after {rounds} updates. Merge it again once {branch} is quieter.")
    try:
        engine.tools.update_branch(url, head)
    except tools.HeadMoved as refusal:
        log_refusal(engine, repo, refusal)
        raise
    except tools.MergeConflict:
        if fixes():
            return fix_first(engine, cfg, url, head, checks, gap, pending, run)
        raise ToolError(conflict) from None
    except ToolError as refused:
        if gap["behind"] or "no new commits on the base branch" not in str(refused) or not basewatch.unread_before(engine, url, branch, engine.clock()):
            raise
    made = engine.store.read(UPDATES)
    engine.store.write(UPDATES, made | {url: [*made.get(url, []), [head, gap["base"]]]})
    approved = pending["approved"] if pending else head
    found = pending["checks"] if pending else [c["name"] for c in checks]
    wait_for(engine, url, {"approved": approved, "from": head, "base": gap["base"], "branch": branch, "checks": found, "since": engine.clock(), "rounds": rounds + 1, "run": run} | go_of(engine, pending) | ({"fixed": pending["fixed"]} if pending and pending.get("fixed") else {}) | ({} if gap["behind"] else {"level": True}))
    engine.store.note(repo, key_of(engine, url), "merge_updated", pr=url, approved=approved, base=gap["base"])
    did = f"Brought #{url.rsplit('/', 1)[-1]} up to date with {branch}" if gap["behind"] else f"#{url.rsplit('/', 1)[-1]} has nothing to bring from {branch}"
    return Updating(f"{did}. It merges once its checks pass.")


def fix_first(engine: Engine, cfg: dict[str, Any], url: str, head: str, checks: list[dict[str, str]], gap: dict[str, Any], pending: dict[str, Any] | None, run: str) -> Updating:
    """With `fix` and `merge` in `[operator] act`, a conflict starts workshop's own fix, and your go waits for it."""
    name, number = repo_of(cfg, url)
    key = f"conflict-{number}"
    before, cancelled = engine.store.read(MERGING).get(url), engine.store.read(CANCELLED)
    wait_for(engine, url, {"approved": pending["approved"] if pending else head, "from": head, "base": gap["base"], "branch": gap["branch"], "checks": pending["checks"] if pending else [c["name"] for c in checks], "since": engine.clock(), "rounds": pending["rounds"] if pending else 0, "run": run, "fixing": key, "fixed": ""} | go_of(engine, pending))
    if not (engine.store.exists(name, key) and (fixer := engine.store.load(name, key)).stands != "finished" and not fixer.over):
        try:
            begin_fix_conflict(engine, cfg, url)  # its checkout ends the go written above where it holds a commit you didn't see
        except BaseException:
            if before:
                wait_for(engine, url, before)
            else:
                drop(engine, url)
            if lifted := of_pr(cancelled, url):
                engine.store.write(CANCELLED, engine.store.read(CANCELLED) | lifted)
            raise
    if url not in engine.store.read(MERGING):
        return Updating(f"#{number} conflicts with {gap['branch']}, so {key} fixes it. Your go ended, as {key} started from a commit you didn't see.")
    return Updating(f"#{number} conflicts with {gap['branch']}, so {key} fixes it first. It merges once the fix passes its checks.")


def go_of(engine: Engine, pending: dict[str, Any] | None) -> dict[str, Any]:
    """Marks a saved merge no person gave a go for, so the tick holds it to what the repo allows again before it merges. The target of a go stays too."""
    return ({"no_go": True} | ({"typed": engine.typed} if engine.typed else {}) if alone(engine, pending) else {}) | {mark: pending[mark] for mark in ("drafted", "target", "must_check") if (pending or {}).get(mark)} | {mark: count for mark, count in (pending or {}).items() if mark == "to_draft"}


def target_of(engine: Engine, url: str, branch: str, usual: str) -> dict[str, Any]:
    """What a go is for: the base of the PR, the branch it lands on, and the PRs below that land with it. One closed unmerged counts, as its commits land too."""
    onto = basewatch.base_of(engine, url, branch, usual)
    return {"base": branch, "onto": onto, "below": list(takewhile(lambda layer: layer != url, engine.tools.open_stack(url))) if onto != branch else []}


def off_target(pending: dict[str, Any], now: dict[str, Any]) -> str:
    """Why your go ended, where the PR now has a target you didn't give it for: docs/how-to/deploy.md. A lower PR that merges takes nothing from a go. An entry with no target is compared by its base alone."""
    changed = "Your go ended, as someone changed the base of the PR from {} to {}."
    if not (was := pending.get("target")):
        return "" if now["base"] == pending["branch"] else changed.format(pending["branch"], now["base"])
    if now["onto"] != was["onto"]:
        return f"Your go ended, as it was for a merge into {was['onto']} and the PR now goes into {now['onto']}."
    if new := [f"#{layer.rsplit('/', 1)[-1]}" for layer in now["below"] if layer not in was["below"]]:
        return f"Your go ended, as {', '.join(new)} would now merge with it."
    return "" if now["base"] in (was["base"], was["onto"]) else changed.format(was["base"], now["base"])


def take_over(engine: Engine, url: str, pending: dict[str, Any], head: str, target: dict[str, Any], seen: bool) -> dict[str, Any]:
    """Makes a saved merge yours, for the target its PR has as you give your go. seen says the go is for head, so it covers a conflict fix in it."""
    taken = pending | {"target": target}
    if seen and pending.get("fixed"):
        taken = {mark: value for mark, value in taken.items() if mark not in ("fixing", "fixed")} | {"approved": head}
    if not engine.person:
        taken["typed"] = engine.typed
    elif pending.get("no_go"):
        taken.pop("typed", None)
        taken["no_go"] = False
    if "to_draft" in pending:
        taken |= draft_facts(engine, url)
    if pending.get("ready") and head == pending["from"]:  # an update made before is still compared with the base it brought in
        taken["branch"] = target["base"]
    if taken != pending:
        wait_for(engine, url, taken)
    return taken


def wait_for(engine: Engine, url: str, entry: dict[str, Any]) -> None:
    if not entry.get("no_go") and (lifted := of_pr(cancelled := engine.store.read(CANCELLED), url)):  # only here, as a refused go lifts nothing
        engine.store.write(CANCELLED, {other: why for other, why in cancelled.items() if other not in lifted})
    engine.store.write(MERGING, engine.store.read(MERGING) | {url: entry})


def put_aside(engine: Engine, url: str, pending: dict[str, Any], why: str) -> dict[str, Any]:
    """Gives up the turn of a saved merge that a shared hold stops, and has `workshop status` and the board say why: features/merge_by_tick.md."""
    engine.holds[url] = why
    judge(engine, [url], "held", why)
    if not pending.get("aside"):
        engine.store.write(MERGING, engine.store.read(MERGING) | {url: (pending := pending | {"aside": True})})  # wait_for() would lift a cancel
    return pending


def forget_drop(engine: Engine, url: str) -> None:
    """Takes the notice of a dropped go off needs-you."""
    if url in (notices := engine.store.read(DROPPED)):
        engine.store.write(DROPPED, {other: notice for other, notice in notices.items() if other != url})


def cancel(engine: Engine, cfg: dict[str, Any], url: str) -> str:
    """Ends a waiting merge at your word, that of its whole stack too. The run that listed the PR is answered, and no notice is left, as you asked."""
    from .features import question_guard  # here, as features load this module

    from .features import merge_together

    url, why = own_link(engine, cfg, url), CANCEL_WHY
    in_trial = merge_together.stop(engine, url)  # first, as it raises where the trial is merging
    entry = end_go(engine.store, saved_under(engine, url), why)
    if not (entry or in_trial):
        raise ToolError(f"{url} has no merge waiting.")
    forget_drop(engine, url)
    question_guard.take_back(engine, "merge", pr_key(url))
    engine.store.write(CANCELLED, engine.store.read(CANCELLED) | {url: CANCEL_SAID})
    note_held(engine, cfg, url, why)
    if entry and entry["run"]:
        tell_run(engine, cfg, url, entry["run"], why)
    return f"Cancelled the merge of {url}."


def drop(engine: Engine, url: str) -> None:
    engine.store.write(MERGING, {other: entry for other, entry in engine.store.read(MERGING).items() if other != url})


def merge_listed(engine: Engine, cfg: dict[str, Any], run: Run, ready: str = "", old_go: bool = False) -> str:
    """The PRs a run listed, approved and merged on your go. The agent never does it, so auto mode has nothing to refuse.

    Each merges only at the head recorded when you were asked. One that has moved, or has none, is asked about again, once. A second AI review's offer isn't: a moved head ends it.
    One being brought up to date is waited for, and the agent is answered once none is. ready is the one whose checks the tick has seen pass.
    old_go says no command gave this, as an earlier go is carried on. That finishes the merge of ready and starts none. Without it, this is a new go for each PR listed, for the target each has before any merges.
    Where the last answer failed and the run still waits for it, this sends that one and does nothing else.
    """
    folder = engine.store.files(run)
    owed = ""
    if run.stands in ("wait", "stop") and (folder / MERGE_ANSWER).is_file():
        try:
            owed = (folder / MERGE_ANSWER).read_text(encoding="utf-8")
        except (OSError, ValueError) as failed:  # it counts as none
            engine.store.event(run, "check_failed", reason=f"{MERGE_ANSWER}: {failed}")
    if owed:
        return answer_listed(engine, run, owed)
    if not (urls := listed_prs(folder, engine.store.all())):
        raise ToolError(f"{run.key} lists no PRs to merge.")
    heads = merge_heads(folder)
    done, failed = list(heads.get("done", [])), list(heads.get("failed", []))  # from before it asked again
    stopped: dict[str, str] = dict(heads.get("held", {}))  # why each one isn't merged, kept while others are waited for
    moved: dict[str, tuple[str, str]] = {url: (head, why) for url, (head, why) in heads.get("moved", {}).items()}  # each one's head now, and why it wasn't merged, kept too
    aims: dict[str, dict[str, Any] | Exception] = {}  # the target of your go for each, or why it can't be read
    waiting: list[str] = []
    unread: list[str] = []
    old_go = bool(heads.pop("unheard", False)) or old_go or bool(ready)  # an earlier go ended while the run file couldn't be read, so the run hears that first
    if not old_go:
        engine._log_answer(run, "approved")
        try:
            end_ticks(engine, {url: heads.get(url, "") for url in urls})
        except Offline:
            raise
        except STOPS:  # the loop meets it again, and the run is answered
            pass
        if engine.person and (stopped or moved):  # why your earlier go ended says nothing of this one, which is taken by now
            stopped, moved = {}, {}
            heads = {key: value for key, value in heads.items() if key not in ("held", "moved")}
            (folder / MERGE_HEADS).write_text(json.dumps(heads, indent=2), encoding="utf-8")
        for url in urls:
            try:
                if (pr := engine.tools.pr_state(url))["state"] != "MERGED":
                    aims[url] = target_of(engine, url, pr["baseRefName"], cfg["repos"][repo_of(cfg, url)[0]].get("base", "main"))
            except STOPS as failure:  # raised at its turn, as a go with no target could land anywhere
                aims[url] = failure

    def aim() -> dict[str, Any] | None:
        """The target of the go for this url: read above, or saved with the merge that is carried on."""
        if isinstance(found := aims.get(url) or (pending or {}).get("target"), Exception):
            raise found
        return found

    for url in urls:
        pending = engine.store.read(MERGING).get(url)
        if pending and pending.get("tick"):  # the tick's own, which this go neither waits on nor ends
            pending = None
        if pending and url != ready and url not in stopped and url not in moved and not pending["run"]:  # started by M. First, as the run must hear how it ends also where a read fails
            pending = pending | {"run": f"{run.repo}/{run.key}"}
            engine.store.write(MERGING, engine.store.read(MERGING) | {url: pending})
        try:
            if (pr := engine.tools.pr_state(url))["state"] != "MERGED":
                if url in stopped:
                    continue
                if url in moved:  # refused already, so you're asked about the head it has by then
                    with suppress(*STOPS):
                        moved[url] = engine.tools.checks(url)[0], moved[url][1]
                    continue
                if pending and url != ready:
                    if engine.person and not old_go:  # a new go, which counts where it is for the commit that waits
                        approved, head = heads.get(url, ""), engine.tools.checks(url)[0]
                        if approved in (pending["approved"], head):
                            take_over(engine, url, pending, head, aim(), seen=approved == head)
                    waiting.append(url)
                    continue
                if old_go and url != ready:
                    raise ToolError("your go for it ended before it merged. Give a new one.")
                approved, head = heads.get(url, ""), engine.tools.checks(url)[0]
                if not approved:
                    moved[url] = head, "no commit was recorded when you were asked"
                    if pending:
                        drop(engine, url)
                    continue
                # An approval goes on whatever is there, so a push already made stops before yours does.
                # An update is compared before the approval too, and carries only the commit its own go approved.
                carried = bool(pending) and (head != approved or head != pending["from"]) and carries(engine, cfg, url, pending, head)
                if head != approved and not (carried and names(approved, pending["approved"])):
                    raise head_moved(engine, repo_of(cfg, url)[0], url, approved, head)
                target = aim()
                engine.tools.look_alikes(*read_by_name(engine, cfg, url, pr))
                if not alone(engine, pending):  # an approval is in your name
                    engine.tools.approve(url, f"{engine.mark}Approved for {run.key} on your go in workshop.")
                said = merge(engine, cfg, url, approved, f"{run.repo}/{run.key}", bound=target)
                stopped = dict(merge_heads(folder).get("held", {})) | stopped  # a conflict fix that merge starts can end a go listed here, so it is read again
                if isinstance(said, Updating):
                    waiting.append(url)
                    continue
                if pending and pending.get("fixed"):
                    engine.store.note(run.repo, run.key, "operator_acted", act="merge", pr=url)
            done.append(url)
            moved.pop(url, None)
        except tools.HeadMoved as refusal:
            moved[url] = refusal.head, str(refusal)
            if pending and (run.independent or heads.get("reasked")):  # nothing asks you again
                leave_notice(engine, url, str(refusal), f"{run.repo}/{run.key}")
        except STOPS as failure:
            if pending and (url != ready or waits_out(engine, pending, failure)):  # it's still waiting, and the next tick tries again
                if isinstance(failure, tools.Uncompared):
                    engine.store.note(run.repo, run.key, "check_failed", reason=f"finishing the merge of {url}: {failure}")
                if url != ready and engine.person and not old_go:
                    unread.append(f"{url} keeps the go it had. Where its base has changed, give yours again: {failure}")
                waiting.append(url)
                continue
            if url not in stopped and url not in moved:  # else its go ended before, and a failed read changes nothing
                stopped[url] = " ".join(str(failure).split())
                if pending and pending.get("drafted"):
                    stopped[url] += back_to_draft(engine, url)
                if pending:
                    leave_notice(engine, url, stopped[url], f"{run.repo}/{run.key}")
                if url not in merge_heads(folder).get("held", {}):  # else a conflict fix ended its go and logged that
                    note_held(engine, cfg, url, stopped[url])
        if pending:
            drop(engine, url)
    done = list(dict.fromkeys(done))
    stopped = {url: why for url, why in stopped.items() if url not in done}  # one can merge after an error said it hadn't
    if waiting:
        (folder / MERGE_HEADS).write_text(json.dumps(heads | {"held": stopped, "moved": moved}, indent=2), encoding="utf-8")
        return "\n".join([f"Approved and merged: {', '.join(done) or 'none'}.", f"Waiting on checks: {', '.join(waiting)}. {run.key}'s agent is answered once they're done.", *unread])
    failed += [f"{url}: {why}" for url, why in stopped.items()]
    if moved and not heads.get("reasked") and not run.independent:  # a second AI review's offer is for the commit it read, so a moved head ends it
        (folder / MERGES).write_text("".join(f"{url}\n" for url in moved), encoding="utf-8")
        record = {url: head for url, (head, _) in moved.items()} | {"reasked": True, "done": done, "failed": failed}
        (folder / MERGE_HEADS).write_text(json.dumps(record, indent=2), encoding="utf-8")
        brief = asked_again(run, {url: head for url, (head, _) in moved.items()}, heads, done, failed)
        engine.ask_again(run, brief, "question", word="merge-ask")
        return brief
    for url, (_, why) in moved.items():
        failed.append(f"{url}: {why}")
        note_held(engine, cfg, url, why)
    text = "\n".join([f"Approved and merged: {', '.join(done) or 'none'}.", *([f"Not merged: {'; '.join(failed)}"] if failed else [])])
    engine.keep_answer(run, text)  # before the list goes, so a kill between the two loses neither
    return answer_listed(engine, run, text)


def answer_listed(engine: Engine, run: Run, text: str) -> str:
    """Tells a run what became of the PRs it listed. MERGE_ANSWER keeps the text where that fails."""
    folder = engine.store.files(run)
    for name in (MERGES, MERGE_HEADS):
        (folder / name).unlink(missing_ok=True)  # a tick that saw the merge first has closed the offer
    engine.answer(run, text, who="Workshop, on the person's go,", where="with merge-listed")
    engine.keep_answer(run, "")
    return text


def note_held(engine: Engine, cfg: dict[str, Any], url: str, why: str) -> None:
    from .features.asks import configured  # here, as features load this module

    engine.store.note(configured(cfg, url, url.split("/")[4]), key_of(engine, url), "merge_held", pr=url, why=why)  # a run can list a PR of any repo


def asked_again(run: Run, moved: dict[str, str], heads: dict[str, Any], done: list[str], failed: list[str]) -> str:
    """A whole brief, or the card would fall back on the step's report, which asks about the old commits."""
    number = {url: f"#{url.rsplit('/', 1)[-1]}" for url in moved}
    changed = [f"{number[url]} {'changed since you approved it' if heads.get(url) else 'had no commit recorded'}, now at {head[:7]}." for url, head in moved.items()]
    merged = f"Merged: {', '.join(done) or 'none'}."
    others = [f"Also not merged: {'; '.join(failed)}."] if failed else []
    asks = " and ".join(f"{number[url]} at {head[:7]}" for url, head in moved.items())
    return "\n".join([
        f"Ask: Approve and merge {asks}?",
        "Why now: Your go merges only the commit you were shown.",
        f"Why now: {' '.join([merged, *changed, *others])}",
        f"Option 1: Approve and merge {asks}.",
        "Option 2: Leave them unmerged, and say what to change.",
        "Recommendation: 1, after you look at what is there now.",
    ])


def forget_updates(engine: Engine) -> None:
    """Drops what was recorded of a PR that has merged or closed: its updates, and the notice of a go that ended. One PR is asked about a tick, and each no more than hourly."""
    made, noticed = engine.store.read(UPDATES), engine.store.read(DROPPED)
    urls = [*made, *(url for url in noticed if url not in made)]
    checked = {url: at for url, at in engine.store.read(UPDATES_CHECKED).items() if url in urls}
    due = [url for url in urls if engine.clock() - checked.get(url, float("-inf")) >= UPDATES_POLL]
    if not due:
        return
    url = min(due, key=lambda one: checked.get(one, float("-inf")))
    checked[url] = engine.clock()  # a read that fails waits its turn too, so it never holds up the others
    try:
        if engine.tools.pr_state(url)["state"] != "OPEN":
            engine.store.write(UPDATES, {other: heads for other, heads in engine.store.read(UPDATES).items() if other != url})
            forget_drop(engine, url)
            del checked[url]
    except STOPS as failed:
        print(f"updates: reading whether {url} is still open: {failed}")
    engine.store.write(UPDATES_CHECKED, checked)


def finish_merges(engine: Engine, cfg: dict[str, Any], between: Callable[[], None] = lambda: None) -> None:
    """Moves on each merge that waits for checks. You're told of any that ends unmerged, and the run behind a go that ended gets its answer."""
    for url, notice in list(engine.store.read(DROPPED).items()):
        if not notice["told"]:
            engine.store.write(DROPPED, engine.store.read(DROPPED) | {url: notice | {"told": True}})  # first, so a failed answer isn't sent every tick
            if run_over(engine, notice["run"]):
                engine.tools.notify(f"Workshop: #{url.rsplit('/', 1)[-1]} wasn't merged", f"{notice['why']} {url}")
            tell_run(engine, cfg, url, notice["run"], notice["why"])
            if notice["why"] == CANCEL_WHY and engine.store.read(DROPPED).get(url, {}).get("told"):
                forget_drop(engine, url)  # you asked for that end
    settle_sent(engine, cfg)
    basewatch.look(engine)
    for number, url in enumerate(list(engine.store.read(MERGING))):
        if number:
            between()
        finish_saved(engine, cfg, url)


def finish_saved(engine: Engine, cfg: dict[str, Any], url: str, since: str = "") -> bool:
    """Moves on one saved merge. Given since, only the one saved at that time, so a later go is left alone.

    False where another process is at work on the tick's merges or a run file can't be read, so this one is left as it is.
    """
    if not (pending := engine.store.read(MERGING).get(url)) or since and str(pending["since"]) != since:
        return True
    if engine.store.across_held():
        return False
    if not pending.get("tick"):
        _finish_or_end(engine, cfg, url, pending)
        return True
    with sole(engine, TICK_MERGE_LOCK) as mine:
        if mine:
            _finish_or_end(engine, cfg, url, pending)
    return mine


def _finish_or_end(engine: Engine, cfg: dict[str, Any], url: str, pending: dict[str, Any]) -> None:
    try:
        finish_merge(engine, cfg, url, pending)
    except STOPS as failed:
        if waits_out(engine, pending, failed):  # the next look tries again
            if passes(failed):
                engine.unanswered.add(url)
            engine.store.note(repo_of(cfg, url)[0], key_of(engine, url), "check_failed", reason=f"finishing the merge of {url}: {failed}")
            return
        if isinstance(failed, tools.HeadMoved):  # a push leaves it ready: docs/how-to/deploy.md
            pending = pending | {"drafted": False}
        give_up(engine, cfg, url, pending, " ".join(str(failed).split()))


def finish_merge(engine: Engine, cfg: dict[str, Any], url: str, pending: dict[str, Any]) -> None:
    waited, stack = engine.clock() - pending["since"], pending.get("stack", {})
    reviewed = "" if stack else pending.get("fixed") or pending["approved"]  # each layer of a stack is held to its own head
    try:
        pr = engine.tools.pr_state(url)
        state = pr["state"]
        draft = pending.get("draft", False) and not draft_again(engine, url, pending, pr)
        if pending.get("tick") and not stack:
            settle_ready(engine, url, pr["isDraft"])
        ours = pending.get("tick") and state == "OPEN" and (draft or not pr["isDraft"])
        now = reread(engine, stack) if stack and ours else {}
        head, checks = now[url][:2] if now else engine.tools.checks(url)
        seen = {layer: at.checks for layer, at in now.items()} or {url: checks}
        usual = cfg["repos"][repo_of(cfg, url)[0]].get("base", "main")
        branch = pr.get("baseRefName") or pending["branch"]
        elsewhere = "" if pending.get("tick") or state != "OPEN" else off_target(pending, target_of(engine, url, branch, usual))
        updated = not stack and head != pending["from"] and carries(engine, cfg, url, pending, head)
        still = pending.get("ready") or pending.get("level") and waited >= CI_SETTLE
        weigh = updated or still  # an update on its way may bring the red commit
        done = weigh and all(settled(engine, cfg, layer, pending, found, branch) for layer, found in seen.items())
        every = [c if layer == url else c | {"name": f"{c['name']} on {layer}"} for layer, found in seen.items() for c in found]
        if done and unfinished(every) and basewatch.refusal(engine, url, pr, head, usual, checks):
            done = False  # over a red base, a check still going may be the one that lifts it
        red = basewatch.refusal(engine, url, pr, head, usual, checks if done else None) if weigh else ""
        kind, why = hold_stack(engine, cfg, stack or {url: head}, reviewed) if ours else ("", "")
        theirs = not pending.get("tick") and state == "OPEN" and alone(engine, pending)  # its own checks can still run, and a held one gives up its turn now
        with typed(engine, pending.get("typed", {})):
            aside = principal_hold(engine, cfg, url, pending["run"]) if theirs else ""
        if blamed := base_to_blame(engine, cfg, url, pending, head, branch, (kind, why)) if ours and updated and ci_state(checks) == "failed" else None:
            kind, why, broke = blamed
        named = [read_by_name(engine, cfg, layer, pr if layer == url else engine.tools.pr_state(layer)) for layer in seen] if state == "OPEN" else []  # its GitHub reads wait out a fault as these do
    except StackChanged:  # told at once, as no later read mends it
        raise
    except STOPS as failed:
        if waited >= CI_MINUTES * 60:
            raise
        if passes(failed):
            engine.unanswered.add(url)
        engine.store.note(repo_of(cfg, url)[0], key_of(engine, url), "check_failed", reason=f"finishing the merge of {url}: {failed}")
        return
    fault = pending.get("fault")
    if fault is not None:  # timed afresh, unless this look meets it again
        pending = {key: value for key, value in pending.items() if key != "fault"}
        wait_for(engine, url, pending)
    for used in named:  # outside the try above, as a name found there must end the go at once
        engine.tools.look_alikes(*used)
    listed, tick = pending["run"], pending.get("tick")
    name = repo_of(cfg, url)[0]
    first = trial_first(engine, name, url)
    if aside:
        pending = put_aside(engine, url, pending, aside)
    if ours:
        if went_back(engine, pr, url, listed, "", draft) or head != pending["from"] and not updated:  # a new head gets a new try
            drop(engine, url)
            if draft and pr["isDraft"]:
                note_tick_merge(engine, url, None)  # not set out on any more, so the next PR gets the turn
            else:
                look_again(engine, seen)
            return
        if draft and not pr["isDraft"] and engine.store.read(TICK_MERGES).get(url, {}).get("ready") != head:
            drop(engine, url)  # someone else marked it ready, which merge_turn() leaves to the Principal
            look_again(engine, seen)
            return
        if updated and engine.store.read(TICK_MERGES).get(url, {}).get("ready") == pending["from"]:
            mark_tick_merge(engine, url, ready=head, head=head)  # the tick pushed this one
        elif updated and draft:
            mark_tick_merge(engine, url, head=head)  # so a merge given up isn't tried again at this head
        if kind in ("leave", "refuse"):
            give_up(engine, cfg, url, pending, f"The tick won't merge it: {why}.")
            return
        if kind:
            judge(engine, seen, kind, why)
        if (stack or draft) and kind:
            hold_green(engine, seen, why)
        if blamed and broke and pending.get("broke") != broke:  # a rerun there can turn it green and hide that it failed
            wait_for(engine, url, pending := pending | {"broke": broke})
        if kind == "held" and head == pending["approved"]:  # tried again once clear, and the next PR may go meanwhile
            drop(engine, url)
            look_again(engine, seen)
            return
        if (kind == "held") != pending.get("aside", False):  # kept, as a new try would need a new review: features/merge_by_tick.md
            wait_for(engine, url, pending := pending | {"aside": kind == "held"})
    if state == "CLOSED" and not tick:
        engine.store.write(UPDATES_CHECKED, engine.store.read(UPDATES_CHECKED) | {url: engine.clock()})  # or forget_updates takes the notice off at once
        give_up(engine, cfg, url, pending | {"drafted": False}, "Your go ended, as someone closed the PR.")
    elif state != "OPEN":
        drop(engine, url)
        if listed:
            tell_run(engine, cfg, url, listed)
    elif listed and run_over(engine, listed):  # so its go is too. A push leaves the PR ready: docs/how-to/deploy.md
        give_up(engine, cfg, url, pending | ({"drafted": False} if head != pending["from"] and not updated else {}), f"Your go ended, as {listed}, the run that listed it, is over.")
    elif elsewhere:
        give_up(engine, cfg, url, pending, elsewhere)
    elif pending.get("fixing") and "merge" not in acts_of(cfg):
        give_up(engine, cfg, url, pending, "Your go ended, as `[operator] act` leaves out merge.")
    elif pending.get("fixing") and (held := merge_refusal(engine, cfg, name, url, keys=bool(pending["fixed"])) or security_hold(engine, name, url)):
        give_up(engine, cfg, url, pending, f"Your go ended, as the conflict fix is code you haven't seen: {held}.")
    elif back := went_back(engine, pr, url, listed, pending.get("fixing", ""), draft):
        give_up(engine, cfg, url, pending, back.replace("Your go ended", "The tick left it") if tick else back)
    elif pending.get("fixing") and not pending["fixed"]:
        fixer = engine.store.load(repo_of(cfg, url)[0], pending["fixing"])
        if fixer.over or fixer.stands == "finished":
            give_up(engine, cfg, url, pending, f"{fixer.key} ended with no fix that passed its checks.")
        elif head not in (pending["from"], fixer.pushed) and not updated:
            pushed_over(engine, cfg, url, pending, head)
    elif head == pending["from"] and not (pending.get("ready") or pending.get("level")):
        if waited >= CI_SETTLE:
            give_up(engine, cfg, url, pending, f"GitHub didn't bring its branch up to date with {pending['branch']}.")
    elif head != pending["from"] and not updated:
        pushed_over(engine, cfg, url, pending, head)
    elif red:
        if tick:  # it waits out a red base
            engine.holds[url] = red
            judge(engine, seen, "wait", red)
        else:
            give_up(engine, cfg, url, pending, red)
    elif blamed and (kind or first):
        engine.holds[url] = why or first
    elif blamed:
        if (gap := engine.tools.against_base(url, head))["behind"]:
            save_ahead(engine, cfg, url, head, checks, gap, pending | {"rounds": max(pending["rounds"] - bool(broke), 0)})  # a red base alone uses up no update
        else:
            run_again(engine, cfg, url, pending, head, checks)
    elif ci_state(every) == "failed":
        red = ", ".join(c["name"] for c in every if c["state"] in FAILED_CHECKS)
        when = "after workshop's conflict fix" if pending.get("fixed") else "after it was marked ready" if pending.get("ready") else f"once it was up to date with {pending['branch']}"
        give_up(engine, cfg, url, pending, f"Checks failed {when}: {red}.")
    elif waited >= CI_MINUTES * 60 and (not done or kind and unfinished(every)):
        since, present = "marked ready" if pending.get("ready") else "brought up to date", {c["name"] for c in checks}
        why = f"Its checks hadn't finished {CI_MINUTES} minutes after it was {since}."
        if pending.get("must_check") and not pending.get("ready") and not present & {*(pending["checks"] or present)}:
            from .features import second_check

            first = "Once its second check of the new commit says safe, give" if second_check.checked_head(engine, cfg, name, url, head) else "Give"
            why = f"No check from before its update came back within {CI_MINUTES} minutes. {first} the go again."
        give_up(engine, cfg, url, pending, why)
    elif not done:
        return
    elif first:  # the saved merge stays, so it goes on once the trial is over
        engine.holds[url] = why or first
    elif listed:
        tell_run(engine, cfg, url, listed)
    elif tick:
        if kind:
            engine.holds[url] = why
            return  # before merge() updates the branch or gives up on a red base
        try:
            tick_merge(engine, cfg, url, stack or {url: head}, reviewed)
        except STOPS as failed:
            if engine.store.read(TICK_MERGES).get(url, {}).get("sent"):  # unknown whether it merged, so settle_sent asks again
                engine.unanswered.add(url)
                return
            since = engine.clock() if fault is None else fault
            if isinstance(failed, ReadyFault) and engine.clock() - since < CI_MINUTES * 60:
                engine.unanswered.add(url)
                wait_for(engine, url, pending | {"fault": since})
                engine.holds[url] = str(failed)
                judge(engine, seen, "wait", str(failed))
                return
            if isinstance(failed, (Offline, StackChanged, tools.Shadowed)) or hold_stack(engine, cfg, stack or {url: head}, reviewed)[0] not in ("wait", "held"):
                raise
    elif not isinstance(merge(engine, cfg, url, head), Updating) and pending.get("fixed"):
        engine.store.note(repo_of(cfg, url)[0], key_of(engine, url), "operator_acted", act="merge", pr=url)


def pushed_over(engine: Engine, cfg: dict[str, Any], url: str, pending: dict[str, Any], head: str) -> None:
    engine.tools.notify(f"Workshop: #{url.rsplit('/', 1)[-1]} wasn't merged", f"Someone pushed to it while it waited for its checks: {url}")
    if pending["run"]:
        tell_run(engine, cfg, url, pending["run"])  # which refuses the new head, drops the entry and asks again, or says why it can't
    else:
        drop(engine, url)
        refusal = tools.HeadMoved(url, pending["approved"], head)
        log_refusal(engine, repo_of(cfg, url)[0], refusal)
        leave_notice(engine, url, f"Someone pushed to it while it waited for its checks. {refusal}")


def went_back(engine: Engine, pr: dict[str, Any], url: str, listed: str, fixing: str, draft: bool = False) -> str:
    """Why your go ended, where the PR is a draft again or a run of its own is working on it. The run that listed it never stops it, nor the conflict fix the go waits for. draft is a saved merge the tick never marked ready."""
    if pr["isDraft"] and not draft:
        return DRAFT_AGAIN
    if worker := next((r for r in engine.store.all() if r.stands == "working" and not r.reviewing and r.key != fixing and listed not in (r.key, f"{r.repo}/{r.key}") and same_pr(r.pr, url)), None):
        return f"Your go ended, as {worker.key} is working on the PR."
    return ""


def times_to_draft(engine: Engine, url: str) -> int:
    return sum(e.get("event") == "convert_to_draft" for e in engine.tools.timeline(url))


def draft_facts(engine: Engine, url: str) -> dict[str, Any]:
    """What a go given now is held to: whether the PR is a draft, and how often it went back to draft."""
    return {"draft": engine.tools.pr_state(url)["isDraft"], "to_draft": times_to_draft(engine, url)}


def draft_again(engine: Engine, url: str, pending: dict[str, Any], pr: dict[str, Any]) -> bool:
    """Whether the PR went back to draft since the go, by anyone, workshop included. Only a merge that waits after an update holds the count."""
    return pr["isDraft"] and "to_draft" in pending and times_to_draft(engine, url) != pending["to_draft"]


def leave_notice(engine: Engine, url: str, why: str, run: str = "") -> None:
    """Has needs-you and the board say why your go ended, to a run that has its answer already."""
    engine.store.write(DROPPED, engine.store.read(DROPPED) | {url: {"why": why, "run": run, "told": True}})


def give_up(engine: Engine, cfg: dict[str, Any], url: str, pending: dict[str, Any], why: str) -> None:
    """Ends a saved merge and tells you. One of the tick has each layer marked as tried by now, so no failed read here can lose that: features/merge_by_tick.md."""
    drop(engine, url)
    if pending.get("drafted"):
        why += back_to_draft(engine, url)
    leave_notice(engine, url, why, pending["run"])
    engine.verdicts.update({layer: {"kind": "leave", "why": why} for layer in pending.get("stack") or [url]})
    note_held(engine, cfg, url, why)
    engine.tools.notify(f"Workshop: #{url.rsplit('/', 1)[-1]} wasn't merged", f"{why} {url}")
    if pending["run"]:
        tell_run(engine, cfg, url, pending["run"], why)


def run_over(engine: Engine, ref: str) -> bool:
    """Whether the run that listed a PR takes no answer: it's over, or its file is gone."""
    try:
        return engine.store.find(ref).over
    except KeyError:
        return True
    except Unreadable:
        return False  # nothing says it's over


def tell_run(engine: Engine, cfg: dict[str, Any], url: str, ref: str, why: str = "") -> None:
    """Carries on the run's merge-listed, with this PR ready to merge, or with why it won't be. A run that is over is told nothing. One whose file can't be read is told why once that is mended."""
    if run_over(engine, ref):
        return
    try:
        if not hold_listed(engine.store, ref, url, why):
            raise ToolError(f"{ref} no longer lists {url}.")
        print(merge_listed(engine, cfg, engine.store.find(ref), "" if why else url, old_go=True))
    except Unreadable:
        if why:
            engine.store.write(DROPPED, engine.store.read(DROPPED) | {url: {"why": why, "run": ref, "told": False}})  # so each tick tries again
    except STOPS as failed:
        if url in engine.store.read(MERGING):  # it never got to merge_listed(), so its go ends here
            note_held(engine, cfg, url, " ".join(str(failed).split()))
        drop(engine, url)  # or every tick would try again
        engine.tools.notify(f"Workshop: {ref} needs you", f"Its listed merges couldn't be finished: {failed}")

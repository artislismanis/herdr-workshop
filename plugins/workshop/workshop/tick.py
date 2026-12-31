"""One tick: move every run on, look after watched PRs and merged work, and start what's ready while there's room."""

import time
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import partial
from itertools import groupby
from pathlib import Path
from typing import Any

from . import features, followups, merge_reads, launch, looks, operator, outcomes, pausing, reconcile, workstream_lead
from .backlog import poll
from .blocking import queue_of
from .boardview import DONE_HOURS, Standing
from .chat import CHAT
from .checkouts import sync_checkouts
from .engine import APPROVALS, ENVIRONMENTS, MANUAL, STOPS, SWEEP_EVERY, SWEEPS, WATCH, Engine, Stop
from .engine_after_merge import merge_point
from .engine_base import TICK_MERGE_LEFT, MERGING, same_pr
from .engine_reviews import blocking_ids
from .keep import WATCH_DAYS, Facts, cleared, comment_ids, decide, fresh, thread_of
from .launch import HOLDING, PATIENCE, TICK_WAIT, BadFloor, acts_of, begin, begin_fix_ci, begin_fix_conflict, begin_independent, begin_reply, begin_sweep, being_prepared, chat_of, floor_of, load_held, locked, no_room, open_prs_held, overlap_held, prepare_source, queue_held, read_limits, repo_of, save_skipped, slots_used, stack_on, work_item_pipeline, work_of, set_room
from .merging import finish_merges, forget_updates, review_due, saved_tick_merges, unheard
from .open_prs import TICK_AGE, shared
from .pipeline import PipelineError, role_settings
from .remind import notice, remind
from .review import finding_blocks, needs_you
from .scoring import score
from .shell import Limited, ToolError, dns_failure, ends_on_sigterm, hosts, limited_by
from .sources import GitHubSource, MultiSource, failures, for_key, left_queue, make_source, needs_labels
from .store import HERDR, SNAPSHOT, TICK_HEALTH, Run, read_state
from .tools import FAILED_CHECKS, owner_repo
from .without_me import reply_pushes


APPROVALS_AFTER = 60  # seconds after a push before comparing, as GitHub takes a moment to dismiss an approval
WATCH_CALLS = "watch_calls.json"  # each repo's totals since its last watch_read
LONG_HOLD = 50  # seconds in one hold of the lock that log `lock_held`
WATCH_READ_EVERY = 3600  # one event an hour, as a line a tick would soon be most of the log
DNS = "dns.json"  # why ticks are doing nothing, empty once names resolve
HOOKS = "hooks.json"  # the last error of each feature hook and each run on a tick, so each is logged once
UNSTARTED = "unstarted.json"  # why each work item didn't start, so it's said once and not every tick

def start_sweeps(engine: Engine, cfg: dict[str, Any]) -> None:
    """Sweeps are due by the calendar, but they queue behind the same limits and slots as work items. One waiting for your answer isn't joined by another."""
    seen = engine.store.read(SWEEPS)
    for name, repo in cfg["repos"].items():
        for sweep, every in repo.get("sweeps", {}).items():
            if every not in (*SWEEP_EVERY, MANUAL):
                raise KeyError(f"{name}'s {sweep} sweep runs weekly, monthly or manual, not {every}")
            if every == MANUAL:
                continue
            waiting = any(r.repo == name and r.sweeping == sweep and not r.over for r in engine.store.all())
            if waiting or engine.clock() - seen.get(f"{name}/{sweep}", {}).get("last", 0) < SWEEP_EVERY[every] or no_room(engine, cfg) or engine.store.across_held():
                continue
            print(f"{name}: starting the {sweep} sweep")
            try:
                begin_sweep(engine, cfg, name, sweep)
            except (Stop, PipelineError, *STOPS) as failed:
                print(f"{name}: {sweep} sweep didn't start: {failed}")

def check_chat(engine: Engine, cfg: dict[str, Any], root: Path | None = None) -> None:
    """Costs tokens, so only in working hours, spaced out, and never against a limit. A failed check waits for the next, and keeps what it knew. Given the lock's folder, the agent runs outside the lock and only the save takes it."""
    chat = chat_of(cfg)
    saved = engine.store.read(CHAT)
    if chat is None or not engine.throttle.working() or engine.throttle.hold_new(0):
        return
    if engine.clock() - saved.get("checked", 0) < cfg["chat"].get("check_minutes", 30) * 60:
        return
    checked = engine.clock()
    save = (lambda work, saving=False: locked(root, work, PATIENCE, saving=saving)) if root else (lambda work, saving=False: work())
    save(lambda: engine.store.write(CHAT, engine.store.read(CHAT) | {"checked": checked}))

    def wanted(url: str) -> bool:
        try:
            return bool(repo_of(cfg, url))
        except (KeyError, ToolError):
            return False

    try:
        found = chat.find(wanted)
    except (*STOPS,) as failed:
        print(f"chat: {failed}")
        return

    def record() -> None:
        now = engine.store.read(CHAT)  # read again, as a reply sent meanwhile marks what it answered
        engine.store.write(CHAT, now | {"found": chat.seen(found, now.get("found", {}))})

    save(record, saving=True)  # the first save runs before the model call, so a busy or moved lock costs one more cheap call

def note_herdr(engine: Engine, whole: bool = False) -> None:
    """What the board says of herdr: that it gave no answer, until a tick where it is asked and answers. Kept in a file, as the board is another process. A part of a tick that asked nothing leaves it; a whole tick that asked nothing clears it."""
    reason = engine.tools.silent
    if not reason and not whole and not engine.tools.asked:
        return
    if reason != engine.store.read(HERDR).get("reason", ""):
        engine.store.write(HERDR, {"reason": reason})

def advance_talks(engine: Engine) -> None:
    """Cheap enough for a refresh: one look at each talk's agent, so one you closed is noticed without the timer."""
    engine.tools.begin_tick()
    for run in engine.store.all():
        if run.stands == "working" and run.phase == "prompted" and run.current and run.current.get("interactive"):
            engine.advance(run)
    note_herdr(engine)

def between_runs(engine: Engine, cfg: dict[str, Any]) -> None:
    """What can't wait for a long tick to end: features/merge_soon.md."""
    for name, module in features.having("between_runs").items():
        hooked(engine, name, "between_runs", partial(module.between_runs, engine, cfg))

def advance_all(engine: Engine, between: Callable[[], None] = lambda: None) -> None:
    """An error in one run costs that run alone: it stays as it was last saved, and the next tick tries it again."""
    from .features.hide_tokens import hide  # here, as features load this module

    engine.tools.begin_tick()
    for found in engine.store.all():
        name, why = f"{found.repo}/{found.key}", ""
        try:
            _advance_one(engine, found)
        except Exception as failed:
            why = hide(f"{type(failed).__name__}: {failed}").encode(errors="backslashreplace").decode()
            print(f"{name}: {why}")
        try:
            log_change(engine, name, why, found.repo, found.key)
        except Exception as unlogged:
            print(hide(f"{name}: can't log how its turn went: {type(unlogged).__name__}: {unlogged}").encode(errors="backslashreplace").decode())
        between()
    note_herdr(engine)

def _advance_one(engine: Engine, found: Run) -> None:
    if not engine.store.exists(found.repo, found.key):  # gone in a pause: docs/reference/commands.md, "When the tick lets go"
        return
    run = engine.store.load(found.repo, found.key)  # a rework ends its review, which an older copy would undo
    if engine.lacks_records(run):
        return
    run = engine.end_if_merged(run)
    run = engine.rework(engine.answered_in_pane(engine.answered_prompt(run)))  # the your-review agent goes idle once it has written the plan
    run = engine.wait_again(run)
    if run.stands == "working":
        engine.live_tick(run)  # a live check's own step: the runs inside move, and the check can end here
    if run.stands == "working":
        engine.advance(run)

def resume_answers(engine: Engine) -> None:
    """Answers that waited for a slot go first, in the order they came, before any new work item."""
    for run in sorted((r for r in engine.store.all() if r.queued_at), key=lambda r: r.queued_at):
        if engine.full():
            break
        engine.resume_answer(run)

def warm_work_items(engine: Engine) -> None:
    """The GitHub reads check_work_items makes, done before the lock so a tick holds it briefly. One that differs by then is read again live."""
    for run in engine.store.all():
        if run.fixing and run.left_as == "green" and run.pr:
            try:
                engine.tools.warm("pr_state", run.pr)
            except STOPS:
                pass
            continue
        if run.ends_on_merge:
            try:
                engine.tools.warm("pr_state", run.pr)
            except STOPS:
                pass  # end_if_merged reads it live and reports what failed
            continue
        if run.stands != "finished" or not run.pr or run.over or not engine.prod_due(run):
            continue
        try:
            pr = engine.tools.warm("pr_state", run.pr)
            if pr["state"] == "MERGED" and not run.merged_by:
                engine.tools.warm("timeline", run.pr)  # for the merge's own record, made once
            if pr["state"] == "MERGED" and (run.environments or ENVIRONMENTS).get(pr.get("baseRefName", run.base)) == "preprod":
                engine.tools.warm("reached", Path(run.repo_path), run.pr, merge_point(pr), engine.prod_branches(run))
        except STOPS:
            pass  # check_work_items reads it live and reports what failed

def check_work_items(engine: Engine, between: Callable[[], None] = lambda: None) -> None:
    for found in engine.store.all():
        between()
        if not engine.store.exists(found.repo, found.key):
            continue
        run = engine.store.load(found.repo, found.key)  # landing a delivery ends its fix runs, which an older copy would undo
        if run.found_late:
            continue
        if run.reviewing and not run.check_of and not run.claimed and not run.over:
            run = engine.watch(run)
        if run.independent and not run.check_of and not run.over and run.stands in ("stop", "wait") and not any(r.repo == run.repo and r.reviewed_by == run.key for r in engine.store.all()) and not engine.store.across_held():
            engine.drop(run, "the delivery run it reviews has restarted", person=False)  # nothing is left to read its work item from
            continue
        if run.blocked_at and run.takes_word:  # a saved run can be done and still carry it
            engine.advance(engine.unblock(run))
        elif run.stands == "finished" and run.pr and not run.over:
            engine.land(run)
        elif run.fixing and run.left_as == "green" and run.pr:
            engine.follow_green(run)

def compare_due(engine: Engine, entry: dict[str, Any]) -> bool:
    return bool(entry["had"]) and engine.clock() - entry["at"] >= APPROVALS_AFTER

def check_approvals(engine: Engine) -> None:
    """Lists who a push of workshop's cost an approval, once GitHub has had time to dismiss it."""
    runs = {(r.repo, r.key): r for r in engine.store.all()}
    entries = engine.store.read(APPROVALS)
    changed = False
    for url, entry in list(entries.items()):
        run = runs.get((entry["repo"], entry["key"]))
        if run is None or run.over or run.merged_by:
            del entries[url]
            changed = True
            continue
        if not compare_due(engine, entry):
            continue
        try:
            standing = engine.tools.approvers(url)
        except STOPS as failed:  # the next tick tries again
            engine.store.event(run, "check_failed", reason=f"approvals after a push: {failed}")
            continue
        if gone := [who for who in entry["had"] if who not in standing]:
            engine.store.event(run, "approvals_lost", pr=url, who=gone)
            engine.tools.notify(f"Workshop: {run.key} lost an approval", f"A push took away the approval of {', '.join(gone)} on {url}. a on the board, or workshop rerequest {url}, asks for another review.")
        entry["lost"] = [who for who in dict.fromkeys(entry["lost"] + gone) if who not in standing]
        entry["had"], changed = [], True
        if not entry["lost"]:
            del entries[url]
    if changed:
        engine.store.write(APPROVALS, entries)

def rerequest(engine: Engine, cfg: dict[str, Any], url: str) -> None:
    """Asks again those who requested changes, and those a push cost an approval who haven't approved since."""
    url = url.rstrip("/")
    name, number = repo_of(cfg, url)
    entries = engine.store.read(APPROVALS)
    entry = entries.get(url)
    listed = entry["lost"] if entry else []
    standing = engine.tools.approvers(url) if listed else []
    lost = [who for who in listed if who not in standing]
    engine.tools.rerequest(Path(cfg["repos"][name]["path"]).expanduser(), number, lost)
    if not listed:
        return
    entry["lost"] = []  # only once GitHub has the request, so a failure leaves it offered
    if not entry["had"]:
        del entries[url]
    engine.store.write(APPROVALS, entries)
    if lost:
        engine.store.note(entry["repo"], entry["key"], "rerequested")

def restack_all(engine: Engine) -> None:
    for run in engine.store.all():
        if run.below:
            engine.restack(run)

def watched_runs(engine: Engine, cfg: dict[str, Any]) -> list[Run]:
    """The deliveries to look at: an open PR, in a repo that watches, whose watch hasn't ended."""
    entries = engine.store.read(WATCH)
    return [
        r for r in engine.store.all()
        if engine.delivered(r) and not r.merged_by and cfg.get("repos", {}).get(r.repo, {}).get("watch") and entries.get(r.pr, {}).get("ended", "") in ("", "turned off")
    ]

def warm_watched(engine: Engine, cfg: dict[str, Any]) -> dict[str, str]:
    """The GitHub reads watch_prs, check_approvals and the second checks make, batched before the lock, and why each repo's batch failed. The watch takes the health of a PR from `open_health`."""
    from .features import second_check

    runs = {(r.repo, r.key): r for r in engine.store.all()}
    due = [
        url for url, entry in engine.store.read(APPROVALS).items()
        if (run := runs.get((entry["repo"], entry["key"]))) and not run.over and not run.merged_by and compare_due(engine, entry)
    ]
    checked = second_check.watched(engine, cfg)
    return engine.tools.read_watched([*(r.pr for r in watched_runs(engine, cfg)), *due, *checked], due, checked)

def open_health(engine: Engine, cfg: dict[str, Any]) -> tuple[dict[str, dict[str, Any]], str]:
    """The shared read of the open PRs, where any is watched, or why it failed."""
    if not watched_runs(engine, cfg):
        return {}, ""
    try:
        return shared(engine.store.root, cfg, engine.clock, TICK_AGE), ""
    except STOPS as failed:
        return {}, f"reading the open PRs: {failed}"

@dataclass
class Batch:
    """What the reads did before the lock: why each GitHub repo's batch failed, the calls they made, and why the shared read of the open PRs failed."""

    failed: dict[str, str] = field(default_factory=dict)
    calls: Counter[str] = field(default_factory=Counter)
    unread: str = ""

def count_watch(engine: Engine, watched: list[Run], calls: Counter[str], failed: dict[str, str]) -> None:
    """Adds this tick to each watched repo's totals, and logs them once an hour."""
    if not watched:
        return
    state, now = engine.store.read(WATCH_CALLS), engine.clock()
    for name in dict.fromkeys(r.repo for r in watched):
        where = {owner_repo(r.pr) for r in watched if r.repo == name}
        total = state.get(name) or {"ticks": 0, "calls": 0, "fell_back": 0, "since": now}
        total["ticks"] += 1
        total["calls"] += sum(calls[w] for w in where)
        total["fell_back"] += any(w in failed for w in where)
        if now - total["since"] >= WATCH_READ_EVERY:
            engine.store.note(name, "watch", "watch_read", ticks=total["ticks"], calls=total["calls"], fell_back=total["fell_back"])
            total = {"ticks": 0, "calls": 0, "fell_back": 0, "since": now}
        state[name] = total
    engine.store.write(WATCH_CALLS, state)

def end_watches(engine: Engine, cfg: dict[str, Any]) -> None:
    """Ends the watch on a PR that's over, or whose repo has turned it off, and forgets those that merged."""
    runs = {(r.repo, r.key): r for r in engine.store.all()}
    entries = engine.store.read(WATCH)
    changed = False
    for url, entry in list(entries.items()):
        run = runs.get((entry["repo"], entry["key"]))
        over = "removed" if run is None else run.how if run.over else "merged" if run.merged_by else ""
        why = over or ("" if cfg.get("repos", {}).get(entry["repo"], {}).get("watch") else "turned off")
        if why and not entry["ended"]:
            engine.store.note(entry["repo"], entry["key"], "watch_stopped", reason=why)
            entry["ended"], changed = why, True
        if run is None or run.over:
            del entries[url]
            changed = True
    if changed:
        engine.store.write(WATCH, entries)

@dataclass
class Look:
    """What one look found about a merged PR. closed is None where the work item couldn't be read."""

    merged: outcomes.Merged
    at: float
    failed: list[str] = field(default_factory=list)
    reverted: str = ""
    fixes: list[str] = field(default_factory=list)
    closed: bool | None = None

def outcomes_waiting(engine: Engine, cfg: dict[str, Any]) -> list[outcomes.Merged]:
    """The merged PRs a look is due for. None for 6 hours after the last one."""
    now = engine.clock()
    if now - engine.store.read(outcomes.STATE).get("looked", 0) < outcomes.EVERY:
        return []
    return [m for m in outcomes.due(engine.store.history(), now) if m.repo in cfg.get("repos", {})]

@dataclass
class Asked:
    """What a look has still to read of one merged PR."""

    look: Look
    reverted: list[tuple[str, str]]
    cwd: Path
    source: Any  # the source of the work item, or why there's none
    key: str  # the work item, as `source` knows it


def look_outcomes(engine: Engine, cfg: dict[str, Any]) -> list[Look]:
    """The reads check_outcomes needs. They change nothing, and are slow, so they run with no lock: features/outcome_look.md."""
    waiting = outcomes_waiting(engine, cfg)
    if not waiting:
        return []
    now, state = engine.clock(), engine.store.read(outcomes.STATE)
    engine.store.write(outcomes.STATE, state | {"looked": now})  # first, so a failure isn't tried again every tick
    logs: dict[str, list[tuple[str, float, str]] | Exception] = {}
    asked = []
    for merged in waiting:
        look, repo = Look(merged, now), cfg["repos"][merged.repo]
        where, number, commit = _named(merged)
        reverted = []
        if merged.repo not in logs:
            try:
                since = min(m.at for m in waiting if m.repo == merged.repo)
                logs[merged.repo] = engine.tools.base_log(Path(repo["path"]).expanduser(), repo.get("base", "main"), since)
            except STOPS as failed:
                logs[merged.repo] = failed
        commits = logs[merged.repo]
        if isinstance(commits, Exception):
            look.failed.append(f"reverts of {merged.pr}: {commits}")
        else:
            reverted = outcomes.reverts(commits, where, number, commit, merged.at)
            look.reverted = reverted[0][0] if reverted else ""
        key = merged.key
        try:
            source = make_source(merged.repo, repo, cfg.get("jira", {}))
            if isinstance(source, MultiSource):
                source, key = source.owner(key)
        except STOPS as failed:
            source = failed
        asked.append(Asked(look, reverted, Path(repo["path"]).expanduser(), source, key))
    found, limit = read_merged(engine, asked)
    unread = [one for one in asked if not judge_merged(one, found)]
    if limit and unread:
        unread[0].look.failed.append(f"GitHub's hourly limit stopped the look, with {len(unread)} merged PRs unread: {limit}")
    return [one.look for one in asked]


def _named(merged: outcomes.Merged) -> tuple[str, str, str]:
    """The owner/repo and number of the PR, and its merge commit."""
    return owner_repo(merged.pr), merged.pr.rstrip("/").rsplit("/", 1)[-1], merged.event.get("commit", "")


def read_merged(engine: Engine, asked: list[Asked]) -> tuple[dict[tuple[Path, str], Any], Limited | None]:
    """Reads the PRs, and the work items that are on GitHub, many to a call. Stops at the hourly limit, and says so."""
    wanted: dict[Path, dict[str, None]] = {}  # in order, so the limit leaves whole PRs behind
    for one in asked:
        wanted.setdefault(one.cwd, {})[one.look.merged.pr] = None
        if isinstance(one.source, GitHubSource):
            wanted.setdefault(one.source.repo, {})[one.key] = None
    found: dict[tuple[Path, str], Any] = {}
    for cwd, targets in wanted.items():
        answers: dict[str, Any] = {}
        limit = None
        try:
            engine.tools.merged_reads(cwd, list(targets), answers)
        except Limited as held:
            limit = held
        found |= {(cwd, target): answer for target, answer in answers.items()}
        if limit:
            return found, limit
    return found, None


def judge_merged(one: Asked, found: dict[tuple[Path, str], Any]) -> bool:
    """Fills in the look from what was read. False where the limit left something of it unread."""
    look, merged, source = one.look, one.look.merged, one.source
    where, number, commit = _named(merged)
    pr = found.get((one.cwd, merged.pr))
    item = found.get((source.repo, one.key)) if isinstance(source, GitHubSource) else None
    unread = pr is None or isinstance(source, GitHubSource) and item is None
    if pr is not None and not (isinstance(source, GitHubSource) and item is None):
        try:
            if isinstance(pr, ToolError):
                raise pr
            if isinstance(source, Exception):
                raise source
            if isinstance(item, ToolError):
                raise item
            linked = item["timeline"] if item else source.timeline(one.key) if hasattr(source, "timeline") else []
            look.fixes = list(dict.fromkeys(outcomes.fixes(pr["timeline"] + linked, where, number, commit, merged.at, one.reverted)))
        except STOPS as failed:
            look.failed.append(f"fixes after {merged.pr}: {failed}")
    try:
        if isinstance(source, Exception):
            raise source
        if isinstance(item, ToolError):
            raise item
        if not isinstance(source, GitHubSource):
            look.closed = source.closed(one.key)
        elif item:
            look.closed = item["closed"]
    except STOPS as failed:
        look.failed.append(f"work item of {merged.pr}: {failed}")
    return not unread

def check_outcomes(engine: Engine, cfg: dict[str, Any], looked: list[Look] | None = None) -> None:
    """Logs what became of merged PRs, each thing once, as the log says what's already noted."""
    looked = look_outcomes(engine, cfg) if looked is None else looked
    if not looked:
        return
    history = engine.store.history()
    noted = {(e["type"], e["repo"], e["pr"], e.get("fix", "")) for e in history if e["type"] in ("reverted", "followed_up", "reopened")}
    auto = {(e["repo"], e["pr"]): e["source"] for e in history if e["type"] == "auto_approved"}
    state = engine.store.read(outcomes.STATE)
    closed: dict[str, float] = state.get("closed", {})  # each PR whose work item it saw closed, and when it last did
    failed_at: float = state.get("failed_at", 0)  # the last look whose failures are logged, so a second go adds none
    for look in looked:
        repo, key, pr = look.merged.repo, look.merged.key, look.merged.pr
        for reason in look.failed if look.at > failed_at else []:
            engine.store.note(repo, key, "check_failed", reason=reason)
        if look.reverted and ("reverted", repo, pr, "") not in noted:
            engine.store.note(repo, key, "reverted", pr=pr, commit=look.reverted)
            if source := auto.get((repo, pr)):  # the revert itself rules the source out, so this only tells you
                engine.tools.notify(f"Workshop: {key} reverted", f"{pr} was auto-approved and is reverted, so auto-approve is off for {repo}/{source}. workshop reset-auto {repo} {source} turns it on again.")
        for fix in look.fixes:
            if ("followed_up", repo, pr, fix) not in noted:
                engine.store.note(repo, key, "followed_up", pr=pr, fix=fix)
        # Only after it was seen closed: a Markdown source never says closed, and some Jira setups don't close on a merge.
        # That sighting has to be inside the window, not this one, so a last look can find what was reopened just before the end.
        if look.closed:
            closed[pr] = look.at
        elif look.closed is False and pr in closed and closed[pr] <= look.merged.at + outcomes.WINDOW and ("reopened", repo, pr, "") not in noted:
            engine.store.note(repo, key, "reopened", pr=pr)
    seen = {look.merged.pr for look in looked}
    engine.store.write(outcomes.STATE, state | {"closed": {pr: at for pr, at in closed.items() if pr in seen}, "failed_at": max([failed_at, *(look.at for look in looked)])})

def look_again(engine: Engine, looked: list[Look]) -> None:
    """For a look that couldn't be logged, so a tick starts it again in an hour rather than in 6."""
    state = engine.store.read(outcomes.STATE)
    if looked and state.get("looked") == looked[0].at:  # not where another has looked since
        engine.store.write(outcomes.STATE, state | {"looked": looked[0].at - outcomes.EVERY + outcomes.AGAIN})


SAVED_LOOK = {"repo": str, "key": str, "pr": str, "merged_at": (int, float), "at": (int, float), "failed": [str], "reverted": str, "fixes": [str], "closed": (bool, type(None))}


def save_look(engine: Engine, looked: list[Look]) -> None:
    """For a look an install kept from the log, for the new code to log."""
    looks = [{"repo": one.merged.repo, "key": one.merged.key, "pr": one.merged.pr, "merged_at": one.merged.at, "at": one.at, "failed": one.failed, "reverted": one.reverted, "fixes": one.fixes, "closed": one.closed} for one in looked]
    engine.store.write(outcomes.SAVED, {"version": 1, "looks": looks})


def saved_look(engine: Engine) -> list[Look]:
    """What `save_look` kept. None of it where the file is damaged, or of a kind this code doesn't know."""
    try:
        found = engine.store.read(outcomes.SAVED)
    except (ValueError, RecursionError):
        found = {}
    if not (isinstance(found, dict) and found.get("version") == 1 and isinstance(found.get("looks"), list)):
        return []
    if not all(isinstance(one, dict) and all(_is(one.get(name, ...), kind) for name, kind in SAVED_LOOK.items()) for one in found["looks"]):
        return []
    return [Look(outcomes.Merged(one["repo"], one["key"], one["pr"], one["merged_at"], {}, []), one["at"], one["failed"], one["reverted"], one["fixes"], one["closed"]) for one in found["looks"]]


def _is(value: Any, kind: Any) -> bool:
    if isinstance(kind, list):
        return isinstance(value, list) and all(_is(item, kind[0]) for item in value)
    return isinstance(value, kind)


def log_saved_look(engine: Engine, cfg: dict[str, Any]) -> None:
    """Logs the kept look, then drops it. Run with the lock."""
    check_outcomes(engine, cfg, saved_look(engine))
    engine.store.state_path(outcomes.SAVED).unlink(missing_ok=True)

def only_updates(engine: Engine, run: Run, at: str, head: str) -> bool:
    """Whether the PR has nothing on top of the commit at but clean merges of its base, whoever made them. A failed read counts as no, and the watch goes on."""
    try:
        while head != at:
            parents = engine.tools.parents(run.pr, head)
            if len(parents) != 2 or not engine.tools.took_base(Path(run.worktree), run.pr, *parents, head, run.base):
                return False
            head = parents[0]
    except STOPS as failed:
        engine.store.event(run, "check_failed", reason=f"comparing the checkout with {run.pr}: {failed}")
        return False
    return True

def watch_facts(engine: Engine, cfg: dict[str, Any], run: Run, health: dict[str, Any]) -> Facts:
    head, work, active = health["head"], Path(run.worktree), slots_used(engine)
    red = {c["name"] for c in health["checks"] if c["state"] in (*FAILED_CHECKS, "SKIPPED")}  # as at `ci`
    changed = bool(run.worktree) and bool(engine.tools.tracked_changes(work) or engine.tools.unpushed(work, run.branch))
    lags = bool(run.worktree) and not changed and (at := engine.tools.head(work)) != head
    behind = lags and only_updates(engine, run, at, head)
    return Facts(
        on=True,
        days=cfg["repos"][run.repo].get("watch_days", WATCH_DAYS),
        now=engine.clock(),
        stacked=bool(run.below),
        other_run=engine.other_run(run),
        working=engine.tools.agent_status(run.agent) in ("working", "blocked"),
        rework=(engine.store.files(run) / "rework.md").exists(),
        # A checkout that isn't at the PR's head, say after someone else's push, would get a fix it can't push.
        unfinished=changed or lags and not behind,
        behind=behind,
        full=active >= cfg.get("max_active", 2) or bool(engine.throttle.hold_new(active) or load_held(cfg)),  # not max_waiting, as a fix shrinks that pile
        replying=any(r.owes_replies and same_pr(r.pr, run.pr) and not r.over for r in engine.store.all()),
        red_passed=head in run.left_red and not red & set(engine._required(run)),
    )

def hold_thread(engine: Engine, run: Run, entry: dict[str, Any], thread: str, reason: str, why: str) -> dict[str, Any]:
    """Ends the watch on one thread and tells you, once."""
    entry = entry | {"held": entry.get("held", {}) | {thread: reason}}
    engine.keep_watched(run.pr, entry)
    engine.store.event(run, "thread_held", thread=thread, reason=reason)
    engine.tools.notify(f"Workshop: {run.key} needs you", why)
    return entry

def hear_comments(engine: Engine, cfg: dict[str, Any], run: Run, entry: dict[str, Any]) -> tuple[dict[str, Any], dict[str, list[int]]]:
    """The entry, and the comments waiting for a reply. A failed read or lookup marks nothing as seen, so the next tick tries again."""
    try:
        found = engine.tools.conversation(run.pr)
        for reply_run in [r for r in engine.store.all() if r.replying and same_pr(r.pr, run.pr)]:
            for comment in needs_you(engine.store.files(reply_run) / "replies.json"):
                thread = thread_of(found, comment)
                if thread and thread not in entry.get("held", {}):
                    entry = hold_thread(engine, run, entry, thread, "needs you", f"A comment asks for more than a reply, see its report: {run.pr}")
        if "seen" not in entry:  # what was said before the watch began isn't its to answer
            entry = entry | {"seen": comment_ids(found)}
            engine.keep_watched(run.pr, entry)
            return entry, {}
        return entry, unheard(cfg, run, found, entry)
    except STOPS as failed:
        engine.store.event(run, "check_failed", reason=f"comments: {failed}")
        return entry, {}

def look_live(engine: Engine, cfg: dict[str, Any], run: Run, entry: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], Facts]:
    """The PR as GitHub has it now, with its entry and facts to match."""
    health = engine.tools.health(run.pr)
    entry = cleared(entry, health)
    engine.keep_watched(run.pr, entry)
    return health, entry, watch_facts(engine, cfg, run, health)

def watch_prs(engine: Engine, cfg: dict[str, Any], batch: Batch | None = None, earlier: Counter[str] | None = None) -> None:
    """One look at each watched PR, starting a fix or a reply where one is due. Earlier is the calls this tick's watch made before this."""
    batch = batch or Batch()
    before = Counter(engine.tools.reads)
    end_watches(engine, cfg)
    watched = watched_runs(engine, cfg)
    saved, unread = ({}, batch.unread) if batch.unread else open_health(engine, cfg)
    for run in watched:
        if why := batch.failed.get(owner_repo(run.pr)):
            engine.store.event(run, "check_failed", reason=f"batched PR read: {why}")
        entry = engine.store.read(WATCH).get(run.pr)
        if entry is None or entry["ended"]:  # turned back on, it gets its days again, though not its pushes
            entry = (entry or fresh(run.repo, run.key, engine.clock())) | {"since": engine.clock(), "ended": ""}
            entry.pop("seen", None)  # nor is what was said while it was off
            engine.keep_watched(run.pr, entry)
            engine.store.event(run, "watching")
        if unread:
            engine.store.event(run, "check_failed", reason=unread)
            continue
        waits: dict[str, list[int]] = {}
        try:
            health, facts, live = saved.get(run.pr), Facts(), False
            if health:
                facts = watch_facts(engine, cfg, run, health)
            # The saved answer only ever says there is nothing to do: features/github_limit.md, "A read that decides asks GitHub in full"
            if not health or cleared(entry, health) != entry or decide(health, entry, facts)[0]:
                (health, entry, facts), live = look_live(engine, cfg, run, entry), True
            if decide(health, entry, facts)[0] != "stop":
                entry, waits = hear_comments(engine, cfg, run, entry)
            if not live and decide(health, entry, facts, waits)[0]:
                health, entry, facts = look_live(engine, cfg, run, entry)
        except STOPS as failed:
            engine.store.event(run, "check_failed", reason=str(failed))
            continue
        action, why = decide(health, entry, facts, waits)
        if action == "stop":
            engine.keep_watched(run.pr, entry | {"ended": why})
            engine.store.event(run, "watch_stopped", reason=why)
            if why == "days up":
                engine.tools.notify(f"Workshop: {run.key} is no longer watched", f"Its days are up, and it's still open: {run.pr}")
        elif action == "spent":
            # Marked as tried, so you're told once for this head.
            engine.keep_watched(run.pr, entry | {"tried": entry["tried"] | {why: health["head"]}})
            what = "It conflicts" if why == "conflict" else "CI is red"
            pushed = ", ".join(tried["commit"][:12] for tried in entry["pushes"][why])
            engine.tools.notify(f"Workshop: {run.key} needs you", f"{what} again after three pushes ({pushed}), so the watch starts no more fixes for that: {run.pr}")
        elif action == "held":
            hold_thread(engine, run, entry, why, "three tries", f"A thread has had three replies, so the watch leaves it to you: {run.pr}")
        elif action:
            if engine.store.across_held():
                break
            unmarked = entry
            # Recorded first, so a start that fails isn't tried again every tick, and a comment that needs no answer isn't heard twice.
            if action == "reply":
                tries = entry.get("tries", {})
                entry = entry | {"seen": [*entry["seen"], *(comment for new in waits.values() for comment in new)], "tries": tries | {thread: tries.get(thread, 0) + 1 for thread in waits}}
            else:
                entry = entry | {"tried": entry["tried"] | {action: health["head"]}}
            engine.keep_watched(run.pr, entry)
            what, begin_it = ("reply", begin_reply) if action == "reply" else (f"{action} fix", begin_fix_conflict if action == "conflict" else begin_fix_ci)
            print(f"{run.repo}: starting the {what} on {run.pr}")
            try:
                if facts.behind:
                    engine.tools.follow_pr(Path(run.worktree), run.branch, run.base, health["head"])
                begin_it(engine, cfg, run.pr)
            except (Stop, PipelineError, *STOPS) as failed:
                if limited_by(failed):
                    engine.keep_watched(run.pr, unmarked)
                    print(f"{run.repo}: the {what} on {run.pr} waits for GitHub's hourly limit")
                    continue
                print(f"{run.repo}: the {what} on {run.pr} didn't start: {failed}")
                engine.store.event(run, "check_failed", reason=f"The {what} didn't start: {failed}")
                engine.tools.notify(f"Workshop: {run.key}'s {what} didn't start", f"{failed} {run.pr}")
    count_watch(engine, watched, batch.calls + (earlier or Counter()) + (Counter(engine.tools.reads) - before), batch.failed)

def start_reviews(engine: Engine, cfg: dict[str, Any]) -> None:
    """The second checks, then one second AI review for each other drafted PR that's due one, then a reply run for each blocking verdict. All obey max_active and the usage limits, and none needs the watch."""
    from .features import late_findings, second_check

    hooked(engine, "late_findings", "tick_reviews", partial(late_findings.tick_reviews, engine, cfg))  # first, as a reply run it settles holds no review
    hooked(engine, "second_check", "tick_reviews", partial(second_check.tick_reviews, engine, cfg))
    tick_merges = saved_tick_merges(engine.store, cfg).repos
    history = engine.store.history() if tick_merges else []
    left = engine.store.read(TICK_MERGE_LEFT)

    def due_head(run: Run, first: bool, aside: str) -> str | None:
        """The head a review of the PR would read, or None where none is due."""
        pr = engine.tools.pr_state(run.pr, fresh=True)  # the run may not have seen a merge yet, nor your go that took it out of draft
        if pr["state"] == "MERGED" or not pr["isDraft"]:
            return None
        head: str = pr.get("headRefOid", "")
        return head if first or review_due(engine, cfg, run, head, aside) else None

    for run in engine.store.all():
        first = run.wants_review and not run.reviewed_by  # the one its cell asks for. Any other is for a head a reply run pushed
        pushed: list[str] = []
        again = run.repo in tick_merges and run.pr and run.pr not in left and not (run.over or run.merged_by) and (pushed := reply_pushes(history, run.repo, run.pr)[-1:]) not in ([], [run.review_head])
        if not ((first or again) and engine.reviewable(run)) or run.hold_reason:
            continue
        writers = engine.writers_on(run)
        if any(not w.replying or w.stands != "finished" for w in writers) or second_check.covers(engine, cfg, run):
            continue
        reply = writers[0] if writers else None  # it has ended and still waits
        if reply and again and late_findings.already_said(engine, reply, pushed[0]):
            continue
        if run.pr.rstrip("/") in engine.store.read(MERGING):
            continue
        if no_room(engine, cfg):
            break
        try:
            look = partial(due_head, run, bool(first), reply.key if reply else "")
            if (head := look() if first else merge_reads.settled(engine, run, look)) is None:
                continue
        except STOPS as failed:  # the next tick asks again
            engine.store.event(run, "check_failed", reason=f"reading {run.pr} before its second AI review: {failed}")
            continue
        if engine.store.across_held():
            return
        if reply and not late_findings.send_draft(engine, cfg, run, reply, head, bool(again)):
            continue
        print(f"{run.repo}: starting the second AI review of {run.pr}")
        try:
            begin_independent(engine, cfg, run, head)
        except (Stop, PipelineError, *STOPS) as failed:
            if limited_by(failed):
                print(f"{run.repo}: the second AI review of {run.pr} waits for GitHub's hourly limit")
                continue
            engine.store.event(run, "check_failed", reason=f"The second AI review didn't start: {failed}")
            engine.tools.notify(f"Workshop: the second AI review of {run.key} didn't start", f"{failed} {run.pr}")
    merged_prs = {pr["url"] for pr in engine.store.read(SNAPSHOT).get("prs", {}).get("items", []) if pr["state"] == "merged"}
    for run in engine.store.all():
        if not (run.independent and not run.check_of and run.how == "reviewed" and not run.offered and not run.handed):
            continue
        text, why = engine.reviewer_report(run)
        blocking, found = blocking_ids(text), "\n\n".join(finding_blocks(text).values())  # the notes too
        if why:
            run.handed = True
            engine.save(run)
            why = "Its report changed after the verdict was taken, so no reply starts."
            engine.store.event(run, "check_failed", reason=why)
            engine.tools.notify(f"Workshop: the reply to {run.key} didn't start", f"{why} {run.pr}")
            continue
        if not blocking:
            continue
        if run.pr not in merged_prs and no_room(engine, cfg):
            continue
        try:
            merged = engine.tools.pr_state(run.pr, fresh=True)["state"] == "MERGED"
        except STOPS as failed:  # the next tick asks again
            engine.store.event(run, "check_failed", reason=f"reading {run.pr} before a reply to its second AI review: {failed}")
            continue
        if merged:
            engine.card_late(run, text)
            continue
        if run.pr in merged_prs and no_room(engine, cfg):
            continue
        if engine.store.across_held():
            return
        run.handed = True  # first, so a start that fails isn't tried again every tick
        engine.save(run)
        print(f"{run.repo}: starting a reply on {run.pr} for the second AI review's findings")
        try:
            begin_reply(engine, cfg, run.pr, found)
            engine.store.event(run, "independent_reply", pr=run.pr, findings=blocking)
        except (Stop, PipelineError, *STOPS) as failed:
            if limited_by(failed):
                run = engine.store.load(run.repo, run.key)  # the start can have saved it too
                run.handed = False
                engine.save(run)
                print(f"{run.repo}: the reply on {run.pr} waits for GitHub's hourly limit")
                continue
            engine.store.event(run, "check_failed", reason=f"The reply to the second AI review didn't start: {failed}")
            engine.tools.notify(f"Workshop: the reply to {run.key} didn't start", f"{failed} {run.pr}")

def look_after(engine: Engine, cfg: dict[str, Any]) -> None:
    """Every 5 minutes, with no API calls: reminds you of what's waited, and puts each run's state back in herdr's sidebar, which forgets it on a restart."""
    now = time.time()
    from . import owners  # here, as features load this module
    from .features import asks

    rate = partial(owners.owner_of, owners.Saved(engine, cfg, owners.principal_live(engine.store)))
    standing = Standing.of(engine.store, engine.reviewable, now, cfg.get("done_hours", DONE_HOURS), saved_tick_merges(engine.store, cfg)).take(asks.listing(engine, cfg), rate)
    standing.keep(engine.store)
    for run in engine.store.all():
        engine.show(run, standing.sidebar(run))
    noticed = notice(engine.store, standing, now, engine.tools.notify, work_of(cfg))
    remind(engine.store, standing.waiting(), now, engine.tools.notify, work_of(cfg), noticed)

def hooked(engine: Engine, name: str, hook: str, act: Callable[[], Any]) -> Any:
    """Runs one feature's hook on a tick, so its error costs that feature alone. Logged when the error changes, so once while it lasts."""
    at, why, found = f"{name} {hook}", "", None
    try:
        found = act()
    except Exception as failed:
        why = features.failure(name, hook, failed)
        print(why)
    log_change(engine, at, why, "workshop", name)
    return found

def log_change(engine: Engine, at: str, why: str, repo: str, key: str) -> None:
    """Logs the error of what `at` names under this repo and key, where it isn't the one from the last tick. No error clears it."""
    on_change(engine, at, why, lambda: engine.store.note(repo, key, "check_failed", reason=why))

def on_change(engine: Engine, at: str, why: str, log: Callable[[], None]) -> None:
    """Calls log where `why` isn't what the last tick had for `at`. A blank one clears it and logs nothing."""
    seen = read_state(engine.store, HOOKS)
    if why != seen.get(at, ""):
        if why:
            log()
        engine.store.write(HOOKS, seen | {at: why})

def still_asked(engine: Engine, run: Run, kind: str, found: dict[str, Any]) -> bool:
    """Whether the run is where a `question` or `stop` look was made: you may have answered meanwhile, and been asked the same again."""
    if operator.set_aside(engine, run):  # asked or held since the look
        return False
    if kind == "stop":
        return operator.still(engine, run, found["seen"])
    return operator.question(run) == found["question"] and ("wait_count" not in found or operator.held_count(engine, run, "wait") == found["wait_count"])

def consult_operator(engine: Engine, cfg: dict[str, Any], saved: Sequence[dict[str, Any]] = ()) -> list[tuple[str, str, str, dict[str, Any]]]:
    """The Operator's looks, which change no run, so they run outside the lock. What a saved look covers isn't asked again."""
    found: list[tuple[str, str, str, dict[str, Any]]] = []
    settings = role_settings(cfg, "operator")
    for run in engine.store.all():
        if any(one["kind"] in ("question", "stop") and (one["repo"], one["key"]) == (run.repo, run.key) and still_asked(engine, run, one["kind"], one["found"]) for one in saved):
            continue
        if seen := operator.consult(engine, run, settings):
            found.append((run.repo, run.key, "question", seen))
        elif stop := operator.consult_stopped(engine, run, settings):
            found.append((run.repo, run.key, "stop", stop))
    kinds = {one["kind"] for one in saved}
    if "decisions" not in kinds and (proposed := operator.consult_proposals(engine, settings)):
        found.append(("", "", "decisions", proposed))
    held = {one["key"] for one in saved if one["kind"] == "feature"}
    for name, module in features.having("consult").items():
        if name not in held and (seen := hooked(engine, name, "consult", partial(module.consult, engine, cfg))):
            found.append(("", name, "feature", seen))
    found += [("", "", "reconcile", layer) for layer in reconcile.consult(engine, cfg, [one["found"] for one in saved if one["kind"] == "reconcile"])]
    found += [("", "", "follow-ups", drafted) for drafted in followups.consult(engine, cfg, [one["found"] for one in saved if one["kind"] == "follow-ups"])]
    return found

def ask_operator(engine: Engine, cfg: dict[str, Any], consulted: Iterable[tuple[Any, ...]] | None = None) -> None:
    """Applies what the Operator found, only where the run still asks the same thing. A fifth item marks a look an earlier tick saved, and those used are logged."""
    used = 0
    try:
        for repo, key, kind, found, *earlier in consult_operator(engine, cfg) if consulted is None else consulted:
            operators = kind in ("question", "stop", "decisions", "follow-ups") or (key == "plan_clash" and any(earlier))  # a fresh `plan_clash` look says the Operator is off
            if operators and role_settings(cfg, "operator").get("enabled") is False:
                continue
            if kind in ("question", "stop"):
                if not (run := engine.store.peek(repo, key)) or not still_asked(engine, run, kind, found):
                    continue
            used += any(earlier)
            if kind == "decisions":
                operator.settle_proposals(engine, found)
            elif kind == "feature":
                if module := features.having("settle").get(key):
                    hooked(engine, key, "settle", partial(module.settle, engine, found))
            elif kind == "reconcile":
                reconcile.settle(engine, found)
            elif kind == "follow-ups":
                followups.settle(engine, found)
            elif kind == "question":
                operator.settle(engine, run, found)
            else:
                operator.settle_stopped(engine, run, found)
    finally:
        if used:
            engine.store.note("workshop", "looks", "looks_used", looks=used)

def name_check(engine: Engine, cfg: dict[str, Any]) -> bool:
    """Whether a host doesn't resolve, so a tick would only fail at each read. Logged when the reason changes, so once an outage."""
    missing = engine.tools.unresolved(hosts(cfg))
    reason = dns_failure(missing) if missing else ""
    if reason != engine.store.read(DNS).get("reason", ""):
        engine.store.note("workshop", "dns", "unresolved", reason=reason)
        engine.store.write(DNS, {"reason": reason})
        print(f"{reason}, so this tick did nothing" if reason else "DNS resolves again")
    return bool(missing)

def keep_tick(engine: Engine, failed: Exception | None = None) -> None:
    """Saves how this tick ended, for the `stale_tick` check in features/focus.md. A failed save only prints, so the tick ends as it would."""
    try:
        from .features.hide_tokens import hide  # here, as features load this module

        ended = {"good": engine.clock()} if failed is None else {"failed": engine.clock(), "error": hide(f"{type(failed).__name__}: {failed}").encode(errors="backslashreplace").decode()}
        engine.store.write(TICK_HEALTH, read_state(engine.store, TICK_HEALTH) | ended)
    except (OSError, ImportError, SyntaxError, ToolError) as unsaved:
        print(f"workshop: can't save how the tick ended: {type(unsaved).__name__}: {unsaved}")

@contextmanager
def keeps_health(engine: Engine, cfg: dict[str, Any], root: Path) -> Iterator[list[bool]]:
    """Saves how the tick inside it ended. A tick that adds nothing to the list and raises nothing saves nothing."""
    from .features import install  # here, as features load this module

    commit = install.began(cfg)
    got_through: list[bool] = []
    try:
        yield got_through
    except Exception as failed:
        keep_tick(engine, failed)
        install.ended(engine, root, commit, failed)
        raise
    if got_through:
        keep_tick(engine)
        install.ended(engine, root, commit)

def timed_tick(engine: Engine, cfg: dict[str, Any], root: Path) -> None:
    """Reads that change nothing run outside the lock, so what you ask for meanwhile waits less. The board polls after, even when the workshop is full. Nothing runs while a host doesn't resolve."""
    with ends_on_sigterm(), keeps_health(engine, cfg, root) as got_through:
        # Outside the lock, as a lookup has no timeout of its own.
        if name_check(engine, cfg):
            return
        def last() -> None:
            for name, module in features.having("tick_last").items():
                hooked(engine, name, "tick_last", partial(module.tick_last, engine, cfg, root))

        try:
            read_limits(engine)
            warm_work_items(engine)
            before = Counter(engine.tools.reads)
            failed = warm_watched(engine, cfg)
            batch = Batch(failed, Counter(engine.tools.reads) - before, open_health(engine, cfg)[1])
            consulted = consult_operator(engine, cfg, looks.saved(engine))
            own = looks.save(engine, consulted)  # before any wait for the lock, which can end the tick
            check_chat(engine, cfg, root)
            waited, turns = [], []

            def turn() -> None:
                turns.append(HOLDING[-1])
                if waited:
                    engine.tools.cool()  # what was read before the wait is old, so each PR is read as it is now
                tick(engine, cfg, looks.taken(engine, own), batch)
                workstream_lead.collect(engine)

            try:
                through = locked(root, turn, TICK_WAIT, "tick", lambda _: waited.append(1))
            except pausing.Ended:
                through = False
            for one in turns:
                parts = ", ".join(f"{name} {seconds:.1f}s" for name, seconds in one.parts)
                print(f"Held the lock for {one.held:.1f}s, after a wait of {one.waited:.1f}s for it. Longest hold: {one.longest:.1f}s ({parts}). Pauses: {one.pauses}")
                if one.longest >= LONG_HOLD:
                    engine.store.note("workshop", "lock", "lock_held", seconds=round(one.longest, 1), parts={name: round(seconds, 1) for name, seconds in one.parts})
            if through:
                got_through.append(True)
            else:
                engine.store.note("workshop", "looks", "looks_saved", looks=sum(look["id"] in own for look in looks.saved(engine)))
            poll(cfg, engine.store)
            sync_checkouts(engine, cfg)  # after the poll, as a slow remote holds nothing else up
            score(engine, cfg, root)  # this late, as its model calls delay only the install
        except Exception:
            last()  # an error mustn't block a fix to workshop: features/install.md
            raise
        for name, module in features.having("tick_done").items():  # only a tick that got this far, and before an install
            hooked(engine, name, "tick_done", partial(module.tick_done, engine, cfg))
        last()

def tick(engine: Engine, cfg: dict[str, Any], consulted: Iterable[tuple[Any, ...]] | None = None, batch: Batch | None = None) -> None:
    """Move every run on, then start ready work items while there's room. Polling costs no tokens, except the Operator's look at a new question or stop. Given what the Operator found outside the lock, the chat check ran there too."""
    pause = pausing.safe_points(engine, cfg)
    engine.github_meter().probes = True  # one read a tick: features/github_limit.md
    engine.acts = acts_of(cfg)
    set_room(engine, cfg)
    for path in engine.store.missing():
        print(f"{path} can't be read, so its run is left out. Run `workshop doctor`.")

    def between() -> None:
        pause()
        between_runs(engine, cfg)

    def across(act: Callable[[], None]) -> None:
        """Passes over an act across runs while a run file can't be read: docs/reference/run-files.md."""
        if not engine.store.across_held():
            act()

    launch.part("retry_writes")
    engine.retry_writes()
    pause("advance_all")
    advance_all(engine, between)
    pause("resume_answers")
    resume_answers(engine)
    pause("operator_resume")
    for run in engine.store.all():
        operator.resume(engine, run)
    pause("ask_operator")
    ask_operator(engine, cfg, consulted)
    pause("check_work_items")
    check_work_items(engine, between)
    pause("check_approvals")
    before = Counter(engine.tools.reads)
    across(lambda: check_approvals(engine))
    approvals = Counter(engine.tools.reads) - before
    pause("finish_merges")
    across(lambda: finish_merges(engine, cfg, pause))
    pause("forget_updates")
    across(lambda: forget_updates(engine))
    pause("restack_all")
    across(lambda: restack_all(engine))
    pause("watch_prs")
    across(lambda: watch_prs(engine, cfg, batch, approvals))
    pause("start_reviews")
    across(lambda: start_reviews(engine, cfg))
    pause("check_chat" if consulted is None else "start_ready")
    if consulted is None:
        check_chat(engine, cfg)
        pause("start_ready")
    ended = False
    try:
        across(lambda: start_ready(engine, cfg))
        pause("start_sweeps")
        across(lambda: start_sweeps(engine, cfg))
        pause("wrap_up")
    except pausing.Ended:
        ended = True
        raise
    finally:
        for name, module in ({} if ended else features.having("tick_ended")).items():
            hooked(engine, name, "tick_ended", partial(module.tick_ended, engine, cfg))
    note_herdr(engine, whole=True)  # last, as watch_prs and the rest ask herdr too

def why_unstarted(pipeline: str, failed: Exception) -> str:
    """The error, after the pipeline's name where the fault is the pipeline's and its text doesn't name it or a profile cell."""
    said = str(failed)
    faulty = isinstance(failed, PipelineError) or isinstance(failed.__cause__, PipelineError)  # a missing prompt arrives as a Stop
    named = said.startswith((f"{pipeline}:", f"{pipeline}.", "profiles.", "profiles ")) or f"{pipeline}.toml" in said or said.endswith(f" {pipeline}")
    return f"{pipeline} pipeline: {said}" if faulty and not named else said

def in_turn(engine: Engine, cfg: dict[str, Any], skipped: dict[str, str]) -> tuple[list[tuple[str, Any, list[str]]], Exception | None]:
    """The ready work items in the order they start, in batches by repo: blocking.py. Labels and links are as the last poll saw them, so the order costs no call. Also what stopped a repo being read, to raise once the others have started."""
    found: list[str] = []
    sources, broken = {}, None
    for name, repo in cfg["repos"].items():
        source = sources[name] = make_source(name, repo, cfg.get("jira", {}))
        try:
            keys = engine.in_order(name, source.ready())
        except STOPS as failed:
            broken, skipped[f"{name}/queue"] = broken or (None if limited_by(failed) else failed), str(failed)  # a used-up limit fails no tick
            continue
        # A repo with several sources notes each that failed, and starts from the rest.
        skipped |= {f"{name}/{prefix}": why for prefix, why in failures(source).items()}
        found += [f"{name}/{key}" for key in keys]
    batches = groupby(queue_of(engine, cfg).order(found), key=lambda work_item: work_item.partition("/")[0])
    return [(name, sources[name], [work_item.partition("/")[2] for work_item in batch]) for name, batch in batches], broken

def start_ready(engine: Engine, cfg: dict[str, Any]) -> None:
    """A work item or a repo that can't start says why in skipped.json, and the rest go on."""
    if no_room(engine, cfg):
        return
    skipped: dict[str, str] = queue_held(cfg)
    said, failing = engine.store.read(UNSTARTED), {}
    from .features import rate  # here, as features/rate.py imports this file

    unread = rate.failures(engine.store)
    turns, broken = in_turn(engine, cfg, skipped)
    looked: dict[str, dict[str, str]] = {name: {} for name in cfg["repos"]}  # what's wrong with each pipeline looked at, or nothing
    for name, source, keys in turns:
        repo, checked = cfg["repos"][name], looked[name]
        for key in keys:
            between_runs(engine, cfg)  # a start is slow
            if engine.store.exists(name, key) or being_prepared(engine, name, key):
                continue
            if held := open_prs_held(engine, cfg, name):
                skipped[f"{name}/{key}"] = held  # by work item, which status and the board's Backlog both look up
                continue
            below, work_item = None, f"{name}/{key}"
            settings = for_key(repo, key)
            pipeline = settings.get("pipeline", "delivery")
            try:
                if (reason := source.guard(key)) and not (below := stack_on(engine, repo, name, reason, key)):
                    skipped[work_item] = reason
                    continue
                if pipeline not in checked:  # before "starting" is said, and once, so a bad file is one line however many work items are ready
                    try:
                        work_item_pipeline(name, settings)
                        checked[pipeline] = ""
                    except (PipelineError, OSError) as failed:
                        where = f"nothing from {key.partition(':')[0]}" if "pipeline" in settings and "sources" in repo else "nothing"
                        print(f"{name}: {where} starts here, {failed}")
                        checked[pipeline] = why_unstarted(pipeline, failed)
                if checked[pipeline]:
                    skipped[work_item] = checked[pipeline]
                    continue
                labels = getattr(source, "guarded", {}).get(key)  # spares a held work item a read on every tick
                if labels is None and work_item in unread:  # such as a script's, whose guard reads no labels
                    labels = source.labels(key)
                if labels is not None and needs_labels(settings, key) and (why := prepare_source(cfg, name).unrated(labels)):
                    skipped[work_item] = failing[work_item] = " ".join(filter(None, (f"{key} {why}", unread.get(work_item))))
                    if said.get(work_item) != failing[work_item]:
                        print(f"{name}: {key} didn't start, {failing[work_item]}")
                    continue
                if gone := left_queue(source, key):
                    skipped[work_item] = gone
                    continue
                try:  # here and not around begin, so one work item's floor never stops the rest
                    floor = floor_of(engine, cfg, name, key)
                except BadFloor as bad:
                    skipped[work_item] = str(bad)
                    continue
            except STOPS as failed:
                skipped[work_item] = str(failed)  # its source can't be read, and the others still start
                continue
            left_out: list[dict[str, str]] = []
            if held := overlap_held(engine, cfg, name, key, below, left_out):
                skipped[work_item] = held
                continue
            if work_item not in said:  # one that failed last time is quiet until it starts or its reason changes
                print(f"{name}: starting {key}" + (f" on {below.key}" if below else ""))
            try:
                run = begin(engine, cfg, name, key, below=below, floor=floor)
                if left_out:
                    run.left_out += [one for one in left_out if one not in run.left_out]
                    engine.save(run)
            except (Stop, PipelineError, *STOPS) as failed:  # it stops no other work item, and the next tick tries again
                skipped[work_item] = failing[work_item] = why_unstarted(pipeline, failed)
                if said.get(work_item) != failing[work_item]:
                    print(f"{name}: {key} didn't start, {failing[work_item]}")
                if not engine.store.exists(name, key):
                    continue  # one that failed with its run made can hold a slot
            if work_item not in failing and said.pop(work_item, None):
                print(f"{name}: started {key}")
            if no_room(engine, cfg):
                save_skipped(skipped)
                engine.store.write(UNSTARTED, said | failing)  # those this tick didn't reach keep theirs
                if broken:
                    raise broken
                return
    save_skipped(skipped)
    engine.store.write(UNSTARTED, failing)
    if broken:
        raise broken

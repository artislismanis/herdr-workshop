"""The tick merges a finished run's draft where `without_me` allows it: merge_by_tick.md."""

from functools import partial
from typing import Any

from .. import merge_reads
from ..doctor import Result
from ..engine import STOPS, Engine
from ..engine_base import CANCELLED, CI_MINUTES, DROPPED, TICK_MERGES, TICK_MERGE_HELD, TICK_MERGE_LEFT, MERGED_PRS, MERGING, VERDICTS, ci_state, unfinished
from ..events import ID, NAME, Event, Field
from ..launch import acts_of, repo_of
from ..merging import DEPENDABOT, TICK_MERGE_LOCK, TO_DRAFT, UNREAD, ReadyFault, StackChanged, delivered, give_up, hold_green, hold_stack, in_its_stack, judge, tick_merge_on, leave_for_good, local_hold, look_again, needed_from_base, note_tick_merge, read_layers, save_ahead, sole, tick_merge, unread
from ..shell import Offline, passes
from ..tools import HeadMoved, Shadowed
from ..store import Run
from ..without_me import allowed, pr_cell
from . import merge_together

NEXT = "landing-next.json"  # by PR URL: the one in each repo that waits for the checks on its base alone, for features/merge_soon.md
LOOK = "landing-look.json"  # that a run ended green and no pick has been made since, for features/merge_soon.md

EVENTS = {
    "merged_by_tick": Event("2026-12-23", "The tick merged the PR of a finished run.", {"pr": Field("the PR's URL", mark=ID)}, {"needs_fix": Field("a list of the PRs that now need a conflict fix, where a trial merge found any", "2026-12-26", mark=ID), "tip": Field("`proven` where the tip of the base had passed on its PR and still ran checks, or `waited` where its own checks had passed. Blank where a cut-off merge saved neither", "2026-12-28", mark=NAME)}),
    "merge_ready": Event("2026-12-26", "A merge of the tick found each check it needs passed. `passed` in the first for a head says when they did. See features/merge_soon.md.", {"pr": Field("the PR's URL", mark=ID), "head": Field("the commit to merge"), "draft": Field("whether the PR was still a draft, as leaving draft can start more checks"), "passed": Field("when GitHub says the last of those checks passed, in UTC. Where the tip of the base was proven, the checks of the PR alone count. Blank where it can't say")}),
}


def merge_turn(engine: Engine, cfg: dict[str, Any], layers: list[str], ahead: bool = True) -> bool:
    """Whether this PR, or this whole stack with its top last, takes the repo's turn: a merge of it started, failed or still waits for checks.

    With ahead, it can get its branch ready while the checks on the base still run.
    """
    url, saved = layers[-1], engine.store.read(TICK_MERGES)
    entry = saved.get(url)

    def left(layer: str, why: str, kind: str = "leave") -> bool:
        judge(engine, layers, kind, in_its_stack(layers, layer, why))
        for held in layers:  # each needs a line, and a reason of its own from start_merges stays
            engine.holds.setdefault(held, in_its_stack(layers, layer, why))
        return False

    for layer in layers if not entry else []:  # before any read of GitHub
        kind, why = local_hold(engine, cfg, layer)
        if kind:
            return left(layer, why, kind)
    gone = engine.store.read(TICK_MERGE_LEFT)
    if known := next((layer for layer in layers if layer in gone), ""):  # it holds its stack for good too
        return left(known, gone[known]["why"])
    seen = read_layers(engine, layers)
    if seen[url].state != "OPEN":
        if not (entry and entry.get("sent")):  # finish_merges records that one
            note_tick_merge(engine, url, None)
        return False
    fault = (entry or {}).get("fault")
    if fault is not None and all(at.draft for at in seen.values()):  # timed afresh, unless this look meets it again
        note_tick_merge(engine, url, None)
        entry = None
    marks = {layer: at.ready for layer, at in seen.items() if not at.draft}
    for layer, mark in marks.items():
        if not mark:
            left(layer, unmarked := "it has left draft with no mark from the tick, so it is left to the Principal")
            leave_for_good(engine, layer, unmarked)
            return False
    heads = {layer: at.head for layer, at in seen.items()}
    checks = [check for at in seen.values() for check in at.checks]
    for layer, mark in marks.items():
        if mark != heads[layer]:
            return left(layer, "it was pushed to since the tick marked it ready, so it is left to the Principal")

    def tried() -> None:
        merge_reads.acting(engine)
        for layer, head in heads.items():
            note_tick_merge(engine, layer, head)

    ended = {"run": "", "tick": True, "from": heads[url], "stack": heads}
    now_at = " ".join(heads.values())
    if entry and not entry["head"]:  # it set out
        if unfinished(checks):
            since = entry["since"] if entry.get("on") == now_at else engine.clock()
            if engine.clock() - since < CI_MINUTES * 60:
                note_tick_merge(engine, url, "", on=now_at, since=since)
                judge(engine, layers, "wait", "its checks haven't passed")
                return True
            tried()
            give_up(engine, cfg, url, ended, f"Its checks hadn't finished {CI_MINUTES} minutes after the tick started to wait for them.")
            return False
        note_tick_merge(engine, url, "")  # the next wait is timed afresh
        if marks and ci_state(checks) == "failed":  # marked ready, so nothing else tells
            tried()
            give_up(engine, cfg, url, ended, "Checks failed once it was marked ready.")
            return False
    marked = {layer: noted for layer in layers if (noted := saved.get(layer, {}).get("head"))}
    if marked and marked.items() <= heads.items():  # a layer with no mark opens no new try
        tried()
        notices = engine.store.read(DROPPED)  # none after such as a tick killed in its wait
        told = next((layer for layer in reversed(layers) if layer in notices), "")
        why = f"its last merge failed at this commit: {notices[told]['why']}" if told else "the tick already tried this commit, so it is left to the Principal"
        return left(told or url, why)
    kind, why = hold_stack(engine, cfg, heads, ahead=ahead)
    if kind:
        judge(engine, layers, "wait" if kind == "ahead" else kind, why)
        hold_green(engine, {layer: at.checks for layer, at in seen.items()}, why)
    if kind == "leave" and entry and not entry["head"] and marks:
        tried()
        give_up(engine, cfg, url, ended, f"The tick marked it ready and now leaves it: {why}.")
        return False
    for layer in layers if kind == "leave" else []:
        if known := next((reason for reason in (DEPENDABOT, TO_DRAFT) if why == in_its_stack(layers, layer, reason)), ""):
            leave_for_good(engine, layer, known)
    if kind in ("wait", "held", "leave"):
        return False  # a refusal goes on, so the merge tells it
    needs = needed_from_base(engine, cfg, url, heads[url]) if kind == "ahead" else None
    if kind == "ahead" and not needs:  # first in line, with nothing to do but wait
        engine.next_up[url] = {"from": heads[url], "branch": engine.tools.pr_state(url)["baseRefName"], "since": 0, "level": True}
        return False
    tried()
    try:
        if needs:
            save_ahead(engine, cfg, url, heads[url], *needs)
        else:
            tick_merge(engine, cfg, url, heads)
    except StackChanged as failed:
        give_up(engine, cfg, url, ended, str(failed))
    except STOPS as failed:
        if passes(failed):
            engine.unanswered.add(url)
        look_again(engine, layers)  # first, so a read that fails below leaves it to be tried again
        since = engine.clock() if fault is None else fault
        if isinstance(failed, ReadyFault):
            note_tick_merge(engine, url, "", fault=since)
        now = engine.tools.pr_state(url, fresh=True)
        if isinstance(failed, ReadyFault) and (engine.clock() - since < CI_MINUTES * 60 or not any(engine.tools.pr_state(layer, fresh=True)["isDraft"] for layer in layers)):
            judge(engine, layers, "wait", str(failed))
            hold_green(engine, {layer: at.checks for layer, at in seen.items()}, str(failed))
            return True
        passing = isinstance(failed, (HeadMoved, Offline)) or now["state"] == "MERGED"
        if passing or not isinstance(failed, Shadowed) and hold_stack(engine, cfg, {layer: engine.tools.checks(layer)[0] for layer in layers})[0] in ("wait", "held"):
            note_tick_merge(engine, url, None if now["isDraft"] else "")
        else:
            tried()
            give_up(engine, cfg, url, ended, " ".join(str(failed).split()))
    return True


def doctor(cfg: dict[str, Any]) -> list[Result]:
    if "merge-finished" not in acts_of(cfg) and not any(allowed(cfg, name, "merge") for name in cfg.get("repos", {})):
        return []
    off = " and ".join(sorted({"merge-finished", "merge"} - acts_of(cfg)))
    return [Result("merges by the tick", True, note=f"off, as `[operator] act` leaves out {off}" if off else "on: the tick merges finished drafts where without_me allows")]


def tick_ended(engine: Engine, cfg: dict[str, Any]) -> bool:
    """Writes afresh why this tick holds each PR, so `workshop status` and the board say no old reason.

    False where another process is at work on the tick's merges or a run file can't be read, so none was started here.
    """
    engine.trials.clear()
    if engine.store.across_held():
        return False
    with sole(engine, TICK_MERGE_LOCK) as mine:
        if mine:  # else the process that has it writes these
            engine.store.write(LOOK, {})  # first, so a pick that dies is left to the next tick
            cells = start_merges(engine, cfg) if tick_merge_on(cfg) else {}
            engine.store.write(TICK_MERGE_HELD, engine.holds)
            engine.store.write(VERDICTS, {"at": engine.clock(), "prs": engine.verdicts, "cells": cells})
            unread = {url: entry for url, entry in engine.store.read(NEXT).items() if url in engine.unanswered and url not in engine.store.read(MERGING)}
            engine.store.write(NEXT, unread | engine.next_up)
    engine.holds, engine.verdicts, engine.next_up, engine.looks = {}, {}, {}, {}
    return mine


def rate(engine: Engine, cfg: dict[str, Any], name: str, run: Run, last: dict[str, str]) -> dict[str, str]:
    """The cell of the run's PR by its URL, from the labels as they are now. Where they can't be read, the one saved last."""
    try:
        return {run.pr: merge_reads.rated(engine, lambda: pr_cell(engine, cfg, name, run.pr)[1])}
    except STOPS as failed:
        engine.store.event(run, "check_failed", reason=f"rating {run.pr}: {failed}")
        return {run.pr: last[run.pr]} if run.pr in last else {}


def start_merges(engine: Engine, cfg: dict[str, Any]) -> dict[str, str]:
    """At most one new merge or trial in each repo, and the cell of each finished PR there. Past the labels, GitHub is read only for runs that pass on local state."""
    engine.tools.cool()
    found, cells = engine.store.read(VERDICTS), {}
    before = found.get("prs", {})

    for name in cfg["repos"]:
        if not allowed(cfg, name, "merge"):
            continue
        merge_together.turn(engine, cfg, name)  # before the files are read, as it can merge PRs
        tried, cancelled, saved, left = engine.store.read(TICK_MERGES), engine.store.read(CANCELLED), engine.store.all(), engine.store.read(TICK_MERGE_LEFT)
        first = merge_together.first_in_line(engine, name)
        merges ={url: entry for url, entry in engine.store.read(MERGING).items() if repo_of(cfg, url)[0] == name}
        waiting = {layer for url, entry in merges.items() for layer in entry.get("stack", [url])}
        taken = bool(first) or any(not entry.get("aside") for entry in merges.values())
        runs = [r for r in saved if r.repo == name and r.pr and delivered(saved, name, r.pr) == r]
        rated = found.get("cells", {})
        for run in runs:  # held ones too, as a hold stops the merge rule before it reads labels
            cells |= {run.pr: rated[run.pr]} if run.pr in left and run.pr in rated else rate(engine, cfg, name, run, rated)
        for run in [r for r in runs if r.below or r.merge_after or r.pr in cancelled]:  # said from local state, so it costs no call
            engine.holds[run.pr] = cancelled.get(run.pr) or (f"it sits on {run.below}" if run.below else f"it merges only after: {run.merge_after}")
            judge(engine, [run.pr], "held", engine.holds[run.pr])
            runs.remove(run)
        for run in [r for r in runs if r.pr in left]:  # nor does one left for good
            runs.remove(run)
            if run.pr not in waiting and not run.merged_by:
                judge(engine, [run.pr], "leave", left[run.pr]["why"])
                if left[run.pr]["held"]:
                    engine.holds.setdefault(run.pr, left[run.pr]["held"])
        for run in list(runs):
            if (why := merge_together.first_in_line(engine, name, run.pr)) != first:  # it is in the trial, or went in with the last one
                runs.remove(run)
                engine.holds[run.pr] = why
                judge(engine, [run.pr], "wait", why)
        together = merge_together.is_on(cfg, name) and not first
        apart = merge_together.apart(engine, name) if together else set()
        runs.sort(key=lambda r: (r.pr not in apart, r.pr not in tried))  # one already set out on goes first
        merged, passed_over = False, []
        while runs and not taken or together:
            if together and (taken or not runs or runs[0].pr not in apart):  # once, in place of the first single merge
                together, first = False, merge_together.start(engine, cfg, name)
                taken = taken or bool(first)
                continue
            run = runs.pop(0)
            if run.pr in waiting:
                continue
            if merged and before.get(run.pr, {}).get("kind") in ("leave", "refuse"):
                passed_over.append(run)  # left to a person, so not in line
                continue
            try:
                if ("open_stack", run.pr) not in engine.looks:  # a review that is due reads it first
                    engine.looks["open_stack", run.pr] = engine.tools.open_stack(run.pr)
                stack = engine.looks["open_stack", run.pr]
                layers = stack or [run.pr]
                runs = [r for r in runs if r.pr not in layers]  # a stack is looked at once
                ahead = not any(repo_of(cfg, url)[0] == name for url in engine.next_up)  # none goes past the one first in line
                look = partial(merge_turn, engine, cfg, layers, ahead)
                if look() if stack else merge_reads.settled(engine, run, look):
                    if layers[-1] not in engine.store.read(MERGED_PRS):
                        break
                    engine.looks.clear()  # the base has moved
                    merged = True  # it went in at once, so the next in line can get its branch ready
            except STOPS as failed:  # one PR that can't be read holds up no other
                engine.store.event(run, "check_failed", reason=f"landing {run.pr}: {failed}")
                judge(engine, [run.pr], *unread(engine, run.pr, failed))
        for run in passed_over + runs:  # those the tick didn't get to
            if run.pr not in waiting:
                engine.holds[run.pr] = merge_together.first_in_line(engine, name, run.pr) or first or "another merge in this repo goes first"
                last = before.get(run.pr, {})  # a PR left to you or a failed read stands: features/merge_by_tick.md
                kept = last.get("kind") in ("leave", "refuse") or last.get("why", "").startswith(UNREAD)
                judge(engine, [run.pr], *((last["kind"], last["why"]) if kept else ("wait", engine.holds[run.pr])))
    return cells

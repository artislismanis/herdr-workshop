"""Workshop brings the base into a build run before a push that CI tests, so its merge needs no update: early_update.md."""

from functools import cache
from pathlib import Path

from .. import findings as ledger
from ..engine import STOPS, Engine
from ..engine_base import UPDATES
from ..events import ID, NAME, Event, Field
from ..shell import Limited, ToolError
from ..store import Run
from ..tools import NO_RULES, Conflict, carried, clean_merge, commit_parents, merge_state, strict_rules

EVENTS = {
    "updated_early": Event("2026-12-30", "Workshop merged the base into a run's branch before a push that CI tests, so the merge of its PR needs no update for it.", {"step": Field("`open-pr` or `ci`", mark=NAME), "base": Field("the base's commit merged in", mark=ID), "head": Field("the merge commit", mark=ID)}),
}


def before_push(engine: Engine, run: Run, work: Path, at: str) -> None:
    """Merges the newest base into the branch about to be pushed, where the base asks for an up-to-date one. `at` is `open-pr` or `ci`."""
    settle(engine, run, work, at)  # first, as a dead tick can have left one
    try:
        if run.pr and not engine.tools.unpushed(work, run.branch) or not wanted(engine, run, work, at):
            return
        tip = engine.tools.tip(work, run.base)
    except Limited:
        raise
    except STOPS as failed:
        engine.store.event(run, "check_failed", reason=f"bringing {run.base} in before the push: {failed}")
        return
    if engine.tools.contains(work, tip):
        return
    engine._stop_look_alikes(run)
    engine._stop_off_branch(run, work)
    try:
        merge(engine, run, work, tip, at)
    except Conflict as failed:
        engine.store.event(run, "check_failed", reason=f"merging {run.base} before the push: {failed}")


def wanted(engine: Engine, run: Run, work: Path, at: str) -> bool:
    """Whether a merge of the base at this step is workshop's own update. Any other merge goes unrecorded, so the reviews read it."""
    if run.on_a_pr or run.preparing or run.sweeping or run.analysing or run.hold_reason or run.on_hold or at == "ci" and run.base_tip:
        return False
    if run.pr and theirs(engine, run, run.pr) or not _asked(run, work) or engine._stacked(run):
        return False
    return bool(run.pr) or not theirs(engine, run, engine.tools.find_pr(work, run.branch))


def theirs(engine: Engine, run: Run, pr: str) -> bool:
    """Whether a person opened this PR. The log has each PR that `open-pr` was done with, so one found and not in it was there first."""
    return bool(pr) and (pr == run.their_pr or pr != run.pr and not any(e["type"] == "step" and e.get("pr") == pr for e in engine.store.events(run)))


def _asked(run: Run, work: Path) -> bool:
    """Whether GitHub says outright that the base asks for an up-to-date branch. `Tools.strict()` also guesses, which here would merge a base nobody asked for."""
    try:
        return strict_rules(work, run.base) or bool(run.pr) and merge_state(run.pr) == "BEHIND"
    except ToolError as failed:
        if NO_RULES not in str(failed):
            raise
        return False


def merge(engine: Engine, run: Run, work: Path, tip: str, at: str) -> None:
    """Merges a fetched commit of the base as workshop's own update. Noted before, so a tick killed after it still knows the merge."""
    run.base_merges.append([engine.tools.head(work), tip, ""])
    engine.save(run)
    try:
        engine.tools.merge_in(work, tip)
    except Conflict:
        run.base_merges.pop()
        engine.save(run)
        raise
    settle(engine, run, work, at)


def settle(engine: Engine, run: Run, work: Path, at: str) -> None:
    """Puts a merge noted on the run on record: its event, and its line in `updates.json` once there's a PR. Safe to run twice."""
    if run.base_merges and not run.base_merges[-1][2]:
        before, tip, _ = run.base_merges[-1]
        head = engine.tools.head(work)
        if head == before or commit_parents(work, head) != [before, tip] or not clean_merge(work, before, tip, head):
            run.base_merges.pop()  # no merge, or one that holds more than the two sides, which a review has to read
        else:
            _carry(engine, run, work, before, tip)
            run.base_merges[-1][2] = head
            if not any(e["type"] == "updated_early" and e["head"] == head for e in engine.store.events(run)):
                engine.store.event(run, "updated_early", step=at, base=tip, head=head)
        engine.save(run)
    if not run.pr:
        return
    made = engine.store.read(UPDATES)
    had = made.get(run.pr, [])
    if new := [[before, tip] for before, tip, head in run.base_merges if head and [before, tip] not in had]:
        engine.store.write(UPDATES, made | {run.pr: [*had, *new]})


def _carry(engine: Engine, run: Run, work: Path, before: str, tip: str) -> None:
    """Puts the base into each tree a review saw, so a later diff from one holds no line of the base. A tree has no parents, so git can't."""
    fork = engine.tools.fork_point(work, run.base, before)

    @cache
    def brought(tree: str) -> str:
        if not tree:
            return tree
        try:
            return carried(work, tree, fork, tip)
        except ToolError as failed:  # the next review then reads the base's lines too, which costs time and no safety
            engine.store.event(run, "check_failed", reason=f"bringing {run.base} into what a review saw: {failed}")
            return tree

    run.reviewed = brought(run.reviewed)
    run.seen_by = {step: brought(tree) for step, tree in run.seen_by.items()}
    run.reads = {step: [brought(tree), verdict] for step, (tree, verdict) in run.reads.items()}
    run.passed = {step: [brought(tree), head] for step, (tree, head) in run.passed.items()}
    path = engine.store.record(run, ledger.FILE)
    if known := ledger.load(path):
        for entry in known.values():
            entry["tree"] = brought(entry["tree"])
        ledger.save(path, known)

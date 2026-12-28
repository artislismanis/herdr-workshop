"""A `ci` step whose failed tests all fail on the base too waits for the base: red_base.md."""

import hashlib
import re
from itertools import chain, pairwise, takewhile
from pathlib import Path
from typing import Any

from ..engine import STOPS, Engine, Stop
from ..engine_base import FAILED_CHECKS, MOVED, PASSED_CHECKS, ci_state, unfinished
from ..events import REASON, Event, Field
from ..shell import Limited, Offline, ToolError, Unread
from ..store import Run
from ..tools import BASE_RED, RUN_ID, Conflict, owner_repo

LOOK_BACK = 10  # commits of the base, to find one whose checks have all ended
EVENTS = {
    "base_wait": Event("2026-12-28", "The `ci` step found that each failed test fails on the base too, so the run waits for the base to be green.", {"reason": REASON, "tests": Field("the failed tests, by full name, empty where no failed job names one")}),
}

TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z ?")
COLOUR = re.compile(r"\x1b\[[0-9;]*m")
FILE = r"(?:(?!::)[^\s\[])+::"  # stops at the first `::`, so a hostile line can't make it slow
PYTEST_FAILED = re.compile(rf"(?:FAILED|(?>SUBFAILED[\[(].*?[\])](?= {FILE}))) ({FILE}[^\s\[]+(?:\[.*?\])?)(?: - .*)?")
PYTEST_TOTAL = re.compile(r"(?:=+ )?(\d+ [a-z]+(?: [a-z]+)?(?:, \d+ [a-z]+(?: [a-z]+)?)*) in [\d.]+s(?: \([^)]*\))?(?: =+)?")
BATS_PLAN = re.compile(r"1\.\.(\d+)")
BATS_ROW = re.compile(r"(not )?ok \d+ (.*)")
BATS_FILE = re.compile(r"# [ (](?:from function [^ ]+ )?in test file (.+?), line \d+\)")
UNKNOWN = "UNKNOWN STEP"  # the step `gh` gives each line of a whole job log, where it can't tell the steps apart


def failed_tests(lines: list[str]) -> list[str]:
    """The tests that pytest and bats say failed. Raises where the names don't add up to the count in the log."""
    named, counted, bats, rows, planned = [], 0, [], 0, 0
    for at, line in enumerate(lines):
        if line.startswith(("FAILED ", "SUBFAILED")):
            if not (found := PYTEST_FAILED.fullmatch(line)):
                raise ToolError(f"a failed test with no name to read: {line[:200]}")
            named.append(found[1])
        elif total := PYTEST_TOTAL.fullmatch(line):
            counts = {word: int(number) for number, word in (one.split(" ", 1) for one in total[1].split(", "))}
            if counts.keys() & {"error", "errors"}:
                raise ToolError("pytest counts errors, which name no failed test")
            counted += counts.get("failed", 0)
        elif plan := BATS_PLAN.fullmatch(line):
            planned += int(plan[1])
        elif row := BATS_ROW.fullmatch(line):
            rows += 1
            if row[1]:
                notes = takewhile(lambda note: note.startswith("#"), (lines[below] for below in range(at + 1, len(lines))))
                if not (file := next((found[1] for note in notes if (found := BATS_FILE.match(note))), "")):
                    raise ToolError(f"a failed bats test with no file to read: {line[:200]}")
                bats.append(f"{file}: {row[2]}")
    if len(named) != counted or rows != planned:
        raise ToolError("the names of the failed tests don't add up to the count in the log")
    return named + bats


def _failed_parts(lines: list[str]) -> list[list[str]]:
    """The failed steps in the whole log of a job, each from its `Run` line to its last error, as `gh` cuts them."""
    starts = [at for at, line in enumerate(lines) if line.startswith("##[group]Run ")]
    parts = []
    for start, end in pairwise([*starts, len(lines)]):
        if errors := [at for at in range(start, end) if lines[at].startswith("##[error]")]:
            parts.append(lines[start : errors[-1] + 1])
    return parts


def failed_steps(log: str) -> list[list[Any]]:
    """Each failed step of a job: its name, its failed tests and a mark of its words, with the times left out."""
    steps: dict[str, list[str]] = {}
    for line in log.splitlines():
        _, step, said = line.split("\t", 2)
        steps.setdefault(step, []).append(COLOUR.sub("", TIME.sub("", said.removeprefix("\ufeff"))))
    parts = [(step, part) for step, lines in steps.items() for part in (_failed_parts(lines) if step == UNKNOWN else [lines])]
    if not parts:
        raise ToolError("the log of a failed job has no failed step in it")
    return [[step, failed_tests(part), hashlib.sha256("\n".join(part).encode()).hexdigest()] for step, part in parts]


def green(checks: list[dict[str, str]], required: list[str]) -> bool:
    """Whether the checks the base requires have passed, or every check where it requires none."""
    if not checks or not set(required) <= {c["name"] for c in checks}:
        return False
    return ci_state(checks) == "passed" or bool(required) and all(c["state"] in ("SUCCESS", "NEUTRAL") for c in checks if c["name"] in required)


def _ended(checks: list[dict[str, str]], required: list[str]) -> bool:
    """Whether a commit of the base can say what fails there. A cancelled check says nothing."""
    return bool(checks) and set(required) <= {c["name"] for c in checks} and all(c["state"] in (*PASSED_CHECKS, *BASE_RED) for c in checks)


def _run_of(check: dict[str, str]) -> str:
    found = RUN_ID.search(check["link"])
    return found[1] if found else check["link"]


def _decides(engine: Engine, run: Run, tip: str, newest: list[dict[str, str]], required: list[str]) -> list[dict[str, str]]:
    """The checks of the last commit of the base whose checks have all ended."""
    older = engine.tools.first_parents(Path(run.worktree), tip, LOOK_BACK)[1:]
    for checks in chain([newest], (engine.tools.commit_checks(owner_repo(run.pr), sha) for sha in older)):
        if _ended(checks, required):
            return checks
    raise ToolError(f"no recent commit of {run.base} has all its checks ended")


def _steps(engine: Engine, run: Run, checks: list[dict[str, str]]) -> list[tuple[Any, ...]]:
    """Each failed step of these checks, after the name of its job. The run keeps what a log said, so each is read once."""
    read = run.red_base.setdefault("read", {})
    for link in [c["link"] for c in checks if c["link"] not in read]:
        log = engine.tools.failed_log(run.pr, link)
        try:
            read[link] = failed_steps(log)
        except (ToolError, ValueError) as failed:
            raise Unread(str(failed)) from failed
    return [(c["name"], *one) for c in checks for one in read[c["link"]]]


def _all_fail_there(ours: list[tuple[Any, ...]], base: list[tuple[Any, ...]]) -> bool:
    tests = {test for _, _, failed, _ in base for test in failed}
    words = {(job, name, mark) for job, step, failed, mark in base if not failed for name in (step, "")}

    def there(job: str, step: str, mark: str) -> bool:
        return any((job, name, mark) in words for name in ([""] if step == UNKNOWN else [step, UNKNOWN]))

    return all(set(failed) <= tests if failed else there(job, step, mark) for job, step, failed, mark in ours)


def holds(engine: Engine, run: Run, step: dict[str, Any], head: str, checks: list[dict[str, str]], required: set[str], deadline: float) -> bool:
    """Whether `ci` stays where it is, as its red can be the base's. False sends the run back."""
    if run.on_a_pr or run.below or "goto" not in step.get("then", {}).get("FAILED", {}):
        return False
    try:
        if _judge(engine, run, head, checks, sorted(required), deadline):
            return True
    except Offline:
        raise
    except STOPS as failed:
        engine.store.event(run, "check_failed", reason=f"whether {run.base} fails the same tests: {failed}")
    run.red_base = {}
    return False


def _judge(engine: Engine, run: Run, head: str, checks: list[dict[str, str]], required: list[str], deadline: float) -> bool:
    """Starts the wait, or leaves the step to look again while checks still run."""
    red = [c for c in checks if c["state"] in FAILED_CHECKS]
    if not red:
        return False
    tip = engine.tools.tip(Path(run.worktree), run.base)
    newest = engine.tools.commit_checks(owner_repo(run.pr), tip)
    if green(newest, required):
        return False
    base_red = [c for c in _decides(engine, run, tip, newest, required) if c["state"] in BASE_RED]
    if not base_red:
        return False
    going = {_run_of(c) for c in checks if unfinished([c])}  # GitHub gives a log once its run has ended
    ours = _steps(engine, run, [c for c in red if _run_of(c) not in going])
    if ours and not _all_fail_there(ours, _steps(engine, run, base_red)):
        return False
    if unfinished(checks):
        return engine.clock() <= deadline
    failed = sorted({test for _, _, found, _ in ours for test in found})
    first, *rest = failed or sorted({job for job, *_ in ours})
    said = f"Waits for {run.base} to be green. It fails there too: {first}{f', and {len(rest)} more' if rest else ''}."
    run.red_base |= {"head": head, "required": required, "said": said, "red": [{"name": c["name"], "link": c["link"]} for c in red]}
    run.held_since = engine.clock()
    run.hold_back(said, "base")
    engine.store.event(run, "base_wait", reason=said, tests=failed)
    return True


def _still_fails(engine: Engine, run: Run, tip: str, newest: list[dict[str, str]]) -> bool:
    """Whether a base that isn't green still fails each test the run waits on."""
    red, required = run.red_base["red"], run.red_base["required"]
    theirs = _decides(engine, run, tip, newest, required)
    base_red = [c for c in theirs if c["state"] in BASE_RED]
    if green(theirs, required) or not base_red:  # an older commit is green, so the newest one decides once it ends
        return True
    still = _all_fail_there(_steps(engine, run, red), _steps(engine, run, base_red))
    run.red_base["read"] = {c["link"]: run.red_base["read"][c["link"]] for c in red + base_red}
    return still


def wait(engine: Engine, run: Run) -> bool:
    """One look at the base. False ends the wait with the base still red, for `ci` to judge the run afresh."""
    work = Path(run.worktree)
    run.hold_back(run.red_base["said"], "base")  # a wait for GitHub's limit clears it
    try:
        tip = engine.tools.tip(work, run.base)
        newest = engine.tools.commit_checks(owner_repo(run.pr), tip)
        health = engine.tools.health(run.pr, fresh=True) if green(newest, run.red_base["required"]) else None
        still = health is not None or _still_fails(engine, run, tip, newest)
    except Limited:
        raise
    except Unread:
        still = False  # `holds` reads that log again, and its event says why
    except STOPS as failed:
        if (reason := f"reading {run.base} or the PR: {failed}") != run.red_base.get("failed"):
            run.red_base["failed"] = reason
            engine.store.event(run, "check_failed", reason=reason)
        return True
    if not still:
        read = run.red_base["read"]
        run.end_base_wait()
        run.red_base = {"read": read}
    elif health:
        _go_on(engine, run, work, tip, health)
    return still


def _go_on(engine: Engine, run: Run, work: Path, tip: str, health: dict[str, Any]) -> None:
    """The base is green. Its newest commit is merged in, for `ci` to push."""
    waited = run.red_base["head"]
    if health["state"] != "OPEN":
        raise Stop(f"The PR is {health['state'].lower()}, so workshop won't push to it.", "changed")
    head = health["head"]
    if head not in (waited, engine.tools.head(work)):
        if not engine._workshops_update(run, head, lambda sha: sha == waited):
            raise Stop(f"The PR's head is {head[:7]}, not the fix workshop pushed, so {MOVED}. Look before going on.", "changed")
        engine._move_to(run, work, head)
        run.end_base_wait()
        return
    if health["mergeable"] == "CONFLICTING" and engine._clashes(run, work, engine.clock()):
        return
    # Commits to push are a merge a dead tick left behind, and a head past `waited` is one it had pushed.
    if head == waited and not engine.tools.merging(work) and not engine.tools.unpushed(work, run.branch):
        if engine.tools.contains(work, tip):
            _rerun(engine, run, work, health["checks"])
            run.end_base_wait()
            return
        try:
            engine.tools.merge_in(work, tip)
        except Conflict:
            engine._clashes(run, work, engine.clock())
            return
    run.end_base_wait()
    run.phase = ""  # the start of `ci` pushes it, or waits for your go


def _rerun(engine: Engine, run: Run, work: Path, checks: list[dict[str, str]]) -> None:
    """The base turned green with no new commit, so there's nothing to merge."""
    if not unfinished(checks) and (links := [c["link"] for c in checks if c["state"] in FAILED_CHECKS]):
        try:
            engine.tools.rerun_checks(work, links)
        except Limited:
            raise
        except STOPS as failed:
            raise Stop(f"The failed checks couldn't be rerun: {failed}", "broken") from failed
    run.started_at, run.watch_until = engine.clock(), 0.0

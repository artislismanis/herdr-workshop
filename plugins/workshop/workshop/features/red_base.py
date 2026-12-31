"""A `ci` step whose failed tests all fail on the base too waits for the base: red_base.md."""

import re
from collections.abc import Iterator
from itertools import chain, takewhile, tee
from pathlib import Path
from typing import Any

from ..engine import STOPS, Engine, Stop
from ..engine_base import FAILED_CHECKS, MOVED, ci_state, unfinished
from ..events import REASON, Event, Field
from ..shell import Limited, Offline, ToolError, Unread
from ..store import Run
from ..tools import BASE_RED, RUN_ID, Conflict, owner_repo
from . import early_update

LOOK_BACK = 10  # commits of the base, to find one whose checks have all ended
EVENTS = {
    "base_wait": Event("2026-12-28", "The `ci` step found that each failed test fails on the base too, so the run waits for the base to be green.", {"reason": REASON, "tests": Field("the failed tests, by full name")}),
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


def failed_steps(log: str) -> list[list[Any]]:
    """Each failed step of a job: its name and its failed tests."""
    steps: dict[str, list[str]] = {}
    for line in log.splitlines():
        _, step, said = line.split("\t", 2)
        steps.setdefault(step, []).append(COLOUR.sub("", TIME.sub("", said.removeprefix("\ufeff"))))
    read = [[step, failed_tests(lines)] for step, lines in steps.items()]
    if not read or any(not tests and not any(line.startswith("##[error]") for line in steps[step]) for step, tests in read):
        raise ToolError("the log of a failed job ends before its error")
    return read


def green(checks: list[dict[str, str]], required: list[str]) -> bool:
    """Whether the checks the base requires have passed, or every check where it requires none."""
    if not checks or not set(required) <= {c["name"] for c in checks}:
        return False
    return ci_state(checks) == "passed" or bool(required) and all(c["state"] in ("SUCCESS", "NEUTRAL") for c in checks if c["name"] in required)


def _ended(checks: list[dict[str, str]], required: list[str]) -> bool:
    """Whether a commit of the base can say what fails there. A cancelled check has ended too, with no failed test."""
    return set(required) <= {c["name"] for c in checks} and not unfinished(checks)


def _run_of(check: dict[str, str]) -> str:
    found = RUN_ID.search(check["link"])
    return found[1] if found else check["link"]


def _logged(checks: list[dict[str, str]]) -> list[dict[str, str]]:
    """The checks whose run has ended, as GitHub gives a log only then."""
    going = {_run_of(c) for c in checks if unfinished([c])}
    return [c for c in checks if _run_of(c) not in going]


def _reported(engine: Engine, run: Run, tip: str) -> Iterator[list[dict[str, str]]]:
    """The checks of the last commits of the base, the newest first. A commit with none is left out, as it can stay that way."""
    repo, work = owner_repo(run.pr), Path(run.worktree)
    if newest := engine.tools.commit_checks(repo, tip):
        yield newest
    for sha in engine.tools.first_parents(work, tip, LOOK_BACK)[1:]:
        if checks := engine.tools.commit_checks(repo, sha):
            yield checks


def _on_base(required: list[str], commits: Iterator[list[dict[str, str]]]) -> list[str]:
    """The required checks that the base can have. One that none of its last commits has runs only on PRs."""
    missing = set(required)
    while missing and (checks := next(commits, None)):
        missing -= {c["name"] for c in checks}
    return [name for name in required if name not in missing]


def _decides(run: Run, newest: list[dict[str, str]], older: Iterator[list[dict[str, str]]], required: list[str]) -> list[dict[str, str]]:
    """The checks of the last commit of the base whose checks have all ended. None is no fault while the newest still runs."""
    for checks in chain([newest] if newest else [], older):
        if _ended(checks, required):
            return checks
    if unfinished(newest):
        return []
    raise Unread(f"no recent commit of {run.base} has all its checks ended")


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
    """Each test by its full name. A step that names no test needs the same job red at the same step, where `gh` could tell the steps apart."""
    tests = {test for *_, failed in base for test in failed}
    nameless = {(job, step) for job, step, failed in base if not failed}
    jobs = {job for job, _ in nameless}

    def there(job: str, step: str) -> bool:
        return (job, step) in nameless or (job, UNKNOWN) in nameless or step == UNKNOWN and job in jobs

    return all(set(failed) <= tests if failed else there(job, step) for job, step, failed in ours)


def asks(engine: Engine, run: Run, ci: dict[str, Any], checks: list[dict[str, str]], required: set[str], late: bool) -> str:
    """Whether the base fails the same way as these checks of the PR: `yes`, `no`, or `later` while checks that can settle it still run. `yes` needs a failed test with a name. It starts no wait."""
    answer = "no"
    if not run.on_a_pr and not run.below and "goto" in ci.get("then", {}).get("FAILED", {}):
        try:
            answer = _compare(engine, run, checks, sorted(required), late)
        except Offline:
            raise
        except STOPS as failed:
            engine.store.event(run, "check_failed", reason=f"whether {run.base} fails the same tests: {failed}")
    if answer == "no":
        run.red_base = {}
    return answer


def _compare(engine: Engine, run: Run, checks: list[dict[str, str]], required: list[str], late: bool) -> str:
    if ci_state(checks) != "failed":  # only a check that GitHub skipped is at fault
        return "no"
    tip = engine.tools.tip(Path(run.worktree), run.base)
    older, seen = tee(_reported(engine, run, tip))
    newest = next(older, [])
    required = run.red_base["required"] = _on_base(required, seen)
    if green(newest, required):
        return "no"
    ours = _steps(engine, run, [c for c in _logged(checks) if c["state"] in FAILED_CHECKS])
    if not unfinished(checks) and not any(failed for *_, failed in ours):
        return "no"

    def fails(base: list[dict[str, str]]) -> bool:
        theirs = [c for c in _logged(base) if c["state"] in BASE_RED]
        return bool(theirs) and (not ours or _all_fail_there(ours, _steps(engine, run, theirs)))

    going = unfinished(newest)
    if not fails(_decides(run, newest, older, required)) and not (going and fails(newest)):
        return "later" if going and not late else "no"
    if unfinished(checks):
        return "no" if late else "later"
    return "yes"


def holds(engine: Engine, run: Run, step: dict[str, Any], head: str, checks: list[dict[str, str]], required: set[str], late: bool) -> bool:
    """Whether `ci` stays where it is, as its red can be the base's. Starts the wait once that is sure. False sends the run back."""
    answer = asks(engine, run, step, checks, required, late)
    if answer == "yes":
        _start(engine, run, head, [c for c in checks if c["state"] in FAILED_CHECKS])
    return answer != "no"


def _start(engine: Engine, run: Run, head: str, red: list[dict[str, str]]) -> None:
    failed = sorted({test for *_, found in _steps(engine, run, red) for test in found})
    first, *rest = failed
    said = f"Waits for {run.base} to be green. It fails there too: {first}{f', and {len(rest)} more' if rest else ''}."
    run.red_base |= {"head": head, "said": said, "red": [{"name": c["name"], "link": c["link"]} for c in red]}
    run.held_since = engine.clock()
    run.hold_back(said, "base")
    engine.store.event(run, "base_wait", reason=said, tests=failed)


def _look(engine: Engine, run: Run, tip: str) -> str:
    """What the base says to a run that waits: `green`, `red` while it fails the same tests or its newest commit still runs, or `over` where it passes one of them."""
    red, required = run.red_base["red"], run.red_base["required"]
    older = _reported(engine, run, tip)
    newest = next(older, [])
    if green(newest, required):
        return "green"
    if unfinished(newest):
        return "red"
    theirs = _decides(run, newest, older, required)
    if green(theirs, required):
        return "green"
    base_red = [c for c in theirs if c["state"] in BASE_RED]
    still = _all_fail_there(_steps(engine, run, red), _steps(engine, run, base_red))
    run.red_base["read"] = {c["link"]: run.red_base["read"][c["link"]] for c in red + base_red}
    return "red" if still else "over"


def wait(engine: Engine, run: Run) -> bool:
    """One look at the base. False ends the wait with the base still red, for `ci` to judge the run afresh."""
    work = Path(run.worktree)
    run.hold_back(run.red_base["said"], "base")  # a wait for GitHub's limit clears it
    try:
        tip = engine.tools.tip(work, run.base)
        said = _look(engine, run, tip)
        health = engine.tools.health(run.pr, fresh=True) if said == "green" else None
    except Limited:
        raise
    except Unread:
        said, health = "over", None  # `holds` asks again, and its event says why
    except STOPS as failed:
        if (reason := f"reading {run.base} or the PR: {failed}") != run.red_base.get("failed"):
            run.red_base["failed"] = reason
            engine.store.event(run, "check_failed", reason=reason)
        return True
    if said == "over":
        read = run.red_base["read"]
        run.end_base_wait()
        run.red_base = {"read": read}
    elif health:
        _go_on(engine, run, work, tip, health)
    return said != "over"


def _go_on(engine: Engine, run: Run, work: Path, tip: str, health: dict[str, Any]) -> None:
    """The base is green. Its newest commit is merged in, for `ci` to push."""
    waited = run.red_base["head"]
    if health["state"] != "OPEN":
        raise Stop(f"The PR is {health['state'].lower()}, so workshop won't push to it.", "changed", word="pr-not-open")
    head = health["head"]
    if head not in (waited, engine.tools.head(work)):
        if not engine._workshops_update(run, head, lambda sha: sha == waited):
            raise Stop(f"The PR's head is {head[:7]}, not the fix workshop pushed, so {MOVED}. Look before going on.", "changed", word="someone-pushed")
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
            _take_in(engine, run, work, tip)
        except Conflict:
            engine._clashes(run, work, engine.clock())
            return
    run.end_base_wait()
    run.phase = ""  # the start of `ci` pushes it, or waits for your go


def _take_in(engine: Engine, run: Run, work: Path, tip: str) -> None:
    """Merges the green base in, as workshop's own update only where a push would get one. The reviews read any other merge again."""
    early_update.settle(engine, run, work, "ci")  # a note of a merge that a dead tick never made would put this one on record
    try:
        own = early_update.wanted(engine, run, work, "ci")
    except Limited:
        raise
    except STOPS as failed:
        own = False
        engine.store.event(run, "check_failed", reason=f"reading whether {run.base} asks for an up-to-date branch: {failed}")
    if own:
        early_update.merge(engine, run, work, tip, "ci")
    else:
        engine.tools.merge_in(work, tip)


def _rerun(engine: Engine, run: Run, work: Path, checks: list[dict[str, str]]) -> None:
    """The base turned green with no new commit, so there's nothing to merge. `ci` judges a check that isn't rerun."""
    if not unfinished(checks) and (links := [c["link"] for c in checks if c["state"] in FAILED_CHECKS and engine._own_run(run, engine.tools.head(work), c["link"], again=True)]):
        try:
            engine.tools.rerun_checks(work, links)
        except Limited:
            raise
        except STOPS as failed:
            raise Stop(f"The failed checks couldn't be rerun: {failed}", "broken", word="rerun-failed") from failed
    run.started_at, run.watch_until = engine.clock(), 0.0

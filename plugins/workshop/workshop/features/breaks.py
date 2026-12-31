"""Breaks the changed code of a high-risk run, to see which tests notice: breaks.md."""

import json
import shlex
import sys
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .. import breaking, hidden
from ..engine import Engine
from ..events import NUMBER, REASON, Event, Field
from ..pipeline import config, moves_branch, state_root
from ..shell import ToolError
from ..store import Run, write_whole
from . import ladder, note

MINUTES = 0  # off
REVIEWS = ("ai-review", "security")
REPORT = "breaks.md"  # in the run folder, the rest in the records folder
ROUNDS = 2  # the most times unnoticed breaks send a run back, as each fix adds lines to break
GRACE = 180  # seconds past its limit before the script counts as stuck
STUCK = 6 * 3600  # a script this old holds its run no longer, cores or none
FIX = "fix-breaks.md"


def check_config(cfg: Mapping[str, Any]) -> str:
    for name, repo in cfg.get("repos", {}).items():
        minutes = repo.get("break_minutes", MINUTES)
        if type(minutes) is not int or minutes < 0:
            return f"repos.{name}.break_minutes must be a whole number of minutes, 0 or more, where 0 turns it off"
    return ""


def _minutes(run: Run) -> int:
    try:
        return config().get("repos", {}).get(run.repo, {}).get("break_minutes", MINUTES)
    except FileNotFoundError:
        return MINUTES


def wanted(engine: Engine, run: Run) -> bool:
    if run.on_a_pr or run.base_tip or run.operating or not run.worktree or not _minutes(run):
        return False
    if "high" not in run.breaks:
        run.breaks["high"] = bool(engine.high_risk(run)[0])  # asked once, as it can read the work item
    return run.breaks["high"]


def stop(engine: Engine, run: Run) -> None:
    if run.breaks.get("state") == "running":
        engine.tools.stop_command(run.breaks["pid"], started=run.breaks["started"])
        run.breaks["state"] = "stopped"  # the same tree starts again


def start(engine: Engine, run: Run, tree: str = "", again: bool = False) -> None:
    """Starts the script on the files as they are, once for each tree of them. With `again`, a script that was cut off on this tree starts once more, also where nothing has seen that yet."""
    if not wanted(engine, run):
        return
    work = Path(run.worktree)
    tree = tree or engine.tools.snapshot(work)
    if again and run.breaks.get("tree") == tree:
        _collect(engine, run)
    if run.breaks.get("tree") == tree and run.breaks["state"] != "stopped" and not (again and run.breaks.get("cut")):
        return
    going = run.breaks.get("state") == "running"  # else it's in a report, or its files failed qa and count for nothing
    stop(engine, run)
    if going:
        _keep(engine, run)
    records = engine.store.records(run)
    records.mkdir(parents=True, exist_ok=True)
    for path in (records / "breaks-next.json", engine.store.record(run, "breaks.exit"), records / "breaks.started", engine.store.files(run) / REPORT):
        path.unlink(missing_ok=True)
    minutes = _minutes(run)
    scratch = state_root() / "breaks" / f"{run.repo}--{run.key}"
    job = {
        "repo": run.worktree,
        "base": engine.tools.fork_point(work, run.base),
        "tree": tree,
        "minutes": minutes,
        "commands": run.commands.get("touched", {}),
        "hidden": str(engine.store.files(run) / hidden.FOLDER / hidden.TREE),  # the folder alone, as a list of its files would name hidden tests
        "work": str(scratch / tree[:12]),
        "clean": str(scratch),
        "last": str(records / "breaks.json"),
        "out": str(records / "breaks-next.json"),
        "started": str(records / "breaks.started"),
        "run": f"{run.repo}/{run.key}",
    }
    write_whole(records / "breaks-job.json", json.dumps(job))
    python = "import sys; sys.path.insert(0, sys.argv.pop(1)); from workshop.breaking import main; sys.exit(main(sys.argv[1:]))"
    command = shlex.join(["env", f"{breaking.MARK}={scratch}/script", sys.executable, "-P", "-c", python, str(Path(__file__).resolve().parents[2]), "--job", str(records / "breaks-job.json")])
    state = {"tree": tree, "state": "running", "minutes": minutes, "at": engine.clock(), "unnoticed": [], "cut": False}
    try:
        pid, started = engine.tools.start_command(command, work, records / "breaks.log", engine.store.record(run, "breaks.exit"), "workshop advance")
    except (OSError, ToolError) as failed:
        run.breaks |= state
        _report(engine, run, _nothing(tree, f"The script didn't start: {failed}."))
    else:
        run.breaks |= state | {"pid": pid, "started": started}


def _nothing(tree: str, why: str) -> dict[str, Any]:
    return {"base": "", "tree": tree, "finished": False, "minutes": 0.0, "recorded": [], "notes": [why], "breaks": []}


def _report(engine: Engine, run: Run, result: dict[str, Any]) -> None:
    write_whole(engine.store.files(run) / REPORT, breaking.render(result))
    count = Counter(one.result for one in result["breaks"])
    run.breaks |= {"state": "done", "cut": not result["finished"], "unnoticed": [one.key for one in result["breaks"] if one.result == breaking.MISSED]}
    engine.store.event(run, "breaks", noticed=count[breaking.NOTICED], missed=count[breaking.MISSED], untried=count[breaking.UNTRIED], minutes=result["minutes"], reason=" ".join(result["notes"]))


def _keep(engine: Engine, run: Run) -> tuple[dict[str, Any] | None, str]:
    """Saves what the script found on its own files, for a later round to start from. Without a result, says why."""
    records = engine.store.records(run)
    result, why = breaking.load(records / "breaks-next.json")
    if not result or result["tree"] != run.breaks["tree"]:
        return None, why
    write_whole(records / "breaks.json", (records / "breaks-next.json").read_text(encoding="utf-8"))
    return result, ""


def _collect(engine: Engine, run: Run) -> bool:
    """Whether there's nothing to wait for. Writes the report once the script has ended."""
    state, records = run.breaks, engine.store.records(run)
    if state.get("state") != "running":
        return True
    gone = not engine.tools.running(state["pid"], state["started"])  # asked before the file, as it can end in between
    if not engine.store.record(run, "breaks.exit").exists() and not gone:
        try:
            began = float((records / "breaks.started").read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):  # waiting for a core
            began = None
        late = began is not None and engine.clock() - began > state["minutes"] * 60 + GRACE
        if not (late or engine.clock() - state["at"] > STUCK):
            return False
        engine.tools.stop_command(state["pid"], started=state["started"])
    result, why = _keep(engine, run)
    if not result:
        result = _nothing(state["tree"], f"The script saved no result. {why}".strip())
    elif not result["finished"]:
        result["notes"].append("The script stopped before it was done.")
    _report(engine, run, result)
    return True


def _send_back(engine: Engine, run: Run) -> bool:
    """Puts a run with a break no test noticed at its last build step, once for each break."""
    state, steps = run.breaks, run.pipeline["steps"]
    sent = state.get("sent", [])
    new = set(state.get("unnoticed", [])) - set(sent)
    held = any(verdict in next((one.get("then", {}) for one in steps if one["id"] == name), {}) for name, (_, verdict) in run.reads.items())
    built = [at for at in note.build_steps(run) if at < run.step and steps[at]["id"] in run.kept()]
    if not new or held or not built or state.get("rounds", 0) >= ROUNDS:  # held findings go back on their own
        return False
    state["sent"], state["rounds"] = sorted({*sent, *new}), state.get("rounds", 0) + 1
    run.step, run.phase, run.next_prompt, run.sender, run.senders = built[-1], "", FIX, "", []
    run.rounds += 1
    ladder.back(run, built[-1], "check")
    engine._end_github_wait(run)
    engine._take_back(run, "", steps[built[-1]]["id"], "check", "breaks", "FAILED")
    return True


def holds(engine: Engine, run: Run, step: dict[str, Any]) -> bool:
    """Whether a review waits for the script, or the run went back to build instead."""
    if step["id"] not in REVIEWS or moves_branch(step) or not wanted(engine, run):
        return False
    if not (step["id"] == "security" and "ai-review" in run.reads):  # the round is under way, on the report `ai-review` read
        start(engine, run)
    return not _collect(engine, run) or _send_back(engine, run)


def told(report: Path) -> str:
    return f"## Which tests notice a broken line\n\nWorkshop has broken the changed code one line at a time and run the tests of each. Read `{report}` for what they noticed. Write no script that breaks the code, and wait for no such run. For a line it lists as not tried, judge its tests by reading them."


def prompt_added(engine: Engine, run: Run, step: dict[str, Any]) -> str:
    if step["id"] not in REVIEWS or moves_branch(step) or run.breaks.get("state") != "done" or not wanted(engine, run):
        return ""
    return told(engine.store.files(run) / REPORT)


def attempt_ended(engine: Engine, run: Run) -> None:
    stop(engine, run)


EVENTS = {
    "breaks": Event(
        "2026-12-30",
        "The script that breaks each changed line of a high-risk run has ended.",
        {
            "noticed": Field("how many breaks a test noticed", mark=NUMBER),
            "missed": Field("how many no test noticed", mark=NUMBER),
            "untried": Field("how many it didn't try", mark=NUMBER),
            "minutes": Field("how long it took", mark=NUMBER),
            "reason": REASON,
        },
    ),
}

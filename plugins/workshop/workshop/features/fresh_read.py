"""At its third send-back, a delivery with a plan waits while a new agent reads it all: fresh_read.md."""

import contextlib
import re
import uuid
from pathlib import Path
from typing import Any

from .. import hidden, operator, stops
from ..engine import STOPS, Engine
from ..engine_base import CHECK_MODEL, CHECK_TOOLS, HELD_CHECK, _effort_and_ttl, delivers, planned, spoken
from ..engine_steps import _tags
from ..events import ID, NAME, NUMBER, Event, Field
from ..pipeline import blocks, contract_text, moves_branch
from ..reason_codes import read_waits, with_principal
from ..review import read_agent_file, stat_of
from ..shell import ToolError
from ..store import Run
from ..tools import UsageLimit, claude_reply, launch_profile, reviewer_settings
from . import principal_wait
from .asks import Found, plain
from .design_note import FINDING_TESTS_REPORT, _reports

AT = 3  # the send-back that starts the read
STEP = "fresh-read"
REPORT = "fresh-read.md"
REDESIGN = "change the design"
ADVICE = re.compile(rf"^ADVICE:[ \t]*(go on|{REDESIGN}|drop)\.?[ \t]*$", re.MULTILINE | re.IGNORECASE)
GIVEN = ("work-item.md", "tasks.md", "answers.md", "feedback.md")
LEFT_OUT = "[Left out, as it quotes a hidden test.]"
DROP_IT = "drop it"
DROP_ASK, DROP_YES = f"{DROP_IT}?", ("yes", "drop", DROP_IT)


def found(engine: Engine, run: Run, by: list[str]) -> None:
    """Saves the write time and last name of each report by a step that found faults, so the reader hears of one that goes. `by` found some this round, sent back or not."""
    read = run.fresh_read
    if read.get("state", "due") != "due":  # a run gets one read
        return
    for name in dict.fromkeys([*read.get("reports", {}), *by]):
        saved = read.setdefault("reports", {}).setdefault(name, {})
        report = engine._report(run, next((s for s in run.pipeline["steps"] if s["id"] == name), {"id": name}))
        there = {str(stat_of(path).st_mtime_ns): path.name for path in _reports(engine, run, name)}
        if name in by and not {report.name, FINDING_TESTS_REPORT} & set(there.values()):
            saved[f"round {run.rounds}"] = ""
        saved |= there


def saving(engine: Engine, run: Run) -> None:
    """Brings the record of reports level with the run folder. Each save calls it, as any step can rename a report: fresh_read.md, "What it reads"."""
    if run.fresh_read.get("reports"):
        with contextlib.suppress(OSError):  # a file went as it was read, and the save must still finish
            found(engine, run, [])


def note_send_back(engine: Engine, run: Run, by: list[str], once_at: str = "") -> None:
    """Notes that the steps in `by` sent the run back. `_count` adds it as the next step starts. At a round cap the work went nowhere yet, so `once_at` names the one step whose start makes it a send-back."""
    found(engine, run, by)
    run.fresh_read["owed"] = once_at


def _count(run: Run) -> None:
    """Adds the send-back that is owed, over the whole life of the run. The only place that counts, so a retry of one already counted adds nothing. One owed at a named step stays owed while workshop moves the branch first."""
    read = run.fresh_read
    if read.get("owed") and moves_branch(run.current):
        return
    if (once_at := read.pop("owed", None)) is None or once_at not in ("", run.current["id"]):
        return
    read["count"] = count = read.get("count", 0) + 1
    if "state" not in read and count >= AT and delivers(run) and planned(run):
        read["state"] = "due"


def holds(engine: Engine, run: Run) -> bool:
    """Whether the step about to start waits on the read, which starts here.

    Called by `advance` and not as a hook, as a hook that fails would let the step start.
    """
    _count(run)
    state = run.fresh_read.get("state")
    if state == "due":
        if not engine._held(run):
            _start(engine, run)
        return True
    if state != "reading":
        return False
    if run.step != run.fresh_read["at"]:
        _discard(engine, run, "the run was moved")
        return False
    run.wake_at = engine.clock() + HELD_CHECK  # a timed wait, so a person can drop it
    return True


def _start(engine: Engine, run: Run) -> None:
    engine._restore_settings(run)  # these two come first, as before any agent, and a stop here leaves the read due
    engine._guard_hooks(run)
    step = next((s for s in run.pipeline["steps"] if s["id"] == "ai-review"), blocks()["ai-review"] | {"id": "ai-review"})
    folder = engine.store.root / STEP / f"{run.repo}--{run.key}" / uuid.uuid4().hex[:8]
    model = step.get("model") or CHECK_MODEL
    run.fresh_read |= {"state": "reading", "folder": str(folder), "at": run.step, "began": engine.clock(), "limit": engine._time_limit(run, step), "model": model}
    engine.save(run)  # before the launch, so a tick killed from here on starts no second reader
    engine.store.event(run, "fresh_read_started", read=folder.name, step=run.current["id"], model=model)
    try:
        run.fresh_read["pid"], run.fresh_read["started"] = _launch(engine, run, step, folder, model)
    except STOPS as failed:
        _finish(engine, run, f"it didn't start: {failed}")
        return
    run.wake_at = engine.clock() + HELD_CHECK


def _launch(engine: Engine, run: Run, step: dict[str, Any], folder: Path, model: str) -> tuple[int, str]:
    work, checkout, inputs = Path(run.worktree), folder / "checkout", folder / "in"
    inputs.mkdir(parents=True)
    given, missing = {}, []
    for name in GIVEN:
        if text := operator.read(engine.store.file(run, name)):
            given[name] = inputs / name
            given[name].write_text(text, encoding="utf-8")
    reports, seen = [], set()
    saved = run.fresh_read["reports"]
    for path in sorted({path for by in saved for path in _reports(engine, run, by)}, key=lambda path: stat_of(path).st_mtime_ns):
        seen.add(str(stat_of(path).st_mtime_ns))
        try:
            text = read_agent_file(path)
        except (OSError, ValueError):
            text = None
        if text is None:
            missing.append(f"`{path.name}`, which can't be opened")
            continue
        (inputs / path.name).write_text(text, encoding="utf-8")
        reports.append(inputs / path.name)
    for by, reported in saved.items():
        gone = [(number, name) for number, (written, name) in enumerate(reported.items(), 1) if written not in seen]
        missing += [f"report {number} of `{by}`, " + (f"last seen as `{name}`" if name else "which left none") for number, name in gone]
    since = engine.tools.fork_point(work, run.base)
    commit = engine.tools.commit_tree(work, engine.tools.snapshot(work), since)
    engine.tools.add_checkout(Path(run.repo_path), checkout, commit)
    (inputs / "diff.patch").write_text(engine.tools.patch(Path(run.repo_path), since, commit), encoding="utf-8")
    prompt = contract_text("fresh-read.md", run.repo).format(
        work_item=given.get("work-item.md", "none"),
        plan=given.get("tasks.md", "none"),
        diff=inputs / "diff.patch",
        said=", ".join(f"`{given[name]}`" for name in ("answers.md", "feedback.md") if name in given) or "nothing",
        reports="\n".join(f"- `{path}`" for path in reports) or "- none",
        missing="These reports are missing, so judge without them. A file above with the same name is from another round.\n\n" + "\n".join(f"- {one}" for one in missing) if missing else "",
    )
    (folder / "prompt.md").write_text(prompt, encoding="utf-8")
    alone = {"id": STEP, "read_only": True, "tools": CHECK_TOOLS}
    launch = launch_profile(alone, checkout, skills=False, hidden_tests=engine._kept_from(run, alone), tags=_tags(run, alone))
    effort, _ = _effort_and_ttl(step, False)
    return engine.tools.start_reviewer(folder, checkout, model, effort, run.base, [], launch, run.fresh_read["limit"], [engine.store.files(run), engine.store.records(run).parent])


def tick_ended(engine: Engine, cfg: dict[str, Any]) -> None:
    for found in engine.store.all():
        if found.fresh_read.get("state") == "reading":
            run = engine.store.load(found.repo, found.key)
            try:
                _collect(engine, run)
            except STOPS as failed:
                _finish(engine, run, f"its answer couldn't be taken in: {failed}")
            if run.fresh_read["state"] != "reading":
                engine.save(run)
        elif read_waits(found) and not found.over and (owner := _owner(engine, found)) != found.fresh_read.get("owner"):  # the chat of the Principal opened or closed
            run = engine.store.load(found.repo, found.key)
            run.fresh_read["owner"] = owner
            engine.save(run)


def _owner(engine: Engine, run: Run) -> str:
    """Who settles this stop now. It is saved on the run, as each list that asks has the run alone: `with_principal`."""
    from .. import owners  # here, as it imports the features

    saved = owners.Saved(engine, {}, owners.principal_live(engine.store), [run])
    return owners.owner_of(saved, Found(f"run|{run.repo}/{run.key}|", "stop", run.reason, run=run))[0]


def _collect(engine: Engine, run: Run) -> None:
    read = run.fresh_read
    if run.over or run.step != read["at"]:
        _discard(engine, run, "the run was moved")
        return
    if run.stands != "working":  # a stop or a hold, so the answer waits
        return
    folder = Path(read["folder"])
    ended = (folder / "exit").exists()
    late = operator.read(folder / "exit").strip() == "124" or not ended and engine.clock() - read["began"] >= read["limit"]  # 124 is what `timeout` leaves
    # With no number saved, a tick died at the launch, so only the time limit ends it.
    if not (ended or late) and ("pid" not in read or engine.tools.running(read["pid"], read["started"])):
        return
    if late:
        _finish(engine, run, "it passed its time limit")
        return
    try:
        reply = claude_reply(operator.read(folder / "answer.json"), operator.read(folder / "log"), read["model"])
    except UsageLimit as limited:
        _finish(engine, run, f"it hit the usage limit: {limited}")
    except (ToolError, KeyError, TypeError, AttributeError) as failed:
        _finish(engine, run, f"it failed: {failed}")
    else:
        _finish(engine, run, "", reply)


def _finish(engine: Engine, run: Run, why: str, reply: dict[str, Any] | None = None) -> None:
    """Keeps what the reader said and stops the run, with a notice unless the Principal is at work to pick. `why` says what went wrong."""
    text = str(reply["result"] or "").strip() if reply else ""
    said = {found.lower() for found in ADVICE.findall(text)}
    advice = said.pop() if len(said) == 1 else ""
    if reply and not advice:
        why = "its answer has no advice line workshop can read" if text else "its answer is empty"
    report = engine.store.files(run) / REPORT
    if text:
        report.write_text(_clean(engine, run, text) + "\n", encoding="utf-8")
    why = _clean(engine, run, why)
    _close(engine, run)
    _end(engine, run, advice, why, reply)
    run.fresh_read |= {"state": "ran", "advice": advice, "report": str(report) if text else ""}
    kept = f" Its report is {report}." if text else ""
    said_so = f"The fresh read of this run advises to {advice}." if advice else f"The fresh read of this run failed, so there is no advice: {why}."
    engine._stop_run(run, said_so + kept, "fresh-read", word="fresh-read")
    run.wake_at, run.blocked_at = 0.0, 0.0
    run.fresh_read["owner"] = _owner(engine, run)
    if not (with_principal(run) and principal_wait.at_work(engine)):
        engine._notify(run, "needs you", f"Workshop stopped: {spoken(run.said_outside) or run.reason}")


def _discard(engine: Engine, run: Run, why: str) -> None:
    """Stops a reader whose answer no longer counts."""
    _close(engine, run)
    _end(engine, run, "", why)
    run.fresh_read["state"] = "off"


def _end(engine: Engine, run: Run, advice: str, why: str, reply: dict[str, Any] | None = None) -> None:
    """Logs the end of this read, once, as a tick can be killed before it saves."""
    read = Path(run.fresh_read["folder"]).name
    events = engine.store.events(run)
    if any(e["type"] == "fresh_read_ended" and e["read"] == read for e in events):
        return
    since = next((at for at, e in enumerate(events) if e["type"] == "fresh_read_started" and e["read"] == read), 0)
    if reply and not any(e["type"] == "spent" and e["step"] == STEP for e in events[since:]):
        engine.store.event(run, "spent", step=STEP, check=True, **{key: value for key, value in reply.items() if key != "result"})
    minutes = round((engine.clock() - run.fresh_read["began"]) / 60, 1)
    engine.store.event(run, "fresh_read_ended", read=read, step=run.current["id"] if run.current else "", minutes=minutes, advice=advice, failed=why)


def _close(engine: Engine, run: Run) -> None:
    """Stops the reader where it's still at work, and removes its checkout."""
    read = run.fresh_read
    folder = Path(read["folder"])
    if "pid" in read and not (folder / "exit").exists() and engine.tools.running(read["pid"], read["started"]):
        engine.tools.stop_command(read["pid"], started=read["started"])
    reviewer_settings(folder).unlink(missing_ok=True)  # it holds the token
    if (checkout := folder / "checkout").exists():
        try:
            engine.tools.remove_checkout(Path(run.repo_path), checkout)
        except STOPS as failed:
            engine.store.event(run, "check_failed", reason=f"fresh read: {checkout} stays: {failed}")


def _clean(engine: Engine, run: Run, text: str) -> str:
    """The text less each line that quotes a hidden test, as the builder and the planner read it."""
    if not hidden.in_pipeline(run.pipeline):
        return text
    files = engine.store.files(run)
    public = hidden.public_text(operator.read(files / "tasks.md"), operator.read(files / "work-item.md"))

    def quotes(part: str) -> bool:
        return hidden.quotes(files / hidden.FOLDER, part, run.hidden_entries, public)

    if not quotes(text):
        return text
    kept = "\n".join(LEFT_OUT if quotes(line) else line for line in text.splitlines())
    return LEFT_OUT if quotes(kept) else kept  # a quote can run over several lines


def attempt_ended(engine: Engine, run: Run) -> None:
    if run.fresh_read.get("state") == "reading":
        _discard(engine, run, "the run was dropped or restarted")


def chose(engine: Engine, run: Run, choice: str, who: str = "") -> None:
    """Logs what was picked at the stop of the read, and who picked it. `who` is for a command that holds no words, as `_by` goes by the words. A move by hand stops a reader still at work."""
    if run.fresh_read.get("state") == "reading" and choice != "go on":
        _discard(engine, run, "the run was moved by hand")
    if run.fresh_read.get("state") != "ran":
        return
    run.fresh_read |= {"state": "chosen", "choice": choice}
    engine.store.event(run, "fresh_read_chosen", choice=choice, by=who or engine._by())


def says_drop(answer: dict[str, Any]) -> bool:
    """Whether a `decided` event is a yes to `Drop it?`. Typed words must be a yes and no more, as they can say anything. An option can give the cost after its first sentence."""
    first, _, _ = answer["choice"].partition(".")
    return plain(answer["choice"]) in DROP_YES or "option" in answer and plain(first) == DROP_IT


def may_drop(engine: Engine, run: Run) -> None:
    """Refuses a drop by the Principal at this stop, unless the last word on the run is a yes to `Drop it?`: fresh_read.md, "A drop by the Principal"."""
    if not read_waits(run):
        return
    name = f"{run.repo}/{run.key}"
    log = engine.store.history()
    ended = max((at for at, e in enumerate(log) if e["type"] == "fresh_read_ended" and (e.get("repo"), e.get("key")) == (run.repo, run.key)), default=0)
    last = next((e for e in reversed(log[ended:]) if e["type"] in ("asked", "decided") and name in e.get("runs", ())), None)
    if not last or last["type"] == "asked" or last["runs"] != [name] or last["ask"].casefold() != DROP_ASK or not says_drop(last):
        raise stops.Refused(f"{name} stopped for a fresh read, so a drop needs the word of the person. Nothing was done. Ask exactly `Drop it?` with `workshop ask <file>`. Name only `{name}` on its `Holds up:` line, and make `Drop it.` the whole first sentence of one option. Its cost goes after that full stop. Drop it once they pick that.")


def prompt_added(engine: Engine, run: Run, step: dict[str, Any]) -> str:
    read = run.fresh_read
    if step["id"] != "tasks" or read.get("choice") != REDESIGN or not read.get("report"):
        return ""
    return f"## A fresh read of this run\n\nThe design is to change. A new agent read every send-back and wrote `{read['report']}`. Read it before you plan again. It is the view of an agent, so check what it says."


EVENTS = {
    "fresh_read_started": Event(
        "2026-12-28",
        "A delivery was sent back for the third time, and a new agent started to read it all.",
        {"read": Field("the id of the read", mark=ID), "step": Field("the step that waits on it", mark=ID), "model": Field("the model of the reader", mark=NAME)},
    ),
    "fresh_read_ended": Event(
        "2026-12-28",
        "The read after a third send-back ended, or was stopped as its run moved on.",
        {
            "read": Field("the id of the read", mark=ID),
            "step": Field("the step that waited on it", mark=ID),
            "minutes": Field("how long it took", mark=NUMBER),
            "advice": Field("`go on`, `change the design` or `drop`, or empty where there is none", mark=NAME),
            "failed": Field("why there is no advice, as text, or empty"),
        },
    ),
    "fresh_read_chosen": Event(
        "2026-12-28",
        "The stop of a fresh read was settled.",
        {"choice": Field("`go on`, `change the design`, `drop`, `override` or `send to <step>`", mark=NAME), "by": Field("`person` or `principal`", mark=NAME)},
    ),
}

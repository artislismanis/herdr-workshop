"""A release step can start with a word that says who settles it and when: release_steps.md."""

import re
from collections.abc import Callable
from typing import Any

from .. import acting
from ..engine import Engine
from ..engine_base import COMMENT, DATA_GATES, STOPS, at_gate
from ..events import NUMBER, STEP, Event, Field
from ..gate_background import grouped, plain, read, release_steps, step_body, step_text, stepped, steps_in, tidy
from ..review import HEADING, section
from ..said import PRINCIPAL
from ..shell import ToolError
from ..store import Run
from . import Command
from .question_guard import to_the_box

LEAD = re.compile(r"(?:[\s>|#+-]|\d{1,9}[.)]|\[[ xX]?\])*")  # a bullet, number, checkbox or heading mark
MARKS = re.compile(r"[*_`~]")
STARTS = {"before": re.compile(r"before\s+the\s+merge(?![a-z])", re.I), "you": re.compile(r"by\s+you\s*:", re.I), "measure": re.compile(r"measure\s*:", re.I)}
LABEL = re.compile(r"(?<![a-z])(aim|ready)\s*:", re.I)
CHECKBOX = re.compile(r"^\s*[-*] \[ \] after (?:the )?merge\W*", re.IGNORECASE)
RATED = ("low", "medium", "", "high")  # each risk a gate can read, the strictest last. The blank is no label


def start(line: str) -> str:
    """`before`, `you` or `measure`, by how the line starts, or nothing."""
    said = MARKS.sub("", COMMENT.sub(lambda found: found[1] or "", plain(line)))
    said = said[LEAD.match(said).end():]
    return next((name for name, found in STARTS.items() if found.match(said)), "")


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _steps(lines: list[str]) -> list[list[str]]:
    """The lines of each step, blank ones too, so a list with a step taken out reads as it did. A line indented under a step stays with it."""
    groups: list[list[str]] = []
    for group in grouped(lines, {line.strip() for line in lines}):
        if groups and _indent(group[0]) > _indent(groups[-1][0]) and not (HEADING.match(group[0]) or HEADING.match(groups[-1][0])):
            groups[-1] += group
        else:
            groups.append(group)
    chunks, at = [], 0
    for left in [0, *map(len, groups)]:  # the 0 takes the blank lines above the first step
        begin = at
        while at < len(lines) and (left or not lines[at].strip()):
            left -= bool(lines[at].strip())
            at += 1
        chunks.append(lines[begin:at])
    return [chunk for chunk in chunks if chunk]


def _body(chunk: list[str]) -> list[str]:
    """The lines of a step, less any heading and blank line."""
    lines = [line for line in chunk if line.strip()]
    return lines[1:] if lines and HEADING.match(lines[0]) else lines


def _whole(body: list[str]) -> bool:
    """Whether a `Measure:` step gives both its aim and when the data is in."""
    parts = LABEL.split(MARKS.sub("", step_text(body)))
    said = {label.lower(): rest for label, rest in zip(parts[1::2], parts[2::2])}
    return all(re.search(r"\w", said.get(label, "")) for label in ("aim", "ready"))


def sort(lines: list[str]) -> list[tuple[str, list[str]]]:
    """Each step with its group: `before`, `you`, `measure` or `hand`. A heading alone has none. Every line is in one of them, in order."""
    found, above = [], []
    for chunk in _steps(lines):
        first = next((line for line in chunk if line.strip()), "")
        if mark := HEADING.match(first):
            above = [one for one in above if one[0] < len(mark[1])] + [(len(mark[1]), start(first))]
        body, under = _body(chunk), {name for _, name in above}
        starts = [start(line) for line in body]
        kind = (
            "" if not body
            else "before" if "before" in under or starts[0] == "before"
            else "you" if "you" in under or "you" in starts
            else "measure" if starts[0] == "measure" and _whole(body)
            else "hand"
        )
        found.append((kind, chunk))
    return found


def before_merge(lines: list[str]) -> str:
    """The first step that keeps the tick from merging, on one line, or nothing."""
    for kind, chunk in sort(lines):
        if (body := _body(chunk)) and (kind == "before" or any(start(line) == "before" for line in body)):
            return step_text(body)
    return next((step_text([line]) for line in lines if start(line) == "before"), "")  # a heading with no step under it


AIM_MISSED = "Follow-up after release: an aim was missed."  # owners.py gives this stop to the person


def gate(lines: list[str]) -> list[str]:
    """The lines a gate after the merge lists. With no `before` or `measure` step they are as they came."""
    found = sort(lines)
    if not any(kind in ("before", "measure") for kind, _ in found):
        return lines
    kept = {id(chunk) for kind, chunk in found if kind in ("you", "hand")}
    return [line for chunk in stepped([chunk for _, chunk in found], lambda chunk: id(chunk) in kept) for line in chunk]


def measures(lines: list[str]) -> list[str]:
    return [step_text(_body(chunk)) for kind, chunk in sort(lines) if kind == "measure"]


def _listed(engine: Engine, run: Run) -> tuple[list[str], list[str], bool]:
    """What each proof answers, the lines that can say `By you:`, and whether any of it can't be read."""
    step, folder = run.current, engine.store.files(run)
    if step["id"] == "release":
        texts = [read(folder / name) for name in ("build.md", "release.md")]
        found = [steps_in(text) for text in texts]
        unread = not all(text.strip() for text in texts) or any(is_open for _, is_open in found)
        steps = [line.partition(": ")[2] for line in release_steps(run, folder) if line.startswith("Release step ")]
        return steps, [line for lines, _ in found for line in lines], unread
    lines, unread = steps_in(read(folder / f"{step['report']}.md"), "needs you")
    body = engine.tools.pr_state(run.pr)["body"]  # the report can word a check another way
    listed = [*section(body, "after merge"), *section(body, "after the merge")]
    if any(CHECKBOX.match(line) for line in body.splitlines()):
        listed += [CHECKBOX.sub("", line) for line in body.splitlines()]
    return [said for group in grouped(lines) if (said := step_body(group))], [*lines, *listed], unread


def _look(engine: Engine, run: Run) -> list[str]:
    """The steps of the gate. What they and the risk say goes on the run, where `Run.gate_no` works out who settles it."""
    steps: list[str] = []
    found = {"step": run.current["id"], "unread": "", "by_you": False, "high": "", "risk": ""}
    try:
        steps, lines, unread = _listed(engine, run)
        high, rated = engine.high_risk(run)
        found |= {"unread": "workshop can't read its list of steps" if unread or not steps else "", "by_you": any(start(line) == "you" for line in lines), "high": high, "risk": "high" if high else rated[-1]}
    except STOPS as failed:
        engine.store.event(run, "check_failed", reason=f"who settles the gate: {failed}")
        found["unread"] = "workshop can't read its risk or its list of steps"
    seen = run.gate_read
    if seen:  # the strictest of each stays, as the Principal can change a label or a file: "A gate keeps its strictest reading" in release_steps.md
        found |= {name: seen[name] or found[name] for name in ("unread", "by_you", "high")} | {"risk": max(seen["risk"], found["risk"], key=RATED.index)}
    run.gate_read = found | {"opened": seen.get("opened", found["risk"])}
    return steps


def opens(engine: Engine, run: Run) -> None:
    """Reads a gate after the merge as it opens. Any other wait has nothing to read. A gate that opens again keeps what it read before."""
    if run.gate_read.get("step") != (run.current or {}).get("id"):
        run.gate_read = {}
    if run.current and run.current["id"] in DATA_GATES and not run.current.get("trouble"):
        _look(engine, run)


def _only_principal(engine: Engine, command: str) -> None:
    found = acting.sessions()[:1]  # the session that ran it, and not one that started that
    if not (found and acting.in_principal_tab(engine.store.root, found)):
        raise ToolError(f"Only the Principal runs `workshop {command}`. Workshop refuses a run agent, a Lead and any other session. The person answers on the board or at a terminal.")


def _numbered(steps: list[str]) -> str:
    return "\n".join(f"{number}. {said}" for number, said in enumerate(steps, 1))


def prove(engine: Engine, argv: list[str]) -> str:
    """Settles a gate after the merge for the Principal, with a proof for each step it lists."""
    _only_principal(engine, "prove")
    run = engine.store.find(argv[1])
    ref, step = f"{run.repo}/{run.key}", run.current
    if not (at_gate(run) and step["id"] in DATA_GATES):
        raise ToolError(f"{ref} isn't at release steps or checks after the merge.")
    ours, before = run.for_principal, run.gate_read
    steps = _look(engine, run) if before else []
    if run.gate_read != before:
        engine.save(run)
    if why := run.gate_no:
        if ours:  # it goes back on the list of the person
            engine._notify(run, "needs you", f"{run.reason} It needs you, as {why}.")
        raise ToolError(f"{ref} takes the answer of the person, as {why}. They answer on the board, at a terminal or with a click. {to_the_box(ref)}")
    proofs = [tidy(proof) for proof in argv[2:]]
    bare = [f"{number}. {said}" for number, said in enumerate(steps, 1) if not any(proofs[number - 1:number])]
    if bare or len(proofs) > len(steps):
        missing = "These have no proof:\n" + "\n".join(bare) if bare else f"You gave {len(proofs)}:\n{_numbered(steps)}"
        raise ToolError(f"{ref} needs {len(steps)} proofs, one for each step, in the order listed. {missing}")
    proved = [{"step": said, "proof": proof} for said, proof in zip(steps, proofs)]
    engine.store.decided(run.worktree, run.repo, run.key, "approved", step=step["id"], by=PRINCIPAL, proofs=proved)  # first: features/audit.md
    run.stands, run.reason, run.gate_read = "working", "", {}
    engine.store.event(run, "gate_proved", step=step["id"], proofs=proved)
    engine.store.event(run, "step", step=step["id"], state="done", verdict="APPROVED", **engine._peak_context(run, step))
    run.step, run.phase = run.step + 1, ""
    engine._post(run, "The Principal settled these steps, with a proof of each:\n\n" + "\n".join(f"- {one['step']}\n  Proof: {one['proof']}" for one in proved))
    engine.save(run)
    return engine.explain(engine.advance(run))


def figure(engine: Engine, argv: list[str]) -> str:
    """Records the figure the Principal read for each measure step. One missed aim stops the run."""
    _only_principal(engine, "figure")
    run = engine.store.find(argv[1])
    ref, step = f"{run.repo}/{run.key}", run.current
    if not (step and step["id"] == "measure" and run.stands == "working" and run.measure_ready):
        raise ToolError(f"{ref} has no measure step whose data is in.")
    steps, given = step["measures"], argv[2:]
    pairs = [(tidy(value), word) for value, word in zip(given[::2], given[1::2])]
    if len(given) != 2 * len(steps) or not all(value and word in ("met", "missed") for value, word in pairs):
        raise ToolError(f"Give each step its figure and then `met` or `missed`, in the order listed:\n{_numbered(steps)}")
    said = [{"step": one, "figure": value, "met": word == "met"} for one, (value, word) in zip(steps, pairs)]
    engine.store.decided(run.worktree, run.repo, run.key, "figures", step=step["id"], by=PRINCIPAL, figures=said)
    engine.store.event(run, "figures", figures=said, met=all(one["met"] for one in said))
    engine._post(run, "The Principal recorded these figures:\n\n" + "\n".join(f"- {one['step']}\n  Figure: {one['figure']}. {'Met' if one['met'] else 'Missed'}." for one in said))
    if missed := [f"{one['step']} Figure: {one['figure']}." for one in said if not one["met"]]:
        engine._stop_run(run, f"{AIM_MISSED} {' '.join(missed)}", "failed", word="aim-missed")
        run.measure_ready = False  # so a retry looks again
        engine.save(run)
    else:
        run.step, run.phase, run.measure_ready = len(run.pipeline["steps"]), "", False
        engine._end_merged(run)
    return engine.explain(run)


def _command(act: Callable[[Engine, list[str]], str]) -> Callable[..., None]:
    return lambda engine, cfg, argv, locked: locked(lambda: print(act(engine, argv)))


COMMANDS = {
    "prove": Command("prove <[repo/]key> <proof of step 1> [<proof of step 2> ...]", 1, _command(prove), names_run=True, does="What it does: Settles release steps or checks after the merge at low or medium risk, with one proof for each. Only the Principal can run it.\nNext: The run goes on. Workshop writes each proof on the work item.\nUndo: none."),
    "figure": Command("figure <[repo/]key> <figure> met|missed [<figure> met|missed ...]", 1, _command(figure), names_run=True, does="What it does: Records the figure of each measure step once its data is in. Only the Principal can run it.\nNext: The run ends as merged. One `missed` stops it under Needs you.\nUndo: none."),
}

EVENTS = {
    "gate_proved": Event("2026-12-28", "The Principal settled a gate after the merge, with a proof for each step. It is no answer of yours.", {"step": STEP, "proofs": Field("each step with its proof")}),
    "data_in": Event("2026-12-28", "The data of each measure step is in, so its run waits for the figures.", {"steps": Field("the measure steps")}),
    "figures": Event("2026-12-28", "The Principal recorded a figure for each measure step.", {"figures": Field("each step with its figure"), "met": Field("true where each meets its aim", mark=NUMBER)}),
}

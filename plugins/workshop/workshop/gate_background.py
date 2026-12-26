"""What a person needs to settle a gate, from the files of its run alone: features/question_guard.md."""

import re
from collections.abc import Iterable
from pathlib import Path

from .boardview import BLANK, clean
from .engine_base import DATA_WAIT, NO_STEPS
from .livecheck import LINE as LIVE_CHECK
from .review import FENCE, HEADING, VERDICT, decisions, fenced, read_agent_file, section
from .store import Run
from .tools import STOCK

LONGEST, LONGEST_LABEL = 300, 100
STEPS = "release steps"
BULLET = re.compile(r"\s*(?:[-*+]|\d{1,9}[.)])\s+")
OTHERS = {"answer": "the agent gets it as your answer", "retry": "the run does this step again", "override": "the run carries on past this stop"}


def tidy(text: str) -> str:
    """One line, with no character that wouldn't show and no token. Hidden last, as a zero-width character can split a token."""
    from .features.hide_tokens import hide  # here, as `workshop update` loads no feature file

    return " ".join(hide(" ".join(BLANK.sub("", clean(text)).split())).split())


def cut(line: str, link: str) -> str:
    return line if len(line) <= LONGEST else f"{line[:LONGEST].rstrip()}… The whole text: {link}"


def read(path: Path) -> tuple[str, str]:
    """The text of a file, or why it isn't known."""
    try:
        text = read_agent_file(path)
    except (OSError, ValueError) as failed:
        return "", f"not known, as {path} can't be read: {tidy(str(getattr(failed, 'strerror', None) or failed))}"
    return text or "", "" if text and text.strip() else f"not known, as {path} is {'missing' if text is None else 'empty'}"


def first_paragraph(text: str) -> str:
    """The first one below the title, past any heading and comment."""
    lines = text.strip().splitlines()[1:]
    code, found, comment = fenced(lines), [], False
    for number, line in enumerate(lines):
        comment = comment or line.lstrip().startswith("<!--")
        if comment or not line.strip() or number not in code and HEADING.match(line):
            comment = comment and "-->" not in line
            if found:
                break
        elif not FENCE.match(line):
            found.append(line)
    return "\n".join(found)


def change(run: Run, folder: Path, proposal: str) -> str:
    lead = "What it does: "
    if (run.current or {}).get("proposals"):
        said = next((one["What"] for text in (run.reason, proposal) for one in decisions(text)[1] if "What" in one), "") or run.reason.partition("\n")[0]
        return cut(lead + tidy(said), run.pr or str(folder / "proposals.json"))
    path = folder / "pr.md"
    text, unknown = read(path)
    if text == "" and unknown.endswith("missing"):
        path = folder / "work-item.md"
        text, unknown = read(path)
    said = tidy(first_paragraph(text))
    return cut(lead + said, run.pr or str(path)) if said else f"{lead}{unknown or f'not known, as {path} has no text below its title'}."


def grouped(lines: list[str], known: Iterable[str] = ()) -> list[list[str]]:
    """The lines of each step. `release.md` keeps no blank line, so there a plain line after a step that is `known` starts its own."""
    code, found = fenced(lines), []
    depth, bulleted, apart, listed = 0, False, False, False
    for number, line in enumerate(lines):
        if not line.strip():
            apart = apart or number not in code
            continue
        own, indent = number not in code, len(line) - len(line.lstrip())
        bullet, heading = own and bool(BULLET.match(line)), own and bool(HEADING.match(line))
        plain = own and not bullet and not indent
        if not found or heading or bullet and (not bulleted or indent <= depth) or plain and (apart or listed):
            found.append([])
            depth, bulleted, listed = indent, bullet, True
        found[-1].append(line)
        apart, listed = heading, listed and line.strip() in known
    return found


def step_text(lines: list[str]) -> str:
    said = [line for line in lines if not FENCE.match(line)]
    if said and (heading := HEADING.match(said[0])):
        said[0] = heading[2] or ""
    return tidy(BULLET.sub("", "\n".join(said), count=1) if said and BULLET.match(said[0]) else "\n".join(said))


def steps_in(text: str) -> list[str]:
    return [line for line in section(text, STEPS, blanks=True) if not STOCK.match(line)]


def release_steps(run: Run, folder: Path) -> list[str]:
    """Each step to do by hand, from the report of the build and then from the list the gate waits on."""
    path, waits = folder / "build.md", folder / "release.md"
    (built, unknown), (listed, unlisted) = read(path), read(waits)
    ours, theirs = steps_in(built), steps_in(listed)
    known, still = {line.strip() for line in ours}, {line.strip() for line in theirs}
    passed = VERDICT.findall(read(folder / "live-check.md")[0])[-1:] == ["PASS"]
    groups = grouped(ours)
    left = [group for group in groups if not (passed and LIVE_CHECK.match(group[0]) and group[0].strip() not in still)]
    mine = [said for said in map(step_text, left) if said.strip(" -*+.").lower() not in {"", *NO_STEPS}]
    more = [step_text(group) for group in grouped(theirs, known) if not {line.strip() for line in group} <= known]
    if unknown:
        note = unknown
    elif mine:
        note = ""
    elif len(left) < len(groups):
        note = "the report of the build lists a live check alone, and it passed"
    elif groups:
        note = f"the report of the build says only `{step_text(groups[0])}`"
    elif any((found := HEADING.match(line)) and (found[2] or "").lower() == STEPS for line in built.splitlines()):
        note = "the report of the build has nothing under that heading"
    else:
        note = "the report of the build has no such section"
    lines = [f"Release steps: {note}."] if note else []
    lines += [cut(f"Release step {number}: {said}", run.pr or str(path if said in mine else waits)) for number, said in enumerate(dict.fromkeys([*mine, *more]), 1)]
    return [*lines, *([f"Release steps that the gate waits on: {unlisted}."] if unlisted else [])]


def causes(run: Run, label: str, command: str, words: str, several: bool) -> str:
    """What a pick sets off at this gate, in other words than the gain and cost beside its label."""
    step = run.current or {}
    name, _, to = command.partition(" ")
    if name == "send-to":
        return "it is left undone and noted as declined" if step.get("proposals") else f"the run goes back to `{to}` with your answer" if to else "the run stops, with your answer as the reason"
    if name != "approve":
        return OTHERS.get(name, f"workshop runs `{name}`")
    if words == DATA_WAIT:
        return "the gate goes off your list and the run stays open"
    if step.get("proposals"):
        return "nothing is done" if label == "Fine" else "workshop does it once each proposal has an answer"
    if step.get("kind") == "ci":
        does = "workshop pushes the fix to the PR"
    elif step.get("id") == "release":
        does = "the run ends, as you say each step is done"
    elif step.get("rules"):
        does = "the change gets past the rule it hit and the run goes on"
    else:
        after = next((one["id"] for one in run.pipeline["steps"][run.step + 1 :] if not run.leaves_out(one)), "")
        does = f"the run goes on to `{after}`" if after else "the run comes to its end"
    return does + ", if each other answer is a yes too" * several


def picks(run: Run, options: list[tuple[int, str, str, str]], several: bool) -> list[str]:
    """A line for each option, from its number, name, command and words. The gain after the first full stop is left to the option, and the number tells apart two that start the same."""
    lines = []
    for number, name, command, words in options:
        short = text if len(text := tidy(name).partition(". ")[0].rstrip(".")) <= LONGEST_LABEL else f"{text[:LONGEST_LABEL].rstrip()}…"
        lines.append(f"Picking option {number}, `{short}`: {causes(run, name, command, words, several)}.")
    return lines


def background(run: Run, folder: Path, proposal: str = "") -> list[str]:
    """The same for each question of a gate: what the change does and, at `release`, what is left to do."""
    return [change(run, folder, proposal), *(release_steps(run, folder) if (run.current or {}).get("id") == "release" else [])]

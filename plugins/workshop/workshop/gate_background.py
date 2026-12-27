"""What a person needs to settle a gate, from the files of its run alone: features/question_guard.md."""

import re
from collections.abc import Callable, Iterable
from pathlib import Path

from .boardview import BLANK, clean
from .engine_base import DATA_WAIT, NO_STEPS, is_step
from .hidden import _rule
from .livecheck import LINE as LIVE_CHECK
from .review import HEADING, VERDICT, decisions, fenced, read_agent_file, sections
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


def plain(text: str) -> str:
    """Each line with no character that wouldn't show."""
    return "\n".join(BLANK.sub("", clean(line)) for line in text.splitlines())


def shown(text: str) -> str:
    """The plain lines with tokens hidden in the whole text. Any split comes after, as a private key can hold a blank line."""
    from .features.hide_tokens import hide  # here, as `workshop update` loads no feature file

    return hide(plain(text))


def open_key(text: str) -> bool:
    """Whether a private key has no end line, as `hide` then takes the lines after it too."""
    from .features.hide_tokens import HIDDEN, KEY, SECRET, _key  # here, as `workshop update` loads no feature file

    return any(not key[2] and _key(key) != key[0] for key in KEY.finditer(SECRET.sub(HIDDEN, plain(text))))


def cut(line: str, link: str) -> str:
    return line if len(line) <= LONGEST else f"{line[:LONGEST].rstrip()}… The whole text: {link}"


def read(path: Path) -> tuple[str, str]:
    """The text of a file, or why it isn't known."""
    try:
        text = read_agent_file(path)
    except (OSError, ValueError) as failed:
        return "", f"not known, as {path} can't be read: {tidy(str(getattr(failed, 'strerror', None) or failed))}"
    return text or "", "" if text and text.strip() else f"not known, as {path} is {'missing' if text is None else 'empty'}"


def fence_line(code: dict[int, bool], number: int) -> bool:
    """Whether a line opens or closes a block, from what `fenced` found."""
    return number in code and not (code[number] and code.get(number - 1))


def table_rule(line: str) -> bool:
    """The `|---|` row of a table, which can lack its outer pipes."""
    return "|" in line and _rule(f"|{line.strip()}")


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
        elif not fence_line(code, number):
            found.append(line)
    return "\n".join(found)


def change(run: Run, folder: Path, proposal: str) -> str:
    lead = "What it does: "
    if (run.current or {}).get("proposals"):
        said = next((one["What"] for text in (run.reason, proposal) for one in decisions(text)[1] if "What" in one), "") or run.reason.partition("\n")[0]
        return cut(lead + tidy(said), str(folder / "proposals.json"))
    path = folder / "pr.md"
    text, unknown = read(path)
    link = run.pr
    if text == "" and unknown.endswith("missing"):
        path, link = folder / "work-item.md", ""
        text, unknown = read(path)
    said = tidy(first_paragraph(shown(text)))
    return cut(lead + said, link or str(path)) if said else f"{lead}{unknown or f'not known, as {path} has no text below its title'}."


def grouped(lines: list[str], known: Iterable[str] = ()) -> list[list[str]]:
    """The lines of each step, with a step for each row of a table. `release.md` keeps blank lines only by a code block, so there a plain line after a step that is `known` starts its own."""
    code, found = fenced(lines), []
    depth, bulleted, apart, listed, table = 0, False, False, False, False
    for number, line in enumerate(lines):
        if not line.strip():
            apart, table = apart or number not in code, False
            continue
        own, indent = number not in code, len(line) - len(line.lstrip())
        rule = own and table_rule(line)
        table = own and "|" in line and (rule or table or line.lstrip().startswith("|") or any(map(table_rule, lines[number + 1 : number + 2])))
        row = table and not rule
        bullet, heading = own and not rule and bool(BULLET.match(line)), own and bool(HEADING.match(line))
        plain = own and not rule and not bullet and not indent
        if not found or heading or row or bullet and (not bulleted or indent <= depth) or plain and (apart or listed):
            found.append([])
            depth, bulleted, listed = indent, bullet, True
        found[-1].append(line)
        apart, listed = heading or table, listed and line.strip() in known
    return found


def step_text(lines: list[str]) -> str:
    code = fenced(lines)
    said = [line for number, line in enumerate(lines) if not fence_line(code, number) and (number in code or not table_rule(line))]
    if said and (heading := HEADING.match(said[0])):
        said[0] = heading[2] or ""
    return tidy(BULLET.sub("", "\n".join(said), count=1) if said and BULLET.match(said[0]) else "\n".join(said))


def step_body(group: list[str]) -> str:
    """What a group says below any heading, and nothing where that is no step."""
    body = group[1:] if HEADING.match(group[0]) else group
    said = step_text(body)
    shows = fenced(body) or any(map(is_step, body))  # a code block shows its comments
    return said if shows and said.strip(" -*+.").lower() not in NO_STEPS else ""


def stepped(groups: list[list[str]], counts: Callable[[list[str]], object] = step_body) -> list[list[str]]:
    """The groups that count, steps unless told otherwise, with each heading that has one below it."""
    kept: set[int] = set()
    above: list[tuple[int, int]] = []
    for number, group in enumerate(groups):
        if mark := HEADING.match(group[0]):
            above = [one for one in above if one[0] < len(mark[1])] + [(len(mark[1]), number)]
        if counts(group):
            kept.update([number, *(heading for _, heading in above)])
    return [groups[number] for number in sorted(kept)]


def steps_in(text: str) -> tuple[list[str], bool]:
    """The lines of the steps, and whether a key with no end hides some of them."""
    # the bare `#` stops a heading of one section taking the steps of the next: features/question_guard.md
    found = "\n#\n".join("\n".join(part) for part in sections(text, STEPS, blanks=True) if part).expandtabs(4)  # as `plain` turns a tab into one space
    return [line for line in shown(found).splitlines() if not STOCK.match(line)], open_key(found)


def release_steps(run: Run, folder: Path) -> list[str]:
    """Each step to do by hand, from the report of the build and then from the list the gate waits on."""
    path, waits = folder / "build.md", folder / "release.md"
    (built, unknown), (listed, unlisted) = read(path), read(waits)
    (ours, ours_open), (theirs, theirs_open) = steps_in(built), steps_in(listed)
    known, still = {line.strip() for line in ours}, {line.strip() for line in theirs}
    passed = VERDICT.findall(read(folder / "live-check.md")[0])[-1:] == ["PASS"]
    left, ran = [], False
    for group in grouped(ours):
        if passed and LIVE_CHECK.match(group[0]) and group[0].strip() not in still:
            ran = True
            left += grouped(group[1:])
        else:
            left.append(group)
    steps = stepped(left)
    mine = [said for said in map(step_text, steps) if said]
    headed = [{group[0].strip() for group in groups if HEADING.match(group[0])} for groups in (left, steps)]
    told, dropped = set(mine), headed[0] - headed[1]  # a heading left out here can still have a step in the list

    def new(group: list[str]) -> str:
        """What the group adds to the list, if anything."""
        repeat = group[0].strip() not in dropped and {line.strip() for line in group} <= known
        return "" if repeat or (said := step_text(group)) in told else said

    # a heading needs a new step under it, not only a step: features/question_guard.md
    more = [said for group in stepped(grouped(theirs, known), lambda group: step_body(group) and new(group)) if (said := new(group))]
    if unknown:
        note = unknown
    elif mine:
        note = ""
    elif ran:
        note = "the report of the build lists a live check alone, and it passed"
    elif only := next((said for group in left if (said := step_text(group[1:] if HEADING.match(group[0]) else group))), ""):
        note = f"the report of the build says only `{only}`"
    elif any((found := HEADING.match(line)) and (found[2] or "").lower() == STEPS for line in built.splitlines()):
        note = "the report of the build has nothing under that heading"
    else:
        note = "the report of the build has no such section"
    lines = [f"Release steps: {note}."] if note else []
    lines += [f"Release steps: a private key with no end line hides the lines after it, so read {file}." for file, is_open in ((path, ours_open), (waits, theirs_open)) if is_open]
    linked = [(said, run.pr or str(path)) for said in mine] + [(said, str(waits)) for said in more]
    lines += [cut(f"Release step {number}: {said}", link) for number, (said, link) in enumerate(linked, 1)]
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

"""What a person needs to settle a gate, from the files of its run alone: features/question_guard.md."""

import re
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path

from .boardview import BLANK, clean
from .engine_base import NO_STEPS, is_step
from .hidden import _rule
from .livecheck import LINE as LIVE_CHECK
from .pr_folds import what
from .review import HEADING, VERDICT, fenced, read_agent_file, sections
from .store import Run
from .tools import STOCK

STEPS = "release steps"
NO_PLACE = ("", "More release steps")  # workshop writes the second itself: features/question_guard.md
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


def read(path: Path) -> str:
    """The text of a file, or nothing where it is missing or can't be read."""
    try:
        return read_agent_file(path) or ""
    except (OSError, ValueError):
        return ""


def fence_line(code: dict[int, bool], number: int) -> bool:
    """Whether a line opens or closes a block, from what `fenced` found."""
    return number in code and not (code[number] and code.get(number - 1))


def table_rule(line: str) -> bool:
    """The `|---|` row of a table, which can lack its outer pipes."""
    return "|" in line and _rule(f"|{line.strip()}")


def first_paragraph(text: str) -> str:
    """The first one below the title, past any heading and comment, and of a summary its `What` line alone."""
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
    return what("\n".join(found)) or "\n".join(found)


def change(run: Run, folder: Path) -> str:
    """What the change does, or nothing where no file says it. A proposal asks about its own change."""
    texts = () if (run.current or {}).get("proposals") else (tidy(first_paragraph(shown(read(folder / name)))) for name in ("pr.md", "work-item.md"))
    said = next(filter(None, texts), "")
    return f"What it does: {said}" if said else ""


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


def marks_apart(groups: list[list[str]]) -> list[list[str]]:
    """The groups, split by line where a "none" line would hide marks."""
    found = []
    for group in groups:
        body = below(group)
        words = [BULLET.sub("", line, count=1).strip(" -*+.").lower() for line in body]
        hides = set(words) - {""} and set(words) <= {"", *NO_STEPS} and any(not said and is_step(line) for line, said in zip(body, words))
        found += [group[: len(group) - len(body) + 1], *([line] for line in body[1:])] if hides else [group]
    return found


def step_text(lines: list[str]) -> str:
    code = fenced(lines)
    said = [line for number, line in enumerate(lines) if not fence_line(code, number) and (number in code or not table_rule(line))]
    if said and (heading := HEADING.match(said[0])):
        said[0] = heading[2] or ""
    return tidy(BULLET.sub("", "\n".join(said), count=1) if said and BULLET.match(said[0]) else "\n".join(said))


def below(group: list[str]) -> list[str]:
    """The lines of a group below any heading."""
    return group[1:] if HEADING.match(group[0]) else group


def step_body(group: list[str]) -> str:
    """What a group says below any heading, and nothing where that is no step."""
    body = below(group)
    said = step_text(body)
    shows = fenced(body) or any(map(is_step, body))  # a code block shows its comments
    return said if shows and said.strip(" -*+.").lower() not in NO_STEPS else ""


def headings_over(groups: list[list[str]]) -> Iterator[list[int]]:
    """For each group, the numbers of the heading groups over it, its own among them."""
    above: list[tuple[int, int]] = []
    for number, group in enumerate(groups):
        if mark := HEADING.match(group[0]):
            above = [one for one in above if one[0] < len(mark[1])] + [(len(mark[1]), number)]
        yield [heading for _, heading in above]


def places(groups: list[list[str]]) -> list[tuple[str, ...]]:
    """The words of the headings over each group, its own among them."""
    words = {number: mark[2] or "" for number, group in enumerate(groups) if (mark := HEADING.match(group[0]))}
    return [tuple(words[number] for number in over if words[number] not in NO_PLACE) for over in headings_over(groups)]


def stepped(groups: list[list[str]], counts: Callable[[list[str]], object] = step_body) -> list[list[str]]:
    """The groups that count, steps unless told otherwise, with each heading that has one below it."""
    kept: set[int] = set()
    for number, (group, over) in enumerate(zip(groups, headings_over(groups))):
        if counts(group):
            kept.update([number, *over])
    return [groups[number] for number in sorted(kept)]


def steps_in(text: str, heading: str = STEPS) -> tuple[list[str], bool]:
    """The lines of the steps, and whether a key with no end hides some of them."""
    # the bare `#` stops a heading of one section taking the steps of the next: features/question_guard.md
    found = "\n#\n".join("\n".join(part) for part in sections(text, heading, blanks=True) if part).expandtabs(4)  # as `plain` turns a tab into one space
    return [line for line in shown(found).splitlines() if not STOCK.match(line)], open_key(found)


def release_steps(run: Run, folder: Path) -> list[str]:
    """Each step to do by hand, from the report of the build and then from the list the gate waits on."""
    path, waits = folder / "build.md", folder / "release.md"
    built, listed = read(path), read(waits)
    unread = [str(file) for file, text in ((path, built), (waits, listed)) if not text.strip()]
    from .features.release_steps import gate  # here, as that file imports this one

    (every, ours_open), (theirs, theirs_open) = steps_in(built), steps_in(listed)
    ours, theirs = gate(every), gate(theirs)  # a step before the merge or a `Measure:` one is none to do at a gate
    known, still = {line.strip() for line in ours}, {line.strip() for line in theirs}
    passed = VERDICT.findall(read(folder / "live-check.md"))[-1:] == ["PASS"]
    left, ran = [], False
    for group in marks_apart(grouped(ours)):
        if passed and LIVE_CHECK.match(group[0]) and group[0].strip() not in still:
            ran = True
            left += marks_apart(grouped(group[1:]))
        else:
            left.append(group)
    steps = stepped(left)
    mine = [said for said in map(step_text, steps) if said]
    # under `()` too, as a step of the list with no heading repeats one under any heading: features/question_guard.md
    had = [(at, group) for place, group in zip(places(left), left) for at in (place, ())]
    told = {(at, step_body(group)) for at, group in had}
    lined = {(at, line.strip()) for at, group in had for line in group}
    rest = marks_apart(grouped(theirs, known))
    under = dict(zip(map(id, rest), places(rest)))

    def new(group: list[str]) -> bool:
        """Whether the group has a step that the brief lacks under these headings."""
        place, said = under[id(group)], step_body(group)
        return bool(said) and (place, said) not in told and not {(place, line.strip()) for line in below(group)} <= lined

    # a heading needs a new step under it, and then stays though given before: features/question_guard.md
    more = [said for group in stepped(rest, new) if (said := step_text(group))]
    if mine or not built.strip() or ours != every:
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
    lines += [f"Release steps: workshop can't read them in {' or '.join(unread)}."] if unread else []
    hides = [str(file) for file, is_open in ((path, ours_open), (waits, theirs_open)) if is_open]
    lines += [f"Release steps: a private key with no end line hides the lines after it, so read {' and '.join(hides)}."] if hides else []
    return [*lines, *(f"Release step {number}: {said}" for number, said in enumerate([*mine, *more], 1))]


def causes(run: Run, command: str, several: bool) -> str:
    """What a pick sets off at this gate."""
    step = run.current or {}
    name, _, to = command.partition(" ")
    if name == "send-to":
        return f"the run goes back to `{to}` with your answer" if to else "the run stops, with your answer as the reason"
    if name != "approve":
        return OTHERS.get(name, f"workshop runs `{name}`")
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


def background(run: Run, folder: Path) -> list[str]:
    """The same for each question of a gate: what the change does and, at `release`, what is left to do."""
    return [*filter(None, [change(run, folder)]), *(release_steps(run, folder) if (run.current or {}).get("id") == "release" else [])]

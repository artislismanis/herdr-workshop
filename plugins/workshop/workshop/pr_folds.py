"""The summary on top of a PR description, and the folds below it: docs/reference/pipelines.md, "The PR description"."""

import html
import json
import re
from collections import Counter
from collections.abc import Callable, Iterable
from difflib import SequenceMatcher
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from .proof import criteria
from .review import FENCE, ITEM, TESTS, fenced, fold_title, folded, folds, marked, retitled, section, sections, starts, tagless, tags

if TYPE_CHECKING:
    from .engine import Engine
    from .store import Run

AFTER_MERGE = re.compile(r"^#+\s*after (the )?merge\s*$|^\s*[-*] \[ \] after (the )?merge", re.IGNORECASE | re.MULTILINE)
SENT = "pr-sent.json"  # the description as workshop last sent it, so a later round can tell a person's edits from its own
TEXT_TO_COME = "Workshop writes the full description once they are over."  # in the first text of an early PR alone
LABELS = ("What", "Why", "Context", "Check before you merge")
LABEL = re.compile(rf"^\*\*({'|'.join(LABELS)}):\*\*\s*(.*)$")
MOST_WORDS = 100  # above the first fold, release steps and steps after the merge apart
MOST_NAMED = 3  # criteria that aren't a pass, each on a line above the folds
MOST_CRITERION = 12  # words of one of those
STATUS = {"pass": "pass", "fail": "failed", "unverified": "not checked"}
REVERTS = re.compile(r"\bThis reverts commit [0-9a-f]{7,}|\bReverts [\w.-]+/[\w.-]+#\d+")
CO_AUTHOR = re.compile(r"^co-authored-by: .+$", re.IGNORECASE | re.MULTILINE)
HTML = re.compile(r"<!--.*?-->|</?[a-z][\w-]*(?:\s[^<>]*)?/?>", re.IGNORECASE | re.DOTALL)
CODE_OR_HTML = re.compile(rf"(`[^`\n]+`)|{HTML.pattern}", re.IGNORECASE | re.DOTALL)
KEPT = re.compile(r"\n|^\s*(?:[-*+]|\d{1,9}[.)])\s|^\s*\|")  # a code block, an item or a row: both stay where a person and workshop changed one
ALIKE = 0.6  # how much of a line stays where a rewrite of it is still the same line


def _parts(lines: list[str]) -> list[tuple[int, int]]:
    """Where each section starts and ends, those in a fold included."""
    begins = starts(lines)
    stops = sorted([*begins, *(number for fold in folds(lines) for number in fold), len(lines)])
    return [(start, next(stop for stop in stops if stop > start)) for start in begins]


def _by_hand(part: list[str]) -> bool:
    """Whether a section holds release steps or checks for after the merge, which stay in the open."""
    text = "\n".join(part)
    return bool(sections(text, "release steps") or AFTER_MERGE.search(text))


def _foldable(part: list[str]) -> bool:
    """A code block left open, or a `<details>` of its own, would take in what's below the fold."""
    code = fenced(part)
    return not (_by_hand(part) or code.get(len(part) - 1) or any(tags(line) for number, line in enumerate(part) if number not in code))


def _rows(part: list[str]) -> list[dict[str, str]]:
    return criteria("\n".join(part), marked(part)[0][2].lower(), others=False) or []


def title(part: list[str]) -> str:
    """As `fold_title`, but counted by status where the section has the table of acceptance criteria."""
    if not (rows := _rows(part)):
        return fold_title(part)
    found = Counter(STATUS.get(row["status"], "with another status") for row in rows)
    return f"{TESTS}: " + ", ".join(f"{found[said]} {said}" for said in [*STATUS.values(), "with another status"] if found[said])


def _not_passed(lines: list[str]) -> list[str]:
    """A line for each criterion that isn't a pass, cut short. Past the first few, only their number."""
    rows = {row["line"]: row for start, end in _parts(lines) for row in _rows(lines[start:end]) if row["status"] != "pass"}
    said = []
    for row in list(rows.values())[:MOST_NAMED]:
        words = row["criterion"].split()
        text = " ".join(words[:MOST_CRITERION]) + ("…" if len(words) > MOST_CRITERION else "")
        said.append(f"- {STATUS.get(row['status'], 'no valid status').capitalize()}: {tagless(text)}")
    return said + ([f"- {len(rows) - MOST_NAMED} more that did not pass are in the table below"] if len(rows) > MOST_NAMED else [])


def fold(text: str, only: set[str] | None = None) -> str:
    """The description with each section in a fold, in the order it had. `only` folds the sections of those names, and leaves the top as it is. Folding it again changes nothing."""
    lines = text.splitlines()
    held, parts = folds(lines), _parts(lines)
    top = min([start for start, _ in [*parts, *held]], default=len(lines))
    said = [line for line in _not_passed(lines) if line not in lines[:top]] if only is None else []
    for start, end in reversed(parts):
        part = lines[start:end]
        if any(first < start < last for first, last in held) or not _foldable(part) or only is not None and marked(part)[0][2].lower() not in only:
            continue
        lines[start:end] = [folded(title(part)), "", *part, "</details>", *([""] if end < len(lines) else [])]
    if said:
        lines[:top] = [*"\n".join(lines[:top]).rstrip().splitlines(), "", *said, ""]
    return "\n".join(lines) + ("\n" if text.endswith("\n") else "")


def fold_new(before: str, after: str) -> str:
    """The text of an open PR with a fold round each section it gained. The rest stays as it was, line endings included."""
    names = [{words.lower() for _, level, words in marked(text.splitlines()) if level <= 2} for text in (before, after)]
    if not (new := names[1] - names[0]):
        return after
    return fold(after.replace("\r\n", "\n"), new).replace("\n", "\r\n" if "\r\n" in after else "\n")


def _above(text: str) -> list[str]:
    """The lines on top, up to the first section or fold."""
    lines = text.splitlines()
    return lines[: min([start for start, _ in [*_parts(lines), *folds(lines)]], default=len(lines))]


def summary(text: str) -> list[tuple[str, str]]:
    """Each label of the summary on top of a description, in the order written, with all that's said under it."""
    found: list[tuple[str, list[str]]] = []
    for line in "\n".join(_above(text)).strip().splitlines():
        if match := LABEL.match(line):
            found.append((match[1], [match[2]]))
        elif found:
            found[-1][1].append(line)
        else:
            return []
    return [(label, "\n".join(said).strip()) for label, said in found]


def what(text: str) -> str:
    """What the change does, where the text starts with a summary, or nothing."""
    return next((said for label, said in summary(text)[:1] if label == "What"), "")


def words_on_top(text: str) -> int:
    """The words a person reads before the first fold, bar the steps to do by hand."""
    lines = fold(text).splitlines()
    first = min((start for start, _ in folds(lines)), default=len(lines))
    by_hand = {number for start, end in _parts(lines) if _by_hand(lines[start:end]) for number in range(start, end)}
    return sum(len(line.split()) for number, line in enumerate(lines[:first]) if number not in by_hand)


def _has_steps(text: str) -> bool:
    """Whether the `release` gate would find a step in the text."""
    from .engine_after_merge import _steps_by_heading  # here, as `engine_base` imports this module

    return bool(_steps_by_heading(sections(text, "release steps", blanks=True)))


def too_long(text: str) -> str:
    """What's wrong with the length of a description, if anything."""
    if (count := words_on_top(text)) <= MOST_WORDS:
        return ""
    return f"The part above the first fold has {count} words, and the limit is {MOST_WORDS}. That counts the lines workshop adds for criteria that are not a pass. It also counts a section that can't fold, as it leaves a code block open or has a `<details>` line of its own."


def faults(text: str) -> list[str]:
    """What's wrong with the summary of a description."""
    found = summary(text)
    named = [label for label, _ in found]
    problems = [f"The description has no `**{label}:**` line in a summary on top." for label in LABELS if label not in named]
    problems += [f"The `**{label}:**` line on top is empty." for label, said in found if not said]
    if not problems and named != list(LABELS):
        problems.append(f"The summary must have these lines once each, in this order: {', '.join(f'`**{label}:**`' for label in LABELS)}.")
    left = [why for why, true in (("a criterion that is not a pass", _not_passed(text.splitlines())), ("a release step", _has_steps(text))) if true]
    if left and re.match(r"\W*(nothing|none)\b", dict(found).get(LABELS[-1], ""), re.IGNORECASE):
        problems.append(f"`{LABELS[-1]}` says there is nothing, but the description has {' and '.join(left)}.")
    if long := too_long(text):
        problems.append(long)
    return problems


def _nested(text: str) -> list[tuple[str, str]]:
    """Each heading that is part of a bigger section, after the heading of that section. Both as written."""
    lines, found, above = text.splitlines(), [], ""
    begins = set(starts(lines))
    for number, _, _ in marked(lines):
        if number in begins:
            above = lines[number].strip()
        else:
            found.append((above, lines[number].strip()))
    return found


def misplaced(text: str, built: str, template: str | None) -> list[str]:
    """Each small heading of the template that ends up in a section where neither source has it. Any other is part of the section it's in. With no word on the template, one in the steps to do by hand could be either, so it counts too."""
    words = lambda line: line.lstrip("#").strip().lower()  # noqa: E731
    meant = {(words(above), words(line)) for source in (built, template or "") for above, line in _nested(source)}
    named = {said.lower() for _, level, said in marked((template or "").splitlines()) if level != 2}  # `pr_text` checks the `##` ones
    wrong = [(above, line) for above, line in _nested(text) if (words(above), words(line)) not in meant and (words(line) in named or template is None and _by_hand([above]))]
    return [f"`{line}` is below `{above}`, so it counts as part of that section. Put it above `{above}`, or write that part with no heading." for above, line in wrong]


def _summary_lines(lines: list[str]) -> list[str]:
    """The summary for a commit, from its `What` line to the next section or fold. A person may have put a line or a heading above it."""
    held, begins, code = folds(lines), starts(lines), fenced(lines)
    top = min((first for first, _ in held), default=len(lines))
    first = next((number for number in range(top) if number not in code and (label := LABEL.match(lines[number])) and label[1] == LABELS[0]), None)
    if first is None or not held and any(start < first for start in begins):  # with no fold, it's a line of an older text
        return []
    return lines[first : min((stop for stop in [*begins, top] if stop > first), default=len(lines))]


def squash_message(text: str, commits: list[str]) -> str:
    """The summary of a description as plain text, with the lines that credit an author or name a revert. Nothing where it has no summary."""
    plain = lambda said: html.unescape(CODE_OR_HTML.sub(lambda found: found[1] or "", said)).strip()  # noqa: E731
    lines = text.splitlines()
    if not (top := plain("\n".join(_summary_lines(lines)))):
        return ""
    marks = {number for fold in folds(lines) for number in fold}
    reverts = [said for number, line in enumerate(lines) if number not in marks and REVERTS.search(line) and (said := plain(line)) not in top]
    authors: dict[str, str] = {}
    for found in (line.strip() for commit in commits for line in CO_AUTHOR.findall(commit)):
        authors.setdefault(found.lower(), found)
    return "\n\n".join(filter(None, [top, "\n".join(dict.fromkeys(reverts)), "\n".join(authors.values())]))


class Block(NamedTuple):
    """A section of a description with the marks of its fold, and any text between that fold and the next section."""

    opened: list[str] = []
    heading: list[str] = []
    body: list[str] = []
    closed: list[str] = []
    after: list[str] = []


def _without_broken_folds(text: str, known: set[str]) -> str:
    """The text less the marks of each fold with no end, or with a second section of ours in it. They would close over what's below."""
    lines = text.splitlines()
    begins, gone = set(starts(lines)), set()
    names = {number: words.lower() for number, _, words in marked(lines) if number in begins}
    for first, last in folds(lines):
        if last == len(lines) or any(name in known for name in [names[number] for number in names if first < number < last][1:]):
            gone |= {first, last}
    return "\n".join(line for number, line in enumerate(lines) if number not in gone)


def _ended(lines: list[str]) -> list[str]:
    """The lines, with an end for a code block left open. It would take in what's below."""
    left_open = fenced(lines).get(len(lines) - 1) and FENCE.match(_units(lines)[-1].splitlines()[0])
    return [*lines, left_open[1]] if left_open else lines


def lines_on_top(ours: str) -> str:
    """The line of each protected file and each release step in our text, to go above all that a person wrote. Their text can hide only what's below it. No line here is a heading, as a reader of sections would take it for one."""
    files = [tagless(line) for line in section(ours, "protected files") if ITEM.match(line)]
    steps = [line for part in sections(ours, "release steps", blanks=True) for line in [*part, ""]]
    for number, _, words in marked(steps):
        steps[number] = f"**{words}**"
    said = [folded(f"Protected files: {len(files)}"), "", *files, "", "</details>", ""] if files else []
    if _has_steps(ours):
        said += ["**Release steps:**", "", *_ended("\n".join(steps).strip("\n").split("\n")), ""]
    return "".join(f"{line}\n" for line in said)


def _blocks(text: str) -> dict[tuple[str, int], Block]:
    """The text above the first section, then each section by its name and how many of that name came before."""
    lines = text.splitlines()
    held: list[tuple[int, int]] = []
    for fold in folds(lines):
        if not held or fold[0] > held[-1][1]:
            held.append(fold)
    begins = sorted([*held, *((start, start) for start in starts(lines) if not any(first < start < last for first, last in held))])
    stops = [first for first, _ in begins] + [len(lines)]
    found = {("", -1): Block(body=lines[: stops[0]])}
    for (first, last), stop in zip(begins, stops[1:]):
        head = first if first == last else next(number for number in range(first + 1, last) if lines[number].strip())
        name = marked(lines[head : head + 1])[0][2].lower()
        end = stop if first == last else last
        found[name, sum(name == other for other, _ in found)] = Block(lines[first:head], [lines[head]], lines[head + 1 : end], lines[end : end + 1] if end < stop else [], lines[end + 1 : stop])
    return found


def _units(lines: list[str]) -> list[str]:
    """The lines, with each code block as one, so that no merge leaves half of one behind."""
    code, found, inside = fenced(lines), [], False
    for number, line in enumerate(lines):
        if inside:
            found[-1] += f"\n{line}"
        else:
            found.append(line)
        inside = code.get(number, False)
    return found


def _same_lines(old: list[str], new: list[str]) -> dict[int, int]:
    """Where each line of the old text is in the new one, as it was or rewritten."""
    found: dict[int, int] = {}
    for tag, start, end, to, last in SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag == "equal":
            found |= dict(zip(range(start, end), range(to, last)))
        elif tag == "replace":
            for number in range(start, end):
                near = {at: _likeness(old[number], new[at]) for at in range(to, last)}
                if near and near[best := max(near, key=near.__getitem__)] >= ALIKE:
                    found[number], to = best, best + 1
    return {at: to for at, to in found.items() if bool(old[at].strip()) == bool(new[to].strip())}


def _likeness(one: str, other: str) -> float:
    labels = [match[1] for match in (LABEL.match(one), LABEL.match(other)) if match]
    return float(labels[0] == labels[-1]) if len(labels) == 2 else SequenceMatcher(None, one, other, autojunk=False).ratio()


def _merged(sent: list[str], theirs: list[str], ours: list[str], by_hand: bool) -> list[str]:
    """The lines of one section. A line of ours goes only where the person changed the one it still is, or rewrote plain words that we rewrote too."""
    old, edited, lines = _units(sent), _units(theirs), _units(ours)
    at, rewritten = _same_lines(old, lines), _same_lines(old, edited)
    changed = set(range(len(lines))) - {to for number, to in at.items() if old[number] == lines[to]}
    gone: set[int] = set()
    put: dict[int, list[str]] = {}
    for tag, start, end, to, last in SequenceMatcher(None, old, edited, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        for number in (number for number in range(start, end) if number in at):
            line = lines[at[number]]
            both = number in rewritten or (end - start, last - to) == (1, 1)
            if at[number] not in changed or both and line not in edited and not (by_hand or KEPT.search(line)):
                gone.add(at[number])
        after = next((at[number] for number in range(start if end > start else start - 1, -1, -1) if number in at), -1)
        put.setdefault(after, []).extend(edited[to:last])
    has = {lines[number] for number in changed - gone if lines[number].strip()}
    merged = [line for line in put.get(-1, []) if line not in has]
    for number, line in enumerate(lines):
        merged += [*([] if number in gone else [line]), *(said for said in put.get(number, []) if said not in has)]
    return "\n".join(merged).split("\n") if merged else []


def _merged_block(sent: Block | None, theirs: Block | None, ours: Block | None) -> list[str]:
    """One section as it goes out. One that either side took out stays only for what the other put in it."""
    old, edited, new = sent or Block(), theirs or Block(), ours or Block()
    body = _merged(old.body, edited.body, new.body, _by_hand([*new.heading, *new.body]))
    marked_by_hand = bool(theirs) and (edited.opened[:1], edited.closed) != (old.opened[:1], old.closed)
    marks = edited if marked_by_hand or not ours else new
    heading = edited.heading if theirs and edited.heading != old.heading else new.heading or edited.heading
    kept = not sent or theirs and ours or any(line.strip() for line in body) or marked_by_hand and edited.opened
    gap = [""] if heading and body and body[0].strip() and not (theirs and ours) else []
    after = _merged(old.after, edited.after, new.after, False)
    return [*([*marks.opened, *heading, *gap, *body, *marks.closed] if kept else []), *(after if kept or any(line.strip() for line in after) else [])]


def _in_order(first: Iterable[tuple[str, int]], other: Iterable[tuple[str, int]]) -> list[tuple[str, int]]:
    """The sections of both texts in the order of the first, each one it lacks below the section that it follows in the other."""
    order, above = list(first), None
    for key in other:
        if key not in order:
            order.insert(order.index(above) + 1, key)
        above = key
    return order


def with_edits(sent: str, theirs: str, ours: str) -> str:
    """Our new text with what a person changed in the one we sent last. It goes section by section, so a line never lands in another section and each fold keeps both its marks. It has none of the lines workshop put on top last time, as they go on afresh."""
    theirs, top = theirs.replace("\r\n", "\n"), lines_on_top(sent)
    if sent.startswith(top) and top in theirs:  # where a person changed them, the merge takes them out line by line
        sent, theirs = sent.removeprefix(top), theirs.replace(top, "", 1)
    if sent.splitlines() == theirs.splitlines():
        return ours
    if sent == ours:
        return "\n".join(theirs.splitlines())
    old, new = _blocks(sent), _blocks(ours)
    edited = _blocks(_without_broken_folds(theirs, {name for name, _ in [*old, *new]}))
    moved = [key for key in edited if key in old] != [key for key in old if key in edited]
    merged: list[str] = []
    for key in _in_order(edited, new) if moved else _in_order(new, edited):
        block = _merged_block(old.get(key), edited.get(key), new.get(key))
        if block:
            merged = _ended(merged)
        merged += [*([""] if block and merged and block[0].strip() and merged[-1].strip() else []), *block]
    lines = {*sent.splitlines(), *ours.splitlines()}
    return retitled("\n".join(merged), lambda _, line: line in lines, title)


def _sent_path(engine: "Engine", run: "Run") -> Path:
    return engine.store.files(run) / SENT


def _last_sent(path: Path, pr: str) -> str:
    """The text workshop last sent to this PR. Raises where there is none that can be used."""
    said = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(said, dict) or said.get("pr") != pr or not isinstance(said.get("body"), str):
        raise ValueError("it holds no text for this PR")
    return said["body"]


def lost_first_text(engine: "Engine", run: "Run") -> bool:
    """Whether the open PR has the first text and no copy of it was saved. An older description isn't the first text, so the final one replaces it."""
    try:
        _last_sent(_sent_path(engine, run), run.pr)
    except (OSError, ValueError):
        return TEXT_TO_COME in (engine.tools.pr_state(run.pr, fresh=True).get("body") or "")
    return False


def keep_sent(engine: "Engine", run: "Run", body: str) -> None:
    """Saves what workshop sent, less what it hides on the way out, so that isn't taken for a person's edit."""
    _sent_path(engine, run).write_text(json.dumps({"pr": run.pr, "body": engine._scrub(run, body)}), encoding="utf-8")


def keep_edit(engine: "Engine", pr: str, change: Callable[[str], str]) -> None:
    """Makes the same change to the saved copy as workshop made on GitHub. A copy that can't be used is left for the next round to report."""
    from .engine_base import same_pr  # here, as engine_base imports this file

    for run in engine.store.all():
        if same_pr(run.pr, pr) and not run.on_a_pr:
            try:
                said = _last_sent(_sent_path(engine, run), run.pr)
            except (OSError, ValueError):
                continue
            keep_sent(engine, run, change(said))


def keeping_edits(engine: "Engine", run: "Run", body: str) -> str:
    """The new text of an open PR, with what a person changed since workshop last sent it. With no copy of that, the new text alone, and the log says why."""
    try:
        sent = _last_sent(_sent_path(engine, run), run.pr)
    except (OSError, ValueError) as failed:
        engine.store.event(run, "check_failed", reason=f"the last text sent to {run.pr} can't be read, so the new one replaces all of it: {failed}")
        return body
    return with_edits(sent, engine.tools.pr_state(run.pr, fresh=True).get("body") or "", body)

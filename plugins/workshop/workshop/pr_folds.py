"""The summary on top of a PR description, and the folds below it: docs/reference/pipelines.md, "The PR description"."""

import html
import json
import re
from collections import Counter
from collections.abc import Callable
from difflib import SequenceMatcher
from pathlib import Path
from typing import TYPE_CHECKING

from .proof import criteria
from .review import fenced, fold_title, folded, folds, marked, retitled, sections, tags

if TYPE_CHECKING:
    from .engine import Engine
    from .store import Run

AFTER_MERGE = re.compile(r"^#+\s*after (the )?merge\s*$|^\s*[-*] \[ \] after (the )?merge", re.IGNORECASE | re.MULTILINE)
SENT = "pr-sent.json"  # the description as workshop last sent it, so a later round can tell a person's edits from its own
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
ALIKE = 0.6  # how much of a line stays where a rewrite of it is still the same line


def _parts(lines: list[str]) -> list[tuple[int, int]]:
    """Where each section starts and ends, those in a fold included."""
    starts = [number for number, level, _ in marked(lines) if level <= 2]
    stops = sorted([*starts, *(number for fold in folds(lines) for number in fold), len(lines)])
    return [(start, next(stop for stop in stops if stop > start)) for start in starts]


def _by_hand(part: list[str]) -> bool:
    """Whether a section holds release steps or checks for after the merge, which stay in the open."""
    text = "\n".join(part)
    return bool(sections(text, "release steps") or AFTER_MERGE.search(text))


def _foldable(part: list[str]) -> bool:
    """A code block left open, or a `<details>` of its own, would take in what's below the fold."""
    code = fenced(part)
    return not (_by_hand(part) or code.get(len(part) - 1) or any(tags(line) for number, line in enumerate(part) if number not in code))


def _rows(part: list[str]) -> list[dict[str, str]]:
    return criteria("\n".join(part), marked(part)[0][2].lower()) or []


def title(part: list[str]) -> str:
    """As `fold_title`, but counted by status where the section has the table of acceptance criteria."""
    if not (rows := _rows(part)):
        return fold_title(part)
    found = Counter(STATUS.get(row["status"], "with another status") for row in rows)
    return "Tests and acceptance criteria: " + ", ".join(f"{found[said]} {said}" for said in [*STATUS.values(), "with another status"] if found[said])


def _not_passed(lines: list[str]) -> list[str]:
    """A line for each criterion that isn't a pass, cut short. Past the first few, only their number."""
    rows = {row["line"]: row for start, end in _parts(lines) for row in _rows(lines[start:end]) if row["status"] != "pass"}
    said = []
    for row in list(rows.values())[:MOST_NAMED]:
        words = row["criterion"].split()
        text = " ".join(words[:MOST_CRITERION]) + ("…" if len(words) > MOST_CRITERION else "")
        text = text.replace("<", "&lt;") if tags(text) else text
        said.append(f"- {STATUS.get(row['status'], 'no valid status').capitalize()}: {text}")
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


def faults(text: str, release: bool) -> list[str]:
    """What's wrong with the summary of a description. `release` says it has a step to do by hand."""
    found = summary(text)
    named = [label for label, _ in found]
    problems = [f"The description has no `**{label}:**` line in a summary on top." for label in LABELS if label not in named]
    problems += [f"The `**{label}:**` line on top is empty." for label, said in found if not said]
    if not problems and named != list(LABELS):
        problems.append(f"The summary must have these lines once each, in this order: {', '.join(f'`**{label}:**`' for label in LABELS)}.")
    left = [why for why, true in (("a criterion that is not a pass", _not_passed(text.splitlines())), ("a release step", release)) if true]
    if left and re.match(r"\W*(nothing|none)\b", dict(found).get(LABELS[-1], ""), re.IGNORECASE):
        problems.append(f"`{LABELS[-1]}` says there is nothing, but the description has {' and '.join(left)}.")
    if (count := words_on_top(text)) > MOST_WORDS:
        problems.append(f"The part above the first fold has {count} words, and the limit is {MOST_WORDS}. That counts the lines workshop adds for criteria that are not a pass. It also counts a section that can't fold, as it leaves a code block open or has a `<details>` line of its own.")
    return problems


def squash_message(text: str, commits: list[str]) -> str:
    """The summary of a description as plain text, with the lines that credit an author or name a revert. Nothing where it has no summary."""
    if not what(text):
        return ""
    plain = lambda said: html.unescape(CODE_OR_HTML.sub(lambda found: found[1] or "", said)).strip()  # noqa: E731
    lines = text.splitlines()
    top = plain("\n".join(_above(text)))
    marks = {number for fold in folds(lines) for number in fold}
    reverts = [said for number, line in enumerate(lines) if number not in marks and REVERTS.search(line) and (said := plain(line)) not in top]
    authors: dict[str, str] = {}
    for found in (line.strip() for commit in commits for line in CO_AUTHOR.findall(commit)):
        authors.setdefault(found.lower(), found)
    return "\n\n".join(filter(None, [top, "\n".join(dict.fromkeys(reverts)), "\n".join(authors.values())]))


def _same_lines(old: list[str], new: list[str]) -> dict[int, int]:
    """Where each line of the old text is in the new one, as it was or rewritten."""
    found: dict[int, int] = {}
    for tag, start, end, to, last in SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag == "equal":
            found |= dict(zip(range(start, end), range(to, last)))
        elif tag == "replace" and (end - start, last - to) == (1, 1):
            found[start] = to
        elif tag == "replace":
            for number in range(start, end):
                near = {at: _likeness(old[number], new[at]) for at in range(to, last)}
                if near and near[best := max(near, key=near.__getitem__)] >= ALIKE:
                    found[number], to = best, best + 1
    return {at: to for at, to in found.items() if bool(old[at].strip()) == bool(new[to].strip())}


def _likeness(one: str, other: str) -> float:
    labels = [match[1] for match in (LABEL.match(one), LABEL.match(other)) if match]
    return float(labels[0] == labels[-1]) if len(labels) == 2 else SequenceMatcher(None, one, other, autojunk=False).ratio()


def with_edits(sent: str, theirs: str, ours: str) -> str:
    """Our new text with what a person changed in the one we sent last. Where both changed a line, theirs stays."""
    old, edited, lines = sent.splitlines(), theirs.splitlines(), ours.splitlines()
    if old == edited:
        return ours
    at = _same_lines(old, lines)
    new = {line for number, line in enumerate(lines) if line.strip() and number not in at.values()}
    gone: set[int] = set()
    put: dict[int, list[str]] = {}
    for tag, start, end, to, last in SequenceMatcher(None, old, edited, autojunk=False).get_opcodes():
        if tag != "equal":
            gone |= {at[number] for number in range(start, end) if number in at}
            after = next((at[number] for number in range(start if end > start else start - 1, -1, -1) if number in at), -1)
            put.setdefault(after, []).extend(line for line in edited[to:last] if line not in new)
    merged = put.get(-1, [])
    for number, line in enumerate(lines):
        merged += [*([] if number in gone else [line]), *put.get(number, [])]
    return retitled("\n".join(merged), lambda _, line: line in lines, title)


def _sent_path(engine: "Engine", run: "Run") -> Path:
    return engine.store.files(run) / SENT


def _last_sent(path: Path, pr: str) -> str:
    """The text workshop last sent to this PR. Raises where there is none that can be used."""
    said = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(said, dict) or said.get("pr") != pr or not isinstance(said.get("body"), str):
        raise ValueError("it holds no text for this PR")
    return said["body"]


def keep_sent(engine: "Engine", run: "Run", body: str) -> None:
    """Saves what workshop sent, less what it hides on the way out, so that isn't taken for a person's edit."""
    _sent_path(engine, run).write_text(json.dumps({"pr": run.pr, "body": engine._scrub(run, body)}), encoding="utf-8")


def keep_edit(engine: "Engine", pr: str, change: Callable[[str], str]) -> None:
    """Makes the same change to the saved copy as workshop made on GitHub. A copy that can't be used is left for the next round to report."""
    for run in engine.store.all():
        if run.pr == pr and not run.on_a_pr:
            try:
                said = _last_sent(_sent_path(engine, run), pr)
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

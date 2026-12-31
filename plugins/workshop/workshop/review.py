"""Places the fresh reviewer's notes on the diff, for a person to read in hunk."""

import html
import json
import os
import re
import stat
from collections.abc import Callable, Collection
from pathlib import Path
from typing import Any, NamedTuple

from .findings import FINDING_CAUSES, UNKNOWN

AGENT_FILE_LIMIT = 1_000_000  # bytes, well past any real reply or PR description
RISK_LINE = re.compile(r"^[-*\s]*(Risk|Safe|Confidence):\*{0,2}\s*(.+?)[\s.*]*$")
SAFE = ("new tests", "docs", "logging", "refactor with no behaviour change", "dead code removal", "patch dependency bump")
HEADING = re.compile(r"^(#{1,6})(?:\s+(\S(?:.*\S)?))?\s*$")
FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
WHERE = r"\(([^()]*:\d+[^()]*)\)"  # the "(path:line)" a reviewer may put after the id
FINDING = re.compile(rf"^(F\d+) +(?:{WHERE} +)?(blocking|note|needs you|pre-existing): +(.+)$", re.IGNORECASE)
# The one bullet that counts: with its location first, it can only be meant as a finding.
BULLET = re.compile(rf"^[-*] +(F\d+) +{WHERE} +(blocking|note|needs you|pre-existing): +(.+)$", re.IGNORECASE)
# A line that reads as a finding, however it's marked up.
SHAPED = re.compile(r"^[\s>#*_`+\[(|-]*(?:\d+[.)][\s*_`\[]*)?F\d+\b[^A-Za-z0-9]*(?:\([^()]*:\d+[^()]*\)[^A-Za-z0-9]*)?(?:blocking|note|needs you|pre-existing)\b[*_` ]*(?:[:|)\]–—-]|$)", re.IGNORECASE)
# How a re-review says what became of a finding it closed.
ADDRESSED = re.compile(rf"^[-*] +(F\d+) +(?:{WHERE} +)?(fixed|withdrawn|disputed|accepted): *(.*)$", re.IGNORECASE)
KIND = re.compile(rf"^(\W*F\d+ +(?:{WHERE} +)?)(?:blocking|pre-existing)", re.IGNORECASE)  # up to the kind, and the kind, on the first line of a finding
TRIED = re.compile(r"^[-*\s]*\**Tried:\**\s*(.+)$")
TRACED = re.compile(r"^[-*+\s]*[*_`]*Traced to[*_`]*:(.*)$", re.IGNORECASE)
SMALL_FIX = re.compile(r"^[-*\s]*[*`]*Small fix:[*`]*\s*yes[*`.\s]*$", re.IGNORECASE)
VERDICT = re.compile(r"^VERDICT: ([A-Z_]+)\s*$", re.MULTILINE)
# A line that reads as a verdict, or as a blocking fault, however it's marked up.
VERDICT_SHAPED = re.compile(r"^[\s>#*_`+-]*VERDICT\b", re.IGNORECASE)
BLOCKING_SHAPED = re.compile(r"^[^A-Za-z0-9]*(?:\d+[.)][^A-Za-z0-9]*)?blocking\b", re.IGNORECASE)
# Each rule of layout the report of a second check can break, by the name the log has, and how a stop words it.
LAYOUT = {
    "open_code": "a code block opens here and is never closed",
    "no_verdict": "the report ends with no `VERDICT:` line outside code",
    "two_verdicts": "a second line outside code starts with `VERDICT`, in any case",
    "verdict_word": "the verdict line isn't exactly `VERDICT: SAFE` or `VERDICT: NOT_SAFE`",
    "quoted_verdict": "the last `VERDICT:` line is in a code block, with a word that isn't allowed",
    "no_findings": "the report ends with no `## Findings` section",
    "two_findings": "a second `## Findings` section",
    "finding_form": "a finding is written in another form, or outside `## Findings`",
    "other_heading": "a `###` heading in `## Findings` is no finding",
    "used_id": "a finding has an id that's already used",
    "loose_text": "there's text in `## Findings` ahead of the first finding",
    "unfiled_blocking": "a line reads as blocking and isn't filed as a finding",
}
FOLD = re.compile(r"^<details><summary>(.*)</summary>\s*$")  # the line that opens a fold of workshop's, with its title
TAG = re.compile(r"<(/?)details\b", re.IGNORECASE)
CODE_SPAN = re.compile(r"(?<!`)(`+)(?!`).+?(?<!`)\1(?!`)")
ITEM = re.compile(r"^( {0,3})(?:[-*+]|\d{1,9}[.)])\s+\S")
MARK = re.compile(f"{CODE_SPAN.pattern}|<!--")  # whichever starts first wins
FILL = "\0"
IN_LINE = re.compile(r"[^\r\n\v\f\x1c-\x1e\x85\u2028\u2029]")  # any character that doesn't end a line for `splitlines`
COUNTED = {"departures", "known gaps", "old faults", "protected files"}  # sections whose fold gives a count, even with a line of prose above the list
TESTS = "Tests and acceptance criteria"  # what the fold of the section with that table is called
LONGEST_TITLE = 60  # characters of a first line in the title of a fold
BRIEF_LINE = re.compile(r"^(?:[-*\s]*|\S+ asks: )\**(Overview|What|Why|Background|Bottom line|Ask):\*{0,2}\s*(.+)$")


def verdicts(text: str) -> list[str]:
    """Every VERDICT line's word, in order. Most callers go by the last."""
    return VERDICT.findall(text)


def section(text: str, heading: str, *, blanks: bool = False) -> list[str]:
    """The lines under a report's heading, subheadings included, and with `blanks` the blank ones too."""
    return [line for part in sections(text, heading, blanks=blanks) for line in part]


def sections(text: str, heading: str, *, blanks: bool = False) -> list[list[str]]:
    """The lines of `section`, in one list for each time the text has the heading."""
    lines = text.splitlines()
    code = fenced(lines)
    around = {number for mark in folds(lines) for number in _mark_lines(lines, mark)}
    found: list[list[str]] = []
    depth = 0
    for number, line in enumerate(lines):
        mark = None if number in code else HEADING.match(line)
        level = len(mark[1]) if mark else 0
        if level and (not depth or level <= depth):
            depth = level if (mark[2] or "").lower() == heading else 0
            if depth:
                found.append([])
        elif depth and number not in around and (blanks or line.strip()) and not line.startswith("VERDICT:"):
            found[-1].append(line)
    return found


def tags(line: str) -> list[int]:
    """1 for each `<details>` the line opens and -1 for each it closes, bar those in a code span."""
    return [-1 if closing else 1 for closing in TAG.findall(CODE_SPAN.sub("", line))]


def tagless(line: str) -> str:
    """The line, where a `<details>` tag of its own shows as text. It would end or open a fold."""
    return line.replace("<", "&lt;") if tags(line) else line


def folds(lines: list[str]) -> list[tuple[int, int]]:
    """The first and last line of each fold in the text of a PR, which has a section straight below its title. One never closed ends past the last line."""
    if not any(map(FOLD.match, lines)):
        return []
    code, found = fenced(lines), []
    for start, line in enumerate(lines):
        first = next((n for n in range(start + 1, len(lines)) if lines[n].strip()), start)
        if start in code or first in code or not (opened := FOLD.match(line)) or not (mark := HEADING.match(lines[first])):
            continue
        if len(mark[1]) > 2 and not opened[1].startswith((f"{html.escape(mark[2] or '', quote=False)}:", f"{TESTS}:")):  # a person's own
            continue
        depth = 0
        for end in range(start, len(lines)):
            depth += 0 if end in code else sum(tags(lines[end]))
            if not depth:
                break
        found.append((start, end if not depth else len(lines)))
    return found


def _mark_lines(lines: list[str], fold: tuple[int, int]) -> set[int]:
    """The lines that make a fold, each with the blank one below it."""
    return {n for mark in fold for n in (mark, mark + 1) if n in fold or n < len(lines) and not lines[n].strip()}


def folded(title: str) -> str:
    return f"<details><summary>{title}</summary>"


def fold_title(part: list[str]) -> str:
    """What the fold of a section is called: its heading, then how many items it lists or its first line."""
    name = html.escape((HEADING.match(part[0]) or [""] * 3)[2] or "", quote=False)
    code = fenced(part)
    text = [line for number, line in enumerate(part) if number not in code and line.strip()]
    indents = [match[1] for line in text if (match := ITEM.match(line))]
    items = indents.count(min(indents, default=""))
    said = next((line for line in text if not HEADING.match(line) and not line.lstrip().startswith(("|", "<!--"))), "")
    if items and (name.lower() in COUNTED or ITEM.match(said)):
        return f"{name}: {items}"
    said = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", re.sub(r"[*`]", "", said)).strip()
    if said:
        return f"{name}: {html.escape(said if len(said) <= LONGEST_TITLE else said[:LONGEST_TITLE].rstrip() + '…', quote=False)}"
    count = sum(bool(line.strip()) for line in part[1:])
    return f"{name}: {f'{count} lines' if count else 'empty'}"


def retitled(text: str, wanted: Callable[[str, str], bool], title_of: Callable[[list[str]], str] = fold_title) -> str:
    """The text with the titles of its folds worked out again, where `wanted` takes the heading and the line of the fold. A fold with a name of its own, or two sections, keeps its title."""
    lines = text.split("\n")
    for start, end in folds(lines):
        first = next(n for n in range(start + 1, end) if lines[n].strip())
        part = lines[first:end]
        if len(starts(part)) == 1 and wanted((HEADING.match(part[0]) or [""] * 3)[2] or "", lines[start]):
            new = folded(title_of(part))
            if new.partition(":")[0] == lines[start].partition(":")[0]:
                lines[start] = new
    return "\n".join(lines)


def proposed_places(text: str) -> list[str]:
    """The places a report's `## Where this goes` section lists, one a bullet."""
    return [line.strip()[2:].strip() for line in section(text, "where this goes") if line.strip()[:2] in ("- ", "* ", "+ ") and line.strip()[2:].strip()]


def risk_view(text: str) -> dict[str, Any] | None:
    """The reviewer's rating of a change it passed. It writes this by hand, so anything missing or odd means no rating. `safe` is empty when part of the change falls in no safe category."""
    given = verdicts(text)
    found = [match for line in section(text, "risk") if (match := RISK_LINE.match(line.replace("`", "").strip()))]
    said = {match[1]: match[2].lower() for match in found}
    if given[-1:] != ["PASS"] or len(found) != 3 or len(said) != 3:
        return None
    safe = [] if said["Safe"] == "no" else [part.strip() for part in said["Safe"].split(",")]
    if said["Risk"] not in ("low", "medium", "high") or set(safe) - set(SAFE) or not re.fullmatch(r"10|[1-9]", said["Confidence"]):
        return None
    return {"risk": said["Risk"], "safe": safe, "confidence": int(said["Confidence"])}


def fenced(lines: list[str]) -> dict[int, bool]:
    """The numbers of the lines in code blocks, each true while its block is still open."""
    found, fence = {}, ""
    for number, line in enumerate(lines):
        if (mark := FENCE.match(line)) and not (mark[1][0] == "`" and "`" in mark[2]):
            if not fence:
                fence = mark[1]
                found[number] = True
            elif mark[1].startswith(fence) and not mark[2].strip():
                fence = ""
                found[number] = False
            else:
                found[number] = True
        elif fence:
            found[number] = True
    return found


class HtmlComments(NamedTuple):
    spans: list[tuple[int, int]]  # the start and end of each comment
    filled: str  # the text with FILL over each comment but its line ends, so places match
    open: bool  # a `<!--` has no `-->` after it


def html_comments(text: str) -> HtmlComments:
    """The HTML comments of a Markdown text. A `<!--` in a code block or between backticks is text. One with no `-->` after it hides nothing."""
    spans: list[tuple[int, int]] = []
    filled, at = text, 0
    while (start := _opening(filled, at)) is not None and (end := text.find("-->", start + 2)) >= 0:
        at = end + 3
        spans.append((start, at))
        filled = filled[:start] + IN_LINE.sub(FILL, filled[start:at]) + filled[at:]  # so a fence or backtick in a comment counts for nothing
    return HtmlComments(spans, filled, start is not None)


def _opening(text: str, at: int) -> int | None:
    """The place of the next `<!--` outside code, from `at` on."""
    code, offset = fenced(text.splitlines()), 0
    for number, line in enumerate(text.splitlines(keepends=True)):
        if number not in code and offset + len(line) > at:
            for mark in MARK.finditer(line, max(at - offset, 0)):
                if mark[0] == "<!--":
                    return offset + mark.start()
        offset += len(line)
    return None


def uncommented(text: str) -> str:
    """The text without its comments, their line ends kept."""
    return html_comments(text).filled.replace(FILL, "")


def headings(lines: list[str]) -> list[tuple[int, int, str]] | None:
    """Each heading's line number, level and words. A `#` line in a code block isn't one, and a block left open means there's no telling."""
    code = fenced(lines)
    return None if code and code[max(code)] else marked(lines)


def marked(lines: list[str]) -> list[tuple[int, int, str]]:
    """Those of `headings`, up to any block left open."""
    code = fenced(lines)
    return [(number, len(heading[1]), heading[2] or "") for number, line in enumerate(lines) if number not in code and (heading := HEADING.match(line))]


def starts(lines: list[str]) -> list[int]:
    """The line each section of a PR starts on. A smaller heading than `##` starts one where it isn't inside another, as in a template that has only those."""
    found, depth = [], 0
    for number, level, _ in marked(lines):
        if not depth or level <= max(depth, 2):
            found.append(number)
            depth = level
    return found


class Fault(NamedTuple):
    """A rule of `LAYOUT` that a report breaks, and the line it breaks it on, from 1."""

    rule: str
    line: int

    @property
    def said(self) -> str:
        return f"line {self.line}: {LAYOUT[self.rule]}."


def _last_line(text: str) -> int:
    """The line of a fault where something is missing."""
    return len(text.splitlines()) if text.strip() else 1


def _open_block(lines: list[str]) -> Fault:
    code = fenced(lines)
    start = max(code)
    while code.get(start - 1):
        start -= 1
    return Fault("open_code", start + 1)


def _parsed(text: str) -> tuple[list[tuple[int, dict[str, str]]], int] | Fault:
    """Each finding under `## Findings` with the line it starts on, and the line the section ends before. The fault where they can't be told."""
    lines = text.splitlines()
    marks = headings(lines)
    if marks is None:
        return _open_block(lines)
    starts = [number for number, level, words in marks if level == 2 and words.lower() == "findings"]
    if len(starts) != 1:
        return Fault("two_findings", starts[1] + 1) if starts else Fault("no_findings", _last_line(text))
    # A `#` line doesn't end the section: it's likelier a comment left out of a code block, with findings after it.
    end = next((number for number, level, _ in marks if number > starts[0] and level == 2), len(lines))
    own = {number: FINDING.match(words) for number, level, words in marks if starts[0] < number < end and level == 3}
    code = fenced(lines)
    own |= {number: match for number in range(starts[0] + 1, end) if number not in code and (match := BULLET.match(lines[number]))}
    # A finding written some other way, or after the section, would be dropped without a word.
    stray = {number for number in range(starts[0] + 1, end) if number not in code} | {number for number, _, _ in marks if not starts[0] < number < end}
    if shaped := [number for number in stray - set(own) if SHAPED.match(lines[number])]:
        return Fault("finding_form", min(shaped) + 1)
    found: list[tuple[int, dict[str, str]]] = []
    for number in range(starts[0] + 1, end):
        if number in own:
            if not (match := own[number]):
                return Fault("other_heading", number + 1)
            if any(f["id"] == match[1].upper() for _, f in found):
                return Fault("used_id", number + 1)
            found.append((number, {"id": match[1].upper(), "kind": match[3].lower(), "summary": match[4], "tried": "", "location": match[2] or ""}))
        elif found and (tried := TRIED.match(lines[number])):
            found[-1][1]["tried"] = tried[1].strip()
        elif found and number not in code and SMALL_FIX.match(lines[number]):
            found[-1][1]["small"] = "yes"
        elif found and number not in code and (traced := TRACED.match(lines[number])):
            said = traced[1].strip(" *_`.").lower()
            # A word off the list, or a second cause, leaves it unknown, and the reviewer's own word goes no further.
            found[-1][1]["cause"] = said if said in FINDING_CAUSES and found[-1][1].get("cause", said) == said else UNKNOWN
    return found, end


def findings(text: str) -> list[dict[str, str]] | None:
    """What's under `## Findings`: each one's id, kind, summary, location and what was last tried. The reviewer writes this by hand, so no section or anything odd means none are known, which isn't the same as none."""
    parsed = _parsed(text)
    return None if isinstance(parsed, Fault) else [finding for _, finding in parsed[0]]


def _checked(text: str) -> tuple[str, int] | Fault:
    """The `SAFE` or `NOT_SAFE` of a second check's report with its line, or the first fault that leaves room for doubt."""
    lines = text.splitlines()
    if headings(lines) is None:
        return _open_block(lines)
    code = fenced(lines)
    said = [number for number, line in enumerate(lines) if number not in code and VERDICT_SHAPED.match(line)]
    if len(said) != 1:
        return Fault("two_verdicts", said[1] + 1) if said else Fault("no_verdict", _last_line(text))
    if not (given := VERDICT.fullmatch(lines[said[0]])) or given[1] not in ("SAFE", "NOT_SAFE"):
        return Fault("verdict_word", said[0] + 1)
    if isinstance(parsed := _parsed(text), Fault):
        return parsed
    found, end = parsed
    start = next(number for number, level, words in marked(lines) if level == 2 and words.lower() == "findings")
    own = {number for number, _ in found}
    if unfiled := [number for number in range(start + 1, end) if number not in code and number not in own and BLOCKING_SHAPED.match(lines[number])]:
        return Fault("unfiled_blocking", unfiled[0] + 1)
    if loose := [number for number in range(start + 1, min(own, default=end)) if lines[number].strip() and not lines[number].startswith("VERDICT:")]:
        return Fault("loose_text", loose[0] + 1)
    return given[1], said[0] + 1


def check_verdict(text: str) -> str:
    """The `SAFE` or `NOT_SAFE` of a second check's report, or nothing where it leaves room for doubt."""
    said = _checked(text)
    return "" if isinstance(said, Fault) else said[0]


def layout_fault(text: str) -> Fault | None:
    """The first rule of layout that a second check's report breaks. Its last `VERDICT:` line counts too, as the end of a step reads that one."""
    if isinstance(said := _checked(text), Fault):
        return said
    if not (found := [*VERDICT.finditer(text)]):  # only `splitlines` breaks a line at a form feed and the like
        return Fault("verdict_word", said[1])
    return None if found[-1][1] in ("SAFE", "NOT_SAFE") else Fault("quoted_verdict", len(text[: found[-1].start()].splitlines()) + 1)


def addressed(text: str) -> dict[str, tuple[str, str]]:
    """How each finding under `## Addressed` was closed, and what was said, by id. A bullet written any other way says nothing, so its finding isn't settled."""
    return {match[1].upper(): (match[3].lower(), match[4].strip()) for line in section(text, "addressed") if (match := ADDRESSED.match(line))}


def _spans(text: str) -> list[tuple[dict[str, str], int, int]]:
    """Each finding with the lines it takes up: its first, and the one after its last."""
    parsed = _parsed(text)
    found, end = ([], 0) if isinstance(parsed, Fault) else parsed
    lines = text.splitlines()
    # With no section after it, the last one stops at the verdict. One quoted in a code block isn't it.
    code = fenced(lines)
    end = next((n for n in range(found[-1][0], end) if n not in code and lines[n].startswith("VERDICT:")), end) if found else end
    return [(finding, number, found[i + 1][0] if i + 1 < len(found) else end) for i, (number, finding) in enumerate(found)]


def finding_blocks(text: str) -> dict[str, str]:
    """Each finding's whole text by id. The file and line are mostly in the body, not the summary."""
    lines = text.splitlines()
    return {finding["id"]: "\n".join(lines[start:end]).strip() for finding, start, end in _spans(text)}


def drop_findings(text: str, dropped: list[dict[str, str]]) -> str:
    """The report with these findings moved to `## Checked and dropped`, with why. A finding is the same one by id and summary. Applying it again changes nothing, and so does a drop that would lose another finding."""
    if not dropped:
        return text
    report, lines = text, text.splitlines()
    gone = {(d["id"], d["summary"]) for d in dropped}
    for finding, start, end in reversed(_spans(text)):
        if (finding["id"], finding["summary"]) in gone:
            del lines[start:end]
            if start < len(lines) and lines[start].startswith("#") and lines[start - 1].strip():
                lines.insert(start, "")
    text = "\n".join(lines).rstrip() + "\n"
    # Worded so it can't be read as a finding, which outside `## Findings` would leave none known.
    entries = [(f'- Dropped {d["id"]}, "{d["summary"]}":', d["reason"]) for d in dropped]
    added = [f"{start} {reason}" for start, reason in entries if not any(line.startswith(start) for line in lines)]
    result = _into_section(text, "Checked and dropped", added, before="needs you") if added else text
    kept = [f for f in findings(report) or [] if (f["id"], f["summary"]) not in gone]
    left = findings(result)
    if findings(report) is not None and (left is None or [f["id"] for f in left] != [f["id"] for f in kept]):
        return report
    return result


def as_notes(text: str, why: dict[str, str]) -> str:
    return as_kind(text, why, "blocking", "note")


def as_kind(text: str, why: dict[str, str], was: str, kind: str) -> str:
    """The report with these findings of one kind given another, by id, each saying why below its heading. Applying it again changes nothing."""
    lines = text.splitlines()
    for finding, start, end in reversed(_spans(text)):
        if finding["kind"] == was and (said := why.get(finding["id"])):
            lines[start] = KIND.sub(lambda mark: f"{mark[1]}{kind}", lines[start])
            if said not in lines[start:end]:
                lines[start + 1 : start + 1] = ["", said]
    return "\n".join(lines) + "\n"


def with_verdict(text: str, verdict: str) -> str:
    """The report with this word on its last VERDICT line."""
    *_, last = VERDICT.finditer(text)
    return f"{text[: last.start(1)]}{verdict}{text[last.end(1) :]}"


def _into_section(text: str, title: str, added: list[str], before: str = "", in_fold: bool = False) -> str:
    """The report with these lines at the end of a section, which it gains if there's none, in a fold where asked, ahead of the `before` section or the verdict. The verdict stays the last line."""
    lines = text.rstrip().splitlines()
    marks = headings(lines)
    code = fenced(lines) if marks is not None else {}  # a block left open would take in the verdict too
    marks = marks or []
    verdict = next((n for n in reversed(range(len(lines))) if n not in code and lines[n].startswith("VERDICT:")), len(lines))
    start = next((number for number, level, words in marks if level == 2 and words.lower() == title.lower()), None)
    if start is None:
        at = next((number for number, level, words in marks if level == 2 and words.lower() == before), verdict)
        at = next((first for first, last in folds(lines) if first < at < last), at)
        added = [f"## {title}", "", *added]
        if in_fold:
            added = [folded(fold_title(added)), "", *added, "", "</details>"]
    else:
        at = _section_end(lines, start, marks)
        at = min(at, verdict) if verdict > start else at
    head = "\n".join(lines[:at]).rstrip()
    return "\n".join([head, "", *added, "", *lines[at:]]).strip() + "\n"


def _section_end(lines: list[str], start: int, marks: list[tuple[int, int, str]]) -> int:
    """The line a section ends before: the next heading, or a mark of a fold."""
    stops = [number for number, level, _ in marks if level <= 2] + [number for fold in folds(lines) for number in fold]
    return min((number for number in stops if number > start), default=len(lines))


def _above_open_block(text: str) -> tuple[str, str]:
    """The text, and from it the section with a code block left open, as no section would show below that."""
    lines = text.split("\n")
    if headings(lines) is not None:
        return text, ""
    start = max(starts(lines), default=0)
    start = next((first for first, last in folds(lines) if first < start < last), start)
    return "\n".join(lines[:start]), "\n".join(lines[start:])


def _has_folds(text: str) -> bool:
    """Whether workshop wrote this description with a summary and folds, even where each section so far stays in the open."""
    return text.startswith("**What:**") or bool(folds(text.splitlines()))


def with_gaps(text: str, added: list[str], gone: Collection[str] = ()) -> str:
    """The text of a PR with these lines at the end of its `## Known gaps`, bar those it has, and with no line in `gone`. The rest stays as it was, line endings included."""
    has = {tagless(line.strip()) for line in section(text, "known gaps")}
    new = [line for line in dict.fromkeys(map(tagless, added)) if line.strip() not in has]
    gone = {*gone, *map(tagless, gone)}
    whole = text.replace("\r\n", "\n")
    left = "\n".join(line for line in whole.split("\n") if line not in gone)
    if not new and left == whole:
        return text
    if new:
        head, tail = _above_open_block(left)
        left = "\n".join([_into_section(head, "Known gaps", new, before="how to revert", in_fold=_has_folds(text)), *([tail] if tail else [])])
    return retitled(left, lambda name, _: name.lower() == "known gaps").replace("\n", "\r\n" if "\r\n" in text else "\n")


def with_own_lines(text: str, title: str, stale: Callable[[str], Any], added: list[str]) -> str:
    """The text of a PR where the section holds these lines in place of the stale ones, and goes once nothing is in it. The rest stays as it was, line endings included."""
    added = [tagless(line) for line in added]
    head, tail = _above_open_block(text.replace("\r\n", "\n"))
    if tail and set(added) <= set([*head.split("\n"), *tail.split("\n")]):
        return text
    lines = head.split("\n")
    marks = marked(lines)
    start = next((number for number, level, words in marks if level == 2 and words.lower() == title.lower()), len(lines))
    end = _section_end(lines, start, marks)
    body = lines[start + 1 : end]
    if [line.strip() for line in body if stale(line)] == added:
        return text
    kept = [line for line in body if not stale(line)]
    if any(line.strip() for line in kept) or added and start < len(lines):
        lines[start:end] = [lines[start], *kept]
    else:
        around = next((fold for fold in folds(lines) if end == fold[1] and not any(line.strip() for line in lines[fold[0] + 1 : start])), None)
        first, last = (around[0], max(_mark_lines(lines, around)) + 1) if around else (start, end)
        lines[first:last] = []
    bare = "\n".join(lines)
    done = _into_section(bare, title, added, before="how to revert", in_fold=_has_folds(text)) if added else bare
    done = retitled(done, lambda name, _: name.lower() == title.lower())
    return "\n".join([done, *([tail] if tail else [])]).replace("\n", "\r\n" if "\r\n" in text else "\n")


def review_report(text: str) -> dict[str, Any]:
    """A review's verdict, findings and risk, each empty where the report doesn't say."""
    return {"verdict": (verdicts(text) or [""])[-1], "findings": findings(text), "risk": risk_view(text)}


def with_needs_you(text: str, added: list[str]) -> str:
    """The report with these lines at the end of its `## Needs you` section, which it gains if there's none."""
    return _into_section(text, "Needs you", added)


def decisions(text: str) -> tuple[str, list[dict[str, str]]]:
    """How the asks fit together, and each ask, from the lines an agent writes for a person deciding. A repeated line starts the next one."""
    overview, found = "", []
    for line in section(text, "decision") or text.splitlines():
        if match := BRIEF_LINE.match(line.strip()):
            if match[1] == "Overview":
                overview = match[2].strip()
                continue
            if not found or match[1] in found[-1]:
                found.append({})
            found[-1][match[1]] = match[2].strip()
    return overview, found


def opens(path: Path) -> bool:
    """Whether a saved report can be read. An agent can leave a link in its place, whose target goes at any time."""
    return os.path.isfile(path) and os.access(path, os.R_OK)  # `Path.is_file` raises on a link into a locked folder


def stat_of(path: Path) -> os.stat_result:
    """The times of a saved report that is there, whether it opens or not. A link that leads nowhere has its own."""
    try:
        return path.stat()
    except OSError:
        return path.lstat()


def load_notes(path: Path) -> list[dict[str, Any]]:
    """The reviewer's notes. It writes this file by hand, so a bad one means no notes, not a stop."""
    try:
        notes = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(notes, list):
        return []
    return [n for n in notes if isinstance(n, dict) and isinstance(n.get("file"), str) and isinstance(n.get("line"), int) and n.get("note")]


def read_agent_file(path: Path) -> str | None:
    """The text of a file an agent writes, or None where there's none. Raises on all but a small regular file."""
    try:
        found = os.lstat(path)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(found.st_mode) or found.st_size > AGENT_FILE_LIMIT:
        raise ValueError(f"{path} isn't a regular file of at most {AGENT_FILE_LIMIT} bytes")
    # A swap for a link or a pipe after the check is neither followed nor waited on.
    with open(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), encoding="utf-8") as file:
        return file.read(AGENT_FILE_LIMIT)


def load_replies(path: Path) -> list[dict[str, Any]]:
    try:
        text = read_agent_file(path)
    except Exception:
        return []
    return parse_replies(text)


def parse_replies(text: str | None) -> list[dict[str, Any]]:
    try:
        replies = json.loads(text or "")
    except Exception:
        return []
    if not isinstance(replies, list):
        return []
    return [{**r, "comment": r.get("comment")} for r in replies if isinstance(r, dict) and isinstance(r.get("reply"), str) and r["reply"] and type(r.get("comment")) in (int, type(None))]


def needs_you(path: Path) -> list[int | None]:
    """The comments a reply left to you as asking for more than a reply. load_replies drops their empty replies."""
    try:
        replies = json.loads(read_agent_file(path) or "")
    except Exception:
        return []
    if not isinstance(replies, list):
        return []
    return [r.get("comment") for r in replies if isinstance(r, dict) and r.get("needs_you") is True and (r.get("comment") is None or isinstance(r.get("comment"), int))]


def place(notes: list[dict[str, Any]], files: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Splits notes into hunk comments and those with nowhere to go. Hunk refuses a note outside the diff, so those wait on the first changed line, and hunk-pr-push posts them as the PR-level comment."""
    ranges = {f["path"]: [h["newRange"] for h in f["hunks"] if h["newRange"][0] >= 1 and h["newRange"][0] <= h["newRange"][1]] for f in files}
    first = next(((path, found[0][0]) for path, found in ranges.items() if found), None)
    placed, outside = [], []
    for note in notes:
        if any(first <= note["line"] <= last for first, last in ranges.get(note["file"], [])):
            placed.append({"filePath": note["file"], "newLine": note["line"], "summary": note["note"], "author": "workshop"})
        elif first:
            where = next(iter(ranges.get(note["file"], [])), None)
            path, line = (note["file"], where[0]) if where else first
            placed.append({"filePath": path, "newLine": line, "summary": f"PR-level: {note['file']}:{note['line']} {note['note']}", "author": "pr-level"})
        else:
            outside.append(note)
    return placed, outside

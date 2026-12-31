"""A repo's glossary and ADRs, which it opts into with `decisions = true`: the shape a talk proposes them in, writing the agreed ones, and what later steps are told.

Not the standing decisions of workflow.md, which review.py and learn.py handle.
"""

import json
import re
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

from .sources import ORIGINAL_LINE, PREPARED, WorkItem

GLOSSARY = "docs/GLOSSARY.md"
ADRS = "docs/explanation/adr"
OLD_ADRS = "docs/adr"  # read, never written to
FOLDERS = (ADRS, OLD_ADRS)
INDEX = f"{ADRS}/index.md"
AGREED = "adrs.json"  # in workshop's state: what each work item's design talk was given a yes to
MAX_LINES = 25  # the talk is asked for about 20
FIELDS = ("Context", "Decision", "Alternatives", "Consequences")
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
ENTRY = re.compile(r"- \*\*([^*]+)\*\*: \S.*")
OPENING = re.compile(r"^[ \t]*```(?:glossary|adr)\b", re.MULTILINE)
BLOCK = re.compile(r"^```(glossary|adr)\b[ \t]*(.*?)[ \t]*\n(.*?)^```[ \t]*$", re.MULTILINE | re.DOTALL)
PROPOSALS = re.compile(r"^(?:### |h3\. )Glossary and ADRs[ \t]*$", re.MULTILINE)  # TALK's heading, as GitHub and Jira hold it
SIGN_OFF = re.compile(r"^(?:VERDICT|QUEUE|PR|OWNS|ESTIMATE|HANDOFF):")  # the sign-off acts on these, wherever they are in the report
PATHS = ("x-workshop-paths", "x-repo-docs-paths")
FRONT = re.compile(r"\A[\ufeff\s]*---[ \t]*\n(?:(.*?)^---[ \t]*$)?", re.MULTILINE | re.DOTALL)  # no group where it never closes
KEY = re.compile(r"""(["']?)([^\s"'#\[\]{},:-][^"'#:]*?)\1\s*:(?=\s|$)(.*)""")
QUOTED = r"""(?<![^\s,\[])(?:"(?:[^"\\]|\\.)*"|'(?:[^']|'')*')"""
BLOCK_ITEM = re.compile(r"^([ \t]*)-(?=\s)(?:[ \t\n]|#[^\n]*\n)*([|>][-+\d]*(?:[ \t]+#[^\n]*)?[ \t]*\n(?:[ \t]*\n)*(\1[ \t]+)(?=\S)[^\n]*(?:\n(?:\3[^\n]*|[ \t]*(?=\n|\Z)))*)", re.MULTILINE)
GLOSSARY_TOP = """---
type: Glossary
title: "Glossary"
description: "The words this repo uses, and what each one means here."
status: stable
---
"""

TALK = f"""

This repo keeps a glossary in `{GLOSSARY}` and short architecture decision records (ADRs) in `{ADRS}/`. Older ADRs can be in `{OLD_ADRS}/`. An ADR with `status: deprecated` in its frontmatter was replaced, so it doesn't hold. Read what's there before your first question, or your draft. Before you play the summary back, propose any new or changed glossary terms, and one ADR for each decision that will outlive this work item. Proposing none is fine. They're part of what they say yes to, so put them in your playback or draft, and leave out any they decline.

Write the agreed ones into your report under a `### Glossary and ADRs` heading, after the summary, as fenced blocks in exactly this shape. A block opened with three backticks and `glossary` holds one line for each term:

```glossary
- **Term**: what it means, in a sentence or two
```

One block for each ADR, opened with `adr` and a short name in lower case with hyphens, such as `adr keep-state-in-files`. Workshop numbers the file, and puts the title and paths in its frontmatter.

```adr short-name
# What was decided, as a title
Paths: the files, folders ending in `/`, or globs it applies to, separated by commas
Context: why it came up
Decision: what was chosen
Alternatives: what was dropped, and why
Consequences: what follows from it
```

Keep each ADR to about 20 lines, with no other heading in it. Leave the heading and blocks out where there's nothing."""


def _fields(body: str) -> dict[str, str]:
    parts = re.split(rf"^({'|'.join(FIELDS)}):", body, flags=re.MULTILINE)
    return {field: text.strip() for field, text in zip(parts[1::2], parts[2::2]) if text.strip()}


def _check_adr(slug: str, body: str) -> None:
    if not SLUG.fullmatch(slug):
        raise ValueError(f"an ADR is named {slug!r}, and its name is lower case words with hyphens, such as keep-state-in-files")
    lines = [line for line in body.splitlines() if line.strip()]
    if len(lines) > MAX_LINES:
        raise ValueError(f"the ADR {slug} has {len(lines)} lines, and about 20 is the most")
    if not lines or not re.fullmatch(r"# \S.*", lines[0]):
        raise ValueError(f"the ADR {slug} doesn't start with a `# title` line")
    if any(line.startswith("#") for line in lines[1:]):
        raise ValueError(f"the ADR {slug} has a heading besides its title")
    if len(lines) < 2 or not paths_of(lines[1]):
        raise ValueError(f"the ADR {slug} has no `Paths:` line under its title")
    said = _fields(body)
    if missing := next((field for field in FIELDS if field not in said), ""):
        raise ValueError(f"the ADR {slug} has no {missing}: line with text")


def proposed(report: str) -> tuple[dict[str, str], dict[str, str]]:
    """The glossary entries by term and the ADRs by name that a report proposes, or a ValueError saying what's wrong with them."""
    report = report.replace("\r\n", "\n")
    blocks = BLOCK.findall(report)
    if len(blocks) != len(OPENING.findall(report)):
        raise ValueError("a glossary or adr block isn't closed, or its fence is indented")
    terms: dict[str, str] = {}
    adrs: dict[str, str] = {}
    for kind, name, body in blocks:
        if acted := next((line for line in body.splitlines() if SIGN_OFF.match(line)), ""):
            raise ValueError(f"the line {acted!r} is in a {kind} block, and the sign-off would act on it")
        if kind == "adr":
            _check_adr(name, body)
            if name in adrs:
                raise ValueError(f"two ADRs are named {name}")
            adrs[name] = body.strip() + "\n"
            continue
        for line in (line.rstrip() for line in body.splitlines() if line.strip()):
            if not (entry := ENTRY.fullmatch(line)):
                raise ValueError(f"the glossary line {line!r} isn't `- **Term**: what it means`")
            if entry[1].casefold() in terms:
                raise ValueError(f"the glossary has {entry[1]} twice")
            terms[entry[1].casefold()] = line
    return terms, adrs


def entries(glossary: str) -> dict[str, str]:
    """A glossary file's entry lines by term."""
    return {found[1].casefold(): line.rstrip() for line in glossary.splitlines() if (found := ENTRY.fullmatch(line.rstrip()))}


def agreed(report: str, glossary: str) -> dict[str, Any]:
    """What to keep of a signed-off report: its proposals, and each changed term's line as the talk saw it. Empty where it proposed nothing."""
    terms, adrs = proposed(report)
    if not terms and not adrs:
        return {}
    now = entries(glossary)
    return {"terms": terms, "adrs": adrs, "was": {term: now[term] for term in terms if term in now}}


def _quoted(value: str | list[str]) -> str:
    """The value as JSON, which YAML reads the same once the characters YAML refuses or folds are escaped too."""
    return re.sub("[\x7f-\x9f\u2028\u2029\ufeff\ufffe\uffff]", lambda odd: f"\\u{ord(odd[0]):04x}", json.dumps(value, ensure_ascii=False))


def _page(body: str) -> str:
    """A checked ADR block as the file it's kept in."""
    lines = body.splitlines(keepends=True)
    title, paths = [at for at, line in enumerate(lines) if line.strip()][:2]
    front = {
        "type": "Decision",
        "title": _quoted(lines[title][2:].strip()),
        "description": _quoted(" ".join(_fields(body)["Decision"].split())),
        "status": "stable",
        PATHS[0]: _quoted(paths_of(lines[paths])),
    }
    # A blank line between the fields, or Markdown runs them into one paragraph.
    text = re.sub(rf"\n+(?=(?:{'|'.join(FIELDS)}):)", "\n\n", "".join(lines[paths + 1 :]).strip())
    return "---\n" + "".join(f"{key}: {value}\n" for key, value in front.items()) + f"---\n\n{text}\n"


def _add_to_index(index: Path, name: str, page: str) -> bool:
    """Adds the ADR's line to its folder's index, unless it has one. Says whether it did."""
    held = index.read_text(encoding="utf-8", errors="replace") if index.exists() else ""
    if re.search(rf"^\s*[*-]\s.*\]\((?:\./)?{re.escape(name)}\)", held, re.MULTILINE):
        return False
    adr = read(page)
    # The docs lint reads a link's text up to the first `]`.
    title = re.sub(r"[\[\]\\]", lambda found: f"&#{ord(found[0])};", adr["title"])
    with index.open("a", encoding="utf-8") as out:
        lead = "# Decision records\n\n" if not held else "" if held.endswith("\n") else "\n"
        out.write(f"{lead}* [{title}]({name}) - {adr['description']}\n")
    return True


def write(work: Path, record: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Writes the agreed text into the checkout: the glossary, new files directly under ADRS, and their lines in its index. Returns the files that hold it, and what was left for a person or the builder to settle."""
    # Checked again, as the record is a file on disk.
    terms, adrs = record["terms"], record["adrs"]
    for name, body in adrs.items():
        _check_adr(name, body)
    if not all(ENTRY.fullmatch(line) and "\n" not in line for line in terms.values()):
        raise ValueError("a glossary entry isn't in the agreed shape")
    glossary, folder = work / GLOSSARY, work / ADRS
    if linked := next((path for path in (work / "docs", glossary, folder.parent, folder, work / INDEX) if path.is_symlink()), None):
        raise ValueError(f"{linked.relative_to(work)} is a link, so writing through it could leave the repo's docs")
    written, left = [], []
    if terms:
        lines = glossary.read_text(encoding="utf-8").splitlines() if glossary.exists() else [*GLOSSARY_TOP.splitlines(), ""]
        at = {found[1].casefold(): place for place, line in enumerate(lines) if (found := ENTRY.fullmatch(line.rstrip()))}
        for term, line in terms.items():
            if term not in at:
                lines.append(line)
            elif lines[at[term]].rstrip() in (line, record["was"].get(term)):
                lines[at[term]] = line
            else:
                left.append(f"`{GLOSSARY}` has changed since the talk, so this agreed entry isn't in it: `{line}`. Reconcile the two, and say so under `## Departures`.")
        glossary.parent.mkdir(exist_ok=True)
        glossary.write_text("\n".join(lines) + "\n", encoding="utf-8")
        written.append(GLOSSARY)
    for name, body in adrs.items():
        page = _page(body)
        numbered = [(int(found[1]), found[2], path) for place in FOLDERS if (work / place).is_dir() for path in (work / place).iterdir() if (found := re.fullmatch(r"(\d+)-(.+)\.md", path.name))]
        there = [path for _, slug, path in numbered if slug == name]
        same = [path for path in there if path.read_text(encoding="utf-8", errors="replace") in (page, body)]
        left += [f"`{path.relative_to(work)}` is already there and differs from the agreed ADR {name}. Reconcile the two, and say so under `## Departures`." for path in there if path not in same]
        if not there:
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"{max((number for number, _, _ in numbered), default=0) + 1:04}-{name}.md"
            with path.open("x", encoding="utf-8") as out:
                out.write(page)
            written.append(f"{ADRS}/{path.name}")
            same = [path]
        # Also for one already there, as a write can stop between the ADR and its line.
        for path in same:
            if path.parent == folder and _add_to_index(work / INDEX, path.name, page) and INDEX not in written:
                written.append(INDEX)
    return written, left


def agreed_on(work_item: WorkItem) -> bool:
    """Whether the work item's own Design section holds agreed text. A part work item and a later work item carry another's design outside theirs."""
    parts = ORIGINAL_LINE.split(work_item.body.replace("\r\n", "\n"), maxsplit=1)
    if len(parts) != 2:
        return False
    split = PREPARED.split(parts[0])
    design = next((text for name, text in zip(split[2::3], split[3::3]) if name == "Design"), "")
    # Jira may cut a long section short, and then only the attachment has the blocks.
    return bool(PROPOSALS.search(design) or ("in the attachment design.md" in design and OPENING.search(work_item.design_file)))


SHAPE = f"An ADR's frontmatter holds `type: Decision`, `title`, `description`, `status: stable` and `{PATHS[0]}`, a list. Put the title, the description and each path in quotes. The Context, Decision, Alternatives and Consequences are the body, with no `# title` or `Paths:` line."

# What the builder is told where the talk ran but its saved copy isn't here, once a person has let the build go on.
UNSAVED = f"\n\nWorkshop has no saved copy of the glossary and ADRs agreed for this work item, so write them yourself from the `glossary` and `adr` blocks in the work item's design. Each term is its line in `{GLOSSARY}`. Each ADR is `{ADRS}/NNNN-<its name>.md`, with the number after the highest in that folder and `{OLD_ADRS}/`. {SHAPE} Add a line for it to `{INDEX}`: `* [title](file) - description`. A new glossary starts with frontmatter too, of `type: Glossary`, with a `title`, a `description` and `status: stable`. Change no other ADR, and list what you wrote under `## Departures`."


def builder_note(written: list[str], left: list[str]) -> str:
    """What the builder is told, so it neither writes the design's blocks again nor drops them."""
    note = f"\n\nThe work item's design may hold `glossary` and `adr` blocks. Workshop alone turns those into `{GLOSSARY}` and files under `{ADRS}/`, in the PR of the work item whose talk agreed them, so don't copy them into files yourself. {SHAPE}"
    if written:
        note += f" It has committed this work item's in {', '.join(f'`{path}`' for path in written)}: keep them as agreed, unless a review finding says otherwise."
    return "\n\n".join([note, *left])


def paths_of(line: str) -> list[str]:
    found = re.match(r"Paths:(.*)", line)
    return [path for part in found[1].split(",") if (path := part.strip().strip("`"))] if found else []


def _bare(raw: str, in_list: bool = False) -> str:
    """YAML text without its comments. In a `[...]` list, one can also start right after `[` or `,`."""
    before = r"[^\s\[,]" if in_list else r"\S"
    return re.sub(rf"({QUOTED})|(?<!{before})#[^\n]*", lambda found: found[1] or "", raw, flags=re.DOTALL).strip()


def _scalar(raw: str) -> str:
    """One YAML string, or a ValueError where it isn't one."""
    if block := re.match(r"\s*([|>])[-+\d]*(?:[ \t]+#[^\n]*)?[ \t]*\n(.*)", raw, re.DOTALL):
        first = re.search(r"^[ \t]*(?=\S)", block[2], re.MULTILINE)
        lines = re.sub(rf"^[ \t]{{0,{len(first[0]) if first else 0}}}", "", block[2], flags=re.MULTILINE).split("\n")
        return ("\n".join(lines) if block[1] == "|" else " ".join(line for line in lines if line.strip())).strip()
    text = _bare(raw)
    if re.fullmatch(QUOTED, text, re.DOTALL):
        text = re.sub(r"\s*\n\s*", " ", text)
        return json.loads(text, strict=False) if text[0] == '"' else text[1:-1].replace("''", "'")
    if text in ("", "~", "null"):
        return ""
    if re.match(r"""[\[\]{},&*!|>%@`"'#]|[-?:](?:\s|$)""", text) or re.search(r":(?:\s|$)", text):
        raise ValueError(f"{text!r} needs quotes")
    return re.sub(r"\s*\n\s*", " ", text)


def _list(raw: str) -> list[str]:
    """A YAML list of strings, on one line or with a line for each, or a ValueError where it isn't one."""
    text = _bare(BLOCK_ITEM.sub(lambda item: f"{item[1]}- {_quoted(_scalar(item[2]))}", raw))
    if text.startswith("["):
        text = _bare(raw, in_list=True)
    if text in ("", "~", "null"):
        return []
    if text[0] == "[" and text[-1] == "]":
        items = re.findall(rf"(?:{QUOTED}|[^,])+", text[1:-1], re.DOTALL)
        if any(re.search(r"[\[\]{}]", item) for item in items if not re.fullmatch(QUOTED, item.strip(), re.DOTALL)):
            raise ValueError(f"{text!r} has a bracket outside quotes")
    else:
        first, *items = re.split(r"^[ \t]*-(?=\s|$)", text, flags=re.MULTILINE)
        if first or not items:
            raise ValueError(f"{text!r} isn't a list")
    if any(re.search(r"""[\s,\[]["']""", item) for item in map(str.strip, items) if not re.fullmatch(QUOTED, item, re.DOTALL)):
        raise ValueError(f"{text!r} has a quote inside a plain path")
    return [item for item in map(_scalar, items) if item]


def read(text: str) -> dict[str, Any]:
    """An ADR's title, description, status and paths, from its frontmatter or as the old format has them. `unread` where its frontmatter can't be read."""
    text = text.replace("\r\n", "\n")
    front = FRONT.match(text)
    body = text[front.end() :] if front and front[1] is not None else text
    heading = re.search(r"^# (.+?)\s*$", body, re.MULTILINE)
    old = {"title": heading[1] if heading else "", "paths": next((found for line in text.splitlines() if (found := paths_of(line))), [])}
    adr = {"description": "", "status": "", "unread": False} | old
    if not front:
        return adr
    entries: list[list[str]] = []
    ended = False  # a comment at the left edge has ended a `|` or `>` value
    after_left_comment = False  # with only comments and blank lines since
    for line in (front[1] or "").split("\n"):
        if key := KEY.match(line):
            entries.append([key[2], key[3]])
            ended = after_left_comment = False
        elif line.startswith("#"):
            ended = bool(entries) and entries[-1][1].lstrip().startswith(("|", ">"))
            after_left_comment = True
        elif _bare(line) and (ended or not (entries and re.match(r"\s|-(?:\s|$)|\]", line))):
            adr["unread"] = True
        elif entries and not ended and not (after_left_comment and line.lstrip().startswith("#")):
            entries[-1][1] += f"\n{line}"
            after_left_comment = after_left_comment and not line.strip()
    keys = [key for key, _ in entries]
    own = [key for key in PATHS if key in keys]
    if own:
        adr |= {"title": "", "paths": []}
    adr["unread"] |= front[1] is None
    for key, raw in entries:
        if key not in ("title", "description", "status", *PATHS):
            continue
        try:
            if keys.count(key) > 1:
                raise ValueError(f"{key} is there twice")
            if key in PATHS:
                adr["paths"] = adr["paths"] + _list(raw)
            elif own or key != "title":
                adr[key] = _scalar(raw)
            else:
                adr["title"] = old["title"] or _scalar(raw)  # an old-format ADR goes by its heading
        except ValueError:
            adr["unread"] = True
    return adr | {"title": adr["title"] or old["title"]}


def index(files: dict[str, str], changed: list[str] | None = None) -> list[str]:
    """A line for each ADR that holds: its file, title and paths. With the change's files given, only those whose paths overlap them, and those it can't tell of."""
    lines = []
    for path, text in sorted(files.items()):
        adr = read(text)
        if adr["status"] == "deprecated" or Path(path).name in ("index.md", "log.md"):
            continue
        applies = adr["paths"]
        # In the new folder a page has frontmatter, so one with neither that nor a `Paths:` line is broken.
        unread = adr["unread"] or (path.startswith(f"{ADRS}/") and not applies and not FRONT.match(text))
        if changed is None or unread or any(fnmatchcase(file, one) or file.startswith(f"{one.rstrip('/')}/") for file in changed for one in applies):
            note = ". Workshop can't read its frontmatter, so read the file to see whether it holds and what it applies to" if unread else ""
            line = f"- `{path}`: {adr['title'] or 'no title'}. Paths: {', '.join(applies) or 'none named'}{note}"
            lines.append(re.sub(r"\s*\n\s*", " ", line))
    return lines


def reading(glossary: str, listed: list[str], ref: str, reviewing: bool, light: bool = False) -> str:
    """What `tasks` and `ai-review` are told to read, or nothing where the repo has neither yet."""
    if not glossary and not listed:
        return ""
    text = "\n\nThis repo keeps a glossary and architecture decision records (ADRs)."
    if glossary:
        text += f" The glossary is in `{glossary}`: read it, and use its terms."
    if listed:
        kept = "These ADRs name paths this change touches" if reviewing else "These are the ADRs and the paths each applies to"
        text += f" {kept}. Read {'each' if reviewing else 'those that touch what you plan to change'} with `git show {ref}:<file>`:\n\n" + "\n".join(listed)
        if reviewing:
            kind = "`note` on its own" if light else "`blocking` finding"
            text += f"\n\nA change that contradicts one of these ADRs is a {kind}, unless the work item's signed-off `## Design` agreed to replace that decision. The change's own edits to an ADR are part of the diff you review, and don't excuse it."
        else:
            text += "\n\nPlan within them, and name each one that applies in the task list."
    return text

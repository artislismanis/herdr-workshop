"""Workshop checks each finding a reviewer calls `pre-existing`, by its `Breaks:` line, its test or `git blame`: pre_existing.md."""

import json
import re
from pathlib import Path
from typing import Any

from .. import findings as ledger, followups, hidden
from ..engine import Engine
from ..engine_base import STOPS, _review_record, _sorts_findings, next_number
from ..engine_finding_tests import record_key, side_of
from ..engine_steps import SECURITY_NOTE
from ..events import ID, Event, Field
from ..pipeline import is_security
from ..proof import cannot_run, finding_tests
from ..review import as_kind, fenced, finding_blocks, findings, opens, review_report, with_own_lines
from ..store import Run
from . import private_faults

SPAN = r"\d+(?:[-–]\d+)?(?![\w%]|[.–-]\d)"
JOIN = r"(?: *[,;] *(?:and +)?| +and +)"
LIST = rf"{SPAN}(?:{JOIN}{SPAN})*"
ENDED = r"(?=[.;)]|\s*\Z| +and +`?[^\s`]*:\d)"
READ = re.compile(rf"`[^`\n]+:{LIST}`|(?:{ledger.NAMED.pattern.removesuffix(r'\d+')}|(?<![^\s`(]):)(?:{LIST}{ENDED}|{SPAN})|\b[Ll]ines? {SPAN}(?! (?:of|in)\b)")
NUMBER = re.compile(r"(?<![^\s`(])\d+(?:\.\d+)+\b|(\b_*L?\d+(?:st|nd|rd|th)?_*\b)")  # a decimal is no line, so only the group counts
RANGE = re.compile(r"((?<![^\s`(])([^\s`(]*):\d+)`?(?: to |[-–])`?\2?:(?=\d)|(\b[Ll]ines \d+) to (?=\d)")
FILE = re.compile(r"(?<![\w.@+/-])[\w.@+/-]*\w\.[a-z]\w*")
BETWEEN = re.compile(rf"(?<=[\d`]){JOIN}")
PLACE = re.compile(r"(.+?):(\d+)(?:[-–](\d+))?")
OLD, TOUCHED, UNCHECKED = "old", "touched", "unchecked"
BY = BY_TEST, BY_LINE, BY_PUBLIC = "by_test", "by_line", "by_public"  # the last is on answers from before the private list
APART = FAULTS, LISTED, UNBLAMED, UNSAVED = "faults", "listed", "unblamed", "unsaved"
# The words of a prompt that say it asks for the line. A prompt sent before it did must turn nothing on a missing one.
ASKED = "Workshop reads the `Breaks:` line, and turns a `pre-existing` finding that lacks it into `blocking`."
LABEL = r"\s*(?:[-*+]\s+|\d+[.)]\s+)?[*_`]*(?:{})[*_`]*\s*:"
BREAKS = re.compile(LABEL.format("Breaks") + r"(.*)", re.IGNORECASE)
LABELLED = re.compile(LABEL.format("Breaks|Test|Files"), re.IGNORECASE)
UNTITLED = "its title is left out, as this repo is public and the work item isn't an issue here"
CLOSES = re.compile(r"\b(?:(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\b:?\s+)+(?=\S*(?:#|/issues/|GH-)\d)", re.IGNORECASE)


def places(finding: dict[str, str], block: str) -> list[str]:
    """What the heading gives as its place, or else each line in the text, with its file. Any number left over comes last, as text no look can read: pre_existing.md."""
    text = RANGE.sub(lambda at: f"{at[1] or at[3]}-", finding["location"] or block)
    if finding["location"]:
        return _with_files(text, "")[0]
    named, path, end = [], "", 0
    for match in READ.finditer(text):
        since = FILE.findall(re.split(r"\.\s|\n", text[end : match.start()])[-1])
        found, path = _with_files(re.sub(r"^[Ll]ines? ", "", match[0]), since[-1] if since else path)
        named, end = named + found, match.end()
    left = ", ".join(filter(None, NUMBER.findall(READ.sub("|", text))))
    return [*named, left] if named and left else named


def _with_files(text: str, path: str) -> tuple[list[str], str]:
    """Each place in a list, where a line alone takes the file before it, and the last file."""
    named = []
    for part in (part.strip(" `") for part in BETWEEN.split(text)):
        if at := PLACE.fullmatch(part):
            path = at[1]
        named.append(f"{path}:{part.removeprefix(':')}" if path and re.fullmatch(f":?{SPAN}", part) else part)
    return named, path


def asked(engine: Engine, run: Run, step: dict[str, Any]) -> bool:
    """Whether the prompt this round was sent asks for the `Breaks:` line."""
    if "id" not in step:
        return False
    sent = engine.store.files(run) / f"prompt-{step['id']}-{engine._round(run, step)}.md"
    return sent.exists() and ASKED in sent.read_text(encoding="utf-8")


def checked(engine: Engine, run: Run, step: dict[str, Any], text: str, saved: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    """The report with each `pre-existing` finding that doesn't stand as `blocking`, and the answers not yet in `saved`. One turned stays so for the round, whatever the reviewer writes over it. One with a work item stays until its `Breaks:` line names something."""
    old = [] if run.reviewing else [f for f in findings(text) or [] if f["kind"] == "pre-existing"]
    if not old:
        return text, []
    blocks, new, why, notes = finding_blocks(text), [], {}, {}
    asks, public = asked(engine, run, step), _exposed(run, step, old)
    known = {(d["id"], d["summary"], d["lines"]): d for d in saved if "lines" in d}
    settled = {(d["id"], d["summary"]): d for d in known.values() if d["said"] or d["lines"] in BY or d.get(LISTED)}
    for finding in old:
        name = finding["id"], finding["summary"]
        answer = settled.get(name)
        if answer and not answer["said"] and asks and _breaks(blocks[finding["id"]]):
            answer = None  # a work item or an entry gives way to the line, whichever turn it came in
        answer = answer or dict(zip(("id", "summary"), name)) | _decided(engine, run, step, finding, blocks[finding["id"]], saved, asks, public)
        if answer["said"]:
            why[finding["id"]] = answer["said"]
        elif answer.get("note"):
            notes[finding["id"]] = answer["note"]
        if (*name, answer["lines"]) not in known:
            new.append(answer)
    text = as_kind(text, notes, "pre-existing", "pre-existing") if notes else text
    return as_kind(text, why, "pre-existing", "blocking") if why else text, new


def _exposed(run: Run, step: dict[str, Any], old: list[dict[str, str]]) -> bool:
    """Whether a security fault here can be read by anyone."""
    return any(_is_fault(step, finding) for finding in old) and _public(run)


def _public(run: Run) -> bool:
    """A repo that won't say counts as public."""
    try:
        return followups.public(run)
    except (*STOPS, TypeError, AttributeError):
        return True


def _is_fault(step: dict[str, Any], finding: dict[str, str]) -> bool:
    return is_security(step) or bool(SECURITY_NOTE.match(finding["summary"]))


def apart(run: Run, step: dict[str, Any], found: list[dict[str, str]]) -> set[str]:
    """The ids of the old security faults in a public repo, which go to no work item."""
    old = [f for f in found if f["kind"] == "pre-existing" and _is_fault(step, f)]
    return {f["id"] for f in old} if not run.reviewing and _exposed(run, step, old) else set()


def holds_fault(run: Run, text: str) -> bool:
    """Whether this report of the current step has an old security fault that its check takes out."""
    step = run.current
    return bool(step and _sorts_findings(step) and apart(run, step, findings(text) or []))


def withheld(engine: Engine, run: Run) -> bool:
    """Whether the words of this step stay here, as they can name an old security fault. A question can come before the report that would rule one out."""
    step = run.current
    if not step or step["id"] in run.quiet:
        return bool(step)
    if run.reviewing or not _sorts_findings(step):
        return False
    report = engine._report(run, step)
    text = report.read_text(encoding="utf-8", errors="replace") if opens(report) else ""
    return engine._ask_file(run).exists() and _public(run) if findings(text) is None else holds_fault(run, text)


def _list(engine: Engine, run: Run, step: dict[str, Any], finding: dict[str, str], whole: str, block: str, saved: list[dict[str, Any]]) -> None:
    """Puts the finding on the private list, with its test whether or not that ran. Raises where it can't."""
    tested = _run_of(saved, finding)
    if not tested and (named := finding_tests(f"## Findings\n\n{whole}\n", "pre-existing").get(finding["id"])):
        tested = {"test": named[0], "files": engine._copies(run, record_key(step, finding["id"]), named[1])[0]}
    fault = {
        "step": step["id"],
        "summary": finding["summary"],
        "place": finding["location"] or ", ".join(places(finding, block)),
        "text": "\n".join(block.splitlines()[1:]).strip(),
        "test": tested.get("test", ""),
        "files": {path: text for path, text in tested.get("files", {}).items() if text is not None},
    }
    private_faults.save(engine, run, fault, lambda known: engine._judge(run, step, "same-finding.md", old=known, new=block)[0] == "SAME")
    if step["id"] not in run.quiet:
        run.quiet.append(step["id"])
        engine.save(run)


def hush(engine: Engine, run: Run, step: dict[str, Any]) -> None:
    """Takes each finding with an entry out of the report of a reviewer in `run.quiet`, and the reviewer's free text. One written back as a `note` goes too, and one that sends work back stays."""
    report = engine._report(run, step)
    if step.get("id") not in run.quiet or not report.exists():
        return
    text = report.read_text(encoding="utf-8", errors="replace")
    there = findings(text) or []
    held = {(d["id"], d["summary"]) for d in private_faults.record(engine, run, step) if d.get(LISTED)}
    ids, words = {id for id, _ in held}, {summary for _, summary in held}
    notes = [f for f in there if f["kind"] == "note"]
    words |= private_faults.summaries(engine.store, run.repo) if notes else set()
    gone = ids - {f["id"] for f in there} | {f["id"] for f in there if f["kind"] == "pre-existing" and (f["id"], f["summary"]) in held}
    gone |= {f["id"] for f in notes if f["id"] in ids or f["summary"] in words}
    if (left := private_faults.quiet(engine, run, step, text, gone)) != text:
        report.write_text(left, encoding="utf-8")


def put_by(engine: Engine, run: Run, step: dict[str, Any]) -> None:
    """Lists the old security faults no check has read, as others read a report from here on. Where that fails, the report gets a name that nothing reads. Its line notes go too."""
    report = engine._report(run, step)
    if run.reviewing or not _sorts_findings(step) or not opens(report):
        return
    text = report.read_text(encoding="utf-8", errors="replace")
    saved = private_faults.record(engine, run, step)
    answered = {(d["id"], d["summary"]) for d in saved if "lines" in d}
    unread = [f for f in findings(text) or [] if (f["id"], f["summary"]) not in answered]
    gone, blocks = apart(run, step, unread), finding_blocks(text)
    try:
        for finding in (f for f in unread if f["id"] in gone):
            _list(engine, run, step, finding, blocks[finding["id"]], _bare(blocks[finding["id"]], saved), saved)
        if gone:
            report.write_text(private_faults.quiet(engine, run, step, text, gone), encoding="utf-8")
        hush(engine, run, step)
    except (*STOPS, TypeError, AttributeError) as failed:
        there = (re.search(r"\.(\d+)\.unsaved$", path.name) for path in report.parent.glob(f"{report.name}.*.unsaved"))
        kept = report.rename(report.with_name(f"{report.name}.{next_number(int(found[1]) for found in there if found)}.unsaved"))
        private_faults.clear_notes(engine, run, step)
        engine.store.event(run, "check_failed", reason=f"private list: {failed} The report is in {kept}.")


def _bare(block: str, saved: list[dict[str, Any]]) -> str:
    """The finding without its labelled lines, or workshop's own from an earlier turn."""
    ours = {d.get("note") for d in saved} - {None, ""}  # whole, as a reviewer can start a line with the same words
    return "\n".join(line for line in block.splitlines() if line not in ours and not LABELLED.match(line))


def _breaks(block: str) -> str:
    """Why the `Breaks:` line of a finding has it block. Nothing where it says `none`."""
    lines = block.splitlines()
    code = fenced(lines)
    said = [match[1] for number, line in enumerate(lines) if number not in code and (match := BREAKS.match(line))]
    if len(said) != 1:
        return "it has more than one `Breaks:` line" if said else "it has no `Breaks:` line"
    words = said[0].strip("*_`. \t")
    return "" if words.lower() == "none" else f"its `Breaks:` line says {words}" if words else "its `Breaks:` line is empty"


def _decided(engine: Engine, run: Run, step: dict[str, Any], finding: dict[str, str], block: str, saved: list[dict[str, Any]], asks: bool, public: bool) -> dict[str, Any]:
    """What decided on a finding, and what it is told under its heading: `said` where it blocks, or `note` where it keeps its label. The order is in pre_existing.md."""
    fault, whole, note = public and _is_fault(step, finding), block, ""

    def answer(lines: str, why: str = "", note: str = "", failed: str = "", **more: Any) -> dict[str, Any]:
        said = f"Workshop turned this from `pre-existing` into `blocking`, as {why}." if why else ""
        return {"lines": lines, "said": said, "note": note, "failed": failed} | ({FAULTS: True} | more if fault else {})

    def stays(lines: str) -> dict[str, Any]:
        try:
            _list(engine, run, step, finding, whole, block, saved)
        except (*STOPS, TypeError, AttributeError) as failed:
            return answer(lines, "it is a security fault and workshop can't save it", failed=f"private list: {failed}", **{UNSAVED: True})
        return answer(lines, **{LISTED: True})

    if asks:
        if why := _breaks(block):
            return answer(BY_LINE, why)
        block = _bare(block, saved)
        if not fault and (work_item := _work_item(engine, run, step, finding, block)):
            return answer(BY_TEST, note=f"Workshop has {work_item['link']} for this, so it keeps its label.")
        shown, note = _shown(engine, run, step, finding, block, saved)
        if shown == "new":
            return answer(BY_TEST, note)
        if shown == "old" and fault:
            return stays(BY_TEST)
        if shown == "old":
            place, test = finding["location"] or ", ".join(places(finding, block)), _run_of(saved, finding)
            try:
                work_item = followups.file_old(engine, run, step, finding, place, "\n".join(block.splitlines()[1:]).strip(), test["test"], test["files"])
            except (*STOPS, TypeError, AttributeError) as failed:
                return answer(BY_TEST, f"its test fails where the branch began too, and workshop has no work item for it: {failed}", failed=f"no work item: {failed}")
            return answer(BY_TEST, note=f"Workshop has {work_item['link']} for this, as its test fails where the branch began too.")
    lines, touched, failed = _look(engine, run, places(finding, block), whole_branch=fault)
    if fault and lines == UNCHECKED:
        return answer(lines, "it is a security fault and workshop can't check whether its lines are old", failed=failed, **{UNBLAMED: True})
    if fault and lines == OLD:
        return stays(lines)
    return answer(lines, f"the branch changed {', '.join(f'`{place}`' for place in touched)}" if touched else "", note, failed)


def _work_item(engine: Engine, run: Run, step: dict[str, Any], finding: dict[str, str], block: str) -> dict[str, Any] | None:
    """The work item an earlier look has for this finding. One in other words takes a judge, as a reviewer can use an id again."""
    key = ledger.key(step["id"], finding["id"])
    held = [d for d in followups.old_faults(engine, run) if d["finding"] == key]
    return next((d for d in reversed(held) if d["summary"] == finding["summary"] or engine._judge(run, step, "same-finding.md", old=d["summary"], new=block)[0] == "SAME"), None)


def _run_of(saved: list[dict[str, Any]], finding: dict[str, str]) -> dict[str, Any]:
    return next((d for d in reversed(saved) if "test" in d and (d["id"], d["summary"]) == (finding["id"], finding["summary"])), {})


def _shown(engine: Engine, run: Run, step: dict[str, Any], finding: dict[str, str], block: str, saved: list[dict[str, Any]]) -> tuple[str, str]:
    """What the runs of its test show, `old`, `new` or nothing, with the words for the report."""
    tested = _run_of(saved, finding)
    if not tested:
        return "", ""
    if tested["problem"]:
        return "", f"Workshop didn't run its test, as {tested['problem'].rstrip('.')}."
    base, head = tested["base"], tested.get("head", {})
    if base["cannot"]:
        return "", f"Workshop's run of its test where the branch began shows nothing, as {base['cannot']}."
    if not head:  # `begins` stops between the two runs where the review left changes
        return "", "Workshop didn't run its test on the branch, as the files or the commits of the branch changed."
    if head["result"] == "0":
        return "", "Workshop ran its test, which passes on the branch, so it shows no fault there."
    if base["result"] == "0":
        return "new", "its test passes where the branch began and fails on the branch"
    if "judged" not in tested:
        tested["judged"] = engine._judge(run, step, "same-reason.md", finding=block, test="\n\n".join(tested["files"].values()), base=base["report"], branch=head["report"])
    word, reason = tested["judged"]
    return ("old", "") if word == "SAME" else ("", f"Workshop ran its test, which fails on both sides, but not clearly for this reason: {reason}")


def begins(engine: Engine, run: Run, step: dict[str, Any]) -> bool:
    """Whether a finding's test was started, first where the branch began and then on the branch. The reviewer's turn has ended."""
    report = engine._report(run, step)
    if run.reviewing or not _sorts_findings(step) or not report.exists() or not engine._wants_tests(run) or not asked(engine, run, step):
        return False
    text = report.read_text(encoding="utf-8", errors="replace")
    named = finding_tests(text, "pre-existing")
    if not named or review_report(text)["verdict"] not in step["verdict"]:
        return False
    path, saved = _review_record(engine.store.files(run), step)
    answered = {(d["id"], d["summary"]) for d in saved if "reason" in d or "lines" in d}
    blocks = finding_blocks(text)
    due = [f for f in findings(text) or [] if f["id"] in named and (f["id"], f["summary"]) not in answered and not _breaks(blocks[f["id"]])]
    faults = apart(run, step, due)
    due = [f for f in due if f["id"] in faults or not _work_item(engine, run, step, f, blocks[f["id"]])]
    if not due or step.get("read_only") and engine._kept_edits(run, step) and (engine._owned(run) or not _only_new_files(engine, run)):
        return False
    started: list[bool] = []
    engine._guarded(run, lambda: started.append(any(_started(engine, run, step, f, *named[f["id"]], saved, path) for f in due)))
    return started[0]


def _only_new_files(engine: Engine, run: Run) -> bool:
    """Whether new files are all that differs from what the review read. A run puts them back as it found them."""
    work, before = Path(run.worktree), set(run.baseline)
    now = set(engine.tools.changes(work))
    return engine.tools.head(work) == run.read_head and before <= now and all(line.startswith(("??", "A ")) for line in now - before)


def _started(engine: Engine, run: Run, step: dict[str, Any], finding: dict[str, str], test: str, paths: list[str], saved: list[dict[str, Any]], path: Path) -> bool:
    """Starts the next run a finding's test needs, if it needs one."""
    work, key = Path(run.worktree), record_key(step, finding["id"])
    engine._restore_proof(run)
    if not (tested := _run_of(saved, finding)):
        copies, problem = engine._copies(run, key, paths)
        tested = {"id": finding["id"], "summary": finding["summary"], "test": test, "files": copies, "problem": problem}
        saved.append(tested)
    side = "" if tested["problem"] else "base" if "base" not in tested else "head" if "head" not in tested and not tested["base"]["cannot"] else ""
    if side:
        run.proof_tree = engine.tools.proof_snapshot(work)
        fork = engine.tools.fork_point(work, run.base)
        there = [name for name in tested["files"] if side == "base" and any(engine.tools.file_at(work, tree, name) is not None for tree in (fork, run.proof_tree))]
        laid = engine.tools.with_files(work, fork if side == "base" else run.proof_tree, tested["files"])
        if there or (there := engine.tools.in_the_way(work, run.proof_tree, laid)):
            tested["problem"], side = f"{', '.join(there)} is there already, and a finding's test is a new file", ""
    path.write_text(json.dumps(saved), encoding="utf-8")
    if not side:
        return False
    run.proof_base, run.proof_laid, run.proof_test = laid, True, tested["test"]
    engine.save(run)  # before a file moves, so a tick killed here still puts them back
    engine.tools.lay_tree(work, run.proof_tree, laid)
    engine._run_test(run, _proof_step(run), f"old-{side}-{side_of(key)}", run.proof_test)
    return True


def _proof_step(run: Run) -> dict[str, Any]:
    """For its time limit, as the review's own is an agent's."""
    return next((s for s in run.pipeline["steps"] if s["kind"] == "proof"), {})


def ran(engine: Engine, run: Run, step: dict[str, Any]) -> bool:
    """Whether the test now running has ended. Its result is saved, and the step is back where its agent left it."""
    phase, since, ended = run.phase, run.started_at, []
    engine._guarded(run, lambda: ended.append(engine._test_ended(run, _proof_step(run))))
    if not (result := ended[0]):
        return False
    now = engine.clock()
    run.deadline_from += now - since if run.deadline_from else 0  # the tests' time isn't the agent's
    run.phase, run.started_at, run.line_seen = "prompted", now, now
    engine.save(run)  # before the record is read, so a fault there or a killed tick leaves the turn to be looked at
    path, saved = _review_record(engine.store.files(run), step)
    side, _, name = phase.removeprefix("proof-old-").partition("-")
    log = hidden.command_file(engine.store.files(run), phase, "log")
    output = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
    tested = next((d for d in reversed(saved) if "test" in d and not d["problem"] and side_of(record_key(step, d["id"])) == name), None)
    if tested is None:
        raise ValueError(f"{path} lacks the test that ran. A retry starts a new one.")
    tested[side] = {"result": result, "cannot": "" if result == "0" else cannot_run(result, output), "report": engine._run_report(run, phase.removeprefix("proof-"), result, "Where the branch began" if side == "base" else "The branch")}
    path.write_text(json.dumps(saved), encoding="utf-8")
    return True


def work_items(engine: Engine, run: Run, step: dict[str, Any]) -> dict[str, str]:
    """By id, what the handover says in place of `candidate follow-up` for a finding with a work item."""
    return {d["id"]: f"pre-existing, in {d['link']}" for d in followups.old_faults(engine, run) if d["step"] == step["id"]}


def lines(engine: Engine, run: Run) -> dict[str, str]:
    """A line of the PR text for each work item, by the start that marks it as workshop's. No word in it has GitHub close the work item."""
    return {start: f"{start} {CLOSES.sub('', d['title']) or UNTITLED}" for d in followups.old_faults(engine, run) if (start := f"- {d['link']}:")}


def with_lines(text: str, found: dict[str, str]) -> str:
    return with_own_lines(text, "Old faults", lambda line: line.strip().startswith(tuple(found)), list(found.values())) if found else text


def _look(engine: Engine, run: Run, named: list[str], whole_branch: bool = False) -> tuple[str, list[str], str]:
    """Whether the lines are old, touched or not checked, the first touched line of each place, and why a look failed. `whole_branch` counts the earlier commits of an open PR too."""
    work, touched, failed, unread = Path(run.worktree), [], "", not named
    for place in named:
        changed = None
        if at := PLACE.fullmatch(place):
            try:
                since = engine.tools.fork_point(work, run.base) if whole_branch else engine._judged_from(run)
                changed = engine.tools.blamed(work, since, at[1], int(at[2]), int(at[3] or at[2]))
            except STOPS as broke:
                failed = str(broke)
        if changed:
            touched.append(f"{at[1]}:{changed[0]}")
        unread = unread or changed is None
    return TOUCHED if touched else UNCHECKED if unread else OLD, touched, failed


def log(engine: Engine, run: Run, step: dict[str, Any], new: list[dict[str, Any]]) -> None:
    old, touched, unchecked, by_test, by_line, by_public = ([d["id"] for d in new if d["lines"] == lines] for lines in (OLD, TOUCHED, UNCHECKED, *BY))
    faults, listed, unblamed, unsaved = ([d["id"] for d in new if d.get(mark)] for mark in APART)
    engine.store.event(run, "blamed", step=step["id"], old=old, touched=touched, unchecked=unchecked, by_test=by_test, by_line=by_line, by_public=by_public, faults=faults, listed=listed, unblamed=unblamed, unsaved=unsaved)
    for reason in dict.fromkeys(d["failed"] for d in new if d["failed"]):
        engine.store.event(run, "check_failed", reason=f"pre-existing finding: {reason}")


def turned(saved: list[dict[str, Any]]) -> dict[tuple[str, str], str]:
    """What workshop said of each finding it made `blocking` this round, by id and summary."""
    return {(d["id"], d["summary"]): d["said"] for d in saved if "lines" in d and d["said"]}


def handover(engine: Engine, run: Run, events: list[dict[str, Any]]) -> list[str]:
    """A line for each finding still `pre-existing` on the reviewer's word alone, and for each of `ai-review` that has a work item. Those of `security` are in its own lines."""
    last: dict[tuple[str, str], str] = {}
    for event in events:
        if event["type"] == "claimed":
            last = {}
        elif event["type"] == "blamed":
            last |= {(event["step"], id): lines for lines in (OLD, TOUCHED, UNCHECKED, *BY) for id in event.get(lines, ())}
    filed = {ledger.key(d["step"], d["id"]): d for d in followups.old_faults(engine, run) if d["step"] != "security"}
    if UNCHECKED not in last.values() and not filed:
        return []
    ledgered = ledger.load(engine.store.files(run) / ledger.FILE)
    known = ledgered.values()
    held = [f"{d['step']} {d['id']} pre-existing, in {d['link']}: {d['summary']}" for key, d in filed.items() if ledgered.get(key, {}).get("kind") == "pre-existing"]
    return held + [f"{e['step']} {e['id']} pre-existing, but workshop could not check its lines: {e['summary']}" for e in known if e["kind"] == "pre-existing" and e["outcome"] in ("", "open") and last.get((e["step"], e["id"])) == UNCHECKED]


EVENTS = {
    "blamed": Event(
        "2026-12-24",
        "Workshop checked the findings a review calls `pre-existing`. The list a finding is in says what decided on it, and the first three are the answers of `git blame`. Once a finding and answer in each round.",
        {
            "step": Field("the step's id", mark=ID),
            OLD: Field("the ids whose lines all predate the branch", mark=ID),
            TOUCHED: Field("the ids on a line the branch changed, which became `blocking`", mark=ID),
            UNCHECKED: Field("the ids whose lines workshop couldn't check, which keep their kind", mark=ID),
        },
        {
            BY_TEST: Field("the ids their test decided, or a work item from an earlier round", "2026-12-25", mark=ID),
            BY_LINE: Field("the ids their `Breaks:` line turned `blocking`", "2026-12-25", mark=ID),
            BY_PUBLIC: Field("the ids of the security faults that became `blocking`, as the repo is public. Empty on a check since 28 December 2026", "2026-12-25", mark=ID),
            FAULTS: Field("the ids of the old security faults in a public repo. Each is in one of the lists above too. This field and the next three stay on this machine", "2026-12-28"),
            LISTED: Field("those that got an entry on the private list, so they sent nothing back", "2026-12-28"),
            UNBLAMED: Field("those that became `blocking` as `git blame` couldn't check them", "2026-12-28"),
            UNSAVED: Field("those that became `blocking` as workshop couldn't save them", "2026-12-28"),
        },
    )
}

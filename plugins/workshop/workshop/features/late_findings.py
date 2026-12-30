"""Puts what a second AI review found, and what a reply run did about it, on the PR in one comment. Posts the PR text that run drafted, where the tick may: late_findings.md."""

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..engine import STOPS, Engine
from ..engine_base import DENIED_TEXT, LATE_FINDINGS, PR_BODY
from ..engine_steps import SECURITY_NOTE
from ..followups import private_in
from ..merging import review_due, worked_since
from ..pr_folds import fold_new
from ..review import finding_blocks, findings, read_agent_file
from ..said import PERSON, PRINCIPAL
from ..store import Run
from ..without_me import merge_check

WHO = {PERSON: "The person", PRINCIPAL: "The Principal"}
MOST = 300  # characters of a summary or a reason, as each is one sentence
NAMES_NOBODY = re.compile(r"(?<![\w~])~/|@(?=v?\d+(?:\.\d+){1,2}(?![\w-]|\.\w))")  # four numbers are an IP address: late_findings.md


def answers(path: Path) -> dict[str, dict[str, Any]]:
    """What the agent wrote for each finding, by id. A bad file or entry reads as no answer, which the comment then says."""
    try:
        said = json.loads(read_agent_file(path) or "[]")
    except (*STOPS, RecursionError):
        return {}
    return {str(one.get("id")).strip().upper(): one for one in said if isinstance(one, dict)} if isinstance(said, list) else {}


def fixed_in(claim: Any, pushed: list[str]) -> str:
    """The commit a claim names, where this run pushed it."""
    if not isinstance(claim, str) or not re.fullmatch(r"[0-9a-f]{7,64}", claim.strip()):
        return ""
    return next((commit for commit in pushed if commit.startswith(claim.strip())), "")


def line_of(finding: dict[str, str], answer: dict[str, Any], commit: str, clean: Callable[[str], str] = str) -> tuple[str, bool]:
    """The line for one finding, and whether it still holds the run: late_findings.md. Text goes in only if private_in() clears it as written and once cleaned."""
    reason = answer["reason"] if isinstance(answer.get("reason"), str) else ""
    summary, why = (" ".join(clean(text).split()).rstrip(".") for text in (finding["summary"], reason))
    end = f"Fixed in {commit[:7]}." if commit else "It has no fix."
    if SECURITY_NOTE.match(finding["summary"]):
        return f"- A security fault. {end}", not commit
    name = f"- {finding['id']} ({finding['kind']})"
    if private := private_in([finding["summary"], reason, f"{summary} {why}"]):
        return f"{name}: left out, as its text looks to hold {private}. {end}", not commit
    if not commit:
        end = f"No fix: {why[:MOST]}." if why else "No fix: the commit given isn't one this run pushed." if answer.get("commit") else "No answer was recorded for it."
    line, given = f"{name}: {summary[:MOST]}. {end}", " ".join(reason.split()).rstrip(".")
    declined = finding["kind"] == "note" and answer.get("commit") in (None, "") and given and DENIED_TEXT not in given and clean(line).endswith(f" No fix: {given}.")  # cleaned again, as the send does: late_findings.md
    return line, not (commit or declined)


def by_hand_and_tests(events: list[dict[str, Any]]) -> list[str]:
    """A line for each step passed with `override` since the run began, then how its last test run went."""
    begun = max((n for n, e in enumerate(events) if e["type"] == "claimed"), default=0)
    passes, verdict, last = [], "", "No tests ran."
    for e in events[begun:]:
        if e["type"] == "overridden":
            who = WHO.get(e.get("passed_by") or e.get("by", ""), "Someone")
            passes.append(f"- {who} passed `{e['step']}` by hand.")
            if e["step"] == "qa":
                last = f"The last test run failed, and {who[0].lower()}{who[1:]} passed it by hand." if verdict == "FAILED" else f"No test run passed, as {who[0].lower()}{who[1:]} passed `qa` by hand."
        elif e["type"] == "step" and e["step"] == "qa" and e["state"] == "done":
            verdict = e.get("verdict", "")
            last = {"PASS": "The last test run passed.", "SKIPPED": "No tests ran."}.get(verdict, "The last test run failed.")
    return [*passes, "", last]


def comment(engine: Engine, run: Run) -> tuple[str, str]:
    """The comment, and the text of each finding that still holds the run."""
    text = f"## Findings\n\n{run.review_findings}"
    found, blocks = findings(text), finding_blocks(text)
    said = answers(engine.store.files(run) / LATE_FINDINGS)
    lines, left = [], [] if found else [run.review_findings]
    for finding in found or []:
        answer = said.get(finding["id"], {})
        commit = fixed_in(answer.get("commit"), run.pushed_commits)
        line, holds = line_of(finding, answer, commit, lambda text: engine._scrub(run, text))
        lines.append(line)
        if holds:
            left.append(blocks[finding["id"]])
    head = "A second AI review read this PR after it opened. This is what became of each finding."
    return "\n".join([engine.mark + head, "", *(lines or ["- Workshop couldn't read the findings."]), *by_hand_and_tests(engine.store.events(run))]), "\n\n".join(left)


def look(engine: Engine, cfg: dict[str, Any], run: Run) -> None:
    """One step on: posts the comment once fixes are pushed. Then settles a run with nothing open."""
    if run.findings_told == "owed":
        pushed = run.replied or not (run.left_unpushed or run.push_waits)
        if pushed and not any(e.get("round") == run.begun and (e["repo"], e["key"]) == (run.repo, run.key) for e in engine._pending()):
            text, run.findings_open = comment(engine, run)
            engine.save(run)
            engine._send(run, "comment", text, on_pr=True)
    if run.findings_told == "up" and not run.findings_open and not merge_check(engine, cfg, run.repo, run.pr, keys=False)[0]:  # a key file holds the PR, not this run
        run.findings_told = "settled"
        engine.save(run)


def plain(text: str) -> str:
    """A description less what GitHub or an editor changes in it unasked: line endings and blank space at its end."""
    return text.replace("\r\n", "\n").rstrip()


def waits_here(engine: Engine, reply: Run, head: str, merges: bool) -> str:
    """What this machine alone can tell keeps a finished reply run's drafted PR text from the tick, or nothing."""
    if reply.owes_comment:
        return "the comment on its findings isn't on the PR yet"
    waits = {
        "a reply waits for your go, or `replies.json` can't be read": not reply.no_replies,
        "a finding has no fix": reply.review_findings and reply.findings_told != "settled",
        "a fix in it isn't pushed": reply.left_unpushed or reply.push_waits or worked_since(engine, reply),
    }
    if any(waits.values()):
        return ", and ".join(why for why, holds in waits.items() if holds)
    if not reply.drafted:
        return "it ended with a reply for you, or workshop kept no copy of its drafted description"
    if reply.body_begun is None:
        return "workshop has no copy of the description from when the run began"
    if reply.draft != reply.drafted:
        return "its drafted description is gone, can't be read or changed after the run ended"
    if head not in reply.pushed_commits:
        return "it pushed no fix"
    return "" if merges else "the tick leaves this PR, so it couldn't merge it after the review"


def post_draft(engine: Engine, cfg: dict[str, Any], delivery: Run, reply: Run, head: str) -> str:
    """Puts that text on the PR, where a review of the head would then be due. Gives why it didn't, or nothing once the text is up."""
    from . import protected_edit  # here, as feature files are imported late

    if not review_due(engine, cfg, delivery, head, reply.key):
        return "the tick couldn't merge the PR after the review"
    draft, begun = reply.drafted, reply.body_begun or ""
    try:
        top = (engine.tools.open_stack(delivery.pr) or [delivery.pr])[-1]
        if why := merge_check(engine, cfg, delivery.repo, top, {delivery.pr: head})[0]:  # review_due() leaves key files out: late_findings.md
            return why
        current = plain(engine.tools.pr_state(delivery.pr, fresh=True).get("body") or "")
        text = protected_edit.added_to(engine, reply, draft)
        sent = engine._scrub(reply, text)
        if current != plain(sent):  # a kill can come between the post and the save
            listed = fold_new(begun, protected_edit.added_to(engine, reply, begun))  # as workshop lists files on an open PR
            if current not in (plain(begun), plain(engine._scrub(reply, listed))):
                return "someone changed the description after the run began"
            if private := private_in([NAMES_NOBODY.sub(" ", sent)]):
                return f"its drafted description looks to hold {private}"
            engine.tools.edit_pr_body(Path(reply.worktree or reply.repo_path), delivery.pr, text)
    except STOPS as failed:
        return f"posting its drafted description failed: {failed}"
    engine.store.event(reply, "pr_body_updated", sent_by="tick")
    reply.left_drafts = False
    engine.save(reply)
    engine._keep_earlier(engine.store.files(reply) / PR_BODY)  # last, so a kill leaves it for the next tick to find sent
    return ""


def waiting_line(reply: Run, head: str, why: str) -> str:
    return why and f"the second AI review of {head[:7]} waits for {reply.key}: {why}"


def already_said(engine: Engine, reply: Run, head: str) -> bool:
    """Whether the log has this wait already, so a tick needn't ask GitHub whether the review is still due."""
    from ..tick import HOOKS, read_state  # here, as tick.py imports this file

    why = waits_here(engine, reply, head, True)
    return bool(why) and read_state(engine.store, HOOKS).get(f"review_waits {reply.repo}/{reply.key}") == waiting_line(reply, head, why)


def send_draft(engine: Engine, cfg: dict[str, Any], delivery: Run, reply: Run, head: str, merges: bool) -> bool:
    """Posts the PR text that a finished reply run drafted, where the tick may, and says whether the run waits no longer. Where it does, the log says why once."""
    from ..tick import on_change  # here, as tick.py imports this file

    said = waiting_line(reply, head, waits_here(engine, reply, head, merges) or post_draft(engine, cfg, delivery, reply, head))
    on_change(engine, f"review_waits {reply.repo}/{reply.key}", said, lambda: engine.store.note(reply.repo, reply.key, "review_waits", reason=said))
    return not said


def tick_reviews(engine: Engine, cfg: dict[str, Any]) -> None:
    from ..tick import log_change  # here, as tick.py imports this file

    for run in engine.store.all():
        if run.stands != "finished" or run.over or run.findings_told not in ("owed", "up"):
            continue
        why = ""
        try:
            look(engine, cfg, run)
        except STOPS as failed:  # the next tick tries again
            why = f"the comment about late findings on {run.pr}: {failed}"
        log_change(engine, f"late_findings {run.repo}/{run.key}", why, run.repo, run.key)

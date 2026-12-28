"""Puts what a second AI review found, and what a reply run did about it, on the PR in one comment: late_findings.md."""

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..engine import STOPS, Engine
from ..engine_base import LATE_FINDINGS
from ..engine_steps import SECURITY_NOTE
from ..followups import private_in
from ..review import finding_blocks, findings, read_agent_file
from ..said import PERSON, PRINCIPAL
from ..store import Run
from ..without_me import merge_check

WHO = {PERSON: "The person", PRINCIPAL: "The Principal"}
MOST = 300  # characters of a summary or a reason, as each is one sentence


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


def line_of(finding: dict[str, str], answer: dict[str, Any], commit: str, clean: Callable[[str], str] = str) -> str:
    """One finding and what became of it. Text goes in only if private_in() clears it as written and once cleaned."""
    reason = answer["reason"] if isinstance(answer.get("reason"), str) else ""
    summary, why = (" ".join(clean(text).split()).rstrip(".") for text in (finding["summary"], reason))
    end = f"Fixed in {commit[:7]}." if commit else "It has no fix."
    if SECURITY_NOTE.match(finding["summary"]):
        return f"- A security fault. {end}"
    name = f"- {finding['id']} ({finding['kind']})"
    if private := private_in([finding["summary"], reason, f"{summary} {why}"]):
        return f"{name}: left out, as its text looks to hold {private}. {end}"
    if not commit:
        end = f"No fix: {why[:MOST]}." if why else "No fix: the commit given isn't one this run pushed." if answer.get("commit") else "No answer was recorded for it."
    return f"{name}: {summary[:MOST]}. {end}"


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
    """The comment, and the text of each finding with no fix."""
    text = f"## Findings\n\n{run.review_findings}"
    found, blocks = findings(text), finding_blocks(text)
    said = answers(engine.store.files(run) / LATE_FINDINGS)
    lines, left = [], [] if found else [run.review_findings]
    for finding in found or []:
        answer = said.get(finding["id"], {})
        commit = fixed_in(answer.get("commit"), run.pushed_commits)
        lines.append(line_of(finding, answer, commit, lambda text: engine._scrub(run, text)))
        if not commit:
            left.append(blocks[finding["id"]])
    head = "A second AI review read this PR after it opened. This is what became of each finding."
    return "\n".join([engine.mark + head, "", *(lines or ["- Workshop couldn't read the findings."]), *by_hand_and_tests(engine.store.events(run))]), "\n\n".join(left)


def look(engine: Engine, cfg: dict[str, Any], run: Run) -> None:
    """One step on: the comment goes out once the fixes are pushed, and once it is up a run with a fix for each finding holds no merge."""
    if run.findings_told == "owed":
        pushed = run.replied or not (run.left_unpushed or run.push_waits)
        if pushed and not any(e.get("round") == run.begun and (e["repo"], e["key"]) == (run.repo, run.key) for e in engine._pending()):
            text, run.findings_open = comment(engine, run)
            engine.save(run)
            engine._send(run, "comment", text, on_pr=True)
    if run.findings_told == "up" and not run.findings_open and not merge_check(engine, cfg, run.repo, run.pr, keys=False)[0]:  # a key file holds the PR, not this run
        run.findings_told = "settled"
        engine.save(run)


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

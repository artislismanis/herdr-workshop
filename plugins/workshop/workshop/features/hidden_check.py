"""Why a hidden test failed, in a sentence for the builder, and the check of a failed test that an earlier proof ran: hidden_check.md."""

import re
from collections import Counter
from pathlib import Path
from typing import Any

from .. import hidden
from ..engine_base import CHECK_MODEL, CHECK_ROOM, CHECK_TIMEOUT, STOPS, Stop
from ..events import NAME, NUMBER, Event, Field
from ..pipeline import contract_text
from ..review import section
from ..store import Run

ANSWERS = ("test", "code", "test setup", "none")
WRONG = ("test", "test setup")  # the answers that have the test written again
ROW = re.compile(r"(\d+) \| (test setup|test|code) \| (\S.*)", re.IGNORECASE)
SENTENCE = re.compile(r"(\d+) \| (\S.*)")
NO_REASON = "No safe reason can be given."
FAILED = re.compile(r"- Done line \d+\b.*: its hidden test (?:fails, with exit code|ran past its time limit)")  # in `proof.md`
DISPUTE = re.compile(rf"(?:{hidden.BULLET.pattern})?\W*done line (\d+)\b\W*(.*)", re.IGNORECASE)
CLAIM = 1000  # characters of what the builder says against a test
REASONS = "rewrite.md"  # in the hidden tests' folder, as a reason may quote a test
SAYS = "The check says"  # starts the line of each reason in it
LEAST_LOG = 2000  # characters of a log that room is held for, before a test counts as fitting
SPARE = 100  # characters of headings around each done line


def judge(engine: Any, run: Run, step: dict[str, Any], failed: dict[int, str]) -> tuple[list[str], dict[int, tuple[str, str]]]:
    """Splits a proof's hidden failures, by the place of each test, into problems for the builder and, by done line, the answer and reason for each test to write again."""
    began = engine.clock()
    tests = engine._hidden_tests(run)
    passed = {one["key"] for one in run.hidden_passed_before}  # with the failures, each test an earlier proof ran
    due = {tests[at]["line"]: at for at in failed if engine._line_text(run, tests[at]["line"]) in run.hidden_failed_before or engine._line_key(run, tests[at]) in passed}
    answers = _check(engine, run, step, due) if due else {}
    wrong = {number: answers[number] for at in failed if (number := tests[at]["line"]) in answers and answers[number][0] in WRONG}
    said = {number: (reason, "The fault is in the code: ") for number, (answer, reason) in answers.items() if answer == "code"}
    if unsaid := {at: problem for at, problem in failed.items() if tests[at]["line"] not in wrong | said}:
        left = CHECK_TIMEOUT - max(0, engine.clock() - began)  # both calls share it, as a tick waits on them
        said |= {number: (sentence, "") for number, sentence in _sentences(engine, run, step, unsaid, left).items()} if left > 0 else {}
    for number, (answer, _) in answers.items():  # after both calls, or a tick killed in the second would log these twice
        engine.store.event(run, "hidden_checked", line=number, answer=answer)
    files = engine.store.files(run)
    tasks, work_item = (path.read_text(encoding="utf-8", errors="replace") if (path := files / name).exists() else "" for name in ("tasks.md", "work-item.md"))
    public = hidden.public_text(tasks, work_item)
    problems, given = [], 0
    for at, problem in failed.items():
        if (number := tests[at]["line"]) in wrong:
            continue
        sentence, leads = said.get(number, ("", ""))
        safe = bool(sentence) and not hidden.quotes(files / hidden.FOLDER, sentence, run.hidden_entries, public)
        given += safe
        problems.append(f"{problem} {leads}{sentence}" if safe else f"{problem} {NO_REASON}")
    if problems:
        engine.store.event(run, "hidden_reasons", given=given, withheld=len(problems) - given)
    return problems, wrong


def _call(engine: Any, run: Run, step: dict[str, Any], name: str, body: str, timeout: float, what: str) -> list[str]:
    """The lines of the reply. None where the call failed."""
    try:
        # Not prompt_text: a prompt folder in the repo mustn't decide how its tests are judged.
        reply = engine.tools.claude(contract_text(name).replace("{lines}", body), CHECK_MODEL, [], user_settings_only=True, timeout=timeout, tags={"repo": run.repo, "work_item": run.key, "step": step["id"]})
        engine.store.event(run, "spent", step=step["id"], check=True, **{k: v for k, v in reply.items() if k != "result"})
        return [line.strip() for line in reply["result"].splitlines()]
    except (*STOPS, TypeError, AttributeError) as failed:
        engine.store.event(run, "check_failed", reason=f"{what}: {type(failed).__name__}")  # its words may quote the prompt, which holds tests
        return []


def _check(engine: Any, run: Run, step: dict[str, Any], due: dict[int, int]) -> dict[int, tuple[str, str]]:
    """One call for all the lines due, so a proof with many of them holds up a tick once. Gives `none` where it has no clear answer."""
    body, asked = _asked(engine, run, due)
    rows: dict[int, list[tuple[str, str]]] = {}
    for line in _call(engine, run, step, "check-hidden-test.md", body, CHECK_TIMEOUT, "hidden test check") if asked else []:
        if row := ROW.fullmatch(line):
            rows.setdefault(int(row[1]), []).append((row[2].lower(), row[3]))
    found = {}
    for number in due:
        said = rows.get(number, []) if number in asked else []
        found[number] = said[0] if len({answer for answer, _ in said}) == 1 else ("none", "")
        if found[number][0] == "code" and len(set(said)) > 1:
            found[number] = ("code", "")  # two reasons that differ, so neither is told
    return found


def _sentences(engine: Any, run: Run, step: dict[str, Any], failed: dict[int, str], timeout: float) -> dict[int, str]:
    """What was expected and what the build gave, by done line, in one call for all of them. Not yet checked for what it gives away."""
    asked = {engine._hidden_tests(run)[at]["line"] for at in failed}
    found: dict[int, set[str]] = {}
    for line in _call(engine, run, step, "say-hidden-failure.md", _shown(engine, run, failed), timeout, "hidden test reason"):
        if row := SENTENCE.fullmatch(line):
            found.setdefault(int(row[1]), set()).add(row[2])
    return {number: said.pop() for number, said in found.items() if number in asked and len(said) == 1}


def _shown(engine: Any, run: Run, failed: dict[int, str]) -> str:
    """Every failed line with its test and log. Long ones are cut to fit, so no line is left out: a file around the test, and a log to its end."""
    files, tests = engine.store.files(run), engine._hidden_tests(run)
    sources: dict[str, tuple[str, str]] = {}
    heads, logs = [], []
    for at, problem in failed.items():
        entry, number = tests[at], tests[at]["line"]
        for name in entry["files"]:
            sources.setdefault(name, ((files / hidden.FOLDER / hidden.TREE / name).read_text(encoding="utf-8", errors="replace"), re.split(r"::|[ .]", entry["test"])[-1].split("[")[0]))
        heads.append(f"## Done line {number}\n\n{engine._done_text(run, number)}\n\nTest `{entry['test']}`, in {', '.join(f'`{name}`' for name in entry['files'])}. {problem.removeprefix(f'{engine._done_line(run, number)}: ').capitalize()}")
        logs.append(_log(files, at))
    room = CHECK_ROOM - len(contract_text("say-hidden-failure.md")) - sum(len(head) + SPARE for head in heads) - sum(len(name) + SPARE for name in sources)
    takes = _shares([*(len(text) for text, _ in sources.values()), *map(len, logs)], max(0, room))
    parts = []
    for (name, (text, test)), take in zip(sources.items(), takes):
        start = min(max(0, text.find(test) - take // 4), len(text) - take)
        parts.append(f"## File `{name}`\n\n{text[start : start + take]}")
    parts += [f"{head}\n\n### Output of its run\n\n{log[len(log) - take :] or '(there is no output)'}" for head, log, take in zip(heads, logs, takes[len(sources) :])]
    return "\n\n".join(parts)


def _log(files: Path, at: int) -> str:
    path = hidden.command_file(files, f"proof-hidden-{at}", "log")
    return path.read_text(encoding="utf-8", errors="replace").strip() if path.exists() else ""


def _shares(lengths: list[int], room: int) -> list[int]:
    """How much of each text fits. The short ones first, so what they leave goes to the long ones."""
    takes = [0] * len(lengths)
    for done, i in enumerate(sorted(range(len(lengths)), key=lengths.__getitem__)):
        takes[i] = min(lengths[i], room // (len(lengths) - done))
        room -= takes[i]
    return takes


def _claims(report: str) -> dict[int, str]:
    """What the builder says against a hidden test, by done line, each on one line so it can pass for no heading of the prompt."""
    found: dict[int, str] = {}
    number = None
    for line in section(report, "disputed"):
        if row := DISPUTE.match(line):
            number, line = int(row[1]), row[2]
        elif hidden.BULLET.match(line):
            number = None
        if number is not None:
            found[number] = " ".join(f"{found.get(number, '')} {line}".split())
    return found


def prompt_added(engine: Any, run: Run, step: dict[str, Any]) -> str:
    """Each hidden test's failure, in the prompt of the build that `proof` sent back. From its report, so a send-back after a rewrite has them too."""
    sender = next((one for one in run.pipeline["steps"] if one["id"] == run.sender and one["kind"] == "proof"), None)
    if not sender or step["id"] == "restack" or not (report := engine._report(run, sender)).exists():
        return ""
    lines = [line for line in report.read_text(encoding="utf-8").split("\n## ")[0].splitlines() if FAILED.match(line)]
    return "\n".join(["## Why each hidden test failed", "", *lines]) if lines else ""


def _asked(engine: Any, run: Run, due: dict[int, int]) -> tuple[str, set[int]]:
    """What the check is shown, and the done lines whose tests fit in it. Each log keeps its end."""
    files = engine.store.files(run)
    tree, tests = files / hidden.FOLDER / hidden.TREE, engine._hidden_tests(run)
    room = CHECK_ROOM - len(contract_text("check-hidden-test.md"))
    shown: set[str] = set()
    parts: list[tuple[str, str, int]] = []
    asked = set()
    for number, at in due.items():
        entry = tests[at]
        new = [name for name in dict.fromkeys(entry["files"]) if name not in shown]
        sources = "".join(f"\n\n### File `{name}`\n\n{(tree / name).read_text(encoding='utf-8', errors='replace')}" for name in new)
        head = f"## Done line {number}\n\n{engine._done_text(run, number)}\n\nTest `{entry['test']}`, in {', '.join(f'`{name}`' for name in entry['files'])}.{sources}"
        log = _log(files, at)
        cost = len(head) + SPARE + min(len(log), LEAST_LOG)
        if cost > room:
            continue
        room -= cost
        shown.update(new)
        asked.add(number)
        parts.append((head, log, number))
    spare = room + sum(min(len(log), LEAST_LOG) for _, log, _ in parts)
    claims = _claims(engine._built(run))
    told = []
    for _, _, number in parts:
        claim = claims.get(number, "")[: min(CLAIM, spare)]
        spare -= len(claim)
        told.append(f"\n\n### Claim of the builder\n\n{claim}" if claim else "")
    takes = _shares([len(log) for _, log, _ in parts], spare)
    return "\n\n".join(f"{head}{claim}\n\n### Output of its run\n\n{log[len(log) - take :] or '(there is no output)'}" for (head, log, _), claim, take in zip(parts, told, takes)), asked


def rewrite(engine: Any, run: Run, step: dict[str, Any], wrong: dict[int, tuple[str, str]], owed: bool) -> None:
    """Sends the run to the writer of the hidden tests, which uses no round. A line it has had written again stops the run instead."""
    texts = {number: engine._line_text(run, number) for number in wrong}
    folder = engine.store.files(run) / hidden.FOLDER
    said = "\n\n".join(f"## Done line {number}\n\n{texts[number]}\n\n{SAYS} `{answer}` is at fault: {reason}" for number, (answer, reason) in wrong.items())
    (folder / REASONS).write_text(f"# Tests to write again\n\n{said}\n", encoding="utf-8")
    if twice := [engine._done_line(run, number) for number in wrong if texts[number] in run.hidden_rewrites]:
        name = f"{run.repo}/{run.key}"
        raise Stop(
            f"The check says a hidden test is wrong again, after workshop had it written again: {'; '.join(twice)}. Workshop writes none twice. "
            f"Why is in `{folder / REASONS}`. `workshop send-to {name} {hidden.STEP}` has the tests written again. {engine._failed_so_far(run)}",
            "failed", word="hidden-test-twice",
        )
    run.hidden_rewrites += texts.values()
    run.hidden_rewriting, run.hidden_owed = list(texts.values()), owed
    run.hidden_red = [red for red in run.hidden_red if red["line"] not in run.hidden_rewriting]  # a pass may still take the rest
    run.step, run.phase, run.next_prompt, run.sender = run.index_of(hidden.STEP), "", "", ""


def pending(folder: Path) -> bool:
    """Whether a test the check found wrong has yet to be written again."""
    return (folder / REASONS).exists()


def writer_done(folder: Path, tasks: str, passed: bool) -> None:
    """A rewrite a person passes stays unfinished, so `proof` puts the last set back."""
    if passed and pending(folder):
        return
    hidden.finish(folder, tasks)
    if not (folder / hidden.UNFINISHED).exists():
        (folder / REASONS).unlink(missing_ok=True)


def start_afresh(run: Run, folder: Path) -> None:
    """Drops the records of each test written again. A rewrite that never finished keeps them, as the last test runs again."""
    if not pending(folder):
        run.hidden_failed_before = [line for line in run.hidden_failed_before if line not in run.hidden_rewriting]
        run.hidden_passed_before = [one for one in run.hidden_passed_before if one["line"] not in run.hidden_rewriting]


def restore(folder: Path) -> None:
    """For `proof`: a rewrite that never finished would leave it no hidden test to run."""
    if pending(folder) and (folder / hidden.UNFINISHED).exists():
        hidden.put_back(folder)


def attempt_ended(engine: Any, run: Run) -> None:
    (engine.store.files(run) / hidden.FOLDER / REASONS).unlink(missing_ok=True)


def repeated(folder: Path, report: str, public: str) -> list[str]:
    """A problem for each text of the writer, which the builder can read, that gives away a test or a reason of the check."""
    path = folder / REASONS
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    reasons = [line.split(": ", 1)[1] for line in lines if line.startswith(SAYS)]
    found = []
    if any(reason in report for reason in reasons):
        found.append(f"The report repeats a reason from `{path}`. The builder reads the report, so take it out.")
    entries = hidden.entries(folder) or []
    for entry in entries:
        if (own := entry.get("reason")) and (any(reason in own for reason in reasons) or hidden.quotes(folder, own, entries, public)):
            found.append(f"The reason for done line {entry['line']} in `{folder / hidden.MANIFEST}` quotes `{REASONS}`, a test or its output, or names one. The name of any file, function or class of the tests counts. The builder reads it, so take that out.")
    return found


def forget(run: Run) -> None:
    """For a person who has the tests written again, or changes a done line."""
    run.hidden_failed_before, run.hidden_rewriting, run.hidden_owed = [], [], False


def figures(events: list[dict[str, Any]]) -> dict[str, int]:
    found = Counter(e["answer"] for e in events if e["type"] == "hidden_checked")
    return {answer: found[answer] for answer in ANSWERS if found[answer]}


def stats_figures(events: list[dict[str, Any]]) -> dict[str, Any]:
    return {"hidden_checks": figures(events)}


def stats_lines(events: list[dict[str, Any]]) -> list[str]:
    found = [f"  {answer}: {n}" for answer, n in figures(events).items()]
    return ["Checks of a failed hidden test that an earlier proof ran, by answer:", *found] if found else []


EVENTS = {
    "hidden_checked": Event(
        "2026-12-25",
        "A done line's hidden test failed after an earlier proof had run it, so it was checked. One for each line.",
        {"line": Field("the number of the done line", mark=NUMBER), "answer": Field("`test`, `code` or `test setup`, or `none` where the check gave no clear one", mark=NAME)},
    ),
    "hidden_reasons": Event(
        "2026-12-27",
        "A proof sent done lines whose hidden test failed to the builder. One for each such proof.",
        {"given": Field("how many of them got a sentence that says why", mark=NUMBER), "withheld": Field("how many got none, as no safe one could be made", mark=NUMBER)},
    ),
}

"""The old security faults of public repos, on a list that stays on this machine: private_faults.md."""

import fcntl
import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from .. import findings as ledger
from ..engine import Engine
from ..engine_base import _review_files, _review_record
from ..engine_finding_tests import record_key, side_of
from ..events import Event, Field
from ..review import ADDRESSED, drop_findings, finding_blocks, findings, risk_view, section, verdicts
from ..shell import ToolError
from ..store import Run, Store, now
from . import Command

FILE, LOCK = ledger.PRIVATE_FAULTS, "private-faults.lock"
WORDS = ("state", "reason", "repo", "run", "step", "at", "summary", "place", "text", "test")
OPEN, CLOSED = "open", "closed"
TOLD = "Only you are given this, as it can name an old security fault. Follow it, and quote none of it in your report, your notes or a file."
USAGE = 'Usage: workshop private-faults [--json], or workshop private-faults close <number> "<reason>"'


def load(store: Store) -> list[dict[str, Any]]:
    """Every entry. A list that isn't as workshop wrote it raises, as reading it as empty would lose what it holds."""
    path = store.state_path(FILE)
    try:
        kept = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"entries": []}
    except (OSError, ValueError, RecursionError) as failed:
        raise ToolError(f"{path} can't be read: {failed}") from failed
    entries = kept.get("entries") if isinstance(kept, dict) else None
    if not isinstance(entries, list) or not all(map(_sound, entries)) or len({entry["number"] for entry in entries}) != len(entries):
        raise ToolError(f"{path} isn't in the shape workshop writes.")
    return entries


def _sound(entry: Any) -> bool:
    if not isinstance(entry, dict) or not all(isinstance(entry.get(name), str) for name in WORDS) or entry["state"] not in (OPEN, CLOSED):
        return False
    files, also = entry.get("files"), entry.get("also")
    return (
        type(entry.get("number")) is int and isinstance(entry.get("told"), bool)
        and isinstance(files, dict) and all(isinstance(text, str) for text in files.values())
        and isinstance(also, list) and all(isinstance(one, list) and len(one) == 2 and all(isinstance(word, str) for word in one) for one in also)
    )


@contextmanager
def _changing(store: Store) -> Iterator[list[dict[str, Any]]]:
    """The entries under a lock of their own, as a close never waits for a tick. Saved only where they changed."""
    with store.state_path(LOCK).open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        entries = load(store)
        before = json.dumps(entries)
        yield entries
        if json.dumps(entries) != before:
            store.write(FILE, {"entries": entries})  # a new file each time, which only you can read


def _exact(entries: list[dict[str, Any]], new: dict[str, Any]) -> dict[str, Any] | None:
    words = [new["summary"], new["place"]]
    return next((entry for entry in entries if entry["repo"] == new["repo"] and words in ([entry["summary"], entry["place"]], *entry["also"])), None)


def _share_a_file(one: dict[str, Any], other: dict[str, Any]) -> bool:
    ours, theirs = (ledger.named(f"{entry['place']}\n{entry['text']}") for entry in (one, other))
    return any(f"/{a}".endswith(f"/{b}") or f"/{b}".endswith(f"/{a}") for a in ours for b in theirs)


def save(engine: Engine, run: Run, new: dict[str, Any], same: Callable[[str], bool]) -> None:
    """Puts a fault on the list once, and wakes the Principal for one that is new or open again. `same` asks whether the words of an entry name this fault. Raises where it can't save."""
    new = new | {"repo": run.repo, "run": run.key, "at": now()}
    entries = load(engine.store)
    known = _exact(entries, new) or next((entry for entry in entries if entry["repo"] == run.repo and _share_a_file(entry, new) and same(f"{entry['summary']}\n\n{entry['text']}")), None)
    with _changing(engine.store) as entries:  # read again, as the question above takes time
        held = _exact(entries, new) or next((entry for entry in entries if known and entry["number"] == known["number"]), None)
        if held is None:
            entries.append({"number": max((entry["number"] for entry in entries), default=0) + 1, "state": OPEN, "reason": "", **new, "also": [], "told": False})
        else:
            if _exact([held], new) is None:
                held["also"].append([new["summary"], new["place"]])
            if held["state"] == CLOSED:
                held.update(state=OPEN, run=run.key, at=new["at"], told=False)
    with _changing(engine.store) as entries:  # after the save, so a tick killed in between wakes the Principal on its retry
        for entry in entries:
            if not entry["told"]:
                count = sum((one["repo"], one["run"], one["state"]) == (entry["repo"], entry["run"], OPEN) for one in entries)
                engine.store.note(entry["repo"], entry["run"], "private_fault", number=entry["number"], open=count)
                entry["told"] = True


def summaries(store: Store, repo: str) -> set[str]:
    """Each summary a fault of this repo was found under."""
    return {words for entry in load(store) if entry["repo"] == repo for words in (entry["summary"], *(summary for summary, _ in entry["also"]))}


def prompt_added(engine: Engine, run: Run, step: dict[str, Any]) -> str:
    kept = run.private_answers.get(step["id"], [])
    return "\n\n".join(["## Answers to your earlier stops", TOLD, *kept]) if kept else ""


def record(engine: Engine, run: Run, step: dict[str, Any]) -> list[dict[str, Any]]:
    """What the checks of this review saved. A damaged file counts as empty, so its faults still leave the report: "A damaged `checked.json`" in pre_existing.md."""
    try:
        return _review_record(engine.store.files(run), step)[1]
    except (OSError, ValueError):
        return []


def clear_notes(engine: Engine, run: Run, step: dict[str, Any]) -> None:
    if (notes := engine.store.files(run) / _review_files(step)[0]).exists():
        notes.write_text("[]\n", encoding="utf-8")


def quiet(engine: Engine, run: Run, step: dict[str, Any], text: str, gone: set[str]) -> str:
    """The report without these findings and without its free text, which can hint at them. The line notes, the copies of the tests and the output of their runs go too."""
    files = engine.store.files(run)
    clear_notes(engine, run, step)
    for id in gone:
        key = record_key(step, id)
        engine._forget_copy(run, key)
        for side in ("base", "head"):
            for left in files.glob(f"proof-old-{side}-{side_of(key)}.*"):
                left.unlink()
    if (found := findings(text)) is None:  # not the same as none left
        return text
    blocks = finding_blocks(text)
    kept = [blocks[finding["id"]] for finding in found if finding["id"] not in gone]
    raised = {entry["id"] for entry in ledger.load(files / ledger.FILE).values() if entry["step"] == step["id"]}
    parts = {
        "Decision": "\n".join(section(text, "decision", blanks=True)).strip(),
        "Findings": "\n\n".join(kept),
        "Addressed": "\n".join(line for line in section(text, "addressed") if (match := ADDRESSED.match(line)) and match[1].upper() in raised),
        "Risk": "\n".join(section(text, "risk")) if risk_view(text) and len(section(text, "risk")) == 3 else "",
    }
    said = [f"## {title}\n\n{part}".rstrip() for title, part in parts.items() if part or title == "Findings"]
    left = "\n\n".join([*said, *(f"VERDICT: {word}" for word in verdicts(text)[-1:])]) + "\n"
    return drop_findings(left, [d for d in record(engine, run, step) if "reason" in d])


def show(store: Store, as_json: bool) -> str:
    entries = load(store)
    if as_json:
        return json.dumps([{name: value for name, value in entry.items() if name not in ("told", "also")} for entry in entries], indent=2)
    return "\n\n".join(_shown(entry) for entry in entries if entry["state"] == OPEN) or "No private fault is open."


def _shown(entry: dict[str, Any]) -> str:
    lines = [f"{entry['number']}. {entry['summary']}", f"Found by {entry['step']} of {entry['repo']}/{entry['run']}, {entry['at']}"]
    lines += [f"Where: {entry['place']}"] if entry["place"] else []
    lines += [f"Closed before: {entry['reason']}"] if entry["reason"] else []
    lines += ["", entry["text"]] if entry["text"] else []
    lines += ["", f"Test: {entry['test']}"] if entry["test"] else []
    return "\n".join([*lines, *(f"\n{path}:\n{text}" for path, text in entry["files"].items())])


def close(store: Store, number: str, reason: str) -> str:
    if not reason.strip():
        raise ToolError(f"Say why it closes. {USAGE}")
    with _changing(store) as entries:
        entry = next((entry for entry in entries if str(entry["number"]) == number), None)
        if entry is None:
            raise ToolError(f"No private fault has the number {number}.")
        if entry["state"] == CLOSED:
            raise ToolError(f"{number} is closed already: {entry['reason']}")
        entry.update(state=CLOSED, reason=reason.strip())
    return f"{number}: closed."


def command(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> None:
    words = argv[1:]
    if words[:1] == ["close"] and len(words) > 1:
        print(close(engine.store, words[1], " ".join(words[2:])))
    elif words in ([], ["--json"]):
        print(show(engine.store, bool(words)))
    else:
        raise ToolError(USAGE)


COMMANDS = {
    "private-faults": Command(
        'private-faults [--json], or private-faults close <number> "<reason>"', 0, command, json=True,
        does="What it does: Lists the old security faults that workshop keeps private. `close` takes one off the open ones and keeps your reason.\nNext: No run moves.\nUndo: none. A review that finds the fault again opens it again.",
    )
}

EVENTS = {
    "private_fault": Event(
        "2026-12-28",
        "Workshop put an old security fault on the private list, or opened a closed one again. It holds no word of the fault.",
        {"number": Field("the number of the entry on this machine"), "open": Field("how many open entries this run has")},
    )
}

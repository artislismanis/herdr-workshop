"""The names in the saved files, where the code has another: docs/reference/run-files.md, The names in the saved files. It imports nothing from workshop, so a script can read it."""

from collections.abc import Callable
from fnmatch import fnmatchcase
from functools import lru_cache
from typing import Any, NamedTuple

RUNS, EVENTS, OLD_FAULTS = "runs/*.json", "events.jsonl", "runs/*/old-faults.json"
RECORD, FINDINGS = "workstreams/*/record.json", "runs/*/findings.json"
RUN_COPY, CLICKS = "runs/*/ticket.json", "agent-settings/goes/*.json"
COPY_NOTES = "test-copies/*.json"  # beside each test copy, so no path in the state folder

# Each key of the old `[lead]` in config.toml, by the table it moves to.
OLD_TABLE = {
    "operator": ("enabled", "model", "daily_usd", "stops_usd", "act"),
    "principal": ("name", "mcp", "allow", "block_questions", "remote_control"),
}


class Row(NamedTuple):
    """One name. `saved` is a path of saved keys, as `tickets.*.ticket`, and with `=` a value of that key, as `type=landed`.

    `*` is each item of a list, or each key that no other row names. An empty `saved` is the name of the file itself.
    """

    file: str  # a pattern for a path in the state folder, or COPY_NOTES. The decision log goes by EVENTS
    saved: str
    code: str  # the key, value or file name in the code, never a path
    read_only: bool = False  # an old name that is never written, so another row has the same `code` and is written


ROWS: tuple[Row, ...] = (
    Row(RUNS, "plan_clash.open.*.ticket", "work_item"),
    Row("follow-ups.json", "drafts.*.ticket", "work_item"),
    Row(OLD_FAULTS, "*.ticket", "work_item"),
    Row(RECORD, "tickets", "work_items"),
    Row(RECORD, "tickets.*.ticket", "work_item"),
    Row(RECORD, "log.*.ticket", "work_item"),
    Row(RUNS, "self_reviewed", "your_reviewed"),
    Row(RUNS, "landed", "end_word"),
    Row(RUNS, "landed_as", "left_as"),
    Row(RUNS, "pipeline.steps.*.publish=ticket", "work_item"),
    Row(RUNS, "pipeline.steps.*.then.*.park", "stop"),
    Row(RUNS, "pipeline.name=ticket", "delivery"),
    Row(RUNS, "pipeline.name=ticket-solo", "delivery-solo"),
    Row(FINDINGS, "*.cause=ticket", "work item"),
    Row(EVENTS, "source=ticket", "work_item"),
    Row(EVENTS, "cause=ticket", "work item"),
    Row(EVENTS, "causes.*=ticket", "work item"),
    Row(EVENTS, "pipeline=ticket", "delivery"),
    Row(EVENTS, "pipeline=ticket-solo", "delivery-solo"),
    Row(EVENTS, "type=rejected", "sent_to", read_only=True),
    Row(EVENTS, "type=landed", "ended"),
    Row(EVENTS, "type=landed_by_tick", "merged_by_tick"),
    Row("workstreams/reconcile.json", "cards.*.landed", "layer"),
    Row(RUN_COPY, "ticket", "work_item"),
    Row("sizes.json", "*.ticket", "work_item"),
    Row("rate.json", "idle.tickets", "work_items"),
    Row("protected-files.json", "*.found.tickets", "work_items"),
    Row(CLICKS, "kind=ticket", "work_item"),
    Row(CLICKS, "boxes.*.kind=ticket", "work_item"),
    Row(COPY_NOTES, "ticket", "work_item"),
    Row("landed.json", "", "merged-prs.json"),
    # The Operator and the Principal. One with no `.json` is a folder.
    Row("lead", "", "principal"),
    Row("runs/*/lead.json", "", "operator.json"),
    Row("lead-proposals.json", "", "operator-proposals.json"),
    Row("lead-cost.json", "", "principal-cost.json"),
    Row("wait-lead.json", "", "wait-principal.json"),
)


def on_disk(name: str) -> str:
    """The name on disk of a file or folder in the state folder or in the folder of a run, from its name in the code."""
    return next((row.file.rpartition("/")[2] for row in ROWS if not row.saved and row.code == name), name)


class _Node:
    """What the rows say of one place in a file, by its saved path."""

    def __init__(self) -> None:
        self.keys: tuple[dict[Any, str], dict[Any, str]] = {}, {}  # to the code, and back
        self.values: tuple[dict[str, str], dict[str, str]] = {}, {}
        self.below: dict[Any, _Node] = {}


@lru_cache
def _tree(rows: tuple[Row, ...], file: str) -> _Node | None:
    top = _Node()
    for row in (mine := [row for row in rows if row.saved and fnmatchcase(file, row.file)]):
        path, is_value, value = row.saved.partition("=")
        *above, last = path.split(".")
        node = top
        for part in above + [last] * bool(is_value):
            node = node.below.setdefault(part, _Node())
        names, old = (node.values, value) if is_value else (node.keys, last)
        names[0][old] = row.code
        if not row.read_only:
            names[1][row.code] = old
    return top if mine else None


def _mapped(node: _Node | None, back: bool, found: Any) -> Any:
    if node is None:
        return found
    if isinstance(found, dict):
        names, written = node.keys[back], node.keys[1]
        # Two keys can end as one. The last here wins: a name that is written, then an old one, then one with no row.
        kept = {names.get(key, key): key for key in sorted(found, key=lambda key: (key in names, written.get(names.get(key)) == key))}
        return {name: _mapped(node.below.get(name if back else key, node.below.get("*")), back, value) for key, value in found.items() if kept[name := names.get(key, key)] == key}
    if isinstance(found, (list, tuple)):
        return [_mapped(node.below.get("*"), back, value) for value in found]
    return node.values[back].get(found, found) if isinstance(found, str) else found


def _turn(file: str, back: bool) -> Callable[[Any], Any]:
    node, shape = _tree(ROWS, on_disk(file)), list if fnmatchcase(file, OLD_FAULTS) else dict
    return lambda found: _mapped(node, back, found) if isinstance(found, shape) else found


def reader(file: str) -> Callable[[Any], Any]:
    """Turns what a file holds into the names in the code. Get it once for a log, and call it on each line."""
    return _turn(file, False)


def writer(file: str) -> Callable[[Any], Any]:
    """Turns what the code holds into the names for the file."""
    return _turn(file, True)

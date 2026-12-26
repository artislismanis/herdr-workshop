"""ticket.json: the work item as its run last read it, so a step needn't ask the source. docs/reference/run-files.md says who still reads it live."""

import json
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from . import saved_names
from .sources import Source, WorkItem
from .store import Run, Store, write_json

FILE = "ticket.json"
FILES = (FILE, "work-item.json")  # agents are kept from writing each. The second is the next name of the copy
Read = tuple[WorkItem, list[tuple[str, str]]]


def loaded(folder: Path) -> Any:
    """What the copy in this run folder holds, by the names in the code."""
    return saved_names.reader(saved_names.RUN_COPY)(json.loads((folder / FILE).read_text(encoding="utf-8")))


def live(source: Source, key: str) -> Read:
    """The work item from its source, and what the work items before it agreed."""
    return source.get(key), source.upstream(key) if hasattr(source.__class__, "upstream") else []  # type: ignore[attr-defined]  # only work item sources have it


def save(store: Store, run: Run, read: Read) -> None:
    write_json(store.files(run) / FILE, saved_names.writer(saved_names.RUN_COPY)({"work_item": asdict(read[0]), "decided": read[1]}))


def kept(store: Store, run: Run, source: Callable[[], Source]) -> Read:
    """The copy. With none, or a damaged one, the source is asked and its answer saved."""
    try:
        return _parsed(loaded(store.files(run)))
    except (OSError, ValueError, KeyError, TypeError):
        read = live(source(), run.key)
        save(store, run, read)
        return read


def _parsed(found: Any) -> Read:
    work_item = WorkItem(**found["work_item"])
    if not all(isinstance(text, str) for text in (work_item.key, work_item.title, work_item.body, work_item.url, work_item.context)):
        raise TypeError("a field of the work item is no text")
    return work_item, [(str(key), str(text)) for key, text in found["decided"]]

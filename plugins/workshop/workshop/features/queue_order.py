"""`workshop up-next`: queue_order.md."""

import json
from collections.abc import Callable
from typing import Any

from ..blocking import queue_of
from ..boardview import clean
from ..engine import Engine
from ..store import read_state
from . import Command, page, tonight


def up_next(engine: Engine, cfg: dict[str, Any]) -> list[dict[str, str]]:
    """Each queued work item with no run, in the order it starts, from the saved files alone."""
    titles = {f"{repo}/{item['key']}": " ".join(clean(item.get("title", "")).split()) for repo, item in tonight.in_queue(engine, cfg)}
    waits = queue_of(engine, cfg).reasons(read_state(engine.store, "skipped.json"))
    return [{"work_item": work_item, "title": titles.get(work_item, ""), "waits": waits.get(work_item, "")} for work_item in page.start_order(engine, cfg)]


def command(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> None:
    found = up_next(engine, cfg)
    if argv[-1] == "--json":
        print(json.dumps({"queue": found}, indent=2))
        return
    for place, one in enumerate(found, 1):
        print(f"{place:>3}  {one['work_item']}  {one['title']}")
        if one["waits"]:
            print(f"     {one['waits']}")
    if not found:
        print("Nothing is queued, as of the last look at the backlog.")


COMMANDS = {"up-next": Command("up-next [--json]", 0, command, reads=True, json=True)}

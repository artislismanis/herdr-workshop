"""Looks once at a merge that waits for the checks leaving draft starts, so the board needn't: merge_wait.md."""

from collections.abc import Callable
from typing import Any

from ..engine import Engine
from ..engine_base import CI_SETTLE
from ..merging import finish_saved
from . import Command, merge_soon

USAGE = "merge-wait <url> <since>"


def merge_wait(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> None:
    engine.person = False  # the go is the saved one, whoever runs this
    engine.wait(CI_SETTLE)
    locked(lambda: finish_saved(engine, cfg, argv[1], argv[2]))
    merge_soon.after_merge(engine, cfg)


COMMANDS = {"merge-wait": Command(USAGE, 2, merge_wait, names_run=True, does="What it does: Waits 90 seconds, then finishes a merge that already has a go. Workshop starts it by itself. On the way it can mark a draft ready, push an update from the base or start a fix of a conflict. A merge that fails can put its PR back to draft.\nNext: The run of a merged PR goes on to its checks after the merge, or ends.\nUndo: `workshop merge-cancel <url>` while it waits. A merge can't be undone.")}

"""Reads what became of merged PRs in a process of its own, so a slow read holds up no tick: outcome_look.md."""

import signal
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .. import launch, outcomes
from ..engine import Engine
from ..finishing import on_its_own
from ..tick import check_outcomes, log_saved_look, look_again, look_outcomes, outcomes_waiting, save_look
from . import Command

USAGE = "outcome-look"


def outcome_look(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> None:
    if engine.store.state_path(outcomes.SAVED).exists():
        locked(lambda: log_saved_look(engine, cfg))
        return
    signal.alarm(outcomes.EVERY)  # a read that never returns ends before the next look is due
    try:
        looked = look_outcomes(engine, cfg)
    finally:
        signal.alarm(0)
    if not looked:
        return
    try:
        locked(lambda: check_outcomes(engine, cfg, looked))
    except BaseException:
        if launch.code_commit() != launch.STARTED:  # an install landed, so the new code logs it
            save_look(engine, looked)
        else:
            look_again(engine, looked)
        raise


def tick_last(engine: Engine, cfg: dict[str, Any], root: Path) -> None:
    # A kept look reads nothing on GitHub, so the hourly limit doesn't hold it.
    if engine.store.state_path(outcomes.SAVED).exists() or not engine.github_meter().held() and outcomes_waiting(engine, cfg):
        on_its_own("outcome-look")


COMMANDS = {"outcome-look": Command(USAGE, 0, outcome_look, does="What it does: Reads on GitHub what became of merged PRs, such as a revert, and logs it. Workshop starts it by itself.\nNext: Each run stays at its step.\nUndo: None, as the log only grows.")}

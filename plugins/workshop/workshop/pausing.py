"""Where the tick lets a waiting command go: docs/reference/commands.md, "When the tick lets go"."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import partial
from typing import Any

from . import launch
from .engine import Engine
from .engine_base import CANCELLED, MERGED_PRS, MERGING
from .pipeline import config
from .store import read_state

HELD = 10  # seconds in a row the tick has the lock before it lets a command go


class Ended(BaseException):
    """The tick is over in a pause. Not an Exception, so no handler takes it for a failure."""


def safe_points(engine: Engine, cfg: dict[str, Any]) -> Callable[..., None]:
    """What the tick calls at each safe point, with the part that comes next where one does. With no lock held it does nothing."""
    if not launch.HOLDING:
        return lambda following="": None
    turn = launch.HOLDING[-1]
    turn.away = partial(_away, engine)

    def pause(following: str = "") -> None:
        if not turn.wanted(HELD):
            if following:
                turn.at(following)
            return
        with turn.away():
            turn.pause()
            turn.part = following or turn.part  # after the release, so the hold that ends here leaves it out
            if not turn.take(launch.TICK_WAIT) or _changed(cfg):
                raise Ended

    return pause


def _changed(cfg: dict[str, Any]) -> bool:
    try:
        return config() != cfg
    except (OSError, ValueError):  # one that can't be read may say anything
        return True


def _merges(engine: Engine) -> dict[str, tuple[Any, ...]]:
    """What is saved of the merge of each PR."""
    saved = [read_state(engine.store, name) for name in (MERGING, CANCELLED, MERGED_PRS)]
    return {url: tuple(one.get(url) for one in saved) for one in saved for url in one}


@contextmanager
def _away(engine: Engine) -> Iterator[None]:
    """What the tick read before a pause is dropped after it, with each reason it had for a merge that changed."""
    before = _merges(engine)
    try:
        yield
    finally:
        engine.tools.cool()
        engine.looks.clear()
        after = _merges(engine)
        for url in before.keys() | after.keys():
            was, now = before.get(url), after.get(url)
            if was == now:
                continue
            layers = {url, *(layer for found in (was, now) if found and found[0] for layer in found[0].get("stack", {}))}
            for layer in layers:
                for reasons in (engine.holds, engine.verdicts, engine.next_up):
                    reasons.pop(layer, None)

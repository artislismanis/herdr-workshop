"""The looks of a timed tick, saved until they are applied: docs/reference/operator.md, "Saved looks"."""

import fcntl
import uuid
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from typing import Any

from .engine import Engine

FILE = "looks.json"
FORMAT = 1  # goes up where the shape of a saved look changes
KINDS = ("question", "stop", "decisions", "feature", "reconcile", "follow-ups")


def _same(look: dict[str, Any]) -> tuple[Any, ...]:
    """What makes two looks the same one, as two ticks can ask at once."""
    one = look["found"].get("id") if look["kind"] in ("reconcile", "follow-ups") else None
    return look["kind"], look["repo"], look["key"], one


@contextmanager
def _alone(engine: Engine) -> Iterator[None]:
    """A lock of its own, as a look is saved without the lock of the tick."""
    with (engine.store.root / "looks.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _read(engine: Engine) -> list[dict[str, Any]]:
    """A file that can't be read, or has another format, is dropped and logged."""
    try:
        saved = engine.store.read(FILE)
        if not saved:
            return []
        if saved["format"] != FORMAT or not all(look["kind"] in KINDS and isinstance(look["repo"], str) and isinstance(look["key"], str) and isinstance(look["id"], str) and "found" in look for look in saved["looks"]):
            raise ValueError("it has another format")
        return saved["looks"]
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as bad:
        engine.store.note("workshop", "looks", "check_failed", reason=f"saved looks: {FILE} is dropped, as it can't be used: {type(bad).__name__}: {bad}")
        engine.store.state_path(FILE).unlink(missing_ok=True)
        return []


def _write(engine: Engine, looks: list[dict[str, Any]]) -> None:
    if looks:
        engine.store.write(FILE, {"format": FORMAT, "looks": looks})
    else:
        engine.store.state_path(FILE).unlink(missing_ok=True)


def saved(engine: Engine) -> list[dict[str, Any]]:
    if not engine.store.state_path(FILE).exists():
        return []
    with _alone(engine):
        return _read(engine)


def save(engine: Engine, consulted: Iterable[tuple[str, str, str, Any]]) -> set[str]:
    """The ids of the looks this added."""
    added = [{"id": uuid.uuid4().hex, "repo": repo, "key": key, "kind": kind, "found": found} for repo, key, kind, found in consulted]
    if not added:
        return set()
    with _alone(engine):
        newer = [_same(look) for look in added]
        _write(engine, [look for look in _read(engine) if _same(look) not in newer] + added)
    return {look["id"] for look in added}


def taken(engine: Engine, own: set[str]) -> Iterator[tuple[str, str, str, Any, bool]]:
    """Each saved look, oldest first, out of the file before it is handed over, so it is applied at most once. The last item says whether an earlier tick saved it."""
    while engine.store.state_path(FILE).exists():
        with _alone(engine):
            if not (looks := _read(engine)):
                return
            look = looks.pop(0)
            _write(engine, looks)
        yield look["repo"], look["key"], look["kind"], look["found"], look["id"] not in own

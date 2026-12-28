"""Saves each error of the board: board_errors.md."""

import contextlib
import json
import os
import sys
import threading
import time
import traceback
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from .. import old_names
from ..events import Event, Field
from ..launch import STARTED, config
from ..pipeline import state_root
from ..store import FORMAT, Store, utc, write_json
from .hide_tokens import NAMED, hide

FILE = "board-errors.json"
LIMIT = 64_000  # bytes of the file, past which the oldest error goes
MESSAGE, TRACE = 500, 4_000  # characters kept of each, so that one error always fits
PACKAGE = Path(__file__).resolve().parents[1]
LOCK = threading.Lock()  # the board saves from two threads
CAUGHT: list[Exception] = []  # what `dispatch` caught of a board, whose trace its exit code would lose


class Refused(Exception):
    """A board that ended with an exit code and printed why."""


def _secrets(table: Any, name: str = "") -> Iterator[str]:
    if isinstance(table, dict):
        for key, value in table.items():
            yield from _secrets(value, key)
    elif isinstance(table, list):
        for value in table:
            yield from _secrets(value, name)
    elif isinstance(table, str) and NAMED.search(name):
        if name.endswith("_file"):
            with contextlib.suppress(OSError, UnicodeError):
                yield from Path(table).expanduser().read_text(encoding="utf-8").split()
        else:
            yield table


def hidden(text: str) -> str:
    """`text` with no token of a known shape, of the config or of the environment."""
    try:
        cfg = config()
    except Exception:  # a config that can't be read may be the error being saved
        cfg = {}
    for secret in _secrets([cfg, dict(os.environ)]):
        if len(secret) >= 8:  # a shorter one would blank ordinary words
            text = text.replace(secret, "<hidden secret>")
    return hide(text)


def words(failed: BaseException) -> str:
    """The error on one line."""
    return " ".join(hidden(f"{type(failed).__name__}: {failed}").split())[:MESSAGE]


def _place(failed: BaseException) -> str:
    """Where it failed: the deepest line of workshop's own, or else the deepest of all."""
    frames = traceback.extract_tb(failed.__traceback__)
    ours = [frame for frame in frames if Path(frame.filename).is_relative_to(PACKAGE)]
    if not frames:
        return words(failed) if isinstance(failed, Refused) else ""
    frame = (ours or frames)[-1]
    return f"{Path(frame.filename).name}:{frame.lineno}"


def _saved(path: Path) -> dict[str, Any]:
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
        return found if isinstance(found["errors"], list) else {"errors": []}
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        return {"errors": []}


def _write(root: Path, data: dict[str, Any]) -> None:
    if next(old_names.unmoved(root, FORMAT), ""):  # docs/reference/run-files.md
        raise OSError("the saved files have an old format")
    while len(data["errors"]) > 1 and len(json.dumps(data, indent=2)) > LIMIT:
        data["errors"].remove(min(data["errors"], key=lambda one: one["last"]))
    write_json(root / FILE, data)


def save(root: Path, failed: BaseException, at: float | None = None, fatal: bool = False) -> None:
    """Keeps the error in the file, and logs a line where it's a new one. It never raises, so it can't end the board or take the place of `failed`."""
    try:
        at = time.time() if at is None else at
        name = f"{type(failed).__name__} at {hidden(_place(failed))}"
        with LOCK:
            root.mkdir(parents=True, exist_ok=True)
            data = _saved(root / FILE)
            old = next((one for one in data["errors"] if one["id"] == name), None)
            entry = {
                "id": name,
                "error": words(failed),
                "trace": hidden("".join(traceback.format_exception(failed)))[-TRACE:],
                "first": old["first"] if old else utc(at),
                "last": utc(at),
                "commit": STARTED,
                "count": old["count"] + 1 if old else 1,
            }
            data["errors"] = [one for one in data["errors"] if one is not old] + [entry]
            if fatal:
                data["stopped"] = utc(at)
            _write(root, data)
            if not old:
                store = Store(root)
                store.note("workshop", "board", "board_error", error=f"{name}: {entry['error']}", file=str(root / FILE))
    except Exception:  # the board goes on as it would with the save working
        pass


def unsaid(root: Path) -> str:
    """When the board last stopped on an error and where that is saved, the first time it's asked."""
    said = ""
    with contextlib.suppress(Exception), LOCK:  # as `save`
        data = _saved(root / FILE)
        if at := data.pop("stopped", ""):
            said = f"The board stopped at {at} on an error. It is saved in {root / FILE}"
            _write(root, data)
    return said


class _Tee:
    """Passes on what is printed and keeps the end of it."""

    def __init__(self, out: Any) -> None:
        self.out, self.said = out, ""

    def write(self, text: str) -> int:
        self.said = (self.said + text)[-MESSAGE:]
        return self.out.write(text)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.out, name)


def watched(run: Callable[[], int]) -> int:
    """Runs `workshop board`, and saves what ends it with its exit code unchanged. `ctrl+c` is no error."""
    CAUGHT.clear()
    tee = _Tee(sys.stderr)
    try:
        with contextlib.redirect_stderr(tee):
            code = run()
    except Exception as failed:
        save(state_root(), failed, fatal=True)
        raise
    if code:
        save(state_root(), CAUGHT[-1] if CAUGHT else Refused(tee.said.strip()), fatal=True)
    return code


EVENTS = {"board_error": Event("2026-12-28", "The board saved an error it hadn't saved yet.", {"error": Field("its type, where it failed and what it said"), "file": Field("the file that holds its trace")})}

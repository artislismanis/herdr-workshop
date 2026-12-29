"""Put a stopped or finished run aside, so the tick leaves it to you: hold.md."""

from collections.abc import Callable
from typing import Any

from ..engine import Engine
from ..engine_base import at_gate, spoken
from ..events import Event, Field
from ..reason_codes import ON_HOLD
from ..shell import ToolError
from . import Command

USAGE = "hold <[repo/]key> <reason> | hold off <[repo/]key>"


def hold(engine: Engine, argv: list[str]) -> str:
    off = argv[1] == "off"
    if off and len(argv) != 3:
        raise ToolError(f"Say `workshop {USAGE}`.")
    run = engine.store.find(argv[2] if off else argv[1])
    name = f"{run.repo}/{run.key}"
    if off:
        if not run.hold_reason:
            raise ToolError(f"{name} has no hold.")
        run.hold_reason = ""
        if run.code_before_hold:
            run.reason_code, run.code_before_hold = run.code_before_hold, ""
        engine.save(run)
        if at_gate(run):
            engine.store.event(run, "hold_ended", reason=spoken(run.said_outside) or run.reason)
        return f"Took {name} off hold."
    reason = " ".join(" ".join(argv[2:]).split())
    if not reason:
        raise ToolError("Say why, as `status` gives the reason.")
    if not engine.holdable(run):
        raise ToolError(f"{name} isn't stopped and has no open PR of its own, so there's nothing to hold.")
    run.hold_reason, run.hold_since = reason, engine.clock()
    if run.reason_code != ON_HOLD:
        run.reason_code, run.code_before_hold = ON_HOLD, run.reason_code
    engine.save(run)
    return f"{name} is on hold: {reason}"


def hold_command(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> None:
    locked(lambda: print(hold(engine, argv)))


EVENTS = {
    "hold_ended": Event("2026-12-28", "`workshop hold off` ended the hold on a run that waits at a gate.", {"reason": Field("what the gate asks")}),
    "hold_began": Event("2026-12-29", "A run went on hold, or a hold on it started again.", {"reason": Field("why it's held")}),
    "hold_over": Event("2026-12-29", "A hold on a run ended, however it ended.", {}),
}

COMMANDS = {"hold": Command(USAGE, 2, hold_command, does="What it does: Puts aside a stopped run, or a finished one with an open PR. The tick then doesn't retry or resume it, and picks no merge of its PR. Some acts still go on. A merge that has its go still lands. The watch on the PR still starts fixes and replies, which can push. A branch in a stack still follows the PR below it, by a force-push. It stops no run that is at work. `hold off` takes the hold away.\nNext: The run stays at its step. The hold also ends once the run is set going.\nUndo: `workshop hold off <key>`.")}

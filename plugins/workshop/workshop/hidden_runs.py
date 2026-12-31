"""Runs the hidden tests of one proof, one after another, on one claim of cores: docs/reference/commands.md, "Sharing the cores"."""

import contextlib
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from .tools import KILL_GRACE, Tools

CHANGED_FILES = 3  # the exit code where the files differ from the tree the proof began with
STOP_GRACE = KILL_GRACE - 5  # under what `stop_command` gives this process, so the test is killed before this is
MAIN = "import sys; sys.path.insert(0, sys.argv.pop(1)); from workshop.hidden_runs import main; sys.exit(main(sys.argv[1:]))"


def launch(spec: Path) -> list[str]:
    """What goes in front of the test command, for `start_command` to run it once for each test in the spec."""
    return [sys.executable, "-E", "-B", "-P", "-c", MAIN, str(Path(__file__).resolve().parents[1]), str(spec)]


def _write(path: Path, text: str) -> None:
    """Whole or not at all, as the tick can read it at any time."""
    new = path.with_name(f"{path.name}.new")
    new.write_text(text, encoding="utf-8")
    os.replace(new, path)


def _signalled(group: int, number: int) -> bool:
    """Whether the group still had a process to signal."""
    try:
        os.killpg(group, number)
    except ProcessLookupError:
        return False
    return True


def _end(child: subprocess.Popen[bytes], grace: float) -> None:
    """Ends the test with all it started in its process group, which a trap gets the grace to clean up in."""
    for number, seconds in ((signal.SIGTERM, grace), (signal.SIGKILL, grace)):
        until = time.monotonic() + seconds
        if not _signalled(child.pid, number):
            break
        while time.monotonic() < until:
            child.poll()  # or an ended test stays in its group until it's waited for
            if not _signalled(child.pid, 0):
                return
            time.sleep(0.05)
    child.wait()


def _one(command: list[str], test: dict[str, str], limit: float, stopped: list[int]) -> str:
    """The exit code a shell would give, or `timeout`. A signal to stop ends the test too, as its group is its own."""
    with open(test["log"], "ab") as log:  # appending, so what a stopped test prints while it cleans up lands at the end
        child = subprocess.Popen(command, env=os.environ | {"TEST": test["test"]}, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, process_group=0)
    until = time.monotonic() + limit
    while child.poll() is None and not stopped and time.monotonic() < until:
        with contextlib.suppress(subprocess.TimeoutExpired):
            child.wait(0.1)
    if child.returncode is None:
        _end(child, STOP_GRACE if stopped else KILL_GRACE)
        return "timeout"
    return str(child.returncode if child.returncode >= 0 else 128 - child.returncode)


def main(argv: list[str]) -> int:
    """`argv` is the spec, then the command. Its folder is the worktree."""
    stopped: list[int] = []
    signal.signal(signal.SIGTERM, lambda number, frame: stopped.append(number))
    spec_path, *command = argv
    spec: dict[str, Any] = json.loads(Path(spec_path).read_text(encoding="utf-8"))
    tools = Tools()
    for test in spec["tests"]:
        if tools.proof_snapshot(Path.cwd()) != spec["tree"]:
            return CHANGED_FILES
        if stopped:
            break
        _write(Path(spec["line"]), str(time.time()))  # the tick times this test from here
        Path(test["log"]).write_bytes(b"")
        result = _one(command, test, spec["limit"], stopped)
        if stopped:
            break
        _write(Path(test["exit"]), f"{result}\n")
    return 128 + stopped[0] if stopped else 0

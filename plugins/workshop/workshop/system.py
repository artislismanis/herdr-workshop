"""What the machine has to give, from /proc, to see whether WSL needs more."""

import os
import time
from collections.abc import Callable, Collection
from pathlib import Path
from typing import Any

from .shell import ToolError

EVERY = 2  # seconds, so a key press can't shrink the sample to nothing
MARK = "WORKSHOP_STEP_MARK"  # in the env of the commands a step's agent runs, and so of all they start


def agents_open(proc: Path = Path("/proc")) -> int:
    """Every Claude open on this machine, working or not, so work outside the workshop shows too."""
    found = 0
    for name in proc.glob("[0-9]*/comm"):
        try:
            found += name.read_text(encoding="utf-8", errors="replace").strip() == "claude"
        except OSError:
            continue  # it ended while we looked
    return found


def marked(mark: str, proc: Path = Path("/proc")) -> list[str]:
    """Each running process started with this mark, as `pid command`. A child keeps it through nohup, setsid and a double fork."""
    wanted, found = f"{MARK}={mark}".encode(), []
    for folder in proc.glob("[0-9]*"):
        try:
            if wanted not in (folder / "environ").read_bytes().split(b"\0"):
                continue
            command = (folder / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace").strip()
        except OSError:
            continue  # it ended while we looked, or it's not ours to read
        found.append(f"{folder.name} {command[:200]}")
    return sorted(found)


def working_in(folder: Path, spared: set[int], proc: Path = Path("/proc"), daemons: Collection[str] = ()) -> list[str]:
    """Each running process whose working folder is this one or below it, as `pid name`, less the spared. One of ours that hides its folder counts too, as it can be in there. One of another user is left out, as is the daemon of `hunk` that one of the panes in `daemons` started."""
    if not (proc / "self").exists():
        raise ToolError(f"{proc} can't be read, so nobody knows what runs in {folder}")
    found, real = [], folder.resolve()
    for one in proc.glob("[0-9]*"):
        try:
            if int(one.name) not in spared and Path(os.readlink(one / "cwd")).is_relative_to(real) and not _daemon_of(one, daemons):
                found.append(f"{one.name} {(one / 'comm').read_text(encoding='utf-8', errors='replace').strip()}")
        except PermissionError:
            if name := _hidden(one):
                found.append(f"{one.name} {name}, whose folder can't be read")
        except (FileNotFoundError, ProcessLookupError):
            continue  # it ended while we looked
    return sorted(found)


def in_session(leader: int, spared: Collection[int]) -> list[str]:
    """Each running process in the session of this shell, as `pid name`, less the spared. That is all that runs in its pane. What `setsid` started has left the pane."""
    found = []
    for one in Path("/proc").glob("[0-9]*"):
        pid = int(one.name)
        try:
            if pid not in spared and os.getsid(pid) == leader and (one / "cmdline").read_bytes():  # empty once it has ended
                found.append(f"{one.name} {(one / 'comm').read_text(encoding='utf-8', errors='replace').strip()}")
        except (FileNotFoundError, ProcessLookupError):
            continue  # it ended while we looked
    return sorted(found)


def _daemon_of(one: Path, panes: Collection[str]) -> bool:
    """Whether this is `hunk daemon serve`, started from one of these panes, as its environment says."""
    if not panes:
        return False
    name, *rest = (one / "cmdline").read_bytes().split(b"\0")
    if os.path.basename(name) != b"hunk" or rest != [b"daemon", b"serve", b""]:
        return False
    environ = (one / "environ").read_bytes().split(b"\0")
    return any(f"HERDR_PANE_ID={pane}".encode() in environ for pane in panes)


def _hidden(one: Path) -> str:
    """The name of a process of ours, or "" for one of another user or one that ended. systemd's own pair for each login always hides its folder, and would keep every worktree."""
    try:
        said = dict(line.split(":", 1) for line in (one / "status").read_text(encoding="utf-8", errors="replace").splitlines() if ":" in line)
        manager = (one / "cgroup").read_text(encoding="utf-8").strip().endswith(f"/user@{os.getuid()}.service/init.scope")
    except (FileNotFoundError, ProcessLookupError):
        return ""
    return "" if manager or str(os.getuid()) not in said["Uid"].split() else said["Name"].strip()


def meminfo(proc: Path = Path("/proc")) -> dict[str, int]:
    return {line.split(":")[0]: int(line.split()[1]) for line in (proc / "meminfo").read_text(encoding="utf-8").splitlines() if line.endswith("kB")}


def cpu_ticks(proc: Path = Path("/proc")) -> tuple[int, int, int]:
    """The idle ticks and all ticks of the processors since the machine started, and the number of cores."""
    lines = (proc / "stat").read_text(encoding="utf-8").splitlines()
    ticks = [int(n) for n in lines[0].split()[1:9]]
    return ticks[3] + ticks[4], sum(ticks), sum(line.startswith("cpu") for line in lines) - 1


def load_5m(proc: Path = Path("/proc")) -> float:
    return float((proc / "loadavg").read_text(encoding="utf-8").split()[1])


def waited_total(resource: str, proc: Path = Path("/proc")) -> int | None:
    """The microseconds since the machine started in which some task waited for `cpu`, `memory` or `io`, or None where Linux doesn't say."""
    try:
        lines = {words[0]: words[1:] for line in (proc / "pressure" / resource).read_text(encoding="utf-8").splitlines() if (words := line.split())}
        return int(dict(word.split("=", 1) for word in lines["some"])["total"])
    except (OSError, ValueError, KeyError):
        return None


def percent(part: float, whole: float) -> float:
    """Kept from 0 to 100, as a counter of the system can step back."""
    return min(100.0, max(0.0, 100 * part / whole))


class Meter:
    """Peaks last as long as the board stays open."""

    def __init__(self, proc: Path = Path("/proc"), clock: Callable[[], float] = time.time) -> None:
        self.proc, self.clock = proc, clock
        self.at, self.idle, self.total = 0.0, 0, 0
        self.found: dict[str, Any] = {}

    def _memory(self) -> tuple[float, float]:
        fields = meminfo(self.proc)
        total = fields["MemTotal"]
        return 100 * (1 - fields["MemAvailable"] / total), total / 1024 / 1024

    def _cpu(self) -> tuple[float, int]:
        idle, total, cores = cpu_ticks(self.proc)
        used = 100 * (1 - (idle - self.idle) / (total - self.total)) if self.total and total > self.total else self.found.get("cpu", 0.0)
        self.idle, self.total = idle, total
        return used, cores

    def read(self) -> dict[str, Any]:
        if self.clock() - self.at < EVERY:
            return self.found
        self.at = self.clock()
        try:
            cpu, cores = self._cpu()
            ram, memory = self._memory()
        except (OSError, ValueError, KeyError, IndexError):
            return {}  # not Linux, or /proc changed: the board goes without
        self.found = {"cpu": cpu, "cores": cores, "ram": ram, "memory": memory, "cpu_peak": max(cpu, self.found.get("cpu_peak", 0)), "ram_peak": max(ram, self.found.get("ram_peak", 0))}
        return self.found

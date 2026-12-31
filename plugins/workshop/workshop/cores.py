"""One pool of cores for every test run on the machine. See docs/reference/commands.md, "Sharing the cores"."""

import contextlib
import fcntl
import json
import os
import re
import sys
import time
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import IO, Any

from .launch import Turn, bad_cores, waiting
from .pipeline import config, config_path
from .store import TOP, Store, item_runs

POOL = "cores"  # folder under the folder of the line
COUNT = "WORKSHOP_CORES"  # set for a test run: how many cores it was given
HELD = "WORKSHOP_CORES_HELD"  # set for what runs inside, as <folder of the pool>:<pid of the holder>
FULL_NEEDS = 4  # cores a full suite waits for, or its whole share where that is smaller
FEW = 4  # cores a run of named files asks for where its command names no number of workers
LOOKS = 5  # tries, 10 ms apart, that `look` gives a busy pool
CAPPED = Path(__file__).resolve().parent / "capped"  # the pytest plugin, and the `bats` in front of the real one
BROKEN = (OSError, ValueError, KeyError, TypeError, AttributeError)  # what a missing or half written record raises


def default_size() -> int:
    """Three quarters of the cores, so some are left for the rest of the machine."""
    return max(1, (os.cpu_count() or 1) * 3 // 4)


def pool_size() -> int:
    """`test_cores`, or the default where there's no config to read. Raises ValueError for a bad one."""
    try:
        cfg = config()
    except (OSError, ValueError) as failed:
        print(f"workshop suite: can't read {config_path()} ({failed}), so test_cores is the default, {default_size()}.", file=sys.stderr)
        return default_size()
    if bad := bad_cores(cfg):
        raise ValueError(f"{config_path()}: {bad}")
    return cfg.get("test_cores", default_size())


def asked(argv: list[str]) -> int:
    """The most workers the command names, or 0 where it names none. In what `sh -c` gets, only calls of `pytest` and `bats` count, as `tail -n 5` counts lines. A script's own are out of sight."""
    from .features.test_minutes import opened  # here, as `workshop update` loads no feature file
    from .tools import STEP  # here, as what it imports leads back to this file

    found = [0]
    for call in opened(argv):
        for words in opened(["sh", "-c", *call[1:]]) if call[0] == STEP else [call]:
            at = next((at for at, word in enumerate(words) if Path(word).name.split("@")[0] in ("pytest", "bats")), 0 if words is argv else len(words))
            found += map(int, re.findall(r"^(?:-n|--numprocesses|-j|--jobs)[\n=]?(\d+)$", "\n".join(words[at + 1 :]), re.MULTILINE))
    return max(found)


def waited(seconds: float) -> str:
    """What a report says of a wait for cores, or nothing where there was none."""
    if seconds <= 0:
        return ""
    span = f"{max(1, round(seconds))} seconds" if seconds < 120 else f"{seconds / 60:.0f} minutes"
    return f"Test runs waited for cores for {span}."


def waited_in(notes: Iterable[Path]) -> str:
    """The same, from the files that test runs leave their seconds in."""
    seconds = 0.0
    for note in notes:
        with contextlib.suppress(FileNotFoundError, ValueError):  # it never waited, or was stopped while it did
            seconds += float(note.read_text(encoding="utf-8"))
    return waited(seconds)


def use(given: list[int]) -> None:
    """Keeps this process, and so what it becomes, on the cores it was given, with that many workers."""
    os.sched_setaffinity(0, given)
    os.environ[COUNT] = os.environ["PYTEST_XDIST_AUTO_NUM_WORKERS"] = str(len(given))
    os.environ["PATH"] = f"{CAPPED / 'bin'}{os.pathsep}{os.environ.get('PATH', os.defpath)}"
    os.environ["PYTHONPATH"] = os.pathsep.join(filter(None, [os.environ.get("PYTHONPATH"), str(CAPPED)]))


def _note(text: str) -> dict[str, Any]:
    try:
        found = json.loads(text)
    except ValueError:  # half written, by a process that was killed
        return {}
    return found if isinstance(found, dict) else {}


@contextlib.contextmanager
def _alone(pool: Path) -> Iterator[None]:
    """One look at the cores at a time, as each tries the lock of every core."""
    with (pool / "lock").open("a") as mutex:
        fcntl.flock(mutex, fcntl.LOCK_EX)
        yield


def _held(pool: Path) -> dict[int, dict[str, Any]]:
    """The note on each core that a process has. The system frees the lock as that process ends, however it ends."""
    found = {}
    for path in pool.glob("core-*"):
        with path.open("r") as core:
            try:
                fcntl.flock(core, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                found[int(path.name.partition("-")[2])] = _note(core.read())
    return found


def held_above(pool: Path) -> bool:
    """Whether a process above this one still has cores, which this one then uses."""
    root, _, pid = os.environ.get(HELD, "").rpartition(":")
    if not (root == str(pool) and pid.isdigit() and pool.is_dir()):
        return False
    with _alone(pool):
        return any(note.get("pid") == int(pid) for note in _held(pool).values())


def _locked(path: Path) -> bool:
    with path.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
    return False


def _top(store: Store, ids: set[str]) -> set[str]:
    """The runs that are the top item's, among its own run while that lives and `ids`, each `repo/key`. Empty where no top item can be read. It reads those runs alone, as the state folder holds hundreds."""
    try:
        name, _, key = json.loads((store.root / TOP).read_text(encoding="utf-8"))["item"].partition("/")
    except BROKEN:
        return set()
    runs = []
    for one in {f"{name}/{key}", f"{name}/prep-{key}", *ids} - {""}:
        repo, _, k = one.partition("/")
        with contextlib.suppress(*BROKEN):
            runs.append(store.load(repo, k))
    own, helpers = item_runs(runs, name, key)
    return {f"{run.repo}/{run.key}" for run in [*helpers, *([own] if own and not own.over else [])]}


def look(pool: Path) -> tuple[int, int] | None:
    """How many test runs have cores and how many wait in the queue, or None where the pool stays busy, as this must not wait for it."""
    if not pool.is_dir():
        return 0, 0
    with (pool / "lock").open("a") as mutex:
        for _ in range(LOOKS):
            try:
                fcntl.flock(mutex, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                time.sleep(0.01)
                continue
            return len({note.get("pid") for note in _held(pool).values()}), sum(1 for _ in waiting(pool / "queue"))
    return None


class Want:
    """One test run's place in the queue, until it has its cores and, for a full suite, the line. Both come at once, so no run holds one while it waits for the other."""

    def __init__(self, pool: Path, store: Store, run: str, line: Turn | None, full: bool, inside: bool, asks: int, size: int) -> None:
        self.pool, self.store, self.run, self.line = pool, store, run, line
        self.full, self.inside, self.asks, self.size = full, inside, asks, size
        self.queue = Turn(pool)
        self.locks: list[IO] = []
        self.given: list[int] = []
        self.short = False  # whether the last look found it waiting for cores, and not for the line

    def __enter__(self) -> "Want":
        self.pool.mkdir(parents=True, exist_ok=True)
        self.queue.join(json.dumps({"run": self.run, "full": self.line is not None, "inside": self.inside}))
        return self

    def __exit__(self, *failed: object) -> None:
        self.queue.leave()

    def take(self) -> bool:
        """Takes what it needs where it's this one's turn. The top item's go first, and before them what already has cores and wants the line alone. Then in the order they came."""
        with _alone(self.pool):
            entries = {}
            for path in waiting(self.pool / "queue", self.queue.place):
                with contextlib.suppress(FileNotFoundError):
                    entries[path] = _note(path.read_text(encoding="utf-8"))
            held = _held(self.pool)
            top = _top(self.store, {str(note.get("run", "")) for note in [*entries.values(), *held.values()]})
            busy = _locked(self.pool.parent / "lock")
            order = sorted(entries, key=lambda path: (0 if entries[path].get("inside") else 1 if entries[path].get("run") in top else 2, path.name))
            first = next((path for path in order if not (busy and entries[path].get("full"))), None)
            self.short = not (self.inside or busy and self.line)
            if first != self.queue.place:
                return False
            if self.inside:
                return self._take_line()
            return self._take_cores(held, top)

    def _take_line(self) -> bool:
        if self.line and not self.line.try_take():
            return False
        if self.line:
            self.locks.append(self.line.lock)
        return True

    def _take_cores(self, held: dict[int, dict[str, Any]], top: set[str]) -> bool:
        """While the top item has a live run, all the others together have at most half the pool."""
        allowed = sorted(os.sched_getaffinity(0))
        size = min(self.size, len(allowed))
        capped = bool(top) and self.run not in top
        share = max(1, size // 2) if capped else size
        free = [cpu for cpu in allowed if cpu not in held]
        room = min(self.size - len(held), len(free))
        if capped:
            room = min(room, share - sum(note.get("run") not in top for note in held.values()))
        asks = min(self.asks or share, share)
        if room < (min(FULL_NEEDS, asks) if self.full else 1) or not self._take_line():
            return False
        self.given = free[: min(room, asks)]
        for cpu in self.given:
            core = (self.pool / f"core-{cpu}").open("a")
            fcntl.flock(core, fcntl.LOCK_EX | fcntl.LOCK_NB)
            core.truncate(0)
            core.write(json.dumps({"pid": os.getpid(), "run": self.run}))
            core.flush()
            self.locks.append(core)
        return True

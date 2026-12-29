"""One full test suite at a time on the machine, and every test run on its share of the cores. See docs/reference/commands.md, "workshop suite"."""

import contextlib
import fcntl
import json
import os
import re
import select
import signal
import stat
import sys
import time
from collections.abc import Set
from pathlib import Path
from typing import IO, Any

from . import cores
from .launch import Turn, busy, holder
from .pipeline import state_root
from .shell import ToolError
from .store import Run, Store, copies, note_of
from .tools import HUNG, KILL_GRACE

HELD = "WORKSHOP_SUITE_HELD"  # set for what runs inside the line, as <folder>:<pid of the holder>
IDLE = "WORKSHOP_SUITE_IDLE"  # seconds without progress before a suite is stopped, 180 where it isn't set
LIMIT = "WORKSHOP_SUITE_LIMIT"  # seconds a suite has the line at most, 2700 where it isn't set
STARTS = ("pytest", "bats", "npm test", "npm run", "npx", "uv run", "uvx", "poetry run", "python -m pytest", "python -m unittest", "./lint.sh")
WAITS = "waits"  # a note for each wait in line, named by its start, holding its folder and last touched as it ended
CORES_WAITS = "cores-waits"  # the same, for the part of a wait that was for cores
WAITS_KEPT = 30 * 24 * 60 * 60  # seconds, far past any step


def line_root() -> Path:
    """Under HOME and not the state folder, so a workshop with a state of its own still waits in the same line."""
    return Path.home() / ".local" / "state" / "workshop-suite"


def accepted(argv: list[str]) -> bool:
    """Whether `argv` starts like a test suite. Nothing after the start is read: docs/reference/commands.md."""
    if argv[0] in ("bash", "sh"):  # +c runs a string as -c does, and a bare name is looked up on PATH
        script = "".join(argv[1:2])
        return script[:1] not in ("", "-", "+") and ("/" in script or "." in script)
    named = ["python" if re.fullmatch(r"python(\d+(\.\d+)*)?", Path(argv[0]).name) else argv[0], *argv[1:]]
    return any(named[: len(start)] == start for start in map(str.split, STARTS))


def program(what: str) -> str:
    """The name alone, as an argument can hold a token."""
    return Path(what.split()[0]).name


def holding() -> dict[str, Any]:
    """What has the line, since when and in which folder. Empty where nothing has it."""
    held = holder(line_root())
    try:
        return {"command": program(held["what"]), "since": held["since"], "folder": os.readlink(f"/proc/{held['pid']}/cwd")} if held else {}
    except (FileNotFoundError, ProcessLookupError, PermissionError):  # it ended, or the pid is another user's by now
        return {}


def _inside(folder: str, worktree: str | Path) -> bool:
    return Path(folder).is_relative_to(Path(worktree).resolve())


def run_in(runs: list[Run], folder: str) -> Run | None:
    """The run whose worktree this folder is in, or whose test copy: features/leftovers.md."""
    if not _inside(folder, copies()):
        return next((run for run in runs if run.worktree and _inside(folder, run.worktree)), None)
    copy = copies().resolve() / "".join(Path(folder).relative_to(copies().resolve()).parts[:1])
    try:
        note = json.loads(note_of(copy).read_text(encoding="utf-8"))
        return next((run for run in runs if (run.repo, run.key) == (note["repo"], note["work_item"])), None)
    except cores.BROKEN:  # a copy with no note of an agent beside it, which is a person's own
        return None


def _mark_wait(note: Path, folder: str) -> None:
    """Called at each look, so the wait of a killed process counts up to its end."""
    try:
        os.utime(note)
    except FileNotFoundError:
        note.parent.mkdir(exist_ok=True)
        for old in note.parent.iterdir():
            with contextlib.suppress(OSError):  # another one cleared it, or it is no note
                if time.time() - old.stat().st_mtime > WAITS_KEPT:
                    old.unlink()
        note.write_text(folder, encoding="utf-8")


def waits(worktree: Path, since: float, kind: str = WAITS) -> list[tuple[float, float]]:
    """The start and end of each wait from this worktree that ended after `since`: every wait, or with `CORES_WAITS` the ones for cores."""
    found = []
    for note in (line_root() / kind).glob("*-*"):
        with contextlib.suppress(OSError, ValueError):  # cleared meanwhile, or no note of ours, which must not stop every step
            if (until := note.stat().st_mtime) > since and _inside(note.read_text(encoding="utf-8"), worktree):
                found.append((float(note.name.partition("-")[0]), until))
    return found


def in_line(spans: list[tuple[float, float]], since: float, until: float) -> float:
    """The seconds between `since` and `until` that the waits take up, once where they overlap."""
    total = 0.0
    for start, end in sorted(spans):
        start, end = max(start, since), min(end, until)
        if end > start:
            total, since = total + end - start, end
    return total


def _identity(store: Store) -> tuple[str, str]:
    """The run this folder belongs to, as `repo/key` or nothing, and the folder its waits count for: the worktree of that run where this one is a test copy."""
    folder, panel = Path.cwd(), store.root / "panel"
    if folder.is_relative_to(panel):  # the checkout of an extra reviewer, which is no run's worktree
        return "".join(folder.relative_to(panel).parts[:1]).replace("--", "/", 1), str(folder)
    try:
        found = run_in(sorted(store.all(), key=lambda run: run.over), str(folder))
    except (*cores.BROKEN, ToolError):  # a broken run record must not stop every test run
        return "", str(folder)
    if not found:
        return "", str(folder)
    away = found.worktree and not _inside(str(folder), found.worktree)
    return f"{found.repo}/{found.key}", str(Path(found.worktree).resolve() if away else folder)


def _ready(argv: list[str], started: str, what: str, full: bool) -> list[IO]:
    """Waits for the cores of this run, and for the line where it is a full suite. Returns the locks to keep, none where a run above has all it needs."""
    root = line_root()
    root.mkdir(parents=True, exist_ok=True)
    pool = root / cores.POOL
    # A holder above this one already has the line, so waiting for it would never end.
    held = os.environ.get(HELD, "").rpartition(":")
    line = Turn(root, what) if full and not (held[0] == str(root) and held[2].isdigit() and holder(root).get("pid") == int(held[2])) else None
    inside = cores.held_above(pool)
    if inside and not line:
        return []
    store = Store(state_root(), make=False)
    who, folder = _identity(store)
    want = cores.Want(pool, store, who, line, full, inside, cores.asked(argv) or (0 if full else cores.FEW), 0 if inside else cores.pool_size())
    note = f"{time.time()}-{os.getpid()}"
    sidecar = Path(started).with_suffix(".cores") if started else None
    short_since, short_for, looked, told = "", 0.0, 0.0, False
    with want:
        while not want.take():
            now = time.monotonic()
            if not told:
                why = "No core is free for it yet." if want.short else busy(root)
                print(f"{'Waiting in line to run a full test suite' if full else 'Waiting for cores'}. {why}", file=sys.stderr, flush=True)
                told = True
            _mark_wait(root / WAITS / note, folder)
            if want.short:
                short_since = short_since or f"{time.time()}-{os.getpid()}"
                short_for += now - looked if looked else 0.0
                _mark_wait(root / CORES_WAITS / short_since, folder)
            looked = now if want.short else 0.0
            if sidecar:  # there while it waits for cores, so `qa` doesn't show as behind a full suite
                sidecar.touch() if want.short else sidecar.unlink(missing_ok=True)
            Path(os.devnull).write_text(".", encoding="utf-8")  # a byte written, so the watch of a suite above doesn't take this wait for a hang
            time.sleep(0.2)
    if looked:  # from the last look to the cores it got
        short_for += time.monotonic() - looked
        _mark_wait(root / CORES_WAITS / short_since, folder)
    if said := cores.waited(short_for):
        print(f"workshop suite: {said}", file=sys.stderr, flush=True)
    if sidecar:
        sidecar.write_text(str(short_for), encoding="utf-8")
    if want.given:
        cores.use(want.given)
        os.environ[cores.HELD] = f"{pool}:{os.getpid()}"
    if line:
        os.environ[HELD] = f"{root}:{os.getpid()}"
    return want.locks


def run(argv: list[str], started: str = "", what: str = "", limit: float = 0, full: bool = True) -> int:
    """Becomes `argv` once it has its cores, so it returns only if `argv` can't run. `started` is a file that gets the time it got them. A `limit` of 0 is none. Only a `full` suite waits in the line, and is stopped where it hangs."""
    idle = float(os.environ.get(IDLE) or 180) if full else 0
    what = what or Path(argv[0]).name  # not its arguments, as one can hold a token
    try:
        locks = _ready(argv, started, what, full)
    except OSError as failed:
        print(f"workshop suite: no test runs without its cores, and the files of the pool can't be used: {failed}", file=sys.stderr)
        return 1
    except ValueError as failed:
        print(f"workshop suite: {failed}", file=sys.stderr)
        return 2
    if locks:
        _keep([lock.fileno() for lock in locks], what, idle, limit if full else 0)
    if started:
        # Whole or not at all, as a part of the number would read as a time long past.
        Path(f"{started}.new").write_text(str(time.time()), encoding="utf-8")
        os.replace(f"{started}.new", started)
    for stream in (1, 2):  # else what the suite writes as it is stopped lands on top of the reason
        with contextlib.suppress(OSError):  # the caller closed it
            if stat.S_ISREG(os.fstat(stream).st_mode):
                fcntl.fcntl(stream, fcntl.F_SETFL, fcntl.fcntl(stream, fcntl.F_GETFL) | os.O_APPEND)
    # An exec keeps the ignored signals, and Python ignores these two itself.
    for number in (signal.SIGPIPE, signal.SIGXFSZ):
        signal.signal(number, signal.SIG_DFL)
    try:
        os.execvp(argv[0], argv)
    except OSError as failed:
        print(f"workshop suite: can't run {argv[0]}: {failed}", file=sys.stderr)
        return 127


def _keep(locks: list[int], name: str, idle: float, limit: float) -> None:
    """Leaves a process holding the locks until this one ends or is stopped. The suite can then be this very process, and nothing it leaves behind holds the line or a core."""
    top, taken = os.getpid(), time.monotonic()
    suite = os.pidfd_open(top)
    others = _tree(top).keys() - {top}  # a job of the shell that became this process is no part of the suite
    if middle := os.fork():
        os.close(suite)
        # A caller that ignores SIGCHLD leaves no child to wait for.
        with contextlib.suppress(ChildProcessError):
            os.waitpid(middle, 0)
        return
    # Forked twice, so the suite gets no child it never started. Its own session, so no signal to the suite's group frees the line early.
    os.setsid()
    if os.fork():
        os._exit(0)
    null = os.open(os.devnull, os.O_RDWR)
    for stream in (0, 1, 2):
        os.dup2(null, stream)
    # The caller's pipes must close when the suite ends, so nothing else stays open here.
    low = 3
    for kept in sorted((*locks, suite)):
        os.closerange(low, kept)
        low = kept + 1
    os.closerange(low, os.sysconf("SC_OPEN_MAX"))
    _watch(top, suite, name, idle, limit, others, taken)


def _watch(top: int, suite: int, name: str, idle: float, limit: float, others: Set[int], taken: float) -> None:
    """Never returns. With both an `idle` and a `limit` of 0 it only waits for the suite to end."""
    try:
        if (idle > 0 or limit > 0) and (why := _hung(top, suite, idle, limit, others, taken)):
            said = {"idle": f"it made no progress for {idle:g} seconds", "limit": f"it ran past the total limit of {limit:g} seconds"}[why]
            _stop(top, name, why, said, min(KILL_GRACE, idle) if idle > 0 else KILL_GRACE, int(time.monotonic() - taken), others)
    finally:  # a fault in the watch must neither free the line early nor go on to run the suite again
        select.select([suite], [], [])
        os._exit(0)


def _tree(top: int, others: Set[int] = frozenset()) -> dict[int, float]:
    """The CPU seconds of `top` and of each process under it, with those of the children each has seen end. Leaves out `others` and what they start."""
    found: dict[int, tuple[int, float]] = {}
    for stat in Path("/proc").glob("[0-9]*/stat"):
        with contextlib.suppress(FileNotFoundError, ProcessLookupError):
            fields = stat.read_bytes().rpartition(b")")[2].split()
            found[int(stat.parent.name)] = int(fields[1]), sum(map(int, fields[11:15])) / os.sysconf("SC_CLK_TCK")
    tree = [top] if top in found else []
    for pid in tree:  # grows as it goes
        tree += [child for child, (parent, _) in found.items() if parent == pid and child not in others]
    return {pid: found[pid][1] for pid in tree}


def _written(pid: int) -> int:
    """Every byte the process wrote, wherever its output goes."""
    try:
        return int(Path(f"/proc/{pid}/io").read_text(encoding="utf-8").split()[3])
    except (FileNotFoundError, ProcessLookupError, PermissionError):  # it ended, or runs as another user
        return 0


def _hung(top: int, suite: int, idle: float, limit: float, others: Set[int], taken: float) -> str:
    """Waits until the suite ends, which gives an empty string. `limit` says it had the line for that many seconds since `taken`, and `idle` that its whole tree wrote nothing and used under 1% of a core for `idle` seconds."""
    since, before = time.monotonic(), (0.0, -1)
    pause = min(5, *(seconds / 10 for seconds in (idle, limit) if seconds > 0))
    while not select.select([suite], [], [], pause)[0]:
        if 0 < limit <= time.monotonic() - taken:
            return "limit"
        if idle <= 0:
            continue
        tree = _tree(top, others)
        used = sum(tree.values()), sum(map(_written, tree))
        if used[1] != before[1] or abs(used[0] - before[0]) >= idle / 100:
            since, before = time.monotonic(), used
        elif time.monotonic() - since >= idle:
            return "idle"
    return ""


def _stop(top: int, name: str, why: str, reason: str, grace: float, held: int, others: Set[int]) -> None:
    """Stops the suite and what it started, each by a handle on the process, so a reused pid is never hit. Not its group, which can be the caller's."""
    handles: dict[int, int] = {}
    until = time.monotonic() + grace
    try:
        # Suspended as they are found, so none starts another unseen. A look that finds no new one ends it.
        while time.monotonic() < until:
            new = {}
            for pid in _tree(top, others):
                if pid not in handles:
                    with contextlib.suppress(ProcessLookupError):
                        new[pid] = os.pidfd_open(pid)
            tree = _tree(top, others)
            new = {pid: handle for pid, handle in new.items() if pid in tree}
            if not new:
                break
            handles |= new
            for handle in new.values():
                _signal(handle, signal.SIGSTOP)
        folder = os.readlink(f"/proc/{top}/cwd")
        with contextlib.suppress(OSError):  # the event says it too, where the output is closed or full
            said = os.open(f"/proc/{top}/fd/2", os.O_WRONLY | os.O_APPEND | os.O_NONBLOCK)
            os.write(said, f"\nworkshop suite: stopped {name}, as {reason}. It had the line for {held} seconds. Exit code {HUNG}.\n".encode())
            os.close(said)
    finally:  # a fault above must not leave the suite suspended, as it would hold the line for good
        # The top gets a signal no program uses, so the caller gets this exit code and not one the program picks as its children die. It goes on last: a parent that ends before its suspended child can get that child a SIGHUP.
        for pid, handle in reversed(handles.items()):
            _signal(handle, signal.SIGRTMAX if pid == top else signal.SIGTERM)
            _signal(handle, signal.SIGCONT)
    left, deadline = set(handles.values()), time.monotonic() + grace
    while left and (wait := deadline - time.monotonic()) > 0:
        left -= set(select.select(list(left), [], [], wait)[0])
    for handle in left:
        _signal(handle, signal.SIGKILL)
    store = Store(state_root())
    run = run_in(store.all(), folder)
    store.note(run.repo if run else "workshop", run.key if run else "suite", "suite_hung", command=name, held=held, why=why)


def _signal(handle: int, number: int) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):  # it ended, or runs as another user
        signal.pidfd_send_signal(handle, number)


def cli(args: list[str]) -> int:
    full = args[:1] != ["--files"]
    args = args if full else args[1:]
    argv = args[1:] if args[:1] == ["--"] else args
    if not argv:
        print("Usage: workshop suite [--files] -- <command> [arg...]", file=sys.stderr)
        return 2
    if not accepted(argv):
        starts = ", ".join(f"`{start}`" for start in STARTS)
        print(f"workshop suite: it runs a command that starts with {starts}, or `bash` or `sh` with the path of a script. Put any other test suite in a script and run that with `bash`.", file=sys.stderr)
        return 2
    return run(argv, limit=float(os.environ.get(LIMIT) or 2700), full=full)


def hold(args: list[str]) -> int:
    """For workshop's own test commands, which are the person's and so are not screened. `args` are the file that gets the start time, whether it is a full suite, and the command."""
    # The outer shell takes the exit code of a hung qa, so the person's own shell still runs its cleanup trap. Its own trap makes it wait for that.
    return run(["sh", "-c", 'trap : TERM; "$@"; exit $?', "sh", *args[2:]], started=args[0], what="qa", full=bool(args[1]))

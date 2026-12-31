"""Breaks each changed line, one at a time, and runs the tests that ran it: features/breaks.md. It calls no model."""

import argparse
import ast
import contextlib
import hashlib
import json
import os
import re
import select
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import tomllib
from collections import Counter, deque
from collections.abc import Callable, Generator, Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from . import cores, covering, gh_login, suite
from .pipeline import state_root
from .store import Store, write_whole

VERSION = 1  # of the saved results
SHAPE = {"base": str, "tree": str, "finished": bool, "minutes": float, "recorded": list, "notes": list}
NOTICED, MISSED, UNTRIED = "noticed", "not noticed", "not tried"
NO_TEST = "no test runs it"
STOPPED = "the script stopped before it"
RED = "its tests fail with nothing broken"
SLOW = "its tests ran past their time limit"
MOST_FILES = 100  # test files recorded, as the whole suite can take longer than the limit
SPARE = 10.0  # seconds a run on broken code has on top of three times its normal time, before it is stopped
SAVE_EVERY = 2.0  # seconds, as each save writes every break again
MARK = "WORKSHOP_BREAKS"  # in the env of every test run, and so of all it starts
RECORDER = Path(__file__).resolve().parent / "recorder"
DATA = {".toml", ".json", ".yaml", ".yml", ".ini", ".cfg"}
OTHER_CODE = {".sh", ".bash", ".zsh", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".go", ".rs", ".rb", ".java", ".c", ".h", ".cpp", ".lua", ".service", ".timer"}
DOCS = {".md", ".rst", ".txt", ".adoc"}
PYTESTS = {pattern: "python3 -m pytest {files}" for pattern in ("**/test_*.py", "**/*_test.py")}  # where the repo's `touched` names none
# What a test run keeps of the environment. Anything else can hold a token, or lead to your files.
KEPT = ("PATH", "LANG", "LANGUAGE", "LC_ALL", "LC_CTYPE", "TERM", "TZ", "USER", "LOGNAME", "SHELL", "MISE_DATA_DIR")
CACHES = {"UV_CACHE_DIR": ".cache/uv", "UV_TOOL_DIR": ".local/share/uv/tools", "UV_PYTHON_INSTALL_DIR": ".local/share/uv/python", "PYTHONUSERBASE": ".local"}  # so no run downloads them again
NO_BUS = "unix:path=/nonexistent"  # with none set, `gh` finds the bus by itself, and your login in the keyring behind it


@dataclass
class Break:
    path: str
    line: int
    what: str
    key: str  # stays the same while the code it breaks does, wherever that moves to, then its number among breaks of the same text
    result: str = UNTRIED
    why: str = STOPPED
    tests: list[str] = field(default_factory=list)


@dataclass
class Change:
    """A break, and what it takes to try it."""

    found: Break
    lines: range  # whose tests run it, or `range(0, 1)` for the tests that opened a data file
    inside: bool  # in the body of a function, so the tests of its lines are its tests
    source: bytes = b""  # the broken file, or nothing where it can't be tried


# The changed files.


def _git(folder: Path, *args: str, env: dict[str, str] | None = None) -> str:
    done = subprocess.run(["git", *args], cwd=folder, env=env, capture_output=True)
    if done.returncode != 0:
        raise OSError(f"git {args[0]} failed: {done.stderr.decode(errors='replace').strip()}")
    return done.stdout.decode(errors="surrogateescape")


def changed(repo: Path, before: str, after: str) -> dict[str, set[int]]:
    """The new or rewritten lines of each file that `after` still has, by its path there."""
    listed = iter(_git(repo, "diff", "--name-status", "-z", "-M", "--diff-filter=d", "--no-ext-diff", before, after).split("\0"))
    found = {}
    for status in listed:
        if not status:
            continue
        old = next(listed)
        new = next(listed) if status[0] in "RC" else old
        patch = _git(repo, "diff", "-U0", "-M", "--no-ext-diff", "--no-textconv", "--no-color", before, after, "--", f":(literal){old}", f":(literal){new}")
        hunks = re.findall(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@", patch, re.MULTILINE)
        found[new] = {line for first, many in hunks for line in range(int(first), int(first) + int(many or 1))}
    return found


def kind(path: str, data: bytes) -> str:
    """`python`, `data`, `code` that no Python test reads, or nothing for a test, a doc, a prompt or a binary file."""
    name, suffix = PurePosixPath(path).name, PurePosixPath(path).suffix
    tested = {"tests", "test", "__tests__"} & set(PurePosixPath(path).parts[:-1]) or re.fullmatch(r"test_.*\.py|.*_test\.py|conftest\.py|.*\.bats", name)
    if tested or suffix in DOCS or path.startswith("docs/") or b"\0" in data[:8000] or name.endswith("-lock.json"):
        return ""
    shebang = data.partition(b"\n")[0] if data.startswith(b"#!") else b""
    if suffix == ".py" or b"python" in shebang:
        return "python"
    if suffix in DATA:
        return "data"
    return "code" if suffix in OTHER_CODE or shebang else ""


# The breaks of one file.


def _short(text: bytes | str) -> str:
    text = " ".join((text.decode(errors="replace") if isinstance(text, bytes) else text).split()).replace("`", "'")
    return text if len(text) <= 70 else f"{text[:67]}..."


class _Python:
    def __init__(self, path: str, data: bytes, touched: set[int]) -> None:
        self.path, self.data, self.touched = path, data, touched
        self.starts = [0]
        for line in data.splitlines(keepends=True):
            self.starts.append(self.starts[-1] + len(line))
        self.found: list[Change] = []
        self.seen: dict[tuple[str, str], int] = {}
        self.statements: list[tuple[range, bool]] = []  # each changed statement, for those that no test runs

    def at(self, node: ast.AST) -> tuple[int, int]:
        return self.starts[node.lineno - 1] + node.col_offset, self.starts[node.end_lineno - 1] + node.end_col_offset

    def segment(self, node: ast.AST) -> bytes:
        start, end = self.at(node)
        return self.data[start:end]

    def add(self, what: str, anchor: bytes, lines: range, inside: bool, span: tuple[int, int], new: bytes, line: int = 0) -> None:
        source = self.data[: span[0]] + new + self.data[span[1] :]
        try:
            compile(source, self.path, "exec")
        except (SyntaxError, ValueError):  # not a break that Python can run
            return
        nth = self.seen[(what, _short(anchor))] = self.seen.get((what, _short(anchor)), 0) + 1
        key = _key(self.path, what, anchor.decode(errors="replace"), nth)
        first = line or min((n for n in lines if n in self.touched), default=lines.start)
        self.found.append(Change(Break(self.path, first, what, key), lines, inside, source))

    def visit(self, node: ast.AST, inside: bool) -> None:
        if isinstance(node, ast.stmt):
            self.statement(node, inside)
        if isinstance(node, ast.expr) and self.touched & set(range(node.lineno, node.end_lineno + 1)):
            self.expression(node, inside)
        within = inside or isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda)
        for name, value in ast.iter_fields(node):
            for child in value if isinstance(value, list) else [value]:
                if isinstance(child, ast.AST):
                    self.visit(child, within if name == "body" else inside)

    def statement(self, node: ast.stmt, inside: bool) -> None:
        body = getattr(node, "body", None)
        last = max(node.lineno, body[0].lineno - 1) if body else node.end_lineno
        header = range(node.lineno, last + 1)
        docstring = isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
        if self.touched & set(header) and not docstring:
            self.statements.append((header, inside))
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            self.function(node)
        if not self.touched & set(header):
            return
        lines, span = range(node.lineno, node.end_lineno + 1), self.at(node)
        if isinstance(node, ast.If) and not isinstance(node.test, ast.Constant):
            test = self.segment(node.test)
            self.add(f"check taken out: `if {_short(test)}` made `if False`", test, header, inside, self.at(node.test), b"False")
        elif isinstance(node, ast.Raise):
            self.add(f"check taken out: `{_short(self.segment(node))}` removed", self.segment(node), lines, inside, span, b"pass")
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            self.add(f"call taken out: `{_short(self.segment(node))}`", self.segment(node), lines, inside, span, b"pass")
        elif isinstance(node, ast.Return) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, bool):
            self.add(f"`return {node.value.value}` made `return {not node.value.value}`", self.segment(node), lines, inside, span, f"return {not node.value.value}".encode())

    def function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        body = node.body[1:] if isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant) else node.body
        nothing = all(isinstance(one, ast.Pass) or isinstance(one, ast.Return) and (one.value is None or isinstance(one.value, ast.Constant) and one.value.value is None) for one in body)
        if not body or nothing or not self.touched & set(range(node.lineno, node.end_lineno + 1)):
            return
        first = min([body[0].lineno, *(one.lineno for one in getattr(body[0], "decorator_list", []))])
        start = self.starts[first - 1] + body[0].col_offset
        yields = any(isinstance(one, ast.Yield | ast.YieldFrom) for one in _own(node))
        header = self.data[self.at(node)[0] : start].splitlines()[0]
        self.add(f"`{node.name}` does nothing", header, range(first, node.end_lineno + 1), True, (start, self.at(body[-1])[1]), b"return; yield" if yields else b"return None", line=node.lineno)

    def expression(self, node: ast.expr, inside: bool) -> None:
        lines, span, text = range(node.lineno, node.end_lineno + 1), self.at(node), self.segment(node)
        if isinstance(node, ast.BoolOp):
            joined = b" and " if isinstance(node.op, ast.And) else b" or "
            for at, value in enumerate(node.values):
                rest = joined.join(b"(" + self.segment(one) + b")" for n, one in enumerate(node.values) if n != at)
                self.add(f"condition loosened: `{_short(self.segment(value))}` dropped from `{_short(text)}`", text, lines, inside, span, b"(" + rest + b")")
        elif isinstance(node, ast.Compare) and len(node.ops) == 1:
            swapped = {ast.Lt: b"<=", ast.LtE: b"<", ast.Gt: b">=", ast.GtE: b">"}.get(type(node.ops[0]))
            if swapped:
                new = b"(" + self.segment(node.left) + b") " + swapped + b" (" + self.segment(node.comparators[0]) + b")"
                self.add(f"condition loosened: the limit of `{_short(text)}` moved", text, lines, inside, span, b"(" + new + b")")


def _own(node: ast.AST) -> Iterable[ast.AST]:
    """The nodes of a function, less those of the functions inside it."""
    for child in ast.iter_child_nodes(node):
        if not isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
            yield child
            yield from _own(child)


def python_breaks(path: str, data: bytes, touched: set[int]) -> tuple[list[Change], list[tuple[range, bool]]]:
    """The breaks of the changed lines, and each changed statement."""
    try:
        tree = ast.parse(data)
    except (SyntaxError, ValueError) as failed:
        line = min(touched, default=1)
        return [Change(Break(path, line, "the changed lines", _key(path, "file", data.decode(errors="replace"), 1), why=f"the file doesn't parse: {failed}"), range(line, line + 1), False)], []
    found = _Python(path, data, touched)
    for node in tree.body:
        found.visit(node, False)
    return found.found, found.statements


def data_breaks(path: str, data: bytes, touched: set[int]) -> list[Change]:
    """Each changed row of a data file, taken out."""
    rows, found = data.splitlines(keepends=True), []
    seen: dict[bytes, int] = {}
    parse = {".toml": tomllib.loads, ".json": json.loads}.get(PurePosixPath(path).suffix)
    for number in sorted(touched):
        row = rows[number - 1].strip() if number <= len(rows) else b""
        if not row.strip(b"{}[](),") or row.startswith((b"#", b"//", b";")):
            continue
        source = b"".join(rows[: number - 1] + rows[number:])
        nth = seen[row] = seen.get(row, 0) + 1
        one = Break(path, number, f"row taken out: `{_short(row)}`", _key(path, "row", row.decode(errors="replace"), nth))
        if parse:
            try:
                parse(source.decode())
            except ValueError:
                one.why, source = "taking this row out alone leaves the file unreadable", b""
        found.append(Change(one, range(0, 1), False, source))
    return found


def _key(path: str, what: str, text: str, nth: int) -> str:
    return f"{hashlib.sha256(json.dumps([path, what, ' '.join(text.split())]).encode()).hexdigest()[:16]}-{nth}"


def _ranges(lines: Iterable[int]) -> list[tuple[int, int]]:
    found: list[tuple[int, int]] = []
    for line in sorted(set(lines)):
        if found and line == found[-1][1] + 1:
            found[-1] = found[-1][0], line
        else:
            found.append((line, line))
    return found


# The saved results and the report.


def saved(breaks: list[Break], **facts: Any) -> str:
    return json.dumps({"version": VERSION, "base": "", "tree": "", "finished": False, "minutes": 0.0, "recorded": [], "notes": []} | facts | {"breaks": [asdict(one) for one in breaks]}, indent=1)


def load(path: Path) -> tuple[dict[str, Any] | None, str]:
    """The saved results, with each break as a `Break`, or why there are none."""
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
        if found["version"] != VERSION:
            return None, f"{path.name} has version {found['version']}, not {VERSION}"
        found["breaks"] = [Break(**one) for one in found["breaks"]]
        if any(not isinstance(found[key], wanted) for key, wanted in SHAPE.items()):
            raise TypeError(f"{', '.join(SHAPE)} aren't all as this version writes them")
    except FileNotFoundError:
        return None, ""
    except (OSError, ValueError, KeyError, TypeError) as failed:
        return None, f"{path.name} can't be read: {failed}"
    return found, ""


def render(result: dict[str, Any]) -> str:
    breaks = result["breaks"]
    groups = [(title, [one for one in breaks if one.result == outcome]) for title, outcome in (("Not noticed", MISSED), ("Not tried", UNTRIED), ("Noticed", NOTICED))]
    counts = ", ".join(f"{len(found)} {title.lower()}" for title, found in (groups[2], groups[0], groups[1]))
    lines = ["# Which tests notice a broken line", "", f"{len(breaks)} breaks of the tree `{result['tree'][:12]}`: {counts}. The script took {result['minutes']:.1f} minutes."]
    if not any(one.result != UNTRIED for one in breaks):
        lines += ["", "Nothing was tried."]
    lines += ["", *(f"- {' '.join(note.split())}" for note in result["notes"])] if result["notes"] else []
    for title, found in groups:
        if not found:
            continue
        lines += ["", f"## {title}", ""]
        for one in sorted(found, key=lambda one: (one.path, one.line, one.what)):
            where = f"- `{one.path}:{one.line}`".replace("\n", " ")
            ran = ""
            if one.result == MISSED and one.tests:
                named = ", ".join(f"`{test.removeprefix('@')}`" for test in one.tests[:5])
                ran = f" Tests that ran it: {named}{f' and {len(one.tests) - 5} more' if len(one.tests) > 5 else ''}."
            why = " ".join(one.why.split())
            why = f" {why[0].upper()}{why[1:]}." if why else ""
            lines.append(f"{where} {' '.join(one.what.split())}.{why}{ran}".replace("\n", " "))
    if result["recorded"]:
        lines += ["", "## Test files it recorded", "", "A line that no test here runs counts as not noticed.", "", *(f"- `{path}`" for path in result["recorded"])]
    return "\n".join(lines) + "\n"


# The test runs.


def stop_marked(folder: Path) -> None:
    """Stops what a run of this script on this folder started and left, wherever it went, and an earlier script itself. Returns once they have ended."""
    wanted = f"{MARK}={folder}/".encode()
    for _ in range(10):  # again, as one of them can start another during a look
        found = False
        for one in Path("/proc").glob("[0-9]*"):
            if int(one.name) == os.getpid():
                continue
            with contextlib.suppress(OSError):  # it ended, or it's not ours to read
                handle = os.pidfd_open(int(one.name))
                try:
                    if any(entry.startswith(wanted) for entry in (one / "environ").read_bytes().split(b"\0")):
                        found = True
                        signal.pidfd_send_signal(handle, signal.SIGKILL)
                        select.select([handle], [], [], 5)
                finally:
                    os.close(handle)
        if not found:
            return


class Pool:
    """A core of the pool of `workshop suite` for each test run, taken in turn, so a waiting `qa` gets its own first."""

    def __init__(self, run: str) -> None:
        self.run, self.path = run, suite.line_root() / cores.POOL
        self.path.mkdir(parents=True, exist_ok=True)
        self.inside = cores.held_above(self.path)  # under `workshop suite`, which has given the cores already
        self.size = len(os.sched_getaffinity(0)) if self.inside else cores.pool_size()
        self.store = Store(state_root(), make=False)
        self.want: cores.Want | None = None

    def take(self) -> tuple[list[Any], list[int]] | None:
        if self.want is None:
            self.want = cores.Want(self.path, self.store, self.run, None, False, self.inside, 1, 0 if self.inside else self.size)
            self.want.__enter__()
        if not self.want.take():
            return None
        found = self.want.locks, self.want.given
        self.leave()
        return found

    def leave(self) -> None:
        if self.want:
            self.want.__exit__()
            self.want = None


@dataclass
class Call:
    command: str
    timeout: float
    addopts: str = ""
    lines: bool = False  # whether to record which test runs which line


Job = Callable[[Path], Generator[Call, tuple[int | None, list[list[Any]], float], None]]


class Runner:
    """Runs jobs side by side, each on a copy of the tree and a core, until the limit."""

    def __init__(self, work: Path, temp: Path, pool: Pool, limit: float, started: Path | None, files: list[str]) -> None:
        self.work, self.temp, self.pool, self.limit, self.started, self.files = work, temp, pool, limit, started, files
        self.began = self.paused = 0.0  # `began` moves on by each wait with no core at all
        self.free: list[Path] = []
        self.made = 0

    def left(self) -> float:
        return self.limit - ((self.paused or time.monotonic()) - self.began) if self.began else self.limit

    def pause(self) -> None:
        if self.began and not self.paused:
            self.paused = time.monotonic()
            if self.started:
                self.started.unlink(missing_ok=True)

    def resume(self) -> None:
        if self.began and not self.paused:
            return
        now = time.monotonic()
        self.began, self.paused = self.began + now - self.paused if self.began else now, 0.0
        if self.started:
            write_whole(self.started, str(time.time() - (now - self.began)))

    def copy(self) -> Path:
        if self.free:
            return self.free.pop()
        self.made += 1
        copy = self.work / f"c{self.made}"
        shutil.copytree(self.work / "tree", copy, symlinks=True)
        return copy

    def done(self, copy: Path) -> None:
        try:
            clean = not _git(copy, "status", "--porcelain", "--untracked-files=no")
        except OSError:  # a broken test took its `.git`
            clean = False
        if clean:
            self.free.append(copy)
        else:  # a test changed it, so the next run gets a new one
            shutil.rmtree(copy, ignore_errors=True)

    def environment(self, copy: Path, rows: Path, call: Call) -> dict[str, str]:
        home, real = self.work / "home" / copy.name, Path.home()
        for folder in (home, self.temp, rows):
            folder.mkdir(parents=True, exist_ok=True)
        (home / ".gitconfig").write_text("[user]\nname = workshop\nemail = workshop@localhost\n[init]\ndefaultBranch = main\n", encoding="utf-8")
        env = {key: os.environ[key] for key in KEPT if key in os.environ}
        env |= {key: os.environ.get(key) or str(real / default) for key, default in CACHES.items()}
        env |= {"HOME": str(home), "TMPDIR": str(self.temp), "GIT_CONFIG_NOSYSTEM": "1", "GIT_SSH_COMMAND": "false", "DBUS_SESSION_BUS_ADDRESS": NO_BUS, "PYTHONPYCACHEPREFIX": str(self.work / "pyc")}
        env |= {f"XDG_{name}_HOME": str(home / f".{name.lower()}") for name in ("CONFIG", "DATA", "STATE", "CACHE")}
        env["PATH"] = f"{cores.CAPPED / 'bin'}{os.pathsep}{gh_login.past(env.get('PATH', os.defpath))}"
        env["PYTHONPATH"] = f"{RECORDER}{os.pathsep}{cores.CAPPED}"
        env |= {"WORKSHOP_CORES": "1", "PYTEST_XDIST_AUTO_NUM_WORKERS": "1", "PYTEST_ADDOPTS": f"-p workshop_lines {call.addopts}".strip()}
        files = [os.path.realpath(copy / path) for path in self.files] if call.lines else []
        return env | {MARK: f"{self.work}/{copy.name}", "WORKSHOP_LINES": str(rows), "WORKSHOP_LINES_ROOT": os.path.realpath(copy), "WORKSHOP_LINES_FILES": json.dumps(files)}

    def launch(self, one: dict[str, Any]) -> None:
        call, copy = one["call"], one["copy"]
        rows = one["rows"] = self.work / "rows" / copy.name
        shutil.rmtree(rows, ignore_errors=True)
        env = self.environment(copy, rows, call)
        if len(env["WORKSHOP_LINES_FILES"]) > 100_000:  # the system refuses a longer variable
            raise OSError("too many files changed to record")
        allowed = os.sched_getaffinity(0)
        try:
            if one["cores"]:
                os.sched_setaffinity(0, one["cores"])  # of this thread alone, and the child keeps it
            one["process"] = subprocess.Popen(["sh", "-c", call.command], cwd=copy, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        finally:
            os.sched_setaffinity(0, allowed)
        one["began"] = time.monotonic()

    def end(self, one: dict[str, Any]) -> None:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(one["process"].pid, signal.SIGKILL)  # what it left behind in its group too
        one["process"].wait()

    def run(self, jobs: Iterable[Job]) -> bool:
        """False where the limit came first. Time with no core doesn't count toward it."""
        waiting, active = deque(jobs), []
        try:
            while waiting or active:
                if self.began and self.left() <= 0:
                    return False
                got = self.pool.take() if waiting and len(active) < self.pool.size else None
                if not (got or active):
                    self.pause()
                if got:
                    self.resume()
                    copy = self.copy()
                    job = waiting.popleft()(copy)
                    one = {"job": job, "call": next(job, None), "copy": copy, "locks": got[0], "cores": got[1]}
                    active.append(one)
                    if one["call"]:
                        self.launch(one)
                for one in list(active):
                    code = one["process"].poll() if one["call"] else 0
                    took = time.monotonic() - one["began"] if one["call"] else 0.0
                    if one["call"] and code is None and took < one["call"].timeout:
                        continue
                    if one["call"]:
                        self.end(one)
                        rows = _rows(one["rows"])
                        try:
                            one["call"] = one["job"].send((code, rows, took))
                        except StopIteration:
                            one["call"] = None
                    if one["call"]:
                        self.launch(one)
                    else:
                        self.release(one)
                        active.remove(one)
                time.sleep(0.02)
            return True
        finally:
            for one in active:
                if one["call"] and "process" in one:
                    self.end(one)
                one["job"].close()
                self.release(one)
            self.pool.leave()

    def release(self, one: dict[str, Any]) -> None:
        for lock in one["locks"]:
            lock.close()
        self.done(one["copy"])


def _rows(folder: Path) -> list[list[Any]]:
    found = []
    for path in folder.glob("*.jsonl"):
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            with contextlib.suppress(ValueError):  # half a line, from a process that was killed
                found.append(json.loads(line))
    return found


# Which tests run which line.


def _naming(copy: Path, names: Iterable[str]) -> list[str]:
    """The Python files with one of these names in them."""
    done = subprocess.run(["git", "grep", "-l", "-z", "-F", *(part for name in names for part in ("-e", name)), "--", "*.py"], cwd=copy, capture_output=True)
    return [found for found in done.stdout.decode(errors="surrogateescape").split("\0") if found]


def _near(copy: Path, tests: list[str], path: str) -> list[str]:
    """The test files that cover a file by name, closest first. For a data file, those of the Python files that name it too, as a test can name the loader alone."""
    code = [path, *(_naming(copy, [PurePosixPath(path).name]) if PurePosixPath(path).suffix in DATA else [])]
    stems = [PurePosixPath(one).stem for one in code]
    named = set(_naming(copy, stems))  # so the slow search reads a few files, not all
    return covering._near(copy, [test for test in tests if test in named or any(stem.replace("-", "_") in test.replace("-", "_") for stem in stems)], code)


class Tests:
    def __init__(self, commands: dict[str, str]) -> None:
        self.commands = commands
        self.pattern: dict[str, str] = {}  # by test file
        self.results: dict[str, tuple[bool, float]] = {}  # by test, whether it passed with nothing broken and its seconds
        self.hits: dict[str, dict[int, set[str]]] = {}  # by file and line, the tests that ran it, `@<test file>` for a run outside any test
        self.startup: list[float] = []
        self.silent: list[str] = []  # the test files with no full record
        self.breaks = 0  # how many times a file was broken
        self.near: dict[str, list[str]] = {}  # by broken file, the test files that cover it by name, closest first

    def pick(self, copy: Path, touched: list[str], broken: Counter[str]) -> list[str]:
        """The closest test file of each broken file, then more for a file with more breaks. The changed test files fill what is left."""
        for pattern in self.commands:
            for path in _git(copy, "ls-files", "-z", "--", f":(glob){pattern}").split("\0"):
                if path.endswith(".py"):
                    self.pattern.setdefault(path, pattern)
        self.near = {path: _near(copy, sorted(self.pattern), path) for path in broken}
        ranked = sorted((at > 0, (at + 1) / broken[path], path, test) for path, tests in self.near.items() for at, test in enumerate(tests))
        own = [path for path in self.pattern if path in touched]
        return list(dict.fromkeys([*(test for *_, test in ranked), *own]))[:MOST_FILES]

    def command(self, tests: Iterable[str]) -> str:
        """The repo's commands for these tests, each test or whole file in place of `{files}`."""
        by_pattern: dict[str, list[str]] = {}
        for test in tests:
            by_pattern.setdefault(self.pattern[test.partition("::")[0]], []).append(test)
        parts = []
        for pattern, found in by_pattern.items():
            names = " ".join(map(shlex.quote, found))
            if len(names) > 60_000:  # one argument of a command holds only so much
                names = " ".join(map(shlex.quote, sorted({test.partition("::")[0] for test in found})))
            parts.append(self.commands[pattern].replace("{files}", names))
        return " && ".join(f"( {part} )" for part in parts)

    def record(self, path: str, timeout: Callable[[], float]) -> Job:
        def job(copy: Path) -> Generator[Call, tuple[int | None, list[list[Any]], float], None]:
            if (allowed := timeout()) <= 0:
                self.silent.append(path)
                return
            code, rows, took = yield Call(self.command([path]), allowed, lines=True)
            root, ran = os.path.realpath(copy), []
            for row in rows:
                if row[0] == "=":
                    self.results[row[1]] = bool(row[2]), row[3]
                    ran.append(row[3])
                else:
                    name = os.path.relpath(row[1], root)
                    self.hits.setdefault(name, {}).setdefault(row[2], set()).add(row[0] or f"@{path}")
            if ran and code is not None:
                self.startup.append(max(0.0, took - sum(ran)))
            else:  # what it did record still counts
                self.silent.append(path)

        return job

    def covering(self, change: Change) -> set[str]:
        hits = self.hits.get(change.found.path, {})
        ran = set().union(*(hits.get(line, ()) for line in change.lines))
        own = {test for test in ran if not test.startswith("@")}
        if not ran or change.inside and own:
            return own
        if change.lines.start == 0:
            return own or ran
        # Run as the file was imported, so any test that ran a line of the file can depend on it.
        return {test for found in hits.values() for test in found if not test.startswith("@")} or ran

    def passing(self, covering: set[str]) -> list[str]:
        """These, with each whole file as its tests, less the ones that fail with nothing broken."""
        found = {test for test in covering if not test.startswith("@")}
        for whole in (test[1:] for test in covering if test.startswith("@")):
            found |= {test for test in self.results if test.partition("::")[0] == whole}
        return sorted(test for test in found if self.results.get(test, (False, 0.0))[0])

    def normal(self, tests: list[str]) -> float:
        return min(self.startup, default=0.0) + sum(self.results[test][1] for test in tests)

    def trial(self, change: Change, tests: list[str], proven: set[tuple[str, ...]], tell: Callable[[Break, str, str], None]) -> Job:
        def job(copy: Path) -> Generator[Call, tuple[int | None, list[list[Any]], float], None]:
            target, left = copy / change.found.path, sorted(tests, key=lambda test: self.results[test][1])
            original, was = target.read_bytes(), target.stat().st_mtime_ns
            timely: tuple[str, ...] = ()
            while left:
                target.write_bytes(change.source)
                self.breaks += 1
                os.utime(target, (self.breaks, self.breaks))  # Python takes compiled code by time and size: breaks.md
                try:
                    code, rows, _ = yield Call(self.command(left), 3 * self.normal(left) + SPARE, "-x -p no:cacheprovider")
                finally:
                    target.write_bytes(original)
                    os.utime(target, ns=(was, was))
                if code == 0:
                    change.found.tests = left
                    return tell(change.found, MISSED, "")
                failed = tuple(sorted(row[1] for row in rows if row[0] == "=" and not row[2] and row[1] in left))
                suspects = failed or tuple(left)
                hung = code is None and not failed
                if hung and suspects == timely:
                    return tell(change.found, NOTICED, "its tests hung")
                if hung or suspects not in proven:  # a slow fixture can be quick on another copy: breaks.md
                    code, rows, _ = yield Call(self.command(suspects), 3 * self.normal(list(suspects)) + SPARE, "-p no:cacheprovider")
                    if code == 0:
                        proven.add(suspects)
                    else:
                        proven.discard(suspects)
                if code == 0 and hung:
                    timely = suspects
                    continue
                if suspects in proven:
                    return tell(change.found, NOTICED, "")
                red = {row[1] for row in rows if row[0] == "=" and not row[2]}
                if not (failed and red & set(left)):
                    break
                left = [test for test in left if test not in red]
            tell(change.found, UNTRIED, SLOW if code is None else RED)

        return job


# The script.


def export(repo: Path, tree: str, into: Path, skip: Iterable[str]) -> None:
    """A copy of the tree as a repo of its own, with no remote and no link back."""
    into.mkdir(parents=True)
    index = {**os.environ, "GIT_INDEX_FILE": str(into.parent / "index")}
    _git(repo, "read-tree", tree, env=index)
    _git(repo, "checkout-index", "--all", f"--prefix={into}/", env=index)
    for path in skip:
        (into / path).unlink(missing_ok=True)
    _git(into, "init", "--quiet", "--template=")
    _git(into, "add", "--all", "--force")
    _git(into, "-c", "user.name=workshop", "-c", "user.email=workshop@localhost", "-c", "commit.gpgsign=false", "commit", "--quiet", "--allow-empty", "--message=the change")


def changes(copy: Path, touched: dict[str, set[int]], patterns: Iterable[str]) -> tuple[list[Change], dict[str, list[tuple[range, bool]]]]:
    found: list[Change] = []
    statements = {}
    tests = {path for pattern in patterns for path in _git(copy, "ls-files", "-z", "--", f":(glob){pattern}").split("\0")}
    for path, lines in sorted(touched.items()):
        file = copy / path
        if not lines or path in tests or file.is_symlink() or not file.is_file():
            continue
        data = file.read_bytes()
        what = kind(path, data)
        if what == "python":
            breaks, statements[path] = python_breaks(path, data, lines)
            found += breaks
        elif what == "data":
            found += data_breaks(path, data, lines)
        elif what == "code":
            named = ", ".join(f"{a}-{b}" if b > a else str(a) for a, b in _ranges(lines))
            one = Break(path, min(lines), f"lines {named}", _key(path, "code", named, 1), why="no Python test process reads such a file")
            found.append(Change(one, range(one.line, one.line + 1), False))
    return found, statements


def untested(copy: Path, tests: Tests, statements: dict[str, list[tuple[range, bool]]], touched: dict[str, set[int]], found: list[Change]) -> list[Break]:
    """The changed statements that no test runs and no break stands for, one entry for each stretch of lines."""
    told = []
    for path, listed in statements.items():
        broken = {line for one in found if one.found.path == path and not tests.covering(one) for line in one.lines}
        bare = {line for lines, inside in listed for line in lines if not tests.covering(Change(Break(path, lines.start, "", ""), lines, inside))}
        rows = (copy / path).read_bytes().splitlines()
        for first, last in _ranges(bare & touched[path] - broken):
            text = b"\n".join(rows[first - 1 : last]).decode(errors="replace")
            named = f"lines {first}-{last}" if last > first else f"the line `{_short(text)}`"
            told.append(Break(path, first, named, _key(path, "untested", text, 1), MISSED, NO_TEST))
    return told


def _temp(work: Path) -> Path:
    """A short path, as a socket a test makes there can't have a long one."""
    return Path(tempfile.gettempdir()) / f"wsb-{hashlib.sha256(str(work).encode()).hexdigest()[:10]}"


def clean(folder: Path) -> None:
    """Removes what runs of this script left in `folder`, their processes first."""
    stop_marked(folder)
    for work in folder.glob("*"):
        shutil.rmtree(_temp(work), ignore_errors=True)
    shutil.rmtree(folder, ignore_errors=True)


def breaks(job: dict[str, Any]) -> dict[str, Any]:
    """Tries the breaks of `job`, saves each result as it comes, and returns them all."""
    repo, base, tree, work = Path(job["repo"]), job["base"], job["tree"], Path(job["work"])
    out = Path(job["out"]) if job.get("out") else None
    last, why = load(Path(job["last"])) if job.get("last") else (None, "")
    result: dict[str, Any] = {"base": base, "tree": tree, "finished": False, "minutes": 0.0, "recorded": [], "notes": [], "breaks": []}
    if why:
        result["notes"].append(f"Every changed line is tried afresh: {why}.")
    if job.get("clean"):
        clean(Path(job["clean"]))
    if last and last["finished"] and (last["base"], last["tree"]) == (base, tree):
        if out:
            write_whole(out, saved(**last))
        return last
    began = kept = time.monotonic()

    def save() -> None:
        result["minutes"] = round((time.monotonic() - began) / 60, 2)
        if out:
            write_whole(out, saved(**result))

    def tell(one: Break, outcome: str, why: str) -> None:
        nonlocal kept
        one.result, one.why = outcome, why
        if time.monotonic() - kept > SAVE_EVERY:
            save()
            kept = time.monotonic()

    try:
        work.mkdir(parents=True, exist_ok=True)
        _temp(work).mkdir(mode=0o700)
        hidden = Path(job["hidden"]) if job.get("hidden") else None
        skip = {path.relative_to(hidden).as_posix() for path in hidden.rglob("*") if path.is_file()} if hidden else set()
        touched = {path: lines for path, lines in changed(repo, base, tree).items() if path not in skip}
        export(repo, tree, work / "tree", skip)
        commands = {pattern: command for pattern, command in (job.get("commands") or {}).items() if pattern.endswith(".py")} or PYTESTS
        found, statements = changes(work / "tree", touched, commands)
        result["breaks"] = [one.found for one in found]
        if last:
            _carry(repo, tree, last, found, result["notes"])
        save()
        todo = [change for change in found if change.source and change.found.result != NOTICED]
        if todo or statements:
            _try(job, work, commands, touched, statements, found, todo, result, tell)
        result["finished"] = True
    except Exception as failed:  # told in the report, as a run must go on without this script
        result["notes"].append(f"The script failed: {type(failed).__name__}: {failed}.")
        for one in result["breaks"]:
            if one.result == UNTRIED and one.why == STOPPED:
                one.why = "the script failed"
    finally:
        save()
        stop_marked(work)
        shutil.rmtree(_temp(work), ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)  # last, as `clean` finds the other folder by it
    return result


def _carry(repo: Path, tree: str, last: dict[str, Any], found: list[Change], notes: list[str]) -> None:
    """Keeps a break as noticed where the last results say so of that very break and none of its lines has changed since."""
    try:
        since = changed(repo, last["tree"], tree)
    except OSError as failed:  # its tree can be gone by now
        notes.append(f"Every changed line is tried afresh: {failed}.")
        return
    noticed = {one.key for one in last["breaks"] if one.result == NOTICED}
    texts = [Counter(one.key.partition("-")[0] for one in breaks) for breaks in (last["breaks"], [change.found for change in found])]
    for change in found:
        one = change.found
        twins = max(count[one.key.partition("-")[0]] for count in texts) > 1  # an edit can change which of them is which
        if one.key in noticed and not (one.path in since if twins else since.get(one.path, set()) & set(change.lines)):
            one.result, one.why = NOTICED, "noticed in an earlier round, and not changed since"


def _try(job: dict[str, Any], work: Path, commands: dict[str, str], touched: dict[str, set[int]], statements: dict[str, list[tuple[range, bool]]], found: list[Change], todo: list[Change], result: dict[str, Any], tell: Callable[[Break, str, str], None]) -> None:
    tests = Tests(commands)
    minutes = job["minutes"]
    late = f"the time limit of {minutes:g} minutes was reached"
    wanted = Counter([*(change.found.path for change in todo), *statements])
    listed = tests.pick(work / "tree", list(touched), wanted)
    runner = Runner(work, _temp(work), Pool(job.get("run", "")), minutes * 60, Path(job["started"]) if job.get("started") else None, sorted(wanted))
    # Half the limit at most, or one slow test file leaves no time to try anything.
    if listed and not runner.run(tests.record(path, lambda: runner.left() - runner.limit / 2) for path in listed):
        for change in todo:
            change.found.why = late
        result["notes"].append(f"Nothing could be tried, as {late} while the tests were recorded.")
        return
    result["recorded"] = listed
    if not tests.pattern:
        result["notes"].append("Nothing could be tried, as the repo has no Python test file.")
        for change in todo:
            change.found.why = "no test file to run"
        return
    if listed and not tests.results:
        result["notes"].append("Workshop couldn't tell which tests run a line, as no test command gave a test result.")
        for change in todo:
            change.found.why = "which tests run it isn't known"
        return
    unknown = {path: f"which tests run it isn't known, as {', '.join(cut[:3])} didn't run to the end" for path, near in tests.near.items() if (cut := [test for test in near if test in tests.silent])}
    proven: set[tuple[str, ...]] = set()
    queue = []
    for change in todo:
        covering_tests = tests.covering(change)
        ran = tests.passing(covering_tests)
        if ran:
            queue.append((len(ran), tests.normal(ran), change.found.path, change.found.line, change.found.key, change, ran))
        elif covering_tests:
            change.found.why = RED
        elif change.lines.start == 0:
            change.found.why = "no Python test read this file"
        elif change.found.path in unknown:
            change.found.why = unknown[change.found.path]
        else:
            change.found.result, change.found.why = MISSED, NO_TEST
    known = {path: listed for path, listed in statements.items() if path not in unknown}
    result["breaks"] += untested(work / "tree", tests, known, touched, found)
    queue.sort(key=lambda entry: entry[:5])  # the fewest tests first, so the limit cuts the slow ones
    if not runner.run(tests.trial(change, ran, proven, tell) for *_, change, ran in queue):
        for *_, change, _ in queue:
            if change.found.result == UNTRIED and change.found.why == STOPPED:
                change.found.why = late
        result["notes"].append(f"The script stopped as {late}.")


def _stop(*_: object) -> None:
    sys.exit(143)


def main(argv: list[str]) -> int:
    signal.signal(signal.SIGTERM, _stop)  # so its test runs and copies go with it
    parser = argparse.ArgumentParser(prog="breaking", description="Break each changed line and run the tests that ran it.")
    parser.add_argument("base", nargs="?")
    parser.add_argument("tree", nargs="?")
    parser.add_argument("--job", help="a file of JSON with everything a run needs, in place of the other words")
    parser.add_argument("--repo", default=".")
    parser.add_argument("--minutes", type=float, default=15)
    parser.add_argument("--command", action="append", default=[], metavar="PATTERN=COMMAND", help="the test command for the test files of a pattern, with {files}")
    args = parser.parse_args(argv)
    if args.job:
        job = json.loads(Path(args.job).read_text(encoding="utf-8"))
    elif args.base and args.tree:
        repo = Path(args.repo).resolve()
        job = {"repo": str(repo), "base": args.base, "tree": _git(repo, "rev-parse", f"{args.tree}^{{tree}}").strip(), "minutes": args.minutes, "work": tempfile.mkdtemp(prefix="workshop-breaks-"), "commands": dict(one.split("=", 1) for one in args.command)}
    else:
        parser.error("name a base and a tree, or --job")
    result = breaks(job)
    print(render(result))
    return 0

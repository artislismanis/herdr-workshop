"""The files workshop decides from, in a folder of each run that agents only read: docs/reference/run-files.md, "Records"."""

import fcntl
import os
import re
import shutil
import stat
from collections.abc import Iterator
from pathlib import Path

from . import hidden

FOLDER = "records"  # in the state folder
NOTES = r"(?:answers|feedback)(?:-\d+)?\.md|findings(?:-\d+)?\.json"
RECORD = re.compile(rf"(?:stale-\d+\.)?(?:{NOTES}|.+\.(?:exit|preflight))")
IN_RUN = re.compile(rf"\{{run\}}/((?:{NOTES}|[\w-]+\.exit)(?![\w-]|\.\w))")  # one a prompt names in the run folder


def is_record(name: str) -> bool:
    return bool(RECORD.fullmatch(name))


def placed(text: str, records: str) -> str:
    """`text` with each record it names in the run folder named in `records` instead, in a prompt of your own too."""
    return IN_RUN.sub(lambda found: f"{records}/{found[1]}", text)


def _mark(records: Path) -> Path:
    return records.with_name(f"{records.name}.copied")


def ready(records: Path) -> bool:
    return os.path.isdir(records) and os.path.exists(_mark(records))  # `Path.is_dir` raises on a folder that doesn't open, and one run would stop them all


def begin(records: Path) -> None:
    """Makes the folder, with nothing left to copy into it."""
    records.mkdir(parents=True, exist_ok=True)
    _mark(records).touch()


def copy(run_folder: Path, records: Path, under_way: str) -> None:
    """Copies across, once, what a run from before this folder has: docs/reference/run-files.md, "Records". `under_way` is the name of the exit code file of its command, where one runs."""
    records.parent.mkdir(parents=True, exist_ok=True)
    with (records.parent / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # the tick and the board can load one run at once
        if ready(records):
            return
        records.mkdir(exist_ok=True)
        if under_way:
            hidden_run = under_way.startswith("proof-hidden-")
            _link((run_folder / hidden.FOLDER / "runs" if hidden_run else run_folder) / under_way, records / under_way)
        for path in _old(run_folder):
            _copy_file(path, records / path.name)
        begin(records)  # last, so a copy killed halfway is done again


def _old(run_folder: Path) -> Iterator[Path]:
    """Each record in the run folder that is a plain file, as an agent can point a link at any file."""
    runs = run_folder / hidden.FOLDER / "runs"
    found = [path for path in run_folder.glob("*") if is_record(path.name)]
    if not (runs.is_symlink() or runs.parent.is_symlink()):
        found += runs.glob("proof-hidden-*.exit")
    yield from (path for path in found if stat.S_ISREG(path.lstat().st_mode))


def _copy_file(source: Path, target: Path) -> None:
    """With its time, as the board and the sweep sort by it."""
    partial = target.with_name(f".{target.name}.partial")
    try:
        partial.unlink(missing_ok=True)
        shutil.copy2(source, partial, follow_symlinks=False)  # a file swapped for a link by now comes across as one
        if partial.is_symlink():
            partial.unlink()
        else:
            os.replace(partial, target)
    except OSError as failed:  # its own words name the partial file, or no file on a full disk
        raise OSError(failed.errno, failed.strerror or str(failed), str(source), None, str(target)) from failed


def _link(old: Path, new: Path) -> None:
    """A command started before the copy has the old path, and its shell writes through a link there as it ends."""
    while old.parent.is_dir() and not old.is_symlink():
        try:
            old.symlink_to(new)
        except FileExistsError:
            found = old.lstat()
            if not stat.S_ISREG(found.st_mode) or found.st_size:  # it has ended, so its code is copied like the rest
                return
            os.replace(old, new)  # the shell has it open and has yet to write

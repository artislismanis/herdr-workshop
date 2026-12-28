"""Whether an `advance` waits for the lock. Quick to import, as `bin/workshop` asks before the rest loads. See docs/reference/commands.md, "One advance waits at a time"."""

import fcntl
import os
import struct
from pathlib import Path
from typing import Any

MARK = "advance.waiting"  # locked by the `advance` that waits, so a killed one leaves nothing that counts
FLOCK = "hhqqi4x"  # struct flock of Linux: type, whence, start, length, pid


def claim(root: Path) -> Any:
    """The mark, for as long as the file it returns stays open. None where another `advance` has it."""
    mark = (root / MARK).open("w")
    try:
        fcntl.lockf(mark, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        mark.close()
        return None
    return mark


def waiting(root: Path) -> bool:
    """Only asks and takes no lock, so two that ask at once never take each other for the one that waits."""
    try:
        with (root / MARK).open() as mark:
            found = fcntl.fcntl(mark, fcntl.F_GETLK, struct.pack(FLOCK, fcntl.F_WRLCK, os.SEEK_SET, 0, 0, 0))
    except FileNotFoundError:
        return False
    return struct.unpack(FLOCK, found)[0] != fcntl.F_UNLCK

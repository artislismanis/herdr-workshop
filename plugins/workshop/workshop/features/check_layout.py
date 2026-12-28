"""The command a checker runs on its own report before it ends its turn: second_check.md."""

import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..review import layout_fault
from . import Command

USAGE = "check-layout <report>"


def command(engine: Any, cfg: dict[str, Any], argv: list[str], locked: Callable[..., Any]) -> int:
    if len(argv) != 2:
        print(f"Usage: workshop {USAGE}", file=sys.stderr)
        return 2
    try:
        text = Path(argv[1]).read_text(encoding="utf-8", errors="replace")
    except OSError as failed:
        print(f"workshop: can't read {argv[1]}: {failed.strerror}", file=sys.stderr)
        return 2
    fault = layout_fault(text)
    print(f"The layout is wrong at {fault.said}" if fault else "The layout is right.")
    return 1 if fault else 0


COMMANDS = {"check-layout": Command(USAGE, 1, command, reads=True)}

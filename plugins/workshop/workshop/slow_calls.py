"""Stops `workshop doctor` in the Principal's foreground: docs/reference/operator.md, "Talk to the Principal"."""

import re
from collections.abc import Mapping
from typing import Any

from . import spacing

DOCTOR = re.compile(r"""(["']?)(?:[^\s"']*/)?workshop\1 doctor(?![\w-])""")
MESSAGE = "Not run yet, and this is no denial. `workshop doctor` is slow, and the person waits while it runs. Send the same call again with `run_in_background` set to `true`. A `&` at its end loses the result."


def message(event: Mapping[str, Any]) -> str:
    """What to say instead of running this Bash call, or nothing. It starts no program and reads no file."""
    call = event.get("tool_input") or {}
    command = call.get("command", "")
    if call.get("run_in_background") is True or event.get("agent_id") or "doctor" not in command:
        return ""
    try:
        forms = spacing.forms(command)
    except ValueError:  # a miss costs a slow turn and no harm
        return ""
    return MESSAGE if any(DOCTOR.match(form) for form in forms) else ""

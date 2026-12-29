"""The memory files a run's agents leave out: agents_skip_memory.md."""

import json
import os
import subprocess
from pathlib import Path
from typing import Any

from ..tools import SKIP_EXCLUDES, clean_env, full_paths

LOOK_SECONDS = 120


def check_config(cfg: dict[str, Any]) -> str:
    files = cfg.get("agents_skip_memory", [])
    if isinstance(files, list) and all(isinstance(one, str) and (one.startswith("~/") or os.path.isabs(one)) for one in files):
        return ""
    return "agents_skip_memory must be a list of files, each a full path or one that starts with ~/"


def doctor(cfg: dict[str, Any]) -> list[Any]:
    """Asks Claude Code what loads from your home folder with the list, which costs no model usage."""
    from ..doctor import Result  # doctor.py imports the features

    if check_config(cfg) or not (files := full_paths(cfg.get("agents_skip_memory", []))):
        return []
    if missing := [one for one in files if not Path(one).is_file()]:
        return [Result("agents_skip_memory", False, f"no file at {', '.join(missing)}")]
    argv = ["claude", "-p", "/context", "--no-session-persistence", "--settings", json.dumps({SKIP_EXCLUDES: files})]
    try:
        done = subprocess.run(argv, cwd=Path.home(), env=clean_env(), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=LOOK_SECONDS)
    except (OSError, subprocess.TimeoutExpired) as failed:
        return [Result("agents_skip_memory", False, f"`claude -p /context` didn't run: {failed}")]
    loaded = memory_files(done.stdout)
    if done.returncode != 0 or loaded is None:
        return [Result("agents_skip_memory", False, f"`claude -p /context` gave no context report, with exit code {done.returncode}")]
    resolved = {os.path.realpath(one) for one in loaded}
    still = [one for one in files if os.path.realpath(one) in resolved]
    return [Result("agents_skip_memory", not still, f"Claude Code still loads {', '.join(still)}" if still else "")]


def memory_files(report: str) -> list[str] | None:
    """The paths under `Memory Files`, or None where this isn't a report that can be read. The section is absent when nothing loads."""
    lines = report.splitlines()
    if "## Context Usage" not in lines:
        return None
    if "### Memory Files" not in lines:
        return []
    rows = []
    for line in lines[lines.index("### Memory Files") + 1:]:
        if line.startswith("#"):
            break
        if line.startswith("|"):
            rows.append([cell.strip() for cell in line.strip("|").split("|")])
    paths = [row[1] for row in rows[2:] if len(row) == 3]  # after the heading and its rule
    return paths or None

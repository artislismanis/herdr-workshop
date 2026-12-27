"""Finds names from before format 3 in the saved files, the config and your pipelines, so they are refused and never skipped: docs/reference/run-files.md. It names only what the tables in scripts/rename/ hold, as any other word can be a token."""

import json
import re
import shlex
import subprocess
import tomllib
from collections.abc import Iterable, Iterator
from functools import cache
from pathlib import Path
from typing import Any

CHECKOUT = Path(__file__).resolve().parents[3]
TABLES = CHECKOUT / "scripts" / "rename"  # a plugin installed alone has none
MOVED = "moved.json"  # this and the next are as move_state.py writes them
UNDO, UNDONE, BACKUPS = "undo.json", "undone.json", "before-move-*"
HEAD = re.compile(rb'\s*\{\s*"format":\s*(\d+)\s*[,}]')
NAMED_BY_YOU = ("repos", "step")  # the tables whose keys are names a person chose


@cache
def _load(folder: Path) -> dict[str, dict[str, str]]:
    found: dict[str, dict[str, str]] = {}
    for path in sorted(folder.glob("*.toml")):
        for section, rows in tomllib.loads(path.read_text(encoding="utf-8")).get("saved", {}).items():
            found.setdefault(section, {}).update(rows)
    return found


def saved(section: str) -> dict[str, str]:
    """The new name by the old one, from one `[saved.*]` table."""
    return _load(TABLES).get(section, {})


# The config and your pipelines


def _words(table: Any, where: tuple[str, ...] = ()) -> Iterator[str]:
    if isinstance(table, list):
        for entry in table:
            yield from _words(entry, where)
    if not isinstance(table, dict):
        return
    keys, values = saved("config") | saved("fields"), saved("config_values")
    for key, value in table.items():
        at = ".".join((*where, key))
        if key in keys and not {*where[-1:]} & {*NAMED_BY_YOU} and (key != "park" or where[-2:-1] == ("then",)):
            yield f"`{at}` to `{keys[key]}`"
            continue
        for one in value if isinstance(value, list) else [value]:
            if isinstance(one, str) and (new := values.get(f"{key}={one}")):
                yield f"`{at}` from `{one}` to `{new}`"
        yield from _words(value, (*where, key))


def in_config(cfg: dict[str, Any]) -> list[str]:
    """Each old name in the config, with its place and the new name."""
    old = cfg.get("lead")
    tables = saved("role_keys")
    found = [f"`lead.{key}` to `{tables[key]}.{key}`" for key in old if key in tables] if isinstance(old, dict) else []
    if "lead" in cfg and not found:
        found = ["`[lead]` to `[operator]` or `[principal]`"]
    return list(dict.fromkeys([*found, *_words(cfg)]))


def in_steps(names: Iterable[Any], tables: Any) -> list[str]:
    """Each old name among these steps. A table that makes it a step of your own keeps the name."""
    found = []
    for name in dict.fromkeys(name for name in names if isinstance(name, str)):
        table = tables.get(name) if isinstance(tables, dict) else None
        if name in saved("agent_steps"):
            if not isinstance(table, dict) or table.get("kind", "agent") == "agent":
                found.append(f"`{name}` to `{saved('agent_steps')[name]}`")
        elif name in saved("steps") and table is None:
            found.append(f"`{name}` to `{saved('steps')[name]}`")
    return found


def in_pipeline(found: dict[str, Any]) -> list[str]:
    """Each old name in a pipeline file of yours, with the new one."""
    name, tables = found.get("name"), found.get("step")
    named = [f"`name` from `{name}` to `{saved('config_files')[name]}`"] if isinstance(name, str) and name in saved("config_files") else []
    listed = [step for key in ("steps", "skips") if isinstance(found.get(key), list) for step in found[key]]
    return list(dict.fromkeys([*named, *in_steps(listed, tables), *_words(found)]))


def refusal(where: object, old: list[str]) -> str:
    """What to say of old names, or nothing where there are none."""
    return f"{where} has old names. Change {', '.join(old)}." if old else ""


# The saved files


def number(data: bytes, latest: int) -> int:
    """The format of a run file, or the latest one for a file that says none and holds no run. Raises where it's no JSON."""
    if head := HEAD.match(data[:200]):
        return int(head[1])
    found = json.loads(data)
    if not isinstance(found, dict):
        raise ValueError("it holds no run")
    given = found.get("format", 1 if "key" in found else latest)
    return given if type(given) is int else 0


def _read(path: Path) -> dict[str, Any]:
    try:
        found = json.loads(path.read_bytes())
    except (OSError, ValueError, RecursionError):
        return {}
    return found if isinstance(found, dict) else {}


def unmoved(root: Path, latest: int) -> Iterator[str]:
    """Each saved file or folder that `move_state.py` has still to move to the latest format, as text. It writes nothing. A file it can't read is left to `broken`."""
    done = _read(root / MOVED)
    if (root / UNDO).exists():
        yield f"{root / UNDO}: an undo of the move was cut off"
    if done.get("format") != latest:
        for backup in sorted(root.glob(BACKUPS)):
            if backup.name != done.get("backup") and not (backup / UNDONE).exists():
                yield f"{backup}: a move was cut off"
    for old in (*saved("state_files"), *saved("folders")):
        if (root / old).exists():
            yield f"{root / old}: this name is old"
    for path in sorted((root / "runs").glob("*.json")):
        try:
            with path.open("rb") as file:
                head = file.read(200)
            found = number(head if HEAD.match(head) else path.read_bytes(), latest)
        except (OSError, ValueError, RecursionError):
            continue
        if 0 < found < latest:
            yield f"{path}: it has the old format {found}"


def old_in_folders(root: Path) -> Iterator[str]:
    """As `unmoved`, for the files in the folder of each run, the clicks and the log. Slower, as it reads the whole log."""
    for old in saved("format_3_files"):
        yield from (f"{path}: this name is old" for path in sorted(root.glob(f"runs/*/{old}")))
    for old in saved("clicks"):
        yield from (f"{path}: this name is old" for path in sorted(root.glob(f"agent-settings/goes/{old}-*.json")))
    rows = [row.removeprefix("events.jsonl type=") for row in saved("format_3") if row.startswith("events.jsonl type=")]
    olds = {*rows, *saved("events")} - {*saved("format_3").values(), *saved("events").values()}
    log = root / "events.jsonl"
    if not olds or not log.is_file():
        return
    with log.open("rb") as lines:
        for at, line in enumerate(lines, 1):
            try:
                kind = json.loads(line).get("type")
            except (ValueError, RecursionError, AttributeError):
                continue
            if isinstance(kind, str) and kind in olds:
                yield f"{log}:{at}: the event `{kind}` has an old name"
                return


def broken(root: Path) -> Iterator[str]:
    """Each run or state file that is empty, cut off or can't be read. It goes on past each one."""
    for path in [*sorted((root / "runs").glob("*.json")), *sorted(root.glob("*.json")), *sorted(root.glob("workstreams/*/record.json"))]:
        try:
            if not isinstance(json.loads(path.read_bytes()), dict):
                raise ValueError("it holds no table")
        except (OSError, ValueError, RecursionError) as error:
            yield f"{path}: can't be read: {error}"


def command(checkout: Path | None = None) -> str:
    """The one command that lists the move. It takes the script of this commit, so it works after the clone has gone back, and it changes neither the clone nor a saved file. Empty with no script here."""
    checkout = checkout or CHECKOUT
    script = checkout / "scripts" / "move_state.py"
    try:
        asked = subprocess.run(["git", "-C", str(checkout), "rev-parse", "--verify", "HEAD"], capture_output=True, text=True)
        commit = "" if asked.returncode else asked.stdout.strip()
    except OSError:  # no git here
        commit = ""
    if not commit:
        return f"python3 {shlex.quote(str(script))}" if script.is_file() else ""
    copy, here = shlex.quote(str(Path.home() / ".cache" / "workshop-move" / commit[:12])), shlex.quote(str(checkout))
    return f"mkdir -p {copy} && git -C {here} archive {commit} scripts plugins/workshop/workshop/store.py | tar -x -C {copy} && python3 {copy}/scripts/move_state.py --checkout {here}"


def way_out(old: list[str]) -> str:
    """What to say of files that are not moved yet, with the command to run."""
    more = f", and {len(old) - 1} more" if len(old) > 1 else ""
    return f"{old[0]}{more}. The saved files have old names, so nothing was changed. To list the move, run: {f'`{found}`' if (found := command()) else '`scripts/move_state.py` in a checkout of workshop'}. docs/how-to/move-saved-files.md has the steps."

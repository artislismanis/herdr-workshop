"""Uploads each changed dashboard in `telemetry/` to Grafana, from the installed clone: dashboards.md."""

import fnmatch
import hashlib
import json
import math
import os
import re
import ssl
import subprocess
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import astuple, dataclass, replace
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .. import updates
from ..doctor import Result, token_file
from ..engine import Engine
from ..events import ID, Event, Field
from ..shell import ToolError
from ..store import Store, read_state, utc, write_whole
from . import Command, otel

KEYS = ("url", "folder", "token_file", "ca_file")  # `ca_file` alone may be left out
STATE = "dashboards.json"  # dashboards.md
COPIES = "dashboards"
LOCK = "dashboards.lock"
FILES = "telemetry/*-dashboard.json"
UID = re.compile(r"[A-Za-z0-9_-]{1,40}")
LIMIT = 5  # seconds a tick gives all files together
WAIT = 30  # seconds for each request of the command
LATE = 3600  # seconds of failed uploads before `workshop focus` says so
USAGE = "upload-dashboards [--replace <uid>]"
NO_TABLE = "There's no `[dashboards]` table in the config, so there's nowhere to upload to."


@dataclass(frozen=True)
class Grafana:
    url: str
    folder: str
    token_path: str
    token: str
    ca: str


@dataclass(frozen=True)
class Dashboard:
    path: str  # in the repo
    name: str  # its uid, else its file name
    digest: str
    body: dict[str, Any]  # without `id` and `version`
    fault: str = ""


class Waits(Exception):
    """Why an upload didn't land, so the next tick tries again."""


class Held(Exception):
    """Why a file isn't sent until it, the token or the table changes."""

    def __init__(self, kind: str, why: str) -> None:
        super().__init__(why)
        self.kind = kind


def _sha(found: str | bytes) -> str:
    return hashlib.sha256(found.encode() if isinstance(found, str) else found).hexdigest()


def _grafana(table: Any) -> tuple[Grafana | None, list[str]]:
    """What the table gives a call, or each fault in it. A fault names its key and never a value of `url` or of the token."""
    if not isinstance(table, dict):
        return None, ["[dashboards] must be a table"]
    faults = []
    for key in KEYS:
        value = table.get(key, "")
        if not isinstance(value, str):
            faults.append(f"dashboards.{key} must be text")
        elif not value and key != "ca_file":
            faults.append(f"dashboards.{key} is missing")
    if faults:
        return None, faults
    url, folder, ca = table["url"], table["folder"], table.get("ca_file", "")
    path = Path(os.path.expanduser(table["token_file"]))  # leaves an unknown `~name` as it is, where Path raises
    try:
        parts = urlsplit(url)
        _ = parts.port  # raises for one that is no number
        web = parts.scheme in ("http", "https") and bool(parts.hostname)
    except ValueError:
        web = False
    if not web:
        faults.append("dashboards.url must be an http or https address")
    if not UID.fullmatch(folder):
        faults.append("dashboards.folder must be the uid of a folder")
    token = ""
    if not path.is_absolute():
        faults.append("dashboards.token_file must be a full path, or start with `~`")
    else:
        try:
            token = path.read_text(encoding="utf-8").strip()
            if not token:
                faults.append(f"dashboards.token_file is empty: {path}")
        except (OSError, UnicodeDecodeError) as bad:
            faults.append(f"dashboards.token_file can't be read: {path}: {getattr(bad, 'strerror', '') or 'it is not text'}")
    if ca:
        ca = os.path.expanduser(ca)
        try:
            ssl.create_default_context().load_verify_locations(ca)
        except (OSError, ValueError):
            faults.append(f"dashboards.ca_file can't be read as a certificate: {ca}")
    return (None, faults) if faults else (Grafana(url, folder, str(path), token, ca), [])


def _installed() -> bool:
    return not updates.managed(updates.CHECKOUT) and updates.installed_copy(updates.CHECKOUT, updates.LINK)


def _plain(dashboard: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in dashboard.items() if key not in ("id", "version")}


def _parsed(path: str, raw: bytes) -> Dashboard:
    digest, file = _sha(raw), Path(path).name

    def faulty(why: str, name: str = file) -> Dashboard:
        return Dashboard(path, name, digest, {}, f"`{path}` {why}")

    try:
        found = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        return faulty("isn't JSON")
    if not isinstance(found, dict):
        return faulty("isn't a JSON object")
    if not (uid := found.get("uid")):
        return faulty("has no uid")
    if not (isinstance(uid, str) and UID.fullmatch(uid)):  # it goes into a path and an address
        return faulty("has a uid that isn't up to 40 letters, digits, `-` or `_`")
    if not (isinstance(title := found.get("title"), str) and title):
        return faulty("has no title", uid)
    if not (isinstance(panels := found.get("panels"), list) and panels):
        return faulty("has no panel", uid)
    return Dashboard(path, uid, digest, _plain(found))


def _files() -> tuple[str, list[Dashboard]]:
    """The commit of the clone, and each dashboard as committed there."""

    def git(*argv: str) -> bytes:
        return subprocess.run(["git", "-C", str(updates.CHECKOUT), *argv], capture_output=True, check=True).stdout

    commit = git("rev-parse", "HEAD").decode().strip()
    paths = [path for path in git("ls-tree", "-z", "--name-only", commit, "--", "telemetry/").decode("utf-8", "replace").split("\0") if fnmatch.fnmatchcase(path, FILES)]
    found = [_parsed(path, git("cat-file", "blob", f"{commit}:{path}")) for path in paths]
    twice = {name for name, count in Counter(one.name for one in found if UID.fullmatch(one.name)).items() if count > 1}
    return commit, [replace(one, fault=f"`{one.path}` has the uid of another file") if one.name in twice else one for one in found]


def _state(store: Store) -> dict[str, Any]:
    """A part that is missing or damaged counts as empty, so nothing counts as uploaded."""
    found = read_state(store, STATE)
    state: dict[str, Any] = {}
    for part, kind in (("sent", dict), ("sending", dict), ("held", dict), ("tried", (int, float))):
        held = found.get(part)
        state[part] = {key: value for key, value in held.items() if isinstance(value, kind)} if isinstance(held, dict) else {}
    down = found.get("down")
    state["down"] = down if isinstance(down, dict) and isinstance(down.get("since"), (int, float)) else {}
    return state


def _ask(to: Grafana, method: str, path: str, body: dict[str, Any] | None, deadline: float) -> tuple[int, dict[str, Any] | None]:
    """The status, and the answer where it is a JSON object."""
    if (wait := min(deadline - time.monotonic(), WAIT)) <= 0:
        raise Waits("Grafana took too long to answer")
    headers = {"Authorization": f"Bearer {to.token}", "Accept": "application/json", "Content-Type": "application/json"}
    try:
        status, raw = otel.call(method, f"{to.url.rstrip('/')}/api/{path}", headers, None if body is None else json.dumps(body).encode(), to.ca, wait, None)
    except otel.Failed as bad:
        raise Waits(f"Grafana wasn't reached, as {str(bad).partition(':')[0]}") from None  # after a `:` can come its host name
    try:
        found = json.loads(raw)
    except (ValueError, RecursionError):
        found = None
    return status, found if isinstance(found, dict) else None


def _refusal(status: int) -> Exception:
    """What a status that isn't the one wanted means. Never with what Grafana said, which can quote the token or its address."""
    if 300 <= status < 500:
        outside = ". It can sit outside `folder`, as Grafana hides it from the token" if status == 403 else ""
        return Held("refused", f"Grafana answered {status}{outside}")
    return Waits("Grafana's answer wasn't that of a dashboard" if status == 200 else f"Grafana answered {status}")


def _live(to: Grafana, uid: str, deadline: float) -> dict[str, Any] | None:
    """The dashboard as Grafana has it, or None where it has none."""
    status, found = _ask(to, "GET", f"dashboards/uid/{uid}", None, deadline)
    if status == 404 and found is not None:
        return None
    live = (found or {}).get("dashboard")
    if status == 200 and isinstance(live, dict) and type(live.get("version")) is int:
        return live
    raise _refusal(status)


def _keep(root: Path, uid: str, live: dict[str, Any]) -> Path:
    """Saves the live dashboard by uid and version, and writes over no other copy."""
    folder = root / COPIES
    folder.mkdir(parents=True, exist_ok=True)
    text = json.dumps(live, indent=2)
    path, number = folder / f"{uid}.v{live['version']}.json", 1
    while path.exists() and path.read_bytes() != text.encode():
        number += 1
        path = folder / f"{uid}.v{live['version']}.{number}.json"
    if not path.exists():
        write_whole(path, text)
    return path


def _record(engine: Engine, to: Grafana, state: dict[str, Any], one: Dashboard, version: int, commit: str) -> None:
    """Saves that Grafana has the file, and logs the upload where a `commit` of ours put it there."""
    state["sent"][one.name] = {"digest": one.digest, "version": version, "url": _sha(to.url), "body": one.body}
    state["sending"].pop(one.name, None)
    engine.store.write(STATE, state)
    if commit:
        engine.store.note("workshop", "dashboards", "dashboard_uploaded", uid=one.name, commit=commit)


def _upload(engine: Engine, to: Grafana, state: dict[str, Any], one: Dashboard, commit: str, forced: bool, deadline: float) -> str:
    """Sends one file, where the live dashboard is the last upload, or none, or `forced`. Gives what it did."""
    live = _live(to, one.name, deadline)
    if live is not None and _plain(live) == one.body:  # an upload whose answer got lost ends here too
        sending = state["sending"].get(one.name, {})
        _record(engine, to, state, one, live["version"], sending.get("commit", "") if sending.get("digest") == one.digest else "")
        return "is the same in Grafana"
    if live is not None:
        last = state["sent"].get(one.name, {})
        ours = (last.get("url"), last.get("version"), last.get("body")) == (_sha(to.url), live["version"], _plain(live))
        if not (ours or forced):
            raise Held("changed", f"someone changed it in Grafana. Compare that with `{one.path}` first")
        try:
            copy = _keep(engine.store.root, one.name, live)
        except OSError as bad:
            raise Waits(f"the copy of the live dashboard couldn't be saved: {bad.strerror}") from None
        if forced:
            print(f"The copy of {one.name} as it was is in {copy}")
    state["sending"][one.name] = {"digest": one.digest, "commit": commit}
    engine.store.write(STATE, state)
    over = {} if live is None else {"id": live.get("id"), "version": live["version"]}
    status, found = _ask(to, "POST", "dashboards/db", {"dashboard": one.body | over, "folderUid": to.folder, "overwrite": False}, deadline)
    if status in (409, 412):
        raise Held("changed", f"someone saved it in Grafana during the upload. Compare that with `{one.path}` first")
    version = (found or {}).get("version")
    if not (status == 200 and type(version) is int):
        raise _refusal(status)
    _record(engine, to, state, one, version, commit)
    return f"is uploaded, as version {version}"


def _line(entry: dict[str, Any]) -> str:
    name, kind = entry.get("name", ""), entry.get("kind", "")
    command = f"upload-dashboards --replace {name}" if kind == "changed" else "upload-dashboards"
    return f"Dashboard {name} isn't uploaded, as {entry.get('why', '')}: `workshop {command}`"


def _round(engine: Engine, to: Grafana, commit: str, files: list[Dashboard], by_hand: bool, forced: str = "") -> int:
    """One pass over the files. A tick has LIMIT for them all, and skips those held. Gives how many aren't uploaded."""
    deadline = math.inf if by_hand else time.monotonic() + LIMIT
    state = _state(engine.store)
    paths = {one.path for one in files}
    for part in ("held", "tried"):
        state[part] = {path: value for path, value in state[part].items() if path in paths}
    pending: list[tuple[Dashboard, str]] = []
    left = 0
    for one in files:
        if one.fault:
            entry = {"name": one.name, "why": one.fault, "kind": "faulty"}
            if by_hand or state["held"].get(one.path) != entry:
                print(_line(entry))
            state["held"][one.path] = entry
            left += 1
            continue
        key = _sha(json.dumps([one.digest, *astuple(to)]))
        last = state["sent"].get(one.name, {})
        if one.name != forced and (last.get("digest"), last.get("url")) == (one.digest, _sha(to.url)):
            state["held"].pop(one.path, None)
        elif by_hand or state["held"].get(one.path, {}).get("key") != key:
            pending.append((one, key))
        else:
            left += 1
    pending.sort(key=lambda found: (found[0].name != forced, state["tried"].get(found[0].path, 0), found[0].path))
    if not pending:
        state["down"] = {}
    if state != _state(engine.store):
        engine.store.write(STATE, state)
    for turn, (one, key) in enumerate(pending):
        if turn and deadline - time.monotonic() < LIMIT / 5:
            return left + len(pending) - turn
        tried = state["tried"].get(one.path, 0)
        state["tried"][one.path] = engine.clock()  # saved before the calls, so a tick that dies here leaves the others their turn
        state["held"].pop(one.path, None)
        engine.store.write(STATE, state)
        try:
            said = _upload(engine, to, state, one, commit, one.name == forced, deadline)
        except Waits as bad:
            if turn and time.monotonic() >= deadline:  # the files ahead of it took the time, so it goes first next time
                state["tried"][one.path] = tried
                engine.store.write(STATE, state)
                return left + len(pending) - turn
            left += 1
            if by_hand or not state["down"]:
                print(f"Dashboard {one.name} isn't uploaded, as {bad}")
            state["down"] = {"since": state["down"].get("since", engine.clock())}
        except Held as bad:
            left += 1
            state["sending"].pop(one.name, None)
            state["held"][one.path] = {"name": one.name, "why": str(bad), "kind": bad.kind, "key": key}
            state["down"] = {}
            print(_line(state["held"][one.path]))
        else:
            state["down"] = {}
            print(f"Dashboard {one.name} {said}")
        engine.store.write(STATE, state)
    return left


def consult(engine: Engine, cfg: dict[str, Any]) -> None:
    """The tick's upload. It finds nothing for `settle`, and runs here as this is outside the lock."""
    if "dashboards" not in cfg or not _installed():
        return
    to, faults = _grafana(cfg["dashboards"])
    if to is None:
        print(f"Dashboards: nothing is uploaded, as {'. '.join(faults)}")
        return
    with otel.alone(engine.store.root, LOCK) as free:
        if free:
            _round(engine, to, *_files(), by_hand=False)


def upload_dashboards(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> None:
    words = argv[1:]
    if words and (len(words) != 2 or words[0] != "--replace"):
        raise ToolError(f"Usage: workshop {USAGE}")
    if "dashboards" not in cfg:
        raise ToolError(NO_TABLE)
    if not _installed():
        raise ToolError(f"Only the installed copy of workshop uploads dashboards, so nothing was sent. Run `{updates.LINK.resolve()} upload-dashboards`.")
    to, faults = _grafana(cfg["dashboards"])
    if to is None:
        raise ToolError(f"Nothing was sent, as {'. '.join(faults)}.")
    forced = words[1] if words else ""
    with otel.alone(engine.store.root, LOCK) as free:
        if not free:
            raise ToolError("Another upload is running, so try again in a moment.")
        commit, files = _files()
        if words:
            named = [one for one in files if one.name == forced and UID.fullmatch(forced)]
            if not named:
                known = ", ".join(sorted({one.name for one in files if UID.fullmatch(one.name)}))
                raise ToolError(f"No file in `telemetry/` has the uid `{forced}`, so nothing was sent. The uids are: {known or 'none'}.")
            if named[0].fault:
                raise ToolError(f"Nothing was sent, as {named[0].fault}.")
        if _round(engine, to, commit, files, by_hand=True, forced=forced):
            raise ToolError("Not every dashboard is uploaded. The lines above say why.")
    print("Every dashboard is uploaded.")


def lines(store: Store, now: float) -> list[str]:
    """What `workshop focus` says of the uploads."""
    state = _state(store)
    found = [_line(entry) for _, entry in sorted(state["held"].items())]
    if state["down"] and now - state["down"]["since"] > LATE:
        found.append(f"No changed dashboard has got to Grafana since {utc(state['down']['since'])}: `workshop upload-dashboards` says why")
    return found


def doctor(cfg: dict[str, Any]) -> list[Result]:
    if "dashboards" not in cfg:
        return []
    title = "dashboards upload to Grafana"
    to, faults = _grafana(cfg["dashboards"])
    if to is None:
        return [Result(title, False, ". ".join(faults))]
    if shared := token_file(Path(to.token_path)).note:
        return [Result(title, False, f"dashboards.token_file: {shared.removeprefix('warning: ')}")]
    if updates.managed(updates.CHECKOUT):
        return [Result(title, True, note="warning: herdr installed this copy from GitHub, so it uploads nothing")]
    try:
        status, found = _ask(to, "GET", f"folders/{to.folder}", None, time.monotonic() + LIMIT)
    except Waits as down:
        return [Result(title, True, note=f"warning: {down}")]
    good = status == 200 and found is not None
    return [Result(title, True, note="" if good else f"warning: Grafana answered {status} to a read of `dashboards.folder`, so check the token and the folder")]


EVENTS = {"dashboard_uploaded": Event("2026-12-30", "A dashboard in `telemetry/` was uploaded to Grafana. It is logged under `workshop` and `dashboards`.", {"uid": Field("the uid of the dashboard", mark=ID), "commit": Field("the commit of the file sent", mark=ID)})}

COMMANDS = {"upload-dashboards": Command(USAGE, 0, upload_dashboards, does="What it does: It touches no run. It uploads each changed dashboard in `telemetry/` to the Grafana of `[dashboards]`. `--replace` also sends one over a change made in Grafana, once a copy of that is saved.\nNext: No run moves. Where a line says a dashboard isn't uploaded, fix what it names and run it again.\nUndo: Revert the file in git, or restore an older version in Grafana.")}

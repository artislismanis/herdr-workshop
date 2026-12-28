"""The files a person reads before they merge, built in and from `repos.<name>.key_files`: key_files.md."""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ..doctor import Result
from ..engine import Engine
from ..engine_base import KEY_HELD, UPDATES, pr_key
from ..events import ID, Event, Field
from ..scanners import safe_name
from ..shadow import only_globs, path_glob
from ..tools import sets_checks, sets_rules

NAMED = 5  # files a reason names


def patterns(cfg: Mapping[str, Any], name: str) -> list[str]:
    return cfg["repos"][name].get("key_files", [])


def check_config(cfg: Mapping[str, Any]) -> str:
    for name, repo in cfg.get("repos", {}).items():
        where, table = f"repos.{name}.key_files", repo.get("key_files", [])
        if not isinstance(table, list):
            return f"{where} must be a list of paths and patterns"
        for one in table:
            if not (only_globs([one]) and one.strip() and ".." not in one.split("/")):
                return f"{where} has {one!r}. Each is a path or a pattern from the repo's root, with `*` and `**` only, and no `..`, leading `/` or `./`, or trailing `/`"
    return ""


def doctor(cfg: dict[str, Any]) -> list[Result]:
    found = []
    for name in cfg.get("repos", {}):
        added = patterns(cfg, name)
        note = f"files that set rules, files that change checks, and {', '.join(added) if added else 'none from key_files'}"
        found.append(Result(f"{name}: key files", True, note=note))
    return found


def matched(cfg: Mapping[str, Any], name: str, changes: Mapping[str, Any]) -> list[str] | None:
    """The key files of what `Tools.key_changes` read, or None where the list of files can't be read in full."""
    if changes["paths"] is None:
        return None
    if changes["bumps"]:
        return []
    globs = [path_glob(one) for one in patterns(cfg, name)]
    return list(dict.fromkeys(path for path in changes["paths"] if sets_rules(path) or sets_checks(path) or path in changes["sectioned"] or any(one.fullmatch(path) for one in globs)))


def changed(engine: Engine, cfg: Mapping[str, Any], name: str, url: str, head: str) -> list[str] | None:
    """matched() for the PR at head. A version bump keeps its exemption over workshop's own updates, and over no other commit that isn't from Dependabot."""
    changes = engine.tools.key_changes(url, head)
    if changes["bumps"] and changes["others"]:
        made = {updated for updated, _ in engine.store.read(UPDATES).get(url, [])}
        work = Path(cfg["repos"][name]["path"]).expanduser()
        changes = changes | {"bumps": all(len(parents) == 2 and parents[0] in made and engine.tools.took_base(work, url, *parents, sha, changes["base"]) for sha, parents in changes["others"])}
    return matched(cfg, name, changes)


def reason(files: list[str] | None) -> str:
    """Why a PR with these key files is held."""
    if files is None:
        return f"its list of files can't be read in full, so {KEY_HELD} it"
    named = ", ".join(f"`{safe_name(path)}`" for path in files[:NAMED])
    more = f" and {len(files) - NAMED} more" if len(files) > NAMED else ""
    return f"it changes key files, which {KEY_HELD}: {named}{more}"


def held(engine: Engine, cfg: Mapping[str, Any], name: str, url: str, head: str, log: bool = False) -> str:
    """Why the key files of the PR at head hold a merge with no go, or nothing. With log, the first hold of the PR goes in the log."""
    files = changed(engine, cfg, name, url, head)
    if files == []:
        return ""
    if log:
        log_held(engine, name, url, files)
    return reason(files)


def log_held(engine: Engine, name: str, url: str, files: list[str] | None) -> None:
    """Puts the first hold of the PR in the log, and no later one."""
    if any(e["type"] == "key_files_held" and pr_key(e["pr"]) == pr_key(url) for e in engine.store.history()):
        return
    from ..merging import key_of  # here, as merging loads this module's caller

    engine.store.note(name, key_of(engine, url), "key_files_held", pr=url, files=files or [])


EVENTS = {
    "key_files_held": Event("2026-12-28", "A merge with no go was held for a key file, the first time for this PR. See features/key_files.md.", {"pr": Field("the PR's URL", mark=ID), "files": Field("a list of the key files, empty where the list of files couldn't be read in full")}),
}

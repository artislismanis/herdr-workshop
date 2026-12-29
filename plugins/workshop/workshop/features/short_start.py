"""A shorter start of the Principal chat, the second factor of its trial: short_start.md."""

import hashlib
import json
import re
import shutil
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from .. import transcripts
from ..pipeline import PROSE_SKILL, role_settings
from ..store import Store, write_whole

STATE = "short-start.json"  # the full brief, what the trial added to the settings and the skill names seen
KEPT = ("use-workshop", "workflow-authoring")  # hiding the second adds more to the tools than the whole list saves: short_start.md
SKILLS = ".claude/skills"
PARTS = ("hooks", "agents", "commands", "output-styles", "monitors", "themes", "bin", ".mcp.json", ".lsp.json", "settings.json")
MANIFEST_PARTS = {"hooks", "agents", "commands", "outputStyles", "mcpServers", "lspServers", "monitors", "themes", "settings", "channels", "experimental"}

# Each skill: when to load it, and the start of each line of the brief that moves to it. Never list a guard: short_start.md.
JOBS = {
    "principal-open": ("Load as the chat opens, and again after a restart.", (
        "Do these as the chat opens", "1. Read `~/.local/state/lead-handover/lead.md`", "2. Start `workshop wait`", "3. Set a schedule", "4. Open the chat with the person",
        "The person wants two things first.", "2. Run `workshop needs-you --json`. Name the first three",
    )),
    "principal-steer": ("Load before you act at a look, or start or steer a run.", (
        "3. Act on a run with no progress", "4. Fill each spare slot", "5. Never idle while runs build", "Keep the work short:", "- At the second fault of one kind", "- Where the repo sets `second_check`",
        "- For any other fix", "- Tell an agent when its evidence", "- Write done lines", "- A run can wait while the automatic Operator", "- Before any start or `prepare`", "- Start more work while load",
        "- With `max_active` runs going", "- As a PR opens, check for a clash", "- An agent can end its turn", "- Give a run at work your guidance", "- Where a note changes a done line",
        "- Where you can't clear a block", "- Have a second agent check", "- Never report the same blocker twice", "- Leave the first retry of a plain stop", "- Leave the code of a run",
    )),
    "principal-helpers": ("Load before you start a helper or an agent outside workshop.", (
        "- Find the workspace of the worktree", "- A start can fail with `agent_not_ready`", "- Watch that agent and unblock it", "- Start each helper agent", "- For the `Agent` tool",
        "- For `herdr agent start`", "- A `cd` sticks only", "- Where you can't set the start folder",
    )),
    "principal-fresh-chat": ("Load once `workshop wait` says the chat is long, or to start a fresh one.", (
        "Each call reads this whole chat again", "1. Write `~/.local/state/lead-handover/lead.md`", "2. Run `workshop lead --fresh`.",
    )),
    "principal-state": ("Load before you read the state, logs or config of workshop, or on a failed install.", (
        "- `workshop status` lists every run.", "- `workshop --help` lists", "- `~/.local/state/workshop/` holds", "- `operator.json` in a run folder", "- The agent for a run works",
        "- `journalctl --user", "- With `install` in `[operator] act`",
    )),
    "principal-cards": ("Load before you show a decision or add a question of your own.", (
        "- Run `workshop needs-you --json` before you talk about a decision", "- Ask about one decision per message", "- Where a card has fewer than three", "- Act on their answer", "- Where an entry that is no gate", "- Add your own question", "- Use `workshop hold <repo>/<key>",
    )),
    "principal-evening": ("Load for the list for the night, after 17 00 or as the person stops.", (
        "Work that needs one word from the person", "- Run `workshop needs-you --tonight`", "- `Will wait on you` holds", "- Ask the first decision in the same message", "- With both lists empty",
    )),
    "principal-release": ("Load at a `release` gate, or once the data of its `Measure` steps is in.", (
        "- Where the data of `Measure:` steps is in",
    )),
    "principal-follow-ups": ("Load before you bring follow-up work items to the person.", (
        "- Run `workshop follow-ups --json`", "- While a run is live, open no dialog for them.",
    )),
}


def on(cfg: Mapping[str, Any]) -> bool:
    return role_settings(cfg, "principal").get("short_start_trial") is True


def split(brief: str, folder: Path) -> tuple[str, dict[str, str]]:
    """The short brief, and the text of each skill in `folder`. A line that no job lists stays in the brief."""
    kept: list[str] = []
    moved: dict[str, list[str]] = {name: [] for name in JOBS}
    for line in brief.split("\n"):
        name = next((name for name, (_, starts) in JOBS.items() if line.startswith(starts)), "")
        (moved[name] if name else kept).append(line)
    named = "".join(f"- `{name}`: {JOBS[name][0]}\n" for name, lines in moved.items() if lines)
    head = f"## Skills for one job\n\nThe rules for these jobs are in skills. Load the skill with `Skill` before its job. Where it isn't listed, read `{folder}/<name>/SKILL.md`.\n\n"
    short = re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).rstrip("\n") + f"\n\n{head}{named}"
    skills = {name: f"---\nname: {name}\ndescription: {JOBS[name][0]}\n---\n\nThese rules are part of the brief of the Principal.\n\n" + "\n".join(lines) + "\n" for name, lines in moved.items() if lines}
    return short, skills


def _json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _plugins(prose: str) -> tuple[list[str], tuple[str, ...]]:
    """The plugins you have on that hold skills and nothing else, so no guard goes with them, less each with a skill that stays. And how a skill of any installed plugin starts."""
    from ..tools import claude_settings  # here, as tools.py imports the features

    folder = transcripts.claude_config() / "plugins"
    installed = _json(folder / "installed_plugins.json").get("plugins", {})
    markets = _json(folder / "known_marketplaces.json")
    alone = []
    for name, enabled in claude_settings().get("enabledPlugins", {}).items():
        path = next((entry["installPath"] for entry in installed.get(name, ()) if entry.get("installPath")), "")
        if enabled is not True or not path or not (Path(path) / "skills").is_dir() or any((Path(path) / part).exists() for part in PARTS):
            continue
        plugin, _, market = name.partition("@")
        if prose.startswith(f"{plugin}:") or any((Path(path) / "skills" / kept).is_dir() for kept in KEPT):
            continue
        listed = _json(Path(markets.get(market, {}).get("installLocation", folder)) / ".claude-plugin" / "marketplace.json").get("plugins", [])
        manifest = _json(Path(path) / ".claude-plugin" / "plugin.json")
        if manifest and not MANIFEST_PARTS & {*manifest, *(key for entry in listed if entry.get("name") == plugin for key in entry)}:
            alone.append(name)
    return alone, tuple(f"{name.partition('@')[0]}:" for name in installed)


def _listed(paths: Iterable[Path]) -> set[str]:
    """Each skill name in the skill lists of these chats."""
    found: set[str] = set()
    for path in paths:
        for entry in transcripts.entries(path, ('"skill_listing"',)) if path.is_file() else ():
            note = transcripts.fields(entry.get("attachment"))
            if note.get("type") == "skill_listing":
                found.update(note.get("names", ()))
    return found


def _digest(brief: str) -> str:
    """Claude Code drops HTML comments and moves blank lines as it loads a file, so neither counts."""
    lines = (line.rstrip() for line in re.sub(r"<!--.*?-->", "", brief, flags=re.S).split("\n"))
    return hashlib.sha256("\n".join(line for line in lines if line).encode()).hexdigest()


def _settings(path: Path) -> dict[str, Any] | None:
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(found, dict):
            return found
        raise ValueError("it holds no object")
    except (OSError, ValueError) as failed:
        print(f"workshop: {path} can't be read, so the shorter start stays off and the file is left as it is: {failed}", file=sys.stderr)
        return None


def apply(store: Store, cfg: Mapping[str, Any], home: Path, shorter: bool, plugins_out: bool | None = None, chats: Iterable[Path] = ()) -> dict[str, Any]:
    """Writes the brief, skills and local settings of one version, and gives what should then load. With no `plugins_out`, the plugins stay as they are. The trial changes only the entries it added."""
    from ..tools import LOCAL_SETTINGS, full_paths  # here, as tools.py imports the features

    record = store.read(STATE)
    path = home / LOCAL_SETTINGS
    settings = _settings(path)
    shorter = shorter and settings is not None
    brief = record["brief"] if "brief" in record else (home / "CLAUDE.md").read_text(encoding="utf-8")
    short, skills = split(brief, home / SKILLS)
    seen = {*record.get("seen", ()), *_listed(chats)}
    prose = str(cfg.get("prose_skill", PROSE_SKILL)).strip()
    alone, prefixes = _plugins(prose)
    own = transcripts.claude_config() / "skills"
    names = {*seen, *(one.name for one in own.glob("*") if (one / "SKILL.md").is_file())} - {prose, *KEPT, *JOBS}
    hide = sorted(name for name in names if not name.startswith(prefixes)) if shorter else []
    files = full_paths(cfg.get("agents_skip_memory", [])) if shorter else []
    wanted: dict[str, Any] = {"claudeMdExcludes": files, "skillOverrides": dict.fromkeys(hide, "user-invocable-only")}
    if plugins_out is not None:
        wanted["enabledPlugins"] = dict.fromkeys(alone if plugins_out else [], False)
    before, added = record.get("added", {}), dict(record.get("added", {}))
    new = None if settings is None else dict(settings)
    for key, entries in wanted.items() if new is not None else ():
        theirs = new.pop(key, type(entries)())
        if isinstance(entries, list):
            theirs = [one for one in theirs if one not in before.get(key, ())]
            added[key] = [one for one in entries if one not in theirs]
            merged: Any = theirs + added[key]
        else:
            theirs = {name: value for name, value in theirs.items() if name not in before.get(key, ())}
            added[key] = [name for name in entries if name not in theirs]
            merged = theirs | {name: entries[name] for name in added[key]}
        if merged:
            new[key] = merged
    record |= {"brief": brief, "seen": sorted(seen)}
    # Both lists are on record before the settings change, so a hook killed here leaves no entry that nobody can take out.
    store.write(STATE, record | {"added": {key: sorted({*before.get(key, ()), *added.get(key, ())}) for key in {*before, *added}}})
    text = short if shorter else brief
    write_whole(home / "CLAUDE.md", text)
    (home / SKILLS).mkdir(parents=True, exist_ok=True)  # Claude Code watches only a folder that was there as the chat started
    for name in JOBS:
        if shorter and name in skills:
            (home / SKILLS / name).mkdir(exist_ok=True)
            write_whole(home / SKILLS / name / "SKILL.md", skills[name])
        elif (home / SKILLS / name).exists():
            shutil.rmtree(home / SKILLS / name)
    if new != settings:
        write_whole(path, json.dumps(new, indent=2) + "\n")
    store.write(STATE, record | {"added": added})
    return {"shorter": shorter, "brief": _digest(text), "hidden": hide, "files": files, "plugins": alone}


def plugins_out(store: Store) -> bool:
    """Whether the settings that a new chat started with turn plugins off."""
    return bool(store.read(STATE).get("added", {}).get("enabledPlugins"))


def end(store: Store, cfg: Mapping[str, Any], home: Path) -> bool:
    """With the trial off, brings back the brief and settings of today. Gives whether there was anything to undo."""
    if not store.state_path(STATE).exists():
        return False
    apply(store, cfg, home, shorter=False, plugins_out=False)
    if not any(store.read(STATE).get("added", {}).values()):  # settings that can't be read keep the record, for the next start
        store.state_path(STATE).unlink()
    return True


def drop(store: Store, home: Path) -> None:
    """For a tab that opens with the trial off. Its brief and settings are written anew, so only the skills and the record are left."""
    if store.state_path(STATE).exists():
        for name in JOBS:
            if (home / SKILLS / name).exists():
                shutil.rmtree(home / SKILLS / name)
        store.state_path(STATE).unlink()


def loaded(path: Path, last: str, home: Path, expect: Mapping[str, Any], out: bool) -> bool | None:
    """Whether plugin skills were out of the stretch that ends at the reply `last`. Nothing where what loaded isn't what its turn wrote, or can't be told. `out` stands where the chat has no skill list."""
    brief, files, listed, upto = None, [], None, (None, [], None)
    for entry in transcripts.entries(path, ('"instructions"', '"skill_listing"', last)):
        if transcripts.fields(entry.get("message")).get("id") == last:
            upto = brief, files, listed  # the next load can be on disk before the hook runs
            continue
        note = transcripts.fields(entry.get("attachment"))
        if note.get("type") == "instructions":
            found = {one.get("path"): one.get("content", "") for one in note.get("files", ())}
            if str(home / "CLAUDE.md") in found:
                brief, files = found[str(home / "CLAUDE.md")], list(found)
        elif note.get("type") == "skill_listing":
            listed = [*(listed or () if note.get("isInitial") is False else ()), *note.get("names", ())]
    brief, files, listed = upto
    if brief is None or _digest(brief) != expect["brief"] or set(files) & set(expect["files"]) or set(listed or ()) & set(expect["hidden"]):
        return None
    starts = tuple(f"{name.partition('@')[0]}:" for name in expect["plugins"])
    return out if listed is None else bool(starts) and not any(name.startswith(starts) for name in listed)

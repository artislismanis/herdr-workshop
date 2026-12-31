"""The tick tries a merge of each pair of green PRs, before one of them merges: merge_clash.md."""

from itertools import combinations
from pathlib import Path
from typing import Any

from ..boardview import number_of
from ..engine import STOPS, Engine
from ..engine_base import TICK_MERGES, MERGED_PRS, MERGING, ci_state, same_pr, stack_of
from ..etags import _fits
from ..merging import delivered, delivers
from ..open_prs import shared
from ..shell import ToolError
from ..stopcards import CLASH
from ..store import Run, read_state
from ..tick import log_change
from ..tools import NoCommit
from . import asks

STATE = "merge-clashes.json"
NAMED = 3  # files a line on the card of `M` names
SAME_TICK = 15  # seconds: a shared read this new was made by this tick
SAVED = {
    "pairs": {"heads": dict, "files": [str], "first": str, "apart": str, "below": [str]},
    "untested": {"heads": dict, "why": str},
}


def load(engine: Engine) -> dict[str, Any]:
    """The saved state, less each part that has the wrong shape, so the next tick tests that again."""
    found = read_state(engine.store, STATE)
    parts = {name: found[name] if isinstance(found.get(name), dict) else {} for name in ("green", *SAVED)}

    def sound(key: str, entry: object, shape: dict[str, Any]) -> bool:
        return _fits(entry, shape) and len(heads := entry["heads"]) == 2 and all(isinstance(head, str) for head in heads.values()) and " ".join(sorted(heads)) == key

    green = {url: head for url, head in parts["green"].items() if isinstance(head, str)}
    return {"green": green} | {name: {key: entry for key, entry in parts[name].items() if sound(key, entry, shape)} for name, shape in SAVED.items()}


def builds(engine: Engine, cfg: dict[str, Any], runs: list[Run]) -> dict[str, Run]:
    """The run that built each PR still open, as far as workshop knows, by URL."""
    ended = asks.ended_prs(engine.store)
    found: dict[str, Run] = {}
    for run in runs:
        if run.repo in cfg.get("repos", {}) and run.pr and run.pr not in ended and delivers(run) and not run.merged_by:
            found.setdefault(run.pr, run)
    return found


def head_of(engine: Engine, url: str, health: dict[str, dict[str, Any]]) -> tuple[str, bool]:
    """The head of the PR, and whether it's open, its checks passed and it doesn't conflict with its base."""
    now = health.get(url) or engine.tools.health(url, fresh=True)
    return now["head"], now["state"] == "OPEN" and now["mergeable"] != "CONFLICTING" and ci_state(now["checks"]) == "passed"


def trial(engine: Engine, path: Path, pair: dict[str, str], fetched: dict[str, str]) -> list[str]:
    """The files in conflict. Each PR whose head git lacks is fetched once a tick, and git is asked again."""
    try:
        return engine.tools.clashing_pair(path, *pair.values())
    except NoCommit as lacks:
        for url, head in pair.items():
            if head not in lacks.commits or url in fetched:
                continue
            try:
                engine.tools.fetch_pr_head(path, url)
                fetched[url] = ""
            except STOPS as failed:
                fetched[url] = str(failed)
        try:
            return engine.tools.clashing_pair(path, *pair.values())
        except STOPS as again:
            raise ToolError("; ".join([str(again), *filter(None, map(fetched.get, pair))])) from again


def merges_into(engine: Engine, run: Run, base: str) -> str:
    """The branch a PR with this base lands on. In a stack workshop built, that is the base of the bottom PR."""
    for layer in engine.store.stacked_on(run):
        if base != run.base:  # GitHub has it on another branch than the layer below
            break
        run, base = layer, engine.tools.pr_state(layer.pr, fresh=True)["baseRefName"] if layer.pr else layer.base
    return base


def one_stack(engine: Engine, prs: dict[str, Run], a: str, b: str) -> bool:
    """Whether workshop built the two as layers of one stack."""
    return prs[b].key in stack_of(engine.store, prs[a], list(prs.values()))


def placed(engine: Engine, prs: dict[str, Run], pair: dict[str, str], seen: dict[str, tuple[str, str, str, list[str]]]) -> tuple[str, list[str]] | None:
    """For a pair that conflicts: why it's left out, if it is, and which sits on a lower layer. None where a head has moved or a PR is over."""
    for url, head in pair.items():
        if url not in seen:
            pr, stack = engine.tools.pr_state(url, fresh=True), engine.tools.open_stack(url)
            seen[url] = pr.get("state", "OPEN"), pr.get("headRefOid", head), engine.tools.stack_base(url) if stack else merges_into(engine, prs[url], pr["baseRefName"]), stack
    if any(seen[url][:2] != ("OPEN", head) for url, head in pair.items()):
        return None
    a, b = pair
    apart = "stack" if b in seen[a][3] or a in seen[b][3] or one_stack(engine, prs, a, b) else "branches" if seen[a][2] != seen[b][2] else ""
    return apart, [url for url in pair if url in seen[url][3][1:]]


def try_pairs(engine: Engine, cfg: dict[str, Any], prs: dict[str, Run], health: dict[str, dict[str, Any]], saved: dict[str, Any], found: dict[str, Any]) -> None:
    """Tries each pair of green PRs in one repo that has no result at these heads. A saved clash gets no new trial, but its place is read again."""
    name = next(iter(prs.values())).repo
    heads: dict[str, str] = {}  # of the green ones
    now: dict[str, str] = {}
    for url, run in prs.items():
        why = ""
        try:
            now[url], passed = head_of(engine, url, health)
            head = now[url] if passed else ""
        except Exception as failed:  # the head saved last stands, so a known pair stays listed
            head, why = saved["green"].get(url, ""), f"merge clash: reading {url}: {failed}"
        found["read"].append(url)
        found["said"][f"merge_clash {url}"] = name, run.key, why
        if head:
            heads[url] = head
    found["green"] |= heads
    path = Path(cfg["repos"][name]["path"]).expanduser()
    fetched: dict[str, str] = {}
    seen: dict[str, tuple[str, str, str, list[str]]] = {}
    for a, b in combinations(sorted(now | heads), 2):
        key, pair = f"{a} {b}", {url: (now | heads)[url] for url in (a, b)}
        old = saved["pairs"].get(key, {})
        old = old if old.get("heads") == pair else {}
        if old and not old["files"]:
            continue
        if not old and (not pair.keys() <= heads.keys() or one_stack(engine, prs, a, b)):
            continue
        why = ""
        try:
            files = old["files"] if old else trial(engine, path, pair, fetched)
            if (place := placed(engine, prs, pair, seen) if files else ("", [])) is not None:
                found["pairs"][key] = {"heads": pair, "files": files, "first": old.get("first", a), "apart": place[0], "below": place[1]}
        except Exception as failed:
            why = " ".join(str(failed).split())
            if not old:
                found["untested"][key] = {"heads": pair, "why": why}
        found["said"][f"merge_clash {key}"] = name, prs[a].key, why and f"merge clash: {a} and {b} {'keep the place read last' if old else 'are untested'}: {why}"
    found["heads"] |= now | {url: head for url, (_, head, _, _) in seen.items()}


def consult(engine: Engine, cfg: dict[str, Any], age: float = SAME_TICK) -> dict[str, Any] | None:
    """The reads and trial merges. `settle` saves what they find, before a merge starts. A shared read older than `age` won't do."""
    repos: dict[str, dict[str, Run]] = {}
    for url, run in builds(engine, cfg, engine.store.all()).items():
        if run.stands in ("finished", "working"):  # one at work at `ci` can finish in this tick
            repos.setdefault(run.repo, {})[url] = run
    repos = {name: prs for name, prs in repos.items() if len(prs) > 1}
    if not repos:
        return None
    saved = load(engine)
    found: dict[str, Any] = {"repos": list(cfg["repos"]), "saved": saved, "read": [], "heads": {}, "green": {}, "pairs": {}, "untested": {}, "said": {}}
    health, why = {}, ""
    try:
        health = shared(engine.store.root, cfg, engine.clock, age)
    except Exception as failed:  # the search only saves calls, so each PR then gets a read of its own: merge_clash.md
        why = f"merge clash: reading the open PRs: {failed}"
    found["said"]["merge_clash read"] = "workshop", "merge_clash", why
    for name, prs in repos.items():
        why = ""
        try:
            try_pairs(engine, cfg, prs, health, saved, found)
        except Exception as failed:  # the other repos are still tested
            why = f"merge clash: {failed}"
        found["said"][f"merge_clash repo {name}"] = name, "merge_clash", why
    return found


def settle(engine: Engine, found: dict[str, Any]) -> None:
    """Saves what this look read, less each result for a head that has moved. Where another look has saved since this one began, it saves nothing."""
    state = load(engine)
    if state != found["saved"]:
        return
    state["green"] = {url: head for url, head in state["green"].items() if url not in found["read"]} | found["green"]
    state["untested"] = {key: entry for key, entry in state["untested"].items() if key not in found["pairs"]} | found["untested"]
    state["pairs"] = {key: entry for key, entry in state["pairs"].items() if key not in found["untested"]} | found["pairs"]
    for name in SAVED:
        state[name] = {key: entry for key, entry in state[name].items() if all(found["heads"].get(url, head) == head for url, head in entry["heads"].items())}
    for at, (repo, key, why) in found["said"].items():
        log_change(engine, at, why, repo, key)
    keep(engine, {"repos": found["repos"]}, state)


def tick_ended(engine: Engine, cfg: dict[str, Any]) -> None:
    """After the merges this tick started, which can change which PR to merge first."""
    if (engine.store.root / STATE).exists():
        keep(engine, cfg, load(engine))


def keep(engine: Engine, cfg: dict[str, Any], state: dict[str, Any]) -> None:
    """Forgets each PR that is over, orders each pair and writes the file where that changed it."""
    runs = engine.store.all()
    still = builds(engine, cfg, runs)
    state["green"] = {url: head for url, head in state["green"].items() if url in still}
    for name in SAVED:
        state[name] = {key: entry for key, entry in state[name].items() if entry["heads"].keys() <= still.keys()}
    for entry in state["pairs"].values():
        if entry["files"] and not entry["apart"]:
            entry["first"] = first_of(engine, cfg, runs, entry)
    saved = read_state(engine.store, STATE)
    if state != saved and (saved or any(state.values())):
        engine.store.write(STATE, state)


def first_of(engine: Engine, cfg: dict[str, Any], runs: list[Run], entry: dict[str, Any]) -> str:
    """The PR to merge first: merge_clash.md, "Which PR to merge first"."""
    under_way = {layer for url, go in engine.store.read(MERGING).items() for layer in go.get("stack", [url])}
    under_way |= {url for url, tried in engine.store.read(TICK_MERGES).items() if tried.get("sent")}

    def rank(url: str) -> tuple[bool, bool, int, int]:
        ordered = url in entry["below"] or any(run.below or run.merge_after for run in runs if same_pr(run.pr, url))
        one = asks.Found("", "", "", holds=[asks.name(run) for run in runs if same_pr(run.pr, url) and not run.on_a_pr])
        asks.count_held(engine, cfg, [one], runs)
        return url not in under_way, ordered, -len(one.holds), int(url.rstrip("/").rsplit("/", 1)[-1])

    return min(entry["heads"], key=rank)


def finished(runs: list[Run], url: str) -> bool:
    return any(same_pr(run.pr, url) and delivered(runs, run.repo, url) and not run.merged_by for run in runs)


def current(engine: Engine, runs: list[Run] | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The clashes and the untested pairs that still stand, by the files alone. `runs` is for a caller that has read them."""
    state = load(engine)
    if not (state["pairs"] or state["untested"]):  # the board asks often, so no read of the runs for nothing
        return [], []
    runs = engine.store.all() if runs is None else runs
    gone = asks.gone_prs(engine.store, {url for name in SAVED for entry in state[name].values() for url in entry["heads"]})

    def stands(entry: dict[str, Any]) -> bool:
        return all(state["green"].get(url) == head and url not in gone and finished(runs, url) for url, head in entry["heads"].items())

    clashes = [{"prs": sorted(e["heads"]), "files": e["files"], "merge_first": e["first"]} for _, e in sorted(state["pairs"].items()) if e["files"] and not e["apart"] and stands(e)]
    return clashes, [{"prs": sorted(e["heads"]), "why": e["why"]} for _, e in sorted(state["untested"].items()) if stands(e)]


def spelled(files: list[str]) -> str:
    return ", ".join(name if name.isprintable() else repr(name) for name in files)


def said(clash: dict[str, Any]) -> str:
    a, b = clash["prs"]
    files = spelled(clash["files"])
    return f"{a} and {b} clash in {files}. Merge {clash['merge_first']} first."


def said_untested(pair: dict[str, Any]) -> str:
    a, b = pair["prs"]
    return f"{a} and {b} are untested: {pair['why']}"


def card_lines(engine: Engine, url: str, runs: list[Run]) -> list[str]:
    """A line for each clash and untested pair of the PR, for the card of `M`."""
    clashes, untested = current(engine, runs)
    lines = []
    for clash in (one for one in clashes if url in one["prs"]):
        [other] = set(clash["prs"]) - {url}
        more = f" and {left} more" if (left := len(clash["files"]) - NAMED) > 0 else ""
        lines.append(f"{CLASH}#{number_of(other)}: merge #{number_of(clash['merge_first'])} first. Files: {spelled(clash['files'][:NAMED])}{more}.")
    for pair in (one for one in untested if url in one["prs"]):
        [other] = set(pair["prs"]) - {url}
        lines.append(f"Untested with #{number_of(other)}: {pair['why']}")
    return lines


def mark(engine: Engine, found: list[asks.Found], runs: list[Run]) -> None:
    """Says each clash on each decision about one of its PRs: merge_clash.md, "A clash holds no merge"."""
    if not (clashes := current(engine, runs)[0]):
        return
    for one in found:
        one.clash = [said(clash) for clash in clashes if set(one.names) & set(clash["prs"])]


def left_by(engine: Engine, url: str) -> list[str]:
    """Each other PR that will need a conflict fix once this one merges."""
    runs = engine.store.all()
    others = {other for e in load(engine)["pairs"].values() if url in e["heads"] and e["files"] and not e["apart"] for other in e["heads"] if other != url}
    return sorted(other for other in others - asks.gone_prs(engine.store, others) if finished(runs, other))


def tell(engine: Engine, left: list[str]) -> None:
    """One notice for what a merge of the tick leaves to fix."""
    if urls := sorted(set(left) - set(read_state(engine.store, MERGED_PRS))):
        numbers = ", ".join(f"#{url.rstrip('/').rsplit('/', 1)[-1]}" for url in urls)
        engine.tools.notify(f"Workshop: {numbers} will need a conflict fix", f"The tick merged a PR that clashes with {', '.join(urls)}.")

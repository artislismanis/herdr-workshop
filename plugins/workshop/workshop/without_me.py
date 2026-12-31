"""Who a merge is for, and what each repo lets workshop merge without a person: features/without_me.md."""

import sys
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from . import acting, merge_reads
from .acting_guard import adds_label, label_guard  # noqa: F401  # tests import them from here
from .engine import STOPS, Engine, Stop, ci_state
from .engine_base import UPDATES, pr_key
from .launch import acts_of, prepare_source
from .pipeline import RISKS, SIZES
from .prs import review_base, review_needed
from .shell import Offline, ToolError, passes
from .store import Run


def by_person(command: str, via: str, environ: Mapping[str, str]) -> bool:
    """Whether a person ran this command: a key on the board, or a terminal that no Claude session runs in. Anything else, the tick included, counts as the Principal."""
    if command in ("tick", "advance"):
        return False
    return via == "board" or not environ.get("CLAUDECODE") and sys.stdin is not None and sys.stdin.isatty()


def allowed(cfg: Mapping[str, Any], name: str, act: str) -> list[str]:
    return cfg["repos"][name].get("without_me", {}).get(act, [])


def rating(engine: Engine, cfg: dict[str, Any], name: str, work_items: dict[str, list[str]], began: str = "") -> tuple[str, str]:
    """The highest size and risk of these work items, given the labels of each, chosen at prepare or in the cell a run started with. Each is empty where a work item has none from a label or prepare."""
    source = prepare_source(cfg, name)
    start = set(began.split("-"))
    found = {"size": start & set(SIZES), "risk": start & set(RISKS)}
    for key, labels in work_items.items():
        ours = source.held(labels)
        for kind, prepared in (("size", engine.store.sized(name, key)), ("risk", engine.store.rated(name, key))):
            its = {*ours[kind], prepared} - {""}
            found[kind] = found[kind] | its if its and found[kind] is not None else None
    if not work_items:
        return "", ""
    return max(found["size"] or [""], key=("", *SIZES).index), max(found["risk"] or [""], key=("", *RISKS).index)


def cell_now(engine: Engine, cfg: dict[str, Any], name: str, work_items: dict[str, list[str]], began: str = "") -> str:
    """The cell of the work items a PR is for, or nothing where one of them has no size or no risk."""
    size, risk = rating(engine, cfg, name, work_items, began)
    return f"{size}-{risk}" if size and risk else ""


def risk_now(engine: Engine, cfg: dict[str, Any], name: str, run: Run) -> str:
    """The highest risk of the run's work item, from its labels, prepare and the cell of the run."""
    return rating(engine, cfg, name, {run.key: prepare_source(cfg, name).work_item.labels(run.key)}, run.cell)[1]


def opened_by(runs: list[Run], url: str) -> list[Run]:
    """The runs that opened the PR."""
    return [run for run in runs if pr_key(run.pr) == pr_key(url) and not (run.on_a_pr or run.solo or run.independent)]


def pr_work_items(engine: Engine, cfg: dict[str, Any], name: str, url: str) -> tuple[str, dict[str, list[str]], str]:
    """The key of the run that opened the PR, the labels of its work items and the cell it began in. With no such run, no key, and the work items GitHub says the PR closes."""
    if run := next(iter(opened_by(engine.store.all(), url)), None):
        return run.key, {run.key: merge_reads.labels(engine, name, run.key, lambda: prepare_source(cfg, name).work_item.labels(run.key))}, run.cell
    return "", engine.tools.closes(url), ""


def pr_cell(engine: Engine, cfg: dict[str, Any], name: str, url: str) -> tuple[str, str]:
    """What the PR is for, in words, and its cell."""
    key, work_items, began = pr_work_items(engine, cfg, name, url)
    return key or f"{url} closes {' and '.join(work_items) or 'no work item'}, which", cell_now(engine, cfg, name, work_items, began)


def merged_together(engine: Engine, url: str) -> list[str]:
    """The open PRs a merge of this one lands, the foot of its stack first."""
    return [*(layer["html_url"] for layer in engine.tools.open_below(url)), url]


def cell_or_unread(engine: Engine, cfg: dict[str, Any], name: str, url: str) -> str:
    """The cell of a PR, nothing where it has none, or `unread` where its work items can't be told, as with a PR from someone with no part in the repo."""
    try:
        return pr_cell(engine, cfg, name, url)[1]
    except ToolError as failed:
        if passes(failed):
            raise
        return "unread"


def title_of(engine: Engine, url: str) -> str:
    slug, _, number = pr_key(url).partition("#")
    return engine.tools.numbered(slug, number).get("title", "")


def updated_from(engine: Engine, url: str, head: str, runs: list[Run] | None = None) -> Iterator[str]:
    """head, then each commit under it that only merges of the base lead up from, which workshop made before a push. Each needs its line in `updates.json`: features/early_update.md."""
    yield head
    noted = {merged: [before, tip] for run in (engine.store.all() if runs is None else runs) if pr_key(run.pr) == pr_key(url) for before, tip, merged in run.base_merges if merged}
    made = engine.store.read(UPDATES).get(url, []) if noted else []
    while (pair := noted.pop(head, None)) in made:
        head = pair[0]
        yield head


def same_code(engine: Engine, cfg: dict[str, Any], name: str, url: str, was: str, head: str) -> bool:
    """Whether head is the commit `was`, or that with only updates workshop made of its branch."""
    if head == was:
        return True
    for now, before, taken in updates_under(engine, url, head):
        if not engine.tools.took_base(Path(cfg["repos"][name]["path"]).expanduser(), url, before, taken, now, engine.tools.pr_state(url)["baseRefName"]):
            return False
        if before == was:
            return True
    return False


def updates_under(engine: Engine, url: str, head: str) -> Iterator[tuple[str, str, str]]:
    """The updates by workshop that led to head, newest first. Each is the new commit, the old one and that of the base. It compares no files."""
    made = {before for link, updates in engine.store.read(UPDATES).items() if pr_key(link) == pr_key(url) for before, _ in updates}
    while len(parents := engine.tools.parents(url, head)) == 2 and parents[0] in made:
        yield head, *parents
        made, head = made - {parents[0]}, parents[0]


def typed_go(engine: Engine, cfg: dict[str, Any], name: str, url: str, head: str = "") -> bool:
    """Whether the person's typed go covers this PR as it is now: features/typed_go.md."""
    go = engine.typed.get(pr_key(url))
    return bool(go) and (go.get("title"), go["cell"]) == (title_of(engine, url), cell_or_unread(engine, cfg, name, url)) and same_code(engine, cfg, name, url, go["head"], head or engine.tools.checks(url)[0])


def merge_check(engine: Engine, cfg: dict[str, Any], name: str, url: str, heads: Mapping[str, str] | None = None, keys: bool = True, log: bool = False) -> tuple[str, list[str]]:
    """Why this PR can't merge without a person, or nothing where the repo allows it, and the cell of each PR that would land with it.

    A typed go stands in for the list, `act` and the key files of its own PR alone, and gives no cell to a repo that lists none.
    heads has the commit that would merge of each PR read already. Without keys, key files are left for the caller to look at. log is as in key_files.held().
    """
    typed = [layer for layer in merged_together(engine, url) if typed_go(engine, cfg, name, layer, (heads or {}).get(layer, ""))] if engine.typed else []
    listed, acts = allowed(cfg, name, "merge"), "merge" in acts_of(cfg)
    if not (listed and acts) and (not typed or set(merged_together(engine, url)) - {*typed}):
        return "`[operator] act` leaves out merge" if listed else f"repos.{name}.without_me allows no merge", []
    cells = []
    reading = [run for run in engine.store.all() if run.repo == name and run.branch and run.opens_early and (run.stands != "finished" or run.over and run.current)]
    for layer in merged_together(engine, url):
        branch = engine.tools.head_branch(layer) if reading else ""  # not `run.pr`, which a restart clears. A failed read raises, so nothing merges
        if going := next((run.key for run in reading if run.branch == branch), ""):
            return f"{going} opened {layer} before its reviews and hasn't finished", []
        if layer in typed:
            cells.append(engine.typed[pr_key(layer)]["cell"] if acts else "")
            continue
        what, cell = pr_cell(engine, cfg, name, layer)
        if not cell:
            return f"{what} has no size or no risk", []
        if cell not in listed:
            return f"{what} is {cell}, which repos.{name}.without_me.merge leaves out", []
        cells.append(cell)
    from .features import key_files  # here, as features load this module

    layers = engine.tools.open_stack(url) or [url] if keys and len(typed) < len(cells) else []  # to the top, as a key file in any layer holds them all: features/key_files.md
    for layer in (one for one in layers if one not in typed):  # after every cell, so one that leaves the PR to a person costs no read
        if why := key_files.held(engine, cfg, name, layer, (heads or {}).get(layer) or engine.tools.checks(layer)[0], log):
            return f"{layer} holds its stack: {why}" if len(layers) > 1 else why, cells
    return "", cells


def merge_refusal(engine: Engine, cfg: dict[str, Any], name: str, url: str, keys: bool = True) -> str:
    return merge_check(engine, cfg, name, url, keys=keys)[0]


def not_ready(engine: Engine, url: str, admin: bool, drafts: bool = False) -> str:
    """What a merge with no person still waits for: a review that asks for changes, one the branch rules ask for unless `admin` skips it, and whatever would stop a layer below it. With drafts, one of those can be a draft, as the tick marks it ready."""
    states = {layer: engine.tools.pr_state(layer, fresh=True) for layer in merged_together(engine, url)}
    for layer, pr in states.items():
        if pr["reviewDecision"] == "CHANGES_REQUESTED" or engine.tools.blockers(layer):
            return f"{layer} has changes requested"
        if layer == url:
            continue
        if pr["isDraft"] and not drafts:
            return f"{layer} is a draft"
        if ci_state(engine.tools.checks(layer)[1]) == "failed":
            return f"{layer} has checks failed"
        if engine.tools.open_threads(layer):
            return f"{layer} has an open thread"
    if admin or not (missing := [layer for layer, pr in states.items() if pr["reviewDecision"] != "APPROVED"]):
        return ""
    if any(states[layer]["reviewDecision"] for layer in missing):
        return f"{missing[0]} isn't approved"
    stacked = len(states) > 1
    base = review_base(engine.tools, url, states[url]["baseRefName"], stacked)
    try:
        return f"{missing[0]} isn't approved" if review_needed(engine.tools, url, base, stacked) else ""
    except Offline:
        raise
    except STOPS as failed:
        return f"workshop can't read whether {base} asks for a review: {failed}"


def alone(engine: Engine, pending: dict[str, Any] | None) -> bool:
    """Whether no person's go covers this code: none gave one, or theirs was for the code before a conflict fix."""
    return not engine.person and not (pending and not pending.get("no_go") and not pending.get("fixed"))


def skips_review(engine: Engine, cfg: dict[str, Any], name: str, url: str, pending: dict[str, Any] | None, heads: Mapping[str, str] | None = None) -> bool:
    """Whether the merge uses the admin override. Raises where it needs a person and has none."""
    if not alone(engine, pending):
        return cfg["repos"][name].get("merge") == "admin"
    why, cells = merge_check(engine, cfg, name, url, heads, log=True)
    if why:
        raise ToolError(f"{url} waits for you: {why}. Press M on the board, or run workshop merge in your own terminal.")
    return set(cells) <= set(allowed(cfg, name, "admin"))


DUE, RUNNING = "its second AI review is due", "its second AI review is running"
NO_VERDICT = "no verdict came from its second AI review of this commit"
ASKS_CHANGES = "a second AI review of this commit asks for changes"
GAVE_NONE, NOT_ENDED = "its second AI review gave no verdict", "its second AI review hasn't ended"
SOMEONE_ELSE, NONE_PASSED = "someone else pushed to it, and no AI review passed on that commit", "no AI review passed on this commit"
UNREVIEWED = (SOMEONE_ELSE, NONE_PASSED, NO_VERDICT, GAVE_NONE)  # left to the person, as no AI review counts at the head


def reply_pushes(history: list[dict[str, Any]], name: str, url: str) -> list[str]:
    """The heads that reply runs on the PR pushed, oldest first."""
    key = f"reply-{url.rstrip('/').rsplit('/', 1)[-1]}"
    return [e["commit"] for e in history if e["type"] == "pushed" and (e["repo"], e["key"]) == (name, key) and "commit" in e]


def passed_by_hand(history: list[dict[str, Any]], runs: list[Run], step: str) -> list[Run]:
    """The runs of these where someone took this step as good enough, at its stop or with `send-to`."""
    passed = {(e["repo"], e["key"]) for e in history if e["type"] == "overridden" and e.get("step") == step}
    return [run for run in runs if (run.repo, run.key) in passed]


def review_hold(engine: Engine, name: str, url: str, cell: str, head: str, now: str, left: str, checked: bool = False) -> str:
    """Why the reviews hold a merge the tick starts: features/merge_by_tick.md. head is the commit reviewed, now the one an update left and left the one the run pushed."""
    history = [e for e in engine.store.history() if e["repo"] == name]
    runs = [r for r in engine.store.all() if r.repo == name and pr_key(r.pr) == pr_key(url)]
    read = {*updated_from(engine, url, head, runs)}  # a review of any of these read this code
    said = [e["verdict"] for e in history if e["type"] == "second_ai_verdict" and e.get("head") in {*read, now}]
    if said[-1:] == ["CHANGES_NEEDED"]:
        return ASKS_CHANGES
    by_hand = passed_by_hand(history, runs, "ai-review")
    whole = [r for r in runs if not (r.replying or r.fixing)]  # those two review only their own commits
    reviewed = said[-1:] == ["PASS"] or any(r.passed.get("ai-review", ["", ""])[1] in read for r in whole)
    if cell.endswith("-low") and head != left and not (checked or reviewed or by_hand) and head in reply_pushes(history, name, url):
        if not (owner := next((r for r in runs if r.review_head == head), None)):
            return DUE
        review = engine.store.load(name, owner.reviewed_by) if engine.store.exists(name, owner.reviewed_by) else None
        return RUNNING if review and review.stands == "working" else NO_VERDICT
    for run in runs:
        if run.wants_review and (run.reviewed_by or not checked):
            other = engine.store.load(name, run.reviewed_by) if run.reviewed_by and engine.store.exists(name, run.reviewed_by) else None
            if not run.reviewed_by or other and (not other.over or other.how == "dropped") and not any(e["type"] == "second_ai_verdict" and e["key"] == other.key for e in history):
                return GAVE_NONE if other and other.over else NOT_ENDED
    if by_hand:
        return "its ai-review was passed by hand"
    if not (reviewed or cell.endswith("-low") and head == left):
        return SOMEONE_ELSE if cell.endswith("-low") else NONE_PASSED
    if said[-1:] != ["PASS"] and engine.unread_fix(runs, history):
        return "an agent worked on a conflict, and no AI review has passed since"
    return ""


def off_list(engine: Engine, cfg: dict[str, Any], name: str, keys: list[str], given: tuple[str, ...] = (), it: str = "") -> str:
    """Why `without_me.queue` leaves out one of these work items, or nothing. Each is rated alone, as the list needn't hold the highest of their sizes and risks."""
    if not (cells := allowed(cfg, name, "queue")):
        return f"repos.{name}.without_me allows no queueing"
    source = prepare_source(cfg, name)
    for key in keys:
        which = "it" if key == it else key
        if not (cell := cell_now(engine, cfg, name, {key: [*source.work_item.labels(key), *given]})):
            return f"{which} has no size or no risk"
        if cell not in cells:
            return f"{which} is {cell}, which repos.{name}.without_me.queue leaves out"
    return ""


def queue_refusal(engine: Engine, cfg: dict[str, Any], name: str, key: str, size: str = "", risk: str = "", keys: tuple[str, ...] = ()) -> str:
    """Why the Principal can't queue this work item or start one that isn't queued, or nothing."""
    if engine.person:
        return ""
    source = prepare_source(cfg, name)
    given = tuple(label for label in (size and source._size_label(size), risk and source._risk_label(risk)) if label)
    if not (why := off_list(engine, cfg, name, list(keys or (key,)), given, key)):
        return ""
    if acting.in_principal_tab(engine.store.root):
        waiting = [f"{name}/{one}" for one in keys or (key,) if off_list(engine, cfg, name, [one], given)]
        return f"{key} waits for a click of the person: {why}. Open a question box now, with one question for each of these: {', '.join(waiting)}. The options are `Queue {waiting[0]}`, by its own name, and `Not now`. Workshop then gives the lines it needs."
    press = "Press Q on its card on the Backlog tab" if "designed" in source.stages(key) else "Press p on the Backlog tab"
    return f"{key} waits for you: {why}. {press}, or add the delivery label yourself."


def start_check(engine: Engine, cfg: dict[str, Any], name: str, key: str) -> None:
    """A start needs no queue, so the Principal may start what is in it, what already ran and what it may queue."""
    if engine.person or engine.store.exists(name, key) or key in prepare_source(cfg, name).queued():
        return
    if why := queue_refusal(engine, cfg, name, key):
        raise Stop(why)

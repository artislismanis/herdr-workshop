"""What waits on the person now, and what will before the morning: tonight.md."""

import json
import sys
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from ..boardview import PRINCIPAL, WITH_PRINCIPAL, Standing, name
from ..engine import STOPS, Engine, Stop
from ..engine_base import at_gate, delivers
from ..launch import being_prepared, pipeline_for, prepare_source
from ..merging import tick_merge_on, saved_tick_merges
from ..pipeline import RISKS, PipelineError
from ..profiles import RISK
from ..sources import for_key, needs_labels
from ..store import SNAPSHOT, Run, read_state
from ..without_me import allowed, cell_now
from . import asks, second_check


@dataclass(frozen=True)
class Ahead:
    ref: str
    steps: dict[str, bool]  # each step only the person can settle, and whether it only happens in some cases
    pr: str = ""
    risk: str = ""  # the highest given to its work item
    title: str = ""  # of its work item or PR
    link: str = ""  # the full link of that work item or PR

    def entry(self) -> dict[str, Any]:
        return {"ref": self.ref, "title": self.title, "link": self.link, "steps": list(self.steps), "may": [step for step, may in self.steps.items() if may], "pr": self.pr}

    def wants(self) -> str:
        return ", ".join(f"{step} (may)" if may else step for step, may in self.steps.items())

    def text(self, said: str = "") -> str:
        """`said` is the text printed already, so a link goes out once."""
        lines = [f"  {self.ref}: {self.wants()}", *([self.title] if self.title else [])]
        for link in (self.link, self.pr if "merge" in self.steps else ""):
            if asks.unsaid(link, "\n".join([said, *lines])):
                lines.append(link)
        return "\n     ".join(lines)


def passed_over(steps: list[dict[str, Any]], at: int, asked: int) -> bool:
    """Whether a result of a step from `at` on can skip the one at `asked`, or end the run before it."""
    ids = [step["id"] for step in steps]
    rules = [rule for step in steps[at:asked] for rule in step.get("then", {}).values()]
    return any(rule.get("goto") in ids[asked + 1 :] or rule.get("last") in ids[:asked] for rule in rules)


def over(run: Run, pr_ended: str) -> bool:
    """Whether nothing more comes of the PR of a run. A closed one is replaced where a `draft_pr` step is still ahead."""
    return pr_ended == "merged" or pr_ended == "closed" and not any(step["kind"] == "draft_pr" for step in run.pipeline["steps"][run.step : run.until or None])


def steps_ahead(run: Run, tick_merges: bool, pr_ended: str = "") -> dict[str, bool]:
    """Each step still to come that only the person can settle, and whether it only happens in some cases. One it waits at already is a decision, so it's left out. `pr_ended` is how its PR ended, `merged` or `closed`."""
    if pr_ended == "merged" and run.on_a_pr:
        return {}
    steps = run.pipeline["steps"][: run.until or None]
    start = run.step + (run.stands in ("stop", "wait") or run.your_turn)
    found = {step["id"]: bool(step.get("proposals")) or passed_over(steps, run.step, at) for at, step in enumerate(steps) if at >= start and (step["kind"] == "gate" or step.get("interactive"))}
    if run.fixing and not at_gate(run):
        found["push"] = True  # a draft is pushed with no yes
    elif over(run, pr_ended):
        return found  # the tick ends a finished run on it: tonight.md
    elif run.reviewing and not run.independent:
        found["post-review"] = False
    elif run.replying:
        found["post-replies"] = False
    elif delivers(run) and not (tick_merges or run.merged_by or run.deployed) and (run.pr or any(step["kind"] == "draft_pr" for step in steps)):
        found["merge"] = False
    return found


def in_queue(engine: Engine, cfg: dict[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
    """Each repo and work item in the queue with no run yet, as the last look at the backlog saved them."""
    for repo, held in read_state(engine.store, SNAPSHOT).get("repos", {}).items():
        for item in held["items"] if repo in cfg["repos"] else []:
            if item["column"] == "queued" and not engine.store.exists(repo, item["key"]) and not being_prepared(engine, repo, item["key"]):
                yield repo, item


def complain(ref: str, why: object) -> None:
    print(f"workshop: {ref}: can't tell what will wait, as it can't start: {why}", file=sys.stderr)


def queued(engine: Engine, cfg: dict[str, Any], cant: Callable[[str, object], None] = complain) -> Iterator[Ahead]:
    """Each work item in the queue with no run yet, from the labels the last look at the backlog saved. `cant` hears of one that can't start."""
    for repo, item in in_queue(engine, cfg):
        key = item["key"]
        size, risk = item.get("size", ""), item.get("risk", "")
        settings = for_key(cfg["repos"][repo], key)
        if needs_labels(settings, key) and not (size and risk):
            continue  # it can't start
        try:
            rated = engine.store.rated(repo, key) or risk or RISK
            cell, _, pipeline, _ = pipeline_for(cfg, repo, key, engine.store.sized(repo, key) or size, rated, analysing=item.get("analysis", False))
            merges = tick_merge_on(cfg) and cell_now(engine, cfg, repo, {key: prepare_source(cfg, repo).rating(size, risk)}, cell) in allowed(cfg, repo, "merge")
        except (Stop, PipelineError, *STOPS) as failed:
            cant(f"{repo}/{key}", failed)
            continue
        run = Run(repo, key, str(Path(settings["path"]).expanduser()), settings.get("base", "main"), pipeline, cell=cell)  # never saved
        yield Ahead(f"{repo}/{key}", steps_ahead(run, merges), risk=rated)


def highest_risk(engine: Engine, run: Run, profiled: str) -> str:
    """The highest risk workshop has given the run's work item, or nothing. `profiled` is the one its start logged."""
    return max((risk for risk in (*second_check.ratings(engine, run), profiled) if risk in RISKS), key=RISKS.index, default="")


def coming(engine: Engine, cfg: dict[str, Any], cant: Callable[[str, object], None] = complain, built: bool = False) -> list[Ahead]:
    """The steps ahead of each live run and queued work item. With `built`, also the merge of a PR whose run has ended, and no merge that has your go."""
    tick_merges = saved_tick_merges(engine.store, cfg)
    settled = Standing.settled_in(engine.store, time.time())
    runs = engine.store.all()
    ended = asks.ended_prs(engine.store) | {run.pr: "merged" for run in runs if run.pr and run.merged_by}
    live = [run for run in runs if (run.stands != "finished" or built and run.pr and delivers(run) and not tick_merges.entry(run.pr)) and not run.over and (run.repo, run.key) not in settled]
    found = []
    profiled = {f"{event['repo']}/{event['key']}": event.get("risk", "") for event in engine.store.history() if event["type"] == "profiled"}
    for run in live:
        given = built and run.pr and tick_merges.entry(run.pr)
        steps = steps_ahead(run, bool(given) or tick_merges.allows(run) and not run.merge_after, ended.get(run.pr, ""))
        replaced = run.pr in ended and "merge" in steps  # the PR to merge isn't open yet: tonight.md
        found.append(Ahead(name(run), steps, "" if replaced else run.pr, highest_risk(engine, run, profiled.get(name(run), ""))))
    return [one for one in [*found, *queued(engine, cfg, cant)] if one.steps]


def full_text(one: asks.Found, said: str = "") -> str:
    """A decision as `needs-you` words it, then what it leaves out: its work item, and the full link of each PR."""
    text = asks.text_of(one, said)
    return "\n".join([text, *(f"     {ref}" for ref in dict.fromkeys([one.ref, *one.names]) if ref and ref not in text.split() and not (asks.LINK.fullmatch(ref) and not asks.unsaid(ref, said)))])


def show(engine: Engine, cfg: dict[str, Any], as_json: bool) -> None:
    decisions = asks.listing(engine, cfg)
    look = asks.linker(engine, engine.store.all())
    ahead = [replace(one, title=asks.cut(title), link=link) for one in coming(engine, cfg) for title, link in [look(one.ref)]]
    if as_json:
        print(json.dumps({"decisions": [one.entry() | {"prs": one.names} for one in decisions], "ahead": [one.entry() for one in ahead]}, indent=2))
        return
    said = ""
    for title, theirs in (("Waits on you now:", False), (f"{WITH_PRINCIPAL}:", True)):
        if listed := [one for one in decisions if (one.owner == PRINCIPAL) == theirs]:
            print(title)
            for one in listed:
                print(text := full_text(one, said))
                said += f"\n{text}"
    if ahead:
        print("Will wait on you:")
        for one in ahead:
            print(text := one.text(said))
            said += f"\n{text}"
    if not (decisions or ahead):
        print("Nothing waits on you tonight that workshop can see.")

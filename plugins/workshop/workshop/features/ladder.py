"""The effort ladder: a build that comes back thinks harder, then moves to a larger model: ladder.md."""

from typing import Any

from ..cost import RATES, by_step, total
from ..events import ID, NAME, NUMBER, Event, Field, came_back
from ..pipeline import EFFORT, EFFORTS
from ..profiles import MODELS, model_rank
from ..reason_codes import caps
from ..store import Run
from . import trial
from .second_check import SENDER as SECOND_CHECK

BUILDS = ("build", "fix-ci")  # the steps that climb
PASSED = ("PASS", "SKIPPED", "UNVERIFIED", "APPROVED", "ANSWERED")  # what a step that sent work back says once it's content


def back(run: Run, at: int, by: str) -> None:
    """Work went back to step number `at`, so each build from there on is due a rung."""
    later = [step["id"] for step in run.pipeline["steps"][at:]]
    for name, entry in run.rungs.items():
        if name in later:
            entry["due"] = by


def retried(run: Run) -> None:
    entry = run.rungs.get(run.current["id"]) if run.current else None
    if entry and entry.get("given") and not entry.get("due"):  # a start that failed was no attempt
        entry["due"] = "retry"


def above(ladder: list[str], model: str, effort: str) -> tuple[int, str] | None:
    """The first entry of the ladder above what a step runs on, and its number from 1. A model workshop can't rank climbs efforts alone."""
    size = model_rank(model)
    for number, word in enumerate(ladder, 1):
        higher = EFFORTS.index(word) > EFFORTS.index(effort) if word in EFFORTS else size is not None and model_rank(word) > size
        if higher:
            return number, word
    return None


def _next(run: Run, step: dict[str, Any]) -> tuple[str, str, tuple[int, str] | None]:
    """The model and effort a build is on, and the rung it would take now. One whose trial names no effort takes none, nor does one about to draw its arm: trial.md."""
    entry, drawn = run.rungs.get(step["id"], {}), run.arms.get(step["id"])
    start = step | drawn if drawn and drawn["arm"] == "trial" else step
    model, effort = entry.get("model") or start.get("model", ""), entry.get("effort") or start.get("effort", EFFORT)
    stays = trial.draws(run, step) if drawn is None else "effort" not in drawn
    return model, effort, None if stays else above(run.ladder, model, effort)


def forget(run: Run, step: dict[str, Any]) -> None:
    """Puts a build back on the model and effort it starts from. What its rounds cost stays."""
    for key in ("model", "effort", "event", "due"):
        run.rungs.get(step["id"], {}).pop(key, None)


def _costed(entry: dict[str, Any], of_step: float) -> dict[str, float]:
    """The dearest round of a step so far, and the spend that says so."""
    return {"dearest": max(entry.get("dearest", 0.0), of_step - entry.get("counted", 0.0)), "counted": of_step}


def _fitting(engine: Any, run: Run, step: dict[str, Any]) -> tuple[str, str, tuple[int, str] | None]:
    """As `_next`, with no rung where the spend and a guess at the round don't fit: ladder.md, The budget."""
    model, effort, rung = _next(run, step)
    if rung is None or run.spend_stopped or not (limit := engine.budget_for(run)):
        return model, effort, rung
    events, word = engine.store.events(run), rung[1]
    cost = _costed(run.rungs.get(step["id"], {}), by_step(events).get(step["id"], 0.0))["dearest"] * (1 if word in EFFORTS else _price(word) / _price(model))
    spent, cap = total(events), limit * (2 if engine.budget_stops(run) else 1)
    return model, effort, rung if (spent + cost <= cap if cost else spent < cap) else None


def climbs(engine: Any, run: Run, step: dict[str, Any], retry: bool = False) -> bool:
    """Whether the next prompt of this step takes a rung, which needs a new agent. With `retry`, whether it would after one."""
    entry = run.rungs.get(step["id"], {})
    return bool(entry.get("due") or retry and entry.get("given")) and _fitting(engine, run, step)[2] is not None


def climb(engine: Any, run: Run, step: dict[str, Any]) -> None:
    """Takes the next rung where a build is due one that fits, as it is about to be prompted."""
    entry = run.rungs.get(step["id"], {})
    if not (by := entry.get("due")):
        return
    model, effort, rung = _fitting(engine, run, step)
    entry |= _costed(entry, by_step(engine.store.events(run)).get(step["id"], 0.0))
    if rung:
        number, word = rung
        key = "effort" if word in EFFORTS else "model"
        entry[key] = word
        entry["event"] = {"rung": number, "model": model, "effort": effort, key: word, "by": by}  # logged once the agent has its prompt
        entry["stale"] = not step.get("fresh")
    entry["due"], entry["given"] = "", False


def _price(model: str) -> float:
    """The output price of a model. An alias takes the newest of its family, which RATES lists first."""
    family = f"claude-{MODELS[model_rank(model)]}-"
    return (RATES.get(model.split("[")[0]) or next(rates for name, rates in RATES.items() if name.startswith(family)))[-1]


def prompted(engine: Any, run: Run, step: dict[str, Any]) -> None:
    if not run.ladder or step["id"] not in BUILDS:
        return
    entry = run.rungs.setdefault(step["id"], {})
    entry["given"], entry["stale"] = True, False
    if up := entry.pop("event", None):
        engine.store.event(run, "stepped_up", step=step["id"], rung=up["rung"], model=up["model"], effort=up["effort"], by=up["by"])


def _settles(up: dict[str, Any], e: dict[str, Any], capped: str | None) -> bool | None:
    """Whether this later event of the run says the step up fixed the problem, says it didn't, or neither."""
    by, kind = up["by"], e["type"]
    if kind in ("claimed", "dropped"):
        return False
    if by in ("retry", up["step"]):  # the build's own trouble, so ending its round fixes it
        if kind == "step" and e["step"] == up["step"] and e["state"] == "done":
            return True
        return False if kind in ("stepped_up", "overridden") and e["step"] == up["step"] else None
    if by == SECOND_CHECK and kind in ("finished", "second_ai_verdict"):  # it judges after the run finishes
        return e["verdict"] == "PASS" if kind == "second_ai_verdict" else None
    if kind == "finished" or kind == "step" and e["step"] == by and e["state"] == "done" and e.get("verdict", "PASS") in PASSED:
        return True
    if (back := came_back(e)) and back["by"] == by or kind == "overridden" and e["step"] == by:
        return False
    return False if capped == by else None


def figures(events: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    """By rung number, how often it was taken, how often that fixed the problem and how many are still open."""
    runs: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for e in events:
        runs.setdefault((e["repo"], e.get("delivery") or e["key"]), []).append(e)  # a second check logs under its own key
    found: dict[int, dict[str, int]] = {}
    for mine in runs.values():
        capped = caps(mine)
        for at, up in enumerate(mine):
            if up["type"] != "stepped_up":
                continue
            row = found.setdefault(up["rung"], {"taken": 0, "fixed": 0, "open": 0})
            fixed = next((said for n, e in enumerate(mine[at + 1 :], at + 1) if (said := _settles(up, e, capped.get(n))) is not None), None)
            row["taken"] += 1
            row["fixed"] += fixed is True
            row["open"] += fixed is None
    return {str(rung): row for rung, row in sorted(found.items())}


def stats_figures(events: list[dict[str, Any]]) -> dict[str, Any]:
    return {"ladder_rungs": figures(events)}


def stats_lines(events: list[dict[str, Any]]) -> list[str]:
    found = [f"  rung {rung}: taken {n['taken']}, fixed {n['fixed']}, open {n['open']}" for rung, n in figures(events).items()]
    return ["Effort ladder, by rung:", *found] if found else []


EVENTS = {
    "stepped_up": Event(
        "2026-12-24",
        "A new attempt of a build took a rung of the effort ladder, and its agent got the prompt.",
        {
            "step": Field("the build step's id", mark=ID),
            "rung": Field("the rung's place in the ladder, from 1", mark=NUMBER),
            "model": Field("the model it runs on", mark=NAME),
            "effort": Field("the effort it runs at", mark=NAME),
            "by": Field("the step that sent the work back, `retry`, `your-review` or `note`", mark=NAME),
        },
    )
}

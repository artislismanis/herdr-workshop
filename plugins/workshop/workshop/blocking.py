"""The "blocked by" links of the queue: the order they give and what each work item waits for. features/queue_order.md"""

import contextlib
import functools
import re
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from .pipeline import config, config_path, state_root
from .store import SNAPSHOT, Run, Store, read_state

BLOCKED = re.compile(r"blocked by (.+)\.")  # how a source's guard words the hold


def has_merged(run: Run) -> bool:
    """Whether the run of a blocker merged its PR, so it holds nothing back. A dropped run never counts as merged."""
    return run.how != "dropped" and bool(run.merged_by or run.how == "merged")


def blocker_run(repos: dict[str, Any], run_of: Callable[[str, str], Run | None], repo: str, key: str) -> Run | None:
    """The run of what blocks a work item of `repo`, which can be in another repo of the config. Of several, an unmerged one yet to end comes first, then a merged one. A run that ended with no merge holds nothing if another run merged. A bare number is never a Jira key."""
    from .backlog import github_repo  # here, as both load sources.py, which reads this file
    from .sources import _prefix

    slug, _, bare = key.rpartition(":")[2].rpartition("#")
    found = [run_of(repo, key)]
    for name, table in repos.items():
        for entry in table.get("sources", [table]):
            if entry.get("provider", entry.get("source")) != ("github" if slug else "jira") or not slug and bare.isdigit():
                continue
            run = run_of(name, f"{_prefix(entry)}:{bare}" if "sources" in table else bare)
            if run and (not slug or github_repo(Path(table["path"]).expanduser()).lower() == slug.lower()):
                found.append(run)
    return min(filter(None, found), key=lambda run: 1 if has_merged(run) else 2 if run.over else 0, default=None)


def merged(repo: str, key: str) -> bool:
    """Whether a blocker has merged. The repos are read from the config here, so no caller of `make_source` can miss them."""
    store = Store(state_root(), make=False)
    repos = config().get("repos", {}) if config_path().is_file() else {}
    run = blocker_run(repos, lambda name, one: store.load(name, one) if store.exists(name, one) else None, repo, key)
    return run is not None and has_merged(run)


def number(key: str) -> str:
    """A key as people write it, without the prefix a repo with several sources gives it."""
    bare = key.rpartition(":")[2]
    return f"#{bare}" if bare.isdigit() else bare


def blocked_by(keys: Iterable[str]) -> str:
    return f"blocked by {', '.join(map(number, keys))}."


class Queue:
    """The links of the last look at the backlog, read beside the run files, so it costs no call. A work item is `<repo>/<key>`."""

    def __init__(self, snapshot: dict[str, Any], run_of: Callable[[str, str], Run | None] = lambda repo, key: None, stacks: Callable[[str, str, str], bool] = lambda repo, key, reason: False, repos: Iterable[str] = (), blocker: Callable[[str, str], Run | None] | None = None) -> None:
        self.saved: dict[str, Any] = snapshot.get("repos", {})
        self.run_of, self.stacks = run_of, stacks
        self.blocker = functools.cache(blocker or run_of)  # it can ask git, and a draw of the board asks for one many times
        self.repos = list(repos) or list(self.saved)
        self.waiters: dict[str, dict[str, list[str]]] = {}
        self.reached: dict[tuple[str, str], set[str]] = {}

    def _merged(self, repo: str, key: str) -> bool:
        run = self.blocker(repo, key)
        return run is not None and has_merged(run)

    def _links(self, repo: str) -> dict[str, list[dict[str, str]]]:
        return self.saved.get(repo, {}).get("links", {})

    def _open(self, repo: str, key: str) -> list[str]:
        """The blockers it had at the last look that haven't merged."""
        return [link["key"] for link in self._links(repo).get(key, []) if not self._merged(repo, link["key"])]

    def _after(self, repo: str, key: str) -> set[str]:
        """Every unmerged work item that waits on this one, through the whole chain. It holds `key` itself where the links make a ring."""
        if repo not in self.waiters:
            waiting = self.waiters[repo] = {}
            for waiter in self._links(repo):
                for blocker in [] if self._merged(repo, waiter) else self._open(repo, waiter):
                    waiting.setdefault(blocker, []).append(waiter)
        if (repo, key) not in self.reached:
            seen: set[str] = set()
            left = [key]
            while left:
                new = [one for one in self.waiters[repo].get(left.pop(), []) if one not in seen]
                seen.update(new)
                left += new
            self.reached[repo, key] = seen
        return self.reached[repo, key]

    def _free(self, repo: str, key: str) -> bool:
        left = self._open(repo, key)
        return not left or self.stacks(repo, key, blocked_by(left))

    def order(self, work_items: list[str]) -> list[str]:
        """The order they start in. `work_items` come in the order of the queue of each repo, which settles a tie."""
        ahead = {f"{repo}/{item['key']}" for repo, held in self.saved.items() for item in held.get("items", []) if item.get("priority")}

        def rank(work_item: str) -> tuple[bool, bool, int, int]:
            repo, _, key = work_item.partition("/")
            return not self._free(repo, key), work_item not in ahead, -len(self._after(repo, key) - {key}), self.repos.index(repo) if repo in self.repos else len(self.repos)

        return sorted(work_items, key=rank)

    def _title(self, repo: str, key: str) -> str:
        """On one line and with no control in it, as it is text from outside."""
        from .boardview import clean, title_in  # here, as boardview.py imports this file

        listed = [*self.saved.get(repo, {}).get("items", []), *(link for links in self._links(repo).values() for link in links)]
        found = next((one["title"] for one in listed if one["key"] == key and one.get("title")), "")
        if not found and (run := self.blocker(repo, key)):
            with contextlib.suppress(FileNotFoundError):  # not written yet, so the number says it alone
                found = title_in(Path(run.folder) / "work-item.md", run.key)
        return " ".join(clean(found).split())

    def _step(self, repo: str, key: str) -> str:
        if not (run := self.blocker(repo, key)):
            return "has not started"
        return f"at {run.current['id']}" if run.current and not run.over else run.label

    def wait(self, work_item: str, skip: str = "") -> str:
        """What it waits for and the step each blocker is at, or nothing. `skip` is why the last tick didn't start it, which may name a link added since the last look."""
        repo, _, key = work_item.partition("/")
        found = BLOCKED.fullmatch(skip)
        if not found and self._free(repo, key):
            return ""
        prefix, colon, _ = key.rpartition(":")
        named = [one.removeprefix("#") for one in found[1].split(", ")] if found else []
        named = [one if "/" in one else f"{prefix}{colon}{one}" for one in named]
        left = list(dict.fromkeys([*self._open(repo, key), *(one for one in named if not self._merged(repo, one))]))
        if not left:
            return ""
        each = "; ".join(" ".join(filter(None, (number(one), self._title(repo, one), f"({self._step(repo, one)})"))) for one in left)
        ring = sorted((one for one in self._after(repo, key) if key in self._after(repo, one)), key=lambda one: (len(one), one)) if key in self._after(repo, key) else []
        if len(ring) < 2:
            return f"waits for {each}"
        return f"{', '.join(map(number, ring[:-1]))} and {number(ring[-1])} block each other. Waits for {each}"

    def told(self, work_item: str, skip: str = "") -> tuple[str, str]:
        """What it waits for now, and the reason it didn't start that still says more. A "blocked by" reason gives way to the wait."""
        if work_item.partition("/")[0] not in self.saved:  # no look at its backlog, so there is nothing to add
            return "", skip
        return self.wait(work_item, skip), "" if BLOCKED.fullmatch(skip) else skip

    def reasons(self, skipped: dict[str, str]) -> dict[str, str]:
        """Why each work item hasn't started. A queued one that waits is in it even where no tick has said so."""
        queued = [f"{repo}/{item['key']}" for repo, held in self.saved.items() for item in held.get("items", []) if item.get("column") == "queued" and not self.run_of(repo, item["key"])]
        found = {work_item: " ".join(filter(None, self.told(work_item, skipped.get(work_item, "")))) for work_item in dict.fromkeys([*skipped, *queued])}
        return {work_item: why for work_item, why in found.items() if why}


def queue_of(engine: Any, cfg: dict[str, Any], snapshot: dict[str, Any] | None = None, runs: list[Run] | None = None) -> Queue:
    """The one place the tick, the board, `workshop page`, `workshop status` and `workshop up-next` get the order from."""
    from .launch import stack_on  # here, as launch.py loads sources.py, which reads this file

    known = {(run.repo, run.key): run for run in (engine.store.all() if runs is None else runs)}

    repos = cfg.get("repos", {})

    def stacks(repo: str, key: str, reason: str) -> bool:
        return bool(stack_on(engine, repos.get(repo, {}), repo, reason, key))

    def run_of(repo: str, key: str) -> Run | None:
        return known.get((repo, key))

    return Queue(read_state(engine.store, SNAPSHOT) if snapshot is None else snapshot, run_of, stacks, repos.keys(), lambda repo, key: blocker_run(repos, run_of, repo, key))

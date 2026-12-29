"""Comments and moves on work items, kept in a file until the source has them."""

import uuid
from collections.abc import Callable
from typing import Any

from . import engine_base
from .engine_base import GIVE_UP, PENDING, RETRY_MOST, STOPS
from .shell import Limited
from .sources import Source
from .store import Run, Store, Unreadable


class Writes:
    store: Store
    source_for: Callable[[Run], Source]
    clock: Callable[[], float]
    save: Callable[[Run], None]
    _notify: Callable[[Run, str, str], None]

    def _send(self, run: Run, kind: str, payload: str, on_pr: bool = False) -> None:
        """Written down before it's sent. With `on_pr` it goes on the PR of a reply run: features/late_findings.md. The work item's earlier writes go first, and one that fails holds this one back."""
        # The same move asked again, by a caller that never saved the run, keeps its count, so it still gives up.
        if kind == "move" and any((e["repo"], e["key"], e.get("move")) == (run.repo, run.key, payload) for e in self._pending()):
            return
        ident = uuid.uuid4().hex[:8]
        entry: dict[str, Any] = {"id": ident, "repo": run.repo, "key": run.key, "kind": kind, "first_at": self.clock(), "tries": 0, "next_at": 0, "reason": "", "gave_up": False, "told": False}
        if kind == "comment":
            entry["text"] = f"{payload}\n\n<!-- workshop:{ident} -->"
            entry["said"] = engine_base.SAID
            if on_pr:
                entry["round"] = run.begun  # still a `comment`, which an older workshop drops in peace
        else:
            entry["move"] = payload
        # A newer move replaces a pending one, which would otherwise take the work item backwards.
        kept = [e for e in self._pending() if not (kind == "move" == e["kind"] and (e["repo"], e["key"]) == (run.repo, run.key))]
        self._keep_pending([*kept, entry])
        for found in [e for e in kept if (e["repo"], e["key"]) == (run.repo, run.key)] + [entry]:
            if not self._write(run, found, fresh=found is entry):
                break

    def retry_writes(self) -> None:
        """Once a tick: what's due, oldest first. A work item stops at its first write that isn't due or fails, and one given up on is passed over."""
        stopped = set()
        for entry in self._pending():
            work_item = entry["repo"], entry["key"]
            if work_item in stopped or entry["gave_up"]:
                continue
            if entry["next_at"] > self.clock():
                stopped.add(work_item)
                continue
            if not self.store.exists(*work_item):
                self._settled(entry)
                self.store.note(entry["repo"], entry["key"], "write_dropped", write=entry["kind"])
                continue
            try:
                run = self.store.load(*work_item)
            except Unreadable:  # the tick says which file, and the write waits for it
                stopped.add(work_item)
                continue
            except STOPS as failed:
                self.store.note(entry["repo"], entry["key"], "check_failed", reason=str(failed))
                stopped.add(work_item)
                continue
            if not self._write(run, entry):
                stopped.add(work_item)

    def _write(self, run: Run, entry: dict[str, Any], fresh: bool = False) -> bool:
        try:
            source = self.source_for(run)
            # Only a new write can't have gone through already: one that timed out may have.
            if fresh or not self._sent_already(source, entry):
                if entry["kind"] == "comment":
                    text = entry["text"]
                    for old, new in zip(entry.get("said", ()), engine_base.SAID):  # a retry can run in a later process, with other marks
                        text = text.replace(old, new)
                    if "round" in entry:
                        source.reply(run.key, None, text)
                    else:
                        source.report(run.key, text)
                else:
                    source.move(run.key, entry["move"])
        except Limited:  # no try is counted, or a long wait would give the write up
            return False
        except STOPS as failed:
            self._missed(run, entry, str(failed))
            return False
        self._told(run, entry, "up")  # first, as a kill between the two leads to a look for the mark
        self._settled(entry)
        if entry["tries"]:
            self.store.event(run, "write_retried", write=entry["kind"], tries=entry["tries"])
        return True

    def _sent_already(self, source: Source, entry: dict[str, Any]) -> bool:
        if "round" in entry:
            return source.posted(entry["key"], entry["id"])
        if entry["kind"] == "comment":
            # Five minutes of slack for the source's clock. Only your own comments count, as anyone can quote one.
            return any(c.mine and entry["id"] in c.text for c in source.comments(entry["key"], entry["first_at"] - 300))
        at = getattr(source, "at", None)
        return bool(at and at(entry["key"], entry["move"]))

    def _missed(self, run: Run, entry: dict[str, Any], reason: str) -> None:
        tries = entry["tries"] + 1
        entry.update(tries=tries, reason=reason, next_at=self.clock() + min(60 * 2 ** (tries - 1), RETRY_MOST))
        if entry["kind"] == "comment":
            self.store.event(run, "report_failed", reason=reason)
        else:
            self.store.event(run, "move_failed", move=entry["move"], reason=reason)
        tell = tries >= GIVE_UP and not entry["told"]
        if tell:
            entry.update(gave_up=True, told=True)
        self._keep_pending([entry if e["id"] == entry["id"] else e for e in self._pending()])
        if tell:
            self.store.event(run, "write_gave_up", write=entry["kind"], tries=tries, reason=reason)
            what = "a comment" if entry["kind"] == "comment" else f"the move to {entry['move']}"
            if "round" in entry:
                self._told(run, entry, "gave up")
                self._notify(run, "couldn't comment on the PR", f"Gave up on the comment about late findings on {run.pr} after {tries} tries: {reason}")
                return
            self._notify(run, "couldn't update the work item", f"Gave up on {what} after {tries} tries: {reason}")

    def _told(self, run: Run, entry: dict[str, Any], how: str) -> None:
        """Saves how the comment on late findings went, unless the run has started again since."""
        if entry.get("round") == run.begun:
            run.findings_told = how
            self.save(run)

    def record_again(self, run: Run) -> None:
        """Your go also gives a comment on the PR that was given up on its tries back."""
        if run.findings_told == "gave up":
            self._keep_pending([e | {"gave_up": False, "told": False, "tries": 0, "next_at": 0} if e.get("round") == run.begun and (e["repo"], e["key"]) == (run.repo, run.key) else e for e in self._pending()])
            run.findings_told = "owed"

    def _settled(self, entry: dict[str, Any]) -> None:
        self._keep_pending([e for e in self._pending() if e["id"] != entry["id"]])

    def _pending(self) -> list[dict[str, Any]]:
        return self.store.read(PENDING).get("writes", [])

    def _keep_pending(self, entries: list[dict[str, Any]]) -> None:
        self.store.write(PENDING, {"writes": entries})

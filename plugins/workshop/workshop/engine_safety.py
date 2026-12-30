"""What keeps a run in bounds: hooks nobody vouches for, local settings put back, secrets in commits, the run's budget, and a work item that keeps failing."""

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .cost import breakdown, total
from .engine_base import BUDGET_NOTICE, COMMITTED_SECRET, RULED, Stop, SETTINGS, STOPS, _same_json, hooks_of
from .quarantine import label_for, latest, outcomes, standing, streak
from .reason_codes import word_of
from .scanners import Missing
from .shell import write_private
from .sources import owner
from .store import Run
from .tools import SHARED_SETTINGS, SKIP_EXCLUDES, Shadowed, protected_edits, tracking_ref


class Safety:
    """The part of the engine that guards a run."""

    def budget(self, run: Run, events: list[dict[str, Any]] | None = None) -> tuple[float, float] | None:
        """What the run has spent and its budget, if it has one. The board passes the events it holds, as reading the log again on each redraw is slow."""
        limit = self.budget_for(run)
        return (total(self.store.events(run) if events is None else events), limit) if limit else None

    def _over_budget(self, run: Run, step: dict[str, Any], verdict: str | None) -> str:
        """The one look at the spend, as the turn of an agent ends: docs/reference/cost-and-trust.md, Cost. It comes before a verdict is acted on, so every answer still has a step to apply to. A turn that ended badly has no `verdict`. Marks a run at the line and gives the words of its stop, or nothing."""
        if step.get("carried_on") or not (limit := self.budget_for(run)):
            return ""
        events = self.store.events(run)
        spent = total(events)
        share = spent / limit
        rule = step.get("then", {}).get(verdict, {})
        # As in _follow, `last` moves the end of the route.
        end = run.index_of(rule["last"]) + 1 if "last" in rule else run.until or len(run.pipeline["steps"])
        # In a talk you're there and have just agreed, and after the last step there's nothing left to stop.
        goes_on = verdict is None or "goto" in rule or bool(rule) and "last" not in rule or run.step + 1 < end
        if share >= 2 and not run.spend_stopped and not step.get("interactive") and goes_on and self.budget_stops(run):
            run.over_budget = run.spend_stopped = True
            run.budget_told = run.budget_spent_told = True  # nor does a notice follow your go
            first = run.step if verdict is None else run.index_of(rule["goto"]) if "goto" in rule else run.step + 1
            left = ", ".join(one["id"] for one in run.pipeline["steps"][first:end]) or "none"
            return f"It has spent ${spent:.2f}, at least twice its first budget of ${limit:.2f}. Spend by step: {breakdown(events)}. Steps left: {left}."
        if share >= 1 and not run.budget_spent_told:
            run.budget_told = run.budget_spent_told = True  # a jump past both marks gets the one notice
            self._tell_spend(run, "past its budget", events, limit)
        if share >= BUDGET_NOTICE and not run.budget_told:
            run.budget_told = True
            self._tell_spend(run, "past 80% of its budget", events, limit)
        return ""

    def _tell_spend(self, run: Run, what: str, events: list[dict[str, Any]], limit: float) -> None:
        was, run.phase = run.phase, run.phase or "finished"  # so a kill from here on reads the report again, and runs no agent twice
        self.save(run)  # ahead of the notice, so that second look sends no second one
        self.store.event(run, "budget", spent=total(events), limit=limit)
        self._notify(run, what, breakdown(events))
        run.phase = was

    def _rearm(self, run: Run) -> None:
        """Any go clears a stop for spend. `spend_stopped` stays, so no second one comes."""
        run.over_budget = False

    def _maybe_quarantine(self, run: Run) -> None:
        """Looked at as a work item's run stops, is dropped or finishes. A failure is only logged, as it mustn't stop what the run is doing."""
        if run.on_a_pr or run.preparing or run.sweeping:
            return
        try:
            events = self.store.events(run)
            if (run.repo, run.key) in standing(events):
                self._release_quarantine(run, latest(events, run.repo, run.key))
                return
            limit, found = self.quarantine_after(run), outcomes(events, run.repo, run.key)
            reasons = streak(found)
            if not limit or not found or found[-1][0] != "failed" or len(reasons) < limit:
                return
            label = getattr(owner(self.source_for(run), run.key)[0], "label", "")  # a folder of Markdown work items has none
            if label:
                self.source_for(run).tag(run.key, label_for(label))
            self.store.event(run, "quarantined", runs=len(reasons), reasons=reasons)
            release = f"Remove the {label_for(label)} label to let it run again." if label else "Its file stays claimed, so it won't run again by itself."
            stops = "\n".join(f"- {reason.strip().partition(chr(10))[0]}" for reason in reasons)
            self._notify(run, "quarantined", f"{len(reasons)} runs in a row failed:\n{stops}\n{release}")
        except STOPS as failed:
            self.store.event(run, "check_failed", reason=f"quarantine: {failed}")

    def _release_quarantine(self, run: Run, outcome: str) -> None:
        """The run that tripped it no longer counts, as you dropped it or it finished after all."""
        if outcome not in ("success", "skip"):
            return
        source = self.source_for(run)
        if label := getattr(owner(source, run.key)[0], "label", ""):
            if label_for(label) not in source.labels(run.key):
                return  # you took it off, which already started the count again
            source.untag(run.key, label_for(label))
        self.store.event(run, "released", reason="The run finished." if outcome == "success" else "You dropped the run.")

    def _look_alikes(self, run: Run) -> None:
        """Raises Shadowed where git would misread a short name this run uses."""
        self.tools.look_alikes(Path(run.repo_path), run.base, self._root_base(run), run.branch)

    def _stop_look_alikes(self, run: Run) -> None:
        try:
            self._look_alikes(run)
        except Shadowed as found:
            raise Stop(str(found), found.reason_code, word=word_of(found)) from found  # the bare reason, which the Operator and learn read from its start

    def _check_secrets(self, run: Run, step: dict[str, Any], told: str = "") -> None:
        """An agent's own commits get past what workshop leaves out of its own, so they're looked at as the step ends. A look that fails raises, unless you were `told` of that failure and passed the step again."""
        since = run.unchecked
        if not since:
            return
        try:
            found = self.tools.secrets_committed(Path(run.worktree), since, run.base)
        except STOPS as failed:
            if str(failed) != told:
                raise
            found = []
        run.unchecked = ""  # told once: a retry or pass goes on
        if found:
            raise Stop(
                f"{step['id']} {COMMITTED_SECRET}: {', '.join(found)}. To take it out, rewrite the commits in {run.worktree}, "
                f"such as with git reset --soft {since}, then commit again without the secret. Then retry. A retry or pass without that keeps it. "
                "If the agent already pushed it, workshop can only report it: rewriting here doesn't take it back, so change the secret.", "rule", word="secret"
            )

    def _send_branch(self, run: Run, work: Path, base: str, lease: str | None = None, alone: bool = False) -> None:
        """The one way the engine pushes a branch, over the commit `lease` where given. It scans an early PR first, as no reviewer has read that: docs/reference/safety.md. `alone` is a move that nobody can retry."""
        if run.opens_early:
            self._hold_leaks(run, work, base, alone)
        if lease is None:
            self.tools.push(work, run.branch)
        else:
            self.tools.force_push(work, run.branch, lease)

    def _hold_leaks(self, run: Run, work: Path, base: str, alone: bool) -> None:
        """Passes only the secrets a retry has accepted, and never accepts one itself. A move made `alone` waits until the secret is gone or the branch is on GitHub as it is. A scan that failed stops the push: docs/reference/pipelines.md."""
        found, unknown = self.tools.scan_commits(work, base)
        go = "ask for the push again" if run.stands == "finished" else "retry"  # a finished run takes no retry
        if unknown and (run.leaks_noticed or not isinstance(unknown, Missing)):
            then = "Workshop tries again by itself." if alone else f"Settle that, then {go}. Workshop then scans again."
            raise Stop(f"The secret scan failed: {unknown}. Workshop sent nothing from {work}. {then}", "broken", word="scan-failed")
        if unknown:
            self.store.event(run, "check_failed", reason=f"secrets before the push: {unknown}")
            found = [*run.leaks_told, *run.leaks_accepted]
        run.leaks_accepted = [one for one in run.leaks_accepted if one in found]
        held = [one for one in found if one not in run.leaks_accepted]
        if not alone:
            run.leaks_told = held
        there = self.tools.remote_tip(work, run.branch) if held else ""
        run.leaks_noticed = any(one not in run.leaks_told for one in held)
        if not held or alone and there == self.tools.head(work):
            return
        self.save(run)  # a push you ask for is no step, so nothing else keeps what was told
        on_github = "The branch is on GitHub from an earlier push. If the secret is in that, rewriting here doesn't take it back, so change the secret." if there else "The branch isn't on GitHub."
        then = "Workshop then tries again by itself. To send it as it is, push the branch by hand." if alone else f"Then {go}. Workshop holds every push of it until you do, and that sends a secret still there."
        raise Stop(
            f"The branch {COMMITTED_SECRET}: {', '.join(held)}. Workshop stopped before this push. {on_github} To take it out, rewrite the commits in {work}, "
            f"such as with git reset --soft {self.tools.fork_point(work, base)}, then commit again without the secret. {then}", "rule", word="secret"
        )

    def _accept_leaks(self, run: Run) -> None:
        """Your go after a stop for a secret, and the one way a told secret gets past the next push. On a finished run the go is your second ask to push."""
        named = [one for one in run.leaks_told if run.stands == "finished" or one in run.reason]
        run.leaks_accepted += named
        run.leaks_told = [one for one in run.leaks_told if one not in named]

    def _check_rules(self, run: Run, step: dict[str, Any], passing: bool = False, quiet: bool = False) -> bool:
        """Whether a rule of the repo now holds the run for your yes. A rule that refuses stops it, as does any new hit where you pass the step. `quiet` logs no hit."""
        from .features import diff_rules  # here, as `workshop update` loads no feature file

        if not (hits := diff_rules.find(self, run, step, quiet)):
            if not step.get("read_only") or run.rules_from[2:3] == [step["id"]]:
                run.rules_from = []
            if not step.get("read_only") or run.unvetted == step["id"]:
                run.unvetted = ""
            return False
        if passing or diff_rules.outcome(hit.rule for hit in hits) == "refuse":
            raise Stop(f"{step['id']} went against {RULED}:\n{diff_rules.told(hits)}\nUndo it in {run.worktree} or say so in a retry. A pass takes it as it is.", "rule", word="rules-broken")
        diff_rules.hold(self, run, step, hits)
        return True

    def _untrusted_hooks(self, run: Run) -> dict[str, list[str]]:
        """Hooks in the checkout's shared settings, on disk or committed, that nobody vouches for: each one's fingerprint, and where it is. Hooks run outside the deny list."""
        work, repo = Path(run.worktree), Path(run.repo_path)
        # The file itself, not git status, so an ignored one can't slip past.
        found = {SHARED_SETTINGS: self.tools.read_file(work / SHARED_SETTINGS), f"{SHARED_SETTINGS} in HEAD": self.tools.file_at(work, "HEAD", SHARED_SETTINGS)}
        found = {where: hooks for where, text in found.items() if text is not None and (hooks := hooks_of(text))}
        if not found:
            return {}
        refs = [self.tools.fork_point(work, run.base), tracking_ref(run.base), *([tracking_ref(run.branch)] if run.on_a_pr else [])]
        # The main checkout's covers an ignored file that a new worktree gets a copy of.
        texts = [self.tools.read_file(repo / SHARED_SETTINGS), *(self.tools.file_at(work, ref, SHARED_SETTINGS) for ref in refs)]
        trusted = {hooks_of(text) for text in texts if text is not None}
        untrusted: dict[str, list[str]] = {}
        for where, hooks in found.items():
            mark = hashlib.sha256(hooks.encode()).hexdigest()
            if hooks not in trusted and mark not in run.hooks_accepted:
                untrusted.setdefault(mark, []).append(where)
        return untrusted

    def _guard_hooks(self, run: Run) -> None:
        """Stops the run before an agent starts in a checkout whose hooks changed."""
        try:
            untrusted = self._untrusted_hooks(run)
        except STOPS as failed:
            raise Stop(f"The hooks in {run.worktree} couldn't be checked: {failed}", "rule", word="hooks-unchecked") from failed
        unseen = run.hooks_pending and set(untrusted) - set(run.hooks_pending)
        run.hooks_changed = bool(untrusted) and bool(run.hooks_changed or unseen)
        run.hooks_pending = list(untrusted)
        if untrusted:
            since = "The hooks changed since the last stop. " if run.hooks_changed else ""
            marks = "; ".join(f"{mark[:32]} for {' and '.join(places)}" for mark, places in untrusted.items())
            where = ", ".join(sorted({place for places in untrusted.values() for place in places}))
            raise Stop(
                f"{where} adds or changes hooks, which run outside the deny list. {since}Short hash: {marks}. Restore the file in {run.worktree} and retry, "
                "or retry as it is to accept these hooks. Only the person's own retry accepts them, on the board or in their own terminal. The Principal must ask them to retry.", "rule", word="hooks-changed"
            )

    def _accept_hooks(self, run: Run) -> None:
        """Only what the stop on the screen tells you of and is still there: hooks that changed since stop it again, and that stop says so."""
        if not (told := [mark for mark in run.hooks_pending if mark[:32] in run.reason]):
            return
        try:
            found = self._untrusted_hooks(run)
        except STOPS:
            return  # the guard says why when the step starts
        if accepted := [mark for mark in found if mark in told]:
            self._log_answer(run, "hooks_accepted")
            run.hooks_accepted += accepted
            self.store.event(run, "hooks_accepted", hooks=accepted)
        run.hooks_changed = True  # whatever the guard finds after this is news to you, even a swap during this retry
        run.hooks_pending = []

    def _hooks_in_doubt(self, run: Run) -> bool:
        try:
            return bool(run.hooks_pending or self._untrusted_hooks(run))
        except STOPS:
            return True

    def _restore_settings(self, run: Run) -> None:
        """Settings reload while an agent runs, and git never shows this file, so workshop puts back what it wrote."""
        kept = self.store.read(SETTINGS).get(run.worktree)
        if not kept or kept["wrote"] is None:
            return
        work = Path(run.worktree)
        found = self.tools.local_settings(work)
        if _same_json(found, kept["wrote"]):
            return
        copy = ""
        if found is not None:
            path = self.store.files(run) / "settings.local.changed.json"
            write_private(path, self.tools.redacted(found))
            copy = str(path)
        self.tools.restore_settings(work, kept["wrote"])
        self.store.event(run, "settings_restored", copy=copy)

    def _lock_protected(self, run: Run, works: bool) -> None:
        """Puts the deny on protected files in the worktree's local settings where this run or another still works there, and takes it out where none does, as it would bind your own session. The memory files workshop left out go then too, and yours stay."""
        kept = self.store.read(SETTINGS).get(run.worktree)
        if not kept or kept["wrote"] is None:
            return
        works = works or any(r.worktree == run.worktree and r.stands != "finished" and (r.repo, r.key) != (run.repo, run.key) for r in self.store.all()) or bool(self._unread_sharer(run))
        settings, rules = json.loads(kept["wrote"]), protected_edits(Path(run.worktree))
        held = settings.get("permissions", {}).get("deny", [])
        deny = [rule for rule in held if rule not in rules] + (rules if works else [])
        left = settings.get(SKIP_EXCLUDES, [])
        skip = left if works else json.loads(kept["before"] or "{}").get(SKIP_EXCLUDES, [])
        if set(deny) == set(held) and set(skip) == set(left):
            return
        self._restore_settings(run)
        _, wrote = self._keeping(run)
        settings.pop(SKIP_EXCLUDES, None)
        settings |= {SKIP_EXCLUDES: skip} if skip else {}
        text = json.dumps(settings | {"permissions": settings.get("permissions", {}) | {"deny": deny}}, indent=2) + "\n"
        self.tools.restore_settings(Path(run.worktree), text)
        wrote(text)

    def _keeping(self, run: Run) -> tuple[str | None, Callable[[str], None]]:
        """What the worktree's local settings held before any agent, and where to record what workshop writes over it."""
        all_kept = self.store.read(SETTINGS)
        # Saved ahead of the write, which can fail: the next try mustn't take workshop's own file for what was there.
        kept = all_kept.get(run.worktree) or {"before": self.tools.local_settings(Path(run.worktree)), "wrote": None}
        self.store.write(SETTINGS, all_kept | {run.worktree: kept})

        def wrote(text: str) -> None:
            self.store.write(SETTINGS, self.store.read(SETTINGS) | {run.worktree: kept | {"wrote": text}})

        return kept["before"], wrote

    def _forget_settings(self, worktree: str) -> None:
        if worktree in (kept := self.store.read(SETTINGS)):
            self.store.write(SETTINGS, {path: found for path, found in kept.items() if path != worktree})

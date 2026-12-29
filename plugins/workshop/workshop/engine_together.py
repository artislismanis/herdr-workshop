"""`ai-review` and `security` read before either sends work back, so one round fixes both. See docs/reference/pipelines.md."""

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .engine_base import BESIDE, CI_MINUTES, CI_SETTLE, FAILED_CHECKS, STOPS, Stop, unfinished
from .pipeline import is_security, moves_branch
from .review import findings
from .shell import Offline
from .store import Run


class Together:
    """The part of the engine that decides what follows the two reviews."""

    def _route_reviews(self, run: Run) -> None:
        """Puts the run where it goes next: a reviewer with something to read, a stop, one send-back, or the step after both."""
        pair = run.reviewers()
        assert pair is not None
        if not self._act_on_reviews(run, pair):
            if run.base_tip and not run.fix_read:
                run.fix_read = True
                run.loops.pop("qa", None)
            if not self._red_alone(run, pair[1]):
                run.step, run.phase = run.index_of(pair[1]["id"]) + 1, ""

    def _route_alone(self, run: Run, step: dict[str, Any]) -> None:
        """The same for a review with no other to wait for."""
        rule = step.get("then", {}).get(run.reads[step["id"]][1])
        if rule:
            self._send_together(run, [step], "stop" in rule or run.loops.get(step["id"], 0) >= rule.get("max", 0))
            return
        run.reads.pop(step["id"])
        if not self._red_alone(run, step):
            run.step, run.phase = run.step + 1, ""

    def _red_alone(self, run: Run, step: dict[str, Any]) -> bool:
        """Sends the run back for a check that failed beside a review that passed. Whether it did."""
        if self._beside(run, step, False) != "failed":
            return False
        ci = run.ci_beside(step)
        run.step, run.phase = run.index_of(step["id"]), ""
        self._follow(run, ci, ci["then"]["FAILED"], "FAILED", f"See {self._report(run, ci)}.")
        return True

    def _send_together(self, run: Run, who: list[dict[str, Any]], stops: bool) -> None:
        """One send-back for these reviews and any failed check beside them. Findings wait for the checks, and a stop doesn't."""
        first, also = who[0], [one["id"] for one in who[1:]]
        checks = "" if stops else self._beside(run, first, True)
        run.step, run.phase = run.index_of(first["id"]), BESIDE if checks == "pending" else ""  # a stop belongs to the reviewer that caused it
        if checks == "pending":
            return
        if checks == "failed":
            ci = run.ci_beside(first)
            rule = ci["then"]["FAILED"]
            if run.loops.get(ci["id"], 0) >= rule["max"]:
                self._follow(run, ci, rule, "FAILED", f"See {self._report(run, ci)}.")  # raises, and the findings stay held
            also.append(ci["id"])
        verdict = run.reads[first["id"]][1]
        for one in who:
            run.reads.pop(one["id"])  # it reads again, even where the fix changes no file
        for name in also:
            run.loops[name] = run.loops.get(name, 0) + 1
        self._follow(run, first, first["then"][verdict], verdict, f"See {self._report(run, first)}.", also)

    def _beside(self, run: Run, review: dict[str, Any], findings: bool) -> str:
        """What the checks on an early PR say as its reviews end: `failed`, with the report of `ci` written, `pending` while findings wait for them, or nothing, which is also where the base fails the same tests."""
        ci = run.ci_beside(review)
        if not ci or run.base_tip:  # a conflict fix isn't pushed yet, so the checks are of older code
            return ""
        ours = self.tools.head(Path(run.worktree))
        try:
            health = self.tools.health(run.pr)
            if health["head"] != ours:
                health = self.tools.health(run.pr, fresh=True)
        except STOPS as failed:
            self.store.event(run, "check_failed", reason=f"checks beside the reviews: {failed}")
            return ""
        if health["state"] != "OPEN":
            run.phase = ""
            raise Stop(f"The PR is {health['state'].lower()}, so workshop won't go on past the reviews.", "changed", word="pr-not-open")
        if health["head"] != ours:
            if findings and self.clock() - run.checks_at < CI_SETTLE:
                return "pending"
            self.store.event(run, "check_failed", reason=f"checks beside the reviews: GitHub has {health['head'][:7]} on the PR, not {ours[:7]}")
            return ""
        if health["mergeable"] == "CONFLICTING":  # no checks start, and `ci` settles the clash
            return ""
        checks = health["checks"]
        self._note_checks(run, checks)
        if run.phase != BESIDE:
            run.started_at = run.checks_at
        deadline = run.checks_at + ci.get("minutes", CI_MINUTES) * 60
        late, needed = self.clock() > deadline, set()
        if self.clock() - run.started_at < CI_SETTLE:
            state = "pending"
        else:
            try:
                state, needed, _ = self._judge_checks(run, ci, ours, checks, deadline)
            except (Stop, *STOPS) as failed:
                self.store.event(run, "check_failed", reason=f"checks beside the reviews: {failed}")
                return ""
        if findings and not late and (state in ("pending", "waiting") or state == "failed" and unfinished(checks)):
            return "pending"
        if state != "failed":
            return ""
        from .features import red_base  # here, as `workshop update` loads no feature file

        try:
            answer = red_base.asks(self, run, ci, checks, needed, findings and late)
        except Offline as failed:
            self.store.event(run, "check_failed", reason=f"checks beside the reviews: {failed}")
            return ""
        if answer == "no":
            self._write_red(run, ci, ours, checks, needed)
            self.store.event(run, "step", step=ci["id"], state="done", verdict="FAILED", beside=True)
            return "failed"
        if findings and answer == "later":
            return "pending"
        if findings:
            run.red_base = {}  # the fix gets checks of its own, and without one `ci` starts from what was read
        return ""

    def _reviews_hold(self, run: Run, step: dict[str, Any] | None) -> bool:
        """Keeps a step after `security` from starting over a verdict on record. It reads the record alone, so it holds where the pairing fails."""
        steps = run.pipeline["steps"]
        last = next((at for at, one in enumerate(steps) if is_security(one)), len(steps))
        if run.step <= last or run.operating or (step and moves_branch(step)) or not Path(run.worktree).is_dir():
            return False
        held = [one for one in steps if one["id"] in run.reads and not moves_branch(one)]
        if not (held and self._act_on_reviews(run, held)):
            return False
        self._end_github_wait(run)
        return True

    def _act_on_reviews(self, run: Run, reviewers: Sequence[dict[str, Any]]) -> bool:
        """Puts the run at a read, a stop or one send-back. `False` where nothing keeps it from going on."""
        work = Path(run.worktree)
        now, fork = self.tools.snapshot(work), self.tools.fork_point(work, run.base)
        states = [(one, self._read_state(run, one, now, fork)) for one in reviewers]
        move, who = run.after_reviews(states)
        if move == "read":
            run.step, run.phase = run.index_of(who[0]["id"]), ""
        elif move == "on":
            return False
        else:
            self._send_together(run, who, move == "stop")
        return True

    def _read_state(self, run: Run, step: dict[str, Any], now: str, fork: str) -> str:
        """`pending` has findings to act on. `current` passed these files. `behind` passed, and none of the files it reviewed has changed. `due` must read."""
        if (state := run.read_state(step)) != "current":
            return state
        tree, work = run.reads[step["id"]][0], Path(run.worktree)
        changed = set() if tree == now else set(self.tools.touched(work, tree, now))
        if not changed:
            return "current"
        return "due" if changed & set(self.tools.touched(work, fork, tree)) else "behind"

    def _held_reviews(self, run: Run, step_id: str) -> list[dict[str, Any]]:
        """The other reviewer, where its findings haven't gone back yet."""
        return [one for one in run.reviewers() or () if one["id"] != step_id and run.reads.get(one["id"], ["", ""])[1] in one.get("then", {})]

    def _held_blocking(self, run: Run, step_id: str) -> list[dict[str, str]]:
        """Their blocking findings, each named as `F1 from security`, as both number from F1."""
        found = []
        for one in self._held_reviews(run, step_id):
            report = self._report(run, one)
            text = report.read_text(encoding="utf-8", errors="replace") if report.exists() else ""
            found += [f | {"id": f"{f['id']} from {one['id']}"} for f in findings(text) or [] if f["kind"] == "blocking"]
        return found

    def _senders(self, run: Run) -> list[dict[str, Any]]:
        ids = [s["id"] for s in run.pipeline["steps"]]
        return [run.pipeline["steps"][ids.index(name)] for name in run.sent_by(run.sender) if name in ids]  # a second check is no step

    def _also_sent(self, run: Run) -> str:
        """What the builder is told of every sender but the first, which its prompt names."""
        return "".join(
            f"\n\nChecks failed on {run.pr} too:\n\n{self._failed_lines(run, one)}\n\n`{self._report(run, one)}` lists every check. Read the log of each failed one, with `gh run view <id> --log-failed` for GitHub Actions, and fix its cause without weakening a check."
            if one["kind"] == "ci"
            else f"\n\n`{one['id']}` asked for changes too. Its report is `{self._report(run, one)}`. Fix its `blocking` findings in the same way. Dispute one as `- F1 from {one['id']}: why`."
            for one in self._senders(run)[1:]
        )

    def _failed_lines(self, run: Run, ci: dict[str, Any]) -> str:
        lines = self._report(run, ci).read_text(encoding="utf-8").splitlines()
        return "\n".join(line for line in lines if any(f": {state} " in f"{line} " for state in FAILED_CHECKS))

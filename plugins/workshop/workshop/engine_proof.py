"""The proof step: holds the builder to its acceptance criteria table, runs a bug's regression test at the base and with the change, runs any hidden acceptance tests with the change, and gives the reviewer the evidence without the builder's verdicts."""

import json
import re
from collections import Counter, deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import hidden, hidden_runs
from .engine_base import CHANGED, STEP_TIMEOUT, STOPS, Stop
from .pipeline import REPO_PAIRS, REPO_STANDARDS
from .proof import criteria, earlier_fix, earlier_fix_problems, regression, resolved, proof_problems, weakened, weakenings, from_another
from .reason_codes import code_of, error_word, word_of
from .review import section, with_needs_you
from .said import said_by
from .shell import Offline
from .store import Run
from .tools import KILL_GRACE

EVIDENCE = "evidence.md"  # what the reviewer judges from: never the builder's own pass or fail
DISPUTED = "disputed.md"  # what a re-review weighs of the builder's report, without the rest of it
DEPARTURES = "departures.md"  # where the builder left the standards or the code around, and why, without its pass and fail
STANDARDS_CHANGED = f"- This PR changes `{REPO_STANDARDS}`, and was judged by the base branch's copy. Check that change yourself."
PAIRS_CHANGED = f"- This PR changes `{REPO_PAIRS}`, the map of hand-copied values. Check that change yourself, as dropping a pair makes a failed check pass."
TAIL = 40  # lines of each run's output in the report
OWN_SIDE = re.compile(r"base|head|hidden-[0-9]+")  # the proof's own runs, apart from those of a finding's test
NOT_REACHED = "- Unverified: the hidden acceptance tests didn't run, as the proof stopped before them."
GREEN_AT_BASE = "The test passes at the base, and a test that passes there proves nothing."
REASON_LEFT_OUT = "its reason quotes or names a hidden test, so it isn't here."


def _exit_result(finished: Path) -> str:
    """The exit code, or `timeout`. Empty where the file holds neither, as when it's missing, still being written, or lost in a crash."""
    if not finished.exists():
        return ""
    said = finished.read_text(encoding="utf-8", errors="replace").strip()
    return said if re.fullmatch(r"[0-9]+|timeout", said) else ""


class Proof:
    """The part of the engine that checks the builder's evidence itself.

    A bug's test runs in the run's own worktree, which has the dependencies. Its files are swapped for the
    base's and put back, and `run.proof_laid` stays set until they are, so nothing reads or commits the base.
    """

    def _proof(self, run: Run, step: dict[str, Any]) -> None:
        if run.hidden_owed and not run.phase:  # a step of its own, so the loop sees the run move
            self._send_owed(run, step)
            return
        try:
            self._guarded(run, lambda: self._proof_ran(run, step) if run.phase else self._start_proof(run, step))
        except (Stop, *STOPS) as stop:
            if not (failed := self._failed_so_far(run)) or self._report(run, step).exists():  # a finished proof's report names them
                raise
            reason = str(stop) if isinstance(stop, Stop) else self._prompt_failed(run, step, stop)
            raise Stop(f"{reason}\n\n{failed}", code_of(stop), word=word_of(stop, "" if isinstance(stop, Stop) else reason)) from stop

    def _failed_so_far(self, run: Run) -> str:
        """The done lines a pass at this stop would waive, on one line, as the stop's card shows only the first few. Empty where there are none."""
        named = "; ".join(red.get("name", red["line"]) for red in run.hidden_red)
        return f"Each of these done lines failed its hidden test, and a pass here waives it: {named}." if named else ""

    def _guarded(self, run: Run, act: Callable[[], None]) -> None:
        """Runs a step that lays files and runs tests, putting the change's files back before any stop."""
        try:
            act()
        except (Stop, Offline, *STOPS) as stop:
            # Back to the change's files before anyone is asked, as a pass or a drop would leave them as they are.
            try:
                if run.command_pid:
                    self.tools.stop_command(run.command_pid, started=run.command_started)
                    run.set_command()
                run.phase = ""
                self._restore_proof(run, ended=True)
                self._take_out_hidden(run)
            except STOPS as failed:
                raise Stop(f"{stop}\n\nThe worktree still holds the base's files, as putting them back failed: {failed}. {self._how_to_restore(run)}", "broken", word=error_word(str(stop), "broken")) from failed
            raise

    def _restore_proof(self, run: Run, ended: bool = False) -> None:
        """Puts the change's files back where a base run left the base's. As a test run inside a review ends or is stopped, what the test wrote goes too. A later try leaves other files, as a person can have been in the worktree since."""
        # An empty path is the current folder to Path and git, and that's someone else's checkout.
        if not run.proof_laid or not run.worktree or not Path(run.worktree).is_dir():
            return
        if run.command_pid:  # a test that couldn't be stopped mustn't run on while its files are swapped
            self.tools.stop_command(run.command_pid, started=run.command_started)
            run.set_command()
        work, ended = Path(run.worktree), ended or run.phase.startswith("proof-")
        self.tools.lay_tree(work, run.proof_base, run.proof_tree)
        if ended and run.current and run.current["kind"] == "agent" and self._owned(run) and (now := self.tools.proof_snapshot(work)) != run.proof_tree:
            self.store.event(run, "discarded", step=run.current["id"], paths=self.tools.touched(work, run.proof_tree, now))
            self.tools.lay_tree(work, now, run.proof_tree)
        run.proof_laid = False
        self.save(run)

    def _take_out_hidden(self, run: Run) -> list[str]:
        """Takes the hidden tests out of the worktree, and puts back a committed file at one of their paths. Returns the paths it left because an agent edited them."""
        if run.phase.startswith(hidden.PHASE):
            if run.phase == hidden.PHASE:
                self._note_red(run)  # no tick runs between two tests, and a pass at this stop takes them
            if run.command_pid:  # or a drop or a restart would leave it to start the next test
                self.tools.stop_command(run.command_pid, started=run.command_started)
                run.set_command()
        if not run.hidden_laid or not run.worktree or not Path(run.worktree).is_dir():
            return []
        left = self.tools.unlay(Path(run.worktree), self.store.files(run) / hidden.FOLDER / hidden.TREE, run.hidden_laid)
        run.hidden_laid = []
        self.save(run)
        if left:
            self.store.event(run, "check_failed", reason=f"hidden tests: left edited files in place: {', '.join(left)}")
        return left

    def _how_to_restore(self, run: Run) -> str:
        return f"In {run.worktree}, `git checkout {run.proof_tree} -- .` puts the change's files back, and staging them too. `git diff --name-only --diff-filter=A {run.proof_tree} {run.proof_base}` lists the base's files to delete."

    def _start_proof(self, run: Run, step: dict[str, Any]) -> None:
        run.hidden_red = []  # before any stop, or a pass would take an earlier round's
        self._restore_proof(run)  # a tick that died partway may have left the base's files
        if left := self._take_out_hidden(run):  # and its copies
            raise Stop(f"The hidden tests go where files were edited since proof laid its copies: {', '.join(left)}. Nothing was overwritten or removed. Commit or move them in {run.worktree}, then retry, or pass proof by hand, which runs no hidden test.", "changed", word="proof-blocked")
        self._keep_earlier(self._report(run, step))
        (self.store.files(run) / EVIDENCE).unlink(missing_ok=True)
        text = self._built(run)
        problems = proof_problems(text)
        work = Path(run.worktree)
        problems += self._unwaved(run, weakenings(self.tools.test_edits(work, self.tools.fork_point(work, run.base))))
        run.hidden_entries, run.hidden_notes = [], [NOT_REACHED] if hidden.in_pipeline(run.pipeline) else []
        if not problems and hidden.in_pipeline(run.pipeline):
            self._lay_hidden(run)  # before any snapshot, so the check after a run doesn't see the copies as a change
        if not run.bug:
            if not self._hidden_tests(run):
                self._proof_done(run, step, problems)
                return
            run.proof_tree = self.tools.proof_snapshot(work)
            self._run_hidden(run, step)
            self.store.event(run, "step", step=step["id"], state="running")
            return
        if not run.commands.get("test"):  # before anything is asked of the builder or git
            self._proof_done(run, step, problems, "unverified. The repo has no `test` command, so the regression test wasn't run.", skipped=True)
            return
        problems += earlier_fix_problems(text)
        test = regression(text)
        if not test:
            self._proof_done(run, step, [*problems, "The work item is a bug, and there's no `## Regression test` with a `Test:` line and a `Files:` line."])
            return
        run.proof_tree = self.tools.proof_snapshot(work)
        run.proof_base, missing = self.tools.base_tree(work, self.tools.fork_point(work, run.base), run.proof_tree, test[1])
        problems += [f"`## Regression test` lists {name}, which isn't among the change's files." for name in missing]
        if problems:
            self._proof_done(run, step, problems)
        elif kept := self.tools.in_the_way(work, run.proof_tree, run.proof_base):
            raise Stop(f"The proof's base run would write over files that git doesn't hold for this change, such as ignored ones: {', '.join(kept)}. Move them out of {work}, then retry.", "changed", word="proof-blocked")
        else:
            run.proof_laid, run.proof_test = True, test[0]  # pinned, so both runs are of the one test
            self.save(run)  # before a file moves, so a tick killed here still puts them back
            self.tools.lay_tree(work, run.proof_tree, run.proof_base)
            self._run_test(run, step, "base", run.proof_test)
            self.store.event(run, "step", step=step["id"], state="running")

    def _lay_hidden(self, run: Run) -> None:
        """Copies the hidden tests into the worktree, always from the run's folder, so an edit to an earlier copy can't make one pass."""
        from .features import hidden_check  # here, as `workshop update` loads no feature file

        folder, work = self.store.files(run) / hidden.FOLDER, Path(run.worktree)
        hidden_check.restore(folder)
        entries = hidden.entries(folder)
        if entries is None:
            run.hidden_notes = ["- Unverified: the hidden acceptance tests didn't run, as their manifest is missing or unusable."]
            return
        run.hidden_entries = entries
        if not any("test" in entry for entry in entries):
            run.hidden_notes = []
            return
        if not run.commands.get("test"):
            run.hidden_notes = ["- Unverified: the hidden acceptance tests didn't run, as the repo has no `test` command."]
            return
        paths = list(dict.fromkeys(Path(name).as_posix() for entry in self._hidden_tests(run) for name in entry["files"]))
        same, differs = self.tools.committed(work, folder / hidden.TREE, paths)
        if differs:
            run.hidden_notes = ["- Unverified: the hidden acceptance tests didn't run, as other files were where they go."]
            raise Stop(f"The hidden tests go where committed files differ from them: {', '.join(differs)}. Nothing was overwritten. Rename the file in {work} and commit it, then retry. Or send the tests back with `workshop send-to {run.repo}/{run.key} {hidden.STEP}`, or pass proof by hand, which runs no hidden test.", "changed", word="proof-blocked")
        if kept := hidden.in_the_way(work, paths, [*run.hidden_laid, *same]):
            run.hidden_notes = ["- Unverified: the hidden acceptance tests didn't run, as other files were where they go."]
            raise Stop(f"The hidden tests go where files are that proof didn't put there: {', '.join(kept)}. Nothing was overwritten. Move or rename them in {work}, then retry, or pass proof by hand, which runs no hidden test.", "changed", word="proof-blocked")
        run.hidden_laid = sorted({*run.hidden_laid, *paths})
        self.save(run)  # before a file is written, so a tick killed here doesn't take its own copies for someone else's
        hidden.lay(folder, work, paths)

    def _hidden_tests(self, run: Run) -> list[dict[str, Any]]:
        """The entries to run. None where the repo has no `test` command."""
        return [entry for entry in run.hidden_entries if "test" in entry] if run.commands.get("test") else []

    def _done_text(self, run: Run, number: int) -> str:
        tasks = self.store.files(run) / "tasks.md"
        lines = hidden.done_lines(tasks.read_text(encoding="utf-8", errors="replace")) if tasks.exists() else []
        return lines[number - 1] if number <= len(lines) else ""

    def _done_line(self, run: Run, number: int) -> str:
        text = self._done_text(run, number)
        return f"Done line {number}" + (f", {text!r}" if text else "")

    def _line_text(self, run: Run, number: int) -> str:
        """What a done line is known by, as its number can change."""
        return self._done_text(run, number) or f"Done line {number}"

    def _line_key(self, run: Run, entry: dict[str, Any]) -> str:
        return hidden.line_key(self.store.files(run) / hidden.FOLDER, entry, self._done_text(run, entry["line"]))

    def _passed(self, run: Run, entry: dict[str, Any]) -> dict[str, str] | None:
        key = self._line_key(run, entry)
        return next((line for line in run.passed_lines if line["key"] == key), None)

    def _hidden_result(self, run: Run, at: int) -> str:
        return _exit_result(self.store.record(run, f"{hidden.PHASE}-{at}.exit"))

    def _note_red(self, run: Run, but: int | None = None) -> None:
        """So a proof that stops partway still has them for your pass. Read off the exit code files each time, so a tick that died partway lists none twice. `but` is a test whose result can't be trusted."""
        run.hidden_red = [
            {"key": self._line_key(run, entry), "line": self._line_text(run, entry["line"]), "name": self._done_line(run, entry["line"])}
            for at, entry in enumerate(self._hidden_tests(run))
            if at != but and self._hidden_result(run, at) not in ("", "0") and not self._passed(run, entry)
        ]

    def _unwaved(self, run: Run, found: list[tuple[str, str]]) -> list[str]:
        """The problems among these weakenings, less the lines you passed. The lines are kept, as a pass lets them by."""
        run.flagged_tests, problems = [], []  # this round's only
        waved = Counter(run.waved_tests)  # one for each line you passed, so the same line added again still blocks
        for added, problem in found:
            if waved[added]:
                waved[added] -= 1
            else:
                run.flagged_tests.append(added)
                problems.append(problem)
        return problems

    def _weakened(self, run: Run, work: Path, ours: str) -> list[str]:
        """What a reply or fix itself weakens in the existing tests since `ours`, less the lines you passed."""
        found = weakenings(diff := self.tools.test_edits(work, ours, added=bool(run.base_tip)))
        if found and run.base_tip:  # against both sides, with added files, as a test file only one side has is new to the other
            found = resolved(diff, self.tools.test_edits(work, self._merged_base(run, work), added=True))
        return self._unwaved(run, found)

    def _block_weakened(self, run: Run, step: dict[str, Any]) -> bool:
        """Sends a reply or fix back before qa where it weakens an existing test itself, as these have no proof step. Whether it did."""
        work = Path(run.worktree)
        if not (problems := self._weakened(run, work, run.clash_head or self._on_github(run, work))):  # an agent's push moves `origin`
            return False
        listed = "\n".join(f"- {problem}" for problem in problems)
        report = self._fail_step(run, step, f"# Weakened tests\n\n{listed}\n\nTake each of these out and fix the cause instead. The `{step['id']}` command didn't run.")
        if rule := step.get("then", {}).get("FAILED"):
            self._follow(run, step, rule, "FAILED", f"See {report}.")
            return True
        raise Stop(f"{step['id']} failed. See {report}.", "failed", word="step-failed")

    def _say_weakened(self, run: Run, step: dict[str, Any]) -> None:
        """Lists under Needs you what someone else's PR weakens in its tests, as nothing can be sent back. The whole PR, as one still in it still matters."""
        report = self._report(run, step)
        if not run.reviewing or step.get("prompt") != "review-pr.md" or not report.exists() or not run.worktree:
            return
        work = Path(run.worktree)
        found = weakened(self.tools.test_edits(work, self.tools.fork_point(work, run.base)))
        text = report.read_text(encoding="utf-8", errors="replace")
        said = section(text, "needs you")
        lines = dict.fromkeys(f"- Adds {'an' if kind == 'xfail' else 'a'} {kind} to an existing test: `{path}: {added}`" for path, kind, added in found)
        if added := [line for line in lines if line not in said]:
            report.write_text(with_needs_you(text, added), encoding="utf-8")

    def _run_test(self, run: Run, step: dict[str, Any], side: str, test: str) -> None:
        files, phase = self.store.files(run), f"proof-{side}"
        log, finished = hidden.command_file(files, phase, "log"), self.store.record(run, f"{phase}.exit")
        log.parent.mkdir(exist_ok=True)
        started = log.with_suffix(".line")
        for stale in (finished, log.with_suffix(".cores")):
            stale.unlink(missing_ok=True)
        started.write_text("", encoding="utf-8")  # empty while it waits for its cores, and the time limit with it
        # No bytecode, as a file swapped within a second can keep its size, and Python would run the old one.
        env = {"TEST": test, "PYTHONDONTWRITEBYTECODE": "1"}
        run.set_command(*self.tools.start_command(run.commands["test"], Path(run.worktree), log, finished, "workshop advance", limit=self._proof_limit(run, step), env=env, line=started, full=False))
        run.phase, run.started_at = phase, self.clock()
        self.save(run)  # or a tick that died now would lose the test's pid, and the next would swap files under it

    def _proof_limit(self, run: Run, step: dict[str, Any]) -> float:
        """In seconds, for each run."""
        return (step.get("minutes") or self.qa_minutes_for(run) or STEP_TIMEOUT / 60) * 60

    def _run_hidden(self, run: Run, step: dict[str, Any]) -> None:
        """Starts one command that runs every hidden test, so they wait for cores once: hidden_runs.py."""
        files, tests = self.store.files(run), self._hidden_tests(run)
        log, finished = hidden.command_file(files, hidden.PHASE, "log"), self.store.record(run, f"{hidden.PHASE}.exit")
        log.parent.mkdir(exist_ok=True)
        started, spec = log.with_suffix(".line"), log.with_suffix(".json")
        for stale in (*finished.parent.glob(f"{hidden.PHASE}*.exit"), *log.parent.glob(f"{hidden.PHASE}*.log"), log.with_suffix(".cores")):
            stale.unlink(missing_ok=True)
        run.hidden_red = []
        started.write_text("", encoding="utf-8")  # empty while it waits for its cores, and the time limit with it
        limit = self._proof_limit(run, step)
        listed = [{"test": entry["test"], "log": str(log.with_name(f"{hidden.PHASE}-{at}.log")), "exit": str(self.store.record(run, f"{hidden.PHASE}-{at}.exit"))} for at, entry in enumerate(tests)]
        spec.write_text(json.dumps({"tree": run.proof_tree, "limit": limit, "line": str(started), "tests": listed}), encoding="utf-8")
        # Past the limit of one test by what its runner takes to end it, so the tick only stops a runner that hangs.
        run.set_command(*self.tools.start_command(run.commands["test"], Path(run.worktree), log, finished, "workshop advance", limit=limit + 2 * KILL_GRACE, env={"PYTHONDONTWRITEBYTECODE": "1"}, line=started, full=False, runner=hidden_runs.launch(spec)))
        run.phase, run.started_at = hidden.PHASE, self.clock()
        self.save(run)

    def _test_ended(self, run: Run, step: dict[str, Any]) -> str:
        """The exit code, or `timeout`, of the command now running, with the change's files back and unchanged. Empty while it runs. For the one that runs every hidden test it's `0` once each has its own."""
        side = run.phase.removeprefix("proof-")
        every = run.phase == hidden.PHASE
        finished = self.store.record(run, f"{run.phase}.exit")
        work = Path(run.worktree)
        # Asked before the file is read, as the command can end in between.
        alive = bool(run.command_pid and self.tools.running(run.command_pid, run.command_started))
        result = _exit_result(finished)
        hung = False
        if not result and alive:
            log = hidden.command_file(self.store.files(run), run.phase, "log")
            since = self._line_taken(run, log)
            limit = json.loads(log.with_suffix(".json").read_text(encoding="utf-8"))["limit"] + 2 * KILL_GRACE if every else self._proof_limit(run, step)
            if since is None or self.clock() - since <= limit:
                if every:
                    self._note_red(run)
                return ""
            ended = finished.exists()  # looked at before the stop, which can leave a code of its own
            self.tools.stop_command(run.command_pid, started=run.command_started)
            hung = ended  # with no code in its file, it ran past its limit rather than died
            if not ended and not every:  # each hidden test has its own limit, so here it's their runner that hung
                finished.write_text("timeout\n", encoding="utf-8")
                result = "timeout"
        run.set_command()
        run.phase = ""
        culprit, waiting = 0, False
        if every:
            self._note_red(run)
            tests = len(self._hidden_tests(run))
            ran = sum(bool(self._hidden_result(run, at)) for at in range(tests))
            # A runner that finished, or saw the files change, was past its last result. Any other died in the next test.
            after = result in ("0", str(hidden_runs.CHANGED_FILES))
            culprit, waiting = max(ran - 1, 0) if after else min(ran, tests - 1), after and not ran
            side, result = f"hidden-{culprit}", "0" if result == "0" else ""
        # Looked for before the restore writes over them. The raise below restores, as every stop here does.
        edited = self.tools.kept_edits(work, run.proof_base, run.proof_tree) if run.proof_laid else []
        lost = ""
        if edited:
            named = ", ".join(f"{path} (blob {blob})" if blob else f"{path} (gone)" for path, blob in edited)
            lost = f"\n\nThese files changed while the base's were laid: {named}. The change's files were put back over them. `git cat-file -p <blob> > <path>` gets an edit back."
        if not result:
            died = f"The proof's {side} run ended without a readable exit code, as after a restart of the machine, so it says nothing about the test. Retry to run it again."
            if edited or hung or not OWN_SIDE.fullmatch(side):  # a finding's test run gets no rule: docs/reference/operator.md
                raise Stop(f"{died}{lost}", "broken", word="proof-lost")
        elif edited:
            raise Stop(f"The proof's {side} run can't be trusted, as the files under it changed. Retry to run it again.{lost}", "changed", word="proof-blocked")
        try:
            self._restore_proof(run, ended=True)
            now = self.tools.proof_snapshot(work)
        except STOPS as failed:
            if result:
                raise
            raise Stop(f"{died} Workshop couldn't check whether it {CHANGED}: {failed}", "changed", word="proof-changed-files") from failed
        if now != run.proof_tree:
            if every:
                self._note_red(run, but=None if waiting else culprit)
            touched = ", ".join(self.tools.touched(work, run.proof_tree, now))
            who = "wait for cores" if waiting else f"{side} run"
            raise Stop(
                f"The proof's {who} {CHANGED}: {touched}. The files before it are tree {run.proof_tree}, and now {now}. "
                f"`git diff {run.proof_tree} {now}` shows the changes, `git show {run.proof_tree}:<path> > <path>` restores a file, and delete one that's new.", "changed", word="proof-changed-files"
            )
        if not result:
            raise Stop(died, "broken", word="proof-died")
        return result

    def _proof_ran(self, run: Run, step: dict[str, Any]) -> None:
        side = run.phase.removeprefix("proof-")
        if not self._test_ended(run, step):
            return
        if side == "base":
            self._run_test(run, step, "head", run.proof_test)
        elif side != "hidden" and self._hidden_tests(run):  # `head`, or one hidden test that an earlier workshop started alone
            self._run_hidden(run, step)
        else:
            self._finish_proof(run, step)

    def _hidden_failures(self, run: Run) -> tuple[dict[int, str], list[tuple[str, str]]]:
        """A problem for each hidden test that didn't pass, by its place among the tests, and apart from those, who passed the line and the problem for each one passed by hand. Never its code or its output, as the builder reads this."""
        problems: dict[int, str] = {}
        passed: list[tuple[str, str]] = []
        for at, entry in enumerate(self._hidden_tests(run)):
            result = self._hidden_result(run, at)
            if not result:
                raise Stop("A hidden test's run no longer has a readable exit code. Retry to run it again.", "broken", word="proof-lost")
            if result != "0":
                ended = "ran past its time limit" if result == "timeout" else f"fails, with exit code {result}"
                said = f"{self._done_line(run, entry['line'])}: its hidden test {ended}."
                if line := self._passed(run, entry):
                    passed.append((said_by(line.get("by"), "you"), said))
                else:
                    problems[at] = said
        run.hidden_notes = [note for note in run.hidden_notes if note != NOT_REACHED]
        run.hidden_notes += [f"- {line} {f'{who[0].upper()}{who[1:]} passed that line' if who else 'That line was passed'} by hand, so it sent nothing back." for who, line in passed]
        return problems, passed

    def _finish_proof(self, run: Run, step: dict[str, Any]) -> None:
        from .features import hidden_check  # here, as `workshop update` loads no feature file

        # Only where they ran, so a proof that ends before them counts as neither a pass nor a failure.
        red = [line["line"] for line in run.hidden_red] if self._hidden_tests(run) else None
        green = [
            {"key": self._line_key(run, entry), "line": self._line_text(run, entry["line"])}
            for at, entry in enumerate(self._hidden_tests(run))
            if self._hidden_result(run, at) == "0"
        ]
        said = self._cores_said(run, [hidden.PHASE])
        waited = [f"Hidden tests: {said}"] if said else []
        if not run.bug:
            failed, waved = self._hidden_failures(run)
            problems, wrong = hidden_check.judge(self, run, step, failed)
            self._proof_done(run, step, problems, runs=waited, hidden_failed=len(failed), waved=waved, wrong=wrong, red=red, green=green)
            return
        results = {name: _exit_result(self.store.record(run, f"proof-{name}.exit")) for name in ("base", "head")}
        if not results["base"]:  # read again, as a crash since can have emptied it
            raise Stop("The proof's base run no longer has a readable exit code. Retry to run it again.", "broken", word="proof-lost")
        problems = [GREEN_AT_BASE] if results["base"] == "0" else []
        if results["head"] != "0":
            problems.append("With the change the test " + ("ran past its time limit." if results["head"] == "timeout" else f"fails, with exit code {results['head']}."))
        at_base = "ran past its time limit at the base" if results["base"] == "timeout" else "red at the base"
        runs = [self._run_report(run, name, results[name]) for name in ("base", "head")] + waited
        failed, waved = self._hidden_failures(run)
        kept, wrong = hidden_check.judge(self, run, step, failed)
        self._proof_done(run, step, [*problems, *kept], f"{at_base}, green with the change.", runs=runs, results=results, hidden_failed=len(failed), waved=waved, wrong=wrong, red=red, green=green)

    def _run_report(self, run: Run, side: str, result: str, title: str = "") -> str:
        log = self.store.files(run) / f"proof-{side}.log"
        tail = ""
        if log.exists():
            with log.open(encoding="utf-8", errors="replace") as lines:
                tail = "".join(deque(lines, TAIL)).rstrip()
        ended = "stopped at its time limit" if result == "timeout" else f"exit code {result}"
        title = title or ("Base: the change's test files over the base" if side == "base" else "Head: the change")
        said = self._cores_said(run, [f"proof-{side}"])
        return f"## {title}\n\n`{run.commands['test']}` with `TEST={run.proof_test}`: {ended}. The full output is in `{log}`.{' ' if said else ''}{said}\n\n~~~~\n{tail}\n~~~~"

    def _cores_said(self, run: Run, phases: list[str]) -> str:
        """What a report says of how long these test runs waited for cores."""
        from . import cores  # here, as it imports this file

        return cores.waited_in(hidden.command_file(self.store.files(run), phase, "cores") for phase in phases)

    def _keep_disputed(self, run: Run, step: dict[str, Any]) -> None:
        """Copies out the findings the builder thinks are wrong, less those that name another step of the pipeline, as each reviewer numbers its own.

        Anything that doesn't clearly name another step is kept: a dispute the reviewer didn't need costs it a read, and one it never saw stays open for good.
        """
        self._keep_section(run, "Disputed", DISPUTED)
        kept = self.store.files(run) / DISPUTED
        named = from_another(run.pipeline["steps"], step["id"])
        if not kept.exists() or not named:
            return
        heading, *lines = kept.read_text(encoding="utf-8").splitlines()
        mine: list[str] = []
        dropping = False
        for line in lines:
            if line and not line[0].isspace():  # an indented line goes where its bullet went
                dropping = bool(named.match(line))
            if not dropping:
                mine.append(line)
        if left := "\n".join(mine).strip():
            kept.write_text(f"{heading}\n\n{left}\n", encoding="utf-8")
        else:
            kept.unlink()

    def _keep_departures(self, run: Run) -> None:
        """Copies out the departures the builder listed, for the reviewer to weigh."""
        self._keep_section(run, "Departures", DEPARTURES)

    def _keep_section(self, run: Run, title: str, name: str) -> None:
        """One section of the builder's report in a file of its own, gone once the report drops it."""
        kept = self.store.files(run) / name
        kept.unlink(missing_ok=True)
        if found := "\n".join(section(self._built(run), title.lower())).strip():
            kept.write_text(f"## {title}\n\n{found}\n", encoding="utf-8")

    def _built(self, run: Run) -> str:
        """The builder's report."""
        step = next((s for s in run.pipeline["steps"] if s["id"] == "build"), {"id": "build"})
        report = self._report(run, step)
        return report.read_text(encoding="utf-8", errors="replace") if report.exists() else ""

    def _proof_done(self, run: Run, step: dict[str, Any], problems: list[str], passed: str = "the acceptance criteria table stands.", *, skipped: bool = False, runs: list[str] | None = None, results: dict[str, str] | None = None, hidden_failed: int = 0, waved: list[tuple[str, str]] | None = None, wrong: dict[int, tuple[str, str]] | None = None, red: list[str] | None = None, green: list[dict[str, str]] | None = None) -> None:
        self._take_out_hidden(run)
        if red is not None:  # after that save, or a tick killed here would count this proof twice
            run.hidden_failed_before = red
            run.hidden_passed_before += [one for one in green or [] if one not in run.hidden_passed_before]
        report = self._report(run, step)
        stood = not (problems or wrong)
        verdict = "PASS" if stood else "FAILED"
        result = f"Result: {passed if stood else 'the proof did not stand.'}"
        listed = ["\n".join(f"- {problem}" for problem in problems)] if problems else []
        if wrong and not problems:  # with other faults, the builder is told of those alone
            listed = ["\n".join(f"- {self._done_line(run, number)}: its hidden test is written again, so there's nothing to fix." for number in wrong)]
        files = self.store.files(run)
        tasks, work_item = (path.read_text(encoding="utf-8", errors="replace") if (path := files / name).exists() else "" for name in ("tasks.md", "work-item.md"))
        public = hidden.public_text(tasks, work_item)
        reasons = [f"- {self._done_line(run, entry['line'])}: {REASON_LEFT_OUT if hidden.quotes(files / hidden.FOLDER, entry['reason'], run.hidden_entries, public) else entry['reason']}" for entry in run.hidden_entries if "reason" in entry]
        uncovered = ["## Done lines no hidden test covers\n\n" + "\n".join(reasons)] if reasons else []
        by_hand = [f"## Failed on lines {f'{who} ' if who else ''}passed by hand, which sends nothing back\n\n" + "\n".join(lines) for who in dict.fromkeys(by for by, _ in waved or []) if (lines := [f"- {line}" for by, line in waved or [] if by == who])]
        report.write_text("\n\n".join(["# Proof", result, *listed, *by_hand, *(runs or []), *uncovered, f"VERDICT: {verdict}"]) + "\n", encoding="utf-8")
        built = self._built(run)
        rows = criteria(built) or []
        if rows:
            table = "\n".join(f"| {row['criterion']} | {row['evidence'] or 'none given'} |" for row in rows)
            lines = "\n".join(line for line, _ in earlier_fix(built).values())
            claim = [f"## Earlier fix, as the builder says\n\n{lines}"] if lines else []
            evidence = ["# Evidence", "The builder's acceptance criteria and the evidence it gave for each. Judge each one yourself.", f"| Criterion | Evidence |\n|---|---|\n{table}", *([result, *claim, *(runs or [])] if run.bug else []), *uncovered]
            (self.store.files(run) / EVIDENCE).write_text("\n\n".join(evidence) + "\n", encoding="utf-8")
        ran = results or {}
        self.store.event(run, "proof", bug=run.bug, unverified=sum(row["status"] == "unverified" for row in rows), skipped=skipped, base=ran.get("base", ""), head=ran.get("head", ""), hidden_failed=hidden_failed, passed_failed=len(waved or []))
        self.store.event(run, "step", step=step["id"], state="done", verdict="UNVERIFIED" if skipped and stood else verdict)
        if stood:
            run.step += 1
        elif wrong:
            from .features import hidden_check  # here, as `workshop update` loads no feature file

            hidden_check.rewrite(self, run, step, wrong, owed=bool(problems))
        elif rule := step.get("then", {}).get("FAILED"):
            self._follow(run, step, rule, verdict, f"See {report}.")
        else:
            raise Stop(f"{step['id']} failed. See {report}.", "failed", word="step-failed")

    def _rewritten(self, run: Run) -> bool:
        """Once a rewrite of hidden tests is in, the run goes back to `proof`. Whether it moved."""
        if not run.hidden_rewriting or run.step <= (writer := run.index_of(hidden.STEP)):
            return False
        from .features import hidden_check  # here, as `workshop update` loads no feature file

        hidden_check.start_afresh(run, self.store.files(run) / hidden.FOLDER)
        run.hidden_rewriting = []
        run.step = next(at for at, step in enumerate(run.pipeline["steps"]) if at > writer and step["kind"] == "proof")
        return True

    def _send_owed(self, run: Run, step: dict[str, Any]) -> None:
        """Sends the builder what else the proof found before its rewrite, from the report it wrote then."""
        run.hidden_owed = False
        report = self._report(run, step)
        if not (rule := step.get("then", {}).get("FAILED")):
            raise Stop(f"{step['id']} failed. See {report}.", "failed", word="step-failed")
        self._follow(run, step, rule, "FAILED", f"See {report}.")

    def _unverified(self, run: Run, events: list[dict[str, Any]]) -> list[str]:
        """A line for each criterion the builder couldn't check, and for a bug's proof that couldn't run."""
        lines = [f"- Unverified: {row['criterion']}" for row in criteria(self._built(run)) or [] if row["status"] == "unverified"]
        if next((e.get("skipped") for e in reversed(events) if e["type"] == "proof"), False):  # older lines hold no `skipped`
            lines.append("- Unverified: the bug's red-to-green proof didn't run, as the repo has no `test` command.")
        return [*lines, *run.hidden_notes]

    def _say_unverified(self, run: Run, step: dict[str, Any]) -> None:
        """Adds what nobody checked to the review you're shown. It sends nothing back."""
        report = self._report(run, step)
        if step.get("prompt") != "ai-review.md" or not report.exists():
            return
        text = report.read_text(encoding="utf-8", errors="replace")
        said = section(text, "needs you")
        if added := [line for line in self._unverified(run, self.store.events(run)) if line not in said]:
            report.write_text(with_needs_you(text, added), encoding="utf-8")

    def _say_rules_changed(self, run: Run, step: dict[str, Any]) -> None:
        """Tells you where the change edits the standards file or the map of pairs. In code, so no reviewer can miss it. It sends nothing back."""
        report = self._report(run, step)
        if step.get("prompt") != "ai-review.md" or not report.exists() or not run.worktree:
            return
        work = Path(run.worktree)
        fork = self.tools.fork_point(work, run.base)
        text = report.read_text(encoding="utf-8", errors="replace")
        said = section(text, "needs you")
        if added := [line for path, line in ((REPO_STANDARDS, STANDARDS_CHANGED), (REPO_PAIRS, PAIRS_CHANGED)) if line not in said and self.tools.edits(work, fork, path)]:
            report.write_text(with_needs_you(text, added), encoding="utf-8")

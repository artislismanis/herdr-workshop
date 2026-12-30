"""The review pane of a run never keeps its worktree: features/leftovers.md. Real git and real processes, with a stand-in for herdr."""

import isolation  # noqa: F401
import json
import random
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_leftovers as leftovers_tests  # noqa: E402
from test_engine_dropping import PR, git  # noqa: E402
from workshop import system, tools  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.store import run_from  # noqa: E402
from workshop.tools import Tools  # noqa: E402

SHA = "0123456789abcdef0123456789abcdef01234567"
REAL = ("processes_in", "review_panes", "panes_beside", "_shows_review", "_process_info", "_panes_in")


class Panes(leftovers_tests.RealGit):
    locals().update({name: getattr(Tools, name) for name in REAL if hasattr(Tools, name)})

    def __init__(self, root):
        super().__init__(root)
        self.herdr = {}  # by pane id: its shell and what's in front, the leader of that group first

    def pane_exists(self, pane):
        return pane in self.herdr


class ReviewPanes(leftovers_tests.World):
    TOOLS = Panes

    def setUp(self):
        super().setUp()
        self.source.is_closed = False
        self.bin, self.started, self.broken = self.root / "programs", [], None
        self.bin.mkdir()
        for name in ("shell", "claude", "hunk", "node", "vim"):
            (self.bin / name).symlink_to("/bin/bash")
        for script in ("diff", "show", "daemon"):  # what bash runs as `hunk <script>`, so a command line reads as hunk's own
            (self.bin / script).write_text("read -r _\n")
            (self.bin / script).chmod(0o755)
        real = system.working_in
        for patch in (
            mock.patch("workshop.tools.run_json", self.answer),
            mock.patch.object(system, "working_in", lambda *a, **k: [one for one in real(*a, **k) if "can't be read" not in one]),  # those are the machine's
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.pane("w5:1", self.program("shell"), self.program("claude"))

    def program(self, name, *args, cwd=None, env=None):
        held = subprocess.Popen([name, *(args or ("-c", "read -r _"))], cwd=cwd or self.work, env={"PATH": f"{self.bin}:/usr/bin:/bin"} | (env or {}), stdin=subprocess.PIPE)
        self.started.append(held)
        self.addCleanup(self.end, held)
        return held

    def end(self, *programs):
        for one in programs:
            one.kill()
            one.wait()
            one.stdin.close()

    def pane(self, pane, shell, *front):
        self.tools.herdr[pane] = (shell, list(front))
        return shell

    def review_pane(self, pane="w5:4", against=SHA, cwd=None):
        shell, hunk = self.program("shell", cwd=cwd), self.program("hunk", "diff", against)
        self.pane(pane, shell, hunk)
        return shell, hunk

    def answer(self, *argv, **_):
        if self.broken:
            return self.broken(argv)
        if argv[:3] == ("herdr", "pane", "list"):
            found = [{"pane_id": one} for one in self.tools.herdr if one.split(":")[0] == argv[-1]]
            if not found:
                raise ToolError("herdr: workspace_not_found")
            return {"result": {"panes": found}}
        self.assertEqual(argv[:3], ("herdr", "pane", "process-info"))
        shell, front = self.tools.herdr[argv[-1]]
        said = [{"pid": one.pid, "name": Path(f"/proc/{one.pid}/comm").read_text().strip()} for one in front]
        return {"result": {"process_info": {"shell_pid": shell.pid, "foreground_process_group_id": front[0].pid if front else shell.pid, "foreground_processes": said}}}

    def delivery(self, **fields):
        return self.stopped(repo_path=str(self.repo), **({"stands": "finished", "merged_by": "ann", "left_as": "merged"} | fields))

    def checkout(self):
        if not self.work.exists():
            git(self.repo, "worktree", "add", "-q", "-B", "workshop/7", str(self.work), "main")  # `wt` deletes a merged branch

    def left(self):
        return self.engine.store.load("r", "7")

    def events(self, *kinds):
        return [e for e in self.engine.store.history() if e.get("held_as", e["type"]) in kinds]

    def assert_goes(self, run):
        self.assertEqual(self.engine._tidy(run), "")
        self.assertEqual((self.work.exists(), run.worktree), (False, ""))

    def assert_stays(self, run, *held):
        why = self.engine._tidy(run)
        self.assertRegex(why, r"^a process still runs in it: \d+ \S+")
        self.assertIn(int(why.split()[-2]), [one.pid for one in held])
        self.assertTrue(self.work.exists())

    def test_a_worktree_kept_before_the_fix_goes_at_the_first_tidy(self):
        for against in (SHA, "origin/workshop/7", "refs/remotes/origin/workshop/7"):
            with self.subTest(against):
                self.checkout()
                self.review_pane(against=against)
                self.assert_goes(self.delivery())
                self.assertEqual(self.tools.closed_workspaces[-1], "w5:1")

    def test_the_hourly_look_takes_it_too_and_closes_the_pane_beside_one_of_yours(self):
        self.source.is_closed = True
        for saved, yours in ((["w5:4"], False), ([], False), (["w5:4"], True), ([], True)):
            with self.subTest(saved=saved, yours=yours):
                self.checkout()
                self.tools.closed, self.tools.closed_workspaces = [], []
                self.review_pane()
                if yours:
                    self.pane("w5:5", self.program("shell", cwd=self.root))
                self.delivery(review_panes=saved, pr=PR)
                self.tools.pr = {"state": "MERGED", "headRefOid": git(self.work, "rev-parse", "HEAD")}
                self.look()
                self.assertFalse(self.work.exists())
                self.assertEqual((self.tools.closed, self.tools.closed_workspaces), (["w5:4", "w5:1"], []) if yours else ([], ["w5:1"]))

    def test_a_dropped_run_takes_its_review_pane_along(self):
        self.review_pane()
        self.assert_gone(self.drop(review_panes=["w5:4"]))

    def test_a_posted_review_takes_its_review_pane_along(self):
        self.review_pane()
        head = git(self.work, "rev-parse", "HEAD")
        run = self.delivery(reviewing=True, merged_by="", left_as="", pr=PR, reviewed=head, posted=head, review_panes=["w5:4"])
        self.engine.leave(run)
        self.assertEqual((self.work.exists(), self.tools.closed_workspaces), (False, ["w5:1"]))

    def test_a_shell_you_opened_keeps_it_in_this_workspace_or_another(self):
        for pane in ("w5:5", "w9:1"):
            with self.subTest(pane):
                self.checkout()
                self.review_pane()
                yours = self.pane(pane, self.program("shell"))
                run = self.delivery(review_panes=["w5:4"])
                self.assert_stays(run, yours)
                self.end(yours)
                del self.tools.herdr[pane]
                self.assert_goes(run)

    def test_any_program_workshop_didnt_start_keeps_it(self):
        self.review_pane()
        yours = self.program("vim")
        self.assert_stays(self.delivery(review_panes=["w5:4"]), yours)

    def test_a_second_program_in_the_review_pane_keeps_it(self):
        for saved in (["w5:4"], []):
            for kind in ("a job in the background", "a program hunk started"):
                with self.subTest(kind, saved=saved):
                    shell, hunk = self.review_pane()
                    second = self.program("vim")
                    if kind == "a program hunk started":
                        self.pane("w5:4", shell, hunk, second)
                    self.assert_stays(self.delivery(review_panes=saved), second)
                    self.end(shell, hunk, second)

    def busy_shell(self, line):
        """A shell that leads its session, as in a real pane, and the process whose id the line prints."""
        shell = subprocess.Popen(["shell", "-c", line], cwd=self.work, env={"PATH": f"{self.bin}:/usr/bin:/bin"}, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, start_new_session=True)
        self.started.append(shell)
        self.addCleanup(self.end, shell)
        self.addCleanup(shell.stdout.close)
        return shell, SimpleNamespace(pid=int(shell.stdout.readline()))

    def test_a_second_program_in_the_review_pane_keeps_it_from_another_folder_too(self):
        self.source.is_closed = True
        for saved, in_front in ((["w5:4"], "hunk"), ([], "hunk"), (["w5:4"], "the program")):
            with self.subTest(saved=saved, in_front=in_front):
                self.checkout()
                self.tools.closed, self.tools.closed_workspaces = [], []
                shell, second = self.busy_shell(f"cd '{self.root}'; vim -c 'read -r _' <&0 & echo $!; cd '{self.work}'; read -r _")
                front = [self.program("hunk", "diff", SHA)] if in_front == "hunk" else []
                self.pane("w5:4", shell, *(front or [second]))
                self.pane("w5:5", self.program("shell", cwd=self.root))
                run = self.delivery(review_panes=saved, pr=PR)
                self.tools.pr = {"state": "MERGED", "headRefOid": git(self.work, "rev-parse", "HEAD")}
                self.assert_stays(run, second)
                self.look()
                self.assertEqual((self.work.exists(), self.tools.closed, self.tools.closed_workspaces), (True, [], []))
                self.end(shell, *front)
                self.pane("w5:4", self.program("shell"), self.program("hunk", "diff", SHA))
                self.assert_goes(self.left())

    def test_a_program_that_ended_in_the_review_pane_doesnt_keep_it(self):
        shell, ended = self.busy_shell("vim -c : & echo $!; exec sleep 60")  # sleep never collects it, so its entry stays
        while Path(f"/proc/{ended.pid}/cmdline").read_bytes():
            pass
        self.pane("w5:4", shell)
        self.assert_goes(self.delivery(review_panes=["w5:4"]))

    def test_a_hunk_diff_you_typed_keeps_it_where_a_run_saved_its_own_pane(self):
        self.review_pane()
        shell, hunk = self.review_pane("w5:8", "origin/workshop/7")
        self.assert_stays(self.delivery(review_panes=["w5:4"]), shell, hunk)
        self.stopped("8", stands="finished", fixing=True, pr=PR, worktree="", pane="", review_panes=["w5:4"])
        self.assert_stays(self.delivery(pr=PR), shell, hunk)

    def merged(self, **start):
        """The run as `start` makes it, once its PR has merged."""
        self.engine.start("r", "7", self.repo, "main", load("delivery"), self.source, **start)
        run = self.left()
        run.stands, run.merged_by, run.left_as = "finished", "ann", "merged"
        run.worktree, run.branch, run.pane = str(self.work), "workshop/7", "w5:1"
        self.engine.save(run)
        return run

    def test_a_hunk_diff_you_typed_keeps_it_where_a_new_run_opened_no_review(self):
        self.source.is_closed = True
        shell, hunk = self.review_pane("w5:8", "origin/workshop/7")
        for start in ({}, {"restart": True}):
            with self.subTest(start):
                run = self.merged(**start)
                self.assertEqual(run.review_panes, [])
                self.assert_stays(run, shell, hunk)
                self.look()
                self.assertEqual((self.work.exists(), self.tools.closed, self.tools.closed_workspaces), (True, [], []))

    def test_a_run_from_before_the_fix_still_loses_its_review_pane_once_it_starts_again(self):
        self.delivery()
        self.review_pane()
        self.assert_goes(self.merged(restart=True))

    def test_a_hunk_you_opened_by_key_keeps_it_where_workshop_used_that_review(self):
        node, hunk = self.program("node"), self.program("hunk", "diff", SHA)
        self.pane("w5:6", node, node, hunk)  # no shell in front: the plugin's pane runs `node` itself
        run = self.delivery(pr=PR)
        self.tools.open_review, self.tools.review_open = Tools.open_review.__get__(self.tools), lambda work: True
        answer = self.answer
        real = tools.run
        with mock.patch("workshop.tools.run", lambda *argv, **k: "" if argv[0] == "hunk" else real(*argv, **k)), mock.patch("workshop.tools.run_json", lambda *argv, **k: {"review": {"files": []}} if argv[0] == "hunk" else answer(*argv)):
            self.engine.review(run, fresh=True)
        self.assertEqual(run.review_panes, [])
        self.assert_stays(run, node, hunk)

    def test_a_pane_in_any_other_form_counts_as_yours(self):
        for kind, args, cwd in (("a branch by name", ("diff", "main"), None), ("another command", ("show", SHA), None), ("another branch", ("diff", "origin/main"), None), ("a shell elsewhere", ("diff", SHA), self.root)):
            with self.subTest(kind):
                shell, hunk = self.program("shell", cwd=cwd), self.program("hunk", *args)
                self.pane("w5:4", shell, hunk)
                self.assert_stays(self.delivery(), shell, hunk)
                self.end(shell, hunk)

    def test_the_shell_left_once_you_quit_hunk_goes_only_with_a_saved_id(self):
        shell = self.pane("w5:4", self.program("shell"))
        self.assert_stays(self.delivery(), shell)
        self.assert_goes(self.delivery(review_panes=["w5:4"]))

    def test_only_a_daemon_that_the_review_pane_started_goes_with_it(self):
        for pane, saved, open_still, goes in (("w5:4", ["w5:4"], True, True), ("w5:4", [], True, True), ("w5:4", ["w5:4"], False, True), ("w5:5", ["w5:4"], True, False)):
            with self.subTest(pane=pane, saved=saved, open_still=open_still):
                self.checkout()
                panes = self.review_pane() if open_still else ()
                if not open_still:
                    self.tools.herdr.pop("w5:4", None)
                daemon = self.program("hunk", "daemon", "serve", env={"HERDR_PANE_ID": pane})
                run = self.delivery(review_panes=saved)
                self.assert_goes(run) if goes else self.assert_stays(run, daemon)
                self.end(daemon, *panes)

    def test_panes_and_a_workspace_that_have_gone_stop_nothing(self):
        self.source.is_closed = True
        for left in ("the review pane", "the agent pane", "the workspace"):
            with self.subTest(left):
                self.checkout()
                self.end(*self.started)
                self.tools.herdr = {}
                if left != "the workspace":
                    self.pane("w5:5", self.program("shell", cwd=self.root))
                if left == "the agent pane":
                    self.review_pane()
                self.delivery(review_panes=["w5:4"], step_pane="w5:2")
                self.look()
                self.assertFalse(self.work.exists())
                self.assertEqual(self.events("check_failed", "kept_worktree"), [])

    def test_no_answer_from_herdr_keeps_it_until_the_next_tidy(self):
        def silent(argv):
            raise ToolError("herdr gave no answer")

        self.review_pane()
        run = self.delivery()
        for broken, why in ((silent, "herdr gave no answer"), (lambda argv: {"result": {}}, "'panes'"), (lambda argv: {"result": {"panes": [], "process_info": {}}}, "'foreground_process_group_id'")):
            with self.subTest(why):
                self.broken = broken
                self.assertEqual((self.engine._tidy(run), self.work.exists()), (why, True))
                self.assertEqual(self.events("kept_worktree")[-1]["reason"], why)
        self.broken = None
        self.assert_goes(run)

    def opening(self, run, splits, fails=False):
        """Has the fake open a review with the real calls. `self.up` says whether hunk is open."""
        self.up = False

        def typed(*argv, **kwargs):
            if argv[0] not in ("herdr", "hunk"):
                return real(*argv, **kwargs)
            self.up = self.up or argv[:3] == ("herdr", "pane", "run") and not fails

        self.tools.open_review, self.tools.review_open = Tools.open_review.__get__(self.tools), lambda work: self.up
        self.tools.split = lambda pane, path: splits.pop(0)
        answer, real = self.answer, tools.run
        for patch in (
            mock.patch("workshop.tools.run", typed),
            mock.patch("workshop.tools.run_json", lambda *argv, **k: {"review": {"files": []}} if argv[0] == "hunk" else answer(*argv)),
            mock.patch("workshop.tools.REVIEW_WAIT", 1),
            mock.patch("workshop.tools.time.sleep"),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def test_each_review_pane_is_still_known_after_a_second_review_and_a_restart(self):
        run = self.delivery(pr=PR)
        self.opening(run, ["w5:4", "w5:5"])
        self.engine.review(run)
        self.engine.review(run, fresh=True)  # still open, so it reloads and splits nothing
        self.assertEqual(self.left().review_panes, ["w5:4"])
        self.up = False  # you quit hunk, and its shell stays
        self.engine.review(run)
        self.assertEqual(self.left().review_panes, ["w5:4", "w5:5"])
        self.engine.start("r", "7", self.repo, "main", load("delivery"), self.source, restart=True)
        self.assertEqual(self.left().review_panes, ["w5:4", "w5:5"])

    def test_a_fix_at_its_gate_saves_the_pane_it_opens(self):
        run = self.delivery()
        self.opening(run, ["w5:4"])
        self.engine._gate_fix(run, self.work, "CI", "is ready")
        self.assertEqual(self.left().review_panes, ["w5:4"])

    def test_the_shell_left_in_the_review_pane_of_another_run_counts_only_on_the_same_pr(self):
        shell = self.pane("w5:7", self.program("shell"))
        for pr, others in ((PR, f"{PR}1"), ("", "")):  # a run with no PR shares no ids
            with self.subTest(pr=pr):
                self.stopped("8", stands="finished", fixing=True, pr=others, worktree="", pane="", review_panes=["w5:7"])
                self.assert_stays(self.delivery(pr=pr), shell)
        self.stopped("8", fixing=True, pr=PR, worktree="", pane="", review_panes=["w5:7"])  # started again, and stopped before it had a checkout
        self.assert_goes(self.delivery(pr=PR))

    def test_a_pane_is_saved_where_hunk_then_fails_to_open(self):
        run = self.delivery(pr=PR)
        self.opening(run, ["w5:4"], fails=True)
        with self.assertRaisesRegex(ToolError, "didn't open"):
            self.engine.review(run)
        self.assertEqual(self.left().review_panes, ["w5:4"])

    def test_a_checkout_set_aside_at_the_merge_goes_too(self):
        after = self.root / "after"
        git(self.repo, "worktree", "add", "-q", "-b", "workshop/7-after-merge", str(after))
        self.review_pane()
        run = self.delivery(worktree=str(after), branch="workshop/7-after-merge", pane="w6:1", set_aside=[{"worktree": str(self.work), "branch": "workshop/7", "pane": "w5:1", "step_pane": ""}])
        self.engine.tidy(run)
        self.assertEqual((self.work.exists(), after.exists(), self.tools.closed_workspaces), (False, False, ["w6:1", "w5:1"]))

    def test_a_run_file_from_before_review_panes_loads(self):
        self.delivery()
        path = self.engine.store.path("r", "7")
        saved = json.loads(path.read_text())
        del saved["review_panes"], saved["saves_panes"]
        run = run_from(json.dumps(saved), path)
        self.assertEqual((run.review_panes, run.saves_panes, saved["format"]), ([], False, 3))

    def test_no_mix_of_programs_takes_the_worktree_from_under_one_of_yours(self):
        """It goes exactly where nothing but what workshop opened runs in it, by `_tidy` and by the hourly look."""

        def yours(kind):
            if kind == "shell":
                self.pane("w9:1", self.program("shell"))
                return [self.tools.herdr["w9:1"][0]]
            if kind == "program":
                return [self.program("vim")]
            if kind == "daemon":
                return [self.program("hunk", "daemon", "serve", env={"HERDR_PANE_ID": "w9:1"})]
            return []

        pick = random.Random(1675)
        for case in range(40):
            saved, review = pick.random() < 0.5, pick.choice(["none", "hunk", "quit", "second"])
            own, others, hourly = pick.random() < 0.5, pick.sample(["shell", "program", "daemon"], pick.choice([0, 0, 1, 2])), pick.random() < 0.5
            with self.subTest(case=case, saved=saved, review=review, own=own, others=others, hourly=hourly):
                self.checkout()
                self.end(*self.started)
                self.started, self.tools.herdr, self.source.is_closed = [], {}, hourly
                self.pane("w5:1", self.program("shell"), self.program("claude"))
                held = [one for kind in others for one in yours(kind)]
                if review == "quit":
                    shell = self.pane("w5:4", self.program("shell"))
                    held += [] if saved else [shell]
                elif review != "none":
                    shell, hunk = self.review_pane()
                    if review == "second":
                        held.append(self.program("vim"))
                        self.pane("w5:4", shell, hunk, held[-1])
                if own and review in ("hunk", "second"):  # a daemon of a pane with no saved id and no hunk can't be told from yours
                    self.program("hunk", "daemon", "serve", env={"HERDR_PANE_ID": "w5:4"})
                run = self.delivery(review_panes=["w5:4"] if saved else [])
                self.look() if hourly else self.engine._tidy(run)
                self.assertEqual(self.work.exists(), bool(held))


if __name__ == "__main__":
    unittest.main()

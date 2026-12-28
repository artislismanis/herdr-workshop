"""The first use of each acting command in a Principal chat is stopped once, with what it does: features/first_use.md."""

import isolation  # noqa: F401
import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from test_acting_commands import typed  # noqa: E402
from test_command_help import ACTS, snapshot  # noqa: E402
from workshop import transcripts  # noqa: E402
from workshop.__main__ import help_text, main  # noqa: E402
from workshop.features import first_use  # noqa: E402
from workshop.store import Run, Store  # noqa: E402

STEPS = {"steps": [{"id": "build", "kind": "agent"}, {"id": "qa", "kind": "command"}]}
STOPPED = [name for name in ACTS if name != "wait"]


class FirstUse(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.home / "config.toml").write_text('[repos.r]\npath = "/r"\n', encoding="utf-8")
        self.enterContext(mock.patch.dict(os.environ, {"HOME": str(self.home), "WORKSHOP_CONFIG": str(self.home / "config.toml"), "XDG_STATE_HOME": str(self.home / "state")}))
        self.root = self.home / "state" / "workshop"
        self.save("5", "stop", step=1, reason="qa failed", pr="https://github.com/o/r/pull/9")

    def save(self, key, stands, **fields):
        Store(self.root).save(Run(repo="r", key=key, repo_path="/r", base="main", pipeline=STEPS, stands=stands, **fields))

    def hook(self, *argv, **event):
        with mock.patch("sys.stdin", io.StringIO(json.dumps(event))), contextlib.redirect_stderr(io.StringIO()) as err:
            return main(list(argv)), err.getvalue()

    def guard(self, command, session="s1", cwd="/start", **fields):
        return self.hook("acting-guard", "lead", session_id=session, tool_name="Bash", tool_input={"command": command}, cwd=cwd, **fields)

    def assert_once(self, command, *names, **fields):
        """The call is stopped with the text of each of these commands, and the same call then passes."""
        code, said = self.guard(command, **fields)
        self.assertEqual(code, 2, command)
        self.assertEqual([name for name in STOPPED if help_text(name) in said], sorted(names, key=STOPPED.index), command)
        self.assertEqual(self.guard(command, **fields), (0, ""), command)
        return said

    def test_each_acting_command_is_stopped_once_with_its_help(self):
        for name in STOPPED:
            with self.subTest(name), mock.patch.object(subprocess, "Popen") as outside:
                said = self.assert_once(typed(name), name)
                outside.assert_not_called()
                self.assertIn("no denial", said)
                worded = f"PreToolUse:Bash hook error: [workshop acting-guard lead || exit 2]: {said}"
                self.assertEqual([kind for kind, wording in transcripts.DENIALS.items() if wording.match(worded)], [])

    def test_the_message_has_the_state_of_the_run(self):
        self.save("6", "working", guidance=[{"text": "x", "read": False}])
        self.save("7", "wait", reason='Which?\nSay "yes".')
        self.save("8", "working", held="The limit is near.")
        self.save("9", "working", hold_reason="later")
        for command, wanted in (
            ("workshop retry r/5", 'r/5 is at `qa` and is stopped. Why: "qa failed".'),
            ("workshop note 6 x", "r/6 is at `build` and works. A note on it is unread."),
            ("workshop answer r/7 x", 'r/7 is at `build` and waits for the person. Why: "Which? Say \\"yes\\".".'),
            ("workshop override r/8", 'r/8 is at `build` and waits. Why: "The limit is near.".'),
            ("workshop hold off r/9", 'r/9 is at `build` and works. On hold: "later".'),
            ("workshop start r 5 6", "r/6 is at `build`"),
            ("workshop workstream on r/6", "r/6 is at `build`"),
            ("workshop rate r 5", "r/5 is at `qa`"),
            ("workshop focus --top r/5", "r/5 is at `qa`"),
            ("workshop merge https://github.com/o/r/pull/9 abc", "r/5 is at `qa`"),
        ):
            with self.subTest(command):
                self.assertIn(wanted, self.guard(command)[1])

    def test_the_number_of_a_decision_leads_to_its_run(self):
        merges, card = "https://github.com/o/r/pull/8", self.home / "card.md"
        self.save("7", "wait", reason="Which?")
        self.save("8", "finished", pr=merges, opened=True)
        Store(self.root).write("board.json", {"prs": {"items": [{"repo": "r", "number": 8, "title": "A change", "url": merges, "head": "abc1234", "mine": True, "move": "you", "state": "approved", "checks": "SUCCESS", "updated": "2026-11-01T10:00:00Z"}]}})
        card.write_text("Ask: Which table?\nWhy now: Two could hold it.\nOption 1: The old one.\nOption 2: A new one.\nRecommendation: 2, it keeps them apart.\nHolds up: r/5 and r/7 wait.\n", encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["ask", str(card)]), 0)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(["needs-you", "--json"]), 0)
        number = {"lead" if one["kind"] == "lead" else one["ref"]: one["number"] for one in json.loads(out.getvalue())["decisions"]}
        before = snapshot(self.root)
        stopped, waits = 'r/5 is at `qa` and is stopped. Why: "qa failed".', 'r/7 is at `build` and waits for the person. Why: "Which?".'
        for at, (command, wanted) in enumerate((
            (f"workshop decide {number['r/5']} yes", [stopped]),
            (f"workshop decide {number['r/7']} {number['r/5']}", [waits]),
            (f"workshop decide {number[merges]} yes", ["r/8 is at `build` and has finished its steps."]),
            (f"workshop decide {number['lead']} 2", [stopped, waits]),
            (f"workshop ask drop {number['lead']}", [stopped, waits]),
        )):
            with self.subTest(command):
                self.assertEqual(self.guard(command, session=f"n{at}")[1].strip().split("\n\n")[-1].splitlines(), wanted)
        self.assertEqual({path: held for path, held in snapshot(self.root).items() if "first-use" not in path}, before)

    def test_a_number_that_leads_to_no_run_says_the_state_is_unknown(self):
        rows = {"queue|r/6|1": {"number": 1}, "follow|5": {"number": 2}, "odd": {"number": 3}, "run|r/5|1": {"number": "4"}}
        for at, state in enumerate(({"rows": rows}, {"rows": []}, {})):
            Store(self.root).write("asks.json", state)
            for number in ("1", "2", "3", "4", "9", "$n"):
                with self.subTest(state=state, number=number):
                    said = self.assert_once(f"workshop decide {number} yes", "decide", session=f"u{at}-{number.strip('$')}")
                    self.assertIn("is unknown", said)
                    self.assertNotIn("r/5", said)

    def worktree(self, name):
        """A checkout as git makes one for a branch, where `.git` is a file."""
        tree = (self.home / name).resolve()
        (tree / "deep").mkdir(parents=True)
        (tree / ".git").write_text("gitdir: /r/.git/worktrees/x\n", encoding="utf-8")
        return str(tree)

    def last(self, command, **fields):
        return self.guard(command, **fields)[1].strip().split("\n\n")[-1].splitlines()

    def test_finish_has_the_state_of_the_run_whose_worktree_it_is_in(self):
        one, two = self.worktree("one"), self.worktree("two")
        self.save("6", "finished", worktree=one, pr="https://github.com/o/r/pull/6")
        self.save("7", "wait", worktree=two, reason="Which?")
        self.save("8", "finished", worktree=one, outcome="dropped")
        before = snapshot(self.root)
        first, second = "r/6 is at `build` and has finished its steps.", 'r/7 is at `build` and waits for the person. Why: "Which?".'
        for at, (command, cwd, wanted) in enumerate((
            ("workshop finish", one, [first]),
            ("workshop finish", f"{one}/deep", [first]),
            (f"cd {one} && workshop finish", two, [first]),
            (f"cd {one} && echo r | ~/.local/bin/workshop finish 2>&1", "/start", [first]),
            (f"tree={two}\ncd \"$tree\"\nworkshop finish <<< c", "/start", [second]),
            (f"(cd {one}/deep && workshop finish); workshop finish", two, [first, second]),
            (f"bash -c 'cd {one} && workshop finish'", two, [first]),
            (f"echo $(cd {one} && workshop finish)", two, [first]),
            ("uv run workshop finish", two, [second]),
        )):
            with self.subTest(command, cwd=cwd), mock.patch.object(subprocess, "Popen") as outside:
                self.assertEqual(self.last(command, cwd=cwd, session=f"f{at}"), wanted)
                outside.assert_not_called()
        self.assertEqual({path: held for path, held in snapshot(self.root).items() if "first-use" not in path}, before)

    def test_finish_in_a_folder_of_no_run_says_the_state_is_unknown(self):
        one, bare = self.worktree("one"), self.worktree("bare")
        self.save("6", "finished", worktree=one)
        for at, (command, cwd) in enumerate((
            ("workshop finish", bare), ("workshop finish", str(self.home)), ("workshop finish", "/gone"), (f"cd {bare} && workshop finish", one),
            ("cd $there && workshop finish", one), (f"env -C {bare} workshop finish", one), (f"for tree in {bare}; do cd $tree; workshop finish; done", one),
        )):
            with self.subTest(command, cwd=cwd):
                said = self.assert_once(command, "finish", cwd=cwd, session=f"g{at}")
                self.assertIn("is unknown", said)
                self.assertNotIn("r/6", said)

    def test_the_number_of_a_proposed_note_leads_to_the_run_it_changes(self):
        self.save("6", "working")
        self.save("prep-7", "wait", reason="Which?")
        (self.root / "workstreams").mkdir()
        cards = [{"id": at, "sibling": ref, "state": state} for at, (ref, state) in enumerate((("r/5", "applied"), ("r/6", "pending"), ("r/7", "pending"), ("r/9", "pending")), 1)]
        Store(self.root).write("workstreams/reconcile.json", {"cards": cards})
        before = snapshot(self.root)
        for at, (command, wanted) in enumerate((
            ("workshop reconcile apply 2", "r/6 is at `build` and works."),
            ("workshop reconcile skip 2", "r/6 is at `build` and works."),
            ("workshop reconcile apply 3", 'r/prep-7 is at `build` and waits for the person. Why: "Which?".'),
            *((f"workshop reconcile apply {number}".strip(), "The state of the run is unknown, as workshop finds none for this call.") for number in ("1", "4", "5", "$n", "")),
        )):
            with self.subTest(command):
                self.assertEqual(self.last(command, session=f"r{at}"), [wanted])
        self.assertEqual({path: held for path, held in snapshot(self.root).items() if "first-use" not in path}, before)
        for at, state in enumerate(("{", "[]", '{"cards": 2}', '{"cards": [2]}', '{"cards": [{"id": 2, "state": "pending"}]}')):
            (self.root / "workstreams" / "reconcile.json").write_text(state, encoding="utf-8")
            with self.subTest(state):
                self.assertIn("is unknown", self.assert_once("workshop reconcile apply 2", "reconcile", session=f"b{at}"))

    def test_a_run_that_cannot_be_read_still_gets_the_text(self):
        (self.root / "runs" / "r--8.json").write_text("{", encoding="utf-8")
        (self.root / "runs" / "r--9.json").write_text("[]", encoding="utf-8")
        for command, name in (("workshop retry r/none", "retry"), ("workshop drop r/8", "drop"), ("workshop approve r/9", "approve"), ("workshop finish", "finish"), ("workshop merge https://github.com/o/r/pull/1", "merge"), ("workshop note", "note")):
            with self.subTest(command):
                self.assertIn("is unknown", self.assert_once(command, name))

    def test_a_command_that_only_reads_or_only_names_one_passes(self):
        before = snapshot(self.root)
        for command in (
            *(f"workshop {name}" for name in ("status --json", "explain --json r/5", "needs-you", "list", "stats", "decisions", "digest", "reconcile", "follow-ups --json", "focus --json", "lead", "page", "wait", "wait --running", "pr-context r/5", "answers")),
            *(f"workshop {name} {flag}" for name in ACTS for flag in ("--help", "-h")),
            "workshop cause r/5 2>&1", "workshop decisions > out", 'grep "workshop retry" notes', "rg 'workshop merge' docs", 'git commit -m "Say why\n\nworkshop retry r/5\n"',
            "cat <<'EOF' > notes\nworkshop retry r/5\nEOF", "echo workshop retry r/5", "my-workshop retry r/5", "ls # workshop retry r/5",
            "uv run --directory /code/workshop workshop status", "xargs workshop explain < keys", "xargs grep workshop < files",
        ):
            with self.subTest(command):
                self.assertEqual(self.guard(command), (0, ""))
        self.assertEqual(snapshot(self.root), before)

    def test_each_way_to_start_a_command_is_seen(self):
        for at, command in enumerate((
            "~/.local/bin/workshop retry r/5", '"$HOME/.local/bin/workshop" retry r/5', "uv run workshop retry r/5", "PYTHONPATH=. python3 -m workshop retry r/5", "env X=1 workshop retry r/5", "bash -c 'workshop retry r/5'",
            "bash <<EOF\nworkshop retry r/5\nEOF", "true && workshop retry r/5 2>&1 | tail -3", "x=$(workshop retry r/5)", "for k in 5; do workshop retry r/$k; done", "workshop \\\n  retry r/5", "workshop 'retry' r/5", 'eval "workshop retry r/5"',
            "xargs -n1 workshop retry < keys", "echo r/5 | xargs -I{} workshop retry {}", "xargs env workshop retry < keys",
        )):
            with self.subTest(command):
                self.assert_once(command, "retry", session=f"way-{at}")

    def test_text_the_hook_cannot_read_is_stopped_once(self):
        for at, command in enumerate(('workshop retry r/5 "it', "workshop retry r/5; echo 'x", "bash -c 'workshop retry r/5 \"x'")):
            with self.subTest(command):
                self.assert_once(command, "retry", session=f"odd-{at}")

    def test_two_commands_in_one_call_are_stopped_once(self):
        self.assert_once('workshop note r/5 "x" --stop && workshop send-to r/5 build "y"', "note", "send-to")
        self.assertEqual(self.guard("workshop note r/5 y"), (0, ""))
        self.assert_once("workshop note r/5 y; workshop drop r/5", "drop")

    def test_an_older_check_comes_first_and_shows_nothing(self):
        for command, wanted in (("workshop doctor; workshop retry r/5", "run_in_background"), ("cd /w && workshop retry r/5 > out", "out -> /w/out"), ("workshop retry r/5; gh issue edit 1 --add-label ai", "Refused: queue")):
            code, said = self.guard(command)
            self.assertEqual(code, 2)
            self.assertIn(wanted, said)
            self.assertNotIn(help_text("retry"), said)
        self.assert_once("workshop retry r/5", "retry")

    def test_a_summary_or_a_clear_brings_the_text_back_and_a_resume_does_not(self):
        self.assert_once("workshop retry r/5", "retry")
        self.assert_once("workshop retry r/5", "retry", session="other")
        for source, again in (("resume", False), ("startup", False), ("compact", True), ("clear", True)):
            with self.subTest(source):
                self.assertEqual(self.hook("label-check", session_id="s1", hook_event_name="SessionStart", source=source), (0, ""))
                if again:
                    self.assert_once("workshop retry r/5", "retry")
                self.assertEqual(self.guard("workshop retry r/5"), (0, ""))
        self.assertEqual(self.guard("workshop retry r/5", session="other"), (0, ""))

    def test_a_helper_has_a_record_of_its_own(self):
        self.assert_once("workshop retry r/5", "retry")
        self.assert_once("workshop retry r/5", "retry", agent_id="a1")
        self.assert_once("workshop drop r/5", "drop", agent_id="a1")
        self.assert_once("workshop drop r/5", "drop")

    def test_the_hook_adds_only_its_own_record(self):
        click = self.root / "agent-settings" / "goes" / "gate-r--5.json"
        click.parent.mkdir(parents=True)
        click.write_text("{}", encoding="utf-8")
        before = snapshot(self.home)
        for name in STOPPED:
            self.guard(typed(name))
        after = snapshot(self.home)
        added = {path for path in after if path not in before}
        self.assertEqual({path: after[path] for path in before}, before)
        self.assertEqual(added, {f"state/workshop/agent-settings/first-use/s1/{name}." for name in STOPPED})

    def test_with_no_record_the_call_passes(self):
        for session in ("", "../x"):
            self.assertEqual(self.guard("workshop retry r/5", session=session), (0, ""))
        self.assertEqual(self.guard("workshop retry r/5", agent_id="../x"), (0, ""))
        (self.root / "agent-settings").mkdir()
        (self.root / "agent-settings" / "first-use").write_text("in the way", encoding="utf-8")
        self.assertEqual(self.guard("workshop retry r/5"), (0, ""))
        with mock.patch.object(Path, "touch", side_effect=PermissionError), mock.patch.object(first_use, "_shown", return_value=self.home / "sealed"):
            self.assertEqual(self.guard("workshop retry r/5"), (0, ""))

    def test_old_state_that_waits_for_a_move_is_left_alone(self):
        (self.root / "runs" / "r--5.json").write_text('{"format": 2, "repo": "r", "key": "5"}', encoding="utf-8")
        before = snapshot(self.root)
        self.assertEqual(self.guard("workshop retry r/5"), (0, ""))
        self.assertEqual(snapshot(self.root), before)

    def test_two_calls_at_once_each_keep_their_record(self):
        def call(name):
            return first_use.message({"session_id": "s1", "tool_input": {"command": f"workshop {name} r/5"}})

        with ThreadPoolExecutor(2) as pool:
            for _ in range(20):
                self.assertTrue(all(pool.map(call, ("retry", "drop"))))
                self.assertEqual(list(map(call, ("retry", "drop"))), ["", ""])
                first_use.forget("s1")

    def test_a_run_agent_has_no_such_hook(self):
        self.assertNotIn("first use", self.hook("acting-guard", session_id="s1", tool_name="Bash", tool_input={"command": "workshop retry r/5"})[1])


if __name__ == "__main__":
    unittest.main()

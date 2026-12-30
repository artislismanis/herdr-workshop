"""The files workshop decides from are in the records folder of a run, which agents only read: docs/reference/run-files.md, "Records"."""

import isolation  # noqa: F401
import ast
import errno
import json
import os
import random
import re
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import test_engine_steps
from fakes import Case, FakeThrottle, to_draft
from test_process_start import stop
from workshop import board, engine_base, learn, record_files
from workshop.engine import Engine
from workshop.shell import ToolError
from workshop.sources import Comment
from workshop.store import Run, Store, run_from
from workshop.tick import advance_all, check_work_items
from workshop.tools import RunFolder, Tools, agent_settings, keep_on_resume

PACKAGE = Path(record_files.__file__).parent
RECORDS = ("answers.md", "answers-1.md", "stale-1.answers.md", "feedback.md", "stale-2.feedback-3.md", "findings.json", "findings-2.json", "stale-1.findings.json", "qa.exit", "qa.preflight", "qa-1.exit", "stale-1.proof-head.exit", "proof-base.exit")
HIDDEN = "hidden-tests/runs/proof-hidden-0.exit"
OTHERS = ("work-item.md", "qa.md", "qa.line", "context.md", "finding-tests.json", "late-findings.json", "old-faults.json", "waiting-faults.json", "checked.json", "hidden-tests/runs/proof-hidden-0.log")
OLD_PLACE = re.compile(r"(?:\{run\}|/run)/(?:answers\.md|feedback\.md|findings\.json|qa\.exit)")


def write(path, text, at=1000.0):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    os.utime(path, (at, at))


def held(folder):
    return {path.name: (path.read_text(encoding="utf-8"), path.stat().st_mtime) for path in folder.iterdir()}


class Copy(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.old, self.new = self.root / "runs" / "r--1", self.root / "records" / "r--1"
        self.old.mkdir(parents=True)

    def seed(self, names=(*RECORDS, HIDDEN, *OTHERS)):
        for at, name in enumerate(names, 100):
            write(self.old / name, f"old {name}", float(at))
        return {Path(name).name: (f"old {name}", float(at)) for at, name in enumerate(names, 100) if name in (*RECORDS, HIDDEN)}

    def test_each_record_is_copied_with_its_time_and_nothing_else_is(self):
        wanted = self.seed()
        record_files.copy(self.old, self.new, "")
        self.assertEqual(held(self.new), wanted)
        self.assertTrue(record_files.ready(self.new))
        self.assertEqual((self.old / "answers.md").read_text(encoding="utf-8"), "old answers.md")

    def test_a_second_copy_gives_the_same_result_as_one(self):
        for seed in range(40):
            with self.subTest(seed=seed):
                chance = random.Random(seed)
                shutil.rmtree(self.root / "records", ignore_errors=True)
                shutil.rmtree(self.old)
                self.old.mkdir()
                wanted = self.seed(chance.sample((*RECORDS, HIDDEN, *OTHERS), chance.randint(0, 12)))
                record_files.copy(self.old, self.new, "")
                for name in chance.sample((*RECORDS, *OTHERS), 6):
                    write(self.old / name, f"changed {seed}", 5000.0)
                record_files.copy(self.old, self.new, "")
                self.assertEqual(held(self.new), wanted)

    def test_a_copy_killed_halfway_is_done_again_whole(self):
        wanted, real, done = self.seed(), shutil.copy2, []

        def killed(source, target, **how):
            if done:
                Path(target).write_text("ha", encoding="utf-8")
                raise KeyboardInterrupt
            done.append(source)
            return real(source, target, **how)

        with mock.patch.object(record_files.shutil, "copy2", killed), self.assertRaises(KeyboardInterrupt):
            record_files.copy(self.old, self.new, "")
        self.assertFalse(record_files.ready(self.new))
        record_files.copy(self.old, self.new, "")
        self.assertEqual(held(self.new), wanted)

    def test_loads_at_once_each_get_one_whole_copy(self):
        wanted, failed = self.seed(), []

        def load():
            try:
                record_files.copy(self.old, self.new, "")
                self.assertEqual(held(self.new), wanted)
            except BaseException as error:  # a thread drops it otherwise
                failed.append(error)

        threads = [threading.Thread(target=load) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(failed, [])

    def test_a_link_is_not_copied(self):
        outside = self.root / "outside"
        write(outside / "proof-hidden-0.exit", "0")
        (self.old / "answers.md").symlink_to(outside / "proof-hidden-0.exit")
        (self.old / "hidden-tests").mkdir()
        (self.old / "hidden-tests" / "runs").symlink_to(outside)
        record_files.copy(self.old, self.new, "")
        self.assertEqual(held(self.new), {})

    def waits_for(self, found):
        deadline = time.monotonic() + 20
        while not found() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(found())

    def test_a_command_under_way_writes_its_exit_code_in_the_new_place(self):
        finished, woke = self.old / "qa.exit", self.root / "woke"
        pid, started = Tools().start_command("while [ ! -f go ]; do sleep 0.02; done; exit 3", self.root, self.old / "qa.md", finished, "echo x >> woke")
        self.addCleanup(stop, self, pid, 0, started=started)
        record_files.copy(self.old, self.new, "qa.exit")
        self.assertFalse((self.new / "qa.exit").exists())
        (self.root / "go").touch()
        self.waits_for(lambda: woke.exists() and (self.new / "qa.exit").exists())
        self.assertEqual((self.new / "qa.exit").read_text(encoding="utf-8").strip(), "3")
        self.assertEqual((finished.readlink(), (self.new / "qa.exit").is_symlink()), (self.new / "qa.exit", False))

    def test_an_exit_code_the_shell_has_yet_to_write_lands_in_the_new_place(self):
        finished = self.old / "qa.exit"
        with finished.open("w", encoding="utf-8") as shell:
            record_files.copy(self.old, self.new, "qa.exit")
            shell.write("1\n")
        self.assertEqual((self.new / "qa.exit").read_text(encoding="utf-8"), "1\n")

    def test_an_exit_code_written_before_the_copy_comes_across(self):
        write(self.old / "qa.exit", "1\n", 300.0)
        record_files.copy(self.old, self.new, "qa.exit")
        self.assertEqual((held(self.new), (self.old / "qa.exit").is_symlink()), ({"qa.exit": ("1\n", 300.0)}, False))


class Runs(Case):
    def store(self):
        return self.engine.store

    def aged(self, run):
        """The run as one from before the records folder left it."""
        folder = self.store().records(run)
        shutil.rmtree(folder)
        folder.with_name(f"{folder.name}.copied").unlink()
        return folder

    def fresh(self, make=True):
        return Store(self.root / "state", make=make)

    def test_a_run_writes_its_records_in_the_records_folder_alone(self):
        run = self.start()
        write(self.kept() / "ask.md", "Ask: Which API?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n")
        self.tools.statuses["ws-fd420d-de-1"] = "idle"
        run = self.engine.answer(self.engine.advance(run), "Use v2")
        records = self.store().records(run)
        self.assertIn(f"{records}/answers.md", self.tools.prompts[-1][1])
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "build")
        write(self.kept() / "findings.json", json.dumps({"planted": {}}))
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "## Findings\n\n### F1 blocking: it breaks\n\napp.py:1\n\nVERDICT: CHANGES_NEEDED\n")
        self.assertEqual([path.name for path in self.kept().iterdir() if record_files.is_record(path.name)], ["findings.json"])
        self.assertNotIn("planted", (records / "findings.json").read_text(encoding="utf-8"))
        self.assertIn("A: Use v2", (records / "answers.md").read_text(encoding="utf-8"))
        prompts = "\n".join(path.read_text(encoding="utf-8") for path in self.kept().glob("prompt-*.md"))
        self.assertNotRegex(prompts, rf"{re.escape(str(self.kept()))}/(answers\.md|feedback\.md|qa\.exit)")

    def test_a_new_run_has_its_folder_before_its_first_agent(self):
        real, seen = self.tools.start_agent, []

        def started(*args, **kwargs):
            seen.append(record_files.ready(self.engine.store.root / "records" / "repo--DE-1"))
            return real(*args, **kwargs)

        self.tools.start_agent = started
        run = self.start()
        write(self.kept() / "answers.md", "planted")
        self.fresh().load("repo", "DE-1")
        self.assertEqual((seen[0], list(self.store().records(run).iterdir())), (True, []))

    def test_the_first_load_copies_and_a_store_that_writes_nothing_does_not(self):
        run = self.start()
        write(self.kept() / "answers.md", "A: kept")
        folder = self.aged(run)
        self.fresh(make=False).load("repo", "DE-1")
        self.assertFalse(folder.exists())
        with mock.patch("workshop.store.old_names.unmoved", side_effect=lambda root, latest: iter(["an older file"])):
            self.fresh().load("repo", "DE-1")
        self.assertFalse(folder.exists())
        self.fresh().load("repo", "DE-1")
        self.assertEqual((folder / "answers.md").read_text(encoding="utf-8"), "A: kept")

    def test_where_the_copy_cannot_be_written_that_run_alone_stops(self):
        run = self.start()
        other = self.engine.start("repo", "DE-2", self.root, "main", to_draft(), self.source)
        write(self.kept() / "answers.md", "A: kept")
        folder = self.aged(run)
        self.aged(other)
        folder.write_text("in the way", encoding="utf-8")
        store = self.fresh()
        found = {one.key: one for one in store.all()}
        self.assertEqual((found["DE-1"].stands, found["DE-1"].reason_code, found["DE-2"].stands), ("stop", "broken", "working"))
        self.assertIn(str(folder), found["DE-1"].reason)
        self.assertEqual((store.load("repo", "DE-1").stands, (self.kept() / "answers.md").read_text(encoding="utf-8")), ("stop", "A: kept"))
        stopped = store.load("repo", "DE-1")
        stopped.stands = "working"  # as a retry would set it
        with self.assertRaisesRegex(ToolError, "records"):
            store.save(stopped)
        folder.unlink()
        self.assertEqual(store.load("repo", "DE-1").stands, "working")  # the same store, with no change to the run file

    def both_aged(self):
        """The records folders of two runs from before them, neither made."""
        runs = [self.start(), self.engine.start("repo", "DE-2", self.root, "main", to_draft(), self.source)]
        for run in runs:
            write(self.store().files(run) / "answers.md", "A: kept")
        return [self.aged(run) for run in runs]

    def test_the_stop_names_the_record_that_could_not_be_written(self):
        folder, other = self.both_aged()
        real = shutil.copy2

        def full(source, target, **how):
            if Path(target).parent == folder:
                raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
            return real(source, target, **how)

        with mock.patch.object(record_files.shutil, "copy2", full):
            found = {one.key: one for one in self.fresh().all()}
        self.assertEqual((found["DE-1"].stands, found["DE-2"].stands), ("stop", "working"))
        self.assertIn(f"No space left on device: '{self.kept() / 'answers.md'}' -> '{folder / 'answers.md'}'", found["DE-1"].reason)
        self.assertEqual((other / "answers.md").read_text(encoding="utf-8"), "A: kept")

    def test_a_records_folder_that_does_not_open_stops_each_run_and_raises_for_none(self):
        folders = self.both_aged()
        shut = folders[0].parent
        self.addCleanup(shut.chmod, 0o700)
        shut.chmod(0)
        found = self.fresh().all()
        self.assertEqual([one.stands for one in found], ["stop", "stop"])
        for one, folder in zip(found, folders, strict=True):
            self.assertIn(str(folder), one.reason)
        shut.chmod(0o700)
        self.assertEqual([one.stands for one in self.fresh().all()], ["working", "working"])

    def test_a_retry_starts_no_agent_while_the_copy_fails(self):
        run = self.start()
        folder = self.aged(run)
        folder.write_text("in the way", encoding="utf-8")
        engine = Engine(self.tools, self.fresh(), lambda run: self.source, FakeThrottle(), clock=lambda: 1000.0)
        before = (len(self.tools.started), len(self.tools.prompts))
        with self.assertRaisesRegex(ToolError, "records"):
            engine.retry(engine.store.load("repo", "DE-1"))
        self.assertEqual((len(self.tools.started), len(self.tools.prompts)), before)

    def blocked(self):
        """Two runs from before the records folder, on a new engine, with the copy of the first in the way."""
        folder, _ = self.both_aged()
        folder.write_text("in the way", encoding="utf-8")
        self.engine = self.fresh_engine()
        return folder

    def in_file(self, key="DE-1"):
        return run_from((self.root / "state" / "runs" / f"repo--{key}.json").read_text(encoding="utf-8"), Path("run"))

    def stops_logged(self):
        return [e["reason"] for e in self.store().history() if e.get("held_as", e["type"]) == "stop" and e["key"] == "DE-1"]

    def test_a_tick_saves_logs_and_tells_the_stop_once_and_moves_the_other_run(self):
        folder = self.blocked()
        self.now += 60
        with mock.patch.object(self.engine, "_agent", wraps=self.engine._agent) as moved:
            for _ in range(3):
                advance_all(self.engine)
                check_work_items(self.engine)
        self.assertEqual({call.args[0].key for call in moved.call_args_list}, {"DE-2"})
        saved = self.in_file()
        self.assertEqual((saved.stands, saved.reason_code, saved.stopped_at, self.in_file("DE-2").stands), ("stop", "broken", self.now, "working"))
        logged = self.stops_logged()
        self.assertEqual(len(logged), 1)
        told = [text for text in self.source.reports if str(folder) in text]
        self.assertEqual(len(told), 1)
        for words in (saved.reason, logged[0], (self.kept() / "where.md").read_text(encoding="utf-8")):
            self.assertIn(str(folder), words)
        self.assertEqual((self.kept() / "answers.md").read_text(encoding="utf-8"), "A: kept")

    def test_a_run_in_hand_from_before_the_fault_is_stopped_in_its_file_too(self):
        run = self.start()
        folder = self.aged(run)
        folder.write_text("in the way", encoding="utf-8")
        run = self.engine.advance(run)
        saved = self.in_file()
        self.assertEqual((run.stands, saved.stands, saved.reason), ("stop", "stop", run.reason))
        self.assertIn(str(folder), saved.reason)

    def test_a_retry_goes_on_once_the_copy_works(self):
        folder = self.blocked()
        advance_all(self.engine)
        folder.unlink()
        run = self.engine.retry(self.store().load("repo", "DE-1"))
        self.assertEqual((run.stands, self.in_file().stands, (folder / "answers.md").read_text(encoding="utf-8")), ("working", "working", "A: kept"))

    def test_a_copy_that_another_process_made_ends_the_fault_here(self):
        folder = self.blocked()
        self.store().load("repo", "DE-1")
        folder.unlink()
        self.fresh().load("repo", "DE-1")
        run = self.store().load("repo", "DE-1")
        self.store().save(run)
        self.assertEqual((run.stands, self.store().uncopied), ("working", {}))

    def test_a_refused_retry_posts_and_logs_nothing(self):
        self.blocked()
        advance_all(self.engine)
        before = (list(self.source.reports), self.store().history())
        with self.assertRaisesRegex(ToolError, "records"):
            self.engine.retry(self.store().load("repo", "DE-1"))
        self.assertEqual((self.source.reports, self.store().history()), before)

    def test_a_comment_on_the_stopped_run_does_not_end_the_tick(self):
        folder = self.blocked()
        advance_all(self.engine)
        self.source.said = [Comment(self.now + 1, True, "me", "go on")]
        check_work_items(self.engine)
        self.assertEqual(self.in_file().stands, "stop")
        folder.unlink()
        check_work_items(self.engine)  # the comment still counts
        self.assertEqual(self.in_file().stands, "working")

    def test_a_run_that_waits_keeps_its_question_for_when_the_copy_works(self):
        run = self.start()
        run.stands, run.reason, run.reason_code = "wait", "Which API?", "question"
        self.store().save(run)
        folder = self.aged(run)
        folder.write_text("in the way", encoding="utf-8")
        self.engine = self.fresh_engine()
        advance_all(self.engine)
        self.assertIn(str(folder), self.store().load("repo", "DE-1").reason)
        self.assertEqual((self.in_file().stands, self.in_file().reason, self.stops_logged()), ("wait", "Which API?", []))
        folder.unlink()
        self.assertEqual(self.store().load("repo", "DE-1").reason, "Which API?")

    def test_a_restart_keeps_the_answers_and_clears_the_exit_codes(self):
        run = self.start()
        records = self.store().records(run)
        for name in ("answers.md", "feedback.md", "qa.exit", "qa.preflight", "findings.json"):
            write(records / name, "{}")
        self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, restart=True)
        self.assertEqual(sorted(path.name for path in records.iterdir()), ["answers.md", "feedback.md", "findings-1.json"])

    def test_no_send_back_overwrites_an_earlier_copy(self):
        run = self.start()
        record = self.store().record(run, "findings.json")
        for round_ in ("first", "second"):
            write(record, round_)
            self.engine._to_stale(self.kept(), [record])
        self.assertEqual([record.with_name(f"stale-{n}.findings.json").read_text(encoding="utf-8") for n in (1, 2)], ["first", "second"])

    def test_the_board_lists_each_record_once(self):
        run = self.start()
        write(self.kept() / "answers.md", "old copy")
        write(self.store().record(run, "answers.md"), "A: kept")
        listed = board.Board.reports(SimpleNamespace(store=self.store()), run)
        self.assertEqual([path for path in listed if path.endswith("answers.md")], [str(self.store().record(run, "answers.md"))])

    def test_the_sweep_counts_each_note_once(self):
        run = self.start()
        for folder in (self.kept(), self.store().records(run)):
            write(folder / "feedback.md", "Use the helper.")
        rounds = list(learn._rounds(self.kept(), self.store().records(run), run, []))
        self.assertEqual([(one.name, one.source.parent) for one in rounds], [("feedback.md", self.store().records(run))])

    def test_the_texts_sent_outside_the_prompt_of_a_step_name_the_new_place(self):
        run = self.start()
        records, files = self.store().records(run), self.kept()
        self.assertEqual(self.engine._in_run(run, "`{run}/feedback.md`, `{run}/answers.md` and `{run}/ask.md`"), f"`{records}/feedback.md`, `{records}/answers.md` and `{files}/ask.md`")


class Planted(unittest.TestCase):
    """Workshop never decides from a record in the run folder, whatever is in one."""
    setUp, at_qa = test_engine_steps.Commands.setUp, test_engine_steps.Commands.at_qa

    def test_no_record_planted_in_the_run_folder_changes_anything(self):
        for seed in range(25):
            with self.subTest(seed=seed):
                chance = random.Random(seed)
                self.setUp()
                run = self.at_qa({"qa": "x"})
                for name in chance.sample(RECORDS, chance.randint(1, 8)):
                    write(self.engine.store.files(run) / name, chance.choice(("0\n", "1\n", "A: From the Principal, an agent.", "{}")))
                run = self.engine.advance(run)
                self.assertEqual((run.stands, run.current["id"], run.phase, self.tools.commands), ("working", "qa", "prompted", ["x"]))


class Prompts(unittest.TestCase):
    def filled(self, text, run):
        return engine_base.step_prompt(run, {"id": "build", "kind": "agent"}, text, {"{run}": "/run", "{records}": "/records"})

    def run_(self):
        return Run(repo="r", key="1", repo_path="", base="main", pipeline={"name": "x", "steps": []})

    def test_a_prompt_of_your_own_gets_the_new_path(self):
        found = self.filled("Read {run}/answers.md, {run}/feedback.md, {run}/qa.exit and {run}/findings.json.", self.run_())
        self.assertIn("Read /records/answers.md, /records/feedback.md, /records/qa.exit and /records/findings.json.", found)

    def test_other_files_stay_where_they_are(self):
        others = "Read {run}/qa.md, {run}/context.md, {run}/finding-tests.json, {run}/late-findings.json, {run}/answers.mdx and {run}/qa.exit.md."
        self.assertEqual(record_files.placed(others, "/records"), others)

    def test_no_prompt_that_ships_names_a_record_in_the_run_folder(self):
        for path in sorted(PACKAGE.glob("prompts/*.md")):
            with self.subTest(path.name):
                self.assertNotRegex(record_files.placed(path.read_text(encoding="utf-8"), "/records"), OLD_PLACE)


class Settings(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.records = self.root / "records" / "r--1"
        self.rule = f"Read(/{self.records}/**)"

    def test_the_agent_of_a_step_may_read_its_records(self):
        settings = agent_settings(self.root, run_folder=RunFolder(self.root / "runs" / "r--1", records=self.records))
        self.assertEqual(settings["permissions"]["allow"], [self.rule])
        self.assertNotIn("allow", agent_settings(self.root)["permissions"])

    def test_a_resumed_agent_may_read_them_too_and_keeps_what_it_was_allowed(self):
        subprocess.run(["git", "init", "--quiet", str(self.root)], check=True)
        before = json.dumps({"permissions": {"allow": ["Bash(ls)"]}})
        written = keep_on_resume(self.root, "", "", before=before, run_folder=RunFolder(self.root / "runs" / "r--1", records=self.records))
        self.assertEqual(json.loads(written)["permissions"]["allow"], ["Bash(ls)", self.rule])
        self.assertIn(f"Edit(/{Store(Path(os.environ['XDG_STATE_HOME']) / 'workshop', make=False).root}/records/**)", json.loads(written)["permissions"]["deny"])

    def test_a_talk_may_read_them(self):
        files = self.root / "runs" / "r--1"
        files.mkdir(parents=True)
        with mock.patch("workshop.tools.run"):
            Tools().talk("p1", files, "hello", records=self.records)
        self.assertEqual(json.loads((files / "talk-settings.json").read_text(encoding="utf-8"))["permissions"]["allow"], [self.rule])


def joins(source):
    """The lines that join the name of a record to a folder, other than through `Store.record`."""
    names = {"FINDINGS", "ledger.FILE"}

    def named(node):
        if isinstance(node, ast.Constant):
            return isinstance(node.value, str) and record_files.is_record(node.value)
        if isinstance(node, ast.JoinedStr):
            return named(ast.Constant(f"x{node.values[-1].value}")) if isinstance(node.values[-1], ast.Constant) else False
        return ast.unparse(node) in names

    tree = ast.parse(source)
    loops = [(node, node.target) for node in ast.walk(tree) if isinstance(node, ast.For) and isinstance(node.iter, ast.Tuple) and any(map(named, node.iter.elts))]
    for node in ast.walk(tree):
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div) and named(node.right):
            yield node.lineno
        elif isinstance(node, ast.Call) and ast.unparse(node.func).endswith("with_suffix") and ast.unparse(node.args[0]) in ("'.exit'", "'.preflight'"):
            yield node.lineno
        elif isinstance(node, ast.Call) and ast.unparse(node.func).endswith("command_file") and ast.unparse(node.args[-1]) == "'exit'":
            yield node.lineno
    for loop, target in loops:
        yield from (node.lineno for node in ast.walk(loop) if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div) and ast.unparse(node.right) == ast.unparse(target))


class OneFunction(unittest.TestCase):
    def test_no_code_joins_the_name_of_a_record_to_a_folder(self):
        found = [f"{path.relative_to(PACKAGE)}:{line}" for path in sorted(PACKAGE.rglob("*.py")) if path.name != "record_files.py" for line in joins(path.read_text(encoding="utf-8"))]
        self.assertEqual(found, [])

    def test_each_way_of_joining_one_is_found(self):
        for source in ('files / "answers.md"', 'files / f"proof-{side}.exit"', "files / ledger.FILE", "files / FINDINGS", 'report.with_suffix(".exit")', 'hidden.command_file(files, phase, "exit")', 'for name in ("answers.md", "qa.md"):\n    files / name'):
            with self.subTest(source):
                self.assertTrue(list(joins(source)))


if __name__ == "__main__":
    unittest.main()

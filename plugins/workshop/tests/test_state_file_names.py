"""Each saved file that says "ticket" on disk and "work item" in the code: docs/reference/run-files.md, The names in the saved files."""

import isolation  # noqa: F401
import contextlib
import hashlib
import io
import json
import os
import random
import sys
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path
from unittest import mock

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]

import test_launch  # noqa: E402
import test_principal_box  # noqa: E402
import test_leftovers  # noqa: E402
from board_fakes import run as made  # noqa: E402
from workshop import __main__ as cli, saved_names, work_item_copy  # noqa: E402
from workshop.board import Board  # noqa: E402
from workshop.features import leftovers, protected_edit, question_guard, rate  # noqa: E402
from workshop.launch import take_suggestion  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.sources import WorkItem  # noqa: E402
from workshop.store import SIZING, Store, read_state  # noqa: E402

ROUNDS = 100
SESSION = "s1"
COPY, CLICK, ASKED = "runs/r--1/ticket.json", "agent-settings/goes/ticket-ab.json", "agent-settings/goes/asked-toolu_1.json"


def text(rand):
    return "".join(rand.choices(("ticket", "tickets", "work_item", "r/7", "é", " ", "\n", '"', "{"), k=rand.randint(0, 4)))


def shuffled(rand, found):
    return {key: found[key] for key in rand.sample(list(found), len(found))}


def copy_file(rand):
    work_item = asdict(WorkItem(text(rand), text(rand), text(rand), url=text(rand), context=text(rand), bug=rand.random() < 0.5, description=rand.choice((None, text(rand)))))
    return shuffled(rand, {"ticket": work_item, "decided": [[text(rand), text(rand)] for _ in range(rand.randint(0, 3))]})


def sizes_file(rand):
    refs = [f"r/{n}" for n in rand.sample(range(20), rand.randint(0, 4))]
    return {ref: shuffled(rand, {"ticket": rand.choice((ref, "r/7")), "size": rand.choice("SML"), "why": text(rand), "ask": rand.random() < 0.5, "risk": "low"}) for ref in refs}


def rate_file(rand):
    idle = shuffled(rand, {"until": rand.randint(0, 9), "tickets": [f"r/{rand.randint(1, 9)}" for _ in range(rand.randint(0, 4))]})
    return shuffled(rand, {"reads": [1.5], "tries": {"r/7": 1}, "idle": idle})


def protected_file(rand):
    def entry():
        found = {"tickets": {f"- u{n}:": f"- u{n}: {text(rand)}" for n in range(rand.randint(0, 3))}, "lines": {"a": text(rand)}, "branch": ["a"]}
        return shuffled(rand, {"repo": "r", "key": "7", "found": shuffled(rand, found)})

    return {f"https://example.test/pr/{n}": entry() for n in rand.sample(range(9), rand.randint(0, 3))}


def box(rand, **more):
    return shuffled(rand, {"kind": rand.choice(("ticket", "gate")), "ref": "r/7", "title": text(rand), "rated": text(rand), **more})


def click_file(rand):
    return box(rand, stop="", card="", command="queue", words=text(rand), said=text(rand), at=rand.randint(0, 9), question=text(rand))


def asked_file(rand):
    return {"boxes": [box(rand, question=text(rand)) for _ in range(rand.randint(0, 3))]}


def note_file(rand):
    return shuffled(rand, {"agent": text(rand) or "a", "session": SESSION, "repo": "r", "ticket": str(rand.randint(1, 99))})


def looks_file(rand):
    return {"looked": rand.random(), "stays": {f"/copies/ticket-{n}": text(rand) for n in range(rand.randint(0, 3))}}


# Each file by its path or the pattern the code reads it by, with what the old code put in it.
FILES = {COPY: copy_file, "sizes.json": sizes_file, "rate.json": rate_file, "protected-files.json": protected_file, CLICK: click_file, ASKED: asked_file, saved_names.COPY_NOTES: note_file, "leftovers.json": looks_file}


def saved_bytes(found):
    return json.dumps(found, indent=2).encode()


# The old code, which read and wrote each file with no table between.


def old_parsed(found):
    return WorkItem(**found["ticket"]), [(str(key), str(said)) for key, said in found["decided"]]


def old_used(saved, work_item):
    used = [asked for asked, entry in saved.items() if entry["ticket"] == work_item]
    if not used:
        return "", ""
    found = [saved.pop(asked) for asked in used]
    return found[-1]["size"], found[-1].get("risk", "")


def old_file_of(kind, ref):
    return f"agent-settings/goes/{kind}-{hashlib.sha256(ref.encode()).hexdigest()[:24]}.json"


def old_sound_note(note):
    return isinstance(note, dict) and all(isinstance(note.get(name), str) and note[name] for name in ("agent", "session", "repo", "ticket")) and not note["ticket"].startswith("-")


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.store = Store(self.tmp / "workshop")
        self.engine = mock.Mock(store=self.store, clock=lambda: 10.0)
        self.run_1 = made()
        self.random = random.Random(1304)

    def put(self, name, data):
        path = self.store.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if isinstance(data, bytes) else saved_bytes(data))
        return path

    def raw(self, name):
        return json.loads((self.store.root / name).read_text(encoding="utf-8"))

    def note(self, found):
        copy = self.tmp / "copy"
        leftovers.note_of(copy).write_bytes(saved_bytes(found))
        return copy


class RoundTrip(Case):
    def test_the_fixed_old_bytes_of_each_file_read_as_work_item_and_go_back_as_they_were(self):
        work_item = {"key": "1", "title": "T", "body": "B", "url": "", "context": "", "bug": False, "design_file": "", "description": None, "requirements_file": ""}
        click = {"kind": "ticket", "ref": "r/7", "title": "T", "rated": "R", "stop": "", "card": "", "command": "queue", "words": "", "said": "Queue r/7", "at": 5.0, "question": "r/7?"}
        cases = [
            (COPY, {"ticket": work_item, "decided": [["6", "Use one table."]]}, lambda read: read["work_item"]["title"]),
            ("sizes.json", {"7": {"ticket": "r/7", "size": "S", "ask": True}}, lambda read: read["7"]["work_item"]),
            ("rate.json", {"reads": [1.0], "idle": {"until": 5.0, "tickets": ["r/7"]}}, lambda read: read["idle"]["work_items"]),
            ("protected-files.json", {"u": {"repo": "r", "key": "7", "found": {"tickets": {"- u:": "- u: T"}}}}, lambda read: read["u"]["found"]["work_items"]),
            (CLICK, click, lambda read: read["kind"] == "work_item"),
            (ASKED, {"boxes": [{"kind": "ticket", "ref": "r/7"}, {"kind": "gate", "ref": "r/8"}]}, lambda read: [one["kind"] for one in read["boxes"]] == ["work_item", "gate"]),
            ("leftovers.json", {"looked": 1.0, "stays": {"/c": "r/7 is still open"}}, lambda read: read["stays"]),
        ]
        for name, content, named in cases:
            with self.subTest(file=name):
                path = self.put(name, content)
                read = work_item_copy.loaded(path.parent) if name == COPY else self.store.read(name)
                self.assertTrue(named(read))
                if name == COPY:
                    work_item_copy.save(self.store, made("1"), work_item_copy.kept(self.store, made("1"), self.fail))
                else:
                    self.store.write(name, read)
                self.assertEqual(path.read_bytes(), saved_bytes(content))

    def test_the_fixed_old_bytes_of_a_note_read_as_work_item_and_the_command_writes_them_again(self):
        content = {"agent": "a", "session": SESSION, "repo": "r", "ticket": "7"}
        self.assertEqual(leftovers._read_note(self.note(content))["work_item"], "7")
        with mock.patch.dict(os.environ, {"HOME": str(self.tmp), "CLAUDE_CODE_SESSION_ID": SESSION}), mock.patch.object(leftovers, "shell"), mock.patch.object(leftovers, "_git_folder", return_value=self.tmp):
            copy = leftovers.make({"repos": {"r": {"path": str(self.tmp)}}}, ["test-copy", "r/7", "main", "a"])
        self.assertEqual(leftovers.note_of(copy).read_bytes(), saved_bytes(content))

    def test_any_file_reads_and_writes_back_as_the_same_bytes(self):
        for name, file in FILES.items():
            for _ in range(ROUNDS):
                content = file(self.random)
                again = saved_names.writer(name)(saved_names.reader(name)(content))
                self.assertEqual(saved_bytes(again), saved_bytes(content), name)


class OldAndNew(Case):
    def test_the_copy_of_a_work_item_is_the_same_bytes_and_reads_the_same(self):
        path = self.store.files(self.run_1) / work_item_copy.FILE
        for _ in range(ROUNDS):
            old = {"ticket": copy_file(self.random)["ticket"], "decided": [[text(self.random), text(self.random)]]}
            path.write_bytes(saved_bytes(old))
            read = work_item_copy.kept(self.store, self.run_1, self.fail)
            self.assertEqual(read, old_parsed(old))
            path.unlink()
            work_item_copy.save(self.store, self.run_1, read)
            self.assertEqual(path.read_bytes(), saved_bytes(old))

    def test_a_saved_size_is_taken_as_before(self):
        for _ in range(ROUNDS):
            old, asked = sizes_file(self.random), self.random.choice(("r/7", f"r/{self.random.randint(0, 19)}"))
            self.put(SIZING, old)
            self.assertEqual(take_suggestion(self.engine, asked), old_used(old, asked))
            self.assertEqual((self.store.root / SIZING).read_bytes(), saved_bytes(old))

    def test_the_waiting_list_of_the_timer_and_the_lines_of_a_pr_read_as_before(self):
        for _ in range(ROUNDS):
            rated, owed = rate_file(self.random), protected_file(self.random)
            self.put(rate.STATE, rated)
            self.put(protected_edit.LISTED, owed)
            self.assertEqual(read_state(self.store, rate.STATE)["idle"]["work_items"], rated["idle"]["tickets"])
            for url, entry in read_state(self.store, protected_edit.LISTED).items():
                found = owed[url]["found"]
                expected = protected_edit.pre_existing.with_lines("Body", found["tickets"])
                self.assertEqual(protected_edit._put("Body", {"work_items": entry["found"]["work_items"]}), expected)

    def test_a_click_is_under_the_same_name_and_reads_the_same(self):
        for _ in range(ROUNDS):
            kind, ref = self.random.choice(("ticket", "gate")), f"r/{text(self.random)}"
            new = "work_item" if kind == "ticket" else kind
            self.assertEqual(question_guard.file_of(new, ref), old_file_of(kind, ref))
            old = click_file(self.random) | {"kind": kind, "ref": ref, "at": 5}
            self.put(old_file_of(kind, ref), old)
            self.assertEqual(question_guard.saved(self.engine, new, ref), old | {"kind": new})

    def test_a_note_passes_or_fails_as_before(self):
        for _ in range(ROUNDS):
            note = note_file(self.random)
            key = self.random.choice(("ticket", "agent", "repo"))
            change = self.random.choice(({}, {key: ""}, {key: 7}, {key: None}, {"ticket": "-7"}))
            note |= change
            if self.random.random() < 0.2:
                del note[key]
            copy = self.note(note)
            if old_sound_note(note):
                self.assertEqual(leftovers._read_note(copy), {"work_item" if name == "ticket" else name: value for name, value in note.items()})
            else:
                with self.assertRaisesRegex(ToolError, "doesn't say which agent, session, repo and work item it is for"):
                    leftovers._read_note(copy)

    def test_each_file_the_new_code_writes_has_the_old_name(self):
        self.store.write(rate.STATE, {"idle": {"until": 1, "work_items": ["r/7"]}})
        self.assertEqual(self.raw(rate.STATE)["idle"]["tickets"], ["r/7"])
        work_item_copy.save(self.store, self.run_1, (WorkItem("1", "T", "B"), []))
        self.assertEqual(self.raw(COPY)["ticket"]["title"], "T")
        self.engine.tools.pr_state.side_effect = ToolError("GitHub is down")
        self.store.save(self.run_1)
        self.run_1.pr = "u"
        with mock.patch.object(protected_edit.pre_existing, "lines", return_value={"- u:": "- u: T"}), mock.patch.object(protected_edit, "_approved", return_value={}):
            protected_edit.list_files(self.engine, self.run_1)
        self.assertEqual(self.raw(protected_edit.LISTED)["u"]["found"]["tickets"], {"- u:": "- u: T"})

    def test_the_timer_passes_over_a_work_item_it_saved_as_idle(self):
        cfg = {"repos": {"r": {}}}
        self.put(rate.STATE, {"idle": {"until": 99, "tickets": ["r/7"]}})
        self.put("snapshot.json", {"repos": {"r": {"items": [{"key": "7", "unrated": True}]}}})
        with mock.patch.object(rate, "SNAPSHOT", "snapshot.json"), mock.patch.object(rate, "being_prepared", return_value=False), mock.patch.object(rate, "running", return_value=[]), mock.patch.object(rate, "on_its_own") as started:
            self.engine.throttle.hold_new.return_value = False
            rate.tick_last(self.engine, cfg, self.store.root)
            started.assert_not_called()
            self.put(rate.STATE, {"idle": {"until": 99, "tickets": []}})
            rate.tick_last(self.engine, cfg, self.store.root)
            started.assert_called_once_with("rate")


class Sizes(test_launch.Sized):
    def test_a_board_opened_before_the_update_reads_a_size_the_new_command_saved(self):
        self.engine.tools.claude.return_value = test_launch.SizingAWorkItem.ANSWER
        with contextlib.redirect_stdout(io.StringIO()):
            cli.size_work_item(self.engine, self.CFG, "r/7", self.root)
        entry = json.loads((self.root / SIZING).read_text(encoding="utf-8"))["r/7"]
        self.assertEqual((entry["ticket"], "work_item" in entry), ("r/7", False))

    def test_a_size_the_old_code_saved_asks_about_its_work_item(self):
        (self.root / SIZING).write_bytes(saved_bytes({"r/7": {"ticket": "r/7", "size": "S", "why": "Why.", "label": False, "ask": True}}))
        board = Board(mock.Mock(store=self.engine.store), {"repos": {}}, lambda: 0.0)
        board.ask_size("r/7")
        self.assertEqual(board.asking.key, "r/7")


class Clicks(test_principal_box.Box):
    def old_click(self):
        """The click on r/7 as the old code saved it, made from the one the box saves now."""
        self.click(self.work_item(), "Queue r/7")
        [path] = self.files()
        click = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual((path.name.split("-")[0], click["kind"]), ("ticket", "ticket"))
        path.write_bytes(saved_bytes(click))
        return path, path.read_bytes()

    def test_a_click_the_old_code_saved_queues_once(self):
        self.save("9", stands="working")
        path, data = self.old_click()
        self.now += test_principal_box.DAY - 1
        self.assertEqual(self.queue(), "Queued r/7.")
        self.assertFalse(path.exists())
        self.source.held = ["size-l", "risk-high"]
        self.refuses()

    def test_a_click_counts_once_however_often_it_is_used(self):
        engine = mock.Mock(store=self.store, clock=lambda: self.now)
        rand = random.Random(1304)
        for n in range(ROUNDS):
            kind, ref = rand.choice(("ticket", "gate")), f"r/{n}"
            named = "work_item" if kind == "ticket" else kind
            path = self.store.root / old_file_of(kind, ref)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(saved_bytes(click_file(rand) | {"kind": kind, "ref": ref, "at": self.now}))
            click = question_guard.saved(engine, named, ref)
            with question_guard.using(engine, [click]):
                pass
            self.assertEqual(question_guard.saved(engine, named, ref), {})
            with self.assertRaisesRegex(ToolError, "was used already"), question_guard.using(engine, [click]):
                pass

    def test_a_box_the_old_code_noted_saves_one_click_however_often_its_answer_comes(self):
        self.assertEqual(self.ask(self.work_item()), "")
        [noted] = self.files()
        content = json.loads(noted.read_text(encoding="utf-8"))
        self.assertEqual([one["kind"] for one in content["boxes"]], ["ticket"])
        answer = {content["boxes"][0]["question"]: "Queue r/7"}
        self.assertIn("is saved", self.answer(answer))
        self.assertEqual(self.answer(answer), "")
        self.assertEqual(len(self.files()), 1)


class Copies(test_leftovers.TestCopies):
    locals().update(dict.fromkeys((name for name in dir(test_leftovers.TestCopies) if name.startswith("test_"))))  # its tests run in their own file

    def test_a_copy_with_a_note_the_old_code_wrote_goes(self):
        copy = self.copy()
        leftovers.note_of(copy).write_bytes(saved_bytes({"agent": "merge checker", "session": SESSION, "repo": "r", "ticket": "7"}))
        self.session(copy)
        self.assert_goes(copy)


class OddFiles(Case):
    def test_a_missing_cut_off_or_misshapen_copy_costs_one_read_of_its_source(self):
        path = self.store.files(self.run_1) / work_item_copy.FILE
        read = (WorkItem("1", "T", "B"), [])
        for found in (None, "{", "[]", "{}", '"ticket"', '{"ticket": 1}', '{"ticket": {"key": "1"}, "decided": []}', '{"tickets": {}}'):
            with self.subTest(found=found):
                path.unlink(missing_ok=True)
                if found is not None:
                    path.write_text(found, encoding="utf-8")
                with mock.patch.object(work_item_copy, "live", return_value=read) as live:
                    self.assertEqual([work_item_copy.kept(self.store, self.run_1, mock.Mock()) for _ in range(2)], [read, read])
                self.assertEqual(live.call_count, 1)
                self.assertEqual(sorted(self.raw(COPY)), ["decided", "ticket"])

    def test_the_value_under_the_old_name_wins_where_an_entry_holds_both(self):
        cases = [
            (COPY, lambda both: both, lambda read: read["work_item"]),
            ("sizes.json", lambda both: {"7": both}, lambda read: read["7"]["work_item"]),
            ("rate.json", lambda both: {"idle": {"tickets": both["ticket"], "work_items": both["work_item"]}}, lambda read: read["idle"]["work_items"]),
            ("protected-files.json", lambda both: {"u": {"found": {"tickets": both["ticket"], "work_items": both["work_item"]}}}, lambda read: read["u"]["found"]["work_items"]),
            (saved_names.COPY_NOTES, lambda both: both, lambda read: read["work_item"]),
        ]
        for name, shaped, value in cases:
            for both in ({"ticket": "old", "work_item": "new"}, {"work_item": "new", "ticket": "old"}):
                with self.subTest(file=name, first=next(iter(both))):
                    self.assertEqual(value(saved_names.reader(name)(shaped(both))), "old")


if __name__ == "__main__":
    unittest.main()

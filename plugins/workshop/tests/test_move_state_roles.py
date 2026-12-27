"""The files of the Operator and the Principal in a move to format 3, and the `[lead]` table it names. docs/reference/run-files.md, How a file gets its row."""

import isolation  # noqa: F401
import json
import os
import random
import re
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

import test_move_state_format_3 as three

move_state = three.move_state
RUN = "runs/shop--K-1"
FILES = {f"{RUN}/lead.json": f"{RUN}/operator.json", "lead-proposals.json": "operator-proposals.json", "lead-cost.json": "principal-cost.json", "wait-lead.json": "wait-principal.json"}
FOLDER = ("lead/CLAUDE.md", "lead/.claude/settings.flag.json", "lead/r--7/CLAUDE.md")
MOVES = FILES | {name: name.replace("lead", "principal", 1) for name in FOLDER}


class Roles(three.Format3):
    def setUp(self):
        super().setUp()
        for patch in (three.shipped(), *(mock.patch.object(os, name, lambda *_: None) for name in ("sync", "fsync"))):
            patch.start()
            self.addCleanup(patch.stop)

    def roles(self):
        """A state in format 2 with each of the files, and gives it as it is."""
        self.fresh()
        self.run_2()
        self.write(three.LOG, [three.NO, three.SENT, three.event("ran")])
        self.write(f"{RUN}/answers.md", f"See {self.at('lead.json')} and lead.json\n")
        self.write(f"{RUN}/lead.json", {"question": "Why?", "retried": []})
        self.write("lead-proposals.json", {"looked": 1.0, "proposals": []})
        self.write("lead-cost.json", {"at": 1.0, "seen": ["a"]})
        self.write("wait-lead.json", {"read": 2, "told": {}})
        for name in FOLDER:
            self.write(name, f"{name}\n")
        return self.snap()

    def left(self):
        """The state with no half-written file, as a cut-off can leave one."""
        return {name: one for name, one in self.snap().items() if not name.endswith(move_state.SPARE)}


class Moves(Roles):
    def test_with_no_flag_it_lists_each_one_and_writes_nothing(self):
        before = self.roles()
        code, out = self.main()
        self.assertEqual(code, 0, out)
        for old, new in (*FILES.items(), ("lead/", "principal/")):
            self.assertIn(f"\n{old} -> {new}\n", out)
        self.assertEqual(self.snap(), before)

    def test_apply_moves_each_one_a_second_apply_changes_nothing_and_an_undo_gives_all_back(self):
        before = self.roles()
        said = int(re.search(r"Would change (\d+) files", self.main()[1])[1])
        self.assertIn(f"Moved {said} files", self.apply())
        moved = self.snap()
        self.assertEqual({name for name in (*MOVES, "lead") if (self.root / name).exists()}, set())
        for old, new in MOVES.items():
            if old != "wait-lead.json":
                self.assertEqual(moved[new][0], before[old][0], new)
        self.assertEqual(self.read("wait-principal.json"), {"read": 1, "told": {}})  # the two lines of a no became one
        self.assertEqual((self.root / RUN / "answers.md").read_text(), f"See {self.at('operator.json')} and lead.json\n")
        self.apply()
        self.assertEqual(self.snap(), moved)
        self.assertIn("Put back: principal/ -> lead/", self.undo())
        self.assertEqual(self.snap(), before)

    def test_a_state_with_none_of_them_moves_and_undoes(self):
        self.run_2()
        before = self.snap()
        self.assertNotIn("principal", self.main()[1])
        self.apply()
        self.assertFalse((self.root / "principal").exists())
        self.undo()
        self.assertEqual(self.snap(), before)

    def test_a_new_name_that_is_there_already_stops_it(self):
        for old, new in FILES.items():
            self.roles()
            self.write(new, {"read": 0})
            self.refused(f"{old} -> {new}: {new} is already there", "Nothing is written.")
        for has_old in (True, False):
            self.roles()
            if not has_old:
                (self.root / "lead").rename(self.root / "elsewhere")
            self.write("principal/CLAUDE.md", "mine\n")
            self.refused("lead/ -> principal/: principal is already there", "Nothing is written.")

    def test_a_link_or_a_file_in_place_of_the_folder_stops_it(self):
        self.roles()
        (self.root / "lead").rename(self.temp / "away")
        (self.root / "lead").symlink_to(self.temp / "away")
        self.refused("lead: can't be moved: it's no plain folder")
        (self.root / "lead").unlink()
        self.write("lead", "text")
        self.refused("lead: can't be moved: it's no plain folder")

    def test_one_cut_off_at_any_change_of_a_name_can_be_finished_or_undone(self):
        self.roles()
        writes = self.cut(None, "--apply")
        self.assertIn(self.root / "principal", writes)
        whole = {name: re.sub(rb"/state\d+/", b"/", data) for name, data in self.moved_tree().items()}
        for stop in range(len(writes)):
            for finish in (True, False):
                before = self.roles()
                self.assertIsNone(self.cut(stop, "--apply"))
                (backup,) = self.root.glob("before-move-*")
                if finish:
                    self.apply()
                    self.assertEqual({name: re.sub(rb"/state\d+/", b"/", data) for name, data in self.moved_tree().items()}, whole, stop)
                self.undo(backup)
                self.assertEqual(self.left(), before, (stop, finish))


class Undoes(Roles):
    def test_one_cut_off_at_any_change_of_a_name_can_be_finished(self):
        self.roles()
        self.apply()
        for stop in range(len(self.cut(None, "--undo", str(self.last()), "--apply"))):
            before = self.roles()
            self.apply()
            backup = self.last()
            self.assertIsNone(self.cut(stop, "--undo", str(backup), "--apply"))
            self.undo(backup)
            self.assertEqual(self.left(), before, stop)

    def test_what_came_into_the_folder_since_goes_back_with_it(self):
        self.roles()
        self.apply()
        self.write("principal/new.md", "since\n")
        self.undo()
        self.assertEqual((self.root / "lead/new.md").read_text(), "since\n")
        self.assertFalse((self.root / "principal").exists())

    def test_a_folder_under_both_names_or_a_link_stops_it(self):
        self.roles()
        self.apply()
        self.write("lead/CLAUDE.md", "an older workshop wrote it\n")
        self.stops("principal/ -> lead/: both are there", "Nothing is written.")
        (self.root / "lead/CLAUDE.md").unlink()
        (self.root / "lead").rmdir()
        (self.root / "principal").rename(self.temp / "away")
        (self.root / "principal").symlink_to(self.temp / "away")
        self.stops("principal/ -> lead/: principal is a link", "Nothing is written.")

    def test_a_count_used_since_and_one_under_the_old_name_are_both_kept(self):
        self.roles()
        self.apply()
        self.write("wait-principal.json", {"read": 2, "told": {"x": 1}})
        self.write("wait-lead.json", {"read": 9})
        self.undo()
        self.assertEqual(self.read("wait-lead.json"), {"read": 3, "told": {"x": 1}})
        self.assertFalse((self.root / "wait-principal.json").exists())
        self.assertEqual({name: json.loads(data) for name, data in self.split()[1].items()}, {"wait-principal.json": {"read": 2, "told": {"x": 1}}, "wait-lead.json": {"read": 9}})

    def test_a_file_made_since_under_a_new_name_is_saved_and_goes_so_a_later_move_can_run(self):
        for old, new in FILES.items():
            self.roles()
            (self.root / old).unlink()
            before = self.snap()
            self.apply()
            self.write(new, {"read": 2})
            self.undo()
            found, saved = self.split()
            self.assertEqual((found, saved), (before, {new: json.dumps({"read": 2}, indent=2).encode()}), new)

    def test_a_wait_with_no_log_beside_it_moves_and_undoes(self):
        self.write("wait-lead.json", {"read": 4})
        before = self.snap()
        self.apply()
        self.assertEqual(self.read("wait-principal.json"), {"read": 4})
        self.undo()
        self.assertEqual(self.snap(), before)

    def test_a_list_that_moves_another_folder_is_refused(self):
        self.roles()
        self.apply()
        at = self.last() / move_state.LIST
        listed = json.loads(at.read_text())
        for folders in ({"runs": "principal"}, {"lead": "../principal"}, {"lead": 1}, {"lead": ""}):
            at.write_text(json.dumps(listed | {"folders": folders}))
            self.stops("`folders` holds what no move writes", "Nothing is written.")

    def test_a_list_with_a_wrong_name_for_the_rules_of_agents_is_refused(self):
        """An undo builds the deny rules of agents from these names."""
        self.roles()
        self.write("agent-settings/builder.json", {"permissions": {"deny": ["Edit(~/.local/state/workshop/lead/**)", "Edit(~/.local/state/workshop/runs/*/ticket.json)"]}})
        self.apply()
        at = self.last() / move_state.LIST
        listed = json.loads(at.read_text())
        self.assertEqual({"lead", "ticket.json"} - {*listed["guarded"]}, set())
        for guarded in ({"../ticket.json": "work-item.json"}, {"": "principal"}, *({"lead": new} for new in ("../principal", "a/b", "*", "", 1, None))):
            with self.subTest(guarded):
                at.write_text(json.dumps(listed | {"guarded": guarded}))
                self.stops("`guarded` holds what is no name of a file or folder", "Nothing is written.")


class Rules(Roles):
    """Each rule on states made from a fixed seed, with the shipped rows."""

    TOP = tuple(old for old in FILES if "/" not in old)
    WORDS = ("lead", "principal", "lead.json", "operator.json", "ticket", "work_item", "read", "caf\u00e9", "")

    def value(self, deep=3):
        pick = self.rand.choice
        if not deep or self.rand.random() < 0.3:
            return pick([*self.WORDS, 0, 1.5, None, True, [], {}])
        return self.held(deep) if self.rand.random() < 0.6 else [self.value(deep - 1) for _ in range(self.rand.randint(1, 3))]

    def held(self, deep=3):
        return {word: self.value(deep - 1) for word in self.rand.sample(self.WORDS, self.rand.randint(0, 4))}

    def start(self, seed):
        """Any of the files and the folder, or none, beside runs and a log with pairs. Gives the old names that are there."""
        self.fresh()
        self.rand = random.Random(seed)
        pick, there = self.rand.choice, []
        log = [pick([three.NO, three.SENT, three.SENT, three.event("ran"), three.event("ready")]) | {"n": n} for n in range(self.rand.randint(0, 12))]
        if log:
            self.write(three.LOG, log)
        for key in self.rand.sample(["K-1", "K-2", "lead"], self.rand.randint(1, 3)):
            self.run_2(key)
            folder = f"runs/shop--{key}"
            if pick([True, True, False]):
                there.append(f"{folder}/lead.json")
                self.write(there[-1], self.held())
            self.write(f"{folder}/answers.md", " ".join(pick([f"{self.root}/{folder}/lead.json", "lead.json", f"{self.root}/lead/CLAUDE.md", "text"]) for _ in range(4)) + "\n")
        for name in self.TOP:
            if pick([True, True, False]):
                there.append(name)
                self.write(name, self.held() | ({"read": self.rand.randint(0, len(log))} if name == "wait-lead.json" else {}))
        if pick([True, True, False]):
            there.append("lead")
            (self.root / "lead" / "empty").mkdir(parents=True)
            for _ in range(self.rand.randint(0, 6)):
                name = "/".join(["lead", *self.rand.choices(["lead", "r--7", ".claude"], k=self.rand.randint(0, 3)), pick(["CLAUDE.md", "lead.json", "wait-lead.json", "ticket.json", "settings.local.json"])])
                self.write(name, pick(["", "lead\n", f"{self.root}/lead/x\n", json.dumps(self.held())]))
        for path in self.root.rglob("*"):
            if path.is_file():
                path.chmod(pick([0o600, 0o644, 0o755]))
                os.utime(path, ns=(5, self.rand.randint(10**18, 17 * 10**17)))
        return there

    def whole(self):
        """Each file with its bytes, mode and time, and each folder, as a move takes an empty one along."""
        return self.snap(), {str(path.relative_to(self.root)) for path in self.root.rglob("*") if path.is_dir() and not str(path.relative_to(self.root)).startswith(move_state.BACKUP)}

    def test_a_move_then_an_undo_always_gives_all_back_and_a_second_apply_changes_nothing(self):
        names, moves = {Path(old).name: Path(new).name for old, new in FILES.items()} | {"lead": "principal"}, Counter()
        for seed in range(120):
            there = self.start(seed)
            before = self.whole()
            self.assertEqual(self.main()[0], 0, seed)
            self.assertEqual(self.whole(), before, seed)
            self.apply()
            once = self.whole()
            self.assertEqual([old for old in there if (self.root / old).exists()], [], seed)
            for old in there:
                new = str(Path(old).with_name(names[Path(old).name]))
                moves[Path(new).name] += 1
                self.assertTrue((self.root / new).exists(), (seed, new))
                if old != "wait-lead.json":  # its count goes by the lines of the log, which a move can make fewer
                    self.assertEqual({name.removeprefix(new): one[0] for name, one in once[0].items() if name == new or name.startswith(f"{new}/")}, {name.removeprefix(old): one[0] for name, one in before[0].items() if name == old or name.startswith(f"{old}/")}, (seed, new))
            self.apply()
            self.assertEqual(self.whole(), once, seed)
            self.undo()
            self.assertEqual(self.whole(), before, seed)
        self.assertEqual(set(moves), set(names.values()))
        self.assertGreater(min(moves.values()), 50, moves)


class OldTable(Roles):
    def said(self, text):
        path = self.temp / "home/.config/workshop/config.toml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        out = self.main()[1]
        self.assertNotIn("s3cret", out)
        self.assertNotIn("\n\n", out)
        return re.findall(rf"^Change by hand: {re.escape(str(path))}: (.*)$", out, re.MULTILINE)

    def test_each_key_is_printed_with_its_new_table_and_no_value(self):
        for key, table in move_state.load(move_state.TABLES)["role_keys"].items():
            self.assertEqual(self.said(f'[lead]\n{key} = "s3cret"\n'), [f"`lead.{key}` becomes `{table}.{key}`"])
        for text in ('lead.name = "s3cret"\n', 'lead = { name = "s3cret" }\n', '["lead"]\n"name" = "s3cret"\n'):
            self.assertEqual(self.said(text), ["`lead.name` becomes `principal.name`"], text)

    def test_an_old_table_with_no_known_key_is_printed_with_both_new_ones(self):
        self.assertEqual(self.said('[lead]\nother = "s3cret"\n'), ["`[lead]` becomes `[operator]` or `[principal]`"])

    def test_the_new_tables_and_a_broken_file_print_nothing(self):
        for text in ('[operator]\nmodel = "s3cret"\n[principal]\nname = "s3cret"\n', "lead = 1\n", '# [lead]\n# name = "s3cret"\n', '[lead\nname = "s3cret"\n', '[[publishers]]\nname = "s3cret"\nlead = true\n'):
            self.assertEqual(self.said(text), [], text)


if __name__ == "__main__":
    unittest.main()

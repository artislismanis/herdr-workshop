import isolation  # noqa: F401
import json
import unittest
from unittest import mock

import test_move_state as base

move_state = base.move_state


class Backup(base.State):
    def setUp(self):
        super().setUp()
        self.small()
        self.elsewhere = self.temp / "elsewhere"
        self.elsewhere.mkdir()

    def outside(self):
        return {str(path.relative_to(self.elsewhere)): path.read_bytes() for path in self.elsewhere.rglob("*") if path.is_file()}

    def test_a_move_writes_nothing_through_a_backup_that_is_a_link(self):
        (self.root / f"{move_state.BACKUP}x").symlink_to(self.elsewhere)
        self.main("--apply")
        self.assertEqual(self.outside(), {})

    def test_the_list_of_a_cut_off_move_never_leads_it_out_of_the_state_folder(self):
        backup, text = self.root / f"{move_state.BACKUP}x", b"Plain.\n"
        old, new = "../../elsewhere/old.md", "../../elsewhere/new.md"
        (self.elsewhere / "old.md").write_bytes(text)
        move_state.put(backup / old, text)
        entry = move_state.listed(old, new, text, text, move_state.MID_FORMAT)
        found = {"format": move_state.NEW_FORMAT, "from": move_state.MID_FORMAT, "merged": [], "others": [], "files": [entry], "kept": [], "events_size": 0, "moved_sha256": ""}
        move_state.put(backup / move_state.LIST, json.dumps(found).encode())
        before = self.outside()
        self.main("--apply")
        self.assertEqual(self.outside(), before)

    def test_a_move_writes_nothing_through_a_link_inside_a_backup(self):
        (self.root / f"{move_state.BACKUP}x").mkdir()
        (self.root / f"{move_state.BACKUP}x/runs").symlink_to(self.elsewhere)
        self.refused("it or its folder is a link")
        self.assertEqual(self.main()[0], 1)
        self.assertEqual(self.outside(), {})

    def test_a_cut_off_move_never_ends_through_a_run_folder_that_became_a_link(self):
        with mock.patch.object(move_state, "finish", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.main("--apply")
        run = self.root / "runs/shop--K-1"
        run.rename(self.elsewhere / "run")
        run.symlink_to(self.elsewhere / "run")
        before = self.outside()
        code, out = self.main("--apply")
        self.assertEqual((code, self.outside()), (1, before), out)

    def test_an_undo_saves_nothing_through_a_link_inside_its_folder(self):
        self.apply()
        self.write("runs/shop--K-1/build-1.md", "Changed.\n")
        backup = self.backup()
        after = self.root / backup.name.replace(move_state.BACKUP, move_state.AFTER)
        after.mkdir()
        (after / "runs").symlink_to(self.elsewhere)
        before = self.tree()
        code, out = self.main("--undo", backup.name, "--apply")
        self.assertEqual((code, self.outside(), self.tree()), (1, {}, before), out)


if __name__ == "__main__":
    unittest.main()

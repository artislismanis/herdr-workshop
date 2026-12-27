"""`workshop wait` keeps a count of the log lines it has read. A move that merges two lines, and its undo, leave that count right."""

import isolation  # noqa: F401
import contextlib
import io
import unittest
from types import SimpleNamespace
from unittest import mock

import test_move_state as base
from workshop import saved_names
from workshop.features import principal_wait
from workshop.store import Store

WAIT = "wait-principal.json"  # in the code, and on disk after a move


class Quiet(Exception):
    """The wait found nothing to tell, and would sleep."""


class WaitPlace(base.State):
    def setUp(self):
        super().setUp()
        self.now = 1_800_000_000

        def sleep(_):
            raise Quiet

        for patch in (mock.patch.object(principal_wait, "time", SimpleNamespace(sleep=sleep)), mock.patch.object(principal_wait, "looked", lambda *_: []), mock.patch.object(principal_wait, "full", lambda *_: [])):
            patch.start()
            self.addCleanup(patch.stop)

    def red(self, n):
        """An event that a wait tells the Principal, whatever state a run is in."""
        return base.event("base_red", key=f"K-{n}", pr=f"pr-{n}", checks=["unit"])

    def log(self, *events):
        self.write("events.jsonl", [*self.read("events.jsonl"), *events] if (self.root / "events.jsonl").exists() else list(events))

    def wait(self, moved=False):
        """What the next wait tells, a day after the last one. After a move it runs with no rows, as the code that reads format 3 has none."""
        self.now += 86_400
        with mock.patch.object(saved_names, "ROWS", () if moved else saved_names.ROWS), contextlib.redirect_stdout(io.StringIO()) as out, contextlib.suppress(Quiet):
            principal_wait.wait(SimpleNamespace(store=Store(self.root), clock=lambda: self.now), {}, "", WAIT)
        return out.getvalue()

    def told_all(self):
        """A log with a pair, which a wait has read to its end."""
        self.log(base.event("rejected", note="No.", by="person"), base.event("sent_to", step="build", by="board", sender="qa", verdict="REJECTED", who=""), self.red(1))
        self.write("wait-lead.json", {"read": 3, "looked": 0, "told": {}})
        self.assertEqual(self.wait(), "")

    def test_an_event_logged_after_the_move_is_told(self):
        self.told_all()
        self.apply()
        self.log(self.red(2))
        self.assertIn("pr-2", self.wait(moved=True))

    def test_an_event_told_before_the_undo_is_not_told_again(self):
        self.told_all()
        self.apply()
        self.assertEqual(self.wait(moved=True), "")
        code, out = self.main("--undo", str(self.backup()), "--apply")
        self.assertEqual(code, 0, out)
        self.assertNotIn("pr-1", self.wait())


if __name__ == "__main__":
    unittest.main()

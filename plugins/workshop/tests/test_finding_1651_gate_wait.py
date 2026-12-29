import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import stats  # noqa: E402


def event(minute, kind, **fields):
    return {"at": f"2026-12-20T10:{minute:02d}:00+00:00", "type": kind, "repo": "a", "key": "A-1", "step": "tasks-ok", **fields}


class WaitThatEndsAtAGate(unittest.TestCase):
    def test_the_wait_ends_as_the_run_stops_at_a_gate(self):
        log = [
            event(0, "files_held", reason="one"),
            event(6, "held", held_as="wait", reason="Are these the right tasks to build?"),
            event(36, "intervened", what="approve"),
            event(36, "step", state="done", verdict="APPROVED"),
        ]
        self.assertEqual(stats.stats_data(log)["file_waits"], {"waits": 1, "hours": 0.1, "by_hand": 0, "open": 0})


if __name__ == "__main__":
    unittest.main()

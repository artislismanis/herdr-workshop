"""The key of a work item from a repo with several sources, such as `gh:12`, holds a number that is no count."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_principal_wait as waits  # noqa: E402
from test_focus import NOW  # noqa: E402


class SourceKeys(waits.Wait):
    def shows(self, *lines):
        """Puts these lines in the next looks, and says what of them wakes a chat within 40 minutes."""
        self.fake = [(check, text, False) for check, text in lines]
        self.ended = getattr(self, "ended", 0) + 1
        end = f"end{self.ended}"
        self.later(40, lambda: self.waiting(end))
        said = []
        while not (out := self.wait()).startswith(f"r/{end} waits"):
            said += out.splitlines()
        return said

    def back(self, key, times):
        return ("send_backs", f"r/{key} was sent back {times} times: ship it")

    def test_a_run_sent_back_wakes_at_the_third_time(self):
        self.store.write("wait-principal.json", {})
        self.now, self.after = NOW, {}
        self.shows(self.back("gh:12", 2))
        self.assertEqual(self.shows(self.back("gh:12", 3)), [self.back("gh:12", 3)[1]])

    def test_a_second_run_is_a_new_line(self):
        self.shows(self.back("gh:12", 2))
        self.assertEqual(self.shows(self.back("gh:12", 2), self.back("gh:13", 2)), [self.back("gh:13", 2)[1]])

    def test_a_standing_growing_line_of_two_runs_wakes_nobody_again(self):
        lines = [("growing", f"r/gh:{key}: ai-review sent it back with 7 blocking faults") for key in (10, 9)]
        self.shows(*lines)
        self.assertEqual(self.shows(*lines), [])


if __name__ == "__main__":
    unittest.main()

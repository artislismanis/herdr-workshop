"""A line of a change such as `port:80 not 443` gives no go and takes none back, so `send back` keeps it. features/typed_go.md."""

import isolation  # noqa: F401
import unittest

import test_typed_go as base


class WordAndColon(base.Typed):
    def test_a_setting_in_a_later_line_stays_part_of_the_change(self):
        for line in ("port:80 not 443", "timeout:30, not 60", "not localhost:8080"):
            with self.subTest(line):
                self.gate()
                said = self.type(f"send back #1: fix the config\n{line}")
                self.assertNotIn("reads as a go of its own", said)
                self.assertEqual(self.line(said), ["send-to", "r/1", f"fix the config\n{line}"])
                self.type("no #1")

    def test_a_no_in_a_later_line_still_stops_the_go(self):
        self.gate()
        for line in ("don't approve 2", "no:2", "don't approve #2"):
            with self.subTest(line):
                self.assertIn("reads as a go of its own", self.type(f"send back #1: fix the config\n{line}"))


if __name__ == "__main__":
    unittest.main()

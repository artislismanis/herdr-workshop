"""A no in a text block of its own beside a message from a teammate ends the go, as a no on a line of its own does. features/typed_go.md, Who can end a go."""

import isolation  # noqa: F401
import unittest

import test_decision_number_go as base
from test_no_after_a_go import NO, marked, teammate
from test_typed_go import user


def in_blocks(*texts):
    """What Claude Code makes of waiting messages where one of them isn't plain text, such as one with an image."""
    return [{"type": "text", "text": text} for text in texts]


def between_turns(*texts):
    return user(in_blocks(*texts), None)


def in_a_turn(*texts):
    line = marked("")
    line["attachment"]["prompt"] = in_blocks(*texts)
    return line


class NoInABlock(base.Decisions):
    def test_a_no_in_a_block_after_a_message_from_a_teammate_ends_a_go_and_a_click(self):
        gives = {"a typed go": lambda: self.type("queue #7"), "a click": lambda: self.click(self.work_item(), "Queue r/7")}
        for way, give in gives.items():
            for line in (between_turns, in_a_turn):
                with self.subTest(way=way, line=line.__name__):
                    self.forget()
                    give()
                    self.write(line(teammate("The report is done."), "no #7"))
                    code, _, err = self.run_main("queue", "r/7")
                    self.assertNotEqual(code, 0)
                    self.assertIn(NO, err)

    def test_a_message_from_a_teammate_in_a_block_alone_leaves_the_go(self):
        for line in (between_turns, in_a_turn):
            with self.subTest(line=line.__name__):
                self.forget()
                self.type("queue #7")
                self.write(line(teammate("no #7")))
                code, _, err = self.run_main("queue", "r/7")
                self.assertEqual(code, 0, err)


if __name__ == "__main__":
    unittest.main()

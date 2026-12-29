"""The popup of your go prints no control character out of a draft, so none can hide words that go out."""

import isolation  # noqa: F401
import io
import json
import unicodedata
import unittest
from contextlib import redirect_stdout

import test_engine_reviews as reviews
from cli_patch import cli_patch
from workshop.finishing import finish_reply

HIDES = {"carriage return": "\r", "erase line": "\x1b[2K", "hidden text": "\x1b[8m", "right to left": "\u202e"}


class PopupControls(unittest.TestCase):
    URL, BRIEF = reviews.Replies.URL, reviews.Replies.BRIEF
    setUp, start, finished, answer = reviews.Replies.setUp, reviews.Replies.start, reviews.Replies.finished, reviews.Replies.answer

    def shown(self, reply, body="Body"):
        run = self.finished(json.dumps([{"comment": 12, "about": "a.py:1", "reply": "Fixed"} | reply]))
        (self.engine.store.files(run) / "pr-body.md").write_text(body, encoding="utf-8")
        out = io.StringIO()
        with redirect_stdout(out), cli_patch("pick", lambda: "n"):
            self.assertEqual(finish_reply(self.engine, run, run.worktree, self.root), 0)
        return out.getvalue()

    def controls(self, said):
        return [f"U+{ord(c):04X}" for c in said if c not in "\n\t" and unicodedata.category(c) in ("Cc", "Cf")]

    def test_no_control_character_of_a_draft_reaches_the_terminal(self):
        for name, code in HIDES.items():
            words = f"Unseen words{code}Fixed, thanks."
            for part, draft in (("reply", ({"reply": words},)), ("about", ({"about": words},)), ("description", ({}, words))):
                with self.subTest(name=name, part=part):
                    self.setUp()
                    self.assertEqual(self.controls(self.shown(*draft)), [])

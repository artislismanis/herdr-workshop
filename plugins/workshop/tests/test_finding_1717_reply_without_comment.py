"""A drafted reply with no `comment` key shows in the popup of your go."""

import isolation  # noqa: F401
import io
import unittest
from contextlib import redirect_stdout

import test_engine_reviews as reviews
from cli_patch import cli_patch
from workshop.finishing import finish_reply


class NoCommentKey(unittest.TestCase):
    URL, BRIEF = reviews.Replies.URL, reviews.Replies.BRIEF
    setUp, start, finished, answer = reviews.Replies.setUp, reviews.Replies.start, reviews.Replies.finished, reviews.Replies.answer

    def test_a_reply_with_no_comment_key_shows_in_the_popup(self):
        run = self.finished('[{"reply": "Thanks"}]')
        out = io.StringIO()
        with redirect_stdout(out), cli_patch("pick", lambda: "n"):
            self.assertEqual(finish_reply(self.engine, run, run.worktree, self.root), 0)
        self.assertIn("Thanks", out.getvalue())

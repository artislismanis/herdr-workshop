"""A `workshop resume` from the chat of the Principal is logged as its choice: features/fresh_read.md."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_fresh_read
from workshop.engine import Engine


class Resume(test_fresh_read.AtTheCommandLine):
    test_a_drop_from_the_chat_of_the_principal_is_refused = None
    test_the_answer_to_a_question_is_logged_with_the_runs_it_names = None

    def test_the_choice_is_logged_as_the_principals(self):
        run = self.store.load("r", "1")
        run.fresh_read = {"state": "ran", "count": 3}
        self.store.save(run)
        with mock.patch.object(Engine, "advance", lambda engine, run: run):
            self.run_main("resume", "r/1")
        self.assertEqual([e["by"] for e in self.store.history() if e["type"] == "fresh_read_chosen"], ["principal"])


if __name__ == "__main__":
    unittest.main()

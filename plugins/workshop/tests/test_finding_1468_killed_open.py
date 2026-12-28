"""A job can be killed once the draft is open and before the run is saved."""

import isolation  # noqa: F401
import unittest

from test_early_pr import GREEN, PASS, READY, Early
from workshop.engine_base import CI_SETTLE


class KilledOpen(Early):
    def test_words_on_the_draft_stay_after_a_kill_as_it_opens(self):
        self.begin(commands={"ci": "start it"})
        self.tools.ci = GREEN
        start = self.tools.start_ci

        def killed(*args):
            self.tools.start_ci = start
            raise KeyboardInterrupt

        self.tools.start_ci = killed
        with self.assertRaises(KeyboardInterrupt):
            self.says("build")
        self.engine = self.fresh_engine()
        self.engine._same_premise = lambda *_: False
        self.run_ = self.engine.store.load("repo", "DE-1")
        self.later()
        self.now += CI_SETTLE + 1
        self.tools.body += "\n\nAsk Kim before the merge."
        self.says("ai-review", PASS)
        self.says("pr-text", READY)
        self.assertIn("Ask Kim before the merge.", self.tools.body)


if __name__ == "__main__":
    unittest.main()

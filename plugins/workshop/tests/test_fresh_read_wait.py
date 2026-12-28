"""`workshop wait` gives the advice of a fresh read after a denied command too: features/fresh_read.md."""

import isolation  # noqa: F401
import unittest

from workshop.features import principal_wait
from test_fresh_read import Reading


class Wait(Reading):
    def test_the_advice_and_the_path_come_after_a_denied_command(self):
        self.sent(3)
        self.tools.denied_text = {"call-1": "git push --force"}
        self.tools.denials = [("call-1", "Bash", "bash_rule")]
        self.answer()
        run = self.tick()
        (event,) = [e for e in self.events("stop") if e.get("reason_code") == "fresh-read"]
        told = principal_wait.told_of(self.engine, event)
        self.assertIn("advises to go on", told)
        self.assertIn(str(self.engine.store.files(run) / "fresh-read.md"), told)


if __name__ == "__main__":
    unittest.main()

"""A retry by hand after a failed prompt gives `build` the findings it was sent back with."""

import isolation  # noqa: F401
import unittest

from fakes import Case
from workshop.shell import ToolError

DOWN = 'herdr agent failed: {"error":{"code":"server_not_running","message":"no herdr server is running"}}'
FINDINGS = "## Findings\n\n### F1 blocking: it breaks\n\nx\n\nVERDICT: CHANGES_NEEDED\n"


class SentBack(Case):
    def test_a_retry_by_hand_keeps_the_findings(self):
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "build")
        real, fails = self.tools.prompt, [DOWN]

        def prompt(name, text):
            if fails:
                raise ToolError(fails.pop())
            real(name, text)

        self.tools.prompt = prompt
        run = self.finish_agent(run, run.step_agent, "ai-review", FINDINGS)
        self.assertEqual((run.stands, run.current["id"]), ("stop", "build"), run.reason)
        run = self.engine.retry(run)
        self.assertEqual(run.stands, "working", run.reason)
        self.assertIn("ai-review.md", self.tools.prompts[-1][1])


if __name__ == "__main__":
    unittest.main()

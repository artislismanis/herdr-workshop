"""A retry after a failed prompt still points `build` at the report a cut-off left."""

import isolation  # noqa: F401
import unittest
from unittest import mock

from fakes import Case
from workshop.shell import ToolError

DOWN = 'herdr agent failed: {"error":{"code":"server_not_running","message":"no herdr server is running"}}'
FINDINGS = "## Findings\n\n### F1 blocking: it breaks\n\nx\n\nVERDICT: CHANGES_NEEDED\n"
EARLIER = "This step ran before, in another session"


class CutOff(Case):
    def test_a_retry_points_at_the_report_the_cut_off_left(self):
        run = self.to_verify()
        run = self.finish_agent(run, run.step_agent, "ai-review", FINDINGS)
        with mock.patch.object(self.tools, "api_error", return_value=("API Error: Overloaded", True)):
            run = self.finish_agent(run, run.step_agent, "build", "Half.\n")
        self.now += 61
        with mock.patch.object(self.tools, "prompt", side_effect=ToolError(DOWN)):
            run = self.engine.advance(run)
        self.assertEqual((run.stands, run.current["id"]), ("stop", "build"), run.reason)
        run = self.engine.retry(run)
        self.assertEqual(run.stands, "working", run.reason)
        self.assertIn(EARLIER, self.tools.prompts[-1][1])


if __name__ == "__main__":
    unittest.main()

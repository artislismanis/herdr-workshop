"""A pass by hand after a talk's prompt failed never signs off the round before."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_engine_planning
from workshop.shell import ToolError

DOWN = 'herdr agent failed: {"error":{"code":"server_not_running","message":"no herdr server is running"}}'


class OldTalk(unittest.TestCase):
    def test_a_pass_after_a_failed_prompt_writes_nothing_from_the_round_before(self):
        talk = test_engine_planning.Prepare("test_a_retry_with_a_note_after_your_yes_goes_back_to_the_talk")
        talk.setUp()
        self.addCleanup(talk.doCleanups)
        run, _ = talk.stopped_at_its_handover()
        with mock.patch.object(talk.tools, "prompt", side_effect=ToolError(DOWN)):
            run = talk.engine.retry(run, "Leave B here.")
        self.assertEqual(run.stands, "stop", run.reason)
        talk.engine.accept(run)
        talk.work_item.hand_on.assert_not_called()
        self.assertEqual(talk.work_item.text, "Body")


if __name__ == "__main__":
    unittest.main()

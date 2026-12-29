"""A live check with a run file inside that can't be read starts no new agent: docs/reference/run-files.md, "A run file that can't be read"."""

import isolation  # noqa: F401
import unittest

import test_live_check
from workshop.tick import advance_all


class LiveAgentPastALeftOutRun(test_live_check.Release):
    def test_the_agent_is_not_started_again_while_a_run_inside_cannot_be_read(self):
        run = self.land(test_live_check.LINE)
        store = self.inside(run)
        store.save(self.one("2", stands="working"))
        advance_all(self.engine)  # prompts the agent of the check
        store.path("scratch", "2").write_text("{", encoding="utf-8")
        run = self.engine.store.load("r", "7")
        self.assertEqual(len(self.tools.prompts), 1)
        (self.engine.store.files(run) / "live-check.md").write_text("Ran it.\n\nVERDICT: PASS\n", encoding="utf-8")
        self.tools.statuses[run.step_agent or run.agent] = "idle"
        for _ in range(3):
            advance_all(self.engine)
        self.assertEqual(len(self.tools.prompts), 1)


for _name in dir(LiveAgentPastALeftOutRun):
    if _name.startswith("test_") and _name not in vars(LiveAgentPastALeftOutRun):
        setattr(LiveAgentPastALeftOutRun, _name, None)  # those of the class it builds on run in its own file


if __name__ == "__main__":
    unittest.main()

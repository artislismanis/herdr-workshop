"""A tick that dies once a read-only step's own agent has its prompt: docs/reference/operator.md, "Changes left by a read-only step"."""

import isolation  # noqa: F401
import unittest

from fakes import Case


class Killed(BaseException):
    """Ends a tick where it stands, as a process kill does: nothing in the engine catches it."""


class KilledPrompt(Case):
    def test_a_commit_by_the_agent_of_a_tick_killed_after_the_prompt_stops_the_run(self):
        run = self.start()
        self.assertEqual((run.current["id"], run.current.get("read_only"), run.current.get("fresh")), ("tasks", True, None))
        self.tools.statuses[run.agent] = "idle"
        run.phase = ""
        self.engine.save(run)
        send = self.tools.prompt

        def dies(agent, text):
            send(agent, text)
            raise Killed

        self.tools.prompt = dies
        with self.assertRaises(Killed):
            self.fresh_engine().advance(self.engine.store.load("repo", "DE-1"))
        self.tools.prompt = send
        self.tools.heads[0] = "c0mm1t"  # the agent commits, then ends its turn
        self.tools.statuses[run.agent] = "idle"
        run = self.fresh_engine().advance(self.engine.store.load("repo", "DE-1"))
        self.assertEqual((run.stands, run.reason.startswith("tasks is read-only but changed files.")), ("stop", True), run.reason)


if __name__ == "__main__":
    unittest.main()

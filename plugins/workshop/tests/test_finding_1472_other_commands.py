"""The guard on test commands lets the other commands of a test program through."""

import isolation  # noqa: F401
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import test_core_pool_agents  # as a module, so its tests aren't collected here again
import test_engine_steps

WORKSHOP = test_core_pool_agents.WORKSHOP


class OtherCommands(unittest.TestCase):
    setUp = test_engine_steps.Commands.setUp

    def test_a_command_that_runs_no_tests_is_not_refused(self):
        commands = {"test": 'dbt test --select "$TEST"'}
        self.engine.advance(self.engine.start("r", "1", self.root, "main", self.steps, self.source, commands=commands))
        flag = self.root / "flag.json"
        flag.write_text(json.dumps(next(iter(self.tools.launches.values())).settings), encoding="utf-8")
        home = Path(tempfile.mkdtemp())
        env = {**os.environ, "HOME": str(home), "XDG_STATE_HOME": str(home / "state")}

        def code(command):
            event = {"tool_name": "Bash", "tool_input": {"command": command}}
            return subprocess.run([WORKSHOP, "acting-guard", str(flag)], input=json.dumps(event), env=env, capture_output=True, text=True, timeout=60).returncode

        self.assertEqual(code("dbt test --select my_model"), 2)
        self.assertEqual(code("dbt compile"), 0)


if __name__ == "__main__":
    unittest.main()

import isolation  # noqa: F401
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_engine_reviews
from fakes import FakeTools
from workshop.tools import with_launch


class Writes(FakeTools):
    """Writes the local settings from the launch, as Tools does."""

    def start_agent(self, name, pane, files, model="", advisor="", work=None, servers=None, before=None, wrote=None, base="", effort="", ttl="", launch=None, handover=False, **rest):
        super().start_agent(name, pane, files, model, advisor, work, servers, before, None, base, effort, ttl, launch, handover, **rest)
        self._written(before, launch.handed_over() if launch and handover else launch)
        if wrote:
            wrote(self.local)

    def keep_settings(self, work, model="", advisor="", before=None, servers=None, base="", effort="", ttl="", launch=None, read_only=False, run_folder=None):
        super().keep_settings(work, model, advisor, before, servers, base, effort, ttl, launch, read_only, run_folder)
        return self._written(before, launch)

    def _written(self, before, launch):
        self.local = json.dumps(with_launch(json.loads(before) if before else {}, launch))
        return self.local


class AutoReady(unittest.TestCase):
    def test_a_draft_marked_ready_without_you_drops_the_list(self):
        approve = test_engine_reviews.AutoApprove
        config = Path(tempfile.mkdtemp()) / "config.toml"
        config.write_text('agents_skip_memory = ["/me.md"]\n', encoding="utf-8")
        env = mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(config)})
        env.start()
        self.addCleanup(env.stop)
        world = approve("test_an_eligible_s_low_draft_is_marked_ready_without_you")
        world.setUp()
        self.addCleanup(world.doCleanups)
        world.tools.__class__ = Writes
        run = world.deliver()
        self.assertEqual((run.stands, len(world.logged("auto_approved"))), ("finished", 1))
        self.assertNotIn("claudeMdExcludes", json.loads(world.tools.local))


if __name__ == "__main__":
    unittest.main()

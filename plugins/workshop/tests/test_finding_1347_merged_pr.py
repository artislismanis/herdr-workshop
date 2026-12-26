"""The list for the night leaves out a run whose PR has merged, as `needs-you` does: features/tonight.md."""

import isolation  # noqa: F401
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import __main__ as cli  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.store import SNAPSHOT, Run, Store  # noqa: E402

PR = "https://github.com/o/r/pull/9"


class MergedPr(unittest.TestCase):
    def test_a_stopped_run_whose_pr_has_merged_has_no_step_ahead(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        config = Path(tmp.name) / "config.toml"
        config.write_text('[repos.r]\npath = "/"\nsource = "github"\n', encoding="utf-8")
        env = mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(config), "XDG_STATE_HOME": tmp.name, "CLAUDECODE": "1"})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("WORKSHOP_VIA", None)
        store = Store(cli.state_root())
        run = Run("r", "1", "/x", "main", load("delivery", Path("/"), "r"), stands="stop", reason="CI is red.", pr=PR)
        run.step = run.index_of("ci")
        store.save(run)
        store.event(run, "stop", reason=run.reason)
        merged = {"repo": "r", "number": 9, "title": "A change", "url": PR, "head": "abc1234", "mine": True, "move": "done", "state": "merged", "checks": "SUCCESS", "updated": "2026-11-01T10:00:00Z"}
        store.write(SNAPSHOT, {"repos": {}, "prs": {"items": [merged]}})
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["needs-you", "--tonight", "--json"]), 0)
        self.assertEqual(json.loads(out.getvalue())["ahead"], [])


if __name__ == "__main__":
    unittest.main()

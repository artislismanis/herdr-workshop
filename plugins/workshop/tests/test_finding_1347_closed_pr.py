"""The list for the night keeps the gate of a reply run on a closed PR, as the run still waits there: features/tonight.md."""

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


class ClosedPr(unittest.TestCase):
    def test_a_reply_run_on_a_closed_pr_still_has_its_gate_ahead(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        config = Path(tmp.name) / "config.toml"
        config.write_text('[repos.r]\npath = "/"\nsource = "github"\n', encoding="utf-8")
        env = mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(config), "XDG_STATE_HOME": tmp.name, "CLAUDECODE": "1"})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("WORKSHOP_VIA", None)
        store = Store(cli.state_root())
        store.save(Run("r", "reply-9", "/x", "main", load("reply", Path("/"), "r"), stands="working", pr=PR, replying=True))
        closed = {"repo": "r", "number": 9, "title": "A change", "url": PR, "head": "abc1234", "mine": True, "move": "done", "state": "closed", "checks": "SUCCESS", "updated": "2026-11-01T10:00:00Z"}
        store.write(SNAPSHOT, {"repos": {}, "prs": {"items": [closed]}})
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["needs-you", "--tonight", "--json"]), 0)
        self.assertEqual([one["ref"] for one in json.loads(out.getvalue())["ahead"] if "approve" in one["steps"]], ["r/reply-9"])


if __name__ == "__main__":
    unittest.main()

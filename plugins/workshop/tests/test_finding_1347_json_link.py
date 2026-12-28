"""A merge on the list for the night has its full link in `--json` too: features/tonight.md."""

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
from workshop.store import Run, Store  # noqa: E402

PR = "https://github.com/o/r/pull/9"


class JsonLink(unittest.TestCase):
    def test_a_gate_that_offers_a_merge_has_the_link_in_json(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        config = Path(tmp.name) / "config.toml"
        config.write_text('[repos.r]\npath = "/"\nsource = "github"\n', encoding="utf-8")
        env = mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(config), "XDG_STATE_HOME": tmp.name, "CLAUDECODE": "1"})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("WORKSHOP_VIA", None)
        store = Store(cli.state_root())
        run = Run("r", "1", "/x", "main", load("gated", Path("/"), "r"), stands="wait", reason="Merge it?")
        run.step = run.index_of("approve")
        store.save(run)
        store.event(run, "wait", reason=run.reason)
        (store.files(run) / "merges.md").write_text(PR + "\n", encoding="utf-8")
        (store.files(run) / "merge-heads.json").write_text(json.dumps({PR: "a1"}), encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["needs-you", "--tonight", "--json"]), 0)
        self.assertIn(PR, json.dumps(json.loads(out.getvalue())["decisions"]))


if __name__ == "__main__":
    unittest.main()

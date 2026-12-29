"""The usage look of workshop, started from the Principal folder, leaves the Principal's stretch open."""

import isolation  # noqa: F401
import contextlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workshop import tools  # noqa: E402
from workshop.store import Store  # noqa: E402

WORKSHOP = Path(__file__).resolve().parents[1] / "bin" / "workshop"
# As Claude Code does with `-p`: it runs the session hooks of the folder it starts in.
STAND_IN = f"""#!{sys.executable}
import json, subprocess
from pathlib import Path
Path(__file__).with_name("ran").touch()
settings = Path(".claude/settings.local.json")
if settings.is_file():
    event = json.dumps({{"session_id": "usage-look", "source": "startup", "transcript_path": ""}})
    for group in json.loads(settings.read_text())["hooks"]["SessionStart"]:
        for hook in group["hooks"]:
            subprocess.run(hook["command"], shell=True, input=event, text=True, check=True, capture_output=True)
"""


class UsageLook(unittest.TestCase):
    def test_a_usage_look_from_the_principal_folder_leaves_its_stretch_open(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (home / "config.toml").write_text("[principal]\nfirst_use_trial = true\n[repos]\n", encoding="utf-8")
        claude = home / "bin" / "claude"
        claude.parent.mkdir()
        claude.write_text(STAND_IN, encoding="utf-8")
        claude.chmod(0o755)
        root = home / "state" / "workshop"
        principal = root / "principal"
        (principal / ".claude").mkdir(parents=True)
        hooks = {"SessionStart": [{"hooks": [{"type": "command", "command": f"{WORKSHOP} label-check"}]}]}
        (principal / ".claude" / "settings.local.json").write_text(json.dumps({"hooks": hooks}), encoding="utf-8")
        env = {"HOME": str(home), "WORKSHOP_CONFIG": str(home / "config.toml"), "XDG_STATE_HOME": str(home / "state"), "PATH": f"{claude.parent}{os.pathsep}{os.environ['PATH']}"}
        with mock.patch.dict(os.environ, env):
            os.environ.pop("CLAUDE_ENV_FILE", None)
            event = {"session_id": "principal", "source": "startup", "transcript_path": str(home / "principal.jsonl")}
            subprocess.run([str(WORKSHOP), "label-check"], input=json.dumps(event), text=True, check=True, capture_output=True)
            before = Store(root).read("first-use-trial.json")["principal"]
            with contextlib.chdir(principal):
                tools.Tools().claude_usage()
        self.assertTrue(claude.with_name("ran").exists())
        self.assertEqual((before["open"], Store(root).read("first-use-trial.json")["principal"]), (True, before))


if __name__ == "__main__":
    unittest.main()

import isolation  # noqa: F401

import contextlib
import io
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from test_workspace_tabs import Herdr
from workshop.__main__ import main

SHELL_START = 0.3  # a shell reads its rc files before it takes the line


class SlowShell(Herdr):
    """A pane runs what was typed into it only once its shell has started."""

    def __init__(self):
        super().__init__()
        self.typed = []

    def call(self, *argv, **kwargs):
        if argv[1:3] == ("pane", "run") and argv[4].endswith("workshop board"):
            self.typed.append((argv[3], time.monotonic()))
            return ""
        if argv[1:3] == ("pane", "process-info"):
            pane = argv[argv.index("--pane") + 1]
            started = any(at == pane and time.monotonic() - then >= SHELL_START for at, then in self.typed)
            running = ["workshop", "board"] if started else ["zsh"]
            return {"result": {"process_info": {"foreground_processes": [{"argv": running}]}}}
        return super().call(*argv, **kwargs)


class BoardTypedOnce(unittest.TestCase):
    def test_a_first_open_types_the_board_command_once(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        config = Path(folder.name) / "config.toml"
        config.write_text("[repos]\n", encoding="utf-8")
        self.enterContext(mock.patch.dict("os.environ", {"HOME": folder.name, "XDG_STATE_HOME": folder.name, "WORKSHOP_CONFIG": str(config)}))
        herdr = SlowShell()
        for name, stand_in in (("run", "call"), ("run_json", "call"), ("socket.socket", "socket"), ("herdr_run", "call")):
            self.enterContext(mock.patch(f"workshop.tools.{name}", side_effect=lambda *a, stand_in=stand_in, **k: getattr(herdr, stand_in)(*(a[0] if isinstance(a[0], list) else a), **k)))
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["open-board"]), 0)
        self.assertEqual(len(herdr.typed), 1, "a second copy of the line reaches the board as key presses")


if __name__ == "__main__":
    unittest.main()

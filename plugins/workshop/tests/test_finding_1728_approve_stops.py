"""The lighter first-use hook stops `approve`, whose yes has no way back."""

import isolation  # noqa: F401
import contextlib
import io
import os
import unittest
from unittest import mock

import test_first_use  # noqa: E402
from workshop.features import first_use_trial  # noqa: E402
from workshop.store import Store  # noqa: E402


class Approve(unittest.TestCase):
    setUp_first, save, hook = test_first_use.FirstUse.setUp, test_first_use.FirstUse.save, test_first_use.FirstUse.hook

    def test_the_first_approve_is_stopped_in_a_lighter_stretch(self):
        self.setUp_first()
        (self.home / "config.toml").write_text('[principal]\nfirst_use_trial = true\n[repos.r]\npath = "/r"\n', encoding="utf-8")
        Store(self.root).note("workshop", "lead", "principal_stretch", version="today", **dict.fromkeys(first_use_trial.FIGURES, 0))
        with mock.patch.dict(os.environ, {"CLAUDE_ENV_FILE": str(self.home / "env")}):
            self.hook("label-check", session_id="s1", source="startup", transcript_path=str(self.home / "s1.jsonl"))
        codes = []
        for command in ("workshop retry r/5", "workshop approve r/5"):
            with contextlib.redirect_stdout(io.StringIO()):
                codes.append(self.hook("acting-guard", "lead", session_id="s1", tool_input={"command": command}, cwd="/start")[0])
        self.assertEqual(codes, [0, 2])  # `retry` runs, so the stretch is `lighter`


if __name__ == "__main__":
    unittest.main()

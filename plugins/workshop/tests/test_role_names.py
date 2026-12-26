"""`lead` in a file name means the Lead alone, and `operator.py` never hides the module of Python that has its name."""

import isolation  # noqa: F401
import json
import operator as stdlib
import os
import subprocess
import unittest
from pathlib import Path

from workshop import operator

PLUGIN = Path(__file__).resolve().parents[1]
PACKAGE = PLUGIN / "workshop"


class Files(unittest.TestCase):
    def test_lead_in_a_name_means_the_lead(self):
        found = {str(path.relative_to(PLUGIN)) for folder in (PACKAGE, PLUGIN / "tests") for path in folder.rglob("*") if "lead" in path.stem and "__pycache__" not in path.parts}
        self.assertEqual({name for name in found if not name.startswith("tests/test_workstream_lead")}, {"workshop/workstream_lead.py"})
        self.assertEqual([path.name for path in PLUGIN.glob("*lead*")], ["lead-bin"])  # open sessions have it on PATH

    def test_the_new_files_are_there(self):
        for name in ("principal-chat.md", "workshop/operator.py", *(f"workshop/features/principal_{part}.{kind}" for part in ("cost", "wait") for kind in ("py", "md"))):
            self.assertTrue((PLUGIN / name).is_file(), name)


class Operator(unittest.TestCase):
    def test_it_is_not_the_module_of_python(self):
        self.assertTrue(operator.SAID and not hasattr(operator, "itemgetter") and hasattr(stdlib, "itemgetter"))

    def test_each_real_process_starts_from_the_folder_that_holds_it(self):
        env = os.environ | {"PYTHONPATH": str(PACKAGE)}
        workshop = str(PLUGIN / "bin/workshop")
        settings = Path(os.environ["HOME"]) / "role-names.json"
        settings.write_text('{"permissions": {"deny": []}}', encoding="utf-8")
        script = settings.with_name("ran.sh")
        script.write_text("echo ran\n", encoding="utf-8")
        call = json.dumps({"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_input": {"command": "true"}, "tool_response": {"stdout": "x"}})
        for argv, shown in (([workshop, "help"], "workshop"), ([workshop, "suite", "--", "bash", str(script)], "ran"), ([workshop, "hide-tokens"], ""), ([workshop, "acting-guard", str(settings)], ""), ([str(PLUGIN / "lead-bin/gh"), "--version"], None)):
            with self.subTest(argv=argv):
                done = subprocess.run(argv, input=call, capture_output=True, text=True, cwd=PACKAGE, env=env, timeout=60)
                self.assertNotIn("Traceback", done.stderr)
                if shown is not None:
                    self.assertEqual(done.returncode, 0, done.stderr)
                    self.assertIn(shown, done.stdout)


if __name__ == "__main__":
    unittest.main()

"""With the plugin alone, a git pull of the clone reaches the skills, or the skill says to run its commands again."""
import isolation  # noqa: F401
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_set_up_skill import section


class SkillsAfterAPull(unittest.TestCase):
    def test_a_pull_reaches_the_installed_skills(self):
        alone = section("Plugin alone")
        [block] = [found for found in re.findall(r"^```bash\n(.*?)^```$", alone, re.M | re.S) if "herdr plugin link" in found]
        skills = ("set-up-workshop", "workshop-config", "use-workshop")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            clone, home = root / "clone", root / "home"
            for path in (*(f"claude/skills/{skill}/SKILL.md" for skill in skills), "plugins/workshop/bin/workshop"):
                (clone / path).parent.mkdir(parents=True, exist_ok=True)
                (clone / path).write_text("old", encoding="utf-8")
            (root / "bin").mkdir()
            (root / "bin/herdr").write_text("#!/bin/sh\n", encoding="utf-8")
            (root / "bin/herdr").chmod(0o755)
            home.mkdir()
            env = {"HOME": str(home), "PATH": f"{root}/bin:{os.defpath}:/usr/bin:/bin"}
            subprocess.run(["bash", "-euo", "pipefail", "-c", block], cwd=clone, env=env, check=True, capture_output=True)
            for skill in skills:  # what a pull does
                (clone / f"claude/skills/{skill}/SKILL.md").write_text("new", encoding="utf-8")
            stale = [skill for skill in skills if (home / ".claude/skills" / skill / "SKILL.md").read_text(encoding="utf-8") != "new"]
        told = re.search(r"git pull[^\n]*\bagain\b", alone)
        self.assertEqual([] if told else stale, [])

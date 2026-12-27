"""The hooks of each agent call `workshop` by name, so a PATH without its folder leaves their guard off."""

import isolation  # noqa: F401
import subprocess
import unittest

import test_doctor_optional  # the module, so its tests don't run here too
from workshop.tools import GUARD_HOOK


class OffPath(test_doctor_optional.Machine):
    def test_doctor_fails_where_the_hooks_of_an_agent_cannot_find_workshop(self):
        for name in ("bash", "dirname", "readlink"):
            (self.bin / name).symlink_to(f"/usr/bin/{name}")
        found = subprocess.run(["/bin/sh", "-c", f"command -v {GUARD_HOOK.split()[0]}"], env=self.example, capture_output=True)
        if found.returncode == 0:  # the hooks no longer lean on PATH
            return
        done = subprocess.run([self.link, "doctor", "--no-launch"], capture_output=True, text=True, env=self.example)
        said = [line for line in done.stdout.splitlines() if line.startswith("FAIL") and ".local/bin" in line and "PATH" in line]
        self.assertTrue(said, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()

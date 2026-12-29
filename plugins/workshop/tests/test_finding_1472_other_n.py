"""A `-n` of another program in a `qa` command is no count of test workers: docs/reference/commands.md, "Sharing the cores"."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import tools as workshop_tools  # noqa: E402
from test_core_pool import CORES, Pool  # noqa: E402
from test_suite_line import PATIENCE  # noqa: E402

PLUGIN = str(Path(__file__).resolve().parents[1])


@unittest.skipIf(CORES < 2, "needs two cores")
class OtherProgram(Pool):
    def test_the_count_of_head_or_tail_does_not_cut_the_cores_of_qa(self):
        self.size(CORES)
        for full in ("1", ""):
            for script in ('echo "$WORKSHOP_CORES" | tail -n 1', 'echo ok | head -n 1 >/dev/null; echo "$WORKSHOP_CORES"'):
                with self.subTest(full=full, script=script):
                    got = self.spawn([sys.executable, "-c", workshop_tools.HOLD, PLUGIN, str(self.tmp / "qa.line"), full, "sh", "-c", script])
                    out, said = got.communicate(timeout=PATIENCE)
                    self.assertEqual(got.returncode, 0, said)
                    self.assertGreater(int(out), 1, "qa got one core because of `-n 1`, which counts lines")


if __name__ == "__main__":
    unittest.main()

import isolation  # noqa: F401

import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

PICTURES = Path(__file__).resolve().parents[3] / "docs" / "pictures"
NAMES = ["flow-dark.svg", "flow-light.svg"]


class FlowPictures(unittest.TestCase):
    def test_each_run_draws_the_pictures_in_the_repo(self):
        seeds = random.Random(1580)
        with tempfile.TemporaryDirectory() as out:
            for _ in range(20):
                seed = str(seeds.randrange(2**32))
                with self.subTest(hash_seed=seed):
                    subprocess.run([sys.executable, str(PICTURES / "draw_flow.py"), out], check=True, env={**os.environ, "PYTHONHASHSEED": seed})
                    self.assertEqual(sorted(os.listdir(out)), NAMES)
                    for name in NAMES:
                        self.assertEqual(Path(out, name).read_bytes(), (PICTURES / name).read_bytes(), f"{name} is stale: run python3 docs/pictures/draw_flow.py docs/pictures")


if __name__ == "__main__":
    unittest.main()

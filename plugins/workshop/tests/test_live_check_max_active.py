import isolation  # noqa: F401
import tempfile
import tomllib
import unittest
from pathlib import Path

from workshop import livecheck


class MaxActive(unittest.TestCase):
    def test_the_with_part_sets_how_many_run_at_once(self):
        with tempfile.TemporaryDirectory() as folder:
            path = livecheck.write_config(Path(folder), "app", {"path": "~/src/app"}, {"max_active": 3})
            made = tomllib.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(made["max_active"], 3)


if __name__ == "__main__":
    unittest.main()

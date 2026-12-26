import isolation  # noqa: F401
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.profiles import stand_in  # noqa: E402


class OldNameOrder(unittest.TestCase):
    def test_your_file_for_a_repo_beats_the_file_of_the_repo_under_the_new_name(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            checkout = root / "checkout"
            env = {"WORKSHOP_REPOS": str(root / "repos"), "WORKSHOP_PIPELINES": str(root / "yours")}
            for where, name in ((root / "repos" / "r" / "pipelines", "prepare-medium"), (checkout / ".workshop" / "pipelines", "medium")):
                where.mkdir(parents=True)
                (where / f"{name}.toml").write_text('steps = ["queue"]\n', encoding="utf-8")
            with mock.patch.dict(os.environ, env):
                self.assertEqual(stand_in({}, "medium", checkout, "r"), "prepare-medium")

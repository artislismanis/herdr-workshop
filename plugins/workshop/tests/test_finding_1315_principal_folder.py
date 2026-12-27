"""The docs give the folder of the Principal by its name on disk: docs/reference/operator.md."""

import isolation  # noqa: F401
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
ABOUT_THE_MOVE = {"run-files.md", "move-saved-files.md"}  # these two give the old folder and the new one


class PrincipalFolder(unittest.TestCase):
    def test_no_other_page_gives_the_old_folder(self):
        pages = [page for page in sorted((REPO / "docs").rglob("*.md")) if page.name not in ABOUT_THE_MOVE]
        self.assertTrue(pages)
        found = [f"{page.relative_to(REPO)}:{number}" for page in pages for number, line in enumerate(page.read_text(encoding="utf-8").splitlines(), 1) if "state/workshop/lead/" in line]
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()

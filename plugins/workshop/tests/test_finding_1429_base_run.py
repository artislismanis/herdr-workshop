"""The bug test of features/red_base.md loads without the module that feature adds, so over the base it fails for the bug."""
import isolation  # noqa: F401
import ast
import unittest
from pathlib import Path


class TheBugTestLoads(unittest.TestCase):
    def test_no_import_at_the_top_needs_the_new_module(self):
        tree = ast.parse(Path(__file__).with_name("test_red_base.py").read_text(encoding="utf-8"))
        names = [name for node in tree.body if isinstance(node, (ast.Import, ast.ImportFrom)) for name in (getattr(node, "module", None) or "", *(one.name for one in node.names))]
        self.assertEqual([name for name in names if name == "red_base" or name.endswith("features.red_base")], [])


if __name__ == "__main__":
    unittest.main()

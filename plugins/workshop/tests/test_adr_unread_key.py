import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import adr  # noqa: E402


class UnreadKey(unittest.TestCase):
    def test_a_paths_key_with_no_space_after_it_is_not_dropped_in_silence(self):
        text = '---\ntype: Decision\ntitle: "T"\ndescription: "d."\nstatus: stable\nx-workshop-paths:["src/"]\n---\n\nContext: x.\n'
        for changed in (None, ["src/a.py"]):
            with self.subTest(changed=changed):
                self.assertIn("can't read its frontmatter", "".join(adr.index({f"{adr.ADRS}/0001-a.md": text}, changed)))


if __name__ == "__main__":
    unittest.main()

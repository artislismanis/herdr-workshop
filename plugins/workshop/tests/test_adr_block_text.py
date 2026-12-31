import isolation  # noqa: F401
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import adr  # noqa: E402


def read(front: str) -> dict:
    return adr.read(f"---\n{front}\n---\n\nContext: x.\n")


class BlockText(unittest.TestCase):
    def assert_paths(self, listed: str, paths: list[str]) -> None:
        found = read(f"x-workshop-paths:\n{listed}")
        self.assertEqual((found["paths"], found["unread"]), (paths, False), listed)

    def test_a_list_block_keeps_what_looks_like_yaml(self):
        for text in ("docs/issue #4/", "#4/docs/", 'docs/my "x"/', "docs/it's/", "- b", "docs/my  notes/"):
            for head in ("|-", ">-", "|", "|- # why"):
                with self.subTest(text=text, head=head):
                    self.assert_paths(f"  - {head}\n    {text}", [text])
                    self.assert_paths(f"- {head}\n  {text}\n- src/", [text, "src/"])

    def test_a_second_line_of_a_block_stays_in_its_path(self):
        self.assert_paths("  - |-\n    docs/a\n    - b\n\n    # c", ["docs/a\n- b\n\n# c"])
        self.assert_paths("  - >-\n    docs/a\n    #4", ["docs/a #4"])

    def test_a_block_can_start_on_the_line_after_its_dash(self):
        self.assert_paths("  -\n    |-\n    docs/issue #4/", ["docs/issue #4/"])

    def test_a_comment_outside_a_block_is_dropped(self):
        self.assert_paths("  - src/ # one\n  - |- # two\n    docs/issue #4/\n   # three\n# four\n  - lib/", ["src/", "docs/issue #4/", "lib/"])
        self.assert_paths("  - |-\n      docs/issue #4/\n\n    # less indented than the text\n  - lib/", ["docs/issue #4/", "lib/"])

    def test_a_comment_on_the_line_that_opens_a_value_block_is_dropped(self):
        self.assertEqual(read("status: |- # why\n  deprecated")["status"], "deprecated")
        self.assertEqual(read("# top\nstatus: |-\n  # deprecated")["status"], "# deprecated")

    def test_every_block_path_reads_back_unchanged(self):
        chance = random.Random(1448)
        pieces = ["a", "docs", "/", " ", "  ", "#", " #", '"', "'", "- ", "-", "|", ">", ": ", "[", "]", ",", "*", "\\"]

        def line() -> str:
            while not (text := "".join(chance.choices(pieces, k=chance.randint(1, 8))).strip()):
                pass
            return text

        for _ in range(2000):
            dash, head = chance.choice(["", "  "]), chance.choice(["|", "|-", "|- # why", ">-"])
            blocks = [[line() for _ in range(chance.randint(1, 3))] for _ in range(chance.randint(1, 3))]
            listed = "\n".join(f"{dash}- {head}" + "".join(f"\n{dash}    {text}" for text in block) + chance.choice(["", "\n# c", "\n# c\n\n      # d\n      # e"]) for block in blocks)
            self.assert_paths(listed, [(" " if head[0] == ">" else "\n").join(block) for block in blocks])


if __name__ == "__main__":
    unittest.main()

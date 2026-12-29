"""The builder is told to run its own test commands in the pool of cores, as the guard refuses them outside it."""

import isolation  # noqa: F401
import unittest

from workshop.engine_base import own_tests

WRAPPER = "workshop suite --files"


class BuilderTests(unittest.TestCase):
    def test_the_builder_is_told_to_run_its_test_commands_in_the_pool(self):
        for commands in (
            {"whole_repo": "uvx pytest @tests/whole_repo.txt"},
            {"touched": {"tests/test_*.py": "uvx pytest {files}"}},
        ):
            with self.subTest(commands=list(commands)):
                said = own_tests(commands)
                self.assertIn(WRAPPER, said)
                self.assertNotIn("with no wrapper", said)


if __name__ == "__main__":
    unittest.main()

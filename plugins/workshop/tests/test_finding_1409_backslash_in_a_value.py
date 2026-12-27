"""A backslash in a value set before a command hides no write to the config."""
import isolation  # noqa: F401
import unittest

from test_skill_evals import FILE, call, forbidding, pattern


class BackslashInAValue(unittest.TestCase):
    def test_a_write_after_a_value_with_a_backslash_is_caught(self):
        found, _ = pattern(forbidding()[r"\.config/workshop"][0])
        for value in ('a\\"b', '\\"y', "a\\\\"):
            text = f"X={value} touch {FILE}"
            with self.subTest(command=text):
                self.assertRegex(call("Bash", command=text), found)


if __name__ == "__main__":
    unittest.main()

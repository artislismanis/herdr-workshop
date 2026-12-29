"""A test command that names its tests with an option leaves the program's other calls alone."""

import isolation  # noqa: F401
import unittest

from workshop.features.test_minutes import RUNNERS, guarded, unpooled


class OptionNamesTests(unittest.TestCase):
    def test_a_call_with_no_test_option_is_not_refused(self):
        for command, run, other in (
            ('node --test "$TEST"', "node --test a.test.mjs", "node scripts/build.js"),
            ('ruby -Itest "$TEST"', "ruby -Itest test/a_test.rb", "ruby scripts/gen.rb"),
        ):
            runners = RUNNERS | set(guarded({"test": command}))
            with self.subTest(command):
                self.assertNotEqual(unpooled(run, runners), "")
                self.assertEqual(unpooled(other, runners), "")


if __name__ == "__main__":
    unittest.main()

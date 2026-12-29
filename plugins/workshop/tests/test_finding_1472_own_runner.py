"""The guard refuses a repo's own test runner, called as an agent calls it."""

import isolation  # noqa: F401
import unittest

from workshop.features.test_minutes import RUNNERS, guarded, unpooled


class OwnRunner(unittest.TestCase):
    def test_the_test_runner_of_a_repo_is_refused_outside_the_pool(self):
        for command, call in (
            ('npm --prefix web test -- "$TEST"', "npm --prefix web test -- a.test.js"),
            ('npm -w web test -- "$TEST"', "npm -w web test -- a.test.js"),
            ('npm --prefix web run test -- "$TEST"', "npm --prefix web run test -- a.test.js"),
            ('vendor/bin/phpunit tests --filter "$TEST"', "vendor/bin/phpunit tests/FooTest.php"),
            ('docker compose run --rm app sh -c \'pytest "$TEST"\'', "docker compose run --rm app pytest tests/test_a.py"),
        ):
            with self.subTest(command):
                self.assertNotEqual(unpooled(call, RUNNERS | set(guarded({"test": command}))), "")


if __name__ == "__main__":
    unittest.main()

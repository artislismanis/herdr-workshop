"""A restart can find a PR whose text workshop holds no copy of."""

import isolation  # noqa: F401
import unittest

from test_early_pr import GREEN, PASS, READY, URL, Early

OLD = "The description of the last attempt."


class OldText(Early):
    def test_an_old_description_is_not_kept_beside_the_new_one(self):
        self.tools.pr, self.tools.body = URL, OLD
        self.to_review(checks=GREEN)
        self.says("ai-review", PASS)
        self.says("pr-text", READY)
        self.assertIn("Why it moved.", self.tools.body)
        self.assertNotIn(OLD, self.tools.body)


if __name__ == "__main__":
    unittest.main()

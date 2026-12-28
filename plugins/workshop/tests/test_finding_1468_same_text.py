"""A later round's `pr-text` can write the same bytes while the build asks more of them."""

import isolation  # noqa: F401
import unittest

from test_early_pr import BUILT, GREEN, PASS, READY, RED, Early
from workshop.engine_base import CI_SETTLE

DEPARTED = "- Skipped the cache, as it isn't needed."


class SameText(Early):
    def test_an_unchanged_text_is_checked_against_the_new_build(self):
        self.to_review(checks=GREEN)
        self.says("ai-review", PASS)
        self.says("pr-text", READY)
        self.tools.ci = RED
        self.later()
        self.tools.ci = GREEN
        self.says("build", f"{BUILT}\n## Departures\n\n{DEPARTED}\n")
        self.now += CI_SETTLE + 1
        self.says("ai-review", PASS)
        self.says("pr-text", READY)  # the same text, with no `## Departures`
        self.assertEqual(self.at(), "pr-text", self.tools.body)


if __name__ == "__main__":
    unittest.main()

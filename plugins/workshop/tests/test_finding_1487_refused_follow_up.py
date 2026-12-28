"""`workshop catch-up` counts a follow-up work item that was refused as filed: features/catch_up.md."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_asks as base
from workshop import followups


class Finding(unittest.TestCase):
    setUp, save, run_main = base.Listed.setUp, base.Listed.save, base.Listed.run_main

    def test_a_refused_follow_up_is_not_counted_as_filed(self):
        self.save("1", stands="finished", reason="")
        draft = {"number": 4, "repo": "r", "key": "1", "state": "waiting", "finding": "f", "title": "Trim the log", "problem": "Ask a@example.com.", "where": "", "fix": "Trim it.", "test": "One.", "size": "S"}
        self.store.write(followups.STATE, {"drafts": [draft]})
        with mock.patch("workshop.followups.public", return_value=True):
            self.assertEqual(self.run_main("follow-ups", "file", "4")[0], 0)
        self.assertEqual(self.store.read(followups.STATE)["drafts"][0]["state"], "refused")
        self.assertNotIn("1 filed", self.run_main("catch-up")[1])


if __name__ == "__main__":
    unittest.main()

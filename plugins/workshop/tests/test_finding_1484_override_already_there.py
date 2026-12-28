"""On Jira, only adding the override label is a yes: docs/reference/safety.md."""

import isolation  # noqa: F401
import unittest

from workshop.sources import JiraSource

ME, EVE = ({"accountId": name, "accountType": "atlassian"} for name in ("me", "eve"))


class OverrideAlreadyThere(unittest.TestCase):
    def guard(self, before, after):
        """Eve opened the work item, and you changed its labels later."""
        source = JiraSource("etl", "ai", [], {"base_url": "https://x.test", "email": "a@b", "token": "t"})
        change = {"author": ME, "created": "2026-01-02T10:00:00Z", "items": [{"field": "labels", "fromString": before, "toString": after}]}
        fields = {"creator": EVE, "created": "2026-01-01T10:00:00Z", "comment": {"comments": []}, "issuelinks": [], "labels": after.split()}

        def call(method, path, body=None):
            if path == "myself":
                return {"accountId": "me"}
            return {"values": [change], "isLast": True} if "changelog" in path else {"fields": fields}

        source._call = call
        return source.guard("DE-1")

    def test_adding_the_override_label_is_a_yes(self):
        self.assertEqual(self.guard("etl", "etl ai-override"), "")

    def test_queueing_a_work_item_that_already_had_the_label_is_no_yes(self):
        self.assertIn("eve", self.guard("etl ai-override", "etl ai-override ai"))


if __name__ == "__main__":
    unittest.main()

"""A comment that opens with its own `Release steps` heading adds its steps."""

import isolation  # noqa: F401
import unittest
from pathlib import Path
from unittest import mock

from workshop.review import section
from workshop.sources import GitHubSource

ME = {"login": "me", "__typename": "User"}
COMMENT = {"author": ME, "editor": None, "lastEditedAt": None, "createdAt": "2026-01-02T10:00:00Z", "body": "## Release steps\n\n- Do y", "authorAssociation": "OWNER"}


def gh(*argv, **_):
    if argv[1:3] == ("issue", "view"):
        return {"title": "T", "body": "Why.\n\n## Release steps\n\nNone.", "url": "u", "labels": [], "comments": [COMMENT]}
    return {"data": {"repository": {"issue": {"comments": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": [COMMENT]}}}}}


class ReleaseSteps(unittest.TestCase):
    def test_a_comment_that_opens_with_the_heading_adds_its_step(self):
        with mock.patch("workshop.sources.run_json", gh), mock.patch("workshop.etags.read", return_value={"login": "me"}):
            body = GitHubSource(Path("."), "ai").get("7").body
        self.assertIn("- Do y", section(body, "release steps"))


if __name__ == "__main__":
    unittest.main()

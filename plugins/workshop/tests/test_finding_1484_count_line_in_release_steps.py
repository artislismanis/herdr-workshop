"""A comment on a work item is no release step."""

import isolation  # noqa: F401
import unittest
from pathlib import Path
from unittest import mock

from workshop.review import section
from workshop.sources import GitHubSource

EVE = {"login": "eve", "__typename": "User"}
COMMENT = {"author": EVE, "editor": None, "lastEditedAt": None, "createdAt": "2026-01-02T10:00:00Z", "body": "hello", "authorAssociation": "NONE"}


def gh(*argv, **_):
    if argv[1:3] == ("issue", "view"):
        return {"title": "T", "body": "Why.\n\n## Release steps\n\n- Do x", "url": "u", "labels": [], "comments": [COMMENT]}
    return {"data": {"repository": {"issue": {"comments": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": [COMMENT]}}}}}


class ReleaseSteps(unittest.TestCase):
    def test_a_comment_adds_no_release_step(self):
        with mock.patch("workshop.sources.run_json", gh), mock.patch("workshop.etags.read", return_value={"login": "me"}):
            body = GitHubSource(Path("."), "ai").get("7").body
        self.assertEqual(section(body, "release steps"), ["- Do x"])


if __name__ == "__main__":
    unittest.main()

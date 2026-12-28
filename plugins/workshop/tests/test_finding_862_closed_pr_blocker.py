import isolation  # noqa: F401

import unittest
from unittest import mock

import test_blocking
from workshop.sources import JiraSource


class ClosedPr(test_blocking.World):
    other = test_blocking.OtherRepos.other
    save_config = test_blocking.OtherRepos.save_config

    def test_a_blocker_with_a_closed_pr_in_one_repo_and_a_merged_run_in_another_holds_nothing(self):
        link = {"type": {"inward": "is blocked by"}, "inwardIssue": {"key": "DE-1", "fields": {"status": {"name": "In Progress", "statusCategory": {"key": "indeterminate"}}}}}

        def call(source, method, path, body=None):
            if path == "myself":
                return {"accountId": "me", "displayName": "Me"}
            if path.startswith("search/jql"):
                return {"issues": [{"key": "DE-2", "fields": {"summary": "Second", "labels": ["ai", "r", "size-s", "risk-low"], "priority": None}}] if source.repo_name == "r" else []}
            if "changelog" in path:
                return {"values": [], "isLast": True}
            return {"fields": {"creator": {"accountId": "me"}, "created": test_blocking.AT, "comment": {"comments": []}, "issuelinks": [link], "labels": ["ai", "r", "size-s", "risk-low"], "attachment": []}}

        self.table.update(source="jira")
        self.cfg["jira"] = {"base_url": "https://x.test", "email": "me@x.test", "token": "t"}
        self.other(source="jira")
        with mock.patch.object(JiraSource, "_call", call):
            self.look()
            self.run_of("DE-1", repo="r", merged_by="me")
            closed = self.run_of("DE-1", repo="other")
            closed.conclude("closed")
            self.store.save(closed)
            self.assertEqual((self.tick(), self.status()), (["DE-2"], {}))


if __name__ == "__main__":
    unittest.main()

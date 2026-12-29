"""A free slot with blocked Jira work items, from the poll to the slot look, with a stand-in for Jira."""

import isolation  # noqa: F401
import unittest
import urllib.parse
from unittest import mock

import test_blocking
from workshop.features import slots
from workshop.sources import JiraSource
from workshop.store import SNAPSHOT


class Jira(test_blocking.World):
    def setUp(self):
        super().setUp()
        self.blocked, self.asked = {"DE-2": {"DE-1": ("In Progress", "indeterminate")}}, []
        self.cfg["jira"] = {"base_url": "https://x.test", "email": "me@x.test", "token": "t", "unblocked": ["Released"]}
        self.table.update(source="jira", max_open_prs=1)
        patch = mock.patch.object(JiraSource, "_call", lambda source, method, path, body=None: self.call(path))
        patch.start()
        self.addCleanup(patch.stop)
        self.run_of("DE-9", stands="wait", pr="https://github.com/o/r/pull/9")

    def call(self, path):
        """Like Jira, it gives only the fields a read asks for."""
        self.asked.append(path)
        if path == "myself":
            return {"accountId": "me", "displayName": "Me"}
        if "changelog" in path:
            return {"values": [], "isLast": True}
        wanted = urllib.parse.parse_qs(path.partition("?")[2])["fields"][0].split(",")

        def fields(key):
            links = [{"type": {"inward": "is blocked by"}, "inwardIssue": {"key": one, "fields": {"status": {"name": name, "statusCategory": {"key": category}}}}} for one, (name, category) in self.blocked[key].items()]
            found = {"summary": key, "labels": ["ai", "r", "size-s", "risk-low"], "priority": None, "issuelinks": links, "creator": {"accountId": "me"}, "created": test_blocking.AT, "comment": {"comments": []}, "attachment": []}
            return {name: found[name] for name in wanted if name in found}

        if path.startswith("search/jql"):
            return {"issues": [{"key": key, "fields": fields(key)} for key in self.blocked]}
        return {"fields": fields(path.partition("/")[2].partition("?")[0])}

    def slot(self):
        """What a slot reads as after a poll and a tick."""
        self.look()
        self.assertEqual(self.tick(), [])
        return slots.look(self.engine, self.cfg)

    def test_a_blocked_work_item_at_the_open_pr_cap_reads_blocked(self):
        self.assertEqual(self.slot(), ("blocked", ""))

    def test_a_ready_work_item_beside_it_at_the_cap_reads_held_and_is_named(self):
        self.blocked["DE-3"] = {}
        self.assertEqual(self.slot(), ("held", "r/DE-3: 1 open PRs, at max_open_prs"))

    def test_a_blocker_that_is_over_leaves_a_ready_work_item(self):
        held = ("held", "r/DE-2: 1 open PRs, at max_open_prs")
        for status in (("Done", "done"), ("Released", "indeterminate")):
            self.blocked["DE-2"]["DE-1"] = status
            with self.subTest(status=status):
                self.assertEqual(self.slot(), held)
        self.blocked["DE-2"]["DE-1"] = ("In Progress", "indeterminate")
        self.assertEqual(self.slot(), ("blocked", ""))
        self.run_of("DE-1", merged_by="me")
        self.assertEqual(self.slot(), held)

    def test_max_waiting_alone_reads_blocked_until_one_is_ready(self):
        with mock.patch.object(slots, "your_pile", return_value="1 waiting on you"):
            self.assertEqual(self.slot(), ("blocked", ""))
            self.blocked["DE-3"] = {}
            self.assertEqual(self.slot(), ("held", "max_waiting"))

    def test_one_of_several_sources_keeps_its_prefix(self):
        self.table.pop("source")
        self.table["sources"] = [{"provider": "github"}, {"provider": "jira"}]
        self.assertEqual(self.slot(), ("blocked", ""))
        self.run_of("jira:DE-1", merged_by="me")
        self.assertEqual(self.slot(), ("held", "r/jira:DE-2: 1 open PRs, at max_open_prs"))

    def test_the_poll_makes_one_call_and_the_look_none(self):
        self.look()
        self.assertEqual(len(self.asked), 1)
        self.tick()
        self.asked.clear()
        slots.look(self.engine, self.cfg)
        self.assertEqual(self.asked, [])

    def test_the_saved_blockers_change_neither_the_order_nor_the_status(self):
        self.look()
        self.assertNotIn("links", self.store.read(SNAPSHOT)["repos"]["r"])
        self.assertEqual(self.status(), {})
        self.tick()
        self.assertEqual(self.status(), {"r/DE-2": "1 open PRs, at max_open_prs"})


if __name__ == "__main__":
    unittest.main()

"""A merge on a base whose classic protection GitHub shows to an admin alone. Only `gh` is faked, so the real reads run."""

import isolation  # noqa: F401
import contextlib
import io
import random
import unittest
from types import SimpleNamespace
from unittest import mock

from workshop.backlog import ready_to_merge
from workshop.prs import review_base
from workshop.shell import Offline, ToolError
from workshop.tools import Tools
from workshop.without_me import not_ready

URL, BELOW = "https://github.com/o/r/pull/9", "https://github.com/o/r/pull/8"
REFUSED = ToolError("gh: Resource not accessible by personal access token (HTTP 403)")
ASKS = ({"required_approving_review_count": 1}, {"require_code_owner_review": True}, {"require_last_push_approval": True}, {"required_reviewers": [{"minimum_approvals": 1}]})


def ruleset(**more):
    return [{"type": "pull_request", "parameters": {"required_approving_review_count": 0} | more}]


class GitHub(Tools):
    """`main` with classic protection, and PR 9 on it or on PR 8. `classic` is what an admin is shown, or the error others get."""

    def __init__(self, decision="", below=None, rules=(), classic=REFUSED, approved=False):
        self.decisions = {URL: decision} | ({} if below is None else {BELOW: below})
        self.rules, self.classic, self.approved = rules, classic, approved
        self.checks, self.blockers, self.open_threads = lambda url: ("h", []), lambda url: [], lambda url: 0

    def json(self, *argv, **_):
        if argv[1:3] == ("pr", "view"):
            reviews = [{"state": "APPROVED"}] if self.approved and argv[3] == URL else []
            return {"isDraft": False, "reviewDecision": self.decisions[argv[3]], "baseRefName": "lower" if BELOW in self.decisions and argv[3] == URL else "main", "latestReviews": reviews}
        path = argv[2].split("?")[0].removeprefix("repos/o/r/")
        layers = [{"number": number, "state": "open", "html_url": url, "base": {"ref": base}} for number, url, base in ((8, BELOW, "main"), (9, URL, "lower"))]
        stack = {"number": 1, "open": True, "pull_requests": layers}
        found = {
            "stacks": [[stack] if BELOW in self.decisions else []], "stacks/1": stack, "rules/branches/main": self.rules,
            "branches/main": {"protected": True, "protection": {"enabled": True}}, "branches/main/protection": self.classic,
        }[path]
        if isinstance(found, Exception):
            raise found
        return found

    def answers(self, not_ready=not_ready, ready_to_merge=ready_to_merge, url=URL):
        """What a merge waits for, and whether the list has the PR as ready to merge."""
        pr = {"url": url, "base": "main", "mine": True, "move": "others", "state": "awaiting review", "checks": "SUCCESS", "waiting_on": [], "decision": self.decisions[url]}
        with mock.patch("workshop.tools.run_json", self.json), contextlib.redirect_stdout(io.StringIO()):
            return not_ready(SimpleNamespace(tools=self), url, False), ready_to_merge([pr], self)[0]["state"] == "ready to merge"


def old_not_ready(engine, url, admin):
    """The end of not_ready() before it told a single PR from a stack, less the holds the fake never has."""
    states = {layer: engine.tools.pr_state(layer, fresh=True) for layer in [*(one["html_url"] for one in engine.tools.open_below(url)), url]}
    if not (missing := [layer for layer, pr in states.items() if pr["reviewDecision"] != "APPROVED"]):
        return ""
    if any(states[layer]["reviewDecision"] for layer in missing):
        return f"{missing[0]} isn't approved"
    base = review_base(engine.tools, url, states[url]["baseRefName"], len(states) > 1)
    try:
        return f"{missing[0]} isn't approved" if engine.tools.review_asked(url, base) else ""
    except Offline:
        raise
    except ToolError as failed:
        return f"workshop can't read whether {base} asks for a review: {failed}"


def old_ready_to_merge(prs, tools):
    for pr in prs:
        try:
            if not pr["decision"] and not tools.review_asked(pr["url"], review_base(tools, pr["url"], pr["base"], bool(tools.open_below(pr["url"])))):
                pr["state"] = "ready to merge"
        except ToolError:
            pass
    return prs


class ClassicProtection(unittest.TestCase):
    def test_a_single_pr_merges_on_a_blank_decision_and_waits_on_any_other(self):
        self.assertEqual(GitHub().answers(), ("", True))
        for decision in ("REVIEW_REQUIRED", "A_NEW_WORD"):
            with self.subTest(decision):
                self.assertEqual(GitHub(decision).answers(), (f"{URL} isn't approved", False))

    def test_a_ruleset_that_asks_for_code_owners_alone_still_stops_it(self):
        self.assertEqual(GitHub(rules=ruleset(require_code_owner_review=True)).answers(), (f"{URL} isn't approved", False))

    def test_a_stack_waits_for_the_person_whatever_its_bottom_layer_says(self):
        for below, why in (("", "can't read whether main asks for a review"), ("REVIEW_REQUIRED", f"{BELOW} isn't approved"), ("APPROVED", "can't read whether main asks for a review")):
            with self.subTest(below=below):
                waits, ready = GitHub(below=below).answers()
                self.assertIn(why, waits)
                self.assertFalse(ready)

    def test_the_bottom_layer_of_a_stack_merges_alone_as_a_single_pr(self):
        self.assertEqual(GitHub(below="").answers(url=BELOW), ("", True))

    def test_rulesets_that_cannot_be_read_stop_a_single_pr(self):
        waits, ready = GitHub(rules=REFUSED).answers()
        self.assertIn("can't read whether main asks for a review", waits)
        self.assertFalse(ready)
        with self.assertRaises(Offline):
            GitHub(rules=Offline("offline")).answers()

    def worlds(self):
        pick = random.Random(1758)
        for _ in range(1000):
            yield {
                "decision": pick.choice(["", "", "REVIEW_REQUIRED", "APPROVED"]), "below": pick.choice([None, "", "REVIEW_REQUIRED", "APPROVED"]), "approved": pick.random() < 0.2,
                "rules": pick.choice([[], ruleset(), ruleset(**pick.choice(ASKS)), ruleset() + ruleset(**pick.choice(ASKS)), REFUSED]), "classic": pick.choice([{}, {"required_pull_request_reviews": {}}, REFUSED]),
            }

    def test_no_unapproved_pr_merges_where_a_ruleset_asks_for_a_review_or_cannot_be_read(self):
        for world in self.worlds():
            unapproved = world["decision"] != "APPROVED" and not world["approved"] or world["below"] not in (None, "APPROVED")
            if world["rules"] in ([], ruleset()) or not unapproved:
                continue
            with self.subTest(world):
                waits, ready = GitHub(**world).answers()
                self.assertTrue(waits)
                self.assertFalse(ready)

    def test_a_stack_gets_the_answers_it_got_before(self):
        for world in self.worlds():
            if world["below"] is not None:
                with self.subTest(world):
                    self.assertEqual(GitHub(**world).answers(), GitHub(**world).answers(lambda *args: old_not_ready(*args), old_ready_to_merge))


if __name__ == "__main__":
    unittest.main()

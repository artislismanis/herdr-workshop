"""A held PR is a merge for you only once its checks and reviews have passed: features/key_files.md."""

import isolation  # noqa: F401
import contextlib
import io
import unittest

import test_key_files
from test_merge_by_tick import RUNNING, TOP, URL
from workshop.features import asks


def merges(case, **prs):
    """The PRs that needs-you lists as a merge. `asks.listing` is stubbed for a stack, so this reads what it is made of."""
    case.engine.store.write("board.json", {"prs": {"items": [{"repo": "repo", "number": int(url.rsplit("/", 1)[-1]), "title": "A change", "url": url, "head": head, "mine": True, "move": "you", "state": "draft", "checks": checks, "updated": "2026-11-01T10:00:00Z"} for url, head, checks in prs["items"]]}})
    case.tick()
    with contextlib.redirect_stdout(io.StringIO()):
        return [one.url for one in asks.gather(case.engine, case.cfg(), set()) if one.kind == "merge"]


class Asked(test_key_files.Keys):
    def test_a_held_pr_with_changes_requested_is_no_merge_for_you(self):
        self.holds("CLAUDE.md")
        self.tools.pr["reviewDecision"] = "CHANGES_REQUESTED"
        self.assertEqual(merges(self, items=[(URL, "a1", "SUCCESS")]), [])


class Layers(test_key_files.Stacked):
    def test_a_layer_whose_checks_run_is_no_merge_for_you(self):
        self.changes[URL] = [test_key_files.changed("CLAUDE.md")]
        self.checks[TOP] = RUNNING
        self.assertNotIn(TOP, merges(self, items=[(URL, "a1", "SUCCESS"), (TOP, "b1", "PENDING")]))


for cls in (Asked, Layers):
    for name in [name for name in dir(cls) if name.startswith("test_") and name not in cls.__dict__]:
        setattr(cls, name, None)  # its tests run in their own file
del cls  # pytest would run its tests again under this name


if __name__ == "__main__":
    unittest.main()

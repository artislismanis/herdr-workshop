"""Your dropped go on a key file PR is asked again, however the delivery run spells the link: features/merge_by_tick.md, "Shared holds"."""

import isolation  # noqa: F401
import unittest
from types import SimpleNamespace

from test_merge_by_tick import URL
from test_odd_pr_link import Fixture
from workshop.boardview import Row
from workshop.engine_base import DROPPED, KEY_HELD
from workshop.features import asks
from workshop.store import SNAPSHOT


class Finding(Fixture):
    def cards(self, link):
        self.change(pr=link)
        ready = {"url": URL, "title": "A change", "head": "a1", "mine": True, "move": "you", "state": "ready to merge", "repo": "repo", "number": 9, "author": "me", "checks": "SUCCESS", "threads": 0, "reviews": {}, "waiting_on": [], "beaten": [], "updated": "2026-11-01T10:00:00Z"}
        self.engine.store.write(SNAPSHOT, {"prs": {"items": [ready]}})
        self.engine.store.write(DROPPED, {URL: {"why": f"it changes key files, which {KEY_HELD}"}})
        runs = self.engine.store.all()
        rows = [Row(("repo", r.key), r.key, "Delivery", "Needs you", r, people=[r]) for r in runs]
        standing = SimpleNamespace(rows=rows, tick_merges=SimpleNamespace(left=lambda url: ""), dozes=lambda *_: False)
        return [(one.kind, one.ask) for one in asks.gather(self.engine, self.cfg(), set(), asks.Seen(standing, runs, [], {}, []))]

    def test_the_dropped_go_is_asked_again(self):
        asked = [("merge", "Your go on #9 was dropped. Merge it?")]
        self.assertEqual(self.cards(URL), asked)
        self.assertEqual(self.cards("https://github.com/o/r/pull/09"), asked)


if __name__ == "__main__":
    unittest.main()

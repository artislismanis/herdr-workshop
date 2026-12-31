"""A typed go for a PR below is never used up by a merge above it that only waits and then forgets the go. features/typed_go.md."""

import isolation  # noqa: F401
import contextlib
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_typed_go as typed  # noqa: E402
import test_without_me as without_me  # noqa: E402
from workshop.engine_base import MERGING  # noqa: E402
from workshop.features import question_guard  # noqa: E402
from workshop.merging import finish_merges  # noqa: E402
from workshop.shell import ToolError  # noqa: E402

LOWER = "https://github.com/o/r/pull/8"


class LayerBelow(typed.Merged):
    def test_a_go_for_a_pr_below_merges_it_or_still_counts(self):
        """The merge above waits for its checks at first, so the tick ends it. By then the go must be on the saved merge, or unused."""
        table, act = without_me.BOTH, ("merge",)
        self.stack(LOWER)
        self.prs["8"] = typed.PULL | {"url": LOWER}
        for risk, text in (("risk-low", ""), ("risk-high", "merge #8")):  # the first needs no go, and proves the rest of the setup merges
            with self.subTest(risk):
                self.tools.closes = lambda url, risk=risk: {"8": ["size-s", risk]}
                target = {"base": "layer1", "onto": "main", "below": [LOWER]}
                self.engine.store.write(MERGING, {typed.URL: without_me.WAITS | {"no_go": True, "branch": "layer1", "target": target, "since": self.engine.clock()}})
                if text:
                    self.type(text, table)
                with contextlib.suppress(ToolError):  # a refusal is fine, as it gives the go back
                    self.go(table, act=act)
                self.assertEqual(self.merged, [])
                unused = bool(question_guard.kept(self.engine, "merge", "o/r#8"))
                self.engine.store.write(MERGING, {url: entry | {"since": -9e5} for url, entry in self.engine.store.read(MERGING).items()})
                finish_merges(self.engine, self.cfg(table, act))
                self.assertTrue(self.merged or unused, "the go was used up and nothing merged")
                self.merged.clear()

    def test_a_go_typed_again_for_a_pr_below_counts_as_held_by_the_merge_that_has_the_first_one(self):
        table = without_me.BOTH
        self.stack(LOWER)
        self.prs["8"] = typed.PULL | {"url": LOWER}
        self.tools.closes = lambda url: {"8": ["size-s", "risk-high"]}
        self.type("merge #8", table)
        go = question_guard.kept(self.engine, "merge", "o/r#8")
        entry = without_me.WAITS | {"no_go": True, "branch": "layer1", "target": {"base": "layer1", "onto": "main", "below": [LOWER]}, "since": self.engine.clock(), "typed": {"o/r#8": {"head": go["head"], "title": go["title"], "cell": go["rated"], "go": "the first"}}}
        self.engine.store.write(MERGING, {typed.URL: entry})
        self.go(table, act=("merge",))
        self.assertEqual((self.merged, self.engine.store.read(MERGING), question_guard.kept(self.engine, "merge", "o/r#8")), ([], {typed.URL: entry}, {}))


for name in filter(lambda name: name.startswith("test_"), dir(typed.Merged)):
    setattr(LayerBelow, name, None)  # those run in their own file

if __name__ == "__main__":
    unittest.main()

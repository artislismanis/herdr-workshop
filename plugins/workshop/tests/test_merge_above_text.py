"""The `merge-after` help must not say a merge above lands a layer where workshop refuses that merge."""

import isolation  # noqa: F401
import contextlib
import io
import unittest

from test_merge_wait import LOWER, URL, Waits, ours  # noqa: E402
from workshop import __main__ as cli  # noqa: E402
from workshop.engine_base import Stop  # noqa: E402
from workshop.merging import merge  # noqa: E402
from workshop.shell import ToolError  # noqa: E402


class MergeAbove(Waits):
    def test_the_merge_after_text_holds_for_a_run_that_sits_on_this_one(self):
        lower = ours("DE-8")
        lower.pr, lower.merge_after = LOWER, "the build is out"
        self.engine.store.save(lower)
        upper = ours("DE-9")
        upper.pr, upper.below = URL, "DE-8"
        self.engine.store.save(upper)
        self.tools.stacked, self.tools.below = True, (LOWER,)
        with self.assertRaisesRegex((Stop, ToolError), "sits on the PR for DE-8"):
            merge(self.engine, self.cfg, URL)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.dispatch(["merge-after", "--help"]), 0)
        self.assertNotIn("In a stack, `workshop merge` of a PR above merges this one too, with no check of the order.", out.getvalue())


if __name__ == "__main__":
    unittest.main()

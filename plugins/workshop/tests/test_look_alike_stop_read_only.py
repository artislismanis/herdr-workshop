"""A look-alike name stops a run while its read-only agent works: docs/reference/operator.md, "Changes left by a read-only step"."""

import isolation  # noqa: F401
import unittest

from fakes import Case

OPERATOR = {"person": False, "who": "The Operator"}
SAID = "tasks is read-only but changed files."


class LookAlikeStop(Case):
    def test_what_a_read_only_agent_changed_before_a_look_alike_stop_is_seen_on_a_retry(self):
        for left in ("commit", "edit"):
            with self.subTest(left):
                self.setUp()
                run = self.start()
                self.assertEqual((run.current["id"], run.phase, run.current.get("read_only")), ("tasks", "prompted", True))
                if left == "commit":
                    self.tools.heads[0] = "c0mm1t"
                else:
                    self.tools.changed = [" M a.py"]
                self.tools.shadow = "The clone has a tag named origin/main."
                run = self.engine.advance(run)
                self.assertEqual(run.stands, "stop")
                self.tools.shadow = ""
                if SAID not in run.reason:
                    run = self.engine.retry(run, "", **OPERATOR)
                self.assertEqual(run.stands, "stop")
                self.assertIn(SAID, run.reason)


if __name__ == "__main__":
    unittest.main()

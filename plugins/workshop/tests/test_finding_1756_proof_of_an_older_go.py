"""The line of a go that the person took back proves no later go with the same words. features/typed_go.md, "What proves you typed it"."""

import isolation  # noqa: F401
import unittest

import test_typed_go as typed


class ProofOfAnOlderGo(typed.Typed):
    def test_a_scheduled_go_is_not_proven_by_the_line_of_one_the_person_took_back(self):
        self.gate()
        for text in ("approve #1", "stop", "approve #1"):  # the last one is of a schedule
            self.turn += 1
            self.heard(text)
        self.write(typed.user("approve #1"), typed.user("stop"), typed.user("approve #1", None) | {"isMeta": True, "promptSource": "system", "turnOrigin": "scheduled"})
        self.assertNotEqual(self.run_main("approve", "1")[0], 0)
        self.assertTrue(self.waits())


if __name__ == "__main__":
    unittest.main()

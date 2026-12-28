"""A live check spends money, so none starts from an edit that the guard of the source holds back."""

import isolation  # noqa: F401
import contextlib
import unittest

import test_live_check as base
from workshop.engine import Stop
from workshop.sources import WorkItem


class LateLiveCheck(unittest.TestCase):
    URL = base.Release.URL
    setUp = base.Release.setUp
    land = base.Release.land
    events = base.Release.events

    def checks(self, reason):
        """The live checks that start once the PR merges, where the description got a live check line after the yes."""
        self.source.guard = lambda key, below="": reason
        description = f"Do it.\n\n## Release steps\n\n{base.LINE}"
        self.source.get = lambda key: WorkItem(key, "Title", description, description=description)
        with contextlib.suppress(Stop):
            self.land("- Check it by hand")
        return len(self.events("live_check"))

    def test_a_live_check_in_a_description_that_nobody_holds_back_starts(self):
        self.assertEqual(self.checks(""), 1)

    def test_a_live_check_added_by_someone_else_after_the_yes_starts_nothing(self):
        self.assertEqual(self.checks("eve changed its title or description after your yes"), 0)


if __name__ == "__main__":
    unittest.main()

"""A run on broken code that ends at its time limit proves nothing: features/breaks.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import breaking  # noqa: E402
from workshop.breaking import NOTICED, UNTRIED  # noqa: E402
from test_breaking import COMMANDS, Repo  # noqa: E402


class SlowFixture(Repo):
    def test_a_test_that_asserts_nothing_never_counts_as_noticing_in_this_round_or_the_next(self):
        self.write("access.py", 'ADMIN = "root"\n\ndef allowed(user):\n    if user != ADMIN:\n        return False\n    return True\n')
        self.write("tests/test_access.py", """
            import time

            import pytest
            from access import allowed

            @pytest.fixture(scope="module")
            def database():
                time.sleep(10)

            def test_first(database):
                pass

            def test_allowed(database):
                allowed("guest")
            """)
        job = self.job()
        with mock.patch.object(breaking, "SPARE", 0.0):  # so the fixture alone takes a run past its limit
            result = breaking.breaks(job)
        tried = {one.what: (one.result, one.why) for one in result["breaks"] if one.why != breaking.NO_TEST}
        late = (UNTRIED, "its tests ran past their time limit")
        self.assertEqual(tried, {"`allowed` does nothing": late, "check taken out: `if user != ADMIN` made `if False`": late, "`return False` made `return True`": late}, breaking.render(result))

        last, _ = breaking.load(Path(job["out"]))
        found, _ = breaking.changes(self.repo, breaking.changed(self.repo, self.base, job["tree"]), COMMANDS)
        breaking._carry(self.repo, job["tree"], last, found, [])
        self.assertNotIn(NOTICED, [change.found.result for change in found])


if __name__ == "__main__":
    unittest.main()

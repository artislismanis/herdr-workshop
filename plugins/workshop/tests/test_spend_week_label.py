import isolation  # noqa: F401
import unittest

from test_dashboard import SPEND, figures, spent


class WeekLabel(unittest.TestCase):
    def test_a_week_that_ends_days_ago_is_not_called_the_last_7_whole_days(self):
        found = figures(SPEND, [spent(ago) for ago in range(10, 30)])[0]
        self.assertNotIn("Last 7 whole days", found)

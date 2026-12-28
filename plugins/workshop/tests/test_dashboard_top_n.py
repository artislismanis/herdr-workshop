import isolation  # noqa: F401
import unittest

from test_dashboard import ITEMS, figures, spent


class TopTen(unittest.TestCase):
    def test_the_ten_dearest_work_items_and_no_spend_without_one(self):
        log = [spent(1 + n % 3, n, work_item=str(n), work_repo="r") for n in range(1, 13)]
        log += [spent(1, 500, work_item="none", work_repo="none"), spent(1, 500, work_item=None, work_repo=None)]
        rows = figures(ITEMS, log)
        self.assertEqual([tuple(row.values()) for row in rows], [(str(n), "r", n) for n in range(12, 2, -1)])

    def test_one_number_in_two_repos_is_two_work_items_over_all_its_days(self):
        log = [spent(1, 2, work_item="7", work_repo="a"), spent(2, 3, work_item="7", work_repo="a"), spent(1, 4, work_item="7", work_repo="b")]
        self.assertEqual([(row["Repo"], row["Spend"]) for row in figures(ITEMS, log)], [("a", 5), ("b", 4)])


if __name__ == "__main__":
    unittest.main()

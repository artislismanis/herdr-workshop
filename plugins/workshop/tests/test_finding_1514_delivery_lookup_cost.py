"""Finding F1 of the AI review of #1514: looking for the delivery of a PR costs little on runs that are over."""

import isolation  # noqa: F401
import time
import unittest

from workshop.merging import delivered
from workshop.store import Run

URL = "https://github.com/some-owner/some-repository/pull/{}"


def best(work):
    times = []
    for _ in range(5):
        began = time.perf_counter()
        for _ in range(50):
            work()
        times.append(time.perf_counter() - began)
    return min(times)


class Finding(unittest.TestCase):
    def test_a_run_that_is_over_costs_about_a_state_check(self):
        runs = [Run("repo", str(n), "/nowhere", "main", {"name": "p", "steps": []}, pr=URL.format(n), stands="finished", outcome="merged") for n in range(500)]
        checks = best(lambda: [r for r in runs if r.repo == "repo" and r.stands == "finished" and r.over])
        found = best(lambda: delivered(runs, "repo", URL.format(9999)))
        self.assertLess(found, checks * 4)


if __name__ == "__main__":
    unittest.main()

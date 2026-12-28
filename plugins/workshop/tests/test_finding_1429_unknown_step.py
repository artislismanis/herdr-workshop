"""`gh` can give the whole log of a job as `UNKNOWN STEP`, runner lines and all, and the run still holds: features/red_base.md."""
import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_red_base as red  # noqa: E402


def whole(worker, region):
    """The `test` job as `gh run view --job <id> --log-failed` can give it."""
    return ["Current runner version: '2.338.2'", "##[group]Runner Image Provisioner", f"Worker ID: {{{worker}}}", f"Region: {region}", "##[endgroup]", "Complete job name: test", *red.SUMMED, "Cleaning up orphan processes"]


class UnknownStep(red.Held):
    def judged(self, ours, theirs):
        """One failed test on both sides. A side given runner lines has its `test` job log as `UNKNOWN STEP`."""
        run = self.at_ci()
        self.base_red(red.TEST)
        self.pr_red(red.TEST)
        for at, said in ((red.link(5, 59), ours), (red.link(1, 19), theirs)):
            if said:
                self.tools.logs[at] = red.log("test", "UNKNOWN STEP", whole(*said))
        return self.later(run)

    def test_the_test_job_holds_the_run_whichever_side_has_no_step_names(self):
        for why, ours, theirs in (("both", ("a1", "centralus"), ("b2", "eastus")), ("pr", ("a1", "centralus"), None), ("base", None, ("b2", "eastus"))):
            with self.subTest(why=why):
                self.setUp()
                self.assert_waits(self.judged(ours, theirs))


if __name__ == "__main__":
    unittest.main()

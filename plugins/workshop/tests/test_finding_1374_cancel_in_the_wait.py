"""A cancel holds while the tick waits for the checks that leaving draft started."""

import isolation  # noqa: F401
import contextlib
import io
import unittest

import test_merge_soon
from test_merge_by_tick import GREEN, URL
from workshop.merging import cancel


class CancelInTheWait(test_merge_soon.Soon):
    def test_a_merge_cancelled_during_the_wait_is_not_saved_again(self):
        self.tick()
        self.update_lands()
        self.tip = GREEN
        said = []

        def wait(seconds):
            if not said:
                with contextlib.redirect_stdout(io.StringIO()):
                    said.append(cancel(self.engine, self.cfg(), URL))
                self.tools.ci = [*GREEN, test_merge_soon.EXTRA]

        self.engine.wait = wait
        self.finish()
        self.assertEqual(said, [f"Cancelled the merge of {URL}."])
        self.assertEqual((self.saved(), self.merged), (None, []))


for name in [name for name in vars(test_merge_soon.Soon) if name.startswith("test_")]:
    setattr(CancelInTheWait, name, CancelInTheWait.__dict__.get(name))


if __name__ == "__main__":
    unittest.main()

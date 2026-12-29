"""An install that lands while `merge-soon` waits for the lock doesn't end the fast look."""

import isolation  # noqa: F401
import contextlib
import io
import unittest
from unittest import mock

import test_merge_soon
from test_merge_by_tick import GREEN
from workshop.engine_base import CI_SETTLE
from workshop.features import merge_soon
from workshop.launch import MOVED
from workshop.shell import ToolError


class InstallAtTheLock(test_merge_soon.Soon):
    def test_a_process_on_the_new_code_takes_over(self):
        self.tick()
        self.update_lands()
        self.tip, self.now = GREEN, self.now + CI_SETTLE
        code = [merge_soon.STARTED]

        def locked(work):  # what the lock does once the code on disk has changed
            code[0] = "new"
            raise ToolError(MOVED)

        self.engine.wait = lambda seconds: None
        with mock.patch.object(merge_soon, "config", lambda: self.cfg()), mock.patch.object(merge_soon.schedule, "show", return_value="on, every 5min"), mock.patch.object(merge_soon, "on_its_own") as restarted, mock.patch.object(merge_soon, "code_commit", lambda: code[0]), contextlib.redirect_stdout(io.StringIO()), contextlib.suppress(ToolError):
            merge_soon.merge_soon(self.engine, self.cfg(), ["merge-soon"], locked)
        restarted.assert_called_once_with("merge-soon")


for name in [name for name in vars(test_merge_soon.Soon) if name.startswith("test_")]:
    setattr(InstallAtTheLock, name, InstallAtTheLock.__dict__.get(name))


if __name__ == "__main__":
    unittest.main()

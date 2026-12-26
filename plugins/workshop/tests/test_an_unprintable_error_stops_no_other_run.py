"""An error whose text the output can't print costs its own run alone."""

import isolation  # noqa: F401
import contextlib
import io
import unittest
from unittest import mock

import test_pre_existing_tests as base
from test_pre_existing import pipeline
from workshop import tick
from workshop.store import Run


class Unprintable(base.Old):
    def test_the_run_after_it_still_moves(self):
        for key in ("a", "b"):
            self.engine.store.save(Run(repo=self.NAME, key=key, repo_path=str(self.repo), base="main", pipeline=pipeline("build"), stands="working"))
        moved = []

        def advance(run):
            if run.key == "a":
                raise TypeError("odd \udcff")
            moved.append(run.key)
            return run

        strict = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")  # as the journal's stream is, unlike a `StringIO`
        with mock.patch.object(self.engine, "advance", advance), contextlib.redirect_stdout(strict):
            tick.advance_all(self.engine)
        self.assertEqual(moved, ["b"])


if __name__ == "__main__":
    unittest.main()

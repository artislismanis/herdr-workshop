"""A cancel or a refusal that meets a run file it can't read is never lost: docs/reference/run-files.md, "A run file that can't be read"."""

import isolation  # noqa: F401
import contextlib
import io
import json
import unittest
from unittest import mock

from cli_patch import cli_patch
from fakes import Case, to_draft
from workshop.engine_base import CANCELLED, MERGING
from workshop.merging import cancel, merge_listed, tell_run
from workshop.store import Run

URL = "https://github.com/o/r/pull/9"


class CancelPastALeftOutRun(Case):
    def test_the_go_stays_waiting_or_is_marked_as_cancelled(self):
        self.engine.store.save(Run("other", "DE-0", "/x", "main", {"name": "x", "steps": []}))
        entry = {"approved": "a1", "from": "a1", "base": "b1", "branch": "main", "checks": ["ci"], "since": self.now, "rounds": 0, "run": "other/DE-0", "ready": True}
        self.engine.store.write(MERGING, {URL: entry})
        self.engine.store.path("other", "DE-0").write_text("{", encoding="utf-8")
        with cli_patch("repo_of", return_value=("repo", "9")), contextlib.suppress(ValueError):
            cancel(self.engine, {"repos": {"repo": {"path": str(self.root)}}}, URL)
        self.assertTrue(URL in self.engine.store.read(MERGING) or URL in self.engine.store.read(CANCELLED))


class RefusalPastALeftOutRun(Case):
    def test_a_refused_listed_pr_is_not_merged_once_the_file_is_mended(self):
        merges = []
        self.tools.required, self.tools.open_threads = ("ci",), lambda url: 0
        self.tools.pr_state = lambda url, fresh=False: {"state": "OPEN", "isDraft": False, "baseRefName": "main", "reviewDecision": ""}
        self.tools.checks = lambda url: ("a1", [{"name": "ci", "state": "SUCCESS", "link": ""}])
        self.tools.against_base = lambda url, head: {"behind": 0, "base": "base1", "branch": "main", "mergeable": "MERGEABLE"}
        self.tools.merge = lambda url, admin, sha: merges.append(url)
        self.tools.approve = lambda url, body: None
        self.engine.person, self.engine.wait, self.engine.answer = True, lambda seconds: None, mock.Mock()
        cfg = {"repos": {"repo": {"merge": "admin", "path": str(self.root)}}}
        lister = self.engine.start("repo", "DE-0", self.root, "main", to_draft(), self.source)
        folder = self.engine.store.files(lister)
        (folder / "merges.md").write_text(f"{URL}\n", encoding="utf-8")
        (folder / "merge-heads.json").write_text(json.dumps({URL: "a1"}), encoding="utf-8")
        path = self.engine.store.path("repo", "DE-0")
        good = path.read_bytes()
        with cli_patch("repo_of", return_value=("repo", "9")), contextlib.redirect_stdout(io.StringIO()):
            path.write_text("{", encoding="utf-8")
            with contextlib.suppress(ValueError):
                tell_run(self.engine, cfg, URL, "repo/DE-0", "its checks failed")
            path.write_bytes(good)
            with contextlib.suppress(Exception):  # a list with nothing left to merge says so
                merge_listed(self.engine, cfg, self.engine.store.load("repo", "DE-0"))
        self.assertEqual(merges, [])


if __name__ == "__main__":
    unittest.main()

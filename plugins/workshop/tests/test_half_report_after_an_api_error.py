"""A report begun before an API error broke the turn off is not a finished step."""

import isolation  # noqa: F401
import json
import time
import unittest

import test_operator_act_done


class HalfReportAfterAnApiError(test_operator_act_done.Limited):
    def test_a_build_broken_off_by_a_server_error_is_not_done(self):
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual(run.current["id"], "build", run.reason)
        (self.kept() / "build.md").write_text("## What changed\n\nHalf of it.\n", encoding="utf-8")
        at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.now + 5))
        error = {"type": "assistant", "timestamp": at, "error": "server_error", "isApiErrorMessage": True, "message": {"id": "m", "content": [{"type": "text", "text": "API Error"}]}}
        (self.folder / "s.jsonl").write_text(json.dumps(error), encoding="utf-8")
        self.now += 60
        self.idle(run)
        run = self.engine.advance(run)
        self.assertEqual(run.current["id"], "build", run.reason)


if __name__ == "__main__":
    unittest.main()

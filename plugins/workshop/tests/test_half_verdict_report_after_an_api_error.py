"""A step with a verdict, broken off by an API error with its report begun, is not asked for its verdict line alone."""

import isolation  # noqa: F401
import json
import time
import unittest

import test_operator_act_done


class HalfVerdictReportAfterAnApiError(test_operator_act_done.Limited):
    def test_a_half_report_is_not_asked_for_its_verdict_alone(self):
        run = self.start()
        self.assertEqual(run.current["id"], "tasks", run.reason)
        (self.kept() / "tasks.md").write_text("## Goal\n\nHalf of it.\n", encoding="utf-8")
        at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.now + 5))
        error = {"type": "assistant", "timestamp": at, "error": "server_error", "isApiErrorMessage": True, "message": {"id": "m", "content": [{"type": "text", "text": "API Error"}]}}
        (self.folder / "s.jsonl").write_text(json.dumps(error), encoding="utf-8")
        self.now += 60
        self.idle(run)
        self.engine.advance(run)
        self.assertEqual([text for _, text in self.tools.prompts if "has no valid verdict line" in text], [])


if __name__ == "__main__":
    unittest.main()

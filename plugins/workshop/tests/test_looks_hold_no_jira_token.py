import isolation  # noqa: F401
import unittest

import test_merge_clash
from workshop import looks
from workshop.features import merge_clash

TOKEN = "not-a-real-jira-value-1498"


class SavedMergeClashLook(test_merge_clash.World):
    def test_the_saved_look_holds_no_jira_token_from_the_config(self):
        self.pr(1)
        self.pr(2)
        cfg = self.cfg() | {"jira": {"base_url": "https://example.invalid", "email": "a@example.invalid", "token": TOKEN}}
        looks.save(self.engine, [("", "merge_clash", "feature", merge_clash.consult(self.engine, cfg))])
        saved = self.engine.store.state_path(looks.FILE).read_text(encoding="utf-8")
        self.assertIn("merge_clash", saved)
        self.assertFalse(TOKEN in saved, "looks.json holds the Jira token of the config")


if __name__ == "__main__":
    unittest.main()

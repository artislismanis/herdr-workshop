"""A record too deeply nested to read stops its run, as any other damaged record does."""

import isolation  # noqa: F401
import unittest

import test_pre_existing_tests as base


class DeeplyNested(base.Old):
    def test_it_stops_the_run_and_names_the_file(self):
        self.start()
        record = self.folder / "checked.json"
        record.write_text("[" * 100_000 + "]" * 100_000, encoding="utf-8")
        self.review()
        self.assertEqual(self.run_.stands, "stop", self.run_.reason)
        self.assertIn(str(record), self.run_.reason)


if __name__ == "__main__":
    unittest.main()

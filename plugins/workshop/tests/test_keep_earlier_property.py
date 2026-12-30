"""Keeping a copy never writes over a file that exists, whatever copies have gone."""

import isolation  # noqa: F401
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fakes import Case


class NeverWritesOver(Case):
    def test_each_copy_takes_a_number_past_the_highest_and_nothing_is_lost(self):
        chance = random.Random(1606)
        for case in range(300):
            stem, suffix = chance.choice([("ai-review", ".md"), ("replies", ".json"), ("premise-fix-ci", ".md"), ("page", "")])
            taken = chance.sample(range(1, 30), chance.randint(0, 8))
            folder = Path(tempfile.mkdtemp(dir=self.root))
            report = folder / f"{stem}{suffix}"
            held = {f"{stem}-{n}{suffix}": f"copy {n}" for n in taken}
            held |= {f"{stem}-light-1{suffix}": "another file's"}
            for name, text in held.items():
                (folder / name).write_text(text, encoding="utf-8")
            report.write_text("newest", encoding="utf-8") if suffix else report.mkdir()
            if not suffix:
                (report / "index.html").write_text("newest", encoding="utf-8")
            with self.subTest(case=case, stem=stem, taken=taken):
                kept = self.engine._keep_earlier(report)
                self.assertEqual(kept, folder / f"{stem}-{max(taken, default=0) + 1}{suffix}")
                self.assertEqual((kept if suffix else kept / "index.html").read_text(encoding="utf-8"), "newest")
                self.assertEqual({name: (folder / name).read_text(encoding="utf-8") for name in held}, held)
                self.assertIsNone(self.engine._keep_earlier(report))

    def test_each_premise_copy_takes_a_number_past_the_highest_and_nothing_is_lost(self):
        chance = random.Random(1606)
        run = self.start()
        for case in range(300):
            taken = chance.sample(range(1, 30), chance.randint(0, 8))
            folder = Path(tempfile.mkdtemp(dir=self.root))
            held = {f"premise-fix-ci-{n}.md": f"copy {n}" for n in taken} | {"premise-fix-ci-light-1.md": "another file's"}
            for name, text in (held | {"premise.md": "PREMISE: newest"}).items():
                (folder / name).write_text(text, encoding="utf-8")
            with self.subTest(case=case, taken=taken), mock.patch.object(self.engine.store, "files", return_value=folder), mock.patch.object(self.engine, "_fixing", return_value=True):
                self.engine._record_attempt(run, {"id": "fix-ci"})
                held[f"premise-fix-ci-{max(taken, default=0) + 1}.md"] = "PREMISE: newest"
                self.assertEqual({path.name: path.read_text(encoding="utf-8") for path in folder.iterdir()}, held)


if __name__ == "__main__":
    unittest.main()

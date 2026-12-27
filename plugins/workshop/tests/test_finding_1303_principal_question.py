"""A question from `workshop ask` never records an option that the typed words fit no better than another: docs/reference/commands.md, How typed words pick an option."""

import isolation  # noqa: F401
import unittest

import test_asks


class PrincipalQuestion(test_asks.Listed):
    def test_words_that_fit_two_options_record_neither(self):
        for first, second, said in (("Keep it: the quick way.", "Keep it.", "Keep it"), ("Use it. Quick.", "Use it. Slow.", "Use it"), ("Database: postgres.", "Database: mysql.", "Database")):
            with self.subTest(said):
                (self.tmp / "card.md").write_text(test_asks.PRINCIPAL.replace("Use the existing table.", first).replace("Add a new table.", second), encoding="utf-8")
                self.assertEqual(self.run_main("ask", str(self.tmp / "card.md"))[0], 0)
                code, out, err = self.run_main("decide", str(self.only()["number"]), said)
                self.assertEqual(code, 0, err)
                self.assertNotIn(first, out)


for name in [name for name in dir(test_asks.Listed) if name.startswith("test_")]:
    setattr(PrincipalQuestion, name, None)  # its tests run in test_asks.py


if __name__ == "__main__":
    unittest.main()

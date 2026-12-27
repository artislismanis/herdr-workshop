import isolation  # noqa: F401
import re
import unittest
from pathlib import Path

from test_dashboard import panels, queries

ROOT = Path(__file__).resolve().parents[3]
TELEMETRY = ROOT / "telemetry"
HOW_TO = ROOT / "docs" / "how-to"


def number(name):
    files = (TELEMETRY / "compose.yaml", TELEMETRY / "loki-config.yaml")
    text = "\n".join(f.read_text(encoding="utf-8") for f in files if f.exists())
    found = re.search(rf'(?m)^\s*{name}:\s*"?(\d+)', text)
    return int(found[1]) if found else 0


class RoomForAMonth(unittest.TestCase):
    def test_the_limits_hold_a_busy_month(self):
        series = number("max_query_series")
        self.assertGreaterEqual(series, 20_000)
        self.assertGreaterEqual(number("GF_EXPRESSIONS_SQL_EXPRESSION_CELL_LIMIT"), 1_000_000)
        cap = int(re.match(r"topk\((\d+),", queries(panels()[10])[0])[1])
        self.assertGreater(cap, series)

    def test_both_pages_say_which_topk_stays_above_the_series_limit(self):
        delivery = (HOW_TO / "see-delivery-over-time.md").read_text(encoding="utf-8").split("\n## Long ranges\n")[1].split("\n## ")[0]
        spend = (HOW_TO / "track-claude-code-spend.md").read_text(encoding="utf-8")
        for page, said in (("delivery", delivery), ("spend", spend)):
            with self.subTest(page=page):
                self.assertRegex(said, r"(?m)^.*`topk`.*Spend by size and risk.*$")


if __name__ == "__main__":
    unittest.main()

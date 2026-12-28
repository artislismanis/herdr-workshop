import isolation  # noqa: F401
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TELEMETRY = ROOT / "telemetry"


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


if __name__ == "__main__":
    unittest.main()

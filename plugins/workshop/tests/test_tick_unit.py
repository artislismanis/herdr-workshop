import isolation  # noqa: F401
import unittest
from pathlib import Path

UNIT = Path(__file__).parents[1] / "systemd" / "workshop-tick.service"


class TickUnit(unittest.TestCase):
    def service(self):
        return UNIT.read_text().split("[Service]", 1)[1].splitlines()

    def test_commands_outlive_the_tick(self):
        self.assertIn("KillMode=process", self.service())

    def test_a_tick_ends_after_90_minutes(self):
        self.assertIn("TimeoutStartSec=90min", self.service())


if __name__ == "__main__":
    unittest.main()

import isolation  # noqa: F401
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TELEMETRY = ROOT / "telemetry"
PAGES = [ROOT / "docs" / "how-to" / name for name in ("see-delivery-over-time.md", "track-claude-code-spend.md")]


class OneComposeFile(unittest.TestCase):
    def test_the_compose_file_holds_the_whole_set_up(self):
        for name in ("loki-config.yaml", "collector.yaml"):
            with self.subTest(file=name):
                self.assertFalse((TELEMETRY / name).exists())
        compose = (TELEMETRY / "compose.yaml").read_text(encoding="utf-8")
        self.assertNotRegex(compose, r"(?m)^\s*-\s*\./(loki-config|collector)\.yaml:")
        for key in ("receivers:", "limits_config:"):
            with self.subTest(key=key):
                self.assertRegex(compose, rf"(?m)^\s*{key}")

    def test_the_pages_name_one_file_to_replace_and_the_compose_it_needs(self):
        said = [page.read_text(encoding="utf-8") for page in PAGES]
        for page, text in zip(PAGES, said):
            with self.subTest(page=page.name):
                self.assertNotRegex(text, r"loki-config\.yaml|collector\.yaml")
                self.assertIn("recreate", text)
        self.assertRegex("\n".join(said), r"Compose[^.\n]{0,20}\d+\.\d+|\d+\.\d+ of Docker Compose")


if __name__ == "__main__":
    unittest.main()

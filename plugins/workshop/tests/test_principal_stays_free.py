"""The Principal answers the person while slow work runs: its brief, and its hook on `workshop doctor`."""

import isolation  # noqa: F401
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_principal_never_builds import DOCS, section  # noqa: E402
from test_read_token import repo, started  # noqa: E402
from test_short_paths import guard  # noqa: E402
from test_spaced_commands import LEAD_FLAG, lead  # noqa: E402
from workshop import transcripts  # noqa: E402
from workshop.tools import LOCAL_SETTINGS, Tools, principal_brief  # noqa: E402

BACKGROUND = {"run_in_background": True}

STOPPED = [
    "workshop doctor", "workshop doctor --no-launch", "workshop doctor --probe --no-launch",
    "/home/x/.local/bin/workshop doctor", "~/.local/bin/workshop doctor", '"$HOME/.local/bin/workshop" doctor',
    "timeout 60 workshop doctor", "time workshop doctor", "WORKSHOP_CONFIG=/x/c.toml workshop doctor",
    "workshop doctor | tail -20", "workshop doctor>log 2>&1", "(workshop doctor)", "{ workshop doctor; }", "x=$(workshop doctor)",
    "workshop status; workshop doctor", "workshop status && workshop doctor 2>&1 | grep -i fail", "cd /w\nworkshop doctor",
    "workshop doctor &",
]

PASSED = [
    'git commit -m "Run workshop doctor"', 'git commit -m "Say why\n\nworkshop doctor\n"',
    "grep -n 'workshop doctor' notes.md", 'grep -E "status|workshop doctor" log', "pgrep -af 'workshop doctor'",
    "cat <<'EOF' > notes\nworkshop doctor\nEOF", "echo workshop doctor", "ls # ; workshop doctor",
    "workshop status", "workshop help doctor", "my-workshop doctor",
    # Text that can't be read plainly.
    "echo 'a; workshop doctor", 'workshop doctor; echo "x',
]


class Doctor(unittest.TestCase):
    def assert_stopped(self, code: int, message: str):
        self.assertEqual(code, 2, message)
        self.assertIn("`run_in_background` set to `true`", message)
        self.assertIn("no denial", message)
        self.assertFalse(message.startswith("Refused: "), message)
        worded = f"PreToolUse:Bash hook error: [workshop acting-guard lead || exit 2]: {message}"
        self.assertEqual([kind for kind, wording in transcripts.DENIALS.items() if wording.match(worded)], [])

    def test_the_foreground_is_stopped_and_the_background_passes(self):
        for command in STOPPED:
            with self.subTest(command=command):
                self.assert_stopped(*guard(command))
                self.assertEqual(guard(command, inputs=BACKGROUND), (0, ""))

    def test_only_true_counts_as_the_background(self):
        for value in (None, False, "true", 1):
            with self.subTest(value=value):
                self.assert_stopped(*guard("workshop doctor", inputs={"run_in_background": value}))

    def test_a_command_that_only_names_it_passes(self):
        for command in PASSED:
            with self.subTest(command=command):
                self.assertEqual(guard(command), (0, ""))

    def test_a_helper_of_the_principal_passes(self):
        self.assertEqual(guard("workshop doctor", agent_id="a1", agent_type="general-purpose"), (0, ""))
        self.assert_stopped(*guard("workshop doctor", agent_id=""))

    def test_the_other_checks_still_hold_and_come_first(self):
        label = '[repos.x]\npath = "/x"\nlabel = "ai"\n'
        for command, wanted in (("workshop doctor; gh issue edit 1 --add-label ai", "`workshop queue <repo>/<key>`"), ('workshop doctor; herdr pane send-text "$HERDR_PANE_ID" y', "your own pane")):
            for inputs in (None, BACKGROUND):
                with self.subTest(command=command, inputs=inputs):
                    code, message = guard(command, inputs=inputs, config=label)
                    self.assertEqual(code, 2)
                    self.assertTrue(message.startswith("Refused: "), message)
                    self.assertIn(wanted, message)
        code, message = guard("cd /w && workshop doctor > out", inputs=BACKGROUND)
        self.assertEqual(code, 2)
        self.assertIn("out -> /w/out", message)


class OtherSessions(unittest.TestCase):
    def test_a_run_agent_a_talk_and_a_lead_have_no_such_hook(self):
        work = repo()
        flag, _, _ = started(Tools(), work, False)
        files = Path(tempfile.mkdtemp())
        with mock.patch("workshop.tools.run"):
            Tools().talk("p1", files, "hello")
        home = lead(workstream=True)
        for settings in (flag, work / LOCAL_SETTINGS, files / "talk-settings.json", home / LEAD_FLAG, home / LOCAL_SETTINGS):
            with self.subTest(settings=settings):
                hooks = json.dumps(json.loads(settings.read_text(encoding="utf-8"))["hooks"])
                self.assertIn("workshop acting-guard", hooks)
                self.assertNotIn("acting-guard lead", hooks)

    def test_the_plain_guard_says_nothing_of_the_doctor(self):
        self.assertEqual(guard("workshop doctor", args=()), (0, ""))


class Brief(unittest.TestCase):
    def test_it_answers_first_and_keeps_slow_work_off_the_turn(self):
        for work_items in ("", "[ai]"):
            brief = principal_brief(work_items)
            rules = section(brief, "Answer the person first", "##")
            for wanted in (
                "Answer a new message from the person before any further tool call.",
                "say what you are checking. Keep that to one line, then look.",
                "only where it ends within about 15 seconds",
                "a helper agent or the background",
                "A helper must not hold up the chat either. Run each `Agent` call in the background",
            ):
                with self.subTest(wanted=wanted):
                    self.assertIn(wanted, rules)
            self.assertIn('Reading, checks and surveys are yours, within the limit under "Answer the person first".', section(brief, "Never build", "##"))

    def test_the_page_says_what_the_hook_stops(self):
        page = section(DOCS.read_text(encoding="utf-8"), "Talk to the Principal", "###")
        for wanted in ("`workshop doctor` in the foreground", "`run_in_background`", "`Agent` helper", "can't read"):
            with self.subTest(wanted=wanted):
                self.assertIn(wanted, page)


if __name__ == "__main__":
    unittest.main()

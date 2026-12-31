import isolation  # noqa: F401
import contextlib
import io
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import __main__ as cli, doctor  # noqa: E402

NOTE = "Nothing for you to fix here."


def printed(found):
    """What `workshop doctor` prints for these results, and its exit code."""

    def checked(*args):
        for result in found:
            args[-1](result)
        return found

    out = io.StringIO()
    with mock.patch.object(cli, "doctor", checked), mock.patch.object(cli, "left_as_found", lambda root: contextlib.nullcontext()), contextlib.redirect_stdout(out):
        code = cli.show_doctor({}, False, False)
    return out.getvalue().splitlines(), code


def generated(rng):
    ok = rng.random() < 0.7
    return doctor.Result(
        f"check {rng.randrange(1000)}",
        ok,
        rng.choice(("", "it broke")),
        rng.choice(("", "warning: look here", "on")),
        skipped=ok and rng.random() < 0.2,
        need=rng.choice(("", doctor.REQUIRED, doctor.OPTIONAL)),
        untested=tuple(rng.sample(("first thing", "second thing", "third thing"), rng.choice((0, 0, 1, 2)))),
    )


class OkLines(unittest.TestCase):
    def test_every_ok_line_says_passed_and_the_rest_read_as_before(self):
        rng = random.Random(1590)
        for _ in range(300):
            found = [generated(rng) for _ in range(rng.randrange(8))]
            lines, code = printed(found)
            self.assertEqual(code, int(not all(r.ok for r in found)))
            for result, line in zip(found, lines):
                if result.ok and not result.skipped:
                    head = f"ok   {result.name}: passed"
                    self.assertTrue(line == head or line.startswith(f"{head}: "), line)
                    continue
                said = ": ".join(part for part in (result.need, result.note if result.ok else result.detail) if part)
                self.assertEqual(line, f"{'skip' if result.skipped else 'FAIL'} {result.name}{': ' + said if said else ''}")

    def test_the_untested_note_prints_once_at_the_end_or_not_at_all(self):
        rng = random.Random(1591)
        for _ in range(300):
            found = [generated(rng) for _ in range(rng.randrange(8))]
            lines, _ = printed(found)
            wanted = {item for r in found for item in r.untested}
            notes = lines[len(found):]
            self.assertEqual(len(notes), int(bool(wanted)), lines)
            for item in wanted:
                self.assertEqual(notes[0].count(item), 1)
            self.assertFalse([line for line in notes if not line.startswith(NOTE)])

    def test_two_repos_say_what_went_untested_once_and_name_no_field(self):
        def call(argv, cwd=None, token="", stdin=""):
            return subprocess.CompletedProcess(argv, 0, "HTTP/2.0 200 OK\ngithub-authentication-token-expiration: 2999-01-01 00:00:00 UTC\n", "")

        rules = subprocess.CompletedProcess([], 0, '[{"type": "pull_request"}, {"type": "non_fast_forward"}]', "")
        with mock.patch.object(doctor, "github_repo", return_value="o/r"), mock.patch.object(doctor, "_call", call), mock.patch.object(doctor, "git_uses_token", return_value=doctor.Result("uses", True)):
            found = [r for name in "ab" for r in (*doctor.lead_token_checks(name, Path("/r"), "token"), doctor.base_protected(name, "o/r", "main", rules))]
        lines, _ = printed(found)
        self.assertFalse([line for line in lines if "unchecked" in line])
        for words in ("merge, mark ready", "who may bypass a branch ruleset"):
            self.assertEqual([line.startswith(NOTE) for line in lines if words in line], [True])

    def test_a_launch_test_names_no_field_on_its_own_line(self):
        tools = mock.Mock()
        tools.worktree.return_value = Path(tempfile.mkdtemp())
        tools.agent_status.return_value = "idle"
        tools.unread_fields.return_value = ([], ["apiError"])
        with mock.patch.object(doctor, "Tools", return_value=tools), mock.patch.object(doctor, "run"), mock.patch.object(doctor, "unguarded", return_value=""), mock.patch.object(doctor, "launch_profile"), mock.patch.object(doctor.subprocess, "run"):
            found = [doctor.launch_test(Path("/r"), name, "main") for name in "ab"]
        lines, _ = printed(found)
        self.assertEqual(lines[:2], ["ok   launch a: passed", "ok   launch b: passed"])
        self.assertEqual(len(lines), 3)
        self.assertNotIn("apiError", lines[2])
        for words in ("background agents", "had no chance to write"):
            self.assertIn(words, lines[2])

    def test_models_under_no_launch_are_skipped(self):
        lines, code = printed(list(doctor.models([], False)))
        self.assertEqual((lines, code), (["skip models: not probed under --no-launch"], 0))

    def test_a_result_from_a_feature_says_passed(self):
        out = io.StringIO()
        with mock.patch.object(doctor, "unresolved", return_value=[]), mock.patch.object(doctor, "_tools", return_value=[]), mock.patch.object(doctor, "_try", lambda name, *argv: doctor.Result(name, True)), mock.patch.object(doctor, "up_to_date", lambda **how: doctor.Result("workshop version", True)), mock.patch.object(doctor.features, "doctor_results", return_value=[doctor.Result("a feature", True, note="on")]), mock.patch.object(cli, "left_as_found", lambda root: contextlib.nullcontext()), contextlib.redirect_stdout(out):
            cli.show_doctor({"repos": {}}, False, False)
        self.assertIn("ok   a feature: passed: on", out.getvalue().splitlines())


if __name__ == "__main__":
    unittest.main()

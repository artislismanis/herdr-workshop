"""The script that a list of commands becomes: `script` in tools.py."""

import isolation  # noqa: F401
import random
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.tools import script  # noqa: E402

PARTS = ["true", "false", "exit 3", "echo ", "printf '%s|' ", "'a b'", "\"it's\"", "it's", '"', "\\", "\\n", "%s", "\n", ";", " ", " && ", "# ", "$failed", "$code", "$1", "$#", "$0", "X=1", 'echo "$X"', "cd /", "pwd", "é", "`echo back`", "$(echo sub)", "-n"]


def before(command):
    """`script` for a list as it was, which wrote each command three times. A copy, so the test needs no git."""
    lines = ["failed="]
    for step in command:
        quoted = shlex.quote(step)
        lines += [f"printf '$ %s\\n' {quoted}", f"sh -c {quoted}; code=$?", f'[ $code = 0 ] || failed="$failed\n  "{quoted}" (exit $code)"']
    return "\n".join([*lines, '[ -z "$failed" ] || { printf \'Failed:%s\\n\' "$failed"; exit 1; }'])


class List(unittest.TestCase):
    def test_each_command_is_in_the_script_once(self):
        got = script(["echo marker-one", "echo 'marker two'"])
        self.assertEqual((got.count("marker-one"), got.count("marker two")), (1, 1))

    def test_a_list_says_and_returns_what_it_did_before(self):
        work = tempfile.mkdtemp()

        def ran(text):
            done = subprocess.run(["sh", "-c", text], cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
            return done.returncode, done.stdout

        for seed in range(200):
            pick = random.Random(seed)
            command = ["".join(pick.choices(PARTS, k=pick.randrange(1, 7))) for _ in range(pick.randrange(5))]
            with self.subTest(seed=seed, command=command):
                self.assertEqual(ran(script(command)), ran(before(command)))


if __name__ == "__main__":
    unittest.main()

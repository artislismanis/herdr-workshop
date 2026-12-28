"""The check as the step ends gives the true line of a secret added in a merge commit."""

import isolation  # noqa: F401
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.tools import Tools  # noqa: E402

# Joined at run time, so no line here looks like a secret.
SECRET = "key = " + "gh" + "p_" + "Ab3" * 12


def git(where, *args, check=True):
    return subprocess.run(["git", *args], cwd=where, capture_output=True, text=True, check=check)


class MergeLineNumbers(unittest.TestCase):
    def test_a_line_added_in_a_merge_has_its_true_number(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        work = Path(root.name)

        def put(lines):
            (work / "f.py").write_text("".join(f"{line}\n" for line in lines.split()), encoding="utf-8")
            git(work, "add", "f.py")

        git(work, "init", "-q", "-b", "main")
        git(work, "config", "user.email", "a@example.com")
        git(work, "config", "user.name", "a")
        put("l0 l1 l2 l3 l4 l5 l6 l7 l8 l9")
        git(work, "commit", "-qm", "one")
        git(work, "switch", "-qc", "topic")
        put("l0 l1 l2 l3 o2 l4 l5 l6 l7 o1 l8 o0 l9")
        git(work, "commit", "-qm", "ours")
        since = git(work, "rev-parse", "HEAD").stdout.strip()
        git(work, "switch", "-q", "main")
        put("l0 l1 l2 l3 l5 t0 l7 l8 l9")
        git(work, "commit", "-qm", "theirs")
        git(work, "update-ref", "refs/remotes/origin/main", "HEAD")
        git(work, "switch", "-q", "topic")
        git(work, "merge", "--no-commit", "--no-ff", "main", check=False)
        put("l0 l1 l2 l3 R2 l5 t0 l7 l8 SECRET R1")
        (work / "f.py").write_text((work / "f.py").read_text(encoding="utf-8").replace("SECRET", SECRET), encoding="utf-8")
        git(work, "add", "f.py")
        git(work, "commit", "-qm", "merged")
        self.assertEqual(Tools().secrets_committed(work, since, "main"), ["f.py:10"])


if __name__ == "__main__":
    unittest.main()

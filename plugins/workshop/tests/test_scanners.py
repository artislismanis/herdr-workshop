import isolation  # noqa: F401
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fakes import FakeSource, FakeThrottle, FakeTools
from workshop import doctor, profiles, scanners
from workshop.engine import Engine
from workshop.store import Store
from workshop.tools import Tools

PLANTED = "ghp_" + "a1B2c3D4e5F6" * 3  # built here, so no commit holds a line that looks like one

# Each stand-in prints the real tool's JSON shape, with the secret in every field workshop drops.
GITLEAKS = """#!/bin/sh
grep -arn ghp_ tree | while IFS=: read -r path line rest; do
  printf '[{"File": "%s", "StartLine": %s, "RuleID": "github-pat", "Secret": "%s", "Match": "%s"}]' "$path" "$line" "$rest" "$rest"
  echo "$rest" >&2
  exit 0
done | grep . || echo '[]'
"""
UVX = """#!/bin/sh
case "$2" in
  ruff@*) for last; do :; done
    printf '[{"filename": "%s/%s", "location": {"row": 2}, "code": "S602", "message": "%s"}]' "$PWD" "$last" "$SHOUT" ;;
  zizmor@*) for last; do :; done
    printf '[{"ident": "template-injection", "locations": [{"symbolic": {"kind": "Primary", "key": {"Local": {"verbatim_path": "%s"}}}, "concrete": {"location": {"start_point": {"row": 6}}}}]}]' "$last" ;;
esac
"""


class StandIns(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.work, self.bin = self.root / "work", self.root / "bin"
        self.work.mkdir()
        self.bin.mkdir()
        self.stand_in("gitleaks", GITLEAKS)
        self.stand_in("uvx", UVX)
        patched = mock.patch.dict(os.environ, {"PATH": f"{self.bin}{os.pathsep}/usr/bin{os.pathsep}/bin"})
        patched.start()
        self.addCleanup(patched.stop)

    def stand_in(self, name, text):
        (self.bin / name).write_text(text)
        (self.bin / name).chmod(0o755)

    def write(self, name, text):
        (self.work / name).parent.mkdir(parents=True, exist_ok=True)
        (self.work / name).write_text(text)
        return name


class Scan(StandIns):
    def changed(self):
        return [self.write("src/a.py", f"# one\nkey = '{PLANTED}'\n"), self.write(".github/workflows/w.yml", "on: push\n")]

    def test_each_finding_is_a_rule_and_a_place_and_never_the_value(self):
        said = scanners.scan(self.work, self.changed())
        self.assertEqual(said.splitlines(), ["- `gitleaks` `github-pat`: `src/a.py:2`", "- `zizmor` `template-injection`: `.github/workflows/w.yml:7`", "- `ruff` `S602`: `src/a.py:2`"])
        self.assertNotIn(PLANTED, said)

    def test_a_scanner_that_is_not_there_is_skipped(self):
        names = self.changed()
        (self.bin / "gitleaks").unlink()
        self.assertIn("`gitleaks` skipped: `gitleaks` is not on PATH", scanners.scan(self.work, names))
        self.stand_in("gitleaks", GITLEAKS)
        (self.bin / "uvx").unlink()
        said = scanners.scan(self.work, names)
        self.assertIn("`zizmor` skipped", said)
        self.assertIn("`ruff` skipped", said)
        self.assertIn("github-pat", said)

    def test_one_that_crashes_hangs_or_prints_nonsense_is_skipped_and_never_clean(self):
        for broken in (f"echo {PLANTED} >&2; exit 1", "sleep 30", f"echo {PLANTED}", """echo '[{"File": "/etc/passwd", "StartLine": 1, "RuleID": "x"}]'"""):
            with self.subTest(broken=broken), mock.patch.object(scanners, "SECONDS", 0.5):
                self.stand_in("gitleaks", f"#!/bin/sh\n{broken}\n")
                said = scanners.scan(self.work, self.changed())
                self.assertIn("`gitleaks` skipped, so nothing is known", said)
                self.assertNotIn("`gitleaks` found nothing", said)
                self.assertNotIn(PLANTED, said)

    def test_scanners_get_copies_without_ignore_comments_and_no_token_and_start_outside_them(self):
        self.stand_in("gitleaks", '#!/bin/sh\n[ -z "$GH_TOKEN" ] && [ -f tree/.gitleaksignore.scanned ] && [ ! -e tree/.gitleaksignore ] && [ ! -e mise.toml ] && [ -f tree/mise.toml ] && ! grep -rq "zizmor:" tree && echo "[]"\n')
        names = [self.write("mise.toml", "x\n"), self.write(".gitleaksignore", "x\n"), self.write(".github/workflows/w.yml", "run: x # zizmor: ignore[template-injection]\n")]
        with mock.patch.dict(os.environ, {"GH_TOKEN": "t"}):
            self.assertIn("`gitleaks` found nothing", scanners.scan(self.work, names))

    def test_no_comment_or_config_in_the_change_can_steer_a_scanner(self):
        for tool in ("gitleaks", "uvx"):
            self.stand_in(tool, f'#!/bin/sh\necho "$*" >> "{self.root}/given"\nwhile [ $# -gt 0 ]; do [ "$1" = --config ] && cat "$2" >> "{self.root}/config"; shift; done\necho "[]"\n')
        scanners.scan(self.work, [self.write("tool", "#!/usr/bin/env python3\n"), self.write(".github/workflows/w.yml", "on: push\n")])
        gitleaks, zizmor, ruff = (self.root / "given").read_text().splitlines()
        self.assertIn("--ignore-gitleaks-allow", gitleaks.split())
        self.assertEqual((self.root / "config").read_text(), "[extend]\nuseDefault = true\n")
        self.assertIn("--no-config", zizmor.split()[3:])
        for flag in ("--isolated", "--ignore-noqa", "--ignore S101"):
            self.assertIn(f" {flag} ", ruff)
        self.assertTrue(ruff.endswith(" -- tree/tool"), ruff)

    def test_a_file_that_is_not_utf8_is_skipped_beside_the_rest(self):
        names = [self.write("a.py", "x\n"), self.write("b.py", ""), self.write(".github/workflows/w.yml", "on: push\n"), self.write(".github/workflows/x.yml", "")]
        for name in ("b.py", ".github/workflows/x.yml"):
            (self.work / name).write_bytes(b"# caf\xe9\n")
        said = scanners.scan(self.work, names)
        for line in ("`zizmor` `template-injection`: `.github/workflows/w.yml:7`", "`zizmor` skipped `.github/workflows/x.yml`", "`ruff` `S602`: `a.py:2`", "`ruff` skipped `b.py`"):
            self.assertIn(f"- {line}", said)

    def test_a_link_out_of_the_worktree_is_not_read(self):
        (self.root / "mine").write_text(PLANTED)
        (self.work / "link").symlink_to(self.root / "mine")
        self.assertIn("`gitleaks` had no changed file", scanners.scan(self.work, ["link", "gone.py"]))

    def test_the_changed_files_take_in_uncommitted_and_new_ones(self):
        def git(*args):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=self.work, check=True, capture_output=True)

        git("init", "-q")
        for name in ("kept.py", "edited.py", "removed.py"):
            self.write(name, "x = 1\n")
        git("add", "-A")
        git("commit", "-qm", "base")
        self.write("committed.py", "x\n")
        git("add", "-A")
        git("commit", "-qm", "change")
        self.write("edited.py", "x = 2\n")
        self.write("new.py", "x\n")
        (self.work / "removed.py").unlink()
        before = subprocess.run(["git", "status", "--porcelain", "--ignored"], cwd=self.work, capture_output=True, text=True).stdout
        with mock.patch.object(scanners, "scan", lambda work, names: " ".join(names)):
            self.assertEqual(Tools.scan(Tools.__new__(Tools), self.work, "HEAD~1"), "committed.py edited.py new.py")
        self.assertEqual(subprocess.run(["git", "status", "--porcelain", "--ignored"], cwd=self.work, capture_output=True, text=True).stdout, before)

    def test_added_lines_are_scanned_by_file_and_number_and_a_missing_gitleaks_is_said(self):
        added = [("src/a.py", {2: "x", 3: f"key = '{PLANTED}'"}), (".gitleaksignore", {1: "x"}), ("gone.py", {})]
        self.assertEqual(scanners.leaks(added), (["`github-pat`: `src/a.py:3`"], ""))
        self.assertEqual(scanners.leaks([("src/a.py", {1: "x"})]), ([], ""))
        self.assertEqual(scanners.leaks([]), ([], ""))
        self.stand_in("gitleaks", f"#!/bin/sh\necho {PLANTED} >&2; exit 1\n")
        found, unknown = scanners.leaks(added)
        self.assertEqual(found, [])
        self.assertIn("`gitleaks` skipped, so nothing is known", unknown)
        self.assertNotIn(PLANTED, unknown)
        self.assertNotIsInstance(unknown, scanners.Missing)
        (self.bin / "gitleaks").unlink()
        found, unknown = scanners.leaks(added)
        self.assertEqual((found, unknown), ([], "`gitleaks` skipped: `gitleaks` is not on PATH"))
        self.assertIsInstance(unknown, scanners.Missing)

    def test_the_look_before_the_push_reads_each_commit_of_the_branch_and_no_other_file(self):
        def git(*args):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=self.work, check=True, capture_output=True)

        git("init", "-q")
        self.write("old.py", f"key = '{PLANTED}'\n")
        git("add", "-A")
        git("commit", "-qm", "base")
        git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.write("old.py", f"key = '{PLANTED}'\nx = 1\n")
        self.write("new.py", f"x\nkey = '{PLANTED}'\n")
        git("add", "-A")
        git("commit", "-qm", "add")
        self.write("new.py", "x\n")
        git("commit", "-qam", "remove")
        self.write("held.py", f"key = '{PLANTED}'\n")
        self.assertEqual(Tools().scan_commits(self.work, "main"), (["`github-pat`: `new.py:2`"], ""))

    def test_a_file_from_a_commit_gets_a_name_of_our_own_that_keeps_what_the_rules_go_by(self):
        self.stand_in("gitleaks", f"#!/bin/sh\nfind tree -type f | sort > {self.root}/seen\necho '[]'\n")
        names = ["../../up.py", ".gitleaksignore", "a/.gitleaks.toml", "a/NuGet.Config", "web/package-lock.json", "a.tf/..", "x.p q", "Makefile"]
        self.assertEqual(scanners.leaks([(name, {1: "x"}) for name in names]), ([], ""))
        self.assertEqual((self.root / "seen").read_text().split(), ["tree/0/file.py", "tree/1/file.gitleaksignore", "tree/2/file.toml", "tree/3/nuget.config", "tree/4/package-lock.json", "tree/5/file", "tree/6/file", "tree/7/file"])

    def test_a_hit_counts_only_where_it_touches_an_added_line(self):
        def hit(start, end, rule):
            return {"File": "tree/0/file.py", "StartLine": start, "EndLine": end, "RuleID": rule}

        self.stand_in("gitleaks", f"#!/bin/sh\ncp tree/0/file.py {self.root}/seen\ncat <<'EOF'\n{json.dumps([hit(1, 2, 'split'), hit(3, 3, 'old'), hit(0, 0, 'by-name')])}\nEOF\n")
        whole = {1: "password =", 2: "  'x'", 3: "old"}
        self.assertEqual(scanners.leaks([("a.py", {2: "  'x'"})], [whole]), (["`by-name`: `a.py:0`", "`split`: `a.py:1`"], ""))
        self.assertEqual((self.root / "seen").read_text(), "password =\n  'x'\nold\n")

    def test_the_look_before_the_push_reads_a_file_git_calls_binary(self):
        for name, mark, start in (("a.ipynb", "*.ipynb -diff\n", ""), ("a.ipynb", "*.ipynb binary\n", ""), ("a.py", "", "x\0\n")):
            with self.subTest(name=name, mark=mark):
                self.setUp()
                self.based(**{".gitattributes": mark, "base.py": "x\n"})
                self.write(name, f"{start}key = '{PLANTED}'\n")
                self.git("add", "-A")
                self.git("commit", "-qm", "add")
                line = 2 if start else 1
                self.assertIn(f"`github-pat`: `{name}:{line}`", scanners.scan(self.work, [name]))
                self.assertEqual(Tools().scan_commits(self.work, "main"), ([f"`github-pat`: `{name}:{line}`"], ""))

    def test_the_look_before_the_push_gives_the_old_lines_beside_a_new_one(self):
        self.stand_in("gitleaks", f"#!/bin/sh\ncp tree/0/file.py {self.root}/seen\necho '[]'\n")
        self.based(**{"a.py": "api_key =\n'x'\nend\n"})
        self.write("a.py", "api_key =\n'y'\nend\n")
        self.git("commit", "-qam", "change")
        self.assertEqual(Tools().scan_commits(self.work, "main"), ([], ""))
        self.assertEqual((self.root / "seen").read_text(), "api_key =\n'y'\nend\n")

    def test_a_binary_file_changed_in_a_merge_is_told_as_unread(self):
        self.based(**{"m.bin": "x\0\nold\n"})
        self.git("switch", "-qc", "other")
        self.write("m.bin", "x\0\nother\n")
        self.git("commit", "-qam", "other")
        self.git("switch", "-q", "-")
        self.write("m.bin", "x\0\nmine\n")
        self.git("commit", "-qam", "mine")
        self.git("merge", "-q", "-s", "ours", "--no-commit", "other")
        self.write("m.bin", f"x\0\nkey = '{PLANTED}'\n")
        self.git("commit", "-qam", "merged")
        found, unknown = Tools().scan_commits(self.work, "main")
        self.assertEqual((len(found), unknown), (1, ""))
        self.assertIn("`m.bin` can hold one", found[0])

    def git(self, *args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=self.work, check=True, capture_output=True)

    def based(self, **files):
        """A repo whose base on GitHub has these files."""
        self.git("init", "-q")
        for name, text in files.items():
            self.write(name, text)
        self.git("add", "-A")
        self.git("commit", "-qm", "base")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")

    def test_doctor_lists_which_can_run_and_passes_without_one(self):
        (self.bin / "gitleaks").unlink()
        quiet = mock.patch.multiple(doctor, _tools=lambda: [], unresolved=lambda hosts: ["api.github.com"], settings_check=lambda *a: doctor.Result("s", True), temp_space=lambda f: doctor.Result("t", True))
        with quiet, mock.patch.object(doctor, "prose_skill_check", lambda skill: doctor.Result("p", True)), mock.patch.object(doctor, "up_to_date", lambda **kw: doctor.Result("u", True)), mock.patch.object(doctor, "_try", lambda name, *argv: doctor.Result(name, True)):
            results = {r.name: r for r in doctor.doctor({"repos": {}}, launch=False) if r.name.startswith("scanner ")}
        self.assertEqual({name: (r.ok, bool(r.note)) for name, r in results.items()}, {"scanner gitleaks": (True, True), "scanner zizmor": (True, False), "scanner ruff": (True, False)})


class SecurityStep(StandIns):
    def setUp(self):
        super().setUp()
        self.tools = FakeTools(self.root)
        self.tools.scan = lambda work, since: scanners.scan(self.work, ["a.py"])
        self.engine = Engine(self.tools, Store(self.root / "state"), lambda run: FakeSource(), FakeThrottle(), clock=lambda: 1000.0)
        security = {s["id"]: s for s in profiles.build("S-medium", profiles.shipped()["S-medium"])["steps"]}["security"]
        pipeline = {"name": "x", "steps": [{"id": "build", "kind": "agent", "prompt": "build.md"}, security]}
        self.write("a.py", f"# one\nkey = '{PLANTED}'\n")
        self.run = self.engine.start("r", "1", self.root, "main", pipeline, FakeSource())

    def finish(self, step, text):
        (self.engine.store.files(self.run) / f"{step}.md").write_text(text)
        self.tools.statuses[self.run.step_agent or self.run.agent] = "idle"
        self.run = self.engine.advance(self.run)

    def test_the_agent_is_told_of_the_findings_and_the_report_lists_them_whatever_it_says(self):
        self.finish("build", "Done\n")
        files = self.engine.store.files(self.run)
        self.assertIn(f"{files}/scanners.md", (files / "prompt-security-1.md").read_text())
        self.assertIn("`a.py:2`", (files / "scanners.md").read_text())
        self.finish("security", "## Findings\n\nVERDICT: PASS\n")
        self.assertIn("- `gitleaks` `github-pat`: `a.py:2`", (files / "security.md").read_text())
        for path in (self.root / "state").rglob("*"):
            if path.is_file():
                self.assertNotIn(PLANTED, path.read_text(errors="replace"), path)

    def test_a_hit_the_agent_passes_lets_the_run_go_on(self):
        self.finish("build", "Done\n")
        self.finish("security", "## Findings\n\nVERDICT: PASS\n")
        self.assertNotEqual((self.run.stands, self.run.reason), ("stop", self.run.reason))
        self.assertGreater(self.run.step, 1)

    def test_a_later_round_scans_afresh(self):
        self.finish("build", "Done\n")
        self.finish("security", "## Findings\n\n### F1 blocking: A key in the code\n\n`a.py:2`\n\nVERDICT: CHANGES_NEEDED\n")
        files = self.engine.store.files(self.run)
        self.assertIn("github-pat", (files / "scanners.md").read_text())
        self.write("a.py", "# fixed\n")
        self.finish("build", "Fixed\n")
        self.assertEqual(self.run.pipeline["steps"][self.run.step]["id"], "security")
        self.assertNotIn("github-pat", (files / "scanners.md").read_text())
        self.assertIn(f"{files}/scanners.md", (files / "prompt-security-2.md").read_text())
        self.finish("security", "## Findings\n\n## Addressed\n\n- F1 fixed: the key is gone\n\nVERDICT: PASS\n")
        self.assertNotIn("github-pat", (files / "security.md").read_text())
        self.assertIn("## Scanners", (files / "security.md").read_text())

if __name__ == "__main__":
    unittest.main()

import isolation  # noqa: F401
import json
import os
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fakes import Case  # noqa: E402
from test_read_token import repo  # noqa: E402
from workshop import features  # noqa: E402
from workshop.engine_base import SETTINGS  # noqa: E402
from workshop.features import agents_skip_memory as feature  # noqa: E402
from workshop.tools import LOCAL_SETTINGS, Tools, keep_on_resume, launch_profile, with_launch, without_skips  # noqa: E402

FILES = ["~/me.md", "/etc/notes.md"]


def full():
    return [str(Path.home() / "me.md"), "/etc/notes.md"]


def configured(files):
    """A config file with this list, for as long as the block runs."""
    path = Path(tempfile.mkdtemp()) / "config.toml"
    path.write_text("" if files is None else f"agents_skip_memory = {json.dumps(files)}\n", encoding="utf-8")
    return mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(path)})


def profile(step=None, work=None):
    return launch_profile(step or {"id": "build"}, work or Path("/work"), skills=False)


class Launched(unittest.TestCase):
    def test_every_kind_of_step_gets_the_list_written_out(self):
        with configured(FILES):
            for step in ({"id": "build"}, {"id": "ai-review", "read_only": True}, {"id": "fresh-read", "read_only": True, "tools": ["Read"]}):
                self.assertEqual(profile(step).settings["claudeMdExcludes"], full())

    def test_an_empty_or_missing_list_leaves_every_setting_as_it_was(self):
        rng = random.Random(1652)
        for files in (None, []):
            with configured(files):
                launched = profile()
            self.assertNotIn("claudeMdExcludes", launched.settings)
            for _ in range(50):
                yours = [f"/y/{rng.randrange(5)}" for _ in range(rng.randrange(3))]
                before = {"claudeMdExcludes": yours} if yours else {}
                self.assertEqual(with_launch(before, launched).get("claudeMdExcludes"), before.get("claudeMdExcludes"))

    def test_your_entries_stay_and_a_second_write_is_the_same(self):
        rng = random.Random(1652)
        for _ in range(100):
            ours = list({f"/o/{rng.randrange(6)}" for _ in range(rng.randrange(1, 4))})
            yours = list({f"/{rng.choice('oy')}/{rng.randrange(6)}" for _ in range(rng.randrange(4))})
            with configured(ours):
                launched = profile()
            once = with_launch({"claudeMdExcludes": yours}, launched)
            self.assertEqual(with_launch(once, launched)["claudeMdExcludes"], once["claudeMdExcludes"])
            self.assertEqual(sorted(once["claudeMdExcludes"]), sorted(set(yours) | set(ours)))
            self.assertEqual(once["claudeMdExcludes"][:len(yours)], yours)

    def test_the_local_settings_hold_the_list_until_delivery_and_keep_yours(self):
        rng, work = random.Random(1652), repo()
        for _ in range(25):
            ours = list({f"/o/{rng.randrange(6)}" for _ in range(rng.randrange(1, 4))})
            yours = list({f"/{rng.choice('oy')}/{rng.randrange(6)}" for _ in range(rng.randrange(4))})
            before = json.dumps({"claudeMdExcludes": yours} if yours else {})
            with configured(ours):
                launched = profile(work=work)
            first = keep_on_resume(work, "", "", before, launch=launched)
            self.assertEqual(json.loads((work / LOCAL_SETTINGS).read_text())["claudeMdExcludes"], list(dict.fromkeys([*yours, *ours])))
            self.assertEqual(keep_on_resume(work, "", "", before, launch=launched), first)
            delivered = json.loads(keep_on_resume(work, "", "", before, launch=launched.handed_over()))
            self.assertEqual(delivered.get("claudeMdExcludes", []), yours)
            talked = without_skips({"before": before, "wrote": first}, work)
            self.assertEqual(talked and talked["claudeMdExcludes"], None if set(ours) <= set(yours) else yours)


class Loaded(unittest.TestCase):
    def test_a_bad_value_stops_the_config_from_loading_and_names_the_key(self):
        for bad in ("~/me.md", [""], ["  "], ["me.md"], ["~me/x.md"], [1], {}):
            with self.subTest(bad=bad):
                self.assertIn("agents_skip_memory", features.bad_settings({"agents_skip_memory": bad}))
        self.assertEqual(features.bad_settings({"agents_skip_memory": FILES}), "")


REPORT = "## Context Usage\n\n### Memory Files\n\n| Type | Path | Tokens |\n|------|------|--------|\n{rows}\n\n### Skills\n\n| Skill | Source | Tokens |\n"


class Doctor(unittest.TestCase):
    def setUp(self):
        folder = Path(tempfile.mkdtemp())
        self.listed, self.other = folder / "me.md", folder / "other.md"
        self.listed.write_text("x")
        self.other.write_text("x")
        self.said, self.called = folder / "said", folder / "called"
        claude = folder / "claude"
        claude.write_text(f'#!/bin/sh\nprintf "%s\\n" "$PWD" "$@" > {self.called}\necho "a warning" >&2\ncat {self.said}\nexit $(cat {self.said}.code)\n')
        claude.chmod(0o755)
        path = mock.patch.dict(os.environ, {"PATH": f"{folder}{os.pathsep}{os.environ['PATH']}"})
        path.start()
        self.addCleanup(path.stop)

    def check(self, report, code=0, files=None):
        self.said.write_text(report)
        Path(f"{self.said}.code").write_text(str(code))
        return feature.doctor({"agents_skip_memory": [str(self.listed)] if files is None else files})

    def rows(self, *paths):
        return REPORT.format(rows="\n".join(f"| User | {path} | 5.2k |" for path in paths))

    def test_it_passes_where_the_list_no_longer_loads(self):
        for report in (self.rows(self.other), "## Context Usage\n"):
            self.assertEqual([r.ok for r in self.check(report)], [True])
        asked = self.called.read_text().splitlines()
        self.assertEqual(asked[:4], [str(Path.home()), "-p", "/context", "--no-session-persistence"])
        self.assertEqual(json.loads(asked[-1]), {"claudeMdExcludes": [str(self.listed)]})

    def test_it_fails_where_a_file_still_loads_even_through_a_link(self):
        link = self.listed.with_name("link.md")
        link.symlink_to(self.listed)
        for files, loads in (([str(self.listed)], self.listed), ([str(link)], self.listed), ([str(self.listed)], link)):
            [found] = self.check(self.rows(loads), files=files)
            self.assertFalse(found.ok)
            self.assertIn(files[0], found.detail)

    def test_it_never_passes_without_a_report_it_can_read(self):
        for report, code in ((self.rows(self.other), 1), ("", 0), ("Not logged in", 0), ("## Context Usage\n### Memory Files\n- me.md\n", 0)):
            with self.subTest(report=report, code=code):
                self.assertEqual([r.ok for r in self.check(report, code)], [False])

    def test_it_fails_where_claude_cannot_run(self):
        with mock.patch.object(feature.subprocess, "run", side_effect=OSError("gone")):
            self.assertEqual([r.ok for r in self.check("")], [False])

    def test_a_missing_file_fails_by_name(self):
        [found] = self.check("", files=["/no/such.md"])
        self.assertEqual((found.ok, "/no/such.md" in found.detail), (False, True))

    def test_an_empty_list_starts_no_claude(self):
        self.assertEqual(self.check("", files=[]), [])
        self.assertFalse(self.called.exists())

    def test_the_doctor_runs_it(self):
        self.said.write_text(self.rows(self.listed))
        Path(f"{self.said}.code").write_text("0")
        found = {r.name: r for r in features.doctor_results({"agents_skip_memory": [str(self.listed)]})}
        self.assertFalse(found["agents_skip_memory"].ok)


class Talked(Case):
    def test_a_talk_in_a_stopped_runs_worktree_gets_its_settings_without_the_list(self):
        run = self.to_verify()
        run.stands, run.reason = "stop", "why"
        kept = {"before": json.dumps({"claudeMdExcludes": ["/yours.md"]}), "wrote": json.dumps({"claudeMdExcludes": ["/yours.md", "/me.md"], "model": "m"})}
        self.engine.store.write(SETTINGS, {run.worktree: kept})
        Path(run.worktree).mkdir(parents=True, exist_ok=True)
        (Path(run.worktree) / "CLAUDE.local.md").write_text("x")
        self.engine.talk(run)
        self.assertEqual(self.tools.talk_local, {"claudeMdExcludes": ["/yours.md"], "model": "m", "permissions": {}})
        self.assertIn("CLAUDE.local.md", self.tools.talks[-1][2])

    def test_the_list_goes_once_no_agent_works_in_the_worktree_and_yours_stays(self):
        run, rng = self.to_verify(), random.Random(1652)
        for _ in range(50):
            yours = [f"/y/{at}" for at in range(rng.randrange(3))]
            left = [*yours, *(f"/o/{at}" for at in range(rng.randrange(1, 4)))]
            works = rng.choice((False, True))
            run.stands = "finished"
            self.engine.store.write(SETTINGS, {run.worktree: {"before": json.dumps({"claudeMdExcludes": yours} if yours else {}), "wrote": json.dumps({"claudeMdExcludes": left})}})
            self.tools.local = json.dumps({"claudeMdExcludes": left})
            self.engine._lock_protected(run, works)
            self.assertEqual(json.loads(self.tools.local).get("claudeMdExcludes", []), left if works else yours)

    def test_without_the_list_a_talk_loads_its_local_settings(self):
        for kept in ({}, {"wrote": "{}", "before": None}, {"wrote": json.dumps({"claudeMdExcludes": ["/y"]}), "before": json.dumps({"claudeMdExcludes": ["/y"]})}):
            self.assertIsNone(without_skips(kept, Path("/w")))

    def test_a_path_rule_of_yours_still_starts_at_the_worktree_in_a_talk(self):
        rules = ["Read(/secret/**)", "Edit(//abs/**)", "Bash(/usr/bin/x *)"]
        kept = {"wrote": json.dumps({"claudeMdExcludes": ["/me.md"], "permissions": {"deny": rules, "defaultMode": "auto"}})}
        self.assertEqual(without_skips(kept, Path("/w"))["permissions"], {"deny": ["Read(//w/secret/**)", *rules[1:]], "defaultMode": "auto"})

    def test_a_talk_that_skips_local_settings_keeps_their_rules_and_hooks(self):
        hidden = {"matcher": "Bash", "hooks": [{"type": "command", "command": "theirs"}]}
        local = {"permissions": {"deny": ["Edit(//x/**)"]}, "hooks": {"PreToolUse": [hidden]}, "env": {"A": "1"}, "claudeMdExcludes": []}
        with tempfile.TemporaryDirectory() as files, mock.patch("workshop.tools.run") as called:
            Tools().talk("p1", Path(files), "hello", local=local)
            typed, flags = called.call_args.args[-1], json.loads((Path(files) / "talk-settings.json").read_text())
        self.assertIn("--setting-sources user,project", typed)
        self.assertIn("Edit(//x/**)", flags["permissions"]["deny"])
        self.assertIn(hidden, flags["hooks"]["PreToolUse"])
        self.assertTrue(flags["hooks"]["PostToolUse"])  # the hook that hides tokens
        self.assertEqual(flags["env"]["A"], "1")

    def test_a_talk_that_skips_local_settings_allows_their_reads_and_the_records(self):
        local = {"permissions": {"allow": ["Read(//x/**)"]}, "claudeMdExcludes": []}
        with tempfile.TemporaryDirectory() as files, mock.patch("workshop.tools.run"):
            Tools().talk("p1", Path(files), "hello", records=Path("/records"), local=local)
            flags = json.loads((Path(files) / "talk-settings.json").read_text())
        self.assertEqual(flags["permissions"]["allow"], ["Read(//x/**)", "Read(//records/**)"])

    def test_a_plain_talk_is_typed_as_before(self):
        with tempfile.TemporaryDirectory() as files, mock.patch("workshop.tools.run") as called:
            Tools().talk("p1", Path(files), "hello")
        self.assertNotIn("--setting-sources", called.call_args.args[-1])

    def test_no_talk_or_lead_chat_ever_gets_the_list(self):
        rng = random.Random(1652)
        for _ in range(20):
            ours = list({f"/listed/{rng.randrange(50)}.md" for _ in range(rng.randrange(1, 4))})
            home = Path(tempfile.mkdtemp()) / "lead"
            with configured(ours), mock.patch("workshop.tools.run") as called, mock.patch("workshop.tools.run_json", return_value={"result": {"tab": {"tab_id": "t"}, "root_pane": {"pane_id": "p"}}}):
                Tools()._lead_tab("w", home, "brief", [], None, "label", "name", resume=rng.choice((False, True)))
                Tools().talk("p1", home, "hello")
            for file in (home / LOCAL_SETTINGS, home / "talk-settings.json"):
                self.assertNotIn("/listed/", file.read_text())
            self.assertNotIn("/listed/", str(called.call_args_list))

    def test_a_lead_chat_gets_no_list_and_keeps_its_own(self):
        home = Path(tempfile.mkdtemp()) / "lead"
        with configured(FILES), mock.patch("workshop.tools.run"), mock.patch("workshop.tools.run_json", return_value={"result": {"tab": {"tab_id": "t"}, "root_pane": {"pane_id": "p"}}}):
            for resume in (False, True):
                Tools()._lead_tab("w", home, "brief", [], None, "label", "name", resume=resume)
                kept = json.loads((home / LOCAL_SETTINGS).read_text()).get("claudeMdExcludes", [])
                self.assertEqual(kept, [] if resume else [str(home.parent / name) for name in ("CLAUDE.md", ".claude/CLAUDE.md", "CLAUDE.local.md")])


if __name__ == "__main__":
    unittest.main()

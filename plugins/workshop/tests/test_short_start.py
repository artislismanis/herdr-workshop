"""A shorter start of the Principal chat, the second factor of its trial: features/short_start.md."""

import isolation  # noqa: F401
import itertools
import json
import os
import random
import re
import shlex
import subprocess
import unittest
from collections import Counter
from functools import partial, partialmethod
from pathlib import Path
from statistics import median
from unittest import mock

import test_first_use_trial as first  # noqa: E402
from test_own_folders import refused  # noqa: E402
from test_principal_work_items import SPACES, opened  # noqa: E402
from workshop import features, launch, stats, tools  # noqa: E402
from workshop.features import first_use_trial, short_start  # noqa: E402
from workshop.store import Store  # noqa: E402

PLUGIN = Path(__file__).resolve().parents[1]
HELD = ["use-workshop", "workflow-authoring", "say-less:prose"]
SPARE = ["code-review", "init", "anthropic-skills:docs", "mine"]
GUARD = re.compile(r"(?i)\bmerg|\bpost|\bcomment|\bden(y|ied|ies|ial)|\brefus|\bsecret|\btoken\b|\byes\b|\bgo\b|\bapprov|\bpublish|\bpush|\bprod\b|\bpreprod|\bdelet|\bremov|\bprivate|\bforce|ask (the person )?(first|before)")
PLUGINS = {  # name: what its folder holds beside its manifest, and what the manifest adds
    "docs": ((), {}), "notes": ((), {}), "guard": (("hooks",), {}), "server": ((), {"mcpServers": {}}), "say-less": (("hooks",), {}), "helpers": (("agents",), {}),
}


def moved(skills):
    return [line for text in skills.values() for line in text.split("part of the brief of the Principal.\n\n")[1].rstrip("\n").split("\n")]


def guarded(skills):
    return [line for line in moved(skills) if GUARD.search(line)]


class ShortStart(unittest.TestCase):
    setUp_first, save, hook = first.Trial.setUp_first, first.Trial.save, first.Trial.hook
    guard, logged, version = first.Trial.guard, first.Trial.logged, first.Trial.version

    def setUp(self):
        self.setUp_first()
        self.principal = self.root / "principal"
        self.claude = self.home / ".claude"
        self.memory = self.home / "me.md"
        self.memory.write_text("me", encoding="utf-8")
        (self.claude / "skills" / "mine").mkdir(parents=True)
        (self.claude / "skills" / "mine" / "SKILL.md").write_text("x", encoding="utf-8")
        self.plugins()
        self.slept = self.enterContext(mock.patch.object(first_use_trial.time, "sleep"))
        self.turn()
        self.full = tools.principal_brief()
        self.replies, self.chat, self.out, self.listed = itertools.count(), "", [], []
        self.open()

    def plugins(self):
        installed = {}
        for name, (parts, manifest) in PLUGINS.items():
            folder = self.home / "plugins" / name
            for part in ("skills", ".claude-plugin", *parts):
                (folder / part).mkdir(parents=True)
            (folder / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": name} | manifest), encoding="utf-8")
            installed[f"{name}@m"] = [{"scope": "user", "installPath": str(folder)}]
        (self.claude / "plugins").mkdir()
        (self.claude / "plugins" / "installed_plugins.json").write_text(json.dumps({"plugins": installed}), encoding="utf-8")
        (self.claude / "settings.json").write_text(json.dumps({"enabledPlugins": dict.fromkeys(installed, True)}), encoding="utf-8")

    def turn(self, short=True, lighter=False, skip=True):
        memory = f"agents_skip_memory = {json.dumps([str(self.memory)])}\n" if skip else ""
        (self.home / "config.toml").write_text(f'{memory}[principal]\nshort_start_trial = {str(short).lower()}\nfirst_use_trial = {str(lighter).lower()}\n[repos.r]\npath = "/r"\n', encoding="utf-8")

    def open(self, work_items="", talked=False):
        made = {"result": {"root_pane": {"pane_id": "w2:p5"}}}
        if talked:
            folder = self.claude / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(self.principal))
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "s1.jsonl").touch()
        with mock.patch.object(tools.Tools, "open_board"), mock.patch("workshop.tools.run_json", side_effect=[SPACES, {"result": {"tabs": []}}, made]), mock.patch("workshop.tools.run"):
            tools.Tools().open_principal(self.principal, work_items=work_items)

    def brief(self):
        return (self.principal / "CLAUDE.md").read_text(encoding="utf-8")

    def local(self):
        return json.loads((self.principal / ".claude" / "settings.local.json").read_text(encoding="utf-8"))

    def skills(self):
        return {path.parent.name: path.read_text(encoding="utf-8") for path in sorted((self.principal / ".claude" / "skills").glob("*/SKILL.md"))}

    def listing(self):
        """The skills Claude Code would list, going by the files of the moment."""
        try:
            off = self.local().get("skillOverrides", {})
        except (OSError, ValueError, AttributeError):  # Claude Code skips settings it can't read
            off = {}
        out = self.out
        return [name for name in (*HELD, *SPARE, *self.skills()) if name not in off] + [f"{name}:use" for name in PLUGINS if name not in (*out, "say-less")]

    def load(self, session="s1", brief=None):
        """Writes what Claude Code records as it loads: the skill list of the last start, and the files of the moment."""
        files = [{"path": str(self.principal / "CLAUDE.md"), "content": re.sub(r"<!--.*?-->\n", "", brief or self.brief())}]
        files += [{"path": str(self.memory), "content": "me"}] * (str(self.memory) not in self.local().get("claudeMdExcludes", []))
        self.write({"type": "attachment", "attachment": {"type": "skill_listing", "names": self.listed, "isInitial": True}}, {"type": "attachment", "attachment": {"type": "instructions", "files": files}}, session=session)

    def write(self, *lines, session="s1"):
        first.Trial.write(self, *lines, session=session)

    def start(self, source="startup", session="s1"):
        """A summary builds the skill list ahead of the hook, and a new chat or a `/clear` after it."""
        self.listed = self.listing() if source == "compact" else []
        if source == "startup" and session != self.chat:  # plugins load as a chat starts, ahead of what its hook writes
            path = self.principal / ".claude" / "settings.local.json"
            self.chat, self.out = session, [name.partition("@")[0] for name in json.loads(path.read_text(encoding="utf-8")).get("enabledPlugins", {})]
        with mock.patch.dict(os.environ, {"CLAUDE_ENV_FILE": str(self.home / "env")}):
            code, err = self.hook("label-check", session_id=session, source=source, transcript_path=str(self.home / f"{session}.jsonl"))
        self.assertEqual(code, 0)
        self.listed = self.listed or self.listing()
        return err

    def answer(self, session="s1"):
        at = next(self.replies)
        self.write(first.reply(at, f"m{at}", 100), session=session)

    def stretch(self, source="compact", session="s1"):
        """A start, what it loads and one reply."""
        err = self.start(source, session)
        self.load(session)
        self.answer(session)
        return err

    def shorter(self):
        return "## Skills for one job" in self.brief()

    def rules(self):
        return {path.parent.name: path.read_text(encoding="utf-8") for path in sorted((self.principal / ".claude" / "skills").glob("*/rules.md"))}

    def fresh(self):
        """No chat on record. The log stays."""
        for name in (short_start.STATE, "first-use-trial.json"):
            (self.root / name).unlink(missing_ok=True)

    def assert_no_line_lost(self, full):
        """Each line of `full` is once in the brief on disk or in a `rules.md`."""
        kept = self.brief().partition("## Skills for one job")[0].split("\n")
        self.assertEqual(Counter(filter(None, [*kept, *(moved(self.rules()) if self.shorter() else ())])), Counter(filter(None, full.split("\n"))))

    def test_the_brief_memory_files_and_skills_take_turns_at_each_summary_clear_and_new_chat(self):
        seen = []
        for source, session in (("startup", "s1"), ("compact", "s1"), ("compact", "s1"), ("clear", "s2"), ("startup", "s3"), ("compact", "s3")):
            self.stretch(source, session)
            seen.append(self.shorter())
            self.assertEqual(self.local().get("claudeMdExcludes"), [str(self.memory)] if self.shorter() else None)
            if not self.shorter():
                self.assertEqual(self.brief(), self.full)
        self.assertEqual(seen, [False, True, False, True, False, True])
        self.assertEqual([one["version"] for one in self.logged()], ["today+today", "today+today", "today+shorter", "today+today"])  # the first summary of s1 had the list of its new chat
        self.assertEqual({one["tokens_start"] for one in self.logged()}, {100})
        self.assertEqual(self.slept.call_args_list, [mock.call(3)] * 6)

    def test_the_skill_list_takes_turns_and_each_summary_after_the_first_has_the_list_of_its_version(self):
        short, full = {*HELD, *short_start.JOBS}, {*HELD, *SPARE}
        seen = []
        for source in ("startup", *["compact"] * 5):
            self.stretch(source)
            seen.append((self.shorter(), {name for name in self.listed if not name.endswith(":use")}))
        self.assertEqual(seen, [(False, full), (True, full), (False, full), (True, short), (False, full), (True, short)])
        self.start("compact")
        self.assertEqual([one["version"] for one in self.logged()], ["today+today", "today+today", "today+shorter", "today+today", "today+shorter"])

    def test_any_row_of_starts_gives_each_stretch_its_turn_its_files_and_its_event(self):
        """Property: the turn moves on at a summary, logged or not, and else follows the last logged one. Only a stretch that had all of its version has an event."""
        made, events = random.Random(1729), Counter()
        for at in range(24):
            on = (at % 2 == 1, True)
            with self.subTest(at=at, on=on):
                self.turn(lighter=on[0])
                self.fresh()
                self.open()
                before, wanted, given, session, chat = len(self.logged()), [], "", "", []
                last = self.logged()[-1]["version"] if self.logged() else ""
                for n in range(12):
                    source = made.choice(("compact", "compact", "compact", "compact", "clear", "startup")) if n else "startup"
                    if source != "compact":
                        session, chat = f"r{at}-{n}", []
                    given = first_use_trial.after(given if source == "compact" else last, on)
                    self.start(source, session)
                    short, following = given.endswith("+shorter"), first_use_trial.after(given, on) if source == "compact" else given
                    self.assertEqual((self.version(session), self.shorter(), "claudeMdExcludes" in self.local()), (given, short, short))
                    hidden = set(self.local().get("skillOverrides", {}))
                    if following.endswith("+shorter"):
                        self.assertEqual((("mine" in hidden), hidden & {*HELD, *short_start.JOBS}), (True, set()))
                    else:
                        self.assertEqual(hidden, set(self.skills()))
                    chat.append(given)
                    missed = made.random() < 0.2
                    self.load(session, brief="another brief" if missed else None)
                    self.answer(session)
                    if not missed and ("mine" not in self.listed) == short:
                        wanted.append(given)
                        last = given
                    if made.random() < 0.2:
                        self.start("resume", session)
                        self.assertEqual((self.version(session), self.shorter()), (given, short))
                        self.assertEqual("mine" not in self.listing(), first_use_trial.after(given, on).endswith("+shorter"))
                    share = 4 if on[0] else 2
                    self.assertEqual(len(set(chat[-share:])), len(chat[-share:]))
                self.start("compact", session)
                self.assertEqual([one["version"] for one in self.logged()[before:]], wanted)
                events.update(wanted)
        self.assertEqual(len(events), 4)
        self.assertGreater(min(events.values()), 5)

    def test_the_first_summary_of_a_chat_counts_only_after_a_resume_wrote_its_list(self):
        for source, session, resumed in (("startup", "s1", False), ("startup", "s2", True), ("clear", "s3", False), ("clear", "s4", True)):
            with self.subTest(source=source, resumed=resumed):
                self.stretch(source, session)
                if resumed:
                    self.start("resume", session)
                self.stretch("compact", session)
                before = len(self.logged())
                self.start("compact", session)
                self.assertEqual(len(self.logged()) - before, resumed)

    def test_no_stretch_is_logged_with_the_list_of_the_other_version(self):
        """Property: any row of starts, with the list built ahead of the hook at a summary alone or at each start."""
        made, versions = random.Random(1729), Counter()
        for at in range(20):
            always = made.random() < 0.5
            with self.subTest(at=at, always=always):
                self.fresh()
                self.open()
                before, listed, session = len(self.logged()), {}, ""
                for n in range(12):
                    source = made.choice(("compact", "compact", "compact", "clear", "startup")) if n else "startup"
                    session = f"p{at}-{n}" if source != "compact" else session
                    if source == "startup" and made.random() < 0.7:
                        self.open()
                    ahead = self.listing()
                    self.start(source, session)
                    if always:
                        self.listed = ahead
                    self.load(session)
                    tokens = 1000 * (at + 1) + n
                    self.write(first.reply(next(self.replies), f"p{tokens}", tokens), session=session)
                    listed[tokens] = "mine" not in self.listed, "principal-open" in self.listed
                self.start("compact", session)
                for one in self.logged()[before:]:
                    self.assertEqual(listed[one["tokens_start"]], (one["version"].endswith("+shorter"),) * 2)
                    versions[one["version"]] += 1
        self.assertGreater(min(versions["today+today"], versions["today+shorter"]), 40)

    def test_a_list_that_comes_later_in_a_stretch_does_not_count(self):
        for source in ("startup", "compact", "compact", "compact"):
            self.stretch(source)
        self.assertTrue(self.shorter())
        self.write({"type": "attachment", "attachment": {"type": "skill_listing", "names": SPARE, "isInitial": False}})
        self.answer()
        self.start("compact")
        self.assertEqual(self.logged()[-1]["version"], "today+shorter")

    def test_the_rules_stay_on_disk_for_the_stretch_that_reads_them_and_no_skill_text_holds_one(self):
        for tag in ("", "[ai]"):
            self.fresh()
            self.open(tag)
            full = tools.principal_brief(tag)
            self.stretch("startup", f"s{len(tag)}")
            for _ in range(4):
                self.stretch("compact", f"s{len(tag)}")
                skills = self.skills()
                self.assertEqual((set(skills), set(self.rules())), (set(short_start.JOBS),) * 2)
                for name, text in skills.items():
                    self.assertIn(f"`{self.principal / '.claude' / 'skills' / name / 'rules.md'}`", text)
                    self.assertFalse({line for line in text.split("\n") if line} & {*full.split("\n")})
                self.assert_no_line_lost(full)

    def test_no_agent_may_write_the_file_that_the_brief_comes_back_from(self):
        self.stretch("startup")
        kept = [path for path in self.root.rglob("*.json") if json.dumps(self.full)[1:-1] in path.read_text(encoding="utf-8")]
        self.assertEqual(kept, [self.principal / "short-start.json"])
        work = self.home / "work"
        for deny in (tools.agent_settings(work)["permissions"]["deny"], self.local()["permissions"]["deny"]):
            self.assertTrue(refused(deny, "Write", str(kept[0])))
            for command in ("cp x {}", "mv x {}", "tee {}", "sed -i s/a/b/ {}", "echo x > {}"):
                with self.subTest(command):
                    self.assertTrue(refused(deny, "Bash", command.format(kept[0])))

    def test_plugin_skills_take_turns_at_each_new_chat_and_never_at_a_summary_or_resume(self):
        """Claude Code reads plugins once, as a chat starts. So the tab sets them ahead of that, and no start hook changes them."""
        out = dict.fromkeys(["docs@m", "notes@m"], False)
        seen = []
        rows = ((0, "startup", "s1"), (0, "compact", "s1"), (0, "resume", "s1"), (0, "clear", "s2"), (1, "startup", "s3"), (0, "compact", "s3"), (0, "resume", "s3"), (2, "startup", "s4"), (0, "startup", "s5"), (1, "startup", "s6"))
        for opens, source, session in rows:  # the tab of s4 is opened twice, and s5 starts by hand with no tab
            for _ in range(opens):
                self.open()
            before = self.local().get("enabledPlugins")
            self.stretch(source, session)
            self.assertEqual(self.local().get("enabledPlugins"), before, (source, session))
            seen.append(before)
        self.assertEqual(seen, [None, None, None, None, out, out, out, None, None, out])
        self.start("compact", "s6")
        self.assertEqual([one["plugins_out"] for one in self.logged()], [False, False, True, False, False, True])  # the first summaries of s1 and s3 count for nothing

    def test_a_tab_that_takes_up_the_last_chat_keeps_its_plugins(self):
        for session, plugins in (("s1", None), ("s2", {"docs@m": False, "notes@m": False})):
            with self.subTest(session):
                self.stretch("startup", session)
                self.assertEqual(self.local().get("enabledPlugins"), plugins)
                with mock.patch.object(first_use_trial.transcripts, "transcripts", return_value=self.home):
                    self.open(talked=True)
                self.assertEqual(self.local().get("enabledPlugins"), plugins)
                self.start("resume", session)
                self.assertEqual(self.local().get("enabledPlugins"), plugins)
                for path in (self.claude / "projects").glob("*/*.jsonl"):
                    path.unlink()
                self.open()

    def test_the_hook_runs_no_program(self):
        with mock.patch.object(subprocess, "Popen", side_effect=AssertionError("ran")), mock.patch.object(os, "system", side_effect=AssertionError("ran")):
            for source in ("startup", "compact", "clear", "resume", "compact"):
                self.assertNotIn("failed", self.stretch(source))

    def test_today_writes_what_the_trial_turned_off_writes(self):
        for tag in ("", "[ai]"):
            with self.subTest(tag=tag):
                found = []
                for short in (False, True):
                    self.turn(short=short)
                    self.fresh()
                    self.open(tag)
                    opening = (self.brief(), (self.principal / ".claude" / "settings.local.json").read_bytes(), self.skills())
                    self.stretch("startup", f"n{len(tag)}")
                    found.append((opening, self.brief(), (self.principal / ".claude" / "settings.local.json").read_bytes()))
                self.assertEqual(found[0], found[1])
                off = json.loads(found[0][2])
                self.stretch("compact", f"n{len(tag)}")
                self.assertTrue(self.shorter())
                self.stretch("compact", f"n{len(tag)}")
                self.assertEqual((self.brief(), self.local() | {"skillOverrides": None}), (found[0][1], off | {"skillOverrides": None}))
                self.stretch("compact", f"n{len(tag)}")
                self.assertTrue(self.shorter())
                self.start("clear", f"c{len(tag)}")
                self.assertEqual((self.brief(), (self.principal / ".claude" / "settings.local.json").read_bytes(), self.skills()), (*found[0][1:], {}))

    def test_off_a_tab_writes_as_the_old_code_did(self):
        """The old `_lead_tab` had no call to the trial."""
        made = random.Random(1729)
        for at in range(12):
            tag, talked = made.choice(("", "[ai]", "[bot]")), made.random() < 0.5
            with self.subTest(at=at, tag=tag, talked=talked):
                self.turn(short=True)
                self.open(tag)  # leaves what a trial left behind
                self.turn(short=False, lighter=made.random() < 0.5, skip=made.random() < 0.5)
                found = []
                for old in (True, False):
                    with mock.patch.object(first_use_trial, "opened", side_effect=None if old else first_use_trial.opened):
                        self.open(tag, talked)
                    found.append(((self.principal / "CLAUDE.md").read_bytes(), (self.principal / ".claude" / "settings.local.json").read_bytes()))
                self.assertEqual(found[0], found[1])
                self.assertEqual((self.skills(), (self.root / short_start.STATE).exists()), ({}, False))

    def test_the_deny_rules_and_hooks_are_the_same_in_each_version(self):
        def kept():
            return {key: self.local().get(key) for key in ("permissions", "hooks", "env", "model")}

        wanted = kept()
        for source in ("startup", "compact", "compact", "clear"):
            self.stretch(source)
            self.assertEqual(kept(), wanted)
        self.turn(short=False)
        self.stretch()
        self.assertEqual(kept(), wanted)
        self.assertTrue(wanted["permissions"]["deny"] and wanted["hooks"])

    def test_a_lead_a_talk_and_a_run_agent_get_the_same_with_the_trial_on_and_off(self):
        found = []
        for short in (True, False):
            self.turn(short=short)
            lead = self.principal / "lead-x"
            with mock.patch.object(tools.Tools, "open_board"), mock.patch("workshop.tools.run_json", side_effect=[SPACES, {"result": {"root_pane": {"pane_id": "p"}}}]), mock.patch("workshop.tools.run"):
                tools.Tools().open_workstream_lead(lead, "brief", [], [], "Lead x")
            local = json.loads((lead / ".claude" / "settings.local.json").read_text(encoding="utf-8"))
            self.assertEqual(local["skillOverrides"], dict.fromkeys(short_start.JOBS, "off"))
            with mock.patch("workshop.tools.run") as called:
                tools.Tools().talk("p", self.home, "hi")
            talk = json.loads(Path(shlex.split(called.call_args.args[4].partition("--settings ")[2])[0]).read_text(encoding="utf-8"))
            talk.get("env", {}).pop("OTEL_RESOURCE_ATTRIBUTES", None)
            agent = tools.launch_profile({}, self.home / "work", skills=True)
            found.append((local, (lead / "CLAUDE.md").read_text(encoding="utf-8"), sorted(lead.rglob("SKILL.md")), talk["permissions"]["deny"], talk.keys(), agent.args, agent.settings, tools.agent_settings(self.home / "work")))
        self.assertEqual(found[0], found[1])

    def test_each_line_of_the_brief_is_in_the_short_brief_or_in_one_rules_file(self):
        for tag in ("", "[ai]"):
            with self.subTest(tag=tag):
                brief = tools.principal_brief(tag)
                short, skills = short_start.split(brief, Path("/s"))
                head = short.index("## Skills for one job")
                both = [*short[:head].split("\n"), *moved(skills)]
                self.assertEqual(Counter(filter(None, both)), Counter(filter(None, brief.split("\n"))))
                self.assertGreaterEqual(sum(len(line) + 1 for line in moved(skills)), 8000)
                self.assertLessEqual(len(short), len(brief) - 8000)
                self.assertEqual(guarded(skills), [])

    def test_the_guard_words_catch_a_line_that_moves(self):
        made = "Do these as the chat opens, and again after a restart:\n- Start more work while load is low, then merge it."
        self.assertEqual(guarded(short_start.split(made, Path("/s"))[1]), ["- Start more work while load is low, then merge it."])

    def test_each_job_has_a_skill_named_with_it_in_the_short_brief(self):
        short, skills = short_start.split(self.full, Path("/s"))
        named = dict(re.findall(r"^- `([\w-]+)`: (.+)$", short.partition("## Skills for one job")[2], re.M))
        described = {name: re.match(rf"---\nname: {name}\ndescription: ([^\n:#]+)\n---\n", short_start._skill(name, Path("/s")))[1] for name in skills}
        self.assertEqual(named, described)
        self.assertEqual(set(named), set(short_start.JOBS))
        for _, starts in short_start.JOBS.values():
            for start in starts:
                with self.subTest(start):
                    self.assertEqual(sum(line.startswith(start) for line in self.full.split("\n")), 1)

    def test_any_brief_keeps_each_line_once_and_moves_no_line_nobody_listed(self):
        """Property: each line is in one place, and a new line, a guard too, stays in the brief."""
        made = random.Random(1729)
        listed = [start for _, starts in short_start.JOBS.values() for start in starts]
        lines = [line for line in tools.principal_brief("[ai]").split("\n") if line]
        for at in range(200):
            new = [f"- New rule {at}.{n}: ask before you merge." for n in range(made.randrange(3))]
            brief = made.sample(lines, made.randrange(1, len(lines))) + new + made.sample(listed, made.randrange(4))
            made.shuffle(brief)
            short, skills = short_start.split("\n".join(brief), Path("/s"))
            kept = short[: short.index("## Skills for one job")].split("\n")
            self.assertEqual(Counter(filter(None, [*kept, *moved(skills)])), Counter(brief))
            self.assertFalse(set(new) - set(kept))
            self.assertFalse([line for line in moved(skills) if GUARD.search(line)])

    def test_a_listed_line_the_brief_no_longer_has_is_skipped(self):
        with mock.patch.dict(short_start.JOBS, {"principal-gone": ("Load never.", ("- A line that has gone",))}):
            short, skills = short_start.split(self.full, Path("/s"))
        self.assertNotIn("principal-gone", short + "".join(skills))

    def test_a_brief_that_has_changed_loses_no_line_in_use(self):
        gone = (*short_start.JOBS["principal-evening"][1], "- Write done lines")
        changed = "\n".join(line for line in self.full.split("\n") if not line.startswith(gone)) + "\n- A new rule\n"
        with mock.patch.object(tools, "principal_brief", return_value=changed):
            self.open()
        for source in ("startup", "compact", "compact", "compact"):
            self.stretch(source)
            self.assert_no_line_lost(changed)
        self.assertEqual((self.shorter(), set(self.rules())), (True, set(short_start.JOBS) - {"principal-evening"}))

    def test_stretches_with_only_the_shorter_start_on_stay_out_of_the_first_trial(self):
        for source in ("startup", "compact", "compact", "compact"):
            self.stretch(source)
        found = stats.stats_data(Store(self.root).history(), {})
        self.assertEqual(sum(one["stretches"] for one in found["short_start_trial"].values()), 2)
        self.assertNotIn("first_use_trial", found)

    def test_the_event_and_stats_have_the_factor_apart_from_the_first(self):
        self.turn(lighter=True)
        for source in ("startup", "compact", "compact", "compact"):
            self.stretch(source)
        log = Store(self.root).history()
        found = stats.stats_data(log, {})
        self.assertEqual({version: one["stretches"] for version, one in found["short_start_trial"].items()}, {"today": 2, "shorter": 1})
        self.assertEqual({version: one["stretches"] for version, one in found["first_use_trial"].items()}, {"today": 2, "lighter": 1})
        self.assertRegex(stats.stats(log, {}), r"Shorter start trial, the median for a stretch:\n +today +shorter\n +stretches +2 +1\n")

    def test_the_first_factor_has_the_figures_the_old_code_gave(self):
        """Property: the old `figures` went by the first word of each version."""

        def old(events):
            logged = [one for one in events if one["type"] == "principal_stretch"]
            found = {}
            for version in ("today", "lighter") if logged else ():
                mine = [one for one in logged if one["version"].split("+")[0] == version]
                ratios = [one["calls"] * 10_000 / grew for one in mine if (grew := one["tokens_end"] - one["tokens_start"]) > 0]
                found[version] = {"stretches": len(mine), **{name: median(one[name] for one in mine) if mine else None for name in first_use_trial.FIGURES}, "calls_per_10k": round(median(ratios), 2) if ratios else None}
            return found

        made = random.Random(1729)
        for _ in range(200):
            versions = ["today", "lighter", "today+today", "lighter+shorter", "today+shorter", "lighter+today"]
            log = [{"type": made.choice(("principal_stretch", "other")), "version": made.choice(versions), **{name: made.randrange(50) for name in first_use_trial.FIGURES}} for _ in range(made.randrange(8))]
            self.assertEqual(first_use_trial.figures(log), old(log))

    def test_with_one_or_both_factors_on_the_versions_take_turns(self):
        for on, wanted in (((True, False), ["today", "lighter"]), ((False, True), ["today+today", "today+shorter"]), ((True, True), ["today+today", "lighter+today", "today+shorter", "lighter+shorter"])):
            with self.subTest(on=on):
                turns = [first_use_trial.after("", on)]
                for _ in range(11):
                    turns.append(first_use_trial.after(turns[-1], on))
                self.assertEqual(turns, list(itertools.islice(itertools.cycle(wanted), 12)))

    def test_turning_it_off_brings_back_today_and_keeps_what_others_added(self):
        for source, session in (("compact", "s1"), ("startup", "s2")):
            with self.subTest(source):
                self.turn()
                self.open()
                self.stretch("startup")
                if not self.shorter():
                    self.stretch()
                self.assertTrue(self.shorter())
                local = self.local()
                local["permissions"]["allow"] = [*local["permissions"].get("allow", []), "Bash(ls)"]
                local["skillOverrides"]["theirs"] = "off"
                (self.principal / ".claude" / "settings.local.json").write_text(json.dumps(local), encoding="utf-8")
                self.turn(short=False)
                self.start(source, session)
                now = self.local()
                self.assertEqual((self.brief(), self.skills(), (self.root / short_start.STATE).exists()), (self.full, {}, False))
                self.assertEqual((now.get("skillOverrides"), "claudeMdExcludes" in now, "enabledPlugins" in now), ({"theirs": "off"}, False, False))
                self.assertIn("Bash(ls)", now["permissions"]["allow"])

    def test_a_turn_keeps_what_others_added_to_the_settings(self):
        self.stretch("startup")
        local = self.local() | {"claudeMdExcludes": ["/theirs.md"]}
        local["permissions"]["allow"] = ["Bash(ls)"]
        (self.principal / ".claude" / "settings.local.json").write_text(json.dumps(local), encoding="utf-8")
        for excludes in (["/theirs.md", str(self.memory)], ["/theirs.md"]):
            self.stretch()
            self.assertEqual((self.local()["claudeMdExcludes"], self.local()["permissions"]["allow"]), (excludes, ["Bash(ls)"]))

    def test_a_start_that_did_not_load_logs_nothing_and_the_turns_go_on(self):
        for source in ("startup", "compact", "compact"):
            self.stretch(source)
        for loads in ("stale", "none", "memory", "list"):
            with self.subTest(loads):
                if loads == "none":
                    (self.home / "s1.jsonl").unlink()
                self.start("compact")
                self.assertEqual(self.version(), "today+shorter")
                before = len(self.logged())
                if loads == "stale":
                    self.load(brief=self.full)
                elif loads == "memory":
                    self.load()
                    self.write({"type": "attachment", "attachment": {"type": "instructions", "files": [{"path": str(self.principal / "CLAUDE.md"), "content": self.brief()}, {"path": str(self.memory)}]}})
                elif loads == "list":
                    self.listed = [*HELD, *SPARE]
                    self.load()
                self.answer()
                self.assertIn("isn't logged", self.stretch())
                self.assertEqual((len(self.logged()), self.version()), (before, "today+today"))
                self.stretch()
                self.stretch()
                self.assertEqual([one["version"] for one in self.logged()[before:]], ["today+today", "today+shorter"])

    def test_a_load_recorded_before_the_hook_runs_counts_for_the_next_stretch(self):
        self.stretch("startup")
        self.write(first.BOUNDARY)
        self.load()
        self.start("compact")
        self.answer()
        self.start("compact")
        self.assertEqual([one["version"] for one in self.logged()], ["today+today"])

    def test_a_resumed_chat_keeps_its_version_after_its_tab_is_opened_again(self):
        self.stretch("startup")
        self.stretch()
        short = self.brief()
        self.open(talked=True)
        self.assertEqual(self.brief(), short)
        (self.principal / "CLAUDE.md").write_text(self.full, encoding="utf-8")
        self.start("resume")
        self.assertEqual((self.brief(), self.version()), (short, "today+shorter"))
        self.assert_no_line_lost(self.full)
        self.assertEqual(set(self.local()["skillOverrides"]), set(short_start.JOBS))  # the list of the next stretch, which is `today`

    def test_a_tab_that_starts_a_new_chat_has_its_version_in_place_before_it_loads(self):
        self.stretch("startup")
        self.open()
        self.assertTrue(self.shorter())
        opening = self.brief()
        self.start("startup", "s2")
        self.assertEqual((self.brief(), self.version("s2")), (opening, "today+shorter"))

    def test_a_second_start_hook_for_a_summary_changes_nothing(self):
        """Property: any row of starts, each run twice."""
        made = random.Random(1729)
        self.turn(lighter=True)
        for at in range(30):
            source, session = made.choice(("startup", "compact", "clear", "resume")), f"s{made.randrange(3)}"
            if source == "resume":
                continue
            self.stretch(source, session)
            self.start("compact", session)
            wanted = (self.brief(), self.local(), self.skills(), len(self.logged()), self.version(session))
            self.start("compact", session)
            self.assertEqual((self.brief(), self.local(), self.skills(), len(self.logged()), self.version(session)), wanted)

    def test_a_hook_killed_between_two_writes_leaves_settings_that_the_next_start_puts_right(self):
        deny = self.local()["permissions"]["deny"]
        write, record = short_start.write_whole, Store.write
        for source in ("compact", "clear", "startup"):  # the next start
            session = f"{source}-0"
            self.turn()
            self.stretch("startup", session)
            for at in itertools.count():
                calls = itertools.count()

                def killed(*args, do, stop=at, calls=calls):
                    if next(calls) == stop:
                        raise KeyboardInterrupt
                    return do(*args)

                with mock.patch.object(short_start, "write_whole", partial(killed, do=write)), mock.patch.object(Store, "write", partialmethod(killed, do=record)):
                    try:
                        self.start("compact", session)
                        break
                    except KeyboardInterrupt:
                        pass
                self.assertEqual(self.local()["permissions"]["deny"], deny)
                session = session if source == "compact" else f"{source}-{at + 1}"
                self.stretch(source, session)
                with self.subTest(source=source, at=at):
                    short = self.version(session).endswith("shorter")
                    short_list = short != (source == "compact")
                    self.assertEqual((self.shorter(), "claudeMdExcludes" in self.local()), (short, short))
                    self.assertEqual(set(self.skills()), set(short_start.JOBS) if short or short_list else set())
                    hidden = set(self.local().get("skillOverrides", {}))
                    self.assertEqual(("mine" in hidden, hidden & {*short_start.JOBS}), (short_list, set() if short_list else set(self.skills())))
            self.assertGreater(at, 6)
            self.turn(short=False)
            self.start("compact", session)
            self.assertFalse({"skillOverrides", "claudeMdExcludes", "enabledPlugins"} & set(self.local()))
            self.open()

    def test_a_second_chat_ends_the_first_which_logs_nothing_more(self):
        self.stretch("startup")
        self.stretch("startup", "s2")
        self.stretch("compact", "s1")
        self.start("compact", "s1")
        self.assertEqual(len(self.logged()), 1)

    def test_settings_that_cannot_be_read_are_left_and_the_chat_starts_as_today(self):
        path = self.principal / ".claude" / "settings.local.json"
        self.stretch("startup")
        for text in ("{", "[]", None):
            with self.subTest(text=text):
                path.unlink(missing_ok=True)
                if text is not None:
                    path.write_text(text, encoding="utf-8")
                self.assertIn("can't be read", self.start("compact"))
                self.assertEqual((self.brief(), self.skills(), self.version()), (self.full, {}, "today+today"))
                self.assertEqual(path.read_text(encoding="utf-8") if path.exists() else None, text)

    def test_with_no_memory_files_listed_the_rest_still_works(self):
        self.turn(skip=False)
        for source in ("startup", "compact", "compact", "compact"):
            self.stretch(source)
        self.assertEqual((self.shorter(), "claudeMdExcludes" in self.local()), (True, False))
        self.assertEqual({name for name in self.listed if not name.endswith(":use")}, {*HELD, *short_start.JOBS})
        self.assert_no_line_lost(self.full)
        self.start("compact")
        self.assertEqual(self.logged()[-1]["version"], "today+shorter")

    def test_skills_a_chat_listed_are_hidden_and_the_prose_skill_stays(self):
        self.write({"type": "attachment", "attachment": {"type": "skill_listing", "names": ["seen", "my:prose", "docs:use"]}})
        (self.home / "config.toml").write_text('prose_skill = "my:prose"\n[principal]\nshort_start_trial = true\n[repos]\n', encoding="utf-8")
        self.stretch("startup")
        self.stretch()
        self.stretch()
        self.assertEqual(set(self.local()["skillOverrides"]), {"seen", "mine", "say-less:prose", *SPARE} - {"say-less:prose"})

    def test_the_plugin_of_the_prose_skill_stays_on(self):
        (self.home / "config.toml").write_text('prose_skill = "docs:use"\n[principal]\nshort_start_trial = true\n[repos]\n', encoding="utf-8")
        self.stretch("startup")
        self.open()
        self.assertEqual(self.local()["enabledPlugins"], {"notes@m": False})

    def test_the_setting_takes_true_or_false(self):
        self.assertEqual(launch.bad_roles({"principal": {"short_start_trial": True}}), "")
        self.assertEqual(launch.bad_roles({"principal": {"short_start_trial": "yes"}}), "principal.short_start_trial must be true or false")
        self.assertEqual(features.bad_settings({"principal": {"short_start_trial": False}}), "")


if __name__ == "__main__":
    unittest.main()

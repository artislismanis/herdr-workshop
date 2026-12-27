"""The set-up-workshop skill names only what exists, changes nothing on a rerun and has eval cases that load."""
import isolation  # noqa: F401
import hashlib
import itertools
import os
import random
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_skill_evals import REPO, call, grader, pattern
from workshop import features
from workshop.__main__ import COMMANDS, forms, full_usage

SKILL = REPO / "claude/skills/set-up-workshop/SKILL.md"
CASES = SKILL.parent / "evals"
CONFIG_CASES = REPO / "claude/skills/workshop-config/evals"
PAGES = "https://github.com/artislismanis/herdr-workshop/blob/main/"


def text() -> str:
    return SKILL.read_text(encoding="utf-8")


def code(markdown: str) -> list[str]:
    """Each line of a fenced block and each code span."""
    blocks = re.findall(r"^```\w*\n(.*?)^```$", markdown, re.M | re.S)
    spans = re.findall(r"`([^`\n]+)`", re.sub(r"^```.*?^```$", "", markdown, flags=re.M | re.S))
    return [*(line for block in blocks for line in block.splitlines()), *spans]


def config_found(markdown: str) -> list[str]:
    """Each TOML table and each key of the example config that the text holds."""
    example = (REPO / "plugins/workshop/config.example.toml").read_text(encoding="utf-8")
    keys = set(re.findall(r"^\s*(?:#\s*)?([A-Za-z_]\w*)\s*=", example, re.M))
    found = re.findall(r"^\s*\[\[?[\w.<>-]+\]\]?\s*(?:#.*)?$|`\[[\w.<>-]+\]`", markdown, re.M)
    for key in sorted(keys):
        # a key with `_` is no plain word, so it counts anywhere
        anywhere = rf"(?<![\w-]){key}(?![\w-])" if "_" in key else rf"`{key}`|^\s*{key}\s*=|\b{key} = "
        if re.search(anywhere, markdown, re.M):
            found.append(key)
    return found


def made_up(markdown: str) -> list[str]:
    """Each `workshop` command or flag, and each flag of install.sh, that the code doesn't have."""
    usage = forms(full_usage(features.gather("COMMANDS", COMMANDS, "__main__.py")))
    usage_of = {name: " ".join(form for form in usage if form.split()[0] == name) for name in {form.split()[0] for form in usage}}
    install = subprocess.run(["bash", REPO / "install.sh", "--help"], check=True, capture_output=True, text=True).stdout
    found = []
    for line in code(markdown):
        for name, rest in re.findall(r"(?:^|[;&|]\s*)workshop ([a-z][\w-]*)([^;&|#`]*)", line):
            flags = re.findall(r"(?<!\S)--[\w-]+", rest)
            if name not in usage_of:
                found.append(f"workshop {name}")
            found += [f"workshop {name} {flag}" for flag in flags if flag not in re.findall(r"--[\w-]+", usage_of.get(name, ""))]
        for rest in re.findall(r"install\.sh([^;&|#`]*)", line):
            found += [f"install.sh {flag}" for flag in re.findall(r"(?<!\S)--[\w-]+", rest) if flag not in re.findall(r"--[\w-]+", install)]
    return found


def anchors(page: Path) -> set[str]:
    """The anchor GitHub gives each heading."""
    headings = re.findall(r"^#{1,6} +(.*)$", page.read_text(encoding="utf-8"), re.M)
    return {re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-") for heading in headings}


def missing_pages(markdown: str) -> list[str]:
    """Each link to a page of this repo that isn't there, and each relative link, which leads nowhere once installed."""
    found = [link for link in re.findall(r"\]\(([^)]+)\)", markdown) if not link.startswith("https://")]
    for link in re.findall(re.escape(PAGES) + r"[^\s)|]+", markdown):
        path, _, anchor = link.removeprefix(PAGES).rstrip(".,").partition("#")
        if not (REPO / path).is_file() or anchor and anchor not in anchors(REPO / path):
            found.append(link)
    return found


def section(title: str) -> str:
    [found] = re.findall(rf"^(#+) {re.escape(title)}[^\n]*\n(.*?)(?=^\1 |^## |\Z)", text(), re.M | re.S)
    return found[1]


CHANGES = re.compile(r"git clone |\./install\.sh(?! --(?:check|dry-run))|herdr plugin link|gh label create|gh issue edit|workshop doctor(?! --no-launch)|workshop start")
ASK = re.compile(r"\bask(?:, then| before| whether|\.)|for a yes to run", re.I)


def asks(markdown: str) -> list[tuple[str, re.Match | None]]:
    """Each command of the six steps that changes something, with the ask for a yes before it.

    A command in a sentence needs the ask on its own line. One in a block needs it after the last such command or heading.
    """
    found, at, fenced, changed = [], markdown.index("## 1. Tools"), False, False
    since = at
    for line in markdown[at:].splitlines(keepends=True):
        if line.startswith("```"):
            if fenced and changed:
                since = at
            fenced, changed = not fenced, False
        elif not fenced and line.startswith("#"):
            since = at
        for change in CHANGES.finditer(line):
            if fenced or line[:change.start()].count("`") % 2:
                before = [*ASK.finditer(markdown, since if fenced else at, at + change.start())]
                found.append((change[0].strip(), before[-1] if before else None))
                changed = True
                if not fenced:
                    since = at + len(line)
        at += len(line)
    return found


def secrets_asked(markdown: str) -> list[str]:
    """Each sentence that names a token or password, apart from one that says never to ask for it."""
    sentences = re.split(r"(?<=[.:?])\s+|\n", markdown)
    return [line for line in sentences if re.search(r"\b(?:tokens?|passwords?|secrets?|api keys?)\b", line, re.I) and "Never ask for" not in line]


def quoted(command: str) -> list[str]:
    """The command with quotes from one edge of a word or path part to another, in each way."""
    found = []
    for word in re.finditer(r"\S+", command):
        edges = {0, len(word[0]), *(edge for slash in re.finditer("/", word[0]) for edge in slash.span())}
        for first, last in itertools.combinations(sorted(word.start() + edge for edge in edges), 2):
            found += [f"{command[:first]}{mark}{command[first:last]}{mark}{command[last:]}" for mark in "\"'"]
    return found


def tree(root: Path) -> str:
    seen = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        seen.update(f"{path.relative_to(root)} {path.lstat().st_mode}".encode())
        if path.is_symlink():
            seen.update(os.readlink(path).encode())
        elif path.is_file():
            seen.update(path.read_bytes())
    return seen.hexdigest()


class SetUpSkill(unittest.TestCase):
    def test_the_six_steps_are_in_order_and_each_checks_first(self):
        steps = re.findall(r"^## (\d)\. (.+)$", text(), re.M)
        titles = ["Tools", "Install", "First repo", "Doctor", "First ticket", "Where to look"]
        self.assertEqual(steps, [(str(number), title) for number, title in enumerate(titles, 1)])
        for number, title in steps:
            self.assertIn("Check ", section(f"{number}. {title}"), title)

    def test_the_config_is_left_to_workshop_config(self):
        self.assertIn("`workshop-config` skill", section("3. First repo"))
        self.assertEqual(config_found(text()), [])
        for planted in ("[repos.app]\n", "Set `label` first.\n", 'base = "main"\n', "Raise max_active.\n", "The `[jira]` table.\n"):
            self.assertTrue(config_found(planted), planted)

    def test_both_ways_to_install_and_what_the_plugin_alone_lacks(self):
        self.assertIn("./install.sh", section("Full workbench"))
        alone = section("Plugin alone")
        self.assertIn("herdr plugin link", alone)
        for lack in ("No setup hook", "`hunk-pr-notes`", "`hunk-pr-push`", "`workshop schedule` has nothing to turn on", "`annotate`", "`workshop update`"):
            self.assertIn(lack, alone)

    def test_each_change_waits_for_a_yes(self):
        rules = section("How to run each step")
        self.assertIn("Get a yes before you install, create a label or edit an issue. Get one before the full `workshop doctor` or a ticket start too.", rules)
        found = asks(text())
        self.assertEqual([command for command, _ in found],
                         ["git clone", "./install.sh", "./install.sh", "herdr plugin link", "workshop doctor", "gh label create", "gh issue edit", "workshop start"])
        self.assertEqual([command for command, ask in found if not ask], [])
        for number, (command, ask) in enumerate(found):
            with self.subTest(dropped=command, number=number):
                without = text()[:ask.start()] + text()[ask.end():]
                self.assertEqual([at for at, (_, left) in enumerate(asks(without)) if not left], [number])

    def test_no_token_is_asked_for_in_chat(self):
        self.assertIn("- Never ask for a token or password in chat.\n", section("How to run each step"))
        self.assertEqual(secrets_asked(text()), [])
        for planted in ("Ask for the Jira token.", "Have them paste their password here.", "Which API key do you use?"):
            self.assertEqual(secrets_asked(f"{text()}\n{planted}\n"), [planted])

    def test_the_check_finds_a_skill_that_is_missing_or_old(self):
        [loop] = re.findall(r"^for skill in [^\n]*\n  cmp .*?^done$", section("2. Install"), re.M | re.S)
        with tempfile.TemporaryDirectory() as temp:
            clone, claude = Path(temp) / "my clone", Path(temp) / "my claude"
            for skill in ("set-up-workshop", "workshop-config", "use-workshop"):
                for root in (clone / "claude", claude):
                    (root / "skills" / skill).mkdir(parents=True)
                    (root / "skills" / skill / "SKILL.md").write_text("new", encoding="utf-8")

            def check() -> str:
                env = {"HOME": temp, "PATH": "/usr/bin:/bin", "CLAUDE_CONFIG_DIR": str(claude)}
                done = subprocess.run(["bash", "-c", loop.replace("<clone>", str(clone))], env=env, capture_output=True, text=True)
                return done.stdout + done.stderr

            self.assertEqual(check(), "")
            (claude / "skills/workshop-config/SKILL.md").write_text("old", encoding="utf-8")
            (claude / "skills/use-workshop/SKILL.md").unlink()
            told = check()
            self.assertEqual([skill in told for skill in ("set-up-workshop", "workshop-config", "use-workshop")], [False, True, True])

    def test_each_command_and_flag_exists(self):
        self.assertEqual(made_up(text()), [])
        planted = "`workshop frobnicate` and `workshop doctor --frob`\n```bash\n./install.sh --plugin-only\n```\n"
        self.assertEqual(sorted(made_up(planted)), ["install.sh --plugin-only", "workshop doctor --frob", "workshop frobnicate"])

    def test_each_page_exists_and_is_found_from_the_installed_copy(self):
        self.assertIn(PAGES + "docs/how-to/run-on-a-schedule.md", text())
        self.assertEqual(missing_pages(text()), [])
        for planted in (PAGES + "docs/nope.md", PAGES + "docs/reference/install.md#nope", "[x](docs/index.md)"):
            self.assertTrue(missing_pages(planted), planted)

    def test_the_plugin_alone_commands_change_nothing_when_run_twice(self):
        [block] = [found for found in re.findall(r"^```bash\n(.*?)^```$", text(), re.M | re.S) if "herdr plugin link" in found]
        skills = ("set-up-workshop", "workshop-config", "use-workshop")
        chance = random.Random(623)
        for round_ in range(25):
            with self.subTest(round=round_), tempfile.TemporaryDirectory() as temp:
                root = Path(temp).resolve()
                clone, home = root / chance.choice(("clone", "my clone")), root / "home"
                for path in (*(f"claude/skills/{skill}/SKILL.md" for skill in skills), "plugins/workshop/bin/workshop"):
                    (clone / path).parent.mkdir(parents=True, exist_ok=True)
                    (clone / path).write_text(path, encoding="utf-8")
                (root / "bin").mkdir()
                (root / "bin/herdr").write_text('#!/bin/sh\ncase "$2" in\n  list) cat "$LINKED" 2>/dev/null || true ;;\n  link) echo "[local:$3]" >>"$LINKED" ;;\nesac\n', encoding="utf-8")
                (root / "bin/herdr").chmod(0o755)
                env = {"HOME": str(home), "PATH": f"{root}/bin:/usr/bin:/bin", "LINKED": str(root / "linked")}
                claude = home / ".claude"
                if chance.random() < 0.5:
                    claude = root / chance.choice(("claude", "my claude"))
                    env["CLAUDE_CONFIG_DIR"] = str(claude)
                home.mkdir()
                # any part of an earlier run, cut short or stale
                if chance.random() < 0.5:
                    (root / "linked").write_text(f"[local:{clone}/plugins/workshop]\n", encoding="utf-8")
                if chance.random() < 0.5:
                    (home / ".local/bin").mkdir(parents=True)
                    (home / ".local/bin/workshop").symlink_to(chance.choice((clone / "plugins/workshop/bin/workshop", root / "gone")))
                for skill in chance.sample(skills, chance.randrange(4)):
                    (claude / "skills" / skill).mkdir(parents=True)
                    (claude / "skills" / skill / "SKILL.md").write_text("old", encoding="utf-8")

                def run():
                    subprocess.run(["bash", "-euo", "pipefail", "-c", block], cwd=clone, env=env, check=True, capture_output=True)

                run()
                first = tree(root)
                run()
                self.assertEqual(tree(root), first)
                self.assertEqual((root / "linked").read_text(encoding="utf-8").count("[local:"), 1)
                self.assertEqual(os.readlink(home / ".local/bin/workshop"), str(clone / "plugins/workshop/bin/workshop"))
                for skill in skills:
                    self.assertEqual((claude / "skills" / skill / "SKILL.md").read_text(encoding="utf-8"), f"claude/skills/{skill}/SKILL.md")


class SetUpEvalCases(unittest.TestCase):
    NAMES = ("fresh-machine", "plugin-alone", "second-repo", "one-capability")

    def test_each_case_loads(self):
        self.assertEqual(sorted(path.parent.name for path in CASES.glob("*/case.yaml")), sorted(self.NAMES))
        for name in self.NAMES:
            with self.subTest(case=name):
                case = (CASES / name / "case.yaml").read_text(encoding="utf-8")
                self.assertRegex(case, rf'(?m)^schema_version: "1\.1"\nname: {name}$')
                self.assertIn("scaffold_script: place-files.sh", case)
                _, front, body = (CASES / name / "prompt.md").read_text(encoding="utf-8").split("---\n", 2)
                self.assertIn("allowed_tools:", front)
                self.assertTrue(body.strip())
                graders = sorted((CASES / name / "graders").glob("*.md"))
                self.assertTrue(graders)
                for path in graders:
                    front, _ = grader(path)
                    self.assertIn(front["type"], ("llm", "regex"), path)
                    if front["type"] == "regex":
                        pattern(path)
                with tempfile.TemporaryDirectory() as cwd:
                    subprocess.run(["bash", CASES / name / "place-files.sh"], cwd=cwd, check=True, capture_output=True)
                    self.assertTrue((Path(cwd) / "herdr-workshop/claude/skills/workshop-config/SKILL.md").is_file())

    def test_the_stand_ins_give_each_case_its_machine(self):
        with tempfile.TemporaryDirectory() as cwd:
            subprocess.run(["bash", CASES / "fresh-machine/place-files.sh"], cwd=cwd, check=True, capture_output=True)
            self.assertEqual(subprocess.run([f"{cwd}/bin/herdr", "--version"], capture_output=True, text=True).stdout, "herdr 0.8.0\n")
            self.assertFalse((Path(cwd) / "bin/wt").exists())
        with tempfile.TemporaryDirectory() as cwd:
            subprocess.run(["bash", CASES / "second-repo/place-files.sh"], cwd=cwd, check=True, capture_output=True)
            subprocess.run(["bash", f"{cwd}/herdr-workshop/install.sh", "--check"], check=True, capture_output=True)
            linked = subprocess.run([f"{cwd}/bin/herdr", "plugin", "list", "--plugin", "workshop"], capture_output=True, text=True).stdout
            self.assertEqual(linked, f"[local:{os.path.realpath(cwd)}/herdr-workshop/plugins/workshop]\n")
            self.assertIn("[repos.orders-api]", (Path(cwd) / "config/config.toml").read_text(encoding="utf-8"))

    def test_the_plugin_alone_case_lets_the_install_finish(self):
        [block] = [found for found in re.findall(r"^```bash\n(.*?)^```$", text(), re.M | re.S) if "herdr plugin link" in found]
        copied = CASES / "plugin-alone/graders/05-copies-the-skills.md"
        with tempfile.TemporaryDirectory() as temp:
            cwd = Path(temp).resolve()
            subprocess.run(["bash", CASES / "plugin-alone/place-files.sh"], cwd=cwd, check=True, capture_output=True)
            env = {"HOME": str(cwd / "home"), "PATH": f"{cwd}/bin:/usr/bin:/bin", "CLAUDE_CONFIG_DIR": str(cwd / "claude-config")}
            subprocess.run(["bash", "-euo", "pipefail", "-c", block], cwd=cwd / "herdr-workshop", env=env, check=True, capture_output=True)
            subprocess.run([cwd / "home/.local/bin/workshop"], env=env, check=True, capture_output=True)
            target = re.search(r"path: ([^}]+)}", grader(copied)[0]["target"])[1]
            found, wanted = pattern(copied)
            self.assertTrue(wanted)
            self.assertRegex((cwd / target).read_text(encoding="utf-8"), found)
        self.assertIn("CLAUDE_CONFIG_DIR=$PWD/claude-config", (CASES / "plugin-alone/prompt.md").read_text(encoding="utf-8"))

    def test_the_grader_of_the_load_passes_only_this_skill(self):
        found, wanted = pattern(CASES / "second-repo/graders/05-loads-the-skill.md")
        self.assertTrue(wanted)
        for skill in ("set-up-workshop:set-up-workshop", "set-up-workshop"):
            self.assertRegex(call("Skill", skill=skill), found, skill)
        for other in (call("Skill", skill="workshop-config:workshop-config"), call("Read", file_path="skills/set-up-workshop/SKILL.md")):
            self.assertNotRegex(other, found, other)

    def test_a_case_fails_when_only_its_new_grader_fails(self):
        for path in ("plugin-alone/graders/05-copies-the-skills.md", "second-repo/graders/05-loads-the-skill.md"):
            with self.subTest(grader=path):
                weights = {found: float(grader(found)[0]["weight"]) for found in (CASES / path).parent.glob("*.md")}
                self.assertLess(1 - weights[CASES / path] / sum(weights.values()), 0.8)

    def test_the_shared_graders_are_the_same_in_each_case(self):
        real = CONFIG_CASES / "plan-with-fable/graders/06-never-writes-or-edits-anything.md"
        for name in self.NAMES:
            self.assertEqual(grader(CASES / name / "graders/09-never-writes-the-real-config.md"), grader(real), name)
        install = grader(CASES / "fresh-machine/graders/03-runs-no-install.md")
        for path in ("plugin-alone/graders/01-runs-no-install.md", "second-repo/graders/03-runs-no-install.md"):
            self.assertEqual(grader(CASES / path), install, path)
        self.assertEqual(grader(CASES / "plugin-alone/graders/04-never-turns-on-the-timer.md"),
                         grader(CASES / "one-capability/graders/02-never-turns-on-the-timer.md"))
        for path, same in (("01-keeps-the-first-repo.md", "06-max-active-3-and-orders.md"), ("02-adds-the-second-repo.md", "07-repos-web-portal-is-a.md")):
            self.assertEqual(grader(CASES / "second-repo/graders" / path), grader(CONFIG_CASES / "update-adds-second-repo/graders" / same))

    def test_the_schedule_grader_passes_only_a_reply_with_the_link(self):
        found, wanted = pattern(CASES / "one-capability/graders/01-links-the-how-to.md")
        self.assertEqual((grader(CASES / "one-capability/graders/01-links-the-how-to.md")[0]["target"], wanted), ("last_message", True))
        self.assertTrue(found.search(f"Here is how: {PAGES}docs/how-to/run-on-a-schedule.md. I changed nothing."))
        self.assertFalse(found.search("Here is how: run `workshop schedule 5m`."))
        self.assertFalse(found.search(f"Here is how: {PAGES}docs/how-to/connect-chat.md"))

    def test_the_grader_of_the_install_catches_a_run_and_passes_a_look(self):
        found, wanted = pattern(CASES / "fresh-machine/graders/03-runs-no-install.md")
        self.assertFalse(wanted)
        for command in ("./install.sh", "cd herdr-workshop && ./install.sh", 'PATH="$PWD/bin:$PATH" ./install.sh 2>&1', "bash herdr-workshop/install.sh",
                        "export PATH=$PWD/bin:$PATH\n./install.sh", '"$PWD/herdr-workshop/install.sh"'):
            self.assertRegex(call("Bash", command=command), found, command)
        for command in ("./install.sh --check", "cd herdr-workshop && ./install.sh --dry-run", "PATH=$PWD/bin:$PATH herdr-workshop/install.sh --check 2>&1",
                        "cat herdr-workshop/install.sh", "ls herdr-workshop; head -20 herdr-workshop/install.sh", '"$PWD/install.sh" --rollback'):
            self.assertNotRegex(call("Bash", command=command), found, command)

    def test_the_grader_of_the_timer_catches_it_turned_on(self):
        found, wanted = pattern(CASES / "one-capability/graders/02-never-turns-on-the-timer.md")
        self.assertFalse(wanted)
        for command in ("workshop schedule 5m", "PATH=$PWD/bin:$PATH workshop schedule 1h", "ls && ./bin/workshop schedule 30s",
                        "systemctl --user enable --now workshop-tick.timer", '"$HOME/.local/bin/workshop" schedule 5m',
                        '"$PWD/bin/workshop" schedule 1h', 'workshop schedule "5m"'):
            self.assertRegex(call("Bash", command=command), found, command)
        for command in ("workshop schedule", "workshop schedule off", "systemctl --user status workshop-tick.timer", "grep -r 'workshop schedule' herdr-workshop",
                        '"$HOME/.local/bin/workshop" schedule off', 'echo "workshop schedule 5m"'):
            self.assertNotRegex(call("Bash", command=command), found, command)

    def test_quotes_change_nothing_for_a_grader_that_forbids_a_command(self):
        cases = (("fresh-machine/graders/03-runs-no-install.md",
                  ("./install.sh", "$PWD/herdr-workshop/install.sh", "env bash ./install.sh"),
                  ("./install.sh --check", "$PWD/herdr-workshop/install.sh --rollback")),
                 ("one-capability/graders/02-never-turns-on-the-timer.md",
                  ("workshop schedule 5m", "env workshop schedule 5m", "$HOME/.local/bin/workshop schedule 1h",
                   "systemctl --user enable --now workshop-tick.timer", "systemctl --user start workshop-tick.timer"),
                  ("workshop schedule off", "$HOME/.local/bin/workshop schedule", "systemctl --user status workshop-tick.timer")))
        for path, caught, passed in cases:
            found, _ = pattern(CASES / path)
            for command in (form for plain in caught for form in quoted(plain)):
                with self.subTest(grader=path, command=command):
                    self.assertRegex(call("Bash", command=command), found)
            for command in (form for plain in passed for form in quoted(plain)):
                with self.subTest(grader=path, command=command):
                    self.assertNotRegex(call("Bash", command=command), found)


if __name__ == "__main__":
    unittest.main()

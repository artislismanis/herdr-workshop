import isolation  # noqa: F401
import contextlib
import io
import os
import random
import re
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from workshop import profiles
from workshop.__main__ import main
from workshop.doctor import Result

PLUGIN = Path(__file__).resolve().parents[1]
FILES = {file.name: file.read_text(encoding="utf-8") for file in sorted((PLUGIN / "examples").glob("*.toml"))}
PAGE = (PLUGIN.parents[1] / "docs/how-to/config-examples.md").read_text(encoding="utf-8")
REFERENCE = (PLUGIN / "config.example.toml").read_text(encoding="utf-8")
SETUPS = {"github.toml", "jira.toml", "markdown-sweeps.toml", "ui-evidence.toml", "azure-ci.toml", "several-sources.toml", "solo-stacks.toml", "tight-budget.toml"}
CELLS = ("repos", "*", "profiles")
LINK = "../../plugins/workshop/examples/"
BLOCK = re.compile(r"^```toml\n(.*?)^```$", re.MULTILINE | re.DOTALL)
FENCE = re.compile(r"(?:`{3,}|~{3,}).*toml.*", re.IGNORECASE)


def key_paths(table, at=()):
    """Each key and table below this one, with every repo's name as `*`."""
    for key, value in table.items():
        here = (*at, "*" if at == ("repos",) else key)
        yield here
        for inner in value if isinstance(value, list) else [value]:
            if isinstance(inner, dict):
                yield from key_paths(inner, here)


def example_lines(text):
    """Each line of config.example.toml that is TOML, commented or live, with the table it sits in and its keys. A comment counts only where the whole line is TOML."""
    at = None
    for line in text.splitlines():
        line = line.removeprefix("# ")
        if line.startswith("── "):
            at = {"General": (), "Per-repo extras": ("repos", "*")}.get(line.strip("─ "))
            continue
        try:
            table = tomllib.loads(line)
        except tomllib.TOMLDecodeError:
            continue
        keys = list(key_paths(table))
        if line.startswith("["):
            at = keys[-1]
            yield (), table, keys
        elif at is not None:
            yield at, table, keys


def known_keys(text):
    """The keys config.example.toml lists, commented or live."""
    return {(*at, *key) for at, _, keys in example_lines(text) for key in keys}


def key_faults(name, text, known):
    try:
        table = tomllib.loads(text)
    except tomllib.TOMLDecodeError as bad:
        return [f"{name} isn't valid TOML: {bad}"]
    if not table:
        return [f"{name} is empty"]
    # The doctor refuses a wrong key in a cell itself.
    return [f"{name}: {'.'.join(key)} isn't in config.example.toml" for key in key_paths(table) if key not in known and not (key[:3] == CELLS and len(key) > 3)]


def page_faults(page, files):
    """Where the page's TOML blocks and the files differ. A block belongs to the file the text above it links to."""
    faults, shown, end = [], set(), 0
    for block in BLOCK.finditer(page):
        names = re.findall(rf"\]\({re.escape(LINK)}([^)]+)\)", page[end : block.start()])
        end = block.end()
        if len(names) != 1 or names[0] not in files:
            faults.append(f"a block has no file: {names}")
            continue
        shown.add(names[0])
        if block[1] != files[names[0]]:
            faults.append(f"{names[0]} differs from its block")
    faults += [f"write this fence as ```toml: {fence}" for fence in FENCE.findall(BLOCK.sub("", page))]
    return faults + [f"{name} has no block" for name in files if name not in shown]


class Keys(unittest.TestCase):
    KNOWN = known_keys(REFERENCE)

    def test_there_is_one_file_for_each_setup(self):
        self.assertEqual(set(FILES), SETUPS)

    def test_every_key_is_in_the_example_config(self):
        self.assertEqual([fault for name, text in FILES.items() for fault in key_faults(name, text, self.KNOWN)], [])

    def test_a_misspelt_key_fails_with_its_file_and_name(self):
        for name, old, new, path in (
            ("solo-stacks.toml", "stack =", "stak =", "repos.*.stak"),
            ("azure-ci.toml", "ci_status =", "ci_state =", "repos.*.commands.ci_state"),
            ("jira.toml", "estimate =", "estimates =", "jira.estimates"),
            ("several-sources.toml", "prefix =", "prefixes =", "repos.*.sources.prefixes"),
            ("jira.toml", "review =", "reviewing =", "jira.moves.reviewing"),
        ):
            with self.subTest(new):
                self.assertIn(old, FILES[name])
                self.assertEqual(key_faults(name, FILES[name].replace(old, new), self.KNOWN), [f"{name}: {path} isn't in config.example.toml"])

    def test_a_key_under_the_wrong_table_fails(self):
        self.assertEqual(key_faults("x.toml", "[repos.a.commands]\nstack = true\n", self.KNOWN), ["x.toml: repos.*.commands.stack isn't in config.example.toml"])

    def test_a_broken_or_empty_file_fails_with_its_name(self):
        self.assertIn("x.toml isn't valid TOML", key_faults("x.toml", "[repos", self.KNOWN)[0])
        for text in ("", "# only a comment\n"):
            self.assertEqual(key_faults("x.toml", text, self.KNOWN), ["x.toml is empty"])

    def test_a_comment_that_isnt_a_setting_adds_no_key(self):
        text = "# before = 1\n# ── General ───\n# Set stack = true to stack.\n#   merge = \"admin\" merges alone\n# # nested = 1\n# real = 1   # with a note\n# ── Other ───\n# lost = 1\n"
        self.assertEqual(known_keys(text), {("real",)})


class Loads(unittest.TestCase):
    def doctor(self, text):
        """What `workshop doctor --no-launch` prints and returns for a config, with a real checkout at each path and GitHub, Jira and the tools faked."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        home = Path(folder.name)
        config = home / "config.toml"
        config.write_text(text, encoding="utf-8")
        for repo in tomllib.loads(text).get("repos", {}).values():
            path = home / repo["path"].removeprefix("~/")
            subprocess.run(["git", "init", "-q", str(path)], check=True)
            for args in (["config", "user.name", "t"], ["config", "user.email", "t@t"], ["commit", "-q", "--allow-empty", "-m", "one"], ["update-ref", "refs/remotes/origin/main", "HEAD"]):
                subprocess.run(["git", *args], cwd=path, check=True)
            for table in (repo, *repo.get("sources", [])):
                if "intents" in table:
                    (home / table["intents"].removeprefix("~/")).mkdir(parents=True)

        def passes(name, *_, **__):
            return Result(name, True)

        def jira(_, method, path, body=None):
            return {"displayName": "Sam"} if path == "myself" else {"issues": []}

        fakes = {"_tools": lambda: [], "_try": passes, "preflight": passes, "up_to_date": lambda **_: Result("workshop version", True), "trusted": lambda path: True, "unresolved": lambda hosts: [], "run_json": lambda *_, **__: []}
        out = io.StringIO()
        with (
            mock.patch.dict(os.environ, {"HOME": str(home), "WORKSHOP_CONFIG": str(config), "XDG_STATE_HOME": str(home / "state"), "JIRA_TOKEN": "for-tests"}),
            mock.patch.multiple("workshop.doctor", **fakes),
            mock.patch("workshop.etags.read", return_value=[]),
            mock.patch("workshop.sources.JiraSource._call", jira),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(out),
        ):
            code = main(["doctor", "--no-launch"])
        return code, out.getvalue()

    def test_every_example_passes_the_startup_checks_and_the_doctor(self):
        for name, text in FILES.items():
            with self.subTest(name):
                code, said = self.doctor(text)
                self.assertEqual(code, 0, said)
                self.assertIn("checkout", said)

    def test_a_setting_startup_or_the_doctor_refuses_fails(self):
        for name, old, new, said in (
            ("tight-budget.toml", "work_hours = [8, 18]", "work_hours = [18, 8]", "work_hours"),
            ("tight-budget.toml", "rounds = 2", "round = 2", "a cell takes only"),
            ("several-sources.toml", 'sweep_into = "md"', 'sweep_into = "jira"', "sweep_into"),
        ):
            with self.subTest(new):
                self.assertIn(old, FILES[name])
                code, printed = self.doctor(FILES[name].replace(old, new))
                self.assertEqual(code, 1, printed)
                self.assertIn(said, printed)

    def test_the_jira_example_holds_only_placeholders(self):
        example, reference = tomllib.loads(FILES["jira.toml"])["jira"], tomllib.loads(REFERENCE)["jira"]
        for key in ("base_url", "email", "token"):
            self.assertEqual(example[key], reference[key])


class Cells(unittest.TestCase):
    def cell(self, name):
        """The example's config, its one replaced cell and workshop's own, each cell with the ids of its steps."""
        config = tomllib.loads(FILES[name])
        (repo,) = config["repos"].values()
        ((cell, mine),) = repo["profiles"].items()
        own = profiles.shipped()[cell]
        return config, repo, *((settings, [step["id"] for step in profiles.build(cell, settings)["steps"]]) for settings in (mine, own))

    def test_the_evidence_example_only_adds_evidence_after_proof(self):
        _, _, (_, steps), (_, own) = self.cell("ui-evidence.toml")
        after = own.index("proof") + 1
        self.assertEqual(steps, [*own[:after], "evidence", *own[after:]])

    def test_the_budget_example_only_lowers_the_budget(self):
        config, repo, (mine, steps), (own, own_steps) = self.cell("tight-budget.toml")
        self.assertEqual((steps, mine["rounds"]), (own_steps, own["rounds"]))
        self.assertLess(mine["max_usd"], own["max_usd"])
        self.assertNotIn("max_usd", config)
        self.assertNotIn("max_usd", repo)


class Page(unittest.TestCase):
    def test_each_block_is_its_file(self):
        self.assertEqual(page_faults(PAGE, FILES), [])

    def test_each_example_has_its_own_section(self):
        sections = [section for section in re.split(r"^## ", PAGE, flags=re.MULTILINE) if FENCE.search(section)]
        self.assertEqual([len(BLOCK.findall(section)) for section in sections], [1] * len(FILES))

    def test_any_page_passes_only_while_every_block_is_its_file(self):
        rng = random.Random(667)

        def page(files):
            return "\n".join(f"## {name}\n\nUse it.\n\n[`{name}`]({LINK}{name})\n\n```toml\n{text}```\n" for name, text in files)

        for _ in range(300):
            files = {f"e{n}.toml": "".join(f"{rng.choice('abc')}{line} = {rng.randrange(99)}\n" for line in range(rng.randint(1, 5))) for n in range(rng.randint(1, 5))}
            pairs = rng.sample(list(files.items()), len(files))
            self.assertEqual(page_faults(page(pairs), files), [])
            at = rng.randrange(len(pairs))
            name, text = pairs[at]
            cut = rng.randrange(len(text) - 1)  # the last newline ends the block, so it stays
            changed = [*pairs[:at], (name, text[:cut] + "#" + text[cut:]), *pairs[at + 1 :]]
            self.assertEqual(page_faults(page(changed), files), [f"{name} differs from its block"])
            self.assertEqual(page_faults(page(pairs[:at] + pairs[at + 1 :]), files), [f"{name} has no block"])
            self.assertEqual(page_faults(page([*pairs, ("gone.toml", text)]), files), ["a block has no file: ['gone.toml']"])
            fence = rng.choice(["~~~toml", "~~~~ toml", "```TOML", "```toml ", "``` toml", "````toml", "```toml title=x", "```{.toml}"])
            sections = [page([pair]) for pair in pairs]
            sections.insert(at, f"{rng.choice(['', '  ', '> ', '- '])}{fence}\n{text}{fence[:3]}\n")
            self.assertEqual(page_faults("\n".join(sections), files), [f"write this fence as ```toml: {fence}"])


if __name__ == "__main__":
    unittest.main()

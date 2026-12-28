"""`workshop pairs`, which checks both sides of a hand-copied value: features/pairs.md. Real git, with an origin."""

import isolation  # noqa: F401
import fcntl
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import tomllib
import unittest
from contextlib import chdir
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_engine_steps  # noqa: E402
from test_engine_dropping import git  # noqa: E402
from test_features import run as workshop  # noqa: E402
from workshop.engine_proof import PAIRS_CHANGED  # noqa: E402
from workshop.features import pairs  # noqa: E402
from workshop.pipeline import REPO_PAIRS, expand, prompt_text, validate  # noqa: E402
from workshop.review import section  # noqa: E402
from workshop.shell import ToolError, run as shell  # noqa: E402
from workshop.store import Run, Store  # noqa: E402
from workshop.tools import refuses_words  # noqa: E402

API, CLIENT = '@app.get("/users")\n', 'fetch("/users")\n'
SIDES = [{"file": "api.py", "pattern": r'@app\.get\("([^"]+)"\)'}, {"file": "client.ts", "pattern": r'fetch\("([^"]+)"\)'}]


def table(name="users route", sides=SIDES):
    """A pair in TOML. JSON strings, numbers and lists read the same there."""
    inline = ", ".join("{ " + ", ".join(f"{key} = {json.dumps(value)}" for key, value in side.items()) + " }" for side in sides)
    return "[[pair]]\n" + (f"name = {json.dumps(name)}\n" if name is not None else "") + f"sides = [{inline}]\n"


def old_side(root, fork, side):
    """`_side`, `_faults` and the command from before a deleted file could pass, on the helpers that stayed the same."""
    file = side["file"]
    place, text = pairs._read(root, file)
    if str(place) not in shell("git", "--literal-pathspecs", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", str(place), cwd=root).split("\0"):
        raise ToolError(f"`{file}` isn't a file git would commit here, so there is no older copy to compare")
    try:
        pattern = re.compile(side["pattern"], re.MULTILINE)
    except (re.error, ValueError, OverflowError, RecursionError) as bad:
        raise ToolError(f"the pattern for `{file}` isn't a valid regular expression: {bad}") from bad

    def values(text):
        return {value for match in pattern.finditer(text) if (value := match[1 if pattern.groups else 0])}

    if not (now := values(text)):
        raise ToolError(f"the pattern for `{file}` finds no value in it")
    return values(pairs._read_at(root, fork, file) or ""), now


def old_faults(root, fork, pair):
    sides = pair.get("sides") if isinstance(pair, dict) else None
    if not isinstance(sides, list) or len(sides) != 2 or not all(isinstance(side, dict) for side in sides) or not all(isinstance(word, str) and word.strip() for word in (pair.get("name"), *(side.get(key) for side in sides for key in ("file", "pattern")))):
        return [pairs.SHAPE]
    found, faults = [], []
    for side in sides:
        try:
            found.append((side["file"], *old_side(root, fork, side)))
        except ToolError as why:
            faults.append(str(why))
    if faults:
        return faults
    (_, was, now), (_, other_was, other_now) = found
    if not was or not other_was or now == other_now or (was == now) == (other_was == other_now):
        return []
    (moved, old, new), (left, _, stale) = found if was != now else reversed(found)
    return [f"`{moved}` went from {pairs._said(old)} to {pairs._said(new)}, but `{left}` still has {pairs._said(stale)}. Change both, or neither"]


def old_command(engine, cfg, argv, locked):
    root = Path(shell("git", "rev-parse", "--show-toplevel", cwd=Path.cwd()).strip()).resolve()
    own = pairs._own_map(root)
    shared = pairs._pairs(REPO_PAIRS, pairs._read(root, REPO_PAIRS)[1] if os.path.lexists(root / REPO_PAIRS) else "")
    mine = pairs._pairs(str(own), pairs._own_text(own))
    replaced = {pairs._name(pair) for pair in mine} - {None}
    found = [(REPO_PAIRS, number, pair) for number, pair in enumerate(shared, 1) if pairs._name(pair) not in replaced]
    found += [(str(own), number, pair) for number, pair in enumerate(mine, 1)]
    if not found:
        print(f"This repo has no map of pairs in `{REPO_PAIRS}` or `{own}`, so there is nothing to check.")
        return 0
    fork, broken = pairs._fork(engine, root, argv[2] if argv[1:] else ""), []
    for source, number, pair in found:
        name, faults = pairs._name(pair), old_faults(root, fork, pair)
        broken += [source] if faults else []
        for fault in faults:
            print(f"`{source}`: Pair {number}{f' {name!r}' if name is not None else ''}: {fault}.")
    maps = " or ".join(f"`{source}`" for source in dict.fromkeys(broken))
    print(f"{len(found)} checked against {fork[:12]}, {len(broken)} failed." + (f" Where a pair is out of date, fix or delete it in {maps}." if broken else ""))
    return 1 if broken else 0


class Repo(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp()).resolve()
        (self.root / "config.toml").write_text("[repos]\n", encoding="utf-8")
        names = {f"GIT_{who}_{what}": "t@x" for who in ("AUTHOR", "COMMITTER") for what in ("NAME", "EMAIL")}
        patch = mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(self.root / "config.toml"), "XDG_STATE_HOME": str(self.root / "state"), "WORKSHOP_REPOS": str(self.root / "repos"), **names})
        patch.start()
        self.addCleanup(patch.stop)
        self.work = self.root / "work"
        git(self.root, "init", "-q", "--bare", "-b", "main", "origin.git")
        git(self.root, "clone", "-q", "-c", "maintenance.autoDetach=false", "origin.git", "work")
        self.write({"api.py": API, "client.ts": CLIENT, ".workshop/pairs.toml": table()})
        self.commit()
        git(self.work, "push", "-q", "origin", "main")
        git(self.work, "remote", "set-head", "origin", "main")
        git(self.work, "checkout", "-q", "-b", "topic")

    def write(self, files):
        for name, text in files.items():
            (self.work / name).parent.mkdir(parents=True, exist_ok=True)
            (self.work / name).write_text(text, encoding="utf-8")

    def own(self, text, repo="work"):
        """Writes the map in the config folder, and returns its path."""
        file = self.root / "repos" / repo / "pairs.toml"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")
        return file

    def commit(self):
        git(self.work, "add", "-A")
        git(self.work, "commit", "-qm", "x", "--allow-empty")

    def pairs(self, *argv):
        with chdir(self.work):
            return workshop("pairs", *argv)

    def passes(self, *argv):
        code, out, err = self.pairs(*argv)
        self.assertEqual((code, err), (0, ""), out)
        return out

    def fails(self, *said, argv=()):
        code, out, err = self.pairs(*argv)
        self.assertEqual(code, 1, out)
        for words in said:
            self.assertIn(words, out + err)
        return out + err


class Changes(Repo):
    def test_a_change_to_one_side_fails_and_names_both_files(self):
        for name, text in {"api.py": API, "client.ts": CLIENT}.items():
            with self.subTest(name):
                self.write({"api.py": API, "client.ts": CLIENT, name: text.replace("users", "people")})
                uncommitted = self.fails("'users route'", "api.py", "client.ts", f"`{name}` went from '/users' to '/people'")
                self.commit()
                self.assertEqual(self.fails(), uncommitted)

    def test_a_change_to_both_or_to_neither_value_passes(self):
        self.write({"api.py": API.replace("users", "people"), "client.ts": CLIENT.replace("users", "people")})
        self.passes()
        self.write({"api.py": "import app\n" + API * 2, "client.ts": CLIENT})
        self.passes()

    def test_a_one_sided_change_that_makes_the_values_equal_passes(self):
        self.write({"api.py": API.replace("users", "people")})
        self.commit()
        git(self.work, "push", "-q", "origin", "topic:main")
        self.write({"client.ts": CLIENT.replace("users", "people")})
        self.passes()

    def test_a_side_with_no_value_at_the_base_passes(self):
        self.write({"new.ts": CLIENT.replace("users", "u"), ".workshop/pairs.toml": table(sides=[SIDES[0], {**SIDES[1], "file": "new.ts"}])})
        self.passes()
        self.write({"api.py": API.replace("users", "people")})
        self.passes()

    def test_every_pair_is_checked(self):
        self.write({"api.py": API.replace("users", "people"), ".workshop/pairs.toml": table("one") + table("two", [SIDES[0], {"file": "gone.ts", "pattern": "x"}]) + table("three")})
        self.fails("Pair 1 'one'", "Pair 2 'two'", "Pair 3 'three'", "3 failed")


class Base(Repo):
    def test_a_change_that_merged_on_the_base_since_is_not_blamed_on_the_branch(self):
        git(self.work, "checkout", "-q", "main")
        self.write({"api.py": API.replace("users", "people")})
        self.commit()
        git(self.work, "push", "-q", "origin", "main")
        git(self.work, "checkout", "-q", "topic")
        self.passes()

    def test_a_stacked_run_is_compared_with_the_layer_below_and_base_overrides_it(self):
        self.write({"api.py": API.replace("users", "people")})
        self.commit()
        git(self.work, "push", "-q", "origin", "topic:below")
        self.fails()
        Store(self.root / "state" / "workshop").save(Run(repo="r", key="1", repo_path=str(self.work), base="below", pipeline={"name": "delivery", "steps": []}, worktree=str(self.work)))
        self.passes()
        self.fails(argv=("--base", "origin/main"))

    def test_a_base_that_cannot_be_found_fails_and_names_the_flag(self):
        self.fails("--base <ref>", "`nowhere`", argv=("--base", "nowhere"))
        git(self.work, "remote", "set-head", "origin", "--delete")
        self.fails("--base <ref>")

    def test_a_wrong_argument_prints_the_usage(self):
        for argv in (("--base",), ("main",), ("--base", "main", "x")):
            self.fails("workshop pairs [--base <ref>]", argv=argv)


class Maps(Repo):
    def test_no_map_and_an_empty_map_pass_and_say_so(self):
        self.write({".workshop/pairs.toml": ""})
        self.assertIn("no map", self.passes())
        (self.work / ".workshop/pairs.toml").unlink()
        self.assertIn("no map", self.passes())

    def test_a_side_that_cannot_be_checked_is_named_with_why(self):
        (self.root / "secret").write_text(API, encoding="utf-8")
        (self.work / "out.py").symlink_to(self.root / "secret")
        (self.work / "loop.py").symlink_to("loop.py")
        self.write({".gitignore": "ignored.py\n", "ignored.py": API, "blank.py": '@app.get("")\n'})
        for file, why in {
            "gone.py": "`gone.py` is missing or isn't a file",
            "loop.py": "`loop.py` is missing or isn't a file",
            "client.ts": "the pattern for `client.ts` finds no value",
            str(self.work / "api.py"): "must be a path from the root of the repo",
            "../secret": "must be a path from the root of the repo",
            "out.py": "`out.py` is a link that leads out of the repo",
            "nul\0.py": "can't be read",
            "ignored.py": "`ignored.py` isn't a file git would commit",
        }.items():
            with self.subTest(file):
                self.write({".workshop/pairs.toml": table(sides=[{**SIDES[0], "file": file}, SIDES[1]])})
                self.assertNotIn("/users", self.fails("Pair 1 'users route'", why))

    def test_a_link_inside_the_repo_is_followed_at_both_ends(self):
        (self.work / "link.py").symlink_to("api.py")
        self.write({".workshop/pairs.toml": table(sides=[{**SIDES[0], "file": "link.py"}, SIDES[1]])})
        self.commit()
        git(self.work, "push", "-q", "origin", "topic:main")
        self.passes()
        self.write({"api.py": API.replace("users", "people")})
        self.fails("`link.py` went from")

    def test_a_side_git_cannot_follow_at_the_base_fails_until_the_map_has_the_real_path(self):
        self.write({"was/a": "x"})
        (self.work / "slash.py").symlink_to("api.py/")
        (self.work / "gap.py").symlink_to("gap/../api.py")
        self.commit()
        git(self.work, "push", "-q", "origin", "topic:main")
        git(self.work, "rm", "-rq", "was")
        (self.work / "gap").mkdir()
        self.write({"was": API, "api.py": API.replace("users", "people")})
        for file in ("slash.py", "gap.py", "was"):
            with self.subTest(file):
                self.write({".workshop/pairs.toml": table(sides=[{**SIDES[0], "file": file}, SIDES[1]])})
                self.fails(f"Pair 1 'users route': `{file}` isn't a plain file at", "put the real path in the map")
        self.write({".workshop/pairs.toml": table()})
        self.fails("`api.py` went from")

    def test_a_bad_map_is_named_with_no_traceback(self):
        for text, said in {
            "[[pair]\n": "isn't valid TOML",
            "x = " + "[" * 5000: "isn't valid TOML",
            '[[pairs]]\nname = "x"\n': "It has: pairs",
            '[pair]\nname = "x"\n': "holds only `[[pair]]` tables",
            "pair = [1]\n": "Pair 1: it needs",
            table(None): "Pair 1: it needs",
            table("n", SIDES[:1]): "Pair 1 'n': it needs",
            table("n", [*SIDES, SIDES[0]]): "Pair 1 'n': it needs",
            table("n", [SIDES[0], {"file": 3, "pattern": "x"}]): "Pair 1 'n': it needs",
            table("n", [SIDES[0], {"file": "client.ts", "pattern": "("}]): "Pair 1 'n': the pattern for `client.ts` isn't a valid",
            table("n", [SIDES[0], {"file": "client.ts", "pattern": "a{99999999999999999999}"}]): "Pair 1 'n': the pattern for `client.ts` isn't a valid",
        }.items():
            with self.subTest(text[:60]):
                self.write({".workshop/pairs.toml": text})
                self.fails(said)


class OwnMap(Repo):
    def setUp(self):
        super().setUp()
        (self.work / REPO_PAIRS).unlink()

    def test_a_map_in_the_config_folder_alone_is_checked_and_named(self):
        own = self.own(table())
        self.assertIn("1 checked", self.passes())
        self.write({"api.py": API.replace("users", "people")})
        said = self.fails(f"`{own}`: Pair 1 'users route': `api.py` went from", f"fix or delete it in `{own}`.")
        self.assertNotIn(REPO_PAIRS, said)

    def test_a_worktree_reads_the_map_filed_under_the_main_checkout(self):
        own = self.own(table())
        self.own("[[pair]\n", "elsewhere")
        git(self.work, "worktree", "add", "-q", "-b", "other", "../elsewhere", "origin/main")
        self.work = self.root / "elsewhere"
        (self.work / REPO_PAIRS).unlink()
        self.passes()
        self.write({"api.py": API.replace("users", "people")})
        self.fails(f"`{own}`: Pair 1")

    def test_a_checkout_with_its_git_folder_elsewhere_goes_by_its_own_name(self):
        git(self.root, "clone", "-q", "--separate-git-dir", "apart", "origin.git", "split")
        self.work = self.root / "split"
        own = self.own("[[pair]\n", "split")
        self.fails(f"`{own}` isn't valid TOML")

    def test_a_worktree_of_a_bare_repo_goes_by_the_name_of_the_git_folder(self):
        git(self.root / "origin.git", "worktree", "add", "-q", "../tree", "main")
        self.work = self.root / "tree"
        own = self.own("[[pair]\n", "origin.git")
        self.fails(f"`{own}` isn't valid TOML")

    def test_pairs_from_both_maps_are_checked_and_each_names_its_own(self):
        own = self.own(table("mine"))
        self.write({REPO_PAIRS: table("shared"), "api.py": API.replace("users", "people")})
        self.fails(f"`{REPO_PAIRS}`: Pair 1 'shared'", f"`{own}`: Pair 1 'mine'", "2 checked", "2 failed", f"in `{REPO_PAIRS}` or `{own}`.")

    def test_a_pair_with_the_same_name_comes_from_the_config_folder_alone(self):
        self.own(table())
        self.write({REPO_PAIRS: table(sides=SIDES[:1]) + table("other") + table()})
        self.assertIn("2 checked", self.passes())
        self.write({"api.py": API.replace("users", "people")})
        self.assertNotIn(f"`{REPO_PAIRS}`: Pair 1", self.fails(f"`{REPO_PAIRS}`: Pair 2 'other'", "2 failed"))

    def test_a_name_that_is_no_string_is_reported_from_either_map(self):
        for name in ("['x']", "{ a = 1 }", "1"):
            with self.subTest(name):
                bad = f"[[pair]]\nname = {name}\n"
                own = self.own(bad)
                self.write({REPO_PAIRS: bad})
                self.fails(f"`{REPO_PAIRS}`: Pair 1: it needs", f"`{own}`: Pair 1: it needs", "2 failed")

    def test_a_bad_map_in_either_place_fails_and_gives_its_path(self):
        for text, said in {"[[pair]\n": "isn't valid TOML", "x = 1\n": "holds only `[[pair]]` tables"}.items():
            with self.subTest(text):
                own = self.own(text)
                self.write({REPO_PAIRS: table()})
                self.fails(f"`{own}` {said}")
                self.own(table())
                self.write({REPO_PAIRS: text})
                self.fails(f"`{REPO_PAIRS}` {said}")

    def test_a_map_in_the_config_folder_can_be_a_link_but_not_to_nothing(self):
        own = self.own(table())
        own.rename(self.root / "dotfile.toml")
        own.symlink_to(self.root / "dotfile.toml")
        self.assertIn("1 checked", self.passes())
        (self.root / "dotfile.toml").unlink()
        self.fails(f"`{own}` can't be read")
        own.unlink()
        own.parent.rmdir()
        own.parent.symlink_to(self.root / "gone")
        self.fails(f"`{own}` can't be read")

    def test_a_folder_in_place_of_the_map_fails(self):
        own = self.own("")
        own.unlink()
        own.mkdir()
        self.fails(f"`{own}` can't be read")

    def test_no_map_in_either_place_passes_and_gives_both_paths(self):
        said = self.passes()
        self.assertIn(f"no map of pairs in `{REPO_PAIRS}` or `{self.root / 'repos/work/pairs.toml'}`", said)


class Deleted(Repo):
    def setUp(self):
        super().setUp()
        self.page_file = self.root / "state" / "workshop" / "page.json"

    def publish(self, files=None, gone=()):
        """Puts a state of the repo on the base, and starts the branch again from it."""
        self.write(files or {})
        for name in gone:
            (self.work / name).unlink()
        self.commit()
        git(self.work, "push", "-q", "origin", "topic:main")

    def lines(self):
        return [line["text"] for line in json.loads(self.page_file.read_text(encoding="utf-8"))["lines"]] if self.page_file.exists() else []

    def mine(self, *tables):
        """Moves the map to the config folder, and returns its path."""
        (self.work / REPO_PAIRS).unlink()
        self.publish()
        return self.own("".join(tables or [table()]))

    def step(self, own, name="users route"):
        return f"Take the pair {name!r} out of `{own}`, once the branch that deletes its file has merged."

    def test_a_pair_passes_where_the_branch_deletes_one_file_with_a_commit_or_not(self):
        for file in ("api.py", "client.ts"):
            with self.subTest(file):
                (self.work / file).unlink()
                said = f"`{REPO_PAIRS}`: Pair 1 'users route': passes, as this branch deletes `{file}`."
                uncommitted = self.passes()
                self.assertIn(said, uncommitted)
                git(self.work, "add", "-A")
                self.assertEqual(self.passes(), uncommitted)
                self.commit()
                self.assertEqual(self.passes(), uncommitted)
                git(self.work, "reset", "-q", "--hard", "origin/main")

    def test_a_pair_passes_where_the_branch_deletes_both_files(self):
        git(self.work, "rm", "-q", "api.py", "client.ts")
        self.assertIn("passes, as this branch deletes `api.py` and `client.ts`.", self.passes())

    def test_a_side_left_with_no_value_passes_once_the_other_file_is_deleted(self):
        (self.work / "client.ts").unlink()
        self.write({"api.py": "import app\n"})
        self.assertIn("passes, as this branch deletes `client.ts`.", self.passes())
        self.commit()
        self.passes()

    def test_each_other_fault_on_the_side_left_still_fails(self):
        (self.root / "secret").write_text(API, encoding="utf-8")
        (self.work / "out.py").symlink_to(self.root / "secret")
        self.publish({".gitignore": "ignored.py\n", "was/a": "x"})
        self.write({"ignored.py": API})
        git(self.work, "rm", "-rq", "client.ts", "was")
        self.write({"was": API})
        for file, pattern, why in (
            ("out.py", None, "`out.py` is a link that leads out of the repo"),
            ("../secret", None, "must be a path from the root of the repo"),
            ("ignored.py", None, "`ignored.py` isn't a file git would commit"),
            ("api.py", "(", "isn't a valid regular expression"),
            ("was", None, "`was` isn't a plain file at"),
        ):
            with self.subTest(file):
                self.write({REPO_PAIRS: table(sides=[{"file": file, "pattern": pattern or SIDES[0]["pattern"]}, SIDES[1]])})
                self.assertNotIn("passes", self.fails(why))

    def test_a_file_missing_at_the_start_of_the_branch_still_fails(self):
        self.publish(gone=("client.ts",))
        self.fails("`client.ts` is missing or isn't a file")
        (self.work / "api.py").unlink()
        self.assertNotIn("passes", self.fails("`client.ts` is missing or isn't a file"))
        self.write({"client.ts": CLIENT})
        self.assertNotIn("passes", self.fails("`client.ts` is missing at", "broken before this branch deleted its other file"))

    def test_a_renamed_file_fails_with_both_paths_before_and_after_git_has_the_new_one(self):
        (self.work / "api.py").rename(self.work / "routes.py")
        said = "`api.py` was renamed to `routes.py`. Put the new path in the map."
        uncommitted = self.fails(said)
        self.assertEqual(git(self.work, "status", "--porcelain").split(), ["D", "api.py", "??", "routes.py"])
        self.commit()
        self.assertEqual(self.fails(said), uncommitted)
        self.assertNotIn("passes", uncommitted)

    def test_a_rename_wins_over_a_deletion_on_the_other_side(self):
        own = self.mine()
        (self.work / "api.py").rename(self.work / "routes.py")
        (self.work / "client.ts").unlink()
        self.assertNotIn("passes", self.fails("`api.py` was renamed to `routes.py`"))
        self.assertEqual(self.lines(), [])
        self.assertTrue(own.exists())

    def test_your_git_settings_do_not_hide_a_rename(self):
        body = {n: API + "".join(f"file {n} line {line}\n" for line in range(20)) for n in range(6)}
        self.publish({**{f"old{n}.py": text for n, text in body.items()}, REPO_PAIRS: table(sides=[{**SIDES[0], "file": "old0.py"}, SIDES[1]])})
        git(self.work, "config", "diff.renames", "false")
        git(self.work, "config", "diff.renameLimit", "1")
        for n, text in body.items():
            (self.work / f"old{n}.py").unlink()
            self.write({f"new{n}.py": text + "one more line\n"})
        self.fails("`old0.py` was renamed to `new0.py`")

    def test_a_path_with_a_space_and_another_alphabet_is_printed_as_it_is(self):
        old, new = "vecais ceļš/api ā.py", "jaunais ceļš/api ā.py"
        self.publish({old: API, REPO_PAIRS: table(sides=[{**SIDES[0], "file": f"./{old}"}, SIDES[1]])})
        (self.work / "jaunais ceļš").mkdir()
        (self.work / old).rename(self.work / new)
        self.fails(f"`{old}` was renamed to `{new}`")
        (self.work / new).unlink()
        self.assertIn(f"passes, as this branch deletes `{old}`.", self.passes())

    def test_a_pair_in_your_map_puts_one_step_on_your_page(self):
        own = self.mine()
        before = own.read_bytes()
        (self.work / "api.py").unlink()
        self.assertIn(f"Your page lists this step under `Needs you`: {self.step(own)}", self.passes())
        with chdir(self.work):
            self.assertEqual(workshop("page")[0], 0)
        needs = "\n".join(section((self.page_file.parent / "page.md").read_text(encoding="utf-8"), "needs you"))
        self.assertEqual(needs.count(self.step(own)), 1, needs)
        self.assertEqual(own.read_bytes(), before)

    def test_a_pair_in_the_map_of_the_repo_is_named_to_the_builder_alone(self):
        before = (self.work / REPO_PAIRS).read_bytes()
        (self.work / "api.py").unlink()
        self.assertIn(f"Take the pair out of `{REPO_PAIRS}` in this branch.", self.passes())
        self.assertEqual(self.lines(), [])
        self.assertEqual((self.work / REPO_PAIRS).read_bytes(), before)

    def test_a_second_run_and_a_second_branch_add_no_second_line(self):
        own = self.mine()
        (self.work / "api.py").unlink()
        first = self.passes()
        self.assertEqual(self.passes(), first)
        git(self.work, "checkout", "-qf", "-b", "other", "origin/main")
        (self.work / "api.py").unlink()
        self.passes()
        self.assertEqual(self.lines(), [self.step(own)])

    def test_runs_at_once_leave_one_line_and_lose_no_other(self):
        own = self.mine()
        with chdir(self.work):
            self.assertEqual(workshop("page", "add", "next", "Water the plants")[0], 0)
        (self.work / "api.py").unlink()
        command = str(Path(__file__).resolve().parents[1] / "bin" / "workshop")
        with (self.page_file.parent / "page.lock").open("w") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            runs = [subprocess.Popen([command, *argv], cwd=self.work, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for argv in (["pairs"], ["pairs"], ["page", "add", "next", "Feed the cat"])]
            with self.assertRaises(subprocess.TimeoutExpired, msg="a run ended while the test held the lock"):
                runs[0].communicate(timeout=5)
        for run in runs:
            out, err = run.communicate(timeout=60)
            self.assertEqual((run.returncode, err), (0, ""), out)
        self.assertEqual(sorted(self.lines()), sorted(["Water the plants", "Feed the cat", self.step(own)]))

    def test_a_page_that_cannot_be_saved_still_passes_and_says_why(self):
        own = self.mine()
        (self.work / "api.py").unlink()
        self.page_file.parent.mkdir(parents=True, exist_ok=True)
        self.page_file.write_text("{", encoding="utf-8")
        self.assertIn(f"Your step: {self.step(own)} Your page lacks it, as it can't be saved: The added lines in {self.page_file} can't be read", self.passes())
        self.assertEqual(self.page_file.read_text(encoding="utf-8"), "{")
        self.page_file.unlink()
        (self.page_file.parent / "page.lock").unlink(missing_ok=True)
        (self.page_file.parent / "page.lock").mkdir()
        said = self.passes()
        self.assertIn(f"Your step: {self.step(own)} Your page lacks it, as it can't be saved: ", said)
        self.assertIn("page.lock", said)

    def test_another_pair_that_fails_does_not_keep_the_step_off_the_page(self):
        own = self.mine(table("other", [SIDES[0], {"file": "gone.ts", "pattern": "x"}]), table())
        (self.work / "client.ts").unlink()
        self.fails("Pair 1 'other'", "`gone.ts` is missing", "2 checked", "1 failed")
        self.assertEqual(self.lines(), [self.step(own)])


class Always(Repo):
    FILES = tuple(f"f{n}" for n in range(4))
    BROKEN =({"file": "gone"}, {"file": "/etc/hostname"}, {"file": "../config.toml"}, {"file": "out"}, {"file": "ignored"}, {"pattern": "("}, {"pattern": "nothing"}, {"pattern": ""}, {"file": None}, {"pattern": 1})

    def generated(self, seed):
        """A map with files at the base and edits on them, and the pairs that can't be checked."""
        pick = random.Random(seed)
        git(self.work, "checkout", "-qf", "-B", "topic", "origin/main")
        git(self.work, "clean", "-qfdx")
        (self.work / "out").symlink_to(self.root / "config.toml")
        files = self.FILES

        def body(file):  # lines of its own, so git takes no file for a rename of another
            return "".join(f"v{n} = {pick.randrange(3)}\n" for n in range(3)) + "".join(f"# {file} line {n}\n" for n in range(8))

        self.write({".gitignore": "ignored\n", "ignored": "v0 = 1\n", **{file: body(file) for file in files}})
        self.commit()
        git(self.work, "update-ref", "refs/remotes/origin/gen", "HEAD")
        for file in pick.sample(files, pick.randrange(4)):
            self.write({file: body(file)})
        if pick.random() < 0.5:
            self.commit()
        text, unchecked = "", []
        for number in range(1, pick.randrange(1, 5) + 1):
            sides = [{"file": pick.choice(files), "pattern": f"^v{pick.randrange(3)} = (.*)$"} for _ in range(2)]
            if pick.random() < 0.3:
                pick.choice(sides).update(pick.choice(self.BROKEN))
                unchecked.append(number)
            text += table(f"p{number}", [{key: value for key, value in side.items() if value is not None} for side in sides])
        self.write({".workshop/pairs.toml": text})
        return unchecked

    def generated_in_two(self, seed):
        """The generated map split over both places, some names in both. Returns each pair that can't be checked, with its map."""
        unchecked, pick = self.generated(seed), random.Random(seed)
        file = self.work / REPO_PAIRS
        tables = ["[[pair]]" + part for part in file.read_text(encoding="utf-8").split("[[pair]]")[1:]]
        places = [pick.choice(("repo", "own", "both")) for _ in tables]
        shared = [number for number, place in enumerate(places, 1) if place != "own"]
        mine = [number for number, place in enumerate(places, 1) if place != "repo"]
        self.write({REPO_PAIRS: "".join(tables[n - 1] if places[n - 1] == "repo" else table(f"p{n}", SIDES[:1]) for n in shared)})
        own = self.own("".join(tables[n - 1] for n in mine))
        return [(own, mine.index(n) + 1, n) if n in mine else (REPO_PAIRS, shared.index(n) + 1, n) for n in unchecked]

    def test_exit_0_never_comes_with_a_pair_from_either_map_that_could_not_be_checked(self):
        seen = set()
        for seed in range(200, 260):
            with self.subTest(seed):
                unchecked = self.generated_in_two(seed)
                code, out, _ = self.pairs("--base", "origin/gen")
                self.assertTrue(code == 1 or not unchecked, out)
                for source, number, name in unchecked:
                    self.assertIn(f"`{source}`: Pair {number} 'p{name}': ", out)
                    seen.add(source == REPO_PAIRS)
                self.assertNotIn(pairs.SHAPE, out if not unchecked else "")
                seen.add(code)
        self.assertEqual(seen, {0, 1, True, False})

    def test_a_second_run_with_two_maps_says_the_same_and_changes_no_file(self):
        def held():
            return {path: path.read_bytes() for top in (self.work, self.root / "repos") for path in top.rglob("*") if path.is_file()}

        for seed in range(300, 320):
            with self.subTest(seed):
                self.generated_in_two(seed)
                before, first = held(), self.pairs("--base", "origin/gen")
                self.assertEqual((self.pairs("--base", "origin/gen"), held()), (first, before))

    def take_files(self, seed):
        """Deletes and moves files of a generated repo, with a commit or without. Returns those deleted and those moved."""
        pick, deleted, moved = random.Random(f"take {seed}"), set(), set()
        for file in pick.sample(self.FILES, pick.randrange(1, 4)):
            if pick.random() < 0.3:
                (self.work / file).rename(self.work / f"moved {file}")
                moved.add(file)
            else:
                (self.work / file).unlink()
                deleted.add(file)
        if pick.random() < 0.5:
            self.commit()
        return deleted, moved

    def checked(self, own):
        """Each pair the command checks, as its map, its number there, its name and the files it names."""
        maps = [(source, tomllib.loads((self.work / source).read_text(encoding="utf-8")).get("pair", [])) for source in (REPO_PAIRS, own)]
        replaced = {pair["name"] for pair in maps[1][1]}
        return [(source, number, pair["name"], {side.get("file") for side in pair["sides"]}) for source, found in maps for number, pair in enumerate(found, 1) if source == own or pair["name"] not in replaced]

    def test_with_files_deleted_exit_0_never_comes_with_a_pair_that_could_not_be_checked(self):
        seen = set()
        for seed in range(500, 580):
            with self.subTest(seed):
                unchecked = {(source, number) for source, number, _ in self.generated_in_two(seed)}
                deleted, moved = self.take_files(seed)
                own = self.root / "repos" / "work" / "pairs.toml"
                code, out, err = self.pairs("--base", "origin/gen")
                self.assertEqual(err, "", out)
                failed = False
                for source, number, name, files in self.checked(own):
                    said = [line for line in out.splitlines() if line.startswith(f"`{source}`: Pair {number} {name!r}: ")]
                    passed = [line for line in said if ": passes, as this branch deletes " in line]
                    failed = failed or said != passed
                    if files & moved or (source, number) in unchecked and not files & deleted:
                        self.assertTrue(said and not passed, out)
                        seen.add("moved" if files & moved else "unchecked")
                    elif files & deleted and (source, number) not in unchecked:
                        self.assertEqual((said, len(passed)), (passed, 1), out)
                        seen.add("deleted")
                self.assertEqual(code, int(failed), out)
                seen.add(code)
        self.assertEqual(seen, {0, 1, "moved", "unchecked", "deleted"})

    def test_with_files_deleted_a_second_run_says_and_leaves_the_same(self):
        maps = (self.work / REPO_PAIRS, self.root / "repos" / "work" / "pairs.toml")
        page = self.root / "state" / "workshop" / "page.json"

        def held():
            files = [path for top in (self.work, self.root / "repos") for path in top.rglob("*") if path.is_file()]
            return {path: path.read_bytes() for path in [*files, page] if path.exists()}

        listed = False
        for seed in range(600, 630):
            with self.subTest(seed):
                self.generated_in_two(seed)
                self.take_files(seed)
                before = [file.read_bytes() for file in maps]
                first, after = self.pairs("--base", "origin/gen"), held()
                self.assertEqual((self.pairs("--base", "origin/gen"), held()), (first, after))
                self.assertEqual([file.read_bytes() for file in maps], before)
                listed = listed or page in after
        self.assertTrue(listed)

    def test_with_no_file_deleted_it_prints_and_exits_as_the_old_code_did(self):
        ran, codes = [], set()

        def old(*given):
            ran.append(given)
            return old_command(*given)

        for seed in range(400, 440):
            with self.subTest(seed):
                self.generated_in_two(seed)
                file, spoil = self.work / REPO_PAIRS, seed % 8
                if spoil == 0:
                    file.unlink()
                elif spoil < 4:
                    file.write_text(("", "[[pair]\n", "x = 1\n")[spoil - 1], encoding="utf-8")
                new = self.pairs("--base", "origin/gen")
                with mock.patch.dict(pairs.COMMANDS, {"pairs": pairs.Command(pairs.USAGE, 0, old, reads=True)}):
                    self.assertEqual(self.pairs("--base", "origin/gen"), new)
                codes.add((min(spoil, 4), new[0]))
        self.assertEqual(len(ran), 40)
        self.assertLessEqual({(2, 1), (3, 1), (4, 0), (4, 1)}, codes)

    def test_exit_0_never_comes_with_a_pair_that_could_not_be_checked(self):
        codes = set()
        for seed in range(60):
            with self.subTest(seed):
                unchecked = self.generated(seed)
                code, out, _ = self.pairs("--base", "origin/gen")
                self.assertTrue(code == 1 or not unchecked, out)
                for number in unchecked:
                    self.assertIn(f"Pair {number} 'p{number}'", out)
                codes.add((code, bool(unchecked)))
        self.assertEqual(codes, {(0, False), (1, False), (1, True)})

    def test_a_second_run_says_the_same_and_changes_no_file(self):
        def held():
            return {path: path.read_bytes() for path in self.work.rglob("*") if path.is_file()}

        for seed in range(100, 130):
            with self.subTest(seed):
                self.generated(seed)
                before, first = held(), self.pairs("--base", "origin/gen")
                self.assertEqual((self.pairs("--base", "origin/gen"), held()), (first, before))


class Review(test_engine_steps.Standards):
    locals().update(dict.fromkeys(name for name in dir(test_engine_steps.Standards) if name.startswith("test_")))  # its tests run in their own file

    def needs_you(self, *edited):
        self.tools.edited_files = list(edited)
        run = self.reviewed(self.to_verify())
        self.assertEqual(run.stands, "finished")
        return "\n".join(section((self.kept() / "ai-review.md").read_text(encoding="utf-8"), "needs you"))

    def test_a_change_that_leaves_the_map_alone_is_not(self):
        self.assertNotIn("pairs.toml", self.needs_you("api.py"))

    def test_a_change_to_the_map_is_said_under_needs_you_after_the_line_on_the_standards(self):
        self.assertIn("- This PR changes `.workshop/standards.md`, and was judged by the base branch's copy. Check that change yourself.\n" + PAIRS_CHANGED, self.needs_you(".workshop/pairs.toml", ".workshop/standards.md"))


class Told(Repo):
    def test_a_run_agent_may_run_it(self):
        self.assertFalse(refuses_words(["pairs", "--base", "main"], ()))

    def test_the_learn_sweep_is_told_of_the_map(self):
        self.assertRegex(prompt_text("sweep-learn.md"), "- `qa`: .*`workshop pairs`.*`.workshop/pairs.toml`")

    def test_the_examples_on_the_page_work(self):
        blocks = re.findall(r"```toml\n(.*?)```", Path(pairs.__file__).with_suffix(".md").read_text(encoding="utf-8"), re.S)
        self.write({".workshop/pairs.toml": next(block for block in blocks if "[[pair]]" in block)})
        self.passes()
        self.write({"client.ts": CLIENT.replace("users", "people")})
        self.fails("'users route'")
        steps = next(tomllib.loads(block) for block in blocks if "[step.pairs]" in block)
        self.assertEqual(next(step for step in validate(expand(steps, "delivery"))["steps"] if step["id"] == "pairs")["kind"], "command")

"""Each key in config.example.toml, and each one the code reads from the config, is in docs/reference/config.md."""

import isolation  # noqa: F401
import ast
import functools
import re
import unittest
from collections import defaultdict
from pathlib import Path

from test_config_examples import REFERENCE, known_keys

from workshop import gh_login, profiles, publishers, scoring, throttle
from workshop.features import focus, without_me

PLUGIN = Path(__file__).resolve().parents[1]
PAGE = (PLUGIN.parents[1] / "docs/reference/config.md").read_text(encoding="utf-8")
CODE = {str(file.relative_to(PLUGIN / "workshop")): file.read_text(encoding="utf-8") for file in sorted((PLUGIN / "workshop").rglob("*.py"))}
REPO, CELL = ("repos", "*"), ("repos", "*", "profiles", "*")
# Tables whose keys the person names, so the page has one entry with a placeholder for each.
NAMED = {REPO[:1], CELL[:3], (*CELL, "step"), (*CELL, "insert"), (*REPO, "commands", "touched"), (*REPO, "environments"), (*REPO, "sweeps"), (*REPO, "analysis_deny"), ("scorers", "labels"), ("throttle", "hours")}
# Keys the code holds in a constant, where it checks a table against it or reads by a name from it. `*` is a name the person picks.
CONSTANTS = {
    ("focus",): focus.DEFAULTS,
    ("throttle",): throttle.DEFAULTS,
    ("github",): gh_login.FILE_KEYS,
    ("publishers",): publishers.KEYS,
    ("scorers",): scoring.KEYS,
    CELL: profiles.CELL_KEYS,
    (*REPO, "without_me"): without_me.LISTS,
    (*REPO, "commands"): ("*",),
    (*REPO, "sources"): ("label", "skip_statuses"),  # read once the source's table is laid over its repo's
    REPO: profiles.REPO_KEYS.values(),
}
# Reads whose key the scan can't tell, each with its table. A new one goes here once the page has each key it can read.
UNTRACED = {
    ("__main__.py", "config().get('github', {}).get(gh_login.FILE_KEYS[0], '')", ("github",)),
    ("chat.py", "names.items()", ("chat", "reactions")),
    ("chat.py", "names[pick]", ("chat", "reactions")),
    ("chat.py", "self.settings[tool]", ("chat",)),
    ("doctor.py", "cfg.items()", ()),
    ("doctor.py", "table.items()", ()),
    ("doctor.py", "table.items()", REPO),
    ("engine_steps.py", "run.commands.get(step['id'])", (*REPO, "commands")),
    ("engine_steps.py", "run.commands[step['id']]", (*REPO, "commands")),
    ("features/__init__.py", "cfg[name]", ()),  # each feature's check_settings gets the table named for its file
    ("features/focus.py", "self.limits[limit]", ("focus",)),
    ("features/without_me.py", "table.items()", (*REPO, "without_me")),
    ("gh_login.py", "github[key]", ("github",)),
    ("launch.py", "commands.items()", (*REPO, "commands")),
    ("livecheck.py", "(github or {}).items()", ("github",)),
    ("livecheck.py", "table.items()", REPO),
    ("profiles.py", "repo[key]", REPO),
    ("sources.py", "moves.items()", ("jira", "moves")),
    ("sources.py", "repo.items()", REPO),
    ("sources.py", "self.names.get(SIZE_NAMES[size], f'size-{size.lower()}')", ("backlog",)),
    ("sources.py", "self.names.get(f'{risk}_risk', f'risk-{risk}')", ("backlog",)),
    ("sources.py", "self.names.get(stage, stage)", ("backlog",)),
    ("throttle.py", "self.limits[at]", ("throttle",)),
    ("throttle.py", "self.limits[week_margin]", ("throttle",)),
    ("tools.py", "github[key]", ("github",)),
    ("without_me.py", "cfg['repos'][name].get('without_me', {}).get(act, [])", (*REPO, "without_me")),
}
# The code reads a repo's table and a source's as one, so the scan can't tell these keys apart. Only the other table takes each.
OTHER_TABLE = {(*REPO, key) for key in ("provider", "prefix", "command", "trusted")} | {(*REPO, "sources", "source")}


def _name(func):
    return getattr(func, "id", getattr(func, "attr", ""))


class Scan:
    """Follows the config from `config()` through names, attributes, calls and returns, to each key read from it. A path is a tuple of keys, with `*` for a name the person picks."""

    def __init__(self, files):
        self.trees = {file: ast.parse(text) for file, text in files.items()}
        self.held = defaultdict(set)  # the paths each name, parameter and return can hold
        self.fields = defaultdict(lambda: defaultdict(set))  # the same for each attribute, by its name and then its class
        self.words = {}  # the keys a loop over literal text goes through
        self.types = {}  # the words in the annotation of each parameter
        self.keys, self.untraced = set(), set()
        self.defs, self.classes, self.imports = defaultdict(list), defaultdict(list), {}
        for file, tree in self.trees.items():
            self._index(file, tree)
        self.nodes = []
        for file, tree in self.trees.items():
            self._gather(tree, (file, (file,), ""))
        self._settle()
        for fn, args in [(fn, fn.args) for found in self.defs.values() for _, _, fn in found]:
            if any(arg.arg == "cfg" for arg in args.args) and not self.held[id(fn), "cfg"]:
                self.held[id(fn), "cfg"].add(())  # nothing the scan follows calls it, and the code gives the whole config this name
        self._settle()

    def _index(self, file, tree):
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                folder = Path(file).parents[max(node.level, 1) - 1] / (node.module or "").replace(".", "/")
                for one in node.names:
                    module = f"{folder / one.name}.py"
                    self.imports[file, one.asname or one.name] = (module, "") if module in self.trees else (f"{folder}.py", one.name)
            elif isinstance(node, ast.ClassDef):
                for one in node.body:
                    if isinstance(one, ast.FunctionDef):
                        one.owner = node.name
                    elif isinstance(one, ast.AnnAssign):
                        self.classes[node.name].append(one.target.id)
            for one in ast.iter_child_nodes(node):
                if isinstance(one, ast.FunctionDef):
                    self.types |= {(id(one), arg.arg): re.findall(r"\w+", ast.unparse(arg.annotation)) for arg in one.args.args if arg.annotation}
                    self.defs[one.name].append((file, getattr(one, "owner", ""), one))

    def _gather(self, node, at):
        """Lists each node that can move or read a path, with the names in it, its file, the scopes around it and its class. Gives the names an expression has."""
        if isinstance(node, (ast.FunctionDef, ast.Lambda)):
            at = (at[0], (id(node), *at[1]), getattr(node, "owner", at[2]))
        names = {_name(node), self.imports.get((at[0], _name(node)), ("", ""))[1]}
        for child in ast.iter_child_nodes(node):
            names |= self._gather(child, at)
        if isinstance(node, (ast.For, ast.comprehension, ast.Subscript, ast.Compare, ast.Call)) or isinstance(node, (ast.Return, ast.Assign, ast.AnnAssign, ast.NamedExpr)) and node.value:
            self.nodes.append((node, names - {""}, at))
        if isinstance(node, (ast.For, ast.comprehension)) and isinstance(node.target, ast.Name):
            texts = [getattr(one, "value", None) for one in getattr(node.iter, "elts", [None])]
            if all(isinstance(text, str) for text in texts):
                self.words[at[1][0], node.target.id] = texts
        return set() if isinstance(node, ast.stmt) else names

    def _settle(self):
        """Goes over the code until a pass finds nothing new. Most code never holds the config, so a pass skips what has no name that does."""
        before = None
        returns = {id(fn): name for name, found in self.defs.items() for _, _, fn in found}
        while before != (before := (sum(map(len, self.held.values())), sum(len(paths) for owners in self.fields.values() for paths in owners.values()), len(self.keys), len(self.untraced))):
            self.seen = {}
            holding = {"config_path", *self.fields, *(returns.get(scope, "") if name == "return" else name for (scope, name), paths in self.held.items() if paths)}
            for node, names, at in self.nodes:
                if names & holding:
                    self._visit(node, at)

    def _visit(self, node, at):
        match node:
            case ast.Return():
                self.held[at[1][0], "return"] |= self._paths(node.value, at)
            case ast.Assign():
                for target in node.targets:
                    self._bind(target, node.value, at)
            case ast.AnnAssign() | ast.NamedExpr():
                self._bind(node.target, node.value, at)
            case ast.For() | ast.comprehension():
                self._loop(node.target, node.iter, at)
            case _:
                self._paths(node, at)

    def _put(self, target, paths, at):
        if isinstance(target, ast.Name):
            self.held[at[1][0], target.id] |= paths
        elif isinstance(target, ast.Attribute) and paths:
            self.fields[target.attr][at[2]] |= paths

    def _bind(self, target, value, at):
        if isinstance(target, ast.Tuple) and isinstance(value, ast.Tuple):
            for one, its in zip(target.elts, value.elts):
                self._bind(one, its, at)
        else:
            self._put(target, self._paths(value, at), at)

    def _loop(self, target, over, at):
        """A loop over the items of a table the person doesn't name the keys of reads each one, so the scan can't trace it."""
        inner = over.func.value if isinstance(over, ast.Call) and isinstance(over.func, ast.Attribute) and over.func.attr in ("items", "values") else None
        paths = self._paths(inner or over, at)
        if isinstance(target, ast.Tuple):  # .items() and enumerate() give the value last
            target = target.elts[-1]
        if inner:
            self.untraced |= {(at[0], ast.unparse(over), path) for path in paths - NAMED}
            plain = [value for key, value in zip(inner.keys, inner.values) if key] if isinstance(inner, ast.Dict) else []
            self._put(target, {(*path, "*") for path in paths if path in NAMED}.union(*(self._paths(value, at) for value in plain)), at)
        else:
            self._put(target, paths - NAMED, at)

    def _read(self, node, paths, key, at):
        """The paths one read gives, noting each key. A list's item has the path of the list."""
        found = set()
        texts = [key.value] if isinstance(key, ast.Constant) else next((self.words[scope, key.id] for scope in at[1] if isinstance(key, ast.Name) and (scope, key.id) in self.words), None)
        for path in paths:
            if path in NAMED:
                found.add((*path, "*"))
            elif isinstance(key, ast.Slice) or texts and not isinstance(texts[0], str):
                found.add(path)
            elif texts:
                found |= {(*path, text) for text in texts}
                self.keys |= {(*path, text) for text in texts}
            else:
                self.untraced.add((at[0], ast.unparse(node), path))
        return found

    def _paths(self, node, at):
        if id(node) not in self.seen:
            self.seen[id(node)] = set()
            self.seen[id(node)] = {path for path in self._fresh(node, at) if len(path) < 9}
        return self.seen[id(node)]

    def _fresh(self, node, at):
        def every(nodes):
            return set().union(*(self._paths(one, at) for one in nodes))

        match node:
            case ast.Name():
                return next((self.held[scope, node.id] for scope in at[1] if (scope, node.id) in self.held), set())
            case ast.Attribute(value=ast.Name(id="self")):
                return self.fields[node.attr][at[2]] if node.attr in self.fields else set()
            case ast.Attribute():
                owners = self.fields.get(node.attr, {})
                known = next((self.types[scope, node.value.id] for scope in at[1] if isinstance(node.value, ast.Name) and (scope, node.value.id) in self.types), owners)
                return set().union(*(paths for owner, paths in owners.items() if owner in known))
            case ast.NamedExpr() | ast.Starred():
                return every([node.value])
            case ast.BoolOp():
                return every(node.values)
            case ast.BinOp(op=ast.BitOr()):
                return every([node.left, node.right])
            case ast.IfExp():
                return every([node.body, node.orelse])
            case ast.List():
                return every(node.elts)
            case ast.Dict():
                return every(value for key, value in zip(node.keys, node.values) if key is None)
            case ast.Compare(left=ast.Constant(value=str(text)), ops=[ast.In() | ast.NotIn()]) if text.isidentifier():
                self._read(node, self._paths(node.comparators[0], at), node.left, at)
            case ast.Subscript():
                return self._read(node, every([node.value]), node.slice, at)
            case ast.Call(func=ast.Attribute(attr="get" | "pop" | "setdefault")) if node.args and (paths := every([node.func.value])):
                return self._read(node, paths, node.args[0], at) | every(node.args[1:])
            case ast.Call():
                return self._call(node.func, node.args, node.keywords, at)
        return set()

    def _call(self, func, args, keywords, at):
        name = _name(func)
        if name == "partial":
            return self._call(args[0], args[1:], keywords, at)
        if name == "loads" and "config_path()" in ast.unparse(args[0]):
            return {()}
        if name in ("dict", "list", "sorted", "enumerate", "cast", "deepcopy") and args:
            return self._paths(args[-1] if name == "cast" else args[0], at)
        found = set()
        for owner, fn in self._called(func, name, at):
            names = [arg.arg for arg in fn.args.args][bool(owner) :]
            for arg, value in [*zip(names, args), *((one.arg, one.value) for one in keywords)]:
                if paths := self._paths(value, at):
                    self.held[id(fn), arg] |= paths
            found |= self.held.get((id(fn), "return"), set())
        for field, value in [*zip(self.classes.get(name, ()), args), *((one.arg, one.value) for one in keywords if name in self.classes)]:
            if paths := self._paths(value, at):
                self.fields[field][name] |= paths
        return found

    def _called(self, func, name, at):
        """The functions a call can reach. A method on anything but `self` is matched by its name alone."""
        home = (at[0], name)
        if isinstance(func, ast.Attribute):
            module = self.imports.get((at[0], getattr(func.value, "id", "")), ("", "?"))
            if module[1]:
                own = at[2] if getattr(func.value, "id", "") == "self" else ""
                return [(owner, fn) for _, owner, fn in self.defs[name] if owner and own in ("", owner)]
            home = (module[0], name)
        while home in self.imports and home != self.imports[home]:  # a name imported from a module that imports it too
            home = self.imports[home]
        inits = [(owner, fn) for file, owner, fn in self.defs["__init__"] if (file, owner) == home]
        return inits or [(owner, fn) for file, owner, fn in self.defs[home[1]] if file == home[0] and not owner]


def starred(path):
    """The path, with `*` for each name the person picks."""
    found = ()
    for key in path:
        found += ("*" if found in NAMED else key,)
    return found


def page_rows(page):
    """The keys each row of the page is about, by its line. A heading names the table, and its line has the keys of the table itself."""
    rows, table = {}, ()
    for number, line in enumerate(page.splitlines()):
        if line.startswith("## "):
            table = tuple(re.sub(r"<[^>]+>", "*", "".join(re.findall(r"`\[+([^\]]+)\]+`", line))).split(".")) if "[" in line else ()
            rows[number] = {table[:end] for end in range(1, len(table) + 1)}
        elif row := re.match(r"\| `([^`]+)` \|", line):
            keys = re.sub(r"<[^>]+>", "*", row[1]).split(".")
            rows[number] = {(*table, *keys)} | {(*table, *keys[:end]) for end in range(1, len(keys)) if "*" in keys[end - 1 : end + 1]}  # `hours.<day>` is about `hours` too
    return rows


def needed(example, scan):
    held = {(*table, key) for table, keys in CONSTANTS.items() for key in keys}
    return {starred(path) for path in known_keys(example) | scan.keys} | held - OTHER_TABLE


def faults(page, wanted):
    return sorted(".".join(path) for path in wanted - OTHER_TABLE - set().union(*page_rows(page).values()))


@functools.cache
def scanned():
    return Scan(CODE)


class Page(unittest.TestCase):
    maxDiff = None

    def test_the_page_has_every_key(self):
        self.assertEqual(faults(PAGE, needed(REFERENCE, scanned())), [])

    def test_every_read_the_scan_cannot_trace_is_listed(self):
        self.assertEqual(scanned().untraced, UNTRACED)

    def test_the_scan_still_follows_the_code(self):
        for path in ("max_active", "reconcile.daily_usd", "live_check.inside", "jira.token", "repos.*.prose_skill", "repos.*.sources.trusted", "throttle.reserve", "scorers.sampling"):
            self.assertIn(tuple(path.split(".")), scanned().keys)

    def test_a_key_taken_off_the_page_is_named(self):
        wanted, lines, checked = needed(REFERENCE, scanned()), PAGE.splitlines(), set()
        for number, keys in page_rows(PAGE).items():
            if lines[number].startswith("|"):
                with self.subTest(lines[number]):
                    left = set().union(*(others for at, others in page_rows(PAGE).items() if at != number))
                    gone = sorted(".".join(path) for path in keys & wanted - left)
                    self.assertTrue(gone, "neither the code nor the example has this key")
                    self.assertEqual(faults("\n".join([*lines[:number], *lines[number + 1 :]]), wanted), gone)
                    checked |= keys
        self.assertGreater(len(checked), 150)

    def test_a_new_key_in_the_example_is_named(self):
        text = REFERENCE.replace("# [focus]\n", "# [focus]\n# made_up = 1\n").replace("# max_active = 2", "# brand_new = 1\n# max_active = 2")
        self.assertEqual(faults(PAGE, needed(text, Scan({}))), ["brand_new", "focus.made_up"])

    def test_one_name_in_two_tables_is_two_keys(self):
        page = "## Top-level keys\n| `max_usd` | x | y |\n## `[repos.<name>]`\n| `path` | x | y |\n"
        self.assertEqual(faults(page, {("max_usd",), (*REPO, "max_usd"), (*REPO, "path")}), ["repos.*.max_usd"])

    def test_a_name_the_person_picks_has_one_entry(self):
        page = "## `[throttle]`\n| `hours.<day>` | x | y |\n"
        self.assertEqual(faults(page, {starred(("throttle", "hours", day)) for day in ("mon", "sat")}), [])


class Code(unittest.TestCase):
    def reads(self, **files):
        """What the page lacks of the keys this code reads, and the reads the scan can't trace."""
        scan = Scan({f"{name}.py": text for name, text in files.items()})
        return faults(PAGE, {starred(path) for path in scan.keys}), {(read, ".".join(path)) for _, read, path in scan.untraced}

    def test_a_new_key_the_code_reads_is_named(self):
        code = """
def check(cfg):
    lead = cfg.get("lead", {})
    for name, repo in cfg["repos"].items():
        print(repo.get("made_up"), repo["path"])
    return cfg.get("brand_new") or lead["shiny"]
"""
        self.assertEqual(self.reads(new=code), (["brand_new", "lead.shiny", "repos.*.made_up"], set()))

    def test_a_table_is_followed_through_calls_returns_and_attributes(self):
        base = """
def config_path(): ...
def config():
    return tomllib.loads(config_path().read_text())
"""
        code = """
from .base import config
class Desk:
    def __init__(self, settings, other):
        self.settings = DEFAULTS | settings
    def go(self):
        return self.settings["shiny"]
def jira_of(whole):
    return whole.get("jira", {})
def main():
    whole = config()
    Desk(whole.get("throttle", {}), 1)
    return jira_of(whole)["odd"], other.get("not_config")
def told(desk: Desk):
    return "glow" in desk.settings
"""
        self.assertEqual(self.reads(base=base, new=code), (["jira.odd", "throttle.glow", "throttle.shiny"], set()))

    def test_a_loop_over_a_list_of_names_reads_each(self):
        code = "def check(cfg):\n    for key in ('brand_new', 'max_load'):\n        cfg.get(key)\n"
        self.assertEqual(self.reads(new=code), (["brand_new"], set()))

    def test_a_key_in_a_variable_is_never_skipped(self):
        code = "def check(cfg, key):\n    lead = cfg['lead']\n    for name, value in lead.items():\n        print(name)\n    return lead[key]\n"
        self.assertEqual(self.reads(new=code), ([], {("lead[key]", "lead"), ("lead.items()", "lead")}))


if __name__ == "__main__":
    unittest.main()

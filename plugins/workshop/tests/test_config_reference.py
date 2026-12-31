"""Each key in config.example.toml, and each one the code reads from the config, is in docs/reference/config.md."""

import isolation  # noqa: F401
import ast
import functools
import inspect
import re
import unittest
from collections import defaultdict
from pathlib import Path

from test_config_examples import REFERENCE, known_keys

from workshop import gh_login, pipeline, profiles, publishers, scoring, throttle
from workshop.features import dashboards, focus, known_settings, without_me

PLUGIN = Path(__file__).resolve().parents[1]
PAGE = (PLUGIN.parents[1] / "docs/reference/config.md").read_text(encoding="utf-8")
CODE = {str(file.relative_to(PLUGIN / "workshop")): file.read_text(encoding="utf-8") for file in sorted((PLUGIN / "workshop").rglob("*.py"))}
REPO, CELL = ("repos", "*"), ("repos", "*", "profiles", "*")
STEP = (*CELL, "step", "*")
REFUSED = {"id", "own", "panel"}  # `expand` refuses these in a step table
TRIAL = next(ast.literal_eval(node.right) for node in ast.walk(ast.parse(inspect.getsource(pipeline._check_trial))) if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Sub) and isinstance(node.right, ast.Set))
# Tables whose keys the person names, so the page has one entry with a placeholder for each.
NAMED = {REPO[:1], CELL[:3], (*CELL, "step"), (*STEP, "then"), (*CELL, "insert"), (*REPO, "commands", "touched"), (*REPO, "environments"), (*REPO, "sweeps"), (*REPO, "analysis_deny"), ("scorers", "labels"), ("throttle", "hours")}
# Keys the code holds in a constant, where it checks a table against it or reads by a name from it. `*` is a name the person picks.
CONSTANTS = {
    ("focus",): focus.DEFAULTS,
    ("throttle",): throttle.DEFAULTS,
    ("github",): gh_login.FILE_KEYS,
    ("publishers",): publishers.KEYS,
    ("scorers",): scoring.KEYS,
    ("dashboards",): dashboards.KEYS,
    CELL: profiles.CELL_KEYS,
    STEP: pipeline.STEP_KEYS - REFUSED,
    (*STEP, "then", "*"): pipeline.RULE_KEYS - {"word"},  # `expand` refuses it in a rule of a person
    (*STEP, "trial"): TRIAL,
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
    ("chat.py", "pick in names", ("chat", "reactions")),
    ("chat.py", "self.settings[tool]", ("chat",)),
    ("engine_steps.py", "run.commands.get(step['id'])", (*REPO, "commands")),
    ("engine_steps.py", "run.commands[step['id']]", (*REPO, "commands")),
    ("features/__init__.py", "cfg[name]", ()),  # each feature's check_settings gets the table named for its file
    ("features/__init__.py", "name in cfg", ()),
    ("features/board_errors.py", "table.items()", ()),  # it looks through each key for a token, and reads none by name
    ("features/dashboards.py", "table.get(key, '')", ("dashboards",)),
    ("features/focus.py", "self.limits[limit]", ("focus",)),
    ("features/focus.py", "table.items()", ("focus",)),
    ("features/without_me.py", "table.items()", (*REPO, "without_me")),
    ("gh_login.py", "github[key]", ("github",)),
    ("gh_login.py", "key not in github", ("github",)),
    ("launch.py", "commands.items()", (*REPO, "commands")),
    ("pipeline.py", "cfg.get(table, {})", ()),
    ("livecheck.py", "(github or {}).items()", ("github",)),
    ("livecheck.py", "table.items()", REPO),
    ("old_names.py", "table.items()", ()),  # it looks at each key for an old name, and uses none
    ("profiles.py", "repo.get(REPO_KEYS.get(name, ''), name)", REPO),
    ("publishers.py", "way in raw", ("publishers",)),
    ("sources.py", "moves.items()", ("jira", "moves")),
    ("sources.py", "repo.items()", REPO),
    ("sources.py", "self.names.get(SIZE_NAMES[size], f'size-{size.lower()}')", ("backlog",)),
    ("sources.py", "self.names.get(f'{risk}_risk', f'risk-{risk}')", ("backlog",)),
    ("sources.py", "self.names.get(stage, stage)", ("backlog",)),
    ("throttle.py", "self.limits[at]", ("throttle",)),
    ("throttle.py", "self.limits[week_margin]", ("throttle",)),
    ("tools.py", "github[key]", ("github",)),
    ("tools.py", "key in github", ("github",)),
    ("without_me.py", "cfg['repos'][name].get('without_me', {}).get(act, [])", (*REPO, "without_me")),
}
# Tables the scan loses, by the first 60 characters of the code. List one once the page has the keys read from it.
UNFOLLOWED = {
    ("__main__.py", "added[command].run(engine, cfg, [*argv, '--json'] if as_json", ()),  # each command calls the config `cfg`
    ("features/question_guard.py", "(check_work_item if kind == 'work_item' else check_gate)(eng", ()),  # `check_work_item` and `check_gate` call it `cfg` too
    ("launch.py", "token(cfg)", ()),  # each function `token` can be calls it `cfg` too
    ("tick.py", "begin_it(engine, cfg, run.pr)", ()),  # each function `begin_it` can be calls it `cfg` too
    ("sources.py", "{_prefix(entry): shared | entry | {'source': entry['provider", (*REPO, "sources")),  # read the same way as the table of a repo
    ("profiles.py", "(name, mine.get(name, shipped()[name]), name in mine)", CELL),  # the code refuses a cell with a key outside `CELL_KEYS`
    ("profiles.py", "{name: mine.get(name, cell) for name, cell in shipped().item", CELL),
    ("publishers.py", "found[name] = raw", ("publishers",)),  # the code refuses a key outside `KEYS`
    ("features/board_errors.py", "(yield table)", ()),  # a value named for a token, to hide in what the board saves
    ("features/board_errors.py", "Path(table)", ()),  # the path of a token file, for the same
    ("features/hide_tokens.py", "repo / name", REPO),  # a path, with the name of a table in the comprehension above it
    # The rest share a field name with a class that holds a table.
    ("boardview.py", "{url: one for one in found if not one.run for url in one.nam", ("backlog",)),
    ("features/breaks.py", "json.dumps(job)", (*REPO, "commands", "touched")),  # the script reads each pattern, and no key by name
    ("features/diff_rules.py", "any((rule.commands for rule in rules))", (*REPO, "commands")),
    ("features/otel.py", "(response.status, response.read(room))", ("scorers", "labels")),
    ("features/page.py", "asks.LINK.fullmatch(ref)", ("backlog",)),
    ("features/page.py", "dict.fromkeys((ref for ref in [one.ref, *one.names] if asks.", ("backlog",)),
    ("features/tonight.py", "json.dumps({'decisions': [one.entry() | {'prs': one.names} f", ("backlog",)),
    ("pack.py", "alias.name", ("backlog",)),
}
REFUSED_TABLES = {("lead",)}  # the code reads this old table only to refuse it, so the page leaves it out
# The code reads a repo's table and a source's as one, so the scan can't tell these keys apart. Only the other table takes each.
OTHER_TABLE = {(*REPO, key) for key in ("provider", "prefix", "command", "trusted")} | {(*REPO, "sources", "source")}


SAME = ("dict", "cast", "deepcopy")  # a call that gives back the table it takes
EACH = ("list", "tuple", "sorted", "reversed", "iter", "next", "enumerate")  # one that gives the items, which for a table is its keys
BUILT_IN = {name for kind in (str, list, dict, set) for name in dir(kind)}
FOLLOWED = (ast.Return, ast.NamedExpr, ast.Starred, ast.BoolOp, ast.IfExp, ast.List, ast.Dict, ast.ListComp, ast.GeneratorExp, ast.Subscript, ast.Compare, ast.If, ast.While, ast.Assert, ast.UnaryOp, ast.Expr, ast.keyword, ast.Set, ast.SetComp)  # a set can hold no table
TESTS = ("set", "isinstance", "len", "bool", "type")  # a call that reads no key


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
        self.keys, self.untraced, self.lost = set(), set(), set()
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
        for file, _, fn in self.defs["check_settings"]:  # as `checks` in features/__init__.py does
            self.held[id(fn), fn.args.args[0].arg].add((Path(file).stem,))
        self._settle()
        self.seen, self.paired = {}, set()  # `paired` holds each tuple that is unpacked where it is written
        for file, tree in self.trees.items():
            self._lose(tree, (file, (file,), ""))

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
            self.tables = page_tables(PAGE) | {path[:end] for path in self.keys for end in range(1, len(path))}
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
        if isinstance(target, ast.Tuple):  # .items() and enumerate() give the value last
            target = target.elts[-1]
        if isinstance(target, ast.Name):
            self.held[at[1][0], target.id] |= paths
        elif isinstance(target, ast.Attribute) and paths:
            self.fields[target.attr][at[2] if _name(target.value) == "self" else ""] |= paths

    def _bind(self, target, value, at):
        if isinstance(target, ast.Tuple) and isinstance(value, ast.Tuple):
            for one, its in zip(target.elts, value.elts):
                self._bind(one, its, at)
        else:
            self._put(target, self._paths(value, at), at)

    def _loop(self, target, over, at):
        self._put(target, set().union(*(self._paths(one, at) for one in over.elts)) if isinstance(over, ast.Tuple) else self._each(over, at), at)

    def _each(self, over, at):
        """The items of `over`. For a table, these are its keys. A key is no table."""
        paths = self._paths(over, at)
        return paths if isinstance(over, ast.Call) and _name(over.func) in ("items", "values", *EACH) else paths - NAMED

    def _values(self, node, at):
        """What `.items()` or `.values()` gives. Where the person doesn't name the keys, this reads them all. The scan can't trace that."""
        paths = self._paths(node.func.value, at)
        built = {path for path in paths if path and isinstance(path[0], tuple)}
        self.untraced |= {(at[0], ast.unparse(node), path) for path in paths - built - NAMED}
        return {(*path, "*") for path in paths & NAMED} | {path[1:] for path in built}

    def _under(self, key, value, at):
        """The paths of a table the code puts in a new dict. Each starts with `(key,)`, or `(None,)` if the key is unknown."""
        return {((getattr(key, "value", None),), *path) for path in self._paths(value, at) if self._table(path)}

    def _table(self, path):
        return (path := tuple(key for key in path if isinstance(key, str))) in NAMED or not path or path in self.tables

    def _read(self, node, paths, key, at):
        """The paths one read gives, noting each key. A list's item has the path of the list."""
        found = set()
        texts = [key.value] if isinstance(key, ast.Constant) else next((self.words[scope, key.id] for scope in at[1] if isinstance(key, ast.Name) and (scope, key.id) in self.words), None)
        for path in paths:
            if path and isinstance(path[0], tuple):
                if not texts or path[0][0] in (None, *texts):
                    found.add(path[1:])
            elif path in NAMED:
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
                return self.fields[node.attr][at[2]] | self.fields[node.attr][""] if node.attr in self.fields else set()
            case ast.Attribute():
                owners = self.fields.get(node.attr, {})
                known = next((self.types[scope, node.value.id] for scope in at[1] if isinstance(node.value, ast.Name) and (scope, node.value.id) in self.types), owners)
                return set().union(*(paths for owner, paths in owners.items() if owner in ("", *known) or "Any" in known))
            case ast.NamedExpr():
                return every([node.value])
            case ast.Starred():
                return self._each(node.value, at)
            case ast.BoolOp():
                return every(node.values)
            case ast.BinOp(op=ast.BitOr()):
                return every([node.left, node.right])
            case ast.IfExp():
                return every([node.body, node.orelse])
            case ast.List():
                return every(node.elts)
            case ast.Tuple() if any(isinstance(one, ast.Starred) for one in node.elts):
                return every(node.elts)
            case ast.ListComp() | ast.GeneratorExp():
                return {path for path in self._paths(node.elt, at) if self._table(path)}
            case ast.Dict():
                return set().union(*(self._under(key, value, at) if key else self._paths(value, at) for key, value in zip(node.keys, node.values)))
            case ast.Compare(left=ast.Constant(value=str(text)), ops=[ast.In() | ast.NotIn()]) if text.isidentifier():
                self._read(node, self._paths(node.comparators[0], at), node.left, at)
            case ast.Compare(left=ast.Name() | ast.Attribute() | ast.Subscript(), ops=[ast.In() | ast.NotIn()]):
                self._read(node, {path for path in self._paths(node.comparators[0], at) if self._table(path)}, node.left, at)
            case ast.Subscript():
                return self._read(node, every([node.value]), node.slice, at)
            case ast.Call(func=ast.Name(id="role_settings"), args=[cfg, table]):  # its own `cfg.get(table)` can't say which table
                return self._read(node, self._paths(cfg, at), table, at)
            case ast.Call(func=ast.Attribute(attr="get" | "pop" | "setdefault")) if node.args and (paths := every([node.func.value])):
                return self._read(node, paths, node.args[0], at) | every(node.args[1:])
            case ast.Call(func=ast.Attribute(attr="items" | "values")):
                return self._values(node, at)
            case ast.Call():
                return self._call(node.func, node.args, node.keywords, at)
        return set()

    def _lose(self, node, at, called=False):
        """Notes each table in a form that `_kept` turns down."""
        if isinstance(node, (ast.FunctionDef, ast.Lambda)):
            at = (at[0], (id(node), *at[1]), getattr(node, "owner", at[2]))
        match node:
            case ast.Assign(targets=[ast.Tuple()], value=ast.Tuple() as whole) | ast.For(iter=ast.Tuple() as whole) | ast.comprehension(iter=ast.Tuple() as whole):
                self.paired.add(id(whole))
        for child in ast.iter_child_nodes(node):
            value = child.value if isinstance(child, ast.keyword) else child
            if isinstance(value, ast.expr) and not isinstance(getattr(node, "ctx", None), ast.Store):
                paths = {path for path in self._paths(value, at) if self._table(path)}
                if paths and not self._kept(node, child, paths, called, at):
                    self.lost |= {(at[0], ast.unparse(node)[:60], tuple(key for key in path if isinstance(key, str))) for path in paths}
            self._lose(child, at, isinstance(node, ast.Call) and child is node.func)

    def _kept(self, node, child, paths, called, at):
        """Whether the scan keeps track of this table, or no key is read."""
        match node:
            case ast.Attribute():
                return called and node.attr in ("get", "pop", "setdefault", "items", "values", "keys")
            case ast.Call():
                func, args = (node.args[0], node.args[1:]) if _name(node.func) in ("partial", "submit") else (node.func, node.args)
                name = _name(func)
                if child is node.func or name in (*SAME, *EACH, *TESTS, "get", "pop", "setdefault") or name in self.classes:
                    return True
                if name in ("join", "fromkeys") and paths <= NAMED:
                    return True  # it takes the names the person picked
                if paths == {()} and any(arg.arg == "cfg" for _, _, fn in self.defs[name] for arg in fn.args.args):
                    return True  # a hook called on a module in a variable
                reached = self._called(func, name, at)
                if isinstance(child, ast.keyword):
                    return any(child.arg == arg.arg for _, fn in reached for arg in (*fn.args.args, *fn.args.kwonlyargs))
                return child in args and any(args.index(child) < len(fn.args.args) - bool(owner) for owner, fn in reached)
            case ast.Tuple():
                return id(node) in self.paired
            case ast.Assign() | ast.AnnAssign() | ast.For() | ast.comprehension():
                targets, value = getattr(node, "targets", None) or [node.target], getattr(node, "iter", None) or node.value
                pairs = isinstance(value, ast.Tuple) or isinstance(value, ast.Call) and _name(value.func) in ("items", *EACH)
                return child is not value or all(isinstance(target, (ast.Name, ast.Attribute)) or isinstance(target, ast.Tuple) and pairs for target in targets)
            case ast.BinOp():
                return isinstance(node.op, ast.BitOr)
        return isinstance(node, FOLLOWED)

    def _call(self, func, args, keywords, at):
        name = _name(func)
        if name in ("partial", "submit"):
            return self._call(args[0], args[1:], keywords, at)
        if name == "loads" and "config_path()" in ast.unparse(args[0]):
            return {()}
        if name in SAME and args:
            return self._paths(args[-1] if name == "cast" else args[0], at)
        if name in EACH and args:
            return self._each(args[0], at)
        found, called = set(), self._called(func, name, at)
        for owner, fn in called:
            names = [arg.arg for arg in fn.args.args][bool(owner) :]
            for arg, value in [*zip(names, args), *((one.arg, one.value) for one in keywords)]:
                if paths := self._paths(value, at):
                    self.held[id(fn), arg] |= paths
            found |= self.held.get((id(fn), "return"), set())
        fields = () if called else self.classes.get(name, ())
        for field, value in [*zip(fields, args), *((one.arg, one.value) for one in keywords if fields)]:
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
                if not own and name in BUILT_IN:
                    return []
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


def page_tables(page):
    return {path[:end] for paths in page_rows(page).values() for path in paths for end in range(1, len(path))}


def needed(example, scan):
    held = {(*table, key) for table, keys in CONSTANTS.items() for key in keys}
    return {starred(path) for path in known_keys(example) | scan.keys - REFUSED_TABLES} | held - OTHER_TABLE


def faults(page, wanted):
    return sorted(".".join(path) for path in wanted - OTHER_TABLE - set().union(*page_rows(page).values()))


@functools.cache
def scanned():
    return Scan(CODE)


def unlisted(scan):
    """The keys the code reads at a level of `known_settings.KNOWN` that the list there lacks. A `check_settings` table counts as read."""
    read = needed("", scan) - OTHER_TABLE | {(Path(file).stem,) for file, _, _ in scan.defs["check_settings"]}
    return sorted(".".join(path) for path in read if path[:-1] in known_settings.KNOWN and path[-1] not in known_settings.KNOWN[path[:-1]])


class Known(unittest.TestCase):
    def test_the_known_list_has_every_key_the_code_reads(self):
        self.assertEqual(unlisted(scanned()), [])

    def test_a_key_the_known_list_lacks_is_named(self):
        code = """
def check(cfg):
    for name, repo in cfg["repos"].items():
        print(repo.get("made_up"), repo["path"])
    return cfg.get("brand_new"), role_settings(cfg, "operator").get("shiny")
"""
        check = "def check_settings(table):\n    return ''\n"
        self.assertEqual(unlisted(Scan({"new.py": code, "features/odd_table.py": check})), ["brand_new", "odd_table", "operator.shiny", "repos.*.made_up"])


class Page(unittest.TestCase):
    maxDiff = None

    def test_the_page_has_every_key(self):
        self.assertEqual(faults(PAGE, needed(REFERENCE, scanned())), [])

    def test_a_step_key_the_page_leaves_out_is_refused(self):
        for key in REFUSED:
            with self.subTest(key), self.assertRaisesRegex(pipeline.PipelineError, key if key != "id" else "a step's id"):
                profiles.build("S-low", {"step": {"build": {key: ["x"]}}})

    def test_every_read_the_scan_cannot_trace_is_listed(self):
        self.assertEqual(scanned().untraced, UNTRACED)

    def test_every_table_the_scan_cannot_follow_is_listed(self):
        self.assertEqual(scanned().lost, UNFOLLOWED)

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
    operator = cfg.get("operator", {})
    for name, repo in cfg["repos"].items():
        print(repo.get("made_up"), repo["path"])
    return cfg.get("brand_new") or operator["shiny"]
"""
        self.assertEqual(self.reads(new=code), (["brand_new", "operator.shiny", "repos.*.made_up"], set()))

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
        code = "def check(cfg, key):\n    operator = cfg['operator']\n    for name, value in operator.items():\n        print(name)\n    return operator[key]\n"
        self.assertEqual(self.reads(new=code), ([], {("operator[key]", "operator"), ("operator.items()", "operator")}))

    def test_a_table_is_followed_through_each_form_the_code_uses(self):
        for form in (
            "[table['shiny'] for table in (cfg, *cfg['repos'].values())]",
            "[table['shiny'] for table in {'': cfg, **cfg['repos']}.values()]",
            "any('shiny' in repo for repo in [cfg['repos'][key] for key in keys])",
            "next(iter(cfg['repos'].items()))[1]['shiny']",
            "pool.submit(look, cfg['repos'][keys])",
            "partial(look, cfg['repos'][keys])",
        ):
            with self.subTest(form):
                missing, untraced = self.reads(new=f"def look(repo):\n    return repo['shiny']\ndef check(cfg, keys, pool):\n    return {form}\n")
                self.assertIn("repos.*.shiny", missing)
                self.assertEqual(untraced, set())

    def test_a_settings_check_gets_the_table_of_its_file(self):
        self.assertEqual(self.reads(design_note="def check_settings(table):\n    return table.get('shiny')\n"), (["design_note.shiny"], set()))

    def test_a_table_the_scan_cannot_follow_is_never_skipped(self):
        for form in ("unknown(cfg['repos'][key])", "unknown(table=cfg['repos'][key])", "(1, cfg['repos'][key])", "{key: cfg['repos'][key] for key in keys}", "lambda: cfg['repos'][key]"):
            with self.subTest(form):
                self.assertEqual(self.lost(f"return {form}"), {REPO})
        for code in ("box[key] = cfg['repos'][key]", "match cfg['repos'][key]:\n        case one: pass", "def inner(repo=cfg['repos'][key]): pass", "one, two = cfg['repos'][key]", "with cfg['repos'][key] as one: pass"):
            with self.subTest(code):
                self.assertEqual(self.lost(code), {REPO})

    def lost(self, code):
        return {path for _, _, path in Scan({"new.py": f"def check(cfg, key, keys):\n    {code}\n"}).lost}


if __name__ == "__main__":
    unittest.main()

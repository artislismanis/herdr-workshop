"""docs/how-to/troubleshooting.md has an entry for each stop and each `workshop doctor` check that can fail."""

import isolation  # noqa: F401
import ast
import random
import re
import unittest
from pathlib import Path

from workshop import features
from workshop.__main__ import COMMANDS
from workshop.reason_codes import CODES, KINDS

PLUGIN = Path(__file__).resolve().parents[1]
PAGE = PLUGIN.parents[1] / "docs/how-to/troubleshooting.md"
STOPS, CHECKS = "Stops", "`workshop doctor` checks"
# Stops a person meets that have no name of their own in the code.
NAMED = ("agent gone", "trust prompt", "permission prompt", "throttle hold", "weekly pace", "quarantine", "refused commit", "stale base", "isn't approved", "not a PR link")
STOP_NAMES = sorted({*CODES, *(kind for kind, _ in KINDS), *NAMED})


def assigned(node, name):
    """Each value a plain or paired assignment gives the name."""
    for target in node.targets:
        pairs = zip(target.elts, node.value.elts) if isinstance(target, ast.Tuple) and isinstance(node.value, ast.Tuple) else [(target, node.value)]
        yield from (value for one, value in pairs if isinstance(one, ast.Name) and one.id == name)


def words(node, function, tree, owners, seen=frozenset()):
    """The fixed words a check's name can have, or None where the source doesn't give them."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return {node.value} - {""}
    if isinstance(node, ast.JoinedStr):
        fixed = " ".join("".join(part.value if isinstance(part, ast.Constant) else " " for part in node.values).split())
        return {fixed} if fixed else None
    if isinstance(node, (ast.BoolOp, ast.IfExp)):
        parts = node.values if isinstance(node, ast.BoolOp) else [node.body, node.orelse]
        found = [words(part, function, tree, owners, seen) for part in parts]
        return None if None in found else set().union(*found)
    if not (isinstance(node, ast.Name) and function):
        return None
    if (function.name, node.id) in seen:
        return set()
    stores = [n for n in ast.walk(function) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store) and n.id == node.id]
    values = [(value, function) for n in ast.walk(function) if isinstance(n, ast.Assign) for value in assigned(n, node.id)]
    if len(values) != len(stores):
        return None
    parameters = [one.arg for one in function.args.args]
    if node.id in parameters:
        at = parameters.index(node.id)
        defaults = dict(zip(reversed(parameters), reversed(function.args.defaults)))
        for call in (n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == function.name):
            given = call.args[at] if at < len(call.args) else next((k.value for k in call.keywords if k.arg == node.id), defaults.get(node.id))
            values.append((given, owners.get(id(call))))
    found = [words(value, owner, tree, owners, seen | {(function.name, node.id)}) for value, owner in values]
    return None if not found or None in found else set().union(*found)


def checks(file, source):
    """The names of the checks in one file that can fail, and where a name can't be read."""
    tree = ast.parse(source)
    owners = {id(n): function for function in ast.walk(tree) if isinstance(function, ast.FunctionDef) for n in ast.walk(function)}
    names, unread = set(), []
    for call in (n for n in ast.walk(tree) if isinstance(n, ast.Call)):
        if getattr(call.func, "id", getattr(call.func, "attr", "")) != "Result":
            continue
        if len(call.args) > 1 and isinstance(call.args[1], ast.Constant) and call.args[1].value is True:
            continue
        found = words(call.args[0], owners.get(id(call)), tree, owners) if call.args else None
        if found:
            names |= found
        else:
            unread.append(f"{file}:{call.lineno}")
    return names, unread


def doctor_checks():
    names, unread = set(), []
    for path in [PLUGIN / "workshop/doctor.py", *sorted((PLUGIN / "workshop/features").glob("*.py"))]:
        found, lost = checks(path.name, path.read_text(encoding="utf-8"))
        names, unread = names | found, unread + lost
    return sorted(names), unread


def page():
    return PAGE.read_text(encoding="utf-8") if PAGE.exists() else ""


def entries(text, part):
    """Each `###` entry of one `##` part, as the names in its heading and the text under it."""
    body = next((one for one in re.split(r"^## ", text, flags=re.M) if one.partition("\n")[0] == part), "")
    found = (entry.partition("\n") for entry in re.split(r"^### ", body, flags=re.M)[1:])
    return [([name.strip() for name in head.replace("`", "").lower().split(",")], under) for head, _, under in found]


def listed(text, part):
    return {name for names, _ in entries(text, part) for name in names}


def missing(wanted, text, part):
    have = listed(text, part)
    return [name for name in wanted if name.lower() not in have]


def stale(known, text, part):
    return sorted(listed(text, part) - {name.lower() for name in known})


class Troubleshooting(unittest.TestCase):
    def test_every_stop_has_an_entry(self):
        self.assertEqual(missing(STOP_NAMES, page(), STOPS), [])

    def test_every_doctor_check_that_can_fail_has_an_entry(self):
        names, unread = doctor_checks()
        self.assertEqual(unread, [])
        self.assertGreater(len(names), 30)
        self.assertEqual(missing(names, page(), CHECKS), [])

    def test_no_entry_outlives_its_name(self):
        self.assertEqual(stale(STOP_NAMES, page(), STOPS), [])
        self.assertEqual(stale(doctor_checks()[0], page(), CHECKS), [])

    def test_each_entry_gives_a_command_to_run(self):
        found = entries(page(), STOPS) + entries(page(), CHECKS)
        self.assertGreater(len(found), 30)
        self.assertEqual([names for names, under in found if not re.search(r"`workshop [a-z]", under)], [])

    def test_every_workshop_command_on_the_page_exists(self):
        known = COMMANDS | features.gather("COMMANDS", COMMANDS, "__main__.py")
        said = {command for span in re.findall(r"`([^`\n]+)`", page()) for command in re.findall(r"\bworkshop ([a-z][a-z-]*)", span)}
        self.assertIn("retry", said)
        self.assertEqual(sorted(said - set(known)), [])

    def test_a_name_with_no_heading_is_reported(self):
        self.assertEqual(missing(["made up stop"], page(), STOPS), ["made up stop"])
        names, _ = checks("doctor.py", 'def f(name):\n    return Result(f"{name} made up", False)\n')
        self.assertEqual(missing(sorted(names), page(), CHECKS), ["made up"])
        self.assertEqual(missing(["CI"], "## Stops\n### `CIty`\n", STOPS), ["CI"])

    def test_an_empty_page_lists_every_name(self):
        self.assertEqual(missing(STOP_NAMES, "", STOPS), STOP_NAMES)

    def test_an_old_entry_is_reported(self):
        self.assertEqual(stale(STOP_NAMES, "## Stops\n### `gate`, `dropped code`\n", STOPS), ["dropped code"])

    def test_a_name_the_source_does_not_give_is_reported_with_its_line(self):
        for source in ("def f(all):\n    for name in all:\n        Result(name, False)\n", "def f(cfg):\n    name = cfg.title\n    Result(name, False)\n", "def f(name):\n\n    Result(name, False)\n", "\n\nResult(name=1)\n"):
            self.assertEqual(checks("x.py", source), (set(), ["x.py:3"]), source)

    def test_every_name_left_off_a_page_is_reported_and_no_other(self):
        draw = random.Random(668)
        for _ in range(300):
            kept = draw.sample(STOP_NAMES, draw.randrange(len(STOP_NAMES) + 1))
            written, at = "## Stops\n", 0
            while at < len(kept):
                group = [draw.choice((str.lower, str.upper, str))(name) for name in kept[at : at + draw.randint(1, 4)]]
                written += "### " + ", ".join(f"`{name}`" if draw.random() < 0.5 else name for name in group) + "\ntext\n"
                at += len(group)
            self.assertEqual(missing(STOP_NAMES, written, STOPS), [name for name in STOP_NAMES if name not in kept])

    def test_every_check_that_can_fail_is_collected_and_no_other(self):
        draw = random.Random(668)
        for _ in range(300):
            source, wanted = "def title_of(name, title='by default'):\n    Result(title, ok)\ntitle_of('x')\ntitle_of('x', 'by caller')\n", {"by default", "by caller"}
            for at in range(draw.randint(1, 6)):
                ok = draw.choice(("True", "False", "ok", "1", "not bad", "a == b"))
                title = draw.choice((f'"c{at}"', f'f"{{name}} c{at}"', f'f"c{at} {{name}}"', "title"))
                body = f"    title = f'{{name}} c{at}'\n    Result(title, {ok})\n" if title == "title" else f"    Result({title}, {ok})\n"
                source += f"def f{at}(name):\n{body}"
                wanted |= {f"c{at}"} if ok != "True" else set()
            self.assertEqual(checks("x.py", source), (wanted, []), source)


if __name__ == "__main__":
    unittest.main()

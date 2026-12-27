import isolation  # noqa: F401
import contextlib
import re
import tomllib
import unittest
from pathlib import Path

from test_config_examples import REFERENCE, key_faults, key_paths, known_keys
from workshop import features
from workshop.__main__ import COMMANDS, forms, full_usage
from workshop.share import FIELDS

HOW_TO = Path(__file__).resolve().parents[3] / "docs/how-to"
PAGES = {name: (HOW_TO / name).read_text(encoding="utf-8") for name in ("prepare-a-work-item.md", "split-and-stack.md")}
FENCE = re.compile(r"^ *```(\w*)\n(.*?)^ *```$", re.MULTILINE | re.DOTALL)
SPAN = re.compile(r"`([^`\n]+)`")
COMMAND = re.compile(r"(?<![\w/.-])workshop +([^\s<]\S*)(.*)")


def usage_flags():
    """Each command workshop has, with the flags its usage lines give it."""
    found = {}
    for form in forms(full_usage(features.gather("COMMANDS", COMMANDS, "__main__.py"))):
        found.setdefault(form.split()[0], set()).update(re.findall(r"--[\w-]+", form))
    return found


def command_faults(name, page, commands):
    """Checks each `workshop` command in a code span or in a code block that isn't TOML."""
    code = SPAN.findall(FENCE.sub("", page)) + [line for language, block in FENCE.findall(page) if language != "toml" for line in block.splitlines()]
    faults = []
    for command, rest in (found.groups() for line in code if (found := COMMAND.search(line))):
        if command not in commands:
            faults.append(f"{name}: workshop has no command {command}")
            continue
        flags = re.findall(r"(?<!\S)--[\w-]+", re.sub(r'"[^"]*"', "", rest).split(" #")[0])
        faults += [f"{name}: workshop {command} takes no {flag}" for flag in flags if flag not in commands[command]]
    return faults


def setting_faults(name, page, known):
    """Each setting on the page must be a real one.

    A TOML block gives each key its table. A key in a code span, such as `a_b`, must be one a block sets.
    """
    faults, shown = [], set()
    for language, block in FENCE.findall(page):
        if language == "toml":
            faults += key_faults(name, block, known)
            with contextlib.suppress(tomllib.TOMLDecodeError):  # key_faults has said so
                shown.update(key_paths(tomllib.loads(block)))
    for span in SPAN.findall(FENCE.sub("", page)):
        if table := re.fullmatch(r"\[([^\]]+)\](?: +(\w+))?", span):
            path = tuple(table[1].split("."))
            path = ("repos", "*", *path[2:]) if path[0] == "repos" else path
            if (*path, *filter(None, [table[2]])) not in known:
                faults.append(f"{name}: {span} isn't in config.example.toml")
        elif (found := re.fullmatch(r"(\w+) *=.*|([a-z]+(?:_[a-z]+)+|\w+(?:\.\w+)+)", span)) and span not in FIELDS and not span.endswith((".md", ".toml")):
            path = tuple((found[1] or found[2]).split("."))
            if not any(key[-len(path) :] == path for key in shown):
                faults.append(f"{name}: {span} isn't a key in a TOML block on the page")
    return faults


class Guides(unittest.TestCase):
    COMMANDS = usage_flags()
    KNOWN = known_keys(REFERENCE)

    def test_each_command_and_flag_is_one_workshop_has(self):
        self.assertEqual([fault for name, page in PAGES.items() for fault in command_faults(name, page, self.COMMANDS)], [])

    def test_each_config_key_is_in_the_example_config_under_its_table(self):
        self.assertEqual([fault for name, page in PAGES.items() for fault in setting_faults(name, page, self.KNOWN)], [])

    def test_a_made_up_command_or_flag_fails(self):
        for name, old, new, said in (
            ("split-and-stack.md", "workshop retry", "workshop restack", "workshop has no command restack"),
            ("split-and-stack.md", "workshop tick", "workshop restack", "workshop has no command restack"),
            ("prepare-a-work-item.md", "--low-risk", "--tiny-risk", "workshop prepare takes no --tiny-risk"),
        ):
            with self.subTest(old=old):
                self.assertIn(old, PAGES[name])
                self.assertIn(f"{name}: {said}", command_faults(name, PAGES[name].replace(old, new), self.COMMANDS))

    def test_a_misspelt_or_misplaced_key_fails(self):
        for name, old, new, said in (
            ("split-and-stack.md", "stack = true\n", "stak = true\n", "repos.*.stak isn't in config.example.toml"),
            ("split-and-stack.md", "`stack = true`", "`stak = true`", "stak = true isn't a key in a TOML block on the page"),
            ("split-and-stack.md", "[repos.my-app]\nstack", "[repos.my-app.commands]\nstack", "repos.*.commands.stack isn't in config.example.toml"),
            ("prepare-a-work-item.md", "`needs_labels`", "`need_labels`", "need_labels isn't a key in a TOML block on the page"),
            ("prepare-a-work-item.md", "`without_me.queue`", "`without_me.queued`", "without_me.queued isn't a key in a TOML block on the page"),
        ):
            with self.subTest(new=new):
                self.assertIn(old, PAGES[name])
                self.assertIn(f"{name}: {said}", setting_faults(name, PAGES[name].replace(old, new), self.KNOWN))


if __name__ == "__main__":
    unittest.main()

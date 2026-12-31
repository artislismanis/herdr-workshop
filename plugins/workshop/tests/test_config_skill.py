"""The workshop-config skill names every Jira move and repo command there is."""
import isolation  # noqa: F401
import random
import re
import unittest

from test_skill_evals import REPO
from workshop.sources import WORK_ITEM_MOVES

SKILL = REPO / "claude/skills/workshop-config/SKILL.md"
EXAMPLE = REPO / "plugins/workshop/config.example.toml"


def keys(example: str, table: str) -> list[str]:
    """Each key, commented or not, of each table whose header ends in `table`."""
    blocks = re.findall(rf"^(?:# )?\[(?:[\w.-]+\.)?{re.escape(table)}\][^\n]*\n((?:[^\n]+\n)*)", example, re.M)
    return [key for block in blocks for key in re.findall(r"^(?:# )?(\w+) = ", block, re.M)]


def listed_moves(skill: str) -> set[str]:
    [sentence] = re.findall(r"^- \*\*`\[jira\.moves\]`\*\*: the Jira status for each move: ([^.]+)\.", skill, re.M)
    return set(re.findall(r"`(\w+)`", sentence))


def unnamed(example: str, skill: str) -> list[str]:
    """Each Jira move and repo command of the example config that the skill doesn't name."""
    moves = [move for move in keys(example, "jira.moves") if move not in listed_moves(skill)]
    commands = [name for name in keys(example, "commands") if not re.search(rf"commands(?:\] |\.){name}\b", skill)]
    return sorted({*moves, *commands})


class ConfigSkill(unittest.TestCase):
    def test_it_lists_every_jira_move(self):
        self.assertEqual(listed_moves(SKILL.read_text(encoding="utf-8")), {*WORK_ITEM_MOVES, "designed"})

    def test_it_names_each_move_and_command_of_the_example_config(self):
        example = EXAMPLE.read_text(encoding="utf-8")
        self.assertIn("done", keys(example, "jira.moves"))
        self.assertIn("ci_status", keys(example, "commands"))
        self.assertEqual(unnamed(example, SKILL.read_text(encoding="utf-8")), [])

    def test_a_move_or_command_the_skill_leaves_out_is_found(self):
        chance = random.Random(1462)
        for round_ in range(100):
            moves = chance.sample([f"move_{n}" for n in range(20)], chance.randrange(1, 8))
            commands = chance.sample([f"run_{n}" for n in range(20)], chance.randrange(1, 8))
            named_moves = chance.sample(moves, chance.randrange(1, len(moves) + 1))
            named_commands = chance.sample(commands, chance.randrange(len(commands) + 1))
            example = "".join(["# [jira.moves]\n", *(f'# {move} = "x"\n' for move in moves), "\n",
                               "# [repos.app.commands]\n", *(f'{chance.choice(("", "# "))}{name} = "x"\n' for name in commands), "\n"])
            skill = "".join([f"- **`[jira.moves]`**: the Jira status for each move: {', '.join(f'`{move}`' for move in named_moves)}.\n",
                             *(chance.choice((f"`commands.{name}`\n", f"`[repos.<name>.commands] {name}`\n")) for name in named_commands)])
            with self.subTest(round=round_):
                self.assertEqual(unnamed(example, skill), sorted({*moves, *commands} - {*named_moves, *named_commands}))

    def test_it_offers_the_test_command(self):
        [row] = re.findall(r"^\| `\[repos\.<name>\.commands\] test` \|.*$", SKILL.read_text(encoding="utf-8"), re.M)
        self.assertIn("$TEST", row)


if __name__ == "__main__":
    unittest.main()

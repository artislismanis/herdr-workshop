"""The pieces of each split test in test_stops.py run the cases of one loop with no pieces."""
import isolation  # noqa: F401
import functools
import itertools
import random
import types
import unittest
from unittest import mock

import test_stops
from workshop import stops
from workshop.pipeline import load

PIPELINES, TERMINAL = test_stops.PIPELINES, test_stops.TERMINAL
steps_of = functools.cache(load)

class Fake:
    """A fake `Table` and engine. It keeps each command and the state it ran at."""

    def __init__(self, salt):
        self.salt, self.ran, self.state = salt, [], None
        self.engine = types.SimpleNamespace(store=types.SimpleNamespace(find=lambda key: None))

    def walked(self, pipeline, step, status, **fields):
        self.state = (pipeline, step, status, tuple(sorted(fields.items())))
        return types.SimpleNamespace(at=self.state[:3], **fields)

    def some(self, *of):
        dice = random.Random(repr((self.salt, *of)))
        return [command for command in ("retry", "override", "send-to tasks", "send-to build", "send-to qa") if dice.random() < 0.6]

    def took(self, engine, run):
        return self.some(run.at, sorted((name, value) for name, value in vars(run).items() if name != "at"))

    def named(self, run):
        return self.some(run.at)

    def run_main(self, *argv, **who):
        self.ran.append((self.state, argv))
        return 0, "", ""

    for _name in ("drawn", "each_named_command_works", "each_old_command_works", "subTest"):
        locals()[_name] = getattr(test_stops.Table, _name)

    assertTrue = assertEqual = assertNotEqual = assertGreater = lambda self, *args: None
    _outcome = None


def old_named(fake):
    """The loop over named commands, with no pieces."""
    sent = {"retry": ["Go on"], "override": ["Fine"], "send-to": ["Do it again"]}
    for pipeline in PIPELINES:
        ids = [one["id"] for one in steps_of(pipeline)["steps"]]
        for step, status, merged, code in itertools.product([*ids, ""], ("stop", "wait"), ("", "them"), ("", "question")):
            state = (pipeline, step, status, {"merged_by": merged, "reason_code": code})
            for command in fake.named(fake.walked(*state[:3], **state[3])):
                fake.walked(*state[:3], **state[3])
                name, _, to = command.partition(" ")
                fake.run_main(name, "repo/DE-1", *filter(None, [to]), *sent[name], **TERMINAL)


def old_drawn(fake):
    """The loop over the 500 drawn turns, with no pieces."""
    dice = random.Random(1257)
    for turn in range(500):
        pipeline = dice.choice(PIPELINES)
        step, status = dice.choice([*(one["id"] for one in steps_of(pipeline)["steps"]), ""]), dice.choice(("stop", "stop", "wait"))
        fields = {
            "reason_code": dice.choice(("question", "question", "", "unknown", "budget", "rounds", "broken", "changed")), "reason": dice.choice(list(filter(None, test_stops.TEXTS))),
            "over_budget": dice.random() < 0.15, "found_late": dice.random() < 0.05, "edit_digest": dice.choice(("", "", "", "abc")), "merged_by": dice.choice(("", "", "", "them")),
            "pr": dice.choice(("", "https://github.com/o/r/pull/9")),
        }
        state = (pipeline, step, status, fields)
        worked = fake.took(None, fake.walked(*state[:3], **fields))
        for name in ("retry", "override", "send-to"):
            if not (commands := [one for one in worked if one.partition(" ")[0] == name]):
                continue
            command, _ = dice.choice(commands), fake.walked(*state[:3], **fields)
            fake.run_main(*test_stops.spell(command, "repo/DE-1", "Go on"), **TERMINAL)


class Pieces(unittest.TestCase):
    def test_the_pieces_run_the_cases_of_the_whole_test_whatever_works_at_a_stop(self):
        for salt in range(10):
            for old, new in ((old_named, "each_named_command_works"), (old_drawn, "each_old_command_works")):
                with self.subTest(salt=salt, test=new):
                    before, after = Fake(salt), Fake(salt)
                    old(before)
                    with mock.patch.object(test_stops, "took", after.took), mock.patch.object(test_stops, "load", steps_of), mock.patch.object(stops, "kind", lambda run: stops.FAILURE), mock.patch.object(stops, "takes", lambda engine, run: ("retry",)):
                        for piece in range(test_stops.PIECES):
                            getattr(after, new)(piece)
                    self.assertTrue(before.ran)
                    self.assertEqual(sorted(map(repr, after.ran)), sorted(map(repr, before.ran)))


if __name__ == "__main__":
    unittest.main()

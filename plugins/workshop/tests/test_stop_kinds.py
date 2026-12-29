import isolation  # noqa: F401
import ast
import tomllib
import unittest
from pathlib import Path

from test_events import sources
from workshop.engine_base import Stop
from workshop.features.protected_edit import STUCK
from workshop.guard import Change, check, edited, opened
from workshop.learn import _kind

PLUGIN = Path(__file__).resolve().parent.parent
CLI_ONLY = {"launch.py", "__main__.py"}  # their refusals reach the command line and never stop a run
OWN_CLASSES = [kind.__name__ for kind in Stop.__subclasses__()]
PLACE = {**dict.fromkeys(OWN_CLASSES, 0), "Stop": 0, "_stop_run": 1, "_stopped": 2}  # where the reason sits among the arguments
PASSED_ON = {"str(stop)", "reason"}  # a reason raised elsewhere, which is checked there
GUARDED = [opened("eve", [], [], "ai"), edited([Change("2026-01-02T00:00:00Z", "Eve Low (eve)")], ["2026-01-01T00:00:00Z"], "ai"), check([Change("2026-01-02T00:00:00Z", "eve")], "me", [])]
DYNAMIC = {
    "died": ["The proof's base run ended without a readable exit code, as after a restart of the machine, so it says nothing about the test. Retry to run it again."],
    'f"{died}{lost': ["The proof's base run ended without a readable exit code, as after a restart of the machine, so it says nothing about the test. Retry to run it again.\n\nThese files changed while the base's were laid: x."],
    'f"{died} Workshop': ["The proof's base run ended without a readable exit code, as after a restart of the machine, so it says nothing about the test. Retry to run it again. Workshop couldn't check whether it changed files, which would land in the PR: x"],
    'f"preflight process died without an exit code{also': ["preflight process died without an exit code and changed files, which would land in the PR, so qa never ran. See r."],
    "self._prompt_failed(": ["build failed: x", "build failed: x. The agent sits at the auto-mode settings dialog. Press esc in its pane, then retry.", "build failed: x. The agent sits at the offer to teach auto mode. Press esc in its pane, then retry.", "build failed: x. The pane shows: y"],
    "str(found)": ["The clone at /c has a tag named `origin/main`, which git reads in place of the branch on origin. Workshop leaves it for you."],
    "str(missing)": ["no prompt called x: put one in y"],
    "why": ["build left hidden tests that can't be used: x", "build left a report that can't be used: x See r."],
    "gone": ["The PR for 1 below it is closed, so this branch has nothing to sit on. Drop it, or move it onto the base by hand."],
    "again": ["Moving onto 1 hit a conflict again. Run git rebase --onto 1 1 in 1."],
    "spent": ["watch: three pushes haven't settled CI. See r."],
    "self._three_pushes": ["watch: three pushes haven't settled CI, so workshop won't push a fourth. See r."],
    'f"{before}{why} `{way}': ["You stopped it at build with a note. `x` sets it going again.", "Done line 1 is saved, but the run couldn't go back to acceptance-tests: y. `x` sets it going again."],
    '" ".join(said)': ["build changed lockfiles: x.", "build is read-only but changed files. Look in w.", "build left processes running. Stop them, then retry: x"],
    'f"{named} Drop': ["You approved proposal 1, x, but its rework isn't backed: y. Drop the sweep, or put it back."],
    'f"{stop}\\n\\n': ["The proof's base run can't be trusted.\n\nThe worktree still holds the base's files."],
    'f"{reason}\\n\\n': ["The proof's hidden-1 run changed files.\n\nEach of these done lines failed", "proof failed: x\n\nEach of these done lines failed"],
    "f\"{step['id']} {what}": ["build process died without an exit code. See r.", "build ran past its time limit. See r."],
    'f"{run.key}: {reason}"': [f"DE-1: {reason}" for reason in GUARDED],
    "STUCK.format(": [STUCK.format(why="x")],
    "said_so + kept": ["The fresh read of this run advises to go on. Its report is r.", "The fresh read of this run failed, so there is no advice: x."],
}


def constants(tree: ast.Module) -> dict[str, str]:
    return {t.id: n.value.value for n in tree.body if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str) for t in n.targets if isinstance(t, ast.Name)}


def sample(node: ast.expr, known: dict[str, str]) -> str | None:
    """A reason as the code builds it, with 1 for each value it fills in, or None where it can't be read from the source."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        parts = [sample(v, known) for v in node.values]
        return None if None in parts else "".join(parts)
    if isinstance(node, ast.FormattedValue):
        return known.get(node.value.id, "1") if isinstance(node.value, ast.Name) else "1"
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = sample(node.left, known), sample(node.right, known)
        return None if left is None or right is None else left + right
    if isinstance(node, ast.IfExp):
        return sample(node.body, known)
    return None


def stop_reasons() -> list[str]:
    """The `stop` text of each rule in the steps file."""
    steps = tomllib.loads((PLUGIN / "steps.toml").read_text(encoding="utf-8"))["step"]
    return [rule["stop"] for step in steps.values() for rule in step.get("then", {}).values() if "stop" in rule]


def reasons() -> list[tuple[str, str]]:
    """Each reason the code stops a run for, as (where, text), from `Stop(...)`, `_stop_run(...)` and `_stopped(...)`."""
    shared = {name: text for file in ("reason_codes", "engine_base") for name, text in constants(ast.parse((PLUGIN / f"workshop/{file}.py").read_text(encoding="utf-8"))).items()}
    found = []
    for path in sources():
        if path.name in CLI_ONLY:
            continue
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        known = shared | constants(tree)
        starts = {id(n) for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) and f.name == "start" and path.name == "engine.py" for n in ast.walk(f)}
        for call in (n for n in ast.walk(tree) if isinstance(n, ast.Call) and id(n) not in starts):
            name = call.func.id if isinstance(call.func, ast.Name) else call.func.attr if isinstance(call.func, ast.Attribute) else ""
            if name not in PLACE or len(call.args) <= PLACE[name]:
                continue
            arg = call.args[PLACE[name]]
            where, shown = f"{path.name}:{call.lineno}", ast.get_source_segment(source, arg)
            if shown in PASSED_ON:
                continue
            if "rule['stop']" in shown:
                found += [(where, f"{reason} 1") for reason in stop_reasons()]
                continue
            given = [one for key, ones in DYNAMIC.items() if shown.startswith(key) for one in ones]
            text = sample(arg, known)
            found += [(where, one) for one in given] if given else [(where, text if text is not None else f"no sample for {shown}")]
    return found


class StopKinds(unittest.TestCase):
    def test_every_reason_the_engine_stops_for_has_a_kind(self):
        found = reasons()
        self.assertGreater(len(found), 80)
        self.assertEqual([(where, text[:60]) for where, text in found if _kind(text) == "other"], [])

    def test_a_stop_raised_through_a_class_of_its_own_is_read_too(self):
        self.assertIn("NeedsYes", OWN_CLASSES)
        found = [text for where, text in reasons() if where.startswith("work_item_copy.py")]
        self.assertEqual([_kind(text) for text in found], ["safety"] * len(GUARDED))

    def test_the_reasons_of_each_group_get_their_kind(self):
        groups = {
            "round cap": ["build sent 3 bad diffs for protected files. The last one: It holds no diff."],
            "setup": [STUCK.format(why="its record of that diff has changed"), "Set git user.name and user.email first: the agents and workshop commit with them.", "/w has gone, and b with it, so its commits are lost.", "workshop/7 holds no work, and workshop can't make it afresh: it's checked out in /c"],
            "commit refused": ["origin/main isn't merged into this branch, so nothing was committed or pushed."],
            "push refused": ["Someone else pushed to b, so workshop won't replace it. Look before going on."],
            "report": ["build finished without writing build.md.", "qa gave no valid verdict.", "ai-review has no readable `## Findings` section, so its verdict isn't acted on."],
            "tool error": ["open-pr failed: HTTP 502", "Attaching r.md to 1 failed: x. Retry posts it again."],
            "login": ["login: preflight failed, so qa didn't run. See r."],
            "command died": ["preflight process died without an exit code, so qa never ran."],
            "question": [f"The {word} needs clarifying: which one?" for word in ("work item", "issue")],  # the log keeps the word of its day
        }
        for kind, texts in groups.items():
            for text in texts:
                self.assertEqual(_kind(text), kind, text)

    def test_a_reason_nobody_foresaw_stays_other(self):
        self.assertEqual(_kind("Something no one wrote a kind for."), "other")


if __name__ == "__main__":
    unittest.main()

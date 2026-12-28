"""The gate brief numbers no heading with no step under it: features/question_guard.md."""

import isolation  # noqa: F401
import random
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.gate_background import release_steps  # noqa: E402

LIVE = "- Live check: `docs/check.md` on `scratch`, $5"
EMPTY = ("", "None.", "- None.", "N/A", "Nothing", "No", "- n/a")


def brief(build, release="", passed=False):
    with tempfile.TemporaryDirectory() as found:
        folder = Path(found)
        (folder / "build.md").write_text(build, encoding="utf-8")
        (folder / "release.md").write_text(f"# Release steps\n\n{release or '- Tell the team.'}\n", encoding="utf-8")
        if passed:
            (folder / "live-check.md").write_text("VERDICT: PASS\n", encoding="utf-8")
        return release_steps(SimpleNamespace(pr=""), folder)


def numbered(*steps):
    return [f"Release step {number}: {step}" for number, step in enumerate(steps, 1)]


class EmptyHeadings(unittest.TestCase):
    def test_a_heading_over_no_step_is_left_out(self):
        for body in (*EMPTY, "  None.", "### Deeper\nNone.", "```\n```"):
            with self.subTest(body):
                self.assertEqual(brief(f"## Release steps\n### On preprod\n{body}\n### On prod\n- Restart it.\n"), numbered("On prod", "Restart it.", "Tell the team."))

    def test_a_heading_with_a_real_step_below_it_is_kept(self):
        for body, steps in (
            ("#### Deeper\n- Restart it.", ["On prod", "Deeper", "Restart it."]),
            ("```\nmake it\n```", ["On prod make it"]),
            ("| Step |\n|---|\n| flush |", ["On prod", "| Step |", "| flush |"]),
        ):
            with self.subTest(body):
                self.assertEqual(brief(f"## Release steps\n### On prod\n{body}\n"), numbered(*steps, "Tell the team."))

    def test_a_heading_over_a_passed_live_check_is_no_step(self):
        self.assertEqual(
            brief(f"## Release steps\n### On prod\n{LIVE}\n", passed=True),
            ["Release steps: the report of the build lists a live check alone, and it passed.", "Release step 1: Tell the team."],
        )

    def test_empty_headings_alone_are_never_quoted(self):
        for build, said in (
            ("## Release steps\n### On preprod\n### On prod\n", "has nothing under that heading"),
            ("## Release steps\n### On preprod\nNone.\n", "says only `None.`"),
        ):
            with self.subTest(build):
                self.assertEqual(brief(build), [f"Release steps: the report of the build {said}.", "Release step 1: Tell the team."])

    def test_a_heading_takes_no_step_from_a_second_section(self):
        self.assertEqual(brief("## Release steps\n### On preprod\n## Next\n## Release steps\n- Restart it.\n"), numbered("Restart it.", "Tell the team."))

    def test_a_heading_only_the_list_has_a_step_under_is_still_listed(self):
        self.assertEqual(brief("## Release steps\n### On prod\nNone.\n", "### On prod\n- Refresh it."), ["Release steps: the report of the build says only `None.`.", *numbered("On prod", "Refresh it.")])

    def test_a_heading_over_none_in_the_build_and_repeats_in_the_list_is_left_out(self):
        self.assertEqual(brief("## Release steps\n- Restart it.\n### On preprod\nNone.\n", "### On preprod\n- Restart it."), numbered("Restart it."))

    def test_a_heading_only_the_list_has_over_repeats_is_left_out(self):
        self.assertEqual(brief("## Release steps\n- Restart it.\n", "### On prod\n- Restart it."), numbered("Restart it."))

    def test_a_heading_over_a_new_step_stays_past_a_subheading_listed_already(self):
        self.assertEqual(
            brief("## Release steps\n#### Web\n- Restart it.\n", "### On prod\n#### Web\n- Refresh it."),
            numbered("Web", "Restart it.", "On prod", "Refresh it."),
        )

    def test_text_under_a_heading_of_the_list_is_kept(self):
        self.assertEqual(brief("## Release steps\n- Restart it.\n", "### On prod\n  At night.\n- Restart it."), numbered("Restart it.", "On prod At night."))

    def test_each_numbered_heading_of_the_list_has_a_listed_step_under_it(self):
        build = "## Release steps\n### Known\n- Again.\n#### Empty\nNone.\n"
        for seed in range(300):
            pick = random.Random(seed)
            parts = [(pick.randint(3, 5), pick.choice(("Known", "Empty", f"Part {n}")), pick.choice(("new", "again", "note", "none"))) for n in range(pick.randint(1, 8))]
            lines, wanted = [], []
            for number, (level, name, kind) in enumerate(parts):
                body = {"new": [f"- Run {number}."], "again": ["- Again."], "note": [f"  Note {number}."], "none": []}[kind]
                lines += [f"{'#' * level} {name}", *body]
                below = [kind]
                for deeper, _, other in parts[number + 1 :]:
                    if deeper <= level:
                        break
                    below.append(other)
                if kind == "note":
                    wanted.append(f"{name} Note {number}.")
                elif set(below) & {"new", "note"}:
                    wanted += [name] * (name != "Known") + [f"Run {number}."] * (kind == "new")
            with self.subTest(seed=seed, release=lines):
                self.assertEqual(brief(build, "\n".join(lines)), numbered("Known", "Again.", *wanted))

    def test_only_headings_with_a_real_step_below_are_numbered(self):
        for seed in range(300):
            pick = random.Random(seed)
            parts = [(pick.randint(3, 5), pick.choice(("empty", "step", "code", "table", "live"))) for _ in range(pick.randint(1, 8))]
            lines, wanted = ["## Release steps"], []
            for number, (level, kind) in enumerate(parts):
                body = {"empty": pick.choice(EMPTY), "step": f"- Run {number}.", "code": f"```\nmake {number}\n```", "table": f"| Job {number} |", "live": LIVE}[kind]
                lines += [f"{'#' * level} Part {number}", body]
                below = [kind]
                for deeper, other in parts[number + 1 :]:
                    if deeper <= level:
                        break
                    below.append(other)
                if kind == "code":
                    wanted.append(f"Part {number} make {number}")
                elif set(below) & {"step", "code", "table"}:
                    wanted += [f"Part {number}", *{"step": [f"Run {number}."], "table": [body]}.get(kind, [])]
            with self.subTest(seed=seed, build=lines):
                said = brief("\n".join(lines) + "\n", passed=True)
                self.assertEqual([line for line in said if line.startswith("Release step ")], numbered(*wanted, "Tell the team."))


if __name__ == "__main__":
    unittest.main()

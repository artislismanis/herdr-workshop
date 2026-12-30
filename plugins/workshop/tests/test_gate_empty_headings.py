"""The headings in the gate brief, and which steps of the list they make a repeat: features/question_guard.md."""

import isolation  # noqa: F401
import random
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_after_merge import _steps_by_heading  # noqa: E402
from workshop.gate_background import release_steps  # noqa: E402
from workshop.review import sections  # noqa: E402

LIVE = "- Live check: `docs/check.md` on `scratch`, $5"
EMPTY = ("", "None.", "- None.", "N/A", "Nothing", "No", "- n/a")
TOPS, SUBS, SAID = ("On prod", "On preprod"), ("Database", "Web"), ("Run it.", "Clear it.")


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


def listed(build):
    """The `release.md` text that workshop writes for the release sections of `build`."""
    return "\n".join(_steps_by_heading(sections(build, "release steps", blanks=True)))


def random_section(pick, headless=SAID):
    """The lines of a release section, and each of its steps with the headings over it."""
    lines, steps = [], []
    top = pick.randint(3, 4)
    deep = top + pick.randint(1, 2)

    def some(under, said):
        for step in pick.sample(said, pick.randint(0, len(said))):
            lines.append(f"- {step}")
            steps.append((under, step))

    some((), headless)
    for _ in range(pick.randint(0, 3)):
        name = pick.choice(TOPS)
        lines.append(f"{'#' * top} {name}")
        some((name,), SAID)
        for sub in pick.sample(SUBS, pick.randint(0, 2)):
            lines.append(f"{'#' * deep} {sub}")
            some((name, sub), SAID)
    return lines, steps


def placed(said):
    """Each step of a brief with the headings over it, for the names `random_section` uses."""
    under, found = (), set()
    for line in said:
        text = line.partition(": ")[2]
        if text in TOPS:
            under = (text,)
        elif text in SUBS:
            under = (*under[:1], text)
        elif text == "More release steps":
            under = ()
        else:
            found.add((under, text))
    return found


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

    def test_a_step_under_a_heading_with_none_in_the_build_is_listed(self):
        self.assertEqual(brief("## Release steps\n- Restart it.\n### On preprod\nNone.\n", "### On preprod\n- Restart it."), numbered("Restart it.", "On preprod", "Restart it."))

    def test_a_step_the_build_has_under_no_heading_is_listed_under_its_own(self):
        self.assertEqual(brief("## Release steps\n- Restart it.\n", "### On prod\n- Restart it."), numbered("Restart it.", "On prod", "Restart it."))

    def test_a_new_step_keeps_a_heading_and_a_subheading_listed_already(self):
        self.assertEqual(
            brief("## Release steps\n#### Web\n- Restart it.\n", "### On prod\n#### Web\n- Refresh it."),
            numbered("Web", "Restart it.", "On prod", "Web", "Refresh it."),
        )

    def test_text_under_a_heading_of_the_list_is_kept(self):
        self.assertEqual(brief("## Release steps\n- Restart it.\n", "### On prod\n  At night.\n- Restart it."), numbered("Restart it.", "On prod At night.", "Restart it."))

    def test_each_numbered_heading_of_the_list_has_a_listed_step_under_it(self):
        build = "## Release steps\n### Known\n- Again.\n#### Empty\nNone.\n"
        for seed in range(300):
            pick = random.Random(seed)
            parts = [(pick.randint(3, 5), pick.choice(("Known", "Empty", f"Part {n}")), pick.choice(("new", "again", "note", "none"))) for n in range(pick.randint(1, 8))]
            lines, wanted, above, new = [], [], [], []
            for level, name, kind in parts:
                above = [one for one in above if one[0] < level] + [(level, name)]
                new.append(kind in ("new", "note") or kind == "again" and [one for _, one in above] != ["Known"])
            for number, (level, name, kind) in enumerate(parts):
                body = {"new": [f"- Run {number}."], "again": ["- Again."], "note": [f"  Note {number}."], "none": []}[kind]
                lines += [f"{'#' * level} {name}", *body]
                below = [new[number]]
                for (deeper, _, _), other in zip(parts[number + 1 :], new[number + 1 :]):
                    if deeper <= level:
                        break
                    below.append(other)
                if kind == "note":
                    wanted.append(f"{name} Note {number}.")
                elif any(below):
                    wanted += [name, *[f"Run {number}."] * (kind == "new"), *["Again."] * (kind == "again" and new[number])]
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


class RepeatByHeading(unittest.TestCase):
    def test_a_step_under_two_headings_reaches_the_brief_for_both(self):
        release = listed("## Release steps\n### On preprod\n- Restart it.\n### On prod\n- Restart it.\n")
        self.assertEqual(release.count("- Restart it."), 2)
        self.assertEqual(brief("## Release steps\n### On prod\n- Restart it.\n", release), numbered("On prod", "Restart it.", "On preprod", "Restart it."))

    def test_a_subheading_of_two_parents_is_two_places(self):
        self.assertEqual(
            brief("## Release steps\n### On prod\n#### Database\n- Run it.\n", "### On preprod\n#### Database\n- Run it."),
            numbered("On prod", "Database", "Run it.", "On preprod", "Database", "Run it."),
        )

    def test_a_heading_given_before_stays_over_a_new_step(self):
        build = "## Release steps\n### On prod\n- Restart it.\n### On preprod\n- Restart it.\n"
        self.assertEqual(brief(build, "### On prod\n- Clear it."), numbered("On prod", "Restart it.", "On preprod", "Restart it.", "On prod", "Clear it."))

    def test_only_the_words_of_the_headings_make_a_place(self):
        build = "## Release steps\n### On prod\n- Restart it.\n"
        for release in (
            "## On prod\n- Restart it.",
            "##### On prod\n* Restart it.",
            "### On prod\n  Restart it.",
            "## More release steps\n### On prod\n- Restart it.",
            "### On prod\n- Restart it.\n## More release steps\n- Restart it.",
            "#\n- Restart it.",
        ):
            with self.subTest(release):
                self.assertEqual(brief(build, release), numbered("On prod", "Restart it."))
        for name in ("On Prod", "On prod now"):
            with self.subTest(name):
                self.assertEqual(brief(build, f"### {name}\n- Restart it."), numbered("On prod", "Restart it.", name, "Restart it."))

    def test_the_list_keeps_its_headings_where_the_build_says_nothing(self):
        for build in ("", "## What\nA fix.\n"):
            with self.subTest(build):
                said = brief(build, "### On prod\n- Restart it.")
                self.assertEqual([line for line in said if line.startswith("Release step ")], numbered("On prod", "Restart it."))

    def test_each_step_of_a_random_list_is_under_its_headings_on_every_read(self):
        for seed in range(500):
            pick = random.Random(seed)
            build, _ = random_section(pick)
            release, wanted = random_section(pick, ("Tell them.",))
            if pick.random() < 0.5:
                more, after = random_section(pick, ("Tell them.",))
                release, wanted = [*release, "## More release steps", *more], wanted + after
            with self.subTest(seed=seed, build=build, release=release), tempfile.TemporaryDirectory() as found:
                folder = Path(found)
                (folder / "build.md").write_text("\n".join(["## Release steps", *build]), encoding="utf-8")
                (folder / "release.md").write_text("\n".join(["# Release steps", "", *release]), encoding="utf-8")
                said = release_steps(SimpleNamespace(pr=""), folder)
                self.assertEqual(release_steps(SimpleNamespace(pr=""), folder), said)
                brief_has = placed(said)
                self.assertEqual([(under, step) for under, step in wanted if under and (under, step) not in brief_has], [])

    def test_a_list_with_the_steps_of_the_build_adds_no_line(self):
        for seed in range(500):
            pick = random.Random(seed)
            parts = [random_section(pick)[0] for _ in range(pick.randint(1, 3))]
            build = "".join("\n".join(["## Release steps", *part, ""]) for part in parts)
            alone = brief(build, "<!-- none -->")
            for release in (listed(build), "\n".join(parts[0])):
                with self.subTest(seed=seed, build=build, release=release):
                    self.assertEqual(brief(build, release or "<!-- none -->"), alone)


if __name__ == "__main__":
    unittest.main()

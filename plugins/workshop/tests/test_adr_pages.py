"""The ADR page workshop writes and reads: its frontmatter, its index line and the old format beside it."""

import isolation  # noqa: F401
import random
import re
import sys
import tempfile
import unittest
from fnmatch import fnmatchcase
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import adr  # noqa: E402

PIECES = ['"', "'", ":", ": ", " #", "#", "[", "]", "{", "}", "\\", "\\n", "*", "&", "!", "|", ">", "%", "@", "`", "-", "- ", "---", "~", "null", "a", "Zed", "ķēde", "данные", "数据", "🙂", "\x7f", "\ufeff", " "]


def block(title="Keep it", paths="src/a.py", decision="one file."):
    return f"# {title}\nPaths: {paths}\nContext: it drifted.\nDecision: {decision}\nAlternatives: none.\nConsequences: few.\n"


def record(**adrs):
    return {"terms": {}, "adrs": {name.replace("_", "-"): body for name, body in adrs.items()}, "was": {}}


def page(front):
    return f"---\n{front}\n---\n\nContext: x.\n"


class Pages(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp())
        self.folder = self.work / adr.ADRS

    def files(self):
        return {str(path.relative_to(self.work)): path.read_bytes() for path in self.work.rglob("*") if path.is_file()}

    def put(self, path, text):
        (self.work / path).parent.mkdir(parents=True, exist_ok=True)
        (self.work / path).write_text(text, encoding="utf-8")

    def test_title_description_and_paths_read_back_and_a_second_write_changes_nothing(self):
        pick = random.Random(619)

        def text():
            return "".join(pick.choices(PIECES, k=pick.randint(1, 8)))

        for _ in range(400):
            title, decision = f"T{text()}".strip(), f"D{text()}\nd{text()}"
            named = ", ".join(f"{text()}x{text()}" for _ in range(pick.randint(1, 4)))
            paths = adr.paths_of(f"Paths: {named}")
            with self.subTest(title=title, decision=decision, paths=paths):
                self.setUp()
                saved = record(a_name=block(title, named, decision))
                adr.write(self.work, saved)
                once = self.files()
                found = adr.read((self.folder / "0001-a-name.md").read_text(encoding="utf-8"))
                self.assertEqual(found, {"title": title, "description": " ".join(decision.split()), "status": "stable", "paths": paths, "unread": False})
                # The pattern the docs lint finds an index line with.
                self.assertRegex((self.work / adr.INDEX).read_text(encoding="utf-8").splitlines()[2], r"^\* \[[^\]]*\]\(0001-a-name\.md\) - ")
                self.assertEqual(adr.write(self.work, saved), ([], []))
                self.assertEqual(self.files(), once)

    def test_an_index_that_is_there_keeps_every_line(self):
        self.put(adr.INDEX, "# Ours\n\n* [Old](0001-old.md) - Old.\n\nA last line")
        adr.write(self.work, record(a=block(), b=block("Other")))
        self.assertEqual((self.work / adr.INDEX).read_text(), "# Ours\n\n* [Old](0001-old.md) - Old.\n\nA last line\n* [Keep it](0001-a.md) - one file.\n* [Other](0002-b.md) - one file.\n")

    def test_a_write_that_stopped_before_the_index_line_adds_it_the_next_time(self):
        adr.write(self.work, record(a=block()))
        whole = self.files()
        (self.work / adr.INDEX).unlink()
        self.assertEqual(adr.write(self.work, record(a=block())), ([adr.INDEX], []))
        self.assertEqual(self.files(), whole)

    def test_the_next_number_is_after_the_highest_in_either_folder(self):
        for old, new in ((7, 3), (3, 7)):
            with self.subTest(old=old, new=new):
                self.setUp()
                self.put(f"{adr.OLD_ADRS}/{old:04}-x.md", "# X\n")
                self.put(f"{adr.ADRS}/{new:04}-y.md", "# Y\n")
                self.assertIn(f"{adr.ADRS}/0008-a.md", adr.write(self.work, record(a=block()))[0])

    def test_an_adr_of_the_same_name_in_either_folder_is_left_as_it_is(self):
        for folder in adr.FOLDERS:
            for text, differs in (("# Reworded\n", True), (block(), False)):
                with self.subTest(folder=folder, differs=differs):
                    self.setUp()
                    self.put(f"{folder}/0004-a.md", text)
                    _, left = adr.write(self.work, record(a=block()))
                    self.assertEqual((self.work / folder / "0004-a.md").read_text(), text)
                    self.assertEqual([f"`{folder}/0004-a.md` is already there and differs" in note for note in left], [True] * differs)
                    self.assertEqual(list(self.folder.glob("*-a.md")) if folder == adr.OLD_ADRS else [], [])

    def test_a_glossary_with_no_frontmatter_gets_its_terms_and_no_more(self):
        self.put(adr.GLOSSARY, "# Glossary\n\n- **Old**: kept.\n")
        adr.write(self.work, {"terms": {"new": "- **New**: added."}, "adrs": {}, "was": {}})
        self.assertEqual((self.work / adr.GLOSSARY).read_text(), "# Glossary\n\n- **Old**: kept.\n- **New**: added.\n")


class Reading(unittest.TestCase):
    def test_the_ways_yaml_writes_a_list_all_read(self):
        for key in adr.PATHS:
            for paths in ("[src/a.py, 'b, #c/', \"*.toml\"]", "\n  - src/a.py  # why\n  - 'b, #c/'\n  - \"*.toml\"", "\n- src/a.py\n- 'b, #c/'\n# a note\n- \"*.toml\"", "[\n  src/a.py,\n  'b, #c/',\n  \"*.toml\",\n]"):
                for ending in ("\n", "\r\n"):
                    with self.subTest(key=key, paths=paths, ending=ending):
                        text = page(f"type: Decision\ntitle: It's kept\n{key}: {paths}\ntags: [a, b]\nstatus: draft # yet").replace("\n", ending)
                        self.assertEqual(adr.read(text), {"title": "It's kept", "description": "", "status": "draft", "paths": ["src/a.py", "b, #c/", "*.toml"], "unread": False})
                        self.assertEqual(len(adr.index({"docs/explanation/adr/0001-a.md": text}, ["x.toml"])), 1)
                        self.assertEqual(adr.index({"docs/explanation/adr/0001-a.md": text}, ["other.py"]), [])

    def test_text_folded_over_lines_reads_as_one_line(self):
        for title in ('"One\n  title"', "'One\n  title'", "One\n  title", ">-\n  One\n  title"):
            with self.subTest(title):
                self.assertEqual(adr.read(page(f"title: {title}\nx-workshop-paths: [a]"))["title"], "One title")

    def test_a_folded_block_path_keeps_two_spaces_inside_a_line(self):
        text = page("x-workshop-paths:\n  - >-\n    docs/my  notes/\n  - src/")
        self.assertEqual(adr.read(text)["paths"], ["docs/my  notes/", "src/"])
        self.assertTrue(adr.index({"docs/explanation/adr/0001-a.md": text}, ["docs/my  notes/a.md"]))

    def test_spaces_inside_a_line_of_a_block_are_read_as_written(self):
        pick = random.Random(1440)

        def line():
            return "".join(f"{pick.choice(('a', 'Zed', 'docs/', 'ķēde'))}{pick.choice(('', ' ', '  ', '     ', chr(9)))}" for _ in range(pick.randint(1, 5))) + "z"

        for _ in range(500):
            style, end, indent = pick.choice("|>"), pick.choice(("", "-", "+")), " " * pick.randint(1, 6)
            lines = [line() for _ in range(pick.randint(1, 4))]
            held = f"{style}{end}\n" + "\n".join(f"{indent}    {one}" for one in lines)
            wanted = ("\n" if style == "|" else " ").join(lines)
            text = page(f"title: {held}\ndescription: {held}\nstatus: {held}\nx-workshop-paths:\n{indent}- {held}\n{indent}- src/")
            with self.subTest(text):
                self.assertEqual(adr.read(text), {"title": wanted, "description": wanted, "status": wanted, "paths": [wanted, "src/"], "unread": False})

    def test_a_block_keeps_a_deeper_indent_and_drops_its_outer_blank_lines(self):
        for style, wanted in (("|", "One\n  two\n\nthree"), (">", "One   two three")):
            with self.subTest(style):
                self.assertEqual(adr.read(page(f"title: {style}\n\n  One\n    two\n\n  three\n\nx-workshop-paths: [a]"))["title"], wanted)

    def test_a_block_with_no_text_reads_as_empty(self):
        for style in "|>":
            with self.subTest(style):
                self.assertEqual(adr.read(page(f"title: {style}\n\nx-workshop-paths: [a]"))["title"], "")

    def test_a_title_or_path_over_two_lines_is_listed_as_one_line(self):
        for title in ("|\n  One\n  title", '"One\\ntitle"'):
            with self.subTest(title):
                text = page(f"title: {title}\nx-workshop-paths:\n  - |\n    src/\n    lib/")
                self.assertEqual(adr.index({"docs/explanation/adr/0001-a.md": text}), ["- `docs/explanation/adr/0001-a.md`: One title. Paths: src/ lib/"])

    def test_frontmatter_that_cannot_be_read_is_listed_for_both_steps_with_a_note(self):
        broken = ("x-workshop-paths: [*.toml", "x-workshop-paths:\n  - *.toml", "x-workshop-paths: src/a.py", "x-workshop-paths: [src/[ab].py]", "x-workshop-paths: [a]\nx-workshop-paths: [b]", "title: \"open\nx-workshop-paths: [a]", "title: a: b\nx-workshop-paths: [a]", "status: deprecated\nstatus: stable", "- a\n- b", "status: stable\nx-workshop-paths [src/]", "status: stable\nx-repo-docs-paths:[src/]", "x-workshop-paths: [a]\nstatus:deprecated", "x-workshop-paths: [docs/rock 'n roll/, 'src/']", "x-workshop-paths: [docs/12 \"inch/, \"src/\"]", "x-workshop-paths:\n  - src/\n  - docs/rock 'n roll/  # the 'old' one")
        texts = [*map(page, broken), "---\ntitle: never closed\nx-workshop-paths: [a]\n", "Context: no frontmatter at all.\n", ""]
        for text in texts:
            for changed in (None, ["other.py"]):
                with self.subTest(text=text, changed=changed):
                    self.assertIn("can't read its frontmatter", "".join(adr.index({"docs/explanation/adr/0001-a.md": text}, changed)))

    def test_a_quote_in_a_title_or_after_no_space_in_a_path_reads(self):
        found = adr.read(page("title: The 'new' way\nx-workshop-paths: [docs/it's/, 'src/']"))
        self.assertEqual((found["title"], found["paths"], found["unread"]), ("The 'new' way", ["docs/it's/", "src/"], False))

    def test_a_deprecated_adr_is_never_listed_and_any_other_is(self):
        pick = random.Random(619)
        for _ in range(500):
            status = pick.choice(("deprecated", "draft", "stable", ""))
            written = pick.choice((status, f'"{status}"', f"'{status}'", f"{status}  # said"))
            front = [f"status: {written}", pick.choice(("title: T", 'title: "status: deprecated"', "title: 'x")), pick.choice(("x-workshop-paths: [src/]", "x-repo-docs-paths:\n  - src/", "x-workshop-paths: [*.py]", "tags: [a]")), "superseded_by: 0002-b.md", "x-more:\n  status: deprecated"]
            pick.shuffle(front)
            text = page("\n".join(front)) + pick.choice(("", "# Heading\nPaths: src/\n"))
            path = f"{pick.choice(adr.FOLDERS)}/0001-a.md"
            with self.subTest(text):
                self.assertEqual(len(adr.index({path: text})), status != "deprecated")
                if status == "deprecated":
                    self.assertEqual(adr.index({path: text}, ["src/a.py"]), [])

    def test_the_index_and_log_of_either_folder_are_no_adrs(self):
        self.assertEqual(adr.index({f"{folder}/{name}": block() for folder in adr.FOLDERS for name in ("index.md", "log.md")}), [])


def old_index(files, changed=None):
    """`index` and `paths_of` as they were when the title and paths were in the body alone."""

    def paths_of(line):
        found = re.match(r"Paths:(.*)", line)
        return [path for part in found[1].split(",") if (path := part.strip().strip("`"))] if found else []

    lines = []
    for path, text in sorted(files.items()):
        title = re.search(r"^# (.+?)\s*$", text, re.MULTILINE)
        applies = next((found for line in text.splitlines() if (found := paths_of(line))), [])
        if changed is None or any(fnmatchcase(file, one) or file.startswith(f"{one.rstrip('/')}/") for file in changed for one in applies):
            lines.append(f"- `{path}`: {title[1] if title else 'no title'}. Paths: {', '.join(applies) or 'none named'}")
    return lines


class LeftEdgeComment(unittest.TestCase):
    def test_it_is_in_no_field(self):
        pick = random.Random(1447)
        front = ["title: |-", "title: >", "description: |", "status: >-", "status: deprecated", "x-workshop-paths:", "x-workshop-paths: [src/,", "  - src/", "  text", "  # indented", "- docs/", "]", "", 'title: "a', 'b"', "other: |"]
        for _ in range(2000):
            lines = pick.choices(front, k=pick.randint(0, 8))
            for _ in range(pick.randint(1, 3)):
                lines.insert(pick.randint(0, len(lines)), pick.choice(("# zz", "#zz", "# zz: 1", "#  - zz", '# zz"', "# zz |")))
            text = "---\n" + "\n".join(lines) + "\n---\n\nContext: x.\n"
            read = adr.read(text)
            with self.subTest(text=text):
                self.assertNotIn("zz", " ".join([read["title"], read["description"], read["status"], *read["paths"]]))

    def test_it_ends_a_block_in_a_page_with_no_title(self):
        for key in ("description", "status"):
            for head in ("|", ">"):
                read = adr.read(f"---\n{key}: {head}\n  kept\n# zz\n\n  # more\n---\n\nContext: x.\n")
                with self.subTest(key=key, head=head):
                    self.assertEqual((read[key], read["title"], read["unread"]), ("kept", "", False))

    def test_indented_text_after_it_does_not_join_a_block(self):
        for head in ("|", ">"):
            read = adr.read(f"---\nstatus: {head}\n  deprecated\n# zz\n  more\n---\n")
            with self.subTest(head=head):
                self.assertEqual((read["status"], read["unread"]), ("deprecated", True))

    def test_a_list_keeps_the_items_on_both_sides_of_it(self):
        for paths in ("\n  - a\n# zz\n  - b", "\n- a\n# zz\n- b", " [a,\n# zz\n  b]"):
            read = adr.read(f"---\nx-workshop-paths:{paths}\n---\n")
            with self.subTest(paths=paths):
                self.assertEqual((read["paths"], read["unread"]), (["a", "b"], False))

    def test_an_old_format_adr_takes_its_title_from_the_body(self):
        self.assertEqual(adr.read("---\n# zz\nstatus: accepted\n---\n\n# The title\n")["title"], "The title")


class OldFormat(unittest.TestCase):
    def test_an_old_format_adr_gives_the_same_line_as_before(self):
        pick = random.Random(619)
        lines = ["# Title", "# Other: \"one\" [x]  ", "## Status", "Paths: src/, `*.toml`", "Paths:", "Paths: a.py", "Context: x", "status: deprecated", "---", "", "- a", "text"]
        fronts = ["", "", "---\nstatus: accepted\ndate: 2026-01-02\n---\n", "---\ntitle: From MADR\ndeciders: [a, b\n---\n"]
        for _ in range(1000):
            # A file that opens with `---` has frontmatter, so the drawn text starts with something else.
            body = pick.choice(lines[:3] + lines[6:8]) + "\n" + "\n".join(pick.choices(lines, k=pick.randint(0, 8)))
            text = (pick.choice(fronts) + body).replace("\n", pick.choice(("\n", "\r\n")))
            if "From MADR" in text and "no title" in old_index({"docs/adr/0001-a.md": text})[0]:
                continue  # a title in the frontmatter is now used where there's no heading
            files = {"docs/adr/0001-a.md": text}
            for changed in (None, ["src/x.py"], ["b.toml"], ["none.md"]):
                with self.subTest(text=text, changed=changed):
                    self.assertEqual(adr.index(files, changed), old_index(files, changed))


if __name__ == "__main__":
    unittest.main()

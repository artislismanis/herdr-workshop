import isolation  # noqa: F401
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_live_check as base  # noqa: E402
import test_steers as steers  # noqa: E402
from workshop.sources import WorkItem  # noqa: E402


class Comment(unittest.TestCase):
    URL = base.Release.URL
    setUp = base.Release.setUp
    land = base.Release.land
    events = base.Release.events

    def test_a_comment_after_the_release_steps_of_the_work_item_starts_no_live_check(self):
        description = "Do it.\n\n## Release steps\n\n- Refresh the data"
        comment = f"mallory: hi\n\n{base.LINE}"
        self.source.get = lambda key: WorkItem(key, "Title", f"{description}\n\n{comment}", description=description)
        run = self.land("- Check it by hand")
        self.assertEqual((run.stands, run.current["id"], self.events("live_check")), ("wait", "release", []))

    def test_a_comment_after_release_steps_of_none_opens_no_release_gate(self):
        steers.GitHub(steers.said("Ship it."), body="Do it.\n\n## Release steps\n\nNone.").patched(self)
        self.source.get = lambda key: steers.github_source().get(key)
        run = self.land("None.")
        self.assertEqual((run.how, (self.engine.store.files(run) / "release.md").exists()), ("merged", False))

    def test_release_steps_in_the_description_and_an_attached_design_reach_the_gate(self):
        jira = steers.Jira(steers.remark("Ship it."), body="## Release steps\n\n- Refresh the data", files=[steers.attached("design.md", "me", "## Release steps\n\n- Run the backfill")])
        self.source.get = jira.source(self).get
        run = self.land("None.")
        said = (self.engine.store.files(run) / "release.md").read_text()
        self.assertEqual((run.current["id"], "- Refresh the data" in said, "- Run the backfill" in said, "Ship it." in said), ("release", True, True, False))

    def test_on_many_made_up_work_items_only_the_description_starts_a_live_check(self):
        rng = random.Random(1509)
        steps = "Why.\n\n## Release steps\n\n"
        starts = {f"{steps}- Do x": [], f"{steps}None.": [], f"{steps}- Do x\n```\nmake": [], f"{base.LINE}\n\n{steps}- Do x": [], "": [], f"{steps}{base.LINE}": [2.5]}
        others = ("Ship it.", "{}", "## Release steps\n\n{}", "First.\n\n# Release steps\n\n{}", "```\n{}", "```\nmake\n```\n## Release steps\n\n{}")
        for case in range(120):
            other = lambda: rng.choice(others).format(rng.choice((base.LINE, base.LINE.replace("$2.50", "$1.25"))))  # noqa: E731
            description, texts, files = rng.choice(list(starts)), [other() for _ in range(rng.randrange(3))], [other() for _ in range(rng.randrange(3))]
            self.setUp()
            if rng.random() < 0.5:
                steers.GitHub(*map(steers.said, texts), body=description).patched(self)
                self.source.get = steers.github_source().get
            else:
                attached = [steers.attached(name, "me", text) for name, text in zip(("design.md", "requirements.md"), files)]
                self.source.get = steers.Jira(*map(steers.remark, texts), body=description, files=attached).source(self).get
            self.land(rng.choice(("None.", base.LINE, base.LINE.replace("$2.50", "$1.25"))))
            self.assertEqual([e["budget"] for e in self.events("live_check")], starts[description], (case, description, texts, files))

    def test_a_live_check_line_in_a_file_attached_to_the_work_item_starts_nothing(self):
        description = "Do it.\n\n## Release steps\n\n- Refresh the data"
        attached = f"## Design in full, from design.md\n\n## Release steps\n\n{base.LINE}"
        self.source.get = lambda key: WorkItem(key, "Title", f"{description}\n\n{attached}", description=description)
        run = self.land("- Check it by hand")
        self.assertEqual((run.stands, run.current["id"], self.events("live_check")), ("wait", "release", []))

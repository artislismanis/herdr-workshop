import isolation  # noqa: F401
import unittest

import test_page


class ReleaseSteps(unittest.TestCase):
    def test_a_release_gate_says_what_to_do_or_where_the_steps_are(self):
        world = test_page.Page()
        world.setUp()
        self.addCleanup(world.doCleanups)
        run = world.save("1", at="ci", pr=test_page.PR)
        run.pipeline["steps"].append({"id": "release", "stage": "Deploy", "kind": "gate", "report": "release", "go": "They're done", "change": "Say what went wrong"})
        run.step, run.stands, run.reason = len(run.pipeline["steps"]) - 1, "wait", "It's in prod, and it has release steps to do by hand."
        world.store.save(run)
        (world.store.files(run) / "release.md").write_text("# Release steps\n\n- Upload the export to the shop.\n", encoding="utf-8")
        world.run_main("page")
        found = world.part("Needs you")
        self.assertTrue("Upload the export" in found or "release.md" in found, found)


if __name__ == "__main__":
    unittest.main()

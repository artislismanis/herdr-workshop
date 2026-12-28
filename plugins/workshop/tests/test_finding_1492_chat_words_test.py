import isolation  # noqa: F401
import unittest

import test_page
from workshop.reason_codes import READ_ONLY, read_only_changed


class ChatWords(unittest.TestCase):
    setUp = test_page.Page.setUp
    save = test_page.Page.save
    run_main = test_page.Page.run_main
    text = test_page.Page.text
    part = test_page.Page.part
    entries = test_page.Page.entries
    reset = test_page.Page.reset

    def test_a_stop_the_chat_cannot_clear_says_so(self):
        def read_only():
            run = self.save("2", at="build", stands="stop", reason=f"build {READ_ONLY}: a.txt")
            self.assertTrue(read_only_changed(run))

        cases = {
            "a push that waits": (lambda: self.save("2", at="ci", stands="wait", reason="A fix of CI waits to push."), r"Open the box for 1|[Nn]eeds a desk"),
            "files a read-only step changed": (read_only, r"[Nn]eeds a desk"),
            "changed hooks": (lambda: self.save("2", at="build", stands="stop", reason="Hooks changed.", hooks_pending=["abc"]), r"[Nn]eeds a desk"),
        }
        for case, (make, wanted) in cases.items():
            with self.subTest(case):
                self.reset()
                make()
                [found] = self.entries()
                [step] = [line for line in found.splitlines() if line.startswith("  - Do: ")]
                self.assertRegex(step, wanted)


if __name__ == "__main__":
    unittest.main()

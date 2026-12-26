import isolation  # noqa: F401
import unittest
from unittest import mock

import test_config_examples as examples


class Fences(unittest.TestCase):
    def test_a_toml_block_with_no_file_fails_in_each_fence_markdown_takes(self):
        for opened, closed in (("~~~toml", "~~~"), ("```TOML", "```"), ("```toml ", "```"), ("  ```toml", "  ```")):
            with self.subTest(opened):
                done = unittest.TestResult()
                with mock.patch.object(examples, "PAGE", f"{examples.PAGE}\n{opened}\nstak = true\n{closed}\n"):
                    unittest.defaultTestLoader.loadTestsFromTestCase(examples.Page).run(done)
                self.assertFalse(done.wasSuccessful())

"""A `#` inside `${…}` or a `[[ =~ ]]` match starts no comment, so a later command is still caught."""
import isolation  # noqa: F401
import unittest

from test_skill_evals import FORBIDDEN, call, forbidding, pattern


class HashInAWord(unittest.TestCase):
    def test_a_command_after_a_hash_inside_a_word_is_caught(self):
        for word, paths in forbidding().items():
            found, _ = pattern(paths[0])
            command = FORBIDDEN[word][0][0]
            for before in ("echo ${x:-;#}", "echo ${x//;#/}", "echo ${x//|#/}", "echo ${x#(#}", "[[ $h =~ ^(#+) ]]"):
                text = f"{before}; {command}"
                with self.subTest(row=word, command=text):
                    self.assertRegex(call("Bash", command=text), found)


if __name__ == "__main__":
    unittest.main()

import isolation  # noqa: F401
import json
import random
import time
import unittest
from unittest.mock import patch

from test_engine_proof import built
from test_hidden_check import LOG, PLAIN, Checked
from workshop import hidden
from workshop.engine_base import CHECK_ROOM, CHECK_TIMEOUT
from workshop.features import hidden_check
from workshop.features.hidden_check import NO_REASON
from workshop.shell import ToolError
from workshop.tools import UsageLimit

WHY = "expected the login to fail, and the build let sam in"
STAYS = "expected no way in the next day, and the build gave one"
SECOND = "Done line 2, 'It stays locked.': its hidden test fails, with exit code 1."


class Reasons(Checked):
    def first(self, *replies, codes=(1, 0), log=LOG):
        run = self.to_proof()
        self.tools.replies = list(replies)
        return self.red(run, *codes, log=log)

    def counts(self):
        return [(e["given"], e["withheld"]) for e in self.events("hidden_reasons")]

    def asked(self):
        return [call for call in self.tools.asked if "Some hidden tests failed on a build." in call["prompt"]]

    def tells(self, *lines):
        """Each of these is a line of the proof's report and of the prompt of the build after it."""
        for line in lines:
            self.assertIn(f"- {line}\n", self.file("proof.md"))
            self.assertIn(f"- {line}\n", self.saved_prompt("build"))


class TheBuilderIsTold(Reasons):
    def test_a_first_failure_gets_a_sentence_and_no_check(self):
        run = self.first(f"1 | {WHY}\n2 | {STAYS}", codes=(1, 1))
        self.assertEqual((run.current["id"], len(self.asked()), self.events()), ("build", 1, []))
        self.tells(f"{PLAIN} {WHY}", f"{SECOND} {STAYS}")
        self.assertEqual(self.counts(), [(2, 0)])
        self.assertNotIn(WHY, json.dumps(self.engine.store.history()))

    def test_a_later_failure_the_check_has_no_answer_for_gets_one_too(self):
        run = self.build(self.first())
        self.tools.replies = ["", f"1 | {WHY}"]
        self.red(run, 1, 0)
        self.tells(f"{PLAIN} {WHY}")
        self.assertEqual((self.answers(), self.counts()), ([(1, "none")], [(0, 1), (1, 0)]))

    def test_a_code_answer_brings_its_own_sentence_with_no_second_call(self):
        self.twice(f"1 | code | {WHY}")
        self.assertEqual(len(self.asked()), 1)  # the first proof's
        self.tells(f"{PLAIN} The fault is in the code: {WHY}")

    def test_a_stray_row_leaves_the_reason_of_the_check(self):
        run = self.build(self.first())
        self.tools.replies = [f"1 | code | {WHY}", f"1 | a stray one\n2 | {STAYS}"]
        self.red(run, 1, 1)
        self.tells(f"{PLAIN} The fault is in the code: {WHY}", f"{SECOND} {STAYS}")

    def test_the_build_after_a_rewrite_of_another_test_gets_the_sentence(self):
        run = self.build(self.first())
        self.tools.replies = ["1 | test | too much", f"2 | {STAYS}"]
        run = self.write_again(self.red(run, 1, 1))
        self.assertEqual(run.current["id"], "build")
        self.tells(f"{SECOND} {STAYS}")
        self.assertEqual(self.counts()[-1], (1, 0))  # the line written again isn't counted

    def test_a_mark_in_a_sentence_stays_as_written(self):
        self.first("1 | expected {out} and {run} as written, and got {report}")
        self.tells(f"{PLAIN} expected {{out}} and {{run}} as written, and got {{report}}")

    def test_a_build_another_step_sent_back_gets_no_stale_sentence(self):
        run = self.first(f"1 | {WHY}")
        for sender, told in (("proof", True), ("ai-review", False)):
            run.sent_back = sender
            self.assertEqual(WHY in hidden_check.prompt_added(self.engine, run, run.current), told)


class NoSafeReason(Reasons):
    def test_a_sentence_that_gives_a_test_away_is_held_back_and_the_others_stay(self):
        for secret in ("tests/test_lock.py", "test_lock.py", "test_lock", "test_it", "test_locks", "assert login('sam', 'wrong')", "AssertionError: the lock never held"):
            self.setUp()
            self.first(f"1 | expected {secret} to hold\n2 | {STAYS}", codes=(1, 1))
            self.tells(f"{PLAIN} {NO_REASON}", f"{SECOND} {STAYS}")
            self.assertNotIn(f"expected {secret}", self.saved_prompt("build") + json.dumps(self.engine.store.history()))
            self.assertEqual(self.counts(), [(1, 1)], secret)

    def test_a_failed_call_ends_the_proof_as_before(self):
        for failed in (ToolError("timed out: secret prompt"), UsageLimit("limit", 5000.0)):
            self.setUp()
            run = self.first(failed)
            self.assertEqual((run.current["id"], run.stands), ("build", "working"))
            self.tells(f"{PLAIN} {NO_REASON}")
            self.assertEqual([e["reason"] for e in self.events("check_failed")], [f"hidden test reason: {type(failed).__name__}"])

    def test_a_reply_that_fails_one_line_keeps_the_other(self):
        for bad in ("", "1 | \n", "1 | it let sam in\n1 | it kept sam out\n", "no row at all\n"):
            self.setUp()
            self.first(f"{bad}2 | {STAYS}", codes=(1, 1))
            self.tells(f"{PLAIN} {NO_REASON}", f"{SECOND} {STAYS}")

    def test_two_code_reasons_that_differ_give_none(self):
        self.twice("1 | code | it let sam in\n1 | code | it kept sam out")
        self.tells(f"{PLAIN} {NO_REASON}")
        self.assertEqual(self.answers(), [(1, "code")])

    def test_no_time_left_after_the_check_makes_no_second_call(self):
        run, reply = self.build(self.first()), self.tools.claude
        for took, left in ((CHECK_TIMEOUT, []), (100, [CHECK_TIMEOUT - 100])):
            def slow(*args, **how):
                self.now += took
                return reply(*args, **how)

            before = len(self.asked())
            with patch.object(self.tools, "claude", side_effect=slow):
                run = self.red(run, 1, 0)
            self.assertEqual([call["timeout"] for call in self.asked()[before:]], left)
            run.loops["proof"] = 0
            run = self.build(run) if run.current["id"] == "build" else run


class WhatTheCallReads(Reasons):
    def test_a_long_test_and_log_are_cut_around_the_test_and_to_the_end(self):
        run = self.to_proof()
        padding = "# padding line of a test\n" * 6000
        (self.kept() / "hidden-tests" / "tree" / "tests" / "test_lock.py").write_text(f"{padding}def test_locks():\n    assert it\n{padding}", encoding="utf-8")
        self.tools.replies = [f"1 | {WHY}\n2 | {STAYS}"]
        self.red(run, 1, 1, log=f"start-of-log\n{'x' * CHECK_ROOM}\nend-of-log")
        [call] = self.asked()
        self.assertLessEqual(len(call["prompt"]), CHECK_ROOM)
        for text in ("def test_locks():", "A locked account is refused.", "It stays locked."):
            self.assertIn(text, call["prompt"])
        self.assertEqual(call["prompt"].count("end-of-log"), 2)
        self.assertNotIn("start-of-log", call["prompt"])
        self.tells(f"{PLAIN} {WHY}", f"{SECOND} {STAYS}")

    def test_a_test_with_no_output_past_its_time_limit_is_still_asked_about(self):
        run = self.to_proof()
        self.tools.replies = ["1 | expected an answer, and the build never gave one"]
        self.ran(self.ran(run, "hidden-0", "timeout", ""), "hidden-1", 0)
        self.assertIn("Its hidden test ran past its time limit.\n\n### Output of its run\n\n(there is no output)", self.asked()[0]["prompt"])
        self.tells("Done line 1, 'A locked account is refused.': its hidden test ran past its time limit. expected an answer, and the build never gave one")

    def test_a_tick_killed_in_the_call_makes_it_again_and_counts_once(self):
        run = self.build(self.first())
        self.ran(run, "hidden-0", 1, LOG)
        reply = self.tools.claude
        with patch.object(self.tools, "claude", side_effect=[reply("", "", []), KeyboardInterrupt]), self.assertRaises(KeyboardInterrupt):
            self.ran(run, "hidden-1", 0, LOG)
        self.assertEqual((self.answers(), len(self.counts())), ([], 1))
        self.tools.replies = ["", f"1 | {WHY}"]
        run = self.engine.advance(self.engine.store.load("repo", "DE-1"))
        self.assertEqual((run.current["id"], run.loops["proof"], self.answers(), len(self.counts())), ("build", 2, [(1, "none")], 2))
        self.tells(f"{PLAIN} {WHY}")


class Disputes(Reasons):
    def disputed(self, said):
        run = self.build(self.first(f"1 | {WHY}"), f"{built()}\n## Disputed\n\n{said}\n")
        self.tools.replies = [f"1 | code | {WHY}"]
        self.red(run, 1, 0)
        return self.calls()[-1]["prompt"]

    def test_the_check_gets_the_words_of_the_builder_as_a_claim(self):
        prompt = self.disputed("- F1 from ai-review: not mine\n- **Done line 1**: it says nothing\n  of a locked sam.\n- F2 from ai-review: nor this")
        self.assertIn("### Claim of the builder\n\nit says nothing of a locked sam.\n\n### Output", prompt)
        self.assertIn("It's no proof.", prompt)
        self.assertNotIn("not mine", prompt)

    def test_a_dispute_of_a_line_that_isnt_checked_is_left_out(self):
        self.assertNotIn("### Claim of the builder", self.disputed("- Done line 2: it says nothing of this."))

    def test_a_long_claim_leaves_the_check_its_room(self):
        self.assertLessEqual(len(self.disputed(f"- Done line 1: {'word ' * CHECK_ROOM}")), CHECK_ROOM)

    def test_the_build_is_told_how_to_dispute(self):
        self.first(f"1 | {WHY}")
        self.assertIn("List it in your report under `## Disputed`, as `- Done line 3: why`", self.saved_prompt("build"))


class TheGuard(Reasons):
    ENTRIES = [{"line": 1, "files": ["tests/test_a.py"], "test": "tests/test_a.py"}]
    TEST = "class Shut:\n    def helper(self):\n        return open_door(1)\n\n    async def test_two_tries(self):\n        assert self.helper() == refused_for_good\n\ndef locks():\n    pass\n"

    def lay(self, name="tests/test_a.py", text=TEST):
        path = self.kept() / "hidden-tests" / "tree" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return self.kept() / "hidden-tests"

    def test_no_sentence_with_a_path_a_name_or_code_gets_through(self):
        """A rule that always holds, over sentences built from a fixed seed."""
        self.to_build()
        folder, pick = self.lay(), random.Random(1377)
        secrets = ["tests/test_a.py", "test_a.py", "test_a", "Test_a", "test_two_tries", "Shut", "helper", "locks", "return open_door(1)", "assert self.helper() == refused_for_good", "() == refused_for_good"]
        words = "expected the build a refusal and gave it 3 times wants".split()
        for _ in range(500):
            secret = pick.choice(secrets)
            around = pick.choice(("{}", "`{}`", '"{}"', "({}),", "{}'s", "{}."))
            said = " ".join([*pick.sample(words, pick.randrange(5)), around.format(secret), *pick.sample(words, pick.randrange(5))])
            self.assertTrue(hidden.quotes(folder, said, self.ENTRIES, ""), said)
            plain = " ".join(pick.sample(words, pick.randrange(1, 9)))
            self.assertFalse(hidden.quotes(folder, plain, self.ENTRIES, ""), plain)
        for said in ("test_two_tries wants a refusal", "test_a wants a refusal"):
            self.assertTrue(hidden.quotes(folder, said, self.ENTRIES, ""), said)
        self.assertFalse(hidden.quotes(folder, "expected 4 and got 3", self.ENTRIES, ""))

    def test_a_name_is_found_in_each_common_language(self):
        self.to_build()
        for name, text in (
            ("lock.test.ts", "export async function shuts(a) {\n"),
            ("lock.test.ts", "const shuts = async (a) => {\n"),
            ("lock.test.ts", "  it('shuts', () => {\n"),
            ("lock.bats", '@test "shuts" {\n'),
            ("lock.sh", "shuts() {\n"),
            ("lock_test.go", "func (s *Suite) shuts(t *testing.T) {\n"),
            ("Lock.java", "    public void shuts() {\n"),
            ("lock.rs", "pub fn shuts() {\n"),
            ("lock_spec.rb", "def shuts\n"),
            ("lock.test.js", "  shuts(a) {\n"),
            ("lock.test.js", "  async shuts(a, { b } = {}) {\n"),
            ("lock.test.js", "  shuts(\n    a = open(),\n  ) {\n"),
            ("lock.test.ts", "  shuts<T>(a: T): Promise<{ b: T }> {\n"),
            ("lock.test.ts", "const shuts: Handler = (a) => {\n"),
            ("lock.test.ts", "const shuts: (a: string) => void = (a) => {\n"),
            ("lock.test.ts", "const shuts = async <T extends Lock<T>>(a: T): Promise<T> => {\n"),
            ("lock.test.ts", "const shuts = (\n  a: string,\n  b = open(),\n): void => {\n"),
            ("lock_spec.rb", "def shuts?\n"),
            ("lock_spec.rb", "def shuts!(a)\n"),
            ("lock_spec.rb", "def self.shuts # note\n"),
            ("Lock.java", "    String shuts() {\n"),
            ("Lock.java", "    Map<String, List<Lock>> shuts(int a) throws IOException {\n"),
            ("Lock.java", "    <T> T[] shuts(T a)\n    {\n"),
            ("Lock.java", "    @Test void shuts() {\n"),
            ("Lock.java", "    @Test(timeout = 5) public void shuts() {\n"),
            ("lock.test.ts", "  it(\n    'shuts',\n    () => {\n"),
            ("lock.test.ts", "  it.each([1, 2])('shuts', (a) => {\n"),
            ("lock.test.ts", "  it.each([\n    ['a :)', open(1)],\n  ])(\n    'shuts',\n    (a) => {\n"),
            ("lock.test.ts", "  test.each`\n    a\n    ${1}\n  `('shuts', ({ a }) => {\n"),
            ("lock_spec.rb", "  it('shuts') { open }\n"),
            ("lock_test.go", '\tt.Run("shuts", func(t *testing.T) {\n'),
            ("lock_test.go", '\tt.Run(\n\t\t"shuts",\n'),
        ):
            folder = self.lay(f"tests/{name}", text)
            self.assertTrue(hidden.quotes(folder, "it shuts late", [], ""), text)
            self.assertTrue(hidden.quotes(folder, f"see {name.rsplit('.', 1)[0]} here", [], ""), name)
            self.lay(f"tests/{name}", "")

    def test_a_word_of_the_language_gives_no_name(self):
        self.to_build()
        for word, text in (
            ("if", "if (a) {\n"),
            ("if", "else if (a) {\n"),
            ("for", "for (const a of b()) {\n"),
            ("while", "while (a)\n{\n"),
            ("switch", "switch (a) {\n"),
            ("catch", "catch (a) {\n"),
            ("with", "with (a) {\n"),
            ("it", "it(title) {\n"),
            ("func", "go func() {\n"),
            ("opens", "if opens(a) {\n"),
            ("opens", "return opens(a) {\n"),
            ("opens", "opens(a);\n"),
            ("opens", "opens = (a + b) * c\n"),
        ):
            folder = self.lay(text=text)
            self.assertFalse(hidden.quotes(folder, f"sam {word} late", [], ""), text)

    def test_a_long_test_file_is_read_in_good_time(self):
        for text in ("it.each([\n" * 2000, "shuts(\n" * 20000, "a = <b\n" * 5000, f"shuts({'(a) ' * 20000}\n", "a " * 50000, "<a" * 20000):
            began = time.monotonic()
            hidden.DEFINED.findall(text)
            self.assertLess(time.monotonic() - began, 5, text[:20])

    def test_a_line_of_many_tags_is_read_in_good_time(self):
        for text in ("a<x> " * 300, "text<b>x</b> and<i>y</i> " * 1000, "Map<string, Set<number>> " * 1000, "a<" * 5000):
            began = time.monotonic()
            hidden.DEFINED.findall(text)
            self.assertLess(time.monotonic() - began, 5, text[:20])

    def test_prose_in_a_test_and_a_word_the_builder_reads_give_no_name(self):
        self.to_build()
        folder = self.lay(text='"""\nclass of login that\n"""\ndef a():\n    pass\n\ndef login():\n    pass\n')
        self.assertFalse(hidden.quotes(folder, "a login of sam", self.ENTRIES, "Refuse the login."))
        self.assertTrue(hidden.quotes(folder, "a login of sam", self.ENTRIES, ""))


if __name__ == "__main__":
    unittest.main()

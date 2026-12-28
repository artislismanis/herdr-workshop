import isolation  # noqa: F401
import unittest

import test_cli
import test_early_pr
import test_no_old_words
import test_pipeline
import test_stop_readers

CHECKS = (
    (test_pipeline.Prompts, "test_every_step_prompt_has_a_mark"),
    (test_cli.Counting, "test_resume_by_command_is_yours"),
    (test_no_old_words.OldWords, "test_each_old_word_is_only_where_the_list_has_it"),
    (test_stop_readers.Reviewed, "test_each_stop_in_the_source_with_its_code_is_read_as_before"),
    (test_stop_readers.Reviewed, "test_new_wording_goes_by_the_code"),
    (test_stop_readers.OneRetry, "test_new_wording_with_the_same_code_wins_no_second_retry"),
    (test_early_pr.LastCommit, "test_no_run_ends_on_a_commit_whose_checks_did_not_pass"),
    (test_early_pr.OldOrder, "test_a_pipeline_or_saved_run_in_the_old_order_walks_as_before"),
    (test_early_pr.HeldSecret, "test_an_accepted_secret_that_was_taken_out_stops_the_push_if_it_comes_back"),
)


class OlderChecks(unittest.TestCase):
    def test_the_older_checks_allow_for_the_fresh_read(self):
        failed = []
        for case, name in CHECKS:
            result = unittest.TestResult()
            unittest.TestSuite([case(name)]).run(result)
            if result.failures or result.errors:
                failed.append(f"{case.__module__}.{case.__name__}.{name}")
        self.assertEqual(failed, [])

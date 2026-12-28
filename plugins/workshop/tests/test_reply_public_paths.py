import isolation  # noqa: F401

import test_late_findings as late

PUBLIC = ("Set it in `~/.config/workshop/config.toml`.", "Checked with `uvx ruff@0.17.6`.")


class Public(late.Drafted):
    def test_a_draft_that_names_a_path_under_the_tilde_or_a_tool_at_a_version_is_posted(self):
        for line in PUBLIC:
            with self.subTest(line):
                self.fresh()
                draft = f"{late.NEW}\n\n{line}"
                self.drafts(text=draft)
                self.look()
                self.assertEqual(self.posted, [(late.BEGUN, draft)])

"""No old name is left in the repo, but where a file moves it, refuses it or reads old data: docs/reference/run-files.md, Old names in the saved files."""

import isolation  # noqa: F401
import re
import subprocess
import unittest
from pathlib import Path

from workshop import old_names

REPO = Path(__file__).resolve().parents[3]
WORDS = re.compile(
    r"tickets?(?![a-z])|\bpark\b|parked|_park(?![a-z])|\bPark\b|landed|self[-_ ]review(?!ed)|self_reviewed|independent[-_ ](?:review|verdict)(?!er)"
    r"|grill-|draft[-_]plan|\bimplement\b|pause_(?:new|steps)_at|sent_back|prepare-medium|saved_names|lead_(?:answered|left|retried|acted)|(?-i:\[lead\])|\blead\.json|lead-proposals|lead-cost|wait-lead"
    r"|markdown intent|intent file|landing[- ]from[- ]the[- ]tick"
    r"|land[-_]soon|landing_on|mark_landing|note_landing|saved_landing|landing_reads|engine_landing",
    re.IGNORECASE,
)
SENT_BACK = re.compile(r"(def test_\w*?)sent_back")  # plain words, as in the text on the screen
# What moves the files, with the tests of it. They hold any old word.
MOVE = (re.compile(r"scripts/(rename/.*|move_state\.py)|plugins/workshop/tests/test_(move_state\w*|move_sitting|moved_steps|moved_state_counts|moved_figures|unmoved_files|rename_words\w*|no_old_words)\.py|plugins/workshop/tests/moved_figures\.json"),)
TELEMETRY = {"ticket", "tickets", "parked", "landed", "self-review"}  # the store of telemetry keeps the names a line was sent with
STEPS = {"grill-", "draft-plan"}
# Each other file, with the old words it can hold.
ALLOWED = {
    # The name of an old setting, for the person who has to change it.
    "docs/how-to/change-a-pipeline.md": STEPS | {"ticket", "tickets", "prepare-medium", "park"},
    "docs/reference/run-files.md": STEPS | {"ticket", "tickets", "park", "parked", "landed", "sent_back", "lead.json", "lead-proposals", "lead-cost", "wait-lead"},
    # `park` is an old key only in a rule, and `[lead]` held the keys of two tables.
    "plugins/workshop/workshop/old_names.py": {"park", "[lead]"},
    # The heading that older work items have above the original text.
    "docs/reference/work-items.md": {"ticket"},
    "plugins/workshop/workshop/sources.py": {"ticket"},
    # The old name of a command, which still runs.
    **dict.fromkeys((f"plugins/workshop/{name}" for name in ("workshop/command_list.py", "workshop/features/merge_soon.py", "workshop/features/merge_soon.md", "tests/test_old_command_name.py", "tests/test_command_help.py")), {"land-soon"}),
    # A record of old measurements.
    "tests/ci-parts-saved.txt": {"land_soon", "engine_landing"},
    **dict.fromkeys((f"plugins/workshop/tests/test_{name}.py" for name in ("adr", "reconcile_original_design_holds_heading", "reconcile_original_heading")), {"ticket"}),
    "plugins/workshop/tests/test_sources.py": {"ticket", "tickets"},
    # Telemetry.
    "docs/how-to/track-claude-code-spend.md": TELEMETRY,
    "plugins/workshop/workshop/features/otel.md": TELEMETRY,
    **dict.fromkeys(("telemetry/claude-code-dashboard.json", "telemetry/delivery-dashboard.json"), TELEMETRY),
    **dict.fromkeys((f"plugins/workshop/tests/test_{name}.py" for name in ("dashboard", "delivery_dashboard", "otel", "work_item_telemetry")), TELEMETRY | {"sent_back"}),
    # Tests that hand an old name to the move, or see it refused.
    "plugins/workshop/tests/test_doctor.py": STEPS,
    "plugins/workshop/tests/test_finding_1308_work_item_made_since.py": {"ticket"},
    "plugins/workshop/tests/test_finding_1308_wait_place.py": {"wait-lead"},
    "plugins/workshop/tests/test_finding_1310_eval_scripts.py": {"ticket"},
    "plugins/workshop/tests/test_prepare_sizes.py": {"prepare-medium"},
    "plugins/workshop/tests/test_principal_work_items.py": {"ticket", "tickets"},
    "plugins/workshop/tests/test_role_tables.py": {"tickets", "[lead]"},
    "plugins/workshop/tests/test_run_outcome.py": {"ticket", "landed"},
    "plugins/workshop/tests/test_share.py": STEPS,
    "plugins/workshop/tests/test_stats.py": STEPS,
    "plugins/workshop/tests/test_tasks_prompt_reads.py": {"ticket"},
    "plugins/workshop/tests/test_work_item_names.py": {"ticket", "tickets"},
    # A helper of these tests has this name, which a test of the review calls.
    **dict.fromkeys((f"plugins/workshop/tests/test_{name}.py" for name in ("typed_go", "typed_go_unsent_no", "typed_merge_new_title")), {"landed"}),
}


def hits():
    """Each old word in the files git knows, with its place."""
    for name in subprocess.run(["git", "-C", str(REPO), "ls-files", "-z"], capture_output=True, text=True, check=True).stdout.split("\0"):
        path = REPO / name
        if not name or path.is_symlink() or not path.is_file() or any(one.fullmatch(name) for one in MOVE):
            continue
        yield from ((name, 0, found.lower()) for found in WORDS.findall(name))
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:  # a picture
            continue
        for number, line in enumerate(text.splitlines(), 1):
            yield from ((name, number, found.lower()) for found in WORDS.findall(SENT_BACK.sub(r"\1", line)))


class OldWords(unittest.TestCase):
    maxDiff = None

    def test_each_old_word_is_only_where_the_list_has_it(self):
        found = list(hits())
        self.assertEqual([f"{name}:{number}: {word}" for name, number, word in found if word not in ALLOWED.get(name, ())], [])
        used = {name for name, _, _ in found}
        self.assertEqual([name for name in ALLOWED if name not in used], [], "take a file with no old word off the list")

    def test_the_search_finds_each_word(self):
        for word in ("tickets", "OLD_TICKET", "Park", "_park", "_park_lost", "parked", "unparked", "then.park", "landed", "landed_by_tick", "landed_as", "self-review", "self_review", "self_reviewed", "independent review", "independent_verdict", "independent-review",
                     "grill-plan", "draft-plan", "implement", "pause_new_at", "pause_steps_at", "sent_back", "sent_back_by", "ticket-solo", "prepare-medium", "saved_names", "lead_answered", "lead_left", "lead_retried", "lead_acted",
                     "Markdown intent", "intent files", "Landing from the tick", "landing-from-the-tick", "land-soon", "land_soon", "landing_on", "mark_landing", "note_landing", "saved_landing", "landing_reads", "engine_landing"):
            with self.subTest(word):
                self.assertTrue(WORDS.search(word))
        for word in ("parking", "sparkle", "send_backs", "send_back_cause", "implementation", "sent back", "lead_token_file", "work_item", "spark"):
            with self.subTest(word):
                self.assertIsNone(WORDS.search(word))


# Each old name that the code turned into a new one as it read a file, until format 3: the file, the path of saved keys and the new name. With no path it's the name of the file.
ROWS = (
    ("runs/*.json", "plan_clash.open.*.ticket", "work_item"),
    ("follow-ups.json", "drafts.*.ticket", "work_item"),
    ("runs/*/old-faults.json", "*.ticket", "work_item"),
    ("workstreams/*/record.json", "tickets", "work_items"),
    ("workstreams/*/record.json", "tickets.*.ticket", "work_item"),
    ("workstreams/*/record.json", "log.*.ticket", "work_item"),
    ("runs/*.json", "self_reviewed", "your_reviewed"),
    ("runs/*.json", "landed", "end_word"),
    ("runs/*.json", "landed_as", "left_as"),
    ("runs/*.json", "pipeline.steps.*.publish=ticket", "work_item"),
    ("runs/*.json", "pipeline.steps.*.then.*.park", "stop"),
    ("runs/*.json", "pipeline.name=ticket", "delivery"),
    ("runs/*.json", "pipeline.name=ticket-solo", "delivery-solo"),
    ("runs/*/findings.json", "*.cause=ticket", "work item"),
    ("events.jsonl", "source=ticket", "work_item"),
    ("events.jsonl", "cause=ticket", "work item"),
    ("events.jsonl", "causes.*=ticket", "work item"),
    ("events.jsonl", "pipeline=ticket", "delivery"),
    ("events.jsonl", "pipeline=ticket-solo", "delivery-solo"),
    ("events.jsonl", "type=rejected", "sent_to"),
    ("events.jsonl", "type=landed", "ended"),
    ("events.jsonl", "type=landed_by_tick", "merged_by_tick"),
    ("workstreams/reconcile.json", "cards.*.landed", "layer"),
    ("runs/*/ticket.json", "ticket", "work_item"),
    ("sizes.json", "*.ticket", "work_item"),
    ("rate.json", "idle.tickets", "work_items"),
    ("protected-files.json", "*.found.tickets", "work_items"),
    ("agent-settings/goes/*.json", "kind=ticket", "work_item"),
    ("agent-settings/goes/*.json", "boxes.*.kind=ticket", "work_item"),
    ("test-copies/*.json", "ticket", "work_item"),
    ("landed.json", "", "merged-prs.json"),
    ("lead", "", "principal"),
    ("runs/*/lead.json", "", "operator.json"),
    ("lead-proposals.json", "", "operator-proposals.json"),
    ("lead-cost.json", "", "principal-cost.json"),
    ("wait-lead.json", "", "wait-principal.json"),
)


class Tables(unittest.TestCase):
    def test_each_old_name_the_code_turned_has_its_row(self):
        for file, saved, new in ROWS:
            with self.subTest(file, saved=saved):
                names = [old_names.saved("format_3").get(f"{file} {saved}")] if saved else [old_names.saved(section).get(file.rpartition("/")[2]) for section in ("state_files", "folders", "format_3_files")]
                self.assertIn(new, names)


if __name__ == "__main__":
    unittest.main()

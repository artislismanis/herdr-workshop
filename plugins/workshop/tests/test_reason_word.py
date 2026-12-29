"""Each stop carries one finer word beside its code, so no new wording of it changes a figure or wins a retry: docs/reference/run-files.md, "The word of a stop"."""

import isolation  # noqa: F401
import ast
import functools
import json
import random
import re
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path
from unittest import mock

import test_note
import test_operator
from fakes import Case
from test_events import sources
from test_run_outcome import figures, log
from test_stop_kinds import DYNAMIC, constants, sample, stop_reasons
from workshop import operator, rules, tick
from workshop.engine_base import AFTER_MERGE_STEP, RESTACK_STEP, ROUTE_WORDS, Stop, failed_word, route_code, route_word
from workshop.events import EVENTS, logged_as
from workshop.features import hold, trial
from workshop.launch import state_root
from workshop.pipeline import load
from workshop.reason_codes import BY_CODE, CODES, ERROR_CODES, KINDS, MOVED, ON_HOLD, PERSON, RETRIES, REVIEW_CALL, UNKNOWN, WORDS, at_round_cap, caps, checked_word, error_word, is_cap, kind_of, wait_in_stops, wait_in_trial, waiting
from workshop.shell import ToolError
from workshop.stats import stats_data
from workshop.store import Run, Store
from workshop.tools import Conflict, Shadowed
from workshop.work_item_copy import NeedsYes

PLUGIN = Path(__file__).resolve().parent.parent
PAGE = Path(__file__).resolve().parents[3] / "docs/reference/run-files.md"
SAID = "Said another way."
ACTS = {"operator": {"act": ["fix", "resume"]}, "repos": {}}
AT = {"Stop": 0, "NeedsYes": 0, "_stop_run": 1, "_wait": 1, "_stopped": 2, "ask_again": 1}  # where the reason sits. The code is the next one
STEPS = ["build", "tasks", "qa", "ci", "ai-review", "fix-conflict", "mine"]
FILLS = [*STEPS, "ws-fd420d-de-1", "7", "/w/x", "a.py", "origin/main", "DE-1"]
CHANGED = "changed files, which would land in the PR"
ASK = "Ask: Which one?"
# The text of a place that builds it somewhere else.
TEXTS = {
    "gate": ["build needs your approval.", "The report needs your go: r.md"],
    "budget": ["It has spent $3.00 of its budget of $2.00."],
    "preflight": ["login: preflight failed, so qa didn't run. See r.", "login: preflight didn't finish in 2 minutes, so qa didn't run. See r."],
    "records-uncopied": ["Workshop can't copy the records of this run to /w: x. Retry the run if it stays stopped."],
    "question": ["build asks: Which API?"], "denied": ["build asks: x\n\nThe settings refused the agent git push before it asked."],
    "merge-offer": [ASK], "merge-ask": [ASK], "clash-ask": [ASK], "rules-gate": [f"{ASK} It went against the diff rules."], "protected-edit": [ASK], "fresh-read": ["The fresh read of this run advises to go on."],
}
# A stop whose word is picked as it runs, as (code, word, text).
PICKED = [
    ("broken", "time-limit", "build ran past its time limit. See r."),
    ("broken", "time-limit-changed", f"build ran past its time limit and {CHANGED}. See r."),
    ("broken", "time-limit-changed", f"qa ran past its time limit, and workshop couldn't check whether it {CHANGED}. See r."),
    ("broken", "qa-died", "qa process died without an exit code. See r."),
    ("broken", "command-died", "build process died without an exit code. See r."),
    ("broken", "command-died-changed", f"qa process died without an exit code and {CHANGED}. See r."),
    ("failed", "step-failed", "qa failed. See r.md."),
    ("failed", "step-failed-changed", f"qa failed. It {CHANGED}. See r.md."),
    ("report", "no-report", "build finished without writing build.md."),
    ("report", "api-error", "build finished without writing build.md, as its last turn ended on a passing API error: x"),
    ("report", "bad-report", "build finished without writing build.md, as its last turn ended on an API error: x"),
    ("report", "api-error", "build was cut off by a passing API error with its report begun, so it can be half done."),
    ("report", "bad-report", "build was cut off by the usage limit with its report begun, so it can be half done."),
    ("broken", "ci-pending", "CI hasn't finished after 30 minutes."),
    ("failed", "no-checks", "No checks ran on the fix."),
    ("rule", "read-only-changed", "build is read-only but changed files. Look in w."),
    ("rule", "left-behind", "build changed lockfiles: x. Workshop put them back."),
    ("rule", "left-behind", "build left processes running. Stop them, then retry: x"),
    ("on-hold", "note", "You stopped it at build with a note. `x` sets it going again."),
    ("on-hold", "note", "Done line 1 is saved, but the run couldn't go back to acceptance-tests: y."),
    ("on-hold", "note-spend", "It has spent $3.00 of its budget of $2.00.\n\nYou stopped it at build with a note."),
    ("on-hold", "note-cut", "The note at build was cut short. A retry starts the step again."),
]
ERRORS = [
    "open-pr failed: gh pr failed: HTTP 502: Bad Gateway", "ci failed: gh api failed: i/o timeout", "copilot failed: gh api failed: connection reset", "fix-conflict failed: gh pr failed: TLS handshake timeout",
    "build failed: x", "build failed: x. The agent sits at the auto-mode settings dialog. Press esc in its pane, then retry.", "restack failed: it has commits that aren't merged", "GitHub didn't merge it.", "Publishing to the PR failed: x",
    "The clone at /c has a tag named `origin/main`, which git reads in place of the branch on origin.", "The proof's base run can't be trusted.\n\nThe worktree still holds the base's files.",
    "The proof's hidden-1 run changed files.\n\nEach of these done lines failed", f"proof failed: it {CHANGED}\n\nEach of these done lines failed", "Something no one foresaw.",
]


def branches(node):
    """Each value a place can give, by the test that picks it."""
    if isinstance(node, ast.IfExp):
        test = ast.unparse(node.test)
        return {test: node.body, f"not {test}": node.orelse}
    return {"": node}


def value(node):
    if isinstance(node, ast.Constant):
        return node.value
    return ON_HOLD if isinstance(node, ast.Name) and node.id == "ON_HOLD" else None


@functools.cache  # it parses the whole source
def written():
    """Each stop the source words by name, as (code, word, text), and each place whose text can't be told."""
    shared = {name: text for file in ("reason_codes", "engine_base") for name, text in constants(ast.parse((PLUGIN / f"workshop/{file}.py").read_text(encoding="utf-8"))).items()}
    found, lost = [], []
    for path in sources():
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        known = shared | constants(tree)
        for call in (n for n in ast.walk(tree) if isinstance(n, ast.Call)):
            name = getattr(call.func, "id", getattr(call.func, "attr", ""))
            given = {k.arg: k.value for k in call.keywords}
            if name not in AT or "word" not in given or len(call.args) <= AT[name] + 1:
                continue
            reason, codes = call.args[AT[name]], branches(call.args[AT[name] + 1])
            shown, texts = ast.get_source_segment(source, reason), branches(reason)
            if shown.startswith('" ".join(said)') or "was cut off by" in shown:  # its word goes by what fills it, so `PICKED` has these
                continue
            for test, node in branches(given["word"]).items():
                word = value(node)
                if word is None:
                    continue
                ones = [TEXTS[word]] if word in TEXTS else [one for key, one in DYNAMIC.items() if shown.startswith(key)]
                text = sample(texts.get(test, texts.get("", reason)), known)
                said = ones[0] if ones else [] if text is None else [text]
                said = [f"{one} 1" for one in stop_reasons()] if "rule['stop']" in shown else said
                code = value(codes.get(test, codes.get("")))
                if not said or code is None:
                    lost.append(f"{path.name}:{call.lineno} {word}")
                found += [(code, word, one) for one in said if code is not None]
    return found, lost


def routed():
    """Each stop a pipeline's routes make, as (code, word, text)."""
    import tomllib

    steps = tomllib.loads((PLUGIN / "steps.toml").read_text(encoding="utf-8"))["step"]
    rows = [({"id": name, **step}, verdict, rule["stop"]) for name, step in steps.items() for verdict, rule in step.get("then", {}).items() if "stop" in rule]
    rows += [(step, verdict, rule["stop"]) for step in (RESTACK_STEP, AFTER_MERGE_STEP) for verdict, rule in step["then"].items() if "stop" in rule]
    rows += [({"id": "mine"}, verdict, "It stopped.") for verdict in ("REJECTED", "NEEDS_YOU", "FAILED")] + [({"id": "fix-conflict"}, "BLOCKED", "It stopped.")]  # a route of your own pipeline
    rows += [({"id": name}, verdict, "A conflict needs your call: a.py.") for name in ("mine", "ci", "fix-conflict") for verdict in ("REJECTED", "NEEDS_YOU", "FAILED", "BLOCKED")] + [({"id": "mine"}, "NEEDS_YOU", f"{REVIEW_CALL}.")]
    return [(route_code(step, verdict), route_word(step, verdict, text), f"{text} See r.md.") for step, verdict, text in rows]


def raised():
    return [(code, error_word(text, code), text) for text in ERRORS for code in ("broken", "failed", "changed", "rule", UNKNOWN)]


def stops():
    return written()[0] + routed() + PICKED + raised()


def held(kind, code, word, text, cap):
    return {"type": "held", "held_as": kind, "reason": text, "reason_code": code, "round_cap": cap, **({"reason_word": word} if word else {})}


def a_run(code, word, text, stands="stop", step="build"):
    return Run("r", "7", "/x", "main", {"name": "delivery", "steps": [{"id": step, "kind": "agent"}]}, stands=stands, reason=text, reason_code=code, reason_word=word)


def answers(code, word, text, step=""):
    """What each reader of a stop says of it."""
    step = step or text.partition(" ")[0]
    cap = is_cap(text, code, word)
    stop = held("stop", code, word, text, cap) | ({"cap_step": step} if word and cap else {})
    rule = rules.match(text, code, word)
    return {
        "group": kind_of(text, code, cap, word), "cap": cap, "caps": caps([{"type": "step", "step": step}, stop]),
        "rule": rule and rule.name, "in stops": wait_in_stops(text, code, word), "in trial": wait_in_trial(text, code, word),
        "operator": bool(operator.stopped(a_run(code, word, text))), "asked": bool(operator.question(a_run(code, word, text, "wait"))), "at cap": at_round_cap(a_run(code, word, text, step=step)),
    }


def old_answers(code, text):
    """The readers as they were: the two that changed are copied here, and the rest still take this path with no word."""
    rule = next((rule for rule in rules.RULES if code == RETRIES[rule.name][0] and re.match(RETRIES[rule.name][1], text)), None)
    mine = code in ("rounds", "gate", "fresh-read") or any(phrase in text for phrase in PERSON)
    return answers(code, "", text) | {"rule": rule and rule.name, "operator": not mine}


class EveryStop(unittest.TestCase):
    def test_each_word_has_a_stop_and_each_named_place_a_text(self):
        found, lost = written()
        self.assertEqual(lost, [])
        self.assertGreater(len(found), 90)
        words = {word for _, word, _ in stops()}
        self.assertEqual(sorted(word for word in WORDS if not word.startswith("raw-") and word not in words), [])

    def test_the_word_and_the_text_give_the_same_answers(self):
        """Old and new code agree, over each stop the source makes, with seeded values filled in."""
        pick = random.Random(1279)
        for code, word, text in stops():
            for turn in range(20):
                said = re.sub(r"(?<![\w.$-])(?<!Done line )1(?![\w.-])(?! (?:rounds|tries|bad|threads|minutes))", lambda _: pick.choice(FILLS), text) if turn else text
                if word == "round-cap":
                    said = f"{pick.choice(STEPS)} still says NEEDS_WORK after {turn} rounds."
                with self.subTest(word=word, text=said[:80]):
                    self.assertEqual(answers(code, word, said), old_answers(code, said))

    def test_a_raw_error_gets_the_word_that_reads_as_its_text(self):
        pick = random.Random(1279)
        starts = [*(f"{step} failed: " for step in STEPS), "Couldn't move ", "GitHub didn't merge ", "The proof's ", "Something "]
        parts = [*(f"{step} failed: " for step in STEPS), "gh pr failed: ", "HTTP 502 ", "i/o timeout ", "x ", "Couldn't move ", "GitHub didn't merge ", "The proof's ", ". See r.md. ", "\n", *(f"{phrase} " for phrase in PERSON)]
        for turn in range(2000):
            text = pick.choice(starts) + "".join(pick.choices(parts, k=pick.randint(0, 4)))  # an error starts as one, never as a gate's no does
            code = pick.choice(ERROR_CODES)
            with self.subTest(turn=turn, text=text, code=code):
                word = error_word(text, code)
                self.assertEqual(answers(code, word, text), old_answers(code, text))

    def test_new_wording_changes_no_answer(self):
        for name, word in WORDS.items():
            real = next((text for _, one, text in stops() if one == name), "build failed: x")
            for said in (real, "build still says NEEDS_WORK after 3 rounds. See r.", f"build failed: {MOVED}", ASK):
                with self.subTest(name, said=said):
                    step = said.partition(" ")[0]
                    self.assertEqual(answers(word.code, name, SAID, step), answers(word.code, name, said, step))

    def test_a_note_on_a_round_cap_keeps_the_cap_at_its_own_step(self):
        """A note takes the code of a stop and keeps its word, and it can move the run to another step."""
        for step, cap in (("ai-review", True), ("acceptance-tests", False)):
            for text in ("ai-review still says NEEDS_WORK after 3 rounds. See r.\n\nYou stopped it at ai-review with a note.", SAID):
                with self.subTest(step, text=text):
                    run = a_run(ON_HOLD, "round-cap", text, step=step)
                    run.capped_by = "ai-review"
                    self.assertEqual(at_round_cap(run), cap)

    def test_a_stop_at_a_prompt_is_told_by_its_word(self):
        self.assertTrue(waiting(a_run("question", "waiting", SAID)))
        self.assertFalse(waiting(a_run("question", "question", "Agent a is waiting for an answer in its pane.")))

    def test_a_word_of_the_persons_wins_no_retry(self):
        pick = random.Random(1279)
        texts = [text for _, _, text in stops()]
        mine = {name: word for name, word in WORDS.items() if word.person}
        for name, word in mine.items():
            for text in pick.sample(texts, 40):
                with self.subTest(name, text=text[:60]):
                    self.assertIsNone(rules.match(text, word.code, name))
                    self.assertEqual(operator.stopped(a_run(word.code, name, text)), "")

    def test_a_route_that_says_only_you_can_clear_it_is_yours_whatever_its_step(self):
        for name in ("mine", *dict.fromkeys(step for step, _ in ROUTE_WORDS)):
            for verdict in ("REJECTED", "NEEDS_YOU", "FAILED", "COULD_NOT_RUN", "BLOCKED"):
                for phrase in PERSON:
                    with self.subTest(name, verdict=verdict, phrase=phrase):
                        code, word = route_code({"id": name}, verdict), route_word({"id": name}, verdict, f"{phrase}.")
                        self.assertEqual((checked_word(word, code), WORDS[word].person, WORDS[word].rule), (word, True, ""))
                        self.assertEqual(operator.stopped(a_run(code, word, SAID)), "")

    def test_each_word_has_a_code_and_a_group_and_a_rule_there_are(self):
        groups = {kind for kind, _ in KINDS} | {group for group, _ in BY_CODE.values()} | {"other"}
        for name, word in WORDS.items():
            with self.subTest(name):
                self.assertIn(word.code, CODES)
                self.assertIn(word.group, groups)
                self.assertIn(word.rule, {"", *(rule.name for rule in rules.RULES)})
                self.assertFalse(word.rule and (word.person or word.code != RETRIES[word.rule][0]))

    def test_an_error_gets_its_word_where_the_run_stops(self):
        self.assertEqual(failed_word({"id": "open-pr"}, ToolError("gh pr failed: HTTP 502")), "raw-broken-tool-error-github")
        self.assertEqual(failed_word({"id": "build"}, Stop("It broke.", "broken", word="agent-gone")), "raw-broken-tool-error")
        self.assertEqual(failed_word({"id": "build"}, Shadowed("x")), "raw-changed-tool-error")
        self.assertEqual(NeedsYes("x", "rule", word="work-item-changed").reason_word, "work-item-changed")

    def test_a_word_not_listed_or_for_another_code_is_refused(self):
        for word, code in (("made-up", "broken"), ("agent-gone", "failed"), ("raw-broken-ci", "failed")):
            with self.subTest(word), self.assertRaisesRegex(ValueError, "isn't the word"):
                Stop("Stop.", code, word=word)

    def test_the_page_lists_the_words_as_the_code_does(self):
        section = PAGE.read_text(encoding="utf-8").split("## The word of a stop\n")[1].split("\n## ")[0]
        listed = re.findall(r"^\| `([a-z0-9-]+)` \| (.+?) \| (.+?) \| (.+?) \| (yes|no) \|$", section, re.M)
        self.assertEqual(
            {name: tuple(rest) for name, *rest in listed},
            {name: (f"`{word.code}`", word.group, f"`{word.rule}`" if word.rule else "none", "yes" if word.person else "no") for name, word in WORDS.items()},
        )


class Words(Case):
    claude = test_operator.Operator.claude

    def setUp(self):
        super().setUp()
        self.calls, self.tagged, self.reply = [], [], {"retry": True, "why": "It looks passing.", "answer": "", "suggest": "Yours."}
        self.tools.claude = self.claude

    def saved(self, run):
        return self.engine.store.load(run.repo, run.key)

    def last(self, run, kind):
        return [e for e in self.engine.store.events(run) if e.get("held_as") == kind][-1]

    def test_the_run_file_and_the_event_carry_the_word(self):
        for stops_it, kind in (("_stop_run", "stop"), ("_wait", "wait")):
            with self.subTest(kind):
                self.setUp()
                run = self.start()
                getattr(self.engine, stops_it)(run, "It broke.", "broken", word="agent-gone")
                self.engine.save(run)
                self.assertEqual((self.saved(run).reason_word, self.last(run, kind)["reason_word"]), ("agent-gone", "agent-gone"))
        self.assertIn("reason_word", EVENTS["held"].optional)
        self.assertNotIn("reason_word", EVENTS["held"].required)

    def test_each_act_that_sets_a_run_going_clears_the_word(self):
        def asked():
            run = self.start()
            (self.kept() / "ask.md").write_text(f"{ASK}\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
            self.tools.statuses[run.agent] = "idle"
            return self.engine.advance(run)

        def gate():
            run = self.stop_gone(self.start())
            run.pipeline["steps"].insert(run.step, {"id": "yes", "stage": "plan", "kind": "gate", "report": "tasks", "go": "Go", "change": "Change"})
            self.engine.save(run)
            return self.engine.retry(run)

        for act, stop, word, goes in (
            ("retry", lambda: self.stop_gone(self.start()), "agent-gone", lambda run: self.engine.retry(run)),
            ("pass", lambda: self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: BLOCKED\n"), "needs-clarifying", lambda run: self.engine.accept(run)),
            ("answer", asked, "question", lambda run: self.engine.answer(run, "Yes.")),
            ("yes", gate, "gate", lambda run: self.engine.approve(run)),
            ("send back", lambda: self.stop_gone(self.to_verify()), "agent-gone", lambda run: self.engine.retry(run, to="build")),
        ):
            with self.subTest(act):
                self.setUp()
                run = stop()
                self.assertEqual(self.saved(run).reason_word, word)
                run = goes(self.saved(run))
                self.assertEqual((run.stands, self.saved(run).reason_word), ("working", ""), run.reason)

    def test_no_stop_of_the_persons_is_retried_by_the_timer_or_the_operator(self):
        real = {phrase: next((one for one in stops() if phrase in one[2]), None) for phrase in PERSON}
        made = {
            "couldn't move onto the PR below": ("conflict", "restack-failed", "The branch couldn't move onto the PR below it. See r.md."),
            "preflight failed": ("failed", "preflight", "login: preflight failed, so qa didn't run. See r."),
            "preflight didn't finish": ("failed", "preflight", "login: preflight didn't finish, so qa didn't run. See r."),
        }
        for phrase, found in real.items():
            code, word, text = found or made[phrase]
            with self.subTest(phrase, word=word):
                self.setUp()
                self.assertTrue(WORDS[word].person, word)
                run = self.start()
                self.engine._stopped(run, run.current, text, code, word=word)
                self.engine.save(run)
                state_root().mkdir(parents=True, exist_ok=True)
                tick.tick(self.engine, ACTS)
                tick.ask_operator(self.engine, ACTS)
                self.assertEqual((self.saved(run).stands, self.saved(run).reason, self.calls), ("stop", text, []))
                self.assertFalse({"ruled", "operator_acted", "retried"} & {e["type"] for e in self.engine.store.history()})

    def test_a_conflict_left_to_you_stays_yours_under_a_step_id_of_your_own(self):
        own = load("fix-conflict")
        own["steps"][0]["id"] = "merge-base"
        for files in (["a.py"], []):  # with none named, git refused the merge
            with self.subTest(files=files):
                self.setUp()
                run = self.to_verify()
                with mock.patch("workshop.engine_keeping.load", return_value=own), mock.patch.object(self.tools, "merge_in", side_effect=Conflict("x"), create=True):
                    self.engine._add_clash_fix(run, Path(run.worktree), "newbase", files)
                run = self.engine.advance(run)
                self.assertEqual(run.current["id"], "merge-base")
                run = self.finish_agent(run, run.step_agent, "merge-base", "VERDICT: NEEDS_YOU\n")
                self.assertTrue(run.reason.startswith("A conflict needs your call"), run.reason)
                state_root().mkdir(parents=True, exist_ok=True)
                tick.tick(self.engine, ACTS)
                tick.ask_operator(self.engine, ACTS)
                self.assertEqual((self.saved(run).stands, self.saved(run).reason_word, self.calls), ("stop", "route-question-yours", []))

    def test_a_note_on_any_stop_or_wait_counts_as_its_text_does(self):
        run = self.start()
        for code, word, text in stops():
            if code == ON_HOLD:
                continue
            with self.subTest(word, text=text[:60]):
                reason = f"{text}\n\nYou stopped it at build with a note."
                self.engine._stop_run(run, reason, ON_HOLD, word=word)
                event = self.last(run, "stop")
                self.assertEqual((run.reason_word, event["cap_step"]), (word, ""))
                self.assertEqual(kind_of(event["reason"], event["reason_code"], event["round_cap"], event["reason_word"]), kind_of(reason, ON_HOLD, False))

    def test_a_stop_of_two_faults_is_the_persons(self):
        for code, word, text in (one for one in PICKED if CHANGED in one[2]):
            with self.subTest(word):
                self.assertTrue(WORDS[word].person)
                self.assertIsNone(rules.match(text, code, word))

    def test_hold_keeps_the_word_and_a_new_stop_under_it_sets_its_own(self):
        run = self.stop_gone(self.start())
        hold.hold(self.engine, ["hold", run.key, "Design is open"])
        self.assertEqual(self.saved(run).reason_word, "agent-gone")
        run = self.saved(run)
        self.engine._stop_run(run, "The branches clash.", "conflict", word="conflict-call")
        self.engine.save(run)
        self.assertEqual(self.saved(run).reason_word, "conflict-call")
        hold.hold(self.engine, ["hold", "off", run.key])
        self.assertEqual((self.saved(run).reason_code, self.saved(run).reason_word), ("conflict", "conflict-call"))

    def test_a_retry_that_cant_start_stops_with_the_word_of_the_first_stop(self):
        for old in (False, True):
            with self.subTest(old=old):
                self.setUp()
                run = self.start()
                first = "build ran past its time limit. See r."
                run.restarted = [run.current["id"], rules.TIME.name, first, *([] if old else ["time-limit"])]
                try:
                    raise ToolError("herdr is away")
                except ToolError as failed:
                    self.engine._stopped(run, run.current, "tasks failed: herdr is away", "broken", word=failed_word(run.current, failed))
                self.assertEqual((run.stands, run.reason, run.reason_word), ("stop", first, "" if old else "time-limit"))

    def test_a_denied_command_leaves_the_word_out_of_the_event(self):
        run = self.start()
        self.engine._stopped(run, run.current, "tasks failed: x", "broken", word="raw-broken-tool-error")
        self.assertIn("reason_word", self.last(run, "stop"))
        self.setUp()
        run = self.start()
        with mock.patch.object(self.engine, "_outward", return_value="git push --force"):
            self.engine._stop_run(run, "tasks failed: x", "broken", word="raw-broken-tool-error")
        event = self.last(run, "stop")
        self.assertEqual(event["reason_word"], "")
        self.assertEqual((run.reason_word, kind_of(event["reason"], event["reason_code"], event["round_cap"], event["reason_word"])), ("raw-broken-tool-error", "other"))

    def test_a_real_round_cap_names_the_step_that_hit_it(self):
        run = self.start()
        run.capped_by = "ai-review"
        self.engine._stop_run(run, "ai-review still says NEEDS_WORK after 3 rounds.", "rounds", word="round-cap")
        event = self.last(run, "stop")
        self.assertEqual((event["cap_step"], event["round_cap"]), ("ai-review", True))


class Notes(test_note.Noted):
    def test_a_note_keeps_the_word_of_the_stop_before_it(self):
        for word, kept in (("agent-gone", "agent-gone"), ("", "")):
            with self.subTest(word=word):
                self.setUp()
                run = self.stop_gone(self.to_build())
                run.reason_word = word
                self.engine.save(run)
                run = self.leave("--stop", "--done-line", "1", test_note.NEW)
                self.assertEqual((run.stands, run.reason_word), ("stop", kept), run.reason)

    def test_a_note_on_a_run_that_waits_at_a_gate_is_no_no_in_the_figures(self):
        run = self.stop_gone(self.to_build())
        run.pipeline["steps"].insert(run.step, {"id": "yes", "stage": "plan", "kind": "gate", "report": "tasks", "go": "Go", "change": "Change"})
        self.engine.save(run)
        self.assertEqual(self.engine.retry(run).reason_word, "gate")
        run = self.leave("--done-line", "1", test_note.NEW)
        event = [e for e in self.engine.store.events(run) if e.get("held_as") == "stop"][-1]
        self.assertEqual((run.stands, run.reason_word, event["reason_code"], event["reason_word"]), ("stop", "gate", ON_HOLD, ""), run.reason)
        self.assertEqual(list(stats_data([event])["stops"]), ["other"])

    def test_a_note_that_stops_a_running_run_has_the_word_for_a_note(self):
        self.to_build()
        run = self.leave("--stop", "--no-done-line")
        event = [e for e in self.engine.store.events(run) if e.get("held_as") == "stop"][-1]
        self.assertEqual((run.reason_word, event["reason_word"]), ("note", "note"))

    def test_a_note_cut_short_has_a_word_that_fits_its_text(self):
        for stopped in (False, True):
            with self.subTest(stopped=stopped):
                self.setUp()
                run = self.to_build()
                if stopped:
                    self.stop_gone(run)
                with mock.patch.object(type(self.engine), "_send_back", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
                    self.leave("--done-line", "1", test_note.NEW)
                run = self.load()
                self.assertEqual((run.stands, "cut short" in run.reason, run.reason_word), ("stop", True, "agent-gone" if stopped else "note-cut"), run.reason)


class Files(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name))

    def test_a_saved_run_loads_with_the_same_word_code_and_text(self):
        """Round trip, over seeded made-up runs, on hold and not."""
        pick = random.Random(1279)
        for turn in range(300):
            name = pick.choice(list(WORDS))
            code = WORDS[name].code
            stopped, on_hold = pick.random() < 0.8, pick.random() < 0.3
            text = "".join(pick.choices("aé \n`\"\\{}", k=pick.randint(0, 30)))
            run = a_run(ON_HOLD if on_hold and stopped else code if stopped else "", name if stopped else "", text if stopped else "", pick.choice(["stop", "wait"]) if stopped else "working")
            if on_hold and stopped:
                run.hold_reason, run.code_before_hold = "Mine.", code
            with self.subTest(turn=turn, word=name):
                self.store.save(run)
                found = self.store.load("r", "7")
                self.assertEqual((found.reason_word, found.reason_code, found.reason), (run.reason_word, run.reason_code, run.reason))
                self.assertEqual(asdict(found), asdict(run))

    def test_a_run_that_goes_on_never_has_a_word(self):
        """Over seeded made-up runs, each with a word it must not keep: as it's saved, as it loads and as a limit holds it or lets it go."""
        pick = random.Random(1279)
        file = self.store.root / "runs/r--7.json"
        for turn in range(300):
            word, code = pick.choice(list(WORDS)), pick.choice(["", *CODES])
            run = a_run(code, word, "", pick.choice(["working", "finished"]))
            run.held, run.hold_reason = pick.choice(["", "GitHub's hourly limit holds it."]), pick.choice(["", "Mine."])
            run.code_before_hold, run.reason_word = pick.choice(["", *CODES]), word  # set here, as a run drops it as it's made
            with self.subTest(turn=turn, word=word, code=code, stands=run.stands, held=run.held, hold=run.hold_reason):
                self.store.save(run)
                saved = json.loads(file.read_text(encoding="utf-8"))
                self.assertEqual((run.reason_word, saved["reason_word"]), ("", ""))
                file.write_text(json.dumps(saved | {"reason_word": word}), encoding="utf-8")
                self.assertEqual(self.store.load("r", "7").reason_word, "")
                run = a_run(code, "", "", "working")
                run.reason_word = word
                run.hold_back(*pick.choice([("",), ("The usage limit holds it.", "usage"), ("Another run changes a.py.", "files")]))
                self.assertEqual(run.reason_word, "")

    def test_an_odd_word_reads_as_none(self):
        for bad in (None, 7, ["gate"], {"gate": 1}, "", "no-such-word"):
            with self.subTest(bad=bad):
                run = a_run("broken", "", "Agent a has gone, so x.")
                self.store.save(run)
                file = self.store.root / "runs/r--7.json"
                file.write_text(json.dumps(json.loads(file.read_text(encoding="utf-8")) | {"reason_word": bad}), encoding="utf-8")
                self.assertEqual(self.store.load("r", "7").reason_word, "")
                self.assertEqual(kind_of("Agent a has gone, so x.", "broken", False, bad), "agent gone")
                self.assertTrue(rules.match("Agent a has gone, so x.", "broken", bad))


class Figures(unittest.TestCase):
    def test_the_figures_are_the_same_logged_with_words_and_without(self):
        made = []
        for n, (code, word, text) in enumerate(stops()):
            key, kind = f"k{n % 7}", "wait" if code in ("question", "denied", "budget", "gate", "clash") else "stop"
            step = text.partition(" ")[0]
            at = {"at": f"2026-12-{1 + n % 27:02}T10:00:00Z", "repo": "r", "key": key}
            made.append({**at, **logged_as("step"), "step": step, "verdict": "DONE"})
            made.append({**at, **logged_as(kind), "reason": text, "reason_code": code, "round_cap": is_cap(text, code, word), "step": step, "reason_word": word, "cap_step": step})
        plain = [*log(False), *({k: v for k, v in e.items() if k not in ("reason_word", "cap_step")} for e in made)]
        old = [{k: v for k, v in e.items() if k not in ("reason_code", "round_cap")} for e in plain]
        worded = [*log(False), *made]
        self.assertNotEqual(plain, worded)
        for name, events in (("new", plain), ("old", old)):
            with self.subTest(name):
                self.assertEqual(caps([e for e in events if e["key"] == "k0"]).keys(), caps([e for e in worded if e["key"] == "k0"]).keys())
        self.assertEqual(json.dumps(stats_data(worded)), json.dumps(stats_data(plain)))
        self.assertEqual((figures(worded), trial.stops(worded), caps(worded)), (figures(plain), trial.stops(plain), caps(plain)))


if __name__ == "__main__":
    unittest.main()

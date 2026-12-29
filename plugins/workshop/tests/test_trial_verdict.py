import isolation  # noqa: F401
import contextlib
import io
import json
import os
import random
import sys
import tempfile
import unittest
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop import events as event_table, pipeline  # noqa: E402
from workshop.__main__ import main  # noqa: E402
from workshop.events import ended_as  # noqa: E402
from workshop.features import otel, trial, verdict  # noqa: E402
from workshop.store import Run, Store  # noqa: E402
from cli_patch import cli_patch  # noqa: E402

SETTINGS = {"model": "opus", "effort": "medium", "share": 50}
STEP = {"id": "build", "model": "sonnet", "effort": "high"}


def ev(kind, key, **fields):
    return {"at": "2026-12-10T00:00:00Z", "type": kind, "repo": "alpha", "key": key, **fields}


def drawn(arm, settings=SETTINGS, step=STEP):
    """What a run logs on each step event, from the draw itself."""
    with mock.patch.object(trial.scoring.RNG, "random", return_value={"trial": 0.0, "main": 0.999}[arm]):
        return trial.draw(step | {"trial": settings})


def old(arm):
    """What a run logged before a trial had a hash."""
    return {"arm": arm, "model": {"main": "sonnet", "trial": "opus"}[arm], "share": 50}


def run(key, arm, usd=10.0, bugs=0, red=0, checked=True, ended=True, rounds=1, on=None):
    """One run: its build, the red CI rounds, its PR and the second check of it."""
    on, pr = on or drawn(arm), f"https://github.com/o/r/pull/{key}"
    found = [ev("claimed", key)]
    for n in range(rounds):
        found += [ev("step", key, step="build", state="running", **on), ev("spent", key, step="build", usd=None if usd is None else usd / rounds, minutes=2.0, tokens_in=1, tokens_out=1), ev("step", key, step="build", state="done", verdict="", **on)]
    found += [ev("step", key, step="open-pr", state="done", pr=pr), *(ev("step", key, step="ci", state="done", verdict="FAILED") for _ in range(red))]
    if ended:
        found.append(ev("finished", key, pr=pr))
    if checked:
        found.append(ev("second_ai_verdict", f"rev-{key}", verdict="PASS", blocking=[f"F{n}" for n in range(bugs)], head="h"))
    return found


def arms(main, other, count=20, **more):
    """`count` runs in each arm. A figure that is a function takes the number of the run."""
    log = []
    for n in range(count):
        for arm, how in (("main", main), ("trial", other)):
            log += run(f"{n + 1}{'0' if arm == 'main' else '1'}", arm, **{name: value(n) if callable(value) else value for name, value in (more | how).items()})
    return log


def around(usd):
    return lambda n: usd + n % 5 - 2  # a spread of 2 either way


def judged(log):
    one, = verdict.trials(log)
    return one


def of(settings=SETTINGS, step=STEP, count=20):
    """`count` ended runs in each arm of a trial of these settings."""
    return [e for n in range(count) for arm in ("main", "trial") for e in run(f"{n + 1}{int(arm == 'trial')}", arm, on=drawn(arm, settings, step))]


def stamp(at, events):
    return [e | {"at": at} for e in events]


NOW = datetime.fromisoformat("2026-12-11T00:00:00Z").timestamp()


class Verdicts(unittest.TestCase):
    def test_a_known_winner_is_named(self):
        dear, cheap = {"usd": around(12)}, {"usd": around(6)}
        for name, log, wanted in (
            ("the trial is cheaper", arms(dear, cheap), "keep the trial"),
            ("it is dearer", arms(cheap, dear), "keep main"),
            ("it is cheaper with more later bugs", arms(dear, cheap | {"bugs": lambda n: 2 + n % 2}), "keep main"),
            ("it is cheaper with more red CI", arms(dear, cheap | {"red": 1}), "keep main"),
        ):
            with self.subTest(name):
                one = judged(log)
                self.assertEqual((one["verdict"], one["runs_to_come"], one["main_runs"], one["trial_runs"]), (wanted, 0, 20, 20))

    def test_equal_arms_have_no_winner(self):
        for name, log, wanted in (("the same each run", arms({}, {}), "no difference"), ("a small spread", arms({"usd": around(12)}, {"usd": around(12)}), "no difference"), ("a wide spread", arms({"usd": lambda n: 1 + n * n}, {"usd": lambda n: 1 + n * n}), "too early")):
            with self.subTest(name):
                one = judged(log)
                self.assertEqual((one["verdict"], one["gap"]), (wanted, 0))
                self.assertEqual(one["runs_to_come"] > 0, wanted == "too early")

    def test_a_guard_with_a_worse_mean_blocks_a_win_until_its_range_is_clear(self):
        one = judged(arms({"usd": around(12), "bugs": lambda n: n % 2}, {"usd": around(6), "bugs": lambda n: n % 2 + (n % 5 == 0)}))
        self.assertLess(one["figures"]["later_bugs"]["low"], 0)
        self.assertEqual(one["verdict"], "too early")
        self.assertGreater(one["runs_to_come"], 0)

    def test_the_range_is_a_normal_95_percent_one(self):
        one = judged(arms({"usd": around(12)}, {"usd": around(6)}))
        half = 1.96 * (2 * (40 / 19) / 20) ** 0.5  # each arm: 20 runs, squares that add up to 40
        self.assertAlmostEqual(one["low"], -6 - half, places=3)
        self.assertAlmostEqual(one["high"], -6 + half, places=3)

    def test_a_thin_arm_is_too_early_and_says_about_how_many_runs_it_needs(self):
        cheaper = [{"usd": 12.0}, {"usd": 6.0}]
        for name, log, runs, more in (
            ("nine runs in each", arms(*cheaper, count=9), (9, 9), 2),
            ("one arm alone", [e for n in range(12) for e in run(f"{n + 1}", "main")], (12, 0), 20),
            ("no ended run", arms(*cheaper, ended=False), (0, 0), 20),
            ("no checked PR", arms(*cheaper, checked=False), (20, 20), 20),
            ("no checked PR on one arm", arms(cheaper[0], cheaper[1] | {"checked": False}), (20, 20), 20),
            ("half the PRs checked", arms(*cheaper, count=16, checked=lambda n: n % 2 == 0), (16, 16), 8),
        ):
            with self.subTest(name):
                one = judged(log)
                self.assertEqual((one["verdict"], (one["main_runs"], one["trial_runs"]), one["runs_to_come"]), ("too early", runs, more))
                self.assertIn(f"Verdict: too early, about {more} more runs to come", verdict.render([one]))

    def test_a_guard_that_no_run_has_a_value_for_holds_the_verdict_until_guards_leaves_it_out(self):
        dear, cheap, said = {"usd": around(100)}, {"usd": around(10)}, "No ended run has a value for later bugs a checked PR. If none ever will, leave `later_bugs` out of `guards`"
        left_out = run("999", "main", ended=False, on=drawn("main", SETTINGS | {"guards": ["ci_failures"]}))
        for name, log, wanted in (
            ("a dearer trial", arms(cheap, dear, checked=False), "keep main"),
            ("a cheaper one", arms(dear, cheap, checked=False), "keep the trial"),
            ("a cheaper one with more red CI", arms(dear, cheap | {"red": 1}, checked=False), "keep main"),
        ):
            with self.subTest(name):
                one = judged(log)
                self.assertEqual((one["verdict"], one["guards"], one["no_value"]), ("too early", ["later_bugs", "ci_failures"], ["later_bugs"]))
                self.assertIn(said, verdict.render([one]))
                one = judged(log + left_out)
                self.assertEqual((one["verdict"], one["main_runs"], one["trial_runs"], one["guards"], one["no_value"]), (wanted, 20, 20, ["ci_failures"], []))
                self.assertNotIn("No ended run has", verdict.render([one]))
        for name, log in (("every PR checked", arms(dear, cheap)), ("one arm checked", arms(dear, cheap | {"checked": False})), ("no ended run", arms(dear, cheap, ended=False, checked=False))):
            with self.subTest(name):
                one = judged(log)
                self.assertEqual((one["guards"], one["no_value"]), (["later_bugs", "ci_failures"], []))
                self.assertNotIn("No ended run has", verdict.render([one]))

    def test_a_small_share_takes_more_runs_to_fill_its_arm(self):
        log = [e for n in range(9) for arm in ("main", "trial") for e in run(f"{n + 1}{int(arm == 'trial')}", arm, on=drawn(arm, SETTINGS | {"share": 20}))]
        self.assertEqual(judged(log)["runs_to_come"], 5)

    def test_the_runs_still_to_come_settle_it_where_the_gap_stays(self):
        spread = {"usd": lambda n: n % 5 * 10}
        more = judged(arms(spread, spread))["runs_to_come"]
        self.assertEqual([judged(arms(spread, spread, count=20 + n))["verdict"] for n in (more // 4, more // 2 + 5)], ["too early", "no difference"])

    def test_an_unpriced_run_is_left_out_of_the_cost_and_said(self):
        one = judged(arms({"usd": 12.0}, {"usd": lambda n: None if n < 3 else 6.0}))
        cost = one["figures"]["cost"]
        self.assertEqual((cost["trial"], cost["trial_n"], one["trial_runs"], one["no_price"]), (6.0, 17, 20, 3))
        self.assertIn("3 runs left out of the cost", verdict.render([one]))

    def test_the_line_of_the_newest_run_decides(self):
        log = arms({"usd": 12.0, "rounds": 1}, {"usd": 6.0, "rounds": 3})
        self.assertEqual(judged(log)["verdict"], "keep the trial")
        newest = run("999", "main", ended=False, on=drawn("main", SETTINGS | {"share": 20, "runs": 5, "decides": "rounds", "guards": ["stops"]}))
        one = judged(log + newest)
        self.assertEqual((one["verdict"], one["decides"], one["guards"], one["gap"]), ("keep main", "rounds", ["stops"], 2))

    def test_a_run_that_changed_arm_counts_in_neither(self):
        log = [*run("1", "main"), *run("2", "trial")]
        moved = [ev("claimed", "3"), ev("step", "3", step="build", state="running", **drawn("trial")), ev("step", "3", step="build", state="running", **drawn("main")), ev("finished", "3", pr="")]
        one = judged(log + moved)
        self.assertEqual((one["main_runs"], one["trial_runs"], one["moved"]), (1, 1, 1))


class Trials(unittest.TestCase):
    def test_older_runs_join_the_trial_that_names_no_effort(self):
        plain = {"model": "opus", "share": 50}
        before = [e for n in range(10) for arm in ("main", "trial") for e in run(f"{n + 1}{int(arm == 'trial')}", arm, on=old(arm))]
        self.assertEqual([(one["trial"], one["main_runs"], one["decides"]) for one in verdict.trials(before)], [("", 10, "cost")])
        same, climbing = run("900", "trial", on=drawn("trial", plain)), run("901", "trial")
        found = {one["trial"]: (one["main_runs"], one["trial_runs"]) for one in verdict.trials([*before, *same, *climbing])}
        self.assertEqual(found, {trial.trial_id(plain): (10, 11), trial.trial_id(SETTINGS): (0, 1)})
        other = run("902", "trial", on=drawn("trial", {"model": "fable", "share": 50}))
        self.assertEqual(sorted(one["trial_runs"] for one in verdict.trials([*before, *other])), [1, 10])
        later = run("903", "trial", on=drawn("trial", plain | {"later": True}))
        self.assertEqual(sorted(one["trial_runs"] for one in verdict.trials([*before, *later])), [1, 10])
        mains = [e for e in before if e["key"].endswith("0")]
        self.assertEqual([(one["main_runs"], one["trial_runs"]) for one in verdict.trials([*mains, *other])], [(10, 1)])

    def test_two_trials_with_no_hash_have_a_name_each_and_the_newest_run_ranks_first(self):
        other = [e | ({"step": "ai-review"} if e.get("step") == "build" else {}) for e in run("2", "main", on=old("main"))]
        found = {one["trial_name"]: one["rank"] for one in (verdict.logged(one, NOW) for one in verdict.trials([*run("1", "main", on=old("main")), *other]))}
        self.assertEqual(found, {"build, no hash": 2, "ai-review, no hash": 1})

    def test_what_makes_a_new_trial(self):
        base = {"model": "opus", "effort": "low", "prompt": "a.md", "again": "b.md", "share": 50}
        for key, new, differs in (("model", "fable", True), ("effort", "high", True), ("prompt", "c.md", True), ("again", "c.md", True), ("later", True, True), ("later", False, False), ("share", 10, False), ("runs", 9, False), ("decides", "stops", False), ("guards", [], False), ("why", "to see", False), ("why", "", False)):
            with self.subTest(key=key, new=new):
                self.assertEqual(trial.trial_id(base | {key: new}) != trial.trial_id(base), differs)


class Words(unittest.TestCase):
    def test_what_we_test_names_the_step_and_what_each_arm_runs_on(self):
        for name, settings, on in (
            ("a model", {"model": "opus", "share": 50}, ("opus at high", "sonnet at high")),
            ("an effort", {"effort": "medium", "share": 50}, ("sonnet at medium", "sonnet at high")),
            ("a prompt", {"prompt": "light.md", "again": "light-2.md", "share": 50}, ("sonnet at high with light.md, then light-2.md in later rounds", "sonnet at high with build.md")),
        ):
            with self.subTest(name):
                one = judged(of(settings, STEP | {"prompt": "build.md"}))
                self.assertEqual(one["tests"], f"The build step. The trial arm runs on {on[0]}. The main arm runs on {on[1]}.")
                self.assertEqual(one["trial_title"], f"build: {on[0]} against {on[1]}")
        later = judged(of(SETTINGS | {"later": True}))
        self.assertIn("The trial starts at round 2.", later["tests"])

    def test_runs_in_cells_that_differ_are_joined_with_or(self):
        other = run("900", "main", on=drawn("main", step=STEP | {"model": "fable"}))
        self.assertIn("The main arm runs on sonnet at high or fable at high.", judged(of() + other)["tests"])

    def test_what_we_expect_and_what_wins_follow_decides_and_guards(self):
        one = judged(of(SETTINGS | {"decides": "rounds", "guards": ["stops", "minutes"]}))
        self.assertEqual(one["expects"], "A lower figure on the trial arm: rounds of the step.")
        self.assertIn("the gap in rounds of the step is below 0", one["wins"])
        self.assertIn(f"a mean over {verdict.SMALL:.0%} worse. Guards: stops for you, minutes of the run.", one["wins"])
        self.assertIn(f"each arm needs {verdict.LEAST} values", one["wins"])
        self.assertNotIn("guard", judged(of(SETTINGS | {"guards": []}))["wins"])
        with mock.patch.multiple(verdict, LEAST=7, SMALL=0.5):
            moved = judged(of())["wins"]
        self.assertIn("over 50% worse", moved)
        self.assertIn("needs 7 values", moved)

    def test_the_start_date_is_the_day_of_the_first_run_that_counts(self):
        restarted = stamp("2026-12-01T00:00:00Z", run("1", "main", ended=False)) + stamp("2026-12-09T00:00:00Z", run("1", "main"))
        both = run("2", "main", ended=False)[:2] + [ev("step", "2", step="build", state="running", **drawn("trial")), ev("finished", "2", pr="")]
        going = stamp("2026-12-07T23:59:59Z", run("3", "trial", ended=False))
        self.assertEqual(judged(restarted + stamp("2026-12-02T00:00:00Z", both) + going)["started"], "2026-12-07")
        self.assertEqual(judged(both)["started"], "none yet")
        self.assertNotIn("weren't logged", judged(both)["tests"].replace("settings that weren't logged", ""))

    def test_a_trial_with_no_run_that_counts_still_says_what_each_arm_runs_on(self):
        claimed, running = ev("claimed", "1"), lambda on: ev("step", "1", step="build", state="running", **on)
        logged = "The build step. The trial arm runs on opus at medium. The main arm runs on sonnet at high."
        to_main = drawn("trial") | trial.main_arm(STEP | {"trial": SETTINGS})  # as the engine writes a move
        for name, log, words in (
            ("a run moved to main", [claimed, running(drawn("trial")), running(to_main)], logged),
            ("a start replaced before its draw", [claimed, running(drawn("trial")), claimed], logged),
            ("a move from before the settings were logged", [claimed, running(old("trial")), running(old("main"))], "The build step. The trial arm runs on opus. The main arm runs on sonnet. Other settings of this trial weren't logged."),
        ):
            with self.subTest(name):
                one = judged(log)
                self.assertEqual((one["tests"], one["started"], one["runs"]), (words, "none yet", 0))

    def test_the_settings_of_runs_that_count_go_before_those_of_runs_that_do_not(self):
        replaced = run("900", "main", ended=False, on=drawn("main", step=STEP | {"model": "fable"})) + [ev("claimed", "900")]
        self.assertEqual(judged(of() + replaced)["tests"], judged(of())["tests"])

    def test_why_comes_from_the_newest_run_and_leaves_the_trial_the_same(self):
        log = of(SETTINGS | {"why": "old words"})
        self.assertEqual(judged(log)["why"], "old words")
        newer = run("900", "main", on=drawn("main", SETTINGS | {"why": "new words"}))
        self.assertEqual(judged(log + newer)["why"], "new words")
        self.assertEqual(judged(log + run("900", "main"))["why"], "")

    def test_runs_drawn_with_no_settings_get_words_and_a_new_draw_fills_them_in(self):
        log = [e for n, arm in enumerate(("main", "trial")) for e in run(str(n + 1), arm, on=old(arm))]
        one = judged(log)
        self.assertEqual(one["tests"], "The build step. The trial arm runs on opus. The main arm runs on sonnet. Other settings of this trial weren't logged.")
        filled = judged(log + run("3", "trial", on=drawn("trial", {"model": "opus", "share": 50})))["tests"]
        self.assertEqual(filled, "The build step. The trial arm runs on opus at high. The main arm runs on sonnet at high.")

    def test_why_reads_back_from_the_event_as_the_config_has_it(self):
        dice = random.Random(1619)
        pieces = ('"', "'", "`", "{{ }}", "{{ .host }}", "<b>", "</b>", "\\", "ā", "č", "ē", "ģ", "ī", "ķ", "ļ", "ņ", "š", "ū", "ž", " ", "word", "=", "|", "$", "%", ";", "&")
        table = event_table.table()
        with tempfile.TemporaryDirectory() as tmp:
            for n in range(200):
                why = ("w" + "".join(dice.choice(pieces) for _ in range(dice.randint(0, 80))))[:200]
                step = STEP | {"fresh": True, "trial": SETTINGS | {"why": why}}
                pipeline._check_trial("p.build", step)
                store, going = Store(Path(tmp, str(n))), Run("alpha", "1", "/r", "main", {"steps": []})
                going.arms["build"] = drawn("main", step["trial"])
                store.event(going, "claimed", override=False, restart=False)
                store.event(going, "step", step="build", state="running")
                store.note("workshop", "trial", "trial_verdict", **verdict.logged(judged(store.history()), NOW))
                *_, ran, looked = store.history()
                self.assertEqual(looked["why"], why)
                self.assertIn({"key": "why", "value": {"stringValue": why}}, otel.record(looked, table, 0)["attributes"])
                self.assertNotIn("why", [one["key"] for one in otel.record(ran, table, 0)["attributes"]])


class State(unittest.TestCase):
    def test_each_verdict_has_its_state(self):
        dear, cheap = {"usd": around(12)}, {"usd": around(6)}
        for log, state in ((arms(dear, cheap), "Proven better"), (arms(cheap, dear), "Proven worse"), (arms(dear, dear), "Proven about the same"), (arms(dear, cheap, count=9), "Not proven yet")):
            with self.subTest(state):
                one = judged(log)
                self.assertEqual((one["state"], one["state_line"]), (state, state))

    def test_the_line_names_the_guard_that_decides(self):
        dear, cheap, some = {"usd": around(12)}, {"usd": around(6)}, {"bugs": lambda n: n % 2}
        for name, log, line in (
            ("worse by a guard", arms(dear, cheap | {"bugs": lambda n: 2 + n % 2}), "Proven worse, because of the guard later bugs a checked PR (gap +2.50)"),
            ("a guard holds back a win", arms(dear | some, cheap | {"bugs": lambda n: n % 2 + (n % 5 == 0)}), "Not proven yet, because of the guard later bugs a checked PR (gap +0.20)"),
            ("a guard short of values", arms(dear, cheap, checked=False), "Not proven yet, because of the guard later bugs a checked PR (no gap yet, too few values)"),
            ("worse by the figure that decides too", arms(cheap, dear | {"red": 1}), "Proven worse"),
            ("a guard over 20% worse with no win to hold back", arms(some, {"bugs": lambda n: n % 2 + (n % 5 == 0)}, usd=lambda n: 1 + n * n), "Not proven yet"),
        ):
            with self.subTest(name):
                self.assertEqual(judged(log)["state_line"], line)

    def test_the_gap_line_says_when_there_is_no_range_or_no_gap(self):
        dear, cheap = {"usd": 12.0}, {"usd": 6.0}
        one = judged(arms(dear, cheap, count=1))
        self.assertEqual((one["gap_line"], one["low"], one["high"]), ("cost of the run: gap -$6.00, no range yet", None, None))
        one = judged(arms(dear, {"usd": None}))
        self.assertEqual((one["gap_line"], one["gap"]), ("cost of the run: no range yet", None))
        self.assertEqual(judged(arms({"usd": around(12)}, {"usd": around(6)}))["gap_line"], "cost of the run: gap -$6.00, 95% range -$6.90 to -$5.10")

    def test_progress_is_the_runs_so_far_as_a_share_of_both(self):
        dear, cheap = {"usd": 12.0}, {"usd": 6.0}
        for log, wanted in ((arms(dear, cheap, count=9), (18, 2, 0.9)), (arms(dear, cheap, ended=False), (0, 20, 0.0)), (arms(dear, cheap), (40, 0, 1.0))):
            with self.subTest(wanted):
                one = judged(log)
                self.assertEqual((one["runs"], one["runs_to_come"], one["progress"]), wanted)

    def test_a_trial_is_recent_for_30_days_after_its_newest_run(self):
        one = judged(run("1", "main", on=drawn("main")))
        at = datetime.fromisoformat("2026-12-10T00:00:00Z").timestamp()
        self.assertEqual([verdict.logged(one, at + days * 86400 + more)["recent"] for days, more in ((0, 0), (30, 0), (30, 1))], [1, 1, 0])
        claimed, *rest = run("1", "main", on=drawn("main"))
        self.assertEqual(verdict.logged(judged([*stamp("2026-11-01T00:00:00Z", [claimed]), *rest]), at)["recent"], 0)  # the run started too long ago


def judged_before(one):
    """`_judged` as it was with only the figures that decide or guard, kept here to compare with."""
    decides, guards = one.line.get("decides", trial.DECIDES), list(one.line.get("guards", trial.GUARDS))
    figures = {name: verdict._gap(one.values["main"][name], one.values["trial"][name]) for name in dict.fromkeys([decides, *guards, *trial.GUARDS])}
    said, more = verdict._verdict(one, figures, decides, guards)
    return {"step": one.step, "trial": one.id, "verdict": said, "decides": decides, **{key: figures[decides][key] for key in ("gap", "low", "high")}, "main_runs": one.runs["main"], "trial_runs": one.runs["trial"], "runs_to_come": more}


def trials_before(events):
    """`verdict.trials` as it was before it worked out words, kept here to compare with."""
    starts = list(trial.attempts(events))
    checked, _ = trial.after_review(events, {id_: number for number, one in enumerate(starts) for id_ in trial.opened(one)})
    bugs = defaultdict(list)
    for (_, number), found in checked.items():
        bugs[number].append(len(found))
    joins, held, newest = verdict._joins(events), {}, {}
    order = {id(e): n for n, e in enumerate(events)}
    for number, one in enumerate(starts):
        for step, *_ in one.drawn:
            lines = [e for e in one.events if e["type"] == "step" and e["step"] == step and "arm" in e]
            name = lines[-1].get("trial") or joins.get(step, "")
            mine = held.setdefault((step, name), verdict.Trial(step, name))
            if order[id(lines[0])] >= newest.get((step, name), 0):
                newest[step, name], mine.line = order[id(lines[0])], lines[-1]
            if not one.last or not any(e["type"] == "finished" or ended_as(e) for e in one.events):
                continue
            if len({e["arm"] for e in lines}) > 1:
                mine.moved += 1
                continue
            verdict._add(mine, one, lines[-1], bugs[number])
    return [judged_before(one) for one in sorted(held.values(), key=lambda one: one.step)]


class AlwaysHolds(unittest.TestCase):
    def logs(self, count):
        """Made-up logs with runs of up to four trials of a step mixed together, and the trial each run is in."""
        dice = random.Random(1202)
        for _ in range(count):
            ways = [{"share": dice.randint(1, 99), **{key: dice.choice(words) for key, words in (("model", ("opus", "fable")), ("effort", ("low", "high")), ("prompt", ("a.md", "b.md")), ("later", (True, False))) if dice.random() < 0.6}, "decides": dice.choice(("cost", "minutes", "rounds", "stops", "later_bugs", "ci_failures"))} for _ in range(4)]
            log, home = [], {}
            for n in range(dice.randint(0, 120)):
                settings, arm = dice.choice(ways), dice.choice(("main", "trial"))
                ended = dice.random() < 0.9
                log += run(str(n + 1), arm, usd=dice.choice((None, dice.uniform(0, 30), 5.0)), bugs=dice.randint(0, 2), red=dice.randint(0, 1), checked=dice.random() < 0.8, ended=ended, rounds=dice.randint(1, 3), on=drawn(arm, settings))
                home[str(n + 1)] = (trial.trial_id(settings), arm, ended)
            yield log, home

    def test_the_same_log_gives_the_same_verdict_and_a_print_of_it_changes_nothing(self):
        for log, _ in self.logs(60):
            first = verdict.trials(log)
            printed = [{"at": "2026-12-11T00:00:00Z", "repo": "workshop", "key": "trial", "type": kind, **fields} for kind, fields in [("trial_read", {}), *(("trial_verdict", verdict.logged(one, NOW)) for one in first)]]
            self.assertEqual(verdict.trials(json.loads(json.dumps(log))), first)
            self.assertEqual(verdict.trials([*log, *printed]), first)
            self.assertEqual(verdict.render(verdict.trials([*log, *printed])), verdict.render(first))
            for one in first:
                self.assertEqual(one["runs_to_come"] > 0, one["verdict"] == "too early")
                self.assertIsInstance(one["runs_to_come"], int)
                self.assertEqual(one["state"], {"keep the trial": "Proven better", "keep main": "Proven worse", "no difference": "Proven about the same", "too early": "Not proven yet"}[one["verdict"]])
                self.assertTrue(one["state_line"] == one["state"] or one["state_line"].startswith(f"{one['state']}, because of the guard "))
                self.assertEqual(one["progress"] == 1, one["runs_to_come"] == 0)

    def test_the_figures_and_verdicts_are_the_same_as_before(self):
        dice = random.Random(1619)
        for log, home in self.logs(60):
            # Restarts and runs with both arms, which the made-up logs have none of.
            for key in dice.sample(sorted(home), min(len(home), 6)):
                log += [*run(key, "main", ended=dice.random() < 0.5), ev("step", key, step="build", state="running", **drawn(dice.choice(("main", "trial"))))]
            before = trials_before(log)
            self.assertEqual([{key: new[key] for key in old} for new, old in zip(verdict.trials(log), before, strict=True)], before)

    def test_runs_with_no_hash_join_only_a_trial_of_their_model_and_none_is_lost(self):
        joined = 0
        for n, (log, home) in enumerate(self.logs(200)):
            older = [("main",), ("main", "trial")][n % 2] * 3
            log = [e for number, arm in enumerate(older, 1000) for e in run(str(number), arm, on=old(arm))] + log
            own = {name: tuple(list(home.values()).count((name, arm, True)) for arm in ("main", "trial")) for name in {name for name, _, _ in home.values()}}
            lines = {e["trial"]: e for e in log if e.get("trial") and e["arm"] == "trial"}
            found = {one["trial"]: (one["main_runs"], one["trial_runs"]) for one in verdict.trials(log)}
            grown = [name for name in found if found[name] != own.get(name)]
            self.assertEqual(len(grown), 1)
            self.assertEqual(found[grown[0]], tuple(own.get(grown[0], (0, 0))[at] + older.count(arm) for at, arm in enumerate(("main", "trial"))))
            if grown[0] and "trial" in older:
                joined += 1
                self.assertEqual((lines[grown[0]]["model"], lines[grown[0]].keys() & {"effort", "later"}), ("opus", set()))
        self.assertGreater(joined, 0)

    def test_each_run_counts_in_its_own_trial_and_no_other(self):
        for log, home in self.logs(60):
            ran = {name for name, _, _ in home.values()}
            found = {one["trial"]: (one["main_runs"], one["trial_runs"]) for one in verdict.trials(log)}
            self.assertEqual(found, {name: tuple(list(home.values()).count((name, arm, True)) for arm in ("main", "trial")) for name in ran})


class Printed(unittest.TestCase):
    def printed(self, store, *args):
        out, engine = io.StringIO(), mock.Mock(store=store)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": f"{tmp}/config.toml", "XDG_STATE_HOME": tmp}), cli_patch("Engine", return_value=engine), contextlib.redirect_stdout(out):
            Path(tmp, "config.toml").write_text("[repos]\n", encoding="utf-8")
            self.assertEqual(main(["stats", "--by-arm", *args]), 0)
        return out.getvalue()

    def test_each_print_logs_a_verdict_a_trial_that_reaches_telemetry(self):
        log = arms({"usd": around(12)}, {"usd": around(6)}) + run("777", "trial", on=drawn("trial", {"effort": "low", "share": 50}))
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in log), encoding="utf-8")
            store = Store(Path(tmp))
            text = self.printed(store)
            self.assertEqual(self.printed(store), text)
            found = json.loads(self.printed(store, "--json"))
            lines = [e for e in store.history() if e["type"] == "trial_verdict"]
        self.assertEqual(found["arms"], trial.rows(log))
        self.assertEqual(len(lines), 6)
        fields = event_table.table()["trial_verdict"].required
        self.assertEqual([{name: e[name] for name in fields} for e in lines[-2:]], [{name: one[name] for name in fields} for one in found["trials"]])
        sent = {one["key"] for one in otel.record(lines[0], event_table.table(), 0)["attributes"]}
        self.assertLessEqual({"step", "trial", "verdict", "decides", "gap", "low", "high", "main_runs", "trial_runs", "runs_to_come"}, sent)
        table = text.partition("Trial on build")[2].splitlines()
        self.assertIn("main on sonnet at high, trial on opus at medium", table[0])
        for name in verdict.PAIRED:  # the event, the JSON and the print agree on both arms
            row = next(row for row in table if row.strip().startswith(verdict.SAID[name]))
            for arm in ("main", "trial"):
                value = found["trials"][0]["figures"][name][arm]
                self.assertEqual(lines[0][f"{arm}_{name}"], value)
                self.assertIn(f"{verdict._said(name, value)} from 20", row)
                self.assertIn(f"{arm}_{name}", sent)
        for row, said in zip(table[1:8], ("main (20 runs)  trial (20 runs)  gap     likely range", "$12.00 from 20  $6.00 from 20    -$6.00  -$6.90 to -$5.10", "0.00 from 20", "0.00 from 20", "2.00 from 20", "1.00 from 20", "Verdict: keep the trial"), strict=True):
            self.assertIn(said, row)


if __name__ == "__main__":
    unittest.main()

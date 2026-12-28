import isolation  # noqa: F401
import contextlib
import fcntl
import io
import json
import random
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_followups  # noqa: E402
import test_operator  # noqa: E402
import test_overlap_log  # noqa: E402
import test_reconcile  # noqa: E402

from workshop import followups, looks, operator, reconcile, tick  # noqa: E402
from workshop.features import plan_clash  # noqa: E402
from workshop.tools import UsageLimit  # noqa: E402

KINDS = looks.KINDS
FEATURES = ("overlap_log", "plan_clash")


def event(engine, kind):
    return [e["looks"] for e in engine.store.history() if e["type"] == kind]


def left(engine):
    return [(look["kind"], look["key"]) for look in looks.saved(engine)]


def a_tick(engine, cfg, held=False, apply=True):
    """`timed_tick`, with all of the tick but the Operator's part stood aside."""
    real = tick.features.having
    having = lambda hook: {name: module for name, module in real(hook).items() if name in FEATURES and hook in ("consult", "settle")}  # noqa: E731
    stand_in = (lambda engine, cfg, consulted, batch: tick.ask_operator(engine, cfg, consulted)) if apply else mock.Mock()
    quiet = ("read_limits", "warm_work_items", "check_chat", "poll", "sync_checkouts", "score")
    patches = [mock.patch.object(tick, name) for name in quiet] + [
        mock.patch.object(tick, "name_check", return_value=False),
        mock.patch.object(tick, "warm_watched", return_value={}),
        mock.patch.object(tick, "open_health", return_value=({}, "")),
        mock.patch.object(tick, "tick", stand_in),
        mock.patch.object(tick, "TICK_WAIT", 0),
        mock.patch.object(tick.workstream_lead, "collect"),
        mock.patch.object(tick.features, "having", having),
    ]
    engine.store.root.mkdir(parents=True, exist_ok=True)
    with contextlib.ExitStack() as stack, contextlib.redirect_stdout(io.StringIO()):
        for patch in patches:
            stack.enter_context(patch)
        if held:
            lock = stack.enter_context((engine.store.root / "lock").open("w"))
            fcntl.flock(lock, fcntl.LOCK_EX)
        tick.timed_tick(engine, cfg, engine.store.root)


class Worlds(unittest.TestCase):
    """One world for each kind of look: an engine where the next tick asks for one."""

    def world(self, fixture):
        made = fixture("setUp")
        made.setUp()
        self.addCleanup(made.doCleanups)
        if not reconcile.read_state(made.engine):  # else each first tick also saves where the pass begins
            made.engine.store.root.mkdir(parents=True, exist_ok=True)
            reconcile.write_state(made.engine, {"since": "2999-01-01T00:00:00Z"})
        return made

    def question(self):
        world = self.world(test_operator.Operator)
        run = world.asking()
        return world, world.engine, {}, lambda: len(world.calls), lambda: world.engine.store.load(run.repo, run.key).stands == "working"

    def stop(self):
        world = self.world(test_operator.OperatorOnStops)
        world.reply = {"retry": True, "note": "", "why": "Gone."}
        run = world.held()
        return world, world.engine, {}, lambda: len(world.calls), lambda: world.engine.store.load(run.repo, run.key).stands == "working"

    def decisions(self):
        world = self.world(test_operator.Operator)
        world.tools.claude = world.claude
        world.reply = {"proposals": []}
        entry = {"id": 7, "repo": "repo", "key": "DE-1", "at": "2026-01-01", "act": "answer", "question": "Which?", "answer": "That one.", "by": "person"}
        patch = mock.patch.object(operator.answers, "not_principals", return_value=[entry])
        patch.start()
        self.addCleanup(patch.stop)
        return world, world.engine, {}, lambda: len(world.calls), lambda: world.engine.store.read(operator.PROPOSED).get("looked") == 7

    def feature(self):
        world = self.world(test_overlap_log.Builds)
        for key in ("DE-1", "DE-2"):
            world.build(key, {"a.py": test_overlap_log.ONE})
        reads = mock.patch.object(tick.features.having("consult")["overlap_log"], "parts_of", wraps=test_overlap_log.overlap_log.parts_of)
        asked = reads.start()
        self.addCleanup(reads.stop)
        return world, world.engine, {"repos": {}}, lambda: asked.call_count, lambda: len(world.logged()) == 1

    def reconcile(self):
        world = self.world(test_reconcile.Reconcile)
        world.merge()
        world.tools.replies.append(json.dumps(test_reconcile.DEVIATION))
        return world, world.engine, test_reconcile.CFG, lambda: len(world.tools.asked), lambda: len(world.cards()) == 1

    def follow_ups(self):
        world = self.world(test_followups.Followups)
        world.merged()
        world.tools.replies.append(json.dumps(test_followups.TWO))
        return world, world.engine, test_followups.CFG, lambda: len(world.tools.asked), lambda: len(world.listing()) == 1


class EachKind(Worlds):
    def saved_then_used(self, kind, make):
        _, engine, cfg, asked, applied = make()
        a_tick(engine, cfg, held=True)
        self.assertEqual([one for one, _ in left(engine)], [kind])
        self.assertEqual(event(engine, "looks_saved"), [1])
        calls = asked()
        self.assertGreater(calls, 0)
        self.assertFalse(applied())
        a_tick(engine, cfg, held=True)
        self.assertEqual((asked(), event(engine, "looks_saved")), (calls, [1, 0]))
        a_tick(engine, cfg)
        self.assertEqual(asked(), calls)
        self.assertTrue(applied())
        self.assertEqual((left(engine), event(engine, "looks_used")), ([], [1]))

    def test_a_question(self):
        self.saved_then_used("question", self.question)

    def test_a_stop(self):
        self.saved_then_used("stop", self.stop)

    def test_decisions(self):
        self.saved_then_used("decisions", self.decisions)

    def test_a_feature_which_reads_tuples_back_as_lists(self):
        self.saved_then_used("feature", self.feature)

    def test_a_reconcile_look(self):
        self.saved_then_used("reconcile", self.reconcile)

    def test_follow_ups(self):
        self.saved_then_used("follow-ups", self.follow_ups)

    def test_a_tick_that_gets_the_lock_at_once_leaves_nothing_saved(self):
        for make in (self.question, self.stop, self.decisions, self.feature, self.reconcile, self.follow_ups):
            with self.subTest(make.__name__):
                _, engine, cfg, _, applied = make()
                a_tick(engine, cfg)
                self.assertTrue(applied())
                self.assertEqual((left(engine), event(engine, "looks_saved"), event(engine, "looks_used")), ([], [], []))
                self.doCleanups()  # the patches of one world break the next


class MovedOn(Worlds):
    def test_an_answered_question_drops_its_look(self):
        world, engine, cfg, _, _ = self.question()
        a_tick(engine, cfg, held=True)
        engine.answer(engine.store.load("repo", "DE-1"), "Use `prod`.")
        posted = len(world.source.reports)
        a_tick(engine, cfg)
        self.assertEqual((left(engine), event(engine, "looks_used"), len(world.source.reports)), ([], [], posted))

    def test_the_same_words_asked_again_get_a_new_look(self):
        world, engine, cfg, asked, _ = self.question()
        world.reply = {"answer": "", "rule": "", "suggest": "Old."}
        a_tick(engine, cfg, held=True)
        run = engine.store.load("repo", "DE-1")
        engine.store.event(run, "stop", held_as="wait", reason=run.reason)
        world.reply = {"answer": "", "rule": "", "suggest": "New."}
        a_tick(engine, cfg)
        self.assertEqual(asked(), 2)
        self.assertEqual(operator.suggestion(engine, engine.store.load("repo", "DE-1")), "New.")

    def test_a_stop_that_ended_drops_its_look(self):
        _, engine, cfg, _, _ = self.stop()
        a_tick(engine, cfg, held=True)
        engine.retry(engine.store.load("repo", "DE-1"))
        a_tick(engine, cfg)
        self.assertEqual((left(engine), [e for e in engine.store.history() if e["type"].startswith("operator_")]), ([], []))

    def test_a_dropped_run_drops_its_looks(self):
        for make in (self.question, self.stop, self.follow_ups):
            with self.subTest(make.__name__):
                _, engine, cfg, _, _ = make()
                a_tick(engine, cfg, held=True)
                engine.store.path("repo", "DE-1").unlink()
                a_tick(engine, cfg)
                self.assertEqual((left(engine), event(engine, "looks_used") in ([], [1])), ([], True))

    def test_a_gone_run_leaves_the_rest_of_a_plan_clash_look(self):
        engine = mock.Mock()
        engine.store.exists.side_effect = lambda repo, key: key == "here"
        with mock.patch.object(plan_clash, "waits", return_value=False):
            plan_clash.settle(engine, [{"repo": "r", "key": "gone"}, {"repo": "r", "key": "here"}])
        engine.store.load.assert_called_once_with("r", "here")

    def test_an_operator_turned_off_drops_its_looks(self):
        _, engine, cfg, _, applied = self.question()
        a_tick(engine, cfg, held=True)
        a_tick(engine, cfg | {"operator": {"enabled": False}})
        self.assertEqual((left(engine), applied()), ([], False))

    def test_an_operator_turned_off_drops_a_saved_ruling_on_a_plan_clash(self):
        engine = mock.Mock()
        off = {"operator": {"enabled": False}}
        with mock.patch.object(plan_clash, "settle") as settle:
            tick.ask_operator(engine, off, [("", "plan_clash", "feature", [], True)])
            settle.assert_not_called()
            tick.ask_operator(engine, off, [("", "plan_clash", "feature", [], False)])
            settle.assert_called_once()


class SavedTimes(Worlds):
    """The `after` and `since` times that a saved look holds."""

    def test_a_saved_wait_for_the_usage_limit_stops_the_next_ask(self):
        for make, module in ((self.reconcile, reconcile), (self.follow_ups, followups)):
            with self.subTest(make.__name__):
                world, engine, cfg, asked, _ = make()
                world.tools.replies.insert(0, UsageLimit("limit", 5000.0))
                a_tick(engine, cfg, held=True)
                a_tick(engine, cfg, held=True)
                self.assertEqual((asked(), event(engine, "looks_saved")), (1, [1, 0]))
                a_tick(engine, cfg)
                self.assertGreater(module.read_state(engine)["after"], 5000.0)
                self.doCleanups()  # the patches of one world break the next

    def test_reconcile_keeps_the_first_since_time(self):
        engine = self.world(test_operator.Operator).engine
        engine.store.state_path(reconcile.STATE).unlink()
        with mock.patch.object(reconcile, "now", side_effect=["first", "second", "third"]):
            a_tick(engine, {}, held=True)
            a_tick(engine, {}, held=True)
            a_tick(engine, {})
        self.assertEqual((reconcile.read_state(engine)["since"], event(engine, "looks_saved")), ("first", [1, 0]))


class TheFile(Worlds):
    def engine(self):
        engine = self.world(test_operator.Operator).engine
        engine.store.root.mkdir(parents=True, exist_ok=True)
        return engine

    def test_a_look_is_saved_before_the_tick_waits_for_the_lock(self):
        _, engine, cfg, _, _ = self.question()
        found = []
        with mock.patch.object(tick, "locked", side_effect=lambda *args: found.append(left(engine))):
            a_tick(engine, cfg)
        self.assertEqual(found, [[("question", "DE-1")]])

    def test_a_file_that_cant_be_used_is_dropped_and_logged(self):
        for name, text in (("broken", "{"), ("old", json.dumps({"format": 0, "looks": []})), ("shape", json.dumps({"format": 1, "looks": [{}]})), ("list", "[1]")):
            with self.subTest(name):
                _, engine, cfg, _, applied = self.question()
                engine.store.state_path(looks.FILE).write_text(text, encoding="utf-8")
                a_tick(engine, cfg)
                self.assertTrue(applied())
                self.assertEqual([e["type"] for e in engine.store.history() if e["key"] == "looks"], ["check_failed"])
                self.assertEqual(left(engine), [])

    def test_a_tick_that_ends_halfway_applies_each_look_once(self):
        engine = self.engine()
        looks.save(engine, [("", "", "reconcile", {"id": "a"}), ("", "", "reconcile", {"id": "b"}), ("", "", "reconcile", {"id": "c"})])
        done = []

        def settle(engine, found):
            done.append(found["id"])
            if found["id"] == "b":
                raise RuntimeError("killed")

        with mock.patch.object(reconcile, "settle", settle):
            with self.assertRaises(RuntimeError):
                tick.ask_operator(engine, {}, looks.taken(engine, set()))
            tick.ask_operator(engine, {}, looks.taken(engine, set()))
        self.assertEqual((done, event(engine, "looks_used")), (["a", "b", "c"], [2, 1]))

    def test_the_same_look_from_two_ticks_is_saved_once(self):
        engine = self.engine()
        first = looks.save(engine, [("", "", "decisions", {"looked": 1})])
        second = looks.save(engine, [("", "", "decisions", {"looked": 2})])
        self.assertEqual([(look["id"], look["found"]) for look in looks.saved(engine)], [(*second, {"looked": 2})])
        self.assertFalse(first & second)


def value(rand, depth=0):
    plain = (None, True, False, rand.randint(-10**12, 10**12), rand.random() * 1000, "".join(rand.choice("aé\n\"\\ 😀{}") for _ in range(rand.randint(0, 8))))
    if depth > 2 or rand.random() < 0.5:
        return rand.choice(plain)
    size = range(rand.randint(0, 3))
    shape = rand.choice((dict, list, tuple))
    return {f"k{n}": value(rand, depth + 1) for n in size} if shape is dict else shape(value(rand, depth + 1) for n in size)


def some_looks(rand):
    """Looks of any kind, no two of them the same one."""
    made = []
    for n in range(rand.randint(1, 8)):
        kind = rand.choice(KINDS)
        repo, key = ("r", str(n)) if kind in ("question", "stop") else ("", f"f{n}" if kind == "feature" else "")
        if kind == "decisions" and any(one[2] == kind for one in made):
            continue
        made.append((repo, key, kind, {"id": n, "seen": value(rand), "question": "q"}))
    return made


def plain(data):
    return json.loads(json.dumps(data))


class Properties(Worlds):
    """Generated looks, from fixed seeds."""

    def applying(self, engine):
        """Each call the apply code makes, in place of the real one."""
        calls = []
        note = lambda name: lambda *args: calls.append((name, plain(args[-1])))  # noqa: E731
        patches = [
            mock.patch.object(tick, "still_asked", return_value=True),
            mock.patch.object(tick.features, "having", lambda hook: {f"f{n}": mock.Mock(settle=note("feature")) for n in range(8)}),
            mock.patch.object(operator, "settle", note("question")),
            mock.patch.object(operator, "settle_stopped", note("stop")),
            mock.patch.object(operator, "settle_proposals", note("decisions")),
            mock.patch.object(reconcile, "settle", note("reconcile")),
            mock.patch.object(followups, "settle", note("follow-ups")),
            mock.patch.object(engine.store, "exists", return_value=True),
            mock.patch.object(engine.store, "load"),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        return calls

    def engine(self):
        engine = self.world(test_operator.Operator).engine
        engine.store.root.mkdir(parents=True, exist_ok=True)
        return engine

    def test_round_trip_a_saved_look_applies_as_the_one_in_memory(self):
        engine = self.engine()
        calls = self.applying(engine)
        for seed in range(100):
            with self.subTest(seed=seed):
                consulted = some_looks(random.Random(seed))
                tick.ask_operator(engine, {}, consulted)
                memory = calls[:]
                calls.clear()
                tick.ask_operator(engine, {}, looks.taken(engine, looks.save(engine, consulted)))
                self.assertEqual(calls, memory)
                calls.clear()

    def test_applying_twice_changes_nothing_and_calls_no_model(self):
        engine = self.engine()
        calls = self.applying(engine)
        engine.tools.claude = mock.Mock()
        for seed in range(100):
            with self.subTest(seed=seed):
                own = looks.save(engine, some_looks(random.Random(seed)))
                tick.ask_operator(engine, {}, looks.taken(engine, own))
                once = (calls[:], sorted(p.name for p in engine.store.root.iterdir()), engine.store.history())
                tick.ask_operator(engine, {}, looks.taken(engine, own))
                self.assertEqual((calls, sorted(p.name for p in engine.store.root.iterdir()), engine.store.history()), once)
                calls.clear()
        engine.tools.claude.assert_not_called()

    def test_a_saved_look_is_applied_at_most_once(self):
        engine = self.engine()
        for seed in range(100):
            with self.subTest(seed=seed):
                rand, seen, marks = random.Random(seed), [], iter(range(1000))
                for _ in range(10):
                    if rand.random() < 0.5:
                        looks.save(engine, [(repo, key, kind, found | {"id": next(marks)}) for repo, key, kind, found in some_looks(rand)])
                    else:
                        taking = looks.taken(engine, set())
                        for _ in range(rand.randint(0, 3)):  # a tick can end at any look
                            if (look := next(taking, None)) is None:
                                break
                            seen.append(look[3]["id"])
                seen += [look[3]["id"] for look in looks.taken(engine, set())]
                self.assertEqual(len(seen), len(set(seen)))
                self.assertEqual(looks.saved(engine), [])


if __name__ == "__main__":
    unittest.main()

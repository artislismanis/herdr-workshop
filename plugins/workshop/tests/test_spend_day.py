"""The spend of each past UTC day, logged once as `spend_day` events."""

import isolation  # noqa: F401
import contextlib
import io
import json
import os
import random
import re
import sys
import threading
import tomllib
import unittest
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case  # noqa: E402

from workshop import boardview, cost, events, operator, share, transcripts  # noqa: E402
from workshop.engine_base import AFTER_MERGE_STEP, LIVE_CHECK_STEP, RESTACK_STEP  # noqa: E402
from workshop.features import otel, rate, spend_day  # noqa: E402
from workshop.pipeline import PREPARES, SHIPPED, blocks  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.stats import stats, stats_data  # noqa: E402

DAY = 86400
BASE = int(datetime(2027, 3, 10, tzinfo=UTC).timestamp()) // DAY
CODE = Path(spend_day.__file__).resolve().parents[1]
MODELS = ("claude-opus-5-5", "claude-sonnet-5-6", "claude-haiku-4-5", "claude-next-1")
FAMILY = {"claude-opus-5-5": "Opus", "claude-sonnet-5-6": "Sonnet", "claude-haiku-4-5": "Haiku", "claude-next-1": "Other"}


def when(day, hour):
    return (BASE + day) * DAY + hour * 3600


def iso(at):
    return datetime.fromtimestamp(at, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def date(day):
    return iso(when(day, 0))[:10]


def usage(tokens_in=1000, tokens_out=100):
    return {"input_tokens": tokens_in, "output_tokens": tokens_out}


def price(model, used):
    found = cost.usd(model, used)
    return max(cost.usd(one, used) for one in cost.RATES) if found is None else found


class World(Case):
    """Transcripts and a log of its own, with the clock two hours into day 1, so day 0 has ended."""

    def setUp(self):
        super().setUp()
        patch = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.root / "claude")})
        patch.start()
        self.addCleanup(patch.stop)
        self.now = when(1, 2)

    def settings(self, **found):
        path = self.root / "claude" / "settings.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(found), encoding="utf-8")

    def turn(self, name, at, model="claude-opus-5-5", work=None, file="s.jsonl", used=None):
        folder = transcripts.transcripts(work or self.root / "elsewhere")
        path = folder / file
        path.parent.mkdir(parents=True, exist_ok=True)
        latest = max(at, path.stat().st_mtime) if path.exists() else at
        with path.open("a", encoding="utf-8") as out:
            out.write(json.dumps({"type": "assistant", "timestamp": iso(at), "message": {"id": name, "model": model, "usage": used or usage()}}) + "\n")
        os.utime(path, (latest, latest))
        return path

    def log(self, at, kind, repo="a", key="1", **fields):
        with (self.engine.store.root / "events.jsonl").open("a", encoding="utf-8") as out:
            out.write(json.dumps({"at": iso(at), "type": kind, "repo": repo, "key": key, **fields}) + "\n")

    def call(self, at, step, usd, model="claude-sonnet-5-6", repo="a", key="1"):
        self.log(at, "spent", repo, key, step=step, model=model, models=[model], usd=usd)

    def tick(self):
        spend_day.tick_last(self.engine, {}, self.engine.store.root)

    def command(self):
        with contextlib.redirect_stdout(io.StringIO()) as said:
            spend_day.fill_spend(self.engine, {}, ["fill-spend"], None)
        return said.getvalue()

    def logged(self):
        return [e for e in self.engine.store.history() if e["type"] == "spend_day"]

    def sums(self, *names):
        found = defaultdict(float)
        for e in self.logged():
            found[tuple(e[name] for name in names)] += e["usd"]
        return {key: round(usd, 6) for key, usd in found.items()}


class Ties(World):
    def test_the_first_tick_logs_yesterday_an_hour_after_midnight(self):
        self.turn("before", when(-1, 12))
        self.turn("a", when(0, 12))
        self.now = when(1, 0) + 3599
        self.tick()
        self.assertEqual(self.logged(), [])
        self.now += 1
        self.tick()
        self.assertEqual([(e["repo"], e["key"], e["day"], e["group"], e["work_item"], e["work_repo"]) for e in self.logged()], [("workshop", "spend", date(0), "own sessions", "none", "none")])

    def test_a_message_goes_to_the_step_that_was_running(self):
        work = self.root / "tree"
        self.log(when(0, 1), "claimed")
        self.log(when(0, 1), "worktree", path=str(work))
        self.log(when(0, 2), "step", step="tasks", state="running")
        self.log(when(0, 3), "step", step="tasks", state="done")
        self.log(when(0, 3), "sent_to", step="build", verdict="FAILED", sender="qa", by="check")
        self.log(when(0, 4), "step", step="ai-review", state="running")  # still running at midnight
        self.turn("plan", when(0, 2.5), work=work)
        self.turn("review", when(0, 23), work=work)
        self.turn("loose", when(0, 3.5), work=work)
        self.tick()
        self.assertEqual({(e["group"], e["rework"], e["work_repo"], e["work_item"]) for e in self.logged()}, {("plan", False, "a", "1"), ("review", True, "a", "1"), ("other", False, "a", "1")})

    def test_the_round_of_a_spent_event_says_whether_it_was_rework_and_ids_beat_the_time(self):
        work = self.root / "tree"
        self.log(when(0, 1), "worktree", path=str(work))
        self.log(when(0, 2), "step", step="build", state="running")
        self.turn("by-time", when(0, 2.5), work=work)
        self.turn("by-id", when(0, 2.6), work=work, model="claude-sonnet-5-6")
        self.log(when(0, 3), "spent", step="build", round=1, usd=1.0)
        self.log(when(0, 3), "spent", step="tasks", round=0, ids=["by-id"], usd=1.0)
        self.tick()
        self.assertEqual(self.sums("family", "group", "rework"), {("Opus", "build", True): price("claude-opus-5-5", usage()), ("Sonnet", "plan", False): price("claude-sonnet-5-6", usage())})

    def test_a_round_logged_with_no_round_field_is_rework_once_the_log_has_a_send_back(self):
        work = self.root / "tree"
        self.log(when(0, 1), "worktree", path=str(work))
        self.log(when(0, 2), "step", step="build", state="running")
        self.turn("first", when(0, 2.5), work=work)
        self.log(when(0, 3), "spent", step="build", usd=1.0)
        self.log(when(0, 3), "sent_to", step="build", verdict="FAILED", sender="qa", by="check")
        self.log(when(0, 4), "step", step="build", state="running")
        self.turn("again", when(0, 4.5), work=work, model="claude-sonnet-5-6")
        self.log(when(0, 5), "spent", step="build", usd=1.0)
        self.log(when(0, 6), "step", step="build", state="running")
        self.log(when(0, 7), "spent", step="build", round=2, usd=1.0)
        self.tick()
        self.assertEqual({(e["family"], e["group"], e["rework"]) for e in self.logged()}, {("Opus", "build", False), ("Sonnet", "build", True)})

    def test_a_talk_after_the_handover_is_review(self):
        work = self.root / "tree"
        self.log(when(0, 1), "worktree", path=str(work))
        self.log(when(0, 2), "finished", pr="https://x.test/1")
        self.turn("talk", when(0, 3), work=work)
        self.tick()
        self.assertEqual([(e["group"], e["work_item"]) for e in self.logged()], [("review", "1")])

    def test_the_principal_and_each_lead_are_principal_under_both_folder_names(self):
        root = self.engine.store.root
        (root / "principal" / "stream").mkdir(parents=True)
        for n, work in enumerate((root / "principal", root / "lead", root / "principal" / "stream", root / "lead" / "stream")):
            self.turn(f"m{n}", when(0, 12), work=work)
        self.tick()
        self.assertEqual({e["group"] for e in self.logged()}, {"principal"})
        self.assertAlmostEqual(sum(e["usd"] for e in self.logged()), 4 * price("claude-opus-5-5", usage()))

    def test_two_repos_with_one_number_and_runs_that_are_no_work_item(self):
        self.call(when(0, 1), "build", 1.0, repo="a", key="7")
        self.call(when(0, 1), "build", 2.0, repo="b", key="prep-7")
        self.call(when(0, 1), "build", 4.0, repo="a", key="ci-12")
        self.call(when(0, 1), "chat-find", 8.0, repo="chat", key="chat-find")
        self.call(when(0, 1), "second-check", 16.0, repo="a", key="check-9")
        self.tick()
        self.assertEqual(self.sums("work_repo", "work_item"), {("a", "7"): 1.0, ("b", "7"): 2.0, ("none", "none"): 12.0, ("a", "9"): 16.0})


class Runs(World):
    def test_a_second_run_adds_nothing_even_with_the_state_lost(self):
        self.turn("a", when(0, 12))
        self.tick()
        first = self.logged()
        self.tick()
        self.command()
        (self.engine.store.root / spend_day.STATE).unlink()
        self.tick()
        self.command()
        self.assertEqual(self.logged(), first)

    def test_a_run_killed_halfway_leaves_the_rest_to_the_next(self):
        self.call(when(0, 1), "build", 1.0)
        self.call(when(0, 1), "tasks", 2.0)
        self.call(when(0, 1), "qa", 4.0, key="2")
        note, notes = self.engine.store.note, []

        def dies(*args, **fields):
            if notes:
                raise KeyboardInterrupt
            notes.append(1)
            note(*args, **fields)

        with mock.patch.object(self.engine.store, "note", dies), self.assertRaises(KeyboardInterrupt):
            self.tick()
        self.assertEqual(len(self.logged()), 1)
        self.tick()
        self.assertEqual(sorted(e["usd"] for e in self.logged()), [1.0, 2.0, 4.0])

    def test_the_tick_and_the_command_at_once_log_one_set(self):
        self.turn("a", when(0, 12))
        inside, go = threading.Event(), threading.Event()
        read = spend_day._messages

        def slow(since):
            inside.set()
            go.wait(10)
            return read(since)

        with mock.patch.object(spend_day, "_messages", slow):
            first, second = threading.Thread(target=self.tick), threading.Thread(target=self.command)
            first.start()
            inside.wait(10)
            self.tick()  # another tick leaves it
            second.start()
            second.join(0.2)
            self.assertTrue(second.is_alive())  # the command waits for the tick
            go.set()
            first.join(10)
            second.join(10)
        self.assertEqual(len(self.logged()), 1)

    def test_the_tick_of_a_live_check_logs_nothing(self):
        self.turn("a", when(0, 12))
        spend_day.tick_last(self.engine, {"live_check": {"inside": True}}, self.engine.store.root)
        self.assertEqual(self.logged(), [])

    def test_missed_days_are_filled_and_a_day_with_no_spend_is_not_read_again(self):
        self.tick()
        self.turn("a", when(1, 12))
        self.turn("b", when(3, 12))
        self.now = when(4, 2)
        self.tick()
        self.assertEqual([e["day"] for e in self.logged()], [date(1), date(3)])
        with mock.patch.object(transcripts, "turns", side_effect=AssertionError("read")):
            self.tick()

    def test_a_fill_reads_each_transcript_once(self):
        for day in range(-5, 1):
            self.turn(f"m{day}", when(day, 12), file=f"{day}.jsonl")
        reads, turns = Counter(), transcripts.turns

        def counted(path):
            reads[path.name] += 1
            return turns(path)

        with mock.patch.object(transcripts, "turns", counted):
            self.command()
        self.assertEqual(set(reads.values()), {1})
        self.assertEqual(len(self.logged()), 6)

    def test_the_command_leaves_out_days_being_cleared_and_says_what_it_filled(self):
        self.settings(cleanupPeriodDays=3)
        for day in range(-4, 1):
            self.turn(f"m{day}", when(day, 12), file=f"{day}.jsonl")
        self.assertEqual(self.command(), f"Filled {date(-1)} to {date(0)}.\n")  # day -2 began over 3 days ago
        self.assertEqual(self.command(), "No past day needed filling.\n")

    def test_the_command_starts_at_the_oldest_transcript(self):
        self.call(when(-5, 1), "build", 1.0)  # its day has no transcript left
        self.turn("a", when(-1, 12))
        self.command()
        self.assertEqual([e["day"] for e in self.logged()], [date(-1)])

    def test_a_bad_line_and_a_deleted_file_are_passed_over(self):
        path = self.turn("a", when(0, 12))
        with path.open("a", encoding="utf-8") as out:
            out.write("{not json\n[]\n")
        os.utime(path, (when(0, 13), when(0, 13)))
        self.turn("b", when(0, 12), file="gone.jsonl")
        turns = transcripts.turns

        def deleted(one):
            if one.name == "gone.jsonl":
                raise FileNotFoundError(one)
            return turns(one)

        with mock.patch.object(transcripts, "turns", deleted):
            self.tick()
        self.assertAlmostEqual(sum(e["usd"] for e in self.logged()), price("claude-opus-5-5", usage()))

    def test_a_file_that_cant_be_opened_leaves_the_day_for_an_hour_later(self):
        self.turn("a", when(0, 12))
        denied = PermissionError(13, "Permission denied", "/secret/path.jsonl")
        with mock.patch.object(transcripts, "turns", side_effect=denied), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(ToolError) as failed:
                self.tick()
        self.assertNotIn("secret", str(failed.exception))
        self.now += spend_day.AGAIN - 1
        self.tick()
        self.assertEqual(self.logged(), [])
        self.now += 1
        self.tick()
        self.assertEqual(len(self.logged()), 1)


def shipped_steps():
    """Each step id a run can have, and each name the code logs as `spent`."""
    found = set(blocks()) | set(PREPARES) | {AFTER_MERGE_STEP["id"], LIVE_CHECK_STEP["id"], RESTACK_STEP["id"]}
    for path in SHIPPED.glob("*.toml"):
        found |= set(tomllib.loads(path.read_text(encoding="utf-8")).get("steps", []))
    found |= set(rate.READERS)
    reads = set(re.findall(r'\("([a-z-]+)", \w+, source\.', (CODE / "__main__.py").read_text(encoding="utf-8")))
    assert reads, "__main__.py: the reads of `size_work_item` weren't found"
    found |= reads
    variables = {("rate.py", "kind"), ("__main__.py", "step"), ("chat.py", "step")}  # the values of each are read here
    for path in CODE.rglob("*.py"):
        code = path.read_text(encoding="utf-8")
        found |= set(re.findall(r'\{"id": "([a-z-]+)"(?:, "stage"|, "interactive")', code))
        found |= set(re.findall(r'\bself\._(?:ask|write|react)\("([a-z-]+)"', code))
        if path.name != "spend_day.py":
            found |= set(re.findall(r'^(?:STEP|WORKSTREAM_LEAD) = "([a-z-]+)"', code, re.MULTILINE))
        for line in code.splitlines():
            if not re.search(r'\b(?:note|event)\(.*"spent"', line):
                continue
            named = re.search(r'\bstep=("[a-z-]+"|step\["id"\]|[A-Za-z_]+)', line)
            assert named, f"{path.name}: {line}"
            if named[1].startswith('"'):
                found.add(named[1].strip('"'))
            elif named[1] not in ("STEP", "WORKSTREAM_LEAD", 'step["id"]'):
                assert (path.name, named[1]) in variables, f"{path.name} logs `spent` under `{named[1]}`, which this test doesn't know"
    return found


class Groups(unittest.TestCase):
    def missing(self, known):
        return {step for step in shipped_steps() if step not in known and re.sub(r"-(requirements|design)$", "", step) not in known}

    def test_every_step_has_a_group_and_one_taken_out_is_found(self):
        self.assertEqual(self.missing(spend_day.GROUP_OF), set())
        for step in ("qa", "live-check", "chat-reply", "cause", "lead", "release", "size", "risk"):
            self.assertEqual(self.missing({k: v for k, v in spend_day.GROUP_OF.items() if k != step}), {step})

    def test_one_list_gives_each_step_one_group(self):
        listed = [step for steps in spend_day.GROUPS.values() for step in steps]
        self.assertEqual(len(listed), len(set(listed)))

    def test_parts_of_a_step_go_with_it_and_a_step_of_a_repos_own_is_other(self):
        self.assertEqual([spend_day.group_of(step) for step in ("light-2", "interview-work-item-design", "lead", "your-review", "my-lint")], ["plan", "plan", "principal", "review", "other"])


class Sent(World):
    FIELDS = ("day", "host", "group", "family", "rework", "work_repo", "work_item", "usd")

    def test_each_field_reaches_loki_with_host_once(self):
        self.settings(env={"OTEL_RESOURCE_ATTRIBUTES": "host=box"})
        self.call(when(0, 1), "build", 1.5)
        self.tick()
        (line,) = self.logged()
        record = otel.record(line, events.table(), 0)
        sent = {one["key"]: next(iter(one["value"].values())) for one in record["attributes"]}
        self.assertEqual(sent | {"type": ""}, {"type": "", "repo": "workshop", "work_item": "spend", "other_work_item": "1", "day": date(0), "host": "box", "group": "build", "family": "Sonnet", "rework": False, "work_repo": "a", "usd": 1.5})
        other = otel.record({"at": line["at"], "type": "claimed", "repo": "a", "key": "1"}, events.table(), 1)
        resources = otel._resources([record, other], "id", "box")
        for resource in resources:
            keys = [one["key"] for one in resource["resource"]["attributes"]] + [one["key"] for found in resource["scopeLogs"][0]["logRecords"] for one in found["attributes"]]
            self.assertEqual(keys.count("host"), 1)
        self.assertEqual(len(resources), 2)

    def test_the_host_is_the_machines_name_with_no_tag(self):
        self.turn("a", when(0, 12))
        with mock.patch("socket.gethostname", return_value="machine"):
            self.tick()
        self.assertEqual([e["host"] for e in self.logged()], ["machine"])


def made(world, rng, days, work):
    """Random transcripts and one-shot calls, and the full spend of each day worked out apart from the feature."""
    expected, sent = defaultdict(float), {}
    for n in range(rng.randrange(1, 12)):
        name = f"m{rng.randrange(8)}"
        day, model, used = sent.get(name) or (rng.choice(days), rng.choice(MODELS), usage(rng.randrange(1, 10**5), rng.randrange(1, 10**4)))
        if name not in sent:
            expected[date(day)] += price(model, used)
        sent[name] = day, model, used
        world.turn(name, when(day, 12), model, rng.choice([None, work]), f"{rng.randrange(3)}.jsonl", used)
    for _ in range(rng.randrange(4)):
        day, usd = rng.choice(days), rng.randrange(1, 500) / 100
        world.call(when(day, 13), rng.choice(["build", "operator", "my-lint"]), usd, rng.choice(MODELS), key=rng.choice(["1", "2"]))
        expected[date(day)] += usd
    return expected


class Properties(World):
    def fresh(self):
        self.doCleanups()
        self.setUp()
        work = self.root / "tree"
        self.log(when(-9, 1), "worktree", path=str(work))
        self.log(when(-9, 2), "step", step="build", state="running")
        return work

    def test_the_set_of_a_day_adds_up_to_its_spend(self):
        rng = random.Random(1567)
        for case in range(60):
            work = self.fresh()
            expected = made(self, rng, [-2, -1, 0], work)
            ties = spend_day.Ties(self.engine.store.history(), self.engine.store.root)
            totals = spend_day._totals(ties, spend_day._messages(0), [BASE - 2, BASE - 1, BASE])
            with self.subTest(case=case):
                for day in (-2, -1, 0):
                    self.assertAlmostEqual(sum(totals[BASE + day].values()), expected.get(date(day), 0))

    def test_ticks_and_commands_in_any_order_leave_one_set_for_each_day(self):
        rng = random.Random(15670)
        for case in range(30):
            work = self.fresh()
            expected = made(self, rng, [-2, -1, 0], work)
            state = self.engine.store.root / spend_day.STATE
            for _ in range(rng.randrange(1, 6)):
                rng.choice([self.tick, self.command, lambda: state.unlink(missing_ok=True)])()
            self.command()
            self.tick()
            with self.subTest(case=case):
                mixes = [(e["day"], *(e[name] for name in spend_day.MIX)) for e in self.logged()]
                self.assertEqual(len(mixes), len(set(mixes)))
                first = min(e["timestamp"][:10] for path in (self.root / "claude").rglob("*.jsonl") for e in transcripts.entries(path))
                found = self.sums("day")
                for day, usd in expected.items():
                    if day >= first:
                        self.assertAlmostEqual(found[(day,)], usd, places=4)

    def test_other_figures_stay_the_same_with_these_events(self):
        rng = random.Random(156700)
        for case in range(30):
            self.fresh()
            for n in range(rng.randrange(1, 15)):
                at, key = when(rng.randrange(-20, 1), rng.randrange(24)), rng.choice(["1", "2", "ci-3"])
                kind = rng.choice(["claimed", "spent", "spent", "merged", "dropped", "finished"])
                fields = {"spent": {"step": rng.choice(["build", "operator", "principal", "lead"]), "turns": 1, "model": rng.choice(MODELS), "tokens_in": 1, "tokens_out": 1, "minutes": 1.0, "usd": rng.random()}, "merged": {"by": "x", "approved": True}, "dropped": {"reason": "r"}, "finished": {"pr": ""}}.get(kind, {})
                self.log(at, kind, key=key, **fields)
            before = self.figures()
            for n in range(rng.randrange(1, 6)):
                self.engine.store.note("workshop", "spend", "spend_day", day=date(-n), host="box", group=rng.choice(list(spend_day.GROUPS)), family="Opus", rework=bool(n % 2), work_repo="a", work_item="1", usd=rng.random() * 100)
            with self.subTest(case=case):
                self.assertEqual(self.figures(), before)

    def figures(self):
        log = self.engine.store.history()
        now = when(1, 0)
        shared = share.build(log, "2000-01-01", date(1), None, None)
        return (
            stats(log),
            stats_data(log),
            shared,
            [[(e["key"], e["type"]) for e in log if (e["repo"], e["key"]) == ("a", key)] for key in ("1", "2")],
            boardview.log_figures(log, now, 100),
            boardview.operator_view(log, now, 100),
            cost.total(e for e in log if (e["repo"], e["key"]) == ("a", "1")),
            operator.spent_today(self.engine),
        )


if __name__ == "__main__":
    unittest.main()

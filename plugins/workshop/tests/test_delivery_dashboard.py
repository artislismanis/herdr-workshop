import isolation  # noqa: F401
import json
import random
import re
import unittest
from datetime import UTC, datetime
from pathlib import Path
from statistics import median

from test_dashboard import COMPOSE, balanced, run_sql
from test_week_figures import MONDAY, ev, spent, work_item
from workshop.boardview import WORK
from workshop.events import logged_as, table
from workshop.features import week_figures
from workshop.features.otel import record

ROOT = Path(__file__).resolve().parents[3]
DASHBOARD = ROOT / "telemetry" / "delivery-dashboard.json"
SPEND = ROOT / "telemetry" / "claude-code-dashboard.json"
DOC = ROOT / "docs" / "how-to" / "see-delivery-over-time.md"
PARTS = {
    "Are we faster this week?": ["Work items merged", "Median hours from start to merge", "Times sent back per merged item", "Late faults per merged item", "Spend per merged item"],
    "Where do the hours go?": ["Hours of all runs by day"],
    "Which step costs us most?": ["Steps by spend"],
    "Do reviews find real faults?": ["Share of reviews that sent work back", "Reviews by step and model"],
    "How much can a machine take?": ["Runs and load on $host"],
    "What changed?": ["The marks on the charts"],
}
FASTER = PARTS["Are we faster this week?"]
HOURS, STEPS, SHARE, MODELS = "Hours of all runs by day", "Steps by spend", "Share of reviews that sent work back", "Reviews by step and model"
LOAD = "Runs and load on $host"
DRAWN = ["Live runs", "Processor use", "Waited for processor", "Waited for memory", "Waited for disk"]
KINDS = ["Agents at work", "Waiting on you", "Waiting on another run", "Waiting to merge"]
FILTER = re.compile(r'(\w+)(=~|!=|!~|=)"([^"]*)"')
STAGE = re.compile(r'\| (\w+(?:=~|!=|!~|=)"[^"]*"(?: or \w+(?:=~|!=|!~|=)"[^"]*")*)')
JOIN = re.compile(r"\| label_format work_item=`\{\{ if \.(\w+) \}\}\{\{ \.(\w+) \}\}\{\{ else \}\}\{\{ \.(\w+) \}\}\{\{ end \}\}`")
FOLD = re.compile(r'label_format part=`\{\{ regexReplaceAll "([^"]*)" \.step "(\w+)" \}\}`')
HOUR, DAY = 3600, 86400
OLD_NAMES = {"stop": "parked", "wait": "waiting", "ended": "landed"}


def dashboard():
    return json.loads(DASHBOARD.read_text(encoding="utf-8"))


def panels():
    return {p["title"]: p for p in dashboard()["panels"] if p["type"] != "row"}


def queries():
    """Every LogQL query, those behind the marks included."""
    return [t["expr"] for p in panels().values() for t in p.get("targets", []) if "expr" in t] + [a["expr"] for a in dashboard()["annotations"]["list"]]


def joined(expr, event):
    """The labels once the query has joined the old and new name of a work item, as `label_format` does in Loki."""
    if not (found := JOIN.search(expr)):
        return event
    test, then, other = found.groups()
    return event | {"work_item": event.get(then if event.get(test) else other, "")}


def passes(expr, event):
    """Whether the query's label filters keep this made-up event. A label it lacks reads as empty, as in Loki."""
    def keeps(labels, name, op, wanted):
        found = str(labels.get(name, "")).lower() if isinstance(labels.get(name), bool) else str(labels.get(name, ""))
        hit = bool(re.fullmatch(".*" if wanted == "$host" else wanted, found)) if "~" in op else found == wanted
        return hit != op.startswith("!")

    join = JOIN.search(expr)
    stages = [(found[1], joined(expr, event) if join and found.start() > join.start() else event) for found in STAGE.finditer(expr)]
    return all(any(keeps(labels, *one) for one in FILTER.findall(stage)) for stage, labels in stages)


def labelled(expr, event):
    """The labels of an event after each `label_format` of the query."""
    found = joined(expr, event)
    if ".merged_at" in expr and event.get("merged_at"):
        found = found | {"ts": event["merged_at"]}
    if fold := FOLD.search(expr):
        found = found | {"part": re.sub(fold[1], fold[2], event.get("step", ""))}
    if blank := re.search(r"label_format (now|before)=", expr):
        found = {blank[1]: -1} | found
    return found


def frame(expr, events):
    """What Loki gives SQL for a query: one row for each value of its `by` labels, and the placeholder row."""
    labels = [name.strip() for name in re.search(r"by \(([^)]*)\)", expr).group(1).split(",")]
    unwrap = re.search(r"unwrap (\w+)", expr)
    sums = len if not unwrap else median if "quantile_over_time(0.5" in expr else (lambda some: some[-1]) if "last_over_time" in expr else sum
    series = {}
    for event in sorted(events, key=lambda one: one["ts"]):
        found = labelled(expr, event)
        if passes(expr, event) and (not unwrap or unwrap[1] in found):
            series.setdefault(tuple(found.get(name, "") for name in labels), []).append(float(found[unwrap[1]]) if unwrap else 1)
    return (*labels, "__value__"), [*((*key, sums(found)) for key, found in series.items()), (*("-" for _ in labels), 0)]


def figures(title, events, before=(), now=0):
    """The rows of a panel over made-up events. A query with an offset reads the ones from before the range."""
    *inputs, last = panels()[title]["targets"]
    frames = {t["refId"]: frame(t["expr"], before if " offset $__range" in t["expr"] else events) for t in inputs}
    return run_sql(last["expression"].replace("UNIX_TIMESTAMP()", str(now)), **frames)


def sent(type, work_item, ts, **more):
    """The labels of an event as workshop sends it to the store, which gives some fields another name."""
    line = {"at": datetime.fromtimestamp(ts, UTC).isoformat(), **logged_as(type), "repo": "r", "key": str(work_item), **more}
    return {"ts": ts} | {one["key"]: next(iter(one["value"].values())) for one in record(line, table(), 0)["attributes"]}


def old(event):
    """The same event as the store holds it from before the renames."""
    kind = event.get("held_as", event["type"])
    return {("ticket" if name == "work_item" else name): value for name, value in event.items() if name != "held_as"} | {"type": OLD_NAMES.get(kind, kind)}


def agent(work_item, ts, step="build", minutes=60, **more):
    """A round of an agent that ended at `ts`."""
    return sent("spent", work_item, ts, **{"step": step, "minutes": minutes, "usd": 1.0, "model": "sonnet", "launch": "trimmed"} | more)


def green(work_item, ts):
    return sent("step", work_item, ts, step="ci", state="done", verdict="PASS")


def by_kind(events):
    """The hours of each kind over all days, without the kinds that have none."""
    rows = figures(HOURS, events)
    return {kind: round(total, 6) for kind in KINDS if (total := sum(row[kind] for row in rows))}


class Shape(unittest.TestCase):
    def test_title_uid_and_six_questions_in_order_with_their_panels_below(self):
        found = dashboard()
        self.assertEqual((found["title"], found["uid"]), ("Delivery over time", "workshop-delivery"))
        read, places = {}, [(p["gridPos"]["y"], p["gridPos"]["x"]) for p in found["panels"]]
        for p in found["panels"]:
            read.setdefault(p["title"], []) if p["type"] == "row" else read[list(read)[-1]].append(p["title"])
        self.assertEqual(list(read.items()), list(PARTS.items()))
        self.assertEqual(places, sorted(places))

    def test_the_host_picker_is_the_one_of_the_spend_dashboard(self):
        self.assertEqual(dashboard()["templating"], json.loads(SPEND.read_text(encoding="utf-8"))["templating"])

    def test_every_query_filters_on_host_and_balances(self):
        for query in queries():
            with self.subTest(query=query):
                self.assertIn('| host=~"$host"', query)
                self.assertTrue(balanced(query))

    def test_no_chart_has_more_than_five_series_whatever_steps_ran(self):
        dice = random.Random(1350)
        charts = {title: p for title, p in panels().items() if p["type"] not in ("stat", "table", "text")}
        self.assertEqual({title: p["type"] for title, p in charts.items()}, {HOURS: "timeseries", SHARE: "timeseries", LOAD: "timeseries"})
        columns = {HOURS: KINDS, SHARE: ["Sent work back"], LOAD: DRAWN}
        for steps in (1, 5, 30, *(dice.randint(6, 60) for _ in range(10))):
            log = [agent(n, dice.randint(1, 9 * DAY), step=dice.choice((f"step-{n}", "ai-review")), model=f"model-{n}") for n in range(steps)]
            for title, panel in charts.items():
                rows = figures(title, [*log, agent(1, DAY, step="security"), load(DAY)])
                # each column is one series, as nothing splits the rows by a label
                self.assertEqual([one["id"] for one in panel["transformations"]], ["convertFieldType"])
                self.assertEqual([name for name in rows[0] if name not in ("time", "host")], columns[title])  # a chart for each host, so `host` splits nothing
                self.assertEqual(len({row["time"] for row in rows}), len(rows))
                *inputs, last = panel["targets"]  # Grafana draws an input that is not hidden as more series
                self.assertEqual([one.get("hide", False) for one in (*inputs, last)], [True] * len(inputs) + [False])
        self.assertLessEqual(max(map(len, columns.values())), 5)

    def test_every_panel_is_empty_with_no_events(self):
        for title, panel in panels().items():
            if panel["type"] != "text":
                self.assertEqual(figures(title, []), [], title)


class Faster(unittest.TestCase):
    NOW = MONDAY + 600

    def week(self, *log, now=NOW, at=NOW):
        """What part 1 reads once the tick has logged its rows at `at`."""
        rows = week_figures.rows(sorted(log, key=lambda e: e["at"]), at, WORK)
        lines = [sent("week_figure", "week", at, **row) for row in rows]
        return [list(found[0].values()) if (found := figures(title, lines, now=now)) else None for title in FASTER]

    def test_each_figure_and_its_change_from_the_week_before(self):
        back = lambda at, key, n: [ev(at + 90 + i, "sent_to", key, step="build", by="check", sender="qa", verdict="FAILED") for i in range(n)]  # noqa: E731
        first = [e for n in range(2) for e in work_item(MONDAY - 10 * DAY + n, f"a{n}", 4.0) + back(MONDAY - 10 * DAY, f"a{n}", 1)]
        slow = MONDAY - 3 * DAY
        second = [*(e for n in range(2) for e in work_item(slow + n, f"b{n}", 2.0) + back(slow, f"b{n}", 3)), ev(slow, "claimed", "c"), spent(slow + 60, "c", 2.0), ev(slow + 5 * HOUR, "merged", "c")]
        merged, hours, rounds, late, usd = self.week(*first, *second)
        self.assertEqual((merged[0], hours[0], rounds[0], late[0], usd[0]), (3, 2, 2, 0, 2))
        for (_, change), wanted in zip((merged, hours, rounds, usd), (0.5, 0, 1, -0.5), strict=True):
            self.assertAlmostEqual(change, wanted, 3)

    def test_late_faults_are_second_check_send_backs_reverts_and_fixes_over_the_merges(self):
        def back(at, key, sender):
            return ev(at, "sent_to", key, step="build", by="check", sender=sender, verdict="NOT_SAFE")

        before, this = MONDAY - 10 * DAY, MONDAY - 3 * DAY
        first = [*work_item(before, "a"), back(before, "a", "second-check")]
        second = [*work_item(this, "b"), *work_item(this + 1, "c"), back(this, "b", "second-check"), back(this, "b", "ai-review")]
        second += [ev(this, "reverted", "a", pr="p/1", commit="abc"), ev(this, "followed_up", "b", pr="p/2", fix="p/3"), ev(this, "followed_up", "b", pr="p/2", fix="p/4"), ev(this, "reopened", "c", pr="p/5")]
        _, _, rounds, late, _ = self.week(*first, *second)
        self.assertEqual((rounds[0], late), (1, [2, 1]))  # 4 faults over 2 merges, up from 1 over 1

    def test_one_revert_or_fix_logged_twice_counts_once(self):
        at = MONDAY - 3 * DAY
        twice = [ev(at + n, kind, "a", pr="p/1", **{field: by}) for n in range(2) for kind, field, by in (("reverted", "commit", "abc"), ("followed_up", "fix", "p/2"))]
        self.assertEqual(self.week(*work_item(at, "a"), *twice)[3], [2, None])

    def test_the_texts_say_how_to_read_the_two_figures_and_what_is_not_counted(self):
        together = "Both down means better code. Send-backs down with late faults up means the review got softer."
        for title in (FASTER[2], SHARE):
            self.assertIn(together, panels()[title]["description"])
        said = panels()[FASTER[3]]["description"]
        for words in ("only by a revert or a follow-up fix within 14 days", "Other bugs are not counted.", "counts those send-backs too"):
            self.assertIn(words, said)

    def test_a_week_with_nothing_before_has_a_blank_change_and_no_merges_is_no_figure(self):
        self.assertEqual(self.week(*work_item(MONDAY - DAY, "a")), [[1, None], [2, None], [0, None], [0, None], [1, None]])
        self.assertEqual(self.week(*work_item(MONDAY - 9 * DAY, "a")), [[0, -1], None, None, None, None])

    def test_an_old_line_or_two_machines_give_no_figure(self):
        log = work_item(MONDAY - DAY, "a")
        self.assertIsNotNone(self.week(*log, now=self.NOW + 2 * DAY - 1)[0])
        self.assertEqual(self.week(*log, now=self.NOW + 2 * DAY), [None] * 5)
        lines = [sent("week_figure", "week", self.NOW, **row) | {"host": host} for host in "ab" for row in week_figures.rows(log, self.NOW, WORK)]
        self.assertEqual(figures(FASTER[0], lines, now=self.NOW), [])

    def test_the_range_is_fixed_and_each_figure_is_a_row_of_the_six_questions(self):
        for title, (question, row) in zip(FASTER, (("finish", 1), ("finish", 2), ("rework", 1), ("late", 1), ("cost", 1)), strict=True):
            panel = panels()[title]
            self.assertEqual((panel["type"], panel["timeFrom"], panel["fieldConfig"]["defaults"]["noValue"]), ("stat", "2d", "No figure"))
            for target in panel["targets"][:3]:
                self.assertIn("[2d]", target["expr"])
                self.assertNotIn("$__range", target["expr"])
            self.assertIn(f'question="{question}" | row="{row}"', panel["targets"][0]["expr"])


class Hours(unittest.TestCase):
    def test_a_wait_of_each_kind_gives_its_hours(self):
        log = [
            *(agent(1, HOUR), sent("stop", 1, HOUR), sent("intervened", 1, 3 * HOUR, what="retry", step="build")),
            *(sent("files_held", 2, 0), sent("step", 2, 3 * HOUR, step="build", state="running")),
            *(green(3, 0), sent("merged", 3, 5 * HOUR, merged_at=4 * HOUR)),
        ]
        self.assertEqual(by_kind(log), dict(zip(KINDS, (1, 2, 3, 4))))
        self.assertEqual(by_kind([old(one) for one in log]), by_kind(log))

    def test_an_hour_in_two_kinds_counts_once_and_under_you_first(self):
        merging = [green(1, 0), sent("wait", 1, HOUR), sent("approved", 1, 3 * HOUR), sent("merged", 1, 4 * HOUR, merged_at=4 * HOUR)]
        self.assertEqual(by_kind(merging), {"Waiting on you": 2, "Waiting to merge": 2})
        self.assertEqual(by_kind([*merging, agent(1, 5 * HOUR, minutes=300)]), {"Agents at work": 1, "Waiting on you": 2, "Waiting to merge": 2})
        self.assertEqual(by_kind([agent(1, 2 * HOUR), agent(1, 2 * HOUR + 1800, step="security")]), {"Agents at work": 1.5})

    def test_no_hour_of_a_run_counts_twice_whatever_happens_in_it(self):
        dice, long = random.Random(7), 60 * HOUR
        for _ in range(60):
            log = [agent(1, long, minutes=long / 60)]  # one round over it all, so each hour has a kind
            for _ in range(dice.randint(0, 25)):
                at = dice.randint(1, long - 1)
                log.append(dice.choice((green(1, at), agent(1, at, step="security", minutes=dice.randint(0, at // 60)), sent("files_held", 1, at), sent("merged", 1, at, merged_at=at), *(sent(kind, 1, at) for kind in ("stop", "wait", "retried", "claimed", "ended")))))
            self.assertAlmostEqual(sum(by_kind(log).values()), 60, 3)

    def test_an_open_wait_runs_to_the_last_event_and_one_from_before_is_left_out(self):
        last = sent("claimed", 9, 10 * HOUR)
        self.assertEqual(by_kind([sent("stop", 1, 4 * HOUR), sent("files_held", 2, 5 * HOUR), green(3, 7 * HOUR), last]), {"Waiting on you": 6, "Waiting on another run": 5, "Waiting to merge": 3})
        self.assertEqual(by_kind([sent("retried", 1, HOUR), sent("merged", 3, HOUR, merged_at=HOUR), last]), {})

    def test_a_pass_of_ci_that_led_to_no_merge_is_no_wait(self):
        for ending in (sent("dropped", 1, HOUR), sent("ended", 1, HOUR), sent("step", 1, HOUR, step="build", state="running")):
            self.assertEqual(by_kind([green(1, 0), ending, sent("claimed", 9, 9 * HOUR)]), {})
        self.assertEqual(by_kind([green(1, 0), green(1, 3 * HOUR), sent("merged", 1, 4 * HOUR)]), {"Waiting to merge": 1})  # with no time from GitHub

    def test_a_wait_or_a_round_past_midnight_counts_on_the_day_it_began(self):
        for log in ([sent("stop", 1, 23 * HOUR), sent("retried", 1, 25 * HOUR)], [agent(1, 25 * HOUR, minutes=120)], [sent("files_held", 1, 23 * HOUR), sent("claimed", 1, 25 * HOUR)]):
            [row] = figures(HOURS, log)
            self.assertEqual((row["time"], sum(row[kind] for kind in KINDS)), (0, 2))
        rows = figures(HOURS, [agent(1, 25 * HOUR, minutes=120), agent(1, 26 * HOUR, step="qa-fix", minutes=90)])  # two at once
        self.assertEqual([(row["time"], row["Agents at work"]) for row in rows], [(0, 2), (DAY * 1000, 1)])

    def test_files_held_in_a_row_is_one_wait_to_the_next_move(self):
        held = [sent("files_held", 1, at * HOUR) for at in (1, 2, 24)]
        rows = figures(HOURS, [*held, sent("step", 1, 26 * HOUR, step="build", state="running")])
        self.assertEqual([(row["time"], row["Waiting on another run"]) for row in rows], [(0, 25)])

    def test_each_running_total_names_its_rows(self):
        """With none named, SQLite stops at the current row and MAX in Grafana reads the whole run, so days come out wrong there alone."""
        sql = panels()[HOURS]["targets"][-1]["expression"]
        totals = re.findall(r"(?:MAX|SUM)\((?:[^()]|\([^()]*\))*\) OVER \((?:[^()]|\([^()]*\))*\)", sql)
        self.assertEqual(len(totals), 9)
        for total in totals:
            self.assertIn("ROWS BETWEEN UNBOUNDED PRECEDING AND", total)

    def test_what_ends_a_stop(self):
        ends = [("ended", {}), ("dropped", {}), ("posted", {"outcome": "reviewed"}), ("sent_to", {"outcome": "x"}), ("finding", {"outcome": "dropped"}), ("posted", {}), ("intervened", {"what": "talk"}), ("intervened", {"what": "your-review"})]
        ends += [(kind, {}) for kind in ("answered", "resumed", "unparked", "went_on", "overridden", "passed", "rejected", "landed")]
        found = [by_kind([sent("stop", 1, 0), sent(kind, 1, HOUR, **more), sent("claimed", 2, 9 * HOUR)])["Waiting on you"] for kind, more in ends]
        self.assertEqual(found, [1, 1, 1, 9, 9, 9, 9, 9] + [1] * 8)

    def test_the_query_names_only_types_that_workshop_logs_or_logged(self):
        before = {"parked", "waiting", "passed", "rejected", "landed", "unparked"}  # the store still holds lines sent under these
        names = set(re.search(r'type=~"([^"]*)"', panels()[HOURS]["targets"][0]["expr"])[1].split("|"))
        self.assertLessEqual(names - before, table().keys())
        self.assertLessEqual(before, names - table().keys())


class Steps(unittest.TestCase):
    def test_the_rows_are_dearest_first_with_each_figure(self):
        now = [agent(1, 1, "qa-fix", 30, usd=2.0), agent(1, 2, "build", 10, usd=3.0), agent(2, 3, "build", 50, usd=5.0), agent(2, 4, "build", 60, usd=None), agent(2, 5, "build", 9, usd=1.0, check=True)]
        self.assertEqual(
            [tuple(row.values()) for row in figures(STEPS, now, before=[agent(1, 1, "build", usd=6.0)])],
            [("build", 2, 50, 3, 9, 0.5), ("qa-fix", 0.5, 30, 1, 2, None)],  # new this week, so no change
        )

    def test_no_name_chat_find_score_and_panel_are_other(self):
        log = [agent(1, 1, "", 8), sent("spent", 1, 2, step="chat-find", minutes=1, usd=1.0), agent(1, 3, "score", check=True), agent(1, 4, "panel", check=True)]
        del log[0]["step"]
        self.assertEqual([tuple(row.values())[:5] for row in figures(STEPS, log)], [("other", 8 / 60, 8, 1, 4)])

    def test_your_own_time_has_spend_and_no_hours(self):
        [row] = figures(STEPS, [sent("spent", 1, 1, step="your-review", minutes=90, usd=2.0)])
        self.assertEqual(tuple(row.values()), ("your-review", None, None, 0, 2, None))

    def test_the_rows_add_up_to_all_spend_and_all_rounds(self):
        dice = random.Random(3)
        for _ in range(60):
            log = [agent(n, n, dice.choice(("", "chat-find", "score", "panel", "principal", *(f"step-{i}" for i in range(30)))), dice.randint(0, 90), usd=dice.choice((None, 0.0, dice.random() * 9)), **dice.choice(({}, {"check": True}, {"launch": None}))) for n in range(dice.randint(1, 80))]
            rows = figures(STEPS, log)
            self.assertAlmostEqual(sum(row["Spend"] for row in rows), sum(one.get("usd", 0) for one in log))
            self.assertEqual(sum(row["Rounds"] for row in rows), sum("launch" in one and "check" not in one for one in log))
            self.assertEqual([row["Spend"] for row in rows], sorted((row["Spend"] for row in rows), reverse=True))


def load(ts, host="a", **figures):
    """A `machine` event of a tick. A figure of `None` is one the tick left out."""
    fields = {"host": host, "cores": 8, "load": 1.0, "ram": 50.0, "swap": 0.0, "runs": 2, "steps": [], "agents": 3, "cpu": 40.0, "cpu_wait": 10.0, "memory_wait": 1.0, "io_wait": 5.0} | figures
    return sent("machine", "machine", ts, **{name: value for name, value in fields.items() if value is not None})


class Load(unittest.TestCase):
    def rows(self, *log):
        return [tuple(row.values()) for row in figures(LOAD, list(log))]

    def test_the_figures_of_two_machines_stay_apart(self):
        log = [load(600, "b", runs=7, cpu=90.0, cpu_wait=30.0, memory_wait=2.5, io_wait=8.0), load(600), load(900, runs=0, cpu=0.0, cpu_wait=0.0, memory_wait=0.0, io_wait=0.0)]
        self.assertEqual(self.rows(*log), [(600_000, "a", 2, 40, 10, 1, 5), (600_000, "b", 7, 90, 30, 2.5, 8), (900_000, "a", 0, 0, 0, 0, 0)])

    def test_a_missing_figure_is_a_gap_and_never_0(self):
        self.assertEqual(self.rows(load(600, cpu=None, cpu_wait=None, memory_wait=None, io_wait=None), load(900, io_wait=None)), [(600_000, "a", 2, None, None, None, None), (900_000, "a", 2, 40, 10, 1, None)])
        custom = panels()[LOAD]["fieldConfig"]["defaults"]["custom"]
        self.assertFalse(custom["spanNulls"])
        self.assertLess(custom["insertNulls"], 20 * 60 * 1000)  # a tick that is off shows as a gap too

    def test_each_machine_gets_a_chart_and_runs_have_an_axis_of_their_own(self):
        panel = panels()[LOAD]
        self.assertEqual(panel["repeat"], "host")
        self.assertEqual(panel["fieldConfig"]["defaults"]["unit"], "percent")
        [override] = panel["fieldConfig"]["overrides"]
        self.assertEqual(override["matcher"]["options"], "Live runs")
        self.assertLessEqual({("unit", "none"), ("custom.axisPlacement", "right")}, {(one["id"], one["value"]) for one in override["properties"]})


class Reviews(unittest.TestCase):
    def end(self, work_item, ts, verdict, step="ai-review"):
        return sent("step", work_item, ts, step=step, state="done", verdict=verdict)

    def test_the_share_that_sent_work_back_by_day_and_by_step_and_model(self):
        log = [
            *(agent(1, 100, "ai-review", 1), agent(1, 101, "ai-review", 1, model="haiku", check=True), self.end(1, 102, "CHANGES_NEEDED")),  # a check call is no second review
            *(agent(2, 200, "ai-review", 1), self.end(2, 260, "PASS"), agent(2, 900, "second-check", 1, model="opus"), self.end(2, 960, "NOT_SAFE", "second-check")),
            *(agent(3, DAY + 60, "security", 5), self.end(3, DAY + 61, "PASS", "security"), agent(1, 300, "build", 1), self.end(1, 301, "FAILED", "build")),
        ]
        for lines in (log, [old(one) for one in log]):
            self.assertEqual(figures(SHARE, lines), [{"time": 0, "Sent work back": 0.5}])  # the last one began before midnight
            self.assertEqual([tuple(row.values()) for row in figures(MODELS, lines)], [("ai-review", "sonnet", 2, 0.5), ("second-check", "opus", 1, 1), ("security", "sonnet", 1, 0)])


class Marks(unittest.TestCase):
    def test_both_marks_cover_every_chart_and_only_new_models_are_on_at_first(self):
        marks = dashboard()["annotations"]["list"]
        self.assertEqual([(m["name"], m["enable"]) for m in marks], [("Merges to herdr-workshop", False), ("New models", True)])
        self.assertIn('type="merged" | host=~"$host" | repo="herdr-workshop"', marks[0]["expr"])
        self.assertIn('type="new_model"', marks[1]["expr"])
        for m in marks:
            self.assertNotIn("filter", m)  # which would leave some charts out
            self.assertTrue(m["expr"].startswith("{"), m["expr"])
            self.assertEqual(m["target"]["expr"], m["expr"])
        self.assertNotIn("logs", {p["type"] for p in panels().values()})
        said = panels()["The marks on the charts"]["options"]["content"]
        self.assertRegex(said, r"Pale blue\*\*: a merge to `herdr-workshop`[^\n]*\n- \*\*Red\*\*: .*model")

    def test_the_mark_of_a_merge_takes_its_title_from_the_joined_label(self):
        mark = dashboard()["annotations"]["list"][0]
        self.assertEqual(mark["titleFormat"], "Merged {{work_item}}")
        for labels in ({"work_item": "7"}, {"ticket": "7"}):
            self.assertEqual(joined(mark["expr"], labels)["work_item"], "7")


def texts(found):
    """Every string in a dashboard: queries, SQL, titles and table settings."""
    if isinstance(found, dict):
        found = list(found.values())
    if isinstance(found, list):
        return [text for one in found for text in texts(one)]
    return [found] if isinstance(found, str) else []


class BothLabels(unittest.TestCase):
    def every(self):
        return [text for path in (DASHBOARD, SPEND) for text in texts(json.loads(path.read_text(encoding="utf-8")))]

    def test_nothing_reads_the_old_label_alone(self):
        for text in self.every():
            rest = JOIN.sub("", text).replace('"work_item", "ticket"', "")
            self.assertNotRegex(rest, r"\bticket\b")

    def test_each_query_of_work_items_joins_the_labels_before_it_reads_them(self):
        for text in self.every():
            for part in text.split(" / "):  # the spend of the Principal and the Leads has no work item, and its merges do
                if not re.search(r"\bwork_item\b", part):
                    continue
                for selector in part.split("{service_name=")[1:]:
                    with self.subTest(selector=selector[:80]):
                        join = JOIN.search(selector)
                        self.assertIsNotNone(join)
                        self.assertEqual(join.groups(), ("work_item", "work_item", "ticket"))
                        self.assertNotRegex(selector[: join.start()], r"\bwork_item\b")


class Page(unittest.TestCase):
    def test_the_page_names_each_panel_and_what_the_figures_leave_out(self):
        page = DOC.read_text(encoding="utf-8")
        for title in panels():
            with self.subTest(panel=title):
                self.assertIn(f"**{title}**", page)
        for question in PARTS:
            self.assertIn(f"\n## {question}\n", page)
        for said in ("delivery-dashboard.json", "see-delivery-over-time.png", "files_held", "max_query_series", "counts as $0", "before the range", "day it began", "are off at first"):
            self.assertIn(said, page)

    def test_grafana_takes_more_cells_into_sql_and_the_page_says_why(self):
        service = COMPOSE.read_text(encoding="utf-8").split("\n  lgtm:\n")[1]
        limit = int(re.search(r'(?m)^      GF_EXPRESSIONS_SQL_EXPRESSION_CELL_LIMIT: "(\d+)"', service)[1])
        self.assertGreater(limit, 100_000)
        said = DOC.read_text(encoding="utf-8").split("\n## Long ranges\n")[1]
        for words in ("`GF_EXPRESSIONS_SQL_EXPRESSION_CELL_LIMIT`", f"{limit:,}", "100,000 cells", "another compose file, add the same line"):
            self.assertIn(words, said)


if __name__ == "__main__":
    unittest.main()

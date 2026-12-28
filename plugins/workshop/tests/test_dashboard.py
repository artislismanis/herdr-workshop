import isolation  # noqa: F401
import json
import math
import random
import re
import sqlite3
import unittest
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from workshop import cost
from workshop.events import table
from workshop.features import spend_day
from workshop.features.otel import record

ROOT = Path(__file__).resolve().parents[3]
DASHBOARD = ROOT / "telemetry" / "claude-code-dashboard.json"
COMPOSE = ROOT / "telemetry" / "compose.yaml"
DOC = ROOT / "docs" / "how-to" / "track-claude-code-spend.md"

SPEND, MONEY, ITEMS, AGAIN, MODELS = TITLES = [
    "What did we spend, and is it more than the week before?",
    "What does the money go on?",
    "Which work items cost the most?",
    "How much goes on doing work again?",
    "Which models do we pay for?",
]
GROUPS = ["Principal" if group == "principal" else group for group in (*(g for g in spend_day.GROUPS if g != "other"), spend_day.OWN, "other")]
FAMILIES = ["Fable", "Opus", "Sonnet", "Haiku", "Other"]

DAY = 86400
NOW = datetime(2027, 1, 20, 12, tzinfo=UTC).timestamp()
TODAY = int(NOW // DAY)

QUERY = re.compile(r'sum by \((?P<by>[^)]*)\) \((?P<sums>.*?)\) or (?P<ends>label_replace\((?:label_replace\()*vector.*)')
SUM = re.compile(r'(?:sum by \((?P<inner>[^)]*)\) \()?sum_over_time\(\{service_name="workshop"\} \|= "spend_day" \| (?P<stages>.*?) \| unwrap usd \[(?P<range>[^]]*)\](?P<offset> offset -720h)?\)(?(inner)\))')
BOTH = 'label_replace(SUM, "logged", "in the range", "", "") or label_replace(SUM, "logged", "after it", "", "")'  # a label apart, or `or` drops the second
LABEL = re.compile(r'(\w+)(=~|=)"([^"]*)"')
# the two templates a query can run, which `frame` works out as Loki would
SHOWN = 'label_format shown=`{{ if and (ge .day (trunc 10 "${__from:date:iso}")) (le .day (trunc 10 "${__to:date:iso}")) }}yes{{ end }}`'
AGO = 'label_format ago=`{{ if lt (sub (unixEpoch now) ${__to:date:seconds}) 3600 }}{{ div (sub (unixEpoch now) (unixEpoch (toDateInZone "2006-01-02" "UTC" .day))) 86400 }}{{ else }}-{{ end }}`'


def loki_config():
    return COMPOSE.read_text(encoding="utf-8").split("\n  loki:\n    content: |\n")[1]


def dashboard():
    return json.loads(DASHBOARD.read_text(encoding="utf-8"))


def panels():
    return {p["id"]: p for top in dashboard()["panels"] for p in (top, *top.get("panels", []))}


def titled(title):
    return next(p for p in panels().values() if p["title"] == title)


def queries(panel):
    return [t.get("expr") or t.get("expression") for t in panel.get("targets", [])]


def run_sql(query, **frames):
    """Runs a panel's SQL in SQLite, over one table for each query it reads."""
    with closing(sqlite3.connect(":memory:")) as db:
        db.create_function("SUBSTRING_INDEX", 3, lambda text, sep, n: sep.join(text.split(sep)[:n] if n > 0 else text.split(sep)[n:]))
        db.create_function("FLOOR", 1, math.floor)
        db.create_function("CEIL", 1, math.ceil)
        db.create_function("ADDDATE", 2, lambda day, days: date(day_number(day) + days))
        db.create_function("CONCAT", -1, lambda *parts: "".join(map(str, parts)))
        for name, (columns, rows) in frames.items():
            quoted = ", ".join(f"`{column}`" for column in columns)
            db.execute(f"CREATE TABLE {name} ({quoted})")
            db.executemany(f"INSERT INTO {name} VALUES ({', '.join('?' * len(columns))})", rows)
        found = db.execute(query)
        return [dict(zip([c[0] for c in found.description], row)) for row in found]


def balanced(text):
    stack = []
    pairs = {")": "(", "]": "[", "}": "{"}
    quote = None
    for ch in text:
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'`":
            quote = ch
        elif ch in "([{":
            stack.append(ch)
        elif ch in pairs:
            if not stack or stack.pop() != pairs[ch]:
                return False
    return not stack and quote is None


def date(day):
    return datetime.fromtimestamp(day * DAY, UTC).strftime("%Y-%m-%d")


def day_number(day):
    return int(datetime.fromisoformat(day).replace(tzinfo=UTC).timestamp() // DAY)


def dates(first, last):
    """Each date from `first` to `last` days back."""
    return [date(TODAY - ago) for ago in range(first, last - 1, -1)]


def iso(ts):
    return datetime.fromtimestamp(ts, UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def spent(ago, usd=1.0, at=None, **more):
    """The labels of a `spend_day` event of the day `ago` days back, as workshop sends it to Loki. A field of `None` is left out."""
    ts = at if at is not None else min(NOW - 60, (TODAY - ago + 1) * DAY + 3700)
    line = {"at": datetime.fromtimestamp(ts, UTC).isoformat(), "type": "spend_day", "repo": "workshop", "key": "spend", "day": date(TODAY - ago), "host": "alpha", "group": "build", "family": "Opus", "rework": False, "work_repo": "r", "work_item": "1", "usd": float(usd)} | more
    return {"ts": ts} | {one["key"]: next(iter(one["value"].values())) for one in record(line, table(), 0)["attributes"]}


def logged(found, events, start, end, host):
    """The labels and dollars of each event that one sum in a query reads."""
    begin, stop = {"$__range": (start, end), "30d": (end - 30 * DAY, end), "720h": (end - 30 * DAY, end)}[found["range"]]
    ahead = 30 * DAY if found["offset"] else 0
    for event in events:
        labels = {name: str(value).lower() if isinstance(value, bool) else str(value) for name, value in event.items()}
        if not begin + ahead < event["ts"] <= stop + ahead:
            continue
        for stage in found["stages"].split(" | "):
            if stage == SHOWN:
                labels["shown"] = "yes" if date(start // DAY) <= labels["day"] <= date(end // DAY) else ""
            elif stage == AGO:
                labels["ago"] = str(int(NOW // DAY) - day_number(labels["day"])) if NOW - end < 3600 else "-"
            else:
                label = LABEL.fullmatch(stage)
                assert label, f"a stage this test can't read: {stage}"
                name, op, wanted = label.groups()
                wanted = host if wanted == "$host" else wanted
                if not (re.fullmatch(wanted, labels.get(name, "")) if op == "=~" else labels.get(name, "") == wanted):
                    break
        else:
            yield labels, event["usd"]


def frame(expr, events, start, end, host):
    """What Loki gives SQL for a query: one row for each value of its `by` labels, and the placeholder rows."""
    found = QUERY.fullmatch(expr)
    assert found, expr
    names = [name.strip() for name in found["by"].split(",")]
    assert SUM.sub("SUM", found["sums"]) in ("SUM", BOTH), expr
    ends = []
    for one in found["ends"].split(" or "):
        labels = dict(re.findall(r'"(\w+)", "([^"]*)", "", ""', one))
        assert list(labels) == names, expr
        ends.append((*(value.replace("${__from:date:iso}", iso(start)).replace("${__to:date:iso}", iso(end)) for value in labels.values()), 0))
    series = {}
    for part in SUM.finditer(found["sums"]):
        inner = part["inner"] and [name.strip() for name in part["inner"].split(",")]
        for labels, usd in logged(part, events, start, end, host):
            if inner:  # an inner `sum by` drops each other label
                labels = {name: labels.get(name) for name in inner}
            key = tuple(labels.get(name) for name in names)
            series[key] = series.get(key, 0) + usd
    return (*names, "__value__"), [*((*key, total) for key, total in series.items()), *ends]


def figures(title, events, days=7, end=NOW, host=".*"):
    """The rows of a panel over made-up events, for a range of `days` that ends at `end`. A panel with a `timeFrom` of its own takes that where the range ends now."""
    panel = titled(title)
    expr, sql = queries(panel)
    if "timeFrom" in panel and end == NOW:
        days = int(panel["timeFrom"].removesuffix("d"))
    return run_sql(sql, A=frame(expr, events, end - days * DAY, end, host))


def week(events, **how):
    return list(figures(SPEND, events, **how)[0].values())


def by_day(title, events, **how):
    """Each date on the axis, with the parts of its bar."""
    return {row.pop("day"): row for row in figures(title, events, **how)}


class Shape(unittest.TestCase):
    def test_the_five_questions_are_the_panels_in_order_each_with_one_line_on_how_to_read_it(self):
        found = dashboard()["panels"]
        self.assertEqual([p["title"] for p in found], [*TITLES, "Detail by step, model and host"])
        self.assertEqual([p["gridPos"]["y"] for p in found], sorted({p["gridPos"]["y"] for p in found}))
        for panel in found[:-1]:
            with self.subTest(panel=panel["title"]):
                self.assertRegex(panel["description"], r"^[^\n]+\.$")

    def test_the_page_keeps_its_identity_and_shows_utc_without_reloading(self):
        found = dashboard()
        self.assertEqual((found["uid"], found["title"], found["timezone"], found["refresh"]), ("claude-code-usage", "Claude Code usage", "utc", ""))

    def test_the_row_is_closed_and_holds_three_tables_sorted_by_spend(self):
        row = dashboard()["panels"][-1]
        self.assertEqual((row["type"], row["collapsed"]), ("row", True))
        self.assertEqual([(p["title"], p["type"]) for p in row["panels"]], [("Spend by step", "table"), ("Spend by model", "table"), ("Spend by host", "table")])
        step, model, host = row["panels"]
        for panel, label in ((step, "step"), (model, "model")):
            with self.subTest(panel=panel["title"]):
                self.assertTrue(queries(panel)[0].startswith(f"sort_desc(sum by ({label}) ("))
                self.assertEqual(panel["options"]["sortBy"], [{"displayName": "Spend", "desc": True}])
                self.assertIn("Prometheus, which drops them after 15 days", panel["description"])
        rows = run_sql(queries(host)[1], A=frame(queries(host)[0], [spent(1, 1, host="a"), spent(2, 5, host="b")], NOW - 7 * DAY, NOW, ".*"))
        self.assertEqual([(r["Host"], r["Spend"]) for r in rows], [("b", 5), ("a", 1)])
        self.assertRegex(host["description"], r"`spend_day` events in Loki, which go back .*30 days")

    def test_the_panels_above_the_row_read_spend_day_events_alone(self):
        for panel in dashboard()["panels"][:-1]:
            with self.subTest(panel=panel["title"]):
                [expr] = [t["expr"] for t in panel["targets"] if "expr" in t]
                self.assertRegex(expr, QUERY)
                self.assertEqual({t["datasource"]["type"] for t in panel["targets"]}, {"loki", "__expr__"})
                self.assertNotRegex(expr, "api_request|claude_code_")

    def test_every_query_filters_on_host_and_balances(self):
        for panel in panels().values():
            for target in panel.get("targets", []):
                with self.subTest(panel=panel["title"]):
                    if "expr" in target:
                        self.assertIn('host=~"$host"', target["expr"])
                    self.assertTrue(balanced(target.get("expr") or target["expression"]))

    def test_loki_adds_the_events_up_before_it_counts_series(self):
        for panel in panels().values():
            for expr in (t["expr"] for t in panel.get("targets", []) if "spend_day" in t.get("expr", "")):
                with self.subTest(panel=panel["title"]):
                    outer = re.match(r"sum by \([^)]*\) ", expr)[0]
                    self.assertEqual(expr.count(f"{outer}(sum_over_time("), expr.count("sum_over_time("))

    def test_descriptions_say_what_is_left_out_and_where_the_bars_end(self):
        self.assertIn("end on the newest day logged", titled(SPEND)["description"])
        self.assertIn("an older week", titled(SPEND)["description"])
        for title in (MONEY, AGAIN, MODELS):
            self.assertIn("yesterday", titled(title)["description"])
        self.assertIn("no work item is left out", titled(ITEMS)["description"])
        self.assertIn("lower it", titled(AGAIN)["description"])


class Colours(unittest.TestCase):
    def test_each_group_and_family_has_its_own_colour_in_every_chart(self):
        found = {}
        for panel in panels().values():
            for override in panel.get("fieldConfig", {}).get("overrides", []):
                for one in override["properties"]:
                    if one["id"] == "color":
                        self.assertEqual(one["value"]["mode"], "fixed")
                        found.setdefault(override["matcher"]["options"], set()).add(one["value"]["fixedColor"])
        self.assertEqual(found.keys(), {*GROUPS, *FAMILIES})
        for names in (GROUPS, FAMILIES):
            self.assertEqual({len(found[name]) for name in names}, {1})
            self.assertEqual(len(set.union(*(found[name] for name in names))), len(names))


class Week(unittest.TestCase):
    def test_the_last_7_whole_days_and_the_change_whatever_range_you_pick(self):
        log = [*(spent(ago, 3) for ago in range(1, 8)), *(spent(ago, 2) for ago in range(8, 15)), spent(20, 100)]
        for days in (1, 7, 90):
            total, change = week(log, days=days)
            self.assertEqual(total, 21)
            self.assertAlmostEqual(change, 0.5)
        panel = titled(SPEND)
        self.assertEqual((panel["timeFrom"], panel["hideTimeOverride"], panel["fieldConfig"]["defaults"]["noValue"]), ("30d", True, "No figure"))

    def test_with_yesterday_missing_the_week_ends_on_the_newest_day_logged(self):
        self.assertEqual(week([spent(ago) for ago in range(2, 22)]), [7, 0])

    def test_the_week_counts_from_the_newest_day_and_a_day_with_no_events_as_nothing(self):
        total, change = week([spent(ago) for ago in range(3, 20) if ago not in (5, 12, 13)])
        self.assertEqual(total, 6)
        self.assertAlmostEqual(change, 0.2)
        self.assertEqual(week([spent(3, 3), spent(10, 2), spent(15, 4)]), [3, None])
        self.assertEqual(week([spent(3, 3), spent(10, 2), spent(16, 4)]), [3, -0.5])

    def test_the_change_is_blank_until_a_day_as_old_as_the_week_before_is_logged(self):
        log = [spent(1, 3), spent(8, 2)]
        self.assertEqual(week([*log, spent(13, 4)]), [3, None])
        self.assertEqual(week([*log, spent(14, 4)]), [3, -0.5])
        self.assertEqual(week([spent(1, 3), spent(20, 2)]), [3, None])  # nothing to divide by

    def test_no_events_and_a_range_that_ends_in_the_past_give_no_figure(self):
        self.assertEqual(week([]), [None, None])
        self.assertEqual(week([spent(ago) for ago in range(1, 20)], end=NOW - 3 * DAY), [None, None])


OLD_SUM = f'sum_over_time({{service_name="workshop"}} |= "spend_day" | type="spend_day" | host=~"$host" | {SHOWN} | shown="yes" | unwrap usd '
OLD_DAY = 'label_replace(label_replace(vector(0), "day", "${{__{0}:date:iso}}", "", ""), "{1}", "-", "", "")'
OLD_PANELS = {  # the `by` labels and placeholder rows of each query, before Loki added the events up
    MONEY: ("day, group", " or ".join(OLD_DAY.format(end, "group") for end in ("from", "to"))),
    ITEMS: ("work_repo, other_work_item", 'label_replace(label_replace(vector(0), "work_repo", "-", "", ""), "other_work_item", "-", "", "")'),
    AGAIN: ("day, rework", " or ".join(OLD_DAY.format(end, "rework") for end in ("from", "to"))),
    MODELS: ("day, family", " or ".join(OLD_DAY.format(end, "family") for end in ("from", "to"))),
    "Spend by host": ("host", 'label_replace(vector(0), "host", "-", "", "")'),
}
OLD_WEEK = "SELECT SUM(CASE WHEN ago * 1 BETWEEN 1 AND 7 THEN __value__ END) AS `Last 7 whole days`, CASE WHEN MAX(ago * 1) >= 14 THEN SUM(CASE WHEN ago * 1 BETWEEN 1 AND 7 THEN __value__ END) / NULLIF(SUM(CASE WHEN ago * 1 BETWEEN 8 AND 14 THEN __value__ ELSE 0 END), 0) - 1 END AS `Change from the week before` FROM A WHERE ago <> '-'"


def old_query(title):
    by, ends = OLD_PANELS[title]
    return f'sum by ({by}) (label_replace({OLD_SUM}[$__range]), "logged", "in the range", "", "") or label_replace({OLD_SUM}[720h] offset -720h), "logged", "after it", "", "")) or {ends}'


class OldAndNew(unittest.TestCase):
    def test_the_five_panels_give_the_figures_of_the_old_queries(self):
        dice = random.Random(1607)
        for _ in range(200):
            log = [spent(ago, dice.random() * 9, at=NOW - dice.randint(60, DAY), host=dice.choice("ab"), group=dice.choice((*spend_day.GROUPS, spend_day.OWN, None)), family=dice.choice((*FAMILIES, None)), rework=dice.random() < 0.3, work_repo=dice.choice(("r", "s")), work_item=dice.choice(("1", "2", "3", "none"))) for ago in (dice.randint(1, 40) for _ in range(dice.randint(0, 60)))]
            days, back, host = dice.randint(1, 30), dice.choice((0, 5)), dice.choice((".*", "a"))
            end = NOW - back * DAY
            for title in OLD_PANELS:
                expr, sql = queries(titled(title))
                old, new = (run_sql(sql, A=frame(one, log, end - days * DAY, end, host)) for one in (old_query(title), expr))
                self.assertEqual(new, old, title)

    def test_with_yesterday_logged_and_nothing_for_today_the_week_is_the_old_one(self):
        dice = random.Random(1607)
        expr = queries(titled(SPEND))[0]
        for _ in range(500):
            log = [spent(ago, dice.random() * 9) for ago in (1, *(dice.randint(1, 29) for _ in range(dice.randint(0, 40))))]
            old = run_sql(OLD_WEEK, A=frame(expr, log, NOW - 30 * DAY, NOW, ".*"))[0]
            total, change = week(log)
            was_total, was_change = old.values()
            self.assertAlmostEqual(total, was_total)
            self.assertEqual(change is None, was_change is None)
            if change is not None:
                self.assertAlmostEqual(change, was_change)


class Bars(unittest.TestCase):
    def test_the_six_groups_and_the_five_families_are_the_series(self):
        self.assertEqual(list(by_day(MONEY, [spent(1)])[date(TODAY - 1)]), GROUPS)
        self.assertEqual(sorted({spend_day._family(model) for model in cost.RATES}), sorted(FAMILIES[:-1]))
        self.assertEqual(list(by_day(MODELS, [spent(1)])[date(TODAY - 1)]), FAMILIES)

    def test_the_parts_of_each_bar_add_up_to_the_spend_of_its_day(self):
        dice = random.Random(1564)
        groups, families = [*spend_day.GROUPS, spend_day.OWN, "new-group", None], [*FAMILIES, "NewFamily", None]
        for _ in range(200):
            log = [spent(ago, dice.random() * 9, at=dice.uniform((TODAY - ago + 1) * DAY, NOW) if ago > 1 else NOW - 60, group=dice.choice(groups), family=dice.choice(families), rework=dice.random() < 0.3, work_item=dice.choice(("1", "2", "none")), host=dice.choice("ab")) for ago in (dice.randint(1, 40) for _ in range(dice.randint(0, 60)))]
            days, back = dice.randint(1, 30), dice.choice((0, 0, 5))
            end, shown = NOW - back * DAY, dates(back + days, back)
            total = {day: sum(event["usd"] for event in log if event["day"] == day) for day in shown}
            for title in (MONEY, MODELS):
                found = {day: sum(parts.values()) for day, parts in by_day(title, log, days=days, end=end).items()}
                self.assertEqual(list(found), shown if any(total.values()) else [], title)
                for day, usd in found.items():
                    self.assertAlmostEqual(usd, total[day], msg=(title, day))

    def test_a_range_that_ends_before_today_keeps_the_days_logged_after_it(self):
        log = [spent(1, 1), spent(2, 2), spent(2, 4, at=NOW - 60, host="b"), spent(3, 8)]  # a day is logged after it ends, and host b was off
        for title in (MONEY, MODELS):
            for back, wanted in ((1, {2: 6, 1: 1}), (2, {3: 8, 2: 6})):
                with self.subTest(title=title, back=back):
                    found = by_day(title, log, days=1, end=NOW - back * DAY)
                    self.assertEqual({day: sum(parts.values()) for day, parts in found.items()}, {date(TODAY - ago): usd for ago, usd in wanted.items()})
        end = NOW - 2 * DAY
        self.assertEqual(list(by_day(AGAIN, log, days=1, end=end)), dates(3, 2))
        self.assertEqual([row["Spend"] for row in figures(ITEMS, log, days=1, end=end)], [14])
        self.assertEqual({row["Host"]: row["Spend"] for row in figures("Spend by host", log, days=1, end=end)}, {"alpha": 10, "b": 4})

    def test_a_group_or_family_the_page_does_not_list_or_none_at_all_is_other(self):
        log = [spent(1, 1), spent(1, 2, group=None, family=None), spent(1, 4, group="new-group", family="NewFamily")]
        self.assertEqual(by_day(MONEY, log)[date(TODAY - 1)], {name: {"build": 1, "other": 6}.get(name, 0) for name in GROUPS})
        self.assertEqual(by_day(MODELS, log)[date(TODAY - 1)], {name: {"Opus": 1, "Other": 6}.get(name, 0) for name in FAMILIES})

    def test_a_bar_takes_its_date_from_the_day_and_not_from_when_it_was_logged(self):
        log = [spent(ago, ago, at=NOW - 60) for ago in range(1, 9)]
        found = by_day(MONEY, log, days=8)
        self.assertEqual({day: sum(parts.values()) for day, parts in found.items()}, {date(TODAY - ago): ago for ago in range(9)})
        for title in (MONEY, AGAIN, MODELS):
            self.assertEqual(titled(title)["options"]["xField"], "day")

    def test_a_day_outside_the_range_has_no_bar_though_it_was_logged_inside_it(self):
        log = [spent(1, 1), spent(20, 100, at=NOW - 60)]
        for title in (MONEY, AGAIN, MODELS):
            self.assertEqual(list(by_day(title, log)), dates(7, 0), title)
        self.assertEqual([row["Spend"] for row in figures(ITEMS, log)], [1])

    def test_a_day_with_no_spend_keeps_an_empty_place_on_the_axis(self):
        log = [spent(1), spent(3)]
        for title, full, empty in ((MONEY, 1, 0), (MODELS, 1, 0), (AGAIN, 0, None)):
            with self.subTest(title=title):
                found = by_day(title, log, days=4)
                self.assertEqual(list(found), dates(4, 0))
                heights = [None if None in parts.values() else sum(parts.values()) for parts in found.values()]
                self.assertEqual(heights, [empty, full, empty, full, empty])

    def test_the_host_picker_leaves_out_the_other_hosts(self):
        log = [spent(1, 1, host="a"), spent(1, 2, host="b")]
        self.assertEqual(sum(by_day(MONEY, log, host="b")[date(TODAY - 1)].values()), 2)

    def test_each_panel_is_empty_with_no_events(self):
        for title in (MONEY, ITEMS, AGAIN, MODELS):
            self.assertEqual(figures(title, []), [], title)


class DoneAgain(unittest.TestCase):
    def test_the_share_of_each_day_that_is_rework_is_the_one_series(self):
        log = [spent(2, 3), spent(2, 1, rework=True), spent(1, 5), spent(1, 5, group="principal")]
        self.assertEqual(figures(AGAIN, log, days=2), [{"day": date(TODAY - 2), "Done again": 0.25}, {"day": date(TODAY - 1), "Done again": 0}, {"day": date(TODAY), "Done again": None}])


class StepGaps(unittest.TestCase):
    def test_a_blank_step_gets_a_gap_name(self):
        cases = {
            "qa": {"step": "qa", "role": "run", "repo": "r"},
            **{role: {"role": role, "repo": "r"} for role in ("principal", "lead", "operator")},
            "own session": {},
            "one-shot": {"repo": "r", "work_item": "1"},
            "untagged": {"role": "run", "repo": "r", "work_item": "1"},
        }
        older = [(name, {("ticket" if tag == "work_item" else tag): value for tag, value in tags.items()}) for name, tags in cases.items()]
        [expr] = queries(titled("Spend by step"))
        joined = re.search(r'"gap", ";", ((?:"\w+"(?:, )?)+)\)', expr)[1]
        rules = re.findall(r'"step", "([^"]+)", "gap", "([^"]+)"\)', expr)
        for name, tags in [*cases.items(), *older]:
            with self.subTest(name=name, tags=tags):
                gap = ";".join(tags.get(label, "") for label in re.findall(r"\w+", joined))
                step = tags.get("step", "")
                for value, pattern in rules:
                    step = found.expand(value.replace("$", "\\")) if (found := re.fullmatch(pattern, gap)) else step
                self.assertEqual(step, name)


class HostPicker(unittest.TestCase):
    def test_host_variable_is_multi_select_with_all_as_default(self):
        variables = dashboard()["templating"]["list"]
        self.assertEqual([v["name"] for v in variables], ["host"])
        host = variables[0]
        self.assertTrue(host["multi"] and host["includeAll"])
        self.assertEqual(host["current"]["value"], ["$__all"])

    def test_loki_indexes_host_and_compose_mounts_the_config(self):
        loki = loki_config()
        self.assertIn("action: index_label", loki)
        self.assertRegex(loki, r"attributes:\n\s+- host\n")
        self.assertNotIn("ignore_defaults", loki)
        self.assertIn("      - source: loki\n        target: /otel-lgtm/loki-config.yaml\n", COMPOSE.read_text(encoding="utf-8"))

    def test_loki_takes_records_as_old_as_the_first_event(self):
        self.assertIn("reject_old_samples_max_age: 8760h", loki_config())

    def test_all_matches_a_request_with_no_host(self):
        host = dashboard()["templating"]["list"][0]
        self.assertTrue(re.fullmatch(host["allValue"], ""))


class Guide(unittest.TestCase):
    def test_it_names_each_panel_the_groups_and_the_gaps(self):
        doc = DOC.read_text(encoding="utf-8")
        for panel in panels().values():
            with self.subTest(panel=panel["title"]):
                self.assertIn(panel["title"], doc)
        for name in (*GROUPS, *FAMILIES):
            self.assertIn(f"`{name}`", doc)
        for said in ("`host` variable", "workshop/features/spend_day.md)", "(track-claude-code-spend.png)", "30 days", "5%", "fill-spend", "30 days after the range ended", "fixed dates that end in the past", "an empty place", "end on the newest day logged", "13 or more days older", "20,000 series", "A machine with no workshop"):
            self.assertIn(said, doc)
        self.assertIn("counts the series a query gives back", COMPOSE.read_text(encoding="utf-8"))
        for name in ("principal", "lead", "operator", "own session", "one-shot", "untagged"):
            with self.subTest(name=name):
                self.assertRegex(doc, rf"(?m)^- `{name}`: ")

    def test_no_page_names_a_panel_that_has_gone(self):
        gone = ("Spend by repo", "Spend by size and risk", "Spend outside a size and risk", "Spend by round", "Spend by work item and step", "Cache writes by step", "Lead spend per merged work item", "Chat cost per merged work item","Spend per day by step and model", "What each step costs over time", "API requests")
        for path in (ROOT / "docs" / "how-to").glob("*.md"):
            text = path.read_text(encoding="utf-8")
            for title in gone:
                with self.subTest(page=path.name, title=title):
                    self.assertNotIn(title, text)


if __name__ == "__main__":
    unittest.main()

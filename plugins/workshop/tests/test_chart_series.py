"""No chart under `telemetry/` can draw more than six series, or split by two labels. Each is proved from its query alone."""

import isolation  # noqa: F401
import json
import re
import unittest
from pathlib import Path

TELEMETRY = Path(__file__).resolve().parents[3] / "telemetry"
MOST = 6
CHARTS = {"stat", "timeseries", "barchart"}
NOT_CHARTS = {"row", "table", "text", "logs"}
WORDS = {"AND", "OR", "NOT", "IN", "BETWEEN", "IS", "NULL", "MAX", "MIN"}


class Unread(Exception):
    """Why the query of a chart proves no limit."""


def walk(panels):
    for panel in panels:
        yield panel
        yield from walk(panel.get("panels") or [])


def masked(text):
    """The text with what is in brackets or quotes blanked, so a search finds the top level alone."""
    found, depth, quote = [], 0, None
    for ch in text:
        if quote:
            quote = None if ch == quote else quote
            found.append("_")
        elif ch in "\"'`":
            quote = ch
            found.append("_")
        else:
            depth -= ch == ")"
            found.append("_" if depth else ch)
            depth += ch == "("
    return "".join(found)


def outer(sql):
    """The columns of the last step of a query, as name and text, and its `GROUP BY` terms."""
    top = masked(sql)
    if not (start := re.search(r"\bSELECT\b", top)) or not (end := re.compile(r"\bFROM\b").search(top, start.end())):
        raise Unread("no list of columns")
    cuts = [start.end(), *(at for at in range(start.end(), end.start()) if top[at] == ","), end.start()]
    columns = [sql[a:b].strip(" ,") for a, b in zip(cuts, cuts[1:])]
    if any(masked(column).endswith("*") for column in columns):
        raise Unread("`*` has no fixed columns")
    grouped = re.search(r"\bGROUP BY\b(.*?)(?=\bORDER BY\b|\bHAVING\b|\bLIMIT\b|$)", top)
    return {re.split(r"\s+AS\s+", column)[-1].strip("`"): column for column in columns}, grouped[1].split(",") if grouped else []


def from_sql(panel, sql):
    columns, grouped = outer(sql)
    axis = panel.get("options", {}).get("xField") or ("time" if panel["type"] == "timeseries" else None)
    if panel.get("options", {}).get("reduceOptions", {}).get("values"):
        raise Unread("each row is a series")
    if any(one["id"] != "convertFieldType" for one in panel.get("transformations", [])):
        raise Unread("a transformation can add series")
    if len(grouped) != (1 if axis else 0) or (axis and axis not in columns):
        raise Unread("not one row for each place on the axis")
    conditions = [re.sub(r"'[^']*'|\w+\.__value__|__value__", "", one) for column in columns.values() for one in re.findall(r"\bWHEN\b(.*?)\bTHEN\b", column)]
    labels = {word for one in conditions for word in re.findall(r"[A-Za-z_]\w*", one) if word.upper() not in WORDS}
    if len(labels) > 1:
        raise Unread(f"splits by {sorted(labels)}")
    return len([name for name in columns if name != axis])


def from_query(target):
    """A limit a query in LogQL or PromQL sets itself: `topk` at one point in time, or one sum of all."""
    expr = target.get("expr", "").strip()
    if any("," in labels for labels in re.findall(r"\b(?:by|without)\s*\(([^)]*)\)", expr)):
        raise Unread("splits by more than one label")
    if not (found := re.match(r"(topk|bottomk|sum|avg|min|max|count)\s*\(", expr)) or masked(expr).find(")") != len(expr) - 1:
        raise Unread("no limit in the query")
    if found[1] not in ("topk", "bottomk"):
        return 1
    if not (target.get("instant") or target.get("queryType") == "instant"):
        raise Unread("over a range, `topk` picks anew at each step")
    return int(re.match(r"\w+\s*\(\s*(\d+)", expr)[1])


def series(panel):
    """The most series a chart can draw."""
    if panel["type"] not in CHARTS:
        raise Unread(f"an unknown kind of panel, `{panel['type']}`")
    shown = [target for target in panel.get("targets", []) if not target.get("hide")]
    if not shown:
        raise Unread("no query")
    if only := [one["options"]["include"]["names"] for one in panel.get("transformations", []) if one["id"] == "filterFieldsByName"]:
        if any(not target.get("expr", "").startswith("{") for target in shown):
            raise Unread("only a query of log lines gives one frame")
        return len(shown) * len(only[0])
    if not any(target.get("type") == "sql" for target in shown):
        return sum(from_query(target) for target in shown)
    if len(shown) > 1:
        raise Unread("its inputs are drawn too")
    return from_sql(panel, shown[0]["expression"])


def faults(dashboard):
    for panel in walk(dashboard["panels"]):
        if panel["type"] in NOT_CHARTS:
            continue
        try:
            if (most := series(panel)) > MOST:
                yield f"{panel.get('title')}: {most} series"
        except Unread as why:
            yield f"{panel.get('title')}: {why}"


class SixSeries(unittest.TestCase):
    maxDiff = None

    def test_each_chart_of_each_dashboard_draws_six_series_at_most(self):
        files = sorted(TELEMETRY.rglob("*.json"))
        self.assertGreaterEqual(len(files), 4)
        for path in files:
            with self.subTest(file=path.name):
                self.assertEqual(list(faults(json.loads(path.read_text(encoding="utf-8")))), [])

    def test_a_chart_with_no_proof_fails_nested_ones_included(self):
        def chart(expr, kind="timeseries", **more):
            return {"type": kind, "title": "t", "targets": [{"refId": "A", "expr": expr} | more]}

        def sql(expression, kind="barchart"):
            return {"type": kind, "title": "t", "options": {"xField": "day"}, "targets": [{"refId": "B", "type": "sql", "expression": expression}]}

        seven = ", ".join(f"SUM(c) AS c{n}" for n in range(7))
        bad = {
            "seven columns": sql(f"SELECT day, {seven} FROM A GROUP BY day"),
            "every column": sql("SELECT * FROM A GROUP BY day"),
            "a split in rows": sql("SELECT day, step, SUM(v) AS v FROM A GROUP BY day, step"),
            "rows left long": sql("SELECT day, step, v FROM A"),
            "two labels": sql("SELECT day, SUM(CASE WHEN step = 'a' THEN v END) AS a, SUM(CASE WHEN model = 'b' THEN v END) AS b FROM A GROUP BY day"),
            "no limit": chart("sum by (step) (x)"),
            "topk over a range": chart("topk(5, sum by (step) (x))"),
            "topk too high": chart("topk(20, sum by (step) (x))", instant=True),
            "topk of two labels": chart("topk(5, sum by (step, model) (x))", instant=True),
            "a sum and more": chart("sum(x) or sum by (step) (x)"),
            "lines of a split query": chart("sum by (step) (x)") | {"transformations": [{"id": "filterFieldsByName", "options": {"include": {"names": ["Time"]}}}]},
            "a kind it can't read": chart("sum(x)", kind="piechart"),
        }
        for name, panel in bad.items():
            with self.subTest(name=name):
                self.assertEqual(len(list(faults({"panels": [{"type": "row", "panels": [panel]}]}))), 1)
        logs = chart('{a="b"}', kind="stat") | {"transformations": [{"id": "filterFieldsByName", "options": {"include": {"names": ["Time"]}}}]}
        good = [logs, chart("sum(x)"), chart("topk(6, sum by (step) (x))", instant=True), sql("SELECT day, SUM(v) AS a FROM A GROUP BY day"), chart("x", kind="table")]
        self.assertEqual(list(faults({"panels": good})), [])


if __name__ == "__main__":
    unittest.main()

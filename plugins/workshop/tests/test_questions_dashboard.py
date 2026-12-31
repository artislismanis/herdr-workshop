"""The page of six questions and the page of trials, as Grafana imports them."""

import isolation  # noqa: F401
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_dashboard import balanced  # noqa: E402
from test_trial_verdict import arms  # noqa: E402
from workshop import events  # noqa: E402
from workshop.boardview import WORK  # noqa: E402
from workshop.features import verdict, week_figures  # noqa: E402

TELEMETRY = Path(__file__).resolve().parents[3] / "telemetry"
ACTIONS = {
    "Do we finish more?": "read the next panel",
    "Where does the time go?": "file a fix for the first",
    "Why is work sent back?": "change the prompt of the step that causes most",
    "What stops for me?": "change the setting or automate the answer",
    "What does a merge cost?": "try a cheaper model on the dearest step",
    "Which trial wins?": "keep the winner and end the trial",
}


def page(name):
    return json.loads((TELEMETRY / f"{name}-dashboard.json").read_text(encoding="utf-8"))


QUESTIONS, TRIALS = page("questions"), page("trials")
LAST, *SIX = QUESTIONS["panels"]
EXPRS = [t["expr"] for p in [*QUESTIONS["panels"], *TRIALS["panels"]] for t in p["targets"]]


def shown(panel, name):
    """The settings of one column."""
    return next({one["id"]: one["value"] for one in o["properties"]} for o in panel["fieldConfig"]["overrides"] if o["matcher"]["options"] == name)


def colours(panel, name):
    return {value: one["color"] for value, one in shown(panel, name)["mappings"][0]["options"].items()}


LIST, BLOCK, GAP, PROVEN = "Trials of the last 30 days", "What is on trial?", "How big is the gap?", "Is it proven?"


def named(title):
    return next(p for p in TRIALS["panels"] if p["title"] == title)


def read(title):
    """The fields a panel's query keeps."""
    return set(named(title)["targets"][0]["expr"].rpartition("| keep ")[2].split(", "))


def did(title, transformation):
    return next(t["options"] for t in named(title)["transformations"] if t["id"] == transformation)


class Pages(unittest.TestCase):
    def test_six_questions_each_with_its_action_in_view(self):
        self.assertEqual([p["title"] for p in SIX], list(ACTIONS))
        for panel, action in zip(SIX, ACTIONS.values(), strict=True):
            with self.subTest(panel["title"]):
                self.assertIn(action, panel["fieldConfig"]["overrides"][0]["properties"][0]["value"])
                self.assertIn(action, panel["description"])

    def test_it_fits_one_screen_with_at_most_five_rows_a_panel(self):
        self.assertLessEqual(max(p["gridPos"]["y"] + p["gridPos"]["h"] for p in QUESTIONS["panels"]), 22)
        for panel in [*QUESTIONS["panels"], *TRIALS["panels"]]:
            self.assertLessEqual(len(panel["targets"]), 5)

    def test_each_query_takes_the_newest_line_of_one_machine_and_does_no_sum(self):
        for panel in [*QUESTIONS["panels"], *TRIALS["panels"]]:
            listed = panel is named(LIST)  # it takes many lines, and keeps the newest of each trial
            for target in panel["targets"]:
                with self.subTest(target["expr"]):
                    self.assertTrue(target["expr"].startswith('{service_name="workshop"} | host="$host"'))
                    self.assertEqual((target["maxLines"], target["direction"], target["queryType"]), (5000 if listed else 1, "backward", "range"))
                    self.assertTrue(balanced(target["expr"]))
                    self.assertNotRegex(target["expr"], r"_over_time|unwrap|\b(sum|avg|topk|quantile|add|sub|mul|div|addf|subf|mulf|divf)\b")
            allowed = {"extractFields", "merge", "organize", "filterFieldsByName", "convertFieldType"} | ({"sortBy", "groupBy", "filterByValue"} if listed else set())
            self.assertLessEqual({t["id"] for t in panel["transformations"]}, allowed)
        for found in (QUESTIONS, TRIALS):
            host = found["templating"]["list"][0]
            self.assertEqual((host["name"], host["multi"], host["includeAll"]), ("host", False, False))

    def test_the_panels_read_every_row_and_only_fields_that_are_sent(self):
        def row_of(expr):
            return tuple(re.search(rf'\| {name}="([^"]*)"', expr)[1] for name in ("question", "row"))

        rows = [(one["question"], str(one["row"])) for one in week_figures.rows([], 0, WORK)]
        self.assertEqual([row_of(expr) for expr in EXPRS if "week_figure" in expr], [one for one in rows if one[0] != "late"])
        on_delivery = [t["expr"] for p in page("delivery")["panels"] for t in p.get("targets", []) if 'question="late"' in t.get("expr", "")]
        self.assertEqual({row_of(expr) for expr in on_delivery}, {one for one in rows if one[0] == "late"})
        for kind in ("week_figure", "trial_verdict"):
            event = events.table()[kind]
            sent = {name for name, one in (event.required | event.optional).items() if one.mark}
            made = {"cost", "minutes", "later_bugs", "fact", "said", "main", "trial", "figure"}  # by label_format, in the query itself
            for expr in (expr for expr in EXPRS if f'type="{kind}"' in expr):
                used = set(re.findall(r"\{\{[^}]*?\.(\w+)", expr)) | set(re.search(r"keep (.*)$", expr)[1].split(", "))
                self.assertLessEqual(used - made, sent, expr)

    def test_the_line_at_the_top_is_the_last_event_of_any_type(self):
        self.assertEqual({t["expr"] for t in LAST["targets"]}, {'{service_name="workshop"} | host="$host"'})
        self.assertEqual((LAST["timeFrom"], LAST["fieldConfig"]["defaults"]["noValue"], LAST["gridPos"]["y"]), ("14d", "No event in the last 14 days", 0))

    def test_only_worse_is_amber_and_too_few_is_grey(self):
        for panel in SIX[:5]:
            found = colours(panel, "state")
            self.assertEqual(found, {"worse": "orange", "not worse": "transparent", "too few merges to judge": "#6e7079", "not judged": "transparent"})
            self.assertEqual(shown(panel, "state")["mappings"][0]["options"][week_figures.FEW]["text"], "Too few merges to judge")
        found = colours(SIX[5], "verdict")
        self.assertEqual({name for name, colour in found.items() if colour == "transparent"}, {verdict.EARLY})
        self.assertEqual(found.keys(), {verdict.KEEP, verdict.DROP, verdict.SAME, verdict.EARLY})

    def test_the_trials_panel_opens_one_trial_picked_from_a_list(self):
        self.assertIn("/d/workshop-trials?var-host=${host:percentencode}&var-trial=${__value.text:percentencode}", shown(SIX[5], "trial_name")["links"][0]["url"])
        self.assertEqual(TRIALS["uid"], "workshop-trials")
        picker = TRIALS["templating"]["list"][1]
        self.assertEqual((picker["query"]["type"], picker["query"]["label"], picker["multi"]), (2, "trial_name", False))  # 2 lists the values of a field
        self.assertIn('host="$host" | type="trial_verdict"', picker["query"]["stream"])
        text = " ".join(t["expr"] for p in TRIALS["panels"] for t in p["targets"])
        for name in ("verdict", "runs_to_come", *(f"{arm}_{figure}" for arm in verdict.ARMS for figure in verdict.PAIRED)):
            self.assertIn(f".{name} ", text)

    def test_the_panels_of_one_trial_read_the_words_the_state_and_the_gap(self):
        self.assertEqual(read(BLOCK), {"why", "tests", "expects", "wins", "started"})
        text = named(BLOCK)["targets"][0]["expr"]
        self.assertIn("{{ if .why }}{{ .why }}\n\n{{ end }}What we test: {{ .tests }}\nWhat we expect: {{ .expects }}\nWhat counts as a win: {{ .wins }}\nStart date: {{ .started }}", text)
        self.assertEqual(named(BLOCK)["type"], "logs")  # which shows text as text
        self.assertEqual(read(GAP), {"gap_line", "low", "gap", "high"})
        self.assertEqual(set(did(GAP, "filterFieldsByName")["include"]["names"]), read(GAP))
        self.assertEqual(read(PROVEN), {"said", "runs", "runs_to_come", "progress"})
        self.assertIn(".state_line ", named(PROVEN)["targets"][0]["expr"])
        self.assertEqual(shown(named(PROVEN), "progress")["custom.cellOptions"]["type"], "gauge")
        for title in (BLOCK, GAP, PROVEN):
            self.assertIn("no value yet", named(title)["targets"][0]["expr"])

    def test_the_gap_is_drawn_against_zero_and_none_is_drawn_for_no_range(self):
        drawn = named(GAP)["fieldConfig"]["defaults"]
        self.assertEqual((drawn["custom"]["axisSoftMin"], drawn["custom"]["axisSoftMax"], drawn["custom"]["thresholdsStyle"]["mode"], drawn["thresholds"]["steps"][1]["value"]), (0, 0, "line", 0))
        for name in ("low", "gap", "high"):  # an empty text would turn into 0
            self.assertIn(f"{name}=`{{{{ if and .gap_line .{name} }}}}{{{{ .{name} }}}}{{{{ else }}}}none{{{{ end }}}}`", named(GAP)["targets"][0]["expr"])

    def test_the_list_keeps_every_recent_trial_once_from_its_newest_look(self):
        dear, cheap = {"usd": 12.0}, {"usd": 6.0}
        log = [e | {"key": f"{n}-{e['key']}"} | ({"step": f"step-{n}"} if e.get("step") == "build" else {}) for n in range(7) for e in arms(dear, cheap, count=1)]
        looked = [verdict.logged(one, 0) for one in verdict.trials(log)]
        self.assertEqual((len(looked), {one["recent"] for one in looked}), (7, {1}))
        self.assertLessEqual(read(LIST), looked[0].keys())
        self.assertEqual(read(LIST), {"trial_title", "state", "runs", "trial_name", "recent"})
        self.assertEqual(did(LIST, "sortBy")["sort"], [{"field": "Time", "desc": True}])
        grouped = did(LIST, "groupBy")["fields"]
        self.assertEqual({name for name, one in grouped.items() if one["operation"] == "groupby"}, {"trial_name"})
        self.assertEqual({tuple(one["aggregations"]) for name, one in grouped.items() if name != "trial_name"}, {("firstNotNull",)})
        self.assertEqual([t["id"] for t in named(LIST)["transformations"]][1:4], ["sortBy", "groupBy", "filterByValue"])  # an old look's `recent` goes before the filter
        self.assertNotIn("recent=", named(LIST)["targets"][0]["expr"])
        self.assertEqual((named(LIST)["gridPos"]["y"], named(LIST)["options"]["sortBy"]), (0, []))

    def test_the_column_with_the_link_says_to_pick_a_trial(self):
        self.assertEqual(did(LIST, "organize")["renameByName"]["trial_name"], "Pick a trial")
        self.assertIn("var-trial=${__value.text:percentencode}", shown(named(LIST), "Pick a trial")["links"][0]["url"])
        self.assertIn("Click its name in the last column to pick it.", named(LIST)["description"])

    def test_the_page_says_that_daily_looks_raise_the_risk_of_a_false_winner(self):
        self.assertIn("more likely than 5%", shown(named(PROVEN), "said")["displayName"])

    def test_both_pages_link_to_the_two_old_dashboards(self):
        old = {f"/d/{page(name)['uid']}" for name in ("delivery", "claude-code")}
        for found in (QUESTIONS, TRIALS):
            self.assertLessEqual(old, {link["url"] for link in found["links"]})


if __name__ == "__main__":
    unittest.main()

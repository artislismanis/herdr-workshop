"""`approve` and `send-to` settle each gate, and `answer` settles none: docs/reference/commands.md, Answering a stop."""

import isolation  # noqa: F401
import json
import random
import re
import shlex
import unittest
from dataclasses import asdict

import test_send_to
from workshop import stops
from workshop.engine_base import DATA_WAIT, PLACES, SWEEPS
from workshop.features import asks, gate_pick, question_guard
from workshop.shell import ToolError
from workshop.stopcards import cards
from test_retry_hooks_person import BOARD, TERMINAL

URL = "https://github.com/o/r/pull/9"
PROPOSALS = [{"action": "skip", "why": "Nothing to do."}, {"action": "close", "key": "DE-9", "title": "Old one", "why": "It is done."}]
REPORT = "## Summary\n\nIt is slow.\n\n## Where this goes\n\n- wiki: Eng\n\nVERDICT: READY\n"
AFTER = {"kind": "gate", "stage": "Deploy", "go": "They're done", "change": "Say what went wrong"}
YES = {"proposal": "Fine", "release": "They're done", "after-merge-by-hand": "They're done", "analysis": "Post it", "own": "Start building", "plan": "Start building", "push": "Push it"}
OPEN = ("proposal", "release", "after-merge-by-hand", "own")
WORDS = ("n", "N", " n ", "Split it", "It's \"wrong\"", "no", "Fix `a.py`\nthen $HOME", "Rīga", "yes", "3")
STEMS = ("Fix it", "fix it", "Start building", "Database", "Don't fix it")
PARTS = (": the quick way", ": slow", ". Slow", ". Cost: a week", ", but mixed", " - slowly", " (slowly)", " (Recommended)", " (recommended)", " (starts the build)", " (sends the plan back)", ": tidies the list, drops that work item")
LOOK_ALIKES = (  # the option the plan is built on, then one that sends it back
    ("Fix it. Quick (sends the plan back) (Recommended)", "Fix it. Quick"),
    ("Fix it (sends the plan back) (Recommended)", "Fix it"),
    ("Database: postgres.", "Database: mysql. Cost: one more server."),
    ("Use it. Quick: a day.", "Use it: slow. Cost: a week."),
    ("Use it. Quick.", "Use it, but slowly."),
    ("Start building", "Database"),  # the words of the gate's own yes
)


def made_label(dice):
    """A label with up to three parts after its first words, in any order, and each start of it."""
    starts = [dice.choice(STEMS)]
    for part in dice.sample(PARTS, dice.randint(0, 3)):
        starts.append(starts[-1] + part)
    return starts[-1] + dice.choice(("", ".", "?")), starts


def key(text):
    """How this test reads a label where no option has the exact text: no case, no end mark and no mark of a recommendation."""
    return re.sub(r"[.?! ]+$", "", re.sub(r"\s+\(recommended\)", "", text.lower()))


def fits(rows, said):
    """What the options send whose full label this is, worked out with no code of workshop. Each row has every text that names it whole, then what it sends. Of several yeses, the one with exactly these words counts alone."""
    found = {sends for names, sends in rows if said in names} or {sends for names, sends in rows if key(said) in map(key, names)}
    return {("approve", said)} if ("approve", said) in found and all(command == "approve" for command, _ in found) else found


def old_answer(engine, run, text):
    """A copy of what `workshop answer` did at a gate that names no step."""
    engine.person = True  # as the command line sets it from a terminal
    said = text.strip().lower()
    if run.current["kind"] == "gate" and said == DATA_WAIT.lower():
        return engine.wait_on_data(run)
    command, words = next(((command, words) for label, command, words in engine.choices(run)[0] if label.strip().lower() == said), ("answer", text))
    return engine.approve(run) if command == "approve" else engine.reject(run, words)


class GateCommands(test_send_to.Sends):
    def gate(self, name):
        """A new run at this gate."""
        self.setUp()
        self.engine.publishers["wiki"] = {"name": "wiki", "command": "true"}
        if name == "proposal":
            run = self.at("decide", "wait", "sweep-docs", reason="1 of 2: Fine?", sweeping="docs")
            (self.kept() / "proposals.json").write_text(json.dumps(PROPOSALS), encoding="utf-8")
            (self.kept() / "sweep.md").write_text("Swept.\n", encoding="utf-8")
        elif name == "analysis":
            run = self.at("approve", "wait", "analysis", reason="Post it?")
            (self.kept() / "report.md").write_text(REPORT, encoding="utf-8")
        elif name == "push":
            run = self.at("ci", "wait", "delivery", reason="Push the fix?", pr=URL)
        else:
            run = self.at("approve", "wait", "gated", reason="Accept it?")
            if name == "own":
                run.current.pop("then")
            elif name != "plan":
                run.merged_by, run.deployed, run.pr = "them", "prod", URL
                run.pipeline["steps"] = [*run.pipeline["steps"][:1], AFTER | {"id": name, "report": name}]
                run.step = 1
            self.engine.save(run)
        return run

    def saved(self):
        """The run, its files and its events, with no time or temp folder in them. The `decided` event can word the choice its own way."""
        files = {path.name: path.read_text(encoding="utf-8") for path in self.kept().rglob("*") if path.is_file()}
        events = [{key: value for key, value in e.items() if key != "at"} for e in self.engine.store.history() if e["type"] != "decided"]
        return json.loads(re.sub(r'(?<=ino": )\d+|\d{4}-\d\d-\d\dT[\d:.]+Z?', "0", json.dumps([asdict(self.run_now()), files, events, self.source.reports], default=str).replace(str(self.root), "")))

    def run_now(self):
        return self.engine.store.find("repo/DE-1")

    def sends(self, *argv, code=0, **who):
        got, _, err = self.run_main(argv[0], "repo/DE-1", *argv[1:], **who or TERMINAL)
        self.assertEqual(got, code, err)
        return err

    def refused(self, *argv, **who):
        """What a refusal says, where it changed nothing."""
        before = self.all_of_it()
        err = self.sends(*argv, code=1, **who)
        self.assertEqual(self.all_of_it(), before)
        return err

    def test_the_label_of_a_yes_does_what_a_bare_approve_does(self):
        for name, label in YES.items():
            with self.subTest(name):
                self.gate(name)
                self.sends("approve")
                bare = self.saved()
                for said in (label, label.upper(), f"{label}."):
                    self.gate(name)
                    self.sends("approve", said)
                    self.assertEqual(self.saved(), bare, said)

    def test_a_note_alone_leaves_the_run_as_answer_did(self):
        dice, words = random.Random(1303), list(WORDS)
        words += [" ".join(dice.choices(("fix", "the", "table", "n", "Rīga's", '"no"', "$1", "\n", "--now"), k=dice.randint(2, 6))) for _ in range(12)]
        for name in OPEN:
            for text in words:
                with self.subTest(name=name, text=text):
                    run = self.gate(name)
                    old_answer(self.engine, run, text)
                    was = self.saved()
                    self.gate(name)
                    self.sends("send-to", text)
                    self.assertEqual(self.saved(), was)

    def test_a_note_alone_stops_the_run_at_a_gate_with_no_way_back(self):
        for name in ("own", "release", "after-merge-by-hand"):
            self.gate(name)
            self.sends("send-to", "Split it")
            self.assertEqual((self.run_now().stands, self.run_now().reason.endswith("Split it")), ("stop", True), name)

    def test_a_no_skips_a_proposal_for_good_and_other_words_guide_the_agent(self):
        for text, choice in (("n", "skip"), ("Skip it", "skip"), ("Keep it open", "guide")):
            self.gate("proposal")
            self.sends("approve")
            self.sends("send-to", text)
            self.assertEqual(self.run_now().decided, {"1": "do", "2": choice})
            self.assertEqual(self.engine.store.read(SWEEPS).get("repo/docs", {}).get("declined", []), ["Old one"] * (choice == "skip"))

    def test_a_no_at_an_analysis_and_a_plan_names_the_step(self):
        for name, step in (("analysis", "write-up"), ("plan", "tasks")):
            self.gate(name)
            self.assertIn(f"Choose from: {step}", self.refused("send-to", "Split it"))
            self.sends("send-to", step, "Split it")
            self.assertEqual((self.run_now().stands, self.run_now().current["id"]), ("working", step))

    def test_waiting_on_data_waits_however_often_it_is_sent(self):
        for name in ("release", "after-merge-by-hand"):
            self.gate(name)
            for said in (DATA_WAIT, "waiting on data", DATA_WAIT):
                self.sends("approve", said)
                run = self.run_now()
                self.assertEqual((run.stands, run.on_data, run.current["id"]), ("wait", True, name))
            self.assertEqual({(e["what"]) for e in self.engine.store.history() if e["type"] == "intervened"}, {"answer"})
            self.assertNotIn("merged", self.source.moves)
            self.refused("approve", "Wating on data")
            self.sends("approve")
            self.assertEqual((self.run_now().stands, self.run_now().on_data), ("finished", False))
        for name in ("own", "proposal", "push", "plan"):
            self.gate(name)
            self.refused("approve", DATA_WAIT)

    def test_places_go_with_approve_with_or_without_the_word(self):
        for said, kept in (("places: none", ""), ("none", ""), ("Places: wiki: Ops; wiki: Eng", "wiki: Ops\nwiki: Eng\n"), ("wiki: Ops; wiki: Eng", "wiki: Ops\nwiki: Eng\n"), ("Post it", "wiki: Eng\n")):
            with self.subTest(said):
                self.gate("analysis")
                self.sends("approve", said)
                self.assertEqual((self.kept() / PLACES).read_text(encoding="utf-8"), kept)
        self.gate("analysis")
        self.assertIn("No publisher is set up", self.refused("approve", "places: nowhere"))

    def test_words_that_are_no_yes_approve_nothing(self):
        for name in YES:
            for text in ("Split it", "Wating on data", "yes please", "n"):
                with self.subTest(name=name, text=text):
                    self.gate(name)
                    self.refused("approve", text)
        self.gate("proposal")
        self.assertIn('Run `workshop send-to repo/DE-1 "n"`', self.refused("approve", "Skip it"))

    def test_the_option_a_plan_isnt_built_on_names_the_send_to(self):
        self.gate("plan")
        card = test_send_to.CARD.format("the total", "Built on: 1\n")
        (self.kept() / "tasks.md").write_text(f"## Decision\n\n{card}\nVERDICT: READY\n", encoding="utf-8")
        err = self.refused("approve", "Keep the total, look again.")
        self.assertIn('Run `workshop send-to repo/DE-1 tasks "Keep the total, look again."`', err)
        self.assertIn("isn't built on that answer", self.refused("approve", "Something else"))
        self.assertIn('Run `workshop approve repo/DE-1 "Fix the total now."`', self.refused("send-to", "tasks", "Fix the total now."))
        self.sends("approve", "Fix the total now")
        self.assertIn("A: Fix the total now.", (self.kept() / "answers.md").read_text(encoding="utf-8"))

    def test_the_exact_words_of_a_no_never_say_the_yes_they_look_like(self):
        for no in ("Fix the total now?", "fix the total now.", "Start building."):
            with self.subTest(no):
                self.gate("plan")
                card = test_send_to.CARD.format("the total", "Built on: 1\n").replace("Keep the total, look again.", no)
                (self.kept() / "tasks.md").write_text(f"## Decision\n\n{card}\nVERDICT: READY\n", encoding="utf-8")
                self.assertIn(f'Run `workshop send-to repo/DE-1 tasks "{no}"`', self.refused("approve", no))
                self.assertIn(f'Run `workshop send-to repo/DE-1 tasks "{no}"`', self.refused("answer", no))
                self.sends("send-to", "tasks", no)
                self.assertEqual((self.run_now().stands, self.run_now().current["id"]), ("working", "tasks"))

    def test_words_that_fit_a_yes_and_a_no_are_neither(self):
        for no, said in (("Fix the total now?", "fix the total now"), ("Fix the total now.", "Fix the total now."), ("Start building?", "START BUILDING")):
            with self.subTest(no=no, said=said):
                self.gate("plan")
                card = test_send_to.CARD.format("the total", "Built on: 1\n").replace("Keep the total, look again.", no)
                (self.kept() / "tasks.md").write_text(f"## Decision\n\n{card}\nVERDICT: READY\n", encoding="utf-8")
                self.assertIn(f"`{said}` fits more than one option of repo/DE-1, so nothing was approved.", self.refused("approve", said))
                self.sends("send-to", "tasks", said)
                self.assertIn(said, (self.kept() / "feedback.md").read_text(encoding="utf-8"))

    def test_only_the_full_label_or_the_own_words_of_an_option_pick_it(self):
        """On made-up sets of options that look alike, typed at each way to answer. Words that name no option whole, or two that differ, pick none."""
        dice, seen = random.Random(1303), {"yes": 0, "no": 0, "two": 0, "none": 0}
        run = self.gate("plan")
        for n in range(150):
            made = [[made_label(dice) for _ in range(dice.randint(2, 3))] for _ in range(1 + (dice.random() < 0.25))]
            texts = [LOOK_ALIKES[n]] if n < len(LOOK_ALIKES) else [[text for text, _ in options] for options in made]
            built = [1 if n < len(LOOK_ALIKES) else dice.randint(1, len(options)) for options in texts]
            several = len(texts) > 1
            self.plan(texts, built, [dice.randint(1, len(options)) for options in texts])
            effect = " (starts the build if the other picks fit too)" if several else " (starts the build)"
            rows = [(["Start building"], ("approve", ""))]
            for options, on in zip(texts, built):
                rows += [([text, text + (effect if i == on else " (sends the plan back)")], ("approve" if i == on else "send-to tasks", text)) for i, text in enumerate(options, 1)]
            boxes = question_guard.gate_cards(question_guard.gate_row(self.engine, run))
            shown = [([label], tuple(sends)) for (_, label, _), (_, _, *sends) in zip(question_guard.labelled(boxes[0]), boxes[0].options)]
            whole = {f"{cased}{end}{mark}" for names, _ in rows for name in names for cased in (name, name.upper()) for end in ("", ".") for mark in ("", " (Recommended)")}
            starts = {start for options in made for _, some in options for start in some} | {re.split("[.:,]", text)[0] for options in texts for text in options}
            for said in [*dice.sample(sorted(whole), 8), *dice.sample(sorted(starts), min(6, len(starts)))]:
                found = fits(rows, said)
                [one] = found if len(found) == 1 else [None]
                with self.subTest(texts=texts, built=built, said=said):
                    seen["two" if len(found) > 1 else "none" if one is None else "yes" if one[0] == "approve" else "no"] += 1
                    picks = None if several and one and one[0] == "approve" and one[1] else one  # a yes to one card of two
                    yes = bool(picks) and picks[0] == "approve"
                    self.assertEqual(stops.option(self.engine, run, said), picks)
                    self.assertEqual(stops.meant(self.engine, run, said), picks or ("send-to tasks", said), "the board")
                    self.assertEqual(self.tried(lambda: gate_pick.settled(self.engine, run, stops.agreed(self.engine, run, said))) is not None, yes, "approve")
                    self.assertEqual(self.tried(lambda: stops.change(self.engine, run, "tasks", said)), None if yes else ("tasks", said), "send-to")
                    if not several:
                        self.assertEqual(self.tried(lambda: self.decided(boxes[0], said)), None if len(found) > 1 else one or ("send-to tasks", said), "decide")
                        self.assertEqual(self.tried(lambda: question_guard.picked(boxes[0], said)[1:]), self.boxed(rows + shown, said), "the box")
                    named = fits([([text], text) for text in texts[0]], said)
                    self.assertEqual(self.decided(self.asked(texts[0]), said)[1], [*named][0] if len(named) == 1 else said, "a question of the Principal")
        self.assertGreater(min(seen.values()), 50, seen)

    def test_a_click_on_a_no_never_gives_a_yes(self):
        """On each label of the box, with and without the mark that the Principal can put after it."""
        dice, seen = random.Random(1304), {"sent": 0, "asked again": 0}
        run = self.gate("plan")
        for n in range(300):
            texts = LOOK_ALIKES[n] if n < len(LOOK_ALIKES) else [made_label(dice)[0] for _ in range(dice.randint(2, 3))]
            on = 1 if n < len(LOOK_ALIKES) else dice.randint(1, len(texts))
            self.plan([texts], [on], [dice.randint(1, len(texts))])
            [box] = question_guard.gate_cards(question_guard.gate_row(self.engine, run))
            for (whole, label, _), (number, _, *sends) in zip(question_guard.labelled(box), box.options):
                yes = ("approve", texts[on - 1])
                same = number == len(texts) + 1 and yes[1] == "Start building"  # the gate's own yes, worded as the option the plan is built on
                for click in [name + mark for name in {label: 1, whole: 1} for mark in ("", " (Recommended)", " (recommended)")]:  # the hook takes either name
                    with self.subTest(texts=texts, on=on, click=click):
                        got = self.tried(lambda: question_guard.picked(box, click)[1:])
                        seen["sent" if got else "asked again"] += 1
                        if click in (label, whole):
                            self.assertIn(got, (None, yes if same else tuple(sends)))
                        if got and got[0] == "approve":
                            self.assertEqual((got, number in (on, len(texts) + 1)), (yes if same else tuple(sends), True))
        self.assertGreater(seen["sent"], 10 * seen["asked again"], seen)
        self.assertGreater(seen["asked again"], 0)

    def test_a_number_or_a_yes_counts_at_decide_and_not_in_the_box(self):
        run, texts = self.gate("plan"), ("Use it. Quick.", "Use it: slow.")
        self.plan([texts], [1], [2])
        [box] = question_guard.gate_cards(question_guard.gate_row(self.engine, run))
        for said, sends in (("1", ("approve", texts[0])), ("2", ("send-to tasks", texts[1])), ("yes", ("send-to tasks", texts[1]))):
            self.assertEqual(self.decided(box, said), sends)
            self.assertEqual(self.decided(self.asked(texts), said)[1], sends[1])
            self.assertIsNone(self.tried(lambda: question_guard.picked(box, said)))

    def plan(self, texts, built, picks):
        """The report of the plan, with a card for each set of options."""
        made = [f"Ask: Question {n}?\nWhy now: It waits.\n" + "".join(f"Option {i}: {text}\n" for i, text in enumerate(options, 1)) + f"Built on: {on}\nRecommendation: {pick}, it is best.\n" for n, (options, on, pick) in enumerate(zip(texts, built, picks))]
        (self.kept() / "tasks.md").write_text("## Decision\n\n" + "\n".join(made) + "\nVERDICT: READY\n", encoding="utf-8")

    def asked(self, options):
        """A question of the Principal, which recommends its second option."""
        card = {"ask": "Which?", "why_now": ["It waits."], "options": [*enumerate(options, 1)], "picked": 2, "why": "", "holds_up": "Nothing."}
        return asks.principal_row("lead|1|x", {"card": card, "since": ""})

    def decided(self, one, said):
        """What `decide` sends: the command and words of an option, or the words as typed. An option of the Principal has its text alone."""
        found = asks.option(one, asks.spelled(one, said))
        return ("send-to tasks", said) if found is None else found[2:] if one.cards else ("", found[1])

    def boxed(self, rows, said):
        """What an answer in the box sends, or None where nothing is saved. A yes with the mark of a recommendation must be that yes without it too."""
        found, unmarked = fits(rows, said), re.sub(r" \(recommended\)$", "", said, flags=re.I)
        if len(found) > 1 or any(command == "approve" for command, _ in found) and fits(rows, unmarked) - found:
            return None
        return [*found][0] if found else ("send-to tasks", said)

    def tried(self, act):
        """What it gives, or None where it refuses."""
        try:
            return act()
        except (KeyError, ToolError):
            return None

    def test_a_no_on_one_of_several_cards_is_never_the_yes_it_looks_like(self):
        self.gate("plan")
        first, second = (test_send_to.CARD.format(what, "Built on: 1\n") for what in ("the total", "the date"))
        (self.kept() / "tasks.md").write_text(f"## Decision\n\n{first}{second.replace('Keep the date, look again.', 'Start building.')}\nVERDICT: READY\n", encoding="utf-8")
        self.assertIn('Run `workshop send-to repo/DE-1 tasks "Start building."`', self.refused("approve", "Start building."))
        self.assertIn("isn't built on that answer", self.refused("approve", "Fix the total now."))
        self.sends("approve", "Start building")

    def test_a_yes_sent_as_a_change_names_the_approve(self):
        for name, said, fit in (("own", "start building", ""), ("release", DATA_WAIT, f' "{DATA_WAIT}"'), ("proposal", "Fine", ""), ("release", "They're done", "")):
            self.gate(name)
            self.assertIn(f"Run `workshop approve repo/DE-1{fit}`", self.refused("send-to", said), name)
        for said, fit in (("places: none", ' "places: none"'), ("Post it", "")):
            self.gate("analysis")
            self.assertIn(f"Run `workshop approve repo/DE-1{fit}`", self.refused("send-to", "write-up", said))

    def test_a_yes_with_no_step_or_quotes_names_the_approve_at_every_gate(self):
        for name, label in YES.items():
            says = [(label, ""), (label.upper(), "")]
            says += [(DATA_WAIT, f' "{DATA_WAIT}"')] * (name in ("release", "after-merge-by-hand"))
            says += [("places: none", ' "places: none"'), ("Places: wiki: Ops", ' "Places: wiki: Ops"')] * (name == "analysis")
            for said, fit in says:
                for words in ([said], said.split()):
                    with self.subTest(name=name, words=words):
                        self.gate(name)
                        self.assertIn(f"Run `workshop approve repo/DE-1{fit}`", self.refused("send-to", *words))

    def test_a_label_with_a_space_too_many_is_still_that_label(self):
        self.gate("proposal")
        self.assertIn('Run `workshop send-to repo/DE-1 "n"`', self.refused("approve", "Skip  it"))
        self.sends("send-to", "Skip  it")
        self.assertEqual(self.run_now().decided, {"1": "skip"})
        self.gate("release")
        self.sends("approve", "Waiting  on data")
        self.assertEqual((self.run_now().stands, self.run_now().on_data), ("wait", True))

    def test_no_words_or_the_name_of_a_step_asks_for_the_note(self):
        for name in OPEN:
            run = self.gate(name)
            for said in ("", "  ", run.pipeline["steps"][0]["id"], run.current["id"]):
                self.assertIn('Say what to change: `workshop send-to repo/DE-1 "<note>"`', self.refused("send-to", said), (name, said))

    def test_a_step_where_none_fits_changes_nothing(self):
        for name, step in (("proposal", "sweep"), ("proposal", "Keep"), ("release", "tasks")):
            self.gate(name)
            self.assertIn('Put your note in quotes: `workshop send-to repo/DE-1 "<note>"`', self.refused("send-to", step, "it open"))

    def test_a_refused_answer_gives_the_one_command_for_its_words_and_that_works(self):
        for name in YES:
            for text in (YES[name], *WORDS, *[DATA_WAIT] * (name in ("release", "after-merge-by-hand")), *["places: none"] * (name == "analysis"), *["Skip it"] * (name == "proposal")):
                for who in (TERMINAL, BOARD, {}):
                    with self.subTest(name=name, text=text, who=who):
                        self.gate(name)
                        err = self.refused("answer", text, **who)
                        self.assertIn("which takes no `answer`", err)
                        [line] = re.findall(r"Run `(workshop .+)`\.$", err.strip(), re.S)
                        self.assertNotIn("workshop answer", err)
                        _, command, ref, *words = shlex.split(line)
                        self.assertEqual((command == "approve", ref), (text in (YES[name], DATA_WAIT, "places: none"), "repo/DE-1"))
                        self.sends(command, *words)
        self.gate("own")
        self.assertIn('Use `workshop approve repo/DE-1` or `workshop send-to repo/DE-1 "<note>"`', self.refused("answer", "tasks"))

    def test_no_card_or_text_of_a_gate_names_answer(self):
        for name in YES:
            run = self.gate(name)
            options, _, typed = self.engine.choices(run)
            offered = [typed, *(command for _, command, _ in options)]
            for card in cards(self.engine, run):
                offered += [card.command, *(command for _, command, _ in card.options)]
            self.assertLessEqual({one.partition(" ")[0] for one in offered}, {"approve", "send-to", "drop-it"}, name)
            self.assertNotIn("answer", stops.ways(self.engine, run))
            self.assertNotIn("workshop answer", self.run_main("reject", "repo/DE-1", "No", **TERMINAL)[2])

    def test_the_second_of_two_send_tos_leaves_the_next_proposal(self):
        self.gate("proposal")
        mark = self.engine.stop_mark("repo/DE-1")
        self.sends("send-to", "n")
        before = self.all_of_it()
        with test_send_to.mock.patch.object(self.engine, "stop_mark", side_effect=[mark, self.engine.stop_mark("repo/DE-1")]):
            self.assertIn(stops.MOVED, self.sends("send-to", "n", code=1))
        self.assertEqual((self.all_of_it(), self.run_now().decided), (before, {"1": "skip"}))


for name in [name for name in dir(test_send_to.Sends) if name.startswith("test_")]:
    setattr(GateCommands, name, None)  # its tests run in test_send_to.py


if __name__ == "__main__":
    unittest.main()

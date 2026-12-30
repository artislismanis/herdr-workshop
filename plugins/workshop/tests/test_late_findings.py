"""What a second AI review found and a reply run did about it goes on the PR in one comment: features/late_findings.md."""

import isolation  # noqa: F401
import io
import json
import random
import tempfile
import unittest
from contextlib import redirect_stdout
from functools import partial
from pathlib import Path
from unittest import mock

import test_merge_by_tick
import test_principal_words
import test_reply_merge as landing
from test_reply_pushes import OnRealGit, git
from cli_patch import cli_patch
from fakes import send_as_shown
from workshop import __main__ as cli, launch
from workshop.engine_base import LATE_FINDINGS, PENDING, PR_BODY
from workshop.engine_steps import SECURITY_NOTE
from workshop.features import late_findings
from workshop.finishing import finish_reply
from workshop.followups import private_in
from workshop.review import findings
from workshop.shell import ToolError
from workshop.sources import REVIEW_CLAIM, ReplySource

FIX, OLD = "c0ffee1234567890", "0dd0dd1234567890"
FOUND = "### F1 blocking: the total is wrong\n\nIn `total.py:12`, a zero total divides.\n\n### F2 note: a name could be clearer\n\nOn `names.py:3`."
ONE = "### F1 blocking: the total is wrong\n\nIn `total.py:12`."
FIXED, KEPT = {"id": "F1", "commit": FIX[:8]}, {"id": "F2", "reason": "The name matches the page."}
REFUSED = {"id": "F1", "reason": "The total is right."}
SECRET, HOME = "ghp_" + "a1B2" * 9, "/home/someone/notes.txt"
MADE_UP = "x9Kd83jf" + "Q0plMz72bV"
DENIED = "curl https://example.test/x"
SOUND = "The name matches the page"
KINDS = ("blocking", "note", "needs you", "pre-existing")


def generated(rand):
    """A review's findings, the answers to them, and each finding with its answer. Good answers come up often, so that some runs settle."""
    given, answers = [], []
    for n in range(1, rand.randint(1, 3) + 1):
        ident, kind = f"F{n}", rand.choice([*KINDS, "note", "note"])
        summary = rand.choice(["the total is wrong"] * 6 + ["Security: anyone can log in", f"it reads {HOME}"])
        answer = {"id": ident}
        if rand.random() < 0.7:
            answer["reason"] = rand.choice([f"{SOUND}."] * 8 + ["", "  ", ".", None, 7, [SOUND], HOME, SECRET, DENIED, DENIED.replace(" ", "\n"), f"x{SECRET}", f"{SOUND}. " * 12])
        if rand.random() < 0.4:
            answer["commit"] = rand.choice([FIX, FIX[:8]] * 3 + [OLD, "", None, "deadbeef", "the fix", 7, 0])
        said = rand.random() < 0.9
        answers += [answer] if said else []
        given.append((ident, kind, summary, answer if said else {}))
    return "\n\n".join(f"### {ident} {kind}: {summary}\n\nOn `a.py:3`." for ident, kind, summary, _ in given), answers, given


def old_comment(engine, run):
    """The comment as the code before 1747 built it."""

    def line_of(finding, answer, commit, clean):
        reason = answer["reason"] if isinstance(answer.get("reason"), str) else ""
        summary, why = (" ".join(clean(text).split()).rstrip(".") for text in (finding["summary"], reason))
        end = f"Fixed in {commit[:7]}." if commit else "It has no fix."
        if SECURITY_NOTE.match(finding["summary"]):
            return f"- A security fault. {end}"
        name = f"- {finding['id']} ({finding['kind']})"
        if private := private_in([finding["summary"], reason, f"{summary} {why}"]):
            return f"{name}: left out, as its text looks to hold {private}. {end}"
        if not commit:
            end = f"No fix: {why[:late_findings.MOST]}." if why else "No fix: the commit given isn't one this run pushed." if answer.get("commit") else "No answer was recorded for it."
        return f"{name}: {summary[:late_findings.MOST]}. {end}"

    found = findings(f"## Findings\n\n{run.review_findings}")
    said = late_findings.answers(engine.store.files(run) / LATE_FINDINGS)
    lines = [line_of(f, said.get(f["id"], {}), late_findings.fixed_in(said.get(f["id"], {}).get("commit"), run.pushed_commits), lambda text: engine._scrub(run, text)) for f in found or []]
    head = "A second AI review read this PR after it opened. This is what became of each finding."
    return "\n".join([engine.mark + head, "", *(lines or ["- Workshop couldn't read the findings."]), *late_findings.by_hand_and_tests(engine.store.events(run))])


class Gh:
    """GitHub as `gh` gives it: the comments of one PR. `fails` holds what each next post does, `lands` first or not."""

    def __init__(self):
        self.comments, self.fails = [], []

    def run(self, *args, **how):
        if args[:3] == ("gh", "api", "user"):
            return "me\n"
        assert args[:3] == ("gh", "pr", "comment"), args
        fail = self.fails.pop(0) if self.fails else ""
        if fail != "refused":
            self.comments.append(args[-1])
        if fail:
            raise ToolError("no answer")
        return ""

    def run_json(self, *args, **how):
        return {"comments": [{"author": {"login": "me"}, "body": body} for body in self.comments]}


class Late(landing.Replied):
    def setUp(self):
        super().setUp()
        self.gh = Gh()
        for name in ("run", "run_json"):
            patch = mock.patch(f"workshop.sources.{name}", getattr(self.gh, name))
            patch.start()
            self.addCleanup(patch.stop)
        self.engine.source_for = lambda run: self.engine.outlet(run, ReplySource(self.root)) if run.replying else self.source
        push = self.tools.push
        self.tools.push = lambda *args: (push(*args), setattr(self.tools, "behind", 0))

    def ends(self, answers=(FIXED,), found=ONE, events=(), replies="[]", draft=True, head=FIX, passes=lambda run: run, **fields):
        """A reply run, from its last step to its end. Its fix goes out early on a draft. `passes` can stop it at earlier steps first."""
        run = self.other("reply-9", state="working", replying=True, wants_review=False, review_findings=found, began_level=True, step=len(self.run_.pipeline["steps"]), begun=self.now, pushed_commits=[], cell="", **fields)
        self.engine.store.event(run, "claimed", override=False, restart=False)
        for kind, said in events:
            self.engine.store.event(run, kind, **said)
        run = passes(run)
        folder = self.engine.store.files(run)
        (folder / "replies.json").write_text(replies)
        if answers is not None:
            (folder / LATE_FINDINGS).write_text(answers if isinstance(answers, str) else json.dumps(list(answers)))
        self.at_head(head)
        self.tools.behind, self.tools.pr["isDraft"] = 1, draft
        run = self.engine.advance(run)
        self.assertEqual(run.stands, "finished", run.reason)
        return run

    def now_(self):
        return self.engine.store.load("repo", "reply-9")

    def look(self, **how):
        landing.review_tick(self, **how)
        return self.gh.comments

    def said(self, *args, **how):
        """The one comment of a fresh run, less its mark."""
        self.doCleanups()
        self.setUp()
        self.ends(*args, **how)
        (text,) = self.look()
        return text


class Comment(Late):
    def test_it_names_each_finding_with_its_commit_or_reason_and_ends_with_the_tests(self):
        passed = ("step", {"step": "qa", "state": "done", "verdict": "PASS"})
        text = self.said((FIXED, KEPT), FOUND, [passed])
        self.assertTrue(text.startswith("[ai] "))
        body = text.partition("\n\n<!-- workshop:")[0].split("\n")
        self.assertEqual(body[2:], [f"- F1 (blocking): the total is wrong. Fixed in {FIX[:7]}.", "- F2 (note): a name could be clearer. No fix: The name matches the page.", "", "The last test run passed."])

    def test_the_last_line_says_where_no_tests_ran_or_someone_passed_them(self):
        qa = lambda verdict: ("step", {"step": "qa", "state": "done", "verdict": verdict})  # noqa: E731
        by = lambda who: ("overridden", {"step": "qa", "note": "a private word", "by": who})  # noqa: E731
        for events, last in (([], "No tests ran."), ([qa("SKIPPED")], "No tests ran."), ([qa("FAILED"), by("person")], "The last test run failed, and the person passed it by hand."), ([qa("PASS"), by("principal")], "No test run passed, as the Principal passed `qa` by hand."), ([qa("FAILED"), by("person"), qa("PASS")], "The last test run passed.")):
            with self.subTest(last):
                self.assertIn(f"\n\n{last}\n\n<!--", self.said(events=events))

    def test_it_names_who_passed_each_step_of_this_round_alone(self):
        passed = lambda step, who: ("overridden", {"step": step, "note": "a private word", "by": who})  # noqa: E731
        text = self.said(events=[passed("build", "person"), ("claimed", {"override": False, "restart": True}), passed("qa", "person"), passed("ai-review", "principal")])
        self.assertIn("- The person passed `qa` by hand.\n- The Principal passed `ai-review` by hand.", text)
        for gone in ("`build`", "private word"):
            self.assertNotIn(gone, text)

    def test_a_security_fault_is_one_line_with_none_of_its_words(self):
        for answer, end in (({"id": "F1", "commit": FIX}, f"Fixed in {FIX[:7]}."), ({"id": "F1", "reason": "Tokens rotate"}, "It has no fix.")):
            for start in ("Security: ", "Unconfirmed: Security: "):
                with self.subTest(end, start=start):
                    text = self.said([answer], f"### F1 (login.py:4) blocking: {start}anyone can log in\n\nIn `login.py:4`.")
                    self.assertIn(f"- A security fault. {end}", text)
                    for word in ("log in", "login", "rotate"):
                        self.assertNotIn(word, text)

    def test_a_finding_with_a_secret_or_a_home_path_is_named_as_left_out(self):
        for bad in (SECRET, HOME):
            for found, reason in ((f"### F1 blocking: it logs {bad}", "Fine."), (ONE, f"It is in {bad}")):
                with self.subTest(bad, reason=reason):
                    text = self.said([{"id": "F1", "reason": reason}], found)
                    self.assertIn("- F1 (blocking): left out, as its text looks to hold", text)
                    self.assertNotIn(bad, text)

    def test_a_missing_broken_or_short_answer_file_is_said_and_the_run_waits(self):
        for answers in (None, "[", "{}", "[" * 100_000, "[1, null]", [KEPT]):
            with self.subTest(str(answers)[:9]):
                self.assertIn("the total is wrong. No answer was recorded for it.", self.said(answers))
                self.assertTrue(self.now_().with_you)

    def test_only_a_commit_this_run_pushed_is_a_fix(self):
        for claim in (OLD, "deadbeef", "c0f", "", 7, HOME, SECRET, "the fix"):
            with self.subTest(claim):
                text = self.said([{"id": "F1", "commit": claim}])
                self.assertNotIn("Fixed in", text)
                self.assertNotIn(str(claim or "Fixed"), text.partition("<!--")[0])
                self.assertEqual((self.now_().with_you, self.tick()), (True, []))


class PassedByCommand(test_principal_words.Sent, Late):
    """Each pass goes through the command line, so workshop works out who sent it."""

    def by(self, *sent):
        """What a run does that stops at each of these steps, where `workshop override` then passes it."""

        def passes(run):
            ids = [step["id"] for step in run.pipeline["steps"]]
            for step, by in sent:
                run.step, run.stands = ids.index(step), "working"
                self.engine._stop_run(run, "It broke.", "broken")
                self.engine.save(run)
                if by == "comment":
                    self.engine._act(run, "override", "a private word")
                elif by == "decide":  # the Principal sends the answer the person gave
                    with mock.patch.object(cli, "dispatch", partial(cli.dispatch, decided=True)):
                        self.send("override", "repo/reply-9", "a private word")
                else:
                    self.send("override", "repo/reply-9", "a private word", by=by)
                run = self.now_()
            run.step, run.stands = len(ids), "working"
            self.engine.save(run)
            return run

        return passes

    def test_the_comment_credits_the_one_who_ran_the_command(self):
        for by, who in (("principal", "Principal"), ("unread", "Principal"), ("other", "Principal"), ("terminal", "person"), ("board", "person"), ("comment", "person"), ("decide", "person")):
            other, them = ("terminal", "person") if who == "Principal" else ("principal", "Principal")
            with self.subTest(by=by):
                text = self.said(passes=self.by(("qa", by), ("ai-review", other)))
                self.assertIn(f"- The {who} passed `qa` by hand.\n- The {them} passed `ai-review` by hand.\n\nNo test run passed, as the {who} passed `qa` by hand.", text)
                self.assertNotIn("private word", text)

    def test_each_step_a_send_to_goes_past_is_credited_too(self):
        def passes(run):
            run.step, run.stands = [step["id"] for step in run.pipeline["steps"]].index("qa"), "working"
            self.engine._stop_run(run, "It broke.", "broken")
            self.engine.accept(run, to=len(run.pipeline["steps"]) - 1, past=[step for step in run.pipeline["steps"] if step["id"] == "ai-review"])
            run.step, run.phase, run.stands = len(run.pipeline["steps"]), "", "working"
            return run

        for person, who in ((False, "Principal"), (True, "person")):
            with self.subTest(who):
                text = self.said(passes=lambda run: (setattr(self.engine, "person", person), passes(run))[1])  # noqa: B023
                self.assertIn(f"- The {who} passed `qa` by hand.\n- The {who} passed `ai-review` by hand.", text)


class Hold(Late):
    def passes(self):
        """The review of the head the reply pushed."""
        self.look()
        self.report(landing.CLEAN)

    def test_the_tick_merges_once_the_comment_is_up_and_the_new_head_has_its_review(self):
        self.assertTrue(self.ends().with_you)
        self.assertEqual((len(self.look()), self.now_().findings_told, self.now_().with_you), (1, "settled", False))
        self.assertEqual((self.tick(), self.saved()), ([], ("wait", landing.RUNNING)))
        self.report(landing.CLEAN)
        self.assertEqual(self.tick(), [(test_merge_by_tick.URL, FIX)])

    def test_at_medium_risk_it_needs_a_pass_on_that_commit(self):
        self.labels = ["size-m", "risk-medium"]
        self.ends()
        self.look()
        self.assertEqual((self.now_().findings_told, self.tick()), ("settled", []))
        self.verdict("PASS", FIX)
        self.assertEqual(self.tick(), [(test_merge_by_tick.URL, FIX)])

    def test_it_waits_where_the_settings_leave_the_merge_out_and_goes_on_once_they_do_not(self):
        for labels, how in ((["size-l", "risk-high"], {}), (["size-s", "risk-low"], {"act": ("merge-finished",)})):
            with self.subTest(labels):
                self.doCleanups()
                self.setUp()
                self.labels = labels
                self.ends()
                self.assertEqual((len(self.look(**how)), self.now_().with_you, self.tick(**how)), (1, True, []))
                self.labels = ["size-s", "risk-low"]
                self.assertEqual((len(self.look()), self.now_().with_you), (1, False))

    def test_it_waits_for_you_with_a_finding_not_fixed_or_words_drafted(self):
        for why, how in (("no fix", {"answers": (REFUSED, KEPT), "found": FOUND}), ("a reply",{"replies": '[{"comment": 12, "reply": "Fixed"}]'}), ("a description with no copy of the first one", {})):
            with self.subTest(why):
                self.doCleanups()
                self.setUp()
                if why.startswith("a description"):
                    self.engine.store.files(self.other("reply-9")).joinpath(PR_BODY).write_text("New words")
                self.ends(**how)
                self.assertEqual((len(self.look()), self.now_().with_you, self.tick()), (1, True, []))

    def test_each_finding_fixed_or_declined_with_a_reason_lets_the_run_settle_and_the_tick_merge(self):
        for name, answers, found in (("each fixed", (FIXED,), ONE), ("a declined note", (FIXED, KEPT), FOUND)):
            with self.subTest(name):
                self.doCleanups()
                self.setUp()
                self.ends(answers, found)
                self.assertEqual((len(self.look()), self.now_().findings_told, self.now_().findings_open, self.now_().with_you), (1, "settled", "", False))
                self.assertEqual(self.tick(), [])
                self.report(landing.CLEAN)
                self.assertEqual(self.tick(), [(test_merge_by_tick.URL, FIX)])

    def holds(self, held, *args, **how):
        """The comment goes up, and the finding `held` still keeps the run and the merge."""
        self.doCleanups()
        self.setUp()
        self.tools.denied_text = {"call": DENIED}
        self.ends(*args, worktree=str(self.root), **how)
        self.assertEqual((len(self.look()), self.now_().findings_told, self.now_().with_you, self.tick()), (1, "up", True, []))
        self.assertTrue(self.now_().findings_open.startswith(f"### {held} "), self.now_().findings_open)

    def test_a_finding_of_any_other_kind_holds_without_a_fix_even_with_a_reason(self):
        for kind in ("blocking", "needs you", "pre-existing"):
            with self.subTest(kind):
                self.holds("F1", [REFUSED], f"### F1 {kind}: the total is wrong")

    def test_a_note_with_no_answer_or_no_reason_to_show_holds(self):
        for reason in (None, "", "  \n ", ".", " . ", 7, ["The name is fine."], {"why": "fine"}):
            with self.subTest(reason=reason):
                self.holds("F2", (FIXED, {"id": "F2", "reason": reason}), FOUND)
        self.holds("F2", (FIXED,), FOUND)

    def test_a_note_that_claims_a_commit_this_run_did_not_push_holds_beside_its_reason(self):
        for claim in (OLD, "deadbeef", "the fix", " ", 7, 0, False, []):
            with self.subTest(claim=claim):
                self.holds("F2", (FIXED, KEPT | {"commit": claim}), FOUND)

    def test_a_note_holds_where_the_comment_leaves_its_reason_out(self):
        for why, summary, reason in (
            ("security", "Security: anyone can log in", "Tokens rotate."),
            ("a secret in the summary", f"it logs {SECRET}", "Fine."),
            ("a home path in the reason", "a name could be clearer", f"It is in {HOME}"),
            ("a denied command in the reason", "a name could be clearer", f"I ran {DENIED} and it passed."),
            ("a denied command over two lines", "a name could be clearer", f"I ran {DENIED} here.".replace("curl ", "curl\n")),
            ("a token inside a word", "a name could be clearer", f"It is x{SECRET} there."),
            ("one character too many", "a name could be clearer", "a" * (late_findings.MOST + 1)),
        ):
            with self.subTest(why):
                self.holds("F2", (FIXED, {"id": "F2", "reason": reason}), f"{ONE}\n\n### F2 note: {summary}")

    def test_a_note_lets_go_where_the_comment_gives_all_of_a_reason_as_written_but_for_its_spaces(self):
        for reason in ("a" * late_findings.MOST, "a" * late_findings.MOST + ".", " The name\n matches  the page. "):
            with self.subTest(reason=reason):
                text = self.said((FIXED, {"id": "F2", "reason": reason}), FOUND)
                self.assertIn(f"No fix: {' '.join(reason.split()).rstrip('.')}.\n", text)
                self.assertEqual(self.now_().findings_told, "settled")

    def test_findings_that_workshop_cannot_read_hold(self):
        for found in ("### The total is wrong", "F1 note - the total is wrong"):
            with self.subTest(found):
                self.doCleanups()
                self.setUp()
                self.ends([REFUSED], found)
                (text,) = self.look()
                self.assertIn("Workshop couldn't read the findings.", text)
                self.assertEqual((self.now_().findings_told, self.now_().findings_open, self.now_().with_you, self.tick()), ("up", found, True, []))

    def test_a_run_settles_only_with_each_finding_fixed_or_declined_with_its_reason_in_the_comment(self):
        """A rule that always holds: the code that builds the comment and settles the run."""
        rand, outcomes = random.Random(1747), set()
        self.ends()
        self.tools.denied_text = {"call": DENIED}
        for case in range(300):
            found, answers, given = generated(rand)
            run = self.now_()
            run.review_findings, run.findings_told, run.findings_open, run.worktree = found, "owed", "", str(self.root)
            self.engine.save(run)
            (self.engine.store.files(run) / LATE_FINDINGS).write_text(json.dumps(answers))
            self.gh.comments.clear()
            late_findings.look(self.engine, self.cfg(), run)
            (text,) = self.gh.comments
            told = self.now_().findings_told
            outcomes.add(told)
            if told != "settled":
                continue
            for ident, kind, _, answer in given:
                claim = answer.get("commit")
                fixed = claim in (FIX, FIX[:8])
                declined = kind == "note" and claim in (None, "") and f"- {ident} (note): the total is wrong. No fix: {SOUND}." in text.split("\n")
                self.assertTrue(fixed or declined, (case, found, answers, text))
        self.assertEqual(outcomes, {"up", "settled"})

    def test_the_comment_reads_as_it_did_for_the_same_findings_and_answers(self):
        """Old and new code agree: the text of the comment."""
        rand = random.Random(1747)
        self.ends()
        self.tools.denied_text = {"call": DENIED}
        run = self.now_()
        run.worktree = str(self.root)
        for case in range(300):
            run.review_findings, answers, _ = generated(rand)
            if rand.random() < 0.1:
                run.review_findings = rand.choice(["### The total is wrong", "Nothing in the usual form"])
            (self.engine.store.files(run) / LATE_FINDINGS).write_text(json.dumps(answers))
            self.assertEqual(late_findings.comment(self.engine, run)[0], old_comment(self.engine, run), (case, run.review_findings, answers))

    def test_a_fix_that_waits_for_your_go_gets_its_comment_after_it(self):
        self.ends(draft=False)
        self.assertEqual((self.look(), self.now_().with_you), ([], True))
        send_as_shown(self.engine, self.now_())
        self.assertEqual((self.now_().owes_comment, self.now_().owes_replies), (True, True))
        self.tools.pr["isDraft"] = True
        self.assertEqual((self.tick(), self.saved()), ([], ("held", "reply-9 isn't finished with it")))
        (text,) = self.look()
        self.assertIn(f"Fixed in {FIX[:7]}.", text)
        self.assertFalse(self.now_().owes_replies)

    def test_an_edit_after_the_comment_holds_the_merge(self):
        run = self.ends(worktree=str(self.root))
        self.passes()
        self.tools.changed = [" M a.py"]
        self.assertEqual((self.tick(), self.saved()[0]), ([], "held"), run.key)

    def test_a_run_from_before_this_waits_and_posts_nothing(self):
        self.reply(review_findings=ONE)
        self.assertEqual((self.look(), self.now_().with_you, self.tick()), ([], True, []))


class Retries(Late):
    def later(self):
        self.now += 3 * 3600
        return self.look() if not self.engine.retry_writes() else None

    def test_a_post_that_went_up_with_no_answer_is_not_sent_again(self):
        self.gh.fails = ["went up"]
        self.ends()
        self.assertEqual((len(self.look()), self.now_().owes_comment), (1, True))
        self.assertEqual((len(self.later()), self.now_().findings_told), (1, "settled"))

    def test_ten_refusals_leave_it_with_you_and_your_go_tries_again(self):
        self.gh.fails = ["refused"] * 10
        self.ends()
        self.look()
        for _ in range(9):
            self.assertEqual((self.now_().findings_told, self.tick()), ("owed", []))
            self.later()
        self.assertEqual((self.now_().findings_told, self.now_().with_you, self.later()), ("gave up", True, []))
        told = [body for title, body in zip(self.tools.notes, self.tools.bodies) if "couldn't comment on the PR" in title]
        self.assertEqual((len(told), test_merge_by_tick.URL in told[0]), (1, True))
        send_as_shown(self.engine, self.now_())
        self.assertEqual((len(self.later()), self.now_().owes_comment), (1, False))

    def test_a_kill_after_the_post_leaves_one_comment_and_the_next_tick_ends_the_hold(self):
        self.ends((FIXED, KEPT), FOUND)
        with mock.patch.object(self.engine, "_told", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.look()
        self.assertEqual((len(self.gh.comments), self.now_().owes_comment), (1, True))
        self.assertEqual((len(self.later()), self.now_().findings_told), (1, "settled"))

    def test_any_mix_of_faults_and_ticks_leaves_one_comment(self):
        """Same result when run twice: the code that posts the comment."""
        rand = random.Random(1413)
        for case in range(30):
            faults = [rand.choice(["", "went up", "refused", "kill"]) for _ in range(rand.randint(1, 7))]
            with self.subTest(case=case, faults=faults):
                self.doCleanups()
                self.setUp()
                self.ends()
                for fault in faults:
                    self.gh.fails = [fault] if fault in ("went up", "refused") else []
                    spoil = rand.choice(["_told", "_settled"])
                    with mock.patch.object(self.engine, spoil, side_effect=KeyboardInterrupt) if fault == "kill" else mock.MagicMock():
                        try:
                            self.later()
                        except KeyboardInterrupt:
                            pass
                    self.assertTrue(self.gh.comments or self.now_().owes_comment)  # the hold never ends ahead of the comment
                self.gh.fails = []
                self.later()
                self.assertEqual((len(self.gh.comments), self.now_().findings_told, self.engine.store.read(PENDING)["writes"]), (1, "settled", []))


class Rounds(Late):
    def test_a_second_round_gets_a_comment_of_its_own(self):
        self.ends()
        first = list(self.look())
        self.now += 60
        self.ends([{"id": "F1", "commit": OLD}], "### F1 blocking: the date is off", head=OLD)
        self.assertEqual((self.look()[:1], len(self.gh.comments)), (first, 2))
        self.assertIn(f"the date is off. Fixed in {OLD[:7]}.", self.gh.comments[1])

    def test_the_next_run_gets_what_is_still_open_and_not_the_comment(self):
        for answers, brings in (([REFUSED, KEPT], ["F1 blocking"]), ([FIXED], ["F2 note"]), ([FIXED, KEPT], []), ([FIXED, {"id": "F2", "commit": FIX}], [])):
            with self.subTest(brings):
                self.doCleanups()
                self.setUp()
                self.ends(answers, FOUND)
                (ours,) = self.look()
                with mock.patch("workshop.launch.repo_of", return_value=("repo", "9")), mock.patch("workshop.launch.tag_cell", return_value=""), mock.patch.object(ReplySource, "details", return_value={"baseRefName": "main"}), mock.patch.object(self.engine, "start") as start:
                    launch.begin_reply(self.engine, self.cfg(), test_merge_by_tick.URL)
                found = start.call_args.kwargs["review_findings"]
                self.assertEqual([f"{f['id']} {f['kind']}" for f in findings(f"## Findings\n\n{found}") or []], brings)
                node = lambda who, body: {"databaseId": 1, "body": body, "author": {"login": who, "__typename": "User"}}  # noqa: E731
                talk = {"viewer": "me", "reviews": {"nodes": []}, "reviewThreads": {"nodes": []}, "comments": {"nodes": [node("me", ours), node("me", "Mine"), node("them", ours)]}}
                with mock.patch.object(ReplySource, "trusted", return_value=True):
                    said, rest = ReplySource(self.root).said("reply-9", talk)
                self.assertEqual(([c["body"] for c in said["comments"]], rest["comments"]), (["Mine", ours], []))


class NoSecret(unittest.TestCase):
    def test_no_line_of_the_comment_holds_a_secret_or_a_home_path(self):
        """A rule that always holds: the code that builds the comment."""
        rand = random.Random(1413)
        bad = [SECRET, HOME, str(Path.home() / "x"), "~/notes", "a@b.example", f"password = '{MADE_UP}'", "password:", MADE_UP, "/Users/me/x"]
        plain = ["the total", "is wrong", "`a.py:3`", "Security:", "\n", ".", FIX, "F2 note:"]
        words = lambda: " ".join(rand.choice(bad if rand.random() < 0.3 else plain) for _ in range(rand.randint(1, 6)))  # noqa: E731
        path = Path(tempfile.mkdtemp()) / LATE_FINDINGS
        for case in range(2000):
            path.write_text(json.dumps([{"id": rand.choice(["F1", words()]), "reason": rand.choice([words(), None, [words()]]), "commit": rand.choice([FIX, words(), None])}]))
            answer = late_findings.answers(path).get("F1", {})
            line, _ = late_findings.line_of({"id": "F1", "kind": "note", "summary": words().replace("\n", " ")}, answer, late_findings.fixed_in(answer.get("commit"), [FIX]))
            self.assertEqual((private_in([line]), line.count("\n")), ("", 0), (case, line))


BEGUN, NEW = "**What:** the old words\n\nMore of them.", "**What:** the new words"
ASKED = '[{"comment": 12, "reply": "Fixed"}]'


class Drafted(Late):
    """A reply run that drafted a PR description. `posted` holds what each write replaced and put there, `faults` what each next write does."""

    def setUp(self):
        super().setUp()
        self.posted, self.faults = [], []
        write = self.tools.edit_pr_body

        def edit(work, pr, body):
            fault = self.faults.pop(0) if self.faults else ""
            if fault not in ("refused", "killed before"):
                self.posted.append((self.tools.body, body))
                write(work, pr, body)
            if fault:
                raise KeyboardInterrupt if fault.startswith("killed") else ToolError("no answer")

        self.tools.edit_pr_body = edit

    def fresh(self):
        self.doCleanups()
        self.setUp()

    def drafts(self, text=NEW, begun=BEGUN, **how):
        self.tools.body = begun
        self.file().write_text(text)
        how.setdefault("found", "")
        how.setdefault("answers", None)
        return self.ends(passes=lambda run: setattr(run, "body_begun", begun) or run, **how)

    def file(self):
        run = self.now_() if self.engine.store.exists("repo", "reply-9") else self.other("reply-9")
        return self.engine.store.files(run) / PR_BODY

    def left_alone(self):
        """A tick posts nothing, starts no review and leaves the run with the person."""
        self.look()
        self.assertEqual((self.posted, self.started(), self.now_().with_you), ([], 0, True))

    def waits(self):
        return [e["reason"] for e in self.kinds("review_waits")]


class Draft(Drafted):
    def test_the_tick_posts_it_and_then_starts_the_review(self):
        self.drafts()
        self.look()
        order = [e["type"] for e in self.engine.store.history() if e["type"] in ("pr_body_updated", "second_ai_review")]
        self.assertEqual((self.posted, order, self.now_().with_you, self.now_().replied), ([(BEGUN, NEW)], ["pr_body_updated", "second_ai_review"], False, False))
        self.assertEqual([e["sent_by"] for e in self.kinds("pr_body_updated")], ["tick"])

    def test_a_reply_with_a_fix_a_declined_note_and_a_draft_goes_from_its_push_to_the_merge_with_no_go(self):
        seen, write = [], self.tools.edit_pr_body
        self.tools.edit_pr_body = lambda *args: (seen.append((len(self.gh.comments), self.started())), write(*args))
        self.drafts(found=FOUND, answers=(FIXED, KEPT))
        (text,) = self.look()
        self.assertIn(f"- F1 (blocking): the total is wrong. Fixed in {FIX[:7]}.\n- F2 (note): a name could be clearer. No fix: {SOUND}.", text)
        self.assertEqual((seen, self.started(), self.tick()), ([(1, 0)], 1, []))
        self.report(landing.CLEAN)
        self.assertEqual((self.tick(), len(self.gh.comments), self.started(), self.kinds("replied")), ([(test_merge_by_tick.URL, FIX)], 1, 1, []))

    def test_a_description_that_a_person_changed_stays_and_your_go_still_sends_the_draft(self):
        self.drafts()
        self.tools.body = "Their words"
        self.left_alone()
        self.assertIn("someone changed the description", self.waits()[0])
        send_as_shown(self.engine, self.now_())
        self.assertEqual((self.posted, [e["sent_by"] for e in self.kinds("pr_body_updated")]), ([("Their words", NEW)], ["go"]))

    def test_a_y_sends_nothing_once_the_tick_has_posted_the_draft(self):
        self.drafts()
        run, out = self.now_(), io.StringIO()

        def pick():
            self.look()
            return "y"

        with redirect_stdout(out), cli_patch("pick", pick):
            code = finish_reply(self.engine, run, run.worktree, self.engine.store.root)
        self.assertEqual((code, self.posted, self.kinds("replied")), (1, [(BEGUN, NEW)], []))
        self.assertIn("Open it again", out.getvalue())

    def test_a_draft_that_looks_to_hold_private_text_waits_for_your_go_and_the_log_names_the_kind_alone(self):
        home, email = "a path under the home folder", "an email address"
        for held, kind in ((HOME, home), ("~/x of /home/ann/x", home), ("~ann/x", home), ("a@b.example", email), ("a@10.0.0.1", email), ("a@1.2.example", email)):
            with self.subTest(held):
                self.fresh()
                self.drafts(text=f"{NEW}\n\nSee {held}")
                self.left_alone()
                (why,) = self.waits()
                self.assertEqual((kind in why, held in why), (True, False))
                send_as_shown(self.engine, self.now_())
                self.assertEqual(self.posted, [(BEGUN, f"{NEW}\n\nSee {held}")])

    def test_line_endings_and_blank_space_at_the_end_are_no_change(self):
        self.drafts()
        self.tools.body = BEGUN.replace("\n", "\r\n") + "  \r\n\r\n"
        self.look()
        self.assertEqual((len(self.posted), self.started()), (1, 1))

    def test_the_protected_files_workshop_added_are_no_change_and_go_out_again(self):
        path = ".claude/skills/a.md"
        self.tools.diff = [(path, 1, 0)]
        self.engine.store.note("repo", "reply-9", "protected_edit_applied", step="build", files=[path], digest="d", reasons=["a rule"], pr=test_merge_by_tick.URL)
        self.drafts()
        listed = self.tools.body
        self.assertIn("## Protected files", listed)
        self.posted.clear()
        self.look()
        ((before, after),) = self.posted
        self.assertEqual((before, after.startswith(NEW), "## Protected files" in after, self.started()), (listed, True, True, 1))

    def test_a_reply_a_finding_with_no_fix_or_a_fix_not_pushed_posts_nothing(self):
        def left(**fields):
            run = self.now_()
            for name, value in fields.items():
                setattr(run, name, value)
            self.engine.save(run)

        for why, how, after in (
            ("a reply waits", {"replies": ASKED}, lambda: None),
            ("a finding has no fix", {"answers": (REFUSED, KEPT), "found": FOUND}, lambda: None),
            ("isn't pushed", {}, lambda: left(worktree=str(self.root)) or setattr(self.tools, "changed", [" M a.py"])),
            ("isn't pushed", {}, lambda: left(push_waits="The PR isn't a draft.")),
            ("isn't pushed", {}, lambda: left(left_unpushed=1)),
            ("it pushed no fix", {}, lambda: left(pushed_commits=[OLD]) or self.engine.store.note("repo", "reply-9", "pushed", commit=FIX)),
        ):
            with self.subTest(why):
                self.fresh()
                self.drafts(**how)
                after()
                self.posted.clear()
                self.left_alone()
                self.assertIn(why, self.waits()[0])

    def test_it_waits_for_you_above_low_risk_even_where_the_cell_is_listed(self):
        for size, risk in (("m", "medium"), ("l", "high")):
            with self.subTest(risk):
                self.fresh()
                cfg = self.cfg()
                cfg["repos"]["repo"]["without_me"] = {"merge": [f"{size.upper()}-{risk}"], "admin": []}
                self.labels = [f"size-{size}", f"risk-{risk}"]
                self.drafts()
                with mock.patch.object(self, "cfg", return_value=cfg):
                    self.left_alone()

    def test_it_waits_where_the_tick_could_not_merge_after_a_review(self):
        steps = BEGUN + "\n\n## Release steps\n\n- Before the merge: refresh the data"
        for why, begun, spoil in (
            ("the cell is not listed", BEGUN, lambda: setattr(self, "labels", ["size-l", "risk-low"])),
            ("out of draft", BEGUN, lambda: self.tools.pr.update(isDraft=False)),
            ("on hold", BEGUN, lambda: self.change(hold_reason="aside")),
            ("release steps", steps, lambda: None),
        ):
            with self.subTest(why):
                self.fresh()
                self.drafts(begun=begun)
                spoil()
                self.left_alone()
                self.assertEqual(self.waits(), [])

    def test_on_a_pr_held_for_a_key_file_it_waits_for_your_go_and_the_review_follows(self):
        steps = BEGUN + "\n\n## Release steps\n\n- Refresh the data"
        for why, files, begun in (("`CLAUDE.md`", ["CLAUDE.md"], BEGUN), ("can't be read in full", None, BEGUN), ("`CLAUDE.md`", ["CLAUDE.md"], steps)):
            with self.subTest(why, begun=begun):
                self.fresh()
                self.files = files
                self.drafts(begun=begun)
                self.left_alone()
                self.assertIn(why, self.waits()[0])
                send_as_shown(self.engine, self.now_())
                self.look()
                self.assertEqual((self.posted, self.started()), ([(begun, NEW)], 1))

    def test_a_key_file_in_another_layer_of_the_stack_holds_it_too(self):
        for stack in ([test_merge_by_tick.URL, test_merge_by_tick.TOP], [test_merge_by_tick.TOP, test_merge_by_tick.URL]):
            for keyed in (True, False):
                with self.subTest(stack=stack, keyed=keyed):
                    self.fresh()
                    self.other("DE-2", pr=test_merge_by_tick.TOP, pushed=FIX)
                    self.tools.open_stack = lambda url, stack=stack: list(stack)
                    self.tools.in_stack = lambda url: True
                    self.tools.open_below = lambda url, stack=stack: [{"html_url": layer} for layer in stack[:stack.index(url)]]
                    self.tools.key_changes = lambda url, head, keyed=keyed: {"paths": ["CLAUDE.md" if keyed and url == test_merge_by_tick.TOP else "a.py"], "sectioned": [], "bumps": False}
                    self.drafts()
                    if keyed:
                        self.left_alone()
                        self.assertIn(f"{test_merge_by_tick.TOP} holds its stack", self.waits()[0])
                    else:
                        self.look()
                        self.assertEqual((self.posted, self.started()), ([(BEGUN, NEW)], 1))

    def test_a_failed_read_of_the_key_files_posts_nothing_and_the_next_tick_tries_again(self):
        self.drafts()
        with mock.patch.object(self.tools, "key_changes", side_effect=ToolError("no answer")):
            self.left_alone()
        self.assertIn("no answer", self.waits()[0])
        self.look()
        self.assertEqual((self.posted, self.started()), ([(BEGUN, NEW)], 1))

    def test_an_edit_in_the_checkout_after_the_post_still_holds_the_merge(self):
        self.drafts(worktree=str(self.root))
        self.look()
        self.report(landing.CLEAN)
        self.tools.changed = [" M a.py"]
        self.assertEqual((self.tick(), self.saved()[0]), ([], "held"))

    def test_an_empty_gone_linked_big_or_later_changed_file_is_never_posted(self):
        def link(file):
            (file.parent / "other.md").write_text(NEW)
            file.unlink()
            file.symlink_to(file.parent / "other.md")

        for why, spoil in (("empty", lambda f: f.write_text(" \n")), ("gone", Path.unlink), ("a link", link), ("over 1 MB", lambda f: f.write_text("a" * 1_000_001)), ("changed", lambda f: f.write_text("Other words"))):
            with self.subTest(why):
                self.fresh()
                self.drafts()
                spoil(self.file())
                self.left_alone()
                self.assertIn("its drafted description is gone", self.waits()[0])
        self.fresh()
        self.drafts(text="")
        self.file().write_text(NEW)
        self.left_alone()

    def test_a_list_of_replies_emptied_after_the_run_ended_still_waits_for_your_go(self):
        needs_you = '[{"comment": 12, "reply": "", "needs_you": true}]'
        for replies in (ASKED, needs_you, "[", "{}", "null", ""):
            with self.subTest(replies):
                self.fresh()
                self.drafts(replies=replies)
                (self.file().parent / "replies.json").write_text("[]")
                self.left_alone()
                self.assertIn("it ended with a reply for you", self.waits()[0])
                self.assertEqual(self.tick(), [])
                send_as_shown(self.engine, self.now_())
                self.assertEqual(self.posted, [(BEGUN, NEW)])

    def test_a_run_saved_with_no_record_of_its_draft_or_first_text_waits(self):
        for gone in ("drafted", "body_begun"):
            with self.subTest(gone):
                self.fresh()
                self.drafts()
                saved = self.engine.store.path("repo", "reply-9")
                saved.write_text(json.dumps({name: value for name, value in json.loads(saved.read_text()).items() if name != gone}))
                self.left_alone()

    def test_the_log_gets_one_line_for_each_reason(self):
        self.drafts()
        self.tools.body = "Their words"
        self.look()
        self.look()
        self.assertEqual(len(self.waits()), 1)
        self.tools.body = BEGUN
        self.file().write_text("Other words")
        self.look()
        self.look()
        self.assertEqual(len(self.waits()), 2)
        self.assertTrue(self.waits()[1].startswith(f"the second AI review of {FIX[:7]} waits for reply-9: its drafted"))

    def test_the_log_names_all_that_waits_where_the_run_drafted_no_description(self):
        reply, finding, push = "a reply waits for your go", "a finding has no fix", "a fix in it isn't pushed"
        open_finding = {"answers": (REFUSED, KEPT), "found": FOUND}
        for how, unpushed, named in (
            (open_finding, 0, [finding]),
            ({"replies": ASKED}, 0, [reply]),
            (open_finding | {"replies": ASKED}, 0, [reply, finding]),
            ({"found": ""}, 1, [push]),
        ):
            with self.subTest(named):
                self.fresh()
                run = self.ends(**how)
                run.left_unpushed = unpushed
                self.engine.save(run)
                self.left_alone()
                (why,) = self.waits()
                self.assertEqual([one for one in (reply, finding, push, "drafted description") if one in why], named)

    def test_a_wait_that_the_log_has_asks_github_nothing_on_the_next_tick(self):
        self.drafts(replies=ASKED)
        self.look()
        with mock.patch.object(self.tools, "pr_state", wraps=self.tools.pr_state) as state, mock.patch.object(self.tools, "against_base", wraps=self.tools.against_base) as compared:
            self.look()
        self.assertEqual((state.call_count, compared.call_count, len(self.waits())), (0, 0, 1))

    def test_a_reply_at_work_or_a_pr_with_no_review_due_logs_nothing(self):
        self.drafts(replies=ASKED)
        self.tools.pr["isDraft"] = False
        self.look()
        self.tools.pr["isDraft"], run = True, self.now_()
        run.stands = "working"
        self.engine.save(run)
        self.look()
        self.assertEqual(self.waits(), [])

    def test_a_refused_or_unanswered_post_is_tried_again_and_logged_once(self):
        for fault, writes in (("refused", 1), ("no answer", 1)):
            with self.subTest(fault):
                self.fresh()
                self.drafts()
                self.faults = [fault, "refused"] if fault == "refused" else [fault]
                self.look()
                self.assertEqual(self.started(), 0)
                if fault == "refused":
                    self.look()
                    self.assertEqual(self.started(), 0)
                self.look()
                self.assertEqual((len(self.posted), self.started(), len(self.waits())), (writes, 1, 1))

    def test_a_kill_after_the_post_leaves_one_post_and_the_next_tick_starts_the_review(self):
        self.drafts()
        self.faults = ["killed after"]
        with self.assertRaises(KeyboardInterrupt):
            self.look()
        self.look()
        self.assertEqual((len(self.posted), self.started(), self.now_().with_you), (1, 1, False))

    def test_any_order_of_ticks_edits_faults_and_kills_keeps_each_edit_and_posts_once(self):
        """Two rules that always hold: the tick never replaces an edit of a person, and posts a draft at most once."""
        rand, outcomes = random.Random(1483), set()
        for case in range(60):
            self.fresh()
            self.drafts()
            turns = [rand.choice(["tick", "tick", "edit", "refused", "no answer", "killed before", "killed after", "killed late"]) for _ in range(rand.randint(1, 7))]
            for number, turn in enumerate(turns):
                if turn == "edit":
                    self.tools.body = f"Their words {number}"
                    continue
                self.faults = [] if turn in ("tick", "killed late") else [turn]
                with mock.patch.object(self.engine, "_keep_earlier", side_effect=KeyboardInterrupt) if turn == "killed late" else mock.MagicMock():
                    try:
                        self.look()
                    except KeyboardInterrupt:
                        pass
            self.assertLessEqual(len(self.posted), 1, (case, turns))
            self.assertEqual([before for before, _ in self.posted if before != BEGUN], [], (case, turns))
            outcomes.add(len(self.posted))
        self.assertEqual(outcomes, {0, 1})

    def test_a_reply_run_starts_with_a_copy_of_the_description(self):
        with mock.patch("workshop.launch.repo_of", return_value=("repo", "9")), mock.patch("workshop.launch.tag_cell", return_value=""), mock.patch.object(ReplySource, "details", return_value={"baseRefName": "main", "body": BEGUN}), mock.patch.object(self.engine, "start") as start:
            launch.begin_reply(self.engine, self.cfg(), test_merge_by_tick.URL)
        self.assertEqual(start.call_args.kwargs["body_begun"], BEGUN)

    def test_a_line_from_before_that_says_no_sender_still_reads(self):
        self.engine.store.note("repo", "reply-9", "pr_body_updated")
        self.assertEqual([e.get("sent_by") for e in self.kinds("pr_body_updated")], [None])


class Pushed(OnRealGit):
    """With real git, the run saves each commit its push took to the PR, and no older one."""

    replies = "[]"

    def test_the_commits_of_the_push_are_saved(self):
        def fix():
            for n in range(2):
                git(self.work, "commit", "-q", "--allow-empty", "-m", f"fix {n}")

        self.fix = fix
        run = self.finish(self.repo)
        self.assertEqual(run.stands, "finished", run.reason)
        self.assertEqual((len(run.pushed_commits), run.pushed_commits[0], self.was in run.pushed_commits), (2, self.head(), False))


for name in [name for name in dir(OnRealGit) if name.startswith("test_")]:
    setattr(Pushed, name, None)  # they run in their own file


class FailedPush(Late):
    def test_a_commit_whose_push_failed_is_not_counted(self):
        run = self.other("reply-9", replying=True)
        with mock.patch.object(self.tools, "push", side_effect=ToolError("refused")), self.assertRaises(ToolError):
            self.engine._push_own(run, self.root)
        self.assertEqual((run.pushed_commits, self.now_().pushed_commits), ([], []))


class Prompts(unittest.TestCase):
    def test_the_reviewer_marks_a_security_fault_and_each_reply_prompt_names_the_file(self):
        folder = Path(late_findings.__file__).parents[1] / "prompts"
        self.assertIn("### F1 blocking: Security: one line", (folder / "second-ai-review.md").read_text(encoding="utf-8"))
        for name in ("reply-pr.md", "reply-replan.md", "reply-rework.md"):
            self.assertIn(f"`{{run}}/{LATE_FINDINGS}`", (folder / name).read_text(encoding="utf-8"))

    def test_a_new_plan_is_asked_for_the_file_that_its_step_sets_aside(self):
        text = (Path(late_findings.__file__).parents[1] / "prompts/reply-replan.md").read_text(encoding="utf-8")
        self.assertIn(f"has findings marked `{REVIEW_CLAIM}`, also write `{{run}}/{LATE_FINDINGS}` again", text)

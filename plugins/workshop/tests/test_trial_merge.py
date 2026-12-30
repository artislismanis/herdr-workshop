"""A green trial merges all its PRs at once, and nothing else merges beside it: features/merge_together.md."""

import isolation  # noqa: F401
import contextlib
import io
import random
import unittest
from unittest import mock

import test_merge_together
from cli_patch import cli_patch
from test_merge_by_tick import GREEN, RED, RUNNING
from test_merge_clash import git, url
from workshop.engine_base import BASES, CANCELLED, DROPPED, MERGED_PRS, MERGING, TICK_MERGE_HELD
from workshop.features import merge_soon, merge_together, merge_wait
from workshop.features.status import show_status
from workshop.merging import cancel, merge, refused_to
from workshop.shell import Offline, ToolError
from workshop.store import utc
from workshop.tools import Tools

LINK = "https://github.com/o/r/actions/runs/7/job/1"
FAILED = [{"name": "ci", "state": "FAILURE", "link": LINK}]


class World(test_merge_together.World):
    singles = True

    def green(self, link=""):
        self.prs[link or self.opened[-1][0]]["checks"] = GREEN
        self.tick()

    def go(self, number):
        self.engine.person = True
        try:
            with mock.patch("workshop.merging.on_its_own"), contextlib.redirect_stdout(io.StringIO()):
                return merge(self.engine, self.cfg(), url(number))
        finally:
            self.engine.person = False

    def unanswered(self, link, went_in=False, read=False):
        """GitHub answers no merge, nor from then on a read of the state of this PR, unless with read. Gives what ends that."""
        merges, state, asked = self.tools.merge, self.tools.pr_state, []

        def merge(*args):
            asked.append(link)
            if went_in:
                merges(*args)
            raise Offline("HTTP 502")

        self.tools.merge = merge
        self.tools.pr_state = lambda pr, fresh=False: state(pr) if read or pr not in asked else mock.Mock(side_effect=ToolError("HTTP 403"))()
        return lambda: vars(self.tools).update(merge=merges, pr_state=state)

    def together(self):
        """The merges of trials, without those of a PR alone."""
        return [one for one in self.merged if one[2]]

    def titles(self):
        return [title.removeprefix("[ai] Trial of ").removesuffix(", do not merge") for _, title, _ in self.opened]

    def saved(self):
        return self.engine.store.read(MERGING)

    def last(self):
        return self.kinds("merge_trial")[-1]

    def move_main(self):
        git(self.git.author, "checkout", "-q", "--detach", "origin/main")
        git(self.git.author, "commit", "-q", "--allow-empty", "-m", "theirs")
        git(self.git.author, "push", "-q", "origin", "HEAD:main")
        git(self.git.author, "fetch", "-q", "origin")


class Merges(World):
    def test_a_green_trial_merges_them_all_with_one_merge_commit(self):
        link = self.begin(1, 2, 3)
        [(_, tip)] = self.branches().items()
        self.green()
        self.assertEqual(self.merged, [(link, tip, "Merge #1, #2 and #3")])
        self.assertEqual(self.result()["result"], "passed")
        self.assertEqual([self.prs[url(n)]["state"] for n in (1, 2, 3)], ["MERGED"] * 3)
        self.assertEqual([e["pr"] for e in self.kinds("merged_by_tick")], [url(1), url(2), url(3)])
        runs = [self.engine.store.load("repo", f"DE-{n + 100}") for n in (1, 2, 3)]
        self.assertEqual([(run.merged_by, run.how) for run in runs], [("someone", "merged")] * 3)
        self.assertEqual(self.source.moves.count("merged"), 3)
        self.assertEqual(git(self.git.origin, "log", "--first-parent", "--format=%s", "-2", "main").splitlines(), ["Merge #1, #2 and #3", "base"])
        self.assertEqual(list(self.engine.store.read(BASES)), [link], "one record, as GitHub can name no merge commit for the others")

    def test_each_pr_leaves_draft_before_the_trial_opens_and_that_is_before_it_merges(self):
        calls = []
        for name in ("mark_ready", "create_pr", "merge"):
            real = getattr(self.tools, name)
            setattr(self.tools, name, lambda *args, _name=name, _real=real, **how: (calls.append(_name), _real(*args, **how))[1])
        self.begin()
        self.green()
        self.assertEqual(calls, ["mark_ready", "mark_ready", "create_pr", "merge"])

    def test_the_calls_to_gh_ask_for_a_merge_commit_at_the_head_and_for_no_draft(self):
        allows = {"squashMergeAllowed": True, "mergeCommitAllowed": True, "rebaseMergeAllowed": True}
        with mock.patch("workshop.tools.run", return_value="https://github.com/o/r/pull/9\n") as ran, mock.patch("workshop.tools.run_json", return_value=allows), mock.patch("workshop.tools._summary_of", return_value=""):
            Tools().merge(url(9), False, "a1", "Merge #1 and #2")
            Tools().merge(url(9), True, "a1", "Merge #1 and #2")
            self.assertEqual([call.args[4:8] for call in ran.call_args_list], [("--merge", "--match-head-commit", "a1", "--subject")] * 2)
            self.assertEqual(["--admin" in call.args for call in ran.call_args_list], [False, True])
            ran.reset_mock()
            Tools().merge(url(9), False, "a1")
            self.assertIn("--squash", ran.call_args_list[0].args)
            ran.reset_mock()
            for draft in (False, True):
                with mock.patch.object(Tools, "_clean", lambda self, work, text: text):
                    Tools().create_pr(self.root, "b", "main", "t", "b", **({} if draft else {"draft": False}))
            self.assertEqual(["--draft" in call.args for call in ran.call_args_list], [False, True])

    def test_a_base_that_takes_no_merge_commit_is_told_from_one_that_does(self):
        free = {"protected": False, "protection": {"enabled": False}}
        kept = {"protected": True, "protection": {"enabled": True}}
        pulls = [{"type": "pull_request", "parameters": {"allowed_merge_methods": ["squash"]}}]
        gh = lambda allowed, classic: mock.patch("workshop.tools.run_json", side_effect=lambda *args: {"mergeCommitAllowed": allowed} if args[-1] == "mergeCommitAllowed" else mock.Mock(side_effect=[classic])())
        for allowed, rules, branch, classic, why in (
            (True, [], free, None, ""),
            (False, [], free, None, "the repo allows no merge commits"),
            (True, [{"type": "required_linear_history"}], free, None, "the rules of main allow"),
            (True, pulls, free, None, "the rules of main allow"),
            (True, [{"type": "pull_request", "parameters": {"allowed_merge_methods": ["merge", "squash"]}}], free, None, ""),
            (True, [{"type": "pull_request", "parameters": {}}], free, None, ""),
            (True, [{"type": "merge_queue"}], free, None, "merge queue"),
            (True, [], kept, {"required_linear_history": {"enabled": True}}, "the protection of main allows no"),
            (True, [], kept, {"required_linear_history": {"enabled": False}}, ""),
            (True, [], kept, ToolError("HTTP 404"), "can't read whether main allows"),
        ):
            with self.subTest(why=why, rules=rules, classic=classic), gh(allowed, classic), mock.patch.object(Tools, "branch_rules", return_value=[rules, branch]):
                found = Tools().no_merge_commit(url(9), "main")
                self.assertIn(why, found)
                self.assertEqual(bool(found), bool(why))
        with gh(True, Offline("HTTP 502")), mock.patch.object(Tools, "branch_rules", return_value=[[], kept]), self.assertRaises(Offline):
            Tools().no_merge_commit(url(9), "main")

    def test_a_rule_that_fails_right_before_the_merge_stops_it_and_a_new_trial_leaves_that_pr_out(self):
        def order():
            self.other("DE-9", pr=url(1), merge_after="DE-7", stands="wait")

        def hold():
            run = self.engine.store.load("repo", "DE-101")
            run.hold_reason = "wait"
            self.engine.save(run)

        for why, change in (
            ("a moved head", lambda: self.push(1)),
            ("a hold", hold),
            ("a thread", lambda: self.prs[url(1)].update(threads=1)),
            ("changes asked for", lambda: self.prs[url(1)].update(review="CHANGES_REQUESTED")),
            ("an order on another run of it", order),
            ("a failed check", lambda: self.prs[url(1)].update(checks=RED)),
        ):
            with self.subTest(why):
                self.doCleanups()
                self.setUp()
                self.begin(1, 2, 3)
                change()
                self.green()
                self.assertEqual((self.merged, self.last()["result"]), ([], "ended"))
                self.assertEqual(self.titles(), ["#1, #2 and #3", "#2 and #3"])
                self.green()
                self.assertEqual([self.prs[url(n)]["state"] for n in (1, 2, 3)], ["OPEN", "MERGED", "MERGED"])

    def test_a_base_that_moved_gives_the_same_prs_a_new_trial_from_its_tip(self):
        first = self.begin(1, 2, 3)
        self.move_main()
        self.green(first)
        self.assertEqual((self.merged, self.titles()), ([], ["#1, #2 and #3"] * 2))
        self.assertEqual(self.engine.store.read(merge_together.STATE)["repo"]["trial"]["on"], git(self.git.origin, "rev-parse", "main"))
        self.green()
        self.assertEqual((len(self.merged), self.updated), (1, []))

    def test_a_pr_with_the_commits_of_one_that_has_an_order_goes_into_no_trial(self):
        self.add(1), self.add(2)
        lower = self.git.head(8, {"8.md": "x\n"})
        self.prs[url(8)] = {"state": "OPEN", "head": lower, "checks": GREEN, "base": "main", "branch": "b8", "threads": 0}
        head = self.commit(f"{lower}^{{tree}}", lower)
        git(self.git.author, "push", "-qf", "origin", f"{head}:refs/pull/1/head")
        self.prs[url(1)]["head"] = head
        run = self.engine.store.load("repo", "DE-101")
        run.pushed = head
        self.engine.save(run)
        self.other("DE-108", pr=url(8), pushed=lower)
        self.tick()
        self.assertEqual(self.titles(), ["#1, #2 and #8"])
        run = self.engine.store.load("repo", "DE-108")
        run.merge_after = "DE-7"
        self.engine.save(run)
        self.green()
        self.assertEqual(([subject for *_, subject in self.merged if subject], self.prs[url(8)]["state"]), ([], "OPEN"))
        self.assertEqual(len(self.opened), 1, "only one PR can still go in")

    def ci(self, bad):
        """CI ends on each open PR. The files of the bad PR fail beside those of any other."""
        for at in self.prs.values():
            files = git(self.git.origin, "ls-tree", "--name-only", at["head"]).split()
            at["checks"] = RED if f"{bad}.md" in files and len(files) > 2 else GREEN

    def test_after_a_second_failure_they_merge_one_at_a_time_and_the_one_at_fault_is_given_up(self):
        self.begin(1, 2, 3, 4)
        for _ in range(12):
            before = len(self.merged)
            self.ci(bad=3)
            self.now += 100
            self.tick()
            self.assertLessEqual(len(self.merged) - before, 1)
            self.assertLessEqual(len(self.saved()), 1)
        self.assertEqual(self.result()["result"], "failed")
        self.assertEqual([pr for pr, *_ in self.merged], [url(1), url(2), url(4)])
        self.assertEqual(list(self.engine.store.read(DROPPED)), [url(3)])
        self.assertEqual(self.titles(), ["#1, #2, #3 and #4"])

    def test_two_prs_behind_the_base_share_a_trial_and_one_gets_an_update(self):
        for number, updated in ((1, 1), (2, 0)):
            with self.subTest(number=number):
                self.doCleanups()
                self.setUp()
                for one in range(1, number + 1):
                    self.add(one)
                self.move_main()
                self.tick()
                self.assertEqual((len(self.updated), len(self.opened)), (updated, 1 - updated))

    def test_the_admin_override_goes_out_only_where_each_pr_could_use_it(self):
        for cells, admin in ((("S-low", "M-medium"), True), (("S-low",), False)):
            with self.subTest(admin=admin):
                self.doCleanups()
                self.setUp()
                self.admin_for(*cells)
                with mock.patch("workshop.without_me.cell_now", side_effect=lambda engine, cfg, name, items, began: "M-medium" if "DE-102" in str(items) else "S-low"), mock.patch("workshop.without_me.review_hold", return_value=""), mock.patch("workshop.merging.review_hold", return_value=""):
                    self.begin()
                    self.green()
                self.assertEqual(self.admins, [admin])

    def test_no_trial_starts_where_github_would_refuse_its_merge(self):
        rules, base = "/rules/branches/main?per_page=100", "/branches/main"
        for why, change in (
            ("the repo allows no merge commits", lambda: self.allows.update(mergeCommitAllowed={"mergeCommitAllowed": False})),
            ("the rules of main allow no merge commits", lambda: self.allows.update({rules: [{"type": "required_linear_history"}]})),
            ("the rules of main allow no merge commits", lambda: self.allows.update({rules: [{"type": "pull_request", "parameters": {"allowed_merge_methods": ["squash", "rebase"]}}]})),
            ("the protection of main allows no merge commits", lambda: self.allows.update({base: {"protected": True, "protection": {"enabled": True}}, f"{base}/protection": {"required_linear_history": {"enabled": True}}})),
            ("asks for an approval", self.asks_approval),
        ):
            with self.subTest(why):
                self.doCleanups()
                self.setUp()
                self.add(1), self.add(2)
                change()
                with mock.patch("workshop.without_me.cell_now", side_effect=lambda engine, cfg, name, items, began: "M-medium" if "DE-102" in str(items) else "S-low"), mock.patch("workshop.merging.review_hold", return_value=""):
                    self.tick()
                    self.tick()
                    self.assertEqual((self.opened, self.merged), ([], [(url(1), self.prs[url(1)]["head"], "")]))
                    self.assertEqual(len([one for one in self.reasons() if why in one]), 1)
                    if change != self.asks_approval:  # there the second PR waits for you
                        self.prs[url(2)]["checks"] = GREEN
                        self.now += 600
                        self.tick()
                        self.tick()
                        self.assertEqual((self.opened, [(pr, subject) for pr, _, subject in self.merged]), ([], [(url(1), ""), (url(2), "")]))

    def asks_approval(self):
        self.tools.asks_review = True
        self.admin_for("S-low")
        self.prs[url(2)]["review"] = "APPROVED"

    def admin_for(self, *cells):
        cfg = World.cfg(self)
        cfg["repos"]["repo"]["without_me"]["admin"] = list(cells)
        self.cfg = lambda **_: cfg

    def test_a_pr_that_github_still_shows_as_open_gives_one_notice(self):
        self.begin(1, 2, 3)
        self.quiet = {url(3)}
        self.green()
        self.assertEqual(self.prs[url(3)]["state"], "OPEN")
        self.assertIn("yet to say it merged", self.engine.store.read(TICK_MERGE_HELD)[url(3)])
        self.now += 590
        self.tick()
        self.assertEqual(self.engine.store.read(DROPPED), {})
        for _ in range(3):
            self.now += 20
            self.tick()
        self.assertIn("still shows it as open", self.engine.store.read(DROPPED)[url(3)]["why"])
        self.assertEqual((len([note for note in self.tools.notes if "#3" in note]), len(self.merged), len(self.kinds("merged_by_tick"))), (1, 1, 2))

    def test_a_push_in_the_last_second_leaves_that_pr_open_and_back_in_line(self):
        self.begin(1, 2, 3)
        real = self.tools.merge
        self.tools.merge = lambda *args: (self.push(2), real(*args))
        self.green()
        self.assertEqual([self.prs[url(n)]["state"] for n in (1, 2, 3)], ["MERGED", "OPEN", "MERGED"])
        self.assertEqual([e["pr"] for e in self.kinds("merged_by_tick")], [url(1), url(3)])
        self.assertNotIn(url(2), self.engine.store.read(MERGED_PRS))
        self.assertEqual([run.pr for run in merge_together.in_line(self.engine, self.cfg(), "repo")], [url(2)])

    def test_an_error_on_the_merge_is_settled_by_what_the_trial_pr_says(self):
        real = self.tools.merge

        def went_in(*args):
            real(*args)
            raise ToolError("HTTP 502")

        link = self.begin(1, 2)
        self.tools.merge = went_in
        self.green()
        self.assertEqual((self.result()["result"], len(self.merged)), ("passed", 1))

        self.tools.merge = mock.Mock(side_effect=ToolError("HTTP 405 not allowed"))
        link = self.begin(3, 4)
        self.green(link)
        said = self.last()
        self.assertEqual((said["result"], self.prs[link]["state"]), ("ended", "CLOSED"))
        self.assertIn("GitHub refused to merge it", said["why"])
        self.assertEqual(self.tools.merge.call_args_list[-1].args[0], url(3), "they merge one at a time from here")

    def test_a_merge_with_no_answer_is_tried_again_at_the_next_look(self):
        for read in (False, True):  # whether GitHub answers the read after it
            with self.subTest(read=read):
                self.doCleanups()
                self.setUp()
                link = self.begin()
                answers = self.unanswered(link, read=read)
                self.green()
                self.assertTrue(self.engine.store.read(merge_together.STATE)["repo"]["trial"]["sent"])
                self.assertEqual((self.kinds("merge_trial"), self.prs[link]["state"]), ([], "OPEN"))
                answers()
                self.tick()
                self.assertEqual((self.result()["result"], len(self.merged)), ("passed", 1))

    def test_a_late_check_on_one_pr_holds_the_merge_within_the_limit(self):
        self.begin()
        self.prs[url(2)]["checks"] = RUNNING
        self.green()
        self.assertEqual((self.merged, self.kinds("merge_trial")), ([], []))
        self.prs[url(2)]["checks"] = GREEN
        self.tick()
        self.assertEqual((len(self.merged), self.result()["result"]), (1, "passed"))
        self.begin(3, 4)
        self.prs[url(4)]["checks"] = RUNNING
        self.green()
        self.now += 3600
        self.tick()
        self.assertEqual((self.prs[self.opened[-1][0]]["state"], self.last()["result"]), ("CLOSED", "ended"))
        self.assertIn("still waited", self.last()["why"])

    def test_a_trial_that_older_code_saved_never_merges(self):
        link, store = self.begin(), self.engine.store
        saved = store.read(merge_together.STATE)
        for new in ("sent", "stop", "goes"):
            del saved["repo"]["trial"][new]
        store.write(merge_together.STATE, {"repo": {"trial": saved["repo"]["trial"], "tried": [saved["repo"]["trial"]["heads"]]}})
        self.green(link)
        self.assertEqual((self.merged, self.prs[link]["state"], self.titles()), ([], "CLOSED", ["#1 and #2"] * 2))
        self.green()
        self.assertEqual(len(self.merged), 1)

    def test_the_setting_that_lets_the_tick_merge_ends_a_trial_once_it_goes(self):
        self.begin()
        self.tick({**self.cfg(), "operator": {"act": ["merge"]}})
        self.assertEqual((self.result()["result"], self.merged), ("ended", []))


class Limit(World):
    """A trial holds up every other merge in its repo, so nothing may keep it for ever: merge_together.md, "Results"."""

    def failing(self, call, failed, only=""):
        real = getattr(self.tools, call)
        return mock.patch.object(self.tools, call, side_effect=lambda *args, **how: mock.Mock(side_effect=failed)() if only in str(args) else real(*args, **how))

    def after(self, *minutes):
        """The result of the trial by the end of each of these ticks."""
        start, found = self.now, []
        for minute in minutes:
            self.now = start + minute * 60
            self.tick()
            found.append([event["result"] for event in self.kinds("merge_trial")])
        return found

    def test_each_read_that_fails_for_good_ends_the_trial_at_the_limit_and_the_prs_merge_alone(self):
        for call in ("health", "checks_done", "author", "against_base", "pr_state", "open_threads", "blockers", "commits_since"):
            for failed in (ToolError("HTTP 403"), Offline("HTTP 502"), KeyError("state")):
                with self.subTest(call=call, failed=failed):
                    self.doCleanups()
                    self.setUp()
                    link = self.begin()
                    if call == "commits_since":
                        self.add(8, merge_after="DE-7")
                    self.prs[link]["checks"] = GREEN
                    with self.failing(call, failed, "" if call in ("author", "commits_since") else link):
                        self.assertEqual(self.after(2, 59, 60), [[], [], ["ended"]])
                        self.assertEqual((self.together(), self.prs[link]["state"]), ([], "CLOSED"))
                        self.assertIn("still failed after 60 minutes", self.last()["why"])
                    self.after(1)
                    self.assertEqual((len(self.opened), self.merged[0][0]), (1, url(1)))

    def test_a_clean_up_that_fails_for_good_ends_the_trial_and_says_what_stays(self):
        for call, checks, result, said in (("close_pr", RED, "failed", "Its PR can still be open"), ("drop_branch", RED, "failed", "stays on GitHub: HTTP 502"), ("drop_branch", GREEN, "passed", "stays on GitHub: HTTP 502"), ("commit_sha", RED, "failed", "")):
            with self.subTest(call=call, result=result):
                self.doCleanups()
                self.setUp()
                self.prs[self.begin()]["checks"] = checks
                with self.failing(call, Offline("HTTP 502")):
                    found = self.after(1, 59, 61)
                self.assertEqual(found, [[], [], [result]])
                self.assertIn(said, self.last()["why"])
                self.assertEqual(len(self.together()), result == "passed")

    def test_a_merge_that_was_asked_for_outlives_the_limit_until_github_says_if_it_merged(self):
        for went_in in (True, False):
            with self.subTest(went_in=went_in):
                self.doCleanups()
                self.setUp()
                link = self.begin()
                self.prs[link]["checks"], answers = GREEN, self.unanswered(link, went_in)
                self.assertEqual(self.after(2, 59, 61, 240), [[]] * 4)
                answers()
                self.assertEqual(self.after(1), [["passed" if went_in else "ended"]])
                self.assertEqual((len(self.together()), self.prs[link]["state"]), (went_in, "MERGED" if went_in else "CLOSED"))

    def test_a_merge_github_never_answers_is_not_asked_for_past_the_limit(self):
        link = self.begin()
        self.prs[link]["checks"], self.tools.merge = GREEN, mock.Mock(side_effect=Offline("HTTP 502"))
        self.assertEqual(self.after(2, 30, 60), [[], [], ["ended"]])
        self.assertIn("gave its merge no answer", self.last()["why"])


class OwnRules(World):
    """The trial PR is the one that merges, so the rules of a merge hold for it too."""

    def refused(self, why):
        self.green()
        self.assertEqual((self.together(), self.last()["result"], self.prs[self.opened[0][0]]["state"]), ([], "ended", "CLOSED"))
        self.assertIn(why, self.last()["why"])
        self.now += 100
        self.tick()
        self.assertEqual(len(self.opened), 1, "the same heads get no second trial")

    def test_a_trial_pr_whose_base_someone_changed_merges_nowhere(self):
        for when in ("before CI ends", "after the last rule was read"):
            with self.subTest(when):
                self.doCleanups()
                self.setUp()
                link, real = self.begin(), self.tools.against_base
                change = lambda: self.prs[link].update(base="release")
                if when == "before CI ends":
                    change()
                else:
                    self.tools.against_base = lambda pr, head: (change() if pr == link else None, real(pr, head))[1]
                self.refused("someone changed its base to release")

    def test_a_review_of_the_trial_pr_that_asks_for_changes_or_an_open_thread_stops_its_merge(self):
        for why, change in (
            ("has changes requested", lambda link: self.prs[link].update(review="CHANGES_REQUESTED")),
            ("has changes requested", lambda link: setattr(self.tools, "blockers", lambda pr: ["ana"] if pr == link else [])),
            ("has 2 open threads", lambda link: self.prs[link].update(threads=2)),
        ):
            with self.subTest(why):
                self.doCleanups()
                self.setUp()
                change(self.begin())
                self.refused(why)

    def test_goes_merge_in_no_trial_where_nothing_says_ci_ran_the_full_suite(self):
        for touched, before, after, opened, merges in (("t {files}", (), (), 0, 0), ("t {files}", ("ci",), (), 1, 0), ("t {files}", ("ci",), ("ci",), 1, 1), ("", (), (), 1, 1)):
            with self.subTest(touched=touched, before=before, after=after):
                self.doCleanups()
                self.setUp()
                cfg, self.tools.required = World.cfg(self), before
                cfg["repos"]["repo"]["commands"] = {"touched": touched}
                self.cfg = lambda cfg=cfg, **_: cfg
                self.add(1), self.add(2)
                self.go(1), self.go(2)
                self.move_main()  # a go on a PR behind the base has yet to be held to the required checks
                self.tick()
                self.assertEqual(self.titles(), ["#1 and #2"] * opened)
                self.now += 100
                self.tools.required = after
                self.green() if opened else self.tick()
                self.assertEqual(len(self.together()), merges)
                if opened > merges:
                    self.assertIn("main requires no check, and qa left the full suite to CI", self.last()["why"])
                if not opened:
                    self.assertEqual(len([one for one in self.reasons() if "no check that main requires" in one]), 1)


class SameRules(World):
    """What stops a merge alone stops a go in a trial too: merge_together.md, "Right before the merge"."""

    def gos(self, *numbers):
        for number in numbers:
            self.add(number)
            self.go(number)
        self.never.pop("mark_draft")  # a go that ends puts its PR back
        self.tools.mark_draft = lambda work, pr: self.prs[pr].update(draft=True)

    def merged_before(self, commit, files):
        """A merge workshop made into main just now."""
        self.engine.store.write(BASES, {url(50): {"repo": "repo", "slug": "o/r", "branch": "main", "commit": commit, "files": files, "at": self.now, "red": [], "done": False}})

    def test_a_main_that_turns_red_after_the_last_tick_stops_a_trial_of_goes_as_it_stops_one_alone(self):
        for numbers in ((1, 2), (1,)):
            for red in (True, False):
                with self.subTest(numbers=numbers, red=red):
                    self.doCleanups()
                    self.setUp()
                    self.gos(*numbers)
                    self.merged_before(git(self.git.origin, "rev-parse", "main"), ["50.md"])
                    if len(numbers) > 1:
                        self.tick()
                        self.prs[self.opened[0][0]]["checks"] = GREEN
                    self.now += 100
                    self.tip = GREEN + [{"name": "deploy", "state": "FAILURE" if red else "SUCCESS", "link": ""}]
                    if len(numbers) > 1:
                        merge_soon.act(self.engine, self.cfg(), {self.opened[0][0]: ((), "")})
                    self.assertEqual(len(self.together()), len(numbers) > 1 and not red)
                    self.tick()
                    self.assertEqual((bool(self.merged), len(self.opened)), (not red, len(numbers) > 1))
                    self.assertEqual(sorted(self.engine.store.read(DROPPED)), [url(n) for n in numbers] if red else [])

    def test_a_merge_that_github_is_late_to_show_on_main_holds_a_trial_of_goes(self):
        for files, holds in ((["1.md"], True), (None, True), (["50.md"], False)):
            with self.subTest(files=files):
                self.doCleanups()
                self.setUp()
                self.gos(1, 2)
                main = git(self.git.origin, "rev-parse", "main")
                newer = self.commit(f"{main}^{{tree}}", main, message="theirs")
                git(self.git.author, "push", "-q", "origin", f"{newer}:refs/heads/late")
                self.merged_before(newer, files)
                self.tick()
                self.now += 100
                link = self.opened[0][0]
                self.green(link)
                self.assertEqual((len(self.together()), self.prs[link]["state"]), (0, "OPEN") if holds else (1, "MERGED"))
                if holds:
                    git(self.git.author, "push", "-q", "origin", f"{newer}:refs/heads/main")
                    self.tick()
                    self.assertEqual((self.last()["result"], self.titles()), ("ended", ["#1 and #2"] * 2))
                    self.green()
                    self.assertEqual(len(self.together()), 1)

    def test_each_path_to_a_merge_asks_the_one_list_of_rules(self):
        stops = lambda on: mock.Mock(side_effect=lambda engine, cfg, repo, pr, *_, **__: "a new rule" if pr == on else "")
        self.add(1)
        with mock.patch("workshop.merging.merge_stop", stops(url(1))):
            self.assertEqual([refused_to(self.engine, self.cfg(), url(1), person) for person in (True, False)], ["a new rule"] * 2)
            self.prs[url(1)]["draft"] = False
            with self.assertRaisesRegex(ToolError, "a new rule"):
                self.go(1)
        for path in ("a go in it", "the trial PR"):
            with self.subTest(path):
                self.doCleanups()
                self.setUp()
                self.gos(1, 2)
                self.tick()
                self.now += 100
                link = self.opened[0][0]
                self.prs[link]["checks"] = GREEN
                rule = stops(link if path == "the trial PR" else url(1))
                with mock.patch("workshop.merging.merge_stop", rule), mock.patch.object(merge_together, "merge_stop", rule):
                    merge_soon.act(self.engine, self.cfg(), {link: ((), "")})
                self.assertEqual((self.merged, self.last()["result"]), ([], "ended"))
                self.assertIn("a new rule", self.last()["why"])


class Apart(World):
    """After a trial fails, each PR in it merges alone at that commit, whoever made it: merge_together.md, "Results"."""

    def test_prs_that_no_live_run_made_get_one_trial_and_then_merge_alone(self):
        for made_by in ("no run", "a run that only lists them", "a run that is over", "a run of its own"):
            for ends in ("red", "refused"):
                with self.subTest(made_by=made_by, ends=ends):
                    self.doCleanups()
                    self.setUp()
                    for number in (1, 2):
                        self.add(number, **({"left_as": "dropped"} if made_by == "a run that is over" else {}))
                        if made_by.startswith(("no run", "a run that only")):
                            self.engine.store.path("repo", f"DE-{number + 100}").unlink()
                        self.go(number)
                    if made_by == "a run that only lists them":
                        self.other("DE-50", pr="", stands="wait")
                        self.engine.store.write(MERGING, {pr: entry | {"run": "repo/DE-50"} for pr, entry in self.saved().items()})
                    real = self.tools.merge
                    if ends == "refused":
                        self.tools.merge = lambda pr, admin, sha, subject="": mock.Mock(side_effect=ToolError("HTTP 405"))() if subject else real(pr, admin, sha)
                    with mock.patch("workshop.merging.tell_run", side_effect=lambda engine, cfg, pr, *_: self.prs[pr]["state"] == "OPEN" and merge(engine, cfg, pr)):
                        self.tick()  # before the wait of either go is over
                        for _ in range(8):
                            self.now += 700
                            for link, at in self.prs.items():
                                at["checks"] = RED if ends == "red" and link in [one for one, *_ in self.opened] else GREEN
                            self.tick()
                    self.assertEqual((len(self.opened), [pr for pr, *_ in self.merged]), (1, [url(1), url(2)]))

    def test_a_pr_stays_apart_while_it_is_open_at_that_head(self):
        for why, change, kept in (
            ("nothing changed", lambda: None, True),
            ("GitHub can't be read", lambda: setattr(self.tools, "health", mock.Mock(side_effect=ToolError("HTTP 403"))), True),
            ("someone pushed", lambda: self.push(1), False),
            ("it merged", lambda: self.prs[url(1)].update(state="MERGED"), False),
            ("it is closed", lambda: self.prs[url(1)].update(state="CLOSED"), False),
        ):
            with self.subTest(why):
                self.doCleanups()
                self.setUp()
                self.add(1)
                self.engine.store.path("repo", "DE-101").unlink()
                self.engine.store.write(merge_together.STATE, {"repo": {"trial": {}, "apart": {url(1): self.prs[url(1)]["head"]}, "late": {}}})
                change()
                self.assertEqual(merge_together.apart(self.engine, "repo"), {url(1)} if kept else set())
                self.assertEqual(bool(self.engine.store.read(merge_together.STATE)["repo"]["apart"]), kept)


class Orders(World):
    def test_a_commit_of_an_ordered_pr_keeps_a_pr_out_and_one_already_on_the_base_does_not(self):
        for why, now, kept_out in (
            ("workshop pushed it, and someone added a commit since", {"more": True}, True),
            ("its PR is closed", {"state": "CLOSED"}, True),
            ("its PR merged as a squash", {"state": "MERGED"}, False),
        ):
            with self.subTest(why):
                self.doCleanups()
                self.setUp()
                self.add(1), self.add(2)
                lower = self.git.head(8, {"8.md": "x\n"})
                head = self.commit(f"{lower}^{{tree}}", lower)
                git(self.git.author, "push", "-qf", "origin", f"{head}:refs/pull/1/head")
                self.prs[url(1)]["head"] = head
                run = self.engine.store.load("repo", "DE-101")
                run.pushed = head
                self.engine.save(run)
                more = self.commit(f"{lower}^{{tree}}", lower, message="more")
                git(self.git.author, "push", "-qf", "origin", f"{more}:refs/pull/8/head")
                self.prs[url(8)] = {"state": "OPEN", "head": more if now.pop("more", "") else lower, "checks": GREEN, "base": "main", "branch": "b8", "threads": 0} | now
                self.other("DE-108", pr=url(8), pushed=lower, merge_after="DE-7")
                self.tick()
                self.assertEqual(self.titles(), [] if kept_out else ["#1 and #2"])

    def test_an_order_on_a_pr_with_no_shared_commit_stops_nothing(self):
        self.add(8, merge_after="DE-7")
        self.begin()
        self.green()
        self.assertEqual((len(self.merged), self.result()["result"], self.prs[url(8)]["state"]), (1, "passed", "OPEN"))

    def test_git_that_cannot_tell_raises_rather_than_says_no(self):
        head = self.git.head(1, {"1.md": "x\n"})
        self.tools.fetch_refs(self.git.clone, "refs/pull/1/head")
        main = git(self.git.origin, "rev-parse", "main")
        self.assertEqual(self.tools.commits_since(self.git.clone, main, head), {head})
        with self.assertRaises(ToolError):
            self.tools.commits_since(self.git.clone, "f" * 40, head)


class Gos(World):
    KEYS ={"paths": [".github/ci.yml"], "sectioned": [], "bumps": False}

    def test_your_go_joins_with_a_key_file_and_goes_in_first(self):
        for passes in (True, False):
            with self.subTest(passes=passes):
                self.doCleanups()
                self.setUp()
                self.add(1), self.add(2), self.add(3)
                self.tools.key_changes = lambda pr, head: self.KEYS if pr == url(3) else {"paths": [], "sectioned": [], "bumps": False}
                self.assertIn("ready", self.go(3))
                self.tick()
                self.assertEqual(self.titles(), ["#3, #1 and #2"])
                self.assertIn(url(3), self.saved())
                self.now += 100
                if passes:
                    self.green()
                    self.assertEqual((len(self.merged), self.saved(), self.prs[url(3)]["state"]), (1, {}, "MERGED"))
                    self.assertEqual([e["pr"] for e in self.kinds("merged_by_tick")], [url(1), url(2)], "yours is no merge of the tick")
                    continue
                self.prs[self.opened[0][0]]["checks"] = RED
                self.tick()
                self.assertEqual((self.last()["result"], self.merged, list(self.saved())), ("failed", [], [url(3)]))
                self.tick()
                self.assertEqual([pr for pr, *_ in self.merged][:1], [url(3)])

    def test_a_go_given_while_a_trial_runs_waits_and_then_merges(self):
        self.begin()
        self.add(3)
        self.prs[url(3)]["draft"] = False
        said = self.go(3)
        self.assertIn("waits for a trial of #1 and #2", said)
        self.assertIn("Your go is saved", said)
        for _ in range(3):
            self.now += 100
            self.tick()
            self.assertEqual((self.merged, list(self.saved())), ([], [url(3)]))
        self.green()
        self.assertEqual(len(self.merged), 1)
        self.ci_ends()
        self.assertEqual((self.prs[url(3)]["state"], self.saved()), ("MERGED", {}))

    def ci_ends(self):
        for _ in range(3):
            self.now += 100
            for at in self.prs.values():
                at["checks"] = GREEN
            self.tick()

    def test_a_merge_by_the_principal_waits_and_never_joins(self):
        self.begin()
        self.add(3), self.add(4)
        with mock.patch("workshop.merging.on_its_own"):
            self.assertIn("waits for a trial", merge(self.engine, self.cfg(), url(3)))
        self.assertTrue(self.saved()[url(3)]["no_go"])
        self.green()
        self.assertEqual((len(self.merged), self.titles()), (1, ["#1 and #2"]), "#3 merges alone before the next trial")
        self.ci_ends()
        self.assertEqual(self.prs[url(3)]["state"], "MERGED")

    def test_a_listed_go_answers_the_run_that_listed_it(self):
        self.add(1), self.add(2)
        self.other("DE-50", pr="", stands="wait")
        self.go(2)
        self.engine.store.write(MERGING, {url(2): self.saved()[url(2)] | {"run": "repo/DE-50"}})
        with mock.patch("workshop.merging.tell_run") as told:
            self.tick()
            self.now += 100
            self.tick()
            self.assertEqual((self.titles(), told.call_args_list), (["#2 and #1"], []))
            self.green()
        self.assertEqual([call.args[2:] for call in told.call_args_list], [(url(2), "repo/DE-50")])
        self.assertEqual([self.engine.store.load("repo", f"DE-10{n}").how for n in (1, 2)], ["merged"] * 2)

    def test_a_cancel_stops_the_trial_though_nothing_is_saved_for_that_pr(self):
        self.begin(1, 2, 3)
        self.assertEqual(self.saved(), {})
        self.assertIn("Cancelled", cancel(self.engine, self.cfg(), url(1)))
        self.green()
        self.assertEqual((self.merged, self.titles()), ([], ["#1, #2 and #3", "#2 and #3"]))
        self.assertIn(url(1), self.engine.store.read(CANCELLED))
        self.green()
        self.assertEqual([self.prs[url(n)]["state"] for n in (1, 2, 3)], ["OPEN", "MERGED", "MERGED"])
        with self.assertRaisesRegex(ToolError, "no merge waiting"):
            cancel(self.engine, self.cfg(), url(1))

    def test_a_cancel_is_refused_once_the_merge_was_asked_for(self):
        self.unanswered(self.begin())
        self.green()
        with self.assertRaisesRegex(ToolError, "is merging with a trial already"):
            cancel(self.engine, self.cfg(), url(1))
        self.assertEqual(self.engine.store.read(CANCELLED), {})


class Beside(World):
    def test_nothing_else_merges_while_a_trial_runs_and_status_says_why(self):
        self.add(3)
        self.go(3)
        self.engine.store.write(MERGING, {url(3): self.saved()[url(3)] | {"no_go": True}})
        held = self.saved()
        self.engine.store.write(MERGING, {})
        self.prs[url(3)]["checks"] = RUNNING
        self.begin(1, 2)
        self.prs[url(3)]["checks"] = GREEN
        self.add(4)
        self.engine.store.write(MERGING, held)
        self.now += 100
        since = str(held[url(3)]["since"])
        for start in (
            self.tick,
            lambda: merge_soon.act(self.engine, self.cfg(), {url(3): ((), "")}, merged=True),
            lambda: merge_wait.merge_wait(self.engine, self.cfg(), ["merge-wait", url(3), since], lambda work: work()),
            lambda: merge(self.engine, self.cfg(), url(4)),
        ):
            with contextlib.redirect_stdout(io.StringIO()), mock.patch.object(merge_soon, "start"), mock.patch("workshop.merging.on_its_own"):
                start()
            self.assertEqual((self.merged, self.updated, len(self.opened)), ([], [], 1))
        self.engine.store.write(MERGING, held)
        self.tick()
        with contextlib.redirect_stdout(io.StringIO()) as out:
            show_status(self.engine, self.cfg())
        self.assertIn("repo/DE-104 it waits for a trial of #1 and #2, which goes first", out.getvalue())
        self.assertIn("repo/DE-101 it is in a trial of #1 and #2", out.getvalue())

    def test_another_repo_goes_on(self):
        self.begin()
        pr = "https://github.com/o/two/pull/5"
        head = self.git.head(5, {"5.md": "x\n"})
        self.prs[pr] = {"state": "OPEN", "head": head, "checks": GREEN, "base": "main", "branch": "b5", "threads": 0}
        self.engine.save(type(self.run_)(**{**self.run_.__dict__, "repo": "two", "key": "DE-5", "pr": pr, "pushed": head}))
        cfg = self.cfg()
        cfg["repos"]["two"] = cfg["repos"]["repo"] | {"merge_together": False}
        with cli_patch("repo_of", side_effect=lambda cfg, link: ("two" if "/two/" in link else "repo", link.rsplit("/", 1)[-1])):
            self.tick(cfg)
        self.assertEqual([one for one, *_ in self.merged], [pr])
        self.assertEqual(self.prs[self.opened[0][0]]["state"], "OPEN")

    def test_merge_soon_merges_a_green_trial_between_two_ticks_and_starts_the_next(self):
        self.begin()
        self.add(3), self.add(4)
        link, waits = self.opened[0][0], []

        def wait(seconds):
            waits.append(seconds)
            self.now += seconds
            if len(waits) == 5:
                self.prs[link]["checks"], self.greened = GREEN, self.now
            if len(self.opened) == 2:
                raise StopIteration

        self.engine.wait = wait
        with contextlib.redirect_stdout(io.StringIO()), contextlib.suppress(StopIteration), mock.patch.object(merge_soon, "config", self.cfg), mock.patch.object(merge_soon.schedule, "show", lambda: "on"), mock.patch.object(merge_soon, "on_its_own"), mock.patch.object(merge_soon, "try_pairs"), mock.patch.object(merge_soon, "code_commit", lambda: merge_soon.STARTED):
            merge_soon.merge_soon(self.engine, self.cfg(), ["merge-soon"], lambda work: work())
        self.assertEqual((self.prs[link]["state"], self.titles()), ("MERGED", ["#1 and #2", "#3 and #4"]))
        self.assertLessEqual(self.now - self.greened, 60)

    def test_the_next_trial_waits_for_no_ci_on_the_base_where_the_trial_pr_proves_it(self):
        self.begin()
        self.add(3), self.add(4)
        self.tip = RUNNING
        with mock.patch("workshop.merging.proven.of_tip", return_value="proven"):
            self.green()
        self.assertEqual(self.titles(), ["#1 and #2", "#3 and #4"])

    def test_prs_that_wait_for_the_base_get_no_update_and_start_a_trial_once_it_passes(self):
        self.tip = RUNNING
        self.add(1), self.add(2)
        self.move_main()
        self.tick()
        self.assertEqual((self.updated, self.opened, self.merged), ([], [], []))
        self.assertEqual(list(merge_soon.waiting(self.engine)), [url(1)])
        self.tip = GREEN
        self.tick()
        self.assertEqual(self.titles(), ["#1 and #2"])

    def test_no_order_of_events_gives_two_merges_at_once_or_a_merge_ci_did_not_test(self):
        """Invariants: nothing merges on a trial unless its head, the base and each PR are what CI tested, and no other merge runs beside it."""
        chance, seen = random.Random(1745), set()
        for number in range(25):
            self.doCleanups()
            self.setUp()
            real, tested, ran = self.tools.merge, {}, self.create

            def opened(*args, **how):
                link = ran(*args, **how)
                tested[link] = git(self.git.origin, "rev-parse", "main"), {pr: at["head"] for pr, at in self.prs.items()}
                return link

            def merges(pr, admin, sha, subject=""):
                trial = merge_together.load(self.engine.store).get("repo", {}).get("trial") or {}
                self.assertEqual(trial.get("pr", pr), pr, "another merge beside a trial")
                if subject:
                    seen.add("trial")
                    main, heads = tested[pr]
                    self.assertEqual((git(self.git.origin, "rev-parse", "main"), self.prs[pr]["checks"]), (main, GREEN))
                    self.assertEqual({one: self.prs[one]["head"] for one in trial["heads"]}, {one: heads[one] for one in trial["heads"]})
                else:
                    seen.add("single")
                real(pr, admin, sha, subject)

            self.tools.create_pr, self.tools.merge = opened, merges
            self.never.pop("mark_draft")  # a go that ends puts its PR back
            self.tools.mark_draft = lambda work, pr: self.prs[pr].update(draft=True)
            steps = []
            for _ in range(25):
                numbers = [int(pr.rsplit("/", 1)[-1]) for pr, at in self.prs.items() if at["state"] == "OPEN" and "/9" not in pr]
                what = chance.choice(("tick", "tick", "tick", "ci", "ci", "add", "add", "go", "principal", "cancel", "push", "red", "main", "thread"))
                one = chance.choice(numbers) if numbers else 0
                steps.append((what, one))
                self.now += chance.choice((20, 100, 700))
                before = len(self.merged)
                with contextlib.suppress(ToolError), contextlib.redirect_stdout(io.StringIO()), mock.patch("workshop.merging.on_its_own"):
                    if what == "tick":
                        self.tick()
                    elif what in ("ci", "red"):
                        for pr, at in self.prs.items():
                            at["checks"] = FAILED if what == "red" and pr == (self.opened or [[""]])[-1][0] else GREEN
                    elif what == "add" and len(self.prs) - len(self.opened) < 8:
                        self.add(len(self.prs) - len(self.opened) + 1)
                    elif what == "main" and chance.random() < 0.3:
                        self.move_main()
                    elif one and what == "go":
                        self.go(one)
                    elif one and what == "principal":
                        merge(self.engine, self.cfg(), url(one))
                    elif one and what == "cancel":
                        cancel(self.engine, self.cfg(), url(one))
                        seen.add("cancel")
                    elif one and what == "push" and chance.random() < 0.3:
                        self.push(one, f"{number} {len(steps)}\n")
                    elif one and what == "thread":
                        self.prs[url(one)]["threads"] = chance.choice((0, 0, 1))
                trial = merge_together.load(self.engine.store).get("repo", {}).get("trial")
                with self.subTest(number=number, steps=steps):
                    self.assertLessEqual(len([pr for pr, *_ in self.opened if self.prs[pr]["state"] == "OPEN"]), 1)
                    if trial:
                        self.assertEqual([url for url, entry in self.saved().items() if entry.get("tick") and not entry.get("aside")], [], "a merge of the tick waits beside a trial")
                    if what != "tick" and trial:
                        self.assertEqual(len(self.merged), before)
            logged = [event["pr"] for event in self.kinds("merged_by_tick")]
            self.assertEqual(len(logged), len(set(logged)))
        self.assertEqual(seen, {"trial", "single", "cancel"})


class Minutes(unittest.TestCase):
    def log(self, *events):
        return [{"repo": "a", "key": "", "type": kind, "at": utc(at)} | fields for kind, at, fields in events]

    def merged(self, key, at):
        return ("merged", at, {"key": key, "merged_at": at})

    def ended(self, key, at):
        return ("finished", at, {"key": key, "pr": f"u{key}"})

    def test_a_trial_shares_its_time_and_one_that_was_not_in_line_does_not_count(self):
        week = 1767571200  # Monday 5 January 2026
        minute = lambda n: week + n * 60
        ready = [self.ended(key, minute(0)) for key in "123456"]
        trial = ("merge_trial", minute(41), {"key": "merge", "result": "passed", "prs": ["u3", "u4", "u5", "u6"]})
        events = self.log(
            *ready, self.merged("1", minute(1)), self.merged("2", minute(21)), trial, *(self.merged(key, minute(41)) for key in "3456"),
            self.ended("7", minute(50)), self.merged("7", minute(60)),  # its run ended after the merge before it
            self.ended("8", minute(55)), self.merged("8", minute(40)),  # the clock moved back
            self.ended("9", minute(30)), self.merged("9", minute(50) + 7 * 86400),
        )
        found = merge_together.stats_figures(events)["merge_minutes"]
        self.assertEqual(found["2026-01-05"], {"median_minutes": 5.0, "merges": 5})
        self.assertEqual(list(found), ["2026-01-05", "2026-01-12"])
        self.assertEqual(merge_together.stats_lines(events)[:2], ["Minutes for each merge with PRs in line, by week:", "  2026-01-05: median 5.0 (5 merges)"])
        self.assertEqual((merge_together.stats_lines([]), merge_together.stats_figures([])), ([], {"merge_minutes": {}}))

    def test_prs_their_trial_left_open_each_count_alone_and_a_slow_answer_of_github_does_not(self):
        week = 1767571200  # Monday 5 January 2026
        minute = lambda n: week + n * 60
        trial = ("merge_trial", minute(21), {"key": "merge", "result": "passed", "prs": ["u2", "u3", "u4", "u5"]})
        for third, median in ((30, 15.0), (31, 20.0)):
            events = self.log(*[self.ended(key, minute(0)) for key in "12345"], self.merged("1", minute(1)), trial, self.merged("2", minute(21)), self.merged("3", minute(third)), self.merged("4", minute(71)), self.merged("5", minute(91)))
            with self.subTest(third=third):
                self.assertEqual(merge_together.merge_minutes(events), {"2026-01-05": {"median_minutes": median, "merges": 4}})


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(kind(name) for kind in (Merges, Limit, OwnRules, SameRules, Apart, Orders, Gos, Beside, Minutes) for name in vars(kind) if name.startswith("test_"))


if __name__ == "__main__":
    unittest.main()

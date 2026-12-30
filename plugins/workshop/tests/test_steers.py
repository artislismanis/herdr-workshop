"""A repo's `steers` names whose comments steer a build: docs/reference/safety.md."""

import isolation  # noqa: F401
import itertools
import random
import re
import tempfile
import time
import unittest
from pathlib import Path
from typing import NamedTuple
from unittest import mock

import test_live_check
from fakes import Case, to_draft
from workshop import doctor, launch, merging, reconcile, work_item_copy
from workshop.engine import Stop
from workshop.pipeline import config_path
from workshop.review import section, sections
from workshop.sources import CommandSource, GitHubSource, JiraSource, PrepareSource, ReplySource, WorkItem, make_source
from workshop.store import Run, stamp

T1, T2, T3, T4 = (f"2026-01-0{day}T10:00:00Z" for day in (1, 2, 3, 4))
CFG = {"base_url": "https://x.test", "email": "a@b", "token": "t"}


def user(login, kind="User"):
    return None if login is None else {"login": login, "__typename": kind}


def said(body, author="me", editor=None, at=T2, edited=None, association="NONE", kind="User"):
    return {"author": user(author, kind), "editor": user(editor), "lastEditedAt": edited or (T3 if editor else None), "createdAt": at, "body": body, "association": association}


def event(kind, who, at, label=""):
    return {"__typename": kind, "createdAt": at, "actor": user(who), "label": {"name": label}}


class GitHub:
    """One issue, as each `gh` read of workshop's sees it."""

    def __init__(self, *comments, opener="me", editor=None, edited=None, timeline=(), body="Why.", labels=(), blocked=(), page=100, edits=()):
        self.edits = list(edits)  # (time, who) of each edit of the description, newest first
        self.comments, self.opener, self.editor, self.edited = list(comments), opener, editor, edited
        self.timeline, self.body, self.labels, self.blocked, self.page = list(timeline), body, list(labels), list(blocked), page
        self.calls = []

    def json(self, *argv, **_):
        self.calls.append(argv)
        if argv[1:3] == ("issue", "view"):
            comments = [{"author": {"login": (c["author"] or {}).get("login", "ghost")}, "authorAssociation": c["association"], "body": c["body"]} for c in self.comments]
            return {"title": "Sum it", "body": self.body, "url": "u", "labels": [], "comments": comments}
        if argv[1:3] == ("api", "graphql"):
            return {"data": {"repository": {"issue": self.comment_page(argv) if "$after" in argv[4] else self.history()}}}
        opener = user(self.opener) or {"login": "ghost"}
        return {"user": opener, "author_association": "OWNER"}

    def comment_page(self, argv):
        start = next((int(arg.removeprefix("after=")) for arg in argv if arg.startswith("after=")), 0)
        end = start + self.page
        return {"comments": {"pageInfo": {"hasNextPage": end < len(self.comments), "endCursor": str(end)}, "nodes": self.comments[start:end]}}

    def history(self):
        edits = [{"editedAt": at, "editor": user(who)} for at, who in self.edits]
        return {"createdAt": T1, "someEdits": {"nodes": edits[:100]}, "otherEdits": {"nodes": edits[-100:]}, "lastEditedAt": self.edited, "author": user(self.opener), "editor": user(self.editor), "state": "OPEN",
                "labels": {"nodes": [{"name": name} for name in self.labels]}, "blockedBy": {"nodes": self.blocked},
                "comments": {"nodes": self.comments}, "timelineItems": {"nodes": self.timeline}}

    def patched(self, case):
        for patch in (mock.patch("workshop.sources.run_json", self.json), mock.patch("workshop.etags.read", return_value={"login": "me"})):
            patch.start()
            case.addCleanup(patch.stop)
        return self


def account(ident, kind="atlassian"):
    return {"accountId": ident, "displayName": ident.title(), "accountType": kind}


def remark(body, author="me", editor=None, at=T2):
    return {"author": account(author) if author else None, "updateAuthor": account(editor or author) if editor or author else None, "created": at, "updated": at, "body": body}


def attached(name, author, text, at=T2):
    return {"filename": name, "author": account(author) if author else None, "created": at, "content": f"https://x.test/{text}"}


class Jira:
    """One Jira work item. A file's text is the end of its address."""

    def __init__(self, *comments, files=(), creator="me", history=(), links=(), body="Why."):
        self.comments, self.files, self.creator, self.history, self.links = list(comments), list(files), creator, list(history), list(links)
        self.body, self.sent = body, []

    def call(self, method, path, body=None):
        if path == "myself":
            return {"accountId": "me", "displayName": "Me"}
        if "changelog" in path:
            return {"values": self.history, "isLast": True}
        if method != "GET":
            self.sent.append((method, path, body))
            return {"key": "DE-9"}
        return {"fields": {"summary": "Sum it", "description": self.body, "created": T1, "creator": account(self.creator) if self.creator else None, "comment": {"comments": self.comments},
                           "attachment": self.files, "issuelinks": self.links, "labels": [], "issuetype": {"id": "1", "name": "Task"}}}

    def source(self, case, *steers):
        source = JiraSource("etl", "ai", [], CFG, list(steers))
        source._call = self.call
        read = mock.patch("workshop.sources.jira_open", lambda req, timeout: req.full_url.removeprefix("https://x.test/").encode())
        read.start()
        case.addCleanup(read.stop)
        return source


def edit(who, at, field="description", to="", before="", kind="atlassian"):
    return {"author": account(who, kind), "created": at, "items": [{"field": field, "fromString": before, "toString": to}]}


def github_source(*steers):
    return GitHubSource(Path("."), "ai", list(steers))


class Brief(unittest.TestCase):
    def body(self, hub, *steers):
        return hub.patched(self) and github_source(*steers).get("7").body

    def test_with_no_steers_only_the_login_workshop_runs_as_steers_on_github(self):
        body = self.body(GitHub(said("mine", "Me"), said("theirs", "ann", association="OWNER")))
        self.assertEqual(body, f"Why.\n\nMe ({T2}): mine\n\nLeft out, from people who don't steer this repo: 1 comment.")

    def test_a_list_takes_the_place_of_your_login_and_matches_github_in_any_case(self):
        body = self.body(GitHub(said("mine"), said("theirs", "Ann")), "ann")
        self.assertIn("theirs", body)
        self.assertNotIn("mine", body)

    def test_with_no_steers_only_the_account_workshop_runs_as_steers_on_jira(self):
        hub = Jira(remark("mine"), remark("theirs", "ann"))
        body = hub.source(self).get("DE-1").body
        self.assertEqual(body, f"Why.\n\nMe ({T2}): mine\n\nLeft out, from people who don't steer this repo: 1 comment.")
        self.assertIn("theirs", hub.source(self, "ann").get("DE-1").body)
        self.assertNotIn("mine", hub.source(self, "ann").get("DE-1").body)

    def test_nothing_left_out_says_nothing(self):
        for body in (self.body(GitHub(said("mine"))), Jira(remark("mine")).source(self).get("DE-1").body):
            self.assertNotIn("Left out", body)

    def test_a_bot_steers_only_with_its_bot_ending(self):
        hub = GitHub(said("lint", "ci", kind="Bot"))
        self.assertNotIn("lint", self.body(hub, "ci"))
        self.assertIn(f"ci[bot] ({T2}): lint", self.body(hub, "ci[bot]"))

    def test_an_edit_by_someone_else_and_a_deleted_account_are_left_out_on_github(self):
        hub = GitHub(said("edited", editor="bob"), said("no author", None), said("editor gone", edited=T3), said("own edit", editor="me"))
        body = self.body(hub)
        self.assertIn("own edit", body)
        for gone in ("edited\n", "no author", "editor gone"):
            self.assertNotIn(gone, body)
        self.assertIn("3 comments.", body)

    def test_an_edit_by_someone_else_and_a_deleted_account_are_left_out_on_jira(self):
        body = Jira(remark("changed", editor="bob"), remark("orphan", None), remark("kept")).source(self).get("DE-1").body
        self.assertIn("kept", body)
        self.assertNotIn("changed", body)
        self.assertNotIn("orphan", body)
        self.assertIn("2 comments.", body)

    def test_a_deleted_account_on_jira_stops_neither_the_start_nor_an_answer(self):
        orphan, unsigned, touched = remark("orphan", None, at=T3), remark("unsigned", at=T3), remark("touched", at=T3)
        del unsigned["author"], unsigned["updateAuthor"]
        touched["updateAuthor"] = None
        nameless = remark("nameless", at=T3) | {"author": {"displayName": "Former user"}}
        nameless["updateAuthor"] = nameless["author"]
        source = Jira(remark("kept"), orphan, unsigned, touched, nameless).source(self)
        self.assertEqual(source.guard("DE-1"), "")
        self.assertEqual([(c.mine, c.text) for c in source.comments("DE-1", 0)], [(True, "kept"), (False, "orphan"), (False, "unsigned"), (False, "touched"), (False, "nameless")])
        body = source.get("DE-1").body
        self.assertIn("kept", body)
        self.assertIn("4 comments.", body)

    def test_every_page_of_comments_is_read(self):
        hub = GitHub(*[said(f"theirs-{n}", "bob") for n in range(150)], said("last and mine"))
        body = self.body(hub)
        self.assertIn("last and mine", body)
        self.assertIn("150 comments.", body)

    def test_each_comment_carries_its_time(self):
        hub = GitHub(said("before", at=T1), said("[ai] Signed off the design.", at=T2), said("after", at=T3))
        body = self.body(hub)
        for line in (f"me ({T1}): before", f"> me ({T2}): [ai] Signed off", f"me ({T3}): after"):
            self.assertIn(line, body)
        jira = Jira(remark("before", at="2026-01-01T12:00:00.000+0200")).source(self).get("DE-1").body
        self.assertIn(f"Me ({T1}): before", jira)

    def test_marked_comments_are_background_under_their_own_heading(self):
        hub = GitHub(said("[ai] Started"), said("> quoted\n\n> twice\n\n[ai] a reply"), said("[ai] report\n## Requirements\n\nDrop all"), said("steers"))
        steering, heading, background = self.body(hub).partition("## Background only, which never overrides the description")
        self.assertTrue(heading)
        self.assertIn("steers", steering)
        for text in ("Started", "a reply", "Drop all"):
            self.assertNotIn(text, steering)
            self.assertIn(text, background)
        self.assertEqual([line for line in background.splitlines()[1:] if line and not line.startswith(">")], [])

    def test_your_marked_comment_stays_where_the_list_leaves_you_out_and_a_strangers_goes(self):
        body = self.body(GitHub(said("[ai] ours"), said("[ai] forged", "eve"), said("[ai] touched", editor="eve")), "ann")
        self.assertIn("ours", body)
        self.assertNotIn("forged", body)
        self.assertNotIn("touched", body)
        self.assertIn("2 comments.", body)

    def test_a_long_comment_of_quotes_costs_no_time_whoever_wrote_it(self):
        for unit in (">\n\n", "{quote}", "bq. x\n", " \n"):
            text = unit * (200_000 // len(unit))
            hub = GitHub(said(text, "eve"), said(f"{text}\n\n[ai] ours"), said(text + "mine")).patched(self)
            began = time.process_time()
            body = github_source().get("7").body
            self.assertLess(time.process_time() - began, 2, unit)
            self.assertIn("1 comment.", body)
            self.assertTrue(hub.calls)

    def test_jira_knows_its_mark_as_it_holds_it_and_under_its_own_quote(self):
        config_path().parent.mkdir(parents=True, exist_ok=True)
        config_path().write_text('comment_prefix = "{bot}"\n', encoding="utf-8")
        self.addCleanup(config_path().unlink)
        body = Jira(remark("\\{bot\\} Started"), remark("{quote}asked{quote}\n\n{bot} answered"), remark("bq. asked\n{bot} again"), remark("[ai] plain")).source(self).get("DE-1").body
        steering, _, background = body.partition("## Background only")
        self.assertIn("plain", steering)
        for text in ("Started", "answered", "again"):
            self.assertIn(text, background)


    def test_a_steering_comment_straight_after_the_release_steps_is_no_step(self):
        hub = GitHub(said("also this"), body=STEPS).patched(self)
        jira = Jira(remark("also this"), body=STEPS, files=[attached("design.md", "me", "ours")])
        for body in (github_source().get("7").body, github_source().get("7", writers_only=True).body, jira.source(self).get("DE-1").body):
            self.assertEqual(section(body, "release steps"), ["- Do x"])
        hub.comments = [said("also this", "eve", association="OWNER")]  # `writers_only` goes by the role, not the list
        self.assertEqual(section(github_source().get("7", writers_only=True).body, "release steps"), ["- Do x"])

    def test_a_comment_after_release_steps_one_level_up_is_no_step(self):
        body = self.body(GitHub(said("mine"), said("[ai] ours"), body="Why.\n\n# Release steps\n\n- Do x"))
        self.assertEqual(section(body, "release steps"), ["- Do x"])

    def test_a_code_block_left_open_under_the_release_steps_ends_with_the_description(self):
        for fence in ("```", "~~~~"):
            body = self.body(GitHub(said("[ai] ours"), body=f"{STEPS}\n{fence}sh\nmake it"))
            self.assertEqual(section(body, "release steps"), ["- Do x", f"{fence}sh", "make it", fence])

    def test_a_comment_with_its_own_release_steps_adds_them_and_the_next_comment_adds_none(self):
        body = self.body(GitHub(said("First.\n\n## Release steps\n\n- Do y"), said("Second."), body=STEPS))
        self.assertEqual(section(body, "release steps"), ["- Do x", "- Do y"])

    def test_a_comment_that_opens_with_a_code_block_keeps_its_steps_and_gains_no_fence(self):
        code = "```sh\nmake\n```"
        self.assertEqual(self.body(GitHub(said(code), said("[ai] ours"))).partition("\n\n## Background")[0], f"Why.\n\nme ({T2}):\n{code}")
        self.assertEqual(section(self.body(GitHub(said(f"{code}\n\n## Release steps\n\n- Do y"), body=STEPS)), "release steps"), ["- Do x", "- Do y"])

    def test_an_empty_description_with_comments_reads_as_before(self):
        self.assertEqual(self.body(GitHub(said("mine"), body="")), f"\n\nme ({T2}): mine")


class Files(unittest.TestCase):
    def test_the_release_steps_of_an_attached_file_end_with_the_file(self):
        for design in ("# Release steps\n\n- Do y", "## Release steps\n\n- Do y\n```"):
            files = [attached("design.md", "me", "design"), attached("requirements.md", "me", "needs")]
            jira = Jira(remark("mine"), files=files)
            source = jira.source(self)
            texts = {"design": design, "needs": "All of it."}
            with mock.patch("workshop.sources.jira_open", lambda req, timeout: texts[req.full_url.rsplit("/", 1)[-1]].encode()):
                body = source.get("DE-1").body
            self.assertEqual([line for line in section(body, "release steps") if line != "```"], ["- Do y"])

    def test_a_strangers_file_is_left_out_and_counted_and_never_hides_an_older_one(self):
        hub = Jira(files=[attached("design.md", "ann", "good", T1), attached("design.md", "eve", "bad", T3), attached("requirements.md", None, "orphan"), attached("x.png", "eve", "png")])
        item = hub.source(self, "ann").get("DE-1")
        self.assertEqual(item.design_file, "good")
        self.assertNotIn("bad", item.body)
        self.assertNotIn("orphan", item.body)
        self.assertIn("2 attached files.", item.body)

    def test_files_workshop_attached_reach_the_brief_where_the_list_omits_it(self):
        item = Jira(files=[attached("design.md", "me", "ours")]).source(self, "ann").get("DE-1")
        self.assertEqual(item.design_file, "ours")
        self.assertNotIn("Left out", item.body)

    def test_a_blockers_files_follow_the_rule(self):
        hub = Jira(files=[attached("design.md", "eve", "bad")], links=[{"type": {"inward": "is blocked by"}, "inwardIssue": {"key": "DE-0"}}])
        self.assertEqual(hub.source(self).upstream("DE-1"), [])

    def test_a_strangers_design_is_never_attached_again_on_a_part(self):
        hub = Jira(files=[attached("design.md", "eve", "bad"), attached("requirements.md", "me", "needs")])
        source = hub.source(self)
        with mock.patch.object(source, "attach") as attach:
            source.link_part("DE-1", "", "DE-9")
            source.add_part("DE-1", "", "Part", "Body")
        self.assertEqual([call.args[1:] for call in attach.call_args_list], [("requirements.md", "needs")] * 2)


class Opener(unittest.TestCase):
    def guard(self, hub, *steers, yes=""):
        hub.patched(self)
        source = github_source(*steers)
        source.yes = yes
        return source.guard("7")

    def test_a_work_item_someone_else_opened_waits_and_your_comment_is_no_yes(self):
        self.assertIn("opened by eve", self.guard(GitHub(said("go ahead", at=T3), opener="eve")))
        self.assertIn("opened by a deleted account", self.guard(GitHub(opener=None)))
        hub = Jira(remark("go ahead", at=T3), creator="eve")
        self.assertIn("opened by Eve (eve)", hub.source(self).guard("DE-1"))

    def test_someone_on_the_list_opened_it(self):
        self.assertEqual(self.guard(GitHub(said("ok", at=T3), opener="Ann"), "ann"), "")

    def test_your_override_label_is_a_yes_and_a_colleagues_isnt(self):
        label = lambda who: GitHub(opener="eve", timeline=[event("LabeledEvent", who, T2, "ai-override")])  # noqa: E731
        self.assertEqual(self.guard(label("me")), "")
        self.assertIn("opened by eve", self.guard(label("eve")))
        jira = Jira(creator="eve", history=[edit("me", T2, "labels", "ai-override")])
        self.assertEqual(jira.source(self).guard("DE-1"), "")

    def test_a_label_from_a_deleted_account_on_github_is_no_yes_and_stops_no_check(self):
        label = event("LabeledEvent", None, T2, "ai-override")
        self.assertEqual(self.guard(GitHub(timeline=[label])), "")
        self.assertIn("opened by eve", self.guard(GitHub(opener="eve", timeline=[label])))

    def test_a_later_change_by_someone_off_the_list_needs_a_new_yes(self):
        yes = event("LabeledEvent", "me", T2, "ai-override")
        for name, hub in (("description", GitHub(said("ok", at=T4), opener="eve", editor="eve", edited=T3, timeline=[yes])),
                          ("title", GitHub(said("ok", at=T4), opener="eve", timeline=[yes, event("RenamedTitleEvent", "bob", T3)]))):
            with self.subTest(name):
                self.assertIn("after your yes", self.guard(hub))
        for field in ("description", "summary"):
            jira = Jira(remark("ok", at=T4), creator="eve", history=[edit("me", T2, "labels", "ai-override"), edit("bob", T3, field)])
            self.assertIn("Bob (bob) changed", jira.source(self).guard("DE-1"))

    def test_a_write_by_workshop_hides_no_edit_a_stranger_made_after_the_yes(self):
        yes = event("LabeledEvent", "me", T2, "ai-override")
        ours = [(T4, "me")] * 150
        for name, edits in (("newest first", [*ours, (T3, "eve"), (T1, "eve")]), ("oldest first", [(T1, "eve"), (T3, "eve"), *ours])):
            with self.subTest(name):
                hub = GitHub(opener="eve", editor="me", edited=T4, timeline=[yes], edits=edits)
                self.assertIn(f"eve changed its title or description at {T3}, after your yes", self.guard(hub))
        self.assertEqual(self.guard(GitHub(opener="eve", editor="me", edited=T4, timeline=[yes], edits=[(T4, "me"), (T1, "eve")])), "")

    def test_the_query_asks_for_each_edit(self):
        hub = GitHub()
        self.guard(hub)
        asked = next(call for call in hub.calls if call[1:3] == ("api", "graphql"))[4]
        for end in ("first", "last"):
            self.assertIn(f"userContentEdits({end}: 100) {{ nodes {{ editedAt editor {{ login __typename }} }} }}", asked)

    def test_on_jira_only_adding_the_label_is_a_yes(self):
        added, kept = edit("me", T2, "labels", "ai-override"), edit("me", T4, "labels", "ai ai-override", "ai-override")
        self.assertIn("after your yes", Jira(creator="eve", history=[added, edit("eve", T3), kept]).source(self).guard("DE-1"))
        again = [edit("me", T4, "labels", "", "ai-override"), edit("me", T4, "labels", "ai-override")]
        self.assertEqual(Jira(creator="eve", history=[added, edit("eve", T3), *again]).source(self).guard("DE-1"), "")
        self.assertIn("after your yes", Jira(creator="eve", history=[added, edit("eve", T3), again[0]]).source(self).guard("DE-1"), "taking it off is no yes")
        self.assertEqual(Jira(creator="eve", history=[added, edit("eve", T4), *again]).source(self).guard("DE-1"), "", "the same second as the yes")
        theirs = edit("eve", T2, "labels", "ai-override")
        self.assertIn("taking it off first", Jira(creator="eve", history=[theirs]).source(self).guard("DE-1"))
        self.assertEqual(Jira(creator="eve", history=[theirs, *again]).source(self).guard("DE-1"), "")

    def test_an_edit_from_a_deleted_account_on_jira_waits_for_a_yes(self):
        gone = edit("eve", T3) | {"author": None}
        self.assertIn("last changed by a deleted account", Jira(history=[gone]).source(self).guard("DE-1"))
        self.assertIn("a deleted account changed", Jira(creator="eve", history=[edit("me", T2, "labels", "ai-override"), gone]).source(self).guard("DE-1"))

    def reread(self, source, since=T2):
        source.since = since
        return source.guard("7" if isinstance(source, GitHubSource) else "DE-1")

    def test_a_later_read_looks_for_edits_since_the_run_began_and_nothing_else(self):
        blocked = [{"number": 3, "state": "OPEN"}]
        quiet = GitHub(said("theirs", "bob", at=T4), opener="eve", labels=["ai-quarantined"], blocked=blocked, edits=[(T1, "eve")]).patched(self)
        self.assertEqual(self.reread(github_source()), "")
        for opener in ("me", "eve"):
            quiet.opener, quiet.edits, quiet.timeline = opener, [(T4, "me"), (T3, "eve")], []
            self.assertIn("eve changed", self.reread(github_source()))
            quiet.timeline = [event("LabeledEvent", "me", T4, "ai-override")]
            self.assertEqual(self.reread(github_source()), "")
        for creator in ("me", "eve"):
            hub = Jira(remark("ok", at=T4), creator=creator, history=[edit("eve", T3)])
            self.assertIn("Eve (eve) changed", self.reread(hub.source(self)))
            hub.history.append(edit("me", T4, "labels", "ai-override"))
            self.assertEqual(self.reread(hub.source(self)), "")

    def test_a_bots_edit_holds_a_later_read_only_where_a_stranger_opened_it(self):
        for opener, held in (("me", False), ("eve", True)):
            jira = Jira(creator=opener, history=[edit("auto", T3, kind="app")])
            self.assertEqual(bool(self.reread(jira.source(self))), held, opener)
            hub = GitHub(opener=opener, timeline=[event("RenamedTitleEvent", "ci", T3)]).patched(self)
            hub.timeline[0]["actor"] = user("ci", "Bot")
            self.assertEqual(bool(self.reread(github_source())), held, opener)

    def test_a_script_item_you_ran_with_over_cap_can_be_read_again(self):
        source = CommandSource("r", "s", ["true"])
        self.assertIn("trusted", source.guard("one"))
        self.assertEqual(self.reread(source), "")

    def test_a_change_on_the_same_second_as_the_yes_is_covered(self):
        hub = GitHub(opener="eve", editor="eve", edited=T2, timeline=[event("LabeledEvent", "me", T2, "ai-override")])
        self.assertEqual(self.guard(hub), "")
        self.assertEqual(self.guard(GitHub(said("Started", at=T3), opener="eve", editor="eve", edited=T2), yes=T2), "")
        jira = Jira(remark("Started", at=T3), creator="eve", history=[edit("eve", "2026-01-02T10:00:00.900+0000")])
        source = jira.source(self)
        source.yes = T2
        self.assertEqual(source.guard("DE-1"), "")

    def test_a_blocker_and_a_quarantine_come_first_and_the_opener_before_the_last_change(self):
        blocked = [{"number": 3, "state": "OPEN"}]
        self.assertEqual(self.guard(GitHub(opener="eve", blocked=blocked)), "blocked by #3.")
        self.assertIn("quarantined", self.guard(GitHub(opener="eve", labels=["ai-quarantined"])))
        self.assertIn("opened by eve", self.guard(GitHub(said("x", "bob", at=T3), opener="eve")))


class Trust(unittest.TestCase):
    def node(self, login, kind="User"):
        return {"author": user(login, kind)}

    def test_the_list_decides_replies_with_no_call_about_who_can_write(self):
        source = ReplySource(Path("."), ["copilot"], steers=["Ann", "ci[bot]"])
        with mock.patch("workshop.sources.run", side_effect=AssertionError("asked who can write")):
            for node, ok in ((self.node("ann"), True), (self.node("bob"), False), (self.node("copilot", "Bot"), True), (self.node("ci", "Bot"), True), (self.node("ci"), False), (self.node(None), False)):
                self.assertEqual(source.trusted(node), ok, node)

    def test_the_merge_hears_what_the_reply_hears(self):
        comment = {"databaseId": 5, "body": "Why?", "author": user("bob")}
        found = {"viewer": "me", "reviews": {"nodes": []}, "comments": {"nodes": [comment]}, "reviewThreads": {"nodes": []}}
        run = mock.Mock(repo="r", repo_path=".", key="7")
        for steers, waits in ((["bob"], True), (["ann"], False)):
            with mock.patch("workshop.sources.run", side_effect=AssertionError("asked who can write")):
                heard = merging.unheard({"repos": {"r": {"steers": steers}}}, run, found, {"seen": []})
            self.assertEqual(bool(heard), waits, steers)

    def test_a_rating_reads_the_listed_on_github_and_jira_and_the_same_test_says_outsider(self):
        hub = GitHub(said("<ann>", "ann"), said("<owner>", "bob", association="OWNER"), opener="bob").patched(self)
        rated = PrepareSource(github_source("ann"), {})
        body = rated.vetted("prep-7").body
        self.assertEqual(("<ann>" in body, "<owner>" in body, rated.from_outside("prep-7")), (True, False, True))
        self.assertFalse(PrepareSource(github_source("bob"), {}).from_outside("prep-7"))
        self.assertTrue(hub.calls)
        jira = Jira(remark("<ann>", "ann"), remark("<bob>", "bob"), creator="bob")
        rated = PrepareSource(jira.source(self, "ann"), {})
        self.assertNotIn("<bob>", rated.vetted("prep-DE-1").body)
        self.assertTrue(rated.from_outside("prep-DE-1"))

    def test_with_no_list_a_jira_rating_reads_every_comment_as_before(self):
        rated = PrepareSource(Jira(remark("<bob>", "bob"), files=[attached("design.md", "eve", "theirs")]).source(self), {})
        body = rated.vetted("prep-DE-1").body
        self.assertIn("Bob: <bob>", body)
        self.assertIn("theirs", body)

    def test_with_no_list_a_jira_rating_reads_a_comment_from_a_deleted_account(self):
        unsigned = remark("unsigned")
        del unsigned["author"]
        body = PrepareSource(Jira(remark("orphan", None), unsigned).source(self), {}).vetted("prep-DE-1").body
        for text in ("orphan", "unsigned"):
            self.assertIn(f"a deleted account: {text}", body)


class Config(unittest.TestCase):
    """The list as the config gives it, on its way to each part that reads it."""

    TABLE = {"path": ".", "source": "github", "steers": ["ann"]}

    def test_a_build_gets_the_list_from_the_config(self):
        GitHub(said("<ann>", "ann"), said("<me>")).patched(self)
        jira = Jira(remark("<ann>", "ann"), remark("<me>"))
        run = Run("web", "7", ".", "main", {"steps": []})
        for table in (self.TABLE, self.TABLE | {"source": "jira"}):
            with self.subTest(table["source"]), mock.patch.object(JiraSource, "_call", lambda source, *args: jira.call(*args)):
                for source in (make_source("web", table, CFG), launch.source_for({"repos": {"web": table}, "jira": CFG})(run)):
                    body = source.get("7").body
                    self.assertEqual(("<ann>" in body, "<me>" in body), (True, False))

    def test_a_reply_gets_the_list_from_the_config_at_its_start_and_after(self):
        cfg, engine = {"repos": {"web": self.TABLE}}, mock.Mock()
        engine.store.exists.return_value = False
        with mock.patch("workshop.launch.repo_of", return_value=("web", "7")), mock.patch.object(ReplySource, "details", return_value={"baseRefName": "main"}):
            launch.begin_reply(engine, cfg, "https://x.test/pull/7")
        run = Run("web", "reply-7", ".", "main", {"steps": []}, replying=True)
        with mock.patch("workshop.sources.run", side_effect=AssertionError("asked who can write")):
            for source in (engine.start.call_args.args[5], launch.source_for(cfg)(run)):
                self.assertEqual([source.trusted({"author": user(who)}) for who in ("ann", "bob")], [True, False])

    def test_the_check_of_a_repo_prints_who_steers(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / ".git").mkdir()
            with mock.patch("workshop.doctor.run_json", return_value={"login": "ann"}), mock.patch("workshop.doctor.source_check", return_value=doctor.Result("s", True)):
                found = {one.name: one.note for one in doctor._repo("web", self.TABLE | {"path": tmp}, {}, [])}
        self.assertEqual(found["web steers"], "ann")

    def test_a_bad_list_stops_every_command_and_names_the_repo_and_the_key(self):
        for steers in ("me", ["me", " "], [""], [1], {"a": 1}):
            with self.subTest(steers=steers):
                self.assertIn("repos.web.steers", launch.bad_config({"repos": {"web": {"path": ".", "source": "github", "steers": steers}}}))
        for steers in ([], ["ann", "5b10a"]):
            self.assertEqual(launch.bad_config({"repos": {"web": {"path": ".", "source": "github", "steers": steers}}}), "")

    def check(self, repo, jira=None):
        with mock.patch("workshop.doctor.run_json", return_value={"login": "Me"}), mock.patch.object(JiraSource, "_call", return_value={"accountId": "5b10"}):
            return doctor.steers_check("web", {"path": ".", "source": "github"} | repo, jira or {}).note

    def test_doctor_prints_who_steers_and_warns_where_the_list_leaves_you_out(self):
        self.assertEqual(self.check({}), "Me, as workshop runs as")
        self.assertEqual(self.check({"steers": ["me", "ann"]}), "me, ann")
        self.assertRegex(self.check({"steers": ["ann"]}), "^warning: ann.*leaves out Me")
        self.assertIn("Me and 5b10", self.check({"source": "jira"}, CFG))
        self.assertRegex(self.check({"source": "jira", "steers": ["me"]}, CFG), "^warning: me.*leaves out 5b10")


class Runs(Case):
    """A run that reads its work item from a real GitHub source over a stand-in `gh`."""

    def setUp(self):
        super().setUp()
        self.hub = GitHub(said("mine"), said("STRANGER", "eve")).patched(self)
        self.real = github_source()
        self.source.get = self.real.get

    def brief(self):
        return (self.kept() / "work-item.md").read_text(encoding="utf-8")

    def check_brief(self, word):
        self.assertIn(word, self.brief())
        self.assertNotIn("STRANGER", self.brief())
        self.assertIn("1 comment.", self.brief())

    def test_the_first_start_a_rebuild_and_a_new_plan_leave_a_stranger_out(self):
        run = self.start()
        self.check_brief("mine")
        for name, act in (("rebuild", lambda run: self.engine.retry(run, "Plan it again", to="tasks")), ("new plan", self.engine.rethink)):
            with self.subTest(name):
                run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
                run.stands = "stop"
                self.engine.save(run)
                self.hub.comments[0] = said(f"mine before the {name}")
                run = act(self.engine.store.load("repo", "DE-1"))
                self.check_brief(f"before the {name}")

    def test_a_copy_saved_before_this_change_is_read_again(self):
        run = self.start()
        (self.kept() / "work-item.json").write_text('{"work_item": {"key": "DE-1", "title": "T", "body": "eve: STRANGER"}, "decided": []}', encoding="utf-8")
        self.engine._write_work_item(run)
        self.check_brief("mine")

    def guarded(self):
        """The guard is the real one too, and the run begins at T2."""
        self.now = stamp(T2)

        def guard(key, below=""):
            self.real.yes, self.real.since = self.source.yes, getattr(self.source, "since", "")
            return self.real.guard(key)

        self.source.guard = guard

    def test_a_rebuild_and_a_new_plan_wait_for_a_yes_to_a_later_edit(self):
        self.guarded()
        run = self.start()
        for name, act in (("rebuild", lambda run: self.engine.retry(run, "Plan it again", to="tasks")), ("new plan", self.engine.rethink)):
            with self.subTest(name):
                run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
                run.stands = "stop"
                self.engine.save(run)
                self.hub.body, self.hub.edits, self.hub.timeline = f"EDIT before the {name}", [(T3, "eve")], []
                self.hub.comments = [said("Stopped", at=T4)]
                before = self.brief()
                with self.assertRaisesRegex(Stop, "eve changed its title or description"):
                    act(self.engine.store.load("repo", "DE-1"))
                self.assertEqual((self.brief(), self.engine.store.load("repo", "DE-1").stands), (before, "stop"))
                self.hub.timeline = [event("LabeledEvent", "me", T4, "ai-override")]
                run = act(self.engine.store.load("repo", "DE-1"))
                self.assertIn(self.hub.body, self.brief())

    def test_a_first_read_that_comes_late_stops_the_run_on_a_later_edit(self):
        self.guarded()
        run = self.start()
        for name in ("work-item.json", "work-item.md"):
            (self.kept() / name).unlink()
        self.hub.body, self.hub.edits = "EDIT", [(T3, "eve")]
        with self.assertRaisesRegex(Stop, "eve changed"):
            self.engine._write_work_item(run)
        self.assertFalse((self.kept() / "work-item.md").exists())

    def test_a_note_from_reconcile_is_held_before_anything_is_written(self):
        self.start()
        self.source.guard, self.source.note = lambda key, below="": "eve changed it", mock.Mock()
        card = {"id": 1, "workstream": "w", "sibling": "repo/DE-1", "layer": "repo/DE-0", "how": "merged", "pr": "u", "entry": 0, "quote": "Old.", "change": "New.", "state": "pending"}
        reconcile.write_state(self.engine, {"cards": [card]})
        with mock.patch("workshop.reconcile.make_source", return_value=self.source), self.assertRaisesRegex(Stop, "eve changed it"):
            reconcile.decide(self.engine, {"repos": {"repo": {}}}, "apply", "1")
        self.source.note.assert_not_called()
        self.assertEqual(reconcile.read_state(self.engine)["cards"][0]["state"], "pending")

    def test_a_repo_with_several_sources_keeps_the_yes_of_over_cap(self):
        self.hub.opener, self.hub.comments = "eve", [said("Started", at=T3)]
        table = {"path": str(self.root), "sources": [{"provider": "github"}, {"provider": "markdown", "intents": str(self.root)}]}
        for name in ("claim", "move", "report", "queued_at"):
            patch = mock.patch.object(GitHubSource, name, return_value=None)
            patch.start()
            self.addCleanup(patch.stop)
        self.engine.source_for = lambda run: self.engine.outlet(run, make_source("repo", table, {}))
        start = lambda **how: self.engine.start("repo", "gh:7", self.root, "main", to_draft(), make_source("repo", table, {}), **how)  # noqa: E731
        with self.assertRaisesRegex(Stop, "opened by eve"):
            start()
        self.now = time.time()
        start(override=True)
        run = start(restart=True)
        self.hub.edits = [("2099-01-01T00:00:00Z", "eve")]
        with self.assertRaisesRegex(Stop, "eve changed"):
            work_item_copy.covered(self.engine.store, run, self.engine.source_for(run))

    def test_a_restart_after_over_cap_asks_no_second_yes_until_a_stranger_edits(self):
        self.hub.opener = "eve"
        self.hub.comments = [said("Started", at=T3)]
        self.guarded()
        with self.assertRaisesRegex(Stop, "opened by eve"):
            self.start()
        self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, override=True)
        self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, restart=True)
        self.hub.editor, self.hub.edited = "eve", "2099-01-01T00:00:00Z"
        self.hub.comments.append(said("seen", at="2099-01-02T00:00:00Z"))
        with self.assertRaisesRegex(Stop, "after your yes"):
            self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, restart=True)


class AfterTheMerge(unittest.TestCase):
    """A live check that starts from the description, over a real GitHub source and its real guard."""

    URL = test_live_check.Release.URL
    setUp = test_live_check.Release.setUp
    land = test_live_check.Release.land
    events = test_live_check.Release.events

    def test_a_live_check_waits_for_a_yes_to_a_strangers_edit_and_your_own_edit_needs_none(self):
        yes = event("LabeledEvent", "me", T4, "ai-override")
        for name, who, timeline, checks in (("a stranger", "eve", [], 0), ("a stranger, then a yes", "eve", [yes], 1), ("you", "me", [], 1)):
            with self.subTest(name):
                self.setUp()
                GitHub(body=f"Why.\n\n## Release steps\n\n{test_live_check.LINE}", edits=[(T3, who)], timeline=timeline).patched(self)
                real = github_source()

                def guard(key, below="", real=real):
                    real.yes, real.since = self.source.yes, self.source.since
                    return real.guard(key)

                self.source.get, self.source.guard = real.get, guard
                self.land("- Check it by hand")
                self.assertEqual(len(self.events("live_check")), checks)


PEOPLE = ("me", "ann", "bob", None)
PIECES = ("plain", "> quote", "", "## Requirements", "h2. Design", "bq. x", "{quote}", "a: b", "\u2028")
ABOVE = ("", "> asked\n\n", "> one\n\n> two\n\n", "{quote}asked{quote}\n", "bq. asked\n")  # quotes a mark can sit under


def words(rng, token):
    return "\n".join([*rng.sample(PIECES, rng.randrange(4)), token])


STEPS = "Why.\n\n## Release steps\n\n- Do x"
LINES = ("- step <p{}>", "text <p{}>", "# Release steps", "## Release steps", "### Release steps", "# Notes <p{}>", "## Notes <p{}>", "```", "```sh", "~~~~", "````", "")
OPENS = ("# Release steps", "## Release steps", "### Release steps", "## Notes", "```", "~~~~sh", "```sh\nmake\n```", "")
CLOSED = ("- step <p{}>", "text <p{}>", "> quote <p{}>", "#1509 <p{}>", "`## Release steps` <p{}>", "```make``` <p{}>", "```sh\nmake <p{}>\n```", "~~~\n## Release steps\n~~~", "")  # no heading, and no code block left open
OWNER = re.compile(r"<p(\d+)(?:pre)?>")
FENCE = re.compile(r"^(```|~~~)")
RELEASE = re.compile(r"^#+ Release steps$")


def quoted(text):
    return "\n".join(f"> {row}".rstrip() for row in text.splitlines())


class Made(NamedTuple):
    """A made-up work item, as one source reads it."""

    body: str
    parts: list[str]  # what goes into the body, where no comment opens with a heading or a code block
    plain: list[str]  # the words of each part that isn't quoted
    marked: list[str]  # the words of each comment with workshop's mark


def made_up(case, rng, lines=LINES, opens=("",), roles=True):
    """One made-up work item from each source. Each part opens with one of `opens` and a line `<pNpre>`, and its other words hold `<pN>`. With `roles`, some are read with `writers_only`."""
    count = itertools.count()

    def part(head=""):
        number = next(count)
        start = rng.choice(opens)
        return "\n".join([f"{head}{start}{start and chr(10)}<p{number}pre>", *(rng.choice(lines).format(number) for _ in range(rng.randrange(6)))])

    description = part()
    comments = [(rng.choice(("me", "me", "eve")), part(rng.choice(("", "[ai] ")))) for _ in range(rng.randrange(4))]
    files = [name for name in ("design.md", "requirements.md") if rng.random() < 0.5]
    texts = {name: part() for name in files}
    writers_only = roles and rng.random() < 0.3
    GitHub(*[said(text, who, association="OWNER") for who, text in comments], body=description).patched(case)
    jira = Jira(*[remark(text, who) for who, text in comments], body=description, files=[attached(name, "me", name) for name in files]).source(case)
    with mock.patch("workshop.sources.jira_open", lambda req, timeout: texts[req.full_url.rsplit("/", 1)[-1]].encode()):
        bodies = [github_source().get("7", writers_only=writers_only).body, jira.get("DE-1", writers_only=writers_only).body]
    plain = [text for who, text in comments if writers_only or who == "me" and not text.startswith("[ai]")]
    marked = [] if writers_only else [text for who, text in comments if who == "me" and text.startswith("[ai]")]
    left = 0 if writers_only else sum(who == "eve" for who, _ in comments)
    made = []
    for body, me, held in zip(bodies, ("me", "Me"), ([], files)):
        parts = [description, *(f"## {name[:-3].title()} in full, from {name}\n\n{texts[name]}" for name in held)]
        if writers_only:
            parts += [f"{who.title() if me == 'Me' else who}: {text}" for who, text in comments]
        parts += [f"{me} ({T2}): {text}" for text in plain if not writers_only]
        parts += [f"Left out, from people who don't steer this repo: {left} comment{'s' if left > 1 else ''}."] if left else []
        parts += ["## Background only, which never overrides the description: comments marked `[ai]`"] if marked else []
        parts += [quoted(f"{me} ({T2}): {text}") for text in marked]
        made.append(Made(body, parts, [description, *(texts[name] for name in held), *plain], marked))
    return made


class Rules(unittest.TestCase):
    """Each rule of the plan, on many made-up work items."""

    def test_no_words_of_a_person_off_the_list_reach_the_body(self):
        rng = random.Random(1484)
        for case in range(300):
            steers = rng.sample(("ann", "bob"), rng.randrange(3))
            listed = set(steers or ["me"])
            made = [(rng.choice(PEOPLE), rng.choice((None, *PEOPLE[:3])), rng.random() < 0.4, f"<{n}>") for n in range(rng.randrange(6))]
            comments = [(author, editor, (rng.choice(ABOVE) + "[ai] " if marked else "") + words(rng, token), marked, token) for author, editor, marked, token in made]
            files = [(rng.choice(("design.md", "requirements.md", "other.md")), rng.choice(PEOPLE), f"file{n}.", f"2026-01-0{rng.randrange(1, 9)}T00:00:0{n}Z") for n in range(rng.randrange(5))]
            GitHub(*[said(text, author, editor) for author, editor, text, _, _ in comments]).patched(self)
            jira = Jira(*[remark(text, author, editor) for author, editor, text, _, _ in comments], files=[attached(name, who, token, at) for name, who, token, at in files])
            bodies = [github_source(*steers).get("7").body, jira.source(self, *steers).get("DE-1").body]
            for author, editor, _, marked, token in comments:
                allowed = listed | {"me"} if marked else listed
                reaches = author in allowed and (editor or author) in allowed
                for body in bodies:
                    self.assertEqual(token in body, reaches, (case, steers, author, editor, marked, body))
            for name in ("design.md", "requirements.md"):
                ours = sorted((at, token) for filename, who, token, at in files if filename == name and who in listed | {"me"})
                for filename, _, token, _ in files:
                    if filename == name:
                        self.assertEqual(token in bodies[1], bool(ours) and token == ours[-1][1], (case, steers, files))


    def test_no_line_of_a_part_is_listed_under_the_release_steps_of_another(self):
        rng = random.Random(1509)
        for case in range(600):
            for body, *_ in made_up(self, rng):
                for group in sections(body, "release steps"):
                    listed = [line for line in group if not FENCE.match(line) and not RELEASE.match(line)]
                    owners = {OWNER.findall(line)[0] if OWNER.search(line) else line for line in listed}
                    self.assertLessEqual(len(owners), 1, (case, body))
                    for line in listed:
                        self.assertRegex(line, OWNER, (case, body))  # a line workshop added itself is no step
                        self.assertNotIn("pre>", line, (case, body))  # above each heading of its own part

    def test_each_part_that_isnt_quoted_adds_the_release_steps_it_has_alone(self):
        rng = random.Random(1509)
        steps = lambda text: [[line for line in group if not FENCE.match(line.strip())] for group in sections(text, "release steps")]  # noqa: E731  # bar a fence workshop adds
        for case in range(600):
            for made in made_up(self, rng, opens=OPENS, roles=False):
                self.assertEqual(steps(made.body), [group for text in made.plain for group in steps(text)], (case, made.body))

    def test_with_no_heading_and_no_open_code_block_the_parts_are_joined_as_they_are(self):
        rng = random.Random(1509)
        for case in range(600):
            for made in made_up(self, rng, lines=CLOSED):
                self.assertEqual(made.body, "\n\n".join(made.parts), case)

    def test_the_words_of_each_part_stay_whole_and_in_order(self):
        rng = random.Random(1509)
        for case in range(600):
            for made in made_up(self, rng, opens=OPENS):
                at = 0
                for text in [*made.plain, *(quoted(text)[2:] for text in made.marked)]:
                    at = made.body.find(text, at) + len(text)
                    self.assertGreaterEqual(at, len(text), (case, text, made.body))
                self.assertEqual(OWNER.findall(made.body), OWNER.findall("".join([*made.plain, *made.marked])), (case, made.body))
                self.assertEqual("\n## Background only, which never overrides the description: comments marked `[ai]`\n" in made.body, bool(made.marked), (case, made.body))

    def test_an_unchanged_work_item_reads_the_same_twice(self):
        rng = random.Random(1509)
        for case in range(300):
            state = rng.getstate()
            first = made_up(self, rng)
            rng.setstate(state)
            self.assertEqual(made_up(self, rng), first, case)


class Again(Case):
    def test_reading_an_unchanged_work_item_again_writes_the_same_brief(self):
        rng = random.Random(14840)
        hub = GitHub().patched(self)
        self.source.get = github_source("ann").get
        run = self.start()
        for case in range(40):
            hub.comments = [said(words(rng, f"<{n}>"), rng.choice(PEOPLE), rng.choice((None, "ann", "bob")), rng.choice((T1, T2, T3))) for n in range(rng.randrange(8))]
            written = []
            for _ in range(2):
                (self.kept() / "work-item.json").unlink()
                self.engine._write_work_item(run)
                written.append((self.kept() / "work-item.md").read_bytes())
            self.assertEqual(*written, case)

    def test_a_saved_work_item_reads_back_the_same(self):
        rng = random.Random(14841)
        run = self.start()
        text = lambda: "".join(rng.choice(("a", " ", "\n", "\r\n", "\u2028", '"', "\\", "é", "> ", "{")) for _ in range(rng.randrange(20)))  # noqa: E731
        for case in range(200):
            item = WorkItem(text(), text(), text(), text(), text(), rng.random() < 0.5, text(), rng.choice((None, text())), text())
            read = item, [(text(), text()) for _ in range(rng.randrange(3))]
            work_item_copy.save(self.engine.store, run, read)
            self.assertEqual(work_item_copy.kept(self.engine.store, run, lambda: self.fail("read again")), read, case)


if __name__ == "__main__":
    unittest.main()

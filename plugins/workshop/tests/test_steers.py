"""A repo's `steers` names whose comments steer a build: docs/reference/safety.md."""

import isolation  # noqa: F401
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fakes import Case, to_draft
from workshop import doctor, launch, merging, work_item_copy
from workshop.engine import Stop
from workshop.pipeline import config_path
from workshop.sources import GitHubSource, JiraSource, PrepareSource, ReplySource, WorkItem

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

    def __init__(self, *comments, opener="me", editor=None, edited=None, timeline=(), body="Why.", labels=(), blocked=(), page=100):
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
        return {"createdAt": T1, "lastEditedAt": self.edited, "author": user(self.opener), "editor": user(self.editor), "state": "OPEN",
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

    def __init__(self, *comments, files=(), creator="me", history=(), links=()):
        self.comments, self.files, self.creator, self.history, self.links = list(comments), list(files), creator, list(history), list(links)
        self.sent = []

    def call(self, method, path, body=None):
        if path == "myself":
            return {"accountId": "me", "displayName": "Me"}
        if "changelog" in path:
            return {"values": self.history, "isLast": True}
        if method != "GET":
            self.sent.append((method, path, body))
            return {"key": "DE-9"}
        return {"fields": {"summary": "Sum it", "description": "Why.", "created": T1, "creator": account(self.creator) if self.creator else None, "comment": {"comments": self.comments},
                           "attachment": self.files, "issuelinks": self.links, "labels": [], "issuetype": {"id": "1", "name": "Task"}}}

    def source(self, case, *steers):
        source = JiraSource("etl", "ai", [], CFG, list(steers))
        source._call = self.call
        read = mock.patch("workshop.sources.jira_open", lambda req, timeout: req.full_url.removeprefix("https://x.test/").encode())
        read.start()
        case.addCleanup(read.stop)
        return source


def edit(who, at, field="description", to=""):
    return {"author": account(who), "created": at, "items": [{"field": field, "toString": to}]}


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

    def test_jira_knows_its_mark_as_it_holds_it_and_under_its_own_quote(self):
        config_path().parent.mkdir(parents=True, exist_ok=True)
        config_path().write_text('comment_prefix = "{bot}"\n', encoding="utf-8")
        self.addCleanup(config_path().unlink)
        body = Jira(remark("\\{bot\\} Started"), remark("{quote}asked{quote}\n\n{bot} answered"), remark("bq. asked\n{bot} again"), remark("[ai] plain")).source(self).get("DE-1").body
        steering, _, background = body.partition("## Background only")
        self.assertIn("plain", steering)
        for text in ("Started", "answered", "again"):
            self.assertIn(text, background)


class Files(unittest.TestCase):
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

    def test_a_later_change_by_someone_off_the_list_needs_a_new_yes(self):
        yes = event("LabeledEvent", "me", T2, "ai-override")
        for name, hub in (("description", GitHub(said("ok", at=T4), opener="eve", editor="eve", edited=T3, timeline=[yes])),
                          ("title", GitHub(said("ok", at=T4), opener="eve", timeline=[yes, event("RenamedTitleEvent", "bob", T3)]))):
            with self.subTest(name):
                self.assertIn("after your yes", self.guard(hub))
        for field in ("description", "summary"):
            jira = Jira(remark("ok", at=T4), creator="eve", history=[edit("me", T2, "labels", "ai-override"), edit("bob", T3, field)])
            self.assertIn("Bob (bob) changed", jira.source(self).guard("DE-1"))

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


class Config(unittest.TestCase):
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

    def test_a_restart_after_over_cap_asks_no_second_yes_until_a_stranger_edits(self):
        self.hub.opener = "eve"
        self.hub.comments = [said("Started", at=T3)]
        self.source.guard = lambda key, below="": setattr(self.real, "yes", self.source.yes) or self.real.guard(key)
        with self.assertRaisesRegex(Stop, "opened by eve"):
            self.start()
        self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, override=True)
        self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, restart=True)
        self.hub.editor, self.hub.edited = "eve", "2099-01-01T00:00:00Z"
        self.hub.comments.append(said("seen", at="2099-01-02T00:00:00Z"))
        with self.assertRaisesRegex(Stop, "after your yes"):
            self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, restart=True)


PEOPLE = ("me", "ann", "bob", None)
PIECES = ("plain", "> quote", "", "## Requirements", "h2. Design", "bq. x", "{quote}", "a: b", "\u2028")
ABOVE = ("", "> asked\n\n", "> one\n\n> two\n\n", "{quote}asked{quote}\n", "bq. asked\n")  # quotes a mark can sit under


def words(rng, token):
    return "\n".join([*rng.sample(PIECES, rng.randrange(4)), token])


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

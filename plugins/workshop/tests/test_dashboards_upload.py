"""The tick uploads each changed dashboard to Grafana. A real git clone and a fake Grafana on this machine."""

import isolation  # noqa: F401
import contextlib
import io
import json
import os
import random
import subprocess
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from workshop import livecheck, tools
from workshop.features import dashboards, focus, known_settings, otel, principal_wait
from workshop.shell import ToolError
from workshop.store import Store

TOKEN = "glsa_not-a-real-token"
FOLDER = "workshop-folder"
NOW = 1_800_000_000.0
SEED = 1774


def plain(found):
    return {key: value for key, value in found.items() if key not in ("id", "version")}


def dashboard(uid, title="Delivery", **more):
    return {"uid": uid, "title": title, "panels": [{"type": "stat"}]} | more


class Grafana(BaseHTTPRequestHandler):
    def do_GET(self):
        self.answer("GET", None)

    def do_POST(self):
        self.answer("POST", json.loads(self.rfile.read(int(self.headers["Content-Length"]))))

    def answer(self, method, body):
        world = self.server.world
        uid = body["dashboard"]["uid"] if body else self.path.rsplit("/", 1)[-1]
        world.calls.append((method, self.path, body, self.headers["Authorization"]))
        time.sleep(world.slow.get(uid, 0))
        status, found = world.fault(method, uid) or (world.save(body, uid) if method == "POST" else world.read(self.path, uid))
        with contextlib.suppress(OSError):  # the caller gave up
            self.send_response(status)
            if 300 <= status < 400:
                self.send_header("Location", "/login")
            self.end_headers()
            self.wfile.write(found if isinstance(found, bytes) else json.dumps(found).encode())

    def log_message(self, *args):
        pass


class World(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.clone = self.root / "clone"
        (self.clone / "telemetry").mkdir(parents=True)
        self.git("init", "-q")
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Grafana)
        self.server.world = self
        threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.token = self.root / "grafana-token"
        self.token.write_text(TOKEN + "\n", encoding="utf-8")
        self.token.chmod(0o600)
        self.cfg = {"repos": {}, "dashboards": {"url": self.url, "folder": FOLDER, "token_file": str(self.token)}}
        self.now = NOW
        self.store = Store(self.root / "state" / "workshop")
        self.engine = SimpleNamespace(store=self.store, clock=lambda: self.now)
        self.live: dict[str, dict] = {}
        self.calls: list[tuple] = []
        self.slow: dict[str, float] = {}
        self.fails: dict[str, tuple] = {}  # by uid or by `uid method`
        self.stale = 409
        for name, value in (("CHECKOUT", self.clone), ("LINK", self.clone / "plugins/workshop/bin/workshop")):
            patch = mock.patch.object(dashboards.updates, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    # The fake Grafana

    def fault(self, method, uid):
        return self.fails.get(f"{uid} {method}") or self.fails.get(uid)

    def read(self, path, uid):
        if "/folders/" in path:
            return 200, {"uid": uid}
        return (200, {"meta": {}, "dashboard": self.live[uid]}) if uid in self.live else (404, {"message": "Dashboard not found"})

    def save(self, body, uid):
        sent, there = body["dashboard"], self.live.get(uid)
        if there and sent.get("version") != there["version"]:
            return self.stale, {"message": "The dashboard has been changed by someone else", "status": "version-mismatch"}
        version = 1 if not there else there["version"] + (plain(sent) != plain(there))
        self.live[uid] = plain(sent) | {"id": 7, "version": version}
        return 200, {"uid": uid, "version": version, "status": "success"}

    def person(self, uid, **change):
        """Someone saves the dashboard in Grafana."""
        there = self.live[uid]
        self.live[uid] = there | change | {"version": there["version"] + 1}

    def posts(self):
        return [body for method, _, body, _ in self.calls if method == "POST"]

    # The clone

    def git(self, *argv):
        return subprocess.run(["git", "-C", str(self.clone), "-c", "user.name=t", "-c", "user.email=t@t", *argv], check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, **files):
        for name, found in files.items():
            path = self.clone / "telemetry" / f"{name}-dashboard.json"
            if found is None:
                path.unlink()
            else:
                path.write_text(found if isinstance(found, str) else json.dumps(found), encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "change")
        return self.git("rev-parse", "HEAD")

    # Workshop

    def tick(self):
        self.now += 60
        with redirect_stdout(io.StringIO()) as out:
            dashboards.consult(self.engine, self.cfg)
        return out.getvalue()

    def command(self, *words):
        with redirect_stdout(io.StringIO()) as out:
            dashboards.upload_dashboards(self.engine, self.cfg, ["upload-dashboards", *words], None)
        return out.getvalue()

    def refused(self, *words):
        with redirect_stdout(io.StringIO()) as out, self.assertRaises(ToolError) as error:
            dashboards.upload_dashboards(self.engine, self.cfg, ["upload-dashboards", *words], None)
        return f"{out.getvalue()}{error.exception}"

    def focus(self):
        return list(focus.not_uploaded(SimpleNamespace(cfg=self.cfg, engine=self.engine, now=self.now)))

    def events(self):
        path = self.store.root / "events.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    def copies(self):
        return {path.name: json.loads(path.read_text(encoding="utf-8")) for path in (self.store.root / "dashboards").glob("*.json")}

    def doctor(self):
        return dashboards.doctor(self.cfg)


class SetUp(World):
    def test_the_table_is_a_known_setting(self):
        self.assertEqual(known_settings.unknown(self.cfg), [])

    def test_with_no_table_nothing_is_called_or_said_even_with_old_state(self):
        self.commit(a=dashboard("a"))
        self.fails["a"] = (403, {})
        self.tick()
        del self.cfg["dashboards"]
        self.calls.clear()
        self.assertEqual((self.tick(), self.focus(), self.doctor(), self.calls), ("", [], [], []))
        self.assertIn("no `[dashboards]` table", self.refused())

    def test_doctor_fails_on_each_missing_key_and_names_it(self):
        for key in ("url", "folder", "token_file"):
            with self.subTest(key):
                kept = self.cfg["dashboards"].pop(key)
                (result,) = self.doctor()
                self.assertFalse(result.ok)
                self.assertIn(f"dashboards.{key} is missing", result.detail)
                self.cfg["dashboards"][key] = kept

    def test_doctor_fails_on_a_token_file_that_is_gone_empty_or_shared(self):
        for name, spoil, said in (
            ("gone", self.token.unlink, "can't be read"),
            ("empty", lambda: self.token.write_text(" \n"), "is empty"),
            ("shared", lambda: (self.token.write_text(TOKEN), self.token.chmod(0o644)), "chmod 600"),
        ):
            with self.subTest(name):
                self.token.write_text(TOKEN)
                self.token.chmod(0o600)
                spoil()
                (result,) = self.doctor()
                self.assertFalse(result.ok)
                self.assertIn("dashboards.token_file", result.detail)
                self.assertIn(said, result.detail)
                self.assertNotIn(TOKEN, result.detail + result.note)

    def test_doctor_fails_on_a_ca_file_it_cannot_read_and_on_a_wrong_value(self):
        for key, value in (("ca_file", str(self.root / "none.pem")), ("ca_file", str(self.token)), ("url", "grafana:3000"), ("url", "http://h:x"), ("folder", "a/b"), ("token_file", "token"), ("url", 3)):
            with self.subTest(key=key, value=value), mock.patch.dict(self.cfg["dashboards"], {key: value}):
                (result,) = self.doctor()
                self.assertFalse(result.ok)
                self.assertIn(f"dashboards.{key}", result.detail)

    def test_doctor_passes_and_notes_a_grafana_that_is_down_or_refuses_the_token(self):
        (result,) = self.doctor()
        self.assertEqual((result.ok, result.note), (True, ""))
        self.fails[FOLDER] = (401, {"message": TOKEN})
        (result,) = self.doctor()
        self.assertTrue(result.ok)
        self.assertIn("401", result.note)
        self.assertNotIn(TOKEN, result.note)
        self.cfg["dashboards"]["url"] = "http://127.0.0.1:1"
        (result,) = self.doctor()
        self.assertTrue(result.ok)
        self.assertIn("wasn't reached", result.note)

    def test_a_wrong_table_never_stops_a_tick(self):
        self.commit(a=dashboard("a"))
        for table in ({}, "no", {"url": 3}, {"url": self.url, "folder": FOLDER, "token_file": str(self.root / "none")}):
            with self.subTest(table=table):
                self.cfg["dashboards"] = table
                self.assertIn("nothing is uploaded", self.tick())
                self.assertEqual(self.calls, [])

    def test_each_agent_is_refused_the_token_file_and_so_is_one_inside_a_live_check(self):
        outer, inner = self.root / "outer.toml", self.root / "inner.toml"
        outer.write_text(f'[dashboards]\ntoken_file = "{self.token}"\n', encoding="utf-8")
        inner.write_text("max_active = 1\n", encoding="utf-8")
        for name, env in (("outside", {"WORKSHOP_CONFIG": str(outer)}), ("inside", {"WORKSHOP_CONFIG": str(inner), livecheck.OUTER_CONFIG: str(outer)})):
            with self.subTest(name), mock.patch.dict(os.environ, env):
                rules = tools.token_file_rules()
                self.assertIn(f"Read(/{self.token})", rules)
                self.assertIn(f"Bash(*{self.token}*)", rules)

    def test_a_path_that_would_deny_too_much_gets_no_rule(self):
        config = self.root / "config.toml"
        for value in ('""', '"token"', f'"{self.root}"', "3"):
            with self.subTest(value), mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(config)}):
                config.write_text(f"[dashboards]\ntoken_file = {value}\n", encoding="utf-8")
                self.assertEqual(tools.token_file_rules(), [])


class Upload(World):
    def test_a_new_dashboard_is_created_in_the_folder_and_logged_once(self):
        head = self.commit(a=dashboard("a", id=99, version=3))
        said = self.tick()
        self.assertIn("Dashboard a is uploaded, as version 1", said)
        self.assertEqual(self.posts(), [{"dashboard": dashboard("a"), "folderUid": FOLDER, "overwrite": False}])
        self.assertEqual({call[3] for call in self.calls}, {f"Bearer {TOKEN}"})
        self.assertEqual([(e["type"], e["repo"], e["key"], e["uid"], e["commit"]) for e in self.events()], [("dashboard_uploaded", "workshop", "dashboards", "a", head)])
        self.assertEqual([dashboards.EVENTS["dashboard_uploaded"].required[name].mark for name in ("uid", "commit")], ["id", "id"])

    def test_it_reads_what_is_committed_and_never_an_edit(self):
        self.commit(a=dashboard("a"))
        (self.clone / "telemetry" / "a-dashboard.json").write_text(json.dumps(dashboard("a", "Edited")))
        (self.clone / "telemetry" / "b-dashboard.json").write_text(json.dumps(dashboard("b")))
        self.tick()
        self.assertEqual([body["dashboard"]["title"] for body in self.posts()], ["Delivery"])

    def test_a_tick_with_no_changed_file_makes_no_call(self):
        self.commit(a=dashboard("a"))
        self.tick()
        self.calls.clear()
        self.commit()
        self.assertEqual((self.tick(), self.calls, len(self.events())), ("", [], 1))

    def test_a_change_carries_the_live_version_and_a_revert_sends_the_older_content(self):
        self.commit(a=dashboard("a"))
        self.tick()
        self.commit(a=dashboard("a", "Two"))
        self.tick()
        self.commit(a=dashboard("a"))
        self.tick()
        self.assertEqual([(body["dashboard"].get("version"), body["dashboard"]["title"]) for body in self.posts()], [(None, "Delivery"), (1, "Two"), (2, "Delivery")])
        self.assertEqual(self.live["a"]["title"], "Delivery")

    def test_a_copy_of_the_live_dashboard_is_saved_before_it_is_replaced(self):
        self.commit(a=dashboard("a"))
        self.tick()
        before = dict(self.live["a"])
        self.commit(a=dashboard("a", "Two"))
        self.tick()
        self.assertEqual(self.copies(), {"a.v1.json": before})

    def test_a_copy_never_writes_over_an_earlier_one(self):
        self.commit(a=dashboard("a"))
        self.tick()
        (self.store.root / "dashboards").mkdir()
        (self.store.root / "dashboards" / "a.v1.json").write_text('{"old": 1}')
        self.commit(a=dashboard("a", "Two"))
        self.tick()
        self.assertEqual(sorted(self.copies()), ["a.v1.2.json", "a.v1.json"])
        self.assertEqual(self.copies()["a.v1.json"], {"old": 1})

    def test_where_the_copy_cannot_be_saved_nothing_is_sent(self):
        self.commit(a=dashboard("a"))
        self.tick()
        self.commit(a=dashboard("a", "Two"))
        with mock.patch.object(dashboards, "write_whole", side_effect=OSError(28, "No space left on device")):
            self.assertIn("No space left on device", self.tick())
        self.assertEqual(len(self.posts()), 1)
        self.tick()
        self.assertEqual(self.live["a"]["title"], "Two")

    def test_where_the_read_fails_nothing_is_sent(self):
        self.commit(a=dashboard("a"))
        for answer in ((500, {}), (403, {}), (200, b"<html>"), (200, {"dashboard": {}})):
            with self.subTest(answer=answer):
                self.fails["a GET"] = answer
                self.command_fails()
                self.assertEqual(self.posts(), [])

    def command_fails(self):
        self.assertIn("isn't uploaded", self.refused())

    def test_a_change_by_someone_else_is_left_as_it_is(self):
        self.commit(a=dashboard("a"))
        self.tick()
        self.person("a", title="Mine")
        self.commit(a=dashboard("a", "Two"))
        self.assertIn("someone changed it in Grafana", self.tick())
        self.assertEqual((self.live["a"]["title"], len(self.posts())), ("Mine", 1))
        self.assertEqual(self.focus(), ["Dashboard a isn't uploaded, as someone changed it in Grafana. Compare that with `telemetry/a-dashboard.json` first: `workshop upload-dashboards --replace a`"])

    def test_the_same_version_with_other_content_is_not_the_last_upload(self):
        self.commit(a=dashboard("a"))
        self.tick()
        self.live["a"]["title"] = "Rebuilt"
        self.commit(a=dashboard("a", "Two"))
        self.tick()
        self.assertEqual(self.live["a"]["title"], "Rebuilt")

    def test_with_no_upload_on_record_an_equal_dashboard_counts_as_sent(self):
        self.commit(a=dashboard("a"), b=dashboard("b"))
        self.live["a"] = dashboard("a") | {"id": 3, "version": 9}
        self.live["b"] = dashboard("b", "Theirs") | {"id": 4, "version": 2}
        self.tick()
        self.assertEqual((self.posts(), self.events()), ([], []))
        self.assertEqual([line.split()[1] for line in self.focus()], ["b"])
        self.commit(a=dashboard("a", "Two"))
        self.tick()
        self.assertEqual(self.live["a"]["version"], 10)

    def test_a_record_of_another_grafana_proves_nothing(self):
        self.commit(a=dashboard("a"))
        self.tick()
        self.cfg["dashboards"]["url"] = self.url.replace("127.0.0.1", "localhost")
        self.live["a"]["title"] = "Theirs"
        self.tick()
        self.assertEqual((self.live["a"]["title"], len(self.posts())), ("Theirs", 1))

    def test_an_upload_whose_answer_got_lost_counts_as_sent(self):
        head = self.commit(a=dashboard("a"))
        save = self.save

        def lost(body, uid):
            save(body, uid)
            return 502, b"gateway"

        with mock.patch.object(self, "save", lost):
            self.tick()
        self.assertEqual(self.events(), [])
        self.assertIn("is the same in Grafana", self.tick())
        self.assertEqual((len(self.posts()), [e["commit"] for e in self.events()], self.focus()), (1, [head], []))

    def test_a_damaged_or_lost_state_file_overwrites_nothing(self):
        self.commit(a=dashboard("a"))
        self.tick()
        self.person("a", title="Mine")
        self.commit(a=dashboard("a", "Two"))
        for damaged in ("{", "[]", '{"sent": 5, "held": {"x": 1}, "tried": [], "down": {"since": "no"}}', None):
            with self.subTest(damaged=damaged):
                state = self.store.root / "dashboards.json"
                state.unlink(missing_ok=True) if damaged is None else state.write_text(damaged)
                with contextlib.redirect_stderr(io.StringIO()):
                    self.tick()
                self.assertEqual(self.live["a"]["title"], "Mine")

    def test_a_save_in_between_is_a_change_by_someone_else_whether_409_or_412(self):
        for status in (409, 412):
            with self.subTest(status):
                self.commit(a=dashboard("a", str(status)))
                self.fails["a POST"] = (status, {"message": "changed"})
                self.assertIn("someone saved it in Grafana", self.tick())
                self.assertIn("--replace a", self.focus()[0])

    def test_a_faulty_file_is_never_sent(self):
        files = {
            "text": "{", "list": "[1]", "nouid": {"title": "t", "panels": [1]}, "slash": dashboard("../x"), "long": dashboard("x" * 41),
            "title": dashboard("t", ""), "panels": dashboard("p", panels=[]), "one": dashboard("twin"), "two": dashboard("twin", "Other"),
        }
        self.commit(**files)
        self.tick()
        self.assertEqual(self.calls, [])
        lines = self.focus()
        self.assertEqual(len(lines), len(files))
        for name, said in (("text-dashboard.json", "isn't JSON"), ("nouid-dashboard.json", "has no uid"), ("slash-dashboard.json", "40 letters"), ("t", "has no title"), ("p", "has no panel"), ("twin", "uid of another file")):
            self.assertTrue(any(line.startswith(f"Dashboard {name} isn't") and said in line and line.endswith("`workshop upload-dashboards`") for line in lines), name)
        self.commit(**dict.fromkeys(files))
        self.tick()
        self.assertEqual(self.focus(), [])

    def test_an_answer_over_65536_bytes_is_read_whole(self):
        self.commit(a=dashboard("a", description="x" * 100_000))
        self.tick()
        self.commit(a=dashboard("a", "Two"))
        self.tick()
        self.assertEqual(self.live["a"]["title"], "Two")

    def test_both_files_come_from_the_commit_read_first(self):
        head = self.commit(a=dashboard("a"), b=dashboard("b"))

        def moves(method, uid):
            if method == "GET" and uid == "a":
                self.commit(b=dashboard("b", "Later"))

        with mock.patch.object(self, "fault", moves):
            self.tick()
        self.assertEqual([body["dashboard"]["title"] for body in self.posts()], ["Delivery", "Delivery"])
        self.assertEqual({e["commit"] for e in self.events()}, {head})

    def test_another_checkout_and_a_copy_from_herdr_send_nothing(self):
        self.commit(a=dashboard("a"))
        with mock.patch.object(dashboards.updates, "LINK", self.root / "elsewhere"):
            self.assertEqual(self.tick(), "")
            self.assertIn(f"{self.root / 'elsewhere'} upload-dashboards", self.refused())
        with mock.patch.object(dashboards.updates, "managed", lambda checkout: True):
            self.assertEqual(self.tick(), "")
            self.refused()
            (result,) = self.doctor()
            self.assertIn("herdr", result.note)
        self.assertEqual(self.calls, [])


class Command(World):
    def test_it_does_what_the_tick_does_at_once_and_tries_a_held_file(self):
        self.commit(a=dashboard("a"))
        self.fails["a"] = (403, {})
        self.tick()
        self.fails.clear()
        self.assertIn("Dashboard a is uploaded", self.command())
        self.assertEqual(self.focus(), [])

    def test_replace_sends_over_a_change_and_says_where_the_copy_is(self):
        self.commit(a=dashboard("a"))
        self.tick()
        self.person("a", title="Mine")
        self.assertNotIn("Mine", self.command())  # nothing changed here, so it makes no call
        theirs = dict(self.live["a"])
        said = self.command("--replace", "a")
        self.assertIn(str(self.store.root / "dashboards" / "a.v2.json"), said)
        self.assertEqual((self.live["a"]["title"], self.copies()["a.v2.json"]), ("Delivery", theirs))

    def test_replace_of_a_uid_no_file_has_sends_nothing_and_lists_them(self):
        self.commit(a=dashboard("a"), b=dashboard("b"), bad="{")
        said = self.refused("--replace", "zz")
        self.assertIn("The uids are: a, b.", said)
        self.assertEqual(self.calls, [])

    def test_replace_never_sends_a_faulty_file(self):
        self.commit(a=dashboard("a", ""), b=dashboard("b"))
        self.assertIn("has no title", self.refused("--replace", "a"))
        self.assertEqual(self.calls, [])

    def test_a_tick_and_the_command_never_both_upload(self):
        self.commit(a=dashboard("a"))
        with otel.alone(self.store.root, dashboards.LOCK):
            self.assertIn("Another upload is running", self.refused())
            self.assertEqual((self.tick(), self.calls), ("", []))

    def test_it_takes_no_other_words(self):
        for words in (["now"], ["--replace"], ["--replace", "a", "b"]):
            with self.subTest(words):
                self.assertIn("Usage", self.refused(*words))


class Failure(World):
    def test_one_failed_file_never_stops_the_others_or_counts_as_sent(self):
        self.commit(a=dashboard("a"), b=dashboard("b"))
        self.fails["a"] = (500, {})
        self.tick()
        self.assertEqual(list(self.live), ["b"])
        self.fails.clear()
        self.tick()
        self.assertEqual(sorted(self.live), ["a", "b"])

    def test_a_5xx_or_a_login_page_is_tried_again_and_told_after_an_hour_in_one_line(self):
        self.commit(a=dashboard("a"), b=dashboard("b"))
        self.fails = {"a": (503, {}), "b": (200, b"<html>login</html>")}
        self.assertIn("isn't uploaded", self.tick())
        self.assertEqual(self.tick(), "")  # said once
        self.assertEqual(len(self.calls), 4)
        self.assertEqual(self.focus(), [])
        self.now += dashboards.LATE
        self.tick()
        (line,) = self.focus()
        self.assertIn("No changed dashboard has got to Grafana since", line)
        self.fails.clear()
        self.tick()
        self.assertEqual(self.focus(), [])

    def test_a_redirect_is_not_followed_and_waits_as_a_4xx_does(self):
        self.commit(a=dashboard("a"))
        self.fails["a"] = (302, b"")
        self.tick()
        self.assertEqual([path for _, path, _, _ in self.calls], ["/api/dashboards/uid/a"])
        self.assertIn("answered 302", self.focus()[0])

    def test_a_403_says_the_dashboard_can_be_outside_the_folder(self):
        self.commit(a=dashboard("a"))
        self.fails["a POST"] = (403, {})
        self.tick()
        self.assertIn("outside `folder`", self.focus()[0])

    def test_after_a_4xx_a_tick_waits_for_the_file_the_token_or_the_table_to_change(self):
        self.commit(a=dashboard("a"))
        self.fails["a"] = (400, {})
        self.tick()
        for change in (lambda: self.commit(a=dashboard("a", "Two")), lambda: self.token.write_text(TOKEN + "2"), lambda: self.cfg["dashboards"].update(folder="other")):
            self.calls.clear()
            self.tick()
            self.assertEqual((self.calls, len(self.focus())), ([], 1))
            change()
            self.tick()
            self.assertEqual(len(self.calls), 1)

    def test_a_tick_adds_no_more_than_the_limit_and_the_file_tried_longest_ago_goes_first(self):
        self.commit(a=dashboard("a"), b=dashboard("b"))
        self.slow["a"] = 3
        with mock.patch.object(dashboards, "LIMIT", 0.6):
            started = time.monotonic()
            self.tick()
            self.assertLess(time.monotonic() - started, 2)
            self.assertEqual(list(self.live), [])
            self.tick()
        self.assertEqual(list(self.live), ["b"])

    def test_a_file_cut_short_by_the_one_ahead_goes_first_next_time(self):
        self.commit(a=dashboard("a"), b=dashboard("b"))
        self.slow = {"a": 2.0, "b": 1.2}  # each request takes this long
        self.fails["a"] = (500, {})
        with mock.patch.object(dashboards, "LIMIT", 3):
            self.tick()
            self.assertEqual(list(self.live), [])
            self.tick()
        self.assertEqual(list(self.live), ["b"])


class Rules(World):
    """Rules that hold in every order of events, tried on many made from a fixed seed."""

    FAILS = ((500, "quote"), (503, "quote"), (401, "quote"), (403, "quote"), (409, "quote"), (412, "quote"), (302, "quote"), (200, "page"))

    def quoting(self, status, kind):
        """An answer whose text holds the token and the address."""
        said = f"refused Bearer {TOKEN} at {self.url}"
        return status, f"<html>{said}</html>".encode() if kind == "page" else {"message": said, "status": said}

    def step(self, rng, uids, faults=True):
        uid = rng.choice(uids)
        act = rng.choice(["tick", "tick", "tick", "file", "person", "delete", "fail", "mend", "replace", "command", "state"])
        if act == "tick":
            self.tick()
        elif act == "file":
            self.commit(**{uid: rng.choice([dashboard(uid, rng.choice("xyz")), dashboard(uid, "x"), dashboard(uid, "")])})
        elif act == "person" and uid in self.live:
            self.person(uid, title=rng.choice("xyzw"))
        elif act == "delete":
            self.live.pop(uid, None)
        elif act == "fail" and faults:
            self.fails[rng.choice([uid, f"{uid} GET", f"{uid} POST"])] = self.quoting(*rng.choice(self.FAILS))
        elif act == "mend":
            self.fails.clear()
        elif act in ("replace", "command"):
            with redirect_stdout(io.StringIO()) as out:
                try:
                    dashboards.upload_dashboards(self.engine, self.cfg, ["upload-dashboards", *(["--replace", uid] if act == "replace" else [])], None)
                except ToolError as error:
                    print(error)
            self.said.append(out.getvalue())
        elif act == "state":
            (self.store.root / "dashboards.json").unlink(missing_ok=True)
        return act, uid

    def worlds(self, count):
        for number in range(count):
            self.live.clear()
            self.fails.clear()
            for found in (self.store.root / "dashboards.json", self.store.root / "events.jsonl", *(self.store.root / "dashboards").glob("*")):
                found.unlink(missing_ok=True)
            uids = ["a", "b"]
            self.commit(a=dashboard("a", str(number)), b=dashboard("b", str(number)))
            self.said: list[str] = []
            yield random.Random(SEED + number), uids

    def test_nothing_is_replaced_without_a_copy_first_or_over_someone_elses_change(self):
        save, workshop, replaced, broken, forced = self.save, {}, [], [], []

        def watched(body, uid):
            there = self.live.get(uid)
            if there and body["dashboard"].get("version") == there["version"]:
                replaced.append(uid)
                if there not in self.copies().values():
                    broken.append(("no copy", uid))
                if forced != [uid] and plain(there) != workshop.get(uid):
                    broken.append(("someone else's", uid))
            status, found = save(body, uid)
            if status == 200:
                workshop[uid] = plain(body["dashboard"])
            return status, found

        with mock.patch.object(self, "save", watched):
            for rng, uids in self.worlds(50):
                workshop.clear()
                for _ in range(14):
                    state = rng.getstate()
                    uid, act = rng.choice(uids), rng.choice(["tick", "tick", "tick", "file", "person", "delete", "fail", "mend", "replace", "command", "state"])
                    forced[:] = [uid] if act == "replace" else []
                    rng.setstate(state)
                    self.step(rng, uids)
        self.assertEqual(broken, [])
        self.assertGreater(len(replaced), 10)

    def test_no_line_event_error_or_saved_state_holds_the_token_or_the_address(self):
        printed = []
        for rng, uids in self.worlds(15):
            for _ in range(12):
                with redirect_stdout(io.StringIO()) as out:
                    self.step(rng, uids)
                printed += [out.getvalue(), *self.focus()]
            self.now += dashboards.LATE + 1
            printed += [self.tick(), *self.focus(), *self.said, json.dumps(self.events())]
            printed += [result.detail + result.note for result in self.doctor()]
            saved = "".join(path.read_text() for path in self.store.root.rglob("*") if path.is_file())
            self.assertNotIn(TOKEN, saved)
        self.assertGreater(sum("isn't uploaded" in text for text in printed), 20)
        for secret in (TOKEN, self.url, f"127.0.0.1:{self.server.server_port}"):
            self.assertEqual([text for text in printed if secret in text], [])

    def test_a_bad_header_and_a_certificate_name_neither(self):
        self.commit(a=dashboard("a"))
        self.token.write_text("glsa_first\nglsa_second")
        said = self.tick() + self.refused() + self.doctor()[0].note
        self.assertIn("header isn't valid", said)
        self.assertNotIn("glsa_", said)
        failed = otel.Failed("its certificate didn't verify: Hostname mismatch, certificate is not valid for 'grafana.example'.")
        with mock.patch.object(otel, "call", side_effect=failed):
            said = self.refused() + self.doctor()[0].note
        self.assertIn("certificate didn't verify", said)
        self.assertNotIn("grafana.example", said)

    def test_a_second_tick_or_command_with_nothing_changed_sends_and_logs_nothing(self):
        for rng, uids in self.worlds(15):
            for _ in range(8):
                self.step(rng, uids, faults=False)
            self.tick()
            calls, events, lines = len(self.calls), self.events(), self.focus()
            self.assertEqual(self.tick(), "")
            self.assertEqual((len(self.calls), self.events(), self.focus()), (calls, events, lines))
            sent = len(self.posts())
            with contextlib.suppress(ToolError), redirect_stdout(io.StringIO()):
                dashboards.upload_dashboards(self.engine, self.cfg, ["upload-dashboards"], None)
            self.assertEqual((len(self.posts()), self.events()), (sent, events))


class Focus(World):
    def test_the_line_sits_after_not_installed_and_a_lead_hears_nothing_of_it(self):
        names = [check.__name__ for check, _ in focus.CHECKS]
        self.assertEqual(names[names.index("not_installed") + 1], "not_uploaded")
        self.assertIn("not_uploaded", principal_wait.OVERALL)


if __name__ == "__main__":
    unittest.main()

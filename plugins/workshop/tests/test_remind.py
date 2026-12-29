import isolation  # noqa: F401
import random
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import tick  # noqa: E402
from workshop.boardview import Waiting  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.features.hide_tokens import hide  # noqa: E402
from workshop.remind import remind  # noqa: E402
from workshop.settle import SNOOZED  # noqa: E402
from workshop.store import FOCUS, Store, stamp, utc  # noqa: E402
from fakes import FakeThrottle, FakeTools  # noqa: E402
from test_board_regression import make  # noqa: E402

MONDAY_NINE = datetime(2026, 11, 9, 9).timestamp()


def item(since, ref=("r", "1")):
    return Waiting(ref, "r/1", "fix", datetime.fromtimestamp(since, UTC).isoformat(), "Delivery", "r")


def logged(at):
    """Stamps each event logged inside with this time."""
    return mock.patch("workshop.store.now", return_value=utc(at))


class Reminders(unittest.TestCase):
    def setUp(self):
        self.store = Store(Path(tempfile.mkdtemp()))
        self.sent = []

    def at(self, now, *found):
        remind(self.store, list(found), now, lambda title, body: self.sent.append((title, body)))

    def test_nothing_before_an_hour(self):
        self.at(MONDAY_NINE + 1800, item(MONDAY_NINE))
        self.assertEqual(self.sent, [])

    def test_once_after_an_hour_then_not_again_that_day(self):
        self.at(MONDAY_NINE + 3600, item(MONDAY_NINE))
        self.at(MONDAY_NINE + 7200, item(MONDAY_NINE))
        self.assertEqual(self.sent, [("1 waiting on you", "r/1 fix")])

    def test_again_the_next_working_morning(self):
        self.at(MONDAY_NINE + 3600, item(MONDAY_NINE))
        self.at(MONDAY_NINE + 86400 - 3600, item(MONDAY_NINE))
        self.assertEqual(len(self.sent), 2)

    def test_quiet_out_of_working_hours(self):
        self.at(MONDAY_NINE + 12 * 3600, item(MONDAY_NINE - 86400))
        self.assertEqual(self.sent, [])

    def test_a_listed_evening_reminds_and_an_unlisted_day_doesnt(self):
        monday_nine_at_night = MONDAY_NINE + 12 * 3600
        for now, hours in ((monday_nine_at_night + 86400, {"mon": (20, 23)}), (monday_nine_at_night, {"mon": (20, 23)})):
            remind(self.store, [item(MONDAY_NINE - 7 * 86400)], now, lambda title, body: self.sent.append(now), hours)
        self.assertEqual(self.sent, [monday_nine_at_night])

    def test_a_weekend_isnt_a_wait(self):
        friday_half_five = datetime(2026, 11, 6, 17, 30).timestamp()
        self.at(MONDAY_NINE - 2400, item(friday_half_five))  # 30 minutes on Friday, 20 on Monday
        self.assertEqual(self.sent, [])

    def test_everything_due_goes_in_one(self):
        self.at(MONDAY_NINE + 3600, item(MONDAY_NINE), item(MONDAY_NINE, ("#pr", "u")))
        self.assertEqual(self.sent[0][0], "2 waiting on you")

    def test_what_stops_waiting_is_forgotten(self):
        self.at(MONDAY_NINE + 3600, item(MONDAY_NINE))
        self.at(MONDAY_NINE + 3700)
        self.at(MONDAY_NINE + 3800, item(MONDAY_NINE + 3750))
        self.assertEqual(len(self.sent), 1)


class Notices(unittest.TestCase):
    ASK = "Ask: Which tax rate?\nWhy now: It matters.\nOption 1: Ten. Fine.\nRecommendation: 1, as it is fine.\n"

    def setUp(self):
        root = Path(tempfile.mkdtemp())
        self.store, self.sent = Store(root / "state"), []
        tools = FakeTools(root)
        tools.notify = lambda title, body: self.sent.append((title, body))
        self.engine = Engine(tools, self.store, lambda run: None, FakeThrottle())

    def stop(self, stands="stop", reason="It broke.", at=MONDAY_NINE):
        run = make("7", stands, reason=reason)
        self.store.save(run)
        with logged(at):
            self.store.event(run, stands, reason=reason)
        return run, stamp(self.store.history()[-1]["at"])

    def look(self, now):
        with mock.patch.object(tick.time, "time", return_value=now):
            tick.look_after(self.engine, {"repos": {}})

    def test_one_notice_after_half_an_hour(self):
        for status, reason, said in (("stop", "It broke.", "It broke."), ("wait", self.ASK, "Which tax rate?")):
            with self.subTest(stands=status):
                self.setUp()
                _, at = self.stop(status, reason)
                self.look(at + 1799)
                self.assertEqual(self.sent, [])
                self.look(at + 1800)
                self.look(at + 2100)
                self.assertEqual(self.sent, [("r/7 is waiting on you", said)])

    def test_the_second_notice_hides_a_token(self):
        token = "ghp_" + "a1B2" * 9
        reason = self.ASK.replace("Which tax rate?", f"Is {token} still in use?")
        _, at = self.stop("wait", reason)
        self.look(at + 1800)
        self.assertEqual(self.sent, [(self.TITLE, "Is <hidden secret> still in use?")])
        self.assertEqual(self.store.all()[0].reason, reason)

    def test_no_kind_of_wait_sends_a_token(self):
        pick = random.Random(1718)
        tokens = ["ghp_" + "a1B2" * 9, "AKIA" + "IOSFODNN7EXAMPLE", "xox" + "b-1234567890-" + "a1B2" * 6]
        pieces = [*tokens, "It broke.", "token", "password", "=", ": ", " ", "\n", '"', "Bearer ", "://", "a:", "@", "_", "-"]
        for count in range(100):
            text = "".join(pick.choices(pieces, k=pick.randint(0, 6))) + " " + pick.choice(tokens)
            kind = ("stop", "wait", "denied", "finished")[count % 4]
            with self.subTest(kind, text=text):
                self.setUp()
                if kind == "finished":
                    _, at = self.done(reviewing=True, reason=text) if count % 8 == 3 else self.done(reason=text)
                    run = self.store.all()[0]
                    run.pr = f"{self.PR} {text}"
                    self.store.save(run)
                else:
                    run, at = self.stop("wait" if kind == "wait" else "stop", self.ASK.replace("Which tax rate?", text) if kind == "wait" else text)
                    if kind == "denied":
                        run.said_outside = f"Denied: {text}"
                        self.store.save(run)
                self.look(at + 1800)
                (body,) = self.notices()
                self.assertEqual(hide(body), body)
                self.assertFalse([token for token in tokens if f" {token}" in body])

    def test_a_later_event_does_not_put_it_off(self):
        run, at = self.stop()
        with logged(at + 1200):
            self.store.event(run, "operator_left", suggest="")
        self.look(at + 1800)
        self.assertEqual(len(self.sent), 1)

    def test_a_snoozed_run_sends_none_and_waking_it_no_second(self):
        _, at = self.stop()
        snooze = {"r/7": {"until": at + 10**7, "change": ""}}
        self.store.write(SNOOZED, snooze)
        self.look(at + 1800)
        self.assertEqual(self.sent, [])
        self.store.write(SNOOZED, {})
        self.look(at + 2100)
        self.store.write(SNOOZED, snooze)
        self.look(at + 2400)
        self.store.write(SNOOZED, {})
        self.look(at + 2700)
        self.assertEqual(len([body for title, body in self.sent if title == "r/7 is waiting on you"]), 1)

    def test_a_new_stop_gets_a_new_notice(self):
        _, at = self.stop()
        self.look(at + 1800)
        _, at = self.stop()
        self.look(at + 1800)
        self.assertEqual([title for title, _ in self.sent].count("r/7 is waiting on you"), 2)

    def test_a_notice_stands_for_the_reminder_only_where_you_were_at_work(self):
        for stopped, again in ((10, 0), (2, 1)):
            with self.subTest(stopped=stopped):
                self.setUp()
                monday = datetime(2026, 11, 9, stopped)
                self.stop(at=monday.timestamp())
                self.look(monday.timestamp() + 1800)
                self.look(monday.replace(hour=16).timestamp())
                self.assertEqual(len(self.sent), 1 + again)

    PR = "https://github.com/o/r/pull/7"
    TITLE = "r/7 is waiting on you"

    def notices(self):
        return [body for title, body in self.sent if title == self.TITLE]

    def waits(self, at, before=0):
        """Looks just short of half an hour, at it and after it, and wants one more notice from the second look on."""
        for after, more in ((1799, 0), (1800, 1), (2100, 1)):
            self.look(at + after)
            self.assertEqual(len(self.notices()), before + more, after)

    def talk(self, run, at):
        run.stands, run.your_turn, run.turn_at = "working", True, at
        self.store.save(run)

    def done(self, **fields):
        run = make("7", "finished", pr=self.PR, **fields)
        self.store.save(run)
        with logged(MONDAY_NINE):
            self.store.event(run, "finished", pr=run.pr)
        return run, stamp(self.store.history()[-1]["at"])

    def test_a_talk_on_your_turn_sends_one_that_names_its_step(self):
        run = make("7")
        self.talk(run, MONDAY_NINE)
        self.waits(MONDAY_NINE)
        self.assertEqual(self.notices(), [f"Your turn on {run.current['id']}: g on the board goes there."])

    def test_a_talk_counts_from_its_turn_and_not_from_an_old_stop(self):
        run, at = self.stop()
        self.talk(run, at + 10000)
        self.waits(at + 10000)

    def test_a_second_turn_in_the_same_step_sends_a_second(self):
        run = make("7")
        self.talk(run, MONDAY_NINE)
        self.waits(MONDAY_NINE)
        self.talk(run, MONDAY_NINE + 5000)
        self.waits(MONDAY_NINE + 5000, before=1)

    def test_finished_work_you_havent_sent_sends_one_with_its_pr(self):
        for name, fields, does in (("draft", {}, "finishes"), ("review", {"reviewing": True}, "posts"), ("replies", {"replying": True}, "posts")):
            with self.subTest(name):
                self.setUp()
                _, at = self.done(**fields)
                self.waits(at)
                self.assertEqual(self.notices(), [f"{self.PR} g on the board goes there, and prefix+shift+u there {does} it."])

    def test_work_already_sent_sends_none(self):
        for name, fields in (("ready", {"opened": True}), ("review", {"reviewing": True, "posted": "abc", "reviewed": "abc"}), ("replies", {"replying": True, "replied": True})):
            with self.subTest(name):
                self.setUp()
                _, at = self.done(**fields)
                for after in (1799, 1800, 2100):
                    self.look(at + after)
                self.assertEqual(self.notices(), [])

    def test_a_restacked_draft_sends_no_second(self):
        run, at = self.done()
        self.waits(at)
        run.stands = "working"
        self.store.save(run)
        self.look(at + 2400)
        run.stands = "finished"
        self.store.save(run)
        self.look(at + 2700)
        self.assertEqual(len(self.notices()), 1)

    def titled(self, run, title):
        (self.store.files(run) / "work-item.md").write_text(f"# 7: {title}\n", encoding="utf-8")

    def test_the_title_of_a_notice_has_the_saved_title_of_the_work_item(self):
        token = "ghp_" + "a1B2" * 9
        for name, title, said in (
            ("short", "Fix tax", "r/7 Fix tax"),
            ("long", "word " * 40, "r/7 " + ("word " * 40)[:75] + "…"),
            ("unsafe", f"Fix\x1b[2J\u200b tax {token}", "r/7 Fix [2J tax <hidden secret>"),
        ):
            with self.subTest(name):
                self.setUp()
                run, at = self.stop()
                self.titled(run, title)
                self.look(at + 1800)
                self.assertEqual(self.sent, [(said, "It broke.")])
                self.assertLessEqual(len(said), 80)

    def test_a_folded_reply_with_no_title_of_its_own_uses_the_one_of_its_work_item(self):
        owner = make("7", "finished", pr=self.PR, opened=True)
        self.store.save(owner)
        self.titled(owner, "Fix tax")
        reply = make("reply-7", "stop", reason="It broke.", pr=self.PR, replying=True)
        self.store.save(reply)
        with logged(MONDAY_NINE):
            self.store.event(reply, "stop", reason=reply.reason)
        self.look(MONDAY_NINE + 1800)
        self.assertEqual(self.sent, [("r/reply-7 Fix tax", "It broke.")])


if __name__ == "__main__":
    unittest.main()

    def test_the_board_opens_on_the_first_one_due(self):
        self.at(MONDAY_NINE + 3600, item(MONDAY_NINE, ("#pr", "u")), item(MONDAY_NINE))
        self.assertEqual(self.store.read(FOCUS)["ref"], ["#pr", "u"])

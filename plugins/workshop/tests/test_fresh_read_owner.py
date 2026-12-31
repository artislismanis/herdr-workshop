"""Each place that lists what waits on you leaves out a fresh read only while a Principal chat runs: features/fresh_read.md."""

import isolation  # noqa: F401
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from functools import partial

from test_asks import CARD
from test_fresh_read import Reading
from test_who_is_told_of_a_wait import chat_wait
from workshop import boardview, owners, quarantine, remind
from workshop.features import asks, catch_up, focus

LATER = 3 * 3600


class Owner(Reading):
    def listed(self):
        """Whether each place has the stop as yours."""
        run, now, store = self.load(), time.time() + LATER, self.engine.store
        decisions = asks.listing(self.engine, {})
        rate = partial(owners.owner_of, owners.Saved(self.engine, {}, self.chat))
        standing = boardview.Standing.of(store, self.engine.reviewable, now).take(decisions, rate)
        reminded = []
        remind.notice(store, standing, now, lambda title, text: reminded.append(title))
        store.write(remind.NOTICED, {})  # so each call starts afresh
        with ThreadPoolExecutor() as pool:
            look = focus.Look(self.engine, {}, pool)
            look.now = now
            lines = [line for line in focus.stopped(look)]
        return {
            "board": bool(standing.asks()),
            "reminder": bool(reminded),
            "morning reminder": bool(standing.waiting()),
            "focus": any("repo/DE-1 has been stopped" in str(line) for line in lines),
            "needs-you": [one.owner for one in decisions if one.run] == ["person"],
            "catch-up": bool(catch_up.stuck(self.engine, {}, store.history(), [run])),
            "max_waiting": boardview.full_pile([run], [], 1) == "1 waiting on you",
        }

    def test_each_place_has_it_as_yours_only_with_no_chat(self):
        for chat in (True, False):
            with self.subTest(chat=chat):
                self.setUp()
                self.chat = chat
                self.stopped()
                self.assertEqual(self.listed(), dict.fromkeys(self.listed(), not chat))

    def test_only_a_principal_at_work_keeps_the_notice_from_you_and_the_work_item_stays(self):
        for name, chat, waits, wanted in (("no chat", False, True, 1), ("an unused chat", True, False, 1), ("a chat at work", True, True, 0)):
            with self.subTest(name):
                self.setUp()
                self.chat = chat
                if waits:
                    chat_wait(self.engine)
                self.sent(3)
                moves, said = list(self.source.moves), list(self.source.sent)
                self.answer()
                self.tick()
                self.tick()
                self.assertEqual(len(getattr(self.tools, "notes", [])), wanted)
                self.assertEqual((self.source.moves, self.source.sent), (moves, said))
                self.assertEqual(quarantine.outcomes(self.engine.store.history(), "repo", "DE-1"), [("skip", "")])

    def test_a_question_that_names_the_run_is_listed_with_a_chat_or_without(self):
        for chat in (True, False):
            with self.subTest(chat=chat):
                self.setUp()
                self.chat = chat
                self.stopped()
                card = self.root / "card.md"
                card.write_text(CARD + "Holds up: repo/DE-1 waits.\n", encoding="utf-8")
                asks.add(self.engine, str(card))
                (found,) = [one for one in asks.listing(self.engine, {}) if one.kind == "lead"]
                self.assertEqual(found.holds, ["repo/DE-1"])

    def test_a_chat_that_closes_or_opens_later_moves_it_at_the_next_tick(self):
        chat_wait(self.engine)
        self.stopped()
        for chat in (False, True, False):
            with self.subTest(chat=chat):
                self.chat = chat
                self.tick()
                self.assertEqual(self.listed(), dict.fromkeys(self.listed(), not chat))
        self.assertEqual(getattr(self.tools, "notes", []), [])  # the reminder tells of it, once


if __name__ == "__main__":
    unittest.main()

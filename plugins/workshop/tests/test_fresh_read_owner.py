"""Each place that lists what waits on you leaves out a fresh read only while a Principal chat runs: features/fresh_read.md."""

import isolation  # noqa: F401
import time
import unittest
from concurrent.futures import ThreadPoolExecutor

from test_fresh_read import Reading
from workshop import boardview, remind
from workshop.features import asks, focus

LATER = 3 * 3600


class Owner(Reading):
    def listed(self):
        """Whether each place has the stop as yours."""
        run, now, store = self.load(), time.time() + LATER, self.engine.store
        standing = boardview.Standing.of(store, self.engine.reviewable, now)
        reminded = []
        remind.notice(store, standing, now, lambda title, text: reminded.append(title))
        store.write(remind.NOTICED, {})  # so each call starts afresh
        with ThreadPoolExecutor() as pool:
            look = focus.Look(self.engine, {}, pool)
            look.now = now
            lines = [line for line in focus.stopped(look)]
        return {
            "board": boardview.heading(run) == "Needs you",
            "pull requests": boardview.pull_group({"move": "others"}, run) == "Needs you",
            "reminder": bool(reminded),
            "focus": any("repo/DE-1 has been stopped" in str(line) for line in lines),
            "needs-you": bool(asks.listing(self.engine, {})),
            "max_waiting": boardview.full_pile([run], [], 1) == "1 waiting on you",
        }

    def test_each_place_has_it_as_yours_only_with_no_chat(self):
        for chat in (True, False):
            with self.subTest(chat=chat):
                self.setUp()
                self.chat = chat
                self.stopped()
                self.assertEqual(self.listed(), dict.fromkeys(self.listed(), not chat))

    def test_with_no_chat_the_stop_sends_one_notice_and_leaves_the_work_item(self):
        for chat, wanted in ((True, 0), (False, 1)):
            with self.subTest(chat=chat):
                self.setUp()
                self.chat = chat
                self.sent(3)
                moves, said = list(self.source.moves), list(self.source.sent)
                self.answer()
                self.tick()
                self.tick()
                self.assertEqual(len(getattr(self.tools, "notes", [])), wanted)
                self.assertEqual((self.source.moves, self.source.sent), (moves, said))

    def test_a_chat_that_closes_or_opens_later_moves_it_at_the_next_tick(self):
        self.stopped()
        for chat in (False, True, False):
            with self.subTest(chat=chat):
                self.chat = chat
                self.tick()
                self.assertEqual(self.listed(), dict.fromkeys(self.listed(), not chat))
        self.assertEqual(getattr(self.tools, "notes", []), [])  # the reminder tells of it, once


if __name__ == "__main__":
    unittest.main()

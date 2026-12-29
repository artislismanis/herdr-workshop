"""A stop for a fresh read that the Principal settles sits under With the Principal: docs/reference/board.md, Groups and tabs."""

import isolation  # noqa: F401
import time
import unittest
from functools import partial

import test_owners
from workshop import owners
from workshop.boardview import Standing
from workshop.features import fresh_read


class FreshReadGroup(unittest.TestCase):
    setUp = test_owners.Owned.setUp
    fresh, session, save, cards, saved = test_owners.Owned.fresh, test_owners.Owned.session, test_owners.Owned.save, test_owners.Owned.cards, test_owners.Owned.saved

    def test_with_a_chat_the_stop_is_under_with_the_principal(self):
        self.session()
        self.save(reason="The fresh read of this run advises to drop.", reason_code="fresh-read")
        fresh_read.tick_ended(self.engine, self.cfg)
        standing = Standing.of(self.store, self.engine.reviewable, time.time()).take(self.cards(), partial(owners.owner_of, self.saved()))
        self.assertEqual([row.group for row in standing.rows], ["With the Principal"])


if __name__ == "__main__":
    unittest.main()

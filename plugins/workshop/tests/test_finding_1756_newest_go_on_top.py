"""The newest go of the person counts once each no turns out to be of no person. features/typed_go.md, "Who a no has to come from"."""

import isolation  # noqa: F401
import unittest

import test_typed_go as typed


def scheduled(text):
    return typed.user(text, None) | {"isMeta": True, "promptSource": "system", "turnOrigin": "scheduled"}


class NewestGoOnTop(typed.Typed):
    def test_an_older_go_never_takes_the_place_of_a_newer_one(self):
        for nos in (["wait with #1"], ["wait with #1", "please hold it"], ["wait with #1", "please hold it", "stop"]):
            with self.subTest(nos=nos):
                self.gate()
                self.type("approve #1")
                self.now += 1
                self.turn += 1
                self.heard(nos[0])
                self.type("send back #1: split it")
                self.now += 1
                for text in nos[1:]:
                    self.turn += 1
                    self.heard(text)
                self.write(*map(scheduled, nos))
                self.assertNotEqual(self.run_main("approve", "1")[0], 0)
                self.assertEqual(self.run_main("send-to", "1", "split it")[0], 0)


if __name__ == "__main__":
    unittest.main()

"""The note on the answers while the Hall of Fame and the credits roll (game_peek.credits_note): only once the League
count goes up by one in the Hall of Fame room; never from the title screen and CONTINUE. Offline, no ROM.

python -m unittest test_credits   (from src\\)"""
import unittest

from game_peek import CREDITS_NOTE, HALL_OF_FAME, PeekMixin


class FakeGame(PeekMixin):
    def __init__(self, gen):
        self.gen = gen

    def answer(self, league, where):
        return self.credits_note({"league": league, "map": where})


class CreditsTest(unittest.TestCase):
    def test_hall_of_fame(self):
        g = FakeGame(2)
        self.assertIsNone(g.answer(1, "Lances Room"))
        self.assertIsNone(g.answer(1, HALL_OF_FAME))         # (the champion's words in the room)
        self.assertEqual(g.answer(2, HALL_OF_FAME), CREDITS_NOTE[2])
        self.assertEqual(g.answer(2, HALL_OF_FAME), CREDITS_NOTE[2])   # (the credits: the same room)
        self.assertIsNone(g.answer(0, "map 0:0"))            # (reset: the title screen)
        self.assertIsNone(g.answer(2, HALL_OF_FAME))         # (CONTINUE: the save, made in that room)
        self.assertIsNone(g.answer(2, "New Bark Town"))

    def test_first_league_continue(self):
        # the first League: the title screen reads 0, the save loaded reads 1, in the Hall of Fame room
        g = FakeGame(2)
        self.assertIsNone(g.answer(0, "map 0:0"))
        self.assertIsNone(g.answer(1, HALL_OF_FAME))

    def test_gen1_says_wait(self):
        g = FakeGame(1)
        g.answer(0, HALL_OF_FAME)
        self.assertIn("surtout pas de reset", g.answer(1, HALL_OF_FAME))

    def test_other_generations(self):
        g = FakeGame(3)
        g.answer(0, HALL_OF_FAME)
        self.assertIsNone(g.answer(1, HALL_OF_FAME))
        self.assertIsNone(FakeGame(2).credits_note({"map": HALL_OF_FAME}))


if __name__ == "__main__":
    unittest.main()

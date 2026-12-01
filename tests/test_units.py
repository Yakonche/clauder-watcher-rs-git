"""src/units.py: the one size format, and the conversions the games make (checked against their own pages).

    .venv\\Scripts\\python -m unittest discover tests
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import units  # noqa: E402


def game_imperial(dm, hg):
    """pret pokeemerald ConvertMonHeightToString / ConvertMonWeightToString, written as the game writes them."""
    inches = dm * 10000 // 254
    if inches % 10 >= 5:
        inches += 10
    lbs = hg * 100000 // 4536
    if lbs % 10 >= 5:
        lbs += 10
    return [inches // 120 * 12 + inches % 120 // 10, lbs // 10]


class Units(unittest.TestCase):
    def test_imperial_of_is_the_games_own(self):
        for dm in range(0, 300):
            for hg in range(0, 10000, 13):
                self.assertEqual(units.imperial_of(dm, hg), game_imperial(dm, hg), (dm, hg))

    def test_pages_the_games_show(self):
        # Bulbasaur 0.7 m 6.9 kg = 2'04" 15.2 lbs; Mr. Mime 54.5 kg: 120.1 lbs (FR/LG's page; 120.2 with 2.2046)
        self.assertEqual(units.imperial_text(*units.imperial_of(7, 69)), ("2'04\"", "15.2 lbs."))
        self.assertEqual(units.imperial_of(13, 545)[1], 1201)
        self.assertEqual(units.metric_text(7, 69), ("0,7 m", "6,9 kg"))

    def test_metric_of_an_english_gen1_rom(self):
        # Red's Bulbasaur: 2'04" (28 inches), 15.0 lbs -> 7 dm (0.711), 68 hg (6.80)
        self.assertEqual(units.metric_of(28, 150), (7, 68))
        self.assertEqual(units.round_half_up(units.Fraction(5, 2)), 3)   # (round() gives 2)

    def test_one_format(self):
        self.assertEqual(units.size(dm=7, hg=69), {"height": 7, "weight": 69, "imperial": [28, 152], "own": ["metric"]})
        self.assertEqual(units.size(inches=28, lb10=150),
                         {"height": 7, "weight": 68, "imperial": [28, 150], "own": ["imperial"]})
        self.assertEqual(units.size(dm=7, hg=69, shown=[28, 152])["own"], ["metric", "imperial"])

    def test_ds_english_pages(self):
        self.assertEqual(units.imperial_from_page("2’04”", "15.2 lbs."), [28, 152])
        self.assertEqual(units.imperial_from_page("2'04\"", "15.2 lbs."), [28, 152])   # (Gen 5)
        self.assertIsNone(units.imperial_from_page("0,7 m", "6,9 kg"))


class OwnSize(unittest.TestCase):
    def test_the_other_languages_own_pair_wins(self):
        import pokedex
        red = {"height": 7, "weight": 68, "imperial": [28, 150], "own": ["imperial"]}
        rouge = {"height": 7, "weight": 69, "imperial": [28, 152], "own": ["metric"]}
        pokedex.take_own_size(red, rouge)   # (English Red shown in French: the French game's 6,9 kg)
        self.assertEqual((red["height"], red["weight"], red["imperial"]), (7, 69, [28, 150]))
        rouge2 = {"height": 7, "weight": 69, "imperial": [28, 152], "own": ["metric"]}
        pokedex.take_own_size(rouge2, {"height": 7, "weight": 68, "imperial": [28, 150], "own": ["imperial"]})
        self.assertEqual(rouge2["imperial"], [28, 150])   # (French Red shown in English: Red's own 15.0 lbs)


if __name__ == "__main__":
    unittest.main()

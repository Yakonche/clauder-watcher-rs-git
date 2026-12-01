"""Shiny Pokémon: the games' tests (src/shiny.py), the agent's ENEMY line, catch's ball for one.

    .venv\\Scripts\\python -m unittest discover tests
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import balls     # noqa: E402
import play      # noqa: E402
import pokerus   # noqa: E402
import shiny     # noqa: E402


class Tests(unittest.TestCase):
    def test_gen2_dvs(self):
        self.assertTrue(shiny.gen2(0xAAAA))    # (the Lake of Rage's red Gyarados: attack 10, the rest 10)
        for attack in (2, 3, 6, 7, 10, 11, 14, 15):
            self.assertTrue(shiny.gen2(attack << 12 | 0xAAA), attack)
        for attack in (0, 1, 4, 5, 8, 9, 12, 13):
            self.assertFalse(shiny.gen2(attack << 12 | 0xAAA), attack)
        self.assertFalse(shiny.gen2(0xABAA))   # (defence 11)

    def test_gen3_to_5_ids(self):
        self.assertTrue(shiny.from_ids(0x12345678, 0x12345678))   # (the halves cancel out)
        self.assertTrue(shiny.from_ids(0x00000000, 0x00000007))
        self.assertFalse(shiny.from_ids(0x00000000, 0x00000008))
        self.assertFalse(shiny.from_ids(0x0000BEEF, 0x12345678))

    def test_enemy_line_note(self):
        # (the whole ENEMY line, "déjà capturé · ★ CHROMATIQUE...", seen on Crystal's red Gyarados in a dev copy)
        self.assertIn("CHROMATIQUE : à capturer même si l'espèce est déjà prise", play.shiny_note({"shiny": True}, 1))
        self.assertIn("ne se capture pas", play.shiny_note({"shiny": True}, 2))
        self.assertEqual(play.shiny_note({"shiny": False}, 1), "")
        self.assertEqual(play.shiny_note({}, 1), "")

    def test_catch_takes_the_best_chance_for_a_shiny(self):
        rws = [{"key": "poke", "chance": 0.30, "price": 200, "qty": 20},
               {"key": "great", "chance": 0.33, "price": 600, "qty": 5},
               {"key": "ultra", "chance": 0.45, "price": 1200, "qty": 3},
               {"key": "master", "chance": 1.0, "price": None, "qty": 1}]
        self.assertEqual(balls.pick(rws, rare=True)["key"], "ultra")   # (never the Master Ball)
        self.assertNotEqual(balls.pick(rws)["key"], "master")


class Pictures(unittest.TestCase):
    def test_a_shiny_card_takes_the_shiny_picture_when_written(self):
        import tempfile
        from pathlib import Path

        import icons
        saved = icons.ICONS
        with tempfile.TemporaryDirectory() as tmp:
            icons.ICONS = Path(tmp)
            try:
                (Path(tmp) / "g").mkdir()
                (Path(tmp) / "g" / "130.png").write_bytes(b"")
                self.assertTrue(icons.path("g", 130, shiny=True).endswith("130.png"))   # (none written: the normal)
                (Path(tmp) / "g" / "130s.png").write_bytes(b"")
                self.assertTrue(icons.path("g", 130, shiny=True).endswith("130s.png"))
                self.assertTrue(icons.path("g", 130).endswith("130.png"))
                self.assertIsNone(icons.path("g", 131))
            finally:
                icons.ICONS = saved

    def test_gen2_shiny_pair(self):
        rom_path = None
        try:
            import games
            rom_path = games.rom_path("cristal")
        except Exception:   # noqa: BLE001
            pass
        if not rom_path or not rom_path.exists():
            self.skipTest("no Crystal ROM")
        import icons
        rom = rom_path.read_bytes()
        normal, shiny_ = icons.gen2_fronts("cristal", rom), icons.gen2_fronts("cristal", rom, shiny=True)
        self.assertEqual(len(shiny_), 251)
        # Gyarados: blue, its shiny red (the Lake of Rage's)
        r, g, b = [int(v) for v in sorted(normal[130][0].getdata(), key=lambda p: -p[3] * (p[2] - p[0]))[0][:3]]
        self.assertGreater(b, r)
        r, g, b = [int(v) for v in sorted(shiny_[130][0].getdata(), key=lambda p: -p[3] * (p[0] - p[2]))[0][:3]]
        self.assertGreater(r, b)


class Pokerus(unittest.TestCase):
    def test_the_byte(self):
        self.assertIsNone(pokerus.state(0))        # never had it
        self.assertIsNone(pokerus.state(None))     # not read
        self.assertEqual(pokerus.state(0x13), "infected")   # strain 1, 3 days left
        self.assertEqual(pokerus.state(0x01), "infected")
        self.assertEqual(pokerus.state(0x10), "cured")      # a strain, no days left
        self.assertEqual(pokerus.state(0xF0), "cured")


if __name__ == "__main__":
    unittest.main()

"""icons_shiny5: the Gen 5 battle palettes, normal and shiny, read from the ROM (offline; skipped without the ROM)."""
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("CLAUDE_POKEMON_NO_ICONS", "1")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import games          # noqa: E402
import icons_shiny5   # noqa: E402


def _have(name):
    try:
        return Path(games.rom_path(name)).exists()
    except Exception:
        return False


def _redness(colours):
    """How much redder than blue the 15 drawn colours are, on average."""
    return sum(r - b for r, g, b in colours[1:]) / 15


@unittest.skipUnless(_have("noire"), "no Pokémon Noire ROM")
class TestNoire(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pals = icons_shiny5.palettes("noire")

    def test_all_species(self):
        self.assertEqual(sorted(self.pals), list(range(1, 650)))
        for dex, (normal, shiny) in self.pals.items():
            self.assertEqual((len(normal), len(shiny)), (16, 16), dex)
            self.assertTrue(all(len(c) == 3 and all(0 <= v <= 255 for v in c) for c in normal + shiny), dex)

    def test_gyarados_red_when_shiny(self):
        normal, shiny = self.pals[130]
        self.assertGreater(_redness(shiny), _redness(normal) + 30)
        self.assertLess(_redness(normal), 0)            # the normal one is blue

    def test_charizard_dark_when_shiny(self):
        normal, shiny = self.pals[6]
        self.assertLess(sum(map(sum, shiny[1:])), sum(map(sum, normal[1:])))


@unittest.skipUnless(_have("white2"), "no Pokémon White 2 ROM")
class TestWhite2(unittest.TestCase):
    def test_count(self):
        self.assertEqual(len(icons_shiny5.palettes("white2")), 649)


class TestNotUnderstood(unittest.TestCase):
    def test_unknown_game_is_empty(self):
        self.assertEqual(icons_shiny5.palettes("no-such-game"), {})

    @unittest.skipUnless(_have("platinum"), "no Pokémon Platinum ROM")
    def test_gen4_rom_is_empty(self):
        self.assertEqual(icons_shiny5.palettes("platinum"), {})


if __name__ == "__main__":
    unittest.main()

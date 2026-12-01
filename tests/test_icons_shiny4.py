"""Gen 4 shiny front pics (src/icons_shiny4.py), read offline from the ROMs; skipped when a ROM is not there.

    .venv\\Scripts\\python -m unittest tests.test_icons_shiny4
"""
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("CLAUDE_POKEMON_NO_ICONS", "1")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import numpy as np   # noqa: E402

import games   # noqa: E402
import icons_shiny4   # noqa: E402


def _rom(name):
    try:
        return Path(games.rom_path(name)).exists()
    except Exception:
        return False


def _mean(img):
    """Mean RGB of the drawn pixels."""
    a = np.asarray(img).astype(float)
    return a[a[:, :, 3] > 0][:, :3].mean(axis=0)


@unittest.skipUnless(_rom("platine"), "no Platine ROM")
class Platine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shiny = icons_shiny4.shiny_fronts("platine")
        cls.normal = icons_shiny4.fronts("platine", shiny=False)

    def test_count(self):
        self.assertEqual(sorted(self.shiny), list(range(1, 494)))

    def test_gyarados(self):
        # Shiny Gyarados is red, the normal one blue.
        r, g, b = _mean(self.shiny[130])
        self.assertGreater(r, b + 30)
        r, g, b = _mean(self.normal[130])
        self.assertGreater(b, r + 30)

    def test_same_drawing(self):
        # Only the palette changes: same box, same transparent pixels.
        for dex in (1, 6, 130, 487, 493):
            s, n = np.asarray(self.shiny[dex]), np.asarray(self.normal[dex])
            self.assertEqual(s.shape, n.shape)
            self.assertTrue((s[:, :, 3] == n[:, :, 3]).all())

    def test_picture(self):
        img = self.shiny[6]
        self.assertEqual(img.mode, "RGBA")
        self.assertLessEqual(max(img.size), 80)
        a = np.asarray(img)[:, :, 3]
        self.assertTrue(a[0].any() and a[-1].any() and a[:, 0].any() and a[:, -1].any())   # cut to the drawn box
        self.assertGreater((a == 0).sum(), 0)                                               # transparent background

    def test_female_only(self):
        # Chansey has no male front file: drawn from the female one.
        self.assertIn(113, self.shiny)


@unittest.skipUnless(_rom("diamant") and _rom("heartgold"), "no Diamant / HeartGold ROM")
class OtherGames(unittest.TestCase):
    def test_count_and_charizard(self):
        # D/P decrypt from the end, HG/SS from the start: both must read; shiny Charizard is dark (black body).
        for name in ("diamant", "heartgold"):
            shiny = icons_shiny4.shiny_fronts(name)
            self.assertEqual(len(shiny), 493, name)
            self.assertLess(_mean(shiny[6]).mean(), _mean(icons_shiny4.fronts(name, shiny=False)[6]).mean(), name)


class NoRom(unittest.TestCase):
    def test_unknown_game(self):
        self.assertEqual(icons_shiny4.shiny_fronts("no-such-game"), {})


if __name__ == "__main__":
    unittest.main()

"""The forms' pictures (src/icons.py `form_pics`, `forms`): read offline from the ROMs (skipped when a ROM is not
there), written into a temporary folder.

    .venv\\Scripts\\python -m unittest tests.test_icons_forms
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("CLAUDE_POKEMON_NO_ICONS", "1")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import numpy as np   # noqa: E402
from PIL import Image   # noqa: E402

import games   # noqa: E402
import icons   # noqa: E402


def _rom(name):
    try:
        return Path(games.rom_path(name)).exists()
    except Exception:
        return False


def _all_different(test, pics):
    seen = [np.asarray(img).tobytes() for img, _ in pics]
    test.assertEqual(len(set(seen)), len(seen))


class Tables(unittest.TestCase):
    def test_indices(self):
        # (form n = index of form 1 + n - 1; the archives' contact sheets)
        k, n = icons.G4_FORMS[479]
        self.assertEqual((k + n - 2, n), (539, 6))                 # Mow Rotom, the last one of Platinum
        self.assertEqual(icons.G4_FORMS[421][0], 543)              # Cherrim Sunshine, HG/SS only
        self.assertEqual(icons.G5_FORMS[201], (652, 28))           # Unown B..? in Black / White
        self.assertEqual(icons.G5_FORMS_B2W2[201], (685, 28))      # 33 more in Black 2 / White 2
        self.assertEqual(icons.G5_FORMS_B2W2[645][0], 742)         # Therian Landorus
        self.assertEqual(icons.G5_FORMS_B2W2[649], (747, 5))       # Genesect's 4 drives


@unittest.skipUnless(_rom("cristal"), "no Cristal ROM")
class Gen2(unittest.TestCase):
    def test_unown_letters(self):
        pics, shiny = icons.form_pics("cristal", 2)
        self.assertEqual(sorted(pics), [(201, f) for f in range(26)])   # (A..Z: the front pics, A too)
        self.assertEqual(sorted(shiny), sorted(pics))
        _all_different(self, list(pics.values()))
        front = icons.gen2_fronts("cristal", games.rom_path("cristal").read_bytes())[201]   # (Unown's front pic is A's)
        self.assertEqual(np.asarray(pics[201, 0][0]).tobytes(), np.asarray(front[0]).tobytes())


@unittest.skipUnless(_rom("emerald"), "no Emeraude ROM")
class Gen3(unittest.TestCase):
    def test_unown_letters(self):
        pics, shiny = icons.form_pics("emerald", 3)
        self.assertEqual(sorted(pics), [(201, f) for f in range(1, 28)])   # (B..Z ! ?)
        _all_different(self, pics.values())
        self.assertEqual(pics[201, 1][0].size, (32, 32))


@unittest.skipUnless(_rom("platine") and _rom("diamant"), "no Platine / Diamant ROM")
class Gen4(unittest.TestCase):
    def test_platinum_and_diamond(self):
        pt, _ = icons.form_pics("platine", 4)
        self.assertIn((479, 5), pt)
        self.assertIn((487, 1), pt)
        self.assertNotIn((351, 1), pt)      # (Castform's forms: HG/SS only)
        dp, _ = icons.form_pics("diamant", 4)
        self.assertIn((423, 1), dp)
        self.assertNotIn((487, 1), dp)      # (no Origin Forme in Diamond)
        _all_different(self, [pt[479, f] for f in range(1, 6)])


@unittest.skipUnless(_rom("noire2"), "no Noire 2 ROM")
class Gen5(unittest.TestCase):
    def test_black2(self):
        pics, _ = icons.form_pics("noire2", 5)
        self.assertIn((641, 1), pics)
        self.assertIn((649, 4), pics)
        self.assertNotIn((649, 5), pics)
        # Therian Tornadus is green like the Incarnate one (the palette byte at index + 2)
        a = np.asarray(pics[641, 1][0]).astype(float)
        r, g, b = a[a[:, :, 3] > 0][:, :3].mean(axis=0)
        self.assertGreater(g, b)


class Writing(unittest.TestCase):
    def setUp(self):
        self.saved = icons.ICONS, icons.form_pics
        self.tmp = tempfile.TemporaryDirectory()
        icons.ICONS = Path(self.tmp.name)
        (icons.ICONS / "g").mkdir()

    def tearDown(self):
        icons.ICONS, icons.form_pics = self.saved
        self.tmp.cleanup()

    def test_files_and_form_0(self):
        img = Image.new("RGBA", (32, 32))
        Image.new("RGBA", (32, 32), (1, 2, 3, 255)).save(icons.ICONS / "g" / "201.png")
        img.save(icons.ICONS / "g" / "201b.png")
        icons.form_pics = lambda name, gen, rom=None: ({(201, 1): (img, img)}, {(201, 1): (img, img)})
        self.assertEqual(icons.forms("g", 4), 1)
        got = sorted(p.name for p in (icons.ICONS / "g" / icons.FORMS).iterdir())
        self.assertEqual(got, ["201-0.png", "201-0b.png", "201-1.png", "201-1b.png", "201-1s.png", "201-1sb.png"])
        self.assertEqual(Image.open(icons.ICONS / "g" / icons.FORMS / "201-0.png").getpixel((0, 0)), (1, 2, 3, 255))
        self.assertTrue((icons.ICONS / "g" / icons.FORMS_DONE).exists())

    def test_never_raises(self):
        def broken(name, gen, rom=None):
            raise ValueError("not understood")
        icons.form_pics = broken
        self.assertEqual(icons.forms("g", 3), 0)
        self.assertTrue((icons.ICONS / "g" / icons.FORMS_DONE).exists())   # (not tried again at each start)
        self.assertFalse((icons.ICONS / "g" / icons.FORMS).exists())


if __name__ == "__main__":
    unittest.main()

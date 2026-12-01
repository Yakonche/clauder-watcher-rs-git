"""icons_shiny3: Gen 3 battle front pics in their shiny palette, read from the ROMs (offline; skipped without the ROM).

python -m unittest test_icons_shiny3   (from src\\)"""
import os
import unittest

os.environ.setdefault("CLAUDE_POKEMON_NO_ICONS", "1")

import numpy as np  # noqa: E402

import games  # noqa: E402
import icons_shiny3  # noqa: E402

GEN3 = [n for n, g in games.GAMES.items() if g["gen"] == 3 and g["platform"] == "gba" and not g.get("blind")]


def rom_of(name):
    try:
        p = games.rom_path(name)
    except Exception:  # noqa: BLE001
        return None
    return p.read_bytes() if p and p.exists() else None


def mean_rgb(img):
    a = np.array(img)
    return a[a[:, :, 3] > 0][:, :3].mean(axis=0)


class LZ77Test(unittest.TestCase):
    def test_literals_and_reference(self):
        # "ab" then a back reference of 4 bytes, distance 2: "ababab"
        data = bytes([0x10, 6, 0, 0, 0b00100000, ord("a"), ord("b"), 0x10, 0x01])
        self.assertEqual(icons_shiny3.lz77(data, 0), b"ababab")

    def test_not_lz77(self):
        with self.assertRaises(ValueError):
            icons_shiny3.lz77(b"\x11\x20\x00\x00" + bytes(40), 0)


class PalettesTest(unittest.TestCase):
    def check_game(self, name):
        if rom_of(name) is None:
            self.skipTest(f"no ROM for {name}")
        pals = icons_shiny3.palettes(name)
        self.assertEqual(sorted(pals), list(range(1, 387)))
        for dex, (normal, shiny) in pals.items():
            self.assertEqual((len(normal), len(shiny)), (16, 16), dex)
            self.assertTrue(all(len(c) == 3 and all(0 <= v <= 255 for v in c) for c in normal + shiny), dex)
        # Gyarados: shiny redder than normal (its body colours 4-8: blue normally, red when shiny)
        normal, shiny = (np.array(p[4:9], float) for p in pals[130])
        self.assertGreater((shiny[:, 0] - shiny[:, 2]).mean(), (normal[:, 0] - normal[:, 2]).mean() + 60)
        self.assertGreater(normal[:, 2].mean(), normal[:, 0].mean())
        # Charizard: its shiny palette is darker; Rayquaza: green normally, black when shiny
        self.assertLess(np.array(pals[6][1][1:]).mean(), np.array(pals[6][0][1:]).mean())
        self.assertLess(np.array(pals[384][1][1:6]).mean(), np.array(pals[384][0][1:6]).mean())
        # the palettes are the front pics' ones (same as shiny_fronts: shiny Gyarados drawn in red)
        self.assertNotEqual(pals[130][0], pals[130][1])

    def test_emerald(self):
        self.check_game("emerald_en")

    def test_emeraude(self):
        self.check_game("emerald")

    def test_firered(self):
        self.check_game("firered_en")

    def test_ruby(self):
        self.check_game("ruby")

    def test_every_gen3_game(self):
        for name in GEN3:
            with self.subTest(name=name):
                if rom_of(name) is None:
                    continue
                self.assertEqual(len(icons_shiny3.palettes(name)), 386)

    def test_recolour_gyarados_icon(self):
        name = "emerald_en"
        rom = rom_of(name)
        if rom is None:
            self.skipTest(f"no ROM for {name}")
        import icons
        icon = icons.gen3(name, rom)[130][0]   # (reads the ROM only, writes nothing)
        normal, shiny = icons_shiny3.palettes(name)[130]
        use = icons_shiny3.colour_use(name)[130]
        self.assertEqual(len(use), 16)
        out = icons.recolour(icon, normal, shiny, use)
        self.assertEqual(out.size, icon.size)
        self.assertTrue((np.array(out)[:, :, 3] == np.array(icon.convert("RGBA"))[:, :, 3]).all())  # same shape
        before, after = mean_rgb(icon.convert("RGBA")), mean_rgb(out)
        self.assertGreater(after[0] - after[2], before[0] - before[2] + 40)  # blue -> red

    def test_not_understood(self):
        self.assertEqual(icons_shiny3.palettes("no such game"), {})
        self.assertEqual(icons_shiny3.colour_use("no such game"), {})
        with self.assertRaises(ValueError):
            icons_shiny3.rom_palettes(bytes(0x10000))


class ShinyFrontsTest(unittest.TestCase):
    def check_game(self, name):
        rom = rom_of(name)
        if rom is None:
            self.skipTest(f"no ROM for {name}")
        shiny, normal = icons_shiny3.fronts(rom), icons_shiny3.fronts(rom, shiny=False)
        self.assertEqual(len(shiny), 386)
        self.assertEqual(sorted(shiny), list(range(1, 387)))
        for dex, img in shiny.items():
            self.assertEqual(img.mode, "RGBA")
            self.assertTrue(img.width <= 64 and img.height <= 64, dex)
            a = np.array(img)
            # cut to the drawn box: every border row / column holds a drawn pixel
            for edge in (a[0, :, 3], a[-1, :, 3], a[:, 0, 3], a[:, -1, 3]):
                self.assertTrue(edge.any(), dex)
            self.assertEqual(img.size, normal[dex].size)
        # Gyarados: blue, shiny red
        r, g, b = mean_rgb(normal[130])
        self.assertGreater(b, r)
        r, g, b = mean_rgb(shiny[130])
        self.assertGreater(r, b + 40)
        # Rayquaza: green, shiny black
        r, g, b = mean_rgb(normal[384])
        self.assertGreater(g, r)
        self.assertLess(mean_rgb(shiny[384]).mean(), mean_rgb(normal[384]).mean())
        # Charizard: orange, shiny dark
        self.assertGreater(mean_rgb(normal[6])[0], mean_rgb(shiny[6])[0] + 40)

    def test_emerald(self):
        self.check_game("emerald_en")

    def test_emeraude(self):
        self.check_game("emerald")

    def test_firered(self):
        self.check_game("firered_en")

    def test_rougefeu(self):
        self.check_game("firered")

    def test_ruby(self):
        self.check_game("ruby")

    def test_every_gen3_game(self):
        for name in GEN3:
            with self.subTest(name=name):
                if rom_of(name) is None:
                    continue
                self.assertEqual(len(icons_shiny3.shiny_fronts(name)), 386)

    def test_not_gen3(self):
        self.assertEqual(icons_shiny3.shiny_fronts("crystal" if "crystal" in games.GAMES else "nothing"), {})
        self.assertEqual(icons_shiny3.shiny_fronts("no such game"), {})

    def test_bad_rom(self):
        with self.assertRaises(ValueError):
            icons_shiny3.find_tables(bytes(0x10000))


if __name__ == "__main__":
    unittest.main()

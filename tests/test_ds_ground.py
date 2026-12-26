"""The DS minimap's colours drawn from the ROM: textures, a model's shapes, the picture, the pieces' colours."""
import struct
import sys
import time
import types
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import ds_ground  # noqa: E402
import ds_model  # noqa: E402


def entries(names, data):
    """A Nitro dictionary (rom4.nitro_dict): its names and their data, all of one size."""
    n, unit = len(names), len(data[0])
    head = bytes((0, n)) + struct.pack("<HHH", 0, 8, 8)
    return (head + struct.pack("<HH", unit, 4 + unit * n) + b"".join(data)
            + b"".join(s.encode().ljust(16, b"\0") for s in names))


def btx(textures, palettes):
    """A BTX0 file. textures: {name: (format, 8 << w, 8 << h, clear, bytes)}, palettes: {name: colours}."""
    texels, tex = b"", []
    for fmt, w, h, clear, raw in textures.values():
        tex.append(struct.pack("<II", len(texels) >> 3 | w << 20 | h << 23 | fmt << 26 | clear << 29, 0))
        texels += raw.ljust(-(-len(raw) // 8) * 8, b"\0")
    colours, pal = b"", []
    for c in palettes.values():
        pal.append(struct.pack("<HH", len(colours) >> 3, 0))
        colours += struct.pack(f"<{len(c)}H", *c).ljust(-(-len(c) // 4) * 8, b"\0")
    a, b = entries(textures, tex), entries(palettes, pal)
    at_b = 0x3C + len(a)
    at_t = at_b + len(b)
    head = bytearray(0x3C)
    head[:4] = b"TEX0"
    struct.pack_into("<H", head, 0xE, 0x3C)
    struct.pack_into("<I", head, 0x14, at_t)
    struct.pack_into("<II", head, 0x34, at_b, at_t + len(texels))
    return b"BTX0" + struct.pack("<HHIHHI", 0xFEFF, 1, 0, 16, 1, 0x14) + bytes(head) + a + b + texels + colours


RED, GREEN, BLUE = 31, 31 << 5, 31 << 10


class TextureTest(unittest.TestCase):
    def test_formats(self):
        t = ds_model.Textures(btx({"sixteen": (3, 0, 0, 1, bytes([0x10] * 32)), "alpha": (6, 0, 0, 0, bytes([31 << 3 | 2] * 64)),
                                   "direct": (7, 0, 0, 0, struct.pack("<64H", *[0x8000 | BLUE] * 64))},
                                  {"p": (RED, GREEN, BLUE, 0)}))
        self.assertEqual(t.image("sixteen", "p")[0, :2].tolist(), [[255, 0, 0, 0], [0, 255, 0, 255]])
        self.assertEqual(t.image("alpha", "p")[3, 3].tolist(), [0, 0, 255, 255])
        self.assertEqual(t.image("direct", None)[7, 7].tolist(), [0, 0, 255, 255])
        self.assertIsNone(t.image("not there", "p"))
        self.assertIsNone(t.image("sixteen", "not there"))
        self.assertEqual(ds_model.Textures(b"nothing").tex, {})

    def test_repeats(self):
        v = np.arange(-2, 10)
        one = np.ones(12, int)
        self.assertEqual(ds_model.repeat(v, 4, one * 0, one * 0).tolist(), [0, 0, 0, 1, 2, 3, 3, 3, 3, 3, 3, 3])
        self.assertEqual(ds_model.repeat(v, 4, one, one * 0).tolist(), [2, 3, 0, 1, 2, 3, 0, 1, 2, 3, 0, 1])
        self.assertEqual(ds_model.repeat(v, 4, one, one * 4).tolist(), [1, 0, 0, 1, 2, 3, 3, 2, 1, 0, 0, 1])


def shape(words):
    """A Model of one shape given by its commands [(op, words...)], one untextured material."""
    m = ds_model.Model(b"")
    data = b""
    for op, *w in words:
        data += bytes((op, 0, 0, 0)) + struct.pack(f"<{len(w)}I", *(v & 0xFFFFFFFF for v in w))
    m.lists = [data]
    m.materials = [{"tex": None, "pal": None, "diffuse": 0x7FFF, "own": 0, "alpha": 31, "cull": 3, "wrap": 3,
                    "size": (8, 8), "matrix": (1, 1, 0, 0)}]
    m.shape(0, 0, np.eye(4), {}, 1.0)
    return m


def square(size, y, colour):
    """A flat square of `size` units round 0, 0 at height y (a quad: VTX_16)."""
    a, v = [], size // 2 * 4096 // 64   # (scaled by 64 below: 16-bit places reach 8 units)
    for x, z in ((-v, -v), (-v, v), (v, v), (v, -v)):
        a.append((0x23, (x & 0xFFFF) | (y * 64 & 0xFFFF) << 16, z & 0xFFFF))
    m = shape([(0x40, 1), (0x20, colour), *a, (0x41,)])
    m.faces = [(mat, p * 64, t, c) for mat, p, t, c in m.faces]
    return m


class DrawTest(unittest.TestCase):
    def test_a_quad_is_two_triangles(self):
        (_, p, _, c), = square(16, 0, RED).faces
        self.assertEqual(p.shape, (2, 3, 3))
        self.assertEqual((p[..., 0].min(), p[..., 2].max()), (-8, 8))
        self.assertEqual(c[0, 0].tolist(), [1, 0, 0])

    def test_the_nearest_shows_and_a_height_leans_north(self):
        s = ds_model.Scene()
        s.add(square(64, 0, RED), ())
        s.add(square(16, 16, GREEN), ())
        pic, low, seen = s.draw((-32, -32, 32), 64, 1, 0)
        self.assertTrue(seen.all())
        self.assertEqual((pic[32, 32].tolist(), pic[4, 4].tolist()), ([0, 255, 0], [255, 0, 0]))
        self.assertEqual((low[32, 32], low[4, 4]), (16, 0))
        pic, _, _ = s.draw((-32, -32, 32), 64, 1, 1)     # (16 high, seen 16 further north)
        self.assertEqual((pic[16, 32].tolist(), pic[32, 32].tolist()), ([0, 255, 0], [255, 0, 0]))

    def test_nothing(self):
        self.assertFalse(ds_model.Scene().draw((-1, -1, 1), 8, 4, 0)[2].any())


class FakeSource:
    """Pieces all of one colour: the file's number; file 9 has no texture for a half of it."""
    def area(self, n, season=0):
        return None if n == 7 else (0, 0, True)

    def ground(self, n):
        if n != 9:
            return square(512, 0, n)
        m = square(256, 0, RED)
        m.materials.append({**m.materials[0], "tex": "lost"})
        m.faces.append((1, *m.faces[0][1:]))
        return m

    def map_textures(self, area):
        return types.SimpleNamespace(image=lambda tex, pal: None)

    def buildings(self, n, area):
        return []

    def walls(self, n):
        return np.zeros((32, 32), bool)


class GroundTest(unittest.TestCase):
    def ground(self):
        g = ds_ground.Ground("no file", "pt")
        g.src = FakeSource()
        return g

    def test_pieces(self):
        g, day = self.ground(), ds_ground.ds_photo.DAY
        cells = {(2, 1): ((((0, 0), (RED, 0)),), 0, 0), (3, 1): ((((0, 0), (GREEN, 0)),), 0, 0)}
        got, lost = g.colours(cells, day, wait=True)
        self.assertFalse(lost)
        self.assertEqual((len(got), got[64, 32], got[127, 63]), (2048, 0xFF0000, 0x00FF00))
        half = 31 << 36 | 31 << 30 | 31 << 24
        self.assertEqual(g.colours(cells, half)[0][64, 32], 0x7F0000)     # (the light of now, nothing drawn again)

    def test_what_cannot_be_drawn(self):
        g, day = self.ground(), ds_ground.ds_photo.DAY
        got, lost = g.colours({(0, 0): ((((0, 0), (RED, 0)),), 7, 0)}, day, wait=True)   # (no such area)
        self.assertEqual((got, lost), ({}, True))
        got, lost = g.colours({(0, 0): ((((0, 0), (9, 0)),), 0, 0)}, day, wait=True)     # (a texture missing)
        self.assertTrue(lost)
        self.assertEqual((len(got), got[16, 16], (0, 0) in got), (256, 0xFF0000, False))

    def test_the_game_does_not_wait(self):
        g = self.ground()
        g.src.area = lambda n, season=0: time.sleep(.3)
        t = time.time()
        self.assertEqual(g.colours({(0, 0): ((((0, 0), (RED, 0)),), 0, 0)}, 0), ({}, False))
        self.assertLess(time.time() - t, .2)

    def test_round_about(self):
        files = [5, 6, None, 8]
        got = ds_ground.round_about({(0, 0), (0, 1), (5, 5)}, 2, 2, lambda k: files[k], lambda k: 8 * k)
        self.assertEqual(got, {(0, 0): (((0, 0), (5, 0)), ((1, 0), (6, 8)), ((1, 1), (8, 24)))})

    def test_seasons(self):
        four = [struct.unpack("<2H6B", struct.pack("<2H6B", 0, k, 0, 0, 1, 0x20 + k, 0, 1)) for k in range(4)]
        self.assertTrue(ds_ground.is_seasons(four))
        self.assertFalse(ds_ground.is_seasons(four[1:] + four[:1]))
        self.assertFalse(ds_ground.is_seasons(four[:3]))


if __name__ == "__main__":
    unittest.main()

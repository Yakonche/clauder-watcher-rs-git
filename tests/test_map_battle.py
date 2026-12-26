"""A Gen 4 map in a battle: the game unloads its terrain, the window's map takes it from the ROM."""
import struct
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import ram4_field  # noqa: E402
import rom4  # noqa: E402


def narc(files):
    """A NARC archive holding `files` (bytes each)."""
    table, data = b"", b""
    for f in files:
        table += struct.pack("<II", len(data), len(data) + len(f))
        data += f
    btaf = b"BTAF" + struct.pack("<II", 12 + len(table), len(files)) + table
    btnf = b"BTNF" + struct.pack("<I", 16) + bytes(8)
    gmif = b"GMIF" + struct.pack("<I", 8 + len(data)) + data
    return b"NARC" + struct.pack("<HHIHH", 0xFFFE, 0x100, 16 + len(btaf) + len(btnf) + len(gmif), 16, 3) + btaf + btnf + gmif


class OneFile(rom4.Rom):
    """A ROM whose only file, whatever its path, is `data`."""

    def __init__(self, data):
        self.fat, self.d = 0, struct.pack("<II", 8, 8 + len(data)) + data

    def read(self, at, n):
        return self.d[at:at + n]

    def find(self, parts, folder=0):
        return 0


class Part(unittest.TestCase):
    def test_one_file_alone(self):
        files = [b"abcd", b"", b"0123456789ab", b"z" * 40]
        data = narc(files)
        self.assertEqual(rom4.narc(data), files)
        rom = OneFile(data)
        self.assertEqual([rom.part("a/b", n) for n in range(4)], files)
        self.assertEqual((rom.part("a/b", 4), rom.part("a/b", -1)), (b"", b""))
        self.assertEqual(OneFile(b"not an archive at all").part("a", 0), b"")


class Field(ram4_field.Gen4Field):
    """A field of 3 x 2 pieces, maps and heights named in its matrix, the player at `me`."""
    H_SIZE = 24

    class map_header:   # noqa: N801
        @staticmethod
        def get(mem, field, at):
            return 7

    def __init__(self, family, me):
        self.family, self.name, self.me = family, "x", me

    def ram(self):
        return None

    def map_id(self):
        return 5

    def headers(self):
        return 100

    def player(self):
        return (255, 0, *self.me, 0)

    def matrix_file(self, mx):
        assert mx == 7
        return bytes((3, 2, 1, 1, 2)) + b"ab" + bytes(12) + bytes(6) + struct.pack("<6H", 0, 1, 2, 3, 4, 9)


class RomLand(unittest.TestCase):
    def setUp(self):
        self.old = rom4.Rom, ram4_field.games.rom_path
        ram4_field.games.rom_path = lambda name: name

    def tearDown(self):
        rom4.Rom, ram4_field.games.rom_path = self.old

    def land(self, family, me):
        extra = struct.pack("<HH", 0x1234, 6) + b"sounds" if family == "hgss" else b""
        files = [struct.pack("<4I", 2048, 0, 0, 0) + extra + np.full(1024, 10 + n, "<u2").tobytes() for n in range(5)]
        rom4.Rom = lambda path: OneFile(narc(files))
        f = Field(family, me)
        pieces, width, x, z = f.rom_land()
        self.assertEqual((width, x, z), (3, 0, 0))
        return f, {k: int(p[0, 0]) for k, p in pieces.items() if (p == p[0, 0]).all() and p.shape == (32, 32)}

    def test_the_four_pieces_around_the_player(self):
        for family in ("pt", "dp", "hgss"):
            self.assertEqual(self.land(family, (30, 20))[1], {0: 10, 1: 11, 3: 13, 4: 14})
            self.assertEqual(self.land(family, (3, 3))[1], {0: 10})

    def test_a_file_that_is_not_there(self):   # (piece 5: file 9 of 5)
        f, got = self.land("pt", (78, 40))
        self.assertEqual(got, {1: 11, 2: 12, 4: 14})
        self.assertEqual(f.tile(f.rom_land(), 70, 3), 12)
        self.assertIsNone(f.tile(f.rom_land(), 70, 40))

    def test_no_player_no_land(self):
        f = Field("pt", (1, 1))
        f.player = lambda: None
        self.assertEqual(f.rom_land()[0], {})


if __name__ == "__main__":
    unittest.main()

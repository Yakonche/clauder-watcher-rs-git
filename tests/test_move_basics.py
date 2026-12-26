"""The moves' power, type, accuracy and PP read from the DS ROM's table (damage_ds.move_basics): the window's move
pills for the moves of Gen 4 and 5, which the Gen 3 table has not (Close Combat, Shadow Claw... showed "?")."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import damage_ds  # noqa: E402


class Rom:
    def __init__(self, path):
        pass

    def file(self, path):
        return b"narc"


def table(entry, n):
    return [entry(k) for k in range(n)]


class MoveBasicsTest(unittest.TestCase):
    def tearDown(self):
        damage_ds._basics.clear()

    def read(self, files, family):
        with mock.patch.object(damage_ds.rom4, "Rom", Rom), mock.patch.object(damage_ds.rom4, "narc", lambda b: files), \
                mock.patch.object(damage_ds.games, "rom_path", lambda name: name):
            return damage_ds.move_basics(f"test-{family}", family)

    def test_gen4(self):
        # (16 bytes: effect u16, category, power, type, accuracy, PP; Close Combat 370: Fighting, 120, 100 %, 5 PP)
        files = table(lambda k: bytes([0, 0, 0, 40, 0, 100, 35] + [0] * 9), 468)
        files[370] = bytes([0, 0, 0, 120, 1, 100, 5] + [0] * 9)
        files[421] = bytes([0, 0, 0, 70, 7, 100, 15] + [0] * 9)    # Shadow Claw: Ghost
        files[18] = bytes([0, 0, 2, 0, 0, 0, 20] + [0] * 9)        # Whirlwind: never misses (0)
        got = self.read(files, "pt")
        self.assertEqual(got[370], (120, "FIGHTING", 100, 5))
        self.assertEqual(got[421], (70, "GHOST", 100, 15))
        self.assertEqual(got[18], (0, "NORMAL", 0, 20))

    def test_gen5(self):
        # (36 bytes: type, quality, category, power, accuracy, PP; no "???" type: Dark is 16)
        files = table(lambda k: bytes([0, 0, 1, 40, 100, 35] + [0] * 30), 560)
        files[399] = bytes([16, 0, 2, 80, 100, 15] + [0] * 30)     # Dark Pulse
        files[18] = bytes([0, 0, 0, 0, 101, 20] + [0] * 30)        # never misses: 101, given as 0
        got = self.read(files, "bw")
        self.assertEqual(got[399], (80, "DARK", 100, 15))
        self.assertEqual(got[18], (0, "NORMAL", 0, 20))

    def test_no_rom(self):
        with mock.patch.object(damage_ds.games, "rom_path", side_effect=KeyError("x")):
            self.assertEqual(damage_ds.move_basics("nothing", "pt"), [])


if __name__ == "__main__":
    unittest.main()

"""Gen 2's roaming legendaries (wRoamMon1-3) and their `state` line."""
import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import play  # noqa: E402
from ram_gen2 import BASE_DATA, Gen2Reader  # noqa: E402

ENTEI = 244


def reader(raw):
    """A stand-in reader with one roam_struct at 0x100 (Entei's base stats: HP 115)."""
    base = bytearray(BASE_DATA.size)
    base[0], base[1:7] = ENTEI, bytes([115, 115, 85, 100, 90, 75])
    mem = {0x100 + i: b for i, b in enumerate(raw)}
    return SimpleNamespace(rd=lambda a: mem.get(a, 0), maps={(11, 1): "Route 34"}, species={ENTEI: "ENTEI"},
                           base={ENTEI: bytes(base)}, ROAM_GONE=Gen2Reader.ROAM_GONE)


def roamer(raw):
    return Gen2Reader.roamer(reader(raw), 0x100)


class Roamers2(unittest.TestCase):
    def test_never_met(self):
        r = roamer([ENTEI, 40, 11, 1, 0, 0, 0])
        self.assertEqual(r, {"species": "ENTEI", "dex": ENTEI, "level": 40, "map": "Route 34", "map_id": "11:1", "hp": None})
        self.assertEqual(play.roamer_text(r), "ENTEI N40 sur Route 34 (11:1), jamais rencontré (PV pleins)")

    def test_met_keeps_its_hp_and_dvs(self):
        r = roamer([ENTEI, 40, 11, 1, 98, 0xAA, 0xAA])   # (DVs 10/10/10/10: shiny)
        self.assertEqual((r["hp"], r["shiny"]), (98, True))
        self.assertEqual(r["max_hp"], (115 + 0) * 2 * 40 // 100 + 40 + 10)   # (HP DV: the other DVs' low bits, 0 here)
        self.assertIn("PV 98/142 (gardés d'une rencontre à l'autre, pas le statut) ★ CHROMATIQUE", play.roamer_text(r))

    def test_caught_or_not_let_loose(self):
        self.assertIsNone(roamer([0, 40, 0xFF, 0xFF, 0, 6, 0xA0]))   # (Crystal's Raikou once caught)
        self.assertIsNone(roamer([0, 0, 0, 0, 0, 0, 0]))


if __name__ == "__main__":
    unittest.main()

"""Gen 4's roaming legendaries (the save's Roamer slots, ds_layouts.ROAMER4) and their `state` line."""
import os
import struct
import sys
import unittest
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import play  # noqa: E402
from ds_layouts import ROAMER4, SAVE4, TRAINER_INFO  # noqa: E402
from ram4_menus import Gen4Menus  # noqa: E402

RAIKOU, ENTEI, MESPRIT = 243, 244, 481
OT_ID = 0x1234_5678           # TID 0x5678 | SID 0x1234 << 16
SHINY_PID = 0x444C_0000       # (0x444C ^ 0 ^ 0x5678 ^ 0x1234 == 0: shiny)


def slot(map_id, species, level, hp, ivs=31, pid=0x0102_0304, status=0, active=1):
    """A Roamer's 20 bytes."""
    return struct.pack("<iIIHHBBBB", map_id, ivs, pid, species, hp, level, status, active, 0)


def reader(family="hgss", slots=(), general=0x100):
    """A stand-in Gen4Reader: the save's general block at `general` with the roamers' slots and the player's ids."""
    save4 = SAVE4[family]
    mem = np.zeros(general + save4.offset("pc_storage"), np.uint8)
    at = general + save4.offset("roamers")
    for k, raw in enumerate(slots):
        mem[at + ROAMER4.size * k:at + ROAMER4.size * (k + 1)] = np.frombuffer(raw, np.uint8)
    trainer = general + save4.offset("trainer_info")
    mem[trainer + TRAINER_INFO.offset("id"):trainer + TRAINER_INFO.offset("id") + 4] = np.frombuffer(
        struct.pack("<I", OT_ID), np.uint8)
    names = {RAIKOU: "RAIKOU", ENTEI: "ENTEI", MESPRIT: "MESPRIT"}
    r = SimpleNamespace(ram=lambda: mem, general=lambda: general, party_at=None, save4=save4,
                        sv={"trainer": save4.offset("trainer_info"), "party": save4.offset("party") + 8},
                        species_of=lambda sp: (names.get(sp, f"#{sp}"), []),
                        place=lambda mid: {177: "Route 37", 342: "Route 201"}.get(mid, ""),
                        base_hp=lambda sp: {RAIKOU: 90, ENTEI: 115, MESPRIT: 80}.get(sp))
    r.roamer = lambda s, ot: Gen4Menus.roamer(r, s, ot)
    return r


def roamers(family="hgss", slots=()):
    return Gen4Menus.roamers(reader(family, slots))


class Roamers4(unittest.TestCase):
    def test_layout(self):
        self.assertEqual(ROAMER4.size, 0x14)
        self.assertEqual([ROAMER4.offset(k) for k in ("map_id", "ivs", "personality", "species", "hp", "level",
                                                      "status", "active")], [0, 4, 8, 0x0C, 0x0E, 0x10, 0x11, 0x12])
        found = {fam: (SAVE4[fam].offset("roamers"), SAVE4[fam].fields["roamers"].count // ROAMER4.size)
                 for fam in ("dp", "pt", "hgss")}
        self.assertEqual(found, {"dp": (0x73A0, 3), "pt": (0x7FF4, 6), "hgss": (0x68B4, 4)})

    def test_none_loose(self):
        self.assertEqual(roamers(), [])
        self.assertEqual(roamers("pt", [slot(0, 0, 0, 0, ivs=0, pid=0, active=0)] * 6), [])

    def test_let_loose_full_hp(self):
        r = roamers("hgss", [slot(177, RAIKOU, 40, 134)])
        self.assertEqual(r, [{"species": "RAIKOU", "dex": RAIKOU, "level": 40, "map": "Route 37", "map_id": 177,
                              "hp": 134, "max_hp": (2 * 90 + 31) * 40 // 100 + 40 + 10, "status": "",
                              "status_kept": True, "shiny": False}])
        self.assertEqual(play.roamer_text(r[0]), "RAIKOU N40 sur Route 37 (177), PV 134/134 "
                                                 "(gardés d'une rencontre à l'autre, statut compris)")

    def test_met_keeps_hp_status_and_shiny(self):
        # (slot 1: Entei; slot 0 Raikou caught: zeroed; status 0x05: asleep 5 turns, IVs HP 10)
        r = roamers("hgss", [bytes(ROAMER4.size), slot(42, ENTEI, 41, 60, ivs=10, pid=SHINY_PID, status=5)])
        self.assertEqual(len(r), 1)
        self.assertEqual((r[0]["species"], r[0]["map"], r[0]["hp"], r[0]["max_hp"], r[0]["status"], r[0]["shiny"]),
                         ("ENTEI", "carte 42", 60, (230 + 10) * 41 // 100 + 41 + 10, "SLP", True))
        self.assertIn("PV 60/149 SLP (gardés d'une rencontre à l'autre, statut compris) ★ CHROMATIQUE",
                      play.roamer_text(r[0]))

    def test_toxic_reads_as_poison(self):
        r = roamers("pt", [slot(342, MESPRIT, 50, 20, status=0x80)])
        self.assertEqual((r[0]["map"], r[0]["status"]), ("Route 201", "PSN"))

    def test_garbage_is_not_a_roamer(self):
        self.assertEqual(roamers("dp", [slot(342, 0xFFFF, 50, 1), slot(342, MESPRIT, 0, 1), slot(342, MESPRIT, 50, 1,
                                                                                               active=2)]), [])

    def test_unknown_base_stats(self):
        r = roamers("dp", [slot(342, 11, 50, 10)])   # (Metapod: no base HP in the stand-in)
        self.assertEqual(r[0]["max_hp"], "?")


if __name__ == "__main__":
    unittest.main()

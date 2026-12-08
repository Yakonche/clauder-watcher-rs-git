"""Black / White's roaming legendaries (PKHeX's Encount5BW / Roamer5, ds_layouts.ENCOUNT5) and their `state` line."""
import os
import struct
import sys
import unittest
from types import SimpleNamespace

import numpy as np

os.environ.setdefault("CLAUDE_POKEMON_NO_ICONS", "1")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import play  # noqa: E402
from ds_layouts import ENCOUNT5, ROAMER5, SAVE5  # noqa: E402
from ram5 import Gen5Reader  # noqa: E402

TORNADUS, THUNDURUS = 641, 642
PLACES = {329: "Route 5", 383: "Route 16", 337: "Route 7"}
SAVE_AT = 0x1000   # (where the stand-in's save starts in its memory)


def roamer_bytes(species, level, hp, zone=383, ivs=0, pid=0, status=0, active=1):
    raw = bytearray(ROAMER5.size)
    struct.pack_into("<HHIIHHBBB", raw, 0, zone, 3, ivs, pid, species, hp, level, status, active)
    return bytes(raw)


def reader(family="bw", mem=None, held=True):
    """A stand-in Gen5Reader: species names, the zones' places, Tornadus's base HP (79); `mem` its RAM."""
    names = {TORNADUS: "Tornadus", THUNDURUS: "Thundurus"}
    r = SimpleNamespace(family=family, save5=SAVE5[family], party_at=0, NO_ROUTE=Gen5Reader.NO_ROUTE,
                        name_of=lambda kind, n: names.get(n, f"species#{n}"), place=lambda z: PLACES.get(z, ""),
                        held=lambda at: held, ram=lambda: mem, save_at=lambda: SAVE_AT,
                        roamer_max_hp=lambda sp, iv, level: (2 * 79 + iv) * level // 100 + level + 10)
    r.roamer = lambda raw, state, ot_id: Gen5Reader.roamer(r, raw, state, ot_id)
    return r


def roamer(raw, state=1, ot_id=0):
    return Gen5Reader.roamer(reader(), raw, state, ot_id)


def memory(records, states=(1, 1), trainer_id=0, family="bw"):
    """A RAM with the save at SAVE_AT: the trainer's ids and the Encount block holding `records` (two)."""
    mem = np.zeros(SAVE_AT + SAVE5[family].size, np.uint8)
    lay = SAVE5[family]
    mem[SAVE_AT + lay.offset("trainer_id"):SAVE_AT + lay.offset("trainer_id") + 4] = np.frombuffer(
        struct.pack("<I", trainer_id), np.uint8)
    block = bytearray(ENCOUNT5.size)
    block[ENCOUNT5.offset("roamers"):ENCOUNT5.offset("roamers") + 2 * ROAMER5.size] = b"".join(records)
    block[ENCOUNT5.offset("roam_state"):ENCOUNT5.offset("roam_state") + 2] = bytes(states)
    at = SAVE_AT + lay.offset("encount")
    mem[at:at + ENCOUNT5.size] = np.frombuffer(bytes(block), np.uint8)
    return mem


class Roamers5(unittest.TestCase):
    def test_layouts_as_pkhex(self):
        """Roamer5 (0x14 bytes) and Encount5 / Encount5BW's fields, the block's place in SAV5BW / SAV5B2W2."""
        self.assertEqual(ROAMER5.size, 0x14)
        self.assertEqual({f: ROAMER5.offset(f) for f in ("zone", "nature", "ivs", "pid", "species", "hp", "level",
                                                         "status", "active")},
                         {"zone": 0, "nature": 2, "ivs": 4, "pid": 8, "species": 0xC, "hp": 0xE, "level": 0x10,
                          "status": 0x11, "active": 0x12})
        self.assertEqual({f: ENCOUNT5.offset(f) for f in ("zone_now", "zone_before", "roamers", "route_index",
                                                          "roam_state", "swarm_seed")},
                         {"zone_now": 0, "zone_before": 2, "roamers": 4, "route_index": 0x2C, "roam_state": 0x2E,
                          "swarm_seed": 0x30})
        self.assertEqual([SAVE5[k].offset("encount") for k in ("bw", "b2w2")], [0x21B00, 0x21900])

    def test_tornadus_on_a_route(self):
        # Tornadus N40, HP IV 31: (2 * 79 + 31) * 40 // 100 + 40 + 10 = 125; Route 16 (zone 383)
        r = roamer(roamer_bytes(TORNADUS, 40, 100, ivs=0x3FFFFFFF, pid=0x12345679))
        self.assertEqual(r, {"species": "TORNADUS", "dex": 641, "level": 40, "map": "Route 16", "map_id": 383,
                             "hp": 100, "max_hp": 125, "status": "", "status_kept": True, "shiny": False})
        self.assertEqual(play.roamer_text(r), "TORNADUS N40 sur Route 16 (383), PV 100/125 (gardés d'une rencontre "
                                              "à l'autre, statut compris)")

    def test_status_kept(self):
        self.assertEqual(roamer(roamer_bytes(THUNDURUS, 40, 60, status=0x40))["status"], "PAR")   # (bit 6)
        self.assertEqual(roamer(roamer_bytes(THUNDURUS, 40, 60, status=0x02))["status"], "SLP")
        self.assertIn("PV 60/", play.roamer_text(roamer(roamer_bytes(THUNDURUS, 40, 60, status=0x10))))

    def test_on_no_route(self):
        r = roamer(roamer_bytes(TORNADUS, 40, 125, zone=0xFFFF))
        self.assertEqual((r["map"], r["map_id"]), ("aucune route pour l'instant", "-"))
        self.assertTrue(play.roamer_text(r).startswith("TORNADUS N40 sur aucune route pour l'instant, PV"))

    def test_unknown_zone_by_number(self):
        self.assertEqual(roamer(roamer_bytes(TORNADUS, 40, 125, zone=12))["map"], "carte 12")

    def test_hp_not_set(self):
        r = roamer(roamer_bytes(TORNADUS, 40, 0))
        self.assertIsNone(r["hp"])
        self.assertNotIn("max_hp", r)
        self.assertIn("jamais rencontré", play.roamer_text(r))

    def test_shiny_with_the_players_ids(self):
        self.assertTrue(roamer(roamer_bytes(TORNADUS, 40, 125, pid=0xABCD1234), ot_id=0xABCD1234)["shiny"])
        self.assertFalse(roamer(roamer_bytes(TORNADUS, 40, 125, pid=0xABCD1234), ot_id=0)["shiny"])

    def test_not_loose(self):
        self.assertIsNone(roamer(roamer_bytes(TORNADUS, 40, 125, active=0)))       # (the game does not move it)
        self.assertIsNone(roamer(roamer_bytes(TORNADUS, 40, 125), state=3))         # caught
        self.assertIsNone(roamer(roamer_bytes(TORNADUS, 40, 125), state=2))         # knocked out
        self.assertIsNone(roamer(bytes(ROAMER5.size)))                              # cleared
        self.assertIsNone(roamer(roamer_bytes(0, 40, 100)))                         # (no species)
        self.assertIsNone(roamer(roamer_bytes(TORNADUS, 0, 100)))                   # (no level)

    def test_roamers_read_the_encount_block(self):
        mem = memory([roamer_bytes(THUNDURUS, 40, 0, active=0), roamer_bytes(TORNADUS, 40, 90, zone=329,
                                                                              pid=0x6D29A511)],
                     states=(0, 1), trainer_id=0x6D29A511)
        out = Gen5Reader.roamers(reader(mem=mem))
        self.assertEqual([(r["species"], r["map"], r["map_id"], r["hp"], r["shiny"]) for r in out],
                         [("TORNADUS", "Route 5", 329, 90, True)])

    def test_none_before_the_event(self):
        self.assertEqual(Gen5Reader.roamers(reader(mem=memory([bytes(ROAMER5.size)] * 2, states=(0, 0)))), [])

    def test_black2_white2_have_none(self):
        mem = memory([roamer_bytes(TORNADUS, 40, 90)] * 2, family="b2w2")
        self.assertEqual(Gen5Reader.roamers(reader("b2w2", mem)), [])

    def test_nothing_before_a_game_is_loaded(self):
        self.assertEqual(Gen5Reader.roamers(reader(mem=memory([roamer_bytes(TORNADUS, 40, 90)] * 2), held=False)), [])


if __name__ == "__main__":
    unittest.main()

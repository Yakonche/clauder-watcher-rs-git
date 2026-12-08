"""Gen 3's roaming legendary (SaveBlock1's struct Roamer, roamer.c's sRoamerLocation) and its `state` line."""
import os
import struct
import sys
import unittest
from types import SimpleNamespace

os.environ.setdefault("CLAUDE_POKEMON_NO_ICONS", "1")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import play  # noqa: E402
from ram3 import Gen3Reader  # noqa: E402
from ram3_base import LAYOUT, data_table  # noqa: E402
from ram3_layouts import ROAMER, SAVE_BLOCK2_HEAD  # noqa: E402

LATIAS, RAIKOU = 407, 243   # (the games' own species numbers: Latias is national 380)
MAPS = {(0, 33): "Route 118", (3, 19): "Route 1"}
# French Emeraude's Latias (a save of the owner's): IVs 0x0202FD61 (HP 1), personality 0x6D29A511, HP 114, level 40
EMERALD_LATIAS = bytes.fromhex("61fd020211a5296d9701720028000000000000010000000000000000")


def roamer_bytes(species, level, hp, ivs=0, personality=0, status=0, active=1):
    raw = bytearray(ROAMER.size)
    struct.pack_into("<IIHHBB", raw, 0, ivs, personality, species, hp, level, status)
    raw[ROAMER.offset("active")] = active
    return bytes(raw)


def reader(mem=None):
    """A stand-in Gen3Reader: the species table, English names, the map names; `mem` its memory."""
    mem = mem or {}
    r = SimpleNamespace(species=data_table("species"), local=lambda e: e["name"].upper(),
                        map_name_at=lambda key: MAPS.get(key, f"map {key[0]}:{key[1]}"),
                        lay=LAYOUT["emerald"], ready=lambda: True, sb1=lambda: 0x02025A00, sb2=lambda: 0x02024A00,
                        s={"sRoamerLocation": 0x0203BC86}.get,
                        bus=SimpleNamespace(bytes=lambda a, n: bytes(mem.get(a + i, 0) for i in range(n))))
    r.roamer = lambda raw, loc, ot_id: Gen3Reader.roamer(r, raw, loc, ot_id)
    return r


def roamer(raw, loc=(0, 33), ot_id=0):
    return Gen3Reader.roamer(reader(), raw, loc, ot_id)


class Roamers3(unittest.TestCase):
    def test_struct_as_pret(self):
        """struct Roamer (include/global.h) and its place in SaveBlock1, as SetRoamerInactive's code has them."""
        self.assertEqual(ROAMER.size, 0x1C)
        self.assertEqual({f: ROAMER.offset(f) for f in ("ivs", "personality", "species", "hp", "level", "status",
                                                        "active")},
                         {"ivs": 0, "personality": 4, "species": 8, "hp": 0xA, "level": 0xC, "status": 0xD,
                          "active": 0x13})
        self.assertEqual([LAYOUT[k]["roamer"] for k in ("emerald", "frlg", "rs")], [0x31DC, 0x30D0, 0x3144])

    def test_emerald_latias_from_a_save(self):
        r = roamer(EMERALD_LATIAS, ot_id=0x12345678)
        self.assertEqual(r, {"species": "LATIAS", "dex": 380, "level": 40, "map": "Route 118", "map_id": "0:33",
                             "hp": 114, "max_hp": 114, "status": "", "status_kept": True, "shiny": False})
        self.assertEqual(play.roamer_text(r), "LATIAS N40 sur Route 118 (0:33), PV 114/114 (gardés d'une rencontre "
                                              "à l'autre, statut compris)")

    def test_hp_and_status_kept(self):
        # Raikou N50, HP IV 31: (2 * 90 + 31) * 50 // 100 + 50 + 10 = 165; paralysed (status1 bit 6)
        r = roamer(roamer_bytes(RAIKOU, 50, 61, ivs=31, status=0x40), loc=(3, 19))
        self.assertEqual((r["species"], r["dex"], r["hp"], r["max_hp"], r["status"], r["map"]),
                         ("RAIKOU", 243, 61, 165, "PAR", "Route 1"))
        self.assertIn("PV 61/165 PAR (gardés d'une rencontre à l'autre, statut compris)", play.roamer_text(r))

    def test_shiny_with_the_players_ids(self):
        r = roamer(roamer_bytes(LATIAS, 40, 114, ivs=1, personality=0xABCD1234), ot_id=0xABCD1234)
        self.assertTrue(r["shiny"])
        self.assertTrue(play.roamer_text(r).endswith("★ CHROMATIQUE"))
        self.assertFalse(roamer(roamer_bytes(LATIAS, 40, 114, personality=0xABCD1234), ot_id=0)["shiny"])

    def test_not_loose(self):
        self.assertIsNone(roamer(EMERALD_LATIAS[:0x13] + b"\x00" + EMERALD_LATIAS[0x14:]))   # caught / knocked out
        self.assertIsNone(roamer(roamer_bytes(LATIAS, 0, 0, active=0)))   # ClearRoamerData: not let loose yet
        self.assertIsNone(roamer(roamer_bytes(0, 40, 100)))               # (no species)

    def test_roamers_reads_save_block_and_location(self):
        mem = {}
        for i, b in enumerate(EMERALD_LATIAS):
            mem[0x02025A00 + 0x31DC + i] = b
        mem[0x0203BC86], mem[0x0203BC87] = 0, 33
        for i, b in enumerate(struct.pack("<I", 0x6D29A511)):   # (the player's ids: this Latias would be shiny)
            mem[0x02024A00 + SAVE_BLOCK2_HEAD.offset("playerTrainerId") + i] = b
        out = Gen3Reader.roamers(reader(mem))
        self.assertEqual([(r["species"], r["map_id"], r["shiny"]) for r in out], [("LATIAS", "0:33", True)])

    def test_nothing_before_a_game_is_loaded(self):
        r = reader()
        r.ready = lambda: False
        self.assertEqual(Gen3Reader.roamers(r), [])


if __name__ == "__main__":
    unittest.main()

"""Gen 5 battle readings (src/ram5.py) on a made-up main RAM: the battle's rule (btl_setup.c), a trainer's battle
party (the Pokémon on the field first), the battle's team screen (b_plist_main.c).

    .venv\\Scripts\\python -m unittest discover tests
"""
import os
import struct
import sys
import unittest

os.environ.setdefault("CLAUDE_POKEMON_NO_ICONS", "1")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import ds_layouts as L  # noqa: E402
from ram4 import RAM0  # noqa: E402
from ram5 import Gen5Reader  # noqa: E402


def heap(raw, at, name, live=True):
    """A heap block's header at `at` ("UD" stored b"DU"; freed: "FR"), its source file's name +0x14; its data's
    offset (+0x2C)."""
    raw[at:at + 2] = b"DU" if live else b"RF"
    raw[at + 0x14:at + 0x15 + len(name)] = name + b"\0"
    return at + 0x2C


def fighter(raw, at, battle_id, species, hp=20, top=20):
    """A BATTLE_POKEMON5 structure at `at`."""
    b = L.BATTLE_POKEMON5
    struct.pack_into("<HHH", raw, at + b.offset("species"), species, top, hp)
    raw[at + b.offset("battle_id")] = battle_id
    raw[at + b.offset("level")] = 10


class Rule(unittest.TestCase):
    def test_rule(self):
        raw = bytearray(0x1000)
        d = heap(raw, 0x100, b"btl_setup.c")
        struct.pack_into("<II", raw, d, 1, 1)   # (a trainer, a double battle)
        self.assertEqual(Gen5Reader.battle_rule(bytes(raw)), 1)
        # the setup's other block (first word not who is fought) and a freed block are passed
        raw2 = bytearray(0x1000)
        struct.pack_into("<II", raw2, heap(raw2, 0x100, b"btl_setup.c"), 0x39, 0x25)
        struct.pack_into("<II", raw2, heap(raw2, 0x200, b"btl_setup.c", live=False), 1, 2)
        struct.pack_into("<II", raw2, heap(raw2, 0x300, b"btl_setup.c"), 0, 3)
        self.assertEqual(Gen5Reader.battle_rule(bytes(raw2)), 3)
        self.assertIsNone(Gen5Reader.battle_rule(bytes(0x400)))


class Party(unittest.TestCase):
    def test_battle_party(self):
        raw = bytearray(0x4000)
        fighter(raw, 0x1000, 12, 501)
        fighter(raw, 0x1224, 13, 509)
        fighter(raw, 0x1448, 0, 498)
        # the opponent's party (the one on the field first), then mine, one after the other
        struct.pack_into("<6IB", raw, 0x800, RAM0 + 0x1224, RAM0 + 0x1000, 0, 0, 0, 0, 2)
        struct.pack_into("<6IB", raw, 0x81C, RAM0 + 0x1448, 0, 0, 0, 0, 0, 1)
        raw = bytes(raw)
        for x in (0x800 // 4, 0x804 // 4):   # (found from a pointer to any of its structures)
            self.assertEqual(Gen5Reader.battle_party(raw, x, 2), [0x1224, 0x1000])
        self.assertIsNone(Gen5Reader.battle_party(raw, 0x800 // 4, 0))   # (not that client's)
        self.assertEqual(Gen5Reader.battle_party(raw, 0x81C // 4, 0), [0x1448])
        self.assertIsNone(Gen5Reader.battle_party(raw, 0x808 // 4, 2))   # (no structure there)

    def test_field_per_rule(self):
        self.assertEqual(Gen5Reader.RULE_FIELD, {0: 1, 1: 2, 2: 3, 3: 1})


class TeamScreen(unittest.TestCase):
    def screen(self, live=True, mode=2, page=0, chosen=0, species=498):
        raw = bytearray(0x8000)
        d = heap(raw, 0x100, b"b_plist_main.c", live)
        p = L.PLIST5
        struct.pack_into("<I", raw, d + p.offset("asked"), RAM0 + 0x3000)
        raw[0x3000 + L.PLIST_ASKED5.offset("mode")] = mode
        c = L.PLIST_CARD5
        for j, (at, hp) in enumerate(((0x4000, 0), (0x40DC, 18))):
            base = d + p.offset("cards") + c.size * j
            struct.pack_into("<I", raw, base + c.offset("pokemon"), RAM0 + at)
            struct.pack_into("<HHH", raw, base + c.offset("species"), species, 0, 0)
            struct.pack_into("<HH", raw, base + c.offset("hp"), hp, 31)
        raw[d + p.offset("chosen")] = chosen
        raw[d + p.offset("page")] = page
        return bytes(raw)

    def test_list_and_page(self):
        cards = [(0x4000, 498, 0, 31), (0x40DC, 498, 18, 31)]
        self.assertEqual(Gen5Reader.plist(self.screen()), (cards, 0, 0, 2))
        self.assertEqual(Gen5Reader.plist(self.screen(mode=0, page=1, chosen=1)), (cards, 1, 1, 0))

    def test_not_open(self):
        self.assertIsNone(Gen5Reader.plist(self.screen(live=False)))   # (the block freed)
        self.assertIsNone(Gen5Reader.plist(self.screen(species=0)))    # (not cards)
        self.assertIsNone(Gen5Reader.plist(self.screen(page=7)))
        self.assertIsNone(Gen5Reader.plist(bytes(0x4000)))


if __name__ == "__main__":
    unittest.main()

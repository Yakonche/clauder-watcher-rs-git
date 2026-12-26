"""hp_bars, every generation: the HP a battle's bars show at this frame (what the window's cards follow while a bar
drains), from made-up memory. The values are those logged frame by frame during real hits (December 2026). No ROM.

python -m unittest test_hp_bars   (from src\\)"""
import struct
import sys
import unittest
from pathlib import Path

import numpy as np

import ram3
import ram4
import ram5
import ram_base
from ds_layouts import (BATTLE_CONTEXT, BATTLE_MON, BATTLE_POKEMON5, GAUGE5, GAUGE5_UNSET, GAUGES5, GAUGES5_AT,
                        HEALTH_BOX_HP, HEALTH_BOX_UNSET)
from ds_common import RAM0, RAM_LEN
from ram3_layouts import BATTLE_BAR_INFO, BATTLE_BARS_AT, BATTLE_POKEMON, SPRITE
from reader import gauge_hp, mark_hp_shown

sys.path.insert(0, str(Path(__file__).parent))
from test_battle_hp import FakeReader, screen  # noqa: E402


class SharedTest(unittest.TestCase):
    def test_gauge_value(self):
        self.assertEqual(gauge_hp(104, 155), 104)            # Platinum's Houndoom, 105 -> 57 of 155
        self.assertEqual(gauge_hp(0xB40, 15), 11)            # White's Lillipup, 15 -> 6 of 15: 24.8 fixed point
        self.assertEqual((gauge_hp(-3, 100), gauge_hp(200, 100)), (0, 100))

    def test_mark(self):
        st = {"party": [{"slot": 0, "hp": 9}, {"slot": 2, "hp": 8}], "enemies": [{"hp": 5}, {"hp": 6}]}
        mark_hp_shown(st, [("player", 2, 7), ("enemy", 1, 4), ("enemy", 3, 1)])   # (a place not listed: left out)
        self.assertEqual([m.get("hp_shown") for m in st["party"] + st["enemies"]], [None, 7, None, 4])
        mark_hp_shown({}, [("player", 0, 1)])


class Gen12Test(unittest.TestCase):
    class R(FakeReader):
        battle_struct = ram_base.Reader.battle_struct
        hp, active, fighting = {"wEnemyMon": (188, 211), "wBattleMon": (8, 21)}, 3, 1

        def in_battle(self):
            return self.fighting

        def s(self, sym):
            return sym

        def rd(self, a):
            return self.active

        def u16(self, a):
            return self.hp[a[0]][a[1]]

    def reader(self, gen, *bars):
        class Struct:   # (its fields' "offsets": u16 above reads them)
            @staticmethod
            def offset(name):
                return At(["hp", "max_hp"].index(name))

        class At(int):
            def __radd__(self, sym):
                return sym, int(self)
        r = self.R(gen, *screen(gen, *bars))
        r.battle_struct = Struct
        return r

    def test_both_sides(self):
        for gen in (1, 2):
            r = self.reader(gen, 47, 10, " 4/ 21")
            self.assertEqual(r.hp_bars(), [("enemy", 0, 207), ("player", 3, 4)])   # (mine: the box's number)

    def test_bar_not_on_screen(self):
        self.assertEqual(self.reader(2, 42).hp_bars(), [("enemy", 0, 188)])
        self.assertEqual(self.reader(2).hp_bars(), [])

    def test_box_drawn_again(self):
        # Crystal's Ho-Oh, settled at 188 / 211 (42 pixels): one frame reads 16 pixels while the box is drawn again
        r, seen = self.reader(2, 42), []
        for px in (42, 16, 42, 16, 16, 16, 16):
            r._tiles = screen(2, px)[0]
            seen.append(r.hp_bars()[0][2])
        self.assertEqual(seen, [188, 188, 188, 188, 188, 188, 70])   # (believed once it lasts)

    def test_outside(self):
        r = self.reader(2, 42, 10)
        r.fighting = 0
        self.assertEqual(r.hp_bars(), [])
        r.in_battle = None   # (never raises)
        self.assertEqual(r.hp_bars(), [])


class Gen3Test(unittest.TestCase):
    AT = {"gMain": 0x100, "BattleMainCB2": 0x08011071, "gBattleTypeFlags": 0x600, "gBattlersCount": 0x604,
          "gAbsentBattlerFlags": 0x605, "gBattlerPartyIndexes": 0x608, "gBattleSpritesDataPtr": 0x610,
          "gBattleMons": 0x700, "gSprites": 0x900}
    DATA, BARS = 0x620, 0x640

    def reader(self, mons, flags=8, static=False):
        """mons: battler -> (HP, max HP, (max, old, received, current) of its bar)."""
        mem = bytearray(0x3000)

        class Bus:
            @staticmethod
            def bytes(a, n):
                return bytes(mem[a:a + n])

            u8 = staticmethod(lambda a: mem[a])
            u16 = staticmethod(lambda a: int.from_bytes(mem[a:a + 2], "little"))
            u32 = staticmethod(lambda a: int.from_bytes(mem[a:a + 4], "little"))
        r = object.__new__(ram3.Gen3Reader)
        r.bus, r.s, r.lay, r.mem = Bus, self.AT.__getitem__, {}, mem
        at = self.AT
        struct.pack_into("<I", mem, at["gMain"] + 4, at["BattleMainCB2"])
        mem[at["gMain"] + 0x439] = 2
        struct.pack_into("<IB", mem, at["gBattleTypeFlags"], flags, 4 if len(mons) > 2 else 2)
        struct.pack_into("<4H", mem, at["gBattlerPartyIndexes"], 4, 0, 1, 1)
        struct.pack_into("<I", mem, at["gBattleSpritesDataPtr"], self.DATA)
        struct.pack_into("<I", mem, self.DATA + BATTLE_BARS_AT, self.BARS)
        for b, (hp, top, bar) in mons.items():
            mon = at["gBattleMons"] + BATTLE_POKEMON.size * b
            struct.pack_into("<H", mem, mon + BATTLE_POKEMON.offset("hp"), hp)
            struct.pack_into("<H", mem, mon + BATTLE_POKEMON.offset("maxHP"), top)
            struct.pack_into("<I4i", mem, self.BARS + BATTLE_BAR_INFO.size * b, 10 + b, *bar)
            box = at["gSprites"] + SPRITE.size * (10 + b)
            struct.pack_into("<h", mem, box + SPRITE.offset("data") + 12, b)
            struct.pack_into("<H", mem, box + SPRITE.offset("flags"), 1)
        return r

    def shown(self, hp, top, *bar):
        return self.reader({0: (hp, top, bar), 1: (50, 50, (50, 50, 0, 0))}).hp_bars()[0]

    def test_a_hit(self):
        # Emerald's Manectric, 76 -> 0 / 188: gBattleMons knows 2 frames after the bar has arrived
        self.assertEqual([self.shown(hp, 188, 188, 76, 76, now)[2] for hp, now in (
            (76, -32768), (76, 75), (76, 1), (76, 0), (0, 0))], [76, 75, 1, 0, 0])
        self.assertEqual(self.shown(125, 181, 181, 125, 56, 0), ("player", 4, 69))    # (arrived, not known yet)
        self.assertEqual(self.shown(17, 163, 163, 17, -146, 90), ("player", 4, 90))   # (healed)

    def test_small_hp_fixed_point(self):
        self.assertEqual(self.shown(20, 20, 20, 20, 3, 0x1230), ("player", 4, 18))    # (FireRed's Bulbasaur, 20 -> 17)

    def test_exp_bar(self):
        # the player's structure holds the EXP bar when it moved last: the HP stays
        self.assertEqual(self.shown(76, 188, 4200, 1000, -300, 1200), ("player", 4, 76))
        self.assertEqual(self.shown(60, 188, 188, 76, 6, 0), ("player", 4, 60))       # (changed since without a bar)

    def test_double(self):
        mons = {b: (100 + b, 200, (200, 100 + b, 0, 0)) for b in range(4)}
        self.assertEqual(self.reader(mons, 9).hp_bars(), [("player", 4, 100), ("enemy", 0, 101), ("player", 1, 102),
                                                          ("enemy", 1, 103)])
        self.assertEqual([x[:2] for x in self.reader(mons, 9 | 0x40).hp_bars()],      # (battler 2: a partner's)
                         [("player", 4), ("enemy", 0), ("enemy", 1)])
        r = self.reader(mons, 9)
        r.mem[self.AT["gAbsentBattlerFlags"]] = 8
        self.assertEqual([x[:2] for x in r.hp_bars()], [("player", 4), ("enemy", 0), ("player", 1)])

    def test_no_box(self):
        r = self.reader({0: (5, 9, (9, 5, 0, 0)), 1: (5, 9, (9, 5, 0, 0))})
        flags = self.AT["gSprites"] + SPRITE.offset("flags")
        r.mem[flags + SPRITE.size * 10] = 5                                           # (invisible)
        r.mem[flags + SPRITE.size * 11 - SPRITE.offset("flags") + SPRITE.offset("data") + 12] = 7   # (another sprite)
        self.assertEqual(r.hp_bars(), [])
        r = self.reader({0: (5, 9, (9, 5, 0, 0)), 1: (5, 9, (9, 5, 0, 0))})
        r.mem[self.AT["gMain"] + 4] ^= 0x40                                           # (the bag, the team)
        self.assertEqual(r.hp_bars(), [])
        r.bus = None
        self.assertEqual(r.hp_bars(), [])


class Gen4Test(unittest.TestCase):
    SYS, DATA, CTX = 0x1000, 0x2000, 0x10000   # (the battle system, the places' BattlerData, the context: offsets)

    def reader(self, mons, kind=1, box_at=0x28):
        """mons: place -> (HP, max HP, health box's {state, cur, max, damage, temp, command, slot})."""
        mem = np.zeros(RAM_LEN, np.uint8)
        r = object.__new__(ram4.Gen4Reader)
        r.ram = lambda: mem
        r.battle_at, r.copy_sys = self.CTX + BATTLE_CONTEXT.offset("battle_mons"), self.SYS + 0x30
        w = mem.view("<i4")
        w[(self.SYS + 0x2C) // 4], w[(self.SYS + 0x30) // 4] = kind, RAM0 + self.CTX
        for b, (hp, top, box) in mons.items():
            mon = (r.battle_at + BATTLE_MON.size * b) // 4
            w[mon + 0x4C // 4], w[mon + 0x50 // 4] = hp, top
            data = self.DATA + 0x400 * b
            w[(self.SYS + 0x34) // 4 + b] = RAM0 + data
            at = (data + box_at) // 4
            state, cur, full, damage, temp, command, slot = box
            w[at], w[at + 3], w[at + 9] = state, RAM0 + self.SYS, b | slot << 16
            w[at + 10:at + 14], w[at + 19] = (cur, full, damage, temp), command
        r.w = w
        return r

    def shown(self, hp, *box):
        return self.reader({0: (hp, box[2], (*box, 2))}).hp_bars()

    def test_a_hit(self):
        # Platinum's Bibarel, 151 -> 58 / 151 (the table knows 6 frames after the bar has arrived)
        frames = ((151, 1, 151, HEALTH_BOX_UNSET), (151, 1, 151, 150), (151, 1, 151, 58), (151, 2, 58, 0),
                  (58, 2, 58, 0))
        self.assertEqual([self.shown(hp, st, cur, 151, 93, temp, HEALTH_BOX_HP) for hp, st, cur, temp in frames],
                         [[("player", 2, n)] for n in (151, 150, 58, 58, 58)])

    def test_ko_and_small_hp(self):
        self.assertEqual(self.shown(19, 1, 19, 147, 19, 0, HEALTH_BOX_HP), [("player", 2, 0)])   # (its last step)
        self.assertEqual(self.shown(22, 1, 22, 28, 10, 0x1280, HEALTH_BOX_HP), [("player", 2, 18)])

    def test_experience_and_leaving(self):
        # the same state 1 while the experience comes in (0x19) or the box leaves (0x0D): the HP bar is still
        for command in (0x19, 0x0D):
            self.assertEqual(self.shown(15, 1, 15, 148, 18, 0, command), [("player", 2, 15)])

    def test_double_and_partner(self):
        still = {b: (10 + b, 60, (2, 10 + b, 60, 0, 0, HEALTH_BOX_HP, b)) for b in range(4)}
        self.assertEqual(self.reader(still, 3).hp_bars(), [("player", 0, 10), ("enemy", 0, 11), ("player", 2, 12),
                                                           ("enemy", 1, 13)])
        self.assertEqual([x[:2] for x in self.reader(still, 0x4B).hp_bars()],
                         [("player", 0), ("enemy", 0), ("enemy", 1)])
        del still[1]   # (the foe's first place emptied: `enemies` lists the second one alone)
        self.assertEqual(self.reader(still, 3).hp_bars()[-1], ("enemy", 0, 13))

    def test_box_elsewhere(self):
        r = self.reader({1: (40, 60, (2, 40, 60, 0, 0, HEALTH_BOX_HP, 0))}, box_at=0x3C)
        self.assertEqual(r.hp_bars(), [("enemy", 0, 40)])
        self.assertEqual(r.BOX_AT, 0x3C)

    def test_not_this_battle(self):
        r = self.reader({1: (40, 61, (2, 40, 60, 0, 0, HEALTH_BOX_HP, 0))})   # (the next Pokémon, the last one's box)
        self.assertEqual(r.hp_bars(), [])
        r = self.reader({1: (40, 60, (2, 40, 60, 0, 0, HEALTH_BOX_HP, 0))})
        r.w[(self.SYS + 0x30) // 4] = 0
        self.assertEqual(r.hp_bars(), [])
        r.battle_at = None
        self.assertEqual(r.hp_bars(), [])
        del r.ram
        r.battle_at = 0x9999
        self.assertEqual(r.hp_bars(), [])


class Gen5Test(unittest.TestCase):
    TAG, FOES, MINE = 0x5000, (0x1000, 0x1400), (0x2000, 0x2400)

    def reader(self, gauges, family="bw"):
        """gauges: place -> (the structure's max HP, the gauge's HP, max HP, value drawn, flags)."""
        mem = np.zeros(RAM_LEN, np.uint8)
        lay = GAUGE5[family]
        r = object.__new__(ram5.Gen5Reader)
        r.name, r.ram, r.fight = {"bw": "white", "b2w2": "white2"}[family], (lambda: mem), (0.0, {}, [{}])
        self.assertEqual(r.family, family)
        r.foe_at, r.front_at, r.fighters = list(self.FOES), list(self.MINE), {0: 1, 2: 3}
        for at, size in ((self.TAG - 0x800, 0x2C), (self.TAG, GAUGES5_AT + GAUGES5 * lay.size + 0x28)):
            block = struct.pack("<2sHI12x", b"DU", 0, size) + b"btlv_gauge.c\0"
            mem[at - 0x14:at + 13] = np.frombuffer(block, np.uint8)
        for k, (top, *g) in gauges.items():
            n = max(k // 2 - 1, 0)
            h = (self.FOES if k & 1 else self.MINE)[n]
            mem[h + 0x0E:h + 0x10] = np.frombuffer(struct.pack("<H", top), np.uint8)
            at = self.TAG + 0x18 + GAUGES5_AT + lay.size * k
            for name, v in zip(("hp", "max_hp", "hp_temp", "flags"), g):
                o = at + lay.offset(name)
                mem[o:o + 4] = np.frombuffer(struct.pack("<I", v & 0xFFFFFFFF), np.uint8)
        r.find_gauges(mem.tobytes())
        self.assertEqual(r.gauges_at, self.TAG)   # (not the small block with the same tag)
        return r

    def test_a_hit(self):
        # White's Lillipup, 15 -> 6 / 15 (its structure's HP is 6 from the first frame)
        frames = ((15, 0xF00, 0x28000008), (15, GAUGE5_UNSET, 0x28000009), (15, 0xB40, 0x28000009), (6, 0, 0x28000008))
        self.assertEqual([self.reader({1: (15, hp, 15, temp, flags)}).hp_bars() for hp, temp, flags in frames],
                         [[("enemy", 0, n)] for n in (15, 15, 11, 6)])
        self.assertEqual(self.reader({1: (57, 57, 57, 47, 9)}).hp_bars(), [("enemy", 0, 47)])   # (48 HP and more)

    def test_black2_gauges(self):
        r = self.reader({0: (23, 20, 23, 0x1240, 9), 1: (18, 18, 18, 0x1200, 8)}, "b2w2")
        self.assertEqual(r.hp_bars(), [("player", 1, 18), ("enemy", 0, 18)])

    def test_double(self):
        r = self.reader({k: (31 + k, 10 + k, 31 + k, 0, 8) for k in (2, 3, 4, 5)})
        self.assertEqual(r.hp_bars(), [("player", 1, 12), ("enemy", 0, 13), ("player", 3, 14), ("enemy", 1, 15)])

    def test_not_shown(self):
        r = self.reader({1: (20, 15, 15, 0, 8)})   # (just sent out: `battle` has not looked at it yet)
        self.assertEqual(r.hp_bars(), [])
        r = self.reader({1: (15, 15, 15, 0, 8)})
        r.ram()[self.TAG] = 0                       # (the battle is over)
        self.assertEqual(r.hp_bars(), [])
        r.fight = (0.0, {}, [])
        self.assertEqual(r.hp_bars(), [])
        del r.fight
        self.assertEqual(r.hp_bars(), [])

    def test_structure(self):
        self.assertEqual(BATTLE_POKEMON5.offset("max_hp"), 0x0E)


if __name__ == "__main__":
    unittest.main()

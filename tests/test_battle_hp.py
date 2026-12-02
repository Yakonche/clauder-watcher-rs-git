"""Gen 1/2: the battle screen's HP bars (what the window's cards follow while a bar drains) and has_text (map tiles
read as letters are not a message). Offline, no ROM.

python -m unittest test_battle_hp   (from src\\)"""
import unittest

import ram_base
from ram_base import HP_BAR_AT, HP_BAR_GLYPHS, TRANSFORMED, bar_pixels, has_text, shown_hp, stale_foe


def screen(gen, enemy_px=None, player_px=None, number=""):
    """A 20x18 tile screen with the battle's HP bars (DrawHPBar) of these pixels, blank tiles elsewhere."""
    t = bytearray([0x7F] * 360)
    (l1, l2), empty = HP_BAR_GLYPHS[gen]
    for side, px in (("enemy", enemy_px), ("player", player_px)):
        if px is None:
            continue
        c, r = HP_BAR_AT[side]
        at = r * 20 + c
        t[at], t[at + 1] = l1, l2
        for k in range(ram_base.HP_BAR_TILES):
            t[at + 2 + k] = empty + max(0, min(8, px - 8 * k))
    return bytes(t), number


class FakeReader(ram_base.Reader):
    def __init__(self, gen, tiles, number=""):
        self.gen, self._tiles, self._number = gen, tiles, number

    def tiles(self):
        return self._tiles

    def screen_text(self):
        rows = [" " * 20 for _ in range(18)]
        c, r = HP_BAR_AT["player"]
        rows[r + 1] = (" " * (c + 2) + self._number).ljust(20)
        return rows


class BarTest(unittest.TestCase):
    def test_pixels_of_hp(self):
        self.assertEqual(bar_pixels(97, 97), 48)
        self.assertEqual(bar_pixels(9, 97), 4)        # (Crystal's red Gyarados at 9/97: 4 pixels on screen)
        self.assertEqual(bar_pixels(1, 300), 1)       # (still alive: never an empty bar)
        self.assertEqual(bar_pixels(0, 50), 0)

    def test_read_bars(self):
        for gen in (1, 2):
            for e, p in ((48, 18), (4, 0), (0, 47), (31, 8)):
                r = FakeReader(gen, screen(gen, e, p)[0])
                self.assertEqual((r.hp_bar("enemy"), r.hp_bar("player")), (e, p), (gen, e, p))

    def test_no_bar(self):
        r = FakeReader(2, screen(2)[0])
        self.assertIsNone(r.hp_bar("enemy"))
        # the other generation's tiles, or a bar not filled from the left: not a battle HP bar
        self.assertIsNone(FakeReader(1, screen(2, 30)[0]).hp_bar("enemy"))
        t = bytearray(screen(2, 8)[0])
        c, r_ = HP_BAR_AT["enemy"]
        t[r_ * 20 + c + 2], t[r_ * 20 + c + 3] = 0x62, 0x6A   # empty then full
        self.assertIsNone(FakeReader(2, bytes(t)).hp_bar("enemy"))

    def test_player_number(self):
        r = FakeReader(2, screen(2, 48, 30)[0], "77/ 77")
        self.assertEqual(r.hp_number(), (77, 77))


class ShownTest(unittest.TestCase):
    def test_bar_draining(self):
        # Axoloto 32 -> 27 / 32 HP (seen in Crystal): the bar goes 48, 46, 44, 42, 40 pixels
        self.assertEqual([shown_hp(27, 32, px) for px in (48, 46, 44, 42, 40)], [32, 31, 29, 28, 27])

    def test_settled_and_hidden(self):
        self.assertEqual(shown_hp(9, 97, 4), 9)       # the bar has reached the HP: the exact HP
        self.assertEqual(shown_hp(9, 97, None), 9)    # no bar on screen

    def test_player_number_first(self):
        # the player's box counts down 1 HP at a time, its bar's pixels lag behind
        self.assertEqual(shown_hp(0, 21, 18, number=7), 7)
        self.assertEqual(shown_hp(0, 21, 0, number=0), 0)

    def test_battle_hp_active_from_battle_copy(self):
        class R(FakeReader):
            species = {1: "RATTATA"}

            def s(self, sym):
                return 0

            def read_struct(self, layout, a):
                return {"species": 1, "hp": 0, "max_hp": 21, "level": 6, "status": 0}
        party = [{"slot": 0, "species": "RATTATA", "hp": 8, "max_hp": 21, "level": 6, "status": ""}]
        enemy = {"hp": 27, "max_hp": 32}
        r = R(2, screen(2, 44, 10)[0], " 4/ 21")
        r.battle_hp(enemy, party, 0)
        self.assertEqual(party[0]["hp"], 0)           # the battle copy's HP, not the party's stale 8
        self.assertEqual(party[0]["hp_shown"], 4)     # the box's number while the bar drains
        self.assertEqual(enemy["hp_shown"], 29)
        # no bars on screen (a menu over them): no hp_shown, the cards slide by themselves
        party[0].pop("hp_shown")
        enemy = {"hp": 27, "max_hp": 32}
        R(2, screen(2)[0]).battle_hp(enemy, party, 0)
        self.assertNotIn("hp_shown", enemy)
        self.assertNotIn("hp_shown", party[0])


class HasTextTest(unittest.TestCase):
    def test_map_tiles_are_not_text(self):
        # Rocket Base B1F's floor (Crystal): its tiles share the letter P's number
        rows = ["····················"] * 15 + ["·········\\···P·P·P·P", "·········\\··········", "·········\\···P·P·P·P"]
        self.assertFalse(has_text(rows))

    def test_text(self):
        self.assertTrue(has_text(["│Alors...          │", "│Courage camarade! │"]))
        self.assertTrue(has_text([" RATTATA  ′6 ♂", "   8/ 21"]))
        self.assertFalse(has_text(["│OK                │"]))   # (short: the box rule of game_text.has_text)


class StaleFoeTest(unittest.TestCase):
    """A trainer's battle that starts: wEnemyMon still holds the last battle's Pokémon (seen: a Caterpie L10 at the
    start of the rival's battle at Indigo Plateau, ~200 frames until his Sneasel came out)."""
    party = [{"species": 215, "dvs": 0x9888, "level": 45}, {"species": 169, "dvs": 0x9888, "level": 48}]

    def test_the_last_battles_foe_is_stale(self):
        self.assertTrue(stale_foe({"species": 10, "dvs": 0x1234}, self.party, 0))

    def test_this_trainers_foe_is_not(self):
        self.assertFalse(stale_foe({"species": 215, "dvs": 0x9888}, self.party, 0))
        # (fainted, until the next one comes out: still his)
        self.assertFalse(stale_foe({"species": 169, "dvs": 0x9888, "hp": 0}, self.party, 0))

    def test_transformed_or_no_party(self):
        self.assertFalse(stale_foe({"species": 132, "dvs": 0x1234}, self.party, TRANSFORMED))
        self.assertFalse(stale_foe({"species": 10, "dvs": 0x1234}, [], 0))


if __name__ == "__main__":
    unittest.main()

"""The Repel's steps left: read in each generation (repel_steps), said by `state` and at the end of goto / walk."""
import os
import sys
import unittest
from types import SimpleNamespace

import numpy as np

os.environ.setdefault("CLAUDE_POKEMON_NO_ICONS", "1")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import play  # noqa: E402
import repel  # noqa: E402
from ds_layouts import REPEL5, ROAMER4, SAVE4, SAVE5  # noqa: E402
from game_map import MapMixin  # noqa: E402
from ram3 import Gen3Reader  # noqa: E402
from ram4_menus import Gen4Menus  # noqa: E402
from ram5 import Gen5Reader  # noqa: E402
from ram_gen1 import Gen1Reader  # noqa: E402
from ram_gen2 import Gen2Reader  # noqa: E402

A_LETTER = 0x80   # (the player's name's first letter: a game is loaded)


class Steps(unittest.TestCase):
    def test_gen1(self):
        mem = {1: A_LETTER, 2: 37}
        r = SimpleNamespace(rd=mem.get, s={"wPlayerName": 1, "wRepelRemainingSteps": 2}.get)
        self.assertEqual(Gen1Reader.repel_steps(r), 37)
        mem[1] = 0   # (the title screen)
        self.assertIsNone(Gen1Reader.repel_steps(r))

    def test_gen2(self):
        r = SimpleNamespace(rd={2: 200}.get, s={"wRepelEffect": 2}.get, save_loaded=lambda: True)
        self.assertEqual(Gen2Reader.repel_steps(r), 200)
        r.save_loaded = lambda: False
        self.assertIsNone(Gen2Reader.repel_steps(r))

    def test_gen3_var_by_family(self):
        """vars[] of SaveBlock1 + 2 x (VAR_REPEL_STEP_COUNT - 0x4000)."""
        for name, at in (("emerald", 0x139C + 0x42), ("rubis", 0x1340 + 0x42), ("firered", 0x1000 + 0x40)):
            r = SimpleNamespace(name=name, ready=lambda: True, sb1=lambda: 0x02025000,
                                bus=SimpleNamespace(u16={0x02025000 + at: 250}.get))
            self.assertEqual(Gen3Reader.repel_steps(r), 250, name)
        r.ready = lambda: False
        self.assertIsNone(Gen3Reader.repel_steps(r))

    def test_gen4_by_family(self):
        self.assertEqual({f: s.offset("repel_steps") for f, s in SAVE4.items()},
                         {"pt": 0x7FF4 + 6 * ROAMER4.size + 7, "dp": 0x73A0 + 3 * ROAMER4.size + 4,
                          "hgss": 0x68B4 + 4 * ROAMER4.size + 5})
        for save4 in SAVE4.values():
            mem = np.zeros(0x9000, np.uint8)
            mem[0x100 + save4.offset("repel_steps")] = 12
            r = SimpleNamespace(general=lambda: 0x100, party_at=None, save4=save4, ram=lambda: mem,  # noqa: B023
                                sv={"party": save4.offset("party") + 8})
            self.assertEqual(Gen4Menus.repel_steps(r), 12)
            r.general, r.party_at = (lambda: None), 0x100 + r.sv["party"]   # (in a battle: from the team)
            self.assertEqual(Gen4Menus.repel_steps(r), 12)
            r.party_at = None
            self.assertIsNone(Gen4Menus.repel_steps(r))

    def test_gen5_by_family(self):
        self.assertEqual({f: SAVE5[f].offset("encount") + at for f, at in REPEL5.items()},
                         {"bw": 0x21B31, "b2w2": 0x2192D})
        for fam in REPEL5:
            mem = np.zeros(0x23000, np.uint8)
            mem[0x100 + SAVE5[fam].offset("encount") + REPEL5[fam]] = 99
            r = SimpleNamespace(held=lambda at: True, party_at=0, family=fam, save5=SAVE5[fam],
                                save_at=lambda: 0x100, ram=lambda: mem)  # noqa: B023
            self.assertEqual(Gen5Reader.repel_steps(r), 99)
            r.ram = lambda: None   # (memory not there: never an error)
            self.assertIsNone(Gen5Reader.repel_steps(r))
            r.held = lambda at: False
            self.assertIsNone(Gen5Reader.repel_steps(r))


class Note(unittest.TestCase):
    def test_nothing_to_say(self):
        for before, after in ((0, 0), (None, None), (None, 0), (30, None), (100, 90), (0, 100)):
            self.assertEqual(repel.note(before, after, 5), "", (before, after))

    def test_few_steps_left(self):
        self.assertIn("Repousse : encore 25 pas avant qu'il s'arrête", repel.note(30, 25, 5))
        self.assertEqual(repel.note(30, 26, 4), "")
        self.assertIn("le jeu refuse avant", repel.note(30, 25, 5, gen=2))
        self.assertIn("dès maintenant", repel.note(30, 25, 5, gen=1))   # (Gen 1 takes another at once)

    def test_stopped_with_a_longer_way_to_go(self):
        self.assertIn("encore 40 pas pour 55 pas de chemin", repel.note(45, 40, 60))
        self.assertNotIn("de chemin", repel.note(10, 1, 11))   # (arrived: a ledge, a turn)

    def test_ran_out(self):
        self.assertTrue(repel.note(5, 0, 5).startswith(" ; le Repousse est terminé : remets-en un"))
        self.assertIn("(il restait 5 pas pour un chemin de 12)", repel.note(5, 0, 12))


class FakeGame(MapMixin):
    """A Gen 2 game on 9 x 10 tiles of floor, where a step costs one of the Repel's."""
    gen, blind = 2, False

    def __init__(self, steps):
        self.pos, self.steps = [5, 5], steps
        self.r = SimpleNamespace(position=lambda: (1, *self.pos), in_battle=lambda: 0, stepping=lambda: False,
                                 repel_steps=lambda: self.steps, walk_grid=lambda: ["." * 10] * 9)

    def full_map(self):
        return None

    def field_message12(self):
        return "Effet du REPOUSSE terminé." if self.steps == 0 else None

    def settle(self):
        pass

    def tick(self, n=1):
        pass

    def press(self, d, hold=10, after=8):
        dx, dy = {"right": (1, 0), "left": (-1, 0), "down": (0, 1), "up": (0, -1)}[d]
        self.pos = [self.pos[0] + dx, self.pos[1] + dy]
        self.steps = max(self.steps - 1, 0) if self.steps else self.steps


class Walk(unittest.TestCase):
    def test_walk(self):
        self.assertEqual(FakeGame(200).walk(3, 0), "walked 3 steps")
        self.assertTrue(FakeGame(12).walk(2, 0).startswith("walked 2 steps ; Repousse : encore 10 pas"))

    def test_goto_says_it_once(self):
        out = FakeGame(20).goto(8, 7)   # (two walks: right, then down)
        self.assertTrue(out.startswith("arrived ; Repousse : encore 15 pas"), out)
        self.assertEqual(out.count("Repousse"), 1)

    def test_goto_longer_than_the_repel(self):
        out = FakeGame(2).goto(9, 7)
        self.assertTrue(out.startswith("interrupted by a dialogue after"), out)
        self.assertIn("lu : Effet du REPOUSSE terminé.", out)
        self.assertIn("le Repousse est terminé (il restait 2 pas pour un chemin de 6)", out)

    def test_a_reader_without_it(self):
        g = FakeGame(3)
        del g.r.repel_steps
        self.assertEqual(g.walk(2, 0), "walked 2 steps")

    def test_an_op_that_raises_leaves_the_next_one_its_note(self):
        g = FakeGame(12)
        g.press = lambda *a, **k: 1 / 0
        with self.assertRaises(ZeroDivisionError):
            g.walk(1, 0)
        del g.press
        self.assertIn("Repousse", g.walk(1, 0))


class State(unittest.TestCase):
    ST = {"map": "Route 45", "map_id": "5:8", "x": 1, "y": 2, "facing": "up", "money": 0, "badges": [], "dex_owned": 0,
          "battle": 0, "msg": "", "party": [], "screen": None, "grid": None}

    def test_line(self):
        self.assertIn("Repousse : 37 pas restants", play.fmt({**self.ST, "repel": 37}))
        self.assertNotIn("Repousse", play.fmt(dict(self.ST)))
        self.assertNotIn("Repousse", play.fmt({**self.ST, "repel": 37}, "walk"))   # (its answer has the note)


if __name__ == "__main__":
    unittest.main()

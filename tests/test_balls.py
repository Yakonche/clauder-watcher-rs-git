"""Catch maths (src/balls.py): each ball's rule and the per-generation formulas, on cases worked out by hand from
the games' rules (pret decomps for Gen 3 / 4, Bulbapedia for Gen 5).

    .venv\\Scripts\\python -m unittest discover tests
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import balls  # noqa: E402


def facts(gen=4, level=20, types=("NORMAL",), dex=1, gender=None, **extra):
    foe = {"level": level, "types": list(types), "dex": dex, "gender": gender, "hp": 40, "max_hp": 40, "status": ""}
    return {"gen": gen, "foe": foe, "rate": 45, **extra}


class BallRules(unittest.TestCase):
    def test_plain_balls(self):
        self.assertEqual(balls.bonus("ultra", facts()).mult, 2)
        self.assertEqual(balls.bonus("great", facts()).mult, 1.5)
        self.assertEqual(balls.bonus("poke", facts()), balls.Bonus(1, ""))

    def test_net(self):
        self.assertEqual(balls.bonus("net", facts(types=("WATER",))).mult, 3)
        self.assertEqual(balls.bonus("net", facts(types=("FIRE",))).mult, 1)

    def test_nest_by_generation(self):
        self.assertEqual(balls.bonus("nest", facts(gen=4, level=10)).mult, 3.0)    # (40 - 10) / 10
        self.assertEqual(balls.bonus("nest", facts(gen=5, level=10)).mult, 3.1)    # (41 - 10) / 10
        self.assertEqual(balls.bonus("nest", facts(gen=4, level=35)).mult, 1)      # at least 1

    def test_timer(self):
        self.assertEqual(balls.bonus("timer", facts(gen=4, turns=5)).mult, 1.5)    # (5 + 10) / 10
        self.assertEqual(balls.bonus("timer", facts(gen=4, turns=40)).mult, 4)     # capped
        self.assertAlmostEqual(balls.bonus("timer", facts(gen=5, turns=1)).mult, 1 + 1229 / 4096)
        self.assertEqual(balls.bonus("timer", facts(gen=5, turns=20)).mult, 4)
        self.assertEqual(balls.bonus("timer", facts()).mult, 1)                    # turns not read

    def test_quick(self):
        self.assertEqual(balls.bonus("quick", facts(gen=4, turns=0)).mult, 4)
        self.assertEqual(balls.bonus("quick", facts(gen=5, turns=0)).mult, 5)
        self.assertEqual(balls.bonus("quick", facts(gen=4, turns=1)).mult, 1)

    def test_level(self):
        mine = lambda lv: {"level": lv}  # noqa: E731
        self.assertEqual(balls.bonus("level", facts(level=10, mine=mine(11))).mult, 2)
        self.assertEqual(balls.bonus("level", facts(level=10, mine=mine(22))).mult, 4)
        self.assertEqual(balls.bonus("level", facts(level=10, mine=mine(44))).mult, 8)
        self.assertEqual(balls.bonus("level", facts(level=10, mine=mine(10))).mult, 1)

    def test_heavy_steps(self):
        add = lambda w: balls.bonus("heavy", facts(weight=w)).rate_add  # noqa: E731
        self.assertEqual([add(2047), add(2048), add(3071), add(3072), add(4095), add(4096)], [-20, 20, 20, 30, 30, 40])
        self.assertIn("204,8 kg", balls.bonus("heavy", facts(weight=2048)).why)

    def test_love_and_moon(self):
        mine = {"dex": 29, "gender": 0}
        self.assertEqual(balls.bonus("love", facts(dex=29, gender=1, mine=mine)).mult, 8)
        self.assertEqual(balls.bonus("love", facts(dex=29, gender=0, mine=mine)).mult, 1)
        self.assertEqual(balls.bonus("moon", facts(dex=35)).mult, 4)               # Clefairy: Moon Stone family
        self.assertEqual(balls.bonus("moon", facts(dex=25)).mult, 1)

    def test_unread_conditions_count_as_x1(self):
        for key in ("repeat", "dusk", "lure", "fast", "dive"):
            b = balls.bonus(key, facts())
            self.assertEqual(b.mult, 1, key)
            self.assertIn("non lu", b.why, key)


class Formulas(unittest.TestCase):
    def test_gen34_sure_and_none(self):
        self.assertEqual(balls.chance34(255, 20, 1, 100, "SLP"), 1.0)   # a > 254
        self.assertEqual(balls.chance34(2, 10, 100, 100, ""), 0.0)      # a = 2 * 100 // 300 = 0

    def test_gen34_status_doubles_a(self):
        # rate 45, Poké Ball, full HP: a = 45 * 100 / 300 = 15; asleep: 30
        self.assertLess(balls.chance34(45, 10, 40, 40, ""), balls.chance34(45, 10, 40, 40, "SLP"))
        self.assertEqual(balls.chance34(45, 10, 40, 40, "SLP"), balls.chance34(90, 10, 40, 40, ""))

    def test_gen34_monotonic_in_hp(self):
        odds = [balls.chance34(45, 15, hp, 100, "") for hp in (100, 50, 1)]
        self.assertEqual(odds, sorted(odds))

    def test_gen5_critical_capture_steps(self):
        base = balls.chance5(45, 1, 40, 40, "", 0)
        self.assertGreater(balls.chance5(45, 1, 40, 40, "", 601), base)   # more species caught: more criticals
        self.assertEqual(balls.chance5(255, 3, 1, 40, "SLP", 0), 1.0)

    def test_pick_never_the_master_ball(self):
        rows = [{"key": "master", "chance": 1.0, "price": 0, "qty": 1, "id": 1},
                {"key": "poke", "chance": 0.3, "price": 200, "qty": 5, "id": 4}]
        self.assertEqual(balls.pick(rows)["key"], "poke")


class LastItem(unittest.TestCase):
    """The battle bag's « Dernier objet utilisé » bar (Gen 4): BattleSystem bagCursor +0x5C, item +0x1E."""

    def reader(self, item, pocket, qty):
        import numpy as np
        from ram4 import RAM0
        mem = np.zeros(0x10000, np.uint8)
        bs, cur, bag = RAM0 + 0x100, RAM0 + 0x400, RAM0 + 0x1000
        mem[0x100 + 0x58:0x100 + 0x60] = np.frombuffer(np.array([bag, cur], "<u4").tobytes(), np.uint8)
        mem[0x400 + 0x1E:0x400 + 0x22] = np.frombuffer(np.array([item, pocket], "<u2").tobytes(), np.uint8)
        mem[0x1000 + 4 * 300:0x1000 + 4 * 301] = np.frombuffer(np.array([item, qty], "<u2").tobytes(), np.uint8)

        class R:
            family = "dpt"
            ram = staticmethod(lambda: mem)
            u32 = staticmethod(lambda a: int(mem[a - RAM0:a - RAM0 + 4].view("<u4")[0]))
            is_ptr = staticmethod(lambda a: RAM0 <= a < RAM0 + len(mem))
        old = balls.battle_system4
        balls.battle_system4 = lambda r: bs
        self.addCleanup(setattr, balls, "battle_system4", old)
        return R()

    def test_the_item_of_the_bar(self):
        self.assertEqual(balls.last_item4(self.reader(2, 2, 28)), 2)

    def test_an_item_used_up_is_not_offered(self):
        self.assertIsNone(balls.last_item4(self.reader(23, 0, 0)))

    def test_no_item_or_a_strange_pocket(self):
        self.assertIsNone(balls.last_item4(self.reader(0, 0, 5)))
        self.assertIsNone(balls.last_item4(self.reader(2, 9, 5)))


class LastItem5(unittest.TestCase):
    """Gen 5: the bar's item in the heap block "myitem_savedata.c", data (tag + 0x18) + 0x28."""

    def reader(self, item, pocket, qty):
        import numpy as np
        mem = np.zeros(0x10000, np.uint8)
        tag = 0x200
        mem[tag - 0x14:tag - 0x12] = np.frombuffer(b"DU", np.uint8)
        mem[tag:tag + 18] = np.frombuffer(b"myitem_savedata.c\0", np.uint8)
        mem[tag + 0x40:tag + 0x44] = np.frombuffer(np.array([item, pocket], "<u2").tobytes(), np.uint8)
        bag = 0x4000
        mem[bag + 0x7D8:bag + 0x7DC] = np.frombuffer(np.array([item, qty], "<u2").tobytes(), np.uint8)

        class Save:
            offset = staticmethod(lambda name: bag)

        class R:
            POCKETS = (("items", 0x000, 310), ("medicine", 0x7D8, 48))
            save5 = Save()
            ram = staticmethod(lambda: mem)
            save_at = staticmethod(lambda: 0)
        return R()

    def test_the_item_of_the_bar(self):
        r = self.reader(155, 0, 3)
        self.assertEqual(balls.last_item5(r), 155)
        self.assertEqual(balls.last_item(r), 155)   # (no battle_at: Gen 5)

    def test_used_up_none_or_strange(self):
        self.assertIsNone(balls.last_item5(self.reader(30, 0, 0)))
        self.assertIsNone(balls.last_item5(self.reader(0, 0, 3)))
        self.assertIsNone(balls.last_item5(self.reader(4, 7, 3)))


if __name__ == "__main__":
    unittest.main()

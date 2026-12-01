"""menus: the menu model, the planner (plan, blind, search, seq) and the drivers (drive, walk)."""
import itertools
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import menus  # noqa: E402
from menus import Menu, Stop, WAIT, blind, drive, plan, search, seq, walk  # noqa: E402


def apply(menu, cur, keys):
    """Where the keys take the cursor (Menu.step, page keys included)."""
    for k in keys:
        cur = menu.step(cur, k)
    return cur


def shortest(menu, cur, target):
    """Breadth first over Menu.moves: the fewest presses (the reference for plan's optimality)."""
    p = search(cur, target, menu.moves)
    return None if p is None else len(p)


class Lists(unittest.TestCase):
    def test_vertical_no_wrap(self):
        m = Menu(5)
        self.assertEqual(plan(m, 0, 3), ["down"] * 3)
        self.assertEqual(plan(m, 4, 1), ["up"] * 3)
        self.assertEqual(plan(m, 2, 2), [])

    def test_unknown_count_and_out_of_range(self):
        m = Menu()   # (a list whose length is not known: no wrap needed)
        self.assertEqual(plan(m, 0, 40), ["down"] * 40)
        self.assertEqual(plan(m, -1, 0), ["down"])   # (Gen 1 / 2: a row read above the list)
        self.assertEqual(plan(m, 30, 2), ["up"] * 28)

    def test_vertical_wrap_shortest(self):
        m = Menu(7, wrap=True)
        for c, t in itertools.product(range(7), repeat=2):
            d = (t - c) % 7
            want = ["down"] * d if d <= 3 else ["up"] * (7 - d)
            self.assertEqual(plan(m, c, t), want if c != t else [], (c, t))

    def test_ties(self):
        self.assertEqual(plan(Menu(4, wrap=True), 0, 2), ["down", "down"])
        self.assertEqual(plan(Menu(4, wrap=True, tie="back"), 0, 2), ["up", "up"])
        self.assertEqual(plan(Menu(6, horizontal=True, wrap=True), 1, 4), ["right"] * 3)

    def test_wrap_congruent_out_of_range(self):
        # (an index read outside the menu, congruent to the target: one press forward, as the old loops did)
        self.assertEqual(plan(Menu(7, wrap=True), 7, 0), ["down"])
        self.assertEqual(plan(Menu(3, horizontal=True, wrap=True), 5, 2), ["right"])

    def test_horizontal(self):
        m = Menu(5, horizontal=True)
        self.assertEqual(plan(m, 1, 3), ["right", "right"])
        self.assertEqual(plan(m, 3, 0), ["left"] * 3)
        self.assertEqual(plan(Menu(horizontal=True), 9, 1), ["left"] * 8)   # (no count: no wrap, no fold)

    def test_items(self):
        m = Menu(items=["FIGHT", "BAG", "POKéMON", "RUN"], cols=2)
        self.assertEqual(m.count, 4)
        self.assertEqual(plan(m, 0, m.index("RUN")), ["right", "down"])

    def test_keys_renamed(self):
        m = Menu(3, horizontal=True, wrap=True, keys={"right": "next", "left": "back"})
        self.assertEqual(plan(m, 0, 2), ["back"])
        self.assertEqual(plan(m, 0, 1), ["next"])


class Grids(unittest.TestCase):
    def test_orders(self):
        m = Menu(4, cols=2)
        self.assertEqual(plan(m, 0, 3), ["right", "down"])
        self.assertEqual(plan(Menu(4, cols=2, order="yx"), 0, 3), ["down", "right"])
        self.assertEqual(plan(m, 3, 0), ["left", "up"])

    def test_box_grid(self):
        # a box: 6 a row, a row goes round (right on a tie), up / down first, no wrap between rows
        m = Menu(cols=6, wrap_x=True, order="yx")
        self.assertEqual(plan(m, 0, 5), ["left"])
        self.assertEqual(plan(m, 0, 3), ["right"] * 3)
        self.assertEqual(plan(m, 2, 29), ["down"] * 4 + ["right"] * 3)
        self.assertEqual(plan(m, 29, 0), ["up"] * 4 + ["right"])
        for pos, want in itertools.product(range(30), repeat=2):
            if pos == want:
                continue
            if pos // 6 != want // 6:
                first = "down" if want // 6 > pos // 6 else "up"
            else:
                first = "right" if (want % 6 - pos % 6) % 6 <= 3 else "left"
            self.assertEqual(plan(m, pos, want)[0], first, (pos, want))
            self.assertEqual(apply(Menu(30, cols=6, wrap_x=True), pos, plan(m, pos, want)), want)

    def test_fold_bits(self):
        # Gen 3's battle menus: the cursor byte tested by its bits (bit 0 the column, bit 1 the row), left / right
        # first; an index past the grid folds onto it, so it may need no press at all
        m = Menu(4, cols=2, fold=True)
        for cur, want in itertools.product(range(256), range(4)):
            if (cur & 1) != (want & 1):
                first = ["right" if want & 1 else "left"]
            elif (cur & 2) != (want & 2):
                first = ["down" if want & 2 else "up"]
            else:
                first = []
            self.assertEqual(plan(m, cur, want)[:1], first, (cur, want))

    def test_plan_is_shortest(self):
        rnd = random.Random(4)
        for _ in range(300):
            cols, rows = rnd.randint(1, 7), rnd.randint(1, 7)
            m = Menu(cols * rows, cols=cols, wrap_x=rnd.random() < .5, wrap_y=rnd.random() < .5,
                     order=rnd.choice("xy yx".split()), tie=rnd.choice(("forward", "back")))
            c, t = rnd.randrange(cols * rows), rnd.randrange(cols * rows)
            keys = plan(m, c, t)
            self.assertEqual(apply(m, c, keys), t)
            self.assertEqual(len(keys), shortest(m, c, t), (cols, rows, c, t))

    def test_major_col(self):
        m = Menu(cols=14, rows=6, major="col")
        self.assertEqual(m.xy(6 * 3 + 2), (3, 2))
        self.assertEqual(m.at(3, 2), 20)
        self.assertEqual(plan(m, 0, 20), ["right"] * 3 + ["down"] * 2)


class Holes(unittest.TestCase):
    def test_step_skips_missing(self):
        m = Menu(cols=4, rows=2, wrap=True, cells={0, 2, 3, 6})
        self.assertEqual(m.step(0, "right"), 2)
        self.assertEqual(m.step(3, "right"), 0)   # (round, the missing 1 skipped)
        self.assertEqual(m.step(2, "down"), 6)
        self.assertEqual(m.step(3, "down"), 3)   # (7 missing, round to itself)
        self.assertEqual(plan(m, 0, 6), ["right", "up"])   # (0 -> 2, up round to 6)

    def test_holes_shortest_and_reachable(self):
        rnd = random.Random(7)
        for _ in range(200):
            cols, rows = rnd.randint(2, 6), rnd.randint(2, 6)
            cells = {i for i in range(cols * rows) if rnd.random() < .7} or {0}
            m = Menu(cols * rows, cols=cols, wrap=rnd.random() < .5, cells=cells)
            c, t = rnd.choice(sorted(cells)), rnd.choice(sorted(cells))
            keys = plan(m, c, t)
            if shortest(m, c, t) is None:
                self.assertEqual(keys, [])
            else:
                self.assertEqual(apply(m, c, keys), t)
                self.assertEqual(len(keys), shortest(m, c, t))

    def test_search_extra_moves(self):
        # a keyboard of two pages: the arrows on each, "select" switches the page
        grids = [Menu(cols=3, rows=2, wrap=True), Menu(cols=3, rows=2, wrap=True, cells={0, 1, 2})]

        def moves(at):
            pg, k = at
            for way in menus.WAYS:
                yield way, (pg, grids[pg].step(k, way))
            yield "select", (1 - pg, 0)
        self.assertEqual(search((0, 4), (1, 2), moves), ["select", "left"])
        self.assertEqual(search((0, 4), (0, 4), moves), [])
        self.assertIsNone(search((1, 0), (1, 5), moves))


class Pages(unittest.TestCase):
    def test_page_keys(self):
        m = Menu(30, page=6)
        self.assertEqual(m.step(3, "right"), 9)
        self.assertEqual(m.step(27, "right"), 29)   # (stops at the end)
        self.assertEqual(m.step(2, "left"), 0)
        self.assertEqual(plan(m, 0, 13), ["right", "right", "down"])
        self.assertEqual(plan(m, 29, 0), ["left"] * 5)
        for c, t in itertools.product(range(30), repeat=2):
            keys = plan(m, c, t)
            self.assertEqual(apply(m, c, keys), t)
            self.assertLessEqual(len(keys), abs(t - c))


class Blind(unittest.TestCase):
    def test_gen12_battle(self):
        m = Menu(4, cols=2, order="yx")
        self.assertEqual(seq(blind(m, 0) + ["a"]), "left up a")
        self.assertEqual(seq(blind(m, 3) + ["a"]), "left up down right a")

    def test_list_home(self):
        self.assertEqual(blind(Menu(), 0, home=5), ["up"] * 5)
        self.assertEqual(blind(Menu(), 2, home=2), ["up", "up", "down", "down"])


class Seq(unittest.TestCase):
    def test_runs(self):
        self.assertEqual(seq([]), "")
        self.assertEqual(seq(["up", "up", "up", "a"]), "up*3 a")
        self.assertEqual(seq(["right", "hold:right:2", "down"]), "right hold:right:2 down")

    def test_region_map(self):
        def old(dx, dy):   # (the reader's map_keys before the engine)
            out = []
            for d, lo, hi in ((dx, "left", "right"), (dy, "up", "down")):
                key, n = (hi if d > 0 else lo), abs(d)
                if n > 1:
                    out.append(f"{key}*{n // 2}" if n > 3 else key)
                if n % 2:
                    out.append(f"hold:{key}:2")
            return " ".join(out)
        m = Menu(cols=None, stride=2, fine="hold:{}:2")
        for dx, dy in itertools.product(range(-25, 26), repeat=2):
            self.assertEqual(seq(plan(m, (0, 0), (dx, dy))), old(dx, dy), (dx, dy))
        self.assertEqual(plan(m, (3, 4), (6, 4)), ["right", "hold:right:2"])


class Sim:
    """A cursor in a menu: read() / press(k), presses logged; `lose`: presses that do nothing (their numbers)."""

    def __init__(self, menu, cur, lose=(), reads=None):
        self.menu, self.cur, self.lose, self.log, self.reads = menu, cur, set(lose), [], reads

    def read(self):
        if self.reads:
            r = self.reads.pop(0)
            if r is not None and r != "cur":
                return r
            if r is None:
                return None
        return self.cur

    def press(self, k):
        self.log.append(k)
        if len(self.log) not in self.lose:
            self.cur = self.menu.step(self.cur, k)


class Drive(unittest.TestCase):
    def test_reaches(self):
        m = Menu(8)
        s = Sim(m, 1)
        r = drive(s.read, s.press, 5, menu=m, tries=10)
        self.assertTrue(r)
        self.assertEqual((r.why, r.at, r.presses, s.log), ("there", 5, 4, ["down"] * 4))

    def test_lost_press_retried(self):
        m = Menu(8)
        s = Sim(m, 1, lose={2, 3})
        r = drive(s.read, s.press, 4, menu=m, tries=10)
        self.assertTrue(r)
        self.assertEqual(s.log, ["down"] * 5)

    def test_tries_and_final(self):
        m = Menu(8)
        s = Sim(m, 0)
        r = drive(s.read, s.press, 4, menu=m, tries=4)
        self.assertEqual((r.ok, r.why, len(s.log)), (False, "tries", 4))   # (no read after the 4th press)
        s = Sim(m, 0)
        r = drive(s.read, s.press, 4, menu=m, tries=4, final=True)
        self.assertEqual((r.ok, r.why, r.at), (True, "final", 4))
        r = drive(lambda: 1, lambda k: None, 4, menu=m, tries=2, final=lambda: 4)
        self.assertEqual((r.ok, r.why), (True, "final"))

    def test_lost(self):
        m = Menu(8)
        s = Sim(m, 0, reads=["cur", None])
        r = drive(s.read, s.press, 4, menu=m, tries=5)
        self.assertEqual((r.ok, r.why, s.log), (False, "lost", ["down"]))
        s = Sim(m, 0, reads=["cur", None])
        r = drive(s.read, s.press, 1, menu=m, tries=5, lost="stop", final=True)
        self.assertEqual((r.ok, r.why, r.at), (True, "final", 1))   # (the final read finds it there)

    def test_wait_and_stop(self):
        m = Menu(8)
        s = Sim(m, 0, reads=[WAIT, WAIT, "cur"])
        r = drive(s.read, s.press, 1, menu=m, tries=3)
        self.assertEqual((r.ok, r.why, s.log), (False, "tries", ["down"]))   # (the waits were tries)
        r = drive(lambda: Stop("closed"), s.press, 1, menu=m, tries=3)
        self.assertEqual((r.ok, r.why, r.said), (False, "stop", "closed"))
        r = drive(lambda: 0, s.press, 1, tries=3, step=lambda c: Stop("no way"))
        self.assertEqual((r.why, r.said, r.at), ("stop", "no way", 0))

    def test_stuck(self):
        log = []
        r = drive(lambda: 2, log.append, 5, menu=Menu(8), tries=10, stuck=3)
        self.assertEqual((r.why, len(log)), ("stuck", 3))   # (3 presses, the 4th read the same: stuck)

    def test_refused_and_key(self):
        r = drive(lambda: 0, lambda k: False, 3, menu=Menu(4, horizontal=True), tries=5)
        self.assertEqual((r.why, r.key, r.presses), ("refused", "right", 1))

    def test_stay_and_done(self):
        log = []
        r = drive(lambda: 2, log.append, 2, menu=Menu(8), tries=3, done=lambda c: False, stay="up")
        self.assertEqual((r.why, log), ("tries", ["up"] * 3))
        log = []
        r = drive(lambda: 6, log.append, 2, menu=Menu(4, cols=2, fold=True), tries=3, done=lambda c: False)
        self.assertEqual(log, [])   # (6 folds onto 2: nothing to press, nothing pressed)

    def test_burst(self):
        got = []
        cur = [(0, 0)]

        def press(keys):
            got.append(keys)
            cur[0] = (5, 2)
        m = Menu(cols=None, stride=2, fine="hold:{}:2")
        r = drive(lambda: cur[0], press, (5, 2), menu=m, tries=3, burst=True)
        self.assertTrue(r)
        self.assertEqual(got, [["right", "right", "hold:right:2", "down"]])


class Walk(unittest.TestCase):
    def test_open_loop(self):
        m = Menu(6)
        s = Sim(m, 4)
        self.assertTrue(walk(s.read, s.press, 1, m))
        self.assertEqual(s.log, ["up"] * 3)
        s = Sim(m, 4, lose={1})
        self.assertFalse(walk(s.read, s.press, 1, m))   # (a press lost: not there, no second try)

    def test_invalid(self):
        reads = []

        def read():
            reads.append(1)
            return 20
        self.assertFalse(walk(read, lambda k: self.fail("pressed"), 1, Menu(), valid=lambda at: at < 16))
        self.assertEqual(len(reads), 2)   # (checked anyway)
        reads.clear()
        self.assertFalse(walk(lambda: reads.append(1), lambda k: self.fail("pressed"), 1, Menu(), check=False))
        self.assertEqual(len(reads), 1)   # (None: no second read)


if __name__ == "__main__":
    unittest.main()

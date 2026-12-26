"""Items on the ground said beside the way (ground_items.py), the Great Marsh's mud (play4.wade, path, ds_map)."""
import sys
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import ds_map  # noqa: E402
import ground_items  # noqa: E402
import play4  # noqa: E402


def game(at=(1, 1), items=((5, 1),), battle=False):
    """A Gen 3 game on a 12 x 4 room."""
    rows = ["############", "#..........#", "#..........#", "############"]
    r = types.SimpleNamespace(at=at, position=lambda: ("m", *r.at), in_battle=lambda: battle)
    return types.SimpleNamespace(gen=3, r=r, full_map=lambda: {
        "rows": rows, "objects": [{"x": x, "y": y, "kind": "item"} for x, y in items] + [{"x": 3, "y": 2, "kind": "person"}]})


class Items(unittest.TestCase):
    def test_said_with_the_steps(self):
        self.assertEqual(ground_items.note(game(), "walk", "walked 2 steps"),
                         "walked 2 steps ; objet au sol (5,1) à 4 pas : ramasse-le (./g goto x y, puis press \"a\")")
        self.assertIn("(5,1) juste à côté", ground_items.note(game(at=(4, 1)), "goto", "arrived"))

    def test_nothing_to_say(self):
        self.assertEqual(ground_items.note(game(items=()), "walk", "ok"), "ok")
        self.assertEqual(ground_items.note(game(battle=True), "walk", "ok"), "ok")
        self.assertEqual(ground_items.note(game(), "fight", "ok"), "ok")
        self.assertEqual(ground_items.note(game(items=((5, 0),), at=(1, 2)), "map", "ok"), "ok")

    def test_out_of_reach(self):
        g = game(items=((9, 1),))
        rows = ["############", "#....#.....#", "#....#.....#", "############"]
        g.full_map = lambda: {"rows": rows, "objects": [{"x": 9, "y": 1, "kind": "item"}]}
        self.assertEqual(ground_items.note(g, "walk", "ok"), "ok")

    def test_not_for_ever(self):
        g = game()
        said = [ground_items.note(g, "walk", "ok") != "ok" for _ in range(6)]
        self.assertEqual(said, [True] * ground_items.TELLS + [False] * (6 - ground_items.TELLS))
        self.assertIn("objet au sol", ground_items.note(g, "state", ""))   # (asked for: always)

    def test_a_press_that_moved_nobody(self):
        g = game()
        ground_items.note(g, "walk", "ok")
        self.assertEqual(ground_items.note(g, "press", ""), "")
        g.r.at = (2, 1)
        self.assertTrue(ground_items.note(g, "press", "").startswith("objet au sol (5,1) à 3 pas"))


class Marsh(unittest.TestCase):
    def test_the_way_goes_round_the_deep_mud(self):
        rows = ["......", ".::::.", "......"]
        grid = {(x, y): c for y, row in enumerate(rows) for x, c in enumerate(row)}
        way = play4.path(grid, set(), (0, 1), (5, 1))
        self.assertEqual(len(way), 7)
        self.assertFalse([p for _, p in way if grid[p] == ":"])
        rows = ["......", "#%%%%#", "......"]   # (no way round)
        grid = {(x, y): c for y, row in enumerate(rows) for x, c in enumerate(row)}
        self.assertEqual(len(play4.path(grid, set(), (0, 0), (0, 2))), 4)

    def test_wade_turns_from_one_way_to_the_other(self):
        keys = []
        r = types.SimpleNamespace(on_map=lambda: True, sunk=lambda: len(keys) < 7)
        g = types.SimpleNamespace(r=r, press=lambda k, **_: keys.append(k), tick=lambda n: None)
        self.assertTrue(play4.wade(g, "left"))
        self.assertEqual(keys, ["left", "right"] * 3 + ["left"])

    def test_the_minimap_names_them(self):
        grid = {(x, y): c for y, row in enumerate(['""%', ",::"]) for x, c in enumerate(row)}
        reader = types.SimpleNamespace(player_icon=lambda: None)
        fm = ds_map.ds_full_map(reader, "marsh", grid, (0, 0), [], lambda x, y: "", {}, "outside")
        names = [[fm["labels"][k] for k in row] for row in fm["kinds"]]
        self.assertEqual(names, [["hautes herbes (marais)"] * 2 + ["hautes herbes (boue profonde)"],
                                 ["boue", "boue profonde", "boue profonde"]])
        self.assertEqual(fm["rows"], ['"""', "..."])


if __name__ == "__main__":
    unittest.main()

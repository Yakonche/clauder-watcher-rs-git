"""walk, Gen 1/2: a message box opened over the field (the Repel wore off) stops the walk at once and is quoted;
without a box the walk goes on (seen 2026-12-05 in Crystal: every goto after "Effet du REPOUSSE terminé." waited
~17 s to say "stopped at")."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from game_map import MapMixin  # noqa: E402
from game_text import TextMixin  # noqa: E402

CHARS = {i + 0x80: ch for i, ch in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ")}
CHARS.update({0x7F: " ", 0xE8: ".", 0x79: "┌", 0x7A: "─", 0x7B: "┐", 0x7C: "│", 0x7D: "└", 0x7E: "┘"})
CODE = {ch: code for code, ch in CHARS.items()}


def screen(lines=None):
    """20x18 tiles: grass (0x01) everywhere, or the message box on rows 12-17 with `lines` on rows 14 and 16."""
    t = bytearray([0x01] * 360)
    if lines is not None:
        rows = ["┌" + "─" * 18 + "┐"] + ["│" + " " * 18 + "│"] * 4 + ["└" + "─" * 18 + "┘"]
        rows[2] = "│" + lines[0].ljust(18) + "│"
        rows[4] = "│" + lines[1].ljust(18) + "│"
        for r, row in enumerate(rows):
            t[(12 + r) * 20:(13 + r) * 20] = bytes(CODE[ch] for ch in row)
    return bytes(t)


class FakeRam:
    jp = False
    chars = CHARS

    def __init__(self, t):
        self.t = t
        self.pos = ("9:5", 9, 34)

    def tiles(self):
        return self.t

    def screen_text(self):
        return ["".join(self.chars.get(self.t[r * 20 + c], "·") for c in range(20)) for r in range(18)]

    def position(self):
        return self.pos

    def in_battle(self):
        return False

    def stepping(self):
        return False


class FakeGame(MapMixin, TextMixin):
    gen = 2
    blind = False

    def __init__(self, t, box_at=None):
        self.r = FakeRam(t)
        self.box_at, self.steps = box_at, 0

    def tick(self, n=1):
        pass

    def press(self, button, hold=10, after=8):   # a step: the player moves; the box opens after `box_at` steps
        if self.r.t != screen():
            return
        key, x, y = self.r.pos
        self.r.pos = (key, x, y + (1 if button == "down" else -1))
        self.steps += 1
        if self.steps == self.box_at:
            self.r.t = screen(["EFFET DU REPOUSSE", "TERMINE."])


class TestWalkMessage(unittest.TestCase):
    def test_no_box(self):
        g = FakeGame(screen())
        self.assertIsNone(g.field_message12())
        self.assertEqual(g.walk(0, 3), "walked 3 steps")

    def test_box_open_before(self):
        g = FakeGame(screen(["EFFET DU REPOUSSE", "TERMINE."]))
        self.assertEqual(g.field_message12(), "EFFET DU REPOUSSE TERMINE.")
        self.assertEqual(g.walk(0, 6), "interrupted by a dialogue after 0 steps | lu : EFFET DU REPOUSSE TERMINE. "
                                       "(./g text)")

    def test_box_mid_walk(self):
        g = FakeGame(screen(), box_at=2)
        self.assertTrue(g.walk(0, 5).startswith("interrupted by a dialogue after 2 steps | lu : EFFET"))
        self.assertEqual(g.r.pos[2], 36)

    def test_box_last_step(self):
        g = FakeGame(screen(), box_at=3)
        self.assertTrue(g.walk(0, -3).startswith("interrupted by a dialogue after 3 steps | lu : EFFET"))


if __name__ == "__main__":
    unittest.main()

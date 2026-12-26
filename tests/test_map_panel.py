"""The touch screen under Platinum's region map (Fly): the agent's picture is then the top screen alone."""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import server  # noqa: E402


class MapPanel(unittest.TestCase):
    def frame(self, magnifier=True):
        f = np.zeros((384, 256, 3), np.uint8)
        f[192:] = (178, 211, 170)
        f[210:360] = (219, 235, 235)
        f[250:330, 80:176] = (186, 227, 195)
        if magnifier:
            f[270:306, 110:146] = (235, 170, 73)
        return f

    def test_the_magnifier_panel(self):
        self.assertTrue(server.map_panel(self.frame()))

    def test_other_screens(self):
        self.assertFalse(server.map_panel(self.frame(magnifier=False)))
        self.assertFalse(server.map_panel(np.zeros((384, 256, 3), np.uint8)))
        self.assertFalse(server.map_panel(self.frame()[:192]))


if __name__ == "__main__":
    unittest.main()

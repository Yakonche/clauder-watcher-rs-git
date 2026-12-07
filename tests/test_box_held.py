"""`./g box all`: its list leaves the held items out, its last line says who holds one and where."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import boxes  # noqa: E402


def mon(species, level, item=""):
    return {"species": species, "level": level, "gender": 0, "nick": species, "item": item, "shiny": False, "egg": False}


class HeldLine(unittest.TestCase):
    def test_the_held_items_with_their_box_and_place(self):
        b = {"boxes": [{"name": "B1", "mons": [mon("RATTATA", 3), None]},
                       {"name": "B2", "mons": [None, mon("TOGETIC", 32, "PIECE RUNE")]}]}
        self.assertEqual(boxes.held_line(b), "objets tenus dans les boîtes : boîte 2 place 2 TOGETIC N32 ♂ objet PIECE RUNE")

    def test_none_held(self):
        self.assertEqual(boxes.held_line({"boxes": [{"name": "B1", "mons": [mon("RATTATA", 3)]}]}),
                         "objets tenus dans les boîtes : aucun")

    def test_the_list_keeps_the_shiny_mark_without_the_item(self):
        m = {**mon("TOGETIC", 32, "PIECE RUNE"), "shiny": True}
        self.assertEqual(boxes.mon_text(m, item=False), "TOGETIC N32 ♂ chromatique")


if __name__ == "__main__":
    unittest.main()

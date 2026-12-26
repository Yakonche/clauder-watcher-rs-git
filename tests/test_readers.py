"""The readers' common contract (src/reader.py): every reader is a GameReader, declares its generation, and
`supports()` answers what it really implements (the engine's hasattr probes must keep their answers: GameReader
itself defines none of the optional names).

    .venv\\Scripts\\python -m unittest discover tests
"""
import os
import sys
import unittest

os.environ.setdefault("CLAUDE_POKEMON_NO_ICONS", "1")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import games  # noqa: E402
import ram  # noqa: E402
import ram3  # noqa: E402
import ram4  # noqa: E402
import ram5  # noqa: E402
import ram_pmd  # noqa: E402
import reader  # noqa: E402
from reader import GameReader, NotAvailable  # noqa: E402

READERS = {ram.Gen1Reader: 1, ram.Gen2Reader: 2, ram3.Gen3Reader: 3, ram4.Gen4Reader: 4, ram5.Gen5Reader: 5,
           ram_pmd.SkyReader: 4, ram_pmd.RedReader: 3}

# what each reader class implements, of GameReader.CAPABILITIES / ATTRIBUTES (class level: the instance attributes
# set in __init__, such as Gen 1 / 2's jp or Gen 4's family, are not counted)
SUPPORTED = {
    ram.Gen1Reader: {"fast_text", "options", "full_map", "walk_grid", "player_icon", "map_objects", "owned", "pokedex",
                     "boxes", "storage_cursor", "storage_screen", "item_ids", "item_descs", "max_damage", "repel_steps",
                      "hp_bars"},
    ram.Gen2Reader: {"fast_text", "options", "full_map", "walk_grid", "player_icon", "map_objects", "surfing", "owned",
                     "pokedex", "boxes", "storage_cursor", "storage_screen", "item_ids", "item_descs", "pockets",
                     "max_damage", "event_state", "event_unlock", "repel_steps",
                      "hp_bars"},
    ram3.Gen3Reader: {"ready", "fast_text", "options", "full_map", "walk_grid", "player_icon", "surfing", "fr_map",
                      "screen_lines", "menu", "owned", "pokedex", "boxes", "storage_cursor", "storage_screen",
                      "item_ids", "pockets", "max_damage", "event_state", "event_unlock", "repel_steps",
                      "hp_bars"},
    ram4.Gen4Reader: {"fast_text", "options", "full_map", "walk_grid", "player_icon", "map_objects", "map_id",
                      "seamless", "signpost", "look_texts", "owned", "pokedex", "boxes", "storage_screen", "item_ids",
                      "item_descs", "pockets", "tm_label", "max_damage", "event_state", "event_unlock", "battle_turn",
                      "learning_move", "forget_screen", "target_panels", "team_screen", "place", "jp", "POCKET_KEYS",
                      "repel_steps",
                      "hp_bars"},
    ram5.Gen5Reader: {"fast_text", "options", "full_map", "walk_grid", "player_icon", "map_objects", "map_id",
                      "seamless", "cgear_box", "moving", "look_texts", "owned", "pokedex", "boxes", "storage_screen",
                      "item_ids", "item_descs", "pockets", "tm_label", "max_damage", "event_state", "event_unlock",
                      "battle_menu", "switch_ask", "two_buttons", "team_screen", "box_open", "place", "jp", "family",
                      "UI", "TEXT_ROWS", "TEXT_GRACE", "FLASH", "repel_steps",
                      "hp_bars"},
    ram_pmd.SkyReader: {"options", "menu", "menu_lines", "item_slug", "kb_work", "language", "jp"},
    ram_pmd.RedReader: {"options", "menu", "menu_lines", "boxes", "item_descs", "item_slug", "travel_map",
                        "player_held", "place", "place_block", "kb_work", "language", "jp", "GROUND_LEAD"},
}
# placeholders (@not_available): the attribute exists, hasattr is true, but it only answers the default
PLACEHOLDERS = {ram4.Gen4Reader: {"ready", "screen_lines", "menu"}, ram5.Gen5Reader: {"ready", "screen_lines", "menu"},
                ram_pmd.SkyReader: {"ready", "screen_lines"}, ram_pmd.RedReader: {"ready", "screen_lines"}}
OPTIONAL = list(GameReader.CAPABILITIES) + list(GameReader.ATTRIBUTES)


class Contract(unittest.TestCase):
    def test_every_reader_is_a_game_reader(self):
        for cls in (*READERS, ram4.BlindReader, ram.Reader):
            self.assertTrue(issubclass(cls, GameReader), cls)

    def test_gen_declared(self):
        for cls, gen in READERS.items():
            self.assertIn("gen", cls.__dict__, f"{cls.__name__} declares no gen")
            self.assertEqual(cls.gen, gen, cls)
        # the class's generation is the one of the games it reads
        for key, g in games.GAMES.items():
            cls = (ram_pmd.SkyReader if key == "donjon_ciel" else ram_pmd.RedReader if key == "donjon_rouge" else
                   {1: ram.Gen1Reader, 2: ram.Gen2Reader, 3: ram3.Gen3Reader, 4: ram4.Gen4Reader,
                    5: ram5.Gen5Reader}[g["gen"]])
            self.assertEqual(cls.gen, g["gen"], key)

    def test_required_methods(self):
        for cls in READERS:
            for name in GameReader.REQUIRED:
                self.assertIsNot(getattr(cls, name), getattr(GameReader, name), f"{cls.__name__}.{name}")

    def test_base_defines_no_optional_name(self):
        # a default on GameReader would make hasattr(r, name) true for every reader
        for name in OPTIONAL:
            self.assertFalse(hasattr(GameReader, name), name)
            self.assertFalse(GameReader.supports(name), name)

    def test_supports_matches_implementation(self):
        for cls, expected in SUPPORTED.items():
            got = {n for n in OPTIONAL if cls.supports(n)}
            self.assertEqual(got, expected, cls.__name__)
            for n in OPTIONAL:   # supports is hasattr minus the placeholders
                self.assertEqual(cls.supports(n), hasattr(cls, n) and n not in PLACEHOLDERS.get(cls, ()),
                                 f"{cls.__name__}.{n}")
            for n in PLACEHOLDERS.get(cls, ()):
                self.assertTrue(hasattr(cls, n), f"{cls.__name__}.{n}")

    def test_supports_on_an_instance(self):
        r = object.__new__(ram4.Gen4Reader)   # (no emulator: __init__ not run)
        self.assertTrue(r.supports("full_map"))
        self.assertFalse(r.supports("double"))
        r.double = False                      # an attribute set on the instance counts
        self.assertTrue(r.supports("double"))
        self.assertFalse(r.supports("ready"))


class Capability(unittest.TestCase):
    class Bare(GameReader):
        gen = 9

        def fast_text(self):
            return "RAPIDE"

    def test_stand_ins(self):
        r = self.Bare()
        self.assertEqual(r.capability("fast_text")(), "RAPIDE")
        self.assertIsNone(r.capability("full_map")())
        self.assertEqual(r.capability("map_objects")(detail=True), [])
        self.assertEqual(r.capability("jp"), False)
        with self.assertRaises(NotAvailable):
            r.capability("owned")(25)
        with self.assertRaises(AttributeError):   # (NotAvailable is one: code catching the missing attribute still does)
            r.capability("event_unlock")("x")
        self.assertFalse(hasattr(r, "owned"))


class Curves(unittest.TestCase):
    def test_level_100(self):
        want = {"medium_fast": 1_000_000, "erratic": 600_000, "fluctuating": 1_640_000, "medium_slow": 1_059_860,
                "fast": 800_000, "slow": 1_250_000}
        for curve, exp in want.items():
            self.assertEqual(reader.exp_curve(curve, 100), exp, curve)
        self.assertEqual(reader.exp_curve("unknown", 50), 125_000)

    def test_generations_agree(self):
        import ds_boxes
        import ram3_base
        gen12 = {0: "medium_fast", 3: "medium_slow", 4: "fast", 5: "slow"}
        gen3 = {"Medium Fast": "medium_fast", "Erratic": "erratic", "Fluctuating": "fluctuating",
                "Medium Slow": "medium_slow", "Fast": "fast", "Slow": "slow"}
        for n in range(2, 101):
            for rate, curve in gen12.items():
                self.assertEqual(ram.exp_for(n, rate), reader.exp_curve(curve, n))
            for rate, curve in gen3.items():
                self.assertEqual(ram3_base.exp_for(n, rate), reader.exp_curve(curve, n))
            for group, curve in enumerate(("medium_fast", "erratic", "fluctuating", "medium_slow", "fast", "slow")):
                self.assertEqual(ds_boxes.exp_at(n, group), reader.exp_curve(curve, n))
        self.assertEqual(ds_boxes.exp_at(1, 1), 0)   # (Gen 4 / 5: level 1 is 0 on every curve)


if __name__ == "__main__":
    unittest.main()

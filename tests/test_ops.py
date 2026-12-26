"""The ops' registry (src/opreg.py): every op of the server's, play4's and ram_pmd's old if / elif chains is registered,
once, and an op nobody has gets the same answer as before.

    .venv\\Scripts\\python -m unittest discover tests
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
os.environ.setdefault("CLAUDE_POKEMON_NO_ICONS", "1")

import opreg  # noqa: E402
import play4  # noqa: E402
import ram_pmd  # noqa: E402
import server  # noqa: E402

# the ops of the chains the registries replaced (server.Game.handle / dash_op, play4.run, ram_pmd.run)
OLD_GAME = {"touch", "drag", "stroke", "press", "walk", "fight", "run", "catch", "fly", "blend", "voltorbe", "concours",
            "fouille", "box", "dex", "event", "poffin", "goto", "map", "text", "tick", "save", "load", "state",
            "use", "type", "fiche"}   # ("fiche": added since, 2026-12)
OLD_DASH = {"peek", "palette", "sound", "pad", "note", "replay", "stylus", "abort", "speed", "forget", "hd"}
OLD_PLAY4 = {"walk", "goto", "map", "text", "fight", "run", "catch"}
OLD_PMD = {"walk", "goto", "map", "text", "fight", "use", "type"}


class Bare(server.Game):
    """A Game without an emulator: only what the dispatch reads."""
    def __init__(self, gen=1, ops=None, blind=False, touch=False):
        class Emu:
            buttons = ("a", "b")

            def release(self, b):
                pass
        self.emu = Emu()
        if touch:
            self.emu.touch = lambda x, y: None
        self.gen, self.ops, self.blind, self.nds = gen, ops, blind, False
        self.rp, self.pad_lock, self.journal, self.speed, self.pace, self.busy = None, False, None, 0, 1, False
        self.pad_held = set()
        self.calls = []

    def walk(self, dx, dy):   # (overrides: the registry calls the object's own method)
        self.calls.append(("walk", dx, dy))
        return "walked"

    def touch(self, x, y, hold=6, after=20):
        self.calls.append(("touch", x, y, hold))
        return "not a message"


class Registered(unittest.TestCase):
    def test_every_old_op_is_registered(self):
        self.assertEqual(set(opreg.GAME.names()), OLD_GAME)
        self.assertEqual(set(opreg.DASH.names()), OLD_DASH)
        self.assertEqual(set(server.DASH_OPS), OLD_DASH)
        self.assertEqual(set(play4.OPS.names()), OLD_PLAY4)
        self.assertEqual(set(ram_pmd.OPS.names()), OLD_PMD)
        self.assertEqual(set(server.ROUTED), {"walk", "goto", "map", "text", "fight", "run", "catch"})

    def test_no_op_in_two_places(self):
        self.assertFalse(set(opreg.GAME.names()) & set(opreg.DASH.names()))
        for reg in (opreg.GAME, opreg.DASH):
            self.assertNotIn("quit", reg)   # (handled before every guard: handle's own)
        # each registered op has one entry, from one function
        for reg in (opreg.GAME, opreg.DASH, play4.OPS, ram_pmd.OPS):
            self.assertEqual(len(reg.names()), len(set(reg.names())))
            for name in reg.names():
                self.assertEqual(reg.get(name).name, name)

    def test_a_second_registration_is_refused(self):
        reg = opreg.Registry("t")

        @reg.op("x")
        def one(self):
            return 1

        with self.assertRaisesRegex(ValueError, r"op 'x' registered twice"):
            @reg.op("x")
            def two(self):
                return 2
        reg.add("y", "one")
        with self.assertRaisesRegex(ValueError, r"op 'y' registered twice"):
            reg.add("y", "two")
        reg.add("y", "one")   # (the same one again: a module reloaded)

    def test_the_handlers_exist(self):
        for name in opreg.GAME.names():
            entry = opreg.GAME.get(name)
            if isinstance(entry.target, str):
                self.assertTrue(callable(getattr(server.Game, entry.target, None)), name)
        for name in opreg.DASH.names():
            self.assertTrue(callable(getattr(server.Game, opreg.DASH.get(name).target, None)), name)
        for mod in (play4, ram_pmd):
            for name in mod.OPS.names():
                self.assertTrue(callable(getattr(mod, mod.OPS.get(name).target)), (mod.__name__, name))


class Unknown(unittest.TestCase):
    def test_unknown_op_message(self):
        g = Bare()
        for op, shown in (("bogus", "'bogus'"), (None, "None"), (["walk"], "['walk']"), ("quit", "'quit'")):
            with self.assertRaises(ValueError) as e:
                opreg.GAME.call(g, op, {"op": op})
            self.assertEqual(str(e.exception), f"unknown op {shown}")

    def test_handle_raises_it_and_frees_the_game(self):
        g = Bare()
        g.speed = 3
        with self.assertRaises(ValueError) as e:
            g.handle({"op": "bogus"})
        self.assertEqual(str(e.exception), "unknown op 'bogus'")
        self.assertEqual((g.busy, g.pace), (False, 1))

    def test_modules_answer_their_own_unknown_ops(self):
        g = Bare()
        self.assertEqual(play4.run(g, "use", {}),
                         "use: pas disponible sur DS : passe par le sac avec press / touch et lis l'image")
        g.r = object()   # (no language())
        self.assertEqual(ram_pmd.run(g, "run", {}), "run: pas disponible dans ce jeu : utilise press et lis l'image")


class Dispatch(unittest.TestCase):
    def test_arguments_and_late_binding(self):
        g = Bare()
        self.assertEqual(opreg.GAME.call(g, "walk", {"op": "walk", "dx": "3"}), "walked")
        self.assertEqual(g.calls, [("walk", 3, 0)])

    def test_quiet_ops_answer_nothing(self):
        g = Bare(touch=True)
        self.assertEqual(opreg.GAME.call(g, "touch", {"op": "touch", "x": 1, "y": "2"}), "")
        self.assertEqual(g.calls, [("touch", 1, 2, 6)])

    def test_refusals_come_before_the_arguments(self):
        g = Bare()
        self.assertEqual(g.agent_op("touch", {"op": "touch"}), "touch: cette console n'a pas d'écran tactile")
        self.assertEqual(g.agent_op("stroke", {"op": "stroke"}), "stroke: cette console n'a pas d'écran tactile")
        self.assertEqual(g.agent_op("catch", {"op": "catch"}), "catch: GBA only, use press (ITEM/PACK menu) here")
        self.assertEqual(g.agent_op("use", {"op": "use"}),
                         "use: seulement dans Donjon Mystère ; ici, le SAC par le menu du jeu")
        self.assertTrue(g.agent_op("fly", {"op": "fly"}).startswith("fly: seulement en 3e génération"))
        with self.assertRaises(KeyError):   # (a console with a touch screen: the arguments are read)
            Bare(touch=True).agent_op("touch", {"op": "touch"})

    def test_routed_ops_go_to_the_games_module(self):
        class Mod:
            calls = []

            @classmethod
            def run(cls, g, op, cmd):
                cls.calls.append(op)
                return "mod " + op
        g = Bare(ops=Mod)
        for op in server.ROUTED:
            if op not in ("fight", "run"):   # (those ask unowned_guard first, which reads the game)
                self.assertEqual(g.agent_op(op, {"op": op}), "mod " + op)
        self.assertEqual(g.agent_op("use", {"op": "use"}),
                         "use: seulement dans Donjon Mystère ; ici, le SAC par le menu du jeu")   # (ram_pmd only)
        blind = Bare(blind=True)
        self.assertTrue(blind.agent_op("goto", {"op": "goto"}).startswith("goto: pas encore disponible dans ce jeu"))


if __name__ == "__main__":
    unittest.main()

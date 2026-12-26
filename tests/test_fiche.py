"""The team's sheets for the agent (fiche.py): EVs given by a species, the sheet's lines, the boxes, the ENEMY line,
and the strategy section of the agents' instructions (agent.team_note).

    .venv\\Scripts\\python -m unittest discover tests
"""
import os
import re
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import agent  # noqa: E402
import ds_boxes  # noqa: E402
import ds_common  # noqa: E402
import fiche  # noqa: E402
import games  # noqa: E402
import play  # noqa: E402


class Reader3:
    gen, name = 3, "emerald"

    def __init__(self, team=(), boxes=None):
        self.team, self.pc = list(team), boxes

    def party(self):
        return self.team

    def boxes(self):
        return self.pc


class Game:
    def __init__(self, reader):
        self.r = reader


def mon(**more):
    return {"species": "MEDITIKKA", "dex": 307, "nick": "MEDITIKKA", "level": 50, "types": ["FIGHTING", "PSYCHIC"], "max_hp": 100,
            "stats": {"ATK": 1, "DEF": 2, "SPD": 3, "SPC": 4, "SPD_DEF": 5}, "nature": "RIGIDE",
            "nature_effect": "+Atq −AtqS", "ability": "FORCE PURE", "item": "", "pokerus": None,
            "ivs": [31, 30, 29, 28, 27, 26], "evs": [0, 252, 0, 252, 0, 4],
            "moves": [{"name": "SEISME", "type": "GROUND", "power": 100, "acc": 100}], **more}


class Yields(unittest.TestCase):
    def test_gen3_table(self):
        r = Reader3()
        self.assertEqual(fiche.yield_text(fiche.ev_yield(r, 25)), "+2 Vit")                    # Pikachu
        self.assertEqual(fiche.yield_text(fiche.ev_yield(r, 151)), "+3 PV")                    # Mew, not "??????????"
        self.assertEqual(fiche.yield_text(fiche.ev_yield(r, 0)), "")
        self.assertEqual(fiche.yield_text(fiche.ev_yield(r, 999)), "")

    def test_ds_rom_bits(self):
        """2 bits a stat at +10 of the base stats' file: HP, attack, defence, speed, special attack, special defence."""
        f = bytearray(76)
        f[10:12] = (1 << 2 | 2 << 6 | 3 << 10).to_bytes(2, "little")
        for gen in (4, 5):
            r = mock.Mock(gen=gen)
            r.name = "x"
            with mock.patch.object(ds_boxes, "personal_files", return_value=[b"", bytes(f)]):
                self.assertEqual(fiche.ev_yield(r, 1), [0, 1, 0, 2, 0, 3])
                self.assertIsNone(fiche.ev_yield(r, 0))   # (an empty file)
                self.assertIsNone(fiche.ev_yield(r, 2))   # (past the table)

    def test_the_agent_sees_it_and_nothing_hidden(self):
        foe = {"species": "PIKACHU", "types": ["ELECTRIC"], "dex": 25, "level": 5, "hp": 9, "max_hp": 9, "status": "",
               "ivs": [31] * 6, "evs": [0] * 6, "nature": "RIGIDE"}
        st = {"map": "X", "map_id": 1, "x": 0, "y": 0, "facing": "up", "money": 0, "badges": [], "dex_owned": 0, "battle": 1,
              "msg": "", "party": [], "enemies": [foe], "enemy": foe, "screen": None, "grid": None}
        fiche.mark_yields(Reader3(), st)
        games.hide_foes(st)
        self.assertNotIn("ivs", st["enemies"][0])
        self.assertNotIn("nature", st["enemies"][0])
        self.assertIn("ENEMY PIKACHU (ELECTRIC) L5 9/9 · EV : +2 Vit", play.fmt(st))


class Sheets(unittest.TestCase):
    def test_the_whole_team_or_one(self):
        g = Game(Reader3([mon(), mon(nick="ZEN", pokerus="cured", evs=[0] * 6)]))
        out = fiche.command(g, {"op": "fiche", "arg": ""})
        self.assertIn("1. MEDITIKKA N50", out)
        self.assertIn("nature RIGIDE (+Atq −AtqS) · talent FORCE PURE", out)
        self.assertIn("PV 100 IV 31 EV 0 | Atq 1 IV 30 EV 252 | Déf 2 IV 29 EV 0 | Vit 3 IV 28 EV 252 | AtqS 4 IV 27 EV 0", out)
        self.assertIn("EV 508/510, reste 2", out)
        self.assertIn("SEISME GROUND physique 100", out)
        self.assertIn("2. ZEN (MEDITIKKA) N50", out)
        self.assertIn("Pokérus guéri", out)
        self.assertNotIn("1. MEDITIKKA", fiche.command(g, {"arg": "2"}))
        for wrong in ("3", "0", "x"):
            self.assertIn("./g fiche [1 à 2]", fiche.command(g, {"arg": wrong}))
        self.assertIn("aucune équipe", fiche.command(Game(Reader3()), {}))

    def test_moves(self):
        def text(**mv):
            m = mon(moves=[{"name": "X", "type": "NORMAL", "power": 0, "acc": 100, **mv}])
            return fiche.move_text(Reader3(), m, *fiche.moves_of(Reader3(), m)[0])
        self.assertEqual(text(), "X NORMAL statut")
        self.assertEqual(text(type="DARK", power=60), "X DARK spéciale 60")          # Gen 3: the type's category
        self.assertEqual(text(type="GHOST", power=80, acc=90), "X GHOST physique 80 préc. 90")
        self.assertEqual(text(power=1), "X NORMAL physique puissance variable")
        # Hidden Power: six IVs of 31 make it Dark 70
        m = mon(ivs=[31] * 6, moves=[{"name": "PUIS. CACHEE", "type": "NORMAL", "power": 1, "acc": 100}])
        self.assertEqual(fiche.move_text(Reader3(), m, *fiche.moves_of(Reader3(), m)[0]), "PUIS. CACHEE DARK spéciale 70")

    def test_boxes(self):
        egg = {**mon(slot=1), "egg": True}
        pc = {"current": 1, "capacity": 30, "boxes": [{"name": "A", "mons": [None, egg, {**mon(slot=2), "egg": False}]},
                                                      {"name": "B", "mons": [{**mon(slot=0, species="PIKACHU", dex=25, nick="PIKA"), "egg": False}]}]}
        g = Game(Reader3(boxes=pc))
        self.assertIn("boîte 2 « B » : 1 Pokémon\n  place 1 : PIKACHU N50 « PIKA »", fiche.command(g, {"arg": "boite"}))
        self.assertIn("boîte 1 « A » : 1 Pokémon\n  place 3 : MEDITIKKA", fiche.command(g, {"arg": "boîte 1"}))
        self.assertIn("« meditite » dans les boîtes : 1", fiche.command(g, {"arg": "boite meditite"}))   # (English too)
        self.assertIn("pas de boîte 9", fiche.command(g, {"arg": "boite 9"}))
        self.assertIn("pas de boîte 0", fiche.command(g, {"arg": "boite 0"}))
        self.assertIn("pas lisibles", fiche.command(Game(Reader3()), {"arg": "boite"}))

    def test_command_line(self):
        self.assertEqual(play.parse("fiche", []), {"op": "fiche", "arg": ""})
        self.assertEqual(play.parse("fiche", ["boite", "pikachu"]), {"op": "fiche", "arg": "boite pikachu"})

    def test_genes(self):
        block = {"A": {"evs": (1, 2, 3, 4, 5, 6), "ability": 7}, "B": {"ivs": 1 << 30 | 31 << 5 | 9, "nature": 3}}
        self.assertEqual(ds_common.genes_of(28, block, 4)["nature"], 3)    # 28 % 25
        self.assertEqual(ds_common.genes_of(0, block, 5)["nature"], 3)     # its own byte
        self.assertEqual(ds_common.genes_of(0, block, 4)["ivs"], [9, 31, 0, 0, 0, 0])


class Instructions(unittest.TestCase):
    def test_section_by_game(self):
        for name, g in games.GAMES.items():
            text = agent.team_note(name, g)
            if g["gen"] in (3, 4, 5) and g.get("header") not in agent.MYSTERY_DUNGEON:
                self.assertIn("./g fiche", text, name)
                self.assertNotRegex(text, r"[{}]", name)
            else:
                self.assertEqual(text, "", name)

    def test_what_differs(self):
        note = {n: agent.team_note(n, games.GAMES[n]) for n in ("emerald", "ruby", "firered", "platine", "white")}
        self.assertEqual([n for n in note if "Pouvoir" in note[n]], ["platine", "white"])
        self.assertEqual([n for n in note if "**type** : Normal" in note[n]], ["emerald", "ruby", "firered"])
        self.assertEqual([n for n in note if "Synchro" in note[n]], ["emerald", "platine", "white"])
        self.assertEqual([n for n in note if "Tamato" in note[n]], ["emerald", "platine", "white"])
        self.assertEqual([n for n in note if "**Ailes**" in note[n]], ["white"])

    def test_the_editor_knows_every_field(self):
        """A field the F1 editor does not know refuses the save; one the engine does not fill stops every step."""
        root = os.path.join(os.path.dirname(__file__), "..")
        editor = os.path.join(root, "watcher", "src", "ui", "editor.rs")
        if not os.path.exists(editor):
            self.skipTest("no window sources here")
        with open(editor, encoding="utf-8") as f:
            listed = re.search(r"TEMPLATE_FIELDS: \[&str; \d+\] = \[(.*?)\]", f.read(), re.S).group(1)
        with open(os.path.join(root, "data", "agent_template.md"), encoding="utf-8") as f:
            used = set(re.findall(r"(?<!\{)\{(\w+)\}(?!\})", f.read()))
        self.assertLessEqual(used, set(re.findall(r'"(\w+)"', listed)))


if __name__ == "__main__":
    unittest.main()

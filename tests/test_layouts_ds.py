"""The DS games' memory structures (src/ds_layouts.py): sizes and offsets as the readers had them, and a Pokémon
encoded then decoded through the layouts (Gen 4 and 5)."""
import os
import sys
import unittest

import numpy as np

os.environ.setdefault("CLAUDE_POKEMON_NO_ICONS", "1")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import ds_layouts as L  # noqa: E402
from layout import Layout  # noqa: E402


def all_layouts():
    for name, v in vars(L).items():
        if isinstance(v, Layout):
            yield name, v
        elif isinstance(v, dict):
            for k, x in v.items():
                if isinstance(x, Layout):
                    yield f"{name}[{k!r}]", x


class Sizes(unittest.TestCase):
    def test_pokemon(self):
        self.assertEqual(L.BOX_POKEMON.size, 136)
        self.assertEqual([L.BOX_POKEMON.offset(k) for k in ("personality", "flags", "checksum", "data_blocks")],
                         [0, 4, 6, 8])
        for b in L.BLOCKS.values():
            self.assertEqual(b.size, 32)
        self.assertEqual(L.PARTY_POKEMON[4].size, 100)
        self.assertEqual(L.PARTY_POKEMON[5].size, 84)
        self.assertEqual(L.POKEMON_SIZE, {4: 236, 5: 220})
        self.assertEqual(L.PARTY[4].size, 8 + 6 * 236)
        self.assertEqual(L.PARTY[5].size, 8 + 6 * 220)
        for p in L.PARTY.values():
            self.assertEqual((p.offset("capacity"), p.offset("count"), p.offset("pokemon")), (0, 4, 8))
        a, b, c = L.BLOCK_A, L.BLOCK_B, L.BLOCK_C
        self.assertEqual((a.offset("held_item"), a.offset("ot_id"), a.offset("exp"), a.offset("ability"),
                          a.offset("evs")), (2, 4, 8, 0xD, 0x10))
        self.assertEqual((b.offset("pp"), b.offset("pp_ups"), b.offset("ivs"), b.offset("fateful_gender_form"),
                          b.offset("nature")), (8, 0xC, 0x10, 0x18, 0x19))
        self.assertEqual(c.fields["nickname"].size, 22)
        p4 = L.PARTY_POKEMON[4]
        self.assertEqual([p4.offset(k) for k in ("status", "level", "hp", "max_hp", "attack", "sp_defense")],
                         [0, 4, 6, 8, 0xA, 0x12])
        self.assertEqual((L.PERSONAL[4].offset("growth_rate"), L.PERSONAL[5].offset("growth_rate")), (19, 21))
        self.assertEqual((L.PERSONAL[5].offset("height"), L.PERSONAL[5].offset("weight")), (0x24, 0x26))

    def test_readers_constants(self):
        import ds_boxes
        import ds_common
        import ram4
        import ram5
        self.assertEqual((ds_common.MON, ram5.MON, ds_boxes.BOX_MON), (236, 220, 136))
        self.assertEqual((ds_common.COUNT_AT, ds_common.PARTY_AT), (-4, -8))
        self.assertEqual(ds_boxes.GROWTH_AT, {4: 19, 5: 21})
        r = ram4.Gen4Reader
        self.assertEqual(r.LAYOUTS, {"pt": (0x28, 0x38, 0x68, 0x1C, None), "dp": (0x24, 0x34, 0x64, 0x1C, None),
                                     "hgss": (0x2C, 0x3C, 0x6C, 0x20, 0x30)})
        self.assertEqual((r.F_SAVE, r.F_TASK, r.M_MAX, r.M_OBJS, r.M_BACK, r.OBJ), (0x0C, 0x10, 0x04, 0x124, 0x128, 0x128))
        self.assertEqual((r.H_SIZE, r.H_EVENTS), (24, 0x10))
        self.assertEqual((r.BM, r.BM_LEVEL, r.BM_CTX, r.BM_SLOT, r.BM_ORDER), (0xC0, 0x34, 0x2D40, 0xBA4, 0x3EC))
        self.assertEqual(r.DEX_NATIONAL, {"dp": 0x139, "pt": 0x31B})
        self.assertEqual(len(r.POCKETS), 8)
        g5 = ram5.Gen5Reader
        self.assertEqual((g5.BATTLE_MOVES, g5.BATTLE_MOVE, g5.BATTLE_READ, g5.X0), (0x104, 14, 0x148, 0x3C))

    def test_field(self):
        mo = {k: v for k, v in L.MAP_OBJECT.items()}
        self.assertEqual((mo["pt"].size, mo["dp"].size, mo["hgss"].size), (0x128, 0x128, 0x12C))
        for m in mo.values():
            self.assertEqual([m.offset(k) for k in ("local_id", "graphics_id", "script", "facing_dir", "data", "x", "z")],
                             [0x08, 0x10, 0x20, 0x28, 0x38, 0x64, 0x6C])
        self.assertEqual((L.LAND_DATA_MANAGER.offset("loaded_maps"), L.LAND_DATA_MANAGER.offset("map_matrix_width"),
                          L.LAND_DATA_MANAGER.offset("offset_x"), L.LAND_DATA_MANAGER.offset("offset_z")),
                         (0x90, 0xC0, 0x10C, 0x114))
        self.assertEqual((L.LOADED_MAP.fields["terrain_attributes"].size, L.LOADED_MAP.offset("index"),
                          L.LOADED_MAP.offset("valid")), (0x800, 0x860, 0x864))
        for fam, (matrix, kind) in {"pt": (2, 0x16), "dp": (2, 0x16), "hgss": (4, 0x15)}.items():
            h = L.MAP_HEADER[fam]
            self.assertEqual((h.size, h.offset("map_matrix"), h.offset("map_label"), h.offset("map_type")),
                             (24, matrix, 0x12, kind))

    def test_save4(self):
        old = {"pt": {"trainer": 0x68, "party": 0xA0, "bag": 0x630, "vars": 0xDAC, "flags": 0xFEC, "storage": 0xCF2C},
               "dp": {"trainer": 0x64, "party": 0x98, "bag": 0x624, "vars": 0xD9C, "flags": 0xFDC, "storage": 0xC100},
               "hgss": {"trainer": 0x64, "party": 0x98, "bag": 0x644, "vars": 0xDE4, "flags": 0x10C4, "storage": 0xF700}}
        for fam, o in old.items():
            s = L.SAVE4[fam]
            self.assertEqual({"trainer": s.offset("trainer_info"), "party": s.offset("party") + 8, "bag": s.offset("bag"),
                              "vars": s.offset("vars"), "flags": s.offset("event_flags"),
                              "storage": s.offset("pc_storage")}, o, fam)
            self.assertEqual(s.offset("options"), o["trainer"] - 4)
        self.assertEqual((L.SAVE4["pt"].offset("berry_patches"), L.SAVE4["dp"].offset("berry_patches"),
                          L.SAVE4["hgss"].offset("apricorn_trees")), (0x20C4, 0x1E84, 0x2064))
        self.assertEqual((L.BERRY_PATCH.size, L.APRICORN_TREE.size), (14, 4))
        self.assertEqual((L.TRAINER_INFO.offset("id"), L.TRAINER_INFO.offset("money"), L.TRAINER_INFO.offset("badges")),
                         (0x10, 0x14, 0x1A))
        # (first box, a box's length, the names, the current box: the readers' old STORAGE tuples)
        for fam, want in {"dp": (4, 0xFF0, 0x11EE4, 0), "pt": (4, 0xFF0, 0x11EE4, 0),
                          "hgss": (0, 0x1000, 0x12008, 0x12000)}.items():
            p = L.PC_STORAGE[fam]
            self.assertEqual((p.offset("boxes"), L.PC_BOX[fam].size, p.offset("box_names"), p.offset("current_box")),
                             want)
        self.assertEqual((L.POKEDEX4["dp"].offset("national_dex"), L.POKEDEX4["pt"].offset("national_dex")),
                         (0x139, 0x31B))

    def test_battle4(self):
        b = L.BATTLE_MON
        self.assertEqual(b.size, 0xC0)
        self.assertEqual([b.offset(k) for k in ("moves", "ivs", "stat_boosts", "weight", "types", "ability", "pp",
                                                "level", "friendship", "hp", "max_hp", "personality", "status",
                                                "ot_id", "held_item")],
                         [0x0C, 0x14, 0x18, 0x20, 0x24, 0x27, 0x2C, 0x34, 0x35, 0x4C, 0x50, 0x68, 0x6C, 0x74, 0x78])
        c = L.BATTLE_CONTEXT
        self.assertEqual((c.offset("field_conditions"), c.offset("battle_mons")), (0x180, 0x2D40))

    def test_gen5(self):
        old = {"bw": {"misc": 0x8400, "dex": 0x8800, "cgear": (0x3229, 0x3227), "bit0": 0x762D * 8 + 4, "flag0": 492},
               "b2w2": {"misc": 0x8300, "dex": 0x8600, "cgear": (0x322E, 0x322F), "bit0": 0x751C * 8, "flag0": 2400}}
        for fam, o in old.items():
            s = L.SAVE5[fam]
            party = s.offset("party")
            self.assertEqual(party, 0x18E00)

            def rel(k):
                return s.offset(k) - party
            self.assertEqual((rel("options"), rel("trainer_name"), rel("trainer_id"), rel("zone"), rel("bag"),
                              rel("current_box"), rel("boxes")), (0x600, 0x604, 0x614, 0x704, -0xA00, -0x18E00, -0x18A00))
            self.assertEqual((rel("money"), rel("badges"), rel("event_keys"), rel("dex_magic"), rel("dex_caught")),
                             (o["misc"], o["misc"] + 4, o["misc"] + 0xB8, o["dex"], o["dex"] + 8))
            self.assertEqual((rel("cgear_on"), rel("cgear_got")), o["cgear"])
            self.assertEqual(rel("event_flags") * 8 + o["flag0"], o["bit0"])   # (the trainers' first bit)
            self.assertEqual(s.offset("boxes_open"), 0x3DD)
        m, x = L.MAP_OBJECT5, L.MAP_OBJECT5.offset("x")
        self.assertEqual(m.size, 0x100)
        self.assertEqual({k: m.offset(k) - x for k in ("status", "flags", "number", "zone", "sprite", "script",
                                                       "facing", "z", "fx", "fy", "fz")},
                         {"status": -0x3C, "flags": -0x38, "number": -0x34, "zone": -0x32, "sprite": -0x30,
                          "script": -0x28, "facing": -0x24, "z": 4, "fx": 8, "fy": 0xC, "fz": 0x10})
        b = L.BATTLE_POKEMON5
        self.assertEqual(b.size, 0x224)
        self.assertEqual([b.offset(k) for k in ("species", "max_hp", "hp", "held_item", "ability", "level", "battle_id",
                                                "conditions", "attack", "speed", "types", "stat_stages", "moves",
                                                "turns")],
                         [0x0C, 0x0E, 0x10, 0x12, 0x16, 0x18, 0x19, 0x20, 0xEE, 0xF6, 0xF8, 0xFC, 0x104, 0x146])
        self.assertEqual(L.BATTLE_MOVE5.size, 14)
        self.assertEqual((L.BATTLE_PARTY5.size, L.BATTLE_PARTY5.offset("count")), (0x1C, 0x18))
        self.assertEqual([L.BATTLE_SETUP5.offset(k) for k in ("competitor", "rule")], [0, 4])
        self.assertEqual([L.PLIST5.offset(k) for k in ("asked", "cards", "chosen", "page")], [0, 4, 0x1E9A, 0x2180])
        self.assertEqual((L.PLIST_CARD5.size, L.PLIST_ASKED5.offset("mode")), (0x4C, 0x1F))
        self.assertEqual(sum(n for _, _, n in L.POCKETS5), 614)

    def test_storage_screens(self):
        a = L.BOX_APP4
        self.assertEqual([a.offset(k) for k in ("cursor_mon", "cursor_area", "cursor_party_slot", "held_mon", "box_shown",
                                                "mode", "menu_ids", "menu_cursor", "menu_kind", "jump_box", "held_item",
                                                "view_pc_storage", "sub_task", "window", "window_is_menu")],
                         [0x08, 0x0C, 0x10, 0x14, 0x40, 0x48, 0x74, 0x94, 0x97, 0x98, 0x112, 0x120, 0x1AC, 0xA620, 0xA622])
        self.assertEqual([L.STORAGE_ARGS_HGSS.offset(k) for k in ("pc_storage", "party", "box_shown", "box_strip", "step",
                                                                  "main")], [4, 8, 0x1F, 0x25, 0x30, 0x34])
        self.assertEqual([L.BOX_ARGS5.offset(k) for k in ("box_shown", "picked_slot", "picked_box", "holding",
                                                          "list_first", "step")], [0x20, 0x22, 0x23, 0x24, 0x25, 0x34])

    def test_map_object5_fast_path(self):
        data = np.random.default_rng(5).integers(0, 256, 0x300, np.uint8).tobytes()
        self.assertIsNotNone(L.MAP_OBJECT5._struct)   # (Gen 5's slot(): a hundred reads a look)
        for base in (0, 3, 0x100):
            slow = {n: f.decode(data, base) for n, f in L.MAP_OBJECT5.fields.items()}
            self.assertEqual(L.MAP_OBJECT5.read(data, base), slow)

    def test_no_field_overlaps(self):
        for name, lay in all_layouts():
            spans = sorted((f.offset, f.offset + f.size, f.name) for f in lay.fields.values())
            for (a0, a1, an), (b0, b1, bn) in zip(spans, spans[1:]):
                self.assertLessEqual(a1, b0, f"{name}: {an} overlaps {bn}")


def encode(fields_a, fields_b, nick, pid, values, gen):
    """A party Pokémon's bytes from block fields (the readers' crypt, the layouts' places)."""
    from ds_common import crypt, ORDERS
    blocks = {k: bytearray(32) for k in "ABCD"}

    def put(block, lay, name, value):
        f = lay.fields[name]
        kind = {"u8": "<u1", "u16": "<u2", "u32": "<u4"}[f.kind]
        vals = value if isinstance(value, list) else [value]
        blocks[block][f.offset:f.offset + f.size] = np.array(vals, kind).tobytes()
    for k, v in fields_a.items():
        put("A", L.BLOCK_A, k, v)
    for k, v in fields_b.items():
        put("B", L.BLOCK_B, k, v)
    put("C", L.BLOCK_C, "nickname", nick + [0xFFFF] * (11 - len(nick)))
    order = ORDERS[((pid >> 13) & 31) % 24]
    plain = b"".join(bytes(blocks[k]) for k in order)
    words = np.frombuffer(plain, "<u2").tolist()
    check = sum(words) & 0xFFFF
    head = np.array([pid & 0xFFFF, pid >> 16, 0, check], "<u2").tobytes()
    lay = L.PARTY_POKEMON[gen]
    party = bytearray(lay.size)
    for k, v in values.items():
        f = lay.fields[k]
        party[f.offset:f.offset + f.size] = np.array([v], {"u8": "<u1", "u16": "<u2", "u32": "<u4"}[f.kind]).tobytes()
    enc = crypt(words, check)
    stats = crypt(np.frombuffer(bytes(party), "<u2").tolist(), pid)
    return head + np.array(enc, "<u2").tobytes() + np.array(stats, "<u2").tobytes()


class Decode(unittest.TestCase):
    A = {"species": 25, "held_item": 155, "ot_id": 0x1234_5678, "exp": 135, "ability": 9, "evs": [1, 2, 3, 4, 5, 6]}
    B = {"moves": [84, 45, 0, 0], "pp": [30, 40, 0, 0], "pp_ups": [1, 0, 0, 0],
         "ivs": 31 | 30 << 5 | 29 << 10 | 1 << 15 | 2 << 20 | 3 << 25, "fateful_gender_form": 2, "nature": 27}
    V = {"status": 0x88, "level": 5, "hp": 19, "max_hp": 20, "attack": 11, "defense": 9, "speed": 14,
         "sp_attack": 10, "sp_defense": 10}

    def test_gen4(self):
        import ds_boxes
        import ds_common
        pid = 0x8C2B_D3A1
        nick = [0x12B + ord(c) - ord("A") for c in "PIKA"]   # (text4's A-Z)
        raw = encode(self.A, self.B, nick, pid, self.V, 4)
        self.assertEqual(len(raw), 236)
        m = ds_common.decode(raw)
        self.assertEqual(m, {"pid": pid, "species": 25, "item": 155, "exp": 135, "moves": [84, 45, 0, 0],
                             "pp": [30, 40, 0, 0], "nick": "PIKA", "status": 0x88, "level": 5, "hp": 19, "max_hp": 20,
                             "gender": 1, "form": 0,
                             "stats": {"ATK": 11, "DEF": 9, "SPD": 14, "SPC": 10, "SPD_DEF": 10},
                             "pokerus": None, "shiny": False,   # (block D all zero: never had Pokérus)
                             "ivs": [31, 30, 29, 1, 2, 3], "evs": [1, 2, 3, 4, 5, 6], "ability": 9, "nature": pid % 25})
        box = ds_boxes.decode_box(raw[:136])
        self.assertEqual(box["ivs"], [31, 30, 29, 1, 2, 3])
        self.assertEqual((box["evs"], box["ability"], box["pp_ups"], box["nature"], box["egg"]),
                         ([1, 2, 3, 4, 5, 6], 9, [1, 0, 0, 0], pid % 25, False))
        self.assertIsNone(ds_common.decode(raw[:8] + bytes([raw[8] ^ 1]) + raw[9:]))   # (checksum)

    def test_decrypted_in_place(self):
        """While the game changes a Pokémon (a poisoned one's HP each step) it decrypts it in place, `flags` bit 1
        the blocks, bit 0 the battle values: read as they are, not through the cipher again (N.185, a team cut short)."""
        import ds_common
        pid = 0x8C2B_D3A1
        raw = encode(self.A, self.B, [0x12B], pid, self.V, 4)
        want = ds_common.decode(raw)
        words = np.frombuffer(raw, "<u2").tolist()
        check = words[3]
        blocks = ds_common.crypt(words[4:68], check)
        values = ds_common.crypt(words[68:], pid)
        for flags, mid, end in ((2, blocks, words[68:]), (1, words[4:68], values), (3, blocks, values)):
            plain = np.array(words[:2] + [flags, check] + mid + end, "<u2").tobytes()
            self.assertEqual(ds_common.decode(plain), want, flags)

    def test_whole(self):
        """Battle values read halfway through the game's encryption (no checksum on them) are told by their noise."""
        from ds_common import whole
        m = {"level": 26, "hp": 82, "max_hp": 82, "exp": 17576}
        self.assertTrue(whole(m, 17576, 19683))
        self.assertTrue(whole(m, 0, 0))   # (growth groups not known: the level and HP only)
        self.assertFalse(whole({**m, "level": 185}, 0, 0))
        self.assertFalse(whole({**m, "hp": 13494, "max_hp": 64391}, 17576, 19683))
        self.assertFalse(whole({**m, "exp": 30000}, 17576, 19683))
        self.assertTrue(whole({**m, "level": 100, "exp": 2_000_000}, 1_000_000, 0))

    def test_play_time_gen5(self):
        """Gen 5's play time: the heap block tagged "playtime.c" ("DU" 0x14 before the tag), its data at the tag + 0x18."""
        import ram5
        mem = np.zeros(0x1000, np.uint8)
        mem[0x300:0x30B] = np.frombuffer(b"playtime.c\0", np.uint8)   # (a tag without its heap mark: not that one)
        at = 0x800
        mem[at - 0x14:at - 0x12] = np.frombuffer(b"DU", np.uint8)
        mem[at:at + 11] = np.frombuffer(b"playtime.c\0", np.uint8)
        mem[at + 0x18:at + 0x1C] = [1, 0, 24, 39]
        r = ram5.Gen5Reader.__new__(ram5.Gen5Reader)
        self.assertEqual(r.play_time(mem), [1, 24, 39])
        self.assertEqual(r.play_at, at)
        mem[at + 0x1B] = 75   # (not a time: none)
        self.assertIsNone(r.play_time(mem))

    def test_front_fighters_double(self):
        """Gen 5: the team's Pokémon on the field are the first ones of the battle's party, as many as the rule puts per
        side (2 in a double), at places 0, 2 (Gen 4's table); one the team does not hold there is left out."""
        import ram5
        from ds_layouts import BATTLE_POKEMON5 as B
        raw, party_at, pids = bytearray(0x4000), 0x1000, (0x11, 0x22, 0x33)
        raw[party_at - 4] = len(pids)
        for k, pid in enumerate(pids):
            raw[party_at + ram5.MON * k:party_at + ram5.MON * k + 4] = pid.to_bytes(4, "little")
        hs = [0x2000 + B.size * i for i in range(3)]
        for h, bid in zip(hs, (2, 0, 1)):   # (the third sent first, then the first; the second on the bench)
            raw[h + B.fields["battle_id"].offset] = bid
        r = ram5.Gen5Reader.__new__(ram5.Gen5Reader)
        r.party_at, r.front, r.held = party_at, lambda raw: hs, lambda at: True
        r.mine_ids = {k: (pid, 10) for k, pid in enumerate(pids)}
        r.rule = 1
        self.assertEqual(r.front_fighters(bytes(raw)), {0: 2, 2: 0})
        r.rule = 0
        self.assertEqual(r.front_fighters(bytes(raw)), {0: 2})
        r.partner_at = {0x3000}   # (a tag battle: one place of the double for me, the other for the partner)
        r.rule = 1
        self.assertEqual(r.front_fighters(bytes(raw)), {0: 2})
        r.partner_at = set()
        r.rule, r.mine_ids[0] = 1, (0x99, 10)
        self.assertEqual(r.front_fighters(bytes(raw)), {0: 2})

    def test_partner_is_no_foe(self):
        """Gen 5: a structure with a partner's battle number (6..11) that is not of the team is kept apart, not listed
        among the opponents; one with an opponent's number (12..) is."""
        import ram5
        r = ram5.Gen5Reader.__new__(ram5.Gen5Reader)
        r.partner_at, r.foe_by_at, r.foe_at = set(), {}, []
        r.foe_entry = lambda raw, h, ot, pid=None: {"h": h}
        foes, raw = [], bytes(0x100)
        r.fight_record(raw, {"pid": 5, "ot": 1}, (0x40, 1, 20, 20, 7), set(), {}, foes, set(), {})
        self.assertEqual((foes, r.partner_at), ([], {0x40}))
        r.fight_record(raw, {"pid": 6, "ot": 1}, (0x80, 1, 20, 20, 12), set(), {}, foes, set(), {})
        self.assertEqual(foes, [{"h": 0x80}])

    def test_gen5(self):
        import ds_boxes
        import ram5
        pid = 0x0102_0304
        raw = encode(self.A, self.B, [ord(c) for c in "Pika"], pid, self.V, 5)
        self.assertEqual(len(raw), 220)
        m = ram5.decode(raw)
        self.assertEqual((m["nick"], m["ot"], m["level"], m["hp"], m["gender"], m["stats"]["SPD"]),
                         ("Pika", 0x1234_5678, 5, 19, 1, 14))
        self.assertEqual(ds_boxes.decode_box(raw[:136], gen=5)["nature"], 2)


if __name__ == "__main__":
    unittest.main()

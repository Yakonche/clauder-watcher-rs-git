"""The Gen 3 structures declared as data (src/ram3_layouts.py): each Layout's size and its fields' offsets against
pret's structs (pokeemerald / pokefirered / pokeruby: include/pokemon.h, global.h, global.fieldmap.h,
task.h, text.h, window.h, menu.h, list_menu.h, sprite.h), and the BoxPokemon decryption (ram3_base.substructs).

    .venv\\Scripts\\python -m unittest tests.test_layouts_gba
"""
import os
import random
import struct
import sys
import unittest

os.environ.setdefault("CLAUDE_POKEMON_NO_ICONS", "1")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import ram3_layouts as L  # noqa: E402
from layout import Layout  # noqa: E402
from ram3_base import ORDERS, substructs  # noqa: E402

# Layout -> (pret's sizeof, {field: offset}) for the fields the readers lean on
PRET = {
    L.BOX_POKEMON: (80, {"personality": 0x00, "otId": 0x04, "nickname": 0x08, "flags": 0x13, "secure": 0x20}),
    L.POKEMON: (100, {"personality": 0x00, "secure": 0x20, "status": 0x50, "level": 0x54, "hp": 0x56, "maxHP": 0x58,
                      "attack": 0x5A, "spDefense": 0x62}),
    L.SUBSTRUCT_GROWTH: (12, {"species": 0, "heldItem": 2, "experience": 4, "ppBonuses": 8}),
    L.SUBSTRUCT_ATTACKS: (12, {"moves": 0, "pp": 8}),
    L.SUBSTRUCT_EVS: (12, {"evs": 0}),
    L.SUBSTRUCT_MISC: (12, {"ivs": 4}),
    L.BATTLE_POKEMON: (0x58, {"species": 0x00, "moves": 0x0C, "ability": 0x20, "type1": 0x21, "type2": 0x22,
                              "pp": 0x24, "hp": 0x28, "level": 0x2A, "maxHP": 0x2C, "item": 0x2E, "nickname": 0x30,
                              "ppBonuses": 0x3B, "personality": 0x48, "status1": 0x4C, "otId": 0x54}),
    L.OBJECT_EVENT: (0x24, {"graphicsId": 0x05, "movementType": 0x06, "localId": 0x08, "mapNum": 0x09,
                            "mapGroup": 0x0A, "elevation": 0x0B, "currentCoordsX": 0x10, "currentCoordsY": 0x12,
                            "direction": 0x18, "trainerRange_berryTreeId": 0x1D}),
    L.OBJECT_EVENT_TEMPLATE: (24, {"localId": 0x00, "graphicsId": 0x01, "kind": 0x02, "x": 0x04, "y": 0x06,
                                   "movementType": 0x09, "trainerRange_berryTreeId": 0x0E, "script": 0x10,
                                   "flagId": 0x14}),
    L.WARP_EVENT: (8, {"x": 0, "y": 2, "mapNum": 6, "mapGroup": 7}),
    L.MAP_EVENTS: (0x14, {"objectEventCount": 0, "warpCount": 1, "objectEvents": 4, "warps": 8}),
    L.MAP_HEADER: (0x1C, {"mapLayout": 0x00, "events": 0x04, "connections": 0x0C, "regionMapSectionId": 0x14}),
    L.MAP_CONNECTION: (12, {"direction": 0, "offset": 4, "mapGroup": 8, "mapNum": 9}),
    L.MAP_CONNECTIONS: (8, {"count": 0, "connections": 4}),
    L.BACKUP_MAP_LAYOUT: (12, {"width": 0, "height": 4, "map": 8}),
    L.TASK: (0x28, {"func": 0x00, "isActive": 0x04, "data": 0x08}),
    L.TEXT_PRINTER: (0x24, {"currentChar": 0x00, "windowId": 0x04, "currentX": 0x08, "currentY": 0x09,
                            "active": 0x1B, "state": 0x1C}),
    L.WINDOW: (12, {"bg": 0, "tilemapLeft": 1, "tilemapTop": 2, "width": 3, "height": 4, "baseBlock": 6,
                    "tileData": 8}),
    L.MENU: (0x0C, {"top": 1, "cursorPos": 2, "minCursorPos": 3, "maxCursorPos": 4, "windowId": 5,
                    "optionHeight": 8}),
    L.RS_WINDOW: (0x30, {"tilemapLeft": 0x07, "state": 0x16, "textIndex": 0x1E, "text": 0x20, "template": 0x2C}),
    L.LIST_MENU: (0x20, {"items": 0x00, "totalItems": 0x0C, "windowId": 0x10, "scrollOffset": 0x18,
                         "selectedRow": 0x1A}),
    L.LIST_MENU_ITEM: (8, {"name": 0, "id": 4}),
    L.SPRITE: (0x44, {"callback": 0x1C, "x": 0x20, "y": 0x22, "data": 0x2E, "flags": 0x3E}),
    L.MAIL: (36, {"words": 0x00, "playerName": 0x12, "itemId": 0x20}),
    L.ITEM_SLOT: (4, {"itemId": 0, "quantity": 2}),
    L.BAG_POCKET: (8, {"itemSlots": 0, "capacity": 4}),
    L.BERRY_TREE: (8, {"berry": 0, "stage": 1, "minutesUntilNextStage": 2, "berryYield": 4}),
    L.POKEMON_STORAGE: (0x83D0, {"currentBox": 0, "boxes": 4, "boxNames": 0x8344, "boxWallpapers": 0x83C2}),
}


# every layout of the module (the dicts by family's too)
ALL = [v for v in vars(L).values() if isinstance(v, Layout)] + [
    v for d in vars(L).values() if isinstance(d, dict) for v in d.values() if isinstance(v, Layout)]


class Gen3LayoutTests(unittest.TestCase):
    def test_sizes_and_offsets_as_pret(self):
        for lay, (size, offsets) in PRET.items():
            with self.subTest(lay.name):
                self.assertEqual(lay.size, size)
                self.assertEqual({n: lay.offset(n) for n in offsets}, offsets)

    def test_arrays(self):
        self.assertEqual((L.BATTLE_POKEMON.fields["moves"].count, L.BATTLE_POKEMON.fields["nickname"].count), (4, 11))
        self.assertEqual(L.TASK.fields["data"].count, 16)
        self.assertEqual(L.SPRITE.fields["data"].count, 8)
        self.assertEqual(L.MAIL.fields["words"].count, 9)
        self.assertEqual(L.BOX_POKEMON.fields["secure"].count, 48)
        self.assertEqual(L.POKEMON_STORAGE.fields["boxes"].count, 14 * 30 * L.BOX_POKEMON.size)

    def test_pokemon_starts_with_box_pokemon(self):
        for name, f in L.BOX_POKEMON.fields.items():
            self.assertEqual(L.POKEMON.fields[name], f)

    def test_the_save_blocks_heads(self):
        self.assertEqual({n: L.SAVE_BLOCK1_HEAD.offset(n) for n in ("posX", "posY", "mapGroup", "mapNum")},
                         {"posX": 0, "posY": 2, "mapGroup": 4, "mapNum": 5})
        self.assertEqual({n: L.SAVE_BLOCK2_HEAD.offset(n) for n in (
            "playerName", "playerGender", "playTimeHours", "optionsButtonMode", "options", "pokedexMode",
            "nationalMagic", "owned", "seen")},
            {"playerName": 0, "playerGender": 8, "playTimeHours": 0x0E, "optionsButtonMode": 0x13, "options": 0x14,
             "pokedexMode": 0x19, "nationalMagic": 0x1A, "owned": 0x28, "seen": 0x5C})

    def test_per_family(self):
        self.assertEqual([L.TILESET[f].offset("metatileAttributes") for f in ("rs", "emerald", "frlg")],
                         [0x10, 0x10, 0x14])
        self.assertEqual([L.REGION_MAP[f].offset(n) for f in ("emerald", "rs") for n in ("mapSecId", "mapSecName")],
                         [0x00, 0x04, 0x14, 0x00])
        for f in ("emerald", "rs"):
            self.assertEqual([L.REGION_MAP[f].offset(n) for n in ("cursorSprite", "cursorPosX", "zoomed")],
                             [0x1C, 0x54, 0x78])
        self.assertEqual([L.POKEDEX_VIEW[f].offset("menuCursorPos") for f in ("emerald", "rs")], [0x650, 0x652])
        self.assertEqual(L.POKEDEX_VIEW["emerald"].offset("pokemonListCount"), 387 * L.POKEDEX_LIST_ITEM.size)
        self.assertEqual([L.BAG_POSITION[f].offset("pocket") for f in ("emerald", "frlg")], [5, 6])

    def test_fast_read_is_field_by_field(self):
        rnd = random.Random(3)
        for lay in ALL:
            with self.subTest(lay.name):
                self.assertIsNotNone(lay._struct)   # (one struct.unpack_from for each)
                for base in (0, 5):
                    data = bytes(rnd.randrange(256) for _ in range(base + lay.size))
                    slow = {n: f.decode(data, base) for n, f in lay.fields.items()}
                    self.assertEqual(lay.read(data, base), slow)
                    self.assertEqual(list(lay.read(data, base)), list(lay.fields))
                    for name in lay.fields:
                        self.assertEqual(lay.get(data, name, base), lay.fields[name].decode(data, base))
                data = bytes(rnd.randrange(256) for _ in range(2 + 3 * lay.size))
                self.assertEqual(lay.read_array(data, 3, 2), [lay.read(data, 2 + lay.size * i) for i in range(3)])

    def test_fields_do_not_overlap(self):
        for lay in ALL:
            with self.subTest(lay.name):
                spans = sorted((f.offset, f.offset + f.size, n) for n, f in lay.fields.items())
                for (_, end, a), (start, _, b) in zip(spans, spans[1:]):
                    self.assertLessEqual(end, start, f"{a} / {b}")

    def test_substructs_decrypts_and_orders(self):
        growth = struct.pack("<HHIBBH", 280, 13, 12345, 0b01000110, 70, 0)
        attacks = struct.pack("<4H4B", 33, 45, 0, 0, 35, 40, 0, 0)
        evs = bytes([1, 2, 3, 4, 5, 6, 0, 0, 0, 0, 0, 0])
        misc = struct.pack("<BBHII", 0, 0, 0, 1 << 31 | 31, 0)
        plain = {"G": growth, "A": attacks, "E": evs, "M": misc}
        for personality in (0x12345678, 0x00000017, 0xFFFFFFFF):
            ot = 0x0BADF00D
            order = ORDERS[personality % 24]
            raw = b"".join(plain[k] for k in order)
            key = personality ^ ot
            secure = struct.pack("<12I", *(w ^ key for w in struct.unpack("<12I", raw)))
            sub = substructs(secure, personality, ot)
            self.assertEqual((sub["G"]["species"], sub["G"]["heldItem"], sub["G"]["experience"],
                              sub["G"]["ppBonuses"]), (280, 13, 12345, 0b01000110))
            self.assertEqual((sub["A"]["moves"], sub["A"]["pp"]), ([33, 45, 0, 0], [35, 40, 0, 0]))
            self.assertEqual(sub["E"]["evs"], [1, 2, 3, 4, 5, 6])
            self.assertEqual((sub["M"]["ivs"] >> 31, sub["M"]["ivs"] & 31), (1, 31))


if __name__ == "__main__":
    unittest.main()

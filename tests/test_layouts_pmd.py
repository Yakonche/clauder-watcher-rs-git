"""Mystery Dungeon's declared structures (src/pmd_layouts.py) against their sources: pmdsky-debug (headers/types:
ASSERT_SIZE and the offsets in its comments, European / North American build) and pret/pmd-red (include/structs:
the /* 0x.. */ offsets, "size:" comments); and the readers' constants, now aliases of these offsets, keep the
values they had as numbers."""
import os
import struct
import sys
import unittest

os.environ.setdefault("CLAUDE_POKEMON_NO_ICONS", "1")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pmd_common  # noqa: E402
import pmd_layouts as L  # noqa: E402
import ram_pmd  # noqa: E402
from layout import Layout  # noqa: E402


def offsets(lay, **want):
    return {name: lay.offset(name) for name in want}, want


class Sizes(unittest.TestCase):
    def test_pmdsky_debug(self):
        sizes = {L.SKY_ENTITY: 184, L.SKY_MONSTER: 576, L.SKY_ITEM: 6, L.SKY_MOVE: 8, L.SKY_TILE: 20,
                 L.ENTITY_TABLE_HDR: 676, L.SKY_DUNGEON: 183060, L.SKY_MOVE_DATA: 26, L.SKY_GROUND_MONSTER: 68,
                 L.SKY_GAME_STATE: 5044, L.SKY_BULK_ITEM: 4, L.SCRIPT_VAR: 16}
        for lay, size in sizes.items():
            self.assertEqual(lay.size, size, lay.name)
        # struct entity_table: the header, then 149 entities
        self.assertEqual(L.SKY_DUNGEON.fields["entity_table"].size, 676 + 149 * 184)
        self.assertEqual(L.SKY_MONSTER.fields["statuses"].size, 118)   # ASSERT_SIZE(struct statuses, 118)

    def test_pmd_red(self):
        sizes = {L.RED_ENTITY: 0x74, L.RED_MONSTER: 0x208, L.RED_ITEM: 4, L.RED_MOVE: 8, L.RED_TILE: 0x18,
                 L.RED_DUNGEON: 0x1CEDC, L.RED_MOVE_DATA: 0x24, L.RED_ITEM_DATA: 0x20, L.RED_BULK_ITEM: 4,
                 L.RED_TEAM_INVENTORY: 0x268, L.RED_RECRUIT: 0x58, L.RED_TEAM_MEMBER: 0x64, L.RED_MISSION: 0x14,
                 L.RED_EXIT_SUMMARY: 0x30, L.RED_LOG_LINE: 0x40, L.RED_MENU_INPUT: 0x44, L.RED_WINDOW: 0x18,
                 L.RED_GROUND_LIVE: 0x1F0, L.RED_GROUND_OBJECT: 0x1C4, L.RED_GROUND_EVENT: 0x20}
        for lay, size in sizes.items():
            self.assertEqual(lay.size, size, lay.name)
        # Tile tiles[32][56] and Tile *tilePointers[32][56]
        self.assertEqual(L.RED_DUNGEON.fields["tiles"].size, 32 * 56 * L.RED_TILE.size)
        self.assertEqual(L.RED_DUNGEON.offset("tile_pointers") + 4 * 32 * 56, 0x104C0)   # (then u8 unk104C0)

    def test_every_layout_is_declared_well(self):
        # (Layout checks each field lies in the structure; here: each is a Layout with fields)
        lays = [v for v in vars(L).values() if isinstance(v, Layout)]
        self.assertGreater(len(lays), 30)
        for lay in lays:
            self.assertTrue(lay.fields, lay.name)


class Offsets(unittest.TestCase):
    def check(self, lay, **want):
        self.assertEqual({k: lay.offset(k) for k in want}, want, lay.name)

    def test_sky(self):
        self.check(L.SKY_DUNGEON, no_action_in_progress=0x11, id=0x748, floor=0x749, tile_ptrs=0xD2E4,
                   entity_table=0x12B28)
        self.check(L.ENTITY_TABLE_HDR, monster_slot_ptrs=0, active_monster_ptrs=0x50, item_ptrs=0xA0, trap_ptrs=0x1A0,
                   hidden_stairs_ptr=0x2A0)
        self.check(L.SKY_ENTITY, type=0, x=4, y=6, is_visible=0x20, info=0xB4)
        self.check(L.SKY_MONSTER, id=2, is_not_team_member=6, is_team_leader=7, level=0xA, team_index=0xC, hp=0x10,
                   max_hp_stat=0x12, max_hp_boost=0x16, held_item=0x62, statuses=0xA9, moves=0x124, belly=0x146,
                   max_belly=0x14A)
        # struct statuses (at +0xA9): sleep +0x14, burn +0x16, freeze +0x1B, cringe +0x27, blinker +0x48
        self.check(L.SKY_MONSTER, sleep=0xBD, burn=0xBF, freeze=0xC4, cringe=0xD0, blinker=0xF1)
        self.check(L.SKY_ITEM, flags=0, held_by=1, quantity=2, id=4)
        self.check(L.SKY_MOVE, flags=0, id=4, pp=6, ginseng=7)
        self.check(L.SKY_TILE, terrain_flags=0, room=7, monster=0xC, object=0x10)
        self.check(L.SKY_MOVE_DATA, target_range=4, pp=8, id=0x16, message_id=0x18)
        self.check(L.SKY_GROUND_MONSTER, id=4, moves=0x22, name=0x3A)
        self.check(L.SKY_GAME_STATE, bag_items=0, storage_items=0x38A, kec_shop_1_items=0x1330,
                   kec_shop_2_items=0x1374, carry_gold=0x1394, bank_gold=0x13A0, egg_species=0x13A4,
                   egg_hatch_timer=0x13A8)
        self.check(L.SCRIPT_VAR, type=0, mem_offset=4, bitshift=6, name=0xC)

    def test_red(self):
        # Dungeon: noActionInProgress, unk644 (dungeonLocation, dungeonSeed, canRecruit, hasInventory, missionKind),
        # fixedRoomNumber, tiles, weather, tilePointers, the entities' pointers, exitSummary (then unk1CEC8)
        self.check(L.RED_DUNGEON, no_action_in_progress=0xF, id=0x644, floor=0x645, can_recruit=0x644 + 0x14,
                   has_inventory=0x644 + 0x17, mission_kind=0x644 + 0x34, fixed_room_number=0x3A14, tiles=0x3A18,
                   weather=0xE264, tile_pointers=0xE8C0, team_pokemon=0x1357C, active_pokemon=0x135CC,
                   items=0x1361C, traps=0x1371C, exit_summary=0x1CEC8 - 0x30)
        self.check(L.RED_ENTITY, type=0, x=4, y=6, is_visible=0x20, info=0x28 + 0x48)   # axObj (0x28) .info (0x48)
        self.check(L.RED_MONSTER, id=2, is_not_team_member=6, is_team_leader=7, level=9, team_index=0xA, hp=0xE,
                   max_hp_stat=0x10, action_use_index=0x44 + 4, held_item=0x60, sleep=0xA8, burn=0xAC, cringe=0xBC,
                   moves=0x118, struggle_move_flags=0x118 + 0x20, belly=0x13C, max_belly=0x140)
        self.check(L.RED_ITEM, flags=0, quantity=1, id=2)
        self.check(L.RED_MOVE, flags=0, flags2=1, id=2, pp=4, ginseng=5)
        self.check(L.RED_TILE, terrain_flags=0, room=9, monster=0x10, object=0x14)
        self.check(L.RED_ITEM_DATA, buy_price=4, sell_price=8, category=0xC, move_id=0x18, action_type=0x1E)
        self.check(L.RED_TEAM_INVENTORY, team_items=0, team_storage=0x50, kecleon_shop_items=0x230,
                   kecleon_ware_items=0x250, team_money=0x260, team_savings=0x264)
        self.check(L.RED_EXIT_SUMMARY, buffer1=0, buffer2=0xA, exit_reason=0x14, dungeon=0x18, held_flags=0x1C,
                   exp=0x20, max_hp_stat=0x24, atk=0x26, sp_def=0x29, level=0x2A, att_boost=0x2B, sp_def_boost=0x2E)
        self.check(L.RED_LOG_LINE, used=0, first_line=1, str=3)
        self.check(L.RED_MENU_INPUT, menu_index=0x18, curr_page_entries=0x1A, entries_per_page=0x1C, curr_page=0x1E,
                   pages_count=0x20, total_entries_count=0x22)
        self.check(L.RED_WINDOW, x=8, y=0xA, width=0xC, height=0xE)


class Aliases(unittest.TestCase):
    """The constants the code and ram_pmd use keep their values."""

    def test_pmd_common(self):
        got = (pmd_common.D_ID, pmd_common.D_FLOOR, pmd_common.D_TILES, pmd_common.D_TABLE, pmd_common.T_MONSTERS,
               pmd_common.T_ITEMS, pmd_common.T_TRAPS, pmd_common.DUNGEON_PTR)
        self.assertEqual(got, (0x748, 0x749, 0xD2E4, 0x12B28, 0x50, 0xA0, 0x1A0, 0x02354138))
        for name in ("D_ID", "D_FLOOR", "D_TILES", "D_TABLE", "T_MONSTERS", "T_ITEMS", "T_TRAPS", "DUNGEON_PTR"):
            self.assertEqual(getattr(ram_pmd, name), getattr(pmd_common, name), name)

    def test_sky_reader(self):
        S = ram_pmd.SkyReader
        want = {"D_ID": 0x748, "D_FLOOR": 0x749, "D_TILES": 0xD2E4, "D_MONSTERS": 0x12B78, "D_ITEMS": 0x12BC8,
                "D_TRAPS": 0x12CC8, "E_DATA": 0xB4, "D_IDLE": 0x11, "BAG": 0x022A4164, "BAG_ITEM": 6,
                "MONEY": 0x022A54F8, "STORAGE": 0x022A44EE, "SHOP": 0x022A5494, "WARES": 0x022A54D8,
                "SAVINGS": 0x022A5504, "EGG": 0x022A5508, "WIN_SIZE": 0xE0, "MENU_ITEMS": 0x198, "MENU_ROW": 0xC0,
                "ROWS_FN": 0x198, "TITLE_AT": 0x20, "DRAW_FN": 0x1A4, "KB_NAME": 0xFC}
        self.assertEqual({k: getattr(S, k) for k in want}, want)
        self.assertEqual(S.MAX_HP, ("max_hp_stat", "max_hp_boost"))

    def test_red_reader(self):
        R = ram_pmd.RedReader
        want = {"D_ID": 0x644, "D_FLOOR": 0x645, "D_TILES": 0xE8C0, "D_TILE_DATA": 0x3A18, "TILE": 0x18,
                "D_MONSTERS": 0x135CC, "D_ITEMS": 0x1361C, "D_TRAPS": 0x1371C, "E_DATA": 0x70, "D_IDLE": 0xF,
                "BAG": 0x0203AA20, "BAG_ITEM": 4, "MONEY": 0x0203AC80, "STORAGE": 0x0203AA70, "SAVINGS": 0x0203AC84,
                "GOODS": (0x0203AC50, 8), "WARES": (0x0203AC70, 4), "D_TEAM": 0x1357C, "TEAM_COPY": 0x58 * 413,
                "D_WEATHER": 0xE264, "D_TOOLBOX": 0x65B, "D_LOG": 0x1C070, "D_LOG_NEXT": 0x16, "LO_RECORD": 0x1CE98}
        self.assertEqual({k: getattr(R, k) for k in want}, want)
        # every status family names a field of the monster's data
        for cls in (ram_pmd.SkyReader, R):
            for field, _ in cls.M_STATUS:
                self.assertIn(field, cls.MONSTER.fields)
            for field in cls.MAX_HP:
                self.assertIn(field, cls.MONSTER.fields)


class Decoding(unittest.TestCase):
    def test_sky_monster(self):
        raw = bytearray(L.SKY_MONSTER.size)
        struct.pack_into("<H", raw, 2, 25 + 600)
        struct.pack_into("<hhh", raw, 0x10, -3, 40, 0)
        struct.pack_into("<h", raw, 0x16, 5)
        raw[0xBD] = 1
        struct.pack_into("<BBHHBB", raw, 0x124 + 8, 1, 0, 0, 33, 12, 0)
        mon = L.SKY_MONSTER.read(bytes(raw))
        self.assertEqual((mon["id"], mon["hp"], mon["max_hp_stat"] + mon["max_hp_boost"], mon["sleep"]),
                         (625, -3, 45, 1))
        mv = L.SKY_MOVE.read(mon["moves"], 8)
        self.assertEqual((mv["flags"], mv["id"], mv["pp"]), (1, 33, 12))

    def test_red_item_and_entity(self):
        raw = bytearray(L.RED_ENTITY.size)
        struct.pack_into("<Ihh", raw, 0, 3, 12, -1)
        struct.pack_into("<I", raw, 0x70, 0x02012345)
        self.assertEqual(L.RED_ENTITY.read(bytes(raw)),
                         {"type": 3, "x": 12, "y": -1, "is_visible": 0, "info": 0x02012345})
        self.assertEqual(L.RED_ITEM.read(b"\x09\x04\x55\x00"), {"flags": 9, "quantity": 4, "id": 0x55})


if __name__ == "__main__":
    unittest.main()

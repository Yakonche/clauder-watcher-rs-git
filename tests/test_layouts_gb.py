"""The Game Boy / Game Boy Color memory structures (ram_gen1.py, ram_gen2.py layouts) against pret's disassemblies:
the sizes pokered / pokecrystal give them, and each RAM field's offset against the labels of the symbol files
(data/*.sym: wPartyMon1HP - wPartyMon1...).

    .venv\\Scripts\\python -m unittest tests.test_layouts_gb
"""
import os
import sys
import unittest

os.environ.setdefault("CLAUDE_POKEMON_NO_ICONS", "1")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import games  # noqa: E402
import ram  # noqa: E402
import ram_gen1 as g1  # noqa: E402
import ram_gen2 as g2  # noqa: E402
from layout import Layout  # noqa: E402

# pret's sizes (PARTYMON_STRUCT_LENGTH, BOXMON_STRUCT_LENGTH, BATTLEMON_STRUCT_LENGTH, SPRITESTATEDATA*_LENGTH,
# MAPOBJECT_LENGTH, OBJECT_LENGTH, MOVE_LENGTH, BASE_DATA_SIZE...)
SIZES = {
    g1: {"PARTY_MON": 0x2C, "BOX_MON": 0x21, "BATTLE_MON": 0x1D, "SPRITE_DATA1": 0x10, "SPRITE_DATA2": 0x10,
         "WARP_ENTRY": 4, "MOVE": 6, "BASE_STATS": 28, "SPRITE_SHEET": 4, "MAP_HEADER": 10, "MAP_CONNECTION": 11,
         "TRAINER_HEADER": 12},
    g2: {"PARTY_MON": 0x30, "BOX_MON": 0x20, "BATTLE_MON": 0x20, "MAP_OBJECT": 0x10, "OBJECT_STRUCT": 0x28,
         "MAP_CONNECTION": 12, "MOVE": 7, "BASE_DATA": 0x20, "OVERWORLD_SPRITE": 6, "WARP_EVENT": 5,
         "TRAINER_HEADER": 12, "PALETTE": 8},
}

BOX1 = {"species": "Species", "hp": "HP", "box_level": "BoxLevel", "status": "Status", "type1": "Type1",
        "type2": "Type2", "catch_rate": "CatchRate", "moves": "Moves", "ot_id": "OTID", "exp": "Exp",
        "stat_exp": "HPExp", "dvs": "DVs", "pp": "PP"}
BOX2 = {"species": "Species", "item": "Item", "moves": "Moves", "ot_id": "ID", "exp": "Exp", "stat_exp": "StatExp",
        "dvs": "DVs", "pp": "PP", "happiness": "Happiness", "pokerus_status": "PokerusStatus",
        "caught_level": "CaughtLevel", "caught_location": "CaughtLocation", "level": "Level"}
OBJECT = {"sprite": "Sprite", "map_object_index": "MapObjectIndex", "sprite_tile": "SpriteTile",
          "movement_type": "MovementType", "flags1": "Flags", "palette": "Palette", "walking": "Walking",
          "direction": "Direction", "step_type": "StepType", "step_duration": "StepDuration", "action": "Action",
          "step_frame": "StepFrame", "facing": "Facing", "tile_collision": "TileCollision", "last_tile": "LastTile",
          "map_x": "MapX", "map_y": "MapY", "last_map_x": "LastMapX", "last_map_y": "LastMapY", "init_x": "InitX",
          "init_y": "InitY", "radius": "Radius", "sprite_x": "SpriteX", "sprite_y": "SpriteY",
          "sprite_x_offset": "SpriteXOffset", "sprite_y_offset": "SpriteYOffset",
          "movement_byte_index": "MovementIndex", "range": "Range"}

# (game, layout, the struct's label, its fields' label prefix, {field: label suffix}, the next struct's label or None)
LABELS = [
    ("red", g1.PARTY_MON, "wPartyMon1", "wPartyMon1",
     {**BOX1, "level": "Level", "max_hp": "MaxHP", "attack": "Attack", "defense": "Defense", "speed": "Speed",
      "special": "Special"}, "wPartyMon2"),
    ("red", g1.PARTY_MON, "wEnemyMon1", "wEnemyMon1", {}, "wEnemyMon2"),
    ("red", g1.BOX_MON, "wBoxMon1", "wBoxMon1", BOX1, "wBoxMon2"),
    ("red", g1.BATTLE_MON, "wEnemyMon", "wEnemyMon",
     {"species": "Species", "hp": "HP", "party_pos": "PartyPos", "status": "Status", "type1": "Type1",
      "type2": "Type2", "catch_rate": "CatchRate", "moves": "Moves", "dvs": "DVs", "level": "Level",
      "max_hp": "MaxHP", "attack": "Attack", "defense": "Defense", "speed": "Speed", "special": "Special",
      "pp": "PP"}, None),
    ("red", g1.SPRITE_DATA1, "wSprite01StateData1", "wSprite01StateData1",
     {"picture_id": "PictureID", "movement_status": "MovementStatus", "image_index": "ImageIndex",
      "y_step_vector": "YStepVector", "y_pixels": "YPixels", "x_step_vector": "XStepVector", "x_pixels": "XPixels",
      "intra_anim_frame_counter": "IntraAnimFrameCounter", "anim_frame_counter": "AnimFrameCounter",
      "facing_direction": "FacingDirection", "y_adjusted": "YAdjusted", "x_adjusted": "XAdjusted",
      "collision_data": "CollisionData"}, "wSprite02StateData1"),
    ("red", g1.SPRITE_DATA2, "wSprite01StateData2", "wSprite01StateData2",
     {"walk_animation_counter": "WalkAnimationCounter", "y_displacement": "YDisplacement",
      "x_displacement": "XDisplacement", "map_y": "MapY", "map_x": "MapX", "movement_byte1": "MovementByte1",
      "grass_priority": "GrassPriority", "movement_delay": "MovementDelay",
      "orig_facing_direction": "OrigFacingDirection", "picture_id": "PictureID",
      "image_base_offset": "ImageBaseOffset"}, "wSprite02StateData2"),
    ("red", g1.MAP_CONNECTION, "wNorthConnectedMap", "wNorthConnectedMap",
     {"map_width": "Width", "y_alignment": "YAlignment", "x_alignment": "XAlignment",
      "view_pointer": "ViewPointer"}, None),
    ("crystal", g2.PARTY_MON, "wPartyMon1", "wPartyMon1",
     {**BOX2, "status": "Status", "hp": "HP", "max_hp": "MaxHP", "attack": "Attack", "defense": "Defense",
      "speed": "Speed", "sp_atk": "SpclAtk", "sp_def": "SpclDef"}, "wPartyMon2"),
    ("crystal", g2.PARTY_MON, "wOTPartyMon1", "wOTPartyMon1", {}, "wOTPartyMon2"),
    ("crystal", g2.BOX_MON, "sBoxMon1", "sBoxMon1", BOX2, "sBoxMon2"),
    ("crystal", g2.BATTLE_MON, "wEnemyMon", "wEnemyMon",
     {"species": "Species", "item": "Item", "moves": "Moves", "dvs": "DVs", "pp": "PP", "happiness": "Happiness",
      "level": "Level", "status": "Status", "hp": "HP", "max_hp": "MaxHP", "attack": "Attack",
      "defense": "Defense", "speed": "Speed", "sp_atk": "SpclAtk", "sp_def": "SpclDef", "type1": "Type1",
      "type2": "Type2"}, "wEnemyMonStructEnd"),
    ("crystal", g2.BATTLE_MON, "wBattleMon", "wBattleMon", {}, "wBattleMonStructEnd"),
    ("crystal", g2.MAP_OBJECT, "wMap1Object", "wMap1Object",
     {"object_struct_id": "StructID", "sprite": "Sprite", "y_coord": "YCoord", "x_coord": "XCoord",
      "movement": "Movement", "radius": "Radius", "hour_1": "Hour1", "hour_2": "Hour2", "type": "Type",
      "sight_range": "SightRange", "script": "Script", "event_flag": "EventFlag"}, "wMap2Object"),
    ("crystal", g2.OBJECT_STRUCT, "wPlayerStruct", "wPlayer", OBJECT, "wObject1Struct"),
    ("crystal", g2.OBJECT_STRUCT, "wObject1Struct", "wObject1", OBJECT, "wObject2Struct"),
    ("crystal", g2.MAP_CONNECTION, "wNorthMapConnection", "wNorth",
     {"map_group": "ConnectedMapGroup", "map_number": "ConnectedMapNumber", "strip_pointer": "ConnectionStripPointer",
      "strip_location": "ConnectionStripLocation", "strip_length": "ConnectionStripLength",
      "map_width": "ConnectedMapWidth", "y_offset": "ConnectionStripYOffset", "x_offset": "ConnectionStripXOffset",
      "window": "ConnectionWindow"}, "wSouthMapConnection"),
    ("gold", g2.PARTY_MON, "wPartyMon1", "wPartyMon1", {}, "wPartyMon2"),
    ("gold", g2.MAP_OBJECT, "wMap1Object", "wMap1Object", {}, "wMap2Object"),
    ("gold", g2.OBJECT_STRUCT, "wObject1Struct", "wObject1", {}, "wObject2Struct"),
]


def layouts(mod):
    return {k: v for k, v in vars(mod).items() if isinstance(v, Layout)}


class Sizes(unittest.TestCase):
    def test_pret_sizes(self):
        for mod, want in SIZES.items():
            got = {k: v.size for k, v in layouts(mod).items()}
            self.assertEqual(got, want, mod.__name__)

    def test_fields_inside_and_apart(self):
        for mod in SIZES:
            for name, lay in layouts(mod).items():
                spans = sorted((f.offset, f.offset + f.size, f.name) for f in lay.fields.values())
                for (_, end, a), (start, _, b) in zip(spans, spans[1:]):
                    self.assertLessEqual(end, start, f"{mod.__name__}.{name}: {a} overlaps {b}")
                self.assertLessEqual(spans[-1][1], lay.size, name)

    def test_party_struct_extends_box_struct(self):
        for mod in SIZES:
            for f in mod.BOX_MON.fields.values():
                self.assertEqual(mod.PARTY_MON.fields[f.name], f, f"{mod.__name__}.{f.name}")
            self.assertGreaterEqual(min(f.offset for n, f in mod.PARTY_MON.fields.items()
                                        if n not in mod.BOX_MON.fields), mod.BOX_MON.size)

    def test_readers_use_them(self):
        self.assertIs(ram.Gen1Reader.party_struct, g1.PARTY_MON)
        self.assertIs(ram.Gen2Reader.party_struct, g2.PARTY_MON)
        self.assertEqual((ram.Gen1Reader.party_size, ram.Gen1Reader.moves_off), (44, 8))
        self.assertEqual((ram.Gen2Reader.party_size, ram.Gen2Reader.moves_off), (48, 2))


class Labels(unittest.TestCase):
    def test_offsets_match_the_symbols(self):
        for game, lay, label, prefix, fields, after in LABELS:
            syms = games.symbols(game)
            base = syms[label]
            for field, suffix in fields.items():
                at = syms[prefix + suffix]
                self.assertEqual(at[0], base[0], f"{game} {prefix + suffix}: bank")
                self.assertEqual(at[1] - base[1], lay.offset(field), f"{game} {lay.name}.{field} ({prefix + suffix})")
            if after:
                self.assertEqual(syms[after][1] - base[1], lay.size, f"{game} {label} -> {after}")


class Decode(unittest.TestCase):
    def test_gen2_party_mon(self):
        raw = bytearray(0x30)
        raw[0:8] = bytes([156, 0x12, 33, 52, 0, 0, 0xAB, 0xCD])
        raw[0x08:0x0B] = (12345).to_bytes(3, "big")
        raw[0x15:0x17] = bytes([0xFA, 0xAA])
        raw[0x17:0x19] = bytes([0x23, 0xC5])
        raw[0x1F], raw[0x20] = 42, 0x08
        raw[0x22:0x26] = bytes([0, 99, 0, 120])
        mon = g2.PARTY_MON.read(raw)
        self.assertEqual((mon["species"], mon["item"], mon["moves"], mon["ot_id"], mon["exp"]),
                         (156, 0x12, [33, 52, 0, 0], 0xABCD, 12345))
        self.assertEqual((mon["dvs"], mon["pp"][:2], mon["level"], mon["status"], mon["hp"], mon["max_hp"]),
                         (0xFAAA, [0x23, 0xC5], 42, 0x08, 99, 120))

    def test_gen1_box_mon_at_an_offset(self):
        raw = bytes(5) + bytes([25, 0, 35, 7, 0x40, 0x17, 0x17, 190, 84, 0, 0, 0, 0x30, 0x39, 0, 0x10, 0])
        mon = g1.BOX_MON.read(raw + bytes(0x21), 5)
        self.assertEqual((mon["species"], mon["hp"], mon["box_level"], mon["status"], mon["moves"][0],
                          mon["ot_id"], mon["exp"]), (25, 35, 7, 0x40, 84, 0x3039, 0x1000))


if __name__ == "__main__":
    unittest.main()

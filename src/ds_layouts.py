"""The memory structures of the DS main-series games, declared as data (layout.Layout): Gen 4 (Diamond / Pearl /
Platinum, HeartGold / SoulSilver) and Gen 5 (Black / White, Black 2 / White 2).

Gen 4 structures carry the names of pret's decompilations (pokeplatinum; pokeheartgold where HG/SS differ) and of
PKHeX's save layouts for the save blocks; Gen 5 has no decompilation: its structures are named by what they hold
(the save as PKHeX's SAV5 lays it out). A dict of layouts by family ("dp", "pt", "hgss"; "bw", "b2w2") where the
families differ. Only the fields the readers use, or that place them, are declared; a layout's size is the
structure's when known, else the part read. The readers keep the game logic: ram4 (ram4_*.py), ram5, ds_common,
ds_boxes, ds_map, ds_dex."""

from layout import KINDS, Layout


# --- a Pokémon (Gen 4 and 5) ---------------------------------------------------------------------------------------
# A stored Pokémon: personality, flags, checksum, then four 32-byte blocks A B C D in an order given by the
# personality (ds_common.ORDERS), encrypted with a stream seeded by the checksum (ds_common.crypt).
BOX_POKEMON = Layout("BoxPokemon (pokeplatinum)", 136,
                     ("personality", 0x00, "u32"),
                     ("flags", 0x04, "u16"),          # bit 0: the party values decrypted in place, bit 1: the blocks
                     ("checksum", 0x06, "u16"),
                     ("data_blocks", 0x08, "bytes", 128))
BLOCK_SIZE = 32
# the blocks once decrypted (Gen 5: the same places; its nickname is plain UTF-16, block B +0x19 its nature)
BLOCK_A = Layout("PokemonDataBlockA (pokeplatinum)", BLOCK_SIZE,
                 ("species", 0x00, "u16"), ("held_item", 0x02, "u16"), ("ot_id", 0x04, "u32"), ("exp", 0x08, "u32"),
                 ("friendship", 0x0C), ("ability", 0x0D), ("markings", 0x0E), ("origin_language", 0x0F),
                 ("evs", 0x10, "u8", 6),            # HP, attack, defence, speed, sp. attack, sp. defence
                 ("contest_stats", 0x16, "u8", 6), ("ribbons", 0x1C, "u32"))
BLOCK_B = Layout("PokemonDataBlockB (pokeplatinum)", BLOCK_SIZE,
                 ("moves", 0x00, "u16", 4), ("pp", 0x08, "u8", 4), ("pp_ups", 0x0C, "u8", 4),
                 ("ivs", 0x10, "u32"),              # 6 x 5 bits (same order as the EVs), bit 30 an egg, bit 31 named
                 ("ribbons", 0x14, "u32"),
                 ("fateful_gender_form", 0x18),     # bit 0 fateful encounter, bit 1 female, bit 2 genderless
                 ("nature", 0x19))                  # (Gen 5; Gen 4: HG/SS's shiny leaves)
BLOCK_C = Layout("PokemonDataBlockC (pokeplatinum)", BLOCK_SIZE,
                 ("nickname", 0x00, "u16", 11), ("origin_game", 0x17), ("ribbons", 0x18, "u32"))
BLOCK_D = Layout("PokemonDataBlockD (pokeplatinum)", BLOCK_SIZE,
                 ("ot_name", 0x00, "u16", 8), ("egg_date", 0x10, "u8", 3), ("met_date", 0x13, "u8", 3),
                 ("pokerus", 0x1A), ("pokeball", 0x1B), ("met_level_gender", 0x1C), ("encounter_type", 0x1D))
BLOCKS = {"A": BLOCK_A, "B": BLOCK_B, "C": BLOCK_C, "D": BLOCK_D}
# A party Pokémon: a BoxPokemon, then its battle values, encrypted with a stream seeded by the personality.
PARTY_POKEMON = {
    4: Layout("PartyPokemon (pokeplatinum)", 100,
              ("status", 0x00, "u32"), ("level", 0x04), ("ball_capsule", 0x05), ("hp", 0x06, "u16"),
              ("max_hp", 0x08, "u16"), ("attack", 0x0A, "u16"), ("defense", 0x0C, "u16"), ("speed", 0x0E, "u16"),
              ("sp_attack", 0x10, "u16"), ("sp_defense", 0x12, "u16"), ("mail", 0x14, "bytes", 0x38),
              ("ball_capsule_data", 0x4C, "bytes", 0x18)),
    5: Layout("a party Pokémon's battle values (Gen 5)", 84,
              ("status", 0x00, "u32"), ("level", 0x04), ("hp", 0x06, "u16"), ("max_hp", 0x08, "u16"),
              ("attack", 0x0A, "u16"), ("defense", 0x0C, "u16"), ("speed", 0x0E, "u16"), ("sp_attack", 0x10, "u16"),
              ("sp_defense", 0x12, "u16"), ("mail", 0x14, "bytes", 0x38)),
}
# a whole party Pokémon's size: 236 bytes in Gen 4, 220 in Gen 5
POKEMON_SIZE = {gen: BOX_POKEMON.size + p.size for gen, p in PARTY_POKEMON.items()}
# a team: the save's, and the battle's copies of it (Gen 5: the same, its capacity always 6)
PARTY = {gen: Layout(f"Party ({'pokeplatinum' if gen == 4 else 'Gen 5'})", 8 + 6 * size,
                     ("capacity", 0x00, "u32"), ("count", 0x04, "u32"), ("pokemon", 0x08, "bytes", 6 * size))
         for gen, size in POKEMON_SIZE.items()}
# the species' base stats, a file each in the ROM's personal archive (the growth group: ds_boxes.growth_groups)
PERSONAL = {
    4: Layout("SpeciesData (pokeplatinum)", 44,
              ("base_stats", 0, "u8", 6), ("types", 6, "u8", 2), ("catch_rate", 8), ("base_exp", 9),
              ("ev_yield", 10, "u16"),   # 2 bits a stat, in the EVs' order (Gen 5 the same)
              ("growth_rate", 19), ("abilities", 22, "u8", 2)),
    5: Layout("a species' base stats (Gen 5)", 76,
              ("base_stats", 0, "u8", 6), ("types", 6, "u8", 2), ("catch_rate", 8), ("ev_yield", 10, "u16"), ("growth_rate", 21),
              ("abilities", 24, "u8", 3), ("height", 0x24, "u16"), ("weight", 0x26, "u16")),
}

# --- Gen 4: the field (the game on the map) ------------------------------------------------------------------------
# FieldSystem: saveData, task (a script or a scene running: the player has no control), location, landDataMan,
# mapObjMan, runningFieldMap. Diamond / Pearl: one pointer less before the terrain (found on the French Diamond);
# HeartGold / SoulSilver (pokeheartgold, checked on the French HeartGold): one more before the location, and the map
# matrix (its width in pieces is read there).
FIELD_SYSTEM = {
    "pt": Layout("FieldSystem (pokeplatinum)", 0x6C,
                 ("save_data", 0x0C, "u32"), ("task", 0x10, "u32"), ("location", 0x1C, "u32"),
                 ("land_data_man", 0x28, "u32"), ("map_obj_man", 0x38, "u32"), ("running_field_map", 0x68, "u32")),
    "dp": Layout("FieldSystem (Diamond / Pearl)", 0x68,
                 ("save_data", 0x0C, "u32"), ("task", 0x10, "u32"), ("location", 0x1C, "u32"),
                 ("land_data_man", 0x24, "u32"), ("map_obj_man", 0x34, "u32"), ("running_field_map", 0x64, "u32")),
    "hgss": Layout("FieldSystem (pokeheartgold)", 0x70,
                   ("save_data", 0x0C, "u32"), ("task", 0x10, "u32"), ("location", 0x20, "u32"),
                   ("land_data_man", 0x2C, "u32"), ("map_matrix", 0x30, "u32"), ("map_obj_man", 0x3C, "u32"),
                   ("running_field_map", 0x6C, "u32")),
}
MAP_OBJECT_MANAGER = Layout("MapObjectManager (pokeplatinum)", 0x12C,
                            ("max_objects", 0x04, "u32"), ("objects", 0x124, "u32"), ("field_system", 0x128, "u32"))


def _map_object(name, size):
    # (the fields as u32: the readers take them unsigned)
    return Layout(name, size,
                  ("status", 0x00, "u32"),          # bit 0: in use
                  ("local_id", 0x08, "u32"),        # 255 the player; HG/SS 253 the Pokémon walking behind him
                  ("graphics_id", 0x10, "u32"), ("script", 0x20, "u32"), ("facing_dir", 0x28, "u32"),
                  ("data", 0x38, "u32", 3),         # the events file's object +0x0E...: a berry patch's number
                  ("x", 0x64, "u32"), ("y", 0x68, "u32"), ("z", 0x6C, "u32"))


# a character on the map (HeartGold / SoulSilver: 4 bytes longer, seen on the French HeartGold)
MAP_OBJECT = {"pt": _map_object("MapObject (pokeplatinum)", 0x128),
              "dp": _map_object("MapObject (Diamond / Pearl)", 0x128),
              "hgss": _map_object("MapObject (pokeheartgold)", 0x12C)}
LAND_DATA_MANAGER = Layout("LandDataManager (pokeplatinum)", 0x118,
                           ("loaded_maps", 0x90, "u32", 4), ("map_matrix_width", 0xC0, "s32"),
                           ("offset_x", 0x10C, "s32"), ("offset_z", 0x114, "s32"))
# a loaded piece of map: 32 x 32 tiles' attributes (u16: bit 15 blocked, low byte the kind), then its place
LOADED_MAP = Layout("LoadedMap (pokeplatinum)", 0x868,
                    ("terrain_attributes", 0x000, "u16", 32 * 32), ("index", 0x860, "s32"), ("valid", 0x864, "u32"))
# a map's header, in the game's own table (24 bytes a map): its matrix, its events file, its place (the low byte of
# its label), its kind of zone (Diamond / Pearl / Platinum map type & 0x7F, HG/SS & 0x0F: 3 cave, 4 building)
MAP_HEADER = {
    "pt": Layout("MapHeader (pokeplatinum)", 24,
                 ("area_data_archive", 0x00), ("map_matrix", 0x02, "u16"), ("scripts_archive", 0x04, "u16"),
                 ("init_scripts_archive", 0x06, "u16"), ("msg_archive", 0x08, "u16"), ("day_music", 0x0A, "u16"),
                 ("night_music", 0x0C, "u16"), ("wild_encounters_archive", 0x0E, "u16"),
                 ("events_archive", 0x10, "u16"),
                 ("map_label", 0x12), ("weather", 0x14), ("camera_type", 0x15), ("map_type", 0x16)),
    "hgss": Layout("MapHeader (pokeheartgold)", 24,
                   ("wild_encounter_bank", 0x00), ("area_data_bank", 0x01), ("map_matrix", 0x04, "u16"),
                   ("scripts_bank", 0x06, "u16"), ("script_header_bank", 0x08, "u16"), ("msg_bank", 0x0A, "u16"),
                   ("day_music", 0x0C, "u16"), ("night_music", 0x0E, "u16"), ("events_bank", 0x10, "u16"),
                   ("map_label", 0x12), ("map_type", 0x15)),
}
MAP_HEADER["dp"] = MAP_HEADER["pt"]
MAP_TYPE_MASK = {"pt": 0x7F, "dp": 0x7F, "hgss": 0x0F}

# --- Gen 4: the save data (in RAM as in the save file) -----------------------------------------------------------
# The save's general block (PKHeX's SAV4 layouts, the same as the decompilations'), then the PC's storage. The
# options word: pret's Options, where PlayerData starts, just before the trainer. The variables (var 0x4000 + i at
# vars + 2 i: PKHeX's EventWork, 288 of them, HG/SS 368) and the event flags after them; berry patches (D/P/Pt) and
# Apricorn trees (HG/SS) found by writing them in RAM (see ram4_field); the storage checked by the box names' place
# in RAM (the French Diamond, Platinum and HeartGold).
TRAINER_INFO = Layout("TrainerInfo (pokeplatinum)", 0x20,
                      ("name", 0x00, "u16", 8), ("id", 0x10, "u32"),   # id: TID | SID << 16
                      ("money", 0x14, "u32"), ("gender", 0x18), ("region_code", 0x19), ("badges", 0x1A))
# the play time (pokeplatinum PlayTime): Gen 4 at TrainerInfo + 0x22 in the general block (Platinum 0x8A, D/P and
# HG/SS 0x86, PKHeX; Platinum seen ticking), Gen 5 in the heap block tagged "playtime.c" (its data at the tag + 0x18,
# White seen ticking; B2/W2 assumed the same)
PLAY_TIME = Layout("PlayTime (pokeplatinum)", 4, ("hours", 0x00, "u16"), ("minutes", 0x02), ("seconds", 0x03))
PLAY_TIME4_AT = 0x22
# the bag's pockets (name, slots of u16 item + u16 quantity), in the save's order (HG/SS: 101 TMs / HMs, 24 Balls)
POCKETS4 = {"dpt": (("Objets", 165), ("Objets rares", 50), ("CT / CS", 100), ("Courrier", 12), ("Médicaments", 40),
                    ("Baies", 64), ("Balls", 15), ("Objets de combat", 30)),
            "hgss": (("Objets", 165), ("Objets rares", 50), ("CT / CS", 101), ("Courrier", 12), ("Médicaments", 40),
                     ("Baies", 64), ("Balls", 24), ("Objets de combat", 30))}
BERRY_PATCH = Layout("BerryPatch (pokeplatinum)", 14,
                     ("berry", 0x00),                # 1..64: item 148 + n
                     ("stage", 0x01),                # 0 none, 1 planted, 2 sprouted, 3 taller, 4 flowering, 5 berries
                     ("minutes", 0x02, "u16"),       # to the next stage (stage 5: until the berries fall)
                     ("hour_minutes", 0x04, "u16"),  # into the hour (at 60 the hourly moisture check)
                     ("regrowths", 0x06), ("yield", 0x08), ("moisture", 0x0A), ("yield_points", 0x0B),
                     ("mulch", 0x0C),                # 1..4: item 94 + n
                     ("on_map", 0x0D))
APRICORN_TREE = Layout("ApricornTree (pokeheartgold)", 4, ("hanging", 0x00), ("unpicked", 0x01))
PC_STORAGE = {
    "dpt": Layout("PCBoxes (pokeplatinum)", 0x121C8,
                  ("current_box", 0x00, "u32"), ("boxes", 0x04, "bytes", 18 * 0xFF0),
                  ("box_names", 0x11EE4, "bytes", 18 * 0x28), ("wallpapers", 0x121B4, "u8", 18)),
    "hgss": Layout("PCStorage (pokeheartgold; to its box names)", 0x122D8,
                   ("boxes", 0x00, "bytes", 18 * 0x1000), ("current_box", 0x12000, "u32"),
                   ("box_names", 0x12008, "bytes", 18 * 0x28)),
}
PC_STORAGE["pt"] = PC_STORAGE["dp"] = PC_STORAGE["dpt"]
# a box: 30 BoxPokemon (HG/SS: then 16 bytes of padding); a box's name: 20 u16
PC_BOX = {"dpt": Layout("a PC box (pokeplatinum)", 0xFF0, ("pokemon", 0x00, "bytes", 30 * 136)),
          "hgss": Layout("PCBox (pokeheartgold)", 0x1000, ("pokemon", 0x00, "bytes", 30 * 136))}
PC_BOX["pt"] = PC_BOX["dp"] = PC_BOX["dpt"]
BOX_NAME = 0x28
# a roaming legendary (pokeplatinum struct_defs/special_encounter.h Roamer, pokeheartgold roamer.h Roamer, PKHeX
# Roamer4): the map header's number it is on (the field's location), the IVs (5 bits each from bit 0: HP first),
# its HP and status (the battle's u8) kept between battles, 1 while it roams (caught or knocked out: zeroed)
ROAMER4 = Layout("Roamer (pokeplatinum / pokeheartgold)", 0x14,
                 ("map_id", 0x00, "s32"), ("ivs", 0x04, "u32"), ("personality", 0x08, "u32"), ("species", 0x0C, "u16"),
                 ("hp", 0x0E, "u16"), ("level", 0x10), ("status", 0x11), ("active", 0x12))


def _save4(name, storage, family, options, party, bag, vars_at, n_vars, roamers, repel, apricorns=None, berries=None):
    pockets = sum(n for _, n in POCKETS4["hgss" if family == "hgss" else "dpt"])
    extra = (("apricorn_trees", apricorns, "bytes", 31 * APRICORN_TREE.size),) if apricorns else (
        ("berry_patches", berries, "bytes", 128 * BERRY_PATCH.size),)
    at, count = roamers
    return Layout(name, storage + PC_STORAGE[family].size,
                  ("options", options, "u16"), ("trainer_info", options + 4, "bytes", TRAINER_INFO.size),
                  ("party", party, "bytes", PARTY[4].size), ("bag", bag, "bytes", 4 * pockets),
                  ("vars", vars_at, "u16", n_vars), ("event_flags", vars_at + 2 * n_vars, "bytes", 0x200), *extra,
                  ("roamers", at, "bytes", count * ROAMER4.size),
                  ("repel_steps", at + count * ROAMER4.size + repel),
                  ("pc_storage", storage, "bytes", PC_STORAGE[family].size))


# the roamers' slots (PKHeX GetRoamer; pokeplatinum SpecialEncounter.roamers, after the honey trees, the Poké Radar's
# chains and the player's last two maps: 0x7F24 + 0xD0 in Platinum, the same order in Diamond / Pearl; pokeheartgold
# RoamerSaveData.data, after two random words and the player's last two maps): Diamond / Pearl Mesprit, Cresselia
# (Darkrai's slot unused), Platinum then Moltres, Zapdos, Articuno, HG/SS Raikou, Entei, Latias, Latios
# the Repel's steps left (one byte) are 7 bytes after the last slot in Platinum, 4 in Diamond / Pearl, 5 in HG/SS (seen
# falling by one a step in the French Platinum, Diamond, Pearl and HeartGold, the English HeartGold)
SAVE4 = {"pt": _save4("SAV4Pt (PKHeX): general block, then PC storage", 0xCF2C, "pt", 0x64, 0x98, 0x630, 0xDAC, 288,
                      (0x7FF4, 6), 7, berries=0x20C4),
         "dp": _save4("SAV4DP (PKHeX): general block, then PC storage", 0xC100, "dp", 0x60, 0x90, 0x624, 0xD9C, 288,
                      (0x73A0, 3), 4, berries=0x1E84),
         "hgss": _save4("SAV4HGSS (PKHeX): general block, then PC storage", 0xF700, "hgss", 0x60, 0x90, 0x644, 0xDE4,
                        368, (0x68B4, 4), 5, apricorns=0x2064)}
# SaveData: where the save's general block starts in it (Platinum 0x14, Diamond / Pearl 0x214: found on the
# French Diamond by the trainer's money); HeartGold / SoulSilver: the one that gives a readable trainer name
# (SoulSilver: 0x0C seen)
SAVE_DATA_BODIES = {"pt": (0x14,), "dp": (0x214,), "hgss": (0x14, 0x214, 0x18, 0x10, 0x0C)}
# the Pokédex's data (found by its magic, the first one after the team): caught then seen, a bit a species (64
# bytes each, 493 bits used); the National Pokédex's byte (PKHeX's DexUpgraded >= 3; HG/SS: not found)
POKEDEX4 = {
    "dp": Layout("Pokedex (Diamond / Pearl)", 0x13A,
                 ("magic", 0x00, "u32"), ("caught", 0x04, "bytes", 64), ("seen", 0x44, "bytes", 64),
                 ("national_dex", 0x139)),
    "pt": Layout("Pokedex (pokeplatinum)", 0x31C,
                 ("magic", 0x00, "u32"), ("caught", 0x04, "bytes", 64), ("seen", 0x44, "bytes", 64),
                 ("national_dex", 0x31B)),
    "hgss": Layout("Pokedex (pokeheartgold)", 0x84,
                   ("magic", 0x00, "u32"), ("caught", 0x04, "bytes", 64), ("seen", 0x44, "bytes", 64)),
}
DEX_MAGIC = 0xBEEFCAFE

# --- the storage system's screens (heap blocks found by their pointers or their tag; offsets found by watching
# them while moving through the screens: no decompilation of these overlays) ----------------------------------------
# Diamond / Pearl / Platinum: the box application's state (overlay 19), from the PCStorage and Party pointers (again
# in its view part): the Pokémon under the cursor, where the cursor is (0 a box slot, 1 a party slot, 2 the box's
# title, 3 the PARTY POKéMON button, 4 CLOSE BOX), its column, row, slot (0..29), party slot (0..5, two columns),
# a Pokémon under it, 2 while a Pokémon is held (MOVE), the held one's copy, the box shown, the mode (0 deposit,
# 1 withdraw, 2 move, 3 items), the open menu's entries (u32 ids: the ROM's box texts 24 + id), its cursor, count
# and kind (0 a yes / no question, 1 a Pokémon's, 2 the box's, 3 wallpapers), the box chosen in the box list
# (JUMP), the item held (MOVE ITEMS), the sub-task running (0: the cursor moves freely), a window over the box (a
# menu or the box list), and whether it is a menu. The same offsets in the French Diamond and Platinum.
BOX_APP4 = Layout("the box application (Diamond / Pearl / Platinum)", 0xA623,
                  ("pc_storage", 0x00, "u32"), ("party", 0x04, "u32"), ("cursor_mon", 0x08, "u32"),
                  ("cursor_area", 0x0C), ("cursor_col", 0x0D), ("cursor_row", 0x0E), ("cursor_slot", 0x0F),
                  ("cursor_party_slot", 0x10), ("has_cursor_mon", 0x12), ("held_state", 0x13),
                  ("held_mon", 0x14, "u32"), ("box_shown", 0x40), ("mode", 0x48), ("menu_ids", 0x74, "u32", 8),
                  ("menu_cursor", 0x94), ("menu_count", 0x95), ("menu_kind", 0x97), ("jump_box", 0x98),
                  ("held_item", 0x112, "u16"), ("view_pc_storage", 0x120, "u32"), ("sub_task", 0x1AC, "u32"),
                  ("window", 0xA620), ("window_is_menu", 0xA622))
# HeartGold / SoulSilver: the storage screen's arguments (the same two pointers that find Diamond's; the box shown,
# the box picked in the box strip, the number of the screen's step, its main block, whose cursor_at is the cursor's
# block); HeartGold / SoulSilver and Gen 5 move the cursor with a shared helper: its table of places (bytes x, y on
# the bottom screen, ...: 8 bytes a place in HG/SS, 12 in Gen 5) and the place now. Gen 5's ("cursor_move.c")
# points 0xC into the box application's arguments: the box shown, the slot picked and its box (0xFF: the team), 1
# while a Pokémon (MOVE) or an item (MOVE ITEMS) is held, the box list's first line, the number of the screen's step.
STORAGE_ARGS_HGSS = Layout("the storage screen's arguments (HeartGold / SoulSilver)", 0x38,
                           ("pc_storage", 0x04, "u32"), ("party", 0x08, "u32"), ("box_shown", 0x1F),
                           ("box_strip", 0x25), ("step", 0x30), ("main", 0x34, "u32"))
STORAGE_MAIN_HGSS = Layout("the storage screen's main block (HeartGold / SoulSilver)", 0x30, ("cursor", 0x2C, "u32"))
CURSOR_HGSS = Layout("the cursor helper (HeartGold / SoulSilver)", 0x0E, ("places", 0x04, "u32"), ("index", 0x0D))
CURSOR5 = Layout("cursor_move.c (Gen 5)", 0x20, ("places", 0x00, "u32"), ("index", 0x0D), ("box_args", 0x1C, "u32"))
BOX_ARGS5 = Layout("the box application's arguments (Gen 5)", 0x35,
                   ("box_shown", 0x20), ("picked_slot", 0x22), ("picked_box", 0x23), ("holding", 0x24),
                   ("list_first", 0x25), ("step", 0x34))
BOX_ARGS5_POINTED = 0xC   # (where CURSOR5's box_args points in them)
CURSOR_PLACE = {"hgss": 8, 5: 12}

# --- Gen 4: a battle ---------------------------------------------------------------------------------------------
# a fighting Pokémon (one of the battle's table of four places: mine, the opponent's, my second, its second)
BATTLE_MON = Layout("BattleMon (pokeplatinum)", 0xC0,
                    ("species", 0x00, "u16"), ("attack", 0x02, "u16"), ("defense", 0x04, "u16"),
                    ("speed", 0x06, "u16"), ("sp_attack", 0x08, "u16"), ("sp_defense", 0x0A, "u16"),
                    ("moves", 0x0C, "u16", 4), ("ivs", 0x14, "u32"),
                    ("stat_boosts", 0x18, "u8", 8),    # HP, attack, defence, speed, sp. attack, sp. defence,
                    #                                    accuracy, evasion; 6 neutral
                    ("weight", 0x20, "u32"), ("types", 0x24, "u8", 2), ("ability", 0x27), ("pp", 0x2C, "u8", 4),
                    ("pp_ups", 0x30, "u8", 4), ("level", 0x34), ("friendship", 0x35), ("nickname", 0x36, "u16", 11),
                    ("hp", 0x4C, "s32"), ("max_hp", 0x50, "u32"), ("ot_name", 0x54, "u16", 8), ("exp", 0x64, "u32"),
                    ("personality", 0x68, "u32"), ("status", 0x6C, "u32"), ("status_volatile", 0x70, "u32"),
                    ("ot_id", 0x74, "u32"),          # a wild Pokémon carries the player's own (a trainer's does not)
                    ("held_item", 0x78, "u16"))
# the battle's context (the part read): each place's command state (Pt, HG/SS: 1 the command menu (2 on its way),
# 3-4 the list of moves, 5-6 the target question, 7-8 the bag, 9-10 the team, 11-12 running away, 0x0D-0x0E chosen,
# 0 not asked yet; D/P: one less from the list of moves on), the field conditions (rain 0x3, sun 0x30), each place's
# Pokémon's number in its trainer's team, the table, the team's order on the battle's team screen (six bytes a place)
BATTLE_CONTEXT = Layout("BattleContext (pokeplatinum; the fields read)", 0x3144,
                        ("command_state", 0x0000, "u8", 4), ("field_conditions", 0x0180, "u32"),
                        ("selected_party_slot", 0x219C, "u8", 4), ("battle_mons", 0x2D40, "bytes", 4 * BATTLE_MON.size),
                        ("party_order", 0x312C, "u8", 4 * 6))

# the battle system around its pointer to the context (pokeplatinum BattleSystem +0x30): the battle's type just before,
# a pointer to each place's BattlerData just after; a place's health box is in its BattlerData (Pt +0x28)
BATTLE_SYSTEM4 = Layout("BattleSystem (pokeplatinum), the part read", 0x48,
                        ("battle_type", 0x2C, "u32"), ("battle_ctx", 0x30, "u32"), ("battlers", 0x34, "u32", 4),
                        ("max_battlers", 0x44, "u32"))
# a health box: state 1 while its bar moves (HP or experience), 2 when it is still; cur_hp stays the HP the bar left
# from until it has arrived, then takes the new one; damage: what the last hit took (negative: healed); hp_temp: the
# value drawn (reader.gauge_hp), HEALTH_BOX_UNSET before the first step
HEALTH_BOX4 = Layout("HealthBox (pokeplatinum include/battle/healthbox.h)", 0x58,
                     ("state", 0x00), ("main_sprite", 0x04, "u32"), ("battle_sys", 0x0C, "u32"), ("battler", 0x24),
                     ("type", 0x25), ("party_slot", 0x26), ("cur_hp", 0x28, "s32"), ("max_hp", 0x2C, "s32"),
                     ("damage", 0x30, "s32"), ("hp_temp", 0x34, "s32"), ("cur_exp", 0x38, "s32"),
                     ("max_exp", 0x3C, "s32"), ("exp_reward", 0x40, "s32"), ("exp_temp", 0x44, "s32"), ("level", 0x48),
                     ("command", 0x4C))   # (what it does: HEALTH_BOX_HP the HP bar, 0x19 the experience, 0x0D leaving)
HEALTH_BOX_UNSET, HEALTH_BOX_HP = -0x80000000, 0x18

# --- Gen 5 ---------------------------------------------------------------------------------------------------------
# The save in RAM as in the save file (PKHeX's SAV5BW / SAV5B2W2: the same blocks' places), from the boxes' layout:
# the current box +0, the 24 names +4 (20 UTF-16 each), the number of boxes open +0x3DD (8 at first, 16 and 24 as
# they fill up), the 24 boxes from +0x400 (0x1000 each: 30 Pokémon of 136 bytes), the bag, the team's block (its
# capacity always 6, its count, then the Pokémon), the options word and the trainer (PlayerData: name, TID | SID << 16),
# the zone of the last door taken, the C-Gear's bytes (on, received: 0 0 before it is given, 1 1 on, 0 1 off),
# the event flags (the trainers' bits: ram5.TRAINER_FLAG0), the misc block (money, badges, the event keys) and the
# Pokédex (its magic, 4 bytes, caught, then seen as four arrays: male, female, shiny male, shiny female), the Encount
# block (the roaming legendaries: ENCOUNT5).
POCKETS5 = (("items", 0x000, 310), ("key", 0x4D8, 83), ("tm", 0x624, 109), ("medicine", 0x7D8, 48),
            ("berries", 0x898, 64))   # (the window's name, its place in the bag, its slots of 2 x u16)
BOX5 = 0x1000
# the roaming legendaries (Black / White; PKHeX's Roamer5 and Encount5BW): a roamer's zone (a route's zone, 0xFFFF on
# none), nature, IVs (5 bits each from HP), personality, species, HP now, level, status (as a party Pokémon's low
# byte), its "active" byte (the game moves it at each zone change of the player while set: seen on White); the
# Encount block: the player's zone and the one before (written at each zone change), two roamers (PKHeX: Thundurus's,
# then Tornadus's), each one's index in the field overlay's route table, each one's state (PKHeX: 0 not let loose,
# 1 roaming, 2 knocked out, 3 caught), the swarm's seed. Black 2 / White 2 have the block (0x21900), no roamer.
ROAMER5 = Layout("Roamer5 (PKHeX)", 0x14,
                 ("zone", 0x00, "u16"), ("nature", 0x02, "u16"), ("ivs", 0x04, "u32"), ("pid", 0x08, "u32"),
                 ("species", 0x0C, "u16"), ("hp", 0x0E, "u16"), ("level", 0x10), ("status", 0x11), ("active", 0x12))
ENCOUNT5 = Layout("Encount5BW (PKHeX)", 0x34,
                  ("zone_now", 0x00, "u16"), ("zone_before", 0x02, "u16"),
                  ("roamers", 0x04, "bytes", 2 * ROAMER5.size), ("route_index", 0x2C, "u8", 2),
                  ("roam_state", 0x2E, "u8", 2), ("swarm_seed", 0x30))

# in the Encount block too, by family: the Repel's steps left (one byte: 100 once a Repel is used, one less a step;
# found in White and White 2 by using one)
REPEL5 = {"bw": 0x31, "b2w2": 0x2D}


def _save5(name, size, cgear_on, cgear_got, flags, misc, dex, encount):
    return Layout(name, size,
                  ("current_box", 0x00000), ("box_names", 0x00004, "bytes", 24 * 0x28), ("boxes_open", 0x003DD),
                  ("boxes", 0x00400, "bytes", 24 * BOX5), ("bag", 0x18400, "bytes", 0xA00),
                  ("party", 0x18E00, "bytes", PARTY[5].size),
                  ("options", 0x19400, "u16"),      # PlayerData: text speed, sound, battle style / scene...
                  ("trainer_name", 0x19404, "u16", 8), ("trainer_id", 0x19414, "u32"),
                  ("zone", 0x19504, "u16"), ("cgear_on", cgear_on), ("cgear_got", cgear_got),
                  ("event_flags", flags, "bytes", 0x200),
                  ("money", misc, "u32"), ("badges", misc + 4), ("event_keys", misc + 0xB8, "u32", 2),
                  ("dex_magic", dex, "u32"), ("dex_caught", dex + 8, "bytes", 0x54),
                  ("dex_seen", dex + 8 + 0x54, "bytes", 4 * 0x54),
                  ("encount", encount, "bytes", ENCOUNT5.size))


SAVE5 = {"bw": _save5("SAV5BW (PKHeX)", 0x24000, 0x1C029, 0x1C027, 0x203F0, 0x21200, 0x21600, 0x21B00),
         "b2w2": _save5("SAV5B2W2 (PKHeX)", 0x26000, 0x1C02E, 0x1C02F, 0x201F0, 0x21100, 0x21400, 0x21900)}
# a character of the map: its table's entries (0x100 bytes each; the readers count from its tile x, +0x3C). Its
# number (255 = the player) and zone, its sprite and script (the events file's character +2, +0x0A), the way it
# faces (0 up, 1 down, 2 left, 3 right), its tile, then its place as 16.16 numbers centred on the tile (x, height, z)
MAP_OBJECT5 = Layout("a map character (Gen 5)", 0x100,
                     ("status", 0x00, "u32"),            # bit 0: in use
                     ("flags", 0x04, "u32"),             # the player's: bits 0 and 2 the map is away (a battle),
                     #                                     bit 3 a script runs, 0x400 standing still
                     ("number", 0x08, "u16"), ("zone", 0x0A, "u16"), ("sprite", 0x0C, "u16"), ("script", 0x14, "u16"),
                     ("facing", 0x18, "u16"), ("x", 0x3C, "u16"), ("z", 0x40, "u16"), ("fx", 0x44, "u32"),
                     ("fy", 0x48, "s32"), ("fz", 0x4C, "u32"))
# a battle's own structure of each Pokémon of every party (found by its pointer to the party copy's Pokémon it was
# made from): its number in the battle (6 x its trainer's client + its place in its party: 0..5 mine, 12..17 the
# opponent's, 18..23 a second opponent's), paralysis, sleep, freeze, burn, poison (one u32 each, not 0 while it
# lasts), its stats, types, stat stages (the same order, then accuracy, evasion; 6 neutral), its four moves, the
# turns it has been on the field (0 until its first turn is over). Seen on the French Black and Black 2.
BATTLE_MOVE5 = Layout("a fighting Pokémon's move (Gen 5)", 14, ("move", 0x0, "u16"), ("pp", 0x2), ("max_pp", 0x3))
BATTLE_POKEMON5 = Layout("a fighting Pokémon (Gen 5)", 0x224,
                         ("pokemon", 0x00, "u32"), ("species", 0x0C, "u16"), ("max_hp", 0x0E, "u16"),
                         ("hp", 0x10, "u16"), ("held_item", 0x12, "u16"), ("ability", 0x16, "u16"), ("level", 0x18),
                         ("battle_id", 0x19), ("conditions", 0x20, "u32", 5), ("attack", 0xEE, "u16"),
                         ("defense", 0xF0, "u16"), ("sp_attack", 0xF2, "u16"), ("sp_defense", 0xF4, "u16"),
                         ("speed", 0xF6, "u16"), ("types", 0xF8, "u8", 2), ("stat_stages", 0xFC, "u8", 7),
                         ("moves", 0x104, "bytes", 4 * BATTLE_MOVE5.size), ("turns", 0x146))
# a trainer's party in the battle (Gen 5): pointers to its Pokémon's BATTLE_POKEMON5 structures in the battle's order
# (the ones on the field first: the battle moves the one sent out to the front), then their count. The battle keeps
# the trainers' parties one after the other (mine, then the opponent's), twice (one per copy of the structures).
BATTLE_PARTY5 = Layout("a trainer's battle party (Gen 5)", 0x1C, ("members", 0x00, "u32", 6), ("count", 0x18))
# the battle's setup (Gen 5: the heap block of btl_setup.c, from its data): who is fought (0 a wild Pokémon, 1 a
# trainer) and the rule (0 single, 1 double, 2 triple, 3 rotation battle). Seen on White (a trainer's single and
# double battles), the French Black and Black 2 (wild single battles).
BATTLE_SETUP5 = Layout("a battle's setup (Gen 5)", 8, ("competitor", 0x00, "u32"), ("rule", 0x04, "u32"))
# the battle's gauges (Gen 5: the heap block of btlv_gauge.c, 0x468 bytes, B2W2 0x488; the tag's second block, 0x2C,
# is another thing): from its data, eight of them after 0x40 bytes of pointers, one per place on the picture (0 / 1 a
# single battle's mine / foe; 2, 4 mine and 3, 5 the foes in a double one; 6 / 7 a triple's: not seen); zeros where
# nobody is; side: 0 mine, 1 a foe. As Gen 4's health box: hp stays the HP the bar left from until it has arrived;
# damage; hp_temp the value drawn, GAUGE5_UNSET before the first step; flags bit 0 while the HP bar moves. Found by
# comparing White's memory frame by frame during a hit; Black 2 / White 2: the same fields, one word more at the end
GAUGE5 = {fam: Layout(f"a fighting Pokémon's gauge (Gen 5, {fam})", size,
                      ("side", 0x44, "u32"), ("hp", 0x48, "s32"), ("max_hp", 0x4C, "s32"), ("hp_temp", 0x50, "s32"),
                      ("damage", 0x68, "s32"), ("flags", 0x70, "u32")) for fam, size in (("bw", 0x80), ("b2w2", 0x84))}
GAUGES5_AT, GAUGES5, GAUGE5_UNSET = 0x40, 8, -0x80000000
# the battle's team screen (Gen 5: the heap block of b_plist_main.c, from its data; the same in White, the French
# Black and Black 2): a pointer to what the battle asks of it (PLIST_ASKED5), its six cards (PLIST_CARD5, in the
# battle party's order; pointer 0 after the last), the card touched (0..5, 6 = back), 1 while a card's page is shown
# (0 the list)
PLIST5 = Layout("the battle's team screen (Gen 5)", 0x2184,
                ("asked", 0x00, "u32"), ("cards", 0x04, "bytes", 6 * 0x4C), ("chosen", 0x1E9A), ("page", 0x2180))
# (its mode: 2 after a K.O., the Pokémon to send in its place; 0 the battle's POKéMON command)
PLIST_ASKED5 = Layout("what the battle asks of its team screen (Gen 5)", 0x20, ("mode", 0x1F))
PLIST_CARD5 = Layout("a card of the battle's team screen (Gen 5)", 0x4C,
                     ("pokemon", 0x00, "u32"),   # (its Pokémon in the battle's copy of the team)
                     ("species", 0x04, "u16"), ("hp", 0x10, "u16"), ("max_hp", 0x12, "u16"))

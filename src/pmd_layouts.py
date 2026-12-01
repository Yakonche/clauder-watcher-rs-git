"""Mystery Dungeon (ram_pmd): the memory structures the readers use, declared as data (src/layout.py).

Explorers of Sky: the structures of pmdsky-debug (headers/types/common, dungeon_mode; European ROM C2SP), its names.
Red Rescue Team: the structures of pret/pmd-red (include/structs/str_dungeon.h, dungeon_entity.h, map.h,
str_items.h...), its names in snake_case; offsets of the European ROM (B24P), where they were found in memory.
A structure the projects do not describe (found in memory or by disassembling) is marked "(found)" and named after
what it holds. Signedness follows how the readers have always read a field (the game's s16 species is read u16:
the readers take it modulo the species count), noted where it differs from the source.

The readers keep their own constants (D_ID, E_DATA...) as aliases of these offsets where other code uses them.
"""
from layout import Layout

# --- Explorers of Sky (pmdsky-debug) -----------------------------------------------------------------------------

# struct entity_table_hdr: the pointers to the floor's entities, at dungeon::entity_table
ENTITY_TABLE_HDR = Layout("entity_table_hdr (pmdsky-debug)", 676,
                          ("monster_slot_ptrs", 0x0, "u32", 20),
                          ("active_monster_ptrs", 0x50, "u32", 20),   # (null-terminated)
                          ("item_ptrs", 0xA0, "u32", 64),
                          ("trap_ptrs", 0x1A0, "u32", 64),
                          ("hidden_stairs_ptr", 0x2A0, "u32"))

# struct dungeon (the one DUNGEON_PTR points to while a dungeon is explored; 183060 bytes outside Japan)
SKY_DUNGEON = Layout("dungeon (pmdsky-debug)", 183060,
                     ("no_action_in_progress", 0x11),         # 1 while the game waits for the leader's key
                     ("id", 0x748),                           # struct dungeon_id_8
                     ("floor", 0x749),
                     ("tile_ptrs", 0xD2E4, "u32", 56 * 32),   # [32][56] pointers to the tiles
                     ("entity_table", 0x12B28, "bytes", 28092))   # struct entity_table: ENTITY_TABLE_HDR first

# struct entity (monster, item or trap on the floor)
SKY_ENTITY = Layout("entity (pmdsky-debug)", 184,
                    ("type", 0x0, "u32"),       # enum entity_type: 1 monster, 2 trap, 3 item
                    ("x", 0x4, "s16"),          # pos (struct position)
                    ("y", 0x6, "s16"),
                    ("is_visible", 0x20),       # (traps: seen)
                    ("info", 0xB4, "u32"))      # union entity_info: the monster / item / trap

# struct item (in a dungeon, the bag, held)
SKY_ITEM = Layout("item (pmdsky-debug)", 6,
                  ("flags", 0x0),               # bit 0 f_exists
                  ("held_by", 0x1),
                  ("quantity", 0x2, "u16"),
                  ("id", 0x4, "u16"))           # struct item_id_16

# struct move (a monster's moves, a team member's)
SKY_MOVE = Layout("move (pmdsky-debug)", 8,
                  ("flags", 0x0),               # flags0: bit 0 f_exists
                  ("flags1", 0x1),
                  ("flags2", 0x2, "u16"),
                  ("id", 0x4, "u16"),           # struct move_id_16
                  ("pp", 0x6),
                  ("ginseng", 0x7))

# struct monster (entity::info of a monster; 576 bytes outside Japan)
SKY_MONSTER = Layout("monster (pmdsky-debug)", 576,
                     ("flags", 0x0, "u16"),
                     ("id", 0x2, "u16"),                  # struct monster_id_16 (+600: the female form)
                     ("is_not_team_member", 0x6),
                     ("is_team_leader", 0x7),
                     ("level", 0xA),
                     ("team_index", 0xC, "s16"),
                     ("hp", 0x10, "s16"),
                     ("max_hp_stat", 0x12, "s16"),
                     ("max_hp_boost", 0x16, "s16"),
                     ("held_item", 0x62, "bytes", SKY_ITEM.size),
                     ("statuses", 0xA9, "bytes", 118),    # struct statuses: one byte per family, then its turns
                     ("sleep", 0xA9 + 0x14),              # statuses::sleep (status_sleep_id)
                     ("burn", 0xA9 + 0x16),               # statuses::burn
                     ("freeze", 0xA9 + 0x1B),             # statuses::freeze
                     ("cringe", 0xA9 + 0x27),             # statuses::cringe
                     ("blinker", 0xA9 + 0x48),            # statuses::blinker
                     ("moves", 0x124, "bytes", 4 * SKY_MOVE.size),
                     ("belly", 0x146, "s16"),             # the whole part (then thousandths, s16)
                     ("max_belly", 0x14A, "s16"))

# struct tile
SKY_TILE = Layout("tile (pmdsky-debug)", 20,
                  ("terrain_flags", 0x0, "u16"),   # bits 0-1 terrain_type (0 wall, 1 floor, 2 water / lava, 3 void),
                  #                                  bit 9 f_stairs
                  ("spawn_or_visibility_flags", 0x2, "u16"),
                  ("texture_id", 0x4, "u16"),
                  ("room", 0x7),
                  ("walkable_neighbor_flags", 0x8, "u8", 4),
                  ("monster", 0xC, "u32"),
                  ("object", 0x10, "u32"))

# struct move_data (BALANCE/waza_p.bin: the moves' table, found by its own move ids)
SKY_MOVE_DATA = Layout("move_data (pmdsky-debug)", 26,
                       ("base_power", 0x0, "u16"),
                       ("type", 0x2),
                       ("category", 0x3),
                       ("target_range", 0x4, "u16"),   # struct move_target_and_range: target bits 0-3, range 4-7
                       ("ai_target_range", 0x6, "u16"),
                       ("pp", 0x8),
                       ("id", 0x16, "u16"),
                       ("message_id", 0x18, "u16"))

# BALANCE/item_p.bin: a 16-byte header, then an entry of 16 bytes per item (pmdsky-debug: item_p's item_data)
SKY_ITEM_DATA_AT = 16
SKY_ITEM_DATA = Layout("item_data (pmdsky-debug, BALANCE/item_p.bin)", 16,
                       ("buy_price", 0x0, "u16"),
                       ("sell_price", 0x2, "u16"),
                       ("category", 0x4),               # 0 / 1: thrown items (a pile)
                       ("sprite_id", 0x5),
                       ("id", 0x6, "u16"))

# struct ground_monster: the team's members' table (TEAM_TABLE, 555 of them)
SKY_GROUND_MONSTER = Layout("ground_monster (pmdsky-debug)", 68,
                            ("is_valid", 0x0),
                            ("level", 0x1, "s8"),
                            ("joined_at", 0x2),
                            ("joined_at_floor", 0x3),
                            ("id", 0x4, "u16"),
                            ("moves", 0x22, "bytes", 0x18),
                            ("name", 0x3A, "bytes", 10))

# struct game_state_values (European ROM: at 0x022A4164): the bags, the storage, Kecleon's shops, the money, the bank,
# Chansey's egg
SKY_GAME_STATE = Layout("game_state_values (pmdsky-debug)", 5044,
                        ("bag_items", 0x0, "bytes", 3 * 50 * SKY_ITEM.size),   # struct item_bag[3]: the main team's first
                        ("storage_items", 0x38A, "bytes", 4000),     # struct item_storage: 1000 ids (u16), quantities
                        ("storage_ids", 0x38A, "u16", 1000),
                        ("storage_quantities", 0x38A + 2000, "s16", 1000),
                        ("kec_shop_1_items", 0x1330, "bytes", 2 * 32),   # struct kec_shop_1[2]: 8 bulk_item each
                        ("kec_shop_2_items", 0x1374, "bytes", 2 * 16),   # struct kec_shop_2[2]: 4 bulk_item each
                        ("carry_gold", 0x1394, "u32", 3),
                        ("bank_gold", 0x13A0, "u32"),
                        ("egg_species", 0x13A4, "s16"),               # struct monster_id_16
                        ("egg_hatch_timer", 0x13A8, "u16"))

# struct bulk_item (the storage, Kecleon's shops)
SKY_BULK_ITEM = Layout("bulk_item (pmdsky-debug)", 4, ("id", 0x0, "u16"), ("quantity", 0x2, "u16"))

# a global script variable's descriptor (pmdsky-debug: struct script_var, in SCRIPT_VARS; Red's are alike)
SCRIPT_VAR = Layout("script_var (pmdsky-debug)", 16,
                    ("type", 0x0, "s16"),          # enum script_var_type: 1 a flag, 2 / 3 u8, 4 s8, 5 u16, 6 s16, 7 / 8 a word
                    ("unk2", 0x2, "s16"),
                    ("mem_offset", 0x4, "s16"),    # (u16 in the source) from SCRIPT_VALUES
                    ("bitshift", 0x6, "s16"),      # (u16 in the source) a flag's bit
                    ("n_values", 0x8, "u16"),
                    ("default_val", 0xA, "s16"),
                    ("name", 0xC, "u32"))

# (found, European ROM) the game's windows: 20 of 0xE0 bytes from WIN_LIST
SKY_WINDOW = Layout("window (found)", 0xE0,
                    ("code", 0x0, "u32"),          # what the window is (0: a free slot)
                    ("box", 0x4, "u32"),           # its place and size in tiles: x, y, w, h (a byte each)
                    ("contents", 0xC, "u32"),
                    ("shown", 0xB6),               # not 0 while it is on screen
                    ("keys", 0xB8, "u32"))         # -1 while it takes the keys (-4 under another one)

# (found, European ROM) a window's contents: a list's fields (both kinds of list), a choice menu's items and row, a
# list's title (a text id), the function that writes a list's rows / draws a page
SKY_WINDOW_CONTENTS = Layout("window contents (found)", 0x1A8,
                             ("title", 0x20, "u16"),
                             ("row", 0xC0, "u32"),          # the cursor's row (on the page; a choice menu's too)
                             ("here", 0xC4, "u32"),         # the rows on this page
                             ("per_page", 0xC8, "u32"),
                             ("page", 0xCC, "u32"),
                             ("pages", 0xD0, "u32"),
                             ("total", 0xD4, "u32"),
                             ("menu_items", 0x198, "u32"),  # a choice menu: its items (MENU_ITEM bytes each)
                             ("rows_fn", 0x198, "u32"),     # a list with pages: the function that writes its rows
                             ("draw_fn", 0x1A4, "u32"))     # a help page's / the moves list's drawing function

# (found, European ROM) a scroll box's contents (an item's or a move's "Infos")
SKY_SCROLL = Layout("scroll box contents (found)", 0x340,
                    ("title", 0x1A0, "u16"),
                    ("title_args", 0x1A8, "bytes", 0x50),   # the game's arguments: ids from +0x10, text pointers +0x38
                    ("text", 0x2E8, "u16"),
                    ("text_args", 0x2F0, "bytes", 0x50))

# (found, European ROM) the name keyboard's work (the word KB_WORK points to it)
SKY_KEYBOARD = Layout("name keyboard work (found)", 0xFC + 0x20,
                      ("ins", 0x15),          # 0 ECR, 1 INS
                      ("page", 0x16),         # 0 ABC, 1 À
                      ("key", 0x18),          # column * 6 + row
                      ("most", 0x1B),
                      ("at", 0x1C),           # the typing place
                      ("name_ptr", 0xF8, "u32"),
                      ("name", 0xFC, "bytes", 0x20))

# --- Red Rescue Team (pret/pmd-red) ------------------------------------------------------------------------------

# Dungeon (gDungeon: a block of the heap, found by its shape; 0x1CEDC bytes)
RED_DUNGEON = Layout("Dungeon (pmd-red)", 0x1CEDC,
                     ("no_action_in_progress", 0xF),
                     ("message_log_next", 0x16, "s16"),     # unk16: the log's next line to write
                     ("id", 0x644),                         # unk644.dungeonLocation (DungeonLocation: id, floor)
                     ("floor", 0x645),
                     ("seed_floor", 0x64D),                 # unk644.dungeonSeed's floor (a rescue's floor)
                     ("can_recruit", 0x658),                # unk644.canRecruit
                     ("has_inventory", 0x65B),              # unk644.hasInventory (the toolbox)
                     ("mission_kind", 0x678),               # unk644.missionKind: 0 the story, 1 a rescue, 2 jobs
                     ("fixed_room_number", 0x3A14, "s16"),
                     ("tiles", 0x3A18, "bytes", 0x18 * 56 * 32),   # Tile[32][56]
                     ("weather", 0xE264),                   # Weather.weather
                     ("tile_pointers", 0xE8C0, "u32", 56 * 32),
                     ("team_pokemon", 0x1357C, "u32", 4),
                     ("active_pokemon", 0x135CC, "u32", 20),
                     ("items", 0x1361C, "u32", 64),
                     ("traps", 0x1371C, "u32", 64),
                     ("message_log", 0x1C070, "bytes", 20 * 0x40),   # messageLogStrings (European ROM's place)
                     ("exit_summary", 0x1CE98, "bytes", 0x30))      # DungeonExitSummary: "The Last Outing"

# Entity (Pokémon, items, traps)
RED_ENTITY = Layout("Entity (pmd-red)", 0x74,
                    ("type", 0x0, "u32"),
                    ("x", 0x4, "s16"),          # pos (DungeonPos)
                    ("y", 0x6, "s16"),
                    ("is_visible", 0x20),
                    ("info", 0x70, "u32"))      # axObj.info: the EntityInfo / Item / Trap

# Item (4 bytes in Red)
RED_ITEM = Layout("Item (pmd-red)", 4,
                  ("flags", 0x0),               # 1 exists, 2 a shop's, 8 sticky, 0x10 set
                  ("quantity", 0x1),
                  ("id", 0x2))

# Move
RED_MOVE = Layout("Move (pmd-red)", 8,
                  ("flags", 0x0),               # moveFlags: 1 exists, 2 linked to the one before, 4 the partner uses
                  #                               it, 8 set, 0x10 the last used, 0x20 sealed
                  ("flags2", 0x1),              # moveFlags2
                  ("id", 0x2, "u16"),
                  ("pp", 0x4),
                  ("ginseng", 0x5))

# EntityInfo (a Pokémon's data in a dungeon)
RED_MONSTER = Layout("EntityInfo (pmd-red)", 0x208,
                     ("flags", 0x0, "u16"),
                     ("id", 0x2, "u16"),                  # (s16 in the source)
                     ("is_not_team_member", 0x6),
                     ("is_team_leader", 0x7),
                     ("level", 0x9),
                     ("team_index", 0xA),
                     ("hp", 0xE, "s16"),
                     ("max_hp_stat", 0x10, "s16"),
                     ("action_use_index", 0x48),          # action.actionParameters[0].actionUseIndex (an item's place)
                     ("held_item", 0x60, "bytes", RED_ITEM.size),
                     ("sleep", 0xA8),                     # sleepClassStatus.status
                     ("burn", 0xAC),                      # burnClassStatus.status
                     ("cringe", 0xBC),                    # cringeClassStatus.status (5 Taunt, 6 Encore)
                     ("moves", 0x118, "bytes", 4 * RED_MOVE.size),
                     ("struggle_move_flags", 0x138),
                     ("belly", 0x13C, "s16"),             # FixedPoint: the whole part, then the fraction (u16)
                     ("belly_fraction", 0x13E, "u16"),
                     ("max_belly", 0x140, "s16"),
                     ("max_belly_fraction", 0x142, "u16"))

# Tile (0x18 bytes in Red)
RED_TILE = Layout("Tile (pmd-red)", 0x18,
                  ("terrain_flags", 0x0, "u16"),
                  ("spawn_or_visibility_flags", 0x4, "u16"),
                  ("room", 0x9),
                  ("monster", 0x10, "u32"),
                  ("object", 0x14, "u32"))

# MoveDataEntry (the ROM's moves' table, found by known PP)
RED_MOVE_DATA = Layout("MoveDataEntry (pmd-red)", 0x24,
                       ("name", 0x0, "u32"),
                       ("base_power", 0x4, "s16"),
                       ("type", 0x6),
                       ("category", 0x7),
                       ("targeting_flags", 0x8, "u16"),   # target bits 0-3, range 4-7 (as Sky's)
                       ("ai_targeting_flags", 0xA, "u16"),
                       ("base_pp", 0xC),
                       ("hits", 0x11),
                       ("damages", 0x18),                 # (found) 0: not usable under Taunt
                       ("range_text", 0x19))              # (found) the "Range" text: MI_RANGE + it

# ItemDataEntry (the ROM's items' table, ITEM_DATA)
RED_ITEM_DATA = Layout("ItemDataEntry (pmd-red)", 0x20,
                       ("name", 0x0, "u32"),
                       ("buy_price", 0x4, "u32"),
                       ("sell_price", 0x8, "u32"),
                       ("category", 0xC),                 # 0 / 1 thrown items, 5 a TM
                       ("icon", 0xD),
                       ("description", 0x10, "u32"),
                       ("ai_flags", 0x14, "u8", 3),
                       ("move_id", 0x18, "s16"),
                       ("order", 0x1A),
                       ("palette", 0x1D),
                       ("action_type", 0x1E))             # the item's verb (DM_VERBS)

# BulkItem (Kecleon's goods and wares; 4 bytes in Red)
RED_BULK_ITEM = Layout("BulkItem (pmd-red)", 4, ("id", 0x0), ("quantity", 0x1))

# TeamInventory (European ROM: at 0x0203AA20); the team's name follows it
RED_TEAM_INVENTORY = Layout("TeamInventory (pmd-red)", 0x268,
                            ("team_items", 0x0, "bytes", 20 * RED_ITEM.size),
                            ("team_storage", 0x50, "u16", 240),   # a count per item id
                            ("kecleon_shop_items", 0x230, "bytes", 8 * RED_BULK_ITEM.size),
                            ("kecleon_ware_items", 0x250, "bytes", 4 * RED_BULK_ITEM.size),
                            ("team_money", 0x260, "u32"),         # (s32 in the source)
                            ("team_savings", 0x264, "u32"))       # (s32 in the source)

# PokemonStruct1: a recruited Pokémon (RECRUITS points to them; 413 slots, by Friend Area)
RED_RECRUIT = Layout("PokemonStruct1 (pmd-red)", 0x58,
                     ("flags", 0x0, "u16"),             # bit 0 used
                     ("is_team_leader", 0x2),
                     ("level", 0x3),
                     ("dungeon_location", 0x4),         # where it joined (FA_PARTNER: the partner)
                     ("species_num", 0x8, "s16"),
                     ("name", 0x4C, "bytes", 10))

# PokemonStruct2: the dungeon's copy of the team (after the recruits: RECRUITS + 413 recruits)
RED_TEAM_MEMBER = Layout("PokemonStruct2 (pmd-red)", 0x64,
                         ("flags", 0x0, "u16"),         # bit 0 used
                         ("is_team_leader", 0x2),
                         ("level", 0x3),
                         ("species_num", 0xE, "s16"),
                         ("exp", 0x18, "u32"),
                         ("name", 0x58, "bytes", 10))   # the nickname, or the species' name

# WonderMail: a mission of the Bulletin Board (MISSIONS) or the Job List (JOBS), 8 each
RED_MISSION = Layout("WonderMail (pmd-red)", 0x14,
                     ("mail_type", 0x0),                # (the Job List: its state; 0, 5, 7 not shown)
                     ("mission_type", 0x1),             # 0 help, 1 find, 2 escort, 3 find an item, 4 deliver one
                     ("special", 0x2),                  # 1..3 Mankey's, Smeargle's, Medicham's; 4 a text in RAM; 5 / 6
                     #                                    items; 7 a child, 8 a friend, 9 a love
                     ("dungeon", 0x4),                  # dungeonSeed.location (DungeonLocation)
                     ("floor", 0x5),
                     ("seed", 0x8, "u32"),
                     ("client_species", 0xC, "s16"),
                     ("target_species", 0xE, "s16"),
                     ("target_item", 0x10),
                     ("reward_type", 0x11),
                     ("item_reward", 0x12),
                     ("friend_area_reward", 0x13))

# DungeonExitSummary: "The Last Outing" (the dungeon's exit_summary)
RED_EXIT_SUMMARY = Layout("DungeonExitSummary (pmd-red)", 0x30,
                          ("buffer1", 0x0, "bytes", 10),      # who beat the leader
                          ("buffer2", 0xA, "bytes", 10),      # the leader
                          ("exit_reason", 0x14, "s16"),       # a move id up to 0x1F3, else LO_CAUSES' entry + 0x1F4
                          ("dungeon", 0x18),                  # dungeonLocation
                          ("held_flags", 0x1C),               # heldItem (Item)
                          ("held_quantity", 0x1D),
                          ("held_id", 0x1E),
                          ("exp", 0x20, "u32"),
                          ("max_hp_stat", 0x24, "s16"),
                          ("atk", 0x26), ("sp_atk", 0x27), ("def", 0x28), ("sp_def", 0x29),
                          ("level", 0x2A),
                          ("att_boost", 0x2B), ("sp_att_boost", 0x2C), ("def_boost", 0x2D), ("sp_def_boost", 0x2E))

# MessageLogString: a line of the dungeon's message log (20 from Dungeon.message_log, a ring)
RED_LOG_LINE = Layout("MessageLogString (pmd-red)", 0x40,
                      ("used", 0x0),            # unk0
                      ("first_line", 0x1),      # unk1: the first line of a message
                      ("str", 0x3, "bytes", 0x3D))

# MenuInputStruct: a list's cursor (the dungeon's DM_MENU, the lists' blocks)
RED_MENU_INPUT = Layout("MenuInputStruct (pmd-red)", 0x44,
                        ("window_id", 0x0, "u32"),
                        ("menu_index", 0x18, "u16"),          # the cursor's row on the page
                        ("curr_page_entries", 0x1A, "u16"),
                        ("entries_per_page", 0x1C, "u16"),
                        ("curr_page", 0x1E, "u16"),
                        ("pages_count", 0x20, "u16"),
                        ("total_entries_count", 0x22, "u16"))

# WindowTemplate: the game's 4 windows (WINDOWS)
RED_WINDOW = Layout("WindowTemplate (pmd-red)", 0x18,
                    ("type", 0x4, "u32"),
                    ("x", 0x8, "u16"),          # pos (DungeonPos)
                    ("y", 0xA, "u16"),
                    ("width", 0xC, "u16"),
                    ("height", 0xE, "u16"))

# a choice menu's item (European ROM: 12 bytes; the question's at Q_ITEMS, the menus')
RED_MENU_ITEM = Layout("MenuItem (pmd-red; 12 bytes in the European ROM)", 12,
                       ("text", 0x0, "u32"),          # Q_BY_ID: the string id below
                       ("menu_action", 0x4, "u32"),
                       ("string_id", 0x8, "u32"))

# (found) a Pokémon's Summary: the game's data the pages are drawn from (the ground's and the dungeon's alike)
RED_SUMMARY = Layout("Summary data (found)", 0x70,
                     ("species", 0x0, "s16"),
                     ("types", 0x1A, "u8", 2),            # string ids at SUM_TYPE
                     ("abilities", 0x1C, "u8", 2),        # SUM_ABILITY
                     ("joined_at", 0x20),                 # SUM_PLACE
                     ("held_flags", 0x24),                # bit 0 held
                     ("held_id", 0x26),
                     ("hp", 0x28, "u32"),
                     ("max_hp", 0x2C, "u32"),
                     ("level", 0x30, "u32"),
                     ("exp", 0x34, "u32"),
                     ("stats", 0x38, "u8", 4),            # Attack, Sp. Atk., Defense, Sp. Def.
                     ("is_leader", 0x3C),                 # (else Tactics)
                     ("stat_boosts", 0x3D, "u8", 4),      # the held item's
                     ("iq", 0x42, "s16"),
                     ("iq_first", 0x44, "s16"),           # the IQ page's first row + 1
                     ("iq_skills_on", 0x54, "u24"),       # a bit per skill
                     ("tactic", 0x58),                    # SUM_TACTIC
                     ("status_first", 0x5A, "s16"),       # the Status page's first row + 1
                     ("statuses", 0x5C, "u8", 12))        # SUM_STATUS

# (found) the ground's Summary work (the word SUMMARY points to it)
RED_SUMMARY_WORK = Layout("Summary work (found)", 0xEC + 4 * 0x18,
                          ("input", 0x0, "bytes", RED_MENU_INPUT.size),   # the pages: curr_page, pages_count
                          ("kinds", 0x34, "u32", 5),          # each page's kind (SUM_TITLES)
                          ("recruit", 0x48, "s16"),
                          ("data", 0x4C, "bytes", RED_SUMMARY.size),
                          ("window", 0xE4, "u32"),
                          ("templates", 0xEC, "bytes", 4 * RED_WINDOW.size))

# GroundLives / GroundObject: the actors and the objects outside a dungeon (their box in 1/256 pixels)
RED_GROUND_LIVE = Layout("GroundLives (pmd-red)", 0x1F0,
                         ("id", 0x2, "s16"),            # -1: free
                         ("script_state", 0x5C, "s16"),  # (found) -1 while the player is free
                         ("flags", 0x11C, "u32"),        # bit 0 the player, bit 2 blocks the player
                         ("kind", 0x120, "u32"),         # (found) 1 the player
                         ("box", 0x144, "s32", 4))
RED_GROUND_OBJECT = Layout("GroundObject (pmd-red)", 0x1C4,
                           ("id", 0x6, "s16"),            # -1: free
                           ("flags", 0x11C, "u32"),
                           ("kind", 0x100, "u32"),
                           ("box", 0x124, "s32", 4))

# GroundEvent: the ground's events (exits, the story's triggers)
RED_GROUND_EVENT = Layout("GroundEvent (pmd-red)", 0x20,
                          ("unk0", 0x0, "s16"),
                          ("id", 0x2, "s16"),            # -1: free
                          ("unk4", 0x4, "s32"),
                          ("flags", 0x8, "u32"),         # 0x40: runs when the player walks into it
                          ("box", 0xC, "s32", 4),
                          ("script", 0x1C, "u32"))

# ScriptCommand (0x18 bytes in the European ROM)
RED_SCRIPT_COMMAND = Layout("ScriptCommand (pmd-red; 0x18 bytes in the European ROM)", 0x18,
                            ("op", 0x0),
                            ("arg_byte", 0x1),
                            ("arg_short", 0x2, "s16"),
                            ("arg1", 0x4, "s32"),
                            ("arg2", 0x8, "s32"),
                            ("arg_ptr", 0xC, "u32"))

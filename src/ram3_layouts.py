"""Gen 3 memory structures as data (layout.Layout): the structs of pret's pokeemerald / pokefirered / pokeruby the
reader decodes, with their field names. The same offsets in the three families unless a dict by family (game3: "rs",
"emerald", "frlg") gives each its own. A field's kind is how the reader reads it: pret's own type, except where noted
(a width the code reads unsigned, PartyMenu's slotId). Structures the reader only partly reads are declared up to
their last field read ("head" in the name), the others at pret's full size."""

from layout import Layout

# Pokémon --------------------------------------------------------------------------------------------------------------
# struct BoxPokemon (include/pokemon.h, 80 bytes): the 48-byte `secure` part is encrypted (personality ^ otId, word by
# word) and holds the four substructures, 12 bytes each, ordered by personality % 24 (ram3_base.ORDERS)
BOX_POKEMON = Layout(
    "struct BoxPokemon (pokeemerald include/pokemon.h)", 80,
    ("personality", 0x00, "u32"), ("otId", 0x04, "u32"), ("nickname", 0x08, "bytes", 10), ("language", 0x12),
    # bit 0 isBadEgg, bit 1 hasSpecies, bit 2 isEgg (bit 3 blockBoxRS, bits 4-7 daycareXP)
    ("flags", 0x13), ("otName", 0x14, "bytes", 7), ("markings", 0x1B), ("checksum", 0x1C, "u16"),
    ("unknown", 0x1E, "u16"), ("secure", 0x20, "bytes", 48))
# struct Pokemon (100 bytes): a BoxPokemon, then the party-only part (in clear)
POKEMON = Layout(
    "struct Pokemon (pokeemerald include/pokemon.h)", 100,
    *((n, f.offset, f.kind, f.count) for n, f in BOX_POKEMON.fields.items()),
    ("status", 0x50, "u32"), ("level", 0x54), ("mail", 0x55), ("hp", 0x56, "u16"), ("maxHP", 0x58, "u16"),
    ("attack", 0x5A, "u16"), ("defense", 0x5C, "u16"), ("speed", 0x5E, "u16"), ("spAttack", 0x60, "u16"),
    ("spDefense", 0x62, "u16"))
# the substructures (PokemonSubstruct0..3), decoded from the decrypted `secure` bytes
SUBSTRUCT_GROWTH = Layout(
    "struct PokemonSubstruct0 (growth)", 12,
    ("species", 0, "u16"), ("heldItem", 2, "u16"), ("experience", 4, "u32"), ("ppBonuses", 8), ("friendship", 9),
    ("filler", 10, "u16"))
SUBSTRUCT_ATTACKS = Layout(
    "struct PokemonSubstruct1 (attacks)", 12,
    ("moves", 0, "u16", 4), ("pp", 8, "u8", 4))
SUBSTRUCT_EVS = Layout(
    "struct PokemonSubstruct2 (EVs, condition)", 12,
    # hpEV, attackEV, defenseEV, speedEV, spAttackEV, spDefenseEV
    ("evs", 0, "u8", 6), ("cool", 6), ("beauty", 7), ("cute", 8), ("smart", 9), ("tough", 10), ("sheen", 11))
SUBSTRUCT_MISC = Layout(
    "struct PokemonSubstruct3 (misc)", 12,
    ("pokerus", 0), ("metLocation", 1), ("origin", 2, "u16"),
    # the IV word: hpIV:5 .. spDefenseIV:5 (bits 0-29), isEgg (bit 30), abilityNum (bit 31)
    ("ivs", 4, "u32"), ("ribbons", 8, "u32"))
SUBSTRUCTS = {"G": SUBSTRUCT_GROWTH, "A": SUBSTRUCT_ATTACKS, "E": SUBSTRUCT_EVS, "M": SUBSTRUCT_MISC}

# struct BattlePokemon (include/pokemon.h, 0x58 bytes): gBattleMons[4], the battlers' decrypted copies
BATTLE_POKEMON = Layout(
    "struct BattlePokemon (pokeemerald include/pokemon.h)", 0x58,
    ("species", 0x00, "u16"), ("attack", 0x02, "u16"), ("defense", 0x04, "u16"), ("speed", 0x06, "u16"),
    ("spAttack", 0x08, "u16"), ("spDefense", 0x0A, "u16"), ("moves", 0x0C, "u16", 4),
    ("ivs", 0x14, "u32"),   # (hpIV:5 .. spDefenseIV:5, isEgg:1, abilityNum:1)
    ("statStages", 0x18, "s8", 8), ("ability", 0x20), ("type1", 0x21), ("type2", 0x22), ("unknown", 0x23),
    ("pp", 0x24, "u8", 4), ("hp", 0x28, "u16"), ("level", 0x2A), ("friendship", 0x2B), ("maxHP", 0x2C, "u16"),
    ("item", 0x2E, "u16"), ("nickname", 0x30, "bytes", 11), ("ppBonuses", 0x3B), ("otName", 0x3C, "bytes", 8),
    ("experience", 0x44, "u32"), ("personality", 0x48, "u32"), ("status1", 0x4C, "u32"), ("status2", 0x50, "u32"),
    ("otId", 0x54, "u32"))

# struct BattleBarInfo (include/battle.h): gBattleSpritesDataPtr->battleBars[battler] (Ruby / Sapphire: RS_BATTLE_BARS),
# the bar of a battler's health box: the HP bar's or, for the player's, the EXP bar's, whichever moved last
BATTLE_BAR_INFO = Layout(
    "struct BattleBarInfo (pokeemerald include/battle.h)", 0x14,
    ("healthboxSpriteId", 0x00), ("maxValue", 0x04, "s32"), ("oldValue", 0x08, "s32"), ("receivedValue", 0x0C, "s32"),
    ("currValue", 0x10, "s32"))   # (-32768 set, not started; 0 done; else the value drawn: reader.gauge_hp)
BATTLE_BARS_AT = 0x0C             # gBattleSpritesDataPtr->battleBars (battlerData, healthBoxesData, animationData first)
RS_BATTLE_BARS = 0x02017850       # pokeruby's gSharedMem + 0x17850: the same four structures

# the Pokédex's entries in the ROM -------------------------------------------------------------------------------------
# gPokedexEntries: a struct PokedexEntry per national number (entry 0 unused), read up to the text pointers. Emerald
# (pokeemerald include/pokedex.h): one description, 0x20 bytes an entry; Ruby / Sapphire (pokeruby: descriptionPage1,
# descriptionPage2) and FireRed / LeafGreen (pokefirered: description, unusedDescription): two, 0x24 bytes. Then the
# size page's scales and offsets (not read).
POKEDEX_ENTRY_HEAD = Layout(
    "struct PokedexEntry (pokeemerald / pokeruby / pokefirered include/pokedex.h), head", 0x18,
    ("categoryName", 0x00, "bytes", 12),   # the category's word, EOS-ended when shorter ("SEED")
    ("height", 0x0C, "u16"),               # decimetres
    ("weight", 0x0E, "u16"),               # hectograms
    ("description", 0x10, "u32"),          # the text's ROM address (GBA_ROM + its file offset); R/S: the first page
    ("description2", 0x14, "u32"))         # R/S: the second page; FR/LG: unused; Emerald: not a pointer
POKEDEX_ENTRY_SIZES = (0x20,   # Emerald
                       0x24)   # Ruby / Sapphire, FireRed / LeafGreen


# the save blocks ------------------------------------------------------------------------------------------------------
# struct SaveBlock1's head (include/global.h): the player's position and the map's location (struct WarpData); the
# rest (money, bag, flags, vars...) moves by family: ram3_base.LAYOUT
SAVE_BLOCK1_HEAD = Layout(
    "struct SaveBlock1 (head: pos, location)", 0x0C,
    ("posX", 0x00, "s16"), ("posY", 0x02, "s16"),
    # location (struct WarpData): mapGroup, mapNum s8 (read unsigned), warpId, x, y
    ("mapGroup", 0x04), ("mapNum", 0x05), ("warpId", 0x06), ("x", 0x08, "s16"), ("y", 0x0A, "s16"))
# struct SaveBlock2's head (include/global.h): the same in R/S, Emerald and FR/LG up to the Pokédex's flags
SAVE_BLOCK2_HEAD = Layout(
    "struct SaveBlock2 (head: player, play time, options, pokedex)", 0x90,
    ("playerName", 0x00, "bytes", 8), ("playerGender", 0x08), ("specialSaveWarpFlags", 0x09),
    ("playerTrainerId", 0x0A, "bytes", 4), ("playTimeHours", 0x0E, "u16"), ("playTimeMinutes", 0x10),
    ("playTimeSeconds", 0x11), ("playTimeVBlanks", 0x12), ("optionsButtonMode", 0x13),
    # options bits: optionsTextSpeed 0-2, optionsWindowFrameType 3-7, optionsSound 8, optionsBattleStyle 9,
    # optionsBattleSceneOff 10, regionMapZoom 11
    ("options", 0x14, "u16"),
    # struct Pokedex at +0x18: order, mode, nationalMagic, unknown2, unownPersonality, spindaPersonality, unknown3,
    # owned[52], seen[52]
    ("pokedexOrder", 0x18), ("pokedexMode", 0x19), ("nationalMagic", 0x1A), ("unknown2", 0x1B),
    ("unownPersonality", 0x1C, "u32"), ("spindaPersonality", 0x20, "u32"), ("unknown3", 0x24, "u32"),
    ("owned", 0x28, "bytes", 52), ("seen", 0x5C, "bytes", 52))
# struct Roamer (include/global.h, the same in the three families): SaveBlock1's roaming legendary, at
# ram3_base.LAYOUT's "roamer". ivs: as MON_DATA_IVS (5 bits each: HP, attack, defence, speed, sp. attack, sp. defence);
# status: the low byte of status1 only; active: cleared once caught or knocked out (SetRoamerInactive)
ROAMER = Layout(
    "struct Roamer", 0x1C,
    ("ivs", 0x00, "u32"), ("personality", 0x04, "u32"), ("species", 0x08, "u16"), ("hp", 0x0A, "u16"),
    ("level", 0x0C), ("status", 0x0D), ("cool", 0x0E), ("beauty", 0x0F), ("cute", 0x10), ("smart", 0x11),
    ("tough", 0x12), ("active", 0x13))
# struct ItemSlot (4 bytes): the bag's pockets, the PC's items; the quantity XOR the save's key (E / FRLG bag)
ITEM_SLOT = Layout("struct ItemSlot", 4, ("itemId", 0, "u16"), ("quantity", 2, "u16"))
# struct BagPocket (gBagPockets[], 8 bytes)
BAG_POCKET = Layout("struct BagPocket", 8, ("itemSlots", 0, "u32"), ("capacity", 4))
# the bag screen's state: Emerald struct BagPosition (gBagPosition), FRLG struct BagStruct (gBagMenuState)
BAG_POSITION = {
    "emerald": Layout(
        "struct BagPosition (pokeemerald)", 0x1C,
        ("exitCallback", 0x00, "u32"), ("location", 0x04), ("pocket", 0x05), ("pocketSwitchArrowPos", 0x06, "u16"),
        ("cursorPosition", 0x08, "u16", 5), ("scrollPosition", 0x12, "u16", 5)),
    "frlg": Layout(
        "struct BagStruct (pokefirered)", 0x14,
        ("bagCallback", 0x00, "u32"), ("location", 0x04), ("bagOpen", 0x05), ("pocket", 0x06, "u16"),
        ("itemsAbove", 0x08, "u16", 3), ("cursorPos", 0x0E, "u16", 3))}
# Ruby / Sapphire: gBagPocketScrollStates[5] (struct PocketScrollState)
RS_POCKET_SCROLL_STATE = Layout(
    "struct PocketScrollState (pokeruby)", 4, ("cursorPos", 0), ("scrollTop", 1), ("numSlots", 2), ("cursorMax", 3))
# struct BerryTree (SaveBlock1 berryTrees[128], 8 bytes; R/S/E)
BERRY_TREE = Layout(
    "struct BerryTree", 8,
    ("berry", 0), ("stage", 1),   # (stage:7, stopGrowth:1)
    ("minutesUntilNextStage", 2, "u16"), ("berryYield", 4),
    ("watered", 5))   # (regrowthCount:4, watered1..4: bits 4-7)
# struct Mail (SaveBlock1 mail[16], 36 bytes)
MAIL = Layout(
    "struct Mail", 36,
    ("words", 0x00, "u16", 9), ("playerName", 0x12, "bytes", 8), ("trainerId", 0x1A, "bytes", 4),
    ("species", 0x1E, "u16"), ("itemId", 0x20, "u16"))
# struct PokemonStorage (Emerald / FRLG behind gPokemonStoragePtr, R/S gPokemonStorage): BoxPokemon boxes[14][30]
POKEMON_STORAGE = Layout(
    "struct PokemonStorage", 0x83D0,
    ("currentBox", 0), ("boxes", 4, "bytes", 14 * 30 * 80), ("boxNames", 0x8344, "bytes", 14 * 9),
    ("boxWallpapers", 0x83C2, "bytes", 14))

# the field ------------------------------------------------------------------------------------------------------------
# struct ObjectEvent (include/global.fieldmap.h, 0x24 bytes): gObjectEvents[16]
OBJECT_EVENT = Layout(
    "struct ObjectEvent (pokeemerald include/global.fieldmap.h)", 0x24,
    ("flags", 0x00, "u32"),   # (bit 0 active, singleMovementActive, triggerGroundEffectsOnMove, ...)
    ("spriteId", 0x04), ("graphicsId", 0x05), ("movementType", 0x06), ("trainerType", 0x07), ("localId", 0x08),
    ("mapNum", 0x09), ("mapGroup", 0x0A),
    ("elevation", 0x0B),   # (currentElevation:4, previousElevation:4)
    ("initialCoordsX", 0x0C, "s16"), ("initialCoordsY", 0x0E, "s16"),
    ("currentCoordsX", 0x10, "s16"), ("currentCoordsY", 0x12, "s16"),
    ("previousCoordsX", 0x14, "s16"), ("previousCoordsY", 0x16, "s16"),
    ("direction", 0x18),   # (facingDirection:4, movementDirection:4)
    ("range", 0x19), ("fieldEffectSpriteId", 0x1A), ("warpArrowSpriteId", 0x1B), ("movementActionId", 0x1C),
    ("trainerRange_berryTreeId", 0x1D), ("currentMetatileBehavior", 0x1E), ("previousMetatileBehavior", 0x1F),
    ("previousMovementDirection", 0x20), ("directionSequenceIndex", 0x21), ("playerCopyableMovement", 0x22))
# struct ObjectEventTemplate (24 bytes): a map's object templates (MapEvents.objectEvents, Emerald's Battle Pyramid
# floor: SaveBlock1's copy)
OBJECT_EVENT_TEMPLATE = Layout(
    "struct ObjectEventTemplate (pokeemerald include/global.fieldmap.h)", 24,
    ("localId", 0x00), ("graphicsId", 0x01), ("kind", 0x02), ("x", 0x04, "s16"), ("y", 0x06, "s16"),
    ("elevation", 0x08), ("movementType", 0x09), ("movementRange", 0x0A), ("trainerType", 0x0C, "u16"),
    ("trainerRange_berryTreeId", 0x0E, "u16"), ("script", 0x10, "u32"), ("flagId", 0x14, "u16"))
# struct WarpEvent (8 bytes)
WARP_EVENT = Layout(
    "struct WarpEvent", 8,
    ("x", 0, "s16"), ("y", 2, "s16"), ("elevation", 4), ("warpId", 5), ("mapNum", 6), ("mapGroup", 7))
# struct MapEvents (MapHeader.events)
MAP_EVENTS = Layout(
    "struct MapEvents", 0x14,
    ("objectEventCount", 0x00), ("warpCount", 0x01), ("coordEventCount", 0x02), ("bgEventCount", 0x03),
    ("objectEvents", 0x04, "u32"), ("warps", 0x08, "u32"), ("coordEvents", 0x0C, "u32"), ("bgEvents", 0x10, "u32"))
# struct MapHeader (gMapHeader, 0x1C bytes)
MAP_HEADER = Layout(
    "struct MapHeader", 0x1C,
    ("mapLayout", 0x00, "u32"), ("events", 0x04, "u32"), ("mapScripts", 0x08, "u32"), ("connections", 0x0C, "u32"),
    ("music", 0x10, "u16"), ("mapLayoutId", 0x12, "u16"), ("regionMapSectionId", 0x14), ("cave", 0x15),
    ("weather", 0x16), ("mapType", 0x17))
# struct MapLayout (its common part; FRLG adds borderWidth / borderHeight +0x18): width / height s32, read unsigned
MAP_LAYOUT = Layout(
    "struct MapLayout", 0x18,
    ("width", 0x00, "u32"), ("height", 0x04, "u32"), ("border", 0x08, "u32"), ("map", 0x0C, "u32"),
    ("primaryTileset", 0x10, "u32"), ("secondaryTileset", 0x14, "u32"))
# the runtime map (gBackupMapLayout, FRLG VMap: struct BackupMapLayout): width / height s32, read unsigned
BACKUP_MAP_LAYOUT = Layout(
    "struct BackupMapLayout", 12, ("width", 0, "u32"), ("height", 4, "u32"), ("map", 8, "u32"))
# struct Tileset: the metatiles' attributes' pointer moves (FRLG has its callback before it)
_TILESET_HOENN = Layout(
    "struct Tileset (pokeemerald / pokeruby)", 0x18,
    ("isCompressed", 0), ("isSecondary", 1), ("tiles", 4, "u32"), ("palettes", 8, "u32"), ("metatiles", 0xC, "u32"),
    ("metatileAttributes", 0x10, "u32"), ("callback", 0x14, "u32"))
TILESET = {
    "rs": _TILESET_HOENN, "emerald": _TILESET_HOENN,
    "frlg": Layout(
        "struct Tileset (pokefirered)", 0x18,
        ("isCompressed", 0), ("isSecondary", 1), ("tiles", 4, "u32"), ("palettes", 8, "u32"), ("metatiles", 0xC, "u32"),
        ("callback", 0x10, "u32"), ("metatileAttributes", 0x14, "u32"))}
# struct MapConnections {count, connections} and struct MapConnection (12 bytes)
MAP_CONNECTIONS = Layout("struct MapConnections", 8, ("count", 0, "u32"), ("connections", 4, "u32"))
MAP_CONNECTION = Layout(
    "struct MapConnection", 12, ("direction", 0), ("offset", 4, "s32"), ("mapGroup", 8), ("mapNum", 9))
# struct PlayerAvatar's head (gPlayerAvatar; the same first bytes in the three families)
PLAYER_AVATAR = Layout(
    "struct PlayerAvatar (head)", 8,
    # flags: 1 on foot, 2 Mach Bike (FRLG's bike), 4 Acro Bike, 8 surfing, 0x10 underwater
    ("flags", 0), ("transitionFlags", 1), ("runningState", 2), ("tileTransitionState", 3), ("spriteId", 4),
    ("objectEventId", 5), ("preventStep", 6), ("gender", 7))
# struct ObjectEventGraphicsInfo's head (ROM)
OBJECT_EVENT_GRAPHICS_INFO = Layout(
    "struct ObjectEventGraphicsInfo (head)", 0x20,
    ("tileTag", 0x00, "u16"), ("paletteTag", 0x02, "u16"), ("reflectionPaletteTag", 0x04, "u16"),
    ("size", 0x06, "u16"), ("width", 0x08, "s16"), ("height", 0x0A, "s16"),
    ("anims", 0x18, "u32"), ("images", 0x1C, "u32"))

# tasks, text and menus ------------------------------------------------------------------------------------------------
# struct Task (gTasks[16], 0x28 bytes)
TASK = Layout(
    "struct Task", 0x28,
    ("func", 0x00, "u32"), ("isActive", 0x04), ("prev", 0x05), ("next", 0x06), ("priority", 0x07),
    ("data", 0x08, "s16", 16))
# struct TextPrinter (Emerald / FRLG sTextPrinters[32], 0x24 bytes): its template (currentChar, windowId, ...), then
# its state
TEXT_PRINTER = Layout(
    "struct TextPrinter", 0x24,
    ("currentChar", 0x00, "u32"), ("windowId", 0x04), ("fontId", 0x05), ("x", 0x06), ("y", 0x07),
    ("currentX", 0x08), ("currentY", 0x09), ("letterSpacing", 0x0A), ("lineSpacing", 0x0B),
    ("callback", 0x10, "u32"), ("subStructFields", 0x14, "bytes", 7), ("active", 0x1B), ("state", 0x1C),
    ("textSpeed", 0x1D), ("delayCounter", 0x1E), ("scrollDistance", 0x1F), ("minLetterSpacing", 0x20),
    ("japanese", 0x21))
# struct Window (Emerald / FRLG gWindows[32], 12 bytes): its WindowTemplate, then tileData
WINDOW = Layout(
    "struct Window", 12,
    ("bg", 0), ("tilemapLeft", 1), ("tilemapTop", 2), ("width", 3), ("height", 4), ("paletteNum", 5),
    ("baseBlock", 6, "u16"), ("tileData", 8, "u32"))
# struct Menu (Emerald / FRLG sMenu)
MENU = Layout(
    "struct Menu", 0x0C,
    ("left", 0), ("top", 1), ("cursorPos", 2, "s8"), ("minCursorPos", 3, "s8"), ("maxCursorPos", 4, "s8"),
    ("windowId", 5), ("fontId", 6), ("optionWidth", 7), ("optionHeight", 8), ("columns", 9), ("rows", 0xA),
    ("APressMuted", 0xB))
# Ruby / Sapphire: struct Menu (gMenu, its head) and struct Window (the field message box, the menu window, ...)
RS_MENU = Layout(
    "struct Menu (pokeruby, head)", 7,
    ("left", 0), ("top", 1), ("cursorPos", 2, "s8"), ("minCursorPos", 3, "s8"), ("maxCursorPos", 4, "s8"),
    ("width", 5), ("height", 6))
RS_WINDOW = Layout(
    "struct Window (pokeruby)", 0x30,
    ("textMode", 0x00), ("fontNum", 0x01), ("language", 0x02), ("foregroundColor", 0x03), ("backgroundColor", 0x04),
    ("shadowColor", 0x05), ("paletteNum", 0x06), ("tilemapLeft", 0x07), ("tilemapTop", 0x08), ("width", 0x09),
    ("height", 0x0A), ("delayCounter", 0x0D), ("spacing", 0x0E), ("cursorX", 0x10), ("cursorY", 0x11),
    ("left", 0x12, "u16"), ("top", 0x14, "u16"), ("state", 0x16, "u16"), ("downArrowCounter", 0x18, "u16"),
    ("tileDataStartOffset", 0x1A, "u16"), ("tileDataOffset", 0x1C, "u16"), ("textIndex", 0x1E, "u16"),
    ("text", 0x20, "u32"), ("tileData", 0x24, "u32"), ("tilemap", 0x28, "u32"), ("template", 0x2C, "u32"))
# struct ListMenu (Emerald / FRLG: ListMenuInit's task keeps it in its data): its ListMenuTemplate, then the cursor
LIST_MENU = Layout(
    "struct ListMenu", 0x20,
    ("items", 0x00, "u32"), ("moveCursorFunc", 0x04, "u32"), ("itemPrintFunc", 0x08, "u32"),
    ("totalItems", 0x0C, "u16"), ("maxShowed", 0x0E, "u16"), ("windowId", 0x10), ("header_X", 0x11),
    ("item_X", 0x12), ("cursor_X", 0x13), ("scrollOffset", 0x18, "u16"), ("selectedRow", 0x1A, "u16"),
    ("taskId", 0x1E))
# struct ListMenuItem (8 bytes)
LIST_MENU_ITEM = Layout("struct ListMenuItem", 8, ("name", 0, "u32"), ("id", 4, "s32"))
# Ruby / Sapphire: struct MartInfo's head (gMartInfo)
RS_MART_INFO = Layout(
    "struct MartInfo (pokeruby, head)", 0x0D,
    ("callback", 0x00, "u32"), ("itemList", 0x04, "u32"), ("itemCount", 0x08), ("cursor", 0x09), ("numChoices", 0x0A),
    ("choicesAbove", 0x0B), ("martType", 0x0C))
# struct Sprite (gSprites[64], 0x44 bytes)
SPRITE = Layout(
    "struct Sprite", 0x44,
    ("oam", 0x00, "bytes", 8), ("anims", 0x08, "u32"), ("images", 0x0C, "u32"), ("affineAnims", 0x10, "u32"),
    ("template", 0x14, "u32"), ("subspriteTables", 0x18, "u32"), ("callback", 0x1C, "u32"),
    ("x", 0x20, "s16"), ("y", 0x22, "s16"), ("x2", 0x24, "s16"), ("y2", 0x26, "s16"),
    ("centerToCornerVecX", 0x28, "s8"), ("centerToCornerVecY", 0x29, "s8"), ("animNum", 0x2A),
    ("animCmdIndex", 0x2B), ("animDelayCounter", 0x2C), ("data", 0x2E, "s16", 8),
    ("flags", 0x3E, "u16"),   # (bit 0 inUse, coordOffsetEnabled, invisible, ...)
    ("sheetTileStart", 0x40, "u16"), ("subspriteTableNum", 0x42), ("subspriteMode", 0x43))
# struct PartyMenu's head (Emerald / FRLG gPartyMenu)
PARTY_MENU = Layout(
    "struct PartyMenu (head)", 0x0E,
    ("exitCallback", 0x00, "u32"), ("task", 0x04, "u32"),
    ("menuType", 0x08),   # (menuType:4, layout:2, unused:2)
    ("slotId", 0x09, "u8"),   # (s8 in pret; read unsigned: 0..5, 6 CONFIRM, 7 CANCEL)
    ("slotId2", 0x0A, "u8"), ("action", 0x0B), ("bagItem", 0x0C, "u16"))
# struct RegionMap's head (R/S/E: the Fly map, the PokéNav's map, a wall map): the name, the section and its type
# moved between Ruby / Sapphire and Emerald
_REGION_MAP_TAIL = (("inputCallback", 0x18, "u32"), ("cursorSprite", 0x1C, "u32"),
                    ("cursorPosX", 0x54, "u16"), ("cursorPosY", 0x56, "u16"),
                    ("zoomedCursorPosX", 0x64, "u16"), ("zoomedCursorPosY", 0x66, "u16"),
                    ("playerIconSpritePosX", 0x74, "u16"), ("playerIconSpritePosY", 0x76, "u16"), ("zoomed", 0x78))
REGION_MAP = {
    "emerald": Layout(
        "struct RegionMap (pokeemerald, head)", 0x7C,
        ("mapSecId", 0x00, "u16"), ("mapSecType", 0x02), ("mapSecName", 0x04, "bytes", 20), *_REGION_MAP_TAIL),
    "rs": Layout(
        "struct RegionMap (pokeruby, head)", 0x7C,
        ("mapSecName", 0x00, "bytes", 20), ("mapSecId", 0x14, "u16"), ("mapSecType", 0x16), *_REGION_MAP_TAIL)}
# struct PokedexView's head (R/S gPokedexView, Emerald sPokedexView): pokedexList[NATIONAL_DEX_COUNT + 1] {dexNum u16,
# seen:1, owned:1} 4 bytes a row, then the view's state; the START menu's cursor moved
_POKEDEX_VIEW = (("pokedexList", 0x000, "bytes", 0x60C), ("pokemonListCount", 0x60C, "u16"),
                 ("selectedPokemon", 0x60E, "u16"), ("dexMode", 0x612, "u16"), ("dexOrder", 0x616, "u16"),
                 ("seenCount", 0x61A, "u16"), ("ownCount", 0x61C, "u16"), ("currentPage", 0x64A, "u16"),
                 ("isSearchResults", 0x64C), ("selectedScreen", 0x64D))
POKEDEX_VIEW = {
    "emerald": Layout(
        "struct PokedexView (pokeemerald, head)", 0x652, *_POKEDEX_VIEW,
        ("menuIsOpen", 0x64F), ("menuCursorPos", 0x650, "u16")),
    "rs": Layout(
        "struct PokedexView (pokeruby, head)", 0x654, *_POKEDEX_VIEW,
        ("descriptionPageNum", 0x64E), ("menuIsOpen", 0x650), ("menuCursorPos", 0x652, "u16"))}
# struct PokedexListItem: flags seen:1, owned:1
POKEDEX_LIST_ITEM = Layout("struct PokedexListItem", 4, ("dexNum", 0, "u16"), ("flags", 2, "u16"))

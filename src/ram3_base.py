"""Gen 3 reader, shared module-level part: constants and tables, the text decoder, the data/gen3 tables,
ROM lookups (object graphics, FireRed map names). ram3.py re-exports all of it."""
import json
import re
import struct
from functools import lru_cache

import games
from ram3_layouts import SUBSTRUCTS
from reader import KANTO_BADGES, exp_curve

TYPES = ["NORMAL", "FIGHTING", "FLYING", "POISON", "GROUND", "ROCK", "BUG", "GHOST", "STEEL", "???",
         "FIRE", "WATER", "GRASS", "ELECTRIC", "PSYCHIC", "ICE", "DRAGON", "DARK"]
FACING = {1: "down", 2: "up", 3: "left", 4: "right"}
# Objects on the map (full_map's "objects"): graphics ids = indexes of gObjectEventGraphicsInfoPointers, the same table in
# every language of a family (each French ROM's and Ultra Violet's compared entry by entry with the English one, named by
# pret's symbols gObjectEventGraphicsInfo_*). The item ball, and the things drawn as objects: R/S/E berry trees 60-62,
# dolls 76-81 and 142-186, Cut tree 82, Rock Smash rock 86, Strength boulder 87, Briney's boat 88, truck 94, Birch's bag
# 97, moving box 113, cable car 114, S.S. Tidal 140, submarine shadow 141, fossil 199 (Emerald also statue 224, Birth
# Island's triangle 233); FR/LG town map, Pokédex, Cut tree, Rock Smash rock, Strength boulder, fossils, Ruby / Sapphire
# gems, signs, clipboard, meteorite, Lapras doll, Seagallop 93-108, S.S. Anne 151. Anything else is a person (a
# Pokémon standing on the map too: Snorlax, Kecleon, Regirock...)
ITEM_BALL_GFX = {"rs": 59, "emerald": 59, "frlg": 92}
_HOENN_THINGS = {60, 61, 62, *range(76, 83), 86, 87, 88, 94, 97, 113, 114, 140, 141, *range(142, 187), 199}
THING_GFX = {"rs": frozenset(_HOENN_THINGS), "emerald": frozenset(_HOENN_THINGS | {224, 233}),
             "frlg": frozenset({*range(93, 109), 151})}
# their names (games.THINGS keys), from pret's OBJ_EVENT_GFX_* constants
_HOENN_NAMES = {**{g: "doll" for g in (*range(76, 82), *range(142, 187))}, 82: "cut", 86: "rock", 87: "boulder",
                88: "boat", 94: "truck", 97: "bag", 113: "box", 114: "cable_car", 140: "boat", 141: "submarine",
                199: "fossil", 224: "statue", 233: "triangle"}
THING_NAMES = {"rs": _HOENN_NAMES, "emerald": _HOENN_NAMES,
               "frlg": {93: "town_map", 94: "pokedex", 95: "cut", 96: "rock", 97: "boulder", 98: "fossil", 99: "gem",
                        100: "gem", 101: "old_amber", 102: "sign", 103: "sign", 104: "sign", 105: "clipboard",
                        106: "meteorite", 107: "doll", 108: "boat", 151: "boat"}}
# graphics ids 240-255: the one in VAR_OBJ_GFX_ID_0 + n (var 0x4010 + n; SaveBlock1's vars[] at these offsets)
GFX_VARS, GFX_VAR_AT = 240, {"rs": 0x1340, "emerald": 0x139C, "frlg": 0x1000}
# VAR_REPEL_STEP_COUNT (pret include/constants/vars.h): the steps the Repel in use still has
REPEL_VAR = {"rs": 0x4021, "emerald": 0x4021, "frlg": 0x4020}
# The player's head on the minimap (player_icon): the player's graphics ids (the same in R/S and Emerald, pret
# OBJ_EVENT_GFX_*) -> the file's name; a pose that is not a walking sprite (field move, fishing, watering, decorating,
# VS Seeker: their anims 0-3 are not the four facings) takes the head of the walking sprite it belongs to
_HOENN_PLAYER = {0: "brendan", 1: "brendan-machbike", 2: "brendan-surf", 63: "brendan-acrobike", 111: "brendan-dive",
                 89: "may", 90: "may-machbike", 91: "may-acrobike", 92: "may-surf", 112: "may-dive"}
PLAYER_GFX = {"rs": _HOENN_PLAYER, "emerald": _HOENN_PLAYER,
              "frlg": {0: "red", 1: "red-bike", 2: "red-surf", 7: "leaf", 8: "leaf-bike", 9: "leaf-surf"}}
_HOENN_POSES = {3: 0, 137: 0, 191: 0, 193: 0, 93: 89, 138: 89, 192: 89, 194: 89}
PLAYER_POSE_GFX = {"rs": _HOENN_POSES, "emerald": _HOENN_POSES,
                   "frlg": {3: 0, 4: 0, 5: 0, 6: 1, 10: 7, 11: 7, 12: 7, 13: 8}}
# the first ObjectEventGraphicsInfo (Brendan / Red walking: tileTag 0xFFFF, paletteTag 0x1100, reflection 0x1102, size
# 512, 16x32), the same bytes in the three families: the graphics table is the one pointing to it first
_GFX_INFO_0 = bytes.fromhex("ffff00110211000210002000")
# an object's face animation by facing (pret GetFaceDirectionAnimNum: ANIM_STD_FACE_SOUTH .. _EAST)
FACE_ANIMS = {"down": 0, "up": 1, "left": 2, "right": 3}
# a template's movement type that fixes its facing (MOVEMENT_TYPE_FACE_UP .. _RIGHT, the same ids in the three families:
# gInitialMovementTypeFacingDirections[7..10] = north, south, west, east in every ROM)
FACE_MOVEMENTS = {7: "up", 8: "down", 9: "left", 10: "right"}
# Berry trees (Ruby / Sapphire / Emerald; FR/LG have none): an object whose movement type is 12
# (MOVEMENT_TYPE_BERRY_TREE_GROWTH), its tree number in the template's trainerRange_berryTreeId (+0xE) / the spawned
# object's (+0x1D); the tree's state in SaveBlock1's berryTrees[128] (8 bytes, pret struct BerryTree): berry +0 (its
# item 132 + berry), stage +1 (low 7 bits: 0 no berry, 1 planted, 2 sprouted, 3 taller, 4 flowering, 5 berries, 127
# sparkling: just picked), minutes to the next stage +2, berries it will give +4, watered1-4 +5 bits 4-7 (one per stage
# 1-4: watering the stage once gives more berries; never needed to grow)
BERRY_TREE_MOVEMENT = 12
BERRY_TREES_AT = {"rs": 0x1608, "emerald": 0x169C}
BERRY_STAGES = {1: "planted", 2: "sprouted", 3: "taller", 4: "flowering"}
# Trainers (R/S/E, FR/LG): an object whose script starts with `trainerbattle` (opcode 0x5C, then the battle type u8 and
# the trainer id u16): beaten when the flag TRAINER_FLAGS_START + id is set (pret include/constants/flags.h, 0x500 in
# all three). The script, not the template's trainerType: people who only battle when spoken to have type 0 too
TRAINERBATTLE = 0x5C
TRAINER_FLAGS_START = 0x500
HOENN_BADGES = ["Stone", "Knuckle", "Dynamo", "Heat", "Balance", "Feather", "Mind", "Rain"]
# substructure order (Growth, Attacks, EVs, Misc) for personality % 24
ORDERS = ["GAEM", "GAME", "GEAM", "GEMA", "GMAE", "GMEA", "AGEM", "AGME", "AEGM", "AEMG", "AMGE", "AMEG",
          "EGAM", "EGMA", "EAGM", "EAMG", "EMGA", "EMAG", "MGAE", "MGEA", "MAGE", "MAEG", "MEGA", "MEAG"]


def substructs(secure, personality, ot_id):
    """A BoxPokemon's 48 `secure` bytes decrypted (personality ^ otId, word by word) and cut into its four
    substructures by personality % 24: {"G": growth, "A": attacks, "E": EVs, "M": misc}, each read by its Layout."""
    key = personality ^ ot_id
    sec = struct.pack("<12I", *(w ^ key for w in struct.unpack("<12I", secure)))
    return {k: SUBSTRUCTS[k].read(sec, 12 * i) for i, k in enumerate(ORDERS[personality % 24])}
# SaveBlock offsets that differ between Emerald and FireRed/LeafGreen (pret include/global.h)
LAYOUT = {
    "emerald": {"key": 0xAC, "money": 0x490,
                # bag pockets (offset in SaveBlock1, slots): items, key items, Poké Balls, TMs/HMs, berries
                "pockets": ((0x560, 30), (0x5D8, 30), (0x650, 16), (0x690, 64), (0x790, 46)), "flags": 0x1270, "badge1": 0x867,
                "badges": HOENN_BADGES, "backup_map": "gBackupMapLayout",
                "roamer": 0x31DC},   # (struct Roamer, ram3_layouts.ROAMER)
    "frlg": {"key": 0xF20, "money": 0x290,
             "pockets": ((0x310, 42), (0x3B8, 30), (0x430, 13), (0x464, 58), (0x54C, 43)), "flags": 0xEE0, "badge1": 0x820,
             "badges": KANTO_BADGES, "backup_map": "VMap", "roamer": 0x30D0},
    # Ruby / Sapphire: static save blocks (no pointers), no money / item encryption, older text and menu code
    "rs": {"key": None, "money": 0x490,
           "pockets": ((0x560, 20), (0x5B0, 20), (0x600, 16), (0x640, 64), (0x740, 46)), "flags": 0x1220, "badge1": 0x807,
           "badges": HOENN_BADGES, "backup_map": "gBackupMapLayout", "static": True, "main_flags": 0x43D,
           "roamer": 0x3144},
}
# Ruby / Sapphire function names -> the Emerald ones the menu detection looks for
RS_FUNCS = {"SUB_802C098": "HANDLEINPUTCHOOSEACTION", "HANDLEACTION_CHOOSEMOVE": "HANDLEINPUTCHOOSEMOVE",
            "HANDLEDEFAULTPARTYMENUINPUT": "CHOOSEMON_HANDLEINPUT", "HANDLEPARTYMENUSWITCHPOKEMONINPUT": "CHOOSEMON_SWITCH",
            "TASK_HANDLEYESNOINPUT": "TASK_HANDLEYESNOINPUT", "TASK_HANDLEMULTICHOICEINPUT": "TASK_HANDLEMULTICHOICEINPUT",
            "TASK_STARTMENU": "TASK_STARTMENU", "SUB_80712B4": "TASK_STARTMENU_INPUT",
            "SUB_80A50C8": "BAGMENU_HANDLEINPUT", "HANDLEDEFAULTPARTYMENU": "CHOOSEMON_HANDLEINPUT",
            "SUB_8086F64": "TASK_USEWATERFALL"}
# nature index (personality % 25) -> raised / lowered stat (natures 0, 6, 12, 18, 24 are neutral)
_NATURE_STATS = ("Atq", "Déf", "Vit", "AtqS", "DéfS")
NATURE_EFFECT = {i: f"+{_NATURE_STATS[i // 5]} −{_NATURE_STATS[i % 5]}" for i in range(25) if i // 5 != i % 5}
MAP_OFFSET = 7  # object coordinates and the backup map are shifted by 7 tiles
# the ROM's region-map names are capitals without accents: words given back their accents
FR_ACCENTS = {"MEROUVILLE": "Mérouville", "CLEMENTI": "Clémenti", "ROSYERES": "Rosyères", "NENUCRIQUE": "Nénucrique",
              "ETERNARA": "Éternara", "OCEANE": "Océane", "METEORE": "Météore", "CELADOPOLE": "Céladopole",
              "ILE": "Île", "ILES": "Îles", "EPAVE": "Épave", "FORET": "Forêt", "CAVERNE": "Caverne",
              "CRAMOIS'ILE": "Cramois'Île", "EVOLI": "Évoli", "ECLOS": "Éclos", "ARENE": "Arène"}
FR_SMALL = {"EN", "DE", "DU", "DES", "LA", "LE", "LES", "SUR", "AU", "AUX", "ET"}
# words of the pret room names (after the town's name), in French
ROOM_WORDS = [("Players House", "Maison du joueur"), ("Rivals House", "Maison du rival"), ("Mr Brineys House", "Maison de M. Marco"), ("Mays House", "Maison de Flora"), ("Brendans House", "Maison de Brice"), ("Pokemon Center", "Centre Pokémon"), ("Pokemon School", "École Pokémon"), ("Pokemon Fan Club", "Club des fans"),
              ("Pokemon Lab", "Labo Pokémon"), ("Professor Birchs Lab", "Labo du Prof. Seko"), ("Department Store", "Centre commercial"),
              ("Game Corner", "Casino"), ("Mart", "Boutique"), ("Gym", "Arène"), ("House", "Maison"), ("Lab", "Labo"),
              ("Harbor", "Port"), ("Museum", "Musée"), ("Contest Hall", "Salle de concours")]


def fr_title(s):
    """'CLEMENTI-VILLE' -> 'Clémenti-Ville', 'BOURG-EN-VOL' -> 'Bourg-en-Vol'."""
    out = []
    for i, w in enumerate(re.split(r"([ \-])", s.strip())):
        if w in (" ", "-") or not w:
            out.append(w)
            continue
        if w.upper() in FR_ACCENTS:
            out.append(FR_ACCENTS[w.upper()])
        elif i > 0 and w.upper() in FR_SMALL:
            out.append(w.lower())
        else:
            out.append(w[:1].upper() + w[1:].lower())
    return "".join(out)
# metatile behaviours shown on the map (same values in Emerald and FRLG for these): tall grass, water,
# one-way ledges (jumped in the arrow's direction)
BEHAVIOUR_MARKS = {0x02: '"', 0x03: '"', 0x10: "~", 0x11: "~", 0x12: "~", 0x13: "~", 0x14: "~", 0x15: "~",
                   0x50: "~", 0x51: "~", 0x52: "~", 0x53: "~",   # (currents: east, west, north, south)
                   0x38: ">", 0x39: "<", 0x3A: "^", 0x3B: "v"}
# Emerald / Ruby (not FRLG): Acro Bike rails (isolated vertical / horizontal, vertical, horizontal) and the bumpy
# slope collide on foot and on the Mach Bike (pret CheckAcroBikeCollision); 0xD0 the muddy slope
ACRO_RAILS = (0xD1, 0xD3, 0xD4, 0xD5, 0xD6)


@lru_cache(None)
def charmap():
    """Gen 3 international charset (pret charmap.txt), byte -> text. First mapping of a byte wins
    (the Latin section comes before the Japanese one)."""
    table = {}
    for line in (games.DATA / "gen3" / "charmap.txt").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^'(.+?)'\s*=\s*([0-9A-F]{2})\s*$", line) or re.match(r"^(PK|MN|LV)\s*=\s*([0-9A-F]{2})\s*$", line)
        if m:
            b = int(m.group(2), 16)
            ch = {"\\'": "'", "\\n": " "}.get(m.group(1), m.group(1))
            if b < 0xF7 and b not in table and len(ch) <= 2 and ord(ch[0]) < 0x3000:
                table[b] = ch
    return table


# --- Gen 3 text codes (pret pokeemerald charmap.txt, include/constants/characters.h) ---------------------------------
EOS = 0xFF                  # the end of a string
CHAR_NEWLINE = 0xFE
LINE_BREAKS = (CHAR_NEWLINE,  # "\n": the next line
               0xFA,        # CHAR_PROMPT_SCROLL ("\l"): waits for A, scrolls the box one line up
               0xFB)        # CHAR_PROMPT_CLEAR ("\p"): waits for A, clears the box (a new paragraph)
EXT_CTRL_CODE_BEGIN = 0xFC  # an extended control code follows (colour, sound, pause...), then its arguments
PLACEHOLDER_BEGIN = 0xFD    # a placeholder follows (one byte: the player's name...), written out in RAM's buffers
# The argument bytes after each extended control code: pret string_util.c GetExtCtrlCodeLength's `lengths`, which
# count the code's own byte too (here: that length - 1). A code past 0x18: 0.
EXT_CTRL_CODE_ARGS = {
    0x01: 1,   # EXT_CTRL_CODE_COLOR: the text colour
    0x02: 1,   # EXT_CTRL_CODE_HIGHLIGHT: the background colour
    0x03: 1,   # EXT_CTRL_CODE_SHADOW: the shadow colour
    0x04: 3,   # EXT_CTRL_CODE_COLOR_HIGHLIGHT_SHADOW: the three
    0x05: 1,   # EXT_CTRL_CODE_PALETTE
    0x06: 1,   # EXT_CTRL_CODE_FONT
    0x07: 0,   # EXT_CTRL_CODE_RESET_FONT
    0x08: 1,   # EXT_CTRL_CODE_PAUSE: frames
    0x09: 0,   # EXT_CTRL_CODE_PAUSE_UNTIL_PRESS
    0x0A: 0,   # EXT_CTRL_CODE_WAIT_SE
    0x0B: 2,   # EXT_CTRL_CODE_PLAY_BGM: the song (u16)
    0x0C: 1,   # EXT_CTRL_CODE_ESCAPE: a character from another table
    0x0D: 1,   # EXT_CTRL_CODE_SHIFT_RIGHT: pixels (was 0 here before December 2026: its byte read as a letter)
    0x0E: 1,   # EXT_CTRL_CODE_SHIFT_DOWN: pixels
    0x0F: 0,   # EXT_CTRL_CODE_FILL_WINDOW
    0x10: 2,   # EXT_CTRL_CODE_PLAY_SE: the sound (u16)
    0x11: 1,   # EXT_CTRL_CODE_CLEAR: pixels
    0x12: 1,   # EXT_CTRL_CODE_SKIP_TO: x
    0x13: 1,   # EXT_CTRL_CODE_CLEAR_TO: x
    0x14: 1,   # EXT_CTRL_CODE_MIN_LETTER_SPACING
    0x15: 0,   # EXT_CTRL_CODE_JPN
    0x16: 0,   # EXT_CTRL_CODE_ENG
    0x17: 0,   # EXT_CTRL_CODE_PAUSE_MUSIC
    0x18: 0,   # EXT_CTRL_CODE_RESUME_MUSIC
}
GBA_ROM = 0x08000000        # where the GBA maps the cartridge: a pointer in the ROM minus this = its file offset


def encode(text):
    """`text` in the Gen 3 charset (the bytes `decode` reads back), for finding a word in the ROM; a character the
    charset does not have raises KeyError."""
    back = {}
    for b, ch in charmap().items():
        back.setdefault(ch, b)
    return bytes(back[ch] for ch in text)


def decode(data):
    """A Gen 3 string: EOS ends it, LINE_BREAKS become "\\n", control codes and placeholders are skipped."""
    cm, out, i = charmap(), [], 0
    while i < len(data):
        b = data[i]
        if b == EOS:
            break
        if b in LINE_BREAKS:
            out.append("\n")
            i += 1
            continue
        if b == EXT_CTRL_CODE_BEGIN and i + 1 < len(data):  # the code, then its arguments
            i += 1 + EXT_CTRL_CODE_ARGS.get(data[i + 1], 0)
        elif b == PLACEHOLDER_BEGIN:  # its id byte
            i += 1
        else:
            out.append(cm.get(b, ""))
        i += 1
    return "".join(out)


@lru_cache(None)
def data_table(kind):
    return json.loads((games.DATA / "gen3" / f"{kind}.json").read_text(encoding="utf-8"))


def gender3(sp, personality):
    """0 male, 1 female, None genderless (Gen 3+): the personality's low byte against the species' gender ratio
    (255 none, 254 all female, 0 all male)."""
    ratio = sp.get("gender_ratio", 255)
    return None if ratio == 255 else 1 if ratio == 254 else 0 if ratio == 0 else int((personality & 0xFF) < ratio)


# the growth rates' names in data/gen3 -> reader.EXP_CURVES (any other: medium fast)
GROWTH_RATES = {"Erratic": "erratic", "Fluctuating": "fluctuating", "Medium Slow": "medium_slow", "Fast": "fast",
                "Slow": "slow"}


def exp_for(level, rate):
    return exp_curve(GROWTH_RATES.get(rate), level)


def status_text(s):
    if s & 7:
        return "SLP"
    for bit, name in ((3, "PSN"), (4, "BRN"), (5, "FRZ"), (6, "PAR"), (7, "PSN")):
        if s >> bit & 1:
            return name
    return ""


def mark_active(party, slots):
    """`active` on the team's Pokémon on the field (the window unfolds their cards during a battle)."""
    for m in party:
        m["active"] = m.get("slot") in slots


@lru_cache(None)
def _rom(name):
    return games.rom_path(name).read_bytes()


@lru_cache(None)
def object_gfx_tables(name):
    """(gObjectEventGraphicsInfoPointers, {palette tag: its 16 colours' address}) of a game's ROM, found by content:
    the French ROMs and Ultra Violet move them (the English symbols point elsewhere there). The graphics table: the
    first aligned run of 16 pointers to plausible GraphicsInfo whose first entry is _GFX_INFO_0. The palettes:
    sObjectEventSpritePalettes (struct SpritePalette: data pointer, u16 tag, padding), the run starting with the tags
    0x1103, 0x1104, 0x1105 (the same first tags in the three families), up to the tag 0x11FF or a null pointer."""
    import struct
    rom = games.rom_path(name).read_bytes()

    def u32(o):
        return struct.unpack_from("<I", rom, o)[0]

    def info_ok(p):
        o = p - 0x08000000
        if not 0 <= o < len(rom) - 0x24:
            return False
        _, _, _, size, w, h = struct.unpack_from("<HHHHhh", rom, o)
        return w in (8, 16, 32, 64) and h in (8, 16, 32, 64) and w * h // 2 <= size <= 0x800
    table = None
    at = rom.find(_GFX_INFO_0)
    while at >= 0 and table is None:
        ptr = struct.pack("<I", 0x08000000 + at)
        j = rom.find(ptr)
        while j >= 0:
            if j % 4 == 0 and j + 64 <= len(rom) and all(info_ok(u32(j + 4 * k)) for k in range(16)):
                table = 0x08000000 + j
                break
            j = rom.find(ptr, j + 1)
        at = rom.find(_GFX_INFO_0, at + 1)
    pals = {}
    at = rom.find(b"\x03\x11\x00\x00")
    while at >= 0:
        if (at % 4 == 0 and rom[at + 8:at + 12] == b"\x04\x11\x00\x00" and rom[at + 16:at + 20] == b"\x05\x11\x00\x00"
                and 0x08000000 <= u32(at - 4) < 0x0A000000):
            pals = _sprite_palettes(rom, at - 4)
            break
        at = rom.find(b"\x03\x11\x00\x00", at + 1)
    return table, pals


def _sprite_palettes(rom, k):
    """object_gfx_tables' palettes: the struct SpritePalette run at file offset k, {tag: data pointer}, up to the tag
    0x11FF or a pointer out of the ROM."""
    import struct
    pals = {}
    while k + 8 <= len(rom):
        p, tag = struct.unpack_from("<IH", rom, k)
        if not 0x08000000 <= p < 0x0A000000 or tag == 0x11FF:
            break
        pals.setdefault(tag, p)
        k += 8
    return pals


def fr_rom_mapsec(name, mapsec):
    """Region-map section name read from another game's ROM file (its own symbols), None if unreadable."""
    rom = _rom(name)

    def u32(a):
        o = a - 0x08000000
        return int.from_bytes(rom[o:o + 4], "little") if 0 <= o <= len(rom) - 4 else 0
    try:
        if games.GAMES[name]["game3"] in ("emerald", "rs"):
            ptr = u32(games.gba_addr(name, "gRegionMapEntries") + 8 * mapsec + 4)
        elif mapsec >= 0x58:
            ptr = u32(games.gba_addr(name, "sMapNames") + 4 * (mapsec - 0x58))
        else:
            ptr = 0
    except KeyError:
        return None
    if not 0x08000000 <= ptr < 0x08000000 + len(rom):
        return None
    return decode(rom[ptr - 0x08000000:ptr - 0x08000000 + 40]).replace("\n", " ").strip() or None

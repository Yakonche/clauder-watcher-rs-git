"""Game state for Gen 3 (GBA: Emerald, FireRed), read through emu.Bus.

Addresses: games.gba_symbols (pret English table + language patch). Structure offsets: pret's
include/global.h and include/pokemon.h (identical for the French builds). Species/move/item data
and their French names: data/gen3/*.json (extracted by pokebot-gen3).
"""
import json
import re
import unicodedata
from functools import lru_cache

import games
import mapart
import numpy as np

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
KANTO_BADGES = ["Boulder", "Cascade", "Thunder", "Rainbow", "Soul", "Marsh", "Volcano", "Earth"]
# substructure order (Growth, Attacks, EVs, Misc) for personality % 24
ORDERS = ["GAEM", "GAME", "GEAM", "GEMA", "GMAE", "GMEA", "AGEM", "AGME", "AEGM", "AEMG", "AMGE", "AMEG",
          "EGAM", "EGMA", "EAGM", "EAMG", "EMGA", "EMAG", "MGAE", "MGEA", "MAGE", "MAEG", "MEGA", "MEAG"]
# SaveBlock offsets that differ between Emerald and FireRed/LeafGreen (pret include/global.h)
LAYOUT = {
    "emerald": {"key": 0xAC, "money": 0x490,
                # bag pockets (offset in SaveBlock1, slots): items, key items, Poké Balls, TMs/HMs, berries
                "pockets": ((0x560, 30), (0x5D8, 30), (0x650, 16), (0x690, 64), (0x790, 46)), "flags": 0x1270, "badge1": 0x867,
                "badges": HOENN_BADGES, "backup_map": "gBackupMapLayout"},
    "frlg": {"key": 0xF20, "money": 0x290,
             "pockets": ((0x310, 42), (0x3B8, 30), (0x430, 13), (0x464, 58), (0x54C, 43)), "flags": 0xEE0, "badge1": 0x820,
             "badges": KANTO_BADGES, "backup_map": "VMap"},
    # Ruby / Sapphire: static save blocks (no pointers), no money / item encryption, older text and menu code
    "rs": {"key": None, "money": 0x490,
           "pockets": ((0x560, 20), (0x5B0, 20), (0x600, 16), (0x640, 64), (0x740, 46)), "flags": 0x1220, "badge1": 0x807,
           "badges": HOENN_BADGES, "backup_map": "gBackupMapLayout", "static": True, "main_flags": 0x43D},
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
        elif w.upper() in FR_ACCENTS:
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


def decode(data):
    """A Gen 3 string: 0xFF ends it, 0xFE/0xFA/0xFB break lines, 0xFC/0xFD control codes are skipped."""
    cm, out, i = charmap(), [], 0
    args = {0x01: 1, 0x02: 1, 0x03: 1, 0x04: 3, 0x05: 1, 0x06: 1, 0x07: 0, 0x08: 1, 0x09: 0, 0x0A: 0, 0x0B: 2,
            0x0C: 1, 0x0D: 0, 0x0E: 1, 0x0F: 0, 0x10: 2, 0x11: 1, 0x12: 1, 0x13: 1, 0x14: 1, 0x15: 0, 0x16: 0,
            0x17: 0, 0x18: 0}
    while i < len(data):
        b = data[i]
        if b == 0xFF:
            break
        if b in (0xFE, 0xFA, 0xFB):
            out.append("\n")
        elif b == 0xFC and i + 1 < len(data):  # text control code with arguments
            i += 1 + args.get(data[i + 1], 0)
        elif b == 0xFD:  # placeholder (player name...), already expanded in RAM buffers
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


def exp_for(level, rate):
    n = level
    if rate == "Erratic":
        if n <= 50:
            return n ** 3 * (100 - n) // 50
        if n <= 68:
            return n ** 3 * (150 - n) // 100
        if n <= 98:
            return n ** 3 * ((1911 - 10 * n) // 3) // 500
        return n ** 3 * (160 - n) // 100
    if rate == "Fluctuating":
        if n <= 15:
            return n ** 3 * ((n + 1) // 3 + 24) // 50
        if n <= 36:
            return n ** 3 * (n + 14) // 50
        return n ** 3 * (n // 2 + 32) // 50
    if rate == "Medium Slow":
        return max(0, 6 * n ** 3 // 5 - 15 * n * n + 100 * n - 140)
    if rate == "Fast":
        return 4 * n ** 3 // 5
    if rate == "Slow":
        return 5 * n ** 3 // 4
    return n ** 3  # Medium Fast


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
            k = at - 4
            while k + 8 <= len(rom):
                p, tag = struct.unpack_from("<IH", rom, k)
                if not 0x08000000 <= p < 0x0A000000 or tag == 0x11FF:
                    break
                pals.setdefault(tag, p)
                k += 8
            break
        at = rom.find(b"\x03\x11\x00\x00", at + 1)
    return table, pals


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


class Gen3Reader:
    gen = 3

    def __init__(self, name, emu):
        import emu as emu_mod
        self.name, self.emu, self.bus = name, emu, emu_mod.Bus(emu)
        g = games.GAMES[name]
        self.lay = LAYOUT[g["game3"]]
        self.lang = g["language"]
        self.s = lambda sym: games.gba_addr(name, sym)
        self.maps = games.map_names(name)
        self.species = data_table("species")
        self.moves = data_table("moves")
        self.items = data_table("items")
        self.natures = data_table("natures")
        self.abilities = {a["name"].lower(): a for a in data_table("abilities")}
        self.ability_ids = data_table("abilities")
        # function pointers (ROM, thumb bit cleared) -> name, for menus/tasks/callbacks
        self.funcs = {a & ~1: n for a, n in g.get("funcs_extra", {}).items()}
        for sym, addrs in games.gba_patch_lists(name).items():  # translated addresses first
            for a in addrs:
                if 0x08000000 <= a < 0x0A000000:
                    self.funcs.setdefault(a & ~1, sym)
        for a, _, sym in games.gba_sym_lines(name):  # then English ones (same in RAM, not in ROM)
            if 0x08000000 <= a < 0x0A000000:
                self.funcs.setdefault(a & ~1, sym)
        if self.lay.get("static"):
            self.funcs = {a: RS_FUNCS.get(n, n) for a, n in self.funcs.items()}
        self._map_name_cache = {}
        self._fr_maps = {}
        self._heads = {}    # (graphics id, facing) -> the player's head file (player_icon)

    # helpers ---------------------------------------------------------------------------------
    def local(self, entry):
        names = entry.get("localised_names") or {}
        return names.get(self.lang) or names.get("E") or entry.get("name", "?")

    def sb1(self):
        return self.s("gSaveBlock1") if self.lay.get("static") else self.bus.u32(self.s("gSaveBlock1Ptr"))

    def sb2(self):
        return self.s("gSaveBlock2") if self.lay.get("static") else self.bus.u32(self.s("gSaveBlock2Ptr"))

    def callback2(self):
        return self.bus.u32(self.s("gMain") + 4) & ~1

    def ready(self):
        """True once a game is loaded: save blocks in EWRAM and a player name (FireRed / LeafGreen set the pointers
        at boot, Ruby / Sapphire have static blocks: the title screen has an empty name)."""
        sb1, sb2 = self.sb1(), self.sb2()
        return (0x02000000 <= sb1 < 0x02040000 and 0x02000000 <= sb2 < 0x02040000
                and self.bus.u8(sb2) not in (0x00, 0xFF))

    def fast_text(self):
        """The text speed set to fast (SaveBlock2 +0x14 bits 0-2 = 2, what the options menu writes; the text printer
        reads it for each message): None before a game is loaded, "" when it was fast already, else what it was
        (French, for `./g state`)."""
        if not self.ready():
            return None
        a = self.sb2() + 0x14
        b = self.bus.u8(a)
        if b & 7 == 2:
            return ""
        self._poke(a, [(b & 0xF8) | 2])
        return ("LENTE", "MOYENNE", "RAPIDE", "RAPIDE", "RAPIDE", "RAPIDE", "RAPIDE", "RAPIDE")[b & 7]

    def options(self):
        """The options menu as the game has it now (the window's Réglages tab: game_options.build); None before a
        game is loaded. SaveBlock2 (same in Ruby / Sapphire, Emerald, FireRed / LeafGreen): +0x13 the button mode,
        +0x14 a u16 of bits: text speed 0-2 (slow, mid, fast), frame 3-7, sound 8, battle style 9, battle scene off 10.
        The menu writes them when it is left (CANCEL or B), not while a value is changed."""
        import game_options
        if not self.ready():
            return None
        b = self.sb2()
        bits = self.bus.u16(b + 0x14)
        values = {"text_speed": bits & 7, "battle_scene": bits >> 10 & 1, "battle_style": bits >> 9 & 1,
                  "sound": bits >> 8 & 1, "button_mode": self.bus.u8(b + 0x13), "frame": bits >> 3 & 31}
        try:
            pics = game_options.frame_images(self.name)
        except Exception:  # noqa: BLE001  (the option is shown without its pictures)
            pics = None
        return game_options.build(self.name, values, {"frame": pics})

    def in_battle(self):
        """0 none, 1 wild, 2 trainer. gMain.inBattle (bit 1 at +0x439, after oamLoadDisabled) stays set
        while the bag or the party screen is open during a battle, unlike the battle callback."""
        if self.bus.u8(self.s("gMain") + self.lay.get("main_flags", 0x439)) & 2:
            return 2 if self.bus.u32(self.s("gBattleTypeFlags")) & 8 else 1
        return 0

    def position(self):
        if not self.ready():
            return (None, 0, 0)
        b = self.sb1()
        return (self.bus.u8(b + 4), self.bus.u8(b + 5)), self.bus.s16(b), self.bus.s16(b + 2)

    def player_object(self):
        oid = self.bus.u8(self.s("gPlayerAvatar") + 5)
        return self.s("gObjectEvents") + 0x24 * oid

    def player_icon(self):
        """The file of the player's head as the game draws the player now (the minimap's marker):
        data/icons/<game>/player/<sprite>-<facing>.png, e.g. may-surf-left.png. The sprite is the player object's
        graphics id (ObjectEvent +5: Brendan / May, Red / Leaf, on a bike, surfing, diving), the facing its +0x18 low
        nibble; each file written once from the ROM (player_head), the path kept. None before a game is loaded."""
        if not self.ready():
            return None
        o = self.player_object()
        if not self.bus.u8(o) & 1:
            return None
        fam = games.GAMES[self.name]["game3"]
        gfx = self.bus.u8(o + 5)
        gfx = PLAYER_POSE_GFX[fam].get(gfx, gfx)
        facing = FACING.get(self.bus.u8(o + 0x18) & 0xF, "down")
        heads = self._heads
        if (gfx, facing) not in heads:
            import icons
            # ("-h3": the crop with the chin, 2026-11-26; the older files (cut at the chin, or with the shoulders) are
            # not used)
            path = icons.ICONS / self.name / "player" / f"{PLAYER_GFX[fam].get(gfx, f'gfx{gfx}')}-{facing}-h3.png"
            try:
                if not path.exists():
                    path.parent.mkdir(parents=True, exist_ok=True)
                    tmp = path.with_suffix(".tmp")
                    self.player_head(gfx, facing).save(tmp, "PNG")
                    tmp.replace(path)   # (the window may be loading it: never a half-written file)
                heads[gfx, facing] = str(path)
            except Exception:  # noqa: BLE001  (a sprite that cannot be read: the window keeps its dot)
                heads[gfx, facing] = None
        return heads[gfx, facing]

    def player_head(self, gfx, facing):
        """RGBA picture of the head of object graphics `gfx` standing towards `facing`, from the ROM:
        gObjectEventGraphicsInfoPointers[gfx] -> ObjectEventGraphicsInfo (paletteTag +2, width +8, height +0xA, anims
        +0x18, images +0x1C); the face animation's first frame (AnimFrameCmd: image index bits 0-15, hFlip bit 22: the
        right facing is the left frame mirrored) -> images[i] (SpriteFrameImage: 4bpp tiles, row by row); colours by
        the paletteTag in sObjectEventSpritePalettes, colour 0 transparent. Head: from the first drawn row down to
        the face's last row (16x32 / 32x32 people: the narrowest row 9-11 rows below the top), then ONE row more (the
        chin seen from the side, the throat from the front) cut to that row's width: the owner wants the chin, not
        the shoulders, hands or bag beside it; 10 rows for a 16x16."""
        import icons
        table, pals = object_gfx_tables(self.name)
        info = self.bus.u32(table + 4 * gfx)
        pal_tag, w, h = self.bus.u16(info + 2), self.bus.s16(info + 8), self.bus.s16(info + 0xA)
        anims, images = self.bus.u32(info + 0x18), self.bus.u32(info + 0x1C)
        cmd = self.bus.u32(self.bus.u32(anims + 4 * FACE_ANIMS[facing]))
        tiles = self.bus.bytes(self.bus.u32(images + 8 * (cmd & 0xFFFF)), w * h // 2)
        idx = np.zeros((h, w), np.uint8)
        for t in range(w * h // 64):
            y, x = divmod(t, w // 8)
            idx[8 * y:8 * y + 8, 8 * x:8 * x + 8] = icons.tile_4bpp(tiles[32 * t:32 * t + 32])
        if cmd >> 22 & 1:
            idx = idx[:, ::-1]
        drawn = (idx != 0).sum(axis=1)
        top = int(np.argmax(drawn > 0))
        if h >= 32:
            below = drawn[top + 9:top + 12]
            face = top + 9 + max(i for i in range(len(below)) if below[i] == below.min())
            bottom = min(face + 1, h - 1)
        else:
            face = bottom = top + 9
        head = idx[top:bottom + 1].copy()
        span = np.flatnonzero(idx[face])
        if bottom > face and len(span):
            head[face - top + 1:, :span[0]] = 0
            head[face - top + 1:, span[-1] + 1:] = 0
        cols = np.flatnonzero((head != 0).any(axis=0))
        head = head[:, cols[0]:cols[-1] + 1]
        pal = self.bus.bytes(pals[pal_tag], 32)
        colours = [(0, 0, 0, 0)] + [icons.bgr555(int.from_bytes(pal[2 * c:2 * c + 2], "little")) for c in range(1, 16)]
        return icons.to_image(np.ascontiguousarray(head), colours)

    # struct PlayerAvatar: flags u8 (1 on foot, 2 Mach Bike / FireRed's bike, 4 Acro Bike, 8 surfing,
    # 0x10 underwater), the same in the three games
    def avatar_flags(self):
        if not self.ready():
            return 0
        return self.bus.u8(self.s("gPlayerAvatar"))

    def surfing(self):
        return bool(self.avatar_flags() & 0x18)

    # Levels (map blocks' bits 12-15, the same in the three families): 1 water, 3 most land, 4+ bridges, ledges
    # and platforms above it; 0 a transition (stairs: any level steps on and off it), 15 a bridge both levels keep
    # (walked over, surfed under). A step between two other levels is blocked (pret GetCollisionAtCoords:
    # COLLISION_ELEVATION_MISMATCH), except from the water onto land at level 3 (ashore)
    def elevation(self):
        """The player's (current, previous) level: ObjectEvent +0x0B (currentElevation low nibble, the tile's
        level unless 15; previousElevation high nibble, the last level other than 0 and 15)."""
        z = self.bus.u8(self.player_object() + 0xB)
        return z & 0xF, z >> 4

    def elevation_at(self, x, y):
        bl = self.backup_map()
        if bl is None:
            return None
        w, ptr = self.bus.u32(bl), self.bus.u32(bl + 8)
        try:
            return self.bus.u16(ptr + 2 * ((y + MAP_OFFSET) * w + x + MAP_OFFSET)) >> 12
        except (ValueError, IndexError):
            return None

    def surf_note(self, x, y, facing):
        """On foot facing water: why Surf will not start from here, else None. pret
        IsPlayerFacingSurfableFishableWater: the water must be at another level than the player (a mismatch) and
        the player at level 3 (previousElevation): from a bridge or a ledge above the water A asks nothing."""
        dx, dy = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}.get(facing, (0, 0))
        b = self.behaviour_at(x + dx, y + dy)
        if (dx, dy) == (0, 0) or BEHAVIOUR_MARKS.get(b) != "~" or b == 0x13:
            return None
        cur, prev = self.elevation()
        water = self.elevation_at(x + dx, y + dy)
        if water is None or (prev == 3 and cur and water not in (0, 15, cur)):
            return None
        return ("eau devant, en contrebas : Surf ne part pas d'un pont ni d'un rebord au-dessus de l'eau ; goto "
                "vers l'eau dit de quel bord partir")

    def yes_label(self):
        """The yes / no box's "yes" as this game writes it (OUI, YES)."""
        return (self.yes_no_labels() or ["YES" if games.GAMES[self.name]["lang"] == "E" else "OUI"])[0]

    def on_bike(self):
        return bool(self.avatar_flags() & 6)

    def stepping(self):
        """The player is between two tiles (PlayerAvatar.tileTransitionState +3: 1 during a step, then 2, 0)."""
        return self.ready() and self.bus.u8(self.s("gPlayerAvatar") + 3) == 1

    # pokémon ---------------------------------------------------------------------------------
    def pokemon(self, addr, with_battle_stats=True):
        raw = self.bus.bytes(addr, 100)
        personality = int.from_bytes(raw[0:4], "little")
        ot_id = int.from_bytes(raw[4:8], "little")
        if personality == 0 and ot_id == 0:
            return None
        key = personality ^ ot_id
        words = [int.from_bytes(raw[32 + 4 * i:36 + 4 * i], "little") ^ key for i in range(12)]
        sec = b"".join(w.to_bytes(4, "little") for w in words)
        order = ORDERS[personality % 24]
        sub = {k: sec[12 * i:12 * i + 12] for i, k in enumerate(order)}
        g, a = sub["G"], sub["A"]
        species_id = int.from_bytes(g[0:2], "little")
        if not 0 < species_id < len(self.species):
            return None
        sp = self.species[species_id]
        exp = int.from_bytes(g[4:8], "little")
        pp_bonuses = g[8]
        level = raw[84]
        moves = []
        for k in range(4):
            mid = int.from_bytes(a[2 * k:2 * k + 2], "little")
            if not mid or mid >= len(self.moves):
                continue
            mv = self.moves[mid]
            base = mv.get("pp", 0)
            moves.append({"name": self.local(mv), "type": (mv.get("type") or "?").upper(), "power": mv.get("base_power", 0),
                          "acc": round((mv.get("accuracy") or 0) * 100), "pp": a[8 + k],
                          "max_pp": base + ((pp_bonuses >> (2 * k)) & 3) * (base // 5)})
        rate = sp.get("level_up_type", "Medium Fast")
        u16 = lambda o: int.from_bytes(raw[o:o + 2], "little")  # noqa: E731
        # ability: second one when bit 31 of the IV word (misc substructure +4) is set
        abilities = sp.get("abilities") or []
        ability = abilities[min(int.from_bytes(sub["M"][4:8], "little") >> 31, len(abilities) - 1)] if abilities else ""
        nature = self.natures[personality % 25]
        item = int.from_bytes(g[2:4], "little")
        return {
            "uid": f"{personality:08x}",  # the same Pokémon whatever its place in the team
            "species": self.local(sp), "nick": decode(raw[8:18]), "level": level,
            "dex": sp.get("national_dex_number") or 0,
            "hp": u16(86), "max_hp": u16(88), "status": status_text(int.from_bytes(raw[80:84], "little")),
            "types": [t.upper() for t in sp.get("types", [])],
            "exp": exp, "exp_level": exp_for(level, rate), "exp_next": exp_for(level + 1, rate) if level < 100 else 0,
            "stats": {"ATK": u16(90), "DEF": u16(92), "SPD": u16(94), "SPC": u16(96), "SPD_DEF": u16(98)},
            "moves": moves,
            "ability": self.local(self.abilities.get(ability.lower(), {"name": ability})) if ability else "",
            "nature": self.local(nature),
            "nature_effect": NATURE_EFFECT.get(personality % 25, ""),
            "item": self.local(self.items[item]) if 0 < item < len(self.items) else "",
            "gender": gender3(sp, personality),
        }

    def party(self):
        n = min(self.bus.u8(self.s("gPlayerPartyCount")), 6)
        base = self.s("gPlayerParty")
        out = []
        for i in range(n):
            m = self.pokemon(base + 100 * i)
            if m:
                m["slot"] = i  # its place in gPlayerParty (gBattlerPartyIndexes refers to it)
                out.append(m)
        return out

    def enemy(self):
        """Opponent's active Pokémon (the left one in a double battle)."""
        foes = self.enemies()
        return foes[0] if foes else None

    def _double(self):
        """A double battle: two battlers a side (gBattleTypeFlags bit 0, gBattlersCount 4)."""
        return bool(self.bus.u32(self.s("gBattleTypeFlags")) & 1) and self.bus.u8(self.s("gBattlersCount")) >= 4

    def _absent(self, battler):
        try:
            return bool(self.bus.u8(self.s("gAbsentBattlerFlags")) >> battler & 1)
        except KeyError:
            return False

    def foe_party(self):
        """The opponent's party as its balls show: "ok" / "status" / "ko" per Pokémon (gEnemyParty: personality +0,
        status u32 +0x50, HP u16 +0x56, out of the encrypted part)."""
        party, out = self.s("gEnemyParty"), []
        for k in range(6):
            mon = party + 100 * k
            if not self.bus.u32(mon) or not self.bus.u16(mon + 0x58):   # (no Pokémon: no personality, no max HP)
                continue
            hp, status = self.bus.u16(mon + 0x56), self.bus.u32(mon + 0x50)
            out.append("ko" if not hp else "status" if status else "ok")
        return out

    def enemies(self):
        """The opponent's Pokémon on the field: battlers 1 and 3 (gBattleMons, the decrypted battle copies)."""
        out = []
        # the battle's start: gBattleMons is the last battle's until the intro copies the battlers (its personality is then
        # one of the opponent's party; the last one caught is the player's now); a wild battle's is gEnemyParty[0]
        party = self.s("gEnemyParty")
        known = {self.bus.u32(party + 100 * k) for k in range(6)} - {0}
        if self.bus.u32(self.s("gBattleMons") + 0x58 + 0x48) not in known:
            m = self.pokemon(party) if self.in_battle() == 1 and not self._double() else None
            if m:
                m["uid"] = f"foe1:{m['uid']}"
            return [m] if m else []
        for b in ((1, 3) if self._double() else (1,)):
            if b != 1 and self._absent(b):
                continue
            m = self.battle_mon(b)
            if m:
                out.append(m)
        return out

    def active_slots(self):
        """Party slots of the player's Pokémon on the field (gBattlerPartyIndexes of battlers 0 and 2; battler
        2 is a partner's in a multi battle)."""
        flags = self.bus.u32(self.s("gBattleTypeFlags"))
        battlers = (0, 2) if self._double() and not flags & (0x40 | 0x400000) else (0,)
        idx = self.s("gBattlerPartyIndexes")
        return [self.bus.u16(idx + 2 * b) for b in battlers if b == 0 or not self._absent(b)]

    def max_damage(self, k, i=0):
        """The never-caught guard's bound (server.unowned_guard): (the most HP move k (1-4) of the player's Pokémon on
        the field can take from the foe at place i of `enemies`, critical hit included; its HP; the move's name), or
        None when not known. damage.py does the formula."""
        import damage   # (it imports this module)
        got = damage.max_damage(self, k, (1, 3)[i] if self._double() and i < 2 else 1)
        if got is None:
            return None
        return (*got, self.local(self.moves[self.bus.u16(self.s("gBattleMons") + 0xC + 2 * (k - 1))]))

    def battle_mon(self, battler):
        """gBattleMons[battler] (struct BattlePokemon, 0x58 bytes) as a team card's fields."""
        b = self.s("gBattleMons") + 0x58 * battler
        raw = self.bus.bytes(b, 0x58)
        u16 = lambda o: int.from_bytes(raw[o:o + 2], "little")  # noqa: E731
        species_id = u16(0)
        if not 0 < species_id < len(self.species):
            return None
        moves = []
        for k in range(4):
            mid = u16(0xC + 2 * k)
            if mid and mid < len(self.moves):
                mv = self.moves[mid]
                base = mv.get("pp", 0)
                moves.append({"name": self.local(mv), "type": (mv.get("type") or "?").upper(), "power": mv.get("base_power", 0),
                              "acc": round((mv.get("accuracy") or 0) * 100), "pp": raw[0x24 + k],
                              "max_pp": base + ((raw[0x3B] >> (2 * k)) & 3) * (base // 5)})
        t1, t2 = raw[0x21], raw[0x22]
        types = [TYPES[t] if t < len(TYPES) else "?" for t in ((t1,) if t1 == t2 else (t1, t2))]
        ab, item = raw[0x20], u16(0x2E)
        personality = int.from_bytes(raw[0x48:0x4C], "little")
        return {"uid": f"foe{battler}:{personality:08x}:{species_id}",
                "species": self.local(self.species[species_id]), "nick": decode(raw[0x30:0x3B]), "level": raw[0x2A],
                "dex": self.species[species_id].get("national_dex_number") or 0,
                "ability": self.local(self.ability_ids[ab]) if 0 < ab < len(self.ability_ids) else "",
                "hp": u16(0x28), "max_hp": u16(0x2C), "status": status_text(int.from_bytes(raw[0x4C:0x50], "little")),
                "types": types, "moves": moves,
                "stats": {"ATK": u16(2), "DEF": u16(4), "SPD": u16(6), "SPC": u16(8), "SPD_DEF": u16(0xA)},
                "nature": self.local(self.natures[personality % 25]),
                "nature_effect": NATURE_EFFECT.get(personality % 25, ""),
                "item": self.local(self.items[item]) if 0 < item < len(self.items) else "",
                "gender": gender3(self.species[species_id], personality)}

    # world -----------------------------------------------------------------------------------
    def mapsec_name(self, mapsec):
        """Region-map section name from the ROM (capitals, in the game's language), None if unreadable."""
        if mapsec in self._map_name_cache:
            return self._map_name_cache[mapsec]
        fr = None
        try:
            if games.GAMES[self.name]["game3"] in ("emerald", "rs"):
                ptr = self.bus.u32(self.s("gRegionMapEntries") + 8 * mapsec + 4)
            elif mapsec >= 0x58:  # FRLG: sMapNames[mapsec - KANTO_MAPSEC_START]
                ptr = self.bus.u32(self.s("sMapNames") + 4 * (mapsec - 0x58))
            else:
                ptr = 0
            if 0x08000000 <= ptr < 0x0A000000:
                fr = decode(self.bus.bytes(ptr, 40)).replace("\n", " ").strip() or None
        except (KeyError, ValueError):
            fr = None
        self._map_name_cache[mapsec] = fr
        return fr

    def map_groups(self):
        """gMapGroups; a romhack may move it (Ultra Violet): then the table that points to the first group."""
        if not hasattr(self, "_groups"):
            import struct
            self._groups = self.s("gMapGroups")
            if not 0x08000000 <= self.bus.u32(self._groups) < 0x0A000000:
                rom = _rom(self.name)
                try:
                    first = struct.pack("<I", self.s("gMapGroup_TownsAndRoutes"))
                except KeyError:
                    first = None
                at = rom.find(first) if first else -1
                while at >= 0 and at % 4:
                    at = rom.find(first, at + 1)
                if at >= 0:
                    self._groups = 0x08000000 + at
        return self._groups

    def mapsec_fr(self, mapsec):
        """Region-map section name in French: the ROM's own for a French game, else the French build's (an English
        ROM: the same section ids in its French version, "fr_names", read from that ROM file if present)."""
        src = games.GAMES[self.name].get("fr_names")
        if not src or not games.rom_path(src).exists():
            return self.mapsec_name(mapsec) if self.lang == "F" else None
        key = ("fr", mapsec)
        if key not in self._map_name_cache:
            self._map_name_cache[key] = fr_rom_mapsec(src, mapsec)
        return self._map_name_cache[key]

    def map_name(self):
        """French region-map name (ROM) when readable, else the pret map constant."""
        key, _, _ = self.position()
        en = self.maps.get(key, f"map {key}")
        fr = self.mapsec_name(self.bus.u8(self.s("gMapHeader") + 0x14))
        return f"{fr} ({en})" if fr and fr.lower() != en.lower() else en

    def fr_map(self, key):
        """Map (group, number) in French, for exits and passages: the town's region-map name from the ROM, then
        the room part of the pret name in French ('Rustboro City Pokemon Center 1F' -> 'Mérouville Centre Pokémon 1F')."""
        if key in self._fr_maps:
            return self._fr_maps[key]
        en = self.maps.get(key, f"map {key}")
        name = en
        try:
            groups = self.map_groups()
            gptr = self.bus.u32(groups + 4 * key[0])
            hdr = self.bus.u32(gptr + 4 * key[1]) if 0x08000000 <= gptr < 0x0A000000 else 0
            fr = self.mapsec_fr(self.bus.u8(hdr + 0x14)) if 0x08000000 <= hdr < 0x0A000000 else None
        except (KeyError, ValueError):
            fr = None
        if fr:
            # the room part: what follows the longest other map name that starts the English one
            town = max((m for m in self.maps.values() if en.startswith(m + " ")), key=len, default="")
            rest = en[len(town):].strip() if town else ""
            if not town:  # caves, woods...: keep a floor like 1F / B2F
                m = re.search(r"\s(B?\d+F|\d+ ?R)$", en)
                rest = m.group(1) if m else ""
            for a, b in ROOM_WORDS:
                rest = re.sub(rf"\b{a}\b", b, rest)
            rest = re.sub(r"\b(\w+)s (?:House|Maison)\b", r"Maison de \1", rest)  # "House" is already "Maison"
            rest = re.sub(r"\b(B?\d+) F\b", r"\1F", rest)  # pret's "2 F" -> 2F
            name = (fr_title(fr) + " " + rest).strip()
        self._fr_maps[key] = name
        return name

    def backup_map(self):
        """Address of the runtime map {s32 width, s32 height, u16 *map} (gBackupMapLayout / VMap).
        The English address is tried first; the French FireRed moves IWRAM variables, so otherwise it
        is found by its content: the current layout's size + the 7-tile margins, and a pointer to EWRAM.
        Emerald's Battle Pyramid floor: its layout is one 8 x 8 square, the floor 4 x 4 of them drawn at random
        (GenerateBattlePyramidFloorLayout: the runtime map 4 times the layout's size): that size too."""
        layout = self.bus.u32(self.s("gMapHeader"))
        if not 0x08000000 <= layout < 0x0A000000:
            return None
        lw, lh = self.bus.u32(layout), self.bus.u32(layout + 4)
        wants = {(lw + 15, lh + 14), (4 * lw + 15, 4 * lh + 14)}
        want = (lw + 15, lh + 14)

        def ok(a):
            return ((self.bus.u32(a), self.bus.u32(a + 4)) in wants
                    and 0x02000000 <= self.bus.u32(a + 8) < 0x02040000)

        cached = getattr(self, "_backup_map", None)
        if cached and ok(cached):
            return cached
        candidates = []
        try:
            candidates.append(self.s(self.lay["backup_map"]))
        except KeyError:
            pass
        iwram = self.bus.bytes(0x03000000, 0x8000)
        for size in sorted(wants, key=lambda s: s != want):
            needle = size[0].to_bytes(4, "little") + size[1].to_bytes(4, "little")
            i = iwram.find(needle)
            while i >= 0:
                candidates.append(0x03000000 + i)
                i = iwram.find(needle, i + 4)
        for a in candidates:
            if ok(a):
                self._backup_map = a
                return a
        return None

    def behaviours(self, layout):
        """metatile id -> behaviour, from the layout's two tilesets (MapLayout: width, height, border, map,
        primaryTileset +0x10, secondaryTileset +0x14). Attributes are u16 (Emerald, behaviour = low byte)
        or u32 (FRLG, low 9 bits); the primary tileset holds the first 512 (Emerald) / 640 (FRLG) ids."""
        frlg = games.GAMES[self.name]["game3"] == "frlg"
        primary_n, size, attr_at, mask = (640, 4, 0x14, 0x1FF) if frlg else (512, 2, 0x10, 0xFF)
        cache = self.__dict__.setdefault("_attrs", {})
        tables = []
        for tileset, count in ((self.bus.u32(layout + 0x10), primary_n), (self.bus.u32(layout + 0x14), 1024 - primary_n)):
            if tileset not in cache:
                cache[tileset] = b""
                if 0x08000000 <= tileset < 0x0A000000:
                    attrs = self.bus.u32(tileset + attr_at)
                    if 0x08000000 <= attrs < 0x0A000000:
                        cache[tileset] = self.bus.bytes(attrs, count * size)
            tables.append(cache[tileset])

        def get(metatile):
            table, i = (tables[0], metatile) if metatile < primary_n else (tables[1], metatile - primary_n)
            raw = table[i * size:(i + 1) * size]
            return int.from_bytes(raw, "little") & mask if len(raw) == size else 0
        return get

    def behaviour_at(self, x, y):
        """The metatile behaviour of the map's tile (x, y) (None when not known)."""
        bl = self.backup_map()
        layout = self.bus.u32(self.s("gMapHeader"))
        if bl is None or not 0x08000000 <= layout < 0x0A000000:
            return None
        w, ptr = self.bus.u32(bl), self.bus.u32(bl + 8)
        try:
            v = self.bus.u16(ptr + 2 * ((y + MAP_OFFSET) * w + x + MAP_OFFSET))
            return self.behaviours(layout)(v & 0x3FF)
        except (ValueError, IndexError):
            return None

    def object_kind(self, gfx):
        """'item' (an item ball), 'thing' (a boulder, a Cut tree, a doll...) or 'person' for an object's graphics id; ids
        240-255 are the one a var holds (the rival, the Battle Frontier's people: GetObjectEventGraphicsInfo)."""
        fam = games.GAMES[self.name]["game3"]
        if gfx >= GFX_VARS:
            gfx = self.bus.u16(self.sb1() + GFX_VAR_AT[fam] + 2 * (0x10 + gfx - GFX_VARS))
        if gfx == ITEM_BALL_GFX[fam]:
            return "item"
        return "thing" if gfx in THING_GFX[fam] else "person"

    def thing_name(self, gfx):
        """A thing object's name fields (games.thing) for its graphics id; {} when unnamed."""
        fam = games.GAMES[self.name]["game3"]
        if gfx >= GFX_VARS:
            gfx = self.bus.u16(self.sb1() + GFX_VAR_AT[fam] + 2 * (0x10 + gfx - GFX_VARS))
        return games.thing(THING_NAMES[fam].get(gfx))

    def berry_tree(self, tree):
        """The berry tree number `tree` (BERRY_TREES_AT): {"berry": the berry's name (as the bag gives it, "" for
        none), "state": "empty" (soft soil: a berry can be planted) / "growing" / "ripe", "stage": planted / sprouted /
        taller / flowering (growing), "water": its stage not watered yet (growing), "hours": hours to the next
        stage (growing; berries: until they fall), "count": berries it gives (ripe)}; None outside R/S/E."""
        at = BERRY_TREES_AT.get(games.GAMES[self.name]["game3"])
        if at is None or not 0 < tree < 128:
            return None
        b = self.bus.bytes(self.sb1() + at + 8 * tree, 8)
        berry, stage, minutes = b[0], b[1] & 0x7F, b[2] | b[3] << 8
        name = self.local(self.items[132 + berry]) if 0 < berry <= 43 and 132 + berry < len(self.items) else ""
        if not berry or stage in (0, 0x7F) or stage > 5:
            return {"berry": "", "state": "empty"}
        if stage == 5:
            return {"berry": name, "state": "ripe", "count": b[4], "hours": round(minutes / 60, 1)}
        return {"berry": name, "state": "growing", "stage": BERRY_STAGES[stage],
                "water": not b[5] >> (3 + stage) & 1, "hours": round(minutes / 60, 1)}

    def trainer(self, script):
        """An object's script (ROM pointer) -> "new" (a trainer not beaten yet: it challenges the player on sight or
        when spoken to), "beaten", or None (not a trainer battle's script)."""
        if not 0x08000000 <= script < 0x0A000000 or self.bus.u8(script) != TRAINERBATTLE:
            return None
        f = TRAINER_FLAGS_START + self.bus.u16(script + 2)
        return "beaten" if self.bus.u8(self.sb1() + self.lay["flags"] + (f >> 3)) >> (f & 7) & 1 else "new"

    def full_map(self):
        """The whole current map (map coordinates): '#' blocked, '.' walkable, 'N' person/object,
        'D' warp. Collision bits of the runtime map, warps from the map's events, exits from its
        connections (MapConnection: direction u8, offset s32, mapGroup u8, mapNum u8)."""
        key, _, _ = self.position()
        bl = self.backup_map()
        header = self.s("gMapHeader")
        layout = self.bus.u32(header)
        if key is None or bl is None or not 0x08000000 <= layout < 0x0A000000:
            return None
        w, ptr = self.bus.u32(bl), self.bus.u32(bl + 8)
        # (the runtime map's size less its margins: the layout's, but 4 times it on a Battle Pyramid floor)
        lw, lh = w - 15, self.bus.u32(bl + 4) - 14
        pyramid = lw == 4 * self.bus.u32(layout) and not games.GAMES[self.name]["game3"] == "frlg"
        data = self.bus.bytes(ptr, 2 * w * (lh + 14))
        behaviour = self.behaviours(layout)
        frlg = games.GAMES[self.name]["game3"] == "frlg"
        if not hasattr(self, "_art"):
            self._art = mapart.Gen3Art(self.bus, frlg)
        try:  # real colour of each metatile (minimap); the map works without it
            meta_rgb = self._art.colours(self.bus.u32(layout + 0x10), self.bus.u32(layout + 0x14))
        except Exception:  # noqa: BLE001
            meta_rgb = np.zeros((1024, 3), np.uint8)
        names = mapart.FRLG if frlg else mapart.EMERALD
        label = mapart.Labels()
        rows, colours, kinds, falls, elev = [], np.zeros((lh, lw, 3), np.uint8), [], [], []
        rails, slopes = [], []   # (Emerald / Ruby: Acro Bike rails and bumpy slopes, muddy slopes)
        pyramid_exit = None
        acro = []                # (the rails' behaviours: goto plans them on the Acro Bike)
        long_grass = []          # (Emerald / Ruby 0x03: a bike cannot enter it, pret IsRunningDisallowedByMetatile)
        for y in range(lh):
            row, kind = [], []
            for x in range(lw):
                i = 2 * ((y + MAP_OFFSET) * w + x + MAP_OFFSET)
                v = int.from_bytes(data[i:i + 2], "little")
                elev.append(f"{v >> 12:x}")
                b = behaviour(v & 0x3FF)
                if b == 0x13:   # waterfall: '~' too; climbed with Waterfall, slid down going south
                    falls.append((x, y))
                if pyramid and b == 0x0D:
                    # a Battle Pyramid floor's exit (the blue tile, MB_BATTLE_PYRAMID_WARP: no warp event, the
                    # floor has none): stepped on, the next floor
                    pyramid_exit = (x, y)
                mark = BEHAVIOUR_MARKS.get(b)
                if mark in ("v", "^", "<", ">") or (mark == "~" and not v & 0x0C00):
                    row.append(mark)  # (ledges carry the collision bit; water with it is a rock or the edge: '#')
                elif not frlg and b in ACRO_RAILS:
                    # Acro Bike rails / bumpy slope: they collide (CheckAcroBikeCollision) unless that bike hops them
                    row.append("#")
                    if not v & 0x0C00:
                        rails.append((x, y))
                        acro.append((x, y, b))
                else:
                    row.append("#" if v & 0x0C00 else mark or ".")
                    if not frlg and b == 0xD0 and not v & 0x0C00:
                        slopes.append((x, y))  # muddy slope: slides south (climbed only fast on the Mach Bike)
                    if not frlg and b == 0x03 and not v & 0x0C00:
                        long_grass.append((x, y))
                colours[y, x] = meta_rgb[v & 0x3FF]
                kind.append(label(names.get(b) or mapart.guess(bool(v & 0x0C00), colours[y, x])))
            rows.append(row)
            kinds.append(kind)
        objs, me = self.s("gObjectEvents"), self.player_object()
        # each 'N' as an object: its kind from its graphics id, its facing (the people's only): ObjectEvent +0x18's low
        # nibble for one spawned (1 down, 2 up, 3 left, 4 right), a template's fixed one from its movement type
        objects = []

        # (the map's object templates by local id: a spawned object's script, for the trainers; not on a Battle
        # Pyramid floor, whose trainers are drawn at random)
        events = self.bus.u32(header + 4)
        scripts = {}
        if not pyramid and 0x08000000 <= events < 0x0A000000 and 0x08000000 <= self.bus.u32(events + 4) < 0x0A000000:
            tp = self.bus.u32(events + 4)
            scripts = {self.bus.u8(tp + 24 * i): self.bus.u32(tp + 24 * i + 0x10) for i in range(min(self.bus.u8(events), 64))}

        def add(x, y, gfx, facing, movement=0, tree=0, script=0):
            kind = self.object_kind(gfx)
            berry = self.berry_tree(tree) if movement == BERRY_TREE_MOVEMENT else None
            if berry:
                objects.append({"x": x, "y": y, "kind": "berry", "facing": None, **berry})
                return
            o = {"x": x, "y": y, "kind": kind, "facing": facing if kind == "person" else None,
                 **(self.thing_name(gfx) if kind == "thing" else {})}
            fought = self.trainer(script) if kind == "person" else None
            if fought:
                o["trainer"] = fought
            objects.append(o)
        for i in range(16):
            o = objs + 0x24 * i
            if o != me and self.bus.u8(o) & 1:
                x, y = self.bus.s16(o + 0x10) - MAP_OFFSET, self.bus.s16(o + 0x12) - MAP_OFFSET
                if 0 <= y < lh and 0 <= x < lw:
                    rows[y][x] = "N"
                    kinds[y][x] = label("personnage / objet")
                    here_map = (self.bus.u8(o + 0xA), self.bus.u8(o + 9)) == key
                    add(x, y, self.bus.u8(o + 5), FACING.get(self.bus.u8(o + 0x18) & 0xF), self.bus.u8(o + 6),
                        self.bus.u8(o + 0x1D), scripts.get(self.bus.u8(o + 8), 0) if here_map else 0)
        if pyramid:
            # a Battle Pyramid floor: its trainers and items are placed at random on each floor, in SaveBlock1's
            # copy of the object templates (+0xC70, 64 of 24 bytes; the ROM's sit in the first square's corner)
            tp = self.sb1() + 0xC70
            here = {self.bus.u8(objs + 0x24 * i + 8) for i in range(16) if self.bus.u8(objs + 0x24 * i) & 1}
            for i in range(64):
                t = tp + 24 * i
                if not self.bus.u8(t):
                    break
                x, y = self.bus.s16(t + 4), self.bus.s16(t + 6)
                if self.bus.u8(t) not in here and 0 <= y < lh and 0 <= x < lw:
                    rows[y][x] = "N"
                    kinds[y][x] = label("personnage / objet")
                    add(x, y, self.bus.u8(t + 1), FACE_MOVEMENTS.get(self.bus.u8(t + 9)))
        elif 0x08000000 <= events < 0x0A000000:
            # the people and things not spawned now (only those near the camera are): the map's object templates
            # (24 bytes: localId +0, kind +2 (255 a clone), x +4, y +6, flagId +0x14) at their home tile, unless
            # their flag is set (taken items, people gone with the story)
            here = {self.bus.u8(objs + 0x24 * i + 8) for i in range(16) if self.bus.u8(objs + 0x24 * i) & 1
                    and (self.bus.u8(objs + 0x24 * i + 0xA), self.bus.u8(objs + 0x24 * i + 9)) == key}
            tp, flags = self.bus.u32(events + 4), self.sb1() + self.lay["flags"]
            for i in range(min(self.bus.u8(events), 64) if 0x08000000 <= tp < 0x0A000000 else 0):
                t = tp + 24 * i
                x, y, flag = self.bus.s16(t + 4), self.bus.s16(t + 6), self.bus.u16(t + 0x14)
                if self.bus.u8(t) in here or self.bus.u8(t + 2) == 255 or not (0 <= y < lh and 0 <= x < lw):
                    continue
                if 0 < flag < 0x4000 and self.bus.u8(flags + (flag >> 3)) >> (flag & 7) & 1:
                    continue
                rows[y][x] = "N"
                kinds[y][x] = label("personnage / objet")
                add(x, y, self.bus.u8(t + 1), FACE_MOVEMENTS.get(self.bus.u8(t + 9)), self.bus.u8(t + 9),
                    self.bus.u16(t + 0xE), self.bus.u32(t + 0x10))
        warps = []
        if 0x08000000 <= events < 0x0A000000:
            n, wp = self.bus.u8(events + 1), self.bus.u32(events + 8)
            for i in range(min(n, 64)):
                e = wp + 8 * i
                x, y = self.bus.s16(e), self.bus.s16(e + 2)
                dest = (self.bus.u8(e + 7), self.bus.u8(e + 6))
                if 0 <= y < lh and 0 <= x < lw:
                    # a warp on a blocked plain tile (behaviour 0: no door, stairs, ladder...) is never stepped into:
                    # one left in the ROM (Battle Frontier East's (21, 45) under a flower bed), a door still shut
                    # (Petalburg Gym's rooms: a wall until opened), a cave not there yet (Terra Cave); on a free one it
                    # never fires (the game wants a warp behaviour: door, mat, stairs...): FR/LG's decoys beside an
                    # exit mat, arrival spots (the Elite Four's rooms, Lavaridge Gym B1F)
                    v = int.from_bytes(data[2 * ((y + MAP_OFFSET) * w + x + MAP_OFFSET):][:2], "little")
                    if behaviour(v & 0x3FF) == 0:
                        continue
                    rows[y][x] = "D"
                    warps.append((x, y, "sortie (carte précédente)" if dest == (127, 127)
                                  else self.fr_map(dest)))
                    kinds[y][x] = label(f"passage → {warps[-1][2]}")
        if pyramid_exit:
            x, y = pyramid_exit
            rows[y][x] = "D"
            warps.append((x, y, "sortie de l'étage (case bleue : l'étage suivant)"))
            kinds[y][x] = label(f"passage → {warps[-1][2]}")
        exits = {}
        conns = self.bus.u32(header + 0xC)
        if 0x08000000 <= conns < 0x0A000000:
            count, cp = self.bus.u32(conns), self.bus.u32(conns + 4)
            for i in range(min(count, 8)):
                c = cp + 12 * i
                side = {1: "sud", 2: "nord", 3: "ouest", 4: "est"}.get(self.bus.u8(c))
                if side:
                    exits[side] = self.fr_map((self.bus.u8(c + 8), self.bus.u8(c + 9)))
        # elev: each tile's level (one hex digit), z: the player's current level (goto steps by them)
        return {"rows": ["".join(r) for r in rows], "warps": warps, "exits": exits, "falls": falls, "objects": objects,
                "rails": rails, "acro": acro, "slopes": slopes, "long_grass": long_grass,
                "colors": mapart.hex_rows(colours), "kinds": kinds, "labels": label.names,
                "elev": ["".join(elev[y * lw:(y + 1) * lw]) for y in range(lh)], "z": self.elevation()[0],
                "player_icon": self.player_icon()}

    def walk_grid(self):
        """9x10 tiles around the player (row 4, column 4): '@' player, '.' walkable, '#' blocked,
        'N' other object (NPC, item ball...). Collision bits of the runtime map (backup layout)."""
        key, px, py = self.position()
        if key is None:
            return None
        bl = self.backup_map()
        if bl is None:
            return None
        w, h, ptr = self.bus.u32(bl), self.bus.u32(bl + 4), self.bus.u32(bl + 8)
        try:
            data = self.bus.bytes(ptr, 2 * w * h)
        except ValueError:
            return None
        # beyond the map's own edges there is only the border (black void indoors): blocked, unless the
        # map has connections (routes and towns continue into the next map)
        header = self.s("gMapHeader")
        layout, connections = self.bus.u32(header), self.bus.u32(header + 0xC)
        lw, lh = (w - 15, h - 14) if 0x08000000 <= layout < 0x0A000000 else (w, h)   # (the Pyramid: see backup_map)
        try:   # water: told by its behaviour ('~', as on the whole map; with the collision bit '#')
            behaviour = self.behaviours(layout) if 0x08000000 <= layout < 0x0A000000 else None
        except Exception:  # noqa: BLE001
            behaviour = None
        # a tile at another level than the player's beside a free tile of the player's level ('#': a platform's or
        # a bridge's side, a ledge above the water seen from the water: the game blocks that step); from the water,
        # land at level 3 is the bank (ashore). Tiles reached by stairs (level 0) stay '.'
        z, surf = self.elevation()[0], self.surfing()
        rails = games.GAMES[self.name]["game3"] != "frlg"   # (Acro Bike rails: '#', as on the map)

        def other_level(x, y, m):
            if not z or m in (0, 15, z) or (surf and m == 3):
                return False
            for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if 0 <= nx < w and 0 <= ny < h:
                    v = int.from_bytes(data[2 * (ny * w + nx):2 * (ny * w + nx) + 2], "little")
                    if v >> 12 in (z, 15) and not v & 0x0C00:   # (a bridge's 15: stood on at the player's level)
                        return True
            return False
        grid = []
        for r in range(9):
            row = ""
            for c in range(10):
                mx, my = px + c - 4, py + r - 4
                x, y = mx + MAP_OFFSET, my + MAP_OFFSET
                if not (0 <= x < w and 0 <= y < h) or (not connections and not (0 <= mx < lw and 0 <= my < lh)):
                    row += "#"
                    continue
                block = int.from_bytes(data[2 * (y * w + x):2 * (y * w + x) + 2], "little")
                if behaviour and BEHAVIOUR_MARKS.get(behaviour(block & 0x3FF)) == "~" and not block & 0x0C00:
                    row += "~"
                elif behaviour and rails and behaviour(block & 0x3FF) in ACRO_RAILS:
                    row += "#"
                elif not block & 0x0C00 and other_level(x, y, block >> 12):
                    row += "#"
                else:
                    row += "#" if block & 0x0C00 else "."
            grid.append(list(row))
        objs = self.s("gObjectEvents")
        me = self.player_object()
        for i in range(16):
            o = objs + 0x24 * i
            if o == me or not self.bus.u8(o) & 1:
                continue
            ox, oy = self.bus.s16(o + 0x10) - MAP_OFFSET, self.bus.s16(o + 0x12) - MAP_OFFSET
            r, c = oy - py + 4, ox - px + 4
            if 0 <= r < 9 and 0 <= c < 10:
                grid[r][c] = "N"
        grid[4][4] = "@"
        return ["".join(r) for r in grid]

    # text and menus --------------------------------------------------------------------------
    def texts(self, finished=False):
        """Strings of the text printers (dialogue, battle messages, menus): (window, active, text)."""
        if self.lay.get("static"):
            return self.texts_rs()
        out, seen = [], set()
        field = self.callback2() == self.s("CB2_OVERWORLD") & ~1
        call = "EXECUTEMATCHCALL" in self.active_tasks()   # (the call's window covers the message box)
        # a finished call's printers: number -> where it pointed once the call was over (None: not seen since)
        dead = self.__dict__.setdefault("_call_printers", {})
        # sTextPrinters[window] keeps the last string printed letter by letter in each window. Texts
        # printed at once (menus, prompts) go through a temporary printer that is not kept: they are
        # only on the screenshot.
        for i in range(32):
            p = self.s("sTextPrinters") + 0x24 * i
            ptr = self.bus.u32(p)
            if not (0x02000000 <= ptr < 0x0A000000) or ptr in seen:
                continue
            seen.add(ptr)
            active = self.bus.u8(p + 0x1B)
            window = self.bus.u8(p + 4)
            if window == 0 and call:
                continue
            if call:
                dead[i] = None
            elif i in dead:
                if dead[i] is None:
                    dead[i] = ptr
                if dead[i] == ptr:
                    continue  # a finished call's printer: its window number is someone else's now
                del dead[i]   # (printing again)
            if not self.window_visible(window):
                continue  # closed message box, or a window of another screen
            w = self.s("gWindows") + 12 * window
            if self.bus.u8(p + 8) > 8 * self.bus.u8(w + 3) or self.bus.u8(p + 9) >= 8 * self.bus.u8(w + 4):
                continue  # its pen is out of the window: an older window of that number (a call's, under a menu)
            if not active and not field and not self.in_battle() and not finished and not self.mart_goods():
                continue   # (a Poké Mart's finished messages are shown on its goods screen)
            text = self.string_at(ptr, active)
            if text and not active and not field and ptr < 0x08000000 and text[0].islower():
                continue  # (a finished RAM text cut at its start: its buffer was reused, FRLG's item PC screen)
            if text and window == 0 and not active:
                text = self.script_message(text)
            if text:
                out.append((window, active, text))
        # two printers can point into the same buffer: keep a text only if no other one contains it
        return [t for t in out if not any(t[2] != o[2] and t[2] in o[2] for o in out)]

    def script_message(self, text):
        """The message box's finished `text`, or the whole ROM text it ends when the waiting script printed that one
        just before calling a special (its buffer was reused since: the PC menu's "PC de <player>")."""
        try:
            ptr = self.bus.u32(self.s("sGlobalScriptContext") + 8)
        except KeyError:
            return text
        if not 0x08000000 <= ptr < 0x0A000000:
            return text
        b = self.bus.bytes(ptr - 10, 10)
        if b[0] != 0x67 or b[5] != 0x66 or b[6] != 0x25 or b[9] != 0x27:
            return text
        full = self.rom_text(int.from_bytes(b[1:5], "little"))
        full = full.strip() if full else ""
        return full if full != text and full.endswith(text) else text

    def string_at(self, ptr, active):
        """The string a printer is at: from the previous terminator to currentChar, plus the rest of it
        while still printing (a finished printer's currentChar is past the terminator)."""
        try:
            back = self.bus.bytes(max(ptr - 400, ptr & 0xFF000000), min(400, ptr & 0xFFFFFF))
            tail = self.bus.bytes(ptr, 300) if active else b""
        except ValueError:
            return ""
        end = ptr
        if back.endswith(b"\xff"):
            back, end = back[:-1], ptr - 1
        head = back[back.rfind(b"\xff") + 1:]
        if 0x08000000 <= ptr < 0x0A000000 and head:
            # a ROM string after other data (no terminator before it: the PokéNav call's "…………" follows a table)
            # starts where a ROM pointer points: the farthest such address
            refs = self.rom_refs()
            i = int(np.searchsorted(refs, end - len(head)))
            if i < len(refs) and refs[i] <= end:
                head = head[int(refs[i]) - (end - len(head)):]
        # a RAM buffer may follow other data instead of a terminator: three 0x00 (spaces) in a row never
        # happen in a message, so the string starts after the last such run
        gap = head.rfind(b"\x00\x00\x00")
        if gap >= 0:
            head = head[gap + 3:]
        # a paragraph break (0xFB) clears the message box: what came before is no longer on screen. A printer that
        # stopped right after one (waiting for A) still shows the paragraph it ends; a printing one shows the rest of
        # its own paragraph, not the next ones
        if head.endswith(b"\xfb"):
            head, tail = head[:-1], b""
        elif b"\xfb" in tail:
            tail = tail[:tail.index(b"\xfb")]
        head = head[head.rfind(b"\xfb") + 1:]
        return decode(head + tail).strip()

    def rom_refs(self):
        """Sorted ROM addresses some aligned ROM word points to (where the ROM's strings start, among others)."""
        if not hasattr(self, "_rom_refs"):
            rom = self.rom_bytes()
            u = np.frombuffer(rom[:len(rom) // 4 * 4], "<u4")
            self._rom_refs = np.unique(u[(u >= 0x08000000) & (u < 0x08000000 + len(rom))])
        return self._rom_refs

    def active_tasks(self):
        names = []
        base = self.s("gTasks")
        for i in range(16):
            t = base + 0x28 * i
            if self.bus.u8(t + 4):
                f = self.bus.u32(t) & ~1
                names.append(self.funcs.get(f, f"{f:#x}"))
        return names

    def battle_yes_no(self):
        """A battle script's yes / no box (the same commands at gBattlescriptCurrInstr in R/S, E and FRLG): `yesnobox`
        0x67 ("Will AA change POKéMON?") once it reads input (gBattleCommunication[0] = 1); `yesnoboxlearnmove` 0x5A
        ("Delete a move to make room for EMBER?") and `yesnoboxstoplearningmove` 0x5B while their box shows (on the
        battle screen: its YES / NO text drawn). The cursor is gBattleCommunication[1]. None otherwise."""
        try:
            p, comm = self.bus.u32(self.s("gBattlescriptCurrInstr")), self.s("gBattleCommunication")
        except KeyError:
            return None
        op = self.bus.u8(p) if 0x08000000 <= p < 0x0A000000 else 0
        k, names = self.bus.u8(comm + 1), self.yes_no_labels() or ["YES", "NO"]
        if op == 0x67 and self.bus.u8(comm) == 1:
            pass
        elif not (op in (0x5A, 0x5B) and self.callback2() == self.s("BattleMainCB2") & ~1 and any(
                t.upper().split("\n") == [n.upper() for n in names] for _, _, t in self.texts())):
            return None
        return f"yes_no (cursor {k + 1}/2 = {names[k]} ; {' / '.join(names)})" if k < 2 else None

    def rs_forget_move(self):
        """Ruby / Sapphire: the summary screen in its select move mode (a fifth move to learn): its struct at 0x02018000
        {party +0, monIndex +9, mode +0xB = 2, selectedMoveIndex +0x79}, the new move gMoveToLearn:
        `forget_move (cursor 1/5 = SCRATCH ; SCRATCH / ... / EMBER ; ...)`. None in the other modes."""
        s = 0x02018000
        mons = self.bus.u32(s)
        if self.bus.u8(s + 0xB) != 2 or not 0x02000000 <= mons < 0x03008000:
            return None
        m, new = self.pokemon(mons + 100 * self.bus.u8(s + 9)), self.bus.u16(self.s("gMoveToLearn"))
        if not m or not 0 < new < len(self.moves):
            return None
        labels, k = [mv["name"] for mv in m["moves"]] + [self.local(self.moves[new])], self.bus.u8(s + 0x79)
        if k >= len(labels):
            return None
        return (f"forget_move (cursor {k + 1}/{len(labels)} = {labels[k]} ; {' / '.join(labels)} ; press \"a\" : "
                f"oublier ce move (le dernier : ne pas apprendre {labels[-1]}), \"b\" : ne pas l'apprendre)")

    def battle_controller(self):
        return self.funcs.get(self.bus.u32(self.s("gBattlerControllerFuncs")) & ~1, "")

    # field message box, menus / intro speech, battle text
    RS_WINDOWS = ("gFieldMessageBoxWindow", "gMenuWindow", "gWindowTemplate_Contest_MoveDescription")
    RS_WAIT_BUTTON = 8  # struct Window state (u8 +0x16): 0 unused, 1-3 / 5... printing, 8 waits for A

    def rs_windows(self):
        """Ruby / Sapphire: (index, address) of each text window that has a text and some tile of its area drawn."""
        out = []
        battle = self.in_battle()
        for i, sym in enumerate(self.RS_WINDOWS):
            if battle and i < 2:  # the field windows keep their last text under the battle screen
                continue
            try:
                w = self.s(sym)
            except KeyError:
                continue
            ptr, tpl = self.bus.u32(w + 0x20), self.bus.u32(w + 0x2C)
            if not (0x02000000 <= ptr < 0x0A000000 and 0x02000000 <= tpl < 0x0A000000):
                continue
            bg = self.bus.u8(tpl)
            left, top, width, height = (self.bus.u8(w + k) for k in (7, 8, 9, 10))
            # the window often spans the whole screen (the message box is its bottom rows): any drawn row
            if any(self.area_drawn(bg, left, row, width, 1) for row in range(top, top + height)):
                # the menu window: its last text's row (pen at u16 +0x12 / +0x14, pixels), a closed yes / no box's
                # "NO" is not read under the next message
                x, y = self.bus.u16(w + 0x12) // 8, self.bus.u16(w + 0x14) // 8
                if i == 1 and x < 30 and y < 20 and not self.area_drawn(bg, x, y, 3, 1):
                    continue
                out.append((i, w))
        return out

    def rs_state(self, w):
        """'wait' (A wanted), 'print' (still drawing) or '' (done / unused) for an RS window."""
        state = self.bus.u8(w + 0x16)
        if state == self.RS_WAIT_BUTTON:
            return "wait"
        if not state:
            return ""
        try:
            at = self.bus.u8(self.bus.u32(w + 0x20) + self.bus.u16(w + 0x1E))
        except ValueError:
            return ""
        return "" if at == 0xFF else "print"

    def text_printing(self):
        """Some text is still being drawn."""
        if self.lay.get("static"):
            return any(self.rs_state(w) == "print" for _, w in self.rs_windows())
        base = self.s("sTextPrinters")
        for i in range(32):
            p = base + 0x24 * i
            if self.bus.u8(p + 0x1B) and self.bus.u8(p + 0x1C) == 0:  # active, state 0 = handle char
                return True
        return False

    def text_waiting(self):
        """A text printer / window waits for A."""
        if self.lay.get("static"):
            return any(self.rs_state(w) == "wait" for _, w in self.rs_windows())
        base = self.s("sTextPrinters")
        for i in range(32):
            p = base + 0x24 * i
            if self.bus.u8(p + 0x1B) and self.bus.u8(p + 0x1C) != 0:
                return True
        return False

    def message_box_visible(self):
        if self.lay.get("static"):
            return any(i == 0 for i, _ in self.rs_windows())
        return self.window_visible(0)  # window 0 = message box

    def rs_question(self):
        """Ruby / Sapphire, a yes / no box up outside the scripts (the clock's "Is this the correct time?"): the
        question was printed in the menu window, then the box's labels over its pointer; it is left only in the
        tiles. The code that gave the running task its function keeps, in the same literal pool as that function's
        address, the question's address: a ROM text ending with "?" near the word (task function | 1). None when
        there is none, or when a window already shows a question."""
        mc = self.menu_cursor()
        if not mc or mc[1] != 2:
            return None
        rom = self.rom_bytes()
        if not rom:
            return None
        if not hasattr(self, "_rs_questions"):
            self._rs_questions = {}
        base = self.s("gTasks")
        for i in range(16):
            t = base + 0x28 * i
            if not self.bus.u8(t + 4):
                continue
            f = self.bus.u32(t) & ~1
            if f not in self._rs_questions:
                found = None
                key = (f | 1).to_bytes(4, "little")
                k = rom.find(key)
                while k >= 0 and found is None:
                    if k % 4 == 0:
                        for j in range(max(0, k - 0x20), min(len(rom) - 4, k + 0x20), 4):
                            v = int.from_bytes(rom[j:j + 4], "little")
                            text = self.rom_text(v) if 0x08000000 <= v < 0x08000000 + len(rom) else None
                            if text and text.rstrip().endswith("?") and len(text) > 8:
                                found = text.replace("\n", " ").strip()
                                break
                    k = rom.find(key, k + 1)
                self._rs_questions[f] = found
            if self._rs_questions[f]:
                return self._rs_questions[f]
        # else the field box's buffer (the save's "Would you like to save the game?": copied there, then printed
        # through the menu window; the field box's own index is left from its last text)
        try:
            raw = self.bus.bytes(self.bus.u32(self.s("gFieldMessageBoxWindow") + 0x20), 300)
        except (KeyError, ValueError):
            return None
        end = raw.find(b"\xff")
        text = decode(raw[raw.rfind(b"\xfb", 0, max(end, 0)) + 1:end]).replace("\n", " ").strip() if end > 0 else ""
        return text if text.endswith("?") and len(text) > 8 else None

    def yes_no_labels(self):
        """The yes / no box's two labels: the ROM's "YES\\nNO" text (French "OUI\\nNON") that the code points to
        (other copies are not used); [] when not found."""
        if not hasattr(self, "_yes_no"):
            self._yes_no = []
            rom = self.rom_bytes()

            def enc(s):   # (capitals and a line break: the Gen 3 charset)
                return bytes(0xBB + ord(c) - 65 if c != "\n" else 0xFE for c in s) + b"\xff"
            for word in ("OUI\nNON", "YES\nNO"):
                e = enc(word)
                i = rom.find(e)
                while i >= 0:
                    if (0x08000000 + i).to_bytes(4, "little") in rom:
                        self._yes_no = word.split("\n")
                        return self._yes_no
                    i = rom.find(e, i + 1)
        return self._yes_no

    def rs_yes_no(self):
        return self.rs_labels(2)

    def rs_labels(self, count):
        """Ruby / Sapphire, a small menu box (yes / no, the intro's boy / girl and names): its labels, top
        first. Each label is printed alone in the menu window, the last one stays its text (its index just past
        it), and the box's labels follow each other in the ROM: the `count` strings ending with that one.
        [] when not known."""
        try:
            w = self.s("gMenuWindow")
        except KeyError:
            return []
        p, idx = self.bus.u32(w + 0x20), self.bus.u16(w + 0x1E)
        rom = self.rom_bytes()
        o = p - 0x08000000
        if not 2 <= o < len(rom) or rom[o - 1] != 0xFF:
            return []
        last = self.rom_text(p)
        if not last or idx != rom.index(b"\xff", o) - o + 1:
            return []
        out, end = [last], o - 1
        while len(out) < count:
            start = rom.rfind(b"\xff", max(0, end - 24), end) + 1
            if start <= 0:
                return []
            t = self.rom_text(0x08000000 + start)
            if not t:
                return []
            out.insert(0, t)
            end = start - 1
        if any(len(t) > 14 or "\n" in t for t in out):
            return []
        return out

    def texts_rs(self):
        """Ruby / Sapphire: struct Window {.., state 0x16, textIndex 0x1E, text 0x20, .., template 0x2C} of the field
        message box, the menu window and the battle text box; the template gives the background, the window its
        tilemap area."""
        out = self.texts_rs_windows()
        # a question left only in the tiles (the clock's): it replaces the field box's stale text under that screen
        if not any(t.rstrip().endswith("?") for _, _, t in out):
            q = self.rs_question()
            if q:
                field = self.callback2() == self.s("CB2_OVERWORLD") & ~1
                out = [(0, 1, q)] + [x for x in out if x[0] != 0 or field]
        return out

    def texts_rs_windows(self):
        out = []
        for i, w in self.rs_windows():
            ptr = self.bus.u32(w + 0x20)
            idx = self.bus.u16(w + 0x1E)
            try:
                full = self.bus.bytes(ptr, 600)
            except ValueError:
                continue
            end = full.find(b"\xff")
            end = len(full) if end < 0 else end
            # the paragraph being printed (0xFB clears the box): from the previous break to the next one
            start = full.rfind(b"\xfb", 0, min(idx, end)) + 1
            stop = full.find(b"\xfb", min(idx, end))
            text = decode(full[start:stop if 0 <= stop < end else end]).strip()
            # a window left pointing at a reused buffer (the menu window on the field) reads as noise
            ink = [ch for ch in text if not ch.isspace()]
            plain = sum(ch.isalnum() or ch in ".,!?'’…-:/()" for ch in ink)
            if ink and idx <= end + 1 and plain >= 0.85 * len(ink) and "     " not in text:
                out.append((i, int(self.bus.u16(w + 0x16) != 0), text))
        return out

    def area_drawn(self, bg, left, top, width, height):
        """Some tile of this area of the background's tilemap is drawn (a closed box is cleared)."""
        if bg > 3 or not width or not self.bus.u16(0x04000000) >> (8 + bg) & 1:  # DISPCNT: background enabled?
            return False
        sbb = (self.bus.u16(0x04000008 + 2 * bg) >> 8) & 0x1F  # BGxCNT: screen base block
        row = self.bus.bytes(0x06000000 + sbb * 0x800 + 2 * (32 * (top + height // 2) + left), 2 * width)
        return any(int.from_bytes(row[i:i + 2], "little") & 0x3FF for i in range(0, len(row), 2))

    def window_exists(self, window):
        return window < 32 and self.bus.u32(self.s("gWindows") + 12 * window + 8) != 0

    def window_visible(self, window):
        """The window exists and its area of the background tilemap is drawn (a closed message box keeps
        its window but its tiles are cleared). Window template: bg, tilemapLeft, tilemapTop, width, height."""
        if not self.window_exists(window):
            return False
        w = self.s("gWindows") + 12 * window
        bg, left, top, width, height = (self.bus.u8(w + k) for k in range(5))
        if bg > 3 or not self.bus.u16(0x04000000) >> (8 + bg) & 1:  # DISPCNT: background enabled?
            return False
        sbb = (self.bus.u16(0x04000008 + 2 * bg) >> 8) & 0x1F  # BGxCNT: screen base block
        y = top + height // 2
        row = self.bus.bytes(0x06000000 + sbb * 0x800 + 2 * (32 * y + left), 2 * width)
        drawn = [(left + i // 2, int.from_bytes(row[i:i + 2], "little") & 0x3FF) for i in range(0, len(row), 2)]
        drawn = [(x, tile) for x, tile in drawn if tile]
        if not drawn:
            return False
        # (columns another existing window of this background covers, its frame included, are its tiles unless they
        # are this window's own (baseBlock +6, one tile each): the mailbox's mail list over the closed message box's
        # middle row; a PokéNav call's window is drawn over the message box's area)
        base = self.bus.u16(w + 6)
        table = self.bus.bytes(self.s("gWindows"), 12 * 32)
        for k in range(32):
            t = table[12 * k:12 * k + 12]
            if k != window and int.from_bytes(t[8:12], "little") and t[0] == bg and t[2] - 1 <= y <= t[2] + t[4]:
                drawn = [(x, tile) for x, tile in drawn
                         if not t[1] - 1 <= x <= t[1] + t[3] or base <= tile < base + width * height]
                if not drawn:
                    return False
        return True

    def menu_cursor(self):
        """Standard menus (yes/no, multichoice, start menu...) share sMenu {left, top, cursorPos,
        minCursorPos, maxCursorPos, windowId, ...}; one is open while its window exists.
        Returns (cursor, number of options) or None."""
        try:
            m = self.s("gMenu" if self.lay.get("static") else "sMenu")
        except KeyError:
            return None
        if self.lay.get("static"):  # Ruby / Sapphire: struct Menu {left, top, cursorPos, min, max, width, height}
            left, top, width, height = (self.bus.u8(m + k) for k in (0, 1, 5, 6))
            # yes / no boxes leave width and height at 0: their top-left corner then
            if not self.area_drawn(0, left, top, max(width, 1), max(height, 1)):
                return None
            # gMenu stays after its box is gone: a box is there when its left border is (the same tile at its
            # first two rows, not the one beside it); the trainer card drew its own text there ("choice")
            if not self.rs_frame(left, top):
                return None
        else:
            window = self.bus.u8(m + 5)
            if window == 0 or not self.window_visible(window):
                return None
        cursor, lo, hi = (int.from_bytes(bytes([self.bus.u8(m + k)]), "little", signed=True) for k in (2, 3, 4))
        if not (0 <= lo <= cursor <= hi < 16):
            return None
        return cursor - lo, hi - lo + 1

    def screen_black(self):
        """The backgrounds' palette is all black (a fade: the battle's transition, a door): a menu box still in the
        tilemap is not on screen (Sapphire's first battle: the starter's YES / NO read as a choice on black)."""
        return not any(self.bus.bytes(0x05000000, 0x200))

    def rs_frame(self, left, top):
        """Ruby / Sapphire: BG0's tiles at (left, top), (left, top + 1), (left + 1, top) look like a box's left
        border (the start menu, yes / no: tile 0x25E twice, then a letter)."""
        if left > 30 or top > 18:
            return False
        sbb = (self.bus.u16(0x04000008) >> 8) & 0x1F

        def tile(x, y):
            return self.bus.u16(0x06000000 + sbb * 0x800 + 2 * (32 * y + x)) & 0x3FF
        t = tile(left, top)
        return bool(t) and tile(left, top + 1) == t and tile(left + 1, top) != t

    def rom_bytes(self):
        if not hasattr(self, "_rom"):
            try:
                self._rom = games.rom_path(self.name).read_bytes()
            except OSError:
                self._rom = b""
        return self._rom

    def rom_text(self, v):
        """A text of the ROM at the address v (0x08...), decoded; None when there is none."""
        rom = self.rom_bytes()
        o = v - 0x08000000
        if not 0 <= o < len(rom):
            return None
        e = rom.find(b"\xff", o, o + 64)
        return decode(rom[o:e + 1]) if e > 0 else None

    def menu_actions(self, first, second):
        """Address of a ROM table of {text, function} (8 bytes an entry) whose first two texts are `first` and
        `second` (compared without accents, in capitals); 0 when there is none."""
        rom = self.rom_bytes()
        u = np.frombuffer(rom[:len(rom) // 4 * 4], "<u4")
        ptr = (u >= 0x08000000) & (u < 0x08000000 + len(rom))
        odd = (u & 1) == 1
        cand = np.flatnonzero(ptr[:-3] & ptr[1:-2] & odd[1:-2] & ptr[2:-1] & ptr[3:] & odd[3:]).tolist()

        def plain(s):
            return (s or "").upper().replace("É", "E").replace("é", "E")
        for c in cand:
            if plain(self.rom_text(int(u[c]))) == first and plain(self.rom_text(int(u[c + 2]))) == second:
                return 0x08000000 + 4 * c
        return 0

    def start_menu_labels(self):
        """The start menu's entries, top first ([] when not known): the game keeps the actions it shows (their
        numbers) in RAM; their texts are in a ROM table {text, function} found by its first two texts (POKéDEX,
        POKéMON); an empty text is the player's name."""
        fr = self.lay.get("badge1") == 0x820   # (FireRed / LeafGreen: their own names)
        try:
            n = self.bus.u8(self.s("sNumStartMenuItems" if fr else "sNumStartMenuActions"))
            at = self.s("sStartMenuOrder" if fr else "sCurrentStartMenuActions")
        except KeyError:
            return []
        if not 0 < n <= 10:
            return []
        if not hasattr(self, "_start_table"):
            self._start_table = self.menu_actions("POKEDEX", "POKEMON")
        if not self._start_table:
            return []
        out = []
        for a in self.bus.bytes(at, n):
            if a > 12:
                return []
            t = self.rom_text(int.from_bytes(self.rom_bytes()[self._start_table - 0x08000000 + 8 * a:][:4], "little"))
            out.append(t if t else decode(self.bus.bytes(self.sb2(), 8)) if t == "" else "?")
        return out

    # the scripts' multichoice lists: a ROM table of {list, count} (8 bytes an entry), the list {text, function};
    # found by the counts of its first lists, the same in every language (from pret's English tables)
    MULTI_SIGNS = {"emerald": [3, 1, 3, 4, 6, 3, 4, 4, 1, 1, 1, 4, 2, 6, 2, 1],
                   "firered": [2, 5, 4, 2, 2, 2, 3, 3, 3, 4, 1, 1, 1, 2, 6, 6],
                   "ruby": [3, 1, 3, 4, 6, 3, 4, 4, 1, 1, 1, 1, 2, 6, 2, 1]}

    def multi_table(self):
        if not hasattr(self, "_multi_table"):
            self._multi_table = 0
            family = "ruby" if self.lay.get("static") else "firered" if self.lay.get("badge1") == 0x820 else "emerald"
            sign = self.MULTI_SIGNS[family]
            rom = self.rom_bytes()
            u = np.frombuffer(rom[:len(rom) // 4 * 4], "<u4")
            n = len(u) - 2 * len(sign)
            ok = (u[1:n + 1] == sign[0]) & (u[:n] >= 0x08000000) & (u[:n] < 0x08000000 + len(rom))
            for k, c in enumerate(sign[1:], 1):
                ok &= u[1 + 2 * k:n + 1 + 2 * k] == c
            hits = np.flatnonzero(ok)
            if len(hits):
                self._multi_table = 0x08000000 + 4 * int(hits[0])
        return self._multi_table

    def multichoice_id(self):
        """The number of the multichoice list on screen: the script command that drew it is just before the
        script's pointer (multichoice 0x6F: left, top, id, ignoreB; multichoicedefault 0x70 and multichoicegrid
        0x71: left, top, id, ...); else the multichoice task's data[7] (Emerald, FireRed). None when not known
        (a menu built by the game's code: the PC...)."""
        for sym in ("sGlobalScriptContext", "sScriptContext1"):
            try:
                ptr = self.bus.u32(self.s(sym) + 8)
            except KeyError:
                continue
            if 0x08000000 <= ptr < 0x0A000000:
                b = self.bus.bytes(ptr - 6, 6)
                if b[1] == 0x6F:
                    return b[4]
                if b[0] in (0x70, 0x71):
                    return b[3]
        try:
            base = self.s("gTasks")
        except KeyError:
            return None
        for i in range(0 if self.lay.get("static") else 16):
            t = base + 0x28 * i
            if self.bus.u8(t + 4) and "MULTICHOICE" in self.funcs.get(self.bus.u32(t) & ~1, ""):
                return self.bus.u16(t + 8 + 14)
        return None

    # the PC menu's special (pret gSpecials: ScriptMenu_CreatePCMultichoice, FRLG CreatePCMenu)
    PC_SPECIAL = {"emerald": 0x109, "firered": 0x106, "ruby": 0x106}

    def script_special(self):
        """The special a waiting script called (`special n` 0x25 n, then `waitstate` 0x27: the pointer just past them);
        None when the script is elsewhere."""
        for sym in ("sGlobalScriptContext", "sScriptContext1"):
            try:
                ptr = self.bus.u32(self.s(sym) + 8)
            except KeyError:
                continue
            if 0x08000000 <= ptr < 0x0A000000:
                b = self.bus.bytes(ptr - 4, 4)
                if b[0] == 0x25 and b[3] == 0x27:
                    return b[1] | b[2] << 8
        return None

    def pc_strings(self):
        """The PC menu's ROM strings (offsets): someone's PC, Lanette's / Bill's PC, the player's PC (with the {PLAYER}
        placeholder FD 01), hall of fame, log off, then FRLG's Prof. Oak's PC; and the flag that shows the second one
        (the word before a pointer to it in the menu function's literal pool). ([], None) when not found."""
        if not hasattr(self, "_pc_strings"):
            self._pc_strings, rom = ([], None), self.rom_bytes()
            i = rom.find(b"\xfd\x01")
            while i >= 0:
                s = rom.rfind(b"\xff", max(0, i - 16), i) + 1
                e = rom.find(b"\xff", i, i + 16)
                p1 = rom.rfind(b"\xff", max(0, s - 18), s - 1) + 1 if s > 0 else 0
                p0 = rom.rfind(b"\xff", max(0, p1 - 18), p1 - 1) + 1 if p1 > 0 else 0
                if s > 0 and e > 0 and p0 > 0 and all(b"\xca\xbd" in rom[a:b] for a, b in ((s, e), (p1, s), (p0, p1))):
                    offs, o = [p0, p1, s], e + 1
                    for _ in range(3):
                        offs.append(o)
                        o = rom.index(b"\xff", o) + 1
                    flag, word, k = None, (0x08000000 + p1).to_bytes(4, "little"), rom.find((0x08000000 + p1).to_bytes(4, "little"))
                    while k >= 0 and flag is None:
                        if k % 4 == 0 and 0x800 <= int.from_bytes(rom[k - 4:k], "little") < 0x900:
                            flag = int.from_bytes(rom[k - 4:k], "little")
                        k = rom.find(word, k + 1)
                    self._pc_strings = (offs, flag)
                    break
                i = rom.find(b"\xfd\x01", i + 2)
        return self._pc_strings

    PLAYER_PC_SPECIALS = {"emerald": (0xFC, 0xFD), "firered": (0xF9, 0xFA), "ruby": (0xF9, 0xFA)}

    def player_pc_tables(self):
        """ROM: the player PC's top menu and item storage menu, lists of (text address, function address); ([], [])
        when not found."""
        if not hasattr(self, "_player_pc"):
            self._player_pc, rom = ([], []), self.rom_bytes()
            frlg = self.lay.get("badge1") == 0x820
            pat, n = (bytes([0, 1, 2, 0, 1, 2, 0, 0]), 3) if frlg else (bytes([0, 1, 2, 3, 0, 1, 3, 0]), 4)
            i = rom.find(pat)
            while i >= 0 and i % 4:
                i = rom.find(pat, i + 1)

            def table(o):
                out = []
                for k in range(n):
                    t, f = (int.from_bytes(rom[o + 8 * k + j:o + 8 * k + j + 4], "little") for j in (0, 4))
                    if not (0x08000000 <= t < 0x08000000 + len(rom) and f & 1 and 0x08000000 <= f < 0x08000000 + len(rom)):
                        return []
                    out.append((t, f & ~1))
                return out
            if i >= 8 * n:
                top, storage = table(i - 8 * n), table(i + 8)
                if top and storage:
                    self._player_pc = (top, storage)
        return self._player_pc

    def mail_options(self):
        """ROM: the PC mailbox's mail submenu (read, move to bag, give, cancel) as (text, function) x 4: the table after
        the item storage menu's and the new game's PC items ({POTION, 1}, {NONE, 0}: 0D 00 01 00 00 00 00 00), the same
        in the 8 ROMs; [] when not found."""
        if not hasattr(self, "_mail_options"):
            self._mail_options, rom = [], self.rom_bytes()
            storage = self.player_pc_tables()[1]
            if storage:
                t, f = storage[0]
                o = rom.find(t.to_bytes(4, "little") + (f | 1).to_bytes(4, "little"))
                k = rom.find(bytes([0x0D, 0, 1, 0, 0, 0, 0, 0]), o, o + 8 * len(storage) + 0x40) if o >= 0 else -1
                out = []
                for j in range(4 if k >= 0 else 0):
                    t, f = (int.from_bytes(rom[k + 8 + 8 * j + i:k + 12 + 8 * j + i], "little") for i in (0, 4))
                    if not (self.rom_text(t) and f & 1 and 0x08000000 <= f < 0x08000000 + len(rom)):
                        out = []
                        break
                    out.append((t, f & ~1))
                self._mail_options = out
        return self._mail_options

    MAIL_OFFSETS = {"emerald": 0x2BE0, "firered": 0x2CD0, "ruby": 0x2B4C}   # (SaveBlock1 mail[16], 36 bytes each)

    def easy_chat_groups(self):
        """ROM: the easy chat word groups, found by their content (the 22 groups and their word ids are the same in every
        game and language): Emerald / FRLG a table of 22 {words, u16 numWords, u16 numEnabled}, group 0 the 202 species
        (a u16 list), a word group's words {text, alphabetical order, enabled} 12 bytes each; Ruby / Sapphire 22 pointers
        to the groups' data laid back to back (202 species u16, ..., Move1 153 u16, Move2 194 u16), a word group's words
        strings one after another. ("struct" | "strings", table address); (None, 0) when not found."""
        if not hasattr(self, "_easy_chat"):
            self._easy_chat, rom = (None, 0), self.rom_bytes()
            u = np.frombuffer(rom[:len(rom) // 4 * 4], "<u4").astype(np.int64)
            inrom = (u >= 0x08000000) & (u < 0x08000000 + len(rom))
            if self.lay.get("static"):
                d = np.diff(u)
                for c in np.flatnonzero(inrom[:-22] & (d[:-21] == 0x194)).tolist():
                    if inrom[c:c + 22].all() and u[c + 19] - u[c + 18] == 0x132 and u[c + 20] - u[c + 19] == 0x184:
                        self._easy_chat = ("strings", 0x08000000 + 4 * c)
                        break
            else:
                lo, hi = u & 0xFFFF, u >> 16
                for c in np.flatnonzero(inrom[:-1] & (lo[1:] == 202) & (hi[1:] <= 202)).tolist():
                    k, w = np.arange(22) * 2 + c, (int(u[c + 2]) - 0x08000000) // 4   # (w: group 1's first word)
                    if k[-1] + 1 < len(u) and inrom[k].all() and ((lo[k + 1] > 0) & (lo[k + 1] <= 600)
                                                                    & (hi[k + 1] <= lo[k + 1])).all() and inrom[w]:
                        self._easy_chat = ("struct", 0x08000000 + 4 * c)
                        break
        return self._easy_chat

    def easy_chat_word(self, w):
        """An easy chat word (group << 9 | index) as the game prints it: species (groups 0 and 21) and moves (18, 19) by
        their names, the other groups from the ROM's word lists; "???" when it is no word of its group (the game's own
        check: the index in the group's list, or below its count); "" for the empty word 0xFFFF."""
        if w == 0xFFFF:
            return ""
        kind, t = self.easy_chat_groups()
        group, index, rom = w >> 9, w & 0x1FF, self.rom_bytes()
        if not t or group >= 22:
            return "???"

        def u32(a):
            return int.from_bytes(rom[a - 0x08000000:a - 0x08000000 + 4], "little")
        if kind == "struct":
            p, n = u32(t + 8 * group), u32(t + 8 * group + 4) & 0xFFFF
        else:
            p = u32(t + 4 * group)
            n = ((u32(t + 4 * group + 4) if group < 21 else t) - p) // 2
        if not 0x08000000 <= p < 0x08000000 + len(rom):
            return "???"
        o = p - 0x08000000
        if group in (0, 18, 19, 21):
            if index not in np.frombuffer(rom[o:o + 2 * n], "<u2").tolist():
                return "???"
            table = self.species if group in (0, 21) else self.moves
            return self.local(table[index]) if index < len(table) else "???"
        if kind == "struct":
            return self.rom_text(u32(p + 12 * index)) or "???" if index < n else "???"
        end = u32(t + 4 * group + 4) - 0x08000000 if group < 21 else t - 0x08000000
        for _ in range(index):
            o = rom.find(b"\xff", o, end) + 1
            if not 0 < o < end:
                return "???"
        e = rom.find(b"\xff", o, end)
        return decode(rom[o:e + 1]) if e >= 0 else "???"

    def mail_message(self, mail, words=9):
        """A mail's message (struct Mail: 9 easy chat words at +0), its first `words` words, the empty ones left out."""
        out = [self.easy_chat_word(self.bus.u16(mail + 2 * i)) for i in range(9)]
        out = [w for w in out if w]
        return " ".join(out[:words]) + ("…" if len(out) > words else "")

    def mail_screen(self):
        """The mail on the read screen (its address), None elsewhere. The screen's struct (Emerald *sMailRead, FRLG
        *sMailViewResources, Ruby / Sapphire at gSharedMem) holds its exit callback, its own callback and the mail's
        pointer one after another (Emerald +0x20C, FRLG +0xDC, Ruby / Sapphire +0xEC); gMain.callback2 is then a function
        of the mail code just before that callback (0x4C-0x5C before it)."""
        try:
            if self.lay.get("static"):
                base, off = 0x02000000, 0xEC
            else:
                frlg = self.lay.get("badge1") == 0x820
                base, off = self.bus.u32(self.s("sMailViewResources" if frlg else "sMailRead")), 0xDC if frlg else 0x20C
        except KeyError:
            return None
        if not 0x02000000 <= base < 0x0203C000:
            return None
        cb, mail = self.bus.u32(base + off + 4) & ~1, self.bus.u32(base + off + 8)
        if not (0 < cb - self.callback2() <= 0x100 and 0x02000000 <= mail < 0x0203FFDC):
            return None
        return mail

    def mail_read(self):
        """The read screen's menu label: `mail_read (LETTRE ORANJ de Claude : « MERCI BIEN! ... » ; A ou B : fermer)`."""
        mail = self.mail_screen()
        if mail is None:
            return None
        item, writer = self.bus.u16(mail + 0x20), decode(self.bus.bytes(mail + 0x12, 8)) or "?"
        kind = self.local(self.items[item]) if 0 < item < len(self.items) else "lettre"
        return f"mail_read ({kind} de {writer} : « {self.mail_message(mail) or '(vide)'} » ; press \"b\" : fermer)"

    def mailbox_list(self):
        """The PC mailbox's mail list (Emerald / FRLG: a ListMenu, its struct in a task's data: items +0, totalItems
        +0xC, scrollOffset +0x18, selectedRow +0x1A; the mails' entries {one empty ROM name, i}, then {cancel, -2}):
        `pc_mailbox (cursor 1/2 = Claude (LETTRE ORANGE) ; ... / RETOUR)`, each mail by its writer (what the list
        prints: SaveBlock1 mail[6 + i].playerName +0x12, the list is compacted) and its item (+0x20); None when not that
        list (the item lists name their entries in RAM). Ruby / Sapphire: gMenu's box at column 20 with one entry more
        than the mails, the item storage task not running (its list's box is at column 15)."""
        family = "ruby" if self.lay.get("static") else "firered" if self.lay.get("badge1") == 0x820 else "emerald"
        rom_end, base = 0x08000000 + len(self.rom_bytes()), self.s("gTasks")
        mails = self.sb1() + self.MAIL_OFFSETS[family] + 36 * 6

        def label(j):
            a = mails + 36 * j
            item, writer = self.bus.u16(a + 0x20), decode(self.bus.bytes(a + 0x12, 8)) or "?"
            words = self.mail_message(a, 3)   # (the message's first words)
            words = f" « {words} »" if words else ""
            return f"{writer} ({self.local(self.items[item])}){words}" if 0 < item < len(self.items) else writer + words
        if family == "ruby":
            mc, count = self.menu_cursor(), sum(1 for j in range(10) if self.bus.u16(mails + 36 * j + 0x20))
            if not count or not mc or mc[1] != count + 1 or self.bus.u8(self.s("gMenu")) != 20 \
                    or "ITEMSTORAGE" in " ".join(self.active_tasks()):
                return None
            labels = [label(j) for j in range(count)] + [self.rom_text(self.mail_options()[-1][0]) or "?"
                                                         if self.mail_options() else "?"]
            return f"pc_mailbox (cursor {mc[0] + 1}/{mc[1]} = {labels[mc[0]]} ; {' / '.join(labels)})"
        for i in range(16):
            t = base + 0x28 * i
            if not self.bus.u8(t + 4):
                continue
            d = t + 8
            items, n = self.bus.u32(d), self.bus.u16(d + 0xC)
            if not (0x02000000 <= items < 0x02040000 and 2 <= n <= 11):
                continue
            entries = [(self.bus.u32(items + 8 * j), self.bus.u32(items + 8 * j + 4)) for j in range(n)]
            empty = entries[0][0]
            if entries[-1][1] != 0xFFFFFFFE or any(p != empty or ident != j for j, (p, ident) in enumerate(entries[:-1])) \
                    or not 0x08000000 <= empty < rom_end or self.bus.u8(empty) != 0xFF:
                continue
            labels = [label(j) for j in range(n - 1)] + [self.rom_text(entries[-1][0]) or "?"]
            k = self.bus.u16(d + 0x18) + self.bus.u16(d + 0x1A)
            if k < n:
                return f"pc_mailbox (cursor {k + 1}/{n} = {labels[k]} ; {' / '.join(labels)})"
            return f"pc_mailbox ({' / '.join(labels)})"
        return None

    # Poké Marts: the script waits just after `pokemart` (0x86) and its goods list's address while the shop is open; the
    # shop's tasks: its menu (BUY / SELL / QUIT), the goods list, the quantity box (Ruby / Sapphire, then E / FRLG)
    SHOP_TASKS = {True: ("TASK_DOBUYSELLMENU", "SHOP_DOCURSORACTION", "SHOP_PRINTPRICE"),
                  False: ("TASK_SHOPMENU", "TASK_BUYMENU", "TASK_BUYHOWMANYDIALOGUEHANDLEINPUT")}

    def mart_goods(self):
        """The open Poké Mart's goods (the script's list: u16 item ids up to 0, ROM), the list's address and whether it is
        a decoration shop (`pokemartdecoration` 0x87 / 0x88: decoration ids); None when no Mart is open."""
        for sym in ("sGlobalScriptContext", "sScriptContext1"):
            try:
                ptr = self.bus.u32(self.s(sym) + 8)
            except KeyError:
                continue
            if not 0x08000005 <= ptr < 0x0A000000:
                return None
            b = self.bus.bytes(ptr - 5, 5)
            at, rom = int.from_bytes(b[1:5], "little"), self.rom_bytes()
            if b[0] not in (0x86, 0x87, 0x88) or not 0 <= at - 0x08000000 < len(rom) - 128:
                return None
            ids = np.frombuffer(rom[at - 0x08000000:at - 0x08000000 + 128], "<u2").tolist()
            return (ids[:ids.index(0)], at, b[0] != 0x86) if 0 in ids[1:] else None
        return None

    def decorations(self):
        """ROM gDecorations (Ruby / Sapphire, Emerald): 32 bytes an entry {id, name[16], permission, shape, category,
        u16 price +20, description +24, tiles +28}, entry k has the id k: found by those ids; 0 when none (FRLG)."""
        if not hasattr(self, "_decorations"):
            self._decorations, rom = 0, self.rom_bytes()
            b = np.frombuffer(rom, np.uint8)
            n = len(rom) - 32 * 121
            if n > 0:
                cand = np.flatnonzero((b[:n:4] == 0) & (b[32:n + 32:4] == 1) & (b[64:n + 64:4] == 2) & (b[96:n + 96:4] == 3))
                for c in (4 * cand).tolist():
                    if all(rom[c + 32 * k] == k and rom[c + 32 * k + 27] == 0x08 for k in range(1, 120)):
                        self._decorations = 0x08000000 + c
                        break
        return self._decorations

    def decoration(self, k):
        """(name, price) of the decoration k; None when not known."""
        table, rom = self.decorations(), self.rom_bytes()
        if not table or not 0 < k < 121:
            return None
        o = table - 0x08000000 + 32 * k
        return decode(rom[o + 1:o + 17].split(b"\xff")[0] + b"\xff"), int.from_bytes(rom[o + 20:o + 22], "little")

    def shop_labels(self, count):
        """The shop menu's entries: a ROM {text, function} table BUY / SELL / QUIT (ACHETER / VENDRE in French); BUY /
        QUIT (2 entries, Emerald's decoration shops) is the table after it; [] when not found."""
        if not hasattr(self, "_shop_table"):
            self._shop_table = self.menu_actions("BUY", "SELL") or self.menu_actions("ACHETER", "VENDRE")
        t, rom = self._shop_table, self.rom_bytes()
        if not t or count not in (2, 3):
            return []
        # (Ruby / Sapphire's decoration shops: BUY and QUIT of the same table, its order list {0, 2} follows it)
        static = bool(self.lay.get("static"))
        o = t - 0x08000000 + (0x18 if count == 2 and not static else 0)
        picks = (0, 2) if count == 2 and static else range(count)
        out = [self.rom_text(int.from_bytes(rom[o + 8 * j:o + 8 * j + 4], "little")) for j in picks]
        first = self.rom_text(int.from_bytes(rom[t - 0x08000000:t - 0x08000000 + 4], "little"))
        return out if all(out) and out[0] == first else []

    def mart_menu(self, mc):
        """The open Poké Mart's screens: `shop (cursor 1/3 = BUY ; BUY / SELL / QUIT)`, `shop_buy (cursor 1/5 = POTION
        $300 ; ... / CANCEL)` (Ruby / Sapphire: gMartInfo {itemList +4, itemCount +8, cursor +9, choicesAbove +0xB};
        Emerald / FRLG: a ListMenu {items +0, totalItems +0xC, scrollOffset +0x18, selectedRow +0x1A} in a task's data,
        its entries {name, item id} then {cancel, -2}), `shop_quantity (x2 POTION = $600 ; ...)` (the quantity box's
        task: data[1] the number, E / FRLG data[5] the item); the purchase's yes / no; None when no Mart is open."""
        mart = self.mart_goods()
        if not mart:
            return None
        goods, at, decor = mart
        static, base, tasks = bool(self.lay.get("static")), self.s("gTasks"), {}
        for i in range(16):
            t = base + 0x28 * i
            if self.bus.u8(t + 4):
                tasks.setdefault(self.funcs.get(self.bus.u32(t) & ~1, ""), t)
        menu_task, list_task, count_task = (tasks.get(n) for n in self.SHOP_TASKS[static])

        def item(k):
            return self.items[k] if 0 < k < len(self.items) else {}

        def label(k):
            if decor:   # (a decoration: its name and price from the ROM's table)
                d = self.decoration(k)
                return f"{d[0]} ${d[1]}" if d else "?"
            return f"{self.local(item(k))} ${item(k).get('price', 0)}"
        info = None
        if static:
            try:
                info = self.s("gMartInfo")
            except KeyError:
                info = None
            if info is not None and self.bus.u32(info + 4) != at:
                info = None
        if menu_task:   # (no cursor yet the frame its task starts: still a menu, A must not be pressed for a text)
            labels = self.shop_labels(mc[1] if mc else 3)
            if mc and labels:
                return f"shop (cursor {mc[0] + 1}/{mc[1]} = {labels[mc[0]]} ; {' / '.join(labels)})"
            return f"shop (cursor {mc[0] + 1}/{mc[1]})" if mc else f"shop ({' / '.join(labels)})"
        if count_task:
            n = self.bus.u16(count_task + 8 + 2)
            if static:
                k = self.bus.u8(info + 9) + self.bus.u8(info + 0xB) if info is not None else 99
                k = goods[k] if k < len(goods) else 0
            else:
                k = self.bus.u16(count_task + 8 + 10)
            price = f" = ${n * item(k).get('price', 0)}" if item(k) else ""
            return (f"shop_quantity (x{n} {self.local(item(k)) if item(k) else '?'}{price} ; up / down : ±1, "
                    f"right / left : ±10, press \"a\" : valider, \"b\" : annuler)")
        if list_task:
            labels, k = [label(g) for g in goods], None
            if static and info is not None:
                k = self.bus.u8(info + 9) + self.bus.u8(info + 0xB)
                cancel = self.rom_text(self.mail_options()[-1][0]) if self.mail_options() else None
                labels.append(cancel or "CANCEL")
            elif not static:
                for i in range(16):
                    d = base + 0x28 * i + 8
                    items, n = self.bus.u32(d), self.bus.u16(d + 0xC)
                    if not (self.bus.u8(d - 4) and 0x02000000 <= items < 0x02040000 and n == len(goods) + 1):
                        continue
                    ids = [self.bus.u32(items + 8 * j + 4) for j in range(n)]
                    if ids == goods + [0xFFFFFFFE]:
                        k, p = self.bus.u16(d + 0x18) + self.bus.u16(d + 0x1A), self.bus.u32(items + 8 * (n - 1))
                        cancel = self.rom_text(p) if p >= 0x08000000 else decode(self.bus.bytes(p, 24))
                        labels.append(cancel or "CANCEL")   # (Emerald copies it into a RAM buffer)
                        break
            if k is not None and k < len(labels):
                return f"shop_buy (cursor {k + 1}/{len(labels)} = {labels[k]} ; {' / '.join(labels)})"
            return f"shop_buy ({' / '.join(labels)})"
        sell = self.task_named(("TASK_CHOOSEHOWMANYTOSELL", "TASK_SELECTQUANTITYTOSELL"))
        if sell:   # (Emerald / FRLG, the bag's sell quantity box: task data[8] the number; Ruby / Sapphire: rs_bag)
            n, k = self.bus.u16(sell[1] + 8 + 16), self.bus.u16(self.s("gSpecialVar_ItemId"))
            return (f"shop_sell_quantity (x{n} {self.local(item(k)) if item(k) else '?'} = "
                    f"${n * (item(k).get('price', 0) // 2)} ; up / down : ±1, right / left : ±10, press \"a\" : valider, "
                    f"\"b\" : annuler)")
        if mc and mc[1] == 2 and self.yes_no_labels():   # (the purchase's "OK?": Emerald / FRLG's task has no name)
            names = self.yes_no_labels()
            return f"yes_no (cursor {mc[0] + 1}/2 = {names[mc[0]]} ; {' / '.join(names)})"
        if any(k in name for name in tasks for k in ("BAGMENU", "CHOOSEMON", "YESNO", "MULTICHOICE")):
            return None   # (selling: the bag)
        return ""   # (a message between two of them: the shop menu's stale cursor is no menu)

    def shop_message(self):
        """A Poké Mart message waits for A on the goods screen ("Here you go! Thank you!", "You don't have enough
        money."): the shop's task waits for the button (no printer waits)."""
        tasks = self.active_tasks()
        return any(n in tasks for n in ("TASK_RETURNTOITEMLISTAFTERITEMPURCHASE", "BUYMENURETURNTOITEMLIST",
                                        "SHOP_DOPREMIERBALLCHECK", "TASK_RETURNTOBUYMENU"))

    def player_pc_menu(self, mc):
        """The player's PC is open (the script waits after its special): `pc_player (cursor .. = X ; ...)` (top
        menu), `pc_items (...)` (item storage menu, or the item list), None when not in the PC."""
        family = "ruby" if self.lay.get("static") else "firered" if self.lay.get("badge1") == 0x820 else "emerald"
        if self.script_special() not in self.PLAYER_PC_SPECIALS[family]:
            return None
        items = self.pc_item_list(mc)   # (the item list, its quantity box, FRLG's item submenu)
        if items:
            return items
        if not mc:   # (its message being printed: "X allume le PC.")
            if self.mailbox_list():
                return self.mailbox_list()
            return None if self.text_waiting() or self.text_printing() else "pc_items"
        cursor = f"cursor {mc[0] + 1}/{mc[1]}"
        top, storage = self.player_pc_tables()
        if not top:
            return f"pc_player ({cursor})"
        tf, sf = [f for _, f in top], [f for _, f in storage]
        mail = self.mail_options()   # (a mail's submenu: its input task is the code just before its functions)
        mf = [f for _, f in mail]
        kind, base = None, self.s("gTasks")
        for i in range(16):
            t = base + 0x28 * i
            f = self.bus.u32(t) & ~1
            if self.bus.u8(t + 4) and min(tf) - 0x400 <= f < min(tf):
                kind = "top"
            elif self.bus.u8(t + 4) and max(tf) < f < min(sf):
                kind = "storage"
            elif self.bus.u8(t + 4) and mf and min(mf) - 0x100 <= f < min(mf):
                kind = "mail"
        if kind == "top":
            n = len(top)
            order = list(range(n)) if mc[1] == n else [0, 1, 3] if (n, mc[1]) == (4, 3) else None
            if order:
                names = [self.rom_text(top[k][0]) or "?" for k in order]
                return f"pc_player ({cursor} = {names[mc[0]]} ; {' / '.join(names)})"
            return f"pc_player ({cursor})"
        if kind == "mail" and mc[1] == len(mail):
            names = [self.rom_text(t) or "?" for t, _ in mail]
            return f"pc_mail ({cursor} = {names[mc[0]]} ; {' / '.join(names)})"
        if kind == "storage" and mc[1] == len(storage):
            names = [self.rom_text(t) or "?" for t, _ in storage]
            return f"pc_items ({cursor} = {names[mc[0]]} ; {' / '.join(names)})"
        if not kind and self.mailbox_list():   # (the mail list; a mail's submenu is shown over it: kind "mail")
            return self.mailbox_list()
        return f"pc_items ({cursor})" if kind == "storage" else "pc_items"

    def frlg_item_pc_submenu(self):
        """FRLG: the item PC's submenu (WITHDRAW / GIVE / CANCEL) as ROM text addresses: sItemPcSubmenuOptions, three
        {text, function} whose functions follow Task_ItemPcMain within 0x1000 bytes; [] when not found."""
        if not hasattr(self, "_item_pc_submenu"):
            self._item_pc_submenu, rom = [], self.rom_bytes()
            mains = [a for a, n in self.funcs.items() if n == "TASK_ITEMPCMAIN"]
            u = np.frombuffer(rom[:len(rom) // 4 * 4], "<u4").astype(np.int64)
            n = len(u) - 8
            for a in mains:
                def near(k):
                    return ((u[k:k + n] & ~1) > a) & ((u[k:k + n] & ~1) < a + 0x1000) & (u[k:k + n] & 1 == 1)
                cand = near(1) & near(3) & near(5) & (u[1:1 + n] < u[3:3 + n]) & (u[3:3 + n] < u[5:5 + n])
                for c in np.flatnonzero(cand).tolist():
                    texts = [int(u[c + 2 * k]) for k in range(3)]
                    if all(self.rom_text(t) for t in texts):
                        self._item_pc_submenu = texts
                        break
                if self._item_pc_submenu:
                    break
        return self._item_pc_submenu

    def pc_item_list(self, mc):
        """The player PC's item list (withdraw / toss), its quantity box and FRLG's item submenu, None when not shown.
        The items: SaveBlock1's pcItems {id u16, quantity u16} (Emerald / R/S +0x498, FRLG +0x298). Emerald: a ListMenu
        (ids = slots, then CANCEL -2) and the storage task with data[1] the items, [2] the quantity, [3] 1 = toss, [5] the
        ListMenu's task; its function the list's input, ...QUANTITYROLLING, or the SELECT move (sItemStorageMenu ->
        toSwapPos +0x666 set). FRLG (its own screen): Task_ItemPcMain's ListMenu (data[0] its task; withdraw only, toss is
        not there), the submenu over it (sItemPcSubmenuOptions, cursor sMenu), Task_ItemPcHandleWithdrawMultiple (data[8]
        the quantity), the move mode (sStateDataPtr -> moveModeOrigPos +4 set). Ruby / Sapphire: ItemStorage_ProcessInput's
        task, data[0] the cursor on the page, [1] the rows above it, [2] the items, [3] the quantity, [6] 0 withdraw / 2
        toss; ...HANDLEQUANTITYROLLING."""
        frlg, rs = self.lay.get("badge1") == 0x820, bool(self.lay.get("static"))
        base, tasks = self.s("gTasks"), []
        for i in range(16):
            t = base + 0x28 * i
            if self.bus.u8(t + 4):
                f = self.bus.u32(t) & ~1
                tasks.append((i, self.funcs.get(f, ""), [self.bus.s16(t + 8 + 2 * k) for k in range(16)]))
        raw = self.bus.bytes(self.sb1() + (0x298 if frlg else 0x498), 4 * (30 if frlg else 50))
        stored = [(raw[4 * k] | raw[4 * k + 1] << 8, raw[4 * k + 2] | raw[4 * k + 3] << 8) for k in range(len(raw) // 4)]
        _, storage = self.player_pc_tables()
        names = [self.rom_text(t) or "?" for t, _ in storage]
        mode, task, rows, k, swap, qty = "", None, [], 0, None, None
        if rs:
            task = next((t for t in tasks if t[1] in ("ITEMSTORAGE_PROCESSINPUT", "ITEMSTORAGE_HANDLEQUANTITYROLLING")
                         and 0 < t[2][2] <= 50 and 0 <= t[2][0] + t[2][1] <= t[2][2]), None)
            if not task:
                return None
            d = task[2]
            tables = self.rs_tables()
            cancel = self.rs_entry(tables["party"], 3) if tables["party"] else "CANCEL"
            rows = [self.bag_row(i, q) for i, q in stored[:d[2]]] + [cancel]
            k, toss = d[0] + d[1], d[6] == 2
            mode = names[2 if toss else 0] if len(names) > 2 else ""
            qty = d[3] if "QUANTITY" in task[1] else None
        else:
            lists = {lm["task"]: lm for lm in self.list_menus()}
            if not lists:
                return None
            if frlg:
                task = next((t for t in tasks if t[2][0] in lists and t[1] != "LISTMENUDUMMYTASK"
                             and self.callback2() != self.s("CB2_OVERWORLD") & ~1), None)
            else:
                task = next((t for t in tasks if t[2][5] in lists and t[2][1] == sum(1 for _, v in lists[t[2][5]]["rows"]
                                                                                      if v >= 0)), None)
            if not task:
                return None
            lm = lists[task[2][0] if frlg else task[2][5]]
            if any(v >= len(stored) or v >= 0 and text != self.bag_row(stored[v][0], 0, True).split(" (")[0]
                   for text, v in lm["rows"]):   # (another ListMenu: the bag's, the mailbox's)
                return None
            rows = [self.bag_row(*stored[v]) if v >= 0 else text for text, v in lm["rows"]]
            k = lm["top"] + lm["row"]
            toss = not frlg and task[2][3] == 1
            mode = names[2 if toss else 0] if len(names) > 2 else ""
            if "QUANTITY" in task[1] or "WITHDRAWMULTIPLE" in task[1]:
                qty = task[2][8] if frlg else task[2][2]
            if frlg:
                p = self.bus.u32(self.s("sStateDataPtr"))
                swap = self.bus.u8(p + 4) if 0x02000000 <= p < 0x02040000 else 0xFF
            else:
                p = self.bus.u32(self.s("sItemStorageMenu"))
                swap = self.bus.u8(p + 0x666) if 0x02000000 <= p < 0x02040000 else 0xFF
            if frlg and qty is None and mc and mc[1] == 3 and "TASK_ITEMPCMAIN" not in task[1]:
                labels = [self.rom_text(t) or "?" for t in self.frlg_item_pc_submenu()]
                here = rows[k] if k < len(rows) else "?"
                if len(labels) == 3:
                    return f"pc_item_action ({here} : cursor {mc[0] + 1}/3 = {labels[mc[0]]} ; {' / '.join(labels)})"
                return f"pc_item_action ({here} : cursor {mc[0] + 1}/3)"
        if not rows or k >= len(rows):
            return None
        if qty is not None:
            item, have = stored[k] if k < len(stored) else (0, 0)
            name = self.bag_row(item, have, True)
            verb = "jeter" if toss else "retirer"
            return (f"pc_quantity (x{qty} {name} à {verb} ({have} au PC) ; up / down : ±1, right / left : ±10, "
                    f"press \"a\" : valider, \"b\" : annuler)")
        if not frlg and not rs and task[1] not in ("ITEMSTORAGE_PROCESSINPUT", "ITEMSTORAGEMENUPROCESSINPUT") and (
                swap is None or swap >= len(rows) - 1):   # (Emerald: "ANTIDOTE: jeté 1." drawn at once, waiting for A)
            return f"pc_items ({mode} : un message attend (sur l'image), press \"a\")"
        moving = ""
        if swap is not None and swap < len(rows) - 1:
            moving = (f" (déplacement de {rows[swap].rsplit(' x', 1)[0]} : choisis la place, \"select\" ou \"a\" : "
                      f"poser, \"b\" : annuler)")
        title = f"{mode}{moving} : " if mode or moving else ""
        return f"pc_items ({title}cursor {k + 1}/{len(rows)} = {rows[k]} ; {' / '.join(rows)})"

    def pc_labels(self, count):
        """The Pokémon Center PC menu's entries, top first ([] when not known): Emerald / Ruby: someone's (or Lanette's)
        PC, the player's PC, hall of fame (4 entries: game clear), log off; FRLG: someone's (or Bill's) PC, the player's
        PC, Prof. Oak's PC (4: Pokédex), hall of fame (5: game clear), log off."""
        offs, flag = self.pc_strings()
        if not offs:
            return []
        rom, frlg = self.rom_bytes(), self.lay.get("badge1") == 0x820
        text = [self.rom_text(0x08000000 + o) or "?" for o in offs]
        shown = flag is not None and self.bus.u8(self.sb1() + self.lay["flags"] + (flag >> 3)) >> (flag & 7) & 1
        first = text[1] if shown else text[0]
        raw = rom[offs[2]:rom.index(b"\xff", offs[2])]
        player = decode(self.bus.bytes(self.sb2(), 8)).join(decode(p) for p in raw.split(b"\xfd\x01"))
        middle = {3: [], 4: [text[5]] if frlg else [text[3]], 5: [text[5], text[3]] if frlg else []}.get(count)
        if middle is None or (count == 5 and not frlg):
            return []
        return [first, player] + middle + [text[4]]

    def name_choices(self):
        """FireRed / LeafGreen intro: ("new name" text, male names, female names, rival names) from the ROM: a literal
        pool [new name, gSaveBlock2Ptr, female table, male table] (PrintNameChoiceOptions), the two tables of 19 name
        pointers 0x4C apart, the rival's 4 right after them; None when not found."""
        if not hasattr(self, "_name_choices"):
            self._name_choices, rom = None, self.rom_bytes()
            n = len(rom) - len(rom) % 4
            arr = np.frombuffer(rom[:n], dtype="<u4").astype(np.int64)

            def names(t, k):
                o = t - 0x08000000
                if o % 4 or not 0 <= o < n - 4 * k:
                    return None
                out = [self.rom_text(int.from_bytes(rom[o + 4 * i:o + 4 * i + 4], "little")) for i in range(k)]
                return out if all(out) and all(len(s) <= 10 and "\n" not in s for s in out) else None
            inside = (arr >= 0x08000000) & (arr < 0x08000000 + n)
            for k in np.nonzero((np.abs(arr[:-1] - arr[1:]) == 0x4C) & inside[:-1] & inside[1:])[0]:
                lo, hi = sorted((int(arr[k]), int(arr[k + 1])))
                new = self.rom_text(int(arr[k - 2])) if k >= 2 and inside[k - 2] else None
                male, female, rival = names(lo, 4), names(hi, 4), names(hi + 0x4C, 4)
                if new and len(new) <= 12 and male and female and rival and names(lo, 19) and names(hi, 19):
                    self._name_choices = (new, male, female, rival)
                    break
        return self._name_choices

    def intro_labels(self, count):
        """FireRed / LeafGreen, Prof. Oak's intro boxes (oak_speech tasks, no script menu), top first; [] when not
        known. The name's yes / no is CreateYesNoMenu's box (sMenu top 2, option height 14); the rival's names: "new
        name" and 4 names (`name_choices`); boy / girl: the code before the input task loads the box's labels just
        before that task's own pointer (literal pool [..., gText_Boy, gText_Girl, Task_OakSpeech_HandleGenderInput])."""
        m = self.s("sMenu")
        if count == 2 and self.bus.u8(m + 1) == 2 and self.bus.u8(m + 8) == 14 and self.yes_no_labels():
            return self.yes_no_labels()
        if count == 5 and self.name_choices():
            new, male, female, rival = self.name_choices()
            named = self.bus.u8(self.sb2()) not in (0, 0xFF)
            return [new] + (rival if named else female if self.bus.u8(self.sb2() + 8) else male)
        rom, base = self.rom_bytes(), self.s("gTasks")
        for i in range(16):
            t = base + 0x28 * i
            f = self.bus.u32(t) & ~1
            if not self.bus.u8(t + 4) or not 0x08000100 <= f < 0x08000000 + len(rom):
                continue
            o = f - 0x08000000
            k = rom.rfind((f | 1).to_bytes(4, "little"), o - 0x100, o)
            if k < 4 * count or k % 4:
                continue
            out = [self.rom_text(int.from_bytes(rom[k - 4 * j:k - 4 * j + 4], "little")) for j in range(count, 0, -1)]
            if all(s and 2 <= len(s) <= 12 and "\n" not in s and s[0].isalnum() for s in out):
                return out
        return []

    def storage_menu_labels(self, count):
        """The Pokémon Storage System's main menu (withdraw, deposit, move, [move items,] see ya), top first: a
        {text, description} table its task's literal pool points to; [] when not found."""
        rom, base = self.rom_bytes(), self.s("gTasks")
        for i in range(16):
            t = base + 0x28 * i
            f = self.bus.u32(t) & ~1
            name = self.funcs.get(f, "")
            if not self.bus.u8(t + 4) or not ("PCMAINMENU" in name or "POKEMONSTORAGESYSTEM" in name):
                continue
            o = (f & ~3) - 0x08000000
            for k in range(max(o, 0), min(o + 0x800, len(rom) - 4), 4):
                p = int.from_bytes(rom[k:k + 4], "little") - 0x08000000
                if p % 4 or not 0 <= p < len(rom) - 8 * count:
                    continue
                words = [[int.from_bytes(rom[p + 8 * j + h:p + 8 * j + h + 4], "little") for h in (0, 4)]
                         for j in range(count)]
                labels = [self.rom_text(a) for a, _ in words]
                if all(a and len(a) <= 20 and "\n" not in a for a in labels) and all(
                        0x08000000 <= b < 0x08000000 + len(rom) and rom[b - 0x08000000] != 0xFF for _, b in words):
                    return labels   # (a description: any ROM text, often longer than rom_text reads)
        return []

    def multichoice_labels(self, count):
        """The entries of the multichoice on screen, top first ([] when not known, or when the list found does not
        have the menu's `count` entries)."""
        mid, table = self.multichoice_id(), self.multi_table()
        if mid is None or not table:
            return []
        rom = self.rom_bytes()
        o = table - 0x08000000 + 8 * mid
        if o + 8 > len(rom):
            return []
        lp, c = int.from_bytes(rom[o:o + 4], "little"), int.from_bytes(rom[o + 4:o + 8], "little")
        if c != count or not 0x08000000 <= lp < 0x08000000 + len(rom) - 8 * c:
            return []
        out = []
        for j in range(c):
            t = self.rom_text(int.from_bytes(rom[lp - 0x08000000 + 8 * j:lp - 0x08000000 + 8 * j + 4], "little"))
            out.append(t if t else "?")
        return out

    # Ruby / Sapphire: the bag and the party screen keep their own cursors (gMenu is only their popups')
    RS_POCKETS = {"F": ("Objets", "Poké Balls", "CT & CS", "Baies", "Obj. rares"),
                  "E": ("Items", "Poké Balls", "TMs & HMs", "Berries", "Key Items")}

    def rs_tables(self):
        """Ruby / Sapphire ROM tables of {text, function} (8 bytes an entry) found by their shape, the same in every
        language: the bag's item popup (USE, TOSS, CANCEL, REGISTER, USE, CANCEL, GIVE, CHECK TAG, "" without function,
        CONFIRM: entries 0 / 4 and 2 / 5 share their texts), the party popup (SUMMARY, SWITCH, ITEM, CANCEL, GIVE, TAKE,
        TAKE, MAIL, READ, CANCEL, then the field moves, one function for all), the battle party popup (SUMMARY, CANCEL,
        SHIFT, SEND OUT); "close": the bag list's last row ("CLOSE BAG"), the text in the literal pool just after
        gBagPocketScrollStates, sCurrentBagPocket. 0 / None when not found."""
        if hasattr(self, "_rs_tables"):
            return self._rs_tables
        out = self._rs_tables = {"item": 0, "party": 0, "battle": 0, "close": None}
        rom = self.rom_bytes()
        if len(rom) < 0x1000:
            return out
        u = np.frombuffer(rom[:len(rom) // 4 * 4], "<u4").astype(np.int64)
        n = len(u) - 40
        ptr = (u >= 0x08000000) & (u < 0x08000000 + len(rom))

        def w(k):
            return u[k:k + n]

        def ok(c, entries):
            return all(self.rom_text(int(u[c + 2 * k])) is not None for k in entries)
        cand = ptr[:n] & ptr[4:4 + n] & ptr[16:16 + n] & (w(0) == w(8)) & (w(4) == w(10)) & (w(17) == 0) & (w(1) & 1 == 1)
        for c in np.flatnonzero(cand).tolist():
            if ok(c, range(10)) and all(int(u[c + 2 * k + 1]) & 1 for k in (0, 1, 2, 3, 4, 5, 6, 7, 9)):
                out["item"] = c
                break
        if out["item"]:
            cancel = int(u[out["item"] + 4])
            same = np.logical_and.reduce([w(21) == w(21 + 2 * k) for k in range(1, 8)])
            cand = ptr[:n] & (w(0) != cancel) & (w(6) == cancel) & (w(18) == cancel) & same & (w(21) & 1 == 1)
            for c in np.flatnonzero(cand).tolist():
                if ok(c, range(18)):
                    out["party"] = c
                    break
        if out["party"]:
            cand = (w(0) == int(u[out["party"]])) & (w(2) == cancel) & (w(5) == w(7)) & ptr[4:4 + n] & ptr[6:6 + n]
            out["battle"] = next((c for c in np.flatnonzero(cand).tolist() if c != out["party"] and ok(c, range(4))), 0)
        try:
            key = self.s("gBagPocketScrollStates").to_bytes(4, "little") + self.s("sCurrentBagPocket").to_bytes(4, "little")
        except KeyError:
            key = b""
        k = rom.find(key) if key else -1
        while k >= 0 and out["close"] is None:
            for j in range(k + 8, k + 24, 4) if k % 4 == 0 else ():
                t = self.rom_text(int.from_bytes(rom[j:j + 4], "little"))
                if t and len(t) >= 4:
                    out["close"] = t
                    break
            k = rom.find(key, k + 1)
        out.update({kind: 0x08000000 + 4 * out[kind] if out[kind] else 0 for kind in ("item", "party", "battle")})
        return out

    def rs_entry(self, table, k):
        """The text of entry k of a {text, function} table ("—" for an empty one, "?" when none)."""
        o = table - 0x08000000 + 8 * k
        t = self.rom_text(int.from_bytes(self.rom_bytes()[o:o + 4], "little"))
        return "—" if t == "" else t or "?"

    def task_named(self, names):
        """(name, address) of the first running task whose function has one of these names; None."""
        base = self.s("gTasks")
        for i in range(16):
            t = base + 0x28 * i
            if self.bus.u8(t + 4) and self.funcs.get(self.bus.u32(t) & ~1, "") in names:
                return self.funcs[self.bus.u32(t) & ~1], t
        return None

    def bag_row(self, item, qty, key_pocket=False):
        """A bag row as the bag shows it: the name, a machine's move, the quantity (none for key items)."""
        e = self.items[item] if 0 < item < len(self.items) else {}
        name = self.local(e) if e else "?"
        mv = e.get("tm_hm_move_id")
        if mv and 0 < mv < len(self.moves):
            name += f" ({self.local(self.moves[mv])})"
        return name if key_pocket else f"{name} x{qty}"

    def rs_bag(self):
        """Ruby / Sapphire's bag (its callback sub_80A3118; the field's, the battle's, the Mart's sell list): pocket
        sCurrentBagPocket (0 items, 1 balls, 2 TMs, 3 berries, 4 key items), gBagPocketScrollStates[pocket] {cursorPos,
        scrollTop, numSlots}, rows from gCurrentBagPocketItemSlots, the last one "CLOSE BAG"; the item's popup (gMenu,
        its entries sPopupMenuActionList[i] of the item popup table, two columns from 4 entries: column-major order); the
        toss box (sub_80A5EA0) and the sell box (Task_BuyHowManyDialogueHandleInput): task data[1] the number,
        gSpecialVar_ItemId the item. None when the bag is not open."""
        try:
            if self.callback2() != self.s("sub_80A3118") & ~1:
                return None
            pocket = self.bus.u8(self.s("sCurrentBagPocket"))
            st = self.s("gBagPocketScrollStates") + 4 * pocket
            slots = self.bus.u32(self.s("gCurrentBagPocketItemSlots"))
        except KeyError:
            return None
        if pocket > 4 or not 0x02000000 <= slots < 0x02040000:
            return None
        cur, top, n = (self.bus.u8(st + k) for k in range(3))
        rows = [self.bag_row(self.bus.u16(slots + 4 * j), self.bus.u16(slots + 4 * j + 2), pocket == 4)
                for j in range(min(n, 64))]
        rows.append(self.rs_tables()["close"] or "CLOSE BAG")
        here = rows[top + cur] if top + cur < len(rows) else "?"
        box = self.task_named(("SUB_80A5EA0", "TASK_BUYHOWMANYDIALOGUEHANDLEINPUT", "SUB_80A6BE0"))
        if box:
            q, item = self.bus.u16(box[1] + 10), self.bus.u16(self.s("gSpecialVar_ItemId"))
            e = self.items[item] if 0 < item < len(self.items) else {}
            keys = "up / down : ±1, right / left : ±10, press \"a\" : valider, \"b\" : annuler"
            if box[0] == "SUB_80A6BE0":   # (the PC's deposit box: OnItemSelect_PC's task)
                return f"bag_quantity (x{q} {self.local(e) if e else '?'} à déposer au PC ; {keys})"
            if box[0] == "SUB_80A5EA0":
                return f"bag_quantity (x{q} {self.local(e) if e else '?'} à jeter ; {keys})"
            return f"shop_sell_quantity (x{q} {self.local(e) if e else '?'} = ${q * (e.get('price', 0) // 2)} ; {keys})"
        mc = self.menu_cursor()
        if mc:
            yes, shown = self.yes_no_labels(), self.rs_labels(2) if mc[1] == 2 else []
            if yes and [s.upper() for s in shown] == [s.upper() for s in yes]:   # ("throw away 2 POTIONs?")
                return f"yes_no (cursor {mc[0] + 1}/2 = {yes[mc[0]]} ; {' / '.join(yes)})"
            table, lst = self.rs_tables()["item"], self.bus.u32(self.s("sPopupMenuActionList"))
            acts = list(self.bus.bytes(lst, mc[1])) if table and 0x08000000 <= lst < 0x0A000000 else []
            if acts and all(a < 10 for a in acts):
                labels = [self.rs_entry(table, a) for a in acts]
                if mc[1] >= 4 and mc[1] % 2 == 0:
                    h = mc[1] // 2
                    return (f"bag_item ({here} : cursor = {labels[mc[0]]} ; colonne de gauche : {' / '.join(labels[:h])} ; "
                            f"colonne de droite : {' / '.join(labels[h:])})")
                return f"bag_item ({here} : cursor {mc[0] + 1}/{mc[1]} = {labels[mc[0]]} ; {' / '.join(labels)})"
            return f"bag_item ({here} : cursor {mc[0] + 1}/{mc[1]})"
        name = self.RS_POCKETS.get(self.lang, self.RS_POCKETS["E"])[pocket]
        waiting = self.bus.u8(self.s("sScriptContext1Status")) == 1   # (a script waits: not a stale pointer)
        where = "dépôt au PC, " if waiting and self.script_special() in self.PLAYER_PC_SPECIALS["ruby"] else ""
        return (f"bag ({where}poche {pocket + 1}/5 {name}, left / right : poche ; cursor {top + cur + 1}/{len(rows)} = "
                f"{here} ; {' / '.join(rows)})")

    def rs_party(self):
        """Ruby / Sapphire's party screen (CB2_PartyMenuMain): the cursor is the cursor sprite's data[0]
        (gSprites[task data[3] >> 8], the party screen's task; 7 = CANCEL); its popups by their tasks, cursor gMenu
        (the box is drawn on BG2): sub_8089D94 the Pokémon's (entries sPokeMenuOptionsOrder of the party popup table),
        sub_808A060 its item's (GIVE / TAKE / CANCEL; a mail: READ / TAKE / CANCEL), Task_HandlePopupMenuInput the
        battle's (SHIFT, or SEND OUT when the Pokémon in battle has fainted, SUMMARY, CANCEL). None when not open."""
        if self.funcs.get(self.callback2(), "") != "CB2_PARTYMENUMAIN":
            return None
        party, base, spr, k = self.party(), self.s("gTasks"), self.s("gSprites"), None
        for i in range(16):
            t = base + 0x28 * i
            d3 = self.bus.u16(t + 14)
            if self.bus.u8(t + 4) and not d3 & 0xFF and 0 < d3 >> 8 < 64:
                s = spr + 0x44 * (d3 >> 8)
                if self.bus.u8(s + 0x3E) & 1 and self.bus.u16(s + 0x2E) < 8:
                    k = self.bus.u16(s + 0x2E)
                    break
        tables, tasks = self.rs_tables(), self.active_tasks()
        cancel = self.rs_entry(tables["party"], 3) if tables["party"] else "CANCEL"

        def mon(m):
            return f"{m['nick']} L{m['level']} {m['hp']}/{m['max_hp']}" + (f" {m['status']}" if m["status"] else "")
        rows = [mon(m) for m in party] + [cancel]
        here = None if k is None else rows[k] if k < len(party) else cancel
        m = self.s("gMenu")
        cur, lo, hi = (self.bus.u8(m + j) for j in (2, 3, 4))
        mc = (cur - lo, hi - lo + 1) if lo <= cur <= hi < 16 else None
        popup = None
        if mc and tables["party"] and ("SUB_8089D94" in tasks or "SUB_808A060" in tasks):
            n = self.bus.u8(self.s("sPokeMenuOptionsNo"))
            order = list(self.bus.bytes(self.s("sPokeMenuOptionsOrder"), min(n, 8)))
            if "SUB_808A060" in tasks:
                order = [8, 6, 9] if 7 in order else [4, 5, 9]
            if len(order) == mc[1] and all(o < 18 for o in order):
                popup = [self.rs_entry(tables["party"], o) for o in order]
        elif mc and tables["battle"] and "TASK_HANDLEPOPUPMENUINPUT" in tasks and mc[1] == 3:
            out = any(p["slot"] == s and not p["hp"] for p in party for s in self.active_slots())
            popup = [self.rs_entry(tables["battle"], o) for o in ((3 if out else 2), 0, 1)]
        if popup and k is not None and k < len(party):
            return (f"party_action ({party[k]['nick']} : cursor {mc[0] + 1}/{mc[1]} = {popup[mc[0]]} ; "
                    f"{' / '.join(popup)})")
        if here is None:
            return "party"
        mode = "party_switch (la place où le mettre ; " if "CHOOSEMON_SWITCH" in tasks else "party ("
        return f"{mode}cursor {rows.index(here) + 1}/{len(rows)} = {here} ; {' / '.join(rows)})"

    # Emerald / FireRed / LeafGreen: the bag and the party screen (their own cursors; sMenu is only their popups')
    E_POCKETS = {"F": ("Objets", "Poké Balls", "CT & CS", "Baies", "Obj. rares"),
                 "E": ("Items", "Poké Balls", "TMs & HMs", "Berries", "Key Items")}
    FRLG_POCKETS = {"F": ("Objets", "Obj. rares", "Poké Balls"), "E": ("Items", "Key Items", "Poké Balls")}
    PARTY_BUTTONS = {"F": ("VALIDER", "SORTIR"), "E": ("CONFIRM", "CANCEL")}   # (the party screen's slots 6 / 7)

    def g3_tables(self):
        """Emerald / FRLG ROM tables of {text, function} (8 bytes an entry) found by their shape, the same in every
        language: "item" the bag's item actions (Emerald sItemMenuActions: USE, TOSS, REGISTER, GIVE, CANCEL, USE
        (battle), CHECK, WALK, DESELECT, CHECK TAG, CONFIRM, SHOW, GIVE, CONFIRM, "" without function (in French the
        two CONFIRMs and GIVEs differ); FRLG sItemMenuContextActions: USE, TOSS, REGISTER, GIVE, CANCEL, USE (battle),
        CHECK, OPEN, OPEN (battle), WALK, DESELECT, ""), "party" the party screen's (sCursorOptions: SUMMARY, SWITCH,
        CANCEL, ITEM, GIVE, TAKE, MAIL, TAKE, READ, CANCEL, SHIFT, SEND OUT, ENTER, NO ENTRY, STORE, REGISTER, TRADE,
        TRADE, Emerald's TOSS, then the field moves (one function for all); its GIVE and CANCEL are the item table's);
        FRLG "berry" the berry pouch's (USE, TOSS, GIVE, EXIT, "": its first three texts the item table's) and "tm" the
        TM case's (USE, GIVE, EXIT: the same texts). 0 when not found."""
        if hasattr(self, "_g3_tables"):
            return self._g3_tables
        out = self._g3_tables = {"item": 0, "party": 0, "berry": 0, "tm": 0}
        rom = self.rom_bytes()
        if len(rom) < 0x1000:
            return out
        frlg = self.lay.get("badge1") == 0x820
        u = np.frombuffer(rom[:len(rom) // 4 * 4], "<u4").astype(np.int64)
        n = len(u) - 80

        def w(k):
            return u[k:k + n]
        if frlg:
            cand = ((w(0) == w(10)) & (w(1) == w(13)) & (w(1) == w(15)) & (w(1) == w(19)) & (w(5) == w(21))
                    & (w(14) == w(16)) & (w(11) == w(17)) & (w(23) == 0) & (w(1) & 1 == 1))
        else:
            cand = ((w(0) == w(10)) & (w(1) == w(13)) & (w(1) == w(15)) & (w(5) == w(17)) & (w(29) == 0)
                    & (w(1) & 1 == 1) & (w(3) & 1 == 1) & (w(27) & 1 == 1))
        for c in np.flatnonzero(cand).tolist():
            if all(self.rom_text(int(u[c + 2 * k])) for k in range(11 if frlg else 14)):
                out["item"] = c
                break
        if out["item"]:
            give, cancel, fm = int(u[out["item"] + 6]), int(u[out["item"] + 8]), 18 if frlg else 19
            cand = ((w(4) == cancel) & (w(18) == cancel) & (w(8) == give) & (w(21) == w(23)) & (w(32) == w(34))
                    & (w(2 * fm + 1) == w(2 * fm + 3)) & (w(2 * fm + 1) & 1 == 1))
            out["party"] = next((c for c in np.flatnonzero(cand).tolist()
                                 if all(self.rom_text(int(u[c + 2 * k])) for k in range(fm + 2))), 0)
        if frlg and out["item"]:
            use, toss, give = (int(u[out["item"] + k]) for k in (0, 2, 6))
            odd = (w(1) & 1 == 1) & (w(3) & 1 == 1) & (w(5) & 1 == 1)
            cand = (w(0) == use) & (w(2) == toss) & (w(4) == give) & (w(9) == 0) & (w(7) & 1 == 1) & odd
            out["berry"] = next((c for c in np.flatnonzero(cand).tolist() if self.rom_text(int(u[c + 6]))), 0)
            if out["berry"]:
                cand = (w(0) == use) & (w(2) == give) & (w(4) == int(u[out["berry"] + 6])) & odd
                out["tm"] = next(iter(np.flatnonzero(cand).tolist()), 0)
        out.update({kind: 0x08000000 + 4 * c if c else 0 for kind, c in out.items()})
        return out

    def mem(self, p, n):
        """n bytes at p, in the ROM or in RAM (b"" when neither)."""
        if 0x08000000 <= p < 0x08000000 + len(self.rom_bytes()):
            return self.rom_bytes()[p - 0x08000000:p - 0x08000000 + n]
        try:
            return self.bus.bytes(p, n) if 0x02000000 <= p < 0x03008000 else b""
        except ValueError:
            return b""

    def list_menus(self):
        """The list menus open (Emerald / FRLG): ListMenuInit's task (ListMenuDummyTask) keeps struct ListMenu in its
        data: the template {items +0, totalItems u16 +0xC, maxShowed +0xE, windowId +0x10}, scrollOffset u16 +0x18,
        selectedRow u16 +0x1A; the items {name pointer, id s32}. [{"rows": [(text, id)], "top", "row"}]."""
        out, base, dummy = [], self.s("gTasks"), self.s("ListMenuDummyTask") & ~1
        for i in range(16):
            t = base + 0x28 * i
            f = self.bus.u32(t) & ~1   # (English: the file's first label, .gcc2_compiled., names that address)
            if not self.bus.u8(t + 4) or f != dummy and self.funcs.get(f, "") != "LISTMENUDUMMYTASK":
                continue
            items, n = self.bus.u32(t + 8), self.bus.u16(t + 8 + 0xC)
            if not 0x02000000 <= items < 0x03008000 or not 0 < n < 256:
                continue
            rows = []
            for j in range(n):
                p, v = self.bus.u32(items + 8 * j), self.bus.u32(items + 8 * j + 4)
                rows.append((decode(self.mem(p, 40)) or "?", v - (1 << 32) if v >> 31 else v))
            out.append({"rows": rows, "top": self.bus.u16(t + 8 + 0x18), "row": self.bus.u16(t + 8 + 0x1A), "task": i})
        return out

    def e_bag(self):
        """Emerald / FRLG's bag (CB2_BagMenuRun: the field's, the battle's, the Mart's sell bag): the pocket (Emerald
        gBagPosition.pocket +5: 0 items, 1 balls, 2 TMs & HMs, 3 berries, 4 key items; FRLG gBagMenuState.pocket u16 +6:
        0 items, 1 key items, 2 balls), the rows of its ListMenu (an item row's id is its slot in gBagPockets[pocket],
        quantities XOR the save's key; then CLOSE BAG / CANCEL), the cursor scrollOffset + selectedRow; the item's
        actions (Emerald gBagMenu->contextMenuItemsPtr +0x820, count +0x828; FRLG sContextMenuItemsPtr /
        sContextMenuNumItems: entries of the item actions table; Emerald draws more than 2 in 2 columns, row by row,
        under Task_ItemContext_MultipleRows), the toss box (task data[8]), a yes / no over the bag. None when the bag
        is not open, for the Mart's sell box (mart_menu) and while a message waits (the list's input task not running).
        """
        try:
            if self.callback2() != self.s("CB2_BagMenuRun") & ~1:
                return None
            frlg = self.lay.get("badge1") == 0x820
            pocket = self.bus.u16(self.s("gBagMenuState") + 6) if frlg else self.bus.u8(self.s("gBagPosition") + 5)
            slots = self.bus.u32(self.s("gBagPockets") + 8 * pocket)
        except KeyError:
            return None
        names = self.FRLG_POCKETS if frlg else self.E_POCKETS
        names = names.get(self.lang, names["E"])
        if pocket >= len(names) or self.task_named(("TASK_CHOOSEHOWMANYTOSELL", "TASK_SELECTQUANTITYTOSELL")):
            return None
        key = self.bus.u32(self.sb2() + self.lay["key"]) & 0xFFFF if self.lay["key"] is not None else 0
        lists = self.list_menus()
        rows, here = [], "?"
        for text, v in lists[0]["rows"] if lists else []:
            item = self.bus.u16(slots + 4 * v) if 0 <= v < 255 and 0x02000000 <= slots < 0x02040000 else 0
            rows.append(self.bag_row(item, self.bus.u16(slots + 4 * v + 2) ^ key, pocket == (1 if frlg else 4))
                        if item else text)
        if lists and lists[0]["top"] + lists[0]["row"] < len(rows):
            here = rows[lists[0]["top"] + lists[0]["row"]]
        keys = "up / down : ±1, right / left : ±10, press \"a\" : valider, \"b\" : annuler"
        box = self.task_named(("TASK_CHOOSEHOWMANYTOTOSS", "TASK_SELECTQUANTITYTOTOSS", "TASK_CHOOSEHOWMANYTODEPOSIT",
                               "TASK_SELECTQUANTITYTODEPOSIT"))
        if box:   # (toss, or the player's PC's deposit: the bag opened from ITEM STORAGE)
            q, item = self.bus.u16(box[1] + 8 + 16), self.bus.u16(self.s("gSpecialVar_ItemId"))
            e = self.items[item] if 0 < item < len(self.items) else {}
            what = "à déposer au PC" if box[0].endswith("DEPOSIT") else "à jeter"
            return f"bag_quantity (x{q} {self.local(e) if e else '?'} {what} ; {keys})"
        mc, tasks = self.menu_cursor(), self.active_tasks()
        if mc and {"TASK_ITEMCONTEXT_NORMAL", "TASK_ITEMCONTEXT_SINGLEROW", "TASK_ITEMCONTEXT_MULTIPLEROWS",
                   "TASK_FIELDITEMCONTEXTMENUHANDLEINPUT"} & set(tasks):
            if frlg:
                lst, n = self.bus.u32(self.s("sContextMenuItemsPtr")), self.bus.u8(self.s("sContextMenuNumItems"))
            else:
                bm = self.bus.u32(self.s("gBagMenu"))
                lst, n = self.bus.u32(bm + 0x820), self.bus.u8(bm + 0x828)
            acts, table = list(self.mem(lst, n)), self.g3_tables()["item"]
            if table and len(acts) == n == mc[1] and all(a < (12 if frlg else 15) for a in acts):
                labels = [self.rs_entry(table, a) for a in acts]
                cols = 2   # (Emerald's grid: its own task; sMenu.columns stays 2 after it, under a 1-column menu)
                if "TASK_ITEMCONTEXT_MULTIPLEROWS" in tasks and n > cols:
                    lines = " ; ".join(f"ligne {r + 1} : {' / '.join(labels[r * cols:r * cols + cols])}"
                                       for r in range((n + cols - 1) // cols))
                    return f"bag_item ({here} : cursor = {labels[mc[0]]} ; {lines})"
                return f"bag_item ({here} : cursor {mc[0] + 1}/{mc[1]} = {labels[mc[0]]} ; {' / '.join(labels)})"
            return f"bag_item ({here} : cursor {mc[0] + 1}/{mc[1]})"
        if mc and mc[1] == 2 and self.yes_no_labels() and "TASK_BAGMENU_HANDLEINPUT" not in tasks:
            yes = self.yes_no_labels()   # ("Throw away 2 POTIONs?": not the list's input task, not the item's actions)
            return f"yes_no (cursor {mc[0] + 1}/2 = {yes[mc[0]]} ; {' / '.join(yes)})"
        if "TASK_BAGMENU_HANDLEINPUT" not in tasks:   # (a message over the bag waits for A: no menu)
            return None
        pc = self.bus.u8((self.s("gBagMenuState") if frlg else self.s("gBagPosition")) + 4) == (3 if frlg else 6)
        if pc and frlg:   # (FRLG's deposit bag: the Items pocket alone, no pocket switch)
            if not lists:
                return f"bag (dépôt au PC, poche {names[pocket]})"
            return (f"bag (dépôt au PC, poche {names[pocket]} ; cursor {lists[0]['top'] + lists[0]['row'] + 1}/"
                    f"{len(rows)} = {here} ; {' / '.join(rows)})")
        pc = "dépôt au PC, " if pc else ""
        if not lists:
            return f"bag ({pc}poche {pocket + 1}/{len(names)} {names[pocket]})"
        return (f"bag ({pc}poche {pocket + 1}/{len(names)} {names[pocket]}, left / right : poche ; cursor "
                f"{lists[0]['top'] + lists[0]['row'] + 1}/{len(rows)} = {here} ; {' / '.join(rows)})")

    def frlg_case(self):
        """FireRed / LeafGreen's TM case and berry pouch (opened from the bag's key items, or to sell): the rows of
        their ListMenu (an id is its slot in gBagPockets[3] / [4]; the TM case puts the HMs first), the cursor; their
        item's actions (TM case: sTMCaseDynamicResources->menuActionIndices +0xC, count +0x10; berry pouch:
        sContextMenuOptions / sContextMenuNumOptions; g3_tables "tm" / "berry"), the berry pouch's toss box (task
        data[8]), a yes / no. None when neither is open."""
        if self.lay.get("badge1") != 0x820:
            return None
        cb, tasks = self.funcs.get(self.callback2(), ""), self.active_tasks()
        try:
            dyn = self.bus.u32(self.s("sTMCaseDynamicResources"))
            if cb == "CB2_BERRYPOUCHIDLE":
                pocket, main, ctx = 4, "TASK_BERRYPOUCHMAIN", "TASK_NORMALCONTEXTMENU_HANDLEINPUT"
                lst, n = self.bus.u32(self.s("sContextMenuOptions")), self.bus.u8(self.s("sContextMenuNumOptions"))
            elif cb == "CB2_IDLE" and 0x02000000 <= dyn < 0x02040000:   # (the TM case's; other screens share the name)
                pocket, main, ctx = 3, "TASK_HANDLELISTINPUT", "TASK_CONTEXTMENU_HANDLEINPUT"
                lst, n = self.bus.u32(dyn + 0xC), self.bus.u8(dyn + 0x10)
            else:
                return None
            slots = self.bus.u32(self.s("gBagPockets") + 8 * pocket)
        except KeyError:
            return None
        key = self.bus.u32(self.sb2() + self.lay["key"]) & 0xFFFF
        lists, rows = self.list_menus(), []
        for text, v in lists[0]["rows"] if lists else []:
            item = self.bus.u16(slots + 4 * v) if 0 <= v < 255 and 0x02000000 <= slots < 0x02040000 else 0
            rows.append(self.bag_row(item, self.bus.u16(slots + 4 * v + 2) ^ key) if item else text)
        k = lists[0]["top"] + lists[0]["row"] if lists else len(rows)
        here = rows[k] if k < len(rows) else "?"
        sell = self.task_named(("TASK_QUANTITYSELECT_HANDLEINPUT", "TASK_SELL_SELECTMULTIPLE"))
        if sell:   # (selling at a Mart from the case: TM case / berry pouch, task data[8] the number)
            q, item = self.bus.u16(sell[1] + 8 + 16), self.bus.u16(self.s("gSpecialVar_ItemId"))
            e = self.items[item] if 0 < item < len(self.items) else {}
            return (f"shop_sell_quantity (x{q} {self.bag_row(item, 0, True)} = ${q * (e.get('price', 0) // 2)} ; up / "
                    f"down : ±1, right / left : ±10, press \"a\" : valider, \"b\" : annuler)")
        box = self.task_named(("TASK_TOSS_SELECTMULTIPLE",))
        if box:
            q, item = self.bus.u16(box[1] + 8 + 16), self.bus.u16(self.s("gSpecialVar_ItemId"))
            e = self.items[item] if 0 < item < len(self.items) else {}
            return (f"bag_quantity (x{q} {self.local(e) if e else '?'} à jeter ; up / down : ±1, right / left : ±10, "
                    f"press \"a\" : valider, \"b\" : annuler)")
        mc = self.menu_cursor()
        if mc and ctx in tasks:
            acts, table = list(self.mem(lst, n)), self.g3_tables()["tm" if pocket == 3 else "berry"]
            if table and len(acts) == n == mc[1] and all(a < 5 for a in acts):
                labels = [self.rs_entry(table, a) for a in acts]
                return f"bag_item ({here} : cursor {mc[0] + 1}/{mc[1]} = {labels[mc[0]]} ; {' / '.join(labels)})"
            return f"bag_item ({here} : cursor {mc[0] + 1}/{mc[1]})"
        if mc and mc[1] == 2 and self.yes_no_labels() and main not in tasks:
            yes = self.yes_no_labels()
            return f"yes_no (cursor {mc[0] + 1}/2 = {yes[mc[0]]} ; {' / '.join(yes)})"
        if main not in tasks:   # (a message waits for A: no menu)
            return None
        name = self.local(self.items[364 if pocket == 3 else 365])
        if not lists:
            return f"bag ({name})"
        return f"bag ({name} : cursor {k + 1}/{len(rows)} = {here} ; {' / '.join(rows)})"

    def pyramid_tables(self):
        """Emerald's Battle Pyramid bag actions table (sMenuActions: USE, TOSS, GIVE, CANCEL, USE (battle), "" without
        function; its USE / TOSS / GIVE texts the bag's item table's), found by its shape; 0 when not found."""
        if not hasattr(self, "_pyramid_table"):
            self._pyramid_table, rom, item = 0, self.rom_bytes(), self.g3_tables()["item"]
            if item and len(rom) > 0x1000:
                u = np.frombuffer(rom[:len(rom) // 4 * 4], "<u4").astype(np.int64)
                n, k = len(u) - 16, (item - 0x08000000) // 4
                use, toss, give = (int(u[k + j]) for j in (0, 2, 6))

                def w(j):
                    return u[j:j + n]
                cand = ((w(0) == use) & (w(2) == toss) & (w(4) == give) & (w(8) == use) & (w(11) == 0) & (w(1) != w(9))
                        & (w(1) & 1 == 1) & (w(3) & 1 == 1) & (w(5) & 1 == 1) & (w(7) & 1 == 1) & (w(9) & 1 == 1))
                hits = np.flatnonzero(cand).tolist()
                self._pyramid_table = 0x08000000 + 4 * hits[0] if hits else 0
        return self._pyramid_table

    def pyramid_bag(self):
        """Emerald's Battle Pyramid bag (CB2_PyramidBag: up to 10 items kept in SaveBlock2's frontier.pyramidBag,
        itemId[lvlMode][10] u16 +0xE2C, quantity[lvlMode][10] u8 +0xE54, lvlMode the low bits of +0xCA9): the rows of
        its ListMenu (an id is the slot; then CLOSE BAG), the cursor; the item's actions (gPyramidBagMenu (heap pointer)
        +0x818 a pointer to the action ids, +0x820 their count; entries of pyramid_tables; 4 of them in a 2 x 2 grid,
        row by row, under HandleMenuActionInput_2x2), the toss box (task data[8]), a yes / no. None when not open."""
        if self.lay.get("static") or self.lay.get("badge1") == 0x820:
            return None
        if self.funcs.get(self.callback2(), "") != "CB2_PYRAMIDBAG":
            return None
        try:
            pm, item_var = self.bus.u32(self.s("gPyramidBagMenu")), self.s("gSpecialVar_ItemId")
        except KeyError:
            return None
        sb2, tasks = self.sb2(), self.active_tasks()
        keys = "up / down : ±1, right / left : ±10, press \"a\" : valider, \"b\" : annuler"
        lvl = min(self.bus.u8(sb2 + 0xCA9) & 3, 1)
        lists, rows = self.list_menus(), []
        for text, v in lists[0]["rows"] if lists else []:
            item = self.bus.u16(sb2 + 0xE2C + 20 * lvl + 2 * v) if 0 <= v < 10 else 0
            rows.append(self.bag_row(item, self.bus.u8(sb2 + 0xE54 + 10 * lvl + v)) if item else text)
        k = lists[0]["top"] + lists[0]["row"] if lists else len(rows)
        here = rows[k] if k < len(rows) else "?"
        box = self.task_named(("TASK_CHOOSEHOWMANYTOTOSS",))
        if box:
            q, item = self.bus.u16(box[1] + 8 + 16), self.bus.u16(item_var)
            e = self.items[item] if 0 < item < len(self.items) else {}
            return f"bag_quantity (x{q} {self.local(e) if e else '?'} à jeter ; {keys})"
        mc = self.menu_cursor()
        if mc and {"HANDLEMENUACTIONINPUT_2X2", "HANDLEMENUACTIONINPUT_SINGLEROW"} & set(tasks):
            lst, n, table = self.bus.u32(pm + 0x818), self.bus.u8(pm + 0x820), self.pyramid_tables()
            acts = list(self.mem(lst, n)) if 0x02000000 <= pm < 0x02040000 else []
            if table and len(acts) == n == mc[1] and all(a < 6 for a in acts):
                labels = [self.rs_entry(table, a) for a in acts]
                if "HANDLEMENUACTIONINPUT_2X2" in tasks and n == 4:
                    return (f"bag_item ({here} : cursor = {labels[mc[0]]} ; ligne 1 : {labels[0]} / {labels[1]} ; "
                            f"ligne 2 : {labels[2]} / {labels[3]})")
                return f"bag_item ({here} : cursor {mc[0] + 1}/{mc[1]} = {labels[mc[0]]} ; {' / '.join(labels)})"
            return f"bag_item ({here} : cursor {mc[0] + 1}/{mc[1]})"
        main = {"TASK_HANDLEPYRAMIDBAGINPUT", "TASK_ITEMSWAPHANDLEINPUT"} & set(tasks)
        if mc and mc[1] == 2 and self.yes_no_labels() and not main:   # ("Throw away 2 POTIONs?")
            yes = self.yes_no_labels()
            return f"yes_no (cursor {mc[0] + 1}/2 = {yes[mc[0]]} ; {' / '.join(yes)})"
        if not main:   # (a message waits for A: no menu)
            return None
        swap = " (déplacement : choisis la place, a / select : poser)" if "TASK_ITEMSWAPHANDLEINPUT" in main else ""
        if not lists:
            return f"bag (sac de la Pyramide{swap})"
        return f"bag (sac de la Pyramide{swap} : cursor {k + 1}/{len(rows)} = {here} ; {' / '.join(rows)})"

    def e_party(self):
        """Emerald / FRLG's party screen (CB2_UpdatePartyMenu): gPartyMenu {menuType:4 +8, slotId s8 +9 (0..5 a
        Pokémon, 6 CONFIRM, 7 CANCEL), slotId2 +0xA, action +0xB, bagItem u16 +0xC}; the actions popup
        (Task_HandleSelectionMenuInput, cursor sMenu): sPartyMenuInternal->actions[] +0xF, numActions +0x17, entries of
        the party actions table (also the item's GIVE / TAKE and the battle's SHIFT / SUMMARY). Actions 8 / 9: the
        switch, 10 Softboiled / Milk Drink (the cursor is then slotId2, slotId the Pokémon chosen first), 5 give an
        item (bagItem), 3 use one (gSpecialVar_ItemId). In battle the game puts gPlayerParty in the
        battle's order while the screen is open. None when it is not open."""
        try:
            if self.callback2() != self.s("CB2_UpdatePartyMenu") & ~1:
                return None
            pm = self.s("gPartyMenu")
        except KeyError:
            return None
        slot, slot2, action = self.bus.u8(pm + 9), self.bus.u8(pm + 0xA), self.bus.u8(pm + 0xB)
        item = self.bus.u16(pm + 0xC)
        party, tasks = self.party(), self.active_tasks()
        confirm, cancel = self.PARTY_BUTTONS.get(self.lang, self.PARTY_BUTTONS["E"])

        def mon(m):
            return f"{m['nick']} L{m['level']} {m['hp']}/{m['max_hp']}" + (f" {m['status']}" if m["status"] else "")
        rows = [mon(m) for m in party] + [cancel]
        mc = self.menu_cursor()
        if mc and "TASK_HANDLESELECTIONMENUINPUT" in tasks and slot < len(party):
            internal, table = self.bus.u32(self.s("sPartyMenuInternal")), self.g3_tables()["party"]
            n = self.bus.u8(internal + 0x17) if 0x02000000 <= internal < 0x02040000 else 0
            acts = list(self.bus.bytes(internal + 0xF, n)) if 0 < n <= 8 else []
            if table and len(acts) == mc[1] and all(a < 40 for a in acts):
                labels = [self.rs_entry(table, a) for a in acts]
                return (f"party_action ({party[slot]['nick']} : cursor {mc[0] + 1}/{mc[1]} = {labels[mc[0]]} ; "
                        f"{' / '.join(labels)})")
            return f"party_action ({party[slot]['nick']} : cursor {mc[0] + 1}/{mc[1]})"
        if mc and mc[1] == 2 and self.yes_no_labels() and "TASK_HANDLECHOOSEMONINPUT" not in tasks:
            yes = self.yes_no_labels()   # (a question over the party: not the input task)
            return f"yes_no (cursor {mc[0] + 1}/2 = {yes[mc[0]]} ; {' / '.join(yes)})"
        if "TASK_HANDLECHOOSEMONINPUT" not in tasks:   # (a message waits for A: no menu; the old fallback below)
            return None
        mover = party[slot]["nick"] if action in (8, 9, 10) and slot < len(party) else None
        if mover:   # (switching, Softboiled / Milk Drink: the cursor is slotId2, slotId the Pokémon chosen first)
            slot = slot2
        here = rows[slot] if slot < len(party) else confirm if slot == 6 else cancel if slot == 7 else None
        if here is None:
            return "party"
        item = item or self.bus.u16(self.s("gSpecialVar_ItemId"))   # (bagItem is the given item; one used: the var)
        e = self.items[item] if 0 < item < len(self.items) else {}
        mode = (f"party_switch (la place où mettre {mover} ; " if mover and action != 10
                else f"party (qui soigner avec les PV de {mover} ; " if mover
                else f"party (à qui donner {self.local(e)} ; " if action == 5 and e
                else f"party (sur qui utiliser {self.local(e)} ; " if action == 3 and e else "party (")
        cur = f"cursor {min(slot, len(party)) + 1}/{len(rows)}" if slot != 6 else "cursor"
        return f"{mode}{cur} = {here} ; {' / '.join(rows)})"

    # region maps -------------------------------------------------------------------------------
    def event_flag(self, n):
        """An event flag of the save (SaveBlock1's flags)."""
        return bool(self.bus.u8(self.sb1() + self.lay["flags"] + (n >> 3)) >> (n & 7) & 1)

    # event legendaries (`./g event`, legends.EVENTS) ---------------------------------------------
    # key -> (key item, the flags the ferry checks, a flag that ends the event): what the distribution (and the usual
    # Action Replay code) leaves in the save. The ferry offers the island when the item is in the bag AND the flag is
    # set (pret scripts). R/S (LilycoveCity_Harbor): FLAG_SYS_GAME_CLEAR, FLAG_SYS_HAS_EON_TICKET 0x853, and not
    # FLAG_ENCOUNTERED_LATIAS_OR_LATIOS 0xCE (met once: the ferry never goes again). Emerald (LilycoveCity_Harbor):
    # FLAG_SYS_GAME_CLEAR, FLAG_ENABLE_SHIP_SOUTHERN_ISLAND 0x8B3 / _BIRTH_ISLAND 0x8D5 / _FARAWAY_ISLAND 0x8D6 /
    # _NAVEL_ROCK 0x8E0. FireRed / LeafGreen (VermilionCity, the Seagallop): the Rainbow Pass (VAR_MAP_SCENE_ONE_ISLAND_
    # POKEMON_CENTER_1F >= 5), FLAG_ENABLE_SHIP_NAVEL_ROCK 0x84A / _BIRTH_ISLAND 0x84B. Items: EON TICKET 275,
    # MYSTICTICKET 370, AURORATICKET 371, OLD SEA MAP 376 (Key Items pocket).
    EVENTS = {"rs": {"eon": (275, (0x853,), 0xCE)},
              "emerald": {"eon": (275, (0x8B3,), None), "aurora": (371, (0x8D5,), None),
                          "oldmap": (376, (0x8D6,), None), "mystic": (370, (0x8E0,), None)},
              "frlg": {"mystic": (370, (0x84A,), None), "aurora": (371, (0x84B,), None)}}

    def _event(self, key):
        import legends
        fam = legends.family(self.name)   # ('' for a hack: no event there)
        return self.EVENTS.get(fam, {}).get(key) if fam == games.GAMES[self.name].get("game3") else None

    def _key_slot(self, item):
        """The Key Items pocket's slot holding this item (0: the first free one), None when there is none."""
        off, slots = self.lay["pockets"][1]
        raw = self.bus.bytes(self.sb1() + off, 4 * slots)
        return next((k for k in range(slots) if (raw[4 * k] | raw[4 * k + 1] << 8) == item), None)

    def _poke(self, addr, data):
        """Write bytes in the emulator's memory (an event unlock only)."""
        start, view = self.emu._region(addr)
        view[addr - start:addr - start + len(data)] = list(data)

    def field_locked(self):
        """A script, a scene or a field menu holds the player (Emerald / FRLG sLockFieldControls and
        sGlobalScriptContextStatus, R/S sScriptContext2Enabled and sScriptContext1Status: 2 = no script)."""
        rs = self.lay.get("static")
        lock = self.bus.u8(self.s("sScriptContext2Enabled" if rs else "sLockFieldControls"))
        status = self.bus.u8(self.s("sScriptContext1Status" if rs else "sGlobalScriptContextStatus"))
        return bool(lock) or status != 2

    def event_state(self, key):
        """True when the event's item is in the bag and its flags are set (or, R/S, its Pokémon already met: the
        ferry never goes again), False when not, None when not read (no game loaded, not an event of this game)."""
        ev = self._event(key)
        if ev is None or not self.ready():
            return None
        item, flags, done = ev
        if done is not None and self.event_flag(done):
            return True
        return self._key_slot(item) is not None and all(self.event_flag(f) for f in flags)

    def event_unlock(self, key):
        """Write the event's key item (Key Items pocket, quantity 1 under the save's key; not twice) and its flags, as
        the distribution did. "" once written, else why not (French)."""
        ev = self._event(key)
        if ev is None:
            return "pas un événement de ce jeu"
        if self.ready() and self.in_battle():
            return "en plein combat : finis-le d'abord"
        if not self.ready() or self.callback2() != self.s("CB2_OVERWORLD") & ~1:
            return "aucune partie sur la carte (écran titre, intro ou un autre écran ouvert) : reviens sur la carte"
        if self.field_locked():
            return "un dialogue, une scène ou un menu est en cours : finis-le ou ferme-le d'abord"
        item, flags, _ = ev
        slot = self._key_slot(item)
        if slot is None:
            slot = self._key_slot(0)
            if slot is None:
                return "la poche OBJETS RARES est pleine"
            key = self.bus.u32(self.sb2() + self.lay["key"]) & 0xFFFF if self.lay["key"] is not None else 0
            self._poke(self.sb1() + self.lay["pockets"][1][0] + 4 * slot,
                       item.to_bytes(2, "little") + (1 ^ key).to_bytes(2, "little"))
        for f in flags:
            a = self.sb1() + self.lay["flags"] + (f >> 3)
            self._poke(a, bytes([self.bus.u8(a) | 1 << (f & 7)]))
        return ""

    @staticmethod
    def map_keys(dx, dy):
        """The presses that move a region map's cursor by (dx, dy) cells: the cursor takes 5 frames a cell and goes on
        while the arrow is held, so a normal arrow press (held 10 frames) moves it 2 cells and a short one
        (hold:right:2) a single cell (R/S/E and FRLG alike)."""
        out = []
        for d, lo, hi in ((dx, "left", "right"), (dy, "up", "down")):
            key, n = (hi if d > 0 else lo), abs(d)
            if n > 1:
                out.append(f"{key}*{n // 2}" if n > 3 else key)
            if n % 2:
                out.append(f"hold:{key}:2")
        return " ".join(out)

    MAP_KEYS = ("flèches : press \"right\" = 2 cases (l'appui normal tient la flèche), press \"hold:right:2\" = 1 case "
                "(pareil pour left / up / down)")

    def hoenn_layout(self):
        """R/S/E: the ROM address of the region map's section layout (28 x 15 section ids, row by row; the cursor's
        cell is cursorPosX - 1, cursorPosY - 2), found before gRegionMapEntries {x, y, width, height, name} by the
        cells of the 16 towns (sections 0..15); 0 when not found."""
        if not hasattr(self, "_hoenn_layout"):
            self._hoenn_layout, rom = 0, self.rom_bytes()
            try:
                ent = self.s("gRegionMapEntries") - 0x08000000
            except KeyError:
                ent = 0
            if 0x3000 < ent < len(rom) - 0x100:
                cells = [rom[ent + 8 * k] + 28 * rom[ent + 8 * k + 1] for k in range(16)]
                for o in range(ent - 420, ent - 0x3000, -1) if max(cells) < 420 else ():
                    if all(rom[o + c] == k for k, c in enumerate(cells)):
                        self._hoenn_layout = 0x08000000 + o
                        break
        return self._hoenn_layout

    def hoenn_map(self):
        """R/S/E: the region map on screen (the Fly map, the PokéNav's map, a wall map), None when there is none.
        struct RegionMap (Emerald sRegionMap, R/S gRegionMap point at the one in use, and keep pointing at it once
        closed): Emerald mapSecId u16 +0, mapSecType +2 (0 nothing: no name shown, 1 a route or a place, 2 a town
        visited: one can fly there, 3 a town not visited, 4 the Battle Frontier once reached), the name +4; R/S the
        name +0, mapSecId +0x14, the type +0x16; both inputCallback +0x18, cursorSprite +0x1C, cursorPosX / Y u16
        +0x54 / +0x56 (1..28, 2..16), their zoomed copies +0x64 / +0x66, the player's icon cell +0x74 / +0x76, zoomed
        +0x78. On screen = its cursor sprite is in use where the struct says (16 x 16 at 8 * pos + 4; zoomed: 32 x 32
        fixed at (0x30, 0x40)) with the cursor's own data (data[1] = 2, data[3] = 1), outside the field."""
        if self.lay.get("badge1") == 0x820:
            return None
        rs = bool(self.lay.get("static"))
        try:
            p, sprites = self.bus.u32(self.s("gRegionMap" if rs else "sRegionMap")), self.s("gSprites")
            cb, field = self.callback2(), self.s("CB2_OVERWORLD") & ~1
            fly = cb == self.s("CB2_FlyRegionMap" if rs else "CB2_FlyMap") & ~1
        except KeyError:
            return None
        if cb == field or not 0x02000000 <= p < 0x0203FF00:
            return None
        zoom, sp = self.bus.u8(p + 0x78), self.bus.u32(p + 0x1C)
        if zoom > 1 or not sprites <= sp < sprites + 64 * 0x44 or (sp - sprites) % 0x44:
            return None
        cx, cy = (self.bus.u16(p + (0x64 if zoom else 0x54)), self.bus.u16(p + (0x66 if zoom else 0x56)))
        if not (1 <= cx <= 28 and 2 <= cy <= 16):
            return None
        if not self.bus.u8(sp + 0x3E) & 1 or self.bus.u16(sp + 0x30) != 2 or self.bus.u16(sp + 0x34) != 1:
            return None
        sx, sy = self.bus.s16(sp + 0x20), self.bus.s16(sp + 0x22)
        if (sx, sy) != (0x30, 0x40) if zoom else abs(sx - 8 * cx - 4) > 8 or abs(sy - 8 * cy - 4) > 8:
            return None
        mapsec, kind = self.bus.u16(p + (0x14 if rs else 0)), self.bus.u8(p + (0x16 if rs else 2))
        name = decode(self.bus.bytes(p + (0 if rs else 4), 20)).strip() if kind else ""
        return {"fly": fly, "zoom": bool(zoom), "x": cx - 1, "y": cy - 2, "name": name, "mapsec": mapsec, "type": kind,
                "player": (self.bus.u16(p + 0x74) - 1, self.bus.u16(p + 0x76) - 2)}

    def hoenn_fly_places(self):
        """R/S/E: the places of the Fly map: [(section, name, visited, [(x, y) cells])]: the 16 towns (sections 0..15,
        their flags FLAG_VISITED_LITTLEROOT_TOWN.. = the first badge's flag + 8 + section), in Emerald the Battle
        Frontier (section 0x3A, FLAG_LANDMARK_BATTLE_FRONTIER 0x8A8)."""
        lay = self.hoenn_layout()
        if not lay:
            return []
        grid = self.mem(lay, 420)
        secs = [(k, self.lay["badge1"] + 8 + k) for k in range(16)]
        if not self.lay.get("static"):
            secs.append((0x3A, 0x8A8))
        out = []
        for sec, flag in secs:
            cells = [(i % 28, i // 28) for i in range(420) if grid[i] == sec]
            if cells:
                out.append((sec, self.mapsec_name(sec) or "?", self.event_flag(flag), cells))
        return out

    def frlg_sections(self):
        """FRLG: the ROM address of the region maps' section grids ([4 maps: Kanto, Sevii 1-3, 4-5, 6-7][2 layers: the
        map, the dungeons][15][22] section ids 0x58..0xC4, 0xC5 nothing), the ROM's only run of 2640 such bytes; 0
        when not found."""
        if not hasattr(self, "_frlg_sections"):
            m = re.search(rb"[\x58-\xc5]{2640}", self.rom_bytes())
            self._frlg_sections = 0x08000000 + m.start() if m else 0
        return self._frlg_sections

    def frlg_dungeon(self, sec):
        """FRLG: (name, text) of a dungeon's preview on the Town Map (the ROM table {section u32, name, text} that
        starts with Viridian Forest 0x7E and Mt. Moon 0x7F); ("", "") when it has none."""
        if not hasattr(self, "_frlg_dungeons"):
            rom, self._frlg_dungeons = self.rom_bytes(), {}
            m = re.search(rb"(?s)\x7e\x00\x00\x00.{8}\x7f\x00\x00\x00.{8}", rom)
            o = m.start() if m else len(rom)
            while o + 12 <= len(rom):
                k, name, text = (int.from_bytes(rom[o + d:o + d + 4], "little") for d in (0, 4, 8))
                if not 0x58 <= k <= 0xC5 or not self.rom_text(name):
                    break
                p = text - 0x08000000
                self._frlg_dungeons[k] = (self.rom_text(name), decode(rom[p:p + 300]) if 0 < p < len(rom) else "")
                o += 12
        return self._frlg_dungeons.get(sec, ("", ""))

    FRLG_REGIONS = {"F": ("KANTO", "ILES SEVII 1-3", "ILES SEVII 4-5", "ILES SEVII 6-7"),
                    "E": ("KANTO", "SEVII ISLANDS 1-3", "SEVII ISLANDS 4-5", "SEVII ISLANDS 6-7")}

    def frlg_map(self):
        """FRLG: the region map on screen (the Town Map item, a wall map, the Fly map), None when there is none (the
        game clears its pointers on closing). sMapCursor: x s16 +0, y s16 +2 (0..21, 0..14), selectedMapsec u16
        +0x14, its type u16 +0x16 (0 nothing, 1 a route, 2 visited: one can fly there, 3 not visited), the dungeon
        layer's type +0x18 (2 / 3); the pointers around it: sRegionMap 0x10 before (mapName[19] +0, dungeonName[19]
        +0x13, type +0x4796 (2 Fly), permissions +0x4797 (the switch button, the dungeon preview, the opening
        animation, Fly), selectedRegion +0x479B, playersRegion +0x479C), sSwitchMapMenu 0xC before (the maps to choose
        from, opened by the map's switch button: currentSelection +0x1CCA, maxSelection +0x1CCC: 1 with
        FLAG_SYS_SEVII_MAP_123 0x845, 3 with FLAG_SYS_SEVII_MAP_4567 0x846), sPlayerIcon 4 after (x, y s16), sFlyMap
        0x18 after, sDungeonMapPreview 8 before (set while a visited dungeon's picture and text are shown: A on
        it, on the Town Map). The names stay from the last place: read only under a type."""
        if self.lay.get("badge1") != 0x820:
            return None
        try:
            mc = self.s("sMapCursor")
        except KeyError:
            return None
        rm, sw, prev, c, icon = (self.bus.u32(mc + d) for d in (-0x10, -0xC, -8, 0, 4))
        if not (0x02000000 <= rm < 0x0203B800 and 0x02000000 <= c < 0x0203FF00):
            return None
        x, y, region = self.bus.s16(c), self.bus.s16(c + 2), self.bus.u8(rm + 0x479B)
        if not (0 <= x < 22 and 0 <= y < 15 and region < 4):
            return None
        kind, dungeon = self.bus.u16(c + 0x16), self.bus.u16(c + 0x18)
        perms, grids = self.bus.bytes(rm + 0x4797, 4), self.frlg_sections()
        return {"fly": self.bus.u8(rm + 0x4796) == 2, "x": x, "y": y, "mapsec": self.bus.u16(c + 0x14), "type": kind,
                "name": decode(self.bus.bytes(rm, 19)).strip() if kind else "", "dungeon": dungeon,
                "mapsec2": self.mem(grids + 660 * region + 330 + 22 * y + x, 1)[0] if grids else 0,   # (dungeon layer)
                "dungeon_name": decode(self.bus.bytes(rm + 0x13, 19)).strip() if dungeon else "",
                "region": region, "home": self.bus.u8(rm + 0x479C), "switch": bool(perms[0]), "preview": bool(perms[1]),
                "switching": sw if 0x02000000 <= sw < 0x0203E000 else 0, "previewing": 0x02000000 <= prev < 0x02040000,
                # (sRegionMapGpuRegs, 0xC after: set during the Town Map's opening / closing animation)
                "moving": self.bus.u32(mc + 0xC) != 0,
                "player": (self.bus.s16(icon), self.bus.s16(icon + 2)) if 0x02000000 <= icon < 0x02040000 else None}

    def frlg_fly_places(self, region=None):
        """FRLG: the places of the Fly map shown (the region selected): [(section, name, visited, [(x, y) cells])]: the
        towns 0x58..0x62 (Pallet Town.. Saffron City, the Indigo Plateau 0x61: FLAG_WORLD_MAP_PALLET_TOWN 0x890 +
        their rank), the Pokémon Centers of Route 4 (0x63, flag 0x8A2) and Route 10 (0x64, 0x8A3), the Sevii Islands
        0x8F..0x95 (One.. Five, Seven, Six: 0x89B + their rank)."""
        grids, m = self.frlg_sections(), self.frlg_map()
        if region is None:
            region = m["region"] if m else 0
        if not grids:
            return []
        grid = self.mem(grids + 660 * region, 330)
        secs = ([(0x58 + k, 0x890 + k) for k in range(11)] + [(0x63, 0x8A2), (0x64, 0x8A3)]
                + [(0x8F + k, 0x89B + k) for k in range(7)])
        out = []
        for sec, flag in secs:
            cells = [(i % 22, i // 22) for i in range(330) if grid[i] == sec]
            if cells:
                out.append((sec, self.mapsec_name(sec) or "?", self.event_flag(flag), cells))
        return out

    # Fly (the `fly <place>` command) -------------------------------------------------------------
    FLY_MOVE = 19   # (Fly's move number)

    def fly_region(self):
        """FRLG: the region map that holds the player's map section (0 Kanto, 1..3 the Sevii maps: the Fly map shows that
        one only), found in the section grids (both layers); 0 when not found."""
        grids = self.frlg_sections()
        if not grids or not self.ready():
            return 0
        sec, data = self.bus.u8(self.s("gMapHeader") + 0x14), self.mem(grids, 2640)
        return next((k for k in range(4) if sec in data[660 * k:660 * k + 660]), 0)

    def fly_places(self):
        """The Fly map's places for the player now: [(section, name, visited, [(x, y) cells])] (FRLG: the map open, else
        the player's region)."""
        if self.lay.get("badge1") != 0x820:
            return self.hoenn_fly_places()
        m = self.frlg_map()
        return self.frlg_fly_places(m["region"] if m else self.fly_region())

    @staticmethod
    def place_key(s):
        """A place's name to compare: lower case, without accents, spaces nor punctuation."""
        return "".join(c for c in unicodedata.normalize("NFKD", s.lower()) if c.isalnum())

    def place_names(self, sec):
        """A section's names an agent may type: the ROM's own and the other language's (an English ROM: its French
        build's, "fr_names"; a French ROM: the English game whose "fr_names" it is), when that ROM file is here."""
        names = [self.mapsec_name(sec) or ""]
        g = games.GAMES[self.name]
        other = g.get("fr_names") or next((n for n, o in games.GAMES.items() if o.get("fr_names") == self.name
                                           and o.get("game3") == g.get("game3")), None)
        key = ("other", sec)
        if other and key not in self._map_name_cache:
            try:
                self._map_name_cache[key] = fr_rom_mapsec(other, sec) if games.rom_path(other).exists() else None
            except Exception:   # noqa: BLE001  (no such ROM file: the ROM's own names only)
                self._map_name_cache[key] = None
        names.append(self._map_name_cache.get(key) or "")
        return [n for n in names if n]

    def fly_match(self, want):
        """(the Fly map's places whose name is `want`, else those whose name contains it; all the places)."""
        places, k = self.fly_places(), self.place_key(want)
        if not k:
            return [], places
        keys = {p[0]: [self.place_key(n) for n in self.place_names(p[0])] for p in places}
        exact = [p for p in places if k in keys[p[0]]]
        return exact or [p for p in places if any(k in n for n in keys[p[0]])], places

    def fly_region_name(self):
        """FRLG: the name of the region map the player is on (KANTO, ILES SEVII 1-3...); "" elsewhere."""
        if self.lay.get("badge1") != 0x820:
            return ""
        m = self.frlg_map()
        return self.FRLG_REGIONS.get(self.lang, self.FRLG_REGIONS["E"])[m["region"] if m else self.fly_region()]

    def fly_elsewhere(self, want):
        """FRLG: the name of a Fly place called `want` on another region map than the player's, else ""."""
        k, here = self.place_key(want), self.fly_region_name()
        if not k or not here:
            return ""
        regions = self.FRLG_REGIONS.get(self.lang, self.FRLG_REGIONS["E"])
        for region in range(4):
            if regions[region] == here:
                continue
            for sec, name, _, _ in self.frlg_fly_places(region):
                if any(k in self.place_key(n) for n in self.place_names(sec)):
                    return f"{name} ({regions[region]})"
        return ""

    def fly_refusals(self):
        """Emerald / FRLG: the party menu's refusals of a field move, from the ROM: {"here": gText_CantUseHere (entry 13
        of sActionStringTable, its 27 text pointers found by their shape: entries 0 and 15 the same text "Choose a
        POKéMON." at two addresses, a single empty one, Emerald's 20th / FRLG's 21st), "badge": gText_CantUseUntilNewBadge
        (the first sentence with "BADGE" near that table's texts)}; {} for Ruby / Sapphire (their texts are printed: the
        game is asked) or when not found."""
        if hasattr(self, "_fly_refusals"):
            return self._fly_refusals
        out = self._fly_refusals = {}
        rom = self.rom_bytes()
        if self.lay.get("static") or len(rom) < 0x1000:
            return out
        empty_at = 21 if self.lay.get("badge1") == 0x820 else 20
        u = np.frombuffer(rom[:len(rom) // 4 * 4], "<u4").astype(np.int64)
        n = len(u) - 30
        cand = u[0:n] != u[15:15 + n]
        for k in range(27):
            cand &= (u[k:k + n] >> 24) == 8
        for c in np.flatnonzero(cand).tolist():
            ptrs = [int(u[c + k]) - 0x08000000 for k in range(27)]
            if any(not 0 <= p < len(rom) for p in ptrs) or [k for k in range(27) if rom[ptrs[k]] == 0xFF] != [empty_at]:
                continue
            first = decode(rom[ptrs[0]:ptrs[0] + 60])
            if not first or first != decode(rom[ptrs[15]:ptrs[15] + 60]):
                continue
            out["here"] = " ".join(decode(rom[ptrs[13]:ptrs[13] + 80]).split())
            texts = [p for k, p in enumerate(ptrs) if k != empty_at]
            lo, hi = min(texts) - 0x1000, max(texts) + 0x1000
            for m in re.finditer(rb"[\x00\xfe]\xbc\xbb\xbe\xc1\xbf", rom[lo:hi]):   # (" BADGE" / "\nBADGE")
                s = rom.rfind(b"\xff", lo, lo + m.start()) + 1
                text = decode(rom[s:rom.index(b"\xff", s)])
                if text.rstrip().endswith((".", "!")):
                    out["badge"] = " ".join(text.split())
                    break
            break
        return out

    def map_screen(self):
        """A region map on screen: {"menu": the `menu:` line, "lines": the `screen:` lines (the Fly map's places)},
        None when there is none."""
        frlg = self.lay.get("badge1") == 0x820
        m = None if self.in_battle() else self.frlg_map() if frlg else self.hoenn_map()
        if not m or self.screen_black():
            return None
        x, y, keys = m["x"], m["y"], self.MAP_KEYS
        here = m["name"] or "— (rien)"
        if frlg and m["dungeon_name"]:
            here += f" + {m['dungeon_name']}" + (
                " (pas encore visité)" if m["dungeon"] != 2 else
                " (press \"a\" : son image et son texte)" if m["preview"] and self.frlg_dungeon(m["mapsec2"])[0] else "")
        buttons = ""
        if frlg:   # (the map's own buttons, at its right edge: the cursor goes on them)
            regions = self.FRLG_REGIONS.get(self.lang, self.FRLG_REGIONS["E"])
            region = regions[m["region"]]
            if m["previewing"]:   # (a dungeon's picture and text over the map)
                name, text = self.frlg_dungeon(m["mapsec2"])
                return {"menu": f"region_map_preview ({name or m['dungeon_name'] or '?'} : l'image du lieu et son texte ; "
                                f"\"b\" : retour à la carte)",
                        "lines": ["  " + ln.strip() for ln in text.split("\n") if ln.strip()]}
            if m["switching"]:   # (the maps to choose from, drawn small one under the other)
                k = self.bus.u8(m["switching"] + 0x1CCA)
                n = max(self.bus.u8(m["switching"] + 0x1CCC), k) + 1
                if n <= 4:
                    return {"menu": f"region_map_switch (cursor {k + 1}/{n} = {regions[k]} ; {' / '.join(regions[:n])} ; "
                                    f"up / down : choisir, \"a\" : afficher cette carte, \"b\" : annuler)", "lines": []}
            if m["moving"]:   # (the Town Map unfolds or folds: no key is read meanwhile)
                return {"menu": "region_map (la carte s'ouvre ou se ferme : attends, press \"wait60\")", "lines": []}
            if (x, y) == (21, 13):
                here = "le bouton ANNULER (press \"a\" : fermer)"
            elif (x, y) == (21, 11) and m["switch"]:
                here = "le bouton de changement de carte (press \"a\" : choisir une autre carte)"
            buttons = f" ; carte {region}" + (" ; bouton changer de carte en (21,11)" if m["switch"] else "")
        if not m["fly"]:
            you = "" if not m["player"] or m["player"] == (x, y) else f" ; toi : case ({m['player'][0]},{m['player'][1]})"
            if frlg and m["region"] != m["home"]:
                you = " ; toi : sur une autre carte"
            what = {2: ", déjà visité", 3: ", pas encore visité", 4: ", déjà visité"}.get(m["type"], "")
            if not frlg and m["zoom"]:
                return {"menu": f"region_map (vue rapprochée ; cursor ({x},{y}) = {here}{what}{you} ; chaque flèche "
                                f"déplace la carte d'une case sous le curseur, \"a\" : vue d'ensemble, \"b\" : retour)",
                        "lines": []}
            size = "x 0..21, y 0..14" if frlg else "x 0..27, y 0..14"
            close = "\"b\" : fermer" if frlg else "\"a\" : vue rapprochée (PokéNav seulement), \"b\" : fermer"
            return {"menu": f"region_map (cursor ({x},{y}) = {here}{what}{you}{buttons} ; cases {size} ; {keys} ; "
                            f"{close})", "lines": []}
        lines, can, cannot = [], 0, []
        for sec, name, visited, cells in self.frlg_fly_places(m["region"]) if frlg else self.hoenn_fly_places():
            tx, ty = min(cells, key=lambda c: (abs(c[0] - x) + abs(c[1] - y), c))
            if not visited:
                cannot.append(name)
                continue
            can += 1
            if (x, y) in cells:
                lines.append(f"» {name} ({x},{y}) : le curseur y est, press \"a\"")
            else:
                lines.append(f"  {name} ({tx},{ty}) : press \"{self.map_keys(tx - x, ty - y)} a\"")
        if cannot:
            lines.append("  (pas encore visités, vol impossible : " + ", ".join(cannot) + ")")
        what = (" : vol possible, press \"a\"" if m["type"] in (2, 4) else
                " : pas encore visité, vol impossible" if m["type"] == 3 else
                "" if here.startswith("le bouton") else " : pas une destination")
        return {"menu": f"fly_map (cursor ({x},{y}) = {here}{what}{buttons} ; {can} destinations sous screen: avec les "
                        f"touches depuis le curseur ; {keys} ; \"b\" : annuler)", "lines": lines}

    # Pokédex -----------------------------------------------------------------------------------
    def dex_entries(self):
        """(ROM address, entry size) of gPokedexEntries {categoryName[12], height u16 +0xC (0.1 m), weight u16 +0xE
        (0.1 kg), the text's pointer +0x10 (R/S: two pages +0x10 / +0x14), ...}: 0x20 bytes an entry in Emerald, 0x24
        in R/S and FRLG, the national number its index; found by the heights and weights of entries 1..4 (7 / 69,
        10 / 130, 20 / 1000, 6 / 85: the same in every language). (0, 0) when not found."""
        if not hasattr(self, "_dex_entries"):
            self._dex_entries, rom = (0, 0), self.rom_bytes()
            want = [bytes([h & 255, h >> 8, w & 255, w >> 8]) for h, w in ((7, 69), (10, 130), (20, 1000), (6, 85))]
            at = rom.find(want[0])
            while at >= 0 and not self._dex_entries[0]:
                for size in (0x20, 0x24):
                    if all(rom[at + size * k:at + size * k + 4] == w for k, w in enumerate(want)):
                        self._dex_entries = (0x08000000 + at - 0xC - size, size)
                at = rom.find(want[0], at + 1)
        return self._dex_entries

    def dex_species(self, nat):
        """The species entry (data/gen3) of a national Pokédex number; {} when there is none."""
        if not hasattr(self, "_by_dex"):
            self._by_dex = {}
            for e in self.species:
                if e.get("national_dex_number"):
                    self._by_dex.setdefault(e["national_dex_number"], e)
        return self._by_dex.get(nat, {})

    def dex_size(self, height, weight):
        """Height and weight as the Pokédex writes them (French: metres and kg; English: feet / inches and lbs, with
        the game's own rounding)."""
        if self.lang != "E":
            return f"{height // 10},{height % 10} m", f"{weight // 10},{weight % 10} kg"
        inches = height * 10000 // 254
        inches += 10 if inches % 10 >= 5 else 0
        lbs = weight * 100000 // 4536
        lbs += 10 if lbs % 10 >= 5 else 0
        return f"{inches // 120}'{inches % 120 // 10:02d}\"", f"{lbs // 100}.{lbs // 10 % 10} lbs."

    def dex_entry(self, nat, owned=True):
        """A Pokédex entry: {"category", "height", "weight", "pages": [text...]} (a species only seen: the game shows
        ????? and no text)."""
        table, size = self.dex_entries()
        rom, o = self.rom_bytes(), table - 0x08000000 + size * nat
        if not table or not owned or not 0 < nat <= 386:
            return {"category": "?????", "height": "???", "weight": "???", "pages": []}
        cat = decode(rom[o:o + 12]).strip() + (" POKéMON" if self.lang == "E" else "")
        height, weight = self.dex_size(rom[o + 12] | rom[o + 13] << 8, rom[o + 14] | rom[o + 15] << 8)
        pages = []
        for k in range(2 if self.lay.get("static") else 1):
            p = int.from_bytes(rom[o + 16 + 4 * k:o + 20 + 4 * k], "little") - 0x08000000
            if 0 < p < len(rom):
                pages.append(decode(rom[p:p + 400]).strip())
        return {"category": cat, "height": height, "weight": weight, "pages": pages}

    def dex_search_options(self):
        """R/S/E: the Pokédex search screen's criteria (sSearchOptions: 6 entries {options pointer, the task data
        index of its cursor, of its scroll offset, count u16}: name, colour, type 1, type 2, order, mode; found by
        those indexes and counts, the same in every language): [(cursor index, scroll index, [option texts])]; an
        options list is {description pointer, title pointer} an entry. [] when not found."""
        if not hasattr(self, "_dex_search"):
            rom, out = self.rom_bytes(), []
            m = re.search(rb"(?s)(....)\x06\x07\x0a\x00(....)\x08\x09\x0b\x00(....)\x0a\x0b\x12\x00(....)\x0c\x0d\x12\x00"
                          rb"(....)\x04\x05\x06\x00(....)\x02\x03\x02\x00", rom)
            for k, n in enumerate((10, 11, 18, 18, 6, 2)) if m else ():
                p = int.from_bytes(m.group(k + 1), "little") - 0x08000000
                texts = [self.rom_text(int.from_bytes(rom[p + 8 * j + 4:p + 8 * j + 8], "little")) or "?"
                         for j in range(n)] if 0 < p < len(rom) - 8 * n else []
                out.append(((6, 8, 10, 12, 4, 2)[k], (7, 9, 11, 13, 5, 3)[k], texts))
            self._dex_search = out if all(t for _, _, t in out) else []
        return self._dex_search

    # (the Pokédex's words drawn as pictures, as on screen: its START menu, an entry's tabs, the search screen)
    DEX_WORDS = {
        "F": {"menu": ["RETOUR LISTE", "HAUT DE LISTE", "BAS DE LISTE", "FERMER POKéDEX"], "back": "RETOUR POKéDEX",
              "tabs": ["ZONE", "CRI", "TAIL.", "RETOUR"], "rs_tabs": ["PAGE", "ZONE", "CRI", "TAIL."],
              "top": ["RECH.", "TRI", "RETOUR"], "rows": ["NOM", "COUL.", "TYPE", "TYPE", "ORDRE", "MODE", "OK"]},
        "E": {"menu": ["BACK TO LIST", "LIST TOP", "LIST BOTTOM", "CLOSE POKéDEX"], "back": "BACK TO POKéDEX",
              "tabs": ["AREA", "CRY", "SIZE", "CANCEL"], "rs_tabs": ["PAGE", "AREA", "CRY", "SIZE"],
              "top": ["SEARCH", "SHIFT", "CANCEL"], "rows": ["NAME", "COLOR", "TYPE", "TYPE", "ORDER", "MODE", "OK"]}}

    def hoenn_dex(self):
        """R/S/E: the Pokédex on screen (its callback CB2_Pokedex; R/S MainCB = CB2_InitPokedex + 0x374), told by its
        input tasks. struct PokedexView (Emerald sPokedexView, R/S gPokedexView): the list {national number u16,
        seen:1, owned:1} 4 bytes a row, pokemonListCount u16 +0x60C, selectedPokemon +0x60E, dexMode +0x612 (0 Hoenn,
        1 national), dexOrder +0x616, seenCount +0x61A, ownCount +0x61C, currentPage +0x64A, isSearchResults +0x64C,
        selectedScreen +0x64D (an entry's tab; Emerald: area, cry, size, cancel; R/S: page, area, cry, size, and
        +0x64E the text's page), the START menu: Emerald menuIsOpen +0x64F, menuCursorPos u16 +0x650; R/S +0x650 /
        +0x652. sPokedexListItem points at the row whose entry is shown. The search task's data: [0] the top bar's
        item, [1] the criterion, then each criterion's cursor and scroll (dex_search_options). {"menu", "lines"}."""
        if self.lay.get("badge1") == 0x820:
            return None
        rs, cb = bool(self.lay.get("static")), self.callback2()
        try:
            if self.funcs.get(cb, "") != "CB2_POKEDEX" and not (rs and cb == (self.s("CB2_InitPokedex") & ~1) + 0x374):
                return None
            v, item = self.bus.u32(self.s("gPokedexView" if rs else "sPokedexView")), self.bus.u32(self.s("sPokedexListItem"))
        except KeyError:
            return None
        if not 0x02000000 <= v < 0x0203F000:
            return None
        tasks = set(self.active_tasks())
        words = self.DEX_WORDS.get(self.lang, self.DEX_WORDS["E"])
        count, sel, mode, order = (self.bus.u16(v + o) for o in (0x60C, 0x60E, 0x612, 0x616))
        opts = self.dex_search_options()

        def row(a):
            nat, fl = self.bus.u16(a), self.bus.u16(a + 2)
            e = self.dex_species(nat)
            num = e.get("hoenn_dex_number", 0) if mode == 0 else nat
            return (f"N°{num:03d} {self.local(e) if fl & 1 and e else '-----'}",
                    "capturé" if fl & 2 else "vu" if fl & 1 else "pas vu", nat, fl)
        # the search screen
        search = self.task_named(("TASK_HANDLESEARCHPARAMETERINPUT", "TASK_HANDLESEARCHMENUINPUT",
                                  "TASK_HANDLESEARCHTOPBARINPUT", "TASK_SEARCHCOMPLETEWAITFORINPUT"))
        if search:
            d = [self.bus.u16(search[1] + 8 + 2 * k) for k in range(16)]
            # (the MODE criterion: only with the National Pokédex, SaveBlock2's pokedex.nationalMagic +0x1A = 0xDA)
            national = self.bus.u8(self.sb2() + 0x1A) == 0xDA
            shown = [k for k in ((0, 1, 2, 3, 4, 5, 6) if d[0] == 0 else (4, 5, 6)) if k != 5 or national]

            def value(k):
                c, s, texts = opts[k]
                return texts[d[c] + d[s]] if d[c] + d[s] < len(texts) else "?"
            crit = []
            for k in shown if opts else ():
                if k == 2:
                    crit.append(f"{words['rows'][2]} = {value(2)} + {value(3)}")
                elif k in (0, 1, 4, 5):
                    crit.append(f"{words['rows'][k]} = {value(k)}")
            crit = " ; ".join(crit)
            if search[0] == "TASK_SEARCHCOMPLETEWAITFORINPUT":
                return {"menu": "pokedex_search (recherche finie, son message à l'écran : press \"a\")", "lines": []}
            if search[0] == "TASK_HANDLESEARCHTOPBARINPUT" and d[0] < 3:
                top = words["top"]
                return {"menu": f"pokedex_search (barre du haut : cursor {d[0] + 1}/3 = {top[d[0]]} ; {' / '.join(top)} ; "
                                f"left / right : choisir, \"a\" : entrer ({top[0]} : chercher par critères, {top[1]} : "
                                f"changer l'ordre de la liste), \"b\" : retour à la liste ; {crit})", "lines": []}
            if search[0] == "TASK_HANDLESEARCHMENUINPUT" and d[1] < 7 and opts:
                here = words["rows"][d[1]] + (f" 1 ({value(2)})" if d[1] == 2 else f" 2 ({value(3)})" if d[1] == 3
                                              else "" if d[1] == 6 else f" ({value(d[1])})")
                return {"menu": f"pokedex_search ({words['top'][min(d[0], 2)]} : cursor = {here} ; {crit} ; "
                                f"{words['rows'][6]} ; flèches : choisir un critère, \"a\" : ouvrir sa liste "
                                f"({words['rows'][6]} : lancer), \"b\" : retour à la barre du haut)", "lines": []}
            if search[0] == "TASK_HANDLESEARCHPARAMETERINPUT" and d[1] < 6 and opts:
                c, s, texts = opts[d[1]]
                k = d[c] + d[s]
                if k < len(texts):
                    name = words["rows"][d[1]] + (" 1" if d[1] == 2 else " 2" if d[1] == 3 else "")
                    return {"menu": f"pokedex_search ({name} : cursor {k + 1}/{len(texts)} = {texts[k]} ; "
                                    f"{' / '.join(texts)} ; up / down : choisir, \"a\" : valider, \"b\" : annuler)",
                            "lines": []}
            return {"menu": "pokedex_search", "lines": []}
        # an entry's pages
        info = {"TASK_HANDLEINFOSCREENINPUT", "TASK_PAGESCREENPROCESSINPUT"} & tasks
        area = {"TASK_WAITFORAREASCREENINPUT", "TASK_AREASCREENPROCESSINPUT"} & tasks
        cry = {"TASK_HANDLECRYSCREENINPUT", "TASK_CRYSCREENPROCESSINPUT"} & tasks
        size = {"TASK_HANDLESIZESCREENINPUT", "TASK_SIZESCREENPROCESSINPUT"} & tasks
        if (info or area or cry or size) and 0x02000000 <= item < 0x0203F000:
            label, state, nat, fl = row(item)
            e = self.dex_entry(nat, bool(fl & 2))
            tabs = words["rs_tabs" if rs else "tabs"]
            if area:
                where = ""
                if not rs:   # (Emerald: the places found, sPokedexAreaScreen: overworld areas +0x10 {group, map,
                    try:     # section u16}, their count +0x110, the special areas' count +0x112, sections +0x620)
                        a = self.bus.u32(self.s("sPokedexAreaScreen"))
                    except KeyError:
                        a = 0
                    if 0x02000000 <= a < 0x0203F000:
                        n1, n2 = min(self.bus.u16(a + 0x110), 0x40), min(self.bus.u16(a + 0x112), 0x20)
                        secs = ([self.bus.u16(a + 0x12 + 4 * k) for k in range(n1)]
                                + [self.bus.u16(a + 0x620 + 2 * k) for k in range(n2)])
                        names = list(dict.fromkeys(self.mapsec_name(s) or "?" for s in secs))
                        where = " : " + (", ".join(names) if names else "aucune zone connue")
                return {"menu": f"pokedex_area ({label}, les zones où il vit sur la carte{where} ; \"b\" : retour à la "
                                f"fiche" + ("" if rs else ", left / right : autre onglet") + ")", "lines": []}
            if cry:
                return {"menu": f"pokedex_cry ({label} ; \"a\" : écouter son cri, \"b\" : retour à la fiche"
                                + ("" if rs else ", left / right : autre onglet") + ")", "lines": []}
            if size:
                return {"menu": f"pokedex_size ({label}, {e['height']}, sa taille à côté du dresseur ; \"b\" : retour à "
                                f"la fiche" + ("" if rs else ", left / right : autre onglet") + ")", "lines": []}
            tab = self.bus.u8(v + 0x64D)
            page = self.bus.u8(v + 0x64E) if rs else 0
            text = e["pages"][page] if page < len(e["pages"]) else ""
            pages = (f" ; texte page {page + 1}/2 (\"a\" sur {tabs[0]} : l'autre page)" if rs and e["pages"] else "")
            end = ", \"b\" : retour à la liste" if rs else f" ({tabs[3]} ou \"b\" : retour à la liste)"
            return {"menu": f"pokedex_entry ({label}, {state} ; {e['category']}, {e['height']}, {e['weight']}{pages} ; "
                            f"onglets : cursor {min(tab, 3) + 1}/4 = {tabs[min(tab, 3)]} ; {' / '.join(tabs)} ; left / "
                            f"right : onglet, \"a\" : l'ouvrir{end}, up / down : le Pokémon vu d'avant / d'après)",
                    "lines": ["  " + ln.strip() for ln in text.split("\n") if ln.strip()]}
        # the list and its START menu
        results = bool(self.bus.u8(v + 0x64C) & 1)
        menus = {"TASK_HANDLEPOKEDEXSTARTMENUINPUT", "TASK_POKEDEXMAINSCREENMENU",
                 "TASK_HANDLESEARCHRESULTSSTARTMENUINPUT", "TASK_POKEDEXRESULTSSCREENMENU"} & tasks
        lists = {"TASK_HANDLEPOKEDEXINPUT", "TASK_POKEDEXMAINSCREEN", "TASK_HANDLESEARCHRESULTSINPUT",
                 "TASK_POKEDEXRESULTSSCREEN"} & tasks
        if not (menus or lists) or not count or sel >= count or count > 387:
            return None
        results = results or bool({"TASK_HANDLESEARCHRESULTSINPUT", "TASK_POKEDEXRESULTSSCREEN",
                                   "TASK_HANDLESEARCHRESULTSSTARTMENUINPUT", "TASK_POKEDEXRESULTSSCREENMENU"} & tasks)
        lines = []
        for i in range(max(0, sel - 4), min(count, sel + 5)):
            label, state, _, _ = row(v + 4 * i)
            lines.append(("» " if i == sel else "  ") + f"{label} ({state})")
        label, state, _, _ = row(v + 4 * sel)
        if menus:
            names = words["menu"][:3] + [words["back"], words["menu"][3]] if results else words["menu"]
            k = self.bus.u16(v + (0x652 if rs else 0x650))
            if k < len(names):
                return {"menu": f"pokedex_menu (cursor {k + 1}/{len(names)} = {names[k]} ; {' / '.join(names)} ; \"b\" : "
                                f"fermer ce menu)", "lines": lines}
            return {"menu": "pokedex_menu", "lines": lines}
        how = ""
        if len(opts) == 6:
            how = (f" ; {opts[5][2][mode] if mode < 2 else '?'}, {opts[4][2][order] if order < 6 else '?'}")
        totals = (f"résultats de la recherche : {count}" if results else
                  f"vus {self.bus.u16(v + 0x61A)}, pris {self.bus.u16(v + 0x61C)}")
        return {"menu": f"pokedex (cursor {sel + 1}/{count} = {label}, {state} ; {totals}{how} ; up / down : ±1, left / "
                        f"right : ±7, \"a\" : sa fiche (un Pokémon vu), \"start\" : menu, \"select\" : recherche, \"b\" : "
                        + ("retour au Pokédex)" if results else "fermer)"), "lines": lines}

    # Emerald's PokéNav ---------------------------------------------------------------------------
    # the main menu's items are drawn as pictures (sMenuItems ids 0..13: map, condition, match call, ribbons, switch off,
    # party, search, cancel, cool, beauty, cute, smart, tough, cancel)
    NAV_WORDS = {"F": ["CARTE DE HOENN", "CONDITION", "MATCH PHONE", "RUBANS", "ETEINDRE", "EQUIPE PKMN", "RECHERCHE",
                       "RETOUR", "SANG-FROID", "BEAUTE", "GRACE", "INTELLIGENCE", "ROBUSTESSE", "RETOUR"],
                 "E": ["HOENN MAP", "CONDITION", "MATCH CALL", "RIBBONS", "SWITCH OFF", "PARTY PKMN", "SEARCH", "CANCEL",
                       "COOL", "BEAUTY", "CUTE", "SMART", "TOUGH", "CANCEL"]}
    NAV_MENUS = [[0, 1, 4], [0, 1, 2, 4], [0, 1, 2, 3, 4], [5, 6, 7], [8, 9, 10, 11, 12, 13]]   # (by menu type)
    NAV_PAGES = {7: "pokenav_condition (l'état (condition) d'un Pokémon de l'équipe ; up / down : le Pokémon suivant, "
                    "\"b\" : retour)",
                 8: "pokenav_search (les Pokémon classés par ce critère ; up / down : choisir, \"a\" : son état, "
                    "\"b\" : retour)",
                 9: "pokenav_condition (l'état d'un Pokémon trouvé par la recherche ; \"b\" : retour)",
                 12: "pokenav_ribbons (les Pokémon qui ont des rubans ; up / down : choisir, \"a\" : ses rubans, "
                     "\"b\" : retour)",
                 13: "pokenav_ribbons (les rubans d'un Pokémon ; flèches : choisir un ruban, \"b\" : retour)"}

    def match_call_tables(self):
        """Emerald, ROM tables found by their shape: gTrainers (0x28 bytes an entry: class +1, name +4, party size u32
        +0x20 1..6 and a party pointer +0x24 for 300 entries, entry 0 empty), gTrainerClassNames (13 bytes each, just
        before it), gRematchTable (16 bytes an entry, trainerIds[0] first: entries 0x41.. are the gym leaders, the
        trainers after Roxanne 265 with her class), sMatchCallHeaders (21 header pointers; headers 9.. type 5 with
        rematch ids 0x41..). {} when not found."""
        if hasattr(self, "_mc_tables"):
            return self._mc_tables
        self._mc_tables, rom = {}, self.rom_bytes()
        if len(rom) < 0x100000:
            return self._mc_tables
        u = np.frombuffer(rom[:len(rom) // 4 * 4], "<u4").astype(np.int64)
        n = len(u) - 3100
        ok = u[8:8 + n] == 0
        for k in range(1, 6):
            size, ptr = u[10 * k + 8:10 * k + 8 + n], u[10 * k + 9:10 * k + 9 + n]
            ok &= (size >= 1) & (size <= 6) & ((ptr >> 25) == 4)
        hits = [c for c in np.flatnonzero(ok).tolist()
                if all(1 <= u[c + 10 * k + 8] <= 6 and u[c + 10 * k + 9] >> 25 == 4 for k in range(6, 300))]
        if not hits:
            return self._mc_tables
        tr = 4 * hits[0]
        leaders = [k for k in range(265, 300) if rom[tr + 40 * k + 1] == rom[tr + 40 * 265 + 1]][:4]
        h = np.frombuffer(rom[:len(rom) // 2 * 2], "<u2").astype(np.int64)
        m = len(h) - 1200
        ok = np.ones(m, bool)
        for j, t in enumerate(leaders):
            ok &= h[8 * (0x41 + j):8 * (0x41 + j) + m] == t
        rem = np.flatnonzero(ok)
        ok = np.ones(len(u) - 30, bool)
        for k in range(9, 13):   # (headers 9..12: type 5, rematch ids 0x41..0x44)
            p = u[k:k + len(u) - 30] - 0x08000000
            p = np.where((p >= 0) & (p < len(rom) - 8), p, 0)
            ok &= (np.frombuffer(rom, np.uint8)[p] == 5) & (np.frombuffer(rom, np.uint8)[p + 4] == 0x41 + k - 9)
        heads = None
        for c in np.flatnonzero(ok).tolist():
            p = [int(u[c + k]) - 0x08000000 for k in range(21)]
            if all(0 <= x < len(rom) - 16 for x in p):
                heads = 4 * c
                break
        if len(leaders) == 4 and len(rem) and heads is not None:
            self._mc_tables = {"trainers": tr, "classes": (tr - 858) & ~3, "rematch": 2 * int(rem[0]), "headers": heads}
        return self._mc_tables

    def match_call_name(self, special, header):
        """A Match Call entry's line as the list shows it: "LA RESISTANTE ROXANNE" (a header's description and name:
        types 2 / 5 {rematch id u16 +4, description +8, name +0xC or the rematch's trainer}, the others {description
        +4, name +8}), "AROMA ROSE" (a trainer of the rematch table: class and name); "?" when not found."""
        t, rom = self.match_call_tables(), self.rom_bytes()
        if not t:
            return "?"

        def u32(o):
            return int.from_bytes(rom[o:o + 4], "little")

        def text(p):
            return self.rom_text(p) or "" if 0x08000000 <= p < 0x08000000 + len(rom) else ""

        def trainer(rm):
            k = int.from_bytes(rom[t["rematch"] + 16 * rm:t["rematch"] + 16 * rm + 2], "little")
            e = t["trainers"] + 40 * k
            if not 0 < k < 900 or e + 40 > len(rom):
                return "", ""
            c = t["classes"] + 13 * rom[e + 1]
            return decode(rom[c:c + 13]), decode(rom[e + 4:e + 16])
        if not special:
            return " ".join(trainer(header)).strip() or "?"
        if header >= 21:
            return "?"
        p = u32(t["headers"] + 4 * header) - 0x08000000
        if not 0 <= p < len(rom) - 16:
            return "?"
        if rom[p] in (2, 5):   # (type 2, Wally: +0xC points to his texts by progress, the name is his trainer's)
            rm = int.from_bytes(rom[p + 4:p + 6], "little")
            desc, name = text(u32(p + 8)), (text(u32(p + 12)) if rom[p] == 5 else "") or trainer(rm)[1]
        else:
            desc, name = text(u32(p + 4)), text(u32(p + 8))
        return f"{desc} {name}".strip() or "?"

    def pokenav_menu(self):
        """Emerald's PokéNav (callback2 CB2_Pokenav, its task Task_Pokenav 0x2C after it, the same in every language):
        gPokenavResources {currentMenuCb1 +0, currentMenuIndex u32 +4 (0..5 the main menu and its submenus, 6 the map
        (map_screen), 7 a party Pokémon's condition, 8 the search results, 9 one found, 11 Match Call, 12 / 13 ribbons),
        substructPtrs[] +0x10}: [1] the menu handler {menuType u16 +0 (sMenuItems row), cursorPos s16 +2,
        currMenuItem +4}; Match Call: [5] {optionCursorPos u16 +0, maxOptionId +2, option ids pointer +4}, [6] +0x1C the
        options' arrow (set while CALL / CHECK / CANCEL is shown), [17] the list: windowState +0x888 {windowTopIndex,
        listLength, entriesOffscreen, selectedIndexOffset, entriesOnscreen u16, item size u32 +0xC, items +0x10}, items
        {isSpecialTrainer, mapSec, headerId u16}. None elsewhere."""
        if self.lay.get("static") or self.lay.get("badge1") == 0x820:
            return None
        try:
            res = self.bus.u32(self.s("gPokenavResources"))
        except KeyError:
            return None
        cb = self.callback2()
        if not 0x02000000 <= res < 0x0203F000 or not any(
                self.bus.u32(self.s("gTasks") + 0x28 * i) & ~1 == cb + 0x2C and self.bus.u8(self.s("gTasks") + 0x28 * i + 4)
                for i in range(16)):
            return None
        idx, subs = self.bus.u32(res + 4), [self.bus.u32(res + 0x10 + 4 * k) for k in range(19)]

        def ok(p):
            return 0x02000000 <= p < 0x0203F000
        words = self.NAV_WORDS.get(self.lang, self.NAV_WORDS["E"])
        if idx <= 5 and ok(subs[1]):
            kind, cur = self.bus.u16(subs[1]), self.bus.s16(subs[1] + 2)
            if kind < len(self.NAV_MENUS) and 0 <= cur < len(self.NAV_MENUS[kind]):
                items = [words[i] for i in self.NAV_MENUS[kind]]
                title = ("MENU PRINCIPAL", "MENU PRINCIPAL", "MENU PRINCIPAL", words[1], words[6])[kind]
                back = "éteindre" if kind < 3 else "retour"
                return (f"pokenav ({title} : cursor {cur + 1}/{len(items)} = {items[cur]} ; {' / '.join(items)} ; "
                        f"\"a\" : choisir, \"b\" : {back})")
        if idx == 11 and ok(subs[17]) and ok(subs[5]):
            ws = subs[17] + 0x888
            top, n, sel = self.bus.u16(ws), self.bus.u16(ws + 2), self.bus.u16(ws + 6)
            size, items = self.bus.u32(ws + 0xC), self.bus.u32(ws + 0x10)
            if not (0 < n <= 100 and size == 4 and ok(items) and top + sel < n):
                return "pokenav_match_call"
            raw = self.bus.bytes(items, 4 * n)

            def row(k):
                place = self.mapsec_name(raw[4 * k + 1]) or ("INCONNU" if self.lang == "F" else "UNKNOWN")
                return f"{self.match_call_name(raw[4 * k], raw[4 * k + 2] | raw[4 * k + 3] << 8)}, {place}"
            k = top + sel
            if ok(subs[6]) and self.bus.u32(subs[6] + 0x1C):   # (the options box over the list)
                mc, ids = subs[5], self.bus.u32(subs[5] + 4)
                cur, count = self.bus.u16(mc), self.bus.u16(mc + 2) + 1
                texts = self.match_call_option_texts(ids)
                opts = list(self.mem(ids, count)) if count <= 3 else []
                if texts and opts and all(o < 3 for o in opts) and cur < count:
                    labels = [texts[o] for o in opts]
                    return (f"pokenav_match_call ({row(k)} : cursor {cur + 1}/{count} = {labels[cur]} ; "
                            f"{' / '.join(labels)} ; \"a\" : choisir, \"b\" : retour)")
                return f"pokenav_match_call ({row(k)} : cursor {cur + 1}/{count})"
            page = [row(j) for j in range(top, min(n, top + 8))]
            return (f"pokenav_match_call (cursor {k + 1}/{n} = {row(k)} ; cette page : {' / '.join(page)} ; up / down : "
                    f"±1, right / left : page, \"a\" : appeler..., \"b\" : retour)")
        return self.NAV_PAGES.get(idx)

    def match_call_option_texts(self, ids):
        """Emerald: sMatchCallOptionTexts (CALL, CHECK, CANCEL): the first 3 ROM text pointers close together (within
        0x40) and short texts in the 0x800 bytes after the option ids' tables (sMatchCallOptionsNoCheckPage)."""
        if not hasattr(self, "_mc_options"):
            self._mc_options, rom = [], self.rom_bytes()
            o0 = ids - 0x08000000
            for o in range(o0 & ~3, min(o0 + 0x800, len(rom) - 12), 4) if 0 < o0 < len(rom) else ():
                p = [int.from_bytes(rom[o + 4 * k:o + 4 * k + 4], "little") - 0x08000000 for k in range(3)]
                if all(0 <= x < len(rom) for x in p) and max(p) - min(p) < 0x40:
                    t = [decode(rom[x:x + 20]) for x in p]
                    if all(t) and all(len(s) <= 10 for s in t):
                        self._mc_options = t
                        break
        return self._mc_options

    def dex_screen(self):
        """The Pokédex on screen: {"menu": the `menu:` line, "lines": the `screen:` lines}, None when it is not."""
        d = None if self.in_battle() else self.hoenn_dex()
        return d if d and not self.screen_black() else None

    def frlg_dex_names(self):
        """FRLG: the texts of the Pokédex's contents page by id (0..8 the habitats, 9 the numerical list, 10 A to Z,
        11 type, 12 lightest, 13 smallest): its ROM list {text, id} found by its ids (headers -3, the last row -2)."""
        if not hasattr(self, "_frlg_dex_names"):
            ids = (-3, 9, -3, 0, 1, 2, 3, 4, 5, 6, 7, 8, -3, 10, 11, 12, 13, -3, -2)
            rom, self._frlg_dex_names = self.rom_bytes(), {}
            m = re.search(b"(?s)" + b"".join(b"...." + re.escape((i & 0xFFFFFFFF).to_bytes(4, "little")) for i in ids),
                          rom)
            for k, i in enumerate(ids) if m else ():
                if i >= 0:
                    p = int.from_bytes(rom[m.start() + 8 * k:m.start() + 8 * k + 4], "little")
                    self._frlg_dex_names[i] = self.rom_text(p) or "?"
        return self._frlg_dex_names

    def frlg_dex(self):
        """FRLG: the Pokédex on screen (its callback CB2_PokedexScreen), told by its tasks: Task_PokedexScreen the
        contents page, Task_DexScreen_NumericalOrder / _CharacteristicOrder a list, Task_DexScreen_CategorySubmenu a
        habitat's pages (and the page of a Pokémon opened there), Task_DexScreen_ShowMonPage a Pokémon's page. The
        lists are ListMenus (items {text, id} in the ROM for the contents page: ids 0..8 habitats, 9.. list modes, -3
        a header; in RAM for a list: id = species | seen << 16 | caught << 17). sPokedexScreenData: unlockedCategories
        u32 +8 (a habitat with nothing seen is greyed), pageSpecies[4] u16 +0x18, category +0x28, pageNum +0x2B,
        numMonsOnPage +0x2C, categoryCursorPosInPage +0x2D, dexOrderId +0x42, windowIds +0x4A (a Pokémon's page shown:
        [0] set; its area / size page: [4] set), dexSpecies u16 +0x5A, numSeenKanto / numOwnedKanto / numSeenNational
        / numOwnedNational u16 +0x66.. {"menu", "lines"}."""
        if self.funcs.get(self.callback2(), "") != "CB2_POKEDEXSCREEN":
            return None
        try:
            p, base, dummy = self.bus.u32(self.s("sPokedexScreenData")), self.s("gTasks"), self.s("ListMenuDummyTask") & ~1
        except KeyError:
            return None
        if not 0x02000000 <= p < 0x0203F000:
            return None
        tasks = set(self.active_tasks())
        rows, cur = [], 0
        for i in range(16):   # (the list on screen: the ROM's rows too, list_menus reads RAM lists only)
            t = base + 0x28 * i
            f = self.bus.u32(t) & ~1
            if self.bus.u8(t + 4) and (f == dummy or self.funcs.get(f, "") == "LISTMENUDUMMYTASK"):
                items, n = self.bus.u32(t + 8), self.bus.u16(t + 8 + 0xC)
                raw = self.mem(items, 8 * n) if 0 < n < 400 else b""
                rows = [(decode(self.mem(int.from_bytes(raw[8 * j:8 * j + 4], "little"), 40)).strip(),
                         int.from_bytes(raw[8 * j + 4:8 * j + 8], "little", signed=True)) for j in range(len(raw) // 8)]
                cur = self.bus.u16(t + 8 + 0x18) + self.bus.u16(t + 8 + 0x1A)
                break

        def mon(species, fl=None):
            e = self.species[species] if 0 < species < len(self.species) else {}
            nat = e.get("national_dex_number", 0)
            if fl is None:   # (seen: SaveBlock2's pokedex.seen +0x5C)
                seen = bool(nat and self.bus.u8(self.sb2() + 0x5C + (nat - 1) // 8) >> ((nat - 1) % 8) & 1)
                fl = (2 if nat and self.owned(nat) else 0) | (1 if seen else 0)
            return (f"N°{nat:03d} {self.local(e) if fl & 1 and e else '-----'}",
                    "capturé" if fl & 2 else "vu" if fl & 1 else "pas vu", nat, fl)
        wins, names = self.bus.bytes(p + 0x4A, 5), self.frlg_dex_names()
        if {"TASK_DEXSCREEN_SHOWMONPAGE", "TASK_DEXSCREEN_CATEGORYSUBMENU"} & tasks and (wins[0] != 0xFF or wins[4] != 0xFF):
            label, state, nat, fl = mon(self.bus.u16(p + 0x5A))
            e = self.dex_entry(nat, bool(fl & 2))
            if wins[4] != 0xFF:
                return {"menu": f"pokedex_area ({label}, ses zones sur la carte et sa taille ({e['height']}) à côté du "
                                f"dresseur ; \"a\" : fermer la fiche, \"b\" : retour à sa première page, \"start\" : son "
                                f"cri)", "lines": []}
            text = e["pages"][0] if e["pages"] else ""
            return {"menu": f"pokedex_entry ({label}, {state} ; {e['category']}, {e['height']}, {e['weight']} ; \"a\" : "
                            f"page suivante (zones et taille), \"b\" : retour, \"start\" : son cri)",
                    "lines": ["  " + ln.strip() for ln in text.split("\n") if ln.strip()]}
        if "TASK_DEXSCREEN_CATEGORYSUBMENU" in tasks:
            n, k, cat = self.bus.u8(p + 0x2C), self.bus.u8(p + 0x2D), self.bus.u8(p + 0x28)
            mons = [mon(self.bus.u16(p + 0x18 + 2 * j)) for j in range(min(n, 4))]
            if not mons or k >= len(mons):
                return None
            labels = [f"{m[0]} ({m[1]})" for m in mons]
            return {"menu": f"pokedex_category ({names.get(cat, 'habitat')} : cursor {k + 1}/{len(mons)} = {labels[k]} ; "
                            f"{' / '.join(labels)} ; left / right : Pokémon voisin, puis la page d'avant / d'après de cet "
                            f"habitat (au-delà de la première / dernière page : retour au sommaire) ; \"a\" : sa fiche, "
                            f"\"b\" : retour au sommaire)", "lines": []}
        if {"TASK_DEXSCREEN_NUMERICALORDER", "TASK_DEXSCREEN_CHARACTERISTICORDER"} & tasks and rows and cur < len(rows):
            lines = []
            for i in range(max(0, cur - 4), min(len(rows), cur + 5)):
                label, state, _, _ = mon(rows[i][1] & 0xFFFF, rows[i][1] >> 16 & 3)
                lines.append(("» " if i == cur else "  ") + f"{label} ({state})")
            label, state, _, _ = mon(rows[cur][1] & 0xFFFF, rows[cur][1] >> 16 & 3)
            order = names.get(9 + self.bus.u8(p + 0x42), "liste")
            return {"menu": f"pokedex_list ({order} : cursor {cur + 1}/{len(rows)} = {label}, {state} ; up / down : ±1, "
                            f"left / right : ±9 ; \"a\" : sa fiche (un Pokémon vu), \"b\" : retour au sommaire)",
                    "lines": lines}
        if "TASK_POKEDEXSCREEN" in tasks and rows and cur < len(rows) and rows[cur][1] != -3:
            unlocked = self.bus.u32(p + 8)

            def text(t, v):
                return t + (" (rien de vu : fermé)" if 0 <= v <= 8 and not unlocked >> v & 1 else "")
            pick = [(t, v) for t, v in rows if v != -3]
            groups = []
            for t, v in rows:
                if v == -3:
                    groups.append([t, []])
                elif groups:
                    groups[-1][1].append(text(t, v))
            body = " ; ".join(f"{h} : {' / '.join(g)}" for h, g in groups if g)
            national = self.bus.u8(self.sb2() + 0x1A) == 0xB9   # (pokedex.nationalMagic: the National Pokédex)
            totals = f"vus {self.bus.u16(p + 0x66)}, pris {self.bus.u16(p + 0x68)}" + (
                f" (Kanto) ; vus {self.bus.u16(p + 0x6A)}, pris {self.bus.u16(p + 0x6C)} (National)" if national else "")
            return {"menu": f"pokedex (sommaire : cursor {pick.index(rows[cur]) + 1}/{len(pick)} = "
                            f"{text(*rows[cur])} ; {totals} ; {body} ; up / down : choisir, \"a\" : ouvrir, \"b\" : fermer "
                            f"le Pokédex)", "lines": []}
        return None

    def frlg_dex_screen(self):
        """FRLG's Pokédex on screen: {"menu": the `menu:` line, "lines": the `screen:` lines}, None when it is not."""
        if self.lay.get("badge1") != 0x820 or self.in_battle():
            return None
        d = self.frlg_dex()
        return d if d and not self.screen_black() else None

    def menu(self):
        """Which input menu waits for the player, if any."""
        ctl = self.battle_controller() if self.in_battle() else ""
        if "INPUTCHOOSEACTION" in ctl:  # not HandleChooseActionAfterDma3: input not read yet
            return "battle_action"
        if "INPUTCHOOSEMOVE" in ctl or "SELECTORFORGETMOVE" in ctl:
            return "battle_move"
        if ctl and self.battle_yes_no():
            return self.battle_yes_no()
        # Wally's catch tutorial (R/S/E, BATTLE_TYPE_WALLY_TUTORIAL 0x200): the game plays it, its bag and USE box too
        if ctl and self.lay.get("badge1") != 0x820 and self.bus.u32(self.s("gBattleTypeFlags")) & 0x200:
            return ""
        if not ctl and (box := self.storage_screen()):   # (the PC's box screen: its mode, box, cursor, menus)
            return box
        if not ctl and self.map_screen():   # (a region map: the Fly map, the PokéNav's, a wall map, the Town Map)
            return self.map_screen()["menu"]
        if not ctl and self.dex_screen():   # (the Pokédex: its list, an entry's pages, the search screen)
            return self.dex_screen()["menu"]
        if not ctl and self.frlg_dex_screen():   # (FRLG's Pokédex: contents, lists, habitats, a Pokémon's page)
            return self.frlg_dex_screen()["menu"]
        if not ctl and self.pokenav_menu():   # (Emerald's PokéNav: its menus, the Match Call list)
            return self.pokenav_menu()
        if self.lay.get("static") and "SUB_809E260" in self.active_tasks() and self.rs_forget_move():
            return self.rs_forget_move()
        if self.lay.get("static"):   # (their own screens: the bag, the party, their popups and boxes)
            rs = self.rs_bag() or self.rs_party()
            if rs:
                return rs
        else:   # (Emerald / FRLG's own bag and party screens)
            ef = self.e_bag() or self.frlg_case() or self.e_party() or self.pyramid_bag()
            if ef:
                return ef
        # on the field a menu exists while its input task runs (sMenu keeps stale window ids around);
        # sMenu then gives the cursor. Other screens (clock...) have their own tasks: sMenu alone there.
        tasks = " ".join(self.active_tasks())
        if not tasks and self.mail_read():   # (a mail's read screen: no task runs there)
            return self.mail_read()
        if "STARTERCHOOSE" in tasks:
            # Emerald's bag of Poké Balls: task data[0] = ball under the hand (Treecko, Torchic, Mudkip)
            base = self.s("gTasks")
            for i in range(16):
                t = base + 0x28 * i
                # Ruby / Sapphire: Task_StarterChoose2 reads the input
                if self.bus.u8(t + 4) and self.funcs.get(self.bus.u32(t) & ~1, "") in (
                        "TASK_STARTERCHOOSEINPUT", "TASK_HANDLESTARTERCHOOSEINPUT", "TASK_STARTERCHOOSE2"):
                    pick = self.bus.u8(t + 8)
                    names = [self.local(self.species[s]) for s in (277, 280, 283)]
                    if pick < 3:
                        return f"starter (cursor {pick + 1}/3 = {names[pick]} ; ordre {', '.join(names)})"
            # the choice's confirmation ("Do you choose this POKéMON?"): a yes / no box over the bag
            mc = self.menu_cursor()
            if mc and mc[1] == 2 and self.yes_no_labels() and not self.screen_black():
                names = self.yes_no_labels()
                return f"yes_no (cursor {mc[0] + 1}/2 = {names[mc[0]]} ; {' / '.join(names)})"
            return "starter"
        mc = self.menu_cursor()
        cursor = f" (cursor {mc[0] + 1}/{mc[1]})" if mc else ""
        pc = None if self.in_battle() else self.player_pc_menu(mc)
        if pc:
            return pc
        shop = None if self.in_battle() else self.mart_menu(mc)
        if shop is not None:   # ("": a Mart's message, no menu)
            return shop
        # Ruby / Sapphire: a yes / no box outside the scripts (clock, save: the start menu's task still runs)
        if self.lay.get("static") and mc and mc[1] == 2 and self.rs_question():
            names = self.rs_yes_no()
            if names:
                return f"yes_no (cursor {mc[0] + 1}/2 = {names[mc[0]]} ; {' / '.join(names)})"
            return "yes_no" + cursor
        for key, label in (("YESNO", "yes_no"), ("MULTICHOICE", "multichoice"), ("STARTMENU", "start_menu"),
                           ("BAGMENU", "bag"), ("CHOOSEMON", "party"), ("NAMINGSCREEN", "naming"),
                           ("POKESTORAGE", "pc_box"), ("PCMAINMENU", "pc"), ("POKEMONSTORAGESYSTEM", "pc"),
                           ("ITEMPC", "pc_items")):
            if key in tasks:
                if label == "pc" and mc and self.storage_menu_labels(mc[1]):
                    names = self.storage_menu_labels(mc[1])
                    return f"pc (cursor {mc[0] + 1}/{mc[1]} = {names[mc[0]]} ; {' / '.join(names)})"
                # Ruby / Sapphire: the bag, party... screens have their own cursors (gMenu is the last small menu's)
                if self.lay.get("static") and label not in ("yes_no", "multichoice", "start_menu"):
                    return label
                if label == "yes_no" and mc and mc[1] == 2 and self.yes_no_labels():
                    names = self.yes_no_labels()
                    return f"yes_no (cursor {mc[0] + 1}/2 = {names[mc[0]]} ; {' / '.join(names)})"
                if label == "multichoice" and mc:
                    # (first: Ruby's multichoice task data[7] is no list number, it read a 3-entry list of towns)
                    family = "ruby" if self.lay.get("static") else "firered" if self.lay.get("badge1") == 0x820 else "emerald"
                    pc = self.script_special() == self.PC_SPECIAL[family]
                    names = self.pc_labels(mc[1]) if pc else self.multichoice_labels(mc[1])
                    if names:
                        return f"multichoice (cursor {mc[0] + 1}/{mc[1]} = {names[mc[0]]} ; {' / '.join(names)})"
                if label == "start_menu" and mc and mc[1] == 2 and self.yes_no_labels():
                    # the save question's yes / no runs in the start menu's task: sMenu is that box's
                    names = self.yes_no_labels()
                    return f"yes_no (cursor {mc[0] + 1}/2 = {names[mc[0]]} ; {' / '.join(names)})"
                if label == "start_menu":   # (its own cursor: sStartMenuCursorPos)
                    names = self.start_menu_labels()
                    try:
                        pos = self.bus.u8(self.s("sStartMenuCursorPos"))
                    except KeyError:
                        pos = 99
                    if names and pos < len(names):
                        return f"start_menu (cursor {pos + 1}/{len(names)} = {names[pos]} ; {' / '.join(names)})"
                return label + cursor
        battle_cbs = {self.s(n) & ~1 for n in ("BattleMainCB2", "CB2_INITBATTLE", "CB2_HANDLESTARTBATTLE")}
        # (a screen's own full-screen window under a stale sMenu, the trainer card's 28 x 18 window 1, is no menu box)
        big = bool(mc) and not self.lay.get("static") and self.bus.u8(
            self.s("gWindows") + 12 * self.bus.u8(self.s("sMenu") + 5) + 3) >= 28
        if (mc and not big and self.callback2() not in battle_cbs | {self.s("CB2_OVERWORLD") & ~1}
                and not self.screen_black()):
            names = (self.rs_labels(mc[1]) if self.lay.get("static")
                     else self.intro_labels(mc[1]) if self.lay.get("badge1") == 0x820 else [])
            if names:
                return f"choice (cursor {mc[0] + 1}/{mc[1]} = {names[mc[0]]} ; {' / '.join(names)})"
            return "choice" + cursor
        # the party screen without a task the menus know (Ruby / Sapphire: opened by an item from the bag)
        if self.funcs.get(self.callback2(), "") in ("CB2_PARTYMENUMAIN", "CB2_UPDATEPARTYMENU") and not self.screen_black():
            return "party"
        return ""

    # summary ---------------------------------------------------------------------------------
    def item_ids(self):
        """Item name (as the bag gives it) -> the game's item number (the bag's icons are told by number)."""
        if not hasattr(self, "_item_ids"):
            self._item_ids = {}
            for i, entry in enumerate(self.items):
                if i:
                    self._item_ids.setdefault(self.local(entry), i)
        return self._item_ids

    def pockets(self):
        """The bag by pocket (SaveBlock1 order): items, key items, balls, TMs/HMs, berries."""
        if not self.ready():
            return []
        sb1, lay = self.sb1(), self.lay
        key = self.bus.u32(self.sb2() + lay["key"]) if lay["key"] is not None else 0
        out = []
        for (off, slots), pocket in zip(lay["pockets"], ("items", "key", "balls", "tm", "berries")):
            raw = self.bus.bytes(sb1 + off, 4 * slots)
            items = []
            for i in range(slots):
                item = raw[4 * i] | raw[4 * i + 1] << 8
                qty = (raw[4 * i + 2] | raw[4 * i + 3] << 8) ^ (key & 0xFFFF)
                if item and item < len(self.items):
                    items.append((self.local(self.items[item]), qty))
            out.append((pocket, items))
        return out

    def owned(self, dex):
        """The Pokédex says this species (its national number) was caught (None: not known now)."""
        if not 0 < dex <= 386 or not self.ready():
            return None
        return bool(self.bus.u8(self.sb2() + 0x28 + (dex - 1) // 8) >> ((dex - 1) % 8) & 1)

    def pokedex(self):
        """The window's Pokédex tab: {"owned", "seen": the flags as bytes (bit (national number - 1)), "national": the
        game's Pokédex shows the national list}; None before a game is loaded. SaveBlock2's pokedex: owned +0x28,
        seen +0x5C (52 bytes each), nationalMagic +0x1A (0xDA R/S/E, 0xB9 FR/LG once the National Pokédex is
        given), mode +0x19 (R/S/E: the list it was last left on, 1 = national; FR/LG has no such choice)."""
        if not self.ready():
            return None
        sb2, frlg = self.sb2(), games.GAMES[self.name]["game3"] == "frlg"
        national = self.bus.u8(sb2 + 0x1A) == (0xB9 if frlg else 0xDA)
        return {"owned": bytes(self.bus.bytes(sb2 + 0x28, 52)), "seen": bytes(self.bus.bytes(sb2 + 0x5C, 52)),
                "national": national and (frlg or self.bus.u8(sb2 + 0x19) == 1)}

    # the PC's boxes ----------------------------------------------------------------------------
    BOXES, BOX_SLOTS = 14, 30

    def storage(self):
        """struct PokemonStorage's address (u8 currentBox, BoxPokemon boxes[14][30] at +4 (80 bytes each), u8
        boxNames[14][9] at +0x8344, wallpapers after): Ruby / Sapphire a static block, Emerald / FRLG behind
        gPokemonStoragePtr (it moves with the save blocks); None when not set."""
        p = self.s("gPokemonStorage") if self.lay.get("static") else self.bus.u32(self.s("gPokemonStoragePtr"))
        return p if 0x02000000 <= p < 0x02040000 - 0x83D0 else None

    def box_mon(self, raw, slot):
        """One BoxPokemon (80 bytes) for the boxes' schema; None when the slot is empty. The secure part is
        encrypted (personality ^ OT id) and its four substructures are ordered by personality % 24; the level is
        not stored in a box: it comes from the experience and the species' growth."""
        personality, ot = int.from_bytes(raw[0:4], "little"), int.from_bytes(raw[4:8], "little")
        if not raw[19] & 2:   # (flags: bit 1 hasSpecies; a released slot is zeroed)
            return None
        key = personality ^ ot
        sec = (np.frombuffer(raw[32:80], "<u4") ^ np.uint32(key)).tobytes()
        order = ORDERS[personality % 24]
        sub = {k: sec[12 * i:12 * i + 12] for i, k in enumerate(order)}
        g, m = sub["G"], sub["M"]
        species_id = int.from_bytes(g[0:2], "little")
        if not 0 < species_id < len(self.species):
            return None
        sp = self.species[species_id]
        egg = bool(int.from_bytes(m[4:8], "little") >> 30 & 1 or raw[19] & 4)
        exp, rate = int.from_bytes(g[4:8], "little"), sp.get("level_up_type", "Medium Fast")
        level = 1
        while level < 100 and exp >= exp_for(level + 1, rate):
            level += 1
        ratio = sp.get("gender_ratio", 255)
        gender = None if ratio == 255 else 1 if ratio == 254 else 0 if ratio == 0 else int((personality & 0xFF) < ratio)
        item = int.from_bytes(g[2:4], "little")
        out = {"slot": slot, "species": self.local(sp), "dex": sp.get("national_dex_number") or 0,
               "level": level, "nick": "" if egg else decode(raw[8:18]), "uid": f"{personality:08x}",
               "gender": None if egg else gender,
               "shiny": (ot >> 16 ^ ot & 0xFFFF ^ personality >> 16 ^ personality & 0xFFFF) < 8,
               "item": self.local(self.items[item]) if 0 < item < len(self.items) else "", "egg": egg}
        out.update(self.box_card(sp, sub, personality, level, exp, rate))
        return out

    def box_card(self, sp, sub, personality, level, exp, rate):
        """A BoxPokemon's team-card fields: types, moves with their PP, stats worked out (boxmon.stats3: base stats,
        IVs (misc +4), EVs (substructure E), nature), full HP, ability, nature, the experience bar's ends."""
        import boxmon
        g, a, e, m = sub["G"], sub["A"], sub["E"], sub["M"]
        moves = []
        for k in range(4):
            mid = int.from_bytes(a[2 * k:2 * k + 2], "little")
            if not mid or mid >= len(self.moves):
                continue
            mv = self.moves[mid]
            base = mv.get("pp", 0)
            moves.append({"name": self.local(mv), "type": (mv.get("type") or "?").upper(), "power": mv.get("base_power", 0),
                          "acc": round((mv.get("accuracy") or 0) * 100), "pp": a[8 + k],
                          "max_pp": base + ((g[8] >> (2 * k)) & 3) * (base // 5)})
        iv = int.from_bytes(m[4:8], "little")
        abilities = sp.get("abilities") or []
        ability = abilities[min(iv >> 31, len(abilities) - 1)] if abilities else ""
        out = {"types": [t.upper() for t in sp.get("types", [])], "moves": moves, "status": "",
               "exp": exp, "exp_level": exp_for(level, rate), "exp_next": exp_for(level + 1, rate) if level < 100 else 0,
               "ability": self.local(self.abilities.get(ability.lower(), {"name": ability})) if ability else "",
               "nature": self.local(self.natures[personality % 25]),
               "nature_effect": NATURE_EFFECT.get(personality % 25, "")}
        bs = sp.get("base_stats") or {}
        keys = ("hp", "attack", "defence", "speed", "special_attack", "special_defence")
        if all(k in bs for k in keys):
            hp, stats = boxmon.stats3([bs[k] for k in keys], [iv >> 5 * i & 31 for i in range(6)], list(e[0:6]), level,
                                      personality % 25, shedinja=sp.get("national_dex_number") == 292)
            out.update(hp=hp, max_hp=hp, stats=stats)
        return out

    def boxes(self):
        """The PC's boxes (the shared schema: current, capacity, boxes [{name, mons: 30 x (None | mon)}]); None
        when no game is loaded. Peek reads this several times a second: the 33 KB are read at once and a box is
        decoded again only when its own bytes changed (`_box_cache`)."""
        if not self.ready():
            return None
        at = self.storage()
        if at is None:
            return None
        n, size = self.BOXES * self.BOX_SLOTS, 80
        raw = bytes(self.bus.bytes(at, 4 + n * size + 9 * self.BOXES))
        cur = raw[0]
        if cur >= self.BOXES:
            return None
        cache = getattr(self, "_box_cache", None)
        if cache is None:
            cache = self._box_cache = {}
        out = []
        names = 4 + n * size
        for b in range(self.BOXES):
            chunk = raw[4 + b * 30 * size:4 + (b + 1) * 30 * size]
            old = cache.get(b)
            if not old or old[0] != chunk:
                old = cache[b] = (chunk, [self.box_mon(chunk[k * size:(k + 1) * size], k) for k in range(30)])
            out.append({"name": decode(raw[names + 9 * b:names + 9 * b + 9]), "mons": old[1]})
        return {"current": cur, "capacity": self.BOX_SLOTS, "boxes": out}

    # The Pokémon Storage System's box screen, for the agent without the picture. Which screen: Emerald / FRLG by the
    # task function running (pokemon_storage_system.c; the French ROMs' are not in the language patch: the same
    # distance from Task_PokeStorageMain as in English), Ruby / Sapphire by gPokemonStorageSystemPtr->callback (the
    # box screen is callback2 sub_8096B38; pokeruby's unnamed functions, told apart by watching them).
    PSS_STATES = {
        "TASK_POKESTORAGEMAIN": "main", "SUB_8096C84": "main",
        "TASK_ONSELECTEDMON": "mon_menu", "SUB_8097078": "mon_menu",
        "TASK_HANDLEBOXOPTIONS": "box_menu", "SUB_809789C": "box_menu", "TASK_HANDLEWALLPAPERS": "box_menu",
        "TASK_JUMPBOX": "jump", "SUB_8097A64": "jump",
        "TASK_DEPOSITMENU": "deposit", "SUB_809746C": "deposit",
        "TASK_ONBPRESSED": "question", "TASK_ONCLOSEBOXPRESSED": "question", "SUB_8097CC0": "question",
        "TASK_RELEASEMON": "question",
        "TASK_INITPOKESTORAGE": "busy", "TASK_SHOWPARTYPOKEMON": "busy", "TASK_HIDEPARTYPOKEMON": "busy",
        "TASK_MOVEMON": "busy", "TASK_PLACEMON": "busy", "TASK_SHIFTMON": "busy", "TASK_WITHDRAWMON": "busy",
        "TASK_CHANGESCREEN": "busy", "TASK_NAMEBOX": "busy", "TASK_SHOWMONSUMMARY": "busy",
    }
    # in the screen's data (Emerald sStorage, FRLG gStorage, R/S gPokemonStorageSystemPtr): its small menu ({text,
    # id} x 7, the count after them), its message buffer, the Pokémon carried (struct Pokemon; FRLG: the static
    # sMonBeingCarried), the box chooser's box (chooseBoxMenu.curBox). Found by searching the data for the menu's
    # labels, the message, the carried Pokémon's personality and the box shown by the chooser (French ROMs).
    PSS_LAYOUT = {"emerald": {"menu": 0xC74, "msg": 0x2190, "moving": 0x20A4, "choose": 0x20A0},
                  "frlg": {"menu": 0xC70, "msg": 0x2180, "moving": None, "choose": 0x209C},
                  "rs": {"menu": 0x1180, "msg": 0x2690, "moving": 0x25B4, "choose": 0x25AC}}
    PSS_MODES = ("retirer", "déposer", "déplacer", "déplacer les objets")

    def pss_funcs(self):
        """This ROM's address of each storage screen function -> its kind (PSS_STATES)."""
        if not hasattr(self, "_pss_funcs"):
            anchor = "SUB_8096B38" if self.lay.get("static") else "TASK_POKESTORAGEMAIN"
            eng, sizes = {}, {}
            for a, size, n in games.gba_sym_lines(self.name):
                if 0x08000000 <= a < 0x0A000000:
                    eng.setdefault(n, a & ~1)
                    sizes.setdefault(n, size)
            try:
                delta = (self.s(anchor) & ~1) - eng[anchor]
            except KeyError:
                delta = None
            known = {n: a for n, a in eng.items() if n in self.PSS_STATES}
            # (the screen's other tasks, between its first and its last one: a moment the screen is moving)
            lo, hi = min(known.values(), default=0), max((a + sizes[n] for n, a in known.items()), default=0)
            busy = {a: "busy" for n, a in eng.items() if lo <= a < hi and (n.startswith("TASK_") or self.lay.get("static"))}
            self._pss_funcs = {} if delta is None else {a + delta: k for a, k in {
                **busy, **{a: self.PSS_STATES[n] for n, a in known.items()}}.items()}
            self._pss_cb2 = (self.s(anchor) & ~1) if self.lay.get("static") and delta is not None else None
        return self._pss_funcs

    def pss(self):
        """(kind of the storage screen's state, its data's address), None when that screen is not up."""
        funcs = self.pss_funcs()
        if not funcs:
            return None
        if self.lay.get("static"):
            if self.callback2() != self._pss_cb2:
                return None
            p = self.bus.u32(self.s("gPokemonStorageSystemPtr"))
            return (funcs.get(self.bus.u32(p) & ~1, "busy"), p) if 0x02000000 <= p < 0x02040000 else None
        base = self.s("gTasks")
        for i in range(16):
            t = base + 0x28 * i
            if self.bus.u8(t + 4) and (self.bus.u32(t) & ~1) in funcs:
                p = self.bus.u32(self.s("gStorage" if self.lay.get("badge1") == 0x820 else "sStorage"))
                return (funcs[self.bus.u32(t) & ~1], p) if 0x02000000 <= p < 0x02040000 else None
        return None

    def storage_cursor(self):
        """The box screen's cursor: {"state", "mode" (0 withdraw, 1 deposit, 2 move, 3 items), "area" ("box",
        "party", "title", "buttons"), "pos", "box" (shown), "held" (a Pokémon carried), "from" ((box, place) it
        was taken from)}; None when the box screen is not up. Ruby / Sapphire's cursor bytes follow each other
        (sBoxCursorArea, position, a Pokémon moved, its box, its place); Emerald / FRLG name each."""
        got = self.pss()
        if not got:
            return None
        state, p = got
        if self.lay.get("static"):
            area, pos, held, box, place = self.bus.bytes(self.s("sBoxCursorArea"), 5)
            mode = self.bus.u8(p + 5)
        else:
            area, pos, held, box, place = (self.bus.u8(self.s(n)) for n in (
                "sCursorArea", "sCursorPosition", "sIsMonBeingMoved", "sMovingMonOrigBoxId", "sMovingMonOrigBoxPos"))
            mode = self.bus.u8(self.s("sCurrentBoxOption"))
        at = self.storage()
        return {"state": state, "data": p, "mode": mode, "area": ("box", "party", "title", "buttons", "?")[min(area, 4)],
                "pos": pos, "box": self.bus.u8(at) if at else 0, "held": bool(held), "from": (box, place)}

    def storage_screen(self):
        """The `menu:` line of the box screen: `pc_box (...)` (the mode, the box shown, the cursor's place and the
        Pokémon under it, a Pokémon carried), `pc_box_menu (cursor k/n = ...)` (a Pokémon's or the box's small
        menu), `pc_box_choose (...)` (a box to pick: deposit, jump), `yes_no (...)`; "" when that screen is not up."""
        import boxes as boxtext
        c = self.storage_cursor()
        if not c:
            return ""
        fam = "rs" if self.lay.get("static") else "frlg" if self.lay.get("badge1") == 0x820 else "emerald"
        lay, p, state = self.PSS_LAYOUT[fam], c["data"], c["state"]
        bx = self.boxes()
        if not bx:
            return ""
        shown = bx["boxes"][c["box"] % self.BOXES]
        n_in = sum(1 for m in shown["mons"] if m)
        where = f"{shown['name']} ({c['box'] + 1}/{self.BOXES}), {n_in}/{self.BOX_SLOTS}"
        party = self.party()

        def under():
            """The cursor's place and what is there."""
            pos = c["pos"]
            if c["area"] == "box" and pos < self.BOX_SLOTS:
                m = shown["mons"][pos]
                return f"place {pos + 1} (rangée {pos // 6 + 1}, colonne {pos % 6 + 1}) = " + (
                    boxtext.mon_text(m) if m else "vide")
            if c["area"] == "party":
                if pos >= 6:
                    return "bouton RETOUR (sous l'équipe : ferme l'équipe)"
                return f"équipe {pos + 1} = " + (boxtext.mon_text(party[pos]) if pos < len(party) else "vide")
            if c["area"] == "title":
                return "titre de la boîte (gauche / droite : boîte précédente / suivante, \"a\" : son menu)"
            if c["area"] == "buttons":
                return ("bouton ÉQUIPE (montre l'équipe)" if pos == 0 else "bouton FERMER BOÎTE (quitte)")
            return "?"

        def message():
            if fam != "rs" and not self.window_visible(1):
                return ""
            text = decode(self.bus.bytes(p + lay["msg"], 48)).replace("\n", " ").strip()
            return f" ; message : {text}" if text and state not in ("main", "busy") else ""

        def carried():
            if c["mode"] == 3:
                try:
                    item = self.bus.u16(self.s("sMovingItemId"))
                except KeyError:
                    item = 0
                return f" ; objet tenu : {self.local(self.items[item])}" if 0 < item < len(self.items) else ""
            if not c["held"]:
                return ""
            at = self.s("sMonBeingCarried") if lay["moving"] is None else p + lay["moving"]
            m = self.pokemon(at)
            box, place = c["from"]
            origin = (f" (pris en place {place + 1} de {bx['boxes'][box]['name']})" if box < self.BOXES and place < 30
                      else f" (pris dans l'équipe, place {place + 1})" if box == self.BOXES and place < 6 else "")
            return f" ; tient : {boxtext.mon_text(m)}{origin} : \"a\" sur une place le pose (ou l'échange)" if m else ""

        mode = self.PSS_MODES[c["mode"]] if c["mode"] < 4 else "?"
        if state in ("mon_menu", "box_menu"):
            count = self.bus.u8(p + lay["menu"] + 56)
            labels = [self.rom_text(self.bus.u32(p + lay["menu"] + 8 * k)) or "?" for k in range(min(count, 7))]
            mc = self.menu_cursor()
            if labels and mc and mc[0] < len(labels):
                what = f"pour {under()}" if state == "mon_menu" else f"menu de la boîte {where}"
                return (f"pc_box_menu (cursor {mc[0] + 1}/{len(labels)} = {labels[mc[0]]} ; {' / '.join(labels)} ; "
                        f"{what}{message()} ; up / down : choisir, \"a\" : valider, \"b\" : fermer ce menu)")
        if state in ("jump", "deposit"):
            k = self.bus.u8(p + lay["choose"])
            if k < self.BOXES:
                b = bx["boxes"][k]
                free = self.BOX_SLOTS - sum(1 for m in b["mons"] if m)
                verb = "déposer dans" if state == "deposit" else "aller à"
                return (f"pc_box_choose ({verb} : {b['name']} ({k + 1}/{self.BOXES}), {free} place(s) libre(s) ; "
                        f"left / right : boîte précédente / suivante, \"a\" : choisir, \"b\" : annuler)")
        if state == "question":
            mc = self.menu_cursor()
            names = self.rs_yes_no() if self.lay.get("static") else self.yes_no_labels()
            if mc and mc[1] == 2 and len(names) == 2:
                return f"yes_no (cursor {mc[0] + 1}/2 = {names[mc[0]]} ; {' / '.join(names)}{message()})"
        busy = " ; écran en mouvement : attends (press \"wait30\")" if state == "busy" else ""
        return (f"pc_box (mode {mode} ; boîte affichée : {where} ; curseur : {under()}{carried()}{message()}{busy} ; "
                f"flèches : bouger, \"a\" : menu de la place, \"b\" : quitter ; ./g box : la boîte en texte, "
                f"./g box goto <place> : y aller)")

    def read_state(self):
        if not self.ready():
            return {"game": self.name, "gen": 3, "map": "(écran titre / intro)", "map_id": "-", "x": 0, "y": 0,
                    "facing": "?", "player": "", "rival": "", "money": 0, "badges": [], "dex_owned": 0,
                    "party": [], "bag": [], "battle": 0, "screen": self.screen_lines(), "grid": None,
                    "menu": self.menu()}
        sb1, sb2 = self.sb1(), self.sb2()
        lay = self.lay
        key = self.bus.u32(sb2 + lay["key"]) if lay["key"] is not None else 0
        flags = self.bus.bytes(sb1 + lay["flags"], 0x12C)
        badges = []
        for i, n in enumerate(lay["badges"]):
            f = lay["badge1"] + i
            if flags[f >> 3] >> (f & 7) & 1:
                badges.append(n)
        bag = [it for _, items in self.pockets() for it in items]
        # FLAG_SYS_GAME_CLEAR (Hall of Fame entered): Emerald 0x864, Ruby/Sapphire 0x804 (3 before the first badge),
        # FireRed/LeafGreen 0x82C (12 after it)
        clear = lay["badge1"] + (0xC if lay["badge1"] == 0x820 else -3)
        (group, num), x, y = self.position()
        facing = FACING.get(self.bus.u8(self.player_object() + 0x18) & 0xF, "?")
        battle = self.in_battle()
        st = {
            "game": self.name, "gen": 3, "map": self.map_name(), "map_id": f"{group}:{num}", "x": x, "y": y,
            "facing": facing, "player": decode(self.bus.bytes(sb2, 8)), "rival": "",
            "money": self.bus.u32(sb1 + lay["money"]) ^ key, "badges": badges,
            # SaveBlock2: playTimeHours u16 +0x0E, minutes +0x10, seconds +0x11
            "playtime": [self.bus.u16(sb2 + 0x0E), self.bus.u8(sb2 + 0x10), self.bus.u8(sb2 + 0x11)],
            "dex_owned": sum(bin(b).count("1") for b in self.bus.bytes(sb2 + 0x28, 52)),
            "party": self.party(), "bag": bag, "battle": battle, "menu": self.menu(),
            "league": flags[clear >> 3] >> (clear & 7) & 1,
        }
        if battle:
            foes = self.enemies()
            if foes:
                st["enemy"], st["enemies"] = foes[0], foes
            mark_active(st["party"], self.active_slots())
            if battle == 2:   # (a trainer's whole party, one ball each: two trainers' in a multi battle)
                st["foe_party"] = self.foe_party()
        if not battle:
            flags, yes = self.avatar_flags(), self.yes_label()
            if flags & 0x10:
                # (B on a tile the game lets one surface from asks; A does nothing there)
                st["map"] += f" (sous l'eau, Plongée ; pour remonter : press \"b\", puis {yes})"
            elif flags & 8:
                st["map"] += " (sur l'eau, Surf)"
                # deep water (Emerald, Ruby / Sapphire: 0x11 interior, 0x12, 0x14 Sootopolis): A asks to dive
                if self.lay["badge1"] != 0x820 and self.behaviour_at(x, y) in (0x11, 0x12, 0x14):
                    st["map"] = st["map"][:-1] + f" ; eau profonde : press \"a\" pour Plongée, puis {yes})"
                # a waterfall just north (the game asks only facing north; Hoenn: 8th badge, Kanto: 7th). Facing
                # north already, "up" pushes into the current and turns the player south: no "up" then
                elif self.behaviour_at(x, y - 1) == 0x13 and self.behaviour_at(x, y) != 0x13:
                    turn = "" if facing == "up" else "tourne-toi vers le haut (press \"up\"), "
                    st["map"] = st["map"][:-1] + f" ; cascade au nord : {turn}press \"a\" pour Cascade, puis {yes})"
            elif flags & 6:
                st["map"] += " (à vélo" + (", Vélo Cross" if flags & 4 else "") + ")"
            if not flags & 0x18 and (note := self.surf_note(x, y, facing)):
                st["map"] += f" ({note})"
        st["screen"] = self.screen_lines()
        st["grid"] = None if battle else self.walk_grid()
        return st

    def screen_lines(self):
        own = None if self.in_battle() else self.map_screen()
        if own:   # (a region map: the places one can fly to; the field's windows are stale there)
            return own["lines"] or None
        own = None if self.in_battle() else self.dex_screen()
        if own:   # (the Pokédex: the rows around the cursor, an entry's text; the field's windows are stale there)
            return own["lines"] or None
        own = None if self.in_battle() else self.frlg_dex_screen()
        if own:   # (FRLG's Pokédex: a list's rows around the cursor, a Pokémon's text)
            return own["lines"] or None
        mail = self.mail_screen()
        if mail is not None:   # (the mail read screen: its words and its writer; the field's windows are stale there)
            return ["  " + (self.mail_message(mail) or "(vide)"), "  " + (decode(self.bus.bytes(mail + 0x12, 8)) or "?")]
        lines = []
        for window, active, text in self.texts():
            for ln in text.split("\n"):
                if ln.strip():
                    lines.append(("» " if active else "  ") + ln.strip())
        return lines or None


# the Pokédex's pages (the window's bubble) ----------------------------------------------------------------------------
# FireRed / LeafGreen's DexScreen_PrintMonCategory copies the category up to a byte (ldrb r0, [r5]; cmp r0, #<byte>;
# beq): 0x00, the space, in English FireRed 1.0 ("POISON PIN" shows "POISON POKéMON"), 0xFF in the French builds
# and in Ultra Violet (patched). Found by its code, the two compared bytes captured.
_FRLG_CATEGORY_LOOP = re.compile(re.escape(bytes.fromhex("0006002814d02878")) + b"(.)" +
                                 re.escape(bytes.fromhex("281bd0694609190831281900780870601c0006040e28190078")) +
                                 b"(.)" + re.escape(bytes.fromhex("280ed0")), re.S)


def _dex_table(rom):
    """(file offset, entry size) of gPokedexEntries in a GBA ROM, by content (the language builds move it): entries
    1, 2, 25 have the heights / weights 7 / 69, 10 / 130, 4 / 60 (+0xC, the same in every language) and a text
    pointer in the ROM (+0x10); 0x20 bytes an entry in Emerald, 0x24 in R/S and FR/LG. None when not found."""
    at = rom.find(b"\x07\x00\x45\x00")
    while at >= 0:
        for size in (0x20, 0x24):
            base = at - 0xC - size
            if base >= 0 and all(rom[base + size * n + 0xC:base + size * n + 0x10] == bytes([h, 0, w & 255, w >> 8])
                                 for n, h, w in ((2, 10, 130), (25, 4, 60))):
                p = int.from_bytes(rom[base + size + 0x10:base + size + 0x14], "little") - 0x08000000
                if 0 < p < len(rom) and base + 387 * size <= len(rom):
                    return base, size
        at = rom.find(b"\x07\x00\x45\x00", at + 1)
    return None


def _dex_types(rom):
    """Internal species number -> its types (TYPES names) from the ROM's base stats (gSpeciesInfo: 28 bytes a
    species, types +6 / +7), found by Bulbasaur's and Ivysaur's stats; {} when not found."""
    at = rom.find(bytes([45, 49, 49, 45, 65, 65, 12, 3]))
    while at >= 28 and rom[at + 28:at + 36] != bytes([60, 62, 63, 60, 80, 80, 12, 3]):
        at = rom.find(bytes([45, 49, 49, 45, 65, 65, 12, 3]), at + 1)
    if at < 28:
        return {}
    base = at - 28
    out = {}
    for sp in range(1, 412):
        t1, t2 = rom[base + 28 * sp + 6], rom[base + 28 * sp + 7]
        if t1 < len(TYPES) and t2 < len(TYPES):
            out[sp] = [TYPES[t1]] if t1 == t2 else [TYPES[t1], TYPES[t2]]
    return out


@lru_cache(None)
def dex_entries(name):
    """The game's own Pokédex pages for the window's bubble (pokedex.py), from the ROM file alone: {"lang", "show":
    {"seen": [], "caught": [...]}, "entries": {national number: {"category", "height" (dm), "weight" (hg),
    "imperial" (English: [inches, pounds x 10] as the game converts and rounds them), "types" (FR/LG), "text"}}}.
    What the game shows (pret's PrintMonInfo / DexScreen_DrawMonDexPage, checked on screenshots): a species only seen
    has "?????", "???" height and weight and no text; a caught one everything. FR/LG's list also writes a caught
    species' types (none for one only seen); R/S/E show no types. R/S have two text pages (joined here), Emerald and
    FR/LG one. None when the ROM is not read."""
    import lang   # (lang imports games only; imported here to keep this module's imports as they were)
    try:
        g = games.GAMES[name]
        if g.get("gen") != 3 or g.get("game3") not in ("rs", "emerald", "frlg"):
            return None
        rom = games.rom_path(name).read_bytes()
        found = _dex_table(rom)
        if not found:
            return None
        base, size = found
        frlg, english = g["game3"] == "frlg", g["lang"] == "E"
        loop = _FRLG_CATEGORY_LOOP.search(rom) if frlg else None
        cut_at_space = bool(loop and loop.group(1) == b"\x00")
        if frlg:
            types = _dex_types(rom)
            internal = {}
            for i, e in enumerate(data_table("species")):
                if 0 < (e.get("national_dex_number") or 0) <= 386:
                    internal.setdefault(e["national_dex_number"], i)
        entries = {}
        for n in range(1, 387):
            o = base + size * n
            cat = rom[o:o + 12].split(b"\xff")[0]
            if cut_at_space:
                cat = cat.split(b"\x00")[0]
            pages = []
            for k in range(2 if g["game3"] == "rs" else 1):
                p = int.from_bytes(rom[o + 0x10 + 4 * k:o + 0x14 + 4 * k], "little") - 0x08000000
                if 0 < p < len(rom):
                    pages.append(decode(rom[p:p + 600]))
            text = "\n".join(pages)
            if english:   # (an English line ending in a hyphen ends a compound's first word: "well-" "developed";
                # "fine--but durable--" "thread": a dash)
                text = re.sub(r"(?<=\w)(--?)\n(?=\w)", r"\1", text)
            height, weight = rom[o + 0xC] | rom[o + 0xD] << 8, rom[o + 0xE] | rom[o + 0xF] << 8
            e = {"category": decode(cat).strip(), "height": height, "weight": weight, "text": lang.tidy(text)}
            if english:   # (pret PrintMonHeight / PrintMonWeight: tenths of an inch, hundredths of a pound, rounded)
                inches = height * 10000 // 254
                inches += 10 if inches % 10 >= 5 else 0
                lbs = weight * 100000 // 4536
                lbs += 10 if lbs % 10 >= 5 else 0
                e["imperial"] = [inches // 120 * 12 + inches % 120 // 10, lbs // 10]
            if frlg and types.get(internal.get(n)):
                e["types"] = types[internal[n]]
            entries[n] = e
        caught = ["category", "height", "weight"] + (["types"] if frlg and types else []) + ["text"]
        return {"lang": g["lang"], "show": {"seen": [], "caught": caught}, "entries": entries}
    except Exception:  # noqa: BLE001  (a ROM not understood: no entries)
        return None

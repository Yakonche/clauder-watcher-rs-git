"""Mystery Dungeon (ram_pmd): the constants shared by the readers and the commands, and the names read from the
ROMs (str_names: Explorers of Sky, rom_names: Red Rescue Team)."""
import json
import re
import struct

import games
import rom4
from pmd_layouts import ENTITY_TABLE_HDR, SKY_DUNGEON

# (Sky) the word that points to the dungeon (pmdsky-debug's struct dungeon) while one is explored; its fields and its
# entity table's (struct entity_table_hdr: the active monsters, the items, the traps), as offsets
DUNGEON_PTR = 0x02354138
D_ID, D_FLOOR, D_TILES, D_TABLE = (SKY_DUNGEON.offset(f) for f in ("id", "floor", "tile_ptrs", "entity_table"))
T_MONSTERS, T_ITEMS, T_TRAPS = (ENTITY_TABLE_HDR.offset(f) for f in ("active_monster_ptrs", "item_ptrs", "trap_ptrs"))
W, H = 56, 32
STEP = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
# a diagonal step: both buttons at once; a wall's corner cannot be cut (water's and lava's can)
DIAGONAL = {"up+left": (-1, -1), "up+right": (1, -1), "down+left": (-1, 1), "down+right": (1, 1)}
WAYS = {**STEP, **DIAGONAL}
TEXTS = ("MESSAGE/text_f.str", "MESSAGE/text_e.str")


def str_lang_lists(data):
    """str_names's lists of one language's string table `data` (an array of offsets, then the strings):
    {"species", "items", "moves"}, each found by known neighbours; a list is empty when not found."""
    n = struct.unpack_from("<I", data, 0)[0] // 4 if len(data) > 4 else 0
    offs = struct.unpack_from(f"<{n}I", data, 0) if n else ()
    strs = [data[a:data.index(b"\0", a)].decode("cp1252", "replace").replace("\u00bd", "\u2642").replace("\u00be", "\u2640")
            for a in offs if a < len(data)]   # (the font's ♂ / ♀: 0xBD / 0xBE, "Nidoran½")
    low = [s.lower() for s in strs]
    got = {"species": [], "items": [], "moves": []}
    for i in range(len(low) - 600):
        if low[i] in ("bulbizarre", "bulbasaur") and low[i + 1] in ("herbizarre", "ivysaur") and not got["species"]:
            got["species"] = strs[i - 1:i + 599]          # species 0 is the nameless one
        if low[i] in ("baie oran", "oran berry") and low[i + 39] in ("pomme", "apple") and not got["items"]:
            got["items"] = strs[i - 70:i + 1400 - 70]
        if low[i] in ("queue de fer", "iron tail") and low[i + 2] in ("bâillement", "yawn") and not got["moves"]:
            got["moves"] = strs[i - 1:i + 559]             # move 0 is "none"
    return got


def str_names(rom_path, code):
    """{"species": [...], "items": [...], "moves": [...]} from the game's string table (an array of offsets, then
    the strings), the French one, and under "langs" the same for each language read ("fr", "en": the European
    ROM has both); kept in runtime/textes-<code>.json. A list is empty when its place in the table was not
    recognised."""
    cache = games.RUNTIME / f"textes-{code}.json"
    try:
        got = json.loads(cache.read_text(encoding="utf-8"))
        if got.get("v") == 4:
            return got
    except (OSError, ValueError):
        pass
    out = {"v": 4, "species": [], "items": [], "moves": [], "langs": {}}
    try:
        rom = rom4.Rom(rom_path)
        for lang_code, path in zip(("fr", "en"), TEXTS):
            got = str_lang_lists(rom.file(path) or b"")
            if got["species"]:
                out["langs"][lang_code] = got
        first = out["langs"].get("fr") or out["langs"].get("en") or {}
        out.update({k: first.get(k, []) for k in ("species", "items", "moves")})
    except (OSError, ValueError, struct.error, IndexError):
        pass
    if out["species"]:
        games.RUNTIME.mkdir(exist_ok=True)
        cache.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


def rom_names(rom_path, code):
    """Red Rescue Team: {"species": [...], "items": [...], "moves": [...]} from the ROM's tables of name pointers,
    the French one when the ROM has it, else the English one, and under "langs" the same for each of the two
    ("fr", "en") the ROM has; kept in runtime/textes-<code>.json."""
    cache = games.RUNTIME / f"textes-{code}.json"
    try:
        got = json.loads(cache.read_text(encoding="utf-8"))
        if got.get("v") == 6:
            return got
    except (OSError, ValueError):
        pass
    out = {"v": 6, "species": [], "items": [], "moves": [], "langs": {}}
    try:
        with open(rom_path, "rb") as f:
            rom = f.read()

        def text(at):
            v = struct.unpack_from("<I", rom, at)[0] - 0x08000000
            if not 0 <= v < len(rom):
                return ""
            s = rom[v:rom.index(b"\0", v)].replace(b"\x83\xbf\x83\xc4", "Poké".encode("cp1252")).decode("cp1252", "replace")
            s = re.sub(r"~([0-9A-Fa-f]{2})", lambda m: chr(int(m.group(1), 16)), s)   # ~27 = an apostrophe
            s = s.replace("\u00bd", "\u2642").replace("\u00be", "\u2640")            # the font's ♂ / ♀ (0xBD / 0xBE)
            return re.sub(r"^(#[A-Za-z]|\{[^}]*\})+", "", s)                             # a picture before the name

        def table(known, index, count):
            for word in known:
                at = rom.find(word + b"\0")
                while at >= 0:   # (the same words may end a longer text first: that one has no pointer)
                    p = rom.find(struct.pack("<I", 0x08000000 + at))
                    while p >= 0 and p % 4:
                        p = rom.find(struct.pack("<I", 0x08000000 + at), p + 1)
                    if p >= 4 * index:
                        return [text(p + 4 * (k - index)) for k in range(count)]
                    at = rom.find(word + b"\0", at + 1)
            return []

        for code, (species, item, move) in (("fr", (b"Bulbizarre", b"Baie Oran", b"Queue de Fer")),
                                            ("en", (b"Bulbasaur", b"Oran Berry", b"Iron Tail"))):
            got = {"species": table((species,), 1, 424), "items": table((item,), 55, 240), "moves": table((move,), 1, 413)}
            if got["species"]:
                out["langs"][code] = got
        first = out["langs"].get("fr") or out["langs"].get("en") or {}
        out.update({k: first.get(k, []) for k in ("species", "items", "moves")})
    except (OSError, ValueError, struct.error):
        pass
    if out["species"]:
        games.RUNTIME.mkdir(exist_ok=True)
        cache.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out

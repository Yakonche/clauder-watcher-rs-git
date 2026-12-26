"""What a Gen 4 DS ROM says in its own language: the names of species, moves, items and places, read from its text
archive (so a French ROM gives French names, with nothing to keep in tables here).

A DS ROM is a small file system: the header points to a table of names (FNT) and a table of positions (FAT).
The game's texts are one archive (NARC) of numbered files; each file is a list of strings, every one encrypted
with a key made from its number. `names(rom)` finds the four lists by their first entries and keeps them in
runtime/textes-<game code>.json (a ROM is read once).
"""
import json
import struct
from pathlib import Path

import numpy as np

import games

ARCHIVES = ("msgdata/pl_msg.narc", "msgdata/msg.narc", "a/0/2/7")  # Platinum, Diamond / Pearl, HeartGold / SoulSilver
# the first entries that tell a list from the others (French, English)
SIGNS = {"species": (1, ("bulbizarre", "bulbasaur")), "moves": (5, ("ultimapoing", "mega punch")),
         "items": (1, ("master ball",)), "places": (1, ("bonaugure", "twinleaf town", "bourg geon", "new bark town")),
         "abilities": (1, ("puanteur", "stench"))}

# the characters of Western Gen 4 text that are not letters or figures (0x1AB..)
MARKS = "!?,.…·/‘’“”„«»()♂♀+-*#=&~:;♠♣♥♦★◎○□△◇@♪%☀☁☂☃"
INSERT = "◊"  # where a text not yet filled in takes a name (the trainer's, a Pokémon's, a number)


def char(c):
    if 0x121 <= c <= 0x12A:
        return chr(ord("0") + c - 0x121)
    if 0x12B <= c <= 0x144:
        return chr(ord("A") + c - 0x12B)
    if 0x145 <= c <= 0x15E:
        return chr(ord("a") + c - 0x145)
    if 0x15F <= c <= 0x19E:
        return chr(0xC0 + c - 0x15F)
    if 0x1AB <= c < 0x1AB + len(MARKS):
        return MARKS[c - 0x1AB]
    if c == 0x1DE:
        return " "
    if c == 0x1DF:   # (a raised "e", French ordinals: "5e")
        return "e"
    if c == 0xE000:
        return "\n"
    if c in (0x25BC, 0x25BD):  # the text box scrolls / is cleared
        return "\n"
    if c == 0x1A8:   # (the Pokédollar: "1000 ₽")
        return "₽"
    if 0x1A0 <= c <= 0x1A8:
        # (French texts: 0x1A4 the "o" of "N°", 0x1A5 a raised "er": "1er")
        return ("Œ", "œ", "Ş", "ş", "º", "er")[c - 0x1A0] if c - 0x1A0 < 6 else ""
    return ""


def text(words):
    """Game text (u16 codes) as a string; 0xFFFF ends it, 0xFFFE opens a command (a name to insert, a colour)."""
    out, i, n = [], 0, len(words)
    if n and words[0] == 0xF100:  # packed: 9 bits per character
        words = unpack9(words)
        n = len(words)
    while i < n:
        c = int(words[i])
        if c == 0xFFFF:
            break
        if c == 0xFFFE:  # command, number of arguments, arguments
            if i + 2 >= n:
                break
            args, cmd = int(words[i + 2]), int(words[i + 1])
            # (a name the game inserts; 0x0203: the pen moves to a column, x in pixels: "EAU FRAICHE 200 ₽")
            out.append(INSERT if cmd >> 8 == 1 else " " if cmd == 0x0203 and out and out[-1] != " " else "")
            i += 3 + args
            continue
        out.append(char(c))
        i += 1
    return "".join(out)


def unpack9(words):
    """`text`'s packed form (words[0] 0xF100): the 9-bit characters of the 15 low bits of each word, up to the
    character 0x1FF or the word with bit 15 set."""
    bits, have, unpacked = 0, 0, []
    for w in words[1:]:
        bits |= (int(w) & 0x7FFF) << have
        have += 15
        while have >= 9:
            c = bits & 0x1FF
            bits >>= 9
            have -= 9
            if c == 0x1FF:
                have = -1
                break
            unpacked.append(c)
        if have < 0 or int(w) & 0x8000:
            break
    return unpacked


class Rom:
    def __init__(self, path):
        self.f = open(path, "rb")
        self.f.seek(0x40)
        self.fnt, _, self.fat, _ = struct.unpack("<4I", self.f.read(16))

    def read(self, at, n):
        self.f.seek(at)
        return self.f.read(n)

    def file(self, path):
        """The bytes of a file by its path, None when it is not there."""
        fid = self.find(path.split("/"))
        if fid is None:
            return None
        start, end = struct.unpack("<II", self.read(self.fat + 8 * fid, 8))
        return self.read(start, end - start)

    def part(self, path, n):
        """File n of the NARC archive at `path`, read alone (the maps' terrain: 60 MB of them); b"" when there is none."""
        fid = self.find(path.split("/"))
        if fid is None or n < 0:
            return b""
        start, _ = struct.unpack("<II", self.read(self.fat + 8 * fid, 8))
        head = self.read(start, 16)
        if head[:4] != b"NARC":
            return b""
        at = start + struct.unpack_from("<H", head, 12)[0]
        size, count = struct.unpack("<II", self.read(at + 4, 8))
        if n >= count:
            return b""
        a, b = struct.unpack("<II", self.read(at + 12 + 8 * n, 8))
        at += size                                                    # past BTAF
        at += struct.unpack("<I", self.read(at + 4, 4))[0] + 8        # past BTNF, and GMIF's own header
        return self.read(at + a, b - a)

    def find(self, parts, folder=0xF000):
        sub, first, _ = struct.unpack("<IHH", self.read(self.fnt + 8 * (folder & 0xFFF), 8))
        at, fid = self.fnt + sub, first
        while True:
            head = self.read(at, 1)[0]
            if not head:
                return None
            n, is_dir = head & 0x7F, head >> 7
            name = self.read(at + 1, n).decode("latin-1")
            at += 1 + n
            if is_dir:
                child = struct.unpack("<H", self.read(at, 2))[0]
                at += 2
                if name == parts[0] and len(parts) > 1:
                    return self.find(parts[1:], child)
            else:
                if name == parts[0] and len(parts) == 1:
                    return fid
                fid += 1


def narc(data):
    """The files of a NARC archive (bytes each)."""
    if data[:4] != b"NARC":
        return []
    at = struct.unpack_from("<H", data, 12)[0]
    count = struct.unpack_from("<I", data, at + 8)[0]
    table = np.frombuffer(data, "<u4", count * 2, at + 12).reshape(-1, 2)
    at += struct.unpack_from("<I", data, at + 4)[0]          # past BTAF
    at += struct.unpack_from("<I", data, at + 4)[0] + 8      # past BTNF, and GMIF's own header
    return [data[at + int(a):at + int(b)] for a, b in table]


def strings(blob, only=None):
    """The strings of one text file (`only`: that entry alone)."""
    if len(blob) < 4:
        return []
    count, seed = struct.unpack_from("<HH", blob, 0)
    if 4 + 8 * count > len(blob):
        return []
    out = []
    for i in ([only] if only is not None else range(count)):
        if i >= count:
            return []
        k = (seed * 0x2FD * (i + 1)) & 0xFFFF
        k |= k << 16
        off, size = (v ^ k for v in struct.unpack_from("<II", blob, 4 + 8 * i))
        if off + 2 * size > len(blob) or size > 4096:
            return []
        raw = np.frombuffer(blob, "<u2", size, off).astype(np.uint32)
        key = ((0x91BD3 * (i + 1)) + 0x493D * np.arange(size, dtype=np.uint64)) & 0xFFFF
        out.append(text((raw ^ key.astype(np.uint32)).tolist()))
    return out


ITEM_DATA = ("itemtool/itemdata/pl_item_data.narc", "itemtool/itemdata/item_data.narc", "a/0/1/7")  # Pt, D/P, HG/SS


def prices(rom_path):
    """The items' prices from the ROM's item data (one 34-byte file per item, its price the first u16), in file
    order: no file for the unused items (see `item_prices`), [] when not found."""
    try:
        rom = Rom(rom_path)
        data = next((d for d in (rom.file(p) for p in ITEM_DATA) if d), None)
        return [struct.unpack_from("<H", f, 0)[0] if len(f) >= 2 else 0 for f in narc(data)] if data else []
    except (OSError, ValueError, struct.error, IndexError):
        return []


# the moves of TM01 to TM08 (the same in D/P/Pt/HG/SS): the start of the table of TM moves in arm9
TM_SIGN = struct.pack("<8H", 264, 337, 352, 347, 46, 92, 258, 339)


def tm_moves(rom_path):
    """The move of each machine, in the order of their item numbers: TM01..TM92 (items 328..419), HM01..HM08
    (420..427): 100 u16 in arm9 (unpacked), found by the first eight. [] when not found."""
    import icons   # (unpack_arm9)
    try:
        rom = Rom(rom_path)
        at, _, _, size = struct.unpack("<4I", rom.read(0x20, 16))
        arm9 = icons.unpack_arm9(rom.read(at, size))
        k = arm9.find(TM_SIGN)
        return list(struct.unpack_from("<100H", arm9, k)) if k >= 0 and k + 200 <= len(arm9) else []
    except (OSError, ValueError, struct.error):
        return []


def item_prices(files, items):
    """The prices by item number: the item data (`prices`) has no file for the unused items, the ones the ROM names
    "???" (D/P 112-134, Pt / HG/SS 113-134, HG/SS 428 too: pret's item index table), so an item's file is its number
    minus the unused ones before it (read with the item's number, Mail gave a berry's price and TMs an HM's, 0).
    Kept as is when the counts do not agree (names unknown)."""
    unused = [not s or s == "???" for s in items]
    if not files or len(items) - sum(unused) != len(files):
        return files
    out, skipped = [], 0
    for i, u in enumerate(unused):
        out.append(0 if u else files[i - skipped])
        skipped += u
    return out


def item_descs(files, names_file, count, read):
    """The items' descriptions, index for index with their names: the text file just before the names' (D/P 343,
    Pt 391, HG/SS 221, B/W 53, B2/W2 63), taken only when it has as many strings; [] otherwise. `read`: the
    generation's `strings`."""
    import lang
    if not names_file or not count:
        return []
    got = read(files[names_file - 1])
    if len(got) != count or sum(len(s) > 30 for s in got) < count // 2:
        return []
    return [lang.tidy(s) for s in got]


def names(rom_path, code):
    """{"species": [...], "moves": [...], "items": [...], "places": [...], "item_descs": [...], "abilities": [...]} of a ROM (index =
    the game's number); a list is empty when it was not found."""
    cache = games.RUNTIME / f"textes-{code}.json"
    try:
        got = json.loads(cache.read_text(encoding="utf-8"))
        if got.get("v") == 3:
            return got
    except (OSError, ValueError):
        pass
    out = {"v": 3, "species": [], "moves": [], "items": [], "places": [], "item_descs": [], "abilities": []}
    try:
        rom = Rom(rom_path)
        data = next((d for d in (rom.file(p) for p in ARCHIVES) if d), None)
        files = narc(data) if data else []
        for n, blob in enumerate(files):
            sort_lists(out, n, blob)
        out["item_descs"] = item_descs(files, out.get("items_file"), len(out["items"]), strings)
    except (OSError, ValueError, struct.error, IndexError):
        pass
    if out["species"]:
        games.RUNTIME.mkdir(exist_ok=True)
        cache.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


def sort_lists(out, n, blob):
    """names' look at the text file n (blob): the lists of `out` not found yet that it holds (by SIGNS' entry), with
    their file's number ("<kind>_file")."""
    for kind, (entry, signs) in SIGNS.items():
        if out[kind]:
            continue
        first = strings(blob, entry)
        if first and first[0].strip().lower() in signs:
            out[kind] = [s.strip() for s in strings(blob)]
            out[kind + "_file"] = n


# --- overworld sprites (the minimap draws the player's head) --------------------------------------------------
# The DS games draw their characters as 3D quads textured from BTX0 files (Nitro textures), one file per sprite,
# one texture per frame (named "<sprite>.<frame number>"), 4 bits a pixel, colour 0 transparent, one palette.
# Gen 4: data/mmodel/mmodel.narc (D/P/Pt), a/0/8/1 (HG/SS); Gen 5: rom5.overworld.

def nitro_dict(b, at):
    """The entries of a Nitro 3D dictionary at `at`: [(name, data bytes)] (u8 0, u8 count, u16 size; the names'
    search tree, whose u16 size at +6 counts from `at`; u16 unit size, u16 size, count units; count 16-byte names)."""
    n = b[at + 1]
    p = at + struct.unpack_from("<H", b, at + 6)[0]
    unit = struct.unpack_from("<H", b, p)[0]
    names = p + 4 + unit * n
    return [(b[names + 16 * i:names + 16 * i + 16].split(b"\0")[0].decode("latin-1"),
             b[p + 4 + unit * i:p + 4 + unit * (i + 1)]) for i in range(n)]


def btx0(b):
    """The textures of a BTX0 file: [(name, RGBA array h x w x 4)] in the file's order, coloured with its first
    palette (the one an overworld sprite has); formats 2 / 3 / 4 (4, 16, 256 colours), others left out. TEX0
    (offsets from its start): u16 +0xE textures' dictionary, u32 +0x14 their data, u32 +0x34 palettes'
    dictionary, u32 +0x38 their data. A texture's parameters (u32): offset / 8, width 8 << bits 20-22, height
    8 << bits 23-25, format bits 26-28, bit 29 = colour 0 transparent; a palette's entry: u16 offset / 8."""
    if b[:4] != b"BTX0":
        return []
    t = struct.unpack_from("<I", b, 0x10)[0]
    tex_dict, tex_data = struct.unpack_from("<H", b, t + 0xE)[0], struct.unpack_from("<I", b, t + 0x14)[0]
    pal_dict, pal_data = struct.unpack_from("<II", b, t + 0x34)
    pals = nitro_dict(b, t + pal_dict)
    if not pals:
        return []
    at = t + pal_data + (struct.unpack_from("<H", pals[0][1], 0)[0] << 3)
    raw = np.frombuffer(b, "<u2", min(256, (len(b) - at) // 2), at).astype(np.uint32)
    rgb = np.stack([(raw & 31) * 255 // 31, (raw >> 5 & 31) * 255 // 31, (raw >> 10 & 31) * 255 // 31], -1)
    out = []
    for name, e in nitro_dict(b, t + tex_dict):
        par = struct.unpack_from("<I", e, 0)[0]
        w, h, fmt = 8 << (par >> 20 & 7), 8 << (par >> 23 & 7), par >> 26 & 7
        bits = {2: 2, 3: 4, 4: 8}.get(fmt)
        start = t + tex_data + ((par & 0xFFFF) << 3)
        if not bits or start + w * h * bits // 8 > len(b):
            continue
        raw8 = np.frombuffer(b, np.uint8, w * h * bits // 8, start)
        idx = np.stack([raw8 >> s & ((1 << bits) - 1) for s in range(0, 8, bits)], -1).reshape(h, w)
        col = rgb[np.minimum(idx, len(rgb) - 1)].astype(np.uint8)
        alpha = np.where((idx == 0) & bool(par >> 29 & 1), 0, 255).astype(np.uint8)
        out.append((name, np.dstack([col, alpha])))
    return out


def sprite(rom_path, archive, number):
    """(name, frames) of one overworld sprite, file `number` of `archive`: its textures' base name ("hero" of
    "hero.1") and its frames (RGBA arrays) in the order of their numbers; ("", []) when not there."""
    files = narc(Rom(rom_path).file(archive) or b"")
    tex = btx0(files[number]) if 0 <= number < len(files) else []
    if not tex:
        return "", []

    def order(t):
        end = t[0].rsplit(".", 1)[-1]
        return int(end) if end.isdigit() else 0
    return tex[0][0].rsplit(".", 1)[0], [im for _, im in sorted(tex, key=order)]


def overlays(rom, first=()):
    """(number, code) of the ROM's ARM9 overlays, unpacked, the numbers in `first` first (the table at 0x50: 32 bytes
    an overlay: number, ..., its file +0x18, flags +0x1C: bit 24 = packed)."""
    import icons   # (unpack_arm9: the same packing)
    at, size = struct.unpack("<II", rom.read(0x50, 8))
    rows = [struct.unpack("<8I", rom.read(at + 32 * k, 32)) for k in range(size // 32)]
    rows.sort(key=lambda e: (e[0] not in first, first.index(e[0]) if e[0] in first else e[0]))
    for e in rows:
        start, end = struct.unpack("<II", rom.read(rom.fat + 8 * e[6], 8))
        data = rom.read(start, end - start)
        yield e[0], icons.unpack_arm9(data) if e[7] >> 24 & 1 else data


OW_ARCHIVES = {"pt": "data/mmodel/mmodel.narc", "dp": "data/mmodel/mmodel.narc", "hgss": "a/0/8/1"}
# the sprite table: u32 sprite id, u32 file of the archive, 8 bytes a sprite (pret's sMapObjectGfxTable-like list;
# D/P / Pt overlay 5, starting with id 0 the player; HG/SS overlay 96, the player's id 0 further on). Found by
# its ids 1, 2, 3 = files 0, 1, 2 (the first ordinary characters), in every language
OW_SIGN = struct.pack("<6I", 1, 0, 2, 1, 3, 2)


def overworld(rom_path, family):
    """(archive path, {sprite id: file}) of a Gen 4 ROM (family "dp" / "pt" / "hgss"); the table {} when not found."""
    rom = Rom(rom_path)
    for _, code in overlays(rom, (5, 96)):
        at = code.find(OW_SIGN)
        while at >= 0:
            table = sprite_table(code, at) if at % 4 == 0 else {}
            if len(table) >= 200:
                return OW_ARCHIVES[family], table
            at = code.find(OW_SIGN, at + 4)
    return OW_ARCHIVES[family], {}


def sprite_table(code, at):
    """overworld's reading of the sprite table whose ids 1, 2, 3 are at `at` in an overlay's code: {sprite id: file}
    up to its end."""
    # (D/P / Pt: the player's id 0 comes just before)
    p = at - 8 if at >= 8 and struct.unpack_from("<I", code, at - 8)[0] == 0 else at
    table = {}
    while p + 8 <= len(code):
        i, f = struct.unpack_from("<II", code, p)
        if i >= 0x2000 or f >= 0x1000:   # (ids 0x1000+: berry trees...)
            break
        table.setdefault(i, f)
        p += 8
    return table


if __name__ == "__main__":  # python rom4.py <game>: what was found
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    g = games.GAMES[sys.argv[1]]
    got = names(Path(games.rom_path(sys.argv[1])), g["header"])
    for kind in ("species", "moves", "items", "places"):
        v = got[kind]
        print(kind, got.get(kind + "_file"), len(v), v[1:6], v[-3:] if v else "")

"""Party-menu icons (the little bouncing sprites of the POKéMON menu), read from each game's ROM.

`build(name)` writes data/icons/<game>/<national dex>.png (first animation frame, RGBA, transparent
background) and <national dex>b.png (the second frame: the window swaps them like the games' menu) once;
`path(name, dex)` is what the server puts in its peeks for the dashboard (the first frame's file).

- Gen 1 (Red, Yellow): MonPartyData gives each species one of ~10 generic icons; LoadMonPartySpriteGfx
  copies their tiles to VRAM (MonPartySpritePointers: dw source, db tiles, db bank, dw destination) and
  WriteMonPartySpriteOAM draws icon k from tile 4k: symmetric icons are one 8x16 column mirrored, the
  helix (Omanyte, Kabuto...) is 2x2 tiles. Monochrome: drawn in the 4 Game Boy shades. Second frame
  (AnimatePartyMon): the same tiles $40 further (ICONOFFSET); the ball and the helix have none, they move
  one pixel down instead.
- Gen 2 (Crystal): MonMenuIcons gives the icon of each species, IconPointers its tiles (2bpp, 16x16
  frames, the second frame's 4 tiles after the first's); coloured with the party menu's first object
  palette (PartyMenuOBPals).
- Gen 1 and Gen 2: the window shows each species' battle front pic instead (`gen1_fronts`, `gen2_fronts`: the
  party icons are shared by many species); the party icon only stays where a front pic could not be read.
- Gen 3 (Emerald, FireRed): gMonIconTable (one 4bpp 32x64 picture = 2 frames per species),
  gMonIconPaletteIndices and the icon palettes. The French ROMs move these tables: they are found by
  their palette table (6 sprite palettes tagged 56000..56005) instead of the English symbols.
- Gen 4 and Gen 5 (DS): one archive of the ROM holds a palette file (16 colours each), a few animation files,
  then one picture per species (4bpp, 32x64 = 2 frames, in 8x8 tiles; Gen 5 keeps two per species, the female's
  mostly empty). Which palette a species takes is a table of the program (arm9, packed in the ROM of some
  games): one byte per species, found by the palettes of the first species, which did not change since Gen 3
  (Gen 5 writes the number twice in the byte, once for the male and once for the female).
- Forms (`forms`, for the window's Pokédex cards): data/icons/<game>/forms/<dex>-<form>.png (+ b, and the shiny s / sb
  where cheap), <form> the game's own form number, form 0 a copy of <dex>.png. Gen 2: the 26 Unown front pics
  (UnownPicPointers); Gen 3: Unown B..? are internal species 413..439 of gMonIconTable; Gen 4 / Gen 5: the icon
  archive keeps the forms after the species (G4_FORMS, G5_FORMS).
"""
import json
import shutil
import struct
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image

import games
import rom4

ICONS = games.DATA / "icons"
SHADES = [(255, 255, 255, 0), (168, 168, 168, 255), (88, 88, 88, 255), (16, 16, 16, 255)]
# shiny pictures: <dex>s.png / <dex>sb.png, the `shiny` file says they were written (Gen 2-5); Gen 3-5's front pics
# in the shiny palette come from one module per generation
SHINY_SUFFIX = "s"
SHINY_DONE = "shiny"
SHINY_MODULES = {3: "icons_shiny3", 4: "icons_shiny4", 5: "icons_shiny5"}
GEN2_SHINY_PAIR = 4   # PokemonPalettes: a species' 8 bytes, its shiny pair of colours after the normal one
# the forms' pictures: forms/<dex>-<form>.png (a subfolder: contact_sheet and build() count <dex>.png by int(stem)),
# the `formpics` file says they were written (Gen 2-5)
FORMS = "forms"
FORMS_DONE = "formpics"
FORMS_SHINY = (201, 386)   # (Unown, Deoxys: every form in the species' colours, so its shiny battle palette fits)


@lru_cache(None)
def _names():
    """National dex -> {"E": English name, "F": French name, ...} (data/gen3/species.json, all 386)."""
    out = {}
    for sp in json.loads((games.DATA / "gen3" / "species.json").read_text(encoding="utf-8")):
        dex = sp.get("national_dex_number")
        if dex and dex <= 386 and dex not in out:
            out[dex] = sp.get("localised_names") or {}
    return out


def names(dex):
    return _names().get(dex, {})


def path(name, dex, shiny=False):
    """A species' picture for the window's cards (<dex>.png, its second frame <dex>b.png beside it); a shiny one: its
    shiny picture (<dex>s.png, <dex>sb.png: SHINY_SUFFIX) when the game has one written, else the normal one."""
    if shiny:
        p = ICONS / name / f"{dex}{SHINY_SUFFIX}.png"
        if p.exists():
            return str(p)
    p = ICONS / name / f"{dex}.png"
    return str(p) if p.exists() else None


def tile_2bpp(data):
    """8x8 colour numbers (0-3) of one 2bpp tile (16 bytes)."""
    lo = np.frombuffer(data[0::2], np.uint8)[:, None]
    hi = np.frombuffer(data[1::2], np.uint8)[:, None]
    bit = np.arange(7, -1, -1, dtype=np.uint8)[None, :]
    return ((hi >> bit) & 1) << 1 | ((lo >> bit) & 1)


def tile_4bpp(data):
    """8x8 colour numbers (0-15) of one GBA 4bpp tile (32 bytes, low nibble = left pixel)."""
    b = np.frombuffer(data, np.uint8).reshape(8, 4)
    out = np.empty((8, 8), np.uint8)
    out[:, 0::2] = b & 15
    out[:, 1::2] = b >> 4
    return out


def to_image(idx, colours):
    """Colour numbers -> RGBA picture; colours[0] is transparent."""
    pal = np.array(colours, np.uint8)
    return Image.fromarray(pal[idx], "RGBA")


def bgr555(v):
    r, g, b = v & 31, (v >> 5) & 31, (v >> 10) & 31
    return (r * 255 // 31, g * 255 // 31, b * 255 // 31, 255)


def gb_offset(name, sym):
    bank, a = games.symbols(name)[sym]
    return a if bank == 0 else bank * 0x4000 + (a - 0x4000)


# --- Gen 1 ----------------------------------------------------------------------------------
def gen1(name, rom):
    base = gb_offset(name, "MonPartySpritePointers")
    end = gb_offset(name, "WriteMonPartySpriteOAMByPartyIndex")
    vram = bytearray(0x800)  # vSprites $8000-$87FF
    for p in range(base, end - 5, 6):
        src, tiles, bank, dest = struct.unpack_from("<HBBH", rom, p)
        if not 0x8000 <= dest < 0x8800 or bank == 0 and src >= 0x4000:
            continue
        off = src if src < 0x4000 else bank * 0x4000 + (src - 0x4000)
        data = rom[off:off + tiles * 16]  # the small icons (bug, plant...): one tile per entry, 2 apart
        vram[dest - 0x8000:dest - 0x8000 + len(data)] = data[:0x8800 - dest]

    def tile(n):
        return tile_2bpp(bytes(vram[n * 16:n * 16 + 16]))

    ball, helix = 1, 2  # ICON_BALL, ICON_HELIX

    def frame(icon, t):  # tiles of a 16x16 frame: top left, top right, bottom left, bottom right
        if icon == helix:
            top = np.hstack([tile(t), tile(t + 1)])
            bottom = np.hstack([tile(t + 2), tile(t + 3)])
        else:  # left column, mirrored on the right
            top = np.hstack([tile(t), tile(t)[:, ::-1]])
            bottom = np.hstack([tile(t + 2), tile(t + 2)[:, ::-1]])
        return np.vstack([top, bottom])

    pics = {}
    for icon in range(11):
        first = frame(icon, icon * 4)
        if icon in (ball, helix):  # (these two only move one pixel down and back)
            second = np.vstack([np.zeros((1, 16), first.dtype), first[:-1]])
        else:
            second = frame(icon, icon * 4 + 0x40)
        pics[icon] = (first, second if second.any() else first)
    data = rom[gb_offset(name, "MonPartyData"):]
    out = {}
    for dex in range(1, 152):
        byte = data[(dex - 1) // 2]
        icon = byte >> 4 if dex % 2 else byte & 15  # dn: high nybble first
        if icon in pics:
            out[dex] = tuple(to_image(p, SHADES) for p in pics[icon])
    return out


# --- Gen 2 ----------------------------------------------------------------------------------
def gen2(name, rom):
    bank = games.symbols(name)["IconPointers"][0]
    menu_icons = rom[gb_offset(name, "MonMenuIcons"):]
    pointers = gb_offset(name, "IconPointers")
    pal_off = gb_offset(name, "PartyMenuOBPals")
    colours = [(0, 0, 0, 0)] + [bgr555(struct.unpack_from("<H", rom, pal_off + 2 * k)[0]) for k in (1, 2, 3)]
    out = {}
    for dex in range(1, 252):
        icon = menu_icons[dex - 1]
        if not icon:
            continue
        ptr = struct.unpack_from("<H", rom, pointers + 2 * (icon - 1))[0]
        off = bank * 0x4000 + (ptr - 0x4000)
        t = [tile_2bpp(rom[off + 16 * k:off + 16 * k + 16]) for k in range(8)]
        out[dex] = tuple(to_image(np.vstack([np.hstack([t[k], t[k + 1]]), np.hstack([t[k + 2], t[k + 3]])]), colours)
                         for k in (0, 4))
    return out


# --- Gen 1 / Gen 2 front pics (what the window shows instead of the shared party icons) ----------------------
# Gen 1 has ~10 party icons and Gen 2 ~30 for all the species (every bird the same bird): the window's boxes,
# Pokédex and team cards use each species' battle front pic instead, cut to its drawn box, coloured with the
# species' palette, the outer white transparent (white inside the outline stays). Second frame: the same picture one
# pixel lower (the games' bounce).
class _Bits:
    """The bits of a Gen 1 pic, most significant first."""

    def __init__(self, data, off):
        self.data, self.pos = data, off * 8

    def bit(self):
        b = self.data[self.pos >> 3] >> (7 - (self.pos & 7)) & 1
        self.pos += 1
        return b

    def int(self, n):
        v = 0
        for _ in range(n):
            v = v << 1 | self.bit()
        return v


def gen1_pic(rom, off):
    """Colour numbers (h x w pixels) of a Gen 1 compressed pic (home/uncompress.asm UncompressSpriteData, as pret's
    pic.py reads it): a size byte (tiles), two bit planes each written as alternating packets (runs of zero pairs /
    literal 2-bit pairs) in columns 2 pixels wide, top to bottom, then left to right; each plane is a running XOR
    along its rows (mode 0), or the second plane is also XORed with the first (modes 1 and 2)."""
    bits = _Bits(rom, off)
    w, h = bits.int(4), bits.int(4)
    if not (w and h):
        raise ValueError("empty pic")
    rows, pairs = h * 8, w * h * 32

    def plane():
        groups = []
        literal = bits.bit()
        while len(groups) < pairs:
            if not literal:   # (a run of zero pairs)
                n = 0
                while bits.bit():
                    n += 1
                groups.extend([0] * ((2 << n) - 1 + bits.int(n + 1)))
                literal ^= 1
                continue
            while len(groups) < pairs:   # (literal pairs, until a zero pair)
                g = bits.int(2)
                if not g:
                    break
                groups.append(g)
            literal ^= 1
        g = np.array(groups[:pairs], np.uint8).reshape(w * 4, rows)   # [2-pixel column, row]
        out = np.empty((rows, w * 8), np.uint8)
        out[:, 0::2] = (g >> 1).T
        out[:, 1::2] = (g & 1).T
        return out

    first = bits.bit()
    planes = [None, None]
    planes[first] = plane()
    mode = bits.bit()
    if mode:
        mode += bits.bit()
    planes[first ^ 1] = plane()
    a, b = planes[first], planes[first ^ 1]
    if mode != 1:
        b = np.bitwise_xor.accumulate(b, axis=1)
    a = np.bitwise_xor.accumulate(a, axis=1)
    if mode:
        b = b ^ a
    planes[first], planes[first ^ 1] = a, b
    return planes[0] | planes[1] << 1


def gen2_lz(rom, off):
    """pokecrystal home/decompress.asm: commands (3 bits) with lengths; 0 literal, 1 one byte repeated, 2 two bytes
    alternated, 3 zeros, 4 / 5 / 6 copies of earlier output (as is / each byte's bits reversed / backwards), 7 a
    longer length (10 bits) for the next command; $FF ends."""
    out = bytearray()
    while True:
        c = rom[off]
        off += 1
        if c == 0xFF:
            return bytes(out)
        if c >> 5 == 7:
            cmd, n = c >> 2 & 7, ((c & 3) << 8 | rom[off]) + 1
            off += 1
        else:
            cmd, n = c >> 5, (c & 0x1F) + 1
        if cmd == 0:
            out += rom[off:off + n]
            off += n
            continue
        if cmd == 1:
            out += bytes([rom[off]]) * n
            off += 1
            continue
        if cmd == 2:
            out += (rom[off:off + 2] * ((n + 1) // 2))[:n]
            off += 2
            continue
        if cmd == 3:
            out += bytes(n)
            continue
        if rom[off] & 0x80:   # back from the end of the output
            src = len(out) - (rom[off] & 0x7F) - 1
            off += 1
        else:
            src = rom[off] << 8 | rom[off + 1]
            off += 2
        if cmd == 4:
            for k in range(n):
                out.append(out[src + k])
            continue
        if cmd == 5:
            for k in range(n):
                out.append(int(f"{out[src + k]:08b}"[::-1], 2))
            continue
        for k in range(n):
            out.append(out[src - k])


def _outside(idx):
    """Pixels of colour 0 reached from the picture's edge through colour 0 (the background, made transparent)."""
    free = idx == 0
    seen = np.zeros_like(free)
    seen[0, :], seen[-1, :], seen[:, 0], seen[:, -1] = free[0, :], free[-1, :], free[:, 0], free[:, -1]
    while True:
        grown = seen.copy()
        grown[1:] |= seen[:-1]
        grown[:-1] |= seen[1:]
        grown[:, 1:] |= seen[:, :-1]
        grown[:, :-1] |= seen[:, 1:]
        grown &= free
        if (grown == seen).all():
            return seen
        seen = grown


def front_frames(idx, colours):
    """(first, second) RGBA pictures of a front pic: cut to its drawn box, the second one pixel lower (both one
    pixel taller than the box, so they keep the same size)."""
    pal = np.array([c[:3] + (255,) for c in colours], np.uint8)
    rgba = pal[idx]
    rgba[_outside(idx)] = (0, 0, 0, 0)
    ys, xs = np.nonzero(rgba[:, :, 3])
    if not len(ys):
        raise ValueError("empty pic")
    box = rgba[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    blank = np.zeros((1,) + box.shape[1:], np.uint8)
    return Image.fromarray(np.vstack([box, blank]), "RGBA"), Image.fromarray(np.vstack([blank, box]), "RGBA")


def _gb_word(rom, off):
    return struct.unpack_from("<H", rom, off)[0]


def _banked(bank, a):
    return games.gb_rom_offset(bank, a)


def gen1_pic_banks(name, rom):
    """[(internal index limit, equal?, bank)...] and the last bank, read from UncompressMonSprite's code (the bank of
    a species' pics follows its internal index: `cp X / ld a, BANK / jr z|c`; Red / Blue have Mew and the fossil
    Kabutops apart, Yellow only the fossil, Green only Mew)."""
    code = rom[gb_offset(name, "UncompressMonSprite"):][:0x60]
    k = code.index(0x47) + 1   # (after `ld b, a`: the species index)
    tests = []
    while True:
        if code[k] == 0x78:   # ld a, b
            k += 1
            continue
        if code[k] == 0xFE and code[k + 2] == 0x3E and code[k + 4] in (0x28, 0x38):
            tests.append((code[k + 1], code[k + 4] == 0x28, code[k + 3]))
            k += 6
            continue
        if code[k] == 0x3E:
            return tests, code[k + 1]
        raise ValueError("UncompressMonSprite: unknown code")


def gen1_fronts(name, rom):
    """{dex: (first, second)}: each species' front pic (base stats: size byte +10, front pic pointer +11; Mew's
    stats apart in Red / Blue / Green), coloured with its Super Game Boy palette (MonsterPalettes: palette id per
    dex number; SuperPalettes: 4 colours each)."""
    tests, last = gen1_pic_banks(name, rom)
    order = rom[gb_offset(name, "PokedexOrder"):][:190]   # internal index - 1 -> dex
    index = {dex: k + 1 for k, dex in reversed(list(enumerate(order))) if dex}
    stats = gb_offset(name, "BaseStats")
    mew = gb_offset(name, "MewBaseStats") if "MewBaseStats" in games.symbols(name) else None
    pal_ids = rom[gb_offset(name, "MonsterPalettes"):]
    supers = gb_offset(name, "SuperPalettes")
    out = {}
    for dex in range(1, 152):
        try:
            at = mew if dex == 151 and mew is not None else stats + 28 * (dex - 1)
            if rom[at] != dex:
                continue
            i = index[dex]
            bank = next((b for limit, eq, b in tests if (i == limit if eq else i < limit)), last)
            idx = gen1_pic(rom, _banked(bank, _gb_word(rom, at + 11)))
            pal = supers + 8 * pal_ids[dex]
            out[dex] = front_frames(idx, [bgr555(_gb_word(rom, pal + 2 * c)) for c in range(4)])
        except (ValueError, IndexError, KeyError):
            continue   # (that species keeps its party icon)
    return out


def gen2_pic_bank(name, rom, bank):
    """The bank a pic pointer's bank byte means (FixPicBank): Crystal `sub N` + a table of banks; Gold / Silver a
    list of (from, to) pairs ending in $FF (other banks as they are)."""
    fix = gb_offset(name, "FixPicBank")
    code = rom[fix:fix + 16]
    if code[2] == 0xD6:   # push hl, push bc, sub N, ld c, a, ld b, 0, ld hl, table
        return rom[_banked(fix // 0x4000, _gb_word(rom, fix + 8)) + bank - code[3]]
    if code[2] == 0x47 and code[3] == 0x21:   # ld b, a, ld hl, pairs
        p = _banked(fix // 0x4000, _gb_word(rom, fix + 4))
        while rom[p] != 0xFF:
            if rom[p] == bank:
                return rom[p + 1]
            p += 2
        return bank
    raise ValueError("FixPicBank: unknown code")


def gen2_fronts(name, rom, shiny=False):
    """{dex: (first, second)}: each species' front pic (PokemonPicPointers: front bank + pointer, back bank +
    pointer; Unown: UnownPicPointers, its first letter), LZ-compressed 2bpp tiles in columns, the animation's frames
    after the first (only that one used); its size in the base data (+17, nybbles); its palette (PokemonPalettes:
    8 bytes a species from 0, the normal pair of colours then the shiny one (`shiny`), between white and black)."""
    ptrs = gb_offset(name, "PokemonPicPointers")
    unown = gb_offset(name, "UnownPicPointers")
    out = {}
    for dex in range(1, 252):
        try:
            out[dex] = gen2_front(name, rom, unown if dex == 201 else ptrs + 6 * (dex - 1), dex, shiny)
        except (ValueError, IndexError):
            continue   # (that species keeps its party icon)
    return out


def gen2_front(name, rom, at, dex, shiny=False):
    """(first, second) of the front pic whose bank and pointer are at `at` (PokemonPicPointers, UnownPicPointers: 6
    bytes an entry, the front's first), sized and coloured as species `dex`; ValueError when it is not one."""
    base = gb_offset(name, "BaseData")
    pals = gb_offset(name, "PokemonPalettes")
    bank = gen2_pic_bank(name, rom, rom[at])
    data = gen2_lz(rom, _banked(bank, _gb_word(rom, at + 1)))
    size = rom[base + 0x20 * (dex - 1) + 17]
    w, h = size >> 4, size & 15
    if rom[base + 0x20 * (dex - 1)] != dex or not w or len(data) < 16 * w * h:
        raise ValueError("not a front pic")
    tiles = [tile_2bpp(data[16 * k:16 * k + 16]) for k in range(w * h)]
    idx = np.hstack([np.vstack(tiles[c * h:c * h + h]) for c in range(w)])
    pair = pals + 8 * dex + (GEN2_SHINY_PAIR if shiny else 0)   # (2 colours, 2 bytes each)
    middle = [bgr555(_gb_word(rom, pair + 2 * c)) for c in (0, 1)]
    colours = [(255, 255, 255, 255)] + middle + [(0, 0, 0, 255)]
    return front_frames(idx, colours)


# --- Gen 3 ----------------------------------------------------------------------------------
def find_gen3_tables(rom):
    """(icon table, palette indices, palette table) offsets: the palette table is 6 {pointer, tag 56000+i}
    entries; the indices (440 bytes) and the icon pointers (440 words) come just before it."""
    tag = struct.pack("<H", 56000)
    i = 0
    while True:
        i = rom.find(tag, i + 1)
        if i < 0:
            raise ValueError("icon palette table not found")
        start = i - 4
        if start % 4:
            continue
        ok = all(struct.unpack_from("<IH", rom, start + 8 * k) [1] == 56000 + k
                 and 0x08000000 <= struct.unpack_from("<I", rom, start + 8 * k)[0] < 0x0A000000 for k in range(6))
        if ok:
            indices = start - 0x1B8
            return indices - 0x6E0, indices, start


def gen3(name, rom):
    tables = find_gen3_tables(rom)
    palettes = gen3_palettes(rom, tables[2])
    species = json.loads((games.DATA / "gen3" / "species.json").read_text(encoding="utf-8"))
    out = {}
    for sid in range(1, 440):
        if sid >= len(species):
            break
        dex = species[sid].get("national_dex_number")
        if not dex or dex > 386 or dex in out:
            continue
        icon = gen3_icon(rom, tables, palettes, sid)
        if icon:
            out[dex] = icon
    return out


def gen3_palettes(rom, pal_table):
    """The 6 icon palettes (colour 0 transparent)."""
    palettes = []
    for k in range(6):
        ptr = struct.unpack_from("<I", rom, pal_table + 8 * k)[0] - 0x08000000
        palettes.append([(0, 0, 0, 0)] + [bgr555(struct.unpack_from("<H", rom, ptr + 2 * c)[0]) for c in range(1, 16)])
    return palettes


def gen3_icon(rom, tables, palettes, sid):
    """(first, second) of internal species `sid`'s icon (`tables`: find_gen3_tables); None when its pointer is not
    in the ROM."""
    table, indices, _ = tables
    ptr = struct.unpack_from("<I", rom, table + 4 * sid)[0] - 0x08000000
    if not 0 <= ptr < len(rom) - 0x200:
        return None
    rows = [np.hstack([tile_4bpp(rom[ptr + 32 * (4 * r + c):ptr + 32 * (4 * r + c) + 32]) for c in range(4)])
            for r in range(8)]
    pal = palettes[rom[indices + sid] % 6]
    return to_image(np.vstack(rows[:4]), pal), to_image(np.vstack(rows[4:]), pal)


# --- Gen 4, Gen 5 (DS) ----------------------------------------------------------------------
DS_ARCHIVES = {4: ("poketool/icongra/pl_poke_icon.narc", "poketool/icongra/poke_icon.narc", "a/0/2/0"), 5: ("a/0/0/7",)}
DS_FIRST = (0, 1, 1, 1, 0, 0, 0, 0, 2, 2, 1, 1, 0, 1, 2, 2)  # the palettes of the species 0 to 15
DS_LAST = {4: 493, 5: 649}


def unpack_arm9(data):
    """The program as it is once unpacked (the ROM may hold it packed backwards, from its end); the data itself
    when it is not packed."""
    if len(data) < 8:
        return data
    head, more = struct.unpack_from("<II", data, len(data) - 8)
    hdr, enc = head >> 24, head & 0xFFFFFF
    if not 8 <= hdr <= 11 or not hdr < enc <= len(data) or not 0 < more < 0x400000:
        return data
    out = bytearray(data) + bytearray(more)
    src, dst, end = len(data) - hdr, len(out), len(data) - enc
    while src > end:
        src -= 1
        flags = out[src]
        for _ in range(8):
            if src <= end:
                break
            copy = flags & 0x80
            flags <<= 1
            if not copy:
                src -= 1
                dst -= 1
                out[dst] = out[src]
                continue
            src -= 2
            pair = out[src] | out[src + 1] << 8
            back = (pair & 0xFFF) + 3
            for _ in range((pair >> 12) + 3):
                dst -= 1
                out[dst] = out[dst + back]
    return bytes(out)


def ds(name, gen):
    archive = ds_archive(name, gen)
    if archive is None:
        return {}  # (a DS game with no such archive: Mystery Dungeon)
    out = {}
    for dex in range(1, DS_LAST[gen] + 1):
        icon = ds_icon(archive, gen, dex)
        if icon:
            out[dex] = icon
    return out


def ds_archive(name, gen):
    """(pictures, palettes, palette bytes) of a DS game's icon archive: its files from the first picture (species 0)
    on, its palettes, the arm9 table from species 0; None when the ROM has no such archive."""
    rom = rom4.Rom(games.rom_path(name))
    try:
        files = next((f for f in (rom4.narc(rom.file(p) or b"") for p in DS_ARCHIVES[gen]) if f), [])
        first = next((k for k, f in enumerate(files) if f[:4] == b"RGCN"), None)
        if first is None or files[0][:4] != b"RLCN":
            return None
        at, _, _, size = struct.unpack("<4I", rom.read(0x20, 16))
        arm9 = unpack_arm9(rom.read(at, size))
    finally:
        rom.f.close()
    raw = files[0][0x28:]
    palettes = [[(0, 0, 0, 0)] + [bgr555(struct.unpack_from("<H", raw, 32 * p + 2 * c)[0]) for c in range(1, 16)]
                for p in range(len(raw) // 32)]
    twice = 0x11 if gen == 5 else 1
    table = arm9.find(bytes(v * twice for v in DS_FIRST))
    if table < 0:
        raise ValueError("icon palette table not found")
    return files[first:], palettes, arm9[table:table + 0x400]


def ds_icon(archive, gen, index, pal_at=None):
    """(first, second) of picture `index` of the archive (ds_archive; a species' national number, the forms after
    them: Gen 5 keeps two pictures an index, the female's second) in the palette of table byte `pal_at` (`index`
    unless given); None when there is none."""
    pics, palettes, pal_bytes = archive
    k = index * (2 if gen == 5 else 1)
    f = pics[k] if k < len(pics) else b""
    pal_at = index if pal_at is None else pal_at
    pal = pal_bytes[pal_at] & 15 if pal_at < len(pal_bytes) else len(palettes)
    if f[:4] != b"RGCN" or len(f) < 0x30 + 0x200 or pal >= len(palettes):
        return None
    both = len(f) >= 0x30 + 0x400
    rows = [np.hstack([tile_4bpp(f[0x30 + 32 * (4 * r + c):0x30 + 32 * (4 * r + c) + 32]) for c in range(4)])
            for r in range(8 if both else 4)]
    one = to_image(np.vstack(rows[:4]), palettes[pal])
    return one, to_image(np.vstack(rows[4:]), palettes[pal]) if both else one


# --- Forms -----------------------------------------------------------------------------------
# The DS icon archives keep the forms after the species and the eggs: national number -> (index of form 1, forms
# with form 0); form n is index + n - 1. Checked on contact sheets of the archives (Gen 4: 494 egg, 495 Manaphy egg,
# 499 Unown A again; Gen 5: 650 egg, 651 Manaphy egg). No other form has its own icon (Pichu, Arceus, Spinda...).
G4_FORMS = {386: (496, 4), 201: (500, 28), 412: (527, 3), 413: (529, 3), 422: (531, 2), 423: (532, 2),
            487: (533, 2), 492: (534, 2), 479: (535, 6), 351: (540, 4), 421: (543, 2)}
G4_FORMS_LAST = {"ADA": 532, "APA": 532, "CPU": 539}   # (header: D/P stop after Gastrodon, Platinum after Rotom;
# HG/SS go on with Castform and Cherrim)
G5_FORMS = {201: (652, 28), 351: (679, 4), 386: (682, 4), 412: (685, 3), 413: (687, 3), 421: (689, 2), 422: (690, 2),
            423: (691, 2), 479: (692, 6), 487: (697, 2), 492: (698, 2), 550: (699, 2), 555: (700, 2), 585: (701, 4),
            586: (704, 4), 648: (707, 2), 649: (708, 5)}
# Black 2 / White 2: 33 "?" pictures before the eggs move every form 33 further, then the new forms; their palette
# table has two more entries before the eggs (byte at index + 2)
G5_FORMS_B2W2 = {**{dex: (k + 33, n) for dex, (k, n) in G5_FORMS.items() if dex not in (648, 649)},
                 641: (740, 2), 642: (741, 2), 645: (742, 2), 646: (743, 3), 647: (745, 2), 648: (746, 2), 649: (747, 5)}


def form_pics(name, gen, rom=None):
    """({(dex, form): (first, second)}, the same for the shiny ones) of the forms other than 0 (Gen 2: Unown A too,
    its front pic like the other letters' while <dex>.png is the party icon) (`rom`: the GB / GBA
    ROM's bytes, read when not given). Shiny: Gen 2 the Unown front pics' shiny pair; Gen 3-5 the FORMS_SHINY species'
    icons recoloured like the species' (shiny_pics)."""
    if gen in (2, 3) and rom is None:
        rom = games.rom_path(name).read_bytes()
    pics, shiny = {}, {}
    if gen == 2:
        unown = gb_offset(name, "UnownPicPointers")
        for form in range(26):   # (letters A..Z, 6 bytes each)
            try:
                pics[201, form] = gen2_front(name, rom, unown + 6 * form, 201)
                shiny[201, form] = gen2_front(name, rom, unown + 6 * form, 201, shiny=True)
            except (ValueError, IndexError):
                continue
        return pics, shiny
    if gen == 3:
        tables = find_gen3_tables(rom)
        palettes = gen3_palettes(rom, tables[2])
        for form in range(1, 28):   # (Unown B..Z ! ?: internal species 413..439)
            icon = gen3_icon(rom, tables, palettes, 412 + form)
            if icon:
                pics[201, form] = icon
    elif gen in (4, 5):
        archive = ds_archive(name, gen)
        head = games.GAMES[name]["header"][:3]
        b2w2 = gen == 5 and head in ("IRE", "IRD")
        table = G4_FORMS if gen == 4 else G5_FORMS_B2W2 if b2w2 else G5_FORMS
        last = G4_FORMS_LAST.get(head) if gen == 4 else None
        for dex, (k, n) in table.items() if archive else ():
            for form in range(1, n):
                index = k + form - 1
                icon = ds_icon(archive, gen, index, index + 2 if b2w2 else index) if not last or index <= last else None
                if icon:
                    pics[dex, form] = icon
    if any(dex in FORMS_SHINY for dex, _ in pics):
        pals, use = shiny_palettes(name, gen) or ({}, {})
        for (dex, form), frames in pics.items():
            if dex in FORMS_SHINY and dex in pals:
                shiny[dex, form] = tuple(recolour(img, *pals[dex], use.get(dex)) for img in frames)
    return pics, shiny


def forms(name, gen, rom=None):
    """Write the forms' pictures of a game (FORMS/<dex>-<form>.png, the second frame <dex>-<form>b.png, the shiny ones
    <dex>-<form>s.png / sb.png when form_pics gives them; form 0: copies of the species' own files), then the
    FORMS_DONE file, also when there are none (a ROM not understood: the window shows the species' picture). Never
    raises. Returns how many forms other than 0 were written."""
    folder = ICONS / name
    try:
        pics, shiny = form_pics(name, gen, rom)
    except Exception:  # noqa: BLE001  (no form pictures)
        pics, shiny = {}, {}
    try:
        out = folder / FORMS
        if pics:
            out.mkdir(parents=True, exist_ok=True)
        for suffix, got in (("", pics), (SHINY_SUFFIX, shiny)):
            for (dex, form), (img, second) in got.items():
                img.save(out / f"{dex}-{form}{suffix}.png")
                second.save(out / f"{dex}-{form}{suffix}b.png")
        for dex in sorted({dex for dex, _ in pics} - {dex for dex, form in pics if form == 0}):
            for suffix in ("", "b", SHINY_SUFFIX, SHINY_SUFFIX + "b"):
                p = folder / f"{dex}{suffix}.png"
                if p.exists():
                    shutil.copyfile(p, out / f"{dex}-0{suffix}.png")
        (folder / FORMS_DONE).write_text("", encoding="utf-8")
    except OSError:
        return 0
    return len(pics)


# --- Gen 4 message box frames (the options' FRAME / FENETRE, TYPE 1 to 20) -----------------------------------
# The archive of window frames: two menu frames (9 tiles), then the 20 message box frames (18 tiles: a 6 x 3 sheet,
# 4bpp), other pictures, then the palettes (RLCN, first colour transparent). TYPE n = the n-th 18-tile picture and
# the palette n places after the first one (Platinum / Diamond / Pearl: files 2.. and 24 + n; HeartGold / SoulSilver
# have one more palette before: 25 + n). Checked against the options screen of the French Platinum, Diamond and
# HeartGold, each type shown in turn.
FRAME_ARCHIVES = ("graphic/pl_winframe.narc", "graphic/winframe.narc", "a/0/3/8")   # Pt, D/P, HG/SS
FRAME_TYPES = 20


def frame_picture(sheet, palette, inner=(7, 2)):
    """A message box as the game draws it: the sheet's corners and borders around `inner` (tiles) of its middle
    tile. Sheet columns: two left, one middle (repeated), three right; rows: top, middle (repeated), bottom."""
    size, off = struct.unpack_from("<II", sheet, 0x28)
    data = sheet[0x18 + off:0x18 + off + size]
    tiles = [tile_4bpp(data[32 * k:32 * k + 32]) for k in range(18)]
    cols = [0, 1] + [2] * inner[0] + [3, 4, 5]
    rows = [0] + [1] * inner[1] + [2]
    idx = np.vstack([np.hstack([tiles[6 * r + c] for c in cols]) for r in rows])
    raw = palette[0x28:]
    colours = [(0, 0, 0, 0)] + [bgr555(struct.unpack_from("<H", raw, 2 * c)[0]) for c in range(1, 16)]
    return to_image(idx, colours)


def frames(name):
    """The pictures of a Gen 4 game's 20 message box frames (data/icons/<game>/frames/<type>.png, type 1..20),
    written the first time; [] when the ROM's archive is not the expected one."""
    folder = ICONS / name / "frames"
    paths = [folder / f"{n}.png" for n in range(1, FRAME_TYPES + 1)]
    if all(p.exists() for p in paths):
        return [str(p) for p in paths]
    rom = rom4.Rom(games.rom_path(name))
    try:
        files = next((f for f in (rom4.narc(rom.file(p) or b"") for p in FRAME_ARCHIVES) if f), [])
    finally:
        rom.f.close()
    sheets = [k for k, f in enumerate(files) if f[:4] == b"RGCN" and len(f) >= 0x30
              and struct.unpack_from("<I", f, 0x28)[0] == 18 * 32]
    pals = [k for k, f in enumerate(files) if f[:4] == b"RLCN" and len(f) >= 0x28 + 32]
    if len(sheets) < FRAME_TYPES or not pals or pals[0] + FRAME_TYPES >= len(files) \
            or sheets[:FRAME_TYPES] != list(range(sheets[0], sheets[0] + FRAME_TYPES)):
        return []
    folder.mkdir(parents=True, exist_ok=True)
    for n, p in enumerate(paths, 1):
        if not p.exists():
            frame_picture(files[sheets[0] + n - 1], files[pals[0] + n]).save(p)
    return [str(p) for p in paths]


def shiny_pics(name, gen, rom=None, pics=None):
    """{dex: (first, second)} of the shiny pictures ({} when the ROM gives none; None when this generation has no
    shiny pictures here: Gen 1, or its module is missing). Gen 2: the same front pics in the shiny pair of colours;
    Gen 3-5: the party icons (`pics`, both frames) recoloured with the species' shiny battle palette (`recolour`:
    these games have no shiny icon), the palettes from that generation's module (`palettes(name)`)."""
    if gen == 2:
        return gen2_fronts(name, rom, shiny=True)
    got = shiny_palettes(name, gen)
    if got is None:
        return None
    pals, use = got
    return {dex: tuple(recolour(img, *pals[dex], use.get(dex)) for img in frames) for dex, frames in (pics or {}).items()
            if dex in pals}


def shiny_palettes(name, gen):
    """({dex: (normal, shiny)} battle palettes, {dex: colour use} or {}) from Gen 3-5's module (recolour's arguments);
    None when this generation has no module here."""
    if gen not in SHINY_MODULES:
        return None
    import importlib
    try:
        module = importlib.import_module(SHINY_MODULES[gen])
    except ImportError:
        return None
    return module.palettes(name), module.colour_use(name) if hasattr(module, "colour_use") else {}


RECOLOUR_DETAIL = 0.02   # a battle colour covering less than this share of the front pic: a detail (recolour's `use`)


def recolour(img, normal, shiny, use=None):
    """A party icon in shiny colours. Gen 3-5 have none (a shiny's icon is the normal one): each colour of the icon
    takes the shiny colour of the battle palette's entry nearest to it (`normal`, `shiny`: the species' 16 battle
    colours, index 0 the background, left out), so a blue Gyarados icon turns red as its battle sprite does. `use`
    (16 pixel counts of the front pic, Gen 3's icons_shiny3.colour_use): the colours of small details (eyes, flame
    tips) are left out, a body colour landing on them otherwise (Gen 3 Charizard's orange on its flame's red)."""
    rgba = np.asarray(img.convert("RGBA")).copy()
    pal = np.array(normal[1:], np.int32)
    out = np.array(shiny[1:], np.uint8)
    drawn = rgba[:, :, 3] > 0
    colours, inverse = np.unique(rgba[drawn][:, :3], axis=0, return_inverse=True)
    # nearest by a weighted distance (green counts most, then red: closer to how the eye tells colours apart)
    d = (((colours[:, None, :].astype(np.int32) - pal[None, :, :]) ** 2) * np.array([3, 4, 2])).sum(axis=2)
    counts = np.array((use or [0] * 16)[1:16], float)
    if counts.sum():
        d[:, counts < RECOLOUR_DETAIL * counts.sum()] += 10 ** 9
    rgba[drawn, :3] = out[d.argmin(axis=1)][inverse.ravel()]
    return Image.fromarray(rgba, "RGBA")


def build(name, force=False):
    """Write the icons of a game (once: the `frames2` file says both frames are there; a folder from before the
    second frames is written again; Gen 1 / Gen 2: the `fronts` file says they are the front pics, a folder of the
    older party icons is written again; Gen 2-5: the `shiny` file says the shiny pictures are there, the `formpics`
    file the forms' pictures: `forms`, written alone into a folder from before them). Returns how many there are."""
    folder = ICONS / name
    gen = games.GAMES[name]["gen"]
    done = ((folder / "frames2").exists() and (gen > 2 or (folder / "fronts").exists())
            and (gen == 1 or (folder / SHINY_DONE).exists()))
    if done and not force:
        if gen > 1 and not (folder / FORMS_DONE).exists():
            forms(name, gen)
        return len([p for p in folder.glob("*.png") if not p.stem.endswith(("b", SHINY_SUFFIX))])
    nds = games.GAMES[name]["platform"] == "nds"
    if games.GAMES[name].get("blind") or nds and gen not in DS_ARCHIVES:
        return 0  # (Mystery Dungeon has no icons of this kind)
    rom = None
    if nds:
        pics = ds(name, gen)
    else:
        rom = games.rom_path(name).read_bytes()
        pics = (gen1 if gen == 1 else gen2 if gen == 2 else gen3)(name, rom)
        if gen <= 2:
            # the front pics, each species told apart; the party icon only where a front pic could not be read
            pics.update((gen1_fronts if gen == 1 else gen2_fronts)(name, rom))
    if not pics:
        return 0
    folder.mkdir(parents=True, exist_ok=True)
    for dex, (img, second) in pics.items():
        img.save(folder / f"{dex}.png")
        second.save(folder / f"{dex}b.png")
    try:
        shiny = shiny_pics(name, gen, rom, pics)
    except Exception:  # noqa: BLE001  (no shiny pictures: a shiny keeps the normal one)
        shiny = {}
    for dex, (img, second) in (shiny or {}).items():
        img.save(folder / f"{dex}{SHINY_SUFFIX}.png")
        second.save(folder / f"{dex}{SHINY_SUFFIX}b.png")
    (folder / "frames2").write_text("", encoding="utf-8")
    if gen <= 2:
        (folder / "fronts").write_text("", encoding="utf-8")
    if shiny is not None:   # (a generation whose module was missing is written again once it is there)
        (folder / SHINY_DONE).write_text("", encoding="utf-8")
    if gen > 1:
        forms(name, gen, rom)
    return len(pics)


def contact_sheet(name, out, cols=20, scale=3):
    """Every icon of a game on one picture (to check the extraction)."""
    files = sorted((p for p in (ICONS / name).glob("*.png") if not p.stem.endswith("b")), key=lambda p: int(p.stem))
    files = [f for first in files for f in (first, first.with_name(first.stem + "b.png")) if f.exists()]
    imgs = [Image.open(f) for f in files]
    w = max(i.width for i in imgs) * scale
    h = max(i.height for i in imgs) * scale
    sheet = Image.new("RGB", (cols * w, (len(imgs) + cols - 1) // cols * h), (40, 60, 90))
    for k, img in enumerate(imgs):
        img = img.resize((img.width * scale, img.height * scale), Image.NEAREST)
        sheet.paste(img, (k % cols * w, k // cols * h), img)
    sheet.save(out)

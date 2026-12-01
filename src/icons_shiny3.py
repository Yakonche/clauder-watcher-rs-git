"""Gen 3 shiny colours, read from the ROM (the party icons of Gen 3 have no shiny version).

`palettes(name)` -> {national dex: (normal, shiny)}: each species' battle palettes, 16 (r, g, b) each (index 0 the
background), to recolour a party icon in the species' shiny colours (what the window's cards use): recolour(icon,
normal, shiny, colour_use(name)[dex]) maps each icon colour to the nearest normal battle colour's shiny one.
`shiny_fronts(name)` -> {national dex: RGBA picture}: each species' battle front pic (first frame), drawn with its
shiny palette as the game draws a shiny foe, colour 0 transparent, cut to its drawn box.

The tables are found by their content, not by symbols (the French ROMs have no symbol file):
- the pic tables are {u32 pointer, u16 size 0x800, u16 tag = species} for every species (440 entries in the pret
  games: 412 species + the Unown letters), several of them: the front pics, the back pics (just before the palette
  table), Emerald's still front pics; Emerald's battle uses its animated front pics (2 frames stacked, 64x128),
  told apart by their size once decompressed;
- the palette tables are {u32 pointer, u16 tag, u16 pad}: tags = species for the normal one, species + 500
  (SPECIES_SHINY_TAG) for the shiny one;
- pics and palettes are GBA BIOS LZ77 (0x10, u24 size); a palette is 16 BGR555 colours, colour 0 transparent.
Internal species -> national dex: data/gen3/species.json, as icons.gen3.
"""
import json
import re
import struct

import numpy as np
from PIL import Image

import games
from icons import bgr555, tile_4bpp

ROM_BASE = 0x08000000
SPECIES = 412        # pret's NUM_SPECIES + the egg: the tables hold at least these entries
SHINY_TAG = 500      # SPECIES_SHINY_TAG of pokeruby / pokeemerald / pokefirered
PIC_SIZE = 0x800     # one 64x64 4bpp frame

# three consecutive entries (species 1-3) of a pic table / a palette table: a ROM pointer then the size and tag
_PIC_RE = re.compile(rb"(?s)(?=.{3}[\x08\x09]\x00\x08\x01\x00"
                     rb".{3}[\x08\x09]\x00\x08\x02\x00.{3}[\x08\x09]\x00\x08\x03\x00)")
_PAL_RE = re.compile(rb"(?s)(?=.{3}[\x08\x09]\x01\x00...{3}[\x08\x09]\x02\x00...{3}[\x08\x09]\x03\x00..)")


def lz77(rom, off, limit=0x4000):
    """GBA BIOS LZ77 (LZ77UnCompWram): 0x10, u24 size, then flag bytes (bit set = 2-byte back reference)."""
    head = struct.unpack_from("<I", rom, off)[0]
    size = head >> 8
    if head & 0xFF != 0x10 or not 0 < size <= limit:
        raise ValueError("not LZ77")
    out = bytearray()
    src = off + 4
    while len(out) < size:
        flags = rom[src]
        src += 1
        for bit in range(8):
            if len(out) >= size:
                break
            if flags & (0x80 >> bit):
                a, b = rom[src], rom[src + 1]
                src += 2
                n, back = (a >> 4) + 3, ((a & 15) << 8 | b) + 1
                if back > len(out):
                    raise ValueError("bad LZ77 reference")
                for _ in range(n):
                    out.append(out[-back])
            else:
                out.append(rom[src])
                src += 1
    return bytes(out[:size])


def _pointer(rom, at):
    p = struct.unpack_from("<I", rom, at)[0] - ROM_BASE
    return p if 0 <= p < len(rom) - 4 else None


def _run(rom, start, size_tag):
    """How many entries of a table at `start` follow the pattern (entry k: a pointer and size_tag(k) == (u16, u16)
    at +4); 0 when the first SPECIES do not."""
    k = 0
    while start + 8 * k + 8 <= len(rom) and k < 2000:
        a, b = struct.unpack_from("<HH", rom, start + 8 * k + 4)
        if _pointer(rom, start + 8 * k) is None or not size_tag(k, a, b):
            break
        k += 1
    return k if k >= SPECIES else 0


def find_palette_tables(rom):
    """(normal palette table, shiny palette table) file offsets; ValueError when not found."""
    pals = []
    for m in _PAL_RE.finditer(rom):
        start = m.start() - 8
        if start >= 0 and start % 4 == 0 and _run(rom, start, lambda k, tag, pad: tag == k):
            pals.append(start)
    shinies = []
    for m in re.finditer(rb"(?s)(?=.{3}[\x08\x09]" + struct.pack("<H", SHINY_TAG + 1) + rb")", rom):
        start = m.start() - 8
        if start >= 0 and start % 4 == 0 and _run(rom, start, lambda k, tag, pad: tag == SHINY_TAG + k):
            shinies.append(start)
    if not pals or not shinies:
        raise ValueError("palette tables not found")
    # (the shiny table follows the normal one in every pret game)
    shiny = shinies[0]
    return max((p for p in pals if p < shiny), default=pals[0]), shiny


def find_tables(rom):
    """(front pic table, normal palette table, shiny palette table) file offsets; ValueError when not found."""
    pal, shiny = find_palette_tables(rom)
    pics = []
    for m in _PIC_RE.finditer(rom):
        start = m.start() - 8
        if start >= 0 and start % 4 == 0:
            n = _run(rom, start, lambda k, size, tag: size == PIC_SIZE and tag == k)
            if n and start + 8 * n != pal:  # (the back pics end where the palettes start)
                pics.append(start)
    if not pics:
        raise ValueError("front pic table not found")

    def frames(table):
        # Emerald's battle front pics hold 2 frames (64x128); its still front pics and every pic of R/S/FR one
        try:
            return len(lz77(rom, _pointer(rom, table + 8))) // PIC_SIZE
        except (ValueError, IndexError, TypeError):
            return 0
    front = max(pics, key=lambda t: (frames(t), -t))
    return front, pal, shiny


def palette(rom, table, sid):
    raw = lz77(rom, _pointer(rom, table + 8 * sid), 0x200)
    if len(raw) < 32:
        raise ValueError("short palette")
    return [bgr555(struct.unpack_from("<H", raw, 2 * c)[0]) for c in range(16)]


def pic_indices(rom, table, sid):
    """64x64 colour numbers of a species' front pic (the first frame of Emerald's two)."""
    raw = lz77(rom, _pointer(rom, table + 8 * sid))
    if len(raw) < PIC_SIZE:
        raise ValueError("short pic")
    rows = [np.hstack([tile_4bpp(raw[32 * (8 * r + c):32 * (8 * r + c) + 32]) for c in range(8)]) for r in range(8)]
    return np.vstack(rows)


def picture(idx, colours):
    """RGBA picture, colour 0 transparent (as the GBA draws a sprite), cut to the drawn box."""
    pal = np.array([c[:3] + (255,) for c in colours], np.uint8)
    rgba = pal[idx]
    rgba[idx == 0] = (0, 0, 0, 0)
    ys, xs = np.nonzero(idx)
    if not len(ys):
        raise ValueError("empty pic")
    return Image.fromarray(rgba[ys.min():ys.max() + 1, xs.min():xs.max() + 1], "RGBA")


def _species_dex():
    """[(internal species, national dex)] of the first internal species of each dex 1-386 (Unown A, normal forms)."""
    species = json.loads((games.DATA / "gen3" / "species.json").read_text(encoding="utf-8"))
    out, seen = [], set()
    for sid in range(1, len(species)):
        dex = species[sid].get("national_dex_number")
        if dex and dex <= 386 and dex not in seen:
            seen.add(dex)
            out.append((sid, dex))
    return out


def fronts(rom, shiny=True):
    """{national dex: RGBA picture} of a Gen 3 ROM's bytes (shiny or normal palette)."""
    front, pal, shiny_pal = find_tables(rom)
    table = shiny_pal if shiny else pal
    out = {}
    for sid, dex in _species_dex():
        try:
            out[dex] = picture(pic_indices(rom, front, sid), palette(rom, table, sid))
        except (ValueError, IndexError, TypeError, struct.error):
            continue  # (a hack's broken entry: no picture for it)
    return out


def rom_palettes(rom):
    """{national dex: (normal, shiny)} of a Gen 3 ROM's bytes: 16 (r, g, b) each, index 0 the background."""
    pal, shiny = find_palette_tables(rom)
    out = {}
    for sid, dex in _species_dex():
        try:
            out[dex] = tuple([c[:3] for c in palette(rom, t, sid)] for t in (pal, shiny))
        except (ValueError, IndexError, TypeError, struct.error):
            continue  # (a hack's broken entry: no palette for it)
    return out


def palettes(name):
    """{national dex: (normal, shiny)}: each species' battle palettes (gMonPaletteTable / gMonShinyPaletteTable),
    two lists of 16 (r, g, b) tuples (index 0 = background); {} when the ROM is not understood (never raises)."""
    try:
        if not _gen3(name):
            return {}
        return rom_palettes(games.rom_path(name).read_bytes())
    except Exception:  # noqa: BLE001  (a ROM not understood: the cards keep the normal icon)
        return {}


def colour_use(name):
    """{national dex: 16 pixel counts}: how much of each species' front pic each palette colour covers (for
    icons.recolour's `use`: the Gen 3 icon palettes land body colours on small details otherwise); {} when the ROM is
    not understood (never raises)."""
    try:
        if not _gen3(name):
            return {}
        rom = games.rom_path(name).read_bytes()
        front = find_tables(rom)[0]
        out = {}
        for sid, dex in _species_dex():
            try:
                out[dex] = [int(v) for v in np.bincount(pic_indices(rom, front, sid).ravel(), minlength=16)[:16]]
            except (ValueError, IndexError, TypeError, struct.error):
                continue
        return out
    except Exception:  # noqa: BLE001
        return {}


def _gen3(name):
    g = games.GAMES.get(name)
    return bool(g) and g["gen"] == 3 and g["platform"] == "gba" and not g.get("blind")


def shiny_fronts(name):
    """{national dex: PIL RGBA Image}: each species' battle front pic (first frame) in its shiny palette, transparent
    background (palette colour 0), cut to its drawn box; {} when the ROM is not understood (never raises)."""
    try:
        if not _gen3(name):
            return {}
        return fronts(games.rom_path(name).read_bytes())
    except Exception:  # noqa: BLE001
        return {}

"""Gen 5 (Black / White, Black 2 / White 2) battle palettes, normal and shiny, to recolour a shiny Pokémon's party icon.

`palettes(name)` -> {national dex: (normal, shiny)}, two lists of 16 (r, g, b) each.

The pictures archive a/0/0/4 holds 20 files per species, species n at 20 * n (n = national dex up to 649, forms
after): 0-8 the front pic's pictures and cells, 9-17 the back pic's, 18 the normal palette, 19 the shiny one. A palette
is an RLCN (NCLR) file: 16 BGR555 colours from 0x28, colour 0 the background (transparent on screen, like every OBJ).
Checked against the battle screen: the foe's colours on Black 2's top screen are those of the normal palette.
"""
import struct

import games
import rom4

ARCHIVE = "a/0/0/4"
PER_SPECIES = 20
NORMAL, SHINY = 18, 19
LAST = 649


def _colours(d):
    """RLCN -> 16 (r, g, b), 5 bits widened to 8 like icons.bgr555."""
    if d[:4] != b"RLCN" or len(d) < 0x28 + 32:
        raise ValueError("not a palette")
    return [((v & 31) * 255 // 31, (v >> 5 & 31) * 255 // 31, (v >> 10 & 31) * 255 // 31)
            for v in struct.unpack_from("<16H", d, 0x28)]


def palettes(name):
    """{national dex: (normal, shiny)}: each species' battle palettes, two lists of 16 (r, g, b) tuples (index 0 =
    the background colour), as the game colours its front sprite normally and when shiny; {} when the ROM is not
    understood (never raises)."""
    try:
        rom = rom4.Rom(games.rom_path(name))
        try:
            files = rom4.narc(rom.file(ARCHIVE) or b"")
        finally:
            rom.f.close()
        if len(files) < PER_SPECIES * (LAST + 1):
            return {}
        out = {}
        for dex in range(1, LAST + 1):
            at = PER_SPECIES * dex
            try:
                out[dex] = (_colours(files[at + NORMAL]), _colours(files[at + SHINY]))
            except (ValueError, struct.error):
                continue
        # (another game's a/0/0/4 of the same size would not have palettes at these places)
        return out if len(out) > LAST // 2 else {}
    except Exception:       # (a ROM that is not what it claims: the cards keep their plain icons)
        return {}

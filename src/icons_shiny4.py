"""Gen 4 shiny pictures: each species' battle front pic in its shiny palette (party icons have no shiny version, so
the window shows a shiny Pokémon's front pic coloured as the game draws it in battle).

The pictures archive (D/P "poketool/pokegra/pokegra.narc", Platinum "poketool/pokegra/pl_pokegra.narc", HG/SS
"a/0/0/4") keeps 6 files per species, species 0 first (a placeholder): female back, male back, female front, male
front (RGCN, 160x80 = two 80x80 frames side by side, 4bpp, not tiled: one byte = two pixels of a row, low nibble on
the left), then the normal and the shiny palette (RLCN, 16 colours, colour 0 = the background). A species without a
female look keeps an empty female file (all colour 0); a species with only a female file is drawn from it.

The pixel data is encrypted, 16 bits at a time, with the game's random number generator (seed * 0x41C64E6D + 0x6073,
the low 16 bits xored in): D/P seed it with the data's last word and decrypt from the end, Platinum and HG/SS with
its first word from the start. Which one an archive uses is not written anywhere, so both are tried and the one whose
picture has the most background (colour 0) is kept: the wrong one gives noise (checked: about 45 % zeros against 7 %
for Charizard).
"""
import struct

import numpy as np
from PIL import Image

import games
import icons   # (its _outside, bgr555; icons imports this module only inside a function: no import loop)
import rom4

ARCHIVES = ("poketool/pokegra/pl_pokegra.narc", "poketool/pokegra/pokegra.narc", "a/0/0/4")   # Pt (first: its ROM
# also keeps the D/P archive), D/P, HG/SS
PER_SPECIES = 6
FEMALE_FRONT, MALE_FRONT, SHINY = 2, 3, 5
LAST = 493
FRAME = 80
MULT, ADD = 0x41C64E6D, 0x6073


def _keystream(n):
    """(a, c) such that the i-th seed is a[i] * first seed + c[i] (mod 2**32): the generator jumped i steps, so a whole
    picture is decrypted by numpy at once instead of 3200 Python steps."""
    a, c = np.empty(n, np.uint64), np.empty(n, np.uint64)
    x, y = 1, 0
    for i in range(n):
        a[i], c[i] = x, y
        x, y = (x * MULT) & 0xFFFFFFFF, (y * MULT + ADD) & 0xFFFFFFFF
    return a, c


def _decrypt(words, a, c, backward):
    """The plain 16-bit words of an encrypted picture."""
    w = words[::-1] if backward else words
    seed = np.uint64(int(w[0]))
    key = ((a * seed + c) & np.uint64(0xFFFF)).astype(np.uint16)
    out = w ^ key
    return out[::-1] if backward else out


def _pixels(words):
    """160x80 colour numbers of a linear 4bpp picture."""
    b = np.ascontiguousarray(words).astype("<u2").view(np.uint8).reshape(FRAME, FRAME)
    idx = np.empty((FRAME, 2 * FRAME), np.uint8)
    idx[:, 0::2] = b & 15
    idx[:, 1::2] = b >> 4
    return idx


def _picture(f, a, c):
    """The first 80x80 frame of a front pic file (colour numbers), None when it is not a readable picture."""
    if len(f) < 0x30 or f[:4] != b"RGCN":
        return None
    height, width, depth = struct.unpack_from("<HHI", f, 0x18)
    size, at = struct.unpack_from("<II", f, 0x28)
    at += 0x18                                  # (counted from the CHAR section's own 8-byte header: data at 0x30)
    if (height, width, depth) != (FRAME // 8, 2 * FRAME // 8, 3) or size < FRAME * FRAME or len(f) < at + FRAME * FRAME:
        return None
    words = np.frombuffer(f, "<u2", FRAME * FRAME // 2, at)
    best = max((_pixels(_decrypt(words, a, c, back)) for back in (False, True)), key=lambda idx: (idx == 0).sum())
    return best[:, :FRAME]


def _palette(f):
    if len(f) < 0x28 + 32 or f[:4] != b"RLCN":
        return None
    return [struct.unpack_from("<H", f, 0x28 + 2 * k)[0] for k in range(16)]


def _rgba(idx, pal):
    """RGBA picture cut to its drawn box, the background (colour 0 reached from the edge) transparent; None when
    nothing is drawn."""
    colours = np.array([icons.bgr555(v) for v in pal], np.uint8)
    rgba = colours[idx]
    rgba[icons._outside(idx)] = 0   # (colour 0 inside the drawing, the shine of an eye, stays opaque)
    ys, xs = np.nonzero(rgba[:, :, 3])
    if not len(ys):
        return None
    return Image.fromarray(rgba[ys.min():ys.max() + 1, xs.min():xs.max() + 1], "RGBA")


def fronts(name, shiny=True):
    """{national dex: PIL RGBA Image} of the front pics in the shiny (or normal) palette; raises when unreadable."""
    rom = rom4.Rom(games.rom_path(name))
    try:
        files = next((f for f in (rom4.narc(rom.file(p) or b"") for p in ARCHIVES) if f), [])
    finally:
        rom.f.close()
    if len(files) < PER_SPECIES * (LAST + 1):
        return {}
    a, c = _keystream(FRAME * FRAME // 2)
    out = {}
    for dex in range(1, LAST + 1):
        base = PER_SPECIES * dex
        pal = _palette(files[base + (SHINY if shiny else SHINY - 1)])
        if pal is None:
            continue
        for k in (MALE_FRONT, FEMALE_FRONT):
            idx = _picture(files[base + k], a, c)
            if idx is not None and idx.any():
                img = _rgba(idx, pal)
                if img is not None:
                    out[dex] = img
                break
    return out


def palettes(name):
    """{national dex: (normal, shiny)}: each species' battle palettes, two lists of 16 (r, g, b) (index 0 = the
    background), as the game colours it normally and when shiny; {} when the ROM is not understood (never raises).
    The window's cards recolour the party icon with them (icons.recolour)."""
    try:
        rom = rom4.Rom(games.rom_path(name))
        try:
            files = next((f for f in (rom4.narc(rom.file(p) or b"") for p in ARCHIVES) if f), [])
        finally:
            rom.f.close()
        out = {}
        for dex in range(1, LAST + 1) if len(files) >= PER_SPECIES * (LAST + 1) else ():
            normal, shiny = (_palette(files[PER_SPECIES * dex + k]) for k in (SHINY - 1, SHINY))
            if normal and shiny:
                out[dex] = tuple([icons.bgr555(v)[:3] for v in pal] for pal in (normal, shiny))
        return out
    except Exception:  # noqa: BLE001  (a ROM not understood: no shiny pictures)
        return {}


def shiny_fronts(name):
    """{national dex: PIL RGBA Image}: each species' battle front pic (first frame, the male / default one) in its
    shiny palette, transparent background (palette colour 0), cut to its drawn box; {} when the ROM is not
    understood (never raises)."""
    try:
        return fronts(name, shiny=True)
    except Exception:
        return {}

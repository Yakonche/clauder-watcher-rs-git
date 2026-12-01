"""Reading game state from RAM/ROM, for every supported game (see games.py).

All addresses come from pret's symbol files, so one reader per generation serves several ROMs:
Gen1Reader for Red/Blue/Yellow (US), Gen2Reader for Crystal (US 1.1).

The code lives in ram_base.py (charsets, helpers, Reader), ram_gen1.py (Gen1Reader) and ram_gen2.py (Gen2Reader);
this module re-exports their names and keeps the Pokédex entries and reader().
"""
import zlib  # noqa: F401  (re-exported, as before the split)
from collections import deque  # noqa: F401

import numpy as np  # noqa: F401

import games
import mapart  # noqa: F401
from ram_base import (  # noqa: F401  (re-exported: other modules use ram.X)
    CHARMAPS, CHARS, FACING_NAMES, HEAD_FRAMES, HEAD_ROWS, JOHTO_BADGES, KANTO_BADGES, STATUS_BITS, TYPES, Reader,
    _charsets, _hira_context, _is_kana, _window_palette, ball_state, cgb_rgb, charset, exp_for, has_text, head_png,
    overworld_frame, species_name, status_text, text_of, window_palette)
from ram_gen1 import Gen1Reader
from ram_gen2 import Gen2Reader


# --- the Pokédex's entries (pokedex.py's dex.json: the window's bubble) ----------------------------------------------
# What the game's entry page shows (ShowPokedexData in Gen 1, DisplayDexEntry in Gen 2): the category is written for
# a species only seen (before the "owned" test), height, weight and the text only once it is caught (the seen page
# writes ?′??″ / ???m and no text); no types. Seen in the emulator: Red, Rouge, Green, Gold, Cristal.
DEX_SHOW = {"seen": ["category"], "caught": ["category", "height", "weight", "text"]}
DEX_BREAKS = (0x49, 0x4E, 0x4F, 0x51, 0x55)   # page, next, line, paragraph, cont: a line ends there
# a hyphen at a line's end that belongs to the words (lang.tidy would join "bluish-" / "white", "lui-" / "même"): the
# compounds the Gen 1 / 2 texts cut there, a number before it ("10000-volt"), a dash ("learns--")
DEX_KEEP_HYPHEN = (r"(?<=[\d-])-\n|-\n(?=(?:like|colou?red|white|blue|black|pitched|filled|hearted|headed|moving|"
                   r"bending|smelling|patterned|cupped|developed|than|evolved|même|être|seconde)\b)")
_dex_cache = {}


def _dex_tidy(text):
    """A Pokédex text on one line: lang.tidy, the hyphens of DEX_KEEP_HYPHEN kept."""
    import re

    import lang
    return lang.tidy(re.sub(DEX_KEEP_HYPHEN, "-", text), narrow=True)


def _dex_text(rom, a, chars, jp):
    """A Pokédex text from `a` to its end (0x50, or Gen 1's 0x5F that writes the closing "."), lines and pages as
    line ends; None when no end comes (not a text)."""
    out = []
    for k, b in enumerate(rom[a:a + 300]):
        if b in (0x50, 0x5F):
            text = "".join(out) + ("." if b == 0x5F else "")
            return _hira_context(text) if jp else text
        if b == 0x00 and not k:   # (Gen 1's text_far texts open with TX_START)
            continue
        out.append("\n" if b in DEX_BREAKS else ("ポケモン" if jp and b == 0x54 else chars.get(b, "?")))
    return None


def _dex_size(feet_in, lb10):
    """(decimetres, hectograms, imperial) from an English ROM's inches and pounds x 10."""
    return round(feet_in * 0.254), round(lb10 * 0.45359237), [feet_in, lb10]


def _dex_gen1(name, rom, chars, jp, imperial):
    """Gen 1: PokedexEntryPointers (bank 0x10, one pointer per internal species index): the category (0x50-ended),
    English feet, inches (a byte each) and pounds x 10 (u16), French / Japanese decimetres (a byte) and hectograms
    (u16), then the text: text_far (0x17, address, bank) in the Western ROMs, written there in Japanese Green."""
    ptrs, order = games.rom_offset(name, "PokedexEntryPointers"), games.rom_offset(name, "PokedexOrder")
    index = {}
    for idx in range(1, 191):
        index.setdefault(rom[order + idx - 1], idx)
    out = {}
    for n in range(1, 152):
        p = rom[ptrs + 2 * (index[n] - 1)] | rom[ptrs + 2 * (index[n] - 1) + 1] << 8
        a = ptrs - ptrs % 0x4000 + p - 0x4000
        end = rom.index(0x50, a, a + 12)
        e = {"category": _dex_text(rom, a, chars, jp)}
        a = end + 1
        if imperial:
            e["height"], e["weight"], e["imperial"] = _dex_size(rom[a] * 12 + rom[a + 1], rom[a + 2] | rom[a + 3] << 8)
            a += 4
        else:
            e["height"], e["weight"] = rom[a], rom[a + 1] | rom[a + 2] << 8
            a += 3
        if rom[a] == 0x17:
            a = rom[a + 3] * 0x4000 + (rom[a + 1] | rom[a + 2] << 8) - 0x4000
        e["text"] = _dex_tidy(_dex_text(rom, a, chars, jp))
        out[n] = e
    return out


def _dex_gen2(name, rom, chars, imperial):
    """Gen 2: PokedexDataPointerTable (u16 per species, by national number); the entry's bank comes from
    GetDexEntryPointer's code: Gold / Silver add (number - 1) >> 6 to a first bank (`add $68`), Crystal takes it from
    a 4-byte table (`ld hl, .PokedexEntryBanks`). The entry: the category (0x50-ended), English height (feet x 100 +
    inches) and pounds x 10 (u16 each), French decimetres (a byte) and hectograms (u16), then two pages, each
    0x50-ended, lines parted by 0x4E. The French ROMs' ported symbols have both labels; the sizes' length is read from
    GetDexEntryPagePointer (its `inc hl` after the category's loop: 4 English, 3 French), not guessed."""
    import re
    table, fn = games.rom_offset(name, "PokedexDataPointerTable"), games.rom_offset(name, "GetDexEntryPointer")
    code = bytes(rom[fn:table])
    m = re.search(rb"\x07\x07\xe6\x03(?:\xc6(.)|\x21(..))", code, re.S)
    if m.group(1):
        banks = [m.group(1)[0] + k for k in range(4)]
    else:
        at = fn - fn % 0x4000 + (m.group(2)[0] | m.group(2)[1] << 8) - 0x4000
        banks = list(rom[at:at + 4])
    skip = len(re.search(rb"\xfe\x50\x20\xf7(\x23+)\x0d", code).group(1))
    if skip != (4 if imperial else 3):
        return None
    out = {}
    for n in range(1, 252):
        p = rom[table + 2 * (n - 1)] | rom[table + 2 * (n - 1) + 1] << 8
        a = banks[(n - 1) >> 6] * 0x4000 + p - 0x4000
        end = rom.index(0x50, a, a + 14)
        e = {"category": _dex_text(rom, a, chars, False)}
        a = end + 1
        if imperial:
            h = rom[a] | rom[a + 1] << 8
            e["height"], e["weight"], e["imperial"] = _dex_size(h // 100 * 12 + h % 100, rom[a + 2] | rom[a + 3] << 8)
        else:
            e["height"], e["weight"] = rom[a], rom[a + 1] | rom[a + 2] << 8
        a += skip
        first = _dex_text(rom, a, chars, False)
        second = _dex_text(rom, rom.index(0x50, a) + 1, chars, False)
        # (a word may be cut across the two pages: "emmaga-" / "sinée")
        e["text"] = _dex_tidy(first + "\n" + second)
        out[n] = e
    return out


def dex_entries(name):
    """The game's Pokédex entries, read from its ROM (pokedex.py's module text has the form): {"lang", "show",
    "entries": {national number: {"category", "height" (dm), "weight" (hg)(, "imperial": [inches, pounds x 10] in
    the English ROMs), "text"}}}. Cached; None when the ROM is not understood (never raises)."""
    if name in _dex_cache:
        return _dex_cache[name]
    try:
        g = games.GAMES[name]
        rom = games.rom_path(name).read_bytes()
        chars, jp, imperial = charset(name), g["lang"] == "J", g["lang"] == "E"
        entries = (_dex_gen1(name, rom, chars, jp, imperial) if g["gen"] == 1 else
                   _dex_gen2(name, rom, chars, imperial))
        bad = not entries or any(not e["category"] or not e["text"] or not 0 < e["height"] < 300
                                 or not 0 < e["weight"] < 10000 for e in entries.values())
        out = None if bad else {"lang": g["lang"], "show": DEX_SHOW, "entries": entries}
    except Exception:  # noqa: BLE001  (a ROM not understood: no entries, the tab without its bubble's text)
        out = None
    _dex_cache[name] = out
    return out


def reader(name, pyboy):
    return (Gen1Reader if games.GAMES[name]["gen"] == 1 else Gen2Reader)(name, pyboy)

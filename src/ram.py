"""Reading game state from RAM/ROM, for every supported game (see games.py).

All addresses come from pret's symbol files, so one reader per generation serves several ROMs:
Gen1Reader for Red/Blue/Yellow (US), Gen2Reader for Crystal (US 1.1).

The code lives in ram_base.py (charsets, helpers, Reader), ram_gen1.py (Gen1Reader) and ram_gen2.py (Gen2Reader);
this module re-exports their names and keeps the Pokédex entries and reader().
"""
import re
import zlib  # noqa: F401  (re-exported, as before the split)
from collections import deque  # noqa: F401

import numpy as np  # noqa: F401

import games
import mapart  # noqa: F401
import units
from ram_base import (  # noqa: F401  (re-exported: other modules use ram.X)
    CHARMAPS, CHARS, DEX_END, DEX_LINE_BREAKS, FACING_NAMES, HEAD_FRAMES, HEAD_ROWS, JOHTO_BADGES, KANTO_BADGES, POKE,
    STATUS_BITS, TX_END, TX_FAR, TX_START, TYPES, Reader, _charsets, _hira_context, _is_kana, _window_palette,
    ball_state, cgb_rgb, charset, exp_for, has_text, head_png, overworld_frame, species_name, status_text, text_of,
    window_palette)
from ram_gen1 import Gen1Reader
from ram_gen2 import Gen2Reader


# --- the Pokédex's entries (pokedex.py's dex.json: the window's bubble) ----------------------------------------------
# What the game's entry page shows (ShowPokedexData in Gen 1, DisplayDexEntry in Gen 2): the category is written for
# a species only seen (before the "owned" test), height, weight and the text only once it is caught (the seen page
# writes ?′??″ / ???m and no text); no types. Seen in the emulator: Red, Rouge, Green, Gold, Cristal.
DEX_SHOW = {"seen": ["category"], "caught": ["category", "height", "weight", "text"]}
# Bounds of the reads, not the games' numbers: a pointer that does not lead to what is expected stops there (no
# TX_END within them: `rom.index` raises, `_dex_text` gives None) instead of reading on through the bank.
CATEGORY_MAX = {1: 12, 2: 14}   # bytes to a category's TX_END (one word: "SEED", "GRAINE", "FLAMME")
DEX_TEXT_MAX = 300              # bytes to a Pokédex text's end (Gen 2's two pages of 3 lines of 18 letters: ~120)
GEN1_INTERNAL_INDEXES = 190     # Gen 1 numbers its species in its own order, 1-190 (pokered NUM_POKEMON_INDEXES,
                                # MissingNo. slots included); PokedexOrder gives the national number of each
GEN2_DEX_ENTRIES_PER_BANK = 64  # Gen 2 splits the entries over 4 banks of 64 species (GetDexEntryPointer: rlca, rlca,
                                # and %11 = (number - 1) >> 6, the bank's index)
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
    """A Pokédex text from `a` to its end (TX_END, or Gen 1's DEX_END that writes the closing "."), its line and page
    codes (DEX_LINE_BREAKS) as line ends; None when no end comes within DEX_TEXT_MAX bytes (not a text)."""
    out = []
    for k, b in enumerate(rom[a:a + DEX_TEXT_MAX]):
        if b in (TX_END, DEX_END):
            text = "".join(out) + ("." if b == DEX_END else "")
            return _hira_context(text) if jp else text
        if b == TX_START and not k:   # (Gen 1's text_far targets open with TX_START)
            continue
        out.append("\n" if b in DEX_LINE_BREAKS else ("ポケモン" if jp and b == POKE else chars.get(b, "?")))
    return None


def _u16(rom, at):
    """The little-endian word at `at` (the Game Boy's `dw`)."""
    return rom[at] | rom[at + 1] << 8


def _dex_gen1(name, rom, chars, jp, imperial):
    """Gen 1 (pokered data/pokemon/dex_entries.asm): PokedexEntryPointers, one pointer per internal species index into
    the table's own bank. An entry: the category, ended by TX_END; the size: English `db feet, inches` and `dw pounds
    x 10`, French / Japanese `db decimetres` and `dw hectograms`; then the text: a `text_far` (TX_FAR, address,
    bank) in the Western ROMs, the text itself in Japanese Green."""
    ptrs, order = games.rom_offset(name, "PokedexEntryPointers"), games.rom_offset(name, "PokedexOrder")
    index = {}   # national number -> internal index (PokedexOrder: the national number of each internal index)
    for idx in range(1, GEN1_INTERNAL_INDEXES + 1):
        index.setdefault(rom[order + idx - 1], idx)
    out = {}
    for n in range(1, games.NATIONAL_DEX[1] + 1):
        a = games.gb_rom_offset(games.gb_bank_of(ptrs), _u16(rom, ptrs + 2 * (index[n] - 1)))
        end = rom.index(TX_END, a, a + CATEGORY_MAX[1])
        e = {"category": _dex_text(rom, a, chars, jp)}
        a = end + 1
        if imperial:   # db feet, inches; dw pounds x 10
            e.update(units.size(inches=rom[a] * units.INCHES_PER_FOOT + rom[a + 1], lb10=_u16(rom, a + 2)))
            a += 4
        else:          # db decimetres; dw hectograms
            e.update(units.size(dm=rom[a], hg=_u16(rom, a + 1)))
            a += 3
        if rom[a] == TX_FAR:   # text_far: the address (dw), then the bank (db)
            a = games.gb_rom_offset(rom[a + 3], _u16(rom, a + 1))
        e["text"] = _dex_tidy(_dex_text(rom, a, chars, jp))
        out[n] = e
    return out


# GetDexEntryPointer (pokecrystal engine/pokedex/pokedex_2.asm), from the entry's pointer to its bank: the bank index
# is the top 2 bits of (number - 1), then Gold / Silver add the first bank, Crystal reads it from a table of 4 banks.
# The code's bytes, as the CPU reads them (SM83 opcodes):
GEN2_ENTRY_BANK_CODE = re.compile(rb"""
    \x07              # rlca              ; a = number - 1, rotated left: its bit 7 into bit 0
    \x07              # rlca              ; and bit 6 into bit 0: the top 2 bits now at the bottom
    \xe6 \x03         # and %11           ; maskbits NUM_DEX_ENTRY_BANKS: a = (number - 1) >> 6, 0 to 3
    (?:
        \xc6 (.)      # add BANK(...)     ; Gold / Silver: + the first entries' bank             -> group 1
      | \x21 (..)     # ld hl, .PokedexEntryBanks ; Crystal: a table of the 4 banks (its address) -> group 2
    )""", re.S | re.X)
# GetDexEntryPagePointer: past the category (a loop to its TX_END), then past the size: as many `inc hl` as the size
# has bytes, 4 in the English ROMs (dw feet x 100 + inches, dw pounds x 10), 3 in the French ones (db decimetres, dw
# hectograms). Read from the code, not guessed from the language:
GEN2_SKIP_SIZE_CODE = re.compile(rb"""
    \xfe \x50         # cp "@"            ; the byte just read: the category's TX_END?
    \x20 \xf7         # jr nz, .loop      ; not yet: back 9 bytes, read the next one
    (\x23+)           # inc hl  (x N)     ; rept N: past the N bytes of the size              -> group 1
    \x0d              # dec c             ; then the page wanted: 1 the first, 2 the second
    """, re.X)


def _dex_gen2(name, rom, chars, imperial):
    """Gen 2 (pokecrystal data/pokemon/dex_entries.asm): PokedexDataPointerTable, a u16 per species by national
    number; its bank from GetDexEntryPointer's code (GEN2_ENTRY_BANK_CODE). An entry: the category, ended by TX_END;
    the size (GEN2_SKIP_SIZE_CODE: its length); two pages, each ended by TX_END, their lines parted by NEXT. The
    French ROMs' ported symbols have both labels."""
    table, fn = games.rom_offset(name, "PokedexDataPointerTable"), games.rom_offset(name, "GetDexEntryPointer")
    code = bytes(rom[fn:table])
    m = GEN2_ENTRY_BANK_CODE.search(code)
    if m.group(1):   # add BANK(...): 4 banks in a row
        banks = [m.group(1)[0] + k for k in range(4)]
    else:            # ld hl, .PokedexEntryBanks: the table is in GetDexEntryPointer's own bank
        at = games.gb_rom_offset(games.gb_bank_of(fn), m.group(2)[0] | m.group(2)[1] << 8)
        banks = list(rom[at:at + 4])
    skip = len(GEN2_SKIP_SIZE_CODE.search(code).group(1))
    if skip != (4 if imperial else 3):
        return None
    out = {}
    for n in range(1, games.NATIONAL_DEX[2] + 1):
        bank = banks[(n - 1) // GEN2_DEX_ENTRIES_PER_BANK]
        a = games.gb_rom_offset(bank, _u16(rom, table + 2 * (n - 1)))
        end = rom.index(TX_END, a, a + CATEGORY_MAX[2])
        e = {"category": _dex_text(rom, a, chars, False)}
        a = end + 1
        if imperial:   # dw feet x 100 + inches; dw pounds x 10
            feet, inches = divmod(_u16(rom, a), 100)
            e.update(units.size(inches=feet * units.INCHES_PER_FOOT + inches, lb10=_u16(rom, a + 2)))
        else:          # db decimetres; dw hectograms
            e.update(units.size(dm=rom[a], hg=_u16(rom, a + 1)))
        a += skip
        first = _dex_text(rom, a, chars, False)
        second = _dex_text(rom, rom.index(TX_END, a) + 1, chars, False)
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

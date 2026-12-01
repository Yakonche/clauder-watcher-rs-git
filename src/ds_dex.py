"""The Pokédex's pages of the DS games (`dex_pages`, Gen 4's `dex_entries`). Split out of ram4.py, which
re-exports it."""
import numpy as np

import games
import lang
import rom4
from ds_boxes import personal_files
from ds_layouts import PERSONAL


# --- the Pokédex's pages (pokedex.py's dex.json: the window's bubble) ---------------------------------------------
# The text archive's files of a species' page in the game's own language, by the game's code (3 letters):
# descriptions, heights, weights, categories (index = national number; found in the French and English ROMs). A ROM
# holds both versions' descriptions: D/P 615 Diamond, 616 Pearl; Platinum Diamond's (698), Pearl's, the five
# languages of its Pokédex's language option, then its own (706); HG/SS 803 HeartGold, 804 SoulSilver; B/W 235 White,
# 236 Black (TRAP: the second one is Black's, seen in the French Black); Black 2 / White 2 one set for both (442; 443
# is blank). The other languages' words follow the categories' file (Platinum, HG/SS, Gen 5). Heights and weights
# are written as the page shows them ("0,7 m", "6,9 kg"; the English ROMs
# "2’04”", "15.2 lbs.", Gen 5 "2'04\""); their numbers (decimetres, hectograms) are in the Pokédex's data in Gen 4
# (zukan_data.narc / a/0/7/4: file 0 heights, file 1 weights, u32 per species) and the base stats in Gen 5 (u16
# +0x24, +0x26). Platinum and HG/SS give Giratina's Origin Forme there and in the first file of heights and
# weights (the next file has the Altered Forme's), D/P and Gen 5 its Altered Forme.
DEX_FILES = {"ADA": (615, 620, 619, 621), "APA": (616, 620, 619, 621), "CPU": (706, 709, 707, 711),
             "IPK": (803, 814, 812, 816), "IPG": (804, 814, 812, 816),
             "IRB": (236, 245, 268, 260), "IRA": (235, 245, 268, 260),
             "IRE": (442, 451, 471, 464), "IRD": (442, 451, 471, 464)}
# What a species' page shows (number and name always): checked in the French Platinum, Diamond, HeartGold (the
# Pokédex's flags written in RAM), Black and Black 2 (a save's own), the page opened: a species only seen shows
# "Pokémon ?????", "???,? m", "???,? kg", no type and no description; a caught one its category, types, height,
# weight and text.
DEX_SHOW = {"seen": [], "caught": ["category", "height", "weight", "types", "text"]}
DEX_CHECK = {"category": ("seed pokémon", "pokémon graine"), "height": ("2’04”", "2'04\"", "0,7 m"),
             "weight": ("15.2 lbs.", "6,9 kg")}   # Bulbasaur's: the files are the ones said
_dex = {}


def dex_category(s):
    """The category's word alone: "Pokémon Graine" / "Seed Pokémon" -> "Graine" / "Seed"."""
    import re
    return " ".join(re.sub(r"(?i)\bpok[ée]mon\b", " ", s or "").split())


def dex_imperial(height, weight):
    """[total inches, pounds x 10] from an English page's "2’04”" and "15.2 lbs."; None for metric ones."""
    import re
    h = re.fullmatch(r"\s*(\d+)['’](\d+)[\"”]\s*", height or "")
    w = re.fullmatch(r"\s*(\d+)\.(\d) lbs\.\s*", weight or "")
    return [int(h[1]) * 12 + int(h[2]), int(w[1]) * 10 + int(w[2])] if h and w else None


def dex_pages(name, files, read, size, sizes, types):
    """`dex_entries` of a DS game (see pokedex.py) from its text files (`read`: the generation's `strings`), the
    heights and weights [(dm, hg)] and the types [names] by species; None when the files are not the expected ones."""
    nums = DEX_FILES.get(games.GAMES[name]["header"][:3])
    if not nums or max(nums) >= len(files) or len(sizes) <= size:
        return None
    texts, heights, weights, cats = (read(files[k]) for k in nums)
    if min(len(texts), len(heights), len(weights), len(cats)) <= size:
        return None
    for key, got in (("category", cats), ("height", heights), ("weight", weights)):
        if got[1].strip().lower() not in DEX_CHECK[key]:
            return None
    entries = {}
    for n in range(1, size + 1):
        e = {"category": dex_category(cats[n]), "height": int(sizes[n][0]), "weight": int(sizes[n][1]),
             "text": lang.tidy(texts[n])}
        if n < len(types) and types[n]:
            e["types"] = types[n]
        imperial = dex_imperial(heights[n], weights[n])
        if imperial:
            e["imperial"] = imperial
        entries[n] = e
    return {"lang": games.GAMES[name].get("lang") or "E", "show": DEX_SHOW, "entries": entries}


def dex_entries(name):
    """The Pokédex's page of each species (pokedex.py's `dex_entries`): D/P/Pt, HG/SS; None when not readable."""
    if name not in _dex:
        import balls
        got = None
        try:
            if games.GAMES[name].get("header", "")[:3] not in DEX_FILES:   # (not a game of this table: not opened)
                raise KeyError(name)
            rom = rom4.Rom(games.rom_path(name))
            try:
                data = next((d for d in (rom.file(p) for p in rom4.ARCHIVES) if d), None)
                hgss = games.GAMES[name]["header"][:3] in ("IPK", "IPG")
                zk = rom4.narc(rom.file("a/0/7/4" if hgss else "application/zukanlist/zkn_data/zukan_data.narc") or b"")
            finally:
                rom.f.close()
            got = dex_read(name, data, zk, balls)
        except Exception:  # noqa: BLE001  (a ROM not understood: no pages, never an error for the book)
            got = None
        _dex[name] = got
    return _dex[name]


def dex_read(name, data, zk, balls):
    """dex_entries' pages from the ROM's text archive (data) and the Pokédex's heights / weights (zk: its files);
    None when they are not there or do not look right (Bulbasaur's 0,7 m and 6,9 kg)."""
    if not (data and len(zk) > 1 and len(zk[0]) >= 4 * 494 and len(zk[1]) >= 4 * 494):
        return None
    hs, ws = np.frombuffer(zk[0], "<u4", 494), np.frombuffer(zk[1], "<u4", 494)
    if (hs[1], ws[1]) != (7, 69):   # (Bulbasaur: 0,7 m, 6,9 kg)
        return None
    types = [[balls.TYPES4[t] for t in dict.fromkeys(PERSONAL[4].get(f, "types"))
              if t < len(balls.TYPES4)]
             if len(f) > 8 else [] for f in personal_files(name)]
    return dex_pages(name, rom4.narc(data), rom4.strings, 493, list(zip(hs, ws)), types)

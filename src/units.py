"""A Pokémon's size (height and weight): one format for every game, made when its ROM is read.

How the games keep a species' size:
- metric, decimetres and hectograms (0.1 m, 0.1 kg): every Gen 3-5 game whatever its language (pret pokeemerald
  gPokedexEntries[].height / .weight; the DS games' Pokédex and base data), and the French and Japanese Gen 1-2 ROMs;
- imperial, inches and tenths of a pound: the English Gen 1-2 ROMs only (pret pokered data/pokemon/dex_entries.asm:
  `db 2, 4` = 2'04", `dw 150` = 15.0 lbs; pokecrystal: one word, feet x 100 + inches, then the pounds).

Each reader gives what its ROM has to `size()`, once, and keeps the dict it returns:
    {"height": decimetres, "weight": hectograms, "imperial": [inches, tenths of a pound], "own": [...]}
Both pairs are always there; "own" names the pair(s) the game itself gives ("metric", "imperial"): the other one is
worked out here:
- imperial from metric (`imperial_of`): as the English Gen 3 games print it (pret pokeemerald src/pokedex.c,
  ConvertMonHeightToString / ConvertMonWeightToString): integer maths, 1 inch = 0.254 dm, 1 lb = 4.536 hg (the
  game's rounded factor), each rounded half up to the unit shown. A DS English Pokédex page's own text ("2’04”",
  "15.2 lbs.") wins over it: that is what the game shows.
- metric from imperial (`metric_of`): exact factors (1 in = 0.254 dm, 1 lb = 4.5359237 hg), rounded half up to
  whole decimetres and hectograms.
The window (watcher/src/dex.rs) only writes these numbers out: it converts nothing.
"""
import re
from fractions import Fraction

DM_PER_INCH = Fraction(254, 1000)            # 1 inch = 2.54 cm = 0.254 dm, exactly
HG_PER_POUND = Fraction(45359237, 10000000)  # 1 lb = 0.45359237 kg = 4.5359237 hg, exactly
GAME_HG_PER_POUND = Fraction(4536, 1000)     # the Gen 3 games' own factor (ConvertMonWeightToString: / 4536)
INCHES_PER_FOOT = 12


def round_half_up(x):
    """x (a Fraction or an int, not negative) to the nearest whole number, .5 going up (Python's round() goes to the
    even one: round(2.5) == 2)."""
    return int((Fraction(x) * 2 + 1) // 2)


def metric_of(inches, lb10):
    """(decimetres, hectograms) of an English Gen 1-2 ROM's inches and tenths of a pound."""
    return round_half_up(inches * DM_PER_INCH), round_half_up(Fraction(lb10, 10) * HG_PER_POUND)


def imperial_of(dm, hg):
    """[inches, tenths of a pound] as the English Gen 3 games write a size kept in decimetres and hectograms (pret
    ConvertMonHeightToString: `height * 10000 / 254`, tenths of an inch floored, then + 10 when the last digit is 5 or
    more and / 10: rounded half up to the inch; ConvertMonWeightToString: `weight * 100000 / 4536`, hundredths of a
    pound floored, rounded half up to the tenth the same way). Exact fractions: the same integers as the game's."""
    tenths_of_inch = dm * 10 / DM_PER_INCH // 1
    hundredths_of_lb = hg * 100 / GAME_HG_PER_POUND // 1
    return [round_half_up(Fraction(tenths_of_inch, 10)), round_half_up(Fraction(hundredths_of_lb, 10))]


def size(dm=None, hg=None, inches=None, lb10=None, shown=None):
    """The one size dict (see the module's text) from a ROM's metric pair (`dm`, `hg`) or imperial pair (`inches`,
    `lb10`); `shown`: [inches, lb10] read from the game's own English page text (DS), kept as the imperial pair."""
    if inches is not None:
        dm, hg = metric_of(inches, lb10)
        return {"height": dm, "weight": hg, "imperial": [inches, lb10], "own": ["imperial"]}
    own = ["metric", "imperial"] if shown else ["metric"]
    return {"height": dm, "weight": hg, "imperial": list(shown) if shown else imperial_of(dm, hg), "own": own}


def imperial_text(inches, lb10):
    """("2'04\"", "15.2 lbs."): a size in English, as the games' Pokédex page writes it."""
    return f"{inches // INCHES_PER_FOOT}'{inches % INCHES_PER_FOOT:02d}\"", f"{lb10 // 10}.{lb10 % 10} lbs."


def metric_text(dm, hg):
    """("0,7 m", "6,9 kg"): a size in French, as the games' Pokédex page writes it."""
    return f"{dm // 10},{dm % 10} m", f"{hg // 10},{hg % 10} kg"


def imperial_from_page(height, weight):
    """[inches, tenths of a pound] read from a DS English Pokédex page's texts ("2’04”" or Gen 5's "2'04\"", and
    "15.2 lbs."); None for a French page ("0,7 m")."""
    h = re.fullmatch(r"\s*(\d+)['’](\d+)[\"”]\s*", height or "")
    w = re.fullmatch(r"\s*(\d+)\.(\d) lbs\.\s*", weight or "")
    return [int(h[1]) * INCHES_PER_FOOT + int(h[2]), int(w[1]) * 10 + int(w[2])] if h and w else None

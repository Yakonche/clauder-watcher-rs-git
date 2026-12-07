"""Pokémon forms: which ones the game's Pokédex records, the form of each Pokémon of the team and the boxes, the
forms' names. The window's Pokédex tab draws a card per species with its forms (picture
data/icons/<game>/forms/<national number>-<form>.png, made by icons.py).

Form numbers are the game's: Gen 4 / 5 the form byte of a stored Pokémon (block B +0x18 bits 3-7), Unown's letter
0..27 (A..Z, !, ?; Gen 2 has A..Z only, from the DVs; Gen 3 from the personality), HG/SS Pichu 1 = Spiky-eared.
A team or box row carries it as "form" (Gen 2 / 3: Unown only, and Gen 3 Deoxys; Gen 4 / 5: every Pokémon).

What each Pokédex records (checked in the games by catches, see CLAUDE.md "Pokédex, boxes, bag, items, icons"):
- Gen 2: wUnownDex (26 bytes, WRAM bank 1, right after wPokedexSeen): the letters caught (1..26) in the order caught,
  0 ends; wFirstUnownSeen: the letter of the first Unown met (0 none). Seen = that one and the caught ones.
- Gen 3: SaveBlock2's pokedex.unownPersonality: the Unown the Pokédex shows (set when the species is first seen,
  again when first caught: pokeemerald HandleSetPokedexFlag). Deoxys has no form to choose: each game draws its
  own (Ruby / Sapphire Normal, FireRed Attack, LeafGreen Defense, Emerald Speed).
- Gen 4: struct Pokedex after the magic 0xBEEFCAFE (pokeplatinum / pokeheartgold include/pokedex.h, DEX4 below):
  the forms in the order first seen. Shellos, Gastrodon, Shaymin, Giratina: two 1-bit slots, the first form seen
  written in both (0xFF at the start: form 1 alone once the species is seen, so read only with its seen bit);
  Burmy, Wormadam, HG/SS Pichu 2-bit slots, Rotom 3-bit ones, Deoxys 4-bit ones in the caught and seen arrays'
  spare last bytes (all ones = empty); Unown 28 bytes of letters (0xFF empty), HG/SS also the letters caught.
  HG/SS Pichu's slots: 0 male, 1 female, 2 Spiky-eared (form 1). D/P: the pokeplatinum offsets (PKHeX's too), not
  checked by a catch.
- Gen 5: after the magic (PKHeX Zukan5): 4 regions of FORM_LEN bytes at +0x2FC (seen, seen shiny, displayed,
  displayed shiny), bit = the species' first bit (G5_FIRST) + form. No per-form caught flag.

`peek(game, party, boxed)` gives the Pokédex tab's "forms" each peek; `names(game)` dex.json's "forms" (once).
"""
import games
from ds_layouts import DEX_MAGIC
from layout import Layout
from ram3_layouts import SAVE_BLOCK2_HEAD

PICHU, UNOWN, DEOXYS, ARCEUS, GENESECT = 172, 201, 386, 493, 649
UNOWN_LETTERS = [chr(ord("A") + i) for i in range(26)] + ["!", "?"]   # form 0..27
NUM_UNOWN_GEN2 = 26   # (pokecrystal NUM_UNOWN: no ! ?)
EMPTY_LETTER = 0xFF   # (Gen 4 Unown order: a slot not used)

# the forms' names, (French, English) per form number (the ROMs' own strings: Pt message file 697, HG/SS a/0/2/7 802,
# B/W a/0/0/2 file 244, B2/W2 450)
_TWO_CLOAKS = [("Cape Plante", "Plant Cloak"), ("Cape Sable", "Sandy Cloak"), ("Cape Déchet", "Trash Cloak")]
_SEAS = [("Mer Occident", "West Sea"), ("Mer Orient", "East Sea")]
_SEASONS = [("Forme Printemps", "Spring Form"), ("Forme Été", "Summer Form"), ("Forme Automne", "Autumn Form"),
            ("Forme Hiver", "Winter Form")]
_INCARNATE = [("Forme Avatar", "Incarnate Forme"), ("Forme Totémique", "Therian Forme")]
NAMES = {
    351: [("Forme de Morphéo", "Normal"), ("Forme Solaire", "Sunny Form"), ("Forme Eau de Pluie", "Rainy Form"),
          ("Forme Blizzard", "Snowy Form")],
    386: [("Forme Normale", "Normal Forme"), ("Forme Attaque", "Attack Forme"), ("Forme Défense", "Defense Forme"),
          ("Forme Vitesse", "Speed Forme")],
    412: _TWO_CLOAKS, 413: _TWO_CLOAKS,
    421: [("Temps Couvert", "Overcast Form"), ("Temps Ensoleillé", "Sunshine Form")],
    422: _SEAS, 423: _SEAS,
    479: [("Forme de Motisma", "Rotom"), ("Motisma Chaleur", "Heat Rotom"), ("Motisma Lavage", "Wash Rotom"),
          ("Motisma Froid", "Frost Rotom"), ("Motisma Hélice", "Fan Rotom"), ("Motisma Tonte", "Mow Rotom")],
    487: [("Forme Alternative", "Altered Forme"), ("Forme Originelle", "Origin Forme")],
    492: [("Forme Terrestre", "Land Forme"), ("Forme Céleste", "Sky Forme")],
    550: [("Motif Rouge", "Red-Striped Form"), ("Motif Bleu", "Blue-Striped Form")],
    555: [("Mode Normal", "Standard Mode"), ("Mode Transe", "Zen Mode")],
    585: _SEASONS, 586: _SEASONS,
    641: _INCARNATE, 642: _INCARNATE, 645: _INCARNATE,
    646: [("Forme de Kyurem", "Kyurem"), ("Kyurem Blanc", "White Kyurem"), ("Kyurem Noir", "Black Kyurem")],
    647: [("Aspect Normal", "Ordinary Form"), ("Aspect Décidé", "Resolute Form")],
    648: [("Forme Chant", "Aria Forme"), ("Forme Danse", "Pirouette Forme")],
    PICHU: [("Pichu", "Pichu"), ("Troizépi", "Spiky-eared")],   # (HG/SS)
    GENESECT: [("Genesect", "Genesect"), ("Module Aqua", "Douse Drive"), ("Module Choc", "Shock Drive"),
               ("Module Pyro", "Burn Drive"), ("Module Cryo", "Chill Drive")],
}
# Arceus: its type as the form (the games' type order; Gen 4 keeps the ??? type at 9, Gen 5 has none)
ARCEUS_TYPES = [("Normal", "Normal"), ("Combat", "Fighting"), ("Vol", "Flying"), ("Poison", "Poison"),
                ("Sol", "Ground"), ("Roche", "Rock"), ("Insecte", "Bug"), ("Spectre", "Ghost"), ("Acier", "Steel"),
                ("???", "???"), ("Feu", "Fire"), ("Eau", "Water"), ("Plante", "Grass"), ("Électrik", "Electric"),
                ("Psy", "Psychic"), ("Glace", "Ice"), ("Dragon", "Dragon"), ("Ténèbres", "Dark")]
ARCEUS_NO_CURSE = 9   # (the ??? type's place: gone in Gen 5)

# Gen 3 Deoxys: the form each game draws (none for a game not known: Ultra Violet)
DEOXYS_GEN3 = {"ruby": 0, "rubis": 0, "sapphire": 0, "saphir": 0, "firered": 1, "firered_en": 1,
               "vertfeuille": 2, "emerald": 3, "emerald_en": 3}

# Gen 4: the species whose forms the Pokédex records, per family (+ Arceus: its form only in team / box data)
SPECIES4 = {"dp": (UNOWN, DEOXYS, 412, 413, 422, 423, ARCEUS)}
SPECIES4["pt"] = SPECIES4["dp"] + (479, 487, 492)
SPECIES4["hgss"] = SPECIES4["pt"] + (PICHU,)
# struct Pokedex's form records, from the magic (pokeplatinum: spindaForm 0x104, shellosFormsSeen..wormadamFormsSeen,
# unownFormsSeen[28], recordedLanguages[494], 4 flags, rotomFormsSeen, shayminFormsSeen, giratinaFormsSeen;
# pokeheartgold: + unownCaughtOrder[28] after the seen order, caughtLanguages[496], pichuFormOrder). Deoxys: the
# caught and seen arrays' last byte (caughtPokemon[15] / seenPokemon[15] bits 24-31: two 4-bit slots each)
_DEX4_COMMON = (("deoxys_01", 0x43), ("seen", 0x44, "bytes", 64), ("deoxys_23", 0x83),
                ("shellos", 0x108), ("gastrodon", 0x109), ("burmy", 0x10A), ("wormadam", 0x10B),
                ("unown_seen", 0x10C, "bytes", 28))
DEX4 = {"dp": Layout("Pokedex (Diamond / Pearl) forms", 0x128, *_DEX4_COMMON),
        "pt": Layout("Pokedex (pokeplatinum) forms", 0x324, *_DEX4_COMMON,
                     ("rotom", 0x31C, "u32"), ("shaymin", 0x320), ("giratina", 0x321)),
        "hgss": Layout("Pokedex (pokeheartgold) forms", 0x340, *_DEX4_COMMON, ("unown_caught", 0x128, "bytes", 28),
                       ("rotom", 0x338, "u32"), ("shaymin", 0x33C), ("giratina", 0x33D), ("pichu", 0x33E))}
# (field, slot bits, slots) of each species' order of forms seen
SLOTS4 = {422: ("shellos", 1, 2), 423: ("gastrodon", 1, 2), 492: ("shaymin", 1, 2), 487: ("giratina", 1, 2),
          412: ("burmy", 2, 3), 413: ("wormadam", 2, 3), PICHU: ("pichu", 2, 3), 479: ("rotom", 3, 6)}
PICHU_DEX_FORM = {0: 0, 1: 0, 2: 1}   # (HG/SS Pokédex slot: male, female, Spiky-eared -> form)

# Gen 5 (PKHeX Zukan5): the form flags' regions, each species' (first bit, forms); B2/W2 add theirs after B/W's
FORM_LEN = {"bw": 9, "b2w2": 11}
FORMS_AT = 0x2FC
G5_FIRST = {UNOWN: (0, 28), DEOXYS: (28, 4), 492: (32, 2), 487: (34, 2), 479: (36, 6), 422: (42, 2), 423: (44, 2),
            412: (46, 3), 413: (49, 3), 351: (52, 4), 421: (56, 2), 585: (58, 4), 586: (62, 4), 648: (66, 2),
            555: (68, 2), 550: (70, 2)}
G5_FIRST_B2W2 = {**G5_FIRST, 646: (72, 3), 647: (75, 2), 642: (77, 2), 641: (79, 2), 645: (81, 2)}
DEX5 = {fam: Layout(f"Zukan5 form flags ({fam})", FORMS_AT + 2 * n,
                    ("seen", FORMS_AT, "bytes", n), ("seen_shiny", FORMS_AT + n, "bytes", n))
        for fam, n in FORM_LEN.items()}

_TABLES = {}   # game -> its species with forms ({national: [(French, English), ...]})


# --- a Pokémon's form ---------------------------------------------------------------------------------------------
def unown_gen2(dvs):
    """Letter number 1..26 (A..Z) of a Gen 2 Unown, `dvs` as the readers' u16 big-endian (atk def spd spc): bits 1-2 of
    each DV, divided by 10 (pokecrystal GetUnownLetter)."""
    atk, df, spd, spc = dvs >> 12, dvs >> 8 & 15, dvs >> 4 & 15, dvs & 15
    return (((atk & 6) << 5) | ((df & 6) << 3) | ((spd & 6) << 1) | ((spc & 6) >> 1)) // 10 + 1


def unown_gen3(personality):
    """Letter 0..27 of a Gen 3 Unown: two bits of each of the personality's bytes, modulo 28."""
    p = personality
    return ((p >> 24 & 3) << 6 | (p >> 16 & 3) << 4 | (p >> 8 & 3) << 2 | p & 3) % 28


def gen2_form(species, dvs):
    """A Gen 2 team / box row's {"form"}: an Unown's letter (0 = A), {} for any other species."""
    return {"form": unown_gen2(dvs) - 1} if species == UNOWN else {}


def gen3_form(name, dex, personality):
    """A Gen 3 team / box row's {"form"}: an Unown's letter, the game's Deoxys; {} for any other species."""
    if dex == UNOWN:
        return {"form": unown_gen3(personality)}
    if dex == DEOXYS and name in DEOXYS_GEN3:
        return {"form": DEOXYS_GEN3[name]}
    return {}


# --- the species with forms in a game, their names ----------------------------------------------------------------
def species_of(gen, name, family=None):
    """National number -> [(French, English) per form number] of the species whose forms this game's Pokédex or its
    team / box data can tell; {} for a game without (Gen 1)."""
    if gen == 2:
        return {UNOWN: [(c, c) for c in UNOWN_LETTERS[:NUM_UNOWN_GEN2]]}
    if gen == 3:
        # (Deoxys: one form per game, the others never there: no forms to show; its rows still carry the form)
        return {UNOWN: [(c, c) for c in UNOWN_LETTERS]}
    if gen == 4:
        nums = SPECIES4.get(family, ())
        arceus = ARCEUS_TYPES
    elif gen == 5:
        nums = tuple(G5_FIRST_B2W2 if family == "b2w2" else G5_FIRST) + (ARCEUS, GENESECT)
        arceus = ARCEUS_TYPES[:ARCEUS_NO_CURSE] + ARCEUS_TYPES[ARCEUS_NO_CURSE + 1:]
    else:
        return {}
    special = {UNOWN: [(c, c) for c in UNOWN_LETTERS], ARCEUS: arceus}
    return {n: special.get(n) or NAMES[n] for n in nums}


def table(game):
    """species_of for a Game (cached: it never changes)."""
    if game.name not in _TABLES:
        _TABLES[game.name] = species_of(game.gen, game.name, getattr(game.r, "family", None))
    return _TABLES[game.name]


def names(game):
    """dex.json's "forms": {"<national number>": [[French, English] per form number]}."""
    return {str(n): [list(p) for p in forms] for n, forms in sorted(table(game).items())}


# --- what the Pokédex records -------------------------------------------------------------------------------------
def _flag(flags, n):
    """Bit (n - 1) of the Pokédex's flags."""
    return bool(flags[(n - 1) // 8] >> ((n - 1) % 8) & 1)


def _once(seq):
    """seq without repeats, in its order."""
    out = []
    for v in seq:
        if v not in out:
            out.append(v)
    return out


def decode_gen2(unown_dex, first_seen):
    """{201: {"seen", "caught"}} from wUnownDex's bytes and wFirstUnownSeen (letters 1..26); {} when none."""
    caught = []
    for b in unown_dex[:NUM_UNOWN_GEN2]:
        if not 0 < b <= NUM_UNOWN_GEN2:
            break
        caught.append(b - 1)
    first = [first_seen - 1] if 0 < first_seen <= NUM_UNOWN_GEN2 else []
    seen = _once(first + caught)
    return {UNOWN: {"seen": seen, "caught": caught}} if seen else {}


def decode_gen3(seen_flags, unown_personality, deoxys_form=None):
    """{201: {"seen": [the letter the Pokédex shows]}, 386: {"seen": [the game's form]}} for the species seen."""
    out = {}
    if _flag(seen_flags, UNOWN):
        out[UNOWN] = {"seen": [unown_gen3(unown_personality)]}
    if deoxys_form is not None and _flag(seen_flags, DEOXYS):
        out[DEOXYS] = {"seen": [deoxys_form]}
    return out


def _slots(value, bits, count):
    """The values of `count` slots of `bits` bits, up to the first empty one (all ones)."""
    mask, got = (1 << bits) - 1, []
    for i in range(count):
        v = value >> (bits * i) & mask
        if v == mask:
            break
        got.append(v)
    return got


def _two(value):
    """Two 1-bit slots: the first form seen is written in both (one form seen while they are equal)."""
    f1, f2 = value & 1, value >> 1 & 1
    return [f1] if f1 == f2 else [f1, f2]


def _letters(raw):
    """Unown letters in order, up to the first empty byte."""
    out = []
    for b in raw:
        if b == EMPTY_LETTER or b >= len(UNOWN_LETTERS):
            break
        out.append(b)
    return out


def decode_gen4(d, family):
    """{national: {"seen"(, "caught")}} from the Pokédex's bytes `d` (from its magic, DEX4[family].size of them), for
    the species seen; the lists in the order the game recorded them."""
    lay = DEX4[family]
    v = lay.read(d)
    seen, out = v["seen"], {}
    for n, (field, bits, count) in SLOTS4.items():
        if field not in v or not _flag(seen, n):
            continue
        got = _two(v[field]) if bits == 1 else _slots(v[field], bits, count)
        if n == PICHU:
            got = _once(PICHU_DEX_FORM[k] for k in got if k in PICHU_DEX_FORM)
        out[n] = {"seen": _once(got)}
    if _flag(seen, DEOXYS):
        out[DEOXYS] = {"seen": _once(_slots(v["deoxys_01"] | v["deoxys_23"] << 8, 4, 4))}
    if _flag(seen, UNOWN):
        out[UNOWN] = {"seen": _letters(v["unown_seen"])}
        if "unown_caught" in v:
            out[UNOWN]["caught"] = _letters(v["unown_caught"])
    return out


def decode_gen5(d, family):
    """{national: {"seen", "shiny"}} from the Pokédex's bytes `d` (from its magic, DEX5[family].size of them): "seen"
    the forms seen in any colour, "shiny" the ones seen shiny."""
    v = DEX5[family].read(d)
    out = {}
    for n, (first, count) in (G5_FIRST_B2W2 if family == "b2w2" else G5_FIRST).items():
        got = {}
        for key, region in (("seen", "seen"), ("shiny", "seen_shiny")):
            got[key] = [f for f in range(count) if v[region][(first + f) // 8] >> ((first + f) % 8) & 1]
        got["seen"] = sorted(set(got["seen"]) | set(got["shiny"]))
        if got["seen"]:
            out[n] = got
    return out


def _read2(r):
    if not r.save_loaded():
        return None
    return decode_gen2(r.rds(r.s("wUnownDex"), NUM_UNOWN_GEN2), r.rd(r.s("wFirstUnownSeen")))


def _read3(r):
    if not r.ready():
        return None
    sb2 = SAVE_BLOCK2_HEAD.read(r.bus.bytes(r.sb2(), SAVE_BLOCK2_HEAD.size))
    seen = bytes(a | b for a, b in zip(sb2["seen"], sb2["owned"]))
    return decode_gen3(seen, sb2["unownPersonality"], DEOXYS_GEN3.get(r.name))


def _read4(r):
    at = r.dex_at()
    if at is None:
        return None
    lay = DEX4[r.family]
    return decode_gen4(r.ram()[at:at + lay.size].tobytes(), r.family)


def _read5(r):
    if not r.held(r.party_at):
        return None
    mem, s = r.ram(), r.save_at()
    if r.save5.get(mem, "dex_magic", s) != DEX_MAGIC:
        return None
    at, lay = s + r.save5.offset("dex_magic"), DEX5[r.family]
    return decode_gen5(mem[at:at + lay.size].tobytes(), r.family)


READ = {2: _read2, 3: _read3, 4: _read4, 5: _read5}


def recorded(game):
    """What the game's Pokédex records of the forms ({national: {"seen", "caught"?, "shiny"?}}), None when not
    readable now; {} for a game that records none."""
    read = READ.get(game.gen)
    return read(game.r) if read and hasattr(game.r, "pokedex") else {}


# --- the peek -------------------------------------------------------------------------------------------------------
def rows_of(party):
    """(national number, form, shiny) of the team's Pokémon (eggs left out)."""
    return {(m.get("dex"), m.get("form", 0), bool(m.get("shiny"))) for m in party or ()
            if m and m.get("dex") and not m.get("egg")}


def merge(species, got, had):
    """peek's "forms" from the Pokédex's records `got` and the (national, form, shiny) of the Pokémon the player has
    `had`: {"<n>": {"seen", "caught", "shiny", "have", "have_shiny"}} of the species with forms, each list only when
    not empty, a species only when it has one."""
    out = {}
    for n, v in (got or {}).items():
        if n in species:
            out[n] = {k: list(lst) for k, lst in v.items() if lst}
    have = {}
    for n, form, shiny in had:
        if n in species and isinstance(form, int):
            have.setdefault(n, (set(), set()))[0].add(form)
            if shiny:
                have[n][1].add(form)
    for n, (forms, shinies) in have.items():
        out.setdefault(n, {})["have"] = sorted(forms)
        if shinies:
            out[n]["have_shiny"] = sorted(shinies)
    return {str(n): v for n, v in sorted(out.items()) if v}


def peek(game, party, boxed):
    """`peek`'s pokedex "forms" (see merge): `party` the peek's team rows, `boxed` the boxes' (national, form, shiny)
    (boxes.form_rows). None when not readable; never raises."""
    try:
        species = table(game)
        if not species:
            return {}
        got = recorded(game)
        if got is None:
            return None
        return merge(species, got, rows_of(party) | set(boxed or ()))
    except Exception:  # noqa: BLE001  (between two screens: no forms this time)
        return None


def text(game):
    """`./g dex`'s line on Unown's letters (French), "" when the game records none."""
    try:
        got = (recorded(game) or {}).get(UNOWN)
    except Exception:  # noqa: BLE001  (not readable: no line)
        return ""
    if not got:
        return ""
    word = lambda key: ", ".join(UNOWN_LETTERS[f] for f in got.get(key) or ()) or "aucune"   # noqa: E731
    if game.gen == 3:   # (one letter: the one the Pokédex shows)
        return f"Zarbi : le Pokédex montre la lettre {word('seen')}"
    line = f"Zarbi : lettres vues {word('seen')}"
    if "caught" in got:
        line += f" ; capturées {word('caught')}"
    return line + (" (dans l'ordre où le jeu les a notées)" if game.gen in (2, 4) else "")

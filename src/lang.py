"""Names for the window's team panel in French and in English, whatever the ROM's language.

The engine reads names from the ROM, so in the ROM's language: French for Emerald / FireRed, English for
Red / Yellow / Crystal (US ROMs). `both(kind, name)` finds a move / ability / nature / item from its name in
any language of data/gen3 (all 354 moves of Gen 1-3, abilities, natures, Gen 3 items) and gives it back in
French and in English; `place_fr(name)` puts a Gen 1/2 map name (English pret name) into French. Unknown
names stay as they are. The agent never sees any of this: it is only added to the window's peeks.

What Gen 3 did not have (the species, moves and items of Gen 4 and 5) is learned from the ROMs themselves: a DS
game read in one language whose other-language ROM is in rom/ gives both lists, index for index (`learn_pair`).
"""
import json
import re
import unicodedata
from functools import lru_cache

import games

TABLES = ("moves", "abilities", "natures", "items")


def key(s):
    """'Coud'Krâne' / "COUD'KRANE" / 'Coud Krane' -> 'COUDKRANE' (ROM names: capitals, no accents); Japanese:
    hiragana as katakana (the Gen 1 ROMs share some tiles between the two), half-width as full-width."""
    s = unicodedata.normalize("NFKC", s or "")
    s = "".join(chr(ord(c) + 0x60) if 0x3041 <= ord(c) <= 0x3096 else c for c in s)
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if c.isalnum() or c == "ー").upper()


@lru_cache(None)
def _tables():
    """kind -> {key of a name in any language: {"F": French, "E": English, "J": Japanese}}. Where two entries
    share a name in different languages, the French / English names win over the others."""
    out = {}
    for kind in TABLES:
        out[kind] = _table(kind)
    return out


def _table(kind):
    """_tables, one kind's: {key of a name in any language: {"F", "E", "J"}}, the French / English names first."""
    table = {}
    entries = [(e or {}).get("localised_names") or {} for e in
               json.loads((games.DATA / "gen3" / f"{kind}.json").read_text(encoding="utf-8"))]
    for lang in ("F", "E", "D", "I", "S", "J"):
        for n in entries:
            if n.get("F") and n.get("E") and n.get(lang):
                table.setdefault(key(n[lang]), {"F": n["F"], "E": n["E"], "J": n.get("J") or n["E"]})
    return table


EXTRA = {}   # kind -> {key of a name: {"F", "E", "J"}}: learned from two ROMs of one game (learn)


def learn(kind, french, english):
    """The same things in French and in English, index for index: they complete the tables."""
    table = EXTRA.setdefault(kind, {})
    for f, e in zip(french, english):
        if kind == "species":   # (the window's own tables write them in capitals)
            f, e = (f or "").upper(), (e or "").upper()
        if f and e and key(f) and key(e):
            n = {"F": f, "E": e, "J": e}
            table.setdefault(key(f), n)
            table.setdefault(key(e), n)


def pair_of(name):
    """The same DS game in the other language (its code differs by its last letter), None when there is none."""
    g = games.GAMES[name]
    for other, o in games.GAMES.items():
        if (other != name and o["platform"] == "nds" and o["header"][:3] == g["header"][:3]
                and {o.get("lang"), g.get("lang")} == {"F", "E"}):
            return other
    return None


def learn_pair(name, mine, loader):
    """`mine`: the lists of names of the game `name` ({"species": [...], "moves": [...], "items": [...]}), read by
    `loader(rom path, code)`. When the other-language ROM is there, both languages are learned."""
    try:
        other = pair_of(name)
        path = games.rom_path(other) if other else None
        if not path or not path.exists():
            return False
        theirs = loader(path, games.GAMES[other]["header"])
    except Exception:  # noqa: BLE001  (names only)
        return False
    fr, en = (mine, theirs) if games.GAMES[name]["lang"] == "F" else (theirs, mine)
    for kind in ("species", "moves", "items", "abilities"):
        learn(kind, fr.get(kind) or [], en.get(kind) or [])
    # the items' descriptions in both languages, by either name (this game's own: another generation words them
    # differently)
    table = DESCS.setdefault(name, {})
    for f, e, df, de in zip(fr.get("items") or [], en.get("items") or [], fr.get("item_descs") or [], en.get("item_descs") or []):
        if f and e and (df or de):
            both_texts = {"F": df, "E": de}
            table.setdefault(key(f), both_texts)
            table.setdefault(key(e), both_texts)
    return True


def names(kind, name):
    """{"F", "E", "J"} names of a species / move / ability / nature / item given in any language (unknown: as
    given)."""
    k = key(name) if name else ""
    n = (_tables().get(kind, {}).get(k) or EXTRA.get(kind, {}).get(k)) if k else None
    return n or {"F": name, "E": name, "J": name}


def dress_blocks(mon, jp=False):
    """A team card's names in each language (the window's "fr" / "en" (/ "jp") blocks: moves, ability, nature,
    item), the ROM giving its own language."""
    mv = [m["name"] if isinstance(m, dict) else m for m in mon.get("moves", [])]
    for i, code in (("F", "fr"), ("E", "en"), ("J", "jp")):
        if code == "jp" and not jp:
            continue
        mon[code] = {"moves": [names("moves", m)[i] for m in mv],
                     **{k: names(kind, mon.get(k, ""))[i]
                        for k, kind in (("ability", "abilities"), ("nature", "natures"), ("item", "items"))}}


def both(kind, name):
    """(French, English) names of a move / ability / nature / item given in any language."""
    n = names(kind, name)
    return n["F"], n["E"]


# --- the items' descriptions (the window's bag bubble) ---------------------------------------------------------
DESCS = {}   # game -> {key of an item's name: {"F", "E"}}: learned from two ROMs of one game (learn_pair)
# a machine's number is another move in every generation: its Gen 3 text says nothing of this game's
_MACHINE = re.compile(r"^(TM|HM|CT|CS|ワザマシン|ヒデンマシン)\d+$")
# Gen 1's own spellings of items the Gen 3 table knows (keys)
_SAME = {"ELIXER": "ELIXIR", "MAXELIXER": "MAXELIXIR"}
# French words really written with a hyphen in the Gen 3 texts (the others are words cut at a line's end)
_HYPHENS = ("plantez-la", "sous-marin", "sous-marins")


def tidy(text, cut_words=False, narrow=False):
    """A description on one line: a word cut at a line's end joined again ("lumi-" then "neux"; narrow: whatever
    the next letter's case, the Game Boy's 18-letter lines cut "POKé-" / "MON"), the line ends and runs of spaces
    as one space. cut_words: the text has lost its line ends (the Gen 3 table's French: "lumi-neux"), a hyphen
    between two small letters is such a cut unless the word is known to have one."""
    s = re.sub(r"(?<=[^\W\d_])-\n(?=[^\W\d_])" if narrow else r"(?<=[^\W\d_])-\n(?=[a-zà-ÿ])", "", text or "")
    s = " ".join(s.split())
    if cut_words:
        s = re.sub(r"[^\W\d_]+(?:-[^\W\d_]+)+",
                   lambda m: m.group(0) if m.group(0).lower() in _HYPHENS or m.group(0).isupper()
                   else re.sub(r"(?<=[a-zà-ÿ])-(?=[a-zà-ÿ])", "", m.group(0)), s)
    return "" if not s.strip("?？ ") else s


@lru_cache(None)
def _item_descs():
    """The Gen 3 table: ([{"F", "E", "J"} by item number], {key of a name in any language: that})."""
    entries = [e or {} for e in json.loads((games.DATA / "gen3" / "items.json").read_text(encoding="utf-8"))]
    rows = []
    for e in entries:
        d = e.get("localised_descriptions") or {}
        rows.append({"F": tidy(d.get("F"), True), "E": tidy(d.get("E")), "J": tidy(d.get("J"))})
    table = {}
    for code in ("F", "E", "D", "I", "S", "J"):
        for e, row in zip(entries, rows):
            n = (e.get("localised_names") or {}).get(code)
            if n and key(n) and row["F"] and row["E"]:
                table.setdefault(key(n), row)
    return rows, table


def item_desc(game, name, number=None, own=None, tongue="E", others=True):
    """{"F", "E", "J"} descriptions of a bag item (only the ones known). number: a Gen 3 game's item number (its
    own table). own: the text read in this game's ROM, in its language `tongue`. others: the Gen 3 text of the
    item of the same name may fill what is missing (not for a machine; not for another kind of game)."""
    rows, table = _item_descs()
    if number is not None:
        out = dict(rows[number]) if 0 < number < len(rows) else {}
    else:
        k = key(name) if name else ""
        same = _SAME.get(k, k)
        out = dict(table.get(same) or {}) if others and k and not _MACHINE.match(k) else {}
        if own:
            out[tongue if tongue in ("F", "E", "J") else "E"] = own
        out.update({c: t for c, t in (DESCS.get(game, {}).get(k) or {}).items() if t})
    return {c: t for c, t in out.items() if t}


# Gen 1/2 places (pret names) in French: longest first, so "Olivine Lighthouse" wins over "Olivine"
PLACES_FR = {
    # Kanto
    "Pallet Town": "Bourg Palette", "Viridian City": "Jadielle", "Pewter City": "Argenta", "Cerulean City": "Azuria",
    "Lavender Town": "Lavanville", "Vermilion City": "Carmin sur Mer", "Celadon City": "Céladopole",
    "Fuchsia City": "Parmanie", "Cinnabar Island": "Cramois'Île", "Indigo Plateau": "Plateau Indigo",
    "Saffron City": "Safrania", "Viridian Forest": "Forêt de Jade", "Mt Moon": "Mont Sélénite",
    "Rock Tunnel": "Grotte", "Seafoam Islands": "Îles Écume", "Victory Road": "Route Victoire",
    "Power Plant": "Centrale", "Pokemon Tower": "Tour Pokémon", "Pokemon Mansion": "Manoir Pokémon",
    "Safari Zone": "Parc Safari", "Silph Co": "Sylphe SARL", "SS Anne": "Océane", "Digletts Cave": "Cave Taupiqueur",
    "Cerulean Cave": "Caverne Azurée", "Rocket Hideout": "Repaire Rocket", "Fighting Dojo": "Dojo",
    "Bike Shop": "Magasin de vélos", "Oaks Lab": "Labo du Prof. Chen", "Bills House": "Maison de Léo",
    "Players House": "Maison du joueur", "Elms Lab": "Labo du Prof. Orme", "Elms House": "Maison du Prof. Orme",
    "Hall Of Fame": "Panthéon", "Hall of Fame": "Panthéon",
    "Viridian": "Jadielle", "Pewter": "Argenta", "Cerulean": "Azuria", "Lavender": "Lavanville",
    "Vermilion": "Carmin sur Mer", "Celadon": "Céladopole", "Fuchsia": "Parmanie", "Cinnabar": "Cramois'Île",
    "Saffron": "Safrania", "Pallet": "Bourg Palette", "Indigo": "Plateau Indigo",
    # Johto
    "New Bark Town": "Bourg Geon", "Cherrygrove City": "Ville Griotte", "Violet City": "Mauville",
    "Azalea Town": "Écorcia", "Goldenrod City": "Doublonville", "Ecruteak City": "Rosalia",
    "Olivine City": "Oliville", "Cianwood City": "Irisia", "Mahogany Town": "Acajou", "Blackthorn City": "Ébènelle",
    "Lake Of Rage": "Lac Colère", "Lake of Rage": "Lac Colère", "Sprout Tower": "Tour Chétiflor",
    "Ruins Of Alph": "Ruines d'Alpha", "Ruins of Alph": "Ruines d'Alpha", "Union Cave": "Caves Jumelles",
    "Slowpoke Well": "Puits Ramoloss", "Ilex Forest": "Bois aux Chênes", "National Park": "Parc Naturel",
    "Burned Tower": "Tour Cendrée", "Tin Tower": "Tour Ferraille", "Olivine Lighthouse": "Phare d'Oliville",
    "Whirl Island": "Tourb'Île", "Mount Mortar": "Mont Creuset", "Mt Mortar": "Mont Creuset",
    "Ice Path": "Route de Glace", "Dragons Den": "Antre du Dragon", "Dark Cave": "Antre Noir",
    "Mt Silver": "Mont Argenté", "Silver Cave": "Mont Argenté", "Team Rocket Base": "Repaire Rocket",
    "Radio Tower": "Tour Radio", "Dept Store": "Centre commercial", "Underground": "Souterrain",
    "New Bark": "Bourg Geon", "Cherrygrove": "Ville Griotte", "Violet": "Mauville", "Azalea": "Écorcia",
    "Goldenrod": "Doublonville", "Ecruteak": "Rosalia", "Olivine": "Oliville", "Cianwood": "Irisia",
    "Mahogany": "Acajou", "Blackthorn": "Ébènelle",
    # rooms
    "Pokecenter": "Centre Pokémon", "Pokemon Center": "Centre Pokémon", "Pokemon Fan Club": "Club des fans",
    "Game Corner": "Casino", "Museum": "Musée", "Mart": "Boutique", "Gym": "Arène", "House": "Maison",
    "Lab": "Labo", "Gate": "Poste", "Elevator": "Ascenseur", "Roof": "Toit", "Cafe": "Café", "Harbor": "Port",
    "Port": "Port", "Daycare": "Pension", "Day Care": "Pension",
}
_PLACE_RE = re.compile(r"\b(" + "|".join(sorted(map(re.escape, PLACES_FR), key=len, reverse=True)) + r")\b")


def place_fr(name):
    """'Cerulean Pokecenter' -> 'Azuria Centre Pokémon' (words it does not know stay in English)."""
    # "Tims House" -> "Maison de Tim" (the ones of the table, like "Bills House", keep their own name)
    s = re.sub(r"\b([A-Z]\w*?)s House\b", lambda m: m.group(0) if m.group(0) in PLACES_FR else f"Maison de {m.group(1)}", name or "")
    return _PLACE_RE.sub(lambda m: PLACES_FR[m.group(1)], s)


# Kanto in Japanese (Green): towns and routes; the rest stays in English
PLACES_JP = {
    "Pallet Town": "マサラタウン", "Viridian City": "トキワシティ", "Pewter City": "ニビシティ",
    "Cerulean City": "ハナダシティ", "Lavender Town": "シオンタウン", "Vermilion City": "クチバシティ",
    "Celadon City": "タマムシシティ", "Fuchsia City": "セキチクシティ", "Cinnabar Island": "グレンタウン",
    "Indigo Plateau": "セキエイこうげん", "Saffron City": "ヤマブキシティ", "Viridian Forest": "トキワのもり",
    "Mt Moon": "おつきみやま", "Rock Tunnel": "イワヤマトンネル", "Seafoam Islands": "ふたごじま",
    "Victory Road": "チャンピオンロード", "Power Plant": "むじんはつでんしょ", "Pokemon Tower": "ポケモンタワー",
    "Pokemon Mansion": "ポケモンやしき", "Safari Zone": "サファリゾーン", "Silph Co": "シルフカンパニー",
    "SS Anne": "サントアンヌごう", "Digletts Cave": "ディグダのあな", "Cerulean Cave": "ハナダのどうくつ",
    "Reds House": "じぶんの いえ", "Blues House": "ライバルの いえ", "Bills House": "マサキの いえ",
    "Museum": "はくぶつかん", "Game Corner": "ゲームコーナー", "Dept Store": "デパート", "Bike Shop": "じてんしゃや",
    "Fighting Dojo": "かくとう どうじょう", "Pokemon Fan Club": "ポケモン だいすきクラブ", "House": "いえ",
    "Rocket Hideout": "ロケットだんアジト", "Oaks Lab": "オーキドけんきゅうじょ", "Hall Of Fame": "でんどういり",
    "Viridian": "トキワ", "Pewter": "ニビ", "Cerulean": "ハナダ", "Lavender": "シオン", "Vermilion": "クチバ",
    "Celadon": "タマムシ", "Fuchsia": "セキチク", "Cinnabar": "グレン", "Saffron": "ヤマブキ", "Pallet": "マサラ",
    "Indigo": "セキエイ",
    "Pokecenter": "ポケモンセンター", "Mart": "フレンドリィショップ", "Gym": "ジム", "Gate": "ゲート",
}
_PLACE_JP_RE = re.compile(r"\b(" + "|".join(sorted(map(re.escape, PLACES_JP), key=len, reverse=True)) + r")\b")


def place_jp(name):
    """'Route 22' -> '22ばんどうろ', 'Cerulean Pokecenter' -> 'ハナダ ポケモンセンター'."""
    s = re.sub(r"\bRoute (\d+)\b", r"\1ばんどうろ", name or "")
    return _PLACE_JP_RE.sub(lambda m: PLACES_JP[m.group(1)], s)

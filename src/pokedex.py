"""The window's Pokédex tab: what `Game.peek` gives as "pokedex", and the game's lists, written once for the window.

Per peek (small: peek runs several times a second): the reader's flags (`pokedex()`: caught / seen, bit (national
number - 1)) as hex, the list the game's own Pokédex shows now and its counts:
    {"file", "list", "owned", "seen", "owned_n", "seen_n", "size", "owned_all", "seen_all", "shiny"}
("shiny": the species of the shiny Pokémon the player has now, in the team or the PC's boxes, as the other flags:
added by game_peek (`shiny_mask`) once the team and the boxes are read. No game's Pokédex before Gen 5 records a
shiny one.)
"forms" (game_peek, forms.peek): {"<national number>": {"seen", "caught", "shiny", "have", "have_shiny": [form
numbers]}} of the species with forms in the game: what its Pokédex records (seen in the order the game noted
them where it keeps one; caught: Gen 2 and HG/SS Unown only; shiny: Gen 5's seen shiny) and the forms of the team's
and boxes' Pokémon now (have, have_shiny); a list only when not empty.
None when the flags are not readable (title screen, a DS team not found yet); {"none": true} for a game without a
Pokédex (Mystery Dungeon: its reader has no `pokedex()`).

Once per game, data/icons/<game>/dex/dex.json (`book`): each list's order (national numbers), how its numbers are
written ("own": first + place in the list, "national"), the species' names in French and English (and Japanese for
the Japanese Green), the folder of the party icons (<national number>.png, cut by icons.py), and each species' types
("types": [None, [type, ...] per national number]: the window's type filter; the DS entries' own, Gen 1 / 2 the
ROM's base stats, Gen 3 data/gen3), and the species with forms in the game ("forms": {"<national number>":
[[French, English] per form number]}: forms.names; the window draws data/icons/<game>/forms/<n>-<form>.png).

The lists, as each game's Pokédex has them:
- Gen 1: the 151 (national numbers). Gen 2: the "New" mode's Johto order of the ROM (NewPokedexOrder), with the
  national numbers (that list writes none, the entry page writes the national one).
- R/S/E: Hoenn (202, data/gen3's hoenn_dex_number) then the National Pokédex (SaveBlock2's magic, and the mode the
  list was left on); FR/LG: Kanto (151) then national.
- D/P/Pt: Sinnoh (151 / 210), HG/SS: Johto (256): file 12 of the Pokédex's archive (zukan_data.narc, a/0/7/4), u16
  national numbers in regional order. B/W, B2/W2: Unova (156 / 301, Victini 000): the last file of a/0/1/6, u16 per
  national number giving its Unova number (999: not in it).
  Which one is shown: Gen 4 / 5 have no National flag known for HG/SS and Gen 5 (D/P/Pt: ram4.DEX_NATIONAL); a
  species seen or caught outside the regional list means the National Pokédex is there.

The entries (the window's bubble: what the game's own Pokédex page says of a species), in dex.json too:
    "entries": [None, {"category": {"F", "E"(, "J")}, "height": decimetres, "weight": hectograms,
                       "imperial": [inches, tenths of a pound] (always: the window converts nothing),
                       "types": [...], "text": {"F", "E"(, "J")}} | None per national number],
    "show": {"seen": [fields], "caught": [fields]}   (what the game's page shows of a species only seen / caught)
Each generation's reader module has `dex_entries(game name)`: the ROM alone (no emulator), its own language:
    {"lang": "F" / "E" / "J", "show": {...}, "entries": {national number: {"category": str (the word alone, as
     the ROM writes it: "GRAINE"), the size (units.size: "height", "weight", "imperial", "own"), "types"?, "text":
     str (one paragraph)}}}
The size the game itself gives wins over a converted one: the other-language ROM's own pair replaces this one's
worked-out pair (`take_own_size`).
None when not readable. The same game in the other language (PAIRS, the DS pairs), when its ROM is there, gives
the other language's category and text.
"""
import importlib
import json

import numpy as np

import forms
import games
import icons
import lang
import rom4

VERSION = 6   # (4: "imperial" always given, units.size; 5: "types"; 6: "forms")
NATIONAL = games.NATIONAL_DEX
_BOOKS = {}   # game -> {"file", "size", "regional", "masks": {list: bit mask}} (the written book, its masks)
# where each generation's `dex_entries` is
READERS = {1: "ram", 2: "ram", 3: "ram3", 4: "ram4", 5: "ram5"}
# the same Game Boy / GBA game in the other language (the DS ones: lang.pair_of)
PAIRS = {"rouge": "red", "bleu": "blue", "jaune": "yellow", "or": "gold", "argent": "silver", "cristal": "crystal",
         "rubis": "ruby", "saphir": "sapphire", "emerald": "emerald_en", "firered": "firered_en"}
PAIRS.update({v: k for k, v in list(PAIRS.items())})


def _pair(name):
    """The same game in the other language (French / English), None when there is none."""
    other = PAIRS.get(name) or (lang.pair_of(name) if games.GAMES[name]["platform"] == "nds" else None)
    return other if other in games.GAMES else None


def _entries_of(name, gen):
    """A ROM's `dex_entries` (see the module's text); None when not readable (never raises)."""
    try:
        path = games.rom_path(name)
        if not path or not path.exists():
            return None
        return importlib.import_module(READERS[gen]).dex_entries(name)
    except Exception:  # noqa: BLE001  (a ROM not read: no entries, the rest of the tab as before)
        return None


def take_own_size(row, got):
    """The size pair (metric, imperial) the other-language ROM gives as the game's own, where this one's was worked
    out (units.size's "own"): French Red's sizes in feet and pounds are the English Red's, as that game shows them."""
    if "imperial" in got.get("own", ()) and "imperial" not in row.get("own", ()):
        row["imperial"] = got["imperial"]
        row.setdefault("own", []).append("imperial")
    if "metric" in got.get("own", ()) and "metric" not in row.get("own", ()):
        row["height"], row["weight"] = got["height"], got["weight"]
        row.setdefault("own", []).append("metric")


def _entries(game, size):
    """dex.json's "entries" and "show": this ROM's, the other language's category and text from its pair."""
    mine = _entries_of(game.name, game.gen)
    if not mine or not mine.get("entries"):
        return None, None
    other = _pair(game.name)
    theirs = _entries_of(other, game.gen) if other else None
    out = [None] * (size + 1)
    for n, e in mine["entries"].items():
        n = int(n)
        if not 0 < n <= size or not e:
            continue
        row = {k: e[k] for k in ("height", "weight", "imperial", "types") if e.get(k) is not None}
        row["own"] = list(e.get("own") or [])   # (a copy: the readers' entries are cached)
        row["category"], row["text"] = {}, {}
        for src in (mine, theirs):
            got = ((src or {}).get("entries") or {}).get(n) or ((src or {}).get("entries") or {}).get(str(n)) or {}
            code = (src or {}).get("lang")
            if not (code and got):
                continue
            if got.get("category"):
                row["category"].setdefault(code, got["category"])
            if got.get("text"):
                row["text"].setdefault(code, got["text"])
            take_own_size(row, got)
        row.pop("own", None)
        out[n] = row
    return out, mine.get("show") or {"seen": [], "caught": ["category", "height", "weight", "types", "text"]}


def _types(game, size, entries):
    """dex.json's "types" (see the module's text); a species not known: None."""
    gen3 = {}
    if game.gen == 3:
        for e in json.loads((games.DATA / "gen3" / "species.json").read_text(encoding="utf-8")):
            n = e.get("national_dex_number") or 0
            if 0 < n <= 386 and n not in gen3 and e.get("types"):
                gen3[n] = [t.upper() for t in e["types"]]
    out = [None] * (size + 1)
    for n in range(1, size + 1):
        e = entries[n] if entries and n < len(entries) else None
        t = (e or {}).get("types") or gen3.get(n)
        if not t and game.gen <= 2 and hasattr(game.r, "types_of"):
            try:
                t = game.r.types_of(n)
            except Exception:  # noqa: BLE001  (a species not read: no types, the filter leaves it out)
                t = None
        out[n] = [x for x in (t or []) if x != "?"] or None
    return out


def shiny_mask(dex, species):
    """`peek`'s "shiny" for its result `dex`: the national numbers `species` as the other flags' hex."""
    nbytes = len(dex.get("owned") or "") // 2
    mask = sum(1 << (n - 1) for n in species if n and 0 < n <= nbytes * 8)
    return mask.to_bytes(nbytes, "little").hex()


def _regional(game):
    """(key, national numbers in the game's order, how they are numbered, the first number) of the game's own list."""
    name, gen = game.name, game.gen
    if gen == 1:
        return "kanto", list(range(1, 152)), "national", 1
    if gen == 2:
        rom, at = games.rom_path(name).read_bytes(), games.rom_offset(name, "NewPokedexOrder")
        order = list(rom[at:at + 251])
        if sorted(order) != list(range(1, 252)):
            raise ValueError("NewPokedexOrder")
        return "johto", order, "national", 1
    if gen == 3:
        if games.GAMES[name]["game3"] == "frlg":
            return "kanto", list(range(1, 152)), "national", 1
        hoenn = {}
        for e in json.loads((games.DATA / "gen3" / "species.json").read_text(encoding="utf-8")):
            h, n = e.get("hoenn_dex_number") or 0, e.get("national_dex_number") or 0
            if 0 < h <= 202 and 0 < n <= 386:   # (the numbers after 202: the national list in Hoenn's order)
                hoenn.setdefault(h, n)
        return "hoenn", [hoenn[h] for h in sorted(hoenn)], "own", 1
    rom = rom4.Rom(games.rom_path(name))
    if gen == 4:
        hgss = getattr(game.r, "family", "") == "hgss"
        data = rom.file("a/0/7/4" if hgss else "application/zukanlist/zkn_data/zukan_data.narc")
        files = rom4.narc(data) if data else []
        # (file 12 in all of them; looked for by its look anyway: the starters first, every number once)
        for blob in files[12:13] + files:
            v = np.frombuffer(blob[:len(blob) // 2 * 2], "<u2").tolist()
            if 100 <= len(v) <= 300 and v[0] == (152 if hgss else 387) and len(set(v)) == len(v) and max(v) <= 493:
                return ("johto" if hgss else "sinnoh"), v, "own", 1
        raise ValueError("regional list")
    data = rom.file("a/0/1/6")
    files = rom4.narc(data) if data else []
    v = np.frombuffer(files[-1][:len(files[-1]) // 2 * 2], "<u2").tolist() if files else []
    by_place = sorted((u, n) for n, u in enumerate(v) if 0 < n <= 649 and u != 999)
    if len(v) < 650 or not by_place or [u for u, _ in by_place] != list(range(len(by_place))):
        raise ValueError("Unova list")
    return "unova", [n for _, n in by_place], "own", 0


def _gen3_names():
    """National number -> {"E", "F", "J"...} of data/gen3/species.json, its placeholder entries skipped (the first
    entry is a "??????????" numbered 151: icons.names gives that one for Mew)."""
    out = {}
    for e in json.loads((games.DATA / "gen3" / "species.json").read_text(encoding="utf-8")):
        n, nm = e.get("national_dex_number") or 0, e.get("localised_names") or {}
        if 0 < n <= 386 and n not in out and nm.get("E", "?").strip("?？"):
            out[n] = nm
    return out


def _names(game, size):
    """[None, [French, English(, Japanese)] per national number]: the team cards' names (data/gen3 up to 386, the
    DS ROM's own list and what lang learned from the other-language ROM after)."""
    jp = bool(getattr(game.r, "jp", False))
    rom = ((getattr(game.r, "names", None) if game.gen >= 4 else None) or {}).get("species") or []
    gen3 = _gen3_names()
    out = [None]
    for n in range(1, size + 1):
        nm = gen3.get(n) or icons.names(n) if n <= 386 else {}
        if not nm.get("F") and n < len(rom) and rom[n]:
            nm = lang.names("species", rom[n])
        row = [nm.get("F") or nm.get("E") or "?", nm.get("E") or nm.get("F") or "?"]
        if jp:
            row.append(nm.get("J") or row[1])
        out.append(row)
    return out


def book(game):
    """The game's lists for the window: written once to data/icons/<game>/dex/dex.json (again when VERSION
    changes); {"file", "size", "regional", "masks"} kept for the peeks."""
    if game.name in _BOOKS:
        return _BOOKS[game.name]
    _BOOKS[game.name] = None   # (a ROM that cannot be read is not read again at every peek)
    size = NATIONAL[game.gen]
    key, order, numbers, first = _regional(game)
    lists = {key: {"order": order, "numbers": numbers, "first": first}}
    if game.gen >= 3:
        lists["national"] = {"order": list(range(1, size + 1)), "numbers": "national", "first": 1}
    path = games.DATA / "icons" / game.name / "dex" / "dex.json"
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    folder = str(games.DATA / "icons" / game.name)   # (the window reads <folder>/<national number>.png)
    if old.get("v") != VERSION or old.get("lists") != lists or old.get("icons") != folder:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        entries, show = _entries(game, size)
        tmp.write_text(json.dumps({"v": VERSION, "game": game.name, "icons": folder, "names": _names(game, size),
                                   "lists": lists, "entries": entries, "show": show,
                                   "types": _types(game, size, entries), "forms": forms.names(game)},
                                  ensure_ascii=False),
                       encoding="utf-8")
        tmp.replace(path)
    masks = {k: sum(1 << (n - 1) for n in v["order"]) for k, v in lists.items()}
    _BOOKS[game.name] = {"file": str(path), "size": size, "regional": key, "masks": masks}
    return _BOOKS[game.name]


LIST_NAMES = {"kanto": "de Kanto", "johto": "de Johto", "hoenn": "de Hoenn", "sinnoh": "de Sinnoh", "unova": "d'Unys",
              "national": "National"}


def text(game, arg=""):
    """`./g dex [national|regional] [pris]` for the agent: the Pokédex's counts and, in the list the game's Pokédex
    shows now (or the one asked), the species seen but not caught and the ones never seen, by their number in that
    list and their name in the ROM's language; `pris`: the caught ones instead. Saves scrolling the game's list."""
    read = getattr(game.r, "pokedex", None)
    if read is None:
        return "dex: pas de Pokédex dans ce jeu"
    try:
        flags = read()
        b = book(game) if flags else None
        if not b:
            return "dex: Pokédex illisible pour l'instant (écran titre, ou l'équipe pas encore lue)"
        data = json.loads(open(b["file"], encoding="utf-8").read())
        size = b["size"]
        owned = int.from_bytes(flags["owned"], "little") & ((1 << size) - 1)
        seen = (int.from_bytes(flags["seen"], "little") | owned) & ((1 << size) - 1)
        shown = peek(game) or {}
        key = shown.get("list") or b["regional"]
    except Exception as e:  # noqa: BLE001  (between two screens)
        return f"dex: Pokédex illisible pour l'instant ({e.__class__.__name__})"
    words = (arg or "").lower().split()
    if "national" in words and "national" in data["lists"]:
        key = "national"
    elif ("regional" in words or "régional" in words) and b["regional"] in data["lists"]:
        key = b["regional"]
    lst = data["lists"][key]
    col = {"F": 0, "E": 1, "J": 2}.get(games.GAMES[game.name].get("lang"), 1)

    def name(n):
        row = data["names"][n] if n < len(data["names"]) and data["names"][n] else ["?"]
        return row[col] if col < len(row) else row[-1]

    def number(place, n):
        return place + lst["first"] if lst["numbers"] == "own" else n
    rows = [(number(i, n), n) for i, n in enumerate(lst["order"])]
    caught = [(k, n) for k, n in rows if owned >> (n - 1) & 1]
    seen_only = [(k, n) for k, n in rows if seen >> (n - 1) & 1 and not owned >> (n - 1) & 1]
    never = [(k, n) for k, n in rows if not seen >> (n - 1) & 1]
    lines = [f"Pokédex {LIST_NAMES.get(key, key)} : pris {len(caught)} / {len(rows)}, vus {len(caught) + len(seen_only)}"
             f" / {len(rows)}" + (f" (tout le National : pris {owned.bit_count()}, vus {seen.bit_count()} / {size})"
                                  if key != "national" else "")]
    fmt = lambda part: ", ".join(f"{k:03d} {name(n)}" for k, n in part) or "aucun"   # noqa: E731
    if "pris" in words or "caught" in words:
        lines.append(f"Capturés ({len(caught)}) : {fmt(caught)}")
    else:
        lines.append(f"Vus, pas capturés ({len(seen_only)}) : {fmt(seen_only)}")
        lines.append(f"Jamais vus ({len(never)}) : {fmt(never)}")
    unown = forms.text(game)   # (the Unown letters, where the game records them)
    if unown:
        lines.append(unown)
    # (the other list only where the game has two: Gen 1 / 2 have one)
    other = ("national" if key != "national" else "regional") if "national" in data["lists"] else None
    others = [w for w in (other, "pris") if w]
    lines.append("(numéros de cette liste du Pokédex ; aussi : " + ", ".join(f"./g dex {w}" for w in others) + ")")
    return "\n".join(lines)


def peek(game):
    """`peek`'s "pokedex" (see the module's text). Never raises: None when anything is not readable."""
    read = getattr(game.r, "pokedex", None)
    if read is None:
        return {"none": True}
    try:
        flags = read()
        if not flags:
            return None
        b = book(game)
        if not b:
            return None
        size = b["size"]
        full = (1 << size) - 1
        owned = int.from_bytes(flags["owned"], "little") & full
        seen = (int.from_bytes(flags["seen"], "little") | owned) & full
        shown = b["regional"]
        if "national" in b["masks"]:
            national = flags.get("national")
            if national is None or (game.gen == 4 and not national):
                # (no flag known, or a guessed one: a species out of the regional list says the National Pokédex)
                national = bool(seen & ~b["masks"][shown])
            if national:
                shown = "national"
        mask, nbytes = b["masks"][shown], (size + 7) // 8
        return {"file": b["file"], "list": shown,
                "owned": owned.to_bytes(nbytes, "little").hex(), "seen": seen.to_bytes(nbytes, "little").hex(),
                "owned_n": (owned & mask).bit_count(), "seen_n": (seen & mask).bit_count(),
                "size": mask.bit_count(), "owned_all": owned.bit_count(), "seen_all": seen.bit_count()}
    except Exception:  # noqa: BLE001  (between two screens, a ROM not read: no tab this time)
        return None

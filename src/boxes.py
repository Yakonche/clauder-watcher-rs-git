"""The PC's boxes: what `Game.peek` gives as "boxes" (the window's "Boîte" tab) and the agent's `./g box ...`.

Each reader has `boxes()` (None when not readable), the same schema in every generation:
    {"current": index of the game's current box, "capacity": places per box,
     "boxes": [{"name": the box's name as the game has it, "mons": [None | {"slot", "species", "dex", "level", "nick",
               "uid", "gender": 0 / 1 / None, "shiny", "item", "egg"(, "form": forms.py)}, ...]}, ...]}
(Gen 1 / 2: a box is a list, its Pokémon always at the first places; Gen 3 to 5: a grid of 6 columns. The file's
"grid": the columns the window's places take, 6, or 5 for a box of 20 places; the window also has the list.)

Per peek (small: it runs several times a second): {"file", "stamp", "current", "count", "boxes", "capacity"};
the whole content is written to runtime/boxes-<game>.json only when it changes (`stamp`: its checksum), the window
reading that file again when the stamp changes. {"none": true} for Mystery Dungeon (no PC boxes), None when not
readable (title screen, between two screens).

The agent: `./g box` (the current box), `./g box <n>`, `./g box all` (a line per box), `./g box goto <place>` (the
storage screen's cursor moved there by the buttons, from the cursor read in memory: readers with
`storage_cursor()`).
"""
import json
import zlib
from functools import lru_cache

import games
import icons
import lang
import menus

# the storage screen's cursor (menus.Menu): a box's grid (6 a row, a row wraps round, up / down first), the team panel
# (6 places and RETOUR, round), Gen 1 / 2's list (up / down)
BOX = menus.Menu(cols=6, wrap_x=True, order="yx")
PARTY = menus.Menu(7, wrap=True)
LIST = menus.Menu()

VERSION = 1
_LAST = {}   # game -> (content key, stamp, written file's summary)
_SHINY = {}   # game -> the national numbers of the shiny Pokémon in the boxes (eggs left out), as last read
_FORMS = {}   # game -> {(national number, form, shiny)} of the boxes' Pokémon (eggs left out), as last read


def shiny_dex(game):
    """The species of the shiny Pokémon in the PC's boxes, as last read (the window's Pokédex: its shiny mark)."""
    return _SHINY.get(game.name, set())


def form_rows(game):
    """(national number, form, shiny) of the Pokémon in the PC's boxes, as last read (the window's Pokédex: the
    forms the player has; forms.peek)."""
    return _FORMS.get(game.name, set())


@lru_cache(None)
def _species_names():
    """National number -> {"F", "E", "J"} (data/gen3/species.json up to 386, its placeholder entries skipped: the
    first entry is a "??????????" numbered 151, which icons.names gives for Mew)."""
    out = {}
    for e in json.loads((games.DATA / "gen3" / "species.json").read_text(encoding="utf-8")):
        n, nm = e.get("national_dex_number") or 0, e.get("localised_names") or {}
        if 0 < n <= 386 and n not in out and nm.get("E", "?").strip("?？"):
            out[n] = nm
    return out


def mon_text(m, item=True):
    """A Pokémon in a few words, for the agent: species, level, gender, nickname, item (unless `item` is false: the
    list of all the boxes), shiny; an egg is an egg."""
    if not m:
        return "vide"
    if m.get("egg"):
        return "ŒUF"
    s = f"{m.get('species', '?')} N{m.get('level', '?')}" + {0: " ♂", 1: " ♀"}.get(m.get("gender"), "")
    nick = m.get("nick") or ""
    if nick and nick.upper() != str(m.get("species", "")).upper():
        s += f" « {nick} »"
    if item and m.get("item"):
        s += f" objet {m['item']}"
    if m.get("shiny"):
        s += " chromatique"
    return s


def _none(game):
    """No PC boxes in this game (Mystery Dungeon)."""
    return type(game.r).__module__ == "ram_pmd"


def _read(game):
    read = getattr(game.r, "boxes", None)
    return read() if read else None


def _content(game, b):
    """The file's content: the reader's boxes, each Pokémon with its icon and its names in French and English
    (Japanese too for the Japanese Green), the item's too."""
    jp = bool(getattr(game.r, "jp", False))
    boxes = []
    for box in b["boxes"]:
        mons = []
        for m in box["mons"]:
            if not m:
                mons.append(None)
                continue
            mons.append(_mon_row(game, m, jp))
        boxes.append({"name": box["name"], "mons": mons})
    return {"v": VERSION, "game": game.name, "gen": game.gen, "current": b["current"], "capacity": b["capacity"],
            "grid": 6 if b["capacity"] % 6 == 0 else 5, "boxes": boxes}


def species_names(m):
    """{"F", "E"(, "J")}: a stored Pokémon's species in each language."""
    dex = m.get("dex") or 0
    return (_species_names().get(dex) if dex <= 386 else None) or lang.names("species", m.get("species", ""))


def _mon_row(game, m, jp):
    """_content, one Pokémon of a box: the reader's row with its icon, its names and its item's."""
    dex = m.get("dex") or 0
    nm = species_names(m)
    row = dict(m, name_fr=nm.get("F") or m.get("species"), name_en=nm.get("E") or m.get("species"),
               icon=icons.path(game.name, dex, m.get("shiny")) if dex else None)
    if jp:
        row["name_jp"] = nm.get("J") or row["name_en"]
    if m.get("item"):
        it = lang.names("items", m["item"])
        row["item_fr"], row["item_en"] = it.get("F") or m["item"], it.get("E") or m["item"]
        icon = game.item_icon(m["item"])
        if icon:
            row["item_icon"] = icon
    lang.dress_blocks(row, jp)   # (the bubble is a team card: its moves, ability, nature in each language)
    return row


def peek(game):
    """`peek`'s "boxes" (see the module's text). Never raises: None when anything is not readable."""
    if _none(game):
        return {"none": True}
    try:
        b = _read(game)
        if not b:
            return None
        # (a cheap key of what the window shows: the file is built and written only when it changes)
        key = (b["current"], b["capacity"], tuple(
            (box["name"], tuple(m and (m.get("uid"), m.get("species"), m.get("level"), m.get("nick"), m.get("item"),
                                       m.get("egg"), m.get("shiny"), m.get("gender"), m.get("exp"), m.get("hp"),
                                       m.get("form"),
                                       tuple((v.get("name"), v.get("pp"), v.get("max_pp")) for v in m.get("moves") or ()))
                                for m in box["mons"]))
            for box in b["boxes"]))
        old = _LAST.get(game.name)
        if not old or old[0] != key:
            _SHINY[game.name] = {m.get("dex") for box in b["boxes"] for m in box["mons"]
                                 if m and m.get("shiny") and not m.get("egg") and m.get("dex")}
            _FORMS[game.name] = {(m.get("dex"), m.get("form", 0), bool(m.get("shiny"))) for box in b["boxes"]
                                 for m in box["mons"] if m and not m.get("egg") and m.get("dex")}
            text = json.dumps(_content(game, b), ensure_ascii=False)
            path = games.RUNTIME / f"boxes-{game.name}.json"
            tmp = path.with_suffix(".tmp")
            tmp.write_text(text, encoding="utf-8")
            tmp.replace(path)
            count = sum(1 for box in b["boxes"] for m in box["mons"] if m)
            old = _LAST[game.name] = (key, {"file": str(path), "stamp": zlib.crc32(text.encode()),
                                            "current": b["current"], "count": count, "boxes": len(b["boxes"]),
                                            "capacity": b["capacity"]})
        return old[1]
    except Exception:  # noqa: BLE001  (between two screens, a box not readable: no tab this time)
        return None


# --- the agent's ./g box ------------------------------------------------------------------------------------------
def _ranges(nums):
    """[1, 2, 3, 7] -> "1-3, 7"."""
    out, i = [], 0
    while i < len(nums):
        j = i
        while j + 1 < len(nums) and nums[j + 1] == nums[j] + 1:
            j += 1
        out.append(str(nums[i]) if i == j else f"{nums[i]}-{nums[j]}")
        i = j + 1
    return ", ".join(out)


def _place(game, k):
    """A place (0-based) as the storage screen lays it out."""
    if game.gen >= 3:
        return f"place {k + 1} (rangée {k // 6 + 1}, colonne {k % 6 + 1})"
    return f"place {k + 1} ({k + 1}e ligne de la liste)"


def box_text(game, b, k):
    box = b["boxes"][k]
    mons = [m for m in box["mons"] if m]
    free = [i + 1 for i, m in enumerate(box["mons"]) if not m]
    if game.gen < 3:   # (a list: its Pokémon at the first places, the free places after them)
        free = list(range(len(mons) + 1, b["capacity"] + 1))
    cur = " (la boîte actuelle du jeu)" if k == b["current"] else ""
    lines = [f"boîte {k + 1}/{len(b['boxes'])} « {box['name']} »{cur} : {len(mons)} Pokémon / {b['capacity']}, "
             f"{len(free)} place(s) libre(s){' (' + _ranges(free) + ')' if free and mons else ''}"]
    if game.gen >= 3:
        lines.append(f"  (grille de 6 colonnes x {b['capacity'] // 6} rangées comme à l'écran : place = 6 x (rangée - 1)"
                     " + colonne ; la rangée 1 est en haut)")
    else:
        lines.append("  (une liste comme à l'écran du PC : la place n est la n-ième ligne, sans trou)")
    for i, m in enumerate(box["mons"]):
        if m:
            lines.append(f"  {_place(game, i)} : {mon_text(m)}")
    return "\n".join(lines)


def held_line(b):
    """`./g box all`'s last line: the stored Pokémon holding an item, and where (its list leaves the items out, so
    an Amulet Coin forgotten in a box shows here)."""
    held = [f"boîte {k + 1} place {i + 1} {mon_text(m)}" for k, box in enumerate(b["boxes"])
            for i, m in enumerate(box["mons"]) if m and m.get("item")]
    return "objets tenus dans les boîtes : " + (" ; ".join(held) if held else "aucun")


def text(game, arg=""):
    """`./g box [n|all]` as text (French, for the agent)."""
    if _none(game):
        return "box: pas de boîtes de PC dans Donjon Mystère"
    try:
        b = _read(game)
    except Exception:  # noqa: BLE001
        b = None
    if not b:
        return "box: boîtes illisibles pour l'instant (écran titre, intro, ou pas encore lues dans ce jeu)"
    n = len(b["boxes"])
    arg = (arg or "").strip().lower()
    if arg in ("all", "tout", "toutes"):
        lines = [f"{n} boîtes de {b['capacity']} places, boîte actuelle du jeu : {b['current'] + 1} ; "
                 f"{sum(1 for box in b['boxes'] for m in box['mons'] if m)} Pokémon en tout :"]
        empty = []   # (empty boxes in a row: one line for them)

        def flush():
            if empty:
                lines.append(f"  boîte {empty[0] + 1} : vide" if len(empty) == 1 else
                             f"  boîtes {empty[0] + 1} à {empty[-1] + 1} : vides")
                empty.clear()
        for k, box in enumerate(b["boxes"]):
            mons = [m for m in box["mons"] if m]
            cur = " (actuelle)" if k == b["current"] else ""
            if not mons and not cur:
                empty.append(k)
                continue
            flush()
            body = ", ".join(mon_text(m, item=False) for m in mons) if mons else "vide"
            lines.append(f"  boîte {k + 1} « {box['name']} »{cur} : {len(mons)}/{b['capacity']} : {body}")
        flush()
        if game.gen > 1:   # (Gen 1: no held items)
            lines.append(held_line(b))
        return "\n".join(lines)
    if not arg:   # (the box the storage screen shows, when it is open: a DS game writes its current box on closing)
        k = b["current"]
        try:
            shown = getattr(game.r, "storage_cursor", lambda: None)() if game.gen == 3 else (
                game.r.storage_screen() if game.gen >= 4 and hasattr(game.r, "storage_screen") else None)
            if isinstance(shown, dict) and isinstance(shown.get("box"), int) and 0 <= shown["box"] < n:
                k = shown["box"]
        except Exception:  # noqa: BLE001  (not readable: the game's current box)
            pass
    elif arg.isdigit() and 1 <= int(arg) <= n:
        k = int(arg) - 1
    else:
        return f"box: boîte inconnue {arg!r} : ./g box (la boîte actuelle), ./g box <1-{n}>, ./g box all"
    return box_text(game, b, k)


def _ds_cursor(game):
    """The DS readers' storage screen (ram4 / ram5 `storage_screen()`: a dict) as `storage_cursor()` gives it: the
    box's grid only (their team panel is laid out otherwise: two columns), the buttons below it, the title above."""
    d = game.r.storage_screen()
    if not isinstance(d, dict):
        return None
    if d.get("screen") != "box":
        return {"state": "menu" if d.get("screen") in ("menu", "question", "box_list") else "busy", "pos": 0}
    cur = d.get("cursor") or {}
    place = cur.get("place")
    area = "box" if place == "box" else "party" if place == "party" else "title" if place == "title" else "buttons"
    return {"state": "main", "area": area, "pos": cur.get("slot") or 0 if area == "box" else 0, "ds": True}


def goto(game, where):
    """`./g box goto <place>` (a box place, 1-based) or `./g box goto equipe <k>`: the storage screen's cursor moved
    there with the arrows, read again after each press; the answer says where it is."""
    read = getattr(game.r, "storage_cursor", None)
    if read is None and callable(getattr(game.r, "storage_screen", None)) and game.gen >= 4:
        read = lambda: _ds_cursor(game)   # noqa: E731
    if read is None:
        return "box goto: pas disponible dans ce jeu (utilise les flèches avec press)"
    words = (where or "").lower().replace("équipe", "equipe").split()
    party = bool(words) and words[0] in ("equipe", "party", "e")
    if party and game.gen >= 4:
        return "box goto: l'équipe se parcourt avec les flèches ici (ligne menu: : la case du curseur)"
    nums = [w for w in words if w.isdigit()]
    if not nums:
        return "box goto: dis où : ./g box goto <place> (dans la boîte), ./g box goto equipe <1-6>"
    want = int(nums[0]) - 1
    gone = [0]

    def look():
        """The cursor ({"state", "area", "pos", ...}), WAIT while the screen moves, a Stop when it is not there."""
        c = read()
        if not c and gone[0] < 2:   # (between two screens: once more a little later)
            gone[0] += 1
            game.tick(10)
            return menus.WAIT
        if not c:
            return menus.Stop("box goto: l'écran des boîtes du PC n'est pas ouvert")
        if c["state"] == "busy":   # (the screen is moving: the party sliding in, a Pokémon put down)
            game.tick(10)
            return menus.WAIT
        if c["state"] != "main":
            return menus.Stop("box goto: un menu ou une question est ouvert sur la boîte : ferme-le d'abord (\"b\")")
        return c

    def there(c):
        if c.get("kind") == "list":   # (Gen 1 / 2: a list, up / down only)
            return c["pos"] == want
        if party:
            return c.get("area") == "party" and 0 <= want <= 6 and c["pos"] == want
        return 0 <= want < c.get("capacity", 30) and c.get("area") == "box" and c["pos"] == want

    def way(c):
        """The next key toward the place, or a Stop (a place that is not there, the wrong panel shown)."""
        area, pos = c.get("area"), c["pos"]
        if c.get("kind") == "list":
            if want >= c.get("count", 99):
                return menus.Stop(f"box goto: la liste n'a que {c.get('count')} ligne(s)")
            return menus.plan(LIST, pos, want)
        if party:
            if area != "party":
                return menus.Stop("box goto: l'équipe n'est pas affichée (bouton ÉQUIPE sous la boîte, ou mode déposer)")
            if not 0 <= want <= 6:
                return menus.Stop("box goto: équipe 1 à 6 (7 = le bouton RETOUR)")
            return menus.plan(PARTY, pos, want)
        cap = c.get("capacity", 30)
        if not 0 <= want < cap:
            return menus.Stop(f"box goto: place 1 à {cap}")
        if area == "party":
            return menus.Stop("box goto: l'équipe est affichée, pas la boîte (\"b\" ou le bouton RETOUR la ferme ; en "
                              "mode déposer, la boîte ne se parcourt pas)")
        if area == "title":
            return "down"
        if area == "buttons":
            return "up"
        return menus.plan(BOX, pos, want)
    # (stay: an area of none of these names on the place asked, the row's way round: right, as before)
    res = menus.drive(look, lambda k: game.press(k, hold=10, after=8), tries=60, step=way, done=there, stay="right",
                      stuck=3, same=lambda c: (c.get("area"), c["pos"]))   # (a press as press "up": one cursor move)
    if res.why == "stop":
        return res.said
    if res.why == "stuck":
        return f"box goto: le curseur ne bouge plus ({res.at.get('area')} {res.at['pos'] + 1}) : regarde l'image"
    if res:
        if res.at.get("kind") == "list":
            return f"box goto: curseur sur la {want + 1}e ligne de la liste"
        return f"box goto: curseur sur l'équipe {want + 1}" if party else f"box goto: curseur en {_place(game, want)}"
    return "box goto: pas arrivé après 60 appuis : regarde l'image"


def command(game, cmd):
    """The server's `box` op: {"arg": "" | "<n>" | "all" | "goto ..."}."""
    arg = str(cmd.get("arg") or "").strip()
    if arg.lower().startswith("goto"):
        return goto(game, arg[4:])
    return text(game, arg)

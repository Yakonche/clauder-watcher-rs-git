"""Pokémon Mystery Dungeon, Explorers of Sky (DS, European ROM C2SP) and Red Rescue Team (GBA): what a dungeon floor
holds, read in memory, and the commands that use it (walk, goto, map). Outside a dungeon nothing is read: the game
is played from the picture.

Explorers of Sky

Addresses and structures: the pmdsky-debug project (symbols of the European version, headers/types/dungeon_mode).
- DUNGEON_PTR (0x02354138) points to the dungeon while one is being explored: its number (+0x748) and floor
  (+0x749), a table of pointers to the floor's 56 x 32 tiles (+0xD2E4), the table of everything on the floor
  (+0x12B28: 20 monsters, 64 items, 64 traps).
- a tile (20 bytes): flags (bits 0-1: 0 wall, 1 floor, 2 water or lava, 3 void; bit 9: stairs), the monster
  on it (+0xC), the item or trap on it (+0x10).
- an entity (184 bytes): kind (1 monster, 2 trap, 3 item), x and y (+4, +6), its own data (+0xB4). A monster's
  data: species (+2), not of the team (+6), leader (+7), level (+0xA), HP (+0x10), max HP (+0x12 plus +0x16).
  An item's data: quantity (+2), number (+4).
Names come from the ROM's own French texts (MESSAGE/text_f.str), found there by known neighbours.

Red Rescue Team (structures: the pret/pmd-red project, include/structs/str_dungeon.h, dungeon_entity.h, map.h)
- the dungeon is one block of the game's heap (in the 256 KB work RAM), found by its shape: a table of 56 x 32
  pointers (+0xE8C0), each to the next 24-byte tile of the block's own tile array (+0x3A18). The game's variable
  that points to it (gDungeon, reset to 0 when the dungeon ends) is then looked for and kept: it says whether a
  dungeon is still going on.
- its number and floor (+0x644, +0x645), the monsters (20 pointers at +0x135CC), items (64 at +0x1361C) and traps
  (64 at +0x1371C).
- a tile: the same flags as in Sky. An entity (116 bytes): kind, x and y (+4, +6), visible (+0x20), its own data
  (+0x70). A monster's data: species (+2), not of the team (+6), leader (+7), level (+9), HP (+0xE), max HP
  (+0x10). An item's data: quantity (+1), number (+2).
Names: the ROM has one table of pointers per language (424 species, 240 items), found by a known name.
"""
import json
import re
import struct
import time
from collections import deque

import numpy as np

import games
import lang
import rom4
from ram4 import OPTION_WORDS, RAM0, RAM_LEN, BlindReader, option_item

DUNGEON_PTR = 0x02354138
D_ID, D_FLOOR, D_TILES, D_TABLE = 0x748, 0x749, 0xD2E4, 0x12B28
T_MONSTERS, T_ITEMS, T_TRAPS = 0x50, 0xA0, 0x1A0
W, H = 56, 32
STEP = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
# a diagonal step: both buttons at once; a wall's corner cannot be cut (water's and lava's can)
DIAGONAL = {"up+left": (-1, -1), "up+right": (1, -1), "down+left": (-1, 1), "down+right": (1, 1)}
WAYS = {**STEP, **DIAGONAL}
TEXTS = ("MESSAGE/text_f.str", "MESSAGE/text_e.str")


def str_names(rom_path, code):
    """{"species": [...], "items": [...], "moves": [...]} from the game's string table (an array of offsets, then
    the strings), the French one, and under "langs" the same for each language read ("fr", "en": the European
    ROM has both); kept in runtime/textes-<code>.json. A list is empty when its place in the table was not
    recognised."""
    cache = games.RUNTIME / f"textes-{code}.json"
    try:
        got = json.loads(cache.read_text(encoding="utf-8"))
        if got.get("v") == 4:
            return got
    except (OSError, ValueError):
        pass
    out = {"v": 4, "species": [], "items": [], "moves": [], "langs": {}}
    try:
        rom = rom4.Rom(rom_path)
        for lang_code, path in zip(("fr", "en"), TEXTS):
            data = rom.file(path) or b""
            n = struct.unpack_from("<I", data, 0)[0] // 4 if len(data) > 4 else 0
            offs = struct.unpack_from(f"<{n}I", data, 0) if n else ()
            strs = [data[a:data.index(b"\0", a)].decode("cp1252", "replace").replace("\u00bd", "\u2642").replace("\u00be", "\u2640")
                    for a in offs if a < len(data)]   # (the font's ♂ / ♀: 0xBD / 0xBE, "Nidoran½")
            low = [s.lower() for s in strs]
            got = {"species": [], "items": [], "moves": []}
            for i in range(len(low) - 600):
                if low[i] in ("bulbizarre", "bulbasaur") and low[i + 1] in ("herbizarre", "ivysaur") and not got["species"]:
                    got["species"] = strs[i - 1:i + 599]          # species 0 is the nameless one
                if low[i] in ("baie oran", "oran berry") and low[i + 39] in ("pomme", "apple") and not got["items"]:
                    got["items"] = strs[i - 70:i + 1400 - 70]
                if low[i] in ("queue de fer", "iron tail") and low[i + 2] in ("bâillement", "yawn") and not got["moves"]:
                    got["moves"] = strs[i - 1:i + 559]             # move 0 is "none"
            if got["species"]:
                out["langs"][lang_code] = got
        first = out["langs"].get("fr") or out["langs"].get("en") or {}
        out.update({k: first.get(k, []) for k in ("species", "items", "moves")})
    except (OSError, ValueError, struct.error, IndexError):
        pass
    if out["species"]:
        games.RUNTIME.mkdir(exist_ok=True)
        cache.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


def rom_names(rom_path, code):
    """Red Rescue Team: {"species": [...], "items": [...], "moves": [...]} from the ROM's tables of name pointers,
    the French one when the ROM has it, else the English one, and under "langs" the same for each of the two
    ("fr", "en") the ROM has; kept in runtime/textes-<code>.json."""
    cache = games.RUNTIME / f"textes-{code}.json"
    try:
        got = json.loads(cache.read_text(encoding="utf-8"))
        if got.get("v") == 6:
            return got
    except (OSError, ValueError):
        pass
    out = {"v": 6, "species": [], "items": [], "moves": [], "langs": {}}
    try:
        with open(rom_path, "rb") as f:
            rom = f.read()

        def text(at):
            v = struct.unpack_from("<I", rom, at)[0] - 0x08000000
            if not 0 <= v < len(rom):
                return ""
            s = rom[v:rom.index(b"\0", v)].replace(b"\x83\xbf\x83\xc4", "Poké".encode("cp1252")).decode("cp1252", "replace")
            s = re.sub(r"~([0-9A-Fa-f]{2})", lambda m: chr(int(m.group(1), 16)), s)   # ~27 = an apostrophe
            s = s.replace("\u00bd", "\u2642").replace("\u00be", "\u2640")            # the font's ♂ / ♀ (0xBD / 0xBE)
            return re.sub(r"^(#[A-Za-z]|\{[^}]*\})+", "", s)                             # a picture before the name

        def table(known, index, count):
            for word in known:
                at = rom.find(word + b"\0")
                while at >= 0:   # (the same words may end a longer text first: that one has no pointer)
                    p = rom.find(struct.pack("<I", 0x08000000 + at))
                    while p >= 0 and p % 4:
                        p = rom.find(struct.pack("<I", 0x08000000 + at), p + 1)
                    if p >= 4 * index:
                        return [text(p + 4 * (k - index)) for k in range(count)]
                    at = rom.find(word + b"\0", at + 1)
            return []

        for code, (species, item, move) in (("fr", (b"Bulbizarre", b"Baie Oran", b"Queue de Fer")),
                                            ("en", (b"Bulbasaur", b"Oran Berry", b"Iron Tail"))):
            got = {"species": table((species,), 1, 424), "items": table((item,), 55, 240), "moves": table((move,), 1, 413)}
            if got["species"]:
                out["langs"][code] = got
        first = out["langs"].get("fr") or out["langs"].get("en") or {}
        out.update({k: first.get(k, []) for k in ("species", "items", "moves")})
    except (OSError, ValueError, struct.error):
        pass
    if out["species"]:
        games.RUNTIME.mkdir(exist_ok=True)
        cache.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


class SkyReader(BlindReader):
    # where things are: the console's RAM, in the dungeon, in an entity, in a monster's and an item's data
    BASE, LEN = RAM0, RAM_LEN
    D_ID, D_FLOOR, D_TILES = D_ID, D_FLOOR, D_TILES
    D_MONSTERS, D_ITEMS, D_TRAPS = D_TABLE + T_MONSTERS, D_TABLE + T_ITEMS, D_TABLE + T_TRAPS
    E_DATA = 0xB4
    M_LEVEL, M_HP, M_MAX = 0xA, 0x10, (0x12, 0x16)
    M_MOVES, MV_ID, MV_PP = 0x124, 4, 6     # four moves of 8 bytes: in use (bit 0), ..., its number (u16), PP left
    M_BELLY, M_HELD = 0x146, 0x62           # belly then its most, 4 bytes each (a whole number, then thousandths)
    I_QTY, I_ID = (2, 2), (4, 2)
    SPECIES = 600   # (then the same species again, female)
    OUTSIDE = "DS : hors donjon, lecture à l'image"
    MENU_KEY, TURN_KEY = "x", "y"   # the dungeon's menu; held with a direction: turn without a step
    # a monster's status (pmdsky-debug: struct statuses at +0xA9 in a monster's data): one byte per family, then
    # its turns left: sleep +0xBD, burn +0xBF, freeze +0xC4, cringe +0xD0, blinker +0xF1
    M_STATUS = ((0xBD, {1: "endormi", 2: "insomniaque", 3: "endormi (cauchemar)", 4: "bâille (va s'endormir)", 5: "endormi (sieste)"}),
                (0xBF, {1: "brûlé", 2: "empoisonné", 3: "gravement empoisonné", 4: "paralysé"}),
                (0xC4, {1: "gelé", 2: "immobilisé", 3: "ligote un ennemi", 4: "ligoté", 5: "enraciné", 6: "pétrifié",
                        7: "étreint"}),
                (0xD0, {1: "apeuré", 2: "confus", 3: "en pause", 4: "tétanisé", 5: "provoqué", 6: "sous Encore",
                        7: "amoureux"}),
                (0xF1, {1: "aveuglé", 2: "louche"}))
    ASLEEP = ("endormi", "endormi (cauchemar)", "endormi (sieste)")
    D_IDLE = 0x11                   # in the dungeon: 1 while the game waits for the leader's key, 0 while a turn plays
    MOVE_CURSOR = 0x020B079A        # (European ROM) the row the moves list's cursor is on: it opens where it was left
    # (European ROM) the same for the dungeon's menu and the "for whom?" list; the items list's is not known: its
    # arrow is looked for on the picture (bottom screen: a few yellow pixels at x 10..27, rows 16 pixels apart)
    MENU_CURSOR, WHO_CURSOR, ITEM_CURSOR, ITEM_ROWS = 0x022AB5AD, 0x022AB5B3, None, 8
    ARROW = (10, 28, 36.5, 16)      # the items list's arrow: x from, x to, the first row's y, a row's height
    MENU_EDGE = (9, 212, 292)       # the dungeon's menu on the picture: a column of its left edge (x, y from, y to)

    def __init__(self, name, emu):
        super().__init__(name, emu)
        try:
            self.names = str_names(games.rom_path(name), games.GAMES[name]["header"])
        except Exception:  # noqa: BLE001
            self.names = {"species": [], "items": [], "moves": []}
        self.lang_looked = 0.0
        self.learn_both()

    # a move's target and range (pmdsky-debug: struct move_data, 26 bytes; BALANCE/waza_p.bin, the table found by
    # its moves' own numbers at +0x16): the u16 at +4, target in its low 4 bits, range in the next 4
    moves_data = None

    def move_range(self, mid):
        """(target, range) of the move `mid`, None when not known."""
        if self.moves_data is None:
            self.moves_data = (b"", 0)
            try:
                data = rom4.Rom(games.rom_path(self.name)).file("BALANCE/waza_p.bin") or b""
                for s in range(0, len(data) - 26 * 20, 2):
                    if all(struct.unpack_from("<H", data, s + 0x16 + 26 * k)[0] == k for k in range(1, 20)):
                        self.moves_data = (data, s)
                        break
            except (OSError, ValueError, struct.error):
                pass
        data, s = self.moves_data
        at = s + 26 * mid
        if not data or mid <= 0 or at + 26 > len(data) or struct.unpack_from("<H", data, at + 0x16)[0] != mid:
            return None
        v = struct.unpack_from("<H", data, at + 4)[0]
        return v & 15, v >> 4 & 15

    def learn_both(self):
        """The window's French / English switch: the game's names in both languages, when the ROM has both."""
        langs = self.names.get("langs") or {}
        if "fr" in langs and "en" in langs:
            for kind in ("species", "moves", "items"):
                lang.learn(kind, langs["fr"][kind], langs["en"][kind])

    def item_slug(self, name):
        """The English name of an item, as PokeAPI's pictures are named ("oran-berry"); None when not known."""
        en = (self.names.get("langs") or {}).get("en", {}).get("items") or []
        try:
            n = self.names["items"].index(name)
        except (KeyError, ValueError):
            return None
        e = en[n] if n < len(en) else ""
        return re.sub(r"[^a-z0-9]+", "-", e.lower().replace("'", "").replace(".", "")).strip("-") or None

    def language(self):
        """The names of the language the game is played in (the European ROMs follow the console's, or ask it):
        the one whose species names are the most in memory now (the team's names, the texts said). At most every
        5 s."""
        langs = self.names.get("langs") or {}
        now = time.monotonic()
        if len(langs) < 2 or now - self.lang_looked < 5:
            return
        self.lang_looked = now
        if getattr(self, "lang_pat", (None,))[0] is not langs:   # (one pattern of all the names, built once)
            owner = {}   # name's bytes -> the languages it counts for (the names only one language has, 5+ letters)
            for code, names in langs.items():
                others = {n for c, v in langs.items() if c != code for n in v["species"]}
                for n in names["species"]:
                    if len(n) >= 5 and n not in others:
                        owner.setdefault(n.encode("cp1252", "replace"), []).append(code)
            self.lang_pat = (langs, re.compile(b"|".join(re.escape(k) for k in sorted(owner, key=len, reverse=True))),
                             owner)
        _, pat, owner = self.lang_pat
        if not owner:   # (no name of one language only: nothing to tell them apart; an empty pattern matches everywhere)
            return
        score = dict.fromkeys(langs, 0)
        for m in pat.finditer(self.ram().tobytes()):   # (one pass over the RAM, not one per name: ~0.3 s, not ~1.3)
            for code in owner[m.group()]:
                score[code] += 1
        best = max(score, key=score.get)
        if all(score[best] > v for c, v in score.items() if c != best):
            self.names = {**self.names, **langs[best]}

    def ram(self):
        start, view = self.emu._region(self.BASE)
        return view[self.BASE - start:self.BASE - start + self.LEN]

    def u(self, a, size=4):
        o = a - self.BASE
        if not 0 <= o <= self.LEN - size:
            return 0
        return int.from_bytes(self.ram()[o:o + size].tobytes(), "little")

    def s16(self, a):
        v = self.u(a, 2)
        return v - 0x10000 if v & 0x8000 else v

    def ok(self, a):
        return self.BASE <= a < self.BASE + self.LEN - 0x400

    def dungeon(self):
        """Address of the dungeon being explored, 0 outside one."""
        d = self.u(DUNGEON_PTR)
        if not self.ok(d) or not 1 <= self.u(d + D_FLOOR, 1) <= 99:
            return 0
        return d if self.ok(self.u(d + D_TILES)) else 0

    def floor_no(self, d):
        return self.u(d + self.D_FLOOR, 1)

    def species(self, n):
        v = self.names.get("species") or []
        n %= self.SPECIES
        return v[n] if n < len(v) and v[n] else f"espèce #{n}"

    def item(self, n):
        v = self.names.get("items") or []
        return v[n] if n < len(v) and v[n] else f"objet #{n}"

    def move(self, n):
        v = self.names.get("moves") or []
        return v[n] if n < len(v) and v[n] else f"attaque #{n}"

    # --- the game's options (the window's Réglages tab) -------------------------------------------------------
    # (European ROM) one byte each from OPTIONS_AT: touch screen (+0: off, menus only, anywhere), bottom screen (+1:
    # no map, clear map, shaded map), top screen (+2: controls, team stats, text log, map and team, job), grids (+3),
    # dungeon speed (+4: regular, fast), far-off pals (+5: self, look), damage turn (+6), D-pad attack (+7), check
    # direction (+8) (off / on), frame type (+9: 1 to 5, the "Window" option of the same menu). Found by changing them
    # in the game's menu (X, Others, Options / Window) and comparing the memory; the same bytes in a dungeon. A
    # console with no save holds the game's defaults there.
    OPTIONS_AT = 0x022AB9E0
    # (id, offset, the label's string, its choices' strings: text_<lang>.str), in the order of the game's screen
    OPTION_ROWS = (("touch_screen", 0, 388, (389, 390, 391)), ("top_screen", 2, 392, (393, 394, 395, 396, 397)),
                   ("bottom_screen", 1, 398, (399, 400, 401)), ("grids", 3, 402, (403, 404)),
                   ("dungeon_speed", 4, 405, (406, 407)), ("far_off_pals", 5, 408, (409, 410)),
                   ("damage_turn", 6, 411, (412, 413)), ("dpad_attack", 7, 414, (415, 416)),
                   ("check_direction", 8, 417, (418, 419)), ("frame", 9, 424, (425, 426, 427, 428, 429)))
    OPTION_CHOICES = {"touch_screen": (("Désactivé", "Off"), ("Menus seulement", "Menus only"),
                                       ("Partout", "Anywhere")),
                      "top_screen": (("Commandes", "Controls"), ("Stats de l'équipe", "Team stats"),
                                     ("Registre des messages", "Text log"), ("Carte et équipe", "Map and team"),
                                     ("Mission", "Job")),
                      "bottom_screen": (("Pas de carte", "No map"), ("Carte transparente", "Clear map"),
                                        ("Carte opaque", "Shaded map")),
                      "dungeon_speed": (("Normale", "Regular"), ("Rapide", "Fast")),
                      "far_off_pals": (("Voir le meneur", "Self"), ("Voir l'équipier", "Look")),
                      "frame": tuple((f"Type {k}", f"Type {k}") for k in range(1, 6)),
                      **dict.fromkeys(("grids", "dpad_attack", "check_direction"), (("Non", "Off"), ("Oui", "On")))}
    # (the menu's words: Others, Options, Window)
    OPTION_MENU = (550, 551, 552)

    def shown_lang(self):
        """"fr" or "en": the language whose names the game shows (`language`), French when not known."""
        langs = self.names.get("langs") or {}
        return next((c for c in ("fr", "en") if (langs.get(c) or {}).get("species") == self.names.get("species")), "fr")

    def option_texts(self, code):
        """Every string of text_<code>.str ([] when not the expected file); its button marks as the game draws
        them ([M:B8]: the D-pad)."""
        cache = self.__dict__.setdefault("_option_texts", {})
        if code not in cache:
            cache[code] = []
            try:
                rom = rom4.Rom(games.rom_path(self.name))
                try:
                    data = rom.file(TEXTS[0 if code == "fr" else 1]) or b""
                finally:
                    rom.f.close()
                n = struct.unpack_from("<I", data, 0)[0] // 4 if len(data) > 4 else 0
                strs = [data[a:data.index(b"\0", a)].decode("cp1252", "replace")
                        for a in struct.unpack_from(f"<{n}I", data, 0) if a < len(data)] if n else []
                strs = [re.sub(r"\[[^\]]*\]", "", s.replace("[M:B8]", "✚")).strip() for s in strs]
                if len(strs) > 552 and strs[425] == "1" and strs[429] == "5" and strs[387] == strs[551]:
                    cache[code] = strs
            except (OSError, ValueError, struct.error):
                pass
        return cache[code]

    def options(self):
        """The game's options as its menu shows them now (ram4.option_item lines), None when not readable."""
        try:
            code = self.shown_lang()
            s = self.option_texts(code)
            if not s or games.GAMES[self.name]["header"] != "C2SP":
                return None
            o = self.OPTIONS_AT - self.BASE
            raw = self.ram()[o:o + 10].tolist()
            items = [option_item(key, s[label], [(s[c], *self.OPTION_CHOICES.get(key, OPTION_WORDS["no_yes"])[k])
                                                 for k, c in enumerate(choices)], raw[at])
                     for key, at, label, choices in self.OPTION_ROWS]
            if any(i is None for i in items):
                return None
            others, opts, window = (s[k] for k in self.OPTION_MENU)
            return {"rom_lang": code,
                    # (short: the panel shows it on one line. B leaves without keeping anything: say so)
                    "menu": {"fr": f"X, {others}, {opts}/{window} ; garder : A",
                             "en": f"X, {others}, {opts}/{window}; keep: A"},
                    "items": items}
        except Exception:  # noqa: BLE001  (memory being rewritten: next look)
            return None

    # the team's bag and the money it carries, in a dungeon and outside (European ROM: fixed addresses): the bag's
    # slots (an item as on the floor: in use = bit 0, its quantity at I_QTY, its number at I_ID), filled from
    # the first one, and a word of money
    BAG, BAG_SLOTS, BAG_ITEM, MONEY = 0x022A4164, 50, 6, 0x022A54F8

    def bag(self):
        """[(item, quantity)] of the team's bag ([] when what is there is not a bag)."""
        o, out = self.BAG - self.BASE, []
        raw = self.ram()[o:o + self.BAG_ITEM * self.BAG_SLOTS].tobytes()
        known = len(self.names.get("items") or []) or 1400
        for k in range(self.BAG_SLOTS):
            e = raw[self.BAG_ITEM * k:self.BAG_ITEM * (k + 1)]
            if len(e) < self.BAG_ITEM or not e[0] & 1:
                break
            n, q = (int.from_bytes(e[at:at + size], "little") for at, size in (self.I_ID, self.I_QTY))
            if not 0 < n < known:
                return []
            out.append((self.item(n), max(1, q)))
        cap = self.bag_capacity()
        return out[:cap] if cap else out

    # (European ROM) the bag's capacity (the game's GetCurrentBagCapacity): in normal play (the game mode, u8 at
    # GAME_MODE, is 2) 1 until the story gives the treasure bag (PERFORMANCE_PROGRESS_LIST, global script flag 0x4E,
    # index 2), then BAG_SIZES[the bag's level: SCENARIO_BALANCE_DEBUG, variable 0x14, when not negative, else
    # SCENARIO_BALANCE_FLAG, 0x13] (16, 24, 32, 40...). Items past it stay in RAM
    # (the first dungeon held three, its list showed one): the game neither shows nor uses them. Global script
    # variables: SCRIPT_VARS has 16 bytes each (type s16: 1 a flag, 2 / 3 u8, 4 s8, 5 u16, 6 s16, 7 / 8 a word; the
    # offset of its value from SCRIPT_VALUES, s16 +4; a flag's bit +6). The bag's name ([gadget_bag]): the texts
    # BAG_NAMES ("Inventaire à 1 objet", then "Sac à Trésor")
    GAME_MODE, SCRIPT_VARS, SCRIPT_VALUES, BAG_SIZES, BAG_NAMES = 0x020B088C, 0x0209DDF4, 0x022AB9EC, 0x020A2D58, (0x8E1, 0x8E2)

    def script_var(self, v, idx=0):
        d = self.SCRIPT_VARS + 16 * v
        typ, at, bit = self.s16(d), self.SCRIPT_VALUES + self.s16(d + 4), self.s16(d + 6)
        if typ == 1:
            bit += idx
            return self.u(at + (bit >> 3), 1) >> (bit & 7) & 1
        size = {2: 1, 3: 1, 4: 1, 5: 2, 6: 2}.get(typ, 4)
        val = self.u(at, size)
        return val - (1 << 8 * size) if typ in (4, 6, 8) and val >> (8 * size - 1) else val

    def bag_capacity(self):
        """How many items the bag holds now; None when not known (not in normal play, not Sky)."""
        if self.u(self.GAME_MODE, 1) != 2:
            return None
        if not self.script_var(0x4E, 2):
            return 1
        level = self.script_var(0x14)
        if level < 0:
            level = self.script_var(0x13)
        cap = self.u(self.BAG_SIZES + 4 * level) if 0 <= level < 8 else 0
        return cap if 0 < cap <= self.BAG_SLOTS else None

    def bag_extra(self):
        """How many items lie in the bag's RAM past its capacity (0 when none or not known)."""
        cap = self.bag_capacity()
        if not cap:
            return 0
        o, n = self.BAG - self.BASE, 0
        while n < self.BAG_SLOTS and self.ram()[o + self.BAG_ITEM * n] & 1:
            n += 1
        return max(0, n - cap)

    def money(self):
        v = self.u(self.MONEY)
        return v if v <= 9999999 else 0

    # the dialogue box, in a dungeon and outside: a structure the game makes when one opens. Its text is in it at
    # +0xB0 (all its pages: [C] ends one), +0x1C points to that text and +0x20 to where the writing is, +0x0C is
    # -1. The word at -0x0C says what it does: 0 closed (the structure stays in memory, text and all), 5 being
    # written, 8 / 9 / 10 waits for A (a pause, a page's end, the text's end), 1 a question is written (its
    # choices are another window: read on the picture). The story's talk boxes (a portrait, the speaker's name
    # then [M:T0], a colon on screen) go 5, then 7 and 1 for a frame or two, then wait in 11 / 12 / 13. +0x18 is
    # 0 or 1 in a dialogue. The narrator's lines on a black screen ("Le lendemain matin...": a box in the middle
    # of the screen, [CN] centres it) have about a thousand there (the same all along a line) and go 7, 1 (fading
    # in, 30 frames), 13 (waits for A), 2 (fading out), 0; a menu's help line has such a +0x18 too but stays in 1:
    # a box with a large +0x18 is taken only while it waits for A.
    MSG_TEXT, MSG_WAITS = 0xB0, (8, 9, 10, 11, 12, 13)
    msg_at, msg_words = 0, None

    def msg_state(self, a):
        return self.u(a - 0x0C)

    def msg_box(self):
        """Address of the open dialogue box, 0 when there is none."""
        def good(a):
            return (self.ok(a) and self.u(a + 0x1C) == a + self.MSG_TEXT and self.u(a + 0x0C) == 0xFFFFFFFF
                    and 0 < self.msg_state(a) < 32 and (self.u(a + 0x18) <= 1 or self.msg_state(a) in self.MSG_WAITS)
                    and 0 <= self.u(a + 0x20) - self.u(a + 0x1C) <= 2000
                    and self.u(a + self.MSG_TEXT, 1) >= 9)
        if self.ok(self.WIN_LIST):   # (Sky) only the box of a dialogue window on screen (its contents + TALK_BOX): a
            # closed one keeps its text and its waiting state, its freed block too until it is reused
            self.msg_at = next((a for a in (self.u(e + 0xC) + self.TALK_BOX for e in
                                            (self.WIN_LIST + self.WIN_SIZE * k for k in range(self.WIN_SLOTS))
                                            if self.u(e) == self.WIN_TALK and self.u(e + 0xB6, 1)) if good(a)), 0)
            return self.msg_at
        if good(self.msg_at):
            return self.msg_at
        u = np.frombuffer(self.ram().tobytes(), "<u4")
        if self.msg_words is None:   # (what the word +0x1C of a box at each place would be)
            self.msg_words = self.BASE + self.MSG_TEXT + 4 * np.arange(len(u) - 7, dtype=np.int64)
        self.msg_at = next((a for a in (self.BASE + 4 * int(i) for i in np.flatnonzero(u[7:] == self.msg_words)) if good(a)), 0)
        return self.msg_at

    def message(self, box=0):
        """The lines of the dialogue box's page when one is open (or of the box at `box`), [] otherwise."""
        box = box or self.msg_box()
        if not box:
            return []
        o = box + self.MSG_TEXT - self.BASE
        data = self.ram()[o:o + 2000].tobytes().split(b"\0")[0]
        # (the writing's place counts bytes: the page is found in the bytes, before a note's two become one sign)
        head = data[:self.u(box + 0x20) - self.u(box + 0x1C)].rstrip()
        if head.endswith(b"[C]") and self.msg_state(box) in self.MSG_WAITS:
            head = head[:-3]         # (it waits at the end of the page it has just written)
        raw = self.signs(data)
        pages = raw.split("[C]")
        page = pages[min(head.count(b"[C]"), len(pages) - 1)].replace("[M:T0]", ":")                # after a speaker's name
        page = page.replace("[M:T1]", "(voix)")                     # a speech bubble: someone speaks from off screen
        page = page.replace("[M:S0]", " Poké")                      # the money's sign ("Ça fera 25[M:S0].")
        page = re.sub(r"\[M:[^\]\n]*\]", "(bouton)", page)                                           # a button's picture
        page = re.sub(r"\[[^\]\n]{0,24}\]", "", page)                                                  # colours, places
        return [line.strip() for line in page.split("\n") if line.strip()]

    @staticmethod
    def signs(data):
        """The game's bytes as text (Sky): cp1252, but 0x81 0xF4 is the Shift-JIS note and 0xBD / 0xBE the male /
        female signs (the game's own "Nidoran½" / "Nidoran¾", a hatched "Pichu½")."""
        s = data.replace(b"\x81\xf4", b"\x07").decode("cp1252", "replace")
        return s.replace("\x07", "♪").replace("½", "♂").replace("¾", "♀")

    def message_waits(self):
        """The open message box has written its page and waits for A."""
        box = self.msg_box()
        return bool(box) and self.msg_state(box) in self.MSG_WAITS

    def msg_progress(self):
        """Where the box last read is written up to (it moves at each [P] pause of a long page); 0 when not known."""
        return self.u(self.msg_at + 0x20) if self.msg_at else 0

    # a question's answers: four buffers of 0x104 bytes after the box (+0x800), filled from the last one (two
    # answers: the third and the fourth), the ones not used emptied; the first may keep something else
    MSG_ANSWERS = (0x800, 0x104, 4)
    # (European ROM) the game's windows: WIN_SLOTS slots of WIN_SIZE bytes from WIN_LIST: +0 the window's code (0 =
    # a free slot), +4 its place and size in tiles (x, y, w, h), +0xC its contents; the byte +0xB6 is not 0 while it
    # is on screen (a closed one stays in the list). A choice menu (code WIN_MENU: the story's questions, the game's
    # own yes / no windows: saving, a name) keeps at MENU_ITEMS of its contents a pointer to its items (MENU_ITEM
    # bytes each: the text, then the word the game gets back; an empty text ends them), its cursor's row at
    # MENU_ROW. LAST_STRING: the last text the game loaded by its id (a pointer, then its length).
    WIN_LIST, WIN_SLOTS, WIN_SIZE, WIN_MENU = 0x022A921C, 20, 0xE0, 0x0202B8BC
    WIN_TALK, TALK_BOX = 0x0202F77C, 0x78    # a dialogue window's code; its box (msg_box) at its contents + TALK_BOX
    MENU_ITEMS, MENU_ROW, MENU_ITEM, LAST_STRING = 0x198, 0xC0, 0x104, 0x022A6330
    # (European ROM) while the game asks whether a name typed on its keyboard suits (the partner's, the team's: "Le
    # nom [string0] vous convient-il?"), a pointer to a block holding it at +0x14 (cp1252, ended by a 0); 0 before
    # (on the keyboard) and after
    TYPED_NAME, TYPED_AT = 0x020B075C, 0x14

    def typed_name(self):
        """The name a name's confirmation question asks about; "" when none is read."""
        p = self.u(self.TYPED_NAME)
        if not self.ok(p):
            return ""
        o = p + self.TYPED_AT - self.BASE
        s = self.signs(self.ram()[o:o + 0x20].tobytes().split(b"\0")[0]).strip()   # (♂ / ♀: "Pikachu½")
        return s if 0 < len(s) <= 16 and all(ord(c) >= 32 and c != "\ufffd" for c in s) else ""

    def menu(self):
        """The contents of the choice menu on screen, 0 when there is none."""
        for k in range(self.WIN_SLOTS):
            e = self.WIN_LIST + self.WIN_SIZE * k
            if self.u(e) == self.WIN_MENU and self.u(e + 0xB6, 1):
                c = self.u(e + 0xC)
                if self.ok(c) and self.ok(self.u(c + self.MENU_ITEMS)):
                    return c
        return 0

    def menu_items(self, c=0):
        """The texts of the choice menu on screen (or of the menu whose contents are at `c`), top first; [] when
        there is none."""
        c = c or self.menu()
        if not c:
            return []
        o, out = self.u(c + self.MENU_ITEMS) - self.BASE, []
        for k in range(8):
            raw = self.ram()[o + self.MENU_ITEM * k:o + self.MENU_ITEM * k + 0x100].tobytes().split(b"\0")[0]
            s = "↑".join("↓".join(self.signs(p) for p in part.split(b"\x81\xab"))
                         for part in raw.split(b"\x81\xaa"))   # (Shift-JIS arrows: the moves' "↑Changer")
            s = re.sub(r"\[[^\]\n]{0,24}\]", "", s).strip()
            if not s or any(ord(ch) < 32 for ch in s):
                break
            out.append(s)
        return out if len(out) >= 2 else []

    def lone_question(self):
        """The lines of a question asked with no dialogue box (a name's "Le nom ... vous convient-il?"): the last
        text the game loaded when it is a question ([string0], the name typed: "…" when not read); else where to read
        it."""
        p, n = self.u(self.LAST_STRING), self.u(self.LAST_STRING + 4)
        if self.ok(p) and 0 < n < 400:
            o = p - self.BASE
            s = self.signs(self.ram()[o:o + n].tobytes().split(b"\0")[0])
            name = self.typed_name() or "…"
            s = re.sub(r"\[string\d\]", "…", s.replace("[string0]", name))
            s = re.sub(r"\[[^\]\n]{0,24}\]", "", s).replace("\n", " ").strip()
            if s.endswith("?"):
                return [s]
        return ["(pas de boîte de dialogue : le texte de la question est à lire sur l'image)"]

    def choices(self):
        """The answers of the question on screen, top first; [] when there is none."""
        got = self.menu_items()
        if got:
            return [] if self.row_menu() else got   # (the menu of a list's row: menu_line)
        box = self.msg_box()
        if not box or self.msg_state(box) != 1:
            return []
        at, size, n = self.MSG_ANSWERS
        o, out = box - self.BASE + at, []
        for k in reversed(range(n)):
            raw = self.ram()[o + size * k:o + size * k + 0x100].tobytes().split(b"\0")[0]
            s = re.sub(r"\[[^\]\n]{0,24}\]", "", self.signs(raw)).strip()
            if not s or any(ord(c) < 32 for c in s):
                break
            out.insert(0, s)
        return out if len(out) >= 2 else []

    # outside a dungeon: each actor (the player, the others, some objects) has a box x0 y0 x1 y1 in 1/256
    # pixels, its centre x y G_CENTRE bytes after the box; a word G_KIND bytes before the box says what it is:
    # 1 = the player (9 = the partner, the others seen on Red). Found by its shape. Sky: pmdsky-debug's live
    # actors (0x250 bytes each; the box at +0x34, found by walking and comparing the RAM); Red: 2026-11-18.
    G_KIND, G_CENTRE = 0x30, 0xE8
    g_at, g_looked = 0, 0.0

    def g_player(self, a):
        o = a - self.BASE
        if not self.G_KIND <= o <= self.LEN - self.G_CENTRE - 8:
            return None
        x0, y0, x1, y1 = np.frombuffer(self.ram()[o:o + 16].tobytes(), "<i4").tolist()
        cx, cy = np.frombuffer(self.ram()[o + self.G_CENTRE:o + self.G_CENTRE + 8].tobytes(), "<i4").tolist()
        if (0 < x0 < x1 <= x0 + 8192 and 0 < y0 < y1 <= y0 + 8192 and x1 < 1 << 20 and y1 < 1 << 20
                and 2 * cx == x0 + x1 and 2 * cy == y0 + y1 and self.u(a - self.G_KIND) == 1):
            return cx // 256, cy // 256
        return None

    def ground(self):
        """(x, y) of the player outside a dungeon, in pixels; None when not read."""
        got = self.g_player(self.g_at) if self.g_at else None
        if got:
            return got
        now = time.monotonic()
        if now - self.g_looked < 1.0:
            return None
        self.g_looked = now
        u = np.frombuffer(self.ram().tobytes(), "<i4").astype(np.int64)
        c = self.G_CENTRE // 4
        n = len(u) - c - 2
        k = np.arange(n)
        ok = (u[2:n + 2] > u[:n]) & (u[3:n + 3] > u[1:n + 1]) & (u[2:n + 2] - u[:n] <= 8192) & (u[3:n + 3] - u[1:n + 1] <= 8192)
        ok &= (u[:n] > 0) & (u[1:n + 1] > 0) & (2 * u[k + c] == u[:n] + u[2:n + 2]) & (2 * u[k + c + 1] == u[1:n + 1] + u[3:n + 3])
        for i in np.flatnonzero(ok).tolist():
            got = self.g_player(self.BASE + 4 * i)
            if got:
                self.g_at = self.BASE + 4 * i
                return got
        self.g_at = 0
        return None

    def choice_row(self):
        """The row the answers' cursor is on (0 = the top one); None when not read."""
        c = self.menu()
        return self.u(c + self.MENU_ROW) if c else None

    def choices_line(self, got):
        """The answers of a question, top first, and where the cursor is."""
        at = self.choice_row()
        where = (f"le curseur est sur {at + 1}) {got[at]}" if at is not None and 0 <= at < len(got)
                 else "le curseur est sur la première")
        return (" / ".join(f"{k + 1}) {s}" for k, s in enumerate(got))
                + f" ({where} : press \"down\" / \"up\" pour le déplacer, \"a\" pour valider)")

    # (European ROM) more windows (their codes): a menu of the dungeon or of the ground (WIN_DMENU: X's menu, the
    # stairs' "Avancer / Infos / Annuler", an item's "Prendre / Echanger..."; items and cursor as a choice menu's), a
    # list with pages (WIN_ROWS: the shops, the storage; its rows are written by a function of the game, at ROWS_FN of
    # its contents, and not kept as text), the bag's own list (WIN_BAG: X's "Objets", the dungeon's "Au sol"), a number
    # to choose (WIN_NUMBER, also a title's window and a page of help, "Infos": a number is chosen while the word
    # NUMBER points to its value, its most, its least). A list's fields (both kinds): the cursor's row on the page +0xC0, the rows on this page
    # +0xC4, rows a page +0xC8, the page +0xCC, the pages +0xD0, all its rows +0xD4. A window's word +0xB8 is -1 when
    # it takes the keys (-4 under another one).
    WIN_DMENU, WIN_ROWS, WIN_BAG, WIN_NUMBER, NUMBER = 0x0202AEF0, 0x0202CAFC, 0x022BD7B4, 0x02030DDC, 0x020B0774
    ROWS_FN = 0x198
    # the rows' functions: the bag (sold at Kecleon's, deposited at Kangaskhan's), the storage, and in Kecleon's
    # overlay its goods and its wares (orbs, TMs)
    ROWS_OF = {0x02042A7C: "bag", 0x020435D0: "storage", 0x0238B180: "shop", 0x0238B7CC: "wares"}
    # (European ROM) the town's services: one overlay at a time at OVERLAY_AT (the ROM's table: 15 Duskull's bank, 22
    # Kecleon's shop, 23 Kangaskhan's storage, 24 Chansey's day care); the storage (1000 item numbers of 2 bytes,
    # then their quantities), Kecleon's goods (16 items: number, quantity, 2 bytes each) and wares (8), the money in
    # the bank (a word)
    OVERLAY_AT, STORAGE, SHOP, WARES, SAVINGS = 0x0238AC80, 0x022A44EE, 0x022A5494, 0x022A54D8, 0x022A5504
    LIST_NAMES = {"bag": "le sac", "sell": "le sac, prix de reprise", "storage": "la réserve",
                  "shop": "les articles, prix", "wares": "les orbes et CT, prix", "team": "l'équipe",
                  "floor": "l'objet à vos pieds"}
    ovl_heads = items_data = None
    # (European ROM) the game's texts by number: the game's text n is the string n - 1 of MESSAGE/text_f.str (or
    # text_e.str). A list's or a help page's title is the text whose number is the u16 at TITLE_AT of its contents
    # (BAG_TITLE: the bag's list, [gadget_bag]; "Au sol" is the next but two). A scroll box (SCROLL: an item's and a
    # move's "Infos", in a dungeon and in the shops) keeps its title's number at +0x1A0 and its text's at +0x2E8,
    # each followed 8 bytes on by the game's arguments for them (ids from +0x10: [item:0], [move:0]; text
    # pointers from +0x38: [string0]). A help page in a WIN_NUMBER window is drawn by the function at DRAW_FN of its
    # contents: TILE_INFO_FN (the dungeon's overlay) for the stairs' "Infos" (the stairs, a warp, a rescue point, the
    # secret stairs: its text is the u16 at TILE_INFO_TEXTS + 4 * the kind, a word at +0x14 of the block the word
    # TILE_INFO_WORK points to); MOVES_FN for the moves list (X's "Cap.": its page +0xCC is the team's member, the
    # cursor's row MOVE_CURSOR)
    SCROLL, TITLE_AT, DRAW_FN, BAG_TITLE = 0x0202E9FC, 0x20, 0x1A4, 0x8E0
    # (European ROM) the moves list's state: MOVES_STATE + 2 its cursor's row (MOVE_CURSOR), + 8 a pointer to a block
    # whose word +0x4C points to the member shown: its name at +0 (with colours), its moves at +0x2A (4 x 8 bytes: in
    # use = bit 0 of the first byte, the move's number at +4, its PP at +6), in a dungeon and in town alike. The team
    # list (WIN_TEAM: Electivire's "Qui a besoin de mes services?", titled [now_team]) has a list's fields; its rows
    # are the active team: ROSTER, four s16, the members' numbers in the members' table (-1 none; the hero is 0, the
    # partner 1, 2..4 are kept for others, recruits and hatched eggs from 5 on) and TEAM_TABLE (0x44 bytes each: the
    # species u16 +4, the name +0x3A, 10 bytes); the list shows each one's national number and name. TEAM_NAME: the
    # team's name (10 bytes, cp1252). (The active team's own copies, 0x68 bytes each from 0x022B5A8C: member number
    # +8, slot +0xA, species +0xC, name +0x5E, are not what the list shows.)
    MOVES_STATE, WIN_TEAM, TEAM_TABLE, ROSTER, TEAM_NAME = 0x020B0798, 0x02031530, 0x022AC720, 0x022B5F76, 0x022AC258
    # (European ROM) Chansey's day care keeps one egg (the adventure's data, after the bag: the game's 0x02010824 /
    # 0x02010884): its species s16 at EGG (0: none), the days left u16 at EGG + 4 (a mission's egg gets 6 + a random
    # 0..3, one less each day; her "Voir Œuf" hatches it at 0, else "Pas encore..."). The bag's dungeon list "Au sol"
    # (WIN_BAG, title FLOOR_TITLE) holds the item under the leader. The name keyboard: a WIN_TEXT window at KEYBOARD
    # (x 1, y 12, 30 x 10 tiles: the letters; its other windows, the name and the help, are WIN_TEXT too)
    EGG, FLOOR_TITLE, WIN_TEXT, KEYBOARD = 0x022A5508, 0x8E3, 0x0202FD50, 0x0A1E0C01
    # (European ROM) the keyboard's work: the word KB_WORK points to it from the keyboard on (to the name's question
    # after it): +0x15 the mode (0 ECR: a letter replaces the one at the typing place, 1 INS: it goes in before it),
    # +0x16 the page (0 ABC, 1 À: the accented letters; "select" switches), +0x18 the cursor's key (column * 6 + row;
    # column 0 the commands on rows 1..5: ABC, À, ECR / INS, EFF, FIN; columns 1..13 the keys, KB_PAGES, in the
    # game's bytes), +0x1B the most letters (10), +0x1C the typing place in the name (0 .. its length; R + left /
    # right), +0xF8 a pointer to the name at KB_NAME (ended by a 0). The arrows go round each row and column and skip
    # the keys missing at the ends of the À page's rows; "b" erases the letter at the typing place (the last one at
    # the end); the tenth letter sends the cursor to FIN.
    KB_WORK, KB_NAME = 0x020B070C, 0xFC
    KB_PAGES = ((b"abcdefghijklm", b"nopqrstuvwxyz", b"ABCDEFGHIJKLM", b"NOPQRSTUVWXYZ", b"1234567890:+-",
                 b",.\xa1!\xbf?\x91\x92\x93\x94\xbd\xbe "),
                (bytes(range(0xE0, 0xED)), b"\xed\xee\xef\xf0\xf1\xf2\xf3\xf4\xf5\xf6\xf8\x9c\x9a",
                 b"\xfe\xf9\xfa\xfb\xfc\xfd\xff\x9e", bytes(range(0xC0, 0xCD)),
                 b"\xcd\xce\xcf\xd0\xd1\xd2\xd3\xd4\xd5\xd6\xd8\x8c\x8a", b"\xde\xd9\xda\xdb\xdc\xdd\x9f\x8e\xdf\x85"))
    TILE_INFO_FN, TILE_INFO_TEXTS, TILE_INFO_WORK, MOVES_FN = 0x02383E48, 0x0238AA44, 0x0238AEC4, 0x020404A4
    texts = None

    def game_text(self, sid, args=0):
        """The game's text number `sid` in the language played, on one line (its pages, [C], joined by " | "),
        colours and places left out, [item:k] / [move:k] / [stringk] filled from the game's arguments at `args`
        (else "…", as other names and numbers), [gadget_bag] the bag's name; "" when not known."""
        if self.texts is None:
            self.texts = {}
            try:
                rom = rom4.Rom(games.rom_path(self.name))
                for code, path in zip(("fr", "en"), TEXTS):
                    data = rom.file(path) or b""
                    if len(data) > 4:
                        n = struct.unpack_from("<I", data, 0)[0] // 4
                        self.texts[code] = (data, struct.unpack_from(f"<{n}I", data, 0))
                rom.f.close()
            except (OSError, ValueError, struct.error):
                pass
        en = ((self.names.get("langs") or {}).get("en") or {}).get("species")
        data, offs = (self.texts.get("en") if en and self.names.get("species") == en else None) or self.texts.get("fr") or (b"", ())
        if not 0 < sid <= len(offs) or offs[sid - 1] >= len(data):
            return ""
        a = offs[sid - 1]
        e = data.find(b"\0", a)
        s = self.signs(data[a:e if e >= 0 else len(data)])

        def arg(kind, k):
            if not args or not 0 <= k < 5:
                return "…"
            if kind == "string":
                p = self.u(args + 0x38 + 4 * k)
                if not self.ok(p):
                    return "…"
                t = self.signs(self.ram()[p - self.BASE:p - self.BASE + 64].tobytes().split(b"\0")[0])
                t = re.sub(r"\[[^\]\n]{0,24}\]", "", t).strip()
                return t if t and all(ord(ch) >= 32 and ch != "\ufffd" for ch in t) else "…"
            v = self.u(args + 0x10 + 4 * k)
            return re.sub(r"\[[^\]\n]{0,24}\]", "", self.item(v) if kind == "item" else self.move(v))

        def fill(m):
            if m.group(1) == "gadget_bag":
                cap = self.bag_capacity()
                return self.game_text(self.BAG_NAMES[cap != 1]) if cap else "sac"
            if m.group(1) == "now_team":   # (the team's name: the team list's title)
                t = self.signs(self.ram()[self.TEAM_NAME - self.BASE:self.TEAM_NAME - self.BASE + 10].tobytes().split(b"\0")[0])
                t = re.sub(r"\[[^\]\n]{0,24}\]", "", t).strip()
                return t if t and all(ord(ch) >= 32 and ch != "\ufffd" for ch in t) else "…"
            if m.group(1) in ("item", "move", "string") and m.group(2):
                return arg(m.group(1), int(m.group(2)))
            return " (étoiles, à l'image)" if m.group(1) in ("move_power", "move_hit_ratio") else "…"
        s = re.sub(r"\[([a-z_]+):?(\d*)\]", fill, s)
        pages = []
        for page in s.split("[C]"):
            page = re.sub(r"\[M:[^\]\n]*\]", "(bouton)", page.replace("[M:S0]", " Poké"))
            page = " ".join(re.sub(r"\[[^\]\n]{0,24}\]", "", page).split())
            if page:
                pages.append(page)
        return " | ".join(pages)

    def list_title(self, c):
        """The title of the list or page whose contents are at `c` (the text at TITLE_AT); "" when none is read."""
        t = self.game_text(self.u(c + self.TITLE_AT, 2))
        return t if 0 < len(t) <= 40 and " | " not in t and t.strip("… ") else ""

    def info_page(self, code, c):
        """(title, text) of the help page ("Infos") in the window whose contents are at `c`; None when not read."""
        if code == self.SCROLL:
            return self.game_text(self.u(c + 0x1A0, 2), c + 0x1A8), self.game_text(self.u(c + 0x2E8, 2), c + 0x2F0)
        if code == self.WIN_NUMBER and self.u(c + self.DRAW_FN) == self.TILE_INFO_FN:
            work = self.u(self.TILE_INFO_WORK)
            kind = self.u(work + 0x14) if self.ok(work) else 99
            if kind < 4:
                return self.list_title(c), self.game_text(self.u(self.TILE_INFO_TEXTS + 4 * kind, 2))
        return None

    def moves_of(self, c):
        """The moves list (contents at `c`): (its page, its pages: 0 when none, the member shown {"name", "moves"
        [(name, PP)]} or None, the cursor's row)."""
        page, pages = self.u(c + 0xCC), self.u(c + 0xD0)
        if not 0 <= page < pages <= 8:
            page, pages = 0, 0   # (in town: other fields)
        m, work = None, self.u(self.MOVES_STATE + 8)
        block = self.u(work + 0x4C) if self.ok(work) else 0
        if self.ok(block):
            name = self.signs(self.ram()[block - self.BASE:block - self.BASE + 40].tobytes().split(b"\0")[0])
            name = re.sub(r"\[[^\]\n]{0,24}\]", "", name).strip()
            moves = [(self.move(self.u(v + 4, 2)), self.u(v + 6, 1)) for v in range(block + 0x2A, block + 0x4A, 8)
                     if self.u(v, 1) & 1]
            if name and moves and all(32 <= ord(ch) and ch != "\ufffd" for ch in name):
                m = {"name": name, "moves": moves}
        return page, pages, m, self.u(self.MOVE_CURSOR, 2)

    def is_moves(self, w):
        return w[2] == self.WIN_NUMBER and self.u(w[3] + self.DRAW_FN) == self.MOVES_FN

    def member_name(self, k):
        """The name of the team's member k of the members' table ("" when not read)."""
        a = self.TEAM_TABLE + 0x44 * k + 0x3A
        s = self.signs(self.ram()[a - self.BASE:a - self.BASE + 10].tobytes().split(b"\0")[0]).strip()
        return s if s and all(32 <= ord(ch) and ch != "\ufffd" for ch in s) else ""

    def info_line(self, code, c):
        """What a help page or the moves list in front says."""
        if code == self.WIN_NUMBER and self.u(c + self.DRAW_FN) == self.MOVES_FN:
            page, pages, m, at = self.moves_of(c)
            keys = ("press \"down\" / \"up\" pour le déplacer" + (", \"left\" / \"right\" pour un autre membre" if pages > 1 else "")
                    + ", \"a\" pour choisir, \"b\" pour fermer")
            where = f" (page {page + 1}/{pages})" if pages > 1 else ""
            if not m:
                return f"liste des capacités à l'écran{where} (à lire sur l'image ; {keys})"
            cur = f"le curseur est sur {at + 1}) {m['moves'][at][0]}" if at < len(m["moves"]) else "curseur non lu"
            return (f"liste des capacités de {m['name']} à l'écran{where}, de haut en bas : "
                    + " / ".join(f"{k + 1}) {n} (PP {pp})" for k, (n, pp) in enumerate(m["moves"])) + f" ({cur} : {keys})")
        got = self.info_page(code, c)
        if got and got[1]:
            title, body = got
            return ("fenêtre d'informations à l'écran" + (f" « {title} »" if title else "") + f" : {body} (\"b\" pour la fermer"
                    + ("; pages séparées par « | » : \"down\" / \"up\" pour les tourner" if " | " in body else "") + ")")
        title = self.list_title(c) if code == self.WIN_NUMBER else ""
        return ("fenêtre d'informations à l'écran" + (f" « {title} »" if title else "")
                + " (texte à lire sur l'image ; \"b\" pour la fermer)")

    def overlay(self):
        """The number of the overlay loaded at OVERLAY_AT (the one of the ROM's table whose first bytes are there); 0
        when none is known."""
        if self.ovl_heads is None:
            self.ovl_heads = {}
            try:
                rom = rom4.Rom(games.rom_path(self.name))
                off, size = struct.unpack("<II", rom.read(0x50, 8))
                for k in range(size // 32):
                    oid, ram, _, _, _, _, fid, _ = struct.unpack("<8I", rom.read(off + 32 * k, 32))
                    if ram == self.OVERLAY_AT:
                        start, end = struct.unpack("<II", rom.read(rom.fat + 8 * fid, 8))
                        self.ovl_heads[oid] = rom.read(start, min(0x40, end - start))
                rom.f.close()
            except (OSError, ValueError, struct.error):
                pass
        o = self.OVERLAY_AT - self.BASE
        now = self.ram()[o:o + 0x40].tobytes()
        return next((oid for oid, head in self.ovl_heads.items() if head and now.startswith(head)), 0)

    def item_data(self, n):
        """(buy price, sell price, category) of the item n (BALANCE/item_p.bin: a 16-byte header, then 16 bytes an
        item: the two prices, the category, ..., its number at +6); None when not known."""
        if self.items_data is None:
            self.items_data = b""
            try:
                rom = rom4.Rom(games.rom_path(self.name))
                self.items_data = rom.file("BALANCE/item_p.bin") or b""
                rom.f.close()
            except (OSError, ValueError, struct.error):
                pass
        at = 16 + 16 * n
        if n <= 0 or at + 16 > len(self.items_data) or struct.unpack_from("<H", self.items_data, at + 6)[0] != n:
            return None
        return struct.unpack_from("<HHB", self.items_data, at)

    def item_row(self, n, qty, price=None, money=None):
        """An item as a list shows it: its name, its number when it is a pile (thrown items: categories 0 and 1),
        and with `price` (0 buying, 1 selling) its price for the pile; "(trop cher)" above `money`."""
        data = self.item_data(n)
        pile = data is not None and data[2] in (0, 1) and qty > 0
        s = re.sub(r"\[[^\]\n]{0,24}\]", "", self.item(n)) + (f" ({qty})" if pile else "")   # ([M:I1]: an orb's icon)
        if price is not None and data:
            cost = data[price] * (qty if pile else 1)
            s += f" : {cost} Poké" + (" (trop cher)" if money is not None and cost > money else "")
        return s

    def savings(self):
        v = self.u(self.SAVINGS)
        return v if v <= 9999999 else 0

    def list_rows(self, kind):
        """All the rows of a list of the town (kind: "bag", "sell", "storage", "shop", "wares"); None when not
        known."""
        def pairs(at, n):
            v = np.frombuffer(self.ram()[at - self.BASE:at - self.BASE + 4 * n].tobytes(), "<u2").reshape(n, 2)
            return [(int(i), int(q)) for i, q in v if i]
        if kind in ("bag", "sell"):
            o, got = self.BAG - self.BASE, []
            for k in range(self.BAG_SLOTS):
                e = self.ram()[o + self.BAG_ITEM * k:o + self.BAG_ITEM * (k + 1)].tobytes()
                if not e[0] & 1:
                    break
                got.append((int.from_bytes(e[self.I_ID[0]:self.I_ID[0] + 2], "little"),
                            int.from_bytes(e[self.I_QTY[0]:self.I_QTY[0] + 2], "little")))
            got = got[:self.bag_capacity() or len(got)]
            return [self.item_row(n, q, 1 if kind == "sell" else None) for n, q in got]
        if kind == "team":   # (the roster's members, in its order)
            names = [self.member_name(k) for k in (self.s16(self.ROSTER + 2 * j) for j in range(4)) if 0 <= k < 555]
            return names if names and all(names) else None
        if kind == "floor":  # (the item under the leader)
            d = self.dungeon()
            me = next(((m["x"], m["y"]) for m in self.monsters(d) if m["leader"]), None) if d else None
            return [n for n, x, y in self.objects(d)[0] if (x, y) == me] if me else None
        if kind == "storage":
            o = self.STORAGE - self.BASE
            ids = np.frombuffer(self.ram()[o:o + 2000].tobytes(), "<u2")
            qty = np.frombuffer(self.ram()[o + 2000:o + 4000].tobytes(), "<u2")
            return [self.item_row(int(n), int(q)) for n, q in zip(ids, qty) if n]
        if kind in ("shop", "wares"):
            money = self.money()
            return [self.item_row(n, q, 0, money) for n, q in (pairs(self.SHOP, 16) if kind == "shop" else pairs(self.WARES, 8))]
        return None

    def windows(self):
        """[(takes the keys, slot, code, contents)] of the windows on screen; [] when the list is not read."""
        out = []
        if not self.ok(self.WIN_LIST):
            return out
        for k in range(self.WIN_SLOTS):
            e = self.WIN_LIST + self.WIN_SIZE * k
            code, c = self.u(e), self.u(e + 0xC)
            if code and self.u(e + 0xB6, 1) and self.ok(c):
                out.append((self.u(e + 0xB8) == 0xFFFFFFFF, k, code, c))
        return out

    def list_view(self, code, c):
        """A list's (title, rows of its page or None when not read, cursor's row, rows on the page, page, pages);
        None when its fields do not hold together."""
        row, here, per, page, pages, total = (self.u(c + o) for o in (0xC0, 0xC4, 0xC8, 0xCC, 0xD0, 0xD4))
        if 0 < total <= per:
            page, pages = 0, 1   # (one page: the dungeon's bag list keeps something else at +0xD0)
        if not (0 < here <= per and here <= total <= 1000 and row < here and page < max(pages, 1) <= 125):
            return None
        kind = (self.ROWS_OF.get(self.u(c + self.ROWS_FN)) if code == self.WIN_ROWS else "team" if code == self.WIN_TEAM else
                "bag" if code == self.WIN_BAG and (not self.dungeon() or self.u(c + self.TITLE_AT, 2) == self.BAG_TITLE)
                else "floor" if code == self.WIN_BAG and self.u(c + self.TITLE_AT, 2) == self.FLOOR_TITLE else None)
        ovl = self.overlay() if kind else 0
        if kind in ("shop", "wares") and ovl != 22:
            kind = None
        if kind == "bag" and code == self.WIN_ROWS and ovl == 22:
            kind = "sell"
        rows = self.list_rows(kind) if kind else None
        if rows is not None and len(rows) == total and len(rows[page * per:page * per + here]) == here:
            rows = rows[page * per:page * per + here]
        else:
            rows = None
        return self.LIST_NAMES.get(kind, ""), rows, row, here, page, pages

    def kb_work(self):
        """The name keyboard's work (KB_WORK) when it holds together: (mode: 1 INS, page, cursor's key, most
        letters, typing place, the name's bytes); None otherwise (it stays set after the keyboard: see
        keyboard_open)."""
        p = self.u(self.KB_WORK)
        if not self.ok(p) or self.u(p + 0xF8) != p + self.KB_NAME:
            return None
        raw = self.ram()[p - self.BASE:p - self.BASE + self.KB_NAME + 0x20].tobytes()
        ins, page, cur, most, at = raw[0x15], raw[0x16], raw[0x18], raw[0x1B], raw[0x1C]
        name = raw[self.KB_NAME:].split(b"\0")[0]
        col, row = divmod(cur, 6)
        if ins > 1 or page > 1 or not 0 < most <= 0x20 or len(name) > most or at > len(name) or col > 13:
            return None
        if col == 0 and not row or col > len(self.KB_PAGES[page][row]):
            return None
        return ins, page, cur, most, at, name

    def keyboard_open(self):
        """The name keyboard is on screen, takes the keys, and its work holds together."""
        return (any(w[0] and w[2] == self.WIN_TEXT and self.u(self.WIN_LIST + self.WIN_SIZE * w[1] + 4) == self.KEYBOARD
                    for w in self.windows()) and self.kb_work() is not None)

    def keyboard_line(self):
        """The name keyboard on screen: the name typed so far, where the next letter goes, the cursor's key and the
        page's keys; "" when its work is not read."""
        kb = self.kb_work()
        if not kb:
            return ""
        ins, page, cur, most, at, name = kb
        col, row = divmod(cur, 6)
        rows = self.KB_PAGES[page]
        cmds = ("", "ABC", "À", "INS" if ins else "ECR", "EFF", "FIN")
        key = cmds[row] if col == 0 else "espace" if rows[row][col - 1] == 0x20 else self.signs(rows[row][col - 1:col])
        where = (f"« {key} » (colonne de gauche, ligne {row + 1})" if col == 0 else
                 f"« {key} » (ligne {row + 1}, {col}{'re' if col == 1 else 'e'} touche)")
        if at >= len(name):
            nxt = "la suivante s'ajoute au bout"
        else:
            nxt = (f"la suivante {'va devant' if ins else 'remplace'} la {at + 1}{'re' if at == 0 else 'e'}, "
                   f"« {self.signs(name[at:at + 1])} »")
        grid = " / ".join(self.signs(r).replace(" ", "␣") for r in rows)
        shown = f"« {self.signs(name)} »" if name else "vide"
        return (f"clavier de saisie d'un nom à l'écran : nom en cours {shown} ({len(name)} lettre(s) sur "
                f"{most} au plus ; {nxt}) ; curseur sur {where} ; page {'À (lettres accentuées)' if page else 'ABC'}, "
                f"lignes 1 à 6, une touche par signe (␣ = espace) : {grid} ; colonne de gauche, lignes 2 à 6 : ABC, À "
                f"(lettres accentuées), {cmds[3]} ({'insérer' if ins else 'remplacer'} ; \"a\" sur elle bascule "
                "ECR / INS), EFF, FIN. Les flèches déplacent le curseur et bouclent au bout d'une ligne ou d'une colonne, "
                "\"a\" tape la touche, \"b\" efface la lettre à la place de saisie (la dernière au bout), \"r+left\" / "
                "\"r+right\" déplacent la place de saisie, \"select\" change de page, \"start\" va sur FIN, puis \"a\" "
                f"valide le nom (à la {most}e lettre le curseur va seul sur FIN : un \"a\" de plus valide). Plus "
                "simple : ./g type \"Nom\" tape le nom à ta place (il remplace le nom écrit ; --add l'ajoute au bout, "
                "--fin le valide aussi)")

    def menu_line(self):
        """What the menu, list or number in front waits for (its rows, where the cursor is, the keys); "" when there
        is none, or when it is a question's answers (choices, message_head)."""
        wins = self.windows()
        if not wins:
            return ""
        if any(w[0] and w[2] == self.WIN_TEXT and self.u(self.WIN_LIST + self.WIN_SIZE * w[1] + 4) == self.KEYBOARD for w in wins):
            return self.keyboard_line() or ("clavier de saisie d'un nom à l'écran (le nom écrit et le curseur sont à lire sur l'image ; les "
                    "flèches déplacent le curseur, \"a\" tape la lettre, \"b\" efface, \"start\" va sur FIN, puis \"a\" "
                    "valide le nom)")
        p = self.u(self.NUMBER)
        if self.ok(p) and any(w[2] == self.WIN_NUMBER for w in wins):
            v, most, least = self.u(p), self.u(p + 4), self.u(p + 8)
            if least <= v <= most <= 9999999:
                return (f"nombre à choisir : {v} (de {least} à {most} ; press \"up\" / \"down\" change le chiffre du "
                        "curseur, \"left\" / \"right\" passe à un autre chiffre, \"a\" pour valider, \"b\" pour annuler)")
        lists = [w for w in wins if w[2] in (self.WIN_ROWS, self.WIN_BAG, self.WIN_TEAM)]
        front = [w for w in wins if w[2] in (self.WIN_MENU, self.WIN_DMENU, self.WIN_ROWS, self.WIN_BAG, self.WIN_TEAM)]
        page = (next((w for w in wins if w[0] and w[2] == self.SCROLL), None)   # (an item's or a move's "Infos")
                or (None if front else next((w for w in wins if w[0] and w[2] == self.WIN_NUMBER), None)))
        if page:   # (the stairs' "Infos", the moves list)
            return self.info_line(page[2], page[3])
        if not front:
            return ""
        _, _, code, c = max(front)
        if code in (self.WIN_MENU, self.WIN_DMENU):
            if code == self.WIN_MENU and (not lists and not any(self.is_moves(w) for w in wins) or self.msg_box()):
                return ""   # (a question: choices)
            got = self.menu_items(c)
            if not got:
                return ""
            at = self.u(c + self.MENU_ROW)
            of = ""
            view = self.list_view(*max(lists)[2:]) if lists else None
            if view and view[1] and view[2] < len(view[1]):
                of = f" pour « {view[1][view[2]]} »"
            moves = next((w for w in wins if w[2] == self.WIN_NUMBER and self.u(w[3] + self.DRAW_FN) == self.MOVES_FN), None)
            if not of and moves:
                _, _, m, row = self.moves_of(moves[3])
                if m and row < len(m["moves"]):
                    of = f" pour « {m['moves'][row][0]} »"
            where = f"{at + 1}) {got[at]}" if 0 <= at < len(got) else "?"
            return (f"menu à l'écran{of}, de haut en bas : " + " / ".join(f"{k + 1}) {s}" for k, s in enumerate(got))
                    + f" (le curseur est sur {where} : press \"down\" / \"up\" pour le déplacer, \"a\" pour valider, "
                    "\"b\" pour fermer)")
        view = self.list_view(code, c)
        if not view:
            return ""
        title, rows, row, here, page, pages = view
        keys = ("press \"down\" / \"up\" pour le déplacer" + (", \"left\" / \"right\" pour changer de page" if pages > 1 else "")
                + ", \"a\" pour choisir, \"b\" pour fermer")
        head = "liste à l'écran" + (f" ({title}" if title else " (") + (f", page {page + 1}/{pages})" if pages > 1 else ")")
        head = head.replace(" ()", "")
        name = self.list_title(c)
        if name:
            head = head.replace("liste à l'écran", f"liste à l'écran « {name} »", 1)
        if rows:
            return (head + ", de haut en bas : " + " / ".join(f"{k + 1}) {s}" for k, s in enumerate(rows))
                    + f" (le curseur est sur {row + 1}) {rows[row]} : {keys})")
        return f"{head} : {here} ligne(s), le curseur est sur la ligne {row + 1} (noms à lire sur l'image ; {keys})"

    def egg_line(self):
        """The egg Chansey's day care keeps, said; "" when there is none."""
        sp, days = self.s16(self.EGG), self.u(self.EGG + 4, 2)
        if not 0 < sp < 2 * self.SPECIES or days > 99:
            return ""
        return ("un Œuf est à la Garderie de Leveinard : " + ("prêt à éclore (« Voir Œuf » chez elle)" if not days else
                f"encore {days} jour(s) avant d'éclore (le compteur du jeu, un de moins par jour ; à 0, « Voir Œuf » "
                "chez Leveinard le fait éclore)"))

    def menu_lines(self):
        """menu_line as a list (text waits for it and shows it, as Red's menus)."""
        line = self.menu_line()
        return [line] if line else []

    def row_menu(self):
        """A choice menu over a list with no dialogue box ("Acheter / Infos / Retour"): the menu of the list's row,
        not a question."""
        wins = self.windows()
        return (any(w[2] == self.WIN_MENU for w in wins) and not self.msg_box()
                and any(w[2] in (self.WIN_ROWS, self.WIN_BAG, self.WIN_TEAM) or self.is_moves(w) for w in wins))

    def message_head(self, panel=""):
        got = [] if panel else self.choices()
        if got:
            return "question à l'écran, réponses de haut en bas : " + self.choices_line(got) + " :"
        return ("message à l'écran (A pour la suite) :" if self.message_waits() else "message à l'écran :" if panel else
                "message à l'écran (il n'attend pas A : il s'écrit encore, ou c'est un choix à lire sur l'image) :")

    def monsters(self, d):
        """The monsters on the floor: {"name", "level", "hp", "max_hp", "x", "y", "team", "leader", "moves" [(name,
        PP left)], "belly", "max_belly", "held" (the item's name, "" for none), "status" ("" for none)}."""
        out = []
        for k in range(20):
            e = self.u(d + self.D_MONSTERS + 4 * k)
            if not self.ok(e):
                break
            m = self.u(e + self.E_DATA)
            if self.u(e) != 1 or not self.ok(m):
                continue
            out.append({"name": self.species(self.u(m + 2, 2)), "dex": self.u(m + 2, 2) % self.SPECIES, "entity": e,
                        "level": self.u(m + self.M_LEVEL, 1),
                        "hp": self.s16(m + self.M_HP), "max_hp": sum(self.s16(m + o) for o in self.M_MAX),
                        "x": self.s16(e + 4), "y": self.s16(e + 6),
                        "team": not self.u(m + 6, 1), "leader": bool(self.u(m + 7, 1)),
                        "moves": [(self.move(self.u(v + self.MV_ID, 2)), self.u(v + self.MV_PP, 1))
                                  for v in range(m + self.M_MOVES, m + self.M_MOVES + 32, 8) if self.u(v, 1) & 1],
                        "move_ids": [self.u(v + self.MV_ID, 2)
                                     for v in range(m + self.M_MOVES, m + self.M_MOVES + 32, 8) if self.u(v, 1) & 1],
                        "belly": self.s16(m + self.M_BELLY), "max_belly": self.s16(m + self.M_BELLY + 4),
                        "held": (self.item(self.u(m + self.M_HELD + self.I_ID[0], self.I_ID[1]))
                                 if self.u(m + self.M_HELD, 1) & 1 else ""),
                        "status": ", ".join(names[v] for at, names in self.M_STATUS
                                            for v in [self.u(m + at, 1)] if v in names)})
        return out

    def objects(self, d):
        """(items [(name, x, y)], traps [(x, y)]) lying on the floor (traps: the ones already seen)."""
        items, traps = [], []
        for k in range(64):
            e = self.u(d + self.D_ITEMS + 4 * k)
            if self.ok(e) and self.u(e) == 3 and self.ok(self.u(e + self.E_DATA)):
                it = self.u(e + self.E_DATA)
                qty = self.u(it + self.I_QTY[0], self.I_QTY[1])
                items.append((self.item(self.u(it + self.I_ID[0], self.I_ID[1])) + (f" x{qty}" if 1 < qty < 1000 else ""),
                              self.s16(e + 4), self.s16(e + 6)))
            e = self.u(d + self.D_TRAPS + 4 * k)
            if self.ok(e) and self.u(e) == 2 and self.u(e + 0x20, 1):
                traps.append((self.s16(e + 4), self.s16(e + 6)))
        return items, traps

    def floor(self, d):
        """{(x, y): character} of the floor: # wall, . ground, ~ water or lava, space = void, > stairs."""
        mem, out = self.ram(), {}
        at = d + self.D_TILES - self.BASE
        table = np.frombuffer(mem[at:at + 4 * W * H].tobytes(), "<u4").reshape(H, W)
        for y in range(H):
            for x in range(W):
                t = int(table[y, x]) - self.BASE
                flags = int.from_bytes(mem[t:t + 2].tobytes(), "little") if 0 <= t < self.LEN - 2 else 0
                out[(x, y)] = ">" if flags >> 9 & 1 else "#.~ "[flags & 3]
        return out

    def picture_of(self, d, crop=None):
        grid = self.floor(d)
        mons = self.monsters(d)
        items, traps = self.objects(d)
        for _, x, y in items:
            if grid.get((x, y)) == ".":
                grid[(x, y)] = "o"
        for x, y in traps:
            if grid.get((x, y)) == ".":
                grid[(x, y)] = "^"
        me = None
        for m in mons:
            grid[(m["x"], m["y"])] = "@" if m["leader"] else "A" if m["team"] else "E"
            if m["leader"]:
                me = (m["x"], m["y"])
        return grid, mons, items, me

    def read_state(self):
        self.language()
        st = super().read_state()
        said = self.message()
        panel = self.menu_line()   # (a menu, a list, a number to choose)
        head = self.message_head(panel)
        if panel and not said:   # (the shopkeeper's prompt above a list: "Qui a besoin de mes services?"; a help line)
            box = next((w[3] + self.TALK_BOX for w in self.windows() if w[0] and w[2] == self.WIN_TALK), 0)
            if box and self.u(box + 0x1C) == box + self.MSG_TEXT and self.u(box + 0x0C) == 0xFFFFFFFF:
                said = self.message(box)
                head = "texte au-dessus du menu (une invite ou une aide, il n'attend pas A) :"
        if not said and not panel and self.choices():   # (a question with no dialogue box: a name's "vous convient-il?")
            said = self.lone_question()
        try:
            st["money"], st["bag"] = self.money(), self.bag()
        except Exception:  # noqa: BLE001
            pass
        d = self.dungeon()
        if not d:
            st["map"] = self.OUTSIDE
            at = self.ground()
            if at:
                st.update(map=self.OUTSIDE.split(",")[0] + f", joueur en x={at[0]} y={at[1]} (pixels ; 8 pixels = une "
                          "case, walk dx dy marche en cases ; le lieu et le décor sont à l'image)", x=at[0], y=at[1])
            bank = self.savings()
            lines = (([head] + said if said else []) + ([panel] if panel else [])
                     + ([f"argent porté : {st.get('money', 0)} Poké" + (f", à la banque : {bank} Poké" if bank else "")]
                        if st.get("money") or bank else []))
            egg = self.egg_line()
            if egg:
                lines.append(egg)
            if lines:   # (outside a dungeon the first line has no room for the money)
                st["screen"] = lines
            return st
        grid, mons, items, me = self.picture_of(d)
        if me is None:
            return st
        rows = ["".join(grid.get((x, y), " ") for x in range(me[0] - 9, me[0] + 10)) for y in range(me[1] - 6, me[1] + 7)]
        lines = ([panel] if panel else []) + ([head + " " + " / ".join(said)] if said else [])
        team = [m for m in mons if m["team"]]
        if team:
            lines.append("faim : " + ", ".join(f"{m['name']} {m['belly']}/{m['max_belly']}" for m in team))
        held = [f"{m['name']} tient {m['held']}" for m in team if m["held"]]
        if held:
            lines.append("objet tenu : " + ", ".join(held))
        extra = self.bag_extra()
        if extra:
            lines.append(f"sac : {self.bag_capacity()} objet(s) au plus pour l'instant ({self.game_text(self.BAG_NAMES[0])}) ; "
                         f"{extra} autre(s) en mémoire, ignoré(s) par le jeu (pas dans bag:)")
        for m in mons:
            if not m["team"]:
                lines.append(f"ennemi {m['name']} N{m['level']} PV {m['hp']}/{m['max_hp']} en ({m['x']},{m['y']})"
                             + (f" ({m['status']})" if m["status"] else ""))
        lines += [f"objet {n} en ({x},{y})" for n, x, y in items[:12]]
        stairs = [p for p, c in self.floor(d).items() if c == ">"]
        lines += [f"escalier en ({x},{y})" for x, y in stairs[:2]]
        st.update(blind=False, map=f"Donjon {self.u(d + self.D_ID, 1)}, étage {self.floor_no(d)}", map_id=self.u(d + self.D_ID, 1),
                  x=me[0], y=me[1], grid=rows, screen=lines or None,
                  party=[{"uid": f"pmd{k}", "species": m["name"].upper(), "nick": m["name"], "dex": 0, "level": m["level"],
                          "hp": m["hp"], "max_hp": m["max_hp"], "status": m["status"], "types": [], "exp": 0, "exp_level": 0,
                          "exp_next": 0, "stats": {}, "slot": k, "item": m["held"],
                          "moves": [{"name": n, "power": 0, "type": "?", "acc": 0, "pp": pp, "max_pp": pp} for n, pp in m["moves"]]}
                         for k, m in enumerate(team)])
        return st


class RedReader(SkyReader):
    BASE, LEN = 0x02000000, 0x40000
    D_ID, D_FLOOR, D_TILES, D_TILE_DATA, TILE = 0x644, 0x645, 0xE8C0, 0x3A18, 0x18
    D_MONSTERS, D_ITEMS, D_TRAPS = 0x135CC, 0x1361C, 0x1371C
    D_SIZE = 0x1D000
    E_DATA = 0x70
    M_LEVEL, M_HP, M_MAX = 0x9, 0xE, (0x10,)
    M_MOVES, MV_ID, MV_PP = 0x118, 2, 4
    M_BELLY, M_HELD = 0x13C, 0x60
    I_QTY, I_ID = (1, 1), (2, 1)
    SPECIES = 424
    OUTSIDE = "GBA : hors donjon, lecture à l'image"
    MENU_KEY, TURN_KEY = "b", None  # (no key to turn: a direction towards a monster in contact only turns)
    # a monster's status, as in pret/pmd-red: one byte per family (then its turns left). Seen: +0xA8 = 1 with 4
    # turns for a leader put to sleep; the burn family is the next one there, taken from the same source
    M_STATUS = ((0xA8, {1: "endormi", 2: "insomniaque", 3: "endormi (cauchemar)", 4: "bâille (va s'endormir)", 5: "endormi (sieste)"}),
                (0xAC, {1: "brûlé", 2: "empoisonné", 3: "gravement empoisonné", 4: "paralysé"}))
    ASLEEP = ("endormi", "endormi (cauchemar)", "endormi (sieste)")
    D_IDLE = 0xF
    MOVE_CURSOR = 0x02030EB0        # (European ROM) one byte for the cursor of whatever menu is open
    MENU_CURSOR, WHO_CURSOR, ITEM_CURSOR, ITEM_ROWS = 0x02030EB0, 0x02030EB0, 0x02030EB0, 8
    MENU_EDGE = (10, 22, 74)
    # (European ROM) the team's inventory as in pret/pmd-red: 20 items of 4 bytes, the storage, the shops, then the
    # money at +0x260 (seen on screen: 26 after the first Poké picked up; the bag itself was empty in every
    # state at hand: not checked)
    BAG, BAG_SLOTS, BAG_ITEM, MONEY = 0x0203AA20, 20, 4, 0x0203AC80
    # (2026-11-19) after the bag: the storage, a u16 count per item id (Kangaskhan's: Oran Berry 55 at +0x6E), and after
    # the money the savings at Felicity Bank (232 after a deposit of 232, the bank's "Savings:"); the team's name after
    STORAGE, SAVINGS = 0x0203AA70, 0x0203AC84

    def __init__(self, name, emu):
        BlindReader.__init__(self, name, emu)
        try:
            self.names = rom_names(games.rom_path(name), games.GAMES[name]["header"])
        except Exception:  # noqa: BLE001
            self.names = {"species": [], "items": [], "moves": []}
        self.var = 0        # the game's own pointer to the dungeon, once seen
        self.lang_looked = 0.0
        self.learn_both()
        # (European ROM) the message box: its state (0 = closed, 2 = being written, 7 and 9 = waits for A) and the text it shows, which stays
        # there once the box is closed
        self.msg_on, self.msg_text = 0x02030754, 0x020307A8
        self.looked = 0.0

    # --- the game's options (the window's Réglages tab) -------------------------------------------------------
    # (European ROM) one byte each from OPTIONS_AT: dungeon speed (+0: slow, fast), far-off pals (+1: self, look),
    # damage turn (+2: no, yes), grids (+3: off, on), map (+4: off, clear, shade), windows' colour (+8: blue, red,
    # green). Found by changing them in the game's menu (B in a dungeon, Others, Game Options: Dungeon / Others) and
    # comparing the memory, read back on the English game. A console with no save holds the game's defaults there.
    # The words are the ROM's own (French and English lines of its options menu, "Grille#=P.Non#=..").
    OPTIONS_AT = 0x0203ACE0
    RED_OPTIONS = (("dungeon_speed", 0, ("Course", "Speed"), (("Lente", "Slow"), ("Rapide", "Fast"))),
                   ("far_off_pals", 1, ("Coéquipier loin", "Far-off pals"), (("Seul", "Self"), ("Voir", "Look"))),
                   ("damage_turn", 2, ("Pivot dégâts", "Damage turn"), (("Non", "No"), ("Oui", "Yes"))),
                   ("grids", 3, ("Grille", "Grids"), (("Non", "Off"), ("Oui", "On"))),
                   ("map", 4, ("Carte", "Map"), (("Non", "Off"), ("Trans.", "Clear"), ("Opaque", "Shade"))),
                   ("window_color", 8, ("Fond", "Windows"), (("Bleu", "Blue"), ("Rouge", "Red"), ("Vert", "Green"))))
    # the window's names of the choices (French, English) where the game's own are short
    RED_WORDS = {"dungeon_speed": (("Lente", "Slow"), ("Rapide", "Fast")),
                 "far_off_pals": (("Voir le meneur", "Self"), ("Voir l'équipier", "Look")),
                 "map": (("Pas de carte", "Off"), ("Carte transparente", "Clear"), ("Carte opaque", "Shaded")),
                 "grids": (("Non", "Off"), ("Oui", "On")),
                 "window_color": (("Bleu", "Blue"), ("Rouge", "Red"), ("Vert", "Green"))}
    # the menu's words (French game, English game): Others, Game Options
    RED_MENU = (("Autres", "Others"), ("Options", "Game Options"))

    def options(self):
        """The game's options as its menu shows them now (ram4.option_item lines), None when not readable."""
        try:
            if games.GAMES[self.name]["header"] != "B24P":
                return None
            k = 0 if self.shown_lang() == "fr" else 1
            o = self.OPTIONS_AT - self.BASE
            raw = self.ram()[o:o + 9].tolist()
            items = [option_item(key, label[k], [(c[k], *self.RED_WORDS.get(key, OPTION_WORDS["no_yes"])[j])
                                                 for j, c in enumerate(choices)], raw[at])
                     for key, at, label, choices in self.RED_OPTIONS]
            if any(i is None for i in items):
                return None
            others, opts = (w[k] for w in self.RED_MENU)
            return {"rom_lang": ("fr", "en")[k],
                    # (short: the panel shows it on one line; B on leaving asks Yes / No, as the order says)
                    "menu": {"fr": f"B, {others}, {opts}", "en": f"B, {others}, {opts}"},
                    "items": items}
        except Exception:  # noqa: BLE001  (memory being rewritten: next look)
            return None

    def message(self):
        if not self.u(self.msg_on):
            return []
        o = self.msg_text - self.BASE
        raw = self.clean(self.ram()[o:o + 400].tobytes().split(b"\0")[0].replace(b"#P", b"\n"))   # (#P: a new page)
        return [line.strip() for line in raw.split("\n") if line.strip()]

    @staticmethod
    def clean(raw):
        """The game's text (cp1252 bytes and its codes) as it shows."""
        raw = raw.replace(b"\x81\x40", b" ").replace(b"\x83\xbf\x83\xc4", "Poké".encode("cp1252"))
        # (a 0x81 pair is a Shift-JIS symbol: 0x81 0x60 the wave dash, 0x81 0xF4 a note; 0x81 is no cp1252 character)
        raw = "".join(p.decode("shift_jis", "replace") if p[:1] == b"\x81" else p.decode("cp1252", "replace")
                      for p in re.split(rb"(\x81[\x40-\xfc])", raw))
        raw = re.sub(r"#\[[^\]]{0,8}\]", "", raw)                                             # #[I] #[O]: text effects
        raw = re.sub(r"~([0-9A-Fa-f]{2})", lambda m: chr(int(m.group(1), 16)), raw)       # ~27 = an apostrophe
        raw = raw.replace("„†", "R").replace("‡S‡q", "START").replace("‡r‡s", "SELECT").replace("‡R", "croix directionnelle")
        raw = raw.replace("½", "♂").replace("¾", "♀")   # (the font's 0xBD / 0xBE: "Nidoran♀")
        raw = re.sub("‡(.)", lambda m: {"P": "A", "Q": "B", "t": "L"}.get(m.group(1), "(bouton)"), raw)   # a button's picture
        return re.sub(r"#[Cc].|#[A-Za-z=+~]", "", raw).replace("\u301c", "~").replace("\uff5e", "~")   # colours, pauses

    def message_waits(self):
        # (7: a pause in the middle of the box, A writes the rest; 8: the end of a page, a #P, another page follows)
        return self.u(self.msg_on) in (7, 8, 9)

    def msg_progress(self):
        """Where the box is up to in its text: a pointer into it (msg_on + 0x50), moving at each page and pause."""
        return self.u(self.msg_on + 0x50)

    # a question's answers (European ROM): the menu opened with the question (message box state 4) keeps a
    # pointer to its items at Q_ITEMS (12 bytes each: text, action, string id; a null text ends them) and its
    # cursor's row (u16) at Q_ROW. A text equal to Q_BY_ID means "the string id at +8": with bit 15 a RAM table
    # of pointers (Q_RAM_IDS), else the ROM's string list of the language played (Q_LANG: 0 en, 1 de, 2 fr,
    # 3 it, 4 es; five pointers at Q_STRINGS, each to entries of a u16 count of halfwords, itself included,
    # then the text; the id n is the entry n - 1). Found with the cursor (it follows up / down) and by
    # disassembling the menu's code (0x080136B0) and the string loader (0x08004C28). A leading "*" is not shown.
    Q_ITEMS, Q_ROW, Q_BY_ID, Q_RAM_IDS, Q_LANG, Q_STRINGS = 0x02030C50, 0x02030C78, 0x0203D25C, 0x0203D110, 0x0203D240, 0x080BE2D4
    q_strings = None

    def rom_read(self, a, n):
        """n bytes of the ROM at the address `a` (zeros when not read)."""
        try:
            with open(games.rom_path(self.name), "rb") as f:
                f.seek(a - 0x08000000)
                return f.read(n).ljust(n, b"\0")
        except OSError:
            return bytes(n)

    def c_string(self, a):
        """The NUL-ended bytes at `a` (ROM or work RAM)."""
        if 0x08000000 <= a < 0x0A000000:
            return self.rom_read(a, 300).split(b"\0")[0]
        if self.ok(a):
            o = a - self.BASE
            return self.ram()[o:o + 300].tobytes().split(b"\0")[0]
        return b""

    def string_id(self, sid):
        if sid & 0x8000:
            return self.c_string(self.u(self.Q_RAM_IDS + 4 * (sid & 0x7FFF)))
        lang = self.u(self.Q_LANG)
        if self.q_strings is None:   # (each language's list, read once from the ROM)
            self.q_strings = {}
            try:
                rom = games.rom_path(self.name).read_bytes()
                for k, p in enumerate(struct.unpack_from("<5I", rom, self.Q_STRINGS - 0x08000000)):
                    p -= 0x08000000
                    got = []
                    while 0 <= p < len(rom) - 2 and len(got) < 20000:
                        n = struct.unpack_from("<H", rom, p)[0]
                        if not n:
                            break
                        got.append(rom[p + 2:p + 2 * n].split(b"\0")[0])
                        p += 2 * n
                    self.q_strings[k] = got
            except (OSError, struct.error):
                pass
        got = self.q_strings.get(lang) or []
        n = max(0, (sid & 0x7FFF) - 1)
        return got[n] if n < len(got) else b""

    def choices(self):
        """The answers of the question on screen, top first; [] when there is none."""
        if self.u(self.msg_on) != 4:
            return []
        items, out = self.u(self.Q_ITEMS), []
        if not (self.ok(items) or 0x08000000 <= items < 0x0A000000):
            return []
        for k in range(8):
            a = items + 12 * k
            if 0x08000000 <= a < 0x0A000000:   # (the items of a fixed question are in the ROM)
                text, _, sid = struct.unpack("<III", self.rom_read(a, 12))
            else:
                text, sid = self.u(a), self.u(a + 8)
            if not text:
                break
            raw = self.string_id(sid & 0xFFFF) if text == self.Q_BY_ID else self.c_string(text)
            s = self.clean(raw).replace("\n", " ").strip().lstrip("*").strip()
            if not s:
                return []
            out.append(s)
        return out if len(out) >= 2 else []

    def choice_row(self):
        return self.u(self.Q_ROW, 2)

    # a move's target and range: pret/pmd-red's MoveDataEntry (0x24 bytes; targetingFlags u16 at +8, the same
    # target / range nibbles as Sky's; base PP +0xC, type +6, hits +0x11), the table found by the known PP of
    # three moves (Tackle 154: 22, Growl 217: 20, Scratch 260: 22) and plausible fields in the next ones
    def move_range(self, mid):
        if self.moves_data is None:
            self.moves_data = (b"", 0)
            try:
                rom = games.rom_path(self.name).read_bytes()
                b = np.frombuffer(rom, np.uint8)
                ok = None
                for m, pp in ((154, 22), (217, 20), (260, 22)):
                    o = 0x24 * m + 0xC
                    hit = np.zeros(len(b), bool)
                    hit[:len(b) - o] = b[o:] == pp
                    ok = hit if ok is None else ok & hit
                for c in np.flatnonzero(ok).tolist():
                    good = sum(1 for k in range(1, 60) if c + 0x24 * (k + 1) <= len(rom) and 1 <= rom[c + 0x24 * k + 0xC] <= 40
                               and struct.unpack_from("<H", rom, c + 0x24 * k + 8)[0] & 15 <= 6
                               and rom[c + 0x24 * k + 6] <= 18 and 1 <= rom[c + 0x24 * k + 0x11] <= 5)
                    if good >= 50:
                        self.moves_data = (rom[c:c + 0x24 * 420], 0)
                        break
            except (OSError, ValueError, struct.error):
                pass
        data, _ = self.moves_data
        at = 0x24 * mid
        if not data or mid <= 0 or at + 0x24 > len(data):
            return None
        v = struct.unpack_from("<H", data, at + 8)[0]
        return v & 15, v >> 4 & 15

    # outside a dungeon (2026-11-18): the actors' box (see SkyReader.ground), 0xA0 bytes before its centre x y;
    # the word that says what it is 0x24 bytes before the box (1 = the player, 9 = the others seen)
    G_KIND, G_CENTRE = 0x24, 0xA0
    # the player goes on one frame (2 pixels) after its key is let go: ground_walk lets go that early
    GROUND_LEAD = 1

    # outside a dungeon, the place's own map (2026-11-18, European ROM). Found by disassembling the actors' move
    # code: 0x080B058C adds the step to the actor's box and asks 0x080AFAC4, which asks 0x080ABD7C for the map.
    # GM_PTR (IWRAM; 0 in a dungeon) points to the ground map's structure; at +GM_GRID a pointer to its collision
    # bytes, one per 8 x 8 pixel cell, rows of GRID_ROW bytes, the cell (0, 0) at +GRID_AT (0xFF around the
    # place); bit 7 blocks an actor whose flags (+0x11C) have bit 0 (the player), bit 6 one with bit 1. The
    # place's width and height in pixels at +GM_SIZE (the actors' limits too; the words at +0x58C / +0x590, in 1/256
    # pixels, are not updated when the player walks into another place: stale). The actors ("lives": 24 of
    # 0x1F0 bytes from the pointer at LIVES, free when the s16 at +2 is -1, the box x0 y0 x1 y1 in 1/256 pixels at
    # +0x144, the kind word 1 = the player at +0x120) and the objects (16 of 0x1C4 bytes from OBJECTS, free when
    # the s16 at +6 is -1, the box at +0x124: the mailbox...) block the player when their flags (+0x11C) have
    # bit 2 (0x080AF7B8, 0x080B29C4: a box overlap). The camera (the screen's top left, pixels): +0x478, +0x47C.
    GM_PTR, GM_GRID, GM_SIZE, GRID_AT, GRID_ROW = 0x03001B70, 0x544, 0x498, 0x405, 256
    LIVES, OBJECTS = (0x03001B84, 24, 0x1F0, 2, 0x144), (0x03001B88, 16, 0x1C4, 6, 0x124)

    def io(self, a, size=4):
        """The word at `a` wherever the core maps it (the IWRAM too); 0 when not mapped."""
        try:
            return int.from_bytes(self.emu.read(a, size), "little")
        except ValueError:
            return 0

    def boxes(self, table):
        """[(flags, (x0, y0, x1, y1) in 1/256 pixels, the word 0x24 bytes before the box)] of a table's actors in use."""
        ptr, n, size, used, at = table
        base = self.io(ptr)
        if not self.ok(base) or base + n * size > self.BASE + self.LEN:
            return []
        raw, out = self.ram()[base - self.BASE:base - self.BASE + n * size].tobytes(), []
        for e in range(0, n * size, size):
            box = struct.unpack_from("<4i", raw, e + at)
            if struct.unpack_from("<h", raw, e + used)[0] != -1 and box[0] < box[2] and box[1] < box[3]:
                out.append((struct.unpack_from("<I", raw, e + 0x11C)[0], box, struct.unpack_from("<I", raw, e + at - 0x24)[0]))
        return out

    def place(self):
        """Outside a dungeon, the place's map: {"w", "h" (cells of 8 pixels), "blocked" (h x w bools, for the
        player), "me" (its box, 1/256 pixels), "at" (the cell under its centre), "others" [("N" an actor or "o" an
        object, its box)] (the ones that block the player), "exits" (see exits)}; None when not read (a dungeon, a
        scene's passage)."""
        gm = self.io(self.GM_PTR)
        if not self.ok(gm):
            return None
        grid, w, h = self.u(gm + self.GM_GRID), self.u(gm + self.GM_SIZE) >> 3, self.u(gm + self.GM_SIZE + 4) >> 3
        o = grid + self.GRID_AT - self.BASE
        if not self.ok(grid) or not (0 < w <= self.GRID_ROW - 5 and 0 < h) or o + self.GRID_ROW * h > self.LEN:
            return None
        lives = self.boxes(self.LIVES)
        me = next((v for v in lives if v[2] == 1), None)
        if me is None:
            return None
        mask = (0x80 if me[0] & 1 else 0) | (0x40 if me[0] & 2 else 0) or 0x80
        raw = np.frombuffer(self.ram()[o:o + self.GRID_ROW * h].tobytes(), np.uint8).reshape(h, self.GRID_ROW)[:, :w]
        x0, y0, x1, y1 = me[1]
        # (bit 4 with bit 7: a shop's counter, a wall the game talks across)
        return {"w": w, "h": h, "blocked": (raw & mask) != 0, "counter": (raw & 0x90) == 0x90, "me": me[1],
                "at": ((x0 + x1) // 2 >> 11, (y0 + y1) // 2 >> 11),
                "others": ([("N", b) for f, b, k in lives if f & 4 and k != 1]
                           + [("o", b) for f, b, _ in self.boxes(self.OBJECTS) if f & 4]),
                "exits": self.exits()}

    @staticmethod
    def box_cells(box):
        """The cells (8 pixels) a box (1/256 pixels) covers, as the game counts them."""
        x0, y0, x1, y1 = box
        return [(x, y) for y in range(y0 >> 11, ((y1 - 1) >> 11) + 1) for x in range(x0 >> 11, ((x1 - 1) >> 11) + 1)]

    def place_picture(self, pl):
        """{(x, y): character} of the place: # blocked, . free, N an actor / o an object in the way, @ the player
        (every cell its box covers: 2 or 3 wide)."""
        out = {(x, y): ("=" if pl["counter"][y, x] else "#") if b else "." for (y, x), b in np.ndenumerate(pl["blocked"])}
        for e in pl.get("exits", ()):
            for p in self.box_cells(e["box"]):
                if out.get(p) == ".":
                    out[p] = "D" if e["gate"] else "!"
        for c, box in pl["others"] + [("@", pl["me"])]:
            for p in self.box_cells(box):
                if p in out:
                    out[p] = c
        return out

    def place_block(self, pl, way):
        """What stops the player's box a pixel or two further `way` ("up"...): a text, "" when nothing does."""
        ax, ay = STEP[way]
        for s in (256, 512):
            a, b, c, d = (v + s * (ax, ay)[k % 2] for k, v in enumerate(pl["me"]))
            if a < 0 or b < 0 or (c - 1) >> 11 >= pl["w"] or (d - 1) >> 11 >= pl["h"]:
                return "le bord du lieu"
            cells = [p for p in self.box_cells((a, b, c, d)) if pl["blocked"][p[1], p[0]]]
            if cells and pl.get("counter") is not None and all(pl["counter"][y, x] for x, y in cells):
                return (f"un comptoir en ({cells[0][0]},{cells[0][1]}) (on parle par-dessus au personnage derrière : "
                        "face à lui, press a)")
            if cells:
                return "la carte : case" + ("s " if len(cells) > 1 else " ") + " ".join(f"({x},{y})" for x, y in cells) + " bloquée" + "s" * (len(cells) > 1)
            for k, o in pl["others"]:
                if a < o[2] and c > o[0] and b < o[3] and d > o[1]:
                    return (f"{'un personnage' if k == 'N' else 'un objet'} en ({(o[0] + o[2]) // 2 >> 11},{(o[1] + o[3]) // 2 >> 11})"
                            + " (press a face à lui pour lui parler)" * (k == "N"))
        return ""

    def place_route(self, pl, tx, ty):
        """(ways, end): the shortest walk ("up", "down"... of 8 pixels each) that puts the player's centre on the
        cell (tx, ty) with its box free all the way (the map, the actors and objects in the way); when there is
        none, the walk to the reachable cell nearest to it (`end` says which)."""
        x0, y0, x1, y1 = pl["me"]
        blocked, w, h = pl["blocked"], pl["w"], pl["h"]
        others = [b for _, b in pl["others"]]
        # (round the exits, but the one the cell asked is in and one the player stands in already; the game runs
        # an exit when the player's box touches its box: one more unit each way. Not round the story's triggers.)
        others += [(b[0] - 1, b[1] - 1, b[2] + 1, b[3] + 1) for b in (e["box"] for e in pl.get("exits", ()) if e["gate"])
                   if not (b[0] >> 11 <= tx <= (b[2] - 1) >> 11 and b[1] >> 11 <= ty <= (b[3] - 1) >> 11)
                   and not (x0 <= b[2] and x1 >= b[0] and y0 <= b[3] and y1 >= b[1])]

        def free(i, j):
            a, b, c, d = x0 + 2048 * i, y0 + 2048 * j, x1 + 2048 * i, y1 + 2048 * j
            if a < 0 or b < 0 or (c - 1) >> 11 >= w or (d - 1) >> 11 >= h:
                return False
            if blocked[b >> 11:((d - 1) >> 11) + 1, a >> 11:((c - 1) >> 11) + 1].any():
                return False
            return not any(a < o[2] and c > o[0] and b < o[3] and d > o[1] for o in others)

        cx, cy = pl["at"]
        goal = (tx - cx, ty - cy)
        seen, todo = {(0, 0): None}, deque([(0, 0)])
        while todo and goal not in seen:
            cur = todo.popleft()
            for way, (ax, ay) in STEP.items():
                n = (cur[0] + ax, cur[1] + ay)
                if n not in seen and free(*n):
                    seen[n] = (cur, way)
                    todo.append(n)
        end = goal if goal in seen else min(seen, key=lambda p: abs(p[0] - goal[0]) + abs(p[1] - goal[1]))
        ways, cur = [], end
        while seen[cur]:
            cur, way = seen[cur]
            ways.append(way)
        return ways[::-1], (cx + end[0], cy + end[1])

    def read_state(self):
        st = super().read_state()
        d = self.dungeon()
        if d:   # (SkyReader's "Donjon N, étage N": Red's dungeon and floor the game's way, "Tiny Woods B3F")
            if str(st.get("map", "")).startswith("Donjon "):
                st["map"] = self.dungeon_floor(self.u(d + self.D_ID, 1), self.floor_no(d))
            team = [m for m in self.monsters(d) if m["team"]]
            for p, m in zip(st.get("party") or [], team):   # (the team's lines: the nickname, as the game shows it)
                p["nick"] = self.dungeon_mon_name(m["entity"]) or p["nick"]
                for mv, mid in zip(p.get("moves") or [], m.get("move_ids") or []):
                    mv["max_pp"] = self.move_pp(mid) or mv["max_pp"]
            if not self.u(d + self.D_TOOLBOX, 1) and st.get("grid"):
                st["screen"] = (st.get("screen") or []) + ["sac : pas de boîte à outils dans ce donjon (le menu Items ne montre "
                                                           "que l'objet tenu ; un objet ramassé est tenu par le chef s'il ne "
                                                           "tient rien, sinon il reste au sol : menu, Ground)"]
            summary = (self.last_outing_info(d) or self.dungeon_summary_info() or self.dungeon_items_info() or self.dungeon_moves_info(d) or self.stairs_info(d) or self.dungeon_menu_info()
                       or self.dungeon_log_info(d) or self.dungeon_others_info(d) or self.dungeon_recruits_info())
            if summary:   # (the team menu's Summary / Check IQ, else the dungeon menu, its team list, a member's menu, Others)
                st["screen"] = [summary] + (st.get("screen") or [])
            return st
        menus = self.menu_lines()
        if menus:   # (before the money's line)
            lines = st.get("screen") or []
            money = [s for s in lines if s.startswith("argent porté")]
            st["screen"] = [s for s in lines if s not in money] + menus + money
        if st.get("grid"):
            return st
        pl = self.place()
        if pl is None:
            if self.travel_map():
                st["map"] = "GBA : hors donjon, la carte des voyages est ouverte (lieux et directions : sous screen)"
            return st
        pic, (x, y) = self.place_picture(pl), pl["at"]
        px = ((pl["me"][0] + pl["me"][2]) // 512, (pl["me"][1] + pl["me"][3]) // 512)
        name = self.place_name(self.level())
        st.update(map=f"GBA : hors donjon, {name + ', ' if name else ''}joueur en case ({x},{y}) (son centre ; x={px[0]} y={px[1]} "
                      f"en pixels, une case = 8 pixels ; lieu de {pl['w']}x{pl['h']} cases ; grille lue en mémoire : # bloqué, . libre, "
                      "@ toi (2 à 3 cases de large), N un personnage, o un objet, = un comptoir (bloqué ; on parle par-dessus au "
                      "personnage derrière : contre le comptoir, face à lui, press a), D une sortie (vers où : sous screen), ! un "
                      "déclencheur de l'histoire (une scène) ; goto x y y marche (goto sur une case D y passe), map montre tout le lieu)",
                  x=x, y=y, grid=["".join(pic.get((i, j), " ") for i in range(x - 12, x + 13)) for j in range(y - 6, y + 7)])
        gates = self.friend_area_lines() + self.exit_lines(pl)
        if gates:
            st["screen"] = (st.get("screen") or []) + gates
        return st

    # the ground's events (2026-11-19, European ROM, as pret/pmd-red's ground_event.c): 32 of 0x20 bytes from the
    # pointer at EVENTS (IWRAM, after the lives' and the objects'), free when the s16 at +2 is -1; flags at +8 (0x40:
    # run when the player's box walks into the event's box: the exits; 0x20 alone: A in front of it, the straw's save
    # question), the box x0 y0 x1 y1 (1/256 pixels) at +0xC, its script (ROM) at +0x1C. The European ROM's script
    # commands are 0x18 bytes (op u8, a byte, s16, s32 arg1, s32 arg2, a pointer...): op 0x01 takes the player to the
    # level arg1, 0x03 opens the travel map ("Where would you like to go?": the Friend Areas, the base), 0x04 the
    # dungeons' menu, 0x1D plays a scene; what follows a halt, a return or a jump to another script runs only from a
    # label (op 0xF4). LEVEL: the level the player is in (u16; 2 the square, 3 Whiscash Pond, 5 / 6 the Post Office out
    # / in, 7 the dojo's path, 10 / 13 the base out / in); LEVELS (ROM): 12 bytes a level, its kind (s16: 2 = inside)
    # and its place (s16), whose name is the string PLACE_NAME + place in the game's language ("Pokémon Square",
    # "Pelipper Post Office"); an exit runs when the player's box touches its box (edges included).
    EVENTS, LEVEL, LEVELS, PLACE_NAME = 0x03001B90, 0x02000AB4, 0x082792B4, 3300
    EV_ENDS, EV_LABEL = (0xE9, 0xEB, 0xEE, 0xEF, 0xF0, 0xF1), 0xF4
    ev_seen = None

    def level(self):
        return self.u(self.LEVEL, 2)

    def place_name(self, level):
        """The name of a level's place in the game's language ("" when not read)."""
        if not 0 <= level < 300:
            return ""
        kind, place = struct.unpack("<hh", self.rom_read(self.LEVELS + 12 * level, 4))
        if not 0 <= place < 40:
            return ""
        name = re.sub(r"\s*\$t\s*", " ", self.clean(self.string_id(self.PLACE_NAME + place))).strip()
        return name + (" (intérieur)" if name and kind == 2 else "")

    def event_goes(self, script):
        """Where an event's script takes the player: a text ("vers Whiscash Pond", "vers le menu des donjons"...)."""
        if self.ev_seen is None:
            self.ev_seen = {}
        if script not in self.ev_seen:
            levels, travel, dungeons, scene = [], False, False, False
            raw = self.rom_read(script, 0x18 * 80) if 0x08000000 <= script < 0x0A000000 else b""
            for c in range(len(raw) // 0x18):
                op, arg = raw[0x18 * c], struct.unpack_from("<i", raw, 0x18 * c + 4)[0]
                if op == 0x01 and arg not in levels:
                    levels.append(arg)
                travel, dungeons, scene = travel or op == 0x03, dungeons or op == 0x04, scene or op == 0x1D
                if op in self.EV_ENDS and (0x18 * (c + 1) >= len(raw) or raw[0x18 * (c + 1)] != self.EV_LABEL):
                    break
            ways = ([self.place_name(v) or f"le lieu {v}" for v in levels] + ["la carte des voyages (« Where would you like "
                    "to go? » : Friend Areas, base)"] * travel + ["le menu des donjons"] * dungeons)
            self.ev_seen[script] = ("vers " + " ou ".join(ways) + " (ou d'abord une scène de l'histoire)" * scene if ways else
                                    "sans autre lieu (une scène ou un message)" if scene else "sans autre lieu (un message ?)")
        return self.ev_seen[script]

    def exits(self):
        """The events the player runs by walking into them: [{"box" (1/256 pixels), "to" (where it leads: a text),
        "gate" (True: an exit, to another place, a map or a menu; False: the story's trigger, a scene or a message)}]."""
        base, out = self.io(self.EVENTS), []
        if not self.ok(base):
            return out
        raw = self.ram()[base - self.BASE:base - self.BASE + 0x20 * 32].tobytes()
        for k in range(32):
            _, kind, _, flags, x0, y0, x1, y1, script = struct.unpack_from("<hhiI4iI", raw, 0x20 * k)
            if kind != -1 and flags & 0x40 and x0 < x1 and y0 < y1:
                to = self.event_goes(script)
                out.append({"box": (x0, y0, x1, y1), "to": to, "gate": to.startswith("vers ")})
        return out

    def exit_lines(self, pl):
        """One line per exit (and trigger): its cells, where it leads, a cell of it to goto (its free cell nearest the
        player)."""
        out = []
        for e in pl.get("exits", ()):
            cells = self.box_cells(e["box"])
            free = [p for p in cells if 0 <= p[0] < pl["w"] and 0 <= p[1] < pl["h"] and not pl["blocked"][p[1], p[0]]]
            if not free:
                continue
            gx, gy = min(free, key=lambda p: abs(p[0] - pl["at"][0]) + abs(p[1] - pl["at"][1]))
            where = f"(x {cells[0][0]}..{cells[-1][0]}, y {cells[0][1]}..{cells[-1][1]})"
            out.append(f"sortie D {where} {e['to']} : goto {gx} {gy}" if e["gate"] else
                       f"déclencheur ! {where} : y marcher lance une scène ou un message (pas d'autre lieu)")
        return out

    # the game's menus outside a dungeon (2026-11-19, European ROM). A choice menu (pret/pmd-red's MenuStruct; the
    # question's at Q_ITEMS is one) keeps its items' pointer at +0 (12-byte items, as Q_ITEMS'), its cursor's row (u16)
    # at +0x28, the items' count at +0x2C and, while it waits for a choice, -1 at +0x40 and +0x44 (the action chosen,
    # once it is) and 1 in the byte +0x48: found in EWRAM that way (the Bulletin Board / Job List choice, Accept /
    # Info, Take Job / Delete / Info, the field menu). A list's cursor is a MenuInputStruct (the row on the page u16
    # +0x18, the entries on this page +0x1A, a page's +0x1C, the page +0x1E, the pages +0x20, all +0x22) in a block a
    # module's pointer holds while the list is open (0 once it is closed): LISTS (pointer, the cursor's offset).
    LISTS = (("goods", 0x0203D2F0, 0), ("wares", 0x0203D2F8, 0), ("bag", 0x0203D300, 0x54), ("board", 0x0203D3BC, 8),
             ("jobs", 0x0203D3C4, 8), ("dungeons", 0x0203D3F0, 0xBC),
             ("storage", 0x0203D320, 0x4B4), ("team", 0x03001B60, 0x358), ("moves", 0x0203D34C, 0x1C),
             ("remember", 0x0203D350, 0x348), ("iq", 0x0203D318, 0x24),
             ("friend_areas", 0x0203D35C, 0x40), ("species", 0x03001B5C, 0x35C))
    # (2026-11-19, found the same way: a pointer set while the list is open, the cursor's bytes following "down")
    # Kangaskhan Storage's "Take" list (its block: the item ids shown, a byte each, at +4; their counts in STORAGE);
    # Kangaskhan's work KANGASKHAN (0 away from it: then the bag list is to store). The team's list (Gulpin's "who wants
    # to link moves?"; its pointer in IWRAM): the Pokémon shown at +0x1A, an s16 each, their places in the recruited
    # Pokémon (RECRUITS points to them: 0x58 bytes each, the species s16 at +8, the name at +0x4C, 10 bytes). A
    # Pokémon's moves (Gulpin's "Moves"): the block's +8 points to the Pokémon, +0x10 to its moves (8 bytes each: flags
    # +0, 1 there, 2 linked to the one before; the move u16 +2; Gulpin's own copy while linking).
    # Gulpin's work GULPIN (0 away from it)
    KANGASKHAN, RECRUITS, GULPIN = 0x0203D2E4, 0x0203D704, 0x0203D358
    # (2026-11-19) The moves list's block +0 (a byte): 1 Gulpin's links, 2 a move to forget for the one remembered (a
    # fifth row, Gulpin's work +0x1C; the question GULPIN_FORGET under it), 3 the field menu's. Gulpin's "Remember"
    # list (its block: +0 the Pokémon, the moves' ids from +8, a u16 each; the cursor at +0x348): the moves it learnt
    # by its level and knows no more ("There don't appear to be any moves..." when none). These lists and the team's
    # share the game's window 0: a block's MenuInputStruct +0 is its window's number and its window's template follows
    # it (+0x44: x, y, w, h u16, as WINDOWS' at +8); the team's block stays under the moves' and Remember's ones, and
    # every block stays under a dialogue: a list counts while its window has its template's x, y, w. Outside a
    # dungeon the lists show a move's PP as base PP / base PP (the moves' data +0xC: move_pp).
    GULPIN_FORGET, GULPIN_LISTS = 1907, ("team", "moves", "remember", "iq")
    # "Check IQ" (the team's menus): its block (+4 the Pokémon, the skills' ids a byte each from +8, the cursor at
    # +0x24); a skill's name is the string IQ_NAME + id; ★ (switched on: a skill's menu is Switch / Info) when bit id
    # of the Pokémon's u32 +0x20 is set (Torchic's Item Catcher, Course Checker, Item Master: bits 2, 3, 22; bit 3
    # cleared by a test write took Course Checker's star off)
    IQ_NAME, IQ_BITS = 916, 0x20

    def move_pp(self, mid):
        """The move's base PP (as the lists outside a dungeon show it: "20/20"); 0 when not known."""
        self.move_range(1)   # (reads the moves' data once)
        data = self.moves_data[0] if self.moves_data else b""
        at = 0x24 * mid + 0xC
        return data[at] if data and 0 < mid and at < len(data) else 0

    # a move's Info page (Gulpin's lists, the field menu's moves list: "Info"): its work MOVE_INFO (0 closed): the move
    # u16 +8, its window's template at +0x68 (x, y, w u16 at +0x6C: one of the game's windows has them while it shows;
    # the block's other fields differ between Gulpin's two lists). The description: the ROM's table of pointers, a word per move and per language, found by Focus Energy's
    # (move 74) own name in its text ("#c5Focus Energy#r"); "Range": the string MI_RANGE + the move data's byte +0x19,
    # "Type": the string MI_TYPE + its byte +6. Checked: Focus Energy, Ember, Growl, Scratch.
    MOVE_INFO, MI_RANGE, MI_TYPE = 0x0203D354, 250, 1
    move_descs = None

    def move_desc(self, mid):
        """The move's description in the language of the names read ("" when not known)."""
        langs, moves = self.names.get("langs") or {}, self.names.get("moves") or []
        code = next((c for c, v in langs.items() if v.get("moves") == moves), "")
        if self.move_descs is None:
            self.move_descs = {}
        if code not in self.move_descs:
            self.move_descs[code] = 0
            try:
                rom = games.rom_path(self.name).read_bytes()
                key = b"#c5" + moves[74].encode("cp1252", "replace") + b"#r" if len(moves) > 74 and moves[74] else b""
                at = rom.find(key) if key else -1
                while at >= 0 and not self.move_descs[code]:
                    ptr = struct.pack("<I", 0x08000000 + rom.rfind(b"\0", 0, at) + 1)
                    ref = rom.find(ptr)
                    while ref >= 0 and not self.move_descs[code]:
                        t = ref - 4 * 74
                        if ref % 4 == 0 and t >= 0 and all(0x08000000 <= v < 0x08000000 + len(rom) for v in
                                                           struct.unpack_from("<412I", rom, t + 4)):
                            self.move_descs[code] = 0x08000000 + t
                        ref = rom.find(ptr, ref + 1)
                    at = rom.find(key, at + 1)
            except (OSError, ValueError, struct.error):
                pass
        t = self.move_descs[code]
        if not t or not 0 < mid < 413:
            return ""
        raw = self.c_string(struct.unpack("<I", self.rom_read(t + 4 * mid, 4))[0])
        return " ".join(self.clean(raw.replace(b"#n", b" ")).split())

    def move_info(self):
        """A move's Info page when it is open: a line; "" otherwise."""
        p = self.u(self.MOVE_INFO)
        if not self.ok(p):
            return ""
        mid = self.u(p + 8, 2)
        if not 0 < mid < 413 or not any(self.window_is(w, p + 0x6C) for w in range(4)):
            return ""
        return self.move_page(mid)

    def move_page(self, mid, name="", keys="\"b\" pour revenir"):
        """A move's Info page as a line (its description, range, type, PP)."""
        self.move_range(1)
        data = self.moves_data[0] if self.moves_data else b""
        e = data[0x24 * mid:0x24 * mid + 0x24]
        say = (lambda sid: " ".join(self.clean(self.string_id(sid)).split()))
        desc = self.move_desc(mid) or "(texte à lire sur l'image)"
        return (f"page Infos de l'attaque « {name or self.move(mid)} » : {desc}"
                + (f" ; portée : {say(self.MI_RANGE + e[0x19])} ; type : {say(self.MI_TYPE + e[6])}" if len(e) == 0x24 else "")
                + f" ; PP {self.move_pp(mid)} ({keys})")

    # an IQ skill's Info page (Check IQ, a skill, Info; 2026-11-19, European ROM): its work IQ_INFO (0 closed): the
    # skill byte +4 (the next bytes are not cleared), its window's template x y w at +0x30; the text is the string
    # IQ_DESC + id (the name IQ_NAME + id). Checked: Item Catcher, Dedicated Traveler (Gulpin's), Course Checker (the
    # field menu's).
    IQ_INFO, IQ_DESC = 0x0203D31C, 940

    def iq_info(self):
        """An IQ skill's Info page when it is open: a line; "" otherwise."""
        p = self.u(self.IQ_INFO)
        if not self.ok(p):
            return ""
        k = self.u(p + 4, 1)
        if not 0 < k < 24 or not any(self.window_is(w, p + 0x30) for w in range(4)):
            return ""
        say = (lambda sid: " ".join(self.clean(self.string_id(sid)).split()))
        return f"page Infos de la compétence IQ « {say(self.IQ_NAME + k)} » : {say(self.IQ_DESC + k)} (\"b\" pour revenir)"

    # a Pokémon's Summary (the team's menus, "Summary"; 2026-11-19, European ROM; disassembled: 0x0802609C opens it,
    # 0x08095DAC fills its data from the recruit, 0x08095660 draws a page): its work SUMMARY (0 closed): a
    # MenuInputStruct at +0 (the page u16 +0x1E, the pages +0x20), the pages' kinds (u32 each) from +0x34 (2 Stats, 3
    # Features, 5 Info; titles SUM_TITLES), the recruit (s16 +0x48), the game's data from +0x4C (S): species s16 +0,
    # types +0x1A / +0x1B (names: u16 string ids at SUM_TYPE), abilities +0x1C / +0x1D (SUM_ABILITY: "Blaze: Boosts
    # ..."), HP s32 +0x28 / +0x2C, level +0x30, experience +0x34, Attack, Sp. Atk., Defense, Sp. Def. bytes +0x38..
    # +0x3B (their held item's boosts +0x3D, +0x3E, +0x3F, +0x40), the leader byte +0x3C (else Tactics: +0x58,
    # SUM_TACTIC), the held item (flags +0x24, bit 0 held; id +0x26), the joined place +0x20 (SUM_PLACE, 4 bytes
    # each), IQ s16 +0x42 (stars: SUM_IQ[IQ // 10]); the window number +0xE4 and its template's x y w at +0xEC + 0x18 n +
    # 8. The species' data (the word SPECIES_DATA points to it, 0x48 bytes each): size +9 (stars SUM_SIZE), Friend
    # Area +0x16; the category ("Chick") the pointer SUM_CATEGORY + 0x44C x language + 4 (u16 SUM_CAT_INDEX[species] -
    # 1). To the next level: the species' experience table the game keeps for the last species asked (EXP_SPECIES,
    # EXP_TABLE: 12 bytes a level, the experience at +0). Checked against the pictures: Torchic (level 30 by a test
    # write) and Bulbasaur, all three pages.
    SUMMARY, SPECIES_DATA, EXP_SPECIES, EXP_TABLE = 0x0203D388, 0x0203D70C, 0x0203A568, 0x0203A570
    SUM_TITLES = {1: 480, 2: 1297, 3: 1298, 4: 481, 5: 1301}
    SUM_TYPE, SUM_ABILITY, SUM_TACTIC, SUM_PLACE = 0x08272DD8, 0x08272F0C, 0x0827353C, 0x08273354
    SUM_IQ, SUM_SIZE, SUM_CATEGORY, SUM_CAT_INDEX, SUM_NONE = 0x0827376A, 0x082731BC, 0x08214810, 0x08218FF2, 496

    def summary_info(self):
        """A Pokémon's Summary page when it is open: a line; "" otherwise."""
        p = self.u(self.SUMMARY)
        if not self.ok(p):
            return ""
        win, page, pages = self.u(p + 0xE4), self.u(p + 0x1E, 2), self.u(p + 0x20, 2)
        if not (win < 4 and 0 < pages <= 6 and page < pages and self.window_is(win, p + 0xEC + 0x18 * win + 8)):
            return ""
        name, _ = self.recruit(self.s16(p + 0x48))
        return self.summary_page(self.emu.read(p + 0x4C, 0x70), page, pages, self.u(p + 0x34 + 4 * page), name)

    # The dungeon's Summary (its team menu: a Pokémon, "Summary": 4 pages Stats, Status, Features, Info; "Check IQ":
    # one page, IQ Skills; 2026-11-19, European ROM, disassembled): 0x08065284(entity, IQ page only) runs it in its own
    # loop with everything on its stack frame (IWRAM), no work in EWRAM: the pages' kinds (u32 each) at sp+4, the game's
    # data S (the ground Summary's layout, filled by 0x0806D668 from the entity) at sp+0x1C, the page / pages (u32) at
    # sp+0x118 / sp+0x11C, a pointer to S at sp+0x130 (how the frame is found: the word at a equal to a - 0x114), its
    # window's template at sp+0xB4 (x 2, y 2, w 18: the game's window 0 while it is open). The page drawer 0x08095660
    # (shared with the ground) draws kind 1 Status: the statuses, a byte each from S+0x5C (12), rows from S+0x5A - 1
    # (s16; a 0 byte leaves its row empty), names u16 string ids at SUM_STATUS[b], none: string 509 ("No status
    # problems"); kind 4 IQ Skills: the skills k = 1..23 the IQ (S+0x42) reaches (IQ >= the s32 SUM_IQ_MIN[k]),
    # names IQ_NAME + k, ★ when bit k of the 3 bytes at S+0x54 is set, rows from S+0x44 - 1, none: string 510; its
    # cursor is the row (u16) of the game's MenuInputStruct at 0x02030E98 (+0x18 = SUM_IQ_ROW; the small menu's row
    # while "a" has opened it: Switch / Info, the game's window 1). A skill's Info page: window 0 at x 2 y 2 w 26, the
    # skill's id the byte at sp-0xC (the Info call's frame), its text the string IQ_DESC + id. The Status rows have the
    # same cursor and a small menu (Info only); a status's Info page has its byte at sp-8, its text (strings 524..
    # title / description pairs, not in the status bytes' order: Sleep 526, Sleepless 524, Poisoned 538) not read. Checked against the
    # pictures: Torchic's four pages in Tiny Woods and its Check IQ (Item Catcher ★, Course Checker ★, Dedicated
    # Traveler, Item Master ★, Exclusive Move-User; the cursor moved; Switch took Course Checker's ★ off), the Info
    # pages of Course Checker and Item Master; statuses written in S for the test (r9stat.py).
    SUM_STATUS, SUM_IQ_MIN, SUM_IQ_ROW, SUM_STACK = 0x0827300E, 0x082723F8, 0x02030EB0, (0x03007000, 0x03007F00)

    def dungeon_summary_info(self):
        """The dungeon's Summary / Check IQ page when it is open: a line; "" otherwise."""
        lo, hi = self.SUM_STACK
        try:
            raw = self.emu.read(lo, hi - lo)
        except ValueError:
            return ""
        words = np.frombuffer(raw, "<u4")
        for i in np.nonzero(words == np.arange(lo - 0x114, hi - 0x114, 4, dtype=np.uint32))[0]:
            o = 4 * int(i) - 0x130   # (sp - lo)
            if o < 0:
                continue
            page, pages = struct.unpack_from("<II", raw, o + 0x118)
            if not (0 < pages <= 6 and page < pages):
                continue
            kind = struct.unpack_from("<I", raw, o + 4 + 4 * page)[0]
            wins = [tuple(self.u(self.WINDOWS + 0x18 * n + k, 2) for k in (8, 0xA, 0xC)) for n in range(4)]
            if kind in (1, 4) and wins[0] == (2, 2, 26) and o >= 0xC:   # (an Info page: the skill at sp-0xC, the status at sp-8)
                k = raw[o - (0xC if kind == 4 else 8)]
                say = (lambda sid: " ".join(self.clean(self.string_id(sid)).split()))
                if kind == 4 and 0 < k < 24:
                    return (f"page Infos de la compétence IQ « {say(self.IQ_NAME + k)} » : {say(self.IQ_DESC + k)} "
                            "(\"b\" pour revenir)")
                if kind == 1 and k and k in raw[o + 0x1C + 0x5C:o + 0x1C + 0x68]:
                    title, text = self.status_help(k)
                    return (f"page Infos du statut « {title or say(self.rom_u16(self.SUM_STATUS, k))} » : "
                            + (text or "(son texte : lis l'image)") + " (\"b\" pour revenir)")
            if wins[0] != struct.unpack_from("<3H", raw, o + 0xB4 + 8):
                continue
            name = self.dungeon_mon_name(struct.unpack_from("<I", raw, o + 0x114)[0])
            return self.summary_page(raw[o + 0x1C:o + 0x1C + 0x70], page, pages, kind, name, any(v[2] for v in wins[1:]))
        return ""

    # A status's Info page (the Summary's Status page, "a", Info; 2026-11-19, European ROM; disassembled: 0x0806612C
    # draws it, 0x080942E8 / 0x08094320 give its title / text ids): the status byte b names the string SUM_STATUS_KEY[b]
    # (u16 ids, 391 + b: "#c5Sleep#r", "#c5Poisoned#r"), which the game looks up (0x0809DEB4) in its keyword table
    # HELP_WORDS (title id u16, text id u16; a 0 title ends it) by the title's text up to "#r": the page shows that
    # entry's title and text (Asleep -> 526 / 527 "The Pokémon falls asleep...", Poisoned -> 538 / 539).
    SUM_STATUS_KEY, HELP_WORDS = 0x082730C0, 0x082731C8

    def status_help(self, b):
        """(title, text) of the status b's Info page; ("", "") when not found."""
        if not 0 < b < 64:
            return "", ""
        key = self.string_id(self.rom_u16(self.SUM_STATUS_KEY, b)).split(b"#r")[0]
        for i in range(200):
            t, s = struct.unpack("<HH", self.rom_read(self.HELP_WORDS + 4 * i, 4))
            if not t:
                break
            if key and self.string_id(t).split(b"#r")[0] == key:
                return (" ".join(self.clean(self.string_id(t)).split()),
                        " ".join(self.clean(self.string_id(s).replace(b"\n", b" ")).split()))
        return "", ""

    # The dungeon's team (2026-11-19, European ROM): the team's entities at D_TEAM in the dungeon (4 words; the team
    # menu's rows in that order, 0x08064974); a monster's team index is the byte +0xA of its data (E_DATA); the
    # dungeon's copy of the team follows the recruits (RECRUITS + TEAM_COPY): 4 entries of 0x64 bytes (flags u16 +0,
    # bit 0 used; leader +2, level +3, species s16 +0xE, exp +0x18, the name +0x58, 10 bytes: the nickname, or the
    # species' name for one without). Torchic "AB" had index 1, Bulbasaur 0.
    D_TEAM, TEAM_COPY = 0x1357C, 0x58 * 413

    def dungeon_mon_name(self, e):
        """A team member's name in a dungeon (its nickname, else the species' name the game keeps); "" for others."""
        m = self.u(e + self.E_DATA) if self.ok(e) else 0
        rec = self.u(self.RECRUITS)
        if not self.ok(m) or self.u(m + 6, 1) or not self.ok(rec):
            return ""
        k = self.u(m + 0xA, 1)
        a = rec + self.TEAM_COPY + 0x64 * k
        if k >= 4 or not self.u(a, 2) & 1:
            return ""
        return self.clean(self.c_string(a + 0x58)[:10]).strip()

    def dungeon_team(self, d):
        """[(name, species, leader)] of the team in the dungeon, in the team menu's order."""
        out = []
        for k in range(4):
            e = self.u(d + self.D_TEAM + 4 * k)
            m = self.u(e + self.E_DATA) if self.ok(e) else 0
            if self.ok(m) and self.u(e) == 1:
                species = self.species(self.u(m + 2, 2))
                out.append((self.dungeon_mon_name(e) or species, species, bool(self.u(m + 7, 1))))
        return out

    # The dungeon menu ("b" in a dungeon; 2026-11-19, European ROM; disassembled: 0x080628EC runs it, 0x08063084 draws
    # it). Its texts are the dungeon's own: per language (Q_LANG) a word to a word to the text (DM_LABELS: Moves,
    # Items, Team, Others, Ground; "#_\x01." before each is a placing code). Every dungeon menu uses the game's
    # MenuInputStruct DM_MENU (row u16 +0x18, rows +0x1A, pages +0x20). The menu: the game's window 0 at x 2 y 3 w 6
    # h 7, 5 rows. Team (0x0806467C): window 0 at x 2 y 2 or 3 w 14, its rows the team (D_TEAM); a member's menu
    # (window 1 at x 18 y 4 w 10, h 12 x rows // 8): its actions u16 every 4 bytes at DM_SUB, their count (u32) at
    # DM_SUB_N (both stay after it closes), the member's row (s32) at DM_TEAM_ROW; an action's name: per language a
    # word at DM_ACTIONS to entries of 8 bytes (the text's pointer first; 27 Summary, 25 Moves, 28 Talk, 48 Check IQ,
    # 26 Tactics). Others (0x08068C00..): window 0 at x 2 y 2 w 18, h (12 rows + 7) // 8 + 2, no pages; its rows
    # DM_OTHERS (Game Options, Quicksave or Give Up, Message log, Mission objectives, then Recruitment search when the
    # dungeon's byte +0x658 is set, 6 rows; Hints), title DM_OTHERS_TITLE. Its "Quicksave or Give Up" (0x08068A80, drawn
    # by 0x08068E90): the same window with 2 rows, the actions 43 Quicksave and 46 Give Up, title DM_QUICK_TITLE; told
    # from other 2-row lists by its return address DM_QUICK_AT on the IWRAM stack (the menu's own, while it waits).
    DM_MENU, DM_SUB, DM_SUB_N, DM_TEAM_ROW, DM_ACTIONS = 0x02030E98, 0x02030ECC, 0x02030EF4, 0x020312E8, 0x081C9B90
    DM_LABELS = (0x081CD218, 0x081CD22C, 0x081CD240, 0x081CD254, 0x081CD268)
    DM_OTHERS, DM_RECRUIT, DM_OTHERS_TITLE = (0x081CD27C, 0x081CD290, 0x081CD2A4, 0x081CD2B8, 0x081CD2F4), 0x081CD2CC, 0x081CD128
    DM_QUICK_TITLE, DM_QUICK_AT = 0x081CD114, 0x08068AA9

    def dungeon_text(self, table):
        """A dungeon text from its per-language table (a word to a word to the text); "" when not read."""
        p = struct.unpack("<I", self.rom_read(table + 4 * min(self.u(self.Q_LANG), 4), 4))[0]
        q = struct.unpack("<I", self.rom_read(p, 4))[0] if 0x08000000 <= p < 0x0A000000 else 0
        raw = self.c_string(q) if 0x08000000 <= q < 0x0A000000 else b""
        return " ".join(self.clean(re.sub(rb"#_[\x00-\xff]\.", b"", raw)).split())

    def action_name(self, a):
        """A dungeon action's name (a member's menu: Summary, Moves...); "?" when not read."""
        t = struct.unpack("<I", self.rom_read(self.DM_ACTIONS + 4 * min(self.u(self.Q_LANG), 4), 4))[0]
        p = struct.unpack("<I", self.rom_read(t + 8 * a, 4))[0] if 0x08000000 <= t < 0x0A000000 and 0 <= a < 200 else 0
        return " ".join(self.clean(self.c_string(p)).split()) if 0x08000000 <= p < 0x0A000000 else "?"

    # The dungeon menu's info box (0x08063084 draws it when the menu opens from play: the game's window 1 at x 10 y 4
    # w 17 the dungeon's name, window 2 at x 2 y 13 w 26 h 6 the box): the team's names and HP (D_TEAM, data +0xE /
    # +0x10), the leader's Belly (data +0x13C / +0x140, 16.16: the game shows the whole part, one more when a fraction
    # is left), the money carried, the weather (the dungeon's byte D_WEATHER; its names per language at WEATHERS),
    # the play time (PLAY_TIME: a word to hours s16, minutes, seconds); the labels DM_BOX ("Belly:" before "#>").
    D_WEATHER, WEATHERS, PLAY_TIME = 0xE264, 0x081CA4A0, 0x0203E50C
    DM_BOX = (0x081CA11C, 0x081CA130, 0x081CA144, 0x081CA158)

    # Others' screens (2026-11-19, European ROM), each told by its return address on the IWRAM stack (the list or page
    # waits there) and its window 0. Game Options (0x08068720; OPT_AT[0], x 2 y 2 w 12 h 7): Dungeon / Others /
    # Default (OPT_TEXTS: the title, then the rows); Dungeon (0x08068814; OPT_AT[1], w 24 h 10): 5 rows, Others
    # (0x080688FC; OPT_AT[2], w 24 h 4): 1 row; a row's text is "Speed#=P.Slow#=\x88.Fast" (OPT_ROWS, OPT_WINDOWS:
    # the label, then each value after a "#=", a place byte and "."), its value the byte OPT_WORK + row (Others':
    # +8) of the copy being edited (left / right change it; leaving asks "Change the settings?"; Default asks
    # "Reset the options to their default setting?": both read as questions). Hints (0x08069764; HINT_AT[0], w 12
    # h 13): 7 rows, the names an array of pointers per language (HINT_NAMES); a hint's page (0x08069944;
    # HINT_AT[1], w 24 h 14): DM_MENU's page (+0x1E) of 7, its text from HINT_TEXTS (per language an array of
    # pointers; 5 more words for the other control style: the options' byte +9, OPTIONS). Mission objectives
    # (0x08068B5C runs the common screen 0x08033DF0; OBJ_AT, its block at OBJECTIVES: the kind in the byte +0xC):
    # kind 0 with the script variable 0x14 (the story dungeon entered; not -1, 0x50..0x52) shows the string whose
    # id is the u16 OBJ_STORY + 4 x that variable ("Rescue Magnemite."); a script variable: its 16-byte descriptor
    # at STORY_VARS (type s16, the value's offset s16 +4 from STORY_VALUES, its bit s16 +6), as Sky's.
    OPT_AT, HINT_AT, OBJ_AT = (0x08068743, 0x0806883F, 0x08068927), (0x08069787, 0x08069AD1), 0x08068B7D
    OPT_TEXTS, OPT_WINDOWS, OPT_WORK = (0x081CD100, 0x081CD024, 0x081CD038, 0x081CD04C), 0x081CD0C4, 0x02031370
    OPT_ROWS = (0x081CD060, 0x081CD074, 0x081CD088, 0x081CD09C, 0x081CD0B0)
    HINT_TITLE, HINT_NAMES, HINT_TEXTS, OPTIONS = 0x081CD86C, 0x081CD880, 0x081CD894, 0x0203E4FC
    OBJECTIVES, OBJ_TITLE, OBJ_STORY, STORY_VARS, STORY_VALUES = 0x0203D434, 0x6F8, 0x08271CF0, 0x080BD5EC, 0x02000A88

    def story_var(self, v):
        """The game's script variable v (see STORY_VARS); None when not read."""
        typ, _, at, bit = struct.unpack("<4h", self.rom_read(self.STORY_VARS + 16 * v, 8))
        a = self.STORY_VALUES + at
        if not self.ok(a):
            return None
        if typ == 1:
            return self.u(a + (bit >> 3), 1) >> (bit & 7) & 1
        size = {2: 1, 3: 1, 4: 1, 5: 2, 6: 2}.get(typ, 4)
        val = self.u(a, size)
        return val - (1 << 8 * size) if typ in (4, 6, 8) and val >> (8 * size - 1) else val

    def dungeon_raw(self, table, k=0):
        """The bytes of a dungeon text: the per-language table's word points to pointers, the k-th one to the text."""
        p = struct.unpack("<I", self.rom_read(table + 4 * min(self.u(self.Q_LANG), 4), 4))[0]
        q = struct.unpack("<I", self.rom_read(p + 4 * k, 4))[0] if 0x08000000 <= p < 0x0A000000 else 0
        return self.c_string(q) if 0x08000000 <= q < 0x0A000000 else b""

    def dungeon_others_info(self, d):
        """In a dungeon, one of the screens behind Others (Game Options and its pages, Mission objectives, Hints and a
        hint's page) when open: a line; "" otherwise."""
        win = tuple(self.u(self.WINDOWS + k, 2) for k in (8, 0xA, 0xC, 0xE))
        if win[:2] != (2, 2) or win[2] not in (12, 24):
            return ""
        try:
            stack = np.frombuffer(self.emu.read(0x03007A00, 0x200), "<u4")
        except ValueError:
            return ""
        on = (lambda a: bool((stack == a).any()))
        row, n, page, pages = (self.u(self.DM_MENU + o, 2) for o in (0x18, 0x1A, 0x1E, 0x20))
        say = (lambda raw: " ".join(self.clean(raw).split()))
        keys = "press \"down\" / \"up\" pour le déplacer, \"a\" pour valider, \"b\" pour revenir"

        def menu(head, labels, cur, tail=keys):
            return (head + " : " + " / ".join(f"{k + 1}) {s}" for k, s in enumerate(labels))
                    + f" (le curseur est sur {cur + 1}) {labels[cur].split(' = ')[0]} : {tail})")
        if win == (2, 2, 12, 7) and n == 3 and row < 3 and on(self.OPT_AT[0]):
            return menu(f"liste « {self.dungeon_text(self.OPT_TEXTS[0]) or 'Game Options'} » à l'écran",
                        [self.dungeon_text(t) or "?" for t in self.OPT_TEXTS[1:]], row)
        for at, size, tables, first, title in ((self.OPT_AT[1], (24, 10), self.OPT_ROWS, 0, self.OPT_TEXTS[1]),
                                               (self.OPT_AT[2], (24, 4), (self.OPT_WINDOWS,), 8, self.OPT_TEXTS[2])):
            if win[2:] == size and n == len(tables) and row < n and on(at):
                rows = []
                for k, t in enumerate(tables):
                    parts = self.dungeon_raw(t).split(b"#=")
                    vals, v = [say(p[2:]) for p in parts[1:]], self.u(self.OPT_WORK + first + k, 1)
                    rows.append(f"{say(parts[0])} = {vals[v] if v < len(vals) else '?'} (choix : {' | '.join(vals)})")
                return menu(f"options « {self.dungeon_text(title) or '?'} » à l'écran", rows, row,
                            "press \"left\" / \"right\" pour changer sa valeur, \"down\" / \"up\" pour déplacer le curseur, "
                            "\"b\" pour revenir : le jeu demande alors s'il faut garder les changements")
        if win == (2, 2, 12, 13) and n == 7 and row < 7 and on(self.HINT_AT[0]):
            return menu(f"liste « {self.dungeon_text(self.HINT_TITLE) or 'Hints'} » à l'écran",
                        [say(self.dungeon_raw(self.HINT_NAMES, k)) or "?" for k in range(7)], row,
                        keys.replace("pour valider", "ouvre sa page"))
        if win == (2, 2, 24, 14) and pages == 7 and page < 7 and on(self.HINT_AT[1]):
            opts = self.u(self.OPTIONS)
            other = 20 if self.ok(opts) and self.u(opts + 9, 1) else 0
            lines = [say(line) for line in self.dungeon_raw(self.HINT_TEXTS + other, page).split(b"\n") if line.strip()]
            text = (" / " if all(": " in s for s in lines) else " ").join(lines)   # (a list of keys, or sentences)
            return (f"page d'aide « {say(self.dungeon_raw(self.HINT_NAMES, page)) or '?'} » ({page + 1}/7 ; \"left\" / \"right\" : "
                    "page, \"b\" pour revenir) : " + (text or "(son texte : lis l'image)"))
        b = self.u(self.OBJECTIVES)
        if win[2] == 24 and self.ok(b) and on(self.OBJ_AT):
            v = self.story_var(0x14) if not self.u(b + 0xC, 1) else None
            sid = self.rom_u16(self.OBJ_STORY, 2 * v) if v is not None and 0 <= v <= 0x1E else 0
            text = " ".join(self.clean(self.string_id(sid).replace(b"\n", b" ")).split()) if sid else ""
            if self.u(b + 0xC, 1) == 2:   # (a dungeon of jobs: the jobs taken there)
                text = self.objective_jobs(self.u(b + 0xD, 1))
            return (f"écran « {' '.join(self.clean(self.string_id(self.OBJ_TITLE)).split()) or 'Objectives'} » ("
                    f"{self.dungeon_text(self.DM_OTHERS[3]) or 'Mission objectives'}) : " + (text or "(son texte : lis l'image)")
                    + " (\"b\" pour revenir)")
        return ""

    # Mission objectives in a dungeon of jobs (2026-11-20, European ROM; disassembled: 0x08033F34 draws the screen; its
    # kind, the block's byte +0xC, is the dungeon's byte +0x678: 0 the story's, 1 a rescue by mail, 2 jobs): a row per
    # job of the Job List (JOBS, 8 of 0x14 bytes; 0x0809CB74) in this dungeon (+4) whose state (+0) is not 0, 5 or 7
    # (0x0809CA90 counts 6, 8, 9; none: string OBJ_JOBS[0], "Just go!"): the floor ("B3F": per language two
    # pointers at FLOOR_FMT_RAM, the second for a dungeon that goes down; none for an item to find), then by the job's
    # kind (+1) "Find %s" (3, the item +0x10), "Bring %s" (4), "Escort to %s" (2, the target +0xE), else "Rescue %s"
    # (OBJ_JOBS[1..4]).
    OBJ_JOBS, FLOOR_FMT_RAM = (0x6F9, 0x6FA, 0x6FB, 0x6FD, 0x6FC), 0x0203D40C

    def objective_jobs(self, dungeon):
        """The Mission objectives' rows of the jobs taken in the dungeon: a text."""
        say = (lambda sid, s="": " ".join(self.clean(self.string_id(sid)).split()).replace("%s", s))
        lang = min(self.u(self.Q_LANG), 4)
        up = self.rom_read(self.DUNGEON_DATA + 16 * dungeon, 1)[0] if dungeon < 64 else 1
        fmt = " ".join(self.clean(self.c_string(self.u(self.FLOOR_FMT_RAM + 8 * lang + 4 * (up == 0)))).split())
        jobs = [self.JOBS + 0x14 * k for k in range(8) if self.u(self.JOBS + 0x14 * k + 4, 1) == dungeon]
        if not any(self.u(a, 1) in (6, 8, 9) for a in jobs):
            return say(self.OBJ_JOBS[0])
        rows = []
        for a in jobs:
            if self.u(a, 1) in (0, 5, 7):
                continue
            kind, floor = self.u(a + 1, 1), self.u(a + 5, 1)
            item, target = self.game_item(self.u(a + 0x10, 1)), self.species(self.s16(a + 0xE))
            goal = (say(self.OBJ_JOBS[1], item) if kind == 3 else say(self.OBJ_JOBS[2], item) if kind == 4 else
                    say(self.OBJ_JOBS[3], target) if kind == 2 else say(self.OBJ_JOBS[4], target))
            rows.append((fmt.replace("%d", str(floor)) + " : " if kind != 3 and "%d" in fmt else "") + goal)
        return " / ".join(rows) or say(self.OBJ_JOBS[0])

    # Others' Recruitment search (in a dungeon whose byte +0x658 is set, not on a floor whose s16 +0x3A14 is 1..0x31;
    # 2026-11-20, European ROM; disassembled: 0x08069B84 runs it, called from Others' 0x0806858C (its return address RS_AT on the IWRAM stack:
    # the screen's frame starts 0xA14 below it), 0x0806A0F4 fills its two pages, 0x08069D84 draws one): two pages of
    # 0x4FC bytes from the frame (DM_MENU's page +0x1E of 2): "Potential recruits" / "Recruited Pokémon" (titles
    # RS_TITLES): the species (s16 each from +0), a colour byte each from +0x350 (page 1: 2 red: the dungeon's spawn
    # entry has no normal weight, only its second one; page 2: 6 yellow: in the team but not yet among the recruits,
    # one who joined on this adventure; 7 white), their count (u32) at +0x4F8; 8 rows from RS_FIRST (s32; up / down
    # scroll); no cursor. Window 0 at x 2 y 2 w 18 h 14. None: "None"; a dungeon where none joins says so in a box.
    RS_AT, RS_TITLES, RS_FIRST = 0x080686D7, (0x081CD308, 0x081CD31C), 0x02031380

    def dungeon_recruits_info(self):
        """In a dungeon, Others' Recruitment search when open: a line; "" otherwise."""
        if tuple(self.u(self.WINDOWS + k, 2) for k in (8, 0xA, 0xC, 0xE)) != (2, 2, 18, 14):
            return ""
        try:
            raw = self.emu.read(0x03007000, 0xD00)
        except ValueError:
            return ""
        words = np.frombuffer(raw, "<u4")
        page, pages = self.u(self.DM_MENU + 0x1E, 2), self.u(self.DM_MENU + 0x20, 2)
        for i in np.flatnonzero(words == self.RS_AT).tolist():
            o = 4 * i - 0xA14
            if o < 0 or pages != 2 or page > 1:
                continue
            o += 0x4FC * page
            n = struct.unpack_from("<I", raw, o + 0x4F8)[0]
            if n > 0x1A4:
                continue
            first = self.u(self.RS_FIRST)
            first = first if first < max(n, 1) else 0
            rows = []
            for k in range(n):
                sp = struct.unpack_from("<h", raw, o + 2 * k)[0]
                colour = raw[o + 0x350 + k]
                rows.append(self.species(sp) + {2: " (en rouge : pas parmi les apparitions ordinaires de l'étage)",
                                                6: " (en jaune : dans l'équipe, venu pendant cette exploration)"}.get(colour, ""))
            title = self.dungeon_text(self.RS_TITLES[page]) or "?"
            shown = rows[first:first + 8]
            return (f"liste « {title} » à l'écran ({self.dungeon_text(self.DM_RECRUIT) or 'Recruitment search'}, page "
                    f"{page + 1}/2 ; \"left\" / \"right\" : l'autre liste ; rien à choisir, \"b\" pour revenir) : "
                    + (" / ".join(shown) if shown else self.dungeon_text(self.DI_NONE) or "None")
                    + (f" (lignes {first + 1}-{first + len(shown)} sur {n} ; \"down\" / \"up\" fait défiler)" if n > 8 else ""))
        return ""

    # "The Last Outing" (the page shown once the leader has fainted, before "The next morning..." or the rescue's
    # questions; 2026-11-20, European ROM; disassembled: 0x080891F0 shows it, 0x0809A618 draws it): its return address
    # LO_AT on the IWRAM stack, window 0 at x 3 y 3 w 24 h 14, title LO_TITLE. The record at the dungeon's +LO_RECORD:
    # +0 the name of who beat the leader (10 bytes), +0xA the leader's name, +0x14 the cause (s16: a move id up to
    # 0x1F3, "$m0's $i0." (who, the move); else the table LO_CAUSES (4 bytes from 0x1F4: a byte, set: "$m1 was
    # defeated by" before it; the string id u16 +2: "fainted from hunger.")), +0x18 the dungeon, +0x1C the held item
    # (flags, quantity, id), +0x20 the experience (u32), +0x24 the HP (s16), Attack +0x26, Sp. Atk. +0x27, Defense +0x28,
    # Sp. Def. +0x29 (their boosts +0x2B..+0x2E), the level +0x2A. Its labels: the string ids u16 at LO_STR ("Place:",
    # "Level", "Exp. Pts.", "HP"...; 15 "None").
    LO_AT, LO_TITLE, LO_RECORD, LO_CAUSES, LO_STR = 0x080892A5, 0x081CCFAC, 0x1CE98, 0x08273584, 0x08273660

    def last_outing_info(self, d):
        """After the leader fainted, "The Last Outing" when it is on screen: a line; "" otherwise."""
        if tuple(self.u(self.WINDOWS + k, 2) for k in (8, 0xA, 0xC, 0xE)) != (3, 3, 24, 14):
            return ""
        try:
            stack = np.frombuffer(self.emu.read(0x03007A00, 0x300), "<u4")
        except ValueError:
            return ""
        if not (stack == self.LO_AT).any():
            return ""
        rec = d + self.LO_RECORD
        say = (lambda k: " ".join(self.clean(re.sub(rb"#>\d+\.", b" ", self.string_id(self.rom_u16(self.LO_STR, k)))).split()))
        name = (lambda o: " ".join(self.clean(self.c_string(rec + o)[:10]).split()).replace("½", "♂").replace("¾", "♀"))
        cause = self.s16(rec + 0x14)
        if 0 < cause <= 0x1F3:
            text, by = say(0).replace("$m0", name(0)).replace("$i0", self.game_move(cause)), True
        else:
            by, sid = struct.unpack("<BxH", self.rom_read(self.LO_CAUSES + 4 * (cause - 0x1F4), 4)) if cause > 0x1F3 else (0, 0)
            text = " ".join(self.clean(self.string_id(sid)).split()) if sid else "?"
        who = say(2 if by else 3).replace("$m1", name(0xA))
        stat = (lambda o, b: self.u(rec + o, 1) + self.u(rec + b, 1))
        level = say(4 if self.u(rec + 0x2A, 1) <= 99 else 5).replace("$d1", str(self.u(rec + 0x2A, 1))).replace("$d0", str(self.u(rec + 0x20)))
        held = self.game_item(self.u(rec + 0x1E, 1)) if self.u(rec + 0x1C, 1) & 1 else say(15)
        return (f"page « {self.dungeon_text(self.LO_TITLE) or 'The Last Outing'} » à l'écran (le chef est tombé KO ; \"a\" pour la "
                f"suite) : {say(1).replace('$m0', self.dungeon_name(self.u(rec + 0x18, 1)))} ; {who} {text} ; {level} ; "
                f"{say(6).replace('$d0', str(self.s16(rec + 0x24)))} ; "
                + " ; ".join(say(k).replace("$d0", str(stat(o, b))).replace("$d1", str(stat(o, b)))
                             for k, o, b in ((7, 0x26, 0x2B), (8, 0x28, 0x2D), (9, 0x27, 0x2C), (10, 0x29, 0x2E)))
                + f" ; objet tenu : {held}")

    # The stairs' menu (on the stairs, or menu, Ground; 2026-11-20, European ROM; disassembled: 0x08068170 runs it,
    # 0x08068320 draws its title, 0x080683A4 its actions, 0x08068420 its Info page): its kind (0x08046AF4) 2 "Rescue
    # Point" when the dungeon's byte +0x678 is 1 (a rescue) and its byte +0x64D is the floor, 1 "Warp Zone" when the
    # s16 at the dungeon's +0x3A14 is 1..0x31, else 0 "Stairs" (titles DT_TITLES in that order); the menu waits with
    # DT_AT on the IWRAM stack (window 0 the title at x 2 y 2 w 18 h 4, window 1 the actions at x 22 y 4 w 6: DM_SUB,
    # Proceed / Info), its Info page with DT_INFO_AT (window 0 at x 2 y 2 w 26): the text DT_INFO (per language a word
    # to a pointer per kind).
    DT_AT, DT_INFO_AT, DT_TITLES, DT_INFO = 0x0806822D, 0x080684EB, (0x081CCFE8, 0x081CD010, 0x081CCFFC), 0x081C9BA4

    def stairs_info(self, d):
        """In a dungeon, the stairs' menu or its Info page when open: a line; "" otherwise."""
        wins = [tuple(self.u(self.WINDOWS + 0x18 * n + k, 2) for k in (8, 0xA, 0xC, 0xE)) for n in range(2)]
        if wins[0][:2] != (2, 2) or wins[0][2] not in (18, 26):
            return ""
        try:
            stack = np.frombuffer(self.emu.read(0x03007900, 0x300), "<u4")
        except ValueError:
            return ""
        kind = (2 if self.u(d + 0x678, 1) == 1 and self.u(d + 0x64D, 1) == self.u(d + self.D_FLOOR, 1)
                else 1 if 0 < self.s16(d + 0x3A14) <= 0x31 else 0)
        title = self.dungeon_text(self.DT_TITLES[kind]) or "Stairs"
        if wins[0][2] == 26 and (stack == self.DT_INFO_AT).any():
            text = " ".join(self.clean(self.dungeon_raw(self.DT_INFO, kind)).split()) or "(son texte : lis l'image)"
            return f"page Infos « {title} » : {text} (\"b\" pour revenir)"
        row, n = self.u(self.DM_MENU + 0x18, 2), self.u(self.DM_MENU + 0x1A, 2)
        acts = self.sub_actions()
        if wins[0] == (2, 2, 18, 4) and wins[1][:3] == (22, 4, 6) and acts and n == len(acts) and row < n and (stack == self.DT_AT).any():
            what = ("passer à l'étage suivant (au dernier étage : sortir du donjon)" if kind == 0 else
                    "s'en servir" if kind == 1 else "le point de secours (lis l'image)")
            return (f"menu « {title} » à l'écran (sous le chef ; {acts[0].split(' (')[0]} : {what}) : "
                    + " / ".join(f"{k + 1}) {s}" for k, s in enumerate(acts))
                    + f" (le curseur est sur {row + 1}) {acts[row]} : press \"down\" / \"up\" pour le déplacer, \"a\" pour "
                    "valider, \"b\" pour revenir)")
        return ""

    def dungeon_box(self, d):
        """The dungeon menu's info box as the game shows it: a text ("" when its windows are not there)."""
        if tuple(self.u(self.WINDOWS + 0x18 * 2 + k, 2) for k in (8, 0xA, 0xC)) != (2, 13, 26):
            return ""
        label = (lambda t: self.dungeon_text(t).split("#>")[0].replace("$-", "").strip() or "?")
        team, lead = [], 0
        for e in self.team_entities(d):
            m = self.u(e + self.E_DATA) if e else 0
            if m:
                team.append(f"{self.dungeon_mon_name(e) or self.species(self.u(m + 2, 2))} {self.s16(m + self.M_HP)}/{self.s16(m + 0x10)}")
                lead = lead or (m if self.u(m + 7, 1) else 0)
        belly = (lambda a: self.s16(a) + bool(self.u(a + 2, 2)))
        p = struct.unpack("<I", self.rom_read(self.WEATHERS + 4 * min(self.u(self.Q_LANG), 4), 4))[0]
        p = struct.unpack("<I", self.rom_read(p + 4 * self.u(d + self.D_WEATHER, 1), 4))[0] if 0x08000000 <= p < 0x0A000000 else 0
        weather = " ".join(self.clean(self.c_string(p)).split()) if 0x08000000 <= p < 0x0A000000 else "?"
        t = self.u(self.PLAY_TIME)
        play = f"{min(self.s16(t), 9999)}:{self.u(t + 2, 1):02d}:{self.u(t + 3, 1):02d}" if self.ok(t) else "?"
        return (f" ; encadré sous le menu : {self.dungeon_name(self.u(d + self.D_ID, 1))} ; PV {', '.join(team)}"
                + (f" ; {label(self.DM_BOX[0])} {belly(lead + self.M_BELLY)}/{belly(lead + self.M_BELLY + 4)}" if lead else "")
                + f" ; {label(self.DM_BOX[1])} {self.money()} Poké ; {label(self.DM_BOX[2])} {weather} ; {label(self.DM_BOX[3])} {play}")

    def dungeon_menu_info(self):
        """In a dungeon, the dungeon menu, its team list, a member's menu or the Others list when open: a line; ""."""
        d = self.dungeon()
        if not d:
            return ""
        wins = [tuple(self.u(self.WINDOWS + 0x18 * n + k, 2) for k in (8, 0xA, 0xC, 0xE)) for n in range(4)]
        row, n, pages = (self.u(self.DM_MENU + o, 2) for o in (0x18, 0x1A, 0x20))
        keys = "press \"down\" / \"up\" pour le déplacer, \"a\" pour valider, \"b\" pour revenir"

        def menu(head, labels, cur, tail=keys):
            return (head + " : " + " / ".join(f"{k + 1}) {s}" for k, s in enumerate(labels))
                    + f" (le curseur est sur {cur + 1}) {labels[cur]} : {tail})")
        if wins[0] == (2, 3, 6, 7) and n == 5 and row < 5:
            return menu("menu du donjon à l'écran", [self.dungeon_text(t) or "?" for t in self.DM_LABELS], row,
                        keys.replace("pour revenir", "pour le fermer")) + self.dungeon_box(d)
        if wins[0][0] == 2 and wins[0][1] in (2, 3) and wins[0][2] == 14:
            team = [name + (f" ({species})" if species != name else "") + " (chef)" * lead
                    for name, species, lead in self.dungeon_team(d)]
            if not wins[1][2] and team and n == len(team) and row < n:
                return menu(f"liste de l'équipe à l'écran ({self.dungeon_text(self.DM_LABELS[2]) or 'Team'})", team, row,
                            keys.replace("pour valider", "ouvre son menu (Summary, Moves...)"))
            k, who = self.u(self.DM_SUB_N), self.u(self.DM_TEAM_ROW)
            if wins[1][:3] == (18, 4, 10) and 0 < k <= 10 and n == k and row < k and wins[1][3] == 12 * k // 8:
                acts = self.sub_actions()
                return menu("menu de " + (team[who] if who < len(team) else "?") + " à l'écran", acts, row)
            return ""
        if wins[0][:3] == (2, 2, 18) and not pages and n in (5, 6) and row < n and wins[0][3] == (12 * n + 7) // 8 + 2:
            rows = [self.dungeon_text(t) or "?" for t in self.DM_OTHERS]
            if n == 6:
                rows.insert(4, self.dungeon_text(self.DM_RECRUIT) or "?")
            return menu(f"liste « {self.dungeon_text(self.DM_OTHERS_TITLE) or 'Others'} » à l'écran", rows, row)
        if wins[0] == (2, 2, 18, 5) and not pages and n == 2 and row < 2:
            try:
                stack = np.frombuffer(self.emu.read(0x03007A00, 0x200), "<u4")
            except ValueError:
                stack = np.zeros(0, np.uint32)
            if (stack == self.DM_QUICK_AT).any():
                return menu(f"liste « {self.dungeon_text(self.DM_QUICK_TITLE) or 'Quicksave'} » à l'écran",
                            [self.action_name(43), self.action_name(46)], row,
                            keys + " ; Quicksave sauvegarde et revient au menu titre (Continue reprend ici), Give Up "
                            "abandonne le donjon")
        return ""

    # The dungeon's Items list (menu, Items; 2026-11-19, European ROM; disassembled: 0x08063570 runs it, 0x08063BE0
    # draws a page, 0x080645A8 lists the pages, 0x08064144 builds an item's menu, 0x0806625C asks "to whom",
    # 0x08064568 shows an item's Info). Its pages (s16 each at DI_PAGES, their count s32 at DI_PAGE_N): 0 / 1 the
    # toolbox's items 1-10 / 11-20 (only in a dungeon whose byte D_TOOLBOX is set: Tiny Woods has none, what is
    # picked up there is held), 2 the item under the leader, 4 + k the item held by the team's member k (D_TEAM). The
    # list uses DM_MENU (row +0x18, rows +0x1A, page +0x1E, pages +0x20); window 0 at x 2 y 2 w 18, h 16 (toolbox)
    # or 4. An item is 4 bytes (flags: 1 there, 2 a shop's, 8 sticky, 0x10 set; quantity; id); the game writes a
    # thrown item (ITEM_DATA's category, +0xC, 0 or 1) "Gravelerock 4", a sticky one after the font's 0x87 0x44, a
    # set one after 0x87 0x41. An item's menu: window 1 at x 22 y 4 w 6, the actions at DM_SUB (u16 id, the item's
    # id, 1 = can be chosen; DM_SUB_N of them), the item in the byte DI_ITEM (1..20 the toolbox's, 0x80 the
    # ground's, 0x81 the leader's own, 0x90 + k the member k's); an action named "X" is the item's own verb:
    # ITEM_DATA +0x1E indexes DM_VERBS (per language, 8 bytes each, the verb's pointer at +4: Use, Throw, Equip, Eat,
    # Ingest, Peel). The function's frame: its return addresses DI_AT (the list waits, the item's menu waits, "to
    # whom" is open) lie at sp - 4, its flags at sp + 0xD0..0xDC (0 / 1; +0xD8: "Which?", the caller only wants an
    # item), the leader's data at sp + 0xE0. "To whom" (Give; its return address DI_WHO_AT at its own sp - 4, the
    # Items' one 0xA0 above): window 0 at x 14 y 2 w 14, the team index of each row (s32) at sp + 8, a byte per row
    # at sp + 0x18 (0: cannot be chosen). Info (DI_INFO_AT on the stack; window 0 at x 2 y 2 w 26 h 12): the item of
    # the leader's action (its data +0x48, a byte as DI_ITEM), its text from the per-language tables at ITEM_DESCS
    # ("#n" a new line; a Used TM's "$i0" is the TM it was, its quantity + 0x7D). With the "Which?" flag (Switch on
    # the ground's item: which of the toolbox's to swap it with) the list is at x 10 and window 1 says DI_WHICH. The
    # money (item POKE) keeps in its quantity byte an index into POKE_AMOUNTS (u32 each: 4, 6, 10, 14, 22, 26...).
    DI_PAGES, DI_PAGE_N, DI_ITEM, D_TOOLBOX = 0x020312D0, 0x020312E0, 0x020312C0, 0x65B
    DI_TITLES, DI_WHICH = (0x081CD13C, 0x081CD150, 0x081CD164, 0x081CD178), 0x081CD18C
    DI_WHOM, DI_NONE = 0x081CD1A0, 0x081C9B40
    DI_AT, DI_WHO_AT, DI_INFO_AT = (0x08063817, 0x08063A8B, 0x08063B81), 0x0806636B, 0x0806458D
    DM_VERBS, ITEM_NAMES, ITEM_DESCS, POKE, POKE_AMOUNTS = 0x081C9B7C, 0x0203E478, 0x0203E48C, 0x69, 0x08272458

    def bag(self):
        """SkyReader.bag without the picture code before a TM's or an orb's name; [] in a dungeon without the toolbox
        (D_TOOLBOX: the game's Items list does not show it)."""
        d = self.dungeon()
        return [] if d and not self.u(d + self.D_TOOLBOX, 1) else [(re.sub("^‡.", "", n), q) for n, q in super().bag()]

    def objects(self, d):
        """SkyReader.objects with Red's wording of an item (item_text: the money's amount, a number for thrown items)."""
        items, traps = [], []
        for k in range(64):
            e = self.u(d + self.D_ITEMS + 4 * k)
            it = self.u(e + self.E_DATA) if self.ok(e) and self.u(e) == 3 else 0
            if self.ok(it):
                items.append((self.item_text(self.u(it + 2, 1), self.u(it + 1, 1)), self.s16(e + 4), self.s16(e + 6)))
            e = self.u(d + self.D_TRAPS + 4 * k)
            if self.ok(e) and self.u(e) == 2 and self.u(e + 0x20, 1):
                traps.append((self.s16(e + 4), self.s16(e + 6)))
        return items, traps

    def item_byte(self, n, at):
        """A byte of the item n's data (ITEM_DATA: +0xC its category, +0x1E its verb)."""
        if self.items_data is None:
            self.items_data = self.rom_read(self.ITEM_DATA, 0x20 * 256)
        return self.items_data[0x20 * n + at] if 0 <= n < 256 else 0

    # The dungeon's message log (2026-11-19, European ROM; disassembled: 0x080563A4 adds a line, 0x08056448 is Others'
    # "Message log" screen, 0x08056538 draws it): 20 lines of 0x40 bytes in the dungeon from D_LOG, a ring whose next
    # line to write is the s16 D_LOG_NEXT of the dungeon; a line: byte 0 used, byte 1 the first line of a message
    # (the screen draws a rule above it), the text from +3. The screen (window 0 at x 2 y 3 w 26 h 14; its return
    # addresses LOG_AT on the stack) shows the 8 lines that end LOG_SCROLL (s32, 0 down to -12; up / down) lines before
    # the newest. In play the last messages show in the game's window 0 at x 2 y 15 w 26 h 5 (the dialogue box's
    # place: a dialogue is `message`, the box's own text).
    D_LOG, D_LOG_NEXT, LOG_SCROLL, LOG_AT = 0x1C070, 0x16, 0x02031280, (0x080564B9, 0x0805645F)

    def dungeon_log(self, d):
        """The dungeon's message log, oldest first: 20 places, None for an unused one, else (starts a message, text)."""
        nxt = self.s16(d + self.D_LOG_NEXT)
        out = []
        for k in range(20):
            a = d + self.D_LOG + 0x40 * ((nxt + k) % 20)
            out.append((bool(self.u(a + 1, 1)), " ".join(self.clean(self.c_string(a + 3)[:0x3C]).split()))
                       if 0 <= nxt < 20 and self.u(a, 1) else None)
        return out

    @staticmethod
    def log_text(lines):
        """The log's lines as messages: a message's lines joined, " / " between two messages."""
        out = []
        for e in lines:
            if e and e[1]:
                if e[0] or not out:
                    out.append(e[1])
                else:
                    out[-1] += " " + e[1]
        return " / ".join(out)

    def dungeon_log_info(self, d):
        """In a dungeon, Others' "Message log" screen when open, else the last messages while the log's window shows:
        a line; "" otherwise."""
        win = tuple(self.u(self.WINDOWS + k, 2) for k in (8, 0xA, 0xC, 0xE))
        if win == (2, 3, 26, 14):
            try:
                stack = np.frombuffer(self.emu.read(0x03007A00, 0x200), "<u4")
            except ValueError:
                return ""
            scroll = self.u(self.LOG_SCROLL)
            scroll -= (scroll >> 31) << 32
            if np.isin(stack, self.LOG_AT).any() and -12 <= scroll <= 0:
                log = self.dungeon_log(d)
                older = sum(1 for e in log[:12 + scroll] if e)
                return (f"journal des messages à l'écran ({self.dungeon_text(self.DM_OTHERS[2]) or 'Message log'} ; du plus ancien "
                        "au plus récent) : " + (self.log_text(log[12 + scroll:20 + scroll]) or "(vide)")
                        + (f" (\"up\" : {older} ligne(s) plus anciennes" if older else " (pas de ligne plus ancienne")
                        + (f", \"down\" : {-scroll} plus récentes" if scroll else "") + " ; \"b\" pour revenir)")
        if win == (2, 15, 26, 5) and not self.u(self.msg_on):
            last = [e for e in self.dungeon_log(d) if e][-4:]
            while len(last) > 1 and not last[0][0]:   # (from a message's first line)
                last = last[1:]
            if last:
                return "journal du donjon à l'écran (les derniers messages, rien à valider) : " + self.log_text(last)
        return ""

    def item_text(self, n, qty):
        """An item's name with what its quantity byte says: a thrown item's number ("Gravelerock x4"), the money's
        amount ("26 Poké": the byte indexes POKE_AMOUNTS)."""
        if n == self.POKE:
            return f"{struct.unpack('<I', self.rom_read(self.POKE_AMOUNTS + 4 * qty, 4))[0]} {self.game_item(n)}"
        return self.game_item(n) + (f" x{qty}" if self.item_byte(n, 0xC) < 2 and qty else "")

    def game_item(self, n):
        """The item n's name in the language the game is played in, from the game's own table (ITEM_NAMES: a word per
        language to a pointer per item; a TM's or an orb's picture code dropped), as the dungeon's lists write it."""
        p = self.u(self.ITEM_NAMES + 4 * min(self.u(self.Q_LANG), 4))
        p = struct.unpack("<I", self.rom_read(p + 4 * n, 4))[0] if 0x08000000 <= p < 0x0A000000 and 0 <= n < 240 else 0
        raw = re.sub(rb"^\x87.", b"", self.c_string(p)) if 0x08000000 <= p < 0x0A000000 else b""
        return " ".join(self.clean(raw).split()) or self.item_name(n)

    def team_entities(self, d):
        """The team's entities in the dungeon, in the game's order (D_TEAM): 4 addresses, 0 for an empty place."""
        out = []
        for k in range(4):
            e = self.u(d + self.D_TEAM + 4 * k)
            out.append(e if self.ok(e) and self.u(e) == 1 and self.ok(self.u(e + self.E_DATA)) else 0)
        return out

    def dungeon_item_at(self, d, b, team, lead):
        """The address of the item a dungeon action names with the byte b (1..20 the toolbox's, 0x80 the one under the
        leader, 0x81 the leader's own, 0x90 + k the team member k's); 0 when there is none."""
        a = 0
        if 1 <= b <= self.BAG_SLOTS:
            a = self.BAG + self.BAG_ITEM * (b - 1) if self.u(d + self.D_TOOLBOX, 1) else 0
        elif b == 0x80:
            x, y = self.s16(lead + 4), self.s16(lead + 6)
            t = self.u(d + self.D_TILES + 4 * (y * W + x)) if 0 <= x < W and 0 <= y < H else 0
            obj = self.u(t + 0x14) if self.ok(t) else 0
            a = self.u(obj + self.E_DATA) if self.ok(obj) and self.u(obj) == 3 else 0
        elif b == 0x81 or 0x90 <= b < 0x94:
            e = lead if b == 0x81 else team[b - 0x90]
            a = self.u(e + self.E_DATA) + self.M_HELD if e else 0
        return a if self.ok(a) and self.u(a, 1) & 1 else 0

    def item_label(self, a):
        """The item at `a` (4 bytes) as the dungeon's lists show it: its name, its quantity (thrown items), its marks."""
        flags, qty, n = (self.u(a + k, 1) for k in range(3))
        s = self.item_text(n, qty)
        marks = ((["collant, inutilisable tant qu'il l'est"] if flags & 8 else [])
                 + ([f"marqué « {self.action_name(60)} », L puis R le lance"] if flags & 0x10 else [])
                 + ([f"article d'un magasin pas encore payé, {self.item_price(n, qty if self.item_byte(n, 0xC) < 2 else 1)} Poké"]
                    if flags & 2 else []))
        return s + (" (" + " ; ".join(marks) + ")" if marks else "")

    def sub_actions(self):
        """The rows of the dungeon's small menu (DM_SUB): [name], " (grisé)" after one that cannot be chosen."""
        out = []
        k = self.u(self.DM_SUB_N)
        for i in range(k if 0 < k <= 10 else 0):
            act, item, on = (self.u(self.DM_SUB + 4 * i + o, size) for o, size in ((0, 2), (2, 1), (3, 1)))
            s = self.action_name(act)
            if s == "X":   # (the item's own verb)
                t = struct.unpack("<I", self.rom_read(self.DM_VERBS + 4 * min(self.u(self.Q_LANG), 4), 4))[0]
                p = struct.unpack("<I", self.rom_read(t + 8 * self.item_byte(item, 0x1E) + 4, 4))[0] if 0x08000000 <= t < 0x0A000000 else 0
                s = " ".join(self.clean(self.c_string(p)).split()) if 0x08000000 <= p < 0x0A000000 else "?"
            out.append((s or "?") + ("" if on else " (grisé, indisponible)"))
        return out

    def dungeon_items_info(self):
        """In a dungeon, the Items list, an item's menu, its "to whom" list or its Info page when open: a line; ""."""
        d = self.dungeon()
        if not d:
            return ""
        lo = 0x03007800
        try:
            raw = self.emu.read(lo, 0x500)
        except ValueError:
            return ""
        words = np.frombuffer(raw, "<u4")
        team = self.team_entities(d)
        lead = next((e for e in team if e and self.u(self.u(e + self.E_DATA) + 7, 1)), 0)
        if not lead:
            return ""
        data = self.u(lead + self.E_DATA)
        names = [(self.dungeon_mon_name(e) or self.species(self.u(self.u(e + self.E_DATA) + 2, 2))) if e else "?" for e in team]
        wins = [tuple(self.u(self.WINDOWS + 0x18 * n + k, 2) for k in (8, 0xA, 0xC, 0xE)) for n in range(4)]
        row, n, page, pages = (self.u(self.DM_MENU + o, 2) for o in (0x18, 0x1A, 0x1E, 0x20))
        keys = "press \"down\" / \"up\" pour le déplacer, \"a\" pour valider, \"b\" pour revenir"

        def menu(head, labels, cur, tail=keys):
            return (head + " : " + " / ".join(f"{k + 1}) {s}" for k, s in enumerate(labels))
                    + f" (le curseur est sur {cur + 1}) {labels[cur].split(' : ')[0]} : {tail})")

        def title(kind):
            t = self.dungeon_text(self.DI_TITLES[min(max(kind, 0), 3)]) or "?"
            return t.replace("$m0", names[kind - 4] if 4 <= kind < 8 else names[team.index(lead)])

        def items(kind):
            got = []
            for b in (range(10 * kind + 1, 10 * kind + 11) if kind in (0, 1) else [0x80] if kind == 2 else [0x8C + kind]):
                a = self.dungeon_item_at(d, b, team, lead)
                if not a:
                    break
                got.append(a)
            return got

        if wins[0] == (2, 2, 26, 12) and (words == self.DI_INFO_AT).any():
            a = self.dungeon_item_at(d, self.u(data + 0x48, 1), team, lead)
            if a:
                qty, k = self.u(a + 1, 1), self.u(a + 2, 1)
                p = self.u(self.ITEM_DESCS + 4 * min(self.u(self.Q_LANG), 4))
                p = struct.unpack("<I", self.rom_read(p + 4 * k, 4))[0] if 0x08000000 <= p < 0x0A000000 else 0
                text = self.c_string(p).replace(b"#n", b" ").replace(b"\n", b" ") if 0x08000000 <= p < 0x0A000000 else b""
                text = " ".join(self.clean(text).split()).replace("$i0", self.game_item(qty + 0x7D) if k == 0x7C else "")
                mid = self.item_byte(k, 0x18) | self.item_byte(k, 0x19) << 8
                if self.item_byte(k, 0xC) == 5 and 0 < mid < 413:   # (a TM: its move's type and PP under the text)
                    self.move_range(1)
                    e = (self.moves_data[0] if self.moves_data else b"")[0x24 * mid:0x24 * mid + 0x24]
                    if len(e) == 0x24:
                        text += f" ; type : {' '.join(self.clean(self.string_id(self.MI_TYPE + e[6])).split())} ; PP {e[0xC]}"
                return (f"page Infos de l'objet « {self.game_item(k)} » : " + (text or "(son texte : lis l'image)")
                        + " (\"b\" pour revenir)")
        for i in np.flatnonzero(np.isin(words, self.DI_AT)).tolist():
            o = 4 * i + 4   # (the Items function's sp, from lo)
            if o + 0xE4 > len(raw):
                continue
            flags = struct.unpack_from("<4I", raw, o + 0xD0)
            if max(flags) > 1 or struct.unpack_from("<I", raw, o + 0xE0)[0] != data:
                continue
            mode = self.DI_AT.index(int(words[i]))
            if mode == 0:   # the list
                if not (wins[0][0] == (10 if flags[2] else 2) and wins[0][1:3] == (2, 18) and wins[0][3] in (4, 16)
                        and 0 < pages <= 8 and page < pages and pages == self.u(self.DI_PAGE_N)):
                    continue
                kind = self.s16(self.DI_PAGES + 2 * page)
                got = items(kind)
                if not got or n != len(got) or row >= n:
                    continue
                tail = (keys.replace("pour valider", "choisit cet objet") if flags[2] else
                        keys.replace("pour valider", "ouvre le menu de l'objet (s'en servir, le donner, le poser, le lancer, Info...)")
                        + " ; \"start\" : sa page Infos" + (", \"select\" trie la boîte" if kind < 2 else ""))
                return menu(f"liste des objets à l'écran ({title(kind)})"
                            + (f", « {self.dungeon_text(self.DI_WHICH) or 'Which?'} »" if flags[2] else "")
                            + (f", page {page + 1}/{pages} (\"left\" / \"right\" : page)" if pages > 1 else ""),
                            [self.item_label(a) for a in got], row, tail)
            b = self.u(self.DI_ITEM, 1)
            a = self.dungeon_item_at(d, b, team, lead)
            if not a:
                continue
            kind = (b - 1) // 10 if b <= 20 else 2 if b == 0x80 else b - 0x8C
            if mode == 1:   # the item's menu
                acts = self.sub_actions()
                if wins[1][:3] == (22, 4, 6) and acts and n == len(acts) and row < n:
                    return menu(f"menu de l'objet {self.item_label(a)} à l'écran ({title(kind)})", acts, row)
                continue
            for j in np.flatnonzero(words == self.DI_WHO_AT).tolist():   # "to whom"
                if j + 0x28 != i or wins[0][:3] != (14, 2, 14) or not 0 < n <= 4 or row >= n:
                    continue
                rows = []
                for k in range(n):
                    idx = struct.unpack_from("<i", raw, 4 * j + 4 + 8 + 4 * k)[0]
                    if not (0 <= idx < 4 and team[idx]):
                        break
                    held = self.dungeon_item_at(d, 0x90 + idx, team, lead)
                    m = self.u(team[idx] + self.E_DATA)
                    species = self.species(self.u(m + 2, 2))
                    rows.append(names[idx] + (f" ({species})" if species != names[idx] else "") + " (chef)" * bool(self.u(m + 7, 1))
                                + (" : tient " + self.item_label(held) if held else f" : ne tient rien ({self.dungeon_text(self.DI_NONE) or 'None'})")
                                + ("" if raw[4 * j + 4 + 0x18 + k] else " (grisé, indisponible)"))
                if len(rows) == n:
                    return menu(f"liste « {self.dungeon_text(self.DI_WHOM) or 'Which?'} » à l'écran (à qui donner "
                                f"{self.item_label(a)})", rows, row, keys.replace("pour valider", "le lui donne"))
        return ""

    # The dungeon's Moves list (menu, Moves; a team member's menu, Moves; 2026-11-20, European ROM; disassembled:
    # 0x080668A4(entity, r1, r2, page, pages) runs it, 0x08066CF8 / 0x08066E94 draw it, 0x08098940 writes a row,
    # 0x0805A710 tells a usable move, 0x0806715C shows a move's Info). Its frame on the IWRAM stack: the return address
    # DMV_AT[0] at sp - 4 while the list waits, DMV_AT[1] while a move's menu waits; the page (the member: the page-th
    # entity of D_TEAM) u32 at sp + 0xDC, the pages at sp + 0x108, the flag r1 at sp + 0xD4 (set: the moves of
    # DMV_GREY are greyed too), the leader's data at sp + 0xE4. Window 0 at x 2 y 2 w 18; the game's hint (window 2,
    # x 2 y 14 w 26) DMV_HELP. A member's moves: 4 of 8 bytes at its data + M_MOVES (flags: 1 there, 2 linked to the one
    # before, 4 the partner uses it (★ on a member's page), 8 set (the leader's mark), 0x10 the last used, 0x20 sealed;
    # +1 bit 0 sealed too, bit 1 the cursor's memory; the id u16 +2, PP +4, Ginseng +5 ("%+d" after the name)); the
    # most PP the move data's +0xC. A move cannot be used (greyed): no PP, sealed, Taunt (data +0xBC = 5) and a move
    # whose data byte +0x18 is 0, Encore (6) and not the last used one; Struggle (0x163) always can. The rows' names come
    # from the game's table in the language played (MOVE_NAMES: a word per language to a pointer per move). The
    # move's menu: window 1 at x 22 y 4 w 6, the actions at DM_SUB (Use / Set / Info; a member's Switch / Info), the
    # move's row at DMV_ROW. Left / right: another member's page (the function returns and is called again); R +
    # up / down shifts the move (its links with it), SELECT sets it (a member: ★ on / off). A move's Info
    # (0x0806715C(moves, first, 4); DMV_INFO_AT at its sp - 4; window 0 at x 2 y 2 w 26 h 12): the moves at sp + 0x74,
    # the first one at sp + 0x78, pages (a linked chain: one per move) byte sp + 0x70, the page sp + 0x71.
    DMV_AT, DMV_INFO_AT, DMV_ROW, DMV_TITLE, DMV_HELP = (0x0806697F, 0x08066C19), 0x08067241, 0x02031360, 0x081CD204, 0x081CCC8C
    DMV_GREY, MOVE_NAMES = (0x97, 0x64, 0x3C, 0x4B, 0x15C, 0x99, 0xCD, 0x9C, 8), 0x0203E4C0
    # A move learned in a dungeon with 4 moves already (the level-up's 0x08076940 calls 0x080677C8(entity, its moves:
    # its own frame + 0x20, 8 of 8 bytes, the new one with bit 2 of byte +1)): DMV_FORGET[0] the return address at the
    # caller's sp - 4, the forget list's sp 0xEC below it (the entity at sp + 0xC4); at its sp - 4 DMV_FORGET[1] while
    # the list waits, DMV_FORGET[2] while a move's menu (Forget / Delink / Info) waits; B does nothing there.
    DMV_FORGET = (0x08076AE9, 0x08067851, 0x08067981)

    def game_move(self, n):
        """The move n's name in the language the game is played in (the game's own table, MOVE_NAMES)."""
        p = self.u(self.MOVE_NAMES + 4 * min(self.u(self.Q_LANG), 4))
        p = struct.unpack("<I", self.rom_read(p + 4 * n, 4))[0] if 0x08000000 <= p < 0x0A000000 and 0 < n < 413 else 0
        raw = self.c_string(p) if 0x08000000 <= p < 0x0A000000 else b""
        return " ".join(self.clean(raw).split()) or self.move(n)

    def move_usable(self, m, mv):
        """The game's test (0x0805A710) of a move (its 8 bytes mv) of the Pokémon whose data is at m: (usable, why not)."""
        flags, flags2, mid, pp = mv[0], mv[1], mv[2] | mv[3] << 8, mv[4]
        if mid == 0x163:
            return True, ""
        if flags & 0x20 or flags2 & 1:
            return False, "scellée"
        if not pp:
            return False, "plus de PP"
        st = self.u(m + 0xBC, 1)
        self.move_range(1)
        data = self.moves_data[0] if self.moves_data else b""
        if st == 5 and 0x24 * mid + 0x18 < len(data) and not data[0x24 * mid + 0x18]:
            return False, "Provoc : seules les attaques qui blessent"
        if st == 6 and not (self.u(m + 0x138, 1) if mid == 0x160 else flags) & 0x10:
            return False, "Encore : seule la dernière attaque utilisée"
        return True, ""

    def dungeon_moves_info(self, d):
        """In a dungeon, the Moves list of a team member, a move's menu or a move's Info page when open: a line; ""."""
        try:
            raw = self.emu.read(0x03007600, 0x700)
        except ValueError:
            return ""
        words = np.frombuffer(raw, "<u4")
        team = [e for e in self.team_entities(d) if e]
        lead = next((e for e in team if self.u(self.u(e + self.E_DATA) + 7, 1)), 0)
        if not lead:
            return ""
        data = self.u(lead + self.E_DATA)
        wins = [tuple(self.u(self.WINDOWS + 0x18 * n + k, 2) for k in (8, 0xA, 0xC, 0xE)) for n in range(4)]
        row, n = self.u(self.DM_MENU + 0x18, 2), self.u(self.DM_MENU + 0x1A, 2)
        keys = "press \"down\" / \"up\" pour le déplacer, \"a\" pour valider, \"b\" pour revenir"
        for i in np.flatnonzero(words == self.DMV_INFO_AT).tolist():
            o = 4 * i + 4
            if o + 0x7C > len(raw) or wins[0][:3] != (2, 2, 26):
                continue
            moves, first = struct.unpack_from("<II", raw, o + 0x74)
            pages, page = raw[o + 0x70], raw[o + 0x71]
            if not ((self.ok(moves) or 0x03000000 <= moves < 0x03007F00) and first < 8 and 0 < pages <= 8
                    and page < pages and first + page < 8):
                continue
            mv = self.emu.read(moves + 8 * (first + page), 8)
            mid = mv[2] | mv[3] << 8
            if 0 < mid < 413 and mv[0] & 1:
                return self.move_page(mid, self.game_move(mid) + ("%+d" % mv[5] if mv[5] else ""),
                                      (f"page {page + 1}/{pages} : les attaques liées, \"left\" / \"right\" : page ; "
                                       if pages > 1 else "") + "\"b\" pour revenir")
        for i in np.flatnonzero(words == self.DMV_FORGET[0]).tolist():   # a new move: which one to forget
            o = 4 * i - 0xEC   # (the forget list's sp)
            if o < 4 or wins[0][:3] != (2, 2, 18):
                continue
            at = struct.unpack_from("<I", raw, o - 4)[0]
            e = struct.unpack_from("<I", raw, o + 0xC4)[0]
            m = self.u(e + self.E_DATA) if self.ok(e) else 0
            if at not in self.DMV_FORGET[1:] or not self.ok(m):
                continue
            rows = []
            for k in range(8):
                mv = raw[4 * i + 4 + 0x20 + 8 * k:4 * i + 4 + 0x28 + 8 * k]
                if len(mv) == 8 and mv[0] & 1:
                    mid = mv[2] | mv[3] << 8
                    rows.append(f"{self.game_move(mid)}{'%+d' % mv[5] if mv[5] else ''} PP {mv[4]}/{self.move_pp(mid)}"
                                + (" (liée à la précédente)" if rows and mv[0] & 2 else "")
                                + (" (la nouvelle attaque)" if mv[1] & 4 else ""))
            name = self.dungeon_mon_name(e) or self.species(self.u(m + 2, 2))
            title = (self.dungeon_text(self.DMV_TITLE) or "$m0's moves").replace("$m0", name)
            if at == self.DMV_FORGET[1] and rows and n == len(rows) and row < n:
                return (f"liste des attaques à l'écran ({title} : une attaque de trop, choisis celle à oublier ; la nouvelle "
                        "peut être celle-là) : " + " / ".join(f"{k + 1}) {s}" for k, s in enumerate(rows))
                        + f" (le curseur est sur {row + 1}) {rows[row].split(' (')[0]} : press \"down\" / \"up\" pour le "
                        "déplacer, \"a\" ouvre son menu (Forget / Info) ; \"b\" ne fait rien ici)")
            acts = self.sub_actions()
            k = self.u(self.DMV_ROW)
            if at == self.DMV_FORGET[2] and wins[1][:3] == (22, 4, 6) and acts and n == len(acts) and row < n and k < len(rows):
                return (f"menu de l'attaque {rows[k]} à l'écran ({title}, l'attaque à oublier) : "
                        + " / ".join(f"{j + 1}) {s}" for j, s in enumerate(acts))
                        + f" (le curseur est sur {row + 1}) {acts[row]} : {keys})")
        for i in np.flatnonzero(np.isin(words, self.DMV_AT)).tolist():
            o = 4 * i + 4
            if o + 0x10C > len(raw) or struct.unpack_from("<I", raw, o + 0xE4)[0] != data or wins[0][:3] != (2, 2, 18):
                continue
            page, pages = struct.unpack_from("<I", raw, o + 0xDC)[0], struct.unpack_from("<I", raw, o + 0x108)[0]
            grey = struct.unpack_from("<I", raw, o + 0xD4)[0]
            if not (0 < pages <= 4 and page < min(pages, len(team))):
                continue
            e = team[page]
            m = self.u(e + self.E_DATA)
            own = self.u(m + 7, 1)
            name = self.dungeon_mon_name(e) or self.species(self.u(m + 2, 2))
            title = (self.dungeon_text(self.DMV_TITLE) or "$m0's moves").replace("$m0", name)
            rows, ids = [], []
            for k in range(4):
                mv = self.emu.read(m + self.M_MOVES + 8 * k, 8)
                if not mv[0] & 1:
                    continue
                mid = mv[2] | mv[3] << 8
                ok, why = self.move_usable(m, mv)
                if ok and grey and mid in self.DMV_GREY:
                    ok, why = False, "pas ici"
                marks = ([f"marquée « {self.action_name(30)} » : L+A la lance"] if own and mv[0] & 8 else []) + \
                        (["★ : le coéquipier s'en sert"] if not own and mv[0] & 4 else []) + \
                        (["liée à la précédente : elles partent ensemble"] if k and mv[0] & 2 else []) + \
                        ([f"grisée, inutilisable : {why}"] if not ok else [])
                rows.append(f"{self.game_move(mid)}{'%+d' % mv[5] if mv[5] else ''} PP {mv[4]}/{self.move_pp(mid)}"
                            + (" (" + " ; ".join(marks) + ")" if marks else ""))
                ids.append(mid)
            if not rows:
                continue
            if words[i] == self.DMV_AT[0]:
                if n != len(rows) or row >= n:
                    continue
                help_ = " / ".join(s.strip() for s in self.clean(self.dungeon_raw(self.DMV_HELP)).split("\n") if s.strip())
                tail = (keys.replace("pour valider", "ouvre le menu de l'attaque ("
                                     + (" / ".join(self.action_name(a) for a in (20, 30, 29)) if own else
                                        f"{self.action_name(31)} : le coéquipier s'en sert ou non / {self.action_name(29)}") + ")")
                        + (" ; \"left\" / \"right\" : la page d'un autre membre de l'équipe" if pages > 1 else "")
                        + " ; \"r+down\" / \"r+up\" déplace l'attaque (ses liens avec elle), \"select\" : "
                        + ("la marque « Set » (L+A lance l'attaque marquée)" if own else "★ : le coéquipier s'en sert ou non")
                        + (f" ; aide du jeu : {help_}" if help_ else ""))
                return (f"liste des attaques à l'écran ({title}"
                        + (f", page {page + 1}/{pages}" if pages > 1 else "") + ")"
                        + " : " + " / ".join(f"{k + 1}) {s}" for k, s in enumerate(rows))
                        + f" (le curseur est sur {row + 1}) {rows[row].split(' (')[0]} : {tail})")
            acts = self.sub_actions()
            at = self.u(self.DMV_ROW)
            if wins[1][:3] == (22, 4, 6) and acts and n == len(acts) and row < n and at < len(rows):
                return ("menu de l'attaque " + rows[at] + f" à l'écran ({title}) : "
                        + " / ".join(f"{k + 1}) {s}" for k, s in enumerate(acts))
                        + f" (le curseur est sur {row + 1}) {acts[row]} : {keys})")
        return ""

    def summary_page(self, S, page, pages, kind, name, sub=False):
        """A Summary page's line from the game's data S (bytes; the ground's and the dungeon's are alike)."""
        U = (lambda o, n=4: int.from_bytes(S[o:o + n], "little"))
        I16 = (lambda o: struct.unpack_from("<h", S, o)[0])
        say = (lambda sid: " ".join(self.clean(self.string_id(sid)).split()))
        stars = (lambda sid: ("★" * self.string_id(sid).count(b"\x87B")
                              + " ".join(self.clean(self.string_id(sid).replace(b"\x87B", b"")).split())) or "0")
        sp = I16(0)
        species = self.species(sp)
        who = species if not name else name if name in ("?", species) else f"{name} ({species})"
        data = self.u(self.SPECIES_DATA)
        spec = self.rom_read(data + 0x48 * sp, 0x48) if 0x08000000 <= data < 0x0A000000 and 0 < sp < 500 else bytes(0x48)
        head = (f"résumé de {who}, page {page + 1}/{pages} « {say(self.SUM_TITLES[kind]) if kind in self.SUM_TITLES else '?'} »"
                + (" (\"left\" / \"right\" : page ; \"b\" pour revenir) : " if pages > 1 else " (\"b\" pour revenir) : "))
        if kind == 2:
            level, exp = U(0x30), U(0x34)
            nxt = ""
            if level > 99:
                nxt = " (niveau le plus haut)"
            elif self.s16(self.EXP_SPECIES) == sp:
                nxt = f" (encore {self.u(self.EXP_TABLE + 12 * level) - exp} pour le niveau suivant)"
            stat = (lambda k, b: str(S[0x38 + k] + S[b]) + (f" (dont +{S[b]} par l'objet)" if S[b] else ""))
            item = self.item_name(S[0x26]) if S[0x24] & 1 else say(self.SUM_NONE)
            iq = I16(0x42)
            out = (f"niveau {level} ; points d'expérience {exp}{nxt} ; PV {U(0x28)}/{U(0x2C)} ; "
                   f"Attack / Defense {stat(0, 0x3D)} / {stat(2, 0x3F)} ; Sp. Atk. / Sp. Def. {stat(1, 0x3E)} / {stat(3, 0x40)} ; "
                   f"objet tenu : {item} ; IQ {stars(self.rom_u16(self.SUM_IQ, max(0, min(99, iq // 10))))} ({iq})")
            if not S[0x3C]:
                out += f" ; Tactics : {say(self.rom_u16(self.SUM_TACTIC, S[0x58]))}"
            return head + out
        if kind == 3:
            types = [say(self.rom_u16(self.SUM_TYPE, S[0x1A + i])) for i in range(2) if S[0x1A + i] or not i]
            abil = [say(self.rom_u16(self.SUM_ABILITY, S[0x1C + i])) for i in range(2) if S[0x1C + i] or not i]
            return head + f"type : {' / '.join(types)} ; capacité(s) spéciale(s) : " + " / ".join(abil)
        if kind == 5:
            area = spec[0x16]
            lang = self.u(self.Q_LANG)
            cat = struct.unpack("<I", self.rom_read(self.SUM_CATEGORY + 0x44C * lang + 4 * (self.rom_u16(self.SUM_CAT_INDEX, sp) - 1), 4))[0]
            cat = " ".join(self.clean(self.c_string(cat)).split()) if 0x08000000 <= cat < 0x0A000000 and lang < 5 else ""
            kind_line = re.sub(r"\$m0", cat, say(504)) if cat else ""
            return head + (f"espèce : {species} ; Friend Area : {self.clean(self.string_id(self.FRIEND_AREA_NAME + area)).strip()} ; "
                           f"a rejoint l'équipe à : {say(self.rom_u16(self.SUM_PLACE, 2 * S[0x20]))}"
                           + (f" ; {kind_line}" if kind_line else "") + f" ; taille : {stars(self.rom_u16(self.SUM_SIZE, spec[9]))}")
        if kind == 1:
            first = I16(0x5A) - 1
            rows = [say(self.rom_u16(self.SUM_STATUS, S[0x5C + k])) for k in range(first, first + 10) if 0 <= k < 12 and S[0x5C + k]]
            if not rows:
                return head + say(509)
            row = self.u(self.SUM_IQ_ROW, 2)
            return (head + "statut(s) : " + " / ".join(f"{n + 1}) {r}" for n, r in enumerate(rows))
                    + (" ; petit menu ouvert sur un statut (lequel : lis l'image) : Info (\"a\" pour valider, \"b\" pour revenir)"
                       if sub else f" (le curseur est sur {row + 1}) {rows[row]} : \"a\" : Info)" if row < len(rows) else ""))
        if kind == 4:
            iq, first, on = I16(0x42), I16(0x44) - 1, U(0x54, 3)
            least = struct.unpack("<24i", self.rom_read(self.SUM_IQ_MIN, 96))
            skills = [k for k in range(1, 24) if least[k] <= iq]
            shown = [skills[k] for k in range(first, first + 10) if 0 <= k < len(skills)]
            if not shown:
                return head + say(510)
            rows = [" ".join(self.clean(self.string_id(self.IQ_NAME + k)).split()) + " ★" * bool(on >> k & 1) for k in shown]
            row = self.u(self.SUM_IQ_ROW, 2)
            if sub:   # (its small menu: the cursor's row is then the menu's)
                return (head + "compétences IQ (★ = active) : " + " / ".join(f"{n + 1}) {r}" for n, r in enumerate(rows))
                        + " ; petit menu ouvert sur une compétence (laquelle : lis l'image) : 1) Switch (l'active ou la "
                        "désactive) / 2) Info" + f" (le curseur est sur {row + 1})" * (row < 2)
                        + " : press \"down\" / \"up\" pour le déplacer, \"a\" pour valider, \"b\" pour revenir")
            return (head + "compétences IQ (★ = active) : " + " / ".join(f"{n + 1}) {r}" for n, r in enumerate(rows))
                    + (f" (le curseur est sur {row + 1}) {rows[row]} : press \"down\" / \"up\" pour le déplacer, \"a\" : "
                       "Switch (l'active ou la désactive) / Info)" if row < len(rows) else ""))
        return head + "(à lire sur l'image)"

    def window_is(self, win, template):
        """The game's window `win` has the x, y, width of the template (u16 each) at `template`."""
        return all(self.u(self.WINDOWS + 0x18 * win + 8 + 2 * i, 2) == self.u(template + 2 * i, 2) for i in range(3))
    # Felicity Bank: its work BANK (0 away from it), its state +4 (8 "Deposit?", 11 "Withdraw?": a number to choose),
    # the number at +0x84 (s32: the value, its most, its least) and the digit the cursor is on (0 = the units) in the
    # byte +0xA8 (up / down change it; left goes to the next digit up, from the highest back to the units)
    BANK, BANK_NUMBER, BANK_DIGIT = 0x0203D2E0, 0x84, 0xA8
    DIGITS = ("unités", "dizaines", "centaines", "milliers", "dizaines de milliers", "centaines de milliers", "millions")

    def recruit(self, k):
        """(name, species) of the recruited Pokémon k."""
        p = self.u(self.RECRUITS)
        if not self.ok(p) or not 0 <= k < 420:
            return "?", "?"
        a = p + 0x58 * k
        name = self.clean(self.ram()[a + 0x4C - self.BASE:a + 0x56 - self.BASE].tobytes().split(b"\0")[0]).strip()
        return name, self.species(self.s16(a + 8))

    def bank_number(self):
        """The bank's number to choose, a line; "" when none is asked."""
        b = self.u(self.BANK)
        if not self.ok(b) or self.u(b + 4) not in (8, 11):
            return ""
        v, most, least = (struct.unpack("<i", self.ram()[b + o - self.BASE:b + o + 4 - self.BASE].tobytes())[0]
                          for o in (self.BANK_NUMBER, self.BANK_NUMBER + 4, self.BANK_NUMBER + 8))
        digit = self.u(b + self.BANK_DIGIT, 1)
        if not (0 <= least <= v <= most <= 9999999 and digit < len(self.DIGITS)):
            return ""
        return (f"nombre à choisir (Felicity Bank, {'à déposer' if self.u(b + 4) == 8 else 'à retirer'}) : {v} (de {least} à {most} ; "
                f"le curseur est sur le chiffre des {self.DIGITS[digit]} ; press \"up\" / \"down\" change ce chiffre, \"left\" / "
                "\"right\" passe à un autre chiffre, \"a\" pour valider, \"b\" pour annuler)")
    # the Kecleons' work (0 away from them); their goods (item, number: 4 bytes each); the items' data (ROM, 0x20
    # bytes each: buy price +4, sell price +8, for one of a stack); the missions (0x14 bytes: type +1, dungeon +4,
    # floor +5, client +0xC, target +0xE, item +0x10, reward type +0x11, reward item +0x12) on the Bulletin Board and
    # in the Job List (8 each; the lists hold the slots shown, a byte each, at +0); the game's strings: a dungeon's
    # name DUNGEON_NAME + dungeon, a mission's objective by its type ("%s" the target or the item)
    KECLEON, GOODS, WARES, ITEM_DATA = 0x0203D2EC, (0x0203AC50, 8), (0x0203AC70, 4), 0x085B0950
    MISSIONS, JOBS, DUNGEON_NAME = 0x0203B508, 0x0203B5A8, 720
    OBJECTIVE = {0: 2986, 1: 2987, 2: 2988, 3: 2984, 4: 2985, 6: 2989}
    items_data = None

    def menu_labels(self, items):
        """The texts of a menu's 12-byte items (as Q_ITEMS'); [] when they do not look like a menu's."""
        if not (self.ok(items) or 0x08000000 <= items < 0x0A000000):
            return []
        out = []
        for k in range(12):
            a = items + 12 * k
            text, _, sid = struct.unpack("<III", self.rom_read(a, 12) if a >= 0x08000000 else
                                         self.ram()[a - self.BASE:a - self.BASE + 12].tobytes())
            if not text:
                break
            if not (text == self.Q_BY_ID or self.ok(text) or 0x08000000 <= text < 0x0A000000):
                return []
            s = self.clean(self.string_id(sid & 0xFFFF) if text == self.Q_BY_ID else self.c_string(text))
            s = s.replace("\n", " ").strip().lstrip("*").strip()
            if not s or not s.isprintable():
                return []
            out.append(s)
        return out

    def live_menus(self):
        """[(address, labels, row)] of the choice menus waiting for a choice."""
        w = np.frombuffer(self.ram().tobytes(), "<u4")
        n = len(w) - 0x14
        out = []
        for i in np.flatnonzero((w[0x10:0x10 + n] == 0xFFFFFFFF) & (w[0x11:0x11 + n] == 0xFFFFFFFF)
                                & ((w[0x12:0x12 + n] & 0xFF) == 1)).tolist():
            a = self.BASE + 4 * i
            labels, row = self.menu_labels(int(w[i])), self.u(a + 0x28, 2)
            if labels and row < len(labels):
                out.append((a, labels, row))
        return out

    def item_name(self, n):
        return re.sub("^‡.", "", self.item(n))   # (a TM's or an orb's picture first)

    def item_descs(self):
        """Item name -> its description in the language the game is played in (the window's bag bubble): ITEM_DESCS,
        a word per language to a pointer per item, the texts in the ROM. `desc_tongue` says which language ("F",
        "E"; None for the three others). {} while the table is not there (the title screen)."""
        n = min(self.u(self.Q_LANG), 4)
        if getattr(self, "_descs_of", None) != n or not self._descs:
            out, p = {}, self.u(self.ITEM_DESCS + 4 * n)
            for k in range(1, 240) if 0x08000000 <= p < 0x0A000000 else ():
                a = struct.unpack("<I", self.rom_read(p + 4 * k, 4))[0]
                raw = self.c_string(a).replace(b"#n", b" ").replace(b"\n", b" ") if 0x08000000 <= a < 0x0A000000 else b""
                text = " ".join(self.clean(raw).replace("$i0", "").split())
                if text and self.item_name(k):
                    out.setdefault(self.item_name(k), text)
            self._descs_of, self._descs, self.desc_tongue = n, out, {0: "E", 2: "F"}.get(n)
        return self._descs

    def item_price(self, n, number, sell=False):
        if self.items_data is None:
            self.items_data = self.rom_read(self.ITEM_DATA, 0x20 * 256)
        at = 0x20 * n + (8 if sell else 4)
        one = struct.unpack_from("<I", self.items_data, at)[0] if at + 4 <= len(self.items_data) else 0
        return one * number if number > 1 else one

    def dungeon_name(self, d):
        return self.clean(self.string_id(self.DUNGEON_NAME + 2 * d)).strip() or f"donjon {d}"

    # a mission's title, rank and reward as the game makes them (2026-11-19, European ROM; disassembled: 0x0803DDDC
    # picks the kind of text, 0x0803E160 writes the title, 0x0803E7F0.. the Info page's two lines, 0x0803EE6C the
    # reward, 0x080967C0 the difficulty). v = (seed + dungeon) & 0xFF: a "Help me" mission's title is M_HELP[v % 15], a
    # "Find" one's M_FIND[v % 10] (%s the target), an escort's M_ESCORT[v & 3]; finding / delivering an item "One %s
    # wanted!" / "Deliver one %s." (M_ITEM_TITLE); the byte +2 makes special ones (1..3 Mankey's, Smeargle's,
    # Medicham's (M_SPECIAL); 5, 6 the item ones; 7 a child (M_CHILD: client and target as listed), 8 a friend
    # (M_FRIEND: the pair either way, its own title), 9 a love (M_LOVE); 4 a text kept in RAM: special4_text). The Info
    # page's lines: Help me M_HELP_INFO[v % 13] (%s the client), M_HELP_INFO2[w % 13], w = (seed + floor) & 0xFF; Find
    # M_FIND_INFO[v % 45] (%s the target), M_FIND_INFO2[w % 10]. Difficulty: the byte (ROM) at the dungeon's table
    # (pointers at M_DIFF, floors at M_FLOORS: 1 past them) + floor, 2 more for an escort, at most 15; the rank
    # RANKS[min(difficulty // 2, 6)]; money rewards (+0x11 = 0 or 1: 100, 5 or 6: 200) x (rank + 1), "+ ?" for 1, 3,
    # 6, 8; an item (+0x12) for 2, 3, 7, 8; a Friend Area (+0x13) for 9. Checked on the board's 5 missions and their
    # Info pages (titles, rank E, "100 Poké", "100 Poké + ?", the descriptions).
    M_HELP, M_FIND, M_ESCORT, M_ITEM_TITLE = (0x081B4DE8, 15), (0x081B4E3A, 10), (0x081B50CC, 4), {3: 2968, 4: 2969}
    M_SPECIAL, M_CHILD_TITLE, M_LOVE_TITLE = {1: 2972, 2: 2973, 3: 2974}, 2970, 2971
    M_CHILD, M_FRIEND, M_LOVE = (0x081B4EBC, 21, 8), (0x081B4F64, 45, 8), (0x081B46B0, 6, 4)
    M_HELP_INFO, M_HELP_INFO2, M_FIND_INFO, M_FIND_INFO2 = (0x081B4E06, 13), (0x081B4E20, 13), (0x081B4E4E, 45), (0x081B4EA8, 10)
    M_DIFF, M_FLOORS, RANKS = 0x08219D90, 0x082194B4, ("E", "D", "C", "B", "A", "S", "★")
    # the Info page's work (0 while it is closed): it keeps the text's pointers to the mission (+8 its dungeon, +0x58
    # the mission) somewhere in its first 0x200 bytes
    MISSION_INFO = 0x0203D3DC
    # (2026-11-19, disassembled 0x0803DDDC, the Info page's 0x0803E470 and the place's 0x080960D4) The Info page's
    # description by kind: specials 1..3 the string M_SPECIAL_INFO + special; 5 / 6 M_ITEM_INFO (%s the item); 7 the
    # child pair's u16 +4 (M_CHILD); 8 the friend pair's u16 +6 (%s the target); 9 M_LOVE_INFO[v % 6] +
    # M_LOVE_INFO2[w % 6]; else an escort M_ESCORT_INFO[v % 20] + M_ESCORT_INFO2[w & 3] (%s the target), an item to
    # find / deliver M_GOODS_INFO[v % 22] + M_GOODS_INFO2[w % 22] (%s the item), "Find" and "Help me" as before; 4 a text
    # in RAM (special4_text). The place: "Near %s" (M_NEAR) around it for an item to find; the dungeon and floor written
    # with FLOOR_FMT[2 x language + (the dungeon's data byte +0 == 0)] (ROM: DUNGEON_DATA, 16 bytes a dungeon; +0 1
    # the floors go up "8F", 0 down "B4F"; the language Q_LANG: en "%s %dF" / "%s B%dF", de "E%d" / "U%d", fr "E. %d"
    # / "E. -%d", it "P. ...", es "N ..."). Checked against the screenshots: an escort, items to find / deliver, a love,
    # a child, a friend, Mankey's, Medicham's, specials 5 / 6 (missions written by a test cheat), "B4F" / "8F" / "20F".
    M_SPECIAL_INFO, M_ITEM_INFO, M_NEAR = 2979, {5: 2978, 6: 2979}, 2966
    M_ESCORT_INFO, M_ESCORT_INFO2 = (0x081B50D4, 20), (0x081B50FC, 4)
    M_LOVE_INFO, M_LOVE_INFO2 = (0x081B5104, 6), (0x081B5110, 6)
    M_GOODS_INFO, M_GOODS_INFO2 = (0x081B511C, 22), (0x081B5148, 22)
    DUNGEON_DATA, FLOOR_FMT = 0x08271D98, 0x08565C80
    # a special-4 mission's title and description are not in the ROM: accepting such a Wonder Mail (0x0802F524)
    # copies its texts (40 and 120 bytes) to the missions' block (the word M_SPECIAL4 points to it, 0x0203B4B8) at
    # +0x190 / +0x1B8; the board, the job list and the Info page show them from there (0x0809CE98 / 0x0809CEA8, called
    # by 0x0803DDDC). One pair for all special-4 missions. (2026-11-19, European ROM; checked with a mission and its
    # texts written by a test write: the board's row and the Info page show them.)
    M_SPECIAL4, M_SPECIAL4_TEXT = 0x0203E520, ((0x190, 40), (0x1B8, 120))

    def special4_text(self, k):
        """A special-4 mission's title (k = 0) or description (1), as the game keeps it in RAM; "" when unset."""
        p = self.u(self.M_SPECIAL4)
        off, n = self.M_SPECIAL4_TEXT[k]
        if not self.ok(p):
            return ""
        return re.sub(r"\s+", " ", self.clean(self.c_string(p + off)[:n])).strip()

    def dungeon_floor(self, d, floor):
        """The dungeon and the floor as the game writes them ("Thunderwave Cave B4F")."""
        lang = self.u(self.Q_LANG)
        if d < 64 and lang < 5:
            up = self.rom_read(self.DUNGEON_DATA + 16 * d, 1)[0]
            fmt = self.c_string(struct.unpack("<I", self.rom_read(self.FLOOR_FMT + 8 * lang + 4 * (up == 0), 4))[0])
            s = " ".join(self.clean(fmt).split())
            if s.count("%s") == 1 and s.count("%d") == 1 and s.index("%s") < s.index("%d"):
                return s.replace("%s", self.dungeon_name(d)).replace("%d", str(floor))
        return f"{self.dungeon_name(d)} étage {floor}"

    def mission_place(self, a):
        place = self.dungeon_floor(self.u(a + 4, 1), self.u(a + 5, 1))
        if self.u(a + 1, 1) == 3 and self.u(a + 2, 1) not in (1, 2, 3, 4, 7, 8, 9):   # (an item to find: "Near ...")
            near = " ".join(self.clean(self.string_id(self.M_NEAR)).split())
            place = near.replace("%s", place) if near.count("%s") == 1 else place
        return place

    def mission_lines(self, a):
        """The Info page's description (its lines, [] when not known)."""
        kind, special = self.u(a + 1, 1), self.u(a + 2, 1)
        v, x = ((self.u(a + 8) + self.u(a + o, 1)) & 0xFF for o in (4, 5))
        target, item = self.species(self.s16(a + 0xE)), self.item_name(self.u(a + 0x10, 1))
        say = (lambda sid, s="": re.sub(r"\s+", " ", self.clean(self.string_id(sid))).strip().replace("%s", s))
        two = (lambda t1, t2, s: [say(self.rom_u16(t1[0], v % t1[1]), s), say(self.rom_u16(t2[0], x % t2[1]), s)])
        if special in (1, 2, 3):
            return [say(self.M_SPECIAL_INFO + special)]
        if special in (5, 6):
            return [say(self.M_ITEM_INFO[special], item)]
        if special in (7, 8):
            pair = self.mission_pair(self.M_CHILD if special == 7 else self.M_FRIEND, a)
            return [say(self.rom_u16(pair, 2 if special == 7 else 3), target)] if pair else []
        if special == 9:
            return two(self.M_LOVE_INFO, self.M_LOVE_INFO2, target)
        if special == 4:
            text = self.special4_text(1)
            return [text] if text else []
        if kind == 2:
            return two(self.M_ESCORT_INFO, self.M_ESCORT_INFO2, target)
        if kind in (3, 4):
            return two(self.M_GOODS_INFO, self.M_GOODS_INFO2, item)
        if kind == 1:
            return two(self.M_FIND_INFO, self.M_FIND_INFO2, target)
        return two(self.M_HELP_INFO, self.M_HELP_INFO2, self.species(self.s16(a + 0xC)))

    def rom_u16(self, at, k):
        return struct.unpack("<H", self.rom_read(at + 2 * k, 2))[0]

    def mission_rank(self, a):
        kind, d, floor = self.u(a + 1, 1), self.u(a + 4, 1), self.u(a + 5, 1)
        diff = 1
        if d <= 0x3E and floor < self.rom_read(self.M_FLOORS + d, 1)[0]:
            diff = self.rom_read(struct.unpack("<I", self.rom_read(self.M_DIFF + 4 * d, 4))[0] + floor, 1)[0]
        return min(min(diff + 2 * (kind == 2), 15) // 2, 6)

    def mission_reward(self, a):
        reward, gift, area = self.u(a + 0x11, 1), self.u(a + 0x12, 1), self.u(a + 0x13, 1)
        if self.u(a + 2, 1) in (1, 2, 3):
            return "???"
        money = {0: 100, 1: 100, 5: 200, 6: 200}.get(reward, 0) * (self.mission_rank(a) + 1)
        if reward in (0, 5):
            return f"{money} Poké"
        if reward in (1, 6):
            return f"{money} Poké + ?"
        if reward in (2, 3, 7, 8):
            return self.item_name(gift) + " + ?" * (reward in (3, 8))
        if reward == 9:
            return "Friend Area " + self.clean(self.string_id(self.FRIEND_AREA_NAME + area)).strip()
        return "(à lire sur l'image)"

    FRIEND_AREA_NAME = 1060

    def mission_pair(self, table, a):
        """The entry of a client / target table matching the mission (child: as listed; friend, love: either way)."""
        at, n, size = table
        client, target = self.s16(a + 0xC), self.s16(a + 0xE)
        for k in range(n):
            e0, e1 = struct.unpack("<hh", self.rom_read(at + size * k, 4))
            if (e0, e1) == (client, target) or (table is not self.M_CHILD and (e1, e0) == (client, target)):
                return at + size * k
        return 0

    def mission_title(self, a):
        """The mission's title as the board shows it; "" when not known."""
        kind, special, d = self.u(a + 1, 1), self.u(a + 2, 1), self.u(a + 4, 1)
        v = (self.u(a + 8) + d) & 0xFF
        sid = 0
        if special in self.M_SPECIAL:
            sid = self.M_SPECIAL[special]
        elif special in (5, 6):
            sid = self.M_ITEM_TITLE[3 if kind == 3 else 4]
        elif special == 4:
            return self.special4_text(0)
        elif special == 7 and self.mission_pair(self.M_CHILD, a):
            sid = self.M_CHILD_TITLE
        elif special == 8 and self.mission_pair(self.M_FRIEND, a):
            sid = self.rom_u16(self.mission_pair(self.M_FRIEND, a), 2)
        elif special == 9 and self.mission_pair(self.M_LOVE, a):
            sid = self.M_LOVE_TITLE
        elif special in (7, 8) or (special in (0,) or special > 9) and kind == 1:
            sid = self.rom_u16(self.M_FIND[0], v % self.M_FIND[1])
        elif special == 9 or kind == 2:
            sid = self.rom_u16(self.M_ESCORT[0], v & 3)
        elif kind in self.M_ITEM_TITLE:
            sid = self.M_ITEM_TITLE[kind]
        else:
            sid = self.rom_u16(self.M_HELP[0], v % self.M_HELP[1])
        s = re.sub(r"\s+", " ", self.clean(self.string_id(sid))).strip()
        return s.replace("%s", self.item_name(self.u(a + 0x10, 1)) if sid in self.M_ITEM_TITLE.values() else self.species(self.s16(a + 0xE)))

    def mission(self, a):
        """A mission of the board or the job list, in a line."""
        kind, d, floor = self.u(a + 1, 1), self.u(a + 4, 1), self.u(a + 5, 1)
        client, target, thing = self.s16(a + 0xC), self.s16(a + 0xE), self.u(a + 0x10, 1)
        special = self.u(a + 2, 1)
        obj = (6 if special in (1, 2, 3, 4) else (3 if kind == 3 else 4) if special in (5, 6) else 1 if special in (7, 8)
               else 2 if special == 9 else kind)
        sid = self.OBJECTIVE.get(obj)
        goal = self.clean(self.string_id(sid)).strip() if sid else ""
        goal = (goal or f"mission de type {kind}").replace("%s", self.species(target) if obj in (1, 2) else self.item_name(thing))
        title = self.mission_title(a)
        return (("« " + title + " » " if title else "") + f"{self.mission_place(a)} (rang {self.RANKS[self.mission_rank(a)]}) : "
                f"{goal} (client {self.species(client)} ; récompense : {self.mission_reward(a)})")

    def mission_info(self):
        """The mission's Info page ("Rescue Description") when it is open: a line; "" otherwise."""
        p = self.u(self.MISSION_INFO)
        if not self.ok(p) or p + 0x260 > self.BASE + self.LEN:
            return ""
        w = np.frombuffer(self.ram()[p - self.BASE:p - self.BASE + 0x260].tobytes(), "<u4")
        first, last = self.MISSIONS, self.MISSIONS + 0x14 * 20
        a = next((int(w[i + 0x14]) for i in range(len(w) - 0x14)
                  if first <= w[i + 0x14] < last and (w[i + 0x14] - first) % 0x14 == 0 and w[i] == w[i + 0x14] + 4), 0)
        if not a:
            return ""
        lines = self.mission_lines(a)
        return ("page Infos de la mission (« Rescue Description », \"b\" pour revenir) : " + (f"« {' '.join(lines)} » ; " if lines else "")
                + self.mission(a) + " ; le code Wonder Mail est à lire sur l'image")

    def list_entries(self, kind, block, total):
        """(title, [entries]) of an open list."""
        money = self.money()
        if kind in ("goods", "wares"):
            base, n = self.GOODS if kind == "goods" else self.WARES
            out = []
            for k in range(n):
                i, q = self.u(base + 4 * k, 1), self.u(base + 4 * k + 1, 1)
                if i:
                    price = self.item_price(i, q)
                    out.append(f"{self.item_name(i)}{f' x{q}' if q > 1 else ''} : {price} Poké" + " (trop cher)" * (price > money))
            return ("Kecleon Shop" if kind == "goods" else "Kecleon Wares") + f", à acheter (argent porté : {money} Poké)", out
        if kind == "bag":
            sell = self.ok(self.u(self.KECLEON))
            out = []
            for k in range(self.BAG_SLOTS):
                f, q, i = (self.u(self.BAG + self.BAG_ITEM * k + o, 1) for o in (0, 1, 2))
                if f & 1:
                    out.append(f"{self.item_name(i)}{f' x{q}' if q > 1 else ''}" + f" : {self.item_price(i, q, True)} Poké" * sell)
            store = self.ok(self.u(self.KANGASKHAN))
            return "le sac (Team Toolbox)" + ", à vendre à Kecleon (prix de vente)" * sell + ", à déposer chez Kangaskhan" * store, out
        if kind == "storage":
            ids = [self.u(block + 4 + k, 1) for k in range(min(total, 240))]
            return "Kangaskhan Storage, à retirer", [f"{self.item_name(i)} ({self.u(self.STORAGE + 2 * i, 2)})" for i in ids]
        if kind == "team":
            out = []
            for k in range(min(total, 50)):
                name, species = self.recruit(self.s16(block + 0x1A + 2 * k))
                out.append(name + (f" ({species})" if species != name else ""))
            return "les Pokémon de l'équipe", out
        if kind in ("moves", "remember", "iq"):
            who = self.u(block + {"moves": 8, "remember": 0, "iq": 4}[kind])
            name = self.recruit((who - self.u(self.RECRUITS)) // 0x58)[0] if self.ok(who) and self.ok(self.u(self.RECRUITS)) else "?"
        if kind == "iq":
            bits = self.u(who + self.IQ_BITS) if self.ok(who) else 0
            return (f"les compétences IQ de {name} (★ = active ; \"a\" sur l'une : Switch l'active ou la désactive, Info)",
                    [" ".join(self.clean(self.string_id(self.IQ_NAME + i)).split()) + " ★" * bool(bits >> i & 1)
                     for i in (self.u(block + 8 + k, 1) for k in range(min(total, 24)))])
        if kind == "remember":
            return (f"les attaques que {name} peut se rappeler (Gulpin : \"a\" sur l'une : Remember / Info ; gratuit)",
                    [self.move(self.u(block + 8 + 2 * k, 2)) for k in range(min(total, 100))])
        if kind == "moves":
            mode, moves = self.u(block, 1), self.u(block + 0x10)
            out = []
            for k in range(min(total, 5 if mode == 2 else 4)):
                flags, mid = (self.u(moves + 8 * k, 1), self.u(moves + 8 * k + 2, 2)) if self.ok(moves) else (0, 0)
                pp = self.move_pp(mid)
                out.append(self.move(mid) + f" (PP {pp}/{pp})" * bool(pp) + " (liée à la précédente)" * bool(flags & 2)
                           + " (l'attaque à se rappeler)" * (k == 4) if flags & 1 else "?")
            if mode == 2:
                ask = " ".join(self.clean(self.string_id(self.GULPIN_FORGET)).split())
                return (f"les attaques de {name} (Gulpin : « {ask} » : \"a\" sur celle à oublier (Forget / Info), la 5e "
                        "est celle à se rappeler ; \"b\" y renonce)"), out
            gulpin = ("" if mode != 1 or not self.ok(self.u(self.GULPIN)) else " (Gulpin : press \"r+a\" lie l'attaque du curseur à la "
                      "précédente ou l'en délie, \"select\" pour valider les liens)")
            return f"les attaques de {name}{gulpin}", out
        if kind in ("board", "jobs"):
            base = self.MISSIONS if kind == "board" else self.JOBS
            slots = [self.u(block + k, 1) for k in range(min(total, 8))]
            return (("Bulletin Board (missions à prendre)" if kind == "board" else "Job List (missions prises)"),
                    [self.mission(base + 0x14 * s) for s in slots if s < 8])
        if kind == "friend_areas":
            mode, out = self.u(block + 0x3C), []
            for i in (self.u(block + k, 1) for k in range(min(total, self.FA_AREAS))):
                n, places, _ = self.friend_area_count(i)
                if mode == 2:
                    price = self.friend_area_price(i)
                    out.append(f"{self.friend_area_name(i)} : {price} Poké, {places} places" + " (trop cher)" * (price > money))
                else:
                    out.append(self.friend_area_name(i) + (f" ({n}/{places})" if self.u(self.FA_OWNED + i, 1) else
                                                           " (l'équipe ne l'a pas)"))
            return self.FA_LISTS.get(mode, "les Friend Areas") + f" (argent porté : {money} Poké)" * (mode == 2), out
        if kind == "species":
            return ("les Pokémon (Wigglytuff, « Which Pokémon would you like to check? » : il dit dans quelle Friend Area "
                    "chacun vit)", [self.species(self.s16(block + 0xC + 2 * k)) for k in range(min(total, 450))])
        return "les donjons", [self.dungeon_name(self.u(block + 2 * k, 2)) for k in range(min(total, 90))]

    # the travel map (2026-11-19, European ROM; the base's west edge: "Where would you like to go?"). Its work's
    # pointer WORLD_MAP (the block stays allocated once the map is closed: the map is open while no ground place is
    # read and its base's node is shown); WM_NODES places ("nodes") of 0x50 bytes at +WM_NODE: +0 shown (a byte), +2
    # the node one press goes to, an s16 per direction (WM_WAYS' order; -1 none); the node the player is on (s32) at
    # +WM_AT. A node's name is the game's string WM_NAME + node ("Plains", "Volcano"...; WM_BASE the base, named
    # TEAM_BASE with $t the team's name, kept at TEAM_NAME). A on a node opens its list ("Where would you like to go?":
    # the node's Friend Areas the team has, ids a byte each at +WM_LIST, their count (s32) at +WM_LIST + 0xC, the list's
    # cursor (a MenuInputStruct) at +WM_LIST + 0x10; a Friend Area's name is the string FRIEND_AREA + id, 0 the base).
    # The game's windows (WINDOWS: 0x18 bytes each, x y w h u16 at +8): the first is the node's name box at the bottom
    # (x 7, y 17, or y 1 when the player is low on the map; 21 x 2 tiles) on the map, the list's (x 7, y 2) while it
    # is open. Found by the node's number in RAM (27 then 2
    # after "up"), the pointer to its block, and the code that moves the player on the map (0x08010410).
    WORLD_MAP, WM_NODE, WM_AT, WM_NODES, WM_BASE, WM_NAME, WM_LIST = 0x0203D1A4, 0x4018, 0x4A18, 28, 27, 3271, 0x4DEC
    FRIEND_AREA, TEAM_NAME, TEAM_BASE, WINDOWS = 1060, 0x0203AC88, 3310, 0x0202CFD0
    WM_WAYS = ("down", "down+right", "right", "up+right", "up", "up+left", "left", "down+left")

    def team_name(self):
        o = self.TEAM_NAME - self.BASE
        s = self.clean(self.ram()[o:o + 10].tobytes().split(b"\0")[0]).strip()
        return s if s.isprintable() else ""

    def node_name(self, n):
        """A travel map node's name ("Plains"; the base: "Pokémon Team Base", with the team's name)."""
        if n == self.WM_BASE:
            return re.sub(r"\s+", " ", self.clean(self.string_id(self.TEAM_BASE)).replace("$t", self.team_name())).strip()
        return self.clean(self.string_id(self.WM_NAME + n)).strip() or f"lieu {n}"

    def travel_map(self):
        """The travel map when it is on screen: (node, {way: node}, None, 0) on the map, (node, {}, [Friend Area ids], row)
        while a node's list is open; None otherwise."""
        b = self.u(self.WORLD_MAP)
        if not self.ok(b) or b + self.WM_LIST + 0x40 > self.BASE + self.LEN or self.io(self.GM_PTR):
            return None
        at, node = self.u(b + self.WM_AT), b + self.WM_NODE
        if not (0 <= at < self.WM_NODES and self.u(node + 0x50 * at, 1) and self.u(node + 0x50 * self.WM_BASE, 1)):
            return None
        x, y, w, h = (self.u(self.WINDOWS + o, 2) for o in (8, 0xA, 0xC, 0xE))
        if (x, w, h) == (7, 21, 2) and y in (1, 17):   # (the name box: at the top when the player is low on the map)
            ways = {}
            for k, way in enumerate(self.WM_WAYS):
                n = self.s16(node + 0x50 * at + 2 + 2 * k)
                if 0 <= n < self.WM_NODES and self.u(node + 0x50 * n, 1):
                    ways[way] = n
            return at, ways, None, 0
        count, row = self.u(b + self.WM_LIST + 0xC), self.u(b + self.WM_LIST + 0x10 + 0x18, 2)
        if (x, y) == (7, 2) and h > 2 and 0 < count <= 8 and row < count:
            return at, {}, [self.u(b + self.WM_LIST + k, 1) for k in range(count)], row
        return None

    # Friend Areas (2026-11-19, European ROM; the travel list's rows "Beau Plains ( 0/11)": 0x08011E24 writes them with
    # the text "$i0 ($v02/$v12)" at 0x081ADF58, the numbers from 0x08098774). FA_DATA (ROM): 8 bytes an area (0 none,
    # FA_AREAS in all): its places (s16 +0), +2 0 when Wigglytuff sells it, 1 when he sells it later in the story
    # (0x080029D8(6)), 2 / 3 not sold; its price (s32 +4). The team has an area when its byte at FA_OWNED + id is set.
    # The recruited Pokémon (RECRUITS, 0x58 bytes each) are kept by Friend Area: an area owns as many slots as its
    # places, after the slots of the areas before it (413 in all); a slot is used when bit 0 of its byte +0 is set.
    # The leader (byte +2 set) and the partner (joined at FA_PARTNER, byte +4) live there without being counted: a
    # place less each (the partner counts when the travel map's byte +WM_PARTNER is set). A Friend Area visited on
    # foot is the level FA_LEVEL + id, whose place is FA_PLACE ("Friend Areas"; the byte 0x02023240 holds the id there).
    # Wigglytuff Club (the square's stall at 98,37 facing up; open from SCENARIO_MAIN 8: script variables at 0x02000A88
    # + the offset (s16 +4) of their 16-byte descriptors at 0x080BD5EC, SCENARIO_MAIN the bytes 0x02000AF8 / +1):
    # its Friend Area list's block (LISTS: pointer 0x0203D35C, 0 closed) has the ids a byte each at +0 and its kind at
    # +0x3C (2 Buy: the areas not had that he sells; 1 the team's; 0 all); "Check" lists the species seen (pointer
    # 0x03001B5C in IWRAM: their count at +8, an s16 each from +0xC, the cursor at +0x35C). Both blocks outlive their
    # window (a purchase's song and talk): the game's window whose number is at LIST_WINDOW[kind] has a width then.
    # A Friend Area's Info (its Buy / Info menu): pointer FA_INFO (0 closed): the area (u16 +0xC), the species that
    # live there (s16 each from +0xE, their count at +0x70), its window's number at +0x74; its description is the
    # string FA_DESC + id; a species is shown "???" until seen (bit species % 32 of the word 4 + 4 x (species // 32)
    # bytes after where SEEN points: 0x0809E25C, also "Check"'s test).
    LIST_WINDOW = {"friend_areas": 0x74, "species": 0x390}
    FA_INFO, FA_DESC, SEEN = 0x0203D368, 1118, 0x0203E528
    FA_DATA, FA_AREAS, FA_OWNED, FA_PARTNER, FA_LEVEL, FA_PLACE, WM_PARTNER = 0x08272AF8, 58, 0x0203ACA0, 0x41, 105, 9, 0x4A2C
    FA_LISTS = {2: "Wigglytuff Club, les Friend Areas à acheter", 1: "les Friend Areas de l'équipe", 0: "les Friend Areas"}
    fa_data = None

    def friend_area_name(self, area):
        return self.clean(self.string_id(self.FRIEND_AREA + area)).strip() or f"Friend Area {area}"

    def friend_area_price(self, area):
        if self.fa_data is None:
            self.fa_data = self.rom_read(self.FA_DATA, 8 * self.FA_AREAS)
        return struct.unpack_from("<i", self.fa_data, 8 * area + 4)[0] if 0 < area < self.FA_AREAS else 0

    def friend_area_count(self, area, partner=False):
        """(the Pokémon living there, its places, [their slots in the recruited Pokémon]) of a Friend Area, as the
        game counts them (0x08098774)."""
        rec = self.u(self.RECRUITS)
        if not (0 < area < self.FA_AREAS and self.ok(rec)):
            return 0, 0, []
        if self.fa_data is None:
            self.fa_data = self.rom_read(self.FA_DATA, 8 * self.FA_AREAS)
        caps = [max(struct.unpack_from("<h", self.fa_data, 8 * a)[0], 0) for a in range(self.FA_AREAS)]
        first, places = sum(caps[:area]), caps[area]
        raw = self.ram()[rec + 0x58 * first - self.BASE:rec + 0x58 * (first + places) - self.BASE].tobytes()
        living = []
        for k in range(min(places, len(raw) // 0x58)):
            if raw[0x58 * k] & 1:
                if raw[0x58 * k + 2] or not partner and raw[0x58 * k + 4] == self.FA_PARTNER:
                    places -= 1
                else:
                    living.append(first + k)
        return len(living), places, living

    def friend_area_people(self, slots):
        """"Piafou (Roucool), Ratty (Rattata)": the recruited Pokémon in those slots."""
        out = []
        for k in slots:
            name, species = self.recruit(k)
            out.append(name + (f" ({species})" if species != name else "") if name else species)
        return ", ".join(out)

    def friend_area_info(self):
        """Wigglytuff's Info page of a Friend Area: its line, "" when it is not on screen."""
        b = self.u(self.FA_INFO)
        if not self.ok(b):
            return ""
        area, n, win = self.u(b + 0xC, 2), self.u(b + 0x70), self.u(b + 0x74)
        if not (0 < area < self.FA_AREAS and n <= 49 and win < 4 and self.u(self.WINDOWS + 0x18 * win + 0xC, 2)):
            return ""
        seen, who = self.u(self.SEEN), []
        for k in range(n):
            s = self.s16(b + 0xE + 2 * k)
            known = 0 <= s < 0x400 and self.ok(seen) and self.u(seen + 4 + 4 * (s >> 5)) >> (s & 31) & 1
            who.append(self.species(s) if known else "???")
        desc = " ".join(self.clean(self.string_id(self.FA_DESC + area)).split())
        return (f"fenêtre d'informations de la Friend Area « {self.friend_area_name(area)} » : {desc} ; ses habitants ({n}) : "
                + ", ".join(who) + " (??? : pas encore vu ; \"b\" pour la fermer)")

    def friend_area_lines(self):
        """In a Friend Area on foot: its line (count, residents); [] elsewhere."""
        level = self.level()
        area = level - self.FA_LEVEL
        if not (0 < area < self.FA_AREAS and level < 300
                and struct.unpack("<h", self.rom_read(self.LEVELS + 12 * level + 2, 2))[0] == self.FA_PLACE):
            return []
        n, places, living = self.friend_area_count(area)
        return [f"Friend Area {self.friend_area_name(area)} ({n}/{places} : Pokémon qui y vivent / places ; le chef et le "
                "partenaire n'y comptent pas) : " + (f"y vivent {self.friend_area_people(living)}" if living else
                                                    "personne n'y vit encore")]

    @staticmethod
    def way_step(way):
        """("down+left" ->) (-1, 1)."""
        return (("right" in way) - ("left" in way), ("down" in way) - ("up" in way))

    def travel_lines(self):
        """The travel map's line (state, text, goto), [] when it is not on screen."""
        tm = self.travel_map()
        if tm is None:
            return []
        at, ways, areas, row = tm
        here = self.node_name(at)
        if areas is None:
            return [f"carte des voyages à l'écran (« Where would you like to go? ») : tu es sur {here} ; "
                    + (" / ".join(f"{way} (walk {self.way_step(way)[0]} {self.way_step(way)[1]}) vers {self.node_name(n)}"
                                  for way, n in ways.items()) or "aucune direction")
                    + " (walk dx dy y va, diagonales comprises ; un press d'une diagonale ne marche pas : le jeu lit sa "
                    "première touche seule ; \"a\" ouvre la liste des endroits où aller depuis ce lieu ; \"b\" ramène à la base)"]
        partner = bool(self.u(self.u(self.WORLD_MAP) + self.WM_PARTNER, 1))
        names, people = [], []
        for i in areas:   # (a Friend Area's count as the game shows it: Pokémon living there / places)
            n, places, living = self.friend_area_count(i, partner) if i else (0, 0, [])
            names.append(self.node_name(self.WM_BASE) if i == 0 else f"{self.friend_area_name(i)} ({n}/{places})")
            people.append("" if i == 0 else f", où vivent {self.friend_area_people(living)}" if living else
                          ", où personne ne vit encore")
        return [f"liste à l'écran : « Where would you like to go? » depuis {here}"
                + " (Friend Areas : Pokémon qui y vivent / places)" * any(areas) + " : "
                + " / ".join(f"{k + 1}) {s}" for k, s in enumerate(names))
                + f" (le curseur est sur {row + 1}) {names[row]}{people[row]} : press \"down\" / \"up\" pour le déplacer, "
                "\"a\" pour y aller, \"b\" pour revenir à la carte)"]

    # the title menu's save window (Continue, Delete Save Data; 2026-11-19, European ROM; disassembled: 0x0803BB28
    # opens it, 0x0803BD84 writes its values, 0x0803BCF4 takes the answer, 0x0803BCC8 closes it): its work LOAD_SCREEN
    # (0 closed): the kind u32 +0 (LOAD_KINDS: 7 Continue, "Resuming saved adventure." or "Resuming from quicksave."; 6
    # "Quit awaiting rescue?"; 8 Delete Save Data, "Your saved data will be deleted."; 9 its second question, "Are you
    # sure you want to delete all of your saved data?"), three MenuStructs 0xCC bytes apart from +0x84 (the window's,
    # the question's: its items are the question's two lines, string ids; the Yes / No menu, read as any menu), the
    # window's values as the game wrote them (0x24 bytes each from +LOAD_VALUES: team, name, location, play time,
    # adventures, helper; the labels "Team:"... are the strings LOAD_LABEL + k). Where the game takes them: the team's
    # name (0x0809801C), the leader's name (the recruit 0x0809308C gives, +0x4C), the place the save was made in
    # (0x0809F134; "Location unknown." in some dungeon cases), the play time (0x0809B0D4 on the word 0x0203E50C,
    # "%d:%02d:%02d"), the adventures (0x0809D83C), the helper (the rescuer's name and species, else "-----").
    LOAD_SCREEN, LOAD_VALUES, LOAD_LABEL = 0x0203D484, 0x394, 1965
    LOAD_KINDS = {7: "Continue : reprendre l'aventure sauvegardée", 6: "Continue : cesser d'attendre un secours",
                  8: "Delete Save Data : effacer la sauvegarde", 9: "Delete Save Data, seconde question : Yes efface "
                  "toute la sauvegarde, définitivement"}

    def load_screen(self):
        """The title menu's save window (Continue / Delete Save Data) when it is open: a line; "" otherwise."""
        b = self.u(self.LOAD_SCREEN)
        if not self.ok(b) or b + self.LOAD_VALUES + 6 * 0x24 > self.BASE + self.LEN:
            return ""
        kind = self.u(b)
        if kind not in self.LOAD_KINDS:
            return ""
        ask = " ".join(self.menu_labels(self.u(b + 0x84 + 0xCC)))
        say = (lambda sid: " ".join(self.clean(self.string_id(sid)).split()))
        vals = []
        for k in range(6):
            # (a quicksave's team: "？？？？", Shift-JIS question marks, shown "????")
            v = " ".join(self.clean(self.c_string(b + self.LOAD_VALUES + 0x24 * k)).replace("？", "?").split())
            vals.append(f"{say(self.LOAD_LABEL + k) or '?'} {v or '?'}")
        return (f"fenêtre de la sauvegarde à l'écran ({self.LOAD_KINDS[kind]}) : " + (f"« {ask} » ; " if ask else "")
                + " ; ".join(vals) + " (réponds avec le menu Yes / No)")

    def menu_lines(self):
        """Outside a dungeon, the menus open (the question with a dialogue box aside: see choices): a line each."""
        if self.dungeon():
            return []
        out = self.travel_lines() or [s for s in [self.friend_area_info(), self.move_info(), self.iq_info(), self.summary_info()] if s]
        if out:   # (nothing else is open with it)
            return out
        number = self.bank_number()
        if number:
            out.append(number)
        save = self.load_screen()
        if save:   # (the title menu's save window: its question and values, before its Yes / No)
            out.append(save)
        for kind, ptr, at in self.LISTS:
            b = self.io(ptr) if ptr >> 24 == 3 else self.u(ptr)
            if not self.ok(b):
                continue
            if kind in self.GULPIN_LISTS and (self.u(b + at) >= 4 or not self.window_is(self.u(b + at), b + at + 0x44)
                                              or kind == "team" and (self.u(0x0203D34C) or self.u(0x0203D350) or self.u(0x0203D318))):
                continue   # (under a dialogue, or the team's under the moves' or Remember's list)
            if kind in self.LIST_WINDOW:   # (its window, one of the game's 4 at WINDOWS: closed while the block stays)
                win = self.u(b + self.LIST_WINDOW[kind])
                if win >= 4 or not self.u(self.WINDOWS + 0x18 * win + 0xC, 2):
                    continue
            row, on_page, per, page, pages, total = (self.u(b + at + o, 2) for o in (0x18, 0x1A, 0x1C, 0x1E, 0x20, 0x22))
            if not (0 < per <= 16 and page < max(pages, 1) and row < max(on_page, 1)
                    and total <= (450 if kind == "species" else 100)):
                continue
            title, entries = self.list_entries(kind, b, total)
            shown = entries[page * per:page * per + per]
            if not shown:
                continue
            out.append(f"liste à l'écran : {title}" + (f", page {page + 1}/{pages} (\"left\" / \"right\" : page)" if pages > 1 else "")
                       + " : " + " / ".join(f"{k + 1}) {e}" for k, e in enumerate(shown))
                       + (f" (le curseur est sur {row + 1}) {shown[row].split(' : ')[0]} : press \"down\" / \"up\" pour le déplacer, "
                          "\"a\" pour choisir, \"b\" pour revenir)" if row < len(shown) else ""))
        info = self.mission_info()
        if info:   # (in front of the board's or the job list's rows and menu)
            return [info]
        asked = self.choices()
        for a, labels, row in self.live_menus():
            if a == self.Q_ITEMS and asked:
                continue   # (the question of the dialogue box: message_head gives it)
            out.append("menu à l'écran : " + " / ".join(f"{k + 1}) {s}" for k, s in enumerate(labels))
                       + f" (le curseur est sur {row + 1}) {labels[row]} : press \"down\" / \"up\" pour le déplacer, \"a\" pour "
                       "valider, \"b\" pour revenir)")
        return out

    def player_held(self):
        """Outside a dungeon, the player's actor runs a script (2026-11-19: its s16 +0x5C is -1 while the player is free,
        0 in a scene of the story, 2 while talking to someone; the script's pointers follow at +0x60): True / False;
        True too with no actors at all (between two places: a dungeon's title card on the way to Thunderwave Cave had
        neither actors nor a ground map for ~5 s); None in a dungeon or when not read."""
        if self.dungeon():
            return None
        base = self.io(self.LIVES[0])
        if not base:
            return True
        if not self.ok(base) or base + 24 * 0x1F0 > self.BASE + self.LEN:
            return None
        for k in range(24):
            a = base + 0x1F0 * k
            if self.s16(a + 2) != -1 and self.u(a + 0x120) == 1:
                return self.s16(a + 0x5C) != -1
        return None

    def shaped(self, d):
        """`d` is a dungeon: its table of tile pointers starts with its own first tiles."""
        return (self.ok(d) and d + self.D_SIZE <= self.BASE + self.LEN
                and self.u(d + self.D_TILES) == d + self.D_TILE_DATA
                and self.u(d + self.D_TILES + 4 * (W * H - 1)) == d + self.D_TILE_DATA + self.TILE * (W * H - 1)
                and 1 <= self.u(d + self.D_FLOOR, 1) <= 99)

    def find(self):
        """The dungeon by its shape: W x H words in a row, each 24 more than the one before."""
        words = np.frombuffer(self.ram().tobytes(), "<u4").astype(np.int64)
        hits = np.flatnonzero(np.diff(words) == self.TILE)
        n = W * H - 1
        if len(hits) < n:
            return 0
        for k in np.flatnonzero(hits[n - 1:] - hits[:len(hits) - n + 1] == n - 1):
            i = int(hits[k])
            d = int(words[i]) - self.D_TILE_DATA
            if self.BASE + 4 * i == d + self.D_TILES and self.shaped(d):
                # the game's variable: a word after the block that holds its address (the heap's own list of
                # blocks, before it, holds it too; the game's variables come after the heap)
                at = np.flatnonzero(words == d) * 4 + self.BASE
                at = [int(a) for a in at if a >= d + self.D_SIZE]
                if at:  # (none: the block of a dungeon that is over, not yet written over)
                    self.var = at[-1]
                    return d
        return 0

    def dungeon(self):
        if self.var:
            d = self.u(self.var)
            if self.shaped(d):
                return d
        # (with a variable known and empty, a look now and then all the same: it could be the wrong one)
        now = time.monotonic()
        if now - self.looked < (3.0 if self.var else 0.5):
            return 0
        self.looked = now
        return self.find()


# --- the commands ------------------------------------------------------------------------------------------------

def leader(g):
    d = g.r.dungeon()
    return next(((m["x"], m["y"]) for m in g.r.monsters(d) if m["leader"]), None) if d else None


def ready(g, limit=480):
    """Runs until the game waits for the leader's key (the turn before has played: a key pressed earlier is lost);
    False when it does not come (a box is open, the dungeon was left)."""
    r = g.r
    for _ in range(limit // 2):
        d = r.dungeon()
        if not d or r.message():
            return False
        if r.u(d + r.D_IDLE, 1) == 1:
            return True
        g.tick(2)
    return False


def step(g, direction):
    """One move in a dungeon (a turn); True when the leader changed tile. "up+left": a diagonal step."""
    ready(g)
    before = leader(g)
    for _ in range(3):  # (a press while the turn before still plays is lost, one step in two on Red: asked again)
        for key in direction.split("+"):
            g.emu.press(key)
        g.tick(6)
        for key in direction.split("+"):
            g.emu.release(key)
        for _ in range(10):
            g.tick(3)
            if leader(g) != before:
                g.tick(14)  # the others play their turn
                return True
    return False


def waiting(g, op):
    """What a move answers when a message box is open: nothing moves until it is read."""
    said = g.r.message()
    if said:
        return f"{op}: un message attend à l'écran : « {' / '.join(said)} » : fais-le passer avec text (ou press \"a\"), puis relance"
    line = g.r.menu_line()   # (a direction would move its cursor)
    return f"{op}: {line} ; choisis (a) ou ferme-le (b), puis relance" if line else ""


def screen_light(g):
    """How light the game's screen is (its mean, 0..255; the DS's top screen); None when not read."""
    try:
        pic = np.asarray(g.emu.frame())
    except Exception:  # noqa: BLE001
        return None
    if pic.ndim != 3 or not pic.size:
        return None
    if pic.shape[0] > pic.shape[1]:   # (the DS: the top screen above the bottom one)
        pic = pic[:pic.shape[0] // 2]
    return float(pic.mean())


def text(g):
    """Read a dialogue through: A on each box that waits for it, until no box comes any more. Stops on a box that
    does not wait for A (a choice, a menu: A would pick its first entry) and on one that A does not close."""
    r = g.r
    read, last, same, last_at, cut = [], None, 0, None, ""
    for _ in range(80):
        said = []
        menus = getattr(r, "menu_lines", list)   # (Red outside: the game's menus and lists)
        # the scene moves between two boxes: up to 5 seconds for the next one (2 s once Red's player is free), up to
        # 30 s while a scene clearly goes on: the screen black or fading (Sky's narrator, then ~15 s of black before
        # the save question; Red's way to Thunderwave Cave), Red's player held by a script (a scene, a talk), a
        # dungeon's turn or scene playing (Magnemite's talk at Thunderwave Cave's start, ~9 s after the base's last box)
        waited, light = 0, None
        while True:
            said = r.message()
            if said or r.choices() or menus():
                break
            d = r.dungeon()   # (in a dungeon: held while the game does not wait for the leader's key; its menus wait)
            held = r.u(d + r.D_IDLE, 1) != 1 if d else getattr(r, "player_held", lambda: None)()
            now = screen_light(g)
            busy = bool(held) or now is not None and (now < 12 or light is not None and now < 0.8 * light)
            light = now
            if waited >= 1800 or not busy and waited >= (120 if held is False else 300):
                cut = "30 s d'attente, l'écran noir ou le personnage tenu par le jeu" if busy and waited >= 1800 else ""
                break
            g.tick(10)
            waited += 10
        if not said:
            line = r.menu_line()   # (Sky: a menu, a list, a number to choose: A would pick)
            if line:
                return "text: " + " | ".join(read + [line])
            got = r.choices()      # (a question with no dialogue box: a name's "vous convient-il?")
            if got:
                return ("text: " + " | ".join(read + r.lone_question()) + " | question, réponses de haut en bas : "
                        + r.choices_line(got))
            break
        for _ in range(40):          # the text is being written
            if r.message_waits():
                break
            g.tick(5)
        said = r.message()
        if said and said != last:
            read.append(" ".join(said))
        at = r.msg_progress()        # (a page with [P] pauses: the same lines, the writing further on)
        same = same + 1 if said == last and at == last_at else 0
        last, last_at = said, at
        if not said:
            continue
        got = r.choices()          # (a choice menu on screen: A would pick its answer)
        if got or not r.message_waits() or same >= 4:
            if got:
                return "text: " + " | ".join(read) + " | question, réponses de haut en bas : " + r.choices_line(got)
            line = r.menu_line()   # (Sky: a menu, a list, a number to choose)
            if line:
                return "text: " + " | ".join(read + [line])
            return "text: " + " | ".join(read + menus()) + " | cette boîte n'attend pas A (un choix ou un menu ?) : lis l'image"
        g.emu.press("a")
        g.tick(6)
        g.emu.release("a")
        g.tick(24)
    else:
        cut = "encore du texte après celui-ci"
    shown = getattr(r, "menu_lines", list)()
    return ("text: " + (" | ".join(read) if read else "aucun message à l'écran") + (" | " + " | ".join(shown) if shown else "")
            + (f" | la scène continue ({cut}) : relance text" if cut else ""))


def ground_walk(g, dx, dy):
    """Outside a dungeon (where the player's place is read): holds each way until the player has gone dx (then dy)
    tiles of 8 pixels, or stops moving (a wall, someone in the way, a scene)."""
    r = g.r
    start = r.ground()
    if start is None:
        return "walk: hors donjon, position pas lue ici : utilise press (hold:right:16...) et lis l'image"
    lead, short = getattr(r, "GROUND_LEAD", 0), None
    for key, n, axis in (("right" if dx > 0 else "left", abs(dx), 0), ("down" if dy > 0 else "up", abs(dy), 1)):
        if not n:
            continue
        before = r.ground()
        if before is None:
            break
        g.emu.press(key)
        last, still = before, 0
        for _ in range(12 * n + 20):
            g.tick(1)
            now = r.ground()
            if now is None:
                break
            # (let go `lead` frames' steps early: the player goes on that far once the key is up)
            if abs(now[axis] - before[axis]) + lead * abs(now[axis] - last[axis]) >= 8 * n:
                break
            still = still + 1 if now == last else 0
            last = now
            if still >= 12:
                break
        g.emu.release(key)
        g.tick(8)
        now = r.ground()
        if short is None and now is not None and abs(now[axis] - before[axis]) < 8 * n - 4:
            short = key
    end = r.ground()
    if end is None:
        return f"walk: parti de {start}, le joueur n'est plus lu (une scène, un autre lieu ?) : regarde l'image"
    gone = ((end[0] - start[0]) / 8, (end[1] - start[1]) / 8)
    res = f"walk: de {start} à {end} (pixels), soit {gone[0]:+.1f}, {gone[1]:+.1f} cases"
    if abs(gone[0] - dx) > 0.5 or abs(gone[1] - dy) > 0.5:
        pl = r.place() if short and hasattr(r, "place_block") else None
        why = pl and r.place_block(pl, short)
        res += (f" : arrêté avant, vers {short} : {why}" if why else " : arrêté avant (mur, personnage, scène : regarde l'image)"
                if not pl else f" : arrêté avant, vers {short}, rien devant sur la carte (une scène, quelqu'un passe ? regarde l'image)")
    said = r.message()
    return res + (f" ; message à l'écran : « {' / '.join(said)} » (text)" if said else "")


def ground_align(g, pl, tx, ty):
    """Red outside: puts the player's box on the 8-pixel cells (at most 7 pixels on each axis, keys held 2 pixels a
    frame) when that lets place_route get nearer to (tx, ty); True when it moved."""
    r = g.r
    x0, y0, x1, y1 = pl["me"]
    rx, ry = x0 % 2048, y0 % 2048
    if not rx and not ry:
        return False

    def score(dx, dy):
        box = (x0 + dx, y0 + dy, x1 + dx, y1 + dy)
        if box[0] < 0 or box[1] < 0 or (box[2] - 1) >> 11 >= pl["w"] or (box[3] - 1) >> 11 >= pl["h"]:
            return None
        if pl["blocked"][box[1] >> 11:((box[3] - 1) >> 11) + 1, box[0] >> 11:((box[2] - 1) >> 11) + 1].any():
            return None
        if any(box[0] < o[2] and box[2] > o[0] and box[1] < o[3] and box[3] > o[1] for _, o in pl["others"]):
            return None
        ways, end = r.place_route(dict(pl, me=box, at=((box[0] + box[2]) // 2 >> 11, (box[1] + box[3]) // 2 >> 11)), tx, ty)
        return abs(end[0] - tx) + abs(end[1] - ty), len(ways), abs(dx) + abs(dy)

    now = r.place_route(pl, tx, ty)[1]
    best = min(((score(dx, dy), dx, dy) for dx in {-rx, 2048 - rx if rx else 0} for dy in {-ry, 2048 - ry if ry else 0}
                if score(dx, dy) is not None), default=None)
    if best is None or best[0][0] >= abs(now[0] - tx) + abs(now[1] - ty):
        return False
    _, dx, dy = best
    for key, d in (("right" if dx > 0 else "left", abs(dx)), ("down" if dy > 0 else "up", abs(dy))):
        if d:
            g.emu.press(key)
            g.tick(max(1, round(d / 512)))   # (2 pixels a frame, the first one after a frame's wait, one more after)
            g.emu.release(key)
            g.tick(8)
    return True


def ground_goto(g, tx, ty):
    """Red outside a dungeon: walks the player's centre to the cell (tx, ty) of the place's map, round what blocks
    (straight runs held with ground_walk, the route planned again after each); when the cell cannot be reached,
    to the nearest one."""
    r = g.r
    stuck, size, aligned, gate, stood = 0, None, False, None, []
    level = r.level()
    for _ in range(40):
        if r.message():
            return waiting(g, "goto")
        pl = r.place()
        if pl is None:
            return ground_through(g, gate, level) if size else "goto: hors donjon, la carte du lieu n'est pas lue ici (une scène, un passage) : regarde l'image"
        if size and (pl["w"], pl["h"]) != size:
            return ground_through(g, gate, level)
        x0, y0, x1, y1 = pl["me"]
        inside = [e for e in pl["exits"] if e["gate"] and x0 <= e["box"][2] and x1 >= e["box"][0] and y0 <= e["box"][3]
                  and y1 >= e["box"][1]]
        if size and inside and not stood:
            return ground_through(g, inside[0]["to"], level)   # (the player's box walked into an exit)
        if size is None:
            stood = inside   # (an exit the player stands in when goto starts does not count)
        gate = gate or next((e["to"] for e in pl["exits"] if e["gate"] and e["box"][0] >> 11 <= tx <= (e["box"][2] - 1) >> 11
                             and e["box"][1] >> 11 <= ty <= (e["box"][3] - 1) >> 11), None)
        size = (pl["w"], pl["h"])
        ways, end = r.place_route(pl, tx, ty)
        if end != (tx, ty) and not aligned:
            aligned = True   # (once per goto)
            if ground_align(g, pl, tx, ty):
                continue
        if not ways:
            if pl["at"] == (tx, ty):
                return f"arrivé en ({tx},{ty})"
            return (f"goto: ({tx},{ty}) n'est pas atteignable à pied (mur, personnage, objet, trop près d'une sortie D ou hors du lieu) ; "
                    f"le joueur est en {pl['at']}, au plus près (regarde ./g map)")
        n = next((k for k, way in enumerate(ways) if way != ways[0]), len(ways))
        before = r.ground()
        ground_walk(g, STEP[ways[0]][0] * n, STEP[ways[0]][1] * n)
        after = r.ground()
        if after is None or (before and max(abs(after[0] - before[0]), abs(after[1] - before[1])) > 8 * n + 24):
            return ground_through(g, gate, level)
        stuck = stuck + 1 if after == before else 0
        if stuck >= 3:
            g.tick(30)   # (a scene that holds the player: its box may open a moment later)
            if r.message():
                return waiting(g, "goto")
            pl = r.place()
            why = pl and r.place_block(pl, ways[0])
            if why:
                return f"goto: bloqué en {pl['at']}, vers {ways[0]} : {why}"
            return f"goto: bloqué en {pl['at'] if pl else after} (quelqu'un passe ? une scène ?) : regarde l'image"
    pl = r.place()
    return f"goto: arrêté en {pl['at'] if pl else r.ground()} (trop de détours : relance)"


def ground_through(g, to, level):
    """Red: the player walked into an exit (`to`: where it leads; None when not known) or the game took it over:
    waits (6 s at most) for the next place, a message or a menu, and says which."""
    r = g.r
    head = f"goto: passé par la sortie {to}" if to else "goto: le joueur a changé de lieu (une porte, un passage)"
    last, still = None, 0
    for _ in range(60):
        g.tick(6)
        if r.message():
            return head + " ; " + waiting(g, "goto")[len("goto: "):]
        menus = r.menu_lines() if hasattr(r, "menu_lines") else []
        if menus:
            return head + " ; " + " | ".join(menus)
        pl = r.place()
        if pl is not None and r.level() != level:
            still = still + 1 if pl["at"] == last else 0   # (the player put down, the screen faded in)
            last = pl["at"]
            if still >= 4:
                name = r.place_name(r.level())
                return (f"{head} : te voici {'à ' + name if name else 'dans un autre lieu'}, en case {pl['at']} (lieu de "
                        f"{pl['w']}x{pl['h']} cases ; ./g state ou map pour sa carte)")
    return head + " : le jeu a pris la main (une carte, une scène, un menu ?) : regarde l'image"


def ground_map(g):
    """Red outside a dungeon: the whole place's map (its walkable part), with its coordinates."""
    pl = g.r.place()
    if pl is None:
        return "map: hors donjon, la carte du lieu n'est pas lue ici (une scène, un passage) : lis l'image"
    grid = g.r.place_picture(pl)
    useful = [p for p, c in grid.items() if c != "#"] or list(grid)
    x0, x1 = max(0, min(p[0] for p in useful) - 1), min(pl["w"] - 1, max(p[0] for p in useful) + 1)
    y0, y1 = max(0, min(p[1] for p in useful) - 1), min(pl["h"] - 1, max(p[1] for p in useful) + 1)
    lines = ["    " + "".join(str(x // 10 % 10) if x % 10 == 0 else " " for x in range(x0, x1 + 1)),
             "    " + "".join(str(x % 10) for x in range(x0, x1 + 1))]
    lines += [f"{y:3d} " + "".join(grid[(x, y)] for x in range(x0, x1 + 1)) for y in range(y0, y1 + 1)]
    lines.append(f"@ = toi (en {pl['at']}, ton centre), N = personnage, o = objet, # = bloqué, . = libre, = = comptoir (bloqué ; "
                 "on parle par-dessus : contre lui, face au personnage derrière, press a), D = sortie (goto sur une de ses "
                 "cases y passe), ! = déclencheur de l'histoire (une scène) ; une case = 8 pixels")
    name = g.r.place_name(g.r.level())
    return "\n".join(([f"lieu : {name}"] if name else []) + lines + g.r.exit_lines(pl))


def travel_step(g, dx, dy):
    """Red's travel map: one move from the node the player is on, the way (dx, dy) points (their signs). A diagonal's
    two keys go down the same frame (a press sequence's "down+left" holds the first one 4 frames alone: the map takes
    it as a straight move)."""
    r = g.r
    at, ways, _, _ = r.travel_map()
    keys = (["down"] if dy > 0 else ["up"] if dy < 0 else []) + (["right"] if dx > 0 else ["left"] if dx < 0 else [])
    way = "+".join(keys)
    if way not in ways:
        return f"walk: pas de lieu vers {way or '(aucune direction)'} depuis {r.node_name(at)} : " + " | ".join(r.travel_lines())
    for key in keys:
        g.emu.press(key)
    g.tick(8)
    for key in keys:
        g.emu.release(key)
    for _ in range(60):   # (the player's figure walks there, then the name box comes back)
        g.tick(5)
        tm = r.travel_map()
        if tm and tm[0] != at:
            return f"walk: {way} : te voici sur {r.node_name(tm[0])} ; " + " | ".join(r.travel_lines())
    return f"walk: {way} vers {r.node_name(ways[way])} : pas encore arrivé (regarde l'image)"


def walk(g, dx, dy):
    if not g.r.dungeon():
        tm = getattr(g.r, "travel_map", lambda: None)()
        if tm and tm[2] is None:
            return travel_step(g, dx, dy)
        # (a direction would move a menu's cursor: Sky's menu, list or number; Red's menus and lists)
        line = g.r.menu_line() or " | ".join(getattr(g.r, "menu_lines", list)())
        return f"walk: {line} ; choisis (a) ou ferme-le (b), puis relance" if line else ground_walk(g, dx, dy)
    if waiting(g, "walk"):
        return waiting(g, "walk")
    done = 0
    for d, n in (("right" if dx > 0 else "left", abs(dx)), ("down" if dy > 0 else "up", abs(dy))):
        for _ in range(n):
            if not step(g, d):
                return f"bloqué vers {d} après {done} pas (mur, ennemi ou message : regarde l'image), en {leader(g)}"
            done += 1
    return f"{done} pas, en {leader(g)}"


def goto(g, tx, ty):
    r = g.r
    for _ in range(8):
        d = r.dungeon()
        if not d:
            line = " | ".join(r.menu_lines()) if hasattr(r, "place") else ""   # (Red: a key would move their cursor)
            if line:
                return f"goto: {line} ; choisis (a) ou ferme-le (b), puis relance"
            return ground_goto(g, tx, ty) if hasattr(r, "place") else "goto: hors donjon : utilise press et lis l'image"
        floor_before = r.floor_no(d)
        grid, mons, _, me = r.picture_of(d)
        if me is None:
            return "goto: meneur introuvable"
        if me == (tx, ty):
            return f"arrivé en {me}"
        if waiting(g, "goto"):
            return waiting(g, "goto")
        foes = {(m["x"], m["y"]): m["name"] for m in mons if not m["team"]}
        # around the enemies when there is a way; else through them: the walk stops in front of the first one
        for avoid in (foes, {}):
            seen, todo = {me: None}, deque([me])
            while todo and (tx, ty) not in seen:
                cur = todo.popleft()
                for way, (ax, ay) in WAYS.items():
                    n = (cur[0] + ax, cur[1] + ay)
                    if ax and ay and (grid.get((cur[0] + ax, cur[1]), "#") in "# " or grid.get((cur[0], cur[1] + ay), "#") in "# "):
                        continue
                    if n not in seen and grid.get(n, "#") not in "#~ " and n not in avoid:
                        seen[n] = (cur, way)
                        todo.append(n)
            if (tx, ty) in seen:
                break
        if (tx, ty) not in seen:
            return f"goto: pas de chemin à pied vers ({tx},{ty}) depuis {me} (regarde ./g map)"
        route, cur = [], (tx, ty)
        while seen[cur]:
            cur, way = seen[cur]
            route.append(way)
        hp = sum(m["hp"] for m in mons if m["team"])
        for i, way in enumerate(route[::-1]):
            at = leader(g)
            ahead = (at[0] + WAYS[way][0], at[1] + WAYS[way][1])
            foe = next((m for m in r.monsters(r.dungeon()) if not m["team"] and (m["x"], m["y"]) == ahead), None)
            if foe:
                return (f"goto: arrêté en {at}, {foe['name']} barre le chemin en {ahead} ({way}) : "
                        f"attaque-le (./g fight, ou fight 1..4), puis relance goto")
            if not step(g, way):
                g.tick(40)  # (a fight's messages go by on their own)
                break  # something in the way: plan again
            d2 = r.dungeon()
            if not d2 or r.floor_no(d2) != floor_before:
                return "goto: l'étage a changé"
            now = r.monsters(d2)
            if sum(m["hp"] for m in now if m["team"]) < hp:
                return f"goto: arrêté en {leader(g)}, l'équipe a perdu des PV (un ennemi attaque)"
            near = [m for m in now if not m["team"] and abs(m["x"] - leader(g)[0]) <= 1 and abs(m["y"] - leader(g)[1]) <= 1]
            if near and i < len(route) - 1:
                return f"goto: arrêté en {leader(g)}, un ennemi est au contact ({near[0]['name']})"
        else:
            d2, at = r.dungeon(), leader(g)
            on_stairs = bool(d2) and at is not None and r.floor(d2).get(at) == ">"
            if on_stairs:
                g.tick(40)   # (its menu opens: an A pressed at once is lost)
            return f"arrivé en {at}" + (" : c'est l'escalier, son menu est ouvert (press \"a\" = avancer à l'étage "
                                        "suivant, \"b\" = annuler)" if on_stairs else "")
    return f"goto: arrêté en {leader(g)} (bloqué plusieurs fois : un message ou un menu attend peut-être, regarde l'image)"


def tap(g, keys, wait):
    for key in keys:
        g.emu.press(key)
    g.tick(6)
    for key in keys:
        g.emu.release(key)
    g.tick(wait)


def open_menu(g):
    """Opens the dungeon's menu; True once it shows: its left edge is on the picture, one light blue colour from
    top to bottom (the dungeon behind never is). The game can say it waits for a key and still lose it (it shows
    an ally eating, for some 60 frames): the key is asked again."""
    r = g.r
    x, y0, y1 = r.MENU_EDGE

    def shows():
        col = g.emu.frame()[y0:y1, x].astype(np.int16)
        return int(np.abs(col - col[0]).max()) < 4 and int(col[0][2]) > 200

    if shows():
        return True
    for _ in range(4):
        tap(g, [r.MENU_KEY], 24)
        if shows():
            return True
        g.tick(20)
        if shows():
            return True
    return False


def cursor_to(g, addr, row):
    """Moves an open menu's cursor to `row` (its byte at `addr` says where it is); True when it got there."""
    r = g.r
    at = r.u(addr, 1)
    for _ in range(abs(row - at) if at < 16 else 0):
        tap(g, ["down" if at < row else "up"], 8)
    return r.u(addr, 1) == row


def arrow_row(g):
    """Sky: the row of the items list its arrow is on, read on the bottom screen (it blinks); None when not seen."""
    x0, x1, top, height = g.r.ARROW
    for _ in range(40):
        low = g.emu.frame()[192:384]
        band = low[28:180, x0:x1].astype(np.int16)
        ys = np.nonzero((band[:, :, 0] > 200) & (band[:, :, 1] > 200) & (band[:, :, 2] < 120))[0]
        if 4 <= len(ys) <= 16 and ys.max() - ys.min() <= 6:
            return int(round((28 + ys.mean() - top) / height))
        g.tick(2)
    return None


def close_menus(g, depth):
    for _ in range(depth):   # (one B more would open the menu again on the GBA)
        tap(g, ["b"], 16)


def use(g, k, who):
    """Uses the bag's item k (1 = the first of `bag:`): the menu, its second entry (the items), the item, the first
    entry of its own menu (eat, use, throw...), then the leader, or the team's member `who`, when the game asks
    for whom."""
    r = g.r
    d = r.dungeon()
    if not d:
        return "use: hors donjon : par le menu, à la main"
    if waiting(g, "use"):
        return waiting(g, "use")
    bag = r.bag()
    if not bag:
        return "use: le sac est vide"
    if not 1 <= k <= len(bag):
        return f"use: le sac a {len(bag)} objet(s) : use 1..{len(bag)}, dans l'ordre de `bag:`"
    if k > r.ITEM_ROWS:
        return f"use: {bag[k - 1][0]} est après la première page de la liste : par le menu, à la main"
    team = [m for m in r.monsters(d) if m["team"]]
    if any(m["leader"] and s in r.ASLEEP for m in team for s in m["status"].split(", ")):
        return "use: le meneur dort : il ne peut rien faire, les tours passent seuls (press wait300, puis relance)"
    if not 1 <= who <= max(1, len(team)):
        return f"use: l'équipe a {len(team)} membre(s) : use k 1..{len(team)}"
    if not ready(g):
        said = r.message()
        return ("use: un message s'est ouvert : « " + " / ".join(said) + " » (text), puis relance" if said else
                "use: le jeu n'attend pas de commande (le meneur dort ou ne peut pas agir) : regarde l'image, puis relance")
    what = bag[k - 1][0]
    undone = f"use: le curseur n'a pas pu être mis sur {{}} (menus refermés, rien n'a été fait) : passe par le menu à la main"
    if not open_menu(g):
        return "use: le menu ne s'est pas ouvert (rien n'a été fait) : regarde l'image, puis relance"
    if not cursor_to(g, r.MENU_CURSOR, 1):
        close_menus(g, 1)
        return undone.format("les objets")
    tap(g, ["a"], 30)                    # the items list
    if r.ITEM_CURSOR:
        there = cursor_to(g, r.ITEM_CURSOR, k - 1)
    else:
        at = arrow_row(g)
        for _ in range(abs(k - 1 - at) if at is not None else 0):
            tap(g, ["down" if at < k - 1 else "up"], 8)
        there = at is not None and arrow_row(g) == k - 1
    if not there:
        close_menus(g, 2)
        return undone.format(what)
    tap(g, ["a"], 30)                    # the item's own menu: its first entry is what it is for
    tap(g, ["a"], 14)
    d = r.dungeon()
    if d and r.u(d + r.D_IDLE, 1) == 1 and not r.message():
        # no turn has started: the game asks for whom (the leader first)
        if who > 1 and not cursor_to(g, r.WHO_CURSOR, who - 1):
            close_menus(g, 4)
            return undone.format(team[who - 1]["name"])
        tap(g, ["a"], 14)
    g.tick(12)
    ready(g, 900)
    d2 = r.dungeon()
    if not d2:
        return f"use: {what}, puis le donjon a été quitté"
    after, now = r.bag(), [m for m in r.monsters(d2) if m["team"]]
    gone = list(bag)
    for it in after:
        if it in gone:
            gone.remove(it)
    res = "use: " + (f"{', '.join(n for n, _ in gone)} utilisé" if gone else
                     f"{what} : le sac n'a pas changé (objet pas utilisé ? regarde l'image ; un menu est peut-être resté ouvert : B)")
    for a, b in zip(team, now):
        bits = [f"PV {a['hp']} → {b['hp']}" if a["hp"] != b["hp"] else "",
                f"faim {a['belly']} → {b['belly']}" if a["belly"] != b["belly"] else ""]
        if any(bits):
            res += f" ; {b['name']} : " + ", ".join(x for x in bits if x)
    said = r.message()
    return res + (f" ; message à l'écran : « {' / '.join(said)} » (text)" if said else "")


KB_WAYS = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}


def kb_path(page, cur, want):
    """Sky's name keyboard: the fewest presses from the page `page` with the cursor on the key `cur` (column * 6 +
    row) to `want` (page, key): the arrows (round each row and each column, skipping the keys a page lacks: the
    commands column has no row 0, the À page's rows 3 and 6 are short), "select" (the other page, the cursor on its
    name in the commands column) and "a" on the commands ABC / À (that page, the cursor stays); None when none."""
    keys = [set(range(1, 6)) | {6 * c + r for r, row in enumerate(rows) for c in range(1, len(row) + 1)}
            for rows in SkyReader.KB_PAGES]

    def moves(pg, k):
        for way, (dc, dr) in KB_WAYS.items():
            c, r = divmod(k, 6)
            for _ in range(14):
                c, r = (c + dc) % 14, (r + dr) % 6
                if 6 * c + r in keys[pg]:
                    break
            yield way, (pg, 6 * c + r)
        yield "select", (1 - pg, 2 - pg)
        if k in (1, 2) and k - 1 != pg:
            yield "a", (k - 1, k)

    seen, todo = {(page, cur): []}, [(page, cur)]
    for at in todo:   # (breadth first: the list grows while it is walked)
        if at == want:
            return seen[at]
        for way, nxt in moves(*at):
            if nxt not in seen:
                seen[nxt] = seen[at] + [way]
                todo.append(nxt)
    return None


def kb_press(g, keys, took):
    """Presses `keys` on the name keyboard (the first held a little before the others) until took() says the game
    took them: up to three times, each given 24 frames to show it; True when it did."""
    for _ in range(3):
        g.emu.press(keys[0])
        if len(keys) > 1:
            g.tick(2)
            for k in keys[1:]:
                g.emu.press(k)
        g.tick(4)
        for k in keys:
            g.emu.release(k)
        for _ in range(12):
            g.tick(2)
            if took():
                g.tick(2)
                return True
    return False


def type_name(g, text, add=False, fin=False):
    """Sky: types `text` on the name keyboard on screen. What the name written already starts with in common is
    kept, the rest erased ("b" from the end, the typing place first put at the end with "r+right"); then each sign:
    the fewest presses to its key (kb_path) and "a". `add`: the text goes after the name written. `fin`: "start"
    (FIN) and "a" validate it. Every press is checked in the keyboard's work (pressed again when lost; the way
    computed again from where the cursor is)."""
    r = g.r
    if isinstance(r, RedReader) or not hasattr(r, "kb_work"):
        return "type: seulement dans Explorateurs du Ciel (DS) : ici, le nom se tape avec press"
    if not r.keyboard_open():
        return ("type: aucun clavier de saisie de nom à l'écran (rien n'a été tapé) : il s'ouvre quand le jeu demande "
                "un nom")
    _, _, _, most, _, name = r.kb_work()
    where = {}   # sign -> (page, key, byte)
    for pg, rows in enumerate(r.KB_PAGES):
        for row, signs in enumerate(rows):
            for col, b in enumerate(signs, 1):
                where.setdefault(r.signs(bytes([b])), (pg, 6 * col + row, b))
    bad = sorted({ch for ch in text if ch not in where})
    if bad:
        return ("type: pas sur le clavier : " + " ".join(f"« {ch} »" for ch in bad) + " (rien n'a été tapé) ; il a "
                "a..z, A..Z, 0..9, : + - , . ¡ ! ¿ ? ‘ ’ “ ” ♂ ♀ et l'espace (page ABC), les lettres accentuées "
                + "".join(r.signs(row) for row in r.KB_PAGES[1]) + " (page À)"
                + (" ; l'apostrophe du clavier est ’, les guillemets “ ”" if "'" in bad or '"' in bad else ""))
    want = (name if add else b"") + bytes(where[ch][2] for ch in text)
    if fin and not want:
        return "type: --fin avec un nom vide : le jeu ne le valide pas (FIN laisse le clavier ouvert ; rien n'a été tapé)"
    if len(want) > most:
        return (f"type: « {r.signs(want)} » fait {len(want)} signes, ce clavier en prend {most} au plus (rien n'a été "
                "tapé)")
    keep = 0
    while keep < min(len(name), len(want)) and name[keep] == want[keep]:
        keep += 1
    count = {"keys": 0, "erased": 0}

    def press(keys, took):
        count["keys"] += 1
        return kb_press(g, keys, took)

    def stop(why):
        kb = r.kb_work()
        now = f"« {r.signs(kb[5])} »" if kb and kb[5] else "vide"
        return (f"type: arrêté, {why} (nom en cours {now}, {count['keys']} touche(s) pressée(s)) : regarde l'image "
                "et l'état du clavier (state)")

    def field(k):   # (the work's field k now; None while it does not hold together)
        kb = r.kb_work()
        return kb[k] if kb else None

    if len(name) > keep or len(want) > keep:   # the typing place to the end of the name
        for _ in range(most + 1):
            kb = r.kb_work()
            # (a full name keeps the place on its last letter: "b" there erases the last one too)
            if kb[4] >= min(len(kb[5]), most - 1):
                break
            if not press(["r", "right"], lambda at=kb[4]: field(4) not in (None, at)):
                return stop("la place de saisie ne va pas au bout du nom (r+right)")
    for _ in range(most + 1):   # erase what does not stay
        kb = r.kb_work()
        if not kb or not r.keyboard_open():
            return stop("le clavier s'est fermé")
        if len(kb[5]) <= keep:
            break
        if not press(["b"], lambda was=kb[5]: field(5) not in (None, was)):
            return stop("« b » n'efface pas")
        count["erased"] += 1
    if field(5) != want[:keep]:
        return stop("le nom effacé n'est pas celui attendu")
    for i in range(keep, len(want)):
        pg, key, _ = next(v for v in where.values() if v[2] == want[i])
        sign = r.signs(want[i:i + 1])
        for _ in range(40):
            kb = r.kb_work()
            if not kb or not r.keyboard_open():
                return stop("le clavier s'est fermé")
            if (kb[1], kb[2]) == (pg, key):
                break
            way = kb_path(kb[1], kb[2], (pg, key))
            if not way:
                return stop(f"aucun chemin vers « {sign} »")
            if not press([way[0]], lambda was=(kb[1], kb[2]): r.kb_work() is not None and r.kb_work()[1:3] != was):
                return stop(f"le curseur ne bouge pas vers « {sign} » ({way[0]})")
        else:
            return stop(f"le curseur n'arrive pas sur « {sign} »")
        if not press(["a"], lambda was=kb[5]: field(5) not in (None, was)):
            return stop(f"« a » n'a pas tapé « {sign} »")
        if field(5) != want[:i + 1]:
            return stop(f"« {sign} » tapé, mais le nom n'est pas celui attendu")
    kb = r.kb_work()
    typed = f"« {r.signs(kb[5])} »" if kb[5] else "vide"

    def res():
        return (f"type: nom {typed} ({len(kb[5])} lettre(s) sur {most} au plus ; {count['erased']} effacée(s), "
                f"{len(want) - keep} tapée(s), {count['keys']} touche(s) pressée(s))")
    if not fin:
        return res() + (" ; pas encore validé : press \"start a\" (FIN) le valide, ou relance avec --fin" if kb[5] else
                        " ; FIN ne valide pas un nom vide : tape un nom (./g type \"Nom\")")
    if kb[2] != 5 and not press(["start"], lambda: field(2) == 5):
        return res() + " ; « start » n'a pas mis le curseur sur FIN (pas validé) : regarde l'image"
    count["keys"] += 1
    tap(g, ["a"], 2)   # (once: a second "a" would answer the question that follows)
    for _ in range(60):
        if not r.keyboard_open():
            break
        g.tick(2)
    else:
        return res() + " ; « a » sur FIN n'a pas fermé le clavier : regarde l'image"
    for _ in range(60):   # (the game's question on the name comes)
        if r.message() or r.choices():
            break
        g.tick(2)
    said = r.message()
    return (res() + " ; validé (FIN)" + (f" ; message à l'écran : « {' / '.join(said)} »" if said else "")
            + (" ; le jeu pose une question (sous screen:) : réponds avec press" if r.choices() else ""))


def fight(g, n):
    """One attack on the enemy in contact, after turning to it: the plain attack (n = 0: A), or the leader's move
    n (1..4) through the menu (menu, its first entry = the moves, the move, its first entry = use it)."""
    r = g.r
    d = r.dungeon()
    if not d:
        return "fight: hors donjon"
    if waiting(g, "fight"):
        return waiting(g, "fight")
    grid, mons, _, _ = r.picture_of(d)
    me = next((m for m in mons if m["leader"]), None)
    if me is None:
        return "fight: meneur introuvable"
    if any(s in r.ASLEEP for s in me["status"].split(", ")):
        return f"fight: {me['name']} dort : il ne peut rien faire, les tours passent seuls (press wait300, puis relance)"
    moves = me["moves"]
    if not 0 <= n <= 4 or n > len(moves):
        return f"fight: {me['name']} a {len(moves)} capacité(s) : fight (attaque de base) ou fight 1..{max(1, len(moves))}"
    if n and moves[n - 1][1] <= 0:
        return f"fight: plus de PP pour {moves[n - 1][0]}"

    def blocked(m):   # (no blow goes round a wall's corner)
        ax, ay = m["x"] - me["x"], m["y"] - me["y"]
        return bool(ax and ay) and (grid.get((me["x"] + ax, me["y"]), "#") in "# " or grid.get((me["x"], me["y"] + ay), "#") in "# ")

    def dist(m):
        return max(abs(m["x"] - me["x"]), abs(m["y"] - me["y"]))

    def in_line(m, most):
        """`m` is straight ahead in one of the eight ways, at most `most` tiles, with nothing between."""
        ax, ay = m["x"] - me["x"], m["y"] - me["y"]
        if not 1 <= dist(m) <= most or (ax and ay and abs(ax) != abs(ay)):
            return False
        sx, sy = (ax > 0) - (ax < 0), (ay > 0) - (ay < 0)
        between = [(me["x"] + sx * k, me["y"] + sy * k) for k in range(1, dist(m))]
        return all(grid.get(t, "#") not in "# " and not any((o["x"], o["y"]) == t for o in mons) for t in between)

    foes = [m for m in mons if not m["team"]]
    target, reach = (r.move_range(me["move_ids"][n - 1]) if n and len(me.get("move_ids", [])) >= n else None) or (0, 0)
    foe = way = None
    if not (target in (1, 3, 6) or reach in (3, 6, 7)):   # (the user, the team, the room, the floor: no aim)
        most = {4: 2, 9: 2, 5: 10}.get(reach, 1)
        corners = reach in (1, 4, 8, 9)
        ok = [m for m in foes if (dist(m) == 1 if reach == 2 else in_line(m, most))]
        if not ok:
            return ("fight: aucun ennemi au contact : approche-toi (goto x y s'arrête devant lui)" if most == 1 else
                    f"fight: aucun ennemi en ligne droite à {most} cases ou moins, sans rien entre : approche-toi")
        foe = min(ok, key=lambda m: (not corners and dist(m) == 1 and blocked(m), dist(m), m["hp"]))
        if not corners and dist(foe) == 1 and blocked(foe):
            return f"fight: {foe['name']} est en diagonale derrière un coin de mur : aucun coup ne passe, déplace-toi d'une case"
        sx, sy = (foe["x"] > me["x"]) - (foe["x"] < me["x"]), (foe["y"] > me["y"]) - (foe["y"] < me["y"])
        way = next(w for w, a in WAYS.items() if a == (sx, sy))
    before = {(m["x"], m["y"], m["name"]): m["hp"] for m in mons}
    if not ready(g):
        said = r.message()
        return ("fight: un message s'est ouvert : « " + " / ".join(said) + " » (text), puis relance" if said else
                "fight: le jeu n'attend pas de commande (le meneur dort ou ne peut pas agir, les tours passent seuls) : "
                "regarde l'image, puis relance")
    if way and r.TURN_KEY:
        g.emu.press(r.TURN_KEY)
        g.tick(4)
        tap(g, way.split("+"), 8)
        g.emu.release(r.TURN_KEY)
        g.tick(8)
    elif way:
        tap(g, way.split("+"), 14)
    if n == 0:
        what = "attaque de base"
        for _ in range(3):   # (asked again while no turn starts: the key was lost)
            tap(g, ["a"], 12)
            d2 = r.dungeon()
            if not d2 or r.u(d2 + r.D_IDLE, 1) != 1 or r.message():
                break
            g.tick(20)
    else:
        what = moves[n - 1][0]
        if not open_menu(g):
            return "fight: le menu ne s'est pas ouvert (rien n'a été fait) : regarde l'image, puis relance"
        if not cursor_to(g, r.MENU_CURSOR, 0):   # (the menu too opens where it was left)
            close_menus(g, 1)
            return "fight: le menu n'a pas pu être remis sur les capacités (refermé, rien n'a été fait) : passe par le menu à la main"
        tap(g, ["a"], 24)                # the menu's first entry: the leader's moves
        at = r.u(r.MOVE_CURSOR, 1)       # (the list opens where it was left, not on its first move)
        for _ in range(abs(n - 1 - at) if at < len(moves) else 0):
            tap(g, ["down" if at < n - 1 else "up"], 8)
        if r.u(r.MOVE_CURSOR, 1) != n - 1:
            close_menus(g, 2)
            return f"fight: le curseur n'a pas pu être mis sur {what} (menus refermés, rien n'a été fait) : passe par le menu à la main"
        tap(g, ["a"], 24)                # the move's own menu: its first entry uses it
        tap(g, ["a"], 10)
    g.tick(12)
    ready(g, 900)   # the turn plays (the blow, then the others), or a box opens
    d2 = r.dungeon()
    if not d2:
        return f"fight: {what}, puis le donjon a été quitté"
    after = r.monsters(d2)
    mine = next((m for m in after if m["leader"]), me)
    if foe:
        # (the same monster: its entity, and its species: a slot freed by a K.O. may be used again)
        now = next((m for m in after if m["entity"] == foe["entity"] and m["name"] == foe["name"]), None)
        same = now if now and (now["x"], now["y"]) == (foe["x"], foe["y"]) else None
        moved = now if now and not same else None
        res = f"fight: {what} sur {foe['name']} ({way}" + (f", à {dist(foe)} cases" if dist(foe) > 1 else "") + ") : " + (
            f"PV adverses {foe['hp']} → {same['hp']}" + (" (raté ou sans effet)" if same["hp"] == foe["hp"] else "") if same
            else f"il a bougé en ({moved['x']},{moved['y']}), PV {foe['hp']} → {moved['hp']}" if moved
            else f"{foe['name']} n'est plus là (K.O.)")
    else:
        hit = [f"{m['name']} {before[k]} → {m['hp']}" for m in after for k in [(m["x"], m["y"], m["name"])]
               if not m["leader"] and k in before and m["hp"] != before[k]]
        res = (f"fight: {what} (" + {3: "toute la pièce", 6: "tout l'étage", 7: "sur soi"}.get(reach, "sur l'équipe") + ") : "
               + ("PV qui changent : " + ", ".join(hit) if hit else "aucun PV n'a changé (effet sur les stats ou raté : regarde l'image)"))
    if mine["hp"] != me["hp"]:
        res += f", mes PV {me['hp']} → {mine['hp']}"
    if n and len(mine["moves"]) >= n and mine["moves"][n - 1][1] >= moves[n - 1][1]:
        res += f" ; les PP de {what} n'ont pas baissé : la capacité n'est peut-être pas partie, regarde l'image"
    said = r.message()
    return res + (f" ; message à l'écran : « {' / '.join(said)} » (text)" if said else "")


def map_view(g):
    r = g.r
    d = r.dungeon()
    if not d:
        return ground_map(g) if hasattr(r, "place") else "map: hors donjon : lis l'image"
    grid, mons, items, me = r.picture_of(d)
    useful = [p for p, c in grid.items() if c not in "# "]
    x0, x1 = max(0, min(p[0] for p in useful) - 1), min(W - 1, max(p[0] for p in useful) + 1)
    y0, y1 = max(0, min(p[1] for p in useful) - 1), min(H - 1, max(p[1] for p in useful) + 1)
    lines = ["    " + "".join(str(x // 10 % 10) if x % 10 == 0 else " " for x in range(x0, x1 + 1)),
             "    " + "".join(str(x % 10) for x in range(x0, x1 + 1))]
    lines += [f"{y:3d} " + "".join(grid[(x, y)] for x in range(x0, x1 + 1)) for y in range(y0, y1 + 1)]
    lines.append("@ = meneur, A = allié, E = ennemi, o = objet, ^ = piège vu, > = escalier, ~ = eau ou lave, # = mur")
    return "\n".join(lines)


def run(g, op, cmd):
    if hasattr(g.r, "language"):
        g.r.language()   # (the names a command answers with: the game's language, as in `state`)
    if op == "walk":
        return walk(g, int(cmd.get("dx", 0)), int(cmd.get("dy", 0)))
    if op == "goto":
        return goto(g, int(cmd["dx"]), int(cmd["dy"]))
    if op == "map":
        return map_view(g)
    if op == "text":
        return text(g)
    if op == "fight":
        return fight(g, int(cmd.get("n", 0) or 0))
    if op == "use":
        return use(g, int(cmd.get("n", 0) or 0), int(cmd.get("who", 1) or 1))
    if op == "type":   # (Sky: the name keyboard)
        return type_name(g, str(cmd.get("text") or ""), bool(cmd.get("add")), bool(cmd.get("fin")))
    return f"{op}: pas disponible dans ce jeu : utilise press et lis l'image"

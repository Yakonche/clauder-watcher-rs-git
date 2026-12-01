"""Mystery Dungeon (ram_pmd): Red Rescue Team's reader, part 1 of ram_pmd.RedReader: its addresses, the options,
the message box and the ROM's strings, the places outside a dungeon and their exits, and the dungeon found by its
shape."""
import re
import struct
import time
from collections import deque

import numpy as np

import games
from pmd_common import STEP, H, W, rom_names
from pmd_layouts import (
    RED_DUNGEON,
    RED_ENTITY,
    RED_GROUND_EVENT,
    RED_GROUND_LIVE,
    RED_GROUND_OBJECT,
    RED_ITEM,
    RED_MENU_ITEM,
    RED_MONSTER,
    RED_MOVE,
    RED_MOVE_DATA,
    RED_SCRIPT_COMMAND,
    RED_TEAM_INVENTORY,
    RED_TILE,
)
from ram4 import OPTION_WORDS, BlindReader, option_item


class RedCoreMixin:
    BASE, LEN = 0x02000000, 0x40000
    # the dungeon (pmd-red's Dungeon, RED_DUNGEON; its block of the heap is D_SIZE bytes) and its fields: its
    # number and floor, the tiles' pointers to its own tiles (TILE bytes each), the entities' tables
    D_ID, D_FLOOR, D_TILES, D_TILE_DATA = (RED_DUNGEON.offset(f) for f in ("id", "floor", "tile_pointers", "tiles"))
    TILE = RED_TILE.size
    D_MONSTERS, D_ITEMS, D_TRAPS = (RED_DUNGEON.offset(f) for f in ("active_pokemon", "items", "traps"))
    D_SIZE = 0x1D000
    # the structures (pmd_layouts): an entity, a Pokémon's data (EntityInfo), an item, a move; its most HP
    ENTITY, MONSTER, ITEM, MOVE = RED_ENTITY, RED_MONSTER, RED_ITEM, RED_MOVE
    E_DATA = RED_ENTITY.offset("info")
    MAX_HP = ("max_hp_stat",)
    SPECIES = 424
    OUTSIDE = "GBA : hors donjon, lecture à l'image"
    MENU_KEY, TURN_KEY = "b", None  # (no key to turn: a direction towards a monster in contact only turns)
    # a monster's status, as in pret/pmd-red: one byte per family (then its turns left). Seen: sleep = 1 with 4
    # turns for a leader put to sleep; the burn family is the next one there, taken from the same source
    M_STATUS = (("sleep", {1: "endormi", 2: "insomniaque", 3: "endormi (cauchemar)", 4: "bâille (va s'endormir)", 5: "endormi (sieste)"}),
                ("burn", {1: "brûlé", 2: "empoisonné", 3: "gravement empoisonné", 4: "paralysé"}))
    ASLEEP = ("endormi", "endormi (cauchemar)", "endormi (sieste)")
    D_IDLE = RED_DUNGEON.offset("no_action_in_progress")
    MOVE_CURSOR = 0x02030EB0        # (European ROM) one byte for the cursor of whatever menu is open
    MENU_CURSOR, WHO_CURSOR, ITEM_CURSOR, ITEM_ROWS = 0x02030EB0, 0x02030EB0, 0x02030EB0, 8
    MENU_EDGE = (10, 22, 74)
    # (European ROM) the team's inventory, pmd-red's TeamInventory (RED_TEAM_INVENTORY) at INVENTORY: 20 items, the
    # storage, the shops, then the money (seen on screen: 26 after the first Poké picked up; the bag itself was empty
    # in every state at hand: not checked)
    INVENTORY = 0x0203AA20
    BAG, BAG_SLOTS, BAG_ITEM = INVENTORY + RED_TEAM_INVENTORY.offset("team_items"), 20, RED_ITEM.size
    MONEY = INVENTORY + RED_TEAM_INVENTORY.offset("team_money")
    # (2026-11-19) after the bag: the storage, a u16 count per item id (Kangaskhan's: Oran Berry 55 at +0x6E), and after
    # the money the savings at Felicity Bank (232 after a deposit of 232, the bank's "Savings:"); the team's name after.
    # The Kecleons' goods and wares (bulk items: id, number): (address, count)
    STORAGE = INVENTORY + RED_TEAM_INVENTORY.offset("team_storage")
    SAVINGS = INVENTORY + RED_TEAM_INVENTORY.offset("team_savings")
    GOODS = (INVENTORY + RED_TEAM_INVENTORY.offset("kecleon_shop_items"), 8)
    WARES = (INVENTORY + RED_TEAM_INVENTORY.offset("kecleon_ware_items"), 4)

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
    # pointer to its items at Q_ITEMS (RED_MENU_ITEM each: text, action, string id; a null text ends them) and its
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

    @staticmethod
    def q_string_list(rom, p):
        """One language's strings for string_id: the ROM's records at `p` (a u16 length in half-words, then the
        text), up to the first of length 0 (at most 20000)."""
        got = []
        while 0 <= p < len(rom) - 2 and len(got) < 20000:
            n = struct.unpack_from("<H", rom, p)[0]
            if not n:
                break
            got.append(rom[p + 2:p + 2 * n].split(b"\0")[0])
            p += 2 * n
        return got

    def load_q_strings(self):
        """string_id's lists, read once from the ROM: q_strings = {language number: its strings}."""
        self.q_strings = {}
        try:
            rom = games.rom_path(self.name).read_bytes()
            for k, p in enumerate(struct.unpack_from("<5I", rom, self.Q_STRINGS - 0x08000000)):
                self.q_strings[k] = self.q_string_list(rom, p - 0x08000000)
        except (OSError, struct.error):
            pass

    def string_id(self, sid):
        if sid & 0x8000:
            return self.c_string(self.u(self.Q_RAM_IDS + 4 * (sid & 0x7FFF)))
        lang = self.u(self.Q_LANG)
        if self.q_strings is None:   # (each language's list, read once from the ROM)
            self.load_q_strings()
        got =self.q_strings.get(lang) or []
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
            a = items + RED_MENU_ITEM.size * k
            if 0x08000000 <= a < 0x0A000000:   # (the items of a fixed question are in the ROM)
                it = RED_MENU_ITEM.read(self.rom_read(a, RED_MENU_ITEM.size))
                text, sid = it["text"], it["string_id"]
            else:
                text, sid = (self.struct_field(RED_MENU_ITEM, a, f) for f in ("text", "string_id"))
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

    # a move's target and range: pret/pmd-red's MoveDataEntry (RED_MOVE_DATA; targeting_flags: the same target /
    # range nibbles as Sky's), the table found by the known base PP of three moves (Tackle 154: 22, Growl 217: 20,
    # Scratch 260: 22) and plausible fields (base PP, target, type, hits) in the next ones
    def load_red_moves(self, size):
        """move_range's table, read once: moves_data = (the ROM's 420 RED_MOVE_DATA (`size` bytes each) from move 0,
        0); (b"", 0) when not found."""
        self.moves_data = (b"", 0)
        try:
            rom = games.rom_path(self.name).read_bytes()
            b = np.frombuffer(rom, np.uint8)
            ok = None
            for m, pp in ((154, 22), (217, 20), (260, 22)):
                o = size * m + RED_MOVE_DATA.offset("base_pp")
                hit = np.zeros(len(b), bool)
                hit[:len(b) - o] = b[o:] == pp
                ok = hit if ok is None else ok & hit
            for c in np.flatnonzero(ok).tolist():
                good = sum(1 for k in range(1, 60) if c + size * (k + 1) <= len(rom)
                           for e in [RED_MOVE_DATA.read(rom, c + size * k)]
                           if 1 <= e["base_pp"] <= 40 and e["targeting_flags"] & 15 <= 6
                           and e["type"] <= 18 and 1 <= e["hits"] <= 5)
                if good >= 50:
                    self.moves_data = (rom[c:c + size * 420], 0)
                    break
        except (OSError, ValueError, struct.error):
            pass

    def move_range(self, mid):
        size = RED_MOVE_DATA.size
        if self.moves_data is None:
            self.load_red_moves(size)
        data, _ = self.moves_data
        at = size * mid
        if not data or mid <= 0 or at + size > len(data):
            return None
        v = RED_MOVE_DATA.get(data, "targeting_flags", at)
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
    # LIVES, OBJECTS: (the pointer, how many, the structure: pmd-red's GroundLives / GroundObject)
    GM_PTR, GM_GRID, GM_SIZE, GRID_AT, GRID_ROW = 0x03001B70, 0x544, 0x498, 0x405, 256
    LIVES, OBJECTS = (0x03001B84, 24, RED_GROUND_LIVE), (0x03001B88, 16, RED_GROUND_OBJECT)

    def io(self, a, size=4):
        """The word at `a` wherever the core maps it (the IWRAM too); 0 when not mapped."""
        try:
            return int.from_bytes(self.emu.read(a, size), "little")
        except ValueError:
            return 0

    def boxes(self, table):
        """[(flags, (x0, y0, x1, y1) in 1/256 pixels, its kind: the word 0x24 bytes before the box)] of a table's
        actors in use."""
        ptr, n, lay = table
        base = self.io(ptr)
        if not self.ok(base) or base + n * lay.size > self.BASE + self.LEN:
            return []
        raw, out = self.ram()[base - self.BASE:base - self.BASE + n * lay.size].tobytes(), []
        for e in range(0, n * lay.size, lay.size):
            a = lay.read(raw, e)
            box = tuple(a["box"])
            if a["id"] != -1 and box[0] < box[2] and box[1] < box[3]:
                out.append((a["flags"], box, a["kind"]))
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

    # the ground's events (2026-11-19, European ROM, as pret/pmd-red's ground_event.c): 32 GroundEvent
    # (RED_GROUND_EVENT) from the pointer at EVENTS (IWRAM, after the lives' and the objects'), free when its id is
    # -1; its flags (0x40: run when the player's box walks into the event's box: the exits; 0x20 alone: A in front of
    # it, the straw's save question), its box x0 y0 x1 y1 (1/256 pixels), its script (ROM). The European ROM's script
    # commands (RED_SCRIPT_COMMAND) are 0x18 bytes (op u8, a byte, s16, s32 arg1, s32 arg2, a pointer...): op 0x01 takes the player to the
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
            size = RED_SCRIPT_COMMAND.size
            raw = self.rom_read(script, size * 80) if 0x08000000 <= script < 0x0A000000 else b""
            for c in range(len(raw) // size):
                cmd = RED_SCRIPT_COMMAND.read(raw, size * c)
                op, arg = cmd["op"], cmd["arg1"]
                if op == 0x01 and arg not in levels:
                    levels.append(arg)
                travel, dungeons, scene = travel or op == 0x03, dungeons or op == 0x04, scene or op == 0x1D
                if op in self.EV_ENDS and (size * (c + 1) >= len(raw)
                                           or RED_SCRIPT_COMMAND.get(raw, "op", size * (c + 1)) != self.EV_LABEL):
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
        size = RED_GROUND_EVENT.size
        raw = self.ram()[base - self.BASE:base - self.BASE + size * 32].tobytes()
        for k in range(32):
            ev = RED_GROUND_EVENT.read(raw, size * k)
            x0, y0, x1, y1 = ev["box"]
            if ev["id"] != -1 and ev["flags"] & 0x40 and x0 < x1 and y0 < y1:
                to = self.event_goes(ev["script"])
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

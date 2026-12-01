"""Mystery Dungeon (ram_pmd): Explorers of Sky's reader, the body of ram_pmd.SkyReader (which Red Rescue Team's
reader builds on)."""
import re
import struct
import time

import numpy as np

import games
import lang
import rom4
from pmd_common import (
    D_FLOOR,
    D_ID,
    D_TABLE,
    D_TILES,
    DUNGEON_PTR,
    T_ITEMS,
    T_MONSTERS,
    T_TRAPS,
    TEXTS,
    H,
    W,
    str_names,
)
from pmd_layouts import (
    SCRIPT_VAR,
    SKY_BULK_ITEM,
    SKY_DUNGEON,
    SKY_ENTITY,
    SKY_GAME_STATE,
    SKY_GROUND_MONSTER,
    SKY_ITEM,
    SKY_ITEM_DATA,
    SKY_ITEM_DATA_AT,
    SKY_KEYBOARD,
    SKY_MONSTER,
    SKY_MOVE,
    SKY_MOVE_DATA,
    SKY_SCROLL,
    SKY_WINDOW,
    SKY_WINDOW_CONTENTS,
)
from ram4 import OPTION_WORDS, RAM0, RAM_LEN, option_item


class SkyMixin:
    # where things are: the console's RAM, in the dungeon, in an entity, in a monster's and an item's data
    BASE, LEN = RAM0, RAM_LEN
    D_ID, D_FLOOR, D_TILES = D_ID, D_FLOOR, D_TILES
    D_MONSTERS, D_ITEMS, D_TRAPS = D_TABLE + T_MONSTERS, D_TABLE + T_ITEMS, D_TABLE + T_TRAPS
    # the structures (pmd_layouts): an entity (E_DATA: its pointer to its monster's / item's data), a monster's
    # data, an item, a move; a monster's most HP is the sum of the fields MAX_HP
    ENTITY, MONSTER, ITEM, MOVE = SKY_ENTITY, SKY_MONSTER, SKY_ITEM, SKY_MOVE
    E_DATA = SKY_ENTITY.offset("info")
    MAX_HP = ("max_hp_stat", "max_hp_boost")
    SPECIES = 600   # (then the same species again, female)
    OUTSIDE = "DS : hors donjon, lecture à l'image"
    MENU_KEY, TURN_KEY = "x", "y"   # the dungeon's menu; held with a direction: turn without a step
    # a monster's status (pmdsky-debug: struct statuses in a monster's data): one byte per family (MONSTER's sleep,
    # burn, freeze, cringe, blinker), then its turns left
    M_STATUS = (("sleep", {1: "endormi", 2: "insomniaque", 3: "endormi (cauchemar)", 4: "bâille (va s'endormir)", 5: "endormi (sieste)"}),
                ("burn", {1: "brûlé", 2: "empoisonné", 3: "gravement empoisonné", 4: "paralysé"}),
                ("freeze", {1: "gelé", 2: "immobilisé", 3: "ligote un ennemi", 4: "ligoté", 5: "enraciné", 6: "pétrifié",
                        7: "étreint"}),
                ("cringe", {1: "apeuré", 2: "confus", 3: "en pause", 4: "tétanisé", 5: "provoqué", 6: "sous Encore",
                        7: "amoureux"}),
                ("blinker", {1: "aveuglé", 2: "louche"}))
    ASLEEP = ("endormi", "endormi (cauchemar)", "endormi (sieste)")
    D_IDLE = SKY_DUNGEON.offset("no_action_in_progress")   # 1 while the game waits for the leader's key, 0 while a turn plays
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

    # a move's target and range (pmdsky-debug: struct move_data, SKY_MOVE_DATA; BALANCE/waza_p.bin, the table found
    # by its moves' own ids): its target_range, target in its low 4 bits, range in the next 4
    moves_data = None

    def load_sky_moves(self):
        """move_range's table, read once: moves_data = (BALANCE/waza_p.bin, the offset of move 0 in it); (b"", 0)
        when not found."""
        self.moves_data = (b"", 0)
        try:
            data = rom4.Rom(games.rom_path(self.name)).file("BALANCE/waza_p.bin") or b""
            size = SKY_MOVE_DATA.size
            for s in range(0, len(data) - size * 20, 2):
                if all(SKY_MOVE_DATA.get(data, "id", s + size * k) == k for k in range(1, 20)):
                    self.moves_data = (data, s)
                    break
        except (OSError, ValueError, struct.error):
            pass

    def move_range(self, mid):
        """(target, range) of the move `mid`, None when not known."""
        if self.moves_data is None:
            self.load_sky_moves()
        data, s = self.moves_data
        at = s + SKY_MOVE_DATA.size * mid
        if not data or mid <= 0 or at + SKY_MOVE_DATA.size > len(data):
            return None
        e = SKY_MOVE_DATA.read(data, at)
        if e["id"] != mid:
            return None
        v = e["target_range"]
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

    @staticmethod
    def lang_owner(langs):
        """language's table: a name's bytes -> the languages it counts for (the names only one language has, 5+
        letters)."""
        owner = {}
        for code, names in langs.items():
            others = {n for c, v in langs.items() if c != code for n in v["species"]}
            for n in names["species"]:
                if len(n) >= 5 and n not in others:
                    owner.setdefault(n.encode("cp1252", "replace"), []).append(code)
        return owner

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
            owner = self.lang_owner(langs)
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

    def struct_at(self, lay, a):
        """Every field of the structure `lay` (pmd_layouts) at the address `a`, from one read of the RAM; None when it
        does not lie whole in the RAM."""
        o = a - self.BASE
        if not 0 <= o <= self.LEN - lay.size:
            return None
        return lay.read(self.ram()[o:o + lay.size].tobytes())

    def struct_field(self, lay, a, name):
        """One field of the structure `lay` at the address `a`, read as `u` reads a word: 0 outside the RAM."""
        f = lay.fields[name]
        o = a + f.offset - self.BASE
        if not 0 <= o <= self.LEN - f.size:
            return 0
        return f._replace(offset=0).decode(self.ram()[o:o + f.size].tobytes())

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

    # the team's bag and the money it carries, in a dungeon and outside (European ROM: pmdsky-debug's
    # game_state_values at GAME_STATE, SKY_GAME_STATE): the main team's bag, BAG_SLOTS items (ITEM, as on the floor:
    # in use = bit 0 of its flags), filled from the first one; the money carried (carry_gold's first word)
    GAME_STATE = 0x022A4164
    BAG, BAG_SLOTS, BAG_ITEM = GAME_STATE + SKY_GAME_STATE.offset("bag_items"), 50, SKY_ITEM.size
    MONEY = GAME_STATE + SKY_GAME_STATE.offset("carry_gold")

    def bag(self):
        """[(item, quantity)] of the team's bag ([] when what is there is not a bag)."""
        o, out = self.BAG - self.BASE, []
        raw = self.ram()[o:o + self.BAG_ITEM * self.BAG_SLOTS].tobytes()
        known = len(self.names.get("items") or []) or 1400
        for k in range(self.BAG_SLOTS):
            e = raw[self.BAG_ITEM * k:self.BAG_ITEM * (k + 1)]
            if len(e) < self.BAG_ITEM or not self.ITEM.get(e, "flags") & 1:
                break
            it = self.ITEM.read(e)
            n, q = it["id"], it["quantity"]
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
    # BAG_NAMES ("Inventaire à 1 objet", then "Sac à Trésor"). A variable's descriptor: SCRIPT_VAR
    GAME_MODE, SCRIPT_VARS, SCRIPT_VALUES, BAG_SIZES, BAG_NAMES = 0x020B088C, 0x0209DDF4, 0x022AB9EC, 0x020A2D58, (0x8E1, 0x8E2)

    def script_var(self, v, idx=0):
        d = self.SCRIPT_VARS + SCRIPT_VAR.size * v
        typ, at, bit = (self.struct_field(SCRIPT_VAR, d, f) for f in ("type", "mem_offset", "bitshift"))
        at += self.SCRIPT_VALUES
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
            wins = (self.window_slot(k) for k in range(self.WIN_SLOTS))
            self.msg_at = next((a for a in (w["contents"] + self.TALK_BOX for w in wins
                                            if w["code"] == self.WIN_TALK and w["shown"]) if good(a)), 0)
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
    # (European ROM) the game's windows: WIN_SLOTS slots (SKY_WINDOW) from WIN_LIST: the window's code (0 = a free
    # slot), its place and size in tiles (x, y, w, h), its contents; "shown" is not 0 while it is on screen (a closed
    # one stays in the list). A choice menu (code WIN_MENU: the story's questions, the game's own yes / no windows:
    # saving, a name) keeps at MENU_ITEMS of its contents (SKY_WINDOW_CONTENTS) a pointer to its items (MENU_ITEM
    # bytes each: the text, then the word the game gets back; an empty text ends them), its cursor's row at
    # MENU_ROW. LAST_STRING: the last text the game loaded by its id (a pointer, then its length).
    WIN_LIST, WIN_SLOTS, WIN_SIZE, WIN_MENU = 0x022A921C, 20, SKY_WINDOW.size, 0x0202B8BC
    WIN_TALK, TALK_BOX = 0x0202F77C, 0x78    # a dialogue window's code; its box (msg_box) at its contents + TALK_BOX
    MENU_ITEMS, MENU_ROW = SKY_WINDOW_CONTENTS.offset("menu_items"), SKY_WINDOW_CONTENTS.offset("row")
    MENU_ITEM, LAST_STRING = 0x104, 0x022A6330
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

    def window_slot(self, k):
        """The game's window slot k (SKY_WINDOW's fields); None when the list is not in the RAM (Red)."""
        return self.struct_at(SKY_WINDOW, self.WIN_LIST + self.WIN_SIZE * k)

    def menu(self):
        """The contents of the choice menu on screen, 0 when there is none."""
        for k in range(self.WIN_SLOTS):
            w = self.window_slot(k)
            if w and w["code"] == self.WIN_MENU and w["shown"]:
                c = w["contents"]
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
    # NUMBER points to its value, its most, its least). A list's fields (both kinds; SKY_WINDOW_CONTENTS): the
    # cursor's row on the page, the rows on this page, rows a page, the page, the pages, all its rows. A window's
    # "keys" word is -1 when it takes the keys (-4 under another one).
    WIN_DMENU, WIN_ROWS, WIN_BAG, WIN_NUMBER, NUMBER = 0x0202AEF0, 0x0202CAFC, 0x022BD7B4, 0x02030DDC, 0x020B0774
    ROWS_FN = SKY_WINDOW_CONTENTS.offset("rows_fn")
    # the rows' functions: the bag (sold at Kecleon's, deposited at Kangaskhan's), the storage, and in Kecleon's
    # overlay its goods and its wares (orbs, TMs)
    ROWS_OF = {0x02042A7C: "bag", 0x020435D0: "storage", 0x0238B180: "shop", 0x0238B7CC: "wares"}
    # (European ROM) the town's services: one overlay at a time at OVERLAY_AT (the ROM's table: 15 Duskull's bank, 22
    # Kecleon's shop, 23 Kangaskhan's storage, 24 Chansey's day care); in game_state_values: the storage (1000 item
    # numbers of 2 bytes, then their quantities), Kecleon's goods (16 bulk items: number, quantity, 2 bytes each)
    # and wares (8), the money in the bank (a word)
    OVERLAY_AT = 0x0238AC80
    STORAGE = GAME_STATE + SKY_GAME_STATE.offset("storage_items")
    SHOP = GAME_STATE + SKY_GAME_STATE.offset("kec_shop_1_items")
    WARES = GAME_STATE + SKY_GAME_STATE.offset("kec_shop_2_items")
    SAVINGS = GAME_STATE + SKY_GAME_STATE.offset("bank_gold")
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
    SCROLL, BAG_TITLE = 0x0202E9FC, 0x8E0
    TITLE_AT, DRAW_FN = SKY_WINDOW_CONTENTS.offset("title"), SKY_WINDOW_CONTENTS.offset("draw_fn")
    # (European ROM) the moves list's state: MOVES_STATE + 2 its cursor's row (MOVE_CURSOR), + 8 a pointer to a block
    # whose word +0x4C points to the member shown: its name at +0 (with colours), its moves at +0x2A (4 x 8 bytes: in
    # use = bit 0 of the first byte, the move's number at +4, its PP at +6), in a dungeon and in town alike. The team
    # list (WIN_TEAM: Electivire's "Qui a besoin de mes services?", titled [now_team]) has a list's fields; its rows
    # are the active team: ROSTER, four s16, the members' numbers in the members' table (-1 none; the hero is 0, the
    # partner 1, 2..4 are kept for others, recruits and hatched eggs from 5 on) and TEAM_TABLE (pmdsky-debug's
    # ground_monster each, SKY_GROUND_MONSTER: the species, the name, 10 bytes); the list shows each one's national
    # number and name. TEAM_NAME: the
    # team's name (10 bytes, cp1252). (The active team's own copies, 0x68 bytes each from 0x022B5A8C: member number
    # +8, slot +0xA, species +0xC, name +0x5E, are not what the list shows.)
    MOVES_STATE, WIN_TEAM, TEAM_TABLE, ROSTER, TEAM_NAME = 0x020B0798, 0x02031530, 0x022AC720, 0x022B5F76, 0x022AC258
    # (European ROM) Chansey's day care keeps one egg (game_state_values, after the bag: the game's 0x02010824 /
    # 0x02010884): its species egg_species at EGG (0: none), the days left egg_hatch_timer (a mission's egg gets 6 + a random
    # 0..3, one less each day; her "Voir Œuf" hatches it at 0, else "Pas encore..."). The bag's dungeon list "Au sol"
    # (WIN_BAG, title FLOOR_TITLE) holds the item under the leader. The name keyboard: a WIN_TEXT window at KEYBOARD
    # (x 1, y 12, 30 x 10 tiles: the letters; its other windows, the name and the help, are WIN_TEXT too)
    EGG, FLOOR_TITLE, WIN_TEXT, KEYBOARD = GAME_STATE + SKY_GAME_STATE.offset("egg_species"), 0x8E3, 0x0202FD50, 0x0A1E0C01
    # (European ROM) the keyboard's work (SKY_KEYBOARD): the word KB_WORK points to it from the keyboard on (to the
    # name's question after it): "ins" the mode (0 ECR: a letter replaces the one at the typing place, 1 INS: it goes
    # in before it), "page" (0 ABC, 1 À: the accented letters; "select" switches), "key" the cursor's key (column * 6 +
    # row; column 0 the commands on rows 1..5: ABC, À, ECR / INS, EFF, FIN; columns 1..13 the keys, KB_PAGES, in the
    # game's bytes), "most" the most letters (10), "at" the typing place in the name (0 .. its length; R + left /
    # right), "name_ptr" a pointer to the name at KB_NAME (ended by a 0). The arrows go round each row and column and
    # skip the keys missing at the ends of the À page's rows; "b" erases the letter at the typing place (the last one
    # at the end); the tenth letter sends the cursor to FIN.
    KB_WORK, KB_NAME = 0x020B070C, SKY_KEYBOARD.offset("name")
    KB_PAGES = ((b"abcdefghijklm", b"nopqrstuvwxyz", b"ABCDEFGHIJKLM", b"NOPQRSTUVWXYZ", b"1234567890:+-",
                 b",.\xa1!\xbf?\x91\x92\x93\x94\xbd\xbe "),
                (bytes(range(0xE0, 0xED)), b"\xed\xee\xef\xf0\xf1\xf2\xf3\xf4\xf5\xf6\xf8\x9c\x9a",
                 b"\xfe\xf9\xfa\xfb\xfc\xfd\xff\x9e", bytes(range(0xC0, 0xCD)),
                 b"\xcd\xce\xcf\xd0\xd1\xd2\xd3\xd4\xd5\xd6\xd8\x8c\x8a", b"\xde\xd9\xda\xdb\xdc\xdd\x9f\x8e\xdf\x85"))
    TILE_INFO_FN, TILE_INFO_TEXTS, TILE_INFO_WORK, MOVES_FN = 0x02383E48, 0x0238AA44, 0x0238AEC4, 0x020404A4
    texts = None

    def load_sky_texts(self):
        """game_text's tables, read once: texts = {language: (its MESSAGE/text_*.str, its offsets)}."""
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

    def game_text(self, sid, args=0):
        """The game's text number `sid` in the language played, on one line (its pages, [C], joined by " | "),
        colours and places left out, [item:k] / [move:k] / [stringk] filled from the game's arguments at `args`
        (else "…", as other names and numbers), [gadget_bag] the bag's name; "" when not known."""
        if self.texts is None:
            self.load_sky_texts()
        en =((self.names.get("langs") or {}).get("en") or {}).get("species")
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
        if code == self.SCROLL:   # (SKY_SCROLL: the title's and the text's ids, each followed by its arguments)
            return (self.game_text(self.struct_field(SKY_SCROLL, c, "title"), c + SKY_SCROLL.offset("title_args")),
                    self.game_text(self.struct_field(SKY_SCROLL, c, "text"), c + SKY_SCROLL.offset("text_args")))
        if code == self.WIN_NUMBER and self.u(c + self.DRAW_FN) == self.TILE_INFO_FN:
            work = self.u(self.TILE_INFO_WORK)
            kind = self.u(work + 0x14) if self.ok(work) else 99
            if kind < 4:
                return self.list_title(c), self.game_text(self.u(self.TILE_INFO_TEXTS + 4 * kind, 2))
        return None

    def moves_of(self, c):
        """The moves list (contents at `c`): (its page, its pages: 0 when none, the member shown {"name", "moves"
        [(name, PP)]} or None, the cursor's row)."""
        page, pages = (self.struct_field(SKY_WINDOW_CONTENTS, c, f) for f in ("page", "pages"))
        if not 0 <= page < pages <= 8:
            page, pages = 0, 0   # (in town: other fields)
        m, work = None, self.u(self.MOVES_STATE + 8)
        block = self.u(work + 0x4C) if self.ok(work) else 0
        if self.ok(block):
            name = self.signs(self.ram()[block - self.BASE:block - self.BASE + 40].tobytes().split(b"\0")[0])
            name = re.sub(r"\[[^\]\n]{0,24}\]", "", name).strip()
            moves = [(self.move(mv["id"]), mv["pp"]) for mv in (self.struct_at(SKY_MOVE, block + 0x2A + SKY_MOVE.size * k)
                                                                 for k in range(4)) if mv["flags"] & 1]
            if name and moves and all(32 <= ord(ch) and ch != "\ufffd" for ch in name):
                m = {"name": name, "moves": moves}
        return page, pages, m, self.u(self.MOVE_CURSOR, 2)

    def is_moves(self, w):
        return w[2] == self.WIN_NUMBER and self.u(w[3] + self.DRAW_FN) == self.MOVES_FN

    def member_name(self, k):
        """The name of the team's member k of the members' table ("" when not read)."""
        a = self.TEAM_TABLE + SKY_GROUND_MONSTER.size * k + SKY_GROUND_MONSTER.offset("name")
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

    def load_ovl_heads(self):
        """overlay's table, read once: ovl_heads = {overlay number: its first bytes} for the ROM's overlays loaded at
        OVERLAY_AT."""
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

    def overlay(self):
        """The number of the overlay loaded at OVERLAY_AT (the one of the ROM's table whose first bytes are there); 0
        when none is known."""
        if self.ovl_heads is None:
            self.load_ovl_heads()
        o =self.OVERLAY_AT - self.BASE
        now = self.ram()[o:o + 0x40].tobytes()
        return next((oid for oid, head in self.ovl_heads.items() if head and now.startswith(head)), 0)

    def item_data(self, n):
        """(buy price, sell price, category) of the item n (BALANCE/item_p.bin: a header, then SKY_ITEM_DATA an
        item: the two prices, the category, ..., its number); None when not known."""
        if self.items_data is None:
            self.items_data = b""
            try:
                rom = rom4.Rom(games.rom_path(self.name))
                self.items_data = rom.file("BALANCE/item_p.bin") or b""
                rom.f.close()
            except (OSError, ValueError, struct.error):
                pass
        at = SKY_ITEM_DATA_AT + SKY_ITEM_DATA.size * n
        if n <= 0 or at + SKY_ITEM_DATA.size > len(self.items_data):
            return None
        e = SKY_ITEM_DATA.read(self.items_data, at)
        return (e["buy_price"], e["sell_price"], e["category"]) if e["id"] == n else None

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
        def pairs(at, n):   # (n bulk items)
            raw = self.ram()[at - self.BASE:at - self.BASE + SKY_BULK_ITEM.size * n].tobytes()
            v = (SKY_BULK_ITEM.read(raw, SKY_BULK_ITEM.size * k) for k in range(n))
            return [(b["id"], b["quantity"]) for b in v if b["id"]]
        if kind in ("bag", "sell"):
            o, got = self.BAG - self.BASE, []
            for k in range(self.BAG_SLOTS):
                e = self.ram()[o + self.BAG_ITEM * k:o + self.BAG_ITEM * (k + 1)].tobytes()
                if not self.ITEM.get(e, "flags") & 1:
                    break
                it = self.ITEM.read(e)
                got.append((it["id"], it["quantity"]))
            got = got[:self.bag_capacity() or len(got)]
            return [self.item_row(n, q, 1 if kind == "sell" else None) for n, q in got]
        if kind == "team":   # (the roster's members, in its order)
            names = [self.member_name(k) for k in (self.s16(self.ROSTER + 2 * j) for j in range(4)) if 0 <= k < 555]
            return names if names and all(names) else None
        if kind == "floor":  # (the item under the leader)
            d = self.dungeon()
            me = next(((m["x"], m["y"]) for m in self.monsters(d) if m["leader"]), None) if d else None
            return [n for n, x, y in self.objects(d)[0] if (x, y) == me] if me else None
        if kind == "storage":   # (game_state_values' item_storage: the ids, then their quantities, read unsigned)
            g = self.struct_at(SKY_GAME_STATE, self.GAME_STATE)
            return [self.item_row(n, q & 0xFFFF) for n, q in zip(g["storage_ids"], g["storage_quantities"]) if n]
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
            w = self.window_slot(k)
            if w["code"] and w["shown"] and self.ok(w["contents"]):
                out.append((w["keys"] == 0xFFFFFFFF, k, w["code"], w["contents"]))
        return out

    def list_view(self, code, c):
        """A list's (title, rows of its page or None when not read, cursor's row, rows on the page, page, pages);
        None when its fields do not hold together."""
        v = self.struct_at(SKY_WINDOW_CONTENTS, c)
        row, here, per, page, pages, total = (v[f] for f in ("row", "here", "per_page", "page", "pages", "total"))
        if 0 < total <= per:
            page, pages = 0, 1   # (one page: the dungeon's bag list keeps something else at +0xD0)
        if not (0 < here <= per and here <= total <= 1000 and row < here and page < max(pages, 1) <= 125):
            return None
        kind = (self.ROWS_OF.get(v["rows_fn"]) if code == self.WIN_ROWS else "team" if code == self.WIN_TEAM else
                "bag" if code == self.WIN_BAG and (not self.dungeon() or v["title"] == self.BAG_TITLE)
                else "floor" if code == self.WIN_BAG and v["title"] == self.FLOOR_TITLE else None)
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
        if not self.ok(p):
            return None
        kb = self.struct_at(SKY_KEYBOARD, p)
        if kb["name_ptr"] != p + self.KB_NAME:
            return None
        ins, page, cur, most, at = (kb[f] for f in ("ins", "page", "key", "most", "at"))
        name = kb["name"].split(b"\0")[0]
        col, row = divmod(cur, 6)
        if ins > 1 or page > 1 or not 0 < most <= 0x20 or len(name) > most or at > len(name) or col > 13:
            return None
        if col == 0 and not row or col > len(self.KB_PAGES[page][row]):
            return None
        return ins, page, cur, most, at, name

    def keyboard_open(self):
        """The name keyboard is on screen, takes the keys, and its work holds together."""
        return (any(w[0] and w[2] == self.WIN_TEXT and self.window_slot(w[1])["box"] == self.KEYBOARD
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
        if any(w[0] and w[2] == self.WIN_TEXT and self.window_slot(w[1])["box"] == self.KEYBOARD for w in wins):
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
        sp, days = (self.struct_field(SKY_GAME_STATE, self.GAME_STATE, f) for f in ("egg_species", "egg_hatch_timer"))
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
        for k in range(20):   # (the active monsters: ENTITY, its data MONSTER)
            e = self.u(d + self.D_MONSTERS + 4 * k)
            if not self.ok(e):
                break
            ent = self.struct_at(self.ENTITY, e)
            m = ent["info"]
            if ent["type"] != 1 or not self.ok(m):
                continue
            mon = self.struct_at(self.MONSTER, m)
            moves = [mv for mv in (self.MOVE.read(mon["moves"], self.MOVE.size * j) for j in range(4)) if mv["flags"] & 1]
            held = self.ITEM.read(mon["held_item"])
            out.append({"name": self.species(mon["id"]), "dex": mon["id"] % self.SPECIES, "entity": e,
                        "level": mon["level"],
                        "hp": mon["hp"], "max_hp": sum(mon[f] for f in self.MAX_HP),
                        "x": ent["x"], "y": ent["y"],
                        "team": not mon["is_not_team_member"], "leader": bool(mon["is_team_leader"]),
                        "moves": [(self.move(mv["id"]), mv["pp"]) for mv in moves],
                        "move_ids": [mv["id"] for mv in moves],
                        "belly": mon["belly"], "max_belly": mon["max_belly"],
                        "held": self.item(held["id"]) if held["flags"] & 1 else "",
                        "status": ", ".join(names[v] for f, names in self.M_STATUS for v in [mon[f]] if v in names)})
        return out

    def objects(self, d):
        """(items [(name, x, y)], traps [(x, y)]) lying on the floor (traps: the ones already seen)."""
        items, traps = [], []
        for k in range(64):   # (ENTITY: an item's points to ITEM; a trap is seen when it is visible)
            e = self.u(d + self.D_ITEMS + 4 * k)
            ent = self.struct_at(self.ENTITY, e) if self.ok(e) else None
            if ent and ent["type"] == 3 and self.ok(ent["info"]):
                it = self.struct_at(self.ITEM, ent["info"])
                qty = it["quantity"]
                items.append((self.item(it["id"]) + (f" x{qty}" if 1 < qty < 1000 else ""), ent["x"], ent["y"]))
            e = self.u(d + self.D_TRAPS + 4 * k)
            ent = self.struct_at(self.ENTITY, e) if self.ok(e) else None
            if ent and ent["type"] == 2 and ent["is_visible"]:
                traps.append((ent["x"], ent["y"]))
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

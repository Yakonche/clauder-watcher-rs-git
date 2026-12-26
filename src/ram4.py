"""Readers for the games nothing (or little) is read from yet.

`BlindReader`: a game played from the picture alone (Mystery Dungeon on GBA and DS, Gen 5): `read_state` gives the
shape the rest of the program expects, with `blind` set.

`Gen4Reader` (Diamond, Pearl, Platinum, HeartGold, SoulSilver): the map, the position, the characters, the texts,
the team, the bag and the battle's Pokémon, from main RAM (0x02000000, 4 MB); see the class. The team is also found
by its own structure (a count 1..6, then Pokémon of 236 bytes, each with a checksum over 128 encrypted bytes), the
trainer's name, money and badges a fixed distance before it.

A Gen 4 Pokémon (236 bytes): personality u32, u16 flags, checksum u16; four 32-byte blocks A B C D in an order given
by ((personality >> 13) & 31) % 24, each u16 word XORed with the next value >> 16 of X = X * 0x41C64E6D + 0x6073
seeded with the checksum; then 100 bytes (status, level, HP, stats) encrypted the same way, seeded with the
personality. The structures' fields: ds_layouts (BOX_POKEMON, BLOCK_A..D, PARTY_POKEMON, ...).
"""
import json

import numpy as np

import games
import lang
import ram
import rom4
# (everything ram4 had at its top level, now in these modules: other files import it from ram4)
from ds_common import (  # noqa: F401
    BlindReader, MainSeriesDS, crypt, decode, GEN4, MON, MOVES4, option_item, OPTION_NAMES, OPTION_WORDS, ORDERS, RAM0,
    RAM_LEN, ROM_LANGS, SINNOH_BADGES, text4)
from ds_boxes import (  # noqa: F401
    _groups, _NATURES, _personal_files, box_card, BOX_MON, decode_box, exp_at, exp_ends, EXP_TABLES, growth_groups,
    level_of, load_count, mon_words, nature_names, party_mon, personal_files, STORAGE_MODES, touch_storage)
from ds_map import (  # noqa: F401
    DS_DIRS, DS_DOOR, DS_FRAMES, ds_full_map, ds_head, ds_heads, DS_MARKS, DS_OUTSIDE, ds_player_icon, DS_PLAYERS,
    DS_SPACES, matrix_exits)
from ds_dex import (  # noqa: F401
    _dex, dex_category, DEX_CHECK, dex_entries, DEX_FILES, dex_imperial, dex_pages, DEX_SHOW)
from ds_layouts import (FIELD_SYSTEM, MAP_HEADER, MAP_OBJECT, MAP_OBJECT_MANAGER, PARTY, POKEDEX4, SAVE4,
                        PLAY_TIME, PLAY_TIME4_AT, SAVE_DATA_BODIES, TRAINER_INFO)
from ram4_field import Gen4Field
from ram4_menus import Gen4Menus
from ram4_battle import Gen4Battle
from ram4_storage import Gen4Storage
from reader import mark_hp_shown


class Gen4Reader(Gen4Field, Gen4Menus, Gen4Battle, Gen4Storage, MainSeriesDS):
    """Diamond / Pearl / Platinum / HeartGold / SoulSilver, read in the DS's main RAM.

    Nothing sits at a fixed address there (the game allocates everything, and each language moves the code), so
    every structure is found by its shape, then followed by its pointers:
    - the field system (the game on the map): a structure pointing to the manager of the map's characters, which
      points back to it. From it: the player and the characters (id, tile, direction), the place (map number,
      tile), the terrain of the four loaded pieces of map (32x32 tiles each: blocked or not, and a kind: tall
      grass, water, ledge, door...), and the save data (trainer, team, bag);
    - the team alone, by its own shape, when the field system is not there (battle, menus);
    - the texts: every string the game builds carries a mark (STRING_MAGIC); the ones that changed since the
      last look are what was just said;
    - a battle: the fighting Pokémon are copies of the team's, found by their species and moves.
    Names (species, moves, items, places) come from the ROM's own texts (rom4), in its language.
    Layout: the offsets of the Platinum decompilation (pret/pokeplatinum), checked on the French ROM. Diamond /
    Pearl: the same structures, the field system one pointer shorter before the terrain (found on the French
    Diamond). HeartGold / SoulSilver: the offsets of pret/pokeheartgold, checked on the French HeartGold."""
    gen = 4
    BASE = RAM0
    STRING_MAGIC = 0xB6F8D2EC
    # The structures' offsets: ds_layouts (FIELD_SYSTEM, MAP_OBJECT_MANAGER, MAP_OBJECT, LAND_DATA_MANAGER,
    # LOADED_MAP, MAP_HEADER, SAVE4, TRAINER_INFO, POKEDEX4, BATTLE_MON, BATTLE_CONTEXT...), by family where they
    # differ. The field system's (F_LAND, F_MAN, F_RUNNING, F_LOC, F_MATRIX) per family: HeartGold / SoulSilver's
    # map width in pieces is read in its matrix (the loader keeps the same pieces at the same place, but not the
    # width nor the offsets); the others have no matrix pointer (None)
    LAYOUTS = {fam: tuple(f.offset(k) if k in f.fields else None
                          for k in ("land_data_man", "map_obj_man", "running_field_map", "location", "map_matrix"))
               for fam, f in FIELD_SYSTEM.items()}
    F_SAVE, F_TASK = FIELD_SYSTEM["pt"].offset("save_data"), FIELD_SYSTEM["pt"].offset("task")   # (every family's)
    F_LAND, F_MAN, F_RUNNING, F_LOC, F_MATRIX = LAYOUTS["pt"]
    M_MAX, M_OBJS, M_BACK = (MAP_OBJECT_MANAGER.offset(k) for k in ("max_objects", "objects", "field_system"))
    OBJ = MAP_OBJECT["pt"].size
    H_SIZE = MAP_HEADER["pt"].size                              # a map's header: its events file, its place
    H_EVENTS = MAP_HEADER["pt"].offset("events_archive")        # (the same place in HG/SS's)
    BODIES = SAVE_DATA_BODIES
    DIRS = ("up", "down", "left", "right")
    KINDS = {0x02: '"', 0x03: '"', 0x10: "~", 0x13: "~", 0x15: "~", 0x38: ">", 0x39: "<", 0x3A: "^", 0x3B: "v",
             0x5A: "^", 0x5B: "v", 0x5C: "<", 0x5D: ">", 0x20: "i",
             # (the Great Marsh: mud, deep mud, mud with grass, deep mud with grass; wild Pokémon in the grass only:
             # 30 in 805 steps, none in 824 on the plain mud)
             0xA4: ",", 0xA5: ":", 0xA6: '"', 0xA7: "%",
             **{k: "D" for k in (0x5E, 0x5F, 0x62, 0x63, 0x64, 0x65, 0x67, 0x69, 0x6A, 0x6B, 0x6C, 0x6D, 0x6E, 0x6F)}}

    # stairs and passages that only work when walked into from one side: the direction to walk
    DOOR_WAY = {0x5E: "right", 0x5F: "left", 0x62: "right", 0x63: "left", 0x64: "up", 0x65: "down",
                0x6C: "right", 0x6D: "left", 0x6E: "up", 0x6F: "down"}

    def __init__(self, name, emu):
        super().__init__(name, emu)
        g = games.GAMES[name]
        self.french = g["lang"] == "F"
        code = g["header"][:3]
        self.family = "pt" if code == "CPU" else "hgss" if code in ("IPK", "IPG") else "dp"
        # the save's general block (ds_layouts.SAVE4): trainer, team (its first Pokémon), bag
        self.save4 = SAVE4[self.family]
        self.sv = {"trainer": self.save4.offset("trainer_info"),
                   "party": self.save4.offset("party") + PARTY[4].offset("pokemon"), "bag": self.save4.offset("bag")}
        self.trainer = self.sv["party"] - self.sv["trainer"]
        self.layouts = [self.LAYOUTS[self.family]]
        self.map_object = MAP_OBJECT[self.family]
        self.OBJ = self.map_object.size   # (HG/SS: a character is 4 bytes longer)
        self.map_header = MAP_HEADER[self.family]
        self.F_LAND, self.F_MAN, self.F_RUNNING, self.F_LOC, self.F_MATRIX = self.layouts[0]
        self.badge_names = ram.JOHTO_BADGES if self.family == "hgss" else SINNOH_BADGES
        self.party_at = None          # offset in main RAM of the team's first Pokémon
        self.looked = 0.0
        self.field_at = None          # address of the field system
        self.field_looked = 0.0
        self.seen = {}                # address of a string -> its text at the last look
        self.said = []                # the texts that changed at the last look
        self.choices = []             # the short texts that appeared at the last look (a menu's entries)
        self.battle_at = None
        self.headers_at = None        # offset in RAM of the table of map headers (0: not found)
        try:
            self.names = rom4.names(games.rom_path(name), g["header"])
        except Exception:  # noqa: BLE001  (names only: numbers are shown instead)
            self.names = {"species": [], "moves": [], "items": [], "places": []}
        extra = [e.split("|") for e in GEN4.replace("\n", "").split(";")]
        self.new = {387 + i: (en, fr, [t.upper() for t in types.split()]) for i, (en, fr, types) in enumerate(extra)}
        # both languages for the window: Gen 4's own species, then everything the other-language ROM names
        lang.learn("species", [fr for _, fr, _ in self.new.values()], [en for en, _, _ in self.new.values()])
        lang.learn_pair(name, self.names, rom4.names)
        self.moves4 = {355 + i: n for i, n in enumerate(MOVES4.replace("\n", "").split(";"))}
        data = games.DATA / "gen3"
        self.species = {}
        for e in json.loads((data / "species.json").read_text(encoding="utf-8")):
            n = e.get("national_dex_number") or 0
            if 1 <= n <= 386 and n not in self.species:
                self.species[n] = [t.upper() for t in e.get("types", [])]
        self.moves = json.loads((data / "moves.json").read_text(encoding="utf-8"))

    # --- memory ---------------------------------------------------------------------------------------------
    def u32(self, a):
        mem = self.ram()
        o = a - RAM0
        return int(mem[o:o + 4].view("<u4")[0]) if 0 <= o <= RAM_LEN - 4 else 0

    def s32(self, a):
        v = self.u32(a)
        return v - (1 << 32) if v >> 31 else v

    def is_ptr(self, a):
        return RAM0 <= a < RAM0 + RAM_LEN - 0x1000 and a % 4 == 0

    def name_of(self, kind, n, default=None):
        v = self.names.get(kind) or []
        return v[n] if 0 <= n < len(v) and v[n] else (default if default is not None else f"{kind[:-1]}#{n}")

    def read_state(self):
        st = super().read_state()
        try:
            st["party"] = self.party()
        except Exception:  # noqa: BLE001  (memory being rewritten: next look)
            st["party"] = []
        try:
            at = self.dex_at()
            if at is not None and st["party"]:
                caught = POKEDEX4[self.family].get(self.ram(), "caught", at)[:62]
                st["dex_owned"] = int(np.unpackbits(np.frombuffer(caught, np.uint8)).sum())
        except Exception:  # noqa: BLE001
            pass
        g = self.general()
        t = g + self.sv["trainer"] if g is not None else self.party_at - self.trainer if self.party_at is not None else None
        if t is not None:
            mem = self.ram()
            name = text4(TRAINER_INFO.get(mem, "name", t))
            if name and "?" not in name:
                info = TRAINER_INFO.read(mem, t)
                st["player"] = name
                st["money"] = info["money"]
                pt = PLAY_TIME.read(mem, t + PLAY_TIME4_AT)
                if pt["minutes"] < 60 and pt["seconds"] < 60 and pt["hours"] <= 999:
                    st["playtime"] = [pt["hours"], pt["minutes"], pt["seconds"]]
                st["badges"] = [n for k, n in enumerate(self.badge_names) if info["badges"] >> k & 1]
        try:
            st["bag"] = [it for _, items in self.pockets(moves=True) for it in items]
        except Exception:  # noqa: BLE001
            st["bag"] = []
        try:
            st["roamers"] = self.roamers()
        except Exception:  # noqa: BLE001  (memory being rewritten: next look)
            st["roamers"] = []
        if repel := self.repel_steps():
            st["repel"] = repel
        p = self.player()
        if p:
            mid = self.map_id()
            place = self.place(mid)
            st.update(blind=False, map=f"{place}, carte {mid}" if place else f"carte {mid}", map_id=mid, x=p[2], y=p[3],
                      facing=self.facing(),
                      grid=self.grid())
        else:
            st["map"] = f"{self.console} : hors carte (combat, menu ou intro), le reste à l'image"
        foes = self.enemies(st["party"])
        if foes:   # (the team's Pokémon on the field: the window puts their cards in the battle box, under the VS)
            front = {k for k in getattr(self, "fighters", {}).values() if k is not None}
            for k, m in enumerate(st["party"]):
                m["active"] = k in front
            st["battle"] = self.in_battle() or 1
            st["enemies"] = foes
            st["enemy"] = next((f for f in foes if f["hp"]), foes[0])   # (a double battle: the first one still up)
            mark_hp_shown(st, self.hp_bars())
            try:   # (the opposing trainers' whole parties, a ball each)
                balls = self.foe_party() if st["battle"] == 2 else None
            except Exception:  # noqa: BLE001  (memory being rewritten: next look)
                balls = None
            if balls:
                st["foe_party"] = balls
            st["menu"] = ("combat en cours (./g fight 1..4, ./g run, ou le stylet)" if st["battle"] == 1 else
                          "combat de dresseur en cours (./g fight 1..4, ou le stylet ; ni fuite ni capture)")
            if getattr(self, "double", False):
                st["menu"] += self.double_note(st["party"])
            import balls
            st["menu"] += balls.last_note(self)   # (the bag's last-used bar: one touch instead of the pocket)
            try:
                forget = self.forget_screen(self.emu.frame(), st["party"])
            except Exception:  # noqa: BLE001  (memory being rewritten: next look)
                forget = None
            if forget:
                st["menu"] = forget
            try:
                team = None if forget else self.team_screen(self.emu.frame(), st["party"])
            except Exception:  # noqa: BLE001
                team = None
            if team:
                st["menu"] = team
            try:
                learn = None if forget or team else self.learn_question(self.emu.frame(), st["party"])
            except Exception:  # noqa: BLE001
                learn = None
            if learn:
                st["menu"] = learn
        self.read_menus() if p else None
        st["screen"] = [line for s in self.said for line in s.split("\n") if line.strip()][-8:] or None
        if getattr(self, "save_note", ""):
            st["screen"] = (st["screen"] or []) + [self.save_note]
        self.screen_menu(st, p)
        # the PC's storage system: its first menu (a script's list), then its own screen (no picture needed)
        try:
            storage = self.storage_screen()
            pcm = self.pc_menu() if not storage and p and self.busy() else None
        except Exception:  # noqa: BLE001  (memory being rewritten: next look)
            storage = pcm = None
        if storage:
            st["menu"] = storage["text"]
            st["storage"] = {k: v for k, v in storage.items() if k != "text"}
        elif pcm:
            k, labels, touch = pcm
            # (the mode the storage screen opens in: HG/SS's first steps do not tell it)
            self.pc_choice = (("deposit", "withdraw", "move", "items", None)[k] if k is not None else None,
                              load_count(self.emu))
            sel = f"cursor {k + 1}/{len(labels)} = {labels[k]} ; " if k is not None else ""
            st["menu"] = f"pc_menu (système de stockage des Pokémon : {sel}{' / '.join(labels)}{touch})"
            self.choices = labels
        return st

    def screen_menu(self, st, p):
        """read_state's `menu:` from the screen, the first that holds: a menu's note, choices on screen, a scene or a
        dialogue, a signboard (st["menu"] left alone when none). p: the player (None off the map)."""
        if getattr(self, "menu_note", ""):
            st["menu"] = self.menu_note
            return
        if self.choices and st["screen"]:
            st["menu"] = "choix à l'écran : " + " / ".join(self.choices)
            return
        if p and self.busy() and self.on_map():
            st["menu"] = "une scène ou un dialogue est en cours (./g text pour avancer)"
            return
        if p and self.on_map() and self.signpost() is not None:
            st["menu"] = self.sign_note(self.signpost())

"""Black, White, Black 2, White 2: what is read in the DS's main RAM. The map and the texts are not (the game is
played from the picture); the team is, found by its shape as in Gen 4:

    u32 6 (its room), u32 count (1..6), then count Pokémon of 220 bytes each.

The save data sits around it as in the save file (ds_layouts.SAVE5: PKHeX's SAV5 layout): the bag before the
team's block, the trainer's name after it, the money and the badges further (Black 2 / White 2: 0x100 sooner).
Checked on the French Black: name, money, team; the bag by writing items there and opening the game's bag.

A battle: the game keeps copies of both teams, and one structure per Pokémon (ds_layouts.BATTLE_POKEMON5) that
points to its copy: species, max HP, HP now, level... Those structures only exist during a battle.

The map: its number (the zone) is in the save data. The characters standing on it are in one table, 0x100 bytes
each (ds_layouts.MAP_OBJECT5): in use, its number (255 = the player) and zone, a second word of flags (for the
player, bits 0 and 2 = the map is away (battle), bit 3 = a script runs), the way it faces (0 up, 1 down, 2 left,
3 right), its tile x, z, then the same as 16.16 numbers centred on the tile. The player's entry is found by that
shape, the others by stepping 0x100 from it. The terrain and the warps (doors,
stairs) are not read in memory but in the ROM (rom5.World), for the zone the save data names.

The texts: every string the game builds carries the same mark as in Gen 4, with plain UTF-16 after it.

A Pokémon is stored as in Gen 4 (four shuffled blocks of 32 bytes XORed with a stream seeded by its checksum, then
the battle values XORed with a stream seeded by its personality), with 84 bytes of battle values instead of 100 and
a nickname in plain UTF-16. Names (species, moves, items) come from the ROM's own texts (rom5)."""
import copy
import json
import struct
import time

import numpy as np

import ds_ground
import games
import lang
import ram
import ram4
import rom4
import rom5
import pokerus
import shiny
from ram4 import RAM0, RAM_LEN, MainSeriesDS
from ds_common import (COUNT_AT, form_of, gender_of, genes_of, PARTY_AT, party_values, pid_of, stats_of, text5,
                       unshuffle, whole)
from ds_boxes import GROWTH_AT, personal_files, traits
from ds_layouts import (BATTLE_MOVE5, BATTLE_PARTY5, BATTLE_POKEMON5, BATTLE_SETUP5, BOX5, BOX_ARGS5,
                        BOX_ARGS5_POINTED, BOX_NAME, CURSOR5, CURSOR_PLACE, DEX_MAGIC, ENCOUNT5, MAP_OBJECT5, PARTY,
                        GAUGE5, GAUGE5_UNSET, GAUGES5, GAUGES5_AT, PERSONAL, PLAY_TIME, PLIST5, PLIST_ASKED5,
                        PLIST_CARD5, POCKETS5, POKEMON_SIZE, REPEL5, ROAMER5, SAVE5)
from reader import gauge_hp, mark_hp_shown
from rom4 import INSERT as rom4_insert

MON = POKEMON_SIZE[5]   # 220 bytes
READ_MAP_OBJECT5 = MAP_OBJECT5.read   # (slot: a hundred places a look)


def decode(raw):
    """The fields of one 220-byte Pokémon, None when it is not one (checksum, species)."""
    got = unshuffle(raw)
    if got is None:
        return None
    pid, block = got
    a, b, c = block["A"], block["B"], block["C"]
    if not 1 <= a["species"] <= 649:
        return None
    v = party_values(raw, pid, 5)
    return {"pid": pid, "species": a["species"], "item": a["held_item"], "exp": a["exp"], "moves": b["moves"],
            "pp": b["pp"], "ot": a["ot_id"], "nick": text5(c["nickname"]), "status": v["status"], "level": v["level"],
            "hp": v["hp"], "max_hp": v["max_hp"], "gender": gender_of(b), "form": form_of(b), "stats": stats_of(v),
            "pokerus": pokerus.state(block["D"]["pokerus"]), "shiny": shiny.from_ids(a["ot_id"], pid),
            **genes_of(pid, block, 5)}


class Gen5Reader(MainSeriesDS):
    gen = 5

    def __init__(self, name, emu):
        super().__init__(name, emu)
        try:
            self.names = rom5.names(games.rom_path(name), games.GAMES[name]["header"])
        except Exception:  # noqa: BLE001  (names only: numbers are shown instead)
            self.names = {"species": [], "moves": [], "items": []}
        lang.learn_pair(name, self.names, rom5.names)   # both languages for the window, when the other ROM is there
        try:  # the moves known since Gen 3: their full PP
            table = json.loads((games.DATA / "gen3" / "moves.json").read_text(encoding="utf-8"))
            self.full_pp = [e.get("pp", 0) if isinstance(e, dict) else 0 for e in table]
            # (their types: the move pills; those of Gen 4 / 5 from the ROM, below)
            self.move_types = [str(e.get("type") or "?").upper() if isinstance(e, dict) else "?" for e in table]
        except (OSError, ValueError):
            self.full_pp = []
            self.move_types = []
        import damage_ds   # (better, the ROM's own table: the moves of Gen 4 / 5 too, Curse a Ghost move)
        got = self.move_facts = damage_ds.move_basics(name, "bw")
        if got:
            self.move_types, self.full_pp = [k for _, k, _, _ in got], [pp for _, _, _, pp in got]
        self.party_at = None      # offset in main RAM of the team's first Pokémon
        self.looked = 0.0
        # the save (ds_layouts.SAVE5), its fields counted from the team's block: the misc block (money, badges: 0x8400,
        # Black 2 / White 2 0x8300), the Pokédex's data (its mark 0xBEEFCAFE, 4 bytes, then one bit per species
        # caught, 0x54 bytes)
        self.save5 = SAVE5[self.family]
        self.misc = self.at_party("money")
        self.dex = self.at_party("dex_magic")
        self.world = rom5.World(games.rom_path(name))
        self.obj_at = None        # offset in RAM of the tile x of one character of the map's table
        self.obj_looked = 0.0
        self.seen = {}            # address of a string -> its text at the last look
        self.last_grid = None     # the last grid built (walk_grid)
        self.said = []            # the texts that changed at the last look
        self.choices = []         # the short texts that appeared at the last look (a menu's entries)
        self.entries = {}         # tile of a door that is a wall -> the way it is walked into
        self.fight = (0.0, {}, [])   # when the battle was last looked for, my HP by personality, the enemies
        self.loaded = (0.0, None, set())   # when / in which zone the map files held in RAM were last looked for

    def at_party(self, field):
        """Where a field of the save (SAVE5) is from the team's block (the Party, 8 bytes before its first Pokémon)."""
        return self.save5.offset(field) - self.save5.offset("party")

    def save_at(self):
        """Offset in RAM of the save's start (SAVE5's 0: negative when the team is too low in RAM to have it whole)."""
        return self.party_at + PARTY_AT - self.save5.offset("party")

    def name_of(self, kind, n):
        v = self.names.get(kind) or []
        return v[n] if 0 <= n < len(v) and v[n] else f"{kind[:-1]}#{n}"

    def move_and_pp(self, mid, pp):
        """ram4.box_card's `move`: the move's line (party()'s too: its power, type, accuracy from the ROM's table) and
        its base PP (0: not known)."""
        base = self.full_pp[mid] if mid < len(self.full_pp) else 0
        kind = self.move_types[mid] if mid < len(self.move_types) else "?"
        facts = getattr(self, "move_facts", ())
        power, _, acc, _ = facts[mid] if 0 < mid < len(facts) else (0, "?", 0, 0)
        return {"name": self.name_of("moves", mid), "power": power, "type": kind, "acc": acc, "pp": pp,
                "max_pp": max(pp, base)}, base

    def item_ids(self):
        """Item name -> the game's item number."""
        if not hasattr(self, "_item_ids"):
            self._item_ids = {}
            for i, n in enumerate(self.names.get("items") or []):
                if i and n:
                    self._item_ids.setdefault(n, i)
        return self._item_ids

    def held(self, at):
        """The team is there: its room, its count, a first Pokémon that decodes. An empty team (the game's start,
        before the first Pokémon) is known by the Pokédex's mark, at its place after the team's block."""
        mem = self.ram()
        if at is None or not 8 <= at <= RAM_LEN - MON:
            return False
        room, count = (PARTY[5].get(mem, k, at + PARTY_AT) for k in ("capacity", "count"))
        if room == 6 and count == 0:
            d = at + PARTY_AT + self.dex
            save = at + PARTY_AT - self.save5.offset("party")
            return d + 4 <= RAM_LEN and self.save5.get(mem, "dex_magic", save) == DEX_MAGIC
        return room == 6 and 1 <= count <= 6 and decode(mem[at:at + MON].tobytes()) is not None

    def owned(self, dex):
        """The Pokédex says this species was caught (None: not known now)."""
        if not 0 < dex <= 649 or not self.held(self.party_at):
            return None
        mem, s = self.ram(), self.save_at()
        if self.save5.get(mem, "dex_magic", s) != DEX_MAGIC:
            return None
        return bool(int(mem[s + self.save5.offset("dex_caught") + (dex - 1) // 8]) >> ((dex - 1) % 8) & 1)

    def pokedex(self):
        """The window's Pokédex tab: {"owned", "seen": the flags as bytes (bit (national number - 1)), "national":
        None (the National Pokédex's flag is not known: the window tells it by the species seen)}. After the mark
        and 4 bytes: caught, then seen as four arrays of 0x54 bytes (male, female, shiny male, shiny female: a
        species is seen when it is in one; checked on Black and Black 2, caught ones always in the first), then
        what the Pokédex shows of each. None while the team is not found."""
        if not self.held(self.party_at):
            return None
        mem, s = self.ram(), self.save_at()
        if self.save5.get(mem, "dex_magic", s) != DEX_MAGIC:
            return None
        seen = np.bitwise_or.reduce(np.frombuffer(self.save5.get(mem, "dex_seen", s), np.uint8).reshape(4, -1))
        return {"owned": self.save5.get(mem, "dex_caught", s), "seen": seen.tobytes(), "national": None}

    # --- the game's options (the window's Réglages tab) -------------------------------------------------------
    # One word after the team's block (SAVE5 "options": the save's next block, just before the trainer's name): text
    # speed bits 0-3 (0 slow .. 2 fast), sound 4-5 (0 stereo, 1 mono), battle style bit 6 (1 = set), battle scene
    # bit 7 (1 = off), save before IR bit 9 (1 = save). Found by changing each one in the game's menu (English White 2: the word
    # changed and nothing else in the save's blocks) and checked on the French Black (all five changed, the menu
    # opened again shows them). Bit 10 is set in some saves and not others: not shown by the menu (the Japanese
    # games' kana / kanji line, "CHARACTERS" in the texts). No frame and no button mode in Gen 5.
    # The words: the ROM's options file (29 in Black / White, 32 in Black 2 / White 2): labels 1-4 and 7, the
    # choices 10-12, 13-14, 15-16, 17-18, 23-24, menu's title 0, its confirm button 8.
    OPTION_FILE = {"IRB": 29, "IRA": 29, "IRE": 32, "IRD": 32}
    OPTION_ROWS = (("text_speed", 1, 10, "speeds"), ("battle_scene", 2, 13, "scenes"),
                   ("battle_style", 3, 15, "styles"), ("sound", 4, 17, "sounds"), ("save_before_ir", 7, 23, "saves"))

    def option_texts(self):
        """The strings of the ROM's options file ([] when not found)."""
        if not hasattr(self, "_option_texts"):
            self._option_texts = []
            try:
                rom = rom4.Rom(games.rom_path(self.name))
                try:
                    data = rom.file(rom5.ARCHIVE)
                finally:
                    rom.f.close()
                files = rom4.narc(data) if data else []
                n = self.OPTION_FILE.get(games.GAMES[self.name]["header"][:3], -1)
                s = [t.strip() for t in rom5.strings(files[n])] if 0 <= n < len(files) else []
                if len(s) > 24 and all(s[k] for k in (0, 1, 7, 8, 10, 12, 23, 24)):
                    self._option_texts = s
            except (OSError, ValueError, IndexError, struct.error):
                pass
        return self._option_texts

    def fast_text(self):
        """The text speed set to fast (the save's options word, bits 0-3 = 2): None when no save is loaded, "" when
        it was fast already, else what it was (French, for `./g state`)."""
        try:
            if not self.held(self.party_at):
                self.party()
                if not self.held(self.party_at):
                    return None
            mem, s = self.ram(), self.save_at()
            first = self.save5.get(mem, "trainer_name", s)[0]
            if not 0x20 <= first < 0xE000:
                return None
            at = s + self.save5.offset("options")
            b = int(mem[at])
            if b & 15 == 2:
                return ""
            mem[at] = (b & 0xF0) | 2
            return ("LENTE", "MOYENNE")[b & 15] if b & 15 < 2 else "?"
        except Exception:  # noqa: BLE001  (memory being rewritten: next time)
            return None

    def options(self):
        """The game's options as its menu shows them now (ram4.option_item lines), None when no save is loaded."""
        try:
            s = self.option_texts()
            if not s or not self.held(self.party_at):
                self.party()
                if not s or not self.held(self.party_at):
                    return None
            mem, base = self.ram(), self.save_at()
            first = self.save5.get(mem, "trainer_name", base)[0]
            if not 0x20 <= first < 0xE000:   # (the title screen's blank data has no name)
                return None
            w = self.save5.get(mem, "options", base)
            words = {**ram4.OPTION_WORDS, "saves": (("Activée", "Save"), ("Désactivée", "No save"))}
            got = {"text_speed": w & 15, "battle_scene": w >> 7 & 1, "battle_style": w >> 6 & 1, "sound": w >> 4 & 3,
                   "save_before_ir": 0 if w >> 9 & 1 else 1}
            items = [ram4.option_item(key, s[label], [(s[first + k], fr, en) for k, (fr, en) in enumerate(words[kind])],
                                      got[key])
                     for key, label, first, kind in self.OPTION_ROWS]
            if any(i is None for i in items):
                return None
            return {"rom_lang": ram4.ROM_LANGS.get(games.GAMES[self.name]["lang"], "en"),
                    # (short: the panel shows it on one line. In the menu a first key only shows the cursor; A
                    # keeps the changes at once, B asks first)
                    "menu": {"fr": f"X, {s[0]} (écran du bas)", "en": f"X, {s[0]} (bottom screen)"},
                    "items": items}
        except Exception:  # noqa: BLE001  (memory being rewritten: next look)
            return None

    def find_party(self):
        mem = self.ram()
        u32 = np.frombuffer(mem.tobytes(), "<u4")
        for i in np.flatnonzero((u32[:-2] == 6) & (u32[1:-1] >= 1) & (u32[1:-1] <= 6)).tolist():
            at, n = 4 * i + 8, int(u32[i + 1])
            if at + MON * n <= RAM_LEN and all(decode(mem[at + MON * k:at + MON * (k + 1)].tobytes()) for k in range(n)):
                return at
        for i in np.flatnonzero((u32[:-2] == 6) & (u32[1:-1] == 0)).tolist():   # no Pokémon yet
            if self.held(4 * i + 8):
                return 4 * i + 8
        return None

    def party(self):
        if not self.held(self.party_at):
            if self.party_at is not None and getattr(self, "last_party", None):
                # (a Pokémon decrypted in place for a frame while the game changes it: the same block, the same
                # count: its last reading, for a moment)
                mem = self.ram()
                room, count = (PARTY[5].get(mem, k, self.party_at + PARTY_AT) for k in ("capacity", "count"))
                self.blink = getattr(self, "blink", None) or time.time()
                if room == 6 and count == len(self.last_party) and time.time() - self.blink < 1:
                    return [{**m, "moves": [dict(v) for v in m["moves"]]} for m in self.last_party]
            self.party_at = None
            if time.time() - self.looked < 2:  # (the whole memory: not at every look)
                return []
            self.looked = time.time()
            self.party_at = self.find_party()
            if self.party_at is None:
                return []
        mem, out, good, kept = self.ram(), [], {}, getattr(self, "kept", {})
        for k in range(int(mem[self.party_at + COUNT_AT])):
            raw = mem[self.party_at + MON * k:self.party_at + MON * (k + 1)].tobytes()
            m = decode(raw)
            lo, hi = ram4.exp_ends(self.name, GROWTH_AT[5], m["species"], m["level"]) if m else (0, 0)
            if not m or not whole(m, lo, hi):   # (caught halfway through the game's encryption: its last whole reading)
                last = kept.get(pid_of(raw))
                if last is None:
                    break
                out.append(good.setdefault(pid_of(raw), {**copy.deepcopy(last), "slot": k}))
                continue
            name = self.name_of("species", m["species"])
            moves = [self.move_and_pp(mid, pp)[0] for mid, pp in zip(m["moves"], m["pp"]) if mid]
            out.append({"uid": f"{m['pid']:08x}", "species": name.upper(), "nick": m["nick"] or name, "dex": m["species"],
                        "level": m["level"], "hp": m["hp"], "max_hp": m["max_hp"], "status": ram.status_text((m["status"] & 0x7F | m["status"] >> 4 & 8)),
                        "types": self.types_of(m["species"]),   # (the ROM's base stats: only shown, no fight code reads them)
                        "exp": m["exp"], "exp_level": lo, "exp_next": hi, "stats": m["stats"], "moves": moves,
                        "gender": m["gender"], "pokerus": m["pokerus"], "shiny": m["shiny"], "form": m["form"],
                        "item": self.name_of("items", m["item"]) if m["item"] else "", "slot": k, "move_ids": m["moves"],
                        **traits(self, m)})
            good[m["pid"]] = copy.deepcopy(out[-1])
        self.kept = good
        self.last_party, self.blink = [{**m, "moves": [dict(v) for v in m["moves"]]} for m in out], None
        return out

    # the bag's pockets: (the window's name for it, where it starts in the bag (SAVE5 "bag"), its slots of 2 x u16)
    POCKETS = POCKETS5

    def tm_label(self, item):
        """A machine's name with its move, as the game's bag shows it: "CT01 (Aiguisage)"."""
        if not hasattr(self, "_tm_moves"):
            self._tm_moves = rom5.tm_moves(games.rom_path(self.name))
        k = item - 328 if 328 <= item <= 425 else item - 618 + 98 if 618 <= item <= 620 else -1
        name = self.name_of("items", item)
        return f"{name} ({self.name_of('moves', self._tm_moves[k])})" if 0 <= k < len(self._tm_moves) else name

    def pockets(self, moves=False):
        """The bag by pocket: [(pocket, [(item, quantity)...])...]; [] while the team is not found. Checked in game
        on Black and Black 2 (each pocket written, then the game's bag opened): items (the balls with them; no Balls
        pocket in Gen 5), key items, TMs / HMs, medicine, berries. moves: a machine's name with its move (the
        agent's bag line; the window keeps the item's own name for its icon)."""
        if not self.held(self.party_at):
            return []
        mem, bag, out = self.ram(), self.save_at() + self.save5.offset("bag"), []
        if bag < 0:
            return []
        for pocket, at, slots in self.POCKETS:
            v = np.frombuffer(mem[bag + at:bag + at + 4 * slots].tobytes(), "<u2").reshape(-1, 2)
            name = self.tm_label if moves and pocket == "tm" else lambda i: self.name_of("items", i)
            out.append((pocket, [(name(int(i)), int(q)) for i, q in v if 0 < i < 700 and 0 < q < 1000]))
        return out

    # --- the event legendaries (`./g event`, legends.py) ------------------------------------------------------
    # Black / White: an event key item counts only with its event key. The script command 0x229 (Liberty Pier's
    # sailor in Castelia, zone 36, and Liberty Garden's lighthouse, zone 237, after CheckItem 0xB8 of the pass) asks
    # the field code (overlay 10) whether u32 [misc block + 0xB8 + 4 * kind] (SAVE5 "event_keys") XOR the trainer's
    # id (SAVE5 "trainer_id") equals the game's constant of that kind: kind 0 the Poké Écrin (0x0132B4E5), kind 1 the
    # Liberty Pass (0x0132B536); the same table in the four ROMs. The Pokémon Center's deliveryman writes it with the
    # item when the Wonder Card is collected; the pass alone (a bare Action Replay item code) leaves the sailor
    # silent: "Comparé à un paquebot de luxe...". The misc block (save block 52, money and badges) is the one at
    # `self.misc`. The sailor's first talk then sets flag 0x151 itself, the island's var 0x4091 follows the visit.
    # Black 2 / White 2 have keys of their own (eight kinds) and no event here.
    EVENT_ITEMS = {"liberty": (574, 1, 0x0132B536)}   # key: (item, kind, the game's constant)
    EVENT_DEX = {"liberty": 494}                      # its Pokémon caught: the event is used up (Victini)

    def event_key_at(self, key):
        """(offset in RAM of the event's u32 key, the value it must hold), None when not known now."""
        if (key not in self.EVENT_ITEMS or self.family != "bw"
                or games.GAMES[self.name]["header"][:3] not in ("IRB", "IRA")):
            return None
        if not self.held(self.party_at):
            self.party()
            if not self.held(self.party_at):
                return None
        mem, s = self.ram(), self.save_at()
        _, kind, const = self.EVENT_ITEMS[key]
        money = self.save5.get(mem, "money", s)
        first = self.save5.get(mem, "trainer_name", s)[0]
        at = s + self.save5.offset("event_keys") + 4 * kind
        if money > 9999999 or not 0x20 <= first < 0xE000 or at + 4 > len(mem):
            return None   # (no save loaded yet: the blank data of the title screen has no name; or memory rewritten)
        return at, const ^ self.save5.get(mem, "trainer_id", s)

    def key_items(self):
        """Offset in RAM of the Key Items pocket and its slots, None when the bag is not found."""
        if not self.held(self.party_at):
            return None
        _, at, slots = next(p for p in self.POCKETS if p[0] == "key")
        return self.save_at() + self.save5.offset("bag") + at, slots

    def event_state(self, key):
        """True: the key item is in the bag with its event key (or the event's Pokémon is already caught: nothing
        left to open), False: not, None: not known now (no save loaded, not a game with this event)."""
        got = self.event_key_at(key)
        pocket = self.key_items()
        if got is None or pocket is None:
            return None
        if self.owned(self.EVENT_DEX[key]):
            return True
        at, want = got
        mem, (bag, slots) = self.ram(), pocket
        item = self.EVENT_ITEMS[key][0]
        words = np.frombuffer(mem[bag:bag + 4 * slots].tobytes(), "<u2").reshape(-1, 2)
        has = any(int(i) == item and int(q) > 0 for i, q in words)
        return has and int.from_bytes(mem[at:at + 4].tobytes(), "little") == want

    def event_unlock(self, key):
        """Writes the event as the distribution left it: the key item in a free slot of the Key Items pocket (never
        twice) and its event key. "" once written, else why not (French, for the agent)."""
        got = self.event_key_at(key)
        pocket = self.key_items()
        if key not in self.EVENT_ITEMS or games.GAMES[self.name]["header"][:3] not in ("IRB", "IRA"):
            return "cet événement n'existe pas dans ce jeu"
        if got is None or pocket is None:
            return "aucune partie chargée (écran titre, intro) : lance d'abord la partie"
        self.fight = (0.0, {}, [])
        if self.battle()[1]:
            return "pas pendant un combat : finis-le d'abord"
        if not self.on_map():
            return "ferme d'abord l'écran ouvert (sac, équipe, menu) : reviens sur la carte"
        if self.busy():
            return "un dialogue, une scène ou le menu est ouvert : finis-le (./g text) ou ferme le menu (B)"
        if self.event_state(key):
            return ""
        at, want = got
        mem, (bag, slots) = self.ram(), pocket
        item = self.EVENT_ITEMS[key][0]
        words = np.frombuffer(mem[bag:bag + 4 * slots].tobytes(), "<u2").reshape(-1, 2)
        if not any(int(i) == item and int(q) > 0 for i, q in words):
            free = next((k for k, (i, q) in enumerate(words) if int(i) == 0), None)
            if free is None:
                return "la poche Objets Rares est pleine"
            mem[bag + 4 * free:bag + 4 * free + 4] = np.frombuffer(struct.pack("<HH", item, 1), np.uint8)
        mem[at:at + 4] = np.frombuffer(struct.pack("<I", want), np.uint8)
        return ""

    # --- the Repel --------------------------------------------------------------------------------------------------
    def repel_steps(self):
        """The steps the Repel in use still has (0: none), None with no save loaded (the Encount block,
        ds_layouts.REPEL5: one less a step, the message at 0; another Repel is refused until then)."""
        try:
            if not self.held(self.party_at):
                return None
            at = self.save_at() + self.save5.offset("encount") + REPEL5[self.family]
            n = int(self.ram()[at]) if at >= 0 else None
        except Exception:  # noqa: BLE001  (memory being rewritten: next look)
            return None
        return n if n is None or n <= 250 else None

    # --- the roaming legendaries ------------------------------------------------------------------------------------
    # Black / White: Tornadus (Black) or Thundurus (White), let loose by the Route 7 house's storm event. Two Roamer5
    # records in the save's Encount block (ds_layouts.ENCOUNT5: PKHeX's Encount5BW at block 56, 0x21B00; in RAM where
    # the save's other blocks are, the game writing the player's zone there at each zone change). The game moves a
    # record whose "active" byte is set at each zone change of the player (seen on White: one written with it moved,
    # one with only its state byte at 1 did not): its zone becomes an entry of the field overlay's route table (White
    # overlay 10: Routes 2 to 16 and 18, then 0xFFFF; its index in the block's route_index), 0xFFFF = on no route for
    # now (seen several times, entering a Pokémon Center). Caught or knocked out: the state byte (PKHeX) 3 or 2. HP and
    # status stay from one battle to the next. Black 2 / White 2 have no roamer (PKHeX hides its roamer box there).
    NO_ROUTE = 0xFFFF

    def roamers(self):
        """The roaming legendaries still loose: [{"species", "dex", "level", "map", "map_id" (its zone, "-" on no
        route), "hp" (None: not set, full), "max_hp", "status", "status_kept", "shiny"}] ([] before the storm event,
        after its capture, in Black 2 / White 2, with no save loaded)."""
        if self.family != "bw" or not self.held(self.party_at):
            return []
        mem, s = self.ram(), self.save_at()
        at = s + self.save5.offset("encount")
        if s < 0 or at + ENCOUNT5.size > len(mem):
            return []
        block = mem[at:at + ENCOUNT5.size].tobytes()
        ot_id = self.save5.get(mem, "trainer_id", s)
        first, states = ENCOUNT5.offset("roamers"), ENCOUNT5.get(block, "roam_state")
        out = []
        for k, state in enumerate(states):
            r = self.roamer(block[first + ROAMER5.size * k:first + ROAMER5.size * (k + 1)], state, ot_id)
            if r:
                out.append(r)
        return out

    def roamer(self, raw, state, ot_id):
        """One Roamer5 record (None: not let loose, knocked out or caught)."""
        v = ROAMER5.read(raw)
        sp, level, zone = v["species"], v["level"], v["zone"]
        if not v["active"] or state in (2, 3) or not 0 < sp <= 649 or not 0 < level <= 100:
            return None
        place = "aucune route pour l'instant" if zone == self.NO_ROUTE else self.place(zone) or f"carte {zone}"
        r = {"species": self.name_of("species", sp).upper(), "dex": sp, "level": level, "map": place,
             "map_id": "-" if zone == self.NO_ROUTE else zone, "hp": None, "status_kept": True,
             "shiny": shiny.from_ids(ot_id, v["pid"])}
        if not v["hp"]:
            return r
        b = v["status"]
        r.update(hp=v["hp"], max_hp=self.roamer_max_hp(sp, v["ivs"] & 31, level),
                 status=ram.status_text(b & 0x7F | b >> 4 & 8))
        return r

    def roamer_max_hp(self, species, iv, level):
        """A roamer's max HP (no effort values): (2 x base + IV) x level / 100 + level + 10; 0 when not known."""
        files = personal_files(self.name)
        f = files[species] if species < len(files) else b""
        if len(f) < 6:
            return 0
        return (2 * PERSONAL[5].get(f, "base_stats")[0] + iv) * level // 100 + level + 10

    # a fighting Pokémon's own structure (ds_layouts.BATTLE_POKEMON5, found by its pointer to the Pokémon it was
    # made from; the same in Black / White and Black 2 / White 2): its four moves (BATTLE_MOVE5: the move, its PP,
    # its PP when full); paralysis, sleep, freeze, burn, poison (one u32 each, not 0 while it lasts); the turns it has
    # been on the field (0 until its first turn is over). Seen on the French Black 2 (paralysis, sleep, the turns)
    # and Black (the turns); the three others by their place in that order. Its number in the battle (after the
    # level): 6 x its trainer's client + its place in its party: 0..5 mine, 12..17 the opponent's (single and double
    # battles against one trainer: Black, White, Black 2, White 2), 18..23 a second opponent's (by that order; not
    # seen). There is one such structure per Pokémon of every party (not only the fighting ones), with its HP and
    # status as the battle has them (two copies of each: the first found is used, as for `enemies`). Mine: number =
    # its place in the team (personalities can repeat: a copied Pokémon, a trainer's twin Pokémon).
    # On the field: the trainers' battle parties (ds_layouts.BATTLE_PARTY5) put them first; how many by the battle's
    # rule (ds_layouts.BATTLE_SETUP5), shared among the opponents (two trainers in a double battle: the first of each)
    BATTLE_MOVES, BATTLE_MOVE = BATTLE_POKEMON5.offset("moves"), BATTLE_MOVE5.size
    FOE_IDS = range(12, 24)
    # (the battle numbers: mine 0..5, a tag battle's partner 6..11, the opponents 12..17 and 18..23 (foe_field's
    # client = number // 6); a trainer's single battle in White: mine 0, 1, his 12, 13)
    PARTNER_IDS = range(6, 12)
    RULE_FIELD = {0: 1, 1: 2, 2: 3, 3: 1}   # rule -> Pokémon on the field per side (rotation: the front one; not seen)
    BATTLE_READ = BATTLE_POKEMON5.offset("turns") + 2   # (what is read of it: the battle's status and turns too)

    def battle_status(self, raw, h):
        for k, name in enumerate(("PAR", "SLP", "FRZ", "BRN", "PSN")):
            if BATTLE_POKEMON5.get(raw, "conditions", h)[k]:
                return name
        return ""

    def types_of(self, species):
        """A species' types from the ROM's base stats (balls.personal), [] when not found."""
        import balls
        table = balls.personal(self.name)
        if not 0 < species < len(table):
            return []
        return [balls.TYPES5[t] for t in dict.fromkeys(table[species][2:4]) if t < len(balls.TYPES5)]

    def battle(self):
        """(HP now of my fighting Pokémon by personality, the enemies on the field), ({}, []) outside a battle. Sets
        self.fight_pp: {personality: [(move, PP, PP when full)...]} of mine, as the battle has them now (the
        team's own PP only change when the battle ends); mine_ids, fight_pp_ids: the same by place in the team
        ({place: (personality, HP)}, {place: (personality, moves)}); fighters: {place: the place in the team of my
        Pokémon there} (front_fighters)."""
        if time.time() - self.fight[0] < 0.3:
            return self.fight[1], self.fight[2]
        self.fight_pp, self.mine_ids, self.fight_pp_ids, self.foe_by_at = {}, {}, {}, {}
        self.mine_at, self.foe_at = set(), []   # (the structures: all of mine, the enemies' as `foes` lists them)
        self.partner_at = set()   # (a tag battle's partner's structures: battle numbers 6..11, no foes)
        raw = self.ram().tobytes()
        u32 = np.frombuffer(raw, "<u4")
        own = {int.from_bytes(raw[self.party_at + MON * k:self.party_at + MON * k + 4], "little")
               for k in range(int(raw[self.party_at - 4]))} if self.held(self.party_at) else set()
        mine, foes, seen = {}, [], set()
        foe_hp = {}   # the opponents' Pokémon: number in the battle -> (HP, status)
        for i in np.flatnonzero((u32[:-2] == 6) & (u32[1:-1] >= 1) & (u32[1:-1] <= 6)).tolist():
            at = 4 * i + 8
            if at == self.party_at:
                continue
            for k in range(int(u32[i + 1])):
                mon = at + MON * k
                m = decode(raw[mon:mon + MON]) if mon + MON <= len(raw) else None
                if not m:
                    break
                got = self.fight_struct(raw, mon, m)
                if got:
                    self.fight_record(raw, m, got, own, mine, foes, seen, foe_hp)
        self.rule = self.battle_rule(raw) if foes else None
        field = self.foe_field(raw) if foes else None
        if field:   # (only the ones on the field; a trainer's next ones wait in its party)
            foes = [self.foe_by_at.get(h) or self.foe_entry(raw, h, *self.foe_ids(raw, h)) for h in field]
            self.foe_at = list(field)
        self.fighters = self.front_fighters(raw) if foes else {}
        self.find_gauges(raw) if foes else None
        self.fight = (time.time(), mine, foes)
        # the opponents' whole parties in party order, a ball each ("ok" / "status" / "ko"); one not read this time
        # (its party copy being rewritten: it does not decode) keeps its last reading while the battle goes on
        for k, v in (getattr(self, "foe_hp", {}) if foes else {}).items():
            foe_hp.setdefault(k, v)
        self.foe_hp = foe_hp if foes else {}
        self.foe_balls = [ram.ball_state(*foe_hp[k]) for k in sorted(foe_hp)]
        return mine, foes

    # the battle's HP bars: the structures' HP drops at the hit, then the bar moves 1 HP (1 pixel under 48 HP) a frame:
    # it is read in the battle's gauges (GAUGE5), found when `battle` looks at the memory, not at every frame
    GAUGE_TAG = b"btlv_gauge.c\0"

    def find_gauges(self, raw):
        """Sets gauges_at: the offset of the gauges' heap block (its tag) in the main RAM raw, None; kept while the tag
        is there."""
        size = GAUGES5_AT + GAUGES5 * GAUGE5[self.family].size

        def ok(at):   # (a live block, large enough for the eight gauges)
            return raw[at - 0x14:at - 0x12] == b"DU" and int.from_bytes(raw[at - 0x10:at - 0x0C], "little") >= size
        at = getattr(self, "gauges_at", None)
        if at is None or raw[at:at + len(self.GAUGE_TAG)] != self.GAUGE_TAG or not ok(at):
            at = raw.find(self.GAUGE_TAG)
            while at >= 0 and not ok(at):
                at = raw.find(self.GAUGE_TAG, at + 1)
            self.gauges_at = at if at >= 0 else None

    @staticmethod
    def shown(g):
        """The HP a gauge (GAUGE5's fields) shows."""
        if g["flags"] & 1 and g["hp_temp"] != GAUGE5_UNSET:
            return gauge_hp(g["hp_temp"], g["max_hp"])
        return min(max(g["hp"], 0), g["max_hp"])

    def hp_bars(self):
        """The HP the battle's bars show at this frame: [("player", party slot, HP), ("enemy", index in `enemies`,
        HP)...], [] outside battles. Who stands where is known from `battle`'s last look. Never raises."""
        try:
            return self._hp_bars()
        except Exception:  # noqa: BLE001  (called at every frame: never in the way of the game)
            return []

    def _hp_bars(self):
        at = getattr(self, "gauges_at", None)
        if at is None or not self.fight[2]:
            return []
        mem = self.ram()
        if mem[at:at + len(self.GAUGE_TAG)].tobytes() != self.GAUGE_TAG:   # (the battle is over)
            return []
        lay = GAUGE5[self.family]
        at += 0x18 + GAUGES5_AT
        raw = mem[at:at + GAUGES5 * lay.size].tobytes()
        out, front, foes = [], getattr(self, "front_at", []), self.foe_at
        for k in range(GAUGES5):
            top = lay.get(raw, "max_hp", lay.size * k)
            n = max(k // 2 - 1, 0)   # (0, 1: a single battle's; then 2 and 3, 4 and 5, 6 and 7)
            at, who = (foes, n) if k & 1 else (front, self.fighters.get(2 * n))
            if not top or n >= len(at) or who is None:
                continue
            if BATTLE_POKEMON5.get(mem, "max_hp", at[n]) == top:   # (else one just sent out, not looked at yet)
                out.append(("enemy" if k & 1 else "player", who, self.shown(lay.read(raw, lay.size * k))))
        return out

    def foe_moves(self, raw, h):
        """An opponent's moves with their PP now, from its battle structure at h (the window's card only:
        games.hide_foes keeps them from the agent)."""
        out = []
        for j in range(4):
            mid, pp, top = BATTLE_MOVE5.read(raw, h + self.BATTLE_MOVES + self.BATTLE_MOVE * j).values()
            if mid:
                move, _ = self.move_and_pp(mid, pp)
                out.append({**move, "max_pp": max(pp, top)})
        return out

    def fight_struct(self, raw, mon, m):
        """battle's search of the battle structure of the party copy's Pokémon m (at `mon` in raw): the first pointer
        to it whose structure has m's species, level and max HP: (its offset, species, max HP, HP, battle number);
        None."""
        h = raw.find(struct.pack("<I", RAM0 + mon))
        while h >= 0:
            if h % 4 == 0 and h + BATTLE_POKEMON5.offset("battle_id") + 1 <= len(raw):
                species, top, hp, level, bid = (BATTLE_POKEMON5.get(raw, k, h) for k in (
                    "species", "max_hp", "hp", "level", "battle_id"))
                if species == m["species"] and level == m["level"] and hp <= top == m["max_hp"]:
                    return h, species, top, hp, bid
            h = raw.find(struct.pack("<I", RAM0 + mon), h + 1)
        return None

    def fight_record(self, raw, m, got, own, mine, foes, seen, foe_hp):
        """battle's account of the structure `got` (fight_struct) of the Pokémon m: an opponent's HP and status in
        foe_hp; mine (own: the team's personalities): its HP in mine, its PP in fight_pp; a foe not seen yet in
        foes."""
        h, species, top, hp, bid = got
        whole = h + self.BATTLE_READ <= len(raw)
        if bid in self.FOE_IDS and m["pid"] not in own:
            foe_hp.setdefault(bid, (hp, self.battle_status(raw, h) if whole else ""))
        if m["pid"] in own:
            mine[m["pid"]] = hp
            self.mine_ids[bid] = (m["pid"], hp)
            self.mine_at.add(h)
            # (not `at`: the party copy's next Pokémon are found from it; seen: a second
            # team member's structure never found)
            ms = h + self.BATTLE_MOVES
            slots = [tuple(BATTLE_MOVE5.read(raw, ms + self.BATTLE_MOVE * j).values())
                     for j in range(4) if ms + self.BATTLE_MOVE * 4 <= len(raw)]
            if slots and all(a == b and pp <= top_pp <= 64 for (a, pp, top_pp), b in zip(slots, m["moves"])):
                self.fight_pp[m["pid"]] = [s for s in slots if s[0]]
                self.fight_pp_ids[bid] = (m["pid"], self.fight_pp[m["pid"]])
            return
        if bid in self.PARTNER_IDS:   # (a partner's beside mine: not an opponent)
            self.partner_at.add(h)
            return
        foe = self.foe_by_at.setdefault(h, self.foe_entry(raw, h, m["ot"], m["pid"]))
        if m["pid"] not in seen:
            seen.add(m["pid"])
            self.foe_at.append(h)
            foes.append(foe)

    def foe_entry(self, raw, h, ot, pid=None):
        """An opponent's Pokémon as `enemies` lists it, from its battle structure at h (ot: its trainer's number, pid:
        its personality; a wild one carries the player's number: shiny.from_ids holds on it)."""
        species, top, hp, level = (BATTLE_POKEMON5.get(raw, k, h) for k in ("species", "max_hp", "hp", "level"))
        whole = h + self.BATTLE_READ <= len(raw)
        return {"species": self.name_of("species", species).upper(), "dex": species, "ot": ot,
                "level": level, "hp": hp, "max_hp": top,
                "types": self.types_of(species),
                "status": self.battle_status(raw, h) if whole else "",
                "turns": BATTLE_POKEMON5.get(raw, "turns", h) if whole else None,
                "moves": self.foe_moves(raw, h) if whole else [],
                "shiny": ot is not None and pid is not None and shiny.from_ids(ot, pid)}

    @staticmethod
    def foe_ids(raw, h):
        """(its trainer's number, its personality) of the Pokémon whose battle structure is at h (its copy in the
        battle's party), (None, None) when it does not read."""
        at = BATTLE_POKEMON5.get(raw, "pokemon", h) - RAM0
        m = decode(raw[at:at + MON]) if 0 <= at <= len(raw) - MON else None
        return (m["ot"], m["pid"]) if m else (None, None)

    PLAY_TAG = b"playtime.c\0"

    def play_time(self, mem):
        """[hours, minutes, seconds] from the heap block tagged "playtime.c" (ds_layouts.PLAY_TIME at the tag + 0x18;
        the tag's place kept, the whole memory looked through again at most every 5 s), None when not found."""
        at = getattr(self, "play_at", None)
        tag = self.PLAY_TAG
        if at is None or mem[at:at + len(tag)].tobytes() != tag:
            at = self.play_at = None
            if time.time() - getattr(self, "play_looked", 0.0) < 5:
                return None
            self.play_looked = time.time()
            raw = mem.tobytes()
            at = raw.find(tag)
            while at >= 0 and raw[at - 0x14:at - 0x12] != b"DU":
                at = raw.find(tag, at + 1)
            if at < 0:
                return None
            self.play_at = at
        pt = PLAY_TIME.read(mem, at + 0x18)
        ok = pt["minutes"] < 60 and pt["seconds"] < 60 and pt["hours"] <= 999
        return [pt["hours"], pt["minutes"], pt["seconds"]] if ok else None

    @staticmethod
    def battle_rule(raw):
        """The battle's rule (BATTLE_SETUP5: 0 single, 1 double, 2 triple, 3 rotation), None when not found."""
        at = raw.find(b"btl_setup.c\0")
        while at >= 0:
            if raw[at - 0x14:at - 0x12] == b"DU" and at + 0x18 + BATTLE_SETUP5.size <= len(raw):
                s = BATTLE_SETUP5.read(raw, at + 0x18)
                if s["competitor"] <= 4 and s["rule"] <= 3:
                    return s["rule"]
            at = raw.find(b"btl_setup.c\0", at + 1)
        return None

    def foe_field(self, raw):
        """The opponents' Pokémon on the field: their structures (offsets), the first ones of each opponent's battle
        party (found by a pointer to one of its structures), as many as the rule puts on the field per side, shared
        among the opponents; None when no party is found."""
        w = np.frombuffer(raw[:len(raw) // 4 * 4], "<u4")
        parties = {}   # the opponent's client -> its party's structures
        for h in self.foe_by_at:
            client = BATTLE_POKEMON5.get(raw, "battle_id", h) // 6
            if client in parties:
                continue
            for x in np.flatnonzero(w == RAM0 + h).tolist():
                got = self.battle_party(raw, x, client)
                if got:
                    parties[client] = got
                    break
        if not parties:
            return None
        per = max(1, self.RULE_FIELD.get(self.rule, 1) // len(parties))
        return [h for c in sorted(parties) for h in parties[c][:per]]

    @staticmethod
    def battle_party(raw, x, client):
        """foe_field's check of a pointer to a structure at word x: the battle party around it (BATTLE_PARTY5: six
        pointers, the count) whose structures are all of that client's, as offsets; None."""
        top = len(raw) - BATTLE_POKEMON5.size
        for s in range(max(x - 5, 0), x + 1):
            if 4 * s + BATTLE_PARTY5.size > len(raw):
                break
            p = BATTLE_PARTY5.read(raw, 4 * s)
            ptrs, n = p["members"], p["count"]
            if not x - s < n <= 6 or any(ptrs[n:]):
                continue
            hs = [q - RAM0 for q in ptrs[:n]]
            if all(0 <= h <= top and BATTLE_POKEMON5.get(raw, "battle_id", h) // 6 == client
                   and 1 <= BATTLE_POKEMON5.get(raw, "species", h) <= 649 for h in hs):
                return hs
        return None

    def front_fighters(self, raw):
        """{place: the place in the team of my Pokémon there} for the ones on the field (as many as the battle's rule
        puts per side: 2 in a double, 3 in a triple; half of it beside a partner), places 0, 2, 4 as Gen 4's table
        (the player's even ones), when the team has that Pokémon there (its battle number); {} when not found."""
        front = self.front(raw)
        if not front or not self.held(self.party_at):
            return {}
        self.front_at = front   # (hp_bars)
        out, count = {}, int(raw[self.party_at - 4])
        per = self.RULE_FIELD.get(self.rule, 1)
        if getattr(self, "partner_at", None):   # (a tag battle: the side's places shared with the partner)
            per = max(1, per // 2)
        for i, h in enumerate(front[:per]):
            bid = BATTLE_POKEMON5.get(raw, "battle_id", h)
            pid = self.mine_ids.get(bid, (None, None))[0]
            if pid is not None and bid < count and pid == int.from_bytes(
                    raw[self.party_at + MON * bid:self.party_at + MON * bid + 4], "little"):
                out[2 * i] = bid
        return out

    def in_battle(self):
        return getattr(self, "battle_kind", 1) if self.fight[2] else 0

    def fighter(self, h):
        """A fighting Pokémon's structure (BATTLE_POKEMON5: species, max HP, HP, item, ability, level, status, attack /
        defence / sp. attack / sp. defence / speed, two types, stat stages (the same order, then accuracy, evasion;
        6 neutral), moves) as damage_ds wants it. Seen on the French Black and Black 2: the stats, types, ability and
        held item (Charcoal) against the team's, Tail Whip / Leer lowering the defence's stage."""
        import damage_ds
        b = BATTLE_POKEMON5.read(self.ram()[h:h + self.BATTLE_READ].tobytes())
        st = b["stat_stages"]
        return {"species": b["species"], "max_hp": b["max_hp"], "hp": b["hp"], "item": b["held_item"],
                "ability": b["ability"], "level": b["level"], "atk": b["attack"], "def": b["defense"],
                "spa": b["sp_attack"], "spd": b["sp_defense"], "spe": b["speed"],
                "types": [damage_ds.TYPES5[t] for t in b["types"] if t < len(damage_ds.TYPES5)],
                "stages": {"atk": st[0], "def": st[1], "spa": st[2], "spd": st[3]}, "stages_all": st,
                "moves": [BATTLE_MOVE5.get(b["moves"], "move", self.BATTLE_MOVE * j) for j in range(4)],
                "friendship": None, "weight": None, "ivs": None}

    def front(self, raw=None):
        """My fighting Pokémon's structures in the battle's order, the ones on the field first: the battle's party of
        the player (six pointers to the structures, then their count; the battle moves the one sent to the front),
        found by a pointer to one of them; [] when not found."""
        mine = {RAM0 + h for h in getattr(self, "mine_at", ())}
        raw = self.ram().tobytes() if raw is None else raw
        w = np.frombuffer(raw[:len(raw) // 4 * 4], "<u4")
        for h in sorted(mine):
            for x in np.flatnonzero(w == h).tolist():
                got = self.front_party(w, raw, mine, x)
                if got is not None:
                    return got
        return []

    @staticmethod
    def front_party(w, raw, mine, x):
        """front's check of a pointer to one of my structures at word x: the battle's party around it (its six
        pointers to my structures, then their count), as offsets; None."""
        for s in range(max(x - 5, 0), x + 1):
            ptrs, n = w[s:s + 6].tolist(), raw[4 * s + 24]
            if x - s < n <= 6 and all(p in mine for p in ptrs[:n]) and not any(ptrs[n:]):
                return [p - RAM0 for p in ptrs[:n]]
        return None

    # the battle's team screen (PLIST5): where its cards, a card page's big button (the Pokémon's name over SHIFT /
    # ECHANGER, or IN BATTLE / AU COMBAT, CANNOT BATTLE) and the back button are touched
    PLIST_TAG = b"b_plist_main.c\0"
    TEAM_SPOTS = ((64, 24), (192, 32), (64, 72), (192, 80), (64, 120), (192, 128))
    TEAM_SEND, TEAM_BACK = (128, 70), (240, 172)

    @classmethod
    def plist(cls, raw):
        """The battle's team screen when it is open (PLIST5, in the main RAM raw): (its cards [(Pokémon's offset in
        the battle's copy of the team, species, HP, max HP)], the card touched, its page shown, the mode (2 after a
        K.O.)); None."""
        at = raw.find(cls.PLIST_TAG)
        while at >= 0 and raw[at - 0x14:at - 0x12] != b"DU":   # (a live heap block: "UD")
            at = raw.find(cls.PLIST_TAG, at + 1)
        if at < 0 or at + 0x18 + PLIST5.size > len(raw):
            return None
        p = PLIST5.read(raw, at + 0x18)
        cards = []
        for c in PLIST_CARD5.read_array(p["cards"], 6):
            if not c["pokemon"]:
                break
            if not (RAM0 <= c["pokemon"] <= RAM0 + len(raw) - MON and 1 <= c["species"] <= 649):
                return None
            cards.append((c["pokemon"] - RAM0, c["species"], c["hp"], c["max_hp"]))
        asked = p["asked"] - RAM0
        mode = PLIST_ASKED5.get(raw, "mode", asked) if 0 <= asked <= len(raw) - PLIST_ASKED5.size else None
        if not cards or p["chosen"] > 6 or p["page"] > 1:
            return None
        return cards, p["chosen"], p["page"], mode

    def team_screen(self, frame=None, party=None):
        """The battle's team screen (the Pokémon to send after a K.O., the POKéMON command; Gen 4's words), for
        `menu:` and for play4 (`fight` / `text` stop there: A would take the card under the cursor): the list of
        cards or a card's page; None when it is not open (read in memory: frame unused)."""
        if self.on_map():
            return None
        raw = self.ram().tobytes()
        got = self.plist(raw)
        if got is None:
            return None
        cards, chosen, page, mode = got
        field = self.RULE_FIELD.get(getattr(self, "rule", None), 1)

        def card(j):
            at, species, hp, top = cards[j]
            m = decode(raw[at:at + MON])
            name = (m["nick"] if m else "") or self.name_of("species", species)
            what = "K.O." if not hp else "au combat" if j < field else ""
            return f"{name}{' N.' + str(m['level']) if m else ''} PV {hp}/{top}{' (' + what + ')' if what else ''}"
        back = f"touch {self.TEAM_BACK[0]} {self.TEAM_BACK[1]} ou press \"b\""
        send = f"touch {self.TEAM_SEND[0]} {self.TEAM_SEND[1]}"
        if page and chosen < len(cards):
            return (f"battle_team_page (page de {card(chosen)} ; son grand bouton au milieu {send} l'envoie au combat, "
                    "sauf s'il affiche IN BATTLE / AU COMBAT ou CANNOT BATTLE (déjà au combat, K.O.) ; résumé et "
                    f"capacités en bas ; retour à la liste : {back})")
        head = ("ton Pokémon est K.O. : quel Pokémon envoyer au combat ?" if mode == 2 else
                "quel Pokémon envoyer au combat ?")
        return (f"battle_team ({head} (toucher sa carte montre sa page, puis son grand bouton au milieu {send} "
                f"l'envoie ; ni un K.O. ni un Pokémon déjà au combat) ; "
                + " ; ".join(f"{card(j)} touch {self.TEAM_SPOTS[j][0]} {self.TEAM_SPOTS[j][1]}"
                             for j in range(len(cards)))
                + (" ; pas de retour : un Pokémon doit remplacer celui qui est K.O.)" if mode == 2 else
                   f" ; retour {back})"))

    def weather(self):
        """The battle's weather: {"sun"} / {"rain"} / set(), None when not found. The game's heap blocks carry their
        source file's name (signature 'DU' 0x14 before it, the data 0x2C after the signature): btl_field.c's first
        u32 is the weather (0 none, 1 sun, 2 rain, then hail, sandstorm), the same as the one the damage uses
        (another copy, at no named place: writing it to rain / sun halved / raised Ember in Black 2)."""
        raw = self.ram().tobytes()
        at = raw.find(b"btl_field.c\0")
        while at >= 0:
            if raw[at - 0x14:at - 0x12] == b"DU":
                w = int.from_bytes(raw[at + 0x18:at + 0x1C], "little")
                return {1: {"sun"}, 2: {"rain"}}.get(w, set())
            at = raw.find(b"btl_field.c\0", at + 1)
        return None

    def max_damage(self, k, i=0):
        """The never-caught guard's bound (server.unowned_guard): (the most HP move k (1-4) of my Pokémon on the field
        can take from the foe at place i of `enemies`, critical hit included; its HP; the move's name), or None when
        not known. In a double battle the one who chooses is not read: the higher of my two. damage_ds does the
        formula, the ROM's table of moves."""
        import damage_ds
        self.battle()
        foes = getattr(self, "foe_at", [])
        front = self.front()[:2 if len(foes) > 1 else 1]
        if not 1 <= k <= 4 or i >= len(foes) or not front:
            return None
        table = damage_ds.move_table(self.name, "bw")
        foe = self.fighter(foes[i])
        mons = [self.fighter(h) for h in front]
        weather = self.weather()
        best = None
        for j, me in enumerate(mons):
            mid = me["moves"][k - 1]
            if not 0 < mid < len(table):
                continue
            partner = mons[1 - j] if len(mons) > 1 else None
            got = damage_ds.max_damage(5, me, foe, mid, table[mid], partner, len(mons) > 1, weather)
            if got is None:
                return None
            if best is None or got > best[0]:
                best = (got, foe["hp"], self.name_of("moves", mid))
        return best

    # --- the map ----------------------------------------------------------------------------------------------
    STRING_MAGIC = 0xB6F8D2EC
    DIRS = ("up", "down", "left", "right")
    # the touch screen's buttons in a battle, for the commands (play4): FIGHT, the four moves, RUN
    UI = {"fight": (128, 78), "moves": ((64, 56), (192, 56), (64, 104), (192, 104)), "run": (128, 176),
          "keep": (128, 104)}   # (keep: NE PAS CHANGER, the lower button of the switch question)
    TEXT_ROWS = ((4, 44), (146, 190))   # where a text box shows on the top screen: a balloon up or down
    TEXT_GRACE = 70                     # frames a balloon may stay closed between two lines of one dialogue

    X0 = MAP_OBJECT5.offset("x")   # (a character's entry, from its tile x: the readers keep the tile x's offset)

    def slot(self, at):
        """The character whose tile x is at `at`: (number, zone, x, z, way it faces, its second word of flags),
        None when the place is not one in use."""
        mem = self.ram()
        if at < 0x40 or at + 0x18 > RAM_LEN:
            return None
        e = READ_MAP_OBJECT5(mem[at - self.X0:at - self.X0 + MAP_OBJECT5.offset("fz") + 4].tobytes())
        status, way, x, z = e["status"], e["facing"], e["x"], e["z"]
        # (flags 0xFFFF....: a stale copy of the player's entry at tile 0, 0, found before the real one in a Black 2
        # state on Route 19: the whole map was read around (0, 0); zone 0xFFFF: another one at 0, 0, in the English
        # White's Pokémon Center after a lost battle)
        if (not status & 1 or status >> 20 or x >= 4096 or z >= 4096 or way > 3 or e["flags"] >> 16 == 0xFFFF
                or e["zone"] == 0xFFFF):
            return None
        if abs(e["fx"] - (x * 0x10000 + 0x8000)) > 0x18000 or abs(e["fz"] - (z * 0x10000 + 0x8000)) > 0x18000:
            return None
        return e["number"], e["zone"], x, z, way, e["flags"]

    def objects(self):
        """The map's characters: (number, zone, x, z, way); the player has the number 255. [] when not on a map."""
        me = self.slot(self.obj_at) if self.obj_at is not None else None
        if not me:
            self.obj_at = None
            if time.time() - self.obj_looked < 0.3:  # (the whole memory: not at every look)
                return []
            self.obj_looked = time.time()
            w = np.frombuffer(self.ram().tobytes(), "<u4").astype(np.int64)
            n = len(w) - 20
            x, z = w[15:15 + n] & 0xFFFF, w[16:16 + n] & 0xFFFF
            # (near the tile's centre, as `slot` takes it: out of a door the player can stand off it, seen in
            # Castelia, 16.16 x 0x41ABCB on tile 66)
            hit = np.flatnonzero((w[2:2 + n] & 0xFFFF == 0xFF) & (w[:n] & 1 == 1) & (x < 4096) & (z < 4096)
                                 & (np.abs(w[17:17 + n] - (x * 0x10000 + 0x8000)) <= 0x18000)
                                 & (np.abs(w[19:19 + n] - (z * 0x10000 + 0x8000)) <= 0x18000))
            for i in hit.tolist():
                if self.slot(4 * i + 0x3C):
                    self.obj_at = 4 * i + 0x3C
                    break
            if self.obj_at is None:
                return []
        out = []
        for k in range(-48, 49):
            o = self.slot(self.obj_at + 0x100 * k)
            if o:
                out.append(o)
        return out

    # a character's sprite (MAP_OBJECT5 "sprite": the events file's sprite, character entry +2: matched on every
    # character of Route 1, French Black). The ones that are no character, the same in the four games: the item balls
    # (110, and 210 / 216 in some routes: all carry the item scripts 7000+, and Foongus / Amoonguss hiding as an item
    # take 210 / 216 with their own script 10510 / 10511, Black Routes 6 and 10), the Strength boulders (0x2003,
    # 0x2005: 3D models; the common script 10000; 0x2003 seen on Black 2's Route 18)
    ITEM_GFX = {110: "Poké Ball", 210: "Poké Ball", 216: "Poké Ball"}
    THING_GFX = {0x2003: "boulder", 0x2005: "boulder"}   # (games.THINGS keys)
    # Trainers (full_map's "trainer": "new" / "beaten"): a person whose script (MAP_OBJECT5 "script", the events
    # file's character +0x0A) is a trainer's, 3000 + n, or 5000 + n for the second one of a double-battle pair (taken
    # as the same trainer, as in Gen 4; White 2's Route 20 has 3175 / 5175: not tried in the game). Gym leaders and
    # story battles have their map's own scripts (White 2's Route 20 scene at (159, 645): script 4): no key. Beaten =
    # a bit of the save's event flags (SAVE5 "event_flags"): TRAINER_FLAG0 + n (Black 2 / White 2: flag 2400 + n of
    # the array at +0x73F0 from the team's block; Black / White: 0x762D bit 4 for n = 0, flag 492 + n if its array
    # is at +0x75F0). Found by talking to trainers with bits set / cleared (no decomp of these games):
    # Black 2 Route 18, 3419 / 3422 not beaten (their bits set: no battle; a bit either side: the battle); Black,
    # Striaton's gym, 3009 / 3010 beaten (their bits cleared: they battle again).
    TRAINER_SCRIPTS = ((3000, 4000), (5000, 6000))
    TRAINER_FLAG0 = {"bw": 492, "b2w2": 2400}

    def trainer_state(self, script, block):
        """"new" / "beaten" for a person with this script (block: the team's block in RAM), None when no
        trainer's."""
        for lo, hi in self.TRAINER_SCRIPTS:
            if lo <= script < hi:
                n = self.TRAINER_FLAG0[self.family] + script - lo
                flags = block + self.at_party("event_flags")
                return "beaten" if int(self.ram()[flags + n // 8]) >> (n % 8) & 1 else "new"
        return None

    def map_objects(self, detail=False):
        """The map's objects now, the player left out: [{"x", "y", "kind": "person" | "item" | "thing", "facing":
        "up" | "down" | "left" | "right" | None}] (full_map's "objects"; facing: a person's only; detail: also
        "what", a thing's or an item's French name). A trainer (a person with a trainer's script) also has
        "trainer": "new" (not beaten yet: it battles when it sees the player or is spoken to) or "beaten"
        (trainer_state; no key while the team, so the save, is not found)."""
        out, mem = [], self.ram()
        if not self.objects():   # (finds the table)
            return out
        block = []   # (the save blocks' start: looked for once a call, only on a map with trainers)
        for k in range(-48, 49):
            at = self.obj_at + 0x100 * k
            o = self.slot(at)
            if not o or o[0] == 255:
                continue
            gfx = MAP_OBJECT5.get(mem, "sprite", at - self.X0)
            if gfx in self.ITEM_GFX:
                kind, what = "item", self.ITEM_GFX[gfx]
            elif gfx in self.THING_GFX:
                kind, what = "thing", None
            else:
                kind, what = "person", None
            d = {"x": o[2], "y": o[3], "kind": kind, "facing": self.DIRS[o[4]] if kind == "person" else None,
                 **(games.thing(self.THING_GFX[gfx]) if kind == "thing" else {})}
            if detail and what:
                d["what"] = what
            script = MAP_OBJECT5.get(mem, "script", at - self.X0)
            if kind == "person" and 3000 <= script < 6000:
                if not block:
                    block.append(self.party_at + PARTY_AT if self.held(self.party_at) else None)
                state = self.trainer_state(script, block[0]) if block[0] is not None else None
                if state:
                    d["trainer"] = state
            out.append(d)
        return out

    def height(self):
        """The player's height in tiles (the y of its 3D place, 16.16, between its x and z: 0 on the ground of
        Route 7, 2 on its walkways, between the two on a ramp); None when not known."""
        if self.obj_at is None or not self.player():
            return None
        return MAP_OBJECT5.get(self.ram(), "fy", self.obj_at - self.X0) / 65536

    def saved_zone(self):
        """The zone the save data names: the one of the last door taken."""
        if not self.held(self.party_at):
            self.party()
            if self.party_at is None:
                return -1
        return self.save5.get(self.ram(), "zone", self.save_at())

    def map_id(self):
        """The zone the player stands in. Outdoors the zones follow each other with no door: the matrix of the
        saved zone says which zone each piece of 32 x 32 tiles belongs to."""
        zone = self.saved_zone()
        z = self.world.zone(zone) if zone >= 0 else None
        m = self.world.matrix(z[0]) if z else None
        p = self.player() if m and m[3] else None
        if p and p[2] // 32 < m[0] and p[3] // 32 < m[1]:
            here = m[3][(p[3] // 32) * m[0] + p[2] // 32]
            if here < 0xFFFF:
                return here
        return zone

    def seamless(self, before, after):
        """Zone `before` -> zone `after` is walked across with no door: both are pieces of one matrix larger than a
        single piece (outdoors: a route and a town; the coordinates go on). A door's zones have their own matrix,
        mostly 1x1 (houses share one: never both sides of a door)."""
        try:
            a, b = self.world.zone(before), self.world.zone(after)
            m = self.world.matrix(a[0]) if a and b and a[0] == b[0] else None
            return bool(m) and m[0] * m[1] > 1
        except (TypeError, ValueError):
            return False

    def facing(self):
        p = self.player()
        return self.DIRS[p[4]] if p else "?"

    # --- the player's head (ram4.ds_player_icon) ------------------------------------------------------------
    # the player's own sprite ids (walking, cycling, surfing), the same in every language: Black / White 1-3
    # Hilbert, 4-6 Hilda; Black 2 / White 2 231-233 Nate, 240-242 Rosa (their table's entries 1-6 are still Hilbert /
    # Hilda: not the player there). Seen in the states: Black 1, Black 2 231 and 233 (surfing)
    PLAYER_SPRITES = {"bw": {1: "hilbert", 2: "hilbert", 3: "hilbert", 4: "hilda", 5: "hilda", 6: "hilda"},
                      "b2w2": {231: "nate", 232: "nate", 233: "nate", 240: "rosa", 241: "rosa", 242: "rosa"}}

    @property
    def family(self):
        return "b2w2" if games.GAMES[self.name]["header"][:3] in ("IRE", "IRD") else "bw"

    def player_icon(self):
        """Path of the PNG of the player's head now (ram4.ds_player_icon), None off the map."""
        return ram4.ds_player_icon(self)

    def player_sprite(self):
        """(sprite id, facing) of the player now (his entry's sprite), None off the map."""
        if not self.objects():   # (finds the table)
            return None
        for k in [0] + [k for k in range(-48, 49) if k]:
            at = self.obj_at + 0x100 * k
            o = self.slot(at)
            if o and o[0] == 255:
                return MAP_OBJECT5.get(self.ram(), "sprite", at - self.X0), self.DIRS[o[4]]
        return None

    def who(self, gfx):
        """Which character a sprite id draws (ram4.DS_PLAYERS' names), None for another one (a scene's pose)."""
        return self.PLAYER_SPRITES[self.family].get(gfx)

    def sprite_frames(self, gfx):
        """The frames (RGBA arrays) of a sprite id, by their numbers (rom5.overworld's table); [] when unknown."""
        if not hasattr(self, "_sprite_files"):
            try:
                self._sprite_files = rom5.overworld(games.rom_path(self.name), self.family)
            except (OSError, ValueError, struct.error):
                self._sprite_files = (None, {})
        archive, table = self._sprite_files
        return rom4.sprite(games.rom_path(self.name), archive, table[gfx])[1] if gfx in table else []

    def box_open(self, frame):
        """A text box is on the top screen: one of a balloon's two places is mostly white, or the game's own
        message box (an item received...) is there: dark, between two light lines, up or down."""
        if any(np.count_nonzero(frame[a + 2:b - 4, 16:240].min(axis=2) > 225) > 0.6 * (b - a - 6) * 224 for a, b in self.TEXT_ROWS):
            return True
        for a, b in self.TEXT_ROWS:
            # (two full lines of white text leave it only 70 % dark: its margins, over and under the text, are
            # what stays dark from side to side)
            dark = frame[a:b, 16:240].max(axis=2) < 90
            if dark[8:-8].mean() > 0.5 and min(dark[2:10].mean(axis=1).max(), dark[-10:-2].mean(axis=1).max()) > 0.9:
                light = [max((frame[y, 16:240].min(axis=1) > 225).mean() for y in rows)
                         for rows in (range(max(0, a - 3), a + 7), range(b - 7, min(191, b + 4)))]
                if min(light) > 0.45:
                    return True
        return False

    def battle_menu(self, frame):
        """The battle waits for a command: the touch screen shows the big red FIGHT disc. Not while the player
        walks on the map: the touch screen is then the C-Gear (its skin can be red)."""
        if self.on_map():
            return False
        low = frame[192:384].astype(np.int16)
        return int(((low[:, :, 0] > 150) & (low[:, :, 1] < 80) & (low[:, :, 2] < 100)).sum()) > 8000

    def switch_ask(self, frame):
        """A trainer's battle asks "Voulez-vous changer de Pokémon ?" (its next Pokémon comes): the touch screen
        shows two wide dark grey buttons (CHANGER DE POKÉMON at y 36..75, NE PAS CHANGER at y 84..123), each
        framed by a light grey line (0x797979) over and under it, from x 32 to 224 (seen in Black 2). Black / White:
        the same buttons framed by white lines, 2 pixels high, at y 34, 76, 82, 124. A move to learn shows the same
        two buttons ("Give up on X!" / "Don't give up on X!"): its lower one is not labelled with the keep word."""
        return self.two_buttons(frame) and self.keep_label()

    def keep_label(self):
        """The switch question's lower button is labelled with the game's keep word: its buffer (32 characters, the
        word's length) still starts with its first letters (the rest is overwritten once drawn)."""
        word = self.word("keep")
        raw = self.ram().tobytes()
        head = word[:2].encode("utf-16-le")
        for i in np.flatnonzero(np.frombuffer(raw[:len(raw) // 4 * 4], "<u4") == self.STRING_MAGIC).tolist():
            at = 4 * i - 4
            if (at >= 0 and raw[at:at + 4] == struct.pack("<HH", 32, len(word))
                    and raw[at + 8:at + 12] == head):
                return True
        return False

    def two_buttons(self, frame):
        """Two wide dark buttons on the touch screen in a battle (see switch_ask): the switch question, or a move
        to learn (its buttons give it up or not, or delete an old move)."""
        if self.on_map():
            return False
        low = frame[192:384, 40:216].astype(np.int16)
        light = ((np.abs(low - 0x79) < 16).all(axis=2) | (low > 240).all(axis=2)).mean(axis=1) > 0.95
        rows = set(np.flatnonzero(light).tolist())
        return any(all(any(a + d + e in rows for e in (-1, 0, 1)) for d in lines)
                   and a + lines[0] // 2 not in rows and a + (lines[1] + lines[2]) // 2 not in rows   # (dark buttons)
                   for lines in ((39, 48, 87), (42, 48, 90)) for a in rows)

    # the player's second word of flags (seen on the French Black): 0x4602 walking freely, 0x400A during a dialogue
    # or a scene, 0x400F / 0xC607 during a battle and the screens that follow it (Pokédex page, nickname)
    AWAY, SCRIPT = 0x5, 0x8

    STILL = 0x400   # (that word: clear while the player turns, steps or jumps a ledge; and during a script)
    FLASH = True    # (walk_dir: a wild battle's flash is seen on the picture before the battle's flags)

    def moving(self):
        """The player is turning, stepping or jumping (a ledge's jump lasts about 32 frames, a step 16)."""
        p = self.player()
        return bool(p) and not p[5] & (self.STILL | self.SCRIPT)

    def busy(self):
        """A script runs (a dialogue, a scene), or a text box is on screen (the C-Gear's own, on the touch screen,
        too)."""
        p = self.player()
        frame = self.emu.frame()
        return bool(p and p[5] & self.SCRIPT) or bool(self.box_open(frame)) or bool(p and self.cgear_box(frame))

    # the save data's C-Gear bytes (SAVE5 "cgear_on", "cgear_got"): the C-Gear is on, the player has it (seen in
    # both families: 0 0 before it is given, 1 1 on, 0 1 off, switched by its power button too; bit 2 of the options
    # word's second byte follows "on" as well)
    CGEAR_MSG = (128, 30)   # (a touch there passes its messages: A does not in Black / White)

    def cgear(self):
        """"on" / "off" (received, switched on or off); None: not received yet."""
        if self.party_at is None:   # (not looked for yet: a command right after a load, before any `state`)
            try:
                self.party()
            except Exception:  # noqa: BLE001  (memory being rewritten: not known now)
                pass
        if not self.held(self.party_at):
            return None
        mem, s = self.ram(), self.save_at()
        on, got = (self.save5.get(mem, k, s) for k in ("cgear_on", "cgear_got"))
        return ("on" if on else "off") if got == 1 and on <= 1 else None

    def cgear_ask(self):
        """The hint for the C-Gear's own question (its power button touched): off, it asks to switch it on and start
        wireless communication; on, to switch it off. The agents play without it."""
        yes, no = self.word("yes"), self.word("no")
        if self.cgear() == "on":
            return (f"le C-Gear demande sur l'écran du bas s'il faut le désactiver : réponds {yes} (touch 205 58) pour "
                    f"l'éteindre, le jeu se joue sans ({no} = touch 205 80)")
        return (f"le C-Gear demande sur l'écran du bas s'il faut l'activer (communication sans fil) : réponds {no} "
                f"(touch 205 80 ; {yes} = touch 205 58) : le jeu se joue sans")

    def cgear_box(self, frame):
        """The C-Gear's own message on the touch screen (its power button touched: a warning, "Activer le C-Gear et
        démarrer la communication sans fil ?", or "Désactiver..." when it is on, with OUI / NON tabs on the right,
        then a line or two, passed with a touch on them): "question" /
        "message" / None. Its texts are not among the game's strings: seen on the picture, white boxes over the
        C-Gear's blue frame (its left edge). The C-Gear itself (on: dark with cyan rings; off: the rings alone;
        before it is received: blue stripes) has no white."""
        low = frame[192:384].astype(np.int16)
        edge = low[:, 0:3]
        if ((edge[:, :, 0] < 24) & (edge[:, :, 2] > 40) & (edge[:, :, 2] < 120)).mean() < 0.6:
            return None
        if int(((low[:, 16:240].min(axis=2) > 230).mean(axis=1) > 0.85).sum()) < 40:
            return None
        tabs = (np.abs(low[50:94, 186:250] - (0x38, 0x38, 0x51)) < 12).all(axis=2).mean()
        return "question" if tabs > 0.5 else "message"

    def on_map(self):
        """The map is on screen with the player on it (not a battle nor the screens after it)."""
        p = self.player()
        return bool(p) and not p[5] & self.AWAY

    def place(self, zone):
        z = self.world.zone(zone) if zone >= 0 else None
        v = self.names.get("places") or []
        return v[z[1]] if z and 0 < z[1] < len(v) else ""

    def loaded_files(self, zone):
        """The map files whose tiles the game holds in RAM (u16 32, u16 32, then a file's whole tile section), looked
        for at most once a second in a zone. Old ones can stay there (freed, not cleared)."""
        if self.loaded[1] == zone and time.time() - self.loaded[0] < 1:
            return self.loaded[2]
        raw = self.ram().tobytes()
        index, got = self.world.tiles_index(), set()
        for i in np.flatnonzero(np.frombuffer(raw[:len(raw) // 4 * 4], "<u4") == 0x00200020).tolist():
            n = index.get(raw[4 * i + 4:4 * i + 4 + 8 * 1024])
            if n is not None:
                got.add(n)
        self.loaded = (time.time(), zone, got)
        return got

    def replaced(self, zone, files, near):
        """The matrix's map files, with those the game replaced at run time (seen: Black / White's bedroom after the
        first battle, the furniture knocked about: another file, its tiles in RAM, the matrix's own not there). A
        piece of `near` (indexes in `files`) whose file is not in RAM takes the file in RAM that is in no matrix
        place and differs least from it (in its walls, at most 96 tiles)."""
        try:
            loaded = self.loaded_files(zone)
        except (ValueError, IndexError):
            return files
        extra = [n for n in loaded if n not in files]
        if not extra:
            return files
        key = (tuple(files), frozenset(loaded), tuple(near))
        if getattr(self, "_replaced", (None,))[0] == key:
            return self._replaced[1]
        out = list(files)
        for k in near:
            base = self.world.piece(files[k])
            if not base or files[k] in loaded:
                continue

            def walls(n):
                p = self.world.piece(n)
                return sum((a & 1) != (b & 1) for ra, rb in zip(p, base) for a, b in zip(ra, rb)) if p else 1024
            best = min(extra, key=walls)
            if walls(best) <= 96:
                out[k] = best
        self._replaced = (key, out)
        return out

    # the tiles' heights: a map file's tile has its slope (first word: 0 when flat) and an entry of a table of heights
    # (second word): i32, minus the height in 16.16 tiles (Black 2: entry 3 -> 0, 51 -> 1, 0 -> 2, 23 -> -1.5; Black:
    # 0 -> 0, 14 -> 1). The table is in the field's overlay (Black / White 21, Black 2 / White 2 36), found in RAM by
    # the code that reads it: its literal pool (after its "pop {r3-r7, pc}") holds the slopes' table, then this one.
    # Tried in game (White 2, a tile's entry changed in RAM): a step to a flat tile 1 higher or lower is walked, 1.5 or
    # 2 is not (Aspertia gym's platform is 2 over the ground: left by its stairs, sloped tiles).
    HEIGHT_CODE = bytes.fromhex("0221415e029a0391042140")

    def heights_at(self):
        """Offset in RAM of the table of heights, None when it is not there (the field's overlay not loaded)."""
        mem, at = self.ram(), getattr(self, "_heights", None)
        if at and mem[at[0]:at[0] + len(self.HEIGHT_CODE)].tobytes() == self.HEIGHT_CODE:
            return at[1]
        if time.time() - getattr(self, "_heights_looked", 0.0) < 2:
            return None
        self._heights_looked, self._heights = time.time(), None
        raw = mem.tobytes()
        i = raw.find(self.HEIGHT_CODE)
        while i >= 0:
            j = raw.find(b"\xf8\xbd", i, i + 0xA0)
            if j >= 0:
                k = (j + 5) // 4 * 4
                slopes, heights = struct.unpack_from("<II", raw, k)
                if RAM0 < slopes < heights < RAM0 + len(raw) - 0x4000:
                    self._heights = (i, heights - RAM0)
                    return heights - RAM0
            i = raw.find(self.HEIGHT_CODE, i + 1)
        return None

    def walk_grid(self):
        """({(x, z): character} of the pieces of map around the player, the characters' tiles, (x, z) of the
        player, {(x, z): direction} of the doors taken by walking on from them). The terrain comes from the ROM."""
        p = self.player()
        zone = self.saved_zone()
        z = self.world.zone(zone) if p and zone >= 0 else None
        m = self.world.matrix(z[0]) if z else None
        if not m:
            return {}, set(), None, {}
        width, height, files, zones = m
        grid, ways, self.entries, here = {}, {}, {}, set()
        levels, hat, hcache, mem = {}, self.heights_at(), {}, self.ram()

        def level(e):
            """The height of a flat tile, by its plane entry e: (slope, entry b in the field's table of heights) (None:
            sloped, or not known; b 4094, 4095 and more: no height of their own)."""
            slope, b = e
            if slope or hat is None or b >= 4094:
                return None
            if b not in hcache:
                v = -int.from_bytes(mem[hat + 4 * b:hat + 4 * b + 4].tobytes(), "little", signed=True) / 65536
                hcache[b] = v if abs(v) <= 64 else None
            return hcache[b]
        cx, cz = p[2] // 32, p[3] // 32
        files = self.replaced(zone, files, [j * width + i for j in range(max(0, cz - 1), min(height, cz + 2))
                                            for i in range(max(0, cx - 1), min(width, cx + 2))])
        for j in range(max(0, cz - 1), min(height, cz + 2)):
            for i in range(max(0, cx - 1), min(width, cx + 2)):
                piece = self.world.piece(files[j * width + i])
                if not piece:
                    continue
                here.add(zones[j * width + i] if zones else zone)
                up = self.world.piece2(files[j * width + i])
                planes = None if up else self.world.planes.get(files[j * width + i])
                self.walk_piece(piece, up, planes, 32 * i, 32 * j, grid, levels, level)
        for zid in here | {zone}:
            for x, zz, way in self.world.warps(zid):
                if (x, zz) not in grid:
                    continue
                if way and grid[(x, zz)] == "#":
                    self.entries[(x, zz)] = way     # a door or stairs in a wall: walked into, its way
                if way:
                    ways[(x, zz)] = way             # and when the player stands on it: one more step, its way
                grid[(x, zz)] = "D"
        objs = self.objects()
        self.last_grid, self.levels = grid, levels
        return grid, {(o[2], o[3]) for o in objs if o[0] != 255}, (p[2], p[3]), ways

    def walk_piece(self, piece, up, planes, bx, bz, grid, levels, level):
        """walk_grid's work on one piece of map (its first tile at bx, bz): its tiles' characters into grid, the
        heights of its flat tiles into levels. up: its upper layer (None: one level); planes: its tiles' (slope,
        height entry) (None on two levels); level: walk_grid's height of a plane entry."""
        def kind(f):
            return self.world.LEDGES.get(f >> 16) or ("~" if f & 0x10 else '"' if f & 0x20 else "#" if f & 1 else ".")
        for dz, row in enumerate(piece):
            for dx, f in enumerate(row):
                # (a walkway's tile, kind 0xBE, in the ground layer: its pillar or its end, a wall from below
                # though its flags say nothing: seen on Route 7)
                c = "#" if up and f >> 16 == 0xBE else kind(f)
                # (two levels: "=" where the upper one can be walked over grass, water or ground: a walkway, a
                # bridge. Over a wall it stays a wall: trees, a tower's roof, out of reach; where the upper one is a
                # wall the ground is all there is: most of a town's upper layer)
                if up and (c2 := kind(up[dz][dx])) != c and c2 in '."' and c in '."~':
                    c = "="
                grid[(bx + dx, bz + dz)] = c
                # (a flat tile's height: goto takes no step of more than 1)
                if planes and c in '."' and (h := level(planes[dz][dx])) is not None:
                    levels[(bx + dx, bz + dz)] = h

    def full_map(self):
        """The window's minimap (ram4.ds_full_map): walk_grid's tiles, where each warp leads (the place of its zone),
        the map's objects, the places beside the player's in an outdoor matrix. None off the map."""
        grid, _, me, _ = self.walk_grid()
        if not grid or me is None:
            return None
        zone, here = self.saved_zone(), self.map_id()
        z = self.world.zone(zone) if zone >= 0 else None
        m = self.world.matrix(z[0]) if z else None
        if not m:
            return None
        width, height, _, zones = m
        if zones:   # (the matrix's filler pieces, zone 0xFFFFFFFF, files 104 / 106 in White: loaded and walled like
            # the others, off the map for the window, as Gen 4's (ram4_field.no_filler))
            grid = {p: c for p, c in grid.items()
                    if not 0 <= (k := (p[1] // 32) * width + p[0] // 32) < len(zones) or zones[k] != 0xFFFFFFFF}

        def name(n):
            return self.place(n) if 0 <= n < 0xFFFF else ""

        def dest(x, zz):
            k = (zz // 32) * width + x // 32
            for zid in ([zones[k]] if zones and 0 <= k < len(zones) else []) + [zone, here]:
                d = self.world.warp_dests(zid).get((x, zz)) if 0 <= zid < 0xFFFF else None
                if d is not None:
                    return name(d) or f"zone {d}"
            return "lieu inconnu"
        start = (me[1] // 32) * width + me[0] // 32
        key = (zone, here, start)
        if getattr(self, "_exits", (None,))[0] != key:
            self._exits = (key, ram4.matrix_exits(width, height, zones, start, name)
                           if zones and width * height > 1 and 0 <= start < len(zones) else {})
        objects = self.map_objects()
        # (the tiles' real colours; ds_photo's name of the map: an outdoor matrix's zones share its coordinates, a
        # room's matrix is its own)
        key = f"m{z[0]}" if width * height > 1 else f"m{z[0]}-{zone}"
        try:
            photo = ds_ground.map_colours(self, key, self.ground_cells(m, zone, grid), objects, me)
        except Exception:  # noqa: BLE001  (its colours must never lose the map)
            photo = {}
        return ram4.ds_full_map(self, (zone, here), grid, me, objects, dest, self._exits[1],
                                self.world.zone_space(here if here >= 0 else zone), photo)

    def ground_cells(self, m, zone, grid):
        """ds_ground's pieces under the tiles of `grid` in the matrix m (`World.matrix`): {(column, row): (files, area,
        season)}; a piece's area is its own zone's, else the zone's given."""
        width, height, files, zones = m

        def area(k):
            z = zones[k] if zones and zones[k] < 0xFFFF else zone
            return struct.unpack_from("<H", self.world.zones, self.world.ZONE * z + 2)[0]
        cells = ds_ground.round_about({(x // 32, z // 32) for x, z in grid}, width, height,
                                      lambda k: files[k] if files[k] < 0xFFFF else None)
        now = ds_ground.season(self, struct.unpack_from("<H", self.world.zones, self.world.ZONE * zone + 2)[0])
        return {(i, j): (around, area(j * width + i), now) for (i, j), around in cells.items()}

    def grid(self, rx=7, rz=5):
        """The tiles around the player, one line per row (north first)."""
        grid, npcs, me, _ = self.walk_grid()
        if not grid or me is None:
            return None
        return ["".join("@" if (x, z) == me else "N" if (x, z) in npcs else grid.get((x, z), "?")
                        for x in range(me[0] - rx, me[0] + rx + 1)) for z in range(me[1] - rz, me[1] + rz + 1)]

    def look_texts(self):
        """The texts the game built since the last call (what was just said or shown), newest last."""
        raw = self.ram().tobytes()
        now, changed, small, big = {}, [], [], {}
        before = list(self.seen.values())   # (the texts of the last look)
        u32 = np.frombuffer(raw, "<u4")
        marked = np.flatnonzero(u32 == self.STRING_MAGIC)
        # Black 2 / White 2: what a character says is in a buffer of 1280 characters whose mark is 0 (the text
        # as written in the game's files, and the same with its names filled in); known by its end mark
        plain = np.flatnonzero((u32[:-1] & 0xFFFF == 0x500) & (u32[1:] == 0)) + 1
        for n, i in enumerate(np.concatenate([marked, plain]).tolist()):
            at = 4 * i - 4
            if at < 0:
                continue
            cap, size = int.from_bytes(raw[at:at + 2], "little"), int.from_bytes(raw[at + 2:at + 4], "little")
            if not 0 < size <= cap <= 2048 or at + 10 + 2 * size > len(raw):
                continue
            if n >= len(marked) and (size < 4 or raw[at + 8 + 2 * size:at + 10 + 2 * size] != b"\xff\xff"):
                continue
            s = rom5.text(np.frombuffer(raw[at + 8:at + 8 + 2 * size], "<u2").tolist()).strip()
            if len(s) < 2:
                continue
            now[at] = s
            if self.seen.get(at) != s:
                (changed if cap >= 64 else small).append(s)
                if cap >= 64:
                    big[s] = (at, cap, size)
        # (the very first look: everything is new, nothing was just said. Not "no string seen yet": in Diamond /
        # Pearl the first dialogue builds the first strings, and it was taken for that first look)
        first, self.seen = not getattr(self, "looked_texts", False), now
        self.looked_texts = True
        if first:  # (the first look: everything is new, nothing was just said)
            self.said, self.choices = [], []
            return []
        # Black 2: a question's yes / no labels are built in the dialogue's own buffers, over the question ("Non",
        # its end mark, then the question's rest: seen on the C-Gear's "Activer le C-Gear et démarrer la
        # communication sans fil ?"): the label is no line said, the rest is (its first letters lost). A name alone
        # (the player's, filled into a message) is no line said either.
        labels, kept = {s for s in small if len(s) <= 12 and "\n" not in s}, []
        for s in changed:
            at, cap, size = big.get(s, (0, 0, 0))
            if s in labels and cap:
                w = np.frombuffer(raw[at + 10 + 2 * size:at + 8 + 2 * cap], "<u2").tolist()
                while w[:1] == [0xFFFF]:   # (English: "NO" written over "YES", the longer one's end mark left)
                    w = w[1:]
                rest = rom5.text(w[:w.index(0xFFFF)]).strip() if 0xFFFF in w[8:] else ""
                if len(rest) >= 8 and not any(rest in o for o in changed + before):
                    kept.append("…" + rest)
                continue
            if cap <= 64 and len(s) <= 12 and not any(c in s for c in " \n"):
                continue
            kept.append(s)
        changed = kept
        filled = [s for s in changed if rom4_insert not in s]
        changed = filled or [s.replace(rom4_insert, "…") for s in changed]
        out = []
        for s in changed:
            if s not in out and not any(s in o for o in out):
                out = [o for o in out if o not in s] + [s]
        asked = (self.said, self.choices)   # (what the last look, or `text`, left)
        # (a command's own texts: fight, run and catch leave them in keep_said, the server's look after it adds to them)
        prior, self.keep_said = getattr(self, "keep_said", None), None
        self.said = (prior + [s for s in out if s not in prior])[-8:] if prior else out[-6:]
        # (a label is text the game could show: a buffer of something else decodes to Hangul, symbols: not one)
        self.choices = [s for s in dict.fromkeys(small) if "\n" not in s and rom4_insert not in s
                        and all(ord(c) < 0x2000 or c in "…‥“”‘’♂♀★♪→←↑↓" for c in s)][:8] if self.on_map() else []
        if not 2 <= len(self.choices) < 7:  # (one short text alone: a place's name, the player's; many: a menu's labels)
            self.choices = []
        if (not self.choices and not changed and not small and asked[1] and self.on_map() and self.busy()
                and all(c in now.values() for c in asked[1])):   # (its labels still in memory: not answered)
            self.said, self.choices = asked   # (the question asked at an earlier look still waits: nothing changed)
        return self.said

    # --- the PC's boxes -----------------------------------------------------------------------------------------
    # In the save before the team's block (SAVE5: PKHeX's SAV5 layout, checked in RAM on the French Black 2 and
    # Black): the boxes' layout at the save's start (the current box, the 24 names (20 UTF-16 each), the wallpapers
    # +0x3C4, the number of boxes open: 8 at first, 16 and 24 as they fill up), then the 24 boxes (0x1000 each: 30
    # Pokémon of 136 bytes, Gen 4's form with a UTF-16 nickname).
    BOX_COUNT = 24

    def boxes(self):
        """The PC's boxes the game has opened: {"current", "capacity", "boxes": [{"name", "mons": [None or a
        Pokémon]}]}; None when no save is loaded (title screen). Decoded again only when their bytes change."""
        try:
            if not self.held(self.party_at):
                self.party()
                if not self.held(self.party_at):
                    return None
            mem, at, sv = self.ram(), self.save_at(), self.save5
            if at < 0:
                return None
            raw = mem[at:at + sv.offset("boxes") + BOX5 * self.BOX_COUNT].tobytes()
            cache = getattr(self, "_boxes", None)
            if cache and cache[0] == raw:
                return self.with_shown(cache[1])
            current, opened = sv.get(raw, "current_box"), sv.get(raw, "boxes_open")
            if not 0 < opened <= self.BOX_COUNT or current >= opened:
                return None
            groups = ram4.growth_groups(self.name, GROWTH_AT[5])
            out = []
            for k in range(opened):
                names = sv.offset("box_names") + BOX_NAME * k
                words = np.frombuffer(raw[names:names + BOX_NAME], "<u2").tolist()
                name = "".join(chr(w) for w in words[:words.index(0xFFFF)] if w < 0xE000) if 0xFFFF in words else ""
                mons = [self.box_slot(raw, sv.offset("boxes") + BOX5 * k + ram4.BOX_MON * s, s, groups)
                        for s in range(30)]
                out.append({"name": name.strip(), "mons": mons})
            if not all(b["name"] for b in out):
                return None
            result = {"current": int(current), "capacity": 30, "boxes": out}
            self._boxes = (raw, result)
            return self.with_shown(result)
        except Exception:  # noqa: BLE001  (memory being rewritten: next look)
            return None

    def box_slot(self, raw, o, s, groups):
        """One slot of a box (`boxes`: its Pokémon at offset o of the boxes' bytes, slot s) in the window's form, or
        what decode_box gave for an empty one."""
        m = ram4.decode_box(raw[o:o + ram4.BOX_MON], gen=5)
        if not m:
            return m
        group = groups[m["species"]] if m["species"] < len(groups) else 0
        level = ram4.level_of(m["exp"], group)
        full = m
        m = {"slot": s, "species": self.name_of("species", m["species"]).upper(), "dex": m["species"],
             "level": level, "nick": m["nick"], "uid": f"{m['pid']:08x}",
             "gender": m["gender"], "shiny": m["shiny"], "form": m["form"],
             "item": self.name_of("items", m["item"]) if m["item"] else "", "egg": m["egg"]}
        m.update(ram4.box_card(self, full, 5, level, group, self.types_of(full["species"]), self.move_and_pp))
        return m

    # --- the storage system's screen (bottom screen) ----------------------------------------------------------------
    # Gen 5's heap blocks carry the name of the source file that asked for them (header: "UD", size, prev, next, ...,
    # the name +0x14, the data +0x2C): found by name. The box application is "box2_seq.c". Its cursor is a
    # "cursor_move.c" block (ds_layouts.CURSOR5: the table of the cursor's places (x, y on the bottom screen, ...),
    # the place now), which points into the application's arguments (BOX_ARGS5: the box shown, the slot picked and
    # its box (0xFF: the team), a Pokémon or an item held, the box list's first line, the number of the screen's
    # step). The table tells the screen: the box (place 30 the
    # title at (84, 16); a Pokémon's side menu = the places at x 212), the team panel (6 places at x 40 / 80), the
    # box's menu (4 places at x 212, y 60..132), wallpapers (6 places at x 212 from y 12: the first one unused), the
    # box list (place 0 unused, 4 lines 34 apart: box = place - 1 + first line). A question is an "app_taskmenu.c"
    # block: +0 its cursor, +0x1C its items {strbuf*, u32, u32}. The labels: the ROM's box texts (a/0/0/2 file 9
    # Black / White, 13 Black 2 / White 2, the same entries). The mode is nowhere but in the step (an enum of the
    # code, per family) or the PC menu's choice; remembered while no state is loaded. Found on the French Black and
    # Black 2, checked on the English White 2.
    BOX_TAG, CURSOR_TAG, TASK_TAG = b"box2_seq.c\0", b"cursor_move.c\0", b"app_taskmenu.c\0"
    BOX_TEXTS = {"IRB": 9, "IRA": 9, "IRE": 13, "IRD": 13}
    # the steps of each mode (the code's steps are grouped by mode: seen MOVE 0x11 / 0x14 / 0x15, Black / White
    # WITHDRAW 0x2C, DEPOSIT 0x31, MOVE ITEMS 0x39 / 0x3F, Battle Box 0x23; Black 2 / White 2 0x36, 0x3B, 0x43 / 0x49 /
    # 0x4A); the box's menu, wallpapers, box list and questions come after them, for every mode
    STORAGE_STEPS = {"bw": ((0x11, "move"), (0x23, "battle"), (0x2C, "withdraw"), (0x31, "deposit"), (0x39, "items"),
                            (0x5E, None)),
                     "b2w2": ((0x11, "move"), (0x23, "battle"), (0x36, "withdraw"), (0x3B, "deposit"),
                              (0x43, "items"), (0x6A, None))}
    # the application's block: 0 while the wallpapers' categories show, then the category picked + 1 (its list)
    WALLPAPER_AT = {"bw": 0xA17C, "b2w2": 0xA55C}
    # a Pokémon's side menu by mode (entries of the box texts); items: holding an item / not
    SIDE_MENUS = {"withdraw": (78, 74, 76, 77, 80), "deposit": (79, 74, 76, 77, 80), "move": (81, 74, 75, 76, 77, 80),
                  "items": (94, 92, 80)}

    @staticmethod
    def tagged(raw, name):
        """Data offsets of the heap blocks named `name`."""
        out, i = [], raw.find(name)
        while i >= 0:
            if raw[i - 0x14:i - 0x12] == b"DU":   # (the code's own copy of the name is no block)
                out.append(i + 0x18)
            i = raw.find(name, i + 1)
        return out

    def box_words(self):
        """The ROM's box texts ([] when not found)."""
        if not hasattr(self, "_box_words"):
            self._box_words = []
            try:
                rom = rom4.Rom(games.rom_path(self.name))
                try:
                    data = rom.file(rom5.ARCHIVE)
                finally:
                    rom.f.close()
                files = rom4.narc(data) if data else []
                n = self.BOX_TEXTS.get(games.GAMES[self.name]["header"][:3], -1)
                s = [t.strip().replace("⒆⒇", "PKMN") for t in rom5.strings(files[n])] if 0 <= n < len(files) else []
                if len(s) > 111 and s[31] and s[74]:
                    self._box_words = s
            except (OSError, ValueError, IndexError, struct.error):
                pass
        return self._box_words

    def question(self, raw):
        """(cursor, labels) of the question shown over the storage screen (an app_taskmenu), None."""
        u32 = lambda o: int.from_bytes(raw[o:o + 4], "little")   # noqa: E731
        for d in self.tagged(raw, self.TASK_TAG):
            items = u32(d + 0x1C) - RAM0
            labels = []
            while 0 <= items < RAM_LEN - 12 * 8 and len(labels) < 8:
                s = u32(items + 12 * len(labels)) - RAM0
                if not 0 <= s < RAM_LEN - 8 or u32(s + 4) != self.STRING_MAGIC:
                    break
                size = int.from_bytes(raw[s + 2:s + 4], "little")
                text = raw[s + 8:s + 8 + 2 * min(size, 40)].decode("utf-16-le", "replace")
                labels.append(text.split("￿")[0].strip())
            if len(labels) >= 2 and raw[d] < len(labels):
                return raw[d], labels
        return None

    def storage_screen(self):
        """The storage screen while it is open, read in memory (ram4.touch_storage), None."""
        try:
            mem = self.ram()
            at = getattr(self, "box_tag_at", None)
            if (at is None or mem[at:at + len(self.BOX_TAG)].tobytes() != self.BOX_TAG
                    or mem[at - 0x14:at - 0x12].tobytes() != b"DU"):
                at = self.box_tag_find(mem)
                if at is None:
                    return None
            raw = mem.tobytes()
            curs = self.tagged(raw, self.CURSOR_TAG)
            if not curs:
                return None
            cur = self.cursor_at = curs[0]
            param = CURSOR5.get(raw, "box_args", cur) - RAM0 - BOX_ARGS5_POINTED
            table = CURSOR5.get(raw, "places", cur) - RAM0
            size = CURSOR_PLACE[5]
            if not 0 <= param < RAM_LEN - 0x40 or not 0 <= table < RAM_LEN - size * 48:
                return None
            args = BOX_ARGS5.read(raw, param)
            shown, pick, pick_box, holding = args["box_shown"], args["picked_slot"], args["picked_box"], args["holding"]
            first, step, index = args["list_first"], args["step"], CURSOR5.get(raw, "index", cur)
            boxes = self.boxes()
            if boxes is None or shown >= len(boxes["boxes"]):
                return None
            family = "b2w2" if games.GAMES[self.name]["header"][:3] in ("IRE", "IRD") else "bw"
            mode = self.storage_mode_of(step, family, at)
            words = self.box_words()
            word = lambda k: words[k] if k < len(words) else f"#{k}"   # noqa: E731
            places = [(raw[table + size * k], raw[table + size * k + 1]) for k in range(48)]
            party = self.party()
            held = held_item = None
            if holding and pick != 0xFF:
                if pick_box == 0xFF:
                    src = ram4.party_mon(party, pick)
                else:
                    src = boxes["boxes"][pick_box]["mons"][pick] if pick_box < len(boxes["boxes"]) and pick < 30 else None
                if mode == "items":
                    held_item = (src or {}).get("item") or "?"
                else:
                    held = src
            q = self.question(raw)
            title = places.index((84, 16)) if (84, 16) in places else None
            cursor, menu, jump, other, deposit_to = self.storage_view(raw, at, family, places, index, title, mode, word,
                                                                      first, shown)
            if q:
                menu = {"kind": "question", "options": q[1], "cursor": q[0]}
            out, text = ram4.touch_storage(boxes, shown, mode, cursor, party, menu, held, held_item, jump, other,
                                           jump_to="deposit" if deposit_to else "go")
            out["step"] = step
            out["text"] = text
            return out
        except Exception:  # noqa: BLE001  (memory being rewritten: next look)
            return None

    def box_tag_find(self, mem):
        """storage_screen's search of the box application's heap block (its tag BOX_TAG), in the whole memory: not at
        every look (once in half a second). Sets box_tag_at; None when not found."""
        self.box_tag_at = None
        if time.time() - getattr(self, "box_looked", 0.0) < 0.5:   # (the whole memory: not at every look)
            return None
        self.box_looked = time.time()
        found = self.tagged(mem.tobytes(), self.BOX_TAG)
        if not found:
            return None
        self.box_tag_at = at = found[0] - 0x18
        return at

    def storage_mode_of(self, step, family, at):
        """The storage screen's mode: by its step (STORAGE_STEPS), else the one remembered for this screen (at: its
        block) while no state is loaded, else the PC menu's choice just made; None when not known (the Battle Box
        too: not one of the four modes)."""
        mode = None
        for first_step, m in self.STORAGE_STEPS[family]:
            if step >= first_step:
                mode = m
        loads = ram4.load_count(self.emu)
        known = getattr(self, "storage_mode", (None, None, None))
        if mode:
            self.storage_mode = (at, mode, loads)
        elif known[0] == at and known[2] == loads:   # (the same screen: no state loaded since)
            mode = known[1]
        elif getattr(self, "pc_choice", (None, None))[1] == loads:   # (just opened: the PC menu's choice)
            mode = self.pc_choice[0]
        return None if mode == "battle" else mode

    def storage_view(self, raw, at, family, places, index, title, mode, word, first, shown):
        """storage_screen's screen, told by the cursor's table of places: (cursor, menu, jump, other, deposit_to) for
        ram4.touch_storage (deposit_to: jump is the box a deposit goes to). title: the box title's place (None:
        not shown); word(k): a box text; first: the box list's first line."""
        if places[0] == (24, 36) and title is not None:   # the box, with a side menu or a team panel
            cursor, menu = self.storage_box_cursor(places, index, title, mode, word)
            return cursor, menu, None, None, False
        if all(places[k][0] in (40, 80) for k in range(6)):   # the team's panel (DEPOSIT), its side menu
            cursor, menu = self.storage_panel_cursor(places, index, mode, word)
            return cursor, menu, None, None, False
        if places[0] == (84, 16) and places[1] == (0, 0):   # DEPOSIT: the box to put it in (the title)
            return {"index": index, "place": "menu"}, None, shown, None, True
        if places[0] == (0, 0) and places[1][0] == 212:   # the box list
            return {"index": index, "place": "menu"}, None, index - 1 + first, None, False
        if places[:4] == [(212, 60), (212, 84), (212, 108), (212, 132)]:   # the box's menu
            return ({"index": index, "place": "menu"},
                    {"kind": "box", "options": [word(k) for k in (31, 32, 33, 34)], "cursor": index}, None, None, False)
        if places[0] == (212, 12) and places[5] == (212, 132):   # wallpapers: categories, then their list
            cat = raw[at + 0x18 + self.WALLPAPER_AT[family]]
            ids = (35, 36, 37, 38, 34) if not cat else tuple(range(41 + 4 * (cat - 1), 45 + 4 * (cat - 1))) + (34,)
            return ({"index": index, "place": "menu"},
                    {"kind": "wallpapers" if cat else "wallpaper", "options": [word(k) for k in ids], "cursor": index - 1},
                    None, None, False)
        return ({"index": index, "place": "other"}, None, None,
                "un autre écran du système de stockage (nom, marques, résumé...) ou une transition : B revient", False)

    def storage_box_cursor(self, places, index, title, mode, word):
        """storage_view on the box: (cursor, menu) on a slot, the title, the team beside the box (MOVE, MOVE ITEMS),
        a Pokémon's side menu (its buttons top to bottom), a button."""
        x = places[index][0] if index < 48 else 0
        if index < 30:
            return {"index": index, "place": "box", "slot": index}, None
        if index == title:
            return {"index": index, "place": "title"}, None
        if x in (192, 232):   # (the team beside the box: MOVE, MOVE ITEMS)
            team = sorted((k for k in range(48) if places[k][0] in (192, 232) and places[k][1]),
                          key=lambda k: (places[k][1] // 32, places[k][0]))
            return {"index": index, "place": "party", "party_slot": team.index(index)}, None
        if x == 212:   # a Pokémon's side menu, its buttons top to bottom
            order = sorted((k for k in range(31, 48) if places[k][0] == 212 and places[k][1]),
                           key=lambda k: places[k][1])
            ids = self.SIDE_MENUS.get(mode, ())
            if mode == "items" and len(order) == 2:
                ids = (93, 80)   # (no item held by that Pokémon: GIVE, CANCEL)
            opts = ([word(k) for k in ids] if len(ids) == len(order) else
                    [f"bouton {k + 1}" for k in range(len(order))])
            return {"index": index, "place": "menu"}, {"kind": "mon", "options": opts, "cursor": order.index(index)}
        return {"index": index, "place": "button", "name": word(69) if places[index] == (44, 168) else f"place {index}"}, None

    def storage_panel_cursor(self, places, index, mode, word):
        """storage_view on the team's panel (DEPOSIT): (cursor, menu) on the team, its side menu, a button."""
        order = sorted((k for k in range(6, 20) if places[k][0] == 212 and places[k][1]),
                       key=lambda k: places[k][1])
        if index < 6:
            return {"index": index, "place": "party", "party_slot": index}, None
        if index in order:
            ids = self.SIDE_MENUS.get(mode, ())
            opts = ([word(k) for k in ids] if len(ids) == len(order) else
                    [f"bouton {k + 1}" for k in range(len(order))])
            return {"index": index, "place": "menu"}, {"kind": "mon", "options": opts, "cursor": order.index(index)}
        return {"index": index, "place": "button", "name": word(69) if places[index] == (44, 168) else f"place {index}"}, None

    # The storage system's first menu: a list menu (heap tag "bmp_menulist.c": +0 its entries (strbuf*, u32 id),
    # their count (u16) +0xC in Black 2 / White 2, +0x10 in Black / White, +0x40 scroll + +0x42 row (u16)); the PC's
    # entries: deposit, withdraw, move, Battle Box, move items, see ya (0xF, 0x10, 0x11, 0x14, 0x12, 0x13 in B2 / W2,
    # one less in Black / White).
    MENU_TAG = b"bmp_menulist.c"

    def pc_menu(self):
        """(cursor, labels) of the storage system's first menu while it is open, None."""
        raw = self.ram().tobytes()
        u32 = lambda o: int.from_bytes(raw[o:o + 4], "little")   # noqa: E731
        for data in self.tagged(raw, self.MENU_TAG):
            for count_at in (0xC, 0x10):
                lst, n = u32(data) - RAM0, int.from_bytes(raw[data + count_at:data + count_at + 2], "little")
                if not (0 <= lst < RAM_LEN - 8 * 8 and 4 <= n <= 8):
                    continue
                ids = [u32(lst + 8 * k + 4) for k in range(n)]
                if not (ids[0] in (0xE, 0xF) and ids[1:3] == [ids[0] + 1, ids[0] + 2] and ids[-1] == ids[0] + 4):
                    continue
                labels = []
                for k in range(n):
                    s = u32(lst + 8 * k) - RAM0
                    size = int.from_bytes(raw[s + 2:s + 4], "little") if 0 <= s < RAM_LEN - 8 else 0
                    text = raw[s + 8:s + 8 + 2 * size].decode("utf-16-le", "replace") if size < 64 else ""
                    labels.append(text.split("￿")[0].strip())
                k = int.from_bytes(raw[data + 0x40:data + 0x42], "little") + \
                    int.from_bytes(raw[data + 0x42:data + 0x44], "little")
                return (k if k < n else None), labels
        return None

    def with_shown(self, result):
        """The boxes with "current" = the box the storage screen shows while it is open (the save's current box is
        written only when it closes; the boxes themselves change at once)."""
        try:
            at, cur, mem = getattr(self, "box_tag_at", None), getattr(self, "cursor_at", None), self.ram()
            if at is None or cur is None:
                return result
            if (mem[at:at + len(self.BOX_TAG)].tobytes() != self.BOX_TAG or mem[at - 0x14:at - 0x12].tobytes() != b"DU"
                    or mem[cur - 0x18:cur - 0x18 + len(self.CURSOR_TAG)].tobytes() != self.CURSOR_TAG
                    or mem[cur - 0x2C:cur - 0x2A].tobytes() != b"DU"):
                return result
            param = CURSOR5.get(mem, "box_args", cur) - RAM0 - BOX_ARGS5_POINTED
            shown = BOX_ARGS5.get(mem, "box_shown", param) if 0 <= param < RAM_LEN - 0x40 else 0xFF
            return {**result, "current": shown} if shown < len(result["boxes"]) else result
        except Exception:  # noqa: BLE001
            return result

    def read_state(self):
        st = super().read_state()
        try:
            st["party"] = self.party()
        except Exception:  # noqa: BLE001  (memory being rewritten: next look)
            st["party"] = []
        if self.party_at is None:
            return st
        st["map"] = f"{self.console} : hors carte (combat, menu ou intro), le reste à l'image"
        try:
            p = self.player() if self.on_map() else None
            if p:
                zone = self.map_id()
                place = self.place(zone)
                st.update(blind=False, map=f"{place}, carte {zone}" if place else f"carte {zone}", map_id=zone, x=p[2], y=p[3],
                          facing=self.facing(), grid=self.grid())
                self.walkway_note(st, p)
                cg = self.cgear()
                if cg and not self.busy():   # (not in the X menu, a dialogue: the touch screen is theirs)
                    st["map"] += f" (écran du bas : C-Gear {'allumé' if cg == 'on' else 'éteint'})"
            st["screen"] = [line for s in self.said for line in s.split("\n") if line.strip()][-8:] or None
            box = self.cgear_box(self.emu.frame()) if p else None
            self.scene_menu(st, p, box)
        except Exception:  # noqa: BLE001
            pass
        mem, s, sv = self.ram(), self.save_at(), self.save5
        name = text5(sv.get(mem, "trainer_name", s))
        money = sv.get(mem, "money", s)
        if name and "?" not in name and money <= 9999999:
            st["player"], st["money"] = name, money
            st["badges"] = [str(k + 1) for k in range(8) if sv.get(mem, "badges", s) >> k & 1]
            if sv.get(mem, "dex_magic", s) == DEX_MAGIC:
                st["dex_owned"] = int(np.unpackbits(np.frombuffer(sv.get(mem, "dex_caught", s), np.uint8)).sum())
            pt = self.play_time(mem)
            if pt:
                st["playtime"] = pt
        try:
            st["roamers"] = self.roamers()
        except Exception:  # noqa: BLE001  (memory being rewritten: next look)
            st["roamers"] = []
        if repel := self.repel_steps():
            st["repel"] = repel
        try:
            st["bag"] = [it for _, items in self.pockets(moves=True) for it in items]
            mine, foes = self.battle()
        except Exception:  # noqa: BLE001
            mine, foes = {}, []
        # (by place in the team first: two team members can share a personality)
        ids, pp_ids = (getattr(self, "mine_ids", {}), getattr(self, "fight_pp_ids", {})) if mine else ({}, {})
        for m in st["party"]:
            pid = int(m["uid"], 16)
            got = ids.get(m["slot"])
            if got and got[0] == pid:
                m["hp"] = got[1]
            elif pid in mine:
                m["hp"] = mine[pid]
            got = pp_ids.get(m["slot"])
            now = {mid: (pp, top) for mid, pp, top in (got[1] if got and got[0] == pid else
                                                       getattr(self, "fight_pp", {}).get(pid, []))}
            for move, mid in zip(m["moves"], [i for i in m.get("move_ids", []) if i]):
                if mid in now:
                    move["pp"], move["max_pp"] = now[mid]
        if foes:
            # (the team's Pokémon in front: the window puts its card in the battle box, under the VS)
            front = set(getattr(self, "fighters", {}).values())
            for m in st["party"]:
                m["active"] = m["slot"] in front
            # wild or a trainer's: a wild Pokémon carries the player's own trainer number (SAVE5 "trainer_id", the
            # same as the team's first Pokémon caught by the player)
            mine = sv.get(mem, "trainer_id", s) if self.held(self.party_at) else None
            ot = foes[0].get("ot")
            self.battle_kind = 1 if mine is None or ot is None or ot == mine else 2
            foes = [{k: v for k, v in f.items() if k != "ot"} for f in foes]
            st.update(battle=self.battle_kind, enemies=foes,
                      enemy=next((f for f in foes if f["hp"]), foes[0]),   # (a double battle: the first one still up)
                      menu="combat en cours (./g fight 1..4, ./g run, ou le stylet)" if self.battle_kind == 1 else
                      "combat de dresseur en cours (./g fight 1..4, ou le stylet ; ni fuite ni capture)")
            mark_hp_shown(st, self.hp_bars())
            if self.battle_kind == 2 and getattr(self, "foe_balls", None):
                st["foe_party"] = list(self.foe_balls)
            import balls
            st["menu"] += balls.last_note(self)   # (the bag's last-used bar: one touch instead of the pocket)
            try:
                team = self.team_screen(None, st["party"])
            except Exception:  # noqa: BLE001  (memory being rewritten: next look)
                team = None
            if team:
                st["menu"] = team
        storage = None if foes else self.storage_screen()   # (the PC's storage system: no picture needed)
        if storage:
            st["menu"] = storage["text"]
            st["storage"] = {k: v for k, v in storage.items() if k != "text"}
        else:
            try:   # (a script runs: the player's flags; the whole memory is searched)
                p = None if foes else self.player()
                pcm = self.pc_menu() if self.choices or (p and p[5] & self.SCRIPT) else None
            except Exception:  # noqa: BLE001  (memory being rewritten: next look)
                pcm = None
            if pcm:
                k, labels = pcm
                # (the mode the storage screen opens in: its first steps do not tell it)
                self.pc_choice = (("deposit", "withdraw", "move", None, "items", None)[k] if k is not None else None,
                                  ram4.load_count(self.emu))
                sel = f"cursor {k + 1}/{len(labels)} = {labels[k]} ; " if k is not None else ""
                st["menu"] = f"pc_menu (système de stockage des Pokémon : {sel}{' / '.join(labels)})"
                st["screen"] = [s for s in st["screen"] or [] if s not in labels][-2:] or None
                self.choices = labels
        return st

    def walkway_note(self, st, p):
        """read_state's word on a tile of two levels (p: the player): above or below (the walkways of Route 7 are
        2 tiles up; a step off one's side drops to the ground, like a ledge), added to st["map"]."""
        if (self.last_grid or {}).get((p[2], p[3])) != "=":
            return
        h = self.height()
        if h is not None:
            st["map"] += " (sur la passerelle)" if h >= 1.5 else " (sous la passerelle)" if h < 0.5 else " (sur la rampe)"

    def scene_menu(self, st, p, box):
        """read_state's `menu:` from the screen, the first that holds: the C-Gear's message or question (box:
        cgear_box), choices on screen, a dialogue (st["menu"] left alone when none). p: the player (None off the
        map)."""
        if box:
            st["menu"] = self.cgear_ask() if box == "question" else \
                "le C-Gear affiche un message sur l'écran du bas (./g text, ou touch 128 30, pour le passer)"
            return
        if self.choices and st["screen"]:
            st["menu"] = "choix à l'écran : " + " / ".join(self.choices)
            return
        if p and self.busy():
            st["menu"] = "un dialogue est en cours (./g text pour avancer)"


_dex = {}


def dex_entries(name):
    """The Pokédex's page of each species (pokedex.py's `dex_entries`): Black, White, Black 2, White 2, from the text
    archive and the base stats (ds_layouts.PERSONAL[5]: height in decimetres, weight in hectograms, types; see
    ram4.dex_pages); None when not readable."""
    if name not in _dex:
        import balls
        got = None
        try:
            if games.GAMES[name].get("header", "")[:3] not in ram4.DEX_FILES:   # (not a game of the table: not opened)
                raise KeyError(name)
            rom = rom4.Rom(games.rom_path(name))
            try:
                data = rom.file(rom5.ARCHIVE)
            finally:
                rom.f.close()
            base = ram4.personal_files(name)
            lay = PERSONAL[5]
            end = lay.offset("weight") + 2

            def size(f):
                return lay.get(f, "height"), lay.get(f, "weight")
            national = games.NATIONAL_DEX[5]
            if data and len(base) > national and size(base[1]) == (7, 69):   # (Bulbasaur: 7 dm, 69 hg)
                sizes = [size(f) if len(f) >= end else (0, 0) for f in base]
                types = [[balls.TYPES5[t] for t in dict.fromkeys(lay.get(f, "types")) if t < len(balls.TYPES5)]
                         if len(f) > 8 else [] for f in base]
                got = ram4.dex_pages(name, rom4.narc(data), rom5.strings, national, sizes, types)
        except Exception:  # noqa: BLE001  (a ROM not understood: no pages, never an error for the book)
            got = None
        _dex[name] = got
    return _dex[name]

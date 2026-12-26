"""Gen2Reader: the Gen 2 RAM reader (Gold / Silver / Crystal and their French ROMs). Shared parts in ram_base.py;
module ram re-exports it.
"""
import numpy as np

import boxmon
import forms
import games
import mapart
import pokerus
import shiny
from layout import Layout
from ram_base import (NAME_NOT_SET,
                      FACING_NAMES, JOHTO_BADGES, KANTO_BADGES, TYPES, Reader, ball_state, cgb_rgb, exp_for, has_text,
                      TRANSFORMED, head_png, species_name, stale_foe, status_text, text_of)

# --- layouts: Gen 2's memory structures, named as pokecrystal names them (macros/ram.asm, constants/) ----------------
# (words are big-endian in the Pokémon structs, little-endian in pointers)
BOX_MON = Layout("box_struct", 0x20,
                 ("species", 0x00), ("item", 0x01), ("moves", 0x02, "u8", 4),
                 ("ot_id", 0x06, "u16be"),   # (ID: the original trainer's)
                 ("exp", 0x08, "u24be"),
                 ("stat_exp", 0x0B, "u16be", 5),   # StatExp: HPExp, AtkExp, DefExp, SpdExp, SpcExp
                 ("dvs", 0x15, "u16be"),
                 ("pp", 0x17, "u8", 4),   # (the PP ups in the top 2 bits)
                 ("happiness", 0x1B), ("pokerus_status", 0x1C),
                 ("caught_level", 0x1D), ("caught_location", 0x1E),   # CaughtData: time / level, gender / location
                 ("level", 0x1F))
PARTY_MON = Layout("party_struct", 0x30,   # box_struct, then the status and the stats
                   *BOX_MON.fields.values(),
                   ("status", 0x20), ("hp", 0x22, "u16be"), ("max_hp", 0x24, "u16be"), ("attack", 0x26, "u16be"),
                   ("defense", 0x28, "u16be"), ("speed", 0x2A, "u16be"), ("sp_atk", 0x2C, "u16be"),
                   ("sp_def", 0x2E, "u16be"))
BATTLE_MON = Layout("battle_struct", 0x20,   # wBattleMon, wEnemyMon
                    ("species", 0x00), ("item", 0x01), ("moves", 0x02, "u8", 4), ("dvs", 0x06, "u16be"),
                    ("pp", 0x08, "u8", 4), ("happiness", 0x0C), ("level", 0x0D),
                    ("status", 0x0E),   # (Status: ds 2, the second byte unused)
                    ("hp", 0x10, "u16be"), ("max_hp", 0x12, "u16be"), ("attack", 0x14, "u16be"),
                    ("defense", 0x16, "u16be"), ("speed", 0x18, "u16be"), ("sp_atk", 0x1A, "u16be"),
                    ("sp_def", 0x1C, "u16be"), ("type1", 0x1E), ("type2", 0x1F))
# wMapObjects: 16 map_object structs (0: the player); MAPOBJECT_*
MAP_OBJECT = Layout("map_object", 0x10,
                    ("object_struct_id", 0x0),   # (its object struct once spawned; 0xFF: not spawned)
                    ("sprite", 0x1),
                    ("y_coord", 0x2), ("x_coord", 0x3),   # (map coordinates + 4)
                    ("movement", 0x4),   # (SPRITEMOVEDATA_*: 6-9 standing down, up, left, right)
                    ("radius", 0x5), ("hour_1", 0x6), ("hour_2", 0x7),   # (hour_2: the time of day)
                    ("type", 0x8),   # (MAPOBJECT_PALETTE = MAPOBJECT_TYPE: palette high nybble, type low)
                    ("sight_range", 0x9),
                    ("script", 0xA, "u16"),   # (in the map's script bank, wMapScriptsBank)
                    ("event_flag", 0xC, "u16"))
# wObjectStructs: 13 object structs (0: wPlayerStruct); OBJECT_*
NUM_OBJECT_STRUCTS = 13
OBJECT_STRUCT = Layout("object_struct", 0x28,
                       ("sprite", 0x00), ("map_object_index", 0x01), ("sprite_tile", 0x02),
                       ("movement_type", 0x03), ("flags1", 0x04), ("flags2", 0x05),
                       ("palette", 0x06),   # (the OBJ palette its OAM entries use)
                       ("walking", 0x07),
                       ("direction", 0x08),   # (0 down, 4 up, 8 left, 0xC right)
                       ("step_type", 0x09), ("step_duration", 0x0A), ("action", 0x0B), ("step_frame", 0x0C),
                       ("facing", 0x0D), ("tile_collision", 0x0E), ("last_tile", 0x0F),
                       ("map_x", 0x10), ("map_y", 0x11),   # (standing map coordinates + 4)
                       ("last_map_x", 0x12), ("last_map_y", 0x13), ("init_x", 0x14), ("init_y", 0x15),
                       ("radius", 0x16), ("sprite_x", 0x17), ("sprite_y", 0x18), ("sprite_x_offset", 0x19),
                       ("sprite_y_offset", 0x1A), ("movement_byte_index", 0x1B), ("range", 0x20))
MAP_CONNECTION = Layout("map_connection_struct", 12,   # wNorthMapConnection...
                        ("map_group", 0), ("map_number", 1), ("strip_pointer", 2, "u16"),
                        ("strip_location", 4, "u16"), ("strip_length", 6), ("map_width", 7), ("y_offset", 8),
                        ("x_offset", 9), ("window", 10, "u16"))
# ROM
MOVE = Layout("move (data/moves/moves.asm)", 7,
              ("animation", 0), ("effect", 1), ("power", 2), ("type", 3), ("accuracy", 4), ("pp", 5),
              ("effect_chance", 6))
BASE_DATA = Layout("base_data (BASE_*)", 0x20,
                   ("dex", 0x00),
                   ("stats", 0x01, "u8", 6),   # HP, attack, defense, speed, special attack, special defense
                   ("type1", 0x07), ("type2", 0x08), ("catch_rate", 0x09), ("base_exp", 0x0A),
                   ("items", 0x0B, "u8", 2),
                   ("gender_ratio", 0x0D),   # (0 all male, 0xFE all female, 0xFF genderless)
                   ("unknown_1", 0x0E), ("egg_steps", 0x0F), ("unknown_2", 0x10), ("pic_size", 0x11),
                   ("front_pic", 0x12, "u16"), ("back_pic", 0x14, "u16"), ("growth_rate", 0x16),
                   ("egg_groups", 0x17), ("tmhm", 0x18, "bytes", 8))
OVERWORLD_SPRITE = Layout("OverworldSprites entry (overworld_sprite)", 6,
                          ("pointer", 0, "u16"), ("tiles", 2), ("bank", 3),
                          ("type", 4),   # (1 walking, 2 standing, 3 still: one picture)
                          ("palette", 5))
WARP_EVENT = Layout("warp_event", 5, ("y", 0), ("x", 1), ("warp_id", 2), ("map_group", 3), ("map_number", 4))
TRAINER_HEADER = Layout("trainer header (the trainer macro)", 12,
                        ("event_flag", 0, "u16"), ("trainer_class", 2), ("trainer_id", 3), ("seen_text", 4, "u16"),
                        ("win_text", 6, "u16"), ("loss_text", 8, "u16"), ("script_after", 10, "u16"))
PALETTE = Layout("palette (RGB555 x 4)", 8, ("colors", 0, "u16", 4))   # (MapObjectPals: 8 for each time of day)


class Gen2Reader(Reader):
    """Crystal: WRAMX variables live in bank 1 (the game switches SVBK), party struct 48 bytes,
    species index = Pokédex number, money in binary, two badge sets."""
    gen = 2
    party_struct = PARTY_MON
    battle_struct = BATTLE_MON
    party_size = PARTY_MON.size
    moves_off = PARTY_MON.offset("moves")

    def __init__(self, name, pyboy):
        super().__init__(name, pyboy)
        s = self.s
        self.group, self.number = s("wMapGroup"), s("wMapNumber")
        self.y, self.x, self.facing = s("wYCoord"), s("wXCoord"), s("wPlayerDirection")
        self.battle = s("wBattleMode")
        self.party_count, self.party_mon, self.nicks = s("wPartyCount"), s("wPartyMon1"), s("wPartyMonNicknames")
        self.enemy = s("wEnemyMon")
        o = games.rom_offset(name, "Moves")
        names = [""] + self.rom_text_list("MoveNames", 251)
        self.moves = {}
        for i in range(1, 252):
            mv = MOVE.read(self.rom, o + MOVE.size * (i - 1))
            self.moves[i] = {"name": names[i], "power": mv["power"], "type": TYPES.get(mv["type"], "?"),
                             "acc": round(mv["accuracy"] * 100 / 255), "pp": mv["pp"]}
        self.species = dict(enumerate(self.rom_text_list("PokemonNames", 251, 10), 1))
        self.item_names = [""] + self.rom_text_list("ItemNames", 255)
        base = games.rom_offset(name, "BaseData")
        n = BASE_DATA.size   # (self.base: each species' base_data bytes)
        self.base = {dex: self.rom[base + n * (dex - 1):base + n * dex] for dex in range(1, 252)}

    def rd(self, a):
        return self.mem[1, a] if 0xD000 <= a < 0xE000 else self.mem[a]

    def fast_text(self):
        """The text speed set to fast (wOptions bits 0-2 = 1, the options menu's FAST): None before a game is loaded,
        "" when it was fast already, else what it was (French, for `./g state`)."""
        import game_options
        if not self.save_loaded():
            return None
        a = self.s("wOptions")
        o = self.rd(a)
        if o & 0x07 == 1:
            return ""
        if 0xD000 <= a < 0xE000:
            self.mem[1, a] = (o & 0xF8) | 1
        else:
            self.mem[a] = (o & 0xF8) | 1
        return ("RAPIDE", "MOYENNE", "LENTE")[game_options.text_speed(o)]

    def options(self):
        """The options menu as the game has it now (game_options.build); None before a game is loaded. wOptions: the
        text delay (bits 0-2), bit 5 stereo, bit 6 battle style SET, bit 7 battle scene off; wGBPrinterBrightness;
        wOptions2 bit 0 the menu account; wTextboxFrame 0-7 (with the frames' pictures cut from the ROM)."""
        import game_options
        if not self.save_loaded():
            return None
        rd, s = self.rd, self.s
        o = rd(s("wOptions"))
        values = {"text_speed": game_options.text_speed(o), "battle_scene": o >> 7 & 1, "battle_style": o >> 6 & 1,
                  "sound": o >> 5 & 1, "print": game_options.printer(rd(s("wGBPrinterBrightness"))),
                  "menu_account": 0 if rd(s("wOptions2")) & 1 else 1, "frame": rd(s("wTextboxFrame")) & 7}
        try:
            pics = game_options.frame_images(self.name)
        except Exception:  # noqa: BLE001  (the option is shown without its pictures)
            pics = None
        return game_options.build(self.name, values, {"frame": pics})

    def position(self):
        return (self.rd(self.group), self.rd(self.number)), self.rd(self.x), self.rd(self.y)

    def types_of(self, dex):
        b = self.base.get(dex)
        if not b:
            return ["?"]
        t1, t2 = TYPES.get(BASE_DATA.get(b, "type1"), "?"), TYPES.get(BASE_DATA.get(b, "type2"), "?")
        return [t1] if t1 == t2 else [t1, t2]

    def pockets(self):
        """The bag by pocket: items, balls, key items (no quantity), TMs/HMs (one count per machine)."""
        rd, s = self.rd, self.s
        counted = [[(self.item_name(rd(s(at) + 2 * k)), rd(s(at) + 2 * k + 1)) for k in range(min(rd(s(count)), 20))]
                   for count, at in (("wNumItems", "wItems"), ("wNumBalls", "wBalls"))]
        keys = [(self.item_name(rd(s("wKeyItems") + k)), 1) for k in range(min(rd(s("wNumKeyItems")), 25))]
        # TM01-04 are items BF-C2, TM05-28 C4-DB, TM29-50 DD-F2, HM01-07 F3-F9 (C3 and DC are unused)
        tms = [(self.item_name(0xBF + k + (k >= 4) + (k >= 28)), rd(s("wTMsHMs") + k))
               for k in range(57) if rd(s("wTMsHMs") + k)]
        return [("items", counted[0]), ("balls", counted[1]), ("key", keys), ("tm", tms)]

    # --- the event legendaries (`./g event`, legends.py) ------------------------------------------------------
    # Crystal: Celebi's GS Ball. Goldenrod's Pokémon Center has two coord events on its door tiles (3,7) and (4,7)
    # (GoldenrodPokecenter1F_GSBallSceneLeft / Right, bank 0x18; the French ROM has the same bytes a little
    # earlier): `setval 0x0B`, `special BattleTowerAction` (action 0x0B: SRAM bank 1, byte 0xBE3C, the mobile event
    # index, into wScriptVar), `ifequal MOBILE_EVENT_OBJECT_GS_BALL (0x0B)`, then unless event 0x340
    # (EVENT_GOT_GS_BALL_FROM_GOLDENROD_POKEMON_CENTER) the link receptionist comes, `verbosegiveitem GS_BALL`,
    # setevent 0x340 and 0x0BE (EVENT_CAN_GIVE_GS_BALL_TO_KURT). Nothing else is asked (no badge, no Hall of Fame:
    # the Virtual Console sets the index after the Hall of Fame, `event_unlock` asks the same). The index has a
    # copy at 0xBE44: the in-game save copies 0xBE3C there (BackupGSBallFlag, 41:6187, from _SaveGameData), loading
    # a save copies it back (RestoreGSBallFlag, from TryLoadSaveFile), a new game clears 0xBE3C (ClearGSBallFlag):
    # both are written. Neither is under a checksum. Kurt (Azalea) then takes the ball (event 0x0BF, the daily
    # ENGINE_KURT_MAKING_BALLS) and the next day sets 0x0C0 (EVENT_FOREST_IS_RESTLESS) and hands it back outside;
    # Ilex Forest's shrine takes it: Celebi, level 30.
    GS_BALL, GS_INDEX, GS_EVENTS = 0x73, 0x0B, (0x340, 0x0BE, 0x0BF, 0x0C0)
    GS_SRAM = (0xBE3C, 0xBE44)   # SRAM bank 1: the mobile event index, its copy

    def event_flag(self, n):
        return self.rd(self.s("wEventFlags") + n // 8) >> (n % 8) & 1

    # --- the roaming legendaries ----------------------------------------------------------------------------------
    # pokecrystal / pokegold wRoamMon1-3 (roam_struct: species, level, map group, map number, HP on one byte, DVs on a
    # big-endian word); Crystal's third is unused (Suicune waits at Tin Tower). They move to a map next to theirs at
    # each change of map of the player (UpdateRoamMons). Caught or knocked out: map group GROUP_N_A (-1). HP 0: never
    # met (LoadEnemyMon then draws the DVs and the full HP); the HP left after a battle are kept, not the status.
    ROAM_GONE = 0xFF

    def roamers(self):
        """The roaming legendaries still loose: [{"species", "dex", "level", "map", "map_id", "hp" (None: never met,
        full), "max_hp" and "shiny" once met}] ([] before they are let loose, after their capture)."""
        out = []
        for k in (1, 2, 3):
            r = self.roamer(self.s(f"wRoamMon{k}"))
            if r:
                out.append(r)
        return out

    def roamer(self, a):
        """One roam_struct at `a` (None: empty slot, caught or knocked out)."""
        rd = self.rd
        sp, level, group, number, hp = (rd(a + i) for i in range(5))
        if not 0 < sp < 252 or group in (0, self.ROAM_GONE) or sp not in self.base:
            return None
        r = {"species": species_name(self.species, sp), "dex": sp, "level": level,
             "map": self.maps.get((group, number), f"map {group}:{number}"), "map_id": f"{group}:{number}", "hp": None}
        if not hp:
            return r
        dvs = rd(a + 5) << 8 | rd(a + 6)
        stats = tuple(BASE_DATA.read(self.base[sp])["stats"])
        r.update(hp=hp, max_hp=boxmon.stats12(stats, (dvs >> 12, dvs >> 8 & 15, dvs >> 4 & 15, dvs & 15), (0,) * 5, level)[0],
                 shiny=shiny.gen2(dvs))
        return r

    def save_loaded(self):
        """A game is being played (not the title screen, the intro): the player has a name and a sane team count."""
        first = self.rd(self.s("wPlayerName"))
        return first not in NAME_NOT_SET and self.rd(self.party_count) <= 6

    def gs_crystal(self):
        return str(games.GAMES[self.name].get("header") or "").startswith("PM_CRYSTAL")

    def event_state(self, key):
        """True: the GS Ball event is open (the index set, the ball in the bag, or the event under way / done: given
        by the Pokémon Center, Kurt has it, the shrine took it), False: not, None: not known now (no game loaded,
        not Crystal)."""
        if key != "gsball" or not self.gs_crystal() or not self.save_loaded():
            return None
        if any(self.mem[1, a] == self.GS_INDEX for a in self.GS_SRAM):
            return True
        keys = [self.rd(self.s("wKeyItems") + k) for k in range(min(self.rd(self.s("wNumKeyItems")), 25))]
        return self.GS_BALL in keys or any(self.event_flag(n) for n in self.GS_EVENTS)

    def event_unlock(self, key):
        """Writes the mobile event index (and its copy) as the GS Ball distribution left it: "" once written, else
        why not (French, for the agent)."""
        if key != "gsball" or not self.gs_crystal():
            return "cet événement n'existe pas dans ce jeu"
        if not self.save_loaded():
            return "aucune partie chargée (écran titre, intro) : lance d'abord la partie"
        if self.rd(self.battle):
            return "pas pendant un combat : finis-le d'abord"
        if not self.rd(self.s("wHallOfFameCount")):
            return "pas encore : il faut d'abord entrer au Panthéon (Ligue battue)"
        if self.event_state(key):
            return ""
        for a in self.GS_SRAM:
            self.mem[1, a] = self.GS_INDEX
        return ""

    # the map's objects (the "objects" of a Gen 2 full_map) --------------------------------------------------------
    # A sprite is told by its graphics: OverworldSprites (6 bytes a sprite id from 1: pointer, tiles, bank, type
    # (1 walking, 2 standing, 3 still: one picture, no facing), palette) points at the pictures, named by the English
    # symbols' XxxSpriteGFX labels (the French ROMs have the same table at the same place; their ported symbols lack
    # the pictures' labels). Same ids in Gold / Silver (to 0x5F) and Crystal (to 0x66): Poké Ball 0x54, Rock 0x59,
    # Boulder 0x5A, Fruit Tree 0x5D; 0x80+ are Pokémon (walking icons), 0xF0+ variable sprites (wVariableSprites).
    SPRITE_ITEM = {"PokeBall"}
    SPRITE_THING = {"Pokedex", "Paper", "VirtualBoy", "N64", "Snes", "Famicom", "Rock", "Boulder", "FruitTree",
                    "GoldTrophy", "SilverTrophy"}
    # (their names: games.THINGS keys; a Poké Ball that is no item ball: "ball", the bedroom's decorations: "doll")
    THING_KEYS = {"Pokedex": "pokedex", "Paper": "paper", "VirtualBoy": "console", "N64": "console",
                  "Snes": "console", "Famicom": "console", "Rock": "rock", "Boulder": "boulder",
                  "GoldTrophy": "trophy", "SilverTrophy": "trophy", "PokeBall": "ball"}
    DECORATION_SPRITES = range(0xF0, 0xF4)   # SPRITE_CONSOLE, DOLL_1, DOLL_2, BIG_DOLL: the bedroom's decorations

    def sprite_kinds(self):
        """Sprite id -> (kind, still): "item" the Poké Ball, "thing" a rock / boulder / fruit tree / paper / Pokédex /
        console / trophy, "person" the rest (people, the overworld Pokémon: Sudowoodo, Snorlax, Lapras...)."""
        if not hasattr(self, "_sprite_kinds"):
            labels = {}
            for k, at in games.symbols(games.GAMES[self.name].get("ported_from") or self.name).items():
                if k.endswith("SpriteGFX"):
                    labels.setdefault(at, k[:-9])
            rom, t, out = self.rom, games.rom_offset(self.name, "OverworldSprites"), {}
            self._sprite_labels = {}
            for i in range(1, 0x80):
                e = OVERWORLD_SPRITE.read(rom, t + OVERWORLD_SPRITE.size * (i - 1))
                lab = labels.get((e["bank"], e["pointer"]))
                if lab:   # (past the table's end the bytes point at no picture)
                    out[i] = ("item" if lab in self.SPRITE_ITEM else "thing" if lab in self.SPRITE_THING
                              else "person", e["type"] == 3)
                    self._sprite_labels[i] = lab
            self._sprite_kinds = out
        return self._sprite_kinds

    def map_objects(self):
        """The map's objects: [{"x", "y", "kind", "facing"}] in map coordinates, one per map object 1-15
        (wMapObjects: MAP_OBJECT; type low nybble 1 = an item ball) that wObjectMasks shows (an event flag hides it:
        an item taken, a person gone). A spawned one (near the player) is read from its object struct
        (wObjectStructs: OBJECT_STRUCT, its standing map x / y and direction); the others stand where the map put
        them, facing their movement's way when it is a standing one (SPRITEMOVEDATA 6-9: down, up, left, right). A
        Poké Ball that is no item ball (Elm's starters...) is a "thing", the bedroom's decorations too. Time-of-day
        objects not spawned are listed whatever the hour. A trainer (trainer_flag) has "trainer": "new" (its event
        flag clear: it fights when it sees the player or is spoken to) or "beaten"."""
        rd, s = self.rd, self.s
        w, h = 2 * rd(s("wMapWidth")), 2 * rd(s("wMapHeight"))
        kinds = self.sprite_kinds()
        structs, objs, masks, var = s("wObjectStructs"), s("wMapObjects"), s("wObjectMasks"), s("wVariableSprites")
        out = []
        for k in range(1, 16):
            m = self.read_struct(MAP_OBJECT, objs + MAP_OBJECT.size * k)
            spr = m["sprite"]
            if not spr or rd(masks + k):
                continue
            real = rd(var + spr - 0xF0) if spr >= 0xF0 else spr
            sid = m["object_struct_id"]
            ob = self.read_struct(OBJECT_STRUCT, structs + OBJECT_STRUCT.size * sid) \
                if 0 < sid < NUM_OBJECT_STRUCTS else None
            if ob and ob["sprite"] and ob["map_object_index"] == k:
                x, y, d = ob["map_x"] - 4, ob["map_y"] - 4, ob["direction"] & 0xC
            else:
                x, y, d = m["x_coord"] - 4, m["y_coord"] - 4, {6: 0, 7: 4, 8: 8, 9: 0xC}.get(m["movement"])
            if not (0 <= x < w and 0 <= y < h):
                continue
            kind, still = kinds.get(real, ("person", False))
            if spr in self.DECORATION_SPRITES:
                kind, still = "thing", True
            elif kind == "item" and m["type"] & 0x0F != 1:
                kind = "thing"
            facing = FACING_NAMES.get(d) if kind == "person" and not still and d is not None else None
            tree = self.fruit_tree(m["script"]) if kind == "thing" else None
            what = {}
            if kind == "thing":
                what = games.thing("doll" if spr in self.DECORATION_SPRITES
                                   else self.THING_KEYS.get(self._sprite_labels.get(real)))
            out.append({"x": x, "y": y, "kind": "berry", "facing": None, **tree} if tree
                       else {"x": x, "y": y, "kind": kind, "facing": facing, **what})
            trainer = kind == "person" and m["type"] & 0x0F == 2   # (OBJECTTYPE_TRAINER)
            flag = self.trainer_flag(m["script"]) if trainer else None
            if flag is not None:
                out[-1]["trainer"] = "beaten" if self.event_flag(flag) else "new"
        return out

    def trainer_flag(self, script):
        """The event flag of a trainer object (map object type low nybble, OBJECTTYPE_TRAINER 2): its script (in
        the map's script bank wMapScriptsBank) is a trainer header (TRAINER_HEADER): the flag TalkToTrainer and the
        sight check (CheckTrainerFlag) test, set once the trainer is beaten; a phone rematch leaves it set. None if
        the header does not look like one (flag past wEventFlags' 2048, class not 1-0x43). Gym leaders, the Elite
        Four, the rival, the Pokémon fought on the map are script objects (type 0): no flag. Cached per script."""
        cache = self.__dict__.setdefault("_trainer_flags", {})
        key = (self.rd(self.s("wMapScriptsBank")), script)
        if key not in cache:
            at, rom, flag = key[0] * 0x4000 + script - 0x4000, self.rom, None
            if script >= 0x4000 and at + 4 <= len(rom):
                n = TRAINER_HEADER.get(rom, "event_flag", at)
                if n < 0x800 and 1 <= TRAINER_HEADER.get(rom, "trainer_class", at) <= 0x43:
                    flag = n
            cache[key] = flag
        return cache[key]

    def fruit_tree(self, script):
        """A fruit tree (berries, Apricorns): the object's script (map object's, in the map's script bank
        wMapScriptsBank) is `fruittree N` (command 0x9A in Gold / Silver, 0x9B in Crystal: the one the ROM's
        Route29FruitTree starts with); its fruit FruitTreeItems[N - 1], picked today when bit N - 1 of
        wFruitTreeFlags is set (cleared each day: TryResetFruitTrees). {"berry": the fruit's name, "state": "ripe" /
        "picked"}, None for any other object."""
        rd, s = self.rd, self.s
        if not hasattr(self, "_fruit"):
            try:
                self._fruit = (self.rom[games.rom_offset(self.name, "Route29FruitTree")],
                               games.rom_offset(self.name, "FruitTreeItems"))
            except Exception:  # noqa: BLE001  (a ROM without them)
                self._fruit = None
        if not self._fruit or script < 0x4000:
            return None
        at = rd(s("wMapScriptsBank")) * 0x4000 + script - 0x4000
        if at + 1 >= len(self.rom) or self.rom[at] != self._fruit[0] or not 0 < self.rom[at + 1] <= 32:
            return None
        n = self.rom[at + 1] - 1
        picked = rd(s("wFruitTreeFlags") + n // 8) >> (n % 8) & 1
        return {"berry": self.item_name(self.rom[self._fruit[1] + n]), "state": "picked" if picked else "ripe"}

    # the player's head (full_map's "player_icon") -------------------------------------------------------------------
    # wPlayerStruct (object struct 0): sprite +0 (GetPlayerSprite: Chris, Kris by wPlayerGender, their bikes, the Surf
    # / Surfing Pikachu sprites), palette +6 (wPlayerPalette: the OBJ palette its OAM entries use: 0 = PAL_OW_RED, for
    # Kris too), direction +8. The sprite's tiles: OverworldSprites (pointer, tiles, bank...), named by the English
    # symbols' XxxSpriteGFX labels (the French ROMs: same table, same pictures). While surfing, the walking sprite's
    # head. Colours: MapObjectPals (8 palettes for each wTimeOfDayPal 0-3: morning, day, night, dark; LoadMapPals
    # copies them to wOBPals1): one file per time of day only where the player's colours differ from the day's.
    PLAYER_STEMS = {"Chris": "chris", "ChrisBike": "chris-bike", "Kris": "kris", "KrisBike": "kris-bike"}
    TIMES = ("morn", "day", "nite", "dark")

    def player_icon(self):
        try:
            rd, s = self.rd, self.s
            ps = self.read_struct(OBJECT_STRUCT, s("wPlayerStruct"))
            sid = ps["sprite"]
            if not sid or not self.save_loaded() or not 0 < rd(s("wMapWidth")) <= 64:
                return None
            pal, tod = ps["palette"] & 7, rd(s("wTimeOfDayPal")) & 3
            facing = FACING_NAMES[ps["direction"] & 0xC]
            key = (sid, pal, tod, facing, rd(s("wPlayerGender")) & 1 if self.gs_crystal() else 0)
            heads = self.__dict__.setdefault("_heads", {})
            if key not in heads:
                stem, at = self.player_sprite(sid)
                o, rom = games.rom_offset(self.name, "MapObjectPals"), self.rom

                def colours(t):
                    return [cgb_rgb(c) for c in PALETTE.get(rom, "colors", o + PALETTE.size * (8 * t + pal))]
                now = colours(tod)
                suffix = "" if now[1:] == colours(1)[1:] else "-" + self.TIMES[tod]
                path = games.DATA / "icons" / self.name / "player" / f"{stem}-{facing}{suffix}.png"
                heads[key] = head_png(path, rom, at, facing, now)
            return heads[key]
        except Exception:  # noqa: BLE001  (the minimap keeps its dot)
            return None

    def player_sprite(self, sid):
        """(file stem, ROM offset of the tiles) of the player's sprite id: Chris / Kris and their bikes; any other
        (Surf, Surfing Pikachu) gives the walking sprite of the player's gender (wPlayerGender bit 0, Crystal)."""
        src = games.GAMES[self.name].get("ported_from") or self.name
        syms = games.symbols(src)
        e = OVERWORLD_SPRITE.read(self.rom, games.rom_offset(self.name, "OverworldSprites")
                                  + OVERWORLD_SPRITE.size * (sid - 1))
        bank, ptr = e["bank"], e["pointer"]
        for lab, stem in self.PLAYER_STEMS.items():
            if syms.get(lab + "SpriteGFX") == (bank, ptr):
                return stem, bank * 0x4000 + ptr - 0x4000
        female = "wPlayerGender" in syms and self.rd(self.s("wPlayerGender")) & 1
        lab = "Kris" if female else "Chris"
        return self.PLAYER_STEMS[lab], games.rom_offset(src, lab + "SpriteGFX")

    # the whole map (full_map: the window's minimap, ./g map, goto) -----------------------------------------------
    # wOverworldMapBlocks holds the map's blocks (4x4 tiles, a 3-block border around); a block is 2x2 cells of 16x16
    # pixels, one step each (the player's x, y). A cell's collision is the tileset's collision data, 4 bytes a block
    # (top left, top right, bottom left, bottom right: GetCoordTileCollision; block 0 = 0xFF); what the player may do
    # there is CollisionPermissionTable's low nybble (0 land, 1 water, 0xF wall; bit 4: talked to: Cut / Headbutt
    # trees, whirlpools). Ledges (0xA0-0xA7) are cells the player walks onto; facing the hop's way from there
    # (DoPlayerMovement.TryJump, the FACE_* bits of .ledge_table) jumps over the wall beyond (2 cells): that wall
    # gets the ledge's character. Side walls (0xB0-0xB7, 0xC0-0xC7 on the water; GetMovementPermissions, the same
    # FACE_* table) shut a cell's side, both ways: 0xB2 is the foot of a cliff, a lot of them, walkable but not
    # from / to the cell above. Warps work only from a cell of collision 0x60 / 0x68 / 0x7x (CheckWarpCollision).
    HOPS = (1, 2, 4, 8, 9, 10, 5, 6)   # (FACE_RIGHT 1, LEFT 2, UP 4, DOWN 8): ledge_table / MovementPermissionsData
    FACE_STEPS = {1: (1, 0), 2: (-1, 0), 4: (0, -1), 8: (0, 1)}
    LEDGE_CHARS = {(1, 0): ">", (-1, 0): "<", (0, -1): "^", (0, 1): "v"}
    COLL_LABELS = {
        0x12: "petit arbre (Coupe)", 0x1A: "petit arbre (Coupe)", 0x15: "arbre (Coup d'Boule)",
        0x1D: "arbre (Coup d'Boule)", 0x14: "herbes très hautes", 0x1C: "herbes très hautes", 0x23: "glace",
        0x2B: "glace", 0x24: "tourbillon", 0x2C: "tourbillon", 0x27: "bouée", 0x2F: "bouée", 0x30: "cascade",
        0x31: "cascade", 0x32: "cascade", 0x33: "cascade", 0x38: "courant →", 0x39: "courant ←", 0x3A: "courant ↑",
        0x3B: "courant ↓", 0x60: "trou", 0x68: "trou", 0x70: "sortie (tapis)", 0x71: "porte", 0x72: "échelle",
        0x73: "escalier", 0x74: "entrée de grotte", 0x75: "porte", 0x76: "sortie (tapis)", 0x78: "sortie (tapis)",
        0x79: "porte", 0x7A: "escalier", 0x7B: "entrée de grotte", 0x7C: "téléporteur", 0x7D: "porte",
        0x7E: "sortie (tapis)", 0x90: "comptoir", 0x91: "bibliothèque", 0x93: "PC", 0x94: "radio",
        0x95: "carte de la région", 0x96: "étagère de magasin", 0x97: "télévision", 0x9D: "fenêtre",
        0x9F: "brûle-parfum",
    }
    CUT_TREES = {0x12, 0x1A}   # (COLL_CUT_TREE, COLL_CUT_TREE_1A)
    HEADBUTT_TREES = {0x15, 0x1D}   # (COLL_HEADBUTT_TREE, _1D: the small round trees of forests and routes)
    GRASS = {0x08, 0x14, 0x18, 0x48, 0x49, 0x4A, 0x4B, 0x4C}   # (CheckGrassCollision's land ones: wild Pokémon)
    BLOCKED = {0x24, 0x2C, 0x30, 0x31, 0x32, 0x33}   # (water the player cannot swim into: whirlpools, waterfalls)
    OUTDOOR, INDOOR, CAVE = (1, 2), (3, 6), 4   # wEnvironment: TOWN, ROUTE; INDOOR, GATE; CAVE (wild Pokémon anywhere)

    def collision_permissions(self):
        """CollisionPermissionTable (256 bytes; the French ROMs' ported symbols lack it: it is at the English ROM's
        offset, the same bytes)."""
        if not hasattr(self, "_perm"):
            src = self.name if "CollisionPermissionTable" in games.symbols(self.name) else \
                games.GAMES[self.name]["ported_from"]
            o = games.rom_offset(src, "CollisionPermissionTable")
            self._perm = self.rom[o:o + 256]
        return self._perm

    def far(self, bank_sym, ptr_sym):
        """ROM offset of a (bank byte, little-endian pointer) pair kept in WRAM."""
        a = self.rd(self.s(ptr_sym)) | self.rd(self.s(ptr_sym) + 1) << 8
        return a if a < 0x4000 else self.rd(self.s(bank_sym)) * 0x4000 + a - 0x4000

    def surfing(self):
        """On the water (wPlayerState PLAYER_SURF 4, PLAYER_SURF_PIKA 8)."""
        return self.rd(self.s("wPlayerState")) in (4, 8)

    def stepping(self):
        """The player is turning or moving (wPlayerAction OBJECT_ACTION_STEP 2; standing 1). A ledge hop moves the
        player's x / y one cell at a time over ~30 frames: the position read mid-hop is the ledge's wall."""
        return self.rd(self.s("wPlayerAction")) == 2

    def elevation(self):
        """(level of the player's cell in the last full_map's "elev", 0): goto_full's levels (see full_map)."""
        _, x, y = self.position()
        elev = getattr(self, "_elev", None)
        return (int(elev[y][x], 16) if elev and 0 <= y < len(elev) and 0 <= x < len(elev[0]) else 0), 0

    def map_cells(self):
        """The map's cells: (w, h, collision rows, block id rows, environment), from wOverworldMapBlocks (live: a
        door a script opened, a tree cut show at once). That buffer is shared (Bill's PC, the Hall of Fame, a link;
        Gold / Silver decompress pictures there): unless most blocks are the map's own (its ROM blocks,
        wMapBlocksBank / Pointer), the last good copy of this map is used, else the ROM's."""
        rd, s, rom = self.rd, self.s, self.rom
        bw, bh = rd(s("wMapWidth")), rd(s("wMapHeight"))
        if not (0 < bw <= 64 and 0 < bh <= 64):
            return None
        stride = bw + 6
        ov = s("wOverworldMapBlocks")
        raw = bytes(self.mem[ov:ov + stride * (bh + 6)])
        live = b"".join(raw[(y + 3) * stride + 3:(y + 3) * stride + 3 + bw] for y in range(bh))
        o = self.far("wMapBlocksBank", "wMapBlocksPointer")
        coll = self.far("wTilesetCollisionBank", "wTilesetCollisionAddress")
        if o + bw * bh > len(rom) or coll + 1024 > len(rom):   # (no map loaded yet: the title screen, the intro)
            return None
        own = rom[o:o + bw * bh]
        key = (rd(s("wMapGroup")), rd(s("wMapNumber")))
        good = self.__dict__.setdefault("_live_blocks", {})
        if sum(a == b for a, b in zip(live, own)) * 4 >= 3 * len(own):
            good[key] = live
        else:
            live = good.get(key, own)
        blocks = [[live[(cy // 2) * bw + cx // 2] for cx in range(2 * bw)] for cy in range(2 * bh)]
        colls = [[rom[coll + 4 * b + (cy % 2) * 2 + cx % 2] if b else 0xFF for cx, b in enumerate(row)]
                 for cy, row in enumerate(blocks)]
        return 2 * bw, 2 * bh, colls, blocks, rd(s("wEnvironment"))

    def full_map(self):
        """The whole current map, one cell per step (map_cells): '#' blocked, 'C' a small tree Cut opens, 'H' a Headbutt tree, '.' walkable, '"' tall grass (wild
        Pokémon: CheckGrassCollision's collisions), '~' water (Surf), 'v ^ < >' the wall a ledge jumps over, 'D' a
        warp the game takes (CheckWarpCollision: the cell's collision 0x60 / 0x68 / 0x7x), 'N' a map object
        (map_objects, its kind in "objects"). "elev" (only on maps with side walls whose other side is open): levels
        as Gen 3's (wall_levels), so goto's BFS does not cross a side wall. Colours: the real ones (VRAM tiles +
        palettes, cell_colours), else plain by kind. Labels: the collision's name, else the floor by wEnvironment,
        walls by their colour (mapart.guess) but indoors."""
        cells = self.map_cells()
        if not cells:
            return None
        w, h, colls, blocks, env = cells
        rd, s = self.rd, self.s
        key = (rd(s("wMapGroup")), rd(s("wMapNumber")))
        perm = self.collision_permissions()
        cache = self.__dict__.setdefault("_fm_cache", {})
        sig = (key, tuple(map(tuple, colls)))
        base = cache.get("base")
        if not base or base[0] != sig:
            base = (sig, self.map_base(w, h, colls, perm, env))
            cache["base"] = base
        rows, names, walls = [list(r) for r in base[1][0]], [list(r) for r in base[1][1]], base[1][2]
        colours = self.cell_colours(key, w, h, blocks, rows)
        for y in range(h):   # (walls but indoors: what they look like, Gen 3's guess on the real colour)
            for x in range(w):
                if names[y][x] is None:
                    names[y][x] = "mur / meuble" if env in self.INDOOR else (
                        mapart.guess(True, colours[y, x]).replace("eau / obstacle", "mur / obstacle"))
        objects = self.map_objects()
        for o in objects:
            rows[o["y"]][o["x"]] = "N"
            names[o["y"]][o["x"]] = "personnage / objet"
        # (the map's events in ROM: 2 filler bytes, the warp count, the warps: WARP_EVENT)
        warps, ev = [], self.far("wMapScriptsBank", "wMapEventsPointer") + 2
        for i in range(min(self.rom[ev], 32) if ev + 1 + 32 * WARP_EVENT.size < len(self.rom) else 0):
            we = WARP_EVENT.read(self.rom, ev + 1 + WARP_EVENT.size * i)
            y, x, dg, dn = we["y"], we["x"], we["map_group"], we["map_number"]
            if 0 <= x < w and 0 <= y < h and (colls[y][x] in (0x60, 0x68) or colls[y][x] & 0xF0 == 0x70):
                warps.append((x, y, self.maps.get((dg, dn), "?")))
                rows[y][x] = "D"
                names[y][x] = f"passage → {warps[-1][2]}"
        exits, conn = {}, rd(s("wMapConnections"))
        for bit, side, sym in ((3, "nord", "wNorthMapConnection"), (2, "sud", "wSouthMapConnection"),
                               (1, "ouest", "wWestMapConnection"), (0, "est", "wEastMapConnection")):
            if conn >> bit & 1:
                c = self.read_struct(MAP_CONNECTION, s(sym))
                exits[side] = self.maps.get((c["map_group"], c["map_number"]), "?")
        label = mapart.Labels()
        out = {"rows": ["".join(r) for r in rows], "warps": warps, "exits": exits,
               "colors": mapart.hex_rows(colours), "kinds": [[label(n) for n in r] for r in names],
               "labels": label.names, "objects": objects, "player_icon": self.player_icon()}
        self._elev = None
        if walls:
            out["elev"] = self._elev = self.wall_levels(w, h, rows, walls)
        return out

    def walk_grid(self):
        """9x10 cells around the player (row 4, column 4), as Gen 1 / 3 give it: '@' the player, '.' walkable (grass,
        a warp too), '~' water, '#' blocked (a ledge's wall too), 'N' a map object. From full_map; past the map's
        edges the cells of wOverworldMapBlocks' border (the next map's strip, or the border block)."""
        fm = self.full_map()
        if not fm:
            return None
        _, px, py = self.position()
        rows, h, w = fm["rows"], len(fm["rows"]), len(fm["rows"][0])
        stride, ov = w // 2 + 6, self.s("wOverworldMapBlocks")
        raw = bytes(self.mem[ov:ov + stride * (h // 2 + 6)])
        coll, perm = self.far("wTilesetCollisionBank", "wTilesetCollisionAddress"), self.collision_permissions()

        def cell(x, y):
            """One cell's character: the player, the map's cell, or past its edges the border's."""
            if (x, y) == (px, py):
                return "@"
            if 0 <= x < w and 0 <= y < h:
                ch = rows[y][x]
                return "." if ch in '."D' else ch if ch in "~N" else "#"
            bx, by = x // 2 + 3, y // 2 + 3
            b = raw[by * stride + bx] if 0 <= bx < stride and 0 <= by * stride + bx < len(raw) else 0
            c = self.rom[coll + 4 * b + (y % 2) * 2 + x % 2] if b else 0xFF
            return "#" if perm[c] & 0xF == 0xF or c in self.BLOCKED else "~" if perm[c] & 0xF == 1 else "."

        grid = []
        for y in range(py - 4, py + 5):
            line = ""
            for x in range(px - 4, px + 6):
                line += cell(x, y)
            grid.append(line)
        return grid

    def map_base(self, w, h, colls, perm, env):
        """What the map's collisions make of each cell (cached while the map's blocks stay): (rows, labels (None: a
        plain wall, named once its colour is known), side walls {(x, y, dx, dy)}: the cell's side shut)."""
        floor = "sol / chemin" if env in self.OUTDOOR else "sol (rencontres)" if env == self.CAVE else "sol"
        rows = [["#"] * w for _ in range(h)]
        names = [[None] * w for _ in range(h)]
        walls = set()
        for y in range(h):
            for x in range(w):
                c = colls[y][x]
                p = perm[c] & 0xF
                rows[y][x], names[y][x] = self.base_cell(c, p, floor)
                if p == 0xF or c in self.BLOCKED or c & 0xF0 not in (0xB0, 0xC0):
                    continue
                walls.update((x, y, dx, dy) for bit, (dx, dy) in self.FACE_STEPS.items() if self.HOPS[c & 7] & bit)
        for y in range(h):   # ledges: the wall beyond the cell, in each way the player hops from it
            for x in range(w):
                c = colls[y][x]
                if c & 0xF0 == 0xA0:
                    self.mark_ledge(x, y, c, w, h, rows, names)
        # a side wall whose other side is open (the rest change nothing)
        walls = {(x, y, dx, dy) for x, y, dx, dy in walls
                 if 0 <= x + dx < w and 0 <= y + dy < h and rows[y + dy][x + dx] in '."~'}
        return rows, names, walls

    def base_cell(self, c, p, floor):
        """map_base, one cell's (character, label) by its collision c (p: its permission's low nibble): a wall
        ('#', a Cut tree 'C', a Headbutt tree 'H'; its label None until its colour names it), water, grass, floor."""
        name = self.COLL_LABELS.get(c)
        if p == 0xF or c in self.BLOCKED:
            if c in self.CUT_TREES:   # (blocked like a wall, but Cut opens it: its own character)
                return "C", name
            if c in self.HEADBUTT_TREES:   # (blocked; Headbutt shakes Pokémon out of it)
                return "H", name
            return "#", name
        if p == 1:
            return "~", name or "eau"
        if c in self.GRASS:
            return '"', name or "hautes herbes"
        return ".", name or floor

    def mark_ledge(self, x, y, c, w, h, rows, names):
        """map_base, the ledge cell (x, y) of collision c: the wall beyond it, in each way the player hops from it,
        becomes the ledge's character."""
        for bit, (dx, dy) in self.FACE_STEPS.items():
            fx, fy = x + dx, y + dy
            if self.HOPS[c & 7] & bit and 0 <= fx < w and 0 <= fy < h and rows[fy][fx] == "#":
                rows[fy][fx] = self.LEDGE_CHARS[(dx, dy)]
                names[fy][fx] = "rebord (saut " + {"v": "↓", "^": "↑", "<": "←", ">": "→"}[rows[fy][fx]] + ")"

    def wall_levels(self, w, h, rows, walls):
        """goto_full's "elev" rows for side walls. goto never steps between two cells of different levels when
        neither is 0 (Gen 3's rule; a cell of level 0 goes with any): the cells on either side of a side wall get a
        level, every other cell 0. Such cells next to each other without a wall between them must share theirs
        (a cliff's foot along its length), so they are grouped, and two groups a wall separates get different
        levels (1-14 but 3, goto's Surf banks). A group walled off from itself gets none (its wall not seen)."""
        shut = set()
        for x, y, dx, dy in walls:
            shut.add(((x, y), (x + dx, y + dy)))
            shut.add(((x + dx, y + dy), (x, y)))
        marked = {a for a, _ in shut}
        group, n = {}, 0
        for start in sorted(marked):
            if start in group:
                continue
            self.wall_group(start, n, group, marked, shut)
            n += 1
        touch = {k: set() for k in range(n)}
        for a, b in shut:
            touch[group[a]].add(group[b])
        level = {}
        for k in sorted(touch, key=lambda k: -len(touch[k])):
            used = {level.get(o) for o in touch[k]}
            level[k] = 0 if k in touch[k] else next(
                (v for v in (1, 2, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14) if v not in used), 0)
        out = [["0"] * w for _ in range(h)]
        for (x, y), k in group.items():
            out[y][x] = "%x" % level[k]
        return ["".join(r) for r in out]

    @staticmethod
    def wall_group(start, n, group, marked, shut):
        """wall_levels, the group of `start`: number n in `group` for every marked cell reached from it without
        crossing a side wall (`shut`)."""
        group[start], todo = n, [start]
        while todo:
            x, y = todo.pop()
            for nb in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if nb in marked and nb not in group and ((x, y), nb) not in shut:
                    group[nb] = n
                    todo.append(nb)

    def palette_attrs(self):
        """attrs[t] for a block's tile id t: (VRAM bank, BG palette, the tile id in that bank), as
        _ScrollBGMapPalettes sets them: a nybble a tile in the tileset's palette map (wTilesetPalettes, in that
        function's bank). Crystal: nybble bit 3 = VRAM bank 1, the tile id's bit 7 cleared. Gold / Silver: bit 3 =
        the roof palette, one per map group (a table found in the function: ld a, [wMapGroup] / dec a / ld hl,
        table). None when the palette map's pointer is not one (no map loaded)."""
        rom, rd, s = self.rom, self.rd, self.s
        bank = games.symbols(self.name)["_ScrollBGMapPalettes"][0]
        code = games.rom_offset(self.name, "_ScrollBGMapPalettes")
        ptr = rd(s("wTilesetPalettes")) | rd(s("wTilesetPalettes") + 1) << 8
        pm = bank * 0x4000 + ptr - 0x4000
        if not 0x4000 <= ptr < 0x8000:
            return None
        g = s("wMapGroup")
        at = rom.find(bytes((0xFA, g & 0xFF, g >> 8, 0x3D, 0x21)), code, code + 0x60)
        roof = rom[bank * 0x4000 + (rom[at + 5] | rom[at + 6] << 8) - 0x4000 + rd(g) - 1] & 7 if at >= 0 else None
        out = []
        for t in range(256):
            nyb = rom[pm + t // 2] >> 4 * (t & 1) & 0xF
            if roof is None:
                out.append((nyb >> 3 & 1, nyb & 7, t & 0x7F))
            else:
                out.append((0, roof if nyb & 8 else nyb & 7, t))
        return out

    def cell_colours(self, key, w, h, blocks, rows):
        """(h, w, 3) colours of the map's cells: the real ones, the average of each cell's pixels from the tiles in
        VRAM and the BG palettes, trusted once the cells on screen match the frame (the overworld drawn, not a menu,
        a battle, a fade, a step under way: screen_matches), and kept for the map; before that, plain colours by
        kind (mapart.GEN2_PLAIN). Time of day changes the palettes: checked again."""
        rd, s, mem = self.rd, self.s, self.mem
        art = self.__dict__.setdefault("_art", {})
        # (wBGPals1: the palettes loaded; wBGPals2, what the hardware gets, is wBGPals1 faded during a fade: colours
        # computed from it during a fade to black would match a black screen)
        bank, a = games.symbols(self.name)["wBGPals1"]
        pals = bytes(mem[bank, a:a + 64]) if a >= 0xD000 else bytes(mem[a:a + 64])
        tkey = (key, self.far("wTilesetBlocksBank", "wTilesetBlocksAddress"), rd(s("wTilesetPalettes")),
                rd(s("wTilesetPalettes") + 1))
        good = art.get(tkey)
        attrs = None
        if (not good or good[0] != pals) and not rd(self.battle) and not mem[0xFF40] & 0x10:
            attrs = self.palette_attrs()
        if attrs:
            tiles = np.stack([mapart.gen2_tiles(mem[b, 0x8800:0x9800]) for b in (0, 1)])
            o = tkey[1]
            table = mapart.gen2_cell_colours(tiles, pals, attrs, self.rom[o:o + 4096].ljust(4096, b"\0"))
            if self.screen_matches(table, blocks, w, h):
                art[tkey] = good = (pals, table)
        if good:
            yy, xx = np.indices((h, w))
            return good[1][np.array(blocks, np.int32), yy % 2, xx % 2]
        out = np.zeros((h, w, 3), np.uint8)
        for y in range(h):
            for x in range(w):
                c = mapart.GEN2_PLAIN.get(rows[y][x], 0x6f7468)
                out[y, x] = (c >> 16 & 255, c >> 8 & 255, c & 255)
        return out

    def screen_matches(self, table, blocks, w, h):
        """The colours computed are the screen's: of the 10 x 9 cells shown (the player's at column 4, row 4; the
        border's cells too) that are not black (a room's void), at least half and 16 have the frame's average colour
        there (a text box, the people, a step under way spoil some; a menu, a battle, a fade all of them)."""
        rd, s = self.rd, self.s
        _, px, py = self.position()
        frame = np.asarray(self.pyboy.screen.ndarray)[:144, :160, :3].astype(np.int32)
        stride = rd(s("wMapWidth")) + 6
        ov = s("wOverworldMapBlocks")
        raw = bytes(self.mem[ov:ov + stride * (rd(s("wMapHeight")) + 6)])
        ok = seen = 0
        for r in range(9):
            for c in range(10):
                x, y = px - 4 + c, py - 4 + r
                bx, by = x // 2 + 3, y // 2 + 3
                if not (0 <= bx < stride and 0 <= by * stride + bx < len(raw)):
                    continue
                want = table[raw[by * stride + bx], y % 2, x % 2].astype(np.int32)
                if want.max() <= 24:
                    continue
                got = frame[16 * r:16 * r + 16, 16 * c:16 * c + 16].reshape(-1, 3).mean(0)
                seen += 1
                ok += int(np.abs(got - want).max() <= 3)
        return ok >= 16 and 2 * ok >= seen

    def owned(self, dex):
        """The Pokédex says this species was caught (None: not a species of this game)."""
        if not 0 < dex <= 251:
            return None
        return bool(self.rd(self.s("wPokedexCaught") + (dex - 1) // 8) >> ((dex - 1) % 8) & 1)

    def pokedex(self):
        """The window's Pokédex tab: {"owned", "seen"}, the flags as bytes (bit (number - 1), wPokedexCaught and
        wPokedexSeen after it, WRAM bank 1); None before a game is loaded."""
        if not self.save_loaded():
            return None
        s = self.s
        return {"owned": self.rds(s("wPokedexCaught"), 32), "seen": self.rds(s("wPokedexSeen"), 32)}

    def sram_sym(self, sym):
        """(bank, address) of a cartridge RAM symbol; the French ROMs' ported symbols have no SRAM ones: the English
        ROM they were ported from has the same save layout."""
        syms = games.symbols(self.name)
        if sym not in syms and games.GAMES[self.name].get("ported_from"):
            syms = games.symbols(games.GAMES[self.name]["ported_from"])
        return syms[sym]

    def boxes(self):
        """The PC's boxes (boxes.py's schema): 14 boxes of 20, their names in WRAM (wBoxNames, 9 bytes each, the
        player can rename them). The current box lives in the cartridge's SRAM (sBox, bank 1: the PC writes there
        at once), the others in sBox1..14 (banks 2 and 3; the current one's slot there is stale), copied when the
        box is changed. A box never written (count too big, no 0xFF after its list) reads empty."""
        if not self.save_loaded():
            return None
        rd, s, mem = self.rd, self.s, self.mem
        cap, count = 20, 14
        size = 2 + cap + BOX_MON.size * cap + 2 * self.name_len * cap
        cur = rd(s("wCurBox"))
        if cur >= count:
            return None
        raws = []
        for k in range(count):
            bank, a = self.sram_sym("sBox" if k == cur else f"sBox{k + 1}")
            raws.append(bytes(mem[bank, a:a + size]))
        at = s("wBoxNames")
        names = [text_of(self.rds(at + 9 * k, 9), self.chars) or f"BOX{k + 1}" for k in range(count)]

        def mon(raw, k, b, nick):
            m = BOX_MON.read(raw, b)
            sp, dvs = m["species"], m["dvs"]
            egg = raw[1 + k] == 0xFD   # (the species list marks an egg; the struct has its species)
            atk, spd = dvs >> 12, dvs >> 4 & 15   # (the gender: attack and speed DVs)
            ratio = BASE_DATA.get(self.base[sp], "gender_ratio") if sp in self.base else 0xFF
            gender = None if ratio == 0xFF or egg else 0 if ratio == 0 else 1 if ratio == 0xFE else int(
                (atk << 4 | spd) <= ratio)
            level, bs = m["level"], self.base.get(sp) and BASE_DATA.read(self.base[sp])
            card = self.box_card(raw, b, sp, level, dvs, BOX_MON, tuple(bs["stats"]) if bs else None,
                                 bs["growth_rate"] if bs else 0)
            return {"slot": k, "species": species_name(self.species, sp), "dex": sp if 0 < sp < 252 else 0,
                    "level": level, "nick": "" if egg else nick, "uid": f"{m['ot_id']:04x}{dvs:04x}",
                    "gender": gender, "shiny": shiny.gen2(dvs), **forms.gen2_form(sp, dvs),
                    "item": self.item_name(m["item"]) if m["item"] else "", "egg": egg,
                    "types": self.types_of(sp), "moves": self.moves_raw(m["moves"], m["pp"]), **card}
        return self.box_result((cur, tuple(names), tuple(raws)), cur, names,
                               lambda k: self.box_list(raws[k], cap, BOX_MON.size, mon) or [None] * cap)

    def gender2(self, sp, dvs):
        """0 male, 1 female, None genderless: the attack DV and the speed DV (atk << 4 | spd) against the species'
        gender ratio (BASE_DATA's), as the game tells it."""
        ratio = BASE_DATA.get(self.base[sp], "gender_ratio") if sp in self.base else 0xFF
        if ratio == 0xFF:
            return None
        if ratio in (0, 0xFE):
            return 0 if ratio == 0 else 1
        return int((dvs >> 12 << 4 | dvs >> 4 & 15) <= ratio)

    def repel_steps(self):
        """The steps the Repel in use still has (0: none), None before a game is loaded. wRepelEffect: one byte, one
        less a step (DoRepelStep), the message at 0 (another Repel is refused until then: UseRepel)."""
        return self.rd(self.s("wRepelEffect")) if self.save_loaded() else None

    def read_state(self):
        rd, s = self.rd, self.s
        party = []
        for i in range(min(rd(self.party_count), 6)):
            p = self.read_struct(PARTY_MON, self.party_mon + PARTY_MON.size * i)
            sp, level = p["species"], p["level"]
            rate = BASE_DATA.get(self.base[sp], "growth_rate") if sp in self.base else 0
            party.append({
                "uid": f"{p['ot_id']:04x}{p['dvs']:04x}",  # OT id + DVs: same Pokémon wherever it is
                "species": species_name(self.species, sp), "nick": text_of(self.rds(self.nicks + i * self.name_len, self.name_len), self.chars),
                "dex": sp if 0 < sp < 252 else 0,
                "level": level, "hp": p["hp"], "max_hp": p["max_hp"],
                "status": status_text(p["status"]), "types": self.types_of(sp),
                "exp": p["exp"],
                "exp_level": exp_for(level, rate), "exp_next": exp_for(level + 1, rate) if level < 100 else 0,
                "stats": {"ATK": p["attack"], "DEF": p["defense"], "SPD": p["speed"],
                          "SPC": p["sp_atk"], "SPD_DEF": p["sp_def"]},
                "moves": self.moves_raw(p["moves"], p["pp"]),
                "item": self.item_name(p["item"]) if p["item"] else "",
                "gender": self.gender2(sp, p["dvs"]), "shiny": shiny.gen2(p["dvs"]), **forms.gen2_form(sp, p["dvs"]),
                "pokerus": pokerus.state(p["pokerus_status"]),
                "slot": i,
            })
        key = (rd(self.group), rd(self.number))
        m = s("wMoney")
        johto, kanto = rd(s("wJohtoBadges")), rd(s("wKantoBadges"))
        st = {
            "game": self.name, "gen": 2,
            "map": self.maps.get(key, f"map {key[0]}:{key[1]}"), "map_id": f"{key[0]}:{key[1]}",
            "x": rd(self.x), "y": rd(self.y),
            "facing": FACING_NAMES.get(rd(self.facing) & 0xC, rd(self.facing)),
            "player": text_of(self.rds(s("wPlayerName"), self.name_len), self.chars), "rival": text_of(self.rds(s("wRivalName"), self.name_len), self.chars),
            "money": (rd(m) << 16) | (rd(m + 1) << 8) | rd(m + 2),
            "badges": [n for k, n in enumerate(JOHTO_BADGES) if johto >> k & 1]
                      + [n for k, n in enumerate(KANTO_BADGES) if kanto >> k & 1],
            "dex_owned": sum(bin(rd(s("wPokedexCaught") + k)).count("1") for k in range(32)),
            "party": party,
            "bag": [it for _, items in self.pockets() for it in items],
            "league": rd(s("wHallOfFameCount")),  # Hall of Fame entries
            "roamers": self.roamers(),
            "battle": rd(self.battle),
            "playtime": [(rd(s("wGameTimeHours")) << 8) | rd(s("wGameTimeHours") + 1),  # big-endian word
                         rd(s("wGameTimeMinutes")), rd(s("wGameTimeSeconds"))],
        }
        if repel := self.repel_steps():
            st["repel"] = repel
        if st["battle"]:
            e = self.read_struct(BATTLE_MON, self.enemy)   # (wEnemyMon)
            t1, t2 = TYPES.get(e["type1"], "?"), TYPES.get(e["type2"], "?")
            sp = e["species"]
            st["enemy"] = {"uid": f"foe:{sp:02x}:{e['dvs']:04x}",
                           "species": species_name(self.species, sp), "level": e["level"],
                           "dex": sp if 0 < sp < 252 else 0,
                           "hp": e["hp"], "max_hp": e["max_hp"], "status": status_text(e["status"]),
                           "types": [t1] if t1 == t2 else [t1, t2],
                           "stats": {"ATK": e["attack"], "DEF": e["defense"], "SPD": e["speed"],
                                     "SPC": e["sp_atk"], "SPD_DEF": e["sp_def"]},
                           "item": self.item_name(e["item"]) if e["item"] else "",
                           "moves": self.moves_raw(e["moves"], e["pp"]), "shiny": shiny.gen2(e["dvs"])}
            st["enemies"] = [st["enemy"]]
            for m in party:
                m["active"] = m["slot"] == rd(s("wCurBattleMon"))
            self.battle_hp(st["enemy"], party, rd(s("wCurBattleMon")))
            if st["battle"] == 2:   # (a trainer's: his whole party, one ball each)
                foes = [self.read_struct(PARTY_MON, s("wOTPartyMons") + PARTY_MON.size * k)
                        for k in range(min(rd(s("wOTPartyCount")), 6))]
                st["foe_party"] = [ball_state(f["hp"], f["status"]) for f in foes]
                if stale_foe(e, foes, rd(s("wEnemySubStatus5")) & TRANSFORMED):
                    del st["enemy"], st["enemies"]   # (his first Pokémon not sent out yet)
        rows = self.screen_text()
        st["screen"] = rows if has_text(rows) else None
        try:   # (the 9x10 cells around the player, from full_map; none in a battle)
            st["grid"] = None if st["battle"] else self.walk_grid()
        except Exception:  # noqa: BLE001  (between two maps)
            st["grid"] = None
        box = "" if st["battle"] else self.storage_screen()
        if box:   # (Bill's PC's box screen: its cursor is a sprite, not in the text)
            st["menu"] = box
        return st

    def storage_cursor(self):
        """Bill's PC's box screen (withdraw / deposit / move without mail): {"state": "main" (or "menu": the small
        menu over the list), "kind": "list", "pos": the line under the cursor (wBillsPC_ScrollPosition +
        CursorPosition), "count": the lines (wBillsPC_NumMonsInBox: the Pokémon + CANCEL), "party": the team's list
        (wBillsPC_LoadedBox 0), "box" (the box listed)}; None when that screen is not up: its frames are told by the
        tile map (the title box at columns 8-19, rows 0-2; the list's frame to row 13), the wBillsPC_ variables
        being a buffer other screens use too."""
        t = self.tiles()
        if not (t[8] == 0x79 and t[19] == 0x7B and t[48] == 0x7D and t[260 + 8] == 0x7D):
            return None
        rd, s = self.rd, self.s
        n, pos = rd(s("wBillsPC_NumMonsInBox")), rd(s("wBillsPC_ScrollPosition")) + rd(s("wBillsPC_CursorPosition"))
        if not 0 < n <= 21 or pos >= n:
            return None
        # (wBillsPC_LoadedBox: 0 the team, 1-14 a box, 15 the current box: it lives in its own SRAM place)
        loaded = rd(s("wBillsPC_LoadedBox"))
        sub = any(t[20 * row + 9] == 0x7C and t[20 * row + 10] == 0xED for row in range(3, 14))
        return {"state": "menu" if sub else "main", "kind": "list", "pos": pos, "count": n, "party": loaded == 0,
                "box": loaded - 1 if 1 <= loaded <= 14 else rd(s("wCurBox"))}

    def storage_screen(self):
        """The `menu:` line of Bill's PC's box screen: `pc_list (...)`, its small menu `pc_list_menu (cursor k/n =
        ...)`; "" when that screen is not up."""
        import boxes as boxtext
        c = self.storage_cursor()
        if not c:
            return ""
        b = self.boxes()
        if not b or not 0 <= c["box"] < len(b["boxes"]):
            return ""
        if c["party"]:
            mons, where = [{"species": m["species"], "level": m["level"], "nick": m["nick"], "item": m.get("item")}
                           for m in self.party_list()], "l'équipe"
        else:
            box = b["boxes"][c["box"]]
            mons = [m for m in box["mons"] if m]
            where = f"{box['name']} ({len(mons)}/{b['capacity']})"
        pos, n = c["pos"], c["count"]
        what = ("CANCEL / RETOUR (dernière ligne)" if pos == n - 1 else
                boxtext.mon_text(mons[pos]) if pos < len(mons) else "?")
        if c["state"] == "menu":   # (the small menu over the list: its lines in the tile map, ▶ on the chosen one)
            rows = self.screen_text()
            items = [(r[11:19].strip(), r[10] == "▶") for r in rows[3:14] if r[9] == "│" and r[11:19].strip()]
            if items:
                k = next((i for i, (_, on) in enumerate(items) if on), 0)
                return (f"pc_list_menu (cursor {k + 1}/{len(items)} = {items[k][0]} ; "
                        f"{' / '.join(t for t, _ in items)} ; pour {what} ; up / down : choisir, \"a\" : valider, "
                        f"\"b\" : fermer ce menu)")
        other = "" if c["party"] else "(une autre boîte : CHANGER BOITE au menu du PC), "
        return (f"pc_list (liste de {where} ; cursor {pos + 1}/{n} = {what} ; le curseur est l'image à gauche, la "
                f"liste montre 5 lignes à la fois ; up / down : choisir, {other}\"a\" : ce Pokémon (son petit menu), "
                f"\"b\" : retour ; ./g box goto <ligne> : y aller)")

    def party_list(self):
        """The team as the box text writes a Pokémon (species, level, nickname, item)."""
        rd = self.rd
        out = []
        for i in range(min(rd(self.party_count), 6)):
            p = self.read_struct(PARTY_MON, self.party_mon + PARTY_MON.size * i)
            out.append({"species": species_name(self.species, p["species"]), "level": p["level"],
                        "nick": text_of(self.rds(self.nicks + i * self.name_len, self.name_len), self.chars),
                        "item": self.item_name(p["item"]) if p["item"] else ""})
        return out

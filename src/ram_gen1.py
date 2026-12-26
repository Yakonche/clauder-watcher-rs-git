"""Gen1Reader: the Gen 1 RAM reader (Red / Blue / Yellow, Green and their French / Japanese ROMs). Shared parts in
ram_base.py; module ram re-exports it.
"""
import zlib

import numpy as np

import games
import mapart
from layout import Layout
from ram_base import (NAME_NOT_SET,
                      FACING_NAMES, HEAD_ROWS, KANTO_BADGES, TYPES, Reader, ball_state, cgb_rgb, exp_for, has_text,
                      TRANSFORMED, head_png, rom_field, species_name, stale_foe, status_text, text_of,
                      window_palette)

# --- layouts: Gen 1's memory structures, named as pokered names them (macros/ram.asm, constants/) --------------------
# (words are big-endian in the Pokémon structs, little-endian in pointers)
BOX_MON = Layout("box_struct", 0x21,
                 ("species", 0x00), ("hp", 0x01, "u16be"), ("box_level", 0x03), ("status", 0x04),
                 ("type1", 0x05), ("type2", 0x06), ("catch_rate", 0x07), ("moves", 0x08, "u8", 4),
                 ("ot_id", 0x0C, "u16be"), ("exp", 0x0E, "u24be"),
                 ("stat_exp", 0x11, "u16be", 5),   # HPExp, AttackExp, DefenseExp, SpeedExp, SpecialExp
                 ("dvs", 0x1B, "u16be"), ("pp", 0x1D, "u8", 4))   # (PP: the PP ups in the top 2 bits)
PARTY_MON = Layout("party_struct", 0x2C,   # box_struct, then the level and the stats
                   *BOX_MON.fields.values(),
                   ("level", 0x21), ("max_hp", 0x22, "u16be"), ("attack", 0x24, "u16be"),
                   ("defense", 0x26, "u16be"), ("speed", 0x28, "u16be"), ("special", 0x2A, "u16be"))
BATTLE_MON = Layout("battle_struct", 0x1D,   # wBattleMon, wEnemyMon
                    ("species", 0x00), ("hp", 0x01, "u16be"), ("party_pos", 0x03), ("status", 0x04),
                    ("type1", 0x05), ("type2", 0x06), ("catch_rate", 0x07), ("moves", 0x08, "u8", 4),
                    ("dvs", 0x0C, "u16be"), ("level", 0x0E), ("max_hp", 0x0F, "u16be"), ("attack", 0x11, "u16be"),
                    ("defense", 0x13, "u16be"), ("speed", 0x15, "u16be"), ("special", 0x17, "u16be"),
                    ("pp", 0x19, "u8", 4))
# wSpriteStateData1 / 2: 16 sprite slots of 0x10 bytes (slot 0 the player): SPRITESTATEDATA1_* / SPRITESTATEDATA2_*
SPRITE_DATA1 = Layout("spritestatedata1", 0x10,
                      ("picture_id", 0x0), ("movement_status", 0x1),
                      ("image_index", 0x2),   # (0xFF: not drawn now)
                      ("y_step_vector", 0x3), ("y_pixels", 0x4), ("x_step_vector", 0x5), ("x_pixels", 0x6),
                      ("intra_anim_frame_counter", 0x7), ("anim_frame_counter", 0x8),
                      ("facing_direction", 0x9),   # (0 down, 4 up, 8 left, 0xC right)
                      ("y_adjusted", 0xA), ("x_adjusted", 0xB), ("collision_data", 0xC))
SPRITE_DATA2 = Layout("spritestatedata2", 0x10,
                      ("walk_animation_counter", 0x0), ("y_displacement", 0x2), ("x_displacement", 0x3),
                      ("map_y", 0x4), ("map_x", 0x5),   # (map coordinates + 4)
                      ("movement_byte1", 0x6),   # (0xFF: stays)
                      ("grass_priority", 0x7), ("movement_delay", 0x8), ("orig_facing_direction", 0x9),
                      ("picture_id", 0xD), ("image_base_offset", 0xE))
WARP_ENTRY = Layout("wWarpEntries entry", 4, ("y", 0), ("x", 1), ("warp_id", 2), ("map_id", 3))
# ROM
MOVE = Layout("move (data/moves/moves.asm)", 6,
              ("animation", 0), ("effect", 1), ("power", 2), ("type", 3), ("accuracy", 4), ("pp", 5))
BASE_STATS = Layout("base_stats (data/pokemon/base_stats)", 28,
                    ("dex", 0), ("stats", 1, "u8", 5),   # HP, attack, defense, speed, special
                    ("type1", 6), ("type2", 7), ("catch_rate", 8), ("base_exp", 9), ("pic_size", 10),
                    ("front_pic", 11, "u16"), ("back_pic", 13, "u16"), ("level1_moves", 15, "u8", 4),
                    ("growth_rate", 19), ("tmhm", 20, "bytes", 7))
SPRITE_SHEET = Layout("SpriteSheetPointerTable entry", 4,
                      ("pointer", 0, "u16"),
                      ("size", 2),   # (bytes: 0x40 a single picture, 0xC0 with the walking frames)
                      ("bank", 3))
MAP_HEADER = Layout("map_header", 10,   # (MapHeaderPointers; then a connection per bit set, the objects' pointer)
                    ("tileset", 0), ("height", 1), ("width", 2), ("blocks", 3, "u16"), ("text_pointers", 5, "u16"),
                    ("script", 7, "u16"),
                    ("connections", 9))   # (bits 3-0: north, south, west, east)
MAP_CONNECTION = Layout("map_connection_struct", 11,
                        ("map", 0), ("strip_src", 1, "u16"), ("strip_dest", 3, "u16"), ("strip_length", 5),
                        ("map_width", 6), ("y_alignment", 7), ("x_alignment", 8), ("view_pointer", 9, "u16"))
TRAINER_HEADER = Layout("trainer header (the trainer macro)", 12,
                        ("flag_bit", 0),   # (the event flag's bit: also the trainer's sprite slot)
                        ("view_range", 1),   # (high nybble)
                        ("flag_address", 2, "u16"),   # (the event flag's byte in wEventFlags)
                        ("before_text", 4, "u16"), ("after_battle_text", 6, "u16"), ("end_battle_text", 8, "u16"),
                        ("end_battle_text_2", 10, "u16"))


class Gen1Reader(Reader):
    gen = 1
    party_struct = PARTY_MON
    battle_struct = BATTLE_MON
    party_size = PARTY_MON.size
    moves_off = PARTY_MON.offset("moves")

    def __init__(self, name, pyboy):
        super().__init__(name, pyboy)
        s = self.s
        self.map, self.y, self.x = s("wCurMap"), s("wYCoord"), s("wXCoord")
        self.facing = s("wSpritePlayerStateData1FacingDirection")
        self.battle = s("wIsInBattle")
        self.party_count, self.party_mon, self.nicks = s("wPartyCount"), s("wPartyMons"), s("wPartyMonNicks")
        self.enemy = s("wEnemyMon")
        self.sprites = s("wSpriteStateData1")
        self.collision_ptr, self.grass_tile = s("wTilesetCollisionPtr"), s("wGrassTile")
        # ROM tables
        o = games.rom_offset(name, "Moves")
        names = [""] + self.rom_text_list("MoveNames", 165)
        # Japanese Green: the Japanese names of the data tables (sure to be whole, whatever the dump)
        self.names_lang = "J" if self.jp else None
        if self.names_lang:
            import json
            table = json.loads((games.DATA / "gen3" / "moves.json").read_text(encoding="utf-8"))
            names = [""] + [(table[i].get("localised_names") or {}).get(self.names_lang) or names[i] for i in range(1, 166)]
        self.moves = {}
        for i in range(1, 166):
            mv = MOVE.read(self.rom, o + MOVE.size * (i - 1))
            self.moves[i] = {"name": names[i], "power": mv["power"], "type": TYPES.get(mv["type"], "?"),
                             "acc": round(mv["accuracy"] * 100 / 255), "pp": mv["pp"]}
        self.species = dict(enumerate(self.rom_text_list("MonsterNames", 190, 5 if self.jp else 10), 1))
        self.item_names = [""] + self.rom_text_list("ItemNames", 97)
        order, base = games.rom_offset(name, "PokedexOrder"), games.rom_offset(name, "BaseStats")
        if self.names_lang:  # the real names, by Pokédex number
            import icons
            for idx in self.species:
                j = icons.names(self.rom[order + idx - 1]).get(self.names_lang)
                if j and 1 <= self.rom[order + idx - 1] <= 151:
                    self.species[idx] = j
        mew = games.symbols(name).get("MewBaseStats") and games.rom_offset(name, "MewBaseStats")
        self.growth = {}
        self.base_stats = {}   # internal index -> (HP, attack, defence, speed, special): a boxed Pokémon's stats
        self.dex_types = {}   # Pokédex number -> its types (the window's Pokédex filter)
        self.dex = {idx: self.rom[order + idx - 1] for idx in range(1, 191)}  # internal index -> Pokédex
        for idx in range(1, 191):
            dex = self.rom[order + idx - 1]
            if 1 <= dex <= 150 or (dex == 151 and not mew):
                at = base + BASE_STATS.size * (dex - 1)
            elif dex == 151:
                at = mew
            else:
                continue
            bs = BASE_STATS.read(self.rom, at)
            self.growth[idx] = bs["growth_rate"]
            self.base_stats[idx] = tuple(bs["stats"])
            t1, t2 = TYPES.get(bs["type1"], "?"), TYPES.get(bs["type2"], "?")
            self.dex_types[dex] = [t1] if t1 == t2 else [t1, t2]

    def types_of(self, dex):
        return self.dex_types.get(dex) or ["?"]

    def fast_text(self):
        """The text speed set to fast (wOptions bits 0-3 = 1), as the options menu would: the agent reads every
        message, a slow one only costs time. None before a game is loaded, "" when it was fast already, else what
        it was (French, for `./g state`)."""
        import game_options
        a = self.s("wOptions")
        if self.rd(self.s("wPlayerName")) in NAME_NOT_SET:
            return None
        o = self.rd(a)
        if o & 0x0F == 1:
            return ""
        self.mem[a] = (o & 0xF0) | 1
        return ("RAPIDE", "MOYENNE", "LENTE")[game_options.text_speed(o)]

    def options(self):
        """The options menu as the game has it now (the window's Réglages tab: game_options.build); None before a
        game is loaded. wOptions: bits 0-3 the text delay (1 fast, 3 medium, 5 slow), bit 7 battle animation off,
        bit 6 battle style SET; Yellow also bits 4-5 the sound (mono, earphone 1-3) and wPrinterSettings."""
        import game_options
        if self.rd(self.s("wPlayerName")) in NAME_NOT_SET:
            return None
        o = self.rd(self.s("wOptions"))
        values = {"text_speed": game_options.text_speed(o), "battle_scene": o >> 7 & 1, "battle_style": o >> 6 & 1}
        if games.symbols(self.name).get("wPrinterSettings"):
            values["sound"] = o >> 4 & 3
            values["print"] = game_options.printer(self.rd(self.s("wPrinterSettings")))
        return game_options.build(self.name, values)

    def position(self):
        return self.rd(self.map), self.rd(self.x), self.rd(self.y)

    def walk_grid(self):
        """9x10 grid of 16px blocks centred on the player: '@' player, '#' wall, '.' walkable, 'N' sprite.
        Same method as PyBoy's Pokémon Gen 1 wrapper (tileset collision list), with this game's addresses."""
        mem = self.mem
        ptr = mem[self.collision_ptr] | (mem[self.collision_ptr + 1] << 8)
        walkable = []
        if mem[0xFFD7] > 0:  # hTileAnimations: outdoor tilesets have grass
            grass = mem[self.grass_tile]
            if grass != 0xFF:
                walkable.append(grass + 0x100)
        for i in range(0x180):
            t = mem[ptr + i]
            if t == 0xFF:
                break
            walkable.append(t + 0x100)
        (scx, scy), _ = self.pyboy.screen.get_tilemap_position()
        tm = np.array(self.pyboy.tilemap_background[:, :])
        tm = np.roll(np.roll(tm, -scy // 8, axis=0), -scx // 8, axis=1)[:18, :20]
        ok = np.isin(tm[1::2, ::2], walkable)
        grid = [["." if ok[r][c] else "#" for c in range(10)] for r in range(9)]
        for i in range(1, 16):
            sp = self.read_struct(SPRITE_DATA1, self.sprites + SPRITE_DATA1.size * i)
            if sp["picture_id"] == 0 or sp["image_index"] == 0xFF:  # no picture / off-screen
                continue
            r, c = (sp["y_pixels"] + 4) // 16, sp["x_pixels"] // 16
            if 0 <= r < 9 and 0 <= c < 10:
                grid[r][c] = "N"
        grid[4][4] = "@"
        return ["".join(row) for row in grid]

    def full_map(self):
        """The whole current map, one cell per step: '#' blocked, 'T' tree, 'C' a small tree Cut opens, '~' water, 'v < > ^' one-way ledge,
        '.' walkable, '"' tall grass, 'N' person/object,
        'D' warp (door, stairs, cave...). Built from the map's blocks (wOverworldMap, 3-block border)
        decomposed with the tileset's blockset (ROM), then the same collision test as walk_grid
        (bottom-left tile of each 16x16 cell in the tileset's walkable list)."""
        mem, s, rom = self.mem, self.s, self.rom
        bw, bh = mem[s("wCurMapWidth")], mem[s("wCurMapHeight")]
        if not (0 < bw <= 64 and 0 < bh <= 64):
            return None
        bank = mem[s("wTilesetBank")]
        ptr = mem[s("wTilesetBlocksPtr")] | (mem[s("wTilesetBlocksPtr") + 1] << 8)
        blocks_at = bank * 0x4000 + (ptr - 0x4000) if ptr >= 0x4000 else ptr
        cptr = mem[self.collision_ptr] | (mem[self.collision_ptr + 1] << 8)
        walkable = set()
        for i in range(0x180):
            t = mem[cptr + i]
            if t == 0xFF:
                break
            walkable.add(t)
        grass = mem[self.grass_tile] if mem[0xFFD7] > 0 and mem[self.grass_tile] != 0xFF else None
        if grass is not None:
            walkable.add(grass)
        overworld = s("wOverworldMap")
        # what each cell is (trees, water, ledges...: tileset tile ids, see mapart) and a plausible colour for it
        if not hasattr(self, "_tables"):
            self._tables = mapart.gen1_tables(rom, lambda sym: games.rom_offset(self.name, sym))
        tileset = mem[s("wCurMapTileset")]
        counters = {mem[s("wTilesetTalkingOverTiles") + k] for k in range(3)} - {0xFF}
        label = mapart.Labels()
        rows, kinds, colours = [], [], np.zeros((2 * bh, 2 * bw, 3), np.uint8)
        floor = mapart.PLAUSIBLE["sol / chemin" if tileset in mapart.OUTDOOR_TILESETS else "sol"]
        for cy in range(2 * bh):
            row, kind = [], []
            for cx in range(2 * bw):
                block = mem[overworld + (cy // 2 + 3) * (bw + 6) + cx // 2 + 3]
                tile = rom[blocks_at + 16 * block + 4 * ((cy % 2) * 2 + 1) + (cx % 2) * 2]
                ch, name = mapart.gen1_cell(self._tables, tileset, tile, tile in walkable, grass, counters)
                row.append(ch)
                kind.append(label(name))
                c = mapart.plausible(name, floor)
                colours[cy, cx] = (c >> 16 & 255, c >> 8 & 255, c & 255)
            rows.append(row)
            kinds.append(kind)
        gone = self.hidden_sprites()
        data2 = s("wSpriteStateData2")
        for i in range(1, 16):  # people and objects (map coordinates +4), but the ones the game hides now
            if self.read_struct(SPRITE_DATA1, self.sprites + SPRITE_DATA1.size * i)["picture_id"] and i not in gone:
                sp2 = self.read_struct(SPRITE_DATA2, data2 + SPRITE_DATA2.size * i)
                y, x = sp2["map_y"] - 4, sp2["map_x"] - 4
                if 0 <= y < 2 * bh and 0 <= x < 2 * bw:
                    rows[y][x] = "N"
                    kinds[y][x] = label("personnage / objet")
        objects = self.map_objects(2 * bw, 2 * bh)
        def tile_at(cx, cy):   # a cell's bottom-left (collision) tile; outside the map: wOverworldMap's border
            blk = mem[overworld + (cy // 2 + 3) * (bw + 6) + cx // 2 + 3]
            return rom[blocks_at + 16 * blk + 4 * ((cy % 2) * 2 + 1) + (cx % 2) * 2]

        def stand(t):   # the player can be on a cell with this tile (on foot, in the grass, surfing)
            return t in walkable or (t == mapart.WATER_TILE and tileset in self._tables["water"])
        warps = []
        for i in range(min(mem[s("wNumberOfWarps")], 32)):
            wp = self.read_struct(WARP_ENTRY, s("wWarpEntries") + WARP_ENTRY.size * i)
            y, x, dest = wp["y"], wp["x"], wp["map_id"]
            if 0 <= y < 2 * bh and 0 <= x < 2 * bw:
                if not self.warp_usable(x, y, 2 * bw, 2 * bh, tileset, stand, tile_at):
                    continue
                rows[y][x] = "D"
                warps.append((x, y, self.maps.get(dest, "?") if dest != 0xFF else "sortie (carte précédente)"))
                kinds[y][x] = label(f"passage → {warps[-1][2]}")
        exits = {}
        conn = mem[s("wCurMapConnections")]
        for bit, side, sym in ((3, "nord", "wNorthConnectedMap"), (2, "sud", "wSouthConnectedMap"),
                               (1, "ouest", "wWestConnectedMap"), (0, "est", "wEastConnectedMap")):
            if conn >> bit & 1:
                exits[side] = self.maps.get(mem[s(sym)], "?")
        return {"rows": ["".join(r) for r in rows], "warps": warps, "exits": exits,
                "colors": mapart.hex_rows(colours), "kinds": kinds, "labels": label.names, "objects": objects,
                "player_icon": self.player_icon()}

    # the map's objects (full_map's "objects") ----------------------------------------------------------------------
    # A sprite is told by its graphics: SpriteSheetPointerTable (4 bytes a picture id from 1: pointer, bytes, bank)
    # points at the pictures, whose pret labels name them (PokeBallSprite, BoulderSprite...). The ids differ (Yellow's
    # still sprites come after its Pokémon ones: Poké Ball 0x47, Boulder 0x49; the others 0x3D, 0x3F), the labels do
    # not. One-picture sprites (0x40 bytes: no walking frames) never turn: no facing.
    SPRITE_ITEM = {"PokeBallSprite"}
    SPRITE_THING = {"FossilSprite", "BoulderSprite", "PaperSprite", "PokedexSprite", "ClipboardSprite",
                    "OldAmberSprite"}
    # (their names: games.THINGS keys; a Poké Ball that is no item ball: "ball")
    THING_KEYS = {"FossilSprite": "fossil", "BoulderSprite": "boulder", "PaperSprite": "paper",
                  "PokedexSprite": "pokedex", "ClipboardSprite": "clipboard", "OldAmberSprite": "old_amber",
                  "PokeBallSprite": "ball"}

    def sprite_kinds(self):
        """Picture id -> (kind, still): "item" the Poké Ball, "thing" a boulder / fossil / paper / Pokédex /
        clipboard / Old Amber, "person" the rest (people, the overworld Pokémon, Snorlax); still = one picture."""
        if not hasattr(self, "_sprite_kinds"):
            labels = {}
            for k, at in games.symbols(self.name).items():
                if k.endswith("Sprite") and "." not in k:
                    labels.setdefault(at, k)
            rom, t, out = self.rom, games.rom_offset(self.name, "SpriteSheetPointerTable"), {}
            self._sprite_labels = {}
            for i in range(1, 0x60):
                e = SPRITE_SHEET.read(rom, t + SPRITE_SHEET.size * (i - 1))
                lab = labels.get((e["bank"], e["pointer"]))
                if lab:   # (past the table's end the bytes point at no picture)
                    out[i] = ("item" if lab in self.SPRITE_ITEM else "thing" if lab in self.SPRITE_THING
                              else "person", e["size"] <= 0x40)
                    self._sprite_labels[i] = lab
            self._sprite_kinds = out
        return self._sprite_kinds

    def map_templates(self, mid):
        """The map's object templates in its ROM header (MapHeaderBanks / MapHeaderPointers, the object data after
        the border block, the warps and the signs): [(picture, text byte, next byte)] in sprite-slot order (slot i =
        entry i - 1, as LoadMapHeader loads them); text byte bit 7 = an item ball (+1 byte: the item), bit 6 = a
        trainer or a Pokémon fought on the map (+2 bytes: trainer class OPP_xxx (>= 200) or species, then its party /
        level). Cached per map."""
        cache = self.__dict__.setdefault("_templates", {})
        if mid not in cache:
            rom, out = self.rom, []
            try:
                h, at = self.map_header(mid)
                conn = rom_field(MAP_HEADER, rom, "connections", h)
                p = h + MAP_HEADER.size + MAP_CONNECTION.size * bin(conn & 0x0F).count("1")
                o = at(rom[p] | rom[p + 1] << 8) + 1
                o += 1 + 4 * rom[o]
                o += 1 + 3 * rom[o]
                n, o = rom[o], o + 1
                for _ in range(min(n, 16)):
                    out.append((rom[o], rom[o + 5], rom[o + 6]))   # (+6: a trainer's class, an item ball's item)
                    o += 6 + (2 if rom[o + 5] & 0x40 else 1 if rom[o + 5] & 0x80 else 0)
            except (KeyError, IndexError):
                out = []
            cache[mid] = out
        return cache[mid]

    def map_header(self, mid):
        """(ROM offset of the map's header (MapHeaderBanks / MapHeaderPointers; MAP_HEADER), the function turning a
        pointer of the map's bank into a ROM offset)."""
        rom = self.rom
        hb, hp = games.rom_offset(self.name, "MapHeaderBanks"), games.rom_offset(self.name, "MapHeaderPointers")
        bank = rom[hb + mid]

        def at(a):
            return a if a < 0x4000 else bank * 0x4000 + a - 0x4000
        return at(rom[hp + 2 * mid] | rom[hp + 2 * mid + 1] << 8), at

    def map_trainers(self, mid):
        """Sprite slot -> (event flag byte, bit) of the map's trainers, read from the ROM, cached per map. A trainer:
        its template has bit 6 of the text byte (fought) and a trainer class (+6, OPP_xxx >= 200; below is a
        Pokémon: the legendary birds, Mewtwo, which have trainer headers too) and its text (the map's text
        pointers, header +5; text id = text byte & 0x3F, from 1) is `text_asm; ld hl, <trainer header>` (08 21 lo
        hi; then call TalkToTrainer, or a map's jr to it): the header (12 bytes: the flag's bit, which is also the
        sprite slot (CheckFightingMapTrainers stores it to wSpriteIndex), the sight range, the flag's byte in
        wEventFlags, its texts) is what TalkToTrainer and the sight check read, its flag set once the trainer is
        beaten. Cinnabar Gym's trainers (fought by talking or by a wrong quiz answer) instead start with `text_asm;
        call CinnabarGymSetTrainerHeader; CheckEvent` (08 cd lo hi fa lo hi cb bb: ld a, [flag byte]; bit b, a).
        Gym leaders (a text_asm starting with their own CheckEvent), the rivals, Nugget Bridge's Rocket and the
        Game Corner's Rocket are scripted: not listed. The Elite Four have trainer headers: listed."""
        cache = self.__dict__.setdefault("_trainers", {})
        if mid in cache:
            return cache[mid]
        rom, out = self.rom, {}
        ev = self.s("wEventFlags")
        try:
            h, at = self.map_header(mid)
            texts = at(rom_field(MAP_HEADER, rom, "text_pointers", h))
            for slot, (_, tb, cls) in enumerate(self.map_templates(mid), 1):
                if not tb & 0x40 or cls < 200 or not tb & 0x3F:
                    continue
                flag = self.text_trainer_flag(at, texts, slot, tb)
                if flag is None:
                    continue
                a, bit = flag
                if ev <= a + bit // 8 < ev + 0x140:   # (wEventFlags: 2560 flags)
                    out[slot] = (a + bit // 8, bit % 8)
        except (KeyError, IndexError):
            out = {}
        cache[mid] = out
        return cache[mid]

    def text_trainer_flag(self, at, texts, slot, tb):
        """map_trainers, the sprite of `slot` whose template's text byte is tb: its event flag (byte address, bit) as
        its text's code names it (a trainer header, Cinnabar Gym's CheckEvent), or None (not a trainer's text)."""
        rom = self.rom
        k = texts + 2 * ((tb & 0x3F) - 1)
        t = at(rom[k] | rom[k + 1] << 8)
        if rom[t] != 0x08:   # (TX_ASM)
            return None
        if rom[t + 1] == 0x21:
            hd = at(rom[t + 2] | rom[t + 3] << 8)
            a, bit = (rom_field(TRAINER_HEADER, rom, "flag_address", hd),
                      rom_field(TRAINER_HEADER, rom, "flag_bit", hd))
            if bit != slot:   # (not a trainer header: some other pointer)
                return None
            return a, bit
        if rom[t + 1] == 0xCD and rom[t + 4] == 0xFA and rom[t + 7] == 0xCB and rom[t + 8] & 0xC7 == 0x47:
            return rom[t + 5] | rom[t + 6] << 8, rom[t + 8] >> 3 & 7
        return None

    def hidden_sprites(self):
        """The sprite slots (1-15) the game does not show now: a toggleable-object flag set (IsObjectHidden:
        wToggleableObjectList's slot / index pairs ending with 0xFF, the index's bit in wToggleableObjectFlags;
        "Missable" in the French symbols), and Yellow's Pikachu slot while it is not drawn (image index 0xFF)."""
        mem, syms, out = self.mem, games.symbols(self.name), set()
        lst = syms.get("wToggleableObjectList") or syms.get("wMissableObjectList")
        flags = syms.get("wToggleableObjectFlags") or syms.get("wMissableObjectFlags")
        if lst and flags:
            a = lst[1]
            for _ in range(16):
                if mem[a] == 0xFF:
                    break
                k = mem[a + 1]
                if mem[flags[1] + k // 8] >> (k % 8) & 1:
                    out.add(mem[a])
                a += 2
        pika = syms.get("wSpritePikachuStateData1")
        if pika and self.read_struct(SPRITE_DATA1, pika[1])["image_index"] == 0xFF:
            out.add((pika[1] - self.sprites) // SPRITE_DATA1.size)
        return out

    def map_objects(self, w, h):
        """full_map's "objects": [{"x", "y", "kind", "facing"}] for the sprites of slots 1-15 (wSpriteStateData1 /
        2: SPRITE_DATA1 / SPRITE_DATA2) inside the map, but the ones a
        toggleable-object flag hides (IsObjectHidden: wToggleableObjectList's slot / index pairs, the index's bit in
        wToggleableObjectFlags; "Missable" in the French symbols): an item taken, a person gone. A Poké Ball sprite
        whose template is no item ball (Oak's starters, Fuchsia's Voltorb pen, the Power Plant's Voltorb / Electrode)
        is a "thing". Facing: people only; a sprite not drawn that stays facing one way (movement byte 2 in
        wMapSpriteData: 0xD0-0xD3 down / up / left / right) is given that way (its struct keeps 0 until it is first
        drawn). Yellow's Pikachu (wSpritePikachuStateData1, slot 15) while it is drawn. A trainer (map_trainers)
        has "trainer": "new" (its event flag clear: it fights when it sees the player or is spoken to) or
        "beaten"."""
        mem, s, syms = self.mem, self.s, games.symbols(self.name)
        hidden = self.hidden_sprites()
        kinds, tmpl = self.sprite_kinds(), self.map_templates(mem[self.map])
        trainers = self.map_trainers(mem[self.map])
        pika = syms.get("wSpritePikachuStateData1", (0, -1))[1]
        data2, spritedata = s("wSpriteStateData2"), s("wMapSpriteData")
        out = []
        for i in range(1, 16):
            b1 = self.sprites + SPRITE_DATA1.size * i
            d1, d2 = self.read_struct(SPRITE_DATA1, b1), self.read_struct(SPRITE_DATA2, data2 + SPRITE_DATA2.size * i)
            pic = d1["picture_id"]
            if not pic or i in hidden:
                continue
            y, x = d2["map_y"] - 4, d2["map_x"] - 4
            if not (0 <= y < h and 0 <= x < w):
                continue
            if b1 == pika:
                if d1["image_index"] == 0xFF:
                    continue
                kind, still = "person", False
            else:
                kind, still = kinds.get(pic, ("person", False))
                if kind == "item" and i <= len(tmpl) and tmpl[i - 1][0] == pic and not tmpl[i - 1][1] & 0x80:
                    kind = "thing"
            what = games.thing(self.THING_KEYS.get(self._sprite_labels.get(pic))) if kind == "thing" else {}
            facing = None
            if kind == "person" and not still:
                f, m2 = d1["facing_direction"], mem[spritedata + 2 * (i - 1)]
                if d1["image_index"] == 0xFF and d2["movement_byte1"] == 0xFF and 0xD0 <= m2 <= 0xD3 and b1 != pika:
                    f = (m2 - 0xD0) * 4
                facing = FACING_NAMES.get(f & 0xC)
            out.append({"x": x, "y": y, "kind": kind, "facing": facing, **what})
            if kind == "person" and i in trainers and b1 != pika:
                a, bit = trainers[i]
                out[-1]["trainer"] = "beaten" if mem[a] >> bit & 1 else "new"
        return out

    # the player's head (full_map's "player_icon") -------------------------------------------------------------------
    # The player is sprite slot 0 (picture 1, facing +9); its tiles are RedSprite, or RedBikeSprite on the bike
    # (LoadPlayerSpriteGraphics by wWalkBikeSurfState: 0 walking, 1 bike, 2 surfing, where Seel / Yellow's surfing
    # Pikachu is drawn: the walking head is kept then). Colours: rOBP0 as GBPalNormal sets it on the overworld ($D0:
    # colour 1 white, 2 light, 3 black). DMG games: that shade in the window's colouring of sprites 0
    # (server.dmg_tables: the game's own GBC palette by default; another colouring: its name in the file's name);
    # Yellow (a GBC game): the CGB object palette 0 the game made from rOBP0 and the map's palette, read from the
    # palette RAM (it changes from town to town: one file per colour set, a CRC of the colours in its name).
    OBP0_NORMAL = 0xD0
    HEAD_ROWS = {"RedBikeSprite": 9}   # (the handlebar from row 9 on)

    def player_icon(self):
        try:
            mem, s = self.mem, self.s
            if (self.rd(s("wPlayerName")) in NAME_NOT_SET or not 0 < mem[s("wCurMapWidth")] <= 64
                    or not self.read_struct(SPRITE_DATA1, self.sprites)["picture_id"]):
                return None
            facing = FACING_NAMES[mem[self.facing] & 0xC]
            sprite = "RedBikeSprite" if mem[s("wWalkBikeSurfState")] == 1 else "RedSprite"
            if games.GAMES[self.name]["colour"] == "dmg":
                return self.dmg_head(sprite, facing)
            # Yellow: palette RAM (rOCPS index, rOCPD data; the index register put back as it was), only while the
            # overworld palettes are the normal ones (a fade or a battle changes them)
            if mem[0xFF48] != self.OBP0_NORMAL or self.rd(self.battle) or not mem[0xFF40] & 0x80:
                return self.__dict__.get("_heads", {}).get(("last", sprite, facing))
            old, raw = mem[0xFF6A], []
            for i in range(8):
                mem[0xFF6A] = i
                raw.append(mem[0xFF6B])
            mem[0xFF6A] = old & 0xBF
            key = (sprite, facing, bytes(raw))
            heads = self.__dict__.setdefault("_heads", {})
            if key not in heads:
                colours = [cgb_rgb(raw[2 * i] | raw[2 * i + 1] << 8) for i in range(4)]
                heads[key] = self.head_file(sprite, facing, colours, "-%06x" % (zlib.crc32(bytes(raw[2:])) & 0xFFFFFF))
            heads[("last", sprite, facing)] = heads[key]
            return heads[key]
        except Exception:  # noqa: BLE001  (the minimap keeps its dot)
            return None

    def dmg_head(self, sprite, facing):
        """player_icon, a DMG game: the head's file in the window's colouring of sprites 0 (made once per sprite,
        facing and colouring)."""
        pal = window_palette()
        key = (sprite, facing, pal)
        if key not in self.__dict__.setdefault("_heads", {}):
            _, _, obj0, _ = games.DMG_PALETTES.get(pal) or games.DMG_PALETTES["gbc"]
            if obj0 is None:
                obj0 = games.GBC_AUTO.get(games.GAMES[self.name]["header"], games.GBC_AUTO["POKEMON RED"])[1]
            ramp = [obj0[self.OBP0_NORMAL >> 2 * i & 3] for i in range(4)]
            colours = [(c >> 16 & 255, c >> 8 & 255, c & 255) for c in ramp]
            self._heads[key] = self.head_file(sprite, facing, colours, "" if pal == "gbc" else "-" + pal)
        return self._heads[key]

    def head_file(self, sprite, facing, colours, suffix):
        stem = {"RedSprite": "red", "RedBikeSprite": "red-bike"}[sprite]
        path = games.DATA / "icons" / self.name / "player" / f"{stem}-{facing}{suffix}.png"
        return head_png(path, self.rom, games.rom_offset(self.name, sprite), facing, colours,
                        self.HEAD_ROWS.get(sprite, HEAD_ROWS))

    # the warps the game takes (full_map shows no other) -------------------------------------------------------------
    def warp_rule(self):
        """The game's warp rule, read once from the ROM. A warp event is taken (CheckWarpsNoCollision while a
        direction is held, CheckWarpsCollision when the player bumps into something) only while the player stands on
        its cell and: the tile under him (the cell's bottom-left one) is one of the tileset's door tiles
        (IsPlayerStandingOnDoorTile: DoorTileIDPointers = tileset, pointer; lists end with 0) or warp tiles
        (IsPlayerStandingOnDoorTileOrWarpTile: WarpTileIDPointers, a list per tileset ending with 0xFF); or else
        ExtraWarpCheck's test passes: on the maps and tilesets its cp / jr z chain sends to IsWarpTileInFrontOfPlayer
        (the overworld, ship, ship port and plateau tilesets, Rock Tunnel 1F, Rocket Hideout B1F / B2F / B4F) the tile
        in front of him is in WarpTileListPointers' list for his facing (down, up, left, right); elsewhere he faces
        the map's edge from its edge row (IsPlayerFacingEdgeOfMap: the mats of the rooms). SS Anne Bow has its own
        front test (IsSSAnneBowWarpTileInFrontOfPlayer): its warps are kept.
        {"doors" / "warps": {tileset: tiles}, "front": {(dx, dy): tiles}, "maps" / "sets": {id: 1 edge | 2 front},
        "bow": SS Anne Bow's map id}."""
        if hasattr(self, "_warp_rule"):
            return self._warp_rule
        rom, syms = self.rom, games.symbols(self.name)

        def off(sym):
            return games.rom_offset(self.name, sym)

        def u16(o):
            return rom[o] | rom[o + 1] << 8

        def near(sym, a):   # a pointer of the table `sym` (same bank)
            return a if a < 0x4000 else syms[sym][0] * 0x4000 + a - 0x4000

        def tiles(o, stop):
            out = set()
            while rom[o] != stop and len(out) < 64:
                out.add(rom[o])
                o += 1
            return out
        doors, o = {}, off("DoorTileIDPointers")
        while rom[o] != 0xFF and len(doors) < 32:
            doors[rom[o]] = tiles(near("DoorTileIDPointers", u16(o + 1)), 0)
            o += 3
        wt = off("WarpTileIDPointers")
        warps = {ts: tiles(near("WarpTileIDPointers", u16(wt + 2 * ts)), 0xFF) for ts in range(0x19)}
        wl = off("WarpTileListPointers")
        front = {d: tiles(near("WarpTileListPointers", u16(wl + 2 * k)), 0xFF)
                 for k, d in enumerate(((0, 1), (0, -1), (-1, 0), (1, 0)))}
        # ExtraWarpCheck: ld a, [wCurMap] / cp MAP / jr z, ... then ld a, [wCurMapTileset] / and a (OVERWORLD) or
        # cp TILESET / jr z, ...; .useFunction1 (the edge) falls through, .useFunction2 is the tile in front
        o, a0 = off("ExtraWarpCheck"), syms["ExtraWarpCheck"][1]
        to = {syms["ExtraWarpCheck.useFunction1"][1]: 1, syms["ExtraWarpCheck.useFunction2"][1]: 2}
        cases = {syms["wCurMap"][1]: {}, syms["wCurMapTileset"][1]: {}}
        which, k = None, 0
        while k < 80 and rom[o + k] != 0x21:   # (up to ld hl, the function chosen)
            b = rom[o + k]
            if b == 0xFA:
                which, k = cases.get(u16(o + k + 1)), k + 3
                continue
            if b == 0xFE and rom[o + k + 2] == 0x28 and which is not None:
                which[rom[o + k + 1]] = to.get(a0 + k + 4 + (rom[o + k + 3] ^ 0x80) - 0x80, 1)
                k += 4
                continue
            if b == 0xA7 and rom[o + k + 1] == 0x28 and which is not None:
                which[0] = to.get(a0 + k + 3 + (rom[o + k + 2] ^ 0x80) - 0x80, 1)
                k += 3
                continue
            k += 1
        # IsWarpTileInFrontOfPlayer: ld a, [wCurMap] / cp SS_ANNE_BOW / jr z, IsSSAnneBowWarpTileInFrontOfPlayer
        code = rom[off("IsWarpTileInFrontOfPlayer"):off("IsWarpTileInFrontOfPlayer") + 40]
        cur = bytes((0xFA, syms["wCurMap"][1] & 0xFF, syms["wCurMap"][1] >> 8, 0xFE))
        at = code.find(cur)
        self._warp_rule = {"doors": doors, "warps": warps, "front": front, "maps": cases[syms["wCurMap"][1]],
                           "sets": cases[syms["wCurMapTileset"][1]], "bow": code[at + 4] if at >= 0 else None}
        return self._warp_rule

    def warp_usable(self, x, y, w, h, tileset, stand, tile_at):
        """The game can take the warp event on cell (x, y) of this w x h map (warp_rule): stand(tile) = the player
        can be on a cell with that tile, tile_at(cx, cy) = a cell's bottom-left tile (the border's outside)."""
        rule, t, mid = self.warp_rule(), tile_at(x, y), self.mem[self.map]
        if not stand(t):
            return False
        if t in rule["doors"].get(tileset, ()) or t in rule["warps"].get(tileset, ()) or mid == rule["bow"]:
            return True
        if (rule["maps"].get(mid) or rule["sets"].get(tileset) or 1) == 2:
            return any(tile_at(x + dx, y + dy) in ids for (dx, dy), ids in rule["front"].items())
        return x in (0, w - 1) or y in (0, h - 1)

    def owned(self, dex):
        """The Pokédex says this species was caught (None: not a species of this game)."""
        if not 0 < dex <= 151:
            return None
        return bool(self.mem[self.s("wPokedexOwned") + (dex - 1) // 8] >> ((dex - 1) % 8) & 1)

    def pokedex(self):
        """The window's Pokédex tab: {"owned", "seen"}, the flags as bytes (bit (number - 1), wPokedexOwned and
        wPokedexSeen just after it); None before a game is loaded (title screen, intro: no player name)."""
        mem, s = self.mem, self.s
        if mem[s("wPlayerName")] in NAME_NOT_SET or mem[self.party_count] > 6:
            return None
        return {"owned": self.rds(s("wPokedexOwned"), 19), "seen": self.rds(s("wPokedexSeen"), 19)}

    def box_names(self):
        """The boxes' names as the CHANGE BOX menu writes them (ROM BoxNames: one text, lines parted by 0x4E)."""
        if not hasattr(self, "_box_names"):
            o = games.rom_offset(self.name, "BoxNames")
            raw = bytes(self.rom[o:o + 200]).split(b"\x50")[0]
            self._box_names = [text_of(part, self.chars).strip() for part in raw.split(b"\x4e")]
        return self._box_names

    def boxes(self):
        """The PC's boxes (boxes.py's schema). The current box is in WRAM (wBoxDataStart: the PC works there), the
        others in the cartridge's SRAM (sBox1.., banks 2 and 3), written when the box is changed (and saved). Until
        the player first changes boxes (wCurrentBoxNum bit 7 clear), the others are empty: the first change empties
        them all in SRAM (what is there before is not a box). Western ROMs: 12 boxes of 20, Japanese: 8 of 30."""
        mem, s = self.mem, self.s
        if mem[s("wPlayerName")] in NAME_NOT_SET or mem[self.party_count] > 6:
            return None
        cap, count = (30, 8) if self.jp else (20, 12)
        size = 2 + cap + BOX_MON.size * cap + 2 * self.name_len * cap
        num = mem[s("wCurrentBoxNum")]
        cur = num & 0x7F
        if cur >= count:
            return None
        syms = games.symbols(self.name)
        raws = []
        for k in range(count):
            if k == cur:
                raws.append(bytes(mem[s("wBoxDataStart"):s("wBoxDataStart") + size]))
            elif num & 0x80:
                bank, a = syms[f"sBox{k + 1}"]
                raws.append(bytes(mem[bank, a:a + size]))
            else:
                raws.append(b"")
        names = (self.box_names() + [f"BOX {k + 1}" for k in range(count)])[:count]

        def mon(raw, k, b, nick):
            m = BOX_MON.read(raw, b)
            sp, level, dvs = m["species"], m["box_level"], m["dvs"]
            types = [TYPES.get(m["type1"], "?")] + ([TYPES.get(m["type2"], "?")] if m["type2"] != m["type1"] else [])
            card = self.box_card(raw, b, sp, level, dvs, BOX_MON, self.base_stats.get(sp), self.growth.get(sp, 0))
            # (Gen 1 keeps a stored Pokémon's HP and status)
            card.update(hp=m["hp"], status=status_text(m["status"]))
            return {"slot": k, "species": species_name(self.species, sp), "dex": self.dex.get(sp, 0),
                    "level": level, "nick": nick, "uid": f"{m['ot_id']:04x}{dvs:04x}",
                    "gender": None, "shiny": False, "item": "", "egg": False, "types": types,
                    "moves": self.moves_raw(m["moves"], m["pp"]), **card}
        return self.box_result((cur, tuple(raws)), cur, names,
                               lambda k: self.box_list(raws[k], cap, BOX_MON.size, mon) or [None] * cap)

    def storage_cursor(self):
        """Bill's PC's list of Pokémon on screen (withdraw / deposit / release): {"state": "main", "kind": "list",
        "pos": the line under the cursor (0-based, from the list's top: wListScrollOffset + wCurrentMenuItem),
        "count": its lines (the Pokémon + CANCEL), "party": the team's list (deposit), "mode": 0 withdraw, 1
        deposit, 2 release (wParentMenuItem)}; None when it is not up. DisplayListMenuID draws it at (5, 4), one
        line every two rows, PCPOKEMONLISTMENU (0) in wListMenuID; its ▶ is there while it takes the buttons (▷
        under the small menu opened over it)."""
        mem, s = self.mem, self.s
        if mem[s("wListMenuID")] != 0 or mem[s("wTopMenuItemY")] != 4 or mem[s("wTopMenuItemX")] != 5:
            return None
        item = mem[s("wCurrentMenuItem")]
        if item > 3 or self.tiles()[20 * (4 + 2 * item) + 5] != 0xED:
            return None
        lp = mem[s("wListPointer")] | mem[s("wListPointer") + 1] << 8
        if lp not in (s("wBoxDataStart"), self.party_count):
            return None
        return {"state": "main", "kind": "list", "pos": mem[s("wListScrollOffset")] + item, "count": mem[lp] + 1,
                "party": lp == self.party_count, "mode": mem[s("wParentMenuItem")]}

    def storage_screen(self):
        """The `menu:` line of Bill's PC's list: `pc_list (...)` (what it does, the box, the line under the cursor and
        its Pokémon); "" when it is not up."""
        import boxes as boxtext
        c = self.storage_cursor()
        if not c:
            return ""
        b = self.boxes()
        if not b:
            return ""
        box = b["boxes"][b["current"]]
        mons = [m for m in box["mons"] if m]
        if c["party"]:
            mons = self.read_state_party()
        pos, n = c["pos"], c["count"]
        what = ("CANCEL / RETOUR (dernière ligne)" if pos == n - 1 else
                boxtext.mon_text(mons[pos]) if pos < len(mons) else "?")
        mode = ("retirer", "déposer", "relâcher")[c["mode"]] if c["mode"] < 3 else "?"
        where = "l'équipe" if c["party"] else f"{box['name']} ({len(mons)}/{b['capacity']})"
        return (f"pc_list ({mode} ; liste de {where} ; cursor {pos + 1}/{n} = {what} ; la liste montre 4 lignes à la "
                f"fois ; up / down : choisir, \"a\" : ce Pokémon (son petit menu), \"b\" : retour ; ./g box goto <ligne>"
                f" : y aller)")

    def read_state_party(self):
        """The team as the box text writes a Pokémon (species, level, nickname)."""
        mem = self.mem
        out = []
        for i in range(min(mem[self.party_count], 6)):
            p = self.read_struct(PARTY_MON, self.party_mon + PARTY_MON.size * i)
            out.append({"species": species_name(self.species, p["species"]), "level": p["level"],
                        "nick": text_of(self.rds(self.nicks + i * self.name_len, self.name_len), self.chars)})
        return out

    def repel_steps(self):
        """The steps the Repel in use still has (0: none), None before a game is loaded. wRepelRemainingSteps: one byte
        (100, 200 or 250 once used, one less a step or a turn on the spot, the message at 0). Only Gen 1 takes another
        Repel meanwhile."""
        if self.rd(self.s("wPlayerName")) in NAME_NOT_SET:
            return None
        return self.rd(self.s("wRepelRemainingSteps"))

    def read_state(self):
        mem, s = self.mem, self.s
        party = []
        for i in range(min(mem[self.party_count], 6)):
            p = self.read_struct(PARTY_MON, self.party_mon + PARTY_MON.size * i)
            sp, level = p["species"], p["level"]
            rate = self.growth.get(sp, 0)
            types = [TYPES.get(p["type1"], "?")]
            if p["type2"] != p["type1"]:
                types.append(TYPES.get(p["type2"], "?"))
            party.append({
                "uid": f"{p['ot_id']:04x}{p['dvs']:04x}",  # OT id + DVs: same Pokémon wherever it is
                "species": species_name(self.species, sp), "nick": text_of(self.rds(self.nicks + i * self.name_len, self.name_len), self.chars),
                "dex": self.dex.get(sp, 0),
                "level": level, "hp": p["hp"], "max_hp": p["max_hp"],
                "status": status_text(p["status"]), "types": types,
                "exp": p["exp"],
                "exp_level": exp_for(level, rate), "exp_next": exp_for(level + 1, rate) if level < 100 else 0,
                "stats": {"ATK": p["attack"], "DEF": p["defense"], "SPD": p["speed"], "SPC": p["special"]},
                "moves": self.moves_raw(p["moves"], p["pp"]),
                "slot": i,
            })
        money = 0
        for k in range(3):
            v = mem[s("wPlayerMoney") + k]
            money = money * 100 + (v >> 4) * 10 + (v & 0xF)
        mid = mem[self.map]
        st = {
            "game": self.name, "gen": 1,
            "map": self.maps.get(mid, f"map#{mid}"), "map_id": mid,
            "x": mem[self.x], "y": mem[self.y],
            "facing": FACING_NAMES.get(mem[self.facing], mem[self.facing]),
            "player": text_of(self.rds(s("wPlayerName"), self.name_len), self.chars), "rival": text_of(self.rds(s("wRivalName"), self.name_len), self.chars),
            "money": money,
            "badges": [n for k, n in enumerate(KANTO_BADGES) if mem[s("wObtainedBadges")] >> k & 1],
            "dex_owned": sum(bin(mem[s("wPokedexOwned") + k]).count("1") for k in range(19)),
            "party": party,
            "bag": [(self.item_name(mem[s("wBagItems") + 2 * k]), mem[s("wBagItems") + 2 * k + 1])
                    for k in range(min(mem[s("wNumBagItems")], 20))],
            "battle": mem[self.battle],
            # in-game play time (the save screen's clock): hours, minutes, seconds
            "playtime": [mem[s("wPlayTimeHours")], mem[s("wPlayTimeMinutes")], mem[s("wPlayTimeSeconds")]],
            "league": mem[s("wNumHoFTeams")],  # Hall of Fame entries: the League beaten that many times
        }
        if repel := self.repel_steps():
            st["repel"] = repel
        if mem[self.battle]:
            e = self.read_struct(BATTLE_MON, self.enemy)   # (wEnemyMon)
            t1, t2 = TYPES.get(e["type1"], "?"), TYPES.get(e["type2"], "?")
            st["enemy"] = {"uid": f"foe:{e['species']:02x}:{e['dvs']:04x}",
                           "species": species_name(self.species, e["species"]), "level": e["level"],
                           "dex": self.dex.get(e["species"], 0),
                           "hp": e["hp"], "max_hp": e["max_hp"], "status": status_text(e["status"]),
                           "types": [t1] if t1 == t2 else [t1, t2],
                           "stats": {"ATK": e["attack"], "DEF": e["defense"], "SPD": e["speed"], "SPC": e["special"]},
                           "moves": self.moves_raw(e["moves"], e["pp"])}
            st["enemies"] = [st["enemy"]]
            for m in party:
                m["active"] = m["slot"] == mem[s("wPlayerMonNumber")]
            self.battle_hp(st["enemy"], party, mem[s("wPlayerMonNumber")])
            if mem[self.battle] == 2:   # (a trainer's: his whole party, one ball each)
                foes = [self.read_struct(PARTY_MON, s("wEnemyMons") + PARTY_MON.size * k)
                        for k in range(min(mem[s("wEnemyPartyCount")], 6))]
                st["foe_party"] = [ball_state(f["hp"], f["status"]) for f in foes]
                if stale_foe(e, foes, mem[s("wEnemyBattleStatus3")] & TRANSFORMED):
                    del st["enemy"], st["enemies"]   # (his first Pokémon not sent out yet)
        rows = self.screen_text()
        st["screen"] = rows if has_text(rows) else None
        st["grid"] = None if mem[self.battle] else self.walk_grid()
        box = "" if mem[self.battle] else self.storage_screen()
        if box:   # (Bill's PC's list: the line under the cursor and its Pokémon)
            st["menu"] = box
        return st

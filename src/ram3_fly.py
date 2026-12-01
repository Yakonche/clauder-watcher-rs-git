"""Gen 3 reader, the region maps: event flags and the event legendaries' unlocks, the Hoenn / Kanto region map
and Fly (its places, the keys that move the cursor), the map screen for the agent."""
import re
import unicodedata

import games
import menus
import numpy as np

from ram3_base import CHAR_NEWLINE, EOS, GBA_ROM, decode, encode, fr_rom_mapsec
from ram3_layouts import ITEM_SLOT, MAP_HEADER, REGION_MAP, SPRITE

# FireRed / LeafGreen's map sections (pokefirered include/constants/region_map_sections.h): Kanto's and the Sevii
# Islands' from MAPSEC_PALLET_TOWN to the last one, then MAPSEC_NONE (no section)
FRLG_MAPSEC_FIRST = 0x58   # MAPSEC_PALLET_TOWN
FRLG_MAPSEC_NONE = 0xC5
# the region maps' grids: 4 maps (Kanto, Sevii Islands 1-3, 4-5, 6-7) x 2 layers (the map, the dungeons) x 15 rows
# x 22 columns, a map section id per cell
FRLG_SECTION_GRIDS = 4 * 2 * 15 * 22

# a region map's cursor (menus.Menu): a free grid of cells, no wrap, left / right first; it takes 5 frames a cell and
# goes on while the arrow is held, so a normal arrow press (held 10 frames) moves it 2 cells and a short one
# (hold:right:2) a single cell (R/S/E and FRLG alike)
MAP_CURSOR = menus.Menu(cols=None, stride=2, fine="hold:{}:2")


class RegionMapMixin:
    # region maps -------------------------------------------------------------------------------
    def event_flag(self, n):
        """An event flag of the save (SaveBlock1's flags)."""
        return bool(self.bus.u8(self.sb1() + self.lay["flags"] + (n >> 3)) >> (n & 7) & 1)

    # event legendaries (`./g event`, legends.EVENTS) ---------------------------------------------
    # key -> (key item, the flags the ferry checks, a flag that ends the event): what the distribution (and the usual
    # Action Replay code) leaves in the save. The ferry offers the island when the item is in the bag AND the flag is
    # set (pret scripts). R/S (LilycoveCity_Harbor): FLAG_SYS_GAME_CLEAR, FLAG_SYS_HAS_EON_TICKET 0x853, and not
    # FLAG_ENCOUNTERED_LATIAS_OR_LATIOS 0xCE (met once: the ferry never goes again). Emerald (LilycoveCity_Harbor):
    # FLAG_SYS_GAME_CLEAR, FLAG_ENABLE_SHIP_SOUTHERN_ISLAND 0x8B3 / _BIRTH_ISLAND 0x8D5 / _FARAWAY_ISLAND 0x8D6 /
    # _NAVEL_ROCK 0x8E0. FireRed / LeafGreen (VermilionCity, the Seagallop): the Rainbow Pass (VAR_MAP_SCENE_ONE_ISLAND_
    # POKEMON_CENTER_1F >= 5), FLAG_ENABLE_SHIP_NAVEL_ROCK 0x84A / _BIRTH_ISLAND 0x84B. Items: EON TICKET 275,
    # MYSTICTICKET 370, AURORATICKET 371, OLD SEA MAP 376 (Key Items pocket).
    EVENTS = {"rs": {"eon": (275, (0x853,), 0xCE)},
              "emerald": {"eon": (275, (0x8B3,), None), "aurora": (371, (0x8D5,), None),
                          "oldmap": (376, (0x8D6,), None), "mystic": (370, (0x8E0,), None)},
              "frlg": {"mystic": (370, (0x84A,), None), "aurora": (371, (0x84B,), None)}}

    def _event(self, key):
        import legends
        fam = legends.family(self.name)   # ('' for a hack: no event there)
        return self.EVENTS.get(fam, {}).get(key) if fam == games.GAMES[self.name].get("game3") else None

    def _key_slot(self, item):
        """The Key Items pocket's slot holding this item (0: the first free one), None when there is none."""
        off, slots = self.lay["pockets"][1]
        raw = self.bus.bytes(self.sb1() + off, ITEM_SLOT.size * slots)
        return next((k for k in range(slots) if ITEM_SLOT.get(raw, "itemId", ITEM_SLOT.size * k) == item), None)

    def _poke(self, addr, data):
        """Write bytes in the emulator's memory (an event unlock only)."""
        start, view = self.emu._region(addr)
        view[addr - start:addr - start + len(data)] = list(data)

    def field_locked(self):
        """A script, a scene or a field menu holds the player (Emerald / FRLG sLockFieldControls and
        sGlobalScriptContextStatus, R/S sScriptContext2Enabled and sScriptContext1Status: 2 = no script)."""
        rs = self.lay.get("static")
        lock = self.bus.u8(self.s("sScriptContext2Enabled" if rs else "sLockFieldControls"))
        status = self.bus.u8(self.s("sScriptContext1Status" if rs else "sGlobalScriptContextStatus"))
        return bool(lock) or status != 2

    def event_state(self, key):
        """True when the event's item is in the bag and its flags are set (or, R/S, its Pokémon already met: the
        ferry never goes again), False when not, None when not read (no game loaded, not an event of this game)."""
        ev = self._event(key)
        if ev is None or not self.ready():
            return None
        item, flags, done = ev
        if done is not None and self.event_flag(done):
            return True
        return self._key_slot(item) is not None and all(self.event_flag(f) for f in flags)

    def event_unlock(self, key):
        """Write the event's key item (Key Items pocket, quantity 1 under the save's key; not twice) and its flags, as
        the distribution did. "" once written, else why not (French)."""
        ev = self._event(key)
        if ev is None:
            return "pas un événement de ce jeu"
        if self.ready() and self.in_battle():
            return "en plein combat : finis-le d'abord"
        if not self.ready() or self.callback2() != self.s("CB2_OVERWORLD") & ~1:
            return "aucune partie sur la carte (écran titre, intro ou un autre écran ouvert) : reviens sur la carte"
        if self.field_locked():
            return "un dialogue, une scène ou un menu est en cours : finis-le ou ferme-le d'abord"
        item, flags, _ = ev
        slot = self._key_slot(item)
        if slot is None:
            slot = self._key_slot(0)
            if slot is None:
                return "la poche OBJETS RARES est pleine"
            key = self.bus.u32(self.sb2() + self.lay["key"]) & 0xFFFF if self.lay["key"] is not None else 0
            self._poke(self.sb1() + self.lay["pockets"][1][0] + ITEM_SLOT.size * slot,
                       item.to_bytes(2, "little") + (1 ^ key).to_bytes(2, "little"))
        for f in flags:
            a = self.sb1() + self.lay["flags"] + (f >> 3)
            self._poke(a, bytes([self.bus.u8(a) | 1 << (f & 7)]))
        return ""

    @staticmethod
    def map_keys(dx, dy):
        """The presses that move a region map's cursor by (dx, dy) cells: the cursor takes 5 frames a cell and goes on
        while the arrow is held, so a normal arrow press (held 10 frames) moves it 2 cells and a short one
        (hold:right:2) a single cell (R/S/E and FRLG alike): MAP_CURSOR's plan, as a press sequence."""
        return menus.seq(menus.plan(MAP_CURSOR, (0, 0), (dx, dy)))

    MAP_KEYS = ("flèches : press \"right\" = 2 cases (l'appui normal tient la flèche), press \"hold:right:2\" = 1 case "
                "(pareil pour left / up / down)")

    def hoenn_layout(self):
        """R/S/E: the ROM address of the region map's section layout (28 x 15 section ids, row by row; the cursor's
        cell is cursorPosX - 1, cursorPosY - 2), found before gRegionMapEntries {x, y, width, height, name} by the
        cells of the 16 towns (sections 0..15); 0 when not found."""
        if hasattr(self, "_hoenn_layout"):
            return self._hoenn_layout
        self._hoenn_layout, rom = 0, self.rom_bytes()
        try:
            ent = self.s("gRegionMapEntries") - 0x08000000
        except KeyError:
            ent = 0
        if 0x3000 < ent < len(rom) - 0x100:
            cells = [rom[ent + 8 * k] + 28 * rom[ent + 8 * k + 1] for k in range(16)]
            for o in range(ent - 420, ent - 0x3000, -1) if max(cells) < 420 else ():
                if all(rom[o + c] == k for k, c in enumerate(cells)):
                    self._hoenn_layout = 0x08000000 + o
                    break
        return self._hoenn_layout

    def hoenn_map(self):
        """R/S/E: the region map on screen (the Fly map, the PokéNav's map, a wall map), None when there is none.
        struct RegionMap (REGION_MAP; Emerald sRegionMap, R/S gRegionMap point at the one in use, and keep pointing at
        it once closed): mapSecId, mapSecType (0 nothing: no name shown, 1 a route or a place, 2 a town visited: one
        can fly there, 3 a town not visited, 4 the Battle Frontier once reached), mapSecName (the name, its place moved
        between R/S and Emerald), cursorSprite, cursorPosX / Y (1..28, 2..16), their zoomed copies, the player's icon
        cell, zoomed. On screen = its cursor sprite is in use where the struct says (16 x 16 at 8 * pos + 4; zoomed:
        32 x 32 fixed at (0x30, 0x40)) with the cursor's own data (data[1] = 2, data[3] = 1), outside the field."""
        if self.lay.get("badge1") == 0x820:
            return None
        rs = bool(self.lay.get("static"))
        try:
            p, sprites = self.bus.u32(self.s("gRegionMap" if rs else "sRegionMap")), self.s("gSprites")
            cb, field = self.callback2(), self.s("CB2_OVERWORLD") & ~1
            fly = cb == self.s("CB2_FlyRegionMap" if rs else "CB2_FlyMap") & ~1
        except KeyError:
            return None
        if cb == field or not 0x02000000 <= p < 0x0203FF00:
            return None
        region_map = REGION_MAP["rs" if rs else "emerald"]
        m = region_map.read(self.bus.bytes(p, region_map.size))
        zoom, sp = m["zoomed"], m["cursorSprite"]
        if zoom > 1 or not sprites <= sp < sprites + 64 * SPRITE.size or (sp - sprites) % SPRITE.size:
            return None
        cx, cy = (m["zoomedCursorPosX"], m["zoomedCursorPosY"]) if zoom else (m["cursorPosX"], m["cursorPosY"])
        if not (1 <= cx <= 28 and 2 <= cy <= 16):
            return None
        cursor = SPRITE.read(self.bus.bytes(sp, SPRITE.size))
        if not cursor["flags"] & 1 or cursor["data"][1] != 2 or cursor["data"][3] != 1:   # (inUse, the cursor's data)
            return None
        sx, sy = cursor["x"], cursor["y"]
        if (sx, sy) != (0x30, 0x40) if zoom else abs(sx - 8 * cx - 4) > 8 or abs(sy - 8 * cy - 4) > 8:
            return None
        mapsec, kind = m["mapSecId"], m["mapSecType"]
        name = decode(m["mapSecName"]).strip() if kind else ""
        return {"fly": fly, "zoom": bool(zoom), "x": cx - 1, "y": cy - 2, "name": name, "mapsec": mapsec, "type": kind,
                "player": (m["playerIconSpritePosX"] - 1, m["playerIconSpritePosY"] - 2)}

    def hoenn_fly_places(self):
        """R/S/E: the places of the Fly map: [(section, name, visited, [(x, y) cells])]: the 16 towns (sections 0..15,
        their flags FLAG_VISITED_LITTLEROOT_TOWN.. = the first badge's flag + 8 + section), in Emerald the Battle
        Frontier (section 0x3A, FLAG_LANDMARK_BATTLE_FRONTIER 0x8A8)."""
        lay = self.hoenn_layout()
        if not lay:
            return []
        grid = self.mem(lay, 420)
        secs = [(k, self.lay["badge1"] + 8 + k) for k in range(16)]
        if not self.lay.get("static"):
            secs.append((0x3A, 0x8A8))
        out = []
        for sec, flag in secs:
            cells = [(i % 28, i // 28) for i in range(420) if grid[i] == sec]
            if cells:
                out.append((sec, self.mapsec_name(sec) or "?", self.event_flag(flag), cells))
        return out

    def frlg_sections(self):
        """FRLG: the ROM address of the region maps' section grids (FRLG_SECTION_GRIDS: a map section id per cell,
        FRLG_MAPSEC_FIRST to FRLG_MAPSEC_NONE), the ROM's only run of that many such bytes; 0 when not found."""
        if not hasattr(self, "_frlg_sections"):
            ids = re.escape(bytes([FRLG_MAPSEC_FIRST])) + b"-" + re.escape(bytes([FRLG_MAPSEC_NONE]))
            m = re.search(b"[" + ids + b"]{%d}" % FRLG_SECTION_GRIDS, self.rom_bytes())
            self._frlg_sections = GBA_ROM + m.start() if m else 0
        return self._frlg_sections

    def frlg_dungeon(self, sec):
        """FRLG: (name, text) of a dungeon's preview on the Town Map (the ROM table of {section u32, name pointer,
        text pointer}, 12 bytes an entry, that starts with Viridian Forest and Mt. Moon); ("", "") when it has
        none."""
        if not hasattr(self, "_frlg_dungeons"):
            rom, self._frlg_dungeons = self.rom_bytes(), {}
            first_two = re.compile(rb"""
                \x7e\x00\x00\x00  .{8}   # MAPSEC_VIRIDIAN_FOREST (u32), then its name and text pointers
                \x7f\x00\x00\x00  .{8}   # MAPSEC_MT_MOON (u32), the same
                """, re.S | re.X)
            m = first_two.search(rom)
            o = m.start() if m else len(rom)
            while o + 12 <= len(rom):
                k, name, text = (int.from_bytes(rom[o + d:o + d + 4], "little") for d in (0, 4, 8))
                if not FRLG_MAPSEC_FIRST <= k <= FRLG_MAPSEC_NONE or not self.rom_text(name):
                    break
                p = text - GBA_ROM
                self._frlg_dungeons[k] = (self.rom_text(name), decode(rom[p:p + 300]) if 0 < p < len(rom) else "")
                o += 12
        return self._frlg_dungeons.get(sec, ("", ""))

    FRLG_REGIONS = {"F": ("KANTO", "ILES SEVII 1-3", "ILES SEVII 4-5", "ILES SEVII 6-7"),
                    "E": ("KANTO", "SEVII ISLANDS 1-3", "SEVII ISLANDS 4-5", "SEVII ISLANDS 6-7")}

    def frlg_map(self):
        """FRLG: the region map on screen (the Town Map item, a wall map, the Fly map), None when there is none (the
        game clears its pointers on closing). sMapCursor: x s16 +0, y s16 +2 (0..21, 0..14), selectedMapsec u16
        +0x14, its type u16 +0x16 (0 nothing, 1 a route, 2 visited: one can fly there, 3 not visited), the dungeon
        layer's type +0x18 (2 / 3); the pointers around it: sRegionMap 0x10 before (mapName[19] +0, dungeonName[19]
        +0x13, type +0x4796 (2 Fly), permissions +0x4797 (the switch button, the dungeon preview, the opening
        animation, Fly), selectedRegion +0x479B, playersRegion +0x479C), sSwitchMapMenu 0xC before (the maps to choose
        from, opened by the map's switch button: currentSelection +0x1CCA, maxSelection +0x1CCC: 1 with
        FLAG_SYS_SEVII_MAP_123 0x845, 3 with FLAG_SYS_SEVII_MAP_4567 0x846), sPlayerIcon 4 after (x, y s16), sFlyMap
        0x18 after, sDungeonMapPreview 8 before (set while a visited dungeon's picture and text are shown: A on
        it, on the Town Map). The names stay from the last place: read only under a type."""
        if self.lay.get("badge1") != 0x820:
            return None
        try:
            mc = self.s("sMapCursor")
        except KeyError:
            return None
        rm, sw, prev, c, icon = (self.bus.u32(mc + d) for d in (-0x10, -0xC, -8, 0, 4))
        if not (0x02000000 <= rm < 0x0203B800 and 0x02000000 <= c < 0x0203FF00):
            return None
        x, y, region = self.bus.s16(c), self.bus.s16(c + 2), self.bus.u8(rm + 0x479B)
        if not (0 <= x < 22 and 0 <= y < 15 and region < 4):
            return None
        kind, dungeon = self.bus.u16(c + 0x16), self.bus.u16(c + 0x18)
        perms, grids = self.bus.bytes(rm + 0x4797, 4), self.frlg_sections()
        return {"fly": self.bus.u8(rm + 0x4796) == 2, "x": x, "y": y, "mapsec": self.bus.u16(c + 0x14), "type": kind,
                "name": decode(self.bus.bytes(rm, 19)).strip() if kind else "", "dungeon": dungeon,
                "mapsec2": self.mem(grids + 660 * region + 330 + 22 * y + x, 1)[0] if grids else 0,   # (dungeon layer)
                "dungeon_name": decode(self.bus.bytes(rm + 0x13, 19)).strip() if dungeon else "",
                "region": region, "home": self.bus.u8(rm + 0x479C), "switch": bool(perms[0]), "preview": bool(perms[1]),
                "switching": sw if 0x02000000 <= sw < 0x0203E000 else 0, "previewing": 0x02000000 <= prev < 0x02040000,
                # (sRegionMapGpuRegs, 0xC after: set during the Town Map's opening / closing animation)
                "moving": self.bus.u32(mc + 0xC) != 0,
                "player": (self.bus.s16(icon), self.bus.s16(icon + 2)) if 0x02000000 <= icon < 0x02040000 else None}

    def frlg_fly_places(self, region=None):
        """FRLG: the places of the Fly map shown (the region selected): [(section, name, visited, [(x, y) cells])]: the
        towns 0x58..0x62 (Pallet Town.. Saffron City, the Indigo Plateau 0x61: FLAG_WORLD_MAP_PALLET_TOWN 0x890 +
        their rank), the Pokémon Centers of Route 4 (0x63, flag 0x8A2) and Route 10 (0x64, 0x8A3), the Sevii Islands
        0x8F..0x95 (One.. Five, Seven, Six: 0x89B + their rank)."""
        grids, m = self.frlg_sections(), self.frlg_map()
        if region is None:
            region = m["region"] if m else 0
        if not grids:
            return []
        grid = self.mem(grids + 660 * region, 330)
        secs = ([(0x58 + k, 0x890 + k) for k in range(11)] + [(0x63, 0x8A2), (0x64, 0x8A3)]
                + [(0x8F + k, 0x89B + k) for k in range(7)])
        out = []
        for sec, flag in secs:
            cells = [(i % 22, i // 22) for i in range(330) if grid[i] == sec]
            if cells:
                out.append((sec, self.mapsec_name(sec) or "?", self.event_flag(flag), cells))
        return out

    # Fly (the `fly <place>` command) -------------------------------------------------------------
    FLY_MOVE = 19   # (Fly's move number)

    def fly_region(self):
        """FRLG: the region map that holds the player's map section (0 Kanto, 1..3 the Sevii maps: the Fly map shows that
        one only), found in the section grids (both layers); 0 when not found."""
        grids = self.frlg_sections()
        if not grids or not self.ready():
            return 0
        sec, data = self.bus.u8(self.s("gMapHeader") + MAP_HEADER.offset("regionMapSectionId")), self.mem(grids, 2640)
        return next((k for k in range(4) if sec in data[660 * k:660 * k + 660]), 0)

    def fly_places(self):
        """The Fly map's places for the player now: [(section, name, visited, [(x, y) cells])] (FRLG: the map open, else
        the player's region)."""
        if self.lay.get("badge1") != 0x820:
            return self.hoenn_fly_places()
        m = self.frlg_map()
        return self.frlg_fly_places(m["region"] if m else self.fly_region())

    @staticmethod
    def place_key(s):
        """A place's name to compare: lower case, without accents, spaces nor punctuation."""
        return "".join(c for c in unicodedata.normalize("NFKD", s.lower()) if c.isalnum())

    def place_names(self, sec):
        """A section's names an agent may type: the ROM's own and the other language's (an English ROM: its French
        build's, "fr_names"; a French ROM: the English game whose "fr_names" it is), when that ROM file is here."""
        names = [self.mapsec_name(sec) or ""]
        g = games.GAMES[self.name]
        other = g.get("fr_names") or next((n for n, o in games.GAMES.items() if o.get("fr_names") == self.name
                                           and o.get("game3") == g.get("game3")), None)
        key = ("other", sec)
        if other and key not in self._map_name_cache:
            try:
                self._map_name_cache[key] = fr_rom_mapsec(other, sec) if games.rom_path(other).exists() else None
            except Exception:   # noqa: BLE001  (no such ROM file: the ROM's own names only)
                self._map_name_cache[key] = None
        names.append(self._map_name_cache.get(key) or "")
        return [n for n in names if n]

    def fly_match(self, want):
        """(the Fly map's places whose name is `want`, else those whose name contains it; all the places)."""
        places, k = self.fly_places(), self.place_key(want)
        if not k:
            return [], places
        keys = {p[0]: [self.place_key(n) for n in self.place_names(p[0])] for p in places}
        exact = [p for p in places if k in keys[p[0]]]
        return exact or [p for p in places if any(k in n for n in keys[p[0]])], places

    def fly_region_name(self):
        """FRLG: the name of the region map the player is on (KANTO, ILES SEVII 1-3...); "" elsewhere."""
        if self.lay.get("badge1") != 0x820:
            return ""
        m = self.frlg_map()
        return self.FRLG_REGIONS.get(self.lang, self.FRLG_REGIONS["E"])[m["region"] if m else self.fly_region()]

    def fly_elsewhere(self, want):
        """FRLG: the name of a Fly place called `want` on another region map than the player's, else ""."""
        k, here = self.place_key(want), self.fly_region_name()
        if not k or not here:
            return ""
        regions = self.FRLG_REGIONS.get(self.lang, self.FRLG_REGIONS["E"])
        for region in range(4):
            if regions[region] == here:
                continue
            for sec, name, _, _ in self.frlg_fly_places(region):
                if any(k in self.place_key(n) for n in self.place_names(sec)):
                    return f"{name} ({regions[region]})"
        return ""

    def fly_refusals(self):
        """Emerald / FRLG: the party menu's refusals of a field move, from the ROM: {"here": gText_CantUseHere (entry 13
        of sActionStringTable, its 27 text pointers found by their shape: entries 0 and 15 the same text "Choose a
        POKéMON." at two addresses, a single empty one, Emerald's 20th / FRLG's 21st), "badge": gText_CantUseUntilNewBadge
        (the first sentence with "BADGE" near that table's texts)}; {} for Ruby / Sapphire (their texts are printed: the
        game is asked) or when not found."""
        if hasattr(self, "_fly_refusals"):
            return self._fly_refusals
        out = self._fly_refusals = {}
        rom = self.rom_bytes()
        if self.lay.get("static") or len(rom) < 0x1000:
            return out
        empty_at = 21 if self.lay.get("badge1") == 0x820 else 20
        u = np.frombuffer(rom[:len(rom) // 4 * 4], "<u4").astype(np.int64)
        n = len(u) - 30
        cand = u[0:n] != u[15:15 + n]
        for k in range(27):
            cand &= (u[k:k + n] >> 24) == 8
        for c in np.flatnonzero(cand).tolist():
            ptrs = [int(u[c + k]) - 0x08000000 for k in range(27)]
            if any(not 0 <= p < len(rom) for p in ptrs) or [k for k in range(27) if rom[ptrs[k]] == 0xFF] != [empty_at]:
                continue
            first = decode(rom[ptrs[0]:ptrs[0] + 60])
            if not first or first != decode(rom[ptrs[15]:ptrs[15] + 60]):
                continue
            out["here"] = " ".join(decode(rom[ptrs[13]:ptrs[13] + 80]).split())
            texts = [p for k, p in enumerate(ptrs) if k != empty_at]
            lo, hi = min(texts) - 0x1000, max(texts) + 0x1000
            # the word BADGE after a space or a line break, in the Gen 3 charset
            badge = re.compile(b"[" + re.escape(encode(" ") + bytes([CHAR_NEWLINE])) + b"]" + re.escape(encode("BADGE")))
            for m in badge.finditer(rom[lo:hi]):
                s = rom.rfind(bytes([EOS]), lo, lo + m.start()) + 1   # (the sentence's start: after the previous EOS)
                text = decode(rom[s:rom.index(bytes([EOS]), s)])
                if text.rstrip().endswith((".", "!")):
                    out["badge"] = " ".join(text.split())
                    break
            break
        return out

    def map_screen(self):
        """A region map on screen: {"menu": the `menu:` line, "lines": the `screen:` lines (the Fly map's places)},
        None when there is none."""
        frlg = self.lay.get("badge1") == 0x820
        m = None if self.in_battle() else self.frlg_map() if frlg else self.hoenn_map()
        if not m or self.screen_black():
            return None
        x, y, keys = m["x"], m["y"], self.MAP_KEYS
        here = m["name"] or "— (rien)"
        if frlg and m["dungeon_name"]:
            here += f" + {m['dungeon_name']}" + (
                " (pas encore visité)" if m["dungeon"] != 2 else
                " (press \"a\" : son image et son texte)" if m["preview"] and self.frlg_dungeon(m["mapsec2"])[0] else "")
        buttons = ""
        if frlg:   # (the map's own buttons, at its right edge: the cursor goes on them)
            regions = self.FRLG_REGIONS.get(self.lang, self.FRLG_REGIONS["E"])
            region = regions[m["region"]]
            if m["previewing"]:   # (a dungeon's picture and text over the map)
                name, text = self.frlg_dungeon(m["mapsec2"])
                return {"menu": f"region_map_preview ({name or m['dungeon_name'] or '?'} : l'image du lieu et son texte ; "
                                f"\"b\" : retour à la carte)",
                        "lines": ["  " + ln.strip() for ln in text.split("\n") if ln.strip()]}
            if m["switching"]:   # (the maps to choose from, drawn small one under the other)
                k = self.bus.u8(m["switching"] + 0x1CCA)
                n = max(self.bus.u8(m["switching"] + 0x1CCC), k) + 1
                if n <= 4:
                    return {"menu": f"region_map_switch (cursor {k + 1}/{n} = {regions[k]} ; {' / '.join(regions[:n])} ; "
                                    f"up / down : choisir, \"a\" : afficher cette carte, \"b\" : annuler)", "lines": []}
            if m["moving"]:   # (the Town Map unfolds or folds: no key is read meanwhile)
                return {"menu": "region_map (la carte s'ouvre ou se ferme : attends, press \"wait60\")", "lines": []}
            if (x, y) == (21, 13):
                here = "le bouton ANNULER (press \"a\" : fermer)"
            elif (x, y) == (21, 11) and m["switch"]:
                here = "le bouton de changement de carte (press \"a\" : choisir une autre carte)"
            buttons = f" ; carte {region}" + (" ; bouton changer de carte en (21,11)" if m["switch"] else "")
        if not m["fly"]:
            you = "" if not m["player"] or m["player"] == (x, y) else f" ; toi : case ({m['player'][0]},{m['player'][1]})"
            if frlg and m["region"] != m["home"]:
                you = " ; toi : sur une autre carte"
            what = {2: ", déjà visité", 3: ", pas encore visité", 4: ", déjà visité"}.get(m["type"], "")
            if not frlg and m["zoom"]:
                return {"menu": f"region_map (vue rapprochée ; cursor ({x},{y}) = {here}{what}{you} ; chaque flèche "
                                f"déplace la carte d'une case sous le curseur, \"a\" : vue d'ensemble, \"b\" : retour)",
                        "lines": []}
            size = "x 0..21, y 0..14" if frlg else "x 0..27, y 0..14"
            close = "\"b\" : fermer" if frlg else "\"a\" : vue rapprochée (PokéNav seulement), \"b\" : fermer"
            return {"menu": f"region_map (cursor ({x},{y}) = {here}{what}{you}{buttons} ; cases {size} ; {keys} ; "
                            f"{close})", "lines": []}
        lines, can, cannot = [], 0, []
        for sec, name, visited, cells in self.frlg_fly_places(m["region"]) if frlg else self.hoenn_fly_places():
            tx, ty = min(cells, key=lambda c: (abs(c[0] - x) + abs(c[1] - y), c))
            if not visited:
                cannot.append(name)
                continue
            can += 1
            if (x, y) in cells:
                lines.append(f"» {name} ({x},{y}) : le curseur y est, press \"a\"")
            else:
                lines.append(f"  {name} ({tx},{ty}) : press \"{self.map_keys(tx - x, ty - y)} a\"")
        if cannot:
            lines.append("  (pas encore visités, vol impossible : " + ", ".join(cannot) + ")")
        what = (" : vol possible, press \"a\"" if m["type"] in (2, 4) else
                " : pas encore visité, vol impossible" if m["type"] == 3 else
                "" if here.startswith("le bouton") else " : pas une destination")
        return {"menu": f"fly_map (cursor ({x},{y}) = {here}{what}{buttons} ; {can} destinations sous screen: avec les "
                        f"touches depuis le curseur ; {keys} ; \"b\" : annuler)", "lines": lines}

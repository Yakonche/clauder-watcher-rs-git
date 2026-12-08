"""Gen 3 reader, the world: map names (ROM and French), the map's blocks and behaviours, its objects and
the whole map for the minimap / `./g map` (full_map), the walking grid."""
import re

import games
import mapart
import numpy as np

from ram3_base import (FACING, ITEM_BALL_GFX, THING_GFX, THING_NAMES, GFX_VARS, GFX_VAR_AT, FACE_MOVEMENTS,
                       BERRY_TREE_MOVEMENT, BERRY_TREES_AT, BERRY_STAGES, TRAINERBATTLE, TRAINER_FLAGS_START,
                       MAP_OFFSET, ROOM_WORDS, fr_title, BEHAVIOUR_MARKS, ACRO_RAILS, decode, _rom, fr_rom_mapsec)
from ram3_layouts import (BACKUP_MAP_LAYOUT, BERRY_TREE, MAP_CONNECTION, MAP_CONNECTIONS, MAP_EVENTS, MAP_HEADER,
                          MAP_LAYOUT, OBJECT_EVENT, OBJECT_EVENT_TEMPLATE, TILESET, WARP_EVENT)


class WorldMixin:
    # world -----------------------------------------------------------------------------------
    def mapsec_name(self, mapsec):
        """Region-map section name from the ROM (capitals, in the game's language), None if unreadable."""
        if mapsec in self._map_name_cache:
            return self._map_name_cache[mapsec]
        fr = None
        try:
            if games.GAMES[self.name]["game3"] in ("emerald", "rs"):
                ptr = self.bus.u32(self.s("gRegionMapEntries") + 8 * mapsec + 4)
            elif mapsec >= 0x58:  # FRLG: sMapNames[mapsec - KANTO_MAPSEC_START]
                ptr = self.bus.u32(self.s("sMapNames") + 4 * (mapsec - 0x58))
            else:
                ptr = 0
            if 0x08000000 <= ptr < 0x0A000000:
                fr = decode(self.bus.bytes(ptr, 40)).replace("\n", " ").strip() or None
        except (KeyError, ValueError):
            fr = None
        self._map_name_cache[mapsec] = fr
        return fr

    def map_groups(self):
        """gMapGroups; a romhack may move it (Ultra Violet): then the table that points to the first group."""
        if not hasattr(self, "_groups"):
            import struct
            self._groups = self.s("gMapGroups")
            if not 0x08000000 <= self.bus.u32(self._groups) < 0x0A000000:
                rom = _rom(self.name)
                try:
                    first = struct.pack("<I", self.s("gMapGroup_TownsAndRoutes"))
                except KeyError:
                    first = None
                at = rom.find(first) if first else -1
                while at >= 0 and at % 4:
                    at = rom.find(first, at + 1)
                if at >= 0:
                    self._groups = 0x08000000 + at
        return self._groups

    def mapsec_fr(self, mapsec):
        """Region-map section name in French: the ROM's own for a French game, else the French build's (an English
        ROM: the same section ids in its French version, "fr_names", read from that ROM file if present)."""
        src = games.GAMES[self.name].get("fr_names")
        if not src or not games.rom_path(src).exists():
            return self.mapsec_name(mapsec) if self.lang == "F" else None
        key = ("fr", mapsec)
        if key not in self._map_name_cache:
            self._map_name_cache[key] = fr_rom_mapsec(src, mapsec)
        return self._map_name_cache[key]

    def map_name(self):
        """French region-map name (ROM) when readable, else the pret map constant."""
        key, _, _ = self.position()
        en = self.maps.get(key, f"map {key}")
        fr = self.mapsec_name(self.bus.u8(self.s("gMapHeader") + MAP_HEADER.offset("regionMapSectionId")))
        return f"{fr} ({en})" if fr and fr.lower() != en.lower() else en

    def map_name_at(self, key):
        """map_name for any map (group, number), not the player's: its header's region-map section, found through
        gMapGroups in the ROM."""
        en = self.maps.get(key, f"map {key[0]}:{key[1]}")
        try:
            gptr = self.bus.u32(self.map_groups() + 4 * key[0])
            hdr = self.bus.u32(gptr + 4 * key[1]) if 0x08000000 <= gptr < 0x0A000000 else 0
        except (KeyError, ValueError):
            return en
        if not 0x08000000 <= hdr < 0x0A000000:
            return en
        fr = self.mapsec_name(self.bus.u8(hdr + MAP_HEADER.offset("regionMapSectionId")))
        return f"{fr} ({en})" if fr and fr.lower() != en.lower() else en

    def fr_map(self, key):
        """Map (group, number) in French, for exits and passages: the town's region-map name from the ROM, then
        the room part of the pret name in French ('Rustboro City Pokemon Center 1F' -> 'Mérouville Centre Pokémon 1F')."""
        if key in self._fr_maps:
            return self._fr_maps[key]
        en = self.maps.get(key, f"map {key}")
        name = en
        try:
            groups = self.map_groups()
            gptr = self.bus.u32(groups + 4 * key[0])
            hdr = self.bus.u32(gptr + 4 * key[1]) if 0x08000000 <= gptr < 0x0A000000 else 0
            fr = (self.mapsec_fr(self.bus.u8(hdr + MAP_HEADER.offset("regionMapSectionId")))
                  if 0x08000000 <= hdr < 0x0A000000 else None)
        except (KeyError, ValueError):
            fr = None
        if fr:
            # the room part: what follows the longest other map name that starts the English one
            town = max((m for m in self.maps.values() if en.startswith(m + " ")), key=len, default="")
            rest = en[len(town):].strip() if town else ""
            if not town:  # caves, woods...: keep a floor like 1F / B2F
                m = re.search(r"\s(B?\d+F|\d+ ?R)$", en)
                rest = m.group(1) if m else ""
            for a, b in ROOM_WORDS:
                rest = re.sub(rf"\b{a}\b", b, rest)
            rest = re.sub(r"\b(\w+)s (?:House|Maison)\b", r"Maison de \1", rest)  # "House" is already "Maison"
            rest = re.sub(r"\b(B?\d+) F\b", r"\1F", rest)  # pret's "2 F" -> 2F
            name = (fr_title(fr) + " " + rest).strip()
        self._fr_maps[key] = name
        return name

    def backup_map(self):
        """Address of the runtime map {s32 width, s32 height, u16 *map} (gBackupMapLayout / VMap).
        The English address is tried first; the French FireRed moves IWRAM variables, so otherwise it
        is found by its content: the current layout's size + the 7-tile margins, and a pointer to EWRAM.
        Emerald's Battle Pyramid floor: its layout is one 8 x 8 square, the floor 4 x 4 of them drawn at random
        (GenerateBattlePyramidFloorLayout: the runtime map 4 times the layout's size): that size too."""
        layout = self.bus.u32(self.s("gMapHeader") + MAP_HEADER.offset("mapLayout"))
        if not 0x08000000 <= layout < 0x0A000000:
            return None
        ml = MAP_LAYOUT.read(self.bus.bytes(layout, MAP_LAYOUT.size))
        lw, lh = ml["width"], ml["height"]
        wants = {(lw + 15, lh + 14), (4 * lw + 15, 4 * lh + 14)}
        want = (lw + 15, lh + 14)
        at = BACKUP_MAP_LAYOUT.offset

        def ok(a):   # (a candidate's fields one by one: it may sit at IWRAM's very end)
            return ((self.bus.u32(a + at("width")), self.bus.u32(a + at("height"))) in wants
                    and 0x02000000 <= self.bus.u32(a + at("map")) < 0x02040000)

        cached = getattr(self, "_backup_map", None)
        if cached and ok(cached):
            return cached
        candidates = []
        try:
            candidates.append(self.s(self.lay["backup_map"]))
        except KeyError:
            pass
        iwram = self.bus.bytes(0x03000000, 0x8000)
        for size in sorted(wants, key=lambda s: s != want):
            needle = size[0].to_bytes(4, "little") + size[1].to_bytes(4, "little")
            i = iwram.find(needle)
            while i >= 0:
                candidates.append(0x03000000 + i)
                i = iwram.find(needle, i + 4)
        for a in candidates:
            if ok(a):
                self._backup_map = a
                return a
        return None

    def behaviours(self, layout):
        """metatile id -> behaviour, from the layout's two tilesets (MapLayout's primaryTileset, secondaryTileset;
        struct Tileset's metatileAttributes, moved in FRLG). Attributes are u16 (Emerald, behaviour = low byte) or u32
        (FRLG, low 9 bits); the primary tileset holds the first 512 (Emerald) / 640 (FRLG) ids."""
        frlg = games.GAMES[self.name]["game3"] == "frlg"
        primary_n, size, mask = (640, 4, 0x1FF) if frlg else (512, 2, 0xFF)
        attr_at = TILESET["frlg" if frlg else "emerald"].offset("metatileAttributes")
        cache = self.__dict__.setdefault("_attrs", {})
        tables = []
        ml = MAP_LAYOUT.read(self.bus.bytes(layout, MAP_LAYOUT.size))
        for tileset, count in ((ml["primaryTileset"], primary_n), (ml["secondaryTileset"], 1024 - primary_n)):
            if tileset not in cache:
                cache[tileset] = b""
                attrs = self.bus.u32(tileset + attr_at) if 0x08000000 <= tileset < 0x0A000000 else 0
                if 0x08000000 <= attrs < 0x0A000000:
                    cache[tileset] = self.bus.bytes(attrs, count * size)
            tables.append(cache[tileset])

        def get(metatile):
            table, i = (tables[0], metatile) if metatile < primary_n else (tables[1], metatile - primary_n)
            raw = table[i * size:(i + 1) * size]
            return int.from_bytes(raw, "little") & mask if len(raw) == size else 0
        return get

    def behaviour_at(self, x, y):
        """The metatile behaviour of the map's tile (x, y) (None when not known)."""
        bl = self.backup_map()
        layout = self.bus.u32(self.s("gMapHeader") + MAP_HEADER.offset("mapLayout"))
        if bl is None or not 0x08000000 <= layout < 0x0A000000:
            return None
        bl = BACKUP_MAP_LAYOUT.read(self.bus.bytes(bl, BACKUP_MAP_LAYOUT.size))
        try:
            v = self.bus.u16(bl["map"] + 2 * ((y + MAP_OFFSET) * bl["width"] + x + MAP_OFFSET))
            return self.behaviours(layout)(v & 0x3FF)
        except (ValueError, IndexError):
            return None

    def object_kind(self, gfx):
        """'item' (an item ball), 'thing' (a boulder, a Cut tree, a doll...) or 'person' for an object's graphics id; ids
        240-255 are the one a var holds (the rival, the Battle Frontier's people: GetObjectEventGraphicsInfo)."""
        fam = games.GAMES[self.name]["game3"]
        if gfx >= GFX_VARS:
            gfx = self.bus.u16(self.sb1() + GFX_VAR_AT[fam] + 2 * (0x10 + gfx - GFX_VARS))
        if gfx == ITEM_BALL_GFX[fam]:
            return "item"
        return "thing" if gfx in THING_GFX[fam] else "person"

    def thing_name(self, gfx):
        """A thing object's name fields (games.thing) for its graphics id; {} when unnamed."""
        fam = games.GAMES[self.name]["game3"]
        if gfx >= GFX_VARS:
            gfx = self.bus.u16(self.sb1() + GFX_VAR_AT[fam] + 2 * (0x10 + gfx - GFX_VARS))
        return games.thing(THING_NAMES[fam].get(gfx))

    def berry_tree(self, tree):
        """The berry tree number `tree` (BERRY_TREES_AT): {"berry": the berry's name (as the bag gives it, "" for
        none), "state": "empty" (soft soil: a berry can be planted) / "growing" / "ripe", "stage": planted / sprouted /
        taller / flowering (growing), "water": its stage not watered yet (growing), "hours": hours to the next
        stage (growing; berries: until they fall), "count": berries it gives (ripe)}; None outside R/S/E."""
        at = BERRY_TREES_AT.get(games.GAMES[self.name]["game3"])
        if at is None or not 0 < tree < 128:
            return None
        b = BERRY_TREE.read(self.bus.bytes(self.sb1() + at + BERRY_TREE.size * tree, BERRY_TREE.size))
        berry, stage, minutes = b["berry"], b["stage"] & 0x7F, b["minutesUntilNextStage"]
        name = self.local(self.items[132 + berry]) if 0 < berry <= 43 and 132 + berry < len(self.items) else ""
        if not berry or stage in (0, 0x7F) or stage > 5:
            return {"berry": "", "state": "empty"}
        if stage == 5:
            return {"berry": name, "state": "ripe", "count": b["berryYield"], "hours": round(minutes / 60, 1)}
        return {"berry": name, "state": "growing", "stage": BERRY_STAGES[stage],
                "water": not b["watered"] >> (3 + stage) & 1, "hours": round(minutes / 60, 1)}

    def trainer(self, script):
        """An object's script (ROM pointer) -> "new" (a trainer not beaten yet: it challenges the player on sight or
        when spoken to), "beaten", or None (not a trainer battle's script)."""
        if not 0x08000000 <= script < 0x0A000000 or self.bus.u8(script) != TRAINERBATTLE:
            return None
        f = TRAINER_FLAGS_START + self.bus.u16(script + 2)
        return "beaten" if self.bus.u8(self.sb1() + self.lay["flags"] + (f >> 3)) >> (f & 7) & 1 else "new"

    def full_map(self):
        """The whole current map (map coordinates): '#' blocked, '.' walkable, 'N' person/object,
        'D' warp. Collision bits of the runtime map, warps from the map's events, exits from its
        connections (MapConnection: direction u8, offset s32, mapGroup u8, mapNum u8)."""
        key, _, _ = self.position()
        bl = self.backup_map()
        header = MAP_HEADER.read(self.bus.bytes(self.s("gMapHeader"), MAP_HEADER.size))
        layout = header["mapLayout"]
        if key is None or bl is None or not 0x08000000 <= layout < 0x0A000000:
            return None
        bl, ml = (BACKUP_MAP_LAYOUT.read(self.bus.bytes(bl, BACKUP_MAP_LAYOUT.size)),
                  MAP_LAYOUT.read(self.bus.bytes(layout, MAP_LAYOUT.size)))
        w, ptr = bl["width"], bl["map"]
        # (the runtime map's size less its margins: the layout's, but 4 times it on a Battle Pyramid floor)
        lw, lh = w - 15, bl["height"] - 14
        pyramid = lw == 4 * ml["width"] and not games.GAMES[self.name]["game3"] == "frlg"
        data = self.bus.bytes(ptr, 2 * w * (lh + 14))
        behaviour = self.behaviours(layout)
        frlg = games.GAMES[self.name]["game3"] == "frlg"
        if not hasattr(self, "_art"):
            self._art = mapart.Gen3Art(self.bus, frlg)
        try:  # real colour of each metatile (minimap); the map works without it
            meta_rgb = self._art.colours(ml["primaryTileset"], ml["secondaryTileset"])
        except Exception:  # noqa: BLE001
            meta_rgb = np.zeros((1024, 3), np.uint8)
        names = mapart.FRLG if frlg else mapart.EMERALD
        label = mapart.Labels()
        rows, colours, kinds, falls, elev = [], np.zeros((lh, lw, 3), np.uint8), [], [], []
        slopes = []              # (Emerald / Ruby: muddy slopes)
        pyramid_exit = None
        rail_tiles = []          # (Emerald / Ruby: Acro Bike rails and bumpy slopes, (x, y, behaviour, block))
        long_grass = []          # (Emerald / Ruby 0x03: a bike cannot enter it, pret IsRunningDisallowedByMetatile)
        for y in range(lh):
            row, kind = [], []
            for x in range(lw):
                i = 2 * ((y + MAP_OFFSET) * w + x + MAP_OFFSET)
                v = int.from_bytes(data[i:i + 2], "little")
                elev.append(f"{v >> 12:x}")
                b = behaviour(v & 0x3FF)
                if b == 0x13:   # waterfall: '~' too; climbed with Waterfall, slid down going south
                    falls.append((x, y))
                if pyramid and b == 0x0D:
                    # a Battle Pyramid floor's exit (the blue tile, MB_BATTLE_PYRAMID_WARP: no warp event, the
                    # floor has none): stepped on, the next floor
                    pyramid_exit = (x, y)
                colours[y, x] = meta_rgb[v & 0x3FF]
                kind.append(label(names.get(b) or mapart.guess(bool(v & 0x0C00), colours[y, x])))
                mark = BEHAVIOUR_MARKS.get(b)
                if mark in ("v", "^", "<", ">") or (mark == "~" and not v & 0x0C00):
                    row.append(mark)  # (ledges carry the collision bit; water with it is a rock or the edge: '#')
                    continue
                if not frlg and b in ACRO_RAILS:
                    # Acro Bike rails / bumpy slope: they collide (CheckAcroBikeCollision) unless that bike hops them
                    row.append("#")
                    rail_tiles.append((x, y, b, v))
                    continue
                row.append("#" if v & 0x0C00 else mark or ".")
                if not frlg and b == 0xD0 and not v & 0x0C00:
                    slopes.append((x, y))  # muddy slope: slides south (climbed only fast on the Mach Bike)
                if not frlg and b == 0x03 and not v & 0x0C00:
                    long_grass.append((x, y))
            rows.append(row)
            kinds.append(kind)
        # the rails hopped on the Acro Bike (free ones), and their behaviours (goto plans them on that bike)
        rails = [(x, y) for x, y, _, v in rail_tiles if not v & 0x0C00]
        acro = [(x, y, b) for x, y, b, v in rail_tiles if not v & 0x0C00]
        objs, me = self.s("gObjectEvents"), self.player_object()
        # gObjectEvents[16], each (struct ObjectEvent) with its address
        spawned = [(objs + OBJECT_EVENT.size * i, ob)
                   for i, ob in enumerate(OBJECT_EVENT.read_array(self.bus.bytes(objs, 16 * OBJECT_EVENT.size), 16))]
        # each 'N' as an object: its kind from its graphics id, its facing (the people's only): ObjectEvent
        # facingDirection (direction's low nibble) for one spawned (1 down, 2 up, 3 left, 4 right), a template's fixed
        # one from its movement type
        objects = []

        def templates(tp, n):   # (n struct ObjectEventTemplate at tp)
            return OBJECT_EVENT_TEMPLATE.read_array(self.bus.bytes(tp, OBJECT_EVENT_TEMPLATE.size * n), n)

        # (the map's object templates, by local id: a spawned object's script, for the trainers; not on a Battle
        # Pyramid floor, whose trainers are drawn at random)
        events = header["events"]
        ev = MAP_EVENTS.read(self.bus.bytes(events, MAP_EVENTS.size)) if 0x08000000 <= events < 0x0A000000 else None
        tps = []
        if not pyramid and ev and 0x08000000 <= ev["objectEvents"] < 0x0A000000:
            tps = templates(ev["objectEvents"], min(ev["objectEventCount"], 64))
        scripts = {t["localId"]: t["script"] for t in tps}

        def add(x, y, gfx, facing, movement=0, tree=0, script=0):
            kind = self.object_kind(gfx)
            berry = self.berry_tree(tree) if movement == BERRY_TREE_MOVEMENT else None
            if berry:
                objects.append({"x": x, "y": y, "kind": "berry", "facing": None, **berry})
                return
            o = {"x": x, "y": y, "kind": kind, "facing": facing if kind == "person" else None,
                 **(self.thing_name(gfx) if kind == "thing" else {})}
            fought = self.trainer(script) if kind == "person" else None
            if fought:
                o["trainer"] = fought
            objects.append(o)
        for o, ob in spawned:
            if o != me and ob["flags"] & 1:   # (active)
                x, y = ob["currentCoordsX"] - MAP_OFFSET, ob["currentCoordsY"] - MAP_OFFSET
                if 0 <= y < lh and 0 <= x < lw:
                    rows[y][x] = "N"
                    kinds[y][x] = label("personnage / objet")
                    here_map = (ob["mapGroup"], ob["mapNum"]) == key
                    add(x, y, ob["graphicsId"], FACING.get(ob["direction"] & 0xF), ob["movementType"],
                        ob["trainerRange_berryTreeId"], scripts.get(ob["localId"], 0) if here_map else 0)
        if pyramid:
            # a Battle Pyramid floor: its trainers and items are placed at random on each floor, in SaveBlock1's
            # copy of the object templates (+0xC70, 64 of them; the ROM's sit in the first square's corner)
            tp = self.sb1() + 0xC70
            here = {ob["localId"] for _, ob in spawned if ob["flags"] & 1}
            for t in templates(tp, 64):
                if not t["localId"]:
                    break
                x, y = t["x"], t["y"]
                if t["localId"] not in here and 0 <= y < lh and 0 <= x < lw:
                    rows[y][x] = "N"
                    kinds[y][x] = label("personnage / objet")
                    add(x, y, t["graphicsId"], FACE_MOVEMENTS.get(t["movementType"]))
        if not pyramid and ev:
            # the people and things not spawned now (only those near the camera are): the map's object templates
            # (kind 255: a clone) at their home tile, unless their flag is set (taken items, people gone with the
            # story)
            here = {ob["localId"] for _, ob in spawned if ob["flags"] & 1 and (ob["mapGroup"], ob["mapNum"]) == key}
            flags = self.sb1() + self.lay["flags"]
            for t in tps:   # (the same templates)
                x, y, flag = t["x"], t["y"], t["flagId"]
                if t["localId"] in here or t["kind"] == 255 or not (0 <= y < lh and 0 <= x < lw):
                    continue
                if 0 < flag < 0x4000 and self.bus.u8(flags + (flag >> 3)) >> (flag & 7) & 1:
                    continue
                rows[y][x] = "N"
                kinds[y][x] = label("personnage / objet")
                add(x, y, t["graphicsId"], FACE_MOVEMENTS.get(t["movementType"]), t["movementType"],
                    t["trainerRange_berryTreeId"], t["script"])
        warps = []
        if ev:
            for i in range(min(ev["warpCount"], 64)):
                e = WARP_EVENT.read(self.bus.bytes(ev["warps"] + WARP_EVENT.size * i, WARP_EVENT.size))
                x, y = e["x"], e["y"]
                dest = (e["mapGroup"], e["mapNum"])
                if not (0 <= y < lh and 0 <= x < lw):
                    continue
                # a warp on a blocked plain tile (behaviour 0: no door, stairs, ladder...) is never stepped into:
                # one left in the ROM (Battle Frontier East's (21, 45) under a flower bed), a door still shut
                # (Petalburg Gym's rooms: a wall until opened), a cave not there yet (Terra Cave); on a free one it
                # never fires (the game wants a warp behaviour: door, mat, stairs...): FR/LG's decoys beside an
                # exit mat, arrival spots (the Elite Four's rooms, Lavaridge Gym B1F)
                v = int.from_bytes(data[2 * ((y + MAP_OFFSET) * w + x + MAP_OFFSET):][:2], "little")
                if behaviour(v & 0x3FF) == 0:
                    continue
                rows[y][x] = "D"
                warps.append((x, y, "sortie (carte précédente)" if dest == (127, 127)
                              else self.fr_map(dest)))
                kinds[y][x] = label(f"passage → {warps[-1][2]}")
        if pyramid_exit:
            x, y = pyramid_exit
            rows[y][x] = "D"
            warps.append((x, y, "sortie de l'étage (case bleue : l'étage suivant)"))
            kinds[y][x] = label(f"passage → {warps[-1][2]}")
        exits = {}
        conns = header["connections"]
        if 0x08000000 <= conns < 0x0A000000:
            mc = MAP_CONNECTIONS.read(self.bus.bytes(conns, MAP_CONNECTIONS.size))
            for i in range(min(mc["count"], 8)):
                c = MAP_CONNECTION.read(self.bus.bytes(mc["connections"] + MAP_CONNECTION.size * i,
                                                       MAP_CONNECTION.size))
                side = {1: "sud", 2: "nord", 3: "ouest", 4: "est"}.get(c["direction"])
                if side:
                    exits[side] = self.fr_map((c["mapGroup"], c["mapNum"]))
        # elev: each tile's level (one hex digit), z: the player's current level (goto steps by them)
        return {"rows": ["".join(r) for r in rows], "warps": warps, "exits": exits, "falls": falls, "objects": objects,
                "rails": rails, "acro": acro, "slopes": slopes, "long_grass": long_grass,
                "colors": mapart.hex_rows(colours), "kinds": kinds, "labels": label.names,
                "elev": ["".join(elev[y * lw:(y + 1) * lw]) for y in range(lh)], "z": self.elevation()[0],
                "player_icon": self.player_icon()}

    def walk_grid(self):
        """9x10 tiles around the player (row 4, column 4): '@' player, '.' walkable, '#' blocked,
        'N' other object (NPC, item ball...). Collision bits of the runtime map (backup layout)."""
        key, px, py = self.position()
        if key is None:
            return None
        bl = self.backup_map()
        if bl is None:
            return None
        bl = BACKUP_MAP_LAYOUT.read(self.bus.bytes(bl, BACKUP_MAP_LAYOUT.size))
        w, h, ptr = bl["width"], bl["height"], bl["map"]
        try:
            data = self.bus.bytes(ptr, 2 * w * h)
        except ValueError:
            return None
        # beyond the map's own edges there is only the border (black void indoors): blocked, unless the
        # map has connections (routes and towns continue into the next map)
        header = MAP_HEADER.read(self.bus.bytes(self.s("gMapHeader"), MAP_HEADER.size))
        layout, connections = header["mapLayout"], header["connections"]
        lw, lh = (w - 15, h - 14) if 0x08000000 <= layout < 0x0A000000 else (w, h)   # (the Pyramid: see backup_map)
        try:   # water: told by its behaviour ('~', as on the whole map; with the collision bit '#')
            behaviour = self.behaviours(layout) if 0x08000000 <= layout < 0x0A000000 else None
        except Exception:  # noqa: BLE001
            behaviour = None
        # a tile at another level than the player's beside a free tile of the player's level ('#': a platform's or
        # a bridge's side, a ledge above the water seen from the water: the game blocks that step); from the water,
        # land at level 3 is the bank (ashore). Tiles reached by stairs (level 0) stay '.'
        z, surf = self.elevation()[0], self.surfing()
        rails = games.GAMES[self.name]["game3"] != "frlg"   # (Acro Bike rails: '#', as on the map)

        def other_level(x, y, m):
            if not z or m in (0, 15, z) or (surf and m == 3):
                return False
            for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if 0 <= nx < w and 0 <= ny < h:
                    v = int.from_bytes(data[2 * (ny * w + nx):2 * (ny * w + nx) + 2], "little")
                    if v >> 12 in (z, 15) and not v & 0x0C00:   # (a bridge's 15: stood on at the player's level)
                        return True
            return False
        grid = []
        for r in range(9):
            row = ""
            for c in range(10):
                mx, my = px + c - 4, py + r - 4
                x, y = mx + MAP_OFFSET, my + MAP_OFFSET
                if not (0 <= x < w and 0 <= y < h) or (not connections and not (0 <= mx < lw and 0 <= my < lh)):
                    row += "#"
                    continue
                block = int.from_bytes(data[2 * (y * w + x):2 * (y * w + x) + 2], "little")
                b = behaviour(block & 0x3FF) if behaviour else None
                if behaviour and BEHAVIOUR_MARKS.get(b) == "~" and not block & 0x0C00:
                    row += "~"
                    continue
                if behaviour and rails and b in ACRO_RAILS:
                    row += "#"
                    continue
                row += "#" if block & 0x0C00 or other_level(x, y, block >> 12) else "."
            grid.append(list(row))
        objs = self.s("gObjectEvents")
        me = self.player_object()
        for i, ob in enumerate(OBJECT_EVENT.read_array(self.bus.bytes(objs, 16 * OBJECT_EVENT.size), 16)):
            if objs + OBJECT_EVENT.size * i == me or not ob["flags"] & 1:
                continue
            ox, oy = ob["currentCoordsX"] - MAP_OFFSET, ob["currentCoordsY"] - MAP_OFFSET
            r, c = oy - py + 4, ox - px + 4
            if 0 <= r < 9 and 0 <= c < 10:
                grid[r][c] = "N"
        grid[4][4] = "@"
        return ["".join(r) for r in grid]

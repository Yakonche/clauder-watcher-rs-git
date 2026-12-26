"""Gen4Reader's field part (ram4.py): the field system, the characters and objects, the map and its
terrain, the warps, the player's head and the minimap."""
import struct
import time

import numpy as np

import ds_ground
import ds_photo
import games
import rom4
from ds_common import RAM0, RAM_LEN
from ds_layouts import APRICORN_TREE, BERRY_PATCH, LAND_DATA_MANAGER, LOADED_MAP, MAP_TYPE_MASK
from ds_map import ds_full_map, ds_player_icon, DS_PLAYERS, matrix_exits


class Gen4Field:
    """Gen4Reader's field system, map, terrain, warps and minimap (see ram4.Gen4Reader)."""

    # --- the field system -----------------------------------------------------------------------------------
    def field_ok(self, f):
        if not self.is_ptr(f):
            return False
        m = self.u32(f + self.F_MAN)
        return self.is_ptr(m) and self.u32(m + self.M_BACK) == f and 0 < self.u32(m + self.M_MAX) <= 256 \
            and self.is_ptr(self.u32(m + self.M_OBJS)) and self.is_ptr(self.u32(f + self.F_SAVE))

    def field(self):
        """Address of the field system, None when the game is not on the map (title, intro)."""
        if self.field_at and self.field_ok(self.field_at):
            return self.field_at
        self.field_at = None
        if time.time() - self.field_looked < 0.5:  # (the whole memory: not at every look)
            return None
        self.field_looked = time.time()
        w = self.ram().view("<u4")
        v = w.astype(np.int64)
        idx = np.flatnonzero((v >= RAM0) & (v < RAM0 + RAM_LEN - self.M_BACK - 4) & (v % 4 == 0))
        back = w[(v[idx] - RAM0 + self.M_BACK) // 4].astype(np.int64)
        for layout in self.layouts:
            self.F_LAND, self.F_MAN, self.F_RUNNING, self.F_LOC, self.F_MATRIX = layout
            for i in idx[back == RAM0 + 4 * idx - self.F_MAN].tolist():
                f = RAM0 + 4 * i - self.F_MAN
                if self.field_ok(f):
                    self.field_at = f
                    return f
        return None

    def busy(self):
        """A script or a scene runs (a dialogue, a character walking in): the player does not move. (Not a
        signboard's window: the player walks on and it closes.)"""
        f = self.field()
        return bool(f and self.u32(f + self.F_TASK)) and self.signpost() is None and not self.sunk()

    def sunk(self):
        """The player stands stuck in the Great Marsh's deep mud: a scene for the field system, but he gets out by
        himself, by turning from one way to another 7 times (play4.wade; one way held never does it). Its task's work
        (+0xC): 2, then the turns made."""
        f = self.field()
        task = self.u32(f + self.F_TASK) if f else 0
        env = self.u32(task + 0xC) if self.is_ptr(task) else 0
        if not self.is_ptr(env) or self.u32(env) != 2 or self.u32(env + 4) > 16:
            return False
        p = self.player()
        t = self.tile(self.land(), p[2], p[3]) if p else None
        return t is not None and self.KINDS.get(t & 0xFF) in (":", "%")

    # Diamond / Pearl / Platinum's signboards (a town's, a route's arrow, an info board): their window shows while
    # the player faces them, no key wanted; a step away (or A) closes it. Meanwhile the field's task runs a script:
    # its ScriptManager (magic 0x3643F; the task's +0xC) has its context at +0x38 (mode byte +1: 2 = waiting, the
    # script pointer +8) and the message's buffers at +0x44 / +0x48. A signboard's script shows the window (commands
    # 0x38 type, 0x39) then waits on it: 0x3B var (u16, just before the script pointer), or 0x3A msg (u8) var (a
    # "Trainer Tips" board: its title shows, A scrolls its text, the whole text already in the buffers; walking
    # away closes it too, before or after A). Seen in the French Diamond (Eterna Forest) and Platinum (Route 204); HeartGold / SoulSilver's
    # signs are read with A (their own script commands: not looked at).
    SCRIPT_MAGIC = 0x3643F

    def signpost(self):
        """The text of the signboard shown now ("" when unknown), None when no signboard waits."""
        if self.family == "hgss":
            return None
        f = self.field()
        task = self.u32(f + self.F_TASK) if f else 0
        env = self.u32(task + 0xC) if self.is_ptr(task) else 0
        if not self.is_ptr(env) or self.u32(env) != self.SCRIPT_MAGIC:
            return None
        ctx, mem = self.u32(env + 0x38), self.ram()
        if not self.is_ptr(ctx) or int(mem[ctx - RAM0 + 1]) != 2:
            return None
        o = self.u32(ctx + 8) - RAM0
        if not 8 <= o < RAM_LEN - 2:
            return None

        def cmd(a):
            return int(mem[a]) | int(mem[a + 1]) << 8
        if cmd(o - 4) != 0x3B and cmd(o - 5) != 0x3A:
            return None
        for k in (0x44, 0x48):
            s = self.buf_text(self.u32(env + k) - RAM0)
            if s:
                return s
        return ""

    def sign_note(self, text):
        """What `state` / `text` say of a signboard shown now."""
        shown = " / ".join(line.strip() for line in text.replace("\f", "\n").split("\n") if line.strip())
        return (f"panneau : \"{shown}\" (un panneau, affiché tant que tu es face à lui : rien à presser, walk / goto "
                f"continuent et le ferment)" if shown else
                "panneau (affiché tant que tu es face à lui, texte sur l'image : rien à presser, walk / goto continuent)")

    def on_map(self):
        """The player walks the map now (not in a battle, a menu or another screen)."""
        f = self.field()
        return bool(f and self.u32(f + self.F_RUNNING) and self.player())

    def objects(self):
        """The map's characters: (local id, sprite, x, z, direction); the player has the id 255."""
        f = self.field()
        if not f:
            return []
        m = self.u32(f + self.F_MAN)
        objs, n, out = self.u32(m + self.M_OBJS), min(self.u32(m + self.M_MAX), 128), []
        mem, lay = self.ram(), self.map_object
        for k in range(n):
            o = objs + self.OBJ * k - RAM0
            if o < 0 or o + self.OBJ > RAM_LEN:
                break
            if lay.get(mem, "status", o) & 1:
                ob = lay.read(mem, o)
                out.append((ob["local_id"], ob["graphics_id"], ob["x"], ob["z"], ob["facing_dir"]))
        return out

    def people(self, objs):
        """The tiles of the characters in the way: HeartGold / SoulSilver's walking Pokémon (id 253, behind the
        player) is not one (the player walks into it and they swap places)."""
        return {(o[2], o[3]) for o in objs if o[0] != 255 and not (o[0] == 253 and self.family == "hgss")}

    # the map objects that are no character, by their sprite (MapObject graphics_id), the same numbers in the five
    # games.
    # Found in the events files (the item balls carry the item scripts 7000+, the HM obstacles the common scripts
    # 10000 Cut, 10001 Rock Smash, 10002 Strength: Oreburgh Mine's rocks, Victory Road's boulders) and seen on the
    # pictures (Platinum: Route 204's balls, its Cut tree, its signs 93 / 94; Oreburgh's 182; Diamond: Twinleaf's town
    # sign 91 and mailboxes 92). Berry soil and Apricorn trees: their sprite follows their state (HeartGold Route
    # 29's Apricorn tree: 262 in the file, 266 in RAM): known by their script, 2800 (MapObject script, the same place
    # in the five games)
    ITEM_GFX = {87: "Poké Ball"}
    # (games.THINGS keys: the names and the window's drawings)
    THING_GFX = {84: "boulder", 85: "rock", 86: "cut"}
    THING_GFX_DPPT = {91: "sign", 92: "mailbox", 93: "sign", 94: "sign", 118: "snowball", 182: "decor"}
    BERRY_SCRIPT = 2800
    # Berry soil (D/P/Pt) and Apricorn trees (HG/SS, which have no berry soil: berries grow in the Berry Pots there)
    # are the objects with script 2800; their number is the object's first data word (MapObject data[0] = the events
    # file's object +0x0E): D/P/Pt patches 0..117 (sprite 100 in the events files, drawn by the patch's berry and
    # stage), HG/SS trees 0..30 (sprite 262 the bare tree, 263..269 while it bears its Apricorn).
    # - Patches: 128 BerryPatch (ds_layouts, 14 bytes) in the save's general block (SAVE4 "berry_patches"; French
    #   and English alike; a new game's patches all bear berries): its berry (1..64: item 148 + n), stage (0 none,
    #   1 planted, 2 sprouted, 3 taller, 4 flowering, 5 berries), minutes to the next stage (stage 5: until the
    #   berries fall; the plant then sprouts again, stage 2, its regrowth count one more), minutes into the hour (at
    #   60 the hourly moisture check), berries it gives (set when it ripens), moisture (0..100), yield points (5 a
    #   cycle, one less at each hourly check that finds the soil already dry: 3 points ripened into 3 Cheri Berries,
    #   0 into 2), mulch (1..4 = item 94 + n: Growth, Damp, Stable, Gooey), 1 on the loaded map (only those count
    #   their minutes). Picking clears the 14 bytes. Seen by writing them in Platinum's Floaroma Town (patches 0, 1)
    #   and letting the game run.
    # - The soil the game draws: moisture 0 dry (pale), 1..50 damp, 51..100 wet (dark). "water" = no longer wet: the
    #   yield is lost only while dry, but a damp soil dries within hours.
    # - Apricorn trees: an ApricornTree (4 bytes) each from the general block's SAVE4 "apricorn_trees" (HeartGold,
    #   SoulSilver, French and English): "hanging" is 1 while its Apricorn hangs there (0 once picked, until the next
    #   day; any other value: none, the game says so), "unpicked" 1 before picking (0 after; not read). The tree's
    #   colour is fixed: APRICORN_COLOURS[tree] (a table in arm9, the same 31 bytes in the four ROMs), 1..7 = item
    #   484 + n (Red, Yellow, Blue, Green, Pink, White, Black Apricorn; sprites 263..269 in that order).
    BERRY_STAGES = {1: "planted", 2: "sprouted", 3: "taller", 4: "flowering"}
    BERRY_WET = 51
    APRICORN_COLOURS = bytes.fromhex("07050204030404050705070403010307060405040207010404020306010206")
    # Trainers (full_map's "trainer": "new" / "beaten"): a person whose script (MapObject script) is a trainer's,
    # 3000 + n - 1, or 5000 + n - 1 for the second one of a double-battle pair (the same trainer n, so the same flag:
    # pokeplatinum Script_GetTrainerID; Route 204's Twins 3014 / 5014). Gym leaders, rivals and story battles have
    # their map's own scripts: no key. Beaten = the save's event flag 1360 + n, in the flag array that follows the
    # variables (SAVE4 "event_flags": PKHeX's EventFlag), the same in the five games, French and English.
    # Seen: Platinum Route 204, trainer 13 (script 3012) beaten: its flag cleared, talking to it starts the battle
    # (1372 cleared: no battle); Pearl the same; SoulSilver Route 37, Beauties 679 / 680 beaten (foes' HP written to
    # 0): flags 2039 and 2040 set. A Vs. Seeker / phone rematch leaves the flag set ("beaten", as wanted).
    TRAINER_SCRIPTS = ((3000, 4000), (5000, 6000))
    TRAINER_FLAG0 = 1360

    def trainer_state(self, script, g):
        """"new" / "beaten" for a person with this script (the general block at g), None when no trainer's."""
        for lo, hi in self.TRAINER_SCRIPTS:
            if lo <= script < hi:
                n = self.TRAINER_FLAG0 + script - lo + 1
                flags = g + self.save4.offset("event_flags")
                return "beaten" if int(self.ram()[flags + n // 8]) >> (n % 8) & 1 else "new"
        return None

    def berry_object(self, n, gfx, g):
        """The state of berry patch (D/P/Pt) or Apricorn tree (HG/SS) number n (its object's first data word; gfx its
        sprite) in the general block at g: full_map's berry fields {"berry": the fruit's name ("" none), "state":
        "empty" / "growing" / "ripe" / "picked", "stage", "water", "moisture" (0..100), "hours" (to the next stage,
        or until the berries fall), "count" (ripe), "mulch" (its name), "picked"}; None when not known."""
        mem = self.ram()
        if self.family == "hgss":
            colour = self.APRICORN_COLOURS[n] if 0 <= n < len(self.APRICORN_COLOURS) else gfx - 262
            if not 1 <= colour <= 7:
                return None
            name = self.name_of("items", 484 + colour, "")
            tree = g + self.save4.offset("apricorn_trees") + APRICORN_TREE.size * n
            if APRICORN_TREE.get(mem, "hanging", tree) == 1:
                return {"berry": name, "state": "ripe", "count": 1}
            return {"berry": name, "state": "picked", "picked": True}
        if not 0 <= n < 128:
            return None
        e = BERRY_PATCH.read(mem, g + self.save4.offset("berry_patches") + BERRY_PATCH.size * n)
        berry, stage, minutes, mulch = e["berry"], e["stage"], e["minutes"], e["mulch"]
        out = {"mulch": self.name_of("items", 94 + mulch, "")} if 1 <= mulch <= 4 else {}
        if not 1 <= berry <= 64 or not 1 <= stage <= 5:
            return {"berry": "", "state": "empty", **out}
        out = {"berry": self.name_of("items", 148 + berry, ""), "hours": round(minutes / 60, 1), **out}
        if stage == 5:
            return {**out, "state": "ripe", "count": e["yield"]}
        return {**out, "state": "growing", "stage": self.BERRY_STAGES[stage], "water": e["moisture"] < self.BERRY_WET,
                "moisture": e["moisture"]}

    def berry_what(self, b):
        """A berry object in French, for play4.map_view's "choses": "Baie Oran : 3 baies à cueillir (tombent dans
        ~11.5 h)", "Baie Ceriz en fleur, sol sec : à arroser (Chobidou), stade suivant dans ~2 h", "terreau meuble
        vide", "Noigrumier (Noigrume Ver) déjà cueilli aujourd'hui"."""
        what = f"Noigrumier ({b['berry']})" if self.family == "hgss" else b["berry"]
        return self.berry_state(b, what) + (f", {b['mulch']}" if b.get("mulch") else "")

    def berry_state(self, b, what):
        """berry_what's words for the berry object b's state (what: the plant's name), its mulch left out."""
        if b["state"] == "empty":
            return "terreau meuble vide (on peut y planter une baie)"
        if b["state"] == "picked":
            return f"{what} déjà cueilli aujourd'hui (repousse demain)"
        if b["state"] == "ripe" and self.family == "hgss":
            return f"{what} : un Noigrume à cueillir"
        if b["state"] == "ripe":
            return (f"{what} : {b['count']} baie{'s' if b['count'] > 1 else ''} à cueillir"
                    f" (tombent dans ~{b['hours']:g} h)")
        stage = {"planted": "plantée", "sprouted": "pousse", "taller": "grandit", "flowering": "en fleur"}
        soil = "sol sec" if not b["moisture"] else "sol humide" if b["water"] else "sol mouillé"
        return (f"{what} {stage[b['stage']]}, {soil}" + (" : à arroser (Chobidou)" if b["water"] else "")
                + f", stade suivant dans ~{b['hours']:g} h")

    def map_objects(self, detail=False):
        """The map's objects now, the player left out: [{"x", "y", "kind": "person" | "item" | "thing" | "berry",
        "facing": "up" | "down" | "left" | "right" | None}] (full_map's "objects"; facing: a person's only; a berry
        patch / Apricorn tree also has berry_object's fields). detail: also "what", a thing's or an item's French name
        (play4.map_view, which lists people, items and things only: there a berry object is a "thing" whose "what"
        says its state). HeartGold / SoulSilver's walking Pokémon (id 253) is the player's own: left out, as in
        `people`. A trainer (a person with a trainer's script) also has "trainer": "new" (not beaten yet: it
        battles when it sees the player or is spoken to) or "beaten" (trainer_state)."""
        f = self.field()
        if not f:
            return []
        m = self.u32(f + self.F_MAN)
        objs, n, out = self.u32(m + self.M_OBJS), min(self.u32(m + self.M_MAX), 128), []
        mem, lay = self.ram(), self.map_object
        things = self.THING_GFX if self.family == "hgss" else {**self.THING_GFX, **self.THING_GFX_DPPT}
        general = []   # (the save's general block, looked for once a call and only on a map with berries or trainers)
        for k in range(n):
            o = objs + self.OBJ * k - RAM0
            if o < 0 or o + self.OBJ > RAM_LEN:
                break
            ob = lay.read(mem, o)
            oid, gfx, way, x, z = ob["local_id"], ob["graphics_id"], ob["facing_dir"], ob["x"], ob["z"]
            if not ob["status"] & 1 or oid == 255 or (oid == 253 and self.family == "hgss"):
                continue
            if ob["script"] == self.BERRY_SCRIPT:
                if not general:
                    general.append(self.general())
                b = self.berry_object(ob["data"][0], gfx, general[0]) if general[0] is not None else None
                if b:
                    d = {"x": x, "y": z, "kind": "berry", "facing": None, **b}
                    out.append({**d, "kind": "thing", "what": self.berry_what(b)} if detail else d)
                    continue
            if gfx in self.ITEM_GFX:
                kind, what = "item", self.ITEM_GFX[gfx]
            elif gfx in things or ob["script"] == self.BERRY_SCRIPT:
                kind, what = "thing", None
            else:
                kind, what = "person", None
            d = {"x": x, "y": z, "kind": kind, "facing": self.DIRS[way] if kind == "person" and 0 <= way < 4 else None}
            if kind == "thing":   # (named: "what" / "what_en", "thing" the key; a berry patch not read: "baies")
                d.update(games.thing(things.get(gfx)) or ({"what": "baies"} if detail else {}))
            if detail and what:
                d["what"] = what
            script = ob["script"]
            if kind == "person" and 3000 <= script < 6000:
                if not general:
                    general.append(self.general())
                state = self.trainer_state(script, general[0]) if general[0] is not None else None
                if state:
                    d["trainer"] = state
            out.append(d)
        return out

    def map_id(self):
        f = self.field()
        loc = self.u32(f + self.F_LOC) if f else 0
        return self.u32(loc) if self.is_ptr(loc) else -1

    def headers(self):
        """Offset in RAM of the table of map headers (the game's own code, always there): 24 bytes per map, with
        the number of its events file (+0x10), which is nearly always the map's own number; the table is the
        place where 48 such numbers in a row count up from 0. One map comes before that place (three in HeartGold /
        SoulSilver): seen with Route 201 = map 342 in Platinum, and with the maps' matrix numbers in HeartGold."""
        if self.headers_at is None:
            self.headers_at = 0
            v = np.frombuffer(self.ram()[:0x200000].tobytes(), "<u2")
            n = 48
            ok = np.zeros(len(v) - 12 * n, np.int32)
            for i in range(n):
                ok += v[12 * i:12 * i + len(ok)] == i
            best = int(np.argmax(ok))
            if ok[best] >= n - 8:
                self.headers_at = 2 * best - self.H_EVENTS - self.H_SIZE * (3 if self.family == "hgss" else 1)
        return self.headers_at

    def place(self, map_id):
        """The name of the place a map belongs to ("" when unknown), from the ROM's own list of places."""
        at = self.headers()
        if not at or not isinstance(map_id, int) or not 0 <= map_id < 1024:
            return ""
        sec = self.map_header.get(self.ram(), "map_label", at + self.H_SIZE * map_id)
        v = self.names.get("places") or []
        return v[sec] if 0 < sec < len(v) and v[sec] else ""

    def seamless(self, before, after):
        """Zone `before` -> `after` is walked across with no door (a town and its route, the coordinates go on): both
        are on the overworld's matrix, number 0 (their headers' map_matrix: Diamond / Pearl / Platinum +2; HeartGold /
        SoulSilver +4, after the wild encounters' and area data's bytes and a u16 of bits (pret/pokeheartgold
        MapHeader.matrixId; Johto's and Kanto's towns and routes 0, a house, a Center, the Sprout Tower their own).
        A house's floors, Lake Verity, a cave have their own)."""
        at = self.headers()
        if not at or not all(isinstance(m, int) and 0 <= m < 1024 for m in (before, after)):
            return False
        mem = self.ram()
        return all(self.map_header.get(mem, "map_matrix", at + self.H_SIZE * m) == 0 for m in (before, after))

    def facing(self):
        p = self.player()
        return self.DIRS[p[4]] if p and 0 <= p[4] < 4 else "?"

    # --- the player's head (ds_player_icon) -----------------------------------------------------------------
    def player_icon(self):
        """Path of the PNG of the player's head now (ram4.ds_player_icon), None off the map."""
        return ds_player_icon(self)

    def player_sprite(self):
        """(sprite id, facing) of the player now (MapObject graphics_id, facing_dir), None off the map."""
        p = self.player()
        return (p[1], self.DIRS[p[4]]) if p and 0 <= p[4] < 4 else None

    def sprite_files(self):
        """(archive path, {sprite id: file}) of the overworld sprites (rom4.overworld), read once."""
        if not hasattr(self, "_sprite_files"):
            try:
                self._sprite_files = rom4.overworld(games.rom_path(self.name), self.family)
            except (OSError, ValueError, struct.error):
                self._sprite_files = (None, {})
        return self._sprite_files

    def sprite_frames(self, gfx):
        """The frames (RGBA arrays) of a sprite id, by their numbers; [] when unknown."""
        archive, table = self.sprite_files()
        return rom4.sprite(games.rom_path(self.name), archive, table[gfx])[1] if gfx in table else []

    def who(self, gfx):
        """Which character a sprite id draws (DS_PLAYERS' names), None when no player's. The walking ones are known;
        the others (bike, surf, fishing, contests, poses) by their textures' names: "hero" / "hiro" / "boy01" for
        the boy (and Platinum's pl_whelo), "heroine" / "hiroine" / "girl01" for the girl (pl_cycheroine,
        swimhero...; read once a sprite)."""
        (boy, walk_m), (girl, walk_f) = DS_PLAYERS[self.family]
        if gfx in (walk_m, walk_f):
            return boy if gfx == walk_m else girl
        named = self.__dict__.setdefault("_sprite_who", {})
        if gfx not in named:
            named[gfx] = None
            archive, table = self.sprite_files()
            try:
                name = rom4.sprite(games.rom_path(self.name), archive, table[gfx])[0] if gfx in table else ""
            except (OSError, ValueError, struct.error, IndexError):
                name = ""
            if any(w in name for w in ("heroine", "hiroine", "girl01")):
                named[gfx] = girl
            elif any(w in name for w in ("hero", "hiro", "whelo", "boy01")):
                named[gfx] = boy
        return named[gfx]

    # --- terrain --------------------------------------------------------------------------------------------
    def land(self):
        """(pieces, width of the map in pieces, offset x, offset z): `pieces` = {index in the map's matrix:
        32x32 attributes (u16: bit 15 = blocked, low byte = kind)} of the loaded pieces."""
        f = self.field()
        man = self.u32(f + self.F_LAND) if f else 0
        if not self.is_ptr(man):
            return {}, 1, 0, 0
        mem, pieces = self.ram(), {}
        tiles = LOADED_MAP.fields["terrain_attributes"]
        for p in LAND_DATA_MANAGER.get(mem, "loaded_maps", man - RAM0):
            o = p - RAM0
            if self.is_ptr(p) and LOADED_MAP.get(mem, "valid", o) == 1 and 0 <= LOADED_MAP.get(mem, "index", o) < 4096:
                at = o + tiles.offset
                pieces[LOADED_MAP.get(mem, "index", o)] = mem[at:at + tiles.size].view("<u2").reshape(32, 32)
        if self.F_MATRIX is not None:
            matrix = self.u32(f + self.F_MATRIX)
            width = int(mem[matrix - RAM0]) if self.is_ptr(matrix) else 1
            return pieces, max(1, min(width, 64)), 0, 0
        width, offx, offz = (LAND_DATA_MANAGER.get(mem, k, man - RAM0)
                             for k in ("map_matrix_width", "offset_x", "offset_z"))
        if not (0 <= offx < 4096 and 0 <= offz < 4096):
            offx = offz = 0
        return pieces, max(1, min(width, 64)), offx, offz

    # The terrain in the ROM: a file per piece, its first section 32x32 attributes, as loaded in memory (checked in
    # Platinum: a house, the League, the Spear Pillar). Its header: the sizes of its sections (terrain, objects, model,
    # heights); HeartGold / SoulSilver: then the sounds (u16 0x1234, their size), before the terrain.
    LANDS = {"pt": "fielddata/land_data/land_data.narc", "dp": "fielddata/land_data/land_data_release.narc",
             "hgss": "a/0/6/5"}

    def rom_land(self):
        """land() from the ROM, the pieces around the player. For the window's map in a battle (or a full screen
        menu): the game unloads the map meanwhile, its characters and their places stay."""
        m, at, p = self.map_id(), self.headers(), self.player()
        if not p or not at or not isinstance(m, int) or not 0 <= m < 1024:
            return {}, 1, 0, 0
        f = self.matrix_file(self.map_header.get(self.ram(), "map_matrix", at + self.H_SIZE * m))
        if f is None:
            return {}, 1, 0, 0
        width, height, maps, heights, name = f[:5]
        lands = 5 + name + 2 * width * height * bool(maps) + width * height * bool(heights)
        pieces, i0, j0 = {}, (p[2] - 16) // 32, (p[3] - 16) // 32   # (the four nearest, as the game loads them)
        for j in range(max(0, j0), min(height, j0 + 2)):
            for i in range(max(0, i0), min(width, i0 + 2)):
                k = j * width + i
                piece = self.rom_piece(int.from_bytes(f[lands + 2 * k:lands + 2 * k + 2], "little"))
                if piece is not None:
                    pieces[k] = piece
        return pieces, width, 0, 0

    def rom_piece(self, n):
        """The 32x32 attributes of the ROM's terrain file n, None when there is none; kept once read."""
        kept = self.__dict__.setdefault("_rom_pieces", {})
        if n not in kept:
            try:
                d = rom4.Rom(games.rom_path(self.name)).part(self.LANDS[self.family], n)
                at = 16
                if self.family == "hgss":
                    at += 4 + int.from_bytes(d[18:20], "little")
                ok = len(d) >= at + 2048 and int.from_bytes(d[:4], "little") == 2048
                kept[n] = np.frombuffer(d, "<u2", 1024, at).reshape(32, 32) if ok else None
            except (OSError, ValueError, struct.error):
                kept[n] = None
        return kept[n]

    def tile(self, land, x, z):
        """Attributes of the tile (x, z), None when its piece of map is not loaded."""
        pieces, width, offx, offz = land
        x, z = x - offx, z - offz
        if x < 0 or z < 0 or x // 32 >= width:
            return None
        piece = pieces.get((z // 32) * width + x // 32)
        return None if piece is None else int(piece[z % 32, x % 32])

    # --- the warp events (which door / stairs tiles lead somewhere) -------------------------------------------------
    # A door or stairs tile only works where the map's events file has a warp: the game looks the warp up at the tile
    # (or, walking into a blocked door or an edge from the tile before it, at that tile), and nothing happens where
    # there is none. Seen in Platinum: the Global Terminal's 3x3 pads have their warp in the middle only (a step onto
    # another pad tile: nothing), a 2-tile exit mat with one warp (down from the other tile: blocked), Canalave Gym's
    # lifts (stairs tiles, no warp). The ROM's events files: the warps (12 bytes: x, z, map, warp) after the bg events
    # (20 bytes) and the objects (32), then the coordinate triggers (16 bytes: script, x, z, width, height): a script
    # may warp from those, their tiles are kept.
    EVENTS = {"pt": "fielddata/eventdata/zone_event.narc", "dp": "fielddata/eventdata/zone_event_release.narc",
              "hgss": "a/0/3/2"}
    STEPS = {"right": (1, 0), "left": (-1, 0), "up": (0, -1), "down": (0, 1)}

    def warp_tiles(self):
        """({warp tile: the map it leads to}, trigger tiles) of the current map; on the overworld (matrix 0, see
        `seamless`) of all its maps (they share its coordinates: the loaded pieces show the next towns' and routes'
        doors). None when not known (then every door tile is kept). (A building's maps can share a matrix too, each
        with its own warps: Hearthome's look-alike rooms; there only the current map's count.)"""
        m, at = self.map_id(), self.headers()
        if not at or not isinstance(m, int) or not 0 <= m < 1024:
            return None
        mem, head = self.ram(), self.map_header

        def u16(n, field):   # (a field of map n's header)
            return head.get(mem, field, at + self.H_SIZE * n)
        mx = u16(m, "map_matrix")
        ev_field = "events_archive" if "events_archive" in head.fields else "events_bank"   # (HG/SS: its bank)
        if getattr(self, "_warp_tiles", (None,))[0] == (mx, m if mx else None):
            return self._warp_tiles[1]
        try:
            if getattr(self, "_events", None) is None:
                rom = rom4.Rom(games.rom_path(self.name))
                self._events = rom4.narc(rom.file(self.EVENTS[self.family]) or b"")
        except (OSError, ValueError):
            self._events = []
        events, warps, triggers = self._events, {}, set()
        if not events:
            return None
        for n in range(1024):   # (the table ends where the headers stop naming an events file)
            ev = u16(n, ev_field) if at + self.H_SIZE * (n + 1) <= RAM_LEN else 0xFFFF
            if ev >= len(events):
                break
            if u16(n, "map_matrix") != mx or (mx and n != m):
                continue
            f = events[ev]
            try:
                o = 4 + 20 * int.from_bytes(f[0:4], "little")
                o += 4 + 32 * int.from_bytes(f[o:o + 4], "little")
                count = int.from_bytes(f[o:o + 4], "little")
                # (a warp: x, z, the map it leads to, its warp there)
                warps.update({struct.unpack_from("<HH", f, o + 4 + 12 * i):
                              struct.unpack_from("<H", f, o + 8 + 12 * i)[0] for i in range(min(count, 256))})
                o += 4 + 12 * count
                for i in range(min(int.from_bytes(f[o:o + 4], "little"), 256) if o + 4 <= len(f) else 0):
                    _, x, z, w, h = struct.unpack_from("<5H", f, o + 4 + 16 * i)
                    triggers |= {(x + a, z + b) for a in range(min(w, 64)) for b in range(min(h, 64))}
            except struct.error:
                continue
        self._warp_tiles = ((mx, m if mx else None), (warps, triggers))
        return self._warp_tiles[1]

    def door_used(self, t, x, z, doors):
        """A door / stairs tile (attributes t) leads somewhere: a warp on it, on the tile it is walked onto from
        (its way), or, for a blocked one (walked into), beside it; or a coordinate trigger on it."""
        warps, triggers = doors
        if (x, z) in warps or (x, z) in triggers:
            return True
        way = self.STEPS.get(self.DOOR_WAY.get(t & 0xFF))
        if way and (x - way[0], z - way[1]) in warps:
            return True
        return bool(t >> 15) and any((x + a, z + b) in warps for a, b in self.STEPS.values())

    def door_dest(self, t, x, z, doors):
        """The map a door / stairs tile leads to, by the warp `door_used` finds for it; None: none (a trigger's)."""
        warps = doors[0]
        if (x, z) in warps:
            return warps[(x, z)]
        way = self.STEPS.get(self.DOOR_WAY.get(t & 0xFF))
        if way and (x - way[0], z - way[1]) in warps:
            return warps[(x - way[0], z - way[1])]
        near = [(x + a, z + b) for a, b in self.STEPS.values() if (x + a, z + b) in warps] if t >> 15 else []
        return warps[near[0]] if near else None

    def cell(self, land, x, z, doors=None):
        """One character for a tile: # blocked, . free, " tall grass, a marsh's , mud : deep mud % deep mud with grass, ~ water, D door or stairs, <>^v ledge (the
        way it is jumped), ? not loaded. doors (`warp_tiles`): a door tile no warp uses is no door."""
        t = self.tile(land, x, z)
        if t is None:
            return "?"
        kind = self.KINDS.get(t & 0xFF)
        if kind == "D" and doors and not self.door_used(t, x, z, doors):
            return "#" if t >> 15 else "."
        if kind in ("~", "D"):  # (a house's door is a blocked tile: it is entered by walking into it)
            return kind
        if kind and kind in "<>^v":   # (a ledge has the collision bit too: walked into its way, it is jumped)
            return kind
        if t >> 15:
            return "#"
        return kind or "."

    def walk_grid(self, land=None):
        """({(x, z): character} of every loaded tile, the characters' tiles, (x, z) of the player, {(x, z):
        direction} of the doors that are entered one way only). land: self.land()'s when not given."""
        land = land or self.land()
        pieces, width, offx, offz = land
        grid, ways, doors = {}, {}, self.warp_tiles()
        for index, piece in pieces.items():
            bx, bz = (index % width) * 32 + offx, (index // width) * 32 + offz
            self.walk_piece(land, piece, bx, bz, doors, grid, ways)
        objs = self.objects()
        me = next(((o[2], o[3]) for o in objs if o[0] == 255), None)
        return grid, self.people(objs), me, ways

    def walk_piece(self, land, piece, bx, bz, doors, grid, ways):
        """walk_grid's work on one loaded piece (its first tile at bx, bz): its tiles into grid, its one-way doors
        into ways."""
        for dz in range(32):
            for dx in range(32):
                c = grid[(bx + dx, bz + dz)] = self.cell(land, bx + dx, bz + dz, doors)
                way = self.DOOR_WAY.get(int(piece[dz, dx]) & 0xFF)
                if way and c == "D":
                    ways[(bx + dx, bz + dz)] = way

    def grid(self, rx=7, rz=5):
        """The tiles around the player, one line per row (north first)."""
        p = self.player()
        if not p:
            return None
        land = self.land()
        if not land[0]:
            return None
        npcs, doors = self.people(self.objects()), self.warp_tiles()
        rows = []
        for z in range(p[3] - rz, p[3] + rz + 1):
            rows.append("".join("@" if (x, z) == (p[2], p[3]) else "N" if (x, z) in npcs
                                else self.cell(land, x, z, doors) for x in range(p[2] - rx, p[2] + rx + 1)))
        return rows

    # --- the window's minimap -------------------------------------------------------------------------------------
    MATRICES = {"pt": "fielddata/mapmatrix/map_matrix.narc", "dp": "fielddata/mapmatrix/map_matrix.narc",
                "hgss": "a/0/4/1"}

    def zone_space(self, m):
        """"outside" / "building" / "cave" (ram4.DS_SPACES) of a map, by its header's map type."""
        at = self.headers()
        if not at or not isinstance(m, int) or not 0 <= m < 1024:
            return "outside"
        b = self.map_header.get(self.ram(), "map_type", at + self.H_SIZE * m)
        return {3: "cave", 4: "building"}.get(b & MAP_TYPE_MASK[self.family], "outside")

    def matrix_file(self, mx):
        """The ROM's matrix mx (see matrix_maps), None when there is none."""
        if not hasattr(self, "_matrices"):
            try:
                self._matrices = rom4.narc(rom4.Rom(games.rom_path(self.name)).file(self.MATRICES[self.family]) or b"")
            except (OSError, ValueError):
                self._matrices = []
        f = self._matrices[mx] if 0 <= mx < len(self._matrices) else b""
        return f if len(f) >= 5 else None

    def matrix_maps(self, mx):
        """(width, height, the map of each piece) of the ROM's matrix mx; None when it names no map per piece (a
        building's). A matrix: u8 width, u8 height, u8 has maps, u8 has heights, u8 length of its name, the name,
        then u16 maps (checked: Platinum's Route 204 and HeartGold's Route 29 at the player's piece)."""
        f = self.matrix_file(mx)
        if f is None or not f[2] or not f[0] * f[1] or 5 + f[4] + 2 * f[0] * f[1] > len(f):
            return None
        return f[0], f[1], struct.unpack_from(f"<{f[0] * f[1]}H", f, 5 + f[4])

    def exits(self, m, x, z):
        """{"nord" / "sud" / "ouest" / "est": place} beside the player's place on the overworld (matrix 0, see
        `seamless`); {} elsewhere (rooms and caves are left by their doors)."""
        at = self.headers()
        if not at or not isinstance(m, int) or not 0 <= m < 1024:
            return {}
        if self.map_header.get(self.ram(), "map_matrix", at + self.H_SIZE * m):
            return {}
        key = (m, x // 32, z // 32)
        if getattr(self, "_exits", (None,))[0] != key:
            got = self.matrix_maps(0)
            start = (z // 32) * got[0] + x // 32 if got else -1
            self._exits = (key, matrix_exits(got[0], got[1], got[2], start, lambda n: self.place(n) if n else "")
                           if got and 0 <= start < len(got[2]) and 0 <= x // 32 < got[0] else {})
        return self._exits[1]

    def full_map(self):
        """The window's minimap (ram4.ds_full_map): walk_grid's tiles, where each door leads (the place of the map
        its warp names), the map's objects, the places beside it on the overworld. In a battle too (`rom_land`). None
        off the map."""
        land = self.land()
        if not land[0]:
            land = self.rom_land()
        grid, _, me, _ = self.walk_grid(land)
        if not grid or me is None:
            return None
        m, doors = self.map_id(), self.warp_tiles()
        grid = self.no_filler(grid, m, land)

        def dest(x, z):
            t = self.tile(land, x, z)
            d = self.door_dest(t, x, z, doors) if doors and t is not None else None
            if d is None:
                return "scène du jeu" if doors and (x, z) in doors[1] else "lieu inconnu"
            # (HeartGold's 0xFFF: back to the map the player came from, seen on a Goldenrod house's mat)
            return self.place(d) or ("sortie (carte précédente)" if d >= 0xFFF else f"carte {d}")
        objects = self.map_objects()
        return ds_full_map(self, m, grid, me, objects, dest, self.exits(m, *me), self.zone_space(m),
                           self.photo(m, me, objects, grid))

    def no_filler(self, grid, m, land):
        """grid without the overworld's filler pieces: the cells of matrix 0 that name no map (0) are loaded like
        the others, all blocked tiles of kind 0, and the game draws sea or land there (beside Route 223, x 800..831,
        a band of "obstacle" on the minimap); the window shows them as off the map."""
        at = self.headers()
        if not at or not isinstance(m, int) or not 0 <= m < 1024:
            return grid
        if self.map_header.get(self.ram(), "map_matrix", at + self.H_SIZE * m):
            return grid
        got, (_, width, offx, offz) = self.matrix_maps(0), land
        if not got or got[0] != width:
            return grid
        ids = got[2]

        def real(x, z):
            k = ((z - offz) // 32) * width + (x - offx) // 32
            return not 0 <= k < len(ids) or ids[k] != 0
        return {p: c for p, c in grid.items() if real(*p)}

    def photo(self, m, me, objects, grid=()):
        """The real colours of the map's tiles, {(x, z): 0xRRGGBB} (ds_ground.map_colours)."""
        at = self.headers()
        if self.family not in ds_photo.FAMILIES or not at or not isinstance(m, int) or not 0 <= m < 1024:
            return {}
        mx = self.map_header.get(self.ram(), "map_matrix", at + self.H_SIZE * m)
        key = f"m{mx}" if mx == 0 else f"m{mx}-{m}"   # (the overworld's maps share matrix 0's coordinates)
        try:
            return ds_ground.map_colours(self, key, self.ground_cells(m, mx, grid), objects, me)
        except Exception:  # noqa: BLE001  (its colours must never lose the map)
            return {}

    def ground_cells(self, m, mx, grid):
        """ds_ground's pieces under the tiles of `grid`: {(column, row): (files, area, season 0)}; a piece's area is
        its own map's, the map m's when the matrix names none."""
        f = self.matrix_file(mx)
        if f is None:
            return {}
        w, h, maps, _, n = f[:5]
        files = struct.unpack_from(f"<{w * h}H", f, len(f) - 2 * w * h)
        of_map = struct.unpack_from(f"<{w * h}H", f, 5 + n) if maps else (0,) * (w * h)
        at, field = self.headers(), {"hgss": "area_data_bank"}.get(self.family, "area_data_archive")

        def area(k):
            return self.map_header.get(self.ram(), field, at + self.H_SIZE * (of_map[k] or m))
        # (a piece's height, u8, in halves of a tile)
        high = f[5 + n + 2 * w * h * bool(maps):] if f[3] else bytes(w * h)
        cells = ds_ground.round_about({(x // 32, z // 32) for x, z in grid}, w, h,
                                      lambda k: files[k] if files[k] != 0xFFFF else None, lambda k: 8 * high[k])
        return {(i, j): (around, area(j * w + i), 0) for (i, j), around in cells.items()}

"""Names of a Gen 5 game (Black, White, Black 2, White 2) from the ROM's own texts: the archive a/0/0/2, one file
per list. A file: u16 sections, u16 entries, two u32, then the offset of each section; a section starts with its
size, then one (offset u32, characters u16, u16) per entry. A text is UTF-16 XORed with a key that turns 3 bits at
each character; its last character is the end mark 0xFFFF, which gives the key: it is decoded from the end.
0xFFFE = new line, 0xF000 = a name to insert (then its kind, a count and that many arguments; the kinds 0xBDxx
and 0xBExx are not names: the box waits for A, scrolls or is cleared).

The maps (class World), from three archives:
- a/0/1/2: one table of 48 bytes per zone (a zone = a map number): its matrix (u16 +4), its file of events (u16
  +22: the zone's own number in Black / White, another one in Black 2 / White 2), its place's name (u8 +26, an
  entry of the list of places, itself one of the text files);
- a/0/0/9: the matrices. u32 flag, u16 width, u16 height, then width x height u32 map files (0xFFFFFFFF: none);
  with the flag, as many u32 zones follow (the big outdoor matrix: each piece says which zone it is);
- a/0/0/8: the map files, one per piece of 32 x 32 tiles. Two letters, u16 number of sections, their offsets; the
  first section is the 3D model, the next one the tiles: u16 width, u16 height, then 8 bytes per tile, of which
  the last u16 holds its flags: 0x01 = cannot be walked on, 0x10 = water, 0x20 = tall grass (seen: 0x80 ground,
  0x81 wall, 0x24 tall grass, 0x16 water), and the u16 before it its kind (1 wall, 0x1F ground, 4 / 6 tall
  grass, 0x3F water...). A ledge is a wall of the kind 0x72 (jumped to the right), 0x73 (left), 0x74 (up) or
  0x75 (down): in the ROM they are strips across the way they are jumped.
- a/1/2/5 (a/1/2/6 in Black 2 / White 2): one file per zone with what stands on it. After a u32, four counts (u8: things to look at,
  characters, warps, triggers), then the entries: 0x14 bytes per thing, 0x24 per character, 0x14 per warp. A
  warp: zone it leads to (u16), ..., the way it is walked into (u8 +4: 1 down, 2 up, 3 right, 4 left), x (u16 +8)
  and z (u16 +12) in sixteenths of a tile, its width and height in tiles (u16 +14, +16)."""
import json
import struct

import games
import rom4

ARCHIVE = "a/0/0/2"
# the list a file holds, by a known entry (number, the names it may be)
SIGNS = {"species": (1, ("bulbizarre", "bulbasaur")), "moves": (5, ("ultimapoing", "mega punch")),
         "items": (1, ("master ball",)), "places": (4, ("renouet", "nuvema town", "pavonnay", "aspertia city")),
         "abilities": (1, ("puanteur", "stench"))}


def text(words):
    out, k = "", 0
    while k < len(words):
        c = words[k]
        k += 1
        if c == 0xFFFF:
            break
        if c == 0xFFFE:
            out += "\n"
            continue
        if c == 0xF000 and k + 1 < len(words):
            kind = words[k]
            k += 2 + words[k + 1]
            # (0xBD.., 0xBE..: the box waits, scrolls or is cleared: not a name to insert; 0xFF..: a colour)
            out += "\n" if kind >> 8 in (0xBD, 0xBE) else "" if kind >> 8 == 0xFF else rom4.INSERT
            continue
        if c < 0xE000:
            out += chr(c)
    return out


def strings(blob, only=None):
    """The texts of one file (its first section), or [the entry `only`]; [] when it is not a text file."""
    if len(blob) < 16:
        return []
    sections, entries = struct.unpack_from("<HH", blob, 0)
    start = struct.unpack_from("<I", blob, 12)[0]
    if not 1 <= sections <= 8 or not 1 <= entries <= 8000 or start + 4 + 8 * entries > len(blob):
        return []
    out = []
    for i in (range(entries) if only is None else [only]):
        if i >= entries:
            return []
        off, n, _ = struct.unpack_from("<IHH", blob, start + 4 + 8 * i)
        at = start + off
        if not n or at + 2 * n > len(blob):
            out.append("")
            continue
        w = list(struct.unpack_from(f"<{n}H", blob, at))
        key = w[-1] ^ 0xFFFF
        for k in range(n - 1, -1, -1):
            w[k] ^= key
            key = ((key >> 3) | (key << 13)) & 0xFFFF
        out.append(text(w))
    return out


def names(rom_path, code):
    """{"species": [...], "moves": [...], "items": [...]} of a ROM (index = the game's number), kept in
    runtime/textes-<code>.json; a list is empty when it was not found."""
    cache = games.RUNTIME / f"textes-{code}.json"
    try:
        got = json.loads(cache.read_text(encoding="utf-8"))
        if got.get("v") == 4:
            return got
    except (OSError, ValueError):
        pass
    out = {"v": 4, "species": [], "moves": [], "items": [], "places": [], "item_descs": [], "abilities": []}
    try:
        data = rom4.Rom(rom_path).file(ARCHIVE)
        files = rom4.narc(data) if data else []
        for n, blob in enumerate(files):
            sort_lists(out, n, blob)
        out["item_descs"] = rom4.item_descs(files, out.get("items_file"), len(out["items"]), strings)   # (file 53 / 63)
    except (OSError, ValueError, struct.error, IndexError):
        pass
    if out["species"]:
        games.RUNTIME.mkdir(exist_ok=True)
        cache.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


def sort_lists(out, n, blob):
    """names' look at the text file n (blob): the lists of `out` not found yet that it holds (by SIGNS' entry), with
    their file's number ("<kind>_file")."""
    for kind, (entry, signs) in SIGNS.items():
        if out[kind]:
            continue
        first = strings(blob, entry)
        if first and first[0].strip().lower() in signs:
            out[kind] = [s.strip() for s in strings(blob)]
            out[kind + "_file"] = n


# the moves of TM01 to TM08 (the same in all four games): the start of the table of TM moves in arm9
TM_SIGN = struct.pack("<8H", 468, 337, 473, 347, 46, 92, 258, 339)


def tm_moves(rom_path):
    """The move of each machine, in the order of their item numbers: TM01..TM92 (items 328..419), HM01..HM06
    (420..425), TM93..TM95 (618..620): 101 u16 in arm9 (unpacked), found by the first eight. [] when not found."""
    import icons   # (unpack_arm9)
    try:
        rom = rom4.Rom(rom_path)
        at, _, _, size = struct.unpack("<4I", rom.read(0x20, 16))
        arm9 = icons.unpack_arm9(rom.read(at, size))
        k = arm9.find(TM_SIGN)
        return list(struct.unpack_from("<101H", arm9, k)) if k >= 0 and k + 202 <= len(arm9) else []
    except (OSError, ValueError, struct.error):
        return []


# the overworld sprites (rom4.btx0: one BTX0 a sprite, a texture a frame) and their table: one file, u32 count,
# then 28 bytes a sprite: u16 id, ..., u16 +0x10 its file in the sprites' archive (the player's entry is copied
# beside his character in RAM: found there, Black id 1 -> 6, Black 2 id 231 -> 209). Black / White: table a/0/4/8,
# sprites a/0/4/9; Black 2 / White 2: a/0/4/7, a/0/4/8 (their first files: 3D models, the boulders)
OW_PATHS = {"bw": ("a/0/4/8", "a/0/4/9"), "b2w2": ("a/0/4/7", "a/0/4/8")}


def overworld(rom_path, family):
    """(sprites' archive path, {sprite id: file}) of a Gen 5 ROM (family "bw" / "b2w2"); {} when not found."""
    table_path, archive = OW_PATHS[family]
    files = rom4.narc(rom4.Rom(rom_path).file(table_path) or b"")
    d = files[0] if len(files) == 1 else b""
    n = struct.unpack_from("<I", d, 0)[0] if len(d) >= 4 else 0
    if not n or len(d) != 4 + 28 * n:
        return archive, {}
    return archive, {struct.unpack_from("<H", d, 4 + 28 * k)[0]: struct.unpack_from("<H", d, 4 + 28 * k + 0x10)[0]
                     for k in range(n)}


class World:
    """The maps of a Gen 5 ROM (see the module's notes); everything is read when first asked."""
    ZONE = 48

    def __init__(self, rom_path):
        self.rom_path = rom_path
        self.rom = None
        self.zones = b""
        self.matrices, self.maps = None, None
        self.pieces = {}     # map file -> 32 rows of 32 flags, or None
        self.events, self.doors = None, {}   # zone -> [(x, z, way)] of its warps
        self.dests = {}      # zone -> {(x, z): the zone each warp tile leads to}
        self.grids = {}      # matrix -> (width, height, map files, zones or None)

    def load(self):
        if self.rom is None:
            self.rom = rom4.Rom(self.rom_path)
            table = rom4.narc(self.rom.file("a/0/1/2") or b"")
            self.zones = table[0] if table else b""
        return self.rom

    def zone(self, z):
        """(matrix, place's number in the list of places) of a zone, None when there is no such zone."""
        self.load()
        at = self.ZONE * z
        if z < 0 or at + self.ZONE > len(self.zones):
            return None
        return struct.unpack_from("<H", self.zones, at + 4)[0], self.zones[at + 26]

    def matrix(self, m):
        if m not in self.grids:
            self.load()
            if self.matrices is None:
                self.matrices = rom4.narc(self.rom.file("a/0/0/9") or b"")
            got = None
            if 0 <= m < len(self.matrices) and len(self.matrices[m]) >= 12:
                blob = self.matrices[m]
                flag, w, h = struct.unpack_from("<IHH", blob, 0)
                if 0 < w * h <= 4096 and 8 + 4 * w * h <= len(blob):
                    files = struct.unpack_from(f"<{w * h}I", blob, 8)
                    zones = struct.unpack_from(f"<{w * h}I", blob, 8 + 4 * w * h) if flag and 8 + 8 * w * h <= len(blob) else None
                    got = (w, h, files, zones)
            self.grids[m] = got
        return self.grids[m]

    WAYS = {1: "down", 2: "up", 3: "right", 4: "left"}
    LEDGES = {0x72: ">", 0x73: "<", 0x74: "^", 0x75: "v"}
    STEPS = {"down": (0, 1), "up": (0, -1), "right": (1, 0), "left": (-1, 0)}

    def free_tile(self, m, x, z):
        """The tile (x, z) of the matrix m (`matrix`) can be walked on (its ground or its upper layer); None when it is
        not in the matrix."""
        width, height, files, _ = m
        if not (0 <= x < 32 * width and 0 <= z < 32 * height):
            return None
        n = files[(z // 32) * width + x // 32]
        a, b = self.piece(n), self.piece2(n)
        if not a:
            return None
        return not a[z % 32][x % 32] & 1 or bool(b and not b[z % 32][x % 32] & 1)

    def warps(self, z):
        """[(x, z, way or None)]: the tiles of the zone's warps (doors, stairs, exits) and how each is walked into.
        Left out (the game can never take them; a scan of every zone of the four games, scratchpad mapds/scan5.py):
        the warps placed on a rail map's coordinates (u16 +6 not 0: the Pokémon League's rooms, they fell on the
        tiles (0, 0)...), and the tiles that are walls (both layers) with no free tile to walk into them from, by
        their way (the side tiles of the League rooms' 3-tile exits, Dragonspiral Tower's and Black 2 Route 4's
        arrival points inside walls)."""
        if z not in self.doors:
            self.load()
            if self.events is None:  # (a/1/2/5 in Black / White, a/1/2/6 in Black 2 / White 2: one file per zone)
                zones = len(self.zones) // self.ZONE
                both = [rom4.narc(self.rom.file(a) or b"") for a in ("a/1/2/5", "a/1/2/6")]
                self.events = next((e for e in both if zones <= len(e) <= zones + 2), [])
            out, dests = [], {}
            at = self.ZONE * z + 22   # the zone's file of events
            n = struct.unpack_from("<H", self.zones, at)[0] if 0 <= z and at + 2 <= len(self.zones) else -1
            f = self.events[n] if 0 <= n < len(self.events) else b""
            zone = self.zone(z)
            m = self.matrix(zone[0]) if zone else None
            if len(f) >= 8:
                self.event_warps(f, m, out, dests)
            self.doors[z], self.dests[z] = out, dests
        return self.doors[z]

    def event_warps(self, f, m, out, dests):
        """warps' reading of a zone's events file f (m: the zone's matrix, None): its warps' tiles and ways into out,
        the zone each leads to into dests."""
        at = 8 + 0x14 * f[4] + 0x24 * f[5]
        for k in range(f[6]):
            e = f[at + 0x14 * k:at + 0x14 * (k + 1)]
            if len(e) < 0x14:
                break
            if struct.unpack_from("<H", e, 6)[0]:   # (rail coordinates, not tiles)
                continue
            x, zz, w, h = struct.unpack_from("<H", e, 8)[0] // 16, struct.unpack_from("<H", e, 12)[0] // 16, *struct.unpack_from("<HH", e, 14)
            way = self.WAYS.get(e[4])
            for x1, z1 in [(x + i, zz + j) for i in range(max(1, min(w, 8))) for j in range(max(1, min(h, 8)))]:
                if m and self.walled(m, x1, z1, way):
                    continue    # (a wall nothing walks into)
                out.append((x1, z1, way))
                dests.setdefault((x1, z1), struct.unpack_from("<H", e, 0)[0])

    def walled(self, m, x, z, way):
        """A warp's tile in a wall that nothing walks into (event_warps): a wall (both layers) with no way, or whose
        tile before it, by its way, is a wall too."""
        if self.free_tile(m, x, z) is not False:
            return False
        ax, az = self.STEPS.get(way, (0, 0))
        return not way or self.free_tile(m, x - ax, z - az) is False

    def warp_dests(self, z):
        """{(x, z): the zone it leads to} of the zone's warp tiles (`warps`)."""
        self.warps(z)
        return self.dests[z]

    def zone_space(self, z):
        """"outside" / "building" / "cave" (ram4.DS_SPACES) of a zone: its table's u8 +0x1E, low 4 bits (0 outside,
        1 building, 2 gate, 3 cave: by the place names of every zone of the French Black and Black 2)."""
        self.load()
        at = self.ZONE * z + 0x1E
        kind = self.zones[at] & 0x0F if 0 <= z and at < len(self.zones) else 0
        return "cave" if kind == 3 else "building" if kind in (1, 2) else "outside"

    by_tiles = None

    def tiles_index(self):
        """{the bytes of a map file's tile section (after its u16 32, u16 32): the file's number}: which file the
        game holds in RAM (a map replaced at run time, see ram5's `replaced`)."""
        if self.by_tiles is None:
            self.piece(0)   # (loads the archive)
            self.by_tiles = {}
            for n, f in enumerate(self.maps or []):
                if not (len(f) > 16 and 2 <= struct.unpack_from("<H", f, 2)[0] <= 6):
                    continue
                at = struct.unpack_from("<I", f, 8)[0]
                if at + 4 + 8 * 1024 <= len(f) and struct.unpack_from("<HH", f, at) == (32, 32):
                    self.by_tiles.setdefault(f[at + 4:at + 4 + 8 * 1024], n)
        return self.by_tiles

    def piece2(self, n):
        """The second layer of a map file that has one ("GC" files: a raised walkway, a bridge over water or grass;
        the first layer is the ground under it), in the same form as `piece`; None for the others."""
        self.piece(n)
        return self.upper.get(n)

    upper = None

    def piece(self, n):
        """32 rows of 32 tiles of the map file n, each its kind << 16 | its flags (see the module's notes), None
        when it has none."""
        if self.upper is None:
            self.upper, self.planes = {}, {}
        if n not in self.pieces:
            self.load()
            if self.maps is None:
                self.maps = rom4.narc(self.rom.file("a/0/0/8") or b"")
            f = self.maps[n] if 0 <= n < len(self.maps) else b""
            self.pieces[n] = self.read_piece(n, f)
        return self.pieces[n]

    def read_piece(self, n, f):
        """piece's reading of the map file n (f: its bytes): its ground layer's tiles, None when it has none; its
        tiles' planes (self.planes[n]) and its upper layer (self.upper[n], "GC" files) set on the way."""
        if len(f) <= 16:
            return None
        count = struct.unpack_from("<H", f, 2)[0]
        if not (2 <= count <= 6 and 4 + 4 * (count + 1) <= len(f)):
            return None
        at = struct.unpack_from("<I", f, 8)[0]
        if at + 4 > len(f):
            return None
        w, h = struct.unpack_from("<HH", f, at)
        if not ((w, h) == (32, 32) and at + 4 + 8 * 1024 <= len(f)):
            return None
        t = struct.unpack_from("<4096H", f, at + 4)
        got = [[k << 16 | f for k, f in zip(t[128 * z + 2:128 * z + 128:4], t[128 * z + 3:128 * z + 128:4])]
               for z in range(32)]
        # (the tile's first two words: its slope, 0 when flat, and its height's entry in the
        # field's table of heights: ram5's `heights_at`)
        self.planes[n] = [list(zip(t[128 * z:128 * z + 128:4], t[128 * z + 1:128 * z + 128:4]))
                          for z in range(32)]
        up = struct.unpack_from("<I", f, 12)[0] if f[:2] == b"GC" and count >= 4 else 0
        if up and up + 4 + 8 * 1024 <= len(f) and struct.unpack_from("<HH", f, up) == (32, 32):
            t = struct.unpack_from("<4096H", f, up + 4)
            self.upper[n] = [[k << 16 | f for k, f in zip(t[128 * z + 2:128 * z + 128:4], t[128 * z + 3:128 * z + 128:4])]
                             for z in range(32)]
        return got


if __name__ == "__main__":  # python rom5.py <game>: what was found
    import sys

    g = games.GAMES[sys.argv[1]]
    got = names(games.rom_path(sys.argv[1]), g["header"])
    for kind in SIGNS:
        print(kind, got.get(kind + "_file"), len(got[kind]), got[kind][:6], got[kind][-3:])

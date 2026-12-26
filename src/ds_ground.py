"""The colours of a DS map's tiles for the window's minimap, drawn from the ROM: the map's own 3D model, its area's
textures and the buildings on it, seen as the game's camera does (ds_model), without waiting for the player to walk
there (ds_photo: what the top screen showed; only for a piece that cannot be drawn here).

One piece of map (32 x 32 tiles, 512 units, its middle at 0, 0) is drawn with its eight neighbours, whose buildings and
trees stand over its edges. A tile's colour is what the camera shows over its ground, like a photo's: a point at height
y is seen `lean` * y further north. The picture is without light: `Ground.colours` multiplies it by the light of now
(ds_photo.lit).

Files. Gen 4 land data (ram4_field.LANDS): tiles, buildings (48 bytes: model u32, place fx32 x 3, turn u16 in a u32 x 3,
scale fx32 x 3), model, heights. The area (map header, u8) names the sets of textures: area_data, Pt / DP: u16 buildings'
textures, u16 map's; HG/SS the same two, then u16 and u8 1 = outside (another archive of models inside).
Gen 5 map files (rom5): the model first, the buildings last (u32 count, then 16 bytes: x, y, z fx32, turn u16, number
u16 big end first; z counts northwards). Areas a/0/1/3, 10 bytes: u16 buildings (a pack of models and their set of
textures), u16 textures (a/0/1/4), +6 u8 1 = outside, +7 u8 light; four areas in a row whose lights are 4n .. 4n + 3
are the four seasons of one, the maps name the first."""
import collections
import struct
import threading
import time

import numpy as np

import ds_model
import ds_photo
import games
import rom4

PIX = 8           # pixels a tile of the picture drawn
LEAN = {"pt": 0.6, "dp": 0.6, "hgss": 0.6, "bw": 0.6, "b2w2": 0.6}
MODELS, PIECES = 120, 60          # models and pieces kept in memory
LOOK_AGAIN = 3.0  # seconds before the memory is searched again for the season's record
NOTHING = -1                      # a piece that cannot be drawn
GEN4 = {"pt": {"land": "fielddata/land_data/land_data.narc", "models": "fielddata/build_model/build_model.narc"},
        "dp": {"land": "fielddata/land_data/land_data_release.narc", "models": "fielddata/build_model/build_model.narc"},
        "hgss": {"land": "a/0/6/5", "models": "a/0/4/0", "inside": "a/1/4/8", "area": "a/0/4/2", "map_tex": "a/0/4/4",
                 "build_tex": "a/0/7/0"}}
for _f in ("pt", "dp"):
    GEN4[_f].update(area="fielddata/areadata/area_data.narc", map_tex="fielddata/areadata/area_map_tex/map_tex_set.narc",
                    build_tex="fielddata/areadata/area_build_model/areabm_texset.narc")
GEN5 = {"bw": {"packs": ("a/2/3/0", "a/2/2/9"), "build_tex": ("a/1/7/7", "a/1/7/6")},     # (inside, outside)
        "b2w2": {"packs": ("a/2/2/6", "a/2/2/5"), "build_tex": ("a/1/7/5", "a/1/7/4")}}


class Kept(collections.OrderedDict):
    """The last `size` things made, by key."""

    def __init__(self, size):
        super().__init__()
        self.size = size

    def get_or(self, key, make):
        if key not in self:
            self[key] = make()
            while len(self) > self.size:
                self.popitem(last=False)
        self.move_to_end(key)
        return self[key]


class Source:
    """What one game's pieces of map are made of: `parts(file, area)` and `walls(file)`."""

    def __init__(self, rom_path, family):
        self.rom, self.family = rom4.Rom(rom_path), family
        self.kept, self.sets, self.areas = Kept(MODELS), Kept(12), None

    def textures(self, path, n):
        return self.sets.get_or((path, n), lambda: ds_model.Textures(self.rom.part(path, n) or b""))

    def file(self, path, n):
        return self.kept.get_or(("file", path, n), lambda: self.rom.part(path, n) or b"")


class Source4(Source):
    def layout(self, d):
        """Where a land file's buildings, their end and the model's end are."""
        tiles, build, model, _ = struct.unpack_from("<4I", d)
        at = 16 + tiles + (4 + struct.unpack_from("<H", d, 18)[0] if self.family == "hgss" else 0)
        return at, at + build, at + build + model

    def area(self, n, season=0):
        """(buildings' textures, map's textures, outside) of an area; None without it."""
        p = GEN4[self.family]
        if self.areas is None:
            self.areas = rom4.narc(self.rom.file(p["area"]) or b"")
        if not 0 <= n < len(self.areas) or len(self.areas[n]) < 8:
            return None
        a, b = struct.unpack_from("<2H", self.areas[n])
        return a, b, self.family != "hgss" or self.areas[n][6] == 1

    def walls(self, n):
        d = self.file(GEN4[self.family]["land"], n)
        if len(d) < 2064:
            return np.ones((32, 32), bool)
        at = self.layout(d)[0] - 2048
        return np.frombuffer(d, "<u2", 1024, at).reshape(32, 32) >= 0x8000

    def ground(self, n):
        d = self.file(GEN4[self.family]["land"], n)
        if len(d) < 2064:
            return None
        return self.kept.get_or(("map", n), lambda: ds_model.Model(d[self.layout(d)[1]:self.layout(d)[2]]))

    def buildings(self, n, area):
        """[(model, texture sets, place, turn, scale)]."""
        p = GEN4[self.family]
        d = self.file(p["land"], n)
        if len(d) < 2064:
            return []
        path = p["models"] if area[2] else p["inside"]
        first, end, _ = self.layout(d)
        out = []
        for at in range(first, end - 47, 48):
            k, x, y, z, _, turn, _, *scale = struct.unpack_from("<I3i3I3i", d, at)
            model = self.kept.get_or((path, k), lambda: ds_model.Model(self.rom.part(path, k) or b""))
            own = self.sets.get_or((path, k), lambda: ds_model.Textures(self.rom.part(path, k) or b""))
            out.append((model, (self.textures(p["build_tex"], area[0]), own), np.array((x, y, z)) / 4096, turned(turn),
                        np.array(scale) / 4096))
        return out

    def map_textures(self, area):
        return self.textures(GEN4[self.family]["map_tex"], area[1])


class Source5(Source):
    LAND = "a/0/0/8"

    def sections(self, n):
        d = self.file(self.LAND, n)
        k = struct.unpack_from("<H", d, 2)[0] if len(d) > 16 else 0
        return [d[a:b] for a, b in zip(o, o[1:])] if 0 < k < 9 and (o := struct.unpack_from(f"<{k + 1}I", d, 4)) else []

    def area(self, n, season=0):
        if self.areas is None:
            blob = self.rom.file("a/0/1/3") or b""
            self.areas = [struct.unpack_from("<2H6B", blob, at) for at in range(0, len(blob) - 9, 10)]
        if not 0 <= n < len(self.areas):
            return None
        if is_seasons(self.areas[n:n + 4]):
            n += season
        a = self.areas[n]
        return a[0], a[1], a[4] == 1

    def walls(self, n):
        s = self.sections(n)
        if len(s) < 3 or struct.unpack_from("<2H", s[1]) != (32, 32):
            return np.ones((32, 32), bool)
        return np.frombuffer(s[1], "<u2", 4096, 4).reshape(32, 32, 4)[..., 3] & 1 > 0

    def ground(self, n):
        s = self.sections(n)
        return self.kept.get_or(("map", n), lambda: ds_model.Model(s[0])) if s else None

    def pack(self, area):
        """{building's number: its model} of an area's pack ("AB", u16 count, their offsets: half are notes whose
        first word is the number, half the models)."""
        path = GEN5[self.family]["packs"][area[2]]

        def make():
            d = self.rom.part(path, area[0]) or b""
            if d[:2] != b"AB":
                return {}
            k = struct.unpack_from("<H", d, 2)[0]
            o = struct.unpack_from(f"<{k + 1}I", d, 4)
            return {struct.unpack_from("<H", d, o[i])[0]: d[o[i + k // 2]:o[i + k // 2 + 1]] for i in range(k // 2)}
        return self.sets.get_or((path, area[0]), make)

    def buildings(self, n, area):
        s = self.sections(n)
        if len(s) < 2 or len(s[-1]) < 4:
            return []
        pack, sets = self.pack(area), (self.textures(GEN5[self.family]["build_tex"][area[2]], area[0]),)
        out = []
        for i in range(min(struct.unpack_from("<I", s[-1])[0], (len(s[-1]) - 4) // 16)):
            x, y, z, turn = struct.unpack_from("<3iH", s[-1], 4 + 16 * i)
            k = struct.unpack_from(">H", s[-1], 18 + 16 * i)[0]
            if k in pack:
                model = self.kept.get_or(("pack", area[2], area[0], k), lambda: ds_model.Model(pack[k]))
                out.append((model, sets, np.array((x, y, -z)) / 4096, turned(turn), np.ones(3)))
        return out

    def map_textures(self, area):
        return self.textures("a/0/1/4", area[1])


def turned(turn):
    """The matrix of a turn round the vertical (u16, a whole turn 65536), None without one."""
    if not turn & 0xFFFF:
        return None
    a = (turn & 0xFFFF) * np.pi / 32768
    c, s = np.cos(a), np.sin(a)
    return np.array(((c, 0, -s), (0, 1, 0), (s, 0, c)))


def source(rom_path, family):
    return (Source5 if family in GEN5 else Source4)(rom_path, family)


def scene(src, files, area):
    """The Scene of the piece in the middle of `files` ({(-1..1, -1..1): (file, how much higher than it)}) and what
    stands round it."""
    s, sets = ds_model.Scene(), (src.map_textures(area),)
    for (i, j), (n, up) in files.items():
        move = np.array((512.0 * i, up, 512.0 * j))
        ground = src.ground(n)
        if ground is not None:
            s.add(ground, sets, move)
        for model, tex, place, turn, scale in src.buildings(n, area):
            s.add(model, tex, place + move, turn, scale)
    return s


def heights(src, n, area):
    """The height of each tile's ground (32 x 32): what is seen from above in its middle where it can be walked on,
    the nearest such tile's elsewhere (a tree's or a roof's foot)."""
    s = ds_model.Scene()
    ground = src.ground(n)
    if ground is not None:
        s.add(ground, (src.map_textures(area),))
    _, y, seen = s.draw((-256, -256, 256), 32, 1 / 16, 0)
    known = seen & ~src.walls(n)
    if not known.any():
        return np.zeros((32, 32))
    zz, xx = np.nonzero(known)
    gz, gx = np.mgrid[:32, :32]
    near = np.abs(gz[..., None] - zz) + np.abs(gx[..., None] - xx)
    return y[zz, xx][near.argmin(-1)]


def piece(src, files, area_n, season=0, lean=0.6, pix=PIX):
    """The colours of a piece's tiles, without light: 32 x 32 x 3 floats, black where nothing is drawn (nan when it is
    for want of a texture: 2 or 3 pieces in 100, mostly maps without a name); None when nothing is there."""
    area = src.area(area_n, season)
    if area is None:
        return None
    s = scene(src, files, area)
    if not any(p[4] for p in s.parts):
        return None
    h = heights(src, files[0, 0][0], area)
    k = pix / 16
    z0 = np.floor((-256 - h.max() * lean) / 16) * 16
    rows = int(np.ceil((256 - h.min() * lean - z0) * k)) + pix
    pic, _, seen = s.draw((-256, z0, 256), rows, k, lean)
    pic[~seen] = 0
    top = ((np.arange(32)[:, None] * 16 - 256 - h * lean - z0) * k).round().astype(int)
    a, b = pix // 5, pix - pix // 5     # (a tile's middle: its neighbour's edge left out)
    inner = np.arange(a, b)
    at = (top[..., None] + inner).clip(0, rows - 1)                                        # 32 x 32 x n
    cols = np.arange(32)[:, None] * pix + inner                                            # 32 x n
    out = pic[at[:, :, :, None], cols[None, :, None, :]].mean((2, 3))
    if not whole(src.ground(files[0, 0][0]), src.map_textures(area)):
        out[~seen[at[:, :, :, None], cols[None, :, None, :]].any((2, 3))] = np.nan
    return out


def whole(model, textures):
    """Whether every texture a model's shapes name is there."""
    used = [model.materials[mat] for mat, *_ in model.faces] if model else []
    return all(not m["tex"] or textures.image(m["tex"], m["pal"]) is not None for m in used)


class Ground:
    """One game's pieces drawn, by a thread of its own (a third of a second each: the game must not wait); `colours`
    gives what is ready."""

    def __init__(self, rom_path, family):
        self.rom_path, self.family, self.src = rom_path, family, None
        self.made, self.asked, self.lit = Kept(PIECES), collections.deque(), Kept(PIECES)
        self.lock, self.busy = threading.Lock(), None

    def make(self, key):
        """The piece `key` (its files round it with their heights, area, season) drawn; NOTHING when it cannot be."""
        files, area, season = key
        try:
            if self.src is None:
                self.src = source(self.rom_path, self.family)
            got = piece(self.src, dict(files), area, season, LEAN[self.family])
        except (OSError, ValueError, IndexError, KeyError, TypeError, struct.error, FloatingPointError):
            got = None   # (a file unlike the others: the photos and the plain colours do)
        return NOTHING if got is None else got

    def work(self):
        while True:
            with self.lock:
                if not self.asked:
                    self.busy = None
                    return
                key = self.asked.popleft()
            got = self.make(key)
            with self.lock:
                self.made[key] = got
                while len(self.made) > PIECES:
                    self.made.popitem(last=False)
            time.sleep(0.02)

    def ask(self, keys):
        """The pieces of `keys` not made yet drawn next, in this order (what was asked before and not begun: dropped)."""
        with self.lock:
            self.asked = collections.deque(k for k in keys if k not in self.made)
            if self.asked and self.busy is None:
                self.busy = threading.Thread(target=self.work, daemon=True, name="ds-ground")
                self.busy.start()

    def colours(self, cells, light, wait=False):
        """({(x, z): 0xRRGGBB} of the pieces ready, whether one cannot be drawn). cells: {(column, row): key of
        `make`}, light: ds_photo.pack's."""
        self.ask([k for k in cells.values() if k not in self.made])
        while wait and self.busy is not None:
            time.sleep(0.01)
        out, lost = {}, not cells
        for (i, j), key in cells.items():
            with self.lock:
                got = self.made.get(key)
            if got is None or got is NOTHING:
                lost = lost or got is NOTHING
                continue
            lost = lost or bool(np.isnan(got).any())
            out.update(self.lit.get_or((key, i, j, light), lambda: tiles(got, i, j, light)))
        return out, lost


def tiles(got, i, j, light):
    """{(x, z): 0xRRGGBB} of the piece at column i, row j in a light (`ds_photo.pack`)."""
    f = np.array([light >> s & 63 for s in (36, 30, 24)]) / 62
    there = ~np.isnan(got).any(-1)
    c = np.where(there[..., None], got * f, 0).clip(0, 255).astype(np.int64)
    c = np.where(there, c[..., 0] << 16 | c[..., 1] << 8 | c[..., 2], -1)
    return {(32 * i + x, 32 * j + z): v for z, row in enumerate(c.tolist()) for x, v in enumerate(row) if v >= 0}


def round_about(cells, width, height, file, high=lambda k: 0):
    """{(column, row): ((a piece's place from it, (file, how much higher)), ...)}: `cells` and their neighbours in a
    matrix; file(k): the map file of its k-th cell, None without one; high(k): its height."""
    out = {}
    for i, j in cells:
        if 0 <= i < width and 0 <= j < height and file(j * width + i) is not None:
            out[i, j] = tuple(((a, b), (n, high((j + b) * width + i + a) - high(j * width + i)))
                              for b in (-1, 0, 1) for a in (-1, 0, 1)
                              if 0 <= i + a < width and 0 <= j + b < height
                              and (n := file((j + b) * width + i + a)) is not None)
    return out


def map_colours(reader, key, cells, objects, me):
    """{(x, z): 0xRRGGBB}, the real colours of the tiles of the pieces `cells` (`Ground.colours`) in the light of now;
    where one cannot be drawn, those seen so far on the top screen (ds_photo) under them. key: the map's name for
    ds_photo, objects: its characters, me: the player's tile."""
    ground = reader.__dict__.get("_ground")
    if ground is None:
        ground = reader._ground = Ground(games.rom_path(reader.name), reader.family)
    old = reader.__dict__.get("_photos")
    drawn, lost = ground.colours(cells, old and old.lights.get(key) or ds_photo.DAY)
    try:   # (the light read; a photo only when it is of use)
        ph = ds_photo.photograph(reader, key, [(o["x"], o["y"]) for o in objects], me, take=lost)
        return {**ph.colours(key), **drawn} if lost else drawn
    except Exception:  # noqa: BLE001  (a photo must never lose the map)
        return drawn


def season(reader, area):
    """Gen 5: the season shown, 0 spring .. 3 winter: the one whose record of the area `area` (the player's, its first
    season's) is loaded in memory (the game keeps the season it entered the map in), the battle's own in a battle,
    else the last one seen; at first the month's (January: spring, then one a month, by the console's clock)."""
    kept = reader.__dict__.setdefault("_season", {"now": (time.localtime().tm_mon - 1) % 4, "at": None, "looked": 0.0})
    blob = kept.get("areas")
    if blob is None:
        blob = kept["areas"] = reader.world.load().file("a/0/1/3") or b""
    four = [blob[10 * (area + k):10 * (area + k) + 10] for k in range(4)]
    if len(four[3]) < 10 or not is_seasons([struct.unpack("<2H6B", b) for b in four]):
        return kept["now"]
    mem, at = reader.ram(), kept["at"]
    if at is not None and bytes(mem[at:at + 10]) in four:
        kept["now"] = four.index(bytes(mem[at:at + 10]))
    elif time.time() - kept["looked"] > LOOK_AGAIN:
        kept["looked"], raw = time.time(), mem.tobytes()
        found = [(p, k) for k, b in enumerate(four) if (p := raw.find(b)) >= 0]
        if len(found) == 1:   # (all four there: the table itself being read)
            kept["at"], kept["now"] = found[0]
        else:
            fight = not reader.on_map()   # (in_battle says no while a battle's team screen is up)
            if fight and not kept.get("fight"):   # (once a battle; balls keeps its own)
                import balls
                old = reader.__dict__.get("_sit5")
                got = balls.situation5(reader, None)
                reader._sit5 = old
                if got:
                    kept["now"] = got["season"]
            kept["fight"] = fight
    return kept["now"]


def is_seasons(four):
    """The records of four areas in a row are the four seasons of one: outside, their lights 4n .. 4n + 3."""
    lights = [a[5] for a in four]
    return four[0][4] == 1 and not lights[0] & 3 and lights == list(range(lights[0], lights[0] + 4))

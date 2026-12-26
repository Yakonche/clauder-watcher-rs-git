"""The real colours of a DS map's tiles for the window's minimap, taken from the top screen ("photos"), Gen 4 and 5.

The 3D maps have no cheap colour per tile (ds_map: one plain colour per kind). So, while the player stands still on
the map, the game's own camera (read live: its position, its target, its field of view) tells which pixels of the
top screen show which tile of the ground: each pixel's ray is followed down to the ground (flat, at the player's
height), and the pixels in the middle of a tile give its colour. Roads, roofs, lamp posts, flower beds, trees get
their colours as the player walks by. A tile keeps its last few colours and shows their median: a character walking
across, the place's name banner, the start menu are voted out. Kept per map (the overworld's matrix 0 is one map) in
runtime/ds-photo/<game>/, for the next sessions.

The camera, Gen 4 (pokeplatinum's Camera, the field's +0x24 in Platinum, found by its shape in the other games):
fx32 sin and cos of half the vertical field of view, aspect, near, far, position (x, y, z), target (x, y, z) at
+0x14 / +0x20; its target is the player's position. Gen 5: the same three first words (Black / White: a wider view,
sin 0x576), position at +0x1C, up at +0x28, target at +0x34; no pointer to it is known: found in the whole memory by
its shape, its target within 3 tiles of the player (aimed ahead of him indoors, on him outdoors). Its ground is the
player's height (his map entry's fy). Checked in the French Platinum (Jubilife City: doors, lamp posts, kerbs and
paving on their tiles) and the English White (a Pokémon Center inside and out: counter, PC, tables, door).

The hour: the games light the map by the time of day (15 steps in Platinum, sliding in Gen 5). Each photo is kept with
its light, and a map is shown whole in the light of now (`light_of`: what the DS makes of a level ground's colour, from
the field's light and material; `Photos.colours`), not only the tiles photographed since the hour changed. Rain and
snow lay a fog over the picture: taken off the photo (`fog_of`).
"""
import json
import struct
import time

import numpy as np

import games

FAMILIES = ("pt", "dp", "hgss", "bw", "b2w2")   # (checked in Platinum and White; the others' camera found by its
#                                                  shape, or no photo)
KEEP = 4            # colours kept per tile (their median shows)
EVERY = 0.5         # seconds between two photos at most
LAG = 2             # frames the picture shown is behind the camera in memory (measured walking: Platinum 1 or 2 alike,
#                     White 2; the field runs at 30 frames a second, the camera moves every other frame)
SETTLE = 90         # frames since the camera last jumped (a door, a warp: the picture fades in meanwhile)
INNER = 0.3         # a tile's pixels used: those within this distance of its middle (in tiles; 0.5 = all of it)
SAVE_EVERY = 30.0   # seconds between two writes of a map's colours
FOLDER = games.RUNTIME / "ds-photo"
FX = 4096.0
RAM0 = 0x02000000
GEN5 = {"pos": 7, "tgt": 13}   # (the camera's words: position, target)
LOOK_AGAIN = 5.0    # seconds before the whole memory is searched again for a Gen 5 camera not found
BORDER = 2          # pixels left out at each edge of the top screen: Platinum's 3D picture has a 1-pixel frame of
#                     its clear colour (0x242424) all round, and a tile cut by the edge kept only those pixels (dark
#                     bands across the minimap, Route 223); White has none
RGB = 0xFFFFFF       # a colour kept: 0xRRGGBB, its light over it (`pack`; 0: taken before the lights were read)
DAY = 62 << 36 | 62 << 30 | 62 << 24   # (full light, `pack`: a map shows in it until the light of now is read)
LIGHT_TAG5 = b"field_light.c\0"
THICK = 0.75        # a fog hiding more than that: the photo is kept as it is, its light unknown
EDGE_GREY = 0x242424   # (that frame's colour: dropped from the colours kept before the fix)


def camera_at(r, f):
    """The camera's address: the pointer in the field struct `f` whose struct has the camera's shape (sin² + cos²
    of the field of view = 1, aspect 4:3, target on the player's tile); cached per reader. None: not found."""
    off = getattr(r, "_cam_off", None)
    if off is not None:
        p = r.u32(f + off)
        return p if r.is_ptr(p) and camera_ok(r, p) else None
    for off in range(0, 0x100, 4):
        p = r.u32(f + off)
        if r.is_ptr(p) and camera_ok(r, p):
            r._cam_off = off
            return p
    return None


def camera_ok(r, p):
    w = read_cam(r, p)
    return w is not None and abs(w[0] ** 2 + w[1] ** 2 - FX * FX) < FX * FX * 0.01 and abs(w[2] - 0x1555) < 8


def read_cam(r, p):
    """The camera's words at `p` in Gen 4's order: sin, cos, aspect, near, far, position, target (fx32)."""
    o = p - RAM0
    mem = r.ram()
    if not 0 <= o < len(mem) - 0x40:
        return None
    w = mem[o:o + 0x40].view("<i4").astype(np.float64)
    if r.gen == 5:
        return np.concatenate([w[:5], w[GEN5["pos"]:GEN5["pos"] + 3], w[GEN5["tgt"]:GEN5["tgt"] + 3]])
    return w[:11]


def camera5(r, fine):
    """Gen 5: the camera's address, found by its shape, its target near the player (fine: his x, y, z in tiles);
    cached, searched again at most every LOOK_AGAIN seconds. None: not found."""
    p = getattr(r, "_cam_at", None)
    if p and near_player(r, p, fine):
        return p
    if time.time() - getattr(r, "_cam_looked", 0) < LOOK_AGAIN:
        return None
    r._cam_looked, r._cam_at = time.time(), None
    mem = r.ram()
    w = mem[:len(mem) // 4 * 4].view("<i4").astype(np.int64)
    s, c = w[:-2], w[1:-1]
    hit = np.flatnonzero((s > 70) & (s < 2700) & (c > 3100) & (c <= 4096) & (w[2:] == 0x1555)
                         & (np.abs(s * s + c * c - 4096 * 4096) < 167772))
    for i in hit.tolist():
        if near_player(r, RAM0 + 4 * i, fine):
            r._cam_at = RAM0 + 4 * i
            return r._cam_at
    return None


def near_player(r, p, fine):
    cam = read_cam(r, p) if camera_ok(r, p) else None
    if cam is None:
        return False
    pos, tgt = cam[5:8] / FX, cam[8:11] / FX
    return abs(tgt[0] / 16 - fine[0]) < 3 and abs(tgt[2] / 16 - fine[2]) < 3 and pos[1] > tgt[1]


def ground(cam, h, w, gy=None):
    """(tile x, tile z, distance from the tile's middle) of every pixel of the top screen (h x w), its ray followed
    down to the ground at height gy (the target's when None); nan where it does not reach it."""
    fs, fc, asp = cam[0] / FX, cam[1] / FX, cam[2] / FX
    pos, tgt = cam[5:8] / FX, cam[8:11] / FX
    fwd = tgt - pos
    fwd /= np.linalg.norm(fwd)
    right = np.cross(fwd, (0.0, 1.0, 0.0))
    right /= np.linalg.norm(right)
    up = np.cross(right, fwd)
    t = fs / fc
    xs = ((np.arange(w) + 0.5) - w / 2) / (w / 2) * t * asp
    ys = (h / 2 - (np.arange(h) + 0.5)) / (h / 2) * t
    d = fwd[None, None, :] + right[None, None, :] * xs[None, :, None] + up[None, None, :] * ys[:, None, None]
    with np.errstate(divide="ignore", invalid="ignore"):
        s = ((tgt[1] if gy is None else gy) - pos[1]) / d[..., 1]
    s = np.where(s > 0, s, np.nan)
    gx = (pos[0] + s * d[..., 0]) / 16
    gz = (pos[2] + s * d[..., 2]) / 16
    tx, tz = np.floor(gx), np.floor(gz)
    far = np.maximum(np.abs(gx - tx - 0.5), np.abs(gz - tz - 0.5))
    return tx, tz, far


def rgb5(v):
    return np.array([v & 31, v >> 5 & 31, v >> 10 & 31], np.float64)


def lit(colour, direction, material, up):
    """What the DS's lighting multiplies a level ground's colours by (r, g, b out of 31): light 0's colour and
    direction (fx12, down to the ground), the material's diffuse, ambient, specular, emission; up: the vertical part of
    the way from the ground to the camera (the shine). Measured against the pixels of the hours' pictures: Platinum's
    night and day within 2 to 5 of 255. None: not a light (its direction is not a unit one)."""
    if any(v >> 15 for v in (colour, *material)) or abs(sum(v * v for v in direction) - FX * FX) > FX * FX * 0.05:
        return None
    diffuse, ambient, specular, emission = map(rgb5, material)
    fall = max(0.0, -direction[1] / FX)
    shine = max(0.0, (fall + up) ** 2 / 2 - 1)
    return np.minimum(31, rgb5(colour) * (diffuse * fall + ambient + specular * shine) / 31 + emission)


def light4(r):
    """Gen 4: the offset in the field struct of the area's light manager (pokeplatinum AreaLightManager: templates
    u32, their table, the current one, the model attributes, active), Platinum's +0x4C, found by its shape: the
    current template's light (48 bytes each, light 0's colour +6) is the one of the attributes (+0x18). Cached."""
    f, mem = r.field(), r.ram()
    if not f:
        return None

    def ok(off):
        p = r.u32(f + off)
        if not r.is_ptr(p):
            return False
        n, table, now, attr = struct.unpack("<4I", mem[p - RAM0:p - RAM0 + 16].tobytes())
        if not (0 < n <= 64 and now < n and r.is_ptr(table) and r.is_ptr(attr)):
            return False
        a, t = attr - RAM0, table - RAM0 + 48 * now
        return bytes(mem[a + 0x18:a + 0x1A]) == bytes(mem[t + 6:t + 8]) and bytes(mem[a:a + 6]) == bytes(mem[t + 14:t + 20])
    off = getattr(r, "_light_off", None)
    if off is None or not ok(off):
        off = r._light_off = next((o for o in range(0, 0x100, 4) if ok(o)), None)
    return None if off is None else (f, off)


def light5(r):
    """Gen 5: the offset in RAM of the heap block "field_light.c"'s data (its light of now +0x35E); the tag's place is
    kept, searched again at most every LOOK_AGAIN seconds."""
    mem, at = r.ram(), getattr(r, "_light_at", None)
    if at is None or bytes(mem[at:at + len(LIGHT_TAG5)]) != LIGHT_TAG5:
        if time.time() - getattr(r, "_light_looked", 0) < LOOK_AGAIN:
            return None
        r._light_looked = time.time()
        raw = mem.tobytes()
        at = raw.find(LIGHT_TAG5)
        while at >= 0 and raw[at - 0x14:at - 0x12] != b"DU":
            at = raw.find(LIGHT_TAG5, at + 1)
        r._light_at = at = at if at >= 0 else None
    return None if at is None else at + 0x18


def light_of(r, cam):
    """The light of now on a level ground seen by the camera words `cam` (`lit`), None when it is not read."""
    v = cam[5:8] - cam[8:11]
    up, mem = v[1] / np.linalg.norm(v), r.ram()
    if r.gen == 5:
        d = light5(r)
        if d is None:
            return None
        colour, direction, material = d + 0x35E, d + 0x366, d + 0x37E
    else:
        got = light4(r)
        if got is None:
            return None
        a = r.u32(r.u32(got[0] + got[1]) + 12) - RAM0
        colour, direction, material = a + 0x18, a, a + 0x20
    return lit(struct.unpack("<H", mem[colour:colour + 2].tobytes())[0],
               struct.unpack("<3h", mem[direction:direction + 6].tobytes()),
               struct.unpack("<4H", mem[material:material + 8].tobytes()), up)


def fog_of(r, cam, gy=None):
    """Gen 4: the weather's fog (pokeplatinum FogManager, just before the light manager in the field struct: on,
    mode, slope, offset, colour, alpha, density table 32 bytes): (its colour, the share of the picture it takes 0..1
    on a tile (x, z) of the ground at height gy: thicker far away); None without one."""
    got = light4(r) if r.gen == 4 else None
    p = r.u32(got[0] + got[1] - 4) if got else 0
    if not got or not r.is_ptr(p):
        return None
    o, mem = p - RAM0, r.ram()
    on, mode, slope, offset, colour, _ = struct.unpack("<6I", mem[o:o + 24].tobytes())
    near, far = cam[3] / FX, cam[4] / FX
    if on != 1 or mode > 1 or slope > 10 or offset > 0x7FFF or colour > 0x7FFF or not 0 < near < far:
        return None
    pos, tgt = cam[5:8] / FX, cam[8:11] / FX
    fwd = (tgt - pos) / np.linalg.norm(tgt - pos)
    y, table = tgt[1] if gy is None else gy, mem[o + 24:o + 56].astype(np.float64)

    def share(x, z):
        away = max(near, float(np.dot((x * 16 + 8 - pos[0], y - pos[1], z * 16 + 8 - pos[2]), fwd)))
        depth = ((far + near) / (far - near) - 2 * far * near / ((far - near) * away) + 1) / 2 * 0x7FFF
        return min(1.0, float(np.interp((depth - offset) / (0x400 >> slope), np.arange(32), table)) / 128)
    return rgb5(colour) * 255 / 31, share


def pack(light):
    """A light as the high bits of a colour kept: r, g, b in halves (6 bits each); 0: unknown."""
    if light is None:
        return 0
    r, g, b = (max(1, min(63, int(round(2 * v)))) for v in light)
    return (r << 12 | g << 6 | b) << 24


def relit(seen, light):
    """The colours kept `seen` in the light `light` (`pack`; 0, not read yet: DAY): the ones of a known light turned
    to it, the others left out when there is one; all as they are when there is none."""
    known, light = [c for c in seen if c >> 24], light or DAY
    if not known:
        return list(seen)
    out = []
    for c in known:
        rgb = 0
        for a, b in ((16, 36), (8, 30), (0, 24)):
            rgb |= min(255, (c >> a & 255) * (light >> b & 63) // (c >> b & 63)) << a
        out.append(rgb)
    return out


def all_relit(tiles, light):
    """{tile: median(relit(its colours, light))} of a whole map at once (the overworld: 60 000 tiles in a few tens of
    milliseconds, the hour changes while the game runs)."""
    if not tiles:
        return {}
    light = light or DAY
    c = np.zeros((len(tiles), KEEP), np.int64)
    n = np.fromiter(map(len, tiles.values()), np.int64, len(tiles)).clip(max=KEEP)
    c[np.arange(KEEP) < n[:, None]] = [v for seen in tiles.values() for v in seen[-KEEP:]]
    there = np.arange(KEEP) < n[:, None]
    known = there & (c >> 24 > 0)
    use = np.where(known.any(1)[:, None], known, there)
    mid, out = (use.sum(1) - 1) // 2, np.zeros(len(tiles), np.int64)
    for a, b in ((16, 36), (8, 30), (0, 24)):
        v = c >> a & 255
        v = np.where(known, np.minimum(255, v * (light >> b & 63) // np.maximum(1, c >> b & 63)), v)
        v = np.sort(np.where(use, v, 999), 1)
        out |= v[np.arange(len(v)), mid] << a
    return dict(zip(tiles, out.tolist()))


class Photos:
    """The photographed colours of one game's maps: {map key: {(x, z): [colours]}}, each with its light (`pack`);
    `take` adds a photo, `colours` gives a map's median colours in its light of now (`lights`)."""

    def __init__(self, name):
        self.name = name
        self.maps, self.med, self.dirty, self.saved, self.last = {}, {}, set(), {}, 0.0
        self.lights, self.shown = {}, {}   # (each map's light when last on it; the one its `med` is in)
        # the camera followed frame by frame (`track`): its address, its words at the last frames (newest last),
        # frames since it jumped more than 2 tiles
        self.cam_p, self.hist, self.since_jump = None, [], 0

    def path(self, key):
        return FOLDER / self.name / f"{key}.json"

    def tiles(self, key):
        if key not in self.maps:
            got = {}
            try:
                raw = json.loads(self.path(key).read_text())
                got = {(int(x), int(z)): [v for v in c if v != EDGE_GREY] for x, z, *c in raw}
                got = {k: c for k, c in got.items() if c}
            except (OSError, ValueError, TypeError):
                pass
            self.maps[key] = got
        light = self.lights.get(key, 0)
        if self.shown.get(key) != light:   # (just read, or the hour changed: the whole map again)
            self.shown[key], self.med[key] = light, all_relit(self.maps[key], light)
        return self.maps[key]

    def take(self, key, cam, top, skip, gy=None, fog=None):
        """A photo of the top screen `top` (h x w x 3) with the camera words `cam` (the ground at height gy): its
        tiles' colours added to map `key`; `skip`: tiles not to take (the characters standing there and the tile
        above each, their sprites); fog: `fog_of`'s."""
        h, w = top.shape[:2]
        tx, tz, far = ground(cam, h, w, gy)
        ok = np.isfinite(far) & (far < INNER)
        ok[:BORDER], ok[-BORDER:], ok[:, :BORDER], ok[:, -BORDER:] = False, False, False, False
        if not ok.any():
            return
        x, z, pix = tx[ok].astype(np.int64), tz[ok].astype(np.int64), top[ok].astype(np.int64)
        x0, z0 = x.min(), z.min()
        span = int(x.max() - x0 + 1)
        idx = (z - z0) * span + (x - x0)
        n = np.bincount(idx)
        sums = [np.bincount(idx, pix[:, c], minlength=len(n)) for c in range(3)]
        tiles = self.tiles(key)
        now = self.lights.get(key, 0)
        for i in np.flatnonzero(n >= 6):
            k = (int(x0 + i % span), int(z0 + i // span))
            if k in skip:
                continue
            c, light = [sums[j][i] / n[i] for j in range(3)], now
            share = fog[1](*k) if fog else 0
            if share > THICK:
                light = 0
            elif share:   # (what is under the fog; a tree's top, nearer than its ground, has less of it: not to black)
                c = [min(255, max(0.4 * v, (v - share * t) / (1 - share))) for v, t in zip(c, fog[0])]
            seen = tiles.setdefault(k, [])
            seen.append(light | int(c[0]) << 16 | int(c[1]) << 8 | int(c[2]))
            del seen[:-KEEP]
            self.med[key][k] = median(relit(seen, now))
        self.dirty.add(key)
        self.save(key)

    def save(self, key, now=False):
        t = time.time()
        if key not in self.dirty or (not now and t - self.saved.get(key, 0) < SAVE_EVERY):
            return
        self.saved[key] = t
        self.dirty.discard(key)
        p = self.path(key)
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps([[x, z, *c] for (x, z), c in self.maps[key].items()], separators=(",", ":")))
            tmp.replace(p)
        except OSError:
            pass

    def colours(self, key):
        """{(x, z): 0xRRGGBB} of map `key`: each tile's median colour, in the light of now."""
        self.tiles(key)
        return self.med[key]


def median(seen):
    """The median of colours, channel by channel (the lower middle one of an even count)."""
    if len(seen) == 1:
        return seen[0]
    m = (len(seen) - 1) // 2
    return ((sorted(c >> 16 for c in seen)[m] << 16) | (sorted((c >> 8) & 255 for c in seen)[m] << 8)
            | sorted(c & 255 for c in seen)[m])


def track(r):
    """Every frame (server.Game.step), once the minimap has photos: the camera's words at the last LAG + 1 frames (the
    picture shown is LAG frames behind the memory: a photo takes the camera of then, walking or not), and whether it
    jumped (a door, a warp: no photo for SETTLE frames, the picture fades in meanwhile)."""
    ph = r.__dict__.get("_photos")
    if ph is None or ph.cam_p is None:
        return
    w = read_cam(r, ph.cam_p)
    if w is None:
        return
    if ph.hist and np.abs(w[8:11] - ph.hist[-1][8:11]).max() > 2 * 16 * FX:
        ph.since_jump = 0
    ph.since_jump += 1
    ph.hist = ph.hist[-LAG:] + [w]


def see_light(r, ph, key):
    """The light of now, kept in `ph` for map `key` while its camera is followed (another screen keeps the last)."""
    try:
        got = light_of(r, ph.hist[-1])
    except Exception:  # noqa: BLE001  (memory being rewritten: the last one)
        got = None
    if got is not None:
        ph.lights[key] = pack(got)


def photograph(r, key, objects, me, take=True):
    """A photo for map `key` when the picture is the map seen by its camera: walking or standing, the camera of LAG
    frames ago (`track`), not jumped for SETTLE frames, no script, text box, battle, signboard or menu. objects:
    (x, z) of the map's characters. At most one every EVERY seconds. take=False: only the light of now is read."""
    ph = r.__dict__.setdefault("_photos", Photos(r.name))
    now = time.time()
    if now - ph.last < EVERY:
        return ph
    fine = player5(r) if r.gen == 5 else None
    if r.gen == 5:
        p = camera5(r, fine) if fine else None
    else:
        f = r.field()
        p = camera_at(r, f) if f else None
    if p != ph.cam_p:   # (a new camera: followed from now on)
        ph.cam_p, ph.hist, ph.since_jump = p, [], 0
    if p is None or len(ph.hist) <= LAG or ph.since_jump < SETTLE:
        return ph
    cam = ph.hist[-1 - LAG]
    see_light(r, ph, key)
    if not take:
        ph.last = now
        return ph
    if not r.on_map() or r.busy() or (hasattr(r, "signpost") and r.signpost() is not None):
        return ph
    try:
        if r.in_battle() or (r.gen == 4 and r.open_menu()):
            return ph
    except Exception:  # noqa: BLE001  (between two screens)
        return ph
    top = r.emu.frame()[:192]
    if float(top.std()) < 10:   # (a fade: black or white)
        return ph
    # (the characters' tiles and the one above each, their sprites; the player's all round: walking, he is between
    # two tiles)
    skip = {(x + a, z + b) for x, z in objects for a, b in ((0, 0), (0, -1))}
    skip |= {(me[0] + a, me[1] + b) for a in (-1, 0, 1) for b in (-2, -1, 0, 1)}
    ph.last = now
    gy = fine[1] * 16 if fine else None
    ph.take(key, cam, top, skip, gy, fog_of(r, cam, gy))
    return ph


def player5(r):
    """Gen 5: the player's x, y, z in tiles (his map entry's fx, fy, fz), None when not found."""
    from ds_layouts import MAP_OBJECT5
    if getattr(r, "obj_at", None) is None:
        r.objects()   # (where the characters are: found by the first look at them)
    at = getattr(r, "obj_at", None)
    if at is None:
        return None
    mem = r.ram()
    e = MAP_OBJECT5.read(mem[at - r.X0:at - r.X0 + MAP_OBJECT5.offset("fz") + 4].tobytes())
    return e["fx"] / 65536, e["fy"] / 65536, e["fz"] / 65536

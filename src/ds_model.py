"""The 3D models of the DS maps (NSBMD / NSBTX, Nintendo's Nitro formats) read from the ROM and drawn small, for the
colours of the window's minimap (ds_ground).

`textures(btx0 or tex0 data)` -> {name: Texture's raw entry} and palettes; `Model(data)` -> its triangles;
`draw(triangles, ...)` -> the picture, all at once with numpy (a map piece: some thousands of small triangles).
Formats: GBATEK (the 3D engine's commands and texture formats) and the layout of the MDL0 / TEX0 blocks as the games'
own files show it; checked by eye and against the colours photographed on the top screen (Platinum)."""
import struct

import numpy as np

from rom4 import nitro_dict

FX = 4096.0
# parameters (u32 words) of the geometry engine's commands
WORDS = {0x10: 1, 0x11: 0, 0x12: 1, 0x13: 1, 0x14: 1, 0x15: 0, 0x16: 16, 0x17: 12, 0x18: 16, 0x19: 12, 0x1A: 9, 0x1B: 3,
         0x1C: 3, 0x20: 1, 0x21: 1, 0x22: 1, 0x23: 2, 0x24: 1, 0x25: 1, 0x26: 1, 0x27: 1, 0x28: 1, 0x29: 1, 0x2A: 1, 0x2B: 1,
         0x30: 1, 0x31: 1, 0x32: 1, 0x33: 1, 0x34: 32, 0x40: 1, 0x41: 0, 0x50: 1, 0x60: 1, 0x70: 3, 0x71: 2, 0x72: 1}


# --- textures ---------------------------------------------------------------------------------------------------
def rgb555(raw):
    raw = raw.astype(np.uint32)
    return np.stack([(raw >> s & 31) * 255 // 31 for s in (0, 5, 10)], -1).astype(np.uint8)


class Textures:
    """The TEX0 block of a BTX0 / BMD0 file: its textures and palettes by name; `image(texture, palette)`."""

    def __init__(self, b):
        self.b, self.tex, self.pal, self.made = b, {}, {}, {}
        self.t = t = block(b, b"TEX0")
        if t is None:
            return
        self.data = t + struct.unpack_from("<I", b, t + 0x14)[0]
        self.data4, self.info4 = (t + v for v in struct.unpack_from("<II", b, t + 0x24))   # (format 5's blocks)
        pal_dict, pal_data = struct.unpack_from("<II", b, t + 0x34)
        self.pal_data = t + pal_data
        self.tex = {n: struct.unpack_from("<I", e)[0] for n, e in nitro_dict(b, t + struct.unpack_from("<H", b, t + 0xE)[0])}
        self.pal = {n: struct.unpack_from("<H", e)[0] for n, e in nitro_dict(b, t + pal_dict)}

    def image(self, name, palette):
        """A texture (h x w x 4, RGBA) in a palette's colours; None when it is not there."""
        key = name, palette
        if key not in self.made:
            try:
                self.made[key] = self.decode(self.tex[name], self.pal.get(palette)) if name in self.tex else None
            except (ValueError, struct.error, IndexError):
                self.made[key] = None
        return self.made[key]

    def colours(self, at, n):
        n = max(0, min(n, (len(self.b) - at) // 2))
        return rgb555(np.frombuffer(self.b, "<u2", n, at))

    def decode(self, par, pal):
        w, h, fmt = 8 << (par >> 20 & 7), 8 << (par >> 23 & 7), par >> 26 & 7
        at = (par & 0xFFFF) << 3
        out = np.zeros((h, w, 4), np.uint8)
        if fmt == 7:   # (direct colours)
            raw = np.frombuffer(self.b, "<u2", w * h, self.data + at).reshape(h, w)
            out[..., :3], out[..., 3] = rgb555(raw), (raw >> 15) * 255
            return out
        if pal is None or not fmt:
            return None
        pal_at = self.pal_data + (pal << 3)
        if fmt == 5:
            return self.blocks(w, h, at, pal_at)
        bits = {1: 8, 2: 2, 3: 4, 4: 8, 6: 8}[fmt]
        raw = np.frombuffer(self.b, np.uint8, w * h * bits // 8, self.data + at)
        idx = np.stack([raw >> s & ((1 << bits) - 1) for s in range(0, 8, bits)], -1).reshape(h, w).astype(np.int32)
        alpha = np.where((idx == 0) & bool(par >> 29 & 1), 0, 255)
        if fmt == 1:     # (3 bits of alpha, 5 of colour)
            alpha, idx = (idx >> 5) * 255 // 7, idx & 31
        elif fmt == 6:   # (5 bits of alpha, 3 of colour)
            alpha, idx = (idx >> 3) * 255 // 31, idx & 7
        col = self.colours(pal_at, 256)
        out[..., :3], out[..., 3] = col[np.minimum(idx, len(col) - 1)], alpha
        return out

    def blocks(self, w, h, at, pal_at):
        """Format 5: 4x4 blocks of 2-bit texels, each with its own 4 colours."""
        n = w * h // 16
        texels = np.frombuffer(self.b, "<u4", n, self.data4 + at)
        info = np.frombuffer(self.b, "<u2", n, self.info4 + at // 2)
        col = self.colours(pal_at, (len(self.b) - pal_at) // 2).astype(np.int32)
        base = (info & 0x3FFF).astype(np.int64) * 2
        c = [col[np.minimum(base + k, len(col) - 1)] for k in range(4)]
        mode = (info >> 14)[:, None]
        four = np.zeros((n, 4, 4), np.int32)
        four[:, 0, :3], four[:, 1, :3], four[:, :3, 3], four[:, 3, 3] = c[0], c[1], 255, np.where(mode[:, 0] >= 2, 255, 0)
        four[:, 2, :3] = np.where(mode == 1, (c[0] + c[1]) // 2, np.where(mode == 3, (c[0] * 5 + c[1] * 3) // 8, c[2]))
        four[:, 3, :3] = np.where(mode == 3, (c[0] * 3 + c[1] * 5) // 8, np.where(mode == 2, c[3], 0))
        idx = np.stack([texels >> (2 * k) & 3 for k in range(16)], -1)
        px = four[np.arange(n)[:, None], idx].astype(np.uint8)                        # n x 16 x 4
        return px.reshape(h // 4, w // 4, 4, 4, 4).transpose(0, 2, 1, 3, 4).reshape(h, w, 4)


def block(b, name):
    """The place of a block ("MDL0", "TEX0") in a Nitro file, None without it."""
    if len(b) < 0x14 or b[:4] not in (b"BMD0", b"BTX0"):
        return None
    n = struct.unpack_from("<H", b, 0xE)[0]
    for at in struct.unpack_from(f"<{n}I", b, 0x10):
        if b[at:at + 4] == name:
            return at
    return None


# --- models -----------------------------------------------------------------------------------------------------
class Model:
    """The first model of a BMD0 file: `materials` [Material] and `faces`: per material its triangles, (n x 3 x 3
    places, n x 3 x 2 texels, n x 3 x 3 colours)."""

    def __init__(self, b):
        self.b, self.faces, self.materials = b, [], []
        at = block(b, b"MDL0")
        models = nitro_dict(b, at + 8) if at is not None else []
        if not models:
            return
        m = self.m = at + struct.unpack_from("<I", models[0][1])[0]
        _, sbc, mat, shp = struct.unpack_from("<4I", b, m)
        self.up = struct.unpack_from("<i", b, m + 0x1C)[0] / FX
        nodes = nitro_dict(b, m + 0x40)
        self.nodes = [self.node(m + 0x40 + struct.unpack_from("<I", e)[0]) for _, e in nodes]
        self.read_materials(m + mat)
        shapes = [m + shp + struct.unpack_from("<I", e)[0] for _, e in nitro_dict(b, m + shp)]
        self.lists = []
        for s in shapes:
            dl, size = struct.unpack_from("<II", b, s + 8)
            self.lists.append(b[s + dl:s + dl + size])
        self.play(m + sbc)

    def node(self, at):
        """A node's 4x4 matrix (row vectors: place @ matrix)."""
        flag, first = struct.unpack_from("<Hh", self.b, at)
        at += 4
        out = np.eye(4)
        if not flag & 1:
            out[3, :3] = np.array(struct.unpack_from("<3i", self.b, at)) / FX
            at += 12
        rot = np.eye(3)
        if not flag & 2:
            if flag & 8:   # (a turn round one axis: its two figures)
                a, c = (v / FX for v in struct.unpack_from("<2h", self.b, at))
                at += 4
                k = flag >> 4 & 15
                rot = np.zeros((3, 3))
                i, j = k // 3, k % 3
                rot[i, j] = -1 if flag & 0x100 else 1
                r, q = [v for v in range(3) if v != i], [v for v in range(3) if v != j]
                rot[r[0], q[0]], rot[r[0], q[1]] = a, c
                rot[r[1], q[0]], rot[r[1], q[1]] = -c if flag & 0x200 else c, -a if flag & 0x400 else a
            else:
                v = struct.unpack_from("<8h", self.b, at)
                at += 16
                rot = np.array((first, *v)).reshape(3, 3) / FX
        if not flag & 4:
            rot = np.diag(np.array(struct.unpack_from("<3i", self.b, at)) / FX) @ rot
        out[:3, :3] = rot
        return out

    def read_materials(self, at):
        b = self.b
        tex, pal = struct.unpack_from("<HH", b, at)
        for _, e in nitro_dict(b, at + 4):
            p = at + struct.unpack_from("<I", e)[0]
            diff, _, poly, _, par = struct.unpack_from("<5I", b, p + 4)
            flag, w, h = struct.unpack_from("<3H", b, p + 0x1E)
            self.materials.append({"tex": None, "pal": None, "diffuse": diff & 0x7FFF, "own": diff >> 15 & 1,
                                   "alpha": poly >> 16 & 31, "cull": poly >> 6 & 3, "wrap": par >> 16 & 15, "size": (w, h),
                                   "lights": poly & 15, "matrix": self.texture_matrix(p + 0x2C, flag, w, h)})
        for key, d in (("tex", tex), ("pal", pal)):
            for name, e in nitro_dict(b, at + d):
                o, n = struct.unpack_from("<HB", e)
                for i in b[at + o:at + o + n]:
                    if i < len(self.materials):
                        self.materials[i][key] = name

    def texture_matrix(self, at, flag, w, h):
        """(scale s, t, move s, t) of a material's texture (its turn is left out: none seen on a map)."""
        s, move = (1.0, 1.0), (0.0, 0.0)
        if flag & 1:
            if not flag & 2:
                s = tuple(v / FX for v in struct.unpack_from("<2i", self.b, at))
                at += 8
            if not flag & 4:
                at += 4
            if not flag & 8:
                move = tuple(v / FX for v in struct.unpack_from("<2i", self.b, at))
        return s[0], s[1], -move[0] * w * s[0], move[1] * h * s[1]

    def play(self, at):
        """The model's own list of commands: which node's matrix, which material, which shape."""
        b, stack, now, mat = self.b, {}, np.eye(4), 0
        k = 1.0
        for _ in range(20000):
            op = b[at]
            at += 1
            code, more = op & 31, op >> 5
            if code == 1:
                return
            if code == 0:
                continue
            if code == 2:
                at += 2
            elif code == 3:
                now = stack.get(b[at], now)
                at += 1
            elif code == 4:
                mat = b[at]
                at += 1
            elif code == 5:
                self.shape(b[at], mat, now, stack, k)
                at += 1
            elif code == 6:
                n = b[at]
                at += 3
                keep = b[at] if more & 1 else None
                at += more & 1
                if more & 2:
                    now = stack.get(b[at], now)
                    at += 1
                if n < len(self.nodes):
                    now = self.nodes[n] @ now
                if keep is not None:
                    stack[keep] = now
            elif code in (7, 8):
                at += 1 + (more & 1) + (more >> 1 & 1)
            elif code == 9:
                at += 2 + 3 * b[at + 1]
            elif code == 10:
                at += 8
            elif code == 11:
                k = 1.0 if more & 1 else self.up
            elif code in (12, 13):
                at += 2
            else:
                return

    def shape(self, n, mat, now, stack, k):
        """A shape's display list: its triangles in material `mat`."""
        if n >= len(self.lists) or mat >= len(self.materials):
            return
        d, at = self.lists[n], 0
        m = self.materials[mat]
        white = rgb555(np.array([m["diffuse"]]))[0] / 255 if m["own"] else np.ones(3)
        colour, st, v = tuple(white), (0.0, 0.0), [0, 0, 0]
        kind, run, places, texels, colours = 0, [], [], [], []
        mats, used = [now], 0
        where = []

        def close():
            if kind == 0:
                tri = [(i, i + 1, i + 2) for i in range(0, len(run) - 2, 3)]
            elif kind == 1:
                tri = [t for i in range(0, len(run) - 3, 4) for t in ((i, i + 1, i + 2), (i, i + 2, i + 3))]
            elif kind == 2:
                tri = [(i, i + 1, i + 2) if i % 2 == 0 else (i + 1, i, i + 2) for i in range(len(run) - 2)]
            else:
                tri = [t for i in range(0, len(run) - 3, 2) for t in ((i, i + 1, i + 3), (i, i + 3, i + 2))]
            for t in tri:
                for i in t:
                    p, s, c, w = run[i]
                    places.append(p)
                    texels.append(s)
                    colours.append(c)
                    where.append(w)

        def ten(x):
            return (x & 1023) - ((x & 512) << 1)

        def half(x):
            return (x & 0xFFFF) - ((x & 0x8000) << 1)
        while at + 4 <= len(d):
            ops = d[at:at + 4]
            at += 4
            for op in ops:
                size = WORDS.get(op, 0)
                if at + 4 * size > len(d):
                    at = len(d)
                    break
                w = struct.unpack_from(f"<{size}I", d, at) if size else ()
                at += 4 * size
                if op == 0x40:
                    kind, run = w[0] & 3, []
                elif op == 0x41:
                    close()
                    run = []
                elif op == 0x14:
                    if w[0] & 31 in stack:
                        mats.append(stack[w[0] & 31])
                        used = len(mats) - 1
                elif op == 0x20:
                    colour = tuple((w[0] >> s & 31) / 31 for s in (0, 5, 10))
                elif op == 0x21:
                    colour = (1.0, 1.0, 1.0)   # (lit by the hour's light: ds_photo.relit)
                elif op == 0x22:
                    st = half(w[0]) / 16, half(w[0] >> 16) / 16
                elif 0x23 <= op <= 0x28:
                    if op == 0x23:
                        v = [half(w[0]), half(w[0] >> 16), half(w[1])]
                    elif op == 0x24:
                        v = [ten(w[0] >> s) * 64 for s in (0, 10, 20)]
                    elif op == 0x28:
                        v = [a + ten(w[0] >> s) for a, s in zip(v, (0, 10, 20))]
                    else:
                        i, j = {0x25: (0, 1), 0x26: (0, 2), 0x27: (1, 2)}[op]
                        v = list(v)
                        v[i], v[j] = half(w[0]), half(w[0] >> 16)
                    run.append((tuple(v), st, colour, used))
        if not places:
            return
        p = np.array(places, np.float64) / FX * k
        p = np.concatenate([p, np.ones((len(p), 1))], 1)
        out, where = np.empty((len(p), 3)), np.array(where)
        for i, mx in enumerate(mats):
            on = where == i
            out[on] = (p[on] @ mx)[:, :3]
        a, c, mx, my = m["matrix"]
        t = np.array(texels, np.float64) * (a, c) + (mx, my)
        self.faces.append((mat, out.reshape(-1, 3, 3), t.reshape(-1, 3, 2), np.array(colours).reshape(-1, 3, 3)))


# --- drawing ----------------------------------------------------------------------------------------------------
class Scene:
    """Triangles of several models, their textures in one array; `draw` makes the picture."""

    def __init__(self):
        self.parts, self.texels, self.size, self.known = [], [], 0, {}

    def texture(self, image, wrap):
        """The number of a texture (its place, width, height, repeats)."""
        key = id(image), wrap
        if key not in self.known:
            h, w = image.shape[:2]
            self.known[key] = (self.size, w, h, wrap)
            self.texels.append(image.reshape(-1, 4))
            self.size += w * h
        return self.known[key]

    def add(self, model, sets, move=(0, 0, 0), turn=None, scale=(1, 1, 1)):
        """A model put in the scene, its textures looked for in `sets` ([Textures])."""
        for mat, p, t, c in model.faces:
            m = model.materials[mat]
            image = next((im for s in sets if m["tex"] and (im := s.image(m["tex"], m["pal"])) is not None), None)
            if image is None or not m["alpha"]:
                if m["tex"] or not m["alpha"]:   # (a texture that is not there, a shape only drawn as wires)
                    continue
                image = WHITE
            p = p * scale
            if turn is not None:
                p = p @ turn
            self.parts.append((p + move, t, c, self.texture(image, m["wrap"]), m["alpha"], m["cull"]))

    def draw(self, box, height, k, lean):
        """The scene seen from the south, high up: (height x width x 3 colours, the ground heights seen, seen).
        box: x0, z0, x1 of the picture (units), k: pixels a unit; a point (x, y, z) is drawn at (x, z - y * lean), what
        is nearer to the camera over the rest. Clear textures are mixed over what is under them."""
        x0, z0, x1 = box
        w, h = int(round((x1 - x0) * k)), height
        n = [len(p[0]) for p in self.parts]
        blank = np.zeros((h, w, 3)), np.full((h, w), np.nan), np.zeros((h, w), bool)
        if not sum(n):
            return blank
        pts = np.concatenate([p[0] for p in self.parts])
        st, col = np.concatenate([p[1] for p in self.parts]), np.concatenate([p[2] for p in self.parts])
        rep = [np.repeat([p[3][i] for p in self.parts], n) for i in range(4)]
        solid = np.repeat([p[4] for p in self.parts], n) / 31
        solid[solid == 0] = 1
        sx, sy = (pts[..., 0] - x0) * k, (pts[..., 2] - pts[..., 1] * lean - z0) * k
        near = pts[..., 1] + pts[..., 2] * lean          # (along the way to the camera: up and south)
        area = (sx[:, 1] - sx[:, 0]) * (sy[:, 2] - sy[:, 0]) - (sx[:, 2] - sx[:, 0]) * (sy[:, 1] - sy[:, 0])
        # (front faces turn one way, back ones the other: "cull" says which are drawn)
        cull = np.repeat([p[5] for p in self.parts], n)
        lo_x, hi_x = np.floor(sx.min(1) - .5).clip(0, w).astype(int), np.ceil(sx.max(1) + .5).clip(0, w).astype(int)
        lo_y, hi_y = np.floor(sy.min(1) - .5).clip(0, h).astype(int), np.ceil(sy.max(1) + .5).clip(0, h).astype(int)
        ok = (np.abs(area) > 1e-6) & (hi_x > lo_x) & (hi_y > lo_y) & np.where(area > 0, cull & 1, cull & 2).astype(bool)
        tri = np.flatnonzero(ok)
        if not len(tri):
            return blank
        bw, bh = (hi_x - lo_x)[tri], (hi_y - lo_y)[tri]
        count = bw * bh
        f = np.repeat(tri, count)
        i = np.arange(len(f)) - np.repeat(np.cumsum(count) - count, count)
        px, py = lo_x[f] + i % np.repeat(bw, count), lo_y[f] + i // np.repeat(bw, count)
        ux, uy = px + .5, py + .5
        b1 = ((ux - sx[f, 0]) * (sy[f, 2] - sy[f, 0]) - (sx[f, 2] - sx[f, 0]) * (uy - sy[f, 0])) / area[f]
        b2 = ((sx[f, 1] - sx[f, 0]) * (uy - sy[f, 0]) - (ux - sx[f, 0]) * (sy[f, 1] - sy[f, 0])) / area[f]
        b0 = 1 - b1 - b2
        inside = (b0 >= -1e-9) & (b1 >= -1e-9) & (b2 >= -1e-9)
        f, px, py, b0, b1, b2 = (v[inside] for v in (f, px, py, b0, b1, b2))

        def mix(v):
            return v[f, 0] * b0 + v[f, 1] * b1 + v[f, 2] * b2
        s, t = np.floor(mix(st[..., 0])).astype(np.int64), np.floor(mix(st[..., 1])).astype(np.int64)
        at, tw, th, wrap = (r[f] for r in rep)
        s, t = repeat(s, tw, wrap & 1, wrap & 4), repeat(t, th, wrap & 2, wrap & 8)
        tex = np.concatenate(self.texels)[at + t * tw + s].astype(np.float64)
        alpha = tex[:, 3] / 255 * solid[f]
        rgb = tex[:, :3] * np.stack([mix(col[..., c]) for c in range(3)], -1)
        depth, y = mix(near), mix(pts[..., 1])
        keep = alpha > 0.03
        rgb, alpha, depth, y, cell = rgb[keep], alpha[keep], depth[keep], y[keep], (py * w + px)[keep]
        order = np.lexsort((depth, cell))[::-1]      # (each pixel's: the nearest first)
        rgb, alpha, y, cell = rgb[order], alpha[order], y[order], cell[order]
        out, left = np.zeros((w * h, 3)), np.ones(w * h)
        low, seen = np.full(w * h, np.nan), np.zeros(w * h, bool)
        while len(cell):   # (one layer of every pixel at a time, until each is opaque)
            first = np.ones(len(cell), bool)
            first[1:] = cell[1:] != cell[:-1]
            c, a = cell[first], np.where(alpha[first] > 0.97, 1.0, alpha[first])
            out[c] += rgb[first] * (a * left[c])[:, None]
            new = c[~seen[c]]
            low[new], seen[new] = y[first][~seen[c]], True
            left[c] *= 1 - a
            on = ~first & (left[cell] > 0.02)
            rgb, alpha, y, cell = rgb[on], alpha[on], y[on], cell[on]
        some = left < 1
        out[some] /= (1 - left[some])[:, None]
        return out.reshape(h, w, 3), low.reshape(h, w), seen.reshape(h, w)


def repeat(v, size, again, flip):
    """Texels past a texture's edge: held at it, repeated, or turned over every other time."""
    turn = np.where(flip.astype(bool) & (v // size % 2 == 1), size - 1 - v % size, v % size)
    return np.where(again.astype(bool), turn, v.clip(0, size - 1))


WHITE = np.full((8, 8, 4), 255, np.uint8)

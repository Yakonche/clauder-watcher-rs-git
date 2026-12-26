"""The window's minimap of a DS game (`ds_full_map`, `matrix_exits`) and the player's head drawn on it
(`ds_player_icon`), Gen 4 and 5. Split out of ram4.py, which re-exports it."""
import collections
import struct

import numpy as np

import games
import mapart


# --- the window's minimap of a DS game (full_map: Gen 1 / 3's form, built from walk_grid) -----------------------
# The 3D maps have no cheap colour per tile: one plain colour per kind of tile, by the kind of zone (its header: map
# type, Diamond / Pearl / Platinum +0x16 & 0x7F, HeartGold / SoulSilver +0x15 & 0x0F: 1 town, 2 route, 3 cave or
# dungeon, 4 building; Gen 5 zone +0x1E & 0x0F: 0 outside, 1 building, 2 gate, 3 cave; checked against the place
# names of every map of the French Platinum, Diamond, HeartGold, Black and Black 2).
DS_SPACES = {"outside": (("sol / chemin", 0x8fb56a), ("obstacle", 0x2f5a35)),
             "building": (("sol", 0xc9b48e), ("mur / meuble", 0x6f6560)),
             "cave": (("sol de grotte", 0x9c8366), ("paroi rocheuse", 0x5e4e40))}
# walk_grid's other characters: (row letter, label, colour); ice and bridges ('i', '=': walked on) are '.' in the rows
# ('=' in server.map_view is the Acro Bike's rail), with their own label and colour
DS_MARKS = {'"': ('"', "hautes herbes", 0x3f8f3a), "~": ("~", "eau", 0x3d7cc9), "i": (".", "glace", 0xbfe3ee),
            ",": (".", "boue", 0x6b6a4a), ":": (".", "boue profonde", 0x4f5540),
            "%": ('"', "hautes herbes (boue profonde)", 0x3a7038), "=": (".", "pont", 0xa57c4f), ">": (">", "rebord (saut →)", 0xb48c5c),
            "<": ("<", "rebord (saut ←)", 0xb48c5c), "^": ("^", "rebord (saut ↑)", 0xb48c5c),
            "v": ("v", "rebord (saut ↓)", 0xb48c5c)}
DS_DOOR, DS_OUTSIDE = 0x8a6a4a, "hors carte"
VOID = 8   # (a photographed tile no brighter than this in any channel: the black void round a room)


def ds_full_map(reader, ident, grid, me, objects, dest, exits, space, photo=None):
    """full_map for the DS readers, from walk_grid's tiles: {"rows", "warps", "exits", "objects", "colors", "kinds",
    "labels", "bridges", "origin"}. The part shown: outdoors the loaded pieces, elsewhere the whole room or cave as drawn
    (ds_map_base's `solid`); its colours not known yet, play4.map_view's part (what the player can reach without crossing a
    wall, one tile around: a room's piece is mostly walls). Rows / colors / kinds
    start at "origin" (x0, y0), the part's first tile (Gen 1 / 3 have none: (0, 0)); warps, bridges, objects keep map
    coordinates: outdoors they run on over the whole matrix (Route 204 at y 672..735 in Platinum). A tile of the part
    not loaded is a space (colour 0, label "hors carte").
    ident: what the map's tiles depend on besides grid (the map), for the cache; dest(x, y): where a 'D' leads (a
    name); objects: map_objects() ('N' in the rows); exits: {"nord" / "sud" / "ouest" / "est": place};
    space: a DS_SPACES key; photo: {(x, y): 0xRRGGBB} the tiles' real colours where known (ds_ground: drawn from the
    ROM; ds_photo: seen on the top screen), over the plain ones. Also "player_icon": reader.player_icon(), the PNG of
    the player's head (None unknown)."""
    if not grid or me not in grid:   # (server.map_view puts '@' at the player's x, y: his row must be a whole one)
        return None
    # (indoors, the tiles photographed black: the void round a room, walkable in its piece's collision data; the part
    # shown stops there, else it ran through a gap in the walls over the whole empty piece: Lucio's room, 32 x 32)
    void = frozenset(p for p, c in photo.items() if max(c >> 16, (c >> 8) & 255, c & 255) <= VOID) \
        if photo and space != "outside" else frozenset()
    solid = photo.keys() - void if photo and space != "outside" else frozenset()
    key = (ident, space, len(grid), next(iter(grid)), hash(tuple(grid.values())), void, len(solid))
    cached = getattr(reader, "_full_map", None)
    if not (cached and cached[0] == key and me in cached[1]):
        reader._full_map = cached = ds_map_base(key, grid, me, dest, space, void, solid)
    base = cached[2]
    x0, x1, y0, y1 = base["box"]
    rows = list(base["rows"])
    shown = [o for o in objects if x0 <= o["x"] <= x1 and y0 <= o["y"] <= y1]
    for o in shown:   # (people, items and things: 'N', told apart by "objects"; map coordinates, rows from origin)
        y, x = o["y"] - y0, o["x"] - x0
        rows[y] = rows[y][:x] + "N" + rows[y][x + 1:]
    try:   # (the window draws the player's head instead of a dot: a picture missing must not lose the map)
        icon = reader.player_icon()
    except Exception:  # noqa: BLE001
        icon = None
    colours = base["colors"]
    if photo:
        colours = [list(c) for c in colours]
        for (x, y), rgb in photo.items():
            if x0 <= x <= x1 and y0 <= y <= y1 and rows[y - y0][x - x0] != " ":
                colours[y - y0][x - x0] = rgb
        if any(p not in photo for p in grid):
            photo_gaps(photo, colours, rows, x0, y0)
    return {**{k: v for k, v in base.items() if k != "box"}, "rows": rows, "colors": colours, "objects": shown,
            "exits": exits, "player_icon": icon}


def photo_gaps(photo, colours, rows, x0, y0):
    """The tiles never photographed among photographed ones (a character always stands there): the mean colour of
    their photographed neighbours (at least 3 of the 8), so no plain square shows in the middle of the real ones."""
    around = ((-1, -1), (0, -1), (1, -1), (-1, 0), (1, 0), (-1, 1), (0, 1), (1, 1))
    gaps = {(x + a, y + b) for x, y in photo for a, b in around} - photo.keys()
    h, w = len(rows), len(rows[0]) if rows else 0
    for gx, gy in gaps:
        x, y = gx - x0, gy - y0
        if not (0 <= y < h and 0 <= x < w) or rows[y][x] == " ":
            continue
        near = [photo[(gx + a, gy + b)] for a, b in around if (gx + a, gy + b) in photo]
        if len(near) >= 3:
            colours[y][x] = ((sum(c >> 16 for c in near) // len(near)) << 16
                             | (sum((c >> 8) & 255 for c in near) // len(near)) << 8
                             | sum(c & 255 for c in near) // len(near))


def ds_map_base(key, grid, me, dest, space, void=frozenset(), solid=frozenset()):
    """ds_full_map's cached part, (key, the tiles reached, base): the rows, colours, kinds, labels, warps and bridges
    of the part shown (its box: "box"), the objects and the player's head left for each call. void: tiles not
    walked into when finding what the player reaches (seen black on the top screen), shown as they are. solid: the
    tiles known to show something: inside, the part shown is the whole room, its walls and what is out of reach too
    (an Elite Four room's lava, the back of a counter), as far as they touch each other."""
    # (outdoors all the loaded pieces: beyond what is reached are trees, cliffs, the next routes' edges)
    useful, todo = (set(grid), []) if space == "outside" else ({me}, [me])
    while todo:
        x, y = todo.pop()
        for n in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if n not in useful and grid.get(n, "#") != "#" and n not in void:
                useful.add(n)
                todo.append(n)
    # (a tile more than what is reached: its walls; not needed when every tile is known)
    edge = 0 if me in solid and all(p in solid or p in void for p in grid) else 1
    todo = list(useful) if me in solid else []
    while todo:
        x, y = todo.pop()
        for n in ((x + a, y + b) for a in (-1, 0, 1) for b in (-1, 0, 1)):
            if n in solid and n not in useful and n in grid:
                useful.add(n)
                todo.append(n)
    gx, gy = [p[0] for p in grid], [p[1] for p in grid]
    x0, x1 = max(min(p[0] for p in useful) - edge, min(gx), 0), min(max(p[0] for p in useful) + edge, max(gx))
    y0, y1 = max(min(p[1] for p in useful) - edge, min(gy), 0), min(max(p[1] for p in useful) + edge, max(gy))
    label = mapart.Labels()
    out_k = label(DS_OUTSIDE)
    (floor_word, floor_rgb), (wall_word, wall_rgb) = DS_SPACES[space]
    marks = {".": (".", floor_word, floor_rgb), "#": ("#", wall_word, wall_rgb), **DS_MARKS}
    if not {",", ":", "%"}.isdisjoint(grid.values()):
        marks['"'] = ('"', "hautes herbes (marais)", DS_MARKS['"'][2])
    look = {}   # (a character's row letter, label index, colour: only the labels used get a number)

    def seen(c):
        if c not in look:
            ch, word, rgb = marks.get(c, marks["."])
            look[c] = (ch, label(word), rgb)
        return look[c]
    rows, colours, kinds, warps, bridges = [], [], [], [], []
    # (rows / colors / kinds start at "origin": the part alone; the window and server.map_view add it back.
    # From (0, 0) the overworld's padding made a peek 60-700 KB)
    w = x1 - x0 + 1
    for y in range(y0, y1 + 1):
        row, col, kind = [" "] * w, [0] * w, [out_k] * w
        for x in range(x0, x1 + 1):
            c = grid.get((x, y))
            if c is None:
                continue
            i = x - x0
            if c == "D":
                name = dest(x, y)
                warps.append((x, y, name))
                row[i], kind[i], col[i] = "D", label(f"passage → {name}"), DS_DOOR
                continue
            if c == "=":
                bridges.append((x, y))
            row[i], kind[i], col[i] = look[c] if c in look else seen(c)
        rows.append("".join(row))
        colours.append(col)
        kinds.append(kind)
    base = {"rows": rows, "warps": warps, "colors": colours, "kinds": kinds, "labels": label.names,
            "bridges": bridges, "origin": (x0, y0), "box": (x0, x1, y0, y1)}
    return key, useful, base


def matrix_exits(width, height, ids, start, name_of):
    """{"nord" / "sud" / "ouest" / "est": place} of an outdoor matrix (the towns and routes of a DS game are pieces of
    one matrix, walked across with no door): the pieces of the player's place (those of its name joined to the piece
    `start`), and on each side the place most of the pieces beside them belong to."""
    own = name_of(ids[start])
    if not own:
        return {}
    mine, todo = {start}, [start]
    while todo:
        k = todo.pop()
        i, j = k % width, k // width
        for a, b in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            n = (j + b) * width + i + a
            if 0 <= i + a < width and 0 <= j + b < height and n not in mine and name_of(ids[n]) == own:
                mine.add(n)
                todo.append(n)
    out = {}
    for side, (a, b) in (("nord", (0, -1)), ("sud", (0, 1)), ("ouest", (-1, 0)), ("est", (1, 0))):
        count = side_places(width, height, ids, mine, own, name_of, a, b)
        if count:
            out[side] = count.most_common(1)[0][0]
    return out


def side_places(width, height, ids, mine, own, name_of, a, b):
    """matrix_exits' count of the places (own left out) of the pieces beside `mine` on the side (a, b)."""
    count = collections.Counter()
    for k in mine:
        i, j = k % width + a, k // width + b
        if not (0 <= i < width and 0 <= j < height and j * width + i not in mine):
            continue
        name = name_of(ids[j * width + i])
        if name and name != own:
            count[name] += 1
    return count


# --- the player's head (the minimap draws it instead of a dot) ------------------------------------------------
# {family: ((the boy, his walking sprite id), (the girl, hers))}: the head is always the walking sprite's (the
# same head on a bike, surfing, fishing...); the reader's `who(sprite id)` tells which of the two a sprite is
DS_PLAYERS = {"dp": (("lucas", 0), ("dawn", 97)), "pt": (("lucas", 0), ("dawn", 97)),
              "hgss": (("ethan", 0), ("lyra", 97)), "bw": (("hilbert", 1), ("hilda", 4)),
              "b2w2": (("nate", 231), ("rosa", 240))}
# the walking sprite's frames (32x32, in the order of their numbers): `per` frames a facing (up, down, left, right:
# every facing has its own frames, none mirrored), the first one standing; the head = the opaque rows from the
# top down to row `chin` (Gen 4's faces end on row 21, Gen 5's on row 19), then one row more (the chin / throat) cut
# to the face's width: the owner wants the chin, not the shoulders, hands or bag (ds_head)
DS_FRAMES = {4: (4, 21), 5: (3, 19)}
DS_DIRS = ("up", "down", "left", "right")


def ds_head(frame, chin):
    """The head of a standing frame (RGBA): its opaque rows from the top to row `chin`, and the row under it kept
    only within row `chin`'s opaque width (the chin / throat, not what is beside it), cut to their opaque columns;
    None for an empty frame."""
    rows = np.flatnonzero(frame[..., 3].any(1))
    if not len(rows):
        return None
    part = frame[rows[0]:max(chin + 2, rows[0] + 8)].copy()
    k = chin - rows[0]
    span = np.flatnonzero(part[k, :, 3]) if 0 <= k < len(part) - 1 else []
    if len(span):
        part[k + 1:, :span[0]] = 0
        part[k + 1:, span[-1] + 1:] = 0
    cols = np.flatnonzero(part[..., 3].any(0))
    return part[:, cols[0]:cols[-1] + 1]


def ds_heads(reader, who, walk):
    """{facing: path} of `who`'s four heads, data/icons/<game>/player/<who>-<facing>.png, written from the ROM once
    (`reader.sprite_frames(walk)`: the walking sprite's frames); {} when they cannot be made."""
    folder = games.DATA / "icons" / reader.name / "player"
    paths = {d: folder / f"{who}-{d}-h3.png" for d in DS_DIRS}   # ("-h3": the crop with the chin; older ones unused)
    if not all(p.exists() for p in paths.values()):
        from PIL import Image
        per, chin = DS_FRAMES[reader.gen]
        frames = reader.sprite_frames(walk)
        if len(frames) < 4 * per:
            return {}
        folder.mkdir(parents=True, exist_ok=True)
        for k, d in enumerate(DS_DIRS):
            head = ds_head(frames[per * k], chin)
            if head is None:
                return {}
            tmp = paths[d].with_suffix(".tmp")   # (whole files only: the window may read one meanwhile)
            Image.fromarray(np.ascontiguousarray(head), "RGBA").save(tmp, format="PNG")
            tmp.replace(paths[d])
    return {d: str(p) for d, p in paths.items()}


def ds_player_icon(reader):
    """Path of the PNG of the player's head as the game draws him now, looking where he looks; None when not known
    (not on a map). `reader.player_sprite()`: (sprite id, facing) of the player now; a sprite that is not one of the
    character's keeps the last character seen (a scene's pose)."""
    got = reader.player_sprite()
    if not got:
        return None
    gfx, facing = got
    who = reader.who(gfx) or getattr(reader, "_who", None)
    if not who or facing not in DS_DIRS:
        return None
    reader._who = who
    heads = reader.__dict__.setdefault("_heads", {})
    if who not in heads:
        walk = dict(DS_PLAYERS[reader.family])[who]
        try:
            heads[who] = ds_heads(reader, who, walk)
        except (OSError, ValueError, struct.error, IndexError, KeyError):
            heads[who] = {}
    return heads[who].get(facing)

"""Minimap colours and labels: the real colour of every map cell (average of its pixels, from the game's own
tile graphics and palettes) and what the cell is, in French, for the window's minimap (hover = label).

Gen 3: metatiles of the map's two tilesets (ROM: LZ77 tiles, palettes, metatile tables) drawn bottom layer then
top layer. Gen 1: the tileset's tiles in VRAM, four per cell, coloured like the screen.
"""
import numpy as np

# --- labels ---------------------------------------------------------------------------------------
# metatile behaviours (pret include/constants/metatile_behaviors.h); 0x00 NORMAL falls back on collision/colour
_SHARED = {
    0x02: "hautes herbes", 0x08: "sol de grotte", 0x0B: "sol (rencontres)", 0x0C: "montagne",
    0x10: "eau (étang)", 0x12: "eau profonde", 0x13: "cascade", 0x15: "mer", 0x16: "flaque",
    0x17: "eau peu profonde", 0x21: "sable", 0x22: "algues", 0x26: "glace fine", 0x27: "glace fissurée",
    0x28: "source chaude", 0x61: "échelle", 0x62: "passage →", 0x63: "passage ←", 0x64: "passage ↑",
    0x65: "passage ↓", 0x69: "porte", 0x6A: "escalator (monte)", 0x6B: "escalator (descend)",
    0x80: "comptoir", 0x83: "PC", 0x85: "carte de la région", 0x86: "télévision", 0x8F: "questionnaire",
    0x40: "tapis roulant →", 0x41: "tapis roulant ←", 0x42: "tapis roulant ↑", 0x43: "tapis roulant ↓",
    0x44: "sol glissant →", 0x45: "sol glissant ←", 0x46: "sol glissant ↑", 0x47: "sol glissant ↓",
    0x50: "courant →", 0x51: "courant ←", 0x52: "courant ↑", 0x53: "courant ↓",
    0x38: "rebord (saut →)", 0x39: "rebord (saut ←)", 0x3A: "rebord (saut ↑)", 0x3B: "rebord (saut ↓)",
    **{b: "bord infranchissable" for b in range(0x30, 0x38)},
}
EMERALD = {
    **_SHARED, 0x03: "herbes très hautes", 0x06: "sable profond", 0x07: "herbe rase", 0x09: "hautes herbes",
    0x0A: "sol (course interdite)", 0x0F: "trou", 0x11: "eau profonde", 0x14: "eau profonde",
    0x19: "eau (plongée impossible)", 0x1B: "escalier", 0x1C: "entrée de grotte", 0x20: "glace",
    0x24: "herbe cendrée", 0x25: "sable (traces de pas)", 0x2A: "algues", 0x2B: "sous un pont",
    0x3C: "rebord (saut ↗)", 0x3D: "rebord (saut ↖)", 0x3E: "rebord (saut ↘)", 0x3F: "rebord (saut ↙)",
    0x60: "porte", 0x66: "sol fissuré (trou)", 0x67: "téléporteur", 0x68: "téléporteur", 0x6C: "porte sous-marine",
    0x6D: "passage ↓", 0x6E: "passage ↓", **{b: "pont" for b in range(0x70, 0x80)},
    0x84: "ordinateur", 0x87: "mangeoire à Pokéblocs", 0x89: "machine à sous", 0x8A: "roulette",
    0x8B: "porte fermée", 0x8C: "porte", 0x8D: "porte", 0x8E: "panneau (chaussures de course)",
    **{b: "base secrète (emplacement)" for b in range(0x90, 0x9E)}, 0xA0: "terre à baies",
    **{b: "base secrète" for b in range(0xB0, 0xC8)}, 0xC0: "bord infranchissable", 0xC1: "bord infranchissable",
    0xD0: "pente boueuse", 0xD1: "pente bosselée", 0xD2: "sol fissuré", **{b: "rail (vélo)" for b in range(0xD3, 0xD7)},
    0xE0: "bibliothèque", 0xE1: "bibliothèque", 0xE2: "bibliothèque", 0xE3: "vase", 0xE4: "poubelle",
    0xE5: "étagère de magasin", 0xE6: "plan", 0xEA: "porte fermée",
}
FRLG = {
    **_SHARED, 0x0A: "sol (course interdite)", 0x11: "eau rapide", 0x19: "eau", 0x1B: "eau (piste cyclable)",
    0x20: "bouton (Force)", 0x23: "glace", 0x2A: "escalier de roche", 0x2B: "sable de grotte",
    0x54: "dalle tournante →", 0x55: "dalle tournante ←", 0x56: "dalle tournante ↑", 0x57: "dalle tournante ↓",
    0x58: "dalle d'arrêt", 0x60: "entrée de grotte", 0x66: "trou", 0x67: "téléporteur", 0x68: "téléporteur",
    0x6C: "escalier", 0x6D: "escalier", 0x6E: "escalier", 0x6F: "escalier", 0x71: "salle d'union",
    0x81: "bibliothèque", 0x82: "étagère de magasin", 0x84: "panneau", 0x87: "panneau (Centre Pokémon)",
    0x88: "panneau (Boutique)", 0x89: "placard", 0x8A: "cuisine", 0x8B: "commode", 0x8C: "en-cas",
    0x8D: "écran (Club Câble)", 0x8E: "records de combat", 0x90: "nourriture", 0x91: "panneau", 0x92: "panneau",
    0x93: "plans", 0x94: "tableau", 0x95: "machine", 0x96: "téléphone", 0x97: "ordinateur", 0x98: "affiche",
    0x99: "nourriture", 0x9A: "poubelle", 0x9B: "tasse", 0x9C: "hublot", 0x9D: "fenêtre", 0x9E: "lumières",
    0x9F: "outils", 0xA0: "machine", 0xA1: "jeu vidéo", 0xA2: "cambriolage", 0xA3: "écran",
    0xD0: "piste cyclable (pente)", 0xD1: "piste cyclable (herbe)",
}


def guess(blocked, rgb):
    """A cell with no special behaviour: what it most likely is, from whether it blocks and its colour."""
    r, g, b = (int(v) for v in rgb)
    if blocked:
        if g > r + 12 and g > b + 12:
            return "arbre / végétation"
        if b > r + 60 and b > g + 15:
            return "eau / obstacle"
        return "mur / obstacle"
    return "sol / chemin"


class Labels:
    """Distinct labels of one map, indexed (the window gets the list once and a small number per cell)."""

    def __init__(self):
        self.names, self.index = [], {}

    def __call__(self, text):
        if text not in self.index:
            self.index[text] = len(self.names)
            self.names.append(text)
        return self.index[text]


# --- Gen 3: metatile colours from the ROM ---------------------------------------------------------
def lz77(bus, addr):
    """GBA BIOS LZ77 (type 0x10) decompression of the data at addr."""
    head = bus.u32(addr)
    if head & 0xFF != 0x10:
        return b""
    size = head >> 8
    src = bus.bytes(addr + 4, size * 9 // 8 + 16)
    out = bytearray()
    i = 0
    while len(out) < size and i < len(src):
        flags = src[i]
        i += 1
        for bit in range(7, -1, -1):
            if len(out) >= size or i >= len(src):
                break
            if flags >> bit & 1:
                n = (src[i] >> 4) + 3
                back = ((src[i] & 0xF) << 8 | src[i + 1]) + 1
                i += 2
                for _ in range(n):
                    out.append(out[-back])
            else:
                out.append(src[i])
                i += 1
    return bytes(out[:size])


def gba_colours(raw):
    """BGR555 u16 little-endian -> (n, 3) RGB uint8."""
    c = np.frombuffer(raw, "<u2").astype(np.uint32)
    return (np.stack([c & 31, (c >> 5) & 31, (c >> 10) & 31], -1) * 255 // 31).astype(np.uint8)


class Gen3Art:
    """Average colour of each metatile of a (primary, secondary) tileset pair, cached."""

    def __init__(self, bus, frlg):
        self.bus, self.frlg = bus, frlg
        self.n_tiles = 640 if frlg else 512        # tiles of the primary tileset (VRAM order)
        self.n_meta = 640 if frlg else 512         # metatiles of the primary tileset
        self.n_pals = 7 if frlg else 6             # palettes of the primary tileset
        self.cache = {}

    def tiles(self, tileset, count):
        compressed = self.bus.u8(tileset)
        ptr = self.bus.u32(tileset + 4)
        if not 0x08000000 <= ptr < 0x0A000000:
            return np.zeros((count, 8, 8), np.uint8)
        raw = lz77(self.bus, ptr) if compressed else self.bus.bytes(ptr, count * 32)
        raw = raw[:count * 32].ljust(count * 32, b"\0")
        b = np.frombuffer(raw, np.uint8).reshape(count, 8, 4)
        return np.stack([b & 15, b >> 4], -1).reshape(count, 8, 8)  # low nibble = left pixel

    def colours(self, primary, secondary):
        key = (primary, secondary)
        if key in self.cache:
            return self.cache[key]
        bus = self.bus
        tiles = np.concatenate([self.tiles(primary, self.n_tiles), self.tiles(secondary, 1024 - self.n_tiles)])
        pals = np.zeros((16, 16, 3), np.uint8)
        for k in range(13):
            ts = primary if k < self.n_pals else secondary
            ptr = bus.u32(ts + 8)
            if 0x08000000 <= ptr < 0x0A000000:
                pals[k] = gba_colours(bus.bytes(ptr + 32 * k, 32))
        out = np.zeros((1024, 3), np.uint8)
        for ts, first, count in ((primary, 0, self.n_meta), (secondary, self.n_meta, 1024 - self.n_meta)):
            ptr = bus.u32(ts + 0xC)
            if not 0x08000000 <= ptr < 0x0A000000:
                continue
            e = np.frombuffer(bus.bytes(ptr, count * 16), "<u2").reshape(count, 8).astype(np.int32)
            t, hf, vf, pal = e & 0x3FF, e >> 10 & 1, e >> 11 & 1, e >> 12 & 15
            px = tiles[np.minimum(t, 1023)]                                  # (count, 8, 8, 8)
            px = np.where(hf[..., None, None] == 1, px[..., :, ::-1], px)
            px = np.where(vf[..., None, None] == 1, px[..., ::-1, :], px)
            rgb = pals[pal[..., None, None], px]                             # (count, 8, 8, 8, 3)
            bottom, top = rgb[:, :4], rgb[:, 4:]
            seen_top, seen_bottom = (px[:, 4:] != 0)[..., None], (px[:, :4] != 0)[..., None]
            cell = np.where(seen_top, top, np.where(seen_bottom, bottom, pals[0, 0]))
            out[first:first + count] = cell.reshape(count, -1, 3).mean(1).astype(np.uint8)
        self.cache[key] = out
        return out


# --- Gen 1: what each cell is, from the tileset's tile ids (pret tables + tiles identified by eye) --------------
OUTDOOR_TILESETS = {0, 3, 23}     # OVERWORLD, FOREST, PLATEAU
CAVE_TILESETS = {17}              # CAVERN
TREE_TILES = {0: {0x50}, 23: set()}          # round trees of the overworld tileset (FOREST: every obstacle is a tree)
CUT_TREE_TILES = {0: {0x3D}, 7: {0x50}}      # trees Cut removes (pret UsedCut)
ROCK_TILES = {0: {0x11}}                     # rocky cliffs of the overworld tileset
WATER_TILE = 0x14
FACING_LEDGE = {0x00: "v", 0x04: "^", 0x08: "<", 0x0C: ">"}  # SPRITE_FACING_* -> jump direction


def gen1_tables(rom, offset):
    """ROM tables of a Gen 1 game: ledge tiles (OVERWORLD only), tilesets with water, bookshelf/statue tiles.
    offset(sym) -> ROM offset."""
    ledges, i = {}, offset("LedgeTiles")
    while rom[i] != 0xFF and len(ledges) < 64:
        ledges.setdefault(rom[i + 2], FACING_LEDGE.get(rom[i], "v"))
        i += 4
    water, i = set(), offset("WaterTilesets")
    while rom[i] != 0xFF and len(water) < 32:
        water.add(rom[i])
        i += 1
    shelves, i = set(), offset("BookshelfTileIDs")
    while rom[i] != 0xFF and len(shelves) < 64:
        shelves.add((rom[i], rom[i + 1]))
        i += 3
    return {"ledges": ledges, "water": water, "shelves": shelves}


def gen1_cell(tables, tileset, tile, walkable, grass, counters):
    """(map character, label) of a Gen 1 cell from its collision tile (bottom left of the 16x16 cell)."""
    if tile == grass:
        return '"', "hautes herbes"
    if walkable:
        if tileset in CAVE_TILESETS:
            return ".", "sol de grotte"
        return ".", "sol / chemin" if tileset in OUTDOOR_TILESETS else "sol"
    if tileset == 0 and tile in tables["ledges"]:
        return tables["ledges"][tile], "rebord (saut " + {"v": "↓", "^": "↑", "<": "←", ">": "→"}[tables["ledges"][tile]] + ")"
    if tile == WATER_TILE and tileset in tables["water"]:
        return "~", "eau"
    if tile in CUT_TREE_TILES.get(tileset, ()):
        return "C", "petit arbre (Coupe)"   # (its own character: the agent and the minimap tell it from a tree)
    if tileset == 3 or tile in TREE_TILES.get(tileset, ()):
        return "T", "arbre"
    if tile in ROCK_TILES.get(tileset, ()):
        return "#", "rocher / falaise"
    if (tileset, tile) in tables["shelves"]:
        return "#", "étagère / statue"
    if tile in counters:
        return "#", "comptoir"
    if tileset in CAVE_TILESETS:
        return "#", "paroi rocheuse"
    return "#", "bâtiment / mur / clôture" if tileset in OUTDOOR_TILESETS else "mur / meuble"


# --- Gen 2: cell colours from the tiles in VRAM and the CGB BG palettes ----------------------------------------
def gen2_tiles(vram):
    """The 256 BG tiles of one VRAM bank, signed addressing as the overworld uses (LCDC bit 4 clear: ids 0x00-0x7F
    at 0x9000, 0x80-0xFF at 0x8800); vram = that bank's 0x8800-0x97FF bytes -> (256, 8, 8) colour indices."""
    raw = np.frombuffer(bytes(vram), np.uint8).reshape(256, 8, 2)
    raw = np.concatenate([raw[128:], raw[:128]])            # (0x9000 first: ids 0x00-0x7F)
    bits = (7 - np.arange(8)).astype(np.uint8)
    lo, hi = raw[..., 0:1] >> bits & 1, raw[..., 1:2] >> bits & 1
    return lo | hi << 1


def gen2_cell_colours(tiles, pals, attrs, blocks):
    """Average colour of each cell (2x2 tiles) of each block. tiles: (2, 256, 8, 8) colour indices of VRAM banks 0
    / 1 (gen2_tiles); pals: the 64 bytes of the 8 BG palettes (BGR555 little-endian, x 8 as PyBoy draws them);
    attrs[t] = (VRAM bank, palette, VRAM tile id) of block tile t (the tileset's palette map); blocks: the tileset's
    256 blocks of 4 x 4 tile ids. -> (256, 2, 2, 3) uint8, [block, row, column]."""
    c = np.frombuffer(bytes(pals), "<u2").astype(np.int32).reshape(8, 4)
    rgb = np.stack([c & 31, c >> 5 & 31, c >> 10 & 31], -1) * 8              # (8, 4, 3)
    bank, pal, vid = (np.array([a[k] for a in attrs]) for k in range(3))
    mean = rgb[pal[:, None, None], tiles[bank, vid]].reshape(256, 64, 3).mean(1)   # (tile, 3)
    b = np.frombuffer(bytes(blocks), np.uint8).reshape(256, 2, 2, 2, 2)    # block, row, tile row, column, tile col
    return mean[b].mean((2, 4)).astype(np.uint8)


# plausible colours of the Gen 2 cells when the screen cannot give the real ones (a menu, a battle, a fade)
GEN2_PLAIN = {
    "#": 0x6f7468, ".": 0xd8c8a0, '"': 0x4c9a48, "~": 0x3d7cc9, "D": 0x8c5a3c, "v": 0xb48c5c, "^": 0xb48c5c,
    "<": 0xb48c5c, ">": 0xb48c5c, "N": 0xd8c8a0,
}

# plausible colours of what the Game Boy shows in 4 greys
PLAUSIBLE = {
    "sol / chemin": 0xd9c89a, "sol": 0xc9b48e, "sol de grotte": 0x9c8366, "hautes herbes": 0x4c9a48,
    "arbre": 0x2f6b35, "petit arbre (Coupe)": 0x5a8f3c, "rocher / falaise": 0x8c6c50, "eau": 0x3d7cc9,
    "étagère / statue": 0x7c5a3c, "comptoir": 0xa8743f, "paroi rocheuse": 0x5e4e40,
    "bâtiment / mur / clôture": 0xa0928a, "mur / meuble": 0x6f6560,
}


def plausible(label, floor):
    if label.startswith("rebord"):
        return 0xb48c5c
    return PLAUSIBLE.get(label, floor)


def hex_rows(colours):
    """(h, w, 3) uint8 -> rows of 0xRRGGBB ints (JSON)."""
    c = colours.astype(np.uint32)
    return ((c[..., 0] << 16) | (c[..., 1] << 8) | c[..., 2]).tolist()

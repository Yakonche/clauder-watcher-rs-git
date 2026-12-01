"""`./g fouille`: the Underground's wall digging (Diamond / Pearl / Platinum, French and English) played by the engine.

A wall spot ("the wall is bulging a little: dig?") opens a 13 x 10 grid of rock over hidden objects; each tap of the
hammer or the pickaxe wears the rock and the wall's strength, the dig ends when every object is uncovered or the wall
caves in, and only the objects fully uncovered are kept. The agent cannot time taps nor see under the rock, so the
engine reads the wall in RAM and taps exactly where the objects are. Found by observation (no pokeplatinum sources on
disk), the same in the ROMs tried (Platinum FR / EN, Diamond FR / EN, Pearl FR):

- The Underground's manager is a heap block ("UD" 0x20 bytes before its data) of 0xA00 bytes, allocated when the
  player goes underground (and left behind on the surface: the map, number 2, tells). Its data B: +0x04 the dig
  screen (a pointer, 0 when no dig runs); +0x208 the wall spots that can be dug, 250 entries of 6 bytes (x u16, z u16,
  0xFF, id) sorted by z, a dug or free one x = z = 0xFFFF (no sparkle was seen on them in the screenshots taken: this
  list says where they are; each save has its own); +0x7E8 a pointer to the spot whose "dig?" question is up (0
  otherwise); +0x810 the wall's objects, 12 bytes each (a pointer to the object's shape record, kind u8, x u8, z u8, 0,
  u32); +0x8DC 13 x 10 bytes: the object (1-based index in that list) under each cell, 0 none; +0x95E 13 x 10 bytes:
  the rock layers left on each cell (0..6, 0 = dug through); +0x9E4 the tool (0 hammer, 1 pickaxe); +0x9E7 the wall's
  strength (196 at the start, the gauge at the top of the screen: the pickaxe takes 4, the hammer 8, 0 = the wall
  caves in); +0x9E8 the dig's state (0 digging, 2 over: the new wall is written a few frames after the screen, until
  then the last one's data is there).
- Kinds: below 60 an index in the ROM's 60 Underground names (the Spheres twice, then the treasures: stones, fossils,
  shards, plates...); 60 and up the iron plates (they cannot be dug: a tap on them only wastes strength).
- Pickaxe: 2 layers on the cell, 1 on the four beside it. Hammer: 2 on the cell and the four beside it, 1 on the
  four corners. Taps are read on a stylus held 2 frames or more (1 frame is missed one time in two); a tap during a
  message is ignored (the wall's strength does not move).
- The results are the game's own messages ("Vous obtenez l'objet ...", "... de taille 8!"): its strings in RAM.
"""
import numpy as np

import games
import rom4

RAM0, RAM_LEN = 0x02000000, 0x400000
USED = 0x5544                  # a heap block in use ("UD"), its header 0x20 bytes before the data
SIZE = 0xA00                   # the Underground manager's block
SCREEN, SPOTS, ASKED, ITEMS, OWNER, ROCK, TOOL, GAUGE = 0x4, 0x208, 0x7E8, 0x810, 0x8DC, 0x95E, 0x9E4, 0x9E7
SPOT_MAX = 250                 # the spot list's entries (up to +0x7E4)
STATE, ENDED = 0x9E8, 2       # the dig's state byte: 0 digging, 2 over (5 / 6 while the wall shakes: still digging)
W, H = 13, 10
UNDERGROUND = 2                # the Underground's map number (D/P/Pt, French and English)
IRON = 60                      # first kind of the iron plates
HAMMER, PICKAXE = 0, 1
CARD = {HAMMER: (234, 79), PICKAXE: (234, 152)}   # the tools' cards on the touch screen
COST = {HAMMER: 8, PICKAXE: 4}
HIT = {PICKAXE: {(0, 0): 2, (1, 0): 1, (-1, 0): 1, (0, 1): 1, (0, -1): 1},
       HAMMER: {(0, 0): 2, (1, 0): 2, (-1, 0): 2, (0, 1): 2, (0, -1): 2,
                (1, 1): 1, (1, -1): 1, (-1, 1): 1, (-1, -1): 1}}
STEP = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
FOCUS = 3                      # weight of the layers taken off the object being dug now, against the others'
_NAMES = {}                    # game -> the ROM's Underground names


def cell_px(x, z):
    """The touch screen pixel at the middle of the wall's cell (x, z): 16 px cells, the wall under a 32 px bar."""
    return 8 + 16 * x, 40 + 16 * z


def manager(r):
    """Offset in RAM of the Underground manager's data, None when the player is not underground."""
    mem = r.ram()
    u = mem[:RAM_LEN].view("<u4")
    for h in np.flatnonzero((u[:-1] == USED) & (u[1:] == SIZE)).tolist():
        b = 4 * h + 0x20
        if b + SIZE <= RAM_LEN and spots_at(mem, b) is not None:
            return b
    return None


def spots_at(mem, b):
    """The wall spots of the manager at b [(x, z)] (a dug one is x = z = 0xFFFF in place, as are the free entries),
    None when its list is not one."""
    ent = mem[b + SPOTS:b + SPOTS + 6 * SPOT_MAX].reshape(SPOT_MAX, 6)
    if (ent[:, 4] != 0xFF).any():
        return None
    xz = ent[:, :4].copy().view("<u2").reshape(SPOT_MAX, 2).tolist()
    out = [(x, z) for x, z in xz if x < 1024 and z < 1024]
    return out if out and all(x == z == 0xFFFF for x, z in xz if (x, z) not in set(out)) else None


def u32(mem, at):
    return int(mem[at:at + 4].view("<u4")[0])


def names(g):
    """The ROM's Underground names by kind (its text file whose Spheres come twice: 0, 1 and 6 alike, 2 and 7...)."""
    if g.name not in _NAMES:
        found = []
        try:
            rom = rom4.Rom(games.rom_path(g.name))
            data = next((d for d in (rom.file(p) for p in rom4.ARCHIVES) if d), None)
            found = underground_names(data)
        except (OSError, ValueError):
            pass
        _NAMES[g.name] = found
    return _NAMES[g.name]


def underground_names(data):
    """names' look in the ROM's text archive (data, None): the first text file whose Spheres come twice, its
    names by kind; [] when none."""
    for blob in rom4.narc(data) if data else []:
        s = rom4.strings(blob)
        if len(s) >= IRON and s[0] and s[0] == s[1] == s[6] and s[2] == s[7] and s[3] == s[8] != s[2]:
            return s[:IRON]
    return []


class Wall:
    """The wall being dug, read in the manager at b."""

    def __init__(self, g, b):
        self.g, self.r, self.b = g, g.r, b
        self.read()

    def read(self):
        mem, b = self.r.ram(), self.b
        self.rock = mem[b + ROCK:b + ROCK + W * H].reshape(H, W).astype(int)
        self.owner = mem[b + OWNER:b + OWNER + W * H].reshape(H, W).astype(int)
        self.gauge = int(mem[b + GAUGE])
        self.tool = int(mem[b + TOOL])
        self.kinds = {}
        for k in range(1, 32):   # (the objects of the list that the owner grid names)
            o = b + ITEMS + 12 * (k - 1)
            if not u32(mem, o):
                break
            self.kinds[k] = int(mem[o + 4])
        self.cells = {k: list(zip(*np.nonzero(self.owner == k))) for k in self.kinds}
        self.cells = {k: [(int(x), int(z)) for z, x in c] for k, c in self.cells.items() if c}

    def iron(self, k):
        return self.kinds.get(k, IRON) >= IRON

    def treasures(self):
        return [k for k in self.cells if not self.iron(k)]

    def need(self, k):
        """Rock layers still over the object k."""
        return sum(int(self.rock[z, x]) for x, z in self.cells[k])

    def name(self, k):
        n = names(self.g)
        kind = self.kinds.get(k, 0)
        return n[kind] if kind < len(n) and n[kind] else f"objet {kind}"

    def best(self):
        """The next tap (tool, x, z): the most rock taken off the treasures per point of the wall's strength, the
        cheapest treasure left counting FOCUS times (one finished before the next: when the wall gives way, only the
        uncovered ones are kept); never on an iron plate. None when every treasure is uncovered."""
        left = [k for k in self.treasures() if self.need(k)]
        if not left:
            return None
        focus = min(left, key=lambda k: (self.need(k), k))
        weight = np.zeros((H, W), int)
        for k in left:
            for x, z in self.cells[k]:
                weight[z, x] = FOCUS if k == focus else 1
        blocked = {c for k in self.cells if self.iron(k) for c in self.cells[k]}
        top = None
        for tool in (PICKAXE, HAMMER):
            for z, x in ((z, x) for z in range(H) for x in range(W) if (x, z) not in blocked):
                gain, on_focus = self.taken(weight, tool, x, z)
                if not on_focus:
                    continue
                score = (gain / COST[tool], -COST[tool])
                if top is None or score > top[0]:
                    top = (score, tool, x, z)
        return top[1:] if top else None

    def taken(self, weight, tool, x, z):
        """best's look at a tap of tool on the cell (x, z): (the rock it takes off the treasures, weighed; the part
        taken off the treasure finished first)."""
        gain = on_focus = 0
        for (dx, dz), n in HIT[tool].items():
            cx, cz = x + dx, z + dz
            if 0 <= cx < W and 0 <= cz < H and weight[cz, cx]:
                took = min(n, int(self.rock[cz, cx]))
                gain += took * weight[cz, cx]
                on_focus += took * (weight[cz, cx] == FOCUS)
        return gain, on_focus


def screen_on(r, b):
    return bool(u32(r.ram(), b + SCREEN))


def ready(r, b):
    """The dig screen is up with its wall built and not finished (the state byte goes from ENDED to 0 when the new
    wall is written; the save's first dig starts at 0 with an empty list: its objects must be there too)."""
    mem = r.ram()
    return (bool(u32(mem, b + SCREEN)) and int(mem[b + STATE]) == 0 and bool(u32(mem, b + ITEMS))
            and bool(mem[b + OWNER:b + OWNER + W * H].any()) and int(mem[b + ROCK:b + ROCK + W * H].max()) <= 6)


def live_strings(r):
    """The texts of the strings in use now (the game's String objects in heap blocks still allocated)."""
    mem = r.ram()
    out = []
    for i in np.flatnonzero(mem[:RAM_LEN].view("<u4") == r.STRING_MAGIC).tolist():
        at = 4 * i - 4
        if r.alive(at):
            s = r.buf_text(at)
            if s:
                out.append(s)
    return out


def tap(g, wall, tool, x, z):
    """One tap of the tool on the cell (switching tools first). True once the wall's strength moved; False when the
    game takes no tap (a message: A is pressed, then once more)."""
    r, b = g.r, wall.b
    for _ in range(40):
        if int(r.ram()[b + TOOL]) != tool:
            g.emu.touch(*CARD[tool])
            g.tick(3)
            g.emu.untouch()
            g.tick(4)
            if int(r.ram()[b + TOOL]) != tool:   # (a message is up: the cards take no touch)
                g.run_seq("a wait20")
                continue
        before = int(r.ram()[b + GAUGE])
        g.emu.touch(*cell_px(x, z))
        g.tick(3)
        g.emu.untouch()
        for _ in range(12):
            g.tick(1)
            if int(r.ram()[b + GAUGE]) != before:
                g.tick(3)
                return True
        if not screen_on(r, b):
            return False
        g.run_seq("a wait20")   # (the intro's "..." and the first dig's lesson wait for A)
    return False


def nearest(r, b, pos):
    """The closest wall spots to the player, as French text."""
    spots = spots_at(r.ram(), b) or []
    _, px, pz = pos
    near = sorted(spots, key=lambda s: abs(s[0] - px) + abs(s[1] - pz))[:5]

    def way(dx, dz):
        parts = []
        if dx:
            parts.append(f"{abs(dx)} à {'droite' if dx > 0 else 'gauche'}")
        if dz:
            parts.append(f"{abs(dz)} en {'bas' if dz > 0 else 'haut'}")
        return " et ".join(parts) or "ici"
    return " ; ".join(f"({x},{z}) : {way(x - px, z - pz)}" for x, z in near)


def start(g, b):
    """From the field (facing a wall spot: A) or the "dig?" question (A = YES): up to the dig screen. "" or why not."""
    r = g.r
    mem = r.ram()
    if not u32(mem, b + ASKED):
        pos, facing = r.position(), r.facing()
        if not pos or facing not in STEP:
            return "fouille: la position du joueur n'est pas lue (regarde l'image)"
        _, px, pz = pos
        dx, dz = STEP[facing]
        if (px + dx, pz + dz) not in set(spots_at(mem, b) or []):
            return ("fouille: pas face à un mur à fouiller (« Le mur est un peu bombé »). Mets-toi à côté d'un de ces "
                    f"murs (dans la galerie), tourne-toi vers lui, puis ./g fouille. Les plus proches (x,y du mur ; "
                    f"toi en ({px},{pz}), face à ({px + dx},{pz + dz})) : {nearest(r, b, pos)}")
        g.run_seq("a")
        for _ in range(120):
            if u32(r.ram(), b + ASKED):
                break
            g.tick(1)
        else:
            return ("fouille: A sur le mur, mais pas de question « Voulez-vous essayer de creuser ? » : ce mur ne "
                    "se creuse pas (regarde l'image)")
    # the question's text prints slowly: A finishes it, the next A answers YES (the default)
    for f in range(1200):
        if screen_on(r, b):
            return ""
        if not u32(r.ram(), b + ASKED):
            # (YES answered: the dig screen comes a moment later)
            return "" if screen_comes(g, b) else "fouille: la question a été fermée sans creuser (NON ?) : regarde l'image"
        if f % 40 == 0:
            g.run_seq("a")
        g.tick(1)
    return "fouille: l'écran de fouille ne vient pas (regarde l'image)"


def screen_comes(g, b):
    """start's wait for the dig screen once the question is answered: True when it comes within 240 frames."""
    r = g.r
    for _ in range(240):
        if screen_on(r, b):
            return True
        g.tick(1)
    return False


def finish(g, b, before):
    """After the last tap: the game's result messages (each waits for A), up to the field. Their texts, new since
    `before` (one line each, the names alone and the templates left out)."""
    r = g.r
    said = []
    for f in range(4800):
        if not screen_on(r, b):
            break
        if f % 20 == 0:
            new_lines(r, before, said)
        if f % 60 == 59:
            g.run_seq("a")
        g.tick(1)
    else:
        return said
    g.tick(90)   # (the field fades back in: keys sent before are lost)
    return said


def new_lines(r, before, said):
    """finish's reading of the messages alive now: each new one (not in before nor said; one line, the names
    alone and the templates left out) added to said."""
    for s in live_strings(r):
        line = " ".join(s.split())
        if line not in before and line not in said and "◊" not in line and len(line) > 14:
            said.append(line)


def lines(said):
    """The messages without the bits of them alive on their own (an English item name with its article...)."""
    low = [s.lower() for s in said]
    return [s for k, s in enumerate(said) if not any(k != j and low[k] in t for j, t in enumerate(low))]


def command(g, cmd):
    """The `fouille` op (server.Game.handle). French answer."""
    r = g.r
    if getattr(r, "family", "") not in ("pt", "dp"):
        return "fouille: seulement dans Diamant / Perle / Platine (le Souterrain ; HeartGold / SoulSilver n'en ont pas)"
    # (the manager's block stays allocated back on the surface: the map says where the player is)
    b = manager(r) if r.map_id() == UNDERGROUND else None
    if b is None:
        return ("fouille: pas dans le Souterrain. D'abord, dehors (route ou ville) : X → SAC → OBJETS RARES → "
                "Explorakit (Explorer Kit) → UTILISER, OUI (sauvegarde) ; puis va à côté d'un mur à fouiller et tourne-toi vers lui "
                "(./g fouille sous terre donne les plus proches) ; puis ./g fouille. L'Explorakit : l'Homme du "
                "Souterrain, à Vestigion")
    did = []
    if not screen_on(r, b):
        why = start(g, b)
        if why:
            return why
        did.append("mur ouvert (OUI)")
    for _ in range(240):   # (the new wall is built a few frames after its screen: until then, the last one's data)
        if ready(r, b):
            break
        g.tick(1)
    g.tick(4)
    wall = Wall(g, b)
    if not wall.cells or not ready(r, b):
        if int(r.ram()[b + STATE]) == ENDED and screen_on(r, b):   # (called again on the results' messages)
            said = finish(g, b, set())
            return "fouille: la fouille était finie ; " + (" / ".join(said) or "messages passés")
        return "fouille: l'écran de fouille est là, mais le mur n'est pas lu (regarde l'image)"
    start_gauge = wall.gauge
    taps = {HAMMER: 0, PICKAXE: 0}
    try:
        while screen_on(r, b) and wall.gauge > 0 and int(r.ram()[b + STATE]) != ENDED:
            nxt = wall.best()
            if nxt is None:
                break
            tool, x, z = nxt
            if not tap(g, wall, tool, x, z):
                break
            taps[tool] += 1
            wall.read()
    finally:
        g.emu.untouch()
    got = [k for k in wall.treasures() if not wall.need(k)]
    lost = [k for k in wall.treasures() if wall.need(k)]
    irons = sum(1 for k in wall.cells if wall.iron(k))
    caved = wall.gauge <= 0 and bool(lost)
    # (the texts alive now are the intro's: the results come after)
    said = finish(g, b, {" ".join(s.split()) for s in live_strings(r)})
    did.append(f"{taps[HAMMER]} coup(s) de marteau, {taps[PICKAXE]} de pioche ; solidité du mur {start_gauge} → "
               f"{max(wall.gauge, 0)}" + (" : le mur s'est affaissé" if caved else ""))
    did.append("déterré : " + (", ".join(wall.name(k) for k in got) or "rien"))
    if lost:
        did.append("resté dans le mur : " + ", ".join(wall.name(k) for k in lost))
    if irons:
        did.append(f"{irons} plaque(s) de fer (jamais visée(s))")
    if said:
        did.append("le jeu dit : " + " / ".join(lines(said)))
    if screen_on(r, b):
        did.append("l'écran de fouille est encore là (regarde l'image ; press a)")
    else:
        did.append("retour dans la galerie")
    return "fouille: " + " ; ".join(did)

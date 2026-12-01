"""Pokémon Mystery Dungeon, Explorers of Sky (DS, European ROM C2SP) and Red Rescue Team (GBA): what a dungeon floor
holds, read in memory, and the commands that use it (walk, goto, map). Outside a dungeon nothing is read: the game
is played from the picture.

Explorers of Sky

Addresses and structures: the pmdsky-debug project (symbols of the European version, headers/types/dungeon_mode).
- DUNGEON_PTR (0x02354138) points to the dungeon while one is being explored: its number (+0x748) and floor
  (+0x749), a table of pointers to the floor's 56 x 32 tiles (+0xD2E4), the table of everything on the floor
  (+0x12B28: 20 monsters, 64 items, 64 traps).
- a tile (20 bytes): flags (bits 0-1: 0 wall, 1 floor, 2 water or lava, 3 void; bit 9: stairs), the monster
  on it (+0xC), the item or trap on it (+0x10).
- an entity (184 bytes): kind (1 monster, 2 trap, 3 item), x and y (+4, +6), its own data (+0xB4). A monster's
  data: species (+2), not of the team (+6), leader (+7), level (+0xA), HP (+0x10), max HP (+0x12 plus +0x16).
  An item's data: quantity (+2), number (+4).
Names come from the ROM's own French texts (MESSAGE/text_f.str), found there by known neighbours.

Red Rescue Team (structures: the pret/pmd-red project, include/structs/str_dungeon.h, dungeon_entity.h, map.h)
- the dungeon is one block of the game's heap (in the 256 KB work RAM), found by its shape: a table of 56 x 32
  pointers (+0xE8C0), each to the next 24-byte tile of the block's own tile array (+0x3A18). The game's variable
  that points to it (gDungeon, reset to 0 when the dungeon ends) is then looked for and kept: it says whether a
  dungeon is still going on.
- its number and floor (+0x644, +0x645), the monsters (20 pointers at +0x135CC), items (64 at +0x1361C) and traps
  (64 at +0x1371C).
- a tile: the same flags as in Sky. An entity (116 bytes): kind, x and y (+4, +6), visible (+0x20), its own data
  (+0x70). A monster's data: species (+2), not of the team (+6), leader (+7), level (+9), HP (+0xE), max HP
  (+0x10). An item's data: quantity (+1), number (+2).
Names: the ROM has one table of pointers per language (424 species, 240 items), found by a known name.
"""
import json  # noqa: F401
import re  # noqa: F401
import struct  # noqa: F401
import time  # noqa: F401
from collections import deque

import numpy as np  # noqa: F401

import games  # noqa: F401
import lang  # noqa: F401
import menus
import opreg
import rom4  # noqa: F401
from pmd_common import (  # noqa: F401
    D_FLOOR,
    D_ID,
    D_TABLE,
    D_TILES,
    DIAGONAL,
    DUNGEON_PTR,
    STEP,
    T_ITEMS,
    T_MONSTERS,
    T_TRAPS,
    TEXTS,
    WAYS,
    H,
    W,
    rom_names,
    str_names,
)
from pmd_red import RedCoreMixin
from pmd_red_info import RedInfoMixin
from pmd_red_menus import RedMenusMixin
from pmd_sky import SkyMixin
from ram4 import OPTION_WORDS, RAM0, RAM_LEN, BlindReader, option_item  # noqa: F401

# (the readers' code is split in mixins, put together here: pmd_sky (Sky), pmd_red, pmd_red_info, pmd_red_menus
# (Red Rescue Team, on top of Sky's); pmd_common holds the constants and the ROMs' name tables)


class SkyReader(SkyMixin, BlindReader):
    """Explorers of Sky (DS): pmd_sky.SkyMixin."""
    gen = 4


class RedReader(RedCoreMixin, RedInfoMixin, RedMenusMixin, SkyReader):
    """Red Rescue Team (GBA): pmd_red, pmd_red_info and pmd_red_menus, on top of SkyReader."""
    gen = 3


# --- the commands ------------------------------------------------------------------------------------------------

def leader(g):
    d = g.r.dungeon()
    return next(((m["x"], m["y"]) for m in g.r.monsters(d) if m["leader"]), None) if d else None


def ready(g, limit=480):
    """Runs until the game waits for the leader's key (the turn before has played: a key pressed earlier is lost);
    False when it does not come (a box is open, the dungeon was left)."""
    r = g.r
    for _ in range(limit // 2):
        d = r.dungeon()
        if not d or r.message():
            return False
        if r.u(d + r.D_IDLE, 1) == 1:
            return True
        g.tick(2)
    return False


def step(g, direction):
    """One move in a dungeon (a turn); True when the leader changed tile. "up+left": a diagonal step."""
    ready(g)
    before = leader(g)
    for _ in range(3):  # (a press while the turn before still plays is lost, one step in two on Red: asked again)
        for key in direction.split("+"):
            g.emu.press(key)
        g.tick(6)
        for key in direction.split("+"):
            g.emu.release(key)
        for _ in range(10):
            g.tick(3)
            if leader(g) != before:
                g.tick(14)  # the others play their turn
                return True
    return False


def waiting(g, op):
    """What a move answers when a message box is open: nothing moves until it is read."""
    said = g.r.message()
    if said:
        return f"{op}: un message attend à l'écran : « {' / '.join(said)} » : fais-le passer avec text (ou press \"a\"), puis relance"
    line = g.r.menu_line()   # (a direction would move its cursor)
    return f"{op}: {line} ; choisis (a) ou ferme-le (b), puis relance" if line else ""


def screen_light(g):
    """How light the game's screen is (its mean, 0..255; the DS's top screen); None when not read."""
    try:
        pic = np.asarray(g.emu.frame())
    except Exception:  # noqa: BLE001
        return None
    if pic.ndim != 3 or not pic.size:
        return None
    if pic.shape[0] > pic.shape[1]:   # (the DS: the top screen above the bottom one)
        pic = pic[:pic.shape[0] // 2]
    return float(pic.mean())


def text(g):
    """Read a dialogue through: A on each box that waits for it, until no box comes any more. Stops on a box that
    does not wait for A (a choice, a menu: A would pick its first entry) and on one that A does not close."""
    r = g.r
    read, last, same, last_at, cut = [], None, 0, None, ""
    for _ in range(80):
        said = []
        menus = getattr(r, "menu_lines", list)   # (Red outside: the game's menus and lists)
        # the scene moves between two boxes: up to 5 seconds for the next one (2 s once Red's player is free), up to
        # 30 s while a scene clearly goes on: the screen black or fading (Sky's narrator, then ~15 s of black before
        # the save question; Red's way to Thunderwave Cave), Red's player held by a script (a scene, a talk), a
        # dungeon's turn or scene playing (Magnemite's talk at Thunderwave Cave's start, ~9 s after the base's last box)
        waited, light = 0, None
        while True:
            said = r.message()
            if said or r.choices() or menus():
                break
            d = r.dungeon()   # (in a dungeon: held while the game does not wait for the leader's key; its menus wait)
            held = r.u(d + r.D_IDLE, 1) != 1 if d else getattr(r, "player_held", lambda: None)()
            now = screen_light(g)
            busy = bool(held) or now is not None and (now < 12 or light is not None and now < 0.8 * light)
            light = now
            if waited >= 1800 or not busy and waited >= (120 if held is False else 300):
                cut = "30 s d'attente, l'écran noir ou le personnage tenu par le jeu" if busy and waited >= 1800 else ""
                break
            g.tick(10)
            waited += 10
        if not said:
            line = r.menu_line()   # (Sky: a menu, a list, a number to choose: A would pick)
            if line:
                return "text: " + " | ".join(read + [line])
            got = r.choices()      # (a question with no dialogue box: a name's "vous convient-il?")
            if got:
                return ("text: " + " | ".join(read + r.lone_question()) + " | question, réponses de haut en bas : "
                        + r.choices_line(got))
            break
        for _ in range(40):          # the text is being written
            if r.message_waits():
                break
            g.tick(5)
        said = r.message()
        if said and said != last:
            read.append(" ".join(said))
        at = r.msg_progress()        # (a page with [P] pauses: the same lines, the writing further on)
        same = same + 1 if said == last and at == last_at else 0
        last, last_at = said, at
        if not said:
            continue
        got = r.choices()          # (a choice menu on screen: A would pick its answer)
        if got or not r.message_waits() or same >= 4:
            if got:
                return "text: " + " | ".join(read) + " | question, réponses de haut en bas : " + r.choices_line(got)
            line = r.menu_line()   # (Sky: a menu, a list, a number to choose)
            if line:
                return "text: " + " | ".join(read + [line])
            return "text: " + " | ".join(read + menus()) + " | cette boîte n'attend pas A (un choix ou un menu ?) : lis l'image"
        g.emu.press("a")
        g.tick(6)
        g.emu.release("a")
        g.tick(24)
    else:
        cut = "encore du texte après celui-ci"
    shown = getattr(r, "menu_lines", list)()
    return ("text: " + (" | ".join(read) if read else "aucun message à l'écran") + (" | " + " | ".join(shown) if shown else "")
            + (f" | la scène continue ({cut}) : relance text" if cut else ""))


def ground_walk(g, dx, dy):
    """Outside a dungeon (where the player's place is read): holds each way until the player has gone dx (then dy)
    tiles of 8 pixels, or stops moving (a wall, someone in the way, a scene)."""
    r = g.r
    start = r.ground()
    if start is None:
        return "walk: hors donjon, position pas lue ici : utilise press (hold:right:16...) et lis l'image"
    lead, short = getattr(r, "GROUND_LEAD", 0), None
    for key, n, axis in (("right" if dx > 0 else "left", abs(dx), 0), ("down" if dy > 0 else "up", abs(dy), 1)):
        if not n:
            continue
        before = r.ground()
        if before is None:
            break
        g.emu.press(key)
        last, still = before, 0
        for _ in range(12 * n + 20):
            g.tick(1)
            now = r.ground()
            if now is None:
                break
            # (let go `lead` frames' steps early: the player goes on that far once the key is up)
            if abs(now[axis] - before[axis]) + lead * abs(now[axis] - last[axis]) >= 8 * n:
                break
            still = still + 1 if now == last else 0
            last = now
            if still >= 12:
                break
        g.emu.release(key)
        g.tick(8)
        now = r.ground()
        if short is None and now is not None and abs(now[axis] - before[axis]) < 8 * n - 4:
            short = key
    end = r.ground()
    if end is None:
        return f"walk: parti de {start}, le joueur n'est plus lu (une scène, un autre lieu ?) : regarde l'image"
    gone = ((end[0] - start[0]) / 8, (end[1] - start[1]) / 8)
    res = f"walk: de {start} à {end} (pixels), soit {gone[0]:+.1f}, {gone[1]:+.1f} cases"
    if abs(gone[0] - dx) > 0.5 or abs(gone[1] - dy) > 0.5:
        pl = r.place() if short and hasattr(r, "place_block") else None
        why = pl and r.place_block(pl, short)
        res += (f" : arrêté avant, vers {short} : {why}" if why else " : arrêté avant (mur, personnage, scène : regarde l'image)"
                if not pl else f" : arrêté avant, vers {short}, rien devant sur la carte (une scène, quelqu'un passe ? regarde l'image)")
    said = r.message()
    return res + (f" ; message à l'écran : « {' / '.join(said)} » (text)" if said else "")


def ground_align(g, pl, tx, ty):
    """Red outside: puts the player's box on the 8-pixel cells (at most 7 pixels on each axis, keys held 2 pixels a
    frame) when that lets place_route get nearer to (tx, ty); True when it moved."""
    r = g.r
    x0, y0, x1, y1 = pl["me"]
    rx, ry = x0 % 2048, y0 % 2048
    if not rx and not ry:
        return False

    def score(dx, dy):
        box = (x0 + dx, y0 + dy, x1 + dx, y1 + dy)
        if box[0] < 0 or box[1] < 0 or (box[2] - 1) >> 11 >= pl["w"] or (box[3] - 1) >> 11 >= pl["h"]:
            return None
        if pl["blocked"][box[1] >> 11:((box[3] - 1) >> 11) + 1, box[0] >> 11:((box[2] - 1) >> 11) + 1].any():
            return None
        if any(box[0] < o[2] and box[2] > o[0] and box[1] < o[3] and box[3] > o[1] for _, o in pl["others"]):
            return None
        ways, end = r.place_route(dict(pl, me=box, at=((box[0] + box[2]) // 2 >> 11, (box[1] + box[3]) // 2 >> 11)), tx, ty)
        return abs(end[0] - tx) + abs(end[1] - ty), len(ways), abs(dx) + abs(dy)

    now = r.place_route(pl, tx, ty)[1]
    best = min(((score(dx, dy), dx, dy) for dx in {-rx, 2048 - rx if rx else 0} for dy in {-ry, 2048 - ry if ry else 0}
                if score(dx, dy) is not None), default=None)
    if best is None or best[0][0] >= abs(now[0] - tx) + abs(now[1] - ty):
        return False
    _, dx, dy = best
    for key, d in (("right" if dx > 0 else "left", abs(dx)), ("down" if dy > 0 else "up", abs(dy))):
        if d:
            g.emu.press(key)
            g.tick(max(1, round(d / 512)))   # (2 pixels a frame, the first one after a frame's wait, one more after)
            g.emu.release(key)
            g.tick(8)
    return True


def ground_goto(g, tx, ty):
    """Red outside a dungeon: walks the player's centre to the cell (tx, ty) of the place's map, round what blocks
    (straight runs held with ground_walk, the route planned again after each); when the cell cannot be reached,
    to the nearest one."""
    r = g.r
    stuck, size, aligned, gate, stood = 0, None, False, None, []
    level = r.level()
    for _ in range(40):
        if r.message():
            return waiting(g, "goto")
        pl = r.place()
        if pl is None:
            return ground_through(g, gate, level) if size else "goto: hors donjon, la carte du lieu n'est pas lue ici (une scène, un passage) : regarde l'image"
        if size and (pl["w"], pl["h"]) != size:
            return ground_through(g, gate, level)
        x0, y0, x1, y1 = pl["me"]
        inside = [e for e in pl["exits"] if e["gate"] and x0 <= e["box"][2] and x1 >= e["box"][0] and y0 <= e["box"][3]
                  and y1 >= e["box"][1]]
        if size and inside and not stood:
            return ground_through(g, inside[0]["to"], level)   # (the player's box walked into an exit)
        if size is None:
            stood = inside   # (an exit the player stands in when goto starts does not count)
        gate = gate or next((e["to"] for e in pl["exits"] if e["gate"] and e["box"][0] >> 11 <= tx <= (e["box"][2] - 1) >> 11
                             and e["box"][1] >> 11 <= ty <= (e["box"][3] - 1) >> 11), None)
        size = (pl["w"], pl["h"])
        ways, end = r.place_route(pl, tx, ty)
        if end != (tx, ty) and not aligned:
            aligned = True   # (once per goto)
            if ground_align(g, pl, tx, ty):
                continue
        if not ways:
            if pl["at"] == (tx, ty):
                return f"arrivé en ({tx},{ty})"
            return (f"goto: ({tx},{ty}) n'est pas atteignable à pied (mur, personnage, objet, trop près d'une sortie D ou hors du lieu) ; "
                    f"le joueur est en {pl['at']}, au plus près (regarde ./g map)")
        n = next((k for k, way in enumerate(ways) if way != ways[0]), len(ways))
        before = r.ground()
        ground_walk(g, STEP[ways[0]][0] * n, STEP[ways[0]][1] * n)
        after = r.ground()
        if after is None or (before and max(abs(after[0] - before[0]), abs(after[1] - before[1])) > 8 * n + 24):
            return ground_through(g, gate, level)
        stuck = stuck + 1 if after == before else 0
        if stuck >= 3:
            g.tick(30)   # (a scene that holds the player: its box may open a moment later)
            if r.message():
                return waiting(g, "goto")
            pl = r.place()
            why = pl and r.place_block(pl, ways[0])
            if why:
                return f"goto: bloqué en {pl['at']}, vers {ways[0]} : {why}"
            return f"goto: bloqué en {pl['at'] if pl else after} (quelqu'un passe ? une scène ?) : regarde l'image"
    pl = r.place()
    return f"goto: arrêté en {pl['at'] if pl else r.ground()} (trop de détours : relance)"


def ground_through(g, to, level):
    """Red: the player walked into an exit (`to`: where it leads; None when not known) or the game took it over:
    waits (6 s at most) for the next place, a message or a menu, and says which."""
    r = g.r
    head = f"goto: passé par la sortie {to}" if to else "goto: le joueur a changé de lieu (une porte, un passage)"
    last, still = None, 0
    for _ in range(60):
        g.tick(6)
        if r.message():
            return head + " ; " + waiting(g, "goto")[len("goto: "):]
        menus = r.menu_lines() if hasattr(r, "menu_lines") else []
        if menus:
            return head + " ; " + " | ".join(menus)
        pl = r.place()
        if pl is not None and r.level() != level:
            still = still + 1 if pl["at"] == last else 0   # (the player put down, the screen faded in)
            last = pl["at"]
            if still >= 4:
                name = r.place_name(r.level())
                return (f"{head} : te voici {'à ' + name if name else 'dans un autre lieu'}, en case {pl['at']} (lieu de "
                        f"{pl['w']}x{pl['h']} cases ; ./g state ou map pour sa carte)")
    return head + " : le jeu a pris la main (une carte, une scène, un menu ?) : regarde l'image"


def ground_map(g):
    """Red outside a dungeon: the whole place's map (its walkable part), with its coordinates."""
    pl = g.r.place()
    if pl is None:
        return "map: hors donjon, la carte du lieu n'est pas lue ici (une scène, un passage) : lis l'image"
    grid = g.r.place_picture(pl)
    useful = [p for p, c in grid.items() if c != "#"] or list(grid)
    x0, x1 = max(0, min(p[0] for p in useful) - 1), min(pl["w"] - 1, max(p[0] for p in useful) + 1)
    y0, y1 = max(0, min(p[1] for p in useful) - 1), min(pl["h"] - 1, max(p[1] for p in useful) + 1)
    lines = ["    " + "".join(str(x // 10 % 10) if x % 10 == 0 else " " for x in range(x0, x1 + 1)),
             "    " + "".join(str(x % 10) for x in range(x0, x1 + 1))]
    lines += [f"{y:3d} " + "".join(grid[(x, y)] for x in range(x0, x1 + 1)) for y in range(y0, y1 + 1)]
    lines.append(f"@ = toi (en {pl['at']}, ton centre), N = personnage, o = objet, # = bloqué, . = libre, = = comptoir (bloqué ; "
                 "on parle par-dessus : contre lui, face au personnage derrière, press a), D = sortie (goto sur une de ses "
                 "cases y passe), ! = déclencheur de l'histoire (une scène) ; une case = 8 pixels")
    name = g.r.place_name(g.r.level())
    return "\n".join(([f"lieu : {name}"] if name else []) + lines + g.r.exit_lines(pl))


def travel_step(g, dx, dy):
    """Red's travel map: one move from the node the player is on, the way (dx, dy) points (their signs). A diagonal's
    two keys go down the same frame (a press sequence's "down+left" holds the first one 4 frames alone: the map takes
    it as a straight move)."""
    r = g.r
    at, ways, _, _ = r.travel_map()
    keys = (["down"] if dy > 0 else ["up"] if dy < 0 else []) + (["right"] if dx > 0 else ["left"] if dx < 0 else [])
    way = "+".join(keys)
    if way not in ways:
        return f"walk: pas de lieu vers {way or '(aucune direction)'} depuis {r.node_name(at)} : " + " | ".join(r.travel_lines())
    for key in keys:
        g.emu.press(key)
    g.tick(8)
    for key in keys:
        g.emu.release(key)
    for _ in range(60):   # (the player's figure walks there, then the name box comes back)
        g.tick(5)
        tm = r.travel_map()
        if tm and tm[0] != at:
            return f"walk: {way} : te voici sur {r.node_name(tm[0])} ; " + " | ".join(r.travel_lines())
    return f"walk: {way} vers {r.node_name(ways[way])} : pas encore arrivé (regarde l'image)"


def walk(g, dx, dy):
    if not g.r.dungeon():
        tm = getattr(g.r, "travel_map", lambda: None)()
        if tm and tm[2] is None:
            return travel_step(g, dx, dy)
        # (a direction would move a menu's cursor: Sky's menu, list or number; Red's menus and lists)
        line = g.r.menu_line() or " | ".join(getattr(g.r, "menu_lines", list)())
        return f"walk: {line} ; choisis (a) ou ferme-le (b), puis relance" if line else ground_walk(g, dx, dy)
    if waiting(g, "walk"):
        return waiting(g, "walk")
    done = 0
    for d, n in (("right" if dx > 0 else "left", abs(dx)), ("down" if dy > 0 else "up", abs(dy))):
        for _ in range(n):
            if not step(g, d):
                return f"bloqué vers {d} après {done} pas (mur, ennemi ou message : regarde l'image), en {leader(g)}"
            done += 1
    return f"{done} pas, en {leader(g)}"


def goto_expand(grid, cur, seen, todo, avoid):
    """One cell of goto's search: its neighbours one can walk to (a diagonal not across a wall's corner), not seen
    yet and not in `avoid`, recorded in `seen` (cell -> (previous cell, way)) and queued in `todo`."""
    for way, (ax, ay) in WAYS.items():
        n = (cur[0] + ax, cur[1] + ay)
        if ax and ay and (grid.get((cur[0] + ax, cur[1]), "#") in "# " or grid.get((cur[0], cur[1] + ay), "#") in "# "):
            continue
        if n not in seen and grid.get(n, "#") not in "#~ " and n not in avoid:
            seen[n] = (cur, way)
            todo.append(n)


def goto_search(grid, me, target, foes):
    """goto's breadth-first search from the leader `me` to `target`: {cell: (previous cell, way) or None}."""
    # around the enemies when there is a way; else through them: the walk stops in front of the first one
    for avoid in (foes, {}):
        seen, todo = {me: None}, deque([me])
        while todo and target not in seen:
            goto_expand(grid, todo.popleft(), seen, todo, avoid)
        if target in seen:
            break
    return seen


def goto(g, tx, ty):
    r = g.r
    for _ in range(8):
        d = r.dungeon()
        if not d:
            line = " | ".join(r.menu_lines()) if hasattr(r, "place") else ""   # (Red: a key would move their cursor)
            if line:
                return f"goto: {line} ; choisis (a) ou ferme-le (b), puis relance"
            return ground_goto(g, tx, ty) if hasattr(r, "place") else "goto: hors donjon : utilise press et lis l'image"
        floor_before = r.floor_no(d)
        grid, mons, _, me = r.picture_of(d)
        if me is None:
            return "goto: meneur introuvable"
        if me == (tx, ty):
            return f"arrivé en {me}"
        if waiting(g, "goto"):
            return waiting(g, "goto")
        foes = {(m["x"], m["y"]): m["name"] for m in mons if not m["team"]}
        seen = goto_search(grid, me, (tx, ty), foes)
        if (tx, ty) not in seen:
            return f"goto: pas de chemin à pied vers ({tx},{ty}) depuis {me} (regarde ./g map)"
        route, cur = [], (tx, ty)
        while seen[cur]:
            cur, way = seen[cur]
            route.append(way)
        hp = sum(m["hp"] for m in mons if m["team"])
        for i, way in enumerate(route[::-1]):
            at = leader(g)
            ahead = (at[0] + WAYS[way][0], at[1] + WAYS[way][1])
            foe = next((m for m in r.monsters(r.dungeon()) if not m["team"] and (m["x"], m["y"]) == ahead), None)
            if foe:
                return (f"goto: arrêté en {at}, {foe['name']} barre le chemin en {ahead} ({way}) : "
                        f"attaque-le (./g fight, ou fight 1..4), puis relance goto")
            if not step(g, way):
                g.tick(40)  # (a fight's messages go by on their own)
                break  # something in the way: plan again
            d2 = r.dungeon()
            if not d2 or r.floor_no(d2) != floor_before:
                return "goto: l'étage a changé"
            now = r.monsters(d2)
            if sum(m["hp"] for m in now if m["team"]) < hp:
                return f"goto: arrêté en {leader(g)}, l'équipe a perdu des PV (un ennemi attaque)"
            near = [m for m in now if not m["team"] and abs(m["x"] - leader(g)[0]) <= 1 and abs(m["y"] - leader(g)[1]) <= 1]
            if near and i < len(route) - 1:
                return f"goto: arrêté en {leader(g)}, un ennemi est au contact ({near[0]['name']})"
        else:
            d2, at = r.dungeon(), leader(g)
            on_stairs = bool(d2) and at is not None and r.floor(d2).get(at) == ">"
            if on_stairs:
                g.tick(40)   # (its menu opens: an A pressed at once is lost)
            return f"arrivé en {at}" + (" : c'est l'escalier, son menu est ouvert (press \"a\" = avancer à l'étage "
                                        "suivant, \"b\" = annuler)" if on_stairs else "")
    return f"goto: arrêté en {leader(g)} (bloqué plusieurs fois : un message ou un menu attend peut-être, regarde l'image)"


def tap(g, keys, wait):
    for key in keys:
        g.emu.press(key)
    g.tick(6)
    for key in keys:
        g.emu.release(key)
    g.tick(wait)


def open_menu(g):
    """Opens the dungeon's menu; True once it shows: its left edge is on the picture, one light blue colour from
    top to bottom (the dungeon behind never is). The game can say it waits for a key and still lose it (it shows
    an ally eating, for some 60 frames): the key is asked again."""
    r = g.r
    x, y0, y1 = r.MENU_EDGE

    def shows():
        col = g.emu.frame()[y0:y1, x].astype(np.int16)
        return int(np.abs(col - col[0]).max()) < 4 and int(col[0][2]) > 200

    if shows():
        return True
    for _ in range(4):
        tap(g, [r.MENU_KEY], 24)
        if shows():
            return True
        g.tick(20)
        if shows():
            return True
    return False


LIST = menus.Menu()   # the dungeon's menus and lists (menus.Menu): up / down, the way planned from one read


def cursor_to(g, addr, row):
    """Moves an open menu's cursor to `row` (its byte at `addr` says where it is); True when it got there."""
    r = g.r
    return menus.walk(lambda: r.u(addr, 1), lambda k: tap(g, [k], 8), row, LIST, valid=lambda at: at < 16)


def arrow_row(g):
    """Sky: the row of the items list its arrow is on, read on the bottom screen (it blinks); None when not seen."""
    x0, x1, top, height = g.r.ARROW
    for _ in range(40):
        low = g.emu.frame()[192:384]
        band = low[28:180, x0:x1].astype(np.int16)
        ys = np.nonzero((band[:, :, 0] > 200) & (band[:, :, 1] > 200) & (band[:, :, 2] < 120))[0]
        if 4 <= len(ys) <= 16 and ys.max() - ys.min() <= 6:
            return int(round((28 + ys.mean() - top) / height))
        g.tick(2)
    return None


def close_menus(g, depth):
    for _ in range(depth):   # (one B more would open the menu again on the GBA)
        tap(g, ["b"], 16)


def use(g, k, who):
    """Uses the bag's item k (1 = the first of `bag:`): the menu, its second entry (the items), the item, the first
    entry of its own menu (eat, use, throw...), then the leader, or the team's member `who`, when the game asks
    for whom."""
    r = g.r
    d = r.dungeon()
    if not d:
        return "use: hors donjon : par le menu, à la main"
    if waiting(g, "use"):
        return waiting(g, "use")
    bag = r.bag()
    if not bag:
        return "use: le sac est vide"
    if not 1 <= k <= len(bag):
        return f"use: le sac a {len(bag)} objet(s) : use 1..{len(bag)}, dans l'ordre de `bag:`"
    if k > r.ITEM_ROWS:
        return f"use: {bag[k - 1][0]} est après la première page de la liste : par le menu, à la main"
    team = [m for m in r.monsters(d) if m["team"]]
    if any(m["leader"] and s in r.ASLEEP for m in team for s in m["status"].split(", ")):
        return "use: le meneur dort : il ne peut rien faire, les tours passent seuls (press wait300, puis relance)"
    if not 1 <= who <= max(1, len(team)):
        return f"use: l'équipe a {len(team)} membre(s) : use k 1..{len(team)}"
    if not ready(g):
        said = r.message()
        return ("use: un message s'est ouvert : « " + " / ".join(said) + " » (text), puis relance" if said else
                "use: le jeu n'attend pas de commande (le meneur dort ou ne peut pas agir) : regarde l'image, puis relance")
    what = bag[k - 1][0]
    undone = f"use: le curseur n'a pas pu être mis sur {{}} (menus refermés, rien n'a été fait) : passe par le menu à la main"
    if not open_menu(g):
        return "use: le menu ne s'est pas ouvert (rien n'a été fait) : regarde l'image, puis relance"
    if not cursor_to(g, r.MENU_CURSOR, 1):
        close_menus(g, 1)
        return undone.format("les objets")
    tap(g, ["a"], 30)                    # the items list
    if r.ITEM_CURSOR:
        there = cursor_to(g, r.ITEM_CURSOR, k - 1)
    else:
        there = menus.walk(lambda: arrow_row(g), lambda key: tap(g, [key], 8), k - 1, LIST, check=False)
    if not there:
        close_menus(g, 2)
        return undone.format(what)
    tap(g, ["a"], 30)                    # the item's own menu: its first entry is what it is for
    tap(g, ["a"], 14)
    d = r.dungeon()
    if d and r.u(d + r.D_IDLE, 1) == 1 and not r.message():
        # no turn has started: the game asks for whom (the leader first)
        if who > 1 and not cursor_to(g, r.WHO_CURSOR, who - 1):
            close_menus(g, 4)
            return undone.format(team[who - 1]["name"])
        tap(g, ["a"], 14)
    g.tick(12)
    ready(g, 900)
    d2 = r.dungeon()
    if not d2:
        return f"use: {what}, puis le donjon a été quitté"
    after, now = r.bag(), [m for m in r.monsters(d2) if m["team"]]
    gone = list(bag)
    for it in after:
        if it in gone:
            gone.remove(it)
    res = "use: " + (f"{', '.join(n for n, _ in gone)} utilisé" if gone else
                     f"{what} : le sac n'a pas changé (objet pas utilisé ? regarde l'image ; un menu est peut-être resté ouvert : B)")
    for a, b in zip(team, now):
        bits = [f"PV {a['hp']} → {b['hp']}" if a["hp"] != b["hp"] else "",
                f"faim {a['belly']} → {b['belly']}" if a["belly"] != b["belly"] else ""]
        if any(bits):
            res += f" ; {b['name']} : " + ", ".join(x for x in bits if x)
    said = r.message()
    return res + (f" ; message à l'écran : « {' / '.join(said)} » (text)" if said else "")


def kb_path(page, cur, want):
    """Sky's name keyboard: the fewest presses from the page `page` with the cursor on the key `cur` (column * 6 +
    row) to `want` (page, key): the arrows (round each row and each column, skipping the keys a page lacks: the
    commands column has no row 0, the À page's rows 3 and 6 are short), "select" (the other page, the cursor on its
    name in the commands column) and "a" on the commands ABC / À (that page, the cursor stays); None when none."""
    # each page: a grid of 14 columns of 6 keys (key = column * 6 + row), round both ways, its missing keys skipped
    grids = [menus.Menu(cols=14, rows=6, major="col", wrap=True,
                        cells=set(range(1, 6)) | {6 * c + r for r, row in enumerate(rows) for c in range(1, len(row) + 1)})
             for rows in SkyReader.KB_PAGES]

    def moves(at):
        pg, k = at
        for way in menus.WAYS:
            yield way, (pg, grids[pg].step(k, way))
        yield "select", (1 - pg, 2 - pg)
        if k in (1, 2) and k - 1 != pg:
            yield "a", (k - 1, k)
    return menus.search((page, cur), want, moves)


def kb_press(g, keys, took):
    """Presses `keys` on the name keyboard (the first held a little before the others) until took() says the game
    took them: up to three times, each given 24 frames to show it; True when it did."""
    for _ in range(3):
        g.emu.press(keys[0])
        if len(keys) > 1:
            g.tick(2)
            for k in keys[1:]:
                g.emu.press(k)
        g.tick(4)
        for k in keys:
            g.emu.release(k)
        for _ in range(12):
            g.tick(2)
            if took():
                g.tick(2)
                return True
    return False


def type_name(g, text, add=False, fin=False):
    """Sky: types `text` on the name keyboard on screen. What the name written already starts with in common is
    kept, the rest erased ("b" from the end, the typing place first put at the end with "r+right"); then each sign:
    the fewest presses to its key (kb_path) and "a". `add`: the text goes after the name written. `fin`: "start"
    (FIN) and "a" validate it. Every press is checked in the keyboard's work (pressed again when lost; the way
    computed again from where the cursor is)."""
    r = g.r
    if isinstance(r, RedReader) or not hasattr(r, "kb_work"):
        return "type: seulement dans Explorateurs du Ciel (DS) : ici, le nom se tape avec press"
    if not r.keyboard_open():
        return ("type: aucun clavier de saisie de nom à l'écran (rien n'a été tapé) : il s'ouvre quand le jeu demande "
                "un nom")
    _, _, _, most, _, name = r.kb_work()
    where = {}   # sign -> (page, key, byte)
    for pg, rows in enumerate(r.KB_PAGES):
        for row, signs in enumerate(rows):
            for col, b in enumerate(signs, 1):
                where.setdefault(r.signs(bytes([b])), (pg, 6 * col + row, b))
    bad = sorted({ch for ch in text if ch not in where})
    if bad:
        return ("type: pas sur le clavier : " + " ".join(f"« {ch} »" for ch in bad) + " (rien n'a été tapé) ; il a "
                "a..z, A..Z, 0..9, : + - , . ¡ ! ¿ ? ‘ ’ “ ” ♂ ♀ et l'espace (page ABC), les lettres accentuées "
                + "".join(r.signs(row) for row in r.KB_PAGES[1]) + " (page À)"
                + (" ; l'apostrophe du clavier est ’, les guillemets “ ”" if "'" in bad or '"' in bad else ""))
    want = (name if add else b"") + bytes(where[ch][2] for ch in text)
    if fin and not want:
        return "type: --fin avec un nom vide : le jeu ne le valide pas (FIN laisse le clavier ouvert ; rien n'a été tapé)"
    if len(want) > most:
        return (f"type: « {r.signs(want)} » fait {len(want)} signes, ce clavier en prend {most} au plus (rien n'a été "
                "tapé)")
    keep = 0
    while keep < min(len(name), len(want)) and name[keep] == want[keep]:
        keep += 1
    count = {"keys": 0, "erased": 0}

    def press(keys, took):
        count["keys"] += 1
        return kb_press(g, keys, took)

    def stop(why):
        kb = r.kb_work()
        now = f"« {r.signs(kb[5])} »" if kb and kb[5] else "vide"
        return (f"type: arrêté, {why} (nom en cours {now}, {count['keys']} touche(s) pressée(s)) : regarde l'image "
                "et l'état du clavier (state)")

    def field(k):   # (the work's field k now; None while it does not hold together)
        kb = r.kb_work()
        return kb[k] if kb else None

    if len(name) > keep or len(want) > keep:   # the typing place to the end of the name
        last = {}

        def place():   # (the typing place, the name's length; the work read kept)
            kb = last["kb"] = r.kb_work()
            return kb[4], len(kb[5])

        def end(keys):   # ("r+right" together: one place right, checked in the keyboard's work)
            return press(keys, lambda at=last["kb"][4]: field(4) not in (None, at))
        # (a full name keeps the place on its last letter: "b" there erases the last one too)
        res = menus.drive(place, end, tries=most + 1, step=lambda at: ["r", "right"], burst=True,
                          done=lambda at: at[0] >= min(at[1], most - 1))
        if res.why == "refused":
            return stop("la place de saisie ne va pas au bout du nom (r+right)")
    for _ in range(most + 1):   # erase what does not stay
        kb = r.kb_work()
        if not kb or not r.keyboard_open():
            return stop("le clavier s'est fermé")
        if len(kb[5]) <= keep:
            break
        if not press(["b"], lambda was=kb[5]: field(5) not in (None, was)):
            return stop("« b » n'efface pas")
        count["erased"] += 1
    if field(5) != want[:keep]:
        return stop("le nom effacé n'est pas celui attendu")
    for i in range(keep, len(want)):
        pg, key, _ = next(v for v in where.values() if v[2] == want[i])
        sign = r.signs(want[i:i + 1])
        last = {}

        def look():   # (the keyboard's page and key; the work read kept)
            kb = last["kb"] = r.kb_work()
            if not kb or not r.keyboard_open():
                return menus.Stop("le clavier s'est fermé")
            return kb[1], kb[2]

        def way(at, pg=pg, key=key, sign=sign):
            ways = kb_path(at[0], at[1], (pg, key))
            return ways[0] if ways else menus.Stop(f"aucun chemin vers « {sign} »")

        def go(k):
            was = last["kb"][1], last["kb"][2]
            return press([k], lambda: r.kb_work() is not None and r.kb_work()[1:3] != was)
        res = menus.drive(look, go, (pg, key), tries=40, step=way)
        if res.why == "stop":
            return stop(res.said)
        if res.why == "refused":
            return stop(f"le curseur ne bouge pas vers « {sign} » ({res.key})")
        if not res:
            return stop(f"le curseur n'arrive pas sur « {sign} »")
        kb = last["kb"]
        if not press(["a"], lambda was=kb[5]: field(5) not in (None, was)):
            return stop(f"« a » n'a pas tapé « {sign} »")
        if field(5) != want[:i + 1]:
            return stop(f"« {sign} » tapé, mais le nom n'est pas celui attendu")
    kb = r.kb_work()
    typed = f"« {r.signs(kb[5])} »" if kb[5] else "vide"

    def res():
        return (f"type: nom {typed} ({len(kb[5])} lettre(s) sur {most} au plus ; {count['erased']} effacée(s), "
                f"{len(want) - keep} tapée(s), {count['keys']} touche(s) pressée(s))")
    if not fin:
        return res() + (" ; pas encore validé : press \"start a\" (FIN) le valide, ou relance avec --fin" if kb[5] else
                        " ; FIN ne valide pas un nom vide : tape un nom (./g type \"Nom\")")
    if kb[2] != 5 and not press(["start"], lambda: field(2) == 5):
        return res() + " ; « start » n'a pas mis le curseur sur FIN (pas validé) : regarde l'image"
    count["keys"] += 1
    tap(g, ["a"], 2)   # (once: a second "a" would answer the question that follows)
    for _ in range(60):
        if not r.keyboard_open():
            break
        g.tick(2)
    else:
        return res() + " ; « a » sur FIN n'a pas fermé le clavier : regarde l'image"
    for _ in range(60):   # (the game's question on the name comes)
        if r.message() or r.choices():
            break
        g.tick(2)
    said = r.message()
    return (res() + " ; validé (FIN)" + (f" ; message à l'écran : « {' / '.join(said)} »" if said else "")
            + (" ; le jeu pose une question (sous screen:) : réponds avec press" if r.choices() else ""))


def fight(g, n):
    """One attack on the enemy in contact, after turning to it: the plain attack (n = 0: A), or the leader's move
    n (1..4) through the menu (menu, its first entry = the moves, the move, its first entry = use it)."""
    r = g.r
    d = r.dungeon()
    if not d:
        return "fight: hors donjon"
    if waiting(g, "fight"):
        return waiting(g, "fight")
    grid, mons, _, _ = r.picture_of(d)
    me = next((m for m in mons if m["leader"]), None)
    if me is None:
        return "fight: meneur introuvable"
    if any(s in r.ASLEEP for s in me["status"].split(", ")):
        return f"fight: {me['name']} dort : il ne peut rien faire, les tours passent seuls (press wait300, puis relance)"
    moves = me["moves"]
    if not 0 <= n <= 4 or n > len(moves):
        return f"fight: {me['name']} a {len(moves)} capacité(s) : fight (attaque de base) ou fight 1..{max(1, len(moves))}"
    if n and moves[n - 1][1] <= 0:
        return f"fight: plus de PP pour {moves[n - 1][0]}"

    def blocked(m):   # (no blow goes round a wall's corner)
        ax, ay = m["x"] - me["x"], m["y"] - me["y"]
        return bool(ax and ay) and (grid.get((me["x"] + ax, me["y"]), "#") in "# " or grid.get((me["x"], me["y"] + ay), "#") in "# ")

    def dist(m):
        return max(abs(m["x"] - me["x"]), abs(m["y"] - me["y"]))

    def in_line(m, most):
        """`m` is straight ahead in one of the eight ways, at most `most` tiles, with nothing between."""
        ax, ay = m["x"] - me["x"], m["y"] - me["y"]
        if not 1 <= dist(m) <= most or (ax and ay and abs(ax) != abs(ay)):
            return False
        sx, sy = (ax > 0) - (ax < 0), (ay > 0) - (ay < 0)
        between = [(me["x"] + sx * k, me["y"] + sy * k) for k in range(1, dist(m))]
        return all(grid.get(t, "#") not in "# " and not any((o["x"], o["y"]) == t for o in mons) for t in between)

    foes = [m for m in mons if not m["team"]]
    target, reach = (r.move_range(me["move_ids"][n - 1]) if n and len(me.get("move_ids", [])) >= n else None) or (0, 0)
    foe = way = None
    if not (target in (1, 3, 6) or reach in (3, 6, 7)):   # (the user, the team, the room, the floor: no aim)
        most = {4: 2, 9: 2, 5: 10}.get(reach, 1)
        corners = reach in (1, 4, 8, 9)
        ok = [m for m in foes if (dist(m) == 1 if reach == 2 else in_line(m, most))]
        if not ok:
            return ("fight: aucun ennemi au contact : approche-toi (goto x y s'arrête devant lui)" if most == 1 else
                    f"fight: aucun ennemi en ligne droite à {most} cases ou moins, sans rien entre : approche-toi")
        foe = min(ok, key=lambda m: (not corners and dist(m) == 1 and blocked(m), dist(m), m["hp"]))
        if not corners and dist(foe) == 1 and blocked(foe):
            return f"fight: {foe['name']} est en diagonale derrière un coin de mur : aucun coup ne passe, déplace-toi d'une case"
        sx, sy = (foe["x"] > me["x"]) - (foe["x"] < me["x"]), (foe["y"] > me["y"]) - (foe["y"] < me["y"])
        way = next(w for w, a in WAYS.items() if a == (sx, sy))
    before = {(m["x"], m["y"], m["name"]): m["hp"] for m in mons}
    if not ready(g):
        said = r.message()
        return ("fight: un message s'est ouvert : « " + " / ".join(said) + " » (text), puis relance" if said else
                "fight: le jeu n'attend pas de commande (le meneur dort ou ne peut pas agir, les tours passent seuls) : "
                "regarde l'image, puis relance")
    if way and r.TURN_KEY:
        g.emu.press(r.TURN_KEY)
        g.tick(4)
        tap(g, way.split("+"), 8)
        g.emu.release(r.TURN_KEY)
        g.tick(8)
    elif way:
        tap(g, way.split("+"), 14)
    if n == 0:
        what = "attaque de base"
        for _ in range(3):   # (asked again while no turn starts: the key was lost)
            tap(g, ["a"], 12)
            d2 = r.dungeon()
            if not d2 or r.u(d2 + r.D_IDLE, 1) != 1 or r.message():
                break
            g.tick(20)
    else:
        what = moves[n - 1][0]
        if not open_menu(g):
            return "fight: le menu ne s'est pas ouvert (rien n'a été fait) : regarde l'image, puis relance"
        if not cursor_to(g, r.MENU_CURSOR, 0):   # (the menu too opens where it was left)
            close_menus(g, 1)
            return "fight: le menu n'a pas pu être remis sur les capacités (refermé, rien n'a été fait) : passe par le menu à la main"
        tap(g, ["a"], 24)                # the menu's first entry: the leader's moves
        # (the list opens where it was left, not on its first move)
        if not menus.walk(lambda: r.u(r.MOVE_CURSOR, 1), lambda k: tap(g, [k], 8), n - 1, LIST,
                          valid=lambda at: at < len(moves)):
            close_menus(g, 2)
            return f"fight: le curseur n'a pas pu être mis sur {what} (menus refermés, rien n'a été fait) : passe par le menu à la main"
        tap(g, ["a"], 24)                # the move's own menu: its first entry uses it
        tap(g, ["a"], 10)
    g.tick(12)
    ready(g, 900)   # the turn plays (the blow, then the others), or a box opens
    d2 = r.dungeon()
    if not d2:
        return f"fight: {what}, puis le donjon a été quitté"
    after = r.monsters(d2)
    mine = next((m for m in after if m["leader"]), me)
    if foe:
        # (the same monster: its entity, and its species: a slot freed by a K.O. may be used again)
        now = next((m for m in after if m["entity"] == foe["entity"] and m["name"] == foe["name"]), None)
        same = now if now and (now["x"], now["y"]) == (foe["x"], foe["y"]) else None
        moved = now if now and not same else None
        res = f"fight: {what} sur {foe['name']} ({way}" + (f", à {dist(foe)} cases" if dist(foe) > 1 else "") + ") : " + (
            f"PV adverses {foe['hp']} → {same['hp']}" + (" (raté ou sans effet)" if same["hp"] == foe["hp"] else "") if same
            else f"il a bougé en ({moved['x']},{moved['y']}), PV {foe['hp']} → {moved['hp']}" if moved
            else f"{foe['name']} n'est plus là (K.O.)")
    else:
        hit = [f"{m['name']} {before[k]} → {m['hp']}" for m in after for k in [(m["x"], m["y"], m["name"])]
               if not m["leader"] and k in before and m["hp"] != before[k]]
        res = (f"fight: {what} (" + {3: "toute la pièce", 6: "tout l'étage", 7: "sur soi"}.get(reach, "sur l'équipe") + ") : "
               + ("PV qui changent : " + ", ".join(hit) if hit else "aucun PV n'a changé (effet sur les stats ou raté : regarde l'image)"))
    if mine["hp"] != me["hp"]:
        res += f", mes PV {me['hp']} → {mine['hp']}"
    if n and len(mine["moves"]) >= n and mine["moves"][n - 1][1] >= moves[n - 1][1]:
        res += f" ; les PP de {what} n'ont pas baissé : la capacité n'est peut-être pas partie, regarde l'image"
    said = r.message()
    return res + (f" ; message à l'écran : « {' / '.join(said)} » (text)" if said else "")


def map_view(g):
    r = g.r
    d = r.dungeon()
    if not d:
        return ground_map(g) if hasattr(r, "place") else "map: hors donjon : lis l'image"
    grid, mons, items, me = r.picture_of(d)
    useful = [p for p, c in grid.items() if c not in "# "]
    x0, x1 = max(0, min(p[0] for p in useful) - 1), min(W - 1, max(p[0] for p in useful) + 1)
    y0, y1 = max(0, min(p[1] for p in useful) - 1), min(H - 1, max(p[1] for p in useful) + 1)
    lines = ["    " + "".join(str(x // 10 % 10) if x % 10 == 0 else " " for x in range(x0, x1 + 1)),
             "    " + "".join(str(x % 10) for x in range(x0, x1 + 1))]
    lines += [f"{y:3d} " + "".join(grid[(x, y)] for x in range(x0, x1 + 1)) for y in range(y0, y1 + 1)]
    lines.append("@ = meneur, A = allié, E = ennemi, o = objet, ^ = piège vu, > = escalier, ~ = eau ou lave, # = mur")
    return "\n".join(lines)


# the ops server.Game routes here (server.ROUTED, and use / type): op -> its function, with its arguments
OPS = opreg.Registry("ram_pmd", home=__name__)
OPS.add("walk", "walk", args=lambda c: (int(c.get("dx", 0)), int(c.get("dy", 0))))
OPS.add("goto", "goto", args=lambda c: (int(c["dx"]), int(c["dy"])))
OPS.add("map", "map_view")
OPS.add("text", "text")
OPS.add("fight", "fight", args=lambda c: (int(c.get("n", 0) or 0),))
OPS.add("use", "use", args=lambda c: (int(c.get("n", 0) or 0), int(c.get("who", 1) or 1)))
OPS.add("type", "type_name", args=lambda c: (str(c.get("text") or ""), bool(c.get("add")), bool(c.get("fin"))))  # (Sky)


def run(g, op, cmd):
    if hasattr(g.r, "language"):
        g.r.language()   # (the names a command answers with: the game's language, as in `state`)
    entry = OPS.get(op)
    if entry is None:
        return f"{op}: pas disponible dans ce jeu : utilise press et lis l'image"
    return entry(g, op, cmd)

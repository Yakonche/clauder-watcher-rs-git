"""The commands of a Gen 4 game (Diamond, Pearl, Platinum, HeartGold, SoulSilver), on what ram4.Gen4Reader reads:
walk, goto, map, text, fight, run. `g` is the server's Game (its emulator, its reader `g.r`).

Coordinates are the map's own tiles (x to the east, y to the south: the game calls it z), the ones `state` gives.
"""
from collections import deque
from heapq import heappop, heappush

import numpy as np

import balls as ballmath
import menus
import opreg
import repel

OPS = opreg.Registry("play4", home=__name__)   # the ops server.Game routes here (server.ROUTED): @OPS.op

STEP = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
LEDGE = {">": "right", "<": "left", "^": "up", "v": "down"}
FREE = '."=,:%'   # (= : a raised walkway or a bridge, Gen 5: two levels, one of them walkable; , : % a marsh's mud)
DEEP, DEEP_STEPS = ":%", 10   # (deep mud: the player sinks at each tile, getting out takes as long as ~10 steps)
# the battle's buttons on the touch screen (bottom screen pixels): the big FIGHT button, the four moves, RUN
FIGHT, MOVES, RUN = (128, 84), ((64, 48), (192, 48), (64, 112), (192, 112)), (128, 176)


def where(g):
    m, x, y = g.r.position()
    return f"{x},{y}" + ("" if m == "-" else f" (carte {m})")


def walk_dir(g, d, n):
    """Holds a direction until the player has moved n tiles; (tiles done, why it stopped or ""). A ledge jumped
    is two tiles for one press (Gen 5: the tile changes twice on the way; counted from the start either way)."""
    r, done, still, lum = g.r, 0, 0, []
    if not r.on_map():
        return 0, "pas sur la carte (combat, menu ou autre écran)"
    if r.busy():
        return 0, "une scène ou un dialogue est en cours (./g text)"
    last = start = r.position()
    g.emu.press(d)
    try:
        while done < n:
            g.tick(1)
            pos = r.position()
            if pos[0] != last[0] and not (hasattr(r, "seamless") and r.seamless(last[0], pos[0]) and r.on_map()
                                          and abs(pos[1] - last[1]) + abs(pos[2] - last[2]) <= 2):
                g.emu.release(d)
                g.tick(60)
                return done + 1, "la carte a changé"
            if pos[0] != last[0]:
                # (the next zone of the same matrix, entered with no door: the coordinates go on, so does the walk)
                last, start = (pos[0],) + tuple(last[1:]), (pos[0],) + tuple(start[1:])
            if pos != last:
                done, last, still = max(done + 1, abs(pos[1] - start[1]) + abs(pos[2] - start[2])), pos, 0
                continue
            still += 1
            if getattr(r, "FLASH", False):   # (Gen 5: the top screen's brightness while the player stands)
                lum.append(float(g.emu.frame()[:192:4, ::4].mean()))
            if not r.on_map():
                return done, "interrompu (combat, dialogue ou menu)"
            if still > 12 and sunk(r):
                g.emu.release(d)
                if not wade(g, d):
                    return done, "enlisé dans la boue profonde"
                pos, still = r.position(), 0
                if pos[0] == last[0] and pos != last:
                    done, last = max(done + 1, abs(pos[1] - start[1]) + abs(pos[2] - start[2])), pos
                if done < n:
                    g.emu.press(d)
                continue
            if still > 44:
                return done, stood_still(g, d, lum)
    finally:
        g.emu.release(d)
    g.tick(18)  # the last step ends
    for _ in range(30):  # (a jump lasts longer: Gen 5 says when the player stands still)
        if not getattr(r, "moving", lambda: False)():
            break
        g.tick(1)
    pos = r.position()
    if pos[0] == start[0]:   # (released in a jump's first half: it lands one tile further)
        done = max(done, abs(pos[1] - start[1]) + abs(pos[2] - start[2]))
    return done, ""


def sunk(r):
    return hasattr(r, "sunk") and r.sunk()


def wade(g, d):
    """Out of the deep mud: the way d and the opposite one in turn (the 7th press frees the player and he steps that way:
    d). True once free, or gone from the map (a wild Pokémon)."""
    other = {"left": "right", "right": "left", "up": "down", "down": "up"}[d]
    for k in range(15):
        if not g.r.on_map() or not g.r.sunk():
            break
        g.press((d, other)[k % 2], hold=8, after=4)
    g.tick(8)   # (the step ends)
    return not g.r.on_map() or not g.r.sunk()


def stood_still(g, d, lum):
    """walk_dir's word once the player has not moved for 45 frames (lum: the top screen's brightness meanwhile,
    Gen 5): "interrompu ..." when a battle comes (a wild Pokémon's flash, a scene before it), else "bloqué vers d"
    (the direction released on the way)."""
    r = g.r
    if lum and max(lum[-45:]) - min(lum[-45:]) > 40:
        # a wild Pokémon's flash (met on the last step): the battle comes about 130 frames later
        g.emu.release(d)
        for _ in range(50):
            g.tick(5)
            if not r.on_map():
                return "interrompu (combat, dialogue ou menu)"
    if r.busy():
        g.emu.release(d)
        if battle_start(g):   # (Gen 4: a wild Pokémon's flash is a scene for the reader)
            return "interrompu (combat, dialogue ou menu)"
        if r.busy():
            return "une scène ou un dialogue a commencé (./g text)"
    return f"bloqué vers {d}"


def battle_start(g, limit=400):
    """A wild Pokémon met on a step: the map stays a moment while the screen flashes (a scene for the reader: ~90
    frames in Gen 4, ~20 in Gen 5), then the map is left and the battle's Pokémon are in memory ~60 frames later
    (its command menu comes after the intro, ~700 frames). Waits for them: True once a battle is read; False at once
    on the map with no scene, after ~150 frames of a scene on the map (a dialogue), on a map change (a door), or
    when no battle came (a menu)."""
    r = g.r
    start = r.position()[0]
    for k in range(limit // 5):
        if r.on_map():
            if not r.busy() or k > 30 or r.position()[0] != start:
                return False
        elif r.read_state().get("battle"):
            g.tick(10)   # (its very first reading can be off: a trainer's for a frame)
            return bool(r.read_state().get("battle"))
        g.tick(5)
    return False


STARTED = " (le combat commençait : attendu qu'il demande une commande)"


def settle(g, start_map):
    """After a move: a door or stairs just taken start a change of map (a fade, then the new map). Waits for it;
    " : la carte a changé" when it did."""
    r = g.r
    for _ in range(60):
        if r.on_map() and not r.busy():
            break
        g.tick(5)
        if r.position()[0] not in (start_map, "-") and r.on_map() and not r.busy():
            break
    return " : la carte a changé" if r.position()[0] not in (start_map, "-") else ""


@OPS.op("walk", args=lambda c: (int(c.get("dx", 0)), int(c.get("dy", 0))))
@repel.told
def walk(g, dx, dy):
    total, start, jumped = 0, g.r.position()[0], False
    for d, n in (("right" if dx > 0 else "left", abs(dx)), ("down" if dy > 0 else "up", abs(dy))):
        if n:
            done, why = walk_dir(g, d, n)
            jumped = jumped or done > n   # (the last press jumped a ledge: one tile more)
            total += done
            if why:
                note = settle(g, start) if not why.startswith("une scène") else ""   # (a message waits)
                return f"{why} après {total} pas, en {where(g)}" + note
    note = settle(g, start)
    return f"{total} pas, en {where(g)}" + (" (un rebord sauté : 2 cases d'un coup)" if jumped else "") + note


def path(grid, npcs, start, goal, ways=None, entries=None, free=FREE, levels=None):
    """Shortest list of (direction, tile reached) from start to goal, None when there is none. Doors are only
    entered as the goal (`entries`: the way a door must be walked into, when only one works); a ledge is jumped
    its way only (the player lands one tile further). levels (Gen 5): {tile: height} of the flat tiles; no step
    between two of them more than a tile apart (a raised platform's edge: its stairs, sloped, have none). Deep mud is
    gone round when the way is not much longer."""
    seen, cost, todo, count = {start: None}, {start: 0}, [(0, 0, start)], 0
    while todo:
        spent, _, cur = heappop(todo)
        if spent > cost[cur]:   # (reached by a better way since)
            continue
        if cur == goal:
            out = []
            while seen[cur]:
                prev, d = seen[cur]
                out.append((d, cur))
                cur = prev
            return out[::-1]
        for d, (ax, ay) in STEP.items():
            nxt = (cur[0] + ax, cur[1] + ay)
            c = grid.get(nxt, "?")
            jump = LEDGE.get(c) == d
            if jump:   # (a ledge: jumped its way only, the player lands one tile further)
                nxt = (nxt[0] + ax, nxt[1] + ay)
                c = grid.get(nxt, "?")
            if jump and c not in free:
                continue
            if not jump and not (c in free or (c == "D" and nxt == goal and (entries or {}).get(nxt, d) == d)):
                continue
            if not jump and levels and cur in levels and nxt in levels and abs(levels[cur] - levels[nxt]) > 1.25:
                continue
            total = spent + (DEEP_STEPS if c in DEEP else 1)
            if total >= cost.get(nxt, total + 1) or (nxt in npcs and nxt != goal):
                continue
            seen[nxt], cost[nxt], count = (cur, d), total, count + 1
            heappush(todo, (total, count, nxt))
    return None


@OPS.op("goto", args=lambda c: (int(c["dx"]), int(c["dy"])))
@repel.told
def goto(g, tx, ty):
    r = g.r
    if not r.on_map():
        return "goto: pas sur la carte (combat, menu ou autre écran)"
    start_map = r.position()[0]
    for _ in range(6):
        grid, npcs, me, ways = r.walk_grid()
        if me == (tx, ty):
            if me in ways:  # stairs, a door mat: taken by walking on from the tile, their way
                walk_dir(g, ways[me], 1)
                note = settle(g, start_map)
                return f"arrivé en {where(g)}" + note
            return f"arrivé en {where(g)}"
        if (tx, ty) not in grid:
            return f"goto: ({tx},{ty}) n'est pas dans la partie chargée de la carte (voir ./g map) ; position {where(g)}"
        # surfing (the player is on water): water and land can both be walked; from land, water is entered with
        # Surf, by hand (the game asks)
        free = FREE + "~" if grid.get(me) == "~" else FREE
        if grid.get((tx, ty)) == "~" and free == FREE:
            return (f"goto: ({tx},{ty}) est sur l'eau : va au bord, tourne-toi vers l'eau (press \"<direction>\"), press \"a\" "
                    f"et réponds {r.word('yes')} à Surf (il faut Surf et son badge) ; sur l'eau, goto marche sur l'eau et accoste ; "
                    f"position {where(g)}")
        levels = getattr(r, "levels", None)   # (Gen 5: the flat tiles' heights)
        route = path(grid, npcs, me, (tx, ty), ways, getattr(r, "entries", None), free, levels)
        if route is None:
            # a person or an object on the goal: stop next to it
            near = [(tx + ax, ty + ay) for ax, ay in STEP.values()]
            routes = [p for p in (path(grid, npcs, me, n, free=free, levels=levels) for n in near
                                  if grid.get(n, "?") in free and n not in npcs) if p is not None]
            if not routes:
                return f"goto: pas de chemin vers ({tx},{ty}) depuis {where(g)} (mur, eau, rebord ?) : regarde ./g map"
            route = min(routes, key=len)
            if not route:
                return f"à côté de ({tx},{ty}), en {where(g)}"
        repel.planned(g, len(route))
        if (tx, ty) in npcs and route[-1][1] == (tx, ty):   # (someone or something stands there: beside it, turned to it)
            face, beside = route[-1][0], route[-2][1] if len(route) > 1 else me
            if len(route) > 1:
                said, start_map = follow(g, route[:-1], me, grid, ways, beside, start_map)
                if said is None:
                    continue
                if not said.startswith("arrivé") or r.position()[1:] != beside or sunk(r):
                    return said
            g.press(face, hold=4)
            return f"à côté de ({tx},{ty}), tourné vers lui, en {where(g)}"
        said, start_map = follow(g, route, me, grid, ways, (tx, ty), start_map)
        if said is not None:
            return said
    return f"goto: arrêté en {where(g)} (chemin bloqué plusieurs fois)"


def follow(g, route, me, grid, ways, goal, start_map):
    """goto's walk along `route` (from me), a straight run at a time: (goto's answer, the map it started on) once
    done, stopped or moved to another map; (None, the map) to plan again (blocked, one step short, or on into the
    next zone of the same matrix: then the new zone)."""
    r = g.r
    tx, ty = goal
    i = 0
    while i < len(route):
        d = route[i][0]
        n = 1
        while i + n < len(route) and route[i + n][0] == d:
            n += 1
        # (in tiles: a ledge is one entry of the route and two tiles)
        here = route[i - 1][1] if i else me
        tiles = abs(route[i + n - 1][1][0] - here[0]) + abs(route[i + n - 1][1][1] - here[1])
        done, why = walk_dir(g, d, tiles)
        if r.position()[0] != start_map:
            settle(g, start_map)
            now = r.position()
            # (Gen 5 outdoors: the next zone of the same matrix, entered with no door, on the route: the
            # coordinates go on, so does the walk to a goal in the new zone)
            if (hasattr(r, "seamless") and r.seamless(start_map, now[0]) and r.on_map() and not r.busy()
                    and now[1:] in [t for _, t in route]):
                return None, now[0]
            return f"la carte a changé, en {where(g)}", start_map
        if why.startswith("interrompu") or why.startswith("pas sur"):
            return f"{why}, en {where(g)}", start_map
        # a door that opens before the map changes (Gen 5: a script runs meanwhile): not a scene
        if r.busy() and grid.get(tuple(r.position()[1:])) == "D" and door_opens(g, start_map):
            return f"la carte a changé, en {where(g)}", start_map
        if r.busy() and not why.startswith("une scène") and battle_start(g):   # (a wild Pokémon met on the last step: its flash, then the battle)
            return f"interrompu (combat, dialogue ou menu), en {where(g)}", start_map
        if r.busy():
            return f"une scène ou un dialogue a commencé (./g text), en {where(g)}", start_map
        if done < tiles or (r.position()[1], r.position()[2]) != route[i + n - 1][1]:
            return None, start_map  # blocked (someone moved in the way): plan again
        i += n
    note = settle(g, start_map)
    if not note and r.position()[1:] != (tx, ty) and r.position()[0] == start_map:
        return None, start_map   # (one step short: leaving the water, the jump ashore took a step's turn: once more)
    if not note and (tx, ty) in ways and r.position()[1:] == (tx, ty):
        walk_dir(g, ways[(tx, ty)], 1)
        note = settle(g, start_map)
    return f"arrivé en {where(g)}" + note, start_map


def door_opens(g, start_map):
    """follow's wait at a door that opens before the map changes: True once the map changed (settled), False when
    the script ended first or after 150 frames."""
    r = g.r
    for _ in range(15):
        g.tick(10)
        if r.position()[0] != start_map:
            settle(g, start_map)
            return True
        if not r.busy():
            return False
    return False


@OPS.op("map")
def map_view(g):
    r = g.r
    grid, npcs, me, ways = r.walk_grid()
    if not grid or me is None:
        return "map: pas sur la carte (combat, menu ou autre écran)"
    # what can be reached from the player without crossing a wall (a room's piece of map is mostly empty space
    # outside its walls)
    useful, todo = {me}, deque([me])
    while todo:
        x, y = todo.popleft()
        for ax, ay in STEP.values():
            n = (x + ax, y + ay)
            if n not in useful and grid.get(n, "?") not in "#?":
                useful.add(n)
                todo.append(n)
    x0, x1 = max(min(p[0] for p in useful) - 1, min(p[0] for p in grid)), min(max(p[0] for p in useful) + 1, max(p[0] for p in grid))
    y0, y1 = max(min(p[1] for p in useful) - 1, min(p[1] for p in grid)), min(max(p[1] for p in useful) + 1, max(p[1] for p in grid))
    lines = ["     " + "".join(str(x // 10 % 10) if x % 10 == 0 else " " for x in range(x0, x1 + 1)),
             "     " + "".join(str(x % 10) for x in range(x0, x1 + 1))]
    # (the reader tells the characters from the item balls and the things by their sprites: the same 'N' in the rows;
    # a trainer not beaten yet: '!', the games' own mark when one spots the player)
    objs = [o for o in (r.map_objects(detail=True) if hasattr(r, "map_objects") else ())
            if x0 <= o["x"] <= x1 and y0 <= o["y"] <= y1]
    fresh = {(o["x"], o["y"]) for o in objs if o["kind"] == "person" and o.get("trainer") == "new"}
    for y in range(y0, y1 + 1):
        lines.append(f"{y:4d} " + "".join("@" if (x, y) == me else ("!" if (x, y) in fresh else "N") if (x, y) in npcs
                                          else grid.get((x, y), "?") for x in range(x0, x1 + 1)))
    doors = sorted(p for p in useful if grid.get(p) == "D")
    npcs = {p for p in npcs if x0 <= p[0] <= x1 and y0 <= p[1] <= y1}
    bridge = ("= = passerelle ou pont (deux niveaux : la 1re ligne de state dit si tu es dessus ou dessous ; d'en bas "
              "on passe dessous, on y monte par la rampe à son bout ; un pas de côté depuis le haut fait sauter en bas), "
              if "=" in grid.values() else "")
    if not {",", ":", "%"}.isdisjoint(grid.values()):
        bridge += ("% = hautes herbes dans la boue profonde (là aussi des sauvages attaquent), "
                   ", = boue (aucun sauvage), : = boue profonde (on s'enlise à chaque case : goto la contourne, goto et "
                   "walk en sortent seuls ; à la main : alterner deux directions, 7 appuis), ")
    lines.append('@ = moi, N = personnage ou objet, ' + ("! = dresseur pas encore battu (il te défie s'il te voit ou "
                 "si tu lui parles), " if fresh else "") + '# = mur, " = hautes herbes, ~ = eau (Surf), ' + bridge
                 + '< > ^ v = rebord (sens du saut), ? = pas chargé')
    fr = {"right": "vers l'est", "left": "vers l'ouest", "up": "vers le nord", "down": "vers le sud"}
    lines.append("D = portes / escaliers / passages (goto x y les prend) : "
                 + (", ".join(f"({x},{y})" + (f" puis un pas {fr[ways[(x, y)]]}" if (x, y) in ways else "") for x, y in doors) or "aucun"))
    if not objs:
        lines.append("personnages : " + (", ".join(f"({x},{y})" for x, y in sorted(npcs)) or "aucun"))
    else:
        pick = {kind: sorted((o for o in objs if o["kind"] == kind), key=lambda o: (o["x"], o["y"]))
                for kind in ("person", "item", "thing")}
        seen = lambda o: f"({o['x']},{o['y']})" + (f" tourné {fr[o['facing']]}" if o["facing"] else "")  # noqa: E731
        if fresh:
            lines.append("dresseurs pas encore battus (!) : "
                         + ", ".join(seen(o) for o in pick["person"] if (o["x"], o["y"]) in fresh))
        lines.append("personnages : " + (", ".join(seen(o) for o in pick["person"] if (o["x"], o["y"]) not in fresh)
                                         or "aucun"))
        if pick["item"]:
            lines.append("objets au sol (face à lui, press \"a\" le ramasse) : "
                         + ", ".join(f"({o['x']},{o['y']})" for o in pick["item"]))
        if pick["thing"]:
            lines.append("choses (obstacles, panneaux, baies...) : "
                         + ", ".join(f"({o['x']},{o['y']}) {o.get('what', 'objet')}" for o in pick["thing"]))
    lines.append("(seule la partie de carte autour de moi est chargée : jusqu'à 64x64 cases)")
    return "\n".join(lines)


def box_still(g, limit=240):
    """Runs until the text box (bottom of the top screen) has stopped changing: a text is printed letter by letter."""
    last, calm = None, 0
    for _ in range(limit):
        g.tick(1)
        frame = g.emu.frame()
        box = np.concatenate([frame[a:b, 8:232] for a, b in getattr(g.r, "TEXT_ROWS", ((144, 192),))]).astype(np.int16)
        if last is not None and np.count_nonzero(np.abs(box - last).sum(axis=2) > 24) < 20:
            calm += 1
            if calm >= 14:
                return
        else:
            calm = 0
        last = box


def box_open(g):
    """A text box is on screen: the bottom of the top screen is mostly white (the box's paper)."""
    if hasattr(g.r, "box_open"):  # (Gen 5: a balloon up or down)
        return g.r.box_open(g.emu.frame())
    box = g.emu.frame()[152:186, 16:224]
    return np.count_nonzero(box.min(axis=2) > 225) > 0.6 * box.shape[0] * box.shape[1]


@OPS.op("text", args=lambda c: (int(c.get("n", 20)),))
def text(g, n):
    """Presses A through a dialogue, at most n times; stops when the text box is closed, or when a menu appears
    (a choice to make: the game waits for it). The texts read end up under `screen:`."""
    r, presses, why = g.r, 0, "le dialogue est fini"
    touched = {"keep": 0, "cgear": 0}   # (touches, apart from the A presses: what the summary says it did)
    said = list(r.said)
    r.look_texts()
    while True:
        box_still(g)
        said += [s for s in r.look_texts() if s not in said]
        if switch_ask(g):
            tap(g, keep_at(g), 40)
            touched["keep"] += 1
            said.append(keep_note(g))
            continue
        # (Gen 5: the C-Gear's own messages, on the touch screen: a touch on them passes them (A does not in Black /
        # White); its question waits)
        cgear = r.cgear_box(g.emu.frame()) if hasattr(r, "cgear_box") and r.on_map() else None
        if cgear == "question":
            why = r.cgear_ask()
            break
        if cgear:
            if presses + touched["cgear"] >= n:
                why = "le dialogue continue"
                break
            tap(g, r.CGEAR_MSG, 40)
            touched["cgear"] += 1
            continue
        sign = r.signpost() if hasattr(r, "signpost") and r.on_map() else None
        if sign is not None:   # (Gen 4: a signboard's window, shown while facing it: no A wanted)
            why = r.sign_note(sign)
            break
        # (the PC's storage system: its own screen, read in memory; A there takes what the cursor is on)
        storage = r.storage_screen() if hasattr(r, "storage_screen") else None
        if storage:
            why = f"le système de stockage du PC est ouvert : {storage['text']}"
            break
        if r.choices:
            why = (f"un menu attend : {r.menu_note}" if getattr(r, "menu_note", "") else
                   "un choix attend : " + " / ".join(r.choices))
            break
        forget = forget_screen(g) or team_screen(g)
        if forget:
            why = f"le jeu attend un choix sur l'écran tactile : {forget}"
            break
        if battle_menu(g) and (hasattr(r, "battle_menu") or not box_open(g) or r.read_state().get("battle")):
            # (Gen 4: a battle someone else plays, the lesson on catching: its texts over the command screen want A)
            why = "le combat attend ta commande (./g fight n, ou touch)"
            break
        if not r.on_map() and turn_of(g)[1] in ("moves", "target") and r.read_state().get("battle"):
            # (Gen 4: the list of moves or a double battle's target question: A would take what its cursor is on)
            why = ("le combat attend ta commande : la liste des attaques ou le choix de la cible est ouvert sur l'écran "
                   "tactile (./g fight k [cible], ou touch ; press \"b\" revient au menu)")
            break
        if two_choice(g):
            why = two_note(g)
            break
        if getattr(r, "menu_note", "").startswith("shop_message"):
            # (HeartGold / SoulSilver's Mart: the clerk speaks on the touch screen, no box on the top one: A)
            if presses >= n:
                why = "le dialogue continue"
                break
            g.emu.press("a")
            g.tick(4)
            g.emu.release("a")
            g.tick(30)
            presses += 1
            continue
        if hasattr(r, "box_open") and not box_open(g) and r.read_state().get("battle"):
            # a battle's text has no box to see in Gen 5 (a dark strip over the picture): A passes it, until the
            # battle asks for a command or ends (a battle someone else plays: the lesson on catching)
            if presses >= n:
                why = "le combat continue (./g text encore, ou regarde l'image)"
                break
            g.emu.press("a")
            g.tick(4)
            g.emu.release("a")
            g.tick(26)
            presses += 1
            continue
        if not box_open(g):
            # between two texts of a scene (someone walks, an animation): the box comes back
            ended, why = box_back(g, why)
            if ended:
                break
            continue
        if presses >= n:
            why = "le dialogue continue"
            break
        g.emu.press("a")
        g.tick(4)
        g.emu.release("a")
        g.tick(6)
        presses += 1
    choices = r.choices
    r.said, r.choices = said[-8:], choices
    did = [f"{presses} appui(s) sur A"] if presses or not any(touched.values()) else []
    if touched["cgear"]:
        did.append(f"{touched['cgear']} touche(s) sur le message du C-Gear (écran du bas, {r.CGEAR_MSG[0]} {r.CGEAR_MSG[1]})")
    if touched["keep"]:
        did.append(f"{touched['keep']} touche(s) sur « {r.word('keep')} » (écran du bas)")
    return f"{' et '.join(did)}, {why}"


def box_back(g, why):
    """text's wait for the box to come back between two texts of a scene (Gen 5: the balloon closes for a moment
    between two lines): (False, why) when it is back or a touch screen choice came; (True, why: what goes on, the
    one given when nothing does) when it stays closed."""
    r = g.r
    grace = getattr(r, "TEXT_GRACE", 0)  # (Gen 5: the balloon closes for a moment between two lines)
    for k in range(60):
        if box_open(g) or (not r.busy() and 10 * k >= grace) or (k % 3 == 2 and (forget_screen(g) or team_screen(g))):
            break
        g.tick(10)
    if box_open(g) or forget_screen(g) or team_screen(g):
        return False, why
    if r.busy() and hasattr(r, "signpost") and not r.on_map() and not r.read_state().get("battle"):
        return True, ("un écran du jeu est ouvert (sac, équipe... : un vendeur attend peut-être une autre vente) : "
                      "regarde l'image ; press \"b\" le ferme")
    if r.busy():
        return True, "une scène continue sans texte (attends avec press wait120, ou regarde l'image)"
    return True, why


def tap(g, at, wait=40):
    g.emu.touch(*at)
    g.tick(6)
    g.emu.untouch()
    g.tick(wait)


def target_screen(g):
    """Gen 4, a double battle: after a move, the touch screen asks for its target: the two foes' panels on top, my
    two under them, a blue cancel bar. What the reader sees of it (ram4 `target_panels`), None when it is not shown."""
    if not hasattr(g.r, "target_panels"):   # (Gen 5: not seen)
        return None
    return g.r.target_panels(g.emu.frame())


def turn_of(g):
    """Gen 4: (the place that chooses now in the battle's table: 0, or 2 for my second Pokémon of a double battle;
    "command", "moves", "target", "other"); (None, "") when the reader does not say (Gen 5) or nobody chooses."""
    return g.r.battle_turn() if hasattr(g.r, "battle_turn") else (None, "")


def team_screen(g):
    """Gen 4: a battle's team screens (which Pokémon to send after a K.O., a Pokémon's page): their label for
    `menu:` (ram4 `team_screen`), None. A there takes the card under the cursor."""
    return g.r.team_screen(g.emu.frame()) if hasattr(g.r, "team_screen") else None


def my_hp(r, st):
    """The HP of my fighting Pokémon for `fight`'s summary: "20", or "ALPHA 20, BETA 12" in a double battle."""
    party, own = st.get("party") or [], getattr(r, "fighters", {})
    if not party:
        return "0"
    mine = [party[k] for k in (own.get(0), own.get(2)) if k is not None and k < len(party)]
    if getattr(r, "double", False) and mine:
        return ", ".join(f"{m['nick']} {m['hp']}" for m in mine)
    return str((mine or party)[0]["hp"])


def aim(g, who, panels, target):
    """A double battle's target question: touches a panel; what `fight` says of it. target: 1 / 2 the foe of that
    ENEMY line, 3 my other Pokémon, 0 the foe still up with the fewest HP."""
    r = g.r
    places, lit = r.places, panels["lit"]
    ally = 2 - who if who in (0, 2) else 2
    want = {1: 1, 2: 3, 3: ally}.get(target)
    note = ""
    if want is not None and want not in lit:
        note, want = " (la cible demandée ne se choisit pas : K.O., ou pas pour cette attaque)", None
    weakest = False
    if want is None:
        foes = [p for p in (1, 3) if p in lit]
        up = [p for p in foes if places[p] and places[p]["hp"] > 0] or foes
        if up:
            want = min(up, key=lambda p: places[p]["hp"] if places[p] else 0)
            weakest = len(up) > 1
        else:
            want = who if who in lit else lit[0] if lit else None
    if want is None:
        return " ; aucune cible à toucher : regarde l'image"
    tap(g, r.TARGET_SPOTS[want], 40)
    if panels["both"]:
        return (" ; l'attaque touche les deux ennemis" + (" et l'allié" if ally in lit else "")
                + (note and " (pas de cible à choisir)"))
    if want in (1, 3):
        name = f"{places[want]['species'] if places[want] else '?'} (ennemi {1 if want == 1 else 2}"
        return f" ; cible : {name}{', celui qui a le moins de PV' if weakest else ''}){note}"
    ally_name = places[want]["species"] if places[want] else "?"
    return " ; cible : " + ("lui-même" if want == who else f"l'allié ({ally_name})") + note


def switch_ask(g):
    """Gen 4, a trainer's battle: "<foe> will be sent out. Will you switch?" asked on the touch screen: a red
    "change Pokémon" button over a blue "continue the battle" one (A takes the red one: the team screen)."""
    if hasattr(g.r, "switch_ask"):    # (Gen 5: its own screen, two grey buttons)
        return g.r.switch_ask(g.emu.frame())
    if hasattr(g.r, "battle_menu"):
        return False
    low = g.emu.frame()[192:384].astype(np.int16)
    # (Platinum: red over 200, blue over 170; Diamond / Pearl's are darker: (154, 81, 81) over (40, 81, 113))
    red = all(int(low[y, 128, 0]) > 130 and int(low[y, 128, 1]) < 110 and int(low[y, 128, 0]) > int(low[y, 128, 1]) + 50
              for y in (50, 85))
    blue = all(int(low[y, 128, 2]) > 100 and int(low[y, 128, 0]) < 110 and int(low[y, 128, 2]) > int(low[y, 128, 0]) + 50
               for y in (120, 155))
    # (a move to learn after a KO shows the same red and blue buttons: the new move's name is alive alone then)
    return red and blue and not (hasattr(g.r, "learning_move") and g.r.learning_move())


def two_choice(g):
    """Gen 5: two wide buttons on the touch screen that are not the switch question: a move to learn (A would put
    the cursor on the upper one, then take it)."""
    if hasattr(g.r, "two_buttons"):
        return g.r.two_buttons(g.emu.frame()) and not switch_ask(g)
    # Gen 4: a move to learn (red over blue; the switch question is answered by itself)
    return hasattr(g.r, "learning_move") and not g.r.on_map() and two_buttons4(g) and not switch_ask(g)


def two_note(g):
    """What `fight` / `text` say at two buttons: Gen 4's are lower than Gen 5's."""
    if hasattr(g.r, "two_buttons"):
        return TWO
    move = g.r.learning_move() if hasattr(g.r, "learning_move") else None
    return (f"deux boutons sur l'écran tactile (une attaque à apprendre{f' : {move}' if move else ''} ; lis la "
            f"question sous screen et sur l'image ; bouton rouge du haut touch 128 60, bleu du bas touch 128 130 ; "
            f"press \"a a\" prend le rouge : le premier A montre le curseur)")


TWO = ("deux boutons sur l'écran tactile (une attaque à apprendre : lis la question sous screen et sur l'image ; "
       "bouton du haut touch 128 56, du bas touch 128 104)")


def keep_at(g):
    """Where the switch question's "keep the same Pokémon" button is touched."""
    return (getattr(g.r, "UI", None) or {}).get("keep", (128, 150))


def keep_note(g):
    """What `text` / `fight` say when they answered the switch question: its keep button, as the game writes it."""
    return f"(le dresseur envoie un autre Pokémon : « {g.r.word('keep')} », le même Pokémon reste)"


def battle_menu(g):
    """The battle waits for a command: the touch screen shows the big red FIGHT button. (A question's red YES
    button has a blue NO button right under it; the first battle's menu has the FIGHT button alone.)"""
    if hasattr(g.r, "battle_menu"):  # (Gen 5: its own screen)
        return g.r.battle_menu(g.emu.frame())
    if target_screen(g) or forget_screen(g):   # (its orange panels, the move-forgetting screens' red: no FIGHT button)
        return False
    low = g.emu.frame()[192:384].astype(np.int16)
    red = (low[:, :, 0] > 190) & (low[:, :, 1] < 100) & (low[:, :, 2] < 100)
    under = low[112:150, 20:236]
    blue = (under[:, :, 2] > 170) & (under[:, :, 0] < 90) & (under[:, :, 1] > 90)
    return int(red.sum()) > 3000 and int(blue.sum()) < 2000


def forget_screen(g):
    """Gen 4: the move-forgetting screens (a move to learn, YES to "forget a move?"): their label, None. A there
    would pick a move to forget."""
    return g.r.forget_screen(g.emu.frame()) if hasattr(g.r, "forget_screen") else None


def to_menu(g, said, limit=40, key="a"):
    """Lets a battle's texts go by (A when one waits) until the command menu is back; False when the battle
    ended (or something else is on screen: a new move to learn, the next Pokémon to send)."""
    r = g.r
    for _ in range(limit):
        box_still(g, 300)
        said += [s for s in r.look_texts() if s not in said]
        if any(switch_ask(g) or g.tick(3) for _ in range(12)):   # (its buttons come a moment after its text)
            tap(g, keep_at(g), 40)
            said.append(keep_note(g))
            continue
        if battle_menu(g):
            return True
        if not r.read_state().get("battle") or (key == "a" and two_choice(g)) or forget_screen(g) or team_screen(g):
            return False
        if key == "a" and turn_of(g)[1] in ("moves", "target"):   # (a list is open: A would take what its cursor is on)
            return False
        g.emu.press(key)
        g.tick(4)
        g.emu.release(key)
        g.tick(24)
    return False


def two_buttons4(g):
    """Gen 4: two big buttons on the touch screen, a red (YES, change Pokémon) one over a blue one (NO, keep): a
    question of the battle (a move to learn, the switch question)."""
    if switch_ask(g):
        return True
    low = g.emu.frame()[192:384].astype(np.int16)
    red = (low[:, :, 0] > 130) & (low[:, :, 1] < 110) & (low[:, :, 0] > low[:, :, 1] + 50)
    under = low[112:160, 20:236]
    blue = (under[:, :, 2] > 100) & (under[:, :, 0] < 110) & (under[:, :, 2] > under[:, :, 0] + 50)
    return int(red.sum()) > 3000 and int(blue.sum()) >= 2000


def battle_end(g, said, limit=40):
    """Gen 4, the battle won: its last texts (experience, a level gained, the money) want A until the map is back
    (the foe's place is emptied first, so the battle no longer reads). True once on the map; False at a question
    with two buttons (a move to learn: answered by hand) or when the map did not come back."""
    r = g.r
    for _ in range(limit):
        for _ in range(20):
            if r.on_map():
                return True
            g.tick(3)
        said += [s for s in r.look_texts() if s not in said]
        if two_buttons4(g):
            return False
        g.emu.press("a")
        g.tick(4)
        g.emu.release("a")
        g.tick(20)
    return r.on_map()


@OPS.op("fight", args=lambda c: (int(c.get("n", 1)), int(c.get("target") or 0)))
def fight(g, slot, target=0):
    """One turn: FIGHT, then the move `slot` (1..4), on the touch screen (and its target in a double battle: see
    `aim`); then the turn's texts are passed until the game asks for the next command."""
    r = g.r
    st = r.read_state()
    started = not st.get("battle") and 1 <= slot <= 4 and battle_start(g)
    if started:
        st = r.read_state()
    if not st.get("battle"):
        return "fight: pas de combat en cours (d'après la mémoire) ; regarde l'image"
    if not 1 <= slot <= 4:
        return "fight: attaque 1 à 4"
    if hasattr(r, "battle_at") and ballmath.kind4(r)[0] in ("safari", "park"):   # (its big button is BALL)
        return ("fight: Zone Safari / Grand Marais / Parc des Amis : pas d'attaque ici, le grand bouton est BALL ; "
                "`catch` lance une Ball, `run` fuit, APPÂT / BOUE à la main (touch) ; rien n'a été fait")
    said = []
    r.look_texts()
    who, phase = turn_of(g)
    if phase == "target" and target_screen(g):   # (a move was picked by hand: back to the list of moves)
        tap(g, r.CANCEL, 40)
        who, phase = turn_of(g)
    if phase != "moves":
        if not battle_menu(g) and not to_menu(g, said):
            r.said = said[-8:]
            return ("fight: le combat n'attend pas de commande (" + (two_note(g) if two_choice(g) else forget_screen(g) or
                                                                     team_screen(g) or
                                                                     "fini, ou autre écran : regarde l'image") + ")")
        if said:   # (texts were passed on the way to the menu: the HP of now)
            st = r.read_state()
        who, phase = turn_of(g)
    # Gen 4: the one who chooses and its moves (a place without a move, a move without PP: nothing is touched)
    k = getattr(r, "fighters", {}).get(who) if who is not None else None
    mon = st["party"][k] if k is not None and k < len(st["party"]) else None
    if mon and slot > len(mon["moves"]):
        return f"fight: {mon['nick']} n'a que {len(mon['moves'])} attaque(s) : ./g fight 1..{len(mon['moves'])}"
    if mon and not mon["moves"][slot - 1]["pp"] and any(m["pp"] for m in mon["moves"]):
        return f"fight: {mon['nick']} n'a plus de PP pour {mon['moves'][slot - 1]['name']} : choisis une autre attaque"
    before = (my_hp(r, st), "/".join(str(e["hp"]) for e in st.get("enemies") or [st["enemy"]]))
    ui = getattr(r, "UI", None) or {"fight": FIGHT, "moves": MOVES}
    forced = False
    if phase != "moves":
        tap(g, ui["fight"], 36 if ui["fight"] == FIGHT else 90)
        for _ in range(8 if who is not None else 0):   # (Gen 4: the list of moves opens)
            if turn_of(g)[1] == "moves" or turn_of(g)[0] != who:
                break
            g.tick(5)
        # no list: the game took the move itself (Encore, a move over two turns...) and went on; a touch where the
        # moves are would fall on the next Pokémon's command menu
        forced = who is not None and turn_of(g)[0] != who
    aimed, panels = "", None
    if forced:
        aimed = (f" ; le jeu a pris lui-même l'attaque{' de ' + mon['nick'] if mon else ''} (imposée : Encore, attaque "
                 f"sur deux tours... : pas de choix)")
    else:
        tap(g, ui["moves"][slot - 1], 40)
    if not forced and getattr(r, "double", False) and hasattr(r, "target_panels"):
        for _ in range(10):   # (the target question slides in)
            panels = target_screen(g)
            if panels or (who is not None and turn_of(g)[1] not in ("moves", "target")):
                break
            g.tick(5)
    if panels:
        aimed = aim(g, who, panels, target)
    if turn_of(g) == (who, "moves") and who is not None:
        r.said = r.keep_said = [s for s in r.look_texts() if s][-8:]
        return (f"fight: le jeu n'a pas pris l'attaque {slot}{' de ' + mon['nick'] if mon else ''} (lis screen : entravée, "
                f"plus de PP ?) : la liste des attaques reste ouverte, ./g fight k pour une autre")
    back = to_menu(g, said, 80)   # (a turn's texts: experience and levels for two, a move learnt: over 40)
    r.said = r.keep_said = said[-8:]   # (the server's look after the command adds to them)
    now = r.read_state()
    if not now.get("battle"):
        ended = ""
        if not hasattr(r, "battle_menu") and not r.on_map() and not battle_end(g, said):   # (Gen 4)
            ended = (" ; le jeu n'est pas revenu sur la carte (une question à deux boutons, une attaque à apprendre ? "
                     "lis screen et l'image)")
        r.said = r.keep_said = said[-8:]
        return "fight: tour joué, le combat est fini" + ended
    after = (my_hp(r, now), "/".join(str(e["hp"]) for e in now.get("enemies") or [now["enemy"]]))
    double = getattr(r, "double", False)
    who2 = turn_of(g)[0]
    if double and who == 0 and who2 == 2:   # (my first Pokémon chose: the turn plays after the second one's choice)
        head = (f"choix fait pour {r.fighter_name(0, now['party'])}{aimed} ; au tour de {r.fighter_name(2, now['party'])} "
                f"de choisir (./g fight k [cible] ; mes PV {after[0]}, PV adverses {after[1]})")
        return "fight: " + head + (STARTED if started else "")
    # every foe replaced (a double battle has two places)
    was, new = st.get("enemies") or [st["enemy"]], now.get("enemies") or [now["enemy"]]
    sent = [f"{a['species']} est K.O., l'adversaire envoie {b['species']}" for a, b in zip(was, new)
            if a["species"] != b["species"]]
    return (f"fight: " + ("choix fait" if double and who is None else "tour joué") + (STARTED if started else "")
            + f" (mes PV {before[0]} → {after[0]}, PV adverses {before[1]} → {after[1]})" + aimed
            + (" ; " + " ; ".join(sent) if sent else " ; l'adversaire envoie un autre Pokémon" if keep_note(g) in said else "")
            + (f" (on garde le même Pokémon : « {r.word('keep')} »)" if keep_note(g) in said else "")
            + (" ; combat double : si le jeu attend la commande du second Pokémon, relance ./g fight k"
               if double and who is None else "")
            + ("" if back else f" ; le jeu attend un choix : {two_note(g)}" if two_choice(g) else
               f" ; le jeu attend un choix sur l'écran tactile : {team_screen(g)}" if team_screen(g) else
               " ; le jeu n'attend pas de commande : regarde l'image"))


@OPS.op("run")
def op_run(g):
    """`run`: run_away, its answer followed by the escape's odds (the Game's escape_note)."""
    before = g.r.read_state()
    msg = run_away(g)
    if before:
        msg += g.escape_note(before, msg)
    return msg


def run_away(g):
    r = g.r
    started = not r.read_state().get("battle") and battle_start(g)
    if not r.read_state().get("battle"):
        return "run: pas de combat en cours (d'après la mémoire)"
    if r.read_state().get("battle") == 2:
        return "run: c'est un combat de dresseur : on ne peut pas fuir, combats (./g fight 1..4)"
    said = []
    r.look_texts()
    for _ in range(3):   # (Gen 4: the list of moves or the target question left open: B, back to the command menu)
        if turn_of(g)[1] not in ("moves", "target"):
            break
        g.emu.press("b")
        g.tick(4)
        g.emu.release("b")
        g.tick(40)
    if not battle_menu(g) and not to_menu(g, said):
        return "run: le combat n'attend pas de commande : regarde l'image"
    if turn_of(g)[0] == 2:   # (my second Pokémon's menu has a back button there: my first one's menu has RUN)
        tap(g, RUN, 60)
    tap(g, (getattr(r, "UI", None) or {"run": RUN})["run"], 60)
    to_menu(g, said, 30 if getattr(r, "double", False) else 10)   # (a failed escape: two foes, a partner play on)
    for _ in range(60):   # (out of the battle the map comes back after a fade; a failed escape: the menu again)
        if r.on_map() or battle_menu(g):
            break
        g.tick(5)
    r.said = r.keep_said = said[-8:]
    return ("run: fuite tentée" + (STARTED if started else "")
            + (", combat quitté" if r.on_map() else ", ratée : le combat attend ta commande" if battle_menu(g) else ""))


# the battle's bag on the touch screen: BAG in the command menu, its Balls pocket, the first ball, USE
BAG, BALLS, FIRST_ITEM, USE = (40, 170), (192, 40), (64, 33), (104, 174)
NO = (128, 140)   # the lower of the two big buttons of a question
# the Balls pocket: six balls a page (two columns, three rows), the previous / next page arrows and the back
# button under them (the pages go round: next on the last one shows the first)
BALL_SLOTS = ((64, 33), (192, 33), (64, 81), (192, 81), (64, 129), (192, 129))
PAGE_BACK, PAGE_NEXT, BAG_BACK = (20, 174), (60, 174), (238, 174)


def ball_slot(g, item, order):
    """The battle bag's Balls pocket is open: turns its pages to the one that shows the ball `item`; its place
    there (0..5), None when it is not found. The list and the page are read in memory (ballmath.bag_screen: the
    order shown is not always the pocket's); when they are not, the pocket's own order `order`, first page only."""
    seen = ballmath.bag_screen(g.r)
    if seen is None:
        if 1 in order and item != 1:   # (a Master Ball in the bag and its place unknown: no blind touch)
            return None
        return order.index(item) if item in order[:6] else None
    shown, page = seen
    if item not in shown:
        return None
    k, pages = shown.index(item), (len(shown) + 5) // 6
    first = [page]

    def look():   # (the page shown: read above first)
        if first:
            return first.pop()
        seen = ballmath.bag_screen(g.r)
        return None if seen is None else seen[1]
    # the pages as a row that goes round (menus.Menu): next / back the shorter way, next on a tie
    res = menus.drive(look, lambda key: tap(g, PAGE_NEXT if key == "right" else PAGE_BACK, 60), k // 6,
                      menu=menus.Menu(pages, horizontal=True, wrap=True), tries=pages + 1)
    return k % 6 if res else None


@OPS.op("catch", args=lambda c: (str(c.get("ball") or ""),))
def catch(g, ball=""):
    """Throws a ball: the one named (`ball`: English or French, a part of its name), else the best value against
    this Pokémon (ballmath.choose; the first of the pocket when nothing is known). The texts that follow are passed
    with B: it answers NO to the nickname and leaves the Pokédex page of a new species."""
    r = g.r
    st = r.read_state()
    if not st.get("battle") and battle_start(g):
        st = r.read_state()
    if not st.get("battle"):
        return "catch: pas de combat en cours (d'après la mémoire)"
    if st.get("battle") == 2:
        return "catch: c'est le Pokémon d'un dresseur : il ne se capture pas, combats (./g fight 1..4)"
    if len([e for e in st.get("enemies") or [] if e.get("hp")]) > 1:
        # (a wild double battle: the game itself refuses a ball while two wild Pokémon stand; not seen in play)
        return ("catch: combat double sauvage : le jeu refuse une Ball tant que deux Pokémon sauvages sont debout ; "
                "mets-en un K.O. (./g fight k), puis relance catch sur celui qui reste (rien n'a été lancé)")
    special = ballmath.kind4(r)[0] if hasattr(r, "battle_at") else None
    balls = next((items for pocket, items in r.pockets() if pocket == "Balls"), None)
    if balls is None:  # (Gen 5: no pocket of their own)
        balls = [(n, q) for _, items in r.pockets() for n, q in items if "ball" in n.lower()]
    if special:   # (the Safari Zone, the contest, the Pal Park: the battle's own balls, not the bag's)
        balls = [("Ball", 1)]
    if not balls:
        return "catch: aucune Ball dans le sac"
    said = []
    r.look_texts()
    if not battle_menu(g) and not to_menu(g, said):
        return "catch: le combat n'attend pas de commande : regarde l'image"
    st = r.read_state()   # (at the command menu: the HP, the turn and the bag as they are now)
    g.mark_owned(st)
    row, got, why = ballmath.choose(g, st, ball)
    if why:
        return why
    team = len(st["party"])
    before = ballmath.owned(g)
    if special:   # (one BALL button: the big one in the Safari Zone and the Pal Park, BAG's place in the contest)
        if not row:
            return "catch: les Balls de ce combat ne sont pas lues : rien n'a été lancé, regarde l'image"
        tap(g, BAG if special == "contest" else FIGHT, 60)
    else:
        last = ballmath.last_item(r) if row else None   # (the bag's « Dernier objet utilisé » bar)
        tap(g, BAG, 150)   # (each screen slides in: about 2 s)
        if row and last == row["id"]:   # (the same ball as the last throw: its bar opens its page, USE at the same place)
            tap(g, ballmath.LAST_ITEM, 150)
        else:
            tap(g, BALLS, 150)
            slot = ball_slot(g, row["id"], [i for i, _, _ in got["facts"]["balls"]]) if row else 0
            if slot is None:
                for _ in range(2):
                    tap(g, BAG_BACK, 90)
                return f"catch: {row['name']} pas trouvée dans le sac du combat : regarde l'image (./g state)"
            tap(g, BALL_SLOTS[slot], 150)
        tap(g, USE, 60)
    if battle_menu(g):
        return "catch: la Ball n'est pas partie (le sac ne s'est pas ouvert comme prévu : regarde l'image)"

    def what():
        """The ball that left the bag, read once the turn is over: the one asked for, or it is said."""
        return ballmath.thrown(g, before, row) if row else f"{balls[0][0]} lancée"

    back = to_menu(g, said, 60, "b")
    r.said = r.keep_said = said[-8:]
    if back:
        return f"catch: {what()}, raté : le combat continue"
    # caught: the Pokédex page of a new species (a touch leaves it), then the nickname question (two big buttons:
    # the lower one is NO), then the last texts
    for _ in range(14):
        if r.on_map():
            break
        g.emu.press("b")
        g.tick(4)
        g.emu.release("b")
        g.tick(30)
        tap(g, NO, 60)
    now = r.read_state()
    if not r.on_map():
        return f"catch: {what()} ; le jeu attend autre chose (surnom, Pokédex...) : regarde l'image"
    for _ in range(3):   # (Gen 4 keeps a Pokémon of the team decrypted one frame in twenty: it is not read then)
        if len(now["party"]) > team:
            break
        g.tick(3)
        now = r.read_state()
    caught = len(now["party"]) > team
    return f"catch: {what()}, " + ("capturé, il rejoint l'équipe" if caught else
                                 "combat fini (capturé et envoyé au PC, ou parti : vérifie l'image)")


def run(g, op, cmd):
    """An op of server.ROUTED for a DS game read in memory (Gen 4, Gen 5): its function here (OPS)."""
    entry = OPS.get(op)
    if entry is None:
        return f"{op}: pas disponible sur DS : passe par le sac avec press / touch et lis l'image"
    return entry(g, op, cmd)

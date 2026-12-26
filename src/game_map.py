"""The Game's map and moves: ./g map (map_view), goto (whole-map BFS, Surf, waterfalls, bikes), walk. A mixin of
server.Game (moved out of server.py as it was)."""
from collections import deque

import repel
from opreg import GAME


class MapMixin:
    def full_map(self):
        return self.r.full_map() if hasattr(self.r, "full_map") else None

    @GAME.op("map")
    def map_view(self, fm=None):
        """The whole current map with coordinates, the player, warps and exits (op `map`)."""
        fm = fm or self.full_map()
        if not fm:
            return "pas de carte complète pour ce jeu : utilise la grille et l'image"
        _, px, py = self.r.position()
        # (the DS maps' rows start at "origin": the part shown of a matrix whose coordinates run into the hundreds;
        # the numbers printed are the map's own)
        ox, oy = fm.get("origin") or (0, 0)
        px, py = px - ox, py - oy
        rows = [list(r) for r in fm["rows"]]
        for x, y in fm.get("falls", ()):
            rows[y][x] = "|"
        for x, y in fm.get("rails", ()):
            rows[y][x] = "="
        bumpy = {(x, y) for x, y, b in fm.get("acro", ()) if b == 0xD1}
        for x, y in bumpy:
            rows[y][x] = "%"
        for x, y in fm.get("slopes", ()):
            rows[y][x] = "/"
        # trainers not beaten yet: '!' (the games' own mark when one spots the player) instead of 'N'
        fresh = [o for o in fm.get("objects") or () if o.get("trainer") == "new"]
        for o in fresh:
            if 0 <= o["y"] - oy < len(rows) and 0 <= o["x"] - ox < len(rows[0]):
                rows[o["y"] - oy][o["x"] - ox] = "!"
        if 0 <= py < len(rows) and 0 <= px < len(rows[0]):
            rows[py][px] = "@"
        w = len(rows[0])
        lines = ["    " + "".join(str(x // 10 % 10) if x % 10 == 0 else " " for x in range(ox, ox + w)),
                 "    " + "".join(str(x % 10) for x in range(ox, ox + w))]
        lines += [f"{(y + oy) % 1000:3d} " + "".join(r) for y, r in enumerate(rows)]
        legend = [(chars, text) for chars, text in (('"', '" = hautes herbes'), ("T", "T = arbre"),
                                                    ("C", "C = petit arbre à couper (CS Coupe : face à lui, "
                                                          "press a, OUI ; il repousse en changeant de carte)"),
                                                    ("H", "H = arbre à secouer (Coup d'Boule, CT02 : face à lui, press "
                                                          "a, OUI ; un Pokémon sauvage peut en tomber, parfois "
                                                          "introuvable ailleurs ; on ne passe pas)"), ("~", "~ = eau (Surf)"),
                                                    ("|", "| = cascade (se descend en surfant vers le bas ; se monte "
                                                          "par Cascade : au pied, tourné vers le haut, press \"a\", "
                                                          + (self.r.yes_label() if fm.get("falls") else "OUI") + ")"),
                                                    ("v^<>", "v ^ < > = rebord à sauter dans ce sens seulement"),
                                                    ("=", "= = rail du Vélo Cross (seul ce vélo y passe : goto "
                                                          "le suit, le long des rails et d'un rail isolé à l'autre "
                                                          "par des sauts de côté, B et la direction ensemble)"),
                                                    ("/", "/ = pente boueuse (se descend vers le bas ; ne se monte "
                                                          "qu'en Vélo Course lancé : goto le fait)"),
                                                    ("%", "% = pente bosselée (ni à pied ni en Vélo Course : seul le "
                                                          "Vélo Cross la monte et la descend, en sautillant, B tenu "
                                                          "puis la direction : goto le fait)"))
                  if any(ch in r for r in fm["rows"] for ch in chars) or (chars == "|" and fm.get("falls"))
                  or (chars == "=" and set(map(tuple, fm.get("rails", ()))) - bumpy)
                  or (chars == "/" and fm.get("slopes")) or (chars == "%" and bumpy)]
        if fresh:
            legend.append(("!", "! = dresseur pas encore battu (il te défie s'il te voit ou si tu lui parles)"))
        if legend:
            lines.append(", ".join(text for _, text in legend))
        lines.append("D = portes/escaliers/passages : "
                     + ("; ".join(f"({x},{y}) → {n}" for x, y, n in fm["warps"]) or "aucun"))
        objs = fm.get("objects") or []
        if objs:   # (the readers that tell objects apart: N is any of them on the map)
            look = {"up": "↑", "down": "↓", "left": "←", "right": "→"}
            items = [f"({o['x']},{o['y']})" for o in objs if o.get("kind") == "item"]
            people = [f"({o['x']},{o['y']}){look.get(o.get('facing'), '')}" for o in objs
                      if o.get("kind") == "person" and o.get("trainer") != "new"]
            trainers = [f"({o['x']},{o['y']}){look.get(o.get('facing'), '')}" for o in fresh]
            # (by name when the reader knows it: "rocher (Force : le pousser) (5,7), (6,7)")
            named = {}
            for o in objs:
                if o.get("kind") == "thing":
                    named.setdefault(o.get("what") or "chose", []).append(f"({o['x']},{o['y']})")
            things = [f"{what} {', '.join(at)}" for what, at in named.items()]
            berries = [f"({o['x']},{o['y']}) {self.berry_words(o)}" for o in objs if o.get("kind") == "berry"]
            lines.append("N = " + " ; ".join(part for part in (
                "dresseurs pas encore battus (!, flèche : où il regarde) : " + ", ".join(trainers) if trainers else "",
                "objets au sol : " + ", ".join(items) if items else "",
                "personnages (flèche : où il regarde) : " + ", ".join(people) if people else "",
                "choses : " + " · ".join(things) if things else "",
                "arbres à baies (face à l'arbre, A) : " + ", ".join(berries) if berries else "") if part))
        lines.append("sorties par les bords : "
                     + (", ".join(f"{side} → {n}" for side, n in fm["exits"].items()) or "aucune"))
        return "\n".join(lines)

    def berry_words(self, o):
        """A berry tree's state for ./g map: "Baie Oran prête (3)", "Baie Oran en fleur, à arroser, prochain stade
        dans ~4 h", "terreau vide", "déjà cueilli aujourd'hui"."""
        name = o.get("berry") or ""
        state = o.get("state")
        if state == "empty":
            return "terreau vide (on peut y planter une baie)"
        if state == "picked":
            return f"{name} déjà cueilli(e) aujourd'hui (repousse demain)"
        if state == "ripe":
            n = f" ×{o['count']}" if o.get("count") else ""
            fall = f" (tombent dans ~{o['hours']:g} h, puis repoussent)" if o.get("hours") is not None else ""
            return f"{name}{n} PRÊT(E) à cueillir{fall}"
        stage = {"planted": "planté(e)", "sprouted": "pousse", "taller": "grandit", "flowering": "en fleur"}
        out = f"{name} {stage.get(o.get('stage'), 'pousse')}"
        if o.get("water"):
            can = "Chobidou" if self.gen == 4 else "Arrosoir Wailmer"   # (Gen 4: dry soil loses berries)
            out += f", à arroser ({can} : plus de baies)"
        if o.get("hours") is not None:
            out += f", stade suivant dans ~{o['hours']:g} h"
        return out

    @GAME.op("goto", args=lambda c: (int(c["dx"]), int(c["dy"])))
    @repel.told
    def goto(self, tx, ty):
        """Walk to map coordinates (tx, ty): BFS over the whole current map when the reader knows it
        (warps are avoided unless they are the target; a person in the way makes it re-plan), else over
        the visible 9x10 grid. Games without a collision grid (Gen 2) just walk dx then dy."""
        if self.full_map():
            return self.goto_full(tx, ty)
        return self.goto_visible(tx, ty)

    def goto_full(self, tx, ty):
        for _attempt in range(5):
            fm = self.full_map()
            key, px, py = self.r.position()
            if (px, py) == (tx, ty):
                return "arrived"
            rows, h, w, gx, gy, surfing, elev, falls, slopes, bikes, no_bike, acro_move, plan = \
                self.goto_terrain(fm, tx, ty)

            z0 = self.r.elevation()[0] if elev else 0
            water_goal = self.gen == 3 and rows[gy][gx] == "~" and (gx, gy) == (tx, ty)
            msg = self.goto_water_hint(tx, ty, px, py, z0, water_goal, rows, h, w, gx, gy, surfing, elev, falls,
                                       plan)
            if msg is not None:
                return msg

            prev, hit, target = plan((px, py), z0, surfing, {(gx, gy)})
            msg = self.goto_detour_hint(tx, ty, px, py, z0, water_goal, fm, rows, gx, gy, surfing, elev, slopes,
                                        bikes, no_bike, plan, hit)
            if msg is not None:
                return msg
            target = hit or target
            path = []
            while prev[target] is not None:
                path.append(target[:2])
                target = prev[target]
            path.reverse()
            if not path and (gx, gy) == (px, py) and (tx, ty) != (px, py):
                return self.walk(tx - px, ty - py)  # step off the map edge into the next map
            if not path and (gx, gy) in falls:
                return (f"({tx},{ty}) est dans une cascade : on ne s'y arrête pas (en descendant, le courant emporte "
                        f"jusqu'au pied ; elle se monte d'un coup par Cascade) (at {px},{py})")
            if not path and (px, py - 1) in falls and (px, py) not in falls and ty < py:
                # (facing north already, "up" would push into the current and turn the player south)
                up = self.r.bus.u8(self.r.player_object() + 0x18) & 0xF == 2
                turn = "" if up else "tourne-toi vers le haut (press \"up\"), "
                return (f"({px},{py}) est au pied d'une cascade : pour la monter, {turn}press \"a\" pour Cascade, "
                        f"puis {self.r.yes_label()} ; puis goto {tx} {ty}")
            if not path:
                return f"no path (at {px},{py})"
            repel.planned(self, len(path))
            msg, cx, cy, dx, dy, replan = self.goto_walk_path(path, px, py, bikes, slopes, acro_move)
            if msg is not None:
                return msg
            msg = self.goto_path_end(tx, ty, key, fm, gx, gy, cx, cy, dx, dy, replan, falls)
            if msg is not None:
                return msg
        _, x, y = self.r.position()
        return "arrived" if (x, y) == (tx, ty) else f"stopped at {x},{y}"

    def goto_terrain(self, fm, tx, ty):
        """goto_full's map for one plan: the grid, the target cell (gx, gy), Surf / levels / waterfalls / slopes /
        bikes, and the BFS (`plan`) with the Acro Bike's rule (`acro_move`)."""
        rows = fm["rows"]
        h, w = len(rows), len(rows[0])
        gx, gy = min(max(tx, 0), w - 1), min(max(ty, 0), h - 1)  # off-map target: its edge cell first

        # surfing (Gen 3): water and land are both walked (a step onto land jumps ashore); from land the
        # water is entered by hand (Surf asked by the game)
        surfing = self.gen in (2, 3) and hasattr(self.r, "surfing") and self.r.surfing()
        # Gen 3 levels (full_map's `elev`, ram3.elevation): a step between two other levels (neither 0 nor 15)
        # is blocked, except from the water onto land at level 3 (ashore: Surf ends); the player's level
        # follows the tiles stepped on (kept on 15: over / under a bridge). Ledge jumps ignore levels
        elev = fm.get("elev")
        falls = set(fm.get("falls", ()))
        slopes = set(fm.get("slopes", ()))   # (muddy slopes: the player slides south on them)
        ledge = {(1, 0): ">", (-1, 0): "<", (0, 1): "v", (0, -1): "^"}
        dist = lambda p: abs(p[0] - gx) + abs(p[1] - gy)  # noqa: E731
        # bikes (Emerald / Ruby, PlayerAvatar.flags): the Acro Bike rides the rails (0xD6 horizontal, 0xD5
        # vertical) along their direction and reaches the isolated ones (0xD4 horizontal, 0xD3 vertical) by side
        # jumps from a rail of the same direction (B and the direction together); the Mach Bike climbs a muddy
        # slope going north at full speed (a run-up from a tile below its foot)
        flags = self.r.avatar_flags() if self.gen == 3 else 0
        bikes = {"acro": {(x, y): b for x, y, b in fm.get("acro", ())} if flags & 4 else {}, "mach": bool(flags & 2)}
        # (a bike does not enter long grass, Emerald / Ruby behaviour 0x03: Route 119's; goto stood "stopped")
        no_bike = set(map(tuple, fm.get("long_grass", ()))) if flags & 6 else set()

        def acro_move(p, n, dx, dy):
            """Acro Bike, a step from or onto a rail: "ride", "jump" (a side jump) or None (blocked)."""
            pb, nb = bikes["acro"].get(p), bikes["acro"].get(n)
            if pb == 0xD1 or nb == 0xD1:   # (a bumpy slope: bunny hops, from and onto it or flat ground only)
                return "hop" if pb in (None, 0xD1) and nb in (None, 0xD1) else None
            if (pb in (0xD4, 0xD6) and dy) or (pb in (0xD3, 0xD5) and dx):
                return "jump" if nb in ((0xD4, 0xD6) if dy else (0xD3, 0xD5)) else None
            return "ride" if nb is None or (nb == 0xD6 and dx) or (nb == 0xD5 and dy) else None

        def plan(start, z, surf, goals, ashore=True, climb=False, board=False):
            """BFS over states (x, y, level, surfing): (prev, the first state on a goal or None, the state
            closest to (gx, gy)). A goal is entered even when not walkable (a person, a sign). ashore=False: the
            waters a surfer reaches start from (tiles '~' or levels 1 and 15, down waterfalls too), backwards;
            climb: up waterfalls too (Waterfall); board: Surf starts from a bank (land at level 3 beside water at
            another level, pret IsPlayerFacingSurfableFishableWater)."""
            def plan_step(cur, dx, dy):
                """plan, one step from state cur: the state it reaches, or None (blocked: off the map, not walkable,
                a slope or a waterfall the wrong way, another level)."""
                x, y, z, surf = cur
                ok = '."~' if surf else '."'
                n = (x + dx, y + dy)
                if not (0 <= n[0] < w and 0 <= n[1] < h):
                    return None
                c, ns = rows[n[1]][n[0]], surf
                if surf and c == "N" and n in goals and elev and z and int(elev[n[1]][n[0]], 16) not in (0, z):
                    # a person / item ball on land is not reached from the water: A from a surfer at level
                    # 1 finds no object at level 3 (pret GetObjectEventIdByPosition's elevation check; seen:
                    # goto stopped on the water above Route 104's PP ball, A did nothing): ashore beside it
                    return None
                if board and not surf and c == "~" and n not in falls and rows[y][x] in '."' \
                        and elev[y][x] == "3" and elev[n[1]][n[0]] not in "03f":
                    return (*n, int(elev[n[1]][n[0]], 16), True)   # (Surf from this bank)
                if n in no_bike and n not in goals:
                    return None
                if bikes["acro"] and not surf and ((x, y) in bikes["acro"] or n in bikes["acro"]):
                    move = acro_move((x, y), n, dx, dy)
                    if move is None or move == "hop" and c in "v^<>":
                        return None
                    if n in bikes["acro"]:
                        c = "."   # (a rail: ridden or jumped onto on this bike)
                if c == ledge[(dx, dy)]:
                    n = (n[0] + dx, n[1] + dy)  # one step onto a ledge jumps over it (one way)
                    if not (0 <= n[0] < w and 0 <= n[1] < h and rows[n[1]][n[0]] in ok):
                        return None
                else:
                    if not (n in goals or c in ok):
                        return None
                    if ((x, y) in slopes or n in slopes) and (dx, dy) != (0, 1) and not (
                            bikes["mach"] and (dx, dy) == (0, -1)
                            and ((x, y) in slopes or y + 1 < h and rows[y + 1][x] in '."')):
                        return None  # (a muddy slope is gone down only, up on the Mach Bike with a run-up)
                    if (n in falls and (dx, dy) != (0, 1)) if ashore else (
                            ((x, y) in falls or n in falls) and (not dy if climb else dy != -1)):
                        return None  # (a waterfall is climbed only by Waterfall; ashore=False goes backwards)
                    if elev and c in ok:
                        m = int(elev[n[1]][n[0]], 16)
                        if not ashore and c != "~" and m not in (1, 15):
                            return None
                        if z and m not in (0, 15, z) and not (surf and ashore and m == 3 and c != "~"):
                            return None  # (another level: a bridge's or a platform's side, a ledge over water)
                        if z and m not in (0, 15, z):
                            ns = False    # (ashore: Surf ends)
                    elif surf and c != "~":
                        ns = False  # (ashore Surf has ended: no way back onto the water)
                if elev:
                    m = int(elev[n[1]][n[0]], 16)
                    return (*n, z if m == 15 else m, ns)
                return (*n, z, ns)

            s0 = (*start, z, surf)
            prev, q, best = {s0: None}, deque([s0]), s0
            while q:
                cur = q.popleft()
                if dist(cur) < dist(best):
                    best = cur
                if cur[:2] in goals:
                    return prev, cur, best
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    s = plan_step(cur, dx, dy)
                    if s is not None and s not in prev:
                        prev[s] = cur
                        q.append(s)
            return prev, None, best
        return rows, h, w, gx, gy, surfing, elev, falls, slopes, bikes, no_bike, acro_move, plan

    def goto_water_hint(self, tx, ty, px, py, z0, water_goal, rows, h, w, gx, gy, surfing, elev, falls, plan):
        """goto_full, a target on water that is not walked to: how Surf starts there (the bank), else None."""
        # surfing towards water the surfer does not reach (another lake, above a waterfall): a bank's hint too
        other_water = water_goal and surfing and elev and plan((px, py), z0, True, {(gx, gy)})[1] is None
        if not (water_goal and (not surfing or other_water)):
            return None
        yes, bank, here, banks, climb = self.r.yes_label(), None, "", {}, ""
        if elev:
            # Surf starts from land at level 3 facing water at another level (pret
            # IsPlayerFacingSurfableFishableWater): this water's banks, the nearest one walked to
            def banks_of(water):
                out = {}
                for x, y, _, _ in water:
                    if rows[y][x] != "~" or (x, y) in falls or elev[y][x] in "03f":
                        continue
                    for dx, dy, face in ((1, 0, "left"), (-1, 0, "right"), (0, 1, "up"), (0, -1, "down")):
                        bx, by = x + dx, y + dy
                        if 0 <= bx < w and 0 <= by < h and rows[by][bx] in '."' and elev[by][bx] == "3":
                            out.setdefault((bx, by), face)
                return out
            gz = int(elev[gy][gx], 16)
            banks = banks_of(plan((gx, gy), gz, True, set(), ashore=False)[0])
            _, hit, _ = plan((px, py), z0, surfing, set(banks))
            bank = hit and (hit[:2], banks[hit[:2]])
            if not bank and not surfing and falls:
                # above a waterfall: the banks of the waters below it (then up the falls by Waterfall)
                below = banks_of(plan((gx, gy), gz, True, set(), ashore=False, climb=True)[0])
                _, hit, _ = plan((px, py), z0, False, set(below))
                if hit:
                    bank = (hit[:2], below[hit[:2]])
                    climb = (f" ; cette eau est au-dessus d'une cascade : goto jusqu'à son pied, puis "
                             f"press \"a\" pour Cascade et {yes}")
            if not surfing and self.r.elevation()[1] != 3 and any(
                    0 <= px + dx < w and 0 <= py + dy < h and rows[py + dy][px + dx] == "~"
                    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))):
                here = "Surf ne part pas d'ici (pont ou rebord au-dessus de l'eau) ; "
        if other_water and not bank:
            return None  # (no bank reached: the plan below, its closest point or a waterfall's foot)
        if bank and bank[0] == (px, py):
            return (f"({tx},{ty}) est sur l'eau : tu es au bord : press \"{bank[1]}\" (vers l'eau), press "
                    f"\"a\" et réponds {yes} à Surf (il faut Surf dans l'équipe et son badge) ; sur l'eau, goto "
                    f"marche sur l'eau et accoste{climb} (at {px},{py})")
        if bank:
            (bx, by), face = bank
            other = "une autre eau : " if surfing else ""
            return (f"({tx},{ty}) est sur l'eau : {other}{here}Surf part du bord ({bx},{by}) : goto {bx} {by}, "
                    f"press \"{face}\" (vers l'eau), press \"a\" et réponds {yes} à Surf (il faut Surf dans "
                    f"l'équipe et son badge) ; sur l'eau, goto marche sur l'eau et accoste{climb} "
                    f"(at {px},{py})")
        if banks:
            return (f"({tx},{ty}) est sur l'eau : {here}aucun bord d'où Surf part vers cette eau n'est "
                    f"accessible d'ici à pied (bords : " + ", ".join(f"({x},{y})" for x, y in list(banks)[:4])
                    + f") ; elle se rejoint peut-être en surfant depuis une autre eau (at {px},{py})")
        return (f"({tx},{ty}) est sur l'eau : {here}va au bord, tourne-toi vers l'eau (press \"<direction>\"), "
                f"press \"a\" et réponds {yes} à Surf (il faut Surf dans l'équipe et son badge) ; sur l'eau, "
                f"goto marche sur l'eau et accoste (at {px},{py})")

    def goto_detour_hint(self, tx, ty, px, py, z0, water_goal, fm, rows, gx, gy, surfing, elev, slopes, bikes,
                         no_bike, plan, hit):
        """goto_full, no path on foot (`hit` None): the way that needs Surf, getting off the bike for long grass
        or another bike, said; else None."""
        if hit is None and elev and not water_goal and rows[gy][gx] != "~":
            # land reached only by surfing (Route 119's top pool -> the riverside, an island): the first bank of
            # a path that may board the water
            bprev, s, _ = plan((px, py), z0, surfing, {(gx, gy)}, board=True)
            bank = None
            while s is not None and bprev[s] is not None:
                if s[3] and not bprev[s][3]:
                    bank = (bprev[s][:2], s[:2])
                s = bprev[s]
            if bank:
                (bx, by), (wx, wy) = bank
                face = {(1, 0): "right", (-1, 0): "left", (0, 1): "down", (0, -1): "up"}[(wx - bx, wy - by)]
                where = "tu es au bord : " if (bx, by) == (px, py) else f"Surf part du bord ({bx},{by}) : goto {bx} {by}, "
                return (f"({tx},{ty}) ne se rejoint qu'en surfant : {where}press \"{face}\" (vers l'eau), press \"a\" "
                        f"et réponds {self.r.yes_label()} à Surf (il faut Surf dans l'équipe et son badge) ; sur l'eau, "
                        f"goto {tx} {ty} marche sur l'eau et accoste (at {px},{py})")
        if hit is None and no_bike:
            # long grass in a bike's way: the path through it on foot, and where to get back on after it
            grass = set(no_bike)
            no_bike.clear()
            gprev, s, _ = plan((px, py), z0, surfing, {(gx, gy)})
            no_bike |= grass
            steps = []
            while s is not None:
                steps.append(s[:2])
                s = gprev[s]
            steps.reverse()
            inside = [k for k, p in enumerate(steps) if p in grass]
            if inside:
                bx, by = steps[min(inside[-1] + 1, len(steps) - 1)]
                return (f"({tx},{ty}) : le chemin passe par de l'herbe longue (\") où un vélo ne roule pas : descends "
                        f"du vélo (press \"select\" s'il est enregistré), goto {bx} {by} à pied (après l'herbe), "
                        f"remonte, puis goto {tx} {ty} (at {px},{py})")
        if hit is None and self.gen == 3 and not water_goal and (
                fm.get("acro") and not bikes["acro"] or slopes and not bikes["mach"]):
            saved, how = dict(bikes), None
            if fm.get("acro") and not saved["acro"]:
                bikes.update(acro={(x, y): b for x, y, b in fm["acro"]}, mach=False)
                aprev, s, _ = plan((px, py), z0, surfing, {(gx, gy)})
                used = set()
                while s is not None:
                    used.add(bikes["acro"].get(s[:2]))
                    s = aprev[s]
                if 0xD1 in used:
                    how = ("Vélo Cross", "par une pente bosselée (%), que seul le Vélo Cross monte et descend, en "
                                         "sautillant (sur ce vélo goto le fait : B tenu, puis la direction)")
                if not how and used - {None}:
                    how = ("Vélo Cross", "par les rails du Vélo Cross (sur ce vélo goto les suit : le long des rails, "
                                         "et d'un rail isolé à l'autre par des sauts de côté)")
            if not how and slopes and not saved["mach"]:
                bikes.update(acro={}, mach=True)
                if plan((px, py), z0, surfing, {(gx, gy)})[1]:
                    how = ("Vélo Course", "par une pente boueuse, qui ne se monte qu'en Vélo Course lancé (sur ce "
                                          "vélo goto la monte)")
            bikes.update(saved)
            if how:
                return (f"({tx},{ty}) ne se rejoint que {how[1]} : monte sur le {how[0]} (press \"select\" s'il est "
                        f"enregistré, sinon SAC, OBJETS RARES) ; le magasin de vélos de Lavandia échange Vélo Course "
                        f"et Vélo Cross ; puis goto {tx} {ty} (at {px},{py})")
        return None

    def goto_walk_path(self, path, px, py, bikes, slopes, acro_move):
        """goto_full, the path walked: (what stopped it or None, the tile reached cx, cy, the last step's dx, dy,
        replan)."""
        # walk straight runs; stop to re-plan when something blocks
        cx, cy, i = px, py, 0
        replan = False
        while i < len(path):
            dx, dy = path[i][0] - cx, path[i][1] - cy
            j = i
            if bikes["acro"] and abs(dx) + abs(dy) == 1 and acro_move((cx, cy), path[i], dx, dy) == "jump":
                if not self.side_jump(dx, dy):
                    replan = True
                    break
                cx, cy = path[i]
                i += 1
                continue
            if bikes["acro"] and abs(dx) + abs(dy) == 1 and acro_move((cx, cy), path[i], dx, dy) == "hop":
                k = i
                while k + 1 < len(path) and abs(path[k + 1][0] - path[k][0]) + abs(path[k + 1][1] - path[k][1]) == 1 \
                        and acro_move(path[k], path[k + 1], path[k + 1][0] - path[k][0],
                                      path[k + 1][1] - path[k][1]) == "hop":
                    k += 1
                hopped = self.bunny_hop(path[i:k + 1])
                # (a wild battle or a trainer after the last hop, as after a walk; or one that stopped the hops)
                held = self.held_after_walk(f"walked {k - i + 1} steps") if hopped else ""
                if not hopped:
                    self.tick(20)
                    held = ("battle started" if self.r.in_battle() else "interrupted by a dialogue"
                            if self.waiting_text() or self.script_running() else "")
                if held and not held.startswith("walked"):
                    _, x, y = self.r.position()
                    return held + f" (at {x},{y})", cx, cy, dx, dy, replan
                if not hopped:
                    replan = True
                    break
                cx, cy = path[k]
                i = k + 1
                continue
            if bikes["mach"] and path[i] in slopes and dy == -1:
                k = i
                while k < len(path) - 1 and path[k] in slopes:
                    k += 1
                self.mach_climb(path[k][1])
                _, x, y = self.r.position()
                if (x, y) != path[k]:
                    replan = True   # (the bike rolled on past it)
                    break
                cx, cy = path[k]
                i = k + 1
                continue
            if abs(dx) + abs(dy) > 1:  # a ledge: one press jumps two tiles
                n, dx, dy = 1, (dx > 0) - (dx < 0), (dy > 0) - (dy < 0)
            else:
                while j + 1 < len(path) and (path[j + 1][0] - path[j][0], path[j + 1][1] - path[j][1]) == (dx, dy) \
                        and not (bikes["mach"] and path[j + 1] in slopes and dy == -1) \
                        and not (bikes["acro"] and acro_move(path[j], path[j + 1], dx, dy) in ("jump", "hop")):
                    j += 1
                n = j - i + 1
            res = self.walk(dx * n, dy * n)
            if not res.startswith("walked"):
                if res.startswith("blocked"):
                    replan = True
                    break
                _, x, y = self.r.position()
                return res + f" (at {x},{y})", cx, cy, dx, dy, replan
            cx, cy = path[j]
            i = j + 1
        return None, cx, cy, dx, dy, replan

    def goto_path_end(self, tx, ty, key, fm, gx, gy, cx, cy, dx, dy, replan, falls):
        """goto_full, after the path: off the map's edge, the closest point, a door / stairs; None: plan again."""
        if not replan and (gx, gy) != (tx, ty) and (cx, cy) == (gx, gy):
            return self.walk(tx - gx, ty - gy)
        if not replan and (cx, cy) != (gx, gy):
            if (cx, cy - 1) in falls and (cx, cy) not in falls and ty < cy:
                # (facing north already, "up" would push into the current and turn the player south)
                up = self.r.bus.u8(self.r.player_object() + 0x18) & 0xF == 2
                turn = "" if up else "tourne-toi vers le haut (press \"up\"), "
                return (f"closest reachable point ({cx},{cy}), au pied d'une cascade : pour la monter, {turn}"
                        f"press \"a\" pour Cascade, puis {self.r.yes_label()} ; puis goto {tx} {ty}")
            return f"closest reachable point ({cx},{cy}): target ({tx},{ty}) not reachable from here"
        if not replan and any((x, y) == (tx, ty) for x, y, _ in fm["warps"]):
            # a door opens (animation, fade) before the map changes: up to ~1 s
            for _ in range(15):
                self.tick(4)
                if self.r.position()[0] != key:
                    self.tick(60)
                    self.settle()
                    return "map changed (door/stairs)"
            # exit mats, stairs and arrow warps work by pushing a direction while on them: the way we
            # came first, then the others; a push that only moves us is undone
            for ddx, ddy in dict.fromkeys([(dx, dy), (0, -1), (1, 0), (-1, 0), (0, 1)]):
                before = self.r.position()
                self.walk(ddx, ddy)
                after = self.r.position()
                if after[0] != key:
                    return "map changed (door/stairs)"
                if after != before:
                    self.walk(-ddx, -ddy)
        return None

    def goto_visible(self, tx, ty):
        """BFS over the visible 9x10 block grid to map coords (tx,ty), then walk the path.
        Games without a collision grid (Gen 2) just walk dx then dy."""
        for _attempt in range(4):
            grid = self.r.walk_grid()
            _, px, py = self.r.position()
            if (px, py) == (tx, ty):
                return "arrived"
            if grid is None:
                return self.walk(tx - px, ty - py)
            goal = (ty - py + 4, tx - px + 4)
            start = (4, 4)
            ok = ".@~" if self.gen == 3 and hasattr(self.r, "surfing") and self.r.surfing() else ".@"
            path = self.goto_visible_path(grid, start, goal, ok)
            if not path:
                return f"no path (at {px},{py})"
            repel.planned(self, len(path))
            r0, c0 = start
            for r, c in path:
                res = self.walk(c - c0, r - r0)
                if not res.startswith("walked"):
                    _, x, y = self.r.position()
                    return res + f" (at {x},{y})"
                r0, c0 = r, c
        _, x, y = self.r.position()
        return f"stopped at {x},{y}"

    @staticmethod
    def goto_visible_path(grid, start, goal, ok):
        """goto_visible's BFS over the 9x10 grid (rows, columns) from start: the cells to walk to the goal, or to
        the cell closest to it when it is not reached (tiles in `ok`; the goal is entered even when not walkable)."""
        prev = {start: None}
        q = deque([start])
        best = start
        dist = lambda p: abs(p[0] - goal[0]) + abs(p[1] - goal[1])  # noqa: E731
        while q:
            cur = q.popleft()
            if dist(cur) < dist(best):
                best = cur
            if cur == goal:
                break
            for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                n = (cur[0] + dr, cur[1] + dc)
                if n in prev or not (0 <= n[0] < 9 and 0 <= n[1] < 10):
                    continue
                if "~" in ok and grid[n[0]][n[1]] == "~" and grid[cur[0]][cur[1]] not in "~@":
                    continue  # (ashore Surf has ended)
                if grid[n[0]][n[1]] in ok or n == goal:
                    prev[n] = cur
                    q.append(n)
        target = goal if goal in prev else best
        path = []
        while target != start:
            path.append(target)
            target = prev[target]
        path.reverse()
        return path

    @GAME.op("walk",args=lambda c: (int(c.get("dx", 0)), int(c.get("dy", 0))))
    @repel.told
    def walk(self, dx, dy):
        """Walk until coordinates change by (dx,dy) or blocked/interrupted. Gen 3 runs (B held: running
        shoes once the player has them, no effect before). Ending on a door: its map is waited for."""
        res = self.walk_run(dx, dy)
        if self.gen in (2, 3):   # (Gen 2 has `stepping` too since its full map: a ledge hop ends cleanly)
            # the last step's end (a hop ashore lasts ~30 frames): a press sent during it is lost
            for _ in range(30):
                if not self.r.stepping():
                    break
                self.tick(2)
        if res.startswith("walked") and self.gen in (1, 2):
            res = self.after_walk12(res)
        if res.startswith("walked") and self.gen == 3:
            # a step onto a door ends before the door opens: the map changes a moment later (else the next
            # command found itself in another map)
            key, x, y = self.r.position()
            fm = self.full_map()
            if fm and any((wx, wy) == (x, y) for wx, wy, _ in fm["warps"]) and self.door_opened(key):
                return res + " ; map changed (door)"
            return self.held_after_walk(res)
        return res

    def door_opened(self, key):
        """walk, ended on a door: up to 20 × 4 frames for the map (key) to change; True once it did (then settled)."""
        for _ in range(20):
            self.tick(4)
            if self.r.position()[0] != key:
                self.tick(60)
                self.settle()
                return True
        return False

    def held_after_walk(self, res):
        """Gen 3, after a walk's last step: a wild battle, a trainer who saw the player or a scene starting there
        holds the player at the step's end (PlayerAvatar.tileTransitionState stays 2; nothing happening: 0 the next
        frame) or runs a script (a trainer's: Rubis, from the last step's start, its text ~100 frames later), and the
        battle shows ~100 frames later (Emerald, Task_BattleStart 5 frames after the step): waited for, so walk /
        goto say it instead of "walked" / "arrived" (the next command said "battle started after 0 steps")."""
        for _ in range(12):
            if not self.r.ready():
                return res
            if self.r.bus.u8(self.r.s("gPlayerAvatar") + 3) != 2 and not self.script_running():
                return res
            self.tick(1)
        done = res.split()[1]
        for _ in range(60):
            if self.r.in_battle():
                return f"battle started after {done} steps"
            if self.waiting_text() or self.r.menu():
                return f"interrupted by a dialogue after {done} steps"
            if self.r.bus.u8(self.r.s("gPlayerAvatar") + 3) != 2 and not self.script_running():
                return res   # (it was only a pause)
            self.tick(5)
        return res

    def side_jump(self, dx, dy):
        """Acro Bike: one tile sideways (onto an isolated rail): B and the direction pressed together (pret
        sAcroBikeTricksList: both new presses within 4 frames), the bike hops in ~17 frames and keeps its facing.
        True when the player moved."""
        d = {(1, 0): "right", (-1, 0): "left", (0, 1): "down", (0, -1): "up"}[(dx, dy)]
        before = self.r.position()
        self.emu.release("b")
        self.tick(2)
        self.emu.press("b")
        self.emu.press(d)
        try:
            self.tick(4)
            self.emu.release(d)
            for _ in range(40):
                self.tick(1)
                if self.r.position() != before and self.r.bus.u8(self.r.s("gPlayerAvatar") + 3) == 0:
                    break
        finally:
            self.emu.release(d)
            self.emu.release("b")
        self.tick(4)
        return self.r.position() != before

    def bunny_hop(self, tiles):
        """Acro Bike over a bumpy slope (Jagged Pass, behaviour 0xD1): only a bunny hop enters it (riding into it
        collides; on foot and on the Mach Bike too): B held ~50 frames stands the bike on its back wheel and hops in
        place (PlayerAvatar.acroBikeState +8 = 3, a hop every 16 frames), a direction held then hops a tile per hop, up
        or down the slope alike (the tile changes as the hop starts); B released on flat ground ends it (on the slope
        the bike keeps hopping). True when the player stands on the last of `tiles` (a path, one tile apart)."""
        av = self.r.s("gPlayerAvatar")
        d = None
        self.emu.press("b")
        try:
            for _ in range(90):
                self.tick(1)
                if self.r.bus.u8(av + 8) == 3:
                    break
            else:
                return False
            for t in tiles:
                _, x, y = self.r.position()
                nd = {(1, 0): "right", (-1, 0): "left", (0, 1): "down", (0, -1): "up"}.get((t[0] - x, t[1] - y))
                if nd is None:
                    return False
                if nd != d and d:
                    self.emu.release(d)
                if nd != d:
                    d = nd
                    self.emu.press(d)
                if not self.hop_landed(t):
                    return False
        finally:   # (B released as the last hop starts: on flat ground it lands with the wheel down, no hop more)
            if d:
                self.emu.release(d)
            self.emu.release("b")
        for _ in range(30):   # (landed: wheel down; on the slope it hops on in place)
            self.tick(1)
            tts, state = self.r.bus.u8(av + 3), self.r.bus.u8(av + 8)
            if (tts, state) in ((0, 0), (2, 3)):
                break
        return self.r.position()[1:] == tuple(tiles[-1])

    def hop_landed(self, t):
        """bunny_hop, a hop towards tile t: up to 40 frames; True once the player stands on it."""
        for _ in range(40):
            self.tick(1)
            if self.r.position()[1:] == tuple(t):
                return True
        return False

    def mach_climb(self, top):
        """Mach Bike up a muddy slope (pret ForcedMovement_MuddySlope slides the player south unless going north
        faster than PLAYER_SPEED_FAST; from the slope's foot it slid back): a tile back south for the run-up, then up
        held until the row `top` above the slope; the bike rolls on a tile or two after the release."""
        self.walk(0, 1)
        self.emu.press("up")
        try:
            for _ in range(150):
                self.tick(1)
                if self.r.position()[2] <= top:
                    break
        finally:
            self.emu.release("up")
        last, still = self.r.position(), 0
        for _ in range(60):   # (until the bike stands)
            self.tick(2)
            p = self.r.position()
            still = still + 1 if p == last and not self.r.stepping() else 0
            if still >= 6:
                break
            last = p

    def walk_run(self, dx, dy):
        # B (running shoes) only on foot: on the Acro Bike it stands the bike on its back wheel, under the
        # water the player did not move at all
        if self.gen != 3 or self.blind or not self.r.avatar_flags() & 1:
            return self.walk_steps(dx, dy)
        self.emu.press("b")
        try:
            return self.walk_steps(dx, dy)
        finally:
            self.emu.release("b")

    def step_press(self, d, before):
        """One step's press. Gen 3: held until the player's tile changes (it changes as the step starts), so a
        fast step (running, surfing, a bike) does not run into a second one (a 10-frame press did: one tile too
        far on the water); else 10 frames."""
        if self.gen != 3 or self.blind:
            self.press(d, hold=10, after=8)
            return
        # on a bike, a direction pressed before the last step ends adds speed (Mach Bike: 3 steps asked, 5
        # tiles gone): first the end of that step
        if self.r.on_bike():
            for _ in range(30):
                if not self.r.stepping():
                    break
                self.tick(1)
        self.emu.press(d)
        try:
            for _ in range(24):
                self.tick(1)
                if self.r.position() != before:
                    break
        finally:
            self.emu.release(d)
        self.tick(8)

    def walk_steps(self, dx, dy):
        steps = []
        if dx:
            steps += ["right" if dx > 0 else "left"] * abs(dx)
        if dy:
            steps += ["down" if dy > 0 else "up"] * abs(dy)
        done, start = 0, self.r.position()
        for k, d in enumerate(steps):
            # a waterfall's current took the player further down: the steps already gone are not pressed
            if self.gen == 3 and k >= abs(dx) and dy > 0 and self.r.position()[0] == start[0] \
                    and self.r.position()[2] - start[2] >= k - abs(dx) + 1:
                done += 1
                continue
            # a wild Pokémon or a trainer who saw the player: pressing on would move cursors in the battle
            # or answer the dialogue
            if self.r.in_battle():
                return f"battle started after {done} steps"
            if self.gen == 3 and self.waiting_text():
                return f"interrupted by a dialogue after {done} steps"
            if self.gen in (1, 2) and (said := self.field_message12()) is not None:
                return self.dialogue12(done, said)
            before = self.r.position()
            self.step_press(d, before)
            for _ in range(10):  # wait for movement to settle
                if self.r.position() != before:
                    break
                self.tick(2)
            if self.gen == 3 and self.r.surfing():
                self.waterfall_foot()
            after = self.r.position()
            if after == before:
                after = self.step_again(d, before)
                if after == before and self.r.in_battle():
                    return f"battle started after {done} steps"
                if after == before and self.gen == 3 and (self.waiting_text() or self.script_running()):
                    return f"interrupted by a dialogue after {done} steps"   # (the Repel's last step: its script)
                if after == before and self.gen in (1, 2) and (said := self.field_message12()) is not None:
                    return self.dialogue12(done, said)
                if after == before:
                    return f"blocked after {done}/{len(steps)} steps going {d}"
            done += 1
            if self.r.in_battle():  # (the map key reads differently during a battle)
                return f"battle started after {done} steps"
            if after[0] != before[0]:
                self.tick(90)
                self.settle()
                if self.gen == 3 and self.r.in_battle():
                    # (Emerald moves its save blocks as a battle starts: for a frame the position reads zeros)
                    return f"battle started after {done - (self.r.position()[1:] == before[1:])} steps"
                return f"map changed after {done} steps"
        return f"walked {done} steps"

    def after_walk12(self, res):
        """walk, Gen 1/2, all steps walked: the battle or the message the last step brought (the Repel's 200th step:
        its box opens a few frames after the step), else `res` as it was."""
        done = int(res.split()[1])
        for _ in range(6):
            if self.r.in_battle():
                return f"battle started after {done} steps"
            if (said := self.field_message12()) is not None:
                return self.dialogue12(done, said)
            self.tick(2)
        return res

    @staticmethod
    def dialogue12(done, said):
        """walk, Gen 1/2: the message that opened over the field, quoted (the agent greps walk's output)."""
        return f"interrupted by a dialogue after {done} steps" + (f" | lu : {said} (./g text)" if said else "")

    def waterfall_foot(self):
        """walk_steps, surfing: on a waterfall the current pushes the player south tile after tile: until its foot."""
        for _ in range(200):
            p = self.r.position()
            if self.r.behaviour_at(p[1], p[2]) != 0x13 and not self.r.stepping():
                break
            self.tick(2)

    def step_again(self, d, before):
        """walk_steps, a step that did not move (blocked): tried to turn+move once more; the position after."""
        self.step_press(d, before)
        after = self.r.position()
        if after == before:
            # pushing against a door mat or a cave exit starts a warp: the fade takes a while
            # before the map changes, so give it time before calling it a wall
            for _ in range(20):
                self.tick(4)
                after = self.r.position()
                if after[0] != before[0]:
                    break
        return after

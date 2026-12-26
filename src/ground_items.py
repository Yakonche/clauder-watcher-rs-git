"""Items lying on the ground near the player, said in the answer of goto / walk / press / state ("objet au sol à (45,12), 6 pas"):
only `./g map` listed them, so agents walked past. Those that can be reached on foot now, from their own map objects
(readers' "item" kind: the item balls, never a starter's or a decoration). Gen 1 to 5."""
from collections import deque

NEAR = 15    # steps: about two screens
TELLS = 4    # times an item is said (one that cannot be taken after all: the bag full, a script)
WALKED = '."'


def steps_to(rows, me, goals, free=WALKED):
    """{goal: steps} on foot over the map's rows (x, y from 0), a goal's own tile being an object's."""
    seen, todo, out = {me: 0}, deque([me]), {}
    while todo and len(out) < len(goals):
        x, y = cur = todo.popleft()
        if seen[cur] >= NEAR:
            break
        for n in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if n in seen or not (0 <= n[1] < len(rows) and 0 <= n[0] < len(rows[n[1]])):
                continue
            if n in goals:
                seen[n] = out[n] = seen[cur] + 1
            elif rows[n[1]][n[0]] in free:
                seen[n] = seen[cur] + 1
                todo.append(n)
    return out


def near(g):
    """[(steps, x, y)] of the items on the ground within NEAR steps, the nearest first."""
    r = g.r
    key, x, y = r.position()
    if g.gen >= 4:
        import play4
        close = [(o["x"], o["y"]) for o in r.map_objects() if o["kind"] == "item"
                 and abs(o["x"] - x) + abs(o["y"] - y) <= NEAR]
        if not close:
            return []
        grid, npcs, me, ways = r.walk_grid()
        found = {p: play4.path(grid, npcs, me, p, ways, None, play4.FREE, getattr(r, "levels", None)) for p in close}
        return sorted((len(way), *p) for p, way in found.items() if way and len(way) <= NEAR)
    fm = g.full_map() or {}
    goals = {(o["x"], o["y"]) for o in fm.get("objects") or () if o.get("kind") == "item"}
    return sorted((n, *p) for p, n in steps_to(fm.get("rows") or [], (x, y), goals).items()) if goals else []


def note(g, op, msg):
    """The answer `msg` of a move, with the items on the ground beside the way."""
    if op not in ("goto", "walk", "press", "state") or msg is None:
        return msg
    try:
        r, now = g.r, g.r.position()
        ds = hasattr(r, "on_map")
        if op == "press" and now == getattr(g, "items_from", None):   # (a menu, a dialogue: the player did not move)
            return msg
        g.items_from = now
        if ds and (not r.on_map() or r.busy()) or not ds and r.in_battle() or now[0] in (None, "-"):
            return msg
        told = g.__dict__.setdefault("items_told", {})
        if any(k[0] != now[0] for k in told):   # (another map: said again when the player comes back)
            told.clear()
        new = [it for it in near(g) if op == "state" or told.get((now[0], *it[1:]), 0) < TELLS]
    except Exception:  # noqa: BLE001  (memory being rewritten, a screen it does not know: no note)
        return msg
    if not new:
        return msg
    for _, x, y in new if op != "state" else ():
        told[(now[0], x, y)] = told.get((now[0], x, y), 0) + 1
    where = ", ".join(f"({x},{y}) " + ("juste à côté" if n == 1 else f"à {n} pas") for n, x, y in new[:3])
    return (f"{msg} ; " if msg else "") + f"objet au sol {where} : ramasse-le (./g goto x y, puis press \"a\")"

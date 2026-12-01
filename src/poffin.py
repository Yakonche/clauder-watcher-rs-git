"""Gen 4 Poffin cooking (Diamond / Pearl / Platinum, the Poffin House of Hearthome City): `./g poffin [berry]`.

The game keeps running between the agent's commands, so the stirring (circles with the stylus, in the direction
the game asks, fast enough not to burn, slow enough not to spill) is played here, frame by frame, from the pot's
state in RAM. Found by observation (the pokeplatinum sources were not on disk), checked on French and English
Platinum and on Diamond / Pearl:

- The cooking screen's main struct is a heap block (marked "UD" 0x20 bytes before its data) of SIZE bytes. B = its
  data: B+0x0C the phase (6 the berry going in and the countdown, 7 cooking, 8 "FINI!", 10 the results), B+0x10 the
  step inside it (phase 10: 4 the results table, 6 "... put away the Poffins", 8 "keep cooking?" YES / NO).
- The pot, P = B + POT: +0x4C the time (ticks of 1/30 s, the results' "Temps"), +0x58 the direction asked (1
  counter-clockwise, 0 clockwise; the arrows of +0x24 show it again at each new pick), +0x64 1 while counting down,
  +0x68 the batter's stage (0..2), +0x6C its turns in this stage (16 = next stage; a stage also ends after 20 s),
  +0x74 the batter's speed (signed, 0x10000 = one turn a tick, at most 3640), +0x7C burns, +0x80 spills (one each
  time +0x88, counting the ticks the batter turned too fast, reaches 30).
- The stylus pushes the batter only when it goes clearly faster than it, so the engine stirs in quick circles while
  the batter is slower than a target and slowly (no push, the batter slows down) above it: a bang-bang on +0x74,
  just under the spilling speed, with wider circles (more push) after a change of direction.
- The Poffin made is the new 8-byte record of the Poffin Case in the save (flavour type, spicy, dry, sweet, bitter,
  sour, smoothness, 0; type 30 = empty slot); its name is the type's in the ROM's Poffin names (29 strings).
- The berry is chosen in the game's own bag screen (Berries only, "0/100" Poffins counted on it): its cursor is
  found by pressing down / up once and seeing which (row, scroll) u16 pair of RAM moved; the list is the Berries
  pocket in bag order, then the cancel row. The table's ALONE / IN A GROUP / INFO / EXIT menu (it wraps) is found
  the same way (a byte 0..3 following down then up): the reader's menu line kept "cursor 1/4" on another line.
"""
import math
import re

import numpy as np

import games
import lang
import menus
import rom4

RAM0, RAM_LEN = 0x02000000, 0x400000
# the bag screen's berry list (one row a press, it scrolls) and the table's 4-line menu (it wraps: never used): up / down
BERRIES = menus.Menu()
SOLO = menus.Menu(4)
USED = 0x5544                   # a heap block in use ("UD"), its header 0x20 bytes before the data
SIZE = {"pt": 0x1614, "dp": 0x15F8}   # the cooking struct's block size (header word +4)
POT = 0x29C                     # the pot inside the cooking struct
EMPTY = 30                      # the flavour type of an empty Poffin Case slot
CENTRE = (128, 100)             # the pot on the touch screen
YES, NO = (217, 80), (217, 116)  # the "keep cooking?" buttons (touch screen; D/P's NO is a little higher)
# the batter's speed aimed at in each stage (the game counts "too fast" from about 3580 in stage 0, higher later)
TARGET = (3400, 3450, 3500)
FAST, SLOW = 14, 45             # frames per turn of the stylus: pushing / letting the batter slow down
RADIUS, WIDE = 50, 70           # the circle's radius; wider (more push) while far under the target
WIDE_GAP = 800
_NAMES = {}                     # game -> the ROM's 29 Poffin names


def _u32(mem, at):
    return int(mem[at:at + 4].view("<u4")[0])


def _s32(mem, at):
    return int(mem[at:at + 4].view("<i4")[0])


def cooking(r):
    """Offset of the cooking struct's data in RAM (B), None when the cooking screen is not running."""
    mem = r.ram()
    u = mem[:RAM_LEN].view("<u4")
    for h in np.flatnonzero((u[:-1] == USED) & (u[1:] == SIZE[r.family])).tolist():
        b = 4 * h + 0x20
        phase = _u32(mem, b + 0xC)
        if 5 <= phase <= 12 and _u32(mem, b + POT + 0x58) in (0, 1) and _u32(mem, b + POT + 0x68) <= 3:
            return b
    return None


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


def berry_bag(r):
    """The game's bag screen opened for a Poffin (its "N/100" Poffin count is shown, Berries only)."""
    return any(re.fullmatch(r"\d{1,3}/100", s) for s in live_strings(r))


def poffin_names(g):
    """The ROM's 29 Poffin names by flavour type (its text file whose first string is the Spicy Poffin's)."""
    if g.name not in _NAMES:
        found = []
        try:
            rom = rom4.Rom(games.rom_path(g.name))
            data = next((d for d in (rom.file(p) for p in rom4.ARCHIVES) if d), None)
            found = names_in(data)
        except (OSError, ValueError):
            pass
        _NAMES[g.name] = found
    return _NAMES[g.name]


def names_in(data):
    """poffin_names' look in the ROM's text archive (data, None): the first text file of 29 strings whose first is a
    Poffin's; [] when none."""
    for blob in rom4.narc(data) if data else []:
        first = rom4.strings(blob, 0)
        if first and "offin" in first[0] and len(rom4.strings(blob)) == 29:
            return rom4.strings(blob)
    return []


def case_records(r):
    """The save's general block as 8-byte records (the Poffin Case is 100 of them in it), or None."""
    gen = r.general()
    if gen is None:
        return None
    return r.ram()[gen:gen + 0x8000].copy()


def new_poffin(g, before):
    """The record the cooking added to the Poffin Case: (type, [5 flavours], smoothness), None when not seen."""
    after = case_records(g.r)
    if before is None or after is None:
        return None
    a, b = before.reshape(-1, 8), after.reshape(-1, 8)
    for k in np.flatnonzero((a[:, 0] == EMPTY) & (b[:, 0] < 29) & (a[:, 1:].sum(1) == 0)).tolist():
        rec = b[k].tolist()
        if 0 < max(rec[1:6]) <= 255:
            return rec[0], rec[1:6], rec[6]
    return None


def words(g):
    """The question's two buttons as the game writes them."""
    return ("OUI", "NON") if games.GAMES[g.name].get("lang") == "F" else ("YES", "NO")


def describe(g, rec):
    kind, flavours, smooth = rec
    names = poffin_names(g)
    name = names[kind] if kind < len(names) else f"Poffin (type {kind})"
    words = ("épicé", "sec", "sucré", "amer", "acide")
    parts = ", ".join(f"{w} {v}" for w, v in zip(words, flavours) if v)
    return f"{name} niveau {max(flavours)}, onctuosité {smooth} (saveurs : {parts or 'aucune'})"


# --- the berry ------------------------------------------------------------------------------------------------
def berries(r):
    """The Berries pocket in bag order (the bag screen's list): [item name...]."""
    for label, items in r.pockets():
        if label == "Baies":
            return [name for name, qty in items]
    return []


def pick_index(r, want):
    """The list row of the berry asked (any language, a part of the name is enough), or a French refusal."""
    have = berries(r)
    if not have:
        return "pas de baie dans le SAC : impossible de cuisiner"
    k = lang.key(want)
    keys = [{lang.key(n), *(lang.key(v) for v in lang.names("items", n).values())} for n in have]
    bare = [{x.replace("BAIE", "").replace("BERRY", "") for x in ks} for ks in keys]   # ("ORAN" for "Baie Oran")
    exact = [i for i, ks in enumerate(keys) if k in ks or k in bare[i]]
    loose = exact or [i for i, ks in enumerate(keys) if any(k and k in x for x in ks)]
    if len(set(have[i] for i in loose)) == 1:
        return loose[0]
    listed = ", ".join(have)
    if not loose:
        return f"pas de « {want} » dans le SAC ; les baies : {listed}"
    return f"« {want} » est ambigu : {', '.join(have[i] for i in loose)} ; précise"


def _pairs(r):
    """Every 4-aligned (row, scroll) u16 pair of RAM as row + scroll (a list cursor's place), and a mask of the
    plausible ones (row 1..9, scroll < 128)."""
    v = r.ram()[:RAM_LEN].view("<u2").reshape(-1, 2).astype(np.int32)
    return v[:, 0] + v[:, 1], (v[:, 0] >= 1) & (v[:, 0] <= 9) & (v[:, 1] < 128)


def move_cursor(g, target, rows):
    """Moves the bag screen's cursor to list row `target` (0 = the first berry) with up / down, following the
    cursor found in RAM. True when it is there."""
    cur = None
    # find it: a pair that goes one row down, then back up (or up then down, the cursor on the last row); a
    # counter of the game can go up by one by chance, not up then down
    for keys in (("down", "up"), ("up", "down"), ("down", "up")):   # (a first key can be lost)
        place, ok = _pairs(g.r)
        cands = np.flatnonzero(ok)
        for key in keys:
            step = 1 if key == "down" else -1
            g.run_seq(f"{key} wait6")
            now, ok2 = _pairs(g.r)
            cands = cands[(now[cands] - place[cands] == step) & ok2[cands]]
            place = now
        if len(cands):
            cur = int(place[cands[0]]) - 1
            break
    if cur is None:
        return False
    if len(set((place[cands] - 1).tolist())) > 1:
        # several pairs follow the keys (the screen's own copies of the row): they agree only once the list's top is
        # reached (row 1, scroll 0), so up until nothing moves any more
        still = 0
        for _ in range(2 * rows + 8):
            g.run_seq("up wait6")
            g.tick(10)
            now, ok2 = _pairs(g.r)
            moved = (now[cands] - place[cands] == -1) & ok2[cands]
            place = now
            if moved.any():
                cands, still = cands[moved | (now[cands] == 1)], 0
                continue
            still += 1
            if still >= 2:
                break
        cands = cands[place[cands] == 1]
        if not len(cands):
            return False
        cur = 0
    at = {"cur": cur, "cands": cands, "place": place, "lost": 0}

    def go(key):
        """One press, the cursor followed in the pairs that move with it; False once lost for good."""
        step = 1 if key == "down" else -1
        g.run_seq(f"{key} wait6")
        cands, place = at["cands"], at["place"]
        now, ok2 = _pairs(g.r)
        moved = cands[(now[cands] - place[cands] == step) & ok2[cands]]
        if not len(moved):
            g.tick(10)   # (the list still scrolling: the move can come late)
            now, ok2 = _pairs(g.r)
            moved = cands[(now[cands] - place[cands] == step) & ok2[cands]]
        if not len(moved):
            at["lost"] += 1   # (a key taken during the list's scrolling is lost: once more)
            return at["lost"] <= 3   # (an edge, or the cursor lost)
        at["cands"], at["place"] = moved, now
        at["cur"] = int(now[moved[0]]) - 1
    return menus.drive(lambda: at["cur"], go, target, menu=BERRIES, tries=2 * rows + 8, final=True).ok


def choose_berry(g, want):
    """On the bag screen: the berry asked under the cursor, A, then OK; "" once the cooking screen is up."""
    r = g.r
    k = pick_index(r, want)
    if isinstance(k, str):
        return k
    name = berries(r)[k]
    if not move_cursor(g, k, len(berries(r)) + 1):
        return f"le curseur du SAC n'a pas pu être amené sur {name} : regarde l'image"
    g.run_seq("a wait20 a")   # (the berry, then OK: the first line of its little menu)
    for _ in range(240):
        g.tick(1)
        if cooking(r) is not None:
            return ""
    return (f"{name} choisie, mais l'écran de cuisson n'est pas venu : regarde l'image (Boîte Poffin pleine ? "
            "press b pour revenir)")


def solo_menu(r):
    """In the Poffin House, the table's menu (ALONE / IN A GROUP / INFO / EXIT) open: (cursor row, the first
    line's words), else None."""
    try:
        if "offin" not in (r.place(r.map_id()) or ""):
            return None
        menu = r.read_state().get("menu") or ""
    except Exception:  # noqa: BLE001  (between two screens)
        return None
    m = re.search(r"cursor (\d+)/4 = [^;]*; ([^/]+) /", menu)
    if not m or lang.key(m.group(2)) not in ("ENSOLO", "ALONE"):
        return None
    return int(m.group(1)), m.group(2).strip()


def menu_row(g):
    """The table's 4-line menu: the row under its cursor (0 = ALONE), found as a RAM byte that follows a down then
    an up (the menu wraps: 3 + 1 = 0); None when no byte or several disagreeing ones do. (The reader's menu line
    kept "cursor 1/4" while the cursor was on the second line.)"""
    snaps = [g.r.ram()[:RAM_LEN].copy()]
    for key in ("down", "up"):
        g.run_seq(f"{key} wait10")
        snaps.append(g.r.ram()[:RAM_LEN].copy())
    a, b, c = (s.astype(np.int16) for s in snaps)
    hit = (a <= 3) & (b <= 3) & (c == a) & (b == (a + 1) % 4)
    rows = set(a[hit].tolist())
    return rows.pop() if len(rows) == 1 else None


def bag_up(g):
    """Waits for the game's bag screen of the Poffins (after ALONE or YES); True once its keys are taken."""
    for _ in range(300):
        g.tick(2)
        if cooking(g.r) is None and berry_bag(g.r):
            g.tick(60)   # (the screen fades in: keys before that are lost)
            return True
    return False


# --- the cooking --------------------------------------------------------------------------------------------
def stir(g, b):
    """Plays the pot from the berry's arrival to "FINI!": (ticks, burns, spills), or None when it stopped."""
    r = g.r
    p = b + POT
    ang, rad = 0.0, float(RADIUS)
    try:
        for _ in range(150 * 60):   # (a cooking lasts 60 s at most: 3 stages of 20 s)
            mem = r.ram()
            phase = _u32(mem, b + 0xC)
            if phase not in (5, 6, 7):
                break
            if phase == 7 and _u32(mem, p + 0x64) == 0:   # (cooking, the countdown over)
                want = 1 if _u32(mem, p + 0x58) == 0 else -1   # (+1: clockwise on the screen)
                speed = _s32(mem, p + 0x74) * want            # the batter's speed in the direction asked
                target = TARGET[min(_u32(mem, p + 0x68), 2)]
                ang += want * 2 * math.pi / (FAST if speed < target else SLOW)
                rad += max(min((WIDE if speed < target - WIDE_GAP else RADIUS) - rad, 1.0), -1.0)
                g.emu.touch(CENTRE[0] + rad * math.cos(ang), CENTRE[1] + rad * math.sin(ang))
            else:
                g.emu.untouch()
            g.tick(1)
    finally:
        g.emu.untouch()
    mem = r.ram()
    if _u32(mem, b + 0xC) < 8:
        return None
    return _u32(mem, p + 0x4C), _u32(mem, p + 0x7C), _u32(mem, p + 0x80)


def to_question(g, b, limit=1800):
    """From "FINI!" through the results and the "put away" message to the "keep cooking?" question (A on each).
    True when the question is up."""
    r = g.r
    for _ in range(limit // 10):
        mem = r.ram()
        if cooking(r) != b:   # (the cooking screen is gone)
            return False
        phase, step = _u32(mem, b + 0xC), _u32(mem, b + 0x10)
        if phase == 10 and step == 8:
            return True
        if phase == 10 and step in (4, 6):   # (the results table, the message: A passes them)
            g.tick(90 if step == 4 else 10)   # (the table fills in line by line: seen whole on the screen first)
            g.run_seq("a wait30")
        else:
            g.tick(10)
    return False


def cook(g, b, before):
    r = g.r
    got = stir(g, b)
    if got is None:
        return "la cuisson s'est arrêtée avant la fin : regarde l'image"
    ticks, burns, spills = got
    asked = to_question(g, b)
    rec = new_poffin(g, before)
    if rec is None:   # (the case was not readable before: the results' own line, "Poffin Epicé N. 11 x 01")
        line = next((s for s in live_strings(r) if re.search(r" (N|Lv)\. \d+ x \d+$", s)), "")
        made = line or "un Poffin (lis l'image)"
    else:
        made = describe(g, rec)
    out = (f"Poffin cuisiné : {made} ; temps {ticks // 30}.{ticks % 30 * 100 // 30:02d} s, "
           f"débordé {spills} fois, brûlé {burns} fois")
    if asked:
        yes, no = words(g)
        out += (f". La question « continuer à cuisiner ? » attend : ./g poffin <baie> (touche {yes} et cuisine "
                f"cette baie) ; {no} touch {NO[0]} {NO[1]} (fini : retour à la Poffinerie)")
    else:
        out += ". Regarde l'image (la question « continuer ? » n'est pas venue)"
    return out


def command(g, cmd):
    """`./g poffin [berry]`: plays the Poffin cooking from the pot, from the bag screen of the Poffin House (with a
    berry's name), or from the "keep cooking?" question (with a berry's name: YES first). French answer."""
    r = g.r
    if getattr(r, "family", "") not in SIZE:
        return "poffin: seulement dans Diamant / Perle / Platine (la Poffinerie d'Unionpolis)"
    want = str(cmd.get("berry") or "").strip()
    b = cooking(r)
    if b is not None:
        mem = r.ram()
        phase, step = _u32(mem, b + 0xC), _u32(mem, b + 0x10)
        if phase in (8, 10) and not (phase == 10 and step == 8):
            to_question(g, b)
            phase, step = _u32(r.ram(), b + 0xC), _u32(r.ram(), b + 0x10)
        if phase == 10 and step == 8:
            if not want:
                yes, no = words(g)
                return (f"la question « continuer à cuisiner ? » attend : ./g poffin <baie> ({yes} et cette baie) "
                        f"ou {no} touch {NO[0]} {NO[1]} ; les baies : {', '.join(berries(r)) or 'aucune'}")
            if isinstance(pick_index(r, want), str):
                return pick_index(r, want)
            before = case_records(r)
            g.touch(*YES, hold=6, after=20)
            if not bag_up(g):
                return f"{words(g)[0]} touché, mais le SAC n'est pas venu : regarde l'image"
            why = choose_berry(g, want)
            if why:
                return why
            return cook(g, cooking(r), before)
        if phase in (5, 6, 7):
            return cook(g, b, case_records(r))
        return f"poffin: écran de cuisson dans un état inattendu (phase {phase}, étape {step}) : regarde l'image"
    if berry_bag(r):
        if not want:
            return f"le SAC attend une baie : ./g poffin <baie> ; les baies : {', '.join(berries(r)) or 'aucune'}"
        before = case_records(r)
        why = choose_berry(g, want)
        if why:
            return why
        return cook(g, cooking(r), before)
    solo = solo_menu(r)
    if solo:
        if not want:
            return (f"le menu {solo[1]} attend : ./g poffin <baie> le choisit et cuisine cette baie ; les baies : "
                    f"{', '.join(berries(r)) or 'aucune'}")
        if isinstance(pick_index(r, want), str):
            return pick_index(r, want)
        row = menu_row(g)
        if row is None:
            return (f"le curseur du menu {solo[1]} n'a pas été trouvé : mets-le sur {solo[1]} (regarde l'image), "
                    "press a, puis ./g poffin <baie> quand le SAC des baies est ouvert")
        before = case_records(r)
        g.run_seq(" ".join([f"{k} wait6" for k in menus.plan(SOLO, row, 0)] + ["wait10 a"]))
        if not bag_up(g):
            return f"{solo[1]} choisi, mais le SAC des baies n'est pas venu : regarde l'image"
        why = choose_berry(g, want)
        if why:
            return why
        return cook(g, cooking(r), before)
    return ("poffin: pas devant la marmite ni le SAC des Poffins. À la Poffinerie d'Unionpolis (Hearthome), avec la "
            "Boîte Poffin et des baies : parle à une personne d'une table (press a, puis ./g text), choisis EN SOLO "
            "(ALONE) ou fais ./g poffin <baie> quand ce menu est là")

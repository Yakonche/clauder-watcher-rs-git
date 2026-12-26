"""Poké Balls: what each ball of the bag is worth against the wild Pokémon in front, and which one to throw
(`state`'s BALLS block, `catch`'s own choice, `catch <ball>`).

`info(g, st)` (g: the server's Game, st: the state just read, a wild battle) gives one row per kind of ball
owned: its multiplier now, what it needs, the chance of capture per throw. The chance is the game's own formula:

- Gen 3 (pret pokeemerald / pokefirered / pokeruby, Cmd_handleballthrow) and Gen 4 (pokeplatinum
  BattleScript_CalcCatchShakes, pokeheartgold the same with the Apricorn balls):
      a = rate * ball / 10 * (3 * HPmax - 2 * HP) / (3 * HPmax)        (integers, in that order)
      a * 2 asleep or frozen, a * 1.5 poisoned, burned or paralysed
      a > 254: caught. Else b = 1048560 / sqrt(sqrt(16711680 / a)) and four shakes, each passed when a random
      16-bit number is under b: chance (b / 65536) ^ 4.
  ball / 10: Ultra 2, Great 1.5, Poké 1, Safari 1.5, Net 3 (Water / Bug), Dive 3.5 (Gen 3: an underwater map; Gen 4:
  the battle's ground is water), Nest (40 - level) / 10 (at least 1), Repeat 3 (species caught before), Timer
  (turns + 10) / 10 (at most 4), Luxury / Premier / Heal / Cherish / Friend 1, Dusk 3.5 (night or cave), Quick 4
  (first turn); HeartGold / SoulSilver: Sport 1.5, and five balls that multiply the species' catch rate itself
  (`APRICORN`, then capped at 255; the ball's factor stays 1): Fast 4 (base speed 100 or more), Level 2 / 4 / 8 (the
  player's level above the wild one's, above its double, above four times it), Lure 3 (fishing), Love 8 (same
  species, other sex), Moon 4 (the 14 species of the Moon Stone families); Heavy: the rate itself - 20 / + 20 / + 30
  / + 40 by weight (then 255 at most, 1 at least, 0 stays 0). The Master Ball always catches. Ruby / Sapphire: a
  badly poisoned Pokémon gets no bonus (the check is left out there, Emerald and FRLG have it).
  Checked against pret's pokeemerald / pokefirered / pokeruby (Cmd_handleballthrow), pokeplatinum
  (BattleScript_CalcCatchShakes) and pokeheartgold (BattleSystem_CalculateBallShakes, its data in
  asm/overlay_12_battle_command.s).
- The Safari Zone (Gen 3, gBattleTypeFlags 0x80): the rate is the battle's catch factor * 1275 / 100 (the factor
  starts at the species' rate * 100 / 1275 and changes with the menu's other commands), the Safari Ball 1.5.
- Gen 5: x = (3 * HPmax - 2 * HP) * rate * ball / (3 * HPmax), * 2.5 asleep or frozen, * 1.5 other status;
  x >= 255: caught. Else y = 65536 / (255 / x) ^ (1/4) and three shakes; a critical capture (one shake) first:
  chance min(255, x) * p / 6 / 256, p by the number of species caught (0 up to 30, 0.5 up to 150, 1 up to 300,
  1.5 up to 450, 2 up to 600, 2.5 above). Balls as Gen 4 but Nest (41 - level) / 10, Timer 1 + turns * 1229 / 4096
  (at most 4), Quick 5.

The species' catch rate (and its types and base speed in Gen 4 / 5) is read in the ROM's base stats; the prices in
its item data (Gen 3: data/gen3/items.json, extracted from the ROM). What the reader cannot tell is said in the
row ("condition non lue : compte ×1"): see `facts3`, `facts4`, `facts5` for what is read where.

`choose` is `catch`'s choice: without a name the best value (`pick`: never the Master Ball, which is kept for
legendaries: `hard`); with a name that ball (`find`), the Master Ball on an ordinary Pokémon only with `--force`.

The battle's bag on the touch screen (Gen 4 / 5), `bag_screen`: its list of balls in the order shown and the page
shown, read in memory (`catch` turns the pages to the ball's and touches its place).
"""
import math
import struct
import unicodedata
from typing import NamedTuple

import numpy as np

import games

# item number -> the kind of ball (the same numbers from Gen 3 to Gen 5; 13..16 from Gen 4, 492..500 from HG/SS)
KEYS = {1: "master", 2: "ultra", 3: "great", 4: "poke", 5: "safari", 6: "net", 7: "dive", 8: "nest", 9: "repeat",
        10: "timer", 11: "luxury", 12: "premier", 13: "dusk", 14: "heal", 15: "quick", 16: "cherish",
        492: "fast", 493: "level", 494: "lure", 495: "heavy", 496: "love", 497: "friend", 498: "moon", 499: "sport",
        500: "park", 576: "dream"}
# the words a ball answers to in `catch <ball>`, English and French (the game's own name too)
WORDS = {"master": "master", "ultra": "ultra hyper", "great": "great super", "poke": "poke", "safari": "safari",
         "net": "net filet", "dive": "dive scuba", "nest": "nest faiblo", "repeat": "repeat bis", "timer": "timer chrono",
         "luxury": "luxury luxe", "premier": "premier honor", "dusk": "dusk sombre", "heal": "heal soin",
         "quick": "quick rapide", "cherish": "cherish memoire", "fast": "fast speed", "level": "level niveau",
         "lure": "lure appat", "heavy": "heavy masse", "love": "love", "friend": "friend copain", "moon": "moon lune",
         "sport": "sport compet", "park": "park parc", "dream": "dream reve"}
# the Moon Ball's species (HeartGold / SoulSilver's sMoonBallPokemon: the Moon Stone families, babies included)
MOON_STONE = (29, 30, 31, 32, 33, 34, 173, 35, 36, 174, 39, 40, 300, 301)
# HeartGold / SoulSilver: these multiply the species' catch rate (capped at 255), not the ball's factor
APRICORN = ("fast", "level", "lure", "love", "moon")
CLOSE = 0.05     # balls this near the best chance (and at least 4/5 of it) count as good as it: the cheapest goes
UNREAD = " : condition non lue, compte ×1"


def norm(s):
    s = unicodedata.normalize("NFD", str(s).lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return "".join(c for c in s.replace("balls", "").replace("ball", "") if c.isalnum())


def times(m):
    return "×" + f"{m:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def percent(p):
    return "100 %" if p >= 0.995 else "<1 %" if p < 0.005 else f"{round(p * 100)} %"


# --- the game's formulas ------------------------------------------------------------------------------------
def asleep(status):
    return "SLP" in status or "FRZ" in status


# Gen 3 / 4 shake check, pret pokeemerald Cmd_handleballthrow / pokeplatinum BattleScript_CalcCatchShakes:
#   odds = 0xFFFF0 / sqrt(sqrt(0xFF0000 / a)), each of the four shakes passed when a random u16 is under odds
SHAKE_NUM = 0xFFFF0      # 1048560
SHAKE_DEN = 0xFF0000     # 16711680
SURE_CATCH_34 = 254      # a above it: caught without shakes
# Gen 5 critical capture: its factor by the number of species caught (above each threshold; Bulbapedia)
CRIT_STEPS = ((600, 2.5), (450, 2), (300, 1.5), (150, 1), (30, 0.5))


def chance34(rate, tenths, hp, top, status):
    """Gen 3 / 4: the chance of one throw (rate: the species', tenths: the ball's multiplier * 10)."""
    a = (rate * tenths // 10) * (3 * top - 2 * hp) // (3 * top)
    a = a * 2 if asleep(status) else a * 15 // 10 if status else a
    if a > SURE_CATCH_34:
        return 1.0
    if a <= 0:
        return 0.0
    b = SHAKE_NUM // max(1, math.isqrt(math.isqrt(SHAKE_DEN // a)))
    return min(1.0, b / 65536) ** 4


def chance5(rate, mult, hp, top, status, caught):
    """Gen 5: the chance of one throw, the critical capture counted (caught: species in the Pokédex, None: no
    critical capture counted)."""
    x = (3 * top - 2 * hp) * rate * mult / (3 * top) * (2.5 if asleep(status) else 1.5 if status else 1)
    if x >= 255:
        return 1.0
    if x <= 0:
        return 0.0
    p = min(1.0, int(65536 / (255 / x) ** 0.25) / 65536)
    n = caught or 0
    step = next((k for above, k in CRIT_STEPS if n > above), 0)
    crit = min(255, x) * step / 6 / 256
    return crit * p + (1 - crit) * p ** 3


# --- each ball's multiplier ----------------------------------------------------------------------------------
# The rules as constants (pret pokeemerald / pokeplatinum / pokeheartgold; Gen 5 from Bulbapedia, no decomp).
PLAIN = {"ultra": 2, "great": 1.5, "safari": 1.5, "sport": 1.5}   # a fixed factor, nothing to check
NET, NET_TYPES = 3, {"WATER", "BUG"}
DIVE = 3.5
NEST_TOP = {5: 41}              # Nest: (TOP - level) / 10, at least 1; TOP 40 in Gen 3 / 4
REPEAT = 3
TIMER_MAX = 4
TIMER_STEP_GEN5 = 1229 / 4096   # +0.3 a turn (a 4.12 fixed-point step); Gen 3 / 4: (turns + 10) / 10
DUSK = 3.5
QUICK = {5: 5}                  # first turn only; 4 in Gen 4
FAST, FAST_SPEED = 4, 100       # base Speed at least 100
LURE = 3
LOVE = 8
MOON = 4
# Heavy Ball (HG/SS): added to the species' rate by weight, in hectograms (204.8 / 307.2 / 409.6 kg)
HEAVY_STEPS = ((2048, -20), (3072, 20), (4096, 30))
HEAVY_MAX = 40


class Bonus(NamedTuple):
    mult: float          # the ball's multiplier now
    why: str             # what it comes from, or what it needs (French; "" for a plain ball)
    rate_add: int = 0    # added to the species' catch rate (the Heavy Ball)


# What the rows say (French, the agents' language), kept apart from the rules that pick them.
SAYS = {
    "net": "type Eau / Insecte",
    "net_no": "×3 sur les types Eau et Insecte",
    "dive_under": "sous l'eau",
    "dive_under_no": "×3,5 sous l'eau seulement (Plongée)",
    "dive_water": "rencontre sur l'eau",
    "dive_water_no": "×3,5 en Surf ou à la pêche",
    "nest": "niveau {level}",
    "nest_no": "plus forte sous le niveau 30",
    "repeat": "espèce déjà capturée",
    "repeat_no": "×3 sur une espèce déjà capturée",
    "timer_unread": "monte à chaque tour jusqu'à ×4 : tours non lus, compte ×1",
    "timer": "tour {turn} : +0,{step} par tour, max ×4",
    "dusk_no": "×3,5 la nuit ou en grotte",
    "quick_unread": "{mult} au premier tour : tours non lus, compte ×1",
    "quick": "premier tour",
    "quick_no": "{mult} au premier tour seulement",
    "fast": "vitesse de base ≥ 100",
    "fast_no": "×4 si la vitesse de base atteint 100",
    "level_unread": "×2 à ×8 si ton Pokémon a un niveau plus haut",
    "level": "ton niveau {mine} contre {level}",
    "level_no": "×2 si ton niveau ({mine}) dépasse le sien, ×4 son double, ×8 son quadruple",
    "lure": "à la pêche",
    "lure_no": "×3 à la pêche",
    "heavy_unread": "taux +20 à +40 sur les Pokémon de plus de 204,8 kg, −20 sur les autres : poids non lu",
    "heavy": "taux de capture {sign}{add} : {kg} kg (bonne à partir de 204,8 kg)",
    "love": "même espèce que ton Pokémon, sexe opposé",
    "love_no": "×8 sur l'espèce de ton Pokémon, de l'autre sexe",
    "moon": "famille de la Pierre Lune",
    "moon_no": "×4 sur les familles de Nidoran, Mélofée, Rondoudou et Skitty",
    "park": "Parc des Amis seulement",
}


def say(key, **values):
    return SAYS[key].format(**values)


def unread(value):
    """The note's end when the condition was not read (None)."""
    return UNREAD if value is None else ""


def net_ball(f):
    types = f["foe"]["types"]
    if NET_TYPES & set(types):
        return Bonus(NET, say("net"))
    return Bonus(1, say("net_no") + ("" if types else UNREAD))


def dive_ball(f):
    if f["gen"] == 3:   # (Gen 3: an underwater map; Gen 4 / 5: the battle's ground is water)
        return Bonus(DIVE, say("dive_under")) if f.get("underwater") else Bonus(1, say("dive_under_no"))
    if f.get("water"):
        return Bonus(DIVE, say("dive_water"))
    return Bonus(1, say("dive_water_no") + unread(f.get("water")))


def nest_ball(f):
    level = f["foe"]["level"]
    m = max(10, NEST_TOP.get(f["gen"], 40) - level) / 10
    return Bonus(m, say("nest", level=level)) if m > 1 else Bonus(1, say("nest_no"))


def repeat_ball(f):
    if f.get("owned"):
        return Bonus(REPEAT, say("repeat"))
    return Bonus(1, say("repeat_no") + unread(f.get("owned")))


def timer_ball(f):
    turns = f.get("turns")
    if turns is None:
        return Bonus(1, say("timer_unread"))
    if f["gen"] == 5:
        m = min(float(TIMER_MAX), 1 + turns * TIMER_STEP_GEN5)
    else:
        m = min(TIMER_MAX * 10, 10 + turns) / 10
    return Bonus(m, say("timer", turn=turns + 1, step=3 if f["gen"] == 5 else 1))


def dusk_ball(f):
    dark = f.get("dark")   # (why it is dark, in words; "" not dark, None not read)
    if dark:
        return Bonus(DUSK, dark)
    return Bonus(1, say("dusk_no") + unread(dark))


def quick_ball(f):
    m, turns = QUICK.get(f["gen"], 4), f.get("turns")
    if turns is None:
        return Bonus(1, say("quick_unread", mult=times(m)))
    return Bonus(m, say("quick")) if turns == 0 else Bonus(1, say("quick_no", mult=times(m)))


def fast_ball(f):
    if f.get("speed") is None:
        return Bonus(1, say("fast_no") + UNREAD)
    return Bonus(FAST, say("fast")) if f["speed"] >= FAST_SPEED else Bonus(1, say("fast_no"))


def level_ball(f):
    level, mine = f["foe"]["level"], (f.get("mine") or {}).get("level")
    if not mine:
        return Bonus(1, say("level_unread") + UNREAD)
    m = 8 if mine // 4 > level else 4 if mine // 2 > level else 2 if mine > level else 1
    if m > 1:
        return Bonus(m, say("level", mine=mine, level=level))
    return Bonus(1, say("level_no", mine=mine))


def lure_ball(f):
    if f.get("fishing"):
        return Bonus(LURE, say("lure"))
    return Bonus(1, say("lure_no") + unread(f.get("fishing")))


def heavy_ball(f):
    w = f.get("weight")
    if w is None:
        return Bonus(1, say("heavy_unread"))
    add = next((a for below, a in HEAVY_STEPS if w < below), HEAVY_MAX)
    kg = f"{w / 10:.1f}".replace(".", ",")
    return Bonus(1, say("heavy", sign="+" if add > 0 else "−", add=abs(add), kg=kg), add)


def love_ball(f):
    foe, mine = f["foe"], f.get("mine") or {}
    if mine.get("gender") is None or foe.get("gender") is None:
        return Bonus(1, say("love_no") + UNREAD)
    if mine.get("dex") == foe["dex"] and {mine["gender"], foe["gender"]} == {0, 1}:
        return Bonus(LOVE, say("love"))
    return Bonus(1, say("love_no"))


def moon_ball(f):
    return Bonus(MOON, say("moon")) if f["foe"]["dex"] in MOON_STONE else Bonus(1, say("moon_no"))


BALL_RULES = {"net": net_ball, "dive": dive_ball, "nest": nest_ball, "repeat": repeat_ball, "timer": timer_ball,
              "dusk": dusk_ball, "quick": quick_ball, "fast": fast_ball, "level": level_ball, "lure": lure_ball,
              "heavy": heavy_ball, "love": love_ball, "moon": moon_ball,
              "park": lambda f: Bonus(1, say("park"))}


def bonus(key, f):
    """The ball `key`'s Bonus against the wild Pokémon of the facts `f` (see `facts`). Poké, Luxury, Premier, Heal,
    Cherish, Friend and Dream Balls: ×1, nothing to say."""
    if key in PLAIN:
        return Bonus(PLAIN[key], "")
    rule = BALL_RULES.get(key)
    return rule(f) if rule else Bonus(1, "")


def rows(f):
    """One row per ball of the facts `f` (see `facts`), in the bag's order."""
    foe, out = f["foe"], []
    for item, name, qty in f["balls"]:
        key = KEYS.get(item)
        if key is None:
            continue
        row = {"id": item, "key": key, "name": name, "qty": qty, "price": f["prices"].get(item, 0)}
        if key == "master":
            row.update(mult=255, note="capture sûre", chance=1.0)
        elif f.get("safari"):   # (the Safari Zone: its own ball, the rate the battle's catch factor gives)
            sure = f["safari"].get("sure")
            row.update(mult=1 if sure else 1.5, note="",
                       chance=1.0 if sure else chance(f, 1.5) if f.get("rate") else None)
        else:
            b = bonus(key, f)
            row.update(mult=b.mult, note=b.why, chance=chance(f, b.mult, b.rate_add, key=key))
        out.append(row)
    return out


def chance(f, mult, add=0, hp=None, status=None, key=None):
    foe = f["foe"]
    hp = foe["hp"] if hp is None else hp
    if status is None:
        status = "" if f.get("status_off") else foe["status"]   # (Ruby / Sapphire: no bonus when badly poisoned)
    rate = f["rate"] + add
    if key in APRICORN and f["gen"] == 4:   # (HG/SS: the species' rate multiplied, the ball's factor 1)
        rate, mult = rate * mult, 1
    rate = 255 if rate > 255 else 1 if rate < 0 else rate   # (HG/SS's clamp: a Heavy Ball's 0 stays 0)
    if f["gen"] == 5:
        return chance5(rate, mult, hp, foe["max_hp"], status, f.get("caught"))
    return chance34(rate, round(mult * 10), hp, foe["max_hp"], status)


def pick(rws, rare=False):
    """The ball `catch` throws by itself: the best chance; among the balls within a few points of it, the cheapest
    (one that cannot be bought counts as dear), then the one owned in the greatest number. A shiny (`rare`): the best
    chance whatever it costs (the cheaper one only between equal chances). Never the Master Ball."""
    rws = [r for r in rws if r["key"] != "master" and (r["key"] != "park" or len(rws) == 1)]   # (Pal Park's own)
    if not rws:
        return None
    if len(rws) == 1:   # (the Safari Zone's single row, its chance maybe not read)
        return rws[0]
    if rare:
        return max(rws, key=lambda r: (r["chance"], -(r["price"] or 10 ** 6), r["qty"]))
    best = max(r["chance"] for r in rws)
    near = [r for r in rws if r["chance"] >= best - CLOSE and r["chance"] >= best * 0.8]
    return min(near, key=lambda r: (r["price"] or 10 ** 6, -r["chance"], -r["qty"]))


def find(rws, text):
    """The row a name asks for (English or French, a part of it is enough); None when none or several match."""
    q = norm(text)
    if not q:
        return None
    words = {r["id"]: WORDS.get(r["key"], "").split() + [norm(r["name"])] for r in rws}
    for test in (lambda w: w == q, lambda w: w.startswith(q), lambda w: q in w):
        hits = [r for r in rws if any(test(w) for w in words[r["id"]])]
        if len(hits) == 1:
            return hits[0]
        if hits:
            return None
    return None


def label(row):
    """A row as the BALLS block and `catch`'s answers write it: "×2, 55 %"."""
    if row["key"] == "master":
        return "capture sûre"
    if row["chance"] is None:
        return f"{times(row['mult'])}, chance non lue"
    return f"{times(row['mult'])}{', ' + row['note'] if row['note'] and row['mult'] > 1 else ''}, {percent(row['chance'])}"


def lines(f, rws, picked):
    """The BALLS block of `state` (French): a title, one line per ball, what weakening would bring."""
    foe = f["foe"]
    if f.get("safari"):
        return safari_lines(f, rws)
    out = [f"BALLS ({'Concours de Capture : seules ses Balls Compét. se lancent, par BALL ; ' if f.get('contest') else ''}"
           f"chance de capture par lancer sur {foe['species']}, {foe['hp']}/{foe['max_hp']} PV"
           f"{' ' + foe['status'] if foe['status'] else ''} ; `catch` seul lance celle marquée ←, `catch <nom>` une autre) :"]
    for r in rws:
        if r["key"] == "master":
            out.append(f"  {r['name']} x{r['qty']} : capture sûre, réservée aux légendaires et aux Pokémon uniques"
                       + (" (`catch master` ; jamais lancée par `catch` seul)" if hard(f) else
                          " : pas pour celui-ci (jamais lancée par `catch` seul)"))
            continue
        out.append(f"  {r['name']} x{r['qty']} : {times(r['mult'])}{' (' + r['note'] + ')' if r['note'] else ''}, "
                   f"{percent(r['chance'])}{' ←' if picked and r['id'] == picked['id'] else ''}")
    if picked and picked["chance"] < 0.995:
        b = bonus(picked["key"], f)
        m, add, k = b.mult, b.rate_add, picked["key"]
        gains = []
        if foe["hp"] > 1:
            gains.append(f"à 1 PV : {percent(chance(f, m, add, hp=1, key=k))}")
        if not foe["status"] and not f.get("status_unread"):
            gains.append(f"endormi ou gelé : {percent(chance(f, m, add, status='SLP', key=k))}")
            gains.append(f"paralysé, empoisonné ou brûlé : {percent(chance(f, m, add, status='PAR', key=k))}")
            if foe["hp"] > 1:
                gains.append(f"à 1 PV et endormi : {percent(chance(f, m, add, hp=1, status='SLP', key=k))}")
        if gains:
            out.append(f"  avec {picked['name']} : " + " ; ".join(gains))
    if f.get("status_unread"):
        out.append("  (l'état de l'adversaire n'est pas lu dans ce jeu : endormi ou gelé ×2,5, paralysé, empoisonné "
                   "ou brûlé ×1,5 en plus)")
    if f.get("status_off"):
        out.append("  (gravement empoisonné : ce jeu-ci ne donne pas de bonus de capture pour cet état)")
    return out


def safari_lines(f, rws):
    """The BALLS block of a Safari Zone / contest battle: its single ball, the chance from the battle's own catch
    factor (or that it is not read)."""
    s, foe, r = f["safari"], f["foe"], rws[0]
    out = [f"BALLS ({s['zone']} : combat à part, sa Ball et son menu à lui ; chance de capture par lancer sur "
           f"{foe['species']}, {foe['hp']}/{foe['max_hp']} PV ; `catch` en lance une) :"]
    if s.get("sure"):
        out.append(f"  {r['name']} x{r['qty']} : capture sûre ici ←")
    elif r["chance"] is None:
        out.append(f"  {r['name']} x{r['qty']} : {times(r['mult'])}, chance non lue (le facteur de capture de ce combat "
                   f"n'est pas lu ici) ←")
    else:
        out.append(f"  {r['name']} x{r['qty']} : {times(r['mult'])} (taux de capture du combat {f['rate']}/255, "
                   f"l'espèce {s['base']}/255), {percent(r['chance'])} ←")
    if s.get("how"):
        out.append(f"  ({s['how']})")
    return out


def window(got):
    """The BALLS block for the window (the server's `peek`): one dict per ball line, in the bag's order: name, qty,
    mult ("×3,5" as the block writes it, "" for the Master Ball), note (its condition, "" when none), chance (0..1,
    None when not read), pick (the ball `catch` alone throws), master (+ allowed: `catch master` throws at once)."""
    f, picked, out = got["facts"], got["pick"], []
    for r in got["rows"]:
        if r["key"] == "master":
            out.append({"name": r["name"], "qty": r["qty"], "mult": "", "chance": 1.0, "pick": False, "master": True,
                        "note": "capture sûre, réservée aux légendaires et aux Pokémon uniques", "allowed": hard(f)})
        else:
            out.append({"name": r["name"], "qty": r["qty"], "mult": times(r["mult"]), "note": r["note"],
                        "chance": None if r["chance"] is None else round(float(r["chance"]), 4),
                        "pick": bool(picked) and r["id"] == picked["id"], "master": False})
    return out


def info(g, st):
    """What `state` and `catch` need in a wild battle: {"facts", "rows", "pick", "lines"}; None outside one, when
    the bag has no ball, when the battle is not read yet, and in a wild double battle while both opponents stand
    (the game refuses a ball then; once one is down, the other is the target)."""
    foes = st.get("enemies") or ([st["enemy"]] if st.get("enemy") else [])
    up = [k for k, e in enumerate(foes) if e.get("hp")]
    if st.get("battle") != 1 or len(up) != 1:
        return None
    if up[0]:   # (the second opponent is the one left: the opponent's second place in the battle)
        st = {**st, "enemy": foes[up[0]], "foe_place": 3}
    f = facts(g, st)
    if not f or not f["balls"] or not (f.get("rate") or f.get("safari")):
        return None
    rws = rows(f)
    if not rws:
        return None
    picked = pick(rws, rare=bool(st["enemy"].get("shiny")))
    return {"facts": f, "rows": rws, "pick": picked, "lines": lines(f, rws, picked)}


def listing(rws):
    """The balls owned, for `catch`'s answers."""
    return ", ".join(f"{r['name']} x{r['qty']} ({label(r)})" for r in rws)


# the Master Ball goes by itself (`catch master`) on these only: legendary and mythical species, and whatever has a
# catch rate of 5 or less (Beldum, the roaming and the static legendaries); anything else wants `catch master --force`
LEGENDS = {144, 145, 146, 150, 151, 243, 244, 245, 249, 250, 251, *range(377, 387), *range(480, 495), *range(638, 650)}
HARD_RATE = 5


def hard(f):
    return f["foe"]["dex"] in LEGENDS or (f.get("base") or f["rate"] or 0) <= HARD_RATE


def choose(g, st, text):
    """(row to throw, the whole info, None) or (None, info or None, why not: `catch`'s answer in French).
    Without a name: the best value, never the Master Ball. `master`: thrown at once on a legendary or a species
    nearly impossible to catch (`hard`), else only with `--force` (the answer says so and throws nothing)."""
    words = str(text or "").split()
    force = any(w.lower() in ("--force", "-f", "force") for w in words)
    text = " ".join(w for w in words if w.lower() not in ("--force", "-f", "force"))
    try:
        got = info(g, st)
    except Exception:  # noqa: BLE001  (memory being rewritten)
        got = None
    if not got:
        if text or force:
            return None, None, ("catch: les Balls du sac ne sont pas lues pour l'instant (combat pas commencé, ou autre "
                                "écran) : relance, ou passe par le SAC")
        if has_master(g, st):
            # (nothing known about the balls: the caller would throw the first of the pocket, maybe this one)
            return None, None, ("catch: les chances de capture ne sont pas lues ici et le sac contient une Master Ball, "
                                "qui pourrait partir à la place d'une autre : rien n'a été lancé. Lance la Ball voulue "
                                "par le SAC, à la main (press / touch), en regardant l'image")
        return None, None, None   # (nothing known about the balls: the caller throws the first one as before)
    if text:
        row = find(got["rows"], text)
        if not row:
            return None, got, f"catch: pas de Ball « {text} » dans le sac (ou plusieurs) ; tu as : {listing(got['rows'])}"
        if row["key"] == "master" and not force and not hard(got["facts"]):
            other = got["pick"]
            return None, got, (
                f"catch: Master Ball réservée aux légendaires et aux Pokémon uniques ou presque impossibles à capturer : "
                f"{got['facts']['foe']['species']} n'en est pas un (taux de capture {got['facts']['rate']}/255"
                + (f" ; {other['name']} donne déjà {percent(other['chance'])} par lancer"
                   + ("" if other["chance"] >= 0.995 else ", et plus une fois affaibli ou endormi") if other else "")
                + ") ; rien n'a été lancé. Pour la lancer quand même : `catch master --force`")
        return row, got, None
    if not got["pick"]:
        return None, got, ("catch: il ne reste que la Master Ball dans le sac : rien n'a été lancé. Elle se garde pour "
                           "un légendaire ou un Pokémon unique ; `catch master` la lance (sur un Pokémon ordinaire : "
                           "`catch master --force`). Rachète des Balls à la boutique")
    return got["pick"], got, None


def has_master(g, st):
    """Whether the bag holds a Master Ball, by whatever is read (the DS bag in memory, else the state's `bag`
    names): asked when the balls' chances are not known, before a throw that would take the first ball."""
    if 1 in owned(g):
        return True
    try:
        return any("MASTER" in str(item[0]).upper() for item in st.get("bag") or [])
    except (TypeError, IndexError, KeyError):
        return False


def owned(g):
    """{item number: quantity} of the balls of the bag the game uses now (Gen 4: the battle's own copy)."""
    try:
        return owned_at(g.r)
    except Exception:  # noqa: BLE001
        return {}


def thrown(g, before, row):
    """What `catch` says it threw (Gen 4 / 5), from the bag before and after: "<ball> lancée (×2, 55 %)" for the
    ball asked for, or the one that really left the bag when another did."""
    after = owned(g)
    gone = [i for i, q in before.items() if after.get(i, 0) == q - 1]
    if row and (not gone or row["id"] in gone):
        return f"{row['name']} lancée ({label(row)})"
    if gone:
        name = g.r.name_of("items", gone[0])
        return f"{name} lancée" + (f" (et non {row['name']} : le sac du combat a montré une autre Ball)" if row else "")
    return "Ball lancée"


# --- what the readers know ----------------------------------------------------------------------------------
def facts(g, st):
    r = g.r
    f = facts3(g, st) if g.gen == 3 else facts4(g, st) if hasattr(r, "battle_at") else facts5(g, st)
    if f:
        f["gen"] = g.gen
        foe = st["enemy"]
        f["foe"] = {**{k: foe.get(k) for k in ("species", "dex", "level", "hp", "max_hp")},
                    "status": foe.get("status") or "", "types": f.pop("types", None) or foe.get("types") or [],
                    "gender": f.pop("foe_gender", None)}
        if not f["foe"]["max_hp"]:
            return None
        if f.get("owned") is None and foe.get("owned") is not None:
            f["owned"] = foe["owned"]
    return f


SIGN3 = bytes([45, 49, 49, 45, 65, 65, 12, 3, 45, 64])   # Bulbasaur's base stats (28 bytes a species, catch rate +8)


def facts3(g, st):
    """Gen 3: the Poké Balls pocket (its order is the bag's), the species' catch rate in the ROM's base stats (found
    by Bulbasaur's: the French ROMs have no symbol for it), the turns (gBattleResults.battleTurnCounter +0x13), the
    map's type (gMapHeader.mapType +0x17: 5 underwater)."""
    r = g.r
    lay = r.lay
    off, slots = lay["pockets"][2]
    key = r.bus.u32(r.sb2() + lay["key"]) & 0xFFFF if lay["key"] is not None else 0
    raw = r.bus.bytes(r.sb1() + off, 4 * slots)
    balls = []
    for i in range(slots):
        item, qty = raw[4 * i] | raw[4 * i + 1] << 8, (raw[4 * i + 2] | raw[4 * i + 3] << 8) ^ key
        if 0 < item < len(r.items) and qty:
            balls.append((item, r.local(r.items[item]), qty))
    species = r.bus.u16(r.s("gBattleMons") + 0x58)
    dex = st["enemy"].get("dex")
    if not (0 < species < len(r.species) and r.species[species].get("national_dex_number") == dex):
        species = next((i for i, e in enumerate(r.species) if i and e.get("national_dex_number") == dex), 0)
    if not species:
        return None
    if not hasattr(r, "_base_stats"):
        rom = r.rom_bytes()
        at = rom.find(SIGN3)
        r._base_stats = at - 28 if at >= 28 else None
    rate = (r.rom_bytes()[r._base_stats + 28 * species + 8] if r._base_stats is not None
            else r.species[species].get("catch_rate") or 0)
    if r.bus.u32(r.s("gBattleTypeFlags")) & 0x80:   # (the Safari Zone: its own balls, menu and catch factor)
        return safari3(r, rate, dex)
    # Ruby / Sapphire: the 1.5 of a badly poisoned Pokémon is left out of their check (status1 +0x4C, bit 7)
    toxic = bool(lay.get("static")) and r.bus.u32(r.s("gBattleMons") + 0x58 + 0x4C) & 0xF8 == 0x80
    return {"balls": balls, "rate": rate, "status_off": toxic, "turns": r.bus.u8(r.s("gBattleResults") + 0x13),
            "underwater": r.bus.u8(r.s("gMapHeader") + 0x17) == 5, "owned": r.owned(dex or 0),
            "prices": {i: r.items[i].get("price", 0) for i, _, _ in balls}}


# Gen 3's Safari Zone: gNumSafariBalls; the battle's catch factor gBattleStruct->safariCatchFactor (+0x7C, Emerald and
# FRLG), Ruby / Sapphire's battle structure being fixed in EWRAM: 0x02016089 (the escape factor the byte before)
SAFARI_FACTOR3, SAFARI_FACTOR_RS = 0x7C, 0x02016089


def safari3(r, base, dex):
    left = r.bus.u8(r.s("gNumSafariBalls"))
    at = SAFARI_FACTOR_RS if r.lay.get("static") else r.bus.u32(r.s("gBattleStruct")) + SAFARI_FACTOR3
    factor = r.bus.u8(at)
    frlg = r.lay.get("badge1") == 0x820
    how = ("l'APPÂT baisse ce taux, le CAILLOU le monte (et la fuite avec)" if frlg else
           "POKéBLOC et APPROCHER changent ce taux et la fuite")
    return {"balls": [(5, r.local(r.items[5]), left)] if left else [], "base": base,
            "rate": factor * 1275 // 100 if 0 < factor <= 20 else None, "owned": r.owned(dex or 0), "prices": {5: 0},
            "safari": {"zone": "Zone Safari", "base": base, "how": how + " ; pas d'attaque : ses PV ne baissent pas"}}


# Gen 4 / 5: the ROM's base stats, one file per species: HP, attack, defence, speed, special attack, special
# defence, two types, the catch rate (+8)
PERSONAL = ("poketool/personal/pl_personal.narc", "poketool/personal/personal.narc",
            "poketool/personal_pearl/personal.narc", "a/0/0/2", "a/0/1/6")
TYPES4 = ("NORMAL", "FIGHTING", "FLYING", "POISON", "GROUND", "ROCK", "BUG", "GHOST", "STEEL", "???", "FIRE", "WATER",
          "GRASS", "ELECTRIC", "PSYCHIC", "ICE", "DRAGON", "DARK")
TYPES5 = TYPES4[:9] + TYPES4[10:]
_personal = {}


def personal(name):
    """[(catch rate, base speed, type 1, type 2)] by species number, from the game's ROM; [] when not found."""
    if name not in _personal:
        _personal[name] = _read_personal(name)
    return _personal[name]


def _read_personal(name):
    """personal's table, read from the game's ROM (the first PERSONAL archive that holds it); [] when not found."""
    import rom4
    try:
        rom = rom4.Rom(games.rom_path(name))
        for path in PERSONAL:
            data = rom.file(path)
            files = rom4.narc(data) if data else []
            if len(files) > 1 and bytes(files[1][:6]) == SIGN3[:6]:
                return [(f[8], f[3], f[6], f[7]) if len(f) >= 9 else (0, 0, 0, 0) for f in files]
    except (OSError, ValueError, struct.error, IndexError):
        return []
    return []


_prices5 = {}


def prices5(name):
    """Gen 5: the items' prices (the ROM's item data a/0/2/4, one file per item, its price / 10 the first u16)."""
    if name not in _prices5:
        import rom4
        try:
            data = rom4.Rom(games.rom_path(name)).file("a/0/2/4")
            _prices5[name] = [10 * struct.unpack_from("<H", f, 0)[0] if len(f) >= 2 else 0 for f in rom4.narc(data)]
        except (OSError, ValueError, struct.error, IndexError, TypeError):
            _prices5[name] = []
    return _prices5[name]


# Gen 4 (pret/pokeplatinum, the same on the French Platinum and HeartGold): BattleContext: totalTurns +0x150,
# battleMons +0x2D40 (the reader's battle_at); BattleSystem: battleCtx +0x30, maxBattlers +0x44, bag +0x58 (the
# battle's own copy of the bag: the save's is only brought up to date when the battle ends), terrain +0x2400
# (5 cave, 7 water), time +0x2410 (3 night, 4 late night); BattleMon: weight +0x20 (tenths of a kg), gender +0x7E
# (low 4 bits: 0 male, 1 female, 2 none)
CTX_MONS, CTX_TURNS, BS_CTX, BS_MAX, BS_BAG, BS_TERRAIN, BS_TIME = 0x2D40, 0x150, 0x30, 0x44, 0x58, 0x2400, 0x2410
# Gen 4's own battles: BattleSystem battleType +0x2C (Safari 0x20, Pal Park 0x200, HG/SS's Bug-Catching Contest
# 0x1000), safariBalls +0x2414 (the Safari / Sport / Park Balls left; Diamond / Pearl 4 earlier); BattleContext
# safariCatchStage +0x311C (0..12, 6 at the start; the same in Diamond, Platinum and HeartGold: found by its change
# with bait / mud), the stages' fractions (pokeplatinum sSafariCatchRate, pokeheartgold sSafariCatchRateStages)
BS_TYPE, BS_SAFARI_BALLS, CTX_SAFARI_STAGE = 0x2C, 0x2414, 0x311C
SAFARI_STAGES = ((10, 40), (10, 35), (10, 30), (10, 25), (10, 20), (10, 15), (10, 10), (15, 10), (20, 10), (25, 10),
                 (30, 10), (35, 10), (40, 10))


def kind4(r):
    """Gen 4: ("safari" / "contest" / "park" / None, the BattleSystem) of the battle in progress."""
    bs = battle_system4(r)
    if not bs:
        return None, None
    t = r.u32(bs + BS_TYPE)
    if t & 0x20:
        return "safari", bs
    if t & 0x1000 and r.family == "hgss":
        return "contest", bs
    if t & 0x200:
        return "park", bs
    return None, bs


def battle_system4(r):
    """Address of the BattleSystem (the one structure that points to the battle's context), None."""
    from ram4 import RAM0
    if r.battle_at is None:
        return None
    ctx = RAM0 + r.battle_at - CTX_MONS
    bs = getattr(r, "_bs", None)
    if bs and r.u32(bs + BS_CTX) == ctx and r.u32(bs + BS_MAX) in (2, 4):
        return bs
    w = np.frombuffer(r.ram().tobytes(), "<u4")
    for i in np.flatnonzero(w == ctx).tolist():
        bs = RAM0 + 4 * i - BS_CTX
        if r.u32(bs + BS_MAX) in (2, 4) and r.is_ptr(r.u32(bs + BS_BAG)):
            r._bs = bs
            return bs
    return None


# the battle bag's « Dernier objet utilisé » bar (pokeplatinum BattleSystem bagCursor +0x5C, just after the bag;
# BagCursor: the field's part, scroll[8] index[8] pocket u16 and padding, 0x14 bytes, then the battle's: scroll[5]
# index[5], lastUsedItem u16 +0x1E, lastUsedCategory u16 +0x20 (0 HP / PP, 1 status, 2 balls, 3 battle items),
# currPocket +0x22). Found on the French Platinum (an Hyper Ball, then a Potion); the same layout taken for the
# other Gen 4 games, checked by the item being in the battle's bag. A touch on the bar opens the item's page, its
# USE button at the same place.
BS_CURSOR, CUR_LAST, CUR_LAST_POCKET = 0x5C, 0x1E, 0x20
LAST_ITEM = (104, 172)


def last_item4(r):
    """Gen 4, in a battle: the item number the battle bag's last-used bar holds (still in the battle's bag), None
    when there is none or it is not read."""
    from ds_layouts import POCKETS4
    from ram4 import RAM0
    try:
        bs = battle_system4(r)
        cur = r.u32(bs + BS_CURSOR) if bs else 0
        if not r.is_ptr(cur):
            return None
        mem = r.ram()
        item, pocket = (int(v) for v in mem[cur - RAM0 + CUR_LAST:cur - RAM0 + CUR_LAST + 4].view("<u2"))
        if not 0 < item < 600 or pocket > 3:
            return None
        bag = r.u32(bs + BS_BAG)
        slots = sum(size for _, size in POCKETS4["hgss" if r.family == "hgss" else "dpt"])
        v = mem[bag - RAM0:bag - RAM0 + 4 * slots].view("<u2").reshape(-1, 2)
        return item if any(int(i) == item and 0 < int(q) < 1000 for i, q in v) else None
    except Exception:  # noqa: BLE001  (memory being rewritten, no battle)
        return None


# Gen 5: the same bar, its item in the heap block tagged "myitem_savedata.c" (the bag's cursor, allocated for the
# whole game: "DU" at the tag - 0x14, the data at the tag + 0x18): lastUsedItem u16 data +0x28, its battle pocket
# +0x2A (0 HP / PP, 1 status, 2 balls, 3 battle items), the index in that pocket +0x20. Found on English White
# (an Oran Berry, then Fresh Water; the item written there shows on the bar); Black 2 assumed the same, untested.
CURSOR_TAG5 = b"myitem_savedata.c\0"
CUR5_LAST = 0x18 + 0x28   # (from the tag)


def last_item5(r):
    """Gen 5: the item number of the battle bag's last-used bar (still in the bag), None when there is none or it is
    not read. The block's place is kept; the memory is looked through again when it moved."""
    tag = CURSOR_TAG5
    try:
        mem = r.ram()
        at = getattr(r, "_cursor5", None)
        if at is None or mem[at:at + len(tag)].tobytes() != tag:
            raw = mem.tobytes()
            at = raw.find(tag)
            while at >= 0 and raw[at - 0x14:at - 0x12] != b"DU":
                at = raw.find(tag, at + 1)
            if at < 0:
                return None
            r._cursor5 = at
        item, pocket = (int(v) for v in mem[at + CUR5_LAST:at + CUR5_LAST + 4].view("<u2"))
        if not 0 < item < 700 or pocket > 3:
            return None
        bag = r.save_at() + r.save5.offset("bag")
        for _, off, slots in r.POCKETS:
            v = mem[bag + off:bag + off + 4 * slots].view("<u2").reshape(-1, 2)
            if any(int(i) == item and 0 < int(q) < 1000 for i, q in v):
                return item
        return None
    except Exception:  # noqa: BLE001  (memory being rewritten, no team yet)
        return None


def last_item(r):
    """The battle bag's last-used item (Gen 4 / 5), None."""
    return last_item4(r) if hasattr(r, "battle_at") else last_item5(r)


def last_note(r):
    """`state`'s battle line about the last-used bar ("" when there is none)."""
    item = last_item(r)
    return (f" ; dernier objet utilisé : {r.name_of('items', item)} (pour le reprendre : SAC touch 40 170, la barre "
            "du bas touch 104 172, puis UTILIS. touch 104 174)") if item else ""


def balls_at4(r):
    """Offset in RAM of the Balls pocket of the bag the battle uses (the save's own when the battle's is not
    found), and its slots."""
    from ram4 import RAM0
    before = 0
    for lab, size in r.POCKETS:
        if lab == "Balls":
            break
        before += 101 if r.family == "hgss" and lab == "CT / CS" else size   # (as ram4's `pockets`)
    slots = 24 if r.family == "hgss" else 15
    bs = battle_system4(r)
    if bs:
        return r.u32(bs + BS_BAG) - RAM0 + 4 * before, slots
    g0 = r.general()
    if g0 is None and r.party_at is not None:
        g0 = r.party_at - r.sv["party"]
    return (g0 + r.sv["bag"] + 4 * before, slots) if g0 is not None else (None, slots)


def facts4(g, st):
    """Gen 4: the balls of the battle's own bag, the species' catch rate and base speed (ROM), the turns, the
    ground (water, cave) and the time of day of the battle, the opponent's weight and sex, the player's Pokémon's
    level, species and sex. Not read: fishing (the Lure Ball), a badly poisoned opponent (read as no status)."""
    from ram4 import RAM0
    r = g.r
    if r.battle_at is None:
        return None
    mem = r.ram()
    at, slots = balls_at4(r)
    if at is None:
        return None
    v = np.frombuffer(mem[at:at + 4 * slots].tobytes(), "<u2").reshape(-1, 2)
    balls = [(int(i), r.name_of("items", int(i)), int(q)) for i, q in v if int(i) in KEYS and 0 < q < 1000]
    foe, mine = r.battle_at + r.BM * st.get("foe_place", 1), r.battle_at
    dex = st["enemy"].get("dex") or 0
    table = personal(g.name)
    base = table[dex] if 0 < dex < len(table) else None
    f = {"balls": balls, "rate": base[0] if base else 0, "speed": base[1] if base else None, "owned": r.owned(dex),
         "base": base[0] if base else 0,
         "prices": {i: r.price(i) for i, _, _ in balls}, "turns": None, "water": None, "dark": None, "fishing": None,
         "weight": int(mem[foe + 0x20:foe + 0x24].view("<i4")[0]) or None, "foe_gender": int(mem[foe + 0x7E]) & 0xF,
         "mine": {"dex": int(mem[mine:mine + 2].view("<u2")[0]), "level": int(mem[mine + r.BM_LEVEL]),
                  "gender": int(mem[mine + 0x7E]) & 0xF}}
    turns = r.u32(RAM0 + r.battle_at - CTX_MONS + CTX_TURNS)
    if turns < 10000:
        f["turns"] = turns
    kind, bs = kind4(r)
    if kind:   # (the battle's own balls: a counter of the battle, not the bag)
        left = r.u32(bs + BS_SAFARI_BALLS - (4 if r.family == "dp" else 0))
        item = {"safari": 5, "contest": 499, "park": 500}[kind]
        label = r.name_of("items", item)
        label = "Parc Ball" if not label[:1].isalpha() or label.startswith("item") else label   # (Platinum: none)
        f["balls"] = [(item, label, left)] if 0 < left < 1000 else []
        f["prices"], f["base"] = {item: 0}, f["rate"]
        if kind == "safari":   # (the rate: the species' times the stage's fraction; Safari Ball ×1.5)
            stage = int(mem[r.battle_at - CTX_MONS + CTX_SAFARI_STAGE])
            num, den = SAFARI_STAGES[stage] if stage < len(SAFARI_STAGES) else (0, 1)
            f["rate"] = f["rate"] * num // den if num else None
            f["safari"] = {"zone": "Zone Safari" if r.family == "hgss" else "Grand Marais", "base": f["base"],
                           "how": (f"cran {stage - 6:+d} sur ±6 : " if num else "") +
                                  "APPÂT et BOUE changent ce taux d'un cran (de ×1/4 à ×4) et la fuite avec ; pas "
                                  "d'attaque ici (`fight` refuse) : ses PV ne baissent pas"}
        elif kind == "park":
            f["safari"] = {"zone": "Parc des Amis", "base": f["base"], "sure": True,
                           "how": "le Parc des Amis capture à chaque lancer ; pas d'attaque ici"}
        else:   # (the contest: FIGHT, then the Sport Ball by BALL; its 1.5 as everywhere)
            f["contest"] = True
        return f
    if bs:
        early = 4 if r.family == "dp" else 0   # (Diamond / Pearl: both 4 bytes earlier, seen on the French Diamond)
        terrain, hour = r.u32(bs + BS_TERRAIN - early), r.u32(bs + BS_TIME - early)
        if terrain < 24 and hour < 5:
            f["water"] = terrain == 7
            f["dark"] = "grotte" if terrain == 5 else "nuit" if hour >= 3 else False
    return f


# The battle's bag on the touch screen, once a pocket is open. Its own structure holds four lists of 36 (item u16,
# quantity u16), one per battle pocket (HP / PP, status, balls, battle items): the balls in the order the pages
# show them, six a page (the game goes through every pocket of the bag: a ball lying in another pocket comes
# after the Balls pocket's). It points to a smaller structure made when BAG is chosen, which holds the page shown:
# - Gen 4 (Platinum, HeartGold): that structure starts with the BattleSystem, then +8 the bag; the page of the
#   balls pocket +0x2E; the bag's structure points to it at its start and its lists start +0x3C;
# - Gen 5 (Black 2): it starts with the bag (the save's own); the page +0x3C; the bag's structure points to it
#   0x270 before its list of balls.
LIST = 0x90


def bag_screen(r):
    """(the balls' item numbers in the order shown, the page shown) with the battle bag's Balls pocket open; None
    when it is not read."""
    from ram4 import RAM0
    try:
        w = np.frombuffer(r.ram().tobytes(), "<u4")
        if hasattr(r, "battle_at"):
            bs = battle_system4(r)
            first, page_at, to_list = bs, 0x2E, 0x3C + 2 * LIST
            bag = r.u32(bs + BS_BAG) if bs else 0
        else:
            first, page_at, to_list = RAM0 + r.party_at - 8 - 0xA00, 0x3C, 0x270
            bag = 0
        if not first:
            return None
        have = set(owned_at(r))
        for i in np.flatnonzero(w == first).tolist():
            small = RAM0 + 4 * i
            if bag and int(w[i + 2]) != bag:
                continue
            found = _bag_list(r, w, i, small, to_list, page_at, have)
            if found:
                return found
    except Exception:  # noqa: BLE001  (memory being rewritten)
        pass
    return None


def _bag_list(r, w, i, small, to_list, page_at, have):
    """bag_screen, the bag's page structure at word i (address `small`): the first list pointing to it (+to_list)
    that shows the balls owned, with the page shown: (item numbers, page); None when none does."""
    for j in np.flatnonzero(w == small).tolist():
        at = 4 * j + to_list
        v = np.frombuffer(r.ram()[at:at + 4 * 36].tobytes(), "<u2").reshape(-1, 2)
        shown = []
        for item, qty in v.tolist():
            if not item:
                break
            shown.append(item)
        page = int(r.ram()[4 * i + page_at])
        if shown and set(shown) == have and page < (len(shown) + 5) // 6:
            return shown, page
    return None


def owned_at(r):
    """{item number: quantity} of the balls of the bag the game uses now (Gen 4: the battle's own copy)."""
    if hasattr(r, "battle_at"):
        at, slots = balls_at4(r)
    else:
        at, slots = (r.party_at - 8 - 0xA00, 310) if r.held(r.party_at) else (None, 0)
    if at is None:
        return {}
    v = np.frombuffer(r.ram()[at:at + 4 * slots].tobytes(), "<u2").reshape(-1, 2)
    return {int(i): int(q) for i, q in v if int(i) in KEYS and 0 < q < 1000}


def facts5(g, st):
    """Gen 5: the balls of the items pocket (no pocket of their own; the save's bag is the one the battle uses), the
    species' catch rate, base speed and types (ROM), the number of species caught (the critical capture)."""
    r = g.r
    if not r.held(r.party_at):
        return None
    mem = r.ram()
    bag = r.party_at - 8 - 0xA00
    v = np.frombuffer(mem[bag:bag + 4 * 310].tobytes(), "<u2").reshape(-1, 2)
    balls = [(int(i), r.name_of("items", int(i)), int(q)) for i, q in v if int(i) in KEYS and 0 < q < 1000]
    dex = st["enemy"].get("dex") or 0
    table = personal(g.name)
    base = table[dex] if 0 < dex < len(table) else None
    price = prices5(g.name)
    types = []
    if base:
        types = [TYPES5[t] for t in dict.fromkeys(base[2:4]) if t < len(TYPES5)]
    # (the turns and the status: the opponent's battle structure, read by ram5's `battle`; the night and the cave
    # of the Dusk Ball: the battle's field situation; the water of the Dive Ball is not found yet)
    sit, dark = situation5(r, (dex, st["enemy"].get("level"), st["enemy"].get("max_hp"))), None
    if sit:
        start, end = NIGHT5[sit["season"]]
        dark = ("grotte" if sit["bg"] == 4 or sit["attr"] == 10 else
                f"nuit, {sit['hour']} h {sit['minute']:02d}" if sit["hour"] >= start or sit["hour"] < end else False)
    return {"balls": balls, "rate": base[0] if base else 0, "speed": base[1] if base else None, "types": types,
            "owned": r.owned(dex), "caught": st.get("dex_owned"),
            "prices": {i: price[i] if i < len(price) else 0 for i, _, _ in balls},
            "turns": st["enemy"].get("turns"), "water": None, "dark": dark,
            "status_unread": "turns" not in st["enemy"]}


# Gen 5: the battle's field situation, twice in RAM during a battle (the setup's and the battle's copy): u32 background
# type, u32 background attribute, u8 weather, u8 season (0 spring .. 3 winter), u16 zone, u8 hour, u8 minute. Seen on
# the French Black 2: Route 19 (1, 5), Grotte Électrolithe (4, 10: the cave); Black's Route 1 (0, 5). Found by the
# zone's number; the record must be there twice (a lone look-alike is something else). Night by season (B/W's own
# hours, serebii's table): spring and autumn 20 h - 5 h, summer 21 h - 4 h, winter 19 h - 7 h.
NIGHT5 = {0: (20, 5), 1: (21, 4), 2: (20, 5), 3: (19, 7)}


def situation5(r, key):
    """Gen 5, in a battle: {"bg", "attr", "weather", "season", "hour", "minute"} of its field situation, None when not
    found; kept for the battle (`key`: the opponent's species, level, max HP)."""
    try:
        zone = int(r.map_id())
    except (TypeError, ValueError):
        return None
    old = getattr(r, "_sit5", None)
    if old and old[0] == (zone, key):
        return old[1]
    raw = r.ram().tobytes()
    pat = struct.pack("<H", zone)
    found, at = None, raw.find(pat, 10)
    while at >= 0 and not found:
        if at % 2 == 0 and at + 4 <= len(raw):
            bg, attr = struct.unpack_from("<II", raw, at - 10)
            rec = raw[at - 10:at + 4]
            if ((bg or attr) and bg < 64 and attr < 64 and raw[at - 2] < 16 and raw[at - 1] < 4 and raw[at + 2] < 24
                    and raw[at + 3] < 60 and raw.find(rec, at + 4) >= 0):
                found = {"bg": bg, "attr": attr, "weather": raw[at - 2], "season": raw[at - 1], "hour": raw[at + 2],
                         "minute": raw[at + 3]}
        at = raw.find(pat, at + 1)
    r._sit5 = ((zone, key), found)
    return found

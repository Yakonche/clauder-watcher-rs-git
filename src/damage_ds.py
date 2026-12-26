"""The most damage a move of the player's Pokémon on the field can do to a foe in the DS games, for the never-caught
guard (server.unowned_guard), as damage.py does for Gen 3: Gen 4 (Diamond, Pearl, Platinum, HeartGold, SoulSilver)
and Gen 5 (Black, White, Black 2, White 2). The readers (ram4 / ram5 `max_damage`) read both battlers from the
battle in RAM and give them here as plain dicts; the moves' power, type and category come from the ROM's own table.

The formula is the games' own (pokeplatinum CalcBaseDamage; Gen 5 the same base, its modifiers in 4096ths):
(2 x level / 5 + 2) x power x attack / defence / 50 + 2, then weather, critical hit, items, random roll, STAB, type.
Upper bound, on purpose: the top roll, a critical hit (x2, Sniper x3; the attacker's lowered attack and the foe's
raised defence ignored, as a critical hit does), every rounding up, the top of variable powers, every hit of a
multi-hit move; Fire / Water x1.5 in sun / rain (the battle's weather, or the foe / my partner knowing Sunny Day /
Rain Dance; both counted when the weather is not found). Abilities and held items that raise damage are read on both
sides; what a battler's status, the foe's choice or a partner could add the same turn is counted as present (Guts,
Facade, Flash Fire...). What lowers damage (screens, burn, Thick Fat, resisting
berries, spread moves) is left out. An immunity (Ghost, Dark, Flying, Levitate) counts only when nothing the
battlers know or hold could lift it (Foresight, Scrappy, Gravity, Roost, Iron Ball...)."""
import math

import damage
import games
import rom4

TYPES4 = ("NORMAL", "FIGHTING", "FLYING", "POISON", "GROUND", "ROCK", "BUG", "GHOST", "STEEL", "???", "FIRE", "WATER",
          "GRASS", "ELECTRIC", "PSYCHIC", "ICE", "DRAGON", "DARK")
TYPES5 = TYPES4[:9] + TYPES4[10:]
REAL = list(TYPES5)   # (a move whose type is not known: the worst of these)

# the moves' table in the ROM, one file per move. Gen 4 (16 bytes): effect u16, category u8 (0 physical, 1 special,
# 2 status), power, type. Gen 5 (36 bytes): type, quality, category (1 physical, 2 special, 0 status), power, ..., the
# hits u8 +7 (most in its high nibble)
MOVE_FILES = {"pt": ("poketool/waza/pl_waza_tbl.narc", "poketool/waza/waza_tbl.narc"),
              "dp": ("poketool/waza/waza_tbl.narc",), "hgss": ("a/0/1/1",), "bw": ("a/0/2/1",)}
_tables = {}


def move_table(name, family):
    """[(power, type, "physical" / "special" / "status", most hits)] by move number, [] when not found."""
    if name not in _tables:
        out = []
        try:
            out = rom_moves(rom4.Rom(games.rom_path(name)), family)
        except (OSError, ValueError, IndexError, KeyError):
            out = []
        _tables[name] = out
    return _tables[name]


def rom_moves(rom, family):
    """move_table's reading of an open ROM: the table from the first of the family's archives that holds it (its
    files of the right size); [] when none does."""
    files = move_files(rom, family)
    if family == "bw":
        return [(f[3], TYPES5[f[0]] if f[0] < len(TYPES5) else "?",
                 ("status", "physical", "special")[f[2]] if f[2] < 3 else "status", max(f[7] >> 4, 1)) for f in files]
    return [(f[3], TYPES4[f[4]] if f[4] < len(TYPES4) else "?",
             ("physical", "special", "status")[f[2]] if f[2] < 3 else "status", 1) for f in files]


def move_files(rom, family):
    """The moves' files (one per move number) of the first of the family's archives that holds them; [] if none."""
    for path in MOVE_FILES[family]:
        files = rom4.narc(rom.file(path) or b"")
        if family == "bw" and len(files) > 500 and len(files[33]) >= 8:
            return files
        if family != "bw" and len(files) > 400 and len(files[33]) == 16:
            return files
    return []


_basics = {}


def move_basics(name, family):
    """[(power, type, accuracy, base PP)] by move number, from the ROM's table (the window's move lines: the moves
    of Gen 4 and 5 are not in the Gen 3 table); [] when not found. family: ram4's, "bw" for all of Gen 5."""
    if name not in _basics:
        out = []
        try:
            five = family == "bw"
            for f in move_files(rom4.Rom(games.rom_path(name)), family):
                t = f[0] if five else f[4]
                out.append((f[3], (TYPES5 if five else TYPES4)[t] if t < len(TYPES5 if five else TYPES4) else "?",
                            f[4 if five else 5] % 101, f[5 if five else 6]))   # (never misses: Gen 4 0, Gen 5 101)
        except Exception:  # noqa: BLE001  (no ROM, an odd one: the lines stay without them)
            out = []
        _basics[name] = out
    return _basics[name]


# moves by number (the same in Gen 4 and 5)
FIXED = {49: 20, 82: 40}                     # Sonic Boom, Dragon Rage
BY_LEVEL = {69, 101}                         # Seismic Toss, Night Shade
OHKO = {12, 32, 90, 329}                     # Guillotine, Horn Drill, Fissure, Sheer Cold
RETURNED = {68: 2, 243: 2, 368: 1.5}         # Counter, Mirror Coat, Metal Burst: the damage taken, x2 / x1.5
CALLERS = {118, 119, 214, 267, 274, 382, 383}  # Metronome, Mirror Move, Sleep Talk, Nature Power, Assist, Me First,
#                                                Copycat: another move is used (not known: refused)
FIVE_HITS = {3, 4, 31, 42, 131, 140, 154, 198, 292, 331, 333, 350, 541}
TWO_HITS = {24, 41, 155, 458, 530, 544}
# the top of powers that vary (Flail at 1 HP, Magnitude 10, Rollout's fifth hit after Defense Curl...)
TOP_POWER = {175: 200, 179: 200, 222: 150, 217: 120, 255: 300, 210: 160, 279: 120, 419: 120, 263: 140, 265: 120,
             358: 120, 360: 150, 386: 200, 371: 100, 372: 100, 228: 80, 378: 121, 462: 121, 362: 130, 376: 200,
             374: 130, 363: 80, 486: 150, 484: 120, 535: 120, 512: 110, 506: 100, 496: 120, 497: 200, 514: 140,
             474: 130, 558: 200, 559: 200, 518: 150, 519: 150, 520: 150, 311: 100, 237: 70, 216: 102, 218: 102,
             67: 120, 447: 120, 284: 150, 323: 150, 500: 860}
ANY_TYPE = {237, 363, 449, 546}              # Hidden Power, Natural Gift, Judgment, Techno Blast
WEATHER_BALL = 311
TYPE_OF_WEATHER = ("NORMAL", "FIRE", "WATER", "ICE", "ROCK")
EXPLOSION = {120, 153}                       # Gen 4 halves the foe's defence (pokeplatinum), Gen 5 no more
PUNCHES = {4, 5, 7, 8, 9, 146, 183, 223, 264, 309, 325, 327, 359, 409, 418}
RECOIL = {26, 36, 38, 66, 136, 344, 394, 413, 452, 457, 528, 543}
DOUBLED_ON = {16: {19, 340}, 239: {19, 340}, 89: {91}, 222: {91}, 57: {291}, 250: {291}, 23: {107}, 537: {107}}
# (Gust / Twister on a foe flying up, Earthquake / Magnitude on one digging, Surf / Whirlpool on one diving, Stomp /
# Steamroller after Minimize: when the foe knows that move)

# abilities
FLASH_FIRE, LEVITATE, HUGE_POWER, HUSTLE, PLUS, MINUS, GUTS, PURE_POWER, RIVALRY = 18, 26, 37, 55, 57, 58, 62, 74, 79
DRY_SKIN, IRON_FIST, ADAPTABILITY, SOLAR_POWER, NORMALIZE, SNIPER, TECHNICIAN = 87, 89, 91, 94, 96, 97, 101
MOLD_BREAKER, TINTED_LENS, SCRAPPY, RECKLESS, FLOWER_GIFT, SHEER_FORCE = 104, 110, 113, 120, 122, 125
TOXIC_BOOST, FLARE_BOOST, ANALYTIC, SAND_FORCE, TURBOBLAZE, TERAVOLT = 137, 138, 148, 159, 163, 164
PINCH = {65: "GRASS", 66: "FIRE", 67: "WATER", 68: "BUG"}   # (Overgrow, Blaze, Torrent, Swarm: x1.5 at 1/3 HP)
# held items
CHOICE_BAND, CHOICE_SPECS, LIFE_ORB, EXPERT_BELT, MUSCLE_BAND, WISE_GLASSES = 220, 297, 270, 268, 266, 267
METRONOME, LIGHT_BALL, THICK_CLUB, SOUL_DEW, IRON_BALL, RING_TARGET = 277, 236, 258, 225, 278, 543
DEEP_SEA_TOOTH = (226, 227)   # (pokeapi has it at 227 in Gen 5: both, Clamperl only)
TYPE_ITEMS = {251: "NORMAL", 241: "FIGHTING", 244: "FLYING", 245: "POISON", 237: "GROUND", 238: "ROCK", 222: "BUG",
              247: "GHOST", 233: "STEEL", 249: "FIRE", 243: "WATER", 239: "GRASS", 242: "ELECTRIC", 248: "PSYCHIC",
              246: "ICE", 250: "DRAGON", 240: "DARK", 254: "WATER", 314: "PSYCHIC", 315: "ROCK", 317: "WATER",
              318: "GRASS",
              **{298 + k: t for k, t in enumerate(("FIRE", "WATER", "ELECTRIC", "GRASS", "ICE", "FIGHTING", "POISON",
                                                   "GROUND", "FLYING", "PSYCHIC", "BUG", "ROCK", "GHOST", "DRAGON",
                                                   "DARK", "STEEL"))}}
PLATES = {k: t for k, t in TYPE_ITEMS.items() if 298 <= k <= 313}   # (Judgment takes their type)
ORBS = {135: ("DRAGON", "STEEL"), 136: ("WATER", "DRAGON"), 112: ("GHOST", "DRAGON")}   # (Adamant, Lustrous, Griseous)
GEMS = {548 + k: t for k, t in enumerate(("FIRE", "WATER", "ELECTRIC", "GRASS", "ICE", "FIGHTING", "POISON", "GROUND",
                                          "FLYING", "PSYCHIC", "BUG", "ROCK", "GHOST", "DRAGON", "DARK", "STEEL",
                                          "NORMAL"))}
# moves that lift an immunity when someone knows them: Foresight, Odor Sleuth (Ghost), Miracle Eye (Dark), Gravity,
# Smack Down, Roost (Flying / Levitate)
FORESIGHT, ODOR_SLEUTH, MIRACLE_EYE, GRAVITY, SMACK_DOWN, ROOST = 193, 316, 357, 356, 479, 355
CHARGE, HELPING_HAND, DEFENSE_CURL, ROLLOUTS, PERISH_SONG, BEAT_UP = 268, 270, 111, (205, 301), 195, 251
RAIN_DANCE, SUNNY_DAY = 240, 241
FUTURE = {248, 353}   # Future Sight, Doom Desire: typeless in Gen 4 (no type chart: a Dark foe is hit)
DESTINY_BOND, FOUL_PLAY = 194, 492   # (Destiny Bond: the foe goes down if it knocks the user out)
ON_DEFENCE = {473, 540, 548}   # Psyshock, Psystrike, Secret Sword: special, against the foe's Defence


def up(x):
    return math.ceil(x - 1e-9)


def hidden_power(ivs):
    """(type, power) of Hidden Power from the IVs' u32 (HP, attack, defence, speed, sp. attack, sp. defence, 5 bits
    each), the same in Gen 4 and 5."""
    iv = [ivs >> 5 * k & 31 for k in range(6)]
    t = sum((v & 1) << k for k, v in enumerate(iv)) * 15 // 63
    p = sum((v >> 1 & 1) << k for k, v in enumerate(iv)) * 40 // 63 + 30
    return TYPES5[t + 1], p


def max_damage(gen, me, foe, mid, move, partner=None, double=False, weather=None):
    """The most HP move `mid` of battler `me` can take from `foe` in one use, None when not known. me / foe: level,
    hp, max_hp, atk, def, spa, spd, spe, stages {"atk", "def", "spa", "spd"} (0..12, 6 neutral), types, ability,
    item, species, moves, friendship / weight / ivs (None when not read). move: (power, type, category, hits) from
    move_table; partner: my other battler on the field (a double battle), None; weather: {"sun", "rain"} as the
    battle has it now (None: not known, both counted)."""
    power, mtype, cat, hits = move
    if mid in CALLERS or mid == BEAT_UP:
        return None
    if mid in FIXED:
        return FIXED[mid]
    if mid in BY_LEVEL:
        return me["level"]
    if mid == 149:    # Psywave: level x (50..150) / 100
        return me["level"] * 3 // 2
    if mid == 162:    # Super Fang
        return max(foe["hp"] // 2, 1)
    if mid == 283:    # Endeavor: down to the user's HP
        return max(foe["hp"] - me["hp"], 0)
    if mid == 515:    # Final Gambit (Gen 5): the user's HP
        return me["hp"]
    if mid == 206:    # False Swipe leaves 1 HP
        return 0
    if mid in OHKO or mid in (PERISH_SONG, DESTINY_BOND):
        return foe["hp"]
    if mid in RETURNED:   # (the damage taken this turn: at most the HP the user has now)
        return up(me["hp"] * RETURNED[mid])
    if mid == 117:        # Bide: twice the damage taken over two turns
        return 2 * me["max_hp"]
    if cat == "status":
        return 0
    known = set(me.get("moves") or [])
    foe_knows = set(foe.get("moves") or [])
    allies = set((partner or {}).get("moves") or [])

    # the power, its top when it varies
    if mid in TOP_POWER:
        power = TOP_POWER[mid]
    power = varied_power(mid, me, foe, power, known)
    if power is FAILS:
        return 0
    if mid in DOUBLED_ON and DOUBLED_ON[mid] & foe_knows:
        power *= 2
    if not power:
        return None   # (a damaging move without power not listed above: not known)
    powers = [power] * (5 if mid in FIVE_HITS else 2 if mid in TWO_HITS else max(hits, 1))
    if mid == 167:     # Triple Kick: 10, 20, 30
        powers = [10, 20, 30]

    # its type
    types, powers = move_types(mid, me, mtype, powers)
    # (the foe or my partner may bring sun / rain before the move, the user itself not in the same turn)
    weather = {"sun", "rain"} if weather is None else set(weather) | {
        w for w, m in (("sun", SUNNY_DAY), ("rain", RAIN_DANCE)) if m in foe_knows | allies}
    return max(sum(hit(gen, me, foe, mid, p, t, cat, known, foe_knows, allies, double, weather) for p in powers)
               for t in types)


FAILS = object()   # (varied_power: the move fails)


def varied_power(mid, me, foe, power, known):
    """max_damage's power of a move whose power varies (its top, or as the battle has it now); `power` for the
    others; FAILS when the move fails (Fling with nothing held)."""
    if mid in (216, 218) and me.get("friendship") is not None:   # Return / Frustration
        f = me["friendship"] if mid == 216 else 255 - me["friendship"]
        return max(f * 10 // 25, 1)
    if mid in (284, 323):   # Eruption / Water Spout: lower once hit, so the HP of now is the top
        return max(150 * me["hp"] // max(me["max_hp"], 1), 1)
    if mid in (67, 447) and foe.get("weight") is not None:   # Low Kick / Grass Knot (0.1 kg)
        w = foe["weight"]
        return 20 if w < 100 else 40 if w < 250 else 60 if w < 500 else 80 if w < 1000 else 100 if w < 2000 else 120
    if mid in ROLLOUTS:
        return 30 * 16 * (2 if DEFENSE_CURL in known else 1)
    if mid == 500:          # Stored Power: 20 + 20 per stage raised
        return 20 + 20 * sum(max(s - 6, 0) for s in (me.get("stages_all") or me["stages"].values()))
    if mid == 386:          # Punishment: 60 + 20 per stage the foe raised, up to 200
        return min(60 + 20 * sum(max(s - 6, 0) for s in (foe.get("stages_all") or foe["stages"].values())), 200)
    if mid == 374 and not me.get("item"):   # Fling with nothing held fails
        return FAILS
    return power


def move_types(mid, me, mtype, powers):
    """max_damage's (types the move may have, its powers): Normalize, Hidden Power's (its power too), Judgment's
    plate, any type (REAL), Weather Ball's, else its own type."""
    if me["ability"] == NORMALIZE:
        return ["NORMAL"], powers
    if mid == 237 and me.get("ivs") is not None:
        t, p = hidden_power(me["ivs"])
        return [t], [p]
    if mid == 449:   # Judgment: its plate's type
        return [PLATES.get(me.get("item"), "NORMAL")], powers
    if mid in ANY_TYPE:
        return REAL, powers
    if mid == WEATHER_BALL:
        return TYPE_OF_WEATHER, powers
    return [mtype], powers


def lifted(me, foe, known, foe_knows, allies, kind):
    """An immunity of `kind` ("ghost", "dark", "flying") could be lifted this turn: by the user's ability, a move a
    battler knows, the foe's item."""
    if foe.get("item") == RING_TARGET:
        return True
    if kind == "ghost":
        return me["ability"] == SCRAPPY or bool({FORESIGHT, ODOR_SLEUTH} & (known | allies))
    if kind == "dark":
        return MIRACLE_EYE in known | allies
    # (Flying / Levitate)
    return (foe.get("item") == IRON_BALL or GRAVITY in known | allies | foe_knows or SMACK_DOWN in known | allies
            or ROOST in foe_knows)


def effectiveness(me, foe, mtype, known, foe_knows, allies):
    """The type chart's multiplier on the foe; a foe that knows Roost may have dropped its Flying type this turn
    (Fighting then hits a Normal / Flying one x2): the higher of both."""
    types = list(dict.fromkeys(foe["types"]))
    if ROOST in foe_knows and "FLYING" in types and len(types) > 1:
        return max(chart(me, {**foe, "types": types}, mtype, known, foe_knows, allies),
                   chart(me, {**foe, "types": [t for t in types if t != "FLYING"]}, mtype, known, foe_knows, allies))
    return chart(me, foe, mtype, known, foe_knows, allies)


def chart(me, foe, mtype, known, foe_knows, allies):
    m = 1.0
    for t in dict.fromkeys(foe["types"]):
        x = damage.CHART.get(mtype, {}).get(t, 1)
        if x == 0:
            kind = ("ghost" if t == "GHOST" and mtype in ("NORMAL", "FIGHTING") else "dark" if t == "DARK" else
                    "flying" if t == "FLYING" else None)
            if kind and lifted(me, foe, known, foe_knows, allies, kind):
                x = 1
        m *= x
    if mtype == "GROUND" and foe["ability"] == LEVITATE and me["ability"] not in (MOLD_BREAKER, TURBOBLAZE, TERAVOLT) \
            and not lifted(me, foe, known, foe_knows, allies, "flying"):
        m = 0
    return m


def hit(gen, me, foe, mid, power, mtype, cat, known, foe_knows, allies, double, weather):
    """One hit's top damage."""
    phys = cat == "physical"
    ab, item, sp = me["ability"], me.get("item") or 0, me.get("species")
    # the power and its boosts (items, abilities, a partner's Helping Hand, Charge, the foe's Dry Skin)
    p = float(power)
    if ab == TECHNICIAN and power <= 60:
        p *= 1.5
    if TYPE_ITEMS.get(item) == mtype or mtype in ORBS.get(item, ()):
        p *= 1.2
    if GEMS.get(item) == mtype:
        p *= 1.5
    if item == (MUSCLE_BAND if phys else WISE_GLASSES):
        p *= 1.1
    if ab == IRON_FIST and mid in PUNCHES or ab == RECKLESS and mid in RECOIL:
        p *= 1.2
    if ab == RIVALRY:
        p *= 1.25   # (same gender: not read)
    if PINCH.get(ab) == mtype and me["hp"] * 3 <= me["max_hp"]:
        p *= 1.5
    if ab in (SHEER_FORCE, ANALYTIC) or ab == SAND_FORCE and mtype in ("ROCK", "GROUND", "STEEL"):
        p *= 1.3    # (Sheer Force: not every move has an effect; Analytic: moving last; Sand Force: in a sandstorm)
    if ab == TOXIC_BOOST and phys or ab == FLARE_BOOST and not phys:
        p *= 1.5    # (poisoned / burned: the foe may do it before the move)
    if mtype == "ELECTRIC" and CHARGE in known:
        p *= 2
    if double and HELPING_HAND in allies:
        p *= 1.5
    if mtype == "FIRE" and foe["ability"] == DRY_SKIN:
        p *= 1.25
    if mtype == "FIRE" and ab == FLASH_FIRE:
        p *= 1.5    # (once hit by a Fire move)
    p = up(p)
    # attack and defence: the critical hit ignores my lowered attack and the foe's raised defence
    user = foe if mid == FOUL_PLAY else me   # (Foul Play: the foe's own attack)
    a = damage.stage(user["atk"] if phys else user["spa"], max(user["stages"]["atk" if phys else "spa"], 6))
    side = "def" if phys or mid in ON_DEFENCE else "spd"
    d = damage.stage(foe[side], min(foe["stages"][side], 6))
    if gen == 4 and mid in EXPLOSION:
        d = max(d // 2, 1)
    a = float(a)
    if phys:
        if ab in (HUGE_POWER, PURE_POWER):
            a *= 2
        if ab in (HUSTLE, GUTS) or ab == FLOWER_GIFT and "sun" in weather:
            a *= 1.5   # (Guts: a status may come from the foe before the move)
        if item == CHOICE_BAND:
            a *= 1.5
        if item == THICK_CLUB and sp in (104, 105):
            a *= 2
    else:
        if ab in (PLUS, MINUS) or ab == SOLAR_POWER and "sun" in weather:
            a *= 1.5   # (Plus / Minus: with a partner)
        if item == CHOICE_SPECS:
            a *= 1.5
        if item in DEEP_SEA_TOOTH and sp == 366:
            a *= 2
        if item == SOUL_DEW and sp in (380, 381):
            a *= 1.5
    if item == LIGHT_BALL and sp == 25:
        a *= 2
    a = up(a)
    dmg = (2 * me["level"] // 5 + 2) * p * a // max(d, 1) // 50 + 2
    if mtype == "FIRE" and "sun" in weather or mtype == "WATER" and "rain" in weather:
        dmg = up(dmg * 1.5)
    dmg *= 3 if ab == SNIPER else 2   # (the critical hit)
    if item == LIFE_ORB:
        dmg = up(dmg * 1.3)
    if item == METRONOME:
        dmg *= 2               # (the same move used again and again)
    if mtype in me["types"]:
        dmg = up(dmg * (2 if ab == ADAPTABILITY else 1.5))
    eff = 1 if gen == 4 and mid in FUTURE else effectiveness(me, foe, mtype, known, foe_knows, allies)
    dmg = up(dmg * eff)
    if eff > 1 and item == EXPERT_BELT:
        dmg = up(dmg * 1.2)
    if 0 < eff < 1 and ab == TINTED_LENS:
        dmg *= 2
    return dmg

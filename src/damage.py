"""The most damage a move of the player's Pokémon on the field can do to a foe (Gen 3), for the never-caught guard:
a damaging move that cannot knock the wild Pokémon out (even with a critical hit) is how a catch is prepared, so the
guard lets it through; one that could knock it out is refused (server.unowned_guard).

Upper bound, on purpose: the highest roll (random 100 %), a critical hit (x2), the top of variable powers (Flail,
Magnitude, Return...), every hit of a multi-hit move. What lowers damage and is not read (Thick Fat, a burn, screens,
spread moves in a double battle) is left out, so the bound stays above the real damage. The levels count as in the
game: the attacker's in the formula, the foe's through its own HP and Defense read from the battle."""

import ram3

# struct BattlePokemon (pret include/battle.h, 0x58 bytes): attack +2, defense +4, sp. attack +8, sp. defense +0xA,
# moves +0xC, stat stages +0x18 (HP, ATK, DEF, SPEED, SPATK, SPDEF, ACC, EVA; 6 = neutral), ability +0x20, types
# +0x21 / +0x22, hp +0x28, level +0x2A, max hp +0x2C, status1 +0x4C
SIZE = 0x58
# Gen 3: the move's type decides physical / special (pret IS_TYPE_PHYSICAL: types below TYPE_MYSTERY)
SPECIAL = {"FIRE", "WATER", "GRASS", "ELECTRIC", "PSYCHIC", "ICE", "DRAGON", "DARK"}
# type chart (pret gTypeEffectiveness): attacking type -> {defending type: multiplier}, the 1x pairs left out
CHART = {
    "NORMAL": {"ROCK": .5, "STEEL": .5, "GHOST": 0},
    "FIRE": {"FIRE": .5, "WATER": .5, "GRASS": 2, "ICE": 2, "BUG": 2, "ROCK": .5, "DRAGON": .5, "STEEL": 2},
    "WATER": {"FIRE": 2, "WATER": .5, "GRASS": .5, "GROUND": 2, "ROCK": 2, "DRAGON": .5},
    "ELECTRIC": {"WATER": 2, "ELECTRIC": .5, "GRASS": .5, "GROUND": 0, "FLYING": 2, "DRAGON": .5},
    "GRASS": {"FIRE": .5, "WATER": 2, "GRASS": .5, "POISON": .5, "GROUND": 2, "FLYING": .5, "BUG": .5, "ROCK": 2,
              "DRAGON": .5, "STEEL": .5},
    "ICE": {"WATER": .5, "GRASS": 2, "ICE": .5, "GROUND": 2, "FLYING": 2, "DRAGON": 2, "STEEL": .5, "FIRE": .5},
    "FIGHTING": {"NORMAL": 2, "ICE": 2, "POISON": .5, "FLYING": .5, "PSYCHIC": .5, "BUG": .5, "ROCK": 2, "DARK": 2,
                 "STEEL": 2, "GHOST": 0},
    "POISON": {"GRASS": 2, "POISON": .5, "GROUND": .5, "ROCK": .5, "GHOST": .5, "STEEL": 0},
    "GROUND": {"FIRE": 2, "ELECTRIC": 2, "GRASS": .5, "POISON": 2, "FLYING": 0, "BUG": .5, "ROCK": 2, "STEEL": 2},
    "FLYING": {"ELECTRIC": .5, "GRASS": 2, "FIGHTING": 2, "BUG": 2, "ROCK": .5, "STEEL": .5},
    "PSYCHIC": {"FIGHTING": 2, "POISON": 2, "PSYCHIC": .5, "DARK": 0, "STEEL": .5},
    "BUG": {"FIRE": .5, "GRASS": 2, "FIGHTING": .5, "POISON": .5, "FLYING": .5, "PSYCHIC": 2, "GHOST": .5, "DARK": 2,
            "STEEL": .5},
    "ROCK": {"FIRE": 2, "ICE": 2, "FIGHTING": .5, "GROUND": .5, "FLYING": 2, "BUG": 2, "STEEL": .5},
    "GHOST": {"NORMAL": 0, "PSYCHIC": 2, "DARK": .5, "STEEL": .5, "GHOST": 2},
    "DRAGON": {"DRAGON": 2, "STEEL": .5},
    "DARK": {"FIGHTING": .5, "PSYCHIC": 2, "GHOST": 2, "DARK": .5, "STEEL": .5},
    "STEEL": {"FIRE": .5, "WATER": .5, "ELECTRIC": .5, "ICE": 2, "ROCK": 2, "STEEL": .5},
}
# effects whose power is not base_power (the data's 1 = "varies"): the top of each, as a power
TOP_POWER = {"FLAIL": 200, "MAGNITUDE": 150, "RETURN": 102, "FRUSTRATION": 102, "LOW_KICK": 120, "ERUPTION": 150,
             "PRESENT": 120, "HIDDEN_POWER": 70, "SPIT_UP": 300, "ROLLOUT": 480, "FURY_CUTTER": 160, "TRIPLE_KICK": 60,
             "REVENGE": 120, "WEATHER_BALL": 100, "FACADE": 140, "SMELLINGSALT": 120, "BEAT_UP": 300}
HITS = {"DOUBLE_HIT": 2, "TWINEEDLE": 2, "MULTI_HIT": 5}
NEVER_KO = {"FALSE_SWIPE", "ENDEAVOR"}   # (False Swipe leaves 1 HP; Endeavor brings the foe down to the user's HP)
HUGE_POWER, PURE_POWER, HUSTLE, GUTS, LEVITATE = 37, 74, 55, 62, 26
PINCH = {65: "GRASS", 66: "FIRE", 67: "WATER", 68: "BUG"}   # (Overgrow, Blaze, Torrent, Swarm: x1.5 at 1/3 HP)


def stage(v, s):
    """A stat at its stage s (0..12, 6 neutral): x(2+n)/2 up, x2/(2+n) down (pret gStatStageRatios)."""
    return v * (2 + s - 6) // 2 if s >= 6 else v * 2 // (2 + 6 - s)


def max_damage(r, k, target=1):
    """(the most HP move k (1-4) of the player's battler 0 can take from battler `target`, its HP now), or None when
    not known (no move there, unreadable)."""
    base = r.s("gBattleMons")
    me, foe = r.bus.bytes(base, SIZE), r.bus.bytes(base + SIZE * target, SIZE)
    u16 = lambda raw, o: raw[o] | raw[o + 1] << 8  # noqa: E731
    mid = u16(me, 0xC + 2 * (k - 1))
    if not 0 < mid < len(r.moves):
        return None
    mv, hp = r.moves[mid], u16(foe, 0x28)
    effect, power = str(mv.get("effect") or ""), mv.get("base_power") or 0
    mtype = str(mv.get("type") or "").upper()
    level = me[0x2A]
    if effect in NEVER_KO:
        return 0 if effect == "FALSE_SWIPE" else max(hp - u16(me, 0x28), 0), hp
    fixed = {"SONICBOOM": 20, "DRAGON_RAGE": 40, "LEVEL_DAMAGE": level, "PSYWAVE": level * 3 // 2,
             "SUPER_FANG": max(hp // 2, 1)}.get(effect)
    if fixed is not None:
        return fixed, hp
    if effect == "OHKO":
        return hp, hp
    if not power:
        return 0, hp
    power = TOP_POWER.get(effect, 150 if power == 1 else power)
    special = mtype in SPECIAL
    atk = stage(u16(me, 8 if special else 2), me[0x18 + (4 if special else 1)])
    dfn = stage(u16(foe, 0xA if special else 4), foe[0x18 + (5 if special else 2)])
    ability = me[0x20]
    if not special and ability in (HUGE_POWER, PURE_POWER):
        atk *= 2
    if not special and (ability == HUSTLE or ability == GUTS and int.from_bytes(me[0x4C:0x50], "little")):
        atk = atk * 3 // 2
    if PINCH.get(ability) == mtype and u16(me, 0x28) * 3 <= u16(me, 0x2C):
        power = power * 3 // 2
    if effect in ("EXPLOSION",):
        dfn = max(dfn // 2, 1)
    dmg = atk * power * (2 * level // 5 + 2) // max(dfn, 1) // 50 + 2
    dmg *= 2   # (a critical hit)
    names = ram3.TYPES
    mine = {names[t] for t in (me[0x21], me[0x22]) if t < len(names)}
    theirs = {names[t] for t in (foe[0x21], foe[0x22]) if t < len(names)}
    if mtype in mine:
        dmg = dmg * 3 // 2
    for t in theirs:
        dmg = int(dmg * CHART.get(mtype, {}).get(t, 1))
    if mtype == "GROUND" and foe[0x20] == LEVITATE:
        dmg = 0
    if mtype in ("FIRE", "WATER"):
        dmg = dmg * 3 // 2   # (sun / rain not read: counted as if it were there)
    return dmg * HITS.get(effect, 1), hp

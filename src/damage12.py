"""The most damage a move of the player's Pokémon on the field can do to the wild foe in Gen 1 (Red / Blue / Yellow /
Green) and Gen 2 (Gold / Silver / Crystal), for the never-caught guard (server.unowned_guard; damage.py is Gen 3's).

The games' own formula as pret writes it (pokered engine/battle/core.asm: GetDamageVarsForPlayerAttack,
CalculateDamage, AdjustDamageForMoveType, RandomizeDamage; pokecrystal engine/battle/effect_commands.asm:
PlayerAttackDamage, TruncateHL_BC, BattleCommand_DamageCalc / Stab / DamageVariation; no disassembly on disk: written
from those routines, checked against the game's own wCurDamage and real hits in the emulator), the byte truncations
included. Upper bound, on purpose: the top roll (255/255), a critical hit (Gen 1: the level doubled, the party's stat
and the foe's computed one; Gen 2: x2 on the boosted or the unboosted stats, whichever is higher), the top of variable
powers, every hit one `fight` can bring (multi-hit moves, Gen 1's Wrap, Thrash, Gen 2's Rollout: no menu between their
turns), what the foe may do first (Transform, a stat-lowering move in Gen 1, which applies the badge boosts again; Rain
Dance / Sunny Day, Dig / Fly / Minimize for the moves that double then). Gen 2 adds the held type booster, the weather
and its badges' type boosts (DoBadgeTypeBoosts: +1/8 on the moves of a badge's type, the player's only). The tables
come from the ROM (moves, type chart, type-boosting items, badge types), so the French ROMs read theirs. What lowers
damage and is not read (a burn, Reflect in Gen 2) is left out."""

import games

SPECIAL = 0x14   # (both generations: the types from FIRE on are special, the move's type decides)
# moves told by their number (the same in Gen 1 and 2): what the code singles out by move, and moves whose effect byte
# names a family (that effect read from the ROM: the same table in every language)
SEISMIC_TOSS, NIGHT_SHADE, SONICBOOM, DRAGON_RAGE, PSYWAVE = 69, 101, 49, 82, 149
COUNTER, BIDE, METRONOME, MIRROR_MOVE, RAGE = 68, 117, 118, 119, 99
MIRROR_COAT, SLEEP_TALK, PERISH_SONG = 243, 214, 195
FAMILY = {"ohko": 12, "double": 24, "multi": 31, "trap": 35, "twineedle": 41, "explode": 153, "super_fang": 162,
          "static": 49, "level": 69, "psywave": 149, "reversal": 175, "triple_kick": 167, "beat_up": 251,
          "rollout": 205, "fury_cutter": 210, "hidden_power": 237, "return": 216, "frustration": 218,
          "magnitude": 222, "present": 217, "rage": 99, "false_swipe": 206, "future_sight": 248, "rampage": 37}
# Gen 1: a foe's stat-lowering move makes the game apply the badge boosts again to the player's stats (pokered
# StatModifierDownEffect -> ApplyBadgeStatBoosts on the enemy's turn): Growl, Tail Whip, Leer, String Shot, Sand
# Attack, Screech, Smokescreen, Kinesis, Flash, Acid, Aurora Beam, BubbleBeam, Bubble, Constrict, Psychic
STAT_DOWN1 = (45, 39, 43, 81, 28, 103, 108, 134, 148, 51, 62, 61, 145, 132, 94)
# Gen 2: moves that double against a foe that used one of its own moves (Stomp / Minimize, Gust and Twister / Fly,
# Earthquake and Magnitude / Dig); the weather moves the foe may use before the player's move, Foresight
DOUBLED = {23: 107, 16: 19, 239: 19, 89: 91, 222: 91}
RAIN_DANCE, SUNNY_DAY, FORESIGHT, DEFENSE_CURL, TRANSFORM = 240, 241, 193, 111, 144
THICK_CLUB, LIGHT_BALL, CUBONE, MAROWAK, PIKACHU = 0x76, 0xA3, 104, 105, 25
# moves that may burn or poison the foe (Ember, Fire Blast, Poison Sting, Sludge, Twineedle; Gen 2's Tri Attack, Flame
# Wheel, Sacred Fire): its share at the end of the same turn counts too (1/16 of its max HP in Gen 1, 1/8 in Gen 2)
RESIDUAL, RESIDUAL2 = (52, 126, 40, 124, 41), (161, 172, 221)


def _move(r, mid):
    """(effect, power, type) of move `mid` in the ROM's Moves table (Gen 1: 6 bytes a move, Gen 2: 7)."""
    size = 6 if r.gen == 1 else 7
    o = games.rom_offset(r.name, "Moves") + size * (mid - 1)
    return r.rom[o + 1], r.rom[o + 2], r.rom[o + 3]


def _tables(r):
    """The ROM's tables this module reads, once per reader: the effect byte of each family, the type chart
    [(attacking, defending, x10) | None where Gen 2's Foresight part starts (0xFE)], Gen 2's type-boosting items
    {held effect: type}, Gen 2's badge types [the type each badge boosts, in badge order]."""
    if getattr(r, "_dmg12", None):
        return r._dmg12
    effect = {k: _move(r, mid)[0] for k, mid in FAMILY.items() if mid <= len(r.moves)}
    effect["residual"] = {_move(r, mid)[0] for mid in RESIDUAL + (RESIDUAL2 if r.gen == 2 else ())} - {0}
    o, chart = games.rom_offset(r.name, "TypeEffects" if r.gen == 1 else "TypeMatchups"), []
    while r.rom[o] != 0xFF:
        if r.rom[o] == 0xFE:
            chart.append(None)
            o += 1
            continue
        chart.append(tuple(r.rom[o:o + 3]))
        o += 3
    boost, badges = {}, []
    if r.gen == 2:
        o = games.rom_offset(r.name, "TypeBoostItems")
        while r.rom[o] != 0xFF:
            boost[r.rom[o]] = r.rom[o + 1]
            o += 2
        o = games.rom_offset(r.name, "BadgeTypeBoosts")   # (a type per badge: the 8 Johto ones, then Kanto's)
        while r.rom[o] != 0xFF:
            badges.append(r.rom[o])
            o += 1
    r._dmg12 = (effect, chart, boost, badges)
    return r._dmg12


def _types(dmg, mtype, foe_types, chart, gen, identified=False, floor1=False):
    """The type chart on the damage, entry by entry as the games run it (an entry counts once even when both the foe's
    types are the same one). Gen 2: below 1 after a non-zero product is 1; its Foresight part (Normal / Fighting on
    Ghost) skipped when the foe is identified. floor1: the multipliers below 1 left out (a move whose chart the bound
    is not sure of)."""
    for e in chart:
        if e is None:
            if identified:
                break
            continue
        if e[0] != mtype or e[1] not in foe_types or (floor1 and e[2] < 10):
            continue
        if gen == 1:
            dmg = dmg * e[2] // 10
        else:
            dmg = 0 if not e[2] or not dmg else max(dmg * e[2] // 10, 1)
    return dmg


def _calc1(atk, dfn, level, power, explode):
    """pokered CalculateDamage with GetDamageVarsForPlayerAttack's scaling: either stat above 255 -> both / 4, then
    only their low bytes (a defence over 1023, Reflect's double, wraps); the level byte is already doubled for a
    critical hit. Capped at 997 before the +2."""
    if atk > 255 or dfn > 255:
        dfn, atk = (dfn >> 2) & 0xFF, (atk >> 2) or 1
        atk &= 0xFF
    if explode:
        dfn >>= 1
    dfn = dfn or 1
    x = (level * 2) // 5 + 2
    x = x * power * atk // dfn // 50
    return min(x, 997) + 2


def _calc2(atk, dfn, level, power, explode, item_pct=0, crit=True):
    """pokecrystal TruncateHL_BC (both / 4 until they fit in a byte) and BattleCommand_DamageCalc: the type-boosting
    item (x(100 + its parameter) / 100), the critical hit (x2), capped at 997 before the +2."""
    while atk > 255 or dfn > 255:
        dfn, atk = (dfn >> 2) or 1, (atk >> 2) or 1
    if explode:
        dfn >>= 1
    dfn = dfn or 1
    x = (level * 2) // 5 + 2
    x = x * power * atk // dfn // 50
    if item_pct:
        x = x * (100 + item_pct) // 100
    if crit:
        x *= 2
    return min(x, 997) + 2


def _stat1(r, species, dvs, level, special):
    """pokered GetEnemyMonStat outside a link battle (a critical hit's defence): CalcStat from the species' base stat,
    the DV and the level, no stat experience: (base + DV) x 2 x level / 100 + 5. None for a species not in the
    table."""
    base = r.base_stats.get(species)
    if not base:
        return None
    return (base[4 if special else 2] + (dvs & 15 if special else dvs >> 8 & 15)) * 2 * level // 100 + 5


def gen1(r, k):
    """(the bound, the foe's HP now, the move's number) for move k (1-4) of wBattleMon on wEnemyMon, or None."""
    mem, s = r.mem, r.s
    me, foe = s("wBattleMon"), s("wEnemyMon")
    # battle_struct: HP +1, types +5 / +6, moves +8, level +0x0E, attack +0x11, defence +0x13, special +0x17
    mid = mem[me + 8 + k - 1]
    if not 0 < mid <= len(r.moves):
        return None
    effect, power, mtype = _move(r, mid)
    fam, chart = _tables(r)[:2]
    hp, level = r.u16(foe + 1), mem[me + 0x0E]
    if mid in (COUNTER, BIDE, METRONOME, MIRROR_MOVE, RAGE):
        # (the damage the player took, a move not known yet; Rage: the player is locked into it for good and one
        # `fight` presses on through its turns: as if it could knock it out)
        return hp, hp, mid
    if effect == fam["super_fang"]:
        return max(hp // 2, 1), hp, mid
    if mid in (SEISMIC_TOSS, NIGHT_SHADE, SONICBOOM, DRAGON_RAGE, PSYWAVE):
        # (pokered ApplyAttackToEnemyPokemon: the level, 20, 40; Psywave a random number below 1.5 x the level)
        return {SONICBOOM: 20, DRAGON_RAGE: 40, PSYWAVE: (level + level // 2) & 0xFF}.get(mid, level), hp, mid
    if effect == fam["ohko"]:
        return hp, hp, mid
    if not power:
        return 0, hp, mid
    special = mtype >= SPECIAL
    stat = 0x17 if special else 0x13
    atk = r.u16(me + (0x17 if special else 0x11))
    foe_moves = {mem[foe + 8 + j] for j in range(4)} - {0}
    badge = mem[s("wObtainedBadges")] >> (6 if special else 0) & 1   # (Volcano: special, Boulder: attack)
    if badge and foe_moves & set(STAT_DOWN1):
        atk = min(atk + atk // 8, 999)   # (the boost again before the player's move, capped as the game does)
    explode = effect == fam["explode"]
    # a critical hit: the party's stat (no stage, no badge), the level doubled in a byte
    party = s("wPartyMons") + 44 * mem[s("wPlayerMonNumber")]
    catk = r.u16(party + (0x2A if special else 0x24))
    # the foe as it is, and as it would be after Transform before the player's move (a wild Ditto's first turn):
    # its types and stats then the player's, its species and DVs too (its level stays)
    views = [((mem[foe + 5], mem[foe + 6]), r.u16(foe + stat), mem[foe], r.u16(foe + 0x0C))]
    if TRANSFORM in foe_moves:
        views.append(((mem[me + 5], mem[me + 6]), r.u16(me + stat), mem[me], r.u16(me + 0x0C)))
    dmg = 0
    for types, dfn, species, dvs in views:
        cases = [_calc1(atk, d, level, power, explode) for d in (dfn, dfn * 2)]   # (Reflect / Light Screen: wraps)
        cdef = _stat1(r, species, dvs, mem[foe + 0x0E], special)
        if cdef is None:
            cdef = r.u16(s("wEnemyMonUnmodifiedSpecial" if special else "wEnemyMonUnmodifiedDefense"))
        cases.append(_calc1(catk, cdef, level * 2 & 0xFF, power, explode))
        one = max(cases)
        if mtype in (mem[me + 5], mem[me + 6]):
            one += one // 2
        dmg = max(dmg, _types(one, mtype, set(types), chart, 1))
    # (the top random roll is 255 / 255: no change) every hit one `fight` can bring: the multi-hit moves compute once
    # and repeat it, the trapping ones too (2 to 5 turns, no menu between them: the engine's fight presses on),
    # Thrash / Petal Dance 3 or 4 turns
    hits = (5 if effect in (fam["multi"], fam["trap"]) else 4 if effect == fam["rampage"]
            else 2 if effect in (fam["double"], fam["twineedle"]) else 1)
    tail = max(r.u16(foe + 0x0F) // 16, 1) if effect in fam["residual"] else 0
    return dmg * hits + tail, hp, mid


def gen2(r, k, _seen=()):
    """(the bound, the foe's HP now, the move's number) for move k (1-4) of wBattleMon on wEnemyMon, or None."""
    rd, s = r.rd, r.s
    me, foe = s("wBattleMon"), s("wEnemyMon")
    # battle_struct: item +1, moves +2, DVs +6, happiness +12, level +13, HP +16, max HP +18, attack +20, defence
    # +22, sp. attack +26, sp. defence +28, types +30 / +31
    mid = rd(me + 2 + k - 1)
    if not 0 < mid <= len(r.moves):
        return None
    effect, power, mtype = _move(r, mid)
    fam, chart, boost, badge_types = _tables(r)
    hp, level = r.u16(foe + 16), rd(me + 13)
    mine = [rd(me + 2 + j) for j in range(4)]
    foe_moves = {rd(foe + 2 + j) for j in range(4)} - {0}
    if mid == SLEEP_TALK:   # (one of the user's other moves: the worst of them)
        got = [gen2(r, j + 1, _seen + (mid,)) for j in range(4) if mine[j] and mine[j] != mid and mid not in _seen]
        return max([g[0] for g in got if g] or [0]), hp, mid
    if mid in (COUNTER, MIRROR_COAT, BIDE, METRONOME, MIRROR_MOVE, PERISH_SONG):
        return hp, hp, mid   # (the damage taken, a move not known yet, a K.O. in three turns)
    if effect == fam["false_swipe"]:
        return max(hp - 1, 0), hp, mid   # (it leaves 1 HP)
    if effect == fam["static"]:
        return power, hp, mid   # (Sonic Boom 20, Dragon Rage 40: the power byte is the damage)
    if effect == fam["level"]:
        return level, hp, mid
    if effect == fam["psywave"]:
        return (level + level // 2) & 0xFF, hp, mid
    if effect == fam["super_fang"]:
        return max(hp // 2, 1), hp, mid
    if effect == fam["ohko"]:
        return hp, hp, mid
    # (mults: the damage multipliers of the hits summed: Triple Kick's kicks x1, x2, x3)
    power, mtype, mults = _variable2(r, me, effect, fam, power, mtype, mine)
    if effect == fam["beat_up"]:
        return _beat_up(r, foe), hp, mid
    if not power:
        return 0, hp, mid
    if DOUBLED.get(mid) in foe_moves:
        mults = [m * 2 for m in mults]
    # (Thrash / Petal Dance / Outrage: 2 or 3 turns with no menu between them, one `fight` brings them all)
    hits = (5 if effect == fam["multi"] else 3 if effect == fam["rampage"]
            else 2 if effect in (fam["double"], fam["twineedle"]) else 1)
    special = mtype >= SPECIAL
    # battle_struct: attack +20, defence +22, sp. attack +26, sp. defence +28; wPlayerStats / wEnemyStats (the
    # unboosted ones, as the battle started): attack +0, defence +2, sp. attack +6, sp. defence +8
    stat, raw = (28, 8) if special else (22, 2)
    atks = [r.u16(me + (26 if special else 20)), r.u16(s("wPlayerStats") + (6 if special else 0))]
    species, item = rd(me), rd(me + 1)
    if (special and species == PIKACHU and item == LIGHT_BALL
            or not special and species in (CUBONE, MAROWAK) and item == THICK_CLUB):
        atks = [a * 2 for a in atks]   # (LightBallBoost / ThickClubBoost: before the truncation)
    pct = 0
    if item:
        o = games.rom_offset(r.name, "ItemAttributes") + 7 * (item - 1)   # (price, held effect, parameter...)
        if boost.get(r.rom[o + 2]) == mtype:
            pct = r.rom[o + 3]
    explode = effect == fam["explode"]
    weather = rd(s("wBattleWeather"))
    rainy = (mtype == 0x15 and (weather == 1 or RAIN_DANCE in foe_moves)
             or mtype == 0x14 and (weather == 2 or SUNNY_DAY in foe_moves))
    # DoBadgeTypeBoosts (after the weather, before STAB): +1/8 (at least 1) on a move of the type of a badge owned
    owned = rd(s("wJohtoBadges")) | rd(s("wKantoBadges")) << 8
    badge = any(t == mtype and owned >> j & 1 for j, t in enumerate(badge_types))
    identified = rd(s("wEnemySubStatus1")) >> 3 & 1 or FORESIGHT in mine
    # the foe as it is, and as it would be after Transform before the player's move (its types and stats then the
    # player's, the unboosted ones too); each with the boosted stats (stages, badges) and the unboosted ones
    # (wPlayerStats / wEnemyStats): a critical hit takes the second when the foe's stage is not below the user's
    # (CheckDamageStatsCritical)
    views = [((rd(foe + 30), rd(foe + 31)), (r.u16(foe + stat), r.u16(s("wEnemyStats") + raw)))]
    if TRANSFORM in foe_moves:
        views.append(((rd(me + 30), rd(me + 31)), (r.u16(me + stat), r.u16(s("wPlayerStats") + raw))))
    stab = mtype in (rd(me + 30), rd(me + 31))

    def stab_step(one, types):
        """BattleCommand_Stab: the weather (rain on Water, sun on Fire: the foe may call it before the player's
        move), the badge's type (DoBadgeTypeBoosts: +1/8, at least 1), STAB, the type chart."""
        if rainy:
            one = one * 15 // 10
        if badge:
            one += max(one // 8, 1)
        if stab:
            one += one // 2
        return _types(one, mtype, set(types), chart, 2, identified, floor1=effect == fam["future_sight"])

    dmg = 0
    for types, dfns in views:
        one = max(_calc2(a, d, level, power, explode, pct) for a, d in zip(atks, dfns))
        # a multiplier works on wCurDamage before BattleCommand_Stab (Triple Kick's kick count) or after it (Fury
        # Cutter's doubling, seen in the emulator): the minimums of 1 make either order the higher, so both
        dmg = max(dmg, sum(max(stab_step(one * m, types), stab_step(one, types) * m) for m in mults))
    # the end of the turn: Wrap and the like 1/16 of its max HP, a burn or poison the move gave 1/8
    tail = max(r.u16(foe + 18) // (16 if effect == fam["trap"] else 8), 1)
    return dmg * hits + (tail if effect == fam["trap"] or effect in fam["residual"] else 0), hp, mid


def _variable2(r, me, effect, fam, power, mtype, mine):
    """gen2, the moves whose power, type or hits vary (Hidden Power, Return / Frustration, the top of Reversal,
    Magnitude, Present, Rollout / Fury Cutter, Rage, Triple Kick): (power, type, the multipliers of the hits)."""
    rd, s = r.rd, r.s
    if effect == fam["hidden_power"]:
        # (pokecrystal HiddenPowerDamage: the power and the type from the DVs: atk << 4 | def, spd << 4 | spc)
        dv = rd(me + 6) << 8 | rd(me + 7)
        a, d, sp, sc = dv >> 12, dv >> 8 & 15, dv >> 4 & 15, dv & 15
        top = (a >> 3) << 3 | (d >> 3) << 2 | (sp >> 3) << 1 | sc >> 3
        power = (top * 5 + (sc & 3)) // 2 + 31
        mtype = ((a & 3) << 2 | (d & 3)) + 1
        mtype += 1 if mtype >= 6 else 0   # (skip BIRD)
        mtype += SPECIAL - 0x0A if mtype >= 0x0A else 0   # (skip the unused types between STEEL and FIRE)
        return power, mtype, [1]
    if effect in (fam["return"], fam["frustration"]):
        happy = rd(me + 12)
        return max((happy if effect == fam["return"] else 255 - happy) * 10 // 25, 1), mtype, [1]
    if effect == fam["reversal"]:
        return 200, mtype, [1]   # (the player's HP may drop before it: its top)
    if effect == fam["magnitude"]:
        return 150, mtype, [1]
    if effect == fam["present"]:
        return 120, mtype, [1]
    if effect in (fam["rollout"], fam["fury_cutter"]):
        # (the damage doubles per hit in a row, 4 times at most; Rollout once more after Defense Curl, and its
        # five rolls follow each other with no menu: one `fight` brings all those left)
        n = min(rd(s("wPlayerRolloutCount" if effect == fam["rollout"] else "wPlayerFuryCutterCount")), 4)
        if effect == fam["fury_cutter"]:
            return power, mtype, [2 ** n]
        return power, mtype, [2 ** i * (2 if DEFENSE_CURL in mine else 1) for i in range(n, 5)]
    if effect == fam["rage"]:
        return power, mtype, [rd(s("wPlayerRageCounter")) + 2]   # (x(count + 1), the foe's hit this turn may add one)
    if effect == fam["triple_kick"]:
        return power, mtype, [1, 2, 3]
    return power, mtype, [1]


def _beat_up(r, foe):
    """Gen 2 Beat Up: one hit per party member able to fight (no status, HP left, not an egg), power 10, typeless, its
    level and its species' base Attack against the foe's species' base Defense; each a critical hit."""
    rd, s = r.rd, r.s
    base_def = (r.base.get(rd(foe)) or b"\0" * 4)[3]
    total = 0
    for j in range(min(rd(s("wPartyCount")), 6)):
        b = r.party_mon + 48 * j
        sp = rd(b)
        if not 0 < sp < 252 or rd(b + 32) or not r.u16(b + 34) or rd(s("wPartyCount") + 1 + j) == 0xFD:
            continue
        total += _calc2((r.base.get(sp) or b"\0" * 3)[2], base_def, rd(b + 31), 10, False)
    return total

"""A stored Pokémon's whole card (the window's Boîte bubble: the same fields as a team card).

A box keeps no stats (Gen 2 to 5 not even the HP): they are worked out here from the species' base stats, the
Pokémon's individual values (DVs / IVs), its effort (stat experience / EVs), its level and, from Gen 3, its nature,
as the games do when it leaves the box. Its HP are full (Gen 2 to 5 heal it on the way in; Gen 1 keeps them).
"""
import math

# a nature (0-24) raises the stat n // 5 and lowers n % 5, in this order (none when they are the same)
NATURE_ORDER = ("ATK", "DEF", "SPD", "SPC", "SPD_DEF")


def stats3(base, ivs, evs, level, nature, shedinja=False):
    """Gen 3+ stats. base / ivs / evs: (HP, attack, defence, speed, special attack, special defence).
    -> (max HP, {"ATK", "DEF", "SPD", "SPC" (special attack), "SPD_DEF" (special defence)}), the team cards' keys."""
    core = [(2 * base[i] + ivs[i] + evs[i] // 4) * level // 100 for i in range(6)]
    hp = 1 if shedinja else core[0] + level + 10
    up, down = nature // 5, nature % 5
    out = {}
    for k, key in enumerate(NATURE_ORDER):
        v = core[k + 1] + 5
        if up != down:
            v = v * 110 // 100 if k == up else v * 90 // 100 if k == down else v
        out[key] = v
    return hp, out


def stats12(base, dvs, statexp, level):
    """Gen 1 / 2 stats. base: (HP, attack, defence, speed, special) (Gen 2: then special defence, as 6 values: the
    special attack in "special"); dvs: (attack, defence, speed, special); statexp: (HP, attack, defence, speed,
    special). -> (max HP, stats: Gen 1 {"ATK", "DEF", "SPD", "SPC"}, Gen 2 also "SPD_DEF")."""
    hp_dv = (dvs[0] & 1) << 3 | (dvs[1] & 1) << 2 | (dvs[2] & 1) << 1 | dvs[3] & 1
    effort = [min(255, math.ceil(math.sqrt(e))) // 4 for e in statexp]

    def calc(b, dv, e):
        return (2 * (b + dv) + e) * level // 100

    hp = calc(base[0], hp_dv, effort[0]) + level + 10
    out = {"ATK": calc(base[1], dvs[0], effort[1]) + 5, "DEF": calc(base[2], dvs[1], effort[2]) + 5,
           "SPD": calc(base[3], dvs[2], effort[3]) + 5, "SPC": calc(base[4], dvs[3], effort[4]) + 5}
    if len(base) > 5:
        out["SPD_DEF"] = calc(base[5], dvs[3], effort[4]) + 5
    return hp, out


def u16be(raw, o):
    return raw[o] << 8 | raw[o + 1]

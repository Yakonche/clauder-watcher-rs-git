"""The agent's `./g fiche`: what a Pokémon is worth for a team strategy (Gen 3 to 5), read in memory: its stats, IVs,
EVs (and their total), nature, ability, its moves' type, category and power. Out of `state`, which every command prints.

    ./g fiche               the whole team
    ./g fiche 2             the team's second Pokémon
    ./g fiche boite [n]     a PC box's Pokémon, a line each: nature, ability, IVs, EVs (the game's current box, or box n)
    ./g fiche boite <nom>   the boxes' Pokémon of that species (or nickname): to compare two of the same species

Also what an opponent's species gives when beaten (`mark_yields`: the ENEMY line's "EV : +2 Vit").
The readers give "ivs" and "evs" in the order of the games' own structures: STATS.
"""
from functools import lru_cache

import boxes
import damage_ds
import ds_boxes
import games
import lang
from ds_layouts import PERSONAL
from ram3_base import data_table

STATS = ("PV", "Atq", "Déf", "Vit", "AtqS", "DéfS")   # (as ram3_base.NATURE_EFFECT writes them)
STAT_KEYS = ("ATK", "DEF", "SPD", "SPC", "SPD_DEF")   # a team card's "stats", in STATS' order after the HP
YIELD3 = ("hp", "attack", "defence", "speed", "special_attack", "special_defence")   # data/gen3/species.json's
EV_STAT, EV_ALL = 255, 510   # the most EVs of one stat, of all six (Gen 3 to 5)
PHYSICAL3 = {"NORMAL", "FIGHTING", "FLYING", "POISON", "GROUND", "ROCK", "BUG", "GHOST", "STEEL"}   # Gen 3: by type
CATEGORY = {"physical": "physique", "special": "spéciale", "status": "statut"}
HIDDEN_POWER = 237
VARIES = 1   # (the tables' power of a move whose power is worked out in the battle)


@lru_cache(None)
def yields3():
    """National number -> the six EVs a Gen 3 species gives (the table's "??????????" entries left out)."""
    out = {}
    for e in data_table("species"):
        n = e.get("national_dex_number") or 0
        if n and "ev_yield" in e and e.get("name", "?").strip("?？"):
            out.setdefault(n, [e["ev_yield"].get(k, 0) for k in YIELD3])
    return out


def ev_yield(reader, dex):
    """The six EVs the species gives when beaten, None when not known. DS: the ROM's base stats, 2 bits a stat."""
    if reader.gen == 3:
        return yields3().get(dex)
    files = ds_boxes.personal_files(reader.name)
    lay = PERSONAL[reader.gen]
    f = files[dex] if 0 < dex < len(files) else b""
    if len(f) < lay.offset("ev_yield") + 2:
        return None
    bits = lay.get(f, "ev_yield")
    return [bits >> 2 * k & 3 for k in range(6)]


def yield_text(evs):
    """"+2 Vit", "+1 Atq +1 Vit"; "" when it gives none or is not known."""
    return " ".join(f"+{v} {s}" for s, v in zip(STATS, evs or ()) if v)


def mark_yields(reader, st):
    """Writes in each opponent on the field what beating it gives ("ev")."""
    for e in st.get("enemies") or ([st["enemy"]] if st.get("enemy") else []):
        text = yield_text(ev_yield(reader, e.get("dex") or 0))
        if text:
            e["ev"] = text


def spoken(reader, kind, name):
    """An ability's or a nature's name in the game's language (the DS readers give the natures in English)."""
    code = "F" if games.GAMES[reader.name].get("lang") == "F" else "E"
    return (lang.names(kind, name).get(code) or name).upper() if name else "?"


def traits_text(reader, m):
    effect = m.get("nature_effect")
    return (f"nature {spoken(reader, 'natures', m.get('nature'))} ({effect or 'neutre'})"
            f" · talent {spoken(reader, 'abilities', m.get('ability'))}")


def moves_of(reader, m):
    """[(the card's move, its category "physical" / "special" / "status", its number (0: not given))]."""
    if reader.gen == 3:
        return [(mv, "status" if not mv.get("power") else "physical" if mv["type"] in PHYSICAL3 else "special",
                 HIDDEN_POWER if lang.names("moves", mv["name"]).get("E") == "HIDDEN POWER" else 0) for mv in m["moves"]]
    table = damage_ds.move_table(reader.name, "bw" if reader.gen == 5 else reader.family)
    ids = [i for i in m.get("move_ids") or [] if i]
    return [(mv, table[mid][2] if mid < len(table) else "", mid) for mv, mid in zip(m["moves"], ids)]


def move_text(reader, m, mv, category, mid):
    kind, power = mv.get("type", "?"), mv.get("power") or 0
    if mid == HIDDEN_POWER:   # (its type and power come from the IVs)
        kind, power = damage_ds.hidden_power(sum(v << 5 * k for k, v in enumerate(m["ivs"])))
        category = category if reader.gen > 3 else "physical" if kind in PHYSICAL3 else "special"
    text = f"{mv['name']} {kind}"
    if category:
        text += f" {CATEGORY[category]}"
    if category == "status":
        return text
    text += " puissance variable" if power <= VARIES else f" {power}"
    return text + (f" préc. {mv['acc']}" if 0 < (mv.get("acc") or 0) < 100 else "")


def sheet(reader, k, m):
    """A team Pokémon's sheet, three lines (`k`: its place, from 1)."""
    name = m["species"] if m["nick"].casefold() == m["species"].casefold() else f"{m['nick']} ({m['species']})"
    virus = {"infected": " · Pokérus (EV gagnés x2)", "cured": " · Pokérus guéri (EV gagnés x2)"}.get(m.get("pokerus"), "")
    values = [m["max_hp"]] + [m["stats"][s] for s in STAT_KEYS]
    rows = " | ".join(f"{s} {v} IV {iv} EV {ev}" for s, v, iv, ev in zip(STATS, values, m["ivs"], m["evs"]))
    total = sum(m["evs"])
    return [f"{k}. {name} N{m['level']} {'/'.join(m['types'])} · {traits_text(reader, m)}"
            + (f" · objet {m['item']}" if m.get("item") else "") + virus,
            f"   {rows} || EV {total}/{EV_ALL}" + (" (plein)" if total >= EV_ALL else f", reste {EV_ALL - total}"),
            "   attaques : " + (" ; ".join(move_text(reader, m, *mv) for mv in moves_of(reader, m)) or "aucune")]


def box_line(reader, m):
    """A stored Pokémon in one line."""
    sex = {0: " ♂", 1: " ♀"}.get(m.get("gender"), "")
    nick = f" « {m['nick']} »" if m.get("nick") and m["nick"].casefold() != m["species"].casefold() else ""
    ivs = " ".join(f"{s} {v}" for s, v in zip(STATS, m["ivs"]))
    evs = " ".join(f"{s} {v}" for s, v in zip(STATS, m["evs"]) if v) or "aucun"
    return (f"{m['species']} N{m['level']}{sex}{nick} · {traits_text(reader, m)} · IV {ivs} · EV {evs}"
            + (" · chromatique" if m.get("shiny") else ""))


def named(m, word):
    """The stored Pokémon's species (French or English) or nickname holds `word` (lang.key)."""
    n = boxes.species_names(m)
    return any(word in lang.key(s) for s in (m["species"], m.get("nick"), n.get("F"), n.get("E")) if s)


def box_text(reader, arg):
    """`./g fiche boite ...`."""
    got = reader.boxes()
    if not got:
        return "fiche: les boîtes du PC ne sont pas lisibles maintenant (aucune partie chargée, ou un écran s'ouvre)"
    every = got["boxes"]
    if arg and not arg.isdigit():
        word = lang.key(arg)
        rows = [f"  boîte {b + 1} place {m['slot'] + 1} : {box_line(reader, m)}" for b, box in enumerate(every)
                for m in box["mons"] if m and not m["egg"] and named(m, word)]
        return "\n".join([f"fiche: « {arg} » dans les boîtes : {len(rows)}"] + rows)
    n = int(arg) - 1 if arg else got["current"]
    if not 0 <= n < len(every):
        return f"fiche: il n'y a pas de boîte {arg} (1 à {len(every)})"
    rows = [f"  place {m['slot'] + 1} : {box_line(reader, m)}" for m in every[n]["mons"] if m and not m["egg"]]
    return "\n".join([f"fiche: boîte {n + 1} « {every[n]['name']} » : {len(rows)} Pokémon"] + rows)


def command(g, cmd):
    """The op `fiche` (server.GAME)."""
    words = str(cmd.get("arg") or "").split()
    if words and lang.key(words[0]) in ("BOITE", "BOX", "PC"):
        return box_text(g.r, " ".join(words[1:]))
    team = g.r.party()
    if not team:
        return "fiche: aucune équipe lisible maintenant (pas encore de Pokémon, ou un écran s'ouvre : réessaie)"
    if words and not (words[0].isdigit() and 1 <= int(words[0]) <= len(team)):
        return f"fiche: ./g fiche [1 à {len(team)}], ou ./g fiche boite [n ou nom d'une espèce]"
    chosen = [(k, m) for k, m in enumerate(team, 1) if not words or k == int(words[0])]
    return "\n".join([f"fiche: IV 0 à 31 (fixes) ; EV {EV_STAT} au plus par stat, {EV_ALL} en tout, 4 EV = 1 point au N100"]
                     + [line for k, m in chosen for line in sheet(g.r, k, m)])

"""The PC's boxes of the DS games (Gen 4 and 5): a stored Pokémon (`decode_box`, `box_card`), growth groups and
levels, and the storage screen's line (`touch_storage`). Split out of ram4.py, which re-exports it."""
import numpy as np

import games
import rom4
import shiny
from ds_common import form_of, gender_of, genes_of, text4, text5, unshuffle
from ds_layouts import BOX_POKEMON, PERSONAL
from reader import exp_curve


# --- the PC's boxes (`boxes()`: the window's Boîte tab; `storage_screen()`: the storage system's screen) ---------
BOX_MON = BOX_POKEMON.size   # a stored Pokémon (136 bytes): a party Pokémon without the battle values (Gen 4 and 5)
# the growth group's byte in a species' base stats (19 in Gen 4, 21 in Gen 5): growth_groups' `at`
GROWTH_AT = {gen: p.offset("growth_rate") for gen, p in PERSONAL.items()}


def decode_box(raw, gen=4):
    """The fields of one stored Pokémon (136 bytes), None when the slot holds none (all zero, checksum, species).
    Block A: OT number +4 (TID, SID); block B: IVs +0x10 (bit 30: an egg), +0x18 bit 1 female, bit 2 genderless.
    The nickname: Gen 4 codes (text4), Gen 5 plain UTF-16."""
    raw = bytes(raw)
    if not any(raw):
        return None
    got = unshuffle(raw)
    if got is None:
        return None
    pid, block = got
    a, b, c = block["A"], block["B"], block["C"]
    if not 1 <= a["species"] <= (493 if gen == 4 else 649):
        return None
    nick = text4(c["nickname"]) if gen == 4 else text5(c["nickname"])
    iv, ot = b["ivs"], a["ot_id"]
    return {"pid": pid, "species": a["species"], "item": a["held_item"], "exp": a["exp"], "nick": nick,
            "egg": bool(iv >> 30 & 1), "gender": gender_of(b), "form": form_of(b),
            "shiny": shiny.from_ids(ot, pid),
            # (the whole card: moves, PP and PP ups, IVs and EVs (HP, attack, defence, speed, special attack,
            # special defence), ability, nature: Gen 4 the personality's, Gen 5 its own byte)
            "moves": b["moves"], "pp": b["pp"], "pp_ups": b["pp_ups"],
            **genes_of(pid, block, gen)}


_personal_files = {}


def personal_files(name):
    """Each species' file of base stats in the ROM (HP, attack, defence, speed, special attack, special defence,
    two types, ...), by species number; [] when not found."""
    if name not in _personal_files:
        import balls
        out = []
        try:
            rom = rom4.Rom(games.rom_path(name))
            try:
                out = personal_in(rom, balls)
            finally:
                rom.f.close()
        except (OSError, ValueError, IndexError):
            out = []
        _personal_files[name] = out
    return _personal_files[name]


def personal_in(rom, balls):
    """personal_files' look in an open ROM: the files of the first of balls.PERSONAL's archives that holds the base
    stats (Bulbasaur's first bytes at file 1); [] when none does."""
    for path in balls.PERSONAL:
        data = rom.file(path)
        files = rom4.narc(data) if data else []
        if len(files) > 1 and bytes(files[1][:6]) == balls.SIGN3[:6]:
            return [bytes(f) for f in files]
    return []


def growth_groups(name, at):
    """Each species' experience group (Gen 3+ numbers: 0 medium fast, 1 erratic, 2 fluctuating, 3 medium slow,
    4 fast, 5 slow), from the ROM's base stats (byte `at`: 19 in Gen 4, 21 in Gen 5); [] when not found."""
    if (name, at) not in _groups:
        _groups[(name, at)] = [f[at] if len(f) > at else 0 for f in personal_files(name)]
    return _groups[(name, at)]


_groups = {}


def exp_ends(name, at, species, level):
    """The experience at this level and at the next (the team card's bar); (0, 0) when the groups are not known."""
    groups = growth_groups(name, at)
    if not 0 < species < len(groups):
        return 0, 0
    return exp_at(level, groups[species]), exp_at(level + 1, groups[species]) if level < 100 else 0


_NATURES = []


def nature_names():
    """The 25 natures' English names (data/gen3/natures.json, the games' order): lang.names gives the others."""
    if not _NATURES:
        import json
        _NATURES.extend(e["name"] for e in json.loads((games.DATA / "gen3" / "natures.json").read_text(encoding="utf-8")))
    return _NATURES


def traits(reader, m):
    """The card's ability and nature (names; ds_common.genes_of's numbers in `m`), IVs and EVs, of a Pokémon of the
    team or of a box."""
    import ram3
    nature = nature_names()[m["nature"]] if m["nature"] < len(nature_names()) else ""
    ab, known = m["ability"], reader.names.get("abilities") or []
    ability = known[ab] if 0 < ab < len(known) and known[ab] else ""
    if not ability and 0 < ab < 78:   # (the Gen 3 table's: the ROM's own list not found)
        ability = ram3.data_table("abilities")[ab]["name"]
    return {"ability": ability, "nature": nature, "nature_effect": ram3.NATURE_EFFECT.get(m["nature"], ""),
            "ivs": list(m["ivs"]), "evs": list(m["evs"])}


def box_card(reader, m, gen, level, group, types, move):
    """A stored Pokémon's team-card fields (Gen 4 / 5, decode_box's `m`): moves with PP (`move(id, pp)`: the
    reader's move line and the move's base PP, 0 when not known; max PP with the PP ups), stats worked out
    (boxmon.stats3) with full HP, ability, nature, the experience bar's ends."""
    import boxmon
    moves = []
    for mid, pp, ups in zip(m["moves"], m["pp"], m["pp_ups"]):
        if mid:
            mv, base = move(mid, pp)
            mv["max_pp"] = max(pp, base + ups * (base // 5)) if base else pp
            moves.append(mv)
    out = {"types": types, "moves": moves, "status": "", "exp": m["exp"], **traits(reader, m),
           "exp_level": exp_at(level, group), "exp_next": exp_at(level + 1, group) if level < 100 else 0}
    files = personal_files(reader.name)
    f = files[m["species"]] if m["species"] < len(files) else b""
    if len(f) >= 6:
        hp, stats = boxmon.stats3(PERSONAL[gen].get(f, "base_stats"), m["ivs"], m["evs"], level, m["nature"],
                                  shedinja=m["species"] == 292)
        out.update(hp=hp, max_hp=hp, stats=stats)
    return out


# the growth groups' numbers (Gen 3+: in the base stats) -> reader.EXP_CURVES (any other: medium fast)
GROWTH_GROUPS = {1: "erratic", 2: "fluctuating", 3: "medium_slow", 4: "fast", 5: "slow"}


def exp_at(n, group):
    """The experience a Pokémon of this group has at level n (the games' formulas; level 1 is 0)."""
    return 0 if n <= 1 else exp_curve(GROWTH_GROUPS.get(group), n)


EXP_TABLES = [[exp_at(n, gr) for n in range(1, 101)] for gr in range(6)]


def level_of(exp, group):
    """The level a stored Pokémon has (it keeps no level: its experience and its species' group give it)."""
    table = EXP_TABLES[group if 0 <= group < 6 else 0]
    return max(1, int(np.searchsorted(table, exp, side="right")))


# HeartGold / SoulSilver and Gen 5 run the storage screen (bottom screen, touch or keys) with a shared cursor helper
# (its block: a table of the cursor's places, each with its x, y on the bottom screen; the place now u8 +0xD): each
# screen has its own table, which tells the screen apart (Gen4Reader.hgss_storage, Gen5Reader.storage_screen);
# touch_storage writes the line. The mode is kept nowhere found: told by the number of the screen's step (an enum of
# the code: the same in a family's languages), by the PC menu's choice just before, remembered while the screen
# stays open and no state is loaded (load_count).
STORAGE_MODES = {"deposit": "DÉPOSER", "withdraw": "RETIRER", "move": "DÉPLACER", "items": "DÉPLACER OBJETS"}


def mon_words(m):
    """A stored Pokémon in a few words: "PIKA (PIKACHU) N.10 ♀, tient Master Ball"."""
    if not m:
        return "vide"
    if m["species"] == "?":   # (a Pokémon not known)
        return m["nick"]
    if m["egg"]:
        return "ŒUF"
    name = m["species"] if m["nick"].upper() == m["species"].upper() else f"{m['nick']} ({m['species']})"
    sex = {0: " ♂", 1: " ♀"}.get(m["gender"], "")
    return (f"{name} N.{m['level']}{sex}{' chromatique' if m['shiny'] else ''}"
            f"{', tient ' + m['item'] if m['item'] else ''}")


def load_count(emu):
    """How many states the emulator has loaded (its load methods wrapped once to count them): a screen's state
    remembered between looks is dropped when a state was loaded since."""
    if not hasattr(emu, "loads"):
        emu.loads = 0
        for meth in ("load_state", "load_bytes"):
            orig = getattr(emu, meth, None)
            if orig is not None:
                def counted(*args, _orig=orig, **kw):
                    emu.loads += 1
                    return _orig(*args, **kw)
                setattr(emu, meth, counted)
    return emu.loads


def party_mon(party, k):
    """A team Pokémon (reader's party() line) in `box_mon`'s form, None."""
    p = party[k] if party and 0 <= k < len(party) else None
    return p and {"slot": k, "species": p["species"], "nick": p["nick"], "level": p["level"], "dex": p["dex"],
                  "item": p.get("item", ""), "egg": False, "gender": None, "shiny": False}


def cursor_where(out, cursor, place, party, box):
    """touch_storage's words for the cursor's place; on the team or a box slot, out's "mon" (and "screen" on the team)
    and the cursor's row / column on the way."""
    if place == "party":
        k = cursor["party_slot"]
        out["screen"] = "party"
        out["mon"] = party_mon(party, k)
        return f"équipe, place {k + 1} (2 colonnes) : {mon_words(out['mon'])}"
    if place == "box":
        k = cursor["slot"]
        cursor.update(row=k // 6, col=k % 6)
        out["mon"] = box["mons"][k] if k < len(box["mons"]) else None
        return f"case {k + 1} (ligne {k // 6 + 1}, colonne {k % 6 + 1}) : {mon_words(out['mon'])}"
    if place == "title":
        return "titre de la boîte (gauche / droite : boîte précédente / suivante, A : menu de la boîte)"
    if place == "button":
        return f"bouton {cursor.get('name', '')}"
    return "le menu"


def touch_storage(boxes, shown, mode, cursor, party=None, menu=None, held=None, held_item=None, jump=None,
                  other=None, jump_to="go"):
    """The storage screen of HG/SS and Gen 5 read in memory: (dict, `menu:` line). `cursor`: {"index", "place": "box"
    (+ "slot") | "party" (+ "party_slot") | "title" | "button" (+ "name") | "menu"}; `menu`: {"kind", "options",
    "cursor"} of an open menu or question; `held`: the Pokémon moved (MOVE); `held_item`: the item moved (MOVE ITEMS);
    `jump`: the box picked in the box list (`jump_to` "deposit": the box a deposit goes to); `other`: what another
    screen is (no cursor on the box)."""
    box = boxes["boxes"][shown] if boxes and shown < len(boxes["boxes"]) else {"name": str(shown + 1), "mons": []}
    n = len(boxes["boxes"]) if boxes else 0
    out = {"screen": "box", "mode": mode, "box": shown, "box_name": box["name"], "cursor": cursor, "mon": None,
           "held": held, "menu": menu}
    place = cursor.get("place")
    where = cursor_where(out, cursor, place, party, box)
    filled = [f"{m['slot'] + 1} {mon_words(m)}" for m in box["mons"] if m]
    head = (f"Système de stockage{', ' + STORAGE_MODES[mode] if mode in STORAGE_MODES else ''} ; boîte {shown + 1}"
            f"{'/' + str(n) if n else ''} « {box['name']} » ({len(filled)}/30{' : ' + ', '.join(filled) if filled else ''})")
    parts = [head]
    if held:
        parts.append(f"tenu par la main : {mon_words(held)} (A le pose)")
    if held_item:
        out["held_item"] = held_item
        parts.append(f"objet tenu par la main : {held_item} (A le donne)")
    if menu:
        k, opts = menu["cursor"], menu["options"]
        out["screen"] = "question" if menu["kind"] == "question" else "menu"
        what = {"question": "question", "mon": "menu du Pokémon", "box": "menu de la boîte", "wallpaper": "fonds",
                "wallpapers": "fonds de la catégorie"}.get(menu["kind"], "menu")
        sel = f"cursor {k + 1}/{len(opts)} = {opts[k]} ; " if k is not None and 0 <= k < len(opts) else ""
        return out, (f"storage_menu ({what} : {sel}{' / '.join(opts)} ; haut / bas, A choisit, B : retour ; "
                     f"{' ; '.join(parts)}{' ; sous le menu : ' + where if place in ('box', 'party') else ''})")
    if jump is not None:
        out["screen"], out["jump"] = "box_list", jump
        name = boxes["boxes"][jump]["name"] if boxes and jump < n else str(jump + 1)
        what, go = (("boîte où déposer", "gauche / droite changent de boîte, A y dépose") if jump_to == "deposit" else
                    ("choix de la boîte", "la croix change de boîte, A pour y aller"))
        return out, (f"storage_box_list ({what} : « {name} » (boîte {jump + 1}{'/' + str(n) if n else ''}) ; {go}, "
                     f"B : retour ; {' ; '.join(parts)})")
    if other:
        out["screen"] = "other"
        return out, f"storage_other ({other} ; {' ; '.join(parts)})"
    out["screen"] = "party" if place == "party" else "box"
    return out, (f"storage ({' ; '.join(parts)} ; curseur : {where} ; croix : déplacer le curseur, A : menu du "
                 f"Pokémon ou du bouton, B : retour)")

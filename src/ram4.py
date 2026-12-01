"""Readers for the games nothing (or little) is read from yet.

`BlindReader`: a game played from the picture alone (Mystery Dungeon on GBA and DS, Gen 5): `read_state` gives the
shape the rest of the program expects, with `blind` set.

`Gen4Reader` (Diamond, Pearl, Platinum, HeartGold, SoulSilver): the map, the position, the characters, the texts,
the team, the bag and the battle's Pokémon, from main RAM (0x02000000, 4 MB); see the class. The team is also found
by its own structure (a count 1..6, then Pokémon of 236 bytes, each with a checksum over 128 encrypted bytes), the
trainer's name, money and badges a fixed distance before it.

A Gen 4 Pokémon (236 bytes): personality u32, u16 0, checksum u16; four 32-byte blocks A B C D in an order given by
((personality >> 13) & 31) % 24, each u16 word XORed with the next value >> 16 of X = X * 0x41C64E6D + 0x6073 seeded
with the checksum; then 100 bytes (status, level, HP, stats) encrypted the same way, seeded with the personality.
A: species +0, item +2, experience +8. B: moves +0 (4 x u16), PP +8 (4 x u8). C: nickname +0 (11 x u16).
"""
import collections
import json
import struct
import time

import numpy as np

import games
import lang
import mapart
import ram
import rom4

RAM0, RAM_LEN = 0x02000000, 0x400000
MON = 236
# the 24 orders of the blocks A B C D (index = ((personality >> 13) & 31) % 24)
ORDERS = ["ABCD", "ABDC", "ACBD", "ACDB", "ADBC", "ADCB", "BACD", "BADC", "BCAD", "BCDA", "BDAC", "BDCA",
          "CABD", "CADB", "CBAD", "CBDA", "CDAB", "CDBA", "DABC", "DACB", "DBAC", "DBCA", "DCAB", "DCBA"]
SINNOH_BADGES = ["Coal", "Forest", "Cobble", "Fen", "Relic", "Mine", "Icicle", "Beacon"]
# the Pokémon the Gen 3 tables do not have (387..493): English name | French name | types
GEN4 = """Turtwig|Tortipouss|Grass;Grotle|Boskara|Grass;Torterra|Torterra|Grass Ground;Chimchar|Ouisticram|Fire;
Monferno|Chimpenfeu|Fire Fighting;Infernape|Simiabraz|Fire Fighting;Piplup|Tiplouf|Water;Prinplup|Prinplouf|Water;
Empoleon|Pingoléon|Water Steel;Starly|Étourmi|Normal Flying;Staravia|Étourvol|Normal Flying;
Staraptor|Étouraptor|Normal Flying;Bidoof|Keunotor|Normal;Bibarel|Castorno|Normal Water;Kricketot|Crikzik|Bug;
Kricketune|Mélokrik|Bug;Shinx|Lixy|Electric;Luxio|Luxio|Electric;Luxray|Luxray|Electric;Budew|Rozbouton|Grass Poison;
Roserade|Roserade|Grass Poison;Cranidos|Kranidos|Rock;Rampardos|Charkos|Rock;Shieldon|Dinoclier|Rock Steel;
Bastiodon|Bastiodon|Rock Steel;Burmy|Cheniti|Bug;Wormadam|Cheniselle|Bug Grass;Mothim|Papilord|Bug Flying;
Combee|Apitrini|Bug Flying;Vespiquen|Apireine|Bug Flying;Pachirisu|Pachirisu|Electric;Buizel|Mustébouée|Water;
Floatzel|Mustéflott|Water;Cherubi|Ceribou|Grass;Cherrim|Ceriflor|Grass;Shellos|Sancoki|Water;
Gastrodon|Tritosor|Water Ground;Ambipom|Capidextre|Normal;Drifloon|Baudrive|Ghost Flying;
Drifblim|Grodrive|Ghost Flying;Buneary|Laporeille|Normal;Lopunny|Lockpin|Normal;Mismagius|Magirêve|Ghost;
Honchkrow|Corboss|Dark Flying;Glameow|Chaglam|Normal;Purugly|Chaffreux|Normal;Chingling|Korillon|Psychic;
Stunky|Moufouette|Poison Dark;Skuntank|Moufflair|Poison Dark;Bronzor|Archéomire|Steel Psychic;
Bronzong|Archéodong|Steel Psychic;Bonsly|Manzaï|Rock;Mime Jr.|Mime Jr.|Psychic;Happiny|Ptiravi|Normal;
Chatot|Pijako|Normal Flying;Spiritomb|Spiritomb|Ghost Dark;Gible|Griknot|Dragon Ground;Gabite|Carmache|Dragon Ground;
Garchomp|Carchacrok|Dragon Ground;Munchlax|Goinfrex|Normal;Riolu|Riolu|Fighting;Lucario|Lucario|Fighting Steel;
Hippopotas|Hippopotas|Ground;Hippowdon|Hippodocus|Ground;Skorupi|Rapion|Poison Bug;Drapion|Drascore|Poison Dark;
Croagunk|Cradopaud|Poison Fighting;Toxicroak|Coatox|Poison Fighting;Carnivine|Vortente|Grass;Finneon|Écayon|Water;
Lumineon|Luminéon|Water;Mantyke|Babimanta|Water Flying;Snover|Blizzi|Grass Ice;Abomasnow|Blizzaroi|Grass Ice;
Weavile|Dimoret|Dark Ice;Magnezone|Magnézone|Electric Steel;Lickilicky|Coudlangue|Normal;
Rhyperior|Rhinastoc|Ground Rock;Tangrowth|Bouldeneu|Grass;Electivire|Élekable|Electric;Magmortar|Maganon|Fire;
Togekiss|Togekiss|Normal Flying;Yanmega|Yanmega|Bug Flying;Leafeon|Phyllali|Grass;Glaceon|Givrali|Ice;
Gliscor|Scorvol|Ground Flying;Mamoswine|Mammochon|Ice Ground;Porygon-Z|Porygon-Z|Normal;
Gallade|Gallame|Psychic Fighting;Probopass|Tarinorme|Rock Steel;Dusknoir|Noctunoir|Ghost;Froslass|Momartik|Ice Ghost;
Rotom|Motisma|Electric Ghost;Uxie|Créhelf|Psychic;Mesprit|Créfollet|Psychic;Azelf|Créfadet|Psychic;
Dialga|Dialga|Steel Dragon;Palkia|Palkia|Water Dragon;Heatran|Heatran|Fire Steel;Regigigas|Regigigas|Normal;
Giratina|Giratina|Ghost Dragon;Cresselia|Cresselia|Psychic;Phione|Phione|Water;Manaphy|Manaphy|Water;
Darkrai|Darkrai|Dark;Shaymin|Shaymin|Grass;Arceus|Arceus|Normal"""
# the moves the Gen 3 tables do not have (355..467), in English
MOVES4 = """Roost;Gravity;Miracle Eye;Wake-Up Slap;Hammer Arm;Gyro Ball;Healing Wish;Brine;Natural Gift;Feint;Pluck;
Tailwind;Acupressure;Metal Burst;U-turn;Close Combat;Payback;Assurance;Embargo;Fling;Psycho Shift;Trump Card;
Heal Block;Wring Out;Power Trick;Gastro Acid;Lucky Chant;Me First;Copycat;Power Swap;Guard Swap;Punishment;
Last Resort;Worry Seed;Sucker Punch;Toxic Spikes;Heart Swap;Aqua Ring;Magnet Rise;Flare Blitz;Force Palm;Aura Sphere;
Rock Polish;Poison Jab;Dark Pulse;Night Slash;Aqua Tail;Seed Bomb;Air Slash;X-Scissor;Bug Buzz;Dragon Pulse;
Dragon Rush;Power Gem;Drain Punch;Vacuum Wave;Focus Blast;Energy Ball;Brave Bird;Earth Power;Switcheroo;Giga Impact;
Nasty Plot;Bullet Punch;Avalanche;Ice Shard;Shadow Claw;Thunder Fang;Ice Fang;Fire Fang;Shadow Sneak;Mud Bomb;
Psycho Cut;Zen Headbutt;Mirror Shot;Flash Cannon;Rock Climb;Defog;Trick Room;Draco Meteor;Discharge;Lava Plume;
Leaf Storm;Power Whip;Rock Wrecker;Cross Poison;Gunk Shot;Iron Head;Magnet Bomb;Stone Edge;Captivate;Stealth Rock;
Grass Knot;Chatter;Judgment;Bug Bite;Charge Beam;Wood Hammer;Aqua Jet;Attack Order;Defend Order;Heal Order;Head Smash;
Double Hit;Roar of Time;Spacial Rend;Lunar Dance;Crush Grip;Magma Storm;Dark Void;Seed Flare;Ominous Wind;Shadow Force"""

# --- the games' own options (`options()` of the DS readers and Mystery Dungeon: the window's Réglages tab) ---------
ROM_LANGS = {"F": "fr", "E": "en", "J": "jp"}
# an option's name in the window's two languages, by its id (the same ids and words as game_options.py, Gen 1-3,
# when the option is the same)
OPTION_NAMES = {"text_speed": ("Vitesse du texte", "Text speed"),
                "battle_scene": ("Animations de combat", "Battle animations"),
                "battle_style": ("Style de combat", "Battle style"), "sound": ("Son", "Sound"),
                "button_mode": ("Mode des boutons", "Button mode"), "frame": ("Cadre des fenêtres", "Window frame"),
                "save_before_ir": ("Sauvegarde avant l'infrarouge", "Save before IR"),
                "touch_screen": ("Écran tactile", "Touch screen"), "top_screen": ("Écran du haut", "Top screen"),
                "bottom_screen": ("Écran du bas", "Bottom screen"), "grids": ("Grille", "Grids"),
                "dungeon_speed": ("Vitesse en donjon", "Dungeon speed"),
                "far_off_pals": ("Équipiers au loin", "Far-off pals"),
                "damage_turn": ("Se tourner vers l'attaquant", "Damage turn"),
                "dpad_attack": ("Attaque à la croix", "D-pad attack"),
                "check_direction": ("Vérifier la direction", "Check direction"),
                "map": ("Carte", "Map"), "window_color": ("Couleur des fenêtres", "Window color")}
# the choices' names (French, English) of the options most games share, in the games' order
OPTION_WORDS = {"speeds": (("Lente", "Slow"), ("Moyenne", "Medium"), ("Rapide", "Fast")),
                "scenes": (("Oui", "On"), ("Non", "Off")), "styles": (("Choix", "Shift"), ("Défini", "Set")),
                "sounds": (("Stéréo", "Stereo"), ("Mono", "Mono")),
                "buttons": (("Normal", "Normal"), ("START = X", "START = X"), ("L = A", "L = A")),
                "no_yes": (("Non", "No"), ("Oui", "Yes"))}


def option_item(key, game, choices, value, images=None):
    """One line of `options()`: the option `key` (OPTION_NAMES), its label in the ROM's language, its choices
    [(the game's word, French, English)...] and the index the game has now; None when that index is not a choice
    (memory being rewritten)."""
    if not 0 <= value < len(choices):
        return None
    fr, en = OPTION_NAMES[key]
    item = {"id": key, "game": game, "fr": fr, "en": en,
            "choices": [{"game": g, "fr": f, "en": e} for g, f, e in choices], "value": int(value)}
    if images and len(images) == len(choices):
        item["images"] = list(images)
    return item


class BlindReader:
    jp = False

    def __init__(self, name, emu):
        self.name, self.emu = name, emu
        self.gen = games.GAMES[name]["gen"]
        self.console = "DS" if games.GAMES[name]["platform"] == "nds" else "GBA"

    # the game's own words for the answers and buttons the hints name (the DS ROMs here are French or English; the
    # switch question's keep button: Gen 4, Gen 5)
    WORDS = {"F": {"yes": "OUI", "no": "NON", "keep": ("Continuer le combat", "NE PAS CHANGER")},
             "E": {"yes": "YES", "no": "NO", "keep": ("Keep battling", "KEEP BATTLING")}}

    def word(self, key):
        """"yes", "no" or "keep" as this game writes it (OUI in a French game, YES in an English one)."""
        w = self.WORDS.get(games.GAMES[self.name].get("lang"), self.WORDS["E"])[key]
        return w[self.gen >= 5] if isinstance(w, tuple) else w

    def ready(self):
        return False

    def position(self):
        return "-", 0, 0

    def in_battle(self):
        return 0

    def menu(self):
        return ""

    def screen_lines(self):
        return None

    def read_state(self):
        return {"game": self.name, "gen": self.gen, "blind": True, "map": f"{self.console} : lecture à l'image",
                "map_id": "-", "x": 0, "y": 0, "facing": "?", "player": "", "rival": "", "money": 0, "badges": [],
                "dex_owned": 0, "party": [], "bag": [], "battle": 0, "screen": None, "grid": None, "menu": ""}


def text4(words):
    """A Gen 4 name (u16 codes, 0xFFFF ends it): figures from 0x121, A-Z from 0x12B, a-z from 0x145, the accented
    letters of Latin-1 from 0x15F (À) on."""
    out = ""
    for c in words:
        if c == 0xFFFF:
            break
        if 0x121 <= c <= 0x12A:
            out += chr(ord("0") + c - 0x121)
        elif 0x12B <= c <= 0x144:
            out += chr(ord("A") + c - 0x12B)
        elif 0x145 <= c <= 0x15E:
            out += chr(ord("a") + c - 0x145)
        elif 0x15F <= c <= 0x19E:
            out += chr(0xC0 + c - 0x15F)
        elif c == 0x1DE:
            out += " "
        elif c in (0x1AD, 0x1AE):
            out += ".-"[c - 0x1AD]
        else:
            out += "?"
    return out


def crypt(words, seed):
    """The u16 words XORed with the generator's stream (the same call encrypts and decrypts)."""
    out, x = [], seed & 0xFFFFFFFF
    for w in words:
        x = (x * 0x41C64E6D + 0x6073) & 0xFFFFFFFF
        out.append(w ^ (x >> 16))
    return out


def decode(raw):
    """The fields of one 236-byte Pokémon, None when it is not one (checksum, species)."""
    pid = int.from_bytes(raw[0:4], "little")
    check = int.from_bytes(raw[6:8], "little")
    words = crypt(np.frombuffer(raw[8:136], "<u2").tolist(), check)
    if sum(words) & 0xFFFF != check:
        return None
    order = ORDERS[((pid >> 13) & 31) % 24]
    block = {k: words[16 * i:16 * i + 16] for i, k in enumerate(order)}
    a, b, c = block["A"], block["B"], block["C"]
    species = a[0]
    if not 1 <= species <= 493:
        return None
    stats = crypt(np.frombuffer(raw[136:236], "<u2").tolist(), pid)
    pp = [b[4] & 0xFF, b[4] >> 8, b[5] & 0xFF, b[5] >> 8]
    return {"pid": pid, "species": species, "item": a[1], "exp": a[4] | a[5] << 16, "moves": b[0:4], "pp": pp,
            "nick": text4(c[0:11]), "status": stats[0] | stats[1] << 16, "level": stats[2] & 0xFF,
            "hp": stats[3], "max_hp": stats[4], "gender": None if b[12] & 4 else b[12] >> 1 & 1,
            "stats": {"ATK": stats[5], "DEF": stats[6], "SPD": stats[7], "SPC": stats[8], "SPD_DEF": stats[9]}}


# --- the PC's boxes (`boxes()`: the window's Boîte tab; `storage_screen()`: the storage system's screen) ---------
BOX_MON = 136   # a stored Pokémon: a party Pokémon's first 136 bytes, without the battle values (Gen 4 and 5)


def decode_box(raw, gen=4):
    """The fields of one stored Pokémon (136 bytes), None when the slot holds none (all zero, checksum, species).
    Block A: OT number +4 (TID, SID); block B: IVs +0x10 (bit 30: an egg), +0x18 bit 1 female, bit 2 genderless.
    The nickname: Gen 4 codes (text4), Gen 5 plain UTF-16."""
    raw = bytes(raw)
    if not any(raw):
        return None
    pid = int.from_bytes(raw[0:4], "little")
    check = int.from_bytes(raw[6:8], "little")
    words = crypt(np.frombuffer(raw[8:136], "<u2").tolist(), check)
    if sum(words) & 0xFFFF != check:
        return None
    order = ORDERS[((pid >> 13) & 31) % 24]
    block = {k: words[16 * i:16 * i + 16] for i, k in enumerate(order)}
    a, b, c = block["A"], block["B"], block["C"]
    if not 1 <= a[0] <= (493 if gen == 4 else 649):
        return None
    if gen == 4:
        nick = text4(c[0:11])
    else:
        nick = ""
        for w in c[0:11]:
            if w == 0xFFFF:
                break
            nick += chr(w) if 0x20 <= w < 0xE000 else "?"
    flags = b[12] & 0xFF
    iv = b[8] | b[9] << 16
    return {"pid": pid, "species": a[0], "item": a[1], "exp": a[4] | a[5] << 16, "nick": nick,
            "egg": bool(b[9] >> 14 & 1), "gender": None if flags & 4 else flags >> 1 & 1,
            "shiny": (a[2] ^ a[3] ^ pid >> 16 ^ pid & 0xFFFF) < 8,
            # (the whole card: moves, PP and PP ups, IVs and EVs (HP, attack, defence, speed, special attack,
            # special defence), ability (block A +0x15), nature: Gen 4 the personality's, Gen 5 its own byte +0x41)
            "moves": b[0:4], "pp": [b[4] & 0xFF, b[4] >> 8, b[5] & 0xFF, b[5] >> 8],
            "pp_ups": [b[6] & 0xFF, b[6] >> 8, b[7] & 0xFF, b[7] >> 8],
            "ivs": [iv >> 5 * i & 31 for i in range(6)],
            "evs": [a[8] & 0xFF, a[8] >> 8, a[9] & 0xFF, a[9] >> 8, a[10] & 0xFF, a[10] >> 8],
            "ability": a[6] >> 8, "nature": (b[12] >> 8) % 25 if gen == 5 else pid % 25}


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
                for path in balls.PERSONAL:
                    data = rom.file(path)
                    files = rom4.narc(data) if data else []
                    if len(files) > 1 and bytes(files[1][:6]) == balls.SIGN3[:6]:
                        out = [bytes(f) for f in files]
                        break
            finally:
                rom.f.close()
        except (OSError, ValueError, IndexError):
            out = []
        _personal_files[name] = out
    return _personal_files[name]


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


def box_card(reader, m, gen, level, group, types, move):
    """A stored Pokémon's team-card fields (Gen 4 / 5, decode_box's `m`): moves with PP (`move(id, pp)`: the
    reader's move line and the move's base PP, 0 when not known; max PP with the PP ups), stats worked out
    (boxmon.stats3) with full HP, ability, nature, the experience bar's ends."""
    import boxmon
    import ram3
    moves = []
    for mid, pp, ups in zip(m["moves"], m["pp"], m["pp_ups"]):
        if mid:
            mv, base = move(mid, pp)
            mv["max_pp"] = max(pp, base + ups * (base // 5)) if base else pp
            moves.append(mv)
    nature = nature_names()[m["nature"]] if m["nature"] < len(nature_names()) else ""
    ab, known = m["ability"], reader.names.get("abilities") or []
    ability = known[ab] if 0 < ab < len(known) and known[ab] else ""
    if not ability and 0 < ab < 78:   # (the Gen 3 table's: the ROM's own list not found)
        ability = ram3.data_table("abilities")[ab]["name"]
    out = {"types": types, "moves": moves, "status": "", "exp": m["exp"], "ability": ability, "nature": nature,
           "nature_effect": ram3.NATURE_EFFECT.get(m["nature"], ""),
           "exp_level": exp_at(level, group), "exp_next": exp_at(level + 1, group) if level < 100 else 0}
    files = personal_files(reader.name)
    f = files[m["species"]] if m["species"] < len(files) else b""
    if len(f) >= 6:
        hp, stats = boxmon.stats3(list(f[0:6]), m["ivs"], m["evs"], level, m["nature"], shedinja=m["species"] == 292)
        out.update(hp=hp, max_hp=hp, stats=stats)
    return out


def exp_at(n, group):
    """The experience a Pokémon of this group has at level n (the games' formulas; level 1 is 0)."""
    if n <= 1:
        return 0
    c = n ** 3
    if group == 1:   # erratic
        return (c * (100 - n) // 50 if n <= 50 else c * (150 - n) // 100 if n <= 68 else
                c * ((1911 - 10 * n) // 3) // 500 if n <= 98 else c * (160 - n) // 100)
    if group == 2:   # fluctuating
        return c * ((n + 1) // 3 + 24) // 50 if n <= 15 else c * (n + 14) // 50 if n <= 36 else c * (n // 2 + 32) // 50
    if group == 3:   # medium slow
        return 6 * c // 5 - 15 * n * n + 100 * n - 140
    return 4 * c // 5 if group == 4 else 5 * c // 4 if group == 5 else c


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
    if place == "party":
        k = cursor["party_slot"]
        out["screen"] = "party"
        out["mon"] = party_mon(party, k)
        where = f"équipe, place {k + 1} (2 colonnes) : {mon_words(out['mon'])}"
    elif place == "box":
        k = cursor["slot"]
        cursor.update(row=k // 6, col=k % 6)
        out["mon"] = box["mons"][k] if k < len(box["mons"]) else None
        where = f"case {k + 1} (ligne {k // 6 + 1}, colonne {k % 6 + 1}) : {mon_words(out['mon'])}"
    elif place == "title":
        where = "titre de la boîte (gauche / droite : boîte précédente / suivante, A : menu de la boîte)"
    elif place == "button":
        where = f"bouton {cursor.get('name', '')}"
    else:
        where = "le menu"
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


# --- the window's minimap of a DS game (full_map: Gen 1 / 3's form, built from walk_grid) -----------------------
# The 3D maps have no cheap colour per tile: one plain colour per kind of tile, by the kind of zone (its header: map
# type, Diamond / Pearl / Platinum +0x16 & 0x7F, HeartGold / SoulSilver +0x15 & 0x0F: 1 town, 2 route, 3 cave or
# dungeon, 4 building; Gen 5 zone +0x1E & 0x0F: 0 outside, 1 building, 2 gate, 3 cave; checked against the place
# names of every map of the French Platinum, Diamond, HeartGold, Black and Black 2).
DS_SPACES = {"outside": (("sol / chemin", 0x8fb56a), ("obstacle", 0x2f5a35)),
             "building": (("sol", 0xc9b48e), ("mur / meuble", 0x6f6560)),
             "cave": (("sol de grotte", 0x9c8366), ("paroi rocheuse", 0x5e4e40))}
# walk_grid's other characters: (row letter, label, colour); ice and bridges ('i', '=': walked on) are '.' in the rows
# ('=' in server.map_view is the Acro Bike's rail), with their own label and colour
DS_MARKS = {'"': ('"', "hautes herbes", 0x3f8f3a), "~": ("~", "eau", 0x3d7cc9), "i": (".", "glace", 0xbfe3ee),
            "=": (".", "pont", 0xa57c4f), ">": (">", "rebord (saut →)", 0xb48c5c),
            "<": ("<", "rebord (saut ←)", 0xb48c5c), "^": ("^", "rebord (saut ↑)", 0xb48c5c),
            "v": ("v", "rebord (saut ↓)", 0xb48c5c)}
DS_DOOR, DS_OUTSIDE = 0x8a6a4a, "hors carte"


def ds_full_map(reader, ident, grid, me, objects, dest, exits, space):
    """full_map for the DS readers, from walk_grid's tiles: {"rows", "warps", "exits", "objects", "colors", "kinds",
    "labels", "bridges", "origin"}. The part shown: outdoors the loaded pieces, elsewhere play4.map_view's (what the
    player can reach without crossing a wall, one tile around: a room's piece is mostly walls). Rows / colors / kinds
    start at "origin" (x0, y0), the part's first tile (Gen 1 / 3 have none: (0, 0)); warps, bridges, objects keep map
    coordinates: outdoors they run on over the whole matrix (Route 204 at y 672..735 in Platinum). A tile of the part
    not loaded is a space (colour 0, label "hors carte").
    ident: what the map's tiles depend on besides grid (the map), for the cache; dest(x, y): where a 'D' leads (a
    name); objects: map_objects() ('N' in the rows); exits: {"nord" / "sud" / "ouest" / "est": place};
    space: a DS_SPACES key. Also "player_icon": reader.player_icon(), the PNG of the player's head (None unknown)."""
    if not grid or me not in grid:   # (server.map_view puts '@' at the player's x, y: his row must be a whole one)
        return None
    key = (ident, space, len(grid), next(iter(grid)), hash(tuple(grid.values())))
    cached = getattr(reader, "_full_map", None)
    if not (cached and cached[0] == key and me in cached[1]):
        # (outdoors all the loaded pieces: beyond what is reached are trees, cliffs, the next routes' edges)
        useful, todo = (set(grid), []) if space == "outside" else ({me}, [me])
        while todo:
            x, y = todo.pop()
            for n in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if n not in useful and grid.get(n, "#") != "#":
                    useful.add(n)
                    todo.append(n)
        gx, gy = [p[0] for p in grid], [p[1] for p in grid]
        x0, x1 = max(min(p[0] for p in useful) - 1, min(gx), 0), min(max(p[0] for p in useful) + 1, max(gx))
        y0, y1 = max(min(p[1] for p in useful) - 1, min(gy), 0), min(max(p[1] for p in useful) + 1, max(gy))
        label = mapart.Labels()
        out_k = label(DS_OUTSIDE)
        (floor_word, floor_rgb), (wall_word, wall_rgb) = DS_SPACES[space]
        marks = {".": (".", floor_word, floor_rgb), "#": ("#", wall_word, wall_rgb), **DS_MARKS}
        look = {}   # (a character's row letter, label index, colour: only the labels used get a number)

        def seen(c):
            if c not in look:
                ch, word, rgb = marks.get(c, marks["."])
                look[c] = (ch, label(word), rgb)
            return look[c]
        rows, colours, kinds, warps, bridges = [], [], [], [], []
        # (rows / colors / kinds start at "origin": the part alone; the window and server.map_view add it back.
        # From (0, 0) the overworld's padding made a peek 60-700 KB)
        w = x1 - x0 + 1
        for y in range(y0, y1 + 1):
            row, col, kind = [" "] * w, [0] * w, [out_k] * w
            for x in range(x0, x1 + 1):
                c = grid.get((x, y))
                if c is None:
                    continue
                i = x - x0
                if c == "D":
                    name = dest(x, y)
                    warps.append((x, y, name))
                    row[i], kind[i], col[i] = "D", label(f"passage → {name}"), DS_DOOR
                    continue
                if c == "=":
                    bridges.append((x, y))
                row[i], kind[i], col[i] = look[c] if c in look else seen(c)
            rows.append("".join(row))
            colours.append(col)
            kinds.append(kind)
        base = {"rows": rows, "warps": warps, "colors": colours, "kinds": kinds, "labels": label.names,
                "bridges": bridges, "origin": (x0, y0), "box": (x0, x1, y0, y1)}
        reader._full_map = cached = (key, useful, base)
    base = cached[2]
    x0, x1, y0, y1 = base["box"]
    rows = list(base["rows"])
    shown = [o for o in objects if x0 <= o["x"] <= x1 and y0 <= o["y"] <= y1]
    for o in shown:   # (people, items and things: 'N', told apart by "objects"; map coordinates, rows from origin)
        y, x = o["y"] - y0, o["x"] - x0
        rows[y] = rows[y][:x] + "N" + rows[y][x + 1:]
    try:   # (the window draws the player's head instead of a dot: a picture missing must not lose the map)
        icon = reader.player_icon()
    except Exception:  # noqa: BLE001
        icon = None
    return {**{k: v for k, v in base.items() if k != "box"}, "rows": rows, "objects": shown, "exits": exits,
            "player_icon": icon}


def matrix_exits(width, height, ids, start, name_of):
    """{"nord" / "sud" / "ouest" / "est": place} of an outdoor matrix (the towns and routes of a DS game are pieces of
    one matrix, walked across with no door): the pieces of the player's place (those of its name joined to the piece
    `start`), and on each side the place most of the pieces beside them belong to."""
    own = name_of(ids[start])
    if not own:
        return {}
    mine, todo = {start}, [start]
    while todo:
        k = todo.pop()
        i, j = k % width, k // width
        for a, b in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            n = (j + b) * width + i + a
            if 0 <= i + a < width and 0 <= j + b < height and n not in mine and name_of(ids[n]) == own:
                mine.add(n)
                todo.append(n)
    out = {}
    for side, (a, b) in (("nord", (0, -1)), ("sud", (0, 1)), ("ouest", (-1, 0)), ("est", (1, 0))):
        count = collections.Counter()
        for k in mine:
            i, j = k % width + a, k // width + b
            if 0 <= i < width and 0 <= j < height and j * width + i not in mine:
                name = name_of(ids[j * width + i])
                if name and name != own:
                    count[name] += 1
        if count:
            out[side] = count.most_common(1)[0][0]
    return out


# --- the player's head (the minimap draws it instead of a dot) ------------------------------------------------
# {family: ((the boy, his walking sprite id), (the girl, hers))}: the head is always the walking sprite's (the
# same head on a bike, surfing, fishing...); the reader's `who(sprite id)` tells which of the two a sprite is
DS_PLAYERS = {"dp": (("lucas", 0), ("dawn", 97)), "pt": (("lucas", 0), ("dawn", 97)),
              "hgss": (("ethan", 0), ("lyra", 97)), "bw": (("hilbert", 1), ("hilda", 4)),
              "b2w2": (("nate", 231), ("rosa", 240))}
# the walking sprite's frames (32x32, in the order of their numbers): `per` frames a facing (up, down, left, right:
# every facing has its own frames, none mirrored), the first one standing; the head = the opaque rows from the
# top down to row `chin` (Gen 4's faces end on row 21, Gen 5's on row 19), then one row more (the chin / throat) cut
# to the face's width: the owner wants the chin, not the shoulders, hands or bag (ds_head)
DS_FRAMES = {4: (4, 21), 5: (3, 19)}
DS_DIRS = ("up", "down", "left", "right")


def ds_head(frame, chin):
    """The head of a standing frame (RGBA): its opaque rows from the top to row `chin`, and the row under it kept
    only within row `chin`'s opaque width (the chin / throat, not what is beside it), cut to their opaque columns;
    None for an empty frame."""
    rows = np.flatnonzero(frame[..., 3].any(1))
    if not len(rows):
        return None
    part = frame[rows[0]:max(chin + 2, rows[0] + 8)].copy()
    k = chin - rows[0]
    span = np.flatnonzero(part[k, :, 3]) if 0 <= k < len(part) - 1 else []
    if len(span):
        part[k + 1:, :span[0]] = 0
        part[k + 1:, span[-1] + 1:] = 0
    cols = np.flatnonzero(part[..., 3].any(0))
    return part[:, cols[0]:cols[-1] + 1]


def ds_heads(reader, who, walk):
    """{facing: path} of `who`'s four heads, data/icons/<game>/player/<who>-<facing>.png, written from the ROM once
    (`reader.sprite_frames(walk)`: the walking sprite's frames); {} when they cannot be made."""
    folder = games.DATA / "icons" / reader.name / "player"
    paths = {d: folder / f"{who}-{d}-h3.png" for d in DS_DIRS}   # ("-h3": the crop with the chin; older ones unused)
    if not all(p.exists() for p in paths.values()):
        from PIL import Image
        per, chin = DS_FRAMES[reader.gen]
        frames = reader.sprite_frames(walk)
        if len(frames) < 4 * per:
            return {}
        folder.mkdir(parents=True, exist_ok=True)
        for k, d in enumerate(DS_DIRS):
            head = ds_head(frames[per * k], chin)
            if head is None:
                return {}
            tmp = paths[d].with_suffix(".tmp")   # (whole files only: the window may read one meanwhile)
            Image.fromarray(np.ascontiguousarray(head), "RGBA").save(tmp, format="PNG")
            tmp.replace(paths[d])
    return {d: str(p) for d, p in paths.items()}


def ds_player_icon(reader):
    """Path of the PNG of the player's head as the game draws him now, looking where he looks; None when not known
    (not on a map). `reader.player_sprite()`: (sprite id, facing) of the player now; a sprite that is not one of the
    character's keeps the last character seen (a scene's pose)."""
    got = reader.player_sprite()
    if not got:
        return None
    gfx, facing = got
    who = reader.who(gfx) or getattr(reader, "_who", None)
    if not who or facing not in DS_DIRS:
        return None
    reader._who = who
    heads = reader.__dict__.setdefault("_heads", {})
    if who not in heads:
        walk = dict(DS_PLAYERS[reader.family])[who]
        try:
            heads[who] = ds_heads(reader, who, walk)
        except (OSError, ValueError, struct.error, IndexError, KeyError):
            heads[who] = {}
    return heads[who].get(facing)


class Gen4Reader(BlindReader):
    """Diamond / Pearl / Platinum / HeartGold / SoulSilver, read in the DS's main RAM.

    Nothing sits at a fixed address there (the game allocates everything, and each language moves the code), so
    every structure is found by its shape, then followed by its pointers:
    - the field system (the game on the map): a structure pointing to the manager of the map's characters, which
      points back to it. From it: the player and the characters (id, tile, direction), the place (map number,
      tile), the terrain of the four loaded pieces of map (32x32 tiles each: blocked or not, and a kind: tall
      grass, water, ledge, door...), and the save data (trainer, team, bag);
    - the team alone, by its own shape, when the field system is not there (battle, menus);
    - the texts: every string the game builds carries a mark (STRING_MAGIC); the ones that changed since the
      last look are what was just said;
    - a battle: the fighting Pokémon are copies of the team's, found by their species and moves.
    Names (species, moves, items, places) come from the ROM's own texts (rom4), in its language.
    Layout: the offsets of the Platinum decompilation (pret/pokeplatinum), checked on the French ROM. Diamond /
    Pearl: the same structures, the field system one pointer shorter before the terrain (found on the French
    Diamond). HeartGold / SoulSilver: the offsets of pret/pokeheartgold, checked on the French HeartGold."""
    BASE = RAM0
    STRING_MAGIC = 0xB6F8D2EC
    # FieldSystem: saveData 0x0C, task 0x10 (a script or a scene running: the player has no control),
    # location 0x1C, landDataMan 0x28, mapObjMan 0x38, runningFieldMap 0x68
    # MapObjectManager: maxObjects 0x04, objects 0x124, fieldSystem 0x128; MapObject: 0x128 bytes
    F_SAVE, F_LOC, F_LAND, F_MAN, F_RUNNING, F_MATRIX = 0x0C, 0x1C, 0x28, 0x38, 0x68, None
    # (F_LAND, F_MAN, F_RUNNING, F_LOC, F_MATRIX). HeartGold / SoulSilver (pret/pokeheartgold, checked on the French
    # HeartGold): one more pointer before the location; the map's width in pieces is read in its matrix (the
    # loader keeps the same pieces at the same place, but not the width nor the offsets)
    LAYOUTS = {"pt": (0x28, 0x38, 0x68, 0x1C, None), "dp": (0x24, 0x34, 0x64, 0x1C, None),
               "hgss": (0x2C, 0x3C, 0x6C, 0x20, 0x30)}
    M_MAX, M_OBJS, M_BACK, OBJ = 0x04, 0x124, 0x128, 0x128
    H_SIZE, H_EVENTS, H_NAME = 24, 0x10, 0x12                   # a map's header: its events file, its place
    O_ID, O_GFX, O_DIR, O_X, O_Z = 0x08, 0x10, 0x28, 0x64, 0x6C
    L_MAPS, L_WIDTH, L_OFFX, L_OFFZ = 0x90, 0xC0, 0x10C, 0x114   # LandDataManager
    LM_INDEX, LM_VALID = 0x860, 0x864                            # LoadedMap, after its 32x32 u16 attributes
    # SaveData: where the save's general block starts in it (Platinum 0x14, Diamond / Pearl 0x214: found on the
    # French Diamond by the trainer's money); HeartGold / SoulSilver: the one that gives a readable trainer name
    BODIES = {"pt": (0x14,), "dp": (0x214,), "hgss": (0x14, 0x214, 0x18, 0x10, 0x0C)}   # (SoulSilver: 0x0C seen)
    DIRS = ("up", "down", "left", "right")
    KINDS = {0x02: '"', 0x03: '"', 0x10: "~", 0x13: "~", 0x15: "~", 0x38: ">", 0x39: "<", 0x3A: "^", 0x3B: "v",
             0x5A: "^", 0x5B: "v", 0x5C: "<", 0x5D: ">", 0x20: "i",
             **{k: "D" for k in (0x5E, 0x5F, 0x62, 0x63, 0x64, 0x65, 0x67, 0x69, 0x6A, 0x6B, 0x6C, 0x6D, 0x6E, 0x6F)}}

    # stairs and passages that only work when walked into from one side: the direction to walk
    DOOR_WAY = {0x5E: "right", 0x5F: "left", 0x62: "right", 0x63: "left", 0x64: "up", 0x65: "down",
                0x6C: "right", 0x6D: "left", 0x6E: "up", 0x6F: "down"}

    def __init__(self, name, emu):
        super().__init__(name, emu)
        g = games.GAMES[name]
        self.french = g["lang"] == "F"
        code = g["header"][:3]
        self.family = "pt" if code == "CPU" else "hgss" if code in ("IPK", "IPG") else "dp"
        # the save's general block: trainer, team, bag (PKHeX's SAV4 layouts, the same as the decompilations')
        self.sv = {"pt": {"trainer": 0x68, "party": 0xA0, "bag": 0x630},
                   "dp": {"trainer": 0x64, "party": 0x98, "bag": 0x624},
                   "hgss": {"trainer": 0x64, "party": 0x98, "bag": 0x644}}[self.family]
        self.trainer = self.sv["party"] - self.sv["trainer"]
        self.layouts = [self.LAYOUTS[self.family]]
        if self.family == "hgss":
            self.OBJ = 0x12C  # (a character is 4 bytes longer there: seen on the French HeartGold)
        self.F_LAND, self.F_MAN, self.F_RUNNING, self.F_LOC, self.F_MATRIX = self.layouts[0]
        self.badge_names = ram.JOHTO_BADGES if self.family == "hgss" else SINNOH_BADGES
        self.party_at = None          # offset in main RAM of the team's first Pokémon
        self.looked = 0.0
        self.field_at = None          # address of the field system
        self.field_looked = 0.0
        self.seen = {}                # address of a string -> its text at the last look
        self.said = []                # the texts that changed at the last look
        self.choices = []             # the short texts that appeared at the last look (a menu's entries)
        self.battle_at = None
        self.headers_at = None        # offset in RAM of the table of map headers (0: not found)
        try:
            self.names = rom4.names(games.rom_path(name), g["header"])
        except Exception:  # noqa: BLE001  (names only: numbers are shown instead)
            self.names = {"species": [], "moves": [], "items": [], "places": []}
        extra = [e.split("|") for e in GEN4.replace("\n", "").split(";")]
        self.new = {387 + i: (en, fr, [t.upper() for t in types.split()]) for i, (en, fr, types) in enumerate(extra)}
        # both languages for the window: Gen 4's own species, then everything the other-language ROM names
        lang.learn("species", [fr for _, fr, _ in self.new.values()], [en for en, _, _ in self.new.values()])
        lang.learn_pair(name, self.names, rom4.names)
        self.moves4 = {355 + i: n for i, n in enumerate(MOVES4.replace("\n", "").split(";"))}
        data = games.DATA / "gen3"
        self.species = {}
        for e in json.loads((data / "species.json").read_text(encoding="utf-8")):
            n = e.get("national_dex_number") or 0
            if 1 <= n <= 386 and n not in self.species:
                self.species[n] = [t.upper() for t in e.get("types", [])]
        self.moves = json.loads((data / "moves.json").read_text(encoding="utf-8"))

    # --- memory ---------------------------------------------------------------------------------------------
    def ram(self):
        start, view = self.emu._region(RAM0)
        return view[RAM0 - start:RAM0 - start + RAM_LEN]

    def u32(self, a):
        mem = self.ram()
        o = a - RAM0
        return int(mem[o:o + 4].view("<u4")[0]) if 0 <= o <= RAM_LEN - 4 else 0

    def s32(self, a):
        v = self.u32(a)
        return v - (1 << 32) if v >> 31 else v

    def is_ptr(self, a):
        return RAM0 <= a < RAM0 + RAM_LEN - 0x1000 and a % 4 == 0

    def item_descs(self):
        """Item name -> its description in the ROM's language (the window's bag bubble)."""
        if not hasattr(self, "_item_descs"):
            names, descs = self.names.get("items") or [], self.names.get("item_descs") or []
            self._item_descs = {}
            for n, d in zip(names, descs):
                if n and d:
                    self._item_descs.setdefault(n, d)
        return self._item_descs

    def name_of(self, kind, n, default=None):
        v = self.names.get(kind) or []
        return v[n] if 0 <= n < len(v) and v[n] else (default if default is not None else f"{kind[:-1]}#{n}")

    # --- the field system -----------------------------------------------------------------------------------
    def field_ok(self, f):
        if not self.is_ptr(f):
            return False
        m = self.u32(f + self.F_MAN)
        return self.is_ptr(m) and self.u32(m + self.M_BACK) == f and 0 < self.u32(m + self.M_MAX) <= 256 \
            and self.is_ptr(self.u32(m + self.M_OBJS)) and self.is_ptr(self.u32(f + self.F_SAVE))

    def field(self):
        """Address of the field system, None when the game is not on the map (title, intro)."""
        if self.field_at and self.field_ok(self.field_at):
            return self.field_at
        self.field_at = None
        if time.time() - self.field_looked < 0.5:  # (the whole memory: not at every look)
            return None
        self.field_looked = time.time()
        w = self.ram().view("<u4")
        v = w.astype(np.int64)
        idx = np.flatnonzero((v >= RAM0) & (v < RAM0 + RAM_LEN - self.M_BACK - 4) & (v % 4 == 0))
        back = w[(v[idx] - RAM0 + self.M_BACK) // 4].astype(np.int64)
        for layout in self.layouts:
            self.F_LAND, self.F_MAN, self.F_RUNNING, self.F_LOC, self.F_MATRIX = layout
            for i in idx[back == RAM0 + 4 * idx - self.F_MAN].tolist():
                f = RAM0 + 4 * i - self.F_MAN
                if self.field_ok(f):
                    self.field_at = f
                    return f
        return None

    def busy(self):
        """A script or a scene runs (a dialogue, a character walking in): the player does not move. (Not a
        signboard's window: the player walks on and it closes.)"""
        f = self.field()
        return bool(f and self.u32(f + 0x10)) and self.signpost() is None

    # Diamond / Pearl / Platinum's signboards (a town's, a route's arrow, an info board): their window shows while
    # the player faces them, no key wanted; a step away (or A) closes it. Meanwhile the field's task runs a script:
    # its ScriptManager (magic 0x3643F; the task's +0xC) has its context at +0x38 (mode byte +1: 2 = waiting, the
    # script pointer +8) and the message's buffers at +0x44 / +0x48. A signboard's script shows the window (commands
    # 0x38 type, 0x39) then waits on it: 0x3B var (u16, just before the script pointer), or 0x3A msg (u8) var (a
    # "Trainer Tips" board: its title shows, A scrolls its text, the whole text already in the buffers; walking
    # away closes it too, before or after A). Seen in the French Diamond (Eterna Forest) and Platinum (Route 204); HeartGold / SoulSilver's
    # signs are read with A (their own script commands: not looked at).
    SCRIPT_MAGIC = 0x3643F

    def signpost(self):
        """The text of the signboard shown now ("" when unknown), None when no signboard waits."""
        if self.family == "hgss":
            return None
        f = self.field()
        task = self.u32(f + 0x10) if f else 0
        env = self.u32(task + 0xC) if self.is_ptr(task) else 0
        if not self.is_ptr(env) or self.u32(env) != self.SCRIPT_MAGIC:
            return None
        ctx, mem = self.u32(env + 0x38), self.ram()
        if not self.is_ptr(ctx) or int(mem[ctx - RAM0 + 1]) != 2:
            return None
        o = self.u32(ctx + 8) - RAM0
        if not 8 <= o < RAM_LEN - 2:
            return None

        def cmd(a):
            return int(mem[a]) | int(mem[a + 1]) << 8
        if cmd(o - 4) != 0x3B and cmd(o - 5) != 0x3A:
            return None
        for k in (0x44, 0x48):
            s = self.buf_text(self.u32(env + k) - RAM0)
            if s:
                return s
        return ""

    def sign_note(self, text):
        """What `state` / `text` say of a signboard shown now."""
        shown = " / ".join(line.strip() for line in text.replace("\f", "\n").split("\n") if line.strip())
        return (f"panneau : \"{shown}\" (un panneau, affiché tant que tu es face à lui : rien à presser, walk / goto "
                f"continuent et le ferment)" if shown else
                "panneau (affiché tant que tu es face à lui, texte sur l'image : rien à presser, walk / goto continuent)")

    def on_map(self):
        """The player walks the map now (not in a battle, a menu or another screen)."""
        f = self.field()
        return bool(f and self.u32(f + self.F_RUNNING) and self.player())

    def objects(self):
        """The map's characters: (local id, sprite, x, z, direction); the player has the id 255."""
        f = self.field()
        if not f:
            return []
        m = self.u32(f + self.F_MAN)
        objs, n, out = self.u32(m + self.M_OBJS), min(self.u32(m + self.M_MAX), 128), []
        mem = self.ram()
        for k in range(n):
            o = objs + self.OBJ * k - RAM0
            if o < 0 or o + self.OBJ > RAM_LEN:
                break
            w = mem[o:o + 0x70].view("<u4")
            if int(w[0]) & 1:
                out.append((int(w[self.O_ID // 4]), int(w[self.O_GFX // 4]), int(w[self.O_X // 4]), int(w[self.O_Z // 4]),
                            int(w[self.O_DIR // 4])))
        return out

    def player(self):
        return next((o for o in self.objects() if o[0] == 255), None)

    def people(self, objs):
        """The tiles of the characters in the way: HeartGold / SoulSilver's walking Pokémon (id 253, behind the
        player) is not one (the player walks into it and they swap places)."""
        return {(o[2], o[3]) for o in objs if o[0] != 255 and not (o[0] == 253 and self.family == "hgss")}

    # the map objects that are no character, by their sprite (MapObject +0x10), the same numbers in the five games.
    # Found in the events files (the item balls carry the item scripts 7000+, the HM obstacles the common scripts
    # 10000 Cut, 10001 Rock Smash, 10002 Strength: Oreburgh Mine's rocks, Victory Road's boulders) and seen on the
    # pictures (Platinum: Route 204's balls, its Cut tree, its signs 93 / 94; Oreburgh's 182; Diamond: Twinleaf's town
    # sign 91 and mailboxes 92). Berry soil and Apricorn trees: their sprite follows their state (HeartGold Route
    # 29's Apricorn tree: 262 in the file, 266 in RAM): known by their script, 2800 (MapObject +0x20, the same place
    # in the five games)
    ITEM_GFX = {87: "Poké Ball"}
    # (games.THINGS keys: the names and the window's drawings)
    THING_GFX = {84: "boulder", 85: "rock", 86: "cut"}
    THING_GFX_DPPT = {91: "sign", 92: "mailbox", 93: "sign", 94: "sign", 118: "snowball", 182: "decor"}
    O_SCRIPT, BERRY_SCRIPT = 0x20, 2800
    # Berry soil (D/P/Pt) and Apricorn trees (HG/SS, which have no berry soil: berries grow in the Berry Pots there)
    # are the objects with script 2800; their number is the object's first data word (MapObject +0x38 = the events
    # file's object +0x0E): D/P/Pt patches 0..117 (sprite 100 in the events files, drawn by the patch's berry and
    # stage), HG/SS trees 0..30 (sprite 262 the bare tree, 263..269 while it bears its Apricorn).
    # - Patches: 128 of 14 bytes in the save's general block (+0x20C4 Platinum, +0x1E84 Diamond / Pearl; French and
    #   English alike; a new game's patches all bear berries). Berry +0 (1..64: item 148 + n), stage +1 (0 none,
    #   1 planted, 2 sprouted, 3 taller, 4 flowering, 5 berries), minutes to the next stage +2 (stage 5: until the
    #   berries fall; the plant then sprouts again, stage 2, regrowth count +6 one more), minutes into the hour +4
    #   (at 60 the hourly moisture check), berries it gives +8 (set when it ripens), moisture +0xA (0..100), yield
    #   points +0xB (5 a cycle, one less at each hourly check that finds the soil already dry: 3 points ripened into
    #   3 Cheri Berries, 0 into 2), mulch +0xC (1..4 = item 94 + n: Growth, Damp, Stable, Gooey), +0xD 1 on the
    #   loaded map (only those count their minutes). Picking clears the 14 bytes. Seen by writing them in
    #   Platinum's Floaroma Town (patches 0, 1) and letting the game run.
    # - The soil the game draws: moisture 0 dry (pale), 1..50 damp, 51..100 wet (dark). "water" = no longer wet: the
    #   yield is lost only while dry, but a damp soil dries within hours.
    # - Apricorn trees: 4 bytes each from the general block's +0x2064 (HeartGold, SoulSilver, French and English):
    #   byte 0 is 1 while its Apricorn hangs there (0 once picked, until the next day; any other value: none, the
    #   game says so), byte 1 1 before picking (0 after; not read). The tree's colour is fixed: APRICORN_COLOURS[tree]
    #   (a table in arm9, the same 31 bytes in the four ROMs), 1..7 = item 484 + n (Red, Yellow, Blue, Green, Pink,
    #   White, Black Apricorn; sprites 263..269 in that order).
    O_DATA = 0x38
    BERRY_PATCHES = {"pt": 0x20C4, "dp": 0x1E84}
    BERRY_STAGES = {1: "planted", 2: "sprouted", 3: "taller", 4: "flowering"}
    BERRY_WET = 51
    APRICORN_TREES = 0x2064
    APRICORN_COLOURS = bytes.fromhex("07050204030404050705070403010307060405040207010404020306010206")
    # Trainers (full_map's "trainer": "new" / "beaten"): a person whose script (MapObject +0x20) is a trainer's,
    # 3000 + n - 1, or 5000 + n - 1 for the second one of a double-battle pair (the same trainer n, so the same flag:
    # pokeplatinum Script_GetTrainerID; Route 204's Twins 3014 / 5014). Gym leaders, rivals and story battles have
    # their map's own scripts: no key. Beaten = the save's event flag 1360 + n, in the flag array that follows the
    # variables (VARS_AT + 288 u16, HG/SS 368: PKHeX's EventFlag), the same in the five games, French and English.
    # Seen: Platinum Route 204, trainer 13 (script 3012) beaten: its flag cleared, talking to it starts the battle
    # (1372 cleared: no battle); Pearl the same; SoulSilver Route 37, Beauties 679 / 680 beaten (foes' HP written to
    # 0): flags 2039 and 2040 set. A Vs. Seeker / phone rematch leaves the flag set ("beaten", as wanted).
    TRAINER_SCRIPTS = ((3000, 4000), (5000, 6000))
    FLAGS_AT = {"dp": 0xFDC, "pt": 0xFEC, "hgss": 0x10C4}
    TRAINER_FLAG0 = 1360

    def trainer_state(self, script, g):
        """"new" / "beaten" for a person with this script (the general block at g), None when no trainer's."""
        for lo, hi in self.TRAINER_SCRIPTS:
            if lo <= script < hi:
                n = self.TRAINER_FLAG0 + script - lo + 1
                return "beaten" if int(self.ram()[g + self.FLAGS_AT[self.family] + n // 8]) >> (n % 8) & 1 else "new"
        return None

    def berry_object(self, n, gfx, g):
        """The state of berry patch (D/P/Pt) or Apricorn tree (HG/SS) number n (its object's first data word; gfx its
        sprite) in the general block at g: full_map's berry fields {"berry": the fruit's name ("" none), "state":
        "empty" / "growing" / "ripe" / "picked", "stage", "water", "moisture" (0..100), "hours" (to the next stage,
        or until the berries fall), "count" (ripe), "mulch" (its name), "picked"}; None when not known."""
        mem = self.ram()
        if self.family == "hgss":
            colour = self.APRICORN_COLOURS[n] if 0 <= n < len(self.APRICORN_COLOURS) else gfx - 262
            if not 1 <= colour <= 7:
                return None
            name = self.name_of("items", 484 + colour, "")
            if int(mem[g + self.APRICORN_TREES + 4 * n]) == 1:
                return {"berry": name, "state": "ripe", "count": 1}
            return {"berry": name, "state": "picked", "picked": True}
        if not 0 <= n < 128:
            return None
        e = mem[g + self.BERRY_PATCHES[self.family] + 14 * n:][:14].tobytes()
        berry, stage, minutes, mulch = e[0], e[1], e[2] | e[3] << 8, e[0xC]
        out = {"mulch": self.name_of("items", 94 + mulch, "")} if 1 <= mulch <= 4 else {}
        if not 1 <= berry <= 64 or not 1 <= stage <= 5:
            return {"berry": "", "state": "empty", **out}
        out = {"berry": self.name_of("items", 148 + berry, ""), "hours": round(minutes / 60, 1), **out}
        if stage == 5:
            return {**out, "state": "ripe", "count": e[8]}
        return {**out, "state": "growing", "stage": self.BERRY_STAGES[stage], "water": e[0xA] < self.BERRY_WET,
                "moisture": e[0xA]}

    def berry_what(self, b):
        """A berry object in French, for play4.map_view's "choses": "Baie Oran : 3 baies à cueillir (tombent dans
        ~11.5 h)", "Baie Ceriz en fleur, sol sec : à arroser (Chobidou), stade suivant dans ~2 h", "terreau meuble
        vide", "Noigrumier (Noigrume Ver) déjà cueilli aujourd'hui"."""
        what = f"Noigrumier ({b['berry']})" if self.family == "hgss" else b["berry"]
        if b["state"] == "empty":
            out = "terreau meuble vide (on peut y planter une baie)"
        elif b["state"] == "picked":
            out = f"{what} déjà cueilli aujourd'hui (repousse demain)"
        elif b["state"] == "ripe" and self.family == "hgss":
            out = f"{what} : un Noigrume à cueillir"
        elif b["state"] == "ripe":
            out = (f"{what} : {b['count']} baie{'s' if b['count'] > 1 else ''} à cueillir"
                   f" (tombent dans ~{b['hours']:g} h)")
        else:
            stage = {"planted": "plantée", "sprouted": "pousse", "taller": "grandit", "flowering": "en fleur"}
            soil = "sol sec" if not b["moisture"] else "sol humide" if b["water"] else "sol mouillé"
            out = (f"{what} {stage[b['stage']]}, {soil}" + (" : à arroser (Chobidou)" if b["water"] else "")
                   + f", stade suivant dans ~{b['hours']:g} h")
        return out + (f", {b['mulch']}" if b.get("mulch") else "")

    def map_objects(self, detail=False):
        """The map's objects now, the player left out: [{"x", "y", "kind": "person" | "item" | "thing" | "berry",
        "facing": "up" | "down" | "left" | "right" | None}] (full_map's "objects"; facing: a person's only; a berry
        patch / Apricorn tree also has berry_object's fields). detail: also "what", a thing's or an item's French name
        (play4.map_view, which lists people, items and things only: there a berry object is a "thing" whose "what"
        says its state). HeartGold / SoulSilver's walking Pokémon (id 253) is the player's own: left out, as in
        `people`. A trainer (a person with a trainer's script) also has "trainer": "new" (not beaten yet: it
        battles when it sees the player or is spoken to) or "beaten" (trainer_state)."""
        f = self.field()
        if not f:
            return []
        m = self.u32(f + self.F_MAN)
        objs, n, out = self.u32(m + self.M_OBJS), min(self.u32(m + self.M_MAX), 128), []
        mem = self.ram()
        things = self.THING_GFX if self.family == "hgss" else {**self.THING_GFX, **self.THING_GFX_DPPT}
        general = []   # (the save's general block, looked for once a call and only on a map with berries or trainers)
        for k in range(n):
            o = objs + self.OBJ * k - RAM0
            if o < 0 or o + self.OBJ > RAM_LEN:
                break
            w = mem[o:o + 0x70].view("<u4")
            oid, gfx, way, x, z = (int(w[a // 4]) for a in (self.O_ID, self.O_GFX, self.O_DIR, self.O_X, self.O_Z))
            if not int(w[0]) & 1 or oid == 255 or (oid == 253 and self.family == "hgss"):
                continue
            if int(w[self.O_SCRIPT // 4]) == self.BERRY_SCRIPT:
                if not general:
                    general.append(self.general())
                b = self.berry_object(int(w[self.O_DATA // 4]), gfx, general[0]) if general[0] is not None else None
                if b:
                    d = {"x": x, "y": z, "kind": "berry", "facing": None, **b}
                    out.append({**d, "kind": "thing", "what": self.berry_what(b)} if detail else d)
                    continue
            if gfx in self.ITEM_GFX:
                kind, what = "item", self.ITEM_GFX[gfx]
            elif gfx in things or int(w[self.O_SCRIPT // 4]) == self.BERRY_SCRIPT:
                kind, what = "thing", None
            else:
                kind, what = "person", None
            d = {"x": x, "y": z, "kind": kind, "facing": self.DIRS[way] if kind == "person" and 0 <= way < 4 else None}
            if kind == "thing":   # (named: "what" / "what_en", "thing" the key; a berry patch not read: "baies")
                d.update(games.thing(things.get(gfx)) or ({"what": "baies"} if detail else {}))
            if detail and what:
                d["what"] = what
            script = int(w[self.O_SCRIPT // 4])
            if kind == "person" and 3000 <= script < 6000:
                if not general:
                    general.append(self.general())
                state = self.trainer_state(script, general[0]) if general[0] is not None else None
                if state:
                    d["trainer"] = state
            out.append(d)
        return out

    def map_id(self):
        f = self.field()
        loc = self.u32(f + self.F_LOC) if f else 0
        return self.u32(loc) if self.is_ptr(loc) else -1

    def headers(self):
        """Offset in RAM of the table of map headers (the game's own code, always there): 24 bytes per map, with
        the number of its events file (+0x10), which is nearly always the map's own number; the table is the
        place where 48 such numbers in a row count up from 0. One map comes before that place (three in HeartGold /
        SoulSilver): seen with Route 201 = map 342 in Platinum, and with the maps' matrix numbers in HeartGold."""
        if self.headers_at is None:
            self.headers_at = 0
            v = np.frombuffer(self.ram()[:0x200000].tobytes(), "<u2")
            n = 48
            ok = np.zeros(len(v) - 12 * n, np.int32)
            for i in range(n):
                ok += v[12 * i:12 * i + len(ok)] == i
            best = int(np.argmax(ok))
            if ok[best] >= n - 8:
                self.headers_at = 2 * best - self.H_EVENTS - self.H_SIZE * (3 if self.family == "hgss" else 1)
        return self.headers_at

    def place(self, map_id):
        """The name of the place a map belongs to ("" when unknown), from the ROM's own list of places."""
        at = self.headers()
        if not at or not isinstance(map_id, int) or not 0 <= map_id < 1024:
            return ""
        sec = int(self.ram()[at + self.H_SIZE * map_id + self.H_NAME])
        v = self.names.get("places") or []
        return v[sec] if 0 < sec < len(v) and v[sec] else ""

    def seamless(self, before, after):
        """Zone `before` -> `after` is walked across with no door (a town and its route, the coordinates go on): both
        are on the overworld's matrix, number 0 (Diamond / Pearl / Platinum: the u16 at +2 of their headers; HeartGold /
        SoulSilver: at +4, after the wild encounters' and area data's bytes and a u16 of bits (pret/pokeheartgold
        MapHeader.matrixId; Johto's and Kanto's towns and routes 0, a house, a Center, the Sprout Tower their own).
        A house's floors, Lake Verity, a cave have their own)."""
        at = self.headers()
        if not at or not all(isinstance(m, int) and 0 <= m < 1024 for m in (before, after)):
            return False
        mem, k = self.ram(), 4 if self.family == "hgss" else 2
        return all(int(mem[at + self.H_SIZE * m + k:at + self.H_SIZE * m + k + 2].view("<u2")[0]) == 0 for m in (before, after))

    def position(self):
        p = self.player()
        return (self.map_id(), p[2], p[3]) if p else ("-", 0, 0)

    def facing(self):
        p = self.player()
        return self.DIRS[p[4]] if p and 0 <= p[4] < 4 else "?"

    # --- the player's head (ds_player_icon) -----------------------------------------------------------------
    def player_icon(self):
        """Path of the PNG of the player's head now (ram4.ds_player_icon), None off the map."""
        return ds_player_icon(self)

    def player_sprite(self):
        """(sprite id, facing) of the player now (MapObject +0x10, +0x28), None off the map."""
        p = self.player()
        return (p[1], self.DIRS[p[4]]) if p and 0 <= p[4] < 4 else None

    def sprite_files(self):
        """(archive path, {sprite id: file}) of the overworld sprites (rom4.overworld), read once."""
        if not hasattr(self, "_sprite_files"):
            try:
                self._sprite_files = rom4.overworld(games.rom_path(self.name), self.family)
            except (OSError, ValueError, struct.error):
                self._sprite_files = (None, {})
        return self._sprite_files

    def sprite_frames(self, gfx):
        """The frames (RGBA arrays) of a sprite id, by their numbers; [] when unknown."""
        archive, table = self.sprite_files()
        return rom4.sprite(games.rom_path(self.name), archive, table[gfx])[1] if gfx in table else []

    def who(self, gfx):
        """Which character a sprite id draws (DS_PLAYERS' names), None when no player's. The walking ones are known;
        the others (bike, surf, fishing, contests, poses) by their textures' names: "hero" / "hiro" / "boy01" for
        the boy (and Platinum's pl_whelo), "heroine" / "hiroine" / "girl01" for the girl (pl_cycheroine,
        swimhero...; read once a sprite)."""
        (boy, walk_m), (girl, walk_f) = DS_PLAYERS[self.family]
        if gfx in (walk_m, walk_f):
            return boy if gfx == walk_m else girl
        named = self.__dict__.setdefault("_sprite_who", {})
        if gfx not in named:
            named[gfx] = None
            archive, table = self.sprite_files()
            try:
                name = rom4.sprite(games.rom_path(self.name), archive, table[gfx])[0] if gfx in table else ""
            except (OSError, ValueError, struct.error, IndexError):
                name = ""
            if any(w in name for w in ("heroine", "hiroine", "girl01")):
                named[gfx] = girl
            elif any(w in name for w in ("hero", "hiro", "whelo", "boy01")):
                named[gfx] = boy
        return named[gfx]

    # --- terrain --------------------------------------------------------------------------------------------
    def land(self):
        """(pieces, width of the map in pieces, offset x, offset z): `pieces` = {index in the map's matrix:
        32x32 attributes (u16: bit 15 = blocked, low byte = kind)} of the loaded pieces."""
        f = self.field()
        man = self.u32(f + self.F_LAND) if f else 0
        if not self.is_ptr(man):
            return {}, 1, 0, 0
        mem, pieces = self.ram(), {}
        for k in range(4):
            p = self.u32(man + self.L_MAPS + 4 * k)
            if self.is_ptr(p) and self.u32(p + self.LM_VALID) == 1 and 0 <= self.s32(p + self.LM_INDEX) < 4096:
                pieces[self.s32(p + self.LM_INDEX)] = mem[p - RAM0:p - RAM0 + 0x800].view("<u2").reshape(32, 32)
        if self.F_MATRIX is not None:
            matrix = self.u32(f + self.F_MATRIX)
            width = int(mem[matrix - RAM0]) if self.is_ptr(matrix) else 1
            return pieces, max(1, min(width, 64)), 0, 0
        width = self.s32(man + self.L_WIDTH)
        offx, offz = self.s32(man + self.L_OFFX), self.s32(man + self.L_OFFZ)
        if not (0 <= offx < 4096 and 0 <= offz < 4096):
            offx = offz = 0
        return pieces, max(1, min(width, 64)), offx, offz

    def tile(self, land, x, z):
        """Attributes of the tile (x, z), None when its piece of map is not loaded."""
        pieces, width, offx, offz = land
        x, z = x - offx, z - offz
        if x < 0 or z < 0 or x // 32 >= width:
            return None
        piece = pieces.get((z // 32) * width + x // 32)
        return None if piece is None else int(piece[z % 32, x % 32])

    # --- the warp events (which door / stairs tiles lead somewhere) -------------------------------------------------
    # A door or stairs tile only works where the map's events file has a warp: the game looks the warp up at the tile
    # (or, walking into a blocked door or an edge from the tile before it, at that tile), and nothing happens where
    # there is none. Seen in Platinum: the Global Terminal's 3x3 pads have their warp in the middle only (a step onto
    # another pad tile: nothing), a 2-tile exit mat with one warp (down from the other tile: blocked), Canalave Gym's
    # lifts (stairs tiles, no warp). The ROM's events files: the warps (12 bytes: x, z, map, warp) after the bg events
    # (20 bytes) and the objects (32), then the coordinate triggers (16 bytes: script, x, z, width, height): a script
    # may warp from those, their tiles are kept.
    EVENTS = {"pt": "fielddata/eventdata/zone_event.narc", "dp": "fielddata/eventdata/zone_event_release.narc",
              "hgss": "a/0/3/2"}
    H_MATRIX = {"pt": 2, "dp": 2, "hgss": 4}   # (a map header's matrix, as in `seamless`)
    STEPS = {"right": (1, 0), "left": (-1, 0), "up": (0, -1), "down": (0, 1)}

    def warp_tiles(self):
        """({warp tile: the map it leads to}, trigger tiles) of the current map; on the overworld (matrix 0, see
        `seamless`) of all its maps (they share its coordinates: the loaded pieces show the next towns' and routes'
        doors). None when not known (then every door tile is kept). (A building's maps can share a matrix too, each
        with its own warps: Hearthome's look-alike rooms; there only the current map's count.)"""
        m, at = self.map_id(), self.headers()
        if not at or not isinstance(m, int) or not 0 <= m < 1024:
            return None
        mem, k = self.ram(), self.H_MATRIX[self.family]

        def u16(a):
            return int(mem[a:a + 2].view("<u2")[0])
        mx = u16(at + self.H_SIZE * m + k)
        if getattr(self, "_warp_tiles", (None,))[0] == (mx, m if mx else None):
            return self._warp_tiles[1]
        try:
            if getattr(self, "_events", None) is None:
                rom = rom4.Rom(games.rom_path(self.name))
                self._events = rom4.narc(rom.file(self.EVENTS[self.family]) or b"")
        except (OSError, ValueError):
            self._events = []
        events, warps, triggers = self._events, {}, set()
        if not events:
            return None
        for n in range(1024):   # (the table ends where the headers stop naming an events file)
            ev = u16(at + self.H_SIZE * n + self.H_EVENTS) if at + self.H_SIZE * (n + 1) <= RAM_LEN else 0xFFFF
            if ev >= len(events):
                break
            if u16(at + self.H_SIZE * n + k) != mx or (mx and n != m):
                continue
            f = events[ev]
            try:
                o = 4 + 20 * int.from_bytes(f[0:4], "little")
                o += 4 + 32 * int.from_bytes(f[o:o + 4], "little")
                count = int.from_bytes(f[o:o + 4], "little")
                # (a warp: x, z, the map it leads to, its warp there)
                warps.update({struct.unpack_from("<HH", f, o + 4 + 12 * i):
                              struct.unpack_from("<H", f, o + 8 + 12 * i)[0] for i in range(min(count, 256))})
                o += 4 + 12 * count
                for i in range(min(int.from_bytes(f[o:o + 4], "little"), 256) if o + 4 <= len(f) else 0):
                    _, x, z, w, h = struct.unpack_from("<5H", f, o + 4 + 16 * i)
                    triggers |= {(x + a, z + b) for a in range(min(w, 64)) for b in range(min(h, 64))}
            except struct.error:
                continue
        self._warp_tiles = ((mx, m if mx else None), (warps, triggers))
        return self._warp_tiles[1]

    def door_used(self, t, x, z, doors):
        """A door / stairs tile (attributes t) leads somewhere: a warp on it, on the tile it is walked onto from
        (its way), or, for a blocked one (walked into), beside it; or a coordinate trigger on it."""
        warps, triggers = doors
        if (x, z) in warps or (x, z) in triggers:
            return True
        way = self.STEPS.get(self.DOOR_WAY.get(t & 0xFF))
        if way and (x - way[0], z - way[1]) in warps:
            return True
        return bool(t >> 15) and any((x + a, z + b) in warps for a, b in self.STEPS.values())

    def door_dest(self, t, x, z, doors):
        """The map a door / stairs tile leads to, by the warp `door_used` finds for it; None: none (a trigger's)."""
        warps = doors[0]
        if (x, z) in warps:
            return warps[(x, z)]
        way = self.STEPS.get(self.DOOR_WAY.get(t & 0xFF))
        if way and (x - way[0], z - way[1]) in warps:
            return warps[(x - way[0], z - way[1])]
        near = [(x + a, z + b) for a, b in self.STEPS.values() if (x + a, z + b) in warps] if t >> 15 else []
        return warps[near[0]] if near else None

    def cell(self, land, x, z, doors=None):
        """One character for a tile: # blocked, . free, " tall grass, ~ water, D door or stairs, <>^v ledge (the
        way it is jumped), ? not loaded. doors (`warp_tiles`): a door tile no warp uses is no door."""
        t = self.tile(land, x, z)
        if t is None:
            return "?"
        kind = self.KINDS.get(t & 0xFF)
        if kind == "D" and doors and not self.door_used(t, x, z, doors):
            return "#" if t >> 15 else "."
        if kind in ("~", "D"):  # (a house's door is a blocked tile: it is entered by walking into it)
            return kind
        if kind and kind in "<>^v":   # (a ledge has the collision bit too: walked into its way, it is jumped)
            return kind
        if t >> 15:
            return "#"
        return kind or "."

    def walk_grid(self):
        """({(x, z): character} of every loaded tile, the characters' tiles, (x, z) of the player, {(x, z):
        direction} of the doors that are entered one way only)."""
        land = self.land()
        pieces, width, offx, offz = land
        grid, ways, doors = {}, {}, self.warp_tiles()
        for index, piece in pieces.items():
            bx, bz = (index % width) * 32 + offx, (index // width) * 32 + offz
            for dz in range(32):
                for dx in range(32):
                    c = grid[(bx + dx, bz + dz)] = self.cell(land, bx + dx, bz + dz, doors)
                    way = self.DOOR_WAY.get(int(piece[dz, dx]) & 0xFF)
                    if way and c == "D":
                        ways[(bx + dx, bz + dz)] = way
        objs = self.objects()
        me = next(((o[2], o[3]) for o in objs if o[0] == 255), None)
        return grid, self.people(objs), me, ways

    def grid(self, rx=7, rz=5):
        """The tiles around the player, one line per row (north first)."""
        p = self.player()
        if not p:
            return None
        land = self.land()
        if not land[0]:
            return None
        npcs, doors = self.people(self.objects()), self.warp_tiles()
        rows = []
        for z in range(p[3] - rz, p[3] + rz + 1):
            rows.append("".join("@" if (x, z) == (p[2], p[3]) else "N" if (x, z) in npcs
                                else self.cell(land, x, z, doors) for x in range(p[2] - rx, p[2] + rx + 1)))
        return rows

    # --- the window's minimap -------------------------------------------------------------------------------------
    MATRICES = {"pt": "fielddata/mapmatrix/map_matrix.narc", "dp": "fielddata/mapmatrix/map_matrix.narc",
                "hgss": "a/0/4/1"}

    def zone_space(self, m):
        """"outside" / "building" / "cave" (ram4.DS_SPACES) of a map, by its header's map type."""
        at = self.headers()
        if not at or not isinstance(m, int) or not 0 <= m < 1024:
            return "outside"
        b = int(self.ram()[at + self.H_SIZE * m + (0x15 if self.family == "hgss" else 0x16)])
        return {3: "cave", 4: "building"}.get(b & 0x0F if self.family == "hgss" else b & 0x7F, "outside")

    def matrix_maps(self, mx):
        """(width, height, the map of each piece) of the ROM's matrix mx; None when it names no map per piece (a
        building's). A matrix: u8 width, u8 height, u8 has maps, u8 has heights, u8 length of its name, the name,
        then u16 maps (checked: Platinum's Route 204 and HeartGold's Route 29 at the player's piece)."""
        if not hasattr(self, "_matrices"):
            try:
                self._matrices = rom4.narc(rom4.Rom(games.rom_path(self.name)).file(self.MATRICES[self.family]) or b"")
            except (OSError, ValueError):
                self._matrices = []
        f = self._matrices[mx] if 0 <= mx < len(self._matrices) else b""
        if len(f) < 5 or not f[2] or not f[0] * f[1] or 5 + f[4] + 2 * f[0] * f[1] > len(f):
            return None
        return f[0], f[1], struct.unpack_from(f"<{f[0] * f[1]}H", f, 5 + f[4])

    def exits(self, m, x, z):
        """{"nord" / "sud" / "ouest" / "est": place} beside the player's place on the overworld (matrix 0, see
        `seamless`); {} elsewhere (rooms and caves are left by their doors)."""
        at = self.headers()
        if not at or not isinstance(m, int) or not 0 <= m < 1024:
            return {}
        k = at + self.H_SIZE * m + self.H_MATRIX[self.family]
        if int(self.ram()[k:k + 2].view("<u2")[0]):
            return {}
        key = (m, x // 32, z // 32)
        if getattr(self, "_exits", (None,))[0] != key:
            got = self.matrix_maps(0)
            start = (z // 32) * got[0] + x // 32 if got else -1
            self._exits = (key, matrix_exits(got[0], got[1], got[2], start, lambda n: self.place(n) if n else "")
                           if got and 0 <= start < len(got[2]) and 0 <= x // 32 < got[0] else {})
        return self._exits[1]

    def full_map(self):
        """The window's minimap (ram4.ds_full_map): walk_grid's tiles, where each door leads (the place of the map
        its warp names), the map's objects, the places beside it on the overworld. None off the map."""
        grid, _, me, _ = self.walk_grid()
        if not grid or me is None:
            return None
        m, doors, land = self.map_id(), self.warp_tiles(), []

        def dest(x, z):
            if not land:
                land.append(self.land())
            t = self.tile(land[0], x, z)
            d = self.door_dest(t, x, z, doors) if doors and t is not None else None
            if d is None:
                return "scène du jeu" if doors and (x, z) in doors[1] else "lieu inconnu"
            # (HeartGold's 0xFFF: back to the map the player came from, seen on a Goldenrod house's mat)
            return self.place(d) or ("sortie (carte précédente)" if d >= 0xFFF else f"carte {d}")
        return ds_full_map(self, m, grid, me, self.map_objects(), dest, self.exits(m, *me), self.zone_space(m))

    # --- texts ----------------------------------------------------------------------------------------------
    def look_texts(self):
        """The texts the game built since the last call (what was just said or shown), newest last."""
        mem = self.ram()
        w = mem.view("<u4")
        now, changed, small = {}, [], []
        for i in np.flatnonzero(w == self.STRING_MAGIC).tolist():
            at = 4 * i - 4
            if at < 0:
                continue
            size, cap = int(mem[at + 2:at + 4].view("<u2")[0]), int(mem[at:at + 2].view("<u2")[0])
            if not 0 < size <= cap <= 2048 or at + 8 + 2 * size > RAM_LEN:
                continue
            s = rom4.text(mem[at + 8:at + 8 + 2 * size].view("<u2").tolist()).strip()
            if len(s) < 2:
                continue
            now[at] = s
            if self.seen.get(at) != s:
                (changed if cap >= 64 else small).append(s)
        # (the very first look: everything is new, nothing was just said. Not "no string seen yet": in Diamond /
        # Pearl the first dialogue builds the first strings, and it was taken for that first look)
        first, self.seen = not getattr(self, "looked_texts", False), now
        self.looked_texts = True
        if first:  # (the first look: everything is new, nothing was just said)
            self.said, self.choices = [], []
            return []
        # a text exists twice: as written in the game's files (names still to insert) and filled in
        filled = [s for s in changed if rom4.INSERT not in s]
        changed = filled or [s.replace(rom4.INSERT, "…") for s in changed]
        out = []
        for s in changed:
            if s not in out and not any(s in o for o in out):
                out = [o for o in out if o not in s] + [s]
        asked = (self.said, self.choices)   # (what the last look, or `text`, left)
        # (a command's own texts: fight, run and catch leave them in keep_said, the server's look after it adds to them)
        prior, self.keep_said = getattr(self, "keep_said", None), None
        self.said = (prior + [s for s in out if s not in prior])[-8:] if prior else out[-6:]
        # (on the map only: a battle builds many short texts, names and numbers, that are no menu)
        self.choices = [s for s in dict.fromkeys(small) if "\n" not in s and rom4.INSERT not in s][:8] if self.on_map() else []
        if self.family == "hgss" and len(self.choices) >= 7:
            self.choices = []  # (the touch screen's own menu, rebuilt now and then: no question)
        # (a name or a number written into what is said at the same time is no answer: "Poké Ball, et vous en voulez
        # 5. Ça fait 1000 ₽. OK?" gave "Poké Ball / 1000"; one short text alone: the place's name shown on arriving)
        self.choices = [s for s in self.choices if not any(s in o for o in out)]
        if len(self.choices) < 2:
            self.choices = []
        if (not self.choices and not changed and not small and asked[1] and self.on_map() and self.busy()
                and all(c in now.values() for c in asked[1])):   # (its labels still in memory: not answered)
            self.said, self.choices = asked   # (the question asked at an earlier look still waits: nothing changed)
        self.read_menus()
        return self.said

    # --- menus (read while a script runs on the map: a menu sets the field's task too) ----------------------
    # A heap block in use is marked "UD" (0x5544) 0x20 bytes before what the game was given ("FR" once freed). A
    # menu's entries are a StringList the game allocates: 8 bytes an entry, its string then a number (an index, an
    # item, -2 for the cancel line); freed, its strings' pointers are cleared. A string template's arguments look the
    # same but have empty strings after the used ones.
    USED = 0x5544

    def buf_text(self, at):
        """The text of the string at offset `at` in RAM ("" when it is none)."""
        mem = self.ram()
        if not 0 <= at <= RAM_LEN - 8 or int(mem[at + 4:at + 8].view("<u4")[0]) != self.STRING_MAGIC:
            return ""
        size, cap = int(mem[at + 2:at + 4].view("<u2")[0]), int(mem[at:at + 2].view("<u2")[0])
        if not 0 < size <= cap <= 2048 or at + 8 + 2 * size > RAM_LEN:
            return ""
        return rom4.text(mem[at + 8:at + 8 + 2 * size].view("<u2").tolist()).strip()

    def alive(self, at):
        """The heap block given at offset `at` is in use."""
        mem = self.ram()
        return at >= 0x20 and int(mem[at - 0x20:at - 0x1E].view("<u2")[0]) == self.USED

    def string_lists(self):
        """The menus' lists in RAM now: [(offset, [(text, number)...])...]: two entries or more, every string in use
        and one line; the list is a heap block of its own in use, or numbered 0..n-1 in any order (HeartGold /
        SoulSilver's own menus keep it inside a larger block; the Department Store elevator's buttons are numbered
        6 0 1 2 3 4 5 7)."""
        mem = self.ram()
        w = mem.view("<u4")
        heads = np.flatnonzero(w == self.STRING_MAGIC) - 1
        addrs = (RAM0 + 4 * heads[heads >= 0]).astype(np.uint32)
        cand = np.flatnonzero(np.isin(w[:-1], addrs))
        nxt = w[cand + 1]
        cand = cand[(nxt < 0x10000) | (nxt == 0xFFFFFFFE)]
        entry = np.zeros(len(w) + 2, bool)
        entry[cand] = True
        out = []
        for i in cand.tolist():
            if i >= 2 and entry[i - 2]:
                continue   # (not the first entry)
            n = 1
            while entry[i + 2 * n]:
                n += 1
            if not 2 <= n <= 64:
                continue
            ents = []
            for k in range(n):
                at = int(w[i + 2 * k]) - RAM0
                s = self.buf_text(at)
                if not s or "\n" in s or not self.alive(at):
                    break
                ents.append((s, int(w[i + 2 * k + 1])))
            if len(ents) == n and (self.alive(4 * i) or sorted(k for _, k in ents) == list(range(n))):
                out.append((4 * i, ents))
        return out

    def list_cursor(self, at, n):
        """(cursor, the menu's offset, "list" / "menu") of the menu that shows the list at offset `at`: a Menu
        (columns +9 x rows +0xA = n, its window +4, cursor +0x15: the X menu, YES / NO, BUY / SELL / QUIT) or a
        ListMenu (count u16 +0x10, its window +0xC, scroll +0x2C + row +0x2E, its owner +0x1C: the Mart's goods);
        None."""
        mem = self.ram()
        w = mem.view("<u4")
        for r in np.flatnonzero(w == RAM0 + at).tolist():
            o = 4 * r
            if o + 0x30 > RAM_LEN:
                continue
            u16 = mem[o:o + 0x30].view("<u2")
            if int(mem[o + 9]) * int(mem[o + 0xA]) == n and int(mem[o + 8]) < 8 and self.is_ptr(int(w[r + 1])):
                return int(mem[o + 0x15]), o, "menu"
            if int(u16[8]) == n and self.is_ptr(int(w[r + 3])):
                return int(u16[0x16]) + int(u16[0x17]), o, "list"
        if self.family == "hgss":
            # HeartGold / SoulSilver's touch screen buttons (the Mart's ACHETER / VENDRE / QUITTER): the list lies
            # 0x1C4 into their struct; the task that runs them points to it, its cursor (u32) 0xC before that
            for r in np.flatnonzero(w == RAM0 + at - 0x1C4).tolist():
                k = int(w[r - 3]) if r >= 3 else -1
                if 0 <= k < n:
                    return k, 4 * r, "buttons"
        return None

    def hgss_buttons(self, cur, shown):
        """HeartGold / SoulSilver's touch-screen list (cursor kind "buttons"): " ; boutons de l'écran tactile (en 2
        colonnes) : A touch x y, ..." from its buttons' windows, "" when not that. Its block B (size field 0x3B4):
        the list's struct +0xC, the bg config +0x18, the buttons' label windows from +0x54 (0x10 each: the bg config,
        then bytes bg, left, top, width, height in tiles), the cursor u32 +0x394, the struct again +0x3A0 (the pointer
        `list_cursor` finds)."""
        if not cur or cur[2] != "buttons":
            return ""
        b, mem = cur[1] - 0x3A0, self.ram()
        if b < 0x20 or b % 4 or not self.alive(b) or self.u32(RAM0 + b - 0x1C) != 0x3B4:
            return ""
        cfg, spots = self.u32(RAM0 + b + 0x18), []
        for k in range(len(shown)):
            o = b + 0x54 + 0x10 * k
            if not cfg or self.u32(RAM0 + o) != cfg:
                return ""
            left, top, width, height = (int(v) for v in mem[o + 5:o + 9])
            spots.append((8 * left + 4 * width, 8 * top + 4 * height))
        cols = len({x for x, _ in spots})
        where = ", ".join(f"{t} touch {x} {y}" for t, (x, y) in zip(shown, spots))
        return f" ; boutons de l'écran tactile{f' en {cols} colonnes (flèches dans la grille)' if cols > 1 else ''} : {where}"

    def price(self, item):
        if not hasattr(self, "_prices"):
            try:
                self._prices = rom4.item_prices(rom4.prices(games.rom_path(self.name)), self.names.get("items") or [])
            except Exception:  # noqa: BLE001
                self._prices = []
        return self._prices[item] if 0 <= item < len(self._prices) else 0

    def trainer_name(self):
        g = self.general()
        return text4(self.ram()[g + self.sv["trainer"]:g + self.sv["trainer"] + 16].view("<u2").tolist()).strip() if g is not None else ""

    def tm_label(self, item):
        """An item's name, a machine's with its move: "CT70 (Flash)" (the Department Store's TMs)."""
        if not hasattr(self, "_tm_moves"):
            try:
                self._tm_moves = rom4.tm_moves(games.rom_path(self.name))
            except Exception:  # noqa: BLE001
                self._tm_moves = []
        k, name = item - 328, self.name_of("items", item)
        return f"{name} ({self.name_of('moves', self._tm_moves[k])})" if 0 <= k < len(self._tm_moves) else name

    def shop_quantity(self, item, qty, most, price):
        keys = ("up / down : ±1 sur le chiffre souligné, left / right : chiffre des dizaines ou des unités"
                if self.family == "hgss" else "up / down : ±1, right / left : ±10 (si un appui ne compte pas : hold:up:3)")
        return (f"shop_quantity (x{qty} {self.tm_label(item)} = {qty * price} ₽, {most} au plus ; {keys}, "
                f"press \"a\" : valider, \"b\" : annuler)")

    def shop_confirm(self, item, qty, price):
        return (f"shop_confirm (x{qty} {self.tm_label(item)} = {qty * price} ₽ ? {self.word('yes')} / "
                f"{self.word('no')} : press \"a\" = {self.word('yes')}, \"b\" = {self.word('no')})")

    def goods_line(self, item):
        return f"{self.tm_label(item)} {self.price(item)} ₽"

    def dp_shop(self, ents, cur):
        """Diamond / Pearl / Platinum's Mart: its goods' ListMenu (the items' numbers, then RETOUR -2). Its owner
        (the shop) holds the goods (u16 items, its own block) at L, their count L+4, its screen L+7 (4 the list, 6
        the quantity, 8 the purchase's YES / NO), the item L+0x1A, the quantity L+0x1C, the most L+0x1E, the price
        L+0x20 (Diamond / Pearl L = 0x228, Platinum 0x22C)."""
        lines = [self.goods_line(x) for _, x in ents[:-1]] + [ents[-1][0]]
        ids = [x for _, x in ents[:-1]]
        k, o = (cur[0], cur[1]) if cur else (None, None)
        label = f"shop_buy ({f'cursor {k + 1}/{len(lines)} = {lines[k]} ; ' if k is not None and k < len(lines) else ''}" \
                f"{' / '.join(lines)})"
        mem = self.ram()
        owner = self.u32(RAM0 + o + 0x1C) - RAM0 if cur and cur[2] == "list" else -1
        for L in range(owner, owner + 0x400, 4) if 0 <= owner < RAM_LEN - 0x500 else ():
            p = int(mem[L:L + 4].view("<u4")[0]) - RAM0
            if 0 <= p < RAM_LEN - 2 * len(ids) and mem[p:p + 2 * len(ids)].view("<u2").tolist() == ids:
                u16 = mem[L:L + 0x24].view("<u2")
                item, qty, most, price = int(u16[0xD]), int(u16[0xE]), int(u16[0xF]), int(u16[0x10])
                if mem[L + 7] == 6 and item in ids:
                    return self.shop_quantity(item, qty, most, price)
                if mem[L + 7] == 8 and item in ids:
                    return self.shop_confirm(item, qty, price)
                if mem[L + 7] >= 9:
                    return ""   # (the clerk's "Voilà! Merci beaucoup!" and the bag's line: messages, A passes them)
                break
        return label

    def hgss_shop(self):
        """HeartGold / SoulSilver's Mart, its own touch screen (goods in two columns, 6 a page, RETOUR = B): its struct
        holds the goods (u16 items, a heap block of their own) +0, their count (u8) +8, the page's first goods (u8: 0,
        6, 12...) +9, its screen +0xA (3 the goods, 5 / 7 the quantity, 11 the purchase's YES / NO), the item +0x1C,
        quantity +0x1E, most +0x20, price +0x24, cursor +0x28 (the page's places 0..5, left to right; left / right
        past a page's edge shows the page before / after). Its label, None when it is not open."""
        mem = self.ram()
        w = mem.view("<u4")
        u16 = mem.view("<u2")
        at = getattr(self, "hgss_shop_at", None)
        if at is None or not self.hgss_goods(at):
            self.hgss_shop_at = at = None
            if time.time() - getattr(self, "hgss_shop_looked", 0) < 0.5:
                return None
            self.hgss_shop_looked = time.time()
            v = w.astype(np.int64)
            idx = np.flatnonzero((v >= RAM0 + 0x20) & (v < RAM0 + RAM_LEN - 0x100) & (v % 4 == 0))
            idx = idx[idx + 2 < len(w)]
            cnt = w[idx + 2] & 0xFF
            idx = idx[(cnt >= 1) & (cnt <= 64)]
            idx = idx[u16[(v[idx] - RAM0 - 0x20) // 2] == self.USED]
            at = next((4 * i for i in idx.tolist() if self.hgss_goods(4 * i)), None)
            if at is None:
                return None
            self.hgss_shop_at = at
        ids = self.hgss_goods(at)
        f = mem[at:at + 0x2C].view("<u2")
        screen, item, qty, most, price = int(f[5]), int(f[0xE]), int(f[0xF]), int(f[0x10]), int(f[0x12])
        # (5 / 10: the question still being written, ~150 / ~60 frames: the game takes no key until it is done)
        busy = (" ; la question s'écrit encore, aucune touche ne compte avant la fin : press \"wait150\" d'abord)"
                if screen in (5, 10) else ")")
        if screen in (5, 7) and item in ids:   # (5: its question still printing, 7: the number)
            return self.shop_quantity(item, qty, most, price)[:-1] + busy
        if screen in (10, 11) and item in ids:
            return self.shop_confirm(item, qty, price)[:-1] + busy
        if screen >= 12:   # (the clerk's "Voilà! Merci beaucoup!", then the pocket: on the touch screen, A passes them)
            return "shop_message (le vendeur parle sur l'écran tactile : press \"a\", ou ./g text)"
        lines = [self.goods_line(x) for x in ids]
        first, k = int(mem[at + 9]), int(w[at // 4 + 10])
        k = first + k if 0 <= k < 6 else -1
        where = (f"cursor {k + 1}/{len(lines)} = {lines[k]} ; " if 0 <= k < len(lines) else
                 "cursor sur une case vide ; " if k >= 0 else "")
        pages = ""
        if len(ids) > 6:   # (6 a page: left / right past the page's edge shows the page before / after)
            pages = (f"page {first // 6 + 1}/{(len(ids) + 5) // 6} (articles {first + 1}-{min(first + 6, len(ids))}, "
                     f"left / right au bord : page précédente / suivante) ; ")
        return f"shop_buy ({where}{pages}{' / '.join(lines)} ; RETOUR = press \"b\")"

    def hgss_goods(self, at):
        """The goods' numbers of a HeartGold / SoulSilver Mart struct at offset `at`, [] when it is not one (the goods'
        block is just their size: 0x10 bytes of header, then n + 1 u16 rounded up to 4 bytes)."""
        mem = self.ram()
        p, n = self.u32(RAM0 + at) - RAM0, int(mem[at + 8])   # (+9: the page's first goods, a multiple of 6)
        if not (1 <= n <= 64 and mem[at + 9] % 6 == 0 and mem[at + 9] < n and 0x20 <= p < RAM_LEN - 2 * n and self.alive(p)
                and self.u32(RAM0 + p - 0x1C) in (0x10 + (2 * n + 3) // 4 * 4, 0x10 + (2 * n + 5) // 4 * 4)
                and 1 <= int(mem[at + 0xA]) <= 20):
            return []
        ids = mem[p:p + 2 * n].view("<u2").tolist()
        return ids if all(self.price(x) and self.name_of("items", x, "") for x in ids) else []

    # HeartGold / SoulSilver's X menu: its own panel on the touch screen, drawn even when closed (a touch on a button
    # then opens it at once). Its struct, a heap block (size field 0x550): the cursor u32 +0x14 (0..7: the left column
    # top-down POKéDEX, POKéMON, BAG, POKéGEAR, then the right one: the trainer card, SAVE, OPTIONS, an 8th), the
    # labels' strings +0x474 (8 bytes apart), the buttons shown (u8 each, 1 shown) +0x514, +0x51C 0 while the menu
    # takes the keys (X pressed), 1 closed. A button k is drawn at (43 + 81 * (k // 4), 35 + 40 * (k % 4)).
    HGSS_X_SIZE = 0x550

    def hgss_start_menu(self):
        """HeartGold / SoulSilver's X menu while it is open: (label, the shown buttons' labels), None."""
        mem = self.ram()
        w = mem.view("<u4")
        at = getattr(self, "hgss_x_at", None)
        if at is None or not (self.alive(at) and self.u32(RAM0 + at - 0x1C) == self.HGSS_X_SIZE):
            at = None
            for i in np.flatnonzero((w[:-1] & 0xFFFF) == self.USED).tolist():
                if int(w[i + 1]) == self.HGSS_X_SIZE and i + 8 + 0x474 // 4 < len(w) \
                        and self.buf_text(int(w[i + 8 + 0x474 // 4]) - RAM0):
                    at = 4 * i + 0x20
                    break
            self.hgss_x_at = at
        # (made anew after a script (freed meanwhile), the block reads open for a frame before its fields are set:
        # open only when the previous look saw the same block with the same buttons)
        prev, self.hgss_x_prev = getattr(self, "hgss_x_prev", None), (at, mem[at + 0x514:at + 0x51C].tobytes()) if at is not None else None
        if at is None or mem[at + 0x51C] != 0 or prev != self.hgss_x_prev:
            return None
        shown = [k for k in range(8) if mem[at + 0x514 + k] == 1]
        labels = {k: self.buf_text(int(w[(at + 0x474) // 4 + 2 * k]) - RAM0) or f"bouton {k + 1}" for k in shown}
        if not shown:
            return None
        name, cur = self.trainer_name(), int(w[at // 4 + 5])

        def say(k):
            return f"{labels[k]} (carte de dresseur)" if labels[k] == name else labels[k]
        where = f"cursor {shown.index(cur) + 1}/{len(shown)} = {say(cur)} ; " if cur in shown else ""
        spots = ", ".join(f"{say(k)} {43 + 81 * (k // 4)} {35 + 40 * (k % 4)}" for k in shown)
        return (f"start_menu ({where}{' / '.join(say(k) for k in shown)} ; flèches : deux colonnes, \"b\" ferme ; "
                f"écran tactile, même menu fermé : touch {spots})"), [labels[k] for k in shown]

    def hgss_yes_no(self):
        """HeartGold / SoulSilver's YES / NO: two buttons on the touch screen, drawn (no strings), of two kinds.
        (cursor 0 YES / 1 NO, [YES's (x, y), NO's]), None.
        - wide, across the screen (a script's question: the nurse's): a heap block B (size field 0x3B4), its task
          B+0x1C (task+0x10 = B), the buttons' label windows at B+0x28 / B+0x38 (the bg config, then bytes bg, left,
          top, width, height in tiles; bg 255 once answered, the block stays), the cursor u32 B+0x394;
        - small, at the right (the save question): a heap block B (size field 0x88): B+0 a touch-area struct M (M+0 =
          B+4: the two areas, bytes top, bottom, left, right (0: 256); M+4 = 2; M+0xC = B), the cursor u8 B+0x75."""
        w = self.ram().view("<u4").astype(np.int64)
        mem = self.ram()
        for i in np.flatnonzero(((w[:-1] & 0xFFFF) == self.USED) & (w[1:] == 0x3B4)).tolist():
            b = 4 * i + 0x20
            t = int(w[b // 4 + 7]) - RAM0
            if not (0 <= t < RAM_LEN - 0x20 and int(w[t // 4 + 4]) == RAM0 + b) or b + 0x398 > RAM_LEN:
                continue
            if any(int(w[(b + 0x28 + 0x10 * k) // 4]) != int(w[b // 4 + 6]) or mem[b + 0x2C + 0x10 * k] == 255
                   for k in range(2)) or int(w[(b + 0x394) // 4]) > 1:
                continue
            return int(w[(b + 0x394) // 4]), [((2 * int(mem[o + 1]) + int(mem[o + 3])) * 4, (2 * int(mem[o + 2]) + int(mem[o + 4])) * 4)
                                              for o in (b + 0x2C, b + 0x3C)]
        m = np.flatnonzero((w[:-3] - w[3:] == 4) & (w[1:-2] == 2) & (w[3:] >= RAM0 + 0x20) & (w[3:] < RAM0 + RAM_LEN - 0x80))
        for i in m.tolist():
            b = int(w[i + 3]) - RAM0
            if (b % 4 or self.u32(RAM0 + b) != RAM0 + 4 * i or not self.alive(b) or self.u32(RAM0 + b - 0x1C) != 0x88
                    or mem[b + 0x75] > 1):
                continue
            spots = []
            for k in range(2):
                top, bottom, left, right = (int(v) for v in mem[b + 4 + 4 * k:b + 8 + 4 * k])
                spots.append(((left + (right or 256)) // 2, (top + bottom) // 2))
            return int(mem[b + 0x75]), spots
        return None

    def open_menu(self):
        """(label, its entries) of the menu open now, None: a Mart's screens, the field menu (X: start_menu, the
        trainer card's line is the trainer's name), any other list menu with its cursor."""
        if self.family == "hgss":
            label = self.hgss_shop()
            if label is not None:
                return label, []
            yn = self.hgss_yes_no()   # (first: the save question comes over the X menu)
            if yn is not None:
                (k, spots), yes, no = yn, self.word("yes"), self.word("no")
                return (f"yes_no (cursor {k + 1}/2 = {(yes, no)[k]} ; {yes} / {no} ; boutons de l'écran tactile : "
                        f"{yes} touch {spots[0][0]} {spots[0][1]}, {no} touch {spots[1][0]} {spots[1][1]})"), [yes, no]
            x = self.hgss_start_menu() if self.on_map() else None   # (off the map, in a fade: its block is stale)
            if x is not None:
                return x
        found = [(at, ents, self.list_cursor(at, len(ents))) for at, ents in self.string_lists()]
        if not found:
            return None
        for at, ents, cur in found:   # (a Mart's goods first: its quantity box and YES / NO come over them)
            if ents[-1][1] == 0xFFFFFFFE and all(self.name_of("items", x, "") == t and self.price(x) for t, x in ents[:-1]):
                label = self.dp_shop(ents, cur)
                return (label, [t for t, _ in ents]) if label else ("", [])
        at, ents, cur = max(found, key=lambda f: (f[2] is not None, f[0]))
        labels, nums = [t for t, _ in ents], [x for _, x in ents]
        name = self.trainer_name()
        kind = ("start_menu" if name and name in labels else "yes_no" if labels == [self.word("yes"), self.word("no")]
                else "shop" if len(ents) == 3 and (nums[-1] == 0xFFFFFFFE or labels[:2] in (["ACHETER", "VENDRE"], ["BUY", "SELL"]))
                else "menu")
        shown = [f"{t} (carte de dresseur)" if kind == "start_menu" and t == name else t for t in labels]
        k = cur[0] if cur else None
        return (f"{kind} ({f'cursor {k + 1}/{len(shown)} = {shown[k]} ; ' if k is not None and k < len(shown) else ''}"
                f"{' / '.join(shown)}{self.hgss_buttons(cur, shown)})"), labels

    def save_window(self):
        """The save window's values (place, trainer, badges, Pokédex, time played) while it shows: (note, its
        strings), None. They are a string template's arguments: the place, the trainer, four numbers."""
        place, name = self.place(self.map_id()), self.trainer_name()
        if not place or not name:
            return None
        mem = self.ram()
        w = mem.view("<u4")
        for i in np.flatnonzero(w == self.STRING_MAGIC).tolist():
            at = 4 * i - 4
            if self.buf_text(at) != place or not self.alive(at):
                continue
            for r in np.flatnonzero(w == RAM0 + at).tolist():
                vals = [self.buf_text(int(w[r + 2 * k]) - RAM0) for k in range(6) if r + 2 * k < len(w)]
                if len(vals) == 6 and vals[1] == name and all(v.isdigit() for v in vals[2:]):
                    dex = f", Pokédex {vals[3]}" if vals[3] != "0" else ""   # (no Pokédex yet: no line for it)
                    return (f"fenêtre de sauvegarde (une information, pas un choix) : {place}, {name}, badges "
                            f"{vals[2]}{dex}, durée de jeu {vals[4]}:{int(vals[5]):02d}"), vals
        return None

    def read_menus(self):
        """The menu open on the map now (`menu_note`; its entries become the choices) and the save window
        (`save_note`; its values are no choices)."""
        self.menu_note, self.save_note = "", ""
        if not self.busy() or (not self.on_map() and self.battle_at is not None):
            return   # (off the map: the bag's screen (a Mart's SELL side), the team's; not a battle)
        try:
            save, menu = self.save_window(), self.open_menu()
        except Exception:  # noqa: BLE001  (memory being rewritten: next look)
            return
        if save:
            self.save_note, words = save
            self.choices = [c for c in self.choices if c not in words]
            if len(self.choices) < 2:
                self.choices = []
        if menu and not menu[0]:   # (a Mart's message: no choice, whatever short texts stay in memory)
            self.choices = []
        elif menu:
            self.menu_note, labels = menu
            self.choices = [] if self.menu_note.startswith("shop_message") else labels or [self.menu_note]
            self.said = [s for s in self.said if s not in labels]

    # --- the save data: trainer, team, bag ------------------------------------------------------------------
    def general(self):
        """Offset in RAM of the save's general block (through the field system), None when unknown."""
        f = self.field()
        save = self.u32(f + self.F_SAVE) if f else 0
        if not self.is_ptr(save):
            return None
        mem = self.ram()
        def whole_name(t):
            """The trainer's name field (8 u16): a name, its end mark, then nothing (read 8 bytes too late, a
            short name took the trainer number and the money for its last characters)."""
            w = mem[t:t + 16].view("<u2").tolist()
            if 0xFFFF not in w:
                return False
            end = w.index(0xFFFF)
            return end > 0 and all(v in (0, 0xFFFF) for v in w[end:])
        for body in self.BODIES[self.family]:
            g = save + body - RAM0
            t = g + self.sv["trainer"]
            name = text4(mem[t:t + 16].view("<u2").tolist())
            if len(self.BODIES[self.family]) == 1 or (name and "?" not in name and whole_name(t)
                                                      and int(mem[t + 0x14:t + 0x18].view("<u4")[0]) <= 999999):
                return g
        return None

    def find_party(self, mem):
        """The team by its shape: a count 1..6 (u32), then a Pokémon whose checksum holds; the following ones too."""
        g = self.general()
        if g is not None:  # the field system knows where the save is
            at = g + self.sv["party"]
            if 1 <= int(mem[at - 4:at].view("<u4")[0]) <= 6 and decode(mem[at:at + MON].tobytes()):
                return at
        u32 = mem.view("<u4")
        for i in np.flatnonzero((u32 >= 1) & (u32 <= 6)).tolist():
            at = 4 * i + 4
            if at + MON > len(mem) or u32[i + 1] == 0 or mem[at + 4] or mem[at + 5]:
                continue
            n = int(u32[i])
            if all(decode(mem[at + MON * k:at + MON * (k + 1)].tobytes()) for k in range(n)):
                return at
        return None

    def species_of(self, sp):
        types = self.new[sp][2] if sp in self.new else self.species.get(sp, ["?"])
        default = (self.new[sp][1 if self.french else 0] if sp in self.new else f"#{sp}").upper()
        return self.name_of("species", sp, default).upper(), types

    def move_of(self, mid, pp):
        e = self.moves[mid] if 0 < mid < len(self.moves) else {}
        default = (e.get("localised_names") or {}).get("F" if self.french else "E") or e.get("name") or self.moves4.get(mid, f"move#{mid}")
        return {"name": self.name_of("moves", mid, default), "power": e.get("base_power", 0),
                "type": str(e.get("type", "?")).upper(), "acc": round((e.get("accuracy") or 0) * 100),
                "pp": pp, "max_pp": max(pp, e.get("pp", pp))}

    def party(self):
        mem = self.ram()
        ok = self.party_at is not None and 1 <= int(mem[self.party_at - 4]) <= 6 and decode(mem[self.party_at:self.party_at + MON].tobytes())
        if not ok:
            self.party_at = None
            if time.time() - self.looked < 2:  # (the whole memory: not at every look)
                return []
            self.looked = time.time()
            self.party_at = self.find_party(mem)
            if self.party_at is None:
                return []
        out = []
        for k in range(min(int(mem[self.party_at - 4]), 6)):
            m = decode(mem[self.party_at + MON * k:self.party_at + MON * (k + 1)].tobytes())
            if not m:
                break
            name, types = self.species_of(m["species"])
            moves = [self.move_of(mid, pp) for mid, pp in zip(m["moves"], m["pp"]) if mid]
            lo, hi = exp_ends(self.name, 19, m["species"], m["level"])
            out.append({"uid": f"{m['pid']:08x}", "species": name, "nick": m["nick"] or name, "dex": m["species"],
                        "level": m["level"], "hp": m["hp"], "max_hp": m["max_hp"], "status": ram.status_text((m["status"] & 0x7F | m["status"] >> 4 & 8)),
                        "types": types, "exp": m["exp"], "exp_level": lo, "exp_next": hi, "stats": m["stats"], "moves": moves,
                        "gender": m["gender"], "item": self.name_of("items", m["item"], "") if m["item"] else "",
                        "slot": k, "move_ids": m["moves"]})
        return out

    POCKETS = (("Objets", 165), ("Objets rares", 50), ("CT / CS", 100), ("Courrier", 12), ("Médicaments", 40),
               ("Baies", 64), ("Balls", 15), ("Objets de combat", 30))

    # the window's own names for these pockets
    POCKET_KEYS = {"Objets": "items", "Objets rares": "key", "CT / CS": "tm", "Courrier": "mail",
                   "Médicaments": "medicine", "Baies": "berries", "Balls": "balls", "Objets de combat": "battle"}

    def item_ids(self):
        """Item name -> the game's item number (the bag's icons are told by number)."""
        if not hasattr(self, "_item_ids"):
            self._item_ids = {}
            for i in range(1, len(self.names.get("items") or [])):
                self._item_ids.setdefault(self.name_of("items", i), i)
        return self._item_ids

    def pockets(self, moves=False):
        """The bag by pocket: [(pocket, [(item, quantity)...])...]. HeartGold / SoulSilver: 24 Balls. moves: a
        machine's name with its move ("CT70 (Flash)": the agent's bag line; the window looks icons up by name)."""
        g = self.general()
        if g is None and self.party_at is not None:
            g = self.party_at - self.sv["party"]
        if g is None:
            return []
        mem, at, out = self.ram(), g + self.sv["bag"], []
        for label, size in self.POCKETS:
            # (HeartGold / SoulSilver: 24 Balls, and 101 TMs / HMs)
            size = {"Balls": 24, "CT / CS": 101}.get(label, size) if self.family == "hgss" else size
            v = mem[at:at + 4 * size].view("<u2").reshape(-1, 2)
            items = [(self.tm_label(int(i)) if moves else self.name_of("items", int(i)), int(q))
                     for i, q in v if 0 < i < 600 and 0 < q < 1000]
            out.append((label, items))
            at += 4 * size
        return out

    # --- the event legendaries (`./g event`: legends.py) ----------------------------------------------------
    # A distribution of the time (and the Action Replay codes of these events) left two things in the save: the key
    # item in the Key Items pocket, and the event's "distribution" variable holding its magic number. The game
    # compares var 0x4043 + event with a table in its code (SystemVars_CheckDistributionEvent, the same in D/P and
    # Pt: Darkrai 0x1209, Shaymin 0x1112, Arceus 0x1123; HG/SS: event 0, the Lati, 0x06F2), and the scripts check
    # the item and that variable together: Canalave's Harbor Inn (with the League beaten, the National Pokédex, the
    # sailor's son woken), Route 224 (Oak; the League, the National Pokédex), Spear Pillar (the same), Pewter's
    # museum (nothing else). Everything after (the hidden places, each event's own state) the scripts do themselves.
    EVENT_DATA = {"member": (454, 0x4043, 0x1209), "oak": (452, 0x4044, 0x1112), "azure": (455, 0x4045, 0x1123),
                  "enigma": (536, 0x4043, 0x06F2)}   # key: (item, distribution variable, its magic number)
    EVENT_KEYS = {"dp": ("member", "oak", "azure"), "pt": ("member", "oak", "azure"), "hgss": ("enigma",)}
    # the save's variables (VarsFlags, PKHeX's EventWork): var 0x4000 + i at this offset of the general block + 2 i
    VARS_AT = {"dp": 0xD9C, "pt": 0xDAC, "hgss": 0xDE4}
    LATI_STATE = 0x4083   # HG/SS: the Lati event's state: 1 the museum saw the stone, 2 its scientist took it, 3...

    def key_slots(self, g):
        """The Key Items pocket of the general block at g: its (item, quantity) u16 pairs, a view on RAM."""
        at = g + self.sv["bag"] + 4 * self.POCKETS[0][1]
        return self.ram()[at:at + 4 * self.POCKETS[1][1]].view("<u2").reshape(-1, 2)

    def var_at(self, g, var):
        return g + self.VARS_AT[self.family] + 2 * (var - 0x4000)

    def event_state(self, key):
        """True: the key item is in the bag and the distribution variable set (HG/SS: or the stone already given
        to the museum, the variable set); False: not; None: not readable now (no save on the map yet)."""
        g = self.general() if key in self.EVENT_KEYS[self.family] else None
        if g is None:
            return None
        item, var, magic = self.EVENT_DATA[key]
        mem = self.ram()
        if int(mem[self.var_at(g, var):self.var_at(g, var) + 2].view("<u2")[0]) != magic:
            return False
        if key == "enigma" and int(mem[self.var_at(g, self.LATI_STATE):self.var_at(g, self.LATI_STATE) + 2]
                                   .view("<u2")[0]) >= 1:
            return True   # (the museum has seen the stone: its scientist takes it, the variable stays)
        return any(int(i) == item and int(q) for i, q in self.key_slots(g))

    def event_unlock(self, key):
        """Writes the event's key item (a free slot of the Key Items pocket, never a second one) and its
        distribution variable, in the save's general block in RAM (the game checksums its blocks when it saves).
        "" once written, else why not (French)."""
        if key not in self.EVENT_KEYS[self.family]:
            return "pas un événement de ce jeu"
        g = self.general()
        if g is None or not self.player():
            return ("pas de partie sur la carte (écran titre, intro, ou un écran du jeu) : charge ta partie, reviens "
                    "sur la carte, puis recommence")
        if self.in_battle():
            return "pas pendant un combat : finis-le, puis recommence"
        if not self.on_map() or self.busy():
            return ("un menu, le sac ou un dialogue est ouvert : ferme-le (press b, ou ./g text), puis recommence "
                    "une fois libre de marcher")
        item, var, magic = self.EVENT_DATA[key]
        slots = self.key_slots(g)
        have = any(int(i) == item and int(q) for i, q in slots)
        free = next((k for k in range(len(slots)) if not int(slots[k][0])), None)
        if not have and free is None:
            return "la poche des objets rares est pleine"
        if not have:
            slots[free] = (item, 1)
        at = self.var_at(g, var)
        self.ram()[at:at + 2].view("<u2")[0] = magic
        return ""

    # --- battle ---------------------------------------------------------------------------------------------
    BM, BM_LEVEL, BM_HP, BM_TYPES = 0xC0, 0x34, 0x4C, 0x24  # BattleMon: its size, level, HP then max HP, two types
    BM_MOVES, BM_PP, BM_STATUS = 0x0C, 0x2C, 0x6C
    BM_OT = 0x74   # its trainer's number: a wild Pokémon carries the player's own (a trainer's does not)
    BM_PID = 0x68  # its personality (the team's Pokémon it is)
    BM_SLOT = 0xBA4  # before the table: four bytes, each place's Pokémon's number in its trainer's team
    # the table's place in the battle's context, whose first four bytes are each place's command state. Pt, HG/SS:
    # 1 the command menu (2 on its way), 3-4 the list of moves, 5-6 the target question (double battles), 7-8 the
    # bag, 9-10 the team, 11-12 running away, 0x0D-0x0E chosen (or not the player's to play), 0 not asked yet.
    # D/P: one less from the list of moves on (2-3 the moves, 4-5 the target, 6-7 the bag, 0x0D chosen)
    BM_CTX = 0x2D40
    PHASES = {1: "command", 2: "command", 3: "moves", 4: "moves", 5: "target", 6: "target"}
    PHASES_DP = {1: "command", 2: "moves", 3: "moves", 4: "target", 5: "target"}

    def battle_turn(self):
        """Who chooses now: (its place in the battle's table: 0 my first Pokémon, 2 my second one in a double battle;
        what the touch screen asks: "command", "moves", "target", "other"); (None, "") when nobody does (the turn
        plays, a question, no battle)."""
        if self.battle_at is None or self.battle_at < self.BM_CTX:
            return None, ""
        at = self.battle_at - self.BM_CTX
        states = self.ram()[at:at + 4].tolist()
        for place in (0, 2):
            if 1 <= states[place] <= 12 and self.battle_mon(self.battle_at + self.BM * place):
                return place, (self.PHASES_DP if self.family == "dp" else self.PHASES).get(states[place], "other")
        return None, ""

    # a double battle's target question on the touch screen (the same places in D, Pt and HG; Diamond's colours are
    # darker): the two foes' panels on top (the left one is the opponent's second Pokémon, the right one its first),
    # my two under them (left my first, right my second or a partner's), a blue cancel bar; a panel that can be
    # chosen is lit (orange for a foe, pale for mine)
    TARGET_SPOTS = {3: (64, 40), 1: (192, 40), 0: (64, 112), 2: (192, 112)}   # place in the table -> its panel
    TARGET_CORNERS = {3: (0, 8), 1: (136, 8), 0: (0, 88), 2: (136, 88), "cancel": (8, 152)}
    CANCEL = (128, 170)

    def target_panels(self, frame):
        """The target question: {"lit": [places whose panel can be touched], "cursor": a place, "cancel" or None,
        "both": the move hits both foes}; None when the touch screen shows something else."""
        if frame is None or len(frame) < 384 or self.on_map():
            return None
        low = frame[192:384].astype(np.int16)

        def px(x, y):
            return tuple(int(v) for v in low[y, x])

        def orange(c):   # (a foe's panel lit: (235, 97, 48) in Pt and HG, (154, 97, 81) in Diamond, darker)
            return c[0] > 130 and c[0] > c[1] + 40 and c[0] > c[2] + 50

        def grey(c):   # (a panel not lit: (97, 97, 105) in Platinum, (138, 130, 154) in HeartGold, (65, 56, 73) in Diamond)
            return 40 < c[0] < 165 and max(c) - min(c) < 34

        def bar(c):    # (the cancel bar: (40, 146, 203) in Pt and HG, (40, 81, 113) in Diamond)
            return c[2] > 100 and c[0] < 90 and c[2] > c[0] + 50 and c[1] > 60

        if not all(bar(px(x, 170)) for x in (30, 226)):
            return None   # (no cancel bar)
        top = [px(*self.TARGET_SPOTS[k]) for k in (3, 1)]
        if not all(orange(c) or grey(c) for c in top):
            return None   # (the list of moves has the same bar: its buttons are white there)
        # (a move that hits both foes keeps the panel of a foe knocked out orange, but empty: no name written in it)
        # (the name: cream in HG, white in Pt, rows 28..36)
        white = (low[:, :, 0] > 235) & (low[:, :, 1] > 225) & (low[:, :, 2] > 205)
        lit = [k for k, c, x in zip((3, 1), top, (14, 146)) if orange(c) and int(white[26:38, x:x + 94].sum()) > 20]
        # (one of mine lit: (178, 178, 195) against the greys above; Diamond: (121, 113, 130) against (65, 56, 73))
        lit += [k for k in (0, 2) if min(px(self.TARGET_SPOTS[k][0], 100)) > (90 if self.family == "dp" else 160)]
        red = (low[:, :, 0] > 200) & (low[:, :, 1] < 40) & (low[:, :, 2] < 20)
        cur = [k for k, (x, y) in self.TARGET_CORNERS.items() if int(red[y:y + 8, x:x + 8].sum()) > 20]
        # (a move that hits both foes: a band joins their panels, pulsing from purple (216, 192, 248) to near white)
        band = [px(128, y) for y in (30, 40, 50, 58)]
        return {"lit": lit, "cursor": cur[0] if len(cur) == 1 else None,
                "both": len(lit) > 1 and any(c[2] > c[1] + 12 and c[0] > c[1] + 8 for c in band)}

    def battle_copy(self, party):
        """Brings `party` (the save's team) up to date from the battle's own copy of it (the save's is only written
        when the battle ends): the battle system holds a pointer to the battle's context and, a little further, one
        to its copy of the team (a capacity, a count, then the Pokémon, in the save's order)."""
        if self.battle_at is None or self.battle_at < self.BM_CTX or not party:
            return
        mem = self.ram()

        def team_at(p):
            if not (0 <= p <= RAM_LEN - 8 - MON * len(party)) or int(mem[p + 4:p + 8].view("<u4")[0]) != len(party):
                return None
            m = decode(mem[p + 8:p + 8 + MON].tobytes())
            return p + 8 if m and f"{m['pid']:08x}" == party[0]["uid"] else None

        at = getattr(self, "copy_at", None)
        if getattr(self, "copy_for", None) != self.battle_at or at is None or team_at(at - 8) is None:
            if getattr(self, "copy_for", None) == self.battle_at and time.time() - getattr(self, "copy_looked", 0) < 2:
                return
            self.copy_for, self.copy_looked, self.copy_at = self.battle_at, time.time(), None
            w = mem.view("<u4")
            for h in (np.flatnonzero(w == RAM0 + self.battle_at - self.BM_CTX) * 4).tolist():
                for a in range(h + 4, min(h + 0x80, RAM_LEN - 4), 4):
                    got = team_at(int(w[a // 4]) - RAM0)
                    if got is not None and got != self.party_at:
                        self.copy_at, self.copy_ptr, self.copy_sys = got, a, h
                        break
                if self.copy_at is not None:
                    break
            at = self.copy_at
            if at is None:
                return
        for k, mon in enumerate(party):
            m = decode(mem[at + MON * k:at + MON * (k + 1)].tobytes())
            if not m or f"{m['pid']:08x}" != mon["uid"] or m["species"] != mon["dex"]:
                continue
            mon.update(level=m["level"], hp=m["hp"], max_hp=m["max_hp"], status=ram.status_text((m["status"] & 0x7F | m["status"] >> 4 & 8)),
                       exp=m["exp"], stats=m["stats"], move_ids=m["moves"],
                       moves=[self.move_of(mid, pp) for mid, pp in zip(m["moves"], m["pp"]) if mid])

    # the battle's type, the word just before the battle system's pointer to its context (D/P/Pt/HG/SS): bit 0 a
    # trainer's, bit 1 double, bit 3 with a partner, bit 4 two opponents (Pt 1 / 3 one trainer, HG 0x13 two
    # trainers, 0x4B a partner and two trainers)
    BT_TWO = 0x18

    def party_hp(self, raw):
        """[personality as hex, HP, status] of a party Pokémon's 236 bytes, read in its battle values alone
        (encrypted by its personality; plain while the game has them decrypted in place: bit 0 of the u16 at +4).
        While the game rewrites them (they read as no Pokémon's), the last ones read for that personality; None."""
        pid = f"{int.from_bytes(raw[0:4], 'little'):08x}"
        words = np.frombuffer(raw[136:146], "<u2").tolist()   # status (u32), level, HP, max HP
        if not raw[4] & 1:
            words = crypt(words, int(pid, 16))
        seen = self.__dict__.setdefault("foe_seen", {})
        if 1 <= words[2] & 0xFF <= 100 and 0 <= words[3] <= words[4] <= 999 and words[4]:
            if len(seen) > 64:
                seen.clear()
            seen[pid] = words[3], words[0] & 0xFF
        return [pid, *seen[pid]] if pid in seen else None

    def foe_party(self):
        """The opposing trainers' whole parties as their balls show in a trainer battle: "ok" / "status" / "ko" per
        Pokémon, in party order, a second opponent's after the first's; None when not found.
        The battle system holds four party copies, one per battler (0 mine, 1 the opponent's, 2 my partner's, 3 the
        second opponent's), their pointers from the one battle_copy finds (+0x38 after its pointer to the context);
        with neither a partner nor two opponents the fourth is a stale copy of the second, which the battle does not
        use. The copies follow the battle (HP written at once, seen on a K.O.), but the fighting ones are read in the
        battle's table anyway (HP, status), by their number in their trainer's party (BM_SLOT) and their personality.
        (The game draws the opponent's balls right to left in the battle's own order, the one in front first:
        BM_ORDER's six bytes of its place; foe_party keeps the party's order.)"""
        ptr, base = getattr(self, "copy_ptr", None), getattr(self, "copy_sys", None)
        if ptr is None or base is None or self.battle_at is None or self.battle_at < self.BM_SLOT:
            return None
        mem = self.ram()
        w = mem.view("<u4")
        if int(w[base // 4]) != RAM0 + self.battle_at - self.BM_CTX:   # (that battle system is this battle's)
            return None
        kind = int(w[base // 4 - 1])
        if not kind & 1:   # (not a trainer's battle)
            return None
        two = bool(kind & self.BT_TWO)
        teams = {}
        for side in (1, 3) if two else (1,):
            p = int(w[ptr // 4 + side]) - RAM0
            if not (0 <= p <= RAM_LEN - 8 - 6 * MON) or p % 4 or int(w[p // 4]) != 6 or not 0 <= int(w[p // 4 + 1]) <= 6:
                return None
            mons = [self.party_hp(mem[p + 8 + MON * k:p + 8 + MON * (k + 1)].tobytes()) for k in range(int(w[p // 4 + 1]))]
            if not all(mons):
                return None
            teams[side] = mons
        for place in (1, 3):
            b = self.battle_mon(self.battle_at + self.BM * place)
            team = teams.get(place if two else 1) or []
            k = int(mem[self.battle_at - self.BM_SLOT + place])
            if b and k < len(team) and team[k][0] == b["uid"]:
                team[k][1:] = b["hp"], b["status"]
        return [ram.ball_state(hp, status) for side in sorted(teams) for _, hp, status in teams[side]] or None

    BM_ORDER = 0x3EC   # after the table's start: the team's order on the battle's team screen, six bytes a place
    # the battle's team list on the touch screen: six cards, two columns (the same places in D/P/Pt/HG/SS; the cards
    # are blue on lavender in D/P/Pt, green (orange when knocked out) on cream in HG/SS): where a card is touched,
    # a point of its top edge (its colour), the cursor's top left corner
    TEAM_SPOTS = ((64, 26), (192, 34), (64, 74), (192, 82), (64, 122), (192, 130))
    TEAM_TOPS = ((64, 7), (192, 15), (64, 55), (192, 63), (64, 103), (192, 111))
    TEAM_CORNERS = ((0, 0), (128, 8), (0, 48), (128, 56), (0, 96), (128, 104))
    TEAM_BACK, TEAM_SEND = (237, 170), (128, 80)

    PARTY_UI_SIZE = 0x20A0   # the battle's party screen (team list, a Pokémon's page, the move-forgetting screens)

    def party_ui(self):
        """Offset in RAM of the battle's party screen block (a heap block of size 0x20A0 in use: +0x1FA2 the card
        whose page is open, +0x208D the move whose page is open on the forgetting screen), None."""
        at = getattr(self, "party_ui_at", None)
        if at is not None and self.alive(at) and self.u32(RAM0 + at - 0x1C) == self.PARTY_UI_SIZE:
            return at
        w = self.ram().view("<u4")
        hits = np.flatnonzero(((w[:-1] & 0xFFFF) == self.USED) & (w[1:] == self.PARTY_UI_SIZE)).tolist()
        self.party_ui_at = 4 * hits[-1] + 0x20 if hits else None
        return self.party_ui_at

    def page_mon(self, party):
        """The team's Pokémon whose page the battle's team screen shows, None."""
        at = self.party_ui()
        if at is None or self.battle_at is None:
            return None
        mem = self.ram()
        card = int(mem[at + 0x1FA2])
        order = mem[self.battle_at + self.BM_ORDER:self.battle_at + self.BM_ORDER + 6].tolist()
        if card > 5 or sorted(order) != list(range(6)) or order[card] >= len(party):
            return None
        return party[order[card]]

    def team_screen(self, frame, party=None):
        """A battle's team screens, for `menu:`: the list of cards (which Pokémon to send) or a Pokémon's page (its
        green button sends it); None when the touch screen shows something else."""
        if frame is None or len(frame) < 384 or self.on_map():
            return None
        low = frame[192:384].astype(np.int16)
        r, g, b = low[:, :, 0], low[:, :, 1], low[:, :, 2]
        white = (r > 235) & (g > 235) & (b > 215)

        def fighting():   # (the battle, when no look found it yet)
            if self.battle_at is None:
                self.enemies(party if party is not None else self.party())
            return self.battle_at is not None

        def px(at):
            return tuple(int(v) for v in low[at[1], at[0]])

        def lit(at):   # (a blue button)
            c = px(at)
            return c[2] > 150 and c[0] < 110
        back = lit(self.TEAM_BACK)
        green = (g > r + 40) & (g > b + 30)
        if float(green[20:136, 16:240].mean()) > 0.75:
            # a Pokémon's page: the big green button; under it RESUME / CAPACITES / back, or a message's box
            buttons = lit((20, 170)) and lit((115, 170)) and back
            if (not buttons and float(white[152:188, 10:240].mean()) < 0.5) or not fighting():
                return None
            try:
                mon = self.page_mon(party if party is not None else self.party())
            except Exception:  # noqa: BLE001
                mon = None
            whose = (f"page de {mon['nick']} N.{mon['level']} PV {mon['hp']}/{mon['max_hp']}"
                     f"{' (K.O.)' if not mon['hp'] else ''} ; " if mon else "")
            return (f"battle_team_page ({whose}la page d'un Pokémon de l'équipe : son nom en haut du grand bouton vert, lis "
                    f"l'image ; le bouton vert touch {self.TEAM_SEND[0]} {self.TEAM_SEND[1]} = ECHANGER : l'envoyer au "
                    "combat" + (f" ; retour à la liste : touch {self.TEAM_BACK[0]} {self.TEAM_BACK[1]} ou press \"b\""
                                if buttons else " ; un message est affiché en bas (lis screen / l'image) : press \"a\" le "
                                "passe, on revient à la page ou à la liste") + ")")
        cards = [px(at) for at in self.TEAM_TOPS]
        there = [max(c) - min(c) > 60 for c in cards]
        empty = [max(c) - min(c) < 30 for c in cards]
        if not there[0] or not all(t or e for t, e in zip(there, empty)) or float(white[166:186, 10:180].mean()) < 0.45:
            return None
        if (not back and max(px(self.TEAM_BACK)) - min(px(self.TEAM_BACK)) > 40) or not fighting():
            return None   # (the back button: blue, or greyed when a Pokémon must be sent)
        if party is None:
            party = self.party()
            self.enemies(party)
        mem = self.ram()
        order = mem[self.battle_at + self.BM_ORDER:self.battle_at + self.BM_ORDER + 6].tolist()
        named = sorted(order) == list(range(6))
        fighting = {v for v in getattr(self, "fighters", {}).values() if v is not None}
        red = (r > 200) & (g < 40) & (b < 20)
        cur = [j for j, (x, y) in enumerate(self.TEAM_CORNERS) if int(red[y:y + 8, x:x + 8].sum()) > 20]
        out, names = [], {}
        for j, c in enumerate(cards):
            if not there[j]:
                continue
            k = order[j] if named and order[j] < len(party) else None
            mon = party[k] if k is not None else None
            down = c[0] > c[1] + 40 and c[0] > c[2] + 40 or (mon is not None and not mon["hp"])
            what = "K.O." if down else "au combat" if k in fighting else ""
            name = f"{mon['nick']} N.{mon['level']} PV {mon['hp']}/{mon['max_hp']}" if mon else f"carte {j + 1}"
            names[j] = mon["nick"] if mon else f"carte {j + 1}"
            out.append(f"{name}{' (' + what + ')' if what else ''} touch {self.TEAM_SPOTS[j][0]} {self.TEAM_SPOTS[j][1]}")
        state = mem[self.battle_at - self.BM_CTX:self.battle_at - self.BM_CTX + 4].tolist() if self.battle_at >= self.BM_CTX else []
        item = any(v in ((6, 7) if self.family == "dp" else (7, 8)) for v in state[0:3:2])   # (the bag is open)
        head = ("sur quel Pokémon utiliser l'objet ? (le toucher l'utilise)" if item else
                "quel Pokémon envoyer au combat ? (toucher sa carte montre sa page, puis le bouton vert ECHANGER touch "
                f"{self.TEAM_SEND[0]} {self.TEAM_SEND[1]} l'envoie ; ni un K.O. ni un Pokémon déjà au combat)")
        return (f"battle_team ({head} ; {' ; '.join(out)} ; "
                + (f"cursor {cur[0] + 1}/6 = {names.get(cur[0], 'place vide')} ; " if len(cur) == 1 else
                   "pas de curseur (une flèche le montre) ; ")
                + (f"retour touch {self.TEAM_BACK[0]} {self.TEAM_BACK[1]} ou press \"b\"" if back else
                   "pas de retour : il faut envoyer un Pokémon") + ")")

    def fighter_name(self, place, party):
        """The Pokémon at a place of the battle's table, as the team names it (a foe, a partner's: its species)."""
        mon = (getattr(self, "places", None) or [None] * 4)[place]
        k = getattr(self, "fighters", {}).get(place)
        return party[k]["nick"] if k is not None and k < len(party) else mon["species"] if mon else "?"

    def double_note(self, party):
        """A double battle, for `menu:`: who fights where, who chooses now, its moves, how to aim."""
        places = getattr(self, "places", None) or [None] * 4
        partner = places[2] is not None and self.fighters.get(2) is None
        side = {0: "à gauche", 2: "à droite"}
        mine = [f"{self.fighter_name(k, party)} ({side[k]}{', K.O.' if not places[k]['hp'] else ''})"
                for k in (0, 2) if places[k] and not (k == 2 and partner)]
        foes = [f"{n} = {places[k]['species']} ({'à droite' if k == 1 else 'à gauche'} sur l'image"
                f"{', K.O.' if not places[k]['hp'] else ''})" for n, k in ((1, 1), (2, 3)) if places[k]]
        out = " ; COMBAT DOUBLE : au combat " + " et ".join(mine)
        if partner:
            out += (f", avec {places[2]['species']} N.{places[2]['level']} (à droite, PV {places[2]['hp']}/"
                    f"{places[2]['max_hp']}) d'un partenaire qui joue seul")
        out += " ; ennemis : " + ", ".join(foes)
        who, phase = self.battle_turn()
        if who is None:
            return out + " ; personne ne choisit en ce moment (le tour se joue, ou une question : ./g text, l'image)"
        name = self.fighter_name(who, party)
        k = self.fighters.get(who)
        moves = party[k]["moves"] if k is not None and k < len(party) else []
        out += (f" ; c'est à {name} ({side[who]}) de choisir : "
                + ", ".join(f"{i + 1} {m['name']} PP {m['pp']}/{m['max_pp']}" for i, m in enumerate(moves)))
        ally = 2 - who
        try:
            panels = self.target_panels(self.emu.frame()) if phase == "target" else None
        except Exception:  # noqa: BLE001
            panels = None
        if panels:
            label = {1: f"{places[1]['species'] if places[1] else '?'} (ennemi 1)",
                     3: f"{places[3]['species'] if places[3] else '?'} (ennemi 2)",
                     who: f"{name} (lui-même)", ally: f"{self.fighter_name(ally, party)} (son allié)"}
            spots = ", ".join(f"{label[p]} touch {self.TARGET_SPOTS[p][0]} {self.TARGET_SPOTS[p][1]}" for p in panels["lit"])
            cur = panels["cursor"]
            out += (f" ; l'écran tactile demande la cible de son attaque : {spots or 'aucun panneau allumé'}, ANNULER "
                    f"touch {self.CANCEL[0]} {self.CANCEL[1]} (retour aux attaques)"
                    + (" ; l'attaque touche les deux ennemis : un seul toucher la lance" if panels["both"] else "")
                    + (" ; curseur sur ANNULER" if cur == "cancel" else f" ; curseur sur {label[cur]}" if cur is not None
                       else " ; pas de curseur (une flèche le montre)")
                    + " ; ou ./g fight k [cible] reprend le choix")
        elif phase == "moves":
            out += " ; la liste de ses attaques est ouverte (./g fight k [cible] la prend telle quelle)"
        elif phase == "other":
            out += " ; un autre écran est ouvert (sac, équipe : regarde l'image ; B revient)"
        return out + (" ; ./g fight k [cible] " + ("pour ton Pokémon (cible 1 ou 2 = cet ennemi, 3 = celui du partenaire"
                                                    if partner else "pour chacun de tes Pokémon, l'un après l'autre "
                                                    "(cible 1 ou 2 = cet ennemi, 3 = ton autre Pokémon")
                      + " ; sans cible : l'ennemi debout qui a le moins de PV)")

    def learning_move(self):
        """A battle asks about a move to learn: the new move's name (strings of the name alone are alive then, for the
        question's buttons; not a move of the player's fighting Pokémon), None."""
        if not hasattr(self, "_move_ids"):
            self._move_ids = {self.name_of("moves", k, ""): k for k in range(1, 468)}
            self._move_ids.pop("", None)
        mem = self.ram()
        w = mem.view("<u4")
        known = set()
        for k in (0, 2) if self.battle_at is not None else ():
            m = self.battle_mon(self.battle_at + self.BM * k)
            known.update(m["move_ids"] if m else ())
        for i in np.flatnonzero(w == self.STRING_MAGIC).tolist():
            at = 4 * i - 4
            k = self._move_ids.get(self.buf_text(at)) if at >= 0 else None
            if k and k not in known and self.alive(at):
                return self.buf_text(at)
        return None

    # Gen 4, a move to learn, YES to "forget a move?" (seen: Pt, HG): the touch screen lists the learning
    # Pokémon's four moves (green, 2 x 2), the new move (red, bottom middle: its page only) and a blue back button
    # (bottom right: the game asks whether to stop learning); a move touched / taken with A shows its page: a red
    # button at the bottom (OUBLIER: forgotten for the new move; RETOUR on the new move's page), the blue back
    # button. Moves drawn (no strings): the picture tells the screen and the cursor (a red corner at the top left of
    # its button, shown after a first key); the moves are the learning Pokémon's (its name is alive).
    FORGET_SPOTS = ((64, 71), (191, 71), (64, 119), (191, 119), (128, 167), (235, 171))
    FORGET_CORNERS = ((2, 49), (129, 49), (2, 97), (129, 97), (65, 145), (217, 153))
    FORGET_BOXES = ((8, 40, 124, 92), (132, 40, 248, 92), (8, 96, 124, 140), (132, 96, 248, 140), (70, 146, 186, 186))

    def forget_screen(self, frame, party=None):
        """The move-forgetting screens' label (for `menu:`), None when they are not shown. party: the team as
        `read_state` has it (the fighting Pokémon's PP are the battle's)."""
        if frame is None or len(frame) < 384 or self.on_map():
            return None
        low = frame[192:384].astype(np.int16)
        r, g, b = low[:, :, 0], low[:, :, 1], low[:, :, 2]
        green, red, blue = (g > r + 40) & (g > b + 40), (r > g + 60) & (r > b + 40), b > r + 60

        def share(mask, x0, y0, x1, y1):
            return float(mask[y0:y1, x0:x1].mean())
        # (both have a purple band at the top (the Pokémon's name); the battle bag's item page has none, its
        # orange USE button and blue back button are placed alike)
        if share(blue, 220, 152, 250, 186) < 0.6 or share((b > g + 40) & (r > g + 20), 0, 0, 256, 30) < 0.5:
            return None
        listing = all(share(green, *box) > 0.4 for box in self.FORGET_BOXES[:4]) and share(red, *self.FORGET_BOXES[4]) > 0.4
        page = (not listing and share(red, 10, 150, 200, 186) > 0.5 and share(green, 8, 40, 248, 140) < 0.05
                and share(red, 8, 40, 248, 140) < 0.1)
        move = self.learning_move() if listing or page else None
        if not move:
            return None
        if page:
            whose = ""
            try:
                at = self.party_ui()
                k = int(self.ram()[at + 0x208D]) if at is not None else -1
                if party is None:
                    party = self.party()
                    self.enemies(party)
                alive = {self.buf_text(4 * i - 4) for i in np.flatnonzero(self.ram().view("<u4") == self.STRING_MAGIC).tolist()
                         if i and self.alive(4 * i - 4)}
                mons = [m for m in party if len(m["moves"]) == 4 and move not in [x["name"] for x in m["moves"]]]
                mon = next((m for m in mons if m["nick"] in alive), mons[0] if mons else None)
                if k == 4:
                    whose = f"page de {move}, la nouvelle capacité : son bouton rouge = RETOUR ; "
                elif 0 <= k < 4 and mon:
                    x = mon["moves"][k]
                    whose = f"page de {x['name']} ({x['type']}, PP {x['pp']}/{x['max_pp']}) de {mon['nick']} ; "
            except Exception:  # noqa: BLE001
                whose = ""
            return (f"forget_page ({whose}la page d'une capacité : son nom en haut de l'écran tactile, lis l'image ; bouton rouge "
                    f"du bas touch 104 168 : OUBLIER = l'oublier, {move} prend sa place (RETOUR sur la page de {move} : "
                    f"la liste) ; retour à la liste : touch 235 171 ou press \"b\")")
        mem = self.ram()
        w = mem.view("<u4")
        alive = {self.buf_text(4 * i - 4) for i in np.flatnonzero(w == self.STRING_MAGIC).tolist() if i and self.alive(4 * i - 4)}
        if party is None:
            party = self.party()
            self.enemies(party)   # (the fighting Pokémon's PP: the battle's, as the screen shows them)
        mons = [m for m in party if len(m["moves"]) == 4 and move not in [x["name"] for x in m["moves"]]]
        mon = next((m for m in mons if m["nick"] in alive), mons[0] if mons else None)
        names = ([f"{x['name']} ({x['type']}, PP {x['pp']}/{x['max_pp']})" for x in mon["moves"]] if mon else
                 [f"capacité {k + 1}" for k in range(4)]) + [f"{move} (la nouvelle : sa page seulement)", "retour"]
        cur = [k for k, (x, y) in enumerate(self.FORGET_CORNERS) if r[y, x] > 200 and g[y, x] < 40 and b[y, x] < 40]
        where = (f"cursor {cur[0] + 1}/6 = {names[cur[0]]} ; " if len(cur) == 1 else
                 "pas de curseur (le 1er appui d'une flèche ou de A le montre sur la 1re) ; ")
        short = [n.split(" (")[0] for n in names]
        spots = ", ".join(f"{n} touch {x} {y}" for n, (x, y) in zip(short, self.FORGET_SPOTS))
        return (f"forget_move (quelle capacité oublier pour apprendre {move} ? {where}"
                f"{mon['nick'] + ' : ' if mon else ''}{' / '.join(names[:4])} ; {names[4]} ; retour = ne pas l'apprendre "
                f"(le jeu demande s'il faut arrêter) ; écran tactile : {spots} ; une capacité choisie montre sa page, "
                f"OUBLIER la remplace)")

    def learn_question(self, frame, party):
        """A battle asks about a move to learn (two big buttons on the touch screen, red over blue, and the new
        move's name alive): its label for `menu:`, None. The learner: the team's Pokémon with four moves, not that
        one, whose name is alive (the question's template holds it next to the move's); the question: the battle's
        message buffer (an alive string ending with "?")."""
        if frame is None or len(frame) < 384 or self.on_map():
            return None
        low = frame[192:384, 20:236].astype(np.int16)
        r, g, b = low[:, :, 0], low[:, :, 1], low[:, :, 2]
        # (the buttons' shares, as play4's two_buttons4: red rows 40..100, blue 112..160; their shading varies)
        red = (r > 130) & (g < 110) & (r > g + 50)
        blue = (b > 90) & (r < 110) & (b > r + 40)
        if float(red[40:100].mean()) < 0.4 or float(blue[112:160].mean()) < 0.4:
            return None
        move = self.learning_move()
        if not move:
            return None
        mem = self.ram()
        w = mem.view("<u4")
        alive, asked = set(), ""
        for i in np.flatnonzero(w == self.STRING_MAGIC).tolist():
            at = 4 * i - 4
            if at < 0 or not self.alive(at):
                continue
            s = self.buf_text(at)
            alive.add(s)
            cap = int(mem[at:at + 2].view("<u2")[0])
            if 64 <= cap < 1024 and s.endswith("?"):
                asked = s
        mons = [m for m in party if move not in [x["name"] for x in m["moves"]]]
        mon = next((m for m in mons if m["nick"] in alive and len(m["moves"]) == 4), None) or next(
            (m for m in mons if m["nick"] in alive), None)
        question = " ".join(asked.split())
        return (f"learn_move (une attaque à apprendre : {move}{' pour ' + mon['nick'] if mon else ''}"
                + (f" ; question : « {question} »" if question else "")
                + " ; deux boutons sur l'écran tactile, leurs mots sur l'image : le rouge du haut touch 128 60, le "
                "bleu du bas touch 128 130 ; press \"a a\" prend le rouge : le premier A montre le curseur)")

    def battle_mon(self, at):
        mem = self.ram()
        if at < 0 or at + self.BM > RAM_LEN:
            return None
        sp = int(mem[at:at + 2].view("<u2")[0])
        level = int(mem[at + self.BM_LEVEL])
        hp, mx = (int(v) for v in mem[at + self.BM_HP:at + self.BM_HP + 8].view("<i4"))
        if not (1 <= sp <= 493 and 1 <= level <= 100 and 0 <= hp <= mx <= 999 and mx):
            return None
        name, types = self.species_of(sp)
        status = int.from_bytes(mem[at + self.BM_STATUS:at + self.BM_STATUS + 4].tobytes(), "little")
        return {"species": name, "dex": sp, "level": level, "hp": hp, "max_hp": mx, "types": types,
                "status": ram.status_text(status & 0x7F | status >> 4 & 8),   # (bit 7: badly poisoned)
                "uid": f"{int.from_bytes(mem[at + self.BM_PID:at + self.BM_PID + 4].tobytes(), 'little'):08x}",
                "ot": int.from_bytes(mem[at + self.BM_OT:at + self.BM_OT + 4].tobytes(), "little"),
                "move_ids": np.frombuffer(mem[at + self.BM_MOVES:at + self.BM_MOVES + 8].tobytes(), "<u2").tolist(),
                "pp": mem[at + self.BM_PP:at + self.BM_PP + 4].tolist()}

    def table_ok(self, t):
        """A battle's table starts at offset t: its context (BM_CTX before) is a heap block in use, and its first two
        places hold Pokémon."""
        return t >= self.BM_CTX and self.alive(t - self.BM_CTX) and bool(self.battle_mon(t)) and bool(self.battle_mon(t + self.BM))

    def find_table(self, party):
        """The battle's table by the team's personalities (a BattleMon's +0x68): the Pokémon at its first place, or at
        its third (my second one in a double battle); None."""
        w = self.ram().view("<u4")
        for m in party:
            for h in np.flatnonzero(w == int(m["uid"], 16)).tolist():
                at = 4 * h - self.BM_PID
                for t in (at, at - 2 * self.BM):
                    b = self.battle_mon(at) if at >= 0 else None
                    if b and b["dex"] == m["dex"] and self.table_ok(t):
                        return t
        return None

    def enemies(self, party):
        """The Pokémon in front in a battle ([] outside): the fighting Pokémon are in one table, the player's
        first; it is found by the species and the moves of a Pokémon of the team."""
        mem = self.ram()
        if self.battle_at is not None and not self.battle_mon(self.battle_at):
            self.battle_at = None
        if self.battle_at is None:
            if self.on_map() or not party:
                return []
            try:
                self.battle_at = self.find_table(party)
            except Exception:  # noqa: BLE001  (memory being rewritten: by the moves below)
                self.battle_at = None
            for m in party if self.battle_at is None else ():
                ids = (list(m.get("move_ids") or []) + [0, 0, 0, 0])[:4]
                sign = np.array([m["dex"]], "<u2").tobytes()
                moves = np.array(ids, "<u2").tobytes()
                raw = mem.tobytes()
                at = raw.find(moves)
                while at >= 0:
                    if at >= 12 and raw[at - 12:at - 10] == sign and self.table_ok(at - 12):
                        self.battle_at = at - 12
                        break
                    at = raw.find(moves, at + 2)
                if self.battle_at is not None:
                    break
        if self.battle_at is None:
            self.double = False
            return []
        # the table's four places: the player's first, the opponent's first, the player's second, the opponent's
        # second (the last two stay empty, all zero, in a single battle)
        slots = [self.battle_mon(self.battle_at + self.BM * k) for k in range(4)]
        foes, mons = [s for s in (slots[1], slots[3]) if s], [s for s in (slots[0], slots[2]) if s]
        self.double = slots[2] is not None or slots[3] is not None
        self.places = slots
        try:
            self.battle_copy(party)
        except Exception:  # noqa: BLE001  (memory being rewritten: next look)
            pass
        # the team's Pokémon that fight: their HP, PP and status of the battle (the team's copy is only brought
        # up to date when the battle ends). The same personality first (a move learnt in the battle is not in the
        # team's copy yet), then the same species and moves; a second place nobody of the team fills: a partner's
        taken = set()
        self.fighters = {}   # place in the table -> the Pokémon's number in the team (None: not of the team)
        for place in (0, 2):
            mine = slots[place]
            if not mine:
                continue

            def moves_of(m):
                return [i for i in m.get("move_ids") or [] if i]
            free = [k for k in range(len(party)) if k not in taken and party[k]["dex"] == mine["dex"]]
            # (the battle's own word first: each place's number in its trainer's team, 0xBA4 before the table)
            sel = int(mem[self.battle_at - self.BM_SLOT + place]) if self.battle_at >= self.BM_SLOT else None
            same = ([k for k in free if k == sel and party[k].get("uid") == mine["uid"]]
                    or [k for k in free if party[k].get("uid") == mine["uid"] and moves_of(party[k]) == moves_of(mine)]
                    or [k for k in free if party[k].get("uid") == mine["uid"]]
                    or [k for k in free if moves_of(party[k]) == moves_of(mine)])
            self.fighters[place] = same[0] if same else None
            if same:
                m = party[same[0]]
                m["hp"], m["status"] = mine["hp"], mine["status"]
                for move, pp in zip(m["moves"], mine["pp"]):
                    move["pp"] = pp
                taken.add(same[0])
        foe, mine = (foes or [None])[0], (mons or [None])[0]
        # wild or a trainer's: the opponent's trainer number is the one of the team's own Pokémon in front
        try:
            tid = self.trainer_id()
        except Exception:  # noqa: BLE001
            tid = None
        # (either number: the save's, or the leading Pokémon's own as before, should the save's be read wrong)
        own = {n for n in (tid, mine["ot"] if mine else None) if n is not None}
        self.battle_kind = 1 if not foe or not own or foe["ot"] in own else 2
        for mon in foes + mons:
            mon.pop("move_ids", None)
            mon.pop("pp", None)
            mon.pop("ot", None)
            mon.pop("uid", None)
        return foes

    def in_battle(self):
        return getattr(self, "battle_kind", 1) if self.battle_at is not None else 0

    def fighter(self, at):
        """A place of the battle's table (struct BattleMon, pokeplatinum battle_mon.h: stats +2, moves +0xC, IVs
        +0x14, stat stages +0x18 (HP, attack, defence, speed, sp. attack, sp. defence, accuracy, evasion; 6 neutral),
        weight +0x20, types +0x24, ability +0x27, level +0x34, friendship +0x35, item +0x78) as damage_ds wants it;
        None when empty."""
        if self.battle_mon(at) is None:
            return None
        import damage_ds
        raw = self.ram()[at:at + self.BM].tobytes()
        u16 = lambda o: int.from_bytes(raw[o:o + 2], "little")  # noqa: E731
        st = raw[0x18:0x20]
        return {"species": u16(0), "atk": u16(2), "def": u16(4), "spe": u16(6), "spa": u16(8), "spd": u16(0xA),
                "moves": [u16(0xC + 2 * j) for j in range(4)],
                "ivs": int.from_bytes(raw[0x14:0x18], "little") & 0x3FFFFFFF,
                "stages": {"atk": st[1], "def": st[2], "spa": st[4], "spd": st[5]}, "stages_all": list(st[1:]),
                "weight": int.from_bytes(raw[0x20:0x24], "little"),
                "types": [damage_ds.TYPES4[t] for t in raw[0x24:0x26] if t < len(damage_ds.TYPES4)],
                "ability": raw[0x27], "level": raw[0x34], "friendship": raw[0x35], "item": u16(0x78),
                "hp": int.from_bytes(raw[self.BM_HP:self.BM_HP + 4], "little", signed=True),
                "max_hp": int.from_bytes(raw[self.BM_HP + 4:self.BM_HP + 8], "little")}

    BC_FIELD = 0x180   # BattleContext.fieldConditionsMask (pokeplatinum battle_context.h), from the context's start

    def max_damage(self, k, i=0):
        """The never-caught guard's bound (server.unowned_guard): (the most HP move k (1-4) of my Pokémon that chooses
        now (the first one when nobody does) can take from the foe at place i of `enemies`, critical hit included;
        its HP; the move's name), or None when not known. damage_ds does the formula, the ROM's table of moves."""
        import damage_ds
        if self.battle_at is None or not 1 <= k <= 4:
            return None
        who = self.battle_turn()[0]
        who = who if who in (0, 2) else 0
        me = self.fighter(self.battle_at + self.BM * who)
        foes = [p for p in (1, 3) if self.battle_mon(self.battle_at + self.BM * p)]   # (as `enemies` lists them)
        foe = self.fighter(self.battle_at + self.BM * foes[i]) if me and i < len(foes) else None
        table = damage_ds.move_table(self.name, self.family)
        mid = me["moves"][k - 1] if me else 0
        if not foe or not 0 < mid < len(table):
            return None
        double = getattr(self, "double", False)
        partner = self.fighter(self.battle_at + self.BM * (2 - who)) if double else None
        # the weather: the battle context's field conditions (u32 +0x180: rain 0x3, sun 0x30; seen halving and
        # raising Flamethrower in Platinum)
        field = int(self.ram()[self.battle_at - self.BM_CTX + self.BC_FIELD:][:4].view("<u4")[0])
        weather = {w for w, bits in (("rain", 0x3), ("sun", 0x30)) if field & bits}
        got = damage_ds.max_damage(4, me, foe, mid, table[mid], partner, double, weather)
        return None if got is None else (got, foe["hp"], self.name_of("moves", mid))

    def trainer_id(self):
        """The player's trainer number (TID | SID << 16: what a wild Pokémon carries in battle), None."""
        g = self.general()
        t = g + self.sv["trainer"] if g is not None else self.party_at - self.trainer if self.party_at is not None else None
        return int(self.ram()[t + 0x10:t + 0x14].view("<u4")[0]) if t is not None and t >= 0 else None

    DEX_MARK = 0xBEEFCAFE   # the Pokédex's data starts with it; then one bit per species caught, then seen

    def dex_at(self):
        """Offset in RAM of the Pokédex's data, None when it is not there."""
        mem = self.ram()
        at = getattr(self, "dex_off", None)
        if at is None or int(mem[at:at + 4].view("<u4")[0]) != self.DEX_MARK:
            # (the game's code holds the mark too, lower in memory: the data is the first one after the team)
            hits = np.flatnonzero(np.frombuffer(mem.tobytes(), "<u4") == self.DEX_MARK) * 4
            after = [int(h) for h in hits if self.party_at is not None and h > self.party_at]
            at = self.dex_off = after[0] if after else None
        return at

    def owned(self, dex):
        """The Pokédex says this species was caught (None: not known now)."""
        at = self.dex_at() if 0 < dex <= 493 else None
        if at is None:
            return None
        return bool(int(self.ram()[at + 4 + (dex - 1) // 8]) >> ((dex - 1) % 8) & 1)

    # the National Pokédex's byte after the mark (PKHeX's DexUpgraded >= 3: D/P general block 0x1415, Pt 0x1643):
    # 1 in a D/P save at Spear Pillar's event and a Pt one on Route 224, 0 before; the byte before it is 1 once the
    # Pokédex is given (D/P). HG/SS: not found (None: the window tells it by the species seen)
    DEX_NATIONAL = {"dp": 0x139, "pt": 0x31B}

    def pokedex(self):
        """The window's Pokédex tab: {"owned", "seen": the flags as bytes (bit (national number - 1)), "national":
        the National Pokédex is given (None: not known)}. After the mark: caught +4, seen +0x44 (64 bytes each, 493
        bits used; the last bytes hold other things). None while the team is not found."""
        at = self.dex_at()
        if at is None:
            return None
        mem, off = self.ram(), self.DEX_NATIONAL.get(self.family)
        return {"owned": mem[at + 4:at + 4 + 62].tobytes(), "seen": mem[at + 0x44:at + 0x44 + 62].tobytes(),
                "national": bool(mem[at + off]) if off else None}

    # --- the game's options (the window's Réglages tab) -------------------------------------------------------
    # One u16 in the save's general block, 4 bytes before the trainer's name (PlayerData starts with it: pret's
    # Options): text speed bits 0-3 (0 slow .. 2 fast), sound 4-5 (0 stereo, 1 mono), battle style bit 6 (1 = set),
    # battle scene bit 7 (1 = off), button mode 8-9 (Platinum / Diamond / Pearl: normal, START = X, L = A; HeartGold /
    # SoulSilver: normal, L = A), frame 10-14 (TYPE 1..20). Checked by changing each one in the game's own menu (French
    # Platinum, Diamond, HeartGold; English Platinum) and reading the word after the menu applied it. The words are
    # the ROM's own options file (its number by family; "TYPE 20" at its place tells it is the right one).
    OPTION_TEXTS = {"pt": 220, "dp": 206, "hgss": 45}
    # where each word is in that file: labels, then the choices of each line, and the menu's words
    OPTION_AT = {"pt": {"text_speed": 3, "battle_scene": 4, "battle_style": 5, "sound": 6, "button_mode": 7, "frame": 8,
                        "speeds": 10, "scenes": 13, "styles": 15, "sounds": 17, "buttons": (19, 20, 21), "types": 22,
                        "menu": 0, "close": 42, "yes": 50},   # (Platinum: CLOSE asks YES / NO; so does B)
                 "hgss": {"text_speed": 1, "battle_scene": 2, "battle_style": 3, "sound": 4, "button_mode": 5,
                          "frame": 6,
                          "speeds": 9, "scenes": 12, "styles": 14, "sounds": 16, "buttons": (18, 19), "types": 20,
                          "menu": 0, "close": 7}}
    OPTION_AT["dp"] = {**OPTION_AT["pt"], "close": 9, "yes": None}
    # the lines in the order of the game's screen
    OPTION_ROWS = {"pt": ("text_speed", "sound", "battle_scene", "battle_style", "button_mode", "frame"),
                   "dp": ("text_speed", "battle_scene", "battle_style", "sound", "button_mode", "frame")}
    OPTION_ROWS["hgss"] = OPTION_ROWS["dp"]

    def option_texts(self):
        """The strings of the ROM's options file ([] when not found)."""
        if not hasattr(self, "_option_texts"):
            self._option_texts = []
            try:
                rom = rom4.Rom(games.rom_path(self.name))
                try:
                    data = next((d for d in (rom.file(p) for p in rom4.ARCHIVES) if d), None)
                finally:
                    rom.f.close()
                files = rom4.narc(data) if data else []
                n, at = self.OPTION_TEXTS[self.family], self.OPTION_AT[self.family]["types"]
                s = rom4.strings(files[n]) if n < len(files) else []
                if len(s) > at + 19 and s[at + 19].strip().endswith("20"):
                    self._option_texts = [t.strip() for t in s]
            except (OSError, ValueError, IndexError, StopIteration):
                pass
        return self._option_texts

    def fast_text(self):
        """The text speed set to fast (the options word before the trainer's name, bits 0-3 = 2: the save data in
        RAM the message printer reads): None when no save is loaded, "" when it was fast already, else what it was
        (French, for `./g state`)."""
        try:
            g = self.general()
            t = g + self.sv["trainer"] if g is not None else                 self.party_at - self.trainer if self.party_at is not None else None
            if t is None or t < 4:
                return None
            mem = self.ram()
            name = text4(mem[t:t + 16].view("<u2").tolist())
            if not name or "?" in name:
                return None
            b = int(mem[t - 4])
            if b & 15 == 2:
                return ""
            mem[t - 4] = (b & 0xF0) | 2
            return ("LENTE", "MOYENNE")[b & 15] if b & 15 < 2 else "?"
        except Exception:  # noqa: BLE001  (memory being rewritten: next time)
            return None

    def options(self):
        """The game's options as its menu shows them now (`option_item`s), None when no save is loaded."""
        try:
            g = self.general()
            t = g + self.sv["trainer"] if g is not None else \
                self.party_at - self.trainer if self.party_at is not None else None
            s = self.option_texts()
            if t is None or t < 4 or not s:
                return None
            mem = self.ram()
            name = text4(mem[t:t + 16].view("<u2").tolist())
            if not name or "?" in name:   # (the title screen's blank data, memory being rewritten)
                return None
            w = int(mem[t - 4:t - 2].view("<u2")[0])
            at = self.OPTION_AT[self.family]
            words = {"text_speed": OPTION_WORDS["speeds"], "battle_scene": OPTION_WORDS["scenes"],
                     "battle_style": OPTION_WORDS["styles"], "sound": OPTION_WORDS["sounds"]}
            got = {"text_speed": (w & 15, at["speeds"]), "battle_scene": (w >> 7 & 1, at["scenes"]),
                   "battle_style": (w >> 6 & 1, at["styles"]), "sound": (w >> 4 & 3, at["sounds"])}
            items = []
            for key in self.OPTION_ROWS[self.family]:
                if key in got:
                    v, first = got[key]
                    choices = [(s[first + k], fr, en) for k, (fr, en) in enumerate(words[key])]
                    items.append(option_item(key, s[at[key]], choices, v))
                elif key == "button_mode":
                    b = at["buttons"]
                    both = OPTION_WORDS["buttons"] if len(b) == 3 else OPTION_WORDS["buttons"][::2]
                    items.append(option_item(key, s[at[key]], [(s[k], fr, en) for k, (fr, en) in zip(b, both)],
                                             w >> 8 & 3))
                else:   # the frame: TYPE 1..20, with its picture (cut from the ROM the first time)
                    pics = getattr(self, "_frame_pics", None)
                    if pics is None:
                        try:
                            import icons
                            pics = icons.frames(self.name)
                        except Exception:  # noqa: BLE001  (no pictures: the names alone)
                            pics = []
                        self._frame_pics = pics
                    items.append(option_item(key, s[at[key]],
                                             [(s[at["types"] + k], f"Type {k + 1}", f"Type {k + 1}")
                                              for k in range(20)],
                                             w >> 10 & 31, pics))
            if any(i is None for i in items):
                return None
            # how to get there, short (the panel shows it on one line; the order adds "leave with B, it may ask"):
            # Platinum asks on leaving (B, then YES); the others keep the change with their CONFIRM line
            keep = ("", "") if at.get("yes") else (f" ; garder : {s[at['close']]}", f"; keep: {s[at['close']]}")
            return {"rom_lang": ROM_LANGS.get(games.GAMES[self.name]["lang"], "en"),
                    "menu": {"fr": f"X, {s[at['menu']]}{keep[0]}", "en": f"X, {s[at['menu']]}{keep[1]}"},
                    "items": items}
        except Exception:  # noqa: BLE001  (memory being rewritten: next look)
            return None

    # --- the PC's boxes -----------------------------------------------------------------------------------------
    # PCStorage, in the save right after its general block (PKHeX's SAV4 layouts; checked by the box names' place in
    # RAM in the French Diamond, Platinum and HeartGold): (its offset from the general block, the first box in it, a
    # box's length, the 18 names (20 u16 each) in it, the current box (u32) in it)
    STORAGE = {"dp": (0xC100, 4, 0xFF0, 0x11EE4, 0), "pt": (0xCF2C, 4, 0xFF0, 0x11EE4, 0),
               "hgss": (0xF700, 0, 0x1000, 0x12008, 0x12000)}
    BOX_COUNT = 18

    def storage_at(self):
        """Offset in RAM of the PCStorage, None when no save is loaded."""
        g = self.general()
        if g is None:
            if self.party_at is None:
                self.party()
            if self.party_at is not None:
                g = self.party_at - self.sv["party"]
        return None if g is None else g + self.STORAGE[self.family][0]

    def box_mon(self, raw, slot):
        """One stored Pokémon in the window's form, None when the slot is empty."""
        m = decode_box(raw)
        if not m:
            return None
        groups = growth_groups(self.name, 19)
        group = groups[m["species"]] if m["species"] < len(groups) else 0
        level = level_of(m["exp"], group)
        name, types = self.species_of(m["species"])
        out = {"slot": slot, "species": name, "dex": m["species"],
               "level": level, "nick": m["nick"], "uid": f"{m['pid']:08x}",
               "gender": m["gender"], "shiny": m["shiny"],
               "item": self.name_of("items", m["item"], "") if m["item"] else "", "egg": m["egg"]}
        out.update(box_card(self, m, 4, level, group, types, self.move_and_pp))
        return out

    def move_and_pp(self, mid, pp):
        """box_card's `move`: the move's line and its base PP (0: not in the Gen 3 table)."""
        e = self.moves[mid] if 0 < mid < len(self.moves) else {}
        return self.move_of(mid, pp), e.get("pp", 0) or 0

    def boxes(self):
        """The PC's boxes as the save has them now: {"current", "capacity", "boxes": [{"name", "mons": [None or a
        Pokémon]}]}; None when no save is loaded (title screen). Decoded again only when their bytes change."""
        try:
            st = self.storage_at()
            if st is None:
                return None
            first, size, names, cur = self.STORAGE[self.family][1:]
            mem = self.ram()
            end = st + names + 0x28 * self.BOX_COUNT
            if end > RAM_LEN:
                return None
            raw = mem[st:end].tobytes()
            cache = getattr(self, "_boxes", None)
            if cache and cache[0] == raw:
                return self.with_shown(cache[1])
            current = int.from_bytes(raw[cur:cur + 4], "little")
            if current >= self.BOX_COUNT:
                return None   # (not a storage: a save being loaded)
            out = []
            for k in range(self.BOX_COUNT):
                at = first + size * k
                name = rom4.text(np.frombuffer(raw[names + 0x28 * k:names + 0x28 * (k + 1)], "<u2").tolist()).strip()
                out.append({"name": name, "mons": [self.box_mon(raw[at + BOX_MON * s:at + BOX_MON * (s + 1)], s)
                                                   for s in range(30)]})
            if not all(b["name"] for b in out):
                return None
            result = {"current": current, "capacity": 30, "boxes": out}
            self._boxes = (raw, result)
            return self.with_shown(result)
        except Exception:  # noqa: BLE001  (memory being rewritten: next look)
            return None

    def with_shown(self, result):
        """HeartGold / SoulSilver write the current box when the storage screen closes: while it is open, "current" is
        the box it shows (Diamond / Pearl / Platinum keep the current box up to date themselves)."""
        a = getattr(self, "app_at", None)
        if self.family != "hgss" or a is None:
            return result
        try:
            st = self.storage_at()
            if st is None or self.u32(RAM0 + a + 4) != RAM0 + st or not self.alive(a):
                return result
            shown = int(self.ram()[a + 0x1F])
            return {**result, "current": shown} if shown < len(result["boxes"]) else result
        except Exception:  # noqa: BLE001
            return result

    # --- the storage system's screen (Diamond / Pearl / Platinum) -------------------------------------------------
    # The box application (overlay 19) keeps its state in one heap block that starts with the PCStorage and Party
    # pointers (what finds it; again at +0x120), then (found by watching it while moving through the screens of
    # the French Diamond and Platinum: the same offsets in both):
    #   +0x08 the Pokémon under the cursor (BoxPokemon*), +0x0C where the cursor is (0 a box slot, 1 a party slot,
    #   2 the box's title, 3 the PARTY POKéMON button, 4 CLOSE BOX), +0x0D column, +0x0E row, +0x0F slot (0..29),
    #   +0x10 party slot (0..5, two columns), +0x12 a Pokémon under the cursor, +0x13 2 while a Pokémon is held
    #   (MOVE), +0x14 the held one's copy, +0x40 the box shown, +0x48 the mode (0 deposit, 1 withdraw, 2 move,
    #   3 items), +0x74 the open menu's entries (u32 ids), +0x94 its cursor, +0x95 its count, +0x97 its kind (0 a
    #   yes / no question, 1 a Pokémon's, 2 the box's, 3 wallpapers), +0x98 the box chosen in the box list (JUMP),
    #   +0x112 the item held (MOVE ITEMS), +0x1AC the sub-task running (0: the cursor moves freely; a menu, the box
    #   list, a question, the summary...), +0xA620 a window over the box (a menu or the box list), +0xA622 it is a
    #   menu. The ids are entries 24 + id of the ROM's box texts (msg file 14 Diamond / Pearl, 18 Platinum).
    BOX_TEXTS = {"dp": 14, "pt": 18}
    BOX_MODES = ("DÉPOSER", "RETIRER", "DÉPLACER", "DÉPLACER OBJETS")

    def box_texts(self):
        """The strings of the ROM's box text file ([] when not found)."""
        if not hasattr(self, "_box_texts"):
            self._box_texts = []
            n = self.BOX_TEXTS.get(self.family)
            try:
                rom = rom4.Rom(games.rom_path(self.name))
                try:
                    data = next((d for d in (rom.file(p) for p in rom4.ARCHIVES) if d), None)
                finally:
                    rom.f.close()
                files = rom4.narc(data) if data and n is not None else []
                s = [t.strip() for t in rom4.strings(files[n])] if n is not None and n < len(files) else []
                if len(s) >= 80 and s[24] and s[78]:
                    self._box_texts = s
            except (OSError, ValueError, IndexError):
                pass
        return self._box_texts

    def box_app(self):
        """Offset in RAM of the box application's block, None when the storage system is not open."""
        st = self.storage_at()
        if st is None:
            return None
        g = st - self.STORAGE[self.family][0]
        want = (RAM0 + st, RAM0 + g + self.sv["party"] - 8)
        a = getattr(self, "app_at", None)
        if a is not None and self.u32(RAM0 + a) == want[0] and self.u32(RAM0 + a + 4) == want[1] and self.alive(a):
            return a
        self.app_at = None
        if time.time() - getattr(self, "app_looked", 0.0) < 0.5:   # (the whole memory: not at every look)
            return None
        self.app_looked = time.time()
        w = self.ram().view("<u4")
        for i in np.flatnonzero((w[:-1] == want[0]) & (w[1:] == want[1])).tolist():
            # (its block in use; the view's part at +0x120 starts with the same two pointers)
            if self.alive(4 * i) and self.u32(RAM0 + 4 * i + 0x120) == want[0]:
                self.app_at = 4 * i
                return self.app_at
        return None

    def storage_screen(self):
        """The storage system's screen while it is open (from its memory, no picture): a dict with "text" (the line
        for the agent, French), "screen", "mode", "box", "cursor", "mon", "held", "menu"...; None when it is not
        open."""
        if self.family == "hgss":
            return self.hgss_storage()
        try:
            a = self.box_app()
            if a is None:
                return None
            mem, labels = self.ram(), self.box_texts()
            b = mem[a:a + 0x120]
            boxes = self.boxes() or {"boxes": []}
            shown = int(b[0x40])
            mode = int(b[0x48])
            if shown >= self.BOX_COUNT or mode > 3:
                return None
            box = boxes["boxes"][shown] if shown < len(boxes["boxes"]) else {"name": f"{shown + 1}", "mons": []}
            area, col, row, slot, pslot = (int(v) for v in b[0x0C:0x11])
            out = {"screen": "box", "mode": ("deposit", "withdraw", "move", "items")[mode], "box": shown,
                   "box_name": box["name"], "cursor": {}, "mon": None, "held": None, "menu": None}
            # the Pokémon under the cursor (in a box or the party), the one held (MOVE), the item held (MOVE ITEMS)
            under = self.u32(RAM0 + a + 8)
            if b[0x12] and self.is_ptr(under):
                o = under - RAM0
                out["mon"] = self.box_mon(mem[o:o + BOX_MON].tobytes(), slot if area == 0 else pslot)
            held = self.u32(RAM0 + a + 0x14)
            if b[0x13] == 2 and self.is_ptr(held):
                o = held - RAM0
                out["held"] = self.box_mon(mem[o:o + BOX_MON].tobytes(), None)
            item = int(mem[a + 0x112:a + 0x114].view("<u2")[0])
            if mode == 3 and 0 < item < 600:
                out["held_item"] = self.name_of("items", item, "")
            place = ("box", "party", "title", "party_button", "close_button")[area] if area < 5 else "?"
            out["cursor"] = {"place": place}
            if area == 0:
                out["cursor"].update(slot=slot, row=row, col=col)
            elif area == 1:
                out["cursor"].update(party_slot=pslot)
            # what covers the box: a menu, the box list, another screen (summary, naming, marks)
            task = self.u32(RAM0 + a + 0x1AC)
            window, is_menu = int(mem[a + 0xA620]), int(mem[a + 0xA622])
            if is_menu:
                n, k, kind = int(b[0x95]), int(b[0x94]), int(b[0x97])
                ids = mem[a + 0x74:a + 0x74 + 4 * min(n, 8)].view("<u4").tolist()
                opts = [labels[24 + i] if 24 + i < len(labels) else f"#{i}" for i in ids]
                out["screen"] = "question" if kind == 0 else "menu"
                out["menu"] = {"kind": ("question", "mon", "box", "wallpaper")[kind] if kind < 4 else str(kind),
                               "options": opts, "cursor": k}
            elif window:
                out["screen"] = "box_list"
                out["jump"] = int(b[0x98])
            elif task:
                out["screen"] = "other"
            elif area == 1:
                out["screen"] = "party"
            out["text"] = self.storage_text(out, box, boxes)
            return out
        except Exception:  # noqa: BLE001  (memory being rewritten: next look)
            return None

    # HeartGold / SoulSilver: the storage screen's arguments (a heap block: +4 the PCStorage, +8 the Party, the same
    # two pointers that find Diamond's; +0x1F the box shown, +0x25 the box picked in the box strip, +0x30 the number of
    # the screen's step, +0x34 its main block, whose +0x2C is the cursor's block). The cursor: +4 the table of its
    # places (8 bytes each: x, y on the bottom screen, ...), +0xD the place now. The table tells the screen: the box
    # (30 slots, the title at (84, 16), a Pokémon's side menu at x 212, SEE YA! / CANCEL at (224, 168), PARTY at
    # (44, 168)), the deposit's team panel (6 places at x 40 / 80), a Pokémon held (the box, the team at x 192 / 232,
    # CANCEL at (212, 162), the box strip at y 23), the box's menu (the strip, then OTHER BOX / WALLPAPER / NAME at x
    # 212, CLOSE at (224, 168)). Questions: hgss_yes_no (YES / NO touch buttons). The labels: the ROM's box texts
    # (a/0/2/7 file 24). The mode: the step of each mode's screens (same in the English HeartGold), remembered while
    # the screen stays open and no state is loaded. Found on the French HeartGold.
    HGSS_BOX_TEXTS = 24
    HGSS_STEPS = {0x58: "withdraw", 0x59: "withdraw", 0x6F: "deposit", 0x4A: "move", 0x4B: "move", 0x73: "move",
                  0x74: "move", 0x76: "items"}
    # a Pokémon's side menu by mode (entries of the box texts), its RETOUR apart at (224, 168)
    HGSS_SIDE = {"withdraw": (69, 65, 67, 68), "deposit": (70, 65, 67, 68), "move": (61, 65, 66, 67, 68)}

    def hgss_words(self):
        """The ROM's box texts (HeartGold / SoulSilver; [] when not found)."""
        if not hasattr(self, "_hgss_words"):
            self._hgss_words = []
            try:
                rom = rom4.Rom(games.rom_path(self.name))
                try:
                    data = next((d for d in (rom.file(p) for p in rom4.ARCHIVES) if d), None)
                finally:
                    rom.f.close()
                files = rom4.narc(data) if data else []
                n = self.HGSS_BOX_TEXTS
                s = [t.strip().replace("\n", " ") for t in rom4.strings(files[n])] if n < len(files) else []
                if len(s) > 81 and s[62] and s[76]:
                    self._hgss_words = s
            except (OSError, ValueError, IndexError):
                pass
        return self._hgss_words

    def hgss_storage(self):
        try:
            st = self.storage_at()
            if st is None:
                return None
            g = st - self.STORAGE[self.family][0]
            want = (RAM0 + st, RAM0 + g + self.sv["party"] - 8)
            a = getattr(self, "app_at", None)
            if a is None or self.u32(RAM0 + a + 4) != want[0] or self.u32(RAM0 + a + 8) != want[1] or not self.alive(a):
                self.app_at = None
                if time.time() - getattr(self, "app_looked", 0.0) < 0.5:   # (the whole memory: not at every look)
                    return None
                self.app_looked = time.time()
                w = self.ram().view("<u4")
                for i in np.flatnonzero((w[:-1] == want[0]) & (w[1:] == want[1])).tolist():
                    if self.alive(4 * i - 4) and self.is_ptr(self.u32(RAM0 + 4 * i - 4 + 0x34)):
                        self.app_at = 4 * i - 4
                        break
                a = self.app_at
                if a is None:
                    return None
            mem = self.ram()
            main = self.u32(RAM0 + a + 0x34)
            cur = self.u32(main + 0x2C) if self.is_ptr(main) else 0
            table = self.u32(cur + 4) if self.is_ptr(cur) else 0
            if not self.is_ptr(cur) or not self.is_ptr(table):
                return None
            shown, strip, step = int(mem[a + 0x1F]), int(mem[a + 0x25]), int(mem[a + 0x30])
            index = int(mem[cur - RAM0 + 0xD])
            boxes = self.boxes()
            if shown >= self.BOX_COUNT or not boxes:
                return None
            mode = self.HGSS_STEPS.get(step)
            loads = load_count(self.emu)
            known = getattr(self, "storage_mode", (None, None, None))
            if mode:
                self.storage_mode = ((a, main), mode, loads)
            elif known[0] == (a, main) and known[2] == loads:   # (the same screen: no state loaded since)
                mode = known[1]
            elif getattr(self, "pc_choice", (None, None))[1] == loads:   # (just opened: the PC menu's choice)
                mode = self.pc_choice[0]
            words = self.hgss_words()
            word = lambda k: words[k] if k < len(words) else f"#{k}"   # noqa: E731
            t = table - RAM0
            places = [(int(mem[t + 8 * k]), int(mem[t + 8 * k + 1])) for k in range(48)]
            here = places[index] if index < 48 else (0, 0)
            party = self.party()
            menu = jump = other = held = None
            side = sorted((k for k in range(31, 44) if places[k][0] == 212 and 40 <= places[k][1] <= 136),
                          key=lambda k: places[k][1])
            if places[0] == (24, 36) and places[30] == (84, 16):   # the box
                if index < 30:
                    cursor = {"index": index, "place": "box", "slot": index}
                    # (the Pokémon a MOVE will pick up: the held one is not told apart in memory, the box keeps it
                    # at its place until it is put down)
                    self.hgss_under = ((a, main), loads, shown, index)
                elif index == 30:
                    cursor = {"index": index, "place": "title"}
                elif index in side:
                    cursor = {"index": index, "place": "menu"}
                    ids = self.HGSS_SIDE.get(mode, ())
                    opts = ([word(k) for k in ids] if len(ids) == len(side) else
                            [f"bouton {k + 1}" for k in range(len(side))]) + [word(71)]
                    menu = {"kind": "mon", "options": opts, "cursor": side.index(index)}
                elif here == (224, 168) and side and index > side[0]:   # (the side menu's RETOUR)
                    cursor = {"index": index, "place": "menu"}
                    ids = self.HGSS_SIDE.get(mode, ())
                    opts = ([word(k) for k in ids] if len(ids) == len(side) else
                            [f"bouton {k + 1}" for k in range(len(side))]) + [word(71)]
                    menu = {"kind": "mon", "options": opts, "cursor": len(opts) - 1}
                else:
                    name = {(224, 168): word(62), (44, 168): word(60),
                            (140, 168): word(61) if mode == "move" else "du milieu, en bas"}.get(here, f"place {index}")
                    cursor = {"index": index, "place": "button", "name": name}
            elif places[0] == (24, 36) and places[30][0] == 192:   # a Pokémon held: the box, the team, the strip
                under = getattr(self, "hgss_under", None) if step in (0x73, 0x74) else None   # (not: putting down)
                if under and under[0] == (a, main) and under[1] == loads and under[2] < len(boxes["boxes"]):
                    held = boxes["boxes"][under[2]]["mons"][under[3]]
                if step in (0x73, 0x74):
                    held = held or {"slot": None, "species": "?", "nick": "un Pokémon", "level": "?", "egg": False,
                                    "gender": None, "shiny": False, "item": ""}
                team = sorted((k for k in range(30, 36)), key=lambda k: (places[k][1] // 32, places[k][0]))
                if index < 30:
                    cursor = {"index": index, "place": "box", "slot": index}
                elif index in team:
                    cursor = {"index": index, "place": "party", "party_slot": team.index(index)}
                elif here[1] == 23:
                    cursor = {"index": index, "place": "button", "name": f"bande des boîtes, « {boxes['boxes'][strip]['name']} »"
                              if strip < len(boxes["boxes"]) else "bande des boîtes"}
                else:
                    cursor = {"index": index, "place": "button",
                              "name": word(73) if here == (212, 162) else f"place {index}"}
            elif places[0] == (40, 52) and places[1] == (80, 60):   # the deposit's team panel
                if index < 6:
                    cursor = {"index": index, "place": "party", "party_slot": index}
                elif index in side or (here == (224, 168) and side):
                    cursor = {"index": index, "place": "menu"}
                    ids = self.HGSS_SIDE.get(mode, ())
                    opts = ([word(k) for k in ids] if len(ids) == len(side) else
                            [f"bouton {k + 1}" for k in range(len(side))]) + [word(71)]
                    menu = {"kind": "mon", "options": opts, "cursor": side.index(index) if index in side else len(opts) - 1}
                else:
                    cursor = {"index": index, "place": "button", "name": word(71) if here == (224, 168) else f"place {index}"}
            elif places[0][1] == 23 and places[0][0] == 43:   # the box's menu, its box strip
                buttons = sorted((k for k in range(6, 16) if places[k][0] == 212 and places[k][1] <= 136),
                                 key=lambda k: places[k][1])
                opts = [word(k) for k in (77, 78, 27)][:len(buttons)] + [word(76)]
                if index < 6:   # (the strip: the box picked, then the menu's buttons under it)
                    cursor = {"index": index, "place": "menu"}
                    name = boxes["boxes"][strip]["name"] if strip < len(boxes["boxes"]) else str(strip + 1)
                    menu = {"kind": "box", "options": [f"bande des boîtes (gauche / droite) : « {name} » (boîte "
                                                       f"{strip + 1})"] + opts, "cursor": 0}
                else:
                    cursor = {"index": index, "place": "menu"}
                    k = buttons.index(index) if index in buttons else len(opts) - 1
                    name = boxes["boxes"][strip]["name"] if strip < len(boxes["boxes"]) else str(strip + 1)
                    menu = {"kind": "box", "options": [f"bande des boîtes : « {name} »"] + opts, "cursor": k + 1}
            else:
                cursor = {"index": index, "place": "other"}
                other = "un autre écran du système de stockage (fonds, nom, marques, résumé...) ou une transition : B revient"
            try:
                yn = self.hgss_yes_no()
            except Exception:  # noqa: BLE001
                yn = None
            if yn:
                (k, spots), yes, no = yn, self.word("yes"), self.word("no")
                menu = {"kind": "question", "options": [yes, no], "cursor": k,
                        "touch": [list(spots[0]), list(spots[1])]}
            out, text = touch_storage(boxes, shown, mode, cursor, party, menu, held, None, jump, other)
            out["step"] = step
            out["text"] = text
            return out
        except Exception:  # noqa: BLE001  (memory being rewritten: next look)
            return None

    def pc_menu(self):
        """The storage system's first menu (DEPOSIT / WITHDRAW / MOVE POKéMON / MOVE ITEMS / SEE YA!), a script's
        list with a line of help under it: (cursor, labels, touch buttons note) or None. Its entries (String*, u32
        number) are numbered 0 1 2 3 5 (4 is not offered); the cursor is the u16 just before them in Diamond /
        Platinum; HeartGold / SoulSilver show them as touch buttons in two columns (list_cursor's "buttons")."""
        w = self.ram().view("<u4")
        n = len(w) - 10
        hit = np.flatnonzero((w[1:n + 1] == 0) & (w[3:n + 3] == 1) & (w[5:n + 5] == 2) & (w[7:n + 7] == 3)
                             & (w[9:n + 9] == 5) & (w[0:n] >= RAM0) & (w[0:n] < RAM0 + RAM_LEN))
        for i in hit.tolist():
            labels = [self.buf_text(int(w[i + 2 * k]) - RAM0) for k in range(5)]
            if all(labels) and all(self.alive(int(w[i + 2 * k]) - RAM0) for k in range(5)):
                labels = [t.replace("\n", " ") for t in labels]
                if self.family == "hgss":
                    cur = self.list_cursor(4 * i, 5)
                    return (cur[0] if cur else None), labels, self.hgss_buttons(cur, labels)
                k = int(self.ram()[4 * i - 2:4 * i].view("<u2")[0])
                return (k if k < 5 else None), labels, ""
        return None

    def storage_text(self, s, box, boxes):
        """The `menu:` line of the storage screen (French, for the agent)."""
        mode = self.BOX_MODES[("deposit", "withdraw", "move", "items").index(s["mode"])]
        party, close = ("EQUIPE POKéMON", "FERMER") if self.french else ("PARTY POKéMON", "CLOSE")   # (the game's)
        n = len(boxes["boxes"]) or self.BOX_COUNT
        filled = [f"{m['slot'] + 1} {mon_words(m)}" for m in box["mons"] if m]
        head = (f"Système de stockage, {mode} ; boîte {s['box'] + 1}/{n} « {box['name']} » "
                f"({len(filled)}/30{' : ' + ', '.join(filled) if filled else ''})")
        c = s["cursor"]
        if c["place"] == "box":
            where = f"case {c['slot'] + 1} (ligne {c['row'] + 1}, colonne {c['col'] + 1}) : {mon_words(s['mon'])}"
        elif c["place"] == "party":
            where = f"équipe, place {c['party_slot'] + 1} (2 colonnes) : {mon_words(s['mon'])}"
        else:
            where = {"title": "titre de la boîte (gauche / droite : boîte précédente / suivante, A : menu de la boîte)",
                     "party_button": f"bouton {party}", "close_button": f"bouton {close}"}.get(c["place"], c["place"])
        parts = [head, f"curseur : {where}"]
        if s["held"]:
            parts.append(f"tenu par la main : {mon_words(s['held'])} (A le pose)")
        if s.get("held_item"):
            parts.append(f"objet tenu par la main : {s['held_item']} (A le donne)")
        if s["menu"]:
            m = s["menu"]
            k = m["cursor"]
            what = {"question": "question", "mon": "menu du Pokémon", "box": "menu de la boîte",
                    "wallpaper": "fonds"}.get(m["kind"], "menu")
            sel = f"cursor {k + 1}/{len(m['options'])} = {m['options'][k]} ; " if k < len(m["options"]) else ""
            return f"storage_menu ({what} : {sel}{' / '.join(m['options'])} ; B : retour ; {' ; '.join(parts)})"
        if s["screen"] == "box_list":
            k = s["jump"]
            name = boxes["boxes"][k]["name"] if k < len(boxes["boxes"]) else str(k + 1)
            return (f"storage_box_list (choix de la boîte : « {name} » (boîte {k + 1}/{n}) ; gauche / droite, A pour "
                    f"y aller, B : retour ; {' ; '.join(parts)})")
        if s["screen"] == "other":
            return f"storage_other (un autre écran est ouvert sur le système de stockage (résumé, nom, marques...) ; B pour revenir ; {' ; '.join(parts)})"
        keys = f"croix : déplacer le curseur, A : menu du Pokémon ou du bouton, B : quitter ({close})"
        return f"storage ({' ; '.join(parts)} ; {keys})"

    def read_state(self):
        st = super().read_state()
        try:
            st["party"] = self.party()
        except Exception:  # noqa: BLE001  (memory being rewritten: next look)
            st["party"] = []
        try:
            at = self.dex_at()
            if at is not None and st["party"]:
                st["dex_owned"] = int(np.unpackbits(np.frombuffer(self.ram()[at + 4:at + 4 + 62].tobytes(), np.uint8)).sum())
        except Exception:  # noqa: BLE001
            pass
        g = self.general()
        t = g + self.sv["trainer"] if g is not None else self.party_at - self.trainer if self.party_at is not None else None
        if t is not None:
            mem = self.ram()
            name = text4(mem[t:t + 16].view("<u2").tolist())
            if name and "?" not in name:
                st["player"] = name
                st["money"] = int(mem[t + 0x14:t + 0x18].view("<u4")[0])
                st["badges"] = [n for k, n in enumerate(self.badge_names) if mem[t + 0x1A] >> k & 1]
        try:
            st["bag"] = [it for _, items in self.pockets(moves=True) for it in items]
        except Exception:  # noqa: BLE001
            st["bag"] = []
        p = self.player()
        if p:
            mid = self.map_id()
            place = self.place(mid)
            st.update(blind=False, map=f"{place}, carte {mid}" if place else f"carte {mid}", map_id=mid, x=p[2], y=p[3],
                      facing=self.facing(),
                      grid=self.grid())
        else:
            st["map"] = f"{self.console} : hors carte (combat, menu ou intro), le reste à l'image"
        foes = self.enemies(st["party"])
        if foes:
            st["battle"] = self.in_battle() or 1
            st["enemies"] = foes
            st["enemy"] = next((f for f in foes if f["hp"]), foes[0])   # (a double battle: the first one still up)
            try:   # (the opposing trainers' whole parties, a ball each)
                balls = self.foe_party() if st["battle"] == 2 else None
            except Exception:  # noqa: BLE001  (memory being rewritten: next look)
                balls = None
            if balls:
                st["foe_party"] = balls
            st["menu"] = ("combat en cours (./g fight 1..4, ./g run, ou le stylet)" if st["battle"] == 1 else
                          "combat de dresseur en cours (./g fight 1..4, ou le stylet ; ni fuite ni capture)")
            if getattr(self, "double", False):
                st["menu"] += self.double_note(st["party"])
            try:
                forget = self.forget_screen(self.emu.frame(), st["party"])
            except Exception:  # noqa: BLE001  (memory being rewritten: next look)
                forget = None
            if forget:
                st["menu"] = forget
            try:
                team = None if forget else self.team_screen(self.emu.frame(), st["party"])
            except Exception:  # noqa: BLE001
                team = None
            if team:
                st["menu"] = team
            try:
                learn = None if forget or team else self.learn_question(self.emu.frame(), st["party"])
            except Exception:  # noqa: BLE001
                learn = None
            if learn:
                st["menu"] = learn
        self.read_menus() if p else None
        st["screen"] = [line for s in self.said for line in s.split("\n") if line.strip()][-8:] or None
        if getattr(self, "save_note", ""):
            st["screen"] = (st["screen"] or []) + [self.save_note]
        if getattr(self, "menu_note", ""):
            st["menu"] = self.menu_note
        elif self.choices and st["screen"]:
            st["menu"] = "choix à l'écran : " + " / ".join(self.choices)
        elif p and self.busy() and self.on_map():
            st["menu"] = "une scène ou un dialogue est en cours (./g text pour avancer)"
        elif p and self.on_map() and self.signpost() is not None:
            st["menu"] = self.sign_note(self.signpost())
        # the PC's storage system: its first menu (a script's list), then its own screen (no picture needed)
        try:
            storage = self.storage_screen()
            pcm = self.pc_menu() if not storage and p and self.busy() else None
        except Exception:  # noqa: BLE001  (memory being rewritten: next look)
            storage = pcm = None
        if storage:
            st["menu"] = storage["text"]
            st["storage"] = {k: v for k, v in storage.items() if k != "text"}
        elif pcm:
            k, labels, touch = pcm
            # (the mode the storage screen opens in: HG/SS's first steps do not tell it)
            self.pc_choice = (("deposit", "withdraw", "move", "items", None)[k] if k is not None else None,
                              load_count(self.emu))
            sel = f"cursor {k + 1}/{len(labels)} = {labels[k]} ; " if k is not None else ""
            st["menu"] = f"pc_menu (système de stockage des Pokémon : {sel}{' / '.join(labels)}{touch})"
            self.choices = labels
        return st


# --- the Pokédex's pages (pokedex.py's dex.json: the window's bubble) ---------------------------------------------
# The text archive's files of a species' page in the game's own language, by the game's code (3 letters):
# descriptions, heights, weights, categories (index = national number; found in the French and English ROMs). A ROM
# holds both versions' descriptions: D/P 615 Diamond, 616 Pearl; Platinum Diamond's (698), Pearl's, the five
# languages of its Pokédex's language option, then its own (706); HG/SS 803 HeartGold, 804 SoulSilver; B/W 235 White,
# 236 Black (TRAP: the second one is Black's, seen in the French Black); Black 2 / White 2 one set for both (442; 443
# is blank). The other languages' words follow the categories' file (Platinum, HG/SS, Gen 5). Heights and weights
# are written as the page shows them ("0,7 m", "6,9 kg"; the English ROMs
# "2’04”", "15.2 lbs.", Gen 5 "2'04\""); their numbers (decimetres, hectograms) are in the Pokédex's data in Gen 4
# (zukan_data.narc / a/0/7/4: file 0 heights, file 1 weights, u32 per species) and the base stats in Gen 5 (u16
# +0x24, +0x26). Platinum and HG/SS give Giratina's Origin Forme there and in the first file of heights and
# weights (the next file has the Altered Forme's), D/P and Gen 5 its Altered Forme.
DEX_FILES = {"ADA": (615, 620, 619, 621), "APA": (616, 620, 619, 621), "CPU": (706, 709, 707, 711),
             "IPK": (803, 814, 812, 816), "IPG": (804, 814, 812, 816),
             "IRB": (236, 245, 268, 260), "IRA": (235, 245, 268, 260),
             "IRE": (442, 451, 471, 464), "IRD": (442, 451, 471, 464)}
# What a species' page shows (number and name always): checked in the French Platinum, Diamond, HeartGold (the
# Pokédex's flags written in RAM), Black and Black 2 (a save's own), the page opened: a species only seen shows
# "Pokémon ?????", "???,? m", "???,? kg", no type and no description; a caught one its category, types, height,
# weight and text.
DEX_SHOW = {"seen": [], "caught": ["category", "height", "weight", "types", "text"]}
DEX_CHECK = {"category": ("seed pokémon", "pokémon graine"), "height": ("2’04”", "2'04\"", "0,7 m"),
             "weight": ("15.2 lbs.", "6,9 kg")}   # Bulbasaur's: the files are the ones said
_dex = {}


def dex_category(s):
    """The category's word alone: "Pokémon Graine" / "Seed Pokémon" -> "Graine" / "Seed"."""
    import re
    return " ".join(re.sub(r"(?i)\bpok[ée]mon\b", " ", s or "").split())


def dex_imperial(height, weight):
    """[total inches, pounds x 10] from an English page's "2’04”" and "15.2 lbs."; None for metric ones."""
    import re
    h = re.fullmatch(r"\s*(\d+)['’](\d+)[\"”]\s*", height or "")
    w = re.fullmatch(r"\s*(\d+)\.(\d) lbs\.\s*", weight or "")
    return [int(h[1]) * 12 + int(h[2]), int(w[1]) * 10 + int(w[2])] if h and w else None


def dex_pages(name, files, read, size, sizes, types):
    """`dex_entries` of a DS game (see pokedex.py) from its text files (`read`: the generation's `strings`), the
    heights and weights [(dm, hg)] and the types [names] by species; None when the files are not the expected ones."""
    nums = DEX_FILES.get(games.GAMES[name]["header"][:3])
    if not nums or max(nums) >= len(files) or len(sizes) <= size:
        return None
    texts, heights, weights, cats = (read(files[k]) for k in nums)
    if min(len(texts), len(heights), len(weights), len(cats)) <= size:
        return None
    for key, got in (("category", cats), ("height", heights), ("weight", weights)):
        if got[1].strip().lower() not in DEX_CHECK[key]:
            return None
    entries = {}
    for n in range(1, size + 1):
        e = {"category": dex_category(cats[n]), "height": int(sizes[n][0]), "weight": int(sizes[n][1]),
             "text": lang.tidy(texts[n])}
        if n < len(types) and types[n]:
            e["types"] = types[n]
        imperial = dex_imperial(heights[n], weights[n])
        if imperial:
            e["imperial"] = imperial
        entries[n] = e
    return {"lang": games.GAMES[name].get("lang") or "E", "show": DEX_SHOW, "entries": entries}


def dex_entries(name):
    """The Pokédex's page of each species (pokedex.py's `dex_entries`): D/P/Pt, HG/SS; None when not readable."""
    if name not in _dex:
        import balls
        got = None
        try:
            if games.GAMES[name].get("header", "")[:3] not in DEX_FILES:   # (not a game of this table: not opened)
                raise KeyError(name)
            rom = rom4.Rom(games.rom_path(name))
            try:
                data = next((d for d in (rom.file(p) for p in rom4.ARCHIVES) if d), None)
                hgss = games.GAMES[name]["header"][:3] in ("IPK", "IPG")
                zk = rom4.narc(rom.file("a/0/7/4" if hgss else "application/zukanlist/zkn_data/zukan_data.narc") or b"")
            finally:
                rom.f.close()
            if data and len(zk) > 1 and len(zk[0]) >= 4 * 494 and len(zk[1]) >= 4 * 494:
                hs, ws = np.frombuffer(zk[0], "<u4", 494), np.frombuffer(zk[1], "<u4", 494)
                if (hs[1], ws[1]) == (7, 69):   # (Bulbasaur: 0,7 m, 6,9 kg)
                    types = [[balls.TYPES4[t] for t in dict.fromkeys(f[6:8]) if t < len(balls.TYPES4)]
                             if len(f) > 8 else [] for f in personal_files(name)]
                    got = dex_pages(name, rom4.narc(data), rom4.strings, 493, list(zip(hs, ws)), types)
        except Exception:  # noqa: BLE001  (a ROM not understood: no pages, never an error for the book)
            got = None
        _dex[name] = got
    return _dex[name]

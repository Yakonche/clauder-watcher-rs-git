"""The DS readers' shared base (Gen 4 and 5, Mystery Dungeon): main RAM's place, the Gen 4 species and
moves the Gen 3 tables lack, the games' options lines (`option_item`), `BlindReader`, and the Gen 4 / 5
Pokémon's text and encryption (`text4`, `crypt`, `decode`). Split out of ram4.py, which re-exports it."""
import numpy as np

import games
import pokerus
import shiny
from ds_layouts import BLOCK_SIZE, BLOCKS, BOX_POKEMON, PARTY, PARTY_POKEMON, POKEMON_SIZE
from reader import GameReader, not_available


RAM0, RAM_LEN = 0x02000000, 0x400000
MON = POKEMON_SIZE[4]   # a party Pokémon: 236 bytes (ram5.MON: Gen 5's 220)
# a team (Party, Gen 4 and 5 alike) from its first Pokémon: its count (-4: the readers take its low byte or the u32),
# its start (-8: its capacity)
COUNT_AT = PARTY[4].offset("count") - PARTY[4].offset("pokemon")
PARTY_AT = -PARTY[4].offset("pokemon")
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


class BlindReader(GameReader):
    """A game played from the picture (nothing read in memory: these answers), and the base of the DS / GBA readers
    that read some of it (MainSeriesDS: Gen 4 / 5, ram_pmd: Mystery Dungeon). `gen` is the game's (games.GAMES)."""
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

    @not_available
    def ready(self):
        return False

    def position(self):
        return "-", 0, 0

    def in_battle(self):
        return 0

    @not_available
    def menu(self):
        return ""

    @not_available
    def screen_lines(self):
        return None

    def read_state(self):
        return {"game": self.name, "gen": self.gen, "blind": True, "map": f"{self.console} : lecture à l'image",
                "map_id": "-", "x": 0, "y": 0, "facing": "?", "player": "", "rival": "", "money": 0, "badges": [],
                "dex_owned": 0, "party": [], "bag": [], "battle": 0, "screen": None, "grid": None, "menu": ""}


class MainSeriesDS(BlindReader):
    """What Gen4Reader (ram4) and Gen5Reader (ram5) read the same way: the DS's main RAM, the player among the map's
    characters (`objects()`: id 255) and its position, the items' descriptions from the ROM's names."""

    def ram(self):
        start, view = self.emu._region(RAM0)
        return view[RAM0 - start:RAM0 - start + RAM_LEN]

    def player(self):
        return next((o for o in self.objects() if o[0] == 255), None)

    def position(self):
        p = self.player()
        return (self.map_id(), p[2], p[3]) if p else ("-", 0, 0)

    def item_descs(self):
        """Item name -> its description in the ROM's language (the window's bag bubble)."""
        if not hasattr(self, "_item_descs"):
            names, descs = self.names.get("items") or [], self.names.get("item_descs") or []
            self._item_descs = {}
            for n, d in zip(names, descs):
                if n and d:
                    self._item_descs.setdefault(n, d)
        return self._item_descs


# text4's letters by code: figures from 0x121, A-Z from 0x12B, a-z from 0x145, Latin-1's accented letters from
# 0x15F (À) to 0x19E, a space, "." and "-"
TEXT4 = {**{0x121 + k: chr(ord("0") + k) for k in range(10)}, **{0x12B + k: chr(ord("A") + k) for k in range(26)},
         **{0x145 + k: chr(ord("a") + k) for k in range(26)}, **{0x15F + k: chr(0xC0 + k) for k in range(0x40)},
         0x1DE: " ", 0x1AD: ".", 0x1AE: "-"}


def text4(words):
    """A Gen 4 name (u16 codes, 0xFFFF ends it): figures from 0x121, A-Z from 0x12B, a-z from 0x145, the accented
    letters of Latin-1 from 0x15F (À) on; "?" for any other code (TEXT4)."""
    out = ""
    for c in words:
        if c == 0xFFFF:
            break
        out += TEXT4.get(c, "?")
    return out


def text5(words):
    """A Gen 5 name: plain UTF-16 (0xFFFF ends it; "?" for what is no letter)."""
    out = ""
    for w in words:
        if w == 0xFFFF:
            break
        out += chr(w) if 0x20 <= w < 0xE000 else "?"
    return out


def crypt(words, seed):
    """The u16 words XORed with the generator's stream (the same call encrypts and decrypts)."""
    out, x = [], seed & 0xFFFFFFFF
    for w in words:
        x = (x * 0x41C64E6D + 0x6073) & 0xFFFFFFFF
        out.append(w ^ (x >> 16))
    return out


def genes_of(pid, block, gen):
    """The IVs, the EVs (both: HP, attack, defence, speed, special attack, special defence), the ability's number and the
    nature's (Gen 4: the personality's; Gen 5: its own byte), from unshuffle's personality and blocks."""
    a, b = block["A"], block["B"]
    return {"ivs": [b["ivs"] >> 5 * i & 31 for i in range(6)], "evs": a["evs"], "ability": a["ability"],
            "nature": b["nature"] % 25 if gen == 5 else pid % 25}


def unshuffle(raw):
    """A stored Pokémon's first 136 bytes (BoxPokemon): (personality, {"A", "B", "C", "D": the fields of its
    decrypted blocks, ds_layouts.BLOCK_A...}), None when the checksum does not hold. Gen 4 and 5 alike. While the game
    changes a Pokémon it decrypts it in place and says so in `flags` (pokeplatinum Pokemon_EnterDecryptionContext):
    read twice through the cipher, a poisoned one walking showed N.185 or cut the team short."""
    pid, check = BOX_POKEMON.get(raw, "personality"), BOX_POKEMON.get(raw, "checksum")
    words = np.frombuffer(BOX_POKEMON.get(raw, "data_blocks"), "<u2").tolist()
    if not BOX_POKEMON.get(raw, "flags") & 2:   # (bit 1: the game is changing it, its blocks decrypted in place)
        words = crypt(words, check)
    if sum(words) & 0xFFFF != check:
        return None
    plain = np.array(words, "<u2").tobytes()
    order = ORDERS[((pid >> 13) & 31) % 24]
    return pid, {k: BLOCKS[k].read(plain, BLOCK_SIZE * order.index(k)) for k in "ABCD"}


def gender_of(b):
    """0 male, 1 female, None genderless, from block B's fields."""
    flags = b["fateful_gender_form"]
    return None if flags & 4 else flags >> 1 & 1


def form_of(b):
    """The form number (forms.py), from block B's fields: bits 3-7 of the byte with the gender."""
    return b["fateful_gender_form"] >> 3


def party_values(raw, pid, gen):
    """A party Pokémon's battle values (ds_layouts.PARTY_POKEMON[gen]'s fields), decrypted with its personality."""
    lay = PARTY_POKEMON[gen]
    words = np.frombuffer(raw[BOX_POKEMON.size:BOX_POKEMON.size + lay.size], "<u2").tolist()
    if not BOX_POKEMON.get(raw, "flags") & 1:   # (bit 0: decrypted in place, e.g. a poisoned one's HP each step)
        words = crypt(words, pid)
    return lay.read(np.array(words, "<u2").tobytes())


def stats_of(v):
    """party_values' stats under the team card's keys."""
    return {"ATK": v["attack"], "DEF": v["defense"], "SPD": v["speed"], "SPC": v["sp_attack"],
            "SPD_DEF": v["sp_defense"]}


def whole(m, lo, hi):
    """A team Pokémon read whole: its battle values (no checksum) agree with its stored ones. The field runs at 30 fps:
    on every other frame the game may be halfway through encrypting again one it has just read (pokeplatinum
    Pokemon_ExitDecryptionContext; the flags already cleared), half its words scrambled: the checksum then fails, or
    holds while the level and HP are noise (N.185, 13494/64391). lo, hi: ds_boxes.exp_ends ((0, 0): not checked)."""
    if not (1 <= m["level"] <= 100 and 0 < m["max_hp"] <= 999 and m["hp"] <= m["max_hp"]):
        return False
    return not hi and not lo or lo <= m["exp"] and (m["exp"] < hi or m["level"] == 100)


def pid_of(raw):
    """The personality: the first 4 bytes, never encrypted (a slot read mid-change is still known by it)."""
    return int.from_bytes(bytes(raw[:4]), "little")


def decode(raw):
    """The fields of one 236-byte Pokémon, None when it is not one (checksum, species)."""
    got = unshuffle(raw)
    if got is None:
        return None
    pid, block = got
    a, b, c = block["A"], block["B"], block["C"]
    if not 1 <= a["species"] <= 493:
        return None
    v = party_values(raw, pid, 4)
    return {"pid": pid, "species": a["species"], "item": a["held_item"], "exp": a["exp"], "moves": b["moves"],
            "pp": b["pp"], "nick": text4(c["nickname"]), "status": v["status"], "level": v["level"], "hp": v["hp"],
            "max_hp": v["max_hp"], "gender": gender_of(b), "form": form_of(b), "stats": stats_of(v),
            "pokerus": pokerus.state(block["D"]["pokerus"]), "shiny": shiny.from_ids(a["ot_id"], pid),
            **genes_of(pid, block, 4)}

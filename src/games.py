"""Supported games: ROM file, symbol tables (RAM/ROM addresses), map names, generation, platform.

The current game is stored in runtime/game.txt; server.py, play.py and watch.py all read it.
GB/GBC symbols come from pret's disassemblies (branch `symbols`), map names from their constants files.
GBA (Gen 3) symbols: pret's English tables + per-language address patches (both as packaged by
pokebot-gen3, GPL-3, used here as data), see data/gen3/.
"""
import json
import re
import struct
import sys
from functools import lru_cache
from pathlib import Path

# the project folder: next to ClaudePokemon.exe once built (PyInstaller), else this file's folder.
# Everything the program reads or writes (ROMs, saves, data, agents) lives there, not in the bundle.
FROZEN = getattr(sys, "frozen", False)
# the project folder: the built engine lives in engine/, the sources in src/
ROOT = (Path(sys.executable) if FROZEN else Path(__file__).resolve()).parent.parent
DATA = ROOT / "data"
# what the program writes for itself: current game, settings, logs, emulator lock, last screenshot
RUNTIME = ROOT / "runtime"
RUNTIME.mkdir(exist_ok=True)
for _old in ("game.txt", "palette.txt", "watch-state.json", "log.txt", "watch.log"):  # older versions: in ROOT
    if (ROOT / _old).exists() and not (RUNTIME / _old).exists():
        try:
            (ROOT / _old).replace(RUNTIME / _old)
        except OSError:
            pass
CURRENT = RUNTIME / "game.txt"

_KANTO = "battre la Ligue Pokémon (Conseil 4 + champion) avec une équipe équilibrée"
_JOHTO = "battre la Ligue Pokémon de Johto avec une équipe équilibrée"
_HOENN = "battre la Ligue Pokémon d'Hoenn avec une équipe équilibrée"
_KANTO3 = "battre la Ligue Pokémon de Kanto avec une équipe équilibrée"


def _gb(title, rom, sym, maps, gen, colour, lang, sha1, goal, header, **extra):
    return {"title": title, "rom": rom, "sym": sym, "maps": maps, "gen": gen, "platform": "gb", "colour": colour,
            "lang": lang, "sha1": sha1, "goal": goal, "header": header, **extra}


def _gba(title, rom, sym, patch, maps, lang, code, game3, sha1, goal, **extra):
    return {"title": title, "rom": rom, "sym": sym, "lang_patch": patch, "maps": maps, "language": lang, "lang": lang,
            "code": code, "game3": game3, "gen": 3, "platform": "gba", "colour": "native", "sha1": sha1, "goal": goal,
            "header": code, **extra}


def _nds(title, rom, lang, code, gen, goal):
    """A Nintendo DS game: recognised by its game code (header, 0x0C); nothing read from its memory yet (ram4)."""
    # (Gen 5: nothing read from memory yet; Gen 4: the team, see ram4)
    return {"title": title, "rom": rom, "sym": None, "maps": None, "gen": gen, "platform": "nds", "colour": "native",
            "lang": lang, "language": lang, "sha1": [], "goal": goal, "header": code, "blind": gen not in (4, 5)}


_SINNOH = "battre la Ligue Pokémon de Sinnoh avec une équipe équilibrée"
_JOHTO4 = "battre la Ligue Pokémon de Johto avec une équipe équilibrée"
_UNOVA = "battre la Ligue Pokémon d'Unys avec une équipe équilibrée"

# One entry per ROM the engine knows (version + language). `lang`: the ROM's language (E, F, J): the names it shows.
# `sha1`: the good dumps (found in rom\ whatever their file names), `header`: the fallback (GB title / GBA code).
# The ids of the first five games stay as they were (their saves and agents live in states\<id>, agent\<id>).
GAMES = {
    "red": _gb("Pokémon Red", "Pokémon-Red.gb", "pokered.sym", "gen1_maps.asm", 1, "dmg", "E",
               ["ea9bcae617fdf159b045185467ae58b2e4a48b9a"], _KANTO, "POKEMON RED"),
    "blue": _gb("Pokémon Blue", "Pokémon-Blue.gb", "pokeblue.sym", "gen1_maps.asm", 1, "dmg", "E",
                ["d7037c83e1ae5b39bde3c30787637ba1d4c48ce2"], _KANTO, "POKEMON BLUE"),
    "rouge": _gb("Pokémon Rouge", "Pokémon-Rouge.gb", "pokered_fr.sym", "gen1_maps.asm", 1, "dmg", "F",
                 ["47a7622fa30e6402a3891fe65b3a930bf9bd7aec"], _KANTO, "POKEMON RED"),
    "bleu": _gb("Pokémon Bleu", "Pokémon-Bleu.gb", "pokeblue_fr.sym", "gen1_maps.asm", 1, "dmg", "F",
                ["47faa910d0e073c600665bf9c83b6bd17babdf8a"], _KANTO, "POKEMON BLUE"),
    "green": _gb("ポケットモンスター 緑", "Pokémon-Green.gb", "pokegreen.sym", "gen1_maps.asm", 1, "dmg", "J",
                 ["82c0eef40a5e2423699d9fd8ba15dfaa8b51d196"], _KANTO,
                 "POKEMON GREEN", sym11="pokegreen11.sym", sha1_11=["4b97cd44aa3f0dd290bfe7b3ac17b7bd8270897b"]),
    "yellow": _gb("Pokémon Yellow", "Pokémon-Yellow.gbc", "pokeyellow.sym", "yellow_maps.asm", 1, "cgb", "E",
                  ["cc7d03262ebfaf2f06772c1a480c7d9d5f4a38e1"],
                  "battre la Ligue Pokémon avec une équipe équilibrée (le starter Pikachu te suit)", "POKEMON YELLOW"),
    "jaune": _gb("Pokémon Jaune", "Pokémon-Jaune.gb", "pokeyellow_fr.sym", "yellow_maps.asm", 1, "cgb", "F",
                 ["0aceec0ef7aa2ca5aa831554598d91f61a925591"],
                 "battre la Ligue Pokémon avec une équipe équilibrée (le starter Pikachu te suit)", "POKEMON YELAPSF"),
    "gold": _gb("Pokémon Gold", "Pokémon-Gold.gbc", "pokegold.sym", "gold_maps.asm", 2, "cgb", "E",
                ["d8b8a3600a465308c9953dfa04f0081c05bdcb94"], _JOHTO, "POKEMON_GLDAAUE"),
    "silver": _gb("Pokémon Silver", "Pokémon-Silver.gbc", "pokesilver.sym", "gold_maps.asm", 2, "cgb", "E",
                  ["49b163f7e57702bc939d642a18f591de55d92dae"], _JOHTO, "POKEMON_SLVAAXE"),
    "crystal": _gb("Pokémon Crystal", "Pokémon-Crystal.gbc", "pokecrystal11.sym", "crystal_maps.asm", 2, "cgb", "E",
                   ["f2f52230b536214ef7c9924f483392993e226cfb"], _JOHTO, "PM_CRYSTAL"),
    # French Gold / Silver / Crystal: no disassembly; their symbols are ported from the English ones (port_gb.py)
    "or": _gb("Pokémon Or", "Pokémon-Or.gbc", "ported/or.sym", "gold_maps.asm", 2, "cgb", "F",
              ["c147c0d8c2b71b7628a7233436f5c052b5b17081"], _JOHTO, "POKEMON_GLDAAUF", ported_from="gold"),
    "argent": _gb("Pokémon Argent", "Pokémon-Argent.gbc", "ported/argent.sym", "gold_maps.asm", 2, "cgb", "F",
                  ["a4a7e8079b7a53e4d9ef43382bbb1090b9d45d1a"], _JOHTO, "POKEMON_SLVAAXF", ported_from="silver"),
    "cristal": _gb("Pokémon Cristal", "Pokémon-Cristal.gbc", "ported/cristal.sym", "crystal_maps.asm", 2, "cgb", "F",
                   ["c055992b16b7399c687647725cdd1f4f13a2f75c"], _JOHTO, "PM_CRYSTAL", ported_from="crystal"),
    "ruby": _gba("Pokémon Ruby", "Pokémon-Ruby.gba", "gen3/pokeruby.sym", "gen3/ruby_lang.yml",
                 "gen3/ruby_map_groups.json", "E", "AXVE", "rs", ["f28b6ffc97847e94a6c21a63cacf633ee5c8df1e"], _HOENN, fr_names="rubis"),
    "rubis": _gba("Pokémon Rubis", "Pokémon-Rubis.gba", "gen3/pokeruby_rev1.sym", "gen3/ruby_rev1_lang.yml",
                  "gen3/ruby_map_groups.json", "F", "AXVF", "rs", ["ba888dfba231a231cbd60fe228e894b54fb1ed79"], _HOENN,
                  # the French build moves IWRAM variables by 0x10 (the language patch gives only some of them)
                  ram_shift=(0x03004000, 0x03008000, 0x10),
                  # functions the patch lacks, found in this ROM by their code (BL and pointers wildcarded): menus and
                  # battle input, under their US names (ram3.RS_FUNCS maps them to the Emerald ones)
                  funcs_extra={0x080716C0: "SUB_80712B4", 0x08071660: "TASK_STARTMENU",
                               # the Poké Mart's menu, goods list, quantity box and messages (found by their code)
                               0x080B3074: "TASK_DOBUYSELLMENU", 0x080B4324: "SHOP_DOCURSORACTION",
                               0x080B4004: "SHOP_PRINTPRICE", 0x080B3D28: "SHOP_DOPREMIERBALLCHECK",
                               0x080B45B4: "TASK_RETURNTOBUYMENU",
                               0x0809E49C: "SUB_809E260",   # (the summary screen's input, its select move mode too)
                               0x080A5300: "SUB_80A50C8", 0x0808A210: "HANDLEDEFAULTPARTYMENU",
                               0x0806CFA4: "HANDLEPARTYMENUSWITCHPOKEMONINPUT",
                               0x080B5720: "TASK_HANDLEYESNOINPUT", 0x080B54F0: "TASK_HANDLEMULTICHOICEINPUT",
                               0x0810A66C: "TASK_STARTERCHOOSE2", 0x0802C860: "HANDLEACTION_CHOOSEMOVE",
                               0x0802C26C: "SUB_802C098", 0x080B6104: "TASK_NAMINGSCREENMAIN",
                               # the bag's battle popup, toss box and sell box (found by their code)
                               0x080A70F0: "SUB_80A6EB8", 0x080A60D8: "SUB_80A5EA0",
                               0x080A68A8: "TASK_BUYHOWMANYDIALOGUEHANDLEINPUT",
                               # the Pokédex: its callback (CB2_InitPokedex + 0x374), list, START menu, search
                               # results, entry page, area / cry / size pages, search screen (found by their code)
                               0x0808CADC: "CB2_POKEDEX", 0x0808CB3C: "TASK_POKEDEXMAINSCREEN",
                               0x0808CDD4: "TASK_POKEDEXMAINSCREENMENU", 0x0808D1F8: "TASK_POKEDEXRESULTSSCREEN",
                               0x0808D434: "TASK_POKEDEXRESULTSSCREENMENU", 0x0808FBB8: "TASK_PAGESCREENPROCESSINPUT",
                               0x0808FEB4: "TASK_AREASCREENPROCESSINPUT", 0x080902E4: "TASK_CRYSCREENPROCESSINPUT",
                               0x080908BC: "TASK_SIZESCREENPROCESSINPUT", 0x080922B4: "TASK_HANDLESEARCHTOPBARINPUT",
                               0x080923E8: "TASK_HANDLESEARCHMENUINPUT", 0x0809287C: "TASK_HANDLESEARCHPARAMETERINPUT",
                               0x08092740: "TASK_SEARCHCOMPLETEWAITFORINPUT"},
                  sym_fix={"CB2_INITBATTLE": 0x0800E998, "CB2_HANDLESTARTBATTLE": 0x0800EE70}),
    # Sapphire: the same engine as Ruby. English Sapphire is revision 2 (pret's rev 2 table has the same addresses as rev 1:
    # pokebot-gen3's rev 1 table is used, its names are Ruby's);
    # French Saphir revision 1: pokebot-gen3's rev 1 table and language patch, with Rubis's hand-found addresses
    # carried over (the patches' symbols around each give the shift, the code compared there: scratchpad
    # port_saphir.py) and the same IWRAM shift
    "sapphire": _gba("Pokémon Sapphire", "Pokémon-Sapphire.gba", "gen3/pokesapphire_rev1.sym", None,
                     "gen3/ruby_map_groups.json", "E", "AXPE", "rs", ["89b45fb172e6b55d51fc0e61989775187f6fe63c"],
                     _HOENN, fr_names="saphir"),
    "saphir": _gba("Pokémon Saphir", "Pokémon-Saphir.gba", "gen3/pokesapphire_rev1.sym", "gen3/sapphire_rev1_lang.yml",
                   "gen3/ruby_map_groups.json", "F", "AXPF", "rs", ["860e93f5ea44f4278132f6c1ee5650d07b852fd8"],
                   _HOENN, ram_shift=(0x03004000, 0x03008000, 0x10),
                   funcs_extra={0x080716C4: "SUB_80712B4", 0x08071664: "TASK_STARTMENU",
                                0x080B3074: "TASK_DOBUYSELLMENU", 0x080B4324: "SHOP_DOCURSORACTION",
                                0x080B4004: "SHOP_PRINTPRICE", 0x080B3D28: "SHOP_DOPREMIERBALLCHECK",
                                0x080B45B4: "TASK_RETURNTOBUYMENU", 0x0809E49C: "SUB_809E260",
                                0x080A5300: "SUB_80A50C8", 0x0808A210: "HANDLEDEFAULTPARTYMENU",
                                0x0806CFA8: "HANDLEPARTYMENUSWITCHPOKEMONINPUT",
                                0x080B5720: "TASK_HANDLEYESNOINPUT", 0x080B54F0: "TASK_HANDLEMULTICHOICEINPUT",
                                0x0810A66C: "TASK_STARTERCHOOSE2", 0x0802C860: "HANDLEACTION_CHOOSEMOVE",
                                0x0802C26C: "SUB_802C098", 0x080B6104: "TASK_NAMINGSCREENMAIN",
                                0x080A70F0: "SUB_80A6EB8", 0x080A60D8: "SUB_80A5EA0",
                                0x080A68A8: "TASK_BUYHOWMANYDIALOGUEHANDLEINPUT",
                                # the Pokédex (the same addresses as Rubis)
                                0x0808CADC: "CB2_POKEDEX", 0x0808CB3C: "TASK_POKEDEXMAINSCREEN",
                                0x0808CDD4: "TASK_POKEDEXMAINSCREENMENU", 0x0808D1F8: "TASK_POKEDEXRESULTSSCREEN",
                                0x0808D434: "TASK_POKEDEXRESULTSSCREENMENU", 0x0808FBB8: "TASK_PAGESCREENPROCESSINPUT",
                                0x0808FEB4: "TASK_AREASCREENPROCESSINPUT", 0x080902E4: "TASK_CRYSCREENPROCESSINPUT",
                                0x080908BC: "TASK_SIZESCREENPROCESSINPUT", 0x080922B4: "TASK_HANDLESEARCHTOPBARINPUT",
                                0x080923E8: "TASK_HANDLESEARCHMENUINPUT", 0x0809287C: "TASK_HANDLESEARCHPARAMETERINPUT",
                                0x08092740: "TASK_SEARCHCOMPLETEWAITFORINPUT"},
                   sym_fix={"CB2_INITBATTLE": 0x0800E998, "CB2_HANDLESTARTBATTLE": 0x0800EE70,
                            "GREGIONMAPENTRIES": 0x083EEC98}),   # (the patch's is one entry early)
    "emerald_en": _gba("Pokémon Emerald", "Pokémon-Emerald.gba", "gen3/pokeemerald.sym", None,
                       "gen3/emerald_map_groups.json", "E", "BPEE", "emerald",
                       ["f3ae088181bf583e55daf962a92bb46f4f1d07b7"], _HOENN, fr_names="emerald"),
    "emerald": _gba("Pokémon Émeraude", "Pokémon-Emeraude.gba", "gen3/pokeemerald.sym", "gen3/emerald_lang.yml",
                    "gen3/emerald_map_groups.json", "F", "BPEF", "emerald",
                    ["ca666651374d89ca439007bed54d839eb7bd14d0"], _HOENN,
                    # the Poké Mart's tasks (not in the language patch; found by their code, pool words wildcarded)
                    funcs_extra={0x080DF800: "TASK_SHOPMENU", 0x080E0740: "TASK_BUYMENU",
                                 # the Pokédex: its callback (CB2_OpenPokedex + 0x240), list, START menu, search
                                 # results, entry page, area / cry / size pages, search screen (found by their code)
                                 0x080BB79C: "CB2_POKEDEX", 0x080BB7FC: "TASK_HANDLEPOKEDEXINPUT",
                                 0x080BBAA0: "TASK_HANDLEPOKEDEXSTARTMENUINPUT",
                                 0x080BBEE0: "TASK_HANDLESEARCHRESULTSINPUT",
                                 0x080BC120: "TASK_HANDLESEARCHRESULTSSTARTMENUINPUT",
                                 0x080BEE3C: "TASK_HANDLEINFOSCREENINPUT", 0x080BF1FC: "TASK_WAITFORAREASCREENINPUT",
                                 0x080BF614: "TASK_HANDLECRYSCREENINPUT", 0x080BFBF8: "TASK_HANDLESIZESCREENINPUT",
                                 0x080C1394: "TASK_HANDLESEARCHTOPBARINPUT", 0x080C14F0: "TASK_HANDLESEARCHMENUINPUT",
                                 0x080C19B0: "TASK_HANDLESEARCHPARAMETERINPUT",
                                 0x080C189C: "TASK_SEARCHCOMPLETEWAITFORINPUT",
                                 0x080E0A00: "TASK_BUYHOWMANYDIALOGUEHANDLEINPUT",
                                 0x080E0C84: "TASK_RETURNTOITEMLISTAFTERITEMPURCHASE",
                                 0x080E0D18: "BUYMENURETURNTOITEMLIST",
                                 0x081AD3CC: "TASK_CHOOSEHOWMANYTOSELL",   # (the bag's sell quantity box)
                                 # the bag's item actions and toss box (found by their code)
                                 0x081AC7E4: "TASK_ITEMCONTEXT_NORMAL", 0x081AC838: "TASK_ITEMCONTEXT_SINGLEROW",
                                 0x081ACC78: "TASK_CHOOSEHOWMANYTOTOSS",
                                 # the Battle Pyramid's bag: its screen, list input, item actions, toss box, swap
                                 # (found by their code, 0x3C4 before the English ones)
                                 0x081C4C58: "CB2_PYRAMIDBAG", 0x081C5804: "TASK_HANDLEPYRAMIDBAGINPUT",
                                 0x081C5BA4: "HANDLEMENUACTIONINPUT_SINGLEROW", 0x081C5C20: "HANDLEMENUACTIONINPUT_2X2",
                                 0x081C60F0: "TASK_CHOOSEHOWMANYTOTOSS", 0x081C64EC: "TASK_ITEMSWAPHANDLEINPUT"}),
    "firered_en": _gba("Pokémon FireRed", "Pokémon-FireRed.gba", "gen3/pokefirered.sym", None,
                       "gen3/firered_map_groups.json", "E", "BPRE", "frlg",
                       ["41cb23d8dccc8ebd7c649cd8fbb58eeace6e2fdc"], _KANTO3, fr_names="firered"),
    "firered": _gba("Pokémon Rouge Feu", "Pokémon-RougeFeu.gba", "gen3/pokefirered.sym", "gen3/firered_lang.yml",
                    "gen3/firered_map_groups.json", "F", "BPRF", "frlg", ["fc663907256f06a3a09e2d6b967bc9af4919f111"],
                    _KANTO3,
                    # battle input handlers of Oak's tutorial controller (first battle, old man's demo): not in
                    # the language patch, found by tracing gBattlerControllerFuncs in the French ROM
                    funcs_extra={0x080E7920: "OAKOLDMAN_HANDLEINPUTCHOOSEACTION",
                                 0x080E7C6C: "OAKOLDMAN_HANDLEINPUTCHOOSEMOVE",
                                 # the waterfall climb (found by its code, pool words wildcarded)
                                 0x08084CFC: "TASK_USEWATERFALL",
                                 # the Poké Mart's tasks (found by their code)
                                 0x0809ADB4: "TASK_SHOPMENU", 0x0809BD64: "TASK_BUYMENU",
                                 0x0809BF30: "TASK_BUYHOWMANYDIALOGUEHANDLEINPUT",
                                 0x0809C10C: "TASK_RETURNTOITEMLISTAFTERITEMPURCHASE",
                                 0x0809C13C: "BUYMENURETURNTOITEMLIST",
                                 0x0810A99C: "TASK_SELECTQUANTITYTOSELL",   # (the bag's sell quantity box)
                                 # the bag's list and toss box, the TM case's and the berry pouch's screens, lists,
                                 # item menus, the pouch's toss box (found by their code)
                                 0x08107008: "LISTMENUDUMMYTASK", 0x08109F2C: "TASK_SELECTQUANTITYTOTOSS",
                                 0x08131970: "CB2_IDLE", 0x081323E0: "TASK_HANDLELISTINPUT",
                                 0x081326C0: "TASK_CONTEXTMENU_HANDLEINPUT", 0x0813CF58: "CB2_BERRYPOUCHIDLE",
                                 0x0813DBC0: "TASK_BERRYPOUCHMAIN", 0x0813DEF8: "TASK_NORMALCONTEXTMENU_HANDLEINPUT",
                                 0x0813E178: "TASK_TOSS_SELECTMULTIPLE",
                                 # the TM case's and the berry pouch's sell quantity boxes (found by their code)
                                 0x08132D20: "TASK_QUANTITYSELECT_HANDLEINPUT",
                                 0x0813E7FC: "TASK_SELL_SELECTMULTIPLE",
                                 # the Pokédex: its callback, contents page, ordered lists, habitat pages, a
                                 # Pokémon's page (found by their code)
                                 0x081027E8: "CB2_POKEDEXSCREEN", 0x08102B90: "TASK_POKEDEXSCREEN",
                                 0x08103294: "TASK_DEXSCREEN_NUMERICALORDER",
                                 0x0810354C: "TASK_DEXSCREEN_CHARACTERISTICORDER",
                                 0x08103DDC: "TASK_DEXSCREEN_CATEGORYSUBMENU",
                                 0x08104600: "TASK_DEXSCREEN_SHOWMONPAGE"}),
    "vertfeuille": _gba("Pokémon Vert Feuille", "Pokémon-VertFeuille.gba", "gen3/pokeleafgreen.sym",
                        "gen3/leafgreen_lang.yml", "gen3/firered_map_groups.json", "F", "BPGF", "frlg",
                        ["4b5758c14d0a07b70ef3ef0bd7fa5e7ce6978672"], _KANTO3,
                        funcs_extra={0x08084CD0: "TASK_USEWATERFALL",   # (not in the patch; found by their code)
                                     0x0809AD88: "TASK_SHOPMENU", 0x0809BD38: "TASK_BUYMENU",
                                     0x0809BF04: "TASK_BUYHOWMANYDIALOGUEHANDLEINPUT",
                                     0x0809C0E0: "TASK_RETURNTOITEMLISTAFTERITEMPURCHASE",
                                     0x0809C110: "BUYMENURETURNTOITEMLIST",
                                     0x0810A974: "TASK_SELECTQUANTITYTOSELL",
                                     0x08106FE0: "LISTMENUDUMMYTASK", 0x08109F04: "TASK_SELECTQUANTITYTOTOSS",
                                     0x08131948: "CB2_IDLE", 0x081323B8: "TASK_HANDLELISTINPUT",
                                     0x08132698: "TASK_CONTEXTMENU_HANDLEINPUT", 0x0813CF30: "CB2_BERRYPOUCHIDLE",
                                     0x0813DB98: "TASK_BERRYPOUCHMAIN",
                                     0x0813DED0: "TASK_NORMALCONTEXTMENU_HANDLEINPUT", 0x0813E150: "TASK_TOSS_SELECTMULTIPLE",
                                     0x08132CF8: "TASK_QUANTITYSELECT_HANDLEINPUT",
                                     0x0813E7D4: "TASK_SELL_SELECTMULTIPLE",
                                     # the Pokédex (found by their code)
                                     0x081027C0: "CB2_POKEDEXSCREEN", 0x08102B68: "TASK_POKEDEXSCREEN",
                                     0x0810326C: "TASK_DEXSCREEN_NUMERICALORDER",
                                     0x08103524: "TASK_DEXSCREEN_CHARACTERISTICORDER",
                                     0x08103DB4: "TASK_DEXSCREEN_CATEGORYSUBMENU",
                                     0x081045D8: "TASK_DEXSCREEN_SHOWMONPAGE"},
                        sym_fix={"SMAPNAMES": 0x083EA0A4}),  # the language patch's address is 4 bytes early
    # a FireRed (US 1.0) hack: all 386 Pokémon catchable, same engine and addresses for what is read here
    "ultraviolet": _gba("Pokémon Ultra Violet", "Pokémon-UltraViolet.gba", "gen3/pokefirered.sym", None,
                        "gen3/firered_map_groups.json", "E", "PUVV", "frlg",
                        ["3b6c51d8fb6b513bdd01b7bda3ed8965bc985d58"],
                        "battre la Ligue Pokémon de Kanto et compléter le Pokédex (les 386 Pokémon s'attrapent dans "
                        "ce jeu ; guide du joueur : guide.md dans ce dossier, avec son sommaire et ses cartes)", hack=True, fr_names="firered"),
    # Nintendo DS (melonDS DS core): played from the picture, with buttons and the stylus
    "diamond": _nds("Pokémon Diamond", "Pokémon-Diamond.nds", "E", "ADAE", 4, _SINNOH),
    "diamant": _nds("Pokémon Diamant", "Pokémon-Diamant.nds", "F", "ADAF", 4, _SINNOH),
    "pearl": _nds("Pokémon Pearl", "Pokémon-Pearl.nds", "E", "APAE", 4, _SINNOH),
    "perle": _nds("Pokémon Perle", "Pokémon-Perle.nds", "F", "APAF", 4, _SINNOH),
    "platinum": _nds("Pokémon Platinum", "Pokémon-Platinum.nds", "E", "CPUE", 4, _SINNOH),
    "platine": _nds("Pokémon Platine", "Pokémon-Platine.nds", "F", "CPUF", 4, _SINNOH),
    "heartgold": _nds("Pokémon HeartGold", "Pokémon-HeartGold.nds", "E", "IPKE", 4, _JOHTO4),
    "coeurdor": _nds("Pokémon Cœur d'Or", "Pokémon-Coeur-d'Or.nds", "F", "IPKF", 4, _JOHTO4),
    "soulsilver": _nds("Pokémon SoulSilver", "Pokémon-SoulSilver.nds", "E", "IPGE", 4, _JOHTO4),
    "amedargent": _nds("Pokémon Âme d'Argent", "Pokémon-Âme-d'Argent.nds", "F", "IPGF", 4, _JOHTO4),
    "black": _nds("Pokémon Black", "Pokémon-Black.nds", "E", "IRBO", 5, _UNOVA),
    "noire": _nds("Pokémon Noire", "Pokémon-Noire.nds", "F", "IRBF", 5, _UNOVA),
    "white": _nds("Pokémon White", "Pokémon-White.nds", "E", "IRAO", 5, _UNOVA),
    "blanche": _nds("Pokémon Blanche", "Pokémon-Blanche.nds", "F", "IRAF", 5, _UNOVA),
    "black2": _nds("Pokémon Black 2", "Pokémon-Black-2.nds", "E", "IREO", 5, _UNOVA),
    "noire2": _nds("Pokémon Noire 2", "Pokémon-Noire-2.nds", "F", "IREF", 5, _UNOVA),
    "white2": _nds("Pokémon White 2", "Pokémon-White-2.nds", "E", "IRDO", 5, _UNOVA),
    "blanche2": _nds("Pokémon Blanche 2", "Pokémon-Blanche-2.nds", "F", "IRDF", 5, _UNOVA),
    "donjon_ciel": {**_nds("Pokémon Donjon Mystère : Explorateurs du Ciel", "Pokémon-Donjon-Mystère-Explorateurs-du-Ciel.nds",
                           "F", "C2SP", 4, "finir l'histoire principale (puis les donjons d'après-histoire)"), "blind": True},
    # Mystery Dungeon on GBA: another game than the Pokémon RPGs (no reader): played from the picture
    "donjon_rouge": {**_gba("Pokémon Donjon Mystère : Équipe de Secours Rouge",
                            "Pokémon-Donjon-Mystère-Equipe-de-Secours-Rouge.gba", None, None, None, "F", "B24P", None, [],
                            "finir l'histoire principale (puis les donjons d'après-histoire)"), "blind": True},
}
# old symbol names -> their name in some disassemblies (the French Red/Blue one)
ALIASES = {"wCurMapConnections": ["wMapConnections"]}

# Colours for the monochrome Game Boy games (applied by server.py to the DMG frame): what a Game Boy Color shows.
# Its boot ROM picks a palette from the cartridge's title (Red: BG and OBJ1 red, OBJ0 green: palette_index 13 =
# combination 3/4/4 in SameBoy's cgb_boot.asm; Blue and the Japanese Green have their own), or the player picks one
# of twelve with the D-pad and A / B while the logo shows. Each: background, sprites 0, sprites 1 (lightest first).
_W, _K = 0xFFFFFF, 0x000000
_RED, _GRN, _BLU, _BRN = (_W, 0xFF8484, 0x943A3A, _K), (_W, 0x7BFF31, 0x008400, _K), (_W, 0x63A5FF, 0x0000FF, _K), (_W, 0xFFAD63, 0x843100, _K)
_GRN2 = (_W, 0x7BFF31, 0x0063C5, _K)
GBC_COMPAT_RED = {"bg": _RED, "obj0": _GRN, "obj1": _RED}
GBC_AUTO = {"POKEMON RED": (_RED, _GRN, _RED), "POKEMON BLUE": (_BLU, _RED, _BLU), "POKEMON GREEN": (_GRN2, _RED, _GRN2)}
# name -> (French label, bg, obj0, obj1); "gbc" = the game's own (GBC_AUTO); the mono ones have a single ramp
DMG_PALETTES = {
    "gbc": ("Game Boy Color : couleurs du jeu", None, None, None),
    "brown": ("GBC marron (haut)", _BRN, _BRN, _BRN),
    "red": ("GBC rouge (haut + A)", _RED, _GRN, (_W, 0x63A5FF, 0x0000FF, _K)),
    "darkbrown": ("GBC marron foncé (haut + B)", (0xFFE6C5, 0xCE9C84, 0x846B29, 0x5A3108), _BRN, _BRN),
    "pastel": ("GBC pastel (bas)", *((0xFFFFA5, 0xFF9494, 0x9494FF, _K),) * 3),
    "orange": ("GBC orange (bas + A)", *((_W, 0xFFFF00, 0xFF0000, _K),) * 3),
    "yellow": ("GBC jaune (bas + B)", (_W, 0xFFFF00, 0x7B4A00, _K), _BLU, _GRN),
    "blue": ("GBC bleu (gauche)", _BLU, _RED, _GRN),
    "darkblue": ("GBC bleu foncé (gauche + A)", (_W, 0x8C8CDE, 0x52528C, _K), _RED, _BRN),
    "gray": ("GBC gris (gauche + B)", *((_W, 0xA5A5A5, 0x525252, _K),) * 3),
    "lime": ("GBC vert (droite)", *((_W, 0x52FF00, 0xFF4200, _K),) * 3),
    "darkgreen": ("GBC vert foncé (droite + A)", _GRN2, _RED, _RED),
    "inverted": ("GBC inversé (droite + B)", *((_K, 0x008484, 0xFFDE00, _W),) * 3),
    "green": ("première Game Boy (vert)", *((0x9BBC0F, 0x8BAC0F, 0x306230, 0x0F380F),) * 3),
    "pocket": ("Game Boy Pocket (gris-vert)", *((0xC5CAA4, 0x8C926B, 0x4A5138, 0x181818),) * 3),
    "light": ("Game Boy Light (rétroéclairée)", *((0x00B581, 0x009A71, 0x00694A, 0x004F3B),) * 3),
    "grey": ("niveaux de gris", *((_W, 0x999999, 0x555555, _K),) * 3),
}


def _local_config():
    """dev.json (only in a development copy): its own port and frame mapping, so it never talks to
    the emulator of the main install."""
    try:
        # (utf-8-sig: a BOM, as Notepad or PowerShell's utf8 write it, is skipped; without it a copy would fall
        # back to the main install's port and frame mapping)
        return json.loads((ROOT / "dev.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


_CFG = _local_config()
# PORT: the port the server asks for first. Another program may hold it: the server then takes a free one and
# writes it in runtime/server.port, which every client reads (server_port).
HOST, PORT = "127.0.0.1", int(_CFG.get("port", 8765))


def server_alive():
    """Is an emulator server of this install running? It holds a lock on runtime/server.lock for its whole life
    (a port that answers proves nothing: it can be another program's)."""
    import msvcrt
    try:
        with open(RUNTIME / "server.lock", "a+") as f:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        return False
    except OSError:
        return True


def server_port():
    """The port of the running server (runtime/server.port, written once it listens)."""
    try:
        return int((RUNTIME / "server.port").read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return PORT
# Screen shared between server.py (writer) and watch.py (reader): header (image counter, game frames,
# width, height) then RGB pixels (up to the GBA's 240x160). A named Windows mapping: no file, no socket.
FRAME_TAG = _CFG.get("frame_tag", "claude_gameboy_frame")
FRAME_HEADER = struct.Struct("<IIHH")
HD_MAX = 6  # a DS's 3D graphics, at most this many times the console's size (emu.NdsEmu.set_scale; sys.rs HD_MAX)
# after the biggest picture (a DS's two screens, one over the other): the HP the game's own bars show in this picture
# (reader.hp_bars), 6 at most: side u8 (0 none, 1 the player's, 2 the opponent's), place u8, HP u16 (sys.rs BARS)
FRAME_BARS, BAR, BARS_MAX = FRAME_HEADER.size + 256 * 384 * 3 * HD_MAX ** 2, struct.Struct("<BBH"), 6
FRAME_SIZE = FRAME_BARS + BAR.size * BARS_MAX
GB_FPS = 4194304 / 70224  # 59.73 frames per second on real hardware (GBA: 16777216 / 280896, the same)


def current():
    try:
        name = CURRENT.read_text(encoding="utf-8").strip()
    except OSError:
        name = ""
    return name if name in GAMES else "red"


def set_current(name):
    if name not in GAMES:
        raise ValueError(f"unknown game {name!r} ({', '.join(GAMES)})")
    CURRENT.write_text(name, encoding="utf-8")


# How each game's ROM is recognised in rom\ whatever its file name: see GAMES (sha1, then header: GB title at
# 0x134 + Japan or not at 0x14A, GBA game code at 0xAC).
ROM_EXTS = (".gb", ".gbc", ".gba", ".nds")


def rom_id(path):
    """("gb", header title) or ("gba", game code) of a ROM file; None when unreadable."""
    try:
        with open(path, "rb") as f:
            head = f.read(0x150)
    except OSError:
        return None
    if path.suffix.lower() == ".nds" and len(head) >= 0x10:
        return "nds", head[0x0C:0x10].decode("latin-1")
    if path.suffix.lower() == ".gba" and len(head) >= 0xB0:
        return "gba", head[0xAC:0xB0].decode("latin-1")
    if len(head) >= 0x144:
        return "gb", head[0x134:0x144].split(b"\x00")[0].decode("latin-1").strip()
    return None


@lru_cache(None)
def _sha1(path, size, mtime):
    import hashlib
    try:
        return hashlib.sha1(Path(path).read_bytes()).hexdigest()
    except OSError:
        return ""


def sha1(p):
    if p.suffix.lower() == ".nds":
        return ""  # 64 to 512 MB each, read at every menu: a DS game is known by its header's game code
    try:
        st = p.stat()
    except OSError:
        return ""
    return _sha1(str(p), st.st_size, st.st_mtime_ns)


def rom_files():
    folder = ROOT / "rom"
    return sorted(p for p in folder.glob("*") if p.suffix.lower() in ROM_EXTS) if folder.is_dir() else []


def identify(p):
    """The game id of a ROM file from its SHA-1 (known good dumps; a DS ROM: its game code), None if unknown."""
    if p.suffix.lower() == ".nds":
        got = rom_id(p)
        return next((n for n, g in GAMES.items() if got and g["platform"] == "nds" and g["header"] == got[1]), None)
    h = sha1(p)
    return next((n for n, g in GAMES.items() if h in g["sha1"] + g.get("sha1_11", [])), None)


def _header_ok(g, p):
    got = rom_id(p)
    if not got or got[0] != g["platform"]:
        return False
    if g["platform"] in ("gba", "nds"):
        return got[1] == g["header"]
    if not got[1].startswith(g["header"]):
        return False
    try:
        with open(p, "rb") as f:
            f.seek(0x14A)
            japan = f.read(1) == b"\x00"
    except OSError:
        return False
    return japan == (g["lang"] == "J")


def rom_path(name):
    """The ROM of rom/ for this game, whatever its file name: a known good dump (SHA-1) first, else a ROM with this
    game's header that no other game claims (an unusual dump of the same game). rom/<usual name> if none."""
    g = GAMES[name]
    files = rom_files()
    for p in files:
        if sha1(p) in g["sha1"] + g.get("sha1_11", []):
            return p
    for p in files:
        if _header_ok(g, p) and identify(p) in (None, name):
            return p
    return ROOT / "rom" / g["rom"]


def sym_file(name):
    """The game's symbol file (Japanese Green: its 1.1 revision has its own)."""
    g = GAMES[name]
    if g.get("sym11") and sha1(rom_path(name)) in g.get("sha1_11", []):
        return g["sym11"]
    return g["sym"]


@lru_cache(None)
def symbols(name):
    """GB: name -> (bank, address) from the pret .sym file (+ ALIASES: a name another disassembly uses)."""
    out = {}
    for line in (DATA / sym_file(name)).read_text(encoding="utf-8").splitlines():
        m = re.match(r"([0-9a-f]{2}):([0-9a-f]{4}) (\S+)", line)
        if m:
            out[m.group(3)] = (int(m.group(1), 16), int(m.group(2), 16))
    for want, others in ALIASES.items():
        o = next((o for o in others if o in out), None) if want not in out else None
        if o is not None:
            out[want] = out[o]
    return out


def addr(name, sym):
    return symbols(name)[sym][1]


# The Game Boy's ROM banks. The CPU sees 32 KiB of the cartridge: $0000-$3FFF is always the file's first 16 KiB
# (bank 0), $4000-$7FFF shows one other 16 KiB bank, the one the game switched in. A pointer in the ROM is such a CPU
# address, its bank given apart (a `db BANK(label)` next to it, or the bank of the table holding it).
GB_BANK_SIZE = 0x4000            # 16 KiB
GB_SWITCHABLE = range(0x4000, 0x8000)   # the CPU addresses of the switched-in bank


def gb_rom_offset(bank, address):
    """The file offset of the CPU `address` while ROM `bank` is switched in: bank 0's addresses are the file's own;
    $4000-$7FFF is `bank`'s first byte to its last, at bank x 16 KiB in the file."""
    return address if address < GB_BANK_SIZE else bank * GB_BANK_SIZE + address - GB_BANK_SIZE


def gb_bank_of(offset):
    """The ROM bank a file offset is in (a pointer read there points into this same bank: tables and their texts)."""
    return offset // GB_BANK_SIZE


# national Pokédex sizes by generation
NATIONAL_DEX = {1: 151, 2: 251, 3: 386, 4: 493, 5: 649}


def rom_offset(name, sym):
    """File offset of a ROM label (pret .sym: bank and CPU address; bank 0's labels, RAM ones too, as they are)."""
    bank, a = symbols(name)[sym]
    return a if bank == 0 else gb_rom_offset(bank, a)


PREFER_SIZE = {"SMENU": 0xC}


@lru_cache(None)
def gba_symbols(name):
    """GBA: UPPER-CASE name -> (address, size). English pret table, then the language patch (addresses
    that differ in that language; absent = same as English)."""
    import yaml
    g = GAMES[name]
    out = {}
    for addr, size, label in gba_sym_lines(name):
        out.setdefault(label, (addr, size))  # static functions repeat a name: the first one (player's) wins
    # static variables repeat a name too: the one meant is told by its size (sMenu: the 12-byte struct Menu of
    # menu.c, not a 4-byte pointer of another file; the first one was taken, so no menu's cursor was read)
    for label, size in PREFER_SIZE.items():
        out[label] = next(((a, s) for a, s, n in gba_sym_lines(name) if n == label and s == size), out.get(label, (0, 0)))
    patch = gba_patch_lists(name)
    if g.get("ram_shift"):
        lo, hi, d = g["ram_shift"]
        out = {k: ((a + d, s) if lo <= a < hi and k not in patch else (a, s)) for k, (a, s) in out.items()}
    for label, addrs in patch.items():
        out[label] = (addrs[0], out.get(label, (0, 0))[1])
    for label, addr in g.get("sym_fix", {}).items():
        out[label] = (addr, out.get(label, (0, 0))[1])
    return out


@lru_cache(None)
def gba_sym_lines(name):
    """Every (address, size, UPPER-CASE name) of the English pret table, duplicates included."""
    out = []
    for line in (DATA / GAMES[name]["sym"]).read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) == 4:
            out.append((int(parts[0], 16), int(parts[2], 16), parts[3].upper()))
    return tuple(out)


@lru_cache(None)
def gba_patch_lists(name):
    """UPPER-CASE name -> every address the language patch gives (some functions exist in several
    copies, e.g. one battle input handler per controller: player, Oak's tutorial, Safari...)."""
    import yaml
    g = GAMES[name]
    if not g.get("lang_patch") or g["language"] == "E":  # the English ROM is the pret table itself
        return {}
    patch = yaml.safe_load((DATA / g["lang_patch"]).read_text(encoding="utf-8")) or {}
    out = {}
    for label, by_lang in patch.items():
        a = (by_lang or {}).get(g["language"])
        if a is not None:
            out[label.upper()] = [int(x) for x in (a if isinstance(a, list) else [a])]
    return out


def gba_addr(name, sym):
    return gba_symbols(name)[sym.upper()][0]


def pretty(const):
    words = const.replace("_", " ").title().split()
    return " ".join(w.upper() if re.fullmatch(r"\d+[A-Za-z]|B\d+F|\d+F|Ss|Pc|Tm|Hm", w) else w for w in words)


def camel(name):
    """'LittlerootTown_ProfessorBirchsLab' -> 'Littleroot Town Professor Birchs Lab'."""
    name = name.replace("_", " ")
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Za-z])(?=\d)", " ", name)


@lru_cache(None)
def map_names(name):
    """Gen 1: {map id: name}. Gen 2 and 3: {(group, number): name}."""
    g = GAMES[name]
    if g["gen"] == 3:
        data = json.loads((DATA / g["maps"]).read_text(encoding="utf-8"))
        return {(gi, mi): camel(m) for gi, group in enumerate(data["group_order"]) for mi, m in enumerate(data[group])}
    text = (DATA / g["maps"]).read_text(encoding="utf-8")
    names = {}
    if g["gen"] == 1:
        for i, m in enumerate(re.finditer(r"^\s*map_const (\w+)", text, re.M)):
            names[i] = pretty(m.group(1))
    else:
        group = number = 0
        for line in text.splitlines():
            if re.match(r"\s*newgroup\b", line):
                group, number = group + 1, 0
            m = re.match(r"\s*map_const (\w+)", line)
            if m and group:
                number += 1
                names[(group, number)] = pretty(m.group(1))
    return names


# The things drawn as map objects (full_map's "objects", kind "thing"), by the readers' key: (French, English). The
# window names them (hover) and draws the boulders, rocks and Cut trees apart; ./g map lists them by name.
THINGS = {
    "boulder": ("rocher (Force : le pousser)", "boulder (Strength: push it)"),
    "rock": ("rocher (Éclate-Roc : le briser)", "rock (Rock Smash: break it)"),
    "cut": ("arbuste (Coupe)", "small tree (Cut)"),
    "ball": ("Poké Ball posée (pas un objet à ramasser)", "Poké Ball (not an item to pick up)"),
    "paper": ("papier", "paper"), "pokedex": ("Pokédex", "Pokédex"), "clipboard": ("bloc-notes", "clipboard"),
    "fossil": ("fossile", "fossil"), "old_amber": ("Vieil Ambre", "Old Amber"), "console": ("console", "game console"),
    "trophy": ("trophée", "trophy"), "doll": ("poupée / coussin", "doll / cushion"), "town_map": ("carte", "town map"),
    "gem": ("joyau", "gem"), "sign": ("panneau", "sign"), "meteorite": ("météorite", "meteorite"),
    "boat": ("bateau", "boat"), "truck": ("camion", "truck"), "bag": ("sac", "bag"), "box": ("carton", "moving box"),
    "cable_car": ("téléphérique", "cable car"), "submarine": ("ombre du sous-marin", "submarine shadow"),
    "statue": ("statue", "statue"), "triangle": ("triangle mystérieux", "mysterious triangle"),
    "mailbox": ("boîte aux lettres", "mailbox"), "snowball": ("boule de neige", "snowball"),
    "decor": ("objet du décor", "decoration"),
}


def thing(key):
    """A thing object's extra fields: {"thing": key, "what": French name, "what_en": English} ({} when unknown)."""
    if key not in THINGS:
        return {}
    return {"thing": key, "what": THINGS[key][0], "what_en": THINGS[key][1]}


FOE_SEEN = ("species", "nick", "dex", "level", "hp", "max_hp", "status", "types", "owned", "shiny",
            "ev")   # (ev: what its species gives when beaten, the same for all: not a secret of this one)


def hide_foes(st):
    """The agent sees of an opponent only what the battle screen shows: no moves, stats, ability,
    nature, item, DVs/personality (the window's own peeks keep them for its cards). Shiny it sees: the game shows
    it (other colours, the sparkles as it comes out)."""
    if st.get("enemies"):
        st["enemies"] = [{k: e[k] for k in FOE_SEEN if k in e} for e in st["enemies"]]
        st["enemy"] = st["enemies"][0]
    elif st.get("enemy"):
        st["enemy"] = {k: st["enemy"][k] for k in FOE_SEEN if k in st["enemy"]}
    return st


def process_alive(pid):
    """Windows: is this process still running? (OpenProcess + GetExitCodeProcess == STILL_ACTIVE)"""
    import ctypes
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    code = ctypes.c_ulong()
    ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
    k32.CloseHandle(h)
    return bool(ok) and code.value == 259

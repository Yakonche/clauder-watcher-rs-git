"""Gen 3 reader, the Pokédex (Hoenn and FireRed / LeafGreen screens, entries from the ROM) and Emerald's
PokéNav (its menus, Match Call)."""
import re
from functools import lru_cache

import games
import numpy as np
import units

from ram3_base import EOS, GBA_ROM, TYPES, decode, data_table
from ram3_layouts import (LIST_MENU, LIST_MENU_ITEM, POKEDEX_ENTRY_HEAD, POKEDEX_ENTRY_SIZES, POKEDEX_LIST_ITEM,
                          POKEDEX_VIEW, SAVE_BLOCK2_HEAD, TASK)

# Species whose (height dm, weight hg) find gPokedexEntries in a ROM: the same numbers in every language build
# (Bulbasaur, Ivysaur, Venusaur, Charmander, Pikachu)
KNOWN_SIZES = {1: (7, 69), 2: (10, 130), 3: (20, 1000), 4: (6, 85), 25: (4, 60)}
DEX_SIZE_AT = POKEDEX_ENTRY_HEAD.offset("height")   # the (height, weight) pair's place in an entry
DEX_TEXT_MAX = 600   # bytes read for a Pokédex page (EOS-ended, ~150 letters): a bound, not the game's


def size_bytes(dm, hg):
    """The 4 bytes of a (height, weight) pair as an entry stores them (u16 each, little-endian)."""
    return dm.to_bytes(2, "little") + hg.to_bytes(2, "little")


# R/S/E's Pokédex search screen: sSearchOptions (pokeemerald src/pokedex.c), one struct SearchOption per criterion:
# {options pointer (u32), the task data index of its cursor (u8), of its scroll offset (u8), the options' count (u16)}.
# The ROM is searched for those six entries' numbers in a row, the pointers captured (they move between builds):
SEARCH_OPTIONS = (   # (criterion, cursor's task data index, scroll's, options: ARRAY_COUNT(...) - 1)
    ("name", 6, 7, 10),    # sDexSearchNameOptions: DON'T SPECIFY, ABC, DEF... (10)
    ("color", 8, 9, 11),   # sDexSearchColorOptions
    ("type1", 10, 11, 18),  # sDexSearchTypeOptions (the left type)
    ("type2", 12, 13, 18),  # the same list (the right type)
    ("order", 4, 5, 6),    # sDexOrderOptions
    ("mode", 2, 3, 2))     # sDexModeOptions: HOENN, NATIONAL
SEARCH_OPTIONS_PATTERN = re.compile(b"".join(
    b"(....)" + bytes([cursor, scroll]) + count.to_bytes(2, "little") for _, cursor, scroll, count in SEARCH_OPTIONS),
    re.S)


class DexMixin:
    # Pokédex -----------------------------------------------------------------------------------
    def dex_entries(self):
        """(ROM address, entry size) of gPokedexEntries (ram3_layouts.POKEDEX_ENTRY_HEAD: the national number its
        index), found by the sizes of entries 1-4 (KNOWN_SIZES) one entry apart. (0, 0) when not found."""
        if hasattr(self, "_dex_entries"):
            return self._dex_entries
        self._dex_entries, rom = (0, 0), self.rom_bytes()
        want = [size_bytes(*KNOWN_SIZES[n]) for n in (1, 2, 3, 4)]
        at = rom.find(want[0])   # (entry 1's size; entry 0 comes one entry before)
        while at >= 0 and not self._dex_entries[0]:
            for size in POKEDEX_ENTRY_SIZES:
                if all(rom[at + size * k:at + size * k + 4] == w for k, w in enumerate(want)):
                    self._dex_entries = (GBA_ROM + at - DEX_SIZE_AT - size, size)
            at = rom.find(want[0], at + 1)
        return self._dex_entries

    def dex_species(self, nat):
        """The species entry (data/gen3) of a national Pokédex number; {} when there is none."""
        if not hasattr(self, "_by_dex"):
            self._by_dex = {}
            for e in self.species:
                if e.get("national_dex_number"):
                    self._by_dex.setdefault(e["national_dex_number"], e)
        return self._by_dex.get(nat, {})

    def dex_size(self, height, weight):
        """Height (dm) and weight (hg) as the game's Pokédex page writes them: French metres and kg, English feet /
        inches and lbs (units.imperial_of: the game's own conversion and rounding)."""
        if self.lang != "E":
            return units.metric_text(height, weight)
        return units.imperial_text(*units.imperial_of(height, weight))

    def dex_entry(self, nat, owned=True):
        """A Pokédex entry: {"category", "height", "weight", "pages": [text...]} (a species only seen: the game shows
        ????? and no text)."""
        table, size = self.dex_entries()
        rom, o = self.rom_bytes(), table - GBA_ROM + size * nat
        if not table or not owned or not 0 < nat <= games.NATIONAL_DEX[3]:
            return {"category": "?????", "height": "???", "weight": "???", "pages": []}
        e = POKEDEX_ENTRY_HEAD.read(rom, o)
        cat = decode(e["categoryName"]).strip() + (" POKéMON" if self.lang == "E" else "")
        height, weight = self.dex_size(e["height"], e["weight"])
        pages = []
        for p in [e["description"], e["description2"]][:2 if self.lay.get("static") else 1]:   # (R/S: two pages)
            if 0 < p - GBA_ROM < len(rom):
                pages.append(decode(rom[p - GBA_ROM:p - GBA_ROM + 400]).strip())
        return {"category": cat, "height": height, "weight": weight, "pages": pages}

    def dex_search_options(self):
        """R/S/E: the Pokédex search screen's criteria (sSearchOptions: 6 entries {options pointer, the task data
        index of its cursor, of its scroll offset, count u16}: name, colour, type 1, type 2, order, mode; found by
        those indexes and counts, the same in every language): [(cursor index, scroll index, [option texts])]; an
        options list is {description pointer, title pointer} an entry. [] when not found."""
        if not hasattr(self, "_dex_search"):
            rom, out = self.rom_bytes(), []
            m = SEARCH_OPTIONS_PATTERN.search(rom)
            for k, (_, cursor, scroll, count) in enumerate(SEARCH_OPTIONS if m else ()):
                p = int.from_bytes(m.group(k + 1), "little") - GBA_ROM   # (that option's list of texts)
                # (an option: {description pointer, title pointer}, 8 bytes; the title shown in the list)
                texts = [self.rom_text(int.from_bytes(rom[p + 8 * j + 4:p + 8 * j + 8], "little")) or "?"
                         for j in range(count)] if 0 < p < len(rom) - 8 * count else []
                out.append((cursor, scroll, texts))
            self._dex_search = out if all(t for _, _, t in out) else []
        return self._dex_search

    # (the Pokédex's words drawn as pictures, as on screen: its START menu, an entry's tabs, the search screen)
    DEX_WORDS = {
        "F": {"menu": ["RETOUR LISTE", "HAUT DE LISTE", "BAS DE LISTE", "FERMER POKéDEX"], "back": "RETOUR POKéDEX",
              "tabs": ["ZONE", "CRI", "TAIL.", "RETOUR"], "rs_tabs": ["PAGE", "ZONE", "CRI", "TAIL."],
              "top": ["RECH.", "TRI", "RETOUR"], "rows": ["NOM", "COUL.", "TYPE", "TYPE", "ORDRE", "MODE", "OK"]},
        "E": {"menu": ["BACK TO LIST", "LIST TOP", "LIST BOTTOM", "CLOSE POKéDEX"], "back": "BACK TO POKéDEX",
              "tabs": ["AREA", "CRY", "SIZE", "CANCEL"], "rs_tabs": ["PAGE", "AREA", "CRY", "SIZE"],
              "top": ["SEARCH", "SHIFT", "CANCEL"], "rows": ["NAME", "COLOR", "TYPE", "TYPE", "ORDER", "MODE", "OK"]}}

    def hoenn_dex(self):
        """R/S/E: the Pokédex on screen (its callback CB2_Pokedex; R/S MainCB = CB2_InitPokedex + 0x374), told by its
        input tasks. struct PokedexView (POKEDEX_VIEW; Emerald sPokedexView, R/S gPokedexView): the list (struct
        PokedexListItem {national number, seen:1, owned:1}), pokemonListCount, selectedPokemon, dexMode (0 Hoenn,
        1 national), dexOrder, seenCount, ownCount, isSearchResults, selectedScreen (an entry's tab; Emerald: area,
        cry, size, cancel; R/S: page, area, cry, size, and descriptionPageNum the text's page), the START menu's
        menuCursorPos. sPokedexListItem points at the row whose entry is shown. The search task's data: [0] the top
        bar's item, [1] the criterion, then each criterion's cursor and scroll (dex_search_options). {"menu",
        "lines"}."""
        if self.lay.get("badge1") == 0x820:
            return None
        rs, cb = bool(self.lay.get("static")), self.callback2()
        try:
            if self.funcs.get(cb, "") != "CB2_POKEDEX" and not (rs and cb == (self.s("CB2_InitPokedex") & ~1) + 0x374):
                return None
            v, item = self.bus.u32(self.s("gPokedexView" if rs else "sPokedexView")), self.bus.u32(self.s("sPokedexListItem"))
        except KeyError:
            return None
        if not 0x02000000 <= v < 0x0203F000:
            return None
        tasks = set(self.active_tasks())
        words = self.DEX_WORDS.get(self.lang, self.DEX_WORDS["E"])
        layout = POKEDEX_VIEW["rs" if rs else "emerald"]
        view = layout.read(self.bus.bytes(v, layout.size))
        count, sel, mode, order = view["pokemonListCount"], view["selectedPokemon"], view["dexMode"], view["dexOrder"]
        opts = self.dex_search_options()

        def row(a):   # (a struct PokedexListItem's address)
            nat, fl = POKEDEX_LIST_ITEM.read(self.bus.bytes(a, POKEDEX_LIST_ITEM.size)).values()
            e = self.dex_species(nat)
            num = e.get("hoenn_dex_number", 0) if mode == 0 else nat
            return (f"N°{num:03d} {self.local(e) if fl & 1 and e else '-----'}",
                    "capturé" if fl & 2 else "vu" if fl & 1 else "pas vu", nat, fl)
        # the search screen
        search = self.task_named(("TASK_HANDLESEARCHPARAMETERINPUT", "TASK_HANDLESEARCHMENUINPUT",
                                  "TASK_HANDLESEARCHTOPBARINPUT", "TASK_SEARCHCOMPLETEWAITFORINPUT"))
        if search:
            d = [w & 0xFFFF for w in TASK.read(self.bus.bytes(search[1], TASK.size))["data"]]   # (read unsigned)
            # (the MODE criterion: only with the National Pokédex, SaveBlock2's pokedex.nationalMagic = 0xDA)
            national = self.bus.u8(self.sb2() + SAVE_BLOCK2_HEAD.offset("nationalMagic")) == 0xDA
            shown = [k for k in ((0, 1, 2, 3, 4, 5, 6) if d[0] == 0 else (4, 5, 6)) if k != 5 or national]

            def value(k):
                c, s, texts = opts[k]
                return texts[d[c] + d[s]] if d[c] + d[s] < len(texts) else "?"
            crit = []
            for k in shown if opts else ():
                if k == 2:
                    crit.append(f"{words['rows'][2]} = {value(2)} + {value(3)}")
                if k in (0, 1, 4, 5):
                    crit.append(f"{words['rows'][k]} = {value(k)}")
            crit = " ; ".join(crit)
            if search[0] == "TASK_SEARCHCOMPLETEWAITFORINPUT":
                return {"menu": "pokedex_search (recherche finie, son message à l'écran : press \"a\")", "lines": []}
            if search[0] == "TASK_HANDLESEARCHTOPBARINPUT" and d[0] < 3:
                top = words["top"]
                return {"menu": f"pokedex_search (barre du haut : cursor {d[0] + 1}/3 = {top[d[0]]} ; {' / '.join(top)} ; "
                                f"left / right : choisir, \"a\" : entrer ({top[0]} : chercher par critères, {top[1]} : "
                                f"changer l'ordre de la liste), \"b\" : retour à la liste ; {crit})", "lines": []}
            if search[0] == "TASK_HANDLESEARCHMENUINPUT" and d[1] < 7 and opts:
                here = words["rows"][d[1]] + (f" 1 ({value(2)})" if d[1] == 2 else f" 2 ({value(3)})" if d[1] == 3
                                              else "" if d[1] == 6 else f" ({value(d[1])})")
                return {"menu": f"pokedex_search ({words['top'][min(d[0], 2)]} : cursor = {here} ; {crit} ; "
                                f"{words['rows'][6]} ; flèches : choisir un critère, \"a\" : ouvrir sa liste "
                                f"({words['rows'][6]} : lancer), \"b\" : retour à la barre du haut)", "lines": []}
            if search[0] == "TASK_HANDLESEARCHPARAMETERINPUT" and d[1] < 6 and opts:
                c, s, texts = opts[d[1]]
                k = d[c] + d[s]
                if k < len(texts):
                    name = words["rows"][d[1]] + (" 1" if d[1] == 2 else " 2" if d[1] == 3 else "")
                    return {"menu": f"pokedex_search ({name} : cursor {k + 1}/{len(texts)} = {texts[k]} ; "
                                    f"{' / '.join(texts)} ; up / down : choisir, \"a\" : valider, \"b\" : annuler)",
                            "lines": []}
            return {"menu": "pokedex_search", "lines": []}
        # an entry's pages
        info = {"TASK_HANDLEINFOSCREENINPUT", "TASK_PAGESCREENPROCESSINPUT"} & tasks
        area = {"TASK_WAITFORAREASCREENINPUT", "TASK_AREASCREENPROCESSINPUT"} & tasks
        cry = {"TASK_HANDLECRYSCREENINPUT", "TASK_CRYSCREENPROCESSINPUT"} & tasks
        size = {"TASK_HANDLESIZESCREENINPUT", "TASK_SIZESCREENPROCESSINPUT"} & tasks
        if (info or area or cry or size) and 0x02000000 <= item < 0x0203F000:
            label, state, nat, fl = row(item)
            e = self.dex_entry(nat, bool(fl & 2))
            tabs = words["rs_tabs" if rs else "tabs"]
            if area:
                where = "" if rs else self._dex_area_where()
                return {"menu": f"pokedex_area ({label}, les zones où il vit sur la carte{where} ; \"b\" : retour à la "
                                f"fiche" + ("" if rs else ", left / right : autre onglet") + ")", "lines": []}
            if cry:
                return {"menu": f"pokedex_cry ({label} ; \"a\" : écouter son cri, \"b\" : retour à la fiche"
                                + ("" if rs else ", left / right : autre onglet") + ")", "lines": []}
            if size:
                return {"menu": f"pokedex_size ({label}, {e['height']}, sa taille à côté du dresseur ; \"b\" : retour à "
                                f"la fiche" + ("" if rs else ", left / right : autre onglet") + ")", "lines": []}
            tab = view["selectedScreen"]
            page = view["descriptionPageNum"] if rs else 0
            text = e["pages"][page] if page < len(e["pages"]) else ""
            pages = (f" ; texte page {page + 1}/2 (\"a\" sur {tabs[0]} : l'autre page)" if rs and e["pages"] else "")
            end = ", \"b\" : retour à la liste" if rs else f" ({tabs[3]} ou \"b\" : retour à la liste)"
            return {"menu": f"pokedex_entry ({label}, {state} ; {e['category']}, {e['height']}, {e['weight']}{pages} ; "
                            f"onglets : cursor {min(tab, 3) + 1}/4 = {tabs[min(tab, 3)]} ; {' / '.join(tabs)} ; left / "
                            f"right : onglet, \"a\" : l'ouvrir{end}, up / down : le Pokémon vu d'avant / d'après)",
                    "lines": ["  " + ln.strip() for ln in text.split("\n") if ln.strip()]}
        # the list and its START menu
        results = bool(view["isSearchResults"] & 1)
        menus = {"TASK_HANDLEPOKEDEXSTARTMENUINPUT", "TASK_POKEDEXMAINSCREENMENU",
                 "TASK_HANDLESEARCHRESULTSSTARTMENUINPUT", "TASK_POKEDEXRESULTSSCREENMENU"} & tasks
        lists = {"TASK_HANDLEPOKEDEXINPUT", "TASK_POKEDEXMAINSCREEN", "TASK_HANDLESEARCHRESULTSINPUT",
                 "TASK_POKEDEXRESULTSSCREEN"} & tasks
        if not (menus or lists) or not count or sel >= count or count > 387:
            return None
        results = results or bool({"TASK_HANDLESEARCHRESULTSINPUT", "TASK_POKEDEXRESULTSSCREEN",
                                   "TASK_HANDLESEARCHRESULTSSTARTMENUINPUT", "TASK_POKEDEXRESULTSSCREENMENU"} & tasks)
        lines, rows = [], v + layout.offset("pokedexList")
        for i in range(max(0, sel - 4), min(count, sel + 5)):
            label, state, _, _ = row(rows + POKEDEX_LIST_ITEM.size * i)
            lines.append(("» " if i == sel else "  ") + f"{label} ({state})")
        label, state, _, _ = row(rows + POKEDEX_LIST_ITEM.size * sel)
        if menus:
            names = words["menu"][:3] + [words["back"], words["menu"][3]] if results else words["menu"]
            k = view["menuCursorPos"]
            if k < len(names):
                return {"menu": f"pokedex_menu (cursor {k + 1}/{len(names)} = {names[k]} ; {' / '.join(names)} ; \"b\" : "
                                f"fermer ce menu)", "lines": lines}
            return {"menu": "pokedex_menu", "lines": lines}
        how = ""
        if len(opts) == 6:
            how = (f" ; {opts[5][2][mode] if mode < 2 else '?'}, {opts[4][2][order] if order < 6 else '?'}")
        totals = (f"résultats de la recherche : {count}" if results else
                  f"vus {view['seenCount']}, pris {view['ownCount']}")
        return {"menu": f"pokedex (cursor {sel + 1}/{count} = {label}, {state} ; {totals}{how} ; up / down : ±1, left / "
                        f"right : ±7, \"a\" : sa fiche (un Pokémon vu), \"start\" : menu, \"select\" : recherche, \"b\" : "
                        + ("retour au Pokédex)" if results else "fermer)"), "lines": lines}

    def _dex_area_where(self):
        """hoenn_dex's area page, Emerald: " : " and the places found ("" when its screen is not read)."""
        # (sPokedexAreaScreen: overworld areas +0x10 {group, map, section u16}, their count +0x110, the special areas'
        # count +0x112, sections +0x620)
        try:
            a = self.bus.u32(self.s("sPokedexAreaScreen"))
        except KeyError:
            a = 0
        if not 0x02000000 <= a < 0x0203F000:
            return ""
        n1, n2 = min(self.bus.u16(a + 0x110), 0x40), min(self.bus.u16(a + 0x112), 0x20)
        secs = ([self.bus.u16(a + 0x12 + 4 * k) for k in range(n1)]
                + [self.bus.u16(a + 0x620 + 2 * k) for k in range(n2)])
        names = list(dict.fromkeys(self.mapsec_name(s) or "?" for s in secs))
        return " : " + (", ".join(names) if names else "aucune zone connue")

    # Emerald's PokéNav ---------------------------------------------------------------------------
    # the main menu's items are drawn as pictures (sMenuItems ids 0..13: map, condition, match call, ribbons, switch off,
    # party, search, cancel, cool, beauty, cute, smart, tough, cancel)
    NAV_WORDS = {"F": ["CARTE DE HOENN", "CONDITION", "MATCH PHONE", "RUBANS", "ETEINDRE", "EQUIPE PKMN", "RECHERCHE",
                       "RETOUR", "SANG-FROID", "BEAUTE", "GRACE", "INTELLIGENCE", "ROBUSTESSE", "RETOUR"],
                 "E": ["HOENN MAP", "CONDITION", "MATCH CALL", "RIBBONS", "SWITCH OFF", "PARTY PKMN", "SEARCH", "CANCEL",
                       "COOL", "BEAUTY", "CUTE", "SMART", "TOUGH", "CANCEL"]}
    NAV_MENUS = [[0, 1, 4], [0, 1, 2, 4], [0, 1, 2, 3, 4], [5, 6, 7], [8, 9, 10, 11, 12, 13]]   # (by menu type)
    NAV_PAGES = {7: "pokenav_condition (l'état (condition) d'un Pokémon de l'équipe ; up / down : le Pokémon suivant, "
                    "\"b\" : retour)",
                 8: "pokenav_search (les Pokémon classés par ce critère ; up / down : choisir, \"a\" : son état, "
                    "\"b\" : retour)",
                 9: "pokenav_condition (l'état d'un Pokémon trouvé par la recherche ; \"b\" : retour)",
                 12: "pokenav_ribbons (les Pokémon qui ont des rubans ; up / down : choisir, \"a\" : ses rubans, "
                     "\"b\" : retour)",
                 13: "pokenav_ribbons (les rubans d'un Pokémon ; flèches : choisir un ruban, \"b\" : retour)"}

    def match_call_tables(self):
        """Emerald, ROM tables found by their shape: gTrainers (0x28 bytes an entry: class +1, name +4, party size u32
        +0x20 1..6 and a party pointer +0x24 for 300 entries, entry 0 empty), gTrainerClassNames (13 bytes each, just
        before it), gRematchTable (16 bytes an entry, trainerIds[0] first: entries 0x41.. are the gym leaders, the
        trainers after Roxanne 265 with her class), sMatchCallHeaders (21 header pointers; headers 9.. type 5 with
        rematch ids 0x41..). {} when not found."""
        if hasattr(self, "_mc_tables"):
            return self._mc_tables
        self._mc_tables, rom = {}, self.rom_bytes()
        if len(rom) < 0x100000:
            return self._mc_tables
        u = np.frombuffer(rom[:len(rom) // 4 * 4], "<u4").astype(np.int64)
        n = len(u) - 3100
        ok = u[8:8 + n] == 0
        for k in range(1, 6):
            size, ptr = u[10 * k + 8:10 * k + 8 + n], u[10 * k + 9:10 * k + 9 + n]
            ok &= (size >= 1) & (size <= 6) & ((ptr >> 25) == 4)
        hits = [c for c in np.flatnonzero(ok).tolist()
                if all(1 <= u[c + 10 * k + 8] <= 6 and u[c + 10 * k + 9] >> 25 == 4 for k in range(6, 300))]
        if not hits:
            return self._mc_tables
        tr = 4 * hits[0]
        leaders = [k for k in range(265, 300) if rom[tr + 40 * k + 1] == rom[tr + 40 * 265 + 1]][:4]
        h = np.frombuffer(rom[:len(rom) // 2 * 2], "<u2").astype(np.int64)
        m = len(h) - 1200
        ok = np.ones(m, bool)
        for j, t in enumerate(leaders):
            ok &= h[8 * (0x41 + j):8 * (0x41 + j) + m] == t
        rem = np.flatnonzero(ok)
        ok = np.ones(len(u) - 30, bool)
        for k in range(9, 13):   # (headers 9..12: type 5, rematch ids 0x41..0x44)
            p = u[k:k + len(u) - 30] - 0x08000000
            p = np.where((p >= 0) & (p < len(rom) - 8), p, 0)
            ok &= (np.frombuffer(rom, np.uint8)[p] == 5) & (np.frombuffer(rom, np.uint8)[p + 4] == 0x41 + k - 9)
        heads = None
        for c in np.flatnonzero(ok).tolist():
            p = [int(u[c + k]) - 0x08000000 for k in range(21)]
            if all(0 <= x < len(rom) - 16 for x in p):
                heads = 4 * c
                break
        if len(leaders) == 4 and len(rem) and heads is not None:
            self._mc_tables = {"trainers": tr, "classes": (tr - 858) & ~3, "rematch": 2 * int(rem[0]), "headers": heads}
        return self._mc_tables

    def match_call_name(self, special, header):
        """A Match Call entry's line as the list shows it: "LA RESISTANTE ROXANNE" (a header's description and name:
        types 2 / 5 {rematch id u16 +4, description +8, name +0xC or the rematch's trainer}, the others {description
        +4, name +8}), "AROMA ROSE" (a trainer of the rematch table: class and name); "?" when not found."""
        t, rom = self.match_call_tables(), self.rom_bytes()
        if not t:
            return "?"

        def u32(o):
            return int.from_bytes(rom[o:o + 4], "little")

        def text(p):
            return self.rom_text(p) or "" if 0x08000000 <= p < 0x08000000 + len(rom) else ""

        def trainer(rm):
            k = int.from_bytes(rom[t["rematch"] + 16 * rm:t["rematch"] + 16 * rm + 2], "little")
            e = t["trainers"] + 40 * k
            if not 0 < k < 900 or e + 40 > len(rom):
                return "", ""
            c = t["classes"] + 13 * rom[e + 1]
            return decode(rom[c:c + 13]), decode(rom[e + 4:e + 16])
        if not special:
            return " ".join(trainer(header)).strip() or "?"
        if header >= 21:
            return "?"
        p = u32(t["headers"] + 4 * header) - 0x08000000
        if not 0 <= p < len(rom) - 16:
            return "?"
        if rom[p] in (2, 5):   # (type 2, Wally: +0xC points to his texts by progress, the name is his trainer's)
            rm = int.from_bytes(rom[p + 4:p + 6], "little")
            desc, name = text(u32(p + 8)), (text(u32(p + 12)) if rom[p] == 5 else "") or trainer(rm)[1]
        else:
            desc, name = text(u32(p + 4)), text(u32(p + 8))
        return f"{desc} {name}".strip() or "?"

    def pokenav_menu(self):
        """Emerald's PokéNav (callback2 CB2_Pokenav, its task Task_Pokenav 0x2C after it, the same in every language):
        gPokenavResources {currentMenuCb1 +0, currentMenuIndex u32 +4 (0..5 the main menu and its submenus, 6 the map
        (map_screen), 7 a party Pokémon's condition, 8 the search results, 9 one found, 11 Match Call, 12 / 13 ribbons),
        substructPtrs[] +0x10}: [1] the menu handler {menuType u16 +0 (sMenuItems row), cursorPos s16 +2,
        currMenuItem +4}; Match Call: [5] {optionCursorPos u16 +0, maxOptionId +2, option ids pointer +4}, [6] +0x1C the
        options' arrow (set while CALL / CHECK / CANCEL is shown), [17] the list: windowState +0x888 {windowTopIndex,
        listLength, entriesOffscreen, selectedIndexOffset, entriesOnscreen u16, item size u32 +0xC, items +0x10}, items
        {isSpecialTrainer, mapSec, headerId u16}. None elsewhere."""
        if self.lay.get("static") or self.lay.get("badge1") == 0x820:
            return None
        try:
            res = self.bus.u32(self.s("gPokenavResources"))
        except KeyError:
            return None
        cb = self.callback2()
        if not 0x02000000 <= res < 0x0203F000:
            return None
        tasks = self.bus.bytes(self.s("gTasks"), 16 * TASK.size)
        if not any(TASK.get(tasks, "func", TASK.size * i) & ~1 == cb + 0x2C
                   and TASK.get(tasks, "isActive", TASK.size * i) for i in range(16)):
            return None
        idx, subs = self.bus.u32(res + 4), [self.bus.u32(res + 0x10 + 4 * k) for k in range(19)]

        def ok(p):
            return 0x02000000 <= p < 0x0203F000
        words = self.NAV_WORDS.get(self.lang, self.NAV_WORDS["E"])
        if idx <= 5 and ok(subs[1]):
            kind, cur = self.bus.u16(subs[1]), self.bus.s16(subs[1] + 2)
            if kind < len(self.NAV_MENUS) and 0 <= cur < len(self.NAV_MENUS[kind]):
                items = [words[i] for i in self.NAV_MENUS[kind]]
                title = ("MENU PRINCIPAL", "MENU PRINCIPAL", "MENU PRINCIPAL", words[1], words[6])[kind]
                back = "éteindre" if kind < 3 else "retour"
                return (f"pokenav ({title} : cursor {cur + 1}/{len(items)} = {items[cur]} ; {' / '.join(items)} ; "
                        f"\"a\" : choisir, \"b\" : {back})")
        if idx == 11 and ok(subs[17]) and ok(subs[5]):
            ws = subs[17] + 0x888
            top, n, sel = self.bus.u16(ws), self.bus.u16(ws + 2), self.bus.u16(ws + 6)
            size, items = self.bus.u32(ws + 0xC), self.bus.u32(ws + 0x10)
            if not (0 < n <= 100 and size == 4 and ok(items) and top + sel < n):
                return "pokenav_match_call"
            raw = self.bus.bytes(items, 4 * n)

            def row(k):
                place = self.mapsec_name(raw[4 * k + 1]) or ("INCONNU" if self.lang == "F" else "UNKNOWN")
                return f"{self.match_call_name(raw[4 * k], raw[4 * k + 2] | raw[4 * k + 3] << 8)}, {place}"
            k = top + sel
            if ok(subs[6]) and self.bus.u32(subs[6] + 0x1C):   # (the options box over the list)
                mc, ids = subs[5], self.bus.u32(subs[5] + 4)
                cur, count = self.bus.u16(mc), self.bus.u16(mc + 2) + 1
                texts = self.match_call_option_texts(ids)
                opts = list(self.mem(ids, count)) if count <= 3 else []
                if texts and opts and all(o < 3 for o in opts) and cur < count:
                    labels = [texts[o] for o in opts]
                    return (f"pokenav_match_call ({row(k)} : cursor {cur + 1}/{count} = {labels[cur]} ; "
                            f"{' / '.join(labels)} ; \"a\" : choisir, \"b\" : retour)")
                return f"pokenav_match_call ({row(k)} : cursor {cur + 1}/{count})"
            page = [row(j) for j in range(top, min(n, top + 8))]
            return (f"pokenav_match_call (cursor {k + 1}/{n} = {row(k)} ; cette page : {' / '.join(page)} ; up / down : "
                    f"±1, right / left : page, \"a\" : appeler..., \"b\" : retour)")
        return self.NAV_PAGES.get(idx)

    def match_call_option_texts(self, ids):
        """Emerald: sMatchCallOptionTexts (CALL, CHECK, CANCEL): the first 3 ROM text pointers close together (within
        0x40) and short texts in the 0x800 bytes after the option ids' tables (sMatchCallOptionsNoCheckPage)."""
        if hasattr(self, "_mc_options"):
            return self._mc_options
        self._mc_options, rom = [], self.rom_bytes()
        o0 = ids - 0x08000000
        for o in range(o0 & ~3, min(o0 + 0x800, len(rom) - 12), 4) if 0 < o0 < len(rom) else ():
            p = [int.from_bytes(rom[o + 4 * k:o + 4 * k + 4], "little") - 0x08000000 for k in range(3)]
            if all(0 <= x < len(rom) for x in p) and max(p) - min(p) < 0x40:
                t = [decode(rom[x:x + 20]) for x in p]
                if all(t) and all(len(s) <= 10 for s in t):
                    self._mc_options = t
                    break
        return self._mc_options

    def dex_screen(self):
        """The Pokédex on screen: {"menu": the `menu:` line, "lines": the `screen:` lines}, None when it is not."""
        d = None if self.in_battle() else self.hoenn_dex()
        return d if d and not self.screen_black() else None

    def frlg_dex_names(self):
        """FRLG: the texts of the Pokédex's contents page by id (0..8 the habitats, 9 the numerical list, 10 A to Z,
        11 type, 12 lightest, 13 smallest): its ROM list {text, id} found by its ids (headers -3, the last row -2)."""
        if not hasattr(self, "_frlg_dex_names"):
            ids = (-3, 9, -3, 0, 1, 2, 3, 4, 5, 6, 7, 8, -3, 10, 11, 12, 13, -3, -2)
            rom, self._frlg_dex_names = self.rom_bytes(), {}
            m = re.search(b"(?s)" + b"".join(b"...." + re.escape((i & 0xFFFFFFFF).to_bytes(4, "little")) for i in ids),
                          rom)
            for k, i in enumerate(ids) if m else ():
                if i >= 0:
                    p = int.from_bytes(rom[m.start() + 8 * k:m.start() + 8 * k + 4], "little")
                    self._frlg_dex_names[i] = self.rom_text(p) or "?"
        return self._frlg_dex_names

    def frlg_dex(self):
        """FRLG: the Pokédex on screen (its callback CB2_PokedexScreen), told by its tasks: Task_PokedexScreen the
        contents page, Task_DexScreen_NumericalOrder / _CharacteristicOrder a list, Task_DexScreen_CategorySubmenu a
        habitat's pages (and the page of a Pokémon opened there), Task_DexScreen_ShowMonPage a Pokémon's page. The
        lists are ListMenus (ListMenuItem {text, id} in the ROM for the contents page: ids 0..8 habitats, 9.. list
        modes, -3 a header; in RAM for a list: id = species | seen << 16 | caught << 17). sPokedexScreenData:
        unlockedCategories u32 +8 (a habitat with nothing seen is greyed), pageSpecies[4] u16 +0x18, category +0x28, pageNum +0x2B,
        numMonsOnPage +0x2C, categoryCursorPosInPage +0x2D, dexOrderId +0x42, windowIds +0x4A (a Pokémon's page shown:
        [0] set; its area / size page: [4] set), dexSpecies u16 +0x5A, numSeenKanto / numOwnedKanto / numSeenNational
        / numOwnedNational u16 +0x66.. {"menu", "lines"}."""
        if self.funcs.get(self.callback2(), "") != "CB2_POKEDEXSCREEN":
            return None
        try:
            p, base, dummy = self.bus.u32(self.s("sPokedexScreenData")), self.s("gTasks"), self.s("ListMenuDummyTask") & ~1
        except KeyError:
            return None
        if not 0x02000000 <= p < 0x0203F000:
            return None
        tasks = set(self.active_tasks())
        rows, cur = [], 0
        for i in range(16):   # (the list on screen: the ROM's rows too, list_menus reads RAM lists only)
            task = self.bus.bytes(base + TASK.size * i, TASK.size)
            f = TASK.get(task, "func") & ~1
            if TASK.get(task, "isActive") and (f == dummy or self.funcs.get(f, "") == "LISTMENUDUMMYTASK"):
                lm = LIST_MENU.read(task, TASK.offset("data"))
                n = lm["totalItems"]
                raw = self.mem(lm["items"], LIST_MENU_ITEM.size * n) if 0 < n < 400 else b""
                items = LIST_MENU_ITEM.read_array(raw, len(raw) // LIST_MENU_ITEM.size)
                rows = [(decode(self.mem(e["name"], 40)).strip(), e["id"]) for e in items]
                cur = lm["scrollOffset"] + lm["selectedRow"]
                break

        def mon(species, fl=None):
            e = self.species[species] if 0 < species < len(self.species) else {}
            nat = e.get("national_dex_number", 0)
            if fl is None:   # (seen: SaveBlock2's pokedex.seen)
                seen = bool(nat and self.bus.u8(self.sb2() + SAVE_BLOCK2_HEAD.offset("seen") + (nat - 1) // 8)
                            >> ((nat - 1) % 8) & 1)
                fl = (2 if nat and self.owned(nat) else 0) | (1 if seen else 0)
            return (f"N°{nat:03d} {self.local(e) if fl & 1 and e else '-----'}",
                    "capturé" if fl & 2 else "vu" if fl & 1 else "pas vu", nat, fl)
        wins, names = self.bus.bytes(p + 0x4A, 5), self.frlg_dex_names()
        if {"TASK_DEXSCREEN_SHOWMONPAGE", "TASK_DEXSCREEN_CATEGORYSUBMENU"} & tasks and (wins[0] != 0xFF or wins[4] != 0xFF):
            label, state, nat, fl = mon(self.bus.u16(p + 0x5A))
            e = self.dex_entry(nat, bool(fl & 2))
            if wins[4] != 0xFF:
                return {"menu": f"pokedex_area ({label}, ses zones sur la carte et sa taille ({e['height']}) à côté du "
                                f"dresseur ; \"a\" : fermer la fiche, \"b\" : retour à sa première page, \"start\" : son "
                                f"cri)", "lines": []}
            text = e["pages"][0] if e["pages"] else ""
            return {"menu": f"pokedex_entry ({label}, {state} ; {e['category']}, {e['height']}, {e['weight']} ; \"a\" : "
                            f"page suivante (zones et taille), \"b\" : retour, \"start\" : son cri)",
                    "lines": ["  " + ln.strip() for ln in text.split("\n") if ln.strip()]}
        if "TASK_DEXSCREEN_CATEGORYSUBMENU" in tasks:
            n, k, cat = self.bus.u8(p + 0x2C), self.bus.u8(p + 0x2D), self.bus.u8(p + 0x28)
            mons = [mon(self.bus.u16(p + 0x18 + 2 * j)) for j in range(min(n, 4))]
            if not mons or k >= len(mons):
                return None
            labels = [f"{m[0]} ({m[1]})" for m in mons]
            return {"menu": f"pokedex_category ({names.get(cat, 'habitat')} : cursor {k + 1}/{len(mons)} = {labels[k]} ; "
                            f"{' / '.join(labels)} ; left / right : Pokémon voisin, puis la page d'avant / d'après de cet "
                            f"habitat (au-delà de la première / dernière page : retour au sommaire) ; \"a\" : sa fiche, "
                            f"\"b\" : retour au sommaire)", "lines": []}
        if {"TASK_DEXSCREEN_NUMERICALORDER", "TASK_DEXSCREEN_CHARACTERISTICORDER"} & tasks and rows and cur < len(rows):
            lines = []
            for i in range(max(0, cur - 4), min(len(rows), cur + 5)):
                label, state, _, _ = mon(rows[i][1] & 0xFFFF, rows[i][1] >> 16 & 3)
                lines.append(("» " if i == cur else "  ") + f"{label} ({state})")
            label, state, _, _ = mon(rows[cur][1] & 0xFFFF, rows[cur][1] >> 16 & 3)
            order = names.get(9 + self.bus.u8(p + 0x42), "liste")
            return {"menu": f"pokedex_list ({order} : cursor {cur + 1}/{len(rows)} = {label}, {state} ; up / down : ±1, "
                            f"left / right : ±9 ; \"a\" : sa fiche (un Pokémon vu), \"b\" : retour au sommaire)",
                    "lines": lines}
        if "TASK_POKEDEXSCREEN" in tasks and rows and cur < len(rows) and rows[cur][1] != -3:
            unlocked = self.bus.u32(p + 8)

            def text(t, v):
                return t + (" (rien de vu : fermé)" if 0 <= v <= 8 and not unlocked >> v & 1 else "")
            pick = [(t, v) for t, v in rows if v != -3]
            groups = []
            for t, v in rows:
                if v == -3:
                    groups.append([t, []])
                    continue
                if groups:
                    groups[-1][1].append(text(t, v))
            body = " ; ".join(f"{h} : {' / '.join(g)}" for h, g in groups if g)
            national = self.bus.u8(self.sb2() + SAVE_BLOCK2_HEAD.offset("nationalMagic")) == 0xB9   # (National Pokédex)
            totals = f"vus {self.bus.u16(p + 0x66)}, pris {self.bus.u16(p + 0x68)}" + (
                f" (Kanto) ; vus {self.bus.u16(p + 0x6A)}, pris {self.bus.u16(p + 0x6C)} (National)" if national else "")
            return {"menu": f"pokedex (sommaire : cursor {pick.index(rows[cur]) + 1}/{len(pick)} = "
                            f"{text(*rows[cur])} ; {totals} ; {body} ; up / down : choisir, \"a\" : ouvrir, \"b\" : fermer "
                            f"le Pokédex)", "lines": []}
        return None

    def frlg_dex_screen(self):
        """FRLG's Pokédex on screen: {"menu": the `menu:` line, "lines": the `screen:` lines}, None when it is not."""
        if self.lay.get("badge1") != 0x820 or self.in_battle():
            return None
        d = self.frlg_dex()
        return d if d and not self.screen_black() else None


# the Pokédex's pages (the window's bubble) ----------------------------------------------------------------------------
# FireRed / LeafGreen's DexScreen_PrintMonCategory (pokefirered src/pokedex_screen.c) copies the category into a
# buffer up to a byte: 0x00 (the space) in English FireRed 1.0 ("POISON PIN" shows "POISON POKéMON"), EOS (0xFF) in
# the French builds and in Ultra Violet (patched). Found by its code, the two compared bytes captured. THUMB code (two
# bytes an instruction, little-endian: "0006" is the instruction 0x0600):
_FRLG_CATEGORY_LOOP = re.compile(rb"""
    \x00\x06    # lsls r0, r0, #24        ; r0 << 24: a u8 argument in the top byte
    \x00\x28    # cmp  r0, #0             ; zero?
    \x14\xd0    # beq  (past the loop)
    \x28\x78    # ldrb r0, [r5, #0]       ; r0 = category[0]  (r5: the category, r4: i = 0)
    (.) \x28    # cmp  r0, #<stop>        ; the byte the copy stops at                                   -> group 1
    \x1b\xd0    # beq  (past the loop)
    \x69\x46    # mov  r1, sp             ; the buffer on the stack...
    \x09\x19    # adds r1, r1, r4         ; ... + i
    \x08\x31    # adds r1, #8             ; ... + 8
    \x28\x19    # adds r0, r5, r4         ; &category[i]
    \x00\x78    # ldrb r0, [r0, #0]
    \x08\x70    # strb r0, [r1, #0]       ; buffer[i] = category[i]
    \x60\x1c    # adds r0, r4, #1         ; i + 1 ...
    \x00\x06    # lsls r0, r0, #24
    \x04\x0e    # lsrs r4, r0, #24        ; ... as a u8: i = (i + 1) & 0xFF
    \x28\x19    # adds r0, r5, r4
    \x00\x78    # ldrb r0, [r0, #0]       ; category[i]
    (.) \x28    # cmp  r0, #<stop>        ; the same byte, at the loop's end                              -> group 2
    \x0e\xd0    # beq  (past the loop)
    """, re.S | re.X)
# gSpeciesInfo (pokefirered struct SpeciesInfo, base stats): 28 bytes a species, its types at +6 / +7, found by the
# first two species' stats (HP, Attack, Defense, Speed, Sp. Atk, Sp. Def, type 1, type 2), in every build
SPECIES_INFO_SIZE = 28
SPECIES_INFO_TYPES = 6
BULBASAUR_STATS = bytes([45, 49, 49, 45, 65, 65, 12, 3])   # (types 12 GRASS, 3 POISON: TYPES)
IVYSAUR_STATS = bytes([60, 62, 63, 60, 80, 80, 12, 3])
NUM_SPECIES = 412   # internal species numbers (1-411, with the 25 unused "?" slots between Celebi and Treecko)


def _dex_table(rom):
    """(file offset, entry size) of gPokedexEntries in a GBA ROM, by content (the language builds move it): entries
    1, 2, 25 have the sizes of KNOWN_SIZES and entry 1 a text pointer into the ROM. None when not found."""
    first = size_bytes(*KNOWN_SIZES[1])
    at = rom.find(first)
    while at >= 0:
        for size in POKEDEX_ENTRY_SIZES:
            base = at - DEX_SIZE_AT - size   # (entry 0's start)
            sizes_ok = base >= 0 and all(rom[base + size * n + DEX_SIZE_AT:base + size * n + DEX_SIZE_AT + 4]
                                         == size_bytes(*KNOWN_SIZES[n]) for n in (2, 25))
            if not sizes_ok:
                continue
            p = POKEDEX_ENTRY_HEAD.get(rom, "description", base + size) - GBA_ROM
            if 0 < p < len(rom) and base + (games.NATIONAL_DEX[3] + 1) * size <= len(rom):
                return base, size
        at = rom.find(first, at + 1)
    return None


def _dex_types(rom):
    """Internal species number -> its types (TYPES names) from the ROM's base stats (gSpeciesInfo: SPECIES_INFO_SIZE
    bytes a species), found by Bulbasaur's and Ivysaur's stats; {} when not found."""
    at = rom.find(BULBASAUR_STATS)
    next_one = lambda at: rom[at + SPECIES_INFO_SIZE:at + SPECIES_INFO_SIZE + len(IVYSAUR_STATS)]   # noqa: E731
    while at >= SPECIES_INFO_SIZE and next_one(at) != IVYSAUR_STATS:
        at = rom.find(BULBASAUR_STATS, at + 1)
    if at < SPECIES_INFO_SIZE:
        return {}
    base = at - SPECIES_INFO_SIZE   # (species 0's entry)
    out = {}
    for sp in range(1, NUM_SPECIES):
        types_at = base + SPECIES_INFO_SIZE * sp + SPECIES_INFO_TYPES
        t1, t2 = rom[types_at], rom[types_at + 1]
        if t1 < len(TYPES) and t2 < len(TYPES):
            out[sp] = [TYPES[t1]] if t1 == t2 else [TYPES[t1], TYPES[t2]]
    return out


def _internal_numbers():
    """dex_entries (FR/LG): national Pokédex number (1..386) -> the first internal species number (data/gen3)."""
    internal = {}
    for i, e in enumerate(data_table("species")):
        if 0 < (e.get("national_dex_number") or 0) <= games.NATIONAL_DEX[3]:
            internal.setdefault(e["national_dex_number"], i)
    return internal


def _entry_texts(rom, o, count):
    """dex_entries: the text pages (`count` pointers: description, description2) of the gPokedexEntries entry at
    file offset o, decoded."""
    e, pages = POKEDEX_ENTRY_HEAD.read(rom, o), []
    for p in [e["description"], e["description2"]][:count]:
        if 0 < p - GBA_ROM < len(rom):
            pages.append(decode(rom[p - GBA_ROM:p - GBA_ROM + DEX_TEXT_MAX]))
    return pages


@lru_cache(None)
def dex_entries(name):
    """The game's own Pokédex pages for the window's bubble (pokedex.py), from the ROM file alone: {"lang", "show":
    {"seen": [], "caught": [...]}, "entries": {national number: {"category", the size (units.size: "height" dm,
    "weight" hg, "imperial", "own"), "types" (FR/LG), "text"}}}.
    What the game shows (pret's PrintMonInfo / DexScreen_DrawMonDexPage, checked on screenshots): a species only seen
    has "?????", "???" height and weight and no text; a caught one everything. FR/LG's list also writes a caught
    species' types (none for one only seen); R/S/E show no types. R/S have two text pages (joined here), Emerald and
    FR/LG one. None when the ROM is not read."""
    import lang   # (lang imports games only; imported here to keep this module's imports as they were)
    try:
        g = games.GAMES[name]
        if g.get("gen") != 3 or g.get("game3") not in ("rs", "emerald", "frlg"):
            return None
        rom = games.rom_path(name).read_bytes()
        found = _dex_table(rom)
        if not found:
            return None
        base, size = found
        frlg, english = g["game3"] == "frlg", g["lang"] == "E"
        loop = _FRLG_CATEGORY_LOOP.search(rom) if frlg else None
        cut_at_space = bool(loop and loop.group(1) == b"\x00")
        if frlg:
            types = _dex_types(rom)
            internal = _internal_numbers()
        entries = {}
        for n in range(1, games.NATIONAL_DEX[3] + 1):
            o = base + size * n
            head = POKEDEX_ENTRY_HEAD.read(rom, o)
            cat = head["categoryName"].split(bytes([EOS]))[0]
            if cut_at_space:
                cat = cat.split(b"\x00")[0]   # (0x00: the space; see _FRLG_CATEGORY_LOOP)
            text = "\n".join(_entry_texts(rom, o, 2 if g["game3"] == "rs" else 1))
            if english:   # (an English line ending in a hyphen ends a compound's first word: "well-" "developed";
                # "fine--but durable--" "thread": a dash)
                text = re.sub(r"(?<=\w)(--?)\n(?=\w)", r"\1", text)
            e = {"category": decode(cat).strip(), **units.size(dm=head["height"], hg=head["weight"]),
                 "text": lang.tidy(text)}
            if frlg and types.get(internal.get(n)):
                e["types"] = types[internal[n]]
            entries[n] = e
        caught = ["category", "height", "weight"] + (["types"] if frlg and types else []) + ["text"]
        return {"lang": g["lang"], "show": {"seen": [], "caught": caught}, "entries": entries}
    except Exception:  # noqa: BLE001  (a ROM not understood: no entries)
        return None

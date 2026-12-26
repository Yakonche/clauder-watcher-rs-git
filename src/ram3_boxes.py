"""Gen 3 reader, the PC's boxes: the storage's Pokémon for the boxes' schema and the Pokémon Storage System's
box screen."""
import forms
import games
import shiny

from ram3_base import NATURE_EFFECT, decode, exp_for, substructs
from ram3_layouts import BOX_POKEMON, POKEMON_STORAGE, TASK


class BoxesMixin:
    # the PC's boxes ----------------------------------------------------------------------------
    BOXES, BOX_SLOTS = 14, 30

    def storage(self):
        """struct PokemonStorage's address (POKEMON_STORAGE: currentBox, BoxPokemon boxes[14][30], boxNames[14][9],
        wallpapers): Ruby / Sapphire a static block, Emerald / FRLG behind gPokemonStoragePtr (it moves with the save
        blocks); None when not set."""
        p = self.s("gPokemonStorage") if self.lay.get("static") else self.bus.u32(self.s("gPokemonStoragePtr"))
        return p if 0x02000000 <= p < 0x02040000 - POKEMON_STORAGE.size else None

    def box_mon(self, raw, slot):
        """One BoxPokemon for the boxes' schema; None when the slot is empty. The secure part is encrypted
        (personality ^ OT id) and its four substructures are ordered by personality % 24 (substructs); the level is
        not stored in a box: it comes from the experience and the species' growth."""
        mon = BOX_POKEMON.read(raw)
        personality, ot = mon["personality"], mon["otId"]
        if not mon["flags"] & 2:   # (hasSpecies; a released slot is zeroed)
            return None
        sub = substructs(mon["secure"], personality, ot)
        g, m = sub["G"], sub["M"]
        species_id = g["species"]
        if not 0 < species_id < len(self.species):
            return None
        sp = self.species[species_id]
        egg = bool(m["ivs"] >> 30 & 1 or mon["flags"] & 4)   # (the IV word's isEgg, or the flags' isEgg)
        exp, rate = g["experience"], sp.get("level_up_type", "Medium Fast")
        level = 1
        while level < 100 and exp >= exp_for(level + 1, rate):
            level += 1
        ratio = sp.get("gender_ratio", 255)
        gender = None if ratio == 255 else 1 if ratio == 254 else 0 if ratio == 0 else int((personality & 0xFF) < ratio)
        item = g["heldItem"]
        out = {"slot": slot, "species": self.local(sp), "dex": sp.get("national_dex_number") or 0,
               "level": level, "nick": "" if egg else decode(mon["nickname"]), "uid": f"{personality:08x}",
               "gender": None if egg else gender,
               "shiny": shiny.from_ids(ot, personality),
               **forms.gen3_form(self.name, sp.get("national_dex_number") or 0, personality),
               "item": self.local(self.items[item]) if 0 < item < len(self.items) else "", "egg": egg}
        out.update(self.box_card(sp, sub, personality, level, exp, rate))
        return out

    def box_card(self, sp, sub, personality, level, exp, rate):
        """A BoxPokemon's team-card fields (`sub`: its substructures, substructs): types, moves with their PP, stats
        worked out (boxmon.stats3: base stats, IVs (misc), EVs (substructure E), nature), full HP, ability, nature,
        the experience bar's ends."""
        import boxmon
        g, a, e, m = sub["G"], sub["A"], sub["E"], sub["M"]
        moves = []
        for k in range(4):
            mid = a["moves"][k]
            if not mid or mid >= len(self.moves):
                continue
            mv = self.moves[mid]
            base = mv.get("pp", 0)
            moves.append({"name": self.local(mv), "type": (mv.get("type") or "?").upper(), "power": mv.get("base_power", 0),
                          "acc": round((mv.get("accuracy") or 0) * 100), "pp": a["pp"][k],
                          "max_pp": base + ((g["ppBonuses"] >> (2 * k)) & 3) * (base // 5)})
        iv = m["ivs"]
        abilities = sp.get("abilities") or []
        ability = abilities[min(iv >> 31, len(abilities) - 1)] if abilities else ""
        out = {"types": [t.upper() for t in sp.get("types", [])], "moves": moves, "status": "",
               "exp": exp, "exp_level": exp_for(level, rate), "exp_next": exp_for(level + 1, rate) if level < 100 else 0,
               "ability": self.local(self.abilities.get(ability.lower(), {"name": ability})) if ability else "",
               "nature": self.local(self.natures[personality % 25]),
               "nature_effect": NATURE_EFFECT.get(personality % 25, ""),
               "ivs": [iv >> 5 * i & 31 for i in range(6)], "evs": list(e["evs"])}
        bs = sp.get("base_stats") or {}
        keys = ("hp", "attack", "defence", "speed", "special_attack", "special_defence")
        if all(k in bs for k in keys):
            hp, stats = boxmon.stats3([bs[k] for k in keys], out["ivs"], out["evs"], level,
                                      personality % 25, shedinja=sp.get("national_dex_number") == 292)
            out.update(hp=hp, max_hp=hp, stats=stats)
        return out

    def boxes(self):
        """The PC's boxes (the shared schema: current, capacity, boxes [{name, mons: 30 x (None | mon)}]); None
        when no game is loaded. Peek reads this several times a second: the 33 KB are read at once and a box is
        decoded again only when its own bytes changed (`_box_cache`)."""
        if not self.ready():
            return None
        at = self.storage()
        if at is None:
            return None
        raw = bytes(self.bus.bytes(at, POKEMON_STORAGE.size))
        cur = POKEMON_STORAGE.get(raw, "currentBox")
        if cur >= self.BOXES:
            return None
        cache = getattr(self, "_box_cache", None)
        if cache is None:
            cache = self._box_cache = {}
        out = []
        size, first, names = BOX_POKEMON.size, POKEMON_STORAGE.offset("boxes"), POKEMON_STORAGE.offset("boxNames")
        box = self.BOX_SLOTS * size
        for b in range(self.BOXES):
            chunk = raw[first + b * box:first + (b + 1) * box]
            old = cache.get(b)
            if not old or old[0] != chunk:
                old = cache[b] = (chunk, [self.box_mon(chunk[k * size:(k + 1) * size], k)
                                          for k in range(self.BOX_SLOTS)])
            out.append({"name": decode(raw[names + 9 * b:names + 9 * b + 9]), "mons": old[1]})
        return {"current": cur, "capacity": self.BOX_SLOTS, "boxes": out}

    # The Pokémon Storage System's box screen, for the agent without the picture. Which screen: Emerald / FRLG by the
    # task function running (pokemon_storage_system.c; the French ROMs' are not in the language patch: the same
    # distance from Task_PokeStorageMain as in English), Ruby / Sapphire by gPokemonStorageSystemPtr->callback (the
    # box screen is callback2 sub_8096B38; pokeruby's unnamed functions, told apart by watching them).
    PSS_STATES = {
        "TASK_POKESTORAGEMAIN": "main", "SUB_8096C84": "main",
        "TASK_ONSELECTEDMON": "mon_menu", "SUB_8097078": "mon_menu",
        "TASK_HANDLEBOXOPTIONS": "box_menu", "SUB_809789C": "box_menu", "TASK_HANDLEWALLPAPERS": "box_menu",
        "TASK_JUMPBOX": "jump", "SUB_8097A64": "jump",
        "TASK_DEPOSITMENU": "deposit", "SUB_809746C": "deposit",
        "TASK_ONBPRESSED": "question", "TASK_ONCLOSEBOXPRESSED": "question", "SUB_8097CC0": "question",
        "TASK_RELEASEMON": "question",
        "TASK_INITPOKESTORAGE": "busy", "TASK_SHOWPARTYPOKEMON": "busy", "TASK_HIDEPARTYPOKEMON": "busy",
        "TASK_MOVEMON": "busy", "TASK_PLACEMON": "busy", "TASK_SHIFTMON": "busy", "TASK_WITHDRAWMON": "busy",
        "TASK_CHANGESCREEN": "busy", "TASK_NAMEBOX": "busy", "TASK_SHOWMONSUMMARY": "busy",
    }
    # in the screen's data (Emerald sStorage, FRLG gStorage, R/S gPokemonStorageSystemPtr): its small menu ({text,
    # id} x 7, the count after them), its message buffer, the Pokémon carried (struct Pokemon; FRLG: the static
    # sMonBeingCarried), the box chooser's box (chooseBoxMenu.curBox). Found by searching the data for the menu's
    # labels, the message, the carried Pokémon's personality and the box shown by the chooser (French ROMs).
    PSS_LAYOUT = {"emerald": {"menu": 0xC74, "msg": 0x2190, "moving": 0x20A4, "choose": 0x20A0},
                  "frlg": {"menu": 0xC70, "msg": 0x2180, "moving": None, "choose": 0x209C},
                  "rs": {"menu": 0x1180, "msg": 0x2690, "moving": 0x25B4, "choose": 0x25AC}}
    PSS_MODES = ("retirer", "déposer", "déplacer", "déplacer les objets")

    def pss_funcs(self):
        """This ROM's address of each storage screen function -> its kind (PSS_STATES)."""
        if not hasattr(self, "_pss_funcs"):
            anchor = "SUB_8096B38" if self.lay.get("static") else "TASK_POKESTORAGEMAIN"
            eng, sizes = {}, {}
            for a, size, n in games.gba_sym_lines(self.name):
                if 0x08000000 <= a < 0x0A000000:
                    eng.setdefault(n, a & ~1)
                    sizes.setdefault(n, size)
            try:
                delta = (self.s(anchor) & ~1) - eng[anchor]
            except KeyError:
                delta = None
            known = {n: a for n, a in eng.items() if n in self.PSS_STATES}
            # (the screen's other tasks, between its first and its last one: a moment the screen is moving)
            lo, hi = min(known.values(), default=0), max((a + sizes[n] for n, a in known.items()), default=0)
            busy = {a: "busy" for n, a in eng.items() if lo <= a < hi and (n.startswith("TASK_") or self.lay.get("static"))}
            self._pss_funcs = {} if delta is None else {a + delta: k for a, k in {
                **busy, **{a: self.PSS_STATES[n] for n, a in known.items()}}.items()}
            self._pss_cb2 = (self.s(anchor) & ~1) if self.lay.get("static") and delta is not None else None
        return self._pss_funcs

    def pss(self):
        """(kind of the storage screen's state, its data's address), None when that screen is not up."""
        funcs = self.pss_funcs()
        if not funcs:
            return None
        if self.lay.get("static"):
            if self.callback2() != self._pss_cb2:
                return None
            p = self.bus.u32(self.s("gPokemonStorageSystemPtr"))
            return (funcs.get(self.bus.u32(p) & ~1, "busy"), p) if 0x02000000 <= p < 0x02040000 else None
        tasks = self.bus.bytes(self.s("gTasks"), 16 * TASK.size)
        for i in range(16):
            f = TASK.get(tasks, "func", TASK.size * i) & ~1
            if TASK.get(tasks, "isActive", TASK.size * i) and f in funcs:
                p = self.bus.u32(self.s("gStorage" if self.lay.get("badge1") == 0x820 else "sStorage"))
                return (funcs[f], p) if 0x02000000 <= p < 0x02040000 else None
        return None

    def storage_cursor(self):
        """The box screen's cursor: {"state", "mode" (0 withdraw, 1 deposit, 2 move, 3 items), "area" ("box",
        "party", "title", "buttons"), "pos", "box" (shown), "held" (a Pokémon carried), "from" ((box, place) it
        was taken from)}; None when the box screen is not up. Ruby / Sapphire's cursor bytes follow each other
        (sBoxCursorArea, position, a Pokémon moved, its box, its place); Emerald / FRLG name each."""
        got = self.pss()
        if not got:
            return None
        state, p = got
        if self.lay.get("static"):
            area, pos, held, box, place = self.bus.bytes(self.s("sBoxCursorArea"), 5)
            mode = self.bus.u8(p + 5)
        else:
            area, pos, held, box, place = (self.bus.u8(self.s(n)) for n in (
                "sCursorArea", "sCursorPosition", "sIsMonBeingMoved", "sMovingMonOrigBoxId", "sMovingMonOrigBoxPos"))
            mode = self.bus.u8(self.s("sCurrentBoxOption"))
        at = self.storage()
        return {"state": state, "data": p, "mode": mode, "area": ("box", "party", "title", "buttons", "?")[min(area, 4)],
                "pos": pos, "box": self.bus.u8(at) if at else 0, "held": bool(held), "from": (box, place)}

    def storage_screen(self):
        """The `menu:` line of the box screen: `pc_box (...)` (the mode, the box shown, the cursor's place and the
        Pokémon under it, a Pokémon carried), `pc_box_menu (cursor k/n = ...)` (a Pokémon's or the box's small
        menu), `pc_box_choose (...)` (a box to pick: deposit, jump), `yes_no (...)`; "" when that screen is not up."""
        import boxes as boxtext
        c = self.storage_cursor()
        if not c:
            return ""
        fam = "rs" if self.lay.get("static") else "frlg" if self.lay.get("badge1") == 0x820 else "emerald"
        lay, p, state = self.PSS_LAYOUT[fam], c["data"], c["state"]
        bx = self.boxes()
        if not bx:
            return ""
        shown = bx["boxes"][c["box"] % self.BOXES]
        n_in = sum(1 for m in shown["mons"] if m)
        where = f"{shown['name']} ({c['box'] + 1}/{self.BOXES}), {n_in}/{self.BOX_SLOTS}"
        party = self.party()

        def under():
            """The cursor's place and what is there."""
            pos = c["pos"]
            if c["area"] == "box" and pos < self.BOX_SLOTS:
                m = shown["mons"][pos]
                return f"place {pos + 1} (rangée {pos // 6 + 1}, colonne {pos % 6 + 1}) = " + (
                    boxtext.mon_text(m) if m else "vide")
            if c["area"] == "party":
                if pos >= 6:
                    return "bouton RETOUR (sous l'équipe : ferme l'équipe)"
                return f"équipe {pos + 1} = " + (boxtext.mon_text(party[pos]) if pos < len(party) else "vide")
            if c["area"] == "title":
                return "titre de la boîte (gauche / droite : boîte précédente / suivante, \"a\" : son menu)"
            if c["area"] == "buttons":
                return ("bouton ÉQUIPE (montre l'équipe)" if pos == 0 else "bouton FERMER BOÎTE (quitte)")
            return "?"

        def message():
            if fam != "rs" and not self.window_visible(1):
                return ""
            text = decode(self.bus.bytes(p + lay["msg"], 48)).replace("\n", " ").strip()
            return f" ; message : {text}" if text and state not in ("main", "busy") else ""

        def carried():
            if c["mode"] == 3:
                try:
                    item = self.bus.u16(self.s("sMovingItemId"))
                except KeyError:
                    item = 0
                return f" ; objet tenu : {self.local(self.items[item])}" if 0 < item < len(self.items) else ""
            if not c["held"]:
                return ""
            at = self.s("sMonBeingCarried") if lay["moving"] is None else p + lay["moving"]
            m = self.pokemon(at)
            box, place = c["from"]
            origin = (f" (pris en place {place + 1} de {bx['boxes'][box]['name']})" if box < self.BOXES and place < 30
                      else f" (pris dans l'équipe, place {place + 1})" if box == self.BOXES and place < 6 else "")
            return f" ; tient : {boxtext.mon_text(m)}{origin} : \"a\" sur une place le pose (ou l'échange)" if m else ""

        mode = self.PSS_MODES[c["mode"]] if c["mode"] < 4 else "?"
        if state in ("mon_menu", "box_menu"):
            count = self.bus.u8(p + lay["menu"] + 56)
            labels = [self.rom_text(self.bus.u32(p + lay["menu"] + 8 * k)) or "?" for k in range(min(count, 7))]
            mc = self.menu_cursor()
            if labels and mc and mc[0] < len(labels):
                what = f"pour {under()}" if state == "mon_menu" else f"menu de la boîte {where}"
                return (f"pc_box_menu (cursor {mc[0] + 1}/{len(labels)} = {labels[mc[0]]} ; {' / '.join(labels)} ; "
                        f"{what}{message()} ; up / down : choisir, \"a\" : valider, \"b\" : fermer ce menu)")
        if state in ("jump", "deposit"):
            k = self.bus.u8(p + lay["choose"])
            if k < self.BOXES:
                b = bx["boxes"][k]
                free = self.BOX_SLOTS - sum(1 for m in b["mons"] if m)
                verb = "déposer dans" if state == "deposit" else "aller à"
                return (f"pc_box_choose ({verb} : {b['name']} ({k + 1}/{self.BOXES}), {free} place(s) libre(s) ; "
                        f"left / right : boîte précédente / suivante, \"a\" : choisir, \"b\" : annuler)")
        if state == "question":
            mc = self.menu_cursor()
            names = self.rs_yes_no() if self.lay.get("static") else self.yes_no_labels()
            if mc and mc[1] == 2 and len(names) == 2:
                return f"yes_no (cursor {mc[0] + 1}/2 = {names[mc[0]]} ; {' / '.join(names)}{message()})"
        busy = " ; écran en mouvement : attends (press \"wait30\")" if state == "busy" else ""
        return (f"pc_box (mode {mode} ; boîte affichée : {where} ; curseur : {under()}{carried()}{message()}{busy} ; "
                f"flèches : bouger, \"a\" : menu de la place, \"b\" : quitter ; ./g box : la boîte en texte, "
                f"./g box goto <place> : y aller)")

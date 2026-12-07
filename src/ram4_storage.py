"""Gen4Reader's options and PC (ram4.py): the game's options, the PC's boxes and the storage system's
screens (Diamond / Pearl / Platinum, HeartGold / SoulSilver)."""
import time

import numpy as np

import games
import rom4
from ds_common import option_item, OPTION_WORDS, PARTY_AT, RAM0, RAM_LEN, ROM_LANGS, text4
from ds_boxes import (box_card, BOX_MON, decode_box, growth_groups, GROWTH_AT, level_of, load_count, mon_words,
                      touch_storage)
from ds_layouts import (BOX_APP4, BOX_NAME, CURSOR_HGSS, CURSOR_PLACE, PC_BOX, PC_STORAGE, SAVE4, STORAGE_ARGS_HGSS,
                        STORAGE_MAIN_HGSS, TRAINER_INFO)

# the options word from the trainer's TrainerInfo (-4: where PlayerData starts, ds_layouts.SAVE4 "options")
OPTIONS_AT = SAVE4["pt"].offset("options") - SAVE4["pt"].offset("trainer_info")


class Gen4Storage:
    """Gen4Reader's options, PC boxes and storage screens (see ram4.Gen4Reader)."""

    # --- the game's options (the window's Réglages tab) -------------------------------------------------------
    # One u16 in the save's general block, just before the trainer's name (SAVE4 "options": PlayerData starts with
    # it, pret's Options): text speed bits 0-3 (0 slow .. 2 fast), sound 4-5 (0 stereo, 1 mono), battle style bit 6
    # (1 = set), battle scene bit 7 (1 = off), button mode 8-9 (Platinum / Diamond / Pearl: normal, START = X, L = A;
    # HeartGold / SoulSilver: normal, L = A), frame 10-14 (TYPE 1..20). Checked by changing each one in the game's own menu (French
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
            if t is None or t < -OPTIONS_AT:
                return None
            mem = self.ram()
            name = text4(TRAINER_INFO.get(mem, "name", t))
            if not name or "?" in name:
                return None
            b = int(mem[t + OPTIONS_AT])
            if b & 15 == 2:
                return ""
            mem[t + OPTIONS_AT] = (b & 0xF0) | 2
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
            if t is None or t < -OPTIONS_AT or not s:
                return None
            mem = self.ram()
            name = text4(TRAINER_INFO.get(mem, "name", t))
            if not name or "?" in name:   # (the title screen's blank data, memory being rewritten)
                return None
            w = int(mem[t + OPTIONS_AT:t + OPTIONS_AT + 2].view("<u2")[0])
            at = self.OPTION_AT[self.family]
            words = {"text_speed": OPTION_WORDS["speeds"], "battle_scene": OPTION_WORDS["scenes"],
                     "battle_style": OPTION_WORDS["styles"], "sound": OPTION_WORDS["sounds"]}
            got = {"text_speed": (w & 15, at["speeds"]), "battle_scene": (w >> 7 & 1, at["scenes"]),
                   "battle_style": (w >> 6 & 1, at["styles"]), "sound": (w >> 4 & 3, at["sounds"])}
            items = [self.option_row(key, s, at, w, got, words) for key in self.OPTION_ROWS[self.family]]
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

    def option_row(self, key, s, at, w, got, words):
        """One row of `options` (an option_item): s the option texts, at their places (OPTION_AT), w the options'
        u16, got {key: (value, first choice's text)}, words {key: the choices' French / English words}."""
        if key in got:
            v, first = got[key]
            choices = [(s[first + k], fr, en) for k, (fr, en) in enumerate(words[key])]
            return option_item(key, s[at[key]], choices, v)
        if key == "button_mode":
            b = at["buttons"]
            both = OPTION_WORDS["buttons"] if len(b) == 3 else OPTION_WORDS["buttons"][::2]
            return option_item(key, s[at[key]], [(s[k], fr, en) for k, (fr, en) in zip(b, both)], w >> 8 & 3)
        # the frame: TYPE 1..20, with its picture (cut from the ROM the first time)
        pics = self.frame_pictures()
        return option_item(key, s[at[key]], [(s[at["types"] + k], f"Type {k + 1}", f"Type {k + 1}") for k in range(20)],
                           w >> 10 & 31, pics)

    def frame_pictures(self):
        """The options' frames, a picture each (icons.frames, cut from the ROM once); [] when they are not found."""
        pics = getattr(self, "_frame_pics", None)
        if pics is None:
            try:
                import icons
                pics = icons.frames(self.name)
            except Exception:  # noqa: BLE001  (no pictures: the names alone)
                pics = []
            self._frame_pics = pics
        return pics

    # --- the PC's boxes -----------------------------------------------------------------------------------------
    # PCStorage, in the save right after its general block (ds_layouts.SAVE4 "pc_storage", PC_STORAGE, PC_BOX:
    # PKHeX's SAV4 layouts; checked by the box names' place in RAM in the French Diamond, Platinum and HeartGold)
    BOX_COUNT = 18

    def storage_at(self):
        """Offset in RAM of the PCStorage, None when no save is loaded."""
        g = self.general()
        if g is None:
            if self.party_at is None:
                self.party()
            if self.party_at is not None:
                g = self.party_at - self.sv["party"]
        return None if g is None else g + self.save4.offset("pc_storage")

    def box_mon(self, raw, slot):
        """One stored Pokémon in the window's form, None when the slot is empty."""
        m = decode_box(raw)
        if not m:
            return None
        groups = growth_groups(self.name, GROWTH_AT[4])
        group = groups[m["species"]] if m["species"] < len(groups) else 0
        level = level_of(m["exp"], group)
        name, types = self.species_of(m["species"])
        out = {"slot": slot, "species": name, "dex": m["species"],
               "level": level, "nick": m["nick"], "uid": f"{m['pid']:08x}",
               "gender": m["gender"], "shiny": m["shiny"], "form": m["form"],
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
            pcs = PC_STORAGE[self.family]
            first, size, names = pcs.offset("boxes"), PC_BOX[self.family].size, pcs.offset("box_names")
            mem = self.ram()
            end = st + names + BOX_NAME * self.BOX_COUNT
            if end > RAM_LEN:
                return None
            raw = mem[st:end].tobytes()
            cache = getattr(self, "_boxes", None)
            if cache and cache[0] == raw:
                return self.with_shown(cache[1])
            current = pcs.get(raw, "current_box")
            if current >= self.BOX_COUNT:
                return None   # (not a storage: a save being loaded)
            out = []
            for k in range(self.BOX_COUNT):
                at = first + size * k
                at_name = names + BOX_NAME * k
                name = rom4.text(np.frombuffer(raw[at_name:at_name + BOX_NAME], "<u2").tolist()).strip()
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
            if (st is None or self.u32(RAM0 + a + STORAGE_ARGS_HGSS.offset("pc_storage")) != RAM0 + st
                    or not self.alive(a)):
                return result
            shown = STORAGE_ARGS_HGSS.get(self.ram(), "box_shown", a)
            return {**result, "current": shown} if shown < len(result["boxes"]) else result
        except Exception:  # noqa: BLE001
            return result

    # --- the storage system's screen (Diamond / Pearl / Platinum) -------------------------------------------------
    # The box application (overlay 19) keeps its state in one heap block (ds_layouts.BOX_APP4) that starts with the
    # PCStorage and Party pointers (what finds it; again in its view part), found by watching it while moving
    # through the screens of the French Diamond and Platinum (the same offsets in both). The sub-task: 0 while the
    # cursor moves freely (else a menu, the box list, a question, the summary...). The menu's ids are entries 24 + id
    # of the ROM's box texts (msg file 14 Diamond / Pearl, 18 Platinum).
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
        g = st - self.save4.offset("pc_storage")
        want = (RAM0 + st, RAM0 + g + self.sv["party"] + PARTY_AT)
        a = getattr(self, "app_at", None)
        if (a is not None and self.u32(RAM0 + a + BOX_APP4.offset("pc_storage")) == want[0]
                and self.u32(RAM0 + a + BOX_APP4.offset("party")) == want[1] and self.alive(a)):
            return a
        self.app_at = None
        if time.time() - getattr(self, "app_looked", 0.0) < 0.5:   # (the whole memory: not at every look)
            return None
        self.app_looked = time.time()
        w = self.ram().view("<u4")
        for i in np.flatnonzero((w[:-1] == want[0]) & (w[1:] == want[1])).tolist():
            # (its block in use; the view's part starts with the same two pointers)
            if self.alive(4 * i) and self.u32(RAM0 + 4 * i + BOX_APP4.offset("view_pc_storage")) == want[0]:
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

            def get(field):
                return BOX_APP4.get(mem, field, a)
            boxes = self.boxes() or {"boxes": []}
            shown = get("box_shown")
            mode = get("mode")
            if shown >= self.BOX_COUNT or mode > 3:
                return None
            box = boxes["boxes"][shown] if shown < len(boxes["boxes"]) else {"name": f"{shown + 1}", "mons": []}
            area, col, row, slot, pslot = (get("cursor_" + k) for k in ("area", "col", "row", "slot", "party_slot"))
            out = {"screen": "box", "mode": ("deposit", "withdraw", "move", "items")[mode], "box": shown,
                   "box_name": box["name"], "cursor": {}, "mon": None, "held": None, "menu": None}
            # the Pokémon under the cursor (in a box or the party), the one held (MOVE), the item held (MOVE ITEMS)
            under = get("cursor_mon")
            if get("has_cursor_mon") and self.is_ptr(under):
                o = under - RAM0
                out["mon"] = self.box_mon(mem[o:o + BOX_MON].tobytes(), slot if area == 0 else pslot)
            held = get("held_mon")
            if get("held_state") == 2 and self.is_ptr(held):
                o = held - RAM0
                out["held"] = self.box_mon(mem[o:o + BOX_MON].tobytes(), None)
            item = get("held_item")
            if mode == 3 and 0 < item < 600:
                out["held_item"] = self.name_of("items", item, "")
            place = ("box", "party", "title", "party_button", "close_button")[area] if area < 5 else "?"
            out["cursor"] = {"place": place}
            if area == 0:
                out["cursor"].update(slot=slot, row=row, col=col)
            elif area == 1:
                out["cursor"].update(party_slot=pslot)
            self.box_cover(out, get, labels, area)
            out["text"] = self.storage_text(out, box, boxes)
            return out
        except Exception:  # noqa: BLE001  (memory being rewritten: next look)
            return None

    @staticmethod
    def box_cover(out, get, labels, area):
        """storage_screen's look at what covers the box: a menu, the box list, another screen (summary, naming,
        marks); sets out's "screen" ("party" with nothing over the box and the cursor on the team), "menu", "jump".
        get(field): BOX_APP4's field; labels: the box texts."""
        task = get("sub_task")
        window, is_menu = get("window"), get("window_is_menu")
        if is_menu:
            n, k, kind = get("menu_count"), get("menu_cursor"), get("menu_kind")
            ids = get("menu_ids")[:min(n, 8)]
            opts = [labels[24 + i] if 24 + i < len(labels) else f"#{i}" for i in ids]
            out["screen"] = "question" if kind == 0 else "menu"
            out["menu"] = {"kind": ("question", "mon", "box", "wallpaper")[kind] if kind < 4 else str(kind),
                           "options": opts, "cursor": k}
            return
        if window:
            out["screen"] = "box_list"
            out["jump"] = get("jump_box")
            return
        if task:
            out["screen"] = "other"
            return
        if area == 1:
            out["screen"] = "party"

    # HeartGold / SoulSilver: the storage screen's arguments (a heap block, ds_layouts.STORAGE_ARGS_HGSS: the
    # PCStorage and the Party, the same two pointers that find Diamond's; the box shown, the box picked in the box
    # strip, the number of the screen's step, its main block, which points to the cursor's block). The cursor
    # (CURSOR_HGSS): the table of its places (x, y on the bottom screen, ...), the place now. The table tells the
    # screen: the box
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
            g = st - self.save4.offset("pc_storage")
            want = (RAM0 + st, RAM0 + g + self.sv["party"] + PARTY_AT)
            a = getattr(self, "app_at", None)
            if (a is None or self.u32(RAM0 + a + STORAGE_ARGS_HGSS.offset("pc_storage")) != want[0]
                    or self.u32(RAM0 + a + STORAGE_ARGS_HGSS.offset("party")) != want[1] or not self.alive(a)):
                a = self.hgss_find_app(want)
                if a is None:
                    return None
            mem = self.ram()
            main = self.u32(RAM0 + a + STORAGE_ARGS_HGSS.offset("main"))
            cur = self.u32(main + STORAGE_MAIN_HGSS.offset("cursor")) if self.is_ptr(main) else 0
            table = self.u32(cur + CURSOR_HGSS.offset("places")) if self.is_ptr(cur) else 0
            if not self.is_ptr(cur) or not self.is_ptr(table):
                return None
            shown, strip, step = (STORAGE_ARGS_HGSS.get(mem, k, a) for k in ("box_shown", "box_strip", "step"))
            index = CURSOR_HGSS.get(mem, "index", cur - RAM0)
            boxes = self.boxes()
            if shown >= self.BOX_COUNT or not boxes:
                return None
            mode, loads = self.hgss_mode(step, (a, main))
            words = self.hgss_words()
            word = lambda k: words[k] if k < len(words) else f"#{k}"   # noqa: E731
            t = table - RAM0
            size = CURSOR_PLACE["hgss"]
            places = [(int(mem[t + size * k]), int(mem[t + size * k + 1])) for k in range(48)]
            here = places[index] if index < 48 else (0, 0)
            party = self.party()
            side = sorted((k for k in range(31, 44) if places[k][0] == 212 and 40 <= places[k][1] <= 136),
                          key=lambda k: places[k][1])
            cursor, menu, held, other = self.hgss_cursor(places, index, here, side, mode, word, boxes, strip, step,
                                                         ((a, main), loads, shown))
            jump = None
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

    def hgss_find_app(self, want):
        """HeartGold / SoulSilver: the storage screen's arguments, looked for in the whole memory (not at every look:
        once in half a second): a heap block in use that starts with want's two pointers (the PCStorage, the Party)
        and points to its main block. Sets app_at; None when not found."""
        self.app_at = None
        if time.time() - getattr(self, "app_looked", 0.0) < 0.5:   # (the whole memory: not at every look)
            return None
        self.app_looked = time.time()
        w = self.ram().view("<u4")
        first = STORAGE_ARGS_HGSS.offset("pc_storage")
        for i in np.flatnonzero((w[:-1] == want[0]) & (w[1:] == want[1])).tolist():
            b = 4 * i - first
            if self.alive(b) and self.is_ptr(self.u32(RAM0 + b + STORAGE_ARGS_HGSS.offset("main"))):
                self.app_at = b
                return b
        return None

    def hgss_mode(self, step, screen):
        """(the storage screen's mode, the count of states loaded): by its step, else the one remembered for this
        screen (screen: its arguments and main block) while no state is loaded, else the PC menu's choice just
        made; None when not known."""
        mode = self.HGSS_STEPS.get(step)
        loads = load_count(self.emu)
        known = getattr(self, "storage_mode", (None, None, None))
        if mode:
            self.storage_mode = (screen, mode, loads)
            return mode, loads
        if known[0] == screen and known[2] == loads:   # (the same screen: no state loaded since)
            return known[1], loads
        if getattr(self, "pc_choice", (None, None))[1] == loads:   # (just opened: the PC menu's choice)
            return self.pc_choice[0], loads
        return mode, loads

    def hgss_cursor(self, places, index, here, side, mode, word, boxes, strip, step, under):
        """hgss_storage's screen, told by the cursor's table of places: (cursor, menu, held, other) for
        touch_storage. here: the cursor's place; side: the places of a Pokémon's side menu; word(k): a box text;
        under: (the screen's arguments and main block, the states loaded, the box shown)."""
        if places[0] == (24, 36) and places[30] == (84, 16):   # the box
            return self.hgss_box_cursor(index, here, side, mode, word, under)
        if places[0] == (24, 36) and places[30][0] == 192:   # a Pokémon held: the box, the team, the strip
            return self.hgss_held_cursor(places, index, here, word, boxes, strip, step, under)
        if places[0] == (40, 52) and places[1] == (80, 60):   # the deposit's team panel
            return self.hgss_deposit_cursor(index, here, side, mode, word)
        if places[0][1] == 23 and places[0][0] == 43:   # the box's menu, its box strip
            return self.hgss_box_menu(places, index, word, boxes, strip)
        return ({"index": index, "place": "other"}, None, None,
                "un autre écran du système de stockage (fonds, nom, marques, résumé...) ou une transition : B revient")

    def hgss_side_options(self, mode, side, word):
        """The labels of a Pokémon's side menu (its buttons by mode, else numbered), then its RETOUR."""
        ids = self.HGSS_SIDE.get(mode, ())
        return ([word(k) for k in ids] if len(ids) == len(side) else
                [f"bouton {k + 1}" for k in range(len(side))]) + [word(71)]

    def hgss_box_cursor(self, index, here, side, mode, word, under):
        """hgss_cursor on the box (30 slots, its title, a Pokémon's side menu, the buttons)."""
        if index < 30:
            # (the Pokémon a MOVE will pick up: the held one is not told apart in memory, the box keeps it
            # at its place until it is put down)
            self.hgss_under = under + (index,)
            return {"index": index, "place": "box", "slot": index}, None, None, None
        if index == 30:
            return {"index": index, "place": "title"}, None, None, None
        if index in side:
            opts = self.hgss_side_options(mode, side, word)
            return {"index": index, "place": "menu"}, {"kind": "mon", "options": opts, "cursor": side.index(index)}, None, None
        if here == (224, 168) and side and index > side[0]:   # (the side menu's RETOUR)
            opts = self.hgss_side_options(mode, side, word)
            return {"index": index, "place": "menu"}, {"kind": "mon", "options": opts, "cursor": len(opts) - 1}, None, None
        name = {(224, 168): word(62), (44, 168): word(60),
                (140, 168): word(61) if mode == "move" else "du milieu, en bas"}.get(here, f"place {index}")
        return {"index": index, "place": "button", "name": name}, None, None, None

    def hgss_held_cursor(self, places, index, here, word, boxes, strip, step, under):
        """hgss_cursor with a Pokémon held (MOVE): the box, the team, the box strip; the one held (where it was
        picked up in the box, while the screen stays the same)."""
        got = getattr(self, "hgss_under", None) if step in (0x73, 0x74) else None   # (not: putting down)
        held = None
        if got and got[0] == under[0] and got[1] == under[1] and got[2] < len(boxes["boxes"]):
            held = boxes["boxes"][got[2]]["mons"][got[3]]
        if step in (0x73, 0x74):
            held = held or {"slot": None, "species": "?", "nick": "un Pokémon", "level": "?", "egg": False,
                            "gender": None, "shiny": False, "item": ""}
        team = sorted((k for k in range(30, 36)), key=lambda k: (places[k][1] // 32, places[k][0]))
        if index < 30:
            return {"index": index, "place": "box", "slot": index}, None, held, None
        if index in team:
            return {"index": index, "place": "party", "party_slot": team.index(index)}, None, held, None
        if here[1] == 23:
            return {"index": index, "place": "button", "name": f"bande des boîtes, « {boxes['boxes'][strip]['name']} »"
                    if strip < len(boxes["boxes"]) else "bande des boîtes"}, None, held, None
        return {"index": index, "place": "button", "name": word(73) if here == (212, 162) else f"place {index}"}, None, held, None

    def hgss_deposit_cursor(self, index, here, side, mode, word):
        """hgss_cursor on the deposit's team panel and its side menu."""
        if index < 6:
            return {"index": index, "place": "party", "party_slot": index}, None, None, None
        if index in side or (here == (224, 168) and side):
            opts = self.hgss_side_options(mode, side, word)
            return ({"index": index, "place": "menu"},
                    {"kind": "mon", "options": opts, "cursor": side.index(index) if index in side else len(opts) - 1}, None, None)
        return {"index": index, "place": "button", "name": word(71) if here == (224, 168) else f"place {index}"}, None, None, None

    def hgss_box_menu(self, places, index, word, boxes, strip):
        """hgss_cursor on the box's menu: the box strip (the box picked), then the menu's buttons under it."""
        buttons = sorted((k for k in range(6, 16) if places[k][0] == 212 and places[k][1] <= 136),
                         key=lambda k: places[k][1])
        opts = [word(k) for k in (77, 78, 27)][:len(buttons)] + [word(76)]
        if index < 6:   # (the strip: the box picked, then the menu's buttons under it)
            name = boxes["boxes"][strip]["name"] if strip < len(boxes["boxes"]) else str(strip + 1)
            return {"index": index, "place": "menu"}, {"kind": "box", "options": [
                f"bande des boîtes (gauche / droite) : « {name} » (boîte {strip + 1})"] + opts, "cursor": 0}, None, None
        k = buttons.index(index) if index in buttons else len(opts) - 1
        name = boxes["boxes"][strip]["name"] if strip < len(boxes["boxes"]) else str(strip + 1)
        return ({"index": index, "place": "menu"},
                {"kind": "box", "options": [f"bande des boîtes : « {name} »"] + opts, "cursor": k + 1}, None, None)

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

"""Gen 3 reader, the scripts' menus: multichoice lists, the PC menus, mail and Easy Chat words, Poké Marts and
decorations, the item PC, name choices and the other ROM label lists."""
import numpy as np

from ram3_base import decode
from ram3_layouts import (ITEM_SLOT, LIST_MENU, LIST_MENU_ITEM, MAIL, MENU, RS_MART_INFO, RS_MENU, SAVE_BLOCK2_HEAD,
                          TASK)


class MenusMixin:
    # the scripts' multichoice lists: a ROM table of {list, count} (8 bytes an entry), the list {text, function};
    # found by the counts of its first lists, the same in every language (from pret's English tables)
    MULTI_SIGNS = {"emerald": [3, 1, 3, 4, 6, 3, 4, 4, 1, 1, 1, 4, 2, 6, 2, 1],
                   "firered": [2, 5, 4, 2, 2, 2, 3, 3, 3, 4, 1, 1, 1, 2, 6, 6],
                   "ruby": [3, 1, 3, 4, 6, 3, 4, 4, 1, 1, 1, 1, 2, 6, 2, 1]}

    def multi_table(self):
        if not hasattr(self, "_multi_table"):
            self._multi_table = 0
            family = "ruby" if self.lay.get("static") else "firered" if self.lay.get("badge1") == 0x820 else "emerald"
            sign = self.MULTI_SIGNS[family]
            rom = self.rom_bytes()
            u = np.frombuffer(rom[:len(rom) // 4 * 4], "<u4")
            n = len(u) - 2 * len(sign)
            ok = (u[1:n + 1] == sign[0]) & (u[:n] >= 0x08000000) & (u[:n] < 0x08000000 + len(rom))
            for k, c in enumerate(sign[1:], 1):
                ok &= u[1 + 2 * k:n + 1 + 2 * k] == c
            hits = np.flatnonzero(ok)
            if len(hits):
                self._multi_table = 0x08000000 + 4 * int(hits[0])
        return self._multi_table

    def multichoice_id(self):
        """The number of the multichoice list on screen: the script command that drew it is just before the
        script's pointer (multichoice 0x6F: left, top, id, ignoreB; multichoicedefault 0x70 and multichoicegrid
        0x71: left, top, id, ...); else the multichoice task's data[7] (Emerald, FireRed). None when not known
        (a menu built by the game's code: the PC...)."""
        for sym in ("sGlobalScriptContext", "sScriptContext1"):
            try:
                ptr = self.bus.u32(self.s(sym) + 8)
            except KeyError:
                continue
            if 0x08000000 <= ptr < 0x0A000000:
                b = self.bus.bytes(ptr - 6, 6)
                if b[1] == 0x6F:
                    return b[4]
                if b[0] in (0x70, 0x71):
                    return b[3]
        try:
            base = self.s("gTasks")
        except KeyError:
            return None
        for i in range(0 if self.lay.get("static") else 16):
            task = TASK.read(self.bus.bytes(base + TASK.size * i, TASK.size))
            if task["isActive"] and "MULTICHOICE" in self.funcs.get(task["func"] & ~1, ""):
                return task["data"][7] & 0xFFFF   # (read unsigned)
        return None

    # the PC menu's special (pret gSpecials: ScriptMenu_CreatePCMultichoice, FRLG CreatePCMenu)
    PC_SPECIAL = {"emerald": 0x109, "firered": 0x106, "ruby": 0x106}

    def script_special(self):
        """The special a waiting script called (`special n` 0x25 n, then `waitstate` 0x27: the pointer just past them);
        None when the script is elsewhere."""
        for sym in ("sGlobalScriptContext", "sScriptContext1"):
            try:
                ptr = self.bus.u32(self.s(sym) + 8)
            except KeyError:
                continue
            if 0x08000000 <= ptr < 0x0A000000:
                b = self.bus.bytes(ptr - 4, 4)
                if b[0] == 0x25 and b[3] == 0x27:
                    return b[1] | b[2] << 8
        return None

    def pc_strings(self):
        """The PC menu's ROM strings (offsets): someone's PC, Lanette's / Bill's PC, the player's PC (with the {PLAYER}
        placeholder FD 01), hall of fame, log off, then FRLG's Prof. Oak's PC; and the flag that shows the second one
        (the word before a pointer to it in the menu function's literal pool). ([], None) when not found."""
        if hasattr(self, "_pc_strings"):
            return self._pc_strings
        self._pc_strings, rom = ([], None), self.rom_bytes()
        i = rom.find(b"\xfd\x01")
        while i >= 0:
            s = rom.rfind(b"\xff", max(0, i - 16), i) + 1
            e = rom.find(b"\xff", i, i + 16)
            p1 = rom.rfind(b"\xff", max(0, s - 18), s - 1) + 1 if s > 0 else 0
            p0 = rom.rfind(b"\xff", max(0, p1 - 18), p1 - 1) + 1 if p1 > 0 else 0
            if s > 0 and e > 0 and p0 > 0 and all(b"\xca\xbd" in rom[a:b] for a, b in ((s, e), (p1, s), (p0, p1))):
                offs, o = [p0, p1, s], e + 1
                for _ in range(3):
                    offs.append(o)
                    o = rom.index(b"\xff", o) + 1
                self._pc_strings = (offs, self._pc_flag(rom, p1))
                break
            i = rom.find(b"\xfd\x01", i + 2)
        return self._pc_strings

    @staticmethod
    def _pc_flag(rom, p1):
        """pc_strings' flag: the word (0x800..0x8FF) just before an aligned pointer to the string at file offset p1 (the
        menu function's literal pool); None when there is none."""
        word = (0x08000000 + p1).to_bytes(4, "little")
        k = rom.find(word)
        while k >= 0:
            if k % 4 == 0 and 0x800 <= int.from_bytes(rom[k - 4:k], "little") < 0x900:
                return int.from_bytes(rom[k - 4:k], "little")
            k = rom.find(word, k + 1)
        return None

    PLAYER_PC_SPECIALS = {"emerald": (0xFC, 0xFD), "firered": (0xF9, 0xFA), "ruby": (0xF9, 0xFA)}

    def player_pc_tables(self):
        """ROM: the player PC's top menu and item storage menu, lists of (text address, function address); ([], [])
        when not found."""
        if not hasattr(self, "_player_pc"):
            self._player_pc, rom = ([], []), self.rom_bytes()
            frlg = self.lay.get("badge1") == 0x820
            pat, n = (bytes([0, 1, 2, 0, 1, 2, 0, 0]), 3) if frlg else (bytes([0, 1, 2, 3, 0, 1, 3, 0]), 4)
            i = rom.find(pat)
            while i >= 0 and i % 4:
                i = rom.find(pat, i + 1)

            def table(o):
                out = []
                for k in range(n):
                    t, f = (int.from_bytes(rom[o + 8 * k + j:o + 8 * k + j + 4], "little") for j in (0, 4))
                    if not (0x08000000 <= t < 0x08000000 + len(rom) and f & 1 and 0x08000000 <= f < 0x08000000 + len(rom)):
                        return []
                    out.append((t, f & ~1))
                return out
            if i >= 8 * n:
                top, storage = table(i - 8 * n), table(i + 8)
                if top and storage:
                    self._player_pc = (top, storage)
        return self._player_pc

    def mail_options(self):
        """ROM: the PC mailbox's mail submenu (read, move to bag, give, cancel) as (text, function) x 4: the table after
        the item storage menu's and the new game's PC items ({POTION, 1}, {NONE, 0}: 0D 00 01 00 00 00 00 00), the same
        in the 8 ROMs; [] when not found."""
        if hasattr(self, "_mail_options"):
            return self._mail_options
        self._mail_options, rom = [], self.rom_bytes()
        storage = self.player_pc_tables()[1]
        if storage:
            t, f = storage[0]
            o = rom.find(t.to_bytes(4, "little") + (f | 1).to_bytes(4, "little"))
            k = rom.find(bytes([0x0D, 0, 1, 0, 0, 0, 0, 0]), o, o + 8 * len(storage) + 0x40) if o >= 0 else -1
            out = []
            for j in range(4 if k >= 0 else 0):
                t, f = (int.from_bytes(rom[k + 8 + 8 * j + i:k + 12 + 8 * j + i], "little") for i in (0, 4))
                if not (self.rom_text(t) and f & 1 and 0x08000000 <= f < 0x08000000 + len(rom)):
                    out = []
                    break
                out.append((t, f & ~1))
            self._mail_options = out
        return self._mail_options

    MAIL_OFFSETS = {"emerald": 0x2BE0, "firered": 0x2CD0, "ruby": 0x2B4C}   # (SaveBlock1 mail[16], struct Mail)

    def easy_chat_groups(self):
        """ROM: the easy chat word groups, found by their content (the 22 groups and their word ids are the same in every
        game and language): Emerald / FRLG a table of 22 {words, u16 numWords, u16 numEnabled}, group 0 the 202 species
        (a u16 list), a word group's words {text, alphabetical order, enabled} 12 bytes each; Ruby / Sapphire 22 pointers
        to the groups' data laid back to back (202 species u16, ..., Move1 153 u16, Move2 194 u16), a word group's words
        strings one after another. ("struct" | "strings", table address); (None, 0) when not found."""
        if hasattr(self, "_easy_chat"):
            return self._easy_chat
        self._easy_chat, rom = (None, 0), self.rom_bytes()
        u = np.frombuffer(rom[:len(rom) // 4 * 4], "<u4").astype(np.int64)
        inrom = (u >= 0x08000000) & (u < 0x08000000 + len(rom))
        if self.lay.get("static"):
            d = np.diff(u)
            for c in np.flatnonzero(inrom[:-22] & (d[:-21] == 0x194)).tolist():
                if inrom[c:c + 22].all() and u[c + 19] - u[c + 18] == 0x132 and u[c + 20] - u[c + 19] == 0x184:
                    self._easy_chat = ("strings", 0x08000000 + 4 * c)
                    break
        else:
            lo, hi = u & 0xFFFF, u >> 16
            for c in np.flatnonzero(inrom[:-1] & (lo[1:] == 202) & (hi[1:] <= 202)).tolist():
                k, w = np.arange(22) * 2 + c, (int(u[c + 2]) - 0x08000000) // 4   # (w: group 1's first word)
                if k[-1] + 1 < len(u) and inrom[k].all() and ((lo[k + 1] > 0) & (lo[k + 1] <= 600)
                                                                & (hi[k + 1] <= lo[k + 1])).all() and inrom[w]:
                    self._easy_chat = ("struct", 0x08000000 + 4 * c)
                    break
        return self._easy_chat

    def easy_chat_word(self, w):
        """An easy chat word (group << 9 | index) as the game prints it: species (groups 0 and 21) and moves (18, 19) by
        their names, the other groups from the ROM's word lists; "???" when it is no word of its group (the game's own
        check: the index in the group's list, or below its count); "" for the empty word 0xFFFF."""
        if w == 0xFFFF:
            return ""
        kind, t = self.easy_chat_groups()
        group, index, rom = w >> 9, w & 0x1FF, self.rom_bytes()
        if not t or group >= 22:
            return "???"

        def u32(a):
            return int.from_bytes(rom[a - 0x08000000:a - 0x08000000 + 4], "little")
        if kind == "struct":
            p, n = u32(t + 8 * group), u32(t + 8 * group + 4) & 0xFFFF
        else:
            p = u32(t + 4 * group)
            n = ((u32(t + 4 * group + 4) if group < 21 else t) - p) // 2
        if not 0x08000000 <= p < 0x08000000 + len(rom):
            return "???"
        o = p - 0x08000000
        if group in (0, 18, 19, 21):
            if index not in np.frombuffer(rom[o:o + 2 * n], "<u2").tolist():
                return "???"
            table = self.species if group in (0, 21) else self.moves
            return self.local(table[index]) if index < len(table) else "???"
        if kind == "struct":
            return self.rom_text(u32(p + 12 * index)) or "???" if index < n else "???"
        end = u32(t + 4 * group + 4) - 0x08000000 if group < 21 else t - 0x08000000
        for _ in range(index):
            o = rom.find(b"\xff", o, end) + 1
            if not 0 < o < end:
                return "???"
        e = rom.find(b"\xff", o, end)
        return decode(rom[o:e + 1]) if e >= 0 else "???"

    def mail_message(self, mail, words=9):
        """A mail's message (struct Mail: 9 easy chat words), its first `words` words, the empty ones left out."""
        out = [self.easy_chat_word(w) for w in MAIL.read(self.bus.bytes(mail, MAIL.size))["words"]]
        out = [w for w in out if w]
        return " ".join(out[:words]) + ("…" if len(out) > words else "")

    def mail_screen(self):
        """The mail on the read screen (its address), None elsewhere. The screen's struct (Emerald *sMailRead, FRLG
        *sMailViewResources, Ruby / Sapphire at gSharedMem) holds its exit callback, its own callback and the mail's
        pointer one after another (Emerald +0x20C, FRLG +0xDC, Ruby / Sapphire +0xEC); gMain.callback2 is then a function
        of the mail code just before that callback (0x4C-0x5C before it)."""
        try:
            if self.lay.get("static"):
                base, off = 0x02000000, 0xEC
            else:
                frlg = self.lay.get("badge1") == 0x820
                base, off = self.bus.u32(self.s("sMailViewResources" if frlg else "sMailRead")), 0xDC if frlg else 0x20C
        except KeyError:
            return None
        if not 0x02000000 <= base < 0x0203C000:
            return None
        cb, mail = self.bus.u32(base + off + 4) & ~1, self.bus.u32(base + off + 8)
        if not (0 < cb - self.callback2() <= 0x100 and 0x02000000 <= mail < 0x0203FFDC):
            return None
        return mail

    def mail_read(self):
        """The read screen's menu label: `mail_read (LETTRE ORANJ de Claude : « MERCI BIEN! ... » ; A ou B : fermer)`."""
        mail = self.mail_screen()
        if mail is None:
            return None
        m = MAIL.read(self.bus.bytes(mail, MAIL.size))
        item, writer = m["itemId"], decode(m["playerName"]) or "?"
        kind = self.local(self.items[item]) if 0 < item < len(self.items) else "lettre"
        return f"mail_read ({kind} de {writer} : « {self.mail_message(mail) or '(vide)'} » ; press \"b\" : fermer)"

    def mailbox_list(self):
        """The PC mailbox's mail list (Emerald / FRLG: a ListMenu, its struct in a task's data: items, totalItems,
        scrollOffset, selectedRow; the mails' entries {one empty ROM name, i}, then {cancel, -2}):
        `pc_mailbox (cursor 1/2 = Claude (LETTRE ORANGE) ; ... / RETOUR)`, each mail by its writer (what the list
        prints: SaveBlock1 mail[6 + i].playerName, the list is compacted) and its item; None when not that list (the
        item lists name their entries in RAM). Ruby / Sapphire: gMenu's box at column 20 with one entry more than the
        mails, the item storage task not running (its list's box is at column 15)."""
        family = "ruby" if self.lay.get("static") else "firered" if self.lay.get("badge1") == 0x820 else "emerald"
        rom_end, base = 0x08000000 + len(self.rom_bytes()), self.s("gTasks")
        mails = self.sb1() + self.MAIL_OFFSETS[family] + MAIL.size * 6

        def label(j):
            a = mails + MAIL.size * j
            m = MAIL.read(self.bus.bytes(a, MAIL.size))
            item, writer = m["itemId"], decode(m["playerName"]) or "?"
            words = self.mail_message(a, 3)   # (the message's first words)
            words = f" « {words} »" if words else ""
            return f"{writer} ({self.local(self.items[item])}){words}" if 0 < item < len(self.items) else writer + words
        if family == "ruby":
            mc, count = self.menu_cursor(), sum(1 for j in range(10)
                                                if self.bus.u16(mails + MAIL.size * j + MAIL.offset("itemId")))
            left = self.bus.u8(self.s("gMenu") + RS_MENU.offset("left"))
            if not count or not mc or mc[1] != count + 1 or left != 20 \
                    or "ITEMSTORAGE" in " ".join(self.active_tasks()):
                return None
            labels = [label(j) for j in range(count)] + [self.rom_text(self.mail_options()[-1][0]) or "?"
                                                         if self.mail_options() else "?"]
            return f"pc_mailbox (cursor {mc[0] + 1}/{mc[1]} = {labels[mc[0]]} ; {' / '.join(labels)})"
        for i in range(16):
            t = base + TASK.size * i
            if not self.bus.u8(t + TASK.offset("isActive")):
                continue
            lm = LIST_MENU.read(self.bus.bytes(t + TASK.offset("data"), LIST_MENU.size))
            items, n = lm["items"], lm["totalItems"]
            if not (0x02000000 <= items < 0x02040000 and 2 <= n <= 11):
                continue
            raw = self.bus.bytes(items, LIST_MENU_ITEM.size * n)
            entries = [(e["name"], e["id"]) for e in LIST_MENU_ITEM.read_array(raw, n)]
            empty = entries[0][0]
            if entries[-1][1] != -2 or any(p != empty or ident != j for j, (p, ident) in enumerate(entries[:-1])) \
                    or not 0x08000000 <= empty < rom_end or self.bus.u8(empty) != 0xFF:
                continue
            labels = [label(j) for j in range(n - 1)] + [self.rom_text(entries[-1][0]) or "?"]
            k = lm["scrollOffset"] + lm["selectedRow"]
            if k < n:
                return f"pc_mailbox (cursor {k + 1}/{n} = {labels[k]} ; {' / '.join(labels)})"
            return f"pc_mailbox ({' / '.join(labels)})"
        return None

    # Poké Marts: the script waits just after `pokemart` (0x86) and its goods list's address while the shop is open; the
    # shop's tasks: its menu (BUY / SELL / QUIT), the goods list, the quantity box (Ruby / Sapphire, then E / FRLG)
    SHOP_TASKS = {True: ("TASK_DOBUYSELLMENU", "SHOP_DOCURSORACTION", "SHOP_PRINTPRICE"),
                  False: ("TASK_SHOPMENU", "TASK_BUYMENU", "TASK_BUYHOWMANYDIALOGUEHANDLEINPUT")}

    def mart_goods(self):
        """The open Poké Mart's goods (the script's list: u16 item ids up to 0, ROM), the list's address and whether it is
        a decoration shop (`pokemartdecoration` 0x87 / 0x88: decoration ids); None when no Mart is open."""
        for sym in ("sGlobalScriptContext", "sScriptContext1"):
            try:
                ptr = self.bus.u32(self.s(sym) + 8)
            except KeyError:
                continue
            if not 0x08000005 <= ptr < 0x0A000000:
                return None
            b = self.bus.bytes(ptr - 5, 5)
            at, rom = int.from_bytes(b[1:5], "little"), self.rom_bytes()
            if b[0] not in (0x86, 0x87, 0x88) or not 0 <= at - 0x08000000 < len(rom) - 128:
                return None
            ids = np.frombuffer(rom[at - 0x08000000:at - 0x08000000 + 128], "<u2").tolist()
            return (ids[:ids.index(0)], at, b[0] != 0x86) if 0 in ids[1:] else None
        return None

    def decorations(self):
        """ROM gDecorations (Ruby / Sapphire, Emerald): 32 bytes an entry {id, name[16], permission, shape, category,
        u16 price +20, description +24, tiles +28}, entry k has the id k: found by those ids; 0 when none (FRLG)."""
        if hasattr(self, "_decorations"):
            return self._decorations
        self._decorations, rom = 0, self.rom_bytes()
        b = np.frombuffer(rom, np.uint8)
        n = len(rom) - 32 * 121
        if n > 0:
            cand = np.flatnonzero((b[:n:4] == 0) & (b[32:n + 32:4] == 1) & (b[64:n + 64:4] == 2) & (b[96:n + 96:4] == 3))
            for c in (4 * cand).tolist():
                if all(rom[c + 32 * k] == k and rom[c + 32 * k + 27] == 0x08 for k in range(1, 120)):
                    self._decorations = 0x08000000 + c
                    break
        return self._decorations

    def decoration(self, k):
        """(name, price) of the decoration k; None when not known."""
        table, rom = self.decorations(), self.rom_bytes()
        if not table or not 0 < k < 121:
            return None
        o = table - 0x08000000 + 32 * k
        return decode(rom[o + 1:o + 17].split(b"\xff")[0] + b"\xff"), int.from_bytes(rom[o + 20:o + 22], "little")

    def shop_labels(self, count):
        """The shop menu's entries: a ROM {text, function} table BUY / SELL / QUIT (ACHETER / VENDRE in French); BUY /
        QUIT (2 entries, Emerald's decoration shops) is the table after it; [] when not found."""
        if not hasattr(self, "_shop_table"):
            self._shop_table = self.menu_actions("BUY", "SELL") or self.menu_actions("ACHETER", "VENDRE")
        t, rom = self._shop_table, self.rom_bytes()
        if not t or count not in (2, 3):
            return []
        # (Ruby / Sapphire's decoration shops: BUY and QUIT of the same table, its order list {0, 2} follows it)
        static = bool(self.lay.get("static"))
        o = t - 0x08000000 + (0x18 if count == 2 and not static else 0)
        picks = (0, 2) if count == 2 and static else range(count)
        out = [self.rom_text(int.from_bytes(rom[o + 8 * j:o + 8 * j + 4], "little")) for j in picks]
        first = self.rom_text(int.from_bytes(rom[t - 0x08000000:t - 0x08000000 + 4], "little"))
        return out if all(out) and out[0] == first else []

    def mart_menu(self, mc):
        """The open Poké Mart's screens: `shop (cursor 1/3 = BUY ; BUY / SELL / QUIT)`, `shop_buy (cursor 1/5 = POTION
        $300 ; ... / CANCEL)` (Ruby / Sapphire: gMartInfo {itemList, itemCount, cursor, choicesAbove}; Emerald / FRLG: a
        ListMenu {items, totalItems, scrollOffset, selectedRow} in a task's data, its entries {name, item id} then
        {cancel, -2}), `shop_quantity (x2 POTION = $600 ; ...)` (the quantity box's
        task: data[1] the number, E / FRLG data[5] the item); the purchase's yes / no; None when no Mart is open."""
        mart = self.mart_goods()
        if not mart:
            return None
        goods, at, decor = mart
        static, base, tasks = bool(self.lay.get("static")), self.s("gTasks"), {}
        for i in range(16):
            task = TASK.read(self.bus.bytes(base + TASK.size * i, TASK.size))
            if task["isActive"]:
                tasks.setdefault(self.funcs.get(task["func"] & ~1, ""), task)
        menu_task, list_task, count_task = (tasks.get(n) for n in self.SHOP_TASKS[static])

        def item(k):
            return self.items[k] if 0 < k < len(self.items) else {}

        def label(k):
            if decor:   # (a decoration: its name and price from the ROM's table)
                d = self.decoration(k)
                return f"{d[0]} ${d[1]}" if d else "?"
            return f"{self.local(item(k))} ${item(k).get('price', 0)}"
        info = None
        if static:
            try:
                info = self.s("gMartInfo")
            except KeyError:
                info = None
            info = RS_MART_INFO.read(self.bus.bytes(info, RS_MART_INFO.size)) if info is not None else None
            if info is not None and info["itemList"] != at:
                info = None
        if menu_task:   # (no cursor yet the frame its task starts: still a menu, A must not be pressed for a text)
            labels = self.shop_labels(mc[1] if mc else 3)
            if mc and labels:
                return f"shop (cursor {mc[0] + 1}/{mc[1]} = {labels[mc[0]]} ; {' / '.join(labels)})"
            return f"shop (cursor {mc[0] + 1}/{mc[1]})" if mc else f"shop ({' / '.join(labels)})"
        if count_task:
            n = count_task["data"][1] & 0xFFFF   # (data words read unsigned)
            if static:
                k = info["cursor"] + info["choicesAbove"] if info is not None else 99
                k = goods[k] if k < len(goods) else 0
            else:
                k = count_task["data"][5] & 0xFFFF
            price = f" = ${n * item(k).get('price', 0)}" if item(k) else ""
            return (f"shop_quantity (x{n} {self.local(item(k)) if item(k) else '?'}{price} ; up / down : ±1, "
                    f"right / left : ±10, press \"a\" : valider, \"b\" : annuler)")
        if list_task:
            labels, k = [label(g) for g in goods], None
            if static and info is not None:
                k = info["cursor"] + info["choicesAbove"]
                cancel = self.rom_text(self.mail_options()[-1][0]) if self.mail_options() else None
                labels.append(cancel or "CANCEL")
            elif not static and (found := self._mart_list_cursor(base, goods)):
                k, cancel = found
                labels.append(cancel or "CANCEL")   # (Emerald copies it into a RAM buffer)
            if k is not None and k < len(labels):
                return f"shop_buy (cursor {k + 1}/{len(labels)} = {labels[k]} ; {' / '.join(labels)})"
            return f"shop_buy ({' / '.join(labels)})"
        sell = self.task_named(("TASK_CHOOSEHOWMANYTOSELL", "TASK_SELECTQUANTITYTOSELL"))
        if sell:   # (Emerald / FRLG, the bag's sell quantity box: task data[8] the number; Ruby / Sapphire: rs_bag)
            n, k = self.bus.u16(sell[1] + TASK.offset("data") + 2 * 8), self.bus.u16(self.s("gSpecialVar_ItemId"))
            return (f"shop_sell_quantity (x{n} {self.local(item(k)) if item(k) else '?'} = "
                    f"${n * (item(k).get('price', 0) // 2)} ; up / down : ±1, right / left : ±10, press \"a\" : valider, "
                    f"\"b\" : annuler)")
        if mc and mc[1] == 2 and self.yes_no_labels():   # (the purchase's "OK?": Emerald / FRLG's task has no name)
            names = self.yes_no_labels()
            return f"yes_no (cursor {mc[0] + 1}/2 = {names[mc[0]]} ; {' / '.join(names)})"
        if any(k in name for name in tasks for k in ("BAGMENU", "CHOOSEMON", "YESNO", "MULTICHOICE")):
            return None   # (selling: the bag)
        return ""   # (a message between two of them: the shop menu's stale cursor is no menu)

    def _mart_list_cursor(self, base, goods):
        """mart_menu, Emerald / FRLG: the goods list's ListMenu in a task's data (its entries the goods' ids, then
        -2): (cursor, the cancel entry's text); None when not found."""
        for i in range(16):
            t = base + TASK.size * i
            lm = LIST_MENU.read(self.bus.bytes(t + TASK.offset("data"), LIST_MENU.size))
            items, n = lm["items"], lm["totalItems"]
            if not (self.bus.u8(t + TASK.offset("isActive")) and 0x02000000 <= items < 0x02040000
                    and n == len(goods) + 1):
                continue
            raw = self.bus.bytes(items, LIST_MENU_ITEM.size * n)
            entries = LIST_MENU_ITEM.read_array(raw, n)
            if [e["id"] for e in entries] == goods + [-2]:
                k, p = lm["scrollOffset"] + lm["selectedRow"], entries[n - 1]["name"]
                return k, (self.rom_text(p) if p >= 0x08000000 else decode(self.bus.bytes(p, 24)))
        return None

    def shop_message(self):
        """A Poké Mart message waits for A on the goods screen ("Here you go! Thank you!", "You don't have enough
        money."): the shop's task waits for the button (no printer waits)."""
        tasks = self.active_tasks()
        return any(n in tasks for n in ("TASK_RETURNTOITEMLISTAFTERITEMPURCHASE", "BUYMENURETURNTOITEMLIST",
                                        "SHOP_DOPREMIERBALLCHECK", "TASK_RETURNTOBUYMENU"))

    def player_pc_menu(self, mc):
        """The player's PC is open (the script waits after its special): `pc_player (cursor .. = X ; ...)` (top
        menu), `pc_items (...)` (item storage menu, or the item list), None when not in the PC."""
        family = "ruby" if self.lay.get("static") else "firered" if self.lay.get("badge1") == 0x820 else "emerald"
        if self.script_special() not in self.PLAYER_PC_SPECIALS[family]:
            return None
        items = self.pc_item_list(mc)   # (the item list, its quantity box, FRLG's item submenu)
        if items:
            return items
        if not mc:   # (its message being printed: "X allume le PC.")
            if self.mailbox_list():
                return self.mailbox_list()
            return None if self.text_waiting() or self.text_printing() else "pc_items"
        cursor = f"cursor {mc[0] + 1}/{mc[1]}"
        top, storage = self.player_pc_tables()
        if not top:
            return f"pc_player ({cursor})"
        tf, sf = [f for _, f in top], [f for _, f in storage]
        mail = self.mail_options()   # (a mail's submenu: its input task is the code just before its functions)
        mf = [f for _, f in mail]
        kind, base = None, self.s("gTasks")
        for i in range(16):
            task = TASK.read(self.bus.bytes(base + TASK.size * i, TASK.size))
            f, active = task["func"] & ~1, task["isActive"]
            if not active:
                continue
            kind = ("top" if min(tf) - 0x400 <= f < min(tf) else "storage" if max(tf) < f < min(sf)
                    else "mail" if mf and min(mf) - 0x100 <= f < min(mf) else kind)
        if kind == "top":
            n = len(top)
            order = list(range(n)) if mc[1] == n else [0, 1, 3] if (n, mc[1]) == (4, 3) else None
            if order:
                names = [self.rom_text(top[k][0]) or "?" for k in order]
                return f"pc_player ({cursor} = {names[mc[0]]} ; {' / '.join(names)})"
            return f"pc_player ({cursor})"
        if kind == "mail" and mc[1] == len(mail):
            names = [self.rom_text(t) or "?" for t, _ in mail]
            return f"pc_mail ({cursor} = {names[mc[0]]} ; {' / '.join(names)})"
        if kind == "storage" and mc[1] == len(storage):
            names = [self.rom_text(t) or "?" for t, _ in storage]
            return f"pc_items ({cursor} = {names[mc[0]]} ; {' / '.join(names)})"
        if not kind and self.mailbox_list():   # (the mail list; a mail's submenu is shown over it: kind "mail")
            return self.mailbox_list()
        return f"pc_items ({cursor})" if kind == "storage" else "pc_items"

    def frlg_item_pc_submenu(self):
        """FRLG: the item PC's submenu (WITHDRAW / GIVE / CANCEL) as ROM text addresses: sItemPcSubmenuOptions, three
        {text, function} whose functions follow Task_ItemPcMain within 0x1000 bytes; [] when not found."""
        if hasattr(self, "_item_pc_submenu"):
            return self._item_pc_submenu
        self._item_pc_submenu, rom = [], self.rom_bytes()
        mains = [a for a, n in self.funcs.items() if n == "TASK_ITEMPCMAIN"]
        u = np.frombuffer(rom[:len(rom) // 4 * 4], "<u4").astype(np.int64)
        n = len(u) - 8
        for a in mains:
            def near(k):
                return ((u[k:k + n] & ~1) > a) & ((u[k:k + n] & ~1) < a + 0x1000) & (u[k:k + n] & 1 == 1)
            cand = near(1) & near(3) & near(5) & (u[1:1 + n] < u[3:3 + n]) & (u[3:3 + n] < u[5:5 + n])
            for c in np.flatnonzero(cand).tolist():
                texts = [int(u[c + 2 * k]) for k in range(3)]
                if all(self.rom_text(t) for t in texts):
                    self._item_pc_submenu = texts
                    break
            if self._item_pc_submenu:
                break
        return self._item_pc_submenu

    def pc_item_list(self, mc):
        """The player PC's item list (withdraw / toss), its quantity box and FRLG's item submenu, None when not shown.
        The items: SaveBlock1's pcItems {id u16, quantity u16} (Emerald / R/S +0x498, FRLG +0x298). Emerald: a ListMenu
        (ids = slots, then CANCEL -2) and the storage task with data[1] the items, [2] the quantity, [3] 1 = toss, [5] the
        ListMenu's task; its function the list's input, ...QUANTITYROLLING, or the SELECT move (sItemStorageMenu ->
        toSwapPos +0x666 set). FRLG (its own screen): Task_ItemPcMain's ListMenu (data[0] its task; withdraw only, toss is
        not there), the submenu over it (sItemPcSubmenuOptions, cursor sMenu), Task_ItemPcHandleWithdrawMultiple (data[8]
        the quantity), the move mode (sStateDataPtr -> moveModeOrigPos +4 set). Ruby / Sapphire: ItemStorage_ProcessInput's
        task, data[0] the cursor on the page, [1] the rows above it, [2] the items, [3] the quantity, [6] 0 withdraw / 2
        toss; ...HANDLEQUANTITYROLLING."""
        frlg, rs = self.lay.get("badge1") == 0x820, bool(self.lay.get("static"))
        base, tasks = self.s("gTasks"), []
        for i in range(16):
            task = TASK.read(self.bus.bytes(base + TASK.size * i, TASK.size))
            if task["isActive"]:
                tasks.append((i, self.funcs.get(task["func"] & ~1, ""), task["data"]))
        raw = self.bus.bytes(self.sb1() + (0x298 if frlg else 0x498), ITEM_SLOT.size * (30 if frlg else 50))
        stored = [(s["itemId"], s["quantity"]) for s in ITEM_SLOT.read_array(raw, len(raw) // ITEM_SLOT.size)]
        _, storage = self.player_pc_tables()
        names = [self.rom_text(t) or "?" for t, _ in storage]
        mode, task, rows, k, swap, qty = "", None, [], 0, None, None
        if rs:
            task = next((t for t in tasks if t[1] in ("ITEMSTORAGE_PROCESSINPUT", "ITEMSTORAGE_HANDLEQUANTITYROLLING")
                         and 0 < t[2][2] <= 50 and 0 <= t[2][0] + t[2][1] <= t[2][2]), None)
            if not task:
                return None
            d = task[2]
            tables = self.rs_tables()
            cancel = self.rs_entry(tables["party"], 3) if tables["party"] else "CANCEL"
            rows = [self.bag_row(i, q) for i, q in stored[:d[2]]] + [cancel]
            k, toss = d[0] + d[1], d[6] == 2
            mode = names[2 if toss else 0] if len(names) > 2 else ""
            qty = d[3] if "QUANTITY" in task[1] else None
        else:
            lists = {lm["task"]: lm for lm in self.list_menus()}
            if not lists:
                return None
            if frlg:
                task = next((t for t in tasks if t[2][0] in lists and t[1] != "LISTMENUDUMMYTASK"
                             and self.callback2() != self.s("CB2_OVERWORLD") & ~1), None)
            else:
                task = next((t for t in tasks if t[2][5] in lists and t[2][1] == sum(1 for _, v in lists[t[2][5]]["rows"]
                                                                                      if v >= 0)), None)
            if not task:
                return None
            lm = lists[task[2][0] if frlg else task[2][5]]
            if any(v >= len(stored) or v >= 0 and text != self.bag_row(stored[v][0], 0, True).split(" (")[0]
                   for text, v in lm["rows"]):   # (another ListMenu: the bag's, the mailbox's)
                return None
            rows = [self.bag_row(*stored[v]) if v >= 0 else text for text, v in lm["rows"]]
            k = lm["top"] + lm["row"]
            toss = not frlg and task[2][3] == 1
            mode = names[2 if toss else 0] if len(names) > 2 else ""
            if "QUANTITY" in task[1] or "WITHDRAWMULTIPLE" in task[1]:
                qty = task[2][8] if frlg else task[2][2]
            if frlg:
                p = self.bus.u32(self.s("sStateDataPtr"))
                swap = self.bus.u8(p + 4) if 0x02000000 <= p < 0x02040000 else 0xFF
            else:
                p = self.bus.u32(self.s("sItemStorageMenu"))
                swap = self.bus.u8(p + 0x666) if 0x02000000 <= p < 0x02040000 else 0xFF
            if frlg and qty is None and mc and mc[1] == 3 and "TASK_ITEMPCMAIN" not in task[1]:
                labels = [self.rom_text(t) or "?" for t in self.frlg_item_pc_submenu()]
                here = rows[k] if k < len(rows) else "?"
                if len(labels) == 3:
                    return f"pc_item_action ({here} : cursor {mc[0] + 1}/3 = {labels[mc[0]]} ; {' / '.join(labels)})"
                return f"pc_item_action ({here} : cursor {mc[0] + 1}/3)"
        if not rows or k >= len(rows):
            return None
        if qty is not None:
            item, have = stored[k] if k < len(stored) else (0, 0)
            name = self.bag_row(item, have, True)
            verb = "jeter" if toss else "retirer"
            return (f"pc_quantity (x{qty} {name} à {verb} ({have} au PC) ; up / down : ±1, right / left : ±10, "
                    f"press \"a\" : valider, \"b\" : annuler)")
        if not frlg and not rs and task[1] not in ("ITEMSTORAGE_PROCESSINPUT", "ITEMSTORAGEMENUPROCESSINPUT") and (
                swap is None or swap >= len(rows) - 1):   # (Emerald: "ANTIDOTE: jeté 1." drawn at once, waiting for A)
            return f"pc_items ({mode} : un message attend (sur l'image), press \"a\")"
        moving = ""
        if swap is not None and swap < len(rows) - 1:
            moving = (f" (déplacement de {rows[swap].rsplit(' x', 1)[0]} : choisis la place, \"select\" ou \"a\" : "
                      f"poser, \"b\" : annuler)")
        title = f"{mode}{moving} : " if mode or moving else ""
        return f"pc_items ({title}cursor {k + 1}/{len(rows)} = {rows[k]} ; {' / '.join(rows)})"

    def pc_labels(self, count):
        """The Pokémon Center PC menu's entries, top first ([] when not known): Emerald / Ruby: someone's (or Lanette's)
        PC, the player's PC, hall of fame (4 entries: game clear), log off; FRLG: someone's (or Bill's) PC, the player's
        PC, Prof. Oak's PC (4: Pokédex), hall of fame (5: game clear), log off."""
        offs, flag = self.pc_strings()
        if not offs:
            return []
        rom, frlg = self.rom_bytes(), self.lay.get("badge1") == 0x820
        text = [self.rom_text(0x08000000 + o) or "?" for o in offs]
        shown = flag is not None and self.bus.u8(self.sb1() + self.lay["flags"] + (flag >> 3)) >> (flag & 7) & 1
        first = text[1] if shown else text[0]
        raw = rom[offs[2]:rom.index(b"\xff", offs[2])]
        player = decode(self.bus.bytes(self.sb2(), 8)).join(decode(p) for p in raw.split(b"\xfd\x01"))
        middle = {3: [], 4: [text[5]] if frlg else [text[3]], 5: [text[5], text[3]] if frlg else []}.get(count)
        if middle is None or (count == 5 and not frlg):
            return []
        return [first, player] + middle + [text[4]]

    def name_choices(self):
        """FireRed / LeafGreen intro: ("new name" text, male names, female names, rival names) from the ROM: a literal
        pool [new name, gSaveBlock2Ptr, female table, male table] (PrintNameChoiceOptions), the two tables of 19 name
        pointers 0x4C apart, the rival's 4 right after them; None when not found."""
        if not hasattr(self, "_name_choices"):
            self._name_choices, rom = None, self.rom_bytes()
            n = len(rom) - len(rom) % 4
            arr = np.frombuffer(rom[:n], dtype="<u4").astype(np.int64)

            def names(t, k):
                o = t - 0x08000000
                if o % 4 or not 0 <= o < n - 4 * k:
                    return None
                out = [self.rom_text(int.from_bytes(rom[o + 4 * i:o + 4 * i + 4], "little")) for i in range(k)]
                return out if all(out) and all(len(s) <= 10 and "\n" not in s for s in out) else None
            inside = (arr >= 0x08000000) & (arr < 0x08000000 + n)
            for k in np.nonzero((np.abs(arr[:-1] - arr[1:]) == 0x4C) & inside[:-1] & inside[1:])[0]:
                lo, hi = sorted((int(arr[k]), int(arr[k + 1])))
                new = self.rom_text(int(arr[k - 2])) if k >= 2 and inside[k - 2] else None
                male, female, rival = names(lo, 4), names(hi, 4), names(hi + 0x4C, 4)
                if new and len(new) <= 12 and male and female and rival and names(lo, 19) and names(hi, 19):
                    self._name_choices = (new, male, female, rival)
                    break
        return self._name_choices

    def intro_labels(self, count):
        """FireRed / LeafGreen, Prof. Oak's intro boxes (oak_speech tasks, no script menu), top first; [] when not
        known. The name's yes / no is CreateYesNoMenu's box (sMenu top 2, option height 14); the rival's names: "new
        name" and 4 names (`name_choices`); boy / girl: the code before the input task loads the box's labels just
        before that task's own pointer (literal pool [..., gText_Boy, gText_Girl, Task_OakSpeech_HandleGenderInput])."""
        m = MENU.read(self.bus.bytes(self.s("sMenu"), MENU.size))
        if count == 2 and m["top"] == 2 and m["optionHeight"] == 14 and self.yes_no_labels():
            return self.yes_no_labels()
        if count == 5 and self.name_choices():
            new, male, female, rival = self.name_choices()
            sb2 = SAVE_BLOCK2_HEAD.read(self.bus.bytes(self.sb2(), SAVE_BLOCK2_HEAD.size))
            named = sb2["playerName"][0] not in (0, 0xFF)
            return [new] + (rival if named else female if sb2["playerGender"] else male)
        rom, base = self.rom_bytes(), self.s("gTasks")
        for i in range(16):
            task = TASK.read(self.bus.bytes(base + TASK.size * i, TASK.size))
            f = task["func"] & ~1
            if not task["isActive"] or not 0x08000100 <= f < 0x08000000 + len(rom):
                continue
            o = f - 0x08000000
            k = rom.rfind((f | 1).to_bytes(4, "little"), o - 0x100, o)
            if k < 4 * count or k % 4:
                continue
            out = [self.rom_text(int.from_bytes(rom[k - 4 * j:k - 4 * j + 4], "little")) for j in range(count, 0, -1)]
            if all(s and 2 <= len(s) <= 12 and "\n" not in s and s[0].isalnum() for s in out):
                return out
        return []

    def storage_menu_labels(self, count):
        """The Pokémon Storage System's main menu (withdraw, deposit, move, [move items,] see ya), top first: a
        {text, description} table its task's literal pool points to; [] when not found."""
        rom, base = self.rom_bytes(), self.s("gTasks")
        for i in range(16):
            task = TASK.read(self.bus.bytes(base + TASK.size * i, TASK.size))
            f = task["func"] & ~1
            name = self.funcs.get(f, "")
            if not task["isActive"] or not ("PCMAINMENU" in name or "POKEMONSTORAGESYSTEM" in name):
                continue
            o = (f & ~3) - 0x08000000
            for k in range(max(o, 0), min(o + 0x800, len(rom) - 4), 4):
                p = int.from_bytes(rom[k:k + 4], "little") - 0x08000000
                if p % 4 or not 0 <= p < len(rom) - 8 * count:
                    continue
                words = [[int.from_bytes(rom[p + 8 * j + h:p + 8 * j + h + 4], "little") for h in (0, 4)]
                         for j in range(count)]
                labels = [self.rom_text(a) for a, _ in words]
                if all(a and len(a) <= 20 and "\n" not in a for a in labels) and all(
                        0x08000000 <= b < 0x08000000 + len(rom) and rom[b - 0x08000000] != 0xFF for _, b in words):
                    return labels   # (a description: any ROM text, often longer than rom_text reads)
        return []

    def multichoice_labels(self, count):
        """The entries of the multichoice on screen, top first ([] when not known, or when the list found does not
        have the menu's `count` entries)."""
        mid, table = self.multichoice_id(), self.multi_table()
        if mid is None or not table:
            return []
        rom = self.rom_bytes()
        o = table - 0x08000000 + 8 * mid
        if o + 8 > len(rom):
            return []
        lp, c = int.from_bytes(rom[o:o + 4], "little"), int.from_bytes(rom[o + 4:o + 8], "little")
        if c != count or not 0x08000000 <= lp < 0x08000000 + len(rom) - 8 * c:
            return []
        out = []
        for j in range(c):
            t = self.rom_text(int.from_bytes(rom[lp - 0x08000000 + 8 * j:lp - 0x08000000 + 8 * j + 4], "little"))
            out.append(t if t else "?")
        return out

"""Gen4Reader's texts and menus (ram4.py): the strings the game builds, the menus and shops, the save data
(trainer, team, bag, the roaming legendaries) and the event legendaries."""
import copy
import time

import numpy as np

import games
import ram
import rom4
import shiny
from ds_common import COUNT_AT, decode, MON, pid_of, RAM0, RAM_LEN, text4, whole
from ds_boxes import exp_ends, GROWTH_AT, personal_files, traits
from ds_layouts import PERSONAL, POCKETS4, ROAMER4, TRAINER_INFO


class Gen4Menus:
    """Gen4Reader's texts, menus, save data and event legendaries (see ram4.Gen4Reader)."""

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
        return text4(TRAINER_INFO.get(self.ram(), "name", g + self.sv["trainer"])).strip() if g is not None else ""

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
            w = TRAINER_INFO.get(mem, "name", t)
            if 0xFFFF not in w:
                return False
            end = w.index(0xFFFF)
            return end > 0 and all(v in (0, 0xFFFF) for v in w[end:])
        for body in self.BODIES[self.family]:
            g = save + body - RAM0
            t = g + self.sv["trainer"]
            name = text4(TRAINER_INFO.get(mem, "name", t))
            if len(self.BODIES[self.family]) == 1 or (name and "?" not in name and whole_name(t)
                                                      and TRAINER_INFO.get(mem, "money", t) <= 999999):
                return g
        return None

    def find_party(self, mem):
        """The team by its shape: a count 1..6 (u32), then a Pokémon whose checksum holds; the following ones too."""
        g = self.general()
        if g is not None:  # the field system knows where the save is
            at = g + self.sv["party"]
            if 1 <= int(mem[at + COUNT_AT:at].view("<u4")[0]) <= 6 and decode(mem[at:at + MON].tobytes()):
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
        if not e.get("type"):   # (a move of Gen 4: not in the Gen 3 table, its facts from the ROM's)
            import damage_ds
            got = damage_ds.move_basics(self.name, self.family)
            if 0 < mid < len(got):
                power, kind, acc, full = got[mid]
                e = {"base_power": power, "type": kind, "accuracy": acc / 100, "pp": full}
        return {"name": self.name_of("moves", mid, default), "power": e.get("base_power", 0),
                "type": str(e.get("type", "?")).upper(), "acc": round((e.get("accuracy") or 0) * 100),
                "pp": pp, "max_pp": max(pp, e.get("pp", pp))}

    def party(self):
        """The team; a Pokémon caught halfway through the game's encryption (ds_common.whole) is given as last read
        whole (`kept`, by personality), not cut off with the ones after it."""
        mem = self.ram()
        kept = getattr(self, "kept", {})
        ok = (self.party_at is not None and 1 <= int(mem[self.party_at + COUNT_AT]) <= 6
              and (decode(mem[self.party_at:self.party_at + MON].tobytes())
                   or pid_of(mem[self.party_at:self.party_at + 4]) in kept))
        if not ok:
            self.party_at = None
            if time.time() - self.looked < 2:  # (the whole memory: not at every look)
                return []
            self.looked = time.time()
            self.party_at = self.find_party(mem)
            if self.party_at is None:
                return []
        out, good = [], {}
        for k in range(min(int(mem[self.party_at + COUNT_AT]), 6)):
            raw = mem[self.party_at + MON * k:self.party_at + MON * (k + 1)].tobytes()
            m = decode(raw)
            lo, hi = exp_ends(self.name, GROWTH_AT[4], m["species"], m["level"]) if m else (0, 0)
            if not m or not whole(m, lo, hi):
                last = kept.get(pid_of(raw))
                if last is None:
                    break
                out.append(good.setdefault(pid_of(raw), {**copy.deepcopy(last), "slot": k}))
                continue
            name, types = self.species_of(m["species"])
            moves = [self.move_of(mid, pp) for mid, pp in zip(m["moves"], m["pp"]) if mid]
            out.append({"uid": f"{m['pid']:08x}", "species": name, "nick": m["nick"] or name, "dex": m["species"],
                        "level": m["level"], "hp": m["hp"], "max_hp": m["max_hp"], "status": ram.status_text((m["status"] & 0x7F | m["status"] >> 4 & 8)),
                        "types": types, "exp": m["exp"], "exp_level": lo, "exp_next": hi, "stats": m["stats"], "moves": moves,
                        "gender": m["gender"], "item": self.name_of("items", m["item"], "") if m["item"] else "",
                        "slot": k, "move_ids": m["moves"], "pokerus": m["pokerus"], "shiny": m["shiny"],
                        "form": m["form"], **traits(self, m)})
            good[m["pid"]] = copy.deepcopy(out[-1])
        self.kept = good
        return out

    POCKETS = POCKETS4["dpt"]   # (HG/SS: POCKETS4["hgss"])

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
        for label, size in POCKETS4["hgss" if self.family == "hgss" else "dpt"]:
            v = mem[at:at + 4 * size].view("<u2").reshape(-1, 2)
            items = [(self.tm_label(int(i)) if moves else self.name_of("items", int(i)), int(q))
                     for i, q in v if 0 < i < 600 and 0 < q < 1000]
            out.append((label, items))
            at += 4 * size
        return out

    # --- the roaming legendaries (`state`'s "errants" line) -------------------------------------------------
    # A Roamer a slot in the save's general block (ds_layouts.ROAMER4, SAVE4 "roamers"). Let loose: active 1, its HP
    # the max HP (pokeplatinum roaming_pokemon.c RoamingPokemon_ActivateSlot, pokeheartgold field_roamer.c
    # Save_CreateRoamerByID); each battle keeps its HP and status (pokeplatinum roamer_after_battle.c; pokeheartgold
    # encounter_check.c initRoamingWildmon gives them back, with the player's ids); caught or knocked out: the slot
    # zeroed. Its map: the map header's number, as the field's location (MAP_HEADER_ROUTE_*, HG/SS MAP_ROUTE_*),
    # moved with the route index the game draws from (SetNewMapLocation, ApplyRoamerLocation).
    def roamers(self):
        """The roaming legendaries still loose (play.roamer_text's dicts), [] before any is let loose, after their
        capture, or with no save readable."""
        g = self.general()
        if g is None and self.party_at is not None:
            g = self.party_at - self.sv["party"]
        if g is None:
            return []
        mem = self.ram()
        ot_id = TRAINER_INFO.get(mem, "id", g + self.sv["trainer"])
        n = self.save4.fields["roamers"].count // ROAMER4.size
        slots = ROAMER4.read_array(mem, n, g + self.save4.offset("roamers"))
        return [r for r in (self.roamer(s, ot_id) for s in slots) if r]

    def roamer(self, s, ot_id):
        """One Roamer (ROAMER4.read's dict) for `state`; None: an empty slot (caught, knocked out, not let loose)."""
        sp, level = s["species"], s["level"]
        if s["active"] != 1 or not 0 < sp <= 493 or not 0 < level <= 100:
            return None
        base = self.base_hp(sp)
        mid = s["map_id"]
        return {"species": self.species_of(sp)[0], "dex": sp, "level": level, "map": self.place(mid) or f"carte {mid}",
                "map_id": mid, "hp": s["hp"],
                "max_hp": (2 * base + (s["ivs"] & 31)) * level // 100 + level + 10 if base else "?",
                "status": ram.status_text(s["status"] & 0x7F | s["status"] >> 4 & 8), "status_kept": True,
                "shiny": shiny.from_ids(ot_id, s["personality"])}

    def base_hp(self, sp):
        """The species' base HP from the ROM's base stats, None when not found."""
        files = personal_files(self.name)
        f = files[sp] if 0 < sp < len(files) else b""
        return PERSONAL[4].get(f, "base_stats")[0] if len(f) >= 6 else None

    # --- the Repel ---------------------------------------------------------------------------------------------
    def repel_steps(self):
        """The steps the Repel in use still has (0: none), None with no save readable (SAVE4 "repel_steps": one less a
        step, the message at 0; another Repel is refused until then)."""
        try:
            g = self.general()
            if g is None and self.party_at is not None:
                g = self.party_at - self.sv["party"]
            n = None if g is None else self.save4.get(self.ram(), "repel_steps", g)
        except Exception:  # noqa: BLE001  (memory being rewritten: next look)
            return None
        return n if n is None or n <= 250 else None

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
    # the save's variables (VarsFlags, PKHeX's EventWork): var 0x4000 + i at SAVE4 "vars" + 2 i of the general block
    LATI_STATE = 0x4083   # HG/SS: the Lati event's state: 1 the museum saw the stone, 2 its scientist took it, 3...

    def key_slots(self, g):
        """The Key Items pocket of the general block at g: its (item, quantity) u16 pairs, a view on RAM."""
        at = g + self.sv["bag"] + 4 * self.POCKETS[0][1]
        return self.ram()[at:at + 4 * self.POCKETS[1][1]].view("<u2").reshape(-1, 2)

    def var_at(self, g, var):
        return g + self.save4.offset("vars") + 2 * (var - 0x4000)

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

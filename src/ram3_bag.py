"""Gen 3 reader, the bag and the party screen (Ruby / Sapphire, then Emerald / FireRed / LeafGreen), the
Battle Pyramid's bag."""
import numpy as np

from ram3_base import decode
from ram3_layouts import (BAG_POCKET, BAG_POSITION, ITEM_SLOT, LIST_MENU, LIST_MENU_ITEM, PARTY_MENU, RS_MENU,
                          RS_POCKET_SCROLL_STATE, SPRITE, TASK)


class BagMixin:
    # Ruby / Sapphire: the bag and the party screen keep their own cursors (gMenu is only their popups')
    RS_POCKETS = {"F": ("Objets", "Poké Balls", "CT & CS", "Baies", "Obj. rares"),
                  "E": ("Items", "Poké Balls", "TMs & HMs", "Berries", "Key Items")}

    def rs_tables(self):
        """Ruby / Sapphire ROM tables of {text, function} (8 bytes an entry) found by their shape, the same in every
        language: the bag's item popup (USE, TOSS, CANCEL, REGISTER, USE, CANCEL, GIVE, CHECK TAG, "" without function,
        CONFIRM: entries 0 / 4 and 2 / 5 share their texts), the party popup (SUMMARY, SWITCH, ITEM, CANCEL, GIVE, TAKE,
        TAKE, MAIL, READ, CANCEL, then the field moves, one function for all), the battle party popup (SUMMARY, CANCEL,
        SHIFT, SEND OUT); "close": the bag list's last row ("CLOSE BAG"), the text in the literal pool just after
        gBagPocketScrollStates, sCurrentBagPocket. 0 / None when not found."""
        if hasattr(self, "_rs_tables"):
            return self._rs_tables
        out = self._rs_tables = {"item": 0, "party": 0, "battle": 0, "close": None}
        rom = self.rom_bytes()
        if len(rom) < 0x1000:
            return out
        u = np.frombuffer(rom[:len(rom) // 4 * 4], "<u4").astype(np.int64)
        n = len(u) - 40
        ptr = (u >= 0x08000000) & (u < 0x08000000 + len(rom))

        def w(k):
            return u[k:k + n]

        def ok(c, entries):
            return all(self.rom_text(int(u[c + 2 * k])) is not None for k in entries)
        cand = ptr[:n] & ptr[4:4 + n] & ptr[16:16 + n] & (w(0) == w(8)) & (w(4) == w(10)) & (w(17) == 0) & (w(1) & 1 == 1)
        for c in np.flatnonzero(cand).tolist():
            if ok(c, range(10)) and all(int(u[c + 2 * k + 1]) & 1 for k in (0, 1, 2, 3, 4, 5, 6, 7, 9)):
                out["item"] = c
                break
        if out["item"]:
            cancel = int(u[out["item"] + 4])
            same = np.logical_and.reduce([w(21) == w(21 + 2 * k) for k in range(1, 8)])
            cand = ptr[:n] & (w(0) != cancel) & (w(6) == cancel) & (w(18) == cancel) & same & (w(21) & 1 == 1)
            for c in np.flatnonzero(cand).tolist():
                if ok(c, range(18)):
                    out["party"] = c
                    break
        if out["party"]:
            cand = (w(0) == int(u[out["party"]])) & (w(2) == cancel) & (w(5) == w(7)) & ptr[4:4 + n] & ptr[6:6 + n]
            out["battle"] = next((c for c in np.flatnonzero(cand).tolist() if c != out["party"] and ok(c, range(4))), 0)
        try:
            key = self.s("gBagPocketScrollStates").to_bytes(4, "little") + self.s("sCurrentBagPocket").to_bytes(4, "little")
        except KeyError:
            key = b""
        k = rom.find(key) if key else -1
        while k >= 0 and out["close"] is None:
            for j in range(k + 8, k + 24, 4) if k % 4 == 0 else ():
                t = self.rom_text(int.from_bytes(rom[j:j + 4], "little"))
                if t and len(t) >= 4:
                    out["close"] = t
                    break
            k = rom.find(key, k + 1)
        out.update({kind: 0x08000000 + 4 * out[kind] if out[kind] else 0 for kind in ("item", "party", "battle")})
        return out

    def rs_entry(self, table, k):
        """The text of entry k of a {text, function} table ("—" for an empty one, "?" when none)."""
        o = table - 0x08000000 + 8 * k
        t = self.rom_text(int.from_bytes(self.rom_bytes()[o:o + 4], "little"))
        return "—" if t == "" else t or "?"

    def task_named(self, names):
        """(name, address) of the first running task whose function has one of these names; None."""
        base = self.s("gTasks")
        tasks = self.bus.bytes(base, 16 * TASK.size)
        for i in range(16):
            at = TASK.size * i
            if TASK.get(tasks, "isActive", at) and self.funcs.get(TASK.get(tasks, "func", at) & ~1, "") in names:
                return self.funcs[TASK.get(tasks, "func", at) & ~1], base + at
        return None

    def bag_row(self, item, qty, key_pocket=False):
        """A bag row as the bag shows it: the name, a machine's move, the quantity (none for key items)."""
        e = self.items[item] if 0 < item < len(self.items) else {}
        name = self.local(e) if e else "?"
        mv = e.get("tm_hm_move_id")
        if mv and 0 < mv < len(self.moves):
            name += f" ({self.local(self.moves[mv])})"
        return name if key_pocket else f"{name} x{qty}"

    def rs_bag(self):
        """Ruby / Sapphire's bag (its callback sub_80A3118; the field's, the battle's, the Mart's sell list): pocket
        sCurrentBagPocket (0 items, 1 balls, 2 TMs, 3 berries, 4 key items), gBagPocketScrollStates[pocket] {cursorPos,
        scrollTop, numSlots}, rows from gCurrentBagPocketItemSlots (struct ItemSlot),
        the last one "CLOSE BAG"; the item's popup (gMenu,
        its entries sPopupMenuActionList[i] of the item popup table, two columns from 4 entries: column-major order); the
        toss box (sub_80A5EA0) and the sell box (Task_BuyHowManyDialogueHandleInput): task data[1] the number,
        gSpecialVar_ItemId the item. None when the bag is not open."""
        try:
            if self.callback2() != self.s("sub_80A3118") & ~1:
                return None
            pocket = self.bus.u8(self.s("sCurrentBagPocket"))
            st = self.s("gBagPocketScrollStates") + RS_POCKET_SCROLL_STATE.size * pocket
            slots = self.bus.u32(self.s("gCurrentBagPocketItemSlots"))
        except KeyError:
            return None
        if pocket > 4 or not 0x02000000 <= slots < 0x02040000:
            return None
        st = RS_POCKET_SCROLL_STATE.read(self.bus.bytes(st, RS_POCKET_SCROLL_STATE.size))
        cur, top, n = st["cursorPos"], st["scrollTop"], st["numSlots"]
        raw = self.bus.bytes(slots, ITEM_SLOT.size * min(n, 64))
        rows = [self.bag_row(s["itemId"], s["quantity"], pocket == 4) for s in ITEM_SLOT.read_array(raw, min(n, 64))]
        rows.append(self.rs_tables()["close"] or "CLOSE BAG")
        here = rows[top + cur] if top + cur < len(rows) else "?"
        box = self.task_named(("SUB_80A5EA0", "TASK_BUYHOWMANYDIALOGUEHANDLEINPUT", "SUB_80A6BE0"))
        if box:
            q, item = self.bus.u16(box[1] + TASK.offset("data") + 2 * 1), self.bus.u16(self.s("gSpecialVar_ItemId"))
            e = self.items[item] if 0 < item < len(self.items) else {}
            keys = "up / down : ±1, right / left : ±10, press \"a\" : valider, \"b\" : annuler"
            if box[0] == "SUB_80A6BE0":   # (the PC's deposit box: OnItemSelect_PC's task)
                return f"bag_quantity (x{q} {self.local(e) if e else '?'} à déposer au PC ; {keys})"
            if box[0] == "SUB_80A5EA0":
                return f"bag_quantity (x{q} {self.local(e) if e else '?'} à jeter ; {keys})"
            return f"shop_sell_quantity (x{q} {self.local(e) if e else '?'} = ${q * (e.get('price', 0) // 2)} ; {keys})"
        mc = self.menu_cursor()
        if mc:
            yes, shown = self.yes_no_labels(), self.rs_labels(2) if mc[1] == 2 else []
            if yes and [s.upper() for s in shown] == [s.upper() for s in yes]:   # ("throw away 2 POTIONs?")
                return f"yes_no (cursor {mc[0] + 1}/2 = {yes[mc[0]]} ; {' / '.join(yes)})"
            table, lst = self.rs_tables()["item"], self.bus.u32(self.s("sPopupMenuActionList"))
            acts = list(self.bus.bytes(lst, mc[1])) if table and 0x08000000 <= lst < 0x0A000000 else []
            if acts and all(a < 10 for a in acts):
                labels = [self.rs_entry(table, a) for a in acts]
                if mc[1] >= 4 and mc[1] % 2 == 0:
                    h = mc[1] // 2
                    return (f"bag_item ({here} : cursor = {labels[mc[0]]} ; colonne de gauche : {' / '.join(labels[:h])} ; "
                            f"colonne de droite : {' / '.join(labels[h:])})")
                return f"bag_item ({here} : cursor {mc[0] + 1}/{mc[1]} = {labels[mc[0]]} ; {' / '.join(labels)})"
            return f"bag_item ({here} : cursor {mc[0] + 1}/{mc[1]})"
        name = self.RS_POCKETS.get(self.lang, self.RS_POCKETS["E"])[pocket]
        waiting = self.bus.u8(self.s("sScriptContext1Status")) == 1   # (a script waits: not a stale pointer)
        where = "dépôt au PC, " if waiting and self.script_special() in self.PLAYER_PC_SPECIALS["ruby"] else ""
        return (f"bag ({where}poche {pocket + 1}/5 {name}, left / right : poche ; cursor {top + cur + 1}/{len(rows)} = "
                f"{here} ; {' / '.join(rows)})")

    def rs_party(self):
        """Ruby / Sapphire's party screen (CB2_PartyMenuMain): the cursor is the cursor sprite's data[0]
        (gSprites[task data[3] >> 8], the party screen's task; 7 = CANCEL); its popups by their tasks, cursor gMenu
        (the box is drawn on BG2): sub_8089D94 the Pokémon's (entries sPokeMenuOptionsOrder of the party popup table),
        sub_808A060 its item's (GIVE / TAKE / CANCEL; a mail: READ / TAKE / CANCEL), Task_HandlePopupMenuInput the
        battle's (SHIFT, or SEND OUT when the Pokémon in battle has fainted, SUMMARY, CANCEL). None when not open."""
        if self.funcs.get(self.callback2(), "") != "CB2_PARTYMENUMAIN":
            return None
        party, base, spr, k = self.party(), self.s("gTasks"), self.s("gSprites"), None
        for i in range(16):
            task = TASK.read(self.bus.bytes(base + TASK.size * i, TASK.size))
            d3 = task["data"][3] & 0xFFFF   # (data words read unsigned)
            if task["isActive"] and not d3 & 0xFF and 0 < d3 >> 8 < 64:
                s = SPRITE.read(self.bus.bytes(spr + SPRITE.size * (d3 >> 8), SPRITE.size))
                if s["flags"] & 1 and s["data"][0] & 0xFFFF < 8:   # (inUse; data[0] read unsigned)
                    k = s["data"][0] & 0xFFFF
                    break
        tables, tasks = self.rs_tables(), self.active_tasks()
        cancel = self.rs_entry(tables["party"], 3) if tables["party"] else "CANCEL"

        def mon(m):
            return f"{m['nick']} L{m['level']} {m['hp']}/{m['max_hp']}" + (f" {m['status']}" if m["status"] else "")
        rows = [mon(m) for m in party] + [cancel]
        here = None if k is None else rows[k] if k < len(party) else cancel
        m = self.s("gMenu")   # (its cursor bytes read unsigned here)
        cur, lo, hi = (self.bus.u8(m + RS_MENU.offset(f)) for f in ("cursorPos", "minCursorPos", "maxCursorPos"))
        mc = (cur - lo, hi - lo + 1) if lo <= cur <= hi < 16 else None
        popup = None
        if mc and tables["party"] and ("SUB_8089D94" in tasks or "SUB_808A060" in tasks):
            n = self.bus.u8(self.s("sPokeMenuOptionsNo"))
            order = list(self.bus.bytes(self.s("sPokeMenuOptionsOrder"), min(n, 8)))
            if "SUB_808A060" in tasks:
                order = [8, 6, 9] if 7 in order else [4, 5, 9]
            if len(order) == mc[1] and all(o < 18 for o in order):
                popup = [self.rs_entry(tables["party"], o) for o in order]
        elif mc and tables["battle"] and "TASK_HANDLEPOPUPMENUINPUT" in tasks and mc[1] == 3:
            out = any(p["slot"] == s and not p["hp"] for p in party for s in self.active_slots())
            popup = [self.rs_entry(tables["battle"], o) for o in ((3 if out else 2), 0, 1)]
        if popup and k is not None and k < len(party):
            return (f"party_action ({party[k]['nick']} : cursor {mc[0] + 1}/{mc[1]} = {popup[mc[0]]} ; "
                    f"{' / '.join(popup)})")
        if here is None:
            return "party"
        mode = "party_switch (la place où le mettre ; " if "CHOOSEMON_SWITCH" in tasks else "party ("
        return f"{mode}cursor {rows.index(here) + 1}/{len(rows)} = {here} ; {' / '.join(rows)})"

    # Emerald / FireRed / LeafGreen: the bag and the party screen (their own cursors; sMenu is only their popups')
    E_POCKETS = {"F": ("Objets", "Poké Balls", "CT & CS", "Baies", "Obj. rares"),
                 "E": ("Items", "Poké Balls", "TMs & HMs", "Berries", "Key Items")}
    FRLG_POCKETS = {"F": ("Objets", "Obj. rares", "Poké Balls"), "E": ("Items", "Key Items", "Poké Balls")}
    PARTY_BUTTONS = {"F": ("VALIDER", "SORTIR"), "E": ("CONFIRM", "CANCEL")}   # (the party screen's slots 6 / 7)

    def g3_tables(self):
        """Emerald / FRLG ROM tables of {text, function} (8 bytes an entry) found by their shape, the same in every
        language: "item" the bag's item actions (Emerald sItemMenuActions: USE, TOSS, REGISTER, GIVE, CANCEL, USE
        (battle), CHECK, WALK, DESELECT, CHECK TAG, CONFIRM, SHOW, GIVE, CONFIRM, "" without function (in French the
        two CONFIRMs and GIVEs differ); FRLG sItemMenuContextActions: USE, TOSS, REGISTER, GIVE, CANCEL, USE (battle),
        CHECK, OPEN, OPEN (battle), WALK, DESELECT, ""), "party" the party screen's (sCursorOptions: SUMMARY, SWITCH,
        CANCEL, ITEM, GIVE, TAKE, MAIL, TAKE, READ, CANCEL, SHIFT, SEND OUT, ENTER, NO ENTRY, STORE, REGISTER, TRADE,
        TRADE, Emerald's TOSS, then the field moves (one function for all); its GIVE and CANCEL are the item table's);
        FRLG "berry" the berry pouch's (USE, TOSS, GIVE, EXIT, "": its first three texts the item table's) and "tm" the
        TM case's (USE, GIVE, EXIT: the same texts). 0 when not found."""
        if hasattr(self, "_g3_tables"):
            return self._g3_tables
        out = self._g3_tables = {"item": 0, "party": 0, "berry": 0, "tm": 0}
        rom = self.rom_bytes()
        if len(rom) < 0x1000:
            return out
        frlg = self.lay.get("badge1") == 0x820
        u = np.frombuffer(rom[:len(rom) // 4 * 4], "<u4").astype(np.int64)
        n = len(u) - 80

        def w(k):
            return u[k:k + n]
        if frlg:
            cand = ((w(0) == w(10)) & (w(1) == w(13)) & (w(1) == w(15)) & (w(1) == w(19)) & (w(5) == w(21))
                    & (w(14) == w(16)) & (w(11) == w(17)) & (w(23) == 0) & (w(1) & 1 == 1))
        else:
            cand = ((w(0) == w(10)) & (w(1) == w(13)) & (w(1) == w(15)) & (w(5) == w(17)) & (w(29) == 0)
                    & (w(1) & 1 == 1) & (w(3) & 1 == 1) & (w(27) & 1 == 1))
        for c in np.flatnonzero(cand).tolist():
            if all(self.rom_text(int(u[c + 2 * k])) for k in range(11 if frlg else 14)):
                out["item"] = c
                break
        if out["item"]:
            give, cancel, fm = int(u[out["item"] + 6]), int(u[out["item"] + 8]), 18 if frlg else 19
            cand = ((w(4) == cancel) & (w(18) == cancel) & (w(8) == give) & (w(21) == w(23)) & (w(32) == w(34))
                    & (w(2 * fm + 1) == w(2 * fm + 3)) & (w(2 * fm + 1) & 1 == 1))
            out["party"] = next((c for c in np.flatnonzero(cand).tolist()
                                 if all(self.rom_text(int(u[c + 2 * k])) for k in range(fm + 2))), 0)
        if frlg and out["item"]:
            use, toss, give = (int(u[out["item"] + k]) for k in (0, 2, 6))
            odd = (w(1) & 1 == 1) & (w(3) & 1 == 1) & (w(5) & 1 == 1)
            cand = (w(0) == use) & (w(2) == toss) & (w(4) == give) & (w(9) == 0) & (w(7) & 1 == 1) & odd
            out["berry"] = next((c for c in np.flatnonzero(cand).tolist() if self.rom_text(int(u[c + 6]))), 0)
            if out["berry"]:
                cand = (w(0) == use) & (w(2) == give) & (w(4) == int(u[out["berry"] + 6])) & odd
                out["tm"] = next(iter(np.flatnonzero(cand).tolist()), 0)
        out.update({kind: 0x08000000 + 4 * c if c else 0 for kind, c in out.items()})
        return out

    def mem(self, p, n):
        """n bytes at p, in the ROM or in RAM (b"" when neither)."""
        if 0x08000000 <= p < 0x08000000 + len(self.rom_bytes()):
            return self.rom_bytes()[p - 0x08000000:p - 0x08000000 + n]
        try:
            return self.bus.bytes(p, n) if 0x02000000 <= p < 0x03008000 else b""
        except ValueError:
            return b""

    def item_slot(self, slots, v):
        """Row v's struct ItemSlot of a bag pocket's itemSlots array ({"itemId": 0} for a row that is no slot: CLOSE
        BAG, CANCEL)."""
        if 0 <= v < 255 and 0x02000000 <= slots < 0x02040000:
            return ITEM_SLOT.read(self.bus.bytes(slots + ITEM_SLOT.size * v, ITEM_SLOT.size))
        return {"itemId": 0}

    def list_menus(self):
        """The list menus open (Emerald / FRLG): ListMenuInit's task (ListMenuDummyTask) keeps struct ListMenu in its
        data: the template {items, totalItems, maxShowed, windowId...}, scrollOffset, selectedRow; the items
        (struct ListMenuItem) {name pointer, id}. [{"rows": [(text, id)], "top", "row"}]."""
        out, base, dummy = [], self.s("gTasks"), self.s("ListMenuDummyTask") & ~1
        for i in range(16):
            task = self.bus.bytes(base + TASK.size * i, TASK.size)
            f = TASK.get(task, "func") & ~1   # (English: the file's first label, .gcc2_compiled., names that address)
            if not TASK.get(task, "isActive") or f != dummy and self.funcs.get(f, "") != "LISTMENUDUMMYTASK":
                continue
            lm = LIST_MENU.read(task, TASK.offset("data"))
            items, n = lm["items"], lm["totalItems"]
            if not 0x02000000 <= items < 0x03008000 or not 0 < n < 256:
                continue
            raw = self.bus.bytes(items, LIST_MENU_ITEM.size * n)
            rows = [(decode(self.mem(e["name"], 40)) or "?", e["id"]) for e in LIST_MENU_ITEM.read_array(raw, n)]
            out.append({"rows": rows, "top": lm["scrollOffset"], "row": lm["selectedRow"], "task": i})
        return out

    def e_bag(self):
        """Emerald / FRLG's bag (CB2_BagMenuRun: the field's, the battle's, the Mart's sell bag): the pocket (Emerald
        gBagPosition.pocket: 0 items, 1 balls, 2 TMs & HMs, 3 berries, 4 key items; FRLG gBagMenuState.pocket: 0 items,
        1 key items, 2 balls), the rows of its ListMenu (an item row's id is its slot in gBagPockets[pocket],
        quantities XOR the save's key; then CLOSE BAG / CANCEL), the cursor scrollOffset + selectedRow; the item's
        actions (Emerald gBagMenu->contextMenuItemsPtr +0x820, count +0x828; FRLG sContextMenuItemsPtr /
        sContextMenuNumItems: entries of the item actions table; Emerald draws more than 2 in 2 columns, row by row,
        under Task_ItemContext_MultipleRows), the toss box (task data[8]), a yes / no over the bag. None when the bag
        is not open, for the Mart's sell box (mart_menu) and while a message waits (the list's input task not running).
        """
        try:
            if self.callback2() != self.s("CB2_BagMenuRun") & ~1:
                return None
            frlg = self.lay.get("badge1") == 0x820
            bp = BAG_POSITION["frlg" if frlg else "emerald"]
            position = bp.read(self.bus.bytes(self.s("gBagMenuState" if frlg else "gBagPosition"), bp.size))
            pocket = position["pocket"]
            slots = self.bus.u32(self.s("gBagPockets") + BAG_POCKET.size * pocket + BAG_POCKET.offset("itemSlots"))
        except KeyError:
            return None
        names = self.FRLG_POCKETS if frlg else self.E_POCKETS
        names = names.get(self.lang, names["E"])
        if pocket >= len(names) or self.task_named(("TASK_CHOOSEHOWMANYTOSELL", "TASK_SELECTQUANTITYTOSELL")):
            return None
        key = self.bus.u32(self.sb2() + self.lay["key"]) & 0xFFFF if self.lay["key"] is not None else 0
        lists = self.list_menus()
        rows, here = [], "?"
        for text, v in lists[0]["rows"] if lists else []:
            slot = self.item_slot(slots, v)
            rows.append(self.bag_row(slot["itemId"], slot["quantity"] ^ key, pocket == (1 if frlg else 4))
                        if slot["itemId"] else text)
        if lists and lists[0]["top"] + lists[0]["row"] < len(rows):
            here = rows[lists[0]["top"] + lists[0]["row"]]
        keys = "up / down : ±1, right / left : ±10, press \"a\" : valider, \"b\" : annuler"
        box = self.task_named(("TASK_CHOOSEHOWMANYTOTOSS", "TASK_SELECTQUANTITYTOTOSS", "TASK_CHOOSEHOWMANYTODEPOSIT",
                               "TASK_SELECTQUANTITYTODEPOSIT"))
        if box:   # (toss, or the player's PC's deposit: the bag opened from ITEM STORAGE)
            q, item = self.bus.u16(box[1] + TASK.offset("data") + 2 * 8), self.bus.u16(self.s("gSpecialVar_ItemId"))
            e = self.items[item] if 0 < item < len(self.items) else {}
            what = "à déposer au PC" if box[0].endswith("DEPOSIT") else "à jeter"
            return f"bag_quantity (x{q} {self.local(e) if e else '?'} {what} ; {keys})"
        mc, tasks = self.menu_cursor(), self.active_tasks()
        if mc and {"TASK_ITEMCONTEXT_NORMAL", "TASK_ITEMCONTEXT_SINGLEROW", "TASK_ITEMCONTEXT_MULTIPLEROWS",
                   "TASK_FIELDITEMCONTEXTMENUHANDLEINPUT"} & set(tasks):
            if frlg:
                lst, n = self.bus.u32(self.s("sContextMenuItemsPtr")), self.bus.u8(self.s("sContextMenuNumItems"))
            else:
                bm = self.bus.u32(self.s("gBagMenu"))
                lst, n = self.bus.u32(bm + 0x820), self.bus.u8(bm + 0x828)
            acts, table = list(self.mem(lst, n)), self.g3_tables()["item"]
            if table and len(acts) == n == mc[1] and all(a < (12 if frlg else 15) for a in acts):
                labels = [self.rs_entry(table, a) for a in acts]
                cols = 2   # (Emerald's grid: its own task; sMenu.columns stays 2 after it, under a 1-column menu)
                if "TASK_ITEMCONTEXT_MULTIPLEROWS" in tasks and n > cols:
                    lines = " ; ".join(f"ligne {r + 1} : {' / '.join(labels[r * cols:r * cols + cols])}"
                                       for r in range((n + cols - 1) // cols))
                    return f"bag_item ({here} : cursor = {labels[mc[0]]} ; {lines})"
                return f"bag_item ({here} : cursor {mc[0] + 1}/{mc[1]} = {labels[mc[0]]} ; {' / '.join(labels)})"
            return f"bag_item ({here} : cursor {mc[0] + 1}/{mc[1]})"
        if mc and mc[1] == 2 and self.yes_no_labels() and "TASK_BAGMENU_HANDLEINPUT" not in tasks:
            yes = self.yes_no_labels()   # ("Throw away 2 POTIONs?": not the list's input task, not the item's actions)
            return f"yes_no (cursor {mc[0] + 1}/2 = {yes[mc[0]]} ; {' / '.join(yes)})"
        if "TASK_BAGMENU_HANDLEINPUT" not in tasks:   # (a message over the bag waits for A: no menu)
            return None
        pc = position["location"] == (3 if frlg else 6)
        if pc and frlg:   # (FRLG's deposit bag: the Items pocket alone, no pocket switch)
            if not lists:
                return f"bag (dépôt au PC, poche {names[pocket]})"
            return (f"bag (dépôt au PC, poche {names[pocket]} ; cursor {lists[0]['top'] + lists[0]['row'] + 1}/"
                    f"{len(rows)} = {here} ; {' / '.join(rows)})")
        pc = "dépôt au PC, " if pc else ""
        if not lists:
            return f"bag ({pc}poche {pocket + 1}/{len(names)} {names[pocket]})"
        return (f"bag ({pc}poche {pocket + 1}/{len(names)} {names[pocket]}, left / right : poche ; cursor "
                f"{lists[0]['top'] + lists[0]['row'] + 1}/{len(rows)} = {here} ; {' / '.join(rows)})")

    def frlg_case(self):
        """FireRed / LeafGreen's TM case and berry pouch (opened from the bag's key items, or to sell): the rows of
        their ListMenu (an id is its slot in gBagPockets[3] / [4]; the TM case puts the HMs first), the cursor; their
        item's actions (TM case: sTMCaseDynamicResources->menuActionIndices +0xC, count +0x10; berry pouch:
        sContextMenuOptions / sContextMenuNumOptions; g3_tables "tm" / "berry"), the berry pouch's toss box (task
        data[8]), a yes / no. None when neither is open."""
        if self.lay.get("badge1") != 0x820:
            return None
        cb, tasks = self.funcs.get(self.callback2(), ""), self.active_tasks()
        try:
            dyn = self.bus.u32(self.s("sTMCaseDynamicResources"))
            if cb == "CB2_BERRYPOUCHIDLE":
                pocket, main, ctx = 4, "TASK_BERRYPOUCHMAIN", "TASK_NORMALCONTEXTMENU_HANDLEINPUT"
                lst, n = self.bus.u32(self.s("sContextMenuOptions")), self.bus.u8(self.s("sContextMenuNumOptions"))
            elif cb == "CB2_IDLE" and 0x02000000 <= dyn < 0x02040000:   # (the TM case's; other screens share the name)
                pocket, main, ctx = 3, "TASK_HANDLELISTINPUT", "TASK_CONTEXTMENU_HANDLEINPUT"
                lst, n = self.bus.u32(dyn + 0xC), self.bus.u8(dyn + 0x10)
            else:
                return None
            slots = self.bus.u32(self.s("gBagPockets") + BAG_POCKET.size * pocket + BAG_POCKET.offset("itemSlots"))
        except KeyError:
            return None
        key = self.bus.u32(self.sb2() + self.lay["key"]) & 0xFFFF
        lists, rows = self.list_menus(), []
        for text, v in lists[0]["rows"] if lists else []:
            slot = self.item_slot(slots, v)
            rows.append(self.bag_row(slot["itemId"], slot["quantity"] ^ key) if slot["itemId"] else text)
        k = lists[0]["top"] + lists[0]["row"] if lists else len(rows)
        here = rows[k] if k < len(rows) else "?"
        sell = self.task_named(("TASK_QUANTITYSELECT_HANDLEINPUT", "TASK_SELL_SELECTMULTIPLE"))
        if sell:   # (selling at a Mart from the case: TM case / berry pouch, task data[8] the number)
            q, item = self.bus.u16(sell[1] + TASK.offset("data") + 2 * 8), self.bus.u16(self.s("gSpecialVar_ItemId"))
            e = self.items[item] if 0 < item < len(self.items) else {}
            return (f"shop_sell_quantity (x{q} {self.bag_row(item, 0, True)} = ${q * (e.get('price', 0) // 2)} ; up / "
                    f"down : ±1, right / left : ±10, press \"a\" : valider, \"b\" : annuler)")
        box = self.task_named(("TASK_TOSS_SELECTMULTIPLE",))
        if box:
            q, item = self.bus.u16(box[1] + TASK.offset("data") + 2 * 8), self.bus.u16(self.s("gSpecialVar_ItemId"))
            e = self.items[item] if 0 < item < len(self.items) else {}
            return (f"bag_quantity (x{q} {self.local(e) if e else '?'} à jeter ; up / down : ±1, right / left : ±10, "
                    f"press \"a\" : valider, \"b\" : annuler)")
        mc = self.menu_cursor()
        if mc and ctx in tasks:
            acts, table = list(self.mem(lst, n)), self.g3_tables()["tm" if pocket == 3 else "berry"]
            if table and len(acts) == n == mc[1] and all(a < 5 for a in acts):
                labels = [self.rs_entry(table, a) for a in acts]
                return f"bag_item ({here} : cursor {mc[0] + 1}/{mc[1]} = {labels[mc[0]]} ; {' / '.join(labels)})"
            return f"bag_item ({here} : cursor {mc[0] + 1}/{mc[1]})"
        if mc and mc[1] == 2 and self.yes_no_labels() and main not in tasks:
            yes = self.yes_no_labels()
            return f"yes_no (cursor {mc[0] + 1}/2 = {yes[mc[0]]} ; {' / '.join(yes)})"
        if main not in tasks:   # (a message waits for A: no menu)
            return None
        name = self.local(self.items[364 if pocket == 3 else 365])
        if not lists:
            return f"bag ({name})"
        return f"bag ({name} : cursor {k + 1}/{len(rows)} = {here} ; {' / '.join(rows)})"

    def pyramid_tables(self):
        """Emerald's Battle Pyramid bag actions table (sMenuActions: USE, TOSS, GIVE, CANCEL, USE (battle), "" without
        function; its USE / TOSS / GIVE texts the bag's item table's), found by its shape; 0 when not found."""
        if not hasattr(self, "_pyramid_table"):
            self._pyramid_table, rom, item = 0, self.rom_bytes(), self.g3_tables()["item"]
            if item and len(rom) > 0x1000:
                u = np.frombuffer(rom[:len(rom) // 4 * 4], "<u4").astype(np.int64)
                n, k = len(u) - 16, (item - 0x08000000) // 4
                use, toss, give = (int(u[k + j]) for j in (0, 2, 6))

                def w(j):
                    return u[j:j + n]
                cand = ((w(0) == use) & (w(2) == toss) & (w(4) == give) & (w(8) == use) & (w(11) == 0) & (w(1) != w(9))
                        & (w(1) & 1 == 1) & (w(3) & 1 == 1) & (w(5) & 1 == 1) & (w(7) & 1 == 1) & (w(9) & 1 == 1))
                hits = np.flatnonzero(cand).tolist()
                self._pyramid_table = 0x08000000 + 4 * hits[0] if hits else 0
        return self._pyramid_table

    def pyramid_bag(self):
        """Emerald's Battle Pyramid bag (CB2_PyramidBag: up to 10 items kept in SaveBlock2's frontier.pyramidBag,
        itemId[lvlMode][10] u16 +0xE2C, quantity[lvlMode][10] u8 +0xE54, lvlMode the low bits of +0xCA9): the rows of
        its ListMenu (an id is the slot; then CLOSE BAG), the cursor; the item's actions (gPyramidBagMenu (heap pointer)
        +0x818 a pointer to the action ids, +0x820 their count; entries of pyramid_tables; 4 of them in a 2 x 2 grid,
        row by row, under HandleMenuActionInput_2x2), the toss box (task data[8]), a yes / no. None when not open."""
        if self.lay.get("static") or self.lay.get("badge1") == 0x820:
            return None
        if self.funcs.get(self.callback2(), "") != "CB2_PYRAMIDBAG":
            return None
        try:
            pm, item_var = self.bus.u32(self.s("gPyramidBagMenu")), self.s("gSpecialVar_ItemId")
        except KeyError:
            return None
        sb2, tasks = self.sb2(), self.active_tasks()
        keys = "up / down : ±1, right / left : ±10, press \"a\" : valider, \"b\" : annuler"
        lvl = min(self.bus.u8(sb2 + 0xCA9) & 3, 1)
        lists, rows = self.list_menus(), []
        for text, v in lists[0]["rows"] if lists else []:
            item = self.bus.u16(sb2 + 0xE2C + 20 * lvl + 2 * v) if 0 <= v < 10 else 0
            rows.append(self.bag_row(item, self.bus.u8(sb2 + 0xE54 + 10 * lvl + v)) if item else text)
        k = lists[0]["top"] + lists[0]["row"] if lists else len(rows)
        here = rows[k] if k < len(rows) else "?"
        box = self.task_named(("TASK_CHOOSEHOWMANYTOTOSS",))
        if box:
            q, item = self.bus.u16(box[1] + TASK.offset("data") + 2 * 8), self.bus.u16(item_var)
            e = self.items[item] if 0 < item < len(self.items) else {}
            return f"bag_quantity (x{q} {self.local(e) if e else '?'} à jeter ; {keys})"
        mc = self.menu_cursor()
        if mc and {"HANDLEMENUACTIONINPUT_2X2", "HANDLEMENUACTIONINPUT_SINGLEROW"} & set(tasks):
            lst, n, table = self.bus.u32(pm + 0x818), self.bus.u8(pm + 0x820), self.pyramid_tables()
            acts = list(self.mem(lst, n)) if 0x02000000 <= pm < 0x02040000 else []
            if table and len(acts) == n == mc[1] and all(a < 6 for a in acts):
                labels = [self.rs_entry(table, a) for a in acts]
                if "HANDLEMENUACTIONINPUT_2X2" in tasks and n == 4:
                    return (f"bag_item ({here} : cursor = {labels[mc[0]]} ; ligne 1 : {labels[0]} / {labels[1]} ; "
                            f"ligne 2 : {labels[2]} / {labels[3]})")
                return f"bag_item ({here} : cursor {mc[0] + 1}/{mc[1]} = {labels[mc[0]]} ; {' / '.join(labels)})"
            return f"bag_item ({here} : cursor {mc[0] + 1}/{mc[1]})"
        main = {"TASK_HANDLEPYRAMIDBAGINPUT", "TASK_ITEMSWAPHANDLEINPUT"} & set(tasks)
        if mc and mc[1] == 2 and self.yes_no_labels() and not main:   # ("Throw away 2 POTIONs?")
            yes = self.yes_no_labels()
            return f"yes_no (cursor {mc[0] + 1}/2 = {yes[mc[0]]} ; {' / '.join(yes)})"
        if not main:   # (a message waits for A: no menu)
            return None
        swap = " (déplacement : choisis la place, a / select : poser)" if "TASK_ITEMSWAPHANDLEINPUT" in main else ""
        if not lists:
            return f"bag (sac de la Pyramide{swap})"
        return f"bag (sac de la Pyramide{swap} : cursor {k + 1}/{len(rows)} = {here} ; {' / '.join(rows)})"

    def e_party(self):
        """Emerald / FRLG's party screen (CB2_UpdatePartyMenu): gPartyMenu (PARTY_MENU: slotId 0..5 a Pokémon, 6
        CONFIRM, 7 CANCEL; slotId2, action, bagItem); the actions popup
        (Task_HandleSelectionMenuInput, cursor sMenu): sPartyMenuInternal->actions[] +0xF, numActions +0x17, entries of
        the party actions table (also the item's GIVE / TAKE and the battle's SHIFT / SUMMARY). Actions 8 / 9: the
        switch, 10 Softboiled / Milk Drink (the cursor is then slotId2, slotId the Pokémon chosen first), 5 give an
        item (bagItem), 3 use one (gSpecialVar_ItemId). In battle the game puts gPlayerParty in the
        battle's order while the screen is open. None when it is not open."""
        try:
            if self.callback2() != self.s("CB2_UpdatePartyMenu") & ~1:
                return None
            pm = self.s("gPartyMenu")
        except KeyError:
            return None
        pm = PARTY_MENU.read(self.bus.bytes(pm, PARTY_MENU.size))
        slot, slot2, action, item = pm["slotId"], pm["slotId2"], pm["action"], pm["bagItem"]
        party, tasks = self.party(), self.active_tasks()
        confirm, cancel = self.PARTY_BUTTONS.get(self.lang, self.PARTY_BUTTONS["E"])

        def mon(m):
            return f"{m['nick']} L{m['level']} {m['hp']}/{m['max_hp']}" + (f" {m['status']}" if m["status"] else "")
        rows = [mon(m) for m in party] + [cancel]
        mc = self.menu_cursor()
        if mc and "TASK_HANDLESELECTIONMENUINPUT" in tasks and slot < len(party):
            internal, table = self.bus.u32(self.s("sPartyMenuInternal")), self.g3_tables()["party"]
            n = self.bus.u8(internal + 0x17) if 0x02000000 <= internal < 0x02040000 else 0
            acts = list(self.bus.bytes(internal + 0xF, n)) if 0 < n <= 8 else []
            if table and len(acts) == mc[1] and all(a < 40 for a in acts):
                labels = [self.rs_entry(table, a) for a in acts]
                return (f"party_action ({party[slot]['nick']} : cursor {mc[0] + 1}/{mc[1]} = {labels[mc[0]]} ; "
                        f"{' / '.join(labels)})")
            return f"party_action ({party[slot]['nick']} : cursor {mc[0] + 1}/{mc[1]})"
        if mc and mc[1] == 2 and self.yes_no_labels() and "TASK_HANDLECHOOSEMONINPUT" not in tasks:
            yes = self.yes_no_labels()   # (a question over the party: not the input task)
            return f"yes_no (cursor {mc[0] + 1}/2 = {yes[mc[0]]} ; {' / '.join(yes)})"
        if "TASK_HANDLECHOOSEMONINPUT" not in tasks:   # (a message waits for A: no menu; the old fallback below)
            return None
        mover = party[slot]["nick"] if action in (8, 9, 10) and slot < len(party) else None
        if mover:   # (switching, Softboiled / Milk Drink: the cursor is slotId2, slotId the Pokémon chosen first)
            slot = slot2
        here = rows[slot] if slot < len(party) else confirm if slot == 6 else cancel if slot == 7 else None
        if here is None:
            return "party"
        item = item or self.bus.u16(self.s("gSpecialVar_ItemId"))   # (bagItem is the given item; one used: the var)
        e = self.items[item] if 0 < item < len(self.items) else {}
        mode = (f"party_switch (la place où mettre {mover} ; " if mover and action != 10
                else f"party (qui soigner avec les PV de {mover} ; " if mover
                else f"party (à qui donner {self.local(e)} ; " if action == 5 and e
                else f"party (sur qui utiliser {self.local(e)} ; " if action == 3 and e else "party (")
        cur = f"cursor {min(slot, len(party)) + 1}/{len(rows)}" if slot != 6 else "cursor"
        return f"{mode}{cur} = {here} ; {' / '.join(rows)})"

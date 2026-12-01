"""Mystery Dungeon (ram_pmd): Red Rescue Team's reader, part 3 of ram_pmd.RedReader: the Summary pages, the
menus outside a dungeon, the missions, the lists' entries, the travel map, the Friend Areas and the load screen."""
import re
import struct

import numpy as np

from pmd_layouts import (
    RED_BULK_ITEM,
    RED_ITEM,
    RED_ITEM_DATA,
    RED_MENU_INPUT,
    RED_MENU_ITEM,
    RED_MISSION,
    RED_MOVE,
    RED_RECRUIT,
    RED_SUMMARY,
    RED_WINDOW,
)


class RedMenusMixin:
    def summary_page(self, S, page, pages, kind, name, sub=False):
        """A Summary page's line from the game's data S (bytes, RED_SUMMARY; the ground's and the dungeon's are alike)."""
        s = RED_SUMMARY.read(S)
        say = (lambda sid: " ".join(self.clean(self.string_id(sid)).split()))
        stars = (lambda sid: ("★" * self.string_id(sid).count(b"\x87B")
                              + " ".join(self.clean(self.string_id(sid).replace(b"\x87B", b"")).split())) or "0")
        sp = s["species"]
        species = self.species(sp)
        who = species if not name else name if name in ("?", species) else f"{name} ({species})"
        data = self.u(self.SPECIES_DATA)
        spec = self.rom_read(data + 0x48 * sp, 0x48) if 0x08000000 <= data < 0x0A000000 and 0 < sp < 500 else bytes(0x48)
        head = (f"résumé de {who}, page {page + 1}/{pages} « {say(self.SUM_TITLES[kind]) if kind in self.SUM_TITLES else '?'} »"
                + (" (\"left\" / \"right\" : page ; \"b\" pour revenir) : " if pages > 1 else " (\"b\" pour revenir) : "))
        if kind == 2:
            level, exp = s["level"], s["exp"]
            nxt = ""
            if level > 99:
                nxt = " (niveau le plus haut)"
            elif self.s16(self.EXP_SPECIES) == sp:
                nxt = f" (encore {self.u(self.EXP_TABLE + 12 * level) - exp} pour le niveau suivant)"
            boost = s["stat_boosts"]   # (Attack, Sp. Atk., Defense, Sp. Def.: as stats)
            stat = (lambda k: str(s["stats"][k] + boost[k]) + (f" (dont +{boost[k]} par l'objet)" if boost[k] else ""))
            item = self.item_name(s["held_id"]) if s["held_flags"] & 1 else say(self.SUM_NONE)
            iq = s["iq"]
            out = (f"niveau {level} ; points d'expérience {exp}{nxt} ; PV {s['hp']}/{s['max_hp']} ; "
                   f"Attack / Defense {stat(0)} / {stat(2)} ; Sp. Atk. / Sp. Def. {stat(1)} / {stat(3)} ; "
                   f"objet tenu : {item} ; IQ {stars(self.rom_u16(self.SUM_IQ, max(0, min(99, iq // 10))))} ({iq})")
            if not s["is_leader"]:
                out += f" ; Tactics : {say(self.rom_u16(self.SUM_TACTIC, s['tactic']))}"
            return head + out
        if kind == 3:
            types = [say(self.rom_u16(self.SUM_TYPE, t)) for i, t in enumerate(s["types"]) if t or not i]
            abil = [say(self.rom_u16(self.SUM_ABILITY, t)) for i, t in enumerate(s["abilities"]) if t or not i]
            return head + f"type : {' / '.join(types)} ; capacité(s) spéciale(s) : " + " / ".join(abil)
        if kind == 5:
            area = spec[0x16]
            lang = self.u(self.Q_LANG)
            cat = struct.unpack("<I", self.rom_read(self.SUM_CATEGORY + 0x44C * lang + 4 * (self.rom_u16(self.SUM_CAT_INDEX, sp) - 1), 4))[0]
            cat = " ".join(self.clean(self.c_string(cat)).split()) if 0x08000000 <= cat < 0x0A000000 and lang < 5 else ""
            kind_line = re.sub(r"\$m0", cat, say(504)) if cat else ""
            return head + (f"espèce : {species} ; Friend Area : {self.clean(self.string_id(self.FRIEND_AREA_NAME + area)).strip()} ; "
                           f"a rejoint l'équipe à : {say(self.rom_u16(self.SUM_PLACE, 2 * s['joined_at']))}"
                           + (f" ; {kind_line}" if kind_line else "") + f" ; taille : {stars(self.rom_u16(self.SUM_SIZE, spec[9]))}")
        if kind == 1:
            first, st = s["status_first"] - 1, s["statuses"]
            rows = [say(self.rom_u16(self.SUM_STATUS, st[k])) for k in range(first, first + 10) if 0 <= k < 12 and st[k]]
            if not rows:
                return head + say(509)
            row = self.u(self.SUM_IQ_ROW, 2)
            return (head + "statut(s) : " + " / ".join(f"{n + 1}) {r}" for n, r in enumerate(rows))
                    + (" ; petit menu ouvert sur un statut (lequel : lis l'image) : Info (\"a\" pour valider, \"b\" pour revenir)"
                       if sub else f" (le curseur est sur {row + 1}) {rows[row]} : \"a\" : Info)" if row < len(rows) else ""))
        if kind == 4:
            iq, first, on = s["iq"], s["iq_first"] - 1, s["iq_skills_on"]
            least = struct.unpack("<24i", self.rom_read(self.SUM_IQ_MIN, 96))
            skills = [k for k in range(1, 24) if least[k] <= iq]
            shown = [skills[k] for k in range(first, first + 10) if 0 <= k < len(skills)]
            if not shown:
                return head + say(510)
            rows = [" ".join(self.clean(self.string_id(self.IQ_NAME + k)).split()) + " ★" * bool(on >> k & 1) for k in shown]
            row = self.u(self.SUM_IQ_ROW, 2)
            if sub:   # (its small menu: the cursor's row is then the menu's)
                return (head + "compétences IQ (★ = active) : " + " / ".join(f"{n + 1}) {r}" for n, r in enumerate(rows))
                        + " ; petit menu ouvert sur une compétence (laquelle : lis l'image) : 1) Switch (l'active ou la "
                        "désactive) / 2) Info" + f" (le curseur est sur {row + 1})" * (row < 2)
                        + " : press \"down\" / \"up\" pour le déplacer, \"a\" pour valider, \"b\" pour revenir")
            return (head + "compétences IQ (★ = active) : " + " / ".join(f"{n + 1}) {r}" for n, r in enumerate(rows))
                    + (f" (le curseur est sur {row + 1}) {rows[row]} : press \"down\" / \"up\" pour le déplacer, \"a\" : "
                       "Switch (l'active ou la désactive) / Info)" if row < len(rows) else ""))
        return head + "(à lire sur l'image)"

    def win_box(self, n):
        """(x, y, width, height) of the game's window n (pmd-red's WindowTemplate, RED_WINDOW, at WINDOWS)."""
        a = self.WINDOWS + RED_WINDOW.size * n
        return tuple(self.struct_field(RED_WINDOW, a, f) for f in ("x", "y", "width", "height"))

    def menu_input(self, a, *names):
        """The fields `names` of the MenuInputStruct (RED_MENU_INPUT) at `a`, as `u` reads them."""
        return tuple(self.struct_field(RED_MENU_INPUT, a, f) for f in names)

    def window_is(self, win, template):
        """The game's window `win` has the x, y, width of the template (u16 each) at `template`."""
        return self.win_box(win)[:3] == tuple(self.u(template + 2 * i, 2) for i in range(3))
    # Felicity Bank: its work BANK (0 away from it), its state +4 (8 "Deposit?", 11 "Withdraw?": a number to choose),
    # the number at +0x84 (s32: the value, its most, its least) and the digit the cursor is on (0 = the units) in the
    # byte +0xA8 (up / down change it; left goes to the next digit up, from the highest back to the units)
    BANK, BANK_NUMBER, BANK_DIGIT = 0x0203D2E0, 0x84, 0xA8
    DIGITS = ("unités", "dizaines", "centaines", "milliers", "dizaines de milliers", "centaines de milliers", "millions")

    def recruit(self, k):
        """(name, species) of the recruited Pokémon k (RED_RECRUIT)."""
        p = self.u(self.RECRUITS)
        if not self.ok(p) or not 0 <= k < 420:
            return "?", "?"
        a = p + RED_RECRUIT.size * k
        o = a + RED_RECRUIT.offset("name") - self.BASE
        name = self.clean(self.ram()[o:o + 10].tobytes().split(b"\0")[0]).strip()
        return name, self.species(self.struct_field(RED_RECRUIT, a, "species_num"))

    def bank_number(self):
        """The bank's number to choose, a line; "" when none is asked."""
        b = self.u(self.BANK)
        if not self.ok(b) or self.u(b + 4) not in (8, 11):
            return ""
        v, most, least = (struct.unpack("<i", self.ram()[b + o - self.BASE:b + o + 4 - self.BASE].tobytes())[0]
                          for o in (self.BANK_NUMBER, self.BANK_NUMBER + 4, self.BANK_NUMBER + 8))
        digit = self.u(b + self.BANK_DIGIT, 1)
        if not (0 <= least <= v <= most <= 9999999 and digit < len(self.DIGITS)):
            return ""
        return (f"nombre à choisir (Felicity Bank, {'à déposer' if self.u(b + 4) == 8 else 'à retirer'}) : {v} (de {least} à {most} ; "
                f"le curseur est sur le chiffre des {self.DIGITS[digit]} ; press \"up\" / \"down\" change ce chiffre, \"left\" / "
                "\"right\" passe à un autre chiffre, \"a\" pour valider, \"b\" pour annuler)")
    # the Kecleons' work (0 away from them); their goods (GOODS, WARES: bulk items); the items' data (ROM, pmd-red's
    # ItemDataEntry, RED_ITEM_DATA: buy price, sell price, for one of a stack); the missions (pmd-red's WonderMail,
    # RED_MISSION: type, dungeon, floor, client, target, item, reward type, reward item...) on the Bulletin Board and
    # in the Job List (8 each; the lists hold the slots shown, a byte each, at +0); the game's strings: a dungeon's
    # name DUNGEON_NAME + dungeon, a mission's objective by its type ("%s" the target or the item)
    KECLEON, ITEM_DATA = 0x0203D2EC, 0x085B0950
    MISSIONS, JOBS, DUNGEON_NAME = 0x0203B508, 0x0203B5A8, 720
    OBJECTIVE = {0: 2986, 1: 2987, 2: 2988, 3: 2984, 4: 2985, 6: 2989}
    items_data = None

    def menu_labels(self, items):
        """The texts of a menu's 12-byte items (as Q_ITEMS'); [] when they do not look like a menu's."""
        if not (self.ok(items) or 0x08000000 <= items < 0x0A000000):
            return []
        out = []
        for k in range(12):
            a = items + RED_MENU_ITEM.size * k
            it = RED_MENU_ITEM.read(self.rom_read(a, RED_MENU_ITEM.size) if a >= 0x08000000 else
                                    self.ram()[a - self.BASE:a - self.BASE + RED_MENU_ITEM.size].tobytes())
            text, sid = it["text"], it["string_id"]
            if not text:
                break
            if not (text == self.Q_BY_ID or self.ok(text) or 0x08000000 <= text < 0x0A000000):
                return []
            s = self.clean(self.string_id(sid & 0xFFFF) if text == self.Q_BY_ID else self.c_string(text))
            s = s.replace("\n", " ").strip().lstrip("*").strip()
            if not s or not s.isprintable():
                return []
            out.append(s)
        return out

    def live_menus(self):
        """[(address, labels, row)] of the choice menus waiting for a choice."""
        w = np.frombuffer(self.ram().tobytes(), "<u4")
        n = len(w) - 0x14
        out = []
        for i in np.flatnonzero((w[0x10:0x10 + n] == 0xFFFFFFFF) & (w[0x11:0x11 + n] == 0xFFFFFFFF)
                                & ((w[0x12:0x12 + n] & 0xFF) == 1)).tolist():
            a = self.BASE + 4 * i
            labels, row = self.menu_labels(int(w[i])), self.u(a + 0x28, 2)
            if labels and row < len(labels):
                out.append((a, labels, row))
        return out

    def item_name(self, n):
        return re.sub("^‡.", "", self.item(n))   # (a TM's or an orb's picture first)

    def item_descs(self):
        """Item name -> its description in the language the game is played in (the window's bag bubble): ITEM_DESCS,
        a word per language to a pointer per item, the texts in the ROM. `desc_tongue` says which language ("F",
        "E"; None for the three others). {} while the table is not there (the title screen)."""
        n = min(self.u(self.Q_LANG), 4)
        if getattr(self, "_descs_of", None) != n or not self._descs:
            out, p = {}, self.u(self.ITEM_DESCS + 4 * n)
            for k in range(1, 240) if 0x08000000 <= p < 0x0A000000 else ():
                a = struct.unpack("<I", self.rom_read(p + 4 * k, 4))[0]
                raw = self.c_string(a).replace(b"#n", b" ").replace(b"\n", b" ") if 0x08000000 <= a < 0x0A000000 else b""
                text = " ".join(self.clean(raw).replace("$i0", "").split())
                if text and self.item_name(k):
                    out.setdefault(self.item_name(k), text)
            self._descs_of, self._descs, self.desc_tongue = n, out, {0: "E", 2: "F"}.get(n)
        return self._descs

    def item_price(self, n, number, sell=False):
        if self.items_data is None:
            self.items_data = self.rom_read(self.ITEM_DATA, RED_ITEM_DATA.size * 256)
        f = RED_ITEM_DATA.fields["sell_price" if sell else "buy_price"]
        at = RED_ITEM_DATA.size * n
        one = f.decode(self.items_data, at) if at + f.offset + f.size <= len(self.items_data) else 0
        return one * number if number > 1 else one

    def dungeon_name(self, d):
        return self.clean(self.string_id(self.DUNGEON_NAME + 2 * d)).strip() or f"donjon {d}"

    # a mission's title, rank and reward as the game makes them (2026-11-19, European ROM; disassembled: 0x0803DDDC
    # picks the kind of text, 0x0803E160 writes the title, 0x0803E7F0.. the Info page's two lines, 0x0803EE6C the
    # reward, 0x080967C0 the difficulty). v = (seed + dungeon) & 0xFF: a "Help me" mission's title is M_HELP[v % 15], a
    # "Find" one's M_FIND[v % 10] (%s the target), an escort's M_ESCORT[v & 3]; finding / delivering an item "One %s
    # wanted!" / "Deliver one %s." (M_ITEM_TITLE); the byte +2 makes special ones (1..3 Mankey's, Smeargle's,
    # Medicham's (M_SPECIAL); 5, 6 the item ones; 7 a child (M_CHILD: client and target as listed), 8 a friend
    # (M_FRIEND: the pair either way, its own title), 9 a love (M_LOVE); 4 a text kept in RAM: special4_text). The Info
    # page's lines: Help me M_HELP_INFO[v % 13] (%s the client), M_HELP_INFO2[w % 13], w = (seed + floor) & 0xFF; Find
    # M_FIND_INFO[v % 45] (%s the target), M_FIND_INFO2[w % 10]. Difficulty: the byte (ROM) at the dungeon's table
    # (pointers at M_DIFF, floors at M_FLOORS: 1 past them) + floor, 2 more for an escort, at most 15; the rank
    # RANKS[min(difficulty // 2, 6)]; money rewards (+0x11 = 0 or 1: 100, 5 or 6: 200) x (rank + 1), "+ ?" for 1, 3,
    # 6, 8; an item (+0x12) for 2, 3, 7, 8; a Friend Area (+0x13) for 9. Checked on the board's 5 missions and their
    # Info pages (titles, rank E, "100 Poké", "100 Poké + ?", the descriptions).
    M_HELP, M_FIND, M_ESCORT, M_ITEM_TITLE = (0x081B4DE8, 15), (0x081B4E3A, 10), (0x081B50CC, 4), {3: 2968, 4: 2969}
    M_SPECIAL, M_CHILD_TITLE, M_LOVE_TITLE = {1: 2972, 2: 2973, 3: 2974}, 2970, 2971
    M_CHILD, M_FRIEND, M_LOVE = (0x081B4EBC, 21, 8), (0x081B4F64, 45, 8), (0x081B46B0, 6, 4)
    M_HELP_INFO, M_HELP_INFO2, M_FIND_INFO, M_FIND_INFO2 = (0x081B4E06, 13), (0x081B4E20, 13), (0x081B4E4E, 45), (0x081B4EA8, 10)
    M_DIFF, M_FLOORS, RANKS = 0x08219D90, 0x082194B4, ("E", "D", "C", "B", "A", "S", "★")
    # the Info page's work (0 while it is closed): it keeps the text's pointers to the mission (+8 its dungeon, +0x58
    # the mission) somewhere in its first 0x200 bytes
    MISSION_INFO = 0x0203D3DC
    # (2026-11-19, disassembled 0x0803DDDC, the Info page's 0x0803E470 and the place's 0x080960D4) The Info page's
    # description by kind: specials 1..3 the string M_SPECIAL_INFO + special; 5 / 6 M_ITEM_INFO (%s the item); 7 the
    # child pair's u16 +4 (M_CHILD); 8 the friend pair's u16 +6 (%s the target); 9 M_LOVE_INFO[v % 6] +
    # M_LOVE_INFO2[w % 6]; else an escort M_ESCORT_INFO[v % 20] + M_ESCORT_INFO2[w & 3] (%s the target), an item to
    # find / deliver M_GOODS_INFO[v % 22] + M_GOODS_INFO2[w % 22] (%s the item), "Find" and "Help me" as before; 4 a text
    # in RAM (special4_text). The place: "Near %s" (M_NEAR) around it for an item to find; the dungeon and floor written
    # with FLOOR_FMT[2 x language + (the dungeon's data byte +0 == 0)] (ROM: DUNGEON_DATA, 16 bytes a dungeon; +0 1
    # the floors go up "8F", 0 down "B4F"; the language Q_LANG: en "%s %dF" / "%s B%dF", de "E%d" / "U%d", fr "E. %d"
    # / "E. -%d", it "P. ...", es "N ..."). Checked against the screenshots: an escort, items to find / deliver, a love,
    # a child, a friend, Mankey's, Medicham's, specials 5 / 6 (missions written by a test cheat), "B4F" / "8F" / "20F".
    M_SPECIAL_INFO, M_ITEM_INFO, M_NEAR = 2979, {5: 2978, 6: 2979}, 2966
    M_ESCORT_INFO, M_ESCORT_INFO2 = (0x081B50D4, 20), (0x081B50FC, 4)
    M_LOVE_INFO, M_LOVE_INFO2 = (0x081B5104, 6), (0x081B5110, 6)
    M_GOODS_INFO, M_GOODS_INFO2 = (0x081B511C, 22), (0x081B5148, 22)
    DUNGEON_DATA, FLOOR_FMT = 0x08271D98, 0x08565C80
    # a special-4 mission's title and description are not in the ROM: accepting such a Wonder Mail (0x0802F524)
    # copies its texts (40 and 120 bytes) to the missions' block (the word M_SPECIAL4 points to it, 0x0203B4B8) at
    # +0x190 / +0x1B8; the board, the job list and the Info page show them from there (0x0809CE98 / 0x0809CEA8, called
    # by 0x0803DDDC). One pair for all special-4 missions. (2026-11-19, European ROM; checked with a mission and its
    # texts written by a test write: the board's row and the Info page show them.)
    M_SPECIAL4, M_SPECIAL4_TEXT = 0x0203E520, ((0x190, 40), (0x1B8, 120))

    def special4_text(self, k):
        """A special-4 mission's title (k = 0) or description (1), as the game keeps it in RAM; "" when unset."""
        p = self.u(self.M_SPECIAL4)
        off, n = self.M_SPECIAL4_TEXT[k]
        if not self.ok(p):
            return ""
        return re.sub(r"\s+", " ", self.clean(self.c_string(p + off)[:n])).strip()

    def dungeon_floor(self, d, floor):
        """The dungeon and the floor as the game writes them ("Thunderwave Cave B4F")."""
        lang = self.u(self.Q_LANG)
        if d < 64 and lang < 5:
            up = self.rom_read(self.DUNGEON_DATA + 16 * d, 1)[0]
            fmt = self.c_string(struct.unpack("<I", self.rom_read(self.FLOOR_FMT + 8 * lang + 4 * (up == 0), 4))[0])
            s = " ".join(self.clean(fmt).split())
            if s.count("%s") == 1 and s.count("%d") == 1 and s.index("%s") < s.index("%d"):
                return s.replace("%s", self.dungeon_name(d)).replace("%d", str(floor))
        return f"{self.dungeon_name(d)} étage {floor}"

    def mission_place(self, a):
        w = self.struct_at(RED_MISSION, a)
        place = self.dungeon_floor(w["dungeon"], w["floor"])
        if w["mission_type"] == 3 and w["special"] not in (1, 2, 3, 4, 7, 8, 9):   # (an item to find: "Near ...")
            near = " ".join(self.clean(self.string_id(self.M_NEAR)).split())
            place = near.replace("%s", place) if near.count("%s") == 1 else place
        return place

    def mission_lines(self, a):
        """The Info page's description (its lines, [] when not known)."""
        w = self.struct_at(RED_MISSION, a)
        kind, special = w["mission_type"], w["special"]
        v, x = ((w["seed"] + w[f]) & 0xFF for f in ("dungeon", "floor"))
        target, item = self.species(w["target_species"]), self.item_name(w["target_item"])
        say = (lambda sid, s="": re.sub(r"\s+", " ", self.clean(self.string_id(sid))).strip().replace("%s", s))
        two = (lambda t1, t2, s: [say(self.rom_u16(t1[0], v % t1[1]), s), say(self.rom_u16(t2[0], x % t2[1]), s)])
        if special in (1, 2, 3):
            return [say(self.M_SPECIAL_INFO + special)]
        if special in (5, 6):
            return [say(self.M_ITEM_INFO[special], item)]
        if special in (7, 8):
            pair = self.mission_pair(self.M_CHILD if special == 7 else self.M_FRIEND, a)
            return [say(self.rom_u16(pair, 2 if special == 7 else 3), target)] if pair else []
        if special == 9:
            return two(self.M_LOVE_INFO, self.M_LOVE_INFO2, target)
        if special == 4:
            text = self.special4_text(1)
            return [text] if text else []
        if kind == 2:
            return two(self.M_ESCORT_INFO, self.M_ESCORT_INFO2, target)
        if kind in (3, 4):
            return two(self.M_GOODS_INFO, self.M_GOODS_INFO2, item)
        if kind == 1:
            return two(self.M_FIND_INFO, self.M_FIND_INFO2, target)
        return two(self.M_HELP_INFO, self.M_HELP_INFO2, self.species(w["client_species"]))

    def rom_u16(self, at, k):
        return struct.unpack("<H", self.rom_read(at + 2 * k, 2))[0]

    def mission_rank(self, a):
        kind, d, floor = (self.struct_field(RED_MISSION, a, f) for f in ("mission_type", "dungeon", "floor"))
        diff = 1
        if d <= 0x3E and floor < self.rom_read(self.M_FLOORS + d, 1)[0]:
            diff = self.rom_read(struct.unpack("<I", self.rom_read(self.M_DIFF + 4 * d, 4))[0] + floor, 1)[0]
        return min(min(diff + 2 * (kind == 2), 15) // 2, 6)

    def mission_reward(self, a):
        w = self.struct_at(RED_MISSION, a)
        reward, gift, area = w["reward_type"], w["item_reward"], w["friend_area_reward"]
        if w["special"] in (1, 2, 3):
            return "???"
        money = {0: 100, 1: 100, 5: 200, 6: 200}.get(reward, 0) * (self.mission_rank(a) + 1)
        if reward in (0, 5):
            return f"{money} Poké"
        if reward in (1, 6):
            return f"{money} Poké + ?"
        if reward in (2, 3, 7, 8):
            return self.item_name(gift) + " + ?" * (reward in (3, 8))
        if reward == 9:
            return "Friend Area " + self.clean(self.string_id(self.FRIEND_AREA_NAME + area)).strip()
        return "(à lire sur l'image)"

    FRIEND_AREA_NAME = 1060

    def mission_pair(self, table, a):
        """The entry of a client / target table matching the mission (child: as listed; friend, love: either way)."""
        at, n, size = table
        client, target = (self.struct_field(RED_MISSION, a, f) for f in ("client_species", "target_species"))
        for k in range(n):
            e0, e1 = struct.unpack("<hh", self.rom_read(at + size * k, 4))
            if (e0, e1) == (client, target) or (table is not self.M_CHILD and (e1, e0) == (client, target)):
                return at + size * k
        return 0

    def mission_title_id(self, w, a):
        """mission_title's string id for the mission `w` (its fields) at `a`, by its special case, then its kind; None
        for special 4 (its title is the text special4_text gives)."""
        kind, special, d = w["mission_type"], w["special"], w["dungeon"]
        v = (w["seed"] + d) & 0xFF
        if special in self.M_SPECIAL:
            return self.M_SPECIAL[special]
        if special in (5, 6):
            return self.M_ITEM_TITLE[3 if kind == 3 else 4]
        if special == 4:
            return None
        if special == 7 and self.mission_pair(self.M_CHILD, a):
            return self.M_CHILD_TITLE
        if special == 8 and self.mission_pair(self.M_FRIEND, a):
            return self.rom_u16(self.mission_pair(self.M_FRIEND, a), 2)
        if special == 9 and self.mission_pair(self.M_LOVE, a):
            return self.M_LOVE_TITLE
        if special in (7, 8) or (special in (0,) or special > 9) and kind == 1:
            return self.rom_u16(self.M_FIND[0], v % self.M_FIND[1])
        if special == 9 or kind == 2:
            return self.rom_u16(self.M_ESCORT[0], v & 3)
        if kind in self.M_ITEM_TITLE:
            return self.M_ITEM_TITLE[kind]
        return self.rom_u16(self.M_HELP[0], v % self.M_HELP[1])

    def mission_title(self, a):
        """The mission's title as the board shows it; "" when not known."""
        w = self.struct_at(RED_MISSION, a)
        sid = self.mission_title_id(w, a)
        if sid is None:
            return self.special4_text(0)
        s = re.sub(r"\s+", " ", self.clean(self.string_id(sid))).strip()
        return s.replace("%s", self.item_name(w["target_item"]) if sid in self.M_ITEM_TITLE.values() else self.species(w["target_species"]))

    def mission(self, a):
        """A mission of the board or the job list, in a line."""
        w = self.struct_at(RED_MISSION, a)
        kind, d, floor = w["mission_type"], w["dungeon"], w["floor"]
        client, target, thing = w["client_species"], w["target_species"], w["target_item"]
        special = w["special"]
        obj = (6 if special in (1, 2, 3, 4) else (3 if kind == 3 else 4) if special in (5, 6) else 1 if special in (7, 8)
               else 2 if special == 9 else kind)
        sid = self.OBJECTIVE.get(obj)
        goal = self.clean(self.string_id(sid)).strip() if sid else ""
        goal = (goal or f"mission de type {kind}").replace("%s", self.species(target) if obj in (1, 2) else self.item_name(thing))
        title = self.mission_title(a)
        return (("« " + title + " » " if title else "") + f"{self.mission_place(a)} (rang {self.RANKS[self.mission_rank(a)]}) : "
                f"{goal} (client {self.species(client)} ; récompense : {self.mission_reward(a)})")

    def mission_info(self):
        """The mission's Info page ("Rescue Description") when it is open: a line; "" otherwise."""
        p = self.u(self.MISSION_INFO)
        if not self.ok(p) or p + 0x260 > self.BASE + self.LEN:
            return ""
        w = np.frombuffer(self.ram()[p - self.BASE:p - self.BASE + 0x260].tobytes(), "<u4")
        size = RED_MISSION.size
        first, last = self.MISSIONS, self.MISSIONS + size * 20
        a = next((int(w[i + 0x14]) for i in range(len(w) - 0x14)
                  if first <= w[i + 0x14] < last and (w[i + 0x14] - first) % size == 0 and w[i] == w[i + 0x14] + 4), 0)
        if not a:
            return ""
        lines = self.mission_lines(a)
        return ("page Infos de la mission (« Rescue Description », \"b\" pour revenir) : " + (f"« {' '.join(lines)} » ; " if lines else "")
                + self.mission(a) + " ; le code Wonder Mail est à lire sur l'image")

    def list_entries(self, kind, block, total):
        """(title, [entries]) of an open list."""
        money = self.money()
        if kind in ("goods", "wares"):
            base, n = self.GOODS if kind == "goods" else self.WARES
            out = []
            for k in range(n):
                g = self.struct_at(RED_BULK_ITEM, base + RED_BULK_ITEM.size * k)
                i, q = g["id"], g["quantity"]
                if i:
                    price = self.item_price(i, q)
                    out.append(f"{self.item_name(i)}{f' x{q}' if q > 1 else ''} : {price} Poké" + " (trop cher)" * (price > money))
            return ("Kecleon Shop" if kind == "goods" else "Kecleon Wares") + f", à acheter (argent porté : {money} Poké)", out
        if kind == "bag":
            sell = self.ok(self.u(self.KECLEON))
            out = []
            for k in range(self.BAG_SLOTS):
                it = self.struct_at(RED_ITEM, self.BAG + self.BAG_ITEM * k)
                f, q, i = it["flags"], it["quantity"], it["id"]
                if f & 1:
                    out.append(f"{self.item_name(i)}{f' x{q}' if q > 1 else ''}" + f" : {self.item_price(i, q, True)} Poké" * sell)
            store = self.ok(self.u(self.KANGASKHAN))
            return "le sac (Team Toolbox)" + ", à vendre à Kecleon (prix de vente)" * sell + ", à déposer chez Kangaskhan" * store, out
        if kind == "storage":
            ids = [self.u(block + 4 + k, 1) for k in range(min(total, 240))]
            return "Kangaskhan Storage, à retirer", [f"{self.item_name(i)} ({self.u(self.STORAGE + 2 * i, 2)})" for i in ids]
        if kind == "team":
            out = []
            for k in range(min(total, 50)):
                name, species = self.recruit(self.s16(block + 0x1A + 2 * k))
                out.append(name + (f" ({species})" if species != name else ""))
            return "les Pokémon de l'équipe", out
        if kind in ("moves", "remember", "iq"):
            who = self.u(block + {"moves": 8, "remember": 0, "iq": 4}[kind])
            name = self.recruit((who - self.u(self.RECRUITS)) // RED_RECRUIT.size)[0] if self.ok(who) and self.ok(self.u(self.RECRUITS)) else "?"
        if kind == "iq":
            bits = self.u(who + self.IQ_BITS) if self.ok(who) else 0
            return (f"les compétences IQ de {name} (★ = active ; \"a\" sur l'une : Switch l'active ou la désactive, Info)",
                    [" ".join(self.clean(self.string_id(self.IQ_NAME + i)).split()) + " ★" * bool(bits >> i & 1)
                     for i in (self.u(block + 8 + k, 1) for k in range(min(total, 24)))])
        if kind == "remember":
            return (f"les attaques que {name} peut se rappeler (Gulpin : \"a\" sur l'une : Remember / Info ; gratuit)",
                    [self.move(self.u(block + 8 + 2 * k, 2)) for k in range(min(total, 100))])
        if kind == "moves":
            mode, moves = self.u(block, 1), self.u(block + 0x10)
            out = []
            for k in range(min(total, 5 if mode == 2 else 4)):
                mv = moves + RED_MOVE.size * k
                flags, mid = (self.struct_field(RED_MOVE, mv, "flags"), self.struct_field(RED_MOVE, mv, "id")) if self.ok(moves) else (0, 0)
                pp = self.move_pp(mid)
                out.append(self.move(mid) + f" (PP {pp}/{pp})" * bool(pp) + " (liée à la précédente)" * bool(flags & 2)
                           + " (l'attaque à se rappeler)" * (k == 4) if flags & 1 else "?")
            if mode == 2:
                ask = " ".join(self.clean(self.string_id(self.GULPIN_FORGET)).split())
                return (f"les attaques de {name} (Gulpin : « {ask} » : \"a\" sur celle à oublier (Forget / Info), la 5e "
                        "est celle à se rappeler ; \"b\" y renonce)"), out
            gulpin = ("" if mode != 1 or not self.ok(self.u(self.GULPIN)) else " (Gulpin : press \"r+a\" lie l'attaque du curseur à la "
                      "précédente ou l'en délie, \"select\" pour valider les liens)")
            return f"les attaques de {name}{gulpin}", out
        if kind in ("board", "jobs"):
            base = self.MISSIONS if kind == "board" else self.JOBS
            slots = [self.u(block + k, 1) for k in range(min(total, 8))]
            return (("Bulletin Board (missions à prendre)" if kind == "board" else "Job List (missions prises)"),
                    [self.mission(base + RED_MISSION.size * s) for s in slots if s < 8])
        if kind == "friend_areas":
            mode, out = self.u(block + 0x3C), []
            for i in (self.u(block + k, 1) for k in range(min(total, self.FA_AREAS))):
                n, places, _ = self.friend_area_count(i)
                if mode == 2:
                    price = self.friend_area_price(i)
                    out.append(f"{self.friend_area_name(i)} : {price} Poké, {places} places" + " (trop cher)" * (price > money))
                else:
                    out.append(self.friend_area_name(i) + (f" ({n}/{places})" if self.u(self.FA_OWNED + i, 1) else
                                                           " (l'équipe ne l'a pas)"))
            return self.FA_LISTS.get(mode, "les Friend Areas") + f" (argent porté : {money} Poké)" * (mode == 2), out
        if kind == "species":
            return ("les Pokémon (Wigglytuff, « Which Pokémon would you like to check? » : il dit dans quelle Friend Area "
                    "chacun vit)", [self.species(self.s16(block + 0xC + 2 * k)) for k in range(min(total, 450))])
        return "les donjons", [self.dungeon_name(self.u(block + 2 * k, 2)) for k in range(min(total, 90))]

    # the travel map (2026-11-19, European ROM; the base's west edge: "Where would you like to go?"). Its work's
    # pointer WORLD_MAP (the block stays allocated once the map is closed: the map is open while no ground place is
    # read and its base's node is shown); WM_NODES places ("nodes") of 0x50 bytes at +WM_NODE: +0 shown (a byte), +2
    # the node one press goes to, an s16 per direction (WM_WAYS' order; -1 none); the node the player is on (s32) at
    # +WM_AT. A node's name is the game's string WM_NAME + node ("Plains", "Volcano"...; WM_BASE the base, named
    # TEAM_BASE with $t the team's name, kept at TEAM_NAME). A on a node opens its list ("Where would you like to go?":
    # the node's Friend Areas the team has, ids a byte each at +WM_LIST, their count (s32) at +WM_LIST + 0xC, the list's
    # cursor (a MenuInputStruct) at +WM_LIST + 0x10; a Friend Area's name is the string FRIEND_AREA + id, 0 the base).
    # The game's windows (WINDOWS: 0x18 bytes each, x y w h u16 at +8): the first is the node's name box at the bottom
    # (x 7, y 17, or y 1 when the player is low on the map; 21 x 2 tiles) on the map, the list's (x 7, y 2) while it
    # is open. Found by the node's number in RAM (27 then 2
    # after "up"), the pointer to its block, and the code that moves the player on the map (0x08010410).
    WORLD_MAP, WM_NODE, WM_AT, WM_NODES, WM_BASE, WM_NAME, WM_LIST = 0x0203D1A4, 0x4018, 0x4A18, 28, 27, 3271, 0x4DEC
    FRIEND_AREA, TEAM_NAME, TEAM_BASE, WINDOWS = 1060, 0x0203AC88, 3310, 0x0202CFD0
    WM_WAYS = ("down", "down+right", "right", "up+right", "up", "up+left", "left", "down+left")

    def team_name(self):
        o = self.TEAM_NAME - self.BASE
        s = self.clean(self.ram()[o:o + 10].tobytes().split(b"\0")[0]).strip()
        return s if s.isprintable() else ""

    def node_name(self, n):
        """A travel map node's name ("Plains"; the base: "Pokémon Team Base", with the team's name)."""
        if n == self.WM_BASE:
            return re.sub(r"\s+", " ", self.clean(self.string_id(self.TEAM_BASE)).replace("$t", self.team_name())).strip()
        return self.clean(self.string_id(self.WM_NAME + n)).strip() or f"lieu {n}"

    def travel_map(self):
        """The travel map when it is on screen: (node, {way: node}, None, 0) on the map, (node, {}, [Friend Area ids], row)
        while a node's list is open; None otherwise."""
        b = self.u(self.WORLD_MAP)
        if not self.ok(b) or b + self.WM_LIST + 0x40 > self.BASE + self.LEN or self.io(self.GM_PTR):
            return None
        at, node = self.u(b + self.WM_AT), b + self.WM_NODE
        if not (0 <= at < self.WM_NODES and self.u(node + 0x50 * at, 1) and self.u(node + 0x50 * self.WM_BASE, 1)):
            return None
        x, y, w, h = self.win_box(0)
        if (x, w, h) == (7, 21, 2) and y in (1, 17):   # (the name box: at the top when the player is low on the map)
            ways = {}
            for k, way in enumerate(self.WM_WAYS):
                n = self.s16(node + 0x50 * at + 2 + 2 * k)
                if 0 <= n < self.WM_NODES and self.u(node + 0x50 * n, 1):
                    ways[way] = n
            return at, ways, None, 0
        count, (row,) = self.u(b + self.WM_LIST + 0xC), self.menu_input(b + self.WM_LIST + 0x10, "menu_index")
        if (x, y) == (7, 2) and h > 2 and 0 < count <= 8 and row < count:
            return at, {}, [self.u(b + self.WM_LIST + k, 1) for k in range(count)], row
        return None

    # Friend Areas (2026-11-19, European ROM; the travel list's rows "Beau Plains ( 0/11)": 0x08011E24 writes them with
    # the text "$i0 ($v02/$v12)" at 0x081ADF58, the numbers from 0x08098774). FA_DATA (ROM): 8 bytes an area (0 none,
    # FA_AREAS in all): its places (s16 +0), +2 0 when Wigglytuff sells it, 1 when he sells it later in the story
    # (0x080029D8(6)), 2 / 3 not sold; its price (s32 +4). The team has an area when its byte at FA_OWNED + id is set.
    # The recruited Pokémon (RECRUITS, 0x58 bytes each) are kept by Friend Area: an area owns as many slots as its
    # places, after the slots of the areas before it (413 in all); a slot is used when bit 0 of its byte +0 is set.
    # The leader (byte +2 set) and the partner (joined at FA_PARTNER, byte +4) live there without being counted: a
    # place less each (the partner counts when the travel map's byte +WM_PARTNER is set). A Friend Area visited on
    # foot is the level FA_LEVEL + id, whose place is FA_PLACE ("Friend Areas"; the byte 0x02023240 holds the id there).
    # Wigglytuff Club (the square's stall at 98,37 facing up; open from SCENARIO_MAIN 8: script variables at 0x02000A88
    # + the offset (s16 +4) of their 16-byte descriptors at 0x080BD5EC, SCENARIO_MAIN the bytes 0x02000AF8 / +1):
    # its Friend Area list's block (LISTS: pointer 0x0203D35C, 0 closed) has the ids a byte each at +0 and its kind at
    # +0x3C (2 Buy: the areas not had that he sells; 1 the team's; 0 all); "Check" lists the species seen (pointer
    # 0x03001B5C in IWRAM: their count at +8, an s16 each from +0xC, the cursor at +0x35C). Both blocks outlive their
    # window (a purchase's song and talk): the game's window whose number is at LIST_WINDOW[kind] has a width then.
    # A Friend Area's Info (its Buy / Info menu): pointer FA_INFO (0 closed): the area (u16 +0xC), the species that
    # live there (s16 each from +0xE, their count at +0x70), its window's number at +0x74; its description is the
    # string FA_DESC + id; a species is shown "???" until seen (bit species % 32 of the word 4 + 4 x (species // 32)
    # bytes after where SEEN points: 0x0809E25C, also "Check"'s test).
    LIST_WINDOW = {"friend_areas": 0x74, "species": 0x390}
    FA_INFO, FA_DESC, SEEN = 0x0203D368, 1118, 0x0203E528
    FA_DATA, FA_AREAS, FA_OWNED, FA_PARTNER, FA_LEVEL, FA_PLACE, WM_PARTNER = 0x08272AF8, 58, 0x0203ACA0, 0x41, 105, 9, 0x4A2C
    FA_LISTS = {2: "Wigglytuff Club, les Friend Areas à acheter", 1: "les Friend Areas de l'équipe", 0: "les Friend Areas"}
    fa_data = None

    def friend_area_name(self, area):
        return self.clean(self.string_id(self.FRIEND_AREA + area)).strip() or f"Friend Area {area}"

    def friend_area_price(self, area):
        if self.fa_data is None:
            self.fa_data = self.rom_read(self.FA_DATA, 8 * self.FA_AREAS)
        return struct.unpack_from("<i", self.fa_data, 8 * area + 4)[0] if 0 < area < self.FA_AREAS else 0

    def friend_area_count(self, area, partner=False):
        """(the Pokémon living there, its places, [their slots in the recruited Pokémon]) of a Friend Area, as the
        game counts them (0x08098774)."""
        rec = self.u(self.RECRUITS)
        if not (0 < area < self.FA_AREAS and self.ok(rec)):
            return 0, 0, []
        if self.fa_data is None:
            self.fa_data = self.rom_read(self.FA_DATA, 8 * self.FA_AREAS)
        caps = [max(struct.unpack_from("<h", self.fa_data, 8 * a)[0], 0) for a in range(self.FA_AREAS)]
        first, places = sum(caps[:area]), caps[area]
        size = RED_RECRUIT.size
        raw = self.ram()[rec + size * first - self.BASE:rec + size * (first + places) - self.BASE].tobytes()
        living = []
        for k in range(min(places, len(raw) // size)):
            r = RED_RECRUIT.read(raw, size * k)
            if r["flags"] & 1:
                if r["is_team_leader"] or not partner and r["dungeon_location"] == self.FA_PARTNER:
                    places -= 1
                else:
                    living.append(first + k)
        return len(living), places, living

    def friend_area_people(self, slots):
        """"Piafou (Roucool), Ratty (Rattata)": the recruited Pokémon in those slots."""
        out = []
        for k in slots:
            name, species = self.recruit(k)
            out.append(name + (f" ({species})" if species != name else "") if name else species)
        return ", ".join(out)

    def friend_area_info(self):
        """Wigglytuff's Info page of a Friend Area: its line, "" when it is not on screen."""
        b = self.u(self.FA_INFO)
        if not self.ok(b):
            return ""
        area, n, win = self.u(b + 0xC, 2), self.u(b + 0x70), self.u(b + 0x74)
        if not (0 < area < self.FA_AREAS and n <= 49 and win < 4 and self.win_box(win)[2]):
            return ""
        seen, who = self.u(self.SEEN), []
        for k in range(n):
            s = self.s16(b + 0xE + 2 * k)
            known = 0 <= s < 0x400 and self.ok(seen) and self.u(seen + 4 + 4 * (s >> 5)) >> (s & 31) & 1
            who.append(self.species(s) if known else "???")
        desc = " ".join(self.clean(self.string_id(self.FA_DESC + area)).split())
        return (f"fenêtre d'informations de la Friend Area « {self.friend_area_name(area)} » : {desc} ; ses habitants ({n}) : "
                + ", ".join(who) + " (??? : pas encore vu ; \"b\" pour la fermer)")

    def friend_area_lines(self):
        """In a Friend Area on foot: its line (count, residents); [] elsewhere."""
        level = self.level()
        area = level - self.FA_LEVEL
        if not (0 < area < self.FA_AREAS and level < 300
                and struct.unpack("<h", self.rom_read(self.LEVELS + 12 * level + 2, 2))[0] == self.FA_PLACE):
            return []
        n, places, living = self.friend_area_count(area)
        return [f"Friend Area {self.friend_area_name(area)} ({n}/{places} : Pokémon qui y vivent / places ; le chef et le "
                "partenaire n'y comptent pas) : " + (f"y vivent {self.friend_area_people(living)}" if living else
                                                    "personne n'y vit encore")]

    @staticmethod
    def way_step(way):
        """("down+left" ->) (-1, 1)."""
        return (("right" in way) - ("left" in way), ("down" in way) - ("up" in way))

    def travel_lines(self):
        """The travel map's line (state, text, goto), [] when it is not on screen."""
        tm = self.travel_map()
        if tm is None:
            return []
        at, ways, areas, row = tm
        here = self.node_name(at)
        if areas is None:
            return [f"carte des voyages à l'écran (« Where would you like to go? ») : tu es sur {here} ; "
                    + (" / ".join(f"{way} (walk {self.way_step(way)[0]} {self.way_step(way)[1]}) vers {self.node_name(n)}"
                                  for way, n in ways.items()) or "aucune direction")
                    + " (walk dx dy y va, diagonales comprises ; un press d'une diagonale ne marche pas : le jeu lit sa "
                    "première touche seule ; \"a\" ouvre la liste des endroits où aller depuis ce lieu ; \"b\" ramène à la base)"]
        partner = bool(self.u(self.u(self.WORLD_MAP) + self.WM_PARTNER, 1))
        names, people = [], []
        for i in areas:   # (a Friend Area's count as the game shows it: Pokémon living there / places)
            n, places, living = self.friend_area_count(i, partner) if i else (0, 0, [])
            names.append(self.node_name(self.WM_BASE) if i == 0 else f"{self.friend_area_name(i)} ({n}/{places})")
            people.append("" if i == 0 else f", où vivent {self.friend_area_people(living)}" if living else
                          ", où personne ne vit encore")
        return [f"liste à l'écran : « Where would you like to go? » depuis {here}"
                + " (Friend Areas : Pokémon qui y vivent / places)" * any(areas) + " : "
                + " / ".join(f"{k + 1}) {s}" for k, s in enumerate(names))
                + f" (le curseur est sur {row + 1}) {names[row]}{people[row]} : press \"down\" / \"up\" pour le déplacer, "
                "\"a\" pour y aller, \"b\" pour revenir à la carte)"]

    # the title menu's save window (Continue, Delete Save Data; 2026-11-19, European ROM; disassembled: 0x0803BB28
    # opens it, 0x0803BD84 writes its values, 0x0803BCF4 takes the answer, 0x0803BCC8 closes it): its work LOAD_SCREEN
    # (0 closed): the kind u32 +0 (LOAD_KINDS: 7 Continue, "Resuming saved adventure." or "Resuming from quicksave."; 6
    # "Quit awaiting rescue?"; 8 Delete Save Data, "Your saved data will be deleted."; 9 its second question, "Are you
    # sure you want to delete all of your saved data?"), three MenuStructs 0xCC bytes apart from +0x84 (the window's,
    # the question's: its items are the question's two lines, string ids; the Yes / No menu, read as any menu), the
    # window's values as the game wrote them (0x24 bytes each from +LOAD_VALUES: team, name, location, play time,
    # adventures, helper; the labels "Team:"... are the strings LOAD_LABEL + k). Where the game takes them: the team's
    # name (0x0809801C), the leader's name (the recruit 0x0809308C gives, +0x4C), the place the save was made in
    # (0x0809F134; "Location unknown." in some dungeon cases), the play time (0x0809B0D4 on the word 0x0203E50C,
    # "%d:%02d:%02d"), the adventures (0x0809D83C), the helper (the rescuer's name and species, else "-----").
    LOAD_SCREEN, LOAD_VALUES, LOAD_LABEL = 0x0203D484, 0x394, 1965
    LOAD_KINDS = {7: "Continue : reprendre l'aventure sauvegardée", 6: "Continue : cesser d'attendre un secours",
                  8: "Delete Save Data : effacer la sauvegarde", 9: "Delete Save Data, seconde question : Yes efface "
                  "toute la sauvegarde, définitivement"}

    def load_screen(self):
        """The title menu's save window (Continue / Delete Save Data) when it is open: a line; "" otherwise."""
        b = self.u(self.LOAD_SCREEN)
        if not self.ok(b) or b + self.LOAD_VALUES + 6 * 0x24 > self.BASE + self.LEN:
            return ""
        kind = self.u(b)
        if kind not in self.LOAD_KINDS:
            return ""
        ask = " ".join(self.menu_labels(self.u(b + 0x84 + 0xCC)))
        say = (lambda sid: " ".join(self.clean(self.string_id(sid)).split()))
        vals = []
        for k in range(6):
            # (a quicksave's team: "？？？？", Shift-JIS question marks, shown "????")
            v = " ".join(self.clean(self.c_string(b + self.LOAD_VALUES + 0x24 * k)).replace("？", "?").split())
            vals.append(f"{say(self.LOAD_LABEL + k) or '?'} {v or '?'}")
        return (f"fenêtre de la sauvegarde à l'écran ({self.LOAD_KINDS[kind]}) : " + (f"« {ask} » ; " if ask else "")
                + " ; ".join(vals) + " (réponds avec le menu Yes / No)")

    def menu_lines(self):
        """Outside a dungeon, the menus open (the question with a dialogue box aside: see choices): a line each."""
        if self.dungeon():
            return []
        out = self.travel_lines() or [s for s in [self.friend_area_info(), self.move_info(), self.iq_info(), self.summary_info()] if s]
        if out:   # (nothing else is open with it)
            return out
        number = self.bank_number()
        if number:
            out.append(number)
        save = self.load_screen()
        if save:   # (the title menu's save window: its question and values, before its Yes / No)
            out.append(save)
        for kind, ptr, at in self.LISTS:
            b = self.io(ptr) if ptr >> 24 == 3 else self.u(ptr)
            if not self.ok(b):
                continue
            if kind in self.GULPIN_LISTS and (self.u(b + at) >= 4 or not self.window_is(self.u(b + at), b + at + RED_MENU_INPUT.size)
                                              or kind == "team" and (self.u(0x0203D34C) or self.u(0x0203D350) or self.u(0x0203D318))):
                continue   # (under a dialogue, or the team's under the moves' or Remember's list)
            if kind in self.LIST_WINDOW:   # (its window, one of the game's 4 at WINDOWS: closed while the block stays)
                win = self.u(b + self.LIST_WINDOW[kind])
                if win >= 4 or not self.win_box(win)[2]:
                    continue
            row, on_page, per, page, pages, total = self.menu_input(
                b + at, "menu_index", "curr_page_entries", "entries_per_page", "curr_page", "pages_count", "total_entries_count")
            if not (0 < per <= 16 and page < max(pages, 1) and row < max(on_page, 1)
                    and total <= (450 if kind == "species" else 100)):
                continue
            title, entries = self.list_entries(kind, b, total)
            shown = entries[page * per:page * per + per]
            if not shown:
                continue
            out.append(f"liste à l'écran : {title}" + (f", page {page + 1}/{pages} (\"left\" / \"right\" : page)" if pages > 1 else "")
                       + " : " + " / ".join(f"{k + 1}) {e}" for k, e in enumerate(shown))
                       + (f" (le curseur est sur {row + 1}) {shown[row].split(' : ')[0]} : press \"down\" / \"up\" pour le déplacer, "
                          "\"a\" pour choisir, \"b\" pour revenir)" if row < len(shown) else ""))
        info = self.mission_info()
        if info:   # (in front of the board's or the job list's rows and menu)
            return [info]
        asked = self.choices()
        for a, labels, row in self.live_menus():
            if a == self.Q_ITEMS and asked:
                continue   # (the question of the dialogue box: message_head gives it)
            out.append("menu à l'écran : " + " / ".join(f"{k + 1}) {s}" for k, s in enumerate(labels))
                       + f" (le curseur est sur {row + 1}) {labels[row]} : press \"down\" / \"up\" pour le déplacer, \"a\" pour "
                       "valider, \"b\" pour revenir)")
        return out

    def player_held(self):
        """Outside a dungeon, the player's actor runs a script (2026-11-19: its s16 +0x5C is -1 while the player is free,
        0 in a scene of the story, 2 while talking to someone; the script's pointers follow at +0x60): True / False;
        True too with no actors at all (between two places: a dungeon's title card on the way to Thunderwave Cave had
        neither actors nor a ground map for ~5 s); None in a dungeon or when not read."""
        if self.dungeon():
            return None
        ptr, n, lay = self.LIVES   # (RED_GROUND_LIVE)
        base = self.io(ptr)
        if not base:
            return True
        if not self.ok(base) or base + n * lay.size > self.BASE + self.LEN:
            return None
        for k in range(n):
            a = self.struct_at(lay, base + lay.size * k)
            if a["id"] != -1 and a["kind"] == 1:
                return a["script_state"] != -1
        return None

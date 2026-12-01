"""Mystery Dungeon (ram_pmd): Red Rescue Team's reader, part 2 of ram_pmd.RedReader: the lists' cursors, the
move / IQ / Summary pages and the dungeon's menus (team, others, log, items, moves)."""
import re
import struct

import numpy as np

import games
from pmd_common import H, W
from pmd_layouts import (
    RED_DUNGEON,
    RED_ENTITY,
    RED_EXIT_SUMMARY,
    RED_ITEM,
    RED_ITEM_DATA,
    RED_LOG_LINE,
    RED_MISSION,
    RED_MONSTER,
    RED_MOVE,
    RED_MOVE_DATA,
    RED_RECRUIT,
    RED_SUMMARY,
    RED_SUMMARY_WORK,
    RED_TEAM_MEMBER,
    RED_TILE,
    RED_WINDOW,
    SCRIPT_VAR,
)


class RedInfoMixin:
    # the game's menus outside a dungeon (2026-11-19, European ROM). A choice menu (pret/pmd-red's MenuStruct; the
    # question's at Q_ITEMS is one) keeps its items' pointer at +0 (12-byte items, as Q_ITEMS'), its cursor's row (u16)
    # at +0x28, the items' count at +0x2C and, while it waits for a choice, -1 at +0x40 and +0x44 (the action chosen,
    # once it is) and 1 in the byte +0x48: found in EWRAM that way (the Bulletin Board / Job List choice, Accept /
    # Info, Take Job / Delete / Info, the field menu). A list's cursor is a MenuInputStruct (the row on the page u16
    # +0x18, the entries on this page +0x1A, a page's +0x1C, the page +0x1E, the pages +0x20, all +0x22) in a block a
    # module's pointer holds while the list is open (0 once it is closed): LISTS (pointer, the cursor's offset).
    LISTS = (("goods", 0x0203D2F0, 0), ("wares", 0x0203D2F8, 0), ("bag", 0x0203D300, 0x54), ("board", 0x0203D3BC, 8),
             ("jobs", 0x0203D3C4, 8), ("dungeons", 0x0203D3F0, 0xBC),
             ("storage", 0x0203D320, 0x4B4), ("team", 0x03001B60, 0x358), ("moves", 0x0203D34C, 0x1C),
             ("remember", 0x0203D350, 0x348), ("iq", 0x0203D318, 0x24),
             ("friend_areas", 0x0203D35C, 0x40), ("species", 0x03001B5C, 0x35C))
    # (2026-11-19, found the same way: a pointer set while the list is open, the cursor's bytes following "down")
    # Kangaskhan Storage's "Take" list (its block: the item ids shown, a byte each, at +4; their counts in STORAGE);
    # Kangaskhan's work KANGASKHAN (0 away from it: then the bag list is to store). The team's list (Gulpin's "who wants
    # to link moves?"; its pointer in IWRAM): the Pokémon shown at +0x1A, an s16 each, their places in the recruited
    # Pokémon (RECRUITS points to them: 0x58 bytes each, the species s16 at +8, the name at +0x4C, 10 bytes). A
    # Pokémon's moves (Gulpin's "Moves"): the block's +8 points to the Pokémon, +0x10 to its moves (8 bytes each: flags
    # +0, 1 there, 2 linked to the one before; the move u16 +2; Gulpin's own copy while linking).
    # Gulpin's work GULPIN (0 away from it)
    KANGASKHAN, RECRUITS, GULPIN = 0x0203D2E4, 0x0203D704, 0x0203D358
    # (2026-11-19) The moves list's block +0 (a byte): 1 Gulpin's links, 2 a move to forget for the one remembered (a
    # fifth row, Gulpin's work +0x1C; the question GULPIN_FORGET under it), 3 the field menu's. Gulpin's "Remember"
    # list (its block: +0 the Pokémon, the moves' ids from +8, a u16 each; the cursor at +0x348): the moves it learnt
    # by its level and knows no more ("There don't appear to be any moves..." when none). These lists and the team's
    # share the game's window 0: a block's MenuInputStruct +0 is its window's number and its window's template follows
    # it (+0x44: x, y, w, h u16, as WINDOWS' at +8); the team's block stays under the moves' and Remember's ones, and
    # every block stays under a dialogue: a list counts while its window has its template's x, y, w. Outside a
    # dungeon the lists show a move's PP as base PP / base PP (the moves' data +0xC: move_pp).
    GULPIN_FORGET, GULPIN_LISTS = 1907, ("team", "moves", "remember", "iq")
    # "Check IQ" (the team's menus): its block (+4 the Pokémon, the skills' ids a byte each from +8, the cursor at
    # +0x24); a skill's name is the string IQ_NAME + id; ★ (switched on: a skill's menu is Switch / Info) when bit id
    # of the Pokémon's u32 +0x20 is set (Torchic's Item Catcher, Course Checker, Item Master: bits 2, 3, 22; bit 3
    # cleared by a test write took Course Checker's star off)
    IQ_NAME, IQ_BITS = 916, 0x20

    def move_pp(self, mid):
        """The move's base PP (as the lists outside a dungeon show it: "20/20"); 0 when not known."""
        self.move_range(1)   # (reads the moves' data once)
        data = self.moves_data[0] if self.moves_data else b""
        at = RED_MOVE_DATA.size * mid + RED_MOVE_DATA.offset("base_pp")
        return data[at] if data and 0 < mid and at < len(data) else 0

    # a move's Info page (Gulpin's lists, the field menu's moves list: "Info"): its work MOVE_INFO (0 closed): the move
    # u16 +8, its window's template at +0x68 (x, y, w u16 at +0x6C: one of the game's windows has them while it shows;
    # the block's other fields differ between Gulpin's two lists). The description: the ROM's table of pointers, a word per move and per language, found by Focus Energy's
    # (move 74) own name in its text ("#c5Focus Energy#r"); "Range": the string MI_RANGE + the move data's range_text,
    # "Type": the string MI_TYPE + its type (RED_MOVE_DATA). Checked: Focus Energy, Ember, Growl, Scratch.
    MOVE_INFO, MI_RANGE, MI_TYPE = 0x0203D354, 250, 1
    move_descs = None

    @staticmethod
    def move_desc_table(rom, key):
        """move_desc's search: the address of the table of description pointers (a word per move) whose word 74
        points to the text that has `key` (Focus Energy's own name), the first one found; 0 when none is."""
        at = rom.find(key) if key else -1
        while at >= 0:
            ptr = struct.pack("<I", 0x08000000 + rom.rfind(b"\0", 0, at) + 1)
            ref = rom.find(ptr)
            while ref >= 0:
                t = ref - 4 * 74
                if ref % 4 == 0 and t >= 0 and all(0x08000000 <= v < 0x08000000 + len(rom) for v in
                                                   struct.unpack_from("<412I", rom, t + 4)):
                    return 0x08000000 + t
                ref = rom.find(ptr, ref + 1)
            at = rom.find(key, at + 1)
        return 0

    def move_desc(self, mid):
        """The move's description in the language of the names read ("" when not known)."""
        langs, moves = self.names.get("langs") or {}, self.names.get("moves") or []
        code = next((c for c, v in langs.items() if v.get("moves") == moves), "")
        if self.move_descs is None:
            self.move_descs = {}
        if code not in self.move_descs:
            self.move_descs[code] = 0
            try:
                rom = games.rom_path(self.name).read_bytes()
                key = b"#c5" + moves[74].encode("cp1252", "replace") + b"#r" if len(moves) > 74 and moves[74] else b""
                self.move_descs[code] = self.move_desc_table(rom, key)
            except (OSError, ValueError, struct.error):
                pass
        t = self.move_descs[code]
        if not t or not 0 < mid < 413:
            return ""
        raw = self.c_string(struct.unpack("<I", self.rom_read(t + 4 * mid, 4))[0])
        return " ".join(self.clean(raw.replace(b"#n", b" ")).split())

    def move_info(self):
        """A move's Info page when it is open: a line; "" otherwise."""
        p = self.u(self.MOVE_INFO)
        if not self.ok(p):
            return ""
        mid = self.u(p + 8, 2)
        if not 0 < mid < 413 or not any(self.window_is(w, p + 0x6C) for w in range(4)):
            return ""
        return self.move_page(mid)

    def move_page(self, mid, name="", keys="\"b\" pour revenir"):
        """A move's Info page as a line (its description, range, type, PP)."""
        self.move_range(1)
        data = self.moves_data[0] if self.moves_data else b""
        e = data[RED_MOVE_DATA.size * mid:RED_MOVE_DATA.size * (mid + 1)]
        md = RED_MOVE_DATA.read(e) if len(e) == RED_MOVE_DATA.size else None
        say = (lambda sid: " ".join(self.clean(self.string_id(sid)).split()))
        desc = self.move_desc(mid) or "(texte à lire sur l'image)"
        return (f"page Infos de l'attaque « {name or self.move(mid)} » : {desc}"
                + (f" ; portée : {say(self.MI_RANGE + md['range_text'])} ; type : {say(self.MI_TYPE + md['type'])}" if md else "")
                + f" ; PP {self.move_pp(mid)} ({keys})")

    # an IQ skill's Info page (Check IQ, a skill, Info; 2026-11-19, European ROM): its work IQ_INFO (0 closed): the
    # skill byte +4 (the next bytes are not cleared), its window's template x y w at +0x30; the text is the string
    # IQ_DESC + id (the name IQ_NAME + id). Checked: Item Catcher, Dedicated Traveler (Gulpin's), Course Checker (the
    # field menu's).
    IQ_INFO, IQ_DESC = 0x0203D31C, 940

    def iq_info(self):
        """An IQ skill's Info page when it is open: a line; "" otherwise."""
        p = self.u(self.IQ_INFO)
        if not self.ok(p):
            return ""
        k = self.u(p + 4, 1)
        if not 0 < k < 24 or not any(self.window_is(w, p + 0x30) for w in range(4)):
            return ""
        say = (lambda sid: " ".join(self.clean(self.string_id(sid)).split()))
        return f"page Infos de la compétence IQ « {say(self.IQ_NAME + k)} » : {say(self.IQ_DESC + k)} (\"b\" pour revenir)"

    # a Pokémon's Summary (the team's menus, "Summary"; 2026-11-19, European ROM; disassembled: 0x0802609C opens it,
    # 0x08095DAC fills its data from the recruit, 0x08095660 draws a page): its work SUMMARY (0 closed; RED_SUMMARY_WORK):
    # a MenuInputStruct (the page, the pages), the pages' kinds (u32 each; 2 Stats, 3 Features, 5 Info; titles
    # SUM_TITLES), the recruit, the game's data S (RED_SUMMARY): species, types (names: u16 string ids at SUM_TYPE),
    # abilities (SUM_ABILITY: "Blaze: Boosts ..."), HP / most HP, level, experience, Attack, Sp. Atk., Defense, Sp. Def.
    # (their held item's boosts follow), the leader byte (else Tactics: SUM_TACTIC), the held item (flags, bit 0 held;
    # id), the joined place (SUM_PLACE, 4 bytes each), IQ (stars: SUM_IQ[IQ // 10]); the window number and its
    # templates (RED_WINDOW each). The species' data (the word SPECIES_DATA points to it, 0x48 bytes each): size +9 (stars SUM_SIZE), Friend
    # Area +0x16; the category ("Chick") the pointer SUM_CATEGORY + 0x44C x language + 4 (u16 SUM_CAT_INDEX[species] -
    # 1). To the next level: the species' experience table the game keeps for the last species asked (EXP_SPECIES,
    # EXP_TABLE: 12 bytes a level, the experience at +0). Checked against the pictures: Torchic (level 30 by a test
    # write) and Bulbasaur, all three pages.
    SUMMARY, SPECIES_DATA, EXP_SPECIES, EXP_TABLE = 0x0203D388, 0x0203D70C, 0x0203A568, 0x0203A570
    SUM_TITLES = {1: 480, 2: 1297, 3: 1298, 4: 481, 5: 1301}
    SUM_TYPE, SUM_ABILITY, SUM_TACTIC, SUM_PLACE = 0x08272DD8, 0x08272F0C, 0x0827353C, 0x08273354
    SUM_IQ, SUM_SIZE, SUM_CATEGORY, SUM_CAT_INDEX, SUM_NONE = 0x0827376A, 0x082731BC, 0x08214810, 0x08218FF2, 496

    def summary_info(self):
        """A Pokémon's Summary page when it is open: a line; "" otherwise."""
        p = self.u(self.SUMMARY)
        if not self.ok(p):
            return ""
        w = self.struct_at(RED_SUMMARY_WORK, p)
        win = w["window"]
        page, pages = self.menu_input(p, "curr_page", "pages_count")
        template = p + RED_SUMMARY_WORK.offset("templates") + RED_WINDOW.size * win + RED_WINDOW.offset("x")
        if not (win < 4 and 0 < pages <= 6 and page < pages and self.window_is(win, template)):
            return ""
        name, _ = self.recruit(w["recruit"])
        return self.summary_page(w["data"], page, pages, self.u(p + RED_SUMMARY_WORK.offset("kinds") + 4 * page), name)

    # The dungeon's Summary (its team menu: a Pokémon, "Summary": 4 pages Stats, Status, Features, Info; "Check IQ":
    # one page, IQ Skills; 2026-11-19, European ROM, disassembled): 0x08065284(entity, IQ page only) runs it in its own
    # loop with everything on its stack frame (IWRAM), no work in EWRAM: the pages' kinds (u32 each) at sp+4, the game's
    # data S (the ground Summary's layout, filled by 0x0806D668 from the entity) at sp+0x1C, the page / pages (u32) at
    # sp+0x118 / sp+0x11C, a pointer to S at sp+0x130 (how the frame is found: the word at a equal to a - 0x114), its
    # window's template at sp+0xB4 (x 2, y 2, w 18: the game's window 0 while it is open). The page drawer 0x08095660
    # (shared with the ground) draws kind 1 Status: the statuses, a byte each from S+0x5C (12), rows from S+0x5A - 1
    # (s16; a 0 byte leaves its row empty), names u16 string ids at SUM_STATUS[b], none: string 509 ("No status
    # problems"); kind 4 IQ Skills: the skills k = 1..23 the IQ (S+0x42) reaches (IQ >= the s32 SUM_IQ_MIN[k]),
    # names IQ_NAME + k, ★ when bit k of the 3 bytes at S+0x54 is set, rows from S+0x44 - 1, none: string 510; its
    # cursor is the row (u16) of the game's MenuInputStruct at 0x02030E98 (+0x18 = SUM_IQ_ROW; the small menu's row
    # while "a" has opened it: Switch / Info, the game's window 1). A skill's Info page: window 0 at x 2 y 2 w 26, the
    # skill's id the byte at sp-0xC (the Info call's frame), its text the string IQ_DESC + id. The Status rows have the
    # same cursor and a small menu (Info only); a status's Info page has its byte at sp-8, its text (strings 524..
    # title / description pairs, not in the status bytes' order: Sleep 526, Sleepless 524, Poisoned 538) not read. Checked against the
    # pictures: Torchic's four pages in Tiny Woods and its Check IQ (Item Catcher ★, Course Checker ★, Dedicated
    # Traveler, Item Master ★, Exclusive Move-User; the cursor moved; Switch took Course Checker's ★ off), the Info
    # pages of Course Checker and Item Master; statuses written in S for the test (r9stat.py).
    SUM_STATUS, SUM_IQ_MIN, SUM_IQ_ROW, SUM_STACK = 0x0827300E, 0x082723F8, 0x02030EB0, (0x03007000, 0x03007F00)

    def dungeon_summary_info(self):
        """The dungeon's Summary / Check IQ page when it is open: a line; "" otherwise."""
        lo, hi = self.SUM_STACK
        try:
            raw = self.emu.read(lo, hi - lo)
        except ValueError:
            return ""
        words = np.frombuffer(raw, "<u4")
        for i in np.nonzero(words == np.arange(lo - 0x114, hi - 0x114, 4, dtype=np.uint32))[0]:
            o = 4 * int(i) - 0x130   # (sp - lo)
            if o < 0:
                continue
            page, pages = struct.unpack_from("<II", raw, o + 0x118)
            if not (0 < pages <= 6 and page < pages):
                continue
            kind = struct.unpack_from("<I", raw, o + 4 + 4 * page)[0]
            wins = [self.win_box(n)[:3] for n in range(4)]
            if kind in (1, 4) and wins[0] == (2, 2, 26) and o >= 0xC:   # (an Info page: the skill at sp-0xC, the status at sp-8)
                k = raw[o - (0xC if kind == 4 else 8)]
                say = (lambda sid: " ".join(self.clean(self.string_id(sid)).split()))
                if kind == 4 and 0 < k < 24:
                    return (f"page Infos de la compétence IQ « {say(self.IQ_NAME + k)} » : {say(self.IQ_DESC + k)} "
                            "(\"b\" pour revenir)")
                if kind == 1 and k and k in RED_SUMMARY.get(raw, "statuses", o + 0x1C):
                    title, text = self.status_help(k)
                    return (f"page Infos du statut « {title or say(self.rom_u16(self.SUM_STATUS, k))} » : "
                            + (text or "(son texte : lis l'image)") + " (\"b\" pour revenir)")
            if wins[0] != struct.unpack_from("<3H", raw, o + 0xB4 + 8):
                continue
            name = self.dungeon_mon_name(struct.unpack_from("<I", raw, o + 0x114)[0])
            return self.summary_page(raw[o + 0x1C:o + 0x1C + RED_SUMMARY.size], page, pages, kind, name, any(v[2] for v in wins[1:]))
        return ""

    # A status's Info page (the Summary's Status page, "a", Info; 2026-11-19, European ROM; disassembled: 0x0806612C
    # draws it, 0x080942E8 / 0x08094320 give its title / text ids): the status byte b names the string SUM_STATUS_KEY[b]
    # (u16 ids, 391 + b: "#c5Sleep#r", "#c5Poisoned#r"), which the game looks up (0x0809DEB4) in its keyword table
    # HELP_WORDS (title id u16, text id u16; a 0 title ends it) by the title's text up to "#r": the page shows that
    # entry's title and text (Asleep -> 526 / 527 "The Pokémon falls asleep...", Poisoned -> 538 / 539).
    SUM_STATUS_KEY, HELP_WORDS = 0x082730C0, 0x082731C8

    def status_help(self, b):
        """(title, text) of the status b's Info page; ("", "") when not found."""
        if not 0 < b < 64:
            return "", ""
        key = self.string_id(self.rom_u16(self.SUM_STATUS_KEY, b)).split(b"#r")[0]
        for i in range(200):
            t, s = struct.unpack("<HH", self.rom_read(self.HELP_WORDS + 4 * i, 4))
            if not t:
                break
            if key and self.string_id(t).split(b"#r")[0] == key:
                return (" ".join(self.clean(self.string_id(t)).split()),
                        " ".join(self.clean(self.string_id(s).replace(b"\n", b" ")).split()))
        return "", ""

    # The dungeon's team (2026-11-19, European ROM): the team's entities at D_TEAM in the dungeon (the Dungeon's
    # team_pokemon, 4 words; the team menu's rows in that order, 0x08064974); a monster's team index is its data's
    # team_index (EntityInfo); the dungeon's copy of the team follows the 413 recruits (RECRUITS + TEAM_COPY): 4
    # PokemonStruct2 (RED_TEAM_MEMBER: flags, bit 0 used; leader, level, species, exp, the name: the nickname, or the
    # species' name for one without). Torchic "AB" had index 1, Bulbasaur 0.
    D_TEAM, TEAM_COPY = RED_DUNGEON.offset("team_pokemon"), RED_RECRUIT.size * 413

    def dungeon_mon_name(self, e):
        """A team member's name in a dungeon (its nickname, else the species' name the game keeps); "" for others."""
        m = self.u(e + self.E_DATA) if self.ok(e) else 0
        rec = self.u(self.RECRUITS)
        if not self.ok(m) or self.struct_field(RED_MONSTER, m, "is_not_team_member") or not self.ok(rec):
            return ""
        k = self.struct_field(RED_MONSTER, m, "team_index")
        a = rec + self.TEAM_COPY + RED_TEAM_MEMBER.size * k
        if k >= 4 or not self.struct_field(RED_TEAM_MEMBER, a, "flags") & 1:
            return ""
        return self.clean(self.c_string(a + RED_TEAM_MEMBER.offset("name"))[:10]).strip()

    def dungeon_team(self, d):
        """[(name, species, leader)] of the team in the dungeon, in the team menu's order."""
        out = []
        for k in range(4):
            e = self.u(d + self.D_TEAM + 4 * k)
            m = self.u(e + self.E_DATA) if self.ok(e) else 0
            if self.ok(m) and self.u(e) == 1:
                mon = self.struct_at(RED_MONSTER, m)
                species = self.species(mon["id"])
                out.append((self.dungeon_mon_name(e) or species, species, bool(mon["is_team_leader"])))
        return out

    # The dungeon menu ("b" in a dungeon; 2026-11-19, European ROM; disassembled: 0x080628EC runs it, 0x08063084 draws
    # it). Its texts are the dungeon's own: per language (Q_LANG) a word to a word to the text (DM_LABELS: Moves,
    # Items, Team, Others, Ground; "#_\x01." before each is a placing code). Every dungeon menu uses the game's
    # MenuInputStruct DM_MENU (row u16 +0x18, rows +0x1A, pages +0x20). The menu: the game's window 0 at x 2 y 3 w 6
    # h 7, 5 rows. Team (0x0806467C): window 0 at x 2 y 2 or 3 w 14, its rows the team (D_TEAM); a member's menu
    # (window 1 at x 18 y 4 w 10, h 12 x rows // 8): its actions u16 every 4 bytes at DM_SUB, their count (u32) at
    # DM_SUB_N (both stay after it closes), the member's row (s32) at DM_TEAM_ROW; an action's name: per language a
    # word at DM_ACTIONS to entries of 8 bytes (the text's pointer first; 27 Summary, 25 Moves, 28 Talk, 48 Check IQ,
    # 26 Tactics). Others (0x08068C00..): window 0 at x 2 y 2 w 18, h (12 rows + 7) // 8 + 2, no pages; its rows
    # DM_OTHERS (Game Options, Quicksave or Give Up, Message log, Mission objectives, then Recruitment search when the
    # dungeon's byte +0x658 is set, 6 rows; Hints), title DM_OTHERS_TITLE. Its "Quicksave or Give Up" (0x08068A80, drawn
    # by 0x08068E90): the same window with 2 rows, the actions 43 Quicksave and 46 Give Up, title DM_QUICK_TITLE; told
    # from other 2-row lists by its return address DM_QUICK_AT on the IWRAM stack (the menu's own, while it waits).
    DM_MENU, DM_SUB, DM_SUB_N, DM_TEAM_ROW, DM_ACTIONS = 0x02030E98, 0x02030ECC, 0x02030EF4, 0x020312E8, 0x081C9B90
    DM_LABELS = (0x081CD218, 0x081CD22C, 0x081CD240, 0x081CD254, 0x081CD268)
    DM_OTHERS, DM_RECRUIT, DM_OTHERS_TITLE = (0x081CD27C, 0x081CD290, 0x081CD2A4, 0x081CD2B8, 0x081CD2F4), 0x081CD2CC, 0x081CD128
    DM_QUICK_TITLE, DM_QUICK_AT = 0x081CD114, 0x08068AA9

    def dungeon_text(self, table):
        """A dungeon text from its per-language table (a word to a word to the text); "" when not read."""
        p = struct.unpack("<I", self.rom_read(table + 4 * min(self.u(self.Q_LANG), 4), 4))[0]
        q = struct.unpack("<I", self.rom_read(p, 4))[0] if 0x08000000 <= p < 0x0A000000 else 0
        raw = self.c_string(q) if 0x08000000 <= q < 0x0A000000 else b""
        return " ".join(self.clean(re.sub(rb"#_[\x00-\xff]\.", b"", raw)).split())

    def action_name(self, a):
        """A dungeon action's name (a member's menu: Summary, Moves...); "?" when not read."""
        t = struct.unpack("<I", self.rom_read(self.DM_ACTIONS + 4 * min(self.u(self.Q_LANG), 4), 4))[0]
        p = struct.unpack("<I", self.rom_read(t + 8 * a, 4))[0] if 0x08000000 <= t < 0x0A000000 and 0 <= a < 200 else 0
        return " ".join(self.clean(self.c_string(p)).split()) if 0x08000000 <= p < 0x0A000000 else "?"

    # The dungeon menu's info box (0x08063084 draws it when the menu opens from play: the game's window 1 at x 10 y 4
    # w 17 the dungeon's name, window 2 at x 2 y 13 w 26 h 6 the box): the team's names and HP (D_TEAM, data hp /
    # max_hp_stat), the leader's Belly (data belly / max_belly, 16.16: the game shows the whole part, one more when a
    # fraction is left), the money carried, the weather (the dungeon's byte D_WEATHER; its names per language at WEATHERS),
    # the play time (PLAY_TIME: a word to hours s16, minutes, seconds); the labels DM_BOX ("Belly:" before "#>").
    D_WEATHER, WEATHERS, PLAY_TIME = RED_DUNGEON.offset("weather"), 0x081CA4A0, 0x0203E50C
    DM_BOX = (0x081CA11C, 0x081CA130, 0x081CA144, 0x081CA158)

    # Others' screens (2026-11-19, European ROM), each told by its return address on the IWRAM stack (the list or page
    # waits there) and its window 0. Game Options (0x08068720; OPT_AT[0], x 2 y 2 w 12 h 7): Dungeon / Others /
    # Default (OPT_TEXTS: the title, then the rows); Dungeon (0x08068814; OPT_AT[1], w 24 h 10): 5 rows, Others
    # (0x080688FC; OPT_AT[2], w 24 h 4): 1 row; a row's text is "Speed#=P.Slow#=\x88.Fast" (OPT_ROWS, OPT_WINDOWS:
    # the label, then each value after a "#=", a place byte and "."), its value the byte OPT_WORK + row (Others':
    # +8) of the copy being edited (left / right change it; leaving asks "Change the settings?"; Default asks
    # "Reset the options to their default setting?": both read as questions). Hints (0x08069764; HINT_AT[0], w 12
    # h 13): 7 rows, the names an array of pointers per language (HINT_NAMES); a hint's page (0x08069944;
    # HINT_AT[1], w 24 h 14): DM_MENU's page (+0x1E) of 7, its text from HINT_TEXTS (per language an array of
    # pointers; 5 more words for the other control style: the options' byte +9, OPTIONS). Mission objectives
    # (0x08068B5C runs the common screen 0x08033DF0; OBJ_AT, its block at OBJECTIVES: the kind in the byte +0xC):
    # kind 0 with the script variable 0x14 (the story dungeon entered; not -1, 0x50..0x52) shows the string whose
    # id is the u16 OBJ_STORY + 4 x that variable ("Rescue Magnemite."); a script variable: its descriptor at
    # STORY_VARS (SCRIPT_VAR, as Sky's: type, the value's offset from STORY_VALUES, its bit).
    OPT_AT, HINT_AT, OBJ_AT = (0x08068743, 0x0806883F, 0x08068927), (0x08069787, 0x08069AD1), 0x08068B7D
    OPT_TEXTS, OPT_WINDOWS, OPT_WORK = (0x081CD100, 0x081CD024, 0x081CD038, 0x081CD04C), 0x081CD0C4, 0x02031370
    OPT_ROWS = (0x081CD060, 0x081CD074, 0x081CD088, 0x081CD09C, 0x081CD0B0)
    HINT_TITLE, HINT_NAMES, HINT_TEXTS, OPTIONS = 0x081CD86C, 0x081CD880, 0x081CD894, 0x0203E4FC
    OBJECTIVES, OBJ_TITLE, OBJ_STORY, STORY_VARS, STORY_VALUES = 0x0203D434, 0x6F8, 0x08271CF0, 0x080BD5EC, 0x02000A88

    def story_var(self, v):
        """The game's script variable v (see STORY_VARS); None when not read."""
        sv = SCRIPT_VAR.read(self.rom_read(self.STORY_VARS + SCRIPT_VAR.size * v, SCRIPT_VAR.size))
        typ, bit = sv["type"], sv["bitshift"]
        a = self.STORY_VALUES + sv["mem_offset"]
        if not self.ok(a):
            return None
        if typ == 1:
            return self.u(a + (bit >> 3), 1) >> (bit & 7) & 1
        size = {2: 1, 3: 1, 4: 1, 5: 2, 6: 2}.get(typ, 4)
        val = self.u(a, size)
        return val - (1 << 8 * size) if typ in (4, 6, 8) and val >> (8 * size - 1) else val

    def dungeon_raw(self, table, k=0):
        """The bytes of a dungeon text: the per-language table's word points to pointers, the k-th one to the text."""
        p = struct.unpack("<I", self.rom_read(table + 4 * min(self.u(self.Q_LANG), 4), 4))[0]
        q = struct.unpack("<I", self.rom_read(p + 4 * k, 4))[0] if 0x08000000 <= p < 0x0A000000 else 0
        return self.c_string(q) if 0x08000000 <= q < 0x0A000000 else b""

    def dungeon_others_info(self, d):
        """In a dungeon, one of the screens behind Others (Game Options and its pages, Mission objectives, Hints and a
        hint's page) when open: a line; "" otherwise."""
        win = self.win_box(0)
        if win[:2] != (2, 2) or win[2] not in (12, 24):
            return ""
        try:
            stack = np.frombuffer(self.emu.read(0x03007A00, 0x200), "<u4")
        except ValueError:
            return ""
        on = (lambda a: bool((stack == a).any()))
        row, n, page, pages = self.menu_input(self.DM_MENU, "menu_index", "curr_page_entries", "curr_page", "pages_count")
        say = (lambda raw: " ".join(self.clean(raw).split()))
        keys = "press \"down\" / \"up\" pour le déplacer, \"a\" pour valider, \"b\" pour revenir"

        def menu(head, labels, cur, tail=keys):
            return (head + " : " + " / ".join(f"{k + 1}) {s}" for k, s in enumerate(labels))
                    + f" (le curseur est sur {cur + 1}) {labels[cur].split(' = ')[0]} : {tail})")
        if win == (2, 2, 12, 7) and n == 3 and row < 3 and on(self.OPT_AT[0]):
            return menu(f"liste « {self.dungeon_text(self.OPT_TEXTS[0]) or 'Game Options'} » à l'écran",
                        [self.dungeon_text(t) or "?" for t in self.OPT_TEXTS[1:]], row)
        for at, size, tables, first, title in ((self.OPT_AT[1], (24, 10), self.OPT_ROWS, 0, self.OPT_TEXTS[1]),
                                               (self.OPT_AT[2], (24, 4), (self.OPT_WINDOWS,), 8, self.OPT_TEXTS[2])):
            if win[2:] == size and n == len(tables) and row < n and on(at):
                rows = []
                for k, t in enumerate(tables):
                    parts = self.dungeon_raw(t).split(b"#=")
                    vals, v = [say(p[2:]) for p in parts[1:]], self.u(self.OPT_WORK + first + k, 1)
                    rows.append(f"{say(parts[0])} = {vals[v] if v < len(vals) else '?'} (choix : {' | '.join(vals)})")
                return menu(f"options « {self.dungeon_text(title) or '?'} » à l'écran", rows, row,
                            "press \"left\" / \"right\" pour changer sa valeur, \"down\" / \"up\" pour déplacer le curseur, "
                            "\"b\" pour revenir : le jeu demande alors s'il faut garder les changements")
        if win == (2, 2, 12, 13) and n == 7 and row < 7 and on(self.HINT_AT[0]):
            return menu(f"liste « {self.dungeon_text(self.HINT_TITLE) or 'Hints'} » à l'écran",
                        [say(self.dungeon_raw(self.HINT_NAMES, k)) or "?" for k in range(7)], row,
                        keys.replace("pour valider", "ouvre sa page"))
        if win == (2, 2, 24, 14) and pages == 7 and page < 7 and on(self.HINT_AT[1]):
            opts = self.u(self.OPTIONS)
            other = 20 if self.ok(opts) and self.u(opts + 9, 1) else 0
            lines = [say(line) for line in self.dungeon_raw(self.HINT_TEXTS + other, page).split(b"\n") if line.strip()]
            text = (" / " if all(": " in s for s in lines) else " ").join(lines)   # (a list of keys, or sentences)
            return (f"page d'aide « {say(self.dungeon_raw(self.HINT_NAMES, page)) or '?'} » ({page + 1}/7 ; \"left\" / \"right\" : "
                    "page, \"b\" pour revenir) : " + (text or "(son texte : lis l'image)"))
        b = self.u(self.OBJECTIVES)
        if win[2] == 24 and self.ok(b) and on(self.OBJ_AT):
            v = self.story_var(0x14) if not self.u(b + 0xC, 1) else None
            sid = self.rom_u16(self.OBJ_STORY, 2 * v) if v is not None and 0 <= v <= 0x1E else 0
            text = " ".join(self.clean(self.string_id(sid).replace(b"\n", b" ")).split()) if sid else ""
            if self.u(b + 0xC, 1) == 2:   # (a dungeon of jobs: the jobs taken there)
                text = self.objective_jobs(self.u(b + 0xD, 1))
            return (f"écran « {' '.join(self.clean(self.string_id(self.OBJ_TITLE)).split()) or 'Objectives'} » ("
                    f"{self.dungeon_text(self.DM_OTHERS[3]) or 'Mission objectives'}) : " + (text or "(son texte : lis l'image)")
                    + " (\"b\" pour revenir)")
        return ""

    # Mission objectives in a dungeon of jobs (2026-11-20, European ROM; disassembled: 0x08033F34 draws the screen; its
    # kind, the block's byte +0xC, is the dungeon's byte +0x678: 0 the story's, 1 a rescue by mail, 2 jobs): a row per
    # job of the Job List (JOBS, 8 WonderMail, RED_MISSION; 0x0809CB74) in this dungeon whose state (mail_type) is not 0,
    # 5 or 7 (0x0809CA90 counts 6, 8, 9; none: string OBJ_JOBS[0], "Just go!"): the floor ("B3F": per language two
    # pointers at FLOOR_FMT_RAM, the second for a dungeon that goes down; none for an item to find), then by the job's
    # kind (mission_type) "Find %s" (3, the item), "Bring %s" (4), "Escort to %s" (2, the target), else "Rescue %s"
    # (OBJ_JOBS[1..4]).
    OBJ_JOBS, FLOOR_FMT_RAM = (0x6F9, 0x6FA, 0x6FB, 0x6FD, 0x6FC), 0x0203D40C

    def objective_jobs(self, dungeon):
        """The Mission objectives' rows of the jobs taken in the dungeon: a text."""
        say = (lambda sid, s="": " ".join(self.clean(self.string_id(sid)).split()).replace("%s", s))
        lang = min(self.u(self.Q_LANG), 4)
        up = self.rom_read(self.DUNGEON_DATA + 16 * dungeon, 1)[0] if dungeon < 64 else 1
        fmt = " ".join(self.clean(self.c_string(self.u(self.FLOOR_FMT_RAM + 8 * lang + 4 * (up == 0)))).split())
        jobs = [w for w in (self.struct_at(RED_MISSION, self.JOBS + RED_MISSION.size * k) for k in range(8))
                if w["dungeon"] == dungeon]
        if not any(w["mail_type"] in (6, 8, 9) for w in jobs):
            return say(self.OBJ_JOBS[0])
        rows = []
        for w in jobs:
            if w["mail_type"] in (0, 5, 7):
                continue
            kind, floor = w["mission_type"], w["floor"]
            item, target = self.game_item(w["target_item"]), self.species(w["target_species"])
            goal = (say(self.OBJ_JOBS[1], item) if kind == 3 else say(self.OBJ_JOBS[2], item) if kind == 4 else
                    say(self.OBJ_JOBS[3], target) if kind == 2 else say(self.OBJ_JOBS[4], target))
            rows.append((fmt.replace("%d", str(floor)) + " : " if kind != 3 and "%d" in fmt else "") + goal)
        return " / ".join(rows) or say(self.OBJ_JOBS[0])

    # Others' Recruitment search (in a dungeon whose byte +0x658 is set, not on a floor whose s16 +0x3A14 is 1..0x31;
    # 2026-11-20, European ROM; disassembled: 0x08069B84 runs it, called from Others' 0x0806858C (its return address RS_AT on the IWRAM stack:
    # the screen's frame starts 0xA14 below it), 0x0806A0F4 fills its two pages, 0x08069D84 draws one): two pages of
    # 0x4FC bytes from the frame (DM_MENU's page +0x1E of 2): "Potential recruits" / "Recruited Pokémon" (titles
    # RS_TITLES): the species (s16 each from +0), a colour byte each from +0x350 (page 1: 2 red: the dungeon's spawn
    # entry has no normal weight, only its second one; page 2: 6 yellow: in the team but not yet among the recruits,
    # one who joined on this adventure; 7 white), their count (u32) at +0x4F8; 8 rows from RS_FIRST (s32; up / down
    # scroll); no cursor. Window 0 at x 2 y 2 w 18 h 14. None: "None"; a dungeon where none joins says so in a box.
    RS_AT, RS_TITLES, RS_FIRST = 0x080686D7, (0x081CD308, 0x081CD31C), 0x02031380

    def dungeon_recruits_info(self):
        """In a dungeon, Others' Recruitment search when open: a line; "" otherwise."""
        if self.win_box(0) != (2, 2, 18, 14):
            return ""
        try:
            raw = self.emu.read(0x03007000, 0xD00)
        except ValueError:
            return ""
        words = np.frombuffer(raw, "<u4")
        page, pages = self.menu_input(self.DM_MENU, "curr_page", "pages_count")
        for i in np.flatnonzero(words == self.RS_AT).tolist():
            o = 4 * i - 0xA14
            if o < 0 or pages != 2 or page > 1:
                continue
            o += 0x4FC * page
            n = struct.unpack_from("<I", raw, o + 0x4F8)[0]
            if n > 0x1A4:
                continue
            first = self.u(self.RS_FIRST)
            first = first if first < max(n, 1) else 0
            rows = []
            for k in range(n):
                sp = struct.unpack_from("<h", raw, o + 2 * k)[0]
                colour = raw[o + 0x350 + k]
                rows.append(self.species(sp) + {2: " (en rouge : pas parmi les apparitions ordinaires de l'étage)",
                                                6: " (en jaune : dans l'équipe, venu pendant cette exploration)"}.get(colour, ""))
            title = self.dungeon_text(self.RS_TITLES[page]) or "?"
            shown = rows[first:first + 8]
            return (f"liste « {title} » à l'écran ({self.dungeon_text(self.DM_RECRUIT) or 'Recruitment search'}, page "
                    f"{page + 1}/2 ; \"left\" / \"right\" : l'autre liste ; rien à choisir, \"b\" pour revenir) : "
                    + (" / ".join(shown) if shown else self.dungeon_text(self.DI_NONE) or "None")
                    + (f" (lignes {first + 1}-{first + len(shown)} sur {n} ; \"down\" / \"up\" fait défiler)" if n > 8 else ""))
        return ""

    # "The Last Outing" (the page shown once the leader has fainted, before "The next morning..." or the rescue's
    # questions; 2026-11-20, European ROM; disassembled: 0x080891F0 shows it, 0x0809A618 draws it): its return address
    # LO_AT on the IWRAM stack, window 0 at x 3 y 3 w 24 h 14, title LO_TITLE. The record at the dungeon's +LO_RECORD
    # (pmd-red's DungeonExitSummary, RED_EXIT_SUMMARY): the name of who beat the leader, the leader's name, the cause
    # (exit_reason: a move id up to 0x1F3, "$m0's $i0." (who, the move); else the table LO_CAUSES (4 bytes from
    # 0x1F4: a byte, set: "$m1 was defeated by" before it; the string id u16 +2: "fainted from hunger.")), the
    # dungeon, the held item, the experience, the HP, Attack, Sp. Atk., Defense, Sp. Def. (and their boosts), the
    # level. Its labels: the string ids u16 at LO_STR ("Place:", "Level", "Exp. Pts.", "HP"...; 15 "None").
    LO_AT, LO_TITLE, LO_CAUSES, LO_STR = 0x080892A5, 0x081CCFAC, 0x08273584, 0x08273660
    LO_RECORD = RED_DUNGEON.offset("exit_summary")

    def last_outing_info(self, d):
        """After the leader fainted, "The Last Outing" when it is on screen: a line; "" otherwise."""
        if self.win_box(0) != (3, 3, 24, 14):
            return ""
        try:
            stack = np.frombuffer(self.emu.read(0x03007A00, 0x300), "<u4")
        except ValueError:
            return ""
        if not (stack == self.LO_AT).any():
            return ""
        at = d + self.LO_RECORD
        rec = self.struct_at(RED_EXIT_SUMMARY, at)
        say = (lambda k: " ".join(self.clean(re.sub(rb"#>\d+\.", b" ", self.string_id(self.rom_u16(self.LO_STR, k)))).split()))
        # (a name as c_string reads it: none in the RAM's last 0x400 bytes)
        name = (lambda f: " ".join(self.clean(rec[f].split(b"\0")[0] if self.ok(at + RED_EXIT_SUMMARY.offset(f)) else b"")
                                   .split()).replace("½", "♂").replace("¾", "♀"))
        cause = rec["exit_reason"]
        if 0 < cause <= 0x1F3:
            text, by = say(0).replace("$m0", name("buffer1")).replace("$i0", self.game_move(cause)), True
        else:
            by, sid = struct.unpack("<BxH", self.rom_read(self.LO_CAUSES + 4 * (cause - 0x1F4), 4)) if cause > 0x1F3 else (0, 0)
            text = " ".join(self.clean(self.string_id(sid)).split()) if sid else "?"
        who = say(2 if by else 3).replace("$m1", name("buffer2"))
        stat = (lambda f, b: rec[f] + rec[b])
        level = say(4 if rec["level"] <= 99 else 5).replace("$d1", str(rec["level"])).replace("$d0", str(rec["exp"]))
        held = self.game_item(rec["held_id"]) if rec["held_flags"] & 1 else say(15)
        return (f"page « {self.dungeon_text(self.LO_TITLE) or 'The Last Outing'} » à l'écran (le chef est tombé KO ; \"a\" pour la "
                f"suite) : {say(1).replace('$m0', self.dungeon_name(rec['dungeon']))} ; {who} {text} ; {level} ; "
                f"{say(6).replace('$d0', str(rec['max_hp_stat']))} ; "
                + " ; ".join(say(k).replace("$d0", str(stat(f, b))).replace("$d1", str(stat(f, b)))
                             for k, f, b in ((7, "atk", "att_boost"), (8, "def", "def_boost"), (9, "sp_atk", "sp_att_boost"),
                                             (10, "sp_def", "sp_def_boost")))
                + f" ; objet tenu : {held}")

    # The stairs' menu (on the stairs, or menu, Ground; 2026-11-20, European ROM; disassembled: 0x08068170 runs it,
    # 0x08068320 draws its title, 0x080683A4 its actions, 0x08068420 its Info page): its kind (0x08046AF4) 2 "Rescue
    # Point" when the dungeon's mission_kind is 1 (a rescue) and its seed_floor is the floor, 1 "Warp Zone" when its
    # fixed_room_number is 1..0x31, else 0 "Stairs" (titles DT_TITLES in that order); the menu waits with
    # DT_AT on the IWRAM stack (window 0 the title at x 2 y 2 w 18 h 4, window 1 the actions at x 22 y 4 w 6: DM_SUB,
    # Proceed / Info), its Info page with DT_INFO_AT (window 0 at x 2 y 2 w 26): the text DT_INFO (per language a word
    # to a pointer per kind).
    DT_AT, DT_INFO_AT, DT_TITLES, DT_INFO = 0x0806822D, 0x080684EB, (0x081CCFE8, 0x081CD010, 0x081CCFFC), 0x081C9BA4

    def stairs_info(self, d):
        """In a dungeon, the stairs' menu or its Info page when open: a line; "" otherwise."""
        wins = [self.win_box(n) for n in range(2)]
        if wins[0][:2] != (2, 2) or wins[0][2] not in (18, 26):
            return ""
        try:
            stack = np.frombuffer(self.emu.read(0x03007900, 0x300), "<u4")
        except ValueError:
            return ""
        dun = (lambda f: self.struct_field(RED_DUNGEON, d, f))
        kind = (2 if dun("mission_kind") == 1 and dun("seed_floor") == dun("floor")
                else 1 if 0 < dun("fixed_room_number") <= 0x31 else 0)
        title = self.dungeon_text(self.DT_TITLES[kind]) or "Stairs"
        if wins[0][2] == 26 and (stack == self.DT_INFO_AT).any():
            text = " ".join(self.clean(self.dungeon_raw(self.DT_INFO, kind)).split()) or "(son texte : lis l'image)"
            return f"page Infos « {title} » : {text} (\"b\" pour revenir)"
        row, n = self.menu_input(self.DM_MENU, "menu_index", "curr_page_entries")
        acts = self.sub_actions()
        if wins[0] == (2, 2, 18, 4) and wins[1][:3] == (22, 4, 6) and acts and n == len(acts) and row < n and (stack == self.DT_AT).any():
            what = ("passer à l'étage suivant (au dernier étage : sortir du donjon)" if kind == 0 else
                    "s'en servir" if kind == 1 else "le point de secours (lis l'image)")
            return (f"menu « {title} » à l'écran (sous le chef ; {acts[0].split(' (')[0]} : {what}) : "
                    + " / ".join(f"{k + 1}) {s}" for k, s in enumerate(acts))
                    + f" (le curseur est sur {row + 1}) {acts[row]} : press \"down\" / \"up\" pour le déplacer, \"a\" pour "
                    "valider, \"b\" pour revenir)")
        return ""

    def dungeon_box(self, d):
        """The dungeon menu's info box as the game shows it: a text ("" when its windows are not there)."""
        if self.win_box(2)[:3] != (2, 13, 26):
            return ""
        label = (lambda t: self.dungeon_text(t).split("#>")[0].replace("$-", "").strip() or "?")
        team, lead = [], 0
        for e in self.team_entities(d):
            m = self.u(e + self.E_DATA) if e else 0
            if m:
                mon = self.struct_at(RED_MONSTER, m)
                team.append(f"{self.dungeon_mon_name(e) or self.species(mon['id'])} {mon['hp']}/{mon['max_hp_stat']}")
                lead = lead or (m if mon["is_team_leader"] else 0)
        # (a FixedPoint: the whole part, one more when its fraction is not 0)
        belly = (lambda f: self.struct_field(RED_MONSTER, lead, f) + bool(self.struct_field(RED_MONSTER, lead, f + "_fraction")))
        p = struct.unpack("<I", self.rom_read(self.WEATHERS + 4 * min(self.u(self.Q_LANG), 4), 4))[0]
        p = struct.unpack("<I", self.rom_read(p + 4 * self.u(d + self.D_WEATHER, 1), 4))[0] if 0x08000000 <= p < 0x0A000000 else 0
        weather = " ".join(self.clean(self.c_string(p)).split()) if 0x08000000 <= p < 0x0A000000 else "?"
        t = self.u(self.PLAY_TIME)
        play = f"{min(self.s16(t), 9999)}:{self.u(t + 2, 1):02d}:{self.u(t + 3, 1):02d}" if self.ok(t) else "?"
        return (f" ; encadré sous le menu : {self.dungeon_name(self.u(d + self.D_ID, 1))} ; PV {', '.join(team)}"
                + (f" ; {label(self.DM_BOX[0])} {belly('belly')}/{belly('max_belly')}" if lead else "")
                + f" ; {label(self.DM_BOX[1])} {self.money()} Poké ; {label(self.DM_BOX[2])} {weather} ; {label(self.DM_BOX[3])} {play}")

    def dungeon_menu_info(self):
        """In a dungeon, the dungeon menu, its team list, a member's menu or the Others list when open: a line; ""."""
        d = self.dungeon()
        if not d:
            return ""
        wins = [self.win_box(n) for n in range(4)]
        row, n, pages = self.menu_input(self.DM_MENU, "menu_index", "curr_page_entries", "pages_count")
        keys = "press \"down\" / \"up\" pour le déplacer, \"a\" pour valider, \"b\" pour revenir"

        def menu(head, labels, cur, tail=keys):
            return (head + " : " + " / ".join(f"{k + 1}) {s}" for k, s in enumerate(labels))
                    + f" (le curseur est sur {cur + 1}) {labels[cur]} : {tail})")
        if wins[0] == (2, 3, 6, 7) and n == 5 and row < 5:
            return menu("menu du donjon à l'écran", [self.dungeon_text(t) or "?" for t in self.DM_LABELS], row,
                        keys.replace("pour revenir", "pour le fermer")) + self.dungeon_box(d)
        if wins[0][0] == 2 and wins[0][1] in (2, 3) and wins[0][2] == 14:
            team = [name + (f" ({species})" if species != name else "") + " (chef)" * lead
                    for name, species, lead in self.dungeon_team(d)]
            if not wins[1][2] and team and n == len(team) and row < n:
                return menu(f"liste de l'équipe à l'écran ({self.dungeon_text(self.DM_LABELS[2]) or 'Team'})", team, row,
                            keys.replace("pour valider", "ouvre son menu (Summary, Moves...)"))
            k, who = self.u(self.DM_SUB_N), self.u(self.DM_TEAM_ROW)
            if wins[1][:3] == (18, 4, 10) and 0 < k <= 10 and n == k and row < k and wins[1][3] == 12 * k // 8:
                acts = self.sub_actions()
                return menu("menu de " + (team[who] if who < len(team) else "?") + " à l'écran", acts, row)
            return ""
        if wins[0][:3] == (2, 2, 18) and not pages and n in (5, 6) and row < n and wins[0][3] == (12 * n + 7) // 8 + 2:
            rows = [self.dungeon_text(t) or "?" for t in self.DM_OTHERS]
            if n == 6:
                rows.insert(4, self.dungeon_text(self.DM_RECRUIT) or "?")
            return menu(f"liste « {self.dungeon_text(self.DM_OTHERS_TITLE) or 'Others'} » à l'écran", rows, row)
        if wins[0] == (2, 2, 18, 5) and not pages and n == 2 and row < 2:
            try:
                stack = np.frombuffer(self.emu.read(0x03007A00, 0x200), "<u4")
            except ValueError:
                stack = np.zeros(0, np.uint32)
            if (stack == self.DM_QUICK_AT).any():
                return menu(f"liste « {self.dungeon_text(self.DM_QUICK_TITLE) or 'Quicksave'} » à l'écran",
                            [self.action_name(43), self.action_name(46)], row,
                            keys + " ; Quicksave sauvegarde et revient au menu titre (Continue reprend ici), Give Up "
                            "abandonne le donjon")
        return ""

    # The dungeon's Items list (menu, Items; 2026-11-19, European ROM; disassembled: 0x08063570 runs it, 0x08063BE0
    # draws a page, 0x080645A8 lists the pages, 0x08064144 builds an item's menu, 0x0806625C asks "to whom",
    # 0x08064568 shows an item's Info). Its pages (s16 each at DI_PAGES, their count s32 at DI_PAGE_N): 0 / 1 the
    # toolbox's items 1-10 / 11-20 (only in a dungeon whose byte D_TOOLBOX is set: Tiny Woods has none, what is
    # picked up there is held), 2 the item under the leader, 4 + k the item held by the team's member k (D_TEAM). The
    # list uses DM_MENU (row +0x18, rows +0x1A, page +0x1E, pages +0x20); window 0 at x 2 y 2 w 18, h 16 (toolbox)
    # or 4. An item is RED_ITEM (flags: 1 there, 2 a shop's, 8 sticky, 0x10 set; quantity; id); the game writes a
    # thrown item (ITEM_DATA's category, 0 or 1) "Gravelerock 4", a sticky one after the font's 0x87 0x44, a
    # set one after 0x87 0x41. An item's menu: window 1 at x 22 y 4 w 6, the actions at DM_SUB (u16 id, the item's
    # id, 1 = can be chosen; DM_SUB_N of them), the item in the byte DI_ITEM (1..20 the toolbox's, 0x80 the
    # ground's, 0x81 the leader's own, 0x90 + k the member k's); an action named "X" is the item's own verb:
    # ITEM_DATA's action_type indexes DM_VERBS (per language, 8 bytes each, the verb's pointer at +4: Use, Throw, Equip, Eat,
    # Ingest, Peel). The function's frame: its return addresses DI_AT (the list waits, the item's menu waits, "to
    # whom" is open) lie at sp - 4, its flags at sp + 0xD0..0xDC (0 / 1; +0xD8: "Which?", the caller only wants an
    # item), the leader's data at sp + 0xE0. "To whom" (Give; its return address DI_WHO_AT at its own sp - 4, the
    # Items' one 0xA0 above): window 0 at x 14 y 2 w 14, the team index of each row (s32) at sp + 8, a byte per row
    # at sp + 0x18 (0: cannot be chosen). Info (DI_INFO_AT on the stack; window 0 at x 2 y 2 w 26 h 12): the item of
    # the leader's action (its data's action_use_index, a byte as DI_ITEM), its text from the per-language tables at ITEM_DESCS
    # ("#n" a new line; a Used TM's "$i0" is the TM it was, its quantity + 0x7D). With the "Which?" flag (Switch on
    # the ground's item: which of the toolbox's to swap it with) the list is at x 10 and window 1 says DI_WHICH. The
    # money (item POKE) keeps in its quantity byte an index into POKE_AMOUNTS (u32 each: 4, 6, 10, 14, 22, 26...).
    DI_PAGES, DI_PAGE_N, DI_ITEM, D_TOOLBOX = 0x020312D0, 0x020312E0, 0x020312C0, RED_DUNGEON.offset("has_inventory")
    DI_TITLES, DI_WHICH = (0x081CD13C, 0x081CD150, 0x081CD164, 0x081CD178), 0x081CD18C
    DI_WHOM, DI_NONE = 0x081CD1A0, 0x081C9B40
    DI_AT, DI_WHO_AT, DI_INFO_AT = (0x08063817, 0x08063A8B, 0x08063B81), 0x0806636B, 0x0806458D
    DM_VERBS, ITEM_NAMES, ITEM_DESCS, POKE, POKE_AMOUNTS = 0x081C9B7C, 0x0203E478, 0x0203E48C, 0x69, 0x08272458

    def bag(self):
        """SkyReader.bag without the picture code before a TM's or an orb's name; [] in a dungeon without the toolbox
        (D_TOOLBOX: the game's Items list does not show it)."""
        d = self.dungeon()
        return [] if d and not self.u(d + self.D_TOOLBOX, 1) else [(re.sub("^‡.", "", n), q) for n, q in super().bag()]

    def objects(self, d):
        """SkyReader.objects with Red's wording of an item (item_text: the money's amount, a number for thrown items)."""
        items, traps = [], []
        for k in range(64):
            e = self.u(d + self.D_ITEMS + 4 * k)
            ent = self.struct_at(RED_ENTITY, e) if self.ok(e) else None
            if ent and ent["type"] == 3 and self.ok(ent["info"]):
                it = self.struct_at(RED_ITEM, ent["info"])
                items.append((self.item_text(it["id"], it["quantity"]), ent["x"], ent["y"]))
            e = self.u(d + self.D_TRAPS + 4 * k)
            ent = self.struct_at(RED_ENTITY, e) if self.ok(e) else None
            if ent and ent["type"] == 2 and ent["is_visible"]:
                traps.append((ent["x"], ent["y"]))
        return items, traps

    def item_field(self, n, name):
        """A field of the item n's data (ITEM_DATA: pmd-red's ItemDataEntry, RED_ITEM_DATA: its category, its verb...)."""
        if self.items_data is None:
            self.items_data = self.rom_read(self.ITEM_DATA, RED_ITEM_DATA.size * 256)
        return RED_ITEM_DATA.get(self.items_data, name, RED_ITEM_DATA.size * n) if 0 <= n < 256 else 0

    # The dungeon's message log (2026-11-19, European ROM; disassembled: 0x080563A4 adds a line, 0x08056448 is Others'
    # "Message log" screen, 0x08056538 draws it): 20 lines (pmd-red's MessageLogString, RED_LOG_LINE) in the dungeon
    # from D_LOG, a ring whose next line to write is the dungeon's s16 D_LOG_NEXT; a line: used, the first line of a
    # message (the screen draws a rule above it), the text. The screen (window 0 at x 2 y 3 w 26 h 14; its return
    # addresses LOG_AT on the stack) shows the 8 lines that end LOG_SCROLL (s32, 0 down to -12; up / down) lines before
    # the newest. In play the last messages show in the game's window 0 at x 2 y 15 w 26 h 5 (the dialogue box's
    # place: a dialogue is `message`, the box's own text).
    D_LOG, D_LOG_NEXT = RED_DUNGEON.offset("message_log"), RED_DUNGEON.offset("message_log_next")
    LOG_SCROLL, LOG_AT = 0x02031280, (0x080564B9, 0x0805645F)

    def dungeon_log(self, d):
        """The dungeon's message log, oldest first: 20 places, None for an unused one, else (starts a message, text)."""
        nxt = self.s16(d + self.D_LOG_NEXT)
        out = []
        for k in range(20):
            line = self.struct_at(RED_LOG_LINE, d + self.D_LOG + RED_LOG_LINE.size * ((nxt + k) % 20))
            out.append((bool(line["first_line"]), " ".join(self.clean(line["str"].split(b"\0")[0][:0x3C]).split()))
                       if 0 <= nxt < 20 and line["used"] else None)
        return out

    @staticmethod
    def log_text(lines):
        """The log's lines as messages: a message's lines joined, " / " between two messages."""
        out = []
        for e in lines:
            if e and e[1]:
                if e[0] or not out:
                    out.append(e[1])
                else:
                    out[-1] += " " + e[1]
        return " / ".join(out)

    def dungeon_log_info(self, d):
        """In a dungeon, Others' "Message log" screen when open, else the last messages while the log's window shows:
        a line; "" otherwise."""
        win = self.win_box(0)
        if win == (2, 3, 26, 14):
            try:
                stack = np.frombuffer(self.emu.read(0x03007A00, 0x200), "<u4")
            except ValueError:
                return ""
            scroll = self.u(self.LOG_SCROLL)
            scroll -= (scroll >> 31) << 32
            if np.isin(stack, self.LOG_AT).any() and -12 <= scroll <= 0:
                log = self.dungeon_log(d)
                older = sum(1 for e in log[:12 + scroll] if e)
                return (f"journal des messages à l'écran ({self.dungeon_text(self.DM_OTHERS[2]) or 'Message log'} ; du plus ancien "
                        "au plus récent) : " + (self.log_text(log[12 + scroll:20 + scroll]) or "(vide)")
                        + (f" (\"up\" : {older} ligne(s) plus anciennes" if older else " (pas de ligne plus ancienne")
                        + (f", \"down\" : {-scroll} plus récentes" if scroll else "") + " ; \"b\" pour revenir)")
        if win == (2, 15, 26, 5) and not self.u(self.msg_on):
            last = [e for e in self.dungeon_log(d) if e][-4:]
            while len(last) > 1 and not last[0][0]:   # (from a message's first line)
                last = last[1:]
            if last:
                return "journal du donjon à l'écran (les derniers messages, rien à valider) : " + self.log_text(last)
        return ""

    def item_text(self, n, qty):
        """An item's name with what its quantity byte says: a thrown item's number ("Gravelerock x4"), the money's
        amount ("26 Poké": the byte indexes POKE_AMOUNTS)."""
        if n == self.POKE:
            return f"{struct.unpack('<I', self.rom_read(self.POKE_AMOUNTS + 4 * qty, 4))[0]} {self.game_item(n)}"
        return self.game_item(n) + (f" x{qty}" if self.item_field(n, "category") < 2 and qty else "")

    def game_item(self, n):
        """The item n's name in the language the game is played in, from the game's own table (ITEM_NAMES: a word per
        language to a pointer per item; a TM's or an orb's picture code dropped), as the dungeon's lists write it."""
        p = self.u(self.ITEM_NAMES + 4 * min(self.u(self.Q_LANG), 4))
        p = struct.unpack("<I", self.rom_read(p + 4 * n, 4))[0] if 0x08000000 <= p < 0x0A000000 and 0 <= n < 240 else 0
        raw = re.sub(rb"^\x87.", b"", self.c_string(p)) if 0x08000000 <= p < 0x0A000000 else b""
        return " ".join(self.clean(raw).split()) or self.item_name(n)

    def team_entities(self, d):
        """The team's entities in the dungeon, in the game's order (D_TEAM): 4 addresses, 0 for an empty place."""
        out = []
        for k in range(4):
            e = self.u(d + self.D_TEAM + 4 * k)
            out.append(e if self.ok(e) and self.u(e) == 1 and self.ok(self.u(e + self.E_DATA)) else 0)
        return out

    def dungeon_item_at(self, d, b, team, lead):
        """The address of the item a dungeon action names with the byte b (1..20 the toolbox's, 0x80 the one under the
        leader, 0x81 the leader's own, 0x90 + k the team member k's); 0 when there is none."""
        a = 0
        if 1 <= b <= self.BAG_SLOTS:
            a = self.BAG + self.BAG_ITEM * (b - 1) if self.u(d + self.D_TOOLBOX, 1) else 0
        elif b == 0x80:   # (the tile under the leader, its object)
            x, y = (self.struct_field(RED_ENTITY, lead, f) for f in ("x", "y"))
            t = self.u(d + self.D_TILES + 4 * (y * W + x)) if 0 <= x < W and 0 <= y < H else 0
            obj = self.struct_field(RED_TILE, t, "object") if self.ok(t) else 0
            a = self.u(obj + self.E_DATA) if self.ok(obj) and self.u(obj) == 3 else 0
        elif b == 0x81 or 0x90 <= b < 0x94:
            e = lead if b == 0x81 else team[b - 0x90]
            a = self.u(e + self.E_DATA) + RED_MONSTER.offset("held_item") if e else 0
        return a if self.ok(a) and self.struct_field(RED_ITEM, a, "flags") & 1 else 0

    def item_label(self, a):
        """The item at `a` (RED_ITEM) as the dungeon's lists show it: its name, its quantity (thrown items), its marks."""
        flags, qty, n = (self.struct_field(RED_ITEM, a, f) for f in ("flags", "quantity", "id"))
        s = self.item_text(n, qty)
        marks = ((["collant, inutilisable tant qu'il l'est"] if flags & 8 else [])
                 + ([f"marqué « {self.action_name(60)} », L puis R le lance"] if flags & 0x10 else [])
                 + ([f"article d'un magasin pas encore payé, {self.item_price(n, qty if self.item_field(n, 'category') < 2 else 1)} Poké"]
                    if flags & 2 else []))
        return s + (" (" + " ; ".join(marks) + ")" if marks else "")

    def sub_actions(self):
        """The rows of the dungeon's small menu (DM_SUB): [name], " (grisé)" after one that cannot be chosen."""
        out = []
        k = self.u(self.DM_SUB_N)
        for i in range(k if 0 < k <= 10 else 0):
            act, item, on = (self.u(self.DM_SUB + 4 * i + o, size) for o, size in ((0, 2), (2, 1), (3, 1)))
            s = self.action_name(act)
            if s == "X":   # (the item's own verb)
                t = struct.unpack("<I", self.rom_read(self.DM_VERBS + 4 * min(self.u(self.Q_LANG), 4), 4))[0]
                p = struct.unpack("<I", self.rom_read(t + 8 * self.item_field(item, "action_type") + 4, 4))[0] if 0x08000000 <= t < 0x0A000000 else 0
                s = " ".join(self.clean(self.c_string(p)).split()) if 0x08000000 <= p < 0x0A000000 else "?"
            out.append((s or "?") + ("" if on else " (grisé, indisponible)"))
        return out

    def item_info_page(self, d, data, team, lead):
        """dungeon_items_info's Info page of the item the leader (its data at `data`) acts on: a line; "" when that
        item is not found."""
        a = self.dungeon_item_at(d, self.struct_field(RED_MONSTER, data, "action_use_index"), team, lead)
        if not a:
            return ""
        qty, k = (self.struct_field(RED_ITEM, a, f) for f in ("quantity", "id"))
        p = self.u(self.ITEM_DESCS + 4 * min(self.u(self.Q_LANG), 4))
        p = struct.unpack("<I", self.rom_read(p + 4 * k, 4))[0] if 0x08000000 <= p < 0x0A000000 else 0
        text = self.c_string(p).replace(b"#n", b" ").replace(b"\n", b" ") if 0x08000000 <= p < 0x0A000000 else b""
        text = " ".join(self.clean(text).split()).replace("$i0", self.game_item(qty + 0x7D) if k == 0x7C else "")
        mid = self.item_field(k, "move_id")
        if self.item_field(k, "category") == 5 and 0 < mid < 413:   # (a TM: its move's type and PP under the text)
            self.move_range(1)
            e = (self.moves_data[0] if self.moves_data else b"")[RED_MOVE_DATA.size * mid:RED_MOVE_DATA.size * (mid + 1)]
            if len(e) == RED_MOVE_DATA.size:
                md = RED_MOVE_DATA.read(e)
                text += f" ; type : {' '.join(self.clean(self.string_id(self.MI_TYPE + md['type'])).split())} ; PP {md['base_pp']}"
        return (f"page Infos de l'objet « {self.game_item(k)} » : " + (text or "(son texte : lis l'image)")
                + " (\"b\" pour revenir)")

    def whom_rows(self, d, raw, j, n, team, lead, names):
        """dungeon_items_info's "to whom" list (its frame at raw[4 * j + 4:]): its n rows, fewer when a row's member
        is not read."""
        rows = []
        for k in range(n):
            idx = struct.unpack_from("<i", raw, 4 * j + 4 + 8 + 4 * k)[0]
            if not (0 <= idx < 4 and team[idx]):
                break
            held = self.dungeon_item_at(d, 0x90 + idx, team, lead)
            mon = self.struct_at(RED_MONSTER, self.u(team[idx] + self.E_DATA))
            species = self.species(mon["id"])
            rows.append(names[idx] + (f" ({species})" if species != names[idx] else "") + " (chef)" * bool(mon["is_team_leader"])
                        + (" : tient " + self.item_label(held) if held else f" : ne tient rien ({self.dungeon_text(self.DI_NONE) or 'None'})")
                        + ("" if raw[4 * j + 4 + 0x18 + k] else " (grisé, indisponible)"))
        return rows

    def dungeon_items_info(self):
        """In a dungeon, the Items list, an item's menu, its "to whom" list or its Info page when open: a line; ""."""
        d = self.dungeon()
        if not d:
            return ""
        lo = 0x03007800
        try:
            raw = self.emu.read(lo, 0x500)
        except ValueError:
            return ""
        words = np.frombuffer(raw, "<u4")
        team = self.team_entities(d)
        lead = next((e for e in team if e and self.struct_field(RED_MONSTER, self.u(e + self.E_DATA), "is_team_leader")), 0)
        if not lead:
            return ""
        data = self.u(lead + self.E_DATA)
        names = [(self.dungeon_mon_name(e) or self.species(self.struct_field(RED_MONSTER, self.u(e + self.E_DATA), "id")))
                 if e else "?" for e in team]
        wins = [self.win_box(n) for n in range(4)]
        row, n, page, pages = self.menu_input(self.DM_MENU, "menu_index", "curr_page_entries", "curr_page", "pages_count")
        keys = "press \"down\" / \"up\" pour le déplacer, \"a\" pour valider, \"b\" pour revenir"

        def menu(head, labels, cur, tail=keys):
            return (head + " : " + " / ".join(f"{k + 1}) {s}" for k, s in enumerate(labels))
                    + f" (le curseur est sur {cur + 1}) {labels[cur].split(' : ')[0]} : {tail})")

        def title(kind):
            t = self.dungeon_text(self.DI_TITLES[min(max(kind, 0), 3)]) or "?"
            return t.replace("$m0", names[kind - 4] if 4 <= kind < 8 else names[team.index(lead)])

        def items(kind):
            got = []
            for b in (range(10 * kind + 1, 10 * kind + 11) if kind in (0, 1) else [0x80] if kind == 2 else [0x8C + kind]):
                a = self.dungeon_item_at(d, b, team, lead)
                if not a:
                    break
                got.append(a)
            return got

        if wins[0] == (2, 2, 26, 12) and (words == self.DI_INFO_AT).any():
            line = self.item_info_page(d, data, team, lead)
            if line:
                return line
        for i in np.flatnonzero(np.isin(words, self.DI_AT)).tolist():
            o = 4 * i + 4   # (the Items function's sp, from lo)
            if o + 0xE4 > len(raw):
                continue
            flags = struct.unpack_from("<4I", raw, o + 0xD0)
            if max(flags) > 1 or struct.unpack_from("<I", raw, o + 0xE0)[0] != data:
                continue
            mode = self.DI_AT.index(int(words[i]))
            if mode == 0:   # the list
                if not (wins[0][0] == (10 if flags[2] else 2) and wins[0][1:3] == (2, 18) and wins[0][3] in (4, 16)
                        and 0 < pages <= 8 and page < pages and pages == self.u(self.DI_PAGE_N)):
                    continue
                kind = self.s16(self.DI_PAGES + 2 * page)
                got = items(kind)
                if not got or n != len(got) or row >= n:
                    continue
                tail = (keys.replace("pour valider", "choisit cet objet") if flags[2] else
                        keys.replace("pour valider", "ouvre le menu de l'objet (s'en servir, le donner, le poser, le lancer, Info...)")
                        + " ; \"start\" : sa page Infos" + (", \"select\" trie la boîte" if kind < 2 else ""))
                return menu(f"liste des objets à l'écran ({title(kind)})"
                            + (f", « {self.dungeon_text(self.DI_WHICH) or 'Which?'} »" if flags[2] else "")
                            + (f", page {page + 1}/{pages} (\"left\" / \"right\" : page)" if pages > 1 else ""),
                            [self.item_label(a) for a in got], row, tail)
            b = self.u(self.DI_ITEM, 1)
            a = self.dungeon_item_at(d, b, team, lead)
            if not a:
                continue
            kind = (b - 1) // 10 if b <= 20 else 2 if b == 0x80 else b - 0x8C
            if mode == 1:   # the item's menu
                acts = self.sub_actions()
                if wins[1][:3] == (22, 4, 6) and acts and n == len(acts) and row < n:
                    return menu(f"menu de l'objet {self.item_label(a)} à l'écran ({title(kind)})", acts, row)
                continue
            for j in np.flatnonzero(words == self.DI_WHO_AT).tolist():   # "to whom"
                if j + 0x28 != i or wins[0][:3] != (14, 2, 14) or not 0 < n <= 4 or row >= n:
                    continue
                rows = self.whom_rows(d, raw, j, n, team, lead, names)
                if len(rows) == n:
                    return menu(f"liste « {self.dungeon_text(self.DI_WHOM) or 'Which?'} » à l'écran (à qui donner "
                                f"{self.item_label(a)})", rows, row, keys.replace("pour valider", "le lui donne"))
        return ""

    # The dungeon's Moves list (menu, Moves; a team member's menu, Moves; 2026-11-20, European ROM; disassembled:
    # 0x080668A4(entity, r1, r2, page, pages) runs it, 0x08066CF8 / 0x08066E94 draw it, 0x08098940 writes a row,
    # 0x0805A710 tells a usable move, 0x0806715C shows a move's Info). Its frame on the IWRAM stack: the return address
    # DMV_AT[0] at sp - 4 while the list waits, DMV_AT[1] while a move's menu waits; the page (the member: the page-th
    # entity of D_TEAM) u32 at sp + 0xDC, the pages at sp + 0x108, the flag r1 at sp + 0xD4 (set: the moves of
    # DMV_GREY are greyed too), the leader's data at sp + 0xE4. Window 0 at x 2 y 2 w 18; the game's hint (window 2,
    # x 2 y 14 w 26) DMV_HELP. A member's moves: 4 Move (RED_MOVE) at its data's moves (flags: 1 there, 2 linked to the
    # one before, 4 the partner uses it (★ on a member's page), 8 set (the leader's mark), 0x10 the last used, 0x20
    # sealed; flags2 bit 0 sealed too, bit 1 the cursor's memory; the id, PP, Ginseng ("%+d" after the name)); the
    # most PP the move data's base_pp. A move cannot be used (greyed): no PP, sealed, Taunt (the data's cringe status
    # 5) and a move whose data "damages" is 0, Encore (6) and not the last used one; Struggle (0x163) always can. The rows' names come
    # from the game's table in the language played (MOVE_NAMES: a word per language to a pointer per move). The
    # move's menu: window 1 at x 22 y 4 w 6, the actions at DM_SUB (Use / Set / Info; a member's Switch / Info), the
    # move's row at DMV_ROW. Left / right: another member's page (the function returns and is called again); R +
    # up / down shifts the move (its links with it), SELECT sets it (a member: ★ on / off). A move's Info
    # (0x0806715C(moves, first, 4); DMV_INFO_AT at its sp - 4; window 0 at x 2 y 2 w 26 h 12): the moves at sp + 0x74,
    # the first one at sp + 0x78, pages (a linked chain: one per move) byte sp + 0x70, the page sp + 0x71.
    DMV_AT, DMV_INFO_AT, DMV_ROW, DMV_TITLE, DMV_HELP = (0x0806697F, 0x08066C19), 0x08067241, 0x02031360, 0x081CD204, 0x081CCC8C
    DMV_GREY, MOVE_NAMES = (0x97, 0x64, 0x3C, 0x4B, 0x15C, 0x99, 0xCD, 0x9C, 8), 0x0203E4C0
    # A move learned in a dungeon with 4 moves already (the level-up's 0x08076940 calls 0x080677C8(entity, its moves:
    # its own frame + 0x20, 8 of 8 bytes, the new one with bit 2 of byte +1)): DMV_FORGET[0] the return address at the
    # caller's sp - 4, the forget list's sp 0xEC below it (the entity at sp + 0xC4); at its sp - 4 DMV_FORGET[1] while
    # the list waits, DMV_FORGET[2] while a move's menu (Forget / Delink / Info) waits; B does nothing there.
    DMV_FORGET = (0x08076AE9, 0x08067851, 0x08067981)

    def game_move(self, n):
        """The move n's name in the language the game is played in (the game's own table, MOVE_NAMES)."""
        p = self.u(self.MOVE_NAMES + 4 * min(self.u(self.Q_LANG), 4))
        p = struct.unpack("<I", self.rom_read(p + 4 * n, 4))[0] if 0x08000000 <= p < 0x0A000000 and 0 < n < 413 else 0
        raw = self.c_string(p) if 0x08000000 <= p < 0x0A000000 else b""
        return " ".join(self.clean(raw).split()) or self.move(n)

    def move_usable(self, m, mv):
        """The game's test (0x0805A710) of a move (mv: RED_MOVE's fields) of the Pokémon whose data is at m: (usable,
        why not)."""
        flags, flags2, mid, pp = mv["flags"], mv["flags2"], mv["id"], mv["pp"]
        if mid == 0x163:
            return True, ""
        if flags & 0x20 or flags2 & 1:
            return False, "scellée"
        if not pp:
            return False, "plus de PP"
        st = self.struct_field(RED_MONSTER, m, "cringe")
        self.move_range(1)
        data = self.moves_data[0] if self.moves_data else b""
        at = RED_MOVE_DATA.size * mid + RED_MOVE_DATA.offset("damages")
        if st == 5 and at < len(data) and not data[at]:
            return False, "Provoc : seules les attaques qui blessent"
        if st == 6 and not (self.struct_field(RED_MONSTER, m, "struggle_move_flags") if mid == 0x160 else flags) & 0x10:
            return False, "Encore : seule la dernière attaque utilisée"
        return True, ""

    def dungeon_moves_info(self, d):
        """In a dungeon, the Moves list of a team member, a move's menu or a move's Info page when open: a line; ""."""
        try:
            raw = self.emu.read(0x03007600, 0x700)
        except ValueError:
            return ""
        words = np.frombuffer(raw, "<u4")
        team = [e for e in self.team_entities(d) if e]
        lead = next((e for e in team if self.struct_field(RED_MONSTER, self.u(e + self.E_DATA), "is_team_leader")), 0)
        if not lead:
            return ""
        data = self.u(lead + self.E_DATA)
        wins = [self.win_box(n) for n in range(4)]
        row, n = self.menu_input(self.DM_MENU, "menu_index", "curr_page_entries")
        keys = "press \"down\" / \"up\" pour le déplacer, \"a\" pour valider, \"b\" pour revenir"
        for i in np.flatnonzero(words == self.DMV_INFO_AT).tolist():
            o = 4 * i + 4
            if o + 0x7C > len(raw) or wins[0][:3] != (2, 2, 26):
                continue
            moves, first = struct.unpack_from("<II", raw, o + 0x74)
            pages, page = raw[o + 0x70], raw[o + 0x71]
            if not ((self.ok(moves) or 0x03000000 <= moves < 0x03007F00) and first < 8 and 0 < pages <= 8
                    and page < pages and first + page < 8):
                continue
            mv = RED_MOVE.read(self.emu.read(moves + RED_MOVE.size * (first + page), RED_MOVE.size))
            mid = mv["id"]
            if 0 < mid < 413 and mv["flags"] & 1:
                return self.move_page(mid, self.game_move(mid) + ("%+d" % mv["ginseng"] if mv["ginseng"] else ""),
                                      (f"page {page + 1}/{pages} : les attaques liées, \"left\" / \"right\" : page ; "
                                       if pages > 1 else "") + "\"b\" pour revenir")
        for i in np.flatnonzero(words == self.DMV_FORGET[0]).tolist():   # a new move: which one to forget
            o = 4 * i - 0xEC   # (the forget list's sp)
            if o < 4 or wins[0][:3] != (2, 2, 18):
                continue
            at = struct.unpack_from("<I", raw, o - 4)[0]
            e = struct.unpack_from("<I", raw, o + 0xC4)[0]
            m = self.u(e + self.E_DATA) if self.ok(e) else 0
            if at not in self.DMV_FORGET[1:] or not self.ok(m):
                continue
            rows = []
            for k in range(8):   # (the caller's frame + 0x20: 8 Move)
                raw_mv = raw[4 * i + 4 + 0x20 + RED_MOVE.size * k:4 * i + 4 + 0x20 + RED_MOVE.size * (k + 1)]
                mv = RED_MOVE.read(raw_mv) if len(raw_mv) == RED_MOVE.size else None
                if mv and mv["flags"] & 1:
                    mid = mv["id"]
                    rows.append(f"{self.game_move(mid)}{'%+d' % mv['ginseng'] if mv['ginseng'] else ''} PP {mv['pp']}/{self.move_pp(mid)}"
                                + (" (liée à la précédente)" if rows and mv["flags"] & 2 else "")
                                + (" (la nouvelle attaque)" if mv["flags2"] & 4 else ""))
            name = self.dungeon_mon_name(e) or self.species(self.struct_field(RED_MONSTER, m, "id"))
            title = (self.dungeon_text(self.DMV_TITLE) or "$m0's moves").replace("$m0", name)
            if at == self.DMV_FORGET[1] and rows and n == len(rows) and row < n:
                return (f"liste des attaques à l'écran ({title} : une attaque de trop, choisis celle à oublier ; la nouvelle "
                        "peut être celle-là) : " + " / ".join(f"{k + 1}) {s}" for k, s in enumerate(rows))
                        + f" (le curseur est sur {row + 1}) {rows[row].split(' (')[0]} : press \"down\" / \"up\" pour le "
                        "déplacer, \"a\" ouvre son menu (Forget / Info) ; \"b\" ne fait rien ici)")
            acts = self.sub_actions()
            k = self.u(self.DMV_ROW)
            if at == self.DMV_FORGET[2] and wins[1][:3] == (22, 4, 6) and acts and n == len(acts) and row < n and k < len(rows):
                return (f"menu de l'attaque {rows[k]} à l'écran ({title}, l'attaque à oublier) : "
                        + " / ".join(f"{j + 1}) {s}" for j, s in enumerate(acts))
                        + f" (le curseur est sur {row + 1}) {acts[row]} : {keys})")
        for i in np.flatnonzero(np.isin(words, self.DMV_AT)).tolist():
            o = 4 * i + 4
            if o + 0x10C > len(raw) or struct.unpack_from("<I", raw, o + 0xE4)[0] != data or wins[0][:3] != (2, 2, 18):
                continue
            page, pages = struct.unpack_from("<I", raw, o + 0xDC)[0], struct.unpack_from("<I", raw, o + 0x108)[0]
            grey = struct.unpack_from("<I", raw, o + 0xD4)[0]
            if not (0 < pages <= 4 and page < min(pages, len(team))):
                continue
            e = team[page]
            m = self.u(e + self.E_DATA)
            mon = self.struct_at(RED_MONSTER, m)
            own = mon["is_team_leader"]
            name = self.dungeon_mon_name(e) or self.species(mon["id"])
            title = (self.dungeon_text(self.DMV_TITLE) or "$m0's moves").replace("$m0", name)
            rows, ids = [], []
            for k in range(4):
                mv = RED_MOVE.read(mon["moves"], RED_MOVE.size * k)
                if not mv["flags"] & 1:
                    continue
                mid = mv["id"]
                ok, why = self.move_usable(m, mv)
                if ok and grey and mid in self.DMV_GREY:
                    ok, why = False, "pas ici"
                marks = ([f"marquée « {self.action_name(30)} » : L+A la lance"] if own and mv["flags"] & 8 else []) + \
                        (["★ : le coéquipier s'en sert"] if not own and mv["flags"] & 4 else []) + \
                        (["liée à la précédente : elles partent ensemble"] if k and mv["flags"] & 2 else []) + \
                        ([f"grisée, inutilisable : {why}"] if not ok else [])
                rows.append(f"{self.game_move(mid)}{'%+d' % mv['ginseng'] if mv['ginseng'] else ''} PP {mv['pp']}/{self.move_pp(mid)}"
                            + (" (" + " ; ".join(marks) + ")" if marks else ""))
                ids.append(mid)
            if not rows:
                continue
            if words[i] == self.DMV_AT[0]:
                if n != len(rows) or row >= n:
                    continue
                help_ = " / ".join(s.strip() for s in self.clean(self.dungeon_raw(self.DMV_HELP)).split("\n") if s.strip())
                tail = (keys.replace("pour valider", "ouvre le menu de l'attaque ("
                                     + (" / ".join(self.action_name(a) for a in (20, 30, 29)) if own else
                                        f"{self.action_name(31)} : le coéquipier s'en sert ou non / {self.action_name(29)}") + ")")
                        + (" ; \"left\" / \"right\" : la page d'un autre membre de l'équipe" if pages > 1 else "")
                        + " ; \"r+down\" / \"r+up\" déplace l'attaque (ses liens avec elle), \"select\" : "
                        + ("la marque « Set » (L+A lance l'attaque marquée)" if own else "★ : le coéquipier s'en sert ou non")
                        + (f" ; aide du jeu : {help_}" if help_ else ""))
                return (f"liste des attaques à l'écran ({title}"
                        + (f", page {page + 1}/{pages}" if pages > 1 else "") + ")"
                        + " : " + " / ".join(f"{k + 1}) {s}" for k, s in enumerate(rows))
                        + f" (le curseur est sur {row + 1}) {rows[row].split(' (')[0]} : {tail})")
            acts = self.sub_actions()
            at = self.u(self.DMV_ROW)
            if wins[1][:3] == (22, 4, 6) and acts and n == len(acts) and row < n and at < len(rows):
                return ("menu de l'attaque " + rows[at] + f" à l'écran ({title}) : "
                        + " / ".join(f"{k + 1}) {s}" for k, s in enumerate(acts))
                        + f" (le curseur est sur {row + 1}) {acts[row]} : {keys})")
        return ""

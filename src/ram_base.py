"""Shared parts of the Game Boy / Game Boy Color RAM readers (ram_gen1.py, ram_gen2.py): the charsets and their
text, species / status / ball helpers, the player's head on the minimap, the window's palette, and Reader, the common
base class. Module ram re-exports every name. Each generation declares its memory structures (layout.Layout: party /
box / battle structs, map objects...) at the top of its own module; Reader.read_struct reads one.
"""
import re

import numpy as np

import games
from reader import KANTO_BADGES, GameReader, exp_curve, not_available  # noqa: F401  (KANTO_BADGES: re-exported)

FACING_NAMES = {0: "down", 4: "up", 8: "left", 0xC: "right"}
JOHTO_BADGES = ["Zephyr", "Hive", "Plain", "Fog", "Storm", "Mineral", "Glacier", "Rising"]
TYPES = {0x00: "NORMAL", 0x01: "FIGHTING", 0x02: "FLYING", 0x03: "POISON", 0x04: "GROUND", 0x05: "ROCK",
         0x06: "BIRD", 0x07: "BUG", 0x08: "GHOST", 0x09: "STEEL", 0x13: "???", 0x14: "FIRE", 0x15: "WATER", 0x16: "GRASS",
         0x17: "ELECTRIC", 0x18: "PSYCHIC", 0x19: "ICE", 0x1A: "DRAGON", 0x1B: "DARK"}
STATUS_BITS = [(3, "PSN"), (4, "BRN"), (5, "FRZ"), (6, "PAR")]

# Gen 1/2 charset -> text (Gen 2 shares these codes for everything shown here)
CHARS = {0x7F: " ", 0x9A: "(", 0x9B: ")", 0x9C: ":", 0x9D: ";", 0x9E: "[", 0x9F: "]",
         0xE0: "'", 0xE1: "PK", 0xE2: "MN", 0xE3: "-", 0xE6: "?", 0xE7: "!", 0xE8: ".",
         0xEC: "▷", 0xED: "▶", 0xEE: "▼", 0xEF: "♂", 0xF0: "¥", 0xF1: "×", 0xF3: "/",
         0xF4: ",", 0xF5: "♀", 0xBA: "é", 0x79: "┌", 0x7A: "─", 0x7B: "┐", 0x7C: "│",
         0x7D: "└", 0x7E: "┘", 0x6D: ":", 0x71: "'", 0x72: "\"",
         # contractions (one tile each) and Gen 2's é
         0xBB: "'d", 0xBC: "'l", 0xBD: "'s", 0xBE: "'t", 0xBF: "'v", 0xE4: "'r", 0xE5: "'m", 0xEA: "é"}
for _i in range(26):
    CHARS[0x80 + _i] = chr(65 + _i)
    CHARS[0xA0 + _i] = chr(97 + _i)
for _i in range(10):
    CHARS[0xF6 + _i] = str(_i)


# --- Gen 1 / 2 text codes ----------------------------------------------------------------------------------------
# A Gen 1 / 2 text is a run of bytes, one per character (the charmaps of data/charmaps), with control codes among
# them. The codes this code reads, by their names in pret's charmap.asm (pokered, pokecrystal) and
# macros/scripts/text.asm:
TX_END = 0x50       # "@": the end of every string (names, categories, Pokédex texts, menus)
DEX_END = 0x5F      # "<DEXEND>": Gen 1's Pokédex texts end with it instead; the game prints a "." for it
POKE = 0x54         # "#": the word "POKé" in one byte (Japanese ROMs: "<POKEMON>", ポケモン)
SPACE = 0x7F        # " "
NEXT = 0x4E         # "<NEXT>": go to the next line (the item descriptions' lines, Gen 2's Pokédex lines)
DEX_LINE_BREAKS = {  # the codes that end a line in a Pokédex text (each becomes "\n")
    0x49: "<PAGE>",  # Gen 1: the entry's second page (Gen 2's 0x49 is "<MOM>", never in a Pokédex text)
    0x4E: "<NEXT>",
    0x4F: "<LINE>",  # the box's second line
    0x51: "<PARA>",  # a new paragraph (the box cleared)
    0x55: "<CONT>",  # scroll one line up
}
TX_START = 0x00     # macros/scripts/text.asm `text`: the command that opens a text (the start of a `text_far` target)
TX_FAR = 0x17       # `text_far label`: the text is elsewhere: TX_FAR, its CPU address (u16), its ROM bank
# a name's first byte while the game has not written it yet: the cleared RAM (0x00, or 0xFF) or an empty name
# (TX_END at once): no save loaded (the title screen, the intro)
NAME_NOT_SET = (0x00, TX_END, 0xFF)
ITEM_SLOTS = 256     # item ids are a byte; 0 is "no item": the tables read are for ids 1 to 255
ITEM_DESC_MAX = 80   # bytes: an item description is 2 lines of 18 letters; no TX_END within this: not a text


# each game's charset, read from its disassembly's charmap (data/charmaps): Western ROMs skip the kana that
# share codes with letters; the French Gen 2 ROMs (no charmap of their own) take the French Gen 1 accents.
CHARMAPS = {("E", 1): ["gen1_en.asm"], ("F", 1): ["gen1_fr.asm"], ("J", 1): ["gen1_jp.asm"],
            ("E", 2): ["gen2_en.asm"], ("F", 2): ["gen2_en.asm", "gen1_fr.asm@ba-df"]}
_charsets = {}


def _is_kana(s):
    return any(0x3000 <= ord(c) <= 0x30FF or 0xFF00 <= ord(c) <= 0xFFEF for c in s)


def charset(name):
    """code -> text for this game's ROM language (cached)."""
    g = games.GAMES[name]
    key = (g["lang"], g["gen"])
    if key in _charsets:
        return _charsets[key]
    jp = g["lang"] == "J"
    out = {}
    for spec in CHARMAPS[key]:
        fname, _, span = spec.partition("@")
        lo, hi = (int(x, 16) for x in span.split("-")) if span else (0, 0xFF)
        seen = _charmap(fname, lo, hi, jp)
        if span:
            out.update(seen)
        else:
            for code, s in seen.items():
                out.setdefault(code, s)
    for code, s in CHARS.items():  # what the charmaps leave out (box corners, PK MN, menu arrows...)
        if not jp or code in (0x79, 0x7A, 0x7B, 0x7C, 0x7D, 0x7E, 0xE1, 0xE2, 0xEC, 0xED, 0xEE):
            out.setdefault(code, s)
    out[SPACE] = " "
    out[0xED] = "▶"  # the Japanese charmap names the town map's ▲ first
    if not jp:
        out[POKE] = "POKé"
    _charsets[key] = out
    return out


def _charmap(fname, lo, hi, jp):
    """charset, one charmap file's codes lo..hi: code -> text (the first name of a code; Japanese: NFKC, and the
    katakana where a hiragana shares its tile; else no kana)."""
    import re
    import unicodedata
    seen = {}
    text = (games.DATA / "charmaps" / fname).read_text(encoding="utf-8")
    for m in re.finditer(r'^\s*charmap\s+"([^"]*)",\s*\$([0-9a-fA-F]{2})\s*(?:;.*)?$', text, re.M):
        s, code = m.group(1), int(m.group(2), 16)
        if not lo <= code <= hi or s.startswith("<") or s == "@" or code in seen:
            continue
        if not jp and _is_kana(s):
            continue
        seen[code] = unicodedata.normalize("NFKC", s) if jp else s
    if jp:  # へ/ヘ, べ/ベ, ぺ/ペ, り/リ share a tile: the katakana (names are in katakana)
        for m in re.finditer(r'^\s*charmap\s+"([゠-ヿ])",\s*\$([0-9a-fA-F]{2})', text, re.M):
            if lo <= int(m.group(2), 16) <= hi:
                seen[int(m.group(2), 16)] = m.group(1)
    return seen


def _hira_context(s):
    """へ/ヘ, べ/ベ, ぺ/ペ, り/リ share a tile (read as katakana): hiragana next to hiragana."""
    hira = lambda c: "ぁ" <= c <= "ゟ"  # noqa: E731
    out = list(s)
    for i, c in enumerate(s):
        if c in "ヘベペリ":
            near = [s[j] for j in (i - 1, i + 1) if 0 <= j < len(s)]
            if any(hira(n) for n in near):
                out[i] = chr(ord(c) - 0x60)
    return "".join(out)


def rom_field(layout, data, name, base=0):
    """layout.get(data, name, base) for bytes that may end before the field (a pointer read from the ROM): an
    IndexError then, as indexing the bytes would raise (the callers catch it)."""
    f = layout.fields[name]
    if base + f.offset + f.size > len(data):
        raise IndexError(f"{layout.name}.{name}: past the data's end")
    return f.decode(data, base)


def text_of(data, chars=None):
    chars = chars or CHARS
    s = ""
    for b in data:
        if b == TX_END:
            break
        s += chars.get(b, "?")
    return s


def species_name(names, sp):
    """A species index's name; glitch indices (no name in the ROM's table: Gen 1 index 0 and 191-255) read
    "GLITCH-0xNN", Gen 2's egg marker 0xFD "EGG" (MissingNo. has its own name in the table)."""
    return names.get(sp) or ("EGG" if sp == 0xFD else f"GLITCH-{sp:#04x}")


WORD = re.compile(r"[^\W_]{2,}")   # 2+ letters / digits side by side (\w without the underscore)
TEXT_MIN_LETTERS = 6                # letters in words on screen: some text is up
TEXT_MIN_WORD = 3                   # ... one word at least this long


def has_text(rows):
    """Some text on the screen (rows: screen_text). Only letters in words count: map tiles may share a letter's tile
    number (Rocket Base B1F's floor reads "P·P·P·P": `text` took it for a message and pressed A at a grunt, who talked
    again, five times; seen 2026-12-01 in Crystal)."""
    words = [w for row in rows for w in WORD.findall(row)]
    return sum(map(len, words)) >= TEXT_MIN_LETTERS and any(len(w) >= TEXT_MIN_WORD for w in words)


# --- the battle screen's HP bars, as the game draws them ----------------------------------------------------------
# The real HP (wBattleMonHP, wEnemyMonHP) drops at once when a move hits; the game then drains the bar a pixel at a
# time (pokecrystal's AnimateHPBar, pokered's UpdateHPBar): the window's cards follow the bar (`hp_shown`), not the
# number the bar will reach. DrawHPBar (both): the "HP:" label (2 tiles), HP_BAR_TILES bar tiles, an end tile; a bar
# tile is `empty + its pixels` (0-8).
HP_BAR_TILES = 6
HP_BAR_PIXELS = 8 * HP_BAR_TILES     # 48
# generation -> (the label's 2 tiles, the empty bar tile)
HP_BAR_GLYPHS = {1: ((0x71, 0x62), 0x63),    # pokered DrawHPBar: "HP:" $71 $62, empty $63, full $6b
                 2: ((0x60, 0x61), 0x62)}    # pokecrystal DrawHPBar: "HP:" $60 $61, empty $62, full $6a
# where the label starts (column, row) on the battle screen, both generations: hlcoord 2, 2 (the opponent's box),
# hlcoord 10, 9 (the player's); the player's HP number is on the row under its bar ("77/ 77")
HP_BAR_AT = {"enemy": (2, 2), "player": (10, 9)}
HP_NUMBER = re.compile(r"(\d+)/\s*(\d+)")


def bar_pixels(hp, max_hp):
    """The bar of `hp` (ComputeHPBarPixels / GetHPBarLength): hp × 48 / max rounded down, 1 pixel when the Pokémon
    still has HP and that gives 0."""
    if max_hp <= 0:
        return 0
    px = hp * HP_BAR_PIXELS // max_hp
    return 1 if hp > 0 and px == 0 else min(px, HP_BAR_PIXELS)


# the opponent's battle status byte that marks Transform (Gen 1 wEnemyBattleStatus3, Gen 2 wEnemySubStatus5: bit 3)
TRANSFORMED = 1 << 3


def stale_foe(enemy, foes, transformed):
    """Gen 1 / 2, a trainer's battle: True when the opponent read (wEnemyMon) is none of this trainer's Pokémon
    (`foes`: the party's structs; same species and DVs). The game loads the trainer's party as the battle starts but
    fills wEnemyMon only when his first Pokémon is sent out: until then it still holds the last battle's (the previous
    trainer's last Pokémon, K.O.), which the window showed as this battle's opponent. A transformed Pokémon took its
    target's species and DVs: never stale."""
    return bool(foes) and not transformed and not any(
        f["species"] == enemy["species"] and f["dvs"] == enemy["dvs"] for f in foes)


def shown_hp(hp, max_hp, pixels, number=None):
    """The HP a battle's box shows while the bar drains: the player's box prints it (`number`, as read on screen; it
    counts down 1 HP at a time, the bar's pixels lag behind it); the opponent's only has the bar: the HP of its pixels,
    `hp` itself once the bar has reached it. `hp` when no bar is on screen (a menu over it)."""
    if pixels is None or max_hp <= 0:
        return hp
    if number is not None and 0 <= number <= max_hp:
        return number
    if pixels == bar_pixels(hp, max_hp):
        return hp
    return round(pixels * max_hp / HP_BAR_PIXELS)


def ball_state(hp, status):
    """A trainer's Pokémon as its ball shows in a battle: "ko", "status" (asleep, poisoned...) or "ok"."""
    return "ko" if not hp else "status" if status else "ok"


def status_text(b):
    if b & 7:
        return "SLP"
    return " ".join(name for bit, name in STATUS_BITS if b >> bit & 1)


# Gen 1 / 2's growth rates (the base stats' byte) -> reader.EXP_CURVES (any other: medium fast)
GROWTH_RATES = {1: "slightly_fast", 2: "slightly_slow", 3: "medium_slow", 4: "fast", 5: "slow"}


def exp_for(level, rate):
    return exp_curve(GROWTH_RATES.get(rate), level)


# --- the player's head on the minimap (player_icon) -------------------------------------------------------------------
# Gen 1 and Gen 2 overworld sprites are 16x16 frames of 4 tiles (top left, top right, bottom left, bottom right); the
# first three are the standing ones: down, up, left. Right is the left frame mirrored (the games flip it in OAM).
# The head is the frame's top rows (cap / hair and face), cut to its pixels; colour 0 is transparent.
HEAD_ROWS = 10
HEAD_FRAMES = {"down": 0, "up": 1, "left": 2, "right": 2}
_window_palette = {}


def overworld_frame(rom, at, k):
    """Colour numbers (16x16) of frame k of the overworld sprite whose tiles start at ROM offset `at`."""
    import icons
    t = [icons.tile_2bpp(bytes(rom[at + 16 * (4 * k + j):at + 16 * (4 * k + j) + 16])) for j in range(4)]
    return np.vstack([np.hstack(t[:2]), np.hstack(t[2:])])


def head_png(path, rom, at, facing, colours, rows=HEAD_ROWS):
    """Writes the head of the standing frame for `facing` as an RGBA picture (colours: 4 (r, g, b), the first one
    transparent; no scaling: the window scales by whole multiples) unless the file exists; returns its path."""
    from PIL import Image
    if not path.exists():
        idx = overworld_frame(rom, at, HEAD_FRAMES[facing])[:rows]
        if facing == "right":
            idx = idx[:, ::-1]
        ys, xs = np.nonzero(idx)
        idx = idx[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        pal = np.array([(0, 0, 0, 0)] + [(*c, 255) for c in colours[1:]], np.uint8)
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(pal[idx], "RGBA").save(path)
    return str(path)


def cgb_rgb(v):
    """A CGB colour (BGR555) as PyBoy draws it (each 5-bit channel shifted left 3): the window's screen."""
    return (v & 31) << 3, (v >> 5 & 31) << 3, (v >> 10 & 31) << 3


def window_palette():
    """The DMG colouring the window shows (server.PALETTE_FILE, written when the owner picks one in the palette menu;
    "gbc", the game's own Game Boy Color palette, by default). Read again only when the file changes."""
    p = games.RUNTIME / "palette.txt"
    try:
        stamp = p.stat().st_mtime_ns
    except OSError:
        return "gbc"
    if _window_palette.get("stamp") != stamp:
        try:
            name = p.read_text().strip()
        except OSError:
            name = ""
        _window_palette.update(stamp=stamp, name=name if name in games.DMG_PALETTES else "gbc")
    return _window_palette["name"]


class Reader(GameReader):
    """Common parts. Subclasses set the addresses, the ROM tables and party_struct (their party_struct Layout)."""
    gen = 0
    party_struct = None
    battle_struct = None   # (wBattleMon / wEnemyMon's Layout)

    def __init__(self, name, pyboy):
        self.name, self.pyboy, self.mem = name, pyboy, pyboy.memory
        self.s = lambda sym: games.addr(name, sym)
        self.rom = games.rom_path(name).read_bytes()
        self.maps = games.map_names(name)
        self.chars = charset(name)
        # Japanese ROMs: names of 5 letters (+ terminator), species names of 5 (Western: 10 + 1, 10)
        self.jp = games.GAMES[name]["lang"] == "J"
        self.name_len = 6 if self.jp else 11
        # the battle menu's first word, as tiles (its menu is up when they are on screen)
        word = {"E": "FIGHT", "F": "ATTAQ", "J": "たたかう"}[games.GAMES[name]["lang"]]
        inv = {}
        for code, s in self.chars.items():
            inv.setdefault(s, code)
        self.fight_tiles = bytes(inv[c] for c in word)
        self.tilemap = self.s("wTileMap" if self.gen == 1 else "wTilemap")

    # memory -------------------------------------------------------------------------------
    def rd(self, a):
        return self.mem[a]

    def rds(self, a, n):
        return bytes(self.rd(a + i) for i in range(n))

    def u16(self, a):
        return (self.rd(a) << 8) | self.rd(a + 1)

    def read_struct(self, layout, a):
        """The structure `layout` (layout.Layout) in memory at `a`, every field decoded (self.rd's banks)."""
        return layout.read(self.rds(a, layout.size))

    def rom_text_list(self, sym, count, size=None):
        """Names stored back to back: fixed size, or each ended by TX_END ("@") when size is None."""
        o, out = games.rom_offset(self.name, sym), []
        for _ in range(count):
            if size:
                out.append(text_of(self.rom[o:o + size], self.chars))
                o += size
            else:
                end = self.rom.index(TX_END, o)
                out.append(text_of(self.rom[o:end], self.chars))
                o = end + 1
        return out

    def tiles(self):
        return bytes(self.mem[self.tilemap:self.tilemap + 360])

    def screen_text(self):
        """The 20x18 tile buffer as text. Non-text tiles become '·'."""
        t = self.tiles()
        if not self.jp:
            return ["".join((self.chars.get(t[r * 20 + c]) or "·")[0] for c in range(20)) for r in range(18)]
        # Japanese: the screen draws ゛/゜ on the row above the kana; tiles below 0x60 are graphics (the
        # voiced kana codes only exist in strings)
        import unicodedata
        marks = {0xE5: "゙", 0xE4: "゚"}
        rows = []
        for r in range(18):
            row = ""
            for c in range(20):
                code = t[r * 20 + c]
                if code in marks and r < 17 and 0x60 <= t[(r + 1) * 20 + c] < 0xE0:
                    row += " "
                    continue
                ch = (self.chars.get(code) if code >= 0x60 else None) or "·"
                above = t[(r - 1) * 20 + c] if r else 0
                if above in marks:
                    ch = unicodedata.normalize("NFC", ch + marks[above])
                row += ch[0]
            rows.append(_hira_context(row))
        return rows

    # the battle screen's HP bars --------------------------------------------------------------------------------
    def hp_bar(self, side):
        """The pixels (0-48) of `side`'s HP bar ("enemy" / "player") on the battle screen, None when it is not there
        (a menu or the party screen over it, a Pokémon coming out): its label at its place, then bar tiles filled
        from the left (full ones, at most one partial, empty ones)."""
        label, empty = HP_BAR_GLYPHS[self.gen]
        c, r = HP_BAR_AT[side]
        t, at = self.tiles(), r * 20 + c
        if tuple(t[at:at + 2]) != label:
            return None
        fills = [x - empty for x in t[at + 2:at + 2 + HP_BAR_TILES]]
        if not all(0 <= f <= 8 for f in fills) or any(a < 8 and b > 0 for a, b in zip(fills, fills[1:])):
            return None
        return sum(fills)

    def hp_number(self):
        """The HP number of the player's box ("77/ 77", the row under its bar): (hp, max HP), or None."""
        c, r = HP_BAR_AT["player"]
        m = HP_NUMBER.search(self.screen_text()[r + 1][c:])
        return (int(m.group(1)), int(m.group(2))) if m else None

    BAR_REDRAW = 3   # (looks in a row, one a frame)
    ACTIVE = {1: "wPlayerMonNumber", 2: "wCurBattleMon"}   # (the player's Pokémon on the field: its party slot)

    def hp_bars(self):
        """The HP the battle's bars show at this frame: [("enemy" / "player", place, HP)]: place 0 for the opponent, the
        party slot for the player's; a side without a bar on screen is left out ([] outside battles). Never raises.
        A bar still at its HP that suddenly reads otherwise is the game drawing the box again (its tiles are written
        from the left: 16 of 48 pixels for one frame, seen in Crystal), not a hit: kept until it lasts BAR_REDRAW."""
        try:
            if not self.in_battle():
                return []
            out, hp, top = [], self.battle_struct.offset("hp"), self.battle_struct.offset("max_hp")
            for side, sym in (("enemy", "wEnemyMon"), ("player", "wBattleMon")):
                bar, at = self.hp_bar(side), self.s(sym)
                if bar is None:
                    continue
                now, full, number = self.u16(at + hp), self.u16(at + top), None
                still, seen = bar_pixels(now, full), self.__dict__.setdefault("_bars_still", {})
                if bar == still:
                    seen[side] = now, full, 0
                elif seen.get(side, ())[:2] == (now, full) and seen[side][2] < self.BAR_REDRAW:
                    seen[side], bar = (now, full, seen[side][2] + 1), still
                if side == "player":
                    got = self.hp_number()
                    number = got[0] if got and got[1] == full else None
                if full:
                    out.append((side, 0 if side == "enemy" else self.rd(self.s(self.ACTIVE[self.gen])),
                                shown_hp(now, full, bar, number)))
            return out
        except Exception:  # noqa: BLE001  (called at every frame: never in the way of the game)
            return []

    def battle_hp(self, enemy, party, active):
        """A battle's HP for the window's cards. The active Pokémon (party slot `active`) takes its HP and status
        from its battle copy wBattleMon: the party's copy is only written back at some moments (UpdateBattleMonInParty:
        its card stood still until the next message). Both sides get `hp_shown`, the HP the battle's boxes show while
        their bar drains (shown_hp)."""
        mon = next((m for m in party if m["slot"] == active), None)
        bm = self.read_struct(self.battle_struct, self.s("wBattleMon"))
        if mon and species_name(self.species, bm["species"]) == mon["species"] and bm["max_hp"] == mon["max_hp"] \
                and bm["level"] == mon["level"]:
            mon["hp"], mon["status"] = bm["hp"], status_text(bm["status"])
        # (only with the bar on screen: without `hp_shown` the card slides to the new HP by itself)
        bar = self.hp_bar("player")
        if mon and bar is not None:
            number = self.hp_number()
            shown = number[0] if number and number[1] == mon["max_hp"] else None
            mon["hp_shown"] = shown_hp(mon["hp"], mon["max_hp"], bar, shown)
        bar = self.hp_bar("enemy")
        if bar is not None:
            enemy["hp_shown"] = shown_hp(enemy["hp"], enemy["max_hp"], bar)

    def item_name(self, item):
        """ROM item name; Gen 1 HMs/TMs (0xC4+) have no name in the table."""
        if item < len(self.item_names) and self.item_names[item]:
            return self.item_names[item]
        if item >= 0xC9:
            return f"TM{item - 0xC8:02d}"
        if item >= 0xC4:
            return f"HM{item - 0xC3:02d}"
        return f"item#{item}"

    def item_ids(self):
        """Item name -> the game's item number (the bag's icons are told by number)."""
        if not hasattr(self, "_item_ids"):
            self._item_ids = {}
            for i in range(1, 256):
                self._item_ids.setdefault(self.item_name(i), i)
        return self._item_ids

    def item_descs(self):
        """Item name -> its description in the ROM's language (the window's bag bubble). Gen 2: ItemDescriptions, a
        pointer per item (u16, a CPU address into the table's own bank), the text's lines parted by NEXT and ended by
        TX_END. {} in Gen 1 (its items have no description) and when the ROM's symbols do not name the table."""
        if hasattr(self, "_item_descs"):
            return self._item_descs
        import lang
        self._item_descs = {}
        try:
            o = games.rom_offset(self.name, "ItemDescriptions")
        except (KeyError, OSError, ValueError):
            o = None
        if o is None and self.gen == 2:
            o = self.item_descs_ported()
        for i in range(1, ITEM_SLOTS) if o is not None else ():
            p = int.from_bytes(self.rom[o + 2 * (i - 1):o + 2 * i], "little")
            a = games.gb_rom_offset(games.gb_bank_of(o), p)
            if p not in games.GB_SWITCHABLE or a + 1 >= len(self.rom):
                continue
            raw = bytes(self.rom[a:a + ITEM_DESC_MAX]).split(bytes([TX_END]))[0]
            # (18 letters a line: words are cut there, capitals too: "POKé-" / "MON")
            text = lang.tidy("\n".join(text_of(part, self.chars) for part in raw.split(bytes([NEXT]))), narrow=True)
            if text and len(raw) < ITEM_DESC_MAX:
                self._item_descs.setdefault(self.item_name(i), text)
        return self._item_descs

    def item_descs_ported(self):
        """French Gold / Silver (symbols ported without ItemDescriptions): where the English ROMs have it, two banks
        after ItemNames, at a bank's start, its first text right behind its 256 pointers (u16 each: the first
        pointer is $4000 + 256 x 2 = $4200). None when the ROM is not so."""
        try:
            guess = games.rom_offset(self.name, "ItemNames") + 2 * games.GB_BANK_SIZE
            first = int.from_bytes(self.rom[guess:guess + 2], "little")
        except (KeyError, OSError, ValueError, IndexError):
            return None
        behind_256_pointers = games.GB_SWITCHABLE.start + 2 * 256
        return guess if guess % games.GB_BANK_SIZE == 0 and first == behind_256_pointers else None

    def move_list(self, ids_at, pp_at=None):
        out = []
        for k in range(4):
            mid = self.rd(ids_at + k)
            if not mid or mid not in self.moves:
                continue
            m = dict(self.moves[mid])
            if pp_at is not None:
                raw = self.rd(pp_at + k)
                m["max_pp"] = m["pp"] + (raw >> 6) * (m["pp"] // 5)
                m["pp"] = raw & 0x3F
            out.append(m)
        return out

    def moves_raw(self, ids, pps):
        """move_list's form from a box struct's bytes: the move numbers, their PP bytes (PP ups in the top 2 bits)."""
        out = []
        for mid, raw in zip(ids, pps):
            if not mid or mid not in self.moves:
                continue
            m = dict(self.moves[mid])
            m["max_pp"] = m["pp"] + (raw >> 6) * (m["pp"] // 5)
            m["pp"] = raw & 0x3F
            out.append(m)
        return out

    def box_card(self, raw, b, sp, level, dvs, box, base, rate):
        """A boxed Pokémon's team-card fields (Gen 1 / 2; box: the generation's box_struct Layout, at offset b of
        raw): stats worked out (boxmon.stats12), the experience bar's ends; its HP full (Gen 1's own HP set by the
        caller)."""
        import boxmon
        exp, statexp = box.get(raw, "exp", b), box.get(raw, "stat_exp", b)
        out = {"exp": exp, "exp_level": exp_for(level, rate), "exp_next": exp_for(level + 1, rate) if level < 100 else 0,
               "status": ""}
        if base:
            hp, stats = boxmon.stats12(base, (dvs >> 12, dvs >> 8 & 15, dvs >> 4 & 15, dvs & 15), statexp, level)
            out.update(hp=hp, max_hp=hp, stats=stats)
        return out

    def lead_move_count(self):
        return sum(1 for m in self.read_struct(self.party_struct, self.party_mon)["moves"] if m)

    def max_damage(self, k, i=0):
        """The never-caught guard's bound (server.unowned_guard), Gen 1 and 2: (the most HP move k (1-4) of the
        Pokémon on the field (wBattleMon, not party slot 1) can take from the wild foe (wEnemyMon), critical hit
        included; its HP now; the move's name), or None when not known (no move there; i > 0: no double battle before
        Gen 3). damage12.py does the formula."""
        import damage12
        if i or not 1 <= k <= 4:
            return None
        got = (damage12.gen1 if self.gen == 1 else damage12.gen2)(self, k)
        return got and (got[0], got[1], self.moves[got[2]]["name"])

    # the PC's boxes -------------------------------------------------------------------------------
    def box_list(self, raw, cap, size, mon):
        """One box's places from its bytes (count, species list ended by 0xFF, `cap` box structs of `size` bytes,
        the OT names, the nicknames): [mon(raw, k, struct offset, nickname) | None] x cap, the Pokémon at the
        first places as the game keeps them; None when the bytes are no box (count too big, no 0xFF after the
        list: a box never written)."""
        if not raw:
            return [None] * cap
        count = raw[0]
        if count > cap or raw[1 + count] != 0xFF:
            return None
        at, n = 2 + cap, self.name_len
        nicks = at + size * cap + n * cap
        out = [mon(raw, k, at + size * k, text_of(raw[nicks + n * k:nicks + n * (k + 1)], self.chars))
               for k in range(count)]
        return out + [None] * (cap - count)

    def box_result(self, key, cur, names, build):
        """The boxes' schema, built again only when the raw boxes (`key`) changed: peek asks several times a second."""
        old = getattr(self, "_boxes_last", None)
        if old and old[0] == key:
            return old[1]
        out = {"current": cur, "capacity": 0, "boxes": []}
        for k, name in enumerate(names):
            mons = build(k)
            out["boxes"].append({"name": name, "mons": mons})
        out["capacity"] = len(out["boxes"][0]["mons"]) if out["boxes"] else 0
        self._boxes_last = (key, out)
        return out

    # overridden ---------------------------------------------------------------------------
    def in_battle(self):
        return self.rd(self.battle)

    @not_available
    def walk_grid(self):
        return None

    @not_available
    def player_icon(self):
        """Path of a PNG of the player's head as the game draws him now (full_map's "player_icon"), None when not
        known."""
        return None

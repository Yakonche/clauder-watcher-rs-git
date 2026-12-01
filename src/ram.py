"""Reading game state from RAM/ROM, for every supported game (see games.py).

All addresses come from pret's symbol files, so one reader per generation serves several ROMs:
Gen1Reader for Red/Blue/Yellow (US), Gen2Reader for Crystal (US 1.1).
"""
import zlib
from collections import deque

import numpy as np

import games
import mapart

FACING_NAMES = {0: "down", 4: "up", 8: "left", 0xC: "right"}
KANTO_BADGES = ["Boulder", "Cascade", "Thunder", "Rainbow", "Soul", "Marsh", "Volcano", "Earth"]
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


# each game's charset, read from its disassembly's charmap (data/charmaps): Western ROMs skip the kana that
# share codes with letters; the French Gen 2 ROMs (no charmap of their own) take the French Gen 1 accents.
CHARMAPS = {("E", 1): ["gen1_en.asm"], ("F", 1): ["gen1_fr.asm"], ("J", 1): ["gen1_jp.asm"],
            ("E", 2): ["gen2_en.asm"], ("F", 2): ["gen2_en.asm", "gen1_fr.asm@ba-df"]}
_charsets = {}


def _is_kana(s):
    return any(0x3000 <= ord(c) <= 0x30FF or 0xFF00 <= ord(c) <= 0xFFEF for c in s)


def charset(name):
    """code -> text for this game's ROM language (cached)."""
    import re
    import unicodedata
    g = games.GAMES[name]
    key = (g["lang"], g["gen"])
    if key in _charsets:
        return _charsets[key]
    jp = g["lang"] == "J"
    out = {}
    for spec in CHARMAPS[key]:
        fname, _, span = spec.partition("@")
        lo, hi = (int(x, 16) for x in span.split("-")) if span else (0, 0xFF)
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
        if span:
            out.update(seen)
        else:
            for code, s in seen.items():
                out.setdefault(code, s)
    for code, s in CHARS.items():  # what the charmaps leave out (box corners, PK MN, menu arrows...)
        if not jp or code in (0x79, 0x7A, 0x7B, 0x7C, 0x7D, 0x7E, 0xE1, 0xE2, 0xEC, 0xED, 0xEE):
            out.setdefault(code, s)
    out[0x7F] = " "
    out[0xED] = "▶"  # the Japanese charmap names the town map's ▲ first
    if not jp:
        out[0x54] = "POKé"
    _charsets[key] = out
    return out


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


def text_of(data, chars=None):
    chars = chars or CHARS
    s = ""
    for b in data:
        if b == 0x50:
            break
        s += chars.get(b, "?")
    return s


def species_name(names, sp):
    """A species index's name; glitch indices (no name in the ROM's table: Gen 1 index 0 and 191-255) read
    "GLITCH-0xNN", Gen 2's egg marker 0xFD "EGG" (MissingNo. has its own name in the table)."""
    return names.get(sp) or ("EGG" if sp == 0xFD else f"GLITCH-{sp:#04x}")


def has_text(rows):
    return sum(ch.isalnum() for row in rows for ch in row) >= 6


def ball_state(hp, status):
    """A trainer's Pokémon as its ball shows in a battle: "ko", "status" (asleep, poisoned...) or "ok"."""
    return "ko" if not hp else "status" if status else "ok"


def status_text(b):
    if b & 7:
        return "SLP"
    return " ".join(name for bit, name in STATUS_BITS if b >> bit & 1)


def exp_for(level, rate):
    n = level
    if rate == 1:  # slightly fast (Gen 2)
        return 3 * n ** 3 // 4 + 10 * n * n - 30
    if rate == 2:  # slightly slow (Gen 2)
        return 3 * n ** 3 // 4 + 20 * n * n - 70
    if rate == 3:  # medium slow
        return max(0, 6 * n ** 3 // 5 - 15 * n * n + 100 * n - 140)
    if rate == 4:  # fast
        return 4 * n ** 3 // 5
    if rate == 5:  # slow
        return 5 * n ** 3 // 4
    return n ** 3  # medium fast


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


class Reader:
    """Common parts. Subclasses set the addresses and the ROM tables."""
    gen = 0
    party_size = 44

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

    def rom_text_list(self, sym, count, size=None):
        """Names stored back to back: fixed size, or 0x50-terminated when size is None."""
        o, out = games.rom_offset(self.name, sym), []
        for _ in range(count):
            if size:
                out.append(text_of(self.rom[o:o + size], self.chars))
                o += size
            else:
                end = self.rom.index(0x50, o)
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
        pointer per item into the table's own bank, the text's lines parted by 0x4E and ended by 0x50. {} in Gen 1
        (its items have no description) and when the ROM's symbols do not name the table."""
        if not hasattr(self, "_item_descs"):
            import lang
            self._item_descs = {}
            try:
                o = games.rom_offset(self.name, "ItemDescriptions")
            except (KeyError, OSError, ValueError):
                o = None
            if o is None and self.gen == 2:
                # French Gold / Silver (symbols ported without it): as in the English ones, the table opens the
                # second bank after the names', its first text right behind its 256 pointers
                try:
                    guess = games.rom_offset(self.name, "ItemNames") + 0x8000
                    if guess % 0x4000 == 0 and self.rom[guess] | self.rom[guess + 1] << 8 == 0x4200:
                        o = guess
                except (KeyError, OSError, ValueError, IndexError):
                    pass
            for i in range(1, 256) if o is not None else ():
                p = self.rom[o + 2 * (i - 1)] | self.rom[o + 2 * (i - 1) + 1] << 8
                a = o - o % 0x4000 + p - 0x4000
                if not 0x4000 <= p < 0x8000 or a + 1 >= len(self.rom):
                    continue
                raw = bytes(self.rom[a:a + 80]).split(b"\x50")[0]
                # (18 letters a line: words are cut there, capitals too: "POKé-" / "MON")
                text = lang.tidy("\n".join(text_of(part, self.chars) for part in raw.split(b"\x4e")), narrow=True)
                if text and len(raw) < 80:
                    self._item_descs.setdefault(self.item_name(i), text)
        return self._item_descs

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

    def box_card(self, raw, b, sp, level, dvs, statexp_at, base, rate):
        """A boxed Pokémon's team-card fields (Gen 1 / 2): stats worked out (boxmon.stats12), the experience bar's
        ends; its HP full (Gen 1's own HP set by the caller)."""
        import boxmon
        exp = raw[b + statexp_at - 3] << 16 | raw[b + statexp_at - 2] << 8 | raw[b + statexp_at - 1]
        statexp = [boxmon.u16be(raw, b + statexp_at + 2 * i) for i in range(5)]
        out = {"exp": exp, "exp_level": exp_for(level, rate), "exp_next": exp_for(level + 1, rate) if level < 100 else 0,
               "status": ""}
        if base:
            hp, stats = boxmon.stats12(base, (dvs >> 12, dvs >> 8 & 15, dvs >> 4 & 15, dvs & 15), statexp, level)
            out.update(hp=hp, max_hp=hp, stats=stats)
        return out

    def lead_move_count(self):
        return sum(1 for k in range(4) if self.rd(self.party_mon + self.moves_off + k))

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
    def position(self):
        """(map key, x, y): changes whenever the player moves or changes map."""
        raise NotImplementedError

    def in_battle(self):
        raise NotImplementedError

    def walk_grid(self):
        return None

    def player_icon(self):
        """Path of a PNG of the player's head as the game draws him now (full_map's "player_icon"), None when not
        known."""
        return None

    def read_state(self):
        raise NotImplementedError


class Gen1Reader(Reader):
    gen = 1
    party_size = 44
    moves_off = 8

    def __init__(self, name, pyboy):
        super().__init__(name, pyboy)
        s = self.s
        self.map, self.y, self.x = s("wCurMap"), s("wYCoord"), s("wXCoord")
        self.facing = s("wSpritePlayerStateData1FacingDirection")
        self.battle = s("wIsInBattle")
        self.party_count, self.party_mon, self.nicks = s("wPartyCount"), s("wPartyMons"), s("wPartyMonNicks")
        self.enemy = s("wEnemyMon")
        self.sprites = s("wSpriteStateData1")
        self.collision_ptr, self.grass_tile = s("wTilesetCollisionPtr"), s("wGrassTile")
        # ROM tables
        o = games.rom_offset(name, "Moves")
        names = [""] + self.rom_text_list("MoveNames", 165)
        # Japanese Green: the Japanese names of the data tables (sure to be whole, whatever the dump)
        self.names_lang = "J" if self.jp else None
        if self.names_lang:
            import json
            table = json.loads((games.DATA / "gen3" / "moves.json").read_text(encoding="utf-8"))
            names = [""] + [(table[i].get("localised_names") or {}).get(self.names_lang) or names[i] for i in range(1, 166)]
        self.moves = {i: {"name": names[i], "power": self.rom[o + 6 * (i - 1) + 2],
                          "type": TYPES.get(self.rom[o + 6 * (i - 1) + 3], "?"),
                          "acc": round(self.rom[o + 6 * (i - 1) + 4] * 100 / 255),
                          "pp": self.rom[o + 6 * (i - 1) + 5]} for i in range(1, 166)}
        self.species = dict(enumerate(self.rom_text_list("MonsterNames", 190, 5 if self.jp else 10), 1))
        self.item_names = [""] + self.rom_text_list("ItemNames", 97)
        order, base = games.rom_offset(name, "PokedexOrder"), games.rom_offset(name, "BaseStats")
        if self.names_lang:  # the real names, by Pokédex number
            import icons
            for idx in self.species:
                j = icons.names(self.rom[order + idx - 1]).get(self.names_lang)
                if j and 1 <= self.rom[order + idx - 1] <= 151:
                    self.species[idx] = j
        mew = games.symbols(name).get("MewBaseStats") and games.rom_offset(name, "MewBaseStats")
        self.growth = {}
        self.base_stats = {}   # internal index -> (HP, attack, defence, speed, special): a boxed Pokémon's stats
        self.dex = {idx: self.rom[order + idx - 1] for idx in range(1, 191)}  # internal index -> Pokédex
        for idx in range(1, 191):
            dex = self.rom[order + idx - 1]
            if 1 <= dex <= 150 or (dex == 151 and not mew):
                at = base + 28 * (dex - 1)
            elif dex == 151:
                at = mew
            else:
                continue
            self.growth[idx] = self.rom[at + 19]
            self.base_stats[idx] = tuple(self.rom[at + 1:at + 6])

    def fast_text(self):
        """The text speed set to fast (wOptions bits 0-3 = 1), as the options menu would: the agent reads every
        message, a slow one only costs time. None before a game is loaded, "" when it was fast already, else what
        it was (French, for `./g state`)."""
        import game_options
        a = self.s("wOptions")
        if self.rd(self.s("wPlayerName")) in (0x00, 0x50, 0xFF):
            return None
        o = self.rd(a)
        if o & 0x0F == 1:
            return ""
        self.mem[a] = (o & 0xF0) | 1
        return ("RAPIDE", "MOYENNE", "LENTE")[game_options.text_speed(o)]

    def options(self):
        """The options menu as the game has it now (the window's Réglages tab: game_options.build); None before a
        game is loaded. wOptions: bits 0-3 the text delay (1 fast, 3 medium, 5 slow), bit 7 battle animation off,
        bit 6 battle style SET; Yellow also bits 4-5 the sound (mono, earphone 1-3) and wPrinterSettings."""
        import game_options
        if self.rd(self.s("wPlayerName")) in (0x00, 0x50, 0xFF):
            return None
        o = self.rd(self.s("wOptions"))
        values = {"text_speed": game_options.text_speed(o), "battle_scene": o >> 7 & 1, "battle_style": o >> 6 & 1}
        if games.symbols(self.name).get("wPrinterSettings"):
            values["sound"] = o >> 4 & 3
            values["print"] = game_options.printer(self.rd(self.s("wPrinterSettings")))
        return game_options.build(self.name, values)

    def position(self):
        return self.rd(self.map), self.rd(self.x), self.rd(self.y)

    def in_battle(self):
        return self.rd(self.battle)

    def walk_grid(self):
        """9x10 grid of 16px blocks centred on the player: '@' player, '#' wall, '.' walkable, 'N' sprite.
        Same method as PyBoy's Pokémon Gen 1 wrapper (tileset collision list), with this game's addresses."""
        mem = self.mem
        ptr = mem[self.collision_ptr] | (mem[self.collision_ptr + 1] << 8)
        walkable = []
        if mem[0xFFD7] > 0:  # hTileAnimations: outdoor tilesets have grass
            grass = mem[self.grass_tile]
            if grass != 0xFF:
                walkable.append(grass + 0x100)
        for i in range(0x180):
            t = mem[ptr + i]
            if t == 0xFF:
                break
            walkable.append(t + 0x100)
        (scx, scy), _ = self.pyboy.screen.get_tilemap_position()
        tm = np.array(self.pyboy.tilemap_background[:, :])
        tm = np.roll(np.roll(tm, -scy // 8, axis=0), -scx // 8, axis=1)[:18, :20]
        ok = np.isin(tm[1::2, ::2], walkable)
        grid = [["." if ok[r][c] else "#" for c in range(10)] for r in range(9)]
        for i in range(1, 16):
            b = self.sprites + i * 16
            if mem[b] == 0 or mem[b + 2] == 0xFF:  # no picture / off-screen
                continue
            r, c = (mem[b + 4] + 4) // 16, mem[b + 6] // 16
            if 0 <= r < 9 and 0 <= c < 10:
                grid[r][c] = "N"
        grid[4][4] = "@"
        return ["".join(row) for row in grid]

    def full_map(self):
        """The whole current map, one cell per step: '#' blocked, 'T' tree, 'C' a small tree Cut opens, '~' water, 'v < > ^' one-way ledge,
        '.' walkable, '"' tall grass, 'N' person/object,
        'D' warp (door, stairs, cave...). Built from the map's blocks (wOverworldMap, 3-block border)
        decomposed with the tileset's blockset (ROM), then the same collision test as walk_grid
        (bottom-left tile of each 16x16 cell in the tileset's walkable list)."""
        mem, s, rom = self.mem, self.s, self.rom
        bw, bh = mem[s("wCurMapWidth")], mem[s("wCurMapHeight")]
        if not (0 < bw <= 64 and 0 < bh <= 64):
            return None
        bank = mem[s("wTilesetBank")]
        ptr = mem[s("wTilesetBlocksPtr")] | (mem[s("wTilesetBlocksPtr") + 1] << 8)
        blocks_at = bank * 0x4000 + (ptr - 0x4000) if ptr >= 0x4000 else ptr
        cptr = mem[self.collision_ptr] | (mem[self.collision_ptr + 1] << 8)
        walkable = set()
        for i in range(0x180):
            t = mem[cptr + i]
            if t == 0xFF:
                break
            walkable.add(t)
        grass = mem[self.grass_tile] if mem[0xFFD7] > 0 and mem[self.grass_tile] != 0xFF else None
        if grass is not None:
            walkable.add(grass)
        overworld = s("wOverworldMap")
        # what each cell is (trees, water, ledges...: tileset tile ids, see mapart) and a plausible colour for it
        if not hasattr(self, "_tables"):
            self._tables = mapart.gen1_tables(rom, lambda sym: games.rom_offset(self.name, sym))
        tileset = mem[s("wCurMapTileset")]
        counters = {mem[s("wTilesetTalkingOverTiles") + k] for k in range(3)} - {0xFF}
        label = mapart.Labels()
        rows, kinds, colours = [], [], np.zeros((2 * bh, 2 * bw, 3), np.uint8)
        floor = mapart.PLAUSIBLE["sol / chemin" if tileset in mapart.OUTDOOR_TILESETS else "sol"]
        for cy in range(2 * bh):
            row, kind = [], []
            for cx in range(2 * bw):
                block = mem[overworld + (cy // 2 + 3) * (bw + 6) + cx // 2 + 3]
                tile = rom[blocks_at + 16 * block + 4 * ((cy % 2) * 2 + 1) + (cx % 2) * 2]
                ch, name = mapart.gen1_cell(self._tables, tileset, tile, tile in walkable, grass, counters)
                row.append(ch)
                kind.append(label(name))
                c = mapart.plausible(name, floor)
                colours[cy, cx] = (c >> 16 & 255, c >> 8 & 255, c & 255)
            rows.append(row)
            kinds.append(kind)
        gone = self.hidden_sprites()
        for i in range(1, 16):  # people and objects (map coordinates +4), but the ones the game hides now
            if mem[self.sprites + 16 * i] and i not in gone:
                y, x = mem[0xC200 + 16 * i + 4] - 4, mem[0xC200 + 16 * i + 5] - 4
                if 0 <= y < 2 * bh and 0 <= x < 2 * bw:
                    rows[y][x] = "N"
                    kinds[y][x] = label("personnage / objet")
        objects = self.map_objects(2 * bw, 2 * bh)
        def tile_at(cx, cy):   # a cell's bottom-left (collision) tile; outside the map: wOverworldMap's border
            blk = mem[overworld + (cy // 2 + 3) * (bw + 6) + cx // 2 + 3]
            return rom[blocks_at + 16 * blk + 4 * ((cy % 2) * 2 + 1) + (cx % 2) * 2]

        def stand(t):   # the player can be on a cell with this tile (on foot, in the grass, surfing)
            return t in walkable or (t == mapart.WATER_TILE and tileset in self._tables["water"])
        warps = []
        for i in range(min(mem[s("wNumberOfWarps")], 32)):
            e = s("wWarpEntries") + 4 * i
            y, x, dest = mem[e], mem[e + 1], mem[e + 3]
            if 0 <= y < 2 * bh and 0 <= x < 2 * bw:
                if not self.warp_usable(x, y, 2 * bw, 2 * bh, tileset, stand, tile_at):
                    continue
                rows[y][x] = "D"
                warps.append((x, y, self.maps.get(dest, "?") if dest != 0xFF else "sortie (carte précédente)"))
                kinds[y][x] = label(f"passage → {warps[-1][2]}")
        exits = {}
        conn = mem[s("wCurMapConnections")]
        for bit, side, sym in ((3, "nord", "wNorthConnectedMap"), (2, "sud", "wSouthConnectedMap"),
                               (1, "ouest", "wWestConnectedMap"), (0, "est", "wEastConnectedMap")):
            if conn >> bit & 1:
                exits[side] = self.maps.get(mem[s(sym)], "?")
        return {"rows": ["".join(r) for r in rows], "warps": warps, "exits": exits,
                "colors": mapart.hex_rows(colours), "kinds": kinds, "labels": label.names, "objects": objects,
                "player_icon": self.player_icon()}

    # the map's objects (full_map's "objects") ----------------------------------------------------------------------
    # A sprite is told by its graphics: SpriteSheetPointerTable (4 bytes a picture id from 1: pointer, bytes, bank)
    # points at the pictures, whose pret labels name them (PokeBallSprite, BoulderSprite...). The ids differ (Yellow's
    # still sprites come after its Pokémon ones: Poké Ball 0x47, Boulder 0x49; the others 0x3D, 0x3F), the labels do
    # not. One-picture sprites (0x40 bytes: no walking frames) never turn: no facing.
    SPRITE_ITEM = {"PokeBallSprite"}
    SPRITE_THING = {"FossilSprite", "BoulderSprite", "PaperSprite", "PokedexSprite", "ClipboardSprite",
                    "OldAmberSprite"}
    # (their names: games.THINGS keys; a Poké Ball that is no item ball: "ball")
    THING_KEYS = {"FossilSprite": "fossil", "BoulderSprite": "boulder", "PaperSprite": "paper",
                  "PokedexSprite": "pokedex", "ClipboardSprite": "clipboard", "OldAmberSprite": "old_amber",
                  "PokeBallSprite": "ball"}

    def sprite_kinds(self):
        """Picture id -> (kind, still): "item" the Poké Ball, "thing" a boulder / fossil / paper / Pokédex /
        clipboard / Old Amber, "person" the rest (people, the overworld Pokémon, Snorlax); still = one picture."""
        if not hasattr(self, "_sprite_kinds"):
            labels = {}
            for k, at in games.symbols(self.name).items():
                if k.endswith("Sprite") and "." not in k:
                    labels.setdefault(at, k)
            rom, t, out = self.rom, games.rom_offset(self.name, "SpriteSheetPointerTable"), {}
            self._sprite_labels = {}
            for i in range(1, 0x60):
                e = t + 4 * (i - 1)
                lab = labels.get((rom[e + 3], rom[e] | rom[e + 1] << 8))
                if lab:   # (past the table's end the bytes point at no picture)
                    out[i] = ("item" if lab in self.SPRITE_ITEM else "thing" if lab in self.SPRITE_THING
                              else "person", rom[e + 2] <= 0x40)
                    self._sprite_labels[i] = lab
            self._sprite_kinds = out
        return self._sprite_kinds

    def map_templates(self, mid):
        """The map's object templates in its ROM header (MapHeaderBanks / MapHeaderPointers, the object data after
        the border block, the warps and the signs): [(picture, text byte, next byte)] in sprite-slot order (slot i =
        entry i - 1, as LoadMapHeader loads them); text byte bit 7 = an item ball (+1 byte: the item), bit 6 = a
        trainer or a Pokémon fought on the map (+2 bytes: trainer class OPP_xxx (>= 200) or species, then its party /
        level). Cached per map."""
        cache = self.__dict__.setdefault("_templates", {})
        if mid not in cache:
            rom, out = self.rom, []
            try:
                h, at = self.map_header(mid)
                p = h + 10 + 11 * bin(rom[h + 9] & 0x0F).count("1")   # (11 bytes a connection)
                o = at(rom[p] | rom[p + 1] << 8) + 1
                o += 1 + 4 * rom[o]
                o += 1 + 3 * rom[o]
                n, o = rom[o], o + 1
                for _ in range(min(n, 16)):
                    out.append((rom[o], rom[o + 5], rom[o + 6]))   # (+6: a trainer's class, an item ball's item)
                    o += 6 + (2 if rom[o + 5] & 0x40 else 1 if rom[o + 5] & 0x80 else 0)
            except (KeyError, IndexError):
                out = []
            cache[mid] = out
        return cache[mid]

    def map_header(self, mid):
        """(ROM offset of the map's header (MapHeaderBanks / MapHeaderPointers), the function turning a pointer of
        the map's bank into a ROM offset). Header: tileset +0, height / width +1 / +2, blocks +3, text pointers +5,
        script +7, connections +9."""
        rom = self.rom
        hb, hp = games.rom_offset(self.name, "MapHeaderBanks"), games.rom_offset(self.name, "MapHeaderPointers")
        bank = rom[hb + mid]

        def at(a):
            return a if a < 0x4000 else bank * 0x4000 + a - 0x4000
        return at(rom[hp + 2 * mid] | rom[hp + 2 * mid + 1] << 8), at

    def map_trainers(self, mid):
        """Sprite slot -> (event flag byte, bit) of the map's trainers, read from the ROM, cached per map. A trainer:
        its template has bit 6 of the text byte (fought) and a trainer class (+6, OPP_xxx >= 200; below is a
        Pokémon: the legendary birds, Mewtwo, which have trainer headers too) and its text (the map's text
        pointers, header +5; text id = text byte & 0x3F, from 1) is `text_asm; ld hl, <trainer header>` (08 21 lo
        hi; then call TalkToTrainer, or a map's jr to it): the header (12 bytes: the flag's bit, which is also the
        sprite slot (CheckFightingMapTrainers stores it to wSpriteIndex), the sight range, the flag's byte in
        wEventFlags, its texts) is what TalkToTrainer and the sight check read, its flag set once the trainer is
        beaten. Cinnabar Gym's trainers (fought by talking or by a wrong quiz answer) instead start with `text_asm;
        call CinnabarGymSetTrainerHeader; CheckEvent` (08 cd lo hi fa lo hi cb bb: ld a, [flag byte]; bit b, a).
        Gym leaders (a text_asm starting with their own CheckEvent), the rivals, Nugget Bridge's Rocket and the
        Game Corner's Rocket are scripted: not listed. The Elite Four have trainer headers: listed."""
        cache = self.__dict__.setdefault("_trainers", {})
        if mid not in cache:
            rom, out = self.rom, {}
            ev = self.s("wEventFlags")
            try:
                h, at = self.map_header(mid)
                texts = at(rom[h + 5] | rom[h + 6] << 8)
                for slot, (_, tb, cls) in enumerate(self.map_templates(mid), 1):
                    if not tb & 0x40 or cls < 200 or not tb & 0x3F:
                        continue
                    k = texts + 2 * ((tb & 0x3F) - 1)
                    t = at(rom[k] | rom[k + 1] << 8)
                    if rom[t] != 0x08:   # (TX_ASM)
                        continue
                    if rom[t + 1] == 0x21:
                        hd = at(rom[t + 2] | rom[t + 3] << 8)
                        a, bit = rom[hd + 2] | rom[hd + 3] << 8, rom[hd]
                        if bit != slot:   # (not a trainer header: some other pointer)
                            continue
                    elif rom[t + 1] == 0xCD and rom[t + 4] == 0xFA and rom[t + 7] == 0xCB and rom[t + 8] & 0xC7 == 0x47:
                        a, bit = rom[t + 5] | rom[t + 6] << 8, rom[t + 8] >> 3 & 7
                    else:
                        continue
                    if ev <= a + bit // 8 < ev + 0x140:   # (wEventFlags: 2560 flags)
                        out[slot] = (a + bit // 8, bit % 8)
            except (KeyError, IndexError):
                out = {}
            cache[mid] = out
        return cache[mid]

    def hidden_sprites(self):
        """The sprite slots (1-15) the game does not show now: a toggleable-object flag set (IsObjectHidden:
        wToggleableObjectList's slot / index pairs ending with 0xFF, the index's bit in wToggleableObjectFlags;
        "Missable" in the French symbols), and Yellow's Pikachu slot while it is not drawn (image index 0xFF)."""
        mem, syms, out = self.mem, games.symbols(self.name), set()
        lst = syms.get("wToggleableObjectList") or syms.get("wMissableObjectList")
        flags = syms.get("wToggleableObjectFlags") or syms.get("wMissableObjectFlags")
        if lst and flags:
            a = lst[1]
            for _ in range(16):
                if mem[a] == 0xFF:
                    break
                k = mem[a + 1]
                if mem[flags[1] + k // 8] >> (k % 8) & 1:
                    out.add(mem[a])
                a += 2
        pika = syms.get("wSpritePikachuStateData1")
        if pika and mem[pika[1] + 2] == 0xFF:
            out.add((pika[1] - self.sprites) // 16)
        return out

    def map_objects(self, w, h):
        """full_map's "objects": [{"x", "y", "kind", "facing"}] for the sprites of slots 1-15 (wSpriteStateData1:
        picture +0, image index +2 (0xFF: not drawn now), facing +9 (0 down, 4 up, 8 left, 0xC right);
        wSpriteStateData2: map y / x +4 / +5 (+4), movement byte 1 +6 (0xFF stays)) inside the map, but the ones a
        toggleable-object flag hides (IsObjectHidden: wToggleableObjectList's slot / index pairs, the index's bit in
        wToggleableObjectFlags; "Missable" in the French symbols): an item taken, a person gone. A Poké Ball sprite
        whose template is no item ball (Oak's starters, Fuchsia's Voltorb pen, the Power Plant's Voltorb / Electrode)
        is a "thing". Facing: people only; a sprite not drawn that stays facing one way (movement byte 2 in
        wMapSpriteData: 0xD0-0xD3 down / up / left / right) is given that way (its struct keeps 0 until it is first
        drawn). Yellow's Pikachu (wSpritePikachuStateData1, slot 15) while it is drawn. A trainer (map_trainers)
        has "trainer": "new" (its event flag clear: it fights when it sees the player or is spoken to) or
        "beaten"."""
        mem, s, syms = self.mem, self.s, games.symbols(self.name)
        hidden = self.hidden_sprites()
        kinds, tmpl = self.sprite_kinds(), self.map_templates(mem[self.map])
        trainers = self.map_trainers(mem[self.map])
        pika = syms.get("wSpritePikachuStateData1", (0, -1))[1]
        data2, spritedata = s("wSpriteStateData2"), s("wMapSpriteData")
        out = []
        for i in range(1, 16):
            b1, b2 = self.sprites + 16 * i, data2 + 16 * i
            pic = mem[b1]
            if not pic or i in hidden:
                continue
            y, x = mem[b2 + 4] - 4, mem[b2 + 5] - 4
            if not (0 <= y < h and 0 <= x < w):
                continue
            if b1 == pika:
                if mem[b1 + 2] == 0xFF:
                    continue
                kind, still = "person", False
            else:
                kind, still = kinds.get(pic, ("person", False))
                if kind == "item" and i <= len(tmpl) and tmpl[i - 1][0] == pic and not tmpl[i - 1][1] & 0x80:
                    kind = "thing"
            what = games.thing(self.THING_KEYS.get(self._sprite_labels.get(pic))) if kind == "thing" else {}
            facing = None
            if kind == "person" and not still:
                f, m2 = mem[b1 + 9], mem[spritedata + 2 * (i - 1)]
                if mem[b1 + 2] == 0xFF and mem[b2 + 6] == 0xFF and 0xD0 <= m2 <= 0xD3 and b1 != pika:
                    f = (m2 - 0xD0) * 4
                facing = FACING_NAMES.get(f & 0xC)
            out.append({"x": x, "y": y, "kind": kind, "facing": facing, **what})
            if kind == "person" and i in trainers and b1 != pika:
                a, bit = trainers[i]
                out[-1]["trainer"] = "beaten" if mem[a] >> bit & 1 else "new"
        return out

    # the player's head (full_map's "player_icon") -------------------------------------------------------------------
    # The player is sprite slot 0 (picture 1, facing +9); its tiles are RedSprite, or RedBikeSprite on the bike
    # (LoadPlayerSpriteGraphics by wWalkBikeSurfState: 0 walking, 1 bike, 2 surfing, where Seel / Yellow's surfing
    # Pikachu is drawn: the walking head is kept then). Colours: rOBP0 as GBPalNormal sets it on the overworld ($D0:
    # colour 1 white, 2 light, 3 black). DMG games: that shade in the window's colouring of sprites 0
    # (server.dmg_tables: the game's own GBC palette by default; another colouring: its name in the file's name);
    # Yellow (a GBC game): the CGB object palette 0 the game made from rOBP0 and the map's palette, read from the
    # palette RAM (it changes from town to town: one file per colour set, a CRC of the colours in its name).
    OBP0_NORMAL = 0xD0
    HEAD_ROWS = {"RedBikeSprite": 9}   # (the handlebar from row 9 on)

    def player_icon(self):
        try:
            mem, s = self.mem, self.s
            if (self.rd(s("wPlayerName")) in (0x00, 0x50, 0xFF) or not 0 < mem[s("wCurMapWidth")] <= 64
                    or not mem[self.sprites]):
                return None
            facing = FACING_NAMES[mem[self.facing] & 0xC]
            sprite = "RedBikeSprite" if mem[s("wWalkBikeSurfState")] == 1 else "RedSprite"
            if games.GAMES[self.name]["colour"] == "dmg":
                pal = window_palette()
                key = (sprite, facing, pal)
                if key not in self.__dict__.setdefault("_heads", {}):
                    _, _, obj0, _ = games.DMG_PALETTES.get(pal) or games.DMG_PALETTES["gbc"]
                    if obj0 is None:
                        obj0 = games.GBC_AUTO.get(games.GAMES[self.name]["header"], games.GBC_AUTO["POKEMON RED"])[1]
                    ramp = [obj0[self.OBP0_NORMAL >> 2 * i & 3] for i in range(4)]
                    colours = [(c >> 16 & 255, c >> 8 & 255, c & 255) for c in ramp]
                    self._heads[key] = self.head_file(sprite, facing, colours, "" if pal == "gbc" else "-" + pal)
                return self._heads[key]
            # Yellow: palette RAM (rOCPS index, rOCPD data; the index register put back as it was), only while the
            # overworld palettes are the normal ones (a fade or a battle changes them)
            if mem[0xFF48] != self.OBP0_NORMAL or self.rd(self.battle) or not mem[0xFF40] & 0x80:
                return self.__dict__.get("_heads", {}).get(("last", sprite, facing))
            old, raw = mem[0xFF6A], []
            for i in range(8):
                mem[0xFF6A] = i
                raw.append(mem[0xFF6B])
            mem[0xFF6A] = old & 0xBF
            key = (sprite, facing, bytes(raw))
            heads = self.__dict__.setdefault("_heads", {})
            if key not in heads:
                colours = [cgb_rgb(raw[2 * i] | raw[2 * i + 1] << 8) for i in range(4)]
                heads[key] = self.head_file(sprite, facing, colours, "-%06x" % (zlib.crc32(bytes(raw[2:])) & 0xFFFFFF))
            heads[("last", sprite, facing)] = heads[key]
            return heads[key]
        except Exception:  # noqa: BLE001  (the minimap keeps its dot)
            return None

    def head_file(self, sprite, facing, colours, suffix):
        stem = {"RedSprite": "red", "RedBikeSprite": "red-bike"}[sprite]
        path = games.DATA / "icons" / self.name / "player" / f"{stem}-{facing}{suffix}.png"
        return head_png(path, self.rom, games.rom_offset(self.name, sprite), facing, colours,
                        self.HEAD_ROWS.get(sprite, HEAD_ROWS))

    # the warps the game takes (full_map shows no other) -------------------------------------------------------------
    def warp_rule(self):
        """The game's warp rule, read once from the ROM. A warp event is taken (CheckWarpsNoCollision while a
        direction is held, CheckWarpsCollision when the player bumps into something) only while the player stands on
        its cell and: the tile under him (the cell's bottom-left one) is one of the tileset's door tiles
        (IsPlayerStandingOnDoorTile: DoorTileIDPointers = tileset, pointer; lists end with 0) or warp tiles
        (IsPlayerStandingOnDoorTileOrWarpTile: WarpTileIDPointers, a list per tileset ending with 0xFF); or else
        ExtraWarpCheck's test passes: on the maps and tilesets its cp / jr z chain sends to IsWarpTileInFrontOfPlayer
        (the overworld, ship, ship port and plateau tilesets, Rock Tunnel 1F, Rocket Hideout B1F / B2F / B4F) the tile
        in front of him is in WarpTileListPointers' list for his facing (down, up, left, right); elsewhere he faces
        the map's edge from its edge row (IsPlayerFacingEdgeOfMap: the mats of the rooms). SS Anne Bow has its own
        front test (IsSSAnneBowWarpTileInFrontOfPlayer): its warps are kept.
        {"doors" / "warps": {tileset: tiles}, "front": {(dx, dy): tiles}, "maps" / "sets": {id: 1 edge | 2 front},
        "bow": SS Anne Bow's map id}."""
        if hasattr(self, "_warp_rule"):
            return self._warp_rule
        rom, syms = self.rom, games.symbols(self.name)

        def off(sym):
            return games.rom_offset(self.name, sym)

        def u16(o):
            return rom[o] | rom[o + 1] << 8

        def near(sym, a):   # a pointer of the table `sym` (same bank)
            return a if a < 0x4000 else syms[sym][0] * 0x4000 + a - 0x4000

        def tiles(o, stop):
            out = set()
            while rom[o] != stop and len(out) < 64:
                out.add(rom[o])
                o += 1
            return out
        doors, o = {}, off("DoorTileIDPointers")
        while rom[o] != 0xFF and len(doors) < 32:
            doors[rom[o]] = tiles(near("DoorTileIDPointers", u16(o + 1)), 0)
            o += 3
        wt = off("WarpTileIDPointers")
        warps = {ts: tiles(near("WarpTileIDPointers", u16(wt + 2 * ts)), 0xFF) for ts in range(0x19)}
        wl = off("WarpTileListPointers")
        front = {d: tiles(near("WarpTileListPointers", u16(wl + 2 * k)), 0xFF)
                 for k, d in enumerate(((0, 1), (0, -1), (-1, 0), (1, 0)))}
        # ExtraWarpCheck: ld a, [wCurMap] / cp MAP / jr z, ... then ld a, [wCurMapTileset] / and a (OVERWORLD) or
        # cp TILESET / jr z, ...; .useFunction1 (the edge) falls through, .useFunction2 is the tile in front
        o, a0 = off("ExtraWarpCheck"), syms["ExtraWarpCheck"][1]
        to = {syms["ExtraWarpCheck.useFunction1"][1]: 1, syms["ExtraWarpCheck.useFunction2"][1]: 2}
        cases = {syms["wCurMap"][1]: {}, syms["wCurMapTileset"][1]: {}}
        which, k = None, 0
        while k < 80 and rom[o + k] != 0x21:   # (up to ld hl, the function chosen)
            b = rom[o + k]
            if b == 0xFA:
                which, k = cases.get(u16(o + k + 1)), k + 3
            elif b == 0xFE and rom[o + k + 2] == 0x28 and which is not None:
                which[rom[o + k + 1]] = to.get(a0 + k + 4 + (rom[o + k + 3] ^ 0x80) - 0x80, 1)
                k += 4
            elif b == 0xA7 and rom[o + k + 1] == 0x28 and which is not None:
                which[0] = to.get(a0 + k + 3 + (rom[o + k + 2] ^ 0x80) - 0x80, 1)
                k += 3
            else:
                k += 1
        # IsWarpTileInFrontOfPlayer: ld a, [wCurMap] / cp SS_ANNE_BOW / jr z, IsSSAnneBowWarpTileInFrontOfPlayer
        code = rom[off("IsWarpTileInFrontOfPlayer"):off("IsWarpTileInFrontOfPlayer") + 40]
        cur = bytes((0xFA, syms["wCurMap"][1] & 0xFF, syms["wCurMap"][1] >> 8, 0xFE))
        at = code.find(cur)
        self._warp_rule = {"doors": doors, "warps": warps, "front": front, "maps": cases[syms["wCurMap"][1]],
                           "sets": cases[syms["wCurMapTileset"][1]], "bow": code[at + 4] if at >= 0 else None}
        return self._warp_rule

    def warp_usable(self, x, y, w, h, tileset, stand, tile_at):
        """The game can take the warp event on cell (x, y) of this w x h map (warp_rule): stand(tile) = the player
        can be on a cell with that tile, tile_at(cx, cy) = a cell's bottom-left tile (the border's outside)."""
        rule, t, mid = self.warp_rule(), tile_at(x, y), self.mem[self.map]
        if not stand(t):
            return False
        if t in rule["doors"].get(tileset, ()) or t in rule["warps"].get(tileset, ()) or mid == rule["bow"]:
            return True
        if (rule["maps"].get(mid) or rule["sets"].get(tileset) or 1) == 2:
            return any(tile_at(x + dx, y + dy) in ids for (dx, dy), ids in rule["front"].items())
        return x in (0, w - 1) or y in (0, h - 1)

    def owned(self, dex):
        """The Pokédex says this species was caught (None: not a species of this game)."""
        if not 0 < dex <= 151:
            return None
        return bool(self.mem[self.s("wPokedexOwned") + (dex - 1) // 8] >> ((dex - 1) % 8) & 1)

    def pokedex(self):
        """The window's Pokédex tab: {"owned", "seen"}, the flags as bytes (bit (number - 1), wPokedexOwned and
        wPokedexSeen just after it); None before a game is loaded (title screen, intro: no player name)."""
        mem, s = self.mem, self.s
        if mem[s("wPlayerName")] in (0x00, 0x50, 0xFF) or mem[self.party_count] > 6:
            return None
        return {"owned": self.rds(s("wPokedexOwned"), 19), "seen": self.rds(s("wPokedexSeen"), 19)}

    def box_names(self):
        """The boxes' names as the CHANGE BOX menu writes them (ROM BoxNames: one text, lines parted by 0x4E)."""
        if not hasattr(self, "_box_names"):
            o = games.rom_offset(self.name, "BoxNames")
            raw = bytes(self.rom[o:o + 200]).split(b"\x50")[0]
            self._box_names = [text_of(part, self.chars).strip() for part in raw.split(b"\x4e")]
        return self._box_names

    def boxes(self):
        """The PC's boxes (boxes.py's schema). The current box is in WRAM (wBoxDataStart: the PC works there), the
        others in the cartridge's SRAM (sBox1.., banks 2 and 3), written when the box is changed (and saved). Until
        the player first changes boxes (wCurrentBoxNum bit 7 clear), the others are empty: the first change empties
        them all in SRAM (what is there before is not a box). Western ROMs: 12 boxes of 20, Japanese: 8 of 30."""
        mem, s = self.mem, self.s
        if mem[s("wPlayerName")] in (0x00, 0x50, 0xFF) or mem[self.party_count] > 6:
            return None
        cap, count = (30, 8) if self.jp else (20, 12)
        size = 2 + cap + 33 * cap + 2 * self.name_len * cap
        num = mem[s("wCurrentBoxNum")]
        cur = num & 0x7F
        if cur >= count:
            return None
        syms = games.symbols(self.name)
        raws = []
        for k in range(count):
            if k == cur:
                raws.append(bytes(mem[s("wBoxDataStart"):s("wBoxDataStart") + size]))
            elif num & 0x80:
                bank, a = syms[f"sBox{k + 1}"]
                raws.append(bytes(mem[bank, a:a + size]))
            else:
                raws.append(b"")
        names = (self.box_names() + [f"BOX {k + 1}" for k in range(count)])[:count]

        def mon(raw, k, b, nick):
            sp, level, dvs = raw[b], raw[b + 3], raw[b + 27] << 8 | raw[b + 28]
            types = [TYPES.get(raw[b + 5], "?")] + ([TYPES.get(raw[b + 6], "?")] if raw[b + 6] != raw[b + 5] else [])
            card = self.box_card(raw, b, sp, level, dvs, 17, self.base_stats.get(sp), self.growth.get(sp, 0))
            # (Gen 1 keeps a stored Pokémon's HP and status)
            card.update(hp=raw[b + 1] << 8 | raw[b + 2], status=status_text(raw[b + 4]))
            return {"slot": k, "species": species_name(self.species, sp), "dex": self.dex.get(sp, 0),
                    "level": level, "nick": nick, "uid": f"{raw[b + 12] << 8 | raw[b + 13]:04x}{dvs:04x}",
                    "gender": None, "shiny": False, "item": "", "egg": False, "types": types,
                    "moves": self.moves_raw(raw[b + 8:b + 12], raw[b + 29:b + 33]), **card}
        return self.box_result((cur, tuple(raws)), cur, names,
                               lambda k: self.box_list(raws[k], cap, 33, mon) or [None] * cap)

    def storage_cursor(self):
        """Bill's PC's list of Pokémon on screen (withdraw / deposit / release): {"state": "main", "kind": "list",
        "pos": the line under the cursor (0-based, from the list's top: wListScrollOffset + wCurrentMenuItem),
        "count": its lines (the Pokémon + CANCEL), "party": the team's list (deposit), "mode": 0 withdraw, 1
        deposit, 2 release (wParentMenuItem)}; None when it is not up. DisplayListMenuID draws it at (5, 4), one
        line every two rows, PCPOKEMONLISTMENU (0) in wListMenuID; its ▶ is there while it takes the buttons (▷
        under the small menu opened over it)."""
        mem, s = self.mem, self.s
        if mem[s("wListMenuID")] != 0 or mem[s("wTopMenuItemY")] != 4 or mem[s("wTopMenuItemX")] != 5:
            return None
        item = mem[s("wCurrentMenuItem")]
        if item > 3 or self.tiles()[20 * (4 + 2 * item) + 5] != 0xED:
            return None
        lp = mem[s("wListPointer")] | mem[s("wListPointer") + 1] << 8
        if lp not in (s("wBoxDataStart"), self.party_count):
            return None
        return {"state": "main", "kind": "list", "pos": mem[s("wListScrollOffset")] + item, "count": mem[lp] + 1,
                "party": lp == self.party_count, "mode": mem[s("wParentMenuItem")]}

    def storage_screen(self):
        """The `menu:` line of Bill's PC's list: `pc_list (...)` (what it does, the box, the line under the cursor and
        its Pokémon); "" when it is not up."""
        import boxes as boxtext
        c = self.storage_cursor()
        if not c:
            return ""
        b = self.boxes()
        if not b:
            return ""
        box = b["boxes"][b["current"]]
        mons = [m for m in box["mons"] if m]
        if c["party"]:
            mons = self.read_state_party()
        pos, n = c["pos"], c["count"]
        what = ("CANCEL / RETOUR (dernière ligne)" if pos == n - 1 else
                boxtext.mon_text(mons[pos]) if pos < len(mons) else "?")
        mode = ("retirer", "déposer", "relâcher")[c["mode"]] if c["mode"] < 3 else "?"
        where = "l'équipe" if c["party"] else f"{box['name']} ({len(mons)}/{b['capacity']})"
        return (f"pc_list ({mode} ; liste de {where} ; cursor {pos + 1}/{n} = {what} ; la liste montre 4 lignes à la "
                f"fois ; up / down : choisir, \"a\" : ce Pokémon (son petit menu), \"b\" : retour ; ./g box goto <ligne>"
                f" : y aller)")

    def read_state_party(self):
        """The team as the box text writes a Pokémon (species, level, nickname)."""
        mem = self.mem
        out = []
        for i in range(min(mem[self.party_count], 6)):
            b = self.party_mon + i * 44
            out.append({"species": species_name(self.species, mem[b]), "level": mem[b + 0x21],
                        "nick": text_of(self.rds(self.nicks + i * self.name_len, self.name_len), self.chars)})
        return out

    def read_state(self):
        mem, s = self.mem, self.s
        party = []
        for i in range(min(mem[self.party_count], 6)):
            b = self.party_mon + i * 44
            sp, level = mem[b], mem[b + 0x21]
            rate = self.growth.get(sp, 0)
            types = [TYPES.get(mem[b + 5], "?")]
            if mem[b + 6] != mem[b + 5]:
                types.append(TYPES.get(mem[b + 6], "?"))
            party.append({
                "uid": f"{self.u16(b + 0x0C):04x}{self.u16(b + 0x1B):04x}",  # OT id + DVs: same Pokémon wherever it is
                "species": species_name(self.species, sp), "nick": text_of(self.rds(self.nicks + i * self.name_len, self.name_len), self.chars),
                "dex": self.dex.get(sp, 0),
                "level": level, "hp": self.u16(b + 1), "max_hp": self.u16(b + 0x22),
                "status": status_text(mem[b + 4]), "types": types,
                "exp": (mem[b + 0x0E] << 16) | (mem[b + 0x0F] << 8) | mem[b + 0x10],
                "exp_level": exp_for(level, rate), "exp_next": exp_for(level + 1, rate) if level < 100 else 0,
                "stats": {"ATK": self.u16(b + 0x24), "DEF": self.u16(b + 0x26),
                          "SPD": self.u16(b + 0x28), "SPC": self.u16(b + 0x2A)},
                "moves": self.move_list(b + 8, b + 0x1D),
                "slot": i,
            })
        money = 0
        for k in range(3):
            v = mem[s("wPlayerMoney") + k]
            money = money * 100 + (v >> 4) * 10 + (v & 0xF)
        mid = mem[self.map]
        st = {
            "game": self.name, "gen": 1,
            "map": self.maps.get(mid, f"map#{mid}"), "map_id": mid,
            "x": mem[self.x], "y": mem[self.y],
            "facing": FACING_NAMES.get(mem[self.facing], mem[self.facing]),
            "player": text_of(self.rds(s("wPlayerName"), self.name_len), self.chars), "rival": text_of(self.rds(s("wRivalName"), self.name_len), self.chars),
            "money": money,
            "badges": [n for k, n in enumerate(KANTO_BADGES) if mem[s("wObtainedBadges")] >> k & 1],
            "dex_owned": sum(bin(mem[s("wPokedexOwned") + k]).count("1") for k in range(19)),
            "party": party,
            "bag": [(self.item_name(mem[s("wBagItems") + 2 * k]), mem[s("wBagItems") + 2 * k + 1])
                    for k in range(min(mem[s("wNumBagItems")], 20))],
            "battle": mem[self.battle],
            # in-game play time (the save screen's clock): hours, minutes, seconds
            "playtime": [mem[s("wPlayTimeHours")], mem[s("wPlayTimeMinutes")], mem[s("wPlayTimeSeconds")]],
            "league": mem[s("wNumHoFTeams")],  # Hall of Fame entries: the League beaten that many times
        }
        if mem[self.battle]:
            e = self.enemy
            t1, t2 = TYPES.get(mem[e + 5], "?"), TYPES.get(mem[e + 6], "?")
            # wEnemyMon: battle_struct (moves +8, DVs +0x0C, stats +0x11, PP +0x19)
            st["enemy"] = {"uid": f"foe:{mem[e]:02x}:{self.u16(e + 0x0C):04x}",
                           "species": species_name(self.species, mem[e]), "level": mem[e + 0x0E],
                           "dex": self.dex.get(mem[e], 0),
                           "hp": self.u16(e + 1), "max_hp": self.u16(e + 0x0F), "status": status_text(mem[e + 4]),
                           "types": [t1] if t1 == t2 else [t1, t2],
                           "stats": {"ATK": self.u16(e + 0x11), "DEF": self.u16(e + 0x13),
                                     "SPD": self.u16(e + 0x15), "SPC": self.u16(e + 0x17)},
                           "moves": self.move_list(e + 8, e + 0x19)}
            st["enemies"] = [st["enemy"]]
            for m in party:
                m["active"] = m["slot"] == mem[s("wPlayerMonNumber")]
            if mem[self.battle] == 2:   # (a trainer's: his whole party, one ball each)
                at = s("wEnemyMons")
                st["foe_party"] = [ball_state(self.u16(at + 44 * k + 1), mem[at + 44 * k + 4])
                                   for k in range(min(mem[s("wEnemyPartyCount")], 6))]
        rows = self.screen_text()
        st["screen"] = rows if has_text(rows) else None
        st["grid"] = None if mem[self.battle] else self.walk_grid()
        box = "" if mem[self.battle] else self.storage_screen()
        if box:   # (Bill's PC's list: the line under the cursor and its Pokémon)
            st["menu"] = box
        return st


class Gen2Reader(Reader):
    """Crystal: WRAMX variables live in bank 1 (the game switches SVBK), party struct 48 bytes,
    species index = Pokédex number, money in binary, two badge sets."""
    gen = 2
    party_size = 48
    moves_off = 2

    def __init__(self, name, pyboy):
        super().__init__(name, pyboy)
        s = self.s
        self.group, self.number = s("wMapGroup"), s("wMapNumber")
        self.y, self.x, self.facing = s("wYCoord"), s("wXCoord"), s("wPlayerDirection")
        self.battle = s("wBattleMode")
        self.party_count, self.party_mon, self.nicks = s("wPartyCount"), s("wPartyMon1"), s("wPartyMonNicknames")
        self.enemy = s("wEnemyMon")
        o = games.rom_offset(name, "Moves")
        names = [""] + self.rom_text_list("MoveNames", 251)
        self.moves = {i: {"name": names[i], "power": self.rom[o + 7 * (i - 1) + 2],
                          "type": TYPES.get(self.rom[o + 7 * (i - 1) + 3], "?"),
                          "acc": round(self.rom[o + 7 * (i - 1) + 4] * 100 / 255),
                          "pp": self.rom[o + 7 * (i - 1) + 5]} for i in range(1, 252)}
        self.species = dict(enumerate(self.rom_text_list("PokemonNames", 251, 10), 1))
        self.item_names = [""] + self.rom_text_list("ItemNames", 255)
        base = games.rom_offset(name, "BaseData")
        self.base = {dex: self.rom[base + 32 * (dex - 1):base + 32 * dex] for dex in range(1, 252)}

    def rd(self, a):
        return self.mem[1, a] if 0xD000 <= a < 0xE000 else self.mem[a]

    def fast_text(self):
        """The text speed set to fast (wOptions bits 0-2 = 1, the options menu's FAST): None before a game is loaded,
        "" when it was fast already, else what it was (French, for `./g state`)."""
        import game_options
        if not self.save_loaded():
            return None
        a = self.s("wOptions")
        o = self.rd(a)
        if o & 0x07 == 1:
            return ""
        if 0xD000 <= a < 0xE000:
            self.mem[1, a] = (o & 0xF8) | 1
        else:
            self.mem[a] = (o & 0xF8) | 1
        return ("RAPIDE", "MOYENNE", "LENTE")[game_options.text_speed(o)]

    def options(self):
        """The options menu as the game has it now (game_options.build); None before a game is loaded. wOptions: the
        text delay (bits 0-2), bit 5 stereo, bit 6 battle style SET, bit 7 battle scene off; wGBPrinterBrightness;
        wOptions2 bit 0 the menu account; wTextboxFrame 0-7 (with the frames' pictures cut from the ROM)."""
        import game_options
        if not self.save_loaded():
            return None
        rd, s = self.rd, self.s
        o = rd(s("wOptions"))
        values = {"text_speed": game_options.text_speed(o), "battle_scene": o >> 7 & 1, "battle_style": o >> 6 & 1,
                  "sound": o >> 5 & 1, "print": game_options.printer(rd(s("wGBPrinterBrightness"))),
                  "menu_account": 0 if rd(s("wOptions2")) & 1 else 1, "frame": rd(s("wTextboxFrame")) & 7}
        try:
            pics = game_options.frame_images(self.name)
        except Exception:  # noqa: BLE001  (the option is shown without its pictures)
            pics = None
        return game_options.build(self.name, values, {"frame": pics})

    def position(self):
        return (self.rd(self.group), self.rd(self.number)), self.rd(self.x), self.rd(self.y)

    def in_battle(self):
        return self.rd(self.battle)

    def types_of(self, dex):
        b = self.base.get(dex)
        if not b:
            return ["?"]
        t1, t2 = TYPES.get(b[7], "?"), TYPES.get(b[8], "?")
        return [t1] if t1 == t2 else [t1, t2]

    def pockets(self):
        """The bag by pocket: items, balls, key items (no quantity), TMs/HMs (one count per machine)."""
        rd, s = self.rd, self.s
        counted = [[(self.item_name(rd(s(at) + 2 * k)), rd(s(at) + 2 * k + 1)) for k in range(min(rd(s(count)), 20))]
                   for count, at in (("wNumItems", "wItems"), ("wNumBalls", "wBalls"))]
        keys = [(self.item_name(rd(s("wKeyItems") + k)), 1) for k in range(min(rd(s("wNumKeyItems")), 25))]
        # TM01-04 are items BF-C2, TM05-28 C4-DB, TM29-50 DD-F2, HM01-07 F3-F9 (C3 and DC are unused)
        tms = [(self.item_name(0xBF + k + (k >= 4) + (k >= 28)), rd(s("wTMsHMs") + k))
               for k in range(57) if rd(s("wTMsHMs") + k)]
        return [("items", counted[0]), ("balls", counted[1]), ("key", keys), ("tm", tms)]

    # --- the event legendaries (`./g event`, legends.py) ------------------------------------------------------
    # Crystal: Celebi's GS Ball. Goldenrod's Pokémon Center has two coord events on its door tiles (3,7) and (4,7)
    # (GoldenrodPokecenter1F_GSBallSceneLeft / Right, bank 0x18; the French ROM has the same bytes a little
    # earlier): `setval 0x0B`, `special BattleTowerAction` (action 0x0B: SRAM bank 1, byte 0xBE3C, the mobile event
    # index, into wScriptVar), `ifequal MOBILE_EVENT_OBJECT_GS_BALL (0x0B)`, then unless event 0x340
    # (EVENT_GOT_GS_BALL_FROM_GOLDENROD_POKEMON_CENTER) the link receptionist comes, `verbosegiveitem GS_BALL`,
    # setevent 0x340 and 0x0BE (EVENT_CAN_GIVE_GS_BALL_TO_KURT). Nothing else is asked (no badge, no Hall of Fame:
    # the Virtual Console sets the index after the Hall of Fame, `event_unlock` asks the same). The index has a
    # copy at 0xBE44: the in-game save copies 0xBE3C there (BackupGSBallFlag, 41:6187, from _SaveGameData), loading
    # a save copies it back (RestoreGSBallFlag, from TryLoadSaveFile), a new game clears 0xBE3C (ClearGSBallFlag):
    # both are written. Neither is under a checksum. Kurt (Azalea) then takes the ball (event 0x0BF, the daily
    # ENGINE_KURT_MAKING_BALLS) and the next day sets 0x0C0 (EVENT_FOREST_IS_RESTLESS) and hands it back outside;
    # Ilex Forest's shrine takes it: Celebi, level 30.
    GS_BALL, GS_INDEX, GS_EVENTS = 0x73, 0x0B, (0x340, 0x0BE, 0x0BF, 0x0C0)
    GS_SRAM = (0xBE3C, 0xBE44)   # SRAM bank 1: the mobile event index, its copy

    def event_flag(self, n):
        return self.rd(self.s("wEventFlags") + n // 8) >> (n % 8) & 1

    def save_loaded(self):
        """A game is being played (not the title screen, the intro): the player has a name and a sane team count."""
        first = self.rd(self.s("wPlayerName"))
        return first not in (0x00, 0x50, 0xFF) and self.rd(self.party_count) <= 6

    def gs_crystal(self):
        return str(games.GAMES[self.name].get("header") or "").startswith("PM_CRYSTAL")

    def event_state(self, key):
        """True: the GS Ball event is open (the index set, the ball in the bag, or the event under way / done: given
        by the Pokémon Center, Kurt has it, the shrine took it), False: not, None: not known now (no game loaded,
        not Crystal)."""
        if key != "gsball" or not self.gs_crystal() or not self.save_loaded():
            return None
        if any(self.mem[1, a] == self.GS_INDEX for a in self.GS_SRAM):
            return True
        keys = [self.rd(self.s("wKeyItems") + k) for k in range(min(self.rd(self.s("wNumKeyItems")), 25))]
        return self.GS_BALL in keys or any(self.event_flag(n) for n in self.GS_EVENTS)

    def event_unlock(self, key):
        """Writes the mobile event index (and its copy) as the GS Ball distribution left it: "" once written, else
        why not (French, for the agent)."""
        if key != "gsball" or not self.gs_crystal():
            return "cet événement n'existe pas dans ce jeu"
        if not self.save_loaded():
            return "aucune partie chargée (écran titre, intro) : lance d'abord la partie"
        if self.rd(self.battle):
            return "pas pendant un combat : finis-le d'abord"
        if not self.rd(self.s("wHallOfFameCount")):
            return "pas encore : il faut d'abord entrer au Panthéon (Ligue battue)"
        if self.event_state(key):
            return ""
        for a in self.GS_SRAM:
            self.mem[1, a] = self.GS_INDEX
        return ""

    # the map's objects (the "objects" of a Gen 2 full_map) --------------------------------------------------------
    # A sprite is told by its graphics: OverworldSprites (6 bytes a sprite id from 1: pointer, tiles, bank, type
    # (1 walking, 2 standing, 3 still: one picture, no facing), palette) points at the pictures, named by the English
    # symbols' XxxSpriteGFX labels (the French ROMs have the same table at the same place; their ported symbols lack
    # the pictures' labels). Same ids in Gold / Silver (to 0x5F) and Crystal (to 0x66): Poké Ball 0x54, Rock 0x59,
    # Boulder 0x5A, Fruit Tree 0x5D; 0x80+ are Pokémon (walking icons), 0xF0+ variable sprites (wVariableSprites).
    SPRITE_ITEM = {"PokeBall"}
    SPRITE_THING = {"Pokedex", "Paper", "VirtualBoy", "N64", "Snes", "Famicom", "Rock", "Boulder", "FruitTree",
                    "GoldTrophy", "SilverTrophy"}
    # (their names: games.THINGS keys; a Poké Ball that is no item ball: "ball", the bedroom's decorations: "doll")
    THING_KEYS = {"Pokedex": "pokedex", "Paper": "paper", "VirtualBoy": "console", "N64": "console",
                  "Snes": "console", "Famicom": "console", "Rock": "rock", "Boulder": "boulder",
                  "GoldTrophy": "trophy", "SilverTrophy": "trophy", "PokeBall": "ball"}
    DECORATION_SPRITES = range(0xF0, 0xF4)   # SPRITE_CONSOLE, DOLL_1, DOLL_2, BIG_DOLL: the bedroom's decorations

    def sprite_kinds(self):
        """Sprite id -> (kind, still): "item" the Poké Ball, "thing" a rock / boulder / fruit tree / paper / Pokédex /
        console / trophy, "person" the rest (people, the overworld Pokémon: Sudowoodo, Snorlax, Lapras...)."""
        if not hasattr(self, "_sprite_kinds"):
            labels = {}
            for k, at in games.symbols(games.GAMES[self.name].get("ported_from") or self.name).items():
                if k.endswith("SpriteGFX"):
                    labels.setdefault(at, k[:-9])
            rom, t, out = self.rom, games.rom_offset(self.name, "OverworldSprites"), {}
            self._sprite_labels = {}
            for i in range(1, 0x80):
                e = t + 6 * (i - 1)
                lab = labels.get((rom[e + 3], rom[e] | rom[e + 1] << 8))
                if lab:   # (past the table's end the bytes point at no picture)
                    out[i] = ("item" if lab in self.SPRITE_ITEM else "thing" if lab in self.SPRITE_THING
                              else "person", rom[e + 4] == 3)
                    self._sprite_labels[i] = lab
            self._sprite_kinds = out
        return self._sprite_kinds

    def map_objects(self):
        """The map's objects: [{"x", "y", "kind", "facing"}] in map coordinates, one per map object 1-15
        (wMapObjects, 16 bytes each: object struct +0 (0xFF: not spawned), sprite +1, y / x +2 / +3 (+4), movement
        +4, palette / type +8 (low nybble 1 = an item ball)) that wObjectMasks shows (an event flag hides it: an
        item taken, a person gone). A spawned one (near the player) is read from its object struct (wObjectStructs,
        0x28 bytes: standing map x / y +0x10 / +0x11 (+4), direction +8: 0 down, 4 up, 8 left, 0xC right); the others
        stand where the map put them, facing their movement's way when it is a standing one (SPRITEMOVEDATA 6-9:
        down, up, left, right). A Poké Ball that is no item ball (Elm's starters...) is a "thing", the bedroom's
        decorations too. Time-of-day objects not spawned are listed whatever the hour. A trainer (trainer_flag) has
        "trainer": "new" (its event flag clear: it fights when it sees the player or is spoken to) or "beaten"."""
        rd, s = self.rd, self.s
        w, h = 2 * rd(s("wMapWidth")), 2 * rd(s("wMapHeight"))
        kinds = self.sprite_kinds()
        structs, objs, masks, var = s("wObjectStructs"), s("wMapObjects"), s("wObjectMasks"), s("wVariableSprites")
        out = []
        for k in range(1, 16):
            m = objs + 16 * k
            spr = rd(m + 1)
            if not spr or rd(masks + k):
                continue
            real = rd(var + spr - 0xF0) if spr >= 0xF0 else spr
            sid = rd(m)
            if 0 < sid < 13 and rd(structs + 0x28 * sid) and rd(structs + 0x28 * sid + 1) == k:
                b = structs + 0x28 * sid
                x, y, d = rd(b + 0x10) - 4, rd(b + 0x11) - 4, rd(b + 8) & 0xC
            else:
                x, y, d = rd(m + 3) - 4, rd(m + 2) - 4, {6: 0, 7: 4, 8: 8, 9: 0xC}.get(rd(m + 4))
            if not (0 <= x < w and 0 <= y < h):
                continue
            kind, still = kinds.get(real, ("person", False))
            if spr in self.DECORATION_SPRITES:
                kind, still = "thing", True
            elif kind == "item" and rd(m + 8) & 0x0F != 1:
                kind = "thing"
            facing = FACING_NAMES.get(d) if kind == "person" and not still and d is not None else None
            tree = self.fruit_tree(rd(m + 10) | rd(m + 11) << 8) if kind == "thing" else None
            what = {}
            if kind == "thing":
                what = games.thing("doll" if spr in self.DECORATION_SPRITES
                                   else self.THING_KEYS.get(self._sprite_labels.get(real)))
            out.append({"x": x, "y": y, "kind": "berry", "facing": None, **tree} if tree
                       else {"x": x, "y": y, "kind": kind, "facing": facing, **what})
            trainer = kind == "person" and rd(m + 8) & 0x0F == 2   # (OBJECTTYPE_TRAINER)
            flag = self.trainer_flag(rd(m + 10) | rd(m + 11) << 8) if trainer else None
            if flag is not None:
                out[-1]["trainer"] = "beaten" if self.event_flag(flag) else "new"
        return out

    def trainer_flag(self, script):
        """The event flag of a trainer object (map object type, palette / type +8 low nybble, OBJECTTYPE_TRAINER 2):
        its script (+10, in the map's script bank wMapScriptsBank) is a trainer header (the `trainer` macro: dw event
        flag, db trainer class, db id, dw seen / win / loss texts, dw script after): the flag TalkToTrainer and the
        sight check (CheckTrainerFlag) test, set once the trainer is beaten; a phone rematch leaves it set. None if
        the header does not look like one (flag past wEventFlags' 2048, class not 1-0x43). Gym leaders, the Elite
        Four, the rival, the Pokémon fought on the map are script objects (type 0): no flag. Cached per script."""
        cache = self.__dict__.setdefault("_trainer_flags", {})
        key = (self.rd(self.s("wMapScriptsBank")), script)
        if key not in cache:
            at, rom, flag = key[0] * 0x4000 + script - 0x4000, self.rom, None
            if script >= 0x4000 and at + 4 <= len(rom):
                n = rom[at] | rom[at + 1] << 8
                if n < 0x800 and 1 <= rom[at + 2] <= 0x43:
                    flag = n
            cache[key] = flag
        return cache[key]

    def fruit_tree(self, script):
        """A fruit tree (berries, Apricorns): the object's script (map object +10, in the map's script bank
        wMapScriptsBank) is `fruittree N` (command 0x9A in Gold / Silver, 0x9B in Crystal: the one the ROM's
        Route29FruitTree starts with); its fruit FruitTreeItems[N - 1], picked today when bit N - 1 of
        wFruitTreeFlags is set (cleared each day: TryResetFruitTrees). {"berry": the fruit's name, "state": "ripe" /
        "picked"}, None for any other object."""
        rd, s = self.rd, self.s
        if not hasattr(self, "_fruit"):
            try:
                self._fruit = (self.rom[games.rom_offset(self.name, "Route29FruitTree")],
                               games.rom_offset(self.name, "FruitTreeItems"))
            except Exception:  # noqa: BLE001  (a ROM without them)
                self._fruit = None
        if not self._fruit or script < 0x4000:
            return None
        at = rd(s("wMapScriptsBank")) * 0x4000 + script - 0x4000
        if at + 1 >= len(self.rom) or self.rom[at] != self._fruit[0] or not 0 < self.rom[at + 1] <= 32:
            return None
        n = self.rom[at + 1] - 1
        picked = rd(s("wFruitTreeFlags") + n // 8) >> (n % 8) & 1
        return {"berry": self.item_name(self.rom[self._fruit[1] + n]), "state": "picked" if picked else "ripe"}

    # the player's head (full_map's "player_icon") -------------------------------------------------------------------
    # wPlayerStruct (object struct 0): sprite +0 (GetPlayerSprite: Chris, Kris by wPlayerGender, their bikes, the Surf
    # / Surfing Pikachu sprites), palette +6 (wPlayerPalette: the OBJ palette its OAM entries use: 0 = PAL_OW_RED, for
    # Kris too), direction +8. The sprite's tiles: OverworldSprites (pointer, tiles, bank...), named by the English
    # symbols' XxxSpriteGFX labels (the French ROMs: same table, same pictures). While surfing, the walking sprite's
    # head. Colours: MapObjectPals (8 palettes for each wTimeOfDayPal 0-3: morning, day, night, dark; LoadMapPals
    # copies them to wOBPals1): one file per time of day only where the player's colours differ from the day's.
    PLAYER_STEMS = {"Chris": "chris", "ChrisBike": "chris-bike", "Kris": "kris", "KrisBike": "kris-bike"}
    TIMES = ("morn", "day", "nite", "dark")

    def player_icon(self):
        try:
            rd, s = self.rd, self.s
            sid = rd(s("wPlayerStruct"))
            if not sid or not self.save_loaded() or not 0 < rd(s("wMapWidth")) <= 64:
                return None
            pal, tod = rd(s("wPlayerPalette")) & 7, rd(s("wTimeOfDayPal")) & 3
            facing = FACING_NAMES[rd(s("wPlayerDirection")) & 0xC]
            key = (sid, pal, tod, facing, rd(s("wPlayerGender")) & 1 if self.gs_crystal() else 0)
            heads = self.__dict__.setdefault("_heads", {})
            if key not in heads:
                stem, at = self.player_sprite(sid)
                o, rom = games.rom_offset(self.name, "MapObjectPals"), self.rom

                def colours(t):
                    a = o + 64 * t + 8 * pal
                    return [cgb_rgb(rom[a + 2 * i] | rom[a + 2 * i + 1] << 8) for i in range(4)]
                now = colours(tod)
                suffix = "" if now[1:] == colours(1)[1:] else "-" + self.TIMES[tod]
                path = games.DATA / "icons" / self.name / "player" / f"{stem}-{facing}{suffix}.png"
                heads[key] = head_png(path, rom, at, facing, now)
            return heads[key]
        except Exception:  # noqa: BLE001  (the minimap keeps its dot)
            return None

    def player_sprite(self, sid):
        """(file stem, ROM offset of the tiles) of the player's sprite id: Chris / Kris and their bikes; any other
        (Surf, Surfing Pikachu) gives the walking sprite of the player's gender (wPlayerGender bit 0, Crystal)."""
        src = games.GAMES[self.name].get("ported_from") or self.name
        syms = games.symbols(src)
        e = games.rom_offset(self.name, "OverworldSprites") + 6 * (sid - 1)
        bank, ptr = self.rom[e + 3], self.rom[e] | self.rom[e + 1] << 8
        for lab, stem in self.PLAYER_STEMS.items():
            if syms.get(lab + "SpriteGFX") == (bank, ptr):
                return stem, bank * 0x4000 + ptr - 0x4000
        female = "wPlayerGender" in syms and self.rd(self.s("wPlayerGender")) & 1
        lab = "Kris" if female else "Chris"
        return self.PLAYER_STEMS[lab], games.rom_offset(src, lab + "SpriteGFX")

    # the whole map (full_map: the window's minimap, ./g map, goto) -----------------------------------------------
    # wOverworldMapBlocks holds the map's blocks (4x4 tiles, a 3-block border around); a block is 2x2 cells of 16x16
    # pixels, one step each (the player's x, y). A cell's collision is the tileset's collision data, 4 bytes a block
    # (top left, top right, bottom left, bottom right: GetCoordTileCollision; block 0 = 0xFF); what the player may do
    # there is CollisionPermissionTable's low nybble (0 land, 1 water, 0xF wall; bit 4: talked to: Cut / Headbutt
    # trees, whirlpools). Ledges (0xA0-0xA7) are cells the player walks onto; facing the hop's way from there
    # (DoPlayerMovement.TryJump, the FACE_* bits of .ledge_table) jumps over the wall beyond (2 cells): that wall
    # gets the ledge's character. Side walls (0xB0-0xB7, 0xC0-0xC7 on the water; GetMovementPermissions, the same
    # FACE_* table) shut a cell's side, both ways: 0xB2 is the foot of a cliff, a lot of them, walkable but not
    # from / to the cell above. Warps work only from a cell of collision 0x60 / 0x68 / 0x7x (CheckWarpCollision).
    HOPS = (1, 2, 4, 8, 9, 10, 5, 6)   # (FACE_RIGHT 1, LEFT 2, UP 4, DOWN 8): ledge_table / MovementPermissionsData
    FACE_STEPS = {1: (1, 0), 2: (-1, 0), 4: (0, -1), 8: (0, 1)}
    LEDGE_CHARS = {(1, 0): ">", (-1, 0): "<", (0, -1): "^", (0, 1): "v"}
    COLL_LABELS = {
        0x12: "petit arbre (Coupe)", 0x1A: "petit arbre (Coupe)", 0x15: "arbre (Coup d'Boule)",
        0x1D: "arbre (Coup d'Boule)", 0x14: "herbes très hautes", 0x1C: "herbes très hautes", 0x23: "glace",
        0x2B: "glace", 0x24: "tourbillon", 0x2C: "tourbillon", 0x27: "bouée", 0x2F: "bouée", 0x30: "cascade",
        0x31: "cascade", 0x32: "cascade", 0x33: "cascade", 0x38: "courant →", 0x39: "courant ←", 0x3A: "courant ↑",
        0x3B: "courant ↓", 0x60: "trou", 0x68: "trou", 0x70: "sortie (tapis)", 0x71: "porte", 0x72: "échelle",
        0x73: "escalier", 0x74: "entrée de grotte", 0x75: "porte", 0x76: "sortie (tapis)", 0x78: "sortie (tapis)",
        0x79: "porte", 0x7A: "escalier", 0x7B: "entrée de grotte", 0x7C: "téléporteur", 0x7D: "porte",
        0x7E: "sortie (tapis)", 0x90: "comptoir", 0x91: "bibliothèque", 0x93: "PC", 0x94: "radio",
        0x95: "carte de la région", 0x96: "étagère de magasin", 0x97: "télévision", 0x9D: "fenêtre",
        0x9F: "brûle-parfum",
    }
    CUT_TREES = {0x12, 0x1A}   # (COLL_CUT_TREE, COLL_CUT_TREE_1A)
    HEADBUTT_TREES = {0x15, 0x1D}   # (COLL_HEADBUTT_TREE, _1D: the small round trees of forests and routes)
    GRASS = {0x08, 0x14, 0x18, 0x48, 0x49, 0x4A, 0x4B, 0x4C}   # (CheckGrassCollision's land ones: wild Pokémon)
    BLOCKED = {0x24, 0x2C, 0x30, 0x31, 0x32, 0x33}   # (water the player cannot swim into: whirlpools, waterfalls)
    OUTDOOR, INDOOR, CAVE = (1, 2), (3, 6), 4   # wEnvironment: TOWN, ROUTE; INDOOR, GATE; CAVE (wild Pokémon anywhere)

    def collision_permissions(self):
        """CollisionPermissionTable (256 bytes; the French ROMs' ported symbols lack it: it is at the English ROM's
        offset, the same bytes)."""
        if not hasattr(self, "_perm"):
            src = self.name if "CollisionPermissionTable" in games.symbols(self.name) else \
                games.GAMES[self.name]["ported_from"]
            o = games.rom_offset(src, "CollisionPermissionTable")
            self._perm = self.rom[o:o + 256]
        return self._perm

    def far(self, bank_sym, ptr_sym):
        """ROM offset of a (bank byte, little-endian pointer) pair kept in WRAM."""
        a = self.rd(self.s(ptr_sym)) | self.rd(self.s(ptr_sym) + 1) << 8
        return a if a < 0x4000 else self.rd(self.s(bank_sym)) * 0x4000 + a - 0x4000

    def surfing(self):
        """On the water (wPlayerState PLAYER_SURF 4, PLAYER_SURF_PIKA 8)."""
        return self.rd(self.s("wPlayerState")) in (4, 8)

    def stepping(self):
        """The player is turning or moving (wPlayerAction OBJECT_ACTION_STEP 2; standing 1). A ledge hop moves the
        player's x / y one cell at a time over ~30 frames: the position read mid-hop is the ledge's wall."""
        return self.rd(self.s("wPlayerAction")) == 2

    def elevation(self):
        """(level of the player's cell in the last full_map's "elev", 0): goto_full's levels (see full_map)."""
        _, x, y = self.position()
        elev = getattr(self, "_elev", None)
        return (int(elev[y][x], 16) if elev and 0 <= y < len(elev) and 0 <= x < len(elev[0]) else 0), 0

    def map_cells(self):
        """The map's cells: (w, h, collision rows, block id rows, environment), from wOverworldMapBlocks (live: a
        door a script opened, a tree cut show at once). That buffer is shared (Bill's PC, the Hall of Fame, a link;
        Gold / Silver decompress pictures there): unless most blocks are the map's own (its ROM blocks,
        wMapBlocksBank / Pointer), the last good copy of this map is used, else the ROM's."""
        rd, s, rom = self.rd, self.s, self.rom
        bw, bh = rd(s("wMapWidth")), rd(s("wMapHeight"))
        if not (0 < bw <= 64 and 0 < bh <= 64):
            return None
        stride = bw + 6
        ov = s("wOverworldMapBlocks")
        raw = bytes(self.mem[ov:ov + stride * (bh + 6)])
        live = b"".join(raw[(y + 3) * stride + 3:(y + 3) * stride + 3 + bw] for y in range(bh))
        o = self.far("wMapBlocksBank", "wMapBlocksPointer")
        coll = self.far("wTilesetCollisionBank", "wTilesetCollisionAddress")
        if o + bw * bh > len(rom) or coll + 1024 > len(rom):   # (no map loaded yet: the title screen, the intro)
            return None
        own = rom[o:o + bw * bh]
        key = (rd(s("wMapGroup")), rd(s("wMapNumber")))
        good = self.__dict__.setdefault("_live_blocks", {})
        if sum(a == b for a, b in zip(live, own)) * 4 >= 3 * len(own):
            good[key] = live
        else:
            live = good.get(key, own)
        blocks = [[live[(cy // 2) * bw + cx // 2] for cx in range(2 * bw)] for cy in range(2 * bh)]
        colls = [[rom[coll + 4 * b + (cy % 2) * 2 + cx % 2] if b else 0xFF for cx, b in enumerate(row)]
                 for cy, row in enumerate(blocks)]
        return 2 * bw, 2 * bh, colls, blocks, rd(s("wEnvironment"))

    def full_map(self):
        """The whole current map, one cell per step (map_cells): '#' blocked, 'C' a small tree Cut opens, 'H' a Headbutt tree, '.' walkable, '"' tall grass (wild
        Pokémon: CheckGrassCollision's collisions), '~' water (Surf), 'v ^ < >' the wall a ledge jumps over, 'D' a
        warp the game takes (CheckWarpCollision: the cell's collision 0x60 / 0x68 / 0x7x), 'N' a map object
        (map_objects, its kind in "objects"). "elev" (only on maps with side walls whose other side is open): levels
        as Gen 3's (wall_levels), so goto's BFS does not cross a side wall. Colours: the real ones (VRAM tiles +
        palettes, cell_colours), else plain by kind. Labels: the collision's name, else the floor by wEnvironment,
        walls by their colour (mapart.guess) but indoors."""
        cells = self.map_cells()
        if not cells:
            return None
        w, h, colls, blocks, env = cells
        rd, s = self.rd, self.s
        key = (rd(s("wMapGroup")), rd(s("wMapNumber")))
        perm = self.collision_permissions()
        cache = self.__dict__.setdefault("_fm_cache", {})
        sig = (key, tuple(map(tuple, colls)))
        base = cache.get("base")
        if not base or base[0] != sig:
            base = (sig, self.map_base(w, h, colls, perm, env))
            cache["base"] = base
        rows, names, walls = [list(r) for r in base[1][0]], [list(r) for r in base[1][1]], base[1][2]
        colours = self.cell_colours(key, w, h, blocks, rows)
        for y in range(h):   # (walls but indoors: what they look like, Gen 3's guess on the real colour)
            for x in range(w):
                if names[y][x] is None:
                    names[y][x] = "mur / meuble" if env in self.INDOOR else (
                        mapart.guess(True, colours[y, x]).replace("eau / obstacle", "mur / obstacle"))
        objects = self.map_objects()
        for o in objects:
            rows[o["y"]][o["x"]] = "N"
            names[o["y"]][o["x"]] = "personnage / objet"
        # (the map's events in ROM: 2 filler bytes, the warp count, 5 bytes a warp: y, x, warp, map group, number)
        warps, ev = [], self.far("wMapScriptsBank", "wMapEventsPointer") + 2
        for i in range(min(self.rom[ev], 32) if ev + 161 < len(self.rom) else 0):
            y, x, _, dg, dn = self.rom[ev + 1 + 5 * i:ev + 6 + 5 * i]
            if 0 <= x < w and 0 <= y < h and (colls[y][x] in (0x60, 0x68) or colls[y][x] & 0xF0 == 0x70):
                warps.append((x, y, self.maps.get((dg, dn), "?")))
                rows[y][x] = "D"
                names[y][x] = f"passage → {warps[-1][2]}"
        exits, conn = {}, rd(s("wMapConnections"))
        for bit, side, sym in ((3, "nord", "wNorthMapConnection"), (2, "sud", "wSouthMapConnection"),
                               (1, "ouest", "wWestMapConnection"), (0, "est", "wEastMapConnection")):
            if conn >> bit & 1:
                exits[side] = self.maps.get((rd(s(sym)), rd(s(sym) + 1)), "?")
        label = mapart.Labels()
        out = {"rows": ["".join(r) for r in rows], "warps": warps, "exits": exits,
               "colors": mapart.hex_rows(colours), "kinds": [[label(n) for n in r] for r in names],
               "labels": label.names, "objects": objects, "player_icon": self.player_icon()}
        self._elev = None
        if walls:
            out["elev"] = self._elev = self.wall_levels(w, h, rows, walls)
        return out

    def walk_grid(self):
        """9x10 cells around the player (row 4, column 4), as Gen 1 / 3 give it: '@' the player, '.' walkable (grass,
        a warp too), '~' water, '#' blocked (a ledge's wall too), 'N' a map object. From full_map; past the map's
        edges the cells of wOverworldMapBlocks' border (the next map's strip, or the border block)."""
        fm = self.full_map()
        if not fm:
            return None
        _, px, py = self.position()
        rows, h, w = fm["rows"], len(fm["rows"]), len(fm["rows"][0])
        stride, ov = w // 2 + 6, self.s("wOverworldMapBlocks")
        raw = bytes(self.mem[ov:ov + stride * (h // 2 + 6)])
        coll, perm = self.far("wTilesetCollisionBank", "wTilesetCollisionAddress"), self.collision_permissions()
        grid = []
        for y in range(py - 4, py + 5):
            line = ""
            for x in range(px - 4, px + 6):
                if (x, y) == (px, py):
                    line += "@"
                elif 0 <= x < w and 0 <= y < h:
                    ch = rows[y][x]
                    line += "." if ch in '."D' else ch if ch in "~N" else "#"
                else:
                    bx, by = x // 2 + 3, y // 2 + 3
                    b = raw[by * stride + bx] if 0 <= bx < stride and 0 <= by * stride + bx < len(raw) else 0
                    c = self.rom[coll + 4 * b + (y % 2) * 2 + x % 2] if b else 0xFF
                    line += "#" if perm[c] & 0xF == 0xF or c in self.BLOCKED else "~" if perm[c] & 0xF == 1 else "."
            grid.append(line)
        return grid

    def map_base(self, w, h, colls, perm, env):
        """What the map's collisions make of each cell (cached while the map's blocks stay): (rows, labels (None: a
        plain wall, named once its colour is known), side walls {(x, y, dx, dy)}: the cell's side shut)."""
        floor = "sol / chemin" if env in self.OUTDOOR else "sol (rencontres)" if env == self.CAVE else "sol"
        rows = [["#"] * w for _ in range(h)]
        names = [[None] * w for _ in range(h)]
        walls = set()
        for y in range(h):
            for x in range(w):
                c = colls[y][x]
                p = perm[c] & 0xF
                name = self.COLL_LABELS.get(c)
                if p == 0xF or c in self.BLOCKED:
                    names[y][x] = name
                    if c in self.CUT_TREES:   # (blocked like a wall, but Cut opens it: its own character)
                        rows[y][x] = "C"
                    elif c in self.HEADBUTT_TREES:   # (blocked; Headbutt shakes Pokémon out of it)
                        rows[y][x] = "H"
                    continue
                if c & 0xF0 in (0xB0, 0xC0):
                    for bit, (dx, dy) in self.FACE_STEPS.items():
                        if self.HOPS[c & 7] & bit:
                            walls.add((x, y, dx, dy))
                if p == 1:
                    rows[y][x], names[y][x] = "~", name or "eau"
                elif c in self.GRASS:
                    rows[y][x], names[y][x] = '"', name or "hautes herbes"
                else:
                    rows[y][x], names[y][x] = ".", name or floor
        for y in range(h):   # ledges: the wall beyond the cell, in each way the player hops from it
            for x in range(w):
                c = colls[y][x]
                if c & 0xF0 != 0xA0:
                    continue
                for bit, (dx, dy) in self.FACE_STEPS.items():
                    fx, fy = x + dx, y + dy
                    if self.HOPS[c & 7] & bit and 0 <= fx < w and 0 <= fy < h and rows[fy][fx] == "#":
                        rows[fy][fx] = self.LEDGE_CHARS[(dx, dy)]
                        names[fy][fx] = "rebord (saut " + {"v": "↓", "^": "↑", "<": "←", ">": "→"}[rows[fy][fx]] + ")"
        # a side wall whose other side is open (the rest change nothing)
        walls = {(x, y, dx, dy) for x, y, dx, dy in walls
                 if 0 <= x + dx < w and 0 <= y + dy < h and rows[y + dy][x + dx] in '."~'}
        return rows, names, walls

    def wall_levels(self, w, h, rows, walls):
        """goto_full's "elev" rows for side walls. goto never steps between two cells of different levels when
        neither is 0 (Gen 3's rule; a cell of level 0 goes with any): the cells on either side of a side wall get a
        level, every other cell 0. Such cells next to each other without a wall between them must share theirs
        (a cliff's foot along its length), so they are grouped, and two groups a wall separates get different
        levels (1-14 but 3, goto's Surf banks). A group walled off from itself gets none (its wall not seen)."""
        shut = set()
        for x, y, dx, dy in walls:
            shut.add(((x, y), (x + dx, y + dy)))
            shut.add(((x + dx, y + dy), (x, y)))
        marked = {a for a, _ in shut}
        group, n = {}, 0
        for start in sorted(marked):
            if start in group:
                continue
            group[start], todo = n, [start]
            while todo:
                x, y = todo.pop()
                for nb in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                    if nb in marked and nb not in group and ((x, y), nb) not in shut:
                        group[nb] = n
                        todo.append(nb)
            n += 1
        touch = {k: set() for k in range(n)}
        for a, b in shut:
            touch[group[a]].add(group[b])
        level = {}
        for k in sorted(touch, key=lambda k: -len(touch[k])):
            used = {level.get(o) for o in touch[k]}
            level[k] = 0 if k in touch[k] else next(
                (v for v in (1, 2, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14) if v not in used), 0)
        out = [["0"] * w for _ in range(h)]
        for (x, y), k in group.items():
            out[y][x] = "%x" % level[k]
        return ["".join(r) for r in out]

    def palette_attrs(self):
        """attrs[t] for a block's tile id t: (VRAM bank, BG palette, the tile id in that bank), as
        _ScrollBGMapPalettes sets them: a nybble a tile in the tileset's palette map (wTilesetPalettes, in that
        function's bank). Crystal: nybble bit 3 = VRAM bank 1, the tile id's bit 7 cleared. Gold / Silver: bit 3 =
        the roof palette, one per map group (a table found in the function: ld a, [wMapGroup] / dec a / ld hl,
        table). None when the palette map's pointer is not one (no map loaded)."""
        rom, rd, s = self.rom, self.rd, self.s
        bank = games.symbols(self.name)["_ScrollBGMapPalettes"][0]
        code = games.rom_offset(self.name, "_ScrollBGMapPalettes")
        ptr = rd(s("wTilesetPalettes")) | rd(s("wTilesetPalettes") + 1) << 8
        pm = bank * 0x4000 + ptr - 0x4000
        if not 0x4000 <= ptr < 0x8000:
            return None
        g = s("wMapGroup")
        at = rom.find(bytes((0xFA, g & 0xFF, g >> 8, 0x3D, 0x21)), code, code + 0x60)
        roof = rom[bank * 0x4000 + (rom[at + 5] | rom[at + 6] << 8) - 0x4000 + rd(g) - 1] & 7 if at >= 0 else None
        out = []
        for t in range(256):
            nyb = rom[pm + t // 2] >> 4 * (t & 1) & 0xF
            if roof is None:
                out.append((nyb >> 3 & 1, nyb & 7, t & 0x7F))
            else:
                out.append((0, roof if nyb & 8 else nyb & 7, t))
        return out

    def cell_colours(self, key, w, h, blocks, rows):
        """(h, w, 3) colours of the map's cells: the real ones, the average of each cell's pixels from the tiles in
        VRAM and the BG palettes, trusted once the cells on screen match the frame (the overworld drawn, not a menu,
        a battle, a fade, a step under way: screen_matches), and kept for the map; before that, plain colours by
        kind (mapart.GEN2_PLAIN). Time of day changes the palettes: checked again."""
        rd, s, mem = self.rd, self.s, self.mem
        art = self.__dict__.setdefault("_art", {})
        # (wBGPals1: the palettes loaded; wBGPals2, what the hardware gets, is wBGPals1 faded during a fade: colours
        # computed from it during a fade to black would match a black screen)
        bank, a = games.symbols(self.name)["wBGPals1"]
        pals = bytes(mem[bank, a:a + 64]) if a >= 0xD000 else bytes(mem[a:a + 64])
        tkey = (key, self.far("wTilesetBlocksBank", "wTilesetBlocksAddress"), rd(s("wTilesetPalettes")),
                rd(s("wTilesetPalettes") + 1))
        good = art.get(tkey)
        attrs = None
        if (not good or good[0] != pals) and not rd(self.battle) and not mem[0xFF40] & 0x10:
            attrs = self.palette_attrs()
        if attrs:
            tiles = np.stack([mapart.gen2_tiles(mem[b, 0x8800:0x9800]) for b in (0, 1)])
            o = tkey[1]
            table = mapart.gen2_cell_colours(tiles, pals, attrs, self.rom[o:o + 4096].ljust(4096, b"\0"))
            if self.screen_matches(table, blocks, w, h):
                art[tkey] = good = (pals, table)
        if good:
            yy, xx = np.indices((h, w))
            return good[1][np.array(blocks, np.int32), yy % 2, xx % 2]
        out = np.zeros((h, w, 3), np.uint8)
        for y in range(h):
            for x in range(w):
                c = mapart.GEN2_PLAIN.get(rows[y][x], 0x6f7468)
                out[y, x] = (c >> 16 & 255, c >> 8 & 255, c & 255)
        return out

    def screen_matches(self, table, blocks, w, h):
        """The colours computed are the screen's: of the 10 x 9 cells shown (the player's at column 4, row 4; the
        border's cells too) that are not black (a room's void), at least half and 16 have the frame's average colour
        there (a text box, the people, a step under way spoil some; a menu, a battle, a fade all of them)."""
        rd, s = self.rd, self.s
        _, px, py = self.position()
        frame = np.asarray(self.pyboy.screen.ndarray)[:144, :160, :3].astype(np.int32)
        stride = rd(s("wMapWidth")) + 6
        ov = s("wOverworldMapBlocks")
        raw = bytes(self.mem[ov:ov + stride * (rd(s("wMapHeight")) + 6)])
        ok = seen = 0
        for r in range(9):
            for c in range(10):
                x, y = px - 4 + c, py - 4 + r
                bx, by = x // 2 + 3, y // 2 + 3
                if not (0 <= bx < stride and 0 <= by * stride + bx < len(raw)):
                    continue
                want = table[raw[by * stride + bx], y % 2, x % 2].astype(np.int32)
                if want.max() <= 24:
                    continue
                got = frame[16 * r:16 * r + 16, 16 * c:16 * c + 16].reshape(-1, 3).mean(0)
                seen += 1
                ok += int(np.abs(got - want).max() <= 3)
        return ok >= 16 and 2 * ok >= seen

    def owned(self, dex):
        """The Pokédex says this species was caught (None: not a species of this game)."""
        if not 0 < dex <= 251:
            return None
        return bool(self.rd(self.s("wPokedexCaught") + (dex - 1) // 8) >> ((dex - 1) % 8) & 1)

    def pokedex(self):
        """The window's Pokédex tab: {"owned", "seen"}, the flags as bytes (bit (number - 1), wPokedexCaught and
        wPokedexSeen after it, WRAM bank 1); None before a game is loaded."""
        if not self.save_loaded():
            return None
        s = self.s
        return {"owned": self.rds(s("wPokedexCaught"), 32), "seen": self.rds(s("wPokedexSeen"), 32)}

    def sram_sym(self, sym):
        """(bank, address) of a cartridge RAM symbol; the French ROMs' ported symbols have no SRAM ones: the English
        ROM they were ported from has the same save layout."""
        syms = games.symbols(self.name)
        if sym not in syms and games.GAMES[self.name].get("ported_from"):
            syms = games.symbols(games.GAMES[self.name]["ported_from"])
        return syms[sym]

    def boxes(self):
        """The PC's boxes (boxes.py's schema): 14 boxes of 20, their names in WRAM (wBoxNames, 9 bytes each, the
        player can rename them). The current box lives in the cartridge's SRAM (sBox, bank 1: the PC writes there
        at once), the others in sBox1..14 (banks 2 and 3; the current one's slot there is stale), copied when the
        box is changed. A box never written (count too big, no 0xFF after its list) reads empty."""
        if not self.save_loaded():
            return None
        rd, s, mem = self.rd, self.s, self.mem
        cap, count = 20, 14
        size = 2 + cap + 32 * cap + 2 * self.name_len * cap
        cur = rd(s("wCurBox"))
        if cur >= count:
            return None
        raws = []
        for k in range(count):
            bank, a = self.sram_sym("sBox" if k == cur else f"sBox{k + 1}")
            raws.append(bytes(mem[bank, a:a + size]))
        at = s("wBoxNames")
        names = [text_of(self.rds(at + 9 * k, 9), self.chars) or f"BOX{k + 1}" for k in range(count)]

        def mon(raw, k, b, nick):
            sp, dvs = raw[b], raw[b + 21] << 8 | raw[b + 22]
            egg = raw[1 + k] == 0xFD   # (the species list marks an egg; the struct has its species)
            atk, de, spd, spc = dvs >> 12, dvs >> 8 & 15, dvs >> 4 & 15, dvs & 15
            ratio = self.base[sp][13] if sp in self.base else 0xFF
            gender = None if ratio == 0xFF or egg else 0 if ratio == 0 else 1 if ratio == 0xFE else int(
                (atk << 4 | spd) <= ratio)
            level, bs = raw[b + 31], self.base.get(sp)
            card = self.box_card(raw, b, sp, level, dvs, 11, tuple(bs[1:7]) if bs else None, bs[22] if bs else 0)
            return {"slot": k, "species": species_name(self.species, sp), "dex": sp if 0 < sp < 252 else 0,
                    "level": level, "nick": "" if egg else nick, "uid": f"{raw[b + 6] << 8 | raw[b + 7]:04x}{dvs:04x}",
                    "gender": gender, "shiny": de == spd == spc == 10 and atk in (2, 3, 6, 7, 10, 11, 14, 15),
                    "item": self.item_name(raw[b + 1]) if raw[b + 1] else "", "egg": egg,
                    "types": self.types_of(sp), "moves": self.moves_raw(raw[b + 2:b + 6], raw[b + 23:b + 27]), **card}
        return self.box_result((cur, tuple(names), tuple(raws)), cur, names,
                               lambda k: self.box_list(raws[k], cap, 32, mon) or [None] * cap)

    def gender2(self, sp, dvs):
        """0 male, 1 female, None genderless: the attack DV and the speed DV (atk << 4 | spd) against the species'
        gender ratio (base stats +13: 0 all male, 0xFE all female, 0xFF none), as the game tells it."""
        ratio = self.base[sp][13] if sp in self.base else 0xFF
        if ratio == 0xFF:
            return None
        if ratio in (0, 0xFE):
            return 0 if ratio == 0 else 1
        return int((dvs >> 12 << 4 | dvs >> 4 & 15) <= ratio)

    def read_state(self):
        rd, s = self.rd, self.s
        party = []
        for i in range(min(rd(self.party_count), 6)):
            b = self.party_mon + i * 48
            sp, level = rd(b), rd(b + 31)
            rate = self.base[sp][22] if sp in self.base else 0
            party.append({
                "uid": f"{self.u16(b + 6):04x}{self.u16(b + 21):04x}",  # OT id + DVs: same Pokémon wherever it is
                "species": species_name(self.species, sp), "nick": text_of(self.rds(self.nicks + i * self.name_len, self.name_len), self.chars),
                "dex": sp if 0 < sp < 252 else 0,
                "level": level, "hp": self.u16(b + 34), "max_hp": self.u16(b + 36),
                "status": status_text(rd(b + 32)), "types": self.types_of(sp),
                "exp": (rd(b + 8) << 16) | (rd(b + 9) << 8) | rd(b + 10),
                "exp_level": exp_for(level, rate), "exp_next": exp_for(level + 1, rate) if level < 100 else 0,
                "stats": {"ATK": self.u16(b + 38), "DEF": self.u16(b + 40), "SPD": self.u16(b + 42),
                          "SPC": self.u16(b + 44), "SPD_DEF": self.u16(b + 46)},
                "moves": self.move_list(b + 2, b + 23),
                "item": self.item_name(rd(b + 1)) if rd(b + 1) else "",
                "gender": self.gender2(sp, self.u16(b + 21)),
                "slot": i,
            })
        key = (rd(self.group), rd(self.number))
        m = s("wMoney")
        johto, kanto = rd(s("wJohtoBadges")), rd(s("wKantoBadges"))
        st = {
            "game": self.name, "gen": 2,
            "map": self.maps.get(key, f"map {key[0]}:{key[1]}"), "map_id": f"{key[0]}:{key[1]}",
            "x": rd(self.x), "y": rd(self.y),
            "facing": FACING_NAMES.get(rd(self.facing) & 0xC, rd(self.facing)),
            "player": text_of(self.rds(s("wPlayerName"), self.name_len), self.chars), "rival": text_of(self.rds(s("wRivalName"), self.name_len), self.chars),
            "money": (rd(m) << 16) | (rd(m + 1) << 8) | rd(m + 2),
            "badges": [n for k, n in enumerate(JOHTO_BADGES) if johto >> k & 1]
                      + [n for k, n in enumerate(KANTO_BADGES) if kanto >> k & 1],
            "dex_owned": sum(bin(rd(s("wPokedexCaught") + k)).count("1") for k in range(32)),
            "party": party,
            "bag": [it for _, items in self.pockets() for it in items],
            "league": rd(s("wHallOfFameCount")),  # Hall of Fame entries
            "battle": rd(self.battle),
            "playtime": [(rd(s("wGameTimeHours")) << 8) | rd(s("wGameTimeHours") + 1),  # big-endian word
                         rd(s("wGameTimeMinutes")), rd(s("wGameTimeSeconds"))],
        }
        if st["battle"]:
            e = self.enemy
            t1, t2 = TYPES.get(rd(e + 30), "?"), TYPES.get(rd(e + 31), "?")
            # wEnemyMon: battle_struct (item +1, moves +2, DVs +6, PP +8, stats +20)
            st["enemy"] = {"uid": f"foe:{rd(e):02x}:{self.u16(e + 6):04x}",
                           "species": species_name(self.species, rd(e)), "level": rd(e + 13),
                           "dex": rd(e) if 0 < rd(e) < 252 else 0,
                           "hp": self.u16(e + 16), "max_hp": self.u16(e + 18), "status": status_text(rd(e + 14)),
                           "types": [t1] if t1 == t2 else [t1, t2],
                           "stats": {"ATK": self.u16(e + 20), "DEF": self.u16(e + 22), "SPD": self.u16(e + 24),
                                     "SPC": self.u16(e + 26), "SPD_DEF": self.u16(e + 28)},
                           "item": self.item_name(rd(e + 1)) if rd(e + 1) else "",
                           "moves": self.move_list(e + 2, e + 8)}
            st["enemies"] = [st["enemy"]]
            for m in party:
                m["active"] = m["slot"] == rd(s("wCurBattleMon"))
            if st["battle"] == 2:   # (a trainer's: his whole party, one ball each)
                at = s("wOTPartyMons")
                st["foe_party"] = [ball_state(self.u16(at + 48 * k + 0x22), rd(at + 48 * k + 0x20))
                                   for k in range(min(rd(s("wOTPartyCount")), 6))]
        rows = self.screen_text()
        st["screen"] = rows if has_text(rows) else None
        try:   # (the 9x10 cells around the player, from full_map; none in a battle)
            st["grid"] = None if st["battle"] else self.walk_grid()
        except Exception:  # noqa: BLE001  (between two maps)
            st["grid"] = None
        box = "" if st["battle"] else self.storage_screen()
        if box:   # (Bill's PC's box screen: its cursor is a sprite, not in the text)
            st["menu"] = box
        return st

    def storage_cursor(self):
        """Bill's PC's box screen (withdraw / deposit / move without mail): {"state": "main" (or "menu": the small
        menu over the list), "kind": "list", "pos": the line under the cursor (wBillsPC_ScrollPosition +
        CursorPosition), "count": the lines (wBillsPC_NumMonsInBox: the Pokémon + CANCEL), "party": the team's list
        (wBillsPC_LoadedBox 0), "box" (the box listed)}; None when that screen is not up: its frames are told by the
        tile map (the title box at columns 8-19, rows 0-2; the list's frame to row 13), the wBillsPC_ variables
        being a buffer other screens use too."""
        t = self.tiles()
        if not (t[8] == 0x79 and t[19] == 0x7B and t[48] == 0x7D and t[260 + 8] == 0x7D):
            return None
        rd, s = self.rd, self.s
        n, pos = rd(s("wBillsPC_NumMonsInBox")), rd(s("wBillsPC_ScrollPosition")) + rd(s("wBillsPC_CursorPosition"))
        if not 0 < n <= 21 or pos >= n:
            return None
        # (wBillsPC_LoadedBox: 0 the team, 1-14 a box, 15 the current box: it lives in its own SRAM place)
        loaded = rd(s("wBillsPC_LoadedBox"))
        sub = any(t[20 * row + 9] == 0x7C and t[20 * row + 10] == 0xED for row in range(3, 14))
        return {"state": "menu" if sub else "main", "kind": "list", "pos": pos, "count": n, "party": loaded == 0,
                "box": loaded - 1 if 1 <= loaded <= 14 else rd(s("wCurBox"))}

    def storage_screen(self):
        """The `menu:` line of Bill's PC's box screen: `pc_list (...)`, its small menu `pc_list_menu (cursor k/n =
        ...)`; "" when that screen is not up."""
        import boxes as boxtext
        c = self.storage_cursor()
        if not c:
            return ""
        b = self.boxes()
        if not b or not 0 <= c["box"] < len(b["boxes"]):
            return ""
        if c["party"]:
            mons, where = [{"species": m["species"], "level": m["level"], "nick": m["nick"], "item": m.get("item")}
                           for m in self.party_list()], "l'équipe"
        else:
            box = b["boxes"][c["box"]]
            mons = [m for m in box["mons"] if m]
            where = f"{box['name']} ({len(mons)}/{b['capacity']})"
        pos, n = c["pos"], c["count"]
        what = ("CANCEL / RETOUR (dernière ligne)" if pos == n - 1 else
                boxtext.mon_text(mons[pos]) if pos < len(mons) else "?")
        if c["state"] == "menu":   # (the small menu over the list: its lines in the tile map, ▶ on the chosen one)
            rows = self.screen_text()
            items = [(r[11:19].strip(), r[10] == "▶") for r in rows[3:14] if r[9] == "│" and r[11:19].strip()]
            if items:
                k = next((i for i, (_, on) in enumerate(items) if on), 0)
                return (f"pc_list_menu (cursor {k + 1}/{len(items)} = {items[k][0]} ; "
                        f"{' / '.join(t for t, _ in items)} ; pour {what} ; up / down : choisir, \"a\" : valider, "
                        f"\"b\" : fermer ce menu)")
        other = "" if c["party"] else "(une autre boîte : CHANGER BOITE au menu du PC), "
        return (f"pc_list (liste de {where} ; cursor {pos + 1}/{n} = {what} ; le curseur est l'image à gauche, la "
                f"liste montre 5 lignes à la fois ; up / down : choisir, {other}\"a\" : ce Pokémon (son petit menu), "
                f"\"b\" : retour ; ./g box goto <ligne> : y aller)")

    def party_list(self):
        """The team as the box text writes a Pokémon (species, level, nickname, item)."""
        rd = self.rd
        out = []
        for i in range(min(rd(self.party_count), 6)):
            b = self.party_mon + i * 48
            out.append({"species": species_name(self.species, rd(b)), "level": rd(b + 31),
                        "nick": text_of(self.rds(self.nicks + i * self.name_len, self.name_len), self.chars),
                        "item": self.item_name(rd(b + 1)) if rd(b + 1) else ""})
        return out


# --- the Pokédex's entries (pokedex.py's dex.json: the window's bubble) ----------------------------------------------
# What the game's entry page shows (ShowPokedexData in Gen 1, DisplayDexEntry in Gen 2): the category is written for
# a species only seen (before the "owned" test), height, weight and the text only once it is caught (the seen page
# writes ?′??″ / ???m and no text); no types. Seen in the emulator: Red, Rouge, Green, Gold, Cristal.
DEX_SHOW = {"seen": ["category"], "caught": ["category", "height", "weight", "text"]}
DEX_BREAKS = (0x49, 0x4E, 0x4F, 0x51, 0x55)   # page, next, line, paragraph, cont: a line ends there
# a hyphen at a line's end that belongs to the words (lang.tidy would join "bluish-" / "white", "lui-" / "même"): the
# compounds the Gen 1 / 2 texts cut there, a number before it ("10000-volt"), a dash ("learns--")
DEX_KEEP_HYPHEN = (r"(?<=[\d-])-\n|-\n(?=(?:like|colou?red|white|blue|black|pitched|filled|hearted|headed|moving|"
                   r"bending|smelling|patterned|cupped|developed|than|evolved|même|être|seconde)\b)")
_dex_cache = {}


def _dex_tidy(text):
    """A Pokédex text on one line: lang.tidy, the hyphens of DEX_KEEP_HYPHEN kept."""
    import re

    import lang
    return lang.tidy(re.sub(DEX_KEEP_HYPHEN, "-", text), narrow=True)


def _dex_text(rom, a, chars, jp):
    """A Pokédex text from `a` to its end (0x50, or Gen 1's 0x5F that writes the closing "."), lines and pages as
    line ends; None when no end comes (not a text)."""
    out = []
    for k, b in enumerate(rom[a:a + 300]):
        if b in (0x50, 0x5F):
            text = "".join(out) + ("." if b == 0x5F else "")
            return _hira_context(text) if jp else text
        if b == 0x00 and not k:   # (Gen 1's text_far texts open with TX_START)
            continue
        out.append("\n" if b in DEX_BREAKS else ("ポケモン" if jp and b == 0x54 else chars.get(b, "?")))
    return None


def _dex_size(feet_in, lb10):
    """(decimetres, hectograms, imperial) from an English ROM's inches and pounds x 10."""
    return round(feet_in * 0.254), round(lb10 * 0.45359237), [feet_in, lb10]


def _dex_gen1(name, rom, chars, jp, imperial):
    """Gen 1: PokedexEntryPointers (bank 0x10, one pointer per internal species index): the category (0x50-ended),
    English feet, inches (a byte each) and pounds x 10 (u16), French / Japanese decimetres (a byte) and hectograms
    (u16), then the text: text_far (0x17, address, bank) in the Western ROMs, written there in Japanese Green."""
    ptrs, order = games.rom_offset(name, "PokedexEntryPointers"), games.rom_offset(name, "PokedexOrder")
    index = {}
    for idx in range(1, 191):
        index.setdefault(rom[order + idx - 1], idx)
    out = {}
    for n in range(1, 152):
        p = rom[ptrs + 2 * (index[n] - 1)] | rom[ptrs + 2 * (index[n] - 1) + 1] << 8
        a = ptrs - ptrs % 0x4000 + p - 0x4000
        end = rom.index(0x50, a, a + 12)
        e = {"category": _dex_text(rom, a, chars, jp)}
        a = end + 1
        if imperial:
            e["height"], e["weight"], e["imperial"] = _dex_size(rom[a] * 12 + rom[a + 1], rom[a + 2] | rom[a + 3] << 8)
            a += 4
        else:
            e["height"], e["weight"] = rom[a], rom[a + 1] | rom[a + 2] << 8
            a += 3
        if rom[a] == 0x17:
            a = rom[a + 3] * 0x4000 + (rom[a + 1] | rom[a + 2] << 8) - 0x4000
        e["text"] = _dex_tidy(_dex_text(rom, a, chars, jp))
        out[n] = e
    return out


def _dex_gen2(name, rom, chars, imperial):
    """Gen 2: PokedexDataPointerTable (u16 per species, by national number); the entry's bank comes from
    GetDexEntryPointer's code: Gold / Silver add (number - 1) >> 6 to a first bank (`add $68`), Crystal takes it from
    a 4-byte table (`ld hl, .PokedexEntryBanks`). The entry: the category (0x50-ended), English height (feet x 100 +
    inches) and pounds x 10 (u16 each), French decimetres (a byte) and hectograms (u16), then two pages, each
    0x50-ended, lines parted by 0x4E. The French ROMs' ported symbols have both labels; the sizes' length is read from
    GetDexEntryPagePointer (its `inc hl` after the category's loop: 4 English, 3 French), not guessed."""
    import re
    table, fn = games.rom_offset(name, "PokedexDataPointerTable"), games.rom_offset(name, "GetDexEntryPointer")
    code = bytes(rom[fn:table])
    m = re.search(rb"\x07\x07\xe6\x03(?:\xc6(.)|\x21(..))", code, re.S)
    if m.group(1):
        banks = [m.group(1)[0] + k for k in range(4)]
    else:
        at = fn - fn % 0x4000 + (m.group(2)[0] | m.group(2)[1] << 8) - 0x4000
        banks = list(rom[at:at + 4])
    skip = len(re.search(rb"\xfe\x50\x20\xf7(\x23+)\x0d", code).group(1))
    if skip != (4 if imperial else 3):
        return None
    out = {}
    for n in range(1, 252):
        p = rom[table + 2 * (n - 1)] | rom[table + 2 * (n - 1) + 1] << 8
        a = banks[(n - 1) >> 6] * 0x4000 + p - 0x4000
        end = rom.index(0x50, a, a + 14)
        e = {"category": _dex_text(rom, a, chars, False)}
        a = end + 1
        if imperial:
            h = rom[a] | rom[a + 1] << 8
            e["height"], e["weight"], e["imperial"] = _dex_size(h // 100 * 12 + h % 100, rom[a + 2] | rom[a + 3] << 8)
        else:
            e["height"], e["weight"] = rom[a], rom[a + 1] | rom[a + 2] << 8
        a += skip
        first = _dex_text(rom, a, chars, False)
        second = _dex_text(rom, rom.index(0x50, a) + 1, chars, False)
        # (a word may be cut across the two pages: "emmaga-" / "sinée")
        e["text"] = _dex_tidy(first + "\n" + second)
        out[n] = e
    return out


def dex_entries(name):
    """The game's Pokédex entries, read from its ROM (pokedex.py's module text has the form): {"lang", "show",
    "entries": {national number: {"category", "height" (dm), "weight" (hg)(, "imperial": [inches, pounds x 10] in
    the English ROMs), "text"}}}. Cached; None when the ROM is not understood (never raises)."""
    if name in _dex_cache:
        return _dex_cache[name]
    try:
        g = games.GAMES[name]
        rom = games.rom_path(name).read_bytes()
        chars, jp, imperial = charset(name), g["lang"] == "J", g["lang"] == "E"
        entries = (_dex_gen1(name, rom, chars, jp, imperial) if g["gen"] == 1 else
                   _dex_gen2(name, rom, chars, imperial))
        bad = not entries or any(not e["category"] or not e["text"] or not 0 < e["height"] < 300
                                 or not 0 < e["weight"] < 10000 for e in entries.values())
        out = None if bad else {"lang": g["lang"], "show": DEX_SHOW, "entries": entries}
    except Exception:  # noqa: BLE001  (a ROM not understood: no entries, the tab without its bubble's text)
        out = None
    _dex_cache[name] = out
    return out


def reader(name, pyboy):
    return (Gen1Reader if games.GAMES[name]["gen"] == 1 else Gen2Reader)(name, pyboy)

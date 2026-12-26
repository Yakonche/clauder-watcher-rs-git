"""Game state for Gen 3 (GBA: Emerald, FireRed), read through emu.Bus.

Addresses: games.gba_symbols (pret English table + language patch). Structure offsets: pret's
include/global.h and include/pokemon.h (identical for the French builds). Species/move/item data
and their French names: data/gen3/*.json (extracted by pokebot-gen3).
"""
import forms
import games
import numpy as np
import pokerus
import shiny

# the module-level names (constants, tables, decode, data_table...) and the reader's parts: ram3_*.py; every
# name stays readable as ram3.X
from ram3_base import (TYPES, FACING, ITEM_BALL_GFX, _HOENN_THINGS, THING_GFX, _HOENN_NAMES, THING_NAMES,  # noqa: F401
                       GFX_VARS, GFX_VAR_AT, REPEL_VAR, _HOENN_PLAYER, PLAYER_GFX, _HOENN_POSES,
                       PLAYER_POSE_GFX, _GFX_INFO_0,
                       FACE_ANIMS, FACE_MOVEMENTS, BERRY_TREE_MOVEMENT, BERRY_TREES_AT, BERRY_STAGES, TRAINERBATTLE,
                       TRAINER_FLAGS_START, HOENN_BADGES, KANTO_BADGES, ORDERS, LAYOUT, RS_FUNCS, _NATURE_STATS,
                       NATURE_EFFECT, MAP_OFFSET, FR_ACCENTS, FR_SMALL, ROOM_WORDS, fr_title, BEHAVIOUR_MARKS,
                       ACRO_RAILS, charmap, decode, data_table, gender3, exp_for, status_text, mark_active, _rom,
                       object_gfx_tables, fr_rom_mapsec, substructs)
from ram3_layouts import (BACKUP_MAP_LAYOUT, BATTLE_BAR_INFO, BATTLE_BARS_AT, BATTLE_POKEMON, ITEM_SLOT, MAIL, MENU,
                          OBJECT_EVENT, OBJECT_EVENT_GRAPHICS_INFO, PLAYER_AVATAR, POKEMON, ROAMER, RS_BATTLE_BARS,
                          SAVE_BLOCK1_HEAD, SAVE_BLOCK2_HEAD, SPRITE, TASK, WINDOW)
from ram3_bag import BagMixin
from ram3_boxes import BoxesMixin
from ram3_dex import DexMixin, _FRLG_CATEGORY_LOOP, _dex_table, _dex_types, dex_entries  # noqa: F401
from ram3_fly import RegionMapMixin
from ram3_map import WorldMixin
from ram3_menus import MenusMixin
from ram3_text import TextMixin
from reader import GameReader, gauge_hp, mark_hp_shown


class Gen3Reader(WorldMixin, TextMixin, MenusMixin, BagMixin, RegionMapMixin, DexMixin, BoxesMixin, GameReader):
    gen = 3

    def __init__(self, name, emu):
        import emu as emu_mod
        self.name, self.emu, self.bus = name, emu, emu_mod.Bus(emu)
        g = games.GAMES[name]
        self.lay = LAYOUT[g["game3"]]
        self.lang = g["language"]
        self.s = lambda sym: games.gba_addr(name, sym)
        self.maps = games.map_names(name)
        self.species = data_table("species")
        self.moves = data_table("moves")
        self.items = data_table("items")
        self.natures = data_table("natures")
        self.abilities = {a["name"].lower(): a for a in data_table("abilities")}
        self.ability_ids = data_table("abilities")
        # function pointers (ROM, thumb bit cleared) -> name, for menus/tasks/callbacks
        self.funcs = {a & ~1: n for a, n in g.get("funcs_extra", {}).items()}
        for sym, addrs in games.gba_patch_lists(name).items():  # translated addresses first
            for a in addrs:
                if 0x08000000 <= a < 0x0A000000:
                    self.funcs.setdefault(a & ~1, sym)
        for a, _, sym in games.gba_sym_lines(name):  # then English ones (same in RAM, not in ROM)
            if 0x08000000 <= a < 0x0A000000:
                self.funcs.setdefault(a & ~1, sym)
        if self.lay.get("static"):
            self.funcs = {a: RS_FUNCS.get(n, n) for a, n in self.funcs.items()}
        self._map_name_cache = {}
        self._fr_maps = {}
        self._heads = {}    # (graphics id, facing) -> the player's head file (player_icon)

    # helpers ---------------------------------------------------------------------------------
    def local(self, entry):
        names = entry.get("localised_names") or {}
        return names.get(self.lang) or names.get("E") or entry.get("name", "?")

    def sb1(self):
        return self.s("gSaveBlock1") if self.lay.get("static") else self.bus.u32(self.s("gSaveBlock1Ptr"))

    def sb2(self):
        return self.s("gSaveBlock2") if self.lay.get("static") else self.bus.u32(self.s("gSaveBlock2Ptr"))

    def callback2(self):
        return self.bus.u32(self.s("gMain") + 4) & ~1

    def ready(self):
        """True once a game is loaded: save blocks in EWRAM and a player name (FireRed / LeafGreen set the pointers
        at boot, Ruby / Sapphire have static blocks: the title screen has an empty name)."""
        sb1, sb2 = self.sb1(), self.sb2()
        return (0x02000000 <= sb1 < 0x02040000 and 0x02000000 <= sb2 < 0x02040000
                and self.bus.u8(sb2) not in (0x00, 0xFF))

    def fast_text(self):
        """The text speed set to fast (SaveBlock2's options bits 0-2 = 2, what the options menu writes; the text printer
        reads it for each message): None before a game is loaded, "" when it was fast already, else what it was
        (French, for `./g state`)."""
        if not self.ready():
            return None
        a = self.sb2() + SAVE_BLOCK2_HEAD.offset("options")
        b = self.bus.u8(a)
        if b & 7 == 2:
            return ""
        self._poke(a, [(b & 0xF8) | 2])
        return ("LENTE", "MOYENNE", "RAPIDE", "RAPIDE", "RAPIDE", "RAPIDE", "RAPIDE", "RAPIDE")[b & 7]

    def options(self):
        """The options menu as the game has it now (the window's Réglages tab: game_options.build); None before a
        game is loaded. SaveBlock2 (same in Ruby / Sapphire, Emerald, FireRed / LeafGreen): optionsButtonMode, and
        options, a u16 of bits: text speed 0-2 (slow, mid, fast), frame 3-7, sound 8, battle style 9, battle scene off
        10. The menu writes them when it is left (CANCEL or B), not while a value is changed."""
        import game_options
        if not self.ready():
            return None
        sb2 = SAVE_BLOCK2_HEAD.read(self.bus.bytes(self.sb2(), SAVE_BLOCK2_HEAD.size))
        bits = sb2["options"]
        values = {"text_speed": bits & 7, "battle_scene": bits >> 10 & 1, "battle_style": bits >> 9 & 1,
                  "sound": bits >> 8 & 1, "button_mode": sb2["optionsButtonMode"], "frame": bits >> 3 & 31}
        try:
            pics = game_options.frame_images(self.name)
        except Exception:  # noqa: BLE001  (the option is shown without its pictures)
            pics = None
        return game_options.build(self.name, values, {"frame": pics})

    def in_battle(self):
        """0 none, 1 wild, 2 trainer. gMain.inBattle (bit 1 at +0x439, after oamLoadDisabled) stays set
        while the bag or the party screen is open during a battle, unlike the battle callback."""
        if self.bus.u8(self.s("gMain") + self.lay.get("main_flags", 0x439)) & 2:
            return 2 if self.bus.u32(self.s("gBattleTypeFlags")) & 8 else 1
        return 0

    def position(self):
        if not self.ready():
            return (None, 0, 0)
        sb1 = SAVE_BLOCK1_HEAD.read(self.bus.bytes(self.sb1(), SAVE_BLOCK1_HEAD.size))
        return (sb1["mapGroup"], sb1["mapNum"]), sb1["posX"], sb1["posY"]

    def player_object(self):
        oid = self.bus.u8(self.s("gPlayerAvatar") + PLAYER_AVATAR.offset("objectEventId"))
        return self.s("gObjectEvents") + OBJECT_EVENT.size * oid

    def player_icon(self):
        """The file of the player's head as the game draws the player now (the minimap's marker):
        data/icons/<game>/player/<sprite>-<facing>.png, e.g. may-surf-left.png. The sprite is the player object's
        graphics id (ObjectEvent graphicsId: Brendan / May, Red / Leaf, on a bike, surfing, diving), the facing its
        facingDirection (direction's low nibble); each file written once from the ROM (player_head), the path kept.
        None before a game is loaded."""
        if not self.ready():
            return None
        o = OBJECT_EVENT.read(self.bus.bytes(self.player_object(), OBJECT_EVENT.size))
        if not o["flags"] & 1:   # (active)
            return None
        fam = games.GAMES[self.name]["game3"]
        gfx = PLAYER_POSE_GFX[fam].get(o["graphicsId"], o["graphicsId"])
        facing = FACING.get(o["direction"] & 0xF, "down")
        heads = self._heads
        if (gfx, facing) not in heads:
            import icons
            # ("-h3": the crop with the chin, 2026-11-26; the older files (cut at the chin, or with the shoulders) are
            # not used)
            path = icons.ICONS / self.name / "player" / f"{PLAYER_GFX[fam].get(gfx, f'gfx{gfx}')}-{facing}-h3.png"
            try:
                if not path.exists():
                    path.parent.mkdir(parents=True, exist_ok=True)
                    tmp = path.with_suffix(".tmp")
                    self.player_head(gfx, facing).save(tmp, "PNG")
                    tmp.replace(path)   # (the window may be loading it: never a half-written file)
                heads[gfx, facing] = str(path)
            except Exception:  # noqa: BLE001  (a sprite that cannot be read: the window keeps its dot)
                heads[gfx, facing] = None
        return heads[gfx, facing]

    def player_head(self, gfx, facing):
        """RGBA picture of the head of object graphics `gfx` standing towards `facing`, from the ROM:
        gObjectEventGraphicsInfoPointers[gfx] -> ObjectEventGraphicsInfo (paletteTag, width, height, anims, images);
        the face animation's first frame (AnimFrameCmd: image index bits 0-15, hFlip bit 22: the right facing is the
        left frame mirrored) -> images[i] (SpriteFrameImage: 4bpp tiles, row by row); colours by
        the paletteTag in sObjectEventSpritePalettes, colour 0 transparent. Head: from the first drawn row down to
        the face's last row (16x32 / 32x32 people: the narrowest row 9-11 rows below the top), then ONE row more (the
        chin seen from the side, the throat from the front) cut to that row's width: the owner wants the chin, not
        the shoulders, hands or bag beside it; 10 rows for a 16x16."""
        import icons
        table, pals = object_gfx_tables(self.name)
        info = OBJECT_EVENT_GRAPHICS_INFO.read(self.bus.bytes(self.bus.u32(table + 4 * gfx),
                                                              OBJECT_EVENT_GRAPHICS_INFO.size))
        pal_tag, w, h = info["paletteTag"], info["width"], info["height"]
        anims, images = info["anims"], info["images"]
        cmd = self.bus.u32(self.bus.u32(anims + 4 * FACE_ANIMS[facing]))
        tiles = self.bus.bytes(self.bus.u32(images + 8 * (cmd & 0xFFFF)), w * h // 2)
        idx = np.zeros((h, w), np.uint8)
        for t in range(w * h // 64):
            y, x = divmod(t, w // 8)
            idx[8 * y:8 * y + 8, 8 * x:8 * x + 8] = icons.tile_4bpp(tiles[32 * t:32 * t + 32])
        if cmd >> 22 & 1:
            idx = idx[:, ::-1]
        drawn = (idx != 0).sum(axis=1)
        top = int(np.argmax(drawn > 0))
        if h >= 32:
            below = drawn[top + 9:top + 12]
            face = top + 9 + max(i for i in range(len(below)) if below[i] == below.min())
            bottom = min(face + 1, h - 1)
        else:
            face = bottom = top + 9
        head = idx[top:bottom + 1].copy()
        span = np.flatnonzero(idx[face])
        if bottom > face and len(span):
            head[face - top + 1:, :span[0]] = 0
            head[face - top + 1:, span[-1] + 1:] = 0
        cols = np.flatnonzero((head != 0).any(axis=0))
        head = head[:, cols[0]:cols[-1] + 1]
        pal = self.bus.bytes(pals[pal_tag], 32)
        colours = [(0, 0, 0, 0)] + [icons.bgr555(int.from_bytes(pal[2 * c:2 * c + 2], "little")) for c in range(1, 16)]
        return icons.to_image(np.ascontiguousarray(head), colours)

    # struct PlayerAvatar: flags u8 (1 on foot, 2 Mach Bike / FireRed's bike, 4 Acro Bike, 8 surfing,
    # 0x10 underwater), the same in the three games
    def avatar_flags(self):
        if not self.ready():
            return 0
        return self.bus.u8(self.s("gPlayerAvatar"))

    def surfing(self):
        return bool(self.avatar_flags() & 0x18)

    # Levels (map blocks' bits 12-15, the same in the three families): 1 water, 3 most land, 4+ bridges, ledges
    # and platforms above it; 0 a transition (stairs: any level steps on and off it), 15 a bridge both levels keep
    # (walked over, surfed under). A step between two other levels is blocked (pret GetCollisionAtCoords:
    # COLLISION_ELEVATION_MISMATCH), except from the water onto land at level 3 (ashore)
    def elevation(self):
        """The player's (current, previous) level: ObjectEvent elevation (currentElevation low nibble, the tile's
        level unless 15; previousElevation high nibble, the last level other than 0 and 15)."""
        z = self.bus.u8(self.player_object() + OBJECT_EVENT.offset("elevation"))
        return z & 0xF, z >> 4

    def elevation_at(self, x, y):
        bl = self.backup_map()
        if bl is None:
            return None
        bl = BACKUP_MAP_LAYOUT.read(self.bus.bytes(bl, BACKUP_MAP_LAYOUT.size))
        try:
            return self.bus.u16(bl["map"] + 2 * ((y + MAP_OFFSET) * bl["width"] + x + MAP_OFFSET)) >> 12
        except (ValueError, IndexError):
            return None

    def surf_note(self, x, y, facing):
        """On foot facing water: why Surf will not start from here, else None. pret
        IsPlayerFacingSurfableFishableWater: the water must be at another level than the player (a mismatch) and
        the player at level 3 (previousElevation): from a bridge or a ledge above the water A asks nothing."""
        dx, dy = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}.get(facing, (0, 0))
        b = self.behaviour_at(x + dx, y + dy)
        if (dx, dy) == (0, 0) or BEHAVIOUR_MARKS.get(b) != "~" or b == 0x13:
            return None
        cur, prev = self.elevation()
        water = self.elevation_at(x + dx, y + dy)
        if water is None or (prev == 3 and cur and water not in (0, 15, cur)):
            return None
        return ("eau devant, en contrebas : Surf ne part pas d'un pont ni d'un rebord au-dessus de l'eau ; goto "
                "vers l'eau dit de quel bord partir")

    def yes_label(self):
        """The yes / no box's "yes" as this game writes it (OUI, YES)."""
        return (self.yes_no_labels() or ["YES" if games.GAMES[self.name]["lang"] == "E" else "OUI"])[0]

    def on_bike(self):
        return bool(self.avatar_flags() & 6)

    def stepping(self):
        """The player is between two tiles (PlayerAvatar.tileTransitionState +3: 1 during a step, then 2, 0)."""
        return self.ready() and self.bus.u8(self.s("gPlayerAvatar") + PLAYER_AVATAR.offset("tileTransitionState")) == 1

    # pokémon ---------------------------------------------------------------------------------
    def pokemon(self, addr, with_battle_stats=True):
        """A struct Pokemon (party, enemy party, a Pokémon carried) as a team card; None for an empty slot."""
        mon = POKEMON.read(self.bus.bytes(addr, POKEMON.size))
        personality, ot_id = mon["personality"], mon["otId"]
        if personality == 0 and ot_id == 0:
            return None
        sub = substructs(mon["secure"], personality, ot_id)
        g, a = sub["G"], sub["A"]
        species_id = g["species"]
        if not 0 < species_id < len(self.species):
            return None
        sp = self.species[species_id]
        exp = g["experience"]
        pp_bonuses = g["ppBonuses"]
        level = mon["level"]
        moves = []
        for k in range(4):
            mid = a["moves"][k]
            if not mid or mid >= len(self.moves):
                continue
            mv = self.moves[mid]
            base = mv.get("pp", 0)
            moves.append({"name": self.local(mv), "type": (mv.get("type") or "?").upper(), "power": mv.get("base_power", 0),
                          "acc": round((mv.get("accuracy") or 0) * 100), "pp": a["pp"][k],
                          "max_pp": base + ((pp_bonuses >> (2 * k)) & 3) * (base // 5)})
        rate = sp.get("level_up_type", "Medium Fast")
        # ability: second one when bit 31 of the IV word (misc substructure +4) is set
        abilities = sp.get("abilities") or []
        ability = abilities[min(sub["M"]["ivs"] >> 31, len(abilities) - 1)] if abilities else ""
        nature = self.natures[personality % 25]
        item = g["heldItem"]
        return {
            "uid": f"{personality:08x}",  # the same Pokémon whatever its place in the team
            "species": self.local(sp), "nick": decode(mon["nickname"]), "level": level,
            "dex": sp.get("national_dex_number") or 0,
            "hp": mon["hp"], "max_hp": mon["maxHP"], "status": status_text(mon["status"]),
            "types": [t.upper() for t in sp.get("types", [])],
            "exp": exp, "exp_level": exp_for(level, rate), "exp_next": exp_for(level + 1, rate) if level < 100 else 0,
            "stats": {"ATK": mon["attack"], "DEF": mon["defense"], "SPD": mon["speed"], "SPC": mon["spAttack"],
                      "SPD_DEF": mon["spDefense"]},
            "moves": moves,
            "ability": self.local(self.abilities.get(ability.lower(), {"name": ability})) if ability else "",
            "nature": self.local(nature),
            "nature_effect": NATURE_EFFECT.get(personality % 25, ""),
            "item": self.local(self.items[item]) if 0 < item < len(self.items) else "",
            "gender": gender3(sp, personality), "shiny": shiny.from_ids(ot_id, personality),
            "pokerus": pokerus.state(sub["M"]["pokerus"]),
            "ivs": [sub["M"]["ivs"] >> 5 * i & 31 for i in range(6)], "evs": list(sub["E"]["evs"]),
            **forms.gen3_form(self.name, sp.get("national_dex_number") or 0, personality),
        }

    def party(self):
        n = min(self.bus.u8(self.s("gPlayerPartyCount")), 6)
        base = self.s("gPlayerParty")
        out = []
        for i in range(n):
            m = self.pokemon(base + POKEMON.size * i)
            if m:
                m["slot"] = i  # its place in gPlayerParty (gBattlerPartyIndexes refers to it)
                out.append(m)
        return out

    def enemy(self):
        """Opponent's active Pokémon (the left one in a double battle)."""
        foes = self.enemies()
        return foes[0] if foes else None

    def _double(self):
        """A double battle: two battlers a side (gBattleTypeFlags bit 0, gBattlersCount 4)."""
        return bool(self.bus.u32(self.s("gBattleTypeFlags")) & 1) and self.bus.u8(self.s("gBattlersCount")) >= 4

    def _absent(self, battler):
        try:
            return bool(self.bus.u8(self.s("gAbsentBattlerFlags")) >> battler & 1)
        except KeyError:
            return False

    def foe_party(self):
        """The opponent's party as its balls show: "ok" / "status" / "ko" per Pokémon (gEnemyParty: personality, status,
        HP, out of the encrypted part)."""
        party, out = self.s("gEnemyParty"), []
        for k in range(6):
            raw = self.bus.bytes(party + POKEMON.size * k, POKEMON.size)
            if not POKEMON.get(raw, "personality") or not POKEMON.get(raw, "maxHP"):   # (no Pokémon)
                continue
            hp, status = POKEMON.get(raw, "hp"), POKEMON.get(raw, "status")
            out.append("ko" if not hp else "status" if status else "ok")
        return out

    def enemies(self):
        """The opponent's Pokémon on the field: battlers 1 and 3 (gBattleMons, the decrypted battle copies)."""
        out = []
        # the battle's start: gBattleMons is the last battle's until the intro copies the battlers (its personality is then
        # one of the opponent's party; the last one caught is the player's now); a wild battle's is gEnemyParty[0]
        party = self.s("gEnemyParty")
        known = {self.bus.u32(party + POKEMON.size * k + POKEMON.offset("personality")) for k in range(6)} - {0}
        foe = self.s("gBattleMons") + BATTLE_POKEMON.size   # (gBattleMons[1])
        if self.bus.u32(foe + BATTLE_POKEMON.offset("personality")) not in known:
            m = self.pokemon(party) if self.in_battle() == 1 and not self._double() else None
            if m:
                m["uid"] = f"foe1:{m['uid']}"
            return [m] if m else []
        for b in ((1, 3) if self._double() else (1,)):
            if b != 1 and self._absent(b):
                continue
            m = self.battle_mon(b)
            if m:
                out.append(m)
        return out

    def active_slots(self):
        """Party slots of the player's Pokémon on the field (gBattlerPartyIndexes of battlers 0 and 2; battler
        2 is a partner's in a multi battle)."""
        flags = self.bus.u32(self.s("gBattleTypeFlags"))
        battlers = (0, 2) if self._double() and not flags & (0x40 | 0x400000) else (0,)
        idx = self.s("gBattlerPartyIndexes")
        return [self.bus.u16(idx + 2 * b) for b in battlers if b == 0 or not self._absent(b)]

    # the battle's HP bars. A hit moves the bar first (healthbarupdate), gBattleMons' HP drops when it has arrived
    # (datahpupdate waits for it): the bar is read in its own structure.
    BAR_UNSET = -32768   # BattleBarInfo.currValue once set, before its first step

    @classmethod
    def bar_hp(cls, hp, max_hp, bar):
        """The HP a health box shows: `hp` (gBattleMons), unless its bar (a BATTLE_BAR_INFO's fields) is this HP bar on
        its way, or arrived before gBattleMons knows."""
        old, now = bar["oldValue"], bar["currValue"]
        new = min(max(old - bar["receivedValue"], 0), max_hp)
        if bar["maxValue"] != max_hp or hp not in (old, new):   # (the EXP bar's; an HP changed since without a bar)
            return hp
        return old if now == cls.BAR_UNSET else gauge_hp(now, max_hp) if now else new

    def hp_bars(self):
        """The HP the battle's bars show at this frame: [("player", party slot, HP), ("enemy", index in `enemies`,
        HP)...], a box not on screen left out, [] outside battles. Never raises."""
        try:
            return self._hp_bars()
        except Exception:  # noqa: BLE001  (called at every frame: never in the way of the game)
            return []

    def _hp_bars(self):
        bus, s = self.bus, self.s
        if not self.in_battle() or self.callback2() != s("BattleMainCB2") & ~1:   # (the bag, the team: no box)
            return []
        bars = (RS_BATTLE_BARS if self.lay.get("static") else
                bus.u32(bus.u32(s("gBattleSpritesDataPtr")) + BATTLE_BARS_AT))
        double, partner = self._double(), bus.u32(s("gBattleTypeFlags")) & (0x40 | 0x400000)
        out = []
        for b in range(4 if double else 2):
            if b == 2 and partner or b > 1 and self._absent(b):
                continue
            bar = BATTLE_BAR_INFO.read(bus.bytes(bars + BATTLE_BAR_INFO.size * b, BATTLE_BAR_INFO.size))
            box = SPRITE.read(bus.bytes(s("gSprites") + SPRITE.size * min(bar["healthboxSpriteId"], 64), SPRITE.size))
            # (the box's own sprite, in use, not invisible, its data[6] the battler: not one set up yet. Its number is
            # taken here, not in gHealthboxSpriteIds: French FireRed has that one elsewhere than the English table says)
            if not bar["maxValue"] or box["flags"] & 5 != 1 or box["data"][6] != b:
                continue
            mon = s("gBattleMons") + BATTLE_POKEMON.size * b
            hp, max_hp = (bus.u16(mon + BATTLE_POKEMON.offset(k)) for k in ("hp", "maxHP"))
            place = b // 2 if b & 1 else bus.u16(s("gBattlerPartyIndexes") + 2 * b)
            if max_hp:
                out.append(("enemy" if b & 1 else "player", place, self.bar_hp(hp, max_hp, bar)))
        return out

    def max_damage(self, k, i=0):
        """The never-caught guard's bound (server.unowned_guard): (the most HP move k (1-4) of the player's Pokémon on
        the field can take from the foe at place i of `enemies`, critical hit included; its HP; the move's name), or
        None when not known. damage.py does the formula."""
        import damage   # (it imports this module)
        got = damage.max_damage(self, k, (1, 3)[i] if self._double() and i < 2 else 1)
        if got is None:
            return None
        moves = self.s("gBattleMons") + BATTLE_POKEMON.offset("moves")
        return (*got, self.local(self.moves[self.bus.u16(moves + 2 * (k - 1))]))

    def battle_mon(self, battler):
        """gBattleMons[battler] (struct BattlePokemon) as a team card's fields."""
        bm = BATTLE_POKEMON.read(self.bus.bytes(self.s("gBattleMons") + BATTLE_POKEMON.size * battler,
                                                BATTLE_POKEMON.size))
        species_id = bm["species"]
        if not 0 < species_id < len(self.species):
            return None
        moves = []
        for k in range(4):
            mid = bm["moves"][k]
            if mid and mid < len(self.moves):
                mv = self.moves[mid]
                base = mv.get("pp", 0)
                moves.append({"name": self.local(mv), "type": (mv.get("type") or "?").upper(), "power": mv.get("base_power", 0),
                              "acc": round((mv.get("accuracy") or 0) * 100), "pp": bm["pp"][k],
                              "max_pp": base + ((bm["ppBonuses"] >> (2 * k)) & 3) * (base // 5)})
        t1, t2 = bm["type1"], bm["type2"]
        types = [TYPES[t] if t < len(TYPES) else "?" for t in ((t1,) if t1 == t2 else (t1, t2))]
        ab, item = bm["ability"], bm["item"]
        personality = bm["personality"]
        return {"uid": f"foe{battler}:{personality:08x}:{species_id}",
                "species": self.local(self.species[species_id]), "nick": decode(bm["nickname"]), "level": bm["level"],
                "dex": self.species[species_id].get("national_dex_number") or 0,
                "ability": self.local(self.ability_ids[ab]) if 0 < ab < len(self.ability_ids) else "",
                "hp": bm["hp"], "max_hp": bm["maxHP"], "status": status_text(bm["status1"]),
                "types": types, "moves": moves,
                "stats": {"ATK": bm["attack"], "DEF": bm["defense"], "SPD": bm["speed"], "SPC": bm["spAttack"],
                          "SPD_DEF": bm["spDefense"]},
                "nature": self.local(self.natures[personality % 25]),
                "nature_effect": NATURE_EFFECT.get(personality % 25, ""),
                "item": self.local(self.items[item]) if 0 < item < len(self.items) else "",
                "gender": gender3(self.species[species_id], personality),
                "shiny": shiny.from_ids(bm["otId"], personality)}   # (a wild one carries the player's ids)

    def menu(self):
        """Which input menu waits for the player, if any."""
        ctl = self.battle_controller() if self.in_battle() else ""
        if "INPUTCHOOSEACTION" in ctl:  # not HandleChooseActionAfterDma3: input not read yet
            return "battle_action"
        if "INPUTCHOOSEMOVE" in ctl or "SELECTORFORGETMOVE" in ctl:
            return "battle_move"
        if ctl and self.battle_yes_no():
            return self.battle_yes_no()
        # Wally's catch tutorial (R/S/E, BATTLE_TYPE_WALLY_TUTORIAL 0x200): the game plays it, its bag and USE box too
        if ctl and self.lay.get("badge1") != 0x820 and self.bus.u32(self.s("gBattleTypeFlags")) & 0x200:
            return ""
        if not ctl and (box := self.storage_screen()):   # (the PC's box screen: its mode, box, cursor, menus)
            return box
        if not ctl and self.map_screen():   # (a region map: the Fly map, the PokéNav's, a wall map, the Town Map)
            return self.map_screen()["menu"]
        if not ctl and self.dex_screen():   # (the Pokédex: its list, an entry's pages, the search screen)
            return self.dex_screen()["menu"]
        if not ctl and self.frlg_dex_screen():   # (FRLG's Pokédex: contents, lists, habitats, a Pokémon's page)
            return self.frlg_dex_screen()["menu"]
        if not ctl and self.pokenav_menu():   # (Emerald's PokéNav: its menus, the Match Call list)
            return self.pokenav_menu()
        if self.lay.get("static") and "SUB_809E260" in self.active_tasks() and self.rs_forget_move():
            return self.rs_forget_move()
        if self.lay.get("static"):   # (their own screens: the bag, the party, their popups and boxes)
            rs = self.rs_bag() or self.rs_party()
            if rs:
                return rs
        else:   # (Emerald / FRLG's own bag and party screens)
            ef = self.e_bag() or self.frlg_case() or self.e_party() or self.pyramid_bag()
            if ef:
                return ef
        # on the field a menu exists while its input task runs (sMenu keeps stale window ids around);
        # sMenu then gives the cursor. Other screens (clock...) have their own tasks: sMenu alone there.
        tasks = " ".join(self.active_tasks())
        if not tasks and self.mail_read():   # (a mail's read screen: no task runs there)
            return self.mail_read()
        if "STARTERCHOOSE" in tasks:
            return self._starter_menu()
        mc = self.menu_cursor()
        cursor = f" (cursor {mc[0] + 1}/{mc[1]})" if mc else ""
        pc = None if self.in_battle() else self.player_pc_menu(mc)
        if pc:
            return pc
        shop = None if self.in_battle() else self.mart_menu(mc)
        if shop is not None:   # ("": a Mart's message, no menu)
            return shop
        # Ruby / Sapphire: a yes / no box outside the scripts (clock, save: the start menu's task still runs)
        if self.lay.get("static") and mc and mc[1] == 2 and self.rs_question():
            names = self.rs_yes_no()
            if names:
                return f"yes_no (cursor {mc[0] + 1}/2 = {names[mc[0]]} ; {' / '.join(names)})"
            return "yes_no" + cursor
        for key, label in (("YESNO", "yes_no"), ("MULTICHOICE", "multichoice"), ("STARTMENU", "start_menu"),
                           ("BAGMENU", "bag"), ("CHOOSEMON", "party"), ("NAMINGSCREEN", "naming"),
                           ("POKESTORAGE", "pc_box"), ("PCMAINMENU", "pc"), ("POKEMONSTORAGESYSTEM", "pc"),
                           ("ITEMPC", "pc_items")):
            if key in tasks:
                return self._task_menu(label, mc, cursor)
        battle_cbs = {self.s(n) & ~1 for n in ("BattleMainCB2", "CB2_INITBATTLE", "CB2_HANDLESTARTBATTLE")}
        # (a screen's own full-screen window under a stale sMenu, the trainer card's 28 x 18 window 1, is no menu box)
        big = bool(mc) and not self.lay.get("static") and self.bus.u8(
            self.s("gWindows") + WINDOW.size * self.bus.u8(self.s("sMenu") + MENU.offset("windowId"))
            + WINDOW.offset("width")) >= 28
        if (mc and not big and self.callback2() not in battle_cbs | {self.s("CB2_OVERWORLD") & ~1}
                and not self.screen_black()):
            names = (self.rs_labels(mc[1]) if self.lay.get("static")
                     else self.intro_labels(mc[1]) if self.lay.get("badge1") == 0x820 else [])
            if names:
                return f"choice (cursor {mc[0] + 1}/{mc[1]} = {names[mc[0]]} ; {' / '.join(names)})"
            return "choice" + cursor
        # the party screen without a task the menus know (Ruby / Sapphire: opened by an item from the bag)
        if self.funcs.get(self.callback2(), "") in ("CB2_PARTYMENUMAIN", "CB2_UPDATEPARTYMENU") and not self.screen_black():
            return "party"
        return ""

    def _starter_menu(self):
        """menu's starter choice (a STARTERCHOOSE task runs): the ball under the hand, or the choice's yes / no."""
        # Emerald's bag of Poké Balls: task data[0] = ball under the hand (Treecko, Torchic, Mudkip)
        base = self.s("gTasks")
        for i in range(16):
            task = TASK.read(self.bus.bytes(base + TASK.size * i, TASK.size))
            # Ruby / Sapphire: Task_StarterChoose2 reads the input
            if task["isActive"] and self.funcs.get(task["func"] & ~1, "") in (
                    "TASK_STARTERCHOOSEINPUT", "TASK_HANDLESTARTERCHOOSEINPUT", "TASK_STARTERCHOOSE2"):
                pick = task["data"][0] & 0xFF   # (data[0]'s low byte)
                names = [self.local(self.species[s]) for s in (277, 280, 283)]
                if pick < 3:
                    return f"starter (cursor {pick + 1}/3 = {names[pick]} ; ordre {', '.join(names)})"
        # the choice's confirmation ("Do you choose this POKéMON?"): a yes / no box over the bag
        mc = self.menu_cursor()
        if mc and mc[1] == 2 and self.yes_no_labels() and not self.screen_black():
            names = self.yes_no_labels()
            return f"yes_no (cursor {mc[0] + 1}/2 = {names[mc[0]]} ; {' / '.join(names)})"
        return "starter"

    def _task_menu(self, label, mc, cursor):
        """menu's answer for the field menu whose task runs (`label`), its cursor and labels when known."""
        if label == "pc" and mc and self.storage_menu_labels(mc[1]):
            names = self.storage_menu_labels(mc[1])
            return f"pc (cursor {mc[0] + 1}/{mc[1]} = {names[mc[0]]} ; {' / '.join(names)})"
        # Ruby / Sapphire: the bag, party... screens have their own cursors (gMenu is the last small menu's)
        if self.lay.get("static") and label not in ("yes_no", "multichoice", "start_menu"):
            return label
        if label == "yes_no" and mc and mc[1] == 2 and self.yes_no_labels():
            names = self.yes_no_labels()
            return f"yes_no (cursor {mc[0] + 1}/2 = {names[mc[0]]} ; {' / '.join(names)})"
        if label == "multichoice" and mc:
            # (first: Ruby's multichoice task data[7] is no list number, it read a 3-entry list of towns)
            family = "ruby" if self.lay.get("static") else "firered" if self.lay.get("badge1") == 0x820 else "emerald"
            pc = self.script_special() == self.PC_SPECIAL[family]
            names = self.pc_labels(mc[1]) if pc else self.multichoice_labels(mc[1])
            if names:
                return f"multichoice (cursor {mc[0] + 1}/{mc[1]} = {names[mc[0]]} ; {' / '.join(names)})"
        if label == "start_menu" and mc and mc[1] == 2 and self.yes_no_labels():
            # the save question's yes / no runs in the start menu's task: sMenu is that box's
            names = self.yes_no_labels()
            return f"yes_no (cursor {mc[0] + 1}/2 = {names[mc[0]]} ; {' / '.join(names)})"
        if label == "start_menu":   # (its own cursor: sStartMenuCursorPos)
            names = self.start_menu_labels()
            try:
                pos = self.bus.u8(self.s("sStartMenuCursorPos"))
            except KeyError:
                pos = 99
            if names and pos < len(names):
                return f"start_menu (cursor {pos + 1}/{len(names)} = {names[pos]} ; {' / '.join(names)})"
        return label + cursor

    # summary ---------------------------------------------------------------------------------
    def item_ids(self):
        """Item name (as the bag gives it) -> the game's item number (the bag's icons are told by number)."""
        if not hasattr(self, "_item_ids"):
            self._item_ids = {}
            for i, entry in enumerate(self.items):
                if i:
                    self._item_ids.setdefault(self.local(entry), i)
        return self._item_ids

    def pockets(self):
        """The bag by pocket (SaveBlock1 order): items, key items, balls, TMs/HMs, berries."""
        if not self.ready():
            return []
        sb1, lay = self.sb1(), self.lay
        key = self.bus.u32(self.sb2() + lay["key"]) if lay["key"] is not None else 0
        out = []
        for (off, slots), pocket in zip(lay["pockets"], ("items", "key", "balls", "tm", "berries")):
            raw = self.bus.bytes(sb1 + off, ITEM_SLOT.size * slots)
            items = []
            for slot in ITEM_SLOT.read_array(raw, slots):
                item, qty = slot["itemId"], slot["quantity"] ^ (key & 0xFFFF)
                if item and item < len(self.items):
                    items.append((self.local(self.items[item]), qty))
            out.append((pocket, items))
        return out

    def owned(self, dex):
        """The Pokédex says this species (its national number) was caught (None: not known now)."""
        if not 0 < dex <= 386 or not self.ready():
            return None
        return bool(self.bus.u8(self.sb2() + SAVE_BLOCK2_HEAD.offset("owned") + (dex - 1) // 8) >> ((dex - 1) % 8) & 1)

    def pokedex(self):
        """The window's Pokédex tab: {"owned", "seen": the flags as bytes (bit (national number - 1)), "national": the
        game's Pokédex shows the national list}; None before a game is loaded. SaveBlock2's pokedex: owned, seen (52
        bytes each), nationalMagic (0xDA R/S/E, 0xB9 FR/LG once the National Pokédex is given), mode (R/S/E: the list
        it was last left on, 1 = national; FR/LG has no such choice)."""
        if not self.ready():
            return None
        sb2 = SAVE_BLOCK2_HEAD.read(self.bus.bytes(self.sb2(), SAVE_BLOCK2_HEAD.size))
        frlg = games.GAMES[self.name]["game3"] == "frlg"
        national = sb2["nationalMagic"] == (0xB9 if frlg else 0xDA)
        return {"owned": sb2["owned"], "seen": sb2["seen"], "national": national and (frlg or sb2["pokedexMode"] == 1)}

    # --- the roaming legendary ------------------------------------------------------------------------------------
    # pokeemerald / pokefirered / pokeruby src/roamer.c: one struct Roamer in SaveBlock1 (ram3_layouts.ROAMER; Latios or
    # Latias in R/S/E, Raikou, Entei or Suicune in FR/LG) and its place, sRoamerLocation (EWRAM, not saved: map group,
    # number; the same address in the English and French ROMs, GetRoamerLocation's literal pool). It moves at each map
    # change of the player (RoamerMove / RoamerMoveToOtherLocationSet, also when a saved game is continued). It is
    # created with its full HP; HP and status are kept after each battle (UpdateRoamerHPStatus); caught or knocked out:
    # active cleared (SetRoamerInactive).
    def roamers(self):
        """The roaming legendary still loose, as Gen 2's roamers() ([] before it is let loose, once caught or knocked
        out): {"species", "dex", "level", "map", "map_id", "hp", "max_hp", "status", "status_kept", "shiny"}."""
        if not self.ready():
            return []
        raw = self.bus.bytes(self.sb1() + self.lay["roamer"], ROAMER.size)
        loc = tuple(self.bus.bytes(self.s("sRoamerLocation"), 2))
        head = SAVE_BLOCK2_HEAD.read(self.bus.bytes(self.sb2(), SAVE_BLOCK2_HEAD.size))
        r = self.roamer(raw, loc, int.from_bytes(head["playerTrainerId"], "little"))
        return [r] if r else []

    def roamer(self, raw, loc, ot_id):
        """A struct Roamer's bytes at the map `loc` (group, number), the player's ids `ot_id` (the wild Pokémon takes
        them: shiny test); None when it is not active."""
        import boxmon
        ro = ROAMER.read(raw)
        sid = ro["species"]
        if not ro["active"] or not 0 < sid < len(self.species):
            return None
        sp = self.species[sid]
        bs = sp.get("base_stats") or {}
        keys = ("hp", "attack", "defence", "speed", "special_attack", "special_defence")
        if not all(k in bs for k in keys):
            return None
        ivs = [ro["ivs"] >> 5 * i & 31 for i in range(6)]
        max_hp = boxmon.stats3([bs[k] for k in keys], ivs, (0,) * 6, ro["level"], ro["personality"] % 25)[0]
        return {"species": self.local(sp), "dex": sp.get("national_dex_number") or 0, "level": ro["level"],
                "map": self.map_name_at(loc), "map_id": f"{loc[0]}:{loc[1]}", "hp": ro["hp"], "max_hp": max_hp,
                "status": status_text(ro["status"]), "status_kept": True,
                "shiny": shiny.from_ids(ot_id, ro["personality"])}

    def repel_steps(self):
        """The steps the Repel in use still has (0: none), None before a game is loaded. VAR_REPEL_STEP_COUNT: one less
        a step (UpdateRepelCounter), the message at 0 (another Repel is refused until then)."""
        if not self.ready():
            return None
        fam = games.GAMES[self.name]["game3"]
        n = self.bus.u16(self.sb1() + GFX_VAR_AT[fam] + 2 * (REPEL_VAR[fam] - 0x4000))
        return n if n <= 250 else None

    def read_state(self):
        if not self.ready():
            return {"game": self.name, "gen": 3, "map": "(écran titre / intro)", "map_id": "-", "x": 0, "y": 0,
                    "facing": "?", "player": "", "rival": "", "money": 0, "badges": [], "dex_owned": 0,
                    "party": [], "bag": [], "battle": 0, "screen": self.screen_lines(), "grid": None,
                    "menu": self.menu()}
        sb1, sb2 = self.sb1(), self.sb2()
        lay = self.lay
        key = self.bus.u32(sb2 + lay["key"]) if lay["key"] is not None else 0
        flags = self.bus.bytes(sb1 + lay["flags"], 0x12C)
        badges = []
        for i, n in enumerate(lay["badges"]):
            f = lay["badge1"] + i
            if flags[f >> 3] >> (f & 7) & 1:
                badges.append(n)
        bag = [it for _, items in self.pockets() for it in items]
        # FLAG_SYS_GAME_CLEAR (Hall of Fame entered): Emerald 0x864, Ruby/Sapphire 0x804 (3 before the first badge),
        # FireRed/LeafGreen 0x82C (12 after it)
        clear = lay["badge1"] + (0xC if lay["badge1"] == 0x820 else -3)
        (group, num), x, y = self.position()
        facing = FACING.get(self.bus.u8(self.player_object() + OBJECT_EVENT.offset("direction")) & 0xF, "?")
        battle = self.in_battle()
        head = SAVE_BLOCK2_HEAD.read(self.bus.bytes(sb2, SAVE_BLOCK2_HEAD.size))
        st = {
            "game": self.name, "gen": 3, "map": self.map_name(), "map_id": f"{group}:{num}", "x": x, "y": y,
            "facing": facing, "player": decode(head["playerName"]), "rival": "",
            "money": self.bus.u32(sb1 + lay["money"]) ^ key, "badges": badges,
            "playtime": [head["playTimeHours"], head["playTimeMinutes"], head["playTimeSeconds"]],
            "dex_owned": sum(bin(b).count("1") for b in head["owned"]),
            "party": self.party(), "bag": bag, "battle": battle, "menu": self.menu(),
            "league": flags[clear >> 3] >> (clear & 7) & 1, "roamers": self.roamers(),
        }
        if repel := self.repel_steps():
            st["repel"] = repel
        if battle:
            foes = self.enemies()
            if foes:
                st["enemy"], st["enemies"] = foes[0], foes
            mark_active(st["party"], self.active_slots())
            mark_hp_shown(st, self.hp_bars())
            if battle == 2:   # (a trainer's whole party, one ball each: two trainers' in a multi battle)
                st["foe_party"] = self.foe_party()
        if not battle:
            self._field_notes(st, x, y, facing)
        st["screen"] = self.screen_lines()
        st["grid"] = None if battle else self.walk_grid()
        return st

    def _field_notes(self, st, x, y, facing):
        """read_state on the field: how the player moves (under water, surfing, on a bike) added to st["map"]."""
        flags, yes = self.avatar_flags(), self.yes_label()
        if flags & 0x10:
            # (B on a tile the game lets one surface from asks; A does nothing there)
            st["map"] += f" (sous l'eau, Plongée ; pour remonter : press \"b\", puis {yes})"
        elif flags & 8:
            self._water_notes(st, x, y, facing, yes)
        elif flags & 6:
            st["map"] += " (à vélo" + (", Vélo Cross" if flags & 4 else "") + ")"
        if not flags & 0x18 and (note := self.surf_note(x, y, facing)):
            st["map"] += f" ({note})"

    def _water_notes(self, st, x, y, facing, yes):
        """_field_notes while surfing: the deep water to dive into, the waterfall to climb."""
        st["map"] += " (sur l'eau, Surf)"
        # deep water (Emerald, Ruby / Sapphire: 0x11 interior, 0x12, 0x14 Sootopolis): A asks to dive
        if self.lay["badge1"] != 0x820 and self.behaviour_at(x, y) in (0x11, 0x12, 0x14):
            st["map"] = st["map"][:-1] + f" ; eau profonde : press \"a\" pour Plongée, puis {yes})"
        # a waterfall just north (the game asks only facing north; Hoenn: 8th badge, Kanto: 7th). Facing
        # north already, "up" pushes into the current and turns the player south: no "up" then
        elif self.behaviour_at(x, y - 1) == 0x13 and self.behaviour_at(x, y) != 0x13:
            turn = "" if facing == "up" else "tourne-toi vers le haut (press \"up\"), "
            st["map"] = st["map"][:-1] + f" ; cascade au nord : {turn}press \"a\" pour Cascade, puis {yes})"

    def screen_lines(self):
        own = None if self.in_battle() else self.map_screen()
        if own:   # (a region map: the places one can fly to; the field's windows are stale there)
            return own["lines"] or None
        own = None if self.in_battle() else self.dex_screen()
        if own:   # (the Pokédex: the rows around the cursor, an entry's text; the field's windows are stale there)
            return own["lines"] or None
        own = None if self.in_battle() else self.frlg_dex_screen()
        if own:   # (FRLG's Pokédex: a list's rows around the cursor, a Pokémon's text)
            return own["lines"] or None
        mail = self.mail_screen()
        if mail is not None:   # (the mail read screen: its words and its writer; the field's windows are stale there)
            writer = decode(self.bus.bytes(mail + MAIL.offset("playerName"), 8))
            return ["  " + (self.mail_message(mail) or "(vide)"), "  " + (writer or "?")]
        lines = []
        for window, active, text in self.texts():
            for ln in text.split("\n"):
                if ln.strip():
                    lines.append(("» " if active else "  ") + ln.strip())
        return lines or None

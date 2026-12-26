"""The game readers' common contract: GameReader, the base class of every generation's reader, and the few helpers
that were the same code in several of them (the experience curves, the Kanto badges).

    GameReader
    |- ram_base.Reader          Gen1Reader (ram_gen1), Gen2Reader (ram_gen2)            Game Boy / Color, PyBoy
    |- ram3.Gen3Reader          (mixins ram3_*.py)                                        GBA, read in memory
    '- ds_common.BlindReader    the games played from the picture, and the DS / GBA readers built on it:
       |- ds_common.MainSeriesDS   Gen4Reader (ram4 + ram4_*), Gen5Reader (ram5)
       '- ram_pmd.SkyReader        (pmd_sky), RedReader (pmd_red*, on top of SkyReader)   Mystery Dungeon

What a reader provides:
- required (every reader answers them; GameReader's own raise NotImplementedError): REQUIRED.
- optional capabilities: CAPABILITIES (methods) and ATTRIBUTES (values). A game that cannot read one has no
  attribute of that name AT ALL: the engine tells them apart with hasattr / getattr(r, name, default), so GameReader
  defines none of these names (a default here would make hasattr true for every reader). Each one's entry gives what
  "not available in this game" means, the value the callers use today when the attribute is missing (NotAvailable:
  the caller does something else entirely). `supports(name)` says whether a reader really implements one,
  `capability(name)` gives it or its stand-in.
- a few readers' methods are placeholders (decorated @not_available: Reader.walk_grid, BlindReader.menu...):
  hasattr is true but they only answer the default; supports() is false for them.
"""
import inspect
import types


class NotAvailable(AttributeError):
    """What this game's reader cannot read (an AttributeError: the same as the missing attribute it stands for)."""


def not_available(fn):
    """Marks a placeholder method: it exists (hasattr is true) but only answers "not read here"."""
    fn.__not_available__ = True
    return fn


_MISSING = object()


class _either:
    """A method bound to the instance when called on one, to the class when called on the class."""

    def __init__(self, fn):
        self.fn = fn
        self.__doc__ = fn.__doc__

    def __get__(self, obj, cls=None):
        return types.MethodType(self.fn, cls if obj is None else obj)


class GameReader:
    """The base of every reader. Subclasses set `gen` and implement REQUIRED; the optional capabilities are only
    defined by the readers that have them (see the module's doc)."""
    gen = 0

    # name -> what it returns
    REQUIRED = {
        "read_state": "the state as `state` / peek show it: a dict (map, x, y, party, bag, battle, screen...)",
        "position": "(map key, x, y): changes whenever the player moves or changes map",
        "in_battle": "0 none, 1 wild, 2 trainer",
    }
    # name -> (the value when this game does not have it, or NotAvailable; what it is)
    CAPABILITIES = {
        "ready": (False, "True once a game is loaded (not the title screen)"),
        "fast_text": (None, "sets the text speed to fast: None before a game, '' when it was, else what it was"),
        "options": (None, "the game's options menu (the window's Réglages tab)"),
        "full_map": (None, "the whole map the player is on (the window's minimap)"),
        "walk_grid": (None, "the walkable tiles around the player"),
        "player_icon": (None, "the PNG of the player's head on the minimap"),
        "map_objects": ([], "the people and things on the map"),
        "map_id": (NotAvailable, "the map's number"),
        "seamless": (False, "two maps joined without a warp (the DS's outdoor matrices)"),
        "signpost": (None, "a sign's box on screen (Gen 5)"),
        "cgear_box": (None, "the C-Gear's box (Gen 5)"),
        "moving": (False, "the player is between two tiles"),
        "surfing": (False, "the player is on the water"),
        "fr_map": (NotAvailable, "FireRed / LeafGreen's map names by section"),
        "screen_lines": (None, "the text on screen, read in memory"),
        "menu": ("", "the menu open now"),
        "menu_lines": ([], "the lines of the menus on screen (Mystery Dungeon)"),
        "look_texts": (None, "looks at what the game said since the last look"),
        "repel_steps": (None, "the steps the Repel in use still has (0: none; None: not known now)"),
        "owned": (NotAvailable, "whether the Pokédex has this species caught"),
        "pokedex": (None, "the Pokédex's seen / caught lists"),
        "boxes": (None, "the PC's boxes"),
        "storage_cursor": (None, "the PC's storage screen and its cursor (Gen 1-3)"),
        "storage_screen": (None, "the PC's storage screen (Gen 4 / 5)"),
        "item_ids": ({}, "item name -> the game's item number"),
        "item_descs": ({}, "item name -> its description"),
        "item_slug": (NotAvailable, "an item's icon name (Mystery Dungeon)"),
        "pockets": (NotAvailable, "the bag's pockets (else one pocket of everything)"),
        "tm_label": (NotAvailable, "a TM's label with its move"),
        "hp_bars": ([], "the HP the battle's bars show at this frame: [(side, place, HP)] (see mark_hp_shown)"),
        "max_damage": (None, "the most HP a move can take from the wild foe (the never-caught guard)"),
        "event_state": (None, "an event's state: True unlocked, False not, None not read"),
        "event_unlock": (NotAvailable, "unlocks an event (`event` command)"),
        "battle_menu": (NotAvailable, "Gen 5's own battle menu screen"),
        "battle_turn": ((None, ""), "whose turn and what it waits for (Gen 4)"),
        "learning_move": (None, "the move a Pokémon wants to learn"),
        "forget_screen": (None, "the forget-a-move screen"),
        "switch_ask": (NotAvailable, "Gen 5's switch question"),
        "two_buttons": (NotAvailable, "Gen 5's two-button question"),
        "target_panels": (NotAvailable, "a double battle's target panels (Gen 4)"),
        "team_screen": (None, "the team screen in a battle"),
        "box_open": (NotAvailable, "Gen 5's text balloon up"),
        "travel_map": (None, "Mystery Dungeon's travel map"),
        "player_held": (None, "the leader cannot move (Mystery Dungeon)"),
        "place": (NotAvailable, "the place the player is in (DS: its name; Mystery Dungeon: outside the dungeons)"),
        "place_block": (NotAvailable, "the ground's blocks (Mystery Dungeon Red)"),
        "kb_work": (NotAvailable, "the keyboard's state (Mystery Dungeon Sky)"),
        "language": (NotAvailable, "learns the ROM's language (Mystery Dungeon)"),
    }
    # values: name -> (the value when this game does not have it; what it is)
    ATTRIBUTES = {
        "jp": (False, "a Japanese ROM"),
        "family": ("", "the game family: 'pt', 'dp', 'hgss', 'bw', 'b2w2'"),
        "names": (None, "the ROM's own name tables (species, moves, items, places)"),
        "double": (False, "a double battle now"),
        "fighters": ({}, "the Pokémon on the field"),
        "levels": (None, "the flat tiles' heights (Gen 5)"),
        "entries": (None, "doors walked into from one side (Gen 5)"),
        "menu_note": ("", "what the menu open now is (Gen 4 / 5)"),
        "UI": (None, "the battle screen's buttons (Gen 5)"),
        "TEXT_ROWS": (None, "the text box's rows on the bottom screen"),
        "TEXT_GRACE": (0, "frames the balloon closes for between two texts (Gen 5)"),
        "FLASH": (False, "the top screen flashes (Gen 5)"),
        "GROUND_LEAD": (0, "Mystery Dungeon's ground leader"),
        "POCKET_KEYS": ({}, "the bag pockets' names"),
        "desc_tongue": (None, "the language of the item descriptions"),
    }

    @_either
    def supports(self, name):
        """Whether this reader (or reader class) really has `name`: defined, on the class or the instance, and not a
        placeholder (@not_available). Looked up without running anything (no property is called)."""
        got = inspect.getattr_static(self, name, _MISSING)
        if got is _MISSING:
            return False
        fn = getattr(got, "__func__", got)
        return not getattr(fn, "__not_available__", False)

    def capability(self, name):
        """The reader's `name` when it supports it, else its stand-in: a method answering the default (raising
        NotAvailable when there is none), or an attribute's default value."""
        if self.supports(name):
            return getattr(self, name)
        if name in GameReader.ATTRIBUTES:
            return GameReader.ATTRIBUTES[name][0]
        default = GameReader.CAPABILITIES[name][0] if name in GameReader.CAPABILITIES else NotAvailable

        def missing(*args, **kw):
            if default is NotAvailable:
                raise NotAvailable(f"{type(self).__name__} has no {name}")
            return default
        return missing

    # required --------------------------------------------------------------------------------------------------
    def read_state(self):
        raise NotImplementedError

    def position(self):
        """(map key, x, y): changes whenever the player moves or changes map."""
        raise NotImplementedError

    def in_battle(self):
        raise NotImplementedError


# --- shared helpers ---------------------------------------------------------------------------------------------
# A battle's HP bars from Gen 3 on (pokeemerald CalcNewBarValue, pokeplatinum's HealthBox gauge, the same in Gen 5): the
# box holds the HP the bar left from, what the hit takes (negative: healed) and the value drawn now, which goes 1 HP a
# step; under 48 HP at full health (the bar's pixels) it is a 24.8 fixed-point number, going 1 pixel a step.
GAUGE_PIXELS = 48


def gauge_hp(value, max_hp):
    """The HP a moving bar draws, from its running value (what the box's number prints)."""
    return min(max(value >> 8 if max_hp < GAUGE_PIXELS else value, 0), max_hp)


def mark_hp_shown(st, bars):
    """`hp_shown` on read_state's Pokémon from a reader's hp_bars(): [(side, place, HP shown)], side "player" (place:
    the card's `slot`) or "enemy" (place: its index in `enemies`)."""
    mons = {("player", m.get("slot")): m for m in st.get("party") or []}
    mons.update({("enemy", k): m for k, m in enumerate(st.get("enemies") or [])})
    for side, place, hp in bars:
        if (side, place) in mons:
            mons[side, place]["hp_shown"] = hp


KANTO_BADGES = ["Boulder", "Cascade", "Thunder", "Rainbow", "Soul", "Marsh", "Volcano", "Earth"]


def _erratic(n):
    if n <= 50:
        return n ** 3 * (100 - n) // 50
    if n <= 68:
        return n ** 3 * (150 - n) // 100
    if n <= 98:
        return n ** 3 * ((1911 - 10 * n) // 3) // 500
    return n ** 3 * (160 - n) // 100


def _fluctuating(n):
    if n <= 15:
        return n ** 3 * ((n + 1) // 3 + 24) // 50
    if n <= 36:
        return n ** 3 * (n + 14) // 50
    return n ** 3 * (n // 2 + 32) // 50


# the experience a Pokémon has at level n, by growth curve (the games' formulas; Gen 2's "slightly" ones are its own)
EXP_CURVES = {
    "medium_fast": lambda n: n ** 3,
    "erratic": _erratic,
    "fluctuating": _fluctuating,
    "medium_slow": lambda n: max(0, 6 * n ** 3 // 5 - 15 * n * n + 100 * n - 140),
    "fast": lambda n: 4 * n ** 3 // 5,
    "slow": lambda n: 5 * n ** 3 // 4,
    "slightly_fast": lambda n: 3 * n ** 3 // 4 + 10 * n * n - 30,
    "slightly_slow": lambda n: 3 * n ** 3 // 4 + 20 * n * n - 70,
}


def exp_curve(curve, n):
    """The experience at level n on a curve of EXP_CURVES (an unknown curve: medium fast)."""
    return EXP_CURVES.get(curve, EXP_CURVES["medium_fast"])(n)

"""The game's own options (the window's "Réglages" tab) for Gen 1 to 3: the words each game shows in its options menu,
the panel's French and English for them, and pictures of the window frames cut from the ROM.

The readers read the values (`options()` in ram.py / ram3.py) and call `build()` with them. What `build` gives is
`peek()`'s "options" block:
  {"rom_lang": "fr" | "en" | "jp", "menu": {"fr", "en"}, "items": [{"id", "game", "fr", "en",
   "choices": [{"game", "fr", "en"}], "value", "images"?}]}
"game" is the game's own word, as on its screen (the window's order quotes it so that the agent finds it there).
The words were read on each game's options screen (headless): Red / Blue, Yellow, Green (Japanese), Gold / Silver,
Crystal, Ruby / Sapphire, Emerald, FireRed / LeafGreen, French and English.

Frames (`frame_images`): data/icons/<game>/frames/<n>.png (n from 1), a box of 6x4 tiles drawn with the frame's tiles
as the game draws a text box, written once per game.
- Gen 2: `Frames`, 8 frames of 6 tiles 1bpp (┌ ─ ┐ │ └ ┘, LoadFrame), ink colour 3 on colour 0 (the text box's
  palette: black on white).
- Gen 3: a table of {tiles, palette} pointers (Emerald `sWindowFrames`, Ruby `sTextWindowFrameGraphics`, FireRed
  the user frames), found by content: 20 (10 in FireRed / LeafGreen) entries whose tile pointers step 0x120-0x160
  and palette pointers 0x20 (or 0x140 when tiles and palettes alternate, Ruby / Sapphire). 9 tiles 4bpp a frame
  (corners, edges, middle: DrawStdFrameWithCustomTileAndPalette), 16 colours, colour 0 transparent.
"""
import struct

import numpy as np
from PIL import Image

import games
import icons

# the panel's names of the options: id -> (French, English)
NAMES = {
    "text_speed": ("Vitesse du texte", "Text speed"),
    "battle_scene": ("Animations de combat", "Battle animations"),
    "battle_style": ("Style de combat", "Battle style"),
    "sound": ("Son", "Sound"),
    "print": ("Impression (Game Boy Printer)", "Printing (Game Boy Printer)"),
    "menu_account": ("Description du menu", "Menu account"),
    "button_mode": ("Mode des boutons", "Button mode"),
    "frame": ("Cadre des fenêtres", "Window frame"),
}
# the panel's words of the choices, in the game's order
FMS = [("Rapide", "Fast"), ("Moyenne", "Medium"), ("Lente", "Slow")]
SMF = FMS[::-1]
ONOFF = [("Oui", "On"), ("Non", "Off")]
STYLE = [("Choix", "Shift"), ("Défini", "Set")]
STEREO = [("Mono", "Mono"), ("Stéréo", "Stereo")]
EARPHONES = [("Mono", "Mono"), ("Casque 1", "Earphone 1"), ("Casque 2", "Earphone 2"), ("Casque 3", "Earphone 3")]
PRINT = [("Clair max", "Lightest"), ("Plus clair", "Lighter"), ("Normal", "Normal"), ("Plus sombre", "Darker"),
         ("Sombre max", "Darkest")]
BUTTONS = [("Normal", "Normal"), ("LR", "LR"), ("L=A", "L=A")]
BUTTONS_HELP = [("Aide", "Help"), ("LR", "LR"), ("L=A", "L=A")]


def types(n):
    return [(f"Type {k}", f"Type {k}") for k in range(1, n + 1)]


# each game's options menu: (its entry in the START menu, [(id, its label, its choices, the panel's choices)])
_RB_EN = ("OPTION", [("text_speed", "TEXT SPEED", ["FAST", "MEDIUM", "SLOW"], FMS),
                     ("battle_scene", "BATTLE ANIMATION", ["ON", "OFF"], ONOFF),
                     ("battle_style", "BATTLE STYLE", ["SHIFT", "SET"], STYLE)])
_RB_FR = ("OPTION", [("text_speed", "VIT. TEXTE", ["3", "2", "1"], FMS),
                     ("battle_scene", "ANIMATION COMBAT", ["OUI", "NON"], ONOFF),
                     ("battle_style", "STYLE COMBAT", ["CHOIX", "DEFINI"], STYLE)])
_GREEN = ("せってい", [("text_speed", "はなしの はやさ", ["はやい", "ふつう", "おそい"], FMS),
                   ("battle_scene", "せんとう アニメーション", ["じっくり みる", "とばして みる"], ONOFF),
                   ("battle_style", "しあいの ルール", ["いれかえタイプ", "かちぬきタイプ"], STYLE)])
_Y_EN = ("OPTION", [("text_speed", "TEXT SPEED", ["FAST", "MID", "SLOW"], FMS),
                    ("battle_scene", "ANIMATION", ["ON", "OFF"], ONOFF),
                    ("battle_style", "BATTLESTYLE", ["SHIFT", "SET"], STYLE),
                    ("sound", "SOUND", ["MONO", "EARPHONE1", "EARPHONE2", "EARPHONE3"], EARPHONES),
                    ("print", "PRINT", ["LIGHTEST", "LIGHTER", "NORMAL", "DARKER", "DARKEST"], PRINT)])
_Y_FR = ("OPTION", [("text_speed", "VITESSE TEXTE", ["RAPIDE", "MOYENNE", "LENTE"], FMS),
                    ("battle_scene", "ANIMATION COMBAT", ["OUI", "NON"], ONOFF),
                    ("battle_style", "STYLE COMBAT", ["CHOIX", "DEFINI"], STYLE),
                    ("sound", "SON", ["MONO", "CASQUE 1", "CASQUE 2", "CASQUE 3"], EARPHONES),
                    ("print", "IMPRIMER", ["CLAIR MAX", "PLUS CLAIR", "NORMAL", "PLUS SOMBRE", "SOMBRE MAX"], PRINT)])
_GSC_EN = ("OPTION", [("text_speed", "TEXT SPEED", ["FAST", "MID", "SLOW"], FMS),
                      ("battle_scene", "BATTLE SCENE", ["ON", "OFF"], ONOFF),
                      ("battle_style", "BATTLE STYLE", ["SHIFT", "SET"], STYLE),
                      ("sound", "SOUND", ["MONO", "STEREO"], STEREO),
                      ("print", "PRINT", ["LIGHTEST", "LIGHTER", "NORMAL", "DARKER", "DARKEST"], PRINT),
                      ("menu_account", "MENU ACCOUNT", ["ON", "OFF"], ONOFF),
                      ("frame", "FRAME", [f"TYPE {k}" for k in range(1, 9)], types(8))])


def _gsc_fr(speed_label):
    return ("OPTIONS", [("text_speed", speed_label, ["3", "2", "1"], FMS),
                        ("battle_scene", "ANIMATION COMBAT", ["OUI", "NON"], ONOFF),
                        ("battle_style", "STYLE COMBAT", ["CHOIX", "DEFINI"], STYLE),
                        ("sound", "SON", ["MONO", "STEREO"], STEREO),
                        ("print", "IMPRIMER", ["CLAIR+", "CLAIR", "NORMAL", "SOMBRE", "SOMBRE+"], PRINT),
                        ("menu_account", "COMPTE MENU", ["OUI", "NON"], ONOFF),
                        ("frame", "FENETRE", [f"TYPE {k}" for k in range(1, 9)], types(8))])


def _gen3(lang, frames, help_mode):
    if lang == "F":
        return ("OPTIONS", [("text_speed", "VIT. TEXTE", ["1", "2", "3"], SMF),
                            ("battle_scene", "ANIMAT. COMBAT", ["OUI", "NON"], ONOFF),
                            ("battle_style", "STYLE COMBAT", ["CHOIX", "DEFINI"], STYLE),
                            ("sound", "SON", ["MONO", "STEREO"], STEREO),
                            ("button_mode", "MODE BOUTONS", ["AIDE" if help_mode else "NORMAL", "LR", "L=A"],
                             BUTTONS_HELP if help_mode else BUTTONS),
                            ("frame", "FENETRE", [f"TYPE {k}" for k in range(1, frames + 1)], types(frames))])
    return ("OPTION", [("text_speed", "TEXT SPEED", ["SLOW", "MID", "FAST"], SMF),
                       ("battle_scene", "BATTLE SCENE", ["ON", "OFF"], ONOFF),
                       ("battle_style", "BATTLE STYLE", ["SHIFT", "SET"], STYLE),
                       ("sound", "SOUND", ["MONO", "STEREO"], STEREO),
                       ("button_mode", "BUTTON MODE", ["HELP" if help_mode else "NORMAL", "LR", "L=A"],
                        BUTTONS_HELP if help_mode else BUTTONS),
                       # (FireRed / LeafGreen write "TYPE 1", Ruby / Sapphire / Emerald "TYPE1")
                       ("frame", "FRAME", [f"TYPE {k}" if help_mode else f"TYPE{k}" for k in range(1, frames + 1)],
                        types(frames))])


def menu_of(name):
    """The options menu of a Gen 1-3 game: (START entry, items), from its family and its ROM's language."""
    g = games.GAMES[name]
    lang = g.get("lang") or g.get("language") or "E"
    gen = g["gen"]
    if gen == 1:
        if lang == "J":
            return _GREEN
        yellow = games.symbols(name).get("wPrinterSettings") is not None
        return (_Y_FR if lang == "F" else _Y_EN) if yellow else (_RB_FR if lang == "F" else _RB_EN)
    if gen == 2:
        if lang != "F":
            return _GSC_EN
        # (the French Crystal writes it without the space)
        return _gsc_fr("VIT.TEXTE" if str(g.get("header") or "").startswith("PM_CRYSTAL") else "VIT. TEXTE")
    frlg = g.get("game3") == "frlg"
    return _gen3(lang, 10 if frlg else 20, frlg)


def build(name, values, images=None):
    """The "options" block: `values` = {id: index in the game's choices}; options missing from `values` are left
    out; `images` = {id: [picture path per choice]}."""
    g = games.GAMES[name]
    lang = g.get("lang") or g.get("language") or "E"
    entry, rows = menu_of(name)
    items = []
    for oid, label, words, panel in rows:
        if oid not in values or values[oid] is None:
            continue
        v = max(0, min(int(values[oid]), len(words) - 1))
        it = {"id": oid, "game": label, "fr": NAMES[oid][0], "en": NAMES[oid][1],
              "choices": [{"game": w, "fr": p[0], "en": p[1]} for w, p in zip(words, panel)], "value": v}
        pics = (images or {}).get(oid)
        if pics and len(pics) == len(words):
            it["images"] = pics
        items.append(it)
    return {"rom_lang": {"F": "fr", "J": "jp"}.get(lang, "en"),
            "menu": {"fr": f"START puis {entry}", "en": f"START then {entry}"}, "items": items}


def text_speed(v):
    """Gen 1 / 2 text delay (frames per letter: 1 fast, 3 medium, 5 slow) -> index in FMS (the nearest)."""
    v &= 0x0F
    return 0 if v <= 2 else 1 if v <= 4 else 2


def printer(v):
    """Game Boy Printer brightness byte (0x00, 0x20, 0x40, 0x60, 0x7F) -> index in PRINT (the nearest)."""
    return min(range(5), key=lambda k: abs((0x00, 0x20, 0x40, 0x60, 0x7F)[k] - v))


# --- window frame pictures ----------------------------------------------------------------------------------------
BOX_W, BOX_H = 6, 4   # tiles


def _box(tile, keys):
    """A BOX_W x BOX_H tile box: keys[row][col] (3x3: corners, edges, middle) = the tile number drawn there."""
    rows = []
    for y in range(BOX_H):
        ky = 0 if y == 0 else 2 if y == BOX_H - 1 else 1
        rows.append(np.hstack([tile(keys[ky][0 if x == 0 else 2 if x == BOX_W - 1 else 1]) for x in range(BOX_W)]))
    return np.vstack(rows)


def _gen2_frames(name, rom):
    o = icons.gb_offset(name, "Frames")
    pal = np.array([(248, 248, 248, 255), (168, 168, 168, 255), (88, 88, 88, 255), (16, 16, 16, 255)], np.uint8)
    pics = []
    for f in range(8):
        base = o + 48 * f

        def tile(k, base=base):   # 1bpp: a set bit is colour 3 (the byte goes to both planes); -1 = the blank inside
            if k < 0:
                return np.zeros((8, 8), np.uint8)
            b = np.frombuffer(rom[base + 8 * k:base + 8 * k + 8], np.uint8)[:, None]
            return ((b >> np.arange(7, -1, -1, dtype=np.uint8)[None, :]) & 1) * 3

        # the frame's tiles are ┌ ─ ┐ │ └ ┘ (charmap $79-$7E)
        pics.append(Image.fromarray(pal[_box(tile, [[0, 1, 2], [3, -1, 3], [4, 1, 5]])], "RGBA"))
    return pics


def find_gen3_frames(rom):
    """(offset of the frame table, number of frames): the longest run of {tiles, palette} pointer pairs whose tile
    pointers step 0x120-0x160 and palette pointers 0x20 or 0x140."""
    a = np.frombuffer(rom[:len(rom) // 4 * 4], "<u4").astype(np.int64)
    best = None
    for par in (0, 1):
        gfx, pal = a[par::2], a[par + 1::2]
        n = min(len(gfx), len(pal))
        gfx, pal = gfx[:n], pal[:n]
        dg, dp = np.diff(gfx), np.diff(pal)
        ok = ((dg >= 0x120) & (dg <= 0x160) & ((dp == 0x20) | (dp == 0x140))
              & (gfx[:-1] >= 0x08000000) & (gfx[:-1] < 0x0A000000) & (pal[:-1] >= 0x08000000) & (pal[:-1] < 0x0A000000))
        d = np.diff(np.concatenate([[0], ok.astype(np.int8), [0]]))
        for s, e in zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1)):
            if e - s >= 5 and (best is None or e - s + 1 > best[1]):
                best = ((2 * int(s) + par) * 4, int(e - s + 1))
    if not best:
        raise ValueError("window frame table not found")
    return best


def _gen3_frames(rom):
    at, count = find_gen3_frames(rom)
    pics = []
    for f in range(count):
        gfx, pal = (p - 0x08000000 for p in struct.unpack_from("<II", rom, at + 8 * f))
        colours = [(0, 0, 0, 0)] + [icons.bgr555(struct.unpack_from("<H", rom, pal + 2 * c)[0]) for c in range(1, 16)]
        idx = _box(lambda k, gfx=gfx: icons.tile_4bpp(rom[gfx + 32 * k:gfx + 32 * k + 32]), [[0, 1, 2], [3, 4, 5], [6, 7, 8]])
        pics.append(icons.to_image(idx, colours))
    return pics


_FRAMES = {}


def frame_images(name):
    """Paths of the frame pictures of a Gen 2 / Gen 3 game (relative to the program's folder, as the window opens
    them), written the first time; None when the game has no frame option or they cannot be cut."""
    if name not in _FRAMES:
        try:
            _FRAMES[name] = _frame_images(name)
        except Exception:  # noqa: BLE001  (once: not tried again at every peek; the option is shown without them)
            _FRAMES[name] = None
    return _FRAMES[name]


def _frame_images(name):
    gen = games.GAMES[name]["gen"]
    if gen not in (2, 3) or games.GAMES[name].get("platform", "gb") == "nds" or games.GAMES[name].get("blind"):
        return None
    folder = icons.ICONS / name / "frames"
    files = sorted(folder.glob("*.png"), key=lambda p: int(p.stem)) if folder.is_dir() else []
    if not files:
        rom = games.rom_path(name).read_bytes()
        pics = _gen2_frames(name, rom) if gen == 2 else _gen3_frames(rom)
        folder.mkdir(parents=True, exist_ok=True)
        for k, img in enumerate(pics, 1):
            img.save(folder / f"{k}.png")
        files = [folder / f"{k}.png" for k in range(1, len(pics) + 1)]
    return [p.relative_to(games.ROOT).as_posix() for p in files]

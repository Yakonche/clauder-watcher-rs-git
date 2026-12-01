"""Bag icons: the item pictures of PokeAPI's sprite collection (github.com/PokeAPI/sprites, sprites/items),
fetched one by one the first time an item shows up in a bag and kept in data/icons/items/<picture>.png.

data/item_sprites.json says which picture an item number gets in each generation (1 to 4). It is built from
PokeAPI's tables: item_game_indices (the games' own item numbers), and for a TM or an HM the type of the move it
teaches (the collection has one disc per type: tm-fire, hm-water...).

The games before Emerald and FireRed have no item pictures of their own, so every generation uses these."""
import json
import os
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

import games

DIR = games.DATA / "icons" / "items"
URL = "https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/items/{}.png"
AGAIN = 6 * 3600   # a picture that is not in the collection is asked again after this long
PAUSE = 600        # the network does not answer: nothing is asked for this long

_lock = threading.Lock()
_have = {}         # picture name -> its file
_tried = {}        # picture name -> when it was last asked
_pool = None
_quiet_until = 0.0


@lru_cache(None)
def table():
    try:
        return json.loads((games.DATA / "item_sprites.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def sprite(gen, item):
    """The picture's name for the item number `item` of a game of generation `gen` (None: no picture)."""
    return table().get(str(gen), {}).get(str(item))


def _fetch(name):
    global _quiet_until
    try:
        req = urllib.request.Request(URL.format(name), headers={"User-Agent": "bag-icons"})
        with urllib.request.urlopen(req, timeout=15) as r:
            data = r.read()
        if not data.startswith(b"\x89PNG"):
            return
        DIR.mkdir(parents=True, exist_ok=True)
        part = DIR / f"{name}.png.part"
        part.write_bytes(data)
        part.replace(DIR / f"{name}.png")
    except urllib.error.HTTPError:
        pass
    except OSError:
        _quiet_until = time.time() + PAUSE


def path(gen, item):
    """The picture file of an item, None while it is not there; a missing one is fetched in the background
    (never when CLAUDE_POKEMON_NO_ICONS is set: tests)."""
    return path_named(sprite(gen, item) if item else None)


def path_named(name):
    """The same by the picture's name ("oran-berry": Mystery Dungeon gives its items' English names)."""
    global _pool
    if not name:
        return None
    if name in _have:
        return _have[name]
    p = DIR / f"{name}.png"
    if p.exists():
        _have[name] = str(p)
        return _have[name]
    now = time.time()
    with _lock:
        if now < _quiet_until or now - _tried.get(name, 0) < AGAIN or os.environ.get("CLAUDE_POKEMON_NO_ICONS"):
            return None
        _tried[name] = now
        if _pool is None:
            _pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="bag-icons")
        _pool.submit(_fetch, name)
    return None

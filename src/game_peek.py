"""The Game's state for the window (`peek`): the team cards dressed, the bag by pocket, the BALLS block, the
Pokédex marks. A mixin of server.Game (moved out of server.py as it was)."""
import time

import balls
import boxes
import forms
import games
import icons
import item_icons
import lang
import pokedex


# The League beaten while the agent plays (Gen 1 / 2: the Hall of Fame count goes up): the Hall of Fame then the
# credits roll for minutes and want nothing. What the answers say then, by when the game saves (read in the ROMs):
# Crystal / Gold / Silver save right after the count goes up (HallOfFame: inc wHallOfFameCount, SaveGameData, then
# AnimateHallOfFame and Credits): the console can be switched off and on once the save is written. Red / Blue /
# Yellow save only after the credits (HallOfFameResetEventsAndSaveScript: predef HallOfFamePC, the Hall of Fame and
# the credits, then SaveSAVtoSRAM): switched off before, the League is lost.
HALL_OF_FAME = "Hall Of Fame"   # (the room's name in every Gen 1 / 2 game's map list)
CREDITS_NOTE = {
    2: "LIGUE BATTUE : le jeu a déjà sauvegardé (en entrant au Panthéon). Le Panthéon puis le générique de fin durent "
       "plusieurs minutes et ne demandent rien : ne les regarde pas et n'appuie pas sur A. Fais tout de suite "
       "`./g press \"wait300 reset\"` (5 s pour que la sauvegarde finisse, puis la console éteinte et rallumée), puis "
       "à l'écran titre CONTINUER : tu reprends la partie sauvegardée, Ligue battue.",
    1: "LIGUE BATTUE : le Panthéon puis le générique de fin défilent (plusieurs minutes). Ce jeu ne sauvegarde "
       "qu'APRÈS le générique : surtout pas de reset (la victoire serait perdue). N'appuie sur rien pendant le "
       "générique : `./g press wait3600` (une minute) autant de fois qu'il faut, jusqu'à THE END à l'image ; alors A : "
       "le jeu sauvegarde et revient seul à l'écran titre.",
}


class PeekMixin:
    def credits_note(self, st):
        """Gen 1 / 2: what the agent is told while the Hall of Fame and the credits roll (CREDITS_NOTE): the League
        count went up by one between two answers both read in the Hall of Fame room (the game adds one there, after
        the champion's words in that room), and the game is still there (the reset, a state loaded or the game going on
        elsewhere end it). Not from the title screen: the count reads 0 there, then the saved one once CONTINUE loads
        the game, maybe in that same room (Crystal saves there); the answer before was not read in it. None
        otherwise."""
        now, where = st.get("league"), st.get("map")
        if self.gen not in CREDITS_NOTE or now is None:
            return None
        seen, seen_at = getattr(self, "_league", (None, None))
        rise = getattr(self, "_league_rise", False)
        hall = where == HALL_OF_FAME
        if hall and seen_at == HALL_OF_FAME and seen is not None and now == seen + 1:
            rise = True
        elif not hall or now != seen:
            rise = False
        self._league, self._league_rise = (now, where), rise
        return CREDITS_NOTE[self.gen] if rise else None

    def mark_owned(self, st):
        """A wild battle: whether the Pokédex already has the species ("owned" on the opponent), for the agents'
        rule "catch what you do not have". Only where the reader knows the Pokédex (`owned`)."""
        if st.get("battle") != 1 or not hasattr(self.r, "owned"):
            return
        for e in st.get("enemies") or ([st["enemy"]] if st.get("enemy") else []):
            try:
                got = self.r.owned(e.get("dex") or 0)
            except Exception:  # noqa: BLE001  (between two screens)
                got = None
            if got is not None:
                e["owned"] = got

    def mark_balls(self, st):
        """A wild battle: `balls` on the state, the BALLS block of the agent's `state`: each ball of the bag, its
        multiplier and its chance per throw against this Pokémon (balls.py)."""
        try:
            got = balls.info(self, st)
        except Exception:  # noqa: BLE001  (between two screens)
            got = None
        if got:
            st["balls"] = got["lines"]

    def peek_balls(self, out):
        """`peek`'s `balls` (the window's BALLS block: balls.window rows), only in a wild battle where `state` has the
        block, once a catch was tried in it (`catching`: the agent's `catch`, or a command naming a ball; the table
        under the opponent's moves during the fight was noise). Cached while the battle stands still (the foes' HP / status, the turn, the bag's balls, the menu:
        computing it reads the bag, the ROM's tables and the battle's structures)."""
        foes = out.get("enemies") or ([out["enemy"]] if out.get("enemy") else [])
        if out.get("battle") != 1 or not foes:
            self._peek_balls, self.catching = None, False
            return
        if not getattr(self, "catching", False):
            self._peek_balls = None
            return
        try:
            key = (tuple((e.get("dex"), e.get("hp"), e.get("status"), e.get("turns")) for e in foes),
                   tuple(sorted(balls.owned(self).items())) if self.gen != 3 else
                   tuple(q for _, q in out.get("bag") or [] if q), out.get("menu"))
        except Exception:  # noqa: BLE001  (between two screens)
            return
        old = getattr(self, "_peek_balls", None)
        if old and old[0] == key and time.time() - old[1] < 2:
            if old[2]:
                out["balls"] = old[2]
            return
        try:
            got = balls.info(self, out)
        except Exception:  # noqa: BLE001  (between two screens)
            got = None
        rows = balls.window(got) if got else None
        self._peek_balls = (key, time.time(), rows)
        if rows:
            out["balls"] = rows

    def peek(self, with_map=False):
        """State for the dashboard; with_map: also the whole current map (its minimap)."""
        out = self.r.read_state()
        if with_map:
            try:
                fm = self.full_map()
                if fm and self.gen in (4, 5) and out.get("map_id") == "-":   # (a Gen 5 battle: "off the map", 0, 0)
                    m, x, y = self.r.position()
                    place = self.r.place(m)
                    out.update(map=f"{place}, carte {m}" if place else f"carte {m}", map_id=m, x=x, y=y)
            except Exception:  # between maps (warp, fade): no map this time
                fm = None
            out["full_map"] = fm and {k: fm[k] for k in ("rows", "exits", "colors", "kinds", "labels", "objects",
                                                         "origin", "player_icon") if k in fm}
            if fm:  # the same text as the agent's ./g map (the window can show it as is)
                out["full_map"]["text"] = self.map_view(fm)
                # a berry tree's fruit: its bag picture on the minimap (ripe, or picked today: greyed)
                objs = out["full_map"].get("objects") or []
                if any(o.get("kind") == "berry" and o.get("berry") for o in objs):
                    out["full_map"]["objects"] = [{**o, "icon": self.item_icon(o["berry"])}
                                                  if o.get("kind") == "berry" and o.get("berry") else o for o in objs]
        # (enemy is enemies[0]: the same dict, dressed once)
        for mon in out.get("party", []) + (out.get("enemies") or ([out["enemy"]] if out.get("enemy") else [])):
            self.dress(mon)
        # whether the Pokédex has each opponent's species, wild or trainer's (the window's "attrapé" mark on its card)
        if out.get("battle") and hasattr(self.r, "owned"):
            for e in out.get("enemies") or ([out["enemy"]] if out.get("enemy") else []):
                try:
                    got = self.r.owned(e.get("dex") or 0)
                except Exception:  # noqa: BLE001  (between two screens: no mark this time)
                    got = None
                if got is not None:
                    e["owned"] = got
        # the place in each language for the team panel (the agent keeps its own form)
        if self.gen == 3 and hasattr(self.r, "fr_map") and out.get("map_id", "-") != "-":  # (not Mystery Dungeon)
            key, _, _ = self.r.position()
            if key:
                out["map_fr"], out["map_en"] = self.r.fr_map(key), self.r.maps.get(key, out.get("map"))
        elif (self.gen != 3 or not hasattr(self.r, "fr_map")) and out.get("map"):
            out["map_fr"], out["map_en"] = lang.place_fr(out["map"]), out["map"]
            if self.r.jp:
                out["map_jp"] = lang.place_jp(out["map"])
        out["msg"] = ""
        out["gen"] = self.gen  # (the window: how fast the party icons move)
        self.peek_balls(out)  # (the window's BALLS block, a wild battle only)
        out["pockets"] = self.pockets(out.get("bag") or [])
        out["pokedex"] = pokedex.peek(self)   # (the window's Pokédex tab; never raises)
        out["boxes"] = boxes.peek(self)   # (the window's Boîte tab: a summary, the boxes in a file; never raises)
        if out["pokedex"] and out["pokedex"].get("owned"):   # (the shiny ones the player has: the tab's mark)
            party = {m.get("dex") for m in out.get("party") or [] if m.get("shiny") and not m.get("egg")}
            out["pokedex"]["shiny"] = pokedex.shiny_mask(out["pokedex"], party | boxes.shiny_dex(self))
            got = forms.peek(self, out.get("party"), boxes.form_rows(self))   # (each species' forms; never raises)
            if got is not None:
                out["pokedex"]["forms"] = got
        # the game's own options (the window's Réglages tab): the readers that know them; None when not readable
        try:
            out["options"] = self.r.options() if hasattr(self.r, "options") else None
        except Exception:  # noqa: BLE001  (title screen, between two screens: never breaks the peek)
            out["options"] = None
        if getattr(self.emu, "gl", None):   # (the 3D graphics' size now, and that it can change: op `hd`)
            out["hd"] = self.emu.scale
        out["stylus"] = hasattr(self.emu, "touch")  # the bottom half of the picture takes the mouse as a stylus
        out["recording"] = bool(self.journal)
        if self.rp:
            out["replay"] = self.rp.status()
        out["palette"] = self.palette if self.dmg else "cgb"
        if self.dmg:  # the window's palette menu: (name, label)
            out["palettes"] = [[k, v[0]] for k, v in games.DMG_PALETTES.items()]
        out["speed"] = self.speed
        out["sound"] = self.sound.on
        out["volume"] = self.sound.volume
        out["sound_error"] = self.sound.error
        return out

    def item_icon(self, name):
        """The bag's picture of the item called `name` (in the ROM's language), None when there is none."""
        if not name:
            return None
        try:
            if hasattr(self.r, "item_slug"):
                return item_icons.path_named(self.r.item_slug(name))
            ids = self.r.item_ids() if hasattr(self.r, "item_ids") else {}
            return item_icons.path(self.gen, ids.get(name))
        except Exception:  # noqa: BLE001  (a picture only)
            return None

    def dress(self, mon):
        """For the dashboard's team cards: species name in English and French, party-menu icon, the held item's
        icon."""
        dex = mon.get("dex") or 0
        icon = self.item_icon(mon.get("item"))
        if icon:
            mon["item_icon"] = icon
        names = icons.names(dex) or lang.names("species", mon.get("species"))
        mon["name_en"], mon["name_fr"] = names.get("E", mon.get("species")), names.get("F", mon.get("species"))
        if getattr(self.r, "jp", False):
            mon["name_jp"] = names.get("J", mon.get("species"))
        mon["icon"] = icons.path(self.name, dex, mon.get("shiny"))   # (a shiny: its shiny colours)
        # the rest in French and in English, for the panel (the ROM gives its own language)
        lang.dress_blocks(mon, getattr(self.r, "jp", False))

    def machine_move(self, name, number):
        """The move a TM / HM of the bag teaches (the item's name, its number); None for any other item, and when
        the reader does not know it (Gen 1 / 2)."""
        try:
            if number is None or hasattr(self.r, "item_slug"):
                return None
            if self.gen == 3:
                e = self.r.items[number] if 0 < number < len(self.r.items) else None
                mv = (e or {}).get("tm_hm_move_id")
                return self.r.local(self.r.moves[mv]) if mv and 0 < mv < len(self.r.moves) else None
            label = self.r.tm_label(number) if hasattr(self.r, "tm_label") else name   # "CT70 (Flash)"
            return label[len(name):].strip(" ()") or None if label.startswith(name) else None
        except Exception:  # noqa: BLE001  (a bubble's extra line only)
            return None

    def pockets(self, bag):
        """The bag by pocket, for the window: [{"pocket", "items": [{"name", "fr", "en"(, "jp"), "qty"(, "icon")}]}].
        Gen 1 has one pocket (the reader's flat bag). "icon" is the item's picture file, once it is there."""
        out = []
        try:
            pockets = self.r.pockets() if hasattr(self.r, "pockets") else [("items", bag)]
        except Exception:  # noqa: BLE001  (title screen, between saves)
            return out
        jp = getattr(self.r, "jp", False)
        try:
            ids = self.r.item_ids() if hasattr(self.r, "item_ids") else {}
        except Exception:  # noqa: BLE001
            ids = {}
        keys = getattr(self.r, "POCKET_KEYS", {})
        # the descriptions (the window's bubble): the reader's own (its ROM's language), the Gen 3 table by item
        # number in a Gen 3 game; Mystery Dungeon's items are other things under the same names (no Gen 3 text)
        try:
            own = self.r.item_descs() if hasattr(self.r, "item_descs") else {}
        except Exception:  # noqa: BLE001
            own = {}
        tongue = getattr(self.r, "desc_tongue", None) or games.GAMES[self.name].get("lang") or "E"
        dungeon = hasattr(self.r, "item_slug")
        for pocket, items in pockets:
            rows = []
            for name, qty in items:
                n = lang.names("items", name)
                row = {"name": name, "fr": n["F"], "en": n["E"], "qty": qty, **({"jp": n["J"]} if jp else {})}
                number = ids.get(name) if self.gen == 3 and not dungeon else None
                desc = lang.item_desc(self.name, name, number, own.get(name), tongue, others=not dungeon)
                row.update({field: desc[code] for code, field in (("F", "desc_fr"), ("E", "desc_en"), ("J", "desc_jp"))
                            if desc.get(code) and (code != "J" or jp)})
                move = self.machine_move(name, ids.get(name))
                if move:
                    m = lang.names("moves", move)
                    row.update({"move_fr": m["F"], "move_en": m["E"], **({"move_jp": m["J"]} if jp else {})})
                icon = (item_icons.path_named(self.r.item_slug(name)) if hasattr(self.r, "item_slug")
                        else item_icons.path(self.gen, ids.get(name)))
                if icon:
                    row["icon"] = icon
                rows.append(row)
            out.append({"pocket": keys.get(pocket, pocket), "items": rows})
        return out
